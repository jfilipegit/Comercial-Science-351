"""Motor de Prospeção Multi-Sinal & Enriquecimento Waterfall de Decisores (Science 351)."""
from .scanner import requalify_database_by_problem_evidence, run_portuguese_signal_scan
from .problem_detector import evaluate_problem_evidence
from .enrichment import (
    enrich_lead_decision_makers,
    get_lead_enrichment_details,
    init_enrichment_tables,
    select_primary_decision_maker,
)
from .esg_reports import (
    APIPPlasticsPTConnector,
    BCSDPortugalESGConnector,
    COTECInovacaoPTConnector,
    PactoPlasticosAndEsgNewsConnector,
    discover_company_esg_and_management_reports,
    extract_pdf_text_from_url,
)
from .justification import (
    build_lead_qualification_dossier,
    ensure_benchmark_origin_signal,
    refresh_lead_origin_evidence,
)
from .classifier import (
    build_real_product_technical_challenge,
    compute_two_tier_lead_score,
)
from .exporter import export_leads_xlsx_bytes
from .seed_importer import (
    DEFAULT_SEED_CSV,
    build_surgical_serper_queries,
    enrich_and_synthesize_seed_account,
    enrich_seed_company_public_signals,
    fetch_website_product_description,
    get_seed_enrichment_progress,
    ingest_seed_100_pt,
    ingest_seed_and_official_lists_pt,
    purge_false_and_mismatched_leads,
    start_seed_enrichment_worker,
)

try:
    from .official_lists import harvest_all_official_pt_industrial_lists
except ImportError:
    harvest_all_official_pt_industrial_lists = None

__all__ = [
    "run_portuguese_signal_scan",
    "requalify_database_by_problem_evidence",
    "evaluate_problem_evidence",
    "enrich_lead_decision_makers",
    "get_lead_enrichment_details",
    "init_enrichment_tables",
    "select_primary_decision_maker",
    "build_lead_qualification_dossier",
    "ensure_benchmark_origin_signal",
    "refresh_lead_origin_evidence",
    "export_leads_xlsx_bytes",
    "DEFAULT_SEED_CSV",
    "ingest_seed_100_pt",
    "ingest_seed_and_official_lists_pt",
    "purge_false_and_mismatched_leads",
    "build_surgical_serper_queries",
    "fetch_website_product_description",
    "enrich_seed_company_public_signals",
    "enrich_and_synthesize_seed_account",
    "get_seed_enrichment_progress",
    "start_seed_enrichment_worker",
    "build_real_product_technical_challenge",
    "compute_two_tier_lead_score",
    "harvest_all_official_pt_industrial_lists",
    "BCSDPortugalESGConnector",
    "APIPPlasticsPTConnector",
    "COTECInovacaoPTConnector",
    "PactoPlasticosAndEsgNewsConnector",
    "discover_company_esg_and_management_reports",
    "extract_pdf_text_from_url",
]
