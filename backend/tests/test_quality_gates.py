"""Testes unitários e de integração para os Quality Gates & Entity Resolution (Regras 1-4)."""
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
from lead_discovery.quality_gates import (
    enforce_dm_and_nominal_email_on_db,
    evaluate_industrial_admission,
    find_canonical_duplicate,
    is_generic_email,
    merge_lead_into_survivor,
    normalize_canonical_company_name,
    normalize_root_domain,
    normalize_tax_id,
)
from lead_discovery.scanner import init_lead_discovery_tables
from scientific_engine.cache import init_scientific_tables


class TestQualityGatesAndEntityResolution(unittest.TestCase):
    def test_rule1_industrial_admission_and_sector_consistency(self):
        # Bloquear não-industriais, instituições e nomes inválidos
        for cname, web in [
            ("Cami Vell Restaurante Sl", "https://camivell.com"),
            ("Catering Cinco S.L.", "https://cateringcinco.com"),
            ("Broseta Abogados", "https://broseta.com"),
            ("DHL Supply Chain Spain", "https://dhl.com"),
            ("♻️ Ley 7/2022 de residuos", "https://sintac.es"),
            ("AIMPLAS Instituto Tecnológico", "https://aimplas.es"),
            ("Informa", "https://informa.es"),
            ("Clínica Dentária Central", "https://clinicadental.pt"),
        ]:
            ok, reason, _ = evaluate_industrial_admission(company_name=cname, website=web, country="ES")
            self.assertFalse(ok, f"Devia bloquear {cname} ({web})")
            self.assertTrue(reason)

        # Permitir fabricantes industriais reais (ex: Torraspapel NÃO pode colidir com ASPAPEL)
        ok_tp, _, _ = evaluate_industrial_admission(
            company_name="Torraspapel (Lecta)", website="https://torraspapel.com", sector="Papel & Cartão", country="ES"
        )
        self.assertTrue(ok_tp)

        # Consistência Setor vs Atividade: eletrodomésticos em Têxteis -> reclassificar
        ok_bsh, _, sug = evaluate_industrial_admission(
            company_name="Bsh Electrodomesticos Espana S.A.",
            website="https://bsh-group.com",
            sector="Têxteis Funcionais",
            country="ES",
        )
        self.assertTrue(ok_bsh)
        self.assertEqual(sug, "Vidro, Metais & Cortiça")

    def test_rule2_and_rule4_canonical_dedup_merge_and_nominal_email(self):
        self.assertEqual(normalize_tax_id("Por validar"), "")
        self.assertEqual(normalize_tax_id("ES-A08000630"), "A08000630")
        self.assertEqual(normalize_tax_id("PT 500 123 456"), "500123456")
        self.assertEqual(normalize_root_domain("https://empresa.nestle.es/sobre"), "nestle.es")
        self.assertEqual(normalize_canonical_company_name("Grupo Ercros Ibérica, S.A.U."), "ercros")
        self.assertTrue(is_generic_email("geral@empresa.pt"))
        self.assertFalse(is_generic_email("joao.silva@empresa.pt"))

        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "qg_test.db")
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
                conn.commit()
                conn.close()
                init_lead_discovery_tables(db_path)
                init_enrichment_tables(db_path)
                init_scientific_tables(db_path)

                conn = get_db_connection(db_path)
                c = conn.cursor()
                c.execute(
                    """
                    INSERT INTO leads (company_name, nif, country, city, website, contact_name, contact_role, contact_email, lead_score, signal_origin, sector)
                    VALUES ('Plásticos Iberia, S.A.', 'A12345678', 'ES', 'Valencia', 'https://plasticosiberia.es', 'Carlos Ruiz', 'Director I+D+i', 'info@plasticosiberia.es', 82, 'ANAIP', 'Embalagens & Plásticos')
                    """
                )
                surv_id = c.lastrowid
                c.execute(
                    """
                    INSERT INTO leads (company_name, nif, country, city, website, contact_name, contact_role, contact_email, lead_score, signal_origin, sector)
                    VALUES ('Grupo Plásticos Iberia España S.A.U.', 'A12345678', 'ES', 'Espanha', 'https://www.plasticosiberia.es/home', 'Por enriquecer', 'Operador', 'geral@plasticosiberia.es', 74, 'BDNS', 'Embalagens & Plásticos')
                    """
                )
                dup_id = c.lastrowid
                c.execute(
                    "INSERT INTO lead_signals (lead_id, signal_type, source_name, title, excerpt, source_url, detected_at) VALUES (?, 'Financiamento', 'BDNS', 'Projeto PCR', 'Subvenção', 'https://bdns.es/1', '2026-11-25')",
                    (dup_id,),
                )
                c.execute(
                    """
                    INSERT INTO lead_enrichment_runs (lead_id, status, discovered_domain, mx_valid, email_pattern, general_email, general_phone, company_linkedin, sources_trace_json, candidates_count, executed_at)
                    VALUES (?, 'ok', 'plasticosiberia.es', 1, 'first.last', '', '', '', '[]', 1, '2026-11-25')
                    """,
                    (surv_id,),
                )
                conn.commit()

                found_id, match_type = find_canonical_duplicate(
                    conn, company_name="Plasticos Iberia", website="https://plasticosiberia.es", nif="ES-A12345678", country="ES", exclude_lead_id=dup_id
                )
                self.assertEqual(found_id, surv_id)
                self.assertEqual(match_type, "nif_exact")

                merge_lead_into_survivor(conn, surv_id, dup_id, "nif_exact")
                conn.commit()
                c.execute("SELECT COUNT(*) FROM leads")
                self.assertEqual(c.fetchone()[0], 1)
                c.execute("SELECT COUNT(*) FROM lead_signals WHERE lead_id = ?", (surv_id,))
                self.assertGreaterEqual(c.fetchone()[0], 1)

                # Regra 4: Mover info@ para general_email e promover carlos.ruiz@plasticosiberia.es
                stats = enforce_dm_and_nominal_email_on_db(conn, dry_run=False)
                self.assertEqual(stats["generic_moved_to_general"], 1)
                self.assertEqual(stats["nominal_emails_promoted"], 1)
                c.execute("SELECT contact_email FROM leads WHERE id = ?", (surv_id,))
                self.assertEqual(c.fetchone()[0], "carlos.ruiz@plasticosiberia.es")
                c.execute("SELECT general_email FROM lead_enrichment_runs WHERE lead_id = ?", (surv_id,))
                self.assertEqual(c.fetchone()[0], "info@plasticosiberia.es")
                conn.close()
            finally:
                if prev_pg is not None:
                    os.environ["DATABASE_URL"] = prev_pg
                else:
                    os.environ.pop("DATABASE_URL", None)


if __name__ == "__main__":
    unittest.main()
