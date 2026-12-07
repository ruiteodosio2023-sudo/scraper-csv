# Scraper CSV em Python

Coletor modular em Python para baixar paginas HTML e exportar dados para CSV em UTF-8 nos modos:
- links: extrai titulos e URLs unicos
- tabela: extrai linhas de tabelas HTML
- css: extrai textos de elementos usando seletor CSS

Exemplos de uso:
python scraper.py --url "https://example.com" --modo links --saida links.csv
python scraper.py --url "https://example.com" --modo tabela --saida tabela.csv
python scraper.py --url "https://example.com" --modo css --seletor "h1, p" --saida css.csv
