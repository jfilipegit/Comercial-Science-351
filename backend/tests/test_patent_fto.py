"""Testes unitários e de integração para a Blindagem de PI / FTO Preliminar."""
import sys
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from country_rules import calculate_retainer_cpq
from proposal_i18n import generate_multilingual_proposal_content
from scientific_engine.patent_fto import (
    FTO_STATUS_ACTIVE_RISK,
    FTO_STATUS_CLIENT_PARTNER,
    FTO_STATUS_FREE,
    LLM_PATENT_FTO_POLICY_BLOCK,
    build_patent_fto_assessment,
    classify_patent_fto,
)


class TestPatentFtoGuardrails(unittest.TestCase):
    def test_three_operational_fto_scenarios_and_design_around(self):
        # 1. Patente expirada (>20 anos) -> [VIA LIVRE]
        expired_pat = {
            "source": "EPO OPS",
            "title": "Old Biopolymer Barrier Coating",
            "doi": "PATENT:EP1234567B1",
            "publication_number": "EP1234567B1",
            "family_id": "111222",
            "applicant": "ThirdParty Coatings Corp",
            "priority_date": "20020315",
            "kind_code": "B1",
            "jurisdictions": ["EP", "ES", "PT"],
            "domain_tag": "patent_fto",
        }
        c1 = classify_patent_fto(expired_pat, target_country="ES", target_company_name="Envases Iberia S.A.", current_year=2026)
        self.assertEqual(c1["fto_classification"], FTO_STATUS_FREE)
        self.assertEqual(c1["legal_status"], "Expirada")
        self.assertEqual(c1["expected_expiration_date"], "2022-03-15")

        # 2. Patente ativa apenas nos EUA (sem proteção em ES/EP/WO) -> [VIA LIVRE] territorial em ES
        us_only_pat = {
            "source": "Google Patents",
            "title": "US Only Polymer Formulation",
            "doi": "PATENT:US11456789B2",
            "publication_number": "US11456789B2",
            "family_id": "333444",
            "applicant": "US Polymers Inc",
            "priority_date": "2020-05-10",
            "kind_code": "B2",
            "jurisdictions": ["US"],
            "domain_tag": "patent_fto",
        }
        c2 = classify_patent_fto(us_only_pat, target_country="ES", target_company_name="Envases Iberia S.A.", current_year=2026)
        self.assertEqual(c2["fto_classification"], FTO_STATUS_FREE)
        self.assertFalse(c2["protected_in_target_country"])

        # 3. Patente ativa EP cobrindo ES/PT -> [⚠️ PATENTE ATIVA — REQUER DESIGN-AROUND OU LICENCIAMENTO]
        active_ep_pat = {
            "source": "EPO OPS",
            "title": "PFAS-Free Chitosan Crosslinked Paper Coating",
            "doi": "PATENT:EP3987654B1",
            "publication_number": "EP3987654B1",
            "family_id": "555666",
            "applicant": "Competitor Packaging GmbH",
            "priority_date": "2021-06-01",
            "kind_code": "B1",
            "jurisdictions": ["EP", "DE", "ES", "PT"],
            "domain_tag": "patent_fto",
        }
        c3 = classify_patent_fto(active_ep_pat, target_country="ES", target_company_name="Envases Iberia S.A.", current_year=2026)
        self.assertEqual(c3["fto_classification"], FTO_STATUS_ACTIVE_RISK)
        self.assertEqual(c3["legal_status"], "Ativa / Concedida")
        self.assertEqual(c3["expected_expiration_date"], "2041-06-01")
        self.assertTrue(c3["protected_in_target_country"])

        # 4. Patente de fornecedor/parceiro (BASF) ou do próprio cliente -> [PATENTE DO CLIENTE / PARCEIRO]
        partner_pat = {
            "source": "EPO OPS",
            "title": "Bio-based Dispersant Additive",
            "doi": "PATENT:EP4001122A1",
            "publication_number": "EP4001122A1",
            "family_id": "777888",
            "applicant": "BASF SE",
            "priority_date": "2022-01-20",
            "kind_code": "A1",
            "jurisdictions": ["EP"],
            "domain_tag": "patent_fto",
        }
        c4 = classify_patent_fto(partner_pat, target_country="ES", target_company_name="Envases Iberia S.A.", current_year=2026)
        self.assertEqual(c4["fto_classification"], FTO_STATUS_CLIENT_PARTNER)

        # Avaliação agregada + Design-Around obrigatório + Salvaguarda Jurídica em PT/ES/EN
        assessment = build_patent_fto_assessment(
            [expired_pat, us_only_pat, active_ep_pat, partner_pat],
            target_country="ES",
            target_company_name="Envases Iberia S.A.",
            substrate="Cartão alimentar",
            challenge="Barreira PFAS-free",
            sector_name="Papel & Cartão",
            language="ES",
        )
        self.assertEqual(assessment["patents_analyzed_count"], 4)
        self.assertEqual(assessment["via_livre_count"], 2)
        self.assertEqual(assessment["active_risk_count"], 1)
        self.assertEqual(assessment["client_partner_count"], 1)
        self.assertTrue(assessment["design_around_required"])
        self.assertGreaterEqual(len(assessment["design_around_recommendations"]), 3)
        self.assertIn("NUNCA recomendar a reprodução comercial direta", LLM_PATENT_FTO_POLICY_BLOCK)

        # Verificar inclusão automática na proposta multilingue (ES, PT, EN)
        cpq = calculate_retainer_cpq(
            country="ES", bench_hours=80, technician_hours=60, consumables_cost=4500.0, first_contact_no_price=True
        )
        for lang, marker in [("PT", "Salvaguarda Jurídica"), ("ES", "Salvaguarda Jurídica"), ("EN", "Legal Safeguard")]:
            prop = generate_multilingual_proposal_content(
                language=lang,
                country="ES",
                company_name="Envases Iberia S.A.",
                sector="Papel & Cartão",
                directive="PPWR",
                substrate="Cartão alimentar",
                challenge="Barreira PFAS-free",
                report_data={"patent_fto_assessment": assessment},
                retainer_res=cpq,
                use_llm_translation=False,
            )
            self.assertIn(marker, prop["proposal_document_text"])
            self.assertIn("EP3987654B1", prop["proposal_document_text"])
            self.assertIn("Design-Around", prop["proposal_document_text"])


if __name__ == "__main__":
    unittest.main()
