"""Testes de QA & Integração para o Dashboard Geral (`GET /api/dashboard/overview` e `GET /api/leads?missing_dm=1`)."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import server
from analytics import get_executive_dashboard_overview
from db_core import get_database_runtime_status, get_db_connection
from lead_discovery.enrichment import init_enrichment_tables
from lead_discovery.scanner import init_lead_discovery_tables
from scientific_engine.cache import init_scientific_tables, log_api_usage


EXPECTED_FUNNEL_STAGES = [
    "Novo",
    "RAG Gerado",
    "Validado Cientistas",
    "Proposta CPQ Gerada",
]

EXPECTED_LEAD_SOURCE_CATEGORIES = {
    "Diretórios & Clústeres ES",
    "BDNS / PERTE / CDTI (ES)",
    "Relatórios ESG/PDFs",
    "Seed List PT",
    "Consórcios & Associações PT",
    "PRR / Portugal 2030",
    "Patentes OEPM / EPO",
    "Expositores Feiras ES",
    "Centros Tecnológicos ES",
    "Clústeres & Associações CH",
    "ARAMIS / Innosuisse CH",
    "Swissreg / Patentes CH",
    "Vagas Técnicas CH",
    "CORDIS UE",
    "Vagas Técnicas (LinkedIn/Net-Empregos)",
    "Serper.dev",
}

EXPECTED_SCIENTIFIC_DB_IDS = [
    "openalex",
    "semantic_scholar",
    "crossref",
    "pubchem",
    "europe_pmc",
    "arxiv",
    "epo_ops",
    "digital_csic",
    "oepm_invenes",
    "cordis_eu",
    "aramis_ch",
    "eth_research",
    "dora_lib4ri",
    "infoscience_epfl",
    "zenodo",
    "wipo_patentscope",
    "swissreg_ipi",
    "nist_webbook",
    "echa_reach",
    "efsa_openfoodtox",
    "rcaap_pt",
    "fraunhofer_publica",
    "core_api",
    "uspto_patentsview",
    "cameo_clp",
]


def _create_empty_leads_schema(db_path: str) -> None:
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
            contact_phone TEXT,
            contact_linkedin TEXT,
            lead_score INTEGER DEFAULT 50,
            status TEXT DEFAULT 'Novo',
            notes TEXT,
            scientist_approved INTEGER DEFAULT 0,
            scientist_name TEXT,
            scientist_notes TEXT,
            bench_hours INTEGER DEFAULT 80,
            technician_hours INTEGER DEFAULT 60,
            consumables_cost REAL DEFAULT 4500.0,
            proposal_discount REAL DEFAULT 0.0,
            sifide_rate REAL DEFAULT 0.825,
            proposal_generated INTEGER DEFAULT 0,
            proposal_pdf_url TEXT,
            signal_origin TEXT DEFAULT 'Conta-Alvo Seed PT',
            sector TEXT DEFAULT '',
            problem_summary TEXT DEFAULT '',
            problem_category TEXT DEFAULT '',
            created_at TEXT,
            updated_at TEXT
        )
        """
    )
    conn.commit()
    conn.close()
    init_scientific_tables(db_path)
    init_lead_discovery_tables(db_path)
    init_enrichment_tables(db_path)


def _start_ephemeral_server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.ScienceHandler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, port


def _http_get_json(url: str):
    with urllib.request.urlopen(url, timeout=15) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


class TestDashboardOverview(unittest.TestCase):
    def _assert_overview_schema(self, data: dict, expect_epo_awaiting: bool = True) -> None:
        for key in (
            "engine",
            "filters",
            "available_sectors",
            "pipeline_overview",
            "lead_sources_audit",
            "contacts_waterfall_audit",
            "scientific_databases_health",
        ):
            self.assertIn(key, data, f"Chave de topo ausente: {key}")

        self.assertIn(data["engine"], ("postgresql", "sqlite"))
        self.assertIsInstance(data["available_sectors"], list)
        self.assertEqual(set(data["filters"].keys()), {"sector", "country", "date_from", "date_to"})

        # Módulo 1: pipeline_overview
        p = data["pipeline_overview"]
        for key in (
            "total_industrial_companies",
            "qualified_leads",
            "analyzed_leads_count",
            "viable_leads_count",
            "scientific_viability_rate",
            "estimated_pipeline_value",
            "potential_sifide_credit",
            "sector_distribution",
            "status_funnel",
        ):
            self.assertIn(key, p)

        ql = p["qualified_leads"]
        self.assertEqual(set(ql.keys()), {"total", "tier_1", "tier_2"})
        self.assertEqual(ql["total"], ql["tier_1"] + ql["tier_2"])

        funnel = p["status_funnel"]
        self.assertEqual([s["stage"] for s in funnel], EXPECTED_FUNNEL_STAGES)
        self.assertEqual(
            sum(s["leads_count"] for s in funnel),
            p["total_industrial_companies"],
        )
        cum_vals = [s["cumulative_count"] for s in funnel]
        self.assertEqual(cum_vals, sorted(cum_vals, reverse=True))
        for stage in funnel:
            self.assertEqual(set(stage.keys()), {"stage", "leads_count", "cumulative_count", "pct"})

        # Módulo 2: lead_sources_audit
        lsa = data["lead_sources_audit"]
        self.assertIn("total_signals", lsa)
        self.assertIn("signals_breakdown", lsa)
        self.assertIn("serper_efficiency", lsa)
        self.assertEqual(len(lsa["signals_breakdown"]), len(EXPECTED_LEAD_SOURCE_CATEGORIES))
        self.assertEqual(
            {item["source"] for item in lsa["signals_breakdown"]},
            EXPECTED_LEAD_SOURCE_CATEGORIES,
        )
        for item in lsa["signals_breakdown"]:
            self.assertEqual(set(item.keys()), {"source", "leads_count", "signals_count", "pct"})

        se = lsa["serper_efficiency"]
        for key in (
            "serper_live_calls",
            "postgres_cache_hits",
            "cache_hit_rate_pct",
            "credits_saved",
            "estimated_credits_remaining",
            "monthly_quota",
            "cached_queries_stored",
            "serper_configured",
        ):
            self.assertIn(key, se)

        # Módulo 3: contacts_waterfall_audit
        cwa = data["contacts_waterfall_audit"]
        self.assertGreaterEqual(len(cwa["source_breakdown"]), 4)
        for item in cwa["source_breakdown"]:
            self.assertEqual(set(item.keys()), {"source", "contacts_count", "leads_covered", "pct"})

        eq = cwa["email_quality"]
        self.assertIn("total_contacts", eq)
        for bucket in ("verified_public", "pattern_inferred_mx_ok", "unverified", "leads_without_technical_dm"):
            self.assertIn(bucket, eq)
            self.assertEqual(set(eq[bucket].keys()), {"count", "pct"})

        # Módulo 4: scientific_databases_health (20 conectores globais)
        sdh = data["scientific_databases_health"]
        dbs = sdh["databases"]
        self.assertEqual(len(dbs), 25)
        self.assertEqual([d["id"] for d in dbs], EXPECTED_SCIENTIFIC_DB_IDS)
        for db in dbs:
            self.assertEqual(
                set(db.keys()),
                {
                    "id",
                    "name",
                    "scope",
                    "status",
                    "status_reason",
                    "total_docs_compounds",
                    "queries_count",
                    "success_count",
                    "success_rate_pct",
                    "cache_entries",
                },
            )
            self.assertIn(db["status"], ("Ativo", "Rate Limited", "Awaiting Credentials"))

        epo = next(d for d in dbs if d["id"] == "epo_ops")
        if expect_epo_awaiting:
            self.assertEqual(epo["status"], "Awaiting Credentials")

        rq = sdh["rag_quality"]
        self.assertEqual(
            set(rq.keys()),
            {
                "total_rag_runs",
                "viable_candidates_count",
                "viable_candidates_rate_pct",
                "unique_dois_validated",
                "ghs_compounds_analyzed",
                "substrate_sector_blocks_avoided",
            },
        )

    def test_empty_tables_edge_case_direct_and_http(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "empty_dashboard.db")
            _create_empty_leads_schema(db_path)

            clean_env = dict(os.environ)
            for k in ("EPO_OPS_KEY", "EPO_OPS_SECRET", "EPO_OPS_CONSUMER_KEY", "EPO_OPS_CONSUMER_SECRET"):
                clean_env.pop(k, None)

            with patch.dict(os.environ, clean_env, clear=True):
                overview = get_executive_dashboard_overview(db_path=db_path)
                self._assert_overview_schema(overview, expect_epo_awaiting=True)
                self.assertEqual(overview["engine"], "sqlite")
                self.assertEqual(overview["pipeline_overview"]["total_industrial_companies"], 0)
                self.assertEqual(overview["pipeline_overview"]["scientific_viability_rate"], 0.0)
                self.assertEqual(overview["pipeline_overview"]["estimated_pipeline_value"], 0.0)
                self.assertEqual(overview["pipeline_overview"]["potential_sifide_credit"], 0.0)
                self.assertEqual(overview["lead_sources_audit"]["total_signals"], 0)
                self.assertEqual(overview["lead_sources_audit"]["serper_efficiency"]["cache_hit_rate_pct"], 0.0)
                self.assertEqual(overview["contacts_waterfall_audit"]["email_quality"]["total_contacts"], 0)
                self.assertEqual(
                    overview["contacts_waterfall_audit"]["email_quality"]["leads_without_technical_dm"]["count"],
                    0,
                )
                self.assertEqual(overview["scientific_databases_health"]["rag_quality"]["total_rag_runs"], 0)

                with patch.object(server, "DB_PATH", db_path):
                    httpd, port = _start_ephemeral_server()
                    try:
                        status, payload = _http_get_json(f"http://127.0.0.1:{port}/api/dashboard/overview")
                        self.assertEqual(status, 200)
                        self._assert_overview_schema(payload, expect_epo_awaiting=True)
                        self.assertEqual(payload["pipeline_overview"]["total_industrial_companies"], 0)

                        status_leads, leads_payload = _http_get_json(f"http://127.0.0.1:{port}/api/leads?missing_dm=1")
                        self.assertEqual(status_leads, 200)
                        self.assertEqual(leads_payload, [])
                    finally:
                        httpd.shutdown()
                        httpd.server_close()

    def test_populated_schema_filters_and_missing_dm_endpoint(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "populated_dashboard.db")
            _create_empty_leads_schema(db_path)

            conn = get_db_connection(db_path)
            c = conn.cursor()

            # Lead 1: Embalagens, Novembro, Tier 1, Proposta CPQ Gerada, COM decisor técnico
            c.execute(
                """
                INSERT INTO leads (
                    company_name, website, primary_directive, estimated_budget, sifide_rate,
                    lead_score, sector, contact_name, scientist_approved, proposal_generated, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "Polivouga, S.A.",
                    "https://polivouga.pt",
                    "PPWR",
                    50000.0,
                    0.825,
                    92,
                    "Embalagens & Plásticos",
                    "Pedro Ribeiro",
                    1,
                    1,
                    "2026-11-10T10:00:00Z",
                ),
            )
            lid1 = c.lastrowid

            # Lead 2: Embalagens, Novembro, Tier 2, RAG Gerado, SEM decisor técnico (Por enriquecer)
            c.execute(
                """
                INSERT INTO leads (
                    company_name, website, primary_directive, estimated_budget, sifide_rate,
                    lead_score, sector, contact_name, scientist_approved, proposal_generated, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "Silvex, S.A.",
                    "https://silvex.pt",
                    "PPWR",
                    30000.0,
                    0.825,
                    72,
                    "Embalagens & Plásticos",
                    "Por enriquecer (Executivo)",
                    0,
                    0,
                    "2026-11-12T10:00:00Z",
                ),
            )
            lid2 = c.lastrowid

            # Lead 3: Têxteis, Outubro, Tier 1, Validado Cientistas, SEM decisor técnico (sem DM fit>=40)
            c.execute(
                """
                INSERT INTO leads (
                    company_name, website, primary_directive, estimated_budget, sifide_rate,
                    lead_score, sector, contact_name, scientist_approved, proposal_generated, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "Riopele Têxteis, S.A.",
                    "https://riopele.pt",
                    "REACH",
                    40000.0,
                    0.825,
                    85,
                    "Têxteis Funcionais",
                    "Contacto Geral",
                    1,
                    0,
                    "2026-10-05T10:00:00Z",
                ),
            )
            lid3 = c.lastrowid

            # Lead 4: Têxteis, Novembro, Score baixo (55), Novo, COM decisor técnico
            c.execute(
                """
                INSERT INTO leads (
                    company_name, website, primary_directive, estimated_budget, sifide_rate,
                    lead_score, sector, contact_name, scientist_approved, proposal_generated, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "TMG Automotive, S.A.",
                    "https://tmg.pt",
                    "ESPR",
                    20000.0,
                    0.825,
                    55,
                    "Têxteis Funcionais",
                    "Ana Martins",
                    0,
                    0,
                    "2026-11-14T10:00:00Z",
                ),
            )
            lid4 = c.lastrowid

            # Sinais cobrindo todas as 6 categorias
            signals = [
                (lid1, "Conta-Alvo Seed PT", "Seed List PT", "", "Sinal Seed", "2026-11-10T10:00:00Z"),
                (lid1, "Notícia Setor", "Serper.dev", "https://serper.dev/x", "Sinal Serper", "2026-11-10T11:00:00Z"),
                (lid2, "CORDIS I&D", "CORDIS UE", "https://cordis.europa.eu/1", "Projeto CORDIS", "2026-11-12T10:00:00Z"),
                (lid2, "Projeto I&D PT", "PRR Portugal 2030", "https://portugal2030.pt/1", "Projeto PRR", "2026-11-12T11:00:00Z"),
                (lid3, "Relatório ESG / Sustentabilidade", "Portal Oficial", "https://riopele.pt/esg.pdf", "Relatório ESG", "2026-10-05T10:00:00Z"),
                (lid4, "Vaga Ativa", "Net-Empregos", "https://net-empregos.com/1", "Vaga Engenheiro", "2026-11-14T10:00:00Z"),
            ]
            c.executemany(
                "INSERT INTO lead_signals (lead_id, signal_type, source_name, source_url, title, detected_at) VALUES (?, ?, ?, ?, ?, ?)",
                signals,
            )

            # Decisores cobrindo 4+ fontes e estados de email
            dms = [
                (lid1, "Pedro Ribeiro", "Diretor I&D", "pedro@polivouga.pt", "verified_public", 90, "ORCID Public API", "2026-11-10T10:00:00Z"),
                (lid1, "Joana Silva", "Chem Lead", "joana@polivouga.pt", "pattern_inferred_mx_ok", 75, "CrossRef (Autores I&D)", "2026-11-10T10:00:00Z"),
                (lid4, "Ana Martins", "Head of R&D", "ana@tmg.pt", "pattern_inferred_mx_ok", 82, "Pesquisa Web/LinkedIn", "2026-11-14T10:00:00Z"),
                (lid4, "Rui Costa", "Quality Mgr", "", "unverified", 60, "Website Corporativo", "2026-11-14T10:00:00Z"),
                (lid3, "Contacto Fraco", "Assistente", "", "unverified", 20, "Outras Fontes I&D", "2026-10-05T10:00:00Z"),
            ]
            c.executemany(
                """
                INSERT INTO lead_decision_makers (
                    lead_id, full_name, role, email, email_status, fit_score, source_name, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                dms,
            )

            # Relatórios RAG com sources_audit das 7 bases, DOIs, PubChem GHS e bloqueios evitados
            rep1 = {
                "doi_references": [{"doi": "10.1000/test1", "doi_verified": True}],
                "rejected_hypotheses": [{"name": "PFAS barrier"}],
                "validation_coherence": {"valid": True, "regenerated": True},
                "candidate_solutions": [
                    {
                        "chemical_formulation": {
                            "active_compounds": [
                                {"scientific_key": "polyvinyl_alcohol", "pubchem": {"found": True, "ghs": ["H319"]}}
                            ]
                        }
                    }
                ],
                "sources_audit": [
                    {"source": "OpenAlex", "status": "ok", "count": 12},
                    {"source": "Semantic Scholar", "status": "rate_limited", "count": 0, "error": "429 Too Many Requests"},
                    {"source": "Crossref", "status": "ok", "count": 8},
                    {"source": "PubChem", "status": "ok", "count": 3},
                    {"source": "Europe PMC", "status": "ok", "count": 5},
                    {"source": "arXiv", "status": "ok", "count": 2},
                    {"source": "EPO OPS", "status": "awaiting_credentials", "count": 0},
                ],
            }
            rep2 = {
                "doi_references": [{"doi": "10.1000/test2", "doi_verified": True}],
                "rejected_hypotheses": [],
                "candidate_solutions": [],
                "sources_audit": [
                    {"source": "OpenAlex", "status": "ok", "count": 6},
                    {"source": "Semantic Scholar", "status": "rate_limited", "count": 0, "error": "429"},
                    {"source": "Crossref", "status": "ok", "count": 4},
                    {"source": "PubChem", "status": "ok", "count": 1},
                    {"source": "Europe PMC", "status": "ok", "count": 2},
                    {"source": "arXiv", "status": "ok", "count": 1},
                    {"source": "EPO OPS", "status": "awaiting_credentials", "count": 0},
                ],
            }
            c.execute(
                """
                INSERT INTO feasibility_reports (
                    lead_id, problem_hash, substrate, challenge, directive, feasibility_status, top_probability, report_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (lid1, "h1", "PE", "Barreira", "PPWR", "VIABLE_CANDIDATES", 86.0, json.dumps(rep1), "2026-11-10T12:00:00Z"),
            )
            c.execute(
                """
                INSERT INTO feasibility_reports (
                    lead_id, problem_hash, substrate, challenge, directive, feasibility_status, top_probability, report_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (lid2, "h2", "PP", "Reciclabilidade", "PPWR", "NO_VIABLE_SOLUTION", 35.0, json.dumps(rep2), "2026-11-12T12:00:00Z"),
            )
            c.execute(
                "INSERT INTO scientific_cache (cache_key, source, query_text, payload_json, created_at, cache_hits) VALUES (?, ?, ?, ?, ?, ?)",
                ("k1", "web_search", "polivouga", '{"mode":"ok_serper"}', "2026-11-10T09:00:00Z", 2),
            )
            c.execute(
                "INSERT INTO scientific_cache (cache_key, source, query_text, payload_json, created_at, cache_hits) VALUES (?, ?, ?, ?, ?, ?)",
                ("k2", "openalex", "barrier", "{}", "2026-11-10T09:00:00Z", 0),
            )
            conn.commit()
            conn.close()

            log_api_usage("serper", "search", cache_hit=False, credits_used=1, query_text="polivouga", db_path=db_path)
            log_api_usage("serper", "search", cache_hit=True, credits_used=0, query_text="polivouga", db_path=db_path)

            clean_env = dict(os.environ)
            for k in ("EPO_OPS_KEY", "EPO_OPS_SECRET", "EPO_OPS_CONSUMER_KEY", "EPO_OPS_CONSUMER_SECRET"):
                clean_env.pop(k, None)

            with patch.dict(os.environ, clean_env, clear=True), patch.object(server, "DB_PATH", db_path):
                httpd, port = _start_ephemeral_server()
                try:
                    # 1. Sem filtros
                    status, all_data = _http_get_json(f"http://127.0.0.1:{port}/api/dashboard/overview")
                    self.assertEqual(status, 200)
                    self._assert_overview_schema(all_data, expect_epo_awaiting=True)

                    po = all_data["pipeline_overview"]
                    self.assertEqual(po["total_industrial_companies"], 4)
                    self.assertEqual(po["qualified_leads"], {"total": 3, "tier_1": 2, "tier_2": 1})
                    self.assertEqual(po["analyzed_leads_count"], 2)
                    self.assertEqual(po["viable_leads_count"], 1)
                    self.assertEqual(po["scientific_viability_rate"], 50.0)
                    self.assertEqual(po["estimated_pipeline_value"], 140000.0)
                    self.assertEqual(po["potential_sifide_credit"], 115500.0)
                    self.assertEqual(
                        [s["leads_count"] for s in po["status_funnel"]],
                        [1, 1, 1, 1],
                    )
                    self.assertEqual(
                        [s["cumulative_count"] for s in po["status_funnel"]],
                        [4, 3, 2, 1],
                    )

                    # 7 bases científicas + estado rate limited em Semantic Scholar + Awaiting Credentials em EPO OPS
                    dbs_by_id = {d["id"]: d for d in all_data["scientific_databases_health"]["databases"]}
                    self.assertEqual(dbs_by_id["openalex"]["status"], "Ativo")
                    self.assertEqual(dbs_by_id["semantic_scholar"]["status"], "Rate Limited")
                    self.assertEqual(dbs_by_id["epo_ops"]["status"], "Awaiting Credentials")
                    rq = all_data["scientific_databases_health"]["rag_quality"]
                    self.assertEqual(rq["total_rag_runs"], 2)
                    self.assertEqual(rq["unique_dois_validated"], 2)
                    self.assertEqual(rq["ghs_compounds_analyzed"], 1)
                    self.assertEqual(rq["substrate_sector_blocks_avoided"], 2)

                    # Missing DM global (Silvex + Riopele = 2)
                    self.assertEqual(
                        all_data["contacts_waterfall_audit"]["email_quality"]["leads_without_technical_dm"]["count"],
                        2,
                    )
                    _, missing_leads = _http_get_json(f"http://127.0.0.1:{port}/api/leads?missing_dm=1")
                    self.assertEqual(
                        {r["company_name"] for r in missing_leads},
                        {"Silvex, S.A.", "Riopele Têxteis, S.A."},
                    )

                    # 2. Filtro por sector
                    sec_q = urllib.parse.quote("Embalagens & Plásticos")
                    status_sec, sec_data = _http_get_json(
                        f"http://127.0.0.1:{port}/api/dashboard/overview?sector={sec_q}"
                    )
                    self.assertEqual(status_sec, 200)
                    self.assertEqual(sec_data["pipeline_overview"]["total_industrial_companies"], 2)
                    self.assertEqual(sec_data["pipeline_overview"]["estimated_pipeline_value"], 80000.0)
                    self.assertEqual(
                        sec_data["contacts_waterfall_audit"]["email_quality"]["leads_without_technical_dm"]["count"],
                        1,
                    )
                    _, missing_sec_leads = _http_get_json(
                        f"http://127.0.0.1:{port}/api/leads?missing_dm=1&sector={sec_q}"
                    )
                    self.assertEqual([r["company_name"] for r in missing_sec_leads], ["Silvex, S.A."])

                    # 3. Filtro por date_from / date_to (exclui Riopele de Outubro)
                    status_dt, dt_data = _http_get_json(
                        f"http://127.0.0.1:{port}/api/dashboard/overview?date_from=2026-11-01&date_to=2026-11-15"
                    )
                    self.assertEqual(status_dt, 200)
                    self.assertEqual(dt_data["pipeline_overview"]["total_industrial_companies"], 3)
                    self.assertEqual(dt_data["lead_sources_audit"]["total_signals"], 5)
                    self.assertEqual(
                        dt_data["contacts_waterfall_audit"]["email_quality"]["leads_without_technical_dm"]["count"],
                        1,
                    )
                finally:
                    httpd.shutdown()
                    httpd.server_close()

    def test_live_postgres_performance_and_parity(self):
        status = get_database_runtime_status()
        if not status["postgres_reachable"]:
            self.skipTest("PostgreSQL não acessível em 127.0.0.1:5432")

        # Aquecimento de pool + medição de latência direta
        _ = get_executive_dashboard_overview()
        t0 = time.perf_counter()
        direct_data = get_executive_dashboard_overview()
        direct_ms = (time.perf_counter() - t0) * 1000.0

        self.assertEqual(direct_data["engine"], "postgresql")
        has_epo_keys = bool(
            (os.environ.get("EPO_OPS_CONSUMER_KEY") and os.environ.get("EPO_OPS_CONSUMER_SECRET"))
            or (os.environ.get("EPO_OPS_KEY") and os.environ.get("EPO_OPS_SECRET"))
        )
        self._assert_overview_schema(direct_data, expect_epo_awaiting=not has_epo_keys)
        self.assertLess(direct_ms, 2000.0, f"Latência PostgreSQL excessiva: {direct_ms:.1f} ms")

        # Medição via servidor HTTP contra PostgreSQL vivo
        httpd, port = _start_ephemeral_server()
        try:
            t1 = time.perf_counter()
            http_status, http_data = _http_get_json(f"http://127.0.0.1:{port}/api/dashboard/overview")
            http_ms = (time.perf_counter() - t1) * 1000.0

            self.assertEqual(http_status, 200)
            self.assertEqual(http_data["engine"], "postgresql")
            self._assert_overview_schema(http_data, expect_epo_awaiting=not has_epo_keys)
            self.assertLess(http_ms, 2500.0, f"Latência HTTP /api/dashboard/overview excessiva: {http_ms:.1f} ms")

            # Coerência 1:1 entre indicador missing_dm no dashboard e lista /api/leads?missing_dm=1
            expected_missing = http_data["contacts_waterfall_audit"]["email_quality"]["leads_without_technical_dm"]["count"]
            leads_status, missing_rows = _http_get_json(f"http://127.0.0.1:{port}/api/leads?missing_dm=1")
            self.assertEqual(leads_status, 200)
            self.assertEqual(len(missing_rows), expected_missing)

            # Filtro por sector + datas no PostgreSQL vivo
            if http_data["available_sectors"]:
                sec_name = http_data["available_sectors"][0]
                sec_q = urllib.parse.quote(sec_name)
                sec_status, sec_data = _http_get_json(
                    f"http://127.0.0.1:{port}/api/dashboard/overview?sector={sec_q}&date_from=2020-01-01&date_to=2030-12-31"
                )
                self.assertEqual(sec_status, 200)
                self._assert_overview_schema(sec_data, expect_epo_awaiting=not has_epo_keys)
                sec_missing = sec_data["contacts_waterfall_audit"]["email_quality"]["leads_without_technical_dm"]["count"]
                _, sec_missing_rows = _http_get_json(
                    f"http://127.0.0.1:{port}/api/leads?missing_dm=1&sector={sec_q}"
                )
                self.assertEqual(len(sec_missing_rows), sec_missing)

            print(
                f"\n[QA Performance PG] direct={direct_ms:.1f}ms | http={http_ms:.1f}ms | "
                f"leads={http_data['pipeline_overview']['total_industrial_companies']} | missing_dm={expected_missing}"
            )
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
