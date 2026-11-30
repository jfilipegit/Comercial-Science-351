import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { ExecutiveDashboardOverview } from '../types';
import {
  GLOBAL_TAX_INCENTIVE_LABEL,
  TAX_INCENTIVE_RULES,
  getTaxIncentiveRule,
} from '../config/taxIncentiveRules';
import {
  Activity,
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  Award,
  BarChart3,
  CheckCircle2,
  Coins,
  Cpu,
  Database,
  Factory,
  FileCheck,
  Filter,
  FlaskConical,
  KeyRound,
  Layers,
  Loader2,
  MailCheck,
  Radio,
  RefreshCw,
  ShieldCheck,
  TrendingUp,
  UserCheck,
  UserX,
  Zap,
} from 'lucide-react';

interface ExecutiveDashboardProps {
  onNavigateToMissingDm: () => void;
  onNavigateToPipeline: () => void;
}

const API_BASE = 'http://127.0.0.1:8000';

const formatEur = (value: number | undefined | null): string => {
  const safe = Number.isFinite(Number(value)) ? Number(value) : 0;
  return `€${safe.toLocaleString('pt-PT', { maximumFractionDigits: 0 })}`;
};

const formatPct = (value: number | undefined | null): string => {
  const safe = Number.isFinite(Number(value)) ? Number(value) : 0;
  return `${safe.toFixed(1)}%`;
};

const formatInt = (value: number | undefined | null): string => {
  const safe = Number.isFinite(Number(value)) ? Number(value) : 0;
  return safe.toLocaleString('pt-PT');
};

const SvgHitRateRing: React.FC<{ percentage: number }> = ({ percentage }) => {
  const clamped = Math.max(0, Math.min(100, Number.isFinite(percentage) ? percentage : 0));
  const radius = 38;
  const stroke = 8;
  const normalizedRadius = radius - stroke / 2;
  const circumference = normalizedRadius * 2 * Math.PI;
  const strokeDashoffset = circumference - (clamped / 100) * circumference;

  return (
    <div style={{ position: 'relative', width: `${radius * 2}px`, height: `${radius * 2}px`, flexShrink: 0 }}>
      <svg height={radius * 2} width={radius * 2} style={{ transform: 'rotate(-90deg)' }}>
        <circle
          stroke="#e2e8f0"
          fill="transparent"
          strokeWidth={stroke}
          r={normalizedRadius}
          cx={radius}
          cy={radius}
        />
        <circle
          stroke="#059669"
          fill="transparent"
          strokeWidth={stroke}
          strokeDasharray={`${circumference} ${circumference}`}
          style={{ strokeDashoffset, transition: 'stroke-dashoffset 0.4s ease' }}
          strokeLinecap="round"
          r={normalizedRadius}
          cx={radius}
          cy={radius}
        />
      </svg>
      <div
        style={{
          position: 'absolute',
          inset: 0,
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
        }}
      >
        <span style={{ fontSize: '0.92rem', fontWeight: 800, color: '#0f172a', lineHeight: 1 }}>
          {clamped.toFixed(0)}%
        </span>
        <span style={{ fontSize: '0.58rem', fontWeight: 600, color: '#64748b', marginTop: '2px' }}>
          HIT RATE
        </span>
      </div>
    </div>
  );
};

export const ExecutiveDashboard: React.FC<ExecutiveDashboardProps> = ({
  onNavigateToMissingDm,
  onNavigateToPipeline,
}) => {
  const [sector, setSector] = useState('');
  const [country, setCountry] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [data, setData] = useState<ExecutiveDashboardOverview | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const reqSeqRef = useRef<number>(0);

  const fetchOverview = useCallback(async () => {
    if (abortRef.current) {
      abortRef.current.abort();
    }
    const controller = new AbortController();
    abortRef.current = controller;
    const seq = ++reqSeqRef.current;

    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (sector) params.append('sector', sector);
      if (country) {
        params.append('pais', country);
        params.append('country', country);
      }
      if (dateFrom) params.append('date_from', dateFrom);
      if (dateTo) params.append('date_to', dateTo);
      const qs = params.toString();
      const res = await fetch(`${API_BASE}/api/dashboard/overview${qs ? `?${qs}` : ''}`, {
        cache: 'no-store',
        signal: controller.signal,
      });
      if (!res.ok) {
        throw new Error(`Erro HTTP ${res.status} ao carregar Dashboard Geral`);
      }
      const json: ExecutiveDashboardOverview = await res.json();
      if (seq === reqSeqRef.current) {
        setData(json);
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') {
        return;
      }
      if (seq === reqSeqRef.current) {
        setError(err instanceof Error ? err.message : 'Erro ao comunicar com o servidor backend.');
      }
    } finally {
      if (seq === reqSeqRef.current) {
        setLoading(false);
      }
    }
  }, [sector, country, dateFrom, dateTo]);

  useEffect(() => {
    fetchOverview();
    return () => {
      if (abortRef.current) {
        abortRef.current.abort();
      }
    };
  }, [fetchOverview]);

  const hasActiveFilters = Boolean(sector || country || dateFrom || dateTo);

  const handleClearFilters = () => {
    setSector('');
    setCountry('');
    setDateFrom('');
    setDateTo('');
  };

  const engineBadge = useMemo(() => {
    const raw = (data?.engine || '').toLowerCase();
    const isPg = raw.includes('postgre');
    return {
      label: isPg ? 'PostgreSQL' : raw ? 'SQLite' : 'A detetar...',
      isPg,
    };
  }, [data?.engine]);

  const pipeline = data?.pipeline_overview;
  const leadSources = data?.lead_sources_audit;
  const contacts = data?.contacts_waterfall_audit;
  const scientific = data?.scientific_databases_health;

  const maxSectorCount = useMemo(() => {
    const list = pipeline?.sector_distribution || [];
    return list.reduce((acc, item) => Math.max(acc, item.leads_count || 0), 0);
  }, [pipeline?.sector_distribution]);

  const maxFunnelCount = useMemo(() => {
    const list = pipeline?.status_funnel || [];
    return list.reduce(
      (acc, item) => Math.max(acc, item.cumulative_count || 0, item.leads_count || 0),
      0
    );
  }, [pipeline?.status_funnel]);

  const maxSourceSignals = useMemo(() => {
    const list = leadSources?.signals_breakdown || [];
    return list.reduce(
      (acc, item) => Math.max(acc, item.signals_count || 0, item.leads_count || 0),
      0
    );
  }, [leadSources?.signals_breakdown]);

  const maxContactCount = useMemo(() => {
    const list = contacts?.source_breakdown || [];
    return list.reduce((acc, item) => Math.max(acc, item.contacts_count || 0), 0);
  }, [contacts?.source_breakdown]);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.35rem' }}>
      {/* Barra de Cabeçalho & Filtros Globais */}
      <section
        style={{
          background: 'linear-gradient(90deg, #00062A 0%, #031B4E 100%)',
          borderRadius: '2px',
          border: '1px solid #031B4E',
          borderBottom: '3px solid #1724A9',
          padding: '1.1rem 1.35rem',
          display: 'flex',
          flexWrap: 'wrap',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: '1rem',
        }}
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: '0.24rem' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', flexWrap: 'wrap' }}>
            <h2 style={{ fontSize: '1.05rem', fontWeight: 700, color: '#FFFFFF', textTransform: 'uppercase', letterSpacing: '0.05em', margin: 0, display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
              <BarChart3 size={18} color="#5A84D6" />
              Dashboard Geral Executivo
            </h2>
            <span
              title="Motor de base de dados ativo para cálculos analíticos"
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '0.32rem',
                fontSize: '0.68rem',
                fontWeight: 700,
                padding: '0.16rem 0.5rem',
                borderRadius: '2px',
                backgroundColor: engineBadge.isPg ? '#1724A9' : '#B45309',
                color: '#FFFFFF',
                border: '1px solid rgba(255,255,255,0.2)',
                textTransform: 'uppercase',
                letterSpacing: '0.04em',
              }}
            >
              <Database size={12} />
              Motor: {engineBadge.label}
            </span>
          </div>
          <p style={{ fontSize: '0.76rem', color: '#C5CDE0', margin: 0 }}>
            Monitorização executiva do funil comercial, eficiência de custos Serper/Cache, Waterfall de decisores e cobertura RAG.
          </p>
        </div>

        {/* Filtros Globais */}
        <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '0.6rem' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', color: '#C5CDE0', fontSize: '0.75rem', fontWeight: 600 }}>
            <Filter size={14} color="#5A84D6" />
          </div>

          <select
            aria-label="Filtrar por País"
            className="crm-filter-control"
            value={country}
            onChange={(e) => setCountry(e.target.value)}
            style={{ minWidth: '155px' }}
          >
            <option value="">Todos os Países</option>
            {(data?.available_countries && data.available_countries.length > 0
              ? data.available_countries
              : ['PT', 'ES', 'CH']
            ).map((code) => {
              const rule = TAX_INCENTIVE_RULES[code];
              const label = rule ? `${rule.countryName} (${code})` : code;
              return (
                <option key={code} value={code}>
                  {label}
                </option>
              );
            })}
          </select>

          <select
            aria-label="Filtrar por Setor Science 351"
            className="crm-filter-control"
            value={sector}
            onChange={(e) => setSector(e.target.value)}
            style={{ minWidth: '210px' }}
          >
            <option value="">Todos os Setores Science 351</option>
            {(data?.available_sectors || []).map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>

          <div style={{ display: 'flex', alignItems: 'center', gap: '0.35rem' }}>
            <span style={{ fontSize: '0.72rem', color: '#C5CDE0', fontWeight: 600 }}>De</span>
            <input
              aria-label="Data início"
              type="date"
              className="crm-filter-control"
              value={dateFrom}
              onChange={(e) => setDateFrom(e.target.value)}
              style={{ width: '142px' }}
            />
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: '0.35rem' }}>
            <span style={{ fontSize: '0.72rem', color: '#C5CDE0', fontWeight: 600 }}>Até</span>
            <input
              aria-label="Data fim"
              type="date"
              className="crm-filter-control"
              value={dateTo}
              onChange={(e) => setDateTo(e.target.value)}
              style={{ width: '142px' }}
            />
          </div>

          {hasActiveFilters && (
            <button
              type="button"
              onClick={handleClearFilters}
              style={{
                backgroundColor: 'transparent',
                color: '#FFFFFF',
                border: '1px solid rgba(255,255,255,0.35)',
                borderRadius: '2px',
                padding: '0 0.75rem',
                height: '36px',
                fontSize: '0.74rem',
                fontWeight: 700,
                textTransform: 'uppercase',
                letterSpacing: '0.04em',
                cursor: 'pointer',
              }}
            >
              Limpar
            </button>
          )}

          <button
            type="button"
            onClick={fetchOverview}
            disabled={loading}
            style={{
              backgroundColor: '#1724A9',
              color: '#FFFFFF',
              border: '1px solid #3368C6',
              borderRadius: '2px',
              padding: '0 0.9rem',
              height: '36px',
              fontSize: '0.74rem',
              fontWeight: 700,
              textTransform: 'uppercase',
              letterSpacing: '0.05em',
              display: 'inline-flex',
              alignItems: 'center',
              gap: '0.4rem',
              cursor: loading ? 'wait' : 'pointer',
            }}
          >
            {loading ? <Loader2 size={14} className="spin" /> : <RefreshCw size={14} />}
            Atualizar
          </button>
        </div>
      </section>

      {/* Banner de Erro */}
      {error && (
        <div
          style={{
            backgroundColor: '#fef2f2',
            border: '1px solid #fecaca',
            borderRadius: '10px',
            padding: '0.9rem 1.15rem',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: '0.75rem',
            color: '#b91c1c',
            fontSize: '0.84rem',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', fontWeight: 600 }}>
            <AlertTriangle size={16} />
            {error}
          </div>
          <button
            type="button"
            onClick={fetchOverview}
            style={{
              backgroundColor: '#ffffff',
              color: '#b91c1c',
              border: '1px solid #fca5a5',
              borderRadius: '6px',
              padding: '0.3rem 0.7rem',
              fontSize: '0.76rem',
              fontWeight: 700,
              cursor: 'pointer',
            }}
          >
            Tentar novamente
          </button>
        </div>
      )}

      {/* Estado de Loading Inicial */}
      {loading && !data ? (
        <div
          style={{
            backgroundColor: '#ffffff',
            borderRadius: '12px',
            border: '1px solid #e2e8f0',
            padding: '3rem 1.5rem',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            gap: '0.75rem',
            color: '#64748b',
          }}
        >
          <Loader2 size={28} color="#059669" className="spin" />
          <span style={{ fontSize: '0.88rem', fontWeight: 600 }}>
            A agregar métricas do PostgreSQL e motor científico...
          </span>
        </div>
      ) : (
        <>
          {/* =================================================================
              MÓDULO 1 — VISÃO GERAL DO PIPELINE & VALOR COMERCIAL
             ================================================================= */}
          <section style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: '0.5rem' }}>
              <h3 style={{ fontSize: '0.86rem', fontWeight: 700, color: '#031B4E', textTransform: 'uppercase', letterSpacing: '0.07em', display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
                <TrendingUp size={16} color="#1724A9" />
                Módulo 1 — Visão Geral do Pipeline &amp; Valor Comercial
              </h3>
              <button
                type="button"
                onClick={onNavigateToPipeline}
                style={{
                  backgroundColor: 'transparent',
                  border: 'none',
                  color: '#1724A9',
                  fontSize: '0.74rem',
                  fontWeight: 700,
                  textTransform: 'uppercase',
                  letterSpacing: '0.05em',
                  cursor: 'pointer',
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '0.25rem',
                }}
              >
                Abrir Pipeline Completo <ArrowRight size={13} />
              </button>
            </div>

            {/* 5 KPI Cards Principais (Estilo Arquitetónico Science351.pt) */}
            <div
              style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(auto-fit, minmax(185px, 1fr))',
                gap: '0.85rem',
              }}
            >
              {/* KPI 1 */}
              <div style={{ backgroundColor: '#FFFFFF', padding: '1.15rem', borderRadius: '2px', border: '1px solid #E4E4E4', borderTop: '3px solid #031B4E' }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '0.5rem' }}>
                  <span className="s351-eyebrow" style={{ fontSize: '0.68rem', color: '#656565' }}>
                    {country ? `Empresas Industriais (${country})` : 'Empresas Industriais (Global)'}
                  </span>
                  <Factory size={16} color="#031B4E" />
                </div>
                <div style={{ fontSize: '1.75rem', fontWeight: 700, color: '#031B4E', marginTop: '0.35rem', fontFamily: "'Ubuntu', sans-serif" }}>
                  {formatInt(pipeline?.total_industrial_companies)}
                </div>
                <div style={{ fontSize: '0.72rem', color: '#656565', marginTop: '0.25rem' }}>
                  {country
                    ? `Base industrial filtrada em ${TAX_INCENTIVE_RULES[country]?.countryName || country}`
                    : 'Base ativa monitorizada no pipeline (multi-país)'}
                </div>
              </div>

              {/* KPI 2 */}
              <div style={{ backgroundColor: '#FFFFFF', padding: '1.15rem', borderRadius: '2px', border: '1px solid #E4E4E4', borderTop: '3px solid #1724A9' }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '0.5rem' }}>
                  <span className="s351-eyebrow" style={{ fontSize: '0.68rem', color: '#656565' }}>
                    Leads Qualificadas (Tier 1 / 2)
                  </span>
                  <Award size={16} color="#1724A9" />
                </div>
                <div style={{ fontSize: '1.75rem', fontWeight: 700, color: '#1724A9', marginTop: '0.35rem', fontFamily: "'Ubuntu', sans-serif" }}>
                  {formatInt(pipeline?.qualified_leads?.total)}
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', marginTop: '0.3rem', flexWrap: 'wrap' }}>
                  <span style={{ fontSize: '0.68rem', fontWeight: 700, backgroundColor: '#EEF2FF', color: '#1724A9', padding: '0.1rem 0.42rem', borderRadius: '2px' }}>
                    Tier 1: {formatInt(pipeline?.qualified_leads?.tier_1)}
                  </span>
                  <span style={{ fontSize: '0.68rem', fontWeight: 700, backgroundColor: '#F4F8FF', color: '#031B4E', padding: '0.1rem 0.42rem', borderRadius: '2px' }}>
                    Tier 2: {formatInt(pipeline?.qualified_leads?.tier_2)}
                  </span>
                </div>
              </div>

              {/* KPI 3 */}
              <div style={{ backgroundColor: '#FFFFFF', padding: '1.15rem', borderRadius: '2px', border: '1px solid #E4E4E4', borderTop: '3px solid #3368C6' }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '0.5rem' }}>
                  <span className="s351-eyebrow" style={{ fontSize: '0.68rem', color: '#656565' }}>
                    Taxa Viabilidade Científica
                  </span>
                  <FlaskConical size={16} color="#3368C6" />
                </div>
                <div style={{ fontSize: '1.75rem', fontWeight: 700, color: '#031B4E', marginTop: '0.35rem', fontFamily: "'Ubuntu', sans-serif" }}>
                  {formatPct(pipeline?.scientific_viability_rate)}
                </div>
                <div style={{ fontSize: '0.72rem', color: '#3368C6', marginTop: '0.25rem', fontWeight: 500 }}>
                  {formatInt(pipeline?.viable_leads_count)} de {formatInt(pipeline?.analyzed_leads_count)} leads analisadas (RAG)
                </div>
              </div>

              {/* KPI 4 */}
              <div style={{ backgroundColor: '#FFFFFF', padding: '1.15rem', borderRadius: '2px', border: '1px solid #E4E4E4', borderTop: '3px solid #000000' }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '0.5rem' }}>
                  <span className="s351-eyebrow" style={{ fontSize: '0.68rem', color: '#656565' }}>
                    Valor Estimado Pipeline
                  </span>
                  <Coins size={16} color="#000000" />
                </div>
                <div style={{ fontSize: '1.75rem', fontWeight: 700, color: '#031B4E', marginTop: '0.35rem', fontFamily: "'Ubuntu', sans-serif" }}>
                  {formatEur(pipeline?.estimated_pipeline_value)}
                </div>
                <div style={{ fontSize: '0.72rem', color: '#656565', marginTop: '0.25rem' }}>
                  Orçamentação bruta I&amp;D contratual
                </div>
              </div>

              {/* KPI 5 (Destaque Executivo Navy Science 351) */}
              <div style={{ backgroundColor: '#031B4E', padding: '1.15rem', borderRadius: '2px', border: '1px solid #031B4E', borderTop: '3px solid #3368C6' }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '0.5rem' }}>
                  <span className="s351-eyebrow" style={{ fontSize: '0.68rem', color: '#C5CDE0' }}>
                    {country === 'CH' ? 'Crédito Fiscal Estimado (CH)' : 'Crédito Fiscal Estimado'}
                  </span>
                  <FileCheck size={16} color="#5A84D6" />
                </div>
                {country === 'CH' ? (
                  <>
                    <div style={{ fontSize: '1.18rem', fontWeight: 700, color: '#FFFFFF', marginTop: '0.4rem', fontFamily: "'Ubuntu', sans-serif", lineHeight: 1.2 }}>
                      Bilateral CH · 0% STAF
                    </div>
                    <div style={{ fontSize: '0.71rem', color: '#93B4F5', fontWeight: 600, marginTop: '0.3rem', lineHeight: 1.3 }}>
                      {pipeline?.tax_credit_regime_label || getTaxIncentiveRule('CH').label}
                    </div>
                    <div style={{ fontSize: '0.68rem', color: '#C5CDE0', marginTop: '0.18rem' }}>
                      Eficiência de custo lab PT vs. CH · Exportação UE (PPWR/REACH/ESPR)
                    </div>
                  </>
                ) : (
                  <>
                    <div style={{ fontSize: '1.75rem', fontWeight: 700, color: '#FFFFFF', marginTop: '0.35rem', fontFamily: "'Ubuntu', sans-serif" }}>
                      {formatEur(pipeline?.estimated_tax_credit ?? pipeline?.potential_sifide_credit)}
                    </div>
                    <div style={{ fontSize: '0.71rem', color: '#93B4F5', fontWeight: 600, marginTop: '0.25rem', lineHeight: 1.3 }}>
                      {pipeline?.tax_credit_regime_label ||
                        (country ? getTaxIncentiveRule(country).label : GLOBAL_TAX_INCENTIVE_LABEL)}
                    </div>
                    <div style={{ fontSize: '0.68rem', color: '#C5CDE0', marginTop: '0.15rem' }}>
                      {country
                        ? `Benefício fiscal potencial para clientes ${country}`
                        : 'Benefício fiscal potencial para clientes Globais'}
                    </div>
                  </>
                )}
              </div>
            </div>

            {/* Gráficos: Distribuição por Setor & Funil de Estados */}
            <div
              style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(auto-fit, minmax(360px, 1fr))',
                gap: '1rem',
              }}
            >
              {/* Distribuição por Setor Science 351 */}
              <div style={{ backgroundColor: '#FFFFFF', padding: '1.25rem', borderRadius: '2px', border: '1px solid #E4E4E4' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.9rem' }}>
                  <div>
                    <h4 style={{ fontSize: '0.86rem', fontWeight: 700, color: '#031B4E', textTransform: 'uppercase', letterSpacing: '0.04em', margin: 0 }}>
                      Distribuição de Leads por Setor Science 351
                    </h4>
                    <span style={{ fontSize: '0.72rem', color: '#656565' }}>
                      Cobertura industrial por vertical tecnológico
                    </span>
                  </div>
                  <Layers size={16} color="#1724A9" />
                </div>

                {!pipeline?.sector_distribution || pipeline.sector_distribution.length === 0 ? (
                  <div style={{ padding: '2rem 1rem', textAlign: 'center', color: '#8A91AC', fontSize: '0.8rem', backgroundColor: '#F4F8FF', borderRadius: '2px' }}>
                    Sem leads registadas para os filtros selecionados.
                  </div>
                ) : (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.68rem' }}>
                    {pipeline.sector_distribution.map((item, idx) => {
                      const widthPct = maxSectorCount > 0 ? Math.max(4, (item.leads_count / maxSectorCount) * 100) : 0;
                      const barColors = ['#031B4E', '#1724A9', '#3368C6', '#0E1B77', '#5A84D6', '#4668B2', '#6F8CD1', '#8A91AC'];
                      const barColor = barColors[idx % barColors.length];
                      return (
                        <div key={item.sector} style={{ display: 'flex', flexDirection: 'column', gap: '0.24rem' }} title={`Tier 1: ${item.tier_1_count} • Pipeline: ${formatEur(item.pipeline_value_eur)}`}>
                          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', fontSize: '0.76rem', gap: '0.5rem' }}>
                            <span style={{ fontWeight: 600, color: '#1e293b', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                              {item.sector}
                            </span>
                            <span style={{ fontWeight: 700, color: '#0f172a', whiteSpace: 'nowrap', fontSize: '0.74rem' }}>
                              {formatInt(item.leads_count)}{' '}
                              <span style={{ color: '#64748b', fontWeight: 600 }}>
                                ({formatPct(item.pct)} • T1: {formatInt(item.tier_1_count)})
                              </span>
                            </span>
                          </div>
                          <div style={{ width: '100%', height: '8px', backgroundColor: '#f1f5f9', borderRadius: '9999px', overflow: 'hidden' }}>
                            <div
                              style={{
                                width: `${widthPct}%`,
                                height: '100%',
                                backgroundColor: barColor,
                                borderRadius: '9999px',
                                transition: 'width 0.35s ease',
                              }}
                            />
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              {/* Funil de Estados */}
              <div style={{ backgroundColor: '#FFFFFF', padding: '1.25rem', borderRadius: '2px', border: '1px solid #E4E4E4' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.9rem' }}>
                  <div>
                    <h4 style={{ fontSize: '0.86rem', fontWeight: 700, color: '#031B4E', textTransform: 'uppercase', letterSpacing: '0.04em', margin: 0 }}>
                      Funil de Estados Comerciais &amp; Científicos
                    </h4>
                    <span style={{ fontSize: '0.72rem', color: '#656565' }}>
                      Novo ➔ RAG Gerado ➔ Validado Cientistas ➔ Proposta CPQ Gerada
                    </span>
                  </div>
                  <Activity size={16} color="#1724A9" />
                </div>

                {!pipeline?.status_funnel || pipeline.status_funnel.length === 0 ? (
                  <div style={{ padding: '2rem 1rem', textAlign: 'center', color: '#8A91AC', fontSize: '0.8rem', backgroundColor: '#F4F8FF', borderRadius: '2px' }}>
                    Funil sem dados disponíveis.
                  </div>
                ) : (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.85rem' }}>
                    {pipeline.status_funnel.map((step, idx) => {
                      const funnelValue = step.cumulative_count ?? step.leads_count ?? 0;
                      const widthPct = maxFunnelCount > 0 && funnelValue > 0 ? Math.max(6, (funnelValue / maxFunnelCount) * 100) : 0;
                      const stepStyles = [
                        { bg: '#E9EFFC', fill: '#8A91AC', text: '#031B4E' },
                        { bg: '#E9EFFC', fill: '#3368C6', text: '#031B4E' },
                        { bg: '#EEF2FF', fill: '#1724A9', text: '#031B4E' },
                        { bg: '#E6ECF7', fill: '#031B4E', text: '#031B4E' },
                      ];
                      const style = stepStyles[idx % stepStyles.length];
                      return (
                        <div key={step.stage} style={{ display: 'flex', flexDirection: 'column', gap: '0.28rem' }}>
                          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: '0.78rem', gap: '0.5rem' }}>
                            <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
                              <span
                                style={{
                                  width: '20px',
                                  height: '20px',
                                  borderRadius: '9999px',
                                  backgroundColor: style.fill,
                                  color: '#ffffff',
                                  fontSize: '0.68rem',
                                  fontWeight: 800,
                                  display: 'inline-flex',
                                  alignItems: 'center',
                                  justifyContent: 'center',
                                }}
                              >
                                {idx + 1}
                              </span>
                              <span style={{ fontWeight: 700, color: '#0f172a' }}>{step.stage}</span>
                            </div>
                            <span style={{ fontWeight: 800, color: style.text, fontSize: '0.8rem', whiteSpace: 'nowrap' }}>
                              {formatInt(step.cumulative_count)} acumulado{' '}
                              <span style={{ fontSize: '0.71rem', fontWeight: 600, color: '#64748b' }}>
                                ({formatInt(step.leads_count)} na etapa • {formatPct(step.pct)})
                              </span>
                            </span>
                          </div>
                          <div style={{ width: '100%', height: '14px', backgroundColor: style.bg, borderRadius: '8px', overflow: 'hidden' }}>
                            <div
                              style={{
                                width: `${widthPct}%`,
                                height: '100%',
                                backgroundColor: style.fill,
                                borderRadius: '8px',
                                transition: 'width 0.35s ease',
                              }}
                            />
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            </div>
          </section>

          {/* =================================================================
              MÓDULO 2 — AUDITORIA DE FONTES DE LEADS & CONSUMO DE APIS (SERPER / CACHE)
             ================================================================= */}
          <section style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
            <h3 style={{ fontSize: '0.92rem', fontWeight: 800, color: '#1e293b', textTransform: 'uppercase', letterSpacing: '0.04em', display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
              <Radio size={16} color="#2563eb" />
              Módulo 2 — Auditoria de Fontes de Leads &amp; Consumo de APIs (Serper / Cache)
            </h3>

            <div
              style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(auto-fit, minmax(360px, 1fr))',
                gap: '1rem',
              }}
            >
              {/* Tabela + Gráfico Horizontal das Origens de Prospeção */}
              <div style={{ backgroundColor: '#ffffff', padding: '1.25rem', borderRadius: '2px', border: '1px solid #E4E4E4', boxShadow: '0 2px 10px rgba(3, 27, 78, 0.04)' }}>
                {(() => {
                  const allRows = leadSources?.signals_breakdown ?? [];
                  const activeRows = allRows.filter((r) => r.signals_count > 0 || r.leads_count > 0);
                  const visibleRows = activeRows.length > 0 ? activeRows : allRows;
                  return (
                    <>
                      <div style={{ marginBottom: '0.85rem', display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '0.5rem' }}>
                        <div>
                          <h4 style={{ fontSize: '0.88rem', fontWeight: 700, color: '#031B4E', margin: 0, fontFamily: "'Ubuntu', sans-serif" }}>
                            Origens de Prospeção &amp; Sinais ({visibleRows.length} Fontes)
                          </h4>
                          <span style={{ fontSize: '0.72rem', color: '#4A5568' }}>
                            Contagem de empresas descobertas e sinais de mercado anexados
                          </span>
                        </div>
                        <span style={{ fontSize: '0.72rem', fontWeight: 700, color: '#1724A9', backgroundColor: '#F4F8FF', border: '1px solid #C7D7FE', padding: '0.16rem 0.5rem', borderRadius: '2px', whiteSpace: 'nowrap' }}>
                          {formatInt(leadSources?.total_signals)} sinais
                        </span>
                      </div>

                      {visibleRows.length === 0 ? (
                        <div style={{ padding: '2rem 1rem', textAlign: 'center', color: '#64748B', fontSize: '0.8rem', backgroundColor: '#F4F8FF', borderRadius: '2px' }}>
                          Sem dados de origens de sinais registados.
                        </div>
                      ) : (
                        <div style={{ overflowX: 'auto' }}>
                          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.78rem' }}>
                            <thead>
                              <tr style={{ borderBottom: '1px solid #E4E4E4', color: '#031B4E', textAlign: 'left', fontSize: '0.71rem', textTransform: 'uppercase', fontFamily: "'Ubuntu', sans-serif", letterSpacing: '0.03em' }}>
                                <th style={{ padding: '0.45rem 0.4rem' }}>Origem</th>
                                <th style={{ padding: '0.45rem 0.4rem', textAlign: 'right' }}>Leads</th>
                                <th style={{ padding: '0.45rem 0.4rem', textAlign: 'right' }}>Sinais</th>
                                <th style={{ padding: '0.45rem 0.4rem', minWidth: '130px' }}>Volume Relativo</th>
                              </tr>
                            </thead>
                            <tbody>
                              {visibleRows.map((row) => {
                                const sigWidth = maxSourceSignals > 0 ? Math.max(row.signals_count > 0 ? 4 : 0, (row.signals_count / maxSourceSignals) * 100) : 0;
                                const leadWidth = maxSourceSignals > 0 ? Math.max(row.leads_count > 0 ? 4 : 0, (row.leads_count / maxSourceSignals) * 100) : 0;
                                return (
                                  <tr key={row.source} style={{ borderBottom: '1px solid #F1F5F9' }}>
                                    <td style={{ padding: '0.5rem 0.4rem', fontWeight: 600, color: '#000000' }}>
                                      {row.source}
                                    </td>
                                    <td style={{ padding: '0.5rem 0.4rem', textAlign: 'right', fontWeight: 700, color: '#031B4E' }}>
                                      {formatInt(row.leads_count)}
                                    </td>
                                    <td style={{ padding: '0.5rem 0.4rem', textAlign: 'right', fontWeight: 700, color: '#1724A9' }}>
                                      {formatInt(row.signals_count)}
                                    </td>
                                    <td style={{ padding: '0.5rem 0.4rem' }}>
                                      <div style={{ display: 'flex', flexDirection: 'column', gap: '3px' }}>
                                        <div style={{ width: '100%', height: '5px', backgroundColor: '#EDF2F7', borderRadius: '2px', overflow: 'hidden' }} title={`Leads: ${row.leads_count}`}>
                                          <div style={{ width: `${leadWidth}%`, height: '100%', backgroundColor: '#031B4E' }} />
                                        </div>
                                        <div style={{ width: '100%', height: '5px', backgroundColor: '#EDF2F7', borderRadius: '2px', overflow: 'hidden' }} title={`Sinais: ${row.signals_count}`}>
                                          <div style={{ width: `${sigWidth}%`, height: '100%', backgroundColor: '#1724A9' }} />
                                        </div>
                                      </div>
                                    </td>
                                  </tr>
                                );
                              })}
                            </tbody>
                          </table>
                          <div style={{ display: 'flex', gap: '1rem', marginTop: '0.6rem', fontSize: '0.68rem', color: '#4A5568' }}>
                            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.3rem' }}>
                              <span style={{ width: '8px', height: '8px', borderRadius: '2px', backgroundColor: '#031B4E' }} /> Leads
                            </span>
                            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.3rem' }}>
                              <span style={{ width: '8px', height: '8px', borderRadius: '2px', backgroundColor: '#1724A9' }} /> Sinais
                            </span>
                          </div>
                        </div>
                      )}
                    </>
                  );
                })()}
              </div>

              {/* Card de Eficiência Serper.dev vs. Cache PostgreSQL */}
              <div style={{ backgroundColor: '#ffffff', padding: '1.25rem', borderRadius: '12px', border: '1px solid #e2e8f0', boxShadow: '0 1px 3px rgba(0,0,0,0.05)', display: 'flex', flexDirection: 'column', justifyContent: 'space-between', gap: '1rem' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '0.75rem' }}>
                  <div>
                    <h4 style={{ fontSize: '0.88rem', fontWeight: 700, color: '#0f172a', margin: 0 }}>
                      Eficiência de Custos Serper.dev vs. Cache {engineBadge.label}
                    </h4>
                    <span style={{ fontSize: '0.72rem', color: '#64748b' }}>
                      Poupança automática de créditos de pesquisa web via cache persistente
                    </span>
                  </div>
                  <span
                    style={{
                      fontSize: '0.68rem',
                      fontWeight: 700,
                      padding: '0.18rem 0.5rem',
                      borderRadius: '9999px',
                      whiteSpace: 'nowrap',
                      backgroundColor: leadSources?.serper_efficiency?.serper_configured ? '#dcfce7' : '#fef3c7',
                      color: leadSources?.serper_efficiency?.serper_configured ? '#166534' : '#92400e',
                    }}
                  >
                    {leadSources?.serper_efficiency?.serper_configured ? 'Serper API Ativa' : 'Sem Chave Serper'}
                  </span>
                </div>

                <div style={{ display: 'flex', alignItems: 'center', gap: '1.25rem', flexWrap: 'wrap', backgroundColor: '#f8fafc', padding: '1rem', borderRadius: '10px', border: '1px solid #e2e8f0' }}>
                  <SvgHitRateRing percentage={leadSources?.serper_efficiency?.cache_hit_rate_pct ?? 0} />

                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(120px, 1fr))', gap: '0.75rem', flex: 1 }}>
                    <div>
                      <div style={{ fontSize: '0.68rem', color: '#64748b', fontWeight: 600, textTransform: 'uppercase' }}>
                        Chamadas Serper Live
                      </div>
                      <div style={{ fontSize: '1.25rem', fontWeight: 800, color: '#0f172a' }}>
                        {formatInt(leadSources?.serper_efficiency?.serper_live_calls)}
                      </div>
                    </div>
                    <div>
                      <div style={{ fontSize: '0.68rem', color: '#64748b', fontWeight: 600, textTransform: 'uppercase' }}>
                        Cache Hits (DB)
                      </div>
                      <div style={{ fontSize: '1.25rem', fontWeight: 800, color: '#059669' }}>
                        {formatInt(leadSources?.serper_efficiency?.postgres_cache_hits)}
                      </div>
                    </div>
                    <div>
                      <div style={{ fontSize: '0.68rem', color: '#64748b', fontWeight: 600, textTransform: 'uppercase' }}>
                        Créditos Poupados
                      </div>
                      <div style={{ fontSize: '1.15rem', fontWeight: 800, color: '#047857' }}>
                        {formatInt(leadSources?.serper_efficiency?.credits_saved)}
                      </div>
                    </div>
                    <div>
                      <div style={{ fontSize: '0.68rem', color: '#64748b', fontWeight: 600, textTransform: 'uppercase' }}>
                        Saldo Estimado
                      </div>
                      <div style={{ fontSize: '1.15rem', fontWeight: 800, color: '#1e3a8a' }}>
                        {formatInt(leadSources?.serper_efficiency?.estimated_credits_remaining)}
                      </div>
                    </div>
                  </div>
                </div>

                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '0.45rem', fontSize: '0.72rem', color: '#475569', flexWrap: 'wrap' }}>
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
                    <Zap size={14} color="#d97706" />
                    Quota mensal: <strong>{formatInt(leadSources?.serper_efficiency?.monthly_quota)}</strong> • Queries em cache: <strong>{formatInt(leadSources?.serper_efficiency?.cached_queries_stored)}</strong>
                  </span>
                </div>
              </div>
            </div>
          </section>

          {/* =================================================================
              MÓDULO 3 — AUDITORIA DE FONTES DE CONTACTOS (DECISORES WATERFALL)
             ================================================================= */}
          <section style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
            <h3 style={{ fontSize: '0.92rem', fontWeight: 800, color: '#1e293b', textTransform: 'uppercase', letterSpacing: '0.04em', display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
              <UserCheck size={16} color="#4f46e5" />
              Módulo 3 — Auditoria de Fontes de Contactos (Decisores Waterfall)
            </h3>

            <div
              style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(auto-fit, minmax(360px, 1fr))',
                gap: '1rem',
              }}
            >
              {/* Breakdown das Fontes Waterfall */}
              <div style={{ backgroundColor: '#ffffff', padding: '1.25rem', borderRadius: '12px', border: '1px solid #e2e8f0', boxShadow: '0 1px 3px rgba(0,0,0,0.05)' }}>
                <div style={{ marginBottom: '0.85rem' }}>
                  <h4 style={{ fontSize: '0.88rem', fontWeight: 700, color: '#0f172a', margin: 0 }}>
                    Descoberta por Fonte Científica &amp; Corporativa
                  </h4>
                  <span style={{ fontSize: '0.72rem', color: '#64748b' }}>
                    ORCID, CrossRef (Autores I&amp;D), Pesquisa Web/LinkedIn e Website Corporativo
                  </span>
                </div>

                {!contacts?.source_breakdown || contacts.source_breakdown.length === 0 ? (
                  <div style={{ padding: '2rem 1rem', textAlign: 'center', color: '#94a3b8', fontSize: '0.8rem', backgroundColor: '#f8fafc', borderRadius: '8px' }}>
                    Nenhum decisor técnico enriquecido ainda.
                  </div>
                ) : (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.7rem' }}>
                    {contacts.source_breakdown.map((src) => {
                      const barW = maxContactCount > 0 ? Math.max(4, (src.contacts_count / maxContactCount) * 100) : 0;
                      return (
                        <div key={src.source} style={{ display: 'flex', flexDirection: 'column', gap: '0.24rem' }}>
                          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: '0.76rem' }}>
                            <span style={{ fontWeight: 700, color: '#1e293b' }}>{src.source}</span>
                            <span style={{ fontWeight: 700, color: '#0f172a' }}>
                              {formatInt(src.contacts_count)} contactos{' '}
                              <span style={{ color: '#64748b', fontWeight: 600 }}>
                                ({formatInt(src.leads_covered)} leads • {formatPct(src.pct)})
                              </span>
                            </span>
                          </div>
                          <div style={{ width: '100%', height: '8px', backgroundColor: '#eef2ff', borderRadius: '9999px', overflow: 'hidden' }}>
                            <div
                              style={{
                                width: `${barW}%`,
                                height: '100%',
                                backgroundColor: '#4f46e5',
                                borderRadius: '9999px',
                              }}
                            />
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              {/* Qualidade dos Emails + Leads sem Decisor Técnico */}
              <div style={{ backgroundColor: '#ffffff', padding: '1.25rem', borderRadius: '12px', border: '1px solid #e2e8f0', boxShadow: '0 1px 3px rgba(0,0,0,0.05)', display: 'flex', flexDirection: 'column', justifyContent: 'space-between', gap: '1rem' }}>
                <div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.75rem' }}>
                    <div>
                      <h4 style={{ fontSize: '0.88rem', fontWeight: 700, color: '#0f172a', margin: 0 }}>
                        Qualidade de Emails &amp; Cobertura de Decisores
                      </h4>
                      <span style={{ fontSize: '0.72rem', color: '#64748b' }}>
                        Total auditado: {formatInt(contacts?.email_quality?.total_contacts)} contactos de decisores
                      </span>
                    </div>
                    <MailCheck size={16} color="#059669" />
                  </div>

                  {/* Barra empilhada */}
                  <div style={{ width: '100%', height: '12px', backgroundColor: '#f1f5f9', borderRadius: '9999px', overflow: 'hidden', display: 'flex', marginBottom: '0.85rem' }}>
                    <div
                      style={{
                        width: `${Math.max(0, contacts?.email_quality?.verified_public?.pct ?? 0)}%`,
                        backgroundColor: '#059669',
                      }}
                      title={`verified_public: ${formatPct(contacts?.email_quality?.verified_public?.pct)}`}
                    />
                    <div
                      style={{
                        width: `${Math.max(0, contacts?.email_quality?.pattern_inferred_mx_ok?.pct ?? 0)}%`,
                        backgroundColor: '#2563eb',
                      }}
                      title={`pattern_inferred_mx_ok: ${formatPct(contacts?.email_quality?.pattern_inferred_mx_ok?.pct)}`}
                    />
                    <div
                      style={{
                        width: `${Math.max(0, contacts?.email_quality?.unverified?.pct ?? 0)}%`,
                        backgroundColor: '#f59e0b',
                      }}
                      title={`unverified: ${formatPct(contacts?.email_quality?.unverified?.pct)}`}
                    />
                  </div>

                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(95px, 1fr))', gap: '0.6rem' }}>
                    <div style={{ backgroundColor: '#ecfdf5', border: '1px solid #a7f3d0', borderRadius: '8px', padding: '0.55rem 0.65rem' }}>
                      <div style={{ fontSize: '0.65rem', fontWeight: 700, color: '#065f46' }}>verified_public</div>
                      <div style={{ fontSize: '1.05rem', fontWeight: 800, color: '#047857', marginTop: '0.15rem' }}>
                        {formatInt(contacts?.email_quality?.verified_public?.count)}
                      </div>
                      <div style={{ fontSize: '0.68rem', color: '#059669', fontWeight: 600 }}>
                        {formatPct(contacts?.email_quality?.verified_public?.pct)}
                      </div>
                    </div>

                    <div style={{ backgroundColor: '#eff6ff', border: '1px solid #bfdbfe', borderRadius: '8px', padding: '0.55rem 0.65rem' }}>
                      <div style={{ fontSize: '0.65rem', fontWeight: 700, color: '#1e3a8a' }}>pattern_mx_ok</div>
                      <div style={{ fontSize: '1.05rem', fontWeight: 800, color: '#1d4ed8', marginTop: '0.15rem' }}>
                        {formatInt(contacts?.email_quality?.pattern_inferred_mx_ok?.count)}
                      </div>
                      <div style={{ fontSize: '0.68rem', color: '#2563eb', fontWeight: 600 }}>
                        {formatPct(contacts?.email_quality?.pattern_inferred_mx_ok?.pct)}
                      </div>
                    </div>

                    <div style={{ backgroundColor: '#fffbeb', border: '1px solid #fde68a', borderRadius: '8px', padding: '0.55rem 0.65rem' }}>
                      <div style={{ fontSize: '0.65rem', fontWeight: 700, color: '#92400e' }}>unverified</div>
                      <div style={{ fontSize: '1.05rem', fontWeight: 800, color: '#b45309', marginTop: '0.15rem' }}>
                        {formatInt(contacts?.email_quality?.unverified?.count)}
                      </div>
                      <div style={{ fontSize: '0.68rem', color: '#d97706', fontWeight: 600 }}>
                        {formatPct(contacts?.email_quality?.unverified?.pct)}
                      </div>
                    </div>
                  </div>
                </div>

                {/* Indicador de Leads sem Decisor Técnico + Botão Rápido */}
                <div
                  style={{
                    backgroundColor: (contacts?.email_quality?.leads_without_technical_dm?.count ?? 0) > 0 ? '#fffbeb' : '#ecfdf5',
                    border: `1px solid ${(contacts?.email_quality?.leads_without_technical_dm?.count ?? 0) > 0 ? '#fde68a' : '#a7f3d0'}`,
                    borderRadius: '10px',
                    padding: '0.8rem 0.95rem',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: '0.75rem',
                    flexWrap: 'wrap',
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem' }}>
                    <UserX
                      size={20}
                      color={(contacts?.email_quality?.leads_without_technical_dm?.count ?? 0) > 0 ? '#d97706' : '#059669'}
                    />
                    <div>
                      <div style={{ fontSize: '0.78rem', fontWeight: 800, color: '#0f172a' }}>
                        {formatInt(contacts?.email_quality?.leads_without_technical_dm?.count)} leads sem decisor técnico atribuído (
                        {formatPct(contacts?.email_quality?.leads_without_technical_dm?.pct)})
                      </div>
                      <div style={{ fontSize: '0.7rem', color: '#64748b' }}>
                        Contas prioritárias para enriquecimento Waterfall manual ou revisão comercial
                      </div>
                    </div>
                  </div>

                  <button
                    type="button"
                    onClick={onNavigateToMissingDm}
                    style={{
                      backgroundColor: '#0f172a',
                      color: '#ffffff',
                      border: 'none',
                      borderRadius: '8px',
                      padding: '0.48rem 0.85rem',
                      fontSize: '0.76rem',
                      fontWeight: 700,
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: '0.35rem',
                      cursor: 'pointer',
                      whiteSpace: 'nowrap',
                    }}
                  >
                    Ver no Pipeline (missing_dm=1) <ArrowRight size={14} />
                  </button>
                </div>
              </div>
            </div>
          </section>

          {/* =================================================================
              MÓDULO 4 — SAÚDE & COBERTURA DAS BASES CIENTÍFICAS (MOTOR RAG)
             ================================================================= */}
          <section style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
            <h3 style={{ fontSize: '0.92rem', fontWeight: 800, color: '#1e293b', textTransform: 'uppercase', letterSpacing: '0.04em', display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
              <Cpu size={16} color="#059669" />
              Módulo 4 — Saúde &amp; Cobertura das Bases Científicas (Motor RAG)
            </h3>

            {/* KPIs de Qualidade RAG */}
            <div
              style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))',
                gap: '0.9rem',
              }}
            >
              <div style={{ backgroundColor: '#ffffff', padding: '1rem 1.15rem', borderRadius: '12px', border: '1px solid #e2e8f0' }}>
                <div style={{ fontSize: '0.7rem', fontWeight: 700, color: '#64748b', textTransform: 'uppercase' }}>
                  VIABLE_CANDIDATES %
                </div>
                <div style={{ fontSize: '1.5rem', fontWeight: 800, color: '#059669', marginTop: '0.2rem' }}>
                  {formatPct(scientific?.rag_quality?.viable_candidates_rate_pct)}
                </div>
                <div style={{ fontSize: '0.7rem', color: '#64748b' }}>
                  {formatInt(scientific?.rag_quality?.viable_candidates_count)} de {formatInt(scientific?.rag_quality?.total_rag_runs)} análises RAG
                </div>
              </div>

              <div style={{ backgroundColor: '#ffffff', padding: '1rem 1.15rem', borderRadius: '12px', border: '1px solid #e2e8f0' }}>
                <div style={{ fontSize: '0.7rem', fontWeight: 700, color: '#64748b', textTransform: 'uppercase' }}>
                  DOIs Únicos Validados
                </div>
                <div style={{ fontSize: '1.5rem', fontWeight: 800, color: '#1e3a8a', marginTop: '0.2rem' }}>
                  {formatInt(scientific?.rag_quality?.unique_dois_validated)}
                </div>
                <div style={{ fontSize: '0.7rem', color: '#64748b' }}>
                  Citações científicas verificadas
                </div>
              </div>

              <div style={{ backgroundColor: '#ffffff', padding: '1rem 1.15rem', borderRadius: '12px', border: '1px solid #e2e8f0' }}>
                <div style={{ fontSize: '0.7rem', fontWeight: 700, color: '#64748b', textTransform: 'uppercase' }}>
                  Compostos GHS Analisados
                </div>
                <div style={{ fontSize: '1.5rem', fontWeight: 800, color: '#0f172a', marginTop: '0.2rem' }}>
                  {formatInt(scientific?.rag_quality?.ghs_compounds_analyzed)}
                </div>
                <div style={{ fontSize: '0.7rem', color: '#64748b' }}>
                  Validação toxicológica PubChem / REACH
                </div>
              </div>

              <div style={{ backgroundColor: '#ffffff', padding: '1rem 1.15rem', borderRadius: '12px', border: '1px solid #e2e8f0' }}>
                <div style={{ fontSize: '0.7rem', fontWeight: 700, color: '#64748b', textTransform: 'uppercase' }}>
                  Bloqueios Anti-Contaminação
                </div>
                <div style={{ fontSize: '1.5rem', fontWeight: 800, color: '#d97706', marginTop: '0.2rem' }}>
                  {formatInt(scientific?.rag_quality?.substrate_sector_blocks_avoided)}
                </div>
                <div style={{ fontSize: '0.7rem', color: '#64748b' }}>
                  Evitados pelo validador substrato/setor
                </div>
              </div>
            </div>

            {/* Painel das 7 Bases Científicas */}
            <div
              style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(auto-fit, minmax(245px, 1fr))',
                gap: '0.9rem',
              }}
            >
              {(scientific?.databases || []).map((db) => {
                const statusLower = (db.status || '').toLowerCase();
                const isActive = statusLower === 'ativo' || statusLower === 'active' || statusLower === 'ok';
                const isAwaiting = statusLower.includes('awaiting') || statusLower.includes('credential');
                const isEpoOps = db.name.toLowerCase().includes('epo');

                const badgeBg = isActive ? '#dcfce7' : isAwaiting ? '#e2e8f0' : '#fef3c7';
                const badgeColor = isActive ? '#15803d' : isAwaiting ? '#334155' : '#b45309';
                const badgeBorder = isActive ? '#86efac' : isAwaiting ? '#94a3b8' : '#fde68a';
                const cardBorder = isEpoOps && isAwaiting ? '#94a3b8' : '#e2e8f0';
                const cardBg = isEpoOps && isAwaiting ? '#f8fafc' : '#ffffff';

                return (
                  <div
                    key={db.id || db.name}
                    style={{
                      backgroundColor: cardBg,
                      borderRadius: '12px',
                      border: `1px solid ${cardBorder}`,
                      padding: '1rem',
                      boxShadow: '0 1px 2px rgba(0,0,0,0.04)',
                      display: 'flex',
                      flexDirection: 'column',
                      gap: '0.65rem',
                    }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '0.5rem' }}>
                      <div style={{ fontWeight: 800, color: '#0f172a', fontSize: '0.88rem' }}>{db.name}</div>
                      <span
                        style={{
                          display: 'inline-flex',
                          alignItems: 'center',
                          gap: '0.25rem',
                          fontSize: '0.68rem',
                          fontWeight: 700,
                          padding: '0.15rem 0.48rem',
                          borderRadius: '9999px',
                          backgroundColor: badgeBg,
                          color: badgeColor,
                          border: `1px solid ${badgeBorder}`,
                          whiteSpace: 'nowrap',
                        }}
                      >
                        {isActive ? (
                          <CheckCircle2 size={11} />
                        ) : isAwaiting ? (
                          <KeyRound size={11} />
                        ) : (
                          <AlertCircle size={11} />
                        )}
                        {db.status}
                      </span>
                    </div>

                    {db.status_reason && (
                      <div style={{ fontSize: '0.7rem', color: isAwaiting ? '#475569' : '#64748b', lineHeight: 1.3 }}>
                        {db.status_reason}
                      </div>
                    )}

                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.5rem', paddingTop: '0.25rem', borderTop: '1px solid #f1f5f9' }}>
                      <div>
                        <div style={{ fontSize: '0.65rem', color: '#64748b', fontWeight: 600 }}>Docs / Compostos</div>
                        <div style={{ fontSize: '1.05rem', fontWeight: 800, color: '#0f172a' }}>
                          {formatInt(db.total_docs_compounds)}
                        </div>
                      </div>
                      <div>
                        <div style={{ fontSize: '0.65rem', color: '#64748b', fontWeight: 600 }}>Taxa Sucesso</div>
                        <div style={{ fontSize: '1.05rem', fontWeight: 800, color: isActive ? '#059669' : '#475569' }}>
                          {formatPct(db.success_rate_pct)}
                        </div>
                      </div>
                    </div>

                    <div style={{ width: '100%', height: '6px', backgroundColor: '#e2e8f0', borderRadius: '9999px', overflow: 'hidden' }}>
                      <div
                        style={{
                          width: `${Math.min(100, Math.max(0, db.success_rate_pct || 0))}%`,
                          height: '100%',
                          backgroundColor: isActive ? '#059669' : isAwaiting ? '#64748b' : '#d97706',
                        }}
                      />
                    </div>

                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.68rem', color: '#64748b' }}>
                      <span>
                        Consultas: <strong>{formatInt(db.queries_count)}</strong> ({formatInt(db.success_count)} ok)
                      </span>
                      <span>
                        Cache: <strong>{formatInt(db.cache_entries)}</strong>
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>

            {(!scientific?.databases || scientific.databases.length === 0) && (
              <div style={{ padding: '1.5rem', textAlign: 'center', color: '#94a3b8', fontSize: '0.82rem', backgroundColor: '#ffffff', borderRadius: '12px', border: '1px solid #e2e8f0' }}>
                <ShieldCheck size={20} style={{ marginBottom: '0.35rem', color: '#94a3b8' }} />
                <div>Sem dados das bases científicas carregados.</div>
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
};
