"""Testes de integração completos de Inovação Aberta (Scoring, API, RAG, Minutas PT/ES/EN + CH/DE, Clusters Híbridos, Bigin e XLSX)."""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request
from contextlib import ExitStack
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from openpyxl import load_workbook

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import server
from analytics import get_executive_dashboard_overview
from country_rules import calculate_retainer_cpq
from db_core import ensure_open_innovation_schema, get_db_connection
from ideas_and_manual import init_ideas_table
from lead_discovery.enrichment import init_enrichment_tables
from lead_discovery.exporter import export_leads_xlsx_bytes
from lead_discovery.pain_maturity import (
    OPEN_INNOVATION_SCORE_BONUS,
    OPEN_INNOVATION_SIGNAL_TYPE,
    PAIN_MATURITY_EXPLICIT,
    PAIN_MATURITY_RD_ACTIVE,
    PAIN_MATURITY_REGULATORY,
    classify_lead_pain_maturity,
)
from lead_discovery.scanner import init_lead_discovery_tables
from proposal_i18n import generate_multilingual_proposal_content, get_localized_compliance_notice
from scientific_engine.cache import init_scientific_tables
from scientific_engine.synthesizer import (
    _build_domain_queries,
    _build_gemini_synthesis_prompt,
    analyze_feasibility,
    build_open_innovation_rag_context,
)
from solution_clustering import (
    build_zoho_bigin_deals_payload,
    generate_cluster_batch_proposals,
    get_solution_cluster_detail,
    list_solution_clusters,
    rebuild_solution_clusters,
)


def _create_isolated_schema(db_path: str) -> None:
    conn = get_db_connection(db_path)
    c = conn.cursor()
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS leads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_name TEXT NOT NULL,
            nif TEXT,
            cae TEXT,
            cae_description TEXT,
            country TEXT DEFAULT 'PT',
            city TEXT,
            website TEXT,
            size_employees TEXT,
            primary_directive TEXT NOT NULL,
            regulatory_trigger TEXT,
            regulatory_deadline TEXT,
            urgency_level TEXT DEFAULT 'Média',
            substrate_material TEXT,
            technical_challenge TEXT,
            target_trl TEXT DEFAULT 'TRL 4-6',
            estimated_budget REAL DEFAULT 30000.0,
            contact_name TEXT,
            contact_role TEXT,
            contact_email TEXT,
            contact_phone TEXT,
            contact_linkedin TEXT,
            lead_score INTEGER DEFAULT 70,
            tipo_dor_lead TEXT DEFAULT 'Pressão Regulatória',
            status TEXT DEFAULT 'Novo',
            notes TEXT,
            scientist_approved INTEGER DEFAULT 0,
            scientist_name TEXT,
            scientist_notes TEXT,
            bench_hours INTEGER DEFAULT 80,
            technician_hours INTEGER DEFAULT 60,
            consumables_cost REAL DEFAULT 4500.0,
            proposal_discount REAL DEFAULT 0.0,
            sifide_rate REAL DEFAULT 0.825,
            retainer_months INTEGER DEFAULT 3,
            retainer_credits INTEGER DEFAULT 160,
            big_mac_multiplier REAL DEFAULT 1.0,
            first_contact_no_price INTEGER DEFAULT 1,
            proposal_generated INTEGER DEFAULT 0,
            proposal_pdf_url TEXT,
            signal_origin TEXT DEFAULT 'Conta-Alvo Seed PT',
            sector TEXT DEFAULT '',
            problem_summary TEXT DEFAULT '',
            problem_category TEXT DEFAULT '',
            created_at TEXT,
            updated_at TEXT
        )
        """
    )
    conn.commit()
    conn.close()
    init_scientific_tables(db_path)
    init_lead_discovery_tables(db_path)
    init_enrichment_tables(db_path)
    init_ideas_table(db_path)


def _start_ephemeral_server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.ScienceHandler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, port


def _http_get_json(url: str):
    with urllib.request.urlopen(url, timeout=15) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


class TestOpenInnovationIntegration(unittest.TestCase):
    def test_1_pain_maturity_open_innovation_bonus_and_cap(self):
        self.assertEqual(OPEN_INNOVATION_SIGNAL_TYPE, "Desafio de Inovação Aberta Ativo")
        self.assertEqual(OPEN_INNOVATION_SCORE_BONUS, 20)

        base_lead = {
            "company_name": "HydroBarrier Packaging SA",
            "urgency_level": "Alta",
            "contact_name": "Dra. Marta Silva",
            "website": "https://hydrobarrier.pt",
            "size_employees": "250+",
        }
        rd_signal = {
            "signal_type": "CORDIS I&D",
            "source_name": "CORDIS UE",
            "title": "Horizon Europe Sustainable Barrier Project",
            "excerpt": "Research project on recyclable coatings.",
        }
        oi_signal = {
            "signal_type": OPEN_INNOVATION_SIGNAL_TYPE,
            "source_name": "Portal Open Innovation Corporativo",
            "title": "PFAS-Free Grease Barrier Coating for Food Paperboard",
            "excerpt": "Seeking bio-based dispersion coatings passing TAPPI T559 Kit >= 9.",
            "source_url": "https://hydrobarrier.pt/open-innovation/pfas-free-barrier",
        }

        # 1a. Sem sinal OI -> I&D Ativo / Histórico (70–84)
        cat_rd, score_rd = classify_lead_pain_maturity(base_lead, [rd_signal])
        self.assertEqual(cat_rd, PAIN_MATURITY_RD_ACTIVE)
        self.assertTrue(70 <= score_rd <= 84)

        # 1b. Com sinal OI -> garantido Dor Explícita + bónus explícito +20 pts (capped 100)
        cat_oi, score_oi = classify_lead_pain_maturity(base_lead, [rd_signal, oi_signal])
        self.assertEqual(cat_oi, PAIN_MATURITY_EXPLICIT)
        self.assertEqual(score_oi, min(100, score_rd + 20))

        # 1c. Via flag `is_open_innovation=1` sem sinal explícito -> Pressão Regulatória promovida a Dor Explícita
        reg_lead = {"company_name": "RegOnly Corp", "urgency_level": "Crítica", "website": "https://reg.pt", "contact_name": "Eng. Rui", "size_employees": "500+"}
        cat_reg, score_reg = classify_lead_pain_maturity(reg_lead, [])
        self.assertEqual(cat_reg, PAIN_MATURITY_REGULATORY)
        cat_flag, score_flag = classify_lead_pain_maturity({**reg_lead, "is_open_innovation": 1}, [])
        self.assertEqual(cat_flag, PAIN_MATURITY_EXPLICIT)
        self.assertGreaterEqual(score_flag, 85)
        self.assertEqual(score_flag, max(85, min(100, score_reg + 20)))

        # 1d. Cap estrito em 100 quando já tem Dor Explícita
        esg_signal = {"signal_type": "Relatório ESG / Sustentabilidade", "source_name": "Relatório ESG", "title": "Meta Zero PFAS 2026", "excerpt": "Substituição de fluoropolímeros."}
        cat_cap, score_cap = classify_lead_pain_maturity(base_lead, [esg_signal, rd_signal, oi_signal])
        self.assertEqual(cat_cap, PAIN_MATURITY_EXPLICIT)
        self.assertEqual(score_cap, 100)

    def test_2_rag_context_injection_query_prompt_and_report(self):
        oi_sig = {
            "signal_type": OPEN_INNOVATION_SIGNAL_TYPE,
            "source_name": "EEN Enterprise Europe Network",
            "title": "Bio-based Chitosan Wax Dispersion for PFAS-Free Paperboard",
            "excerpt": "Seeking recyclable waterborne chitosan and carnauba wax grease-resistant barrier for takeaway cellulose board.",
            "source_url": "https://een.ec.europa.eu/challenge/bio-pfas-free-2026",
        }
        ctx = build_open_innovation_rag_context([oi_sig])
        self.assertIsNotNone(ctx)
        self.assertTrue(ctx["active"])
        self.assertIn("DESAFIO PÚBLICO DE INOVAÇÃO ABERTA ATIVO:", ctx["prompt_block"])
        self.assertIn("Bio-based Chitosan Wax Dispersion", ctx["prompt_block"])
        self.assertIn("EEN Enterprise Europe Network", ctx["prompt_block"])

        # Query científica enriquece com o desafio aberto
        queries = _build_domain_queries(
            substrate="Cartão alimentar",
            challenge="Melhorar reciclabilidade",
            directive="PPWR",
            domain="cellulose_paper",
            regime={"sector_key": "sector_1_paper_board", "id": "surface_barrier"},
            open_innovation_context=ctx,
        )
        self.assertTrue(queries.get("open_innovation_injected"))
        self.assertIn("chitosan", queries["en_tokens"].lower())

        # Prompt de síntese LLM contém o bloco explícito DESAFIO PÚBLICO DE INOVAÇÃO ABERTA ATIVO
        prompt = _build_gemini_synthesis_prompt(
            substrate="Cartão alimentar",
            challenge="Barreira a gorduras",
            directive="PPWR",
            cand_pack=[],
            evidence_pack=[],
            open_innovation_context=ctx,
        )
        self.assertIn("DESAFIO PÚBLICO DE INOVAÇÃO ABERTA ATIVO:", prompt)
        self.assertIn(oi_sig["title"], prompt)
        self.assertIn(oi_sig["excerpt"], prompt)

        # Relatório determinístico (sem chamar rede real) inclui open_innovation_context
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "rag_oi.db")
            _create_isolated_schema(db_path)
            mock_papers = [
                {
                    "title": "Chitosan and carnauba wax PFAS-free grease barrier coating on cellulose paperboard",
                    "abstract": "Waterborne chitosan and carnauba wax coatings achieved WVTR 18 g/m2 and Kit 10 grease resistance on cellulose paperboard.",
                    "doi": "10.1000/oi-test-1",
                    "url": "https://doi.org/10.1000/oi-test-1",
                    "year": 2025,
                    "venue": "Carbohydrate Polymers",
                    "source": "OpenAlex",
                    "citations": 42,
                    "peer_reviewed": True,
                    "doi_verified": True,
                    "domain_tag": "chemistry",
                    "concepts": ["chitosan", "carnauba wax", "barrier"],
                },
                {
                    "title": "Recyclable cellulose paperboard hydrophobic coating using chitosan citric acid",
                    "abstract": "Chitosan crosslinked with citric acid and carnauba wax yields contact angle 108° and high oil resistance.",
                    "doi": "10.1000/oi-test-2",
                    "url": "https://doi.org/10.1000/oi-test-2",
                    "year": 2024,
                    "venue": "ACS Sustainable Chemistry",
                    "source": "OpenAlex",
                    "citations": 30,
                    "peer_reviewed": True,
                    "doi_verified": True,
                    "domain_tag": "surface_barrier",
                    "concepts": ["chitosan", "citric acid", "carnauba wax"],
                },
            ]
            empty_search = lambda *a, **kw: ([], {"source": "mock", "status": "ok", "count": 0})
            patches = [
                patch("scientific_engine.synthesizer.GEMINI_API_KEY", ""),
                patch("scientific_engine.synthesizer.OpenAlexConnector.search", side_effect=lambda *a, **kw: (list(mock_papers), {"source": "OpenAlex", "status": "ok", "count": 2})),
                patch("scientific_engine.synthesizer.CrossrefSearchConnector.search", side_effect=empty_search),
                patch("scientific_engine.synthesizer.SemanticScholarConnector.search", side_effect=empty_search),
                patch("scientific_engine.synthesizer.EuropePMCConnector.search", side_effect=empty_search),
                patch("scientific_engine.synthesizer.PubMedConnector.search", side_effect=empty_search),
                patch("scientific_engine.synthesizer.ArxivConnector.search", side_effect=empty_search),
                patch("scientific_engine.synthesizer.NasaNtrsConnector.search", side_effect=empty_search),
                patch("scientific_engine.synthesizer.DigitalCsicConnector.search", side_effect=empty_search),
                patch("scientific_engine.synthesizer.CordisScientificConnector.search", side_effect=empty_search),
                patch("scientific_engine.synthesizer.AramisScientificConnector.search", side_effect=empty_search),
                patch("scientific_engine.synthesizer.EthResearchCollectionConnector.search", side_effect=empty_search),
                patch("scientific_engine.synthesizer.DoraLib4riConnector.search", side_effect=empty_search),
                patch("scientific_engine.synthesizer.InfoscienceEpflConnector.search", side_effect=empty_search),
                patch("scientific_engine.synthesizer.ZenodoConnector.search", side_effect=empty_search),
                patch("scientific_engine.synthesizer.WipoPatentscopeConnector.search", side_effect=empty_search),
                patch("scientific_engine.synthesizer.SwissregPatentConnector.search", side_effect=empty_search),
                patch("scientific_engine.synthesizer.RcaapConnector.search", side_effect=empty_search),
                patch("scientific_engine.synthesizer.FraunhoferPublicaConnector.search", side_effect=empty_search),
                patch("scientific_engine.synthesizer.CoreApiConnector.search", side_effect=empty_search),
                patch("scientific_engine.synthesizer.UsptoPatentsViewConnector.search", side_effect=empty_search),
                patch("scientific_engine.synthesizer.PubChemConnector.lookup_compound", return_value=None),
                patch("scientific_engine.synthesizer.NistWebbookConnector.lookup_batch", return_value=({}, {"source": "NIST", "status": "ok", "count": 0})),
                patch("scientific_engine.synthesizer.EchaRegulatoryConnector.screen_substances", return_value=({"blocked_substances": [], "results": {}}, {"source": "ECHA", "status": "ok", "count": 0})),
                patch("scientific_engine.synthesizer.EfsaOpenFoodToxConnector.screen_substances", return_value=({"blocked_substances": [], "results": {}, "food_contact_compliant_count": 0}, {"source": "EFSA", "status": "ok", "count": 0})),
                patch("scientific_engine.synthesizer.CameoClpReactivityConnector.validate_formulation_compatibility", return_value=({"incompatibilities_count": 0, "incompatibilities": [], "profiles": {}}, {"source": "CAMEO", "status": "ok", "count": 0})),
                patch("scientific_engine.synthesizer.save_feasibility_report", return_value=None),
            ]
            with ExitStack() as stack:
                for p in patches:
                    stack.enter_context(p)
                rep = analyze_feasibility(
                    substrate="Cartão alimentar celulósico",
                    challenge="Barreira a gorduras sem PFAS",
                    directive="PPWR",
                    company_name="EcoBoard PT",
                    sector="Papel & Cartão",
                    lead_signals=[oi_sig],
                )
            self.assertIsNotNone(rep.get("open_innovation_context"))
            self.assertEqual(rep["open_innovation_context"]["title"], oi_sig["title"])
            self.assertIn("DESAFIO PÚBLICO DE INOVAÇÃO ABERTA ATIVO", rep["executive_summary"])

    def test_3_multilingual_proposals_open_innovation_and_ch_de_unlock(self):
        challenge_obj = {
            "title": "PFAS-Free Barrier Packaging Challenge 2026",
            "source_name": "Swiss Packaging Open Innovation Hub",
            "source_url": "https://ch-pack.ch/challenges/pfas-free-2026",
            "excerpt": "Looking for drop-in waterborne bio-barrier formulations for recyclable folding cartons.",
        }
        cpq_pt = calculate_retainer_cpq(country="PT", bench_hours=80, technician_hours=60, consumables_cost=4500.0, first_contact_no_price=True)
        cpq_es = calculate_retainer_cpq(country="ES", bench_hours=80, technician_hours=60, consumables_cost=4500.0, first_contact_no_price=True)
        cpq_ch = calculate_retainer_cpq(country="CH", bench_hours=80, technician_hours=60, consumables_cost=4500.0, first_contact_no_price=True)
        cpq_de = calculate_retainer_cpq(country="DE", bench_hours=80, technician_hours=60, consumables_cost=4500.0, first_contact_no_price=True)

        # PT
        prop_pt = generate_multilingual_proposal_content(
            language="PT", country="PT", company_name="CartonPT", sector="Papel & Cartão",
            directive="PPWR", substrate="Cartão alimentar", challenge="Barreira PFAS-free",
            report_data=None, retainer_res=cpq_pt, use_llm_translation=False,
            is_open_innovation=True, open_innovation_challenge=challenge_obj,
        )
        self.assertEqual(prop_pt["proposal_mode"], "open_innovation_response")
        self.assertIn("Resposta ao Desafio de Inovação Aberta: PFAS-Free Barrier Packaging Challenge 2026", prop_pt["commercial_outreach_narrative"])
        self.assertTrue(prop_pt["direct_contact_unlocked"])

        # ES
        prop_es = generate_multilingual_proposal_content(
            language="ES", country="ES", company_name="EnvasesES", sector="Papel & Cartão",
            directive="PPWR", substrate="Cartão alimentar", challenge="Barrera PFAS-free",
            report_data=None, retainer_res=cpq_es, use_llm_translation=False,
            is_open_innovation=True, open_innovation_challenge=challenge_obj,
        )
        self.assertIn("Respuesta al Reto de Innovación Abierta: PFAS-Free Barrier Packaging Challenge 2026", prop_es["commercial_outreach_narrative"])

        # EN + CH (desbloqueio explícito UWG Art. 3(1)(o))
        prop_ch = generate_multilingual_proposal_content(
            language="EN", country="CH", company_name="HelvetiaPack AG", sector="Papel & Cartão",
            directive="PPWR", substrate="Food Paperboard", challenge="PFAS-free barrier",
            report_data=None, retainer_res=cpq_ch, use_llm_translation=False,
            is_open_innovation=True, open_innovation_challenge=challenge_obj,
        )
        self.assertIn("Response to Open Innovation Challenge: PFAS-Free Barrier Packaging Challenge 2026", prop_ch["commercial_outreach_narrative"])
        self.assertTrue(prop_ch["legal_compliance_localized"]["direct_challenge_response_unlocked"])
        self.assertTrue(prop_ch["legal_compliance_localized"]["cold_email_allowed"])
        self.assertIn("UWG Art. 3(1)(o)", prop_ch["proposal_document_text"])

        # EN + DE (desbloqueio explícito UWG §7)
        prop_de = generate_multilingual_proposal_content(
            language="EN", country="DE", company_name="KartonWerk GmbH", sector="Papel & Cartão",
            directive="PPWR", substrate="Food Paperboard", challenge="PFAS-free barrier",
            report_data=None, retainer_res=cpq_de, use_llm_translation=False,
            is_open_innovation=True, open_innovation_challenge=challenge_obj,
        )
        self.assertTrue(prop_de["legal_compliance_localized"]["direct_challenge_response_unlocked"])
        self.assertIn("UWG §7", prop_de["proposal_document_text"])

        # Contraste: DE sem Open Innovation mantém restrição UWG §7
        comp_de_cold = get_localized_compliance_notice("DE", "EN", is_open_innovation=False)
        self.assertFalse(comp_de_cold.get("direct_challenge_response_unlocked", False))

    def test_4_hybrid_clusters_api_bigin_and_xlsx_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "hybrid_oi_test.db")
            prev_pg = os.environ.get("DATABASE_URL")
            os.environ["DATABASE_URL"] = ""
            try:
                _create_isolated_schema(db_path)

                conn = get_db_connection(db_path)
                # Auto-migração idempotente via PRAGMA table_info em SQLite
                self.assertTrue(ensure_open_innovation_schema(conn))
                c = conn.cursor()

                # Cluster A (Papel & Cartão — 3 empresas: 1 CH Open Innovation + 1 PT padrão + 1 DE padrão)
                # Cluster B (Embalagens & Plásticos — 4 empresas SEM Open Innovation, maior em volume)
                # Objetivo: provar que:
                #   1. CH Open Innovation fica NO MESMO cluster que PT e DE (unidade técnica mantida)
                #   2. Cluster A (com open_innovation_count=1) sobe para 1.º lugar acima do Cluster B (4 empresas, 0 OI)
                #   3. CH Open Innovation fica no TOPO da tabela de membros E é eleita Lead-Âncora sugerida
                #   4. Batch proposals bifurca: CH OI desbloqueada em modo Resposta a Desafio; PT/DE padrão (DE cold email bloqueado)
                #   5. Bigin payload inclui Is_Open_Innovation e Open_Innovation_Challenge
                #   6. API /api/leads, /api/leads/<id>, /api/leads?open_innovation=1, /api/leads/stats e XLSX export funcionam
                paper_leads = [
                    ("CartonPack PT, S.A.", "PT", "Papel & Cartão", "PPWR", "Cartão alimentar", "Barreira biopolimérica PFAS-free em cartão repulpável", 30000.0, 92, 0, "I&D Ativo / Histórico"),
                    ("PapierBarriere GmbH", "DE", "Papel & Cartão", "PPWR", "Cartão alimentar", "Barreira biopolimérica PFAS-free em cartão repulpável", 34000.0, 88, 0, "Pressão Regulatória"),
                    ("AlpenKarton AG", "CH", "Papel & Cartão", "PPWR", "Cartão alimentar", "Barreira biopolimérica PFAS-free em cartão repulpável", 46500.0, 99, 1, "Dor Explícita"),
                ]
                plastic_leads = [
                    (f"PolyPack {i} S.A.", "PT", "Embalagens & Plásticos", "PPWR", "rPET / HDPE", "Compatibilização PCR e reciclabilidade monomaterial", 35000.0, 85 - i, 0, "Pressão Regulatória")
                    for i in range(1, 5)
                ]

                paper_rep = {
                    "feasibility_status": "VIABLE_CANDIDATES",
                    "candidate_solutions": [
                        {
                            "title": "Revestimento Barreira Biopolimérica PFAS-Free (Quitosano + Cera de Carnaúba)",
                            "technical_rationale": "Dispersão aquosa biopolimérica para barreira a gorduras em cartão repulpável.",
                            "chemical_formulation": {"active_compounds": [{"name": "Quitosano"}, {"name": "Cera de Carnaúba"}]},
                            "mechanical_tests": [{"standard": "TAPPI T 559", "name": "Kit Test"}],
                        }
                    ],
                }
                plastic_rep = {
                    "feasibility_status": "VIABLE_CANDIDATES",
                    "candidate_solutions": [
                        {
                            "title": "Compatibilização reativa de rPET/HDPE com extensor GMA",
                            "technical_rationale": "Compatibilização polimérica monomaterial para reciclado PCR.",
                            "chemical_formulation": {"active_compounds": [{"name": "GMA"}, {"name": "PE-g-MAH"}]},
                            "mechanical_tests": [{"standard": "ASTM D638", "name": "Tração"}],
                        }
                    ],
                }

                alpen_id = None
                for nm, ctry, sec, direc, sub, chal, bud, sc, is_oi, dor in paper_leads + plastic_leads:
                    c.execute(
                        """
                        INSERT INTO leads (
                            company_name, country, sector, primary_directive, substrate_material,
                            technical_challenge, target_trl, estimated_budget, lead_score,
                            tipo_dor_lead, is_open_innovation, status, contact_name, contact_email,
                            website, scientist_approved, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, 'TRL 4-6', ?, ?, ?, ?, 'Novo', 'Dr. I&D', 'id@empresa.eu', 'https://empresa.eu', 1, '2026-11-28', '2026-11-28')
                        """,
                        (nm, ctry, sec, direc, sub, chal, bud, sc, dor, is_oi),
                    )
                    lid = c.lastrowid
                    rep = paper_rep if sec == "Papel & Cartão" else plastic_rep
                    c.execute(
                        "INSERT INTO feasibility_reports (lead_id, problem_hash, feasibility_status, top_probability, report_json, created_at) VALUES (?, ?, 'VIABLE_CANDIDATES', 89.0, ?, '2026-11-28')",
                        (lid, f"h_{lid}", json.dumps(rep)),
                    )
                    if nm == "AlpenKarton AG":
                        alpen_id = lid
                        c.execute(
                            """
                            INSERT INTO lead_signals (lead_id, signal_type, source_name, title, excerpt, source_url, detected_at)
                            VALUES (?, ?, ?, ?, ?, ?, '2026-11-28T09:00:00Z')
                            """,
                            (
                                lid,
                                OPEN_INNOVATION_SIGNAL_TYPE,
                                "Swiss Open Innovation Portal",
                                "Zero-PFAS Grease Barrier for Swiss Food Cartons",
                                "Open call for bio-based waterborne barrier coatings on recyclable food-grade cartonboard.",
                                "https://alpenkarton.ch/open-innovation/zero-pfas-barrier",
                            ),
                        )
                conn.commit()
                conn.close()

                # 4a. Rebuild clusters -> 2 clusters (Papel híbrido com 3 empresas; Plásticos com 4)
                rb = rebuild_solution_clusters(similarity_threshold=80.0, db_path=db_path)
                self.assertEqual(rb["clusters_created"], 2)
                self.assertEqual(rb["total_correlated_items"], 7)

                lst = list_solution_clusters(db_path=db_path)
                self.assertEqual(len(lst["clusters"]), 2)
                # Cluster híbrido (3 empresas, 1 OI) vence na ordenação sobre cluster maior (4 empresas, 0 OI)!
                top_cluster = lst["clusters"][0]
                self.assertEqual(top_cluster["open_innovation_count"], 1)
                self.assertEqual(top_cluster["member_count"], 3)
                self.assertEqual(top_cluster["anchor_lead_id"], alpen_id)
                self.assertEqual(top_cluster["anchor_company_name"], "AlpenKarton AG")

                # 4b. Detalhe do cluster híbrido: unidade técnica mantida + AlpenKarton no topo + CH desbloqueada
                detail = get_solution_cluster_detail(top_cluster["id"], db_path=db_path)
                self.assertTrue(detail["is_hybrid_cluster"])
                self.assertEqual(detail["open_innovation_count"], 1)
                self.assertEqual(set(detail["countries"].keys()), {"PT", "DE", "CH"})
                self.assertEqual(detail["members"][0]["company_name"], "AlpenKarton AG")
                self.assertTrue(detail["members"][0]["is_open_innovation"])
                self.assertTrue(detail["members"][0]["is_anchor"])
                self.assertTrue(detail["members"][0]["eprivacy"]["cold_email_allowed"])
                self.assertTrue(detail["members"][0]["eprivacy"]["open_innovation_direct_unlocked"])

                # 4c. Bifurcação nas propostas em lote num cluster misto
                batch = generate_cluster_batch_proposals(top_cluster["id"], first_contact_no_price=True, db_path=db_path)
                self.assertTrue(batch["hybrid_mode"])
                self.assertEqual(batch["open_innovation_proposals_count"], 1)
                self.assertEqual(batch["standard_proposals_count"], 2)
                # Apenas DE (sem OI) bloqueada em cold email; CH (com OI) desbloqueada!
                self.assertEqual(batch["cold_email_blocked_count"], 1)
                by_comp = {p["company_name"]: p for p in batch["proposals"]}
                self.assertEqual(by_comp["AlpenKarton AG"]["proposal_mode"], "open_innovation_response")
                self.assertIn("Response to Open Innovation Challenge: Zero-PFAS Grease Barrier", by_comp["AlpenKarton AG"]["outreach_narrative"])
                self.assertTrue(by_comp["AlpenKarton AG"]["eprivacy"]["cold_email_allowed"])
                self.assertEqual(by_comp["CartonPack PT, S.A."]["proposal_mode"], "standard_outreach")
                self.assertEqual(by_comp["PapierBarriere GmbH"]["proposal_mode"], "standard_outreach")
                self.assertFalse(by_comp["PapierBarriere GmbH"]["eprivacy"]["cold_email_allowed"])

                # 4d. Zoho Bigin Deals Export com Is_Open_Innovation & Open_Innovation_Challenge
                bigin = build_zoho_bigin_deals_payload(cluster_id=top_cluster["id"], db_path=db_path)
                deals_by_acc = {d["Account_Name"]: d for d in bigin["data"]}
                self.assertTrue(deals_by_acc["AlpenKarton AG"]["Is_Open_Innovation"])
                self.assertIn("Zero-PFAS Grease Barrier", deals_by_acc["AlpenKarton AG"]["Open_Innovation_Challenge"])
                self.assertIn("https://alpenkarton.ch/open-innovation/zero-pfas-barrier", deals_by_acc["AlpenKarton AG"]["Open_Innovation_Challenge"])
                self.assertFalse(deals_by_acc["CartonPack PT, S.A."]["Is_Open_Innovation"])
                self.assertEqual(deals_by_acc["CartonPack PT, S.A."]["Open_Innovation_Challenge"], "")

                # 4e. Endpoints HTTP (/api/leads, /api/leads?open_innovation=1, /api/leads/<id>, /api/leads/stats) + analytics
                with patch.object(server, "DB_PATH", db_path):
                    httpd, port = _start_ephemeral_server()
                    try:
                        st_all, leads_all = _http_get_json(f"http://127.0.0.1:{port}/api/leads")
                        self.assertEqual(st_all, 200)
                        self.assertEqual(len(leads_all), 7)
                        self.assertEqual(leads_all[0]["company_name"], "AlpenKarton AG")
                        self.assertIs(leads_all[0]["is_open_innovation"], True)
                        self.assertEqual(
                            leads_all[0]["open_innovation_challenge"]["title"],
                            "Zero-PFAS Grease Barrier for Swiss Food Cartons",
                        )

                        st_oi, leads_oi = _http_get_json(f"http://127.0.0.1:{port}/api/leads?open_innovation=1")
                        self.assertEqual(st_oi, 200)
                        self.assertEqual(len(leads_oi), 1)
                        self.assertEqual(leads_oi[0]["company_name"], "AlpenKarton AG")

                        st_one, lead_one = _http_get_json(f"http://127.0.0.1:{port}/api/leads/{alpen_id}")
                        self.assertEqual(st_one, 200)
                        self.assertIs(lead_one["is_open_innovation"], True)
                        self.assertEqual(
                            lead_one["open_innovation_challenge"]["source_url"],
                            "https://alpenkarton.ch/open-innovation/zero-pfas-barrier",
                        )

                        st_stats, stats_payload = _http_get_json(f"http://127.0.0.1:{port}/api/leads/stats")
                        self.assertEqual(st_stats, 200)
                        self.assertEqual(stats_payload["open_innovation_count"], 1)

                        # 4f. XLSX Export inclui colunas Inovação Aberta & Desafio Inovação Aberta
                        xlsx_bytes = export_leads_xlsx_bytes(leads_all, db_path=db_path)
                        wb = load_workbook(io.BytesIO(xlsx_bytes))
                        ws = wb["Leads (Pipeline Completo)"]
                        headers = [ws.cell(1, col).value for col in range(1, ws.max_column + 1)]
                        self.assertIn("Inovação Aberta", headers)
                        self.assertIn("Desafio Inovação Aberta", headers)
                        oi_col = headers.index("Inovação Aberta") + 1
                        ch_col = headers.index("Desafio Inovação Aberta") + 1
                        emp_col = headers.index("Empresa") + 1
                        row_map = {ws.cell(r, emp_col).value: (ws.cell(r, oi_col).value, ws.cell(r, ch_col).value) for r in range(2, ws.max_row + 1)}
                        self.assertEqual(row_map["AlpenKarton AG"][0], "Sim")
                        self.assertIn("Zero-PFAS Grease Barrier", row_map["AlpenKarton AG"][1])
                        self.assertIn("https://alpenkarton.ch/open-innovation/zero-pfas-barrier", row_map["AlpenKarton AG"][1])
                        self.assertEqual(row_map["CartonPack PT, S.A."][0], "Não")
                    finally:
                        httpd.shutdown()
                        httpd.server_close()

                overview = get_executive_dashboard_overview(db_path=db_path)
                self.assertEqual(overview["pipeline_overview"]["open_innovation_count"], 1)
            finally:
                if prev_pg is not None:
                    os.environ["DATABASE_URL"] = prev_pg
                else:
                    os.environ.pop("DATABASE_URL", None)


if __name__ == "__main__":
    unittest.main(verbosity=2)
