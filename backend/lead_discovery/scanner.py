"""
Orquestrador de Prospeção Baseada em Evidência de Problema (Portugal).
Executa conectores reais em paralelo, extrai descrições de vagas, relatórios ESG/Gestão (HTML & PDF)
e notícias de pressão/substituição, e só promove para o CRM empresas com problema/necessidade comprovada.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import re
from typing import Any, Dict, List, Tuple

from db_core import get_db_connection
from scientific_engine.config import DB_PATH

from .classifier import (
    classify_signal_to_lead,
    compute_calibrated_lead_score,
    derive_signal_first_technical_challenge,
    detect_pt_funding_and_outsourcing_trigger,
    is_non_client_entity,
)
from .enrichment import (
    has_active_pt_presence,
    is_excluded_decision_maker_role,
    validate_pt_company_identity_and_domain,
)
from .connectors import (
    BepPTConnector,
    CordisPTConnector,
    EuraxessPTConnector,
    GoogleNewsPTConnector,
    HaysPTConnector,
    IndeedPTConnector,
    LinkedInPTConnector,
    MichaelPagePTConnector,
    NetEmpregosConnector,
    OpenAlexPTIndustryConnector,
    SerperFutureConnector,
)
from .esg_reports import (
    APIPPlasticsPTConnector,
    BCSDPortugalESGConnector,
    COTECInovacaoPTConnector,
    PactoPlasticosAndEsgNewsConnector,
    discover_company_esg_and_management_reports,
)
from .justification import _fetch_company_esg_signals, _fetch_company_news_signals
from .problem_detector import (
    are_excerpts_near_duplicate,
    classify_market_signal_role,
    evaluate_problem_evidence,
    fetch_job_description_text,
    get_official_consortium_description,
    is_achievement_or_self_promo_signal,
    is_boilerplate_or_non_technical_signal,
    is_homepage_meta_description,
    is_noisy_market_signal,
    sanitize_signal_excerpt,
    validate_rd_project_open_pain,
)


def init_lead_discovery_tables(db_path: str = DB_PATH) -> None:
    conn = get_db_connection(db_path)
    c = conn.cursor()
    c.execute("PRAGMA table_info(leads)")
    cols = {row[1] for row in c.fetchall()}
    if "signal_origin" not in cols:
        c.execute("ALTER TABLE leads ADD COLUMN signal_origin TEXT DEFAULT 'Relatório ESG / Sustentabilidade'")
    if "sector" not in cols:
        c.execute("ALTER TABLE leads ADD COLUMN sector TEXT DEFAULT ''")
    if "problem_summary" not in cols:
        c.execute("ALTER TABLE leads ADD COLUMN problem_summary TEXT DEFAULT ''")
    if "problem_category" not in cols:
        c.execute("ALTER TABLE leads ADD COLUMN problem_category TEXT DEFAULT ''")
    if "tipo_dor_lead" not in cols:
        c.execute("ALTER TABLE leads ADD COLUMN tipo_dor_lead TEXT DEFAULT 'Pressão Regulatória'")

    c.execute(
        """
        CREATE TABLE IF NOT EXISTS lead_signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lead_id INTEGER NOT NULL,
            signal_type TEXT NOT NULL,
            source_name TEXT NOT NULL,
            title TEXT NOT NULL,
            excerpt TEXT,
            source_url TEXT,
            detected_at TEXT NOT NULL,
            UNIQUE(lead_id, source_url, title)
        )
        """
    )
    conn.commit()
    conn.close()


def _normalize_company_key(name: str) -> str:
    low = name.lower().strip()
    low = re.sub(r"[\.,\-]", " ", low)
    low = re.sub(r"\b(lda|s\.?a\.?|sa|unipessoal|portugal|group|sgps)\b", "", low)
    low = re.sub(r"\s+", " ", low).strip()
    return low


def get_signals_for_lead(lead_id: int, include_noise: bool = False) -> List[Dict[str, Any]]:
    init_lead_discovery_tables()
    conn = get_db_connection()
    c = conn.cursor()
    c.execute(
        "SELECT id, lead_id, signal_type, source_name, title, excerpt, source_url, detected_at "
        "FROM lead_signals WHERE lead_id = ? ORDER BY id DESC",
        (lead_id,),
    )
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    if include_noise:
        return rows

    cleaned: List[Dict[str, Any]] = []
    seen_keys: set = set()
    seen_proof_excerpts: List[str] = []
    for r in rows:
        st = r.get("signal_type") or ""
        sn = r.get("source_name") or ""
        title = r.get("title") or ""
        excerpt = r.get("excerpt") or ""
        url = r.get("source_url") or ""

        if is_noisy_market_signal(st, title, excerpt, source_url=url, source_name=sn)[0]:
            continue
        if is_boilerplate_or_non_technical_signal(st, sn, title, excerpt, source_url=url)[0]:
            continue
        if is_achievement_or_self_promo_signal(st, sn, title, excerpt)[0]:
            continue
        if st in ("CORDIS I&D", "Projeto I&D PT", "PYME Innovadora (Ministerio Ciencia)"):
            if not validate_rd_project_open_pain(st, sn, title, excerpt)[0]:
                continue

        role, dedup_key, badge_label = classify_market_signal_role(st, sn, title, excerpt)
        if dedup_key in seen_keys:
            continue

        clean_ex = sanitize_signal_excerpt(excerpt)
        # Regra 1: Para sinais de consórcio/lista oficial, nunca usar meta-description da homepage
        if st in ("Ecossistema PT (Consórcio)", "Ecossistema PT (Lista Oficial)") and is_homepage_meta_description(title, clean_ex, source_url=url):
            clean_ex = get_official_consortium_description(sn, title)

        # Regra 3: Impedir que dois cartões técnicos da mesma empresa tenham excertos idênticos ou semelhança > 75%
        if role == "technical_proof" and clean_ex:
            if any(are_excerpts_near_duplicate(clean_ex, prev, threshold=0.75) for prev in seen_proof_excerpts):
                continue
            seen_proof_excerpts.append(clean_ex)

        seen_keys.add(dedup_key)

        item = dict(r)
        item["excerpt"] = clean_ex
        item["signal_role"] = role
        item["ecosystem_label"] = badge_label
        cleaned.append(item)

    return cleaned


def purge_noisy_lead_signals(db_path: str = DB_PATH) -> Dict[str, Any]:
    """Remove permanentemente da tabela `lead_signals` os sinais classificados como ruído institucional/prémio."""
    init_lead_discovery_tables()
    conn = get_db_connection(db_path)
    c = conn.cursor()
    c.execute("SELECT id, lead_id, signal_type, source_name, title, excerpt, source_url FROM lead_signals")
    rows = [dict(r) for r in c.fetchall()]
    to_delete: List[int] = []
    sample_removed: List[Dict[str, Any]] = []
    for r in rows:
        noisy, reason = is_noisy_market_signal(
            r.get("signal_type", ""),
            r.get("title", ""),
            r.get("excerpt", ""),
            source_url=r.get("source_url", ""),
            source_name=r.get("source_name", ""),
        )
        if noisy:
            to_delete.append(int(r["id"]))
            if len(sample_removed) < 15:
                sample_removed.append({
                    "id": r["id"],
                    "lead_id": r["lead_id"],
                    "signal_type": r["signal_type"],
                    "title": r["title"],
                    "reason": reason,
                })
    if to_delete:
        placeholders = ",".join("?" for _ in to_delete)
        c.execute(f"DELETE FROM lead_signals WHERE id IN ({placeholders})", tuple(to_delete))
        conn.commit()
    conn.close()
    return {
        "total_scanned": len(rows),
        "removed_count": len(to_delete),
        "remaining_count": len(rows) - len(to_delete),
        "sample_removed": sample_removed,
    }


def _enrich_job_signals_with_body(signals: List[Dict[str, Any]], max_jobs: int = 24) -> None:
    targets = [
        sig for sig in signals
        if sig.get("signal_type") in ("Vaga Ativa", "EURAXESS I&D", "BEP Pública")
        and not sig.get("body_text")
        and sig.get("source_url")
    ][:max_jobs]
    if not targets:
        return

    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = {pool.submit(fetch_job_description_text, sig["source_url"], 5): sig for sig in targets}
        for fut in as_completed(futs):
            sig = futs[fut]
            try:
                sig["body_text"] = fut.result()
            except Exception:
                sig["body_text"] = ""


def _probe_directory_candidates_for_problems(
    dir_signals: List[Dict[str, Any]],
    max_candidates: int = 60,
) -> Tuple[List[Dict[str, Any]], int]:
    """
    Membros de diretórios (BCSD, APIP, COTEC) NÃO criam leads sozinhos.
    Inspecciona relatórios ESG / Gestão (HTML & PDF) nos websites para promover apenas quem tem lacuna/problema real.
    """
    with_sites = [s for s in dir_signals if (s.get("website") or "").startswith("http")][:max_candidates]
    no_site_count = max(0, len(dir_signals) - len(with_sites))
    promoted: List[Dict[str, Any]] = []
    rejected = no_site_count

    if not with_sites:
        return promoted, rejected

    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = {
            pool.submit(
                discover_company_esg_and_management_reports,
                cand["company_name"],
                cand["website"],
                2,
                5,
            ): cand
            for cand in with_sites
        }
        for fut in as_completed(futs):
            cand = futs[fut]
            try:
                hits = fut.result()
            except Exception:
                hits = []
            if not hits:
                rejected += 1
                continue
            for h in hits:
                promoted.append({
                    "signal_type": h["signal_type"],
                    "source_name": h["source_name"],
                    "company_name": cand["company_name"],
                    "city": cand.get("city", "Portugal"),
                    "website": cand.get("website", ""),
                    "size_employees": cand.get("size_employees", "Indústria PT"),
                    "title": h["title"],
                    "excerpt": h["excerpt"],
                    "body_text": h.get("body_text", h["excerpt"]),
                    "problem_category": h.get("problem_category", ""),
                    "problem_summary": h.get("problem_summary", ""),
                    "source_url": h["source_url"],
                    "sector_hint": cand.get("sector_hint", ""),
                })
    return promoted, rejected


def run_portuguese_signal_scan(seed_benchmarks: List[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Executa varredura orientada a evidência de problemas/necessidades reais em Portugal.
    Empresas sem evidência explícita de problema ou necessidade por resolver NÃO são adicionadas como Leads.
    """
    init_lead_discovery_tables()
    now = datetime.now(timezone.utc).isoformat()

    conn = get_db_connection()
    c = conn.cursor()
    existing_map: Dict[str, int] = {}
    c.execute("SELECT id, company_name FROM leads")
    for r in c.fetchall():
        existing_map[_normalize_company_key(r["company_name"])] = r["id"]
    conn.close()

    # 1. Executar conectores em paralelo
    jobs_conn = NetEmpregosConnector()
    linkedin_conn = LinkedInPTConnector()
    euraxess_conn = EuraxessPTConnector()
    bep_conn = BepPTConnector()
    indeed_conn = IndeedPTConnector()
    hays_conn = HaysPTConnector()
    mp_conn = MichaelPagePTConnector()
    news_conn = GoogleNewsPTConnector()
    cordis_conn = CordisPTConnector()
    oa_conn = OpenAlexPTIndustryConnector()
    bcsd_conn = BCSDPortugalESGConnector()
    apip_conn = APIPPlasticsPTConnector()
    cotec_conn = COTECInovacaoPTConnector()
    esg_docs_conn = PactoPlasticosAndEsgNewsConnector()
    serper_conn = SerperFutureConnector()

    raw_signals: List[Dict[str, Any]] = []
    agency_market_signals: List[Dict[str, Any]] = []
    sources_audit: List[Dict[str, Any]] = []

    with ThreadPoolExecutor(max_workers=12) as pool:
        standard_futures = [
            pool.submit(jobs_conn.fetch_signals, 6),
            pool.submit(linkedin_conn.fetch_signals, 6),
            pool.submit(euraxess_conn.fetch_signals, 8),
            pool.submit(bep_conn.fetch_signals, 6),
            pool.submit(indeed_conn.fetch_signals, 6),
            pool.submit(news_conn.fetch_signals, 5),
            pool.submit(cordis_conn.fetch_signals, 2),
            pool.submit(oa_conn.fetch_signals, 4),
            pool.submit(bcsd_conn.fetch_signals, 45),
            pool.submit(apip_conn.fetch_signals, 60),
            pool.submit(cotec_conn.fetch_signals, 30),
            pool.submit(esg_docs_conn.fetch_signals, 8),
            pool.submit(serper_conn.fetch_industrial_signals, 6),
        ]
        agency_futures = [
            pool.submit(hays_conn.fetch_signals, 5),
            pool.submit(mp_conn.fetch_signals, 6),
        ]
        for fut in as_completed(standard_futures):
            sigs, audit = fut.result()
            raw_signals.extend(sigs)
            sources_audit.append(audit)
        for fut in as_completed(agency_futures):
            named_sigs, market_sigs, audit = fut.result()
            raw_signals.extend(named_sigs)
            agency_market_signals.extend(market_sigs)
            sources_audit.append(audit)

    sources_audit.append(serper_conn.status_info())

    # 2. Enriquecer vagas com texto real da descrição e diretórios com pesquisa de problemas em relatórios ESG/Gestão
    direct_candidates = [s for s in raw_signals if not s.get("is_directory_candidate")]
    directory_candidates = [s for s in raw_signals if s.get("is_directory_candidate")]

    _enrich_job_signals_with_body(direct_candidates, max_jobs=24)
    promoted_from_dirs, rejected_dir_count = _probe_directory_candidates_for_problems(directory_candidates, max_candidates=36)
    all_candidates = direct_candidates + promoted_from_dirs

    # 3. Classificar aplicando o portão estrito de evidência de problema/necessidade
    gemini_state = {"disabled": False}
    added_companies: List[Dict[str, Any]] = []
    signals_attached = 0
    rejected_no_problem = rejected_dir_count

    conn = get_db_connection()
    c = conn.cursor()

    for raw in all_candidates:
        classified = classify_signal_to_lead(raw, gemini_state)
        if not classified:
            rejected_no_problem += 1
            continue

        from .quality_gates import evaluate_industrial_admission, find_canonical_duplicate
        admitted, _rej_reason, sug_sector = evaluate_industrial_admission(
            company_name=classified["company_name"],
            website=classified.get("website") or "",
            sector=classified.get("sector") or "",
            activity_text=f"{classified.get('substrate_material') or ''} {classified.get('technical_challenge') or ''}",
            country=classified.get("country") or "PT",
            signal_origin=classified.get("signal_origin") or "",
        )
        if not admitted:
            rejected_no_problem += 1
            continue
        if sug_sector:
            classified["sector"] = sug_sector

        norm_key = _normalize_company_key(classified["company_name"])
        if len(norm_key) < 3:
            continue

        lead_id = existing_map.get(norm_key)
        if not lead_id:
            lead_id, _dup_type = find_canonical_duplicate(
                conn,
                company_name=classified["company_name"],
                website=classified.get("website") or "",
                nif=classified.get("nif") or "",
                country=classified.get("country") or "PT",
            )
        if not lead_id:
            for ex_key, ex_id in existing_map.items():
                if len(norm_key) >= 6 and (norm_key in ex_key or ex_key in norm_key):
                    lead_id = ex_id
                    break

        if not lead_id:
            c.execute(
                """
                INSERT INTO leads (
                    company_name, nif, cae, cae_description, country, city, website, size_employees,
                    primary_directive, regulatory_trigger, regulatory_deadline, urgency_level,
                    substrate_material, technical_challenge, target_trl, estimated_budget,
                    contact_name, contact_role, contact_email, contact_phone, contact_linkedin,
                    lead_score, status, notes, signal_origin, sector,
                    problem_summary, problem_category,
                    bench_hours, technician_hours, consumables_cost, sifide_rate,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    classified["company_name"], classified["nif"], classified["cae"], classified["cae_description"],
                    classified["country"], classified["city"], classified["website"], classified["size_employees"],
                    classified["primary_directive"], classified["regulatory_trigger"], classified["regulatory_deadline"],
                    classified["urgency_level"], classified["substrate_material"], classified["technical_challenge"],
                    classified["target_trl"], classified["estimated_budget"],
                    classified["contact_name"], classified["contact_role"], classified["contact_email"],
                    classified["contact_phone"], classified["contact_linkedin"],
                    classified["lead_score"], classified["status"], classified["notes"],
                    classified["signal_origin"], classified["sector"],
                    classified.get("problem_summary", ""), classified.get("problem_category", ""),
                    100, 75, 5200.0, 0.825, now, now,
                ),
            )
            lead_id = c.lastrowid
            existing_map[norm_key] = lead_id
            added_companies.append({
                "company_name": classified["company_name"],
                "sector": classified["sector"],
                "signal_origin": classified["signal_origin"],
                "problem_category": classified.get("problem_category", ""),
                "problem_summary": classified.get("problem_summary", ""),
                "city": classified["city"],
            })
        elif classified.get("website") or classified.get("problem_summary"):
            c.execute(
                """
                UPDATE leads
                SET website = COALESCE(NULLIF(website, ''), ?),
                    problem_summary = COALESCE(NULLIF(problem_summary, ''), ?),
                    problem_category = COALESCE(NULLIF(problem_category, ''), ?),
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    classified.get("website", ""),
                    classified.get("problem_summary", ""),
                    classified.get("problem_category", ""),
                    now,
                    lead_id,
                ),
            )

        sig = classified["signal_payload"]
        try:
            c.execute(
                """
                INSERT OR IGNORE INTO lead_signals (
                    lead_id, signal_type, source_name, title, excerpt, source_url, detected_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    lead_id,
                    sig["signal_type"],
                    sig["source_name"],
                    sig["title"],
                    sig["excerpt"],
                    sig["source_url"],
                    now,
                ),
            )
            if c.rowcount > 0:
                signals_attached += 1
        except Exception:
            pass

    conn.commit()
    conn.close()

    return {
        "message": (
            f"Varredura baseada em evidência de problemas concluída: {len(added_companies)} nova(s) lead(s) "
            f"com problema/necessidade comprovada, {signals_attached} sinais probatórios registados "
            f"e {rejected_no_problem} candidatos descartados por ausência de dor explícita."
        ),
        "added": len(added_companies),
        "signals_attached": signals_attached,
        "rejected_no_problem": rejected_no_problem,
        "raw_signals_scanned": len(raw_signals),
        "new_companies": added_companies,
        "agency_market_signals": agency_market_signals,
        "sources_audit": sources_audit,
    }


def requalify_database_by_problem_evidence(db_path: str = DB_PATH) -> Dict[str, Any]:
    """
    Reaudita toda a base de dados existente à luz da regra de evidência de problema:
    1. Remove sinais sem evidência real de problema (ex.: PR/RH, benchmark genérico, filiação APIP/BCSD/COTEC isolada).
    2. Para vagas ou empresas sem evidência clara, valida texto da vaga / imprensa de problemas / relatórios ESG.
    3. Mantém na tabela `leads` apenas empresas com pelo menos um problema/necessidade comprovada; remove as restantes.
    """
    init_lead_discovery_tables(db_path=db_path)
    conn = get_db_connection(db_path)
    c = conn.cursor()

    leads = [dict(r) for r in c.execute("SELECT * FROM leads ORDER BY id ASC").fetchall()]
    all_signals = [dict(r) for r in c.execute("SELECT * FROM lead_signals ORDER BY id ASC").fetchall()]

    # Enriquecer vagas ativas existentes que só têm resumo curto
    job_sigs_to_fetch = [
        s for s in all_signals
        if s["signal_type"] in ("Vaga Ativa", "EURAXESS I&D", "BEP Pública")
        and (s.get("source_url") or "").startswith("http")
        and len(s.get("excerpt") or "") < 240
    ][:30]
    job_bodies: Dict[int, str] = {}
    if job_sigs_to_fetch:
        with ThreadPoolExecutor(max_workers=8) as pool:
            futs = {pool.submit(fetch_job_description_text, s["source_url"], 5): s["id"] for s in job_sigs_to_fetch}
            for fut in as_completed(futs):
                sid = futs[fut]
                try:
                    job_bodies[sid] = fut.result()
                except Exception:
                    job_bodies[sid] = ""

    sigs_by_lead: Dict[int, List[Dict[str, Any]]] = {}
    for s in all_signals:
        sigs_by_lead.setdefault(s["lead_id"], []).append(s)

    purged_signals = 0
    valid_by_lead: Dict[int, List[Tuple[Dict[str, Any], Dict[str, Any]]]] = {}
    leads_needing_deep_probe: List[Dict[str, Any]] = []

    for lead in leads:
        lid = lead["id"]
        cname = lead["company_name"]
        website = (lead.get("website") or "").strip()
        is_seed_lead = (lead.get("signal_origin") or "") == "Conta-Alvo Seed PT"
        sig_context = " ".join(
            f"{s.get('title') or ''} {s.get('excerpt') or ''}" for s in sigs_by_lead.get(lid, [])
        )
        if not is_seed_lead and is_non_client_entity(cname, f"{website} {lead.get('problem_summary') or ''} {sig_context}"):
            c.execute("DELETE FROM lead_signals WHERE lead_id = ?", (lid,))
            purged_signals += len(sigs_by_lead.get(lid, []))
            continue
        if website and not is_seed_lead:
            ok_dom, _ = validate_pt_company_identity_and_domain(
                cname,
                website,
                page_text=" ".join(
                    f"{s.get('title') or ''} {s.get('excerpt') or ''}" for s in sigs_by_lead.get(lid, [])
                ),
            )
            if not ok_dom:
                c.execute("DELETE FROM lead_signals WHERE lead_id = ?", (lid,))
                purged_signals += len(sigs_by_lead.get(lid, []))
                continue

        valid_list: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
        for s in sigs_by_lead.get(lid, []):
            body = job_bodies.get(s["id"], "")
            ev = evaluate_problem_evidence(
                s["signal_type"],
                s["title"],
                excerpt=s.get("excerpt") or "",
                body_text=body or (s.get("excerpt") or ""),
                source_url=s.get("source_url") or "",
            )
            if ev["has_explicit_problem"]:
                if body and ev["evidence_quote"]:
                    c.execute("UPDATE lead_signals SET excerpt = ? WHERE id = ?", (ev["evidence_quote"][:300], s["id"]))
                    s["excerpt"] = ev["evidence_quote"][:300]
                valid_list.append((s, ev))
            else:
                c.execute("DELETE FROM lead_signals WHERE id = ?", (s["id"],))
                purged_signals += 1

        if valid_list:
            valid_by_lead[lid] = valid_list
        else:
            leads_needing_deep_probe.append(lead)

    conn.commit()

    # Segunda oportunidade justa antes de excluir: procurar problemas reais em imprensa & ESG para empresas com website ou histórico
    now = datetime.now(timezone.utc).isoformat()
    probe_targets = leads_needing_deep_probe[:45]

    def _deep_probe(lead_row: Dict[str, Any]) -> Tuple[int, List[Dict[str, Any]]]:
        found: List[Dict[str, Any]] = []
        if lead_row.get("website"):
            found.extend(_fetch_company_esg_signals(lead_row["company_name"], lead_row["website"], max_items=2))
        found.extend(_fetch_company_news_signals(lead_row["company_name"], max_items=2))
        return lead_row["id"], found

    if probe_targets:
        with ThreadPoolExecutor(max_workers=8) as pool:
            for lid, found_sigs in pool.map(_deep_probe, probe_targets):
                for fs in found_sigs:
                    ev = evaluate_problem_evidence(
                        fs["signal_type"],
                        fs["title"],
                        excerpt=fs.get("excerpt") or "",
                        body_text=fs.get("body_text") or fs.get("excerpt") or "",
                        source_url=fs.get("source_url") or "",
                    )
                    if not ev["has_explicit_problem"]:
                        continue
                    try:
                        c.execute(
                            """
                            INSERT OR IGNORE INTO lead_signals (
                                lead_id, signal_type, source_name, title, excerpt, source_url, detected_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?)
                            """,
                            (lid, fs["signal_type"], fs["source_name"], fs["title"], ev["evidence_quote"][:300], fs["source_url"], now),
                        )
                    except Exception:
                        pass
                    valid_by_lead.setdefault(lid, []).append((fs, ev))
        conn.commit()

    kept_leads = 0
    removed_leads = 0
    removed_sample: List[str] = []
    lead_cols = {r[1] for r in c.execute("PRAGMA table_info(leads)").fetchall()}

    try:
        for lead in leads:
            lid = lead["id"]
            cname = lead["company_name"]
            website = (lead.get("website") or "").strip()
            is_seed_lead = (lead.get("signal_origin") or "") == "Conta-Alvo Seed PT"
            valids = valid_by_lead.get(lid, [])
            best_sig, best_ev = max(valids, key=lambda pair: pair[1].get("problem_score", 0)) if valids else (None, None)

            combined_ev = ""
            tech_challenge, reg_trigger, substrate, directive = "", "", "", ""
            if is_seed_lead:
                # Preservar sempre o desafio químico/material real e o domínio oficial validados do seed PT
                tech_challenge = (lead.get("technical_challenge") or "").strip()
                reg_trigger = (lead.get("regulatory_trigger") or "").strip()
                substrate = (lead.get("substrate_material") or "").strip()
                directive = (lead.get("primary_directive") or "").strip()
                combined_ev = " ".join(
                    [
                        tech_challenge,
                        lead.get("problem_summary") or "",
                        *(f"{s.get('title') or ''} {s.get('excerpt') or ''}" for s, _ in valids),
                    ]
                )
            elif valids and best_sig and best_ev:
                combined_ev = " ".join(
                    [
                        best_ev.get("problem_summary") or "",
                        best_ev.get("evidence_quote") or "",
                        *(f"{s.get('title') or ''} {s.get('excerpt') or ''}" for s, _ in valids),
                    ]
                )
                sig_info = derive_signal_first_technical_challenge(
                    combined_ev,
                    lead.get("sector") or "",
                    best_ev.get("problem_category") or "",
                )
                tech_challenge = sig_info.get("technical_challenge") or ""
                reg_trigger = sig_info.get("regulatory_trigger") or ""
                substrate = sig_info.get("substrate_material") or ""
                directive = sig_info.get("primary_directive") or ""

            if not is_seed_lead and (not valids or not tech_challenge or is_non_client_entity(cname, website)):
                removed_leads += 1
                if len(removed_sample) < 15:
                    removed_sample.append(cname)
                c.execute("DELETE FROM lead_signals WHERE lead_id = ?", (lid,))
                c.execute("DELETE FROM leads WHERE id = ?", (lid,))
                continue

            # Verificar decisor técnico válido e capacidade industrial PT para calibração estrita (Regra 4)
            has_valid_dm = False
            try:
                dm_rows = c.execute(
                    "SELECT full_name, role, email, email_status, linkedin_url, source_url, fit_score FROM lead_decision_makers WHERE lead_id = ?",
                    (lid,),
                ).fetchall()
                for dm in dm_rows:
                    dm_d = dict(dm)
                    if is_excluded_decision_maker_role(dm_d.get("role") or ""):
                        continue
                    if (dm_d.get("fit_score") or 0) < 40:
                        continue
                    if dm_d.get("email") or dm_d.get("linkedin_url") or dm_d.get("source_url"):
                        has_valid_dm = True
                        break
            except Exception:
                has_valid_dm = False

            has_pt_capacity = has_active_pt_presence(
                cname,
                domain_or_url=website or ((best_sig or {}).get("source_url") or ""),
                text=combined_ev,
                city=f"{lead.get('city') or ''} {lead.get('country') or ''}".strip(),
            )
            funding_info = detect_pt_funding_and_outsourcing_trigger(
                combined_ev,
                is_job_signal=(bool(best_sig) and best_sig.get("signal_type") in ("Vaga Ativa", "EURAXESS I&D", "BEP Pública")),
            )
            score_res = compute_calibrated_lead_score(
                has_specific_problem=True,
                has_pt_industrial_capacity=has_pt_capacity,
                has_validated_technical_dm=has_valid_dm,
                problem_strength=int((best_ev or {}).get("problem_score", 82)),
                funding_bonus_pts=int(funding_info.get("bonus_points", 0)),
            )
            calibrated_score = int(score_res["score"])

            # Atualizar resumo de problema, desafio Signal-First e score recalibrado (Regra 1 & 4)
            kept_leads += 1
            updates = {
                "problem_summary": (lead.get("problem_summary") or "") if is_seed_lead else best_ev["problem_summary"][:240],
                "problem_category": (lead.get("problem_category") or "") if is_seed_lead else best_ev["problem_category"],
                "signal_origin": "Conta-Alvo Seed PT" if is_seed_lead else best_sig["signal_type"],
                "technical_challenge": tech_challenge,
                "regulatory_trigger": reg_trigger,
                "substrate_material": substrate,
                "primary_directive": directive,
                "lead_score": calibrated_score,
                "updated_at": now,
            }
            valid_updates = {k: v for k, v in updates.items() if k in lead_cols}
            set_clause = ", ".join(f"{k} = ?" for k in valid_updates)
            c.execute(f"UPDATE leads SET {set_clause} WHERE id = ?", (*valid_updates.values(), lid))

        # Limpar registos órfãos de enriquecimento/viabilidade se as tabelas existirem
        for tbl in ("lead_decision_makers", "lead_enrichment_runs", "feasibility_reports"):
            try:
                c.execute(f"DELETE FROM {tbl} WHERE lead_id NOT IN (SELECT id FROM leads)")
            except Exception:
                pass

        conn.commit()
    finally:
        conn.close()
    return {
        "kept_leads_with_problem": kept_leads,
        "removed_leads_without_problem": removed_leads,
        "purged_non_problem_signals": purged_signals,
        "removed_sample": removed_sample,
    }
