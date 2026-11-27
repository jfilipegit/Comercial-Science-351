import os
import sys
import unittest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from country_rules import calculate_retainer_cpq
from proposal_i18n import (
    generate_multilingual_proposal_content,
    normalize_proposal_language,
)


class TestMultilingualProposals(unittest.TestCase):
    def test_auto_default_language_by_country_and_manual_override(self):
        self.assertEqual(normalize_proposal_language(None, "ES"), "ES")
        self.assertEqual(normalize_proposal_language(None, "PT"), "PT")
        self.assertEqual(normalize_proposal_language(None, "FR"), "EN")
        self.assertEqual(normalize_proposal_language(None, "DE"), "EN")
        self.assertEqual(normalize_proposal_language("EN", "PT"), "EN")
        self.assertEqual(normalize_proposal_language("ES", "PT"), "ES")

    def test_spanish_and_english_proposals_respect_no_price_and_no_portuguese_headers(self):
        ret_es = calculate_retainer_cpq(
            country="ES",
            bench_hours=80,
            technician_hours=60,
            consumables_cost=4500,
            duration_months=3,
            first_contact_no_price=True,
            company_name="SP Group",
            contact_email="rd@spg-pack.com",
        )
        prop_es = generate_multilingual_proposal_content(
            language="ES",
            country="ES",
            company_name="SP Group",
            sector="Envases y Plásticos",
            directive="PPWR / Ley 7/2022",
            substrate="Filmes multicamada PET/PE",
            challenge="Redesenho para estruturas monomaterial recicláveis",
            report_data=None,
            retainer_res=ret_es,
            use_llm_translation=False,
        )
        doc_es = prop_es["proposal_document_text"]
        self.assertIn("PROPUESTA TÉCNICA Y COMERCIAL", doc_es)
        self.assertIn("Art. 35", doc_es)
        self.assertIn("LSSI-CE", doc_es)
        self.assertNotIn("PROPOSTA TÉCNICA", doc_es)
        self.assertNotIn("ENQUADRAMENTO FISCAL", doc_es)
        self.assertNotIn("€", doc_es)
        self.assertNotIn("33,600", doc_es)

        ret_en = calculate_retainer_cpq(
            country="PT",
            bench_hours=80,
            technician_hours=60,
            consumables_cost=4500,
            duration_months=6,
            first_contact_no_price=True,
            company_name="Ert Têxtil Portugal, S.A.",
            contact_email="rd@ertgrupo.com",
        )
        prop_en = generate_multilingual_proposal_content(
            language="EN",
            country="PT",
            company_name="Ert Têxtil Portugal, S.A.",
            sector="Functional Textiles",
            directive="REACH / ESPR",
            substrate="Laminados Têxteis PET/PU",
            challenge="Substituição de espumas de PU convencionais em laminação por adesivos termoplásticos recicláveis e monomateriais",
            report_data=None,
            retainer_res=ret_en,
            use_llm_translation=False,
        )
        doc_en = prop_en["proposal_document_text"]
        self.assertIn("TECHNICAL & COMMERCIAL PROPOSAL", doc_en)
        self.assertIn("SIFIDE II", doc_en)
        self.assertIn("GDPR", doc_en)
        self.assertNotIn("PROPOSTA TÉCNICA", doc_en)
        self.assertNotIn("ABORDAGEM COMERCIAL", doc_en)
        self.assertNotIn("€", doc_en)


if __name__ == "__main__":
    unittest.main(verbosity=2)
