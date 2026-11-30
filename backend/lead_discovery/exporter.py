"""
Exportação completa do Pipeline & Dossiês de Leads ("Abrir Ciclo") para Excel (.xlsx).

Gera um livro multi-aba com `openpyxl`:
1. "Leads (Pipeline Completo)": toda a tabela de leads + resumo completo de todas as secções
   da janela "Abrir Ciclo" (Decisores, Dossiê 4 Pilares, Passo 1 RAG/Custos, Passo 2 Homologação,
   Passo 3 Orçamentação CPQ & SIFIDE II).
2. "Sinais & Pilares": todos os registos de sinais probatórios (Imprensa, Vagas, ESG/Gestão, I&D).
3. "Decisores Waterfall": todos os candidatos encontrados, emails, LinkedIn, fit score e auditoria MX/domínio.
4. "Viabilidade & Formulações": todas as formulações químicas/mecânicas propostas, decomposição de custos
   e ensaios mecânicos, riscos, referências DOI e questões de descoberta.
"""
import io
import json
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from db_core import get_db_connection
from scientific_engine.config import DB_PATH

from .enrichment import get_lead_enrichment_details
from .justification import build_lead_qualification_dossier
from .pain_maturity import OPEN_INNOVATION_SIGNAL_TYPE, extract_open_innovation_challenge

_ILLEGAL_XML_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _clean_cell(val: Any) -> Any:
    if val is None:
        return ""
    if isinstance(val, (int, float, bool)):
        return val
    txt = _ILLEGAL_XML_RE.sub("", str(val)).strip()
    if len(txt) > 32000:
        txt = txt[:31990] + "…"
    return txt


def _compute_cpq_metrics(lead: Dict[str, Any]) -> Dict[str, Any]:
    bench_h = float(lead.get("bench_hours") or 0)
    tech_h = float(lead.get("technician_hours") or 0)
    cons = float(lead.get("consumables_cost") or 0)
    disc = float(lead.get("proposal_discount") or 0)
    sifide_raw = str(lead.get("sifide_rate") or "").replace("%", "").strip()
    try:
        sifide_pct = float(sifide_raw) if sifide_raw else 0.825
    except ValueError:
        sifide_pct = 0.825
    if sifide_pct > 1.0:
        sifide_pct = sifide_pct / 100.0

    raw_cost = bench_h * 120.0 + tech_h * 65.0 + cons
    total_price = round(raw_cost * (1.0 - disc / 100.0), 2) if raw_cost > 0 else round(float(lead.get("estimated_budget") or 0), 2)
    sifide_credit = round(total_price * sifide_pct, 2)
    net_cost = round(total_price - sifide_credit, 2)
    return {
        "bench_hours": bench_h,
        "technician_hours": tech_h,
        "consumables_cost": cons,
        "proposal_discount": disc,
        "sifide_pct_label": f"{round(sifide_pct * 100, 1)}%",
        "total_proposal_price": total_price,
        "sifide_tax_credit": sifide_credit,
        "net_cost_for_client": net_cost,
    }


def _pillar_label(signal_type: str) -> str:
    if signal_type == OPEN_INNOVATION_SIGNAL_TYPE:
        return "0. Desafio de Inovação Aberta Ativo"
    if signal_type == "Imprensa PT":
        return "2. Comunicação Social / Notícias"
    if signal_type in ("Vaga Ativa", "EURAXESS I&D", "BEP Pública"):
        return "3. Anúncio de Emprego / Competências"
    if signal_type in ("Relatório ESG / Sustentabilidade", "Relatório de Gestão", "CORDIS I&D", "OpenAlex Indústria PT"):
        return "4. Relatório ESG / Gestão & I&D"
    return "1. Contexto Legal / Outro"


def _style_sheet(
    ws: Any,
    headers: List[str],
    rows: List[List[Any]],
    col_widths: Dict[int, int],
    currency_cols: Optional[set] = None,
    percent_cols: Optional[set] = None,
) -> None:
    currency_cols = currency_cols or set()
    percent_cols = percent_cols or set()

    header_fill = PatternFill(start_color="0F5132", end_color="0F5132", fill_type="solid")
    header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    zebra_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    thin_side = Side(border_style="thin", color="CBD5E1")
    border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        cell.border = border
    ws.row_dimensions[1].height = 28

    for row_idx, rdata in enumerate(rows, start=2):
        cleaned = [_clean_cell(v) for v in rdata]
        ws.append(cleaned)
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=row_idx, column=col_idx)
            cell.font = Font(name="Calibri", size=10, color="0F172A")
            cell.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
            cell.border = border
            if row_idx % 2 == 1:
                cell.fill = zebra_fill
            if col_idx in currency_cols and isinstance(cell.value, (int, float)):
                cell.number_format = '#,##0.00 "€"'
                cell.alignment = Alignment(horizontal="right", vertical="top")
            elif col_idx in percent_cols and isinstance(cell.value, (int, float)):
                cell.number_format = "0.0"
                cell.alignment = Alignment(horizontal="right", vertical="top")
        ws.row_dimensions[row_idx].height = 42

    for idx, width in col_widths.items():
        ws.column_dimensions[get_column_letter(idx)].width = width

    ws.freeze_panes = "A2"
    if rows:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{len(rows) + 1}"


def _format_structured_block(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, str):
        return val
    if isinstance(val, list):
        return "\n".join(f"• {_format_structured_block(item)}" for item in val)
    if isinstance(val, dict):
        parts = []
        for k, v in val.items():
            if v in (None, "", [], {}):
                continue
            label = k.replace("_", " ").strip().capitalize()
            if isinstance(v, list):
                parts.append(f"{label}: " + "; ".join(str(x) for x in v))
            elif isinstance(v, dict):
                parts.append(f"{label}: " + _format_structured_block(v))
            else:
                parts.append(f"{label}: {v}")
        return "\n".join(parts)
    return str(val)


def _format_components(comps: List[Dict[str, Any]]) -> str:
    lines = []
    for c in comps or []:
        name = c.get("component") or ""
        role = c.get("role") or ""
        price = c.get("estimated_price") or ""
        tier = c.get("cost_tier") or ""
        lines.append(f"• {name} ({role}): {price} [Patamar {tier}]")
    return "\n".join(lines)


def _format_mechanical_tests(tc: Dict[str, Any]) -> str:
    if not tc:
        return ""
    lines = []
    tot = tc.get("total_campaign_range_eur")
    if tot:
        lines.append(f"Campanha total: {tot[0]}–{tot[1]} €")
    if tc.get("has_mechanical_tests") and tc.get("mechanical_range_eur"):
        mr = tc["mechanical_range_eur"]
        lines.append(f"Ensaios mecânicos: {mr[0]}–{mr[1]} €")
    for t in tc.get("tests") or []:
        lines.append(f"  - {t.get('name', '')}: {t.get('cost_eur_min', '')}–{t.get('cost_eur_max', '')} €")
    return "\n".join(lines)


def export_leads_xlsx_bytes(
    leads_rows: List[Dict[str, Any]],
    db_path: str = DB_PATH,
) -> bytes:
    """
    Constrói e devolve o ficheiro `.xlsx` em bytes com toda a informação da tabela
    de leads e todo o conteúdo associado da janela "Abrir Ciclo".
    """
    wb = Workbook()

    # Carregar todos os relatórios de viabilidade mais recentes por lead
    lead_ids = [int(r["id"]) for r in leads_rows if r.get("id") is not None]
    reports_by_lead: Dict[int, Dict[str, Any]] = {}
    signals_by_lead: Dict[int, List[Dict[str, Any]]] = {}

    if lead_ids:
        conn = get_db_connection(db_path)
        c = conn.cursor()
        placeholders = ",".join("?" for _ in lead_ids)

        c.execute(
            f"""
            SELECT fr.lead_id, fr.feasibility_status, fr.top_probability, fr.report_json, fr.created_at
            FROM feasibility_reports fr
            INNER JOIN (
                SELECT lead_id, MAX(id) AS max_id
                FROM feasibility_reports
                WHERE lead_id IN ({placeholders})
                GROUP BY lead_id
            ) latest ON fr.id = latest.max_id
            """,
            lead_ids,
        )
        for rr in c.fetchall():
            rep_obj: Dict[str, Any] = {}
            try:
                rep_obj = json.loads(rr["report_json"] or "{}")
            except Exception:
                rep_obj = {}
            reports_by_lead[int(rr["lead_id"])] = {
                "feasibility_status": rr["feasibility_status"],
                "top_probability": rr["top_probability"],
                "created_at": rr["created_at"],
                "report": rep_obj,
            }

        c.execute(
            f"""
            SELECT id, lead_id, signal_type, source_name, title, excerpt, source_url, detected_at
            FROM lead_signals
            WHERE lead_id IN ({placeholders})
            ORDER BY lead_id ASC, id DESC
            """,
            lead_ids,
        )
        for sr in c.fetchall():
            signals_by_lead.setdefault(int(sr["lead_id"]), []).append(dict(sr))
        conn.close()

    # Dados acumulados para as 4 abas
    master_rows: List[List[Any]] = []
    signal_rows: List[List[Any]] = []
    dm_rows: List[List[Any]] = []
    formulation_rows: List[List[Any]] = []

    for lead in leads_rows:
        lid = int(lead["id"])
        cname = lead.get("company_name") or ""

        enrichment = get_lead_enrichment_details(lid, db_path=db_path)
        dossier = build_lead_qualification_dossier(lid, db_path=db_path)
        rep_wrap = reports_by_lead.get(lid) or {}
        rep = rep_wrap.get("report") or {}
        cands = rep.get("candidate_solutions") or []
        top_cand = cands[0] if cands and isinstance(cands[0], dict) else {}
        top_ce = top_cand.get("cost_evaluation") or {}
        top_uc = top_ce.get("unit_cost") or {}
        top_tc = top_ce.get("testing_cost") or {}

        last_run = enrichment.get("last_run") or {}
        dm_cands = enrichment.get("candidates") or []
        pillars = dossier.get("pillars") or {}
        reg_p = pillars.get("regulatory_typology") or {}
        news_p = pillars.get("media_news") or {}
        jobs_p = pillars.get("job_postings") or {}
        esg_p = pillars.get("esg_and_rd") or {}

        cpq = _compute_cpq_metrics(lead)

        news_summary = " | ".join(f"{it.get('title', '')} ({it.get('source_url', '')})" for it in (news_p.get("items") or []))
        jobs_summary = " | ".join(f"{it.get('title', '')} ({it.get('source_url', '')})" for it in (jobs_p.get("items") or []))
        esg_items_all = (esg_p.get("esg_items") or []) + (esg_p.get("rd_items") or [])
        esg_summary = " | ".join(f"{it.get('title', '')}: {it.get('excerpt', '')}" for it in esg_items_all)

        other_dms = "; ".join(
            f"{d.get('full_name', '')} ({d.get('role', '')}, Fit {d.get('fit_score', 0)}, {d.get('email', '')})"
            for d in dm_cands[:6]
        )

        form_titles = "\n".join(
            f"• {c.get('title', '')} ({c.get('solution_probability', 0)}% | Patamar {(c.get('cost_evaluation') or {}).get('overall_cost_tier', 'N/D')}/5)"
            for c in cands
        )
        quant_ev = "\n".join(f"• {q}" for q in (rep.get("quantitative_evidence") or []))
        gaps = "\n".join(f"• {g}" for g in (rep.get("gap_analysis") or []))
        sources_aud = ", ".join(
            f"{sa.get('source', '')}: {sa.get('status', '')} ({sa.get('hits', sa.get('count', 0))})"
            for sa in (rep.get("sources_audit") or [])
        )
        dois = "\n".join(
            f"• {d.get('title', '')} — {d.get('doi_or_url', d.get('url', ''))}"
            if isinstance(d, dict) else f"• {d}"
            for d in (rep.get("doi_references") or [])
        )
        disc_qs = "\n".join(f"• {q}" for q in (rep.get("discovery_questions") or []))

        unit_cost_txt = lead.get("unit_cost_summary") or ""
        if not unit_cost_txt and top_uc:
            unit_cost_txt = f"{top_uc.get('range_label', '')} {top_uc.get('unit', '')}".strip()

        lead_sigs = signals_by_lead.get(lid, [])
        oi_challenge = lead.get("open_innovation_challenge")
        if not isinstance(oi_challenge, dict):
            oi_challenge = extract_open_innovation_challenge(lead_sigs)
        is_oi = bool(lead.get("is_open_innovation")) or (oi_challenge is not None)
        oi_challenge_txt = ""
        if oi_challenge:
            ch_title = str(oi_challenge.get("title") or "").strip()
            ch_url = str(oi_challenge.get("source_url") or "").strip()
            oi_challenge_txt = f"{ch_title} ({ch_url})" if (ch_title and ch_url) else (ch_title or ch_url)

        master_rows.append([
            lid,
            cname,
            lead.get("nif") or "",
            lead.get("cae") or "",
            lead.get("cae_description") or "",
            lead.get("sector") or "",
            lead.get("city") or "",
            lead.get("country") or "",
            lead.get("website") or "",
            lead.get("size_employees") or "",
            lead.get("status") or "",
            lead.get("lead_score") or 0,
            lead.get("tipo_dor_lead") or dossier.get("tipo_dor_lead") or "Pressão Regulatória",
            "Sim" if is_oi else "Não",
            oi_challenge_txt,
            lead.get("signal_origin") or "",
            lead.get("problem_category") or dossier.get("problem_category") or "",
            lead.get("problem_summary") or dossier.get("problem_summary") or "",
            dossier.get("primary_story") or "",
            ", ".join(dossier.get("active_pillars") or lead.get("active_pillars") or []),
            lead.get("primary_directive") or "",
            lead.get("regulatory_deadline") or "",
            lead.get("urgency_level") or "",
            lead.get("regulatory_trigger") or "",
            reg_p.get("explanation") or "",
            lead.get("substrate_material") or "",
            lead.get("technical_challenge") or "",
            lead.get("target_trl") or "",
            news_p.get("count") or 0,
            news_summary,
            jobs_p.get("count") or 0,
            jobs_summary,
            esg_p.get("esg_count") or 0,
            esg_p.get("rd_count") or 0,
            esg_summary,
            lead.get("contact_name") or "",
            lead.get("contact_role") or "",
            lead.get("contact_email") or "",
            lead.get("contact_phone") or "",
            lead.get("contact_linkedin") or "",
            last_run.get("discovered_domain") or "",
            "Sim" if last_run.get("mx_valid") else ("Não" if last_run else ""),
            last_run.get("email_pattern") or "",
            last_run.get("general_email") or "",
            last_run.get("general_phone") or "",
            last_run.get("company_linkedin") or "",
            len(dm_cands),
            other_dms,
            rep.get("feasibility_status") or lead.get("feasibility_status") or "Por analisar",
            rep.get("top_solution_probability") or lead.get("solution_probability") or 0,
            rep.get("validation_regime") or "",
            rep.get("domain_detected") or "",
            rep.get("synthesis_mode") or "",
            top_ce.get("overall_cost_tier") or lead.get("cost_tier") or "",
            top_ce.get("overall_cost_label") or lead.get("cost_label") or "",
            unit_cost_txt,
            lead.get("testing_cost_summary") or _format_mechanical_tests(top_tc),
            rep.get("executive_summary") or "",
            len(cands),
            form_titles,
            quant_ev,
            gaps,
            sources_aud,
            dois,
            rep.get("suggested_rtc_route") or "",
            disc_qs,
            "Sim" if lead.get("scientist_approved") == 1 else "Não",
            lead.get("scientist_name") or "",
            lead.get("scientist_notes") or "",
            lead.get("notes") or "",
            float(lead.get("estimated_budget") or 0),
            cpq["bench_hours"],
            cpq["technician_hours"],
            cpq["consumables_cost"],
            cpq["proposal_discount"],
            cpq["sifide_pct_label"],
            cpq["total_proposal_price"],
            cpq["sifide_tax_credit"],
            cpq["net_cost_for_client"],
            "Sim" if lead.get("proposal_generated") == 1 else "Não",
            lead.get("proposal_pdf_url") or "",
            lead.get("created_at") or "",
            lead.get("updated_at") or "",
        ])

        # Aba 2: Sinais & Pilares
        for sig in signals_by_lead.get(lid, []):
            signal_rows.append([
                lid,
                cname,
                sig.get("signal_type") or "",
                _pillar_label(sig.get("signal_type") or ""),
                sig.get("source_name") or "",
                sig.get("title") or "",
                sig.get("excerpt") or "",
                sig.get("source_url") or "",
                sig.get("detected_at") or "",
            ])

        # Aba 3: Decisores Waterfall
        if dm_cands:
            for d in dm_cands:
                dm_rows.append([
                    lid,
                    cname,
                    d.get("full_name") or "",
                    d.get("role") or "",
                    d.get("department") or "",
                    d.get("fit_score") or 0,
                    "Sim" if d.get("is_primary") == 1 else "Não",
                    d.get("email") or "",
                    d.get("email_status") or "",
                    d.get("phone") or "",
                    d.get("linkedin_url") or "",
                    d.get("source_name") or "",
                    d.get("source_url") or "",
                    d.get("evidence_snippet") or "",
                    last_run.get("discovered_domain") or "",
                    "Sim" if last_run.get("mx_valid") else "Não",
                    last_run.get("email_pattern") or "",
                ])
        elif last_run:
            dm_rows.append([
                lid,
                cname,
                lead.get("contact_name") or "",
                lead.get("contact_role") or "",
                "",
                0,
                "N/D",
                last_run.get("general_email") or lead.get("contact_email") or "",
                last_run.get("status") or "",
                last_run.get("general_phone") or lead.get("contact_phone") or "",
                lead.get("contact_linkedin") or "",
                "Enrichment Run",
                "",
                "Sem decisor nominal exposto publicamente.",
                last_run.get("discovered_domain") or "",
                "Sim" if last_run.get("mx_valid") else "Não",
                last_run.get("email_pattern") or "",
            ])

        # Aba 4: Viabilidade & Formulações
        rej_txt = "\n".join(
            f"• {rh.get('candidate_title', rh.get('title', rh))}"
            + (f" — {rh['reason']}" if isinstance(rh, dict) and rh.get("reason") else "")
            if isinstance(rh, dict) else f"• {rh}"
            for rh in (rep.get("rejected_hypotheses") or [])
        )
        if cands:
            for citem in cands:
                if not isinstance(citem, dict):
                    continue
                ce = citem.get("cost_evaluation") or {}
                uc = ce.get("unit_cost") or {}
                tc = ce.get("testing_cost") or {}
                uc_label = f"{uc.get('range_label', '')} {uc.get('unit', '')}".strip()
                mech_range = tc.get("mechanical_range_eur") or []
                tot_range = tc.get("total_campaign_range_eur") or []
                refs_txt = "\n".join(
                    f"• {rf.get('title', '')} ({rf.get('url', rf.get('doi', ''))})"
                    if isinstance(rf, dict) else f"• {rf}"
                    for rf in (citem.get("supporting_references") or [])
                )
                risks_txt = "\n".join(f"• {rk}" for rk in (citem.get("risks_and_constraints") or []))
                qev_txt = "\n".join(f"• {qv}" for qv in (citem.get("quantitative_evidence") or []))
                mech_txt = _format_structured_block(citem.get("mechanical_synergy"))
                chem_txt = _format_structured_block(citem.get("chemical_formulation"))

                formulation_rows.append([
                    lid,
                    cname,
                    rep.get("feasibility_status") or "",
                    citem.get("id") or "",
                    citem.get("title") or "",
                    citem.get("origin") or "",
                    citem.get("solution_probability") or 0,
                    citem.get("validation_regime") or rep.get("validation_regime") or "",
                    ce.get("overall_cost_tier") or "",
                    ce.get("overall_cost_label") or "",
                    uc_label,
                    f"{mech_range[0]}–{mech_range[1]} €" if len(mech_range) >= 2 else "N/A",
                    f"{tot_range[0]}–{tot_range[1]} €" if len(tot_range) >= 2 else "N/A",
                    ce.get("decision_note") or "",
                    citem.get("scientific_rationale") or "",
                    chem_txt or "",
                    _format_components(ce.get("components_breakdown") or []),
                    mech_txt or "",
                    qev_txt,
                    risks_txt,
                    refs_txt,
                    rej_txt,
                    disc_qs,
                ])
        elif rep:
            formulation_rows.append([
                lid,
                cname,
                rep.get("feasibility_status") or "",
                "",
                "Sem formulações candidatas aprovadas",
                "",
                rep.get("top_solution_probability") or 0,
                rep.get("validation_regime") or "",
                "",
                "",
                "",
                "",
                "",
                "",
                rep.get("executive_summary") or "",
                "",
                "",
                "",
                quant_ev,
                gaps,
                dois,
                rej_txt,
                disc_qs,
            ])

    # Aba 1: Leads (Pipeline Completo)
    ws_master = wb.active
    ws_master.title = "Leads (Pipeline Completo)"
    master_headers = [
        "ID", "Empresa", "NIF", "CAE", "Descrição CAE", "Setor", "Cidade", "País",
        "Website", "Dimensão", "Estado", "Score Lead", "Tipo Dor Lead",
        "Inovação Aberta", "Desafio Inovação Aberta",
        "Origem do Sinal", "Categoria do Problema", "Problema / Necessidade Comprovada",
        "Narrativa Principal (Abrir Ciclo)", "Pilares Ativos",
        "1. Contexto Legal (Diretiva)", "Prazo Legal", "Urgência", "Gatilho Regulatório",
        "Explicação Contexto Setorial/Legal", "Substrato / Material", "Desafio Técnico", "TRL Alvo",
        "2. Nº Notícias Imprensa PT", "Resumo Notícias Imprensa PT",
        "3. Nº Vagas I&D / Competências", "Resumo Vagas Ativas",
        "4. Nº Evidências ESG / Gestão", "Nº Projetos I&D (CORDIS/OpenAlex)", "Resumo ESG / Gestão & I&D",
        "Decisor Principal", "Cargo Decisor", "Email Decisor", "Telefone Decisor", "LinkedIn Decisor",
        "Domínio Descoberto", "MX Válido", "Padrão Email", "Email Geral", "Telefone Geral", "LinkedIn Empresa",
        "Total Candidatos Decisores", "Candidatos Decisores (Waterfall)",
        "Passo 1: Estado Viabilidade", "Passo 1: Possibilidade de Solução (%)", "Regime Validação",
        "Domínio Científico Detetado", "Modo Síntese RAG", "Patamar Custo (1–5)", "Etiqueta Custo",
        "Custo Unitário Estimado", "Resumo Custo Ensaios / Mecânicos", "Resumo Executivo Científico",
        "Nº Formulações Candidatas", "Formulações / Rotas Propostas", "Evidência Quantitativa",
        "Análise de Lacunas (Gap Analysis)", "Auditoria de Fontes", "DOIs & Referências",
        "Rota RTC Sugerida", "Perguntas de Descoberta Técnica",
        "Passo 2: Validado por Cientistas", "Passo 2: Cientista Responsável", "Passo 2: Parecer Técnico",
        "Notas / Evidência Geral",
        "Orçamento Estimado (€)", "Passo 3: Horas Inv. Sénior (120€/h)", "Passo 3: Horas Técnico (65€/h)",
        "Passo 3: Consumíveis (€)", "Passo 3: Desconto (%)", "Taxa SIFIDE II",
        "Preço Total Proposta s/ IVA (€)", "Crédito Fiscal SIFIDE II (€)", "Custo Líquido Real Cliente (€)",
        "Proposta CPQ Gerada", "URL Ficheiro Proposta", "Criada em", "Atualizada em",
    ]
    master_widths = {idx + 1: 24 for idx in range(len(master_headers))}
    for h_name, w_val in {
        "ID": 8, "Empresa": 28, "NIF": 14, "CAE": 10, "Descrição CAE": 32, "Setor": 22,
        "Cidade": 16, "País": 8, "Website": 28, "Dimensão": 18, "Estado": 18, "Score Lead": 11,
        "Tipo Dor Lead": 24, "Inovação Aberta": 16, "Desafio Inovação Aberta": 48,
        "Origem do Sinal": 28, "Problema / Necessidade Comprovada": 48, "Narrativa Principal (Abrir Ciclo)": 48,
        "Resumo Executivo Científico": 50, "Formulações / Rotas Propostas": 48,
        "Orçamento Estimado (€)": 18, "Preço Total Proposta s/ IVA (€)": 18,
        "Crédito Fiscal SIFIDE II (€)": 18, "Custo Líquido Real Cliente (€)": 18,
    }.items():
        if h_name in master_headers:
            master_widths[master_headers.index(h_name) + 1] = w_val
    currency_cols = {
        master_headers.index(h) + 1
        for h in (
            "Orçamento Estimado (€)",
            "Passo 3: Consumíveis (€)",
            "Preço Total Proposta s/ IVA (€)",
            "Crédito Fiscal SIFIDE II (€)",
            "Custo Líquido Real Cliente (€)",
        )
        if h in master_headers
    }
    percent_cols = {
        master_headers.index(h) + 1
        for h in ("Score Lead", "Passo 1: Possibilidade de Solução (%)", "Passo 3: Desconto (%)")
        if h in master_headers
    }
    _style_sheet(
        ws_master,
        master_headers,
        master_rows,
        master_widths,
        currency_cols=currency_cols,
        percent_cols=percent_cols,
    )

    # Aba 2: Sinais & Pilares
    ws_sigs = wb.create_sheet("Sinais & Pilares")
    sig_headers = ["Lead ID", "Empresa", "Tipo de Sinal", "Pilar Associado", "Fonte", "Título", "Excerto / Prova", "URL Original", "Detetado em"]
    sig_widths = {1: 10, 2: 28, 3: 26, 4: 30, 5: 30, 6: 42, 7: 55, 8: 44, 9: 22}
    _style_sheet(ws_sigs, sig_headers, signal_rows, sig_widths)

    # Aba 3: Decisores Waterfall
    ws_dms = wb.create_sheet("Decisores Waterfall")
    dm_headers = [
        "Lead ID", "Empresa", "Nome Completo", "Cargo", "Departamento", "Fit Score", "Principal?",
        "Email", "Estado Email", "Telefone", "LinkedIn", "Fonte", "URL Evidência",
        "Excerto Evidência", "Domínio Descoberto", "MX Válido", "Padrão Email",
    ]
    dm_widths = {1: 10, 2: 28, 3: 26, 4: 30, 5: 20, 6: 12, 7: 11, 8: 30, 9: 18, 10: 18, 11: 38, 12: 24, 13: 40, 14: 48, 15: 22, 16: 11, 17: 20}
    _style_sheet(ws_dms, dm_headers, dm_rows, dm_widths, percent_cols={6})

    # Aba 4: Viabilidade & Formulações
    ws_forms = wb.create_sheet("Viabilidade & Formulações")
    form_headers = [
        "Lead ID", "Empresa", "Estado Viabilidade", "Solução ID", "Título Formulação / Rota", "Origem",
        "Probabilidade (%)", "Regime Validação", "Patamar Custo (1–5)", "Etiqueta Custo", "Custo Unitário",
        "Ensaios Mecânicos (€)", "Campanha Validação (€)", "Nota Decisão Custo", "Justificação Científica",
        "Racional de Formulação Química", "Componentes & Custos", "Sinergia Mecânica",
        "Evidência Quantitativa", "Riscos & Restrições", "Referências / DOIs", "Hipóteses Rejeitadas", "Perguntas Descoberta",
    ]
    form_widths = {
        1: 10, 2: 28, 3: 20, 4: 12, 5: 38, 6: 22, 7: 14, 8: 22, 9: 14, 10: 20, 11: 24,
        12: 22, 13: 22, 14: 36, 15: 48, 16: 48, 17: 44, 18: 42, 19: 42, 20: 42, 21: 42, 22: 36, 23: 40,
    }
    _style_sheet(ws_forms, form_headers, formulation_rows, form_widths, percent_cols={7})

    # Metadata folha de resumo temporal
    ws_meta = wb.create_sheet("Metadados Exportação")
    meta_rows = [
        ["Gerado em (UTC)", datetime.now(timezone.utc).isoformat()],
        ["Total de Leads Exportadas", len(master_rows)],
        ["Total de Sinais Probatórios", len(signal_rows)],
        ["Total de Registos Decisores", len(dm_rows)],
        ["Total de Linhas Formulações", len(formulation_rows)],
    ]
    _style_sheet(ws_meta, ["Campo", "Valor"], meta_rows, {1: 32, 2: 40})

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
