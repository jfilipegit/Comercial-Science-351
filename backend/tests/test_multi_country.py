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
from country_rules import (
    ES_LIS_FISCAL_TEXT,
    calculate_retainer_cpq,
    get_fiscal_framework,
    get_legal_compliance,
    normalize_country,
)


class TestMultiCountryFoundation(unittest.TestCase):
    def test_country_normalization_fiscal_and_compliance_rules(self):
        self.assertEqual(normalize_country(None), "PT")
        self.assertEqual(normalize_country("Portugal"), "PT")
        self.assertEqual(normalize_country("España"), "ES")
        self.assertEqual(normalize_country("Spain"), "ES")

        pt_f = get_fiscal_framework("PT")
        self.assertEqual(pt_f["program_name"], "SIFIDE II")
        self.assertTrue(pt_f["has_local_accreditation"])

        es_f = get_fiscal_framework("ES")
        self.assertFalse(es_f["has_local_accreditation"])
        self.assertEqual(es_f["summary"], ES_LIS_FISCAL_TEXT)
        self.assertNotIn("acreditação oficial em espanha", es_f["summary"].lower())

        pt_c = get_legal_compliance("PT", "diretor@empresa.pt")
        self.assertTrue(pt_c["b2b_corporate_validated"])
        self.assertIn("Lei n.º 41/2004", pt_c["legal_basis"])
        self.assertIn("opt-out", pt_c["opt_out_notice"].lower())

        es_c = get_legal_compliance("ES", "id@industria.es")
        self.assertTrue(es_c["b2b_corporate_validated"])
        self.assertIn("LSSI-CE", es_c["legal_basis"])
        self.assertIn("opt-out", es_c["opt_out_notice"].lower())

    def test_retainer_cpq_big_mac_and_first_contact_no_price(self):
        res_pt = calculate_retainer_cpq(
            country="PT",
            bench_hours=80,
            technician_hours=60,
            consumables_cost=4500,
            duration_months=3,
            first_contact_no_price=True,
            company_name="Empresa PT",
            contact_email="rd@empresapt.pt",
        )
        self.assertEqual(res_pt["monthly_credits_capacity"], 160)
        self.assertEqual(res_pt["total_credits_capacity"], 480)
        self.assertEqual(res_pt["monthly_retainer_eur"], 10000.0)
        self.assertEqual(res_pt["total_proposal_price"], 30000.0)
        self.assertTrue(res_pt["first_contact_no_price"])
        self.assertNotIn("10,000", res_pt["client_export_summary"])
        self.assertNotIn("30,000", res_pt["client_export_summary"])
        self.assertIn("opt-out", res_pt["client_export_summary"].lower())

        res_es = calculate_retainer_cpq(
            country="ES",
            bench_hours=80,
            technician_hours=60,
            consumables_cost=4500,
            duration_months=6,
            big_mac_multiplier=1.15,
            first_contact_no_price=False,
            company_name="Empresa ES",
            contact_email="rd@industria.es",
        )
        self.assertEqual(res_es["country"], "ES")
        self.assertEqual(res_es["total_credits_capacity"], 960)
        self.assertEqual(res_es["monthly_retainer_eur"], 11500.0)
        self.assertEqual(res_es["total_proposal_price"], 69000.0)
        self.assertEqual(res_es["sifide_tax_credit"], 0.0)
        self.assertIn("Art. 35", res_es["client_export_summary"])
        self.assertIn("69,000.00", res_es["client_export_summary"])
        self.assertIn("LSSI-CE", res_es["client_export_summary"])

    def test_http_country_filter_migration_and_proposal_endpoint(self):
        orig_db = srv_mod.DB_PATH
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            tmp_db = os.path.join(tmpdir, "test_multi.db")
            srv_mod.DB_PATH = tmp_db
            try:
                srv_mod.init_db()
                srv_mod.init_scientific_tables(tmp_db)
                srv_mod.init_lead_discovery_tables(tmp_db)
                conn = srv_mod.get_db_connection(tmp_db)
                c = conn.cursor()
                c.execute(
                    "INSERT INTO leads (company_name, country, primary_directive, contact_email, status) VALUES (?, ?, ?, ?, ?)",
                    ("Iberia Plast S.L.", "Espanha", "PPWR", "id@iberiaplast.es", "Novo"),
                )
                es_id = int(c.lastrowid)
                conn.commit()
                conn.close()

                # Re-executar init_db() para confirmar normalização automática de 'Espanha' -> 'ES'
                srv_mod.init_db()

                httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv_mod.ScienceHandler)
                port = httpd.server_address[1]
                t = threading.Thread(target=httpd.serve_forever, daemon=True)
                t.start()
                try:
                    pt_rows = json.loads(urlrequest.urlopen(f"http://127.0.0.1:{port}/api/leads?country=PT", timeout=5).read())
                    es_rows = json.loads(urlrequest.urlopen(f"http://127.0.0.1:{port}/api/leads?country=ES", timeout=5).read())
                    self.assertTrue(len(pt_rows) >= 1)
                    self.assertEqual(len(es_rows), 1)
                    self.assertEqual(es_rows[0]["country"], "ES")

                    stats = json.loads(urlrequest.urlopen(f"http://127.0.0.1:{port}/api/leads/stats", timeout=5).read())
                    self.assertEqual(stats["by_country"]["ES"], 1)
                    self.assertGreaterEqual(stats["by_country"]["PT"], 1)

                    ov_es = json.loads(urlrequest.urlopen(f"http://127.0.0.1:{port}/api/dashboard/overview?country=ES", timeout=5).read())
                    self.assertEqual(ov_es["pipeline_overview"]["total_industrial_companies"], 1)
                    self.assertAlmostEqual(ov_es["pipeline_overview"]["estimated_tax_credit"], 25000.0 * 0.335, places=2)
                    self.assertIn("Art. 35 LIS", ov_es["pipeline_overview"]["tax_credit_regime_label"])

                    req = urlrequest.Request(
                        f"http://127.0.0.1:{port}/api/leads/{es_id}/generate-proposal",
                        data=json.dumps({"duration_months": 3, "big_mac_multiplier": 1.12, "use_llm_translation": False}).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urlrequest.urlopen(req, timeout=5) as resp:
                        prop = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(prop["country"], "ES")
                    self.assertTrue(prop["first_contact_no_price"])
                    self.assertEqual(prop["monthly_retainer_eur"], 11200.0)
                    self.assertEqual(prop["total_proposal_price"], 33600.0)
                    self.assertEqual(prop["fiscal_framework"]["summary"], ES_LIS_FISCAL_TEXT)
                    self.assertNotIn("33,600", prop["client_export_summary"])
                finally:
                    httpd.shutdown()
                    httpd.server_close()
            finally:
                srv_mod.DB_PATH = orig_db


if __name__ == "__main__":
    unittest.main(verbosity=2)
