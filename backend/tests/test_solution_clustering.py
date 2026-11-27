"""Testes de integração para o Motor de Correlação de Leads por Solução (Solution Clustering)."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from db_core import get_db_connection
from ideas_and_manual import init_ideas_table
from scientific_engine.cache import init_scientific_tables
from solution_clustering import (
    build_zoho_bigin_deals_payload,
    generate_cluster_proposals_batch,
    get_solution_cluster_detail,
    list_solution_clusters,
    rebuild_solution_clusters,
    validate_cluster_batch,
)


class TestSolutionClustering(unittest.TestCase):
    def test_clustering_batch_validation_multicountry_proposals_and_zoho_bigin(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "cluster_test.db")
            prev_pg = os.environ.get("DATABASE_URL")
            os.environ["DATABASE_URL"] = ""
            try:
                conn = get_db_connection(db_path)
                c = conn.cursor()
                c.execute(
                    """
                    CREATE TABLE leads (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        company_name TEXT, nif TEXT, cae TEXT, cae_description TEXT,
                        country TEXT, city TEXT, website TEXT, size_employees TEXT,
                        primary_directive TEXT, regulatory_trigger TEXT, regulatory_deadline TEXT,
                        urgency_level TEXT, substrate_material TEXT, technical_challenge TEXT,
                        target_trl TEXT, estimated_budget REAL, contact_name TEXT, contact_role TEXT,
                        contact_email TEXT, contact_phone TEXT, contact_linkedin TEXT,
                        lead_score INTEGER, status TEXT, notes TEXT, scientist_approved INTEGER DEFAULT 0,
                        scientist_name TEXT, scientist_notes TEXT, bench_hours INTEGER DEFAULT 80,
                        technician_hours INTEGER DEFAULT 60, consumables_cost REAL DEFAULT 4500.0,
                        proposal_discount REAL DEFAULT 0.0, sifide_rate REAL DEFAULT 0.825,
                        proposal_generated INTEGER DEFAULT 0, proposal_pdf_url TEXT,
                        signal_origin TEXT, sector TEXT, problem_summary TEXT, problem_category TEXT,
                        created_at TEXT, updated_at TEXT
                    )
                    """
                )
                conn.commit()
                conn.close()
                init_scientific_tables(db_path)
                init_ideas_table(db_path)

                conn = get_db_connection(db_path)
                c = conn.cursor()
                sample_leads = [
                    ("CartonPack PT, S.A.", "PT", "Papel & Cartão", "PPWR", "Cartão alimentar", "Barreira biopolimérica PFAS-free em cartão repulpável", 30000.0, 90),
                    ("Envases Celulosa ES, S.L.", "ES", "Papel & Cartão", "PPWR", "Cartão alimentar", "Barreira biopolimérica PFAS-free em cartão repulpável", 33600.0, 86),
                    ("PapierBarriere GmbH", "DE", "Papel & Cartão", "PPWR", "Cartão alimentar", "Barreira biopolimérica PFAS-free em cartão repulpável", 34000.0, 84),
                    ("EcoPaper UK Ltd", "UK", "Papel & Cartão", "PPWR", "Cartão alimentar", "Barreira biopolimérica PFAS-free em cartão repulpável", 32000.0, 82),
                ]
                lead_ids = []
                for nm, ctry, sec, direc, sub, chal, bud, sc in sample_leads:
                    c.execute(
                        """
                        INSERT INTO leads (company_name, country, sector, primary_directive, substrate_material,
                                           technical_challenge, target_trl, estimated_budget, lead_score, status,
                                           contact_name, contact_email, website, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, 'TRL 4-6', ?, ?, 'Novo', 'Dr. I&D', 'id@empresa.eu', 'https://empresa.eu', '2026-11-23', '2026-11-23')
                        """,
                        (nm, ctry, sec, direc, sub, chal, bud, sc),
                    )
                    lid = c.lastrowid
                    lead_ids.append(lid)
                    rep = {
                        "feasibility_status": "VIABLE_CANDIDATES",
                        "candidate_solutions": [
                            {
                                "title": "Revestimento Barreira Biopolimérica PFAS-Free (Quitosano + Cera de Carnaúba)",
                                "technical_rationale": "Dispersão aquosa biopolimérica para barreira a gorduras e vapor de água em cartão repulpável conforme PPWR.",
                                "chemical_formulation": {
                                    "active_compounds": [{"name": "Quitosano"}, {"name": "Cera de Carnaúba"}, {"name": "PVA modificado"}]
                                },
                                "mechanical_tests": [{"standard": "TAPPI T 559", "name": "Kit Test Barreira Gorduras"}],
                            }
                        ],
                    }
                    c.execute(
                        "INSERT INTO feasibility_reports (lead_id, problem_hash, feasibility_status, top_probability, report_json, created_at) VALUES (?, ?, 'VIABLE_CANDIDATES', 88.0, ?, '2026-11-23')",
                        (lid, f"hash_{lid}", json.dumps(rep)),
                    )
                conn.commit()
                conn.close()

                # 1. Rebuild clusters (>= 80%)
                rb = rebuild_solution_clusters(similarity_threshold=80.0, db_path=db_path)
                self.assertEqual(rb["clusters_created"], 1)
                self.assertEqual(rb["total_correlated_items"], 4)

                # 2. List & Detail
                lst = list_solution_clusters(db_path=db_path)
                self.assertEqual(lst["summary"]["total_clusters"], 1)
                cid = lst["clusters"][0]["id"]
                detail = get_solution_cluster_detail(cid, db_path=db_path)
                self.assertEqual(len(detail["members"]), 4)
                self.assertEqual(set(detail["countries"].keys()), {"PT", "ES", "DE", "UK"})

                # 3. Batch validation from Anchor
                val = validate_cluster_batch(cid, scientist_name="Dr. João Cientista", db_path=db_path)
                self.assertEqual(val["validated_leads_count"], 4)

                # 4. Batch multi-country 1st-contact proposals (no price + DE cold email blocked)
                props = generate_cluster_proposals_batch(cid, first_contact_no_price=True, db_path=db_path)
                self.assertEqual(props["generated_count"], 4)
                self.assertEqual(props["cold_email_blocked_count"], 1)
                by_ctry = {p["country"]: p for p in props["proposals"]}
                self.assertEqual(by_ctry["PT"]["proposal_language"], "PT")
                self.assertEqual(by_ctry["ES"]["proposal_language"], "ES")
                self.assertEqual(by_ctry["DE"]["proposal_language"], "EN")
                self.assertFalse(by_ctry["DE"]["eprivacy"]["cold_email_allowed"])
                self.assertIn("Forschungszulage", by_ctry["DE"]["fiscal_regime"])
                self.assertIn("RDEC", by_ctry["UK"]["fiscal_regime"])

                # 5. Zoho Bigin Deals payload with Solution_Cluster_Name & Cluster_ID
                bigin = build_zoho_bigin_deals_payload(cluster_id=cid, db_path=db_path)
                self.assertEqual(bigin["module"], "Deals")
                self.assertEqual(bigin["deals_count"], 4)
                self.assertEqual(bigin["data"][0]["Cluster_ID"], "CLU-001")
                self.assertIn("Barreira Biopolimérica PFAS-Free", bigin["data"][0]["Solution_Cluster_Name"])
            finally:
                if prev_pg is not None:
                    os.environ["DATABASE_URL"] = prev_pg
                else:
                    os.environ.pop("DATABASE_URL", None)


if __name__ == "__main__":
    unittest.main()
