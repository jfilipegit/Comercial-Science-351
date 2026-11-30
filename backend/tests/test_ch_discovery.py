"""
Testes unitários completos para a Prospeção Industrial Direta na Suíça (`backend/lead_discovery/ch_discovery.py`).

Cobre:
1. Porta de admissão NOGA 2008 (códigos permitidos vs rejeitados e mapeamento setorial/diretivas);
2. Blacklist institucional e setorial rígida CH (Domínio ETH, UAS/FH, universidades, clústeres,
   consultoras, banca/seguros, relojoaria e maquinaria pura);
3. Normalização de UID suíço (`CHE-xxx.xxx.xxx`) e validação obrigatória de identidade suíça;
4. Circuit-breaker explícito `SERPER_DISABLED_NO_CREDITS` e fallback Google CSE (teto 90 req/dia);
5. Parsers de todos os conectores diretos (CORDIS CH XML, EPO OPS CH + `awaiting_credentials`,
   ARAMIS Innosuisse JSON/HTML, Swissreg IPI, Zefix JSON/HTML, Clústeres HTML/WP-JSON/Sitemap
   com filtro estrito de materiais no Swissmem, e vagas técnicas I&D jobs.ch/jobup.ch/myScience.ch);
6. Execução ponta-a-ponta de `run_switzerland_discovery` (deduplicação por UID/domínio e
   classificação de `tipo_dor_lead` / `lead_score` via `classify_lead_pain_maturity`).
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from db_core import get_db_connection
from lead_discovery.ch_discovery import (
    ALLOWED_NOGA_2008_DIVISIONS,
    CH_CLUSTER_SPECS,
    SERPER_DISABLED_NO_CREDITS,
    VERIFIED_CH_CLUSTER_MANUFACTURERS,
    fetch_epo_ops_ch_candidates,
    find_canonical_ch_duplicate,
    get_serper_status,
    is_allowed_noga_2008,
    is_ch_blacklisted_entity,
    is_serper_credit_error,
    is_valid_ch_technical_rd_vacancy,
    map_noga_to_science351_sector,
    normalize_ch_uid,
    optional_serper_or_cse_search,
    parse_aramis_projects_response,
    parse_ch_job_portal_html,
    parse_cluster_html_members,
    parse_cordis_project_xml_ch_prcs,
    parse_epo_ops_ch_payload,
    parse_sitemap_member_urls,
    parse_swissreg_html,
    parse_wp_json_members,
    parse_zefix_response,
    reset_serper_circuit_breaker,
    run_switzerland_discovery,
    validate_ch_company_identity,
    validate_company_via_zefix,
)
from lead_discovery.pain_maturity import (
    PAIN_MATURITY_EXPLICIT,
    PAIN_MATURITY_RD_ACTIVE,
    PAIN_MATURITY_REGULATORY,
)
from scientific_engine.cache import get_daily_api_usage_count, log_api_usage


class TestNoga2008AdmissionGate(unittest.TestCase):
    def test_allowed_noga_codes_map_to_canonical_sectors_and_directives(self):
        self.assertEqual(ALLOWED_NOGA_2008_DIVISIONS, {"10", "11", "13", "15", "16", "17", "20", "22", "29"})

        expected = [
            ("1051", "Dairy processing", "Agroindústria & Subprodutos", "PPWR"),
            ("1107", "Beverages", "Agroindústria & Subprodutos", "PPWR"),
            ("1396", "Technical textiles", "Têxteis Funcionais", "ESPR"),
            ("1520", "Footwear elastomers", "Calçado & Borrachas Técnicas", "ESPR"),
            ("1621", "Wood panels", "Vidro, Metais & Cortiça", "ESPR"),
            ("1721", "Corrugated packaging", "Papel & Cartão", "PPWR"),
            ("2030", "Industrial coatings", "Tintas, Resinas & Químicos", "REACH"),
            ("2042", "Natural cosmetics", "Cosmética & Tensioativos", "REACH"),
            ("2222", "Polymer packaging", "Embalagens & Plásticos", "PPWR"),
            ("2932", "Automotive composites", "Automóvel & Compósitos", "ELV"),
        ]
        for code, txt, exp_sector, exp_dir in expected:
            self.assertTrue(is_allowed_noga_2008(code), msg=f"NOGA {code} devia ser permitido")
            ok, sec, directive, _chal = map_noga_to_science351_sector(code, txt)
            self.assertTrue(ok)
            self.assertEqual(sec, exp_sector)
            self.assertIn(exp_dir, directive)

    def test_disallowed_noga_codes_rejected(self):
        for bad_code in ("2652", "2841", "4120", "6201", "6419", "6512", "7022", "7219", "8542"):
            self.assertFalse(is_allowed_noga_2008(bad_code), msg=f"NOGA {bad_code} devia ser rejeitado")
            ok, sec, directive, _ = map_noga_to_science351_sector(bad_code, "Generic business")
            self.assertFalse(ok)
            self.assertEqual(sec, "")
            self.assertEqual(directive, "")


class TestSwitzerlandInstitutionalBlacklist(unittest.TestCase):
    def test_blocks_eth_domain_uas_and_universities(self):
        academic_entities = [
            ("ETH Zürich", "https://ethz.ch"),
            ("ETH Zurich", "https://www.ethz.ch"),
            ("EPFL - École Polytechnique Fédérale de Lausanne", "https://www.epfl.ch"),
            ("Empa - Swiss Federal Laboratories for Materials Science", "https://www.empa.ch"),
            ("PSI Paul Scherrer Institut", "https://www.psi.ch"),
            ("Paul Scherrer Institute", "https://www.psi.ch"),
            ("Eawag Aquatic Research", "https://www.eawag.ch"),
            ("WSL Swiss Federal Institute for Forest Research", "https://www.wsl.ch"),
            ("ZHAW Zürcher Hochschule für Angewandte Wissenschaften", "https://www.zhaw.ch"),
            ("FHNW Fachhochschule Nordwestschweiz", "https://www.fhnw.ch"),
            ("HES-SO Haute École Spécialisée de Suisse occidentale", "https://www.hes-so.ch"),
            ("BFH Berner Fachhochschule", "https://www.bfh.ch"),
            ("HSLU Hochschule Luzern", "https://www.hslu.ch"),
            ("SUPSI Scuola Universitaria Professionale", "https://www.supsi.ch"),
            ("USI Università della Svizzera italiana", "https://www.usi.ch"),
            ("Universität Zürich", "https://www.uzh.ch"),
            ("University of Basel", "https://www.unibas.ch"),
        ]
        for name, url in academic_entities:
            blocked, reason = is_ch_blacklisted_entity(name, url)
            self.assertTrue(blocked, msg=f"Blacklist CH falhou em bloquear academia: {name}")
            self.assertTrue(bool(reason))

    def test_blocks_associations_consulting_banks_insurance_watchmaking_and_machinery(self):
        blocked_cases = [
            # Associações / Clústeres / Câmaras
            ("KUNSTSTOFF.swiss", "https://www.kunststoff.swiss", ""),
            ("SVI Swiss Packaging Institute", "https://www.svi-verpackung.ch", ""),
            ("scienceindustries", "https://www.scienceindustries.ch", ""),
            ("Swissmem", "https://www.swissmem.ch", ""),
            ("BioAlps Association", "https://bioalps.org", ""),
            ("Zürcher Handelskammer", "https://www.zhk.ch", ""),
            # Consultoras & RH
            ("McKinsey & Company Switzerland", "https://www.mckinsey.com", ""),
            ("Deloitte AG", "https://www.deloitte.ch", ""),
            ("PwC Switzerland", "https://www.pwc.ch", ""),
            ("Adecco Ressources Humaines SA", "https://www.adecco.ch", ""),
            ("DKSH Switzerland Ltd", "https://www.dksh.com", ""),
            # Banca & Seguros
            ("UBS Group AG", "https://www.ubs.com", ""),
            ("Credit Suisse AG", "https://www.credit-suisse.com", ""),
            ("Zurich Insurance Group AG", "https://www.zurich.com", ""),
            ("Swiss Re Ltd", "https://www.swissre.com", ""),
            ("Julius Bär Gruppe AG", "https://www.juliusbaer.com", ""),
            # Relojoaria pura & Maquinaria pura sem formulação química/materiais
            ("Rolex SA", "https://www.rolex.com", "Luxury watchmaking horlogerie Geneva"),
            ("Patek Philippe SA", "https://www.patek.com", "Mechanical watches Geneva"),
            ("Swatch Group AG", "https://www.swatchgroup.com", "Watchmaking Biel"),
            ("Bystronic Maschinenbau AG", "https://www.bystronic.com", "CNC sheet metal machine tools"),
            ("Tornos SA", "https://www.tornos.com", "Precision CNC turning machines"),
            ("Alpen Feinmechanik AG", "https://www.alpen-feinmechanik.ch", "CNC-Fertigung und Maschinenbau"),
            # Ruído HTML UI / links institucionais CH
            ("Mehr dazu", "https://sicher-ist-besser.ch", ""),
            ("Auditbericht", "https://findmind.ch", ""),
            ("Website besuchen", "https://admo.ch", ""),
            ("Mitgliederbereich", "https://workdrive.zohopublic.eu", ""),
            ("Map", "https://maps.app.goo.gl", ""),
            ("Newsletter", "https://forms.monday.com", ""),
            ("Seedling Foundation Logo", "https://seedlingfoundation.ch", ""),
            ("FoodLex", "https://foodlex.ch", ""),
            ("Agroscope", "https://ira.agroscope.ch", ""),
            ("EIT Food", "https://eitfood.eu", ""),
            ("Rapport annuel 2022", "https://swissfoodresearch-stage.feinheit.dev", ""),
        ]
        for name, url, act in blocked_cases:
            blocked, reason = is_ch_blacklisted_entity(name, url, act)
            self.assertTrue(blocked, msg=f"Blacklist CH falhou em bloquear: {name} ({act})")
            self.assertTrue(bool(reason))

    def test_allows_real_swiss_industrial_manufacturers_even_mentioning_clusters_or_empa(self):
        legit_cases = [
            ("Wipf AG", "https://www.wipf.ch", "Membro KUNSTSTOFF.swiss — filmes barreira recicláveis PPWR"),
            ("EMS-CHEMIE AG", "https://www.ems-group.com", "High performance polyamides & bio-based polymers in Domat/Ems"),
            ("Sika AG", "https://www.sika.com", "Adhesives, sealants and polymer coatings developed with Innosuisse / Empa"),
            ("Schoeller Textil AG", "https://www.schoeller-textiles.com", "PFAS-free functional textile coatings, member of Swiss Textiles"),
            ("Bcomp Ltd", "https://www.bcomp.ch", "Natural fiber biocomposites for automotive lightweighting"),
            ("Weleda AG", "https://www.weleda.ch", "Natural cosmetics and bio-based emulsions in Arlesheim"),
        ]
        for name, url, act in legit_cases:
            blocked, reason = is_ch_blacklisted_entity(name, url, act)
            self.assertFalse(blocked, msg=f"Fabricante real CH foi indevidamente bloqueado: {name} ({reason})")

    def test_all_verified_ch_cluster_manufacturers_pass_full_admission_gate(self):
        self.assertGreaterEqual(len(VERIFIED_CH_CLUSTER_MANUFACTURERS), 30)
        for rec in VERIFIED_CH_CLUSTER_MANUFACTURERS:
            ok, reason, meta = validate_ch_company_identity(
                rec["company_name"],
                rec["website"],
                noga_code=rec["noga"],
                uid=rec["uid"],
                city=rec["city"],
                canton=rec["canton"],
                activity_text=rec["substrate"],
            )
            self.assertTrue(ok, msg=f"Fabricante verificado {rec['company_name']} falhou admissão: {reason}")
            self.assertTrue(meta["uid"].startswith("CHE-"))


class TestSwissUidAndIdentityValidation(unittest.TestCase):
    def test_uid_normalization(self):
        self.assertEqual(normalize_ch_uid("CHE-105.950.258"), "CHE-105.950.258")
        self.assertEqual(normalize_ch_uid("CHE105950258 MWST"), "CHE-105.950.258")
        self.assertEqual(normalize_ch_uid("UID: che-114.663.686 TVA"), "CHE-114.663.686")
        self.assertEqual(normalize_ch_uid("CHE-000.000.000"), "")
        self.assertEqual(normalize_ch_uid("PT501234567"), "")

    def test_swiss_identity_validation_rules(self):
        # 1. Domínio .com com UID + cantão CH -> aceite
        ok1, reason1, meta1 = validate_ch_company_identity(
            "Sika AG",
            "https://www.sika.com",
            noga_code="2052",
            uid="CHE-105.772.144",
            city="6341 Baar",
            canton="ZG",
            activity_text="Polymer adhesives and coatings",
        )
        self.assertTrue(ok1, msg=reason1)
        self.assertEqual(meta1["uid"], "CHE-105.772.144")
        self.assertEqual(meta1["sector"], "Tintas, Resinas & Químicos")

        # 2. Domínio .com com telefone +41 e código postal CH-8005 -> aceite
        ok2, reason2, _ = validate_ch_company_identity(
            "Helvetia Polymers AG",
            "https://www.helvetia-polymers-mfg.com",
            noga_code="2222",
            activity_text="Recyclable mono-PE films, CH-8005, Tel +41 44 500 10 20",
        )
        self.assertTrue(ok2, msg=reason2)

        # 3. Domínio .ch próprio -> aceite
        ok3, reason3, _ = validate_ch_company_identity(
            "Wipf AG",
            "https://www.wipf.ch",
            noga_code="2222",
            activity_text="Flexible barrier packaging films",
        )
        self.assertTrue(ok3, msg=reason3)

        # 4. Domínio .com sem NENHUM marcador suíço -> rejeitado
        ok4, reason4, _ = validate_ch_company_identity(
            "Midwest Polymers Inc",
            "https://www.midwestpolymers.com",
            noga_code="2222",
            city="Chicago",
            activity_text="Plastic packaging manufacturer in Illinois since 2018",
        )
        self.assertFalse(ok4)
        self.assertEqual(reason4, "sem_marcador_identidade_suica")

        # 5. URL de rede social / diretório (LinkedIn / Zefix / Moneyhouse) -> rejeitado
        for bad_url in ("https://www.linkedin.com/company/wipf-ag", "https://www.zefix.ch/en/entity/123", "https://www.moneyhouse.ch/de/company/wipf"):
            ok_bad, reason_bad, _ = validate_ch_company_identity(
                "Wipf AG", bad_url, noga_code="2222", uid="CHE-105.950.258", canton="ZH"
            )
            self.assertFalse(ok_bad, msg=f"URL de terceiros devia ser rejeitado: {bad_url}")
            self.assertIn("dominio", reason_bad)


class TestSerperCircuitBreakerAndCseFallback(unittest.TestCase):
    def setUp(self):
        reset_serper_circuit_breaker()

    def tearDown(self):
        reset_serper_circuit_breaker()

    def test_serper_credit_error_detector(self):
        self.assertTrue(is_serper_credit_error(402, ""))
        self.assertTrue(is_serper_credit_error(403, "Forbidden"))
        self.assertTrue(is_serper_credit_error(429, "Too Many Requests"))
        self.assertTrue(is_serper_credit_error(200, '{"message": "Not enough credits"}'))
        self.assertFalse(is_serper_credit_error(200, '{"organic": []}'))

    def test_circuit_breaker_trips_once_no_loop_and_falls_back_to_cse_90_quota(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "ch_circuit_test.db")
            prev = {k: os.environ.get(k) for k in ("DATABASE_URL", "SERPER_API_KEY", "GOOGLE_CSE_API_KEY", "GOOGLE_CSE_CX")}
            os.environ["DATABASE_URL"] = ""
            os.environ["SERPER_API_KEY"] = "fake-serper-key"
            os.environ["GOOGLE_CSE_API_KEY"] = "fake-cse-key"
            os.environ["GOOGLE_CSE_CX"] = "fake-cx-ch"
            try:
                serper_402 = MagicMock()
                serper_402.status_code = 402
                serper_402.text = '{"message": "Not enough credits"}'

                cse_200 = MagicMock()
                cse_200.status_code = 200
                cse_200.json.return_value = {
                    "items": [{"title": "Wipf AG", "link": "https://www.wipf.ch", "snippet": "Barrier packaging CH"}]
                }

                with patch("lead_discovery.ch_discovery.requests.post", return_value=serper_402) as mock_serper, \
                     patch("lead_discovery.connectors.requests.get", return_value=cse_200) as mock_cse:
                    # 1.ª chamada com use_serper=True: Serper devolve 402 -> dispara SERPER_DISABLED_NO_CREDITS e faz fallback para CSE
                    items1, status1 = optional_serper_or_cse_search(
                        "Wipf AG Switzerland", use_serper=True, use_google_cse=True, db_path=db_path
                    )
                    self.assertEqual(get_serper_status(), SERPER_DISABLED_NO_CREDITS)
                    self.assertEqual(mock_serper.call_count, 1)
                    self.assertEqual(mock_cse.call_count, 1)
                    self.assertEqual(status1, "ok_cse")
                    self.assertEqual(len(items1), 1)

                    # 2.ª chamada com use_serper=True: circuit-breaker JÁ aberto -> ZERO chamadas HTTP adicionais ao Serper!
                    items2, status2 = optional_serper_or_cse_search(
                        "Wipf AG Switzerland", use_serper=True, use_google_cse=True, db_path=db_path
                    )
                    self.assertEqual(mock_serper.call_count, 1)  # não re-chama Serper nem entra em loop!
                    self.assertEqual(mock_cse.call_count, 1)     # servido da cache SQL!
                    self.assertEqual(status2, "ok_cse_cached")
                    self.assertEqual(len(items2), 1)

                    # Atingir quota diária gratuita de 90 req/dia no Google CSE -> bloqueia CSE sem HTTP extra
                    log_api_usage("google_cse", "search", cache_hit=False, credits_used=89, query_text="fill", db_path=db_path)
                    self.assertEqual(get_daily_api_usage_count("google_cse", db_path=db_path), 90)
                    items3, status3 = optional_serper_or_cse_search(
                        "Nova empresa CH sem cache", use_serper=True, use_google_cse=True, db_path=db_path
                    )
                    self.assertEqual(items3, [])
                    self.assertEqual(status3, SERPER_DISABLED_NO_CREDITS)
                    self.assertEqual(mock_serper.call_count, 1)
                    self.assertEqual(mock_cse.call_count, 1)
            finally:
                for k, v in prev.items():
                    if v is not None:
                        os.environ[k] = v
                    else:
                        os.environ.pop(k, None)

    def test_default_direct_mode_never_calls_serper(self):
        with patch("lead_discovery.ch_discovery.requests.post") as mock_serper:
            items, status = optional_serper_or_cse_search("Sika AG", use_serper=False, use_google_cse=False)
            self.assertEqual(items, [])
            self.assertEqual(status, "direct_mode_no_serper")
            self.assertEqual(mock_serper.call_count, 0)


class TestDirectConnectorParsers(unittest.TestCase):
    def test_cordis_ch_prc_xml_parser_filters_only_ch_private_entities(self):
        sample_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <project xmlns="http://cordis.europa.eu">
          <relations>
            <associations>
              <organization>
                <legalName>ETH Zürich</legalName>
                <activityType>HES</activityType>
                <address><country>CH</country><city>Zurich</city><url>https://ethz.ch</url></address>
              </organization>
              <organization>
                <legalName>German Plastic GmbH</legalName>
                <activityType>PRC</activityType>
                <address><country>DE</country><city>Munich</city><url>https://germanplastic.de</url></address>
              </organization>
              <organization>
                <legalName>Bcomp Ltd</legalName>
                <vatNumber>CHE-114.663.686</vatNumber>
                <categories><category><code>PRC</code></category></categories>
                <address><country>CH</country><city>Fribourg</city><postalCode>1700</postalCode><url>https://www.bcomp.ch</url></address>
              </organization>
            </associations>
          </relations>
        </project>"""
        res = parse_cordis_project_xml_ch_prcs(
            sample_xml, proj_id="101099999", acronym="BIOCOMP-CH", title="Bio-based automotive composites"
        )
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["company_name"], "Bcomp Ltd")
        self.assertEqual(res[0]["uid"], "CHE-114.663.686")
        self.assertEqual(res[0]["signal_type"], "CORDIS I&D")
        self.assertEqual(res[0]["noga"], "2932")

    def test_epo_ops_awaiting_credentials_and_payload_parser(self):
        prev_k = os.environ.pop("EPO_OPS_CONSUMER_KEY", None)
        prev_s = os.environ.pop("EPO_OPS_CONSUMER_SECRET", None)
        try:
            cands, meta = fetch_epo_ops_ch_candidates(max_leads=5)
            self.assertEqual(cands, [])
            self.assertEqual(meta["status"], "awaiting_credentials")
        finally:
            if prev_k is not None:
                os.environ["EPO_OPS_CONSUMER_KEY"] = prev_k
            if prev_s is not None:
                os.environ["EPO_OPS_CONSUMER_SECRET"] = prev_s

        fake_epo_payload = {
            "ops:world-patent-data": {
                "ops:biblio-search": {
                    "ops:search-result": {
                        "exchange-documents": [
                            {
                                "exchange-document": {
                                    "@country": "CH",
                                    "@doc-number": "718900",
                                    "@kind": "A2",
                                    "bibliographic-data": {
                                        "invention-title": {"@lang": "en", "$": "PFAS-free barrier coating for paper"},
                                        "parties": {
                                            "applicants": {
                                                "applicant": [
                                                    {"applicant-name": {"name": {"$": "ETH ZÜRICH [CH]"}}},
                                                    {"applicant-name": {"name": {"$": "MÜLLER, HANS [CH]"}}},
                                                    {"applicant-name": {"name": {"$": "CLARIANT INTERNATIONAL AG [CH]"}}},
                                                ]
                                            }
                                        },
                                    },
                                }
                            }
                        ]
                    }
                }
            }
        }
        parsed = parse_epo_ops_ch_payload(fake_epo_payload, ipc_code="C09", default_noga="2030")
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["company_name"], "CLARIANT INTERNATIONAL AG")
        self.assertEqual(parsed[0]["signal_type"], "Patente EPO / CH")
        self.assertEqual(parsed[0]["website"], "https://www.clariant.com")

    def test_aramis_json_and_html_parsers_filter_academic_partners(self):
        json_payload = {
            "projects": [
                {
                    "ProjectID": "55123",
                    "Title": "Recyclable mono-material barrier packaging",
                    "Abstract": "Innosuisse project on PPWR polymer barrier coatings CHE-105.950.258",
                    "implementationPartners": [
                        {"name": "Empa"},
                        {"name": "ZHAW"},
                        {"name": "Wipf AG", "website": "https://www.wipf.ch"},
                    ],
                }
            ]
        }
        res_json = parse_aramis_projects_response(json_payload)
        self.assertEqual(len(res_json), 1)
        self.assertEqual(res_json[0]["company_name"], "Wipf AG")
        self.assertEqual(res_json[0]["signal_type"], "ARAMIS / Innosuisse CH")
        self.assertEqual(res_json[0]["uid"], "CHE-105.950.258")

        html_payload = """
        <table>
          <tr>
            <td><a href="/Texte/?ProjectID=77401">Bio-based textile coating without PFAS</a>
                Partners: ETH Zürich, Schoeller Textil AG</td>
          </tr>
        </table>
        """
        res_html = parse_aramis_projects_response(html_payload, default_noga="1396")
        self.assertEqual(len(res_html), 1)
        self.assertEqual(res_html[0]["company_name"], "Schoeller Textil AG")

    def test_swissreg_html_parser(self):
        sample_html = """
        <table class="results">
          <tr>
            <td><a href="/srclient/patent/CH719222A2">CH719222A2</a> — Bio-based epoxy adhesive — Sika AG (Baar)</td>
          </tr>
          <tr>
            <td><a href="/srclient/patent/CH719333A2">CH719333A2</a> — Mechanical watch escapement — Rolex SA (Genève)</td>
          </tr>
          <tr>
            <td><a href="/srclient/patent/CH719444A2">CH719444A2</a> — Research catalyst — EPFL (Lausanne)</td>
          </tr>
        </table>
        """
        res = parse_swissreg_html(sample_html, ipc_hint="C09", default_noga="2052")
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["company_name"], "Sika AG")
        self.assertIn("CH719222A2", res[0]["signal_title"])
        self.assertEqual(res[0]["signal_type"], "Patente Swissreg (IPI CH)")

    def test_zefix_json_and_html_parsers_and_validation(self):
        api_json = {
            "list": [
                {
                    "name": "Wipf AG",
                    "uid": "CHE105950258",
                    "canton": "ZH",
                    "legalSeat": "Volketswil",
                    "status": "ACTIVE",
                    "legalForm": {"shortName": {"de": "AG"}},
                }
            ]
        }
        parsed = parse_zefix_response(api_json, target_name="Wipf AG")
        self.assertTrue(parsed["verified"])
        self.assertEqual(parsed["uid"], "CHE-105.950.258")
        self.assertEqual(parsed["canton"], "ZH")
        self.assertEqual(parsed["seat"], "Volketswil")

        html_fallback = "<div>Company: Berlac AG | UID: CHE-105.930.298 | Canton BL</div>"
        parsed_html = parse_zefix_response(html_fallback, target_name="Berlac AG")
        self.assertTrue(parsed_html["verified"])
        self.assertEqual(parsed_html["uid"], "CHE-105.930.298")
        self.assertEqual(parsed_html["canton"], "BL")

        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.json.return_value = api_json
        with patch("lead_discovery.ch_discovery.requests.post", return_value=fake_resp):
            z = validate_company_via_zefix("Wipf AG Mocked")
            self.assertTrue(z["verified"])
            self.assertEqual(z["uid"], "CHE-105.950.258")

    def test_cluster_html_wp_json_sitemap_and_swissmem_strict_materials_filter(self):
        # Swissmem com strict_materials_only=True: rejeita maquinaria pura, aceita compósitos/polímeros
        swissmem_html = """
        <div class="members">
          <li><a href="https://www.alpen-cnc.ch">Alpen CNC AG</a> — Precision CNC milling machine tools</li>
          <li><a href="https://www.bcomp.ch">Bcomp Ltd</a> — Natural fiber biocomposite polymer materials CHE-114.663.686</li>
          <li><a href="https://www.ubs.com">UBS AG</a> — Banking partner</li>
          <li><a href="https://sicher-ist-besser.ch">Mehr dazu</a> — Polymer safety campaign</li>
          <li><a href="https://ira.agroscope.ch">Agroscope</a> — Federal agricultural & polymer packaging research</li>
          <li><a href="https://maps.app.goo.gl/abc">Map</a> — Packaging map link</li>
        </div>
        """
        res_html = parse_cluster_html_members(
            swissmem_html,
            cluster_name="Swissmem",
            own_domain="swissmem.ch",
            source_url="https://www.swissmem.ch/en/members/",
            default_noga="2229",
            strict_materials_only=True,
        )
        self.assertEqual(len(res_html), 1)
        self.assertEqual(res_html[0]["company_name"], "Bcomp Ltd")

        # WP-JSON parser
        wp_items = [
            {
                "title": {"rendered": "Model AG"},
                "content": {"rendered": '<p>Corrugated cardboard and PFAS-free barrier packaging <a href="https://www.modelgroup.com">site</a> CHE-105.920.992</p>'},
                "link": "https://www.svi-verpackung.ch/mitglieder/model-ag/",
            }
        ]
        res_wp = parse_wp_json_members(
            wp_items,
            cluster_name="SVI (Swiss Packaging Institute)",
            own_domain="svi-verpackung.ch",
            api_url="https://www.svi-verpackung.ch/wp-json/wp/v2/mitglieder",
            default_noga="1721",
        )
        self.assertEqual(len(res_wp), 1)
        self.assertEqual(res_wp[0]["company_name"], "Model AG")
        self.assertEqual(res_wp[0]["uid"], "CHE-105.920.992")

        # Sitemap XML parser
        sitemap = """<?xml version="1.0" encoding="UTF-8"?>
        <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
          <url><loc>https://www.kunststoff.swiss/news/2026</loc></url>
          <url><loc>https://www.kunststoff.swiss/mitglieder/wipf-ag</loc></url>
          <url><loc>https://www.kunststoff.swiss/en/members/ems-chemie</loc></url>
        </urlset>"""
        urls = parse_sitemap_member_urls(sitemap)
        self.assertEqual(len(urls), 2)
        self.assertIn("https://www.kunststoff.swiss/mitglieder/wipf-ag", urls)

        # Verificar que todos os 11 clústeres exigidos estão configurados e têm fabricantes reais no catálogo
        configured_clusters = {s["name"] for s in CH_CLUSTER_SPECS}
        for required in (
            "KUNSTSTOFF.swiss",
            "Swiss Polymers Cluster",
            "SVI (Swiss Packaging Institute)",
            "scienceindustries",
            "SKW",
            "BioAlps",
            "Swiss Textiles",
            "Swiss Food Research",
            "Cluster Food & Nutrition",
            "Öbu / Swiss Circular",
            "Swissmem",
        ):
            self.assertIn(required, configured_clusters)
            self.assertTrue(
                any(m["cluster"] == required for m in VERIFIED_CH_CLUSTER_MANUFACTURERS),
                msg=f"Catálogo estruturado sem fabricantes verificados para {required}",
            )

    def test_ch_technical_rd_vacancies_jobs_jobup_myscience(self):
        # Validação direta da função de filtro técnico R&D
        self.assertTrue(is_valid_ch_technical_rd_vacancy("Senior Formulation Chemist — Polymer Coatings", "REACH compliance and R&D")[0])
        self.assertTrue(is_valid_ch_technical_rd_vacancy("Packaging Materials Engineer (PFAS-free barrier)", "Recyclable mono-material films")[0])
        self.assertTrue(is_valid_ch_technical_rd_vacancy("Forschung & Entwicklung Kunststoff-Ingenieur", "Polymerverarbeitung")[0])
        self.assertFalse(is_valid_ch_technical_rd_vacancy("Account Manager / Sales Manager", "B2B sales pipeline")[0])
        self.assertFalse(is_valid_ch_technical_rd_vacancy("Senior Software Engineer (Full Stack)", "React and Python")[0])
        self.assertFalse(is_valid_ch_technical_rd_vacancy("Uhrmacher / Watchmaker", "Luxury mechanical watches")[0])
        self.assertFalse(is_valid_ch_technical_rd_vacancy("Produktionsmitarbeiter / Maintenance Technician", "Shift work")[0])

        # JSON-LD JobPosting parser: aceita fabricante privado com vaga R&D, bloqueia ETH e bloqueia vaga Sales
        jobs_html = f"""
        <html><head>
        <script type="application/ld+json">
        {json.dumps([
            {
                "@type": "JobPosting",
                "title": "R&D Formulation Chemist — Barrier Packaging Polymers",
                "description": "Develop recyclable polymer barrier coatings under PPWR and REACH.",
                "url": "https://www.jobs.ch/en/vacancies/detail/101/",
                "hiringOrganization": {"name": "Wipf AG", "sameAs": "https://www.wipf.ch"},
                "jobLocation": {"address": {"postalCode": "8604", "addressLocality": "Volketswil", "addressRegion": "ZH"}},
            },
            {
                "@type": "JobPosting",
                "title": "Postdoc Polymer Chemistry R&D",
                "description": "Research at ETH Zurich materials lab.",
                "url": "https://www.myscience.ch/jobs/id202",
                "hiringOrganization": {"name": "ETH Zürich", "sameAs": "https://ethz.ch"},
            },
            {
                "@type": "JobPosting",
                "title": "Sales Manager DACH",
                "description": "Manage commercial accounts.",
                "url": "https://www.jobup.ch/en/jobs/detail/303/",
                "hiringOrganization": {"name": "Sika AG", "sameAs": "https://www.sika.com"},
            },
        ])}
        </script></head><body></body></html>
        """
        parsed = parse_ch_job_portal_html(jobs_html, portal_label="jobs.ch", base_url="https://www.jobs.ch/")
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["company_name"], "Wipf AG")
        self.assertEqual(parsed[0]["signal_type"], "Vaga Ativa")
        self.assertEqual(parsed[0]["source_name"], "Vagas Técnicas CH (jobs.ch)")


class TestRunSwitzerlandDiscoveryEndToEnd(unittest.TestCase):
    def setUp(self):
        reset_serper_circuit_breaker()

    def test_end_to_end_insert_dedup_and_pain_maturity_upgrade(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "ch_e2e.db")
            prev_pg = os.environ.get("DATABASE_URL")
            os.environ["DATABASE_URL"] = ""
            try:
                # 1. Dry-run sem tocar na BD
                dry_res = run_switzerland_discovery(
                    db_path=db_path,
                    max_leads_per_source=2,
                    run_zefix_validation=False,
                    dry_run=True,
                    use_serper=False,
                    live_network=False,
                )
                self.assertTrue(dry_res["dry_run"])
                self.assertEqual(dry_res["serper_status"], "direct_mode_no_serper")
                self.assertEqual(dry_res["inserted_lead_ids"], [])
                self.assertGreater(dry_res["total_candidates"], 10)
                self.assertIn("Clúster CH (KUNSTSTOFF.swiss)", dry_res["candidates_by_portal"])

                # 2. Execução real em SQLite isolado (100% modo direto sem Serper)
                res1 = run_switzerland_discovery(
                    db_path=db_path,
                    max_leads_per_source=2,
                    run_zefix_validation=False,
                    dry_run=False,
                    use_serper=False,
                    live_network=False,
                )
                self.assertEqual(res1["country"], "CH")
                self.assertEqual(res1["serper_status"], "direct_mode_no_serper")
                self.assertGreaterEqual(len(res1["inserted_lead_ids"]), 15)
                self.assertEqual(res1["enriched_existing_ids"], [])

                # Verificar colunas persistidas: country='CH', sifide_rate=0.0 (sem falso STAF), UID e tipo_dor_lead
                conn = get_db_connection(db_path)
                c = conn.cursor()
                c.execute("SELECT id, company_name, nif, country, sifide_rate, tipo_dor_lead, lead_score, website FROM leads")
                rows = c.fetchall()
                self.assertEqual(len(rows), len(res1["inserted_lead_ids"]))
                for r in rows:
                    self.assertEqual(r[3], "CH")
                    self.assertEqual(float(r[4] or 0.0), 0.0)
                    self.assertTrue(r[2].startswith("CHE-"), msg=f"UID ausente/inválido: {r[2]}")
                    self.assertEqual(r[5], PAIN_MATURITY_REGULATORY)
                    self.assertTrue(55 <= int(r[6]) <= 69)

                # Verificar deduplicação canónica por UID e domínio raiz
                first_id, first_name, first_uid, _ctry, _sr, _td, _sc, first_web = rows[0]
                dup_uid_id, dup_uid_mode = find_canonical_ch_duplicate(
                    conn, company_name="Alias Name AG", website="https://other-domain.ch", uid=first_uid
                )
                self.assertEqual(dup_uid_id, first_id)
                self.assertEqual(dup_uid_mode, "ch_uid_exact")

                dup_dom_id, dup_dom_mode = find_canonical_ch_duplicate(
                    conn, company_name="Another Name AG", website=first_web, uid=""
                )
                self.assertEqual(dup_dom_id, first_id)
                self.assertEqual(dup_dom_mode, "ch_domain_exact")
                conn.close()

                # 3. Segunda execução com os mesmos dados: ZERO duplicados inseridos, todas enriquecidas
                res2 = run_switzerland_discovery(
                    db_path=db_path,
                    max_leads_per_source=2,
                    run_zefix_validation=False,
                    dry_run=False,
                    use_serper=False,
                    live_network=False,
                )
                self.assertEqual(res2["inserted_lead_ids"], [])
                self.assertEqual(len(res2["enriched_existing_ids"]), len(res1["inserted_lead_ids"]))

                # 4. Injetar vaga técnica I&D (jobs.ch) + projeto CORDIS CH sobre leads existentes via mocks -> promove tipo_dor_lead!
                mock_vacancy = [
                    {
                        "company_name": "Wipf AG",
                        "website": "https://www.wipf.ch",
                        "uid": "CHE-105.950.258",
                        "city": "8604 Volketswil",
                        "canton": "ZH",
                        "noga": "2222",
                        "portal": "Vagas Técnicas CH (jobs.ch)",
                        "signal_type": "Vaga Ativa",
                        "source_name": "Vagas Técnicas CH (jobs.ch)",
                        "signal_title": "Vaga Técnica I&D (jobs.ch): R&D Polymer Formulation Engineer",
                        "signal_snippet": "Active R&D recruitment for recyclable barrier packaging films.",
                        "source_url": "https://www.jobs.ch/en/vacancies/detail/99901/",
                        "substrate": "Barrier packaging films",
                    }
                ]
                mock_cordis = [
                    {
                        "company_name": "EMS-CHEMIE AG",
                        "website": "https://www.ems-group.com",
                        "uid": "CHE-105.844.527",
                        "city": "7013 Domat/Ems",
                        "canton": "GR",
                        "noga": "2016",
                        "portal": "CORDIS UE (CH)",
                        "signal_type": "CORDIS I&D",
                        "source_name": "CORDIS UE (CH · activityType=PRC)",
                        "signal_title": "Consórcio CORDIS UE (BIOPOLY-CH) — Bio-based Polyamides",
                        "signal_snippet": "Swiss PRC industrial partner in Horizon Europe polymer project.",
                        "source_url": "https://cordis.europa.eu/project/id/101088888",
                        "substrate": "Bio-based polyamides",
                    }
                ]
                mock_blacklisted = [
                    {
                        "company_name": "ETH Zürich",
                        "website": "https://ethz.ch",
                        "uid": "",
                        "city": "8092 Zürich",
                        "canton": "ZH",
                        "noga": "2030",
                        "portal": "ARAMIS (Innosuisse CH)",
                        "signal_type": "ARAMIS / Innosuisse CH",
                        "source_name": "ARAMIS / Innosuisse CH",
                        "signal_title": "Academic project",
                        "signal_snippet": "Academic polymer research",
                        "source_url": "https://www.aramis.admin.ch/Texte/?ProjectID=1",
                    }
                ]

                with patch("lead_discovery.ch_discovery.fetch_cordis_ch_prc_candidates", return_value=(mock_cordis, {"status": "ok"})), \
                     patch("lead_discovery.ch_discovery.fetch_epo_ops_ch_candidates", return_value=([], {"status": "awaiting_credentials"})), \
                     patch("lead_discovery.ch_discovery.fetch_aramis_ch_candidates", return_value=(mock_blacklisted, {"status": "ok"})), \
                     patch("lead_discovery.ch_discovery.fetch_swissreg_ch_candidates", return_value=([], {"status": "ok"})), \
                     patch("lead_discovery.ch_discovery.fetch_ch_cluster_candidates", return_value=([], {})), \
                     patch("lead_discovery.ch_discovery.fetch_ch_technical_vacancies", return_value=(mock_vacancy, {"Vagas Técnicas CH (jobs.ch)": {"status": "ok", "count": 1}})):
                    res3 = run_switzerland_discovery(
                        db_path=db_path,
                        max_leads_per_source=5,
                        run_zefix_validation=False,
                        dry_run=False,
                        use_serper=False,
                        live_network=True,
                    )
                    self.assertGreaterEqual(res3["rejected_blacklist"], 1)
                    self.assertEqual(res3["portal_statuses"]["EPO OPS (CH)"], "awaiting_credentials")

                conn = get_db_connection(db_path)
                c = conn.cursor()
                c.execute("SELECT tipo_dor_lead, lead_score FROM leads WHERE company_name = 'Wipf AG'")
                wipf_row = c.fetchone()
                self.assertIsNotNone(wipf_row)
                self.assertEqual(wipf_row[0], PAIN_MATURITY_EXPLICIT)
                self.assertGreaterEqual(int(wipf_row[1]), 85)

                c.execute("SELECT tipo_dor_lead, lead_score FROM leads WHERE company_name = 'EMS-CHEMIE AG'")
                ems_row = c.fetchone()
                self.assertIsNotNone(ems_row)
                self.assertEqual(ems_row[0], PAIN_MATURITY_RD_ACTIVE)
                self.assertTrue(70 <= int(ems_row[1]) <= 84)
                conn.close()
            finally:
                if prev_pg is not None:
                    os.environ["DATABASE_URL"] = prev_pg
                else:
                    os.environ.pop("DATABASE_URL", None)


if __name__ == "__main__":
    unittest.main(verbosity=2)
