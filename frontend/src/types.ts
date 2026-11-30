export interface OpenInnovationChallenge {
  title: string;
  source_name: string;
  source_url?: string;
  excerpt?: string;
}

export interface Lead {
  id: number;
  company_name: string;
  nif?: string;
  cae?: string;
  cae_description?: string;
  country: string;
  city?: string;
  website?: string;
  size_employees?: string;
  primary_directive: 'PPWR' | 'REACH' | 'ESPR' | 'CSRD';
  regulatory_trigger?: string;
  regulatory_deadline?: string;
  urgency_level: 'Crítica' | 'Alta' | 'Média' | 'Baixa';
  substrate_material?: string;
  technical_challenge?: string;
  target_trl: string;
  estimated_budget: number;
  contact_name?: string;
  contact_role?: string;
  contact_email?: string;
  contact_phone?: string;
  contact_linkedin?: string;
  lead_score: number;
  tipo_dor_lead?: 'Dor Explícita' | 'I&D Ativo / Histórico' | 'Pressão Regulatória' | string;
  is_open_innovation?: boolean;
  open_innovation_challenge?: OpenInnovationChallenge | null;
  status: 'Novo' | 'Qualificado' | 'Em Análise Técnica' | 'RAG Gerado' | 'Reunião Agendada' | 'Perdido';
  notes?: string;
  signal_origin?: string;
  sector?: string;
  feasibility_status?: 'VIABLE_CANDIDATES' | 'VIABLE_CANDIDATES (Solução Cientista)' | 'NO_VIABLE_SOLUTION' | string | null;
  solution_probability?: number | null;
  feasibility_updated_at?: string | null;
  cost_tier?: number | null;
  cost_label?: string | null;
  unit_cost_summary?: string | null;
  testing_cost_summary?: string | null;
  qualification_summary?: string | null;
  active_pillars?: string[];
  problem_summary?: string | null;
  problem_category?: string | null;
  
  // Validação dos Cientistas Seniores (Fase 3 da proposta)
  scientist_approved: number;
  scientist_name?: string;
  scientist_notes?: string;
  
  // CPQ e Proposta (Fase 4 da proposta)
  bench_hours: number;
  technician_hours: number;
  consumables_cost: number;
  proposal_discount: number;
  sifide_rate: number;
  retainer_months?: number;
  retainer_credits?: number;
  big_mac_multiplier?: number;
  first_contact_no_price?: number;
  pais?: string;
  fiscal_framework?: {
    country: string;
    program_name: string;
    rate: number;
    rate_label: string;
    has_local_accreditation: boolean;
    summary: string;
    certification_support: string;
  };
  legal_compliance?: {
    country: string;
    framework: string;
    legal_basis: string;
    b2b_corporate_validated: boolean;
    opt_out_required: boolean;
    opt_out_notice: string;
  };
  proposal_generated: number;
  proposal_pdf_url?: string;
  cost_unit?: string | null;
  sector_name?: string | null;
  project_tracks_count?: number;

  created_at: string;
  updated_at: string;
}

export interface LeadSignal {
  id: number;
  lead_id: number;
  signal_type: string;
  source_name: string;
  title: string;
  excerpt?: string;
  source_url?: string;
  detected_at: string;
}

export interface ScanReport {
  message: string;
  added: number;
  signals_attached: number;
  rejected_no_problem?: number;
  raw_signals_scanned: number;
  new_companies: Array<{
    company_name: string;
    sector: string;
    signal_origin: string;
    city: string;
  }>;
  agency_market_signals?: Array<{
    source_name?: string;
    title: string;
    sector_hint?: string;
    city?: string;
    excerpt?: string;
    source_url?: string;
  }>;
  sources_audit: SourceAuditItem[];
}

export interface AnalysisProgress {
  running: boolean;
  total_leads: number;
  analyzed_leads: number;
  pending_leads: number;
  current_company?: string | null;
}

export interface DecisionMakerCandidate {
  id?: number;
  lead_id?: number;
  full_name: string;
  role: string;
  department: string;
  fit_score: number;
  email: string;
  email_status: 'verified_public' | 'pattern_inferred_mx_ok' | 'company_general' | 'unverified' | string;
  phone: string;
  linkedin_url: string;
  source_name: string;
  source_url: string;
  evidence_snippet: string;
  is_primary?: number;
}

export interface EnrichmentSourceTrace {
  source: string;
  status: string;
  domain?: string;
  count?: number;
  emails_found?: number;
  phones_found?: number;
  mx_hosts?: string[];
  ms?: number;
}

export interface EnrichmentRun {
  id: number;
  lead_id: number;
  status: string;
  discovered_domain?: string;
  mx_valid: number;
  email_pattern?: string;
  general_email?: string;
  general_phone?: string;
  company_linkedin?: string;
  sources_trace: EnrichmentSourceTrace[];
  candidates_count: number;
  executed_at: string;
}

export interface LeadEnrichmentDetails {
  lead_id: number;
  candidates: DecisionMakerCandidate[];
  last_run: EnrichmentRun | null;
}

export interface EnrichmentProgress {
  running: boolean;
  total_leads: number;
  with_decision_maker: number;
  pending_waterfall: number;
  current_company?: string | null;
}

export interface OpportunityDiagnosis {
  has_eu_prr_consortium: boolean;
  detected_consortia: string[];
  status_note: string;
  chemical_bottleneck: string;
  why_science351_pillars: Array<{
    title: string;
    detail: string;
  }>;
  narrative: string;
}

export interface QualificationDossier {
  lead_id: number;
  company_name: string;
  signal_origin: string;
  has_explicit_problem?: boolean;
  problem_category?: string;
  problem_summary?: string;
  primary_story: string;
  opportunity_diagnosis?: OpportunityDiagnosis;
  active_pillars: string[];
  newly_attached_signals?: number;
  pillars: {
    regulatory_typology: {
      active: boolean;
      was_primary_creation_reason: boolean;
      directive: string;
      deadline: string;
      cae: string;
      cae_description: string;
      size_employees: string;
      summary: string;
      explanation: string;
    };
    media_news: {
      found: boolean;
      count: number;
      was_primary_creation_reason: boolean;
      summary: string;
      items: LeadSignal[];
    };
    job_postings: {
      found: boolean;
      count: number;
      was_primary_creation_reason: boolean;
      summary: string;
      items: LeadSignal[];
    };
    esg_and_rd: {
      found: boolean;
      esg_count: number;
      rd_count: number;
      was_primary_creation_reason: boolean;
      summary: string;
      esg_items: LeadSignal[];
      rd_items: LeadSignal[];
    };
  };
}

export interface LeadStats {
  total_leads: number;
  by_status: Record<string, number>;
  by_directive: Record<string, number>;
  by_urgency: Record<string, number>;
  by_country?: Record<string, number>;
  by_signal_source?: Array<{ source: string; leads_count: number }>;
  viable_leads_count?: number;
  no_solution_leads_count?: number;
  ideas_count?: number;
  total_pipeline_value: number;
  approved_by_scientists: number;
  proposals_ready: number;
  open_innovation_count?: number;
}

export interface PubChemGHS {
  signal?: string;
  h_codes?: string[];
  severe_cmr?: boolean;
  high_tox_env?: boolean;
  hazards?: string[];
}

export interface PubChemInfo {
  found: boolean;
  name: string;
  cid?: number | null;
  sid?: number | null;
  formula?: string;
  molecular_weight?: string;
  smiles?: string;
  iupac_name?: string;
  xlogp?: number | null;
  tpsa?: number | null;
  ghs?: PubChemGHS;
  url: string;
}

export interface ActiveCompound {
  name: string;
  scientific_key: string;
  role: string;
  pubchem?: PubChemInfo | null;
}

export interface MechanicalTest {
  standard: string;
  name: string;
  purpose: string;
}

export interface SupportingReference {
  title: string;
  doi: string;
  url?: string;
  year: number;
  venue?: string;
  source?: string;
  citations?: number;
  peer_reviewed?: boolean;
  doi_verified?: boolean;
  domain_tag?: string;
}

export interface ScoreBreakdown {
  literature_consensus: number;
  chemical_thermodynamic_fit: number;
  mechanical_process_viability: number;
  regulatory_safety_clearance: number;
  trl_lab_readiness: number;
}

export interface ValidationRegime {
  id: string;
  requires_mechanics: boolean;
  section_title: string;
  signals_label: string;
  breakdown_label: string;
  breakdown_weight_pct: string;
  mechanics_note?: string;
  sector_key?: string;
  sector_number?: number;
  sector_name?: string;
  cae?: string;
  domain?: string;
  cost_unit?: string;
  cost_unit_short?: string;
  mandatory_tests?: MechanicalTest[];
  mandatory_test_names?: string[];
  regime_version?: string;
}

export interface SectorRegimeInfo {
  sector_key: string;
  sector_name: string;
  cost_unit: string;
  requires_mechanics: boolean;
  mandatory_tests: MechanicalTest[];
  cae?: string;
  sector_number?: number;
  cost_unit_short?: string;
  regime_version?: string;
}

export interface ValidationCoherence {
  valid: boolean;
  violations: string[];
}

export type ProjectTrackId = 'A' | 'B';
export type ProjectTrackSelection = 'A' | 'B' | 'ALL';

export interface ProjectTrack {
  track_id: ProjectTrackId;
  track_label: string;
  pain_title: string;
  pain_source: string;
  technical_approach: string;
  recommended_candidate: string;
  mandatory_tests: string[];
  deliverables: string[];
  bench_hours: number;
  technician_hours: number;
  consumables_cost: number;
  estimated_price: number;
  net_cost_sifide: number;
  net_cost_after_tax_credit?: number;
  tax_credit_rate?: number;
  tax_credit_program?: string;
  cost_unit: string;
}

export interface SelectedTrackSummary {
  track_id: ProjectTrackId;
  track_label: string;
  pain_title: string;
  estimated_price: number;
  net_cost_sifide: number;
  net_cost_after_tax_credit?: number;
  tax_credit_rate?: number;
  tax_credit_program?: string;
  cost_unit: string;
}

export interface ScientificRationale {
  why_this_mixture: string;
  why_these_tests: string;
}

export interface DiagnosticExplanation {
  why_no_mixture_viable: string;
  why_diagnostic_tests_suggested: string;
  diagnostic_tests: MechanicalTest[];
  evaluated_compounds?: string[];
}

export interface ComponentCostItem {
  name: string;
  scientific_key: string;
  role_class: string;
  raw_eur_kg_range?: [number, number] | null;
  typical_dosage_pct: [number, number];
  unit_contribution_eur?: [number, number] | null;
  price_tier: number;
  pricing_confidence: string;
}

export interface TestCostItem {
  standard: string;
  name: string;
  category: 'mechanical' | 'barrier_surface' | 'analytical_bio';
  eur_low: number;
  eur_high: number;
  cost_basis: string;
}

export interface CostEvaluation {
  overall_cost_tier: number;
  overall_cost_label: string;
  decision_note: string;
  unit_cost: {
    exact_cost_available: boolean;
    unit_label: string;
    unit_short: string;
    estimated_range_eur?: [number, number] | null;
    display_text: string;
    components_tier: number;
    methodology_note: string;
  };
  components_breakdown: ComponentCostItem[];
  testing_cost: {
    has_mechanical_tests: boolean;
    mechanical_tests_count: number;
    mechanical_range_eur: [number, number];
    other_validation_count: number;
    other_validation_range_eur: [number, number];
    total_campaign_range_eur: [number, number];
    testing_tier: number;
    mechanical_note: string;
    test_items: TestCostItem[];
  };
}

export interface CandidateSolution {
  id: string;
  title: string;
  origin: string;
  solution_probability: number;
  validation_regime?: ValidationRegime;
  score_breakdown: ScoreBreakdown;
  cost_evaluation?: CostEvaluation;
  chemical_formulation: {
    summary: string;
    active_compounds: ActiveCompound[];
  };
  mechanical_synergy: {
    process_rationale: string;
    literature_mechanical_signals: string[];
    recommended_astm_iso_tests: MechanicalTest[];
  };
  scientific_rationale?: ScientificRationale;
  quantitative_evidence?: string[];
  risks_and_constraints: string[];
  supporting_references: SupportingReference[];
}

export interface SourceAuditItem {
  source: string;
  status: string;
  count: number;
  cache_hit?: boolean;
  verified_dois?: number;
  rejected_dois?: number;
  message?: string;
  error?: string;
}

export interface RejectedHypothesis {
  candidate_title: string;
  reason: string;
}

export interface PatentFtoItem {
  publication_number: string;
  family_id: string;
  title: string;
  applicant: string;
  priority_date: string;
  expected_expiration_date: string;
  legal_status: string;
  jurisdictions: string[];
  target_country: string;
  protected_in_target_country: boolean;
  fto_classification: string;
  fto_code: 'FREE_TO_OPERATE' | 'ACTIVE_PATENT_RISK' | 'CLIENT_OR_PARTNER' | string;
  fto_rationale: string;
  recommended_action: string;
  source: string;
  url: string;
}

export interface PatentFtoAssessment {
  overall_fto_status: string;
  target_country: string;
  patents_analyzed_count: number;
  via_livre_count: number;
  active_risk_count: number;
  client_partner_count: number;
  direct_copying_prohibited: boolean;
  patents: PatentFtoItem[];
  design_around_required: boolean;
  design_around_recommendations: Array<{
    strategy: string;
    rationale: string;
    ip_outcome: string;
  }>;
  legal_disclaimer: string;
}

export interface FeasibilityReport {
  company: string;
  country?: string;
  fiscal_framework?: {
    country: string;
    program_name: string;
    rate: number;
    rate_label: string;
    has_local_accreditation: boolean;
    summary: string;
    certification_support: string;
  };
  directive: string;
  substrate: string;
  challenge: string;
  open_innovation_context?: (OpenInnovationChallenge & { active?: boolean; signal_type?: string }) | null;
  domain_detected?: string;
  validation_regime?: ValidationRegime;
  sector_regime?: SectorRegimeInfo;
  cost_unit?: string;
  validation_coherence?: ValidationCoherence;
  project_tracks?: ProjectTrack[];
  feasibility_status: 'VIABLE_CANDIDATES' | 'NO_VIABLE_SOLUTION';
  synthesis_mode?: string;
  top_solution_probability?: number;
  top_cost_tier?: number | null;
  top_cost_label?: string | null;
  top_unit_cost_summary?: string | null;
  executive_summary?: string;
  no_solution_reason?: string;
  candidate_solutions?: CandidateSolution[];
  rejected_hypotheses?: RejectedHypothesis[];
  gap_analysis?: string[];
  diagnostic_explanation?: DiagnosticExplanation;
  quantitative_evidence?: string[];
  sources_audit?: SourceAuditItem[];
  doi_references: SupportingReference[];
  suggested_rtc_route: string;
  discovery_questions: string[];
  patent_fto_assessment?: PatentFtoAssessment;
  fto_legal_disclaimer?: string;
}

export type RAGSimulationBrief = FeasibilityReport;

export interface CPQCalculationResult {
  bench_hours: number;
  bench_rate: number;
  bench_total: number;
  technician_hours: number;
  technician_rate: number;
  technician_total: number;
  consumables_cost: number;
  total_proposal_price: number;
  sifide_rate: string;
  sifide_tax_credit: number;
  net_cost_for_client: number;
  pdf_filename: string;
  selected_tracks?: string;
  selected_track_ids?: ProjectTrackId[];
  selected_tracks_summary?: SelectedTrackSummary[];
  cost_unit?: string;
  country?: string;
  pricing_model?: string;
  duration_months?: number;
  duration_label?: string;
  monthly_credits_capacity?: number;
  total_credits_capacity?: number;
  credits_used_total?: number;
  credits_breakdown?: {
    bench_credits: number;
    technician_credits: number;
    consumables_credits: number;
  };
  credits_utilization_pct?: number;
  base_monthly_eur_pt?: number;
  big_mac_multiplier?: number;
  monthly_retainer_eur?: number;
  first_contact_no_price?: boolean;
  price_visible_to_client?: boolean;
  fiscal_framework?: Lead['fiscal_framework'];
  legal_compliance?: Lead['legal_compliance'];
  client_export_summary?: string;
  proposal_language?: 'PT' | 'ES' | 'EN';
  proposal_language_label?: string;
  multilingual_proposal?: {
    proposal_language: 'PT' | 'ES' | 'EN';
    proposal_language_label: string;
    translation_mode: string;
    proposal_mode?: 'open_innovation_response' | 'standard_outreach' | string;
    is_open_innovation?: boolean;
    subject_line?: string;
    direct_contact_unlocked?: boolean;
    first_contact_no_price: boolean;
    commercial_outreach_narrative: string;
    executive_summary: string;
    proposed_formulations: Array<{ title: string; summary: string; compounds: string[] }>;
    suggested_lab_tests: Array<{ standard: string; name: string; objective: string }>;
    discovery_questions: string[];
    retainer_summary: string;
    fiscal_framework_text: string;
    legal_compliance_localized: { framework: string; legal_basis: string; opt_out_notice: string };
    proposal_document_text: string;
  };
}

export interface DashboardSectorDistributionItem {
  sector: string;
  leads_count: number;
  pct: number;
  tier_1_count: number;
  pipeline_value_eur: number;
}

export interface DashboardFunnelStep {
  stage: string;
  leads_count: number;
  cumulative_count: number;
  pct: number;
}

export interface DashboardTaxCreditBreakdownItem {
  country: string;
  label: string;
  rate: number;
  pipeline_value_eur: number;
  estimated_credit_eur: number;
}

export interface DashboardPipelineOverview {
  active_country?: string;
  total_industrial_companies: number;
  qualified_leads: {
    total: number;
    tier_1: number;
    tier_2: number;
  };
  analyzed_leads_count: number;
  viable_leads_count: number;
  scientific_viability_rate: number;
  estimated_pipeline_value: number;
  estimated_tax_credit?: number;
  potential_sifide_credit: number;
  tax_credit_regime_label?: string;
  tax_credit_rate?: number;
  tax_credit_breakdown?: DashboardTaxCreditBreakdownItem[];
  sector_distribution: DashboardSectorDistributionItem[];
  status_funnel: DashboardFunnelStep[];
}

export interface DashboardLeadSourceBreakdownItem {
  source: string;
  leads_count: number;
  signals_count: number;
  pct: number;
}

export interface DashboardSerperEfficiency {
  serper_live_calls: number;
  postgres_cache_hits: number;
  cache_hit_rate_pct: number;
  credits_saved: number;
  estimated_credits_remaining: number;
  monthly_quota: number;
  cached_queries_stored: number;
  serper_configured: boolean;
}

export interface DashboardLeadSourcesAudit {
  total_signals: number;
  signals_breakdown: DashboardLeadSourceBreakdownItem[];
  serper_efficiency: DashboardSerperEfficiency;
}

export interface DashboardContactSourceItem {
  source: string;
  contacts_count: number;
  leads_covered: number;
  pct: number;
}

export interface DashboardCountPct {
  count: number;
  pct: number;
}

export interface DashboardEmailQuality {
  total_contacts: number;
  verified_public: DashboardCountPct;
  pattern_inferred_mx_ok: DashboardCountPct;
  unverified: DashboardCountPct;
  leads_without_technical_dm: DashboardCountPct;
}

export interface DashboardContactsWaterfallAudit {
  source_breakdown: DashboardContactSourceItem[];
  email_quality: DashboardEmailQuality;
}

export interface DashboardScientificDatabaseItem {
  id: string;
  name: string;
  status: 'Ativo' | 'Rate Limited' | 'Awaiting Credentials' | string;
  status_reason?: string;
  total_docs_compounds: number;
  queries_count: number;
  success_count: number;
  success_rate_pct: number;
  cache_entries: number;
}

export interface DashboardRagQuality {
  total_rag_runs: number;
  viable_candidates_count: number;
  viable_candidates_rate_pct: number;
  unique_dois_validated: number;
  ghs_compounds_analyzed: number;
  substrate_sector_blocks_avoided: number;
}

export interface DashboardScientificDatabasesHealth {
  databases: DashboardScientificDatabaseItem[];
  rag_quality: DashboardRagQuality;
}

export interface ExecutiveDashboardOverview {
  engine: string;
  available_sectors: string[];
  available_countries?: string[];
  filters?: {
    sector?: string;
    country?: string;
    pais?: string;
    date_from?: string;
    date_to?: string;
  };
  pipeline_overview: DashboardPipelineOverview;
  lead_sources_audit: DashboardLeadSourcesAudit;
  contacts_waterfall_audit: DashboardContactsWaterfallAudit;
  scientific_databases_health: DashboardScientificDatabasesHealth;
}
