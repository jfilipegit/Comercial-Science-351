"""Testes de Regras de Negócio, Fiscalidade Rigorosa Art. 25a STAF, Conformidade UWG/revFADP,
Idioma EN, Índice Big Mac CH e Filtro country=CH para a Suíça."""
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from urllib import request as urlrequest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import server as srv_mod
from analytics import (
    _classify_signal_source,
    _match_scientific_db_id,
    get_executive_dashboard_overview,
)
from country_rules import (
    TAX_INCENTIVE_RULES,
    calculate_retainer_cpq,
    get_big_mac_multiplier,
    get_eprivacy_channel_rules,
    get_fiscal_framework,
    get_legal_compliance,
    get_legal_compliance_framework,
    get_tax_incentive_rule,
    normalize_country,
    normalize_iso_country_code,
)
from proposal_i18n import (
    generate_multilingual_proposal_content,
    get_localized_compliance_notice,
    get_localized_fiscal_text,
    normalize_proposal_language,
)


class TestSwitzerlandBusinessRules(unittest.TestCase):
    def test_ch_country_normalization_and_default_english_language(self):
        for alias in ("CH", "CHE", "Suíça", "Suica", "Switzerland", "Schweiz", "Suisse"):
            self.assertEqual(normalize_country(alias), "CH")
            self.assertEqual(normalize_iso_country_code(alias), "CH")
            self.assertEqual(normalize_proposal_language(None, alias), "EN")

        # Override manual PT / ES / EN preservado
        self.assertEqual(normalize_proposal_language("PT", "CH"), "PT")
        self.assertEqual(normalize_proposal_language("ES", "CH"), "ES")
        self.assertEqual(normalize_proposal_language("EN", "CH"), "EN")

    def test_ch_big_mac_multiplier_and_first_contact_no_price_and_chf_equiv(self):
        self.assertAlmostEqual(get_big_mac_multiplier("CH"), 1.55, places=4)
        self.assertAlmostEqual(get_big_mac_multiplier("CH", override=1.62), 1.62, places=4)

        # 1.º contacto sem preço ativo por defeito (omite € e CHF no texto exportado)
        cpq_hidden = calculate_retainer_cpq(
            country="CH",
            bench_hours=80,
            technician_hours=60,
            consumables_cost=4500,
            duration_months=3,
            first_contact_no_price=True,
            company_name="Helvetia Polymers AG",
            contact_email="rd@helvetiapoly.ch",
        )
        self.assertEqual(cpq_hidden["country"], "CH")
        self.assertEqual(cpq_hidden["monthly_credits_capacity"], 160)
        self.assertAlmostEqual(cpq_hidden["big_mac_multiplier"], 1.55, places=4)
        self.assertAlmostEqual(cpq_hidden["monthly_retainer_eur"], 15500.0, places=2)
        self.assertAlmostEqual(cpq_hidden["total_proposal_price"], 46500.0, places=2)
        self.assertGreater(cpq_hidden["monthly_retainer_chf"], 0.0)
        self.assertGreater(cpq_hidden["total_proposal_price_chf"], 0.0)
        self.assertTrue(cpq_hidden["first_contact_no_price"])
        self.assertNotIn("15,500", cpq_hidden["client_export_summary"])
        self.assertNotIn("46,500", cpq_hidden["client_export_summary"])
        self.assertNotIn("CHF ", cpq_hidden["client_export_summary"])

        # Com preço desbloqueado mostra EUR e equivalência indicativa CHF (sem crédito STAF falso)
        cpq_visible = calculate_retainer_cpq(
            country="CH",
            bench_hours=80,
            technician_hours=60,
            consumables_cost=4500,
            duration_months=3,
            first_contact_no_price=False,
            company_name="Helvetia Polymers AG",
            contact_email="rd@helvetiapoly.ch",
        )
        self.assertEqual(cpq_visible["sifide_tax_credit"], 0.0)
        self.assertEqual(cpq_visible["net_cost_for_client"], 46500.0)
        self.assertIn("46,500.00", cpq_visible["client_export_summary"])
        self.assertIn("CHF", cpq_visible["client_export_summary"])

    def test_ch_uwg_and_revfadp_cold_email_blocked(self):
        epriv = get_eprivacy_channel_rules("CH")
        self.assertFalse(epriv["cold_email_allowed"])
        self.assertIn("UWG Art. 3(1)(o)", epriv["legal_framework"])
        self.assertIn("revFADP", epriv["legal_framework"])
        self.assertIn("LinkedIn / Telefone / Abordagem Executiva 1-a-1", epriv["recommended_channel"])

        comp = get_legal_compliance("CH", "cto@swissmater.ch")
        comp_alias = get_legal_compliance_framework("CH", "cto@swissmater.ch")
        self.assertEqual(comp, comp_alias)
        self.assertFalse(comp["cold_email_allowed"])
        self.assertTrue(comp["opt_out_required"])
        self.assertTrue(comp["sender_identification_required"])
        self.assertIn("UWG Art. 3(1)(o)", comp["framework"])
        self.assertIn("revFADP", comp["framework"])
        self.assertEqual(comp["first_contact_channel"], "LinkedIn / Telefone / Abordagem Executiva 1-a-1")
        self.assertIn("opt-out", comp["opt_out_notice"].lower())

        loc_en = get_localized_compliance_notice("CH", "EN")
        self.assertIn("UWG Art. 3(1)(o)", loc_en["framework"])
        self.assertIn("revFADP", loc_en["framework"])
        self.assertIn("Science 351", loc_en["opt_out_notice"])
        self.assertIn("opt out", loc_en["opt_out_notice"].lower())

    def test_ch_strict_staf_art_25a_fiscal_rigor_no_false_credit(self):
        # Tabela global de incentivos: taxa 0.0 para CH (sem falso 15% STAF)
        self.assertEqual(TAX_INCENTIVE_RULES["CH"]["rate"], 0.0)
        rule = get_tax_incentive_rule("CH")
        self.assertEqual(rule["rate"], 0.0)
        self.assertIn("Innosuisse", rule["label"])
        self.assertIn("Art. 25a STAF", rule["label"])

        fiscal = get_fiscal_framework("CH")
        self.assertEqual(fiscal["rate"], 0.0)
        self.assertFalse(fiscal["has_local_accreditation"])
        self.assertFalse(fiscal.get("staf_art_25a_eligible", True))
        self.assertIn("Art. 25a STAF", fiscal["summary"])
        self.assertIn("Innosuisse", fiscal["summary"])
        self.assertIn("Eurostars", fiscal["summary"])
        self.assertIn("PPWR", fiscal["summary"])
        self.assertIn("REACH", fiscal["summary"])
        self.assertIn("ESPR", fiscal["summary"])

        # Proposta multilingue EN padrão para CH: sem € / CHF no 1.º contacto, sem STAF falso
        cpq_ch = calculate_retainer_cpq(
            country="CH",
            bench_hours=80,
            technician_hours=60,
            consumables_cost=4500,
            duration_months=3,
            first_contact_no_price=True,
            company_name="Alpine Pack AG",
            contact_email="innovation@alpinepack.ch",
        )
        prop_en = generate_multilingual_proposal_content(
            language=None,
            country="CH",
            company_name="Alpine Pack AG",
            sector="Packaging & Polymers",
            directive="PPWR / REACH",
            substrate="Multilayer barrier film",
            challenge="PFAS-free recyclable mono-material barrier coating",
            report_data=None,
            retainer_res=cpq_ch,
            use_llm_translation=False,
        )
        self.assertEqual(prop_en["proposal_language"], "EN")
        doc = prop_en["proposal_document_text"]
        self.assertIn("TECHNICAL & COMMERCIAL PROPOSAL", doc)
        self.assertIn("Art. 25a STAF", doc)
        self.assertIn("does NOT apply", doc)
        self.assertIn("Innosuisse", doc)
        self.assertIn("Eurostars", doc)
        self.assertIn("UWG Art. 3(1)(o)", doc)
        self.assertIn("revFADP", doc)
        self.assertNotIn("€", doc)
        self.assertNotIn("CHF", doc)

        # Texto fiscal localizado em PT e ES mantém rigor Art. 25a STAF
        for lang in ("PT", "ES", "EN"):
            txt = get_localized_fiscal_text("CH", lang)
            self.assertIn("Art. 25a STAF", txt)
            self.assertIn("Innosuisse", txt)

    def test_ch_signal_classification_and_20_scientific_db_mapping(self):
        self.assertEqual(
            _classify_signal_source("Projeto ARAMIS", "ARAMIS Innosuisse CH", "https://www.aramis.admin.ch/p/1"),
            "ARAMIS / Innosuisse CH",
        )
        self.assertEqual(
            _classify_signal_source("Patente CH", "Swissreg IPI CH", "https://www.swissreg.ch/srclient/1"),
            "Swissreg / Patentes CH",
        )
        self.assertEqual(
            _classify_signal_source("Vaga Ativa", "jobs.ch R&D", "https://www.jobs.ch/en/vacancies/1"),
            "Vagas Técnicas CH",
        )
        self.assertEqual(
            _classify_signal_source("Ecossistema CH (Clúster)", "KUNSTSTOFF.swiss", "https://www.kunststoff.swiss/members"),
            "Clústeres & Associações CH",
        )

        # Verificar mapeamento dos 10 novos conectores globais
        for label, expected_id in (
            ("ARAMIS (Innosuisse CH)", "aramis_ch"),
            ("ETH Research Collection", "eth_research"),
            ("DORA (Empa / PSI / Eawag)", "dora_lib4ri"),
            ("Infoscience (EPFL)", "infoscience_epfl"),
            ("Zenodo Open Science", "zenodo"),
            ("WIPO PATENTSCOPE (WO)", "wipo_patentscope"),
            ("Swissreg (IPI CH)", "swissreg_ipi"),
            ("NIST Chemistry WebBook", "nist_webbook"),
            ("ECHA (SVHC / Anexo XVII)", "echa_reach"),
            ("EFSA OpenFoodTox", "efsa_openfoodtox"),
        ):
            self.assertEqual(_match_scientific_db_id(label), expected_id)

    def test_http_ch_country_filter_stats_dashboard_and_proposal(self):
        orig_db = srv_mod.DB_PATH
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            tmp_db = os.path.join(tmpdir, "test_ch_rules.db")
            srv_mod.DB_PATH = tmp_db
            try:
                srv_mod.init_db()
                srv_mod.init_scientific_tables(tmp_db)
                srv_mod.init_lead_discovery_tables(tmp_db)
                conn = srv_mod.get_db_connection(tmp_db)
                c = conn.cursor()
                c.execute(
                    """
                    INSERT INTO leads (
                        company_name, nif, country, city, primary_directive,
                        estimated_budget, contact_email, status, lead_score
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "Alpla Schweiz AG",
                        "CHE-105.842.190",
                        "Suíça",
                        "Zürich",
                        "PPWR",
                        50000.0,
                        "rd@alpla.ch",
                        "Novo",
                        88,
                    ),
                )
                ch_id = int(c.lastrowid)
                conn.commit()
                conn.close()

                # Normalização automática de 'Suíça' -> 'CH'
                srv_mod.init_db()

                httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv_mod.ScienceHandler)
                port = httpd.server_address[1]
                t = threading.Thread(target=httpd.serve_forever, daemon=True)
                t.start()
                try:
                    ch_rows = json.loads(urlrequest.urlopen(f"http://127.0.0.1:{port}/api/leads?country=CH", timeout=5).read())
                    self.assertEqual(len(ch_rows), 1)
                    self.assertEqual(ch_rows[0]["country"], "CH")
                    self.assertAlmostEqual(ch_rows[0]["big_mac_multiplier"], 1.55, places=2)
                    self.assertFalse(ch_rows[0]["legal_compliance"]["cold_email_allowed"])

                    stats = json.loads(urlrequest.urlopen(f"http://127.0.0.1:{port}/api/leads/stats", timeout=5).read())
                    self.assertEqual(stats["by_country"]["CH"], 1)
                    self.assertGreaterEqual(stats["by_country"]["PT"], 1)

                    ov_ch = json.loads(urlrequest.urlopen(f"http://127.0.0.1:{port}/api/dashboard/overview?country=CH", timeout=5).read())
                    self.assertIn("CH", ov_ch["available_countries"])
                    self.assertEqual(ov_ch["pipeline_overview"]["total_industrial_companies"], 1)
                    self.assertEqual(ov_ch["pipeline_overview"]["estimated_tax_credit"], 0.0)
                    self.assertIn("Innosuisse", ov_ch["pipeline_overview"]["tax_credit_regime_label"])
                    self.assertIn("Art. 25a STAF", ov_ch["pipeline_overview"]["tax_credit_regime_label"])
                    self.assertEqual(len(ov_ch["scientific_databases_health"]["databases"]), 20)

                    # Gerar proposta CH sem especificar idioma nem big_mac -> EN + 1.55x + 1.º contacto sem preço
                    req = urlrequest.Request(
                        f"http://127.0.0.1:{port}/api/leads/{ch_id}/generate-proposal",
                        data=json.dumps({"duration_months": 3, "use_llm_translation": False}).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urlrequest.urlopen(req, timeout=5) as resp:
                        prop = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(prop["country"], "CH")
                    self.assertEqual(prop["proposal_language"], "EN")
                    self.assertAlmostEqual(prop["big_mac_multiplier"], 1.55, places=2)
                    self.assertAlmostEqual(prop["monthly_retainer_eur"], 15500.0, places=2)
                    self.assertAlmostEqual(prop["total_proposal_price"], 46500.0, places=2)
                    self.assertEqual(prop["sifide_tax_credit"], 0.0)
                    self.assertTrue(prop["first_contact_no_price"])
                    self.assertFalse(prop["legal_compliance"]["cold_email_allowed"])
                    self.assertNotIn("46,500", prop["client_export_summary"])
                    self.assertIn("UWG Art. 3(1)(o)", prop["client_export_summary"])
                    self.assertIn("Innosuisse", prop["client_export_summary"])
                finally:
                    httpd.shutdown()
                    httpd.server_close()
            finally:
                srv_mod.DB_PATH = orig_db


if __name__ == "__main__":
    unittest.main(verbosity=2)
