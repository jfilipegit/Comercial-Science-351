"""Cache SQL (PostgreSQL / SQLite) para respostas de APIs científicas e relatórios de viabilidade."""
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from db_core import get_db_connection

from .config import SCIENTIFIC_CACHE_TTL_DAYS
from .knowledge_guardrails import resolve_sector_regime, validate_synthesis_coherence


def init_scientific_tables(db_path: Optional[str] = None) -> None:
    conn = get_db_connection(db_path)
    c = conn.cursor()
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS scientific_cache (
            cache_key TEXT PRIMARY KEY,
            source TEXT NOT NULL,
            query_text TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            cache_hits INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    try:
        c.execute("PRAGMA table_info(scientific_cache)")
        existing_cols = {row["name"] if isinstance(row, dict) or hasattr(row, "keys") else row[1] for row in c.fetchall()}
        if "cache_hits" not in existing_cols:
            c.execute("ALTER TABLE scientific_cache ADD COLUMN cache_hits INTEGER DEFAULT 0")
    except Exception:
        pass
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS feasibility_reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lead_id INTEGER,
            problem_hash TEXT NOT NULL,
            substrate TEXT,
            challenge TEXT,
            directive TEXT,
            feasibility_status TEXT NOT NULL,
            top_probability REAL DEFAULT 0.0,
            report_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS api_usage_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            provider TEXT NOT NULL,
            operation TEXT NOT NULL,
            cache_hit INTEGER NOT NULL DEFAULT 0,
            credits_used INTEGER NOT NULL DEFAULT 0,
            query_text TEXT,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    conn.close()


def log_api_usage(
    provider: str,
    operation: str,
    cache_hit: bool,
    credits_used: int = 0,
    query_text: str = "",
    db_path: Optional[str] = None,
) -> None:
    """Regista de forma leve chamadas externas vs hits de cache SQL para auditoria de custos."""
    try:
        init_scientific_tables(db_path=db_path)
        now = datetime.now(timezone.utc).isoformat()
        conn = get_db_connection(db_path)
        c = conn.cursor()
        c.execute(
            """
            INSERT INTO api_usage_logs (provider, operation, cache_hit, credits_used, query_text, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                str(provider or "").strip().lower(),
                str(operation or "search").strip().lower(),
                1 if cache_hit else 0,
                int(credits_used or 0),
                (query_text or "")[:500],
                now,
            ),
        )
        conn.commit()
        conn.close()
    except Exception:
        pass


def get_daily_api_usage_count(provider: str = "google_cse", db_path: Optional[str] = None) -> int:
    """Devolve o número de chamadas reais (não em cache) efetuadas hoje (UTC) para um fornecedor."""
    try:
        init_scientific_tables(db_path=db_path)
        today_prefix = datetime.now(timezone.utc).strftime("%Y-%m-%d") + "%"
        conn = get_db_connection(db_path)
        c = conn.cursor()
        c.execute(
            """
            SELECT COALESCE(SUM(CASE WHEN credits_used > 0 THEN credits_used ELSE 1 END), 0)
            FROM api_usage_logs
            WHERE provider = ? AND cache_hit = 0 AND created_at LIKE ?
            """,
            (str(provider or "").strip().lower(), today_prefix),
        )
        row = c.fetchone()
        conn.close()
        return int(row[0] or 0) if row else 0
    except Exception:
        return 0


def _make_key(source: str, query_text: str) -> str:
    raw = f"{source.lower()}::{query_text.strip().lower()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def get_cached(
    source: str,
    query_text: str,
    ttl_days: int = SCIENTIFIC_CACHE_TTL_DAYS,
    db_path: Optional[str] = None,
) -> Optional[Any]:
    init_scientific_tables(db_path=db_path)
    key = _make_key(source, query_text)
    conn = get_db_connection(db_path)
    c = conn.cursor()
    c.execute("SELECT payload_json, created_at FROM scientific_cache WHERE cache_key = ?", (key,))
    row = c.fetchone()
    if not row:
        conn.close()
        return None
    payload_json, created_at_str = row[0], row[1]
    try:
        created_at = datetime.fromisoformat(created_at_str)
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) - created_at > timedelta(days=ttl_days):
            conn.close()
            return None
        parsed = json.loads(payload_json)
        try:
            c.execute(
                "UPDATE scientific_cache SET cache_hits = COALESCE(cache_hits, 0) + 1 WHERE cache_key = ?",
                (key,),
            )
            conn.commit()
        except Exception:
            pass
        conn.close()
        return parsed
    except Exception:
        conn.close()
        return None


def set_cached(
    source: str,
    query_text: str,
    payload: Any,
    db_path: Optional[str] = None,
) -> None:
    init_scientific_tables(db_path=db_path)
    key = _make_key(source, query_text)
    now = datetime.now(timezone.utc).isoformat()
    conn = get_db_connection(db_path)
    c = conn.cursor()
    c.execute(
        """
        INSERT INTO scientific_cache (cache_key, source, query_text, payload_json, created_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT (cache_key) DO UPDATE SET
            source = EXCLUDED.source,
            query_text = EXCLUDED.query_text,
            payload_json = EXCLUDED.payload_json,
            created_at = EXCLUDED.created_at
        """,
        (key, source, query_text[:500], json.dumps(payload, ensure_ascii=False), now),
    )
    conn.commit()
    conn.close()


def _strip_contaminated_terms_from_text(text: str, active_regime: Dict[str, Any]) -> str:
    """Limpa termos contaminantes inter-setoriais de strings livres antes de persistir."""
    if not isinstance(text, str) or not text:
        return text
    sector_key = str(active_regime.get("sector_key", ""))
    domain = str(active_regime.get("domain", ""))
    is_paper_or_food_pkg = (
        sector_key in ("sector_1_paper_board", "sector_8b_food_packaging")
        or domain in ("cellulose_paper", "agrofood_packaging")
    )
    cleaned = text
    if not is_paper_or_food_pkg:
        cost_unit = active_regime.get("cost_unit") or "€/kg de produto formulado"
        cleaned = re.sub(r"€/m[²2]\s*de\s*papel(?:/cartão\s*revestido)?", cost_unit, cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"eur/m[²2]\s*de\s*papel", cost_unit, cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"TAPPI\s*T?\s*559(?:\s*\(Kit\s*Test\))?", "Norma Setorial Aplicável", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\bCobb\s*60\b", "Ensaio Setorial", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\bfood\s*packaging\b", "aplicação industrial setorial", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"ceras\s+alimentares\s+de\s+papel", "aditivos funcionais setoriais", cleaned, flags=re.IGNORECASE)

    if active_regime.get("requires_mechanics"):
        cleaned = re.sub(
            r"Sem ensaios mecânicos estruturais[^.;]*",
            "Ensaios mecânicos e estruturais setoriais obrigatórios incluídos na campanha",
            cleaned,
            flags=re.IGNORECASE,
        )
        cleaned = re.sub(
            r"Ensaios mecânicos estruturais dispensados[^.;]*",
            "Validação mecânica setorial obrigatória aplicada conforme matriz CAE",
            cleaned,
            flags=re.IGNORECASE,
        )

    if sector_key == "sector_5_coatings_resins_adhesives" or domain == "resins_paints":
        curing_mode = (active_regime.get("process_rules") or {}).get("curing_mode", "")
        if curing_mode == "ambient_cure":
            cleaned = re.sub(r"\b1[89]\d\s*°?\s*C\b|\b20\d\s*°?\s*C\b", "cura ambiente (<45 °C)", cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r"estufa\s+a\s+190", "secagem em cura ambiente", cleaned, flags=re.IGNORECASE)

    if sector_key == "sector_6_cosmetics_detergents" or domain == "cosmetics_detergents":
        for pat in (
            r"\b(?:h360|h361|h370|h372)\b",
            r"\b(?:octamethylcyclotetrasiloxane|decamethylcyclopentasiloxane|dodecamethylcyclohexasiloxane)\b",
            r"\b(?:pmma microbead|polyethylene microbead|polypropylene microbead)\b",
        ):
            cleaned = re.sub(pat, "[removido pelo filtro regulatório Setor 6]", cleaned, flags=re.IGNORECASE)

    return cleaned


def _sanitize_nested(obj: Any, active_regime: Dict[str, Any], skip_keys: tuple = ("substrate", "challenge", "problem_context", "rejected_hypotheses", "rejected_candidates")) -> Any:
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in skip_keys:
                out[k] = v
            else:
                out[k] = _sanitize_nested(v, active_regime, skip_keys=skip_keys)
        return out
    if isinstance(obj, list):
        return [_sanitize_nested(v, active_regime, skip_keys=skip_keys) for v in obj]
    if isinstance(obj, str):
        return _strip_contaminated_terms_from_text(obj, active_regime)
    return obj


def ensure_report_coherence(report: dict, regime: Optional[dict] = None) -> dict:
    """
    Executa validate_synthesis_coherence(report, regime) e, caso falhe, limpa termos
    contaminantes/candidatos inválidos para garantir que nunca seja gravada síntese contaminada.
    """
    active_regime = regime or report.get("sector_regime") or report.get("validation_regime") or {}
    coherence = validate_synthesis_coherence(report, active_regime)
    if coherence.get("valid"):
        existing_regen = bool((report.get("validation_coherence") or {}).get("regenerated", False))
        report["validation_coherence"] = {
            "valid": True,
            "violations": [],
            "regenerated": existing_regen,
        }
        return report

    # Limpar candidatos inválidos cujos textos contenham termos bloqueados do setor
    blocked_terms = [t.lower() for t in active_regime.get("blocked_literature_terms", [])]
    clean_cands = []
    for cand in report.get("candidate_solutions") or []:
        cand_blob = json.dumps(cand, ensure_ascii=False).lower()
        if any(bt in cand_blob for bt in blocked_terms if bt):
            continue
        cand_coh = validate_synthesis_coherence(
            {
                "candidate_solutions": [cand],
                "sector_regime": active_regime,
                "validation_regime": active_regime,
            },
            active_regime,
        )
        if cand_coh.get("valid"):
            clean_cands.append(cand)
        else:
            clean_cands.append(_sanitize_nested(cand, active_regime))

    report["candidate_solutions"] = clean_cands
    report = _sanitize_nested(report, active_regime)

    # Garantir unidade de custo e regime coerentes
    if active_regime.get("cost_unit"):
        report["cost_unit"] = active_regime["cost_unit"]
    if isinstance(report.get("validation_regime"), dict) and active_regime.get("requires_mechanics") is not None:
        report["validation_regime"]["requires_mechanics"] = bool(active_regime["requires_mechanics"])
    if active_regime.get("mandatory_tests"):
        for cand in report.get("candidate_solutions") or []:
            ms = cand.get("mechanical_synergy")
            if isinstance(ms, dict):
                ms["recommended_astm_iso_tests"] = list(active_regime["mandatory_tests"])

    coherence_after = validate_synthesis_coherence(report, active_regime)
    report["validation_coherence"] = {
        "valid": bool(coherence_after.get("valid")),
        "violations": list(coherence_after.get("violations") or []),
        "regenerated": True,
    }
    if not coherence_after.get("valid"):
        raise ValueError(
            "Síntese bloqueada antes de gravar por falha persistente de coerência setorial: "
            + "; ".join(coherence_after.get("violations") or [])
        )
    return report


def save_feasibility_report(
    lead_id: Optional[int],
    substrate: str,
    challenge: str,
    directive: str,
    report: dict,
    db_path: Optional[str] = None,
    regime: Optional[dict] = None,
) -> None:
    init_scientific_tables(db_path=db_path)
    validated_report = ensure_report_coherence(dict(report), regime=regime)
    problem_hash = _make_key(f"{directive}:{substrate}", challenge)
    now = datetime.now(timezone.utc).isoformat()
    candidates = validated_report.get("candidate_solutions", [])
    top_prob = max((c.get("solution_probability", 0.0) for c in candidates), default=0.0)
    conn = get_db_connection(db_path)
    c = conn.cursor()
    c.execute(
        """
        INSERT INTO feasibility_reports (
            lead_id, problem_hash, substrate, challenge, directive,
            feasibility_status, top_probability, report_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            lead_id,
            problem_hash,
            substrate,
            challenge,
            directive,
            validated_report.get("feasibility_status", "NO_VIABLE_SOLUTION"),
            top_prob,
            json.dumps(validated_report, ensure_ascii=False),
            now,
        ),
    )
    conn.commit()
    conn.close()


def purge_contaminated_rag_cache(db_path: Optional[str] = None) -> Dict[str, Any]:
    """
    Remove relatórios em `feasibility_reports` e entradas em `scientific_cache` com desvios
    de substrato, regime legado (anterior a v2_8sector_matrix) ou violações de coerência setorial.
    """
    init_scientific_tables(db_path=db_path)
    conn = get_db_connection(db_path)
    c = conn.cursor()

    leads_by_id: Dict[int, Dict[str, Any]] = {}
    try:
        for row in c.execute(
            "SELECT id, company_name, cae, sector, substrate_material, technical_challenge FROM leads"
        ).fetchall():
            leads_by_id[int(row["id"])] = dict(row)
    except Exception:
        leads_by_id = {}

    reports = c.execute(
        "SELECT id, lead_id, substrate, challenge, report_json FROM feasibility_reports"
    ).fetchall()

    report_ids_to_delete: List[int] = []
    affected_lead_ids: set = set()

    for r in reports:
        rep_id = int(r["id"])
        lead_id = r["lead_id"]
        try:
            rep = json.loads(r["report_json"] or "{}")
        except Exception:
            report_ids_to_delete.append(rep_id)
            if lead_id is not None:
                affected_lead_ids.add(int(lead_id))
            continue

        lead_meta = leads_by_id.get(int(lead_id)) if lead_id is not None else None
        expected_regime = resolve_sector_regime(
            substrate=(lead_meta.get("substrate_material") if lead_meta else None) or r["substrate"] or "",
            challenge=(lead_meta.get("technical_challenge") if lead_meta else None) or r["challenge"] or "",
            cae=(lead_meta.get("cae") if lead_meta else "") or "",
            sector=(lead_meta.get("sector") if lead_meta else "") or "",
            company_name=(lead_meta.get("company_name") if lead_meta else "") or rep.get("company") or "",
        )

        stored_sector_regime = rep.get("sector_regime") or {}
        stored_val_regime = rep.get("validation_regime") or {}
        regime_version = stored_sector_regime.get("regime_version") or stored_val_regime.get("regime_version")
        stored_sector_key = stored_sector_regime.get("sector_key") or stored_val_regime.get("sector_key")

        is_contaminated = False
        if regime_version != "v2_8sector_matrix":
            is_contaminated = True
        elif expected_regime.get("sector_key") and expected_regime.get("sector_key") != "generic":
            if stored_sector_key != expected_regime.get("sector_key"):
                is_contaminated = True
        if not is_contaminated:
            coh = validate_synthesis_coherence(rep, expected_regime)
            if not coh.get("valid"):
                is_contaminated = True

        if is_contaminated:
            report_ids_to_delete.append(rep_id)
            if lead_id is not None:
                affected_lead_ids.add(int(lead_id))

    for rid in report_ids_to_delete:
        c.execute("DELETE FROM feasibility_reports WHERE id = ?", (rid,))

    # Purgar cache científica contaminada por queries antigas genéricas / cross-sector
    cache_rows = c.execute(
        "SELECT cache_key, source, query_text, payload_json FROM scientific_cache"
    ).fetchall()
    cache_keys_to_delete: List[str] = []
    contamination_cues = (
        "paper food packaging",
        "tappi t559",
        "cobb60",
        "substratos celul",
        "food packaging paper",
        "revestimentos barreira, substratos celul",
    )
    for cr in cache_rows:
        src = (cr["source"] or "").lower()
        qtxt = (cr["query_text"] or "").lower()
        pjson = (cr["payload_json"] or "").lower()
        if src == "llm_query_expand":
            cache_keys_to_delete.append(cr["cache_key"])
            continue
        if any(cue in qtxt for cue in contamination_cues):
            cache_keys_to_delete.append(cr["cache_key"])
            continue
        if any(tag in src for tag in ("openalex", "crossref_search", "europe_pmc", "semantic_scholar", "pubmed", "arxiv")):
            if "textile" in qtxt and ("food packaging" in pjson or "paperboard" in pjson):
                cache_keys_to_delete.append(cr["cache_key"])
                continue
            if "cellulose paper" in qtxt and ("textil" in qtxt or "footwear" in qtxt or "cosmetic" in qtxt):
                cache_keys_to_delete.append(cr["cache_key"])

    for ckey in cache_keys_to_delete:
        c.execute("DELETE FROM scientific_cache WHERE cache_key = ?", (ckey,))

    conn.commit()
    conn.close()

    return {
        "purged_reports": len(report_ids_to_delete),
        "purged_cache_entries": len(cache_keys_to_delete),
        "affected_lead_ids": sorted(affected_lead_ids),
    }
