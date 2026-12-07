import argparse
import csv
import logging
import sys
from datetime import datetime, timezone
from urllib.parse import urljoin
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from bs4 import BeautifulSoup

logger = logging.getLogger("scraper")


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
            "tipo": "link",
            "chave": titulo,
            "valor": url,
        })
    return registros


def extrair_tabela(soup: BeautifulSoup, coletado_em: str) -> list[dict[str, str]]:
    registros: list[dict[str, str]] = []
    for idx_tabela, tabela in enumerate(soup.find_all("table"), start=1):
        for idx_linha, linha in enumerate(tabela.find_all("tr"), start=1):
            celulas = [limpar_texto(c.get_text(" ", strip=True)) for c in linha.find_all(["th", "td"])]
            celulas = [c for c in celulas if c]
            if not celulas:
                continue
            registros.append({
                "coletado_em": coletado_em,
                "tipo": f"tabela_{idx_tabela}_linha_{idx_linha}",
                "chave": " | ".join(celulas[:-1]) if len(celulas) > 1 else celulas[0],
                "valor": celulas[-1] if len(celulas) > 1 else "",
            })
    return registros


def extrair_css(
    soup: BeautifulSoup,
    seletor: str,
    coletado_em: str,
    atributo: str = "",
) -> list[dict[str, str]]:
    registros: list[dict[str, str]] = []
    for idx, elemento in enumerate(soup.select(seletor), start=1):
        if atributo:
            bruto = elemento.get(atributo, "")
            valor = limpar_texto(bruto if isinstance(bruto, str) else " ".join(bruto))
        else:
            valor = limpar_texto(elemento.get_text(" ", strip=True))
        if not valor:
            continue
        registros.append({
            "coletado_em": coletado_em,
            "tipo": f"css_{idx}",
            "chave": f"{seletor} [@{atributo}]" if atributo else seletor,
            "valor": valor,
        })
    return registros


def salvar_csv(caminho: str, registros: list[dict[str, str]]) -> None:
    colunas = ["coletado_em", "tipo", "chave", "valor"]
    with open(caminho, "w", newline="", encoding="utf-8") as arquivo:
        writer = csv.DictWriter(arquivo, fieldnames=colunas)
        writer.writeheader()
        writer.writerows(registros)


def main() -> int:
    parser = argparse.ArgumentParser(description="Coletor web modular para CSV")
    parser.add_argument("--url", default="https://example.com", help="URL alvo")
    parser.add_argument("--modo", choices=["links", "tabela", "css"], default="links", help="Modo de extracao")
    parser.add_argument("--seletor", default="", help="Seletor CSS (obrigatorio no modo css)")
    parser.add_argument("--atributo", default="", help="Atributo HTML opcional no modo css (ex: href, src)")
    parser.add_argument("--saida", default="resultado.csv", help="Arquivo CSV de saida")
    parser.add_argument("--timeout", type=int, default=15, help="Timeout da requisicao em segundos")
    parser.add_argument("--retries", type=int, default=3, help="Tentativas extras em falhas temporarias")
    parser.add_argument("--verbose", action="store_true", help="Exibe logs detalhados")
    args = parser.parse_args()

    configurar_logs(args.verbose)

    if args.modo == "css" and not args.seletor.strip():
        logger.error("Informe --seletor quando usar --modo css")
        return 2

    try:
        logger.info("Baixando %s (modo=%s)", args.url, args.modo)
        sessao = criar_sessao(timeout=args.timeout, retries=args.retries)
        html = buscar_html(sessao, args.url)
        soup = BeautifulSoup(html, "html.parser")
        coletado_em = datetime.now(timezone.utc).isoformat()

        if args.modo == "links":
            dados = extrair_links(soup, args.url, coletado_em)
        elif args.modo == "tabela":
            dados = extrair_tabela(soup, coletado_em)
        else:
            dados = extrair_css(soup, args.seletor.strip(), coletado_em, atributo=args.atributo.strip())

        salvar_csv(args.saida, dados)
        logger.info("%d registros salvos em %s", len(dados), args.saida)
        return 0
    except requests.RequestException as exc:
        logger.error("Falha de rede: %s", exc)
        return 1
    except OSError as exc:
        logger.error("Falha de arquivo: %s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
