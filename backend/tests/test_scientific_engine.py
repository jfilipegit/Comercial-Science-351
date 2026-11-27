"""Testes de verificação do Motor Científico Multi-Fonte (Química + Mecânica + Anti-Alucinação)."""
import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from urllib import request as urlrequest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
BACKEND = os.path.join(ROOT, "backend")
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)

import server as srv_mod
from scientific_engine.cache import (
    init_scientific_tables,
    purge_contaminated_rag_cache,
    save_feasibility_report,
    set_cached,
)
from scientific_engine.knowledge_guardrails import (
    SECTOR_REGIMES,
    check_regulatory_conflicts,
    check_thermal_compatibility,
    classify_validation_regime,
    detect_physical_contradictions,
    identify_substrate_domain,
    validate_synthesis_coherence,
)
from scientific_engine.cost_estimator import evaluate_candidate_cost
from scientific_engine.gemini_router import (
    _MODEL_COOLDOWN_UNTIL,
    _is_eligible_lightweight_model,
    _rank_lightweight_model,
    call_best_lightweight_gemini,
    discover_lightweight_models,
)
from scientific_engine.synthesizer import (
    _build_cooccurrence_clusters,
    _build_domain_queries,
    _build_project_tracks,
    _evaluate_ghs_and_polarity,
    _extract_quantitative_metrics,
    _filter_chemicals_by_sector,
    _filter_papers_by_sector,
    _sanitize_and_regenerate_report,
    _select_relevant_tests,
    analyze_feasibility,
)


class TestScientificEngine(unittest.TestCase):
    def test_domain_detection_no_ppwr_hijack(self):
        self.assertNotEqual(identify_substrate_domain("algodão tingimento natural PPWR"), "rpet_polyolefin")
        self.assertEqual(identify_substrate_domain("algodão tingimento natural"), "functional_textiles")
        self.assertNotEqual(identify_substrate_domain("cerâmica refractária industrial PPWR"), "rpet_polyolefin")
        self.assertEqual(identify_substrate_domain("cerâmica refractária industrial PPWR"), "generic")

    def test_validation_regime_disables_unnecessary_mechanics(self):
        reg_cos = classify_validation_regime(
            "Emulsão cosmética e detergente líquido concentrado",
            "Substituição de microplásticos e conservantes MIT/BIT por modificadores reológicos biodegradáveis",
            "cosmetics_detergents",
        )
        self.assertFalse(reg_cos["requires_mechanics"])
        self.assertEqual(reg_cos["id"], "chemical_analytical_bio")

        reg_shoe = classify_validation_regime(
            "Solas de borracha vulcanizada e TPU para calçado",
            "Reforço com sílica e adesivo aquoso resistente a abrasão DIN",
            "footwear_rubber",
        )
        self.assertTrue(reg_shoe["requires_mechanics"])
        self.assertEqual(reg_shoe["id"], "structural_mechanical")

    def test_regrettable_substitution_blocked_and_clean_terms_allowed(self):
        # Substituir BPA por BPS deve ser detetado e bloqueado
        v_bpa = check_regulatory_conflicts(
            "Revestimento baseado em BPS e BADGE",
            "ESPR verniz interno BPA-NI folha-de-flandres",
        )
        self.assertTrue(len(v_bpa) > 0, "Deve bloquear BPS/BADGE em desafio BPA-NI")

        # 'BPA-NI' e 'Livre de COVs e MIT/BIT' não devem dar falso positivo
        self.assertEqual(
            check_regulatory_conflicts("Verniz Interno BPA-NI Poliéster-Acrílico", "ESPR verniz interno BPA-NI"),
            [],
        )
        self.assertEqual(
            check_regulatory_conflicts("Preservação Livre de COVs e MIT/BIT com ZnO", "REACH tinta aquosa sem MIT/BIT"),
            [],
        )

        # PFAS numa formulação PFAS-free deve ser bloqueado (mas "PFAS-free" não deve dar falso positivo)
        v_pfas = check_regulatory_conflicts("Aplicar dispersão com PTFE e PFOA", "PPWR contacto alimentar PFAS-free")
        self.assertTrue(len(v_pfas) > 0, "Deve bloquear PTFE/PFOA em desafio PFAS-free")

        v_clean = check_regulatory_conflicts("Dispersão PFAS-free com quitosano", "PPWR contacto alimentar PFAS-free")
        self.assertEqual(v_clean, [], "Menção 'PFAS-free' não pode disparar falso positivo")

    def test_distinct_queries_produce_distinct_results_and_adaptive_tests(self):
        rep_cos = analyze_feasibility(
            substrate="Detergente líquido e emulsão cosmética",
            challenge="Substituição de espessantes acrílicos e conservantes por tensioativos biodegradáveis sem microplásticos",
            directive="REACH",
            company_name="Teste Cosmética",
        )
        self.assertEqual(rep_cos["feasibility_status"], "VIABLE_CANDIDATES")
        self.assertFalse(rep_cos["validation_regime"]["requires_mechanics"])
        top_cos = rep_cos["candidate_solutions"][0]
        test_names = " ".join(t["name"] for t in top_cos["mechanical_synergy"]["recommended_astm_iso_tests"]).lower()
        self.assertNotIn("tração", test_names)
        self.assertNotIn("izod", test_names)

        rep_bpa = analyze_feasibility(
            substrate="Folha-de-flandres e alumínio para latas",
            challenge="Desenvolvimento de verniz interno BPA-NI resistente à corrosão e estampagem",
            directive="ESPR",
            company_name="Teste Colep",
        )
        self.assertEqual(rep_bpa["feasibility_status"], "VIABLE_CANDIDATES")
        self.assertNotEqual(rep_cos["domain_detected"], rep_bpa["domain_detected"])
        self.assertNotEqual(
            rep_cos["candidate_solutions"][0]["id"],
            rep_bpa["candidate_solutions"][0]["id"],
        )

    def test_thermal_incompatibility_flagged(self):
        ok, warnings = check_thermal_compatibility(["citric acid"], "rpet_polyolefin")
        self.assertFalse(ok, "Ácido cítrico (T_deg ~175°C) não deve ser considerado seguro em extrusão rPET (210-280°C)")
        self.assertTrue(len(warnings) > 0)

    def test_impossible_problem_returns_no_viable_solution(self):
        contradictions = detect_physical_contradictions(
            "Polímero puro 100% solúvel em água a 20 °C com alta barreira ao vapor de água WVTR < 0.1 sem revestimento"
        )
        self.assertTrue(len(contradictions) >= 1)

        report = analyze_feasibility(
            substrate="Polímero puro 100% solúvel em água a 20 °C",
            challenge="Garantir alta barreira ao vapor de água (WVTR < 0.1) sem revestimento mantendo dissolução instantânea em água fria e estabilidade a 650 °C",
            directive="PPWR",
        )
        self.assertEqual(report["feasibility_status"], "NO_VIABLE_SOLUTION")
        self.assertEqual(report["candidate_solutions"], [])
        self.assertTrue(len(report["gap_analysis"]) > 0)
        diag = report.get("diagnostic_explanation")
        self.assertIsNotNone(diag)
        self.assertTrue(len(diag["why_no_mixture_viable"]) > 40)
        self.assertTrue(len(diag["why_diagnostic_tests_suggested"]) > 40)
        self.assertTrue(len(diag["diagnostic_tests"]) >= 2)

    def test_real_multi_source_viable_problem(self):
        report = analyze_feasibility(
            substrate="Fibras celulósicas virgens / papel e cartão",
            challenge="Desenvolvimento de barreiras hidrofóbicas e lipofóbicas isentas de flúor (PFAS-free) para contacto alimentar mantendo resistência ao rasgo",
            directive="PPWR",
            company_name="Teste Navigator Paper",
        )
        self.assertEqual(report["feasibility_status"], "VIABLE_CANDIDATES")
        candidates = report["candidate_solutions"]
        self.assertTrue(len(candidates) >= 1)
        for cand in candidates:
            rat = cand.get("scientific_rationale")
            self.assertIsNotNone(rat)
            self.assertTrue(len(rat["why_this_mixture"]) > 40)
            self.assertTrue(len(rat["why_these_tests"]) > 40)
            ce = cand.get("cost_evaluation")
            self.assertIsNotNone(ce)
            self.assertIn(ce["overall_cost_tier"], [1, 2, 3, 4, 5])
            self.assertTrue(len(ce["components_breakdown"]) >= 1)
        top = candidates[0]
        self.assertGreaterEqual(top["solution_probability"], 45.0)
        self.assertLessEqual(top["solution_probability"], 100.0)
        self.assertTrue(len(top["mechanical_synergy"]["recommended_astm_iso_tests"]) >= 2)
        self.assertTrue(len(top["supporting_references"]) >= 2)
        verified_refs = [r for r in top["supporting_references"] if r.get("doi_verified")]
        self.assertTrue(len(verified_refs) >= 1, "Pelo menos 1 DOI deve estar verificado via Crossref/NTRS")
        audit_sources = {s["source"] for s in report.get("sources_audit", [])}
        self.assertIn("Europe PMC Full-Text OA (Métodos/Resultados)", audit_sources)
        self.assertIn("Semantic Scholar Citations Graph (Snowball)", audit_sources)
        self.assertIn("PubChem (Identidade + Polaridade XLogP + GHS)", audit_sources)

    def test_cooccurrence_ghs_and_quantitative_extraction(self):
        fake_papers = [
            {
                "doi": "10.1000/p1",
                "title": "Chitosan and carnauba wax barrier film for paper",
                "abstract": "Formulated 3.5 wt% chitosan with carnauba wax achieving WVTR 8.2 g/m2 and drying at 90 °C.",
                "relevance": 0.9,
                "citations": 25,
                "concepts": ["Chitosan", "Carnauba wax"],
            },
            {
                "doi": "10.1000/p2",
                "title": "Biodegradable chitosan carnauba wax coating",
                "abstract": "Tenile strength 42 MPa and poor water vapor barrier at high humidity unless crosslinked.",
                "relevance": 0.85,
                "citations": 18,
                "concepts": ["Chitosan"],
            },
            {
                "doi": "10.1000/p3",
                "title": "Standalone silica sol gel study",
                "abstract": "Silicon dioxide coating tested alone.",
                "relevance": 0.7,
                "citations": 5,
                "concepts": [],
            },
        ]
        ranked = [
            ("chitosan", [fake_papers[0], fake_papers[1]]),
            ("carnauba wax", [fake_papers[0], fake_papers[1]]),
            ("silicon dioxide", [fake_papers[2]]),
        ]
        clusters = _build_cooccurrence_clusters(ranked, fake_papers)
        self.assertTrue(len(clusters) >= 1)
        agents0, _, true_cooc = clusters[0]
        self.assertTrue(true_cooc)
        self.assertEqual(set(agents0), {"chitosan", "carnauba wax"})

        q_metrics = _extract_quantitative_metrics(fake_papers)
        self.assertTrue(any("wt%" in m.lower() or "wvtr" in m.lower() or "mpa" in m.lower() for m in q_metrics))

        cmr_map = {
            "toxic_agent": {
                "found": True,
                "xlogp": 2.1,
                "ghs": {"signal": "Danger", "h_codes": ["H350", "H315"], "severe_cmr": True, "high_tox_env": False},
            }
        }
        blocks, _, _, _ = _evaluate_ghs_and_polarity(["toxic_agent"], "cellulose_paper", cmr_map, "PPWR contacto alimentar")
        self.assertTrue(len(blocks) == 1, "Deve bloquear agente CMR em contexto alimentar/PPWR")

    def test_cost_evaluation_components_and_tests(self):
        # 1. Formulação conhecida estrutural (rPET) com ensaios mecânicos
        ce_rpet = evaluate_candidate_cost(
            agents=["epoxidized soybean oil", "maleic anhydride"],
            agent_display_names={"epoxidized soybean oil": "ESBO", "maleic anhydride": "PE-g-MAH"},
            domain="rpet_polyolefin",
            regime={"id": "structural_mechanical", "requires_mechanics": True},
            selected_tests=[
                {"standard": "ASTM D638 / ISO 527", "name": "Tração Uniaxial", "purpose": "Módulo"},
                {"standard": "ASTM D256 / ISO 180", "name": "Impacto Izod", "purpose": "Tenacidade"},
            ],
        )
        self.assertIn(ce_rpet["overall_cost_tier"], [1, 2, 3])
        self.assertTrue(ce_rpet["unit_cost"]["exact_cost_available"])
        self.assertIn("€/kg", ce_rpet["unit_cost"]["unit_short"])
        self.assertTrue(ce_rpet["testing_cost"]["has_mechanical_tests"])
        self.assertEqual(ce_rpet["testing_cost"]["mechanical_tests_count"], 2)
        self.assertGreater(ce_rpet["testing_cost"]["mechanical_range_eur"][0], 0)

        # 2. Formulação analítica/bio sem ensaios mecânicos estruturais
        ce_cos = evaluate_candidate_cost(
            agents=["alkyl polyglucoside", "xanthan gum"],
            agent_display_names={"alkyl polyglucoside": "APG", "xanthan gum": "Goma Xantana"},
            domain="cosmetics_detergents",
            regime={"id": "chemical_analytical_bio", "requires_mechanics": False},
            selected_tests=[
                {"standard": "ASTM D4287", "name": "Viscosidade", "purpose": "Reologia"},
                {"standard": "OECD 301B", "name": "Biodegradabilidade", "purpose": "REACH"},
            ],
        )
        self.assertFalse(ce_cos["testing_cost"]["has_mechanical_tests"])
        self.assertEqual(ce_cos["testing_cost"]["mechanical_range_eur"], [0, 0])
        self.assertGreater(ce_cos["testing_cost"]["other_validation_range_eur"][0], 0)
        self.assertIn("€/L", ce_cos["unit_cost"]["unit_short"])

        # 3. Compostos exóticos/desconhecidos -> intervalo numérico estimado (nunca texto 'Patamar X/5')
        ce_unk = evaluate_candidate_cost(
            agents=["exotic_nanopeptide_xyz", "novel_biocapsule_abc"],
            agent_display_names={"exotic_nanopeptide_xyz": "Nanopeptídeo", "novel_biocapsule_abc": "Biocápsula"},
            domain="cellulose_paper",
            regime={"id": "surface_barrier", "requires_mechanics": False},
            selected_tests=[{"standard": "ASTM F1249", "name": "WVTR", "purpose": "Barreira"}],
        )
        self.assertFalse(ce_unk["unit_cost"]["exact_cost_available"])
        self.assertGreaterEqual(ce_unk["overall_cost_tier"], 3)
        self.assertLessEqual(ce_unk["overall_cost_tier"], 5)
        self.assertNotIn("Patamar", ce_unk["unit_cost"]["display_text"])
        self.assertIn("€/m²", ce_unk["unit_cost"]["display_text"])

    def test_chemical_stopword_blacklist_and_automotive_sector_regime(self):
        from scientific_engine.knowledge_guardrails import is_banned_chemical_name
        from scientific_engine.synthesizer import _discover_open_chemicals

        for bad in (
            "The Oil", "And Oil", "From Oil", "In Oil", "With Oil",
            "And Cellulose", "Using Cellulose", "From Cellulose",
            "Amino Acid", "Fatty Acid", "Ultimate Tensile Strength",
        ):
            self.assertTrue(is_banned_chemical_name(bad), f"Devia bloquear '{bad}'")
        self.assertFalse(is_banned_chemical_name("chitosan"))
        self.assertFalse(is_banned_chemical_name("epoxidized soybean oil"))

        fake_papers = [
            {
                "title": "The oil and cellulose extraction using cellulose in oil",
                "abstract": "From oil with oil amino acid and fatty acid ultimate tensile strength.",
                "concepts": ["Ultimate Tensile Strength", "Fatty acid", "Amino acid", "Chitosan"],
            },
            {
                "title": "From cellulose and oil bio-resin",
                "abstract": "The oil from cellulose with oil fatty acid amino acid.",
                "concepts": ["Fatty acid", "Chitosan"],
            },
        ]
        discovered = _discover_open_chemicals(fake_papers, "polímero", set())
        for d in discovered:
            self.assertFalse(is_banned_chemical_name(d), f"Stopword vazou: {d}")

        # Setor automóvel (Polímeros & Compósitos Automóvel + VDA 278)
        reg_auto = classify_validation_regime(
            substrate="Compósitos PP/PA reciclados para interior automóvel",
            challenge="Cumprimento ELV e redução de emissões VOC/fogging",
            cae="22292",
            sector="Polímeros & Compósitos Automóvel",
            company_name="Microplásticos, S.A.",
        )
        self.assertEqual(reg_auto["sector_key"], "sector_9_automotive_polymers")
        self.assertEqual(reg_auto["sector_name"], "Polímeros & Compósitos Automóvel")
        std_str = " ".join(t["standard"] for t in reg_auto["mandatory_tests"])
        self.assertIn("VDA 278", std_str)

    def test_dynamic_gemini_router_ranking_and_cooldown(self):
        from unittest.mock import MagicMock, patch

        self.assertTrue(_is_eligible_lightweight_model("gemini-4-hydrogen", ["generateContent"]))
        self.assertTrue(_is_eligible_lightweight_model("gemini-3.5-flash-lite", ["generateContent"]))
        self.assertFalse(_is_eligible_lightweight_model("gemini-2.5-flash-image", ["generateContent"]))
        self.assertFalse(_is_eligible_lightweight_model("gemini-3.1-pro-preview", ["generateContent"]))
        self.assertFalse(_is_eligible_lightweight_model("gemini-3.8-flash-tts", ["generateContent"]))

        sample_models = [
            "gemini-2.5-flash-lite",
            "gemini-3.1-flash-lite",
            "gemini-3.5-flash-lite",
            "gemini-3.8-flash",
            "gemini-4-hydrogen",
        ]
        ordered = sorted(sample_models, key=_rank_lightweight_model, reverse=True)
        self.assertEqual(ordered[0], "gemini-4-hydrogen")
        self.assertEqual(ordered[1], "gemini-3.8-flash")
        self.assertGreater(_rank_lightweight_model("gemini-3.5-flash-lite"), _rank_lightweight_model("gemini-3.1-flash-lite"))

        # Testar circuit breaker perante HTTP 503 em gemini-4-hydrogen -> comutação automática
        _MODEL_COOLDOWN_UNTIL.clear()
        called_urls = []

        def fake_post(url, **kwargs):
            called_urls.append(url)
            resp = MagicMock()
            if "gemini-4-hydrogen" in url:
                resp.status_code = 503
                resp.text = "high demand"
            else:
                resp.status_code = 200
                resp.json.return_value = {"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]}
            return resp

        with patch("scientific_engine.gemini_router.discover_lightweight_models", return_value=["gemini-4-hydrogen", "gemini-3.8-flash"]), \
             patch("scientific_engine.gemini_router.GEMINI_API_KEY", "dummy-key"), \
             patch("scientific_engine.gemini_router.GEMINI_MODEL", "auto"), \
             patch("scientific_engine.gemini_router.requests.post", side_effect=fake_post):
            txt1, used1 = call_best_lightweight_gemini("ping", max_attempts=3)
            self.assertEqual(used1, "gemini-3.8-flash")
            self.assertEqual(txt1, '{"ok": true}')
            self.assertIn("gemini-4-hydrogen", _MODEL_COOLDOWN_UNTIL)

            # Na 2.ª chamada, gemini-4-hydrogen está em cooldown e deve ir direto a gemini-3.8-flash
            called_urls.clear()
            txt2, used2 = call_best_lightweight_gemini("ping2", max_attempts=3)
            self.assertEqual(used2, "gemini-3.8-flash")
            self.assertEqual(len(called_urls), 1)
            self.assertNotIn("gemini-4-hydrogen", called_urls[0])

        _MODEL_COOLDOWN_UNTIL.clear()

    def test_all_8_sectors_routing_cost_units_and_mandatory_tests(self):
        cases = [
            ("17120", "Papel, Cartão & Celulose", "Papel kraft embalagem", "Barreira hidrofóbica sem PFAS", "sector_1_paper_board", "€/m² de papel/cartão revestido", "TAPPI T559", False),
            ("13962", "Têxteis Funcionais", "Tecido técnico PET/PU", "Laminação sem isocianatos", "sector_2_textiles", "€/m² de têxtil revestido ou €/kg de formulação/adesivo", "ISO 2411", True),
            ("22220", "Embalagens & Plásticos", "Filme rPET extrudido", "Compatibilização por extrusão a 240 °C", "sector_3_plastics_packaging", "€/kg de composto ou filme", "ISO 527", True),
            ("15201", "Calçado & Borrachas Técnicas", "Sola borracha termoplástica", "Adesivo aquoso e carga de sílica", "sector_4_footwear_rubber", "€/kg de composto elastomérico ou adesivo", "SATRA", True),
            ("20301", "Tintas, Resinas & Químicos", "Madeira interior", "Verniz aquoso cura ambiente baixo COV", "sector_5_coatings_resins_adhesives", "€/L de tinta/verniz ou €/kg de resina/adesivo", "ISO 11890", False),
            ("20420", "Cosmética & Detergentes", "Creme O/W cosmético", "Substituição de parabenos e microplásticos", "sector_6_cosmetics_detergents", "€/L ou €/kg de produto formulado", "OECD 301B", False),
            ("16293", "Cortiça & Floresta", "Aglomerado de cortiça", "Ligante NIPU sem isocianatos", "sector_7_cork_forest", "€/kg de aglomerado/ligante ou €/m² de revestimento", "ISO 7322", True),
            ("10893", "Agroalimentar", "Bagaço de uva agroalimentar", "Extração de polifenóis bioativos", "sector_8a_agrofood_ingredients", "€/kg de extrato/ingrediente", "HPLC", False),
            ("", "Contacto Alimentar", "Embalagem contacto alimentar", "Barreira OTR/WVTR Reg. 1935/2004", "sector_8b_food_packaging", "€/m² ou €/kg", "1935/2004", False),
        ]
        for cae, sec, sub, chal, exp_key, exp_unit, exp_norm, exp_mech in cases:
            dom = identify_substrate_domain(f"{sub} {chal}", cae=cae, sector=sec)
            reg = classify_validation_regime(sub, chal, dom, cae=cae, sector=sec)
            self.assertEqual(reg["sector_key"], exp_key, msg=f"Setor falhou para {sec}")
            self.assertEqual(reg["cost_unit"], exp_unit)
            self.assertEqual(reg["requires_mechanics"], exp_mech)
            tests = _select_relevant_tests(reg["domain"], reg, sub, chal, {})
            self.assertTrue(len(tests) >= 1)
            joined = " ".join(f"{t['standard']} {t['name']} {t['purpose']}" for t in tests)
            self.assertIn(exp_norm, joined)
            if exp_mech:
                self.assertNotIn("Sem ensaios mecânicos estruturais", joined)
            ceval = evaluate_candidate_cost(["cellulose nanocrystals"], domain=reg["domain"], regime=reg, selected_tests=tests)
            self.assertEqual(ceval["unit_cost"]["unit"], exp_unit)

    def test_sector_filters_and_hard_blocks(self):
        # Setor 2 Têxteis: queries sem boilerplate nem paper food packaging; filtro remove artigos/ceras de papel
        reg_s2 = classify_validation_regime(
            "Revestimentos barreira, substratos celulósicos ou matrizes poliméricas funcionais",
            "Substituição de espumas de PU convencionais em laminação por adesivos termoplásticos",
            "functional_textiles",
            cae="13962",
            sector="Têxteis Funcionais",
            company_name="Ert Têxtil Portugal, S.A.",
        )
        q_s2 = _build_domain_queries(
            "Revestimentos barreira, substratos celulósicos ou matrizes poliméricas funcionais",
            "Substituição de espumas de PU em laminação",
            "PPWR",
            reg_s2["domain"],
            reg_s2,
        )
        self.assertNotIn("paper", q_s2["chemistry"].lower())
        self.assertNotIn("food", q_s2["chemistry"].lower())
        self.assertIn("textile", q_s2["chemistry"].lower())
        filtered_papers = _filter_papers_by_sector(
            [
                {"title": "Greaseproof paper food packaging TAPPI T559", "abstract": "Cobb60 paper coating", "concepts": []},
                {"title": "Waterborne bio-polyurethane textile lamination ISO 2411", "abstract": "Isocyanate-free textile", "concepts": []},
            ],
            reg_s2,
        )
        self.assertEqual(len(filtered_papers), 1)
        self.assertIn("textile lamination", filtered_papers[0]["title"].lower())
        filtered_chems = _filter_chemicals_by_sector({"beeswax": [{}], "polyurethane": [{}]}, reg_s2)
        self.assertNotIn("beeswax", filtered_chems)
        self.assertIn("polyurethane", filtered_chems)

        # Setor 4 Calçado: sílica amorfa SiO2 é permitida (não bloqueada por GHS poeira/siloxano)
        reg_s4 = classify_validation_regime("Sola de borracha técnica", "Reforço com sílica amorfa", "footwear_rubber", cae="15201", sector="Calçado & Borrachas Técnicas")
        pc_s4 = {"silica": {"ghs": {"signal": "Warning", "h_codes": ["H335"], "is_cmr": False}, "xlogp": 0.0}}
        blocks_s4, _, _, _ = _evaluate_ghs_and_polarity(["silica"], "footwear_rubber", pc_s4, "sola borracha", regime=reg_s4)
        self.assertEqual(blocks_s4, [])

        # Setor 6 Cosmética: H360/H361/H370/H372 com alerta Danger é bloqueado
        reg_s6 = classify_validation_regime("Creme cosmético O/W", "Conservante suave", "cosmetics_detergents", cae="20420", sector="Cosmética & Detergentes")
        pc_s6 = {"borate_x": {"ghs": {"signal": "Danger", "h_codes": ["H360FD"], "is_cmr": False}, "xlogp": -0.5}}
        blocks_s6, _, _, _ = _evaluate_ghs_and_polarity(["borate_x"], "cosmetics_detergents", pc_s6, "creme", regime=reg_s6)
        self.assertTrue(len(blocks_s6) >= 1)

        # Setor 3 Plásticos: extrusão >200 °C vs coating pós-extrusão
        reg_s3_ext = classify_validation_regime("rPET", "Compatibilização por extrusão a 240 °C", "rpet_polyolefin", cae="22220", sector="Embalagens & Plásticos")
        reg_s3_coat = classify_validation_regime("Filme PE", "Revestimento barreira aquoso 110 °C", "flexible_film_mdo", cae="22220", sector="Embalagens & Plásticos")
        self.assertEqual(reg_s3_ext["process_rules"]["process_mode"], "melt_extrusion")
        self.assertEqual(reg_s3_coat["process_rules"]["process_mode"], "post_extrusion_coating")
        compat_ext, _ = check_thermal_compatibility(["citric acid"], "rpet_polyolefin", "extrusão melt 240 °C")
        self.assertFalse(compat_ext)
        compat_coat, _ = check_thermal_compatibility(["citric acid"], "flexible_film_mdo", "revestimento barreira aquoso 110 °C")
        self.assertTrue(compat_coat)

        # Setor 5 Tintas/Vernizes: madeira / cura ambiente não usa 190 °C
        reg_s5_amb = classify_validation_regime("Madeira interior", "Verniz aquoso cura ambiente", "resins_paints", cae="20301", sector="Tintas, Resinas & Químicos")
        self.assertEqual(reg_s5_amb["process_rules"]["curing_mode"], "ambient_cure")
        bad_wood = {"substrate": "Madeira interior", "challenge": "Verniz aquoso cura ambiente", "executive_summary": "Cura térmica em estufa a 190 °C."}
        self.assertFalse(validate_synthesis_coherence(bad_wood, reg_s5_amb)["valid"])

    def test_post_synthesis_coherence_validator_and_regeneration(self):
        reg_s2 = classify_validation_regime("Tecido técnico", "Laminação sem COVs", "functional_textiles", cae="13962", sector="Têxteis Funcionais")
        contaminated = {
            "company": "ERT Teste",
            "directive": "PPWR",
            "substrate": "Tecido técnico PET/PU",
            "challenge": "Laminação têxtil sem isocianatos",
            "validation_regime": {k: v for k, v in reg_s2.items() if k != "process_rules"},
            "sector_regime": {"sector_key": reg_s2["sector_key"], "sector_name": reg_s2["sector_name"], "cost_unit": reg_s2["cost_unit"], "requires_mechanics": True, "mandatory_tests": reg_s2["mandatory_tests"]},
            "cost_unit": reg_s2["cost_unit"],
            "feasibility_status": "VIABLE_CANDIDATES",
            "top_solution_probability": 78.0,
            "executive_summary": "Solução baseada em paper food packaging com TAPPI T559, custo €/m² de papel e Sem ensaios mecânicos estruturais.",
            "candidate_solutions": [
                {
                    "id": "CAND-1",
                    "title": "Dispersão Bio-PU Aquosa",
                    "solution_probability": 78.0,
                    "chemical_formulation": {"summary": "Bio-PU aquoso para paper food packaging", "active_compounds": []},
                    "mechanical_synergy": {"process_rationale": "Sem ensaios mecânicos estruturais", "recommended_astm_iso_tests": []},
                    "cost_evaluation": {"overall_cost_tier": 2, "overall_cost_label": "Médio", "unit_cost": {"unit": "€/m² tecido/laminado", "display_text": "0.18 €/m² tecido/laminado"}},
                    "scientific_rationale": {"why_this_mixture": "Cobb60 aplicado", "why_these_tests": "TAPPI T559"},
                }
            ],
            "doi_references": [{"title": "Greaseproof paper food packaging", "doi": "10.1000/bad"}],
            "suggested_rtc_route": "TAPPI T559",
            "discovery_questions": ["Qual a meta em TAPPI T559?"],
        }
        pre_check = validate_synthesis_coherence(contaminated, reg_s2)
        self.assertFalse(pre_check["valid"])

        cleaned = _sanitize_and_regenerate_report(
            contaminated,
            regime=reg_s2,
            domain="functional_textiles",
            substrate="Tecido técnico PET/PU",
            challenge="Laminação têxtil sem isocianatos",
            directive="PPWR",
        )
        self.assertTrue(cleaned["validation_coherence"]["valid"], msg=f"Violations restantes: {cleaned['validation_coherence']}")
        self.assertEqual(cleaned["synthesis_mode"], "deterministic_coherence_regenerated")
        cleaned_content = {k: v for k, v in cleaned.items() if k != "validation_regime"}
        cleaned_txt = json.dumps(cleaned_content, ensure_ascii=False).lower()
        self.assertNotIn("paper food packaging", cleaned_txt)
        self.assertNotIn("sem ensaios mecânicos estruturais", cleaned_txt)

        # Verificar também que save_feasibility_report + purge_contaminated_rag_cache operam em BD isolada
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            tmp_db = os.path.join(tmpdir, "test_leads.db")
            init_scientific_tables(tmp_db)
            # Guardar relatório contaminado diretamente via save_feasibility_report -> auto-higieniza
            save_feasibility_report(None, "Tecido técnico PET/PU", "Laminação", "PPWR", dict(contaminated), db_path=tmp_db)
            conn = sqlite3.connect(tmp_db)
            try:
                row = conn.execute("SELECT report_json FROM feasibility_reports ORDER BY id DESC LIMIT 1").fetchone()
                saved_rep = json.loads(row[0])
                self.assertTrue(saved_rep["validation_coherence"]["valid"])
                # Inserir linha legada contaminada manualmente e testar purge_contaminated_rag_cache
                conn.execute(
                    "INSERT INTO feasibility_reports (lead_id, problem_hash, substrate, challenge, directive, feasibility_status, top_probability, report_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (28, "legacy-hash-28", "Substrato celulósico", "Papel", "PPWR", "VIABLE_CANDIDATES", 70.0, json.dumps({"executive_summary": "paper food packaging TAPPI T559 €/m² de papel"}), "2026-01-01T00:00:00Z"),
                )
                conn.commit()
            finally:
                conn.close()
            set_cached("openalex", "paper food packaging textile", {"ok": True}, db_path=tmp_db)
            purge_res = purge_contaminated_rag_cache(tmp_db)
            self.assertGreaterEqual(purge_res["purged_reports"], 1)
            self.assertIn(28, purge_res["affected_lead_ids"])
            self.assertGreaterEqual(purge_res["purged_cache_entries"], 1)

    def test_ert_textil_multi_pain_decomposition_and_cpq_proposal(self):
        reg_s2 = classify_validation_regime(
            "Revestimentos barreira, substratos celulósicos ou matrizes poliméricas funcionais",
            "Substituição de espumas de PU convencionais em laminação por adesivos termoplásticos recicláveis e monomateriais",
            "functional_textiles",
            cae="13962",
            sector="Têxteis Funcionais",
            company_name="Ert Têxtil Portugal, S.A.",
        )
        ert_signals = [
            {
                "signal_type": "CORDIS I&D",
                "source_name": "CORDIS EU",
                "title": "tExtended - Knowledge Based Framework for Extended Textile Circulation",
                "excerpt": "Recover and recycle 80% textile waste including multimaterial PET/PU wastes.",
            },
            {
                "signal_type": "Projeto I&D",
                "source_name": "TEXP@CT / BioShoes4All",
                "title": "Adesivos bio-based e laminação automóvel/calçado sem COVs",
                "excerpt": "Bio-based polyurethane dispersions without DMF or free isocyanates for footwear and automotive.",
            },
        ]
        sample_cands = [
            {
                "id": "C1",
                "title": "Bio-PU Aquoso sem Isocianatos + Compatibilizante Monomaterial PET/TPU",
                "chemical_formulation": {"summary": "Dispersão aquosa bio-PU sem COVs."},
                "mechanical_synergy": {"recommended_astm_iso_tests": _select_relevant_tests("functional_textiles", reg_s2, "Tecido", "Laminação", {})},
                "cost_evaluation": {"unit_cost": {"unit": "€/m² de têxtil revestido ou €/kg de formulação/adesivo"}},
            },
            {
                "id": "C2",
                "title": "Adesivo Termoplástico Hot-Melt co-PA/TPU Bio-based",
                "chemical_formulation": {"summary": "Adesivo termoplástico monomaterial reciclável."},
                "mechanical_synergy": {"recommended_astm_iso_tests": _select_relevant_tests("functional_textiles", reg_s2, "Tecido", "Laminação", {})},
                "cost_evaluation": {"unit_cost": {"unit": "€/m² de têxtil revestido ou €/kg de formulação/adesivo"}},
            },
        ]
        tracks = _build_project_tracks(
            substrate="Tecido técnico PET/PU para laminação",
            challenge="Substituição de espumas de PU convencionais em laminação por adesivos termoplásticos recicláveis e monomateriais",
            directive="PPWR / ESPR",
            regime=reg_s2,
            candidates=sample_cands,
            lead_signals=ert_signals,
        )
        self.assertEqual(len(tracks), 2)
        self.assertEqual(tracks[0]["track_id"], "A")
        self.assertEqual(tracks[1]["track_id"], "B")
        self.assertIn("Reciclabilidade", tracks[0]["pain_title"])
        self.assertIn("tExtended", tracks[0]["pain_source"])
        self.assertIn("Bio-based", tracks[1]["pain_title"])
        self.assertEqual(tracks[0]["cost_unit"], "€/m² de têxtil revestido ou €/kg de formulação/adesivo")
        self.assertEqual(tracks[1]["cost_unit"], "€/m² de têxtil revestido ou €/kg de formulação/adesivo")
        self.assertGreater(tracks[0]["estimated_price"], tracks[0]["net_cost_sifide"])

        # Testar /api/leads/{id}/generate-proposal com selected_tracks = A, B e ALL
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            tmp_db = os.path.join(tmpdir, "srv_test.db")
            orig_db = srv_mod.DB_PATH
            srv_mod.DB_PATH = tmp_db
            try:
                srv_mod.init_db()
                init_scientific_tables(tmp_db)
                conn = sqlite3.connect(tmp_db)
                try:
                    conn.execute(
                        "INSERT INTO leads (id, company_name, cae, cae_description, country, status, primary_directive) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (28, "Ert Têxtil Portugal, S.A.", "13962", "Têxteis Funcionais", "PT", "Novo Sinal", "PPWR"),
                    )
                    rep_mock = {
                        "feasibility_status": "VIABLE_CANDIDATES",
                        "top_solution_probability": 82.0,
                        "cost_unit": "€/m² de têxtil revestido ou €/kg de formulação/adesivo",
                        "sector_regime": {"sector_key": "sector_2_textiles", "sector_name": "Têxteis Funcionais", "cost_unit": "€/m² de têxtil revestido ou €/kg de formulação/adesivo"},
                        "project_tracks": tracks,
                    }
                    conn.execute(
                        "INSERT INTO feasibility_reports (lead_id, problem_hash, substrate, challenge, directive, feasibility_status, top_probability, report_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (28, "ert-hash-28", "Tecido", "Laminação", "PPWR", "VIABLE_CANDIDATES", 82.0, json.dumps(rep_mock, ensure_ascii=False), "2026-11-15T10:00:00Z"),
                    )
                    conn.commit()
                finally:
                    conn.close()

                httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv_mod.ScienceHandler)
                port = httpd.server_address[1]
                t = threading.Thread(target=httpd.serve_forever, daemon=True)
                t.start()
                try:
                    def _post_prop(payload):
                        req = urlrequest.Request(
                            f"http://127.0.0.1:{port}/api/leads/28/generate-proposal",
                            data=json.dumps(payload).encode("utf-8"),
                            headers={"Content-Type": "application/json"},
                            method="POST",
                        )
                        with urlrequest.urlopen(req, timeout=5) as resp:
                            return json.loads(resp.read().decode("utf-8"))

                    res_a = _post_prop({"selected_tracks": "A"})
                    res_b = _post_prop({"selected_tracks": "B"})
                    res_all = _post_prop({"selected_tracks": "ALL"})
                    self.assertEqual(res_a["selected_track_ids"], ["A"])
                    self.assertEqual(res_b["selected_track_ids"], ["B"])
                    self.assertEqual(res_all["selected_track_ids"], ["A", "B"])
                    self.assertAlmostEqual(
                        res_a["total_proposal_price"] + res_b["total_proposal_price"],
                        res_all["total_proposal_price"],
                        places=2,
                    )
                    self.assertEqual(res_all["cost_unit"], "€/m² de têxtil revestido ou €/kg de formulação/adesivo")
                finally:
                    httpd.shutdown()
                    httpd.server_close()
            finally:
                srv_mod.DB_PATH = orig_db

    def test_plastics_food_packaging_coherence_allows_polymer_food_trays_and_blocks_paper_terms(self):
        reg_s3 = classify_validation_regime(
            "High-quality, recyclable and circular PET food packaging trays",
            "Design circular mono-PET trays for food packaging with PCR barrier",
            "polymer_films",
            cae="22220",
            sector="Embalagens & Plásticos",
            company_name="Faerch Buñol, SLU",
        )
        self.assertEqual(reg_s3["sector_key"], "sector_3_plastics_packaging")

        valid_plastics_rep = {
            "substrate": "High-quality circular PET food packaging trays",
            "challenge": "Recyclable food packaging monolayer PP/PET barrier",
            "executive_summary": "Compatibilização de rPET para food packaging rígido com ensaios ASTM D3985 e ASTM D882.",
            "recommendations": [{"title": "Extrusão mono-PET para food packaging circular", "rationale": "Cumpre PPWR e contacto alimentar EFSA."}],
            "discovery_questions": ["Qual a percentagem de rPET PCR pós-consumo nas cuvetes de food packaging?"],
            "validation_regime": reg_s3,
        }
        chk_ok = validate_synthesis_coherence(valid_plastics_rep, reg_s3)
        self.assertTrue(chk_ok["valid"], msg=f"Regime sector_3_plastics_packaging não deve bloquear food packaging polimérico: {chk_ok}")

        contaminated_plastics_rep = {
            "substrate": "rPET food packaging",
            "challenge": "Circular PET",
            "executive_summary": "Aplicação de paper food packaging com TAPPI T559 a €/m² de papel.",
            "validation_regime": reg_s3,
        }
        chk_bad = validate_synthesis_coherence(contaminated_plastics_rep, reg_s3)
        self.assertFalse(chk_bad["valid"])
        joined = " ".join(chk_bad["violations"])
        self.assertIn("paper food packaging", joined)
        self.assertIn("TAPPI T559", joined)


if __name__ == "__main__":
    unittest.main(verbosity=2)
