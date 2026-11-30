"""
Testes unitários para `backend/lead_discovery/open_innovation_portals.py`.

Cobertura:
1. Contrato partilhado (`OPEN_INNOVATION_SIGNAL_TYPE`, coluna `is_open_innovation` idempotente PG/SQLite).
2. Parsers reais (EEN HTML `TRPT`/`TRES`/`TRCH`/`RDRES`, EEN RSS, HTML anti-boilerplate
   CH/ES/PT, WP-JSON, SusChem InnogetCloud) + exclusão de fora-de-escopo e retalho puro.
3. Cache SQL obrigatória (`scientific_cache` + `api_usage_logs`) e ZERO dependência de Serper.dev.
4. Resiliência a erros HTTP/rede/TLS sem falhas.
5. Match automático (domínio raiz, nome canónico, país + tokens nucleares, menção em texto).
6. Porta de Admissão Industrial + ZERO criação de associações/portais/universidades/retalho como leads.
7. Upsert idempotente de sinal `Desafio de Inovação Aberta Ativo`, `is_open_innovation = 1`,
   `tipo_dor_lead = 'Dor Explícita'` e bónus `+20` em `lead_score` (capped em `100`, sem duplicar).
8. Orquestrador `run_open_innovation_portals` (dry_run e persistência real + `unmatched_portal_challenges`).
"""
from __future__ import annotations

import inspect
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import httpx

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from db_core import get_db_connection
from lead_discovery import open_innovation_portals as oip
from lead_discovery.open_innovation_portals import (
    OPEN_INNOVATION_SIGNAL_TYPE,
    ensure_open_innovation_schema,
    fetch_ch_open_innovation_portals,
    fetch_een_technology_requests,
    fetch_es_open_innovation_portals,
    fetch_pt_open_innovation_portals,
    is_blocked_portal_or_institution,
    is_boilerplate_text,
    is_science351_relevant,
    match_or_create_lead_for_portal_challenge,
    parse_een_partnering_html,
    parse_een_rss_xml,
    parse_html_challenge_sections,
    parse_suschem_innoget_html,
    parse_wp_json_posts,
    run_open_innovation_portals,
)
from scientific_engine.cache import get_cached, init_scientific_tables


def _init_minimal_test_db(db_path: str) -> None:
    """Cria schema mínimo de `leads` (sem `is_open_innovation` inicialmente) e `lead_signals`."""
    conn = get_db_connection(db_path)
    c = conn.cursor()
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS leads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_name TEXT NOT NULL,
            nif TEXT,
            cae TEXT,
            cae_description TEXT,
            country TEXT DEFAULT 'PT',
            city TEXT,
            website TEXT,
            size_employees TEXT,
            primary_directive TEXT NOT NULL,
            regulatory_trigger TEXT,
            regulatory_deadline TEXT,
            urgency_level TEXT DEFAULT 'Média',
            substrate_material TEXT,
            technical_challenge TEXT,
            target_trl TEXT DEFAULT 'TRL 4-6',
            estimated_budget REAL DEFAULT 25000.0,
            contact_name TEXT,
            contact_role TEXT,
            contact_email TEXT,
            lead_score INTEGER DEFAULT 68,
            status TEXT DEFAULT 'Novo',
            sifide_rate REAL DEFAULT 0.825,
            signal_origin TEXT DEFAULT 'Benchmark Regulatório',
            sector TEXT DEFAULT '',
            problem_summary TEXT DEFAULT '',
            problem_category TEXT DEFAULT '',
            created_at TEXT,
            updated_at TEXT
        )
        """
    )
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS lead_signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lead_id INTEGER NOT NULL,
            signal_type TEXT NOT NULL,
            source_name TEXT NOT NULL,
            title TEXT NOT NULL,
            excerpt TEXT,
            source_url TEXT,
            detected_at TEXT NOT NULL,
            UNIQUE (lead_id, source_url, title)
        )
        """
    )
    conn.commit()
    conn.close()
    init_scientific_tables(db_path=db_path)


SAMPLE_EEN_HTML = """
<html><body>
  <article class="ecl-card">
    <div class="ecl-card__body">
      <div class="ecl-content-block">
        <span>Technology request</span> <span>TRCH20250123005</span>
        <div class="ecl-content-block__title">
          <a class="ecl-link" href="/partnering-opportunities/swiss-company-seeks-food-side-streams-biopolymers">
            Swiss company seeks food-side-streams suppliers to turn waste into innovative biopolymers
          </a>
        </div>
        <p class="ecl-content-block__description">
          A Swiss industrial materials company is looking for European partners to valorize agricultural side-streams into biodegradable packaging biopolymers.
        </p>
      </div>
    </div>
  </article>
  <article class="ecl-card">
    <div class="ecl-card__body">
      <div class="ecl-content-block">
        <span>Technology request</span> <span>TRCH20260608023</span>
        <div class="ecl-content-block__title">
          <a class="ecl-link" href="/partnering-opportunities/manufacturers-rubber-devulcanization">
            Manufacturers of rubber products sought for co-development of sustainable and circular devulcanization of waste materials
          </a>
        </div>
        <p class="ecl-content-block__description">
          Swiss elastomer manufacturer looking for technical partners in sustainable rubber devulcanization and circular polymer compounding.
        </p>
      </div>
    </div>
  </article>
  <article class="ecl-card">
    <div class="ecl-card__body">
      <div class="ecl-content-block">
        <span>Technology request</span> <span>TRES20261019019</span>
        <div class="ecl-content-block__title">
          <a class="ecl-link" href="/partnering-opportunities/unreal-engine-5-videogame">
            Collaboration Opportunity: Unreal Engine 5 Blueprint Experts Wanted for AA Videogame
          </a>
        </div>
        <p class="ecl-content-block__description">
          Gaming studio in Spain looking for Unreal Engine 5 developers for an upcoming videogame launch.
        </p>
      </div>
    </div>
  </article>
  <article class="ecl-card">
    <div class="ecl-card__body">
      <div class="ecl-content-block">
        <span>Research &amp; Development Request</span> <span>RDRES20261106012</span>
        <div class="ecl-content-block__title">
          <a class="ecl-link" href="/partnering-opportunities/eco-design-paper-machines-cellulose">
            Project ENERATIC: Eco-design and bio-barrier coatings for industrial paper and cardboard packaging
          </a>
        </div>
        <p class="ecl-content-block__description">
          Spanish industrial consortium searching for R&amp;D partners in PFAS-free hydrophobic coatings for cellulose packaging substrates.
        </p>
      </div>
    </div>
  </article>
  <article class="ecl-card">
    <div class="ecl-card__body">
      <div class="ecl-content-block">
        <span>Technology request</span> <span>TRPT20260605029</span>
        <div class="ecl-content-block__title">
          <a class="ecl-link" href="/partnering-opportunities/pt-company-feed-formulations">
            PT Company is looking for partners able to test bio-based feed formulations and natural additives
          </a>
        </div>
        <p class="ecl-content-block__description">
          Portuguese agroindustrial producer seeks technical formulation partners for sustainable bio-based feed additives and encapsulation.
        </p>
      </div>
    </div>
  </article>
  <article class="ecl-card">
    <div class="ecl-card__body">
      <div class="ecl-content-block">
        <span>Technology request</span> <span>TRDE20260930017</span>
        <div class="ecl-content-block__title">
          <a class="ecl-link" href="/partnering-opportunities/german-polymer-coating">
            German company seeks polymer barrier coatings
          </a>
        </div>
        <p class="ecl-content-block__description">
          Industrial polymer coating request from Germany (must be excluded when countries=(PT,ES,CH)).
        </p>
      </div>
    </div>
  </article>
</body></html>
"""

SAMPLE_EEN_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <title>Enterprise Europe Network</title>
  <item>
    <title>TRPT20261112001 - Circular biopolymer coating for food packaging</title>
    <link>https://een.ec.europa.eu/partnering-opportunities/trpt-circular-biopolymer</link>
    <description>Portuguese packaging converter seeks PFAS-free biopolymer barrier coatings compliant with PPWR.</description>
  </item>
  <item>
    <title>TRIT20261112002 - Italian polymer request</title>
    <link>https://een.ec.europa.eu/partnering-opportunities/trit-polymer</link>
    <description>Should be filtered out because IT is not in PT/ES/CH.</description>
  </item>
</channel></rss>
"""

SAMPLE_BONDALTI_HTML = """
<html>
  <head><title>Bondalti | Impact Lab</title></head>
  <body>
    <header><nav><a href="/en">Home</a><a href="/contact">Contact us</a></nav></header>
    <div class="cookie-banner"><h3>Cookies Settings</h3><p>Accept all cookies to browse this site.</p></div>
    <main>
      <section>
        <h2>Innovation Challenges</h2>
        <p>The search for new innovative chemical opportunities at Bondalti is endless. Co-create circular chemical processes and materials with us.</p>
      </section>
      <section>
        <h3>E-Nox // Valorization of materials and circular models</h3>
        <p>Development of an innovative chemical technology that allows the revalorization of by-product materials from industrial nitric acid production into value-added polymers.</p>
      </section>
    </main>
    <footer><p>All rights reserved Bondalti 2026</p></footer>
  </body>
</html>
"""

SAMPLE_KICKSTART_HTML = """
<html><body>
  <nav><h2>Navigation</h2><p>Skip to main content</p></nav>
  <main>
    <section>
      <h2>IKEA Switzerland: waste to resource</h2>
      <p>Retail store furniture take-back initiative with IKEA Switzerland for circular retail operations.</p>
    </section>
    <section>
      <h2>Coop &amp; Migros Retail Packaging Showcase</h2>
      <p>Pure retail supermarket pilot for consumer shelves in Switzerland.</p>
    </section>
    <section>
      <h2>Circular Industrial Packaging &amp; Biopolymer Barrier Challenge</h2>
      <p>Open innovation challenge targeting recyclable monomaterial packaging, PFAS-free barrier coatings and industrial polymer circularity for Swiss manufacturers.</p>
    </section>
    <section>
      <h2>News about the Innovation Booster</h2>
      <p>Stay informed with our monthly newsletter and events calendar for members.</p>
    </section>
  </main>
</body></html>
"""

SAMPLE_SUSCHEM_INNOGET_HTML = """
<html><body>
  <div class="offer-card">
    <a href="https://www.innoget.com/technology-offers/furacure-pfa-bio-based-polymers-from-biomass">
      FuraCure PFA: Bio-based poly-furfural alcohol polymers and resins derived from biomass
    </a>
    <p>Open innovation call for chemical manufacturers developing bio-based thermoset resins and coatings with low VOC emissions.</p>
  </div>
  <div class="offer-card">
    <a href="https://www.innoget.com/technology-offers/clinical-drug-discovery-hdac">
      First-in-human clinical trial HDAC drug candidate
    </a>
    <p>Clinical oncology trial outside materials scope.</p>
  </div>
</body></html>
"""


class TestOpenInnovationPortals(unittest.TestCase):
    def test_contract_constants_and_zero_serper(self):
        self.assertEqual(OPEN_INNOVATION_SIGNAL_TYPE, "Desafio de Inovação Aberta Ativo")
        source_code = inspect.getsource(oip)
        self.assertNotIn("google.serper.dev", source_code.lower())
        self.assertNotIn("serper_search", source_code.lower())
        self.assertNotIn("serper_api_key", source_code.lower())

    def test_ensure_open_innovation_schema_idempotent_sqlite_and_pg(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "schema_test.db")
            _init_minimal_test_db(db_path)
            conn = get_db_connection(db_path)
            try:
                ensure_open_innovation_schema(conn)
                # Segunda chamada deve ser 100% idempotente
                ensure_open_innovation_schema(conn)
                c = conn.cursor()
                c.execute("PRAGMA table_info(leads)")
                cols = {row["name"] for row in c.fetchall()}
                self.assertIn("is_open_innovation", cols)
                self.assertIn("tipo_dor_lead", cols)
            finally:
                conn.close()

        # Verificar ramo PostgreSQL com stub PgConnectionWrapper
        executed_sql = []

        class FakePgCursor:
            def execute(self, sql, params=None):
                executed_sql.append(sql)

        class FakePgConn:
            def cursor(self):
                return FakePgCursor()

        ensure_open_innovation_schema(FakePgConn())
        self.assertTrue(
            any("ADD COLUMN IF NOT EXISTS is_open_innovation INTEGER DEFAULT 0" in s for s in executed_sql)
        )

    def test_parse_een_partnering_html_and_rss(self):
        items = parse_een_partnering_html(SAMPLE_EEN_HTML, allowed_countries=("PT", "ES", "CH"))
        refs = {it["reference_code"] for it in items}
        # Deve incluir TRCH biopolímeros, TRCH borracha, RDRES papel/PFAS-free e TRPT formulações
        self.assertIn("TRCH20250123005", refs)
        self.assertIn("TRCH20260608023", refs)
        self.assertIn("RDRES20261106012", refs)
        self.assertIn("TRPT20260605029", refs)
        # Deve excluir gaming (TRES Unreal Engine) e país fora da lista (TRDE)
        self.assertNotIn("TRES20261019019", refs)
        self.assertNotIn("TRDE20260930017", refs)
        for it in items:
            self.assertEqual(it["signal_type"], OPEN_INNOVATION_SIGNAL_TYPE)
            self.assertEqual(it["company_name"], "")
            self.assertTrue(it["source_url"].startswith("https://een.ec.europa.eu/"))

        rss_items = parse_een_rss_xml(SAMPLE_EEN_RSS, allowed_countries=("PT", "ES", "CH"))
        self.assertEqual(len(rss_items), 1)
        self.assertEqual(rss_items[0]["reference_code"], "TRPT20261112001")
        self.assertEqual(rss_items[0]["country"], "PT")

    def test_parse_html_anti_boilerplate_and_retail_exclusion(self):
        # Bondalti: remove header/nav/footer/cookie banner e extrai desafios reais
        bondalti_items = parse_html_challenge_sections(
            SAMPLE_BONDALTI_HTML,
            page_url="https://www.bondalti.com/en/tomorrow-matters/impact-lab",
            portal_id="pt_corp_bondalti",
            source_name="Bondalti Impact Lab (Open Innovation PT)",
            country="PT",
            company_name="Bondalti",
            company_website="https://www.bondalti.com",
            default_sector="Tintas, Resinas & Químicos",
        )
        self.assertEqual(len(bondalti_items), 2)
        titles = " | ".join(it["title"] for it in bondalti_items)
        self.assertIn("E-Nox", titles)
        self.assertNotIn("Cookies Settings", titles)

        # Kickstart CH: exclui Coop/Migros/IKEA retalho puro e headings boilerplate ("News about...")
        kickstart_items = parse_html_challenge_sections(
            SAMPLE_KICKSTART_HTML,
            page_url="https://www.kickstart-innovation.com/circular-economy-initiative",
            portal_id="kickstart_ch",
            source_name="Kickstart Innovation Circular Economy (CH)",
            country="CH",
            exclude_retail_mentions=True,
        )
        self.assertEqual(len(kickstart_items), 1)
        self.assertIn("Biopolymer Barrier Challenge", kickstart_items[0]["title"])
        self.assertTrue(is_boilerplate_text("Cookies Settings"))
        self.assertTrue(is_boilerplate_text("News about the Innovation Booster"))
        self.assertFalse(is_science351_relevant("Unreal Engine 5 Videogame", "Multiplayer shooter game"))

    def test_parse_wp_json_and_suschem_innoget(self):
        wp_posts = [
            {
                "title": {"rendered": "PACKNET lanza reto abierto en envases biodegradables y reciclaje PCR"},
                "excerpt": {"rendered": "<p>Convocatoria de innovación abierta para sustituir plásticos multicapa por envases monomaterial reciclables bajo PPWR.</p>"},
                "link": "https://packnet.es/reto-envases-biodegradables/",
            },
            {
                "title": {"rendered": "La Asamblea General de FIAB elige nuevo presidente"},
                "excerpt": {"rendered": "<p>Noticia institucional corporativa sin reto técnico ni convocatoria.</p>"},
                "link": "https://fiab.es/asamblea-general/",
            },
        ]
        parsed_wp = parse_wp_json_posts(
            wp_posts,
            portal_id="packnet_es",
            source_name="Packnet (ES)",
            country="ES",
            require_call_cue=True,
        )
        self.assertEqual(len(parsed_wp), 1)
        self.assertIn("PACKNET", parsed_wp[0]["title"])

        sc_items = parse_suschem_innoget_html(SAMPLE_SUSCHEM_INNOGET_HTML)
        self.assertEqual(len(sc_items), 1)
        self.assertIn("FuraCure PFA", sc_items[0]["title"])

    def test_sql_cache_hit_and_api_usage_logging(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "cache_test.db")
            _init_minimal_test_db(db_path)

            call_counter = {"count": 0}

            def fake_get_text(url, timeout=8.0, client=None):
                call_counter["count"] += 1
                return 200, SAMPLE_EEN_HTML, url, None

            with patch.object(oip, "_http_get_text", side_effect=fake_get_text):
                first = fetch_een_technology_requests(countries=("PT", "ES", "CH"), use_cache=True, db_path=db_path)
                self.assertEqual(len(first), 4)
                first_calls = call_counter["count"]
                self.assertGreater(first_calls, 0)

                # Segunda chamada deve vir 100% da cache SQL sem novas chamadas HTTP
                second = fetch_een_technology_requests(countries=("PT", "ES", "CH"), use_cache=True, db_path=db_path)
                self.assertEqual(len(second), 4)
                self.assertEqual(call_counter["count"], first_calls)

            conn = get_db_connection(db_path)
            try:
                c = conn.cursor()
                c.execute("SELECT cache_hit FROM api_usage_logs WHERE provider = 'een_portal' ORDER BY id ASC")
                hits = [int(r["cache_hit"]) for r in c.fetchall()]
                self.assertEqual(hits, [0, 1])
            finally:
                conn.close()

    def test_resilient_network_error_handling(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "err_test.db")
            _init_minimal_test_db(db_path)
            errors = []

            def fail_http(*args, **kwargs):
                return None, "", "https://example.invalid", "ConnectTimeout: timed out"

            def fail_json(*args, **kwargs):
                return None, None, "ConnectTimeout: timed out"

            with patch.object(oip, "_http_get_text", side_effect=fail_http), patch.object(
                oip, "_http_get_json", side_effect=fail_json
            ):
                ch_items = fetch_ch_open_innovation_portals(use_cache=False, db_path=db_path, errors_out=errors)
                es_items = fetch_es_open_innovation_portals(use_cache=False, db_path=db_path, errors_out=errors)
                pt_items = fetch_pt_open_innovation_portals(use_cache=False, db_path=db_path, errors_out=errors)

            self.assertEqual(ch_items, [])
            self.assertEqual(es_items, [])
            self.assertEqual(pt_items, [])
            self.assertGreater(len(errors), 5)

    def test_match_existing_lead_idempotent_bonus_and_cap_100(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "match_test.db")
            _init_minimal_test_db(db_path)
            conn = get_db_connection(db_path)
            try:
                c = conn.cursor()
                c.execute(
                    """
                    INSERT INTO leads (company_name, country, website, primary_directive, lead_score)
                    VALUES ('Bondalti Chemicals, S.A.', 'PT', 'https://www.bondalti.com', 'REACH', 74)
                    """
                )
                bondalti_id = int(c.lastrowid)
                c.execute(
                    """
                    INSERT INTO leads (company_name, country, website, primary_directive, lead_score)
                    VALUES ('Corticeira Amorim, SGPS, S.A.', 'PT', 'https://www.amorim.com', 'ESPR', 91)
                    """
                )
                amorim_id = int(c.lastrowid)
                conn.commit()

                # 1. Match por domínio raiz -> 74 + 20 = 94
                ch1 = {
                    "portal_id": "pt_corp_bondalti",
                    "source_name": "Bondalti Impact Lab (Open Innovation PT)",
                    "country": "PT",
                    "title": "E-Nox // Valorization of materials and circular models",
                    "excerpt": "Innovative chemical valorization of nitric acid production by-products into circular polymers.",
                    "source_url": "https://www.bondalti.com/en/tomorrow-matters/impact-lab",
                    "company_name": "Bondalti",
                    "company_website": "https://www.bondalti.com",
                }
                r1 = match_or_create_lead_for_portal_challenge(conn, ch1)
                self.assertEqual(r1["status"], "matched")
                self.assertEqual(r1["lead_id"], bondalti_id)
                self.assertEqual(r1["score_update"]["new_score"], 94)
                self.assertEqual(r1["score_update"]["bonus_applied"], 20)

                # 2. Repetir o mesmo ou segundo desafio na mesma lead NÃO deve somar +20 outra vez!
                ch1_second = {**ch1, "title": "Green Hydrogen Chemical Co-Creation Challenge"}
                r1_dup = match_or_create_lead_for_portal_challenge(conn, ch1_second)
                self.assertEqual(r1_dup["status"], "matched")
                self.assertEqual(r1_dup["score_update"]["new_score"], 94)
                self.assertEqual(r1_dup["score_update"]["bonus_applied"], 0)

                # 3. Lead com score 91 + 20 deve fazer cap em 100 e atualizar tipo_dor_lead + is_open_innovation
                ch2 = {
                    "portal_id": "pt_corp_amorim",
                    "source_name": "Corticeira Amorim (Innovation Challenges PT)",
                    "country": "PT",
                    "title": "Bio-based coatings for cork composite stoppers",
                    "excerpt": "Open innovation challenge on PFAS-free and isocyanate-free coatings for cork composites.",
                    "source_url": "https://www.amorim.com/en/innovation/coatings",
                    "company_name": "Corticeira Amorim",
                    "company_website": "",
                }
                r2 = match_or_create_lead_for_portal_challenge(conn, ch2)
                self.assertEqual(r2["status"], "matched")
                self.assertEqual(r2["lead_id"], amorim_id)
                self.assertEqual(r2["score_update"]["new_score"], 100)

                c.execute("SELECT lead_score, is_open_innovation, tipo_dor_lead FROM leads WHERE id = ?", (amorim_id,))
                row = c.fetchone()
                self.assertEqual(int(row["lead_score"]), 100)
                self.assertEqual(int(row["is_open_innovation"]), 1)
                self.assertEqual(row["tipo_dor_lead"], "Dor Explícita")

                c.execute("SELECT COUNT(*) AS cnt FROM lead_signals WHERE lead_id = ? AND signal_type = ?", (bondalti_id, OPEN_INNOVATION_SIGNAL_TYPE))
                self.assertEqual(int(c.fetchone()["cnt"]), 2)
            finally:
                conn.close()

    def test_industrial_admission_and_zero_associations_or_retail_created(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "admission_test.db")
            _init_minimal_test_db(db_path)
            conn = get_db_connection(db_path)
            try:
                # 1. Associações, portais, centros tecnológicos, universidades, consultoras e retalho puro -> ZERO leads!
                forbidden_promoters = [
                    ("Packnet", "https://packnet.es", "ES"),
                    ("ANI - Agência Nacional de Inovação", "https://ani.pt", "PT"),
                    ("Ecoembes", "https://www.thecircularlab.com", "ES"),
                    ("Innosuisse", "https://www.innosuisse.admin.ch", "CH"),
                    ("Universidade de Aveiro", "https://ua.pt", "PT"),
                    ("AIMPLAS", "https://aimplas.es", "ES"),
                    ("Deloitte Consulting", "https://deloitte.ch", "CH"),
                    ("Coop Genossenschaft", "https://coop.ch", "CH"),
                    ("Migros", "https://migros.ch", "CH"),
                ]
                for cname, web, ctry in forbidden_promoters:
                    self.assertTrue(
                        is_blocked_portal_or_institution(cname, web) or cname in ("Universidade de Aveiro", "AIMPLAS", "Deloitte Consulting")
                    )
                    res = match_or_create_lead_for_portal_challenge(
                        conn,
                        {
                            "portal_id": "test_portal",
                            "source_name": "Portal Test",
                            "country": ctry,
                            "title": "Circular biopolymer packaging challenge",
                            "excerpt": "Open innovation call on recyclable packaging materials and PFAS-free coatings.",
                            "source_url": f"{web}/challenge",
                            "company_name": cname,
                            "company_website": web,
                        },
                    )
                    self.assertEqual(res["status"], "rejected_non_industrial", f"Deveria rejeitar {cname}")

                # 2. Desafio anónimo EEN (TRCH*) sem empresa explícita -> unmatched, ZERO criação na tabela leads
                res_een = match_or_create_lead_for_portal_challenge(
                    conn,
                    {
                        "portal_id": "een",
                        "source_name": "Enterprise Europe Network (EEN)",
                        "country": "CH",
                        "reference_code": "TRCH20250123005",
                        "title": "[TRCH20250123005] Swiss company seeks food-side-streams suppliers for biopolymers",
                        "excerpt": "Anonymous Swiss manufacturer seeking biopolymer raw material valorization partners.",
                        "source_url": "https://een.ec.europa.eu/partnering-opportunities/trch20250123005",
                        "company_name": "",
                        "company_website": "",
                    },
                )
                self.assertEqual(res_een["status"], "unmatched")

                c = conn.cursor()
                c.execute("SELECT COUNT(*) AS cnt FROM leads")
                self.assertEqual(int(c.fetchone()["cnt"]), 0)

                # 3. Fabricante industrial real válido -> ADMITIDO e criado com is_open_innovation = 1 e bónus +20
                res_ind = match_or_create_lead_for_portal_challenge(
                    conn,
                    {
                        "portal_id": "es_corp",
                        "source_name": "Open Innovation Reto Industrial ES",
                        "country": "ES",
                        "title": "Reto de envases monomaterial reciclables con barrera libre de PFAS",
                        "excerpt": "Fabricante industrial de envases plásticos busca socios químicos para recubrimientos barrera PPWR.",
                        "source_url": "https://polimerosibericos.es/reto-open-innovation",
                        "company_name": "Polímeros Ibéricos, S.L.",
                        "company_website": "https://polimerosibericos.es",
                        "sector": "Embalagens & Plásticos",
                    },
                )
                self.assertEqual(res_ind["status"], "created")
                self.assertIsNotNone(res_ind["lead_id"])

                c.execute("SELECT company_name, country, is_open_innovation, tipo_dor_lead, lead_score FROM leads")
                rows = c.fetchall()
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["company_name"], "Polímeros Ibéricos, S.L.")
                self.assertEqual(rows[0]["country"], "ES")
                self.assertEqual(int(rows[0]["is_open_innovation"]), 1)
                self.assertEqual(rows[0]["tipo_dor_lead"], "Dor Explícita")
                self.assertEqual(int(rows[0]["lead_score"]), 92)
            finally:
                conn.close()

    def test_run_open_innovation_portals_orchestrator_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "orch_test.db")
            _init_minimal_test_db(db_path)

            conn = get_db_connection(db_path)
            try:
                c = conn.cursor()
                c.execute(
                    """
                    INSERT INTO leads (company_name, country, website, primary_directive, lead_score)
                    VALUES ('Bondalti Chemicals, S.A.', 'PT', 'https://www.bondalti.com', 'REACH', 70)
                    """
                )
                conn.commit()
            finally:
                conn.close()

            def mock_get_text(url, timeout=8.0, client=None):
                if "een.ec.europa.eu" in url:
                    return 200, SAMPLE_EEN_HTML, url, None
                if "bondalti.com" in url:
                    return 200, SAMPLE_BONDALTI_HTML, url, None
                if "kickstart-innovation.com" in url:
                    return 200, SAMPLE_KICKSTART_HTML, url, None
                if "innogetcloud.com" in url:
                    return 200, SAMPLE_SUSCHEM_INNOGET_HTML, url, None
                return 404, "", url, "HTTP 404"

            def mock_get_json(url, timeout=8.0, client=None):
                if "packnet.es" in url:
                    return 200, [
                        {
                            "title": {"rendered": "Reto PACKNET de reciclabilidad química en envases flexibles"},
                            "excerpt": {"rendered": "<p>Convocatoria abierta para desarrollar soluciones barrera reciclables en envases plásticos.</p>"},
                            "link": "https://packnet.es/reto-envases-flexibles/",
                        }
                    ], None
                return 404, None, "HTTP 404"

            with patch.object(oip, "_http_get_text", side_effect=mock_get_text), patch.object(
                oip, "_http_get_json", side_effect=mock_get_json
            ):
                # 1. Dry-run não altera BD
                dry_report = run_open_innovation_portals(
                    countries=("PT", "ES", "CH"),
                    dry_run=True,
                    use_cache=False,
                    db_path=db_path,
                )
                self.assertEqual(dry_report["status"], "ok")
                self.assertTrue(dry_report["dry_run"])
                self.assertGreaterEqual(dry_report["total_challenges_fetched"], 7)
                self.assertGreaterEqual(dry_report["matched_existing_leads"], 1)
                self.assertGreaterEqual(dry_report["unmatched_count"], 5)

                conn = get_db_connection(db_path)
                try:
                    c = conn.cursor()
                    c.execute("SELECT COUNT(*) AS cnt FROM lead_signals")
                    self.assertEqual(int(c.fetchone()["cnt"]), 0)
                finally:
                    conn.close()

                # 2. Execução real persiste sinal em Bondalti, atualiza score 70 -> 90 e guarda unmatched em cache
                live_report = run_open_innovation_portals(
                    countries=("PT", "ES", "CH"),
                    dry_run=False,
                    use_cache=True,
                    db_path=db_path,
                )
                self.assertEqual(live_report["status"], "ok")
                self.assertGreaterEqual(live_report["matched_existing_leads"], 1)
                self.assertEqual(live_report["created_new_leads"], 0)
                self.assertIn("een", live_report["by_portal"])
                self.assertIn("pt_corp_bondalti", live_report["by_portal"])
                self.assertIn("PT", live_report["by_country"])
                self.assertIn("ES", live_report["by_country"])
                self.assertIn("CH", live_report["by_country"])

            conn = get_db_connection(db_path)
            try:
                c = conn.cursor()
                c.execute("SELECT lead_score, is_open_innovation, tipo_dor_lead FROM leads WHERE company_name LIKE 'Bondalti%'")
                row = c.fetchone()
                self.assertEqual(int(row["lead_score"]), 90)
                self.assertEqual(int(row["is_open_innovation"]), 1)
                self.assertEqual(row["tipo_dor_lead"], "Dor Explícita")
                # Garantir que nenhuma associação/portal (Packnet, Kickstart, EEN) entrou em leads
                c.execute("SELECT COUNT(*) AS cnt FROM leads")
                self.assertEqual(int(c.fetchone()["cnt"]), 1)
            finally:
                conn.close()

            cached_unmatched = get_cached("open_innovation_unmatched_report", "latest::CH,ES,PT", db_path=db_path)
            self.assertIsNotNone(cached_unmatched)
            self.assertGreaterEqual(cached_unmatched["count"], 5)


if __name__ == "__main__":
    unittest.main()
