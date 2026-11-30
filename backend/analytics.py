"""
Módulo de Análise Comercial, Científica & SIFIDE II (PostgreSQL Views + SQLite Fallback).

Fornece métricas agregadas sobre:
- Distribuição por Tiers (Tier 1 80-100 vs Tier 2 65-79) e Origens de Sinal
- Matriz Setor Industrial × Diretiva Europeia (PPWR, REACH, ESPR, CSRD)
- Funil de Enriquecimento, Validação de Decisores, Sinais A/B/C e Viabilidade RAG
- Top Contas Acionáveis com impacto financeiro SIFIDE II (até 82,5% ANI)
"""
from __future__ import annotations

import copy
import json
import os
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from country_rules import TAX_INCENTIVE_RULES, get_tax_incentive_rule, normalize_iso_country_code
from db_core import ensure_open_innovation_schema, get_database_runtime_status, get_db_connection
from lead_discovery.pain_maturity import OPEN_INNOVATION_SIGNAL_TYPE
from scientific_engine.cache import init_scientific_tables
from scientific_engine.config import DB_PATH


def _is_pg(conn: Any) -> bool:
    return getattr(conn, "engine", "") == "postgresql"


def _row_dict_clean(row: Any) -> Dict[str, Any]:
    d = dict(row)
    for k, v in list(d.items()):
        # Converter Decimal do PostgreSQL ROUND(...::numeric, N) para float JSON-serializável
        if v is not None and v.__class__.__name__ == "Decimal":
            d[k] = float(v)
    return d


def get_sql_health_summary(db_path: Optional[str] = None) -> Dict[str, Any]:
    status = get_database_runtime_status()
    conn = get_db_connection(db_path=db_path)
    c = conn.cursor()
    engine = "postgresql" if _is_pg(conn) else "sqlite"

    table_counts: Dict[str, int] = {}
    for tbl in (
        "leads",
        "lead_signals",
        "lead_decision_makers",
        "lead_enrichment_runs",
        "feasibility_reports",
        "scientific_cache",
    ):
        try:
            c.execute(f"SELECT COUNT(*) FROM {tbl}")
            row = c.fetchone()
            table_counts[tbl] = int(row[0]) if row else 0
        except Exception:
            table_counts[tbl] = 0

    views_ready: List[str] = []
    if engine == "postgresql":
        c.execute(
            """
            SELECT table_name FROM information_schema.views
            WHERE table_schema = 'public'
              AND table_name LIKE 'v_%'
            ORDER BY table_name
            """
        )
        views_ready = [str(r[0]) for r in c.fetchall()]

    conn.close()
    status["active_connection_engine"] = engine
    status["table_counts"] = table_counts
    status["analytical_views"] = views_ready
    return status


def get_pipeline_analytics_overview(db_path: Optional[str] = None, top_limit: int = 15) -> Dict[str, Any]:
    conn = get_db_connection(db_path=db_path)
    c = conn.cursor()
    is_pg = _is_pg(conn)

    if is_pg:
        c.execute("SELECT * FROM v_pipeline_tiers")
        tiers_breakdown = [_row_dict_clean(r) for r in c.fetchall()]

        c.execute("SELECT * FROM v_sector_directive_matrix")
        sector_matrix = [_row_dict_clean(r) for r in c.fetchall()]

        c.execute("SELECT * FROM v_enrichment_and_rag_funnel")
        funnel_row = c.fetchone()
        funnel = _row_dict_clean(funnel_row) if funnel_row else {}

        c.execute("SELECT * FROM v_top_actionable_leads LIMIT ?", (max(1, min(int(top_limit), 100)),))
        top_accounts = [_row_dict_clean(r) for r in c.fetchall()]
    else:
        c.execute(
            """
            SELECT
                CASE
                    WHEN l.lead_score >= 80 THEN 'Tier 1 (80-100)'
                    WHEN l.lead_score >= 65 THEN 'Tier 2 (65-79)'
                    ELSE 'Abaixo de 65'
                END AS tier_band,
                COALESCE(l.signal_origin, 'Outro') AS signal_origin,
                COUNT(*) AS lead_count,
                ROUND(AVG(l.lead_score), 1) AS avg_score,
                SUM(CASE WHEN EXISTS (
                    SELECT 1 FROM lead_decision_makers dm
                    WHERE dm.lead_id = l.id AND dm.fit_score >= 40
                ) THEN 1 ELSE 0 END) AS with_decision_maker,
                SUM(CASE WHEN EXISTS (
                    SELECT 1 FROM lead_signals ls
                    WHERE ls.lead_id = l.id AND ls.signal_type NOT IN ('Conta-Alvo Seed PT', 'Benchmark Regulatório')
                ) THEN 1 ELSE 0 END) AS with_public_signals,
                SUM(CASE WHEN EXISTS (
                    SELECT 1 FROM feasibility_reports fr
                    WHERE fr.lead_id = l.id
                ) THEN 1 ELSE 0 END) AS with_rag_feasibility,
                ROUND(SUM(COALESCE(l.estimated_budget, 0.0)), 2) AS gross_pipeline_eur,
                ROUND(SUM(COALESCE(l.estimated_budget, 0.0) * CASE WHEN CAST(REPLACE(COALESCE(CAST(l.sifide_rate AS TEXT), '0.825'), '%', '') AS REAL) > 1.0 THEN CAST(REPLACE(COALESCE(CAST(l.sifide_rate AS TEXT), '0.825'), '%', '') AS REAL) / 100.0 ELSE CAST(REPLACE(COALESCE(CAST(l.sifide_rate AS TEXT), '0.825'), '%', '') AS REAL) END), 2) AS sifide_tax_credit_eur,
                ROUND(SUM(COALESCE(l.estimated_budget, 0.0) * (1.0 - CASE WHEN CAST(REPLACE(COALESCE(CAST(l.sifide_rate AS TEXT), '0.825'), '%', '') AS REAL) > 1.0 THEN CAST(REPLACE(COALESCE(CAST(l.sifide_rate AS TEXT), '0.825'), '%', '') AS REAL) / 100.0 ELSE CAST(REPLACE(COALESCE(CAST(l.sifide_rate AS TEXT), '0.825'), '%', '') AS REAL) END)), 2) AS net_client_cost_eur
            FROM leads l
            GROUP BY tier_band, COALESCE(l.signal_origin, 'Outro')
            ORDER BY tier_band ASC, lead_count DESC
            """
        )
        tiers_breakdown = [_row_dict_clean(r) for r in c.fetchall()]

        c.execute(
            """
            SELECT
                COALESCE(NULLIF(TRIM(l.sector), ''), 'Não Classificado') AS sector,
                l.primary_directive,
                COUNT(*) AS lead_count,
                ROUND(AVG(l.lead_score), 1) AS avg_score,
                SUM(CASE WHEN l.urgency_level = 'Crítica' THEN 1 ELSE 0 END) AS critical_urgency_count,
                SUM(CASE WHEN l.lead_score >= 80 THEN 1 ELSE 0 END) AS tier1_count,
                SUM(CASE WHEN EXISTS (
                    SELECT 1 FROM lead_decision_makers dm
                    WHERE dm.lead_id = l.id AND dm.fit_score >= 40
                ) THEN 1 ELSE 0 END) AS dm_covered_count,
                ROUND(SUM(COALESCE(l.estimated_budget, 0.0)), 2) AS gross_pipeline_eur,
                ROUND(SUM(COALESCE(l.estimated_budget, 0.0) * CASE WHEN CAST(REPLACE(COALESCE(CAST(l.sifide_rate AS TEXT), '0.825'), '%', '') AS REAL) > 1.0 THEN CAST(REPLACE(COALESCE(CAST(l.sifide_rate AS TEXT), '0.825'), '%', '') AS REAL) / 100.0 ELSE CAST(REPLACE(COALESCE(CAST(l.sifide_rate AS TEXT), '0.825'), '%', '') AS REAL) END), 2) AS sifide_credit_eur
            FROM leads l
            GROUP BY COALESCE(NULLIF(TRIM(l.sector), ''), 'Não Classificado'), l.primary_directive
            ORDER BY lead_count DESC, avg_score DESC
            """
        )
        sector_matrix = [_row_dict_clean(r) for r in c.fetchall()]

        c.execute(
            """
            SELECT
                COUNT(*) AS total_leads,
                SUM(CASE WHEN COALESCE(l.website, '') != '' THEN 1 ELSE 0 END) AS with_validated_domain,
                SUM(CASE WHEN EXISTS (
                    SELECT 1 FROM lead_enrichment_runs r WHERE r.lead_id = l.id AND r.mx_valid = 1
                ) THEN 1 ELSE 0 END) AS with_mx_valid,
                SUM(CASE WHEN EXISTS (
                    SELECT 1 FROM lead_decision_makers dm WHERE dm.lead_id = l.id AND dm.fit_score >= 40
                ) THEN 1 ELSE 0 END) AS with_decision_maker,
                SUM(CASE WHEN EXISTS (
                    SELECT 1 FROM lead_signals ls WHERE ls.lead_id = l.id AND ls.signal_type NOT IN ('Conta-Alvo Seed PT', 'Benchmark Regulatório')
                ) THEN 1 ELSE 0 END) AS with_public_signals,
                SUM(CASE WHEN EXISTS (
                    SELECT 1 FROM feasibility_reports fr WHERE fr.lead_id = l.id
                ) THEN 1 ELSE 0 END) AS with_rag_analysis,
                SUM(CASE WHEN EXISTS (
                    SELECT 1 FROM feasibility_reports fr WHERE fr.lead_id = l.id AND fr.feasibility_status = 'VIABLE_CANDIDATES'
                ) THEN 1 ELSE 0 END) AS with_viable_rag,
                SUM(CASE WHEN COALESCE(l.scientist_approved, 0) = 1 THEN 1 ELSE 0 END) AS scientist_approved_count,
                SUM(CASE WHEN COALESCE(l.proposal_generated, 0) = 1 THEN 1 ELSE 0 END) AS proposal_generated_count
            FROM leads l
            """
        )
        funnel_row = c.fetchone()
        funnel = _row_dict_clean(funnel_row) if funnel_row else {}

        c.execute(
            """
            SELECT
                l.id,
                l.company_name,
                l.sector,
                l.primary_directive,
                l.lead_score,
                CASE WHEN l.lead_score >= 80 THEN 'Tier 1' WHEN l.lead_score >= 65 THEN 'Tier 2' ELSE 'Baixo' END AS tier,
                l.signal_origin,
                l.website,
                l.estimated_budget,
                ROUND(COALESCE(l.estimated_budget, 0.0) * (1.0 - CASE WHEN CAST(REPLACE(COALESCE(CAST(l.sifide_rate AS TEXT), '0.825'), '%', '') AS REAL) > 1.0 THEN CAST(REPLACE(COALESCE(CAST(l.sifide_rate AS TEXT), '0.825'), '%', '') AS REAL) / 100.0 ELSE CAST(REPLACE(COALESCE(CAST(l.sifide_rate AS TEXT), '0.825'), '%', '') AS REAL) END), 2) AS net_client_cost_eur,
                l.contact_name AS decision_maker_name,
                l.contact_role AS decision_maker_role,
                l.contact_email AS decision_maker_email,
                l.contact_linkedin AS decision_maker_linkedin
            FROM leads l
            ORDER BY l.lead_score DESC, l.id ASC
            LIMIT ?
            """,
            (max(1, min(int(top_limit), 100)),),
        )
        top_accounts = [_row_dict_clean(r) for r in c.fetchall()]

    c.execute(
        """
        SELECT source, COUNT(*) AS entries
        FROM scientific_cache
        GROUP BY source
        ORDER BY entries DESC
        """
    )
    cache_breakdown = [_row_dict_clean(r) for r in c.fetchall()]

    conn.close()

    gross_total = round(sum(float(t.get("gross_pipeline_eur") or 0.0) for t in tiers_breakdown), 2)
    sifide_total = round(sum(float(t.get("sifide_tax_credit_eur") or 0.0) for t in tiers_breakdown), 2)
    net_total = round(sum(float(t.get("net_client_cost_eur") or 0.0) for t in tiers_breakdown), 2)
    tier1_total = sum(int(t.get("lead_count") or 0) for t in tiers_breakdown if t.get("tier_band") == "Tier 1 (80-100)")
    tier2_total = sum(int(t.get("lead_count") or 0) for t in tiers_breakdown if t.get("tier_band") == "Tier 2 (65-79)")

    return {
        "engine": "postgresql" if is_pg else "sqlite",
        "executive_kpis": {
            "total_leads": int(funnel.get("total_leads") or 0),
            "tier1_count": tier1_total,
            "tier2_count": tier2_total,
            "gross_pipeline_eur": gross_total,
            "sifide_tax_credit_eur": sifide_total,
            "net_client_cost_eur": net_total,
            "decision_maker_coverage_pct": round(
                (100.0 * int(funnel.get("with_decision_maker") or 0) / max(1, int(funnel.get("total_leads") or 0))),
                1,
            ),
            "rag_coverage_pct": round(
                (100.0 * int(funnel.get("with_rag_analysis") or 0) / max(1, int(funnel.get("total_leads") or 0))),
                1,
            ),
        },
        "tiers_breakdown": tiers_breakdown,
        "sector_directive_matrix": sector_matrix,
        "enrichment_and_rag_funnel": funnel,
        "top_actionable_leads": top_accounts,
        "cache_breakdown": cache_breakdown,
    }


def _pct(part: int, total: int, decimals: int = 1) -> float:
    if total <= 0:
        return 0.0
    return round(100.0 * float(part) / float(total), decimals)


def _build_date_clause(col_expr: str, date_from: str, date_to: str) -> Tuple[str, List[Any]]:
    clauses: List[str] = []
    params: List[Any] = []
    df = (date_from or "").strip()[:10]
    dt = (date_to or "").strip()[:10]
    if df:
        clauses.append(f"SUBSTR(COALESCE({col_expr}, ''), 1, 10) >= ?")
        params.append(df)
    if dt:
        clauses.append(f"SUBSTR(COALESCE({col_expr}, ''), 1, 10) <= ?")
        params.append(dt)
    if not clauses:
        return "", []
    return " AND " + " AND ".join(clauses), params


def _build_sector_clause(col_expr: str, sector: str) -> Tuple[str, List[Any]]:
    sec = (sector or "").strip()
    if not sec:
        return "", []
    if sec == "Não Classificado":
        return f" AND ({col_expr} IS NULL OR TRIM({col_expr}) = '')", []
    return f" AND TRIM(COALESCE({col_expr}, '')) = ?", [sec]


def _build_country_clause(col_expr: str, country: str) -> Tuple[str, List[Any]]:
    raw = (country or "").strip().upper()
    if not raw:
        return "", []
    if raw in ("ES", "ESP", "ESPANHA", "ESPAÑA", "SPAIN"):
        return f" AND UPPER(TRIM(COALESCE({col_expr}, ''))) IN ('ES', 'ESP', 'ESPANHA', 'ESPAÑA', 'SPAIN')", []
    if raw in ("CH", "CHE", "SUÍÇA", "SUICA", "SWITZERLAND", "SCHWEIZ", "SUISSE", "SVIZZERA"):
        return f" AND UPPER(TRIM(COALESCE({col_expr}, ''))) IN ('CH', 'CHE', 'SUÍÇA', 'SUICA', 'SWITZERLAND', 'SCHWEIZ', 'SUISSE', 'SVIZZERA')", []
    if raw in ("PT", "PRT", "PORTUGAL"):
        return f" AND ({col_expr} IS NULL OR TRIM({col_expr}) = '' OR UPPER(TRIM({col_expr})) IN ('PT', 'PRT', 'PORTUGAL'))", []
    return f" AND UPPER(TRIM(COALESCE({col_expr}, ''))) = ?", [raw]


def _safe_fetchall(conn: Any, cursor: Any, sql: str, params: Tuple[Any, ...] = ()) -> List[Dict[str, Any]]:
    try:
        cursor.execute(sql, params)
        return [_row_dict_clean(r) for r in cursor.fetchall()]
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return []


def _safe_fetchone(conn: Any, cursor: Any, sql: str, params: Tuple[Any, ...] = ()) -> Dict[str, Any]:
    try:
        cursor.execute(sql, params)
        row = cursor.fetchone()
        return _row_dict_clean(row) if row else {}
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return {}


_SIGNAL_CATEGORY_ORDER = (
    "Diretórios & Clústeres ES",
    "BDNS / PERTE / CDTI (ES)",
    "Relatórios ESG/PDFs",
    "Seed List PT",
    "Consórcios & Associações PT",
    "PRR / Portugal 2030",
    "Patentes OEPM / EPO",
    "Expositores Feiras ES",
    "Centros Tecnológicos ES",
    "Clústeres & Associações CH",
    "ARAMIS / Innosuisse CH",
    "Swissreg / Patentes CH",
    "Vagas Técnicas CH",
    "CORDIS UE",
    "Vagas Técnicas (LinkedIn/Net-Empregos)",
    "Serper.dev",
)

_DM_SOURCE_ORDER = (
    "Pesquisa Web/LinkedIn",
    "CrossRef (Autores I&D)",
    "ORCID Public API",
    "Website Corporativo",
    "Outras Fontes I&D",
)

_SCIENTIFIC_DB_SPECS = (
    ("openalex", "OpenAlex"),
    ("semantic_scholar", "Semantic Scholar"),
    ("crossref", "Crossref"),
    ("pubchem", "PubChem"),
    ("europe_pmc", "Europe PMC"),
    ("arxiv", "arXiv"),
    ("epo_ops", "EPO OPS"),
    ("digital_csic", "DIGITAL.CSIC"),
    ("oepm_invenes", "OEPM / INVENES"),
    ("cordis_eu", "CORDIS UE (I&D Global)"),
    ("aramis_ch", "ARAMIS (Innosuisse CH)"),
    ("eth_research", "ETH Research Collection"),
    ("dora_lib4ri", "DORA (Empa / PSI / Eawag)"),
    ("infoscience_epfl", "Infoscience (EPFL)"),
    ("zenodo", "Zenodo Open Science"),
    ("wipo_patentscope", "WIPO PATENTSCOPE (WO)"),
    ("swissreg_ipi", "Swissreg (IPI CH)"),
    ("nist_webbook", "NIST Chemistry WebBook"),
    ("echa_reach", "ECHA (SVHC / Anexo XVII)"),
    ("efsa_openfoodtox", "EFSA OpenFoodTox"),
    ("rcaap_pt", "RCAAP (Repositórios PT)"),
    ("fraunhofer_publica", "Fraunhofer Publica"),
    ("core_api", "CORE API (Open Access)"),
    ("uspto_patentsview", "USPTO PatentsView (US)"),
    ("cameo_clp", "CAMEO Chemicals (NOAA) / ECHA CLP"),
)


def _classify_signal_source(signal_type: str, source_name: str, source_url: str) -> str:
    st = (signal_type or "").strip()
    st_low = st.lower()
    sn = (source_name or "").lower()
    su = (source_url or "").lower()
    if (
        "aramis" in st_low
        or "aramis" in sn
        or "aramis.admin.ch" in su
        or "innosuisse" in st_low
        or "innosuisse" in sn
    ):
        return "ARAMIS / Innosuisse CH"
    if (
        "swissreg" in st_low
        or "swissreg" in sn
        or "swissreg.ch" in su
        or "ipi ch" in sn
        or "patente ch" in st_low
        or "patentes ch" in st_low
    ):
        return "Swissreg / Patentes CH"
    if (
        "vagas técnicas ch" in st_low
        or "vagas técnicas ch" in sn
        or "jobs.ch" in sn
        or "jobs.ch" in su
        or "jobup.ch" in sn
        or "jobup.ch" in su
        or "myscience.ch" in sn
        or "myscience.ch" in su
        or ("vaga" in st_low and (" ch" in sn or sn.endswith("ch") or ".ch/" in su))
    ):
        return "Vagas Técnicas CH"
    if (
        st == "Diretório Oficial CH"
        or st.startswith("Ecossistema CH")
        or "clústeres & associações ch" in st_low
        or any(
            k in sn or k in su
            for k in (
                "kunststoff.swiss",
                "swiss polymers",
                "swiss packaging",
                "svi (",
                "scienceindustries",
                "skw (",
                "skw ",
                "bioalps",
                "swiss textiles",
                "swiss food research",
                "cluster food & nutrition",
                "öbu",
                "oebu",
                "swiss circular",
                "swissmem",
                "zefix.admin.ch",
                "zefix",
            )
        )
    ):
        return "Clústeres & Associações CH"
    if st == "CORDIS I&D" or sn.startswith("cordis") or "cordis" in st_low:
        return "CORDIS UE"
    if (
        st in ("Vaga Ativa", "EURAXESS I&D", "BEP Pública")
        or sn.startswith("recrutamento pt")
        or "net-empregos" in sn
        or "linkedin jobs" in sn
        or "infojobs" in sn
        or "vagas técnicas" in sn
        or "vagas técnicas" in st_low
    ):
        return "Vagas Técnicas (LinkedIn/Net-Empregos)"
    if (
        st in ("Relatório ESG / Sustentabilidade", "Relatório ESG / EINF", "Relatório de Gestão")
        or "esg" in st_low
        or "einf" in st_low
        or sn.startswith("portal oficial")
        or sn.startswith("query b")
        or any(
            k in sn
            for k in (
                "forética",
                "foretica",
                "pacto mundial",
                "club de excelencia",
                "miteco",
                "bcsd",
                "grace portugal",
                "página esg",
                "pdf esg",
            )
        )
    ):
        return "Relatórios ESG/PDFs"
    if (
        "prr" in sn
        or "portugal 2030" in sn
        or "pt2030" in sn
        or "compete" in sn
        or "bioshoes4all" in sn
        or "from fossil to forest" in sn
        or "bioeconomia azul" in sn
        or "greenauto" in sn
        or "portugal2030" in su
        or "compete2020" in su
    ):
        return "PRR / Portugal 2030"
    if (
        "bdns" in st_low
        or "cdti" in st_low
        or "perte" in st_low
        or "pyme innovadora" in st_low
        or "bdns" in sn
        or "cdti" in sn
        or "perte" in sn
        or "pyme innovadora" in sn
    ):
        return "BDNS / PERTE / CDTI (ES)"
    if (
        "oepm" in st_low
        or "epo" in st_low
        or "patente" in st_low
        or "oepm" in sn
        or "invenes" in sn
    ):
        return "Patentes OEPM / EPO"
    if "expositores" in st_low or "expositores" in sn or any(
        k in sn for k in ("equiplast", "hispack", "expoquimia", "futurmoda")
    ):
        return "Expositores Feiras ES"
    if "asociados " in st_low or "asociados " in sn or any(
        k in sn for k in ("ainia", "eurecat", "itene", "inescop", "aitex", "aimplas")
    ):
        return "Centros Tecnológicos ES"
    if (
        st == "Diretório Oficial ES"
        or st.startswith("Ecossistema ES (")
        or any(
            k in sn
            for k in (
                "clusaga",
                "ceaga",
                "sernauto",
                "food+i",
                "avia diretório",
                "avecal",
                "asefapi",
                "aspapel",
                "anaip",
                "feique",
                "chemmed",
                "aecork",
                "pacto español",
                "cicloplast",
                "beauty cluster",
                "vitartis",
                "modacc",
                "fice",
                "quimacova",
                "ateval",
                "packaging cluster",
                "cluster envase",
                "fiab",
            )
        )
    ):
        return "Diretórios & Clústeres ES"
    if st == "Ecossistema PT (Consórcio)" or sn.startswith("consórcio pt"):
        return "Consórcios & Associações PT"
    if st in ("Conta-Alvo Seed PT", "Ecossistema PT (Lista Oficial)"):
        return "Seed List PT"
    return "Serper.dev"


def classify_lead_origin_source(signal_origin: str) -> str:
    """Mapeia o campo principal `leads.signal_origin` para uma das fontes canónicas do Módulo 2."""
    so = (signal_origin or "").strip()
    low = so.lower()
    if not so:
        return ""
    if so in _SIGNAL_CATEGORY_ORDER:
        return so
    if "aramis" in low or "innosuisse" in low:
        return "ARAMIS / Innosuisse CH"
    if "swissreg" in low or "ipi ch" in low or "patentes ch" in low or "patente ch" in low:
        return "Swissreg / Patentes CH"
    if "vagas técnicas ch" in low or "jobs.ch" in low or "jobup.ch" in low or "myscience.ch" in low:
        return "Vagas Técnicas CH"
    if (
        so.startswith("Ecossistema CH")
        or so == "Diretório Oficial CH"
        or any(
            k in low
            for k in (
                "kunststoff",
                "swiss polymers",
                "swiss packaging",
                "scienceindustries",
                "bioalps",
                "swiss textiles",
                "swiss food research",
                "cluster food & nutrition",
                "öbu",
                "oebu",
                "swiss circular",
                "swissmem",
                "zefix",
            )
        )
    ):
        return "Clústeres & Associações CH"
    if so == "CORDIS I&D" or "cordis" in low:
        return "CORDIS UE"
    if so in ("Vaga Ativa", "EURAXESS I&D", "BEP Pública") or "vaga" in low or "euraxess" in low or "infojobs" in low:
        return "Vagas Técnicas (LinkedIn/Net-Empregos)"
    if (
        so in ("Relatório ESG / Sustentabilidade", "Relatório ESG / EINF", "Relatório de Gestão")
        or "esg" in low
        or "einf" in low
        or "relatório" in low
        or any(k in low for k in ("forética", "foretica", "pacto mundial", "miteco", "bcsd", "grace"))
    ):
        return "Relatórios ESG/PDFs"
    if any(k in low for k in ("prr", "portugal 2030", "pt2030", "compete", "bioshoes4all", "fossil to forest", "bioeconomia azul", "greenauto")):
        return "PRR / Portugal 2030"
    if any(k in low for k in ("bdns", "cdti", "perte", "pyme innovadora")):
        return "BDNS / PERTE / CDTI (ES)"
    if any(k in low for k in ("oepm", "epo", "patente", "invenes")):
        return "Patentes OEPM / EPO"
    if "expositores" in low or any(k in low for k in ("equiplast", "hispack", "expoquimia", "futurmoda")):
        return "Expositores Feiras ES"
    if "asociados " in low or any(k in low for k in ("ainia", "eurecat", "itene", "inescop", "aitex", "aimplas")):
        return "Centros Tecnológicos ES"
    if so.startswith("Ecossistema ES (") or so == "Diretório Oficial ES":
        return "Diretórios & Clústeres ES"
    if so in ("Conta-Alvo Ecossistema PT", "Ecossistema PT (Consórcio)") or "consórcio pt" in low:
        return "Consórcios & Associações PT"
    if so in ("Conta-Alvo Seed PT", "Ecossistema PT (Lista Oficial)") or "seed" in low:
        return "Seed List PT"
    if so in ("Imprensa PT", "Projeto I&D PT", "Decisor Técnico PT", "OpenAlex Indústria PT"):
        return "Serper.dev"
    return ""


def compute_lead_ids_by_signal_source(conn: Any, c: Any) -> Dict[str, List[int]]:
    """Agrupa IDs de leads por fonte canónica cruzando `leads.signal_origin` e `lead_signals`."""
    buckets: Dict[str, set] = {cat: set() for cat in _SIGNAL_CATEGORY_ORDER}

    lead_rows = _safe_fetchall(conn, c, "SELECT id, signal_origin FROM leads")
    for r in lead_rows:
        lid = r.get("id")
        if lid is None:
            continue
        cat = classify_lead_origin_source(str(r.get("signal_origin") or ""))
        if cat in buckets:
            buckets[cat].add(int(lid))

    sig_rows = _safe_fetchall(
        conn,
        c,
        "SELECT lead_id, signal_type, source_name, source_url FROM lead_signals WHERE lead_id IS NOT NULL",
    )
    for r in sig_rows:
        lid = r.get("lead_id")
        if lid is None:
            continue
        cat = _classify_signal_source(
            str(r.get("signal_type") or ""),
            str(r.get("source_name") or ""),
            str(r.get("source_url") or ""),
        )
        if cat in buckets:
            buckets[cat].add(int(lid))

    return {cat: sorted(buckets[cat]) for cat in _SIGNAL_CATEGORY_ORDER}


def get_signal_source_counts(conn: Any, c: Any) -> List[Dict[str, Any]]:
    """Devolve as 6 fontes canónicas do Módulo 2 com a respetiva contagem única de leads."""
    mapping = compute_lead_ids_by_signal_source(conn, c)
    return [
        {"source": cat, "leads_count": len(mapping[cat])}
        for cat in _SIGNAL_CATEGORY_ORDER
    ]


def _classify_dm_source(source_name: str) -> str:
    sn = (source_name or "").lower()
    if sn.startswith("orcid"):
        return "ORCID Public API"
    if sn.startswith("crossref"):
        return "CrossRef (Autores I&D)"
    if sn.startswith("website corporativo"):
        return "Website Corporativo"
    if sn.startswith("pesquisa web") or sn.startswith("query c"):
        return "Pesquisa Web/LinkedIn"
    if "orcid" in sn:
        return "ORCID Public API"
    if "crossref" in sn:
        return "CrossRef (Autores I&D)"
    if "website" in sn:
        return "Website Corporativo"
    if "linkedin" in sn or "pesquisa web" in sn:
        return "Pesquisa Web/LinkedIn"
    return "Outras Fontes I&D"


def _match_scientific_db_id(source_label: str) -> Optional[str]:
    s = (source_label or "").strip().lower()
    if s.startswith("openalex"):
        return "openalex"
    if s.startswith("semantic scholar"):
        return "semantic_scholar"
    if s.startswith("crossref"):
        return "crossref"
    if s.startswith("pubchem"):
        return "pubchem"
    if s.startswith("europe pmc"):
        return "europe_pmc"
    if s.startswith("arxiv"):
        return "arxiv"
    if s.startswith("epo ops"):
        return "epo_ops"
    if s.startswith("digital.csic") or "csic" in s:
        return "digital_csic"
    if s.startswith("oepm") or "invenes" in s:
        return "oepm_invenes"
    if s.startswith("cordis"):
        return "cordis_eu"
    if "aramis" in s:
        return "aramis_ch"
    if "eth research" in s or "eth_research" in s or "ethz" in s:
        return "eth_research"
    if "dora" in s or "lib4ri" in s or "empa" in s:
        return "dora_lib4ri"
    if "infoscience" in s or "epfl" in s:
        return "infoscience_epfl"
    if "zenodo" in s:
        return "zenodo"
    if "wipo" in s or "patentscope" in s:
        return "wipo_patentscope"
    if "swissreg" in s or "ipi ch" in s:
        return "swissreg_ipi"
    if "nist" in s or "webbook" in s:
        return "nist_webbook"
    if "echa" in s and "clp" in s or "cameo" in s:
        return "cameo_clp"
    if "echa" in s:
        return "echa_reach"
    if "efsa" in s or "openfoodtox" in s:
        return "efsa_openfoodtox"
    if "rcaap" in s:
        return "rcaap_pt"
    if "fraunhofer" in s or "publica" in s:
        return "fraunhofer_publica"
    if "core api" in s or s == "core" or "core_api" in s:
        return "core_api"
    if "uspto" in s or "patentsview" in s:
        return "uspto_patentsview"
    return None


def _match_cache_db_id(cache_source: str) -> Optional[str]:
    s = (cache_source or "").strip().lower()
    if s.startswith("openalex"):
        return "openalex"
    if s.startswith("semantic_scholar") or s == "s2_citations":
        return "semantic_scholar"
    if s.startswith("crossref"):
        return "crossref"
    if s.startswith("pubchem"):
        return "pubchem"
    if s.startswith("europe_pmc") or s == "epmc_fulltext":
        return "europe_pmc"
    if s.startswith("arxiv"):
        return "arxiv"
    if s.startswith("epo"):
        return "epo_ops"
    if s.startswith("digital_csic"):
        return "digital_csic"
    if s.startswith("oepm"):
        return "oepm_invenes"
    if s.startswith("cordis"):
        return "cordis_eu"
    if s.startswith("aramis"):
        return "aramis_ch"
    if s.startswith("eth_research") or s.startswith("eth"):
        return "eth_research"
    if s.startswith("dora") or s.startswith("lib4ri"):
        return "dora_lib4ri"
    if s.startswith("infoscience") or s.startswith("epfl"):
        return "infoscience_epfl"
    if s.startswith("zenodo"):
        return "zenodo"
    if s.startswith("wipo") or s.startswith("patentscope"):
        return "wipo_patentscope"
    if s.startswith("swissreg"):
        return "swissreg_ipi"
    if s.startswith("nist"):
        return "nist_webbook"
    if s.startswith("cameo"):
        return "cameo_clp"
    if s.startswith("echa"):
        return "echa_reach"
    if s.startswith("efsa") or s.startswith("openfoodtox"):
        return "efsa_openfoodtox"
    if s.startswith("rcaap"):
        return "rcaap_pt"
    if s.startswith("fraunhofer"):
        return "fraunhofer_publica"
    if s.startswith("core_api") or s.startswith("core_v3"):
        return "core_api"
    if s.startswith("uspto") or s.startswith("patentsview"):
        return "uspto_patentsview"
    return None


def _has_epo_credentials() -> bool:
    pair_a = bool(os.environ.get("EPO_OPS_CONSUMER_KEY", "").strip() and os.environ.get("EPO_OPS_CONSUMER_SECRET", "").strip())
    pair_b = bool(os.environ.get("EPO_OPS_KEY", "").strip() and os.environ.get("EPO_OPS_SECRET", "").strip())
    return pair_a or pair_b


def _compute_pipeline_overview(
    conn: Any,
    c: Any,
    sector: str,
    date_from: str,
    date_to: str,
    country: str = "",
) -> Dict[str, Any]:
    sec_sql, sec_params = _build_sector_clause("l.sector", sector)
    date_sql, date_params = _build_date_clause("l.created_at", date_from, date_to)
    ctry_sql, ctry_params = _build_country_clause("l.country", country)
    lead_where = f"1=1{sec_sql}{date_sql}{ctry_sql}"
    lead_params = tuple(sec_params + date_params + ctry_params)
    ensure_open_innovation_schema(conn)

    kpi_row = _safe_fetchone(
        conn,
        c,
        f"""
        SELECT
            COUNT(*) AS total_companies,
            SUM(CASE WHEN COALESCE(l.lead_score, 0) >= 80 THEN 1 ELSE 0 END) AS tier_1,
            SUM(CASE WHEN COALESCE(l.lead_score, 0) >= 65 AND COALESCE(l.lead_score, 0) < 80 THEN 1 ELSE 0 END) AS tier_2,
            SUM(CASE WHEN COALESCE(l.is_open_innovation, 0) = 1
                 OR EXISTS (SELECT 1 FROM lead_signals ls WHERE ls.lead_id = l.id AND ls.signal_type = ?)
                 THEN 1 ELSE 0 END) AS open_innovation_count,
            COALESCE(SUM(COALESCE(l.estimated_budget, 0.0)), 0.0) AS estimated_pipeline_value,
            SUM(CASE WHEN COALESCE(l.proposal_generated, 0) = 1 THEN 1 ELSE 0 END) AS stage_proposal,
            SUM(CASE WHEN COALESCE(l.proposal_generated, 0) = 0 AND COALESCE(l.scientist_approved, 0) = 1 THEN 1 ELSE 0 END) AS stage_validated,
            SUM(CASE WHEN COALESCE(l.proposal_generated, 0) = 0 AND COALESCE(l.scientist_approved, 0) = 0
                 AND EXISTS (SELECT 1 FROM feasibility_reports fr WHERE fr.lead_id = l.id) THEN 1 ELSE 0 END) AS stage_rag,
            SUM(CASE WHEN COALESCE(l.proposal_generated, 0) = 0 AND COALESCE(l.scientist_approved, 0) = 0
                 AND NOT EXISTS (SELECT 1 FROM feasibility_reports fr WHERE fr.lead_id = l.id) THEN 1 ELSE 0 END) AS stage_novo
        FROM leads l
        WHERE {lead_where}
        """,
        tuple([OPEN_INNOVATION_SIGNAL_TYPE] + list(lead_params)),
    )

    # Cálculo dinâmico de Crédito Fiscal Estimado por país (TAX_INCENTIVE_RULES)
    country_budget_rows = _safe_fetchall(
        conn,
        c,
        f"""
        SELECT
            COALESCE(NULLIF(TRIM(l.country), ''), 'PT') AS raw_country,
            COALESCE(SUM(COALESCE(l.estimated_budget, 0.0)), 0.0) AS country_pipeline_value
        FROM leads l
        WHERE {lead_where}
        GROUP BY COALESCE(NULLIF(TRIM(l.country), ''), 'PT')
        """,
        lead_params,
    )
    pipeline_by_iso: Dict[str, float] = {}
    for cr in country_budget_rows:
        iso = normalize_iso_country_code(str(cr.get("raw_country") or "PT"))
        pipeline_by_iso[iso] = pipeline_by_iso.get(iso, 0.0) + float(cr.get("country_pipeline_value") or 0.0)

    estimated_tax_credit = 0.0
    tax_credit_breakdown: List[Dict[str, Any]] = []
    for iso, c_val in sorted(pipeline_by_iso.items(), key=lambda kv: -kv[1]):
        rule = get_tax_incentive_rule(iso)
        c_credit = round(c_val * float(rule["rate"]), 2)
        estimated_tax_credit += c_credit
        tax_credit_breakdown.append({
            "country": iso,
            "label": rule["label"],
            "rate": float(rule["rate"]),
            "pipeline_value_eur": round(c_val, 2),
            "estimated_credit_eur": c_credit,
        })
    estimated_tax_credit = round(estimated_tax_credit, 2)

    active_country_iso = normalize_iso_country_code(country) if (country or "").strip() else ""
    estimated_pipeline_value = round(float(kpi_row.get("estimated_pipeline_value") or 0.0), 2)
    if active_country_iso:
        active_rule = get_tax_incentive_rule(active_country_iso)
        tax_credit_regime_label = active_rule["label"]
        tax_credit_rate = float(active_rule["rate"])
    else:
        tax_credit_regime_label = "Incentivos fiscais I&D consolidados (multi-país)"
        tax_credit_rate = round(estimated_tax_credit / estimated_pipeline_value, 4) if estimated_pipeline_value > 0 else 0.0

    total_companies = int(kpi_row.get("total_companies") or 0)
    tier_1 = int(kpi_row.get("tier_1") or 0)
    tier_2 = int(kpi_row.get("tier_2") or 0)

    viability_row = _safe_fetchone(
        conn,
        c,
        f"""
        SELECT
            COUNT(*) AS analyzed_leads,
            SUM(CASE WHEN (
                SELECT fr.feasibility_status FROM feasibility_reports fr
                WHERE fr.lead_id = l.id
                ORDER BY fr.id DESC LIMIT 1
            ) = 'VIABLE_CANDIDATES' THEN 1 ELSE 0 END) AS viable_leads
        FROM leads l
        WHERE {lead_where}
          AND EXISTS (SELECT 1 FROM feasibility_reports fr WHERE fr.lead_id = l.id)
        """,
        lead_params,
    )
    analyzed_leads = int(viability_row.get("analyzed_leads") or 0)
    viable_leads = int(viability_row.get("viable_leads") or 0)

    sector_rows = _safe_fetchall(
        conn,
        c,
        f"""
        SELECT
            COALESCE(NULLIF(TRIM(l.sector), ''), 'Não Classificado') AS sector,
            COUNT(*) AS leads_count,
            SUM(CASE WHEN COALESCE(l.lead_score, 0) >= 80 THEN 1 ELSE 0 END) AS tier_1_count,
            COALESCE(SUM(COALESCE(l.estimated_budget, 0.0)), 0.0) AS pipeline_value_eur
        FROM leads l
        WHERE {lead_where}
        GROUP BY COALESCE(NULLIF(TRIM(l.sector), ''), 'Não Classificado')
        ORDER BY leads_count DESC, sector ASC
        """,
        lead_params,
    )
    sector_distribution = [
        {
            "sector": str(r["sector"]),
            "leads_count": int(r["leads_count"] or 0),
            "pct": _pct(int(r["leads_count"] or 0), total_companies),
            "tier_1_count": int(r["tier_1_count"] or 0),
            "pipeline_value_eur": round(float(r["pipeline_value_eur"] or 0.0), 2),
        }
        for r in sector_rows
    ]

    stage_novo = int(kpi_row.get("stage_novo") or 0)
    stage_rag = int(kpi_row.get("stage_rag") or 0)
    stage_validated = int(kpi_row.get("stage_validated") or 0)
    stage_proposal = int(kpi_row.get("stage_proposal") or 0)

    # Funil ordenado com partição exata (soma == total_companies) + acumulado monotónico
    status_funnel = [
        {
            "stage": "Novo",
            "leads_count": stage_novo,
            "cumulative_count": total_companies,
            "pct": _pct(stage_novo, total_companies),
        },
        {
            "stage": "RAG Gerado",
            "leads_count": stage_rag,
            "cumulative_count": stage_rag + stage_validated + stage_proposal,
            "pct": _pct(stage_rag, total_companies),
        },
        {
            "stage": "Validado Cientistas",
            "leads_count": stage_validated,
            "cumulative_count": stage_validated + stage_proposal,
            "pct": _pct(stage_validated, total_companies),
        },
        {
            "stage": "Proposta CPQ Gerada",
            "leads_count": stage_proposal,
            "cumulative_count": stage_proposal,
            "pct": _pct(stage_proposal, total_companies),
        },
    ]

    return {
        "active_country": active_country_iso,
        "total_industrial_companies": total_companies,
        "open_innovation_count": int(kpi_row.get("open_innovation_count") or 0),
        "qualified_leads": {
            "total": tier_1 + tier_2,
            "tier_1": tier_1,
            "tier_2": tier_2,
        },
        "analyzed_leads_count": analyzed_leads,
        "viable_leads_count": viable_leads,
        "scientific_viability_rate": _pct(viable_leads, analyzed_leads),
        "estimated_pipeline_value": estimated_pipeline_value,
        "estimated_tax_credit": estimated_tax_credit,
        "potential_sifide_credit": estimated_tax_credit,
        "tax_credit_regime_label": tax_credit_regime_label,
        "tax_credit_rate": tax_credit_rate,
        "tax_credit_breakdown": tax_credit_breakdown,
        "sector_distribution": sector_distribution,
        "status_funnel": status_funnel,
    }


def _compute_lead_sources_audit(
    conn: Any,
    c: Any,
    sector: str,
    date_from: str,
    date_to: str,
    country: str = "",
) -> Dict[str, Any]:
    sec_sql, sec_params = _build_sector_clause("l.sector", sector)
    sig_date_sql, sig_date_params = _build_date_clause("ls.detected_at", date_from, date_to)
    ctry_sql, ctry_params = _build_country_clause("l.country", country)

    sig_rows = _safe_fetchall(
        conn,
        c,
        f"""
        SELECT ls.lead_id, ls.signal_type, ls.source_name, ls.source_url
        FROM lead_signals ls
        INNER JOIN leads l ON l.id = ls.lead_id
        WHERE 1=1{sec_sql}{sig_date_sql}{ctry_sql}
        """,
        tuple(sec_params + sig_date_params + ctry_params),
    )

    counts: Dict[str, int] = {cat: 0 for cat in _SIGNAL_CATEGORY_ORDER}
    leads_by_cat: Dict[str, set] = {cat: set() for cat in _SIGNAL_CATEGORY_ORDER}
    for r in sig_rows:
        cat = _classify_signal_source(
            str(r.get("signal_type") or ""),
            str(r.get("source_name") or ""),
            str(r.get("source_url") or ""),
        )
        counts[cat] += 1
        if r.get("lead_id") is not None:
            leads_by_cat[cat].add(int(r["lead_id"]))

    total_signals = len(sig_rows)
    signals_breakdown = sorted(
        [
            {
                "source": cat,
                "leads_count": len(leads_by_cat[cat]),
                "signals_count": counts[cat],
                "pct": _pct(counts[cat], total_signals),
            }
            for cat in _SIGNAL_CATEGORY_ORDER
        ],
        key=lambda x: (-x["signals_count"], _SIGNAL_CATEGORY_ORDER.index(x["source"])),
    )

    # Auditoria Serper.dev vs Cache SQL (api_usage_logs + histórico scientific_cache web_search)
    log_date_sql, log_date_params = _build_date_clause("created_at", date_from, date_to)
    cache_date_sql, cache_date_params = _build_date_clause("created_at", date_from, date_to)

    usage_row = _safe_fetchone(
        conn,
        c,
        f"""
        SELECT
            SUM(CASE WHEN provider = 'serper' AND cache_hit = 0 THEN 1 ELSE 0 END) AS logged_live,
            SUM(CASE WHEN provider = 'serper' AND cache_hit = 1 THEN 1 ELSE 0 END) AS logged_hits,
            MIN(CASE WHEN provider = 'serper' THEN created_at ELSE NULL END) AS first_log_at
        FROM api_usage_logs
        WHERE 1=1{log_date_sql}
        """,
        tuple(log_date_params),
    )
    logged_live = int(usage_row.get("logged_live") or 0)
    logged_hits = int(usage_row.get("logged_hits") or 0)
    first_log_at = str(usage_row.get("first_log_at") or "").strip()

    cache_total_row = _safe_fetchone(
        conn,
        c,
        f"""
        SELECT COUNT(*) AS stored_entries
        FROM scientific_cache
        WHERE source = 'web_search'{cache_date_sql}
        """,
        tuple(cache_date_params),
    )
    cached_queries_stored = int(cache_total_row.get("stored_entries") or 0)

    # Contar chamadas históricas em scientific_cache anteriores ao início da telemetria em api_usage_logs
    cse_pattern = '%"mode": "ok_cse"%'
    if first_log_at:
        hist_row = _safe_fetchone(
            conn,
            c,
            f"""
            SELECT COUNT(*) AS hist_live
            FROM scientific_cache
            WHERE source = 'web_search'
              AND created_at < ?
              AND LOWER(COALESCE(payload_json, '')) NOT LIKE ?
              {cache_date_sql}
            """,
            tuple([first_log_at, cse_pattern] + cache_date_params),
        )
    else:
        hist_row = _safe_fetchone(
            conn,
            c,
            f"""
            SELECT COUNT(*) AS hist_live
            FROM scientific_cache
            WHERE source = 'web_search'
              AND LOWER(COALESCE(payload_json, '')) NOT LIKE ?
              {cache_date_sql}
            """,
            tuple([cse_pattern] + cache_date_params),
        )
    historical_live = int(hist_row.get("hist_live") or 0)

    # Caso a coluna cache_hits exista em scientific_cache, usar o máximo para não subcontar hits sem log
    cache_hits_col_row = _safe_fetchone(
        conn,
        c,
        f"""
        SELECT COALESCE(SUM(COALESCE(cache_hits, 0)), 0) AS col_hits
        FROM scientific_cache
        WHERE source = 'web_search'{cache_date_sql}
        """,
        tuple(cache_date_params),
    )
    col_hits = int(cache_hits_col_row.get("col_hits") or 0)

    serper_live_calls = historical_live + logged_live
    postgres_cache_hits = max(logged_hits, col_hits)
    total_serper_lookups = serper_live_calls + postgres_cache_hits
    serper_configured = bool(os.environ.get("SERPER_API_KEY", "").strip())
    try:
        monthly_quota = int(os.environ.get("SERPER_MONTHLY_CREDITS", "2500") or 2500)
    except ValueError:
        monthly_quota = 2500

    return {
        "total_signals": total_signals,
        "signals_breakdown": signals_breakdown,
        "serper_efficiency": {
            "serper_live_calls": serper_live_calls,
            "postgres_cache_hits": postgres_cache_hits,
            "cache_hit_rate_pct": _pct(postgres_cache_hits, total_serper_lookups),
            "credits_saved": postgres_cache_hits,
            "estimated_credits_remaining": max(0, monthly_quota - serper_live_calls) if serper_configured else 0,
            "monthly_quota": monthly_quota,
            "cached_queries_stored": cached_queries_stored,
            "serper_configured": serper_configured,
        },
    }


def _compute_contacts_waterfall_audit(
    conn: Any,
    c: Any,
    sector: str,
    date_from: str,
    date_to: str,
    total_companies: int,
    country: str = "",
) -> Dict[str, Any]:
    sec_sql, sec_params = _build_sector_clause("l.sector", sector)
    lead_date_sql, lead_date_params = _build_date_clause("l.created_at", date_from, date_to)
    ctry_sql, ctry_params = _build_country_clause("l.country", country)
    lead_where = f"1=1{sec_sql}{lead_date_sql}{ctry_sql}"
    lead_params = tuple(sec_params + lead_date_params + ctry_params)

    dm_rows = _safe_fetchall(
        conn,
        c,
        f"""
        SELECT dm.lead_id, dm.source_name, dm.email_status
        FROM lead_decision_makers dm
        INNER JOIN leads l ON l.id = dm.lead_id
        WHERE {lead_where}
        """,
        lead_params,
    )

    counts: Dict[str, int] = {src: 0 for src in _DM_SOURCE_ORDER}
    leads_by_src: Dict[str, set] = {src: set() for src in _DM_SOURCE_ORDER}
    verified_public_cnt = 0
    pattern_inferred_cnt = 0
    unverified_cnt = 0

    for r in dm_rows:
        src = _classify_dm_source(str(r.get("source_name") or ""))
        counts[src] += 1
        if r.get("lead_id") is not None:
            leads_by_src[src].add(int(r["lead_id"]))

        es = str(r.get("email_status") or "").strip().lower()
        if es == "verified_public":
            verified_public_cnt += 1
        elif es == "pattern_inferred_mx_ok":
            pattern_inferred_cnt += 1
        else:
            unverified_cnt += 1

    total_contacts = len(dm_rows)
    source_breakdown = [
        {
            "source": src,
            "contacts_count": counts[src],
            "leads_covered": len(leads_by_src[src]),
            "pct": _pct(counts[src], total_contacts),
        }
        for src in _DM_SOURCE_ORDER
    ]

    missing_row = _safe_fetchone(
        conn,
        c,
        f"""
        SELECT COUNT(*) AS missing_cnt
        FROM leads l
        WHERE {lead_where}
          AND (
              LOWER(COALESCE(l.contact_name, '')) LIKE ?
              OR TRIM(COALESCE(l.contact_name, '')) = ''
              OR NOT EXISTS (
                  SELECT 1 FROM lead_decision_makers dm
                  WHERE dm.lead_id = l.id AND dm.fit_score >= 40
              )
          )
        """,
        tuple(list(lead_params) + ["%por enriquecer%"]),
    )
    missing_cnt = int(missing_row.get("missing_cnt") or 0)

    return {
        "source_breakdown": source_breakdown,
        "email_quality": {
            "total_contacts": total_contacts,
            "verified_public": {
                "count": verified_public_cnt,
                "pct": _pct(verified_public_cnt, total_contacts),
            },
            "pattern_inferred_mx_ok": {
                "count": pattern_inferred_cnt,
                "pct": _pct(pattern_inferred_cnt, total_contacts),
            },
            "unverified": {
                "count": unverified_cnt,
                "pct": _pct(unverified_cnt, total_contacts),
            },
            "leads_without_technical_dm": {
                "count": missing_cnt,
                "pct": _pct(missing_cnt, total_companies),
            },
        },
    }


_SCI_HEALTH_LOCK = threading.Lock()
_SCI_HEALTH_CACHE: Dict[Tuple[Any, ...], Tuple[float, Dict[str, Any]]] = {}


def _compute_scientific_databases_health(
    conn: Any,
    c: Any,
    sector: str,
    date_from: str,
    date_to: str,
    country: str = "",
) -> Dict[str, Any]:
    cache_key: Optional[Tuple[Any, ...]] = None
    if _is_pg(conn):
        try:
            sig_rows = _safe_fetchall(
                conn,
                c,
                """
                SELECT
                    (SELECT COUNT(*) FROM feasibility_reports) AS fr_cnt,
                    (SELECT COALESCE(MAX(id), 0) FROM feasibility_reports) AS fr_max,
                    (SELECT COUNT(*) FROM feasibility_reports WHERE feasibility_status = 'VIABLE_CANDIDATES') AS fr_via,
                    (SELECT COUNT(*) FROM scientific_cache) AS sc_cnt
                """,
                (),
            )
            if sig_rows:
                sr = sig_rows[0]
                cache_key = (
                    int(sr.get("fr_cnt") or 0),
                    int(sr.get("fr_max") or 0),
                    int(sr.get("fr_via") or 0),
                    int(sr.get("sc_cnt") or 0),
                    _has_epo_credentials(),
                    (sector or "").strip().lower(),
                    (country or "").strip().upper(),
                    (date_from or "").strip(),
                    (date_to or "").strip(),
                )
                with _SCI_HEALTH_LOCK:
                    hit = _SCI_HEALTH_CACHE.get(cache_key)
                    if hit and (time.monotonic() - hit[0]) < 120.0:
                        return copy.deepcopy(hit[1])
        except Exception:
            cache_key = None

    sec_sql, sec_params = _build_sector_clause("l.sector", sector)
    ctry_sql, ctry_params = _build_country_clause("l.country", country)
    fr_date_sql, fr_date_params = _build_date_clause("fr.created_at", date_from, date_to)

    if (sector or "").strip() or (country or "").strip():
        report_rows = _safe_fetchall(
            conn,
            c,
            f"""
            SELECT fr.id, fr.feasibility_status, fr.report_json
            FROM feasibility_reports fr
            INNER JOIN leads l ON l.id = fr.lead_id
            WHERE 1=1{sec_sql}{ctry_sql}{fr_date_sql}
            ORDER BY fr.id ASC
            """,
            tuple(sec_params + ctry_params + fr_date_params),
        )
    else:
        report_rows = _safe_fetchall(
            conn,
            c,
            f"""
            SELECT fr.id, fr.feasibility_status, fr.report_json
            FROM feasibility_reports fr
            WHERE 1=1{fr_date_sql}
            ORDER BY fr.id ASC
            """,
            tuple(fr_date_params),
        )

    cache_date_sql, cache_date_params = _build_date_clause("created_at", date_from, date_to)
    cache_rows = _safe_fetchall(
        conn,
        c,
        f"""
        SELECT source, COUNT(*) AS entries
        FROM scientific_cache
        WHERE 1=1{cache_date_sql}
        GROUP BY source
        """,
        tuple(cache_date_params),
    )
    cache_entries_by_db: Dict[str, int] = {db_id: 0 for db_id, _ in _SCIENTIFIC_DB_SPECS}
    for cr in cache_rows:
        db_id = _match_cache_db_id(str(cr.get("source") or ""))
        if db_id:
            cache_entries_by_db[db_id] += int(cr.get("entries") or 0)

    stats: Dict[str, Dict[str, Any]] = {
        db_id: {
            "id": db_id,
            "name": db_name,
            "queries_count": 0,
            "success_count": 0,
            "rate_limited_count": 0,
            "error_count": 0,
            "total_docs_compounds": 0,
            "latest_status": "",
            "latest_error": "",
        }
        for db_id, db_name in _SCIENTIFIC_DB_SPECS
    }

    total_rag_runs = len(report_rows)
    viable_candidates_count = 0
    unique_dois: set = set()
    unique_ghs_compounds: set = set()
    substrate_sector_blocks_avoided = 0

    for row in report_rows:
        if str(row.get("feasibility_status") or "") == "VIABLE_CANDIDATES":
            viable_candidates_count += 1
        try:
            rep = json.loads(row.get("report_json") or "{}")
        except Exception:
            rep = {}
        if not isinstance(rep, dict):
            continue

        # Bloqueios e regenerações do validador setorial / de substrato
        rej = rep.get("rejected_hypotheses") or []
        if isinstance(rej, list):
            substrate_sector_blocks_avoided += len(rej)
        vc = rep.get("validation_coherence") or {}
        if isinstance(vc, dict) and (vc.get("regenerated") or vc.get("violations")):
            substrate_sector_blocks_avoided += 1

        # DOIs únicos validados
        for ref in (rep.get("doi_references") or []):
            if isinstance(ref, dict):
                doi = str(ref.get("doi") or "").strip().lower()
                if doi and ref.get("doi_verified", True):
                    unique_dois.add(doi)
            elif isinstance(ref, str) and ref.strip():
                unique_dois.add(ref.strip().lower())

        # Compostos químicos analisados com PubChem / GHS
        for cand in (rep.get("candidate_solutions") or []):
            if not isinstance(cand, dict):
                continue
            cf = cand.get("chemical_formulation") or {}
            for comp in (cf.get("active_compounds") or []):
                if not isinstance(comp, dict):
                    continue
                pc = comp.get("pubchem") or {}
                if isinstance(pc, dict) and (pc.get("found") or pc.get("ghs")):
                    key = str(comp.get("scientific_key") or pc.get("name") or comp.get("name") or "").strip().lower()
                    if key:
                        unique_ghs_compounds.add(key)

        # Métricas por base científica a partir de sources_audit
        for sa in (rep.get("sources_audit") or []):
            if not isinstance(sa, dict):
                continue
            src_label = str(sa.get("source") or "")
            db_id = _match_scientific_db_id(src_label)
            if not db_id:
                continue
            st_raw = str(sa.get("status") or "").strip().lower()
            err_msg = str(sa.get("error") or sa.get("message") or "").strip()
            cnt = int(sa.get("count") or 0)

            bucket = stats[db_id]
            bucket["queries_count"] += 1
            if st_raw in ("ok", "configured"):
                bucket["success_count"] += 1
            elif st_raw == "rate_limited" or "429" in err_msg:
                bucket["rate_limited_count"] += 1
            elif st_raw == "awaiting_credentials":
                pass
            else:
                bucket["error_count"] += 1

            # Evitar dupla contagem do Crossref Validador sobre Crossref Search ou incluir ambos com clareza
            if db_id == "crossref" and "validador" in src_label.lower():
                pass
            else:
                bucket["total_docs_compounds"] += cnt

            bucket["latest_status"] = st_raw
            if err_msg:
                bucket["latest_error"] = err_msg

    epo_configured = _has_epo_credentials()
    databases: List[Dict[str, Any]] = []
    for db_id, db_name in _SCIENTIFIC_DB_SPECS:
        b = stats[db_id]
        q_cnt = int(b["queries_count"])
        s_cnt = int(b["success_count"])
        rl_cnt = int(b["rate_limited_count"])
        lat_st = str(b["latest_status"])
        lat_err = str(b["latest_error"])

        if db_id == "epo_ops" and not epo_configured:
            status = "Awaiting Credentials"
            status_reason = lat_err or "A aguardar chaves EPO_OPS_KEY / EPO_OPS_SECRET no .env para pesquisa FTO de patentes EU."
            success_rate = 0.0
        elif q_cnt == 0:
            status = "Ativo"
            status_reason = "API pronta (sem execuções RAG no período filtrado)."
            success_rate = 0.0
        elif lat_st == "rate_limited" or rl_cnt > s_cnt or (lat_st == "error" and "429" in lat_err):
            status = "Rate Limited"
            status_reason = lat_err or f"{rl_cnt}/{q_cnt} consultas limitadas por rate limit."
            success_rate = _pct(s_cnt, q_cnt)
        elif s_cnt == 0 and q_cnt > 0:
            status = "Rate Limited"
            status_reason = lat_err or f"0/{q_cnt} consultas bem-sucedidas no período."
            success_rate = 0.0
        else:
            status = "Ativo"
            status_reason = f"{s_cnt}/{q_cnt} consultas respondidas com sucesso."
            success_rate = _pct(s_cnt, q_cnt)

        databases.append({
            "id": db_id,
            "name": db_name,
            "scope": "GLOBAL (Todos os Países)",
            "status": status,
            "status_reason": status_reason,
            "total_docs_compounds": int(b["total_docs_compounds"]),
            "queries_count": q_cnt,
            "success_count": s_cnt,
            "success_rate_pct": success_rate,
            "cache_entries": cache_entries_by_db[db_id],
        })

    result_payload = {
        "pool_scope": "GLOBAL (Agnóstico ao País)",
        "databases": databases,
        "rag_quality": {
            "total_rag_runs": total_rag_runs,
            "viable_candidates_count": viable_candidates_count,
            "viable_candidates_rate_pct": _pct(viable_candidates_count, total_rag_runs),
            "unique_dois_validated": len(unique_dois),
            "ghs_compounds_analyzed": len(unique_ghs_compounds),
            "substrate_sector_blocks_avoided": substrate_sector_blocks_avoided,
        },
    }
    if cache_key is not None:
        with _SCI_HEALTH_LOCK:
            if len(_SCI_HEALTH_CACHE) > 64:
                _SCI_HEALTH_CACHE.clear()
            _SCI_HEALTH_CACHE[cache_key] = (time.monotonic(), copy.deepcopy(result_payload))
    return result_payload


def get_executive_dashboard_overview(
    sector: str = "",
    date_from: str = "",
    date_to: str = "",
    country: str = "",
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Devolve os 4 módulos executivos do Dashboard Geral diretamente das tabelas SQL
    (PostgreSQL nativo ou fallback SQLite), com suporte a filtros por setor, país (PT/ES) e intervalo de datas.
    """
    try:
        init_scientific_tables(db_path=db_path)
    except Exception:
        pass

    conn = get_db_connection(db_path=db_path)
    c = conn.cursor()
    engine = "postgresql" if _is_pg(conn) else "sqlite"

    sec_rows = _safe_fetchall(
        conn,
        c,
        """
        SELECT DISTINCT COALESCE(NULLIF(TRIM(sector), ''), 'Não Classificado') AS sector
        FROM leads
        ORDER BY sector ASC
        """,
    )
    available_sectors = [str(r["sector"]) for r in sec_rows if r.get("sector")]

    pipeline_overview = _compute_pipeline_overview(conn, c, sector=sector, date_from=date_from, date_to=date_to, country=country)
    lead_sources_audit = _compute_lead_sources_audit(conn, c, sector=sector, date_from=date_from, date_to=date_to, country=country)
    contacts_waterfall_audit = _compute_contacts_waterfall_audit(
        conn,
        c,
        sector=sector,
        date_from=date_from,
        date_to=date_to,
        total_companies=pipeline_overview["total_industrial_companies"],
        country=country,
    )
    scientific_databases_health = _compute_scientific_databases_health(
        conn,
        c,
        sector=sector,
        date_from=date_from,
        date_to=date_to,
        country=country,
    )

    ctry_rows = _safe_fetchall(
        conn,
        c,
        "SELECT DISTINCT COALESCE(NULLIF(TRIM(country), ''), 'PT') AS country FROM leads",
    )
    available_countries_set = {"PT", "ES", "CH"}
    for cr in ctry_rows:
        available_countries_set.add(normalize_iso_country_code(str(cr.get("country") or "PT")))
    available_countries = ["PT", "ES", "CH"] + sorted(c for c in available_countries_set if c not in ("PT", "ES", "CH"))
    normalized_filter_country = normalize_iso_country_code(country) if (country or "").strip() else ""

    conn.close()
    return {
        "engine": engine,
        "filters": {
            "sector": (sector or "").strip(),
            "country": normalized_filter_country,
            "date_from": (date_from or "").strip()[:10],
            "date_to": (date_to or "").strip()[:10],
        },
        "available_sectors": available_sectors,
        "available_countries": available_countries,
        "tax_incentive_rules": TAX_INCENTIVE_RULES,
        "pipeline_overview": pipeline_overview,
        "lead_sources_audit": lead_sources_audit,
        "contacts_waterfall_audit": contacts_waterfall_audit,
        "scientific_databases_health": scientific_databases_health,
    }
