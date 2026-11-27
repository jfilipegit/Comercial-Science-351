"""
Ingestão Prioritária & Enriquecimento Focado das 100 Indústrias PT (Science351_Seed_100_Industrias_PT.csv).

Fluxo obrigatório:
1. Purga leads falsas (centros tecnológicos, associações, distribuidores, consultoras RH e domínios errados/estrangeiros).
2. Carrega/atualiza as 100 contas-alvo industriais PT preservando exatamente `Dominio_Web` e `Desafio_Quimico_Material_Alvo`
   (sem sobrescrever com templates genéricos por CAE).
3. Enriquece cada conta via Serper.dev (com cache local `scientific_cache`) + ORCID/CrossRef/LinkedIn/Domínio oficial com:
   (a) sinais públicos recentes (notícias PT, páginas/relatórios ESG no próprio domínio ou vagas técnicas)
   (b) decisores reais (Diretor de I&D, Qualidade, Produto, Operações ou Administração) validados no domínio oficial.
4. Executa síntese RAG científica (`analyze_feasibility`) e gera narrativa comercial destacando até 82,5% de crédito fiscal
   via SIFIDE II (acreditação ANI da Science 351).
"""
import csv
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
import re
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from bs4 import BeautifulSoup
import requests

from db_core import get_db_connection
from scientific_engine import analyze_feasibility
from scientific_engine.config import BASE_DIR, DB_PATH

from .classifier import (
    SECTOR_TEMPLATES,
    build_real_product_technical_challenge,
    compute_calibrated_lead_score,
    compute_two_tier_lead_score,
    derive_signal_first_technical_challenge,
    detect_pt_funding_and_outsourcing_trigger,
    is_non_client_entity,
)
from .connectors import _serper_or_cse_search
from .enrichment import (
    USER_AGENT,
    _clean_person_name,
    _company_matches_affiliation,
    _core_company_tokens,
    _extract_domain,
    _score_role_fit,
    enrich_lead_decision_makers,
    has_active_pt_presence,
    init_enrichment_tables,
    is_excluded_decision_maker_role,
    validate_pt_company_identity_and_domain,
)
from .justification import build_lead_qualification_dossier
from .problem_detector import NON_SCIENCE351_DOMAIN_PATTERNS, SOLVED_OR_SHIPPED_PATTERNS, is_noisy_market_signal
from .scanner import init_lead_discovery_tables

try:
    from .official_lists import harvest_all_official_pt_industrial_lists
except ImportError:
    harvest_all_official_pt_industrial_lists = None

DEFAULT_SEED_CSV = str(BASE_DIR / "Science351_Seed_100_Industrias_PT.csv")

INSTITUTIONAL_DOMAIN_MARKERS = (
    "inesctec", "citeve", "centimfe", "ctcp.", "piep.", "centi.", "inegi",
    "isq.", "inl.", "ipn.", "pontoverde", "apip.", ".edu", "ua.pt", "up.pt",
    "uminho.pt", "uc.pt", "ul.pt",
)

ECOSYSTEM_MARKERS = (
    "pacto", "plásticos", "plasticos", "apip", "prr", "portugal 2030", "pt2030",
    "compete", "sifide", "agenda", "bioeconomia", "bioshoes", "indústria pt", "industria pt",
)

SEED_ORIGINS = ("Conta-Alvo Seed PT", "Conta-Alvo Ecossistema PT")

_seed_worker_lock = threading.Lock()
_seed_worker_state: Dict[str, Any] = {
    "running": False,
    "started_at": None,
    "finished_at": None,
    "current_company": None,
    "target_count": 0,
    "completed_count": 0,
    "signals_added": 0,
    "decision_makers_found": 0,
    "rag_generated": 0,
    "errors": 0,
}


def _short_brand_name(company_name: str, domain: str = "") -> str:
    """Extrai o nome comercial curto para pesquisas Serper mais precisas (ex.: 'Polivouga' ou 'Lavoro')."""
    if "ctcp /" in (company_name or "").lower() and domain:
        stem = domain.split(".")[0].replace("-", " ").strip()
        if stem:
            return stem.title()
    base = re.split(r"\s+-\s+", (company_name or "").strip(), maxsplit=1)[0]
    base = re.sub(
        r",?\s*\b(S\.?A\.?|Lda\.?|Limitada|Unipessoal|SGPS)\b\.?",
        "",
        base,
        flags=re.IGNORECASE,
    ).strip(" ,.-")
    return base or company_name.strip()


def _infer_directive_from_challenge(challenge: str, sector: str) -> str:
    low = (challenge or "").lower()
    if any(k in low for k in ("ppwr", "pcr", "monomaterial", "recicláv", "reciclad", "rpet", "rldpe", "rhdpe", "bopet", "bopa", "embalag")):
        return "PPWR"
    if any(k in low for k in ("reach", "pfas", "bpa", "bisfenol", "ftalato", "solvente", "cov", "voc", "microplástic", "biocida", "isotiazolinona", "cromo", "isocianato")):
        return "REACH"
    if "efsa" in low or "10/2011" in low or "contacto alimentar" in low:
        return "PPWR / UE 10/2011"
    tpl = SECTOR_TEMPLATES.get(sector) or {}
    return tpl.get("primary_directive") or "ESPR"


def purge_false_and_mismatched_leads(db_path: str = DB_PATH) -> Dict[str, Any]:
    """
    Remove leads inválidas de centros tecnológicos, universidades, associações, distribuidores,
    agências de recrutamento, portais noticiosos ou registos com domínio web errado/estrangeiro.
    """
    init_lead_discovery_tables(db_path)
    init_enrichment_tables(db_path)

    conn = get_db_connection(db_path)
    c = conn.cursor()
    leads = [dict(r) for r in c.execute("SELECT * FROM leads").fetchall()]
    signals = [dict(r) for r in c.execute("SELECT * FROM lead_signals").fetchall()]

    sigs_by_lead: Dict[int, List[Dict[str, Any]]] = {}
    for s in signals:
        sigs_by_lead.setdefault(s["lead_id"], []).append(s)

    purged_names: List[str] = []
    for lead in leads:
        lid = lead["id"]
        if lead.get("signal_origin") == "Conta-Alvo Seed PT":
            continue
        cname = lead["company_name"]
        website = (lead.get("website") or "").strip()
        sig_text = " ".join(f"{s.get('title') or ''} {s.get('excerpt') or ''}" for s in sigs_by_lead.get(lid, []))
        is_false_entity = is_non_client_entity(cname, f"{website} {lead.get('problem_summary') or ''} {sig_text}")
        wrong_domain = False
        if website:
            ok_dom, _ = validate_pt_company_identity_and_domain(
                cname,
                website,
                page_text=f"{lead.get('problem_summary') or ''} {sig_text}",
                city=lead.get("city") or "",
            )
            wrong_domain = not ok_dom

        if is_false_entity or wrong_domain:
            purged_names.append(cname)
            c.execute("DELETE FROM lead_signals WHERE lead_id = ?", (lid,))
            c.execute("DELETE FROM leads WHERE id = ?", (lid,))

    for tbl in ("lead_decision_makers", "lead_enrichment_runs", "feasibility_reports"):
        try:
            c.execute(f"DELETE FROM {tbl} WHERE lead_id NOT IN (SELECT id FROM leads)")
        except Exception:
            pass

    conn.commit()
    conn.close()
    return {
        "purged_count": len(purged_names),
        "purged_sample": purged_names[:20],
    }


def _build_seed_commercial_note(
    company_name: str,
    tier: str,
    ecosystem: str,
    activity: str,
    challenge: str,
    funding_label: str,
) -> str:
    return (
        f"[Conta-Alvo Prioritária {tier}] Atividade Industrial: {activity}. "
        f"Desafio Químico/Material Alvo: {challenge}. "
        f"Ecossistema PT: {ecosystem} ({funding_label}). "
        f"Narrativa SIFIDE II: A Science 351 é entidade acreditada pela ANI no âmbito do SIFIDE II, "
        f"permitindo à {company_name} recuperar até 82,5% do investimento em I&D contratado via crédito fiscal "
        f"ou cofinanciar o desenvolvimento em Portugal 2030 / Compete 2030."
    )


def build_surgical_serper_queries(short_name: str, domain: str = "") -> List[Tuple[str, str]]:
    """
    Constrói as 3 queries cirúrgicas Serper.dev (A, B, C) para uma empresa industrial PT:
      - Query A: Projetos & Incentivos I&D
      - Query B: Produtos, Sustentabilidade & Desafios Técnicos no domínio oficial
      - Query C: Vagas & Decisores no LinkedIn PT
    """
    brand = (short_name or "").strip()
    dom = _extract_domain(domain)
    queries: List[Tuple[str, str]] = [
        (
            f'"{brand}" ("I&D" OR "SIFIDE" OR "Portugal 2030" OR "Compete" OR "PRR" OR "inovação" OR "bioeconomia" OR "novos materiais")',
            "query_a_rd",
        )
    ]
    if dom:
        queries.append((
            f'site:{dom} ("sustentabilidade" OR "reciclado" OR "biodegradável" OR "base aquosa" OR "sem solventes" OR "barreira" OR "subprodutos" OR "laboratório" OR "certificação")',
            "query_b_site",
        ))
    queries.append((
        f'site:pt.linkedin.com ("{brand}") ("I&D" OR "R&D" OR "Qualidade" OR "Desenvolvimento de Produto" OR "Engenheiro Químico" OR "Materiais" OR "Packaging" OR "Formulação")',
        "query_c_linkedin",
    ))
    return queries


def fetch_website_product_description(website: str, timeout: int = 8) -> str:
    """
    Extrai de forma limpa a descrição real do produto/atividade da homepage do website corporativo
    (meta description, og:description, title/h1 e parágrafos principais) para contas Tier 2 com pouco texto técnico.
    """
    dom = _extract_domain(website)
    if not dom:
        return ""
    candidates = [website] if website.startswith("http") else []
    for base in (f"https://www.{dom}", f"https://{dom}"):
        if base not in candidates:
            candidates.append(base)

    noise_phrases = ("cookie", "rgpd", "gdpr", "política de privacidade", "privacy policy", "accept all", "javascript")
    for url in candidates[:2]:
        try:
            resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout, allow_redirects=True)
            if resp.status_code != 200 or not resp.text:
                continue
            soup = BeautifulSoup(resp.text, "html.parser")
            parts: List[str] = []
            for attr_key, attr_val in (("name", "description"), ("property", "og:description")):
                tag = soup.find("meta", attrs={attr_key: attr_val})
                content = re.sub(r"\s+", " ", (tag.get("content") if tag else "") or "").strip()
                if len(content) >= 20 and not any(np in content.lower() for np in noise_phrases):
                    parts.append(content)

            if not parts:
                h1 = soup.find("h1")
                if h1:
                    h1_txt = re.sub(r"\s+", " ", h1.get_text(" ", strip=True)).strip()
                    if len(h1_txt) >= 10:
                        parts.append(h1_txt)
                for p in soup.find_all("p")[:6]:
                    ptxt = re.sub(r"\s+", " ", p.get_text(" ", strip=True)).strip()
                    if len(ptxt) >= 35 and not any(np in ptxt.lower() for np in noise_phrases):
                        parts.append(ptxt)
                        if len(" ".join(parts)) >= 220:
                            break

            if not parts and soup.title:
                t_txt = re.sub(r"\s+", " ", soup.title.get_text(" ", strip=True)).strip()
                if len(t_txt) >= 10:
                    parts.append(t_txt)

            combined = re.sub(r"\s+", " ", " — ".join(dict.fromkeys(parts))).strip()
            if combined:
                return combined[:280]
        except Exception:
            continue
    return ""


def _extract_linkedin_dm_from_hit(
    hit: Dict[str, Any],
    company_name: str,
    short_brand: str,
) -> Optional[Dict[str, Any]]:
    """Extrai candidato a decisor técnico de um resultado LinkedIn (`linkedin.com/in/...`) da Query C."""
    link = (hit.get("link") or "").split("?")[0].strip()
    if "linkedin.com/in/" not in link.lower():
        return None
    title = (hit.get("title") or "").strip()
    snippet = (hit.get("snippet") or "").strip()
    combined = f"{title} {snippet}"

    brand_ok = bool(short_brand and len(short_brand) >= 3 and short_brand.lower() in combined.lower())
    if not (_company_matches_affiliation(company_name, combined) or brand_ok):
        return None

    cleaned_title = re.sub(r"\s*\|\s*LinkedIn.*$", "", title, flags=re.IGNORECASE).strip()
    segments = re.split(r"\s+[-–—]\s+", cleaned_title)
    raw_name = segments[0] if segments else ""
    clean_name = _clean_person_name(raw_name)
    if not clean_name:
        return None

    role = " • ".join(segments[1:3]).strip() if len(segments) > 1 else ""
    if not role:
        role = "Especialista / Decisor Técnico (LinkedIn PT)"
    if is_excluded_decision_maker_role(role, snippet):
        return None

    fit_score, dept = _score_role_fit(f"{role} {snippet[:120]}")
    return {
        "full_name": clean_name,
        "role": role[:120],
        "department": dept,
        "fit_score": max(fit_score, 72),
        "email": "",
        "email_status": "unverified",
        "phone": "",
        "linkedin_url": link,
        "source_name": "Query C · LinkedIn PT",
        "source_url": link,
        "evidence_snippet": (snippet or title)[:220],
    }


def _upsert_query_c_decision_makers(
    lead_id: int,
    candidates: List[Dict[str, Any]],
    db_path: str = DB_PATH,
) -> int:
    """Persiste decisores extraídos pela Query C em `lead_decision_makers` (schema canónico)."""
    if not candidates:
        return 0
    init_enrichment_tables(db_path)
    now = datetime.now(timezone.utc).isoformat()
    conn = get_db_connection(db_path)
    c = conn.cursor()

    existing_primary = c.execute(
        "SELECT id FROM lead_decision_makers WHERE lead_id = ? AND is_primary = 1 LIMIT 1",
        (lead_id,),
    ).fetchone()
    lead_row = c.execute("SELECT contact_name FROM leads WHERE id = ?", (lead_id,)).fetchone()
    has_placeholder = not lead_row or "por enriquecer" in (lead_row["contact_name"] or "").lower() or not (lead_row["contact_name"] or "").strip()

    saved = 0
    for idx, cand in enumerate(sorted(candidates, key=lambda x: x.get("fit_score", 0), reverse=True)):
        is_prim = 1 if (not existing_primary and idx == 0) else 0
        c.execute(
            """
            INSERT INTO lead_decision_makers (
                lead_id, full_name, role, department, fit_score, email, email_status,
                phone, linkedin_url, source_name, source_url, evidence_snippet, is_primary, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(lead_id, full_name) DO UPDATE SET
                role = COALESCE(NULLIF(excluded.role, ''), lead_decision_makers.role),
                department = COALESCE(NULLIF(excluded.department, ''), lead_decision_makers.department),
                fit_score = MAX(lead_decision_makers.fit_score, excluded.fit_score),
                linkedin_url = COALESCE(NULLIF(excluded.linkedin_url, ''), lead_decision_makers.linkedin_url),
                source_name = excluded.source_name,
                source_url = excluded.source_url,
                evidence_snippet = excluded.evidence_snippet
            """,
            (
                lead_id,
                cand["full_name"],
                cand["role"],
                cand["department"],
                cand["fit_score"],
                cand.get("email", ""),
                cand.get("email_status", "unverified"),
                cand.get("phone", ""),
                cand.get("linkedin_url", ""),
                cand.get("source_name", "Query C · LinkedIn PT"),
                cand.get("source_url", ""),
                cand.get("evidence_snippet", ""),
                is_prim,
                now,
            ),
        )
        saved += 1
        if idx == 0 and has_placeholder:
            c.execute(
                """
                UPDATE leads
                SET contact_name = ?,
                    contact_role = ?,
                    contact_linkedin = COALESCE(NULLIF(?, ''), contact_linkedin),
                    updated_at = ?
                WHERE id = ?
                """,
                (cand["full_name"], cand["role"], cand.get("linkedin_url", ""), now, lead_id),
            )

    conn.commit()
    conn.close()
    return saved


def _is_ecosystem_member(text: str) -> bool:
    low = (text or "").lower()
    return any(m in low for m in ECOSYSTEM_MARKERS)


def ingest_seed_100_pt(
    csv_path: str = DEFAULT_SEED_CSV,
    db_path: str = DB_PATH,
    purge_invalid: bool = True,
    include_official_lists: bool = False,
    use_web_scrape: bool = True,
    use_serper: bool = True,
) -> Dict[str, Any]:
    """
    Carrega as 100 empresas validadas do CSV para a base de dados como contas-alvo prioritárias,
    usando `Dominio_Web` e `Desafio_Quimico_Material_Alvo` sem sobrescrever com templates cegos.
    Quando `include_official_lists=True`, funde também as listas oficiais PT
    (Pacto dos Plásticos, APIP, Agendas PRR/PT2030 e líderes industriais PT).
    """
    csv_file = Path(csv_path)
    if not csv_file.exists():
        raise FileNotFoundError(f"Ficheiro seed não encontrado: {csv_path}")

    purge_report = purge_false_and_mismatched_leads(db_path=db_path) if purge_invalid else {"purged_count": 0, "purged_sample": []}
    init_lead_discovery_tables(db_path)
    init_enrichment_tables(db_path)

    with csv_file.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    now = datetime.now(timezone.utc).isoformat()
    conn = get_db_connection(db_path)
    c = conn.cursor()

    existing_rows = [dict(r) for r in c.execute("SELECT id, company_name, website, lead_score, contact_name, contact_email FROM leads").fetchall()]
    by_norm_name: Dict[str, Dict[str, Any]] = {}
    by_domain: Dict[str, Dict[str, Any]] = {}
    for er in existing_rows:
        tokens_key = " ".join(_core_company_tokens(er["company_name"]))
        by_norm_name[er["company_name"].strip().lower()] = er
        if tokens_key:
            by_norm_name.setdefault(tokens_key, er)
        dom = _extract_domain(er.get("website") or "")
        if dom:
            by_domain[dom] = er

    inserted = 0
    updated = 0
    skipped = 0
    ingested_ids: List[int] = []

    for row in rows:
        company_name = (row.get("Empresa") or "").strip()
        nif = (row.get("NIF_Referencia") or "").strip() or "Por validar"
        cae = (row.get("CAE_Principal") or "").strip()
        sector = (row.get("Setor_Science351") or "").strip()
        city = (row.get("Localizacao_PT") or "Portugal").strip()
        raw_domain = (row.get("Dominio_Web") or "").strip()
        clean_domain = _extract_domain(raw_domain)
        activity = (row.get("Atividade_Industrial_Real") or "").strip()
        real_challenge = (row.get("Desafio_Quimico_Material_Alvo") or "").strip()
        ecosystem = (row.get("Ecossistema_Sinal_PT") or "Indústria PT").strip()
        tier_raw = (row.get("Prioridade_Tier") or "Tier 2").strip()

        if not company_name or not clean_domain or not real_challenge:
            skipped += 1
            continue
        # Bloquear apenas se o próprio domínio oficial pertencer a centro tecnológico/universidade/associação
        # (preserva Linha 80 'CTCP / BioShoes4All Empresas Industriais (Eccentri / ICC...)' com domínio lavoro.pt)
        if any(inst in clean_domain for inst in INSTITUTIONAL_DOMAIN_MARKERS):
            skipped += 1
            continue

        website = f"https://{clean_domain}"
        sig_ctx = f"{activity}. {real_challenge}. {ecosystem}"
        signal_first = derive_signal_first_technical_challenge(
            evidence_text=sig_ctx,
            sector=sector,
            problem_category=f"Desafio Químico/Material Alvo ({tier_raw})",
        )
        substrate = signal_first.get("substrate_material") or f"{activity} ({sector})"
        directive = signal_first.get("primary_directive") or _infer_directive_from_challenge(real_challenge, sector)
        reg_trigger = signal_first.get("regulatory_trigger") or (
            f"Desafio material específico ({directive}) validado para {company_name}: {real_challenge}"
        )

        funding_info = detect_pt_funding_and_outsourcing_trigger(f"{ecosystem} {real_challenge} {tier_raw}", is_job_signal=False)
        tier_bonus = max(int(funding_info.get("bonus_points", 0)), 10 if tier_raw == "Tier 1" else 6)

        match = by_domain.get(clean_domain) or by_norm_name.get(company_name.lower())
        if not match:
            tok_key = " ".join(_core_company_tokens(company_name))
            if tok_key and tok_key in by_norm_name:
                match = by_norm_name[tok_key]

        has_validated_dm = False
        has_public_query_ev = False
        if match:
            dm_row = c.execute(
                """
                SELECT COUNT(*) FROM lead_decision_makers
                WHERE lead_id = ? AND fit_score >= 40 AND (email != '' OR linkedin_url != '')
                """,
                (match["id"],),
            ).fetchone()
            has_validated_dm = bool(dm_row and dm_row[0] > 0)
            sig_row = c.execute(
                """
                SELECT COUNT(*) FROM lead_signals
                WHERE lead_id = ? AND signal_type NOT IN ('Conta-Alvo Seed PT', 'Ecossistema PT (Lista Oficial)')
                """,
                (match["id"],),
            ).fetchone()
            has_public_query_ev = bool(sig_row and sig_row[0] > 0)

        score_res = compute_two_tier_lead_score(
            has_pt_industrial_capacity=True,
            has_explicit_query_evidence=has_public_query_ev or (tier_raw == "Tier 1"),
            has_validated_technical_dm=has_validated_dm,
            is_ecosystem_member=_is_ecosystem_member(ecosystem) or True,
            has_real_product_activity=bool(activity),
            evidence_count=1 if (has_public_query_ev or tier_raw == "Tier 1") else 0,
            funding_bonus_pts=tier_bonus,
        )
        calibrated_score = int(score_res["score"])
        effective_tier = score_res["tier"]

        problem_summary = f"{activity} — Desafio Alvo: {real_challenge}"[:240]
        problem_category = f"Conta-Alvo Prioritária ({effective_tier} • {sector})"
        cae_desc = f"{sector} • {activity}"[:180]
        urgency = "Crítica" if effective_tier == "Tier 1" or tier_raw == "Tier 1" else "Alta"
        tpl = SECTOR_TEMPLATES.get(sector) or {}
        budget = float(tpl.get("estimated_budget") or (45000.0 if effective_tier == "Tier 1" else 36000.0))
        target_role = tpl.get("target_role") or "Diretor(a) de I&D / Qualidade / Produto / Operações"
        size_label = f"Conta-Alvo {effective_tier} ({ecosystem})"[:120]
        notes = _build_seed_commercial_note(
            company_name=company_name,
            tier=effective_tier,
            ecosystem=ecosystem,
            activity=activity,
            challenge=real_challenge,
            funding_label=funding_info.get("funding_label") or ecosystem,
        )

        if match:
            lead_id = match["id"]
            c.execute(
                """
                UPDATE leads
                SET company_name = ?,
                    nif = ?,
                    cae = ?,
                    cae_description = ?,
                    country = 'PT',
                    city = ?,
                    website = ?,
                    size_employees = ?,
                    primary_directive = ?,
                    regulatory_trigger = ?,
                    urgency_level = ?,
                    substrate_material = ?,
                    technical_challenge = ?,
                    estimated_budget = ?,
                    lead_score = ?,
                    signal_origin = 'Conta-Alvo Seed PT',
                    sector = ?,
                    problem_summary = ?,
                    problem_category = ?,
                    notes = ?,
                    sifide_rate = COALESCE(sifide_rate, 0.825),
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    company_name, nif, cae, cae_desc, city, website, size_label,
                    directive, reg_trigger, urgency, substrate, real_challenge,
                    budget, calibrated_score, sector, problem_summary, problem_category,
                    notes, now, lead_id,
                ),
            )
            updated += 1
        else:
            c.execute(
                """
                INSERT INTO leads (
                    company_name, nif, cae, cae_description, country, city, website, size_employees,
                    primary_directive, regulatory_trigger, regulatory_deadline, urgency_level,
                    substrate_material, technical_challenge, target_trl, estimated_budget,
                    contact_name, contact_role, contact_email, contact_phone, contact_linkedin,
                    lead_score, status, notes, sifide_rate, created_at, updated_at,
                    signal_origin, sector, problem_summary, problem_category
                ) VALUES (?, ?, ?, ?, 'PT', ?, ?, ?, ?, ?, ?, ?, ?, ?, 'TRL 4-6', ?, ?, ?, ?, ?, ?, ?, 'Novo', ?, 0.825, ?, ?, 'Conta-Alvo Seed PT', ?, ?, ?)
                """,
                (
                    company_name, nif, cae, cae_desc, city, website, size_label,
                    directive, reg_trigger, tpl.get("regulatory_deadline", "2026-2030"), urgency,
                    substrate, real_challenge, budget,
                    "Decisor I&D/Qualidade/Produto por Enriquecer", target_role, "", "", "",
                    calibrated_score, notes, now, now,
                    sector, problem_summary, problem_category,
                ),
            )
            lead_id = c.lastrowid
            inserted += 1

        ingested_ids.append(lead_id)
        by_domain[clean_domain] = {"id": lead_id, "company_name": company_name, "website": website}
        by_norm_name[company_name.lower()] = {"id": lead_id, "company_name": company_name, "website": website}
        tok_key = " ".join(_core_company_tokens(company_name))
        if tok_key:
            by_norm_name.setdefault(tok_key, {"id": lead_id, "company_name": company_name, "website": website})

        # Garantir registo probatório do Seed na tabela lead_signals
        sig_title = f"Atividade Industrial ({effective_tier}): {activity[:140]}"
        sig_excerpt = f"Desafio Químico Alvo: {real_challenge} | Ecossistema PT: {ecosystem} | CAE {cae}"[:300]
        c.execute(
            """
            INSERT OR IGNORE INTO lead_signals (
                lead_id, signal_type, source_name, title, excerpt, source_url, detected_at
            ) VALUES (?, 'Conta-Alvo Seed PT', ?, ?, ?, ?, ?)
            """,
            (lead_id, f"Seed Validado PT ({effective_tier} • {ecosystem})"[:120], sig_title, sig_excerpt, website, now),
        )

    official_report: Dict[str, Any] = {
        "included": False,
        "sources": {},
        "blocked_non_clients": 0,
        "official_fetched": 0,
        "official_inserted": 0,
        "official_deduplicated": 0,
        "official_skipped": 0,
        "official_lead_ids": [],
    }

    if include_official_lists and harvest_all_official_pt_industrial_lists is not None:
        official_report["included"] = True
        harvested = harvest_all_official_pt_industrial_lists(
            use_web_scrape=use_web_scrape,
            use_serper=use_serper,
        )
        official_report["sources"] = harvested.get("sources") or {}
        official_report["blocked_non_clients"] = int(harvested.get("blocked_non_clients") or 0)
        off_companies = harvested.get("companies") or []
        official_report["official_fetched"] = len(off_companies)

        for comp in off_companies:
            cname = (comp.get("company_name") or "").strip()
            clean_domain = _extract_domain(comp.get("domain") or comp.get("website") or "")
            website = (comp.get("website") or (f"https://{clean_domain}" if clean_domain else "")).strip()
            sector = (comp.get("sector") or "Embalagens & Plásticos").strip()
            cae = (comp.get("cae") or (SECTOR_TEMPLATES.get(sector) or {}).get("cae") or "").strip()
            city = (comp.get("city") or "Portugal").strip()
            ecosystem = (comp.get("ecosystem") or "Ecossistema Industrial PT").strip()
            source_url = (comp.get("source_url") or website).strip()
            real_prod = (comp.get("real_product_activity") or "").strip()

            if not cname or not clean_domain:
                official_report["official_skipped"] += 1
                continue
            if any(inst in clean_domain for inst in INSTITUTIONAL_DOMAIN_MARKERS):
                official_report["official_skipped"] += 1
                continue
            if is_non_client_entity(cname, f"{website} {sector} {ecosystem} {real_prod}"):
                official_report["blocked_non_clients"] += 1
                official_report["official_skipped"] += 1
                continue

            ok_dom, _ = validate_pt_company_identity_and_domain(
                cname,
                clean_domain,
                page_text=f"{real_prod} {ecosystem} {city}",
                city=city,
            )
            if not ok_dom:
                official_report["official_skipped"] += 1
                continue

            tok_key = " ".join(_core_company_tokens(cname))
            existing_match = by_domain.get(clean_domain) or by_norm_name.get(cname.lower())
            if not existing_match and tok_key:
                existing_match = by_norm_name.get(tok_key)

            if existing_match:
                lead_id = existing_match["id"]
                official_report["official_deduplicated"] += 1
                # Apenas registar o sinal adicional de ecossistema sem sobrescrever desafio real do CSV
                c.execute(
                    """
                    INSERT OR IGNORE INTO lead_signals (
                        lead_id, signal_type, source_name, title, excerpt, source_url, detected_at
                    ) VALUES (?, 'Ecossistema PT (Lista Oficial)', ?, ?, ?, ?, ?)
                    """,
                    (
                        lead_id,
                        f"Lista Oficial ({ecosystem})"[:120],
                        f"Membro/Beneficiário Oficial: {ecosystem}"[:160],
                        (real_prod or f"{cname} validada em {ecosystem}")[:300],
                        source_url or website,
                        now,
                    ),
                )
                continue

            if not real_prod and use_web_scrape and website:
                real_prod = fetch_website_product_description(website, timeout=6)

            grounded = build_real_product_technical_challenge(
                company_name=cname,
                real_product_activity=real_prod,
                sector=sector,
                ecosystem=ecosystem,
            )
            funding_info = detect_pt_funding_and_outsourcing_trigger(f"{ecosystem} {real_prod}", is_job_signal=False)
            score_res = compute_two_tier_lead_score(
                has_pt_industrial_capacity=True,
                has_explicit_query_evidence=False,
                has_validated_technical_dm=False,
                is_ecosystem_member=True,
                has_real_product_activity=bool(real_prod),
                evidence_count=0,
                funding_bonus_pts=int(funding_info.get("bonus_points", 0)),
            )
            score_val = int(score_res["score"])
            eff_tier = score_res["tier"]
            tpl = SECTOR_TEMPLATES.get(sector) or {}
            budget = float(tpl.get("estimated_budget") or 36000.0)
            target_role = tpl.get("target_role") or "Diretor(a) de I&D / Qualidade / Produto / Operações"
            size_label = f"Conta-Alvo {eff_tier} ({ecosystem})"[:120]
            problem_category = f"Conta-Alvo Prioritária ({eff_tier} • {sector})"
            cae_desc = f"{sector} • {real_prod or tpl.get('cae_description', 'Indústria PT')}"[:180]
            notes = _build_seed_commercial_note(
                company_name=cname,
                tier=eff_tier,
                ecosystem=ecosystem,
                activity=real_prod or f"Indústria transformadora ({sector})",
                challenge=grounded["technical_challenge"],
                funding_label=funding_info.get("funding_label") or ecosystem,
            )

            c.execute(
                """
                INSERT INTO leads (
                    company_name, nif, cae, cae_description, country, city, website, size_employees,
                    primary_directive, regulatory_trigger, regulatory_deadline, urgency_level,
                    substrate_material, technical_challenge, target_trl, estimated_budget,
                    contact_name, contact_role, contact_email, contact_phone, contact_linkedin,
                    lead_score, status, notes, sifide_rate, created_at, updated_at,
                    signal_origin, sector, problem_summary, problem_category
                ) VALUES (?, 'Por validar', ?, ?, 'PT', ?, ?, ?, ?, ?, ?, 'Alta', ?, ?, 'TRL 4-6', ?, ?, ?, '', '', '', ?, 'Novo', ?, 0.825, ?, ?, 'Conta-Alvo Ecossistema PT', ?, ?, ?)
                """,
                (
                    cname, cae, cae_desc, city, website, size_label,
                    grounded["primary_directive"], grounded["regulatory_trigger"],
                    tpl.get("regulatory_deadline", "2026-2030"),
                    grounded["substrate_material"], grounded["technical_challenge"],
                    budget, "Decisor I&D/Qualidade/Produto por Enriquecer", target_role,
                    score_val, notes, now, now,
                    sector, grounded["problem_summary"], problem_category,
                ),
            )
            lead_id = c.lastrowid
            official_report["official_inserted"] += 1
            official_report["official_lead_ids"].append(lead_id)
            ingested_ids.append(lead_id)
            by_domain[clean_domain] = {"id": lead_id, "company_name": cname, "website": website}
            by_norm_name[cname.lower()] = {"id": lead_id, "company_name": cname, "website": website}
            if tok_key:
                by_norm_name.setdefault(tok_key, {"id": lead_id, "company_name": cname, "website": website})

            c.execute(
                """
                INSERT OR IGNORE INTO lead_signals (
                    lead_id, signal_type, source_name, title, excerpt, source_url, detected_at
                ) VALUES (?, 'Ecossistema PT (Lista Oficial)', ?, ?, ?, ?, ?)
                """,
                (
                    lead_id,
                    f"Lista Oficial PT ({ecosystem})"[:120],
                    f"Conta-Alvo {eff_tier}: {cname}"[:160],
                    (real_prod or grounded["problem_summary"])[:300],
                    source_url or website,
                    now,
                ),
            )

    conn.commit()
    conn.close()

    return {
        "csv_path": str(csv_file),
        "total_csv_rows": len(rows),
        "inserted": inserted,
        "updated": updated,
        "skipped": skipped,
        "purged_invalid_before_ingest": purge_report["purged_count"],
        "purged_sample": purge_report["purged_sample"],
        "official_lists": official_report,
        "total_ingested": len(ingested_ids),
        "lead_ids": ingested_ids,
    }


def ingest_seed_and_official_lists_pt(
    csv_path: str = DEFAULT_SEED_CSV,
    include_official_lists: bool = True,
    use_web_scrape: bool = True,
    use_serper: bool = True,
    db_path: str = DB_PATH,
    purge_invalid: bool = True,
) -> Dict[str, Any]:
    """
    Ingestão combinada das 100 indústrias Seed CSV + listas oficiais PT
    (Pacto dos Plásticos, APIP, Agendas PRR/PT2030 e líderes industriais PT).
    """
    return ingest_seed_100_pt(
        csv_path=csv_path,
        db_path=db_path,
        purge_invalid=purge_invalid,
        include_official_lists=include_official_lists,
        use_web_scrape=use_web_scrape,
        use_serper=use_serper,
    )


def enrich_seed_company_public_signals(
    lead_id: int,
    db_path: str = DB_PATH,
    max_per_query: int = 5,
    fetch_homepage_fallback: bool = True,
) -> Dict[str, Any]:
    """
    Executa as 3 queries cirúrgicas Serper.dev (em cache `scientific_cache`) para uma conta-alvo PT:
      - Query A: Projetos & Incentivos I&D (SIFIDE, Portugal 2030, Compete, PRR, bioeconomia, novos materiais)
      - Query B: Produtos, Sustentabilidade & Desafios Técnicos no domínio oficial (`site:{domain}`)
                 + fallback limpo HTML à homepage `{website}` se Query B tiver pouco texto
      - Query C: Vagas & Decisores no LinkedIn PT (`site:pt.linkedin.com`)
                 + alimenta diretamente `lead_decision_makers` e `lead_signals`
    Nunca sobrescreve `leads.technical_challenge` definido pelo seed CSV.
    """
    init_lead_discovery_tables(db_path)
    init_enrichment_tables(db_path)
    conn = get_db_connection(db_path)
    row = conn.execute(
        "SELECT id, company_name, website, city, technical_challenge FROM leads WHERE id = ?",
        (lead_id,),
    ).fetchone()
    conn.close()

    if not row:
        return {"lead_id": lead_id, "added_signals": 0, "error": "Lead não encontrada"}

    company_name = row["company_name"]
    website = (row["website"] or "").strip()
    domain = _extract_domain(website)
    city = row["city"] or "Portugal"
    brand = _short_brand_name(company_name, domain=domain)

    queries = build_surgical_serper_queries(brand, domain=domain)

    collected: List[Dict[str, str]] = []
    query_c_dms: List[Dict[str, Any]] = []
    seen_urls = set()
    cache_modes: List[str] = []
    query_b_hits = 0

    for q, kind in queries:
        hits, mode = _serper_or_cse_search(q, max_results=max_per_query)
        cache_modes.append(mode)
        for h in hits:
            link = (h.get("link") or "").strip()
            title = (h.get("title") or "").strip()
            snippet = (h.get("snippet") or "").strip()
            if not link or link in seen_urls:
                continue
            low_all = f"{title} {snippet} {link}".lower()
            if is_non_client_entity(title, f"{snippet} {link}"):
                continue
            # Ignorar artigos de energia pura / IT sem ligação industrial material
            if any(np in low_all for np in NON_SCIENCE351_DOMAIN_PATTERNS) and not any(
                chem in low_all
                for chem in ("polímer", "plástic", "embalag", "revestiment", "pfas", "resina", "têxtil", "cortiça", "subproduto", "tensioativo", "formulação", "efluente")
            ):
                continue
            if any(sp in low_all for sp in SOLVED_OR_SHIPPED_PATTERNS) and "biomassa" in low_all:
                continue

            link_dom = _extract_domain(link)
            if kind == "query_b_site":
                if not domain or not (link_dom == domain or link_dom.endswith("." + domain)):
                    continue
                query_b_hits += 1
                sig_type = "Relatório de Gestão" if any(m in low_all for m in ("gestão", "gestao", "contas", "annual")) else "Relatório ESG / Sustentabilidade"
                src_name = f"Query B · Portal Oficial ({domain})"
            elif kind == "query_c_linkedin":
                if "linkedin.com" not in link_dom:
                    continue
                if "linkedin.com/in/" in link.lower():
                    dm_cand = _extract_linkedin_dm_from_hit(h, company_name=company_name, short_brand=brand)
                    if dm_cand:
                        query_c_dms.append(dm_cand)
                        sig_type = "Decisor Técnico PT"
                        src_name = "Query C · LinkedIn PT (Decisores)"
                    else:
                        continue
                else:
                    # Rejeitar páginas institucionais genéricas linkedin.com/company/... que não sejam vagas (/jobs)
                    if "linkedin.com/company/" in link.lower() and "/jobs" not in link.lower():
                        continue
                    brand_ok = bool(brand and len(brand) >= 3 and brand.lower() in low_all)
                    if not (_company_matches_affiliation(company_name, f"{title} {snippet}") or brand_ok):
                        continue
                    sig_type = "Vaga Ativa"
                    src_name = "Query C · LinkedIn PT (Vagas)"
            else:
                # Query A: Projetos & Incentivos I&D
                if not (_company_matches_affiliation(company_name, f"{title} {snippet}") or (domain and domain in link_dom)):
                    continue
                ok_id, _ = validate_pt_company_identity_and_domain(
                    company_name,
                    domain or link,
                    page_text=f"{title} {snippet}",
                    title=title,
                    city=city,
                )
                if not ok_id:
                    continue
                if any(jk in low_all for jk in ("vaga", "recrut", "candidatura", "linkedin.com/jobs", "net-empregos", "indeed", "engenheiro", "diretor de qualidade", "diretor de i&d")):
                    sig_type = "Vaga Ativa"
                    src_name = f"Query A/Recrutamento PT ({link_dom or 'Serper'})"
                elif any(rk in low_all for rk in ("sifide", "portugal 2030", "compete", "ani", "prr", "i&d", "inovação", "bioeconomia", "novos materiais", "projeto")):
                    sig_type = "Projeto I&D PT"
                    src_name = f"Query A · Projetos & Incentivos I&D ({link_dom or 'Serper'})"
                else:
                    sig_type = "Imprensa PT"
                    src_name = f"Query A · Imprensa & Web PT ({link_dom or 'Serper'})"

            # Filtro Anti-Ruído: descartar prémios, LinkedIn /company/ e páginas institucionais genéricas
            noisy, _ = is_noisy_market_signal(sig_type, title, snippet, source_url=link, source_name=src_name)
            if noisy:
                continue

            seen_urls.add(link)
            collected.append({
                "signal_type": sig_type,
                "source_name": src_name[:120],
                "title": title[:160] or f"Sinal público {company_name}",
                "excerpt": (snippet or title)[:300],
                "source_url": link,
            })

    website_product_desc = ""
    if fetch_homepage_fallback and query_b_hits == 0 and website:
        website_product_desc = fetch_website_product_description(website, timeout=6)
        if website_product_desc and website not in seen_urls:
            collected.append({
                "signal_type": "Produto Real (Site Oficial)",
                "source_name": f"Website Oficial ({domain})",
                "title": f"Atividade / Produto Real: {company_name}"[:160],
                "excerpt": website_product_desc[:300],
                "source_url": website,
            })

    now = datetime.now(timezone.utc).isoformat()
    added = 0
    conn = get_db_connection(db_path)
    c = conn.cursor()
    for sig in collected[:8]:
        try:
            c.execute(
                """
                INSERT OR IGNORE INTO lead_signals (
                    lead_id, signal_type, source_name, title, excerpt, source_url, detected_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (lead_id, sig["signal_type"], sig["source_name"], sig["title"], sig["excerpt"], sig["source_url"], now),
            )
            if c.rowcount > 0:
                added += 1
        except Exception:
            continue
    conn.commit()
    conn.close()

    query_c_dms_added = _upsert_query_c_decision_makers(lead_id, query_c_dms, db_path=db_path)

    return {
        "lead_id": lead_id,
        "company_name": company_name,
        "added_signals": added,
        "fetched_signals": len(collected),
        "query_c_dms_added": query_c_dms_added,
        "website_product_description": website_product_desc,
        "queries_executed": [kind for _, kind in queries],
        "cache_modes": cache_modes,
    }


def enrich_and_synthesize_seed_account(
    lead_id: int,
    db_path: str = DB_PATH,
    generate_rag: bool = True,
) -> Dict[str, Any]:
    """
    Executa para uma conta-alvo:
    - Enriquecimento cirúrgico Serper A/B/C (em cache `scientific_cache`) + fallback HTML do website
    - Enriquecimento de decisores reais (Query C LinkedIn + Waterfall ORCID/CrossRef/Website)
    - Qualificação estrita em 2 Tiers (Tier 1: 80–100; Tier 2: 65–79 com produto real + SIFIDE II 82,5% ANI)
    - Síntese RAG científica (`analyze_feasibility`) e atualização da narrativa comercial
    """
    sig_res = enrich_seed_company_public_signals(lead_id, db_path=db_path)
    dm_res = enrich_lead_decision_makers(lead_id, db_path=db_path, overwrite_existing=True)

    conn = get_db_connection(db_path)
    row = conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
    if not row:
        conn.close()
        return {"lead_id": lead_id, "error": "Lead não encontrada após enriquecimento"}

    row_dict = dict(row)
    db_dm_count = conn.execute(
        """
        SELECT COUNT(*) FROM lead_decision_makers
        WHERE lead_id = ? AND fit_score >= 40 AND (email != '' OR linkedin_url != '')
        """,
        (lead_id,),
    ).fetchone()[0]
    explicit_sig_count = conn.execute(
        """
        SELECT COUNT(*) FROM lead_signals
        WHERE lead_id = ? AND signal_type NOT IN ('Conta-Alvo Seed PT', 'Ecossistema PT (Lista Oficial)', 'Produto Real (Site Oficial)')
        """,
        (lead_id,),
    ).fetchone()[0]
    conn.close()

    # Se conta de Lista Oficial (não Seed CSV) tinha desafio curto/genérico e descobrimos descrição real no website, ancorar nela
    site_prod = (sig_res.get("website_product_description") or "").strip()
    tech_challenge = row_dict.get("technical_challenge") or ""
    prob_summary = row_dict.get("problem_summary") or ""
    substrate = row_dict.get("substrate_material") or "Substrato Industrial"
    directive = row_dict.get("primary_directive") or "PPWR"
    reg_trigger = row_dict.get("regulatory_trigger") or ""

    if row_dict.get("signal_origin") == "Conta-Alvo Ecossistema PT" and site_prod and "Diagnóstico técnico I&D" in tech_challenge:
        grounded = build_real_product_technical_challenge(
            company_name=row_dict["company_name"],
            real_product_activity=site_prod,
            sector=row_dict.get("sector") or "Embalagens & Plásticos",
            ecosystem=row_dict.get("size_employees") or "",
        )
        tech_challenge = grounded["technical_challenge"]
        prob_summary = grounded["problem_summary"]
        substrate = grounded["substrate_material"]
        directive = grounded["primary_directive"]
        reg_trigger = grounded["regulatory_trigger"]

    rag_status = "skipped"
    rag_summary = ""
    if generate_rag:
        brief = analyze_feasibility(
            substrate=substrate,
            challenge=tech_challenge or prob_summary or "Desafio I&D",
            directive=directive,
            company_name=row_dict["company_name"],
            target_trl=row_dict.get("target_trl") or "TRL 4-6",
            regulatory_trigger=reg_trigger,
            lead_id=lead_id,
        )
        rag_status = brief.get("feasibility_status", "UNKNOWN")
        rag_summary = (brief.get("executive_summary") or "")[:240]

    has_validated_dm = bool(db_dm_count > 0 or len(dm_res.get("candidates") or []) > 0)
    has_explicit_query_evidence = bool(explicit_sig_count > 0 or sig_res.get("added_signals", 0) > 0)
    pt_ok = has_active_pt_presence(
        row_dict["company_name"],
        domain_or_url=row_dict.get("website") or "",
        text=f"{row_dict.get('city', '')} {row_dict.get('notes', '')}",
        city=row_dict.get("city") or "",
    )
    is_eco = _is_ecosystem_member(f"{row_dict.get('size_employees', '')} {row_dict.get('notes', '')} {row_dict.get('signal_origin', '')}") or True
    funding_info = detect_pt_funding_and_outsourcing_trigger(
        f"{prob_summary} {tech_challenge} {row_dict.get('notes', '')}",
        is_job_signal=False,
    )
    two_tier = compute_two_tier_lead_score(
        has_pt_industrial_capacity=pt_ok,
        has_explicit_query_evidence=has_explicit_query_evidence,
        has_validated_technical_dm=has_validated_dm,
        is_ecosystem_member=is_eco,
        has_real_product_activity=bool(site_prod or tech_challenge),
        evidence_count=explicit_sig_count,
        funding_bonus_pts=int(funding_info.get("bonus_points", 0)),
    )
    final_score = int(two_tier["score"])
    tier = two_tier["tier"]
    sector_label = row_dict.get("sector") or "Indústria PT"
    problem_category = f"Conta-Alvo Prioritária ({tier} • {sector_label})"

    now_iso = datetime.now(timezone.utc).isoformat()
    conn = get_db_connection(db_path)
    conn.execute(
        """
        UPDATE leads
        SET lead_score = ?,
            problem_category = ?,
            technical_challenge = ?,
            problem_summary = ?,
            substrate_material = ?,
            primary_directive = ?,
            regulatory_trigger = ?,
            sifide_rate = 0.825,
            updated_at = ?
        WHERE id = ?
        """,
        (
            final_score,
            problem_category,
            tech_challenge,
            prob_summary,
            substrate,
            directive,
            reg_trigger,
            now_iso,
            lead_id,
        ),
    )
    conn.commit()
    conn.close()

    dossier = build_lead_qualification_dossier(lead_id, db_path=db_path)
    narrative = (dossier.get("primary_story") or "").strip()
    if "82,5%" not in narrative or "SIFIDE II" not in narrative:
        narrative = (
            f"{narrative} | Enquadramento SIFIDE II (ANI): A Science 351 permite recuperar até 82,5% "
            f"do investimento em I&D contratado."
        ).strip(" |")

    # Guardar Tier + síntese RAG + narrativa SIFIDE II (82,5% ANI) diretamente na nota comercial da lead
    combined_note = f"[{two_tier['tier_label']}] {narrative}"
    if rag_summary:
        combined_note = f"{combined_note} | Síntese RAG Científica ({rag_status}): {rag_summary}"

    conn = get_db_connection(db_path)
    conn.execute(
        "UPDATE leads SET notes = ?, updated_at = ? WHERE id = ?",
        (combined_note[:1600], datetime.now(timezone.utc).isoformat(), lead_id),
    )
    conn.commit()
    conn.close()

    total_dms = max(len(dm_res.get("candidates") or []), db_dm_count)
    return {
        "lead_id": lead_id,
        "company_name": row_dict["company_name"],
        "tier": tier,
        "added_signals": sig_res.get("added_signals", 0),
        "dm_status": dm_res.get("status"),
        "dm_count": total_dms,
        "lead_score": final_score,
        "rag_status": rag_status,
        "has_sifide_narrative": ("82,5%" in combined_note and "SIFIDE II" in combined_note),
    }


def get_seed_enrichment_progress(db_path: str = DB_PATH) -> Dict[str, Any]:
    init_lead_discovery_tables(db_path)
    init_enrichment_tables(db_path)
    conn = get_db_connection(db_path)
    c = conn.cursor()
    total_leads = c.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
    seed_leads = c.execute(
        "SELECT COUNT(*) FROM leads WHERE signal_origin IN ('Conta-Alvo Seed PT', 'Conta-Alvo Ecossistema PT')"
    ).fetchone()[0]
    with_dm = c.execute(
        """
        SELECT COUNT(DISTINCT l.id) FROM leads l
        INNER JOIN lead_decision_makers dm ON dm.lead_id = l.id
        WHERE l.signal_origin IN ('Conta-Alvo Seed PT', 'Conta-Alvo Ecossistema PT') AND dm.fit_score >= 40
        """
    ).fetchone()[0]
    with_public_sigs = c.execute(
        """
        SELECT COUNT(DISTINCT l.id) FROM leads l
        INNER JOIN lead_signals ls ON ls.lead_id = l.id
        WHERE l.signal_origin IN ('Conta-Alvo Seed PT', 'Conta-Alvo Ecossistema PT')
          AND ls.signal_type NOT IN ('Conta-Alvo Seed PT', 'Ecossistema PT (Lista Oficial)')
        """
    ).fetchone()[0]
    with_rag = c.execute(
        """
        SELECT COUNT(DISTINCT l.id) FROM leads l
        INNER JOIN feasibility_reports fr ON fr.lead_id = l.id
        WHERE l.signal_origin IN ('Conta-Alvo Seed PT', 'Conta-Alvo Ecossistema PT')
        """
    ).fetchone()[0]
    conn.close()

    with _seed_worker_lock:
        snap = dict(_seed_worker_state)

    snap.update({
        "total_leads": total_leads,
        "seed_leads": seed_leads,
        "with_decision_maker": with_dm,
        "with_public_signals": with_public_sigs,
        "with_rag_feasibility": with_rag,
    })
    return snap


def start_seed_enrichment_worker(
    lead_ids: Optional[List[int]] = None,
    db_path: str = DB_PATH,
    generate_rag: bool = True,
    max_items: int = 200,
    workers: int = 4,
) -> bool:
    """Executa em background o enriquecimento Serper/ORCID/CrossRef/LinkedIn + RAG para as contas seed e listas oficiais."""
    with _seed_worker_lock:
        if _seed_worker_state["running"]:
            return False

        if not lead_ids:
            conn = get_db_connection(db_path)
            rows = conn.execute(
                """
                SELECT id FROM leads
                WHERE signal_origin IN ('Conta-Alvo Seed PT', 'Conta-Alvo Ecossistema PT')
                ORDER BY lead_score DESC, id ASC
                LIMIT ?
                """,
                (max_items,),
            ).fetchall()
            conn.close()
            lead_ids = [r[0] for r in rows]
        else:
            lead_ids = lead_ids[:max_items]

        _seed_worker_state.update({
            "running": True,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "finished_at": None,
            "current_company": "A iniciar enriquecimento...",
            "target_count": len(lead_ids),
            "completed_count": 0,
            "signals_added": 0,
            "decision_makers_found": 0,
            "rag_generated": 0,
            "errors": 0,
        })

    def _run_one(lid: int) -> Dict[str, Any]:
        return enrich_and_synthesize_seed_account(lid, db_path=db_path, generate_rag=generate_rag)

    def _worker():
        try:
            with ThreadPoolExecutor(max_workers=max(1, min(workers, 6))) as pool:
                futs = {pool.submit(_run_one, lid): lid for lid in lead_ids}
                for fut in as_completed(futs):
                    try:
                        res = fut.result()
                        with _seed_worker_lock:
                            _seed_worker_state["current_company"] = res.get("company_name")
                            _seed_worker_state["completed_count"] += 1
                            _seed_worker_state["signals_added"] += int(res.get("added_signals", 0))
                            if res.get("dm_count", 0) > 0:
                                _seed_worker_state["decision_makers_found"] += 1
                            if res.get("rag_status") not in (None, "skipped", ""):
                                _seed_worker_state["rag_generated"] += 1
                    except Exception:
                        with _seed_worker_lock:
                            _seed_worker_state["completed_count"] += 1
                            _seed_worker_state["errors"] += 1
                    time.sleep(0.05)
        finally:
            with _seed_worker_lock:
                _seed_worker_state["running"] = False
                _seed_worker_state["current_company"] = None
                _seed_worker_state["finished_at"] = datetime.now(timezone.utc).isoformat()

    threading.Thread(target=_worker, daemon=True, name="Seed100EnrichWorker").start()
    return True
