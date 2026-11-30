"""
Testes unitários e de integração para a Expansão do Repositório Científico Global
(Just-in-Time RAG Unificado PT + ES + CH — 10 novos conectores abertos, FTO WO/CH,
NIST Termoquímica e Filtro Regulatório Ativo ECHA + EFSA).
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from db_core import get_db_connection
from scientific_engine import cache as cache_mod
from scientific_engine import connectors as conn_mod
from scientific_engine import synthesizer as synth_mod
from scientific_engine.connectors import (
    GLOBAL_SCIENTIFIC_POOL_REGISTRY,
    AramisScientificConnector,
    DoraLib4riConnector,
    EchaRegulatoryConnector,
    EfsaOpenFoodToxConnector,
    EthResearchCollectionConnector,
    InfoscienceEpflConnector,
    NistWebbookConnector,
    SwissregPatentConnector,
    WipoPatentscopeConnector,
    ZenodoConnector,
)
from scientific_engine.knowledge_guardrails import (
    check_regulatory_conflicts,
    classify_validation_regime,
    evaluate_active_regulatory_filter,
    evaluate_sector_chemical_compliance,
)
from scientific_engine.patent_fto import (
    FTO_STATUS_ACTIVE_RISK,
    FTO_STATUS_FREE,
    build_patent_fto_assessment,
    classify_patent_fto,
    is_patent_record,
)
from scientific_engine.synthesizer import _build_candidates, analyze_feasibility


def _make_mock_response(payload: Any, status_code: int = 200, content_type: str = "application/json") -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.headers = {"Content-Type": content_type}
    if isinstance(payload, (dict, list)):
        resp.text = json.dumps(payload, ensure_ascii=False)
        resp.json.return_value = payload
    else:
        resp.text = str(payload)
        resp.json.side_effect = ValueError("not json")
    if status_code >= 400:
        resp.raise_for_status.side_effect = RuntimeError(f"HTTP {status_code}")
    else:
        resp.raise_for_status.return_value = None
    return resp


EXPECTED_10_PROVIDERS = {
    "aramis_ch": "ARAMIS (Innosuisse CH)",
    "eth_research": "ETH Research Collection",
    "dora_lib4ri": "DORA (Empa / PSI / Eawag)",
    "infoscience_epfl": "Infoscience (EPFL)",
    "zenodo": "Zenodo Open Science",
    "wipo_patentscope": "WIPO PATENTSCOPE (WO)",
    "swissreg_ipi": "Swissreg (IPI CH)",
    "nist_webbook": "NIST Chemistry WebBook",
    "echa_reach": "ECHA (SVHC / Anexo XVII)",
    "efsa_openfoodtox": "EFSA OpenFoodTox",
}


class _IsolatedDbTestCase(unittest.TestCase):
    """Isola completamente cache SQL e api_usage_logs num SQLite temporário por teste."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self._tmp.name, "test_global_rag.db")
        self._orig_cache_conn = cache_mod.get_db_connection
        self._orig_synth_conn = synth_mod.get_db_connection

        def _test_conn(db_path: Any = None):
            return get_db_connection(db_path=self.db_path)

        self._p_cache = patch.object(cache_mod, "get_db_connection", side_effect=_test_conn)
        self._p_synth = patch.object(synth_mod, "get_db_connection", side_effect=_test_conn)
        self._p_cache.start()
        self._p_synth.start()
        cache_mod.init_scientific_tables(db_path=self.db_path)

    def tearDown(self) -> None:
        self._p_cache.stop()
        self._p_synth.stop()
        self._tmp.cleanup()

    def _get_usage_rows(self, provider: str) -> List[Dict[str, Any]]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT provider, operation, cache_hit, credits_used, query_text FROM api_usage_logs WHERE provider = ? ORDER BY id ASC",
                (provider,),
            ).fetchall()
        ]
        conn.close()
        return rows


class TestTenOpenConnectorsAndCache(_IsolatedDbTestCase):
    def test_registry_contains_all_10_new_providers(self) -> None:
        reg_map = dict(GLOBAL_SCIENTIFIC_POOL_REGISTRY)
        for prov_id in EXPECTED_10_PROVIDERS:
            self.assertIn(prov_id, reg_map, f"Provider '{prov_id}' em falta no GLOBAL_SCIENTIFIC_POOL_REGISTRY")

    def test_aramis_connector_http_and_cache(self) -> None:
        html_body = (
            '<html><body>'
            '<a href="/Grunddaten/?ProjectID=61234">PFAS-free Bio-based Cellulose Barrier Coatings for Packaging</a>'
            '</body></html>'
        )
        with patch("scientific_engine.connectors.requests.get", return_value=_make_mock_response(html_body, content_type="text/html")) as m_get:
            c = AramisScientificConnector()
            r1, a1 = c.search("cellulose chitosan barrier", max_results=1)
            self.assertEqual(len(r1), 1)
            self.assertEqual(a1["provider"], "aramis_ch")
            self.assertEqual(a1["source"], "ARAMIS (Innosuisse CH)")
            self.assertFalse(a1["cache_hit"])
            self.assertEqual(r1[0]["doi"], "ARAMIS:61234")
            self.assertEqual(m_get.call_count, 1)
            self.assertNotIn("serper", m_get.call_args[0][0].lower())

            # 2.ª chamada deve vir da cache SQL (ZERO chamadas HTTP extra)
            r2, a2 = c.search("cellulose chitosan barrier", max_results=1)
            self.assertEqual(len(r2), 1)
            self.assertTrue(a2["cache_hit"])
            self.assertEqual(m_get.call_count, 1)

        logs = self._get_usage_rows("aramis_ch")
        self.assertEqual([x["cache_hit"] for x in logs], [0, 1])

    def test_eth_research_collection_connector_http_and_cache(self) -> None:
        oai_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/">'
            '<ListRecords><record><header><identifier>oai:ethz:654321</identifier></header>'
            '<metadata><oai_dc:dc xmlns:oai_dc="http://www.openarchives.org/OAI/2.0/oai_dc/" xmlns:dc="http://purl.org/dc/elements/1.1/">'
            '<dc:title>Chitosan-Carnauba Wax Nanocomposite Barrier on Cellulose</dc:title>'
            '<dc:description>ETH Zurich materials study achieving WVTR 7.5 g/m2.</dc:description>'
            '<dc:date>2024-05-10</dc:date>'
            '<dc:identifier>https://doi.org/10.3929/ethz-b-000654321</dc:identifier>'
            '</oai_dc:dc></metadata></record></ListRecords></OAI-PMH>'
        )
        with patch("scientific_engine.connectors.requests.get", return_value=_make_mock_response(oai_xml, content_type="application/xml")) as m_get:
            c = EthResearchCollectionConnector()
            r1, a1 = c.search("chitosan cellulose barrier")
            self.assertEqual(len(r1), 1)
            self.assertEqual(a1["provider"], "eth_research")
            self.assertEqual(a1["source"], "ETH Research Collection")
            self.assertEqual(r1[0]["doi"], "10.3929/ethz-b-000654321")
            self.assertFalse(a1["cache_hit"])

            r2, a2 = c.search("chitosan cellulose barrier")
            self.assertTrue(a2["cache_hit"])
            self.assertEqual(len(r2), 1)
            self.assertEqual(m_get.call_count, 1)

        logs = self._get_usage_rows("eth_research")
        self.assertEqual([x["cache_hit"] for x in logs], [0, 1])

    def test_dora_lib4ri_connector_http_and_cache(self) -> None:
        oai_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/">'
            '<ListRecords><record><header><identifier>oai:dora.lib4ri.ch:empa:34567</identifier></header>'
            '<metadata><oai_dc:dc xmlns:oai_dc="http://www.openarchives.org/OAI/2.0/oai_dc/" xmlns:dc="http://purl.org/dc/elements/1.1/">'
            '<dc:title>Empa Sustainable Polymer Barrier Coatings with Chitosan and Montmorillonite</dc:title>'
            '<dc:description>Experimental validation of waterborne grease-resistant coatings for paperboard.</dc:description>'
            '<dc:date>2024</dc:date>'
            '<dc:identifier>10.1016/j.porgcoat.2024.108111</dc:identifier>'
            '</oai_dc:dc></metadata></record></ListRecords></OAI-PMH>'
        )
        with patch("scientific_engine.connectors.requests.get", return_value=_make_mock_response(oai_xml, content_type="application/xml")) as m_get:
            c = DoraLib4riConnector()
            r1, a1 = c.search("chitosan montmorillonite barrier")
            self.assertEqual(len(r1), 1)
            self.assertEqual(a1["provider"], "dora_lib4ri")
            self.assertEqual(a1["source"], "DORA (Empa / PSI / Eawag)")
            self.assertEqual(r1[0]["doi"], "10.1016/j.porgcoat.2024.108111")

            r2, a2 = c.search("chitosan montmorillonite barrier")
            self.assertTrue(a2["cache_hit"])
            self.assertEqual(m_get.call_count, 1)

        logs = self._get_usage_rows("dora_lib4ri")
        self.assertEqual([x["cache_hit"] for x in logs], [0, 1])

    def test_infoscience_epfl_connector_http_and_cache(self) -> None:
        payload = {
            "_embedded": {
                "searchResult": {
                    "_embedded": {
                        "objects": [
                            {
                                "_embedded": {
                                    "indexableObject": {
                                        "handle": "20.500.14299/201999",
                                        "metadata": {
                                            "dc.title": [{"value": "Bio-based Lignin and Citric Acid Crosslinked Films"}],
                                            "dc.description.abstract": [{"value": "EPFL polymer laboratory synthesis with tensile strength 48 MPa."}],
                                            "dc.date.issued": [{"value": "2025-02-01"}],
                                            "dc.identifier.doi": [{"value": "10.5075/epfl-201999"}],
                                        },
                                    }
                                }
                            }
                        ]
                    }
                }
            }
        }
        with patch("scientific_engine.connectors.requests.get", return_value=_make_mock_response(payload)) as m_get:
            c = InfoscienceEpflConnector()
            r1, a1 = c.search("lignin citric acid film")
            self.assertEqual(len(r1), 1)
            self.assertEqual(a1["provider"], "infoscience_epfl")
            self.assertEqual(a1["source"], "Infoscience (EPFL)")
            self.assertEqual(r1[0]["doi"], "10.5075/epfl-201999")

            r2, a2 = c.search("lignin citric acid film")
            self.assertTrue(a2["cache_hit"])
            self.assertEqual(m_get.call_count, 1)

        logs = self._get_usage_rows("infoscience_epfl")
        self.assertEqual([x["cache_hit"] for x in logs], [0, 1])

    def test_zenodo_connector_http_and_cache(self) -> None:
        payload = {
            "hits": {
                "hits": [
                    {
                        "id": 998877,
                        "doi": "10.5281/zenodo.998877",
                        "metadata": {
                            "title": "Open Dataset on Fluorine-Free Cellulose Coatings (Chitosan + Carnauba Wax)",
                            "description": "Experimental WVTR and Kit Test measurements for PFAS-free food packaging.",
                            "publication_date": "2024-09-12",
                            "resource_type": {"type": "publication"},
                            "keywords": ["chitosan", "carnauba wax", "barrier"],
                        },
                        "links": {"self_html": "https://zenodo.org/records/998877"},
                    }
                ]
            }
        }
        with patch("scientific_engine.connectors.requests.get", return_value=_make_mock_response(payload)) as m_get:
            c = ZenodoConnector()
            r1, a1 = c.search("chitosan carnauba wax")
            self.assertEqual(len(r1), 1)
            self.assertEqual(a1["provider"], "zenodo")
            self.assertEqual(a1["source"], "Zenodo Open Science")
            self.assertEqual(r1[0]["doi"], "10.5281/zenodo.998877")

            r2, a2 = c.search("chitosan carnauba wax")
            self.assertTrue(a2["cache_hit"])
            self.assertEqual(m_get.call_count, 1)

        logs = self._get_usage_rows("zenodo")
        self.assertEqual([x["cache_hit"] for x in logs], [0, 1])

    def test_wipo_patentscope_connector_http_cache_and_fallback(self) -> None:
        payload = {
            "patents": [
                {
                    "publication_number": "WO2023145678A1",
                    "title": "Fluorine-free Greaseproof Chitosan Coating Composition",
                    "abstract": "International PCT patent application covering cellulose coating with citric acid.",
                    "applicant": "Helvetia Coatings AG",
                    "priority_date": "2022-04-01",
                    "legal_status": "Pending",
                    "designated_states": ["WO", "EP", "CH", "ES", "PT"],
                }
            ]
        }
        with patch("scientific_engine.connectors.requests.get", return_value=_make_mock_response(payload)) as m_get:
            c = WipoPatentscopeConnector()
            r1, a1 = c.search("chitosan coating cellulose")
            self.assertEqual(len(r1), 1)
            self.assertEqual(a1["provider"], "wipo_patentscope")
            self.assertEqual(a1["source"], "WIPO PATENTSCOPE (WO)")
            self.assertEqual(r1[0]["publication_number"], "WO2023145678A1")
            self.assertEqual(r1[0]["applicant"], "Helvetia Coatings AG")
            self.assertIn("CH", r1[0]["jurisdictions"])

            r2, a2 = c.search("chitosan coating cellulose")
            self.assertTrue(a2["cache_hit"])
            self.assertEqual(m_get.call_count, 1)

        # Fallback gracioso quando a rede/endpoint WIPO falha (sem crash)
        with patch("scientific_engine.connectors.requests.get", side_effect=RuntimeError("timeout")), patch.object(
            conn_mod, "EPO_OPS_CONSUMER_KEY", ""
        ):
            r_err, a_err = WipoPatentscopeConnector().search("unknown polymer xyz")
            self.assertEqual(r_err, [])
            self.assertEqual(a_err["provider"], "wipo_patentscope")
            self.assertEqual(a_err["status"], "degraded")

        logs = self._get_usage_rows("wipo_patentscope")
        self.assertGreaterEqual(len(logs), 2)
        self.assertEqual(logs[0]["cache_hit"], 0)
        self.assertEqual(logs[1]["cache_hit"], 1)

    def test_swissreg_patent_connector_http_and_cache(self) -> None:
        payload = {
            "patents": [
                {
                    "patentNumber": "CH719234B1",
                    "title": "Waterborne Biopolymer Barrier Dispersion for Swiss Packaging",
                    "abstract": "Swiss patent for crosslinked biopolymer coating applied to paperboard.",
                    "holder": "Zurich Polymer Tech AG",
                    "priorityDate": "2021-09-10",
                    "status": "In Kraft",
                    "jurisdictions": ["CH"],
                }
            ]
        }
        with patch("scientific_engine.connectors.requests.get", return_value=_make_mock_response(payload)) as m_get:
            c = SwissregPatentConnector()
            r1, a1 = c.search("biopolymer barrier coating")
            self.assertEqual(len(r1), 1)
            self.assertEqual(a1["provider"], "swissreg_ipi")
            self.assertEqual(a1["source"], "Swissreg (IPI CH)")
            self.assertEqual(r1[0]["publication_number"], "CH719234B1")
            self.assertEqual(r1[0]["applicant"], "Zurich Polymer Tech AG")
            self.assertEqual(r1[0]["jurisdictions"], ["CH"])

            r2, a2 = c.search("biopolymer barrier coating")
            self.assertTrue(a2["cache_hit"])
            self.assertEqual(m_get.call_count, 1)

        logs = self._get_usage_rows("swissreg_ipi")
        self.assertEqual([x["cache_hit"] for x in logs], [0, 1])

    def test_nist_webbook_connector_live_fallback_and_cache(self) -> None:
        nist_html = (
            "<html><body><strong>CAS Registry Number:</strong> 77-92-9 "
            "<strong>Formula</a>:</strong> C6H8O7 "
            "T<sub>fus</sub> 426.15 K IR Spectrum Mass Spectrum Phase change data</body></html>"
        )
        with patch("scientific_engine.connectors.requests.get", return_value=_make_mock_response(nist_html, content_type="text/html")) as m_get:
            c = NistWebbookConnector()
            d1 = c.lookup_compound("citric acid")
            self.assertIsNotNone(d1)
            assert d1 is not None
            self.assertEqual(d1["provider"], "nist_webbook")
            self.assertEqual(d1["source"], "NIST Chemistry WebBook")
            self.assertEqual(d1["cas"], "77-92-9")
            self.assertEqual(d1["melting_point_c"], 153.0)
            self.assertEqual(d1["decomposition_temp_c"], 175.0)
            self.assertEqual(d1["source_mode"], "nist_webbook_live")

            # Cache hit -> não chama HTTP novamente
            d2 = c.lookup_compound("citric acid")
            self.assertEqual(d2["cas"], "77-92-9")
            self.assertEqual(m_get.call_count, 1)

        # Fallback estruturado quando HTTP falha para polímero comum (chitosan)
        with patch("scientific_engine.connectors.requests.get", side_effect=RuntimeError("network down")):
            d_fb = NistWebbookConnector().lookup_compound("chitosan")
            self.assertIsNotNone(d_fb)
            assert d_fb is not None
            self.assertEqual(d_fb["source_mode"], "nist_structured_fallback")
            self.assertEqual(d_fb["decomposition_temp_c"], 220.0)

        logs = self._get_usage_rows("nist_webbook")
        self.assertEqual(logs[0]["cache_hit"], 0)
        self.assertEqual(logs[1]["cache_hit"], 1)

    def test_echa_and_efsa_connectors_http_and_cache(self) -> None:
        echa_payload = {"items": [{"name": "PFOA", "svhc": True, "annexXVII": True, "h_codes": ["H360D"]}]}
        with patch("scientific_engine.connectors.requests.get", return_value=_make_mock_response(echa_payload)) as m_get:
            echa = EchaRegulatoryConnector()
            res1 = echa.screen_substance("pfoa")
            self.assertTrue(res1["blocked"])
            self.assertEqual(res1["provider"], "echa_reach")
            self.assertEqual(res1["source"], "ECHA (SVHC / Anexo XVII)")
            self.assertIn("PFAS", res1["categories"])

            res2 = echa.screen_substance("pfoa")
            self.assertTrue(res2["blocked"])
            self.assertEqual(m_get.call_count, 1)

        efsa_payload = {"items": [{"name": "bisphenol a", "fcm_restricted": True, "reason": "Reg. UE 2024/3190 FCM ban"}]}
        with patch("scientific_engine.connectors.requests.get", return_value=_make_mock_response(efsa_payload)) as m_get:
            efsa = EfsaOpenFoodToxConnector()
            f1 = efsa.screen_substance("bisphenol a", context="embalagem contacto alimentar Reg. 10/2011")
            self.assertTrue(f1["blocked"])
            self.assertFalse(f1["food_contact_compliant"])
            self.assertEqual(f1["provider"], "efsa_openfoodtox")
            self.assertEqual(f1["source"], "EFSA OpenFoodTox")

            f2 = efsa.screen_substance("bisphenol a", context="embalagem contacto alimentar Reg. 10/2011")
            self.assertTrue(f2["blocked"])
            self.assertEqual(m_get.call_count, 1)

        self.assertEqual([x["cache_hit"] for x in self._get_usage_rows("echa_reach")], [0, 1])
        self.assertEqual([x["cache_hit"] for x in self._get_usage_rows("efsa_openfoodtox")], [0, 1])


class TestPatentFtoWoChMandatoryScreening(unittest.TestCase):
    def test_wo_and_ch_active_patents_require_design_around_marker_everywhere(self) -> None:
        # 1. Patente ativa CH via Swissreg (IPI CH) no mercado-alvo CH
        ch_pat = {
            "source": "Swissreg (IPI CH)",
            "provider": "swissreg_ipi",
            "title": "Crosslinked Cellulose Barrier Composition",
            "doi": "PATENT:CH719234B1",
            "publication_number": "CH719234B1",
            "applicant": "Alpen Barrier Systems AG",
            "priority_date": "2022-03-10",
            "kind_code": "B1",
            "legal_status": "In Kraft",
            "jurisdictions": ["CH"],
            "domain_tag": "patent_fto",
        }
        # 2. Patente PCT ativa WO via WIPO PATENTSCOPE designando EP/CH
        wo_pat = {
            "source": "WIPO PATENTSCOPE (WO)",
            "provider": "wipo_patentscope",
            "title": "PFAS-Free Bio-Wax Dispersion for Foodboard",
            "doi": "PATENT:WO2023145678A1",
            "publication_number": "WO2023145678A1",
            "applicant": "Nordic Coatings AB",
            "priority_date": "2023-01-15",
            "kind_code": "A1",
            "legal_status": "Pending",
            "jurisdictions": ["WO"],
            "designated_states": ["EP", "CH", "ES", "PT"],
            "domain_tag": "patent_fto",
        }
        # 3. Patente CH caducada ("Erloschen") -> VIA LIVRE
        lapsed_ch_pat = {
            "source": "Swissreg (IPI CH)",
            "provider": "swissreg_ipi",
            "title": "Legacy Wax Paper Coating",
            "doi": "PATENT:CH695111B1",
            "publication_number": "CH695111B1",
            "applicant": "Old Swiss Paper AG",
            "priority_date": "2010-05-01",
            "legal_status": "Erloschen",
            "jurisdictions": ["CH"],
            "domain_tag": "patent_fto",
        }

        self.assertTrue(is_patent_record(ch_pat))
        self.assertTrue(is_patent_record(wo_pat))

        c_ch = classify_patent_fto(ch_pat, target_country="CH", target_company_name="Helvetia Pack AG", current_year=2026)
        self.assertEqual(c_ch["fto_classification"], FTO_STATUS_ACTIVE_RISK)
        self.assertEqual(c_ch["fto_warning"], FTO_STATUS_ACTIVE_RISK)
        self.assertIn(FTO_STATUS_ACTIVE_RISK, c_ch["recommended_action"])
        self.assertTrue(c_ch["protected_in_target_country"])
        self.assertTrue(c_ch["direct_copying_prohibited"])
        self.assertEqual(c_ch["applicant"], "Alpen Barrier Systems AG")
        self.assertIn("CH", c_ch["jurisdictions"])

        c_wo_ch = classify_patent_fto(wo_pat, target_country="CH", target_company_name="Helvetia Pack AG", current_year=2026)
        self.assertEqual(c_wo_ch["fto_classification"], FTO_STATUS_ACTIVE_RISK)
        self.assertIn(FTO_STATUS_ACTIVE_RISK, c_wo_ch["recommended_action"])
        self.assertIn("WO", c_wo_ch["jurisdictions"])
        self.assertIn("EP", c_wo_ch["jurisdictions"])
        self.assertIn("CH", c_wo_ch["jurisdictions"])

        c_lapsed = classify_patent_fto(lapsed_ch_pat, target_country="CH", target_company_name="Helvetia Pack AG", current_year=2026)
        self.assertEqual(c_lapsed["fto_classification"], FTO_STATUS_FREE)
        self.assertEqual(c_lapsed["legal_status"], "Caducada")

        # Patente apenas CH avaliada em PT -> VIA LIVRE territorial em PT
        c_ch_in_pt = classify_patent_fto(ch_pat, target_country="PT", target_company_name="Embalagens Lusas S.A.", current_year=2026)
        self.assertEqual(c_ch_in_pt["fto_classification"], FTO_STATUS_FREE)
        self.assertFalse(c_ch_in_pt["protected_in_target_country"])

        # Resumo agregado FTO deve conter o marcador exato + proibir cópia de claims
        assessment = build_patent_fto_assessment(
            [ch_pat, wo_pat, lapsed_ch_pat],
            target_country="CH",
            target_company_name="Helvetia Pack AG",
            substrate="Papel e cartão alimentar",
            challenge="Barreira PFAS-free",
            sector_name="Papel & Cartão",
            language="EN",
        )
        self.assertEqual(assessment["overall_fto_status"], FTO_STATUS_ACTIVE_RISK)
        self.assertEqual(assessment["active_risk_count"], 2)
        self.assertEqual(assessment["via_livre_count"], 1)
        self.assertTrue(assessment["direct_copying_prohibited"])
        self.assertTrue(assessment["design_around_required"])
        self.assertIn(FTO_STATUS_ACTIVE_RISK, assessment["fto_summary"])
        self.assertIn("WIPO PATENTSCOPE", assessment["legal_disclaimer"])
        self.assertIn("Swissreg", assessment["legal_disclaimer"])


class TestActiveEchaEfsaRegulatoryFilter(_IsolatedDbTestCase):
    def test_active_filter_blocks_pfas_d4_d5_d6_cmr_h360_h361_phthalates_bpa_microplastics(self) -> None:
        with patch("scientific_engine.connectors.requests.get", side_effect=RuntimeError("offline fallback")):
            echa = EchaRegulatoryConnector()
            efsa = EfsaOpenFoodToxConnector()

            # 1) PFAS
            res_pfas = evaluate_active_regulatory_filter(["pfoa", "chitosan"], problem_context="Revestimento industrial")
            self.assertFalse(res_pfas["compliant"])
            self.assertIn("pfoa", res_pfas["blocked_agents"])

            # 2) Siloxanos cíclicos D4 / D5 / D6
            for sil in ("d4", "d5", "d6", "octamethylcyclotetrasiloxane", "decamethylcyclopentasiloxane"):
                res_sil = evaluate_active_regulatory_filter([sil], problem_context="Emulsão industrial")
                self.assertFalse(res_sil["compliant"], f"Devia bloquear {sil}")

            # 3) CMR H360 e H361 (via GHS PubChem ou nome)
            pc_h360 = {"suspect_repro_a": {"found": True, "ghs": {"signal": "Danger", "h_codes": ["H360D"]}}}
            pc_h361 = {"suspect_repro_b": {"found": True, "ghs": {"signal": "Warning", "h_codes": ["H361f"]}}}
            self.assertFalse(evaluate_active_regulatory_filter(["suspect_repro_a"], pubchem_map=pc_h360)["compliant"])
            self.assertFalse(evaluate_active_regulatory_filter(["suspect_repro_b"], pubchem_map=pc_h361)["compliant"])
            self.assertFalse(evaluate_active_regulatory_filter(["boric acid"])["compliant"])

            # 4) Ftalatos restritos, BPA e microplásticos Entrada 78
            self.assertFalse(echa.screen_substance("dehp")["blocked"] is False)
            self.assertTrue(echa.screen_substance("bisphenol a")["blocked"])
            self.assertTrue(echa.screen_substance("pmma microbead")["blocked"])

            # 5) EFSA OpenFoodTox bloqueia substâncias restritas em contacto alimentar e aprova seguras
            self.assertTrue(efsa.screen_substance("pfoa", context="food contact 10/2011")["blocked"])
            self.assertTrue(efsa.screen_substance("dehp", context="food contact 1935/2004")["blocked"])
            self.assertFalse(efsa.screen_substance("chitosan", context="food contact 1935/2004")["blocked"])
            self.assertTrue(efsa.screen_substance("chitosan", context="food contact 1935/2004")["food_contact_compliant"])

            # 6) Compostos seguros não são bloqueados (nem "PFAS-free" em texto negado)
            clean = evaluate_active_regulatory_filter(["chitosan", "carnauba wax", "citric acid"], problem_context="PPWR PFAS-free")
            self.assertTrue(clean["compliant"])
            self.assertEqual(check_regulatory_conflicts("Formulação PFAS-free sem D4/D5/D6 com quitosano", "PPWR PFAS-free"), [])

            # 7) Setor 4 continua a isentar sílica amorfa (SiO2)
            regime_s4 = classify_validation_regime("Solas de borracha vulcanizada", "Reforço com sílica amorfa", "footwear_rubber")
            s4_comp = evaluate_sector_chemical_compliance(["silicon dioxide"], regime_s4)
            self.assertTrue(s4_comp["compliant"])

    def test_build_candidates_rejects_pfas_d4_d5_d6_and_cmr_h360_h361(self) -> None:
        regime = classify_validation_regime("Embalagens de papel alimentar", "Barreira a óleos PFAS-free", "cellulose_paper")
        fake_papers = [
            {
                "doi": "10.1000/bad1",
                "title": "PTFE and D4 barrier coating study",
                "abstract": "Tested ptfe with decamethylcyclopentasiloxane and suspect_cmr on paper.",
                "url": "https://doi.org/10.1000/bad1",
                "year": 2024,
                "venue": "Journal Test",
                "source": "OpenAlex",
                "citations": 20,
                "peer_reviewed": True,
                "doi_verified": True,
                "domain_tag": "chemistry",
                "relevance": 0.9,
            },
            {
                "doi": "10.1000/bad2",
                "title": "Follow-up PTFE and D5 coating paper",
                "abstract": "Evaluated ptfe and decamethylcyclopentasiloxane and suspect_cmr WVTR 5 g/m2.",
                "url": "https://doi.org/10.1000/bad2",
                "year": 2024,
                "venue": "Journal Test",
                "source": "OpenAlex",
                "citations": 15,
                "peer_reviewed": True,
                "doi_verified": True,
                "domain_tag": "chemistry",
                "relevance": 0.88,
            },
        ]
        chem_hits = {
            "ptfe": fake_papers,
            "decamethylcyclopentasiloxane": fake_papers,
            "suspect_cmr": fake_papers,
        }
        pubchem_map = {
            "suspect_cmr": {"found": True, "ghs": {"signal": "Danger", "h_codes": ["H360F", "H361"], "severe_cmr": True}},
        }
        cands, rejected = _build_candidates(
            domain="cellulose_paper",
            regime=regime,
            substrate="Papel alimentar",
            challenge="Barreira a gorduras",
            directive="PPWR",
            target_trl="TRL 4-6",
            verified_papers=fake_papers,
            chem_hits=chem_hits,
            val_hits={},
            pubchem_map=pubchem_map,
            problem_context="Papel alimentar contacto alimentar PPWR",
        )
        # A rota contaminada por PTFE + D5 + H360/H361 tem de ser rejeitada!
        lit_cands = [c for c in cands if c["id"].startswith("LIT-SYNTH")]
        self.assertEqual(lit_cands, [])
        self.assertTrue(any("Bloqueio Regulatório Ativo" in r["reason"] for r in rejected))


class TestAnalyzeFeasibilityIntegrationWith10Connectors(_IsolatedDbTestCase):
    def test_analyze_feasibility_includes_all_10_providers_metadata_and_wo_ch_fto(self) -> None:
        def _fake_http_get(url: str, *args: Any, **kwargs: Any) -> MagicMock:
            u = str(url).lower()
            self.assertNotIn("serper", u, "ZERO chamadas Serper permitidas no Pool Científico Global!")

            if "api.openalex.org" in u:
                return _make_mock_response({
                    "results": [
                        {
                            "doi": "https://doi.org/10.1016/j.carbpol.2024.121001",
                            "title": "Chitosan and carnauba wax PFAS-free barrier coatings for cellulose paperboard",
                            "abstract_inverted_index": {
                                "Chitosan": [0], "and": [1], "carnauba": [2], "wax": [3], "with": [4],
                                "citric": [5], "acid": [6], "achieved": [7], "WVTR": [8], "6.5": [9],
                                "g/m2": [10], "on": [11], "cellulose": [12], "paper": [13], "barrier": [14], "coating": [15],
                            },
                            "publication_year": 2024,
                            "cited_by_count": 32,
                            "primary_location": {"source": {"display_name": "Carbohydrate Polymers"}},
                            "concepts": [{"display_name": "Chitosan", "score": 0.9}],
                        }
                    ]
                })
            if "api.crossref.org/works/" in u:
                return _make_mock_response({
                    "message": {
                        "title": ["Verified Barrier Coating Paper"],
                        "container-title": ["Carbohydrate Polymers"],
                        "issued": {"date-parts": [[2024]]},
                    }
                })
            if "api.crossref.org/works" in u:
                return _make_mock_response({
                    "message": {
                        "items": [
                            {
                                "DOI": "10.1021/acssuschemeng.4c00123",
                                "title": ["Grease-resistant chitosan carnauba wax coating on cellulose packaging"],
                                "abstract": "Formulated 4 wt% chitosan and carnauba wax barrier coating with citric acid for cellulose food contact paper.",
                                "published": {"date-parts": [[2024]]},
                                "container-title": ["ACS Sustainable Chemistry & Engineering"],
                                "is-referenced-by-count": 21,
                            }
                        ]
                    }
                })
            if "europepmc" in u:
                return _make_mock_response({"resultList": {"result": []}})
            if "eutils.ncbi.nlm.nih.gov" in u:
                return _make_mock_response({"esearchresult": {"idlist": []}})
            if "ntrs.nasa.gov" in u:
                return _make_mock_response({"results": []})
            if "export.arxiv.org" in u:
                return _make_mock_response("<feed xmlns='http://www.w3.org/2005/Atom'></feed>", content_type="application/xml")
            if "digital.csic.es" in u:
                return _make_mock_response("<html></html>", content_type="text/html")
            if "cordis.europa.eu" in u:
                return _make_mock_response({"hits": {"hit": []}})
            if "aramis.admin.ch" in u:
                return _make_mock_response({
                    "projects": [
                        {
                            "projectId": "70011",
                            "titleEn": "Innosuisse Chitosan Cellulose Grease Barrier for Packaging",
                            "abstractEn": "Chitosan and carnauba wax aqueous coating on cellulose paper with WVTR 8.1 g/m2.",
                            "institution": "Empa",
                            "startDate": "2024-03-01",
                        }
                    ]
                })
            if "research-collection.ethz.ch" in u:
                return _make_mock_response({
                    "_embedded": {
                        "searchResult": {
                            "_embedded": {
                                "objects": [
                                    {
                                        "_embedded": {
                                            "indexableObject": {
                                                "handle": "20.500.11850/9001",
                                                "metadata": {
                                                    "dc.title": [{"value": "ETH Zurich Chitosan Wax Hydrophobic Cellulose Coating"}],
                                                    "dc.description.abstract": [{"value": "Chitosan carnauba wax barrier coating on paperboard."}],
                                                    "dc.date.issued": [{"value": "2024"}],
                                                    "dc.identifier.doi": [{"value": "10.3929/ethz-9001"}],
                                                },
                                            }
                                        }
                                    }
                                ]
                            }
                        }
                    }
                })
            if "dora.lib4ri.ch" in u:
                return _make_mock_response({
                    "docs": [
                        {
                            "PID": "empa:9002",
                            "title": "Empa Cellulose Barrier Film with Chitosan and Citric Acid",
                            "abstract": "Bio-based cellulose barrier coating with chitosan and citric acid achieving Kit Test 10.",
                            "year": 2024,
                        }
                    ]
                })
            if "infoscience.epfl.ch" in u:
                return _make_mock_response({
                    "items": [
                        {
                            "id": "epfl-9003",
                            "title": "EPFL Sustainable Chitosan Polymer Barrier on Paperboard",
                            "abstract": "Aqueous chitosan and carnauba wax barrier coating on cellulose.",
                            "year": 2024,
                        }
                    ]
                })
            if "zenodo.org/api/records" in u:
                return _make_mock_response({
                    "hits": {
                        "hits": [
                            {
                                "id": 9004,
                                "doi": "10.5281/zenodo.9004",
                                "metadata": {
                                    "title": "Zenodo PFAS-Free Cellulose Barrier Coating Benchmark",
                                    "description": "Chitosan and carnauba wax coating on cellulose paper.",
                                    "publication_date": "2024-07-01",
                                    "resource_type": {"type": "publication"},
                                },
                            }
                        ]
                    }
                })
            if "patentscope.wipo.int" in u:
                return _make_mock_response({
                    "patents": [
                        {
                            "publication_number": "WO2024011223A1",
                            "title": "Chitosan Cellulose Grease-Resistant Paper Coating",
                            "abstract": "International PCT patent designating EP, CH, PT, ES for cellulose barrier coating.",
                            "applicant": "Competitor Barrier AG",
                            "priority_date": "2023-02-01",
                            "legal_status": "Pending",
                            "designated_states": ["WO", "EP", "CH", "PT", "ES"],
                        }
                    ]
                })
            if "swissreg.ch" in u:
                return _make_mock_response({
                    "patents": [
                        {
                            "patentNumber": "CH720111B1",
                            "title": "Swiss Chitosan Wax Barrier Coating for Paperboard",
                            "abstract": "Active Swiss patent on biopolymer cellulose coating.",
                            "holder": "Helvetia Barrier Tech AG",
                            "priorityDate": "2022-06-01",
                            "status": "In Kraft",
                            "jurisdictions": ["CH"],
                        }
                    ]
                })
            if "pubchem.ncbi.nlm.nih.gov" in u and "pug_view" in u:
                return _make_mock_response({"Record": {"Section": []}})
            if "pubchem.ncbi.nlm.nih.gov" in u:
                return _make_mock_response({
                    "PropertyTable": {
                        "Properties": [
                            {
                                "CID": 71853,
                                "MolecularFormula": "C6H11NO4",
                                "MolecularWeight": "161.16",
                                "CanonicalSMILES": "CC(=O)NC1C(O)OC(CO)C(O)C1O",
                                "IUPACName": "chitosan monomer",
                                "XLogP": -1.2,
                                "TPSA": 100.0,
                                "HBondDonorCount": 4,
                                "HBondAcceptorCount": 5,
                            }
                        ]
                    }
                })
            if "webbook.nist.gov" in u:
                return _make_mock_response("<html>Name Not Found</html>", content_type="text/html")
            if "chem.echa.europa.eu" in u:
                return _make_mock_response({"items": []})
            if "api.efsa.europa.eu" in u:
                return _make_mock_response({"items": []})
            return _make_mock_response({})

        with patch("scientific_engine.connectors.requests.get", side_effect=_fake_http_get), patch.object(
            synth_mod, "GEMINI_API_KEY", ""
        ):
            report = analyze_feasibility(
                substrate="Fibras celulósicas virgens / papel e cartão",
                challenge="Desenvolvimento de barreiras hidrofóbicas e lipofóbicas isentas de flúor (PFAS-free) para contacto alimentar",
                directive="PPWR",
                company_name="Teste Global RAG",
            )

        self.assertEqual(report["feasibility_status"], "VIABLE_CANDIDATES")
        self.assertTrue(report["validation_coherence"]["valid"])

        # Verificar que todos os 10 novos conectores aparecem no sources_audit com os provider IDs exatos
        audit_providers = {s.get("provider") for s in report.get("sources_audit", []) if s.get("provider")}
        for prov_id in EXPECTED_10_PROVIDERS:
            self.assertIn(prov_id, audit_providers, f"Provider '{prov_id}' em falta no sources_audit de analyze_feasibility()")

        # Verificar metadados regulatory_screening e nist_thermochemistry anexados ao relatório
        reg_screen = report.get("regulatory_screening")
        self.assertIsNotNone(reg_screen)
        self.assertTrue(reg_screen["active_filter_enabled"])
        self.assertEqual(set(reg_screen["providers"]), {"echa_reach", "efsa_openfoodtox", "cameo_clp"})
        self.assertIn("echa", reg_screen)
        self.assertIn("efsa", reg_screen)

        nist_meta = report.get("nist_thermochemistry")
        self.assertIsNotNone(nist_meta)
        self.assertEqual(nist_meta["provider"], "nist_webbook")
        self.assertGreaterEqual(nist_meta["count"], 1)

        # Verificar triagem FTO obrigatória de patentes WO/CH com o marcador exato
        fto = report.get("patent_fto_assessment")
        self.assertIsNotNone(fto)
        self.assertGreaterEqual(fto["patents_analyzed_count"], 2)
        self.assertEqual(fto["overall_fto_status"], FTO_STATUS_ACTIVE_RISK)
        self.assertIn(FTO_STATUS_ACTIVE_RISK, fto["fto_summary"])
        pub_nums = {p["publication_number"] for p in fto["patents"]}
        self.assertIn("WO2024011223A1", pub_nums)
        self.assertIn("CH720111B1", pub_nums)


if __name__ == "__main__":
    unittest.main()
