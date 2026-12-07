import argparse
import csv
import sys
from datetime import datetime, timezone
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup


def buscar_html(url: str, timeout: int = 15) -> str:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36"
        )
    }
    resp = requests.get(url, headers=headers, timeout=timeout)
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


def extrair_css(soup: BeautifulSoup, seletor: str, coletado_em: str) -> list[dict[str, str]]:
    registros: list[dict[str, str]] = []
    for idx, elemento in enumerate(soup.select(seletor), start=1):
        texto = limpar_texto(elemento.get_text(" ", strip=True))
        if not texto:
            continue
        registros.append({
            "coletado_em": coletado_em,
            "tipo": f"css_{idx}",
            "chave": seletor,
            "valor": texto,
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
    parser.add_argument("--saida", default="resultado.csv", help="Arquivo CSV de saida")
    args = parser.parse_args()

    if args.modo == "css" and not args.seletor.strip():
        print("[ERRO] Informe --seletor quando usar --modo css", file=sys.stderr)
        return 2

    try:
        html = buscar_html(args.url)
        soup = BeautifulSoup(html, "html.parser")
        coletado_em = datetime.now(timezone.utc).isoformat()

        if args.modo == "links":
            dados = extrair_links(soup, args.url, coletado_em)
        elif args.modo == "tabela":
            dados = extrair_tabela(soup, coletado_em)
        else:
            dados = extrair_css(soup, args.seletor.strip(), coletado_em)

        salvar_csv(args.saida, dados)
        print(f"[OK] {len(dados)} registros ({args.modo}) salvos em {args.saida}")
        return 0
    except requests.RequestException as exc:
        print(f"[ERRO REDE] {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"[ERRO ARQUIVO] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
