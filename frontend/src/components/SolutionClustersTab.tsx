import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Coins,
  Download,
  ExternalLink,
  FileText,
  Filter,
  FlaskConical,
  Globe2,
  Layers,
  Loader2,
  Lock,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
import { TAX_INCENTIVE_RULES } from '../config/taxIncentiveRules';

const API_BASE = 'http://127.0.0.1:8000';

interface ClusterSummaryItem {
  id: number;
  cluster_code: string;
  cluster_name: string;
  tech_family: string;
  target_substrate: string;
  regulatory_trigger: string;
  target_trl: string;
  retainer_tier: string;
  common_solution_summary: string;
  base_formulation: {
    title?: string;
    active_compounds?: string[];
    summary?: string;
  };
  standard_lab_tests: Array<{ standard?: string; name?: string; test_name?: string; purpose?: string }>;
  anchor_lead_id: number | null;
  anchor_company_name: string;
  anchor_validated: boolean;
  anchor_scientist_name: string;
  anchor_scientist_notes: string;
  anchor_validated_at: string;
  member_count: number;
  open_innovation_count?: number;
  avg_similarity_pct: number;
  total_pipeline_value: number;
  total_tax_credit_value: number;
  countries: Record<string, number>;
  pgvector_enabled: boolean;
}

interface ClusterMemberItem {
  id: number;
  item_type: string;
  lead_id: number | null;
  idea_id: number | null;
  company_name: string;
  country: string;
  city: string;
  website: string;
  sector: string;
  solution_title: string;
  estimated_budget: number;
  similarity_pct: number;
  is_anchor: boolean;
  is_open_innovation?: boolean;
  open_innovation_challenge?: {
    title: string;
    source_name: string;
    source_url?: string;
    excerpt?: string;
  } | null;
  scientist_validated: boolean;
  proposal_generated: boolean;
  contact_name: string;
  contact_email: string;
  lead_score: number;
  tipo_dor_lead?: string;
  default_proposal_language: 'PT' | 'ES' | 'EN';
  fiscal_regime: string;
  fiscal_rate: number;
  eprivacy: {
    country: string;
    cold_email_allowed: boolean;
    open_innovation_direct_unlocked?: boolean;
    channel_status: string;
    recommended_channel: string;
    legal_framework: string;
    warning?: string;
  };
}

interface ClusterDetail extends ClusterSummaryItem {
  is_hybrid_cluster?: boolean;
  members: ClusterMemberItem[];
}

interface BatchProposalResult {
  status: string;
  cluster_code: string;
  cluster_name: string;
  generated_count: number;
  open_innovation_proposals_count?: number;
  standard_proposals_count?: number;
  hybrid_mode?: boolean;
  first_contact_no_price: boolean;
  cold_email_blocked_count: number;
  proposals: Array<{
    lead_id: number;
    company_name: string;
    country: string;
    proposal_language: string;
    proposal_mode?: string;
    is_open_innovation?: boolean;
    subject_line?: string;
    direct_contact_unlocked?: boolean;
    fiscal_regime: string;
    eprivacy: {
      cold_email_allowed: boolean;
      open_innovation_direct_unlocked?: boolean;
      channel_status: string;
      recommended_channel: string;
      warning?: string;
    };
    outreach_narrative: string;
    fiscal_framework_text: string;
  }>;
}

interface SolutionClustersTabProps {
  onOpenLeadById: (leadId: number) => void;
  onRefreshGlobal: () => void;
}

const fmtEur = (v: number | undefined | null) =>
  `€${(Number.isFinite(Number(v)) ? Number(v) : 0).toLocaleString('pt-PT', { maximumFractionDigits: 0 })}`;

export const SolutionClustersTab: React.FC<SolutionClustersTabProps> = ({
  onOpenLeadById,
  onRefreshGlobal,
}) => {
  const [clusters, setClusters] = useState<ClusterSummaryItem[]>([]);
  const [summary, setSummary] = useState({
    total_clusters: 0,
    total_companies: 0,
    total_pipeline_value: 0,
    total_tax_credit_value: 0,
    validated_clusters: 0,
  });
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [detail, setDetail] = useState<ClusterDetail | null>(null);

  const [countryFilter, setCountryFilter] = useState('');
  const [validationFilter, setValidationFilter] = useState('');
  const [loading, setLoading] = useState(true);
  const [rebuilding, setRebuilding] = useState(false);

  const [selectedLeadIds, setSelectedLeadIds] = useState<number[]>([]);
  const [scientistName, setScientistName] = useState('Dra. Ana Silva (I&D Science 351)');
  const [scientistNotes, setScientistNotes] = useState('');
  const [validatingBatch, setValidatingBatch] = useState(false);
  const [generatingBatch, setGeneratingBatch] = useState(false);

  const [feedback, setFeedback] = useState<string | null>(null);
  const [batchProposals, setBatchProposals] = useState<BatchProposalResult | null>(null);
  const [visibleMembersLimit, setVisibleMembersLimit] = useState<number>(60);
  const [painMaturityFilter, setPainMaturityFilter] = useState<'' | 'Dor Explícita' | 'I&D Ativo / Histórico' | 'Pressão Regulatória' | 'OPEN_INNOVATION'>('');

  useEffect(() => {
    setVisibleMembersLimit(60);
    setPainMaturityFilter('');
  }, [selectedId]);

  useEffect(() => {
    const total = detail?.members?.length ?? 0;
    if (visibleMembersLimit >= total) return;
    const onScroll = () => {
      const scrollBottom = window.innerHeight + window.scrollY;
      const docHeight = document.documentElement.scrollHeight;
      if (docHeight - scrollBottom < 450) {
        setVisibleMembersLimit((prev) => Math.min(total, prev + 80));
      }
    };
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, [detail?.members?.length, visibleMembersLimit]);

  const fetchClusters = useCallback(async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams();
      if (countryFilter) params.append('country', countryFilter);
      if (validationFilter) params.append('validation_status', validationFilter);
      const res = await fetch(`${API_BASE}/api/clusters?${params.toString()}`);
      const json = await res.json();
      const list: ClusterSummaryItem[] = json.clusters || [];
      setClusters(list);
      if (json.summary) setSummary(json.summary);
      setSelectedId((prev) => {
        if (prev && list.some((c) => c.id === prev)) return prev;
        return list.length > 0 ? list[0].id : null;
      });
    } catch (e) {
      console.error(e);
    } finally {
      setLoading(false);
    }
  }, [countryFilter, validationFilter]);

  const fetchDetail = useCallback(async () => {
    if (!selectedId) {
      setDetail(null);
      return;
    }
    try {
      const params = new URLSearchParams();
      if (countryFilter) params.append('country', countryFilter);
      if (validationFilter) params.append('validation_status', validationFilter);
      const res = await fetch(`${API_BASE}/api/clusters/${selectedId}?${params.toString()}`);
      if (!res.ok) return;
      const json: ClusterDetail = await res.json();
      setDetail(json);
      const leadIds = (json.members || [])
        .map((m) => m.lead_id)
        .filter((x): x is number => typeof x === 'number');
      setSelectedLeadIds(leadIds.slice(0, 25));
      setBatchProposals(null);
    } catch (e) {
      console.error(e);
    }
  }, [selectedId, countryFilter, validationFilter]);

  useEffect(() => {
    fetchClusters();
  }, [fetchClusters]);

  useEffect(() => {
    fetchDetail();
  }, [fetchDetail]);

  const availableCountries = useMemo(() => {
    const set = new Set<string>(['PT', 'ES', 'CH']);
    clusters.forEach((c) => Object.keys(c.countries || {}).forEach((k) => set.add(k)));
    return Array.from(set);
  }, [clusters]);

  const handleRebuild = async () => {
    setRebuilding(true);
    setFeedback(null);
    try {
      const res = await fetch(`${API_BASE}/api/clusters/rebuild`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ similarity_threshold: 80.0 }),
      });
      const json = await res.json();
      setFeedback(
        `Clusters recalculados (limiar ≥ 80%): ${json.clusters_created} clusters criados para ${json.total_correlated_items} soluções correlacionadas.`
      );
      await fetchClusters();
    } finally {
      setRebuilding(false);
    }
  };

  const handleValidateBatch = async () => {
    if (!detail) return;
    setValidatingBatch(true);
    setFeedback(null);
    try {
      const res = await fetch(`${API_BASE}/api/clusters/${detail.id}/validate-batch`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          scientist_name: scientistName,
          scientist_notes:
            scientistNotes ||
            `Rota técnica da Lead-Âncora (${detail.anchor_company_name}) validada em lote no cluster ${detail.cluster_code}.`,
          lead_ids: selectedLeadIds,
        }),
      });
      const json = await res.json();
      setFeedback(
        `Validação científica aplicada em lote a ${json.validated_leads_count} empresas do cluster ${detail.cluster_code}.`
      );
      await fetchClusters();
      await fetchDetail();
      onRefreshGlobal();
    } finally {
      setValidatingBatch(false);
    }
  };

  const handleGenerateProposalsBatch = async () => {
    if (!detail || selectedLeadIds.length === 0) return;
    setGeneratingBatch(true);
    setFeedback(null);
    try {
      const res = await fetch(`${API_BASE}/api/clusters/${detail.id}/generate-proposals-batch`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          lead_ids: selectedLeadIds,
          first_contact_no_price: true,
          duration_months: 3,
        }),
      });
      const json: BatchProposalResult = await res.json();
      setBatchProposals(json);
      setFeedback(
        `${json.generated_count} propostas de 1.º contacto (sem preço, idioma e incentivo fiscal local adaptados) geradas em lote.${
          (json.open_innovation_proposals_count || 0) > 0
            ? ` Modo Híbrido: ${json.open_innovation_proposals_count} em Resposta a Desafio de Inovação Aberta + ${json.standard_proposals_count ?? 0} padrão.`
            : ''
        }${
          json.cold_email_blocked_count > 0
            ? ` Atenção: ${json.cold_email_blocked_count} empresas sem desafio aberto em países com bloqueio de cold email (CH/DE/DK — opt-in obrigatório).`
            : ''
        }`
      );
      await fetchDetail();
      onRefreshGlobal();
    } finally {
      setGeneratingBatch(false);
    }
  };

  const toggleLeadSelection = (lid: number) => {
    setSelectedLeadIds((prev) =>
      prev.includes(lid) ? prev.filter((x) => x !== lid) : [...prev, lid]
    );
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
      {/* Cabeçalho & Filtros */}
      <section
        style={{
          backgroundColor: '#FFFFFF',
          borderRadius: '2px',
          border: '1px solid #E4E4E4',
          borderTop: '3px solid #1724A9',
          padding: '1rem 1.25rem',
          display: 'flex',
          flexWrap: 'wrap',
          justifyContent: 'space-between',
          alignItems: 'center',
          gap: '1rem',
        }}
      >
        <div>
          <h2 style={{ margin: 0, fontSize: '1.02rem', fontWeight: 700, color: '#031B4E', textTransform: 'uppercase', letterSpacing: '0.04em', display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
            <Layers size={18} color="#1724A9" />
            Clusters por Solução (Solution Clustering ≥ 80%)
          </h2>
          <p style={{ margin: '0.2rem 0 0', fontSize: '0.76rem', color: '#656565' }}>
            Correlação vetorial multi-país agnóstica ao idioma e preço (base 160 créd./mês) com validação científica e geração de propostas em lote.
          </p>
        </div>

        <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '0.55rem' }}>
          <Filter size={14} color="#656565" />
          <select
            aria-label="Filtrar clusters por país"
            className="crm-filter-control"
            value={countryFilter}
            onChange={(e) => setCountryFilter(e.target.value)}
            style={{ minWidth: '145px' }}
          >
            <option value="">Todos os Países</option>
            {availableCountries.map((c) => (
              <option key={c} value={c}>
                {TAX_INCENTIVE_RULES[c]?.countryName ? `${TAX_INCENTIVE_RULES[c].countryName} (${c})` : c}
              </option>
            ))}
          </select>

          <select
            aria-label="Filtrar por estado de validação"
            className="crm-filter-control"
            value={validationFilter}
            onChange={(e) => setValidationFilter(e.target.value)}
            style={{ minWidth: '175px' }}
          >
            <option value="">Todos os Estados</option>
            <option value="validated">Validados por Cientista</option>
            <option value="pending">Pendentes de Validação</option>
          </select>

          <button
            type="button"
            onClick={handleRebuild}
            disabled={rebuilding}
            style={{
              backgroundColor: '#1724A9',
              color: '#FFFFFF',
              border: 'none',
              borderRadius: '2px',
              padding: '0 0.9rem',
              height: '36px',
              fontSize: '0.73rem',
              fontWeight: 700,
              textTransform: 'uppercase',
              letterSpacing: '0.05em',
              display: 'inline-flex',
              alignItems: 'center',
              gap: '0.4rem',
              cursor: rebuilding ? 'wait' : 'pointer',
            }}
          >
            {rebuilding ? <Loader2 size={14} className="spin" /> : <RefreshCw size={14} />}
            Recalcular Clusters (≥ 80%)
          </button>
        </div>
      </section>

      {/* KPIs Executivos dos Clusters */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '0.9rem' }}>
        <div style={{ backgroundColor: '#FFFFFF', padding: '1rem 1.15rem', borderRadius: '2px', border: '1px solid #E4E4E4', borderTop: '3px solid #1724A9' }}>
          <div className="s351-eyebrow" style={{ fontSize: '0.68rem', color: '#656565' }}>Clusters Ativos</div>
          <div style={{ fontSize: '1.55rem', fontWeight: 700, color: '#031B4E', marginTop: '0.2rem', fontFamily: "'Ubuntu', sans-serif" }}>{summary.total_clusters}</div>
          <div style={{ fontSize: '0.7rem', color: '#1724A9', fontWeight: 600 }}>{summary.validated_clusters} validados por cientistas</div>
        </div>
        <div style={{ backgroundColor: '#FFFFFF', padding: '1rem 1.15rem', borderRadius: '2px', border: '1px solid #E4E4E4', borderTop: '3px solid #031B4E' }}>
          <div className="s351-eyebrow" style={{ fontSize: '0.68rem', color: '#656565' }}>Empresas Correlacionadas</div>
          <div style={{ fontSize: '1.55rem', fontWeight: 700, color: '#031B4E', marginTop: '0.2rem', fontFamily: "'Ubuntu', sans-serif" }}>{summary.total_companies.toLocaleString('pt-PT')}</div>
          <div style={{ fontSize: '0.7rem', color: '#656565' }}>Áreas 1, 2 e 3 agrupadas (≥ 80%)</div>
        </div>
        <div style={{ backgroundColor: '#FFFFFF', padding: '1rem 1.15rem', borderRadius: '2px', border: '1px solid #E4E4E4', borderTop: '3px solid #3368C6' }}>
          <div className="s351-eyebrow" style={{ fontSize: '0.68rem', color: '#656565' }}>Valor Agregado de Avenças</div>
          <div style={{ fontSize: '1.55rem', fontWeight: 700, color: '#1724A9', marginTop: '0.2rem', fontFamily: "'Ubuntu', sans-serif" }}>{fmtEur(summary.total_pipeline_value)}</div>
          <div style={{ fontSize: '0.7rem', color: '#656565' }}>Orçamentação bruta consolidada</div>
        </div>
        <div style={{ backgroundColor: '#031B4E', padding: '1rem 1.15rem', borderRadius: '2px', border: '1px solid #031B4E', borderTop: '3px solid #3368C6' }}>
          <div className="s351-eyebrow" style={{ fontSize: '0.68rem', color: '#C5CDE0' }}>Crédito Fiscal Consolidado</div>
          <div style={{ fontSize: '1.55rem', fontWeight: 700, color: '#FFFFFF', marginTop: '0.2rem', fontFamily: "'Ubuntu', sans-serif" }}>{fmtEur(summary.total_tax_credit_value)}</div>
          <div style={{ fontSize: '0.7rem', color: '#93B4F5' }}>Incentivos I&D multi-país aplicados</div>
        </div>
      </div>

      {feedback && (
        <div
          style={{
            backgroundColor: '#EEF2FF',
            border: '1px solid #C7D2FE',
            borderLeft: '4px solid #1724A9',
            borderRadius: '2px',
            padding: '0.75rem 1rem',
            color: '#031B4E',
            fontSize: '0.82rem',
            fontWeight: 600,
            display: 'flex',
            alignItems: 'center',
            gap: '0.5rem',
          }}
        >
          <CheckCircle2 size={16} color="#1724A9" />
          {feedback}
        </div>
      )}

      {/* Master-Detail: Lista de Clusters vs Detalhe do Cluster */}
      {loading ? (
        <div style={{ backgroundColor: '#FFFFFF', padding: '3rem', borderRadius: '2px', border: '1px solid #E4E4E4', textAlign: 'center', color: '#656565' }}>
          <Loader2 size={24} className="spin" color="#1724A9" /> A carregar clusters de solução...
        </div>
      ) : (
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(300px, 360px) 1fr', gap: '1rem', alignItems: 'start' }}>
          {/* Coluna Esquerda: Lista ordenada por nº de empresas e valor */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.55rem', maxHeight: '78vh', overflowY: 'auto', paddingRight: '0.2rem' }}>
            {clusters.map((clu) => {
              const active = clu.id === selectedId;
              return (
                <button
                  key={clu.id}
                  type="button"
                  onClick={() => setSelectedId(clu.id)}
                  style={{
                    textAlign: 'left',
                    backgroundColor: active ? '#EEF2FF' : '#FFFFFF',
                    border: active ? '1px solid #1724A9' : '1px solid #E4E4E4',
                    borderLeft: active ? '4px solid #1724A9' : '4px solid transparent',
                    borderRadius: '2px',
                    padding: '0.85rem 0.95rem',
                    cursor: 'pointer',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: '0.4rem',
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '0.4rem' }}>
                    <span style={{ fontSize: '0.68rem', fontWeight: 700, color: '#FFFFFF', backgroundColor: '#1724A9', padding: '0.12rem 0.45rem', borderRadius: '2px', letterSpacing: '0.04em' }}>
                      {clu.cluster_code}
                    </span>
                    <span style={{ fontSize: '0.7rem', fontWeight: 700, color: clu.anchor_validated ? '#0D7A5F' : '#B45309' }}>
                      {clu.anchor_validated ? '✓ Validado' : 'Pendente'}
                    </span>
                  </div>
                  {(clu.open_innovation_count || 0) > 0 && (
                    <div>
                      <span style={{
                        display: 'inline-flex',
                        alignItems: 'center',
                        fontSize: '0.66rem',
                        fontWeight: 800,
                        backgroundColor: '#F5F3FF',
                        color: '#6D28D9',
                        border: '1px solid #C4B5FD',
                        padding: '0.1rem 0.45rem',
                        borderRadius: '2px',
                      }}>
                        🚀 {clu.open_innovation_count} Inovação Aberta
                      </span>
                    </div>
                  )}
                  <div style={{ fontSize: '0.82rem', fontWeight: 700, color: '#031B4E', lineHeight: 1.3 }}>
                    {clu.cluster_name}
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.74rem', color: '#656565' }}>
                    <span><strong style={{ color: '#031B4E' }}>{clu.member_count}</strong> empresas</span>
                    <span style={{ fontWeight: 700, color: '#1724A9' }}>{fmtEur(clu.total_pipeline_value)}</span>
                  </div>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.3rem', marginTop: '0.1rem' }}>
                    {Object.entries(clu.countries || {}).map(([ctry, cnt]) => (
                      <span
                        key={ctry}
                        style={{
                          fontSize: '0.66rem',
                          fontWeight: 700,
                          backgroundColor: '#F4F8FF',
                          border: '1px solid #D5E0F7',
                          color: '#031B4E',
                          padding: '0.08rem 0.4rem',
                          borderRadius: '2px',
                        }}
                      >
                        {ctry}: {cnt}
                      </span>
                    ))}
                  </div>
                </button>
              );
            })}
          </div>

          {/* Coluna Direita: Workspace do Cluster */}
          {detail ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
              {/* Cartão Resumo Científico & Financeiro */}
              <div style={{ backgroundColor: '#FFFFFF', borderRadius: '2px', border: '1px solid #E4E4E4', borderTop: '3px solid #031B4E', padding: '1.2rem' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: '0.75rem' }}>
                  <div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
                      <span style={{ fontSize: '0.72rem', fontWeight: 700, backgroundColor: '#1724A9', color: '#FFFFFF', padding: '0.18rem 0.55rem', borderRadius: '2px', letterSpacing: '0.04em' }}>
                        {detail.cluster_code}
                      </span>
                      <span style={{ fontSize: '0.72rem', fontWeight: 700, backgroundColor: '#EEF2FF', color: '#1724A9', border: '1px solid #C7D2FE', padding: '0.16rem 0.5rem', borderRadius: '2px' }}>
                        Aderência média: {detail.avg_similarity_pct.toFixed(1)}%
                      </span>
                      <span style={{ fontSize: '0.72rem', fontWeight: 700, backgroundColor: '#F4F8FF', color: '#031B4E', border: '1px solid #D5E0F7', padding: '0.16rem 0.5rem', borderRadius: '2px' }}>
                        {detail.target_trl} · {detail.regulatory_trigger}
                      </span>
                      {(detail.open_innovation_count || 0) > 0 && (
                        <span style={{ fontSize: '0.72rem', fontWeight: 800, backgroundColor: '#F5F3FF', color: '#6D28D9', border: '1px solid #C4B5FD', padding: '0.16rem 0.55rem', borderRadius: '2px' }}>
                          🚀 {detail.open_innovation_count} Inovação Aberta{detail.is_hybrid_cluster ? ' · Cluster Híbrido' : ''}
                        </span>
                      )}
                    </div>
                    <h3 style={{ margin: '0.5rem 0 0.25rem', fontSize: '1.05rem', fontWeight: 700, color: '#031B4E' }}>
                      {detail.cluster_name}
                    </h3>
                    <p style={{ margin: 0, fontSize: '0.8rem', color: '#656565' }}>
                      {detail.common_solution_summary}
                    </p>
                  </div>
                  {(() => {
                    const selectedMembers = detail.members.filter(
                      (m) => m.lead_id && selectedLeadIds.includes(m.lead_id)
                    );
                    const allTargetsApproved =
                      selectedMembers.length > 0
                        ? selectedMembers.every((m) => m.scientist_validated)
                        : detail.members.length > 0 &&
                          detail.members.every((m) => !m.lead_id || m.scientist_validated);
                    return (
                      <button
                        type="button"
                        disabled={!allTargetsApproved}
                        title={
                          !allTargetsApproved
                            ? 'Bloqueado: requer homologação prévia de um cientista sénior (Passo 2).'
                            : 'Exportar oportunidades homologadas deste cluster para o Zoho Bigin'
                        }
                        onClick={async () => {
                          if (!allTargetsApproved) return;
                          try {
                            const res = await fetch('http://127.0.0.1:8000/api/crm/zoho-bigin/sync-cluster', {
                              method: 'POST',
                              headers: { 'Content-Type': 'application/json' },
                              body: JSON.stringify({
                                cluster_id: detail.id,
                                lead_ids: selectedLeadIds.length > 0 ? selectedLeadIds : undefined,
                              }),
                            });
                            const payload = await res.json();
                            if (!res.ok) {
                              setFeedback(payload.detail || 'Operação bloqueada: a proposta requer homologação científica prévia.');
                              return;
                            }
                            setFeedback(`Payload Zoho Bigin homologado pronto (${payload.deals_count ?? 0} negócio(s) Deals).`);
                          } catch (e) {
                            console.error(e);
                          }
                        }}
                        style={{
                          backgroundColor: !allTargetsApproved ? '#E2E8F0' : '#031B4E',
                          color: !allTargetsApproved ? '#64748B' : '#FFFFFF',
                          border: !allTargetsApproved ? '1px solid #CBD5E1' : '1px solid #031B4E',
                          borderRadius: '2px',
                          padding: '0.5rem 0.9rem',
                          fontSize: '0.76rem',
                          fontWeight: 700,
                          display: 'inline-flex',
                          alignItems: 'center',
                          gap: '0.4rem',
                          cursor: !allTargetsApproved ? 'not-allowed' : 'pointer',
                          opacity: !allTargetsApproved ? 0.78 : 1,
                        }}
                      >
                        {!allTargetsApproved ? <Lock size={14} /> : <Download size={14} />}
                        Exportar Zoho Bigin
                      </button>
                    );
                  })()}
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '0.85rem', marginTop: '1rem' }}>
                  <div style={{ backgroundColor: '#f8fafc', padding: '0.8rem', borderRadius: '8px', border: '1px solid #e2e8f0' }}>
                    <div style={{ fontSize: '0.7rem', fontWeight: 700, color: '#475569', textTransform: 'uppercase', display: 'flex', alignItems: 'center', gap: '0.35rem' }}>
                      <FlaskConical size={13} color="#7c3aed" /> Formulação Base (Lead-Âncora)
                    </div>
                    <div style={{ fontSize: '0.78rem', fontWeight: 700, color: '#0f172a', marginTop: '0.3rem' }}>
                      {detail.base_formulation?.title || detail.tech_family}
                    </div>
                    {(detail.base_formulation?.active_compounds || []).length > 0 && (
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.25rem', marginTop: '0.35rem' }}>
                        {detail.base_formulation.active_compounds?.slice(0, 5).map((comp, i) => (
                          <span key={i} style={{ fontSize: '0.66rem', backgroundColor: '#ede9fe', color: '#5b21b6', padding: '0.1rem 0.4rem', borderRadius: '4px', fontWeight: 600 }}>
                            {comp}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>

                  <div style={{ backgroundColor: '#f8fafc', padding: '0.8rem', borderRadius: '8px', border: '1px solid #e2e8f0' }}>
                    <div style={{ fontSize: '0.7rem', fontWeight: 700, color: '#475569', textTransform: 'uppercase', display: 'flex', alignItems: 'center', gap: '0.35rem' }}>
                      <Coins size={13} color="#059669" /> Escalão de Avença &amp; Valor
                    </div>
                    <div style={{ fontSize: '0.8rem', fontWeight: 700, color: '#0f172a', marginTop: '0.3rem' }}>
                      {detail.retainer_tier}
                    </div>
                    <div style={{ fontSize: '0.74rem', color: '#059669', fontWeight: 700, marginTop: '0.2rem' }}>
                      Pipeline: {fmtEur(detail.total_pipeline_value)} · Crédito Fiscal: {fmtEur(detail.total_tax_credit_value)}
                    </div>
                  </div>

                  <div style={{ backgroundColor: '#f8fafc', padding: '0.8rem', borderRadius: '8px', border: '1px solid #e2e8f0' }}>
                    <div style={{ fontSize: '0.7rem', fontWeight: 700, color: '#475569', textTransform: 'uppercase', display: 'flex', alignItems: 'center', gap: '0.35rem' }}>
                      <Globe2 size={13} color="#2563eb" /> Distribuição Geográfica
                    </div>
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.35rem', marginTop: '0.4rem' }}>
                      {Object.entries(detail.countries || {}).map(([ctry, cnt]) => (
                        <span key={ctry} style={{ fontSize: '0.72rem', fontWeight: 700, backgroundColor: '#dbeafe', color: '#1e40af', padding: '0.16rem 0.5rem', borderRadius: '6px' }}>
                          {ctry}: {cnt} empresas
                        </span>
                      ))}
                    </div>
                  </div>
                </div>

                {/* Ensaios Laboratoriais Tipo */}
                {(detail.standard_lab_tests || []).length > 0 && (
                  <div style={{ marginTop: '0.85rem', paddingTop: '0.75rem', borderTop: '1px solid #e2e8f0' }}>
                    <div style={{ fontSize: '0.7rem', fontWeight: 700, color: '#475569', textTransform: 'uppercase', marginBottom: '0.4rem' }}>
                      Ensaios Laboratoriais Tipo do Cluster
                    </div>
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.4rem' }}>
                      {detail.standard_lab_tests.slice(0, 5).map((t, idx) => (
                        <span key={idx} style={{ fontSize: '0.71rem', backgroundColor: '#f1f5f9', color: '#1e293b', padding: '0.2rem 0.55rem', borderRadius: '6px', border: '1px solid #cbd5e1' }}>
                          <strong>{t.standard || 'ISO/ASTM'}</strong>: {t.name || t.test_name || 'Ensaio de bancada'}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
              </div>

              {/* Ações em Lote: Validação Científica & Geração de Propostas Multi-País */}
              <div style={{ backgroundColor: '#ffffff', borderRadius: '12px', border: '1px solid #e2e8f0', padding: '1.1rem', display: 'flex', flexDirection: 'column', gap: '0.85rem' }}>
                <div style={{ fontSize: '0.82rem', fontWeight: 800, color: '#0f172a', display: 'flex', alignItems: 'center', gap: '0.45rem', flexWrap: 'wrap' }}>
                  <Sparkles size={16} color="#7c3aed" />
                  Ações em Lote ({selectedLeadIds.length} empresas selecionadas no cluster)
                  {(detail.open_innovation_count || 0) > 0 && (
                    <span style={{ fontSize: '0.68rem', fontWeight: 800, backgroundColor: '#F5F3FF', color: '#6D28D9', border: '1px solid #C4B5FD', padding: '0.14rem 0.5rem', borderRadius: '4px' }}>
                      🚀 Modo Híbrido Ativo (Bifurcação Automática de Minutas)
                    </span>
                  )}
                </div>

                {(detail.open_innovation_count || 0) > 0 && (
                  <div style={{ backgroundColor: '#F5F3FF', border: '1px solid #DDD6FE', borderLeft: '4px solid #6D28D9', borderRadius: '6px', padding: '0.55rem 0.8rem', fontSize: '0.74rem', color: '#3B0764', lineHeight: 1.4 }}>
                    <strong>Propostas em Lote em Modo Híbrido:</strong> As <strong>{detail.open_innovation_count}</strong> empresa(s) com{' '}
                    <strong>🚀 Inovação Aberta</strong> recebem automaticamente a minuta direta{' '}
                    <em>"Resposta ao Desafio de Inovação Aberta [Título]"</em> (desbloqueando contacto direto mesmo em CH/DE), enquanto as restantes empresas do cluster recebem a minuta padrão adaptada ao país e temperatura.
                  </div>
                )}

                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '0.65rem' }}>
                  <input
                    type="text"
                    placeholder="Cientista responsável pela homologação"
                    value={scientistName}
                    onChange={(e) => setScientistName(e.target.value)}
                    style={{ padding: '0.5rem 0.7rem', borderRadius: '8px', border: '1px solid #cbd5e1', fontSize: '0.78rem' }}
                  />
                  <input
                    type="text"
                    placeholder="Notas técnicas da Lead-Âncora a propagar em lote (opcional)"
                    value={scientistNotes}
                    onChange={(e) => setScientistNotes(e.target.value)}
                    style={{ padding: '0.5rem 0.7rem', borderRadius: '8px', border: '1px solid #cbd5e1', fontSize: '0.78rem' }}
                  />
                </div>

                <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.65rem' }}>
                  <button
                    type="button"
                    onClick={handleValidateBatch}
                    disabled={validatingBatch || selectedLeadIds.length === 0}
                    style={{
                      backgroundColor: '#1724A9',
                      color: '#FFFFFF',
                      border: 'none',
                      borderRadius: '2px',
                      padding: '0.55rem 1rem',
                      fontSize: '0.74rem',
                      fontWeight: 700,
                      textTransform: 'uppercase',
                      letterSpacing: '0.04em',
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: '0.4rem',
                      cursor: 'pointer',
                    }}
                  >
                    {validatingBatch ? <Loader2 size={14} className="spin" /> : <ShieldCheck size={14} />}
                    Validar Rota da Lead-Âncora em Lote ({selectedLeadIds.length})
                  </button>

                  <button
                    type="button"
                    onClick={handleGenerateProposalsBatch}
                    disabled={generatingBatch || selectedLeadIds.length === 0}
                    style={{
                      backgroundColor: '#031B4E',
                      color: '#FFFFFF',
                      border: 'none',
                      borderRadius: '2px',
                      padding: '0.55rem 1rem',
                      fontSize: '0.74rem',
                      fontWeight: 700,
                      textTransform: 'uppercase',
                      letterSpacing: '0.04em',
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: '0.4rem',
                      cursor: 'pointer',
                    }}
                  >
                    {generatingBatch ? <Loader2 size={14} className="spin" /> : <FileText size={14} />}
                    Gerar Propostas 1.º Contacto em Lote (Sem Preço · PT/ES/EN)
                  </button>
                </div>

                {/* Preview das Propostas Geradas em Lote */}
                {batchProposals && (
                  <div style={{ backgroundColor: '#f8fafc', borderRadius: '8px', border: '1px solid #cbd5e1', padding: '0.85rem', maxHeight: '260px', overflowY: 'auto' }}>
                    <div style={{ fontSize: '0.76rem', fontWeight: 700, color: '#0f172a', marginBottom: '0.5rem' }}>
                      Propostas 1.º Contacto Geradas ({batchProposals.generated_count}) — Regra "Sem Preço" Ativa
                      {(batchProposals.open_innovation_proposals_count || 0) > 0 && (
                        <span style={{ marginLeft: '0.45rem', color: '#6D28D9' }}>
                          · Modo Híbrido: 🚀 {batchProposals.open_innovation_proposals_count} Resposta a Desafio / {batchProposals.standard_proposals_count ?? 0} Padrão
                        </span>
                      )}
                    </div>
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '0.45rem' }}>
                      {batchProposals.proposals.map((p) => (
                        <div key={p.lead_id} style={{ backgroundColor: '#ffffff', padding: '0.55rem 0.7rem', borderRadius: '6px', border: p.is_open_innovation ? '1px solid #C4B5FD' : '1px solid #e2e8f0', fontSize: '0.74rem' }}>
                          <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: '0.4rem', fontWeight: 700 }}>
                            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem', flexWrap: 'wrap' }}>
                              {p.company_name} ({p.country})
                              {p.is_open_innovation ? (
                                <span style={{ fontSize: '0.64rem', fontWeight: 800, backgroundColor: '#F5F3FF', color: '#6D28D9', border: '1px solid #C4B5FD', padding: '0.06rem 0.35rem', borderRadius: '3px' }}>
                                  🚀 Resposta a Desafio
                                </span>
                              ) : (
                                <span style={{ fontSize: '0.64rem', fontWeight: 700, backgroundColor: '#F1F5F9', color: '#475569', padding: '0.06rem 0.35rem', borderRadius: '3px' }}>
                                  Minuta Padrão
                                </span>
                              )}
                            </span>
                            <span style={{ color: '#2563eb' }}>Idioma: {p.proposal_language} · {p.fiscal_regime}</span>
                          </div>
                          {p.subject_line && (
                            <div style={{ marginTop: '0.2rem', fontSize: '0.72rem', fontWeight: 700, color: '#5B21B6' }}>
                              {p.subject_line}
                            </div>
                          )}
                          <div style={{ marginTop: '0.2rem', color: p.eprivacy.cold_email_allowed ? '#047857' : '#b91c1c', fontWeight: 600 }}>
                            Canal RGPD/ePrivacy: {p.eprivacy.channel_status} ({p.eprivacy.recommended_channel})
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>

              {/* Tabela de Empresas Correlacionadas no Cluster */}
              {(() => {
                const sortedMembers = [...detail.members].sort(
                  (a, b) =>
                    Number(Boolean(b.is_open_innovation)) - Number(Boolean(a.is_open_innovation)) ||
                    (b.lead_score || 0) - (a.lead_score || 0) ||
                    Number(Boolean(b.is_anchor)) - Number(Boolean(a.is_anchor))
                );
                const painCounts = {
                  all: sortedMembers.length,
                  openInnovation: 0,
                  'Dor Explícita': 0,
                  'I&D Ativo / Histórico': 0,
                  'Pressão Regulatória': 0,
                };
                for (const m of sortedMembers) {
                  if (m.is_open_innovation) painCounts.openInnovation += 1;
                  const k = (m.tipo_dor_lead || 'Pressão Regulatória') as 'Dor Explícita' | 'I&D Ativo / Histórico' | 'Pressão Regulatória';
                  if (k in painCounts) painCounts[k] += 1;
                  else painCounts['Pressão Regulatória'] += 1;
                }
                const filteredMembers =
                  painMaturityFilter === 'OPEN_INNOVATION'
                    ? sortedMembers.filter((m) => Boolean(m.is_open_innovation))
                    : painMaturityFilter
                    ? sortedMembers.filter((m) => (m.tipo_dor_lead || 'Pressão Regulatória') === painMaturityFilter)
                    : sortedMembers;
                const pillOptions: Array<{ key: '' | 'Dor Explícita' | 'I&D Ativo / Histórico' | 'Pressão Regulatória' | 'OPEN_INNOVATION'; label: string; count: number; color: string; bg: string; border: string }> = [
                  { key: '', label: 'Todas', count: painCounts.all, color: '#031B4E', bg: '#F4F8FF', border: '#C7D7FE' },
                  { key: 'Dor Explícita', label: 'Dor Explícita • Quente', count: painCounts['Dor Explícita'], color: '#B91C1C', bg: '#FEF2F2', border: '#FECACA' },
                  { key: 'I&D Ativo / Histórico', label: 'I&D Ativo / Histórico • Morna', count: painCounts['I&D Ativo / Histórico'], color: '#1D4ED8', bg: '#EFF6FF', border: '#BFDBFE' },
                  { key: 'Pressão Regulatória', label: 'Pressão Regulatória • Fria', count: painCounts['Pressão Regulatória'], color: '#475569', bg: '#F1F5F9', border: '#CBD5E1' },
                  ...(painCounts.openInnovation > 0
                    ? [{ key: 'OPEN_INNOVATION' as const, label: '🚀 Inovação Aberta', count: painCounts.openInnovation, color: '#6D28D9', bg: '#F5F3FF', border: '#C4B5FD' }]
                    : []),
                ];
                return (
              <div style={{ backgroundColor: '#ffffff', borderRadius: '2px', border: '1px solid #E4E4E4', overflow: 'hidden' }}>
                <div style={{ padding: '0.8rem 1rem', borderBottom: '1px solid #E4E4E4', display: 'flex', flexDirection: 'column', gap: '0.55rem' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.5rem' }}>
                    <span style={{ fontSize: '0.82rem', fontWeight: 700, color: '#031B4E', fontFamily: "'Ubuntu', sans-serif" }}>
                      Empresas Correlacionadas no Cluster ({filteredMembers.length})
                    </span>
                    <div style={{ display: 'flex', gap: '0.5rem' }}>
                      <button
                        type="button"
                        onClick={() =>
                          setSelectedLeadIds(
                            filteredMembers.map((m) => m.lead_id).filter((x): x is number => typeof x === 'number')
                          )
                        }
                        style={{ fontSize: '0.72rem', fontWeight: 600, color: '#1724A9', background: 'none', border: 'none', cursor: 'pointer' }}
                      >
                        Selecionar Todas
                      </button>
                      <button
                        type="button"
                        onClick={() => setSelectedLeadIds([])}
                        style={{ fontSize: '0.72rem', fontWeight: 600, color: '#64748b', background: 'none', border: 'none', cursor: 'pointer' }}
                      >
                        Limpar Seleção
                      </button>
                    </div>
                  </div>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.35rem' }}>
                    {pillOptions.map((opt) => {
                      const active = painMaturityFilter === opt.key;
                      return (
                        <button
                          key={opt.key || 'all'}
                          type="button"
                          onClick={() => {
                            setPainMaturityFilter(opt.key);
                            setVisibleMembersLimit(60);
                          }}
                          style={{
                            fontSize: '0.7rem',
                            fontWeight: 700,
                            padding: '0.22rem 0.55rem',
                            borderRadius: '2px',
                            border: active ? `1.5px solid ${opt.color}` : `1px solid ${opt.border}`,
                            backgroundColor: active ? opt.color : opt.bg,
                            color: active ? '#FFFFFF' : opt.color,
                            cursor: 'pointer',
                          }}
                        >
                          {opt.label} ({opt.count})
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div style={{ overflowX: 'auto' }}>
                  <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.78rem' }}>
                    <thead>
                      <tr style={{ backgroundColor: '#f8fafc', borderBottom: '1px solid #e2e8f0', textAlign: 'left', color: '#475569' }}>
                        <th style={{ padding: '0.6rem 0.75rem' }}>Lote</th>
                        <th style={{ padding: '0.6rem 0.75rem' }}>Empresa Industrial</th>
                        <th style={{ padding: '0.6rem 0.75rem' }}>País &amp; Canal ePrivacy</th>
                        <th style={{ padding: '0.6rem 0.75rem' }}>Aderência</th>
                        <th style={{ padding: '0.6rem 0.75rem' }}>Regime Fiscal &amp; Idioma</th>
                        <th style={{ padding: '0.6rem 0.75rem' }}>Estado</th>
                        <th style={{ padding: '0.6rem 0.75rem' }}>Ficha</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredMembers.slice(0, visibleMembersLimit).map((m) => (
                        <tr key={m.id} style={{ borderBottom: '1px solid #f1f5f9' }}>
                          <td style={{ padding: '0.55rem 0.75rem' }}>
                            {m.lead_id ? (
                              <input
                                type="checkbox"
                                checked={selectedLeadIds.includes(m.lead_id)}
                                onChange={() => toggleLeadSelection(m.lead_id!)}
                              />
                            ) : (
                              '—'
                            )}
                          </td>
                          <td style={{ padding: '0.55rem 0.75rem' }}>
                            <div style={{ fontWeight: 700, color: '#0f172a', display: 'flex', alignItems: 'center', gap: '0.35rem', flexWrap: 'wrap' }}>
                              {m.company_name}
                              {m.is_anchor && (
                                <span style={{ fontSize: '0.64rem', fontWeight: 800, backgroundColor: '#fef3c7', color: '#92400e', padding: '0.08rem 0.35rem', borderRadius: '2px' }}>
                                  ÂNCORA
                                </span>
                              )}
                              {(() => {
                                const pt = m.tipo_dor_lead || 'Pressão Regulatória';
                                const isHot = pt === 'Dor Explícita';
                                const isWarm = pt === 'I&D Ativo / Histórico';
                                return (
                                  <span style={{
                                    fontSize: '0.62rem',
                                    fontWeight: 700,
                                    padding: '0.08rem 0.38rem',
                                    borderRadius: '2px',
                                    backgroundColor: isHot ? '#FEF2F2' : isWarm ? '#EFF6FF' : '#F1F5F9',
                                    color: isHot ? '#B91C1C' : isWarm ? '#1D4ED8' : '#475569',
                                    border: `1px solid ${isHot ? '#FECACA' : isWarm ? '#BFDBFE' : '#CBD5E1'}`,
                                  }}>
                                    {isHot ? 'Dor Explícita • Quente' : isWarm ? 'I&D Ativo • Morna' : 'Pressão Regulatória • Fria'}
                                  </span>
                                );
                              })()}
                              {m.is_open_innovation && (
                                <span
                                  title={m.open_innovation_challenge?.title || 'Desafio de Inovação Aberta Ativo'}
                                  style={{
                                    fontSize: '0.62rem',
                                    fontWeight: 800,
                                    padding: '0.08rem 0.42rem',
                                    borderRadius: '2px',
                                    backgroundColor: '#F5F3FF',
                                    color: '#6D28D9',
                                    border: '1px solid #C4B5FD',
                                    whiteSpace: 'nowrap',
                                  }}
                                >
                                  🚀 Inovação Aberta
                                </span>
                              )}
                            </div>
                            <div style={{ fontSize: '0.69rem', color: '#64748b' }}>
                              {m.city || m.country} · Score {m.lead_score} · {fmtEur(m.estimated_budget)}
                              {m.open_innovation_challenge?.title ? ` · Desafio: ${m.open_innovation_challenge.title.slice(0, 60)}` : ''}
                            </div>
                          </td>
                          <td style={{ padding: '0.55rem 0.75rem' }}>
                            <div style={{ fontWeight: 700, color: '#1e293b' }}>{m.country}</div>
                            <div style={{ fontSize: '0.68rem', color: m.eprivacy.cold_email_allowed ? '#047857' : '#b91c1c', display: 'flex', alignItems: 'center', gap: '0.2rem' }}>
                              {!m.eprivacy.cold_email_allowed && <ShieldAlert size={11} />}
                              {m.eprivacy.open_innovation_direct_unlocked
                                ? '🚀 Desbloqueado (Resposta a Desafio)'
                                : m.eprivacy.cold_email_allowed
                                ? 'Email B2B OK'
                                : m.country === 'CH'
                                ? 'Bloqueado UWG (LinkedIn/Tel 1-a-1)'
                                : 'Cold Email BLOQUEADO'}
                            </div>
                          </td>
                          <td style={{ padding: '0.55rem 0.75rem' }}>
                            <span style={{ fontWeight: 800, color: '#6d28d9', backgroundColor: '#ede9fe', padding: '0.16rem 0.45rem', borderRadius: '6px' }}>
                              {m.similarity_pct.toFixed(1)}%
                            </span>
                          </td>
                          <td style={{ padding: '0.55rem 0.75rem' }}>
                            <div style={{ fontSize: '0.72rem', fontWeight: 600, color: '#0f172a' }}>{m.fiscal_regime}</div>
                            <div style={{ fontSize: '0.68rem', color: '#64748b' }}>Idioma auto: {m.default_proposal_language}</div>
                          </td>
                          <td style={{ padding: '0.55rem 0.75rem' }}>
                            <span style={{ fontSize: '0.7rem', fontWeight: 700, color: m.scientist_validated ? '#047857' : '#b45309' }}>
                              {m.scientist_validated ? 'Validada' : 'Pendente'}
                            </span>
                            {m.proposal_generated && (
                              <div style={{ fontSize: '0.66rem', color: '#2563eb', fontWeight: 600 }}>Proposta emitida</div>
                            )}
                          </td>
                          <td style={{ padding: '0.55rem 0.75rem' }}>
                            {m.lead_id ? (
                              <button
                                type="button"
                                onClick={() => onOpenLeadById(m.lead_id!)}
                                style={{
                                  backgroundColor: '#f1f5f9',
                                  color: '#0f172a',
                                  border: '1px solid #cbd5e1',
                                  borderRadius: '6px',
                                  padding: '0.25rem 0.55rem',
                                  fontSize: '0.72rem',
                                  fontWeight: 600,
                                  display: 'inline-flex',
                                  alignItems: 'center',
                                  gap: '0.25rem',
                                  cursor: 'pointer',
                                }}
                              >
                                Abrir <ExternalLink size={11} />
                              </button>
                            ) : (
                              <span style={{ fontSize: '0.7rem', color: '#64748b' }}>Ideia</span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  {visibleMembersLimit < filteredMembers.length && (
                    <div style={{ padding: '0.65rem 1rem', textAlign: 'center', fontSize: '0.75rem', color: '#4A5568', backgroundColor: '#F4F8FF', borderTop: '1px solid #E4E4E4' }}>
                      A mostrar {visibleMembersLimit} de {filteredMembers.length} empresas — faça scroll para carregar mais
                    </div>
                  )}
                </div>
              </div>
                );
              })()}
            </div>
          ) : (
            <div style={{ backgroundColor: '#ffffff', padding: '2rem', borderRadius: '12px', textAlign: 'center', color: '#64748b' }}>
              <AlertTriangle size={20} /> Selecione um cluster à esquerda para inspecionar.
            </div>
          )}
        </div>
      )}
    </div>
  );
};
