"""
Re-verificação Seletiva & Eficiente de Leads Existentes (PT + ES) após Expansão do Repositório Científico Global.

Fases:
  1) Phase 1 (`--phase 1`): Repescagem de leads PT + ES atualmente em `NO_VIABLE_SOLUTION` (Área 2)
     re-executando o RAG completo com todas as 20 fontes (DORA/Empa, Infoscience EPFL, Zenodo, ARAMIS, WIPO, etc.).
  2) Phase 2a (`--phase 2a`): Regeneração seletiva APENAS das leads viáveis PT + ES cujos compostos atuais
     violam o filtro ativo ECHA (SVHC / Anexo XVII) ou EFSA OpenFoodTox (substituindo aditivos CMR/banidos).
  3) Phase 2b (`--phase 2b`): Auditoria programática zero-LLM (ECHA + EFSA + WIPO PATENTSCOPE WO) sobre TODAS as
     formulações viáveis de PT + ES, anexando `[⚠️ PATENTE ATIVA — REQUER DESIGN-AROUND OU LICENCIAMENTO]` quando aplicável.
  4) Phase 3 (`--phase 3`): Re-clustering agnóstico ao país (`PT + ES + CH`) via `rebuild_solution_clusters`.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from db_core import get_db_connection
from scientific_engine import connectors, knowledge_guardrails, patent_fto, synthesizer
import solution_clustering


def _assert_postgres_active() -> None:
    conn = get_db_connection()
    cls_name = type(conn).__name__.lower()
    is_pg = "pgconnectionwrapper" in cls_name or "psycopg" in str(type(conn)).lower()
    conn.close()
    if not is_pg:
        raise RuntimeError(
            "PostgreSQL não está ativo (get_db_connection caiu em SQLite fallback). "
            "Garanta que o container `science351_postgres` está acessível na porta 5432 antes de executar."
        )


def _fetch_signals_map(lead_ids: List[int]) -> Dict[int, List[Dict[str, Any]]]:
    if not lead_ids:
        return {}
    conn = get_db_connection()
    c = conn.cursor()
    ph = ",".join(["?"] * len(lead_ids))
    c.execute(
        f"""
        SELECT lead_id, signal_type, source_name, title, excerpt, source_url
        FROM lead_signals
        WHERE lead_id IN ({ph})
        ORDER BY id ASC
        """,
        tuple(lead_ids),
    )
    out: Dict[int, List[Dict[str, Any]]] = {lid: [] for lid in lead_ids}
    for row in c.fetchall():
        lid = int(row["lead_id"] if isinstance(row, dict) else row[0])
        out.setdefault(lid, []).append(
            {
                "signal_type": row["signal_type"] if isinstance(row, dict) else row[1],
                "source_name": row["source_name"] if isinstance(row, dict) else row[2],
                "title": row["title"] if isinstance(row, dict) else row[3],
                "excerpt": row["excerpt"] if isinstance(row, dict) else row[4],
                "source_url": row["source_url"] if isinstance(row, dict) else row[5],
            }
        )
    conn.close()
    return out


def _fetch_latest_pt_es_reports(status_filter: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    c = conn.cursor()
    where_status = ""
    params: Tuple[Any, ...] = ()
    if status_filter:
        where_status = "AND fr.feasibility_status = ?"
        params = (status_filter,)

    c.execute(
        f"""
        WITH latest_fr AS (
            SELECT DISTINCT ON (lead_id)
                id, lead_id, feasibility_status, report_json, created_at
            FROM feasibility_reports
            ORDER BY lead_id, id DESC
        )
        SELECT l.id, l.country, l.company_name, l.cae, l.sector, l.primary_directive,
               l.substrate_material, l.technical_challenge, l.target_trl, l.regulatory_trigger,
               fr.id AS fr_id, fr.feasibility_status, fr.report_json
        FROM leads l
        JOIN latest_fr fr ON fr.lead_id = l.id
        WHERE l.country IN ('PT', 'ES')
          {where_status}
        ORDER BY l.country ASC, l.id ASC
        """,
        params,
    )
    rows: List[Dict[str, Any]] = []
    for r in c.fetchall():
        rj_raw = r["report_json"]
        rj = json.loads(rj_raw) if isinstance(rj_raw, str) else (rj_raw or {})
        rows.append(
            {
                "id": int(r["id"]),
                "country": str(r["country"]).strip().upper(),
                "company_name": str(r["company_name"] or ""),
                "cae": str(r["cae"] or ""),
                "sector": str(r["sector"] or ""),
                "primary_directive": str(r["primary_directive"] or "PPWR"),
                "substrate_material": str(r["substrate_material"] or ""),
                "technical_challenge": str(r["technical_challenge"] or ""),
                "target_trl": str(r["target_trl"] or "TRL 4-6"),
                "regulatory_trigger": str(r["regulatory_trigger"] or ""),
                "fr_id": int(r["fr_id"]),
                "feasibility_status": str(r["feasibility_status"] or ""),
                "report_json": rj if isinstance(rj, dict) else {},
            }
        )
    conn.close()
    return rows


def _run_rag_for_lead(lead: Dict[str, Any], signals: List[Dict[str, Any]]) -> Dict[str, Any]:
    res = synthesizer.analyze_feasibility(
        substrate=lead["substrate_material"] or "Polímero / Substrato industrial",
        challenge=lead["technical_challenge"] or "Transição regulamentar e substituição sustentável",
        directive=lead["primary_directive"] or "PPWR",
        company_name=lead["company_name"] or "Empresa Industrial",
        target_trl=lead["target_trl"] or "TRL 4-6",
        regulatory_trigger=lead["regulatory_trigger"] or "",
        lead_id=lead["id"],
        cae=lead["cae"] or "",
        sector=lead["sector"] or "",
        lead_signals=signals,
    )
    new_status = str(res.get("feasibility_status") or "")
    cands = res.get("candidate_solutions") or []
    top_title = str(cands[0].get("title") or "") if cands and isinstance(cands[0], dict) else ""
    audit_sources = [str(a.get("source") or "") for a in (res.get("sources_audit") or []) if isinstance(a, dict)]
    return {
        "lead_id": lead["id"],
        "country": lead["country"],
        "company_name": lead["company_name"],
        "sector": lead["sector"],
        "old_status": lead["feasibility_status"],
        "new_status": new_status,
        "top_solution_title": top_title,
        "top_probability": res.get("top_solution_probability", 0.0),
        "new_sources_seen": [
            s
            for s in audit_sources
            if any(k in s for k in ("DORA", "EPFL", "Zenodo", "ARAMIS", "ETH", "WIPO", "Swissreg", "NIST", "ECHA", "EFSA"))
        ],
    }


def run_phase1_rescue(max_workers: int = 4) -> Dict[str, Any]:
    _assert_postgres_active()
    t0 = time.time()
    targets = _fetch_latest_pt_es_reports(status_filter="NO_VIABLE_SOLUTION")
    sig_map = _fetch_signals_map([t["id"] for t in targets])

    before_by_country = {"PT": 0, "ES": 0}
    for t in targets:
        before_by_country[t["country"]] = before_by_country.get(t["country"], 0) + 1

    results: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = {
            pool.submit(_run_rag_for_lead, t, sig_map.get(t["id"], [])): t
            for t in targets
        }
        for idx, fut in enumerate(as_completed(futs), start=1):
            t = futs[fut]
            try:
                out = fut.result()
                results.append(out)
            except Exception as exc:
                errors.append({"lead_id": t["id"], "country": t["country"], "company": t["company_name"], "error": str(exc)[:180]})
            if idx % 15 == 0 or idx == len(targets):
                print(f"[Phase 1 Rescue] {idx}/{len(targets)} processadas ({time.time() - t0:.1f}s)", flush=True)

    rescued = [r for r in results if r["new_status"].startswith("VIABLE_CANDIDATES")]
    remained = [r for r in results if not r["new_status"].startswith("VIABLE_CANDIDATES")]

    rescued_by_country = {"PT": 0, "ES": 0}
    remained_by_country = {"PT": 0, "ES": 0}
    for r in rescued:
        rescued_by_country[r["country"]] = rescued_by_country.get(r["country"], 0) + 1
    for r in remained:
        remained_by_country[r["country"]] = remained_by_country.get(r["country"], 0) + 1

    return {
        "phase": "phase1_rescue",
        "elapsed_sec": round(time.time() - t0, 2),
        "input_no_solution_total": len(targets),
        "input_no_solution_by_country": before_by_country,
        "rescued_total": len(rescued),
        "rescued_by_country": rescued_by_country,
        "remained_no_solution_total": len(remained),
        "remained_by_country": remained_by_country,
        "errors_count": len(errors),
        "errors": errors[:10],
        "rescued_leads_sample": rescued[:25],
    }


def _extract_report_compounds_and_regime(lead_row: Dict[str, Any]) -> Tuple[Dict[str, Any], List[Dict[str, Any]], set]:
    rj = lead_row["report_json"]
    fresh_sr = knowledge_guardrails.resolve_sector_regime(
        cae=lead_row["cae"],
        sector=lead_row["sector"],
        substrate=lead_row["substrate_material"],
        challenge=lead_row["technical_challenge"],
    )
    cand_details: List[Dict[str, Any]] = []
    all_keys: set = set()
    for cs in rj.get("candidate_solutions") or []:
        if not isinstance(cs, dict):
            continue
        agents: List[str] = []
        pubchem_map: Dict[str, Dict[str, Any]] = {}
        for comp in ((cs.get("chemical_formulation") or {}).get("active_compounds") or []):
            if isinstance(comp, dict):
                sk = str(comp.get("scientific_key") or comp.get("name") or "").strip()
                if sk:
                    agents.append(sk)
                    all_keys.add(sk)
                    if isinstance(comp.get("pubchem"), dict):
                        pubchem_map[sk] = comp["pubchem"]
            elif isinstance(comp, str) and comp.strip():
                sk = comp.strip()
                agents.append(sk)
                all_keys.add(sk)
        cand_details.append({"title": cs.get("title"), "agents": agents, "pubchem_map": pubchem_map})
    return fresh_sr, cand_details, all_keys


def _screen_all_unique_substances(leads_rows: List[Dict[str, Any]]) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
    unique_keys: set = set()
    global_pubchem: Dict[str, Dict[str, Any]] = {}
    for row in leads_rows:
        rj = row["report_json"]
        for cs in rj.get("candidate_solutions") or []:
            if not isinstance(cs, dict):
                continue
            for comp in ((cs.get("chemical_formulation") or {}).get("active_compounds") or []):
                if isinstance(comp, dict):
                    sk = str(comp.get("scientific_key") or comp.get("name") or "").strip()
                    if sk:
                        unique_keys.add(sk)
                        if isinstance(comp.get("pubchem"), dict) and sk not in global_pubchem:
                            global_pubchem[sk] = comp["pubchem"]
                elif isinstance(comp, str) and comp.strip():
                    unique_keys.add(comp.strip())

    echa = connectors.EchaRegulatoryConnector()
    efsa = connectors.EfsaOpenFoodToxConnector()
    keys_sorted = sorted(unique_keys)
    echa_map, _ = echa.screen_substances(keys_sorted, pubchem_map=global_pubchem, context="REACH SVHC Anexo XVII")
    efsa_fcm_map, _ = efsa.screen_substances(
        keys_sorted,
        pubchem_map=global_pubchem,
        context="contacto alimentar food packaging Reg. 1935/2004 10/2011",
    )
    efsa_nonfcm_map, _ = efsa.screen_substances(keys_sorted, pubchem_map=global_pubchem, context="industrial non-food")
    return echa_map, efsa_fcm_map, efsa_nonfcm_map


def _evaluate_lead_regulatory_compliance(
    lead_row: Dict[str, Any],
    echa_map: Dict[str, Any],
    efsa_fcm_map: Dict[str, Any],
    efsa_nonfcm_map: Dict[str, Any],
) -> Dict[str, Any]:
    fresh_sr, cand_details, _ = _extract_report_compounds_and_regime(lead_row)
    ctx = f"{lead_row['sector']} {lead_row['primary_directive']} {lead_row['substrate_material']} {lead_row['technical_challenge']}"
    is_fcm = any(
        k in ctx.lower()
        for k in ("alimentar", "food", "1935/2004", "10/2011", "ppwr", "embalag", "packaging", "takeaway", "efsa")
    )
    efsa_use = efsa_fcm_map if is_fcm else efsa_nonfcm_map

    blocked_agents: List[str] = []
    blocked_reasons: List[str] = []
    echa_flags: List[str] = []
    efsa_flags: List[str] = []
    warnings: List[str] = []

    for cdet in cand_details:
        res = knowledge_guardrails.evaluate_active_regulatory_filter(
            cdet["agents"],
            problem_context=ctx,
            pubchem_map=cdet["pubchem_map"],
            echa_screening=echa_map,
            efsa_screening=efsa_use,
            sector_regime=fresh_sr,
        )
        for x in res.get("blocked_agents") or []:
            if x not in blocked_agents:
                blocked_agents.append(x)
        for x in res.get("blocked_reasons") or []:
            if x not in blocked_reasons:
                blocked_reasons.append(x)
        for x in res.get("echa_flags") or []:
            if x not in echa_flags:
                echa_flags.append(x)
        for x in res.get("efsa_flags") or []:
            if x not in efsa_flags:
                efsa_flags.append(x)
        for x in res.get("warnings") or []:
            if x not in warnings:
                warnings.append(x)

    return {
        "compliant": len(blocked_agents) == 0 and len(blocked_reasons) == 0,
        "active_filter_enabled": True,
        "providers": ["echa_reach", "efsa_openfoodtox"],
        "food_contact_context": is_fcm,
        "blocked_substances": blocked_agents,
        "blocked_count": len(blocked_agents),
        "blocked_reasons": blocked_reasons,
        "echa_flags": echa_flags,
        "efsa_flags": efsa_flags,
        "warnings": warnings,
    }


def run_phase2a_remediate_echa_efsa(max_workers: int = 4) -> Dict[str, Any]:
    _assert_postgres_active()
    t0 = time.time()
    viable_rows = _fetch_latest_pt_es_reports(status_filter="VIABLE_CANDIDATES")
    echa_map, efsa_fcm_map, efsa_nonfcm_map = _screen_all_unique_substances(viable_rows)

    violating_rows: List[Dict[str, Any]] = []
    viol_reasons_by_agent: Dict[str, int] = {}
    viol_by_country = {"PT": 0, "ES": 0}

    for row in viable_rows:
        ev = _evaluate_lead_regulatory_compliance(row, echa_map, efsa_fcm_map, efsa_nonfcm_map)
        if not ev["compliant"]:
            row["_old_blocked"] = ev["blocked_substances"]
            violating_rows.append(row)
            viol_by_country[row["country"]] = viol_by_country.get(row["country"], 0) + 1
            for ag in ev["blocked_substances"]:
                k = ag.lower()
                viol_reasons_by_agent[k] = viol_reasons_by_agent.get(k, 0) + 1

    print(
        f"[Phase 2a] {len(violating_rows)}/{len(viable_rows)} leads PT+ES com violações ECHA/EFSA detetadas: "
        f"{viol_by_country} | agentes={viol_reasons_by_agent}",
        flush=True,
    )

    sig_map = _fetch_signals_map([r["id"] for r in violating_rows])
    regen_results: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = {
            pool.submit(_run_rag_for_lead, row, sig_map.get(row["id"], [])): row
            for row in violating_rows
        }
        for idx, fut in enumerate(as_completed(futs), start=1):
            row = futs[fut]
            try:
                out = fut.result()
                out["old_blocked_substances"] = row.get("_old_blocked", [])
                regen_results.append(out)
            except Exception as exc:
                errors.append({"lead_id": row["id"], "country": row["country"], "error": str(exc)[:180]})
            if idx % 20 == 0 or idx == len(violating_rows):
                print(f"[Phase 2a Regen] {idx}/{len(violating_rows)} concluídas ({time.time() - t0:.1f}s)", flush=True)

    remediated_viable = [r for r in regen_results if r["new_status"].startswith("VIABLE_CANDIDATES")]
    moved_no_sol = [r for r in regen_results if r["new_status"] == "NO_VIABLE_SOLUTION"]

    remediated_by_country = {"PT": 0, "ES": 0}
    moved_no_sol_by_country = {"PT": 0, "ES": 0}
    for r in remediated_viable:
        remediated_by_country[r["country"]] = remediated_by_country.get(r["country"], 0) + 1
    for r in moved_no_sol:
        moved_no_sol_by_country[r["country"]] = moved_no_sol_by_country.get(r["country"], 0) + 1

    # Re-verificar restantes violações nas leads viáveis
    post_viable = _fetch_latest_pt_es_reports(status_filter="VIABLE_CANDIDATES")
    echa2, efsa_fcm2, efsa_non2 = _screen_all_unique_substances(post_viable)
    still_violating = []
    for row in post_viable:
        ev = _evaluate_lead_regulatory_compliance(row, echa2, efsa_fcm2, efsa_non2)
        if not ev["compliant"]:
            still_violating.append({"lead_id": row["id"], "country": row["country"], "blocked": ev["blocked_substances"]})

    return {
        "phase": "phase2a_remediate_echa_efsa",
        "elapsed_sec": round(time.time() - t0, 2),
        "scanned_viable_count": len(viable_rows),
        "violations_detected_total": len(violating_rows),
        "violations_detected_by_country": viol_by_country,
        "violations_by_agent": viol_reasons_by_agent,
        "regenerated_to_compliant_viable_total": len(remediated_viable),
        "regenerated_to_compliant_viable_by_country": remediated_by_country,
        "moved_to_no_solution_total": len(moved_no_sol),
        "moved_to_no_solution_by_country": moved_no_sol_by_country,
        "remaining_violations_after_remediation": len(still_violating),
        "remaining_violations_sample": still_violating[:5],
        "remediated_sample": remediated_viable[:15],
        "errors_count": len(errors),
        "errors": errors[:10],
    }


_SECTOR_WIPO_QUERIES: Dict[str, str] = {
    "sector_1_paper_board": "cellulose paper barrier packaging",
    "sector_2_textiles": "textile polyurethane waterproof PFAS-free",
    "sector_3_plastics_packaging": "polyolefin recycled compatibilizer film",
    "sector_4_footwear_rubber": "footwear rubber polyurethane adhesive",
    "sector_5_coatings_resins_adhesives": "waterborne bio-based coating resin",
    "sector_6_cosmetics_detergents": "cosmetic biodegradable surfactant emulsion",
    "sector_7_cork_forest": "cork lignocellulose bio-based binder",
    "sector_8a_agrofood_ingredients": "agrofood polyphenol extraction biopolymer",
    "sector_8b_food_packaging": "food packaging biopolymer barrier",
    "sector_9_automotive_polymers": "automotive polymer composite polyamide",
}


def _select_wipo_topic_key(lead_row: Dict[str, Any], fresh_sr: Dict[str, Any]) -> Tuple[str, str]:
    sk = str(fresh_sr.get("sector_key") or "").strip()
    if sk in _SECTOR_WIPO_QUERIES:
        return sk, _SECTOR_WIPO_QUERIES[sk]
    rj = lead_row["report_json"]
    domain = str(rj.get("domain_detected") or "").lower()
    sub = f"{lead_row['sector']} {lead_row['substrate_material']}".lower()
    if "papel" in sub or "cart" in sub or "celul" in domain:
        return "sector_1_paper_board", _SECTOR_WIPO_QUERIES["sector_1_paper_board"]
    if "têxtil" in sub or "textil" in sub:
        return "sector_2_textiles", _SECTOR_WIPO_QUERIES["sector_2_textiles"]
    if "calçado" in sub or "borracha" in sub:
        return "sector_4_footwear_rubber", _SECTOR_WIPO_QUERIES["sector_4_footwear_rubber"]
    if "tinta" in sub or "resina" in sub or "revest" in sub:
        return "sector_5_coatings_resins_adhesives", _SECTOR_WIPO_QUERIES["sector_5_coatings_resins_adhesives"]
    if "cosm" in sub or "deterg" in sub:
        return "sector_6_cosmetics_detergents", _SECTOR_WIPO_QUERIES["sector_6_cosmetics_detergents"]
    if "agro" in sub or "aliment" in sub:
        return "sector_8a_agrofood_ingredients", _SECTOR_WIPO_QUERIES["sector_8a_agrofood_ingredients"]
    return "sector_3_plastics_packaging", _SECTOR_WIPO_QUERIES["sector_3_plastics_packaging"]


def run_phase2b_audit_existing_viable() -> Dict[str, Any]:
    _assert_postgres_active()
    t0 = time.time()
    viable_rows = _fetch_latest_pt_es_reports(status_filter="VIABLE_CANDIDATES")
    echa_map, efsa_fcm_map, efsa_nonfcm_map = _screen_all_unique_substances(viable_rows)

    # 1) Consultar WIPO PATENTSCOPE (WO) 1 vez por tópico setorial (~10 queries deduplicadas, com cache SQL)
    wipo = connectors.WipoPatentscopeConnector()
    wipo_by_topic: Dict[str, List[Dict[str, Any]]] = {}
    wipo_meta_by_topic: Dict[str, Dict[str, Any]] = {}
    distinct_wo_nums: set = set()

    for sk, q in _SECTOR_WIPO_QUERIES.items():
        recs, meta = wipo.search(q, max_results=5)
        wipo_by_topic[sk] = recs
        wipo_meta_by_topic[sk] = meta
        for rec in recs:
            pnum = str(rec.get("publication_number") or "").strip().upper()
            if pnum:
                distinct_wo_nums.add(pnum)
        if not meta.get("cache_hit"):
            time.sleep(0.35)

    print(
        f"[Phase 2b] WIPO WO cache/fetch concluído para {len(_SECTOR_WIPO_QUERIES)} tópicos | "
        f"WO distintas={len(distinct_wo_nums)}",
        flush=True,
    )

    conn = get_db_connection()
    c = conn.cursor()

    audited_by_country = {"PT": 0, "ES": 0}
    wo_alerts_by_country = {"PT": 0, "ES": 0}
    reg_clean_count = 0
    reg_remaining_violations = 0
    reports_updated = 0
    sample_wo_alerts: List[Dict[str, Any]] = []

    for idx, row in enumerate(viable_rows, start=1):
        cc = row["country"]
        audited_by_country[cc] = audited_by_country.get(cc, 0) + 1
        rj = dict(row["report_json"])

        # A) Auditoria ECHA / EFSA
        reg_eval = _evaluate_lead_regulatory_compliance(row, echa_map, efsa_fcm_map, efsa_nonfcm_map)
        if reg_eval["compliant"]:
            reg_clean_count += 1
        else:
            reg_remaining_violations += 1
        rj["regulatory_screening"] = reg_eval

        # B) Auditoria Patentes WIPO PATENTSCOPE (WO) + patentes já presentes em doi_references
        fresh_sr = knowledge_guardrails.resolve_sector_regime(
            cae=row["cae"],
            sector=row["sector"],
            substrate=row["substrate_material"],
            challenge=row["technical_challenge"],
        )
        topic_sk, _q = _select_wipo_topic_key(row, fresh_sr)
        topic_wipo_patents = list(wipo_by_topic.get(topic_sk, []))
        existing_patents = [ref for ref in (rj.get("doi_references") or []) if isinstance(ref, dict) and patent_fto.is_patent_record(ref)]
        combined_patent_docs = existing_patents + topic_wipo_patents

        lang = "PT" if cc == "PT" else "ES"
        fto = patent_fto.build_patent_fto_assessment(
            combined_patent_docs,
            target_country=cc,
            target_company_name=row["company_name"],
            substrate=row["substrate_material"],
            challenge=row["technical_challenge"],
            sector_name=row["sector"] or fresh_sr.get("sector_name", ""),
            language=lang,
        )
        rj["patent_fto_assessment"] = fto
        rj["fto_legal_disclaimer"] = fto.get("legal_disclaimer") or patent_fto.get_fto_legal_disclaimer(lang)

        active_wo_nums = [
            p["publication_number"]
            for p in (fto.get("patents") or [])
            if p.get("fto_code") == "ACTIVE_PATENT_RISK"
        ]
        if int(fto.get("active_risk_count") or 0) > 0:
            wo_alerts_by_country[cc] = wo_alerts_by_country.get(cc, 0) + 1
            alert_line = (
                f"{patent_fto.FTO_STATUS_ACTIVE_RISK}: {', '.join(active_wo_nums[:3])} "
                f"(proibida cópia direta de claims — validar design-around ou licença)."
            )
            cands = rj.get("candidate_solutions") or []
            if cands and isinstance(cands[0], dict):
                risks = cands[0].get("risks_and_constraints")
                if not isinstance(risks, list):
                    risks = []
                # Evitar duplicação do marcador
                risks_clean = [x for x in risks if patent_fto.FTO_STATUS_ACTIVE_RISK not in str(x)]
                risks_clean.insert(0, alert_line)
                cands[0]["risks_and_constraints"] = risks_clean
                rj["candidate_solutions"] = cands
            if len(sample_wo_alerts) < 12:
                sample_wo_alerts.append(
                    {
                        "lead_id": row["id"],
                        "country": cc,
                        "company_name": row["company_name"],
                        "sector": row["sector"],
                        "active_patents": active_wo_nums[:3],
                    }
                )

        # Garantir registo dos novos auditores no sources_audit sem duplicar
        sa = list(rj.get("sources_audit") or [])
        existing_sa_names = {str(x.get("source") or "") for x in sa if isinstance(x, dict)}
        for src_label, st_val, cnt_val, msg_val in (
            ("WIPO PATENTSCOPE (WO)", wipo_meta_by_topic.get(topic_sk, {}).get("status", "ok"), len(topic_wipo_patents), f"Triagem FTO PCT ({topic_sk})"),
            ("ECHA (SVHC / Anexo XVII)", "ok", len(reg_eval.get("blocked_substances") or []), "Auditoria regulatória retroativa ECHA"),
            ("EFSA OpenFoodTox", "ok", len(reg_eval.get("efsa_flags") or []), "Auditoria contacto alimentar EFSA"),
        ):
            if src_label not in existing_sa_names:
                sa.append({"source": src_label, "status": st_val, "count": cnt_val, "message": msg_val})
        rj["sources_audit"] = sa

        c.execute(
            "UPDATE feasibility_reports SET report_json = ? WHERE id = ?",
            (json.dumps(rj, ensure_ascii=False), row["fr_id"]),
        )
        reports_updated += 1
        if idx % 300 == 0 or idx == len(viable_rows):
            conn.commit()
            print(f"[Phase 2b Audit] {idx}/{len(viable_rows)} relatórios atualizados ({time.time() - t0:.1f}s)", flush=True)

    conn.commit()
    conn.close()

    return {
        "phase": "phase2b_audit_existing_viable",
        "elapsed_sec": round(time.time() - t0, 2),
        "audited_viable_total": len(viable_rows),
        "audited_by_country": audited_by_country,
        "regulatory_clean_count": reg_clean_count,
        "regulatory_remaining_violations": reg_remaining_violations,
        "wo_active_patent_alerts_total": sum(wo_alerts_by_country.values()),
        "wo_active_patent_alerts_by_country": wo_alerts_by_country,
        "distinct_wo_patents_used": sorted(distinct_wo_nums),
        "distinct_wo_patents_count": len(distinct_wo_nums),
        "reports_updated": reports_updated,
        "sample_wo_alerts": sample_wo_alerts,
    }


def run_phase3_recluster() -> Dict[str, Any]:
    _assert_postgres_active()
    t0 = time.time()
    rebuild_res = solution_clustering.rebuild_solution_clusters(similarity_threshold=80.0)

    conn = get_db_connection()
    c = conn.cursor()
    c.execute(
        """
        WITH latest_fr AS (
            SELECT DISTINCT ON (lead_id) lead_id, feasibility_status
            FROM feasibility_reports
            ORDER BY lead_id, id DESC
        )
        SELECT l.country, COALESCE(fr.feasibility_status, 'NONE') AS status, COUNT(*) AS cnt
        FROM leads l
        LEFT JOIN latest_fr fr ON fr.lead_id = l.id
        GROUP BY l.country, COALESCE(fr.feasibility_status, 'NONE')
        ORDER BY l.country, cnt DESC
        """
    )
    country_status = [dict(r) for r in c.fetchall()]

    c.execute(
        """
        SELECT sc.cluster_code, sc.cluster_name, sc.member_count,
               SUM(CASE WHEN l.country = 'PT' THEN 1 ELSE 0 END) AS pt_cnt,
               SUM(CASE WHEN l.country = 'ES' THEN 1 ELSE 0 END) AS es_cnt,
               SUM(CASE WHEN l.country = 'CH' THEN 1 ELSE 0 END) AS ch_cnt
        FROM solution_clusters sc
        JOIN solution_cluster_members scm ON scm.cluster_id = sc.id
        JOIN leads l ON l.id = scm.lead_id
        GROUP BY sc.id, sc.cluster_code, sc.cluster_name, sc.member_count
        ORDER BY sc.member_count DESC
        """
    )
    clusters = [dict(r) for r in c.fetchall()]
    conn.close()

    tri_country = [r for r in clusters if int(r["pt_cnt"]) > 0 and int(r["es_cnt"]) > 0 and int(r["ch_cnt"]) > 0]
    multi_country = [
        r
        for r in clusters
        if sum(1 for k in ("pt_cnt", "es_cnt", "ch_cnt") if int(r[k]) > 0) >= 2
    ]

    return {
        "phase": "phase3_recluster",
        "elapsed_sec": round(time.time() - t0, 2),
        "rebuild_result": rebuild_res,
        "country_feasibility_breakdown": country_status,
        "total_clusters": len(clusters),
        "multi_country_clusters": len(multi_country),
        "tri_country_pt_es_ch_count": len(tri_country),
        "tri_country_pt_es_ch_clusters": tri_country,
        "top_10_clusters": clusters[:10],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Re-verificação seletiva PT + ES após expansão Global RAG.")
    parser.add_argument("--phase", choices=["1", "2a", "2b", "3", "all"], default="all")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    summary: Dict[str, Any] = {}
    if args.phase in ("1", "all"):
        summary["phase1"] = run_phase1_rescue(max_workers=args.workers)
    if args.phase in ("2a", "all"):
        summary["phase2a"] = run_phase2a_remediate_echa_efsa(max_workers=args.workers)
    if args.phase in ("2b", "all"):
        summary["phase2b"] = run_phase2b_audit_existing_viable()
    if args.phase in ("3", "all"):
        summary["phase3"] = run_phase3_recluster()

    print("=== SELECTIVE_REVERIFY_SUMMARY_JSON ===")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
