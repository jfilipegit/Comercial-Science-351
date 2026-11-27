"""Testes unitários para o módulo ESG/EINF Harvester e contador de evidências ESG no Dossiê."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from db_core import get_db_connection
from lead_discovery.enrichment import init_enrichment_tables
from lead_discovery.esg_einf_harvester import (
    _is_non_manufacturing_esg_entity,
    extract_esg_evidences_from_text,
)
from lead_discovery.justification import build_lead_qualification_dossier
from lead_discovery.scanner import init_lead_discovery_tables
from scientific_engine.cache import init_scientific_tables


class TestEsgEinfHarvester(unittest.TestCase):
    def test_extract_esg_evidences_and_non_manufacturing_filter(self):
        sample_pdf_text = (
            "Estado de Información No Financiera 2025. CIF: A12345678. "
            "Nuestro objetivo de ecodiseño para 2028 es alcanzar el 65% de plástico reciclado PCR en envases, "
            "frente al 28% actual. Ante los requisitos del Reglamento PPWR y la Ley 7/2022, hemos iniciado "
            "proyectos de I+D+i para sustitución química de PFAS y recubrimientos barrera reciclables."
        )
        ev = extract_esg_evidences_from_text(sample_pdf_text, "Envases Ibéricos S.A.")
        self.assertTrue(ev["has_evidence"])
        self.assertEqual(ev["nif"], "A12345678")
        self.assertTrue(ev["gaps"])
        self.assertTrue(ev["regulations"])
        self.assertTrue(ev["rd_projects"])
        self.assertIn("PPWR", ev["summary"])

        self.assertTrue(_is_non_manufacturing_esg_entity("Banco Santander S.A.", "https://santander.com"))
        self.assertTrue(_is_non_manufacturing_esg_entity("Iberdrola S.A.", "https://iberdrola.es"))
        self.assertFalse(_is_non_manufacturing_esg_entity("Envases Ibéricos S.A.", "https://envasesibericos.es"))

    def test_dossier_esg_count_reflects_einf_and_esg_signals(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "esg_test.db")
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
                        scientist_name TEXT, scientist_notes TEXT, proposal_generated INTEGER DEFAULT 0,
                        signal_origin TEXT, sector TEXT, created_at TEXT, updated_at TEXT
                    )
                    """
                )
                c.execute(
                    """
                    INSERT INTO leads (company_name, country, website, primary_directive, lead_score, signal_origin, sector)
                    VALUES ('Envases Ibéricos S.A.', 'ES', 'https://envasesibericos.es', 'PPWR', 80, 'Relatório ESG / Sustentabilidade', 'Embalagens & Plásticos')
                    """
                )
                lid = c.lastrowid
                conn.commit()
                conn.close()
                init_lead_discovery_tables(db_path)
                init_enrichment_tables(db_path)
                init_scientific_tables(db_path)

                conn = get_db_connection(db_path)
                c = conn.cursor()
                c.execute(
                    """
                    INSERT INTO lead_signals (lead_id, signal_type, source_name, title, excerpt, source_url, detected_at)
                    VALUES (?, 'Relatório ESG / EINF', 'PDF ESG / EINF', 'EINF 2025: Envases Ibéricos', 'Meta 65% PCR vs 28% atual; PPWR.', 'https://envasesibericos.es/einf.pdf', '2026-11-25')
                    """,
                    (lid,),
                )
                conn.commit()
                conn.close()

                dossier = build_lead_qualification_dossier(lid, db_path=db_path)
                self.assertEqual(dossier["pillars"]["esg_and_rd"]["esg_count"], 1)
                self.assertIn("Relatório ESG", dossier["active_pillars"])
            finally:
                if prev_pg is not None:
                    os.environ["DATABASE_URL"] = prev_pg
                else:
                    os.environ.pop("DATABASE_URL", None)


if __name__ == "__main__":
    unittest.main()
