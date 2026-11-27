"""
Gestão da Área 2 (Revisão Manual pelos Cientistas para Leads sem Solução) e
Área 3 (Ideias Science 351 — Oportunidades Proativas por Cliente ou por Indústria).

Todas as 3 áreas partilham o mesmo motor científico global, o mesmo cálculo interno de avença
(160 créditos/mês + Índice Big Mac + 1.º Contacto sem Preço) e a mesma geração multilingue (PT/ES/EN).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
from typing import Any, Dict, List, Optional

from country_rules import (
    calculate_retainer_cpq,
    get_big_mac_multiplier,
    normalize_country,
)
from db_core import get_db_connection
from proposal_i18n import (
    generate_multilingual_proposal_content,
    normalize_proposal_language,
)
from scientific_engine.config import DB_PATH
from scientific_engine.connectors import (
    CordisScientificConnector,
    DigitalCsicConnector,
    EpoOpsConnector,
    OepmInvenesConnector,
    OpenAlexConnector,
)


def init_ideas_table(db_path: Optional[str] = None) -> None:
    conn = get_db_connection(db_path or DB_PATH)
    c = conn.cursor()
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS science351_ideas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            target_mode TEXT DEFAULT 'industry',
            target_lead_id INTEGER,
            target_company_name TEXT DEFAULT '',
            target_website TEXT DEFAULT '',
            target_sector TEXT DEFAULT '',
            country TEXT DEFAULT 'PT',
            substrate_material TEXT DEFAULT '',
            proposed_solution TEXT DEFAULT '',
            technical_rationale TEXT DEFAULT '',
            scientific_evidence_json TEXT DEFAULT '[]',
            matched_leads_json TEXT DEFAULT '[]',
            proposal_language TEXT DEFAULT 'PT',
            retainer_months INTEGER DEFAULT 3,
            big_mac_multiplier REAL DEFAULT 1.0,
            first_contact_no_price INTEGER DEFAULT 1,
            proposal_json TEXT DEFAULT '{}',
            status TEXT DEFAULT 'Ativa',
            created_at TEXT,
            updated_at TEXT
        )
        """
    )
    conn.commit()
    conn.close()


def _parse_tests_input(raw_tests: Any) -> List[Dict[str, str]]:
    if isinstance(raw_tests, list):
        out = []
        for item in raw_tests:
            if isinstance(item, dict):
                out.append({
                    "standard": str(item.get("standard") or "ISO / ASTM").strip(),
                    "test_name": str(item.get("test_name") or item.get("name") or item.get("standard") or "Ensaio Laboratorial").strip(),
                    "purpose": str(item.get("purpose") or item.get("objective") or "Validação experimental em bancada").strip(),
                })
            elif str(item).strip():
                s = str(item).strip()
                out.append({"standard": s, "test_name": s, "purpose": "Validação laboratorial definida pelo cientista"})
        return out
    text = str(raw_tests or "").strip()
    if not text:
        return [{"standard": "ISO / ASTM", "test_name": "Ensaios Físico-Químicos e Funcionais", "purpose": "Validação de desempenho da formulação proposta"}]
    parts = [p.strip() for p in text.replace("\n", ";").split(";") if p.strip()]
    return [
        {"standard": p[:40], "test_name": p, "purpose": "Validação laboratorial definida pelo cientista"}
        for p in parts[:6]
    ]


def save_manual_scientist_solution(
    lead_id: int,
    payload: Dict[str, Any],
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Grava uma solução alternativa manual criada pelo cientista numa lead em NO_VIABLE_SOLUTION,
    promovendo o estado para 'VIABLE_CANDIDATES (Solução Cientista)' para permitir geração uniforme
    de propostas (PT/ES/EN).
    """
    target_db = db_path or DB_PATH
    conn = get_db_connection(target_db)
    c = conn.cursor()
    lead_row = c.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
    if not lead_row:
        conn.close()
        raise ValueError(f"Lead {lead_id} não encontrada.")
    lead = dict(lead_row)

    prev_rep_row = c.execute(
        "SELECT report_json FROM feasibility_reports WHERE lead_id = ? ORDER BY id DESC LIMIT 1",
        (lead_id,),
    ).fetchone()
    prev_rep: Dict[str, Any] = {}
    if prev_rep_row and prev_rep_row["report_json"]:
        try:
            prev_rep = json.loads(prev_rep_row["report_json"])
        except Exception:
            prev_rep = {}

    formulation_title = str(payload.get("formulation_title") or payload.get("title") or "").strip()
    technical_rationale = str(payload.get("technical_rationale") or payload.get("rationale") or "").strip()
    if not formulation_title or not technical_rationale:
        conn.close()
        raise ValueError("Título da formulação e racional técnico são obrigatórios.")

    scientist_name = str(payload.get("scientist_name") or lead.get("scientist_name") or "Cientista Sénior Science 351").strip()
    cost_tier = int(payload.get("cost_tier") or 2)
    cost_tier = max(1, min(5, cost_tier))
    cost_unit = str(payload.get("cost_unit") or "€/kg de formulação").strip()
    unit_cost_summary = str(payload.get("unit_cost_summary") or "2.50 - 6.00 €/kg (estimativa cientista)").strip()

    raw_comps = payload.get("compounds") or []
    if isinstance(raw_comps, str):
        raw_comps = [x.strip() for x in raw_comps.split(",") if x.strip()]
    active_compounds = [{"name": str(x), "role": "Ativo definido pelo cientista"} for x in raw_comps[:6]]
    if not active_compounds:
        active_compounds = [{"name": formulation_title[:60], "role": "Formulação proprietária Science 351"}]

    lab_tests = _parse_tests_input(payload.get("lab_tests"))
    substrate = str(payload.get("substrate_material") or lead.get("substrate_material") or "Substrato industrial").strip()
    challenge = str(payload.get("technical_challenge") or lead.get("technical_challenge") or "Desafio técnico industrial").strip()
    directive = str(lead.get("primary_directive") or "PPWR").strip()

    manual_status = "VIABLE_CANDIDATES (Solução Cientista)"
    candidate = {
        "id": "SCIENTIST-MANUAL-01",
        "title": formulation_title,
        "name": formulation_title,
        "solution_probability": 90.0,
        "chemical_formulation": {
            "summary": technical_rationale,
            "active_compounds": active_compounds,
        },
        "mechanical_synergy": {
            "process_rationale": f"Rota desenhada manualmente por {scientist_name} para integração industrial.",
            "literature_mechanical_signals": [],
            "recommended_astm_iso_tests": lab_tests,
        },
        "cost_evaluation": {
            "tier": cost_tier,
            "label": f"Patamar {cost_tier}/5",
            "unit_cost": {"display_text": unit_cost_summary, "unit": cost_unit},
        },
        "supporting_references": prev_rep.get("doi_references") or [],
    }

    report = {
        "company": lead.get("company_name") or f"Lead {lead_id}",
        "directive": directive,
        "substrate": substrate,
        "challenge": challenge,
        "feasibility_status": manual_status,
        "synthesis_mode": "scientist_manual_solution",
        "top_probability": 90.0,
        "top_solution_probability": 90.0,
        "top_cost_tier": cost_tier,
        "top_cost_label": f"Patamar {cost_tier}/5",
        "top_unit_cost_summary": unit_cost_summary,
        "cost_unit": cost_unit,
        "executive_summary": (
            f"Solução alternativa validada manualmente por {scientist_name}: {formulation_title}. "
            f"{technical_rationale}"
        ),
        "candidate_solutions": [candidate],
        "discovery_questions": prev_rep.get("discovery_questions") or [
            "Quais os parâmetros térmicos e de viscosidade da linha de produção atual?",
            "Existem amostras de substrato disponíveis para validação experimental em bancada?",
        ],
        "doi_references": prev_rep.get("doi_references") or [],
        "sources_audit": prev_rep.get("sources_audit") or [],
        "validation_coherence": {"valid": True, "violations": [], "manual_scientist_override": True},
        "scientist_author": scientist_name,
    }

    now = datetime.now(timezone.utc).isoformat()
    prob_hash = hashlib.sha256(f"manual::{lead_id}::{formulation_title}::{now}".encode("utf-8")).hexdigest()[:32]
    c.execute(
        """
        INSERT INTO feasibility_reports (
            lead_id, problem_hash, substrate, challenge, directive,
            feasibility_status, top_probability, report_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            lead_id,
            prob_hash,
            substrate,
            challenge,
            directive,
            manual_status,
            90.0,
            json.dumps(report, ensure_ascii=False),
            now,
        ),
    )
    c.execute(
        """
        UPDATE leads SET
            scientist_approved = 1,
            scientist_name = ?,
            scientist_notes = ?,
            updated_at = ?
        WHERE id = ?
        """,
        (scientist_name, f"[Solução Manual] {formulation_title}: {technical_rationale[:300]}", now, lead_id),
    )
    conn.commit()
    conn.close()
    return report


def rewrite_lead_challenge_and_rerun_rag(
    lead_id: int,
    payload: Dict[str, Any],
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Atualiza o desafio técnico / substrato da lead e re-executa o motor RAG no pool científico global."""
    from scientific_engine.synthesizer import analyze_feasibility

    target_db = db_path or DB_PATH
    conn = get_db_connection(target_db)
    c = conn.cursor()
    row = c.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
    if not row:
        conn.close()
        raise ValueError(f"Lead {lead_id} não encontrada.")
    lead = dict(row)

    new_substrate = str(payload.get("substrate_material") or lead.get("substrate_material") or "").strip()
    new_challenge = str(payload.get("technical_challenge") or lead.get("technical_challenge") or "").strip()
    if not new_challenge:
        conn.close()
        raise ValueError("O novo desafio técnico não pode estar vazio.")

    now = datetime.now(timezone.utc).isoformat()
    c.execute(
        "UPDATE leads SET substrate_material = ?, technical_challenge = ?, updated_at = ? WHERE id = ?",
        (new_substrate, new_challenge, now, lead_id),
    )
    conn.commit()
    conn.close()

    return analyze_feasibility(
        substrate=new_substrate or "Substrato industrial",
        challenge=new_challenge,
        directive=str(lead.get("primary_directive") or "PPWR"),
        company_name=str(lead.get("company_name") or ""),
        lead_id=lead_id,
        cae=str(lead.get("cae") or ""),
        sector=str(lead.get("sector") or ""),
    )


def _fetch_global_scientific_evidence_for_idea(query_text: str) -> List[Dict[str, Any]]:
    """Consulta o pool científico e de patentes GLOBAL para anexar referências reais à ideia."""
    oa = OpenAlexConnector()
    csic = DigitalCsicConnector()
    epo = EpoOpsConnector()
    oepm = OepmInvenesConnector()
    cordis = CordisScientificConnector()

    evidence: List[Dict[str, Any]] = []
    seen = set()

    with ThreadPoolExecutor(max_workers=5) as pool:
        futs = [
            pool.submit(oa.search, query_text, 4, "chemistry"),
            pool.submit(csic.search, query_text, 3),
            pool.submit(cordis.search, query_text, 3),
        ]
        if epo.status_info().get("status") == "configured":
            futs.append(pool.submit(epo.search, query_text, 3))
            futs.append(pool.submit(oepm.search, query_text, 3))
        for f in as_completed(futs):
            try:
                docs, _audit = f.result()
                for d in docs or []:
                    key = str(d.get("doi") or d.get("url") or d.get("title") or "").lower()
                    if not key or key in seen:
                        continue
                    seen.add(key)
                    evidence.append({
                        "source": d.get("source"),
                        "title": d.get("title"),
                        "year": d.get("year"),
                        "doi": d.get("doi"),
                        "url": d.get("url"),
                        "venue": d.get("venue"),
                    })
            except Exception:
                continue
    return evidence[:12]


def _find_matching_leads_for_industry(sector: str, country: str, db_path: str) -> List[Dict[str, Any]]:
    conn = get_db_connection(db_path)
    c = conn.cursor()
    sec = (sector or "").strip()
    cc = normalize_country(country) if country else ""

    sql = "SELECT id, company_name, country, sector, website, contact_name, lead_score FROM leads WHERE 1=1"
    params: List[Any] = []
    if sec:
        sql += " AND LOWER(COALESCE(sector, '')) LIKE LOWER(?)"
        params.append(f"%{sec}%")
    if cc == "ES":
        sql += " AND UPPER(TRIM(COALESCE(country, ''))) IN ('ES', 'ESP', 'ESPANHA', 'ESPAÑA', 'SPAIN')"
    elif cc == "PT":
        sql += " AND (country IS NULL OR TRIM(country) = '' OR UPPER(TRIM(country)) IN ('PT', 'PORTUGAL'))"
    sql += " ORDER BY lead_score DESC, id ASC LIMIT 12"

    c.execute(sql, tuple(params))
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


def _serialize_idea_row(row: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(row)
    for k, default in (
        ("scientific_evidence_json", []),
        ("matched_leads_json", []),
        ("proposal_json", {}),
    ):
        raw = out.pop(k, None)
        dest_key = k.replace("_json", "")
        try:
            out[dest_key] = json.loads(raw) if raw else default
        except Exception:
            out[dest_key] = default
    out["first_contact_no_price"] = bool(out.get("first_contact_no_price", 1))
    return out


def list_science_ideas(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    target_db = db_path or DB_PATH
    init_ideas_table(target_db)
    conn = get_db_connection(target_db)
    c = conn.cursor()
    c.execute("SELECT * FROM science351_ideas ORDER BY id DESC")
    rows = [_serialize_idea_row(dict(r)) for r in c.fetchall()]
    conn.close()
    return rows


def create_science_idea(payload: Dict[str, Any], db_path: Optional[str] = None) -> Dict[str, Any]:
    """Cria uma Ideia Science 351 (cliente específico ou indústria), anexa evidência global e gera proposta PT/ES/EN."""
    target_db = db_path or DB_PATH
    init_ideas_table(target_db)

    title = str(payload.get("title") or "").strip()
    substrate = str(payload.get("substrate_material") or "").strip()
    proposed_solution = str(payload.get("proposed_solution") or "").strip()
    if not title or not proposed_solution:
        raise ValueError("Título da oportunidade e solução proposta pela Science 351 são obrigatórios.")

    target_mode = "client" if str(payload.get("target_mode") or "").strip().lower() == "client" else "industry"
    country = normalize_country(payload.get("country"))
    target_lead_id = int(payload["target_lead_id"]) if payload.get("target_lead_id") else None
    target_company_name = str(payload.get("target_company_name") or "").strip()
    target_website = str(payload.get("target_website") or "").strip()
    target_sector = str(payload.get("target_sector") or "Embalagens & Plásticos").strip()
    technical_rationale = str(payload.get("technical_rationale") or proposed_solution).strip()
    contact_email = str(payload.get("contact_email") or "").strip()

    if target_mode == "client" and target_lead_id:
        conn = get_db_connection(target_db)
        c = conn.cursor()
        lrow = c.execute("SELECT company_name, website, sector, country, contact_email FROM leads WHERE id = ?", (target_lead_id,)).fetchone()
        conn.close()
        if lrow:
            target_company_name = target_company_name or str(lrow["company_name"] or "")
            target_website = target_website or str(lrow["website"] or "")
            target_sector = str(lrow["sector"] or target_sector)
            country = normalize_country(payload.get("country") or lrow["country"])
            contact_email = contact_email or str(lrow["contact_email"] or "")

    proposal_lang = normalize_proposal_language(payload.get("proposal_language") or payload.get("language"), country)
    duration_months = 6 if int(payload.get("duration_months") or payload.get("retainer_months") or 3) >= 6 else 3
    bmac = get_big_mac_multiplier(country, override=payload.get("big_mac_multiplier"))
    first_contact_no_price = True if payload.get("first_contact_no_price") is None else bool(payload.get("first_contact_no_price"))
    use_llm = bool(payload.get("use_llm_translation", True))

    # 1. Evidência científica & patentes do pool GLOBAL
    query_str = f"{substrate} {title} {proposed_solution}"[:160]
    evidence = _fetch_global_scientific_evidence_for_idea(query_str) if payload.get("fetch_evidence", True) else []

    # 2. Empresas compatíveis na BD (quando modo indústria)
    matched_leads = _find_matching_leads_for_industry(target_sector, country, target_db) if target_mode == "industry" else []

    # 3. Avença interna (160 créditos/mês + Big Mac) + Proposta multilingue uniforme
    display_target = target_company_name if (target_mode == "client" and target_company_name) else f"Indústria {target_sector} ({country})"
    retainer_res = calculate_retainer_cpq(
        country=country,
        bench_hours=float(payload.get("bench_hours") or 80),
        technician_hours=float(payload.get("technician_hours") or 60),
        consumables_cost=float(payload.get("consumables_cost") or 4500.0),
        duration_months=duration_months,
        margin_discount=float(payload.get("proposal_discount") or 0.0),
        big_mac_multiplier=bmac,
        first_contact_no_price=first_contact_no_price,
        company_name=display_target,
        contact_email=contact_email,
    )

    synthetic_report = {
        "executive_summary": f"Oportunidade Proativa Science 351 — {title}. {technical_rationale}",
        "candidate_solutions": [
            {
                "id": "IDEA-351-01",
                "title": title,
                "chemical_formulation": {
                    "summary": proposed_solution,
                    "active_compounds": [{"name": substrate or title[:40]}],
                },
                "mechanical_synergy": {
                    "recommended_astm_iso_tests": _parse_tests_input(payload.get("lab_tests")),
                },
            }
        ],
    }
    multilingual = generate_multilingual_proposal_content(
        language=proposal_lang,
        country=country,
        company_name=display_target,
        sector=target_sector,
        directive=str(payload.get("directive") or ("PPWR / Ley 7/2022" if country == "ES" else "PPWR / REACH")),
        substrate=substrate or "Substrato industrial",
        challenge=title,
        report_data=synthetic_report,
        retainer_res=retainer_res,
        use_llm_translation=use_llm,
    )

    proposal_bundle = {
        **retainer_res,
        "proposal_language": proposal_lang,
        "proposal_language_label": multilingual["proposal_language_label"],
        "client_export_summary": multilingual["proposal_document_text"],
        "multilingual_proposal": multilingual,
        "pdf_filename": f"Science351_Ideia_{proposal_lang}.txt",
    }

    now = datetime.now(timezone.utc).isoformat()
    conn = get_db_connection(target_db)
    c = conn.cursor()
    c.execute(
        """
        INSERT INTO science351_ideas (
            title, target_mode, target_lead_id, target_company_name, target_website, target_sector,
            country, substrate_material, proposed_solution, technical_rationale,
            scientific_evidence_json, matched_leads_json, proposal_language,
            retainer_months, big_mac_multiplier, first_contact_no_price, proposal_json,
            status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Ativa', ?, ?)
        """,
        (
            title,
            target_mode,
            target_lead_id,
            target_company_name,
            target_website,
            target_sector,
            country,
            substrate,
            proposed_solution,
            technical_rationale,
            json.dumps(evidence, ensure_ascii=False),
            json.dumps(matched_leads, ensure_ascii=False),
            proposal_lang,
            duration_months,
            bmac,
            1 if first_contact_no_price else 0,
            json.dumps(proposal_bundle, ensure_ascii=False),
            now,
            now,
        ),
    )
    idea_id = int(c.lastrowid)
    conn.commit()
    row = c.execute("SELECT * FROM science351_ideas WHERE id = ?", (idea_id,)).fetchone()
    conn.close()
    return _serialize_idea_row(dict(row))


def apply_idea_to_lead(
    idea_id: int,
    payload: Dict[str, Any],
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Aplica uma Ideia Science 351 a uma empresa existente (lead_id) ou cria nova lead e gera proposta uniforme."""
    target_db = db_path or DB_PATH
    init_ideas_table(target_db)
    conn = get_db_connection(target_db)
    c = conn.cursor()
    row = c.execute("SELECT * FROM science351_ideas WHERE id = ?", (idea_id,)).fetchone()
    if not row:
        conn.close()
        raise ValueError(f"Ideia {idea_id} não encontrada.")
    idea = _serialize_idea_row(dict(row))

    lead_id = int(payload["lead_id"]) if payload.get("lead_id") else (int(idea["target_lead_id"]) if idea.get("target_lead_id") else None)
    now = datetime.now(timezone.utc).isoformat()

    if not lead_id:
        cname = str(payload.get("company_name") or idea.get("target_company_name") or "").strip()
        if not cname:
            conn.close()
            raise ValueError("Indique lead_id existente ou company_name para criar nova lead.")
        cweb = str(payload.get("website") or idea.get("target_website") or "").strip()
        cc = normalize_country(payload.get("country") or idea.get("country"))
        bmac = get_big_mac_multiplier(cc)
        c.execute(
            """
            INSERT INTO leads (
                company_name, country, website, primary_directive, urgency_level,
                substrate_material, technical_challenge, target_trl, estimated_budget,
                contact_name, lead_score, status, notes, signal_origin, sector,
                retainer_months, retainer_credits, big_mac_multiplier, first_contact_no_price,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'Alta', ?, ?, 'TRL 4-6', ?, 'Decisor por Enriquecer', 82, 'Novo', ?, 'Ideia Science 351', ?, ?, 160, ?, 1, ?, ?)
            """,
            (
                cname,
                cc,
                cweb,
                "PPWR / Ley 7/2022" if cc == "ES" else "PPWR / REACH",
                idea.get("substrate_material") or "",
                idea.get("title") or "",
                round(10000.0 * bmac * int(idea.get("retainer_months") or 3), 2),
                f"[Ideia Science 351 #{idea_id}] {idea.get('proposed_solution') or ''}",
                idea.get("target_sector") or "",
                int(idea.get("retainer_months") or 3),
                bmac,
                now,
                now,
            ),
        )
        lead_id = int(c.lastrowid)
        conn.commit()
    conn.close()

    # Gravar solução da ideia como VIABLE_CANDIDATES (Solução Cientista) na lead alvo
    save_manual_scientist_solution(
        lead_id,
        {
            "formulation_title": idea["title"],
            "technical_rationale": idea["proposed_solution"],
            "substrate_material": idea.get("substrate_material") or "",
            "scientist_name": "Equipa Science 351 (Ideia Proativa)",
        },
        db_path=target_db,
    )

    # Gerar proposta multilingue uniforme para esta empresa
    conn = get_db_connection(target_db)
    c = conn.cursor()
    lrow = dict(c.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone())
    conn.close()
    lang = normalize_proposal_language(payload.get("proposal_language") or idea.get("proposal_language"), lrow.get("country"))
    first_contact_no_price = bool(payload.get("first_contact_no_price", idea.get("first_contact_no_price", True)))
    retainer_res = calculate_retainer_cpq(
        country=lrow.get("country"),
        bench_hours=float(lrow.get("bench_hours") or 80),
        technician_hours=float(lrow.get("technician_hours") or 60),
        consumables_cost=float(lrow.get("consumables_cost") or 4500.0),
        duration_months=int(payload.get("duration_months") or idea.get("retainer_months") or 3),
        big_mac_multiplier=float(lrow.get("big_mac_multiplier") or get_big_mac_multiplier(lrow.get("country"))),
        first_contact_no_price=first_contact_no_price,
        company_name=str(lrow.get("company_name") or ""),
        contact_email=str(lrow.get("contact_email") or ""),
    )
    multilingual = generate_multilingual_proposal_content(
        language=lang,
        country=lrow.get("country"),
        company_name=str(lrow.get("company_name") or ""),
        sector=str(lrow.get("sector") or idea.get("target_sector") or ""),
        directive=str(lrow.get("primary_directive") or "PPWR"),
        substrate=str(idea.get("substrate_material") or lrow.get("substrate_material") or ""),
        challenge=str(idea.get("title") or ""),
        report_data={
            "executive_summary": f"{idea['title']}: {idea['proposed_solution']}",
            "candidate_solutions": [
                {
                    "title": idea["title"],
                    "chemical_formulation": {"summary": idea["proposed_solution"], "active_compounds": []},
                    "mechanical_synergy": {"recommended_astm_iso_tests": []},
                }
            ],
        },
        retainer_res=retainer_res,
        use_llm_translation=bool(payload.get("use_llm_translation", True)),
    )
    return {
        "lead_id": lead_id,
        "company_name": lrow.get("company_name"),
        "country": normalize_country(lrow.get("country")),
        "feasibility_status": "VIABLE_CANDIDATES (Solução Cientista)",
        "proposal_language": lang,
        "retainer": retainer_res,
        "multilingual_proposal": multilingual,
        "pdf_filename": f"Science351_Proposta_Tecnica_Lead_{lead_id}_{lang}.txt",
    }
