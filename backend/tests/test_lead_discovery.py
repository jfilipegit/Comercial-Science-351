"""Testes de verificação do Motor de Prospeção Multi-Sinal (7 setores PT) e novos domínios científicos."""
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
BACKEND = os.path.join(ROOT, "backend")
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)

import requests

from lead_discovery.classifier import classify_signal_to_lead
from lead_discovery.enrichment import (
    _build_inferred_email,
    _company_matches_affiliation,
    _merge_and_score_candidates,
    _score_role_fit,
    _source_clearbit_domain,
    get_lead_enrichment_details,
    init_enrichment_tables,
    select_primary_decision_maker,
)
from lead_discovery.justification import (
    _fetch_company_esg_signals,
    build_lead_qualification_dossier,
    ensure_benchmark_origin_signal,
)
from lead_discovery.esg_reports import (
    APIPPlasticsPTConnector,
    BCSDPortugalESGConnector,
    COTECInovacaoPTConnector,
    PactoPlasticosAndEsgNewsConnector,
    discover_company_esg_and_management_reports,
)
from lead_discovery.problem_detector import evaluate_problem_evidence
from lead_discovery.scanner import requalify_database_by_problem_evidence
from lead_discovery.connectors import (
    BepPTConnector,
    EuraxessPTConnector,
    HaysPTConnector,
    IndeedPTConnector,
    LinkedInPTConnector,
    MichaelPagePTConnector,
)
from scientific_engine.knowledge_guardrails import check_regulatory_conflicts, identify_substrate_domain


class TestLeadDiscoveryAndNewSectors(unittest.TestCase):
    def test_new_sectors_classification(self):
        gemini_state = {"disabled": True}
        s_shoe = classify_signal_to_lead({
            "signal_type": "Vaga Ativa",
            "source_name": "Net-Empregos",
            "company_name": "Bolflex Solas Lda",
            "city": "Felgueiras",
            "title": "Engenheiro de Materiais e Borracha (Calçado)",
            "excerpt": "Equipa em expansão para responder a mais projetos, mais desafios e desenvolvimento de novas formulações.",
            "body_text": "Procuramos técnico para desenvolvimento de produto e substituição de solventes em solas TPU.",
            "source_url": "https://www.net-empregos.com/exemplo1",
            "sector_hint": "Calçado & Borrachas Técnicas",
        }, gemini_state)
        self.assertIsNotNone(s_shoe)
        self.assertEqual(s_shoe["sector"], "Calçado & Borrachas Técnicas")
        # Regra 1 (Signal-First): diretiva e desafio derivam do sinal concreto ('substituição de solventes' -> REACH)
        self.assertEqual(s_shoe["primary_directive"], "REACH")

        s_tex = classify_signal_to_lead({
            "signal_type": "CORDIS I&D",
            "source_name": "CORDIS UE",
            "company_name": "Riopele Texteis SA",
            "city": "Famalicão",
            "title": "Acabamentos têxteis repelentes DWR PFAS-free",
            "excerpt": "Substituição de fluorocarbonos C6 em tecidos técnicos.",
            "source_url": "https://cordis.europa.eu/project/id/101058654",
            "sector_hint": "Têxteis Funcionais",
        }, gemini_state)
        self.assertIsNotNone(s_tex)
        self.assertEqual(s_tex["sector"], "Têxteis Funcionais")

        s_cos = classify_signal_to_lead({
            "signal_type": "Imprensa PT",
            "source_name": "Imprensa PT",
            "company_name": "Mistolin SA",
            "city": "Vagos",
            "title": "Mistolin aposta em nova linha para substituir microplásticos em detergentes",
            "excerpt": "Substituição de microplásticos sintéticos exigida pelo regulamento REACH Entrada 78.",
            "source_url": "https://news.google.com/exemplo",
            "sector_hint": "Cosmética & Detergentes",
        }, gemini_state)
        self.assertIsNotNone(s_cos)
        self.assertEqual(s_cos["sector"], "Cosmética & Detergentes")
        self.assertEqual(s_cos["primary_directive"], "REACH")

    def test_microplastics_guardrail(self):
        v = check_regulatory_conflicts(
            "Formulação com PMMA microbead e nylon-12",
            "REACH Entrada 78 cosmética sem microplásticos",
        )
        self.assertTrue(len(v) > 0, "Deve bloquear microplásticos sintéticos em cosmética/detergentes")

    def test_noise_and_non_target_leads_rejected(self):
        gemini_state = {"disabled": True}
        self.assertIsNone(classify_signal_to_lead({
            "signal_type": "Vaga Ativa",
            "source_name": "Net-Empregos",
            "company_name": "Anónimo",
            "title": "Operador de armazém",
            "excerpt": "Gestão de stocks.",
        }, gemini_state))
        self.assertIsNone(classify_signal_to_lead({
            "signal_type": "Vaga Ativa",
            "source_name": "Net-Empregos",
            "company_name": "Il Bocconcino lda",
            "title": "Ajudante de cozinha",
            "excerpt": "Restaurante italiano.",
        }, gemini_state))

    def test_substrate_domain_detection_new_sectors(self):
        self.assertEqual(identify_substrate_domain("solas de borracha vulcanizada e TPU para calçado"), "footwear_rubber")
        self.assertEqual(identify_substrate_domain("acabamento têxtil DWR PFAS-free"), "functional_textiles")
        self.assertEqual(identify_substrate_domain("emulsão cosmética sem microplásticos"), "cosmetics_detergents")

    def test_microplastics_group_classified_as_plastics_and_institution_tagged(self):
        gemini_state = {"disabled": True}
        # Vaga sem descrição de problema técnico é rejeitada pela nova regra estrita
        mp_no_problem = classify_signal_to_lead({
            "signal_type": "Vaga Ativa",
            "source_name": "LinkedIn Jobs PT (Vagas Técnicas & I&D)",
            "company_name": "Microplásticos Group",
            "city": "Figueira da Foz",
            "title": "Responsável Qualidade Série (m/f)",
            "excerpt": "Vaga ativa detetada no LinkedIn PT (Embalagens & Plásticos).",
            "source_url": "https://pt.linkedin.com/jobs/view/123",
            "sector_hint": "Embalagens & Plásticos",
        }, gemini_state)
        self.assertIsNone(mp_no_problem)

        mp_group = classify_signal_to_lead({
            "signal_type": "Vaga Ativa",
            "source_name": "LinkedIn Jobs PT (Vagas Técnicas & I&D)",
            "company_name": "Microplásticos Group",
            "city": "Figueira da Foz",
            "title": "Engenheiro de Processo e Qualidade (Polímeros)",
            "excerpt": "Resolução de não conformidades e redução de refugo em moldação de plásticos reciclados PCR.",
            "body_text": "Missão: redução de refugo, resolução de não conformidades e compatibilização de plástico reciclado PPWR.",
            "source_url": "https://pt.linkedin.com/jobs/view/123",
            "sector_hint": "Embalagens & Plásticos",
        }, gemini_state)
        self.assertIsNotNone(mp_group)
        self.assertEqual(mp_group["sector"], "Embalagens & Plásticos")
        self.assertEqual(mp_group["size_employees"], "Indústria PT")

        # Regra 2: Instituições de I&D / centros tecnológicos são parceiros/concorrentes, nunca leads comerciais
        inst = classify_signal_to_lead({
            "signal_type": "EURAXESS I&D",
            "source_name": "EURAXESS Portugal (Investigação & Instituições I&D)",
            "company_name": "Instituto Pedro Nunes",
            "city": "Coimbra",
            "title": "Researcher in Polymer Barrier Coatings to Replace PFAS",
            "excerpt": "Desenvolvimento de novas formulações PFAS-free e polímeros biodegradáveis.",
            "body_text": "Researcher position focused on desenvolvimento de novas formulações para substituir PFAS em embalagens.",
            "source_url": "https://euraxess.ec.europa.eu/jobs/999",
            "sector_hint": "Tintas, Resinas & Químicos",
        }, gemini_state)
        self.assertIsNone(inst)

    def test_linkedin_and_euraxess_connectors(self):
        linkedin_html = """
        <ul>
          <li>
            <a class="base-card__full-link" href="https://pt.linkedin.com/jobs/view/111?trk=public">link</a>
            <h3 class="base-search-card__title">Químico de Formulação R&amp;D</h3>
            <h4 class="base-search-card__subtitle">Tecnimede Group</h4>
            <span class="job-search-card__location">Sintra, Lisboa</span>
          </li>
          <li>
            <a class="base-card__full-link" href="https://pt.linkedin.com/jobs/view/222">link2</a>
            <h3 class="base-search-card__title">Recrutador Comercial</h3>
            <h4 class="base-search-card__subtitle">Empresa Irrelevante</h4>
            <span class="job-search-card__location">Porto</span>
          </li>
        </ul>
        """
        mock_li_resp = MagicMock(status_code=200, text=linkedin_html)
        with patch("lead_discovery.connectors.requests.get", return_value=mock_li_resp):
            sigs, audit = LinkedInPTConnector().fetch_signals(max_per_query=2)
        self.assertEqual(audit["status"], "ok")
        self.assertEqual(len(sigs), 1)
        self.assertEqual(sigs[0]["company_name"], "Tecnimede Group")
        self.assertEqual(sigs[0]["city"], "Sintra")

        euraxess_rss = """<?xml version="1.0" encoding="utf-8"?>
        <rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">
          <channel>
            <item>
              <title>Research Fellow in Biodegradable Polymer Packaging</title>
              <link>https://euraxess.ec.europa.eu/jobs/777</link>
              <description>Host institution in Aveiro, Portugal working on barrier coatings.</description>
              <dc:creator>Universidade de Aveiro</dc:creator>
            </item>
            <item>
              <title>R&amp;D Engineer in Cork Polymer Composites</title>
              <link>https://euraxess.ec.europa.eu/jobs/778</link>
              <description>Industrial R&amp;D unit in Santa Maria da Feira, Portugal formulating cork-polymer composites.</description>
              <dc:creator>Amorim Cork Composites, S.A.</dc:creator>
            </item>
            <item>
              <title>Historian Fellowship in Germany</title>
              <link>https://euraxess.ec.europa.eu/jobs/888</link>
              <description>Munich humanities fellowship.</description>
              <dc:creator>LMU</dc:creator>
            </item>
          </channel>
        </rss>"""
        mock_ex_resp = MagicMock(status_code=200, text=euraxess_rss)
        with patch("lead_discovery.connectors.requests.get", return_value=mock_ex_resp), \
             patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SERPER_API_KEY", None)
            os.environ.pop("GOOGLE_CSE_API_KEY", None)
            ex_sigs, ex_audit = EuraxessPTConnector().fetch_signals(max_items=5)
        self.assertEqual(ex_audit["status"], "ok")
        self.assertEqual(len(ex_sigs), 1)
        self.assertEqual(ex_sigs[0]["company_name"], "Amorim Cork Composites, S.A.")
        self.assertEqual(ex_sigs[0]["signal_type"], "EURAXESS I&D")

    def test_agency_and_gated_portals_connectors(self):
        hays_html = """
        <div class="job-container">
          <h3><a href="/emprego/engenheiro-materiais-polimeros-123">Engenheiro de Materiais e Polímeros (M/F)</a></h3>
        </div>
        """
        with patch("lead_discovery.connectors.requests.get", return_value=MagicMock(status_code=200, text=hays_html)):
            named, market, audit = HaysPTConnector().fetch_signals(max_per_query=2)
        self.assertEqual(named, [])
        self.assertEqual(len(market), 1)
        self.assertEqual(audit["status"], "ok")

        mp_html = """
        <div>
          <a href="/job-detail/quimico-formulacao-coatings-456">Químico de Formulação Coatings</a>
        </div>
        """
        with patch("lead_discovery.connectors.requests.get", return_value=MagicMock(status_code=200, text=mp_html)):
            mp_named, mp_market, mp_audit = MichaelPagePTConnector().fetch_signals(max_per_url=2)
        self.assertEqual(mp_named, [])
        self.assertEqual(len(mp_market), 1)
        self.assertEqual(mp_audit["status"], "ok")

        with patch("lead_discovery.connectors.requests.get", return_value=MagicMock(status_code=403, text="Forbidden")), \
             patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SERPER_API_KEY", None)
            os.environ.pop("GOOGLE_CSE_API_KEY", None)
            in_sigs, in_audit = IndeedPTConnector().fetch_signals()
        self.assertEqual(in_sigs, [])
        self.assertEqual(in_audit["status"], "blocked_antibot")

        with patch("lead_discovery.connectors.requests.get", side_effect=requests.exceptions.ConnectTimeout("timeout")), \
             patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SERPER_API_KEY", None)
            os.environ.pop("GOOGLE_CSE_API_KEY", None)
            bep_sigs, bep_audit = BepPTConnector().fetch_signals()
        self.assertEqual(bep_sigs, [])
        self.assertEqual(bep_audit["status"], "unreachable_timeout")

    def test_waterfall_enrichment_scoring_domain_and_selection(self):
        # 1. Correspondência rigorosa de afiliação
        self.assertTrue(_company_matches_affiliation("ISQ", "ISQ - Instituto de Soldadura e Qualidade"))
        self.assertFalse(_company_matches_affiliation("ISQ", "Universidade do Minho"))
        self.assertTrue(_company_matches_affiliation("Microplásticos Group", "Microplásticos SA"))
        self.assertFalse(_company_matches_affiliation("Microplásticos Group", "Universidade de Aveiro"))

        # 2. Clearbit rejeita falsos positivos com palavras extra (ex.: "ISQ Turística")
        fake_cb = MagicMock(
            status_code=200,
            json=lambda: [
                {"name": "ISQ Turística", "domain": "isq-turistica.com"},
                {"name": "ISQ", "domain": "isq.pt"},
            ],
        )
        with patch("lead_discovery.enrichment.requests.get", return_value=fake_cb):
            res_cb = _source_clearbit_domain("ISQ")
        self.assertEqual(res_cb["domain"], "isq.pt")

        # 2b. Telefone PT nao apanha numeros com separador de milhar tipo "20.000.000"
        from lead_discovery.enrichment import PT_PHONE_RE
        self.assertEqual(PT_PHONE_RE.findall("Produzimos 20.000.000 de pecas; Tel: +351 214 228 100"), ["+351 214 228 100"])

        # 3. Ranking de persona ideal + distinção email corporativo público vs académico antigo
        score_rd, dept_rd = _score_role_fit("Diretora de I&D e Formulação")
        score_ceo, _ = _score_role_fit("CEO")
        self.assertGreater(score_rd, score_ceo)
        self.assertEqual(dept_rd, "I&D / Ciência")
        self.assertEqual(_build_inferred_email("Prof. João da Silva", "empresa.pt", "first.last"), "joao.silva@empresa.pt")

        merged = _merge_and_score_candidates(
            raw_candidates=[
                {
                    "full_name": "Carla Proença",
                    "role": "Investigador (ISQ)",
                    "department": "I&D / Ciência",
                    "fit_score": 89,
                    "email": "csproenca@isq.pt",
                    "email_status": "verified_public",
                    "phone": "",
                    "linkedin_url": "",
                    "source_name": "ORCID Public API (Investigadores)",
                    "source_url": "https://orcid.org/0000-0001",
                    "evidence_snippet": "ORCID ISQ",
                },
                {
                    "full_name": "Ana Antiga",
                    "role": "Investigador (ISQ)",
                    "department": "I&D / Ciência",
                    "fit_score": 82,
                    "email": "ana@student.uc.pt",
                    "email_status": "verified_public",
                    "phone": "",
                    "linkedin_url": "",
                    "source_name": "ORCID Public API (Investigadores)",
                    "source_url": "https://orcid.org/0000-0002",
                    "evidence_snippet": "ORCID UC",
                },
            ],
            domain="isq.pt",
            mx_valid=True,
            email_pattern="first.last",
            nominal_emails=[],
            general_phone="+351 214 228 100",
        )
        self.assertEqual(merged[0]["full_name"], "Carla Proença")
        self.assertEqual(merged[0]["email"], "csproenca@isq.pt")
        self.assertEqual(merged[1]["email"], "ana.antiga@isq.pt")
        self.assertEqual(merged[1]["email_status"], "pattern_inferred_mx_ok")

        # 4. Persistência e seleção manual de decisor principal numa DB temporária
        import sqlite3, tempfile
        with tempfile.TemporaryDirectory() as tmpdir:
            db_file = os.path.join(tmpdir, "test_enrich.db")
            conn = sqlite3.connect(db_file)
            conn.execute(
                """
                CREATE TABLE leads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    company_name TEXT, website TEXT, primary_directive TEXT,
                    contact_name TEXT, contact_role TEXT, contact_email TEXT,
                    contact_phone TEXT, contact_linkedin TEXT, updated_at TEXT
                )
                """
            )
            conn.execute(
                "INSERT INTO leads (company_name, primary_directive, contact_name) VALUES (?, ?, ?)",
                ("ISQ", "PPWR", "Decisor Técnico por Enriquecer"),
            )
            conn.commit()
            conn.close()

            init_enrichment_tables(db_file)
            conn = sqlite3.connect(db_file)
            conn.execute(
                """
                INSERT INTO lead_decision_makers (
                    lead_id, full_name, role, department, fit_score, email, email_status,
                    phone, linkedin_url, source_name, source_url, evidence_snippet, is_primary, created_at
                ) VALUES (1, 'Carla Proença', 'Diretora I&D', 'I&D', 92, 'csproenca@isq.pt', 'verified_public', '+351 214 228 100', '', 'ORCID', '', '', 0, '2026-11-14')
                """
            )
            conn.commit()
            conn.close()

            sel = select_primary_decision_maker(1, 1, db_path=db_file)
            self.assertIsNotNone(sel)
            details = get_lead_enrichment_details(1, db_path=db_file)
            self.assertEqual(details["candidates"][0]["is_primary"], 1)

    def test_enrichment_filters_operational_roles_job_titles_and_blocked_emails(self):
        from lead_discovery.enrichment import (
            _clean_person_name,
            _score_role_fit,
            is_blocked_email_domain,
            is_excluded_decision_maker_role,
            is_valid_corporate_email,
        )

        # 1. Cargos operacionais, administrativos e RH são excluídos e penalizados
        for bad_role in (
            "Textile Quality Control Operator da empresa ERT",
            "Operador semi-especializado",
            "Formadora em GRH e Areas",
            "Assistente Administrativa, Fabricante",
            "Técnico de Manutenção",
            "Rececionista",
        ):
            self.assertTrue(is_excluded_decision_maker_role(bad_role), f"Devia excluir: {bad_role}")
            score, _ = _score_role_fit(bad_role)
            self.assertLessEqual(score, 20, f"Devia penalizar fit_score: {bad_role}")

        # 2. Títulos de cargo nunca são aceites como nomes de pessoas
        self.assertIsNone(_clean_person_name("Chief Production Officer"))
        self.assertIsNone(_clean_person_name("Chief Operating Officer"))
        self.assertIsNone(_clean_person_name("Diretor de Produção"))
        self.assertEqual(_clean_person_name("Markus Kemper"), "Markus Kemper")

        # 3. Emails genéricos/externos (readymag, gmail, wix, etc.) são bloqueados
        self.assertTrue(is_blocked_email_domain("hello@readymag.com"))
        self.assertTrue(is_blocked_email_domain("joao@gmail.com"))
        self.assertTrue(is_blocked_email_domain("ana@outlook.com"))
        self.assertTrue(is_blocked_email_domain("site@wix.com"))
        self.assertFalse(is_blocked_email_domain("diretor@mendesgoncalves.pt"))
        self.assertFalse(is_valid_corporate_email("hello@readymag.com", "mendesgoncalves.pt"))
        self.assertTrue(is_valid_corporate_email("ana.silva@mendesgoncalves.pt", "mendesgoncalves.pt"))

    def test_qualification_dossier_four_pillars_and_esg_detection(self):
        import sqlite3, tempfile
        with tempfile.TemporaryDirectory() as tmpdir:
            db_file = os.path.join(tmpdir, "test_dossier.db")
            conn = sqlite3.connect(db_file)
            conn.execute(
                """
                CREATE TABLE leads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    company_name TEXT, cae TEXT, cae_description TEXT, size_employees TEXT,
                    website TEXT, primary_directive TEXT, regulatory_trigger TEXT,
                    regulatory_deadline TEXT, substrate_material TEXT, signal_origin TEXT,
                    created_at TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE lead_signals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    lead_id INTEGER NOT NULL, signal_type TEXT NOT NULL, source_name TEXT NOT NULL,
                    title TEXT NOT NULL, excerpt TEXT, source_url TEXT, detected_at TEXT NOT NULL,
                    UNIQUE(lead_id, source_url, title)
                )
                """
            )
            conn.execute(
                "INSERT INTO leads (company_name, cae, cae_description, size_employees, website, primary_directive, regulatory_trigger, regulatory_deadline, substrate_material, signal_origin, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("The Navigator Company", "17120", "Pasta e papel", "1000+", "https://www.thenavigatorcompany.com", "PPWR", "Proibição de PFAS", "2026", "Fibras celulósicas", "Benchmark Regulatório", "2026-11-14"),
            )
            conn.execute(
                "INSERT INTO leads (company_name, cae, cae_description, size_employees, website, primary_directive, regulatory_trigger, regulatory_deadline, substrate_material, signal_origin, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("Microplásticos Group", "22220", "Embalagens plástico", "Indústria PT", "https://www.microplasticos.pt", "PPWR", "Metas PCR 2030", "2026-2030", "Polímeros", "Vaga Ativa", "2026-11-14"),
            )
            conn.execute(
                "INSERT INTO lead_signals (lead_id, signal_type, source_name, title, excerpt, source_url, detected_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    2,
                    "Vaga Ativa",
                    "LinkedIn Jobs PT",
                    "Engenheiro da Qualidade & Processo",
                    "Resolução de não conformidades e redução de refugo na injeção de polímeros.",
                    "https://pt.linkedin.com/jobs/1",
                    "2026-11-14",
                ),
            )
            conn.commit()
            conn.close()

            d1 = build_lead_qualification_dossier(1, db_path=db_file)
            self.assertFalse(d1["pillars"]["regulatory_typology"]["was_primary_creation_reason"])
            self.assertFalse(d1["has_explicit_problem"])
            self.assertFalse(d1["pillars"]["job_postings"]["found"])
            self.assertIn("NÃO constitui lead", d1["pillars"]["regulatory_typology"]["explanation"])

            d2 = build_lead_qualification_dossier(2, db_path=db_file)
            self.assertTrue(d2["has_explicit_problem"])
            self.assertTrue(d2["pillars"]["job_postings"]["found"])
            self.assertTrue(d2["pillars"]["job_postings"]["was_primary_creation_reason"])
            self.assertIn("Anúncio de Emprego", d2["active_pillars"])

        # Deteção ESG simulada em página de sustentabilidade (filtra apenas frases de problema real)
        def _fake_get(url, **kwargs):
            if "/sustentabilidade" in url:
                return MagicMock(
                    status_code=200,
                    url=url,
                    text="<html><title>Sustentabilidade ESG</title><body><p>O nosso principal desafio é a substituição de plástico virgem e eliminação de PFAS até 2028 para cumprir a meta 2030.</p></body></html>",
                )
            if "news.google.com" in url:
                return MagicMock(status_code=200, text="<rss><channel></channel></rss>")
            if url.rstrip("/") == "https://www.empresa.pt":
                return MagicMock(status_code=200, url="https://www.empresa.pt/", text='<a href="/sustentabilidade">Sustentabilidade</a>')
            return MagicMock(status_code=404, url=url, text="")

        with patch("lead_discovery.esg_reports.requests.get", side_effect=_fake_get), patch(
            "lead_discovery.justification.requests.get", side_effect=_fake_get
        ), patch("lead_discovery.connectors._serper_or_cse_search", return_value=([], "no_credentials")):
            esg_hits = _fetch_company_esg_signals("Empresa Exemplo", "https://www.empresa.pt")
        self.assertGreaterEqual(len(esg_hits), 1)
        self.assertEqual(esg_hits[0]["signal_type"], "Relatório ESG / Sustentabilidade")
        self.assertIn("PFAS", esg_hits[0]["excerpt"])

    def test_esg_management_reports_and_industrial_connectors(self):
        bcsd_html = """
        <a class="bcsd-membros__card" href="https://bcsdportugal.org/membro/colquimica/"
           data-title="Colquímica" data-setor="Indústria" data-dimensao="Grande empresa"
           data-website="https://www.colquimica.com"
           data-descricao="Empresa industrial dedicada à produção de adesivos e polímeros."></a>
        <a class="bcsd-membros__card" href="https://bcsdportugal.org/membro/banco-x/"
           data-title="Banco X" data-setor="Financeiro" data-dimensao="Grande empresa"
           data-website="https://www.bancox.pt"
           data-descricao="Serviços bancários e seguros financeiros."></a>
        """
        apip_html = """
        <a href="http://www.alempack.pt"><img alt="Alempack, Lda." /></a>
        <a href="https://www.aimplas.es/"><img alt="AIMPLAS - Instituto Tecnológico" /></a>
        """
        cotec_html = """
        <h3>Adalberto Textile Solutions, S.A.</h3>
        <h3>Banco Comercial IT Consulting</h3>
        """

        def _dir_get(url, **kwargs):
            if "bcsdportugal.org" in url:
                return MagicMock(status_code=200, text=bcsd_html if "membros_setor=industria" in url else "")
            if "apip.pt" in url:
                return MagicMock(status_code=200, text=apip_html)
            if "cotecportugal.pt" in url:
                return MagicMock(status_code=200, text=cotec_html)
            return MagicMock(status_code=404, text="")

        with patch("lead_discovery.esg_reports.requests.get", side_effect=_dir_get):
            bcsd_sigs, _ = BCSDPortugalESGConnector().fetch_signals()
            apip_sigs, _ = APIPPlasticsPTConnector().fetch_signals()
            cotec_sigs, _ = COTECInovacaoPTConnector().fetch_signals()

        self.assertEqual(len(bcsd_sigs), 1)
        self.assertEqual(bcsd_sigs[0]["company_name"], "Colquímica")
        self.assertEqual(bcsd_sigs[0]["website"], "https://www.colquimica.com")

        self.assertEqual(len(apip_sigs), 1)
        self.assertEqual(apip_sigs[0]["company_name"], "Alempack, Lda.")
        self.assertEqual(apip_sigs[0]["signal_type"], "Associação Setorial (PPWR)")

        self.assertEqual(len(cotec_sigs), 1)
        self.assertEqual(cotec_sigs[0]["company_name"], "Adalberto Textile Solutions, S.A.")

        # Associação BCSD isolada NÃO cria lead sem frase de problema por resolver
        self.assertIsNone(classify_signal_to_lead(bcsd_sigs[0], {"disabled": True}))
        self.assertIsNone(classify_signal_to_lead(apip_sigs[0], {"disabled": True}))

        # Mas com evidência concreta no Relatório de Gestão/ESG, cria lead preservando website & dimensão
        bcsd_with_problem = dict(bcsd_sigs[0])
        bcsd_with_problem["body_text"] = "O relatório identifica como desafio crítico a substituição de solventes em adesivos até 2027."
        lead = classify_signal_to_lead(bcsd_with_problem, {"disabled": True})
        self.assertIsNotNone(lead)
        self.assertEqual(lead["website"], "https://www.colquimica.com")
        self.assertEqual(lead["size_employees"], "Grande empresa")
        self.assertIn("Substituição", lead["problem_category"])

        # Extração de PDF Relatório de Gestão simulada com problema explícito
        fake_home = MagicMock(
            status_code=200,
            url="https://www.empresa-ind.pt/",
            text='<a href="/docs/relatorio-de-gestao-2025.pdf">Relatório de Gestão 2025</a>',
        )
        with patch("lead_discovery.esg_reports.requests.get", side_effect=[fake_home, MagicMock(status_code=404)]), patch(
            "lead_discovery.esg_reports.extract_pdf_text_from_url",
            return_value="O Relatório de Gestão 2025 destaca a necessidade de reduzir emissões Scope 3 e substituir plásticos de uso único ainda abaixo da meta.",
        ):
            pdf_sigs = discover_company_esg_and_management_reports("Empresa Ind", "https://www.empresa-ind.pt")
        self.assertEqual(len(pdf_sigs), 1)
        self.assertEqual(pdf_sigs[0]["signal_type"], "Relatório de Gestão")
        self.assertIn("Evidência:", pdf_sigs[0]["excerpt"])

        # Descoberta ampla site:.pt filetype:pdf via Serper no PactoPlasticosAndEsgNewsConnector
        with patch("lead_discovery.esg_reports.requests.get", return_value=MagicMock(status_code=404, text="")), patch(
            "lead_discovery.connectors._serper_or_cse_search",
            side_effect=[
                ([{"title": "Relatório Sustentabilidade 2025", "link": "https://www.corticeira.pt/esg-2025.pdf", "snippet": ""}], "ok_serper"),
                ([], "ok_serper"),
                ([], "ok_serper"),
                ([], "ok_serper"),
            ],
        ), patch(
            "lead_discovery.esg_reports.extract_pdf_text_from_url",
            return_value="Indústria Corticeira S.A. aponta como desafio reduzir emissões Scope 3 e substituir plástico em rolhas e embalagens até 2030.",
        ):
            wide_sigs, audit = PactoPlasticosAndEsgNewsConnector().fetch_signals()
        self.assertEqual(audit["status"], "ok")
        self.assertTrue(any(s["source_url"] == "https://www.corticeira.pt/esg-2025.pdf" and "Substituição" in s["problem_category"] for s in wide_sigs))

    def test_strict_problem_evidence_gate_and_requalification(self):
        # Rejeita ruído de RH/PR, boilerplate ESG e vagas operacionais sem desafio I&D
        self.assertFalse(evaluate_problem_evidence("Benchmark Regulatório", "Enquadramento PPWR")["has_explicit_problem"])
        self.assertFalse(evaluate_problem_evidence("Imprensa PT", "Empresa distinguida como mais atrativa para trabalhar")["has_explicit_problem"])
        self.assertFalse(evaluate_problem_evidence("Relatório ESG / Sustentabilidade", "Políticas ESG", body_text="CONSULTE O RELATÓRIO DE SUSTENTABILIDADE 2022")["has_explicit_problem"])
        self.assertFalse(evaluate_problem_evidence("Vaga Ativa", "Técnico de Laboratório (m/f) - Substituição Licença Maternidade")["has_explicit_problem"])
        self.assertFalse(evaluate_problem_evidence("Vaga Ativa", "Operador de Embalagem", body_text="Operação de linha de empacotamento por turnos.")["has_explicit_problem"])

        # Aceita evidência real de problema/substituição
        ok_ev = evaluate_problem_evidence(
            "Imprensa PT",
            "Fábrica alvo de coima por descarga de efluentes industriais e odores",
        )
        self.assertTrue(ok_ev["has_explicit_problem"])
        self.assertEqual(ok_ev["problem_category"], "Passivo / Pressão Ambiental & Incidente")

        # Requalificação de BD elimina empresas sem problema comprovado e mantém quem tem evidência
        import sqlite3, tempfile
        with tempfile.TemporaryDirectory() as tmpdir:
            db_file = os.path.join(tmpdir, "test_req.db")
            conn = sqlite3.connect(db_file)
            conn.execute(
                """
                CREATE TABLE leads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    company_name TEXT, website TEXT, primary_directive TEXT,
                    lead_score INTEGER, signal_origin TEXT, sector TEXT, updated_at TEXT
                )
                """
            )
            conn.execute("INSERT INTO leads (company_name, signal_origin, lead_score) VALUES ('Empresa Sem Dor SA', 'Benchmark Regulatório', 80)")
            conn.execute("INSERT INTO leads (company_name, signal_origin, lead_score) VALUES ('Empresa Com Problema Lda', 'Imprensa PT', 78)")
            conn.commit()
            conn.close()

            from lead_discovery.scanner import init_lead_discovery_tables
            init_lead_discovery_tables(db_path=db_file)
            conn = sqlite3.connect(db_file)
            conn.execute("INSERT INTO lead_signals (lead_id, signal_type, source_name, title, excerpt, source_url, detected_at) VALUES (1, 'Benchmark Regulatório', 'Motor', 'Enquadramento PPWR', 'Aplicável ao setor.', '', '2026-11-15')")
            conn.execute("INSERT INTO lead_signals (lead_id, signal_type, source_name, title, excerpt, source_url, detected_at) VALUES (2, 'Imprensa PT', 'Jornal PT', 'Empresa Com Problema Lda procura alternativa ao plástico virgem após falha na reciclagem', 'Meta PCR abaixo do previsto.', 'https://news.pt/1', '2026-11-15')")
            conn.commit()
            conn.close()

            with patch("lead_discovery.scanner._fetch_company_news_signals", return_value=[]):
                stats = requalify_database_by_problem_evidence(db_path=db_file)
            self.assertEqual(stats["kept_leads_with_problem"], 1)
            self.assertEqual(stats["removed_leads_without_problem"], 1)

            conn = sqlite3.connect(db_file)
            remaining = conn.execute("SELECT company_name, problem_category FROM leads").fetchall()
            conn.close()
            self.assertEqual(len(remaining), 1)
            self.assertEqual(remaining[0][0], "Empresa Com Problema Lda")

    def test_export_leads_xlsx_workbook_contains_cycle_details(self):
        import io
        import json
        import sqlite3
        import tempfile
        from openpyxl import load_workbook
        from lead_discovery.exporter import export_leads_xlsx_bytes
        from lead_discovery.scanner import init_lead_discovery_tables

        with tempfile.TemporaryDirectory() as tmpdir:
            db_file = os.path.join(tmpdir, "test_export.db")
            conn = sqlite3.connect(db_file)
            conn.execute(
                """
                CREATE TABLE leads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    company_name TEXT, nif TEXT, cae TEXT, cae_description TEXT,
                    country TEXT, city TEXT, website TEXT, size_employees TEXT,
                    primary_directive TEXT, regulatory_trigger TEXT, regulatory_deadline TEXT,
                    urgency_level TEXT, substrate_material TEXT, technical_challenge TEXT,
                    target_trl TEXT, estimated_budget REAL, contact_name TEXT, contact_role TEXT,
                    contact_email TEXT, contact_phone TEXT, contact_linkedin TEXT,
                    lead_score INTEGER, status TEXT, notes TEXT,
                    scientist_approved INTEGER, scientist_name TEXT, scientist_notes TEXT,
                    bench_hours REAL, technician_hours REAL, consumables_cost REAL,
                    proposal_discount REAL, sifide_rate TEXT, proposal_generated INTEGER,
                    proposal_pdf_url TEXT, created_at TEXT, updated_at TEXT,
                    signal_origin TEXT, sector TEXT, problem_summary TEXT, problem_category TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE feasibility_reports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, lead_id INTEGER, problem_hash TEXT,
                    substrate TEXT, challenge TEXT, directive TEXT, feasibility_status TEXT,
                    top_probability REAL, report_json TEXT, created_at TEXT
                )
                """
            )
            conn.execute(
                """
                INSERT INTO leads (
                    id, company_name, nif, cae, cae_description, country, city, website, size_employees,
                    primary_directive, regulatory_trigger, regulatory_deadline, urgency_level,
                    substrate_material, technical_challenge, target_trl, estimated_budget,
                    contact_name, contact_role, contact_email, contact_phone, contact_linkedin,
                    lead_score, status, notes, scientist_approved, scientist_name, scientist_notes,
                    bench_hours, technician_hours, consumables_cost, proposal_discount, sifide_rate,
                    proposal_generated, proposal_pdf_url, signal_origin, sector, problem_summary, problem_category
                ) VALUES (
                    1, 'EcoPack PT S.A.', '501111222', '22220', 'Embalagens PT', 'PT', 'Porto',
                    'https://ecopack.pt', 'PME', 'PPWR', 'Proibição PFAS', '2026', 'Crítica',
                    'Celulose moldada', 'Substituição PFAS', 'TRL 5', 25000.0,
                    'Ana Silva', 'Diretora I&D', 'ana@ecopack.pt', '+351 910000000',
                    'https://linkedin.com/in/anasilva', 92, 'RAG Gerado', 'Evidência real',
                    1, 'Dr. João', 'Aprovado', 100, 60, 5000, 0, '82.5%',
                    1, '/propostas/1.pdf', 'Relatório ESG / Sustentabilidade', 'Embalagens & Plásticos',
                    'Substituição Química / Material Obrigatória: Eliminação de PFAS até 2026.',
                    'Substituição Química / Material Obrigatória'
                )
                """
            )
            rep_json = json.dumps({
                "feasibility_status": "Viável",
                "top_solution_probability": 86.5,
                "validation_regime": "Científica + Laboratorial",
                "domain_detected": "Barreira Celulósica PFAS-Free",
                "synthesis_mode": "gemini",
                "executive_summary": "Rota com nanocelulose e cera vegetal.",
                "quantitative_evidence": ["Ângulo de contacto > 110°"],
                "gap_analysis": ["Validar resistência a óleos a 60°C"],
                "doi_references": [{"title": "PFAS-free Paper Barrier", "doi": "10.1000/pfas", "url": "https://doi.org/10.1000/pfas"}],
                "suggested_rtc_route": "Rota A: Dispersão Aquosa",
                "discovery_questions": ["Temperatura máxima de contacto alimentar?"],
                "rejected_hypotheses": [{"candidate_title": "Siloxano C6", "reason": "Bloqueio REACH"}],
                "candidate_solutions": [{
                    "id": "SOL-1",
                    "title": "Revestimento Biopolimérico CNF + Cera",
                    "origin": "Literatura RAG",
                    "solution_probability": 86.5,
                    "scientific_rationale": "Forma rede densa lipofóbica.",
                    "chemical_formulation": {"summary": "CNF 2% + cera carnaúba"},
                    "mechanical_synergy": {"process_rationale": "Compatível com coating aquoso"},
                    "quantitative_evidence": ["COBB60 < 8 g/m2"],
                    "risks_and_constraints": ["Viscosidade elevada acima de 5%"],
                    "supporting_references": [{"title": "Paper", "url": "https://doi.org/10.1000/pfas"}],
                    "cost_evaluation": {
                        "overall_cost_tier": 3,
                        "overall_cost_label": "Médio (€€€)",
                        "decision_note": "Custo competitivo em escala industrial",
                        "unit_cost": {"range_label": "0.03 - 0.06", "unit": "€/m2"},
                        "components_breakdown": [{"component": "CNF", "role": "Barreira", "estimated_price": "18 EUR/kg", "cost_tier": 3}],
                        "testing_cost": {"has_mechanical_tests": True, "mechanical_range_eur": [900, 1400], "total_campaign_range_eur": [2200, 3500], "tests": [{"name": "KIT Test & Cobb", "cost_eur_min": 400, "cost_eur_max": 700}]},
                    },
                }],
            })
            conn.execute(
                "INSERT INTO feasibility_reports (lead_id, feasibility_status, top_probability, report_json, created_at) VALUES (1, 'Viável', 86.5, ?, '2026-11-15')",
                (rep_json,),
            )
            conn.commit()
            conn.close()

            init_lead_discovery_tables(db_path=db_file)
            init_enrichment_tables(db_path=db_file)
            conn = sqlite3.connect(db_file)
            conn.row_factory = sqlite3.Row
            conn.execute(
                "INSERT INTO lead_signals (lead_id, signal_type, source_name, title, excerpt, source_url, detected_at) VALUES (1, 'Relatório ESG / Sustentabilidade', 'Portal', 'Relatório ESG', 'Eliminação de PFAS até 2026.', 'https://ecopack.pt/esg.pdf', '2026-11-15')"
            )
            conn.execute(
                "INSERT INTO lead_decision_makers (lead_id, full_name, role, department, fit_score, email, email_status, linkedin_url, source_name, is_primary, created_at) VALUES (1, 'Ana Silva', 'Diretora I&D', 'I&D', 95, 'ana@ecopack.pt', 'verified_public', 'https://linkedin.com/in/anasilva', 'Site Oficial', 1, '2026-11-15')"
            )
            conn.execute(
                "INSERT INTO lead_enrichment_runs (lead_id, status, discovered_domain, mx_valid, email_pattern, candidates_count, executed_at) VALUES (1, 'completed', 'ecopack.pt', 1, '{first}@ecopack.pt', 1, '2026-11-15')"
            )
            conn.commit()
            rows = [dict(r) for r in conn.execute("SELECT * FROM leads").fetchall()]
            conn.close()

            xlsx_bytes = export_leads_xlsx_bytes(rows, db_path=db_file)
            wb = load_workbook(io.BytesIO(xlsx_bytes))
            self.assertEqual(
                wb.sheetnames,
                ["Leads (Pipeline Completo)", "Sinais & Pilares", "Decisores Waterfall", "Viabilidade & Formulações", "Metadados Exportação"],
            )
            self.assertEqual(wb["Leads (Pipeline Completo)"].max_row, 2)
            self.assertEqual(wb["Leads (Pipeline Completo)"].cell(2, 2).value, "EcoPack PT S.A.")
            self.assertEqual(wb["Sinais & Pilares"].max_row, 2)
            self.assertEqual(wb["Decisores Waterfall"].max_row, 2)
            self.assertEqual(wb["Viabilidade & Formulações"].max_row, 2)
            self.assertIn("CNF", wb["Viabilidade & Formulações"].cell(2, 5).value)

    def test_hardened_problem_filter_rejects_pr_esports_nav_and_bcsd_blurbs(self):
        from lead_discovery.classifier import classify_signal_to_lead
        from lead_discovery.problem_detector import evaluate_problem_evidence

        rejected_cases = [
            (
                "Notícia Setorial",
                "Famolde faz 40 anos e enfrenta novos desafios internacionais no Grupo GLN",
                "Grupo GLN celebra 40 anos com foco em novos desafios internacionais.",
                "https://www.regiaodeleiria.pt/2025/05/famolde-faz-40-anos-grupo-gln/",
            ),
            (
                "Notícia Setorial",
                "FaZe Clan vence torneio internacional de Counter-Strike 2 - DRAFT5",
                "Equipa de e-sports enfrenta novos desafios na temporada.",
                "https://draft5.gg/noticia/faze-clan",
            ),
            (
                "Notícia Setorial",
                "Cientistas criam cerveja com anticorpos para substituir vacina",
                "Inovação apresentada no Metrópoles menciona cerveja com anticorpos para substituir vacina.",
                "https://inventa.com/pt/noticias/cerveja-com-anticorpos",
            ),
            (
                "Notícia Setorial",
                "Abertura do ano letivo na Universidade de Aveiro: O desafio de criar valor",
                "Sessão solene do ano letivo aborda sustentabilidade e inovação.",
                "https://www.ua.pt/pt/noticias/abertura-ano-letivo",
            ),
            (
                "Relatório ESG / Sustentabilidade",
                "Ecoibéria Sustainability Report",
                "Certifications Business Areas Household Utilities Recycling Unit Contact Us",
                "https://ecoiberia.pt/en/about",
            ),
            (
                "Notícia Setorial",
                "Compromisso ESG BCSD (Indústria)",
                "Compromisso ESG BCSD (Indústria): Empresa dedicada à gestão e valorização de resíduos.",
                "https://bcsdportugal.org/membros/resiway",
            ),
            (
                "Vaga I&D / Laboratório",
                "Inspetor de Qualidade (M/F)",
                "Controlo de qualidade em linha de produção e verificação de lotes.",
                "https://tecnimede.pt/carreiras/inspetor-de-qualidade",
            ),
        ]

        for signal_type, title, excerpt, url in rejected_cases:
            ev = evaluate_problem_evidence(signal_type, title, excerpt, excerpt, source_url=url)
            self.assertFalse(
                ev["has_explicit_problem"],
                f"Expected rejection for '{title}' / '{excerpt}', got {ev}",
            )

        valid_ev = evaluate_problem_evidence(
            "Relatório ESG / Sustentabilidade",
            "Relatório ESG EcoPack 2025",
            "Substituição de PFAS em embalagens alimentares de cartão barreira até 2026.",
            "",
            source_url="https://ecopack.pt/esg.pdf",
        )
        self.assertTrue(valid_ev["has_explicit_problem"])

        lead_no_eva = classify_signal_to_lead(
            {
                "signal_type": "Relatório ESG / Sustentabilidade",
                "source_name": "Relatório ESG",
                "title": "Relatório de Sustentabilidade Novarroz 2025",
                "excerpt": "Compromisso relevante contra a devastação ambiental e redução de emissões no Scope 3 através de embalagens recicláveis.",
                "body_text": "Reduzir Scope 3 e substituir plásticos multicamada não recicláveis em embalagens alimentares.",
                "source_url": "https://novarroz.pt/esg-2025.pdf",
                "company_name": "Novarroz",
            },
            gemini_state={"exhausted": True},
        )
        self.assertIsNotNone(lead_no_eva)
        self.assertNotEqual(lead_no_eva["sector"], "Calçado & Borrachas Técnicas")

    def test_second_stage_rejects_already_solved_energy_and_out_of_scope_cases(self):
        from lead_discovery.esg_reports import PactoPlasticosAndEsgNewsConnector
        from lead_discovery.problem_detector import evaluate_problem_evidence

        solved_and_oos_cases = [
            (
                "Imprensa PT",
                "Renova inaugura central de biomassa para ajudar a descarbonizar o fabrico de lenços de papel - Dinheiro Vivo",
                "Renova inaugura central de biomassa para ajudar a descarbonizar o fabrico de lenços de papel.",
                "https://news.google.com/rss/articles/renova",
            ),
            (
                "Relatório ESG / Sustentabilidade",
                "Bondalti conclui projeto de descarbonização de 76 milhões em Estarreja - ECO",
                "Bondalti conclui projeto de descarbonização de 76 milhões em Estarreja - ECO.",
                "https://news.google.com/rss/articles/bondalti",
            ),
            (
                "Relatório ESG / Sustentabilidade",
                "Relatório de Sustentabilidade",
                "Substituição de equipamento que permite eliminar a formação de águas residuais perigosas.",
                "https://carite.pt/esg.pdf",
            ),
            (
                "Relatório ESG / Sustentabilidade",
                "Sustentabilidade | Polivouga",
                "As nossas Soluções Substituição de BOPET ou BOPA em laminados multimaterial Ver detalhe.",
                "https://polivouga.pt/pt/sustentabilidade",
            ),
            (
                "Relatório ESG / Sustentabilidade",
                "+SUSTAINABLE Films",
                "C30 Circular films allocate 30% of recycled circular raw material converted by advanced recycling.",
                "https://casfil.pt/films",
            ),
            (
                "Relatório ESG / Sustentabilidade",
                "Colep Packaging",
                "We guarantee the safety and non deterioration you look for, keeping the original taste and avoiding waste.",
                "https://colep-pk.com/",
            ),
            (
                "Relatório ESG / Sustentabilidade",
                "Sustainability Report",
                "Descarbonização / Energia / E1 CSRD).",
                "https://hikma.com/report.pdf",
            ),
            (
                "Relatório ESG / Sustentabilidade",
                "Sustainability",
                "Scope 3 Carbon Footprint Assessment In 2025, we carried out the assessment of Scope 3 carbon emissions.",
                "https://artevasi.com/en/sustainability",
            ),
            (
                "Vaga Ativa",
                "Analista Químico | Laboratório Controlo de Qualidade",
                "Fábricas próprias em Portugal e com um centro de Investigação e Desenvolvimento em Torres Vedras.",
                "https://pt.linkedin.com/jobs/view/analista-quimico",
            ),
            (
                "Vaga Ativa",
                "Técnico/a de Laboratório | Oeiras",
                "Realizar ensaios físico-químicos em amostras ambientais, nomeadamente águas naturais, águas residuais e sedimentos.",
                "https://pt.linkedin.com/jobs/view/isq-lab",
            ),
            (
                "Vaga Ativa",
                "Packaging Manager (M/F/D)",
                "Coordenar a análise e resolução de não conformidades, implementando ações corretivas e preventivas.",
                "https://pt.linkedin.com/jobs/view/generis",
            ),
            (
                "Vaga Ativa",
                "Técnico de Laboratório (M/F) - Anadia",
                "Antibioticos, SA Ver Oferta Técnico de desenvolvimento de produto (m/f) 15-11-2026.",
                "https://www.net-empregos.com/16250469/levira",
            ),
            (
                "EURAXESS I&D",
                "The Atomic Structure-Composition of Materials Research Group",
                "Researcher Profile R1 R2 Application Deadline 28 Jan 2024 - 23:00 Portugal.",
                "https://euraxess.ec.europa.eu/jobs/182492",
            ),
            (
                "Relatório ESG / Sustentabilidade",
                "Relatório de Sustentabilidade Carité",
                "Resíduos não perigosos Resíduos perigosos Cód.",
                "https://carite.pt/esg.pdf",
            ),
        ]

        for signal_type, title, body, url in solved_and_oos_cases:
            ev = evaluate_problem_evidence(signal_type, title, body, body, source_url=url)
            self.assertFalse(
                ev["has_explicit_problem"],
                f"Expected rejection in 2nd-stage validation for '{title}' / '{body}', got {ev}",
            )

        # Garantir que word-boundary em _infer_pdf_company evita falso match 'cin' dentro de 'efficiency'
        inferred = PactoPlasticosAndEsgNewsConnector._infer_pdf_company(
            "gepack.pt",
            "SUSTAINABILITY REPORT",
            "Our processes prioritize efficiency and circularity across packaging lines. GEPACK, S.A. reports progress.",
        )
        self.assertNotEqual(inferred, "CIN")

        # E garantir que lacuna material aberta real passa o 2.º estágio
        spv_ev = evaluate_problem_evidence(
            "Relatório ESG / Sustentabilidade",
            "5.º Relatório de Progresso PPP",
            "66% embalagens recicláveis vs meta 100%, 30% meta PCR e eliminação pendente de revestimentos plásticos em copos/embalagens de papel.",
            "",
            source_url="https://pactoplasticos.pt/docs/5_Relatorio_Progresso_PPP.pdf",
        )
        self.assertTrue(spv_ev["has_explicit_problem"])

    def test_six_mandatory_pt_rules_and_sifide_narrative(self):
        from lead_discovery.classifier import (
            compute_calibrated_lead_score,
            derive_signal_first_technical_challenge,
            detect_pt_funding_and_outsourcing_trigger,
            is_non_client_entity,
        )
        from lead_discovery.enrichment import (
            is_excluded_decision_maker_role,
            validate_pt_company_identity_and_domain,
        )

        # Regra 1: Sem template injection por CAE / descarta energia pura ou software/VR
        res_energy = derive_signal_first_technical_challenge(
            "Empresa inaugurou nova central de biomassa e painéis solares para descarbonizar fábrica.",
            "Papel & Cartão",
        )
        self.assertEqual(res_energy["technical_challenge"], "")
        res_real = derive_signal_first_technical_challenge(
            "Procuramos formulador para eliminação de PFAS em revestimentos barreira de papel.",
            "Papel & Cartão",
        )
        self.assertIn("PFAS", res_real["technical_challenge"])
        self.assertEqual(res_real["primary_directive"], "REACH")

        # Regra 2: Blacklist estrita de universidades, centros tecnológicos, CoLABs, associações e distribuidores
        for bad_entity in (
            "ISQ", "CITEVE", "CENTIMFE", "INESC TEC", "INL", "PIEP", "CeNTI", "INEGI",
            "CoLAB +ATLANTIC", "Sociedade Ponto Verde", "APIP - Associação Portuguesa",
            "DKSH Portugal", "Biesterfeld Ibérica", "Brenntag Portugal", "Univar Solutions",
        ):
            self.assertTrue(is_non_client_entity(bad_entity), f"Deveria excluir '{bad_entity}'")
        self.assertFalse(is_non_client_entity("Resinor, S.A.", "Fábrica de embalagens em Portugal"))

        # Regra 3: Validação rigorosa de identidade & domínio PT (CIN vs gepack.pt, Intrino India VR)
        ok_cin_gepack, _ = validate_pt_company_identity_and_domain("CIN", "https://gepack.pt/esg.pdf", "Gepack embalagens")
        self.assertFalse(ok_cin_gepack)
        ok_intrino_india, _ = validate_pt_company_identity_and_domain(
            "Intrino", "https://intrino.in", "Virtual Reality software company based in Bengaluru, India"
        )
        self.assertFalse(ok_intrino_india)
        ok_pt_ind, _ = validate_pt_company_identity_and_domain(
            "Silvex", "https://www.silvex.pt/sustentabilidade", "Fábrica de bioplásticos em Benavente, Portugal"
        )
        self.assertTrue(ok_pt_ind)

        # Regra 4: Score > 75 apenas com (a) dor técnica + (b) fábrica/sede PT + (c) decisor técnico validado; excluir RH e UI/UX
        score_no_dm = compute_calibrated_lead_score(
            has_specific_problem=True,
            has_pt_industrial_capacity=True,
            has_validated_technical_dm=False,
            problem_strength=46,
            funding_bonus_pts=10,
        )["score"]
        self.assertLessEqual(score_no_dm, 75)
        score_with_dm = compute_calibrated_lead_score(
            has_specific_problem=True,
            has_pt_industrial_capacity=True,
            has_validated_technical_dm=True,
            problem_strength=46,
            funding_bonus_pts=10,
        )["score"]
        self.assertGreater(score_with_dm, 75)
        self.assertTrue(is_excluded_decision_maker_role("HR Manager / Recursos Humanos"))
        self.assertTrue(is_excluded_decision_maker_role("UI/UX Designer"))
        self.assertFalse(is_excluded_decision_maker_role("Diretor de I&D / Chief Scientific Officer"))

        # Regra 6: Bónus SIFIDE / PT2030 / Compete 2030 e narrativa ANI SIFIDE II no Abrir Ciclo
        trig = detect_pt_funding_and_outsourcing_trigger(
            "Projeto Portugal 2030 / Compete 2030 e SIFIDE para contratar Engenheiro de Materiais para polímeros reciclados.",
            is_job_signal=True,
        )
        self.assertTrue(trig["has_funding_bonus"])
        self.assertGreater(trig["bonus_points"], 0)

        import tempfile, sqlite3
        from lead_discovery.justification import build_lead_qualification_dossier
        from lead_discovery.scanner import init_lead_discovery_tables

        with tempfile.TemporaryDirectory() as tmpdir:
            db_file = os.path.join(tmpdir, "test_rules.db")
            conn = sqlite3.connect(db_file)
            conn.execute(
                """
                CREATE TABLE leads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    company_name TEXT, sector TEXT, cae TEXT, cae_description TEXT,
                    country TEXT, city TEXT, size_employees TEXT,
                    technical_challenge TEXT, regulatory_trigger TEXT, primary_directive TEXT,
                    substrate_material TEXT, signal_origin TEXT, problem_category TEXT,
                    problem_summary TEXT, lead_score INTEGER, website TEXT, created_at TEXT
                )
                """
            )
            conn.execute(
                """
                INSERT INTO leads (
                    id, company_name, sector, cae, cae_description, country, city, size_employees,
                    technical_challenge, regulatory_trigger, primary_directive, substrate_material,
                    signal_origin, problem_category, problem_summary, lead_score, website, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    1, "Resinor Packaging, S.A.", "Embalagem & Plásticos", "2222", "Embalagem & Plásticos",
                    "PT", "Aveiro", "Indústria PT",
                    "Compatibilização de polímeros reciclados PCR em embalagens PPWR",
                    "PPWR", "PPWR", "Polímeros & Embalagens", "Vaga Ativa",
                    "Lacuna Técnica / Necessidade I&D (Recrutamento)",
                    "Contratação de Engenheiro de Materiais sem laboratório químico interno no âmbito de projeto Portugal 2030 / SIFIDE",
                    72, "https://www.resinor.pt", "2026-11-15T00:00:00Z",
                ),
            )
            conn.commit()
            conn.close()
            init_lead_discovery_tables(db_path=db_file)
            dossier = build_lead_qualification_dossier(1, db_path=db_file)
            self.assertIn("ANI", dossier["primary_story"])
            self.assertIn("SIFIDE II", dossier["primary_story"])
            self.assertIn("82,5%", dossier["primary_story"])
            self.assertIn("Portugal 2030", dossier["primary_story"])
            self.assertTrue(dossier["financial_trigger"]["has_funding_bonus"])

        # Regra 5: Verificar conector SerperFutureConnector.fetch_industrial_signals() end-to-end
        from lead_discovery.connectors import SerperFutureConnector

        mock_hits = [
            {
                "title": "Silvex desenvolve bioplásticos no Portugal 2030 e procura Engenheiro de Materiais",
                "link": "https://www.silvex.pt/noticias/portugal-2030",
                "snippet": "Unidade fabril em Benavente, Portugal aposta em bioplásticos e substituição de polímeros fósseis.",
            },
            {
                "title": "CITEVE abre bolsa de investigação em têxteis",
                "link": "https://www.citeve.pt/bolsas",
                "snippet": "Centro tecnológico abre vaga.",
            },
        ]
        with patch("lead_discovery.connectors._serper_or_cse_search", return_value=(mock_hits, "ok_serper")):
            serp_sigs, serp_audit = SerperFutureConnector().fetch_industrial_signals(per_query=2)
        self.assertEqual(serp_audit["status"], "ok")
        self.assertEqual(len(serp_sigs), 1)
        self.assertEqual(serp_sigs[0]["company_name"], "Silvex")

    def test_seed_100_importer_purge_preserve_and_enrichment(self):
        import sqlite3
        import tempfile
        from lead_discovery.seed_importer import (
            DEFAULT_SEED_CSV,
            enrich_and_synthesize_seed_account,
            ingest_seed_100_pt,
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            db_file = os.path.join(tmpdir, "test_seed.db")
            conn = sqlite3.connect(db_file)
            conn.execute(
                """
                CREATE TABLE leads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    company_name TEXT, nif TEXT, cae TEXT, cae_description TEXT,
                    country TEXT, city TEXT, website TEXT, size_employees TEXT,
                    primary_directive TEXT, regulatory_trigger TEXT, regulatory_deadline TEXT,
                    urgency_level TEXT, substrate_material TEXT, technical_challenge TEXT,
                    target_trl TEXT, estimated_budget REAL, contact_name TEXT, contact_role TEXT,
                    contact_email TEXT, contact_phone TEXT, contact_linkedin TEXT,
                    lead_score INTEGER, status TEXT, notes TEXT,
                    scientist_approved INTEGER, scientist_name TEXT, scientist_notes TEXT,
                    bench_hours REAL, technician_hours REAL, consumables_cost REAL,
                    proposal_discount REAL, sifide_rate TEXT, proposal_generated INTEGER,
                    proposal_pdf_url TEXT, created_at TEXT, updated_at TEXT,
                    signal_origin TEXT, sector TEXT, problem_summary TEXT, problem_category TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE feasibility_reports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, lead_id INTEGER, problem_hash TEXT,
                    substrate TEXT, challenge TEXT, directive TEXT, feasibility_status TEXT,
                    top_probability REAL, report_json TEXT, created_at TEXT
                )
                """
            )
            # Leads falsas a purgar (centro tecnológico + domínio errado CIN/gepack)
            conn.execute(
                "INSERT INTO leads (company_name, website, signal_origin, lead_score) VALUES ('INESC TEC - Instituto', 'https://inesctec.pt', 'CORDIS I&D', 85)"
            )
            conn.execute(
                "INSERT INTO leads (company_name, website, signal_origin, lead_score) VALUES ('CIN', 'https://gepack.pt', 'Relatório ESG', 80)"
            )
            conn.commit()
            conn.close()

            res = ingest_seed_100_pt(csv_path=DEFAULT_SEED_CSV, db_path=db_file, purge_invalid=True)
            self.assertEqual(res["total_csv_rows"], 100)
            self.assertEqual(res["inserted"], 100)
            self.assertEqual(res["purged_invalid_before_ingest"], 2)

            conn = sqlite3.connect(db_file)
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM leads").fetchall()
            conn.close()
            self.assertEqual(len(rows), 100)
            polivouga = next(r for r in rows if "Polivouga" in r["company_name"])
            self.assertEqual(polivouga["website"], "https://polivouga.pt")
            self.assertIn("MDO-PE", polivouga["technical_challenge"])
            self.assertAlmostEqual(float(polivouga["sifide_rate"]), 0.825)

            # Verificar enriquecimento Serper + decisores + RAG + narrativa SIFIDE II sem alterar desafio real
            mock_serper_hits = (
                [
                    {
                        "title": "Polivouga investe em MDO-PE e publica Relatório de Sustentabilidade",
                        "link": "https://polivouga.pt/sustentabilidade.pdf",
                        "snippet": "Relatório ESG Polivouga focado em incorporação PCR e monomaterial.",
                    }
                ],
                "ok_serper_cached",
            )
            mock_dm = {
                "lead_id": polivouga["id"],
                "status": "enriched",
                "candidates": [{"full_name": "Ana Silva", "role": "Diretora de I&D", "email": "ana.silva@polivouga.pt"}],
                "recalibrated_score": 88,
            }
            mock_rag = {
                "feasibility_status": "VIABLE_CANDIDATES",
                "executive_summary": "Compatibilização MDO-PE + PCR validada via compatibilizantes PP-g-MAH.",
            }
            with patch("lead_discovery.seed_importer._serper_or_cse_search", return_value=mock_serper_hits), \
                 patch("lead_discovery.seed_importer.enrich_lead_decision_makers", return_value=mock_dm), \
                 patch("lead_discovery.seed_importer.analyze_feasibility", return_value=mock_rag):
                out = enrich_and_synthesize_seed_account(polivouga["id"], db_path=db_file, generate_rag=True)

            self.assertGreaterEqual(out["added_signals"], 1)
            self.assertEqual(out["dm_count"], 1)
            self.assertEqual(out["rag_status"], "VIABLE_CANDIDATES")
            self.assertTrue(out["has_sifide_narrative"])

            conn = sqlite3.connect(db_file)
            conn.row_factory = sqlite3.Row
            updated_row = conn.execute("SELECT * FROM leads WHERE id = ?", (polivouga["id"],)).fetchone()
            conn.close()
            self.assertIn("MDO-PE", updated_row["technical_challenge"])
            self.assertIn("82,5%", updated_row["notes"])
            self.assertIn("VIABLE_CANDIDATES", updated_row["notes"])

    def test_official_lists_harvester_filters_non_clients_and_validates_domains(self):
        from lead_discovery.official_lists import (
            _is_blocked_official_entity,
            _validate_and_enrich_candidate,
            harvest_all_official_pt_industrial_lists,
        )

        # Bloqueio estrito de universidades, centros tecnológicos, CoLABs, associações, distribuidores e utilities
        for bad in (
            "Universidade do Minho",
            "ISQ",
            "CITEVE",
            "CENTIMFE",
            "INESC TEC",
            "CoLAB +ATLANTIC",
            "ForestWISE",
            "Sociedade Ponto Verde",
            "APIP - Associação Portuguesa da Indústria de Plásticos",
            "Brenntag Portugal",
            "Biesterfeld Ibérica",
            "IMCD Portugal",
            "Lipor",
        ):
            self.assertTrue(_is_blocked_official_entity(bad, ""), f"Deveria bloquear '{bad}'")

        for good in ("Silvex, S.A.", "Intraplás, S.A.", "Aquitex, S.A.", "CIN - Corporação Industrial do Norte, S.A."):
            self.assertFalse(_is_blocked_official_entity(good, ""), f"Não deveria bloquear '{good}'")

        # Validação de domínio canónico CIN -> cin.com (e bloqueio de gepack.pt) + extração de atividade real
        cin_meta = {
            "url": "https://cin.com/pt",
            "domain": "cin.com",
            "title": "CIN | Tintas e Vernizes",
            "snippet": "Fabricante ibérico de tintas decorativas, revestimentos industriais e proteção anticorrosiva.",
            "body_text": "CIN Portugal tintas e revestimentos industriais na Maia, Portugal.",
        }
        with patch("lead_discovery.official_lists._fetch_homepage_metadata", return_value=cin_meta):
            cin_valid, cin_blocked = _validate_and_enrich_candidate(
                {
                    "company_name": "CIN - Corporação Industrial do Norte, S.A.",
                    "website": "",
                    "city": "Maia",
                    "ecosystem": "Líder Industrial PT",
                },
                use_web_scrape=True,
                use_serper=False,
            )
        self.assertFalse(cin_blocked)
        self.assertIsNotNone(cin_valid)
        self.assertEqual(cin_valid["domain"], "cin.com")
        self.assertIn("tintas", cin_valid["real_product_activity"].lower())

        gepack_res, gepack_blocked = _validate_and_enrich_candidate(
            {
                "company_name": "Empresa Teste",
                "website": "https://gepack.pt",
                "city": "Portugal",
                "ecosystem": "Pacto Plásticos",
            },
            use_web_scrape=False,
            use_serper=False,
        )
        self.assertTrue(gepack_blocked)
        self.assertIsNone(gepack_res)

        # Bloqueio de candidato não-cliente durante validação
        blocked_res, was_blocked = _validate_and_enrich_candidate(
            {
                "company_name": "CENTIMFE - Centro Tecnológico",
                "website": "https://centimfe.com",
                "city": "Marinha Grande",
                "ecosystem": "PRR",
            },
            use_web_scrape=False,
            use_serper=False,
        )
        self.assertTrue(was_blocked)
        self.assertIsNone(blocked_res)

        # Teste end-to-end das 4 fontes em harvest_all_official_pt_industrial_lists (com mocks HTTP/Serper)
        pacto_api_json = {
            "data": [
                {"title": "Silvex", "type": "efetivo", "website": "https://silvex.pt"},
                {"title": "Sociedade Ponto Verde", "type": "institucional", "website": "https://pontoverde.pt"},
                {"title": "Brenntag Portugal", "type": "efetivo", "website": "https://brenntag.com"},
            ]
        }
        apip_html = """
        <div id="zone-216">
          <a class="logo__box" title="Polivouga" href="https://polivouga.pt">Polivouga</a>
          <a class="logo__box" title="Biesterfeld Ibérica" href="https://biesterfeld.com">Biesterfeld</a>
        </div>
        <div id="zone-223">
          <a class="logo__box" title="PIEP" href="https://piep.pt">PIEP</a>
        </div>
        """

        def fake_get(url, *args, **kwargs):
            resp = MagicMock(status_code=200)
            if "pactoplasticos.pt/directus" in url:
                resp.json = lambda: pacto_api_json
                resp.content = b"{}"
            elif "apip.pt/pt/associados" in url:
                resp.content = apip_html.encode("utf-8")
            elif "cvresiduos.pt" in url:
                resp.content = "<html><body>Empresas (não ENESII): Bolflex, S.A.; INESC TEC; CITEVE</body></html>".encode("utf-8")
            elif "agendagreenauto.pt" in url:
                resp.content = "<html><body><a href='https://simoldes.com'>Simoldes Plásticos</a></body></html>".encode("utf-8")
            else:
                dom = url.split("//")[-1].split("/")[0].replace("www.", "")
                resp.url = url
                resp.content = (
                    f"<html><head><title>{dom}</title>"
                    f"<meta name='description' content='Fabricante industrial em Portugal de polímeros, embalagens e materiais técnicos ({dom}).'>"
                    f"</head><body>Unidade fabril em Portugal com produção industrial contínua.</body></html>"
                ).encode("utf-8")
            return resp

        with patch("lead_discovery.official_lists.requests.get", side_effect=fake_get), \
             patch("lead_discovery.official_lists._serper_or_cse_search", return_value=([], "ok_mock")), \
             patch("lead_discovery.official_lists.PT_SUBSECTOR_LEADERS", [
                 ("CIN - Corporação Industrial do Norte, S.A.", "cin.com", "Maia", "Tintas, Resinas & Químicos", "20301", "Líder Industrial PT"),
                 ("Aquitex - Acabamentos Químicos Têxteis, S.A.", "aquitex.pt", "Maia", "Tintas, Resinas & Químicos", "20592", "Líder Industrial PT"),
             ]), \
             patch("lead_discovery.official_lists.VERIFIED_PRR_PT2030_BENEFICIARIES", [
                 ("Bolflex - Indústria de Borracha, S.A.", "bolflex.pt", "Felgueiras", "Calçado & Borrachas Técnicas", "15202", "PRR BioShoes4All"),
                 ("ISQ - Instituto de Soldadura e Qualidade", "isq.pt", "Oeiras", "Tintas, Resinas & Químicos", "71200", "PRR"),
             ]):
            harvested = harvest_all_official_pt_industrial_lists(use_web_scrape=True, use_serper=True)

        self.assertEqual(set(harvested["sources"].keys()), {"pacto_plasticos", "apip_associados", "prr_pt2030_agendas", "pt_industrial_leaders"})
        self.assertGreater(harvested["blocked_non_clients"], 0)
        doms = {c["domain"] for c in harvested["companies"]}
        names = " ".join(c["company_name"] for c in harvested["companies"]).lower()
        self.assertIn("silvex.pt", doms)
        self.assertIn("polivouga.pt", doms)
        self.assertIn("bolflex.pt", doms)
        self.assertIn("cin.com", doms)
        for forbidden in ("isq", "citeve", "piep", "inesc", "brenntag", "biesterfeld", "ponto verde", "gepack"):
            self.assertNotIn(forbidden, names)
            self.assertFalse(any(forbidden in d for d in doms), f"Domínio proibido encontrado: {forbidden}")

    def test_surgical_queries_abc_generation_and_serper_execution(self):
        import sqlite3
        import tempfile
        from lead_discovery.seed_importer import (
            build_surgical_serper_queries,
            enrich_seed_company_public_signals,
        )

        queries = build_surgical_serper_queries("Polivouga", domain="https://www.polivouga.pt")
        self.assertEqual([k for _, k in queries], ["query_a_rd", "query_b_site", "query_c_linkedin"])
        q_a, q_b, q_c = queries[0][0], queries[1][0], queries[2][0]
        self.assertIn('"Polivouga"', q_a)
        for term in ("I&D", "SIFIDE", "Portugal 2030", "Compete", "PRR", "inovação", "bioeconomia", "novos materiais"):
            self.assertIn(term, q_a)
        self.assertTrue(q_b.startswith("site:polivouga.pt"))
        for term in ("sustentabilidade", "reciclado", "biodegradável", "base aquosa", "sem solventes", "barreira", "subprodutos", "laboratório", "certificação"):
            self.assertIn(term, q_b)
        self.assertTrue(q_c.startswith('site:pt.linkedin.com ("Polivouga")'))
        for term in ("I&D", "R&D", "Qualidade", "Desenvolvimento de Produto", "Engenheiro Químico", "Materiais", "Packaging", "Formulação"):
            self.assertIn(term, q_c)

        with tempfile.TemporaryDirectory() as tmpdir:
            db_file = os.path.join(tmpdir, "test_queries.db")
            conn = sqlite3.connect(db_file)
            conn.execute(
                """
                CREATE TABLE leads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    company_name TEXT, city TEXT, website TEXT, technical_challenge TEXT,
                    contact_name TEXT, contact_role TEXT, contact_linkedin TEXT, updated_at TEXT
                )
                """
            )
            conn.execute(
                "INSERT INTO leads (id, company_name, city, website, technical_challenge, contact_name) VALUES (1, 'Polivouga', 'Aveiro', 'https://polivouga.pt', 'MDO-PE reciclável', 'Decisor por Enriquecer')"
            )
            conn.commit()
            conn.close()

            def fake_serper(q, max_results=5):
                if "site:polivouga.pt" in q:
                    return ([], "ok_serper_cached")  # força fallback homepage limpo
                if "site:pt.linkedin.com" in q:
                    return ([
                        {
                            "title": "Joana Ferreira - Diretora de I&D e Qualidade - Polivouga | LinkedIn",
                            "link": "https://pt.linkedin.com/in/joana-ferreira-polivouga",
                            "snippet": "Polivouga · Desenvolvimento de Produto e filmes recicláveis MDO-PE.",
                        },
                        {
                            "title": "Engenheiro de Materiais e Packaging - Polivouga | LinkedIn",
                            "link": "https://pt.linkedin.com/jobs/view/999111",
                            "snippet": "Vaga ativa na Polivouga para formulação e embalagens recicláveis.",
                        },
                    ], "ok_serper_cached")
                return ([
                    {
                        "title": "Polivouga aprova projeto Portugal 2030 para filmes reciclados PCR",
                        "link": "https://polivouga.pt/pt/portugal-2030-pcr",
                        "snippet": "Projeto de I&D na Polivouga para incorporação de PCR em filmes flexíveis.",
                    }
                ], "ok_serper_cached")

            fake_hp = MagicMock(
                status_code=200,
                text="<html><head><meta name='description' content='Fabricante português de filmes técnicos e embalagens flexíveis de polietileno.'></head><body></body></html>",
            )
            with patch("lead_discovery.seed_importer._serper_or_cse_search", side_effect=fake_serper), \
                 patch("lead_discovery.seed_importer.requests.get", return_value=fake_hp):
                res = enrich_seed_company_public_signals(1, db_path=db_file, fetch_homepage_fallback=True)

            self.assertEqual(res["queries_executed"], ["query_a_rd", "query_b_site", "query_c_linkedin"])
            self.assertGreaterEqual(res["added_signals"], 3)
            self.assertEqual(res["query_c_dms_added"], 1)
            self.assertIn("filmes técnicos", res["website_product_description"].lower())

            conn = sqlite3.connect(db_file)
            conn.row_factory = sqlite3.Row
            dm_rows = conn.execute("SELECT full_name, role, linkedin_url FROM lead_decision_makers WHERE lead_id = 1").fetchall()
            sig_types = {r["signal_type"] for r in conn.execute("SELECT signal_type FROM lead_signals WHERE lead_id = 1").fetchall()}
            conn.close()
            self.assertEqual(len(dm_rows), 1)
            self.assertEqual(dm_rows[0]["full_name"], "Joana Ferreira")
            self.assertIn("Produto Real (Site Oficial)", sig_types)
            self.assertIn("Projeto I&D PT", sig_types)

    def test_two_tier_scoring_and_real_product_grounding_no_blind_templates(self):
        import sqlite3
        import tempfile
        from lead_discovery.classifier import (
            build_real_product_technical_challenge,
            compute_two_tier_lead_score,
        )
        from lead_discovery.seed_importer import (
            DEFAULT_SEED_CSV,
            enrich_and_synthesize_seed_account,
            ingest_seed_and_official_lists_pt,
        )

        # 1. Scoring estrito Tier 1 (80-100) vs Tier 2 (65-79) vs Unqualified (<65)
        t1 = compute_two_tier_lead_score(
            has_pt_industrial_capacity=True,
            has_explicit_query_evidence=True,
            has_validated_technical_dm=True,
            is_ecosystem_member=True,
            has_real_product_activity=True,
            evidence_count=3,
            funding_bonus_pts=8,
        )
        self.assertEqual(t1["tier"], "Tier 1")
        self.assertGreaterEqual(t1["score"], 80)
        self.assertLessEqual(t1["score"], 100)

        t2 = compute_two_tier_lead_score(
            has_pt_industrial_capacity=True,
            has_explicit_query_evidence=False,
            has_validated_technical_dm=False,
            is_ecosystem_member=True,
            has_real_product_activity=True,
            evidence_count=0,
            funding_bonus_pts=0,
        )
        self.assertEqual(t2["tier"], "Tier 2")
        self.assertGreaterEqual(t2["score"], 65)
        self.assertLessEqual(t2["score"], 79)

        unq = compute_two_tier_lead_score(
            has_pt_industrial_capacity=False,
            has_explicit_query_evidence=True,
            has_validated_technical_dm=True,
        )
        self.assertEqual(unq["tier"], "Unqualified")
        self.assertLess(unq["score"], 65)

        # 2. Ancoragem no produto real do site (nunca injeta templates cegos desconectados)
        grounded = build_real_product_technical_challenge(
            company_name="Adreta Plásticos, S.A.",
            real_product_activity="Produção de tampas injetadas e pré-formas PET para bebidas em Portugal.",
            sector="Embalagens & Plásticos",
            ecosystem="APIP (Embalagens Rígidas)",
        )
        self.assertIn("tampas injetadas", grounded["technical_challenge"].lower())
        self.assertNotIn("pfas", grounded["technical_challenge"].lower())
        self.assertNotIn("calçado", grounded["technical_challenge"].lower())

        # 3. Integração ingest_seed_and_official_lists_pt + promoção Tier 2 -> Tier 1 com SIFIDE II (82,5% ANI)
        mock_harvest = {
            "sources": {"apip_associados": {"validated_count": 2}},
            "blocked_non_clients": 5,
            "companies": [
                {
                    "company_name": "Adreta Plásticos, S.A.",
                    "domain": "adreta-plasticos.pt",
                    "website": "https://adreta-plasticos.pt",
                    "sector": "Embalagens & Plásticos",
                    "cae": "22220",
                    "city": "Portugal",
                    "ecosystem": "APIP (Embalagens Rígidas)",
                    "source_url": "https://www.apip.pt/pt/associados",
                    "real_product_activity": "Fabrico de tampas e embalagens plásticas injetadas em Portugal.",
                },
                {
                    "company_name": "ISQ - Instituto",
                    "domain": "isq.pt",
                    "website": "https://isq.pt",
                    "sector": "Tintas, Resinas & Químicos",
                    "cae": "71200",
                    "city": "Oeiras",
                    "ecosystem": "PRR",
                    "source_url": "https://isq.pt",
                    "real_product_activity": "Centro tecnológico de inspeção.",
                },
            ],
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            db_file = os.path.join(tmpdir, "test_combined.db")
            conn = sqlite3.connect(db_file)
            conn.execute(
                """
                CREATE TABLE leads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    company_name TEXT, nif TEXT, cae TEXT, cae_description TEXT,
                    country TEXT, city TEXT, website TEXT, size_employees TEXT,
                    primary_directive TEXT, regulatory_trigger TEXT, regulatory_deadline TEXT,
                    urgency_level TEXT, substrate_material TEXT, technical_challenge TEXT,
                    target_trl TEXT, estimated_budget REAL, contact_name TEXT, contact_role TEXT,
                    contact_email TEXT, contact_phone TEXT, contact_linkedin TEXT,
                    lead_score INTEGER, status TEXT, notes TEXT,
                    scientist_approved INTEGER, scientist_name TEXT, scientist_notes TEXT,
                    bench_hours REAL, technician_hours REAL, consumables_cost REAL,
                    proposal_discount REAL, sifide_rate TEXT, proposal_generated INTEGER,
                    proposal_pdf_url TEXT, created_at TEXT, updated_at TEXT,
                    signal_origin TEXT, sector TEXT, problem_summary TEXT, problem_category TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE feasibility_reports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, lead_id INTEGER, problem_hash TEXT,
                    substrate TEXT, challenge TEXT, directive TEXT, feasibility_status TEXT,
                    top_probability REAL, report_json TEXT, created_at TEXT
                )
                """
            )
            conn.commit()
            conn.close()
            with patch("lead_discovery.seed_importer.harvest_all_official_pt_industrial_lists", return_value=mock_harvest), \
                 patch("lead_discovery.seed_importer.validate_pt_company_identity_and_domain", return_value=(True, "ok")):
                res = ingest_seed_and_official_lists_pt(
                    csv_path=DEFAULT_SEED_CSV,
                    include_official_lists=True,
                    use_web_scrape=False,
                    use_serper=False,
                    db_path=db_file,
                    purge_invalid=True,
                )
            self.assertEqual(res["inserted"], 100)
            self.assertEqual(res["official_lists"]["official_inserted"], 1)

            conn = sqlite3.connect(db_file)
            conn.row_factory = sqlite3.Row
            adreta = conn.execute("SELECT * FROM leads WHERE company_name LIKE 'Adreta%'").fetchone()
            isq_row = conn.execute("SELECT * FROM leads WHERE company_name LIKE 'ISQ%'").fetchone()
            conn.close()
            self.assertIsNone(isq_row)
            self.assertIsNotNone(adreta)
            self.assertGreaterEqual(adreta["lead_score"], 65)
            self.assertLessEqual(adreta["lead_score"], 79)
            self.assertIn("Tier 2", adreta["problem_category"])
            self.assertIn("82,5%", adreta["notes"])
            self.assertIn("SIFIDE II", adreta["notes"])
            self.assertIn("tampas", adreta["technical_challenge"].lower())

            # Promover Adreta a Tier 1 com evidência Query A/B/C + DM validado
            with patch("lead_discovery.seed_importer._serper_or_cse_search", return_value=(
                [{
                    "title": "Adreta Plásticos projeto Portugal 2030 embalagens PCR",
                    "link": "https://adreta-plasticos.pt/portugal-2030",
                    "snippet": "Adreta Plásticos investiga resinas PCR recicladas em tampas.",
                }],
                "ok_serper_cached",
            )), patch("lead_discovery.seed_importer.enrich_lead_decision_makers", return_value={
                "lead_id": adreta["id"],
                "status": "enriched",
                "candidates": [{"full_name": "Rui Martins", "role": "Diretor de I&D", "email": "rui@adreta-plasticos.pt"}],
            }), patch("lead_discovery.seed_importer.analyze_feasibility", return_value={
                "feasibility_status": "VIABLE_CANDIDATES",
                "executive_summary": "Compatibilização HDPE/PP PCR validada.",
            }):
                promoted = enrich_and_synthesize_seed_account(adreta["id"], db_path=db_file, generate_rag=True)

            self.assertEqual(promoted["tier"], "Tier 1")
            self.assertGreaterEqual(promoted["lead_score"], 80)
            self.assertLessEqual(promoted["lead_score"], 100)
            self.assertTrue(promoted["has_sifide_narrative"])

    def test_anti_noise_market_signals_and_eu_prr_opportunity_diagnosis(self):
        import tempfile
        from db_core import get_db_connection
        from lead_discovery.justification import build_lead_qualification_dossier
        from lead_discovery.problem_detector import evaluate_problem_evidence, is_noisy_market_signal
        from lead_discovery.scanner import init_lead_discovery_tables, purge_noisy_lead_signals

        # 1. Ruído de prémios, páginas institucionais genéricas e perfis LinkedIn /company/ deve ser rejeitado
        noisy_cases = [
            (
                "Relatório ESG / Sustentabilidade",
                "ERT wins the biggest worldwide prize in Textile Innovation",
                "Techtextil Innovation Awards 2022 in New Approaches on Sustainability.",
                "https://ertgrupo.com/en/articles/ert-recebe-reconhecimento-internacional-na-inovacao-textil",
            ),
            (
                "Relatório ESG / Sustentabilidade",
                "ERT recebe reconhecimento internacional na inovação têxtil",
                "Techtextil Innovation Awards 2022 na categoria Sustentabilidade.",
                "https://ertgrupo.com/pt/articles/ert-recebe-reconhecimento-internacional-na-inovacao-textil",
            ),
            (
                "Relatório ESG / Sustentabilidade",
                "Empresa | ert",
                "Política de sustentabilidade. No Grupo ERT a sustentabilidade é encarada como um fator estratégico.",
                "https://ertgrupo.com/pt/ert/corporate",
            ),
            (
                "Vaga Ativa",
                "ERT Têxtil Portugal",
                "ERT core business is the manufacture of technical textiles for automotive.",
                "https://pt.linkedin.com/company/erttextilportugal",
            ),
            (
                "Imprensa PT",
                "Renova inaugura central de biomassa para ajudar a descarbonizar o fabrico de lenços de papel",
                "Central térmica de biomassa entra em funcionamento na fábrica.",
                "https://exemplo.pt/renova-biomassa",
            ),
        ]
        for sig_type, title, excerpt, url in noisy_cases:
            noisy, reason = is_noisy_market_signal(sig_type, title, excerpt, source_url=url)
            self.assertTrue(noisy, f"Deveria descartar ruído '{title}' ({url})")
            self.assertTrue(len(reason) > 0)
            ev = evaluate_problem_evidence(sig_type, title, excerpt=excerpt, source_url=url)
            self.assertFalse(ev["has_explicit_problem"], f"'{title}' não deve aprovar dor técnica")

        # 2. Sinais técnicos reais (CORDIS, PRR PDF, Linhas de Inovação de Materiais, Relatório ESG) devem ser preservados
        valid_cases = [
            (
                "CORDIS I&D",
                "Projeto Europeu tExtended: Knowledge Based Framework for Extended Textile Circulation",
                "Reduction of textile waste by 80% developing textile recovery and recycling.",
                "https://cordis.europa.eu/project/id/101091575",
            ),
            (
                "Relatório ESG / Sustentabilidade",
                "TEXP@CT - Pacto de Inovação para a Digitalização do Têxtil",
                "Número de Projeto n.º 61. Programa financiador Plano de Recuperação e Resiliência.",
                "https://ertgrupo.com/Imgs/articles/article_281/ficha_de_projeto_texpct.pdf",
            ),
            (
                "Relatório ESG / Sustentabilidade",
                "Inovação | ert",
                "Linhas de Inovação. Explorar e desenvolver novos materiais baseados em fontes renováveis.",
                "https://ertgrupo.com/pt/ert/innovation",
            ),
            (
                "Relatório ESG / Sustentabilidade",
                "Sustainability Report 2024",
                "Welcome to our 2024 GRI Sustainability Report covering recycled PCR packaging targets.",
                "https://www.logoplaste.com/sustainability/sustainability-report-2024/",
            ),
        ]
        for sig_type, title, excerpt, url in valid_cases:
            noisy, reason = is_noisy_market_signal(sig_type, title, excerpt, source_url=url)
            self.assertFalse(noisy, f"Não deveria descartar sinal válido '{title}': {reason}")

        # 3. Purga em DB temporária + Diagnóstico de Oportunidade & Ângulo Science 351 (consórcio UE/PRR)
        with tempfile.TemporaryDirectory() as tmp:
            db_file = os.path.join(tmp, "dossier_test.db")
            conn = get_db_connection(db_file)
            conn.execute(
                """
                CREATE TABLE leads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    company_name TEXT, cae TEXT, cae_description TEXT, size_employees TEXT,
                    city TEXT, website TEXT, primary_directive TEXT, regulatory_trigger TEXT,
                    regulatory_deadline TEXT, substrate_material TEXT, technical_challenge TEXT,
                    urgency_level TEXT, lead_score INTEGER, signal_origin TEXT, status TEXT,
                    sector TEXT, problem_summary TEXT, problem_category TEXT, created_at TEXT
                )
                """
            )
            conn.commit()
            conn.close()
            init_lead_discovery_tables(db_path=db_file)
            conn = get_db_connection(db_file)
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO leads (
                    company_name, sector, cae, cae_description, size_employees,
                    city, website, primary_directive, regulatory_deadline,
                    substrate_material, technical_challenge, urgency_level,
                    lead_score, signal_origin, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "Ert Têxtil Portugal, S.A.",
                    "Têxteis Técnicos & Compostos",
                    "13962",
                    "Fabricação de outros têxteis técnicos e industriais",
                    "250+ (Grande)",
                    "São João da Madeira",
                    "https://ertgrupo.com",
                    "REACH / Microplásticos",
                    "2026-Q4",
                    "Laminados Têxteis PET/PU",
                    "Substituição de espumas de PU convencionais em laminação por adesivos termoplásticos recicláveis e monomateriais",
                    "Alta",
                    92,
                    "CORDIS + Seed PT",
                    "New",
                    "2026-11-15T00:00:00Z",
                ),
            )
            lead_id = int(cur.lastrowid)
            cur.executemany(
                """
                INSERT INTO lead_signals (lead_id, signal_type, source_name, title, excerpt, source_url, detected_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        lead_id,
                        "CORDIS I&D",
                        "CORDIS UE",
                        "Projeto Europeu tExtended",
                        "Empresa parceira no consórcio tExtended para reciclagem têxtil.",
                        "https://cordis.europa.eu/project/id/101091575",
                        "2026-11-15T00:00:00Z",
                    ),
                    (
                        lead_id,
                        "Relatório ESG / Sustentabilidade",
                        "Portal Oficial (ertgrupo.com)",
                        "TEXP@CT - Pacto de Inovação",
                        "Plano de Recuperação e Resiliência PRR têxtil.",
                        "https://ertgrupo.com/ficha_texpct.pdf",
                        "2026-11-15T00:00:00Z",
                    ),
                    (
                        lead_id,
                        "Ecossistema PT (Lista Oficial)",
                        "Lista Oficial (PRR BioShoes4All)",
                        "Membro Oficial PRR BioShoes4All",
                        "Consórcio PRR BioShoes4All.",
                        "https://www.cvresiduos.pt/pt/projeto/bioshoes4all",
                        "2026-11-15T00:00:00Z",
                    ),
                    (
                        lead_id,
                        "Relatório ESG / Sustentabilidade",
                        "Portal Oficial (ertgrupo.com)",
                        "ERT wins the biggest worldwide prize in Textile Innovation",
                        "Techtextil Innovation Awards 2022.",
                        "https://ertgrupo.com/en/articles/prize",
                        "2026-11-15T00:00:00Z",
                    ),
                    (
                        lead_id,
                        "Imprensa PT",
                        "LinkedIn",
                        "ERT Têxtil Portugal",
                        "Perfil institucional da empresa.",
                        "https://pt.linkedin.com/company/erttextilportugal",
                        "2026-11-15T00:00:00Z",
                    ),
                ],
            )
            conn.commit()
            conn.close()

            purge_res = purge_noisy_lead_signals(db_path=db_file)
            self.assertEqual(purge_res["removed_count"], 2)
            self.assertEqual(purge_res["remaining_count"], 3)

            dossier = build_lead_qualification_dossier(lead_id, db_path=db_file)
            self.assertTrue(dossier["has_explicit_problem"])
            self.assertIn("opportunity_diagnosis", dossier)
            diag = dossier["opportunity_diagnosis"]
            self.assertTrue(diag["has_eu_prr_consortium"])
            cons_joined = " | ".join(diag["detected_consortia"]).lower()
            self.assertIn("textended", cons_joined)
            self.assertIn("texp@ct", cons_joined)
            self.assertIn("bioshoes4all", cons_joined)
            self.assertNotIn("problema resolvido", diag["chemical_bottleneck"].lower())
            self.assertIn("laminados multimaterial", diag["chemical_bottleneck"].lower())
            pillars_joined = " | ".join(p["title"] + " " + p["detail"] for p in diag["why_science351_pillars"])
            self.assertIn("TRL 4→7", pillars_joined)
            self.assertIn("100% Exclusiva", pillars_joined)
            self.assertIn("82,5%", pillars_joined)

    def test_geographic_domain_validation_non_pt_tlds_and_pt_signals(self):
        from lead_discovery.enrichment import validate_pt_company_identity_and_domain

        # 1. Domínios .com / .eu / .net / .org com sinal industrial PT (NIF, CP, +351, listas oficiais ou sede/fábrica PT)
        ok_cin, _ = validate_pt_company_identity_and_domain(
            "CIN", "https://cin.com", page_text="Sede em Maia, código postal 4470-416, tintas industriais", nif="500076936"
        )
        self.assertTrue(ok_cin)
        ok_bondalti, _ = validate_pt_company_identity_and_domain(
            "Bondalti", "https://www.bondalti.com", page_text="Unidade fabril em Estarreja, Tel +351 234 810 000"
        )
        self.assertTrue(ok_bondalti)
        ok_eu, _ = validate_pt_company_identity_and_domain(
            "Polimeros Iberica", "https://polimerosiberica.eu", page_text="Membro APIP e Portugal 2030, formulação de polímeros"
        )
        self.assertTrue(ok_eu)
        ok_net, _ = validate_pt_company_identity_and_domain(
            "Resinas Atlantica", "https://resinasatlantica.net", page_text="Fábrica em Portugal, NIF 509123456"
        )
        self.assertTrue(ok_net)
        ok_org, _ = validate_pt_company_identity_and_domain(
            "BioPolimeros Lab", "https://biopolimeros.org", page_text="Beneficiário PRR Portugal 2030, Aveiro"
        )
        self.assertTrue(ok_org)

        # Subdomínios locais PT de multinacionais
        ok_sika, _ = validate_pt_company_identity_and_domain(
            "Sika Portugal", "https://prt.sika.com", page_text="Sika Portugal - Produtos Químicos e Construção"
        )
        self.assertTrue(ok_sika)
        ok_weber, _ = validate_pt_company_identity_and_domain(
            "Weber Saint-Gobain", "https://pt.weber", page_text="Weber Argamassas e Revestimentos"
        )
        self.assertTrue(ok_weber)

        # 2. Domínio .com / .eu sem qualquer sinal de presença em Portugal deve ser rejeitado
        bad_com, _ = validate_pt_company_identity_and_domain(
            "Acme Polymers", "https://acmepolymers.com", page_text="Industrial polymers manufacturer based in Ohio"
        )
        self.assertFalse(bad_com)

        # 3. TLDs nacionais de outros países (.in, .cn, .ru, .tr, .br, .mx, .ar, .uk) rejeitados sem unidade fabril PT
        for comp, url in [
            ("PlastTech", "https://plasttech.in"),
            ("SinoChem", "https://sinochem.cn"),
            ("RusPol", "https://ruspol.ru"),
            ("TurkChem", "https://turkchem.tr"),
            ("BrasResin", "https://brasresin.com.br"),
            ("MexPack", "https://mexpack.mx"),
            ("ArgPack", "https://argpack.ar"),
            ("BritCoat", "https://britcoat.co.uk"),
        ]:
            ok_foreign, _ = validate_pt_company_identity_and_domain(
                comp, url, page_text="Industrial chemical coatings manufacturer"
            )
            self.assertFalse(ok_foreign, msg=f"Devia rejeitar {url} sem unidade fabril em Portugal")

        # 4. TLD estrangeiro com indicação explícita de unidade fabril em Portugal é aceite
        ok_uk_pt, _ = validate_pt_company_identity_and_domain(
            "BritCoat",
            "https://www.britcoat.co.uk/pt/fabrica",
            page_text="Unidade fabril em Portugal (Zona Industrial da Maia), Tel +351 229000111",
        )
        self.assertTrue(ok_uk_pt)


if __name__ == "__main__":
    unittest.main(verbosity=2)
