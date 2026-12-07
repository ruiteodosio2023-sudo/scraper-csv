import csv
import tempfile
import unittest
from pathlib import Path
from bs4 import BeautifulSoup

import scraper


class TestScraper(unittest.TestCase):
    def setUp(self):
        self.html_exemplo = """
        <html>
          <body>
            <a href="/sobre">Sobre Nós</a>
            <a href="/sobre">Sobre Nós duplicado</a>
            <a href="https://exemplo.com/contato">Contato</a>
            <div class="card">
              <span class="titulo">Item Um</span>
              <img src="img/foto1.jpg" alt="Foto 1">
            </div>
            <table>
              <tr><th>Produto</th><th>Preco</th></tr>
              <tr><td>Livro A</td><td>R$ 20,00</td></tr>
            </table>
          </body>
        </html>
        """
        self.soup = BeautifulSoup(self.html_exemplo, "html.parser")
        self.base_url = "https://exemplo.com/inicio/"
        self.agora = "2026-12-07T02:00:00+00:00"

    def test_extrair_links_resolve_url_e_deduplica(self):
        dados = scraper.extrair_links(self.soup, self.base_url, self.agora)
        urls = [d["valor"] for d in dados]
        self.assertEqual(urls, ["https://exemplo.com/sobre", "https://exemplo.com/contato"])

    def test_extrair_tabela(self):
        dados = scraper.extrair_tabela(self.soup, self.base_url, self.agora)
        self.assertEqual(len(dados), 2)
        self.assertEqual(dados[1]["chave"], "Livro A")
        self.assertEqual(dados[1]["valor"], "R$ 20,00")

    def test_extrair_css_texto_e_atributo_src(self):
        textos = scraper.extrair_css(self.soup, self.base_url, ".card .titulo", self.agora)
        self.assertEqual(len(textos), 1)
        self.assertEqual(textos[0]["valor"], "Item Um")

        imagens = scraper.extrair_css(
            self.soup, self.base_url, ".card img", self.agora, atributo="src"
        )
        self.assertEqual(len(imagens), 1)
        self.assertEqual(imagens[0]["valor"], "https://exemplo.com/inicio/img/foto1.jpg")

    def test_montar_url_pagina(self):
        self.assertEqual(scraper.montar_url_pagina("https://site.com/itens", 1), "https://site.com/itens")
        self.assertEqual(scraper.montar_url_pagina("https://site.com/itens", 2), "https://site.com/itens?page=2")
        self.assertEqual(
            scraper.montar_url_pagina("https://site.com/page/{page}/", 3),
            "https://site.com/page/3/",
        )

    def test_salvar_csv_append_e_deduplicar(self):
        registros = [
            {
                "coletado_em": self.agora,
                "url_origem": self.base_url,
                "tipo": "css_1",
                "chave": ".titulo",
                "valor": "Item Um",
                "arquivo_local": "",
            }
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            arquivo = Path(tmpdir) / "saida.csv"
            gravados_1 = scraper.salvar_csv(str(arquivo), registros, append=False, deduplicar=True)
            gravados_2 = scraper.salvar_csv(str(arquivo), registros, append=True, deduplicar=True)

            self.assertEqual(gravados_1, 1)
            self.assertEqual(gravados_2, 0)

            with open(arquivo, "r", encoding="utf-8") as f:
                linhas = list(csv.DictReader(f))
            self.assertEqual(len(linhas), 1)


if __name__ == "__main__":
    unittest.main()
