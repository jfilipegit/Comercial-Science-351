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
from ideas_and_manual import init_ideas_table


class TestThreePipelineAreas(unittest.TestCase):
    def test_three_areas_uniform_proposal_workflow(self):
        orig_db = srv_mod.DB_PATH
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            tmp_db = os.path.join(tmpdir, "test_areas.db")
            srv_mod.DB_PATH = tmp_db
            try:
                srv_mod.init_db()
                srv_mod.init_scientific_tables(tmp_db)
                srv_mod.init_lead_discovery_tables(tmp_db)
                init_ideas_table(tmp_db)

                conn = srv_mod.get_db_connection(tmp_db)
                c = conn.cursor()
                # Obter 2 leads existentes da seed inicial para testar Área 1 e Área 2
                rows = c.execute("SELECT id FROM leads ORDER BY id ASC LIMIT 2").fetchall()
                id_viable = int(rows[0][0])
                id_no_sol = int(rows[1][0])
                c.execute("UPDATE leads SET sector = 'Embalagens & Plásticos', country = 'PT' WHERE id IN (?, ?)", (id_viable, id_no_sol))
                c.execute(
                    "INSERT INTO feasibility_reports (lead_id, problem_hash, substrate, challenge, directive, feasibility_status, top_probability, report_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (id_viable, "h1", "rPET", "Barreira", "PPWR", "VIABLE_CANDIDATES", 82.0, json.dumps({"feasibility_status": "VIABLE_CANDIDATES", "executive_summary": "Viável"}), "2026-11-21T00:00:00Z"),
                )
                c.execute(
                    "INSERT INTO feasibility_reports (lead_id, problem_hash, substrate, challenge, directive, feasibility_status, top_probability, report_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (id_no_sol, "h2", "Compósito complexo", "Sem rota", "REACH", "NO_VIABLE_SOLUTION", 0.0, json.dumps({"feasibility_status": "NO_VIABLE_SOLUTION", "executive_summary": "Sem solução automática"}), "2026-11-21T00:00:00Z"),
                )
                conn.commit()
                conn.close()

                httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv_mod.ScienceHandler)
                port = httpd.server_address[1]
                t = threading.Thread(target=httpd.serve_forever, daemon=True)
                t.start()
                try:
                    def _get(path):
                        return json.loads(urlrequest.urlopen(f"http://127.0.0.1:{port}{path}", timeout=10).read())

                    def _post(path, payload):
                        req = urlrequest.Request(
                            f"http://127.0.0.1:{port}{path}",
                            data=json.dumps(payload).encode("utf-8"),
                            headers={"Content-Type": "application/json"},
                            method="POST",
                        )
                        return json.loads(urlrequest.urlopen(req, timeout=15).read())

                    # Área 1 vs Área 2
                    viable_list = _get("/api/leads?feasibility_bucket=viable")
                    no_sol_list = _get("/api/leads?feasibility_bucket=no_solution")
                    self.assertEqual([r["id"] for r in viable_list], [id_viable])
                    self.assertEqual([r["id"] for r in no_sol_list], [id_no_sol])

                    # Área 2: Cientista grava solução manual -> VIABLE_CANDIDATES (Solução Cientista)
                    manual_rep = _post(
                        f"/api/leads/{id_no_sol}/manual-solution",
                        {
                            "formulation_title": "Dispersão Híbrida Sílica-Polímero PFAS-Free",
                            "technical_rationale": "Rota alternativa desenhada pela equipa científica para barreira sem flúor.",
                            "lab_tests": "ASTM D3985; ISO 535",
                            "cost_tier": 2,
                            "scientist_name": "Dr. João Silva",
                        },
                    )
                    self.assertEqual(manual_rep["feasibility_status"], "VIABLE_CANDIDATES (Solução Cientista)")

                    # Confirmar que a lead promovida gera proposta uniforme idêntica à Área 1
                    prop_a2 = _post(
                        f"/api/leads/{id_no_sol}/generate-proposal",
                        {"proposal_language": "EN", "duration_months": 3, "first_contact_no_price": True, "use_llm_translation": False},
                    )
                    self.assertEqual(prop_a2["proposal_language"], "EN")
                    self.assertTrue(prop_a2["first_contact_no_price"])
                    self.assertIn("TECHNICAL & COMMERCIAL PROPOSAL", prop_a2["client_export_summary"])
                    self.assertNotIn("€", prop_a2["client_export_summary"])

                    # Área 3: Criar Ideia Science 351 direcionada a indústria e aplicar a empresa existente
                    idea = _post(
                        "/api/ideas",
                        {
                            "title": "Revestimento barreira biodegradável para embalagens rígidas",
                            "target_mode": "industry",
                            "target_sector": "Embalagens & Plásticos",
                            "country": "PT",
                            "substrate_material": "rPET / PP rígido",
                            "proposed_solution": "Formulação aquosa de polímero bio-based com nanocelulose para barreira OTR/WVTR.",
                            "proposal_language": "ES",
                            "first_contact_no_price": True,
                            "fetch_evidence": False,
                            "use_llm_translation": False,
                        },
                    )
                    self.assertGreaterEqual(len(idea["matched_leads"]), 1)
                    self.assertEqual(idea["proposal_language"], "ES")
                    self.assertIn("PROPUESTA TÉCNICA Y COMERCIAL", idea["proposal"]["client_export_summary"])

                    applied = _post(
                        f"/api/ideas/{idea['id']}/apply-to-lead",
                        {"lead_id": id_viable, "proposal_language": "PT", "use_llm_translation": False},
                    )
                    self.assertEqual(applied["lead_id"], id_viable)
                    self.assertEqual(applied["feasibility_status"], "VIABLE_CANDIDATES (Solução Cientista)")
                    self.assertIn("PROPOSTA TÉCNICA E COMERCIAL", applied["multilingual_proposal"]["proposal_document_text"])

                    stats = _get("/api/leads/stats")
                    self.assertEqual(stats["viable_leads_count"], 2)
                    self.assertEqual(stats["no_solution_leads_count"], 0)
                    self.assertEqual(stats["ideas_count"], 1)
                finally:
                    httpd.shutdown()
                    httpd.server_close()
            finally:
                srv_mod.DB_PATH = orig_db


if __name__ == "__main__":
    unittest.main(verbosity=2)
