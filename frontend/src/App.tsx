import { useState, useEffect, useCallback, useMemo } from 'react';
import type { AnalysisProgress, EnrichmentProgress, Lead, LeadStats, ScanReport } from './types';
import { LeadDetailModal } from './components/LeadDetailModal';
import { ScientificLabTab } from './components/ScientificLabTab';
import { ExecutiveDashboard } from './components/ExecutiveDashboard';
import { ScienceIdeasTab } from './components/ScienceIdeasTab';
import { SolutionClustersTab } from './components/SolutionClustersTab';
import { downloadLeadsXlsx } from './utils/exportXlsx';
import { 
  Search, 
  RefreshCw, 
  TrendingUp, 
  ChevronRight,
  Kanban,
  Table as TableIcon,
  CheckCircle,
  FileCheck,
  Phone,
  Mail,
  FlaskConical,
  Briefcase,
  LayoutDashboard,
  Radio,
  X,
  AlertTriangle,
  Loader2,
  Users,
  UserX,
  Download,
  Layers
} from 'lucide-react';

export function App() {
  const [activeTab, setActiveTab] = useState<'dashboard' | 'viable' | 'no_solution' | 'ideas' | 'clusters' | 'lab'>('dashboard');
  const [leads, setLeads] = useState<Lead[]>([]);
  const [stats, setStats] = useState<LeadStats | null>(null);
  const [selectedLead, setSelectedLead] = useState<Lead | null>(null);
  const [searchTerm, setSearchTerm] = useState('');
  const [debouncedSearchTerm, setDebouncedSearchTerm] = useState('');
  const [visibleRowLimit, setVisibleRowLimit] = useState(60);
  const [selectedDirective, setSelectedDirective] = useState('');
  const [selectedUrgency, setSelectedUrgency] = useState('');
  const [selectedCountry, setSelectedCountry] = useState('');
  const [selectedQualification, setSelectedQualification] = useState('');
  const [selectedSignalOrigin, setSelectedSignalOrigin] = useState('');
  const [selectedPainMaturity, setSelectedPainMaturity] = useState<'' | 'Dor Explícita' | 'I&D Ativo / Histórico' | 'Pressão Regulatória'>('');
  const [openInnovationOnly, setOpenInnovationOnly] = useState(false);
  const [missingDmOnly, setMissingDmOnly] = useState(false);
  const [viewMode, setViewMode] = useState<'table' | 'kanban'>('table');
  const [isScanning, setIsScanning] = useState(false);
  const [isExportingXlsx, setIsExportingXlsx] = useState(false);
  const [scanReport, setScanReport] = useState<ScanReport | null>(null);
  const [analysisProgress, setAnalysisProgress] = useState<AnalysisProgress | null>(null);
  const [enrichmentProgress, setEnrichmentProgress] = useState<EnrichmentProgress | null>(null);

  useEffect(() => {
    setVisibleRowLimit(60);
  }, [leads]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedSearchTerm(searchTerm);
    }, 250);
    return () => window.clearTimeout(timer);
  }, [searchTerm]);

  const fetchLeads = useCallback(async () => {
    try {
      const params = new URLSearchParams();
      if (selectedDirective) params.append('directive', selectedDirective);
      if (selectedUrgency) params.append('urgency', selectedUrgency);
      if (selectedCountry) params.append('country', selectedCountry);
      if (selectedSignalOrigin) params.append('signal_origin', selectedSignalOrigin);
      if (debouncedSearchTerm) params.append('search', debouncedSearchTerm);
      if (missingDmOnly) params.append('missing_dm', '1');
      if (activeTab === 'viable') params.append('feasibility_bucket', 'viable');
      if (activeTab === 'no_solution') params.append('feasibility_bucket', 'no_solution');

      const res = await fetch(`http://127.0.0.1:8000/api/leads?${params.toString()}`);
      let data: Lead[] = await res.json();
      if (selectedQualification === 'Fria') {
        data = data.filter((l) => (l.lead_score || 0) >= 75);
      } else if (selectedQualification === 'Gelada') {
        data = data.filter((l) => (l.lead_score || 0) < 75);
      }
      setLeads(data);
    } catch (e) {
      console.error(e);
    }
  }, [activeTab, selectedDirective, selectedUrgency, selectedCountry, selectedQualification, selectedSignalOrigin, debouncedSearchTerm, missingDmOnly]);

  const painMaturityCounts = useMemo(() => {
    const counts = {
      all: leads.length,
      openInnovation: 0,
      'Dor Explícita': 0,
      'I&D Ativo / Histórico': 0,
      'Pressão Regulatória': 0,
    };
    for (const l of leads) {
      if (l.is_open_innovation) counts.openInnovation += 1;
      const k = (l.tipo_dor_lead || 'Pressão Regulatória') as 'Dor Explícita' | 'I&D Ativo / Histórico' | 'Pressão Regulatória';
      if (k in counts) counts[k] += 1;
      else counts['Pressão Regulatória'] += 1;
    }
    return counts;
  }, [leads]);

  const displayedLeads = useMemo(() => {
    let base = leads;
    if (openInnovationOnly) {
      base = base.filter((l) => Boolean(l.is_open_innovation));
    }
    if (selectedPainMaturity) {
      base = base.filter((l) => (l.tipo_dor_lead || 'Pressão Regulatória') === selectedPainMaturity);
    }
    return base;
  }, [leads, selectedPainMaturity, openInnovationOnly]);

  const filteredMetrics = useMemo(() => {
    const total = displayedLeads.length;
    const withDm = displayedLeads.filter((l) => {
      const cn = (l.contact_name || '').trim().toLowerCase();
      return cn !== '' && !cn.includes('por enriquecer');
    }).length;
    const pipelineValue = displayedLeads.reduce((sum, l) => sum + (Number(l.estimated_budget) || 0), 0);
    const approved = displayedLeads.filter((l) => Boolean(l.scientist_approved)).length;
    const proposals = displayedLeads.filter((l) => Boolean(l.proposal_generated)).length;
    return { total, withDm, pipelineValue, approved, proposals };
  }, [displayedLeads]);

  const fetchStats = useCallback(async () => {
    try {
      const res = await fetch('http://127.0.0.1:8000/api/leads/stats');
      const data = await res.json();
      setStats(data);
    } catch (e) {
      console.error(e);
    }
  }, []);

  const syncPendingAnalysis = useCallback(async (startIfPending: boolean) => {
    try {
      const res = await fetch('http://127.0.0.1:8000/api/leads/analysis-progress');
      const prog: AnalysisProgress = await res.json();
      setAnalysisProgress(prog);
      if (startIfPending && prog.pending_leads > 0 && !prog.running) {
        await fetch('http://127.0.0.1:8000/api/leads/analyze-pending', { method: 'POST' });
        const afterRes = await fetch('http://127.0.0.1:8000/api/leads/analysis-progress');
        const afterProg: AnalysisProgress = await afterRes.json();
        setAnalysisProgress(afterProg);
      }
    } catch (e) {
      console.error(e);
    }
  }, []);

  const syncEnrichmentProgress = useCallback(async (startIfPending: boolean) => {
    try {
      const res = await fetch('http://127.0.0.1:8000/api/leads/enrichment-progress');
      const prog: EnrichmentProgress = await res.json();
      setEnrichmentProgress(prog);
      if (startIfPending && prog.pending_waterfall > 0 && !prog.running) {
        await fetch('http://127.0.0.1:8000/api/leads/enrich-pending', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ force: false }),
        });
        const afterRes = await fetch('http://127.0.0.1:8000/api/leads/enrichment-progress');
        setEnrichmentProgress(await afterRes.json());
      }
    } catch (e) {
      console.error(e);
    }
  }, []);

  useEffect(() => {
    fetchLeads();
    fetchStats();
  }, [fetchLeads, fetchStats]);

  useEffect(() => {
    syncPendingAnalysis(true);
    syncEnrichmentProgress(true);
  }, [syncPendingAnalysis, syncEnrichmentProgress]);

  useEffect(() => {
    if (!analysisProgress || (!analysisProgress.running && analysisProgress.pending_leads === 0)) {
      return;
    }
    const timer = window.setInterval(() => {
      syncPendingAnalysis(false);
      fetchLeads();
      fetchStats();
    }, 2500);
    return () => window.clearInterval(timer);
  }, [analysisProgress?.running, analysisProgress?.pending_leads, syncPendingAnalysis, fetchLeads, fetchStats]);

  useEffect(() => {
    if (!enrichmentProgress || (!enrichmentProgress.running && enrichmentProgress.pending_waterfall === 0)) {
      return;
    }
    const timer = window.setInterval(() => {
      syncEnrichmentProgress(false);
      fetchLeads();
    }, 2500);
    return () => window.clearInterval(timer);
  }, [enrichmentProgress?.running, enrichmentProgress?.pending_waterfall, syncEnrichmentProgress, fetchLeads]);

  const handleEnrichPending = async () => {
    try {
      await fetch('http://127.0.0.1:8000/api/leads/enrich-pending', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ force: true }),
      });
      syncEnrichmentProgress(false);
    } catch (e) {
      console.error(e);
    }
  };

  const handleUpdateStatus = async (id: number, status: Lead['status']) => {
    try {
      await fetch(`http://127.0.0.1:8000/api/leads/${id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ status })
      });
      fetchLeads();
      fetchStats();
      if (selectedLead && selectedLead.id === id) {
        setSelectedLead({ ...selectedLead, status });
      }
    } catch (e) {
      console.error(e);
    }
  };

  const handleExportXlsx = async () => {
    setIsExportingXlsx(true);
    try {
      await downloadLeadsXlsx(
        {
          directive: selectedDirective,
          urgency: selectedUrgency,
          country: selectedCountry,
          signal_origin: selectedSignalOrigin,
          tipo_dor_lead: selectedPainMaturity || undefined,
          open_innovation: openInnovationOnly ? '1' : undefined,
          search: searchTerm,
          missing_dm: missingDmOnly ? '1' : undefined,
        },
        'Science351_Leads_Pipeline.xlsx'
      );
    } catch (e) {
      console.error(e);
      alert('Erro ao exportar ficheiro XLSX. Verifique se o servidor backend está ativo.');
    } finally {
      setIsExportingXlsx(false);
    }
  };

  const handleTriggerScan = async () => {
    setIsScanning(true);
    try {
      const res = await fetch('http://127.0.0.1:8000/api/leads/scan-now', { method: 'POST' });
      const data: ScanReport = await res.json();
      setScanReport(data);
      fetchLeads();
      fetchStats();
      syncPendingAnalysis(true);
      syncEnrichmentProgress(true);
    } catch (e) {
      console.error(e);
    } finally {
      setIsScanning(false);
    }
  };

  const pipelineStages: Lead['status'][] = [
    'Novo',
    'Qualificado',
    'Em Análise Técnica',
    'RAG Gerado',
    'Reunião Agendada'
  ];

  const navBtnStyle = (active: boolean): React.CSSProperties => ({
    backgroundColor: active ? '#1724A9' : 'transparent',
    color: active ? '#FFFFFF' : '#C5CDE0',
    border: 'none',
    padding: '0.42rem 0.72rem',
    borderRadius: '2px',
    fontSize: '0.72rem',
    fontWeight: 700,
    fontFamily: "'Ubuntu', sans-serif",
    textTransform: 'uppercase',
    letterSpacing: '0.05em',
    display: 'flex',
    alignItems: 'center',
    gap: '0.35rem',
    cursor: 'pointer',
    whiteSpace: 'nowrap',
  });

  return (
    <div style={{ minHeight: '100vh', backgroundColor: '#F4F8FF', display: 'flex', flexDirection: 'column' }}>
      
      {/* Top Navbar (Linha Única · Identidade Oficial Science351.pt) */}
      <header style={{
        backgroundColor: '#000000',
        color: '#ffffff',
        padding: '0.6rem clamp(0.85rem, 1.8vw, 1.5rem)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        flexWrap: 'nowrap',
        gap: '0.75rem',
        borderBottom: '3px solid #1724A9',
        overflowX: 'auto'
      }}>
        <div
          title="Science 351 — Operação Comercial & I&D Assistida por IA"
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: '0.65rem',
            flexShrink: 0
          }}
        >
          <img
            src="/science351-logo.png"
            alt="Science 351"
            style={{
              height: '36px',
              width: '36px',
              objectFit: 'contain',
              borderRadius: '2px',
              display: 'block'
            }}
          />
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexWrap: 'nowrap', flexShrink: 0 }}>
          <div style={{ display: 'flex', backgroundColor: '#00062A', padding: '0.2rem', borderRadius: '2px', border: '1px solid #1E2B58', gap: '0.15rem', flexWrap: 'nowrap' }}>
            <button onClick={() => setActiveTab('dashboard')} style={navBtnStyle(activeTab === 'dashboard')}>
              <LayoutDashboard size={13} /> Dashboard
            </button>
            <button onClick={() => setActiveTab('viable')} style={navBtnStyle(activeTab === 'viable')}>
              <Briefcase size={13} /> Com Solução ({stats?.viable_leads_count ?? 0})
            </button>
            <button onClick={() => setActiveTab('no_solution')} style={navBtnStyle(activeTab === 'no_solution')}>
              <AlertTriangle size={13} /> Sem Solução ({stats?.no_solution_leads_count ?? 0})
            </button>
            <button onClick={() => setActiveTab('ideas')} style={navBtnStyle(activeTab === 'ideas')}>
              <Radio size={13} /> Ideias ({stats?.ideas_count ?? 0})
            </button>
            <button onClick={() => setActiveTab('clusters')} style={navBtnStyle(activeTab === 'clusters')}>
              <Layers size={13} /> Clusters
            </button>
            <button onClick={() => setActiveTab('lab')} style={navBtnStyle(activeTab === 'lab')}>
              <FlaskConical size={13} /> Lab I&amp;D
            </button>
          </div>

          <button
            onClick={handleTriggerScan}
            disabled={isScanning}
            title="Executar Varredura de Sinais"
            style={{
              backgroundColor: 'transparent',
              color: '#FFFFFF',
              border: '1px solid #3368C6',
              padding: '0.42rem 0.78rem',
              borderRadius: '2px',
              fontSize: '0.72rem',
              fontWeight: 700,
              fontFamily: "'Ubuntu', sans-serif",
              textTransform: 'uppercase',
              letterSpacing: '0.06em',
              display: 'flex',
              alignItems: 'center',
              gap: '0.35rem',
              cursor: isScanning ? 'not-allowed' : 'pointer',
              whiteSpace: 'nowrap'
            }}
          >
            <RefreshCw size={13} color="#3368C6" />
            {isScanning ? 'A prospecionar...' : 'Prospeção'}
          </button>

          <button
            onClick={handleEnrichPending}
            disabled={Boolean(enrichmentProgress?.running)}
            title="Enriquecer Decisores (Motor Waterfall: Wikidata, Website, ORCID, EuropePMC, CrossRef, GitHub, Google News, MX DNS)"
            style={{
              backgroundColor: '#1724A9',
              color: '#FFFFFF',
              border: '1px solid #1724A9',
              padding: '0.42rem 0.78rem',
              borderRadius: '2px',
              fontSize: '0.72rem',
              fontWeight: 700,
              fontFamily: "'Ubuntu', sans-serif",
              textTransform: 'uppercase',
              letterSpacing: '0.06em',
              display: 'flex',
              alignItems: 'center',
              gap: '0.35rem',
              cursor: enrichmentProgress?.running ? 'wait' : 'pointer',
              whiteSpace: 'nowrap'
            }}
          >
            <Users size={13} />
            {enrichmentProgress?.running
              ? `Qualificação: ${enrichmentProgress.current_company || '...'}`
              : 'Qualificação'}
          </button>
        </div>
      </header>

      {/* Main Container */}
      <main style={{ padding: '1.5rem clamp(1rem, 2vw, 1.75rem)', maxWidth: '1640px', margin: '0 auto', width: '100%', boxSizing: 'border-box' }}>
        {activeTab === 'dashboard' ? (
          <ExecutiveDashboard
            onNavigateToMissingDm={() => {
              setMissingDmOnly(true);
              setActiveTab('viable');
            }}
            onNavigateToPipeline={() => {
              setMissingDmOnly(false);
              setActiveTab('viable');
            }}
          />
        ) : activeTab === 'ideas' ? (
          <ScienceIdeasTab
            existingLeads={leads}
            onRefreshGlobal={() => {
              fetchLeads();
              fetchStats();
            }}
          />
        ) : activeTab === 'clusters' ? (
          <SolutionClustersTab
            onOpenLeadById={async (leadId) => {
              try {
                const res = await fetch(`http://127.0.0.1:8000/api/leads/${leadId}`);
                if (res.ok) {
                  const fullLead: Lead = await res.json();
                  setSelectedLead(fullLead);
                }
              } catch (e) {
                console.error(e);
              }
            }}
            onRefreshGlobal={() => {
              fetchLeads();
              fetchStats();
            }}
          />
        ) : activeTab === 'lab' ? (
          <ScientificLabTab />
        ) : (
          <>
        
        {/* Relatório da Última Varredura Multi-Sinal */}
        {scanReport && (
          <div style={{
            backgroundColor: '#ecfdf5',
            border: '1px solid #6ee7b7',
            borderRadius: '12px',
            padding: '1rem 1.25rem',
            marginBottom: '1.5rem',
            display: 'flex',
            flexDirection: 'column',
            gap: '0.6rem'
          }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', color: '#065f46', fontWeight: 700, fontSize: '0.92rem' }}>
                <Radio size={17} color="#059669" />
                {scanReport.message}
              </div>
              <button onClick={() => setScanReport(null)} style={{ background: 'none', border: 'none', color: '#047857', cursor: 'pointer' }}>
                <X size={16} />
              </button>
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '0.5rem' }}>
              {scanReport.sources_audit.map((s, idx) => {
                const statusColor =
                  s.status === 'ok'
                    ? '#059669'
                    : s.status === 'awaiting_credentials' ||
                      s.status === 'blocked_antibot' ||
                      s.status === 'unreachable_timeout'
                    ? '#d97706'
                    : '#dc2626';
                const statusLabel =
                  s.status === 'awaiting_credentials'
                    ? 'A aguardar chave (.env)'
                    : s.status === 'blocked_antibot'
                    ? 'Bloqueado (anti-bot — usar Serper)'
                    : s.status === 'unreachable_timeout'
                    ? 'Timeout / inacessível (usar Serper)'
                    : `Estado: ${s.status}`;
                return (
                  <div key={idx} style={{ backgroundColor: '#ffffff', padding: '0.45rem 0.65rem', borderRadius: '6px', border: '1px solid #bbf7d0', fontSize: '0.73rem' }}>
                    <div style={{ fontWeight: 700, color: '#0f172a' }}>{s.source}</div>
                    <div style={{ color: statusColor }}>
                      {statusLabel} • {s.count} sinais
                    </div>
                    {s.message && <div style={{ color: '#64748b', fontSize: '0.68rem' }}>{s.message}</div>}
                  </div>
                );
              })}
            </div>
            {scanReport.agency_market_signals && scanReport.agency_market_signals.length > 0 && (
              <div style={{ marginTop: '0.65rem', padding: '0.55rem 0.75rem', backgroundColor: '#fffbeb', borderRadius: '6px', border: '1px solid #fde68a', fontSize: '0.74rem' }}>
                <div style={{ fontWeight: 700, color: '#92400e', marginBottom: '0.35rem' }}>
                  Sinais Confidenciais de Consultoras ({scanReport.agency_market_signals.length} vagas Hays / Michael Page sem cliente público):
                </div>
                <ul style={{ margin: 0, paddingLeft: '1.1rem', color: '#78350f', display: 'grid', gap: '0.2rem' }}>
                  {scanReport.agency_market_signals.slice(0, 8).map((sig, i) => (
                    <li key={i}>
                      <strong>{sig.source_name || 'Consultora'}</strong>: {sig.title}
                      {sig.sector_hint ? ` • ${sig.sector_hint}` : ''}
                      {sig.city ? ` (${sig.city})` : ''}
                      {sig.source_url && (
                        <>
                          {' '}
                          — <a href={sig.source_url} target="_blank" rel="noreferrer" style={{ color: '#b45309', textDecoration: 'underline' }}>ver vaga</a>
                        </>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        {/* Barra de Progresso Automático da Pesquisa Científica Multi-Fonte */}
        {analysisProgress && (analysisProgress.running || analysisProgress.pending_leads > 0) && (
          <div style={{
            backgroundColor: '#eff6ff',
            border: '1px solid #93c5fd',
            borderRadius: '10px',
            padding: '0.75rem 1.15rem',
            marginBottom: '1.25rem',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: '1rem',
            flexWrap: 'wrap'
          }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', color: '#1e3a8a', fontSize: '0.84rem', fontWeight: 600 }}>
              <Loader2 size={16} color="#2563eb" className="spin" />
              <span>
                Pesquisa científica multi-fonte em execução automática:{' '}
                <strong>{analysisProgress.analyzed_leads} / {analysisProgress.total_leads}</strong> leads calculadas
                {analysisProgress.current_company ? ` • a analisar: ${analysisProgress.current_company}` : ''}
              </span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', minWidth: '180px' }}>
              <div style={{ flex: 1, height: '8px', backgroundColor: '#dbeafe', borderRadius: '999px', overflow: 'hidden' }}>
                <div style={{
                  width: `${analysisProgress.total_leads > 0 ? Math.round((analysisProgress.analyzed_leads / analysisProgress.total_leads) * 100) : 0}%`,
                  height: '100%',
                  backgroundColor: '#2563eb',
                  transition: 'width 0.3s ease'
                }} />
              </div>
              <span style={{ fontSize: '0.75rem', fontWeight: 700, color: '#1d4ed8' }}>
                {analysisProgress.total_leads > 0 ? Math.round((analysisProgress.analyzed_leads / analysisProgress.total_leads) * 100) : 0}%
              </span>
            </div>
          </div>
        )}

        {/* Barra de Progresso Waterfall Clay-like de Descoberta de Decisores */}
        {enrichmentProgress && enrichmentProgress.running && (
          <div style={{
            backgroundColor: '#f0f9ff',
            border: '1px solid #7dd3fc',
            borderRadius: '10px',
            padding: '0.65rem 1.15rem',
            marginBottom: '1rem',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: '1rem',
            flexWrap: 'wrap'
          }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.55rem', color: '#0c4a6e', fontSize: '0.82rem', fontWeight: 600 }}>
              <Users size={16} color="#0284c7" />
              <span>
                Waterfall de Decisores (estilo Clay) em execução:{' '}
                <strong>{enrichmentProgress.with_decision_maker} / {enrichmentProgress.total_leads}</strong> leads com decisor
                {enrichmentProgress.current_company ? ` • a enriquecer: ${enrichmentProgress.current_company}` : ''}
              </span>
            </div>
          </div>
        )}

        {/* KPI Stats Row (Reativo ao separador e a todos os filtros ativos · Estilo Science351.pt) */}
        <div style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))',
          gap: '1rem',
          marginBottom: '1.25rem'
        }}>
          <div style={{ backgroundColor: '#FFFFFF', padding: '1.1rem 1.25rem', borderRadius: '2px', border: '1px solid #E4E4E4', borderTop: '3px solid #1724A9' }}>
            <div className="s351-eyebrow" style={{ fontSize: '0.7rem', color: '#656565' }}>
              Leads Filtradas {selectedCountry ? `(${selectedCountry})` : ''}
            </div>
            <div style={{ fontSize: '1.75rem', fontWeight: 700, color: '#031B4E', marginTop: '0.25rem', fontFamily: "'Ubuntu', sans-serif" }}>
              {filteredMetrics.total.toLocaleString('pt-PT')}
            </div>
            <div style={{ fontSize: '0.74rem', color: '#1724A9', marginTop: '0.25rem', display: 'flex', alignItems: 'center', gap: '0.25rem', fontWeight: 500 }}>
              <TrendingUp size={13} /> {filteredMetrics.withDm.toLocaleString('pt-PT')} com decisor identificado
            </div>
          </div>

          <div style={{ backgroundColor: '#FFFFFF', padding: '1.1rem 1.25rem', borderRadius: '2px', border: '1px solid #E4E4E4', borderTop: '3px solid #031B4E' }}>
            <div className="s351-eyebrow" style={{ fontSize: '0.7rem', color: '#656565' }}>Pipeline de Projetos</div>
            <div style={{ fontSize: '1.75rem', fontWeight: 700, color: '#1724A9', marginTop: '0.25rem', fontFamily: "'Ubuntu', sans-serif" }}>
              €{filteredMetrics.pipelineValue.toLocaleString('pt-PT', { maximumFractionDigits: 0 })}
            </div>
            <div style={{ fontSize: '0.74rem', color: '#656565', marginTop: '0.25rem' }}>
              Orçamentação paramétrica filtrada
            </div>
          </div>

          <div style={{ backgroundColor: '#FFFFFF', padding: '1.1rem 1.25rem', borderRadius: '2px', border: '1px solid #E4E4E4', borderTop: '3px solid #3368C6' }}>
            <div className="s351-eyebrow" style={{ fontSize: '0.7rem', color: '#656565' }}>Validação Cientistas</div>
            <div style={{ fontSize: '1.75rem', fontWeight: 700, color: '#031B4E', marginTop: '0.25rem', fontFamily: "'Ubuntu', sans-serif" }}>
              {filteredMetrics.approved.toLocaleString('pt-PT')} / {filteredMetrics.total.toLocaleString('pt-PT')}
            </div>
            <div style={{ fontSize: '0.74rem', color: '#3368C6', marginTop: '0.25rem', display: 'flex', alignItems: 'center', gap: '0.25rem', fontWeight: 500 }}>
              <CheckCircle size={13} /> Homologação de rotas (Fase 3)
            </div>
          </div>

          <div style={{ backgroundColor: '#FFFFFF', padding: '1.1rem 1.25rem', borderRadius: '2px', border: '1px solid #E4E4E4', borderTop: '3px solid #000000' }}>
            <div className="s351-eyebrow" style={{ fontSize: '0.7rem', color: '#656565' }}>Propostas CPQ Emitidas</div>
            <div style={{ fontSize: '1.75rem', fontWeight: 700, color: '#031B4E', marginTop: '0.25rem', fontFamily: "'Ubuntu', sans-serif" }}>
              {filteredMetrics.proposals.toLocaleString('pt-PT')}
            </div>
            <div style={{ fontSize: '0.74rem', color: '#656565', marginTop: '0.25rem', display: 'flex', alignItems: 'center', gap: '0.25rem' }}>
              <FileCheck size={13} color="#1724A9" />{' '}
              {selectedCountry === 'ES'
                ? 'Enquadramento Art. 35 LIS (ES)'
                : selectedCountry === 'CH'
                ? 'Enquadramento Bilateral CH (Innosuisse + ANI / Eurostars)'
                : selectedCountry === 'PT'
                ? 'Simulação fiscal SIFIDE II (PT)'
                : 'Enquadramento fiscal multi-país'}
            </div>
          </div>
        </div>

        {/* Filter & Controls Bar (Linha Única Compacta · Science351.pt) */}
        <div style={{
          backgroundColor: '#FFFFFF',
          borderRadius: '2px',
          padding: '0.5rem 0.65rem',
          border: '1px solid #E4E4E4',
          display: 'flex',
          flexWrap: 'nowrap',
          alignItems: 'center',
          gap: '0.35rem',
          overflowX: 'auto',
          marginBottom: '1rem'
        }}>
          <div style={{ position: 'relative', flex: '1 1 150px', minWidth: '130px' }}>
            <input
              type="text"
              className="crm-filter-control"
              placeholder="Pesquisar empresa, decisor..."
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              style={{ width: '100%', height: '34px', fontSize: '0.75rem', paddingLeft: '1.75rem', paddingRight: '0.45rem' }}
            />
            <Search size={13} color="#8A91AC" style={{ position: 'absolute', left: '0.55rem', top: '50%', transform: 'translateY(-50%)', pointerEvents: 'none' }} />
          </div>

          <select
            className="crm-filter-control"
            value={selectedDirective}
            onChange={(e) => setSelectedDirective(e.target.value)}
            style={{ width: '100px', flexShrink: 0, height: '34px', fontSize: '0.74rem', padding: '0.3rem 0.35rem' }}
          >
            <option value="">Diretivas</option>
            <option value="PPWR">PPWR (Embalagens)</option>
            <option value="REACH">REACH (Químicos/SVHC)</option>
            <option value="ESPR">ESPR (Ecodesign)</option>
            <option value="CSRD">CSRD (Reporte ESG)</option>
          </select>

          <select
            className="crm-filter-control"
            value={selectedUrgency}
            onChange={(e) => setSelectedUrgency(e.target.value)}
            style={{ width: '98px', flexShrink: 0, height: '34px', fontSize: '0.74rem', padding: '0.3rem 0.35rem' }}
          >
            <option value="">Urgências</option>
            <option value="Crítica">Crítica</option>
            <option value="Alta">Alta</option>
            <option value="Média">Média</option>
          </select>

          <select
            aria-label="Filtrar por Qualificação"
            className="crm-filter-control"
            value={selectedQualification}
            onChange={(e) => setSelectedQualification(e.target.value)}
            style={{ width: '106px', flexShrink: 0, height: '34px', fontSize: '0.74rem', padding: '0.3rem 0.35rem' }}
          >
            <option value="">Qualificação</option>
            <option value="Fria">Lead Fria (≥ 75)</option>
            <option value="Gelada">Lead Gelada (&lt; 75)</option>
          </select>

          <select
            aria-label="Filtrar por País"
            className="crm-filter-control"
            value={selectedCountry}
            onChange={(e) => setSelectedCountry(e.target.value)}
            style={{ width: '108px', flexShrink: 0, height: '34px', fontSize: '0.74rem', padding: '0.3rem 0.35rem' }}
          >
            <option value="">Países</option>
            <option value="PT">Portugal ({stats?.by_country?.PT ?? 0})</option>
            <option value="ES">Espanha ({stats?.by_country?.ES ?? 0})</option>
            <option value="CH">Suíça ({stats?.by_country?.CH ?? 0})</option>
          </select>

          <select
            className="crm-filter-control"
            value={selectedSignalOrigin}
            onChange={(e) => setSelectedSignalOrigin(e.target.value)}
            style={{ width: '122px', flexShrink: 0, height: '34px', fontSize: '0.74rem', padding: '0.3rem 0.35rem' }}
          >
            <option value="">Fontes de Sinal</option>
            {(stats?.by_signal_source && stats.by_signal_source.length > 0
              ? stats.by_signal_source
              : [
                  { source: 'Seed List PT', leads_count: 0 },
                  { source: 'Relatórios ESG/PDFs', leads_count: 0 },
                  { source: 'PRR / Portugal 2030', leads_count: 0 },
                  { source: 'Serper.dev', leads_count: 0 },
                  { source: 'Vagas Técnicas (LinkedIn/Net-Empregos)', leads_count: 0 },
                  { source: 'CORDIS UE', leads_count: 0 },
                ]
            ).map((item) => (
              <option key={item.source} value={item.source}>
                {item.source} ({item.leads_count})
              </option>
            ))}
          </select>

          <button
            type="button"
            onClick={() => setMissingDmOnly((prev) => !prev)}
            title="Filtrar apenas leads sem decisor técnico atribuído (missing_dm=1)"
            style={{
              height: '34px',
              padding: '0 0.5rem',
              borderRadius: '2px',
              border: `1px solid ${missingDmOnly ? '#1724A9' : '#CCCCCC'}`,
              backgroundColor: missingDmOnly ? '#EEF2FF' : '#FFFFFF',
              color: missingDmOnly ? '#1724A9' : '#32373C',
              fontSize: '0.73rem',
              fontWeight: 700,
              display: 'inline-flex',
              alignItems: 'center',
              gap: '0.25rem',
              cursor: 'pointer',
              whiteSpace: 'nowrap',
              flexShrink: 0
            }}
          >
            <UserX size={12} color={missingDmOnly ? '#1724A9' : '#656565'} />
            Sem Decisor
            {missingDmOnly && <X size={11} />}
          </button>

          {/* View Mode Toggle */}
          <div style={{ display: 'flex', alignItems: 'center', backgroundColor: '#F4F8FF', padding: '0.15rem', borderRadius: '2px', border: '1px solid #E4E4E4', flexShrink: 0, height: '34px', boxSizing: 'border-box' }}>
            <button
              onClick={() => setViewMode('table')}
              style={{
                backgroundColor: viewMode === 'table' ? '#1724A9' : 'transparent',
                color: viewMode === 'table' ? '#FFFFFF' : '#656565',
                border: 'none',
                borderRadius: '2px',
                fontWeight: 700,
                cursor: 'pointer',
                padding: '0.24rem 0.48rem',
                display: 'flex',
                alignItems: 'center',
                gap: '0.25rem',
                fontSize: '0.72rem',
                whiteSpace: 'nowrap'
              }}
            >
              <TableIcon size={12} /> Tabela
            </button>
            <button
              onClick={() => setViewMode('kanban')}
              style={{
                backgroundColor: viewMode === 'kanban' ? '#1724A9' : 'transparent',
                color: viewMode === 'kanban' ? '#FFFFFF' : '#656565',
                border: 'none',
                borderRadius: '2px',
                fontWeight: 700,
                cursor: 'pointer',
                padding: '0.24rem 0.48rem',
                display: 'flex',
                alignItems: 'center',
                gap: '0.25rem',
                fontSize: '0.72rem',
                whiteSpace: 'nowrap'
              }}
            >
              <Kanban size={12} /> Kanban
            </button>
          </div>

          <button
            onClick={handleExportXlsx}
            disabled={isExportingXlsx || leads.length === 0}
            title="Exportar todas as leads filtradas + dossiês completos (Abrir Ciclo) para Excel (.xlsx)"
            style={{
              backgroundColor: isExportingXlsx ? '#8A91AC' : '#031B4E',
              color: '#FFFFFF',
              border: 'none',
              borderRadius: '2px',
              fontWeight: 700,
              fontFamily: "'Ubuntu', sans-serif",
              textTransform: 'uppercase',
              letterSpacing: '0.04em',
              cursor: isExportingXlsx || leads.length === 0 ? 'not-allowed' : 'pointer',
              opacity: leads.length === 0 ? 0.55 : 1,
              height: '34px',
              padding: '0 0.6rem',
              display: 'flex',
              alignItems: 'center',
              gap: '0.3rem',
              fontSize: '0.71rem',
              whiteSpace: 'nowrap',
              flexShrink: 0
            }}
          >
            {isExportingXlsx ? <Loader2 size={12} className="spin" /> : <Download size={12} />}
            {isExportingXlsx ? 'A gerar...' : 'XLSX'}
          </button>
        </div>

        {/* Filtros Rápidos por Maturidade da Dor (tipo_dor_lead) */}
        <div style={{
          display: 'flex',
          flexWrap: 'wrap',
          alignItems: 'center',
          gap: '0.4rem',
          marginBottom: '0.85rem',
        }}>
          <span style={{ fontSize: '0.7rem', fontWeight: 700, color: '#031B4E', textTransform: 'uppercase', letterSpacing: '0.04em', marginRight: '0.15rem', fontFamily: "'Ubuntu', sans-serif" }}>
            Maturidade da Dor:
          </span>
          {(
            [
              { key: '', label: 'Todas', count: painMaturityCounts.all, color: '#031B4E', bg: '#F4F8FF', border: '#C7D7FE' },
              { key: 'Dor Explícita', label: 'Dor Explícita • Quente', count: painMaturityCounts['Dor Explícita'], color: '#B91C1C', bg: '#FEF2F2', border: '#FECACA' },
              { key: 'I&D Ativo / Histórico', label: 'I&D Ativo / Histórico • Morna', count: painMaturityCounts['I&D Ativo / Histórico'], color: '#1D4ED8', bg: '#EFF6FF', border: '#BFDBFE' },
              { key: 'Pressão Regulatória', label: 'Pressão Regulatória • Fria', count: painMaturityCounts['Pressão Regulatória'], color: '#475569', bg: '#F1F5F9', border: '#CBD5E1' },
            ] as const
          ).map((pill) => {
            const active = selectedPainMaturity === pill.key;
            return (
              <button
                key={pill.key || 'all'}
                type="button"
                onClick={() => {
                  setSelectedPainMaturity(pill.key);
                  setVisibleRowLimit(60);
                }}
                style={{
                  fontSize: '0.72rem',
                  fontWeight: 700,
                  padding: '0.26rem 0.65rem',
                  borderRadius: '2px',
                  border: active ? `1.5px solid ${pill.color}` : `1px solid ${pill.border}`,
                  backgroundColor: active ? pill.color : pill.bg,
                  color: active ? '#FFFFFF' : pill.color,
                  cursor: 'pointer',
                  transition: 'all 0.15s',
                }}
              >
                {pill.label} ({pill.count})
              </button>
            );
          })}
          <button
            type="button"
            onClick={() => {
              setOpenInnovationOnly((prev) => !prev);
              setVisibleRowLimit(60);
            }}
            title="Filtrar apenas leads com Desafio de Inovação Aberta Ativo"
            style={{
              fontSize: '0.72rem',
              fontWeight: 700,
              padding: '0.26rem 0.68rem',
              borderRadius: '2px',
              border: openInnovationOnly ? '1.5px solid #6D28D9' : '1px solid #DDD6FE',
              backgroundColor: openInnovationOnly ? '#6D28D9' : '#F5F3FF',
              color: openInnovationOnly ? '#FFFFFF' : '#6D28D9',
              cursor: 'pointer',
              display: 'inline-flex',
              alignItems: 'center',
              gap: '0.3rem',
              transition: 'all 0.15s',
            }}
          >
            🚀 Inovação Aberta ({painMaturityCounts.openInnovation})
            {openInnovationOnly && <X size={11} />}
          </button>
        </div>

        {/* Table View (Carregamento Progressivo Contínuo · Science351.pt) */}
        {viewMode === 'table' ? (() => {
          const visibleLeads = displayedLeads.slice(0, visibleRowLimit);

          return (
          <div
            onScroll={(e) => {
              const el = e.currentTarget;
              if (
                visibleRowLimit < displayedLeads.length &&
                el.scrollHeight - el.scrollTop - el.clientHeight < 600
              ) {
                setVisibleRowLimit((prev) => Math.min(displayedLeads.length, prev + 80));
              }
            }}
            style={{
            backgroundColor: '#FFFFFF',
            borderRadius: '2px',
            border: '1px solid #E4E4E4',
            overflowX: 'auto',
            overflowY: 'auto',
            overflowAnchor: 'none',
            maxHeight: '72vh'
          }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left', fontSize: '0.82rem' }}>
              <thead style={{ position: 'sticky', top: 0, zIndex: 3, backgroundColor: '#031B4E' }}>
                <tr style={{ backgroundColor: '#031B4E', borderBottom: '2px solid #1724A9', color: '#FFFFFF', fontWeight: 700, fontSize: '0.68rem', fontFamily: "'Ubuntu', sans-serif", textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                  <th style={{ padding: '0.7rem 0.55rem', minWidth: '155px' }}>Empresa / Indústria</th>
                  <th style={{ padding: '0.7rem 0.5rem', minWidth: '155px' }}>Decisor Técnico</th>
                  <th style={{ padding: '0.7rem 0.45rem', minWidth: '90px' }}>Sinal</th>
                  <th style={{ padding: '0.7rem 0.45rem', minWidth: '90px' }}>Solução</th>
                  <th style={{ padding: '0.7rem 0.45rem', minWidth: '120px' }}>Custo (1–5)</th>
                  <th style={{ padding: '0.7rem 0.45rem', minWidth: '86px' }}>Validação</th>
                  <th style={{ padding: '0.7rem 0.45rem', minWidth: '82px' }}>CPQ</th>
                  <th style={{ padding: '0.7rem 0.45rem', minWidth: '80px' }}>Estado</th>
                  <th style={{
                    padding: '0.7rem 0.55rem',
                    textAlign: 'right',
                    whiteSpace: 'nowrap',
                    backgroundColor: '#031B4E'
                  }}>Ação</th>
                </tr>
              </thead>
              <tbody>
                {visibleLeads.map((l) => (
                  <tr 
                    key={l.id}
                    className="crm-table-row"
                    style={{ borderBottom: '1px solid #f1f5f9', transition: 'background-color 0.15s' }}
                  >
                    <td style={{ padding: '0.85rem 0.75rem', maxWidth: '230px', verticalAlign: 'top' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', flexWrap: 'wrap' }}>
                        <span style={{ fontWeight: 700, color: '#0f172a', lineHeight: 1.3 }}>{l.company_name}</span>
                        {(() => {
                          const pt = l.tipo_dor_lead || 'Pressão Regulatória';
                          const isHot = pt === 'Dor Explícita';
                          const isWarm = pt === 'I&D Ativo / Histórico';
                          return (
                            <span style={{
                              fontSize: '0.62rem',
                              fontWeight: 700,
                              padding: '0.08rem 0.4rem',
                              borderRadius: '2px',
                              whiteSpace: 'nowrap',
                              backgroundColor: isHot ? '#FEF2F2' : isWarm ? '#EFF6FF' : '#F1F5F9',
                              color: isHot ? '#B91C1C' : isWarm ? '#1D4ED8' : '#475569',
                              border: `1px solid ${isHot ? '#FECACA' : isWarm ? '#BFDBFE' : '#CBD5E1'}`,
                            }}>
                              {isHot ? 'Dor Explícita • Quente' : isWarm ? 'I&D Ativo • Morna' : 'Pressão Regulatória • Fria'}
                            </span>
                          );
                        })()}
                        {l.is_open_innovation && (
                          <span
                            title={l.open_innovation_challenge?.title || 'Desafio de Inovação Aberta Ativo'}
                            style={{
                              fontSize: '0.62rem',
                              fontWeight: 800,
                              padding: '0.08rem 0.42rem',
                              borderRadius: '2px',
                              whiteSpace: 'nowrap',
                              backgroundColor: '#F5F3FF',
                              color: '#6D28D9',
                              border: '1px solid #C4B5FD',
                            }}
                          >
                            🚀 Inovação Aberta
                          </span>
                        )}
                      </div>
                      <div style={{ fontSize: '0.72rem', color: '#64748b', marginTop: '0.15rem' }}>{l.city}, {(l.country || 'PT').toUpperCase()} • CAE {l.cae} • Score {l.lead_score}</div>
                      <div style={{ fontSize: '0.72rem', color: '#1724A9', fontWeight: 600, marginTop: '0.2rem', lineHeight: 1.3 }}>
                        {l.substrate_material}
                      </div>
                      {(l.problem_summary || l.qualification_summary) && (
                        <div style={{ fontSize: '0.67rem', color: '#32373C', marginTop: '0.28rem', lineHeight: 1.3, backgroundColor: '#F4F8FF', padding: '0.24rem 0.42rem', borderRadius: '2px', borderLeft: '2px solid #1724A9' }} title={l.problem_summary || l.qualification_summary || undefined}>
                          <strong style={{ color: '#031B4E' }}>{l.problem_category ? `${l.problem_category}:` : 'Problema detetado:'}</strong>{' '}
                          {l.qualification_summary || l.problem_summary}
                        </div>
                      )}
                      {l.active_pillars && l.active_pillars.length > 0 && (
                        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.22rem', marginTop: '0.25rem' }}>
                          {l.active_pillars.map((pil) => (
                            <span
                              key={pil}
                              style={{
                                fontSize: '0.6rem',
                                fontWeight: 700,
                                padding: '0.06rem 0.32rem',
                                borderRadius: '4px',
                                backgroundColor: pil === 'Inovação Aberta' ? '#f5f3ff' : pil === 'Emprego' ? '#fef3c7' : pil === 'Notícia' ? '#dcfce7' : pil === 'ESG' ? '#d1fae5' : pil === 'I&D' ? '#e0e7ff' : '#f1f5f9',
                                color: pil === 'Inovação Aberta' ? '#6d28d9' : pil === 'Emprego' ? '#92400e' : pil === 'Notícia' ? '#166534' : pil === 'ESG' ? '#065f46' : pil === 'I&D' ? '#3730a3' : '#475569',
                              }}
                            >
                              {pil}
                            </span>
                          ))}
                        </div>
                      )}
                    </td>

                    <td style={{ padding: '0.85rem 0.7rem', maxWidth: '240px', verticalAlign: 'top' }}>
                      <div style={{ fontWeight: 700, color: '#1e3a8a', fontSize: '0.81rem', lineHeight: 1.3 }}>
                        {l.contact_name}
                      </div>
                      <div style={{ fontSize: '0.72rem', color: '#475569', marginTop: '0.12rem', lineHeight: 1.3 }}>
                        {l.contact_role}
                      </div>
                      {l.contact_email && (
                        <div style={{ marginTop: '0.25rem', fontSize: '0.71rem', color: '#2563eb', display: 'flex', alignItems: 'flex-start', gap: '0.25rem', overflowWrap: 'anywhere', wordBreak: 'break-word' }}>
                          <Mail size={11} style={{ flexShrink: 0, marginTop: '2px' }} />
                          <span>{l.contact_email}</span>
                        </div>
                      )}
                      {l.contact_phone && (
                        <div style={{ fontSize: '0.71rem', color: '#64748b', display: 'flex', alignItems: 'center', gap: '0.25rem', marginTop: '0.15rem', whiteSpace: 'nowrap' }}>
                          <Phone size={11} /> {l.contact_phone}
                        </div>
                      )}
                    </td>

                    <td style={{ padding: '0.85rem 0.65rem', verticalAlign: 'top' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', marginBottom: '0.2rem', whiteSpace: 'nowrap' }}>
                        <span style={{
                          backgroundColor: l.primary_directive === 'PPWR' ? '#dcfce7' : '#e0e7ff',
                          color: l.primary_directive === 'PPWR' ? '#166534' : '#3730a3',
                          fontSize: '0.68rem',
                          fontWeight: 700,
                          padding: '0.12rem 0.38rem',
                          borderRadius: '4px'
                        }}>
                          {l.primary_directive}
                        </span>
                        <span style={{ fontSize: '0.72rem', color: l.urgency_level === 'Crítica' ? '#dc2626' : '#d97706', fontWeight: 600 }}>
                          {l.urgency_level}
                        </span>
                      </div>
                      <div style={{ fontSize: '0.72rem', color: '#64748b', whiteSpace: 'nowrap' }}>
                        Prazo: <strong>{l.regulatory_deadline}</strong>
                      </div>
                    </td>

                    <td style={{ padding: '0.85rem 0.65rem', verticalAlign: 'top' }}>
                      {l.feasibility_status === 'VIABLE_CANDIDATES' && l.solution_probability != null ? (
                        (() => {
                          const p = l.solution_probability;
                          const color = p >= 75 ? '#059669' : p >= 55 ? '#d97706' : '#dc2626';
                          const bg = p >= 75 ? '#dcfce7' : p >= 55 ? '#fef3c7' : '#fee2e2';
                          const border = p >= 75 ? '#86efac' : p >= 55 ? '#fde68a' : '#fecaca';
                          return (
                            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.28rem' }}>
                              <span style={{
                                display: 'inline-flex',
                                alignItems: 'center',
                                justifyContent: 'center',
                                width: 'fit-content',
                                backgroundColor: bg,
                                color,
                                border: `1px solid ${border}`,
                                fontSize: '0.76rem',
                                fontWeight: 800,
                                padding: '0.18rem 0.5rem',
                                borderRadius: '6px'
                              }}>
                                {p.toFixed(1)}%
                              </span>
                              <div style={{ width: '88px', height: '5px', backgroundColor: '#e2e8f0', borderRadius: '999px', overflow: 'hidden' }}>
                                <div style={{ width: `${Math.min(100, p)}%`, height: '100%', backgroundColor: color }} />
                              </div>
                            </div>
                          );
                        })()
                      ) : l.feasibility_status === 'NO_VIABLE_SOLUTION' ? (
                        <span style={{
                          display: 'inline-flex',
                          alignItems: 'center',
                          gap: '0.25rem',
                          backgroundColor: '#fee2e2',
                          color: '#b91c1c',
                          border: '1px solid #fecaca',
                          fontSize: '0.7rem',
                          fontWeight: 700,
                          padding: '0.2rem 0.45rem',
                          borderRadius: '6px',
                          whiteSpace: 'nowrap'
                        }}>
                          <AlertTriangle size={12} /> Sem solução viável
                        </span>
                      ) : (
                        <span style={{
                          display: 'inline-flex',
                          alignItems: 'center',
                          gap: '0.25rem',
                          backgroundColor: '#eff6ff',
                          color: '#1d4ed8',
                          border: '1px solid #bfdbfe',
                          fontSize: '0.7rem',
                          fontWeight: 600,
                          padding: '0.2rem 0.45rem',
                          borderRadius: '6px',
                          whiteSpace: 'nowrap'
                        }}>
                          <Loader2 size={12} className="spin" /> Em análise...
                        </span>
                      )}
                    </td>

                    <td style={{ padding: '0.85rem 0.65rem', maxWidth: '185px', verticalAlign: 'top' }}>
                      {l.feasibility_status === 'VIABLE_CANDIDATES' && l.cost_tier != null ? (
                        (() => {
                          const t = l.cost_tier;
                          const cColor = t <= 2 ? '#047857' : t === 3 ? '#b45309' : '#b91c1c';
                          const cBg = t <= 2 ? '#ecfdf5' : t === 3 ? '#fffbeb' : '#fef2f2';
                          const cBorder = t <= 2 ? '#a7f3d0' : t === 3 ? '#fde68a' : '#fecaca';
                          return (
                            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.22rem' }} title={l.cost_label || undefined}>
                              <span style={{
                                display: 'inline-flex',
                                alignItems: 'center',
                                width: 'fit-content',
                                fontSize: '0.7rem',
                                fontWeight: 800,
                                color: cColor,
                                backgroundColor: cBg,
                                border: `1px solid ${cBorder}`,
                                padding: '0.15rem 0.45rem',
                                borderRadius: '6px',
                                whiteSpace: 'nowrap',
                              }}>
                                Patamar {t}/5 • {'€'.repeat(t)}
                              </span>
                              {l.unit_cost_summary && (
                                <div style={{ fontSize: '0.7rem', fontWeight: 600, color: '#1e293b', lineHeight: 1.25 }}>
                                  {l.unit_cost_summary}
                                </div>
                              )}
                              {l.testing_cost_summary && (
                                <div style={{ fontSize: '0.65rem', color: '#64748b', lineHeight: 1.25 }}>
                                  {l.testing_cost_summary}
                                </div>
                              )}
                            </div>
                          );
                        })()
                      ) : l.feasibility_status === 'NO_VIABLE_SOLUTION' ? (
                        <span style={{ fontSize: '0.71rem', color: '#94a3b8' }}>— (Sem formulação)</span>
                      ) : (
                        <span style={{ fontSize: '0.71rem', color: '#64748b' }}>A calcular...</span>
                      )}
                    </td>

                    <td style={{ padding: '0.85rem 0.65rem', verticalAlign: 'top' }}>
                      {l.scientist_approved === 1 ? (
                        <span
                          title="Aprovado por Cientista"
                          style={{
                            backgroundColor: '#dcfce7',
                            color: '#15803d',
                            fontSize: '0.7rem',
                            fontWeight: 700,
                            padding: '0.22rem 0.5rem',
                            borderRadius: '6px',
                            display: 'inline-flex',
                            alignItems: 'center',
                            gap: '0.28rem',
                            whiteSpace: 'nowrap'
                          }}
                        >
                          <CheckCircle size={12} /> Aprovado
                        </span>
                      ) : (
                        <span style={{
                          backgroundColor: '#f1f5f9',
                          color: '#64748b',
                          fontSize: '0.7rem',
                          padding: '0.22rem 0.5rem',
                          borderRadius: '6px',
                          display: 'inline-block',
                          whiteSpace: 'nowrap'
                        }}>
                          Pendente
                        </span>
                      )}
                    </td>

                    <td style={{ padding: '0.85rem 0.65rem', verticalAlign: 'top', whiteSpace: 'nowrap' }}>
                      <div style={{ fontWeight: 700, color: '#0f172a', fontSize: '0.82rem' }}>
                        €{l.estimated_budget?.toLocaleString()}
                      </div>
                      {l.proposal_generated === 1 && (
                        <span style={{ color: '#ea580c', fontSize: '0.7rem', fontWeight: 600 }}>
                          ✓ Minuta CPQ
                        </span>
                      )}
                    </td>

                    <td style={{ padding: '0.85rem 0.65rem', verticalAlign: 'top', whiteSpace: 'nowrap' }}>
                      <span style={{
                        backgroundColor: '#f1f5f9',
                        color: '#334155',
                        border: '1px solid #cbd5e1',
                        padding: '0.2rem 0.5rem',
                        borderRadius: '6px',
                        fontSize: '0.7rem',
                        fontWeight: 600,
                        display: 'inline-block'
                      }}>
                        {l.status}
                      </span>
                    </td>

                    <td style={{
                      padding: '0.8rem 0.55rem',
                      textAlign: 'right',
                      verticalAlign: 'top',
                      whiteSpace: 'nowrap',
                      backgroundColor: '#FFFFFF'
                    }}>
                      <button
                        onClick={() => setSelectedLead(l)}
                        style={{
                          backgroundColor: '#1724A9',
                          color: '#FFFFFF',
                          border: 'none',
                          padding: '0.45rem 0.78rem',
                          borderRadius: '2px',
                          fontSize: '0.72rem',
                          fontWeight: 700,
                          fontFamily: "'Ubuntu', sans-serif",
                          textTransform: 'uppercase',
                          letterSpacing: '0.04em',
                          display: 'inline-flex',
                          alignItems: 'center',
                          gap: '0.25rem',
                          cursor: 'pointer',
                          whiteSpace: 'nowrap'
                        }}
                      >
                        Abrir Ciclo <ChevronRight size={14} />
                      </button>
                    </td>
                  </tr>
                ))}
                {visibleRowLimit < displayedLeads.length && (
                  <tr>
                    <td colSpan={9} style={{ padding: '0.85rem', textAlign: 'center', fontSize: '0.78rem', color: '#64748b', backgroundColor: '#f8fafc' }}>
                      A mostrar {visibleLeads.length.toLocaleString('pt-PT')} de {displayedLeads.length.toLocaleString('pt-PT')} empresas — continue a fazer scroll para carregar mais.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          );
        })() : (
          /* Kanban Board */
          <div style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(5, 1fr)',
            gap: '1rem',
            overflowX: 'auto',
            paddingBottom: '1rem'
          }}>
            {pipelineStages.map((stage) => {
              const stageLeads = displayedLeads.filter(l => l.status === stage);
              return (
                <div 
                  key={stage}
                  style={{
                    backgroundColor: '#E9EFFC',
                    borderRadius: '2px',
                    borderTop: '3px solid #031B4E',
                    padding: '0.9rem',
                    minWidth: '240px',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: '0.7rem'
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <h3 style={{ fontSize: '0.76rem', fontWeight: 700, color: '#031B4E', textTransform: 'uppercase', letterSpacing: '0.06em' }}>
                      {stage}
                    </h3>
                    <span style={{ backgroundColor: '#FFFFFF', border: '1px solid #CCCCCC', padding: '0.1rem 0.45rem', borderRadius: '2px', fontSize: '0.72rem', fontWeight: 700, color: '#1724A9' }}>
                      {stageLeads.length}
                    </span>
                  </div>

                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.65rem' }}>
                    {stageLeads.map((l) => (
                      <div
                        key={l.id}
                        onClick={() => setSelectedLead(l)}
                        style={{
                          backgroundColor: '#FFFFFF',
                          borderRadius: '2px',
                          padding: '0.85rem',
                          border: '1px solid #E4E4E4',
                          borderLeft: '3px solid #1724A9',
                          cursor: 'pointer'
                        }}
                      >
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '0.4rem' }}>
                          <span style={{
                            backgroundColor: l.primary_directive === 'PPWR' ? '#dcfce7' : '#e0e7ff',
                            color: l.primary_directive === 'PPWR' ? '#166534' : '#3730a3',
                            fontSize: '0.65rem',
                            fontWeight: 700,
                            padding: '0.1rem 0.35rem',
                            borderRadius: '4px'
                          }}>
                            {l.primary_directive}
                          </span>
                          <span style={{ fontSize: '0.7rem', fontWeight: 700, color: '#059669' }}>
                            Score {l.lead_score}
                          </span>
                        </div>
                        <div style={{ fontWeight: 700, fontSize: '0.85rem', color: '#0f172a', display: 'flex', alignItems: 'center', gap: '0.3rem', flexWrap: 'wrap' }}>
                          {l.company_name}
                          {l.is_open_innovation && (
                            <span style={{ fontSize: '0.6rem', fontWeight: 800, backgroundColor: '#F5F3FF', color: '#6D28D9', border: '1px solid #C4B5FD', padding: '0.06rem 0.35rem', borderRadius: '2px' }}>
                              🚀 Inovação Aberta
                            </span>
                          )}
                        </div>
                        <div style={{ fontSize: '0.75rem', color: '#1d4ed8', fontWeight: 600, marginTop: '0.2rem' }}>
                          {l.contact_name}
                        </div>
                        <div style={{ fontSize: '0.7rem', color: '#64748b' }}>
                          {l.contact_role}
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '0.4rem', gap: '0.4rem' }}>
                          <span style={{ fontSize: '0.7rem', fontWeight: 700, color: '#059669' }}>
                            Est. €{l.estimated_budget?.toLocaleString()}
                          </span>
                          {l.feasibility_status === 'VIABLE_CANDIDATES' && l.solution_probability != null ? (
                            <span style={{
                              fontSize: '0.68rem',
                              fontWeight: 800,
                              color: l.solution_probability >= 75 ? '#059669' : '#d97706',
                              backgroundColor: l.solution_probability >= 75 ? '#dcfce7' : '#fef3c7',
                              padding: '0.1rem 0.35rem',
                              borderRadius: '4px'
                            }}>
                              {l.solution_probability.toFixed(1)}% sol.{l.cost_tier != null ? ` • €${l.cost_tier}/5` : ''}
                            </span>
                          ) : l.feasibility_status === 'NO_VIABLE_SOLUTION' ? (
                            <span style={{ fontSize: '0.66rem', fontWeight: 700, color: '#b91c1c', backgroundColor: '#fee2e2', padding: '0.1rem 0.35rem', borderRadius: '4px' }}>
                              Impossível
                            </span>
                          ) : (
                            <span style={{ fontSize: '0.66rem', fontWeight: 600, color: '#1d4ed8' }}>
                              A analisar...
                            </span>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>
        )}
          </>
        )}

      </main>

      {/* Detail & Full Workflow Modal */}
      {selectedLead && (
        <LeadDetailModal
          lead={selectedLead}
          onClose={() => setSelectedLead(null)}
          onUpdateStatus={handleUpdateStatus}
          onRefresh={() => {
            fetchLeads();
            fetchStats();
            // Atualiza lead selecionada
            fetch(`http://127.0.0.1:8000/api/leads/${selectedLead.id}`)
              .then(res => res.json())
              .then(data => setSelectedLead(data));
          }}
        />
      )}

    </div>
  );
}

export default App;
