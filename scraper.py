import argparse
import csv
import logging
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from bs4 import BeautifulSoup

logger = logging.getLogger("scraper")
COLUNAS_CSV = ["coletado_em", "url_origem", "tipo", "chave", "valor", "arquivo_local"]


def configurar_logs(verbose: bool) -> None:
    nivel = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=nivel,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def criar_sessao(timeout: int = 15, retries: int = 3) -> requests.Session:
    politica = Retry(
        total=retries,
        backoff_factor=0.5,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    adaptador = HTTPAdapter(max_retries=politica)
    sessao = requests.Session()
    sessao.mount("http://", adaptador)
    sessao.mount("https://", adaptador)
    sessao.headers.update({
        "User-Agent": (
            "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36"
        )
    })
    sessao.request_timeout = timeout  # type: ignore[attr-defined]
    return sessao


def buscar_html(sessao: requests.Session, url: str) -> str:
    timeout = getattr(sessao, "request_timeout", 15)
    resp = sessao.get(url, timeout=timeout)
    resp.raise_for_status()
    resp.encoding = resp.apparent_encoding or "utf-8"
    return resp.text


def limpar_texto(texto: str) -> str:
    return " ".join(texto.split())


def montar_url_pagina(url: str, pagina: int) -> str:
    if "{page}" in url:
        return url.replace("{page}", str(pagina))
    if pagina == 1:
        return url
    parsed = urlparse(url)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query["page"] = str(pagina)
    nova_query = urlencode(query)
    return urlunparse(parsed._replace(query=nova_query))


def nome_arquivo_seguro(url: str, indice: int) -> str:
    caminho = Path(urlparse(url).path)
    nome = caminho.name or f"item_{indice}"
    nome = re.sub(r"[^A-Za-z0-9._-]", "_", nome)
    return nome[:120]


def baixar_arquivo(sessao: requests.Session, url: str, pasta_midia: Path, indice: int) -> str:
    pasta_midia.mkdir(parents=True, exist_ok=True)
    destino = pasta_midia / nome_arquivo_seguro(url, indice)
    if destino.exists() and destino.stat().st_size > 0:
        return str(destino)
    timeout = getattr(sessao, "request_timeout", 15)
    resp = sessao.get(url, timeout=timeout, stream=True)
    resp.raise_for_status()
    with open(destino, "wb") as arquivo:
        for bloco in resp.iter_content(chunk_size=8192):
            if bloco:
                arquivo.write(bloco)
    return str(destino)


def extrair_links(soup: BeautifulSoup, base_url: str, coletado_em: str) -> list[dict[str, str]]:
    registros: list[dict[str, str]] = []
    vistos: set[str] = set()

    for tag in soup.find_all("a", href=True):
        titulo = limpar_texto(tag.get_text(" ", strip=True))
        url = urljoin(base_url, tag["href"].strip())
        if not titulo or not url.startswith(("http://", "https://")) or url in vistos:
            continue
        vistos.add(url)
        registros.append({
            "coletado_em": coletado_em,
            "url_origem": base_url,
            "tipo": "link",
            "chave": titulo,
            "valor": url,
            "arquivo_local": "",
        })
    return registros


def extrair_tabela(soup: BeautifulSoup, base_url: str, coletado_em: str) -> list[dict[str, str]]:
    registros: list[dict[str, str]] = []
    for idx_tabela, tabela in enumerate(soup.find_all("table"), start=1):
        for idx_linha, linha in enumerate(tabela.find_all("tr"), start=1):
            celulas = [limpar_texto(c.get_text(" ", strip=True)) for c in linha.find_all(["th", "td"])]
            celulas = [c for c in celulas if c]
            if not celulas:
                continue
            registros.append({
                "coletado_em": coletado_em,
                "url_origem": base_url,
                "tipo": f"tabela_{idx_tabela}_linha_{idx_linha}",
                "chave": " | ".join(celulas[:-1]) if len(celulas) > 1 else celulas[0],
                "valor": celulas[-1] if len(celulas) > 1 else "",
                "arquivo_local": "",
            })
    return registros


def extrair_css(
    soup: BeautifulSoup,
    base_url: str,
    seletor: str,
    coletado_em: str,
    atributo: str = "",
) -> list[dict[str, str]]:
    registros: list[dict[str, str]] = []
    for idx, elemento in enumerate(soup.select(seletor), start=1):
        if atributo:
            bruto = elemento.get(atributo, "")
            valor = limpar_texto(bruto if isinstance(bruto, str) else " ".join(bruto))
            if valor and atributo.lower() in {"href", "src", "data-src"}:
                valor = urljoin(base_url, valor)
        else:
            valor = limpar_texto(elemento.get_text(" ", strip=True))
        if not valor:
            continue
        registros.append({
            "coletado_em": coletado_em,
            "url_origem": base_url,
            "tipo": f"css_{idx}",
            "chave": f"{seletor} [@{atributo}]" if atributo else seletor,
            "valor": valor,
            "arquivo_local": "",
        })
    return registros


def carregar_chaves_existentes(caminho: Path) -> set[tuple[str, str]]:
    existentes: set[tuple[str, str]] = set()
    if not caminho.exists():
        return existentes
    with open(caminho, "r", newline="", encoding="utf-8") as arquivo:
        leitor = csv.DictReader(arquivo)
        for linha in leitor:
            chave = (linha.get("chave") or "").strip()
            valor = (linha.get("valor") or "").strip()
            if chave or valor:
                existentes.add((chave, valor))
    return existentes


def salvar_csv(
    caminho_str: str,
    registros: list[dict[str, str]],
    append: bool = False,
    deduplicar: bool = False,
) -> int:
    caminho = Path(caminho_str)
    vistos: set[tuple[str, str]] = set()
    modo_arquivo = "w"
    escrever_cabecalho = True

    if append and caminho.exists():
        modo_arquivo = "a"
        escrever_cabecalho = caminho.stat().st_size == 0
        if deduplicar:
            vistos = carregar_chaves_existentes(caminho)

    filtrados: list[dict[str, str]] = []
    for item in registros:
        par = ((item.get("chave") or "").strip(), (item.get("valor") or "").strip())
        if deduplicar and par in vistos:
            continue
        vistos.add(par)
        filtrados.append(item)

    with open(caminho, modo_arquivo, newline="", encoding="utf-8") as arquivo:
        writer = csv.DictWriter(arquivo, fieldnames=COLUNAS_CSV)
        if escrever_cabecalho:
            writer.writeheader()
        writer.writerows(filtrados)

    return len(filtrados)


def main() -> int:
    parser = argparse.ArgumentParser(description="Coletor web modular para CSV")
    parser.add_argument("--url", default="https://example.com", help="URL alvo")
    parser.add_argument("--modo", choices=["links", "tabela", "css"], default="links", help="Modo de extracao")
    parser.add_argument("--seletor", default="", help="Seletor CSS (obrigatorio no modo css)")
    parser.add_argument("--atributo", default="", help="Atributo HTML opcional no modo css (ex: href, src)")
    parser.add_argument("--saida", default="resultado.csv", help="Arquivo de saida")
    parser.add_argument("--formato", choices=["csv", "json"], default="csv", help="Formato de saida")
    parser.add_argument("--proximo-seletor", default="", help="Seletor CSS do link/botao de proxima pagina")
    parser.add_argument("--paginas", type=int, default=1, help="Quantidade de paginas a percorrer")
    parser.add_argument("--delay", type=float, default=1.0, help="Pausa em segundos entre paginas")
    parser.add_argument("--append", action="store_true", help="Acrescenta ao CSV existente")
    parser.add_argument("--deduplicar", action="store_true", help="Ignora itens ja presentes no CSV")
    parser.add_argument("--baixar-midia", action="store_true", help="Baixa arquivos de src/href para pasta local")
    parser.add_argument("--pasta-midia", default="midia", help="Pasta de destino para midia baixada")
    parser.add_argument("--timeout", type=int, default=15, help="Timeout da requisicao em segundos")
    parser.add_argument("--retries", type=int, default=3, help="Tentativas extras em falhas temporarias")
    parser.add_argument("--verbose", action="store_true", help="Exibe logs detalhados")
    args = parser.parse_args()

    configurar_logs(args.verbose)

    if args.modo == "css" and not args.seletor.strip():
        logger.error("Informe --seletor quando usar --modo css")
        return 2
    if args.paginas < 1:
        logger.error("--paginas deve ser maior ou igual a 1")
        return 2

    try:
        sessao = criar_sessao(timeout=args.timeout, retries=args.retries)
        todos_registros: list[dict[str, str]] = []

        for pagina in range(1, args.paginas + 1):
            url_alvo = montar_url_pagina(args.url, pagina)
            logger.info("Baixando pagina %d/%d: %s", pagina, args.paginas, url_alvo)
            html = buscar_html(sessao, url_alvo)
            soup = BeautifulSoup(html, "html.parser")
            coletado_em = datetime.now(timezone.utc).isoformat()

            if args.modo == "links":
                dados = extrair_links(soup, url_alvo, coletado_em)
            elif args.modo == "tabela":
                dados = extrair_tabela(soup, url_alvo, coletado_em)
            else:
                dados = extrair_css(soup, url_alvo, args.seletor.strip(), coletado_em, atributo=args.atributo.strip())

            todos_registros.extend(dados)

            if pagina < args.paginas and args.delay > 0:
                time.sleep(args.delay)

        if args.baixar_midia:
            if args.atributo.lower() not in {"href", "src", "data-src"}:
                logger.warning("--baixar-midia funciona melhor com --atributo src ou href")
            pasta = Path(args.pasta_midia)
            for idx, item in enumerate(todos_registros, start=1):
                url_midia = item.get("valor", "")
                if url_midia.startswith(("http://", "https://")):
                    try:
                        item["arquivo_local"] = baixar_arquivo(sessao, url_midia, pasta, idx)
                    except requests.RequestException as exc:
                        logger.warning("Falha ao baixar %s: %s", url_midia, exc)

        gravados = salvar_csv(
            args.saida,
            todos_registros,
            append=args.append,
            deduplicar=args.deduplicar,
        )
        logger.info("%d registros gravados em %s", gravados, args.saida)
        return 0
    except requests.RequestException as exc:
        logger.error("Falha de rede: %s", exc)
        return 1
    except OSError as exc:
        logger.error("Falha de arquivo: %s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
