"""Testes unitários para o Scanner de Inovação Aberta (Sitemaps, Anti-Boilerplate, CSE Quota Cap & Persistência)."""
from __future__ import annotations

import asyncio
import gzip
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from lead_discovery.open_innovation_scanner import (
    CSE_OPEN_INNOVATION_DAILY_CAP,
    OPEN_INNOVATION_CACHE_NAMESPACE,
    OPEN_INNOVATION_SIGNAL_TYPE,
    OPEN_INNOVATION_URL_KEYWORDS,
    SOURCE_NAME_SITEMAP,
    SOURCE_NAME_WEBSITE,
    build_cse_open_innovation_query,
    crawl_domains_for_open_innovation,
    ensure_open_innovation_schema,
    extract_clean_challenge_from_html,
    extract_homepage_open_innovation_links,
    is_generic_or_invalid_title,
    is_open_innovation_anchor,
    is_open_innovation_url,
    parse_sitemap_xml,
    persist_open_innovation_challenge,
    run_cse_open_innovation_fallback,
    scan_indexed_leads_open_innovation,
)
from scientific_engine.cache import get_cached, get_daily_api_usage_count, log_api_usage


def _create_minimal_leads_db(db_path: str) -> None:
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE leads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_name TEXT NOT NULL,
            country TEXT DEFAULT 'PT',
            website TEXT,
            primary_directive TEXT DEFAULT 'PPWR',
            lead_score INTEGER DEFAULT 70,
            tipo_dor_lead TEXT DEFAULT 'Pressão Regulatória',
            updated_at TEXT
        )
        """
    )
    conn.commit()
    conn.close()


class TestOpenInnovationUrlAndSitemap(unittest.TestCase):
    def test_all_contract_url_keywords_detected(self):
        expected_12 = (
            "open-innovation",
            "innovation-challenges",
            "challenges",
            "partnering",
            "tech-scouting",
            "co-creation",
            "startups",
            "inovacao-aberta",
            "desafios",
            "innovacion-abierta",
            "retos",
            "offene-innovation",
        )
        for kw in expected_12:
            self.assertIn(kw, OPEN_INNOVATION_URL_KEYWORDS)
            self.assertTrue(
                is_open_innovation_url(f"https://empresa-industrial.eu/{kw}"),
                f"Falhou match para keyword obrigatória: {kw}",
            )

        # Excluir rotas de login/cookies/carreiras e ficheiros binários
        self.assertFalse(is_open_innovation_url("https://empresa.pt/careers/challenges"))
        self.assertFalse(is_open_innovation_url("https://empresa.pt/login?next=challenges"))
        self.assertFalse(is_open_innovation_url("https://empresa.pt/open-innovation/brochure.pdf"))
        self.assertFalse(is_open_innovation_url("https://empresa.pt/about-us"))

    def test_parse_sitemap_urlset_and_index(self):
        urlset = """<?xml version="1.0" encoding="UTF-8"?>
        <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
            <url><loc>https://acme-pack.pt/</loc></url>
            <url><loc>https://acme-pack.pt/inovacao-aberta/desafios-barreira</loc></url>
        </urlset>"""
        pages, subs = parse_sitemap_xml(urlset)
        self.assertEqual(subs, [])
        self.assertEqual(len(pages), 2)
        self.assertIn("https://acme-pack.pt/inovacao-aberta/desafios-barreira", pages)

        index_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
            <sitemap><loc>https://acme-pack.pt/sitemap-pages.xml</loc></sitemap>
            <sitemap><loc>https://acme-pack.pt/sitemap-images.xml</loc></sitemap>
        </sitemapindex>"""
        pages2, subs2 = parse_sitemap_xml(index_xml)
        self.assertEqual(pages2, [])
        self.assertEqual(
            subs2,
            ["https://acme-pack.pt/sitemap-pages.xml", "https://acme-pack.pt/sitemap-images.xml"],
        )

    def test_extract_homepage_internal_links(self):
        html = """
        <html><body>
          <header>
            <nav>
              <a href="/sobre-nos">Sobre Nós</a>
              <a href="/portal-parceiros">Inovação Aberta</a>
              <a href="https://linkedin.com/company/acme">Open Innovation LinkedIn</a>
              <a href="/privacy-policy">Privacy</a>
            </nav>
          </header>
          <footer>
            <a href="/es/retos-tecnologicos">Retos</a>
          </footer>
        </body></html>
        """
        links = extract_homepage_open_innovation_links(html, "https://acme.pt/", "acme.pt")
        self.assertIn("https://acme.pt/portal-parceiros", links)
        self.assertIn("https://acme.pt/es/retos-tecnologicos", links)
        self.assertTrue(all("linkedin.com" not in u for u in links))
        self.assertTrue(all("privacy" not in u for u in links))
        self.assertTrue(is_open_innovation_anchor("Offene Innovation"))
        self.assertFalse(is_open_innovation_anchor("Contactos Gerais"))


class TestAntiBoilerplateAndExtraction(unittest.TestCase):
    def test_rejects_generic_titles_and_boilerplate_only_pages(self):
        for bad_title in ("Home", "404 - Page Not Found", "Cookie Settings", "Login", "Privacy Policy", "acme"):
            self.assertTrue(is_generic_or_invalid_title(bad_title, domain="acme.pt"))

        boilerplate_html = """
        <html>
          <head><title>Open Innovation | Acme</title></head>
          <body>
            <header><nav>Home | Products | Open Innovation | Contact</nav></header>
            <div id="onetrust-banner-sdk" class="cookie-consent">
              We use cookies to improve your browsing experience. Accept all cookies or manage your preferences.
            </div>
            <main>
              <h1>404 Page Not Found</h1>
              <p>We use cookies on this website. All rights reserved © 2025 Acme Corp.</p>
            </main>
            <footer>© 2025 Acme Corp. Política de Privacidade. Livro de Reclamações.</footer>
          </body>
        </html>
        """
        self.assertIsNone(
            extract_clean_challenge_from_html(
                boilerplate_html,
                url="https://acme.pt/open-innovation",
                domain="acme.pt",
            )
        )

        fluff_html = """
        <html>
          <head><title>Our Story | Acme</title></head>
          <body>
            <main>
              <h1>Our Company Heritage</h1>
              <p>We are a leading company since 1982 committed to excellence. Contact our sales team to discover our products worldwide.</p>
            </main>
          </body>
        </html>
        """
        self.assertIsNone(
            extract_clean_challenge_from_html(
                fluff_html,
                url="https://acme.pt/about",
                domain="acme.pt",
            )
        )

    def test_extracts_real_technical_challenge_and_strips_boilerplate(self):
        html = """
        <html>
          <head>
            <title>PFAS-Free Barrier Coating Challenge | PolyPack Iberia</title>
            <style>.hero { color: red; }</style>
            <script>console.log("tracking cookie script");</script>
          </head>
          <body>
            <header>
              <nav><a href="/">Home</a> <a href="/contact">Contact Us</a></nav>
            </header>
            <div class="cookie-banner">
              Este site utiliza cookies para melhorar a sua experiência. Aceitar todos os cookies.
            </div>
            <main>
              <h1>Open Innovation Challenge: PFAS-Free Barrier Coatings for Recyclable Paperboard</h1>
              <p>
                PolyPack Iberia invites startups, R&D centers and chemistry partners to co-create
                biodegradable, water-based barrier coatings free of PFAS for recyclable food-contact
                paperboard packaging capable of industrial scale-up.
              </p>
              <p>
                Selected technology partners will run a joint pilot formulation campaign targeting
                oil, grease and water-vapor barrier performance under PPWR compliance.
              </p>
            </main>
            <footer>
              © 2026 PolyPack Iberia S.A. Todos os direitos reservados. Política de Privacidade.
            </footer>
          </body>
        </html>
        """
        extracted = extract_clean_challenge_from_html(
            html,
            url="https://polypack.pt/open-innovation/pfas-free-barrier",
            domain="polypack.pt",
            source_name=SOURCE_NAME_SITEMAP,
            country="PT",
            lead_id=42,
            discovery_method="sitemap",
        )
        self.assertIsNotNone(extracted)
        assert extracted is not None
        self.assertEqual(extracted["signal_type"], OPEN_INNOVATION_SIGNAL_TYPE)
        self.assertEqual(extracted["source_name"], SOURCE_NAME_SITEMAP)
        self.assertEqual(extracted["lead_id"], 42)
        self.assertEqual(extracted["country"], "PT")
        self.assertIn("PFAS-Free Barrier Coatings", extracted["title"])
        self.assertGreaterEqual(len(extracted["excerpt"]), 80)
        self.assertIn("biodegradable", extracted["excerpt"].lower())
        # Garantir que cookies, script, nav e copyright foram removidos
        self.assertNotIn("cookies", extracted["excerpt"].lower())
        self.assertNotIn("direitos reservados", extracted["excerpt"].lower())
        self.assertNotIn("console.log", extracted["excerpt"].lower())


class TestAsyncCrawlerAndCache(unittest.TestCase):
    def test_async_crawler_sitemap_index_retry_and_cache_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "crawler_test.db")
            prev_pg = os.environ.get("DATABASE_URL")
            os.environ["DATABASE_URL"] = ""
            try:
                call_counts = {}

                def handler(request: httpx.Request) -> httpx.Response:
                    url = str(request.url)
                    call_counts[url] = call_counts.get(url, 0) + 1

                    # Domínio 1 (PT): sitemap_index.xml -> sub-sitemap.xml.gz -> página desafio (com 1 retry 503)
                    if url == "https://cortica-inov.pt/sitemap.xml":
                        return httpx.Response(404)
                    if url == "https://cortica-inov.pt/sitemap_index.xml":
                        xml = """<?xml version="1.0" encoding="UTF-8"?>
                        <sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
                          <sitemap><loc>https://cortica-inov.pt/sitemap-pages.xml.gz</loc></sitemap>
                        </sitemapindex>"""
                        return httpx.Response(200, text=xml, headers={"content-type": "application/xml"})
                    if url == "https://cortica-inov.pt/sitemap-pages.xml.gz":
                        sub_xml = """<?xml version="1.0" encoding="UTF-8"?>
                        <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
                          <url><loc>https://cortica-inov.pt/inovacao-aberta/bio-resinas</loc></url>
                        </urlset>""".encode("utf-8")
                        return httpx.Response(200, content=gzip.compress(sub_xml))
                    if url == "https://cortica-inov.pt/":
                        return httpx.Response(200, text="<html><body><main>Home</main></body></html>", headers={"content-type": "text/html"})
                    if url == "https://cortica-inov.pt/inovacao-aberta/bio-resinas":
                        if call_counts[url] == 1:
                            return httpx.Response(503)
                        html = """<html><head><title>Desafio Bio-Resinas | Cortiça Inov</title></head>
                        <body><main>
                          <h1>Chamamento Inovação Aberta: Aglomerantes Bio-Based Sem Isocianatos</h1>
                          <p>Procuramos parceiros de I&amp;D e startups de química de polímeros para desenvolver resinas e adesivos sustentáveis de base biológica para compósitos de cortiça industrial.</p>
                        </main></body></html>"""
                        return httpx.Response(200, text=html, headers={"content-type": "text/html"})

                    # Domínio 2 (ES): sem sitemap, descoberta por link na homepage
                    if url in ("https://quimica-sur.es/sitemap.xml", "https://quimica-sur.es/sitemap_index.xml"):
                        return httpx.Response(404)
                    if url == "https://quimica-sur.es/":
                        home = """<html><body>
                          <header><nav><a href="/innovacion-abierta">Innovación Abierta</a></nav></header>
                        </body></html>"""
                        return httpx.Response(200, text=home, headers={"content-type": "text/html"})
                    if url == "https://quimica-sur.es/innovacion-abierta":
                        html = """<html><body><main>
                          <h1>Reto Tecnológico: Recubrimientos Sin Disolventes para Envases Reciclables</h1>
                          <p>Convocatoria abierta de co-creación tecnológica para startups y centros de materiales capaces de formular recubrimientos sostenibles libres de compuestos orgánicos volátiles.</p>
                        </main></body></html>"""
                        return httpx.Response(200, text=html, headers={"content-type": "text/html"})

                    return httpx.Response(404)

                transport = httpx.MockTransport(handler)
                leads = [
                    {"id": 1, "company_name": "Cortiça Inov", "country": "PT", "website": "https://www.cortica-inov.pt", "lead_score": 82},
                    {"id": 2, "company_name": "Química Sur", "country": "ES", "website": "https://quimica-sur.es", "lead_score": 76},
                    {"id": 3, "company_name": "Ignorar LinkedIn", "country": "PT", "website": "https://linkedin.com/company/fake", "lead_score": 90},
                ]

                res1 = asyncio.run(
                    crawl_domains_for_open_innovation(
                        leads,
                        max_concurrency=5,
                        db_path=db_path,
                        retry_delay=0.0,
                        transport=transport,
                    )
                )
                self.assertEqual(res1["domains_scanned"], 2)
                self.assertEqual(res1["domains_cache_hit"], 0)
                self.assertEqual(res1["domains_with_sitemap"], 1)
                self.assertEqual(res1["domains_with_challenges"], 2)
                self.assertEqual(len(res1["challenges"]), 2)
                self.assertEqual(call_counts["https://cortica-inov.pt/inovacao-aberta/bio-resinas"], 2)

                sources_by_lead = {c["lead_id"]: c["source_name"] for c in res1["challenges"]}
                self.assertEqual(sources_by_lead[1], SOURCE_NAME_SITEMAP)
                self.assertEqual(sources_by_lead[2], SOURCE_NAME_WEBSITE)

                # Confirmar cache gravada em open_innovation_site_v1
                cached_pt = get_cached(OPEN_INNOVATION_CACHE_NAMESPACE, "cortica-inov.pt", db_path=db_path)
                self.assertIsInstance(cached_pt, dict)
                self.assertEqual(len(cached_pt["challenges"]), 1)

                # 2.ª corrida deve saltar ambos os domínios via cache com ZERO novas chamadas HTTP
                snapshot_calls = dict(call_counts)
                res2 = asyncio.run(
                    crawl_domains_for_open_innovation(
                        leads,
                        max_concurrency=5,
                        db_path=db_path,
                        retry_delay=0.0,
                        transport=transport,
                    )
                )
                self.assertEqual(res2["domains_cache_hit"], 2)
                self.assertEqual(len(res2["challenges"]), 2)
                self.assertEqual(call_counts, snapshot_calls)
            finally:
                if prev_pg is not None:
                    os.environ["DATABASE_URL"] = prev_pg
                else:
                    os.environ.pop("DATABASE_URL", None)


class TestGoogleCseFallbackAndQuotaCap(unittest.TestCase):
    def test_not_configured_returns_gracefully(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "cse_noconf.db")
            prev = {k: os.environ.get(k) for k in ("DATABASE_URL", "GOOGLE_CSE_API_KEY", "GOOGLE_CSE_CX", "SERPER_API_KEY")}
            os.environ["DATABASE_URL"] = ""
            os.environ["GOOGLE_CSE_API_KEY"] = ""
            os.environ["GOOGLE_CSE_CX"] = ""
            os.environ["SERPER_API_KEY"] = "must-never-be-used"
            try:
                res = run_cse_open_innovation_fallback(
                    [{"id": 10, "country": "CH", "website": "https://swissmat.ch", "lead_score": 88}],
                    daily_cap=80,
                    db_path=db_path,
                )
                self.assertEqual(res["status"], "not_configured")
                self.assertEqual(res["queried"], 0)
                self.assertEqual(res["challenges"], [])
            finally:
                for k, v in prev.items():
                    if v is not None:
                        os.environ[k] = v
                    else:
                        os.environ.pop(k, None)

    def test_serper_strictly_forbidden(self):
        with self.assertRaises(ValueError):
            run_cse_open_innovation_fallback([], use_serper=True)

    def test_tier1_filter_exact_query_and_strict_80_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "cse_cap.db")
            prev = {k: os.environ.get(k) for k in ("DATABASE_URL", "GOOGLE_CSE_API_KEY", "GOOGLE_CSE_CX", "SERPER_API_KEY")}
            os.environ["DATABASE_URL"] = ""
            os.environ["GOOGLE_CSE_API_KEY"] = "test-cse-key"
            os.environ["GOOGLE_CSE_CX"] = "test-cse-cx"
            os.environ["SERPER_API_KEY"] = "should-never-be-called"
            try:
                # Simular 79 pedidos já gastos hoje no Google CSE (resta apenas 1 até ao teto de 80)
                log_api_usage("google_cse", "search", cache_hit=False, credits_used=79, query_text="prior", db_path=db_path)
                self.assertEqual(get_daily_api_usage_count("google_cse", db_path=db_path), 79)

                leads = [
                    # Tier 2 (score 75 < 80) -> ignorado
                    {"id": 1, "country": "PT", "website": "https://tier2-pt.pt", "lead_score": 75},
                    # País fora de PT/ES/CH -> ignorado
                    {"id": 2, "country": "US", "website": "https://us-corp.com", "lead_score": 95},
                    # Tier 1 CH (score 92) -> deve ser consultado (80.º pedido)
                    {"id": 3, "country": "CH", "website": "https://alpinchem.ch", "lead_score": 92},
                    # Tier 1 ES (score 85) -> deve ser bloqueado pelo teto estrito de 80
                    {"id": 4, "country": "ES", "website": "https://iberplast.es", "lead_score": 85},
                ]

                fake_cse_resp = MagicMock()
                fake_cse_resp.status_code = 200
                fake_cse_resp.json.return_value = {
                    "items": [
                        {
                            "title": "Offene Innovation Challenge: Bio-Based Polymer Coatings",
                            "link": "https://alpinchem.ch/offene-innovation/polymer-coatings",
                            "snippet": (
                                "AlpinChem invites startups and R&D partners to co-create recyclable "
                                "bio-based polymer coatings and sustainable packaging materials for industrial pilot scale-up."
                            ),
                        }
                    ]
                }

                with patch("lead_discovery.connectors.requests.get", return_value=fake_cse_resp) as mock_get, \
                     patch("lead_discovery.connectors.requests.post") as mock_serper_post:
                    # Mesmo que alguém peça daily_cap=120, tem de ser capped estritamente em 80
                    res = run_cse_open_innovation_fallback(
                        leads,
                        daily_cap=120,
                        db_path=db_path,
                        fetch_page_details=False,
                        use_serper=False,
                    )
                    self.assertEqual(res["daily_cap"], CSE_OPEN_INNOVATION_DAILY_CAP)
                    self.assertEqual(mock_serper_post.call_count, 0)
                    self.assertEqual(mock_get.call_count, 1)
                    called_params = mock_get.call_args.kwargs["params"]
                    self.assertEqual(called_params["q"], build_cse_open_innovation_query("alpinchem.ch"))
                    self.assertEqual(
                        called_params["q"],
                        'site:alpinchem.ch ("open innovation" OR "challenge" OR "reto" OR "desafio")',
                    )
                    self.assertEqual(called_params["gl"], "ch")

                    self.assertEqual(res["queried"], 1)
                    self.assertEqual(res["skipped_quota"], 1)
                    self.assertEqual(res["quota_used_after"], 80)
                    self.assertEqual(len(res["challenges"]), 1)
                    self.assertEqual(res["challenges"][0]["lead_id"], 3)
                    self.assertEqual(res["challenges"][0]["signal_type"], OPEN_INNOVATION_SIGNAL_TYPE)
            finally:
                for k, v in prev.items():
                    if v is not None:
                        os.environ[k] = v
                    else:
                        os.environ.pop(k, None)


class TestPersistenceAndOrchestrator(unittest.TestCase):
    def test_persist_open_innovation_challenge_idempotency_and_score_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "persist_test.db")
            _create_minimal_leads_db(db_path)
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            conn.execute(
                "INSERT INTO leads (company_name, country, website, lead_score, tipo_dor_lead) VALUES (?, ?, ?, ?, ?)",
                ("Indústria Alfa", "PT", "https://alfa.pt", 72, "Pressão Regulatória"),
            )
            conn.execute(
                "INSERT INTO leads (company_name, country, website, lead_score, tipo_dor_lead) VALUES (?, ?, ?, ?, ?)",
                ("Swiss Beta AG", "CH", "https://beta.ch", 89, "I&D Ativo / Histórico"),
            )
            conn.commit()

            ensure_open_innovation_schema(conn)
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(leads)").fetchall()}
            self.assertIn("is_open_innovation", cols)

            challenge1 = {
                "source_name": SOURCE_NAME_SITEMAP,
                "title": "Desafio Embalagens Monomaterial Recicláveis",
                "excerpt": "Procuramos parceiros de I&D para substituir filmes multicamada por revestimentos barreira recicláveis em embalagem alimentar.",
                "source_url": "https://alfa.pt/inovacao-aberta/monomaterial",
            }
            r1 = persist_open_innovation_challenge(conn, 1, challenge1)
            self.assertTrue(r1["updated"])
            self.assertTrue(r1["signal_created"])
            self.assertTrue(r1["bonus_applied"])
            self.assertEqual(r1["previous_score"], 72)
            self.assertEqual(r1["new_score"], 92)

            # Repetir o mesmo desafio: upsert idempotente, NÃO soma +20 outra vez
            r2 = persist_open_innovation_challenge(conn, 1, challenge1)
            self.assertTrue(r2["updated"])
            self.assertFalse(r2["signal_created"])
            self.assertTrue(r2["signal_updated"])
            self.assertFalse(r2["bonus_applied"])
            self.assertEqual(r2["new_score"], 92)

            # Segundo desafio diferente para a mesma lead: cria novo sinal mas NÃO soma +20 outra vez
            challenge2 = {
                "source_name": SOURCE_NAME_WEBSITE,
                "title": "Desafio Adesivos Compostáveis",
                "excerpt": "Chamamento aberto para formulações de adesivos industriais biodegradáveis livres de solventes orgânicos.",
                "source_url": "https://alfa.pt/inovacao-aberta/adesivos",
            }
            r3 = persist_open_innovation_challenge(conn, 1, challenge2)
            self.assertTrue(r3["signal_created"])
            self.assertFalse(r3["bonus_applied"])
            self.assertEqual(r3["new_score"], 92)

            lead1 = conn.execute(
                "SELECT lead_score, is_open_innovation, tipo_dor_lead FROM leads WHERE id = 1"
            ).fetchone()
            self.assertEqual(lead1["lead_score"], 92)
            self.assertEqual(lead1["is_open_innovation"], 1)
            self.assertEqual(lead1["tipo_dor_lead"], "Dor Explícita")

            sigs1 = conn.execute(
                "SELECT signal_type, title FROM lead_signals WHERE lead_id = 1"
            ).fetchall()
            self.assertEqual(len(sigs1), 2)
            self.assertTrue(all(s["signal_type"] == OPEN_INNOVATION_SIGNAL_TYPE for s in sigs1))

            # Lead 2 com score 89 -> +20 capped estritamente a 100
            r_beta = persist_open_innovation_challenge(conn, 2, challenge1)
            self.assertEqual(r_beta["new_score"], 100)
            lead2 = conn.execute(
                "SELECT lead_score, is_open_innovation, tipo_dor_lead FROM leads WHERE id = 2"
            ).fetchone()
            self.assertEqual(lead2["lead_score"], 100)
            self.assertEqual(lead2["is_open_innovation"], 1)
            self.assertEqual(lead2["tipo_dor_lead"], "Dor Explícita")
            conn.close()

    def test_scan_indexed_leads_orchestrator_end_to_end_and_dry_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "orch_test.db")
            _create_minimal_leads_db(db_path)
            conn = sqlite3.connect(db_path)
            conn.executemany(
                "INSERT INTO leads (company_name, country, website, lead_score, tipo_dor_lead) VALUES (?, ?, ?, ?, ?)",
                [
                    ("PackPT S.A.", "PT", "https://packpt.pt", 75, "I&D Ativo / Histórico"),
                    ("HelvetiaChem AG", "CH", "https://helvetiachem.ch", 85, "I&D Ativo / Histórico"),
                    ("LowScore ES", "ES", "https://lowes.es", 50, "Pressão Regulatória"),
                ],
            )
            conn.commit()
            conn.close()

            prev = {k: os.environ.get(k) for k in ("DATABASE_URL", "GOOGLE_CSE_API_KEY", "GOOGLE_CSE_CX")}
            os.environ["DATABASE_URL"] = ""
            os.environ["GOOGLE_CSE_API_KEY"] = "key-ok"
            os.environ["GOOGLE_CSE_CX"] = "cx-ok"
            try:
                def async_handler(request: httpx.Request) -> httpx.Response:
                    u = str(request.url)
                    if u == "https://packpt.pt/sitemap.xml":
                        xml = """<urlset><url><loc>https://packpt.pt/open-innovation</loc></url></urlset>"""
                        return httpx.Response(200, text=xml, headers={"content-type": "application/xml"})
                    if u == "https://packpt.pt/":
                        return httpx.Response(200, text="<html><body>Home</body></html>", headers={"content-type": "text/html"})
                    if u == "https://packpt.pt/open-innovation":
                        html = """<html><body><main>
                          <h1>Open Innovation Challenge: Compostable Barrier Films</h1>
                          <p>We invite startups and materials labs to co-create compostable bio-based polymer films with high moisture barrier for food packaging applications.</p>
                        </main></body></html>"""
                        return httpx.Response(200, text=html, headers={"content-type": "text/html"})
                    return httpx.Response(404)

                fake_cse = MagicMock()
                fake_cse.status_code = 200
                fake_cse.json.return_value = {
                    "items": [
                        {
                            "title": "Tech Scouting: Sustainable Coatings & Bio-Resins",
                            "link": "https://helvetiachem.ch/tech-scouting",
                            "snippet": (
                                "HelvetiaChem Open Innovation program seeks R&D partners and startups "
                                "developing PFAS-free chemical coatings and recyclable biopolymer formulations."
                            ),
                        }
                    ]
                }

                with patch("lead_discovery.connectors.requests.get", return_value=fake_cse):
                    # 1. dry_run=True não altera BD
                    dry_res = scan_indexed_leads_open_innovation(
                        countries=("PT", "ES", "CH"),
                        min_score=65,
                        run_cse_fallback=True,
                        dry_run=True,
                        db_path=db_path,
                        retry_delay=0.0,
                        transport=httpx.MockTransport(async_handler),
                        fetch_cse_page_details=False,
                    )
                    self.assertTrue(dry_res["dry_run"])
                    self.assertEqual(dry_res["leads_selected"], 2)
                    self.assertEqual(dry_res["challenges_found_direct"], 1)
                    self.assertEqual(dry_res["challenges_found_cse"], 1)
                    self.assertEqual(dry_res["challenges_total"], 2)
                    self.assertEqual(dry_res["leads_updated"], 0)

                    # 2. dry_run=False persiste os 2 desafios e recalibra scores (reaproveitando cache do crawler!)
                    live_res = scan_indexed_leads_open_innovation(
                        countries=("PT", "ES", "CH"),
                        min_score=65,
                        run_cse_fallback=True,
                        dry_run=False,
                        db_path=db_path,
                        retry_delay=0.0,
                        transport=httpx.MockTransport(async_handler),
                        fetch_cse_page_details=False,
                    )
                    self.assertFalse(live_res["dry_run"])
                    self.assertEqual(live_res["domains_cache_hit"], 2)
                    self.assertEqual(live_res["leads_updated"], 2)
                    self.assertEqual(live_res["signals_persisted"], 2)

                conn = sqlite3.connect(db_path)
                conn.row_factory = sqlite3.Row
                rows = {r["id"]: dict(r) for r in conn.execute("SELECT id, lead_score, is_open_innovation, tipo_dor_lead FROM leads").fetchall()}
                self.assertEqual(rows[1]["is_open_innovation"], 1)
                self.assertEqual(rows[1]["lead_score"], 95)
                self.assertEqual(rows[1]["tipo_dor_lead"], "Dor Explícita")
                self.assertEqual(rows[2]["is_open_innovation"], 1)
                self.assertEqual(rows[2]["lead_score"], 100)
                self.assertEqual(rows[2]["tipo_dor_lead"], "Dor Explícita")
                self.assertEqual(rows[3]["is_open_innovation"], 0)
                self.assertEqual(rows[3]["lead_score"], 50)
                conn.close()
            finally:
                for k, v in prev.items():
                    if v is not None:
                        os.environ[k] = v
                    else:
                        os.environ.pop(k, None)


if __name__ == "__main__":
    unittest.main()
