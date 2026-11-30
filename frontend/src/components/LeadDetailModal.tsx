import React, { useCallback, useEffect, useState } from 'react';
import type {
  Lead,
  LeadSignal,
  FeasibilityReport,
  CPQCalculationResult,
  LeadEnrichmentDetails,
  QualificationDossier,
  ProjectTrack,
  ProjectTrackSelection,
} from '../types';
import { FeasibilityReportView } from './FeasibilityReportView';
import { getTaxIncentiveRule } from '../config/taxIncentiveRules';
import { downloadLeadsXlsx } from '../utils/exportXlsx';
import { 
  AlertTriangle, 
  Beaker, 
  Send, 
  Sparkles, 
  Mail, 
  User, 
  Phone,
  Globe,
  X,
  CheckCircle,
  Calculator,
  Download,
  Award,
  ExternalLink,
  Radio,
  Users,
  SearchCheck,
  Loader2,
  ShieldCheck,
  Newspaper,
  Briefcase,
  Leaf,
  Scale,
  RefreshCw,
  Layers,
  Lock
} from 'lucide-react';

interface Props {
  lead: Lead;
  onClose: () => void;
  onUpdateStatus: (id: number, status: Lead['status']) => void;
  onRefresh: () => void;
}

export const LeadDetailModal: React.FC<Props> = ({ lead, onClose, onUpdateStatus: _onUpdateStatus, onRefresh }) => {
  const [ragBrief, setRagBrief] = useState<FeasibilityReport | null>(null);
  const [signals, setSignals] = useState<LeadSignal[]>([]);
  const [loadingRag, setLoadingRag] = useState(false);

  // Estados Waterfall Clay-like de Descoberta de Decisores
  const [enrichment, setEnrichment] = useState<LeadEnrichmentDetails | null>(null);
  const [enrichingDm, setEnrichingDm] = useState(false);
  const [showWaterfallDetails, setShowWaterfallDetails] = useState(false);
  const [selectingDmId, setSelectingDmId] = useState<number | null>(null);

  // Dossiê de Origem & Justificação (4 Pilares)
  const [dossier, setDossier] = useState<QualificationDossier | null>(null);
  const [refreshingOrigin, setRefreshingOrigin] = useState(false);

  // Estados de Validação Científica
  const [scientistName, setScientistName] = useState(lead.scientist_name || 'Dr. Investigador Sénior (Science 351)');
  const [scientistNotes, setScientistNotes] = useState(lead.scientist_notes || 'Rotas de formulação revistas. Não foram encontradas incompatibilidades químicas com a literatura.');
  const [savingScientist, setSavingScientist] = useState(false);
  const [isScientificallyApproved, setIsScientificallyApproved] = useState<boolean>(lead.scientist_approved === 1);
  const [syncingCrm, setSyncingCrm] = useState(false);

  useEffect(() => {
    setIsScientificallyApproved(lead.scientist_approved === 1);
  }, [lead.id, lead.scientist_approved]);

  const getDefaultBigMacForCountry = (countryCode?: string): number => {
    const c = (countryCode || 'PT').trim().toUpperCase();
    if (c === 'ES' || c === 'ESP' || c === 'ESPANHA' || c === 'ESPAÑA' || c === 'SPAIN') return 1.12;
    if (c === 'CH' || c === 'CHE' || c === 'SUÍÇA' || c === 'SUICA' || c === 'SWITZERLAND') return 1.55;
    return 1.0;
  };

  const getDefaultLanguageForCountry = (countryCode?: string): 'PT' | 'ES' | 'EN' => {
    const c = (countryCode || 'PT').trim().toUpperCase();
    if (c === 'ES' || c === 'ESP' || c === 'ESPANHA' || c === 'ESPAÑA' || c === 'SPAIN') return 'ES';
    if (c === 'PT' || c === 'PRT' || c === 'PORTUGAL' || c === '') return 'PT';
    return 'EN';
  };

  const formatCountryDisplayName = (countryCode?: string): string => {
    const c = (countryCode || 'PT').trim().toUpperCase();
    if (c === 'ES' || c === 'ESP' || c === 'ESPANHA' || c === 'ESPAÑA' || c === 'SPAIN') return 'Espanha';
    if (c === 'CH' || c === 'CHE' || c === 'SUÍÇA' || c === 'SUICA' || c === 'SWITZERLAND') return 'Suíça';
    if (c === 'PT' || c === 'PRT' || c === 'PORTUGAL' || c === '') return 'Portugal';
    return countryCode || 'Portugal';
  };

  // Estados de CPQ e Proposta
  const [selectedTracks, setSelectedTracks] = useState<ProjectTrackSelection>('ALL');
  const [benchHours, setBenchHours] = useState(lead.bench_hours || 100);
  const [technicianHours, setTechnicianHours] = useState(lead.technician_hours || 75);
  const [consumables, setConsumables] = useState(lead.consumables_cost || 5200);
  const [discount, setDiscount] = useState(lead.proposal_discount || 0);
  const [durationMonths, setDurationMonths] = useState<3 | 6>((lead.retainer_months === 6 ? 6 : 3));
  const [bigMacMultiplier, setBigMacMultiplier] = useState<number>(() => {
    const normC = (lead.country || 'PT').trim().toUpperCase();
    const def = getDefaultBigMacForCountry(normC);
    if (
      lead.big_mac_multiplier != null &&
      !(normC === 'CH' && lead.proposal_generated !== 1 && Math.abs(lead.big_mac_multiplier - 1.0) < 0.001)
    ) {
      return lead.big_mac_multiplier;
    }
    return def;
  });
  const [firstContactNoPrice, setFirstContactNoPrice] = useState<boolean>(
    lead.first_contact_no_price !== undefined ? Boolean(lead.first_contact_no_price) : true
  );
  const [proposalLanguage, setProposalLanguage] = useState<'PT' | 'ES' | 'EN'>(() =>
    getDefaultLanguageForCountry(lead.country)
  );
  const [generatingProposal, setGeneratingProposal] = useState(false);
  const [manualTitle, setManualTitle] = useState('');
  const [manualRationale, setManualRationale] = useState('');
  const [manualCompounds, setManualCompounds] = useState('');
  const [manualTests, setManualTests] = useState('ASTM D638; ISO 1133; VDA 278');
  const [manualCostTier, setManualCostTier] = useState(2);
  const [savingManualSolution, setSavingManualSolution] = useState(false);
  const [rewriteSubstrate, setRewriteSubstrate] = useState(lead.substrate_material || '');
  const [rewriteChallenge, setRewriteChallenge] = useState(lead.technical_challenge || '');
  const [rewritingRag, setRewritingRag] = useState(false);
  const [manualStatusMsg, setManualStatusMsg] = useState<string | null>(null);
  const [cpqResult, setCpqResult] = useState<CPQCalculationResult | null>(null);
  const [exportingDossierXlsx, setExportingDossierXlsx] = useState(false);

  const applyTrackSelectionToCpq = useCallback(
    (selection: ProjectTrackSelection, tracks: ProjectTrack[]) => {
      if (!tracks || tracks.length === 0) return;
      const matched =
        selection === 'ALL'
          ? tracks
          : tracks.filter((t) => t.track_id === selection);
      const effective = matched.length > 0 ? matched : tracks;
      setBenchHours(effective.reduce((acc, t) => acc + (Number(t.bench_hours) || 0), 0));
      setTechnicianHours(effective.reduce((acc, t) => acc + (Number(t.technician_hours) || 0), 0));
      setConsumables(effective.reduce((acc, t) => acc + (Number(t.consumables_cost) || 0), 0));
    },
    []
  );

  const handleSelectProjectTracks = (selection: ProjectTrackSelection) => {
    setSelectedTracks(selection);
    if (ragBrief?.project_tracks && ragBrief.project_tracks.length > 0) {
      applyTrackSelectionToCpq(selection, ragBrief.project_tracks);
    }
  };

  const loadEnrichmentDetails = useCallback(() => {
    fetch(`http://127.0.0.1:8000/api/leads/${lead.id}/decision-makers`)
      .then((res) => res.json())
      .then((data) => {
        if (data && Array.isArray(data.candidates)) {
          setEnrichment(data);
        }
      })
      .catch(() => {});
  }, [lead.id]);

  useEffect(() => {
    fetch(`http://127.0.0.1:8000/api/leads/${lead.id}/latest-feasibility`)
      .then((res) => res.json())
      .then((data) => {
        if (data && data.found) {
          setRagBrief(data);
          if (Array.isArray(data.project_tracks) && data.project_tracks.length > 0) {
            const defaultSel: ProjectTrackSelection =
              data.project_tracks.length > 1 ? 'ALL' : data.project_tracks[0].track_id;
            setSelectedTracks(defaultSel);
            if (lead.proposal_generated !== 1) {
              applyTrackSelectionToCpq(defaultSel, data.project_tracks);
            }
          }
        }
      })
      .catch(() => {});

    fetch(`http://127.0.0.1:8000/api/leads/${lead.id}/signals`)
      .then((res) => res.json())
      .then((data) => {
        if (Array.isArray(data)) {
          setSignals(data);
        }
      })
      .catch(() => {});

    loadEnrichmentDetails();

    fetch(`http://127.0.0.1:8000/api/leads/${lead.id}/qualification-dossier`)
      .then((res) => res.json())
      .then((data) => {
        if (data && data.pillars) {
          setDossier(data);
        }
      })
      .catch(() => {});
  }, [lead.id, lead.proposal_generated, loadEnrichmentDetails, applyTrackSelectionToCpq]);

  const handleRefreshOriginDossier = async () => {
    setRefreshingOrigin(true);
    try {
      const res = await fetch(`http://127.0.0.1:8000/api/leads/${lead.id}/refresh-origin-dossier`, { method: 'POST' });
      if (res.ok) {
        const data: QualificationDossier = await res.json();
        setDossier(data);
        fetch(`http://127.0.0.1:8000/api/leads/${lead.id}/signals`)
          .then((r) => r.json())
          .then((sigs) => { if (Array.isArray(sigs)) setSignals(sigs); })
          .catch(() => {});
        onRefresh();
      }
    } catch (e) {
      console.error(e);
    } finally {
      setRefreshingOrigin(false);
    }
  };

  const handleRunWaterfallEnrichment = async () => {
    setEnrichingDm(true);
    try {
      const res = await fetch(`http://127.0.0.1:8000/api/leads/${lead.id}/enrich-decision-maker`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ overwrite: true }),
      });
      if (res.ok) {
        loadEnrichmentDetails();
        setShowWaterfallDetails(true);
        onRefresh();
      }
    } catch (e) {
      console.error(e);
    } finally {
      setEnrichingDm(false);
    }
  };

  const handleSelectDecisionMaker = async (dmId: number) => {
    setSelectingDmId(dmId);
    try {
      const res = await fetch(`http://127.0.0.1:8000/api/leads/${lead.id}/decision-makers/${dmId}/select`, {
        method: 'POST',
      });
      if (res.ok) {
        loadEnrichmentDetails();
        onRefresh();
      }
    } catch (e) {
      console.error(e);
    } finally {
      setSelectingDmId(null);
    }
  };

  const fetchRAGSimulation = async () => {
    setLoadingRag(true);
    try {
      const res = await fetch(`http://127.0.0.1:8000/api/leads/${lead.id}/simulate-rag-brief`, {
        method: 'POST'
      });
      const data: FeasibilityReport = await res.json();
      setRagBrief(data);
      if (Array.isArray(data.project_tracks) && data.project_tracks.length > 0) {
        const defaultSel: ProjectTrackSelection =
          data.project_tracks.length > 1 ? 'ALL' : data.project_tracks[0].track_id;
        setSelectedTracks(defaultSel);
        applyTrackSelectionToCpq(defaultSel, data.project_tracks);
      }
      onRefresh();
    } catch (e) {
      console.error(e);
    } finally {
      setLoadingRag(false);
    }
  };

  const handleScientistApproval = async (approved: boolean) => {
    setSavingScientist(true);
    try {
      const res = await fetch(`http://127.0.0.1:8000/api/leads/${lead.id}/scientist-approval`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          scientist_name: scientistName,
          scientist_notes: scientistNotes,
          approved
        })
      });
      if (res.ok) {
        setIsScientificallyApproved(approved);
      }
      onRefresh();
    } catch (e) {
      console.error(e);
    } finally {
      setSavingScientist(false);
    }
  };

  const handleSaveManualSolution = async () => {
    if (!manualTitle.trim() || !manualRationale.trim()) return;
    setSavingManualSolution(true);
    setManualStatusMsg(null);
    try {
      const res = await fetch(`http://127.0.0.1:8000/api/leads/${lead.id}/manual-solution`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          formulation_title: manualTitle.trim(),
          technical_rationale: manualRationale.trim(),
          compounds: manualCompounds,
          lab_tests: manualTests,
          cost_tier: manualCostTier,
          scientist_name: scientistName,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Erro ao gravar solução manual');
      setRagBrief(data);
      setManualStatusMsg('Solução manual gravada! Estado atualizado para VIABLE_CANDIDATES (Solução Cientista). Já pode gerar a proposta no Passo 3.');
      onRefresh();
    } catch (e) {
      setManualStatusMsg(e instanceof Error ? e.message : 'Erro ao gravar solução manual.');
    } finally {
      setSavingManualSolution(false);
    }
  };

  const handleRewriteAndRerunRag = async () => {
    if (!rewriteChallenge.trim()) return;
    setRewritingRag(true);
    setManualStatusMsg(null);
    try {
      const res = await fetch(`http://127.0.0.1:8000/api/leads/${lead.id}/rewrite-challenge`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          substrate_material: rewriteSubstrate.trim(),
          technical_challenge: rewriteChallenge.trim(),
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Erro ao re-executar RAG');
      setRagBrief(data);
      setManualStatusMsg(`RAG re-executado com o novo desafio: ${data.feasibility_status}`);
      onRefresh();
    } catch (e) {
      setManualStatusMsg(e instanceof Error ? e.message : 'Erro ao re-executar RAG.');
    } finally {
      setRewritingRag(false);
    }
  };

  const handleGenerateProposal = async () => {
    setGeneratingProposal(true);
    try {
      const hasTracks = Boolean(ragBrief?.project_tracks && ragBrief.project_tracks.length > 0);
      const payload: Record<string, unknown> = {
        bench_hours: Number(benchHours),
        technician_hours: Number(technicianHours),
        consumables_cost: Number(consumables),
        proposal_discount: Number(discount),
        duration_months: Number(durationMonths),
        big_mac_multiplier: Number(bigMacMultiplier),
        first_contact_no_price: Boolean(firstContactNoPrice),
        proposal_language: proposalLanguage,
      };
      if (hasTracks) {
        payload.selected_tracks = selectedTracks;
      }
      const res = await fetch(`http://127.0.0.1:8000/api/leads/${lead.id}/generate-proposal`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      const data: CPQCalculationResult = await res.json();
      setCpqResult(data);
      onRefresh();
    } catch (e) {
      console.error(e);
    } finally {
      setGeneratingProposal(false);
    }
  };

  return (
    <div style={{
      position: 'fixed',
      inset: 0,
      backgroundColor: 'rgba(15, 23, 42, 0.7)',
      backdropFilter: 'blur(5px)',
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
      zIndex: 50,
      padding: '1.5rem'
    }}>
      <div style={{
        backgroundColor: '#ffffff',
        borderRadius: '16px',
        maxWidth: '960px',
        width: '100%',
        maxHeight: '92vh',
        overflow: 'hidden',
        boxShadow: '0 25px 50px -12px rgba(0, 0, 0, 0.3)',
        display: 'flex',
        flexDirection: 'column'
      }}>
        {/* Header (Science351.pt Dark Architectural Band) */}
        <div style={{
          padding: '1.35rem 1.85rem',
          borderBottom: '3px solid #1724A9',
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'flex-start',
          background: 'linear-gradient(90deg, #000000 0%, #031B4E 100%)',
          color: '#FFFFFF'
        }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.5rem', flexWrap: 'wrap' }}>
              <span style={{
                backgroundColor: '#1724A9',
                color: '#FFFFFF',
                fontSize: '0.7rem',
                fontWeight: 700,
                padding: '0.18rem 0.55rem',
                borderRadius: '2px',
                textTransform: 'uppercase',
                letterSpacing: '0.05em'
              }}>
                {lead.primary_directive}
              </span>
              <span style={{
                backgroundColor: lead.urgency_level === 'Crítica' ? '#B91C1C' : '#B45309',
                color: '#FFFFFF',
                fontSize: '0.7rem',
                fontWeight: 700,
                padding: '0.18rem 0.55rem',
                borderRadius: '2px',
                textTransform: 'uppercase',
                letterSpacing: '0.04em'
              }}>
                Urgência {lead.urgency_level}
              </span>
              {(() => {
                const painType = (dossier as any)?.tipo_dor_lead || lead.tipo_dor_lead || 'Pressão Regulatória';
                const isHot = painType === 'Dor Explícita';
                const isWarm = painType === 'I&D Ativo / Histórico';
                const badgeBg = isHot ? '#DC2626' : isWarm ? '#D97706' : '#475569';
                const badgeText = isHot ? 'Dor Explícita • Quente' : isWarm ? 'I&D Ativo • Morna' : 'Pressão Regulatória • Fria';
                const hasOiSig = signals.some((s) => s.signal_type === 'Desafio de Inovação Aberta Ativo');
                const isOi = Boolean(lead.is_open_innovation || lead.open_innovation_challenge || hasOiSig);
                return (
                  <>
                    <span style={{
                      backgroundColor: badgeBg,
                      color: '#FFFFFF',
                      fontSize: '0.7rem',
                      fontWeight: 700,
                      padding: '0.18rem 0.55rem',
                      borderRadius: '2px',
                      textTransform: 'uppercase',
                      letterSpacing: '0.04em'
                    }}>
                      {badgeText} ({lead.lead_score} pts)
                    </span>
                    {isOi && (
                      <span style={{
                        backgroundColor: '#7C3AED',
                        color: '#FFFFFF',
                        fontSize: '0.7rem',
                        fontWeight: 800,
                        padding: '0.18rem 0.6rem',
                        borderRadius: '2px',
                        letterSpacing: '0.03em',
                        border: '1px solid #C4B5FD',
                      }}>
                        🚀 Inovação Aberta
                      </span>
                    )}
                  </>
                );
              })()}
              {isScientificallyApproved && (
                <span style={{
                  backgroundColor: '#0D7A5F',
                  color: '#FFFFFF',
                  fontSize: '0.7rem',
                  fontWeight: 700,
                  padding: '0.18rem 0.55rem',
                  borderRadius: '2px',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '0.25rem'
                }}>
                  <CheckCircle size={12} /> Validado por Cientistas
                </span>
              )}
              {lead.proposal_generated === 1 && (
                <span style={{
                  backgroundColor: '#3368C6',
                  color: '#FFFFFF',
                  fontSize: '0.7rem',
                  fontWeight: 700,
                  padding: '0.18rem 0.55rem',
                  borderRadius: '2px',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '0.25rem'
                }}>
                  <Award size={12} /> Proposta CPQ Pronta
                </span>
              )}
            </div>
            <h2 style={{ fontSize: '1.42rem', fontWeight: 700, color: '#FFFFFF', margin: 0 }}>{lead.company_name}</h2>
            <p style={{ fontSize: '0.82rem', color: '#C5CDE0', marginTop: '0.3rem', marginBottom: 0 }}>
              NIF/CIF/UID: <strong style={{ color: '#FFFFFF' }}>{lead.nif || 'Por validar'}</strong> • CAE/NOGA {lead.cae}: {lead.cae_description} • {lead.city}, {formatCountryDisplayName(lead.country)}
            </p>
            {(() => {
              const headerEcoBadges = Array.from(
                new Map(
                  signals
                    .filter((s: any) => s.signal_role === 'ecosystem_badge')
                    .map((s: any) => [
                      (s.ecosystem_label || s.source_name || s.title).toLowerCase(),
                      { label: s.ecosystem_label || s.source_name || s.title, url: s.source_url, id: s.id },
                    ])
                ).values()
              );
              if (headerEcoBadges.length === 0) return null;
              return (
                <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '0.35rem', marginTop: '0.55rem' }}>
                  <span style={{ fontSize: '0.66rem', fontWeight: 700, color: '#94A3B8', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
                    Ecossistema:
                  </span>
                  {headerEcoBadges.map((b) =>
                    b.url ? (
                      <a
                        key={b.id}
                        href={b.url}
                        target="_blank"
                        rel="noreferrer"
                        style={{
                          fontSize: '0.67rem',
                          fontWeight: 700,
                          color: '#E0E7FF',
                          backgroundColor: 'rgba(255,255,255,0.1)',
                          border: '1px solid rgba(199,215,254,0.35)',
                          borderRadius: '2px',
                          padding: '0.12rem 0.45rem',
                          textDecoration: 'none',
                          display: 'inline-flex',
                          alignItems: 'center',
                          gap: '0.2rem',
                        }}
                      >
                        {b.label} <ExternalLink size={9} />
                      </a>
                    ) : (
                      <span
                        key={b.id}
                        style={{
                          fontSize: '0.67rem',
                          fontWeight: 700,
                          color: '#E0E7FF',
                          backgroundColor: 'rgba(255,255,255,0.1)',
                          border: '1px solid rgba(199,215,254,0.35)',
                          borderRadius: '2px',
                          padding: '0.12rem 0.45rem',
                        }}
                      >
                        {b.label}
                      </span>
                    )
                  )}
                </div>
              );
            })()}
          </div>

          <button 
            onClick={onClose}
            title="Fechar janela"
            aria-label="Fechar janela"
            style={{
              background: 'rgba(255,255,255,0.16)',
              border: '1px solid rgba(255,255,255,0.45)',
              color: '#FFFFFF',
              padding: '0.5rem',
              borderRadius: '4px',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              cursor: 'pointer',
              flexShrink: 0
            }}
          >
            <X size={22} strokeWidth={2.5} />
          </button>
        </div>

        {/* Content Body */}
        <div style={{ padding: '2rem', display: 'flex', flexDirection: 'column', gap: '1.75rem', overflowY: 'auto', flex: 1, minHeight: 0 }}>

          {/* Cartão Destacado: Desafio de Inovação Aberta Ativo */}
          {(() => {
            const oiSig = signals.find((s) => s.signal_type === 'Desafio de Inovação Aberta Ativo');
            const oiChallenge = lead.open_innovation_challenge || (oiSig ? {
              title: oiSig.title,
              source_name: oiSig.source_name,
              source_url: oiSig.source_url,
              excerpt: oiSig.excerpt,
            } : null);
            const isOi = Boolean(lead.is_open_innovation || oiChallenge);
            if (!isOi) return null;
            return (
              <div style={{
                background: 'linear-gradient(135deg, #F5F3FF 0%, #EEF2FF 100%)',
                border: '2px solid #8B5CF6',
                borderLeft: '6px solid #6D28D9',
                borderRadius: '10px',
                padding: '1.15rem 1.35rem',
                display: 'flex',
                flexDirection: 'column',
                gap: '0.55rem',
                boxShadow: '0 4px 12px rgba(109, 40, 217, 0.12)',
              }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.5rem' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', flexWrap: 'wrap' }}>
                    <span style={{
                      backgroundColor: '#6D28D9',
                      color: '#FFFFFF',
                      fontSize: '0.72rem',
                      fontWeight: 800,
                      padding: '0.2rem 0.6rem',
                      borderRadius: '4px',
                      letterSpacing: '0.03em',
                    }}>
                      🚀 Desafio de Inovação Aberta Ativo
                    </span>
                    <span style={{
                      backgroundColor: '#DCFCE7',
                      color: '#166534',
                      border: '1px solid #86EFAC',
                      fontSize: '0.68rem',
                      fontWeight: 700,
                      padding: '0.16rem 0.5rem',
                      borderRadius: '4px',
                    }}>
                      Resposta Direta B2B Desbloqueada (+20 pts)
                    </span>
                  </div>
                  {oiChallenge?.source_url && (
                    <a
                      href={oiChallenge.source_url}
                      target="_blank"
                      rel="noreferrer"
                      style={{
                        backgroundColor: '#6D28D9',
                        color: '#FFFFFF',
                        fontSize: '0.75rem',
                        fontWeight: 700,
                        padding: '0.35rem 0.75rem',
                        borderRadius: '6px',
                        textDecoration: 'none',
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: '0.35rem',
                      }}
                    >
                      Abrir Link Direto do Desafio <ExternalLink size={13} />
                    </a>
                  )}
                </div>

                <div style={{ fontSize: '1.02rem', fontWeight: 800, color: '#2E1065', lineHeight: 1.35 }}>
                  {oiChallenge?.title || lead.technical_challenge || 'Chamamento Público de Inovação Aberta'}
                </div>

                <div style={{ fontSize: '0.76rem', color: '#5B21B6', fontWeight: 700 }}>
                  Portal / Fonte:{' '}
                  <span style={{ color: '#1E1B4B', fontWeight: 600 }}>
                    {oiChallenge?.source_name || lead.signal_origin || 'Portal Corporativo / Inovação Aberta'}
                  </span>
                </div>

                {oiChallenge?.excerpt && (
                  <div style={{
                    backgroundColor: '#FFFFFF',
                    border: '1px solid #DDD6FE',
                    borderRadius: '6px',
                    padding: '0.65rem 0.85rem',
                    fontSize: '0.8rem',
                    color: '#1E293B',
                    lineHeight: 1.5,
                  }}>
                    {oiChallenge.excerpt}
                  </div>
                )}

                <div style={{ fontSize: '0.72rem', color: '#4C1D95' }}>
                  <strong>Modo de Abordagem:</strong> Proposta e RAG configurados em modo de <em>Resposta Direta ao Desafio Público</em> (constitui contacto legítimo B2B mesmo em países de opt-in estrito como CH UWG Art. 3(1)(o) e DE UWG §7).
                </div>
              </div>
            );
          })()}
          
          {/* Top 3 Cards Grid */}
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: '1rem' }}>
            
            {/* Decisor Técnico Validado */}
            <div style={{ backgroundColor: '#ffffff', padding: '1.25rem', borderRadius: '12px', border: '2px solid #3b82f6', boxShadow: '0 2px 4px rgba(59, 130, 246, 0.08)', display: 'flex', flexDirection: 'column', justifyContent: 'space-between', gap: '0.75rem' }}>
              <div>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '0.4rem', marginBottom: '0.5rem', flexWrap: 'wrap' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', color: '#1d4ed8', fontSize: '0.85rem', fontWeight: 700 }}>
                    <User size={16} /> Decisor Técnico Validado
                  </div>
                  {enrichment?.last_run && (
                    <span style={{
                      fontSize: '0.67rem',
                      fontWeight: 700,
                      padding: '0.15rem 0.45rem',
                      borderRadius: '999px',
                      backgroundColor: enrichment.candidates.length > 0 ? '#dcfce7' : '#fef3c7',
                      color: enrichment.candidates.length > 0 ? '#166534' : '#92400e',
                    }}>
                      {enrichment.candidates.length > 0
                        ? `${enrichment.candidates.length} candidato(s) • MX ${enrichment.last_run.mx_valid ? 'OK' : 'N/D'}`
                        : `Domínio ${enrichment.last_run.discovered_domain || 'N/D'}`}
                    </span>
                  )}
                </div>
                <div style={{ fontSize: '1rem', fontWeight: 700, color: '#0f172a' }}>
                  {lead.contact_name}
                </div>
                <div style={{ color: '#475569', fontSize: '0.8rem', marginTop: '0.2rem', fontWeight: 500 }}>
                  {lead.contact_role}
                </div>
                
                <div style={{ marginTop: '0.75rem', display: 'flex', flexDirection: 'column', gap: '0.35rem', fontSize: '0.83rem' }}>
                  {lead.contact_email && (
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', color: '#2563eb', flexWrap: 'wrap' }}>
                      <Mail size={14} />
                      <a href={`mailto:${lead.contact_email}`} style={{ color: 'inherit', textDecoration: 'none', fontWeight: 600, overflowWrap: 'anywhere' }}>
                        {lead.contact_email}
                      </a>
                    </div>
                  )}
                  {lead.contact_phone && (
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', color: '#475569' }}>
                      <Phone size={14} />
                      <span>{lead.contact_phone}</span>
                    </div>
                  )}
                  {lead.contact_linkedin && (
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', color: '#0077b5' }}>
                      <Globe size={14} />
                      <a href={lead.contact_linkedin} target="_blank" rel="noreferrer" style={{ color: 'inherit', textDecoration: 'underline', fontSize: '0.8rem' }}>
                        Perfil LinkedIn
                      </a>
                    </div>
                  )}
                  {lead.website && (
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', color: '#0f766e' }}>
                      <ExternalLink size={13} />
                      <a href={lead.website} target="_blank" rel="noreferrer" style={{ color: 'inherit', textDecoration: 'underline', fontSize: '0.78rem' }}>
                        {lead.website}
                      </a>
                    </div>
                  )}
                </div>
              </div>

              <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', flexWrap: 'wrap', paddingTop: '0.5rem', borderTop: '1px solid #eff6ff' }}>
                <button
                  onClick={handleRunWaterfallEnrichment}
                  disabled={enrichingDm}
                  style={{
                    backgroundColor: '#1d4ed8',
                    color: '#ffffff',
                    border: 'none',
                    borderRadius: '6px',
                    padding: '0.38rem 0.65rem',
                    fontSize: '0.74rem',
                    fontWeight: 600,
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '0.35rem',
                    cursor: enrichingDm ? 'wait' : 'pointer',
                    opacity: enrichingDm ? 0.75 : 1,
                  }}
                >
                  {enrichingDm ? <Loader2 size={13} className="spin" /> : <SearchCheck size={13} />}
                  {enrichingDm ? 'A pesquisar 8+ fontes...' : 'Procurar Decisores (Waterfall)'}
                </button>
                {(enrichment?.candidates.length || enrichment?.last_run) && (
                  <button
                    onClick={() => setShowWaterfallDetails((prev) => !prev)}
                    style={{
                      backgroundColor: '#eff6ff',
                      color: '#1e40af',
                      border: '1px solid #bfdbfe',
                      borderRadius: '6px',
                      padding: '0.38rem 0.6rem',
                      fontSize: '0.72rem',
                      fontWeight: 600,
                      cursor: 'pointer',
                    }}
                  >
                    {showWaterfallDetails ? 'Ocultar Candidatos & Fontes' : `Ver Candidatos (${enrichment?.candidates.length || 0})`}
                  </button>
                )}
              </div>
            </div>

            {/* Sinais Regulatórios */}
            <div style={{ backgroundColor: '#f8fafc', padding: '1.25rem', borderRadius: '12px', border: '1px solid #e2e8f0' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', color: '#d97706', fontSize: '0.85rem', marginBottom: '0.4rem', fontWeight: 700 }}>
                <AlertTriangle size={16} /> Gatilho Regulamentar
              </div>
              <p style={{ fontSize: '0.85rem', color: '#1e293b', lineHeight: 1.4 }}>{lead.regulatory_trigger}</p>
              <div style={{ marginTop: '0.5rem', fontSize: '0.75rem', color: '#64748b' }}>
                Prazo Limite Legal: <strong style={{ color: '#0f172a' }}>{lead.regulatory_deadline}</strong>
              </div>
            </div>

            {/* Desafio de Formulação */}
            <div style={{ backgroundColor: '#f8fafc', padding: '1.25rem', borderRadius: '12px', border: '1px solid #e2e8f0' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', color: '#059669', fontSize: '0.85rem', marginBottom: '0.4rem', fontWeight: 700 }}>
                <Beaker size={16} /> Formulação & Materiais
              </div>
              <div style={{ fontSize: '0.85rem', color: '#1e293b' }}>
                <div><strong>Substrato:</strong> {lead.substrate_material}</div>
                <div style={{ marginTop: '0.25rem' }}><strong>Desafio:</strong> {lead.technical_challenge}</div>
              </div>
              <div style={{ marginTop: '0.5rem', display: 'flex', gap: '0.5rem' }}>
                <span style={{ fontSize: '0.75rem', backgroundColor: '#e2e8f0', padding: '0.15rem 0.5rem', borderRadius: '4px' }}>
                  {lead.target_trl}
                </span>
                <span style={{ fontSize: '0.75rem', backgroundColor: '#dcfce7', color: '#15803d', padding: '0.15rem 0.5rem', borderRadius: '4px', fontWeight: 700 }}>
                  Orçamento: €{lead.estimated_budget?.toLocaleString()}
                </span>
              </div>
            </div>

          </div>

          {/* Painel Waterfall Clay-like de Descoberta de Decisores */}
          {showWaterfallDetails && enrichment && (
            <div style={{ backgroundColor: '#eff6ff', borderRadius: '12px', border: '1px solid #93c5fd', padding: '1.1rem 1.25rem', display: 'flex', flexDirection: 'column', gap: '0.9rem' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.5rem' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', color: '#1e3a8a', fontWeight: 800, fontSize: '0.9rem' }}>
                  <Users size={17} color="#1d4ed8" />
                  Motor Waterfall de Decisores (Estilo Clay) — {lead.company_name}
                </div>
                <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', fontSize: '0.74rem' }}>
                  {enrichment.last_run?.discovered_domain && (
                    <span style={{ backgroundColor: '#ffffff', padding: '0.2rem 0.55rem', borderRadius: '6px', border: '1px solid #bfdbfe', color: '#1e40af', fontWeight: 600 }}>
                      Domínio: {enrichment.last_run.discovered_domain}
                    </span>
                  )}
                  <span style={{
                    backgroundColor: enrichment.last_run?.mx_valid ? '#dcfce7' : '#fef3c7',
                    padding: '0.2rem 0.55rem',
                    borderRadius: '6px',
                    color: enrichment.last_run?.mx_valid ? '#166534' : '#92400e',
                    fontWeight: 700,
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '0.25rem',
                  }}>
                    <ShieldCheck size={12} />
                    {enrichment.last_run?.mx_valid ? `MX Ativo (${enrichment.last_run.email_pattern || 'first.last'})` : 'MX não detetado'}
                  </span>
                  <a
                    href={`https://www.google.com/search?q=${encodeURIComponent(`site:linkedin.com/in "${lead.company_name}" ("I&D" OR "R&D" OR diretor OR CEO)`)}`}
                    target="_blank"
                    rel="noreferrer"
                    style={{ backgroundColor: '#ffffff', padding: '0.2rem 0.55rem', borderRadius: '6px', border: '1px solid #bfdbfe', color: '#0369a1', fontWeight: 600, textDecoration: 'underline', display: 'inline-flex', alignItems: 'center', gap: '0.25rem' }}
                  >
                    Pesquisar LinkedIn Manual <ExternalLink size={11} />
                  </a>
                </div>
              </div>

              {enrichment.candidates.length > 0 ? (
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(290px, 1fr))', gap: '0.65rem' }}>
                  {enrichment.candidates.slice(0, 8).map((cand, idx) => (
                    <div
                      key={cand.id || idx}
                      style={{
                        backgroundColor: '#ffffff',
                        borderRadius: '8px',
                        padding: '0.75rem 0.85rem',
                        border: cand.is_primary === 1 ? '2px solid #059669' : '1px solid #cbd5e1',
                        display: 'flex',
                        flexDirection: 'column',
                        justifyContent: 'space-between',
                        gap: '0.45rem',
                      }}
                    >
                      <div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '0.4rem' }}>
                          <div>
                            <div style={{ fontWeight: 700, color: '#0f172a', fontSize: '0.86rem' }}>{cand.full_name}</div>
                            <div style={{ fontSize: '0.74rem', color: '#475569' }}>{cand.role}</div>
                          </div>
                          <span style={{ backgroundColor: '#e0e7ff', color: '#3730a3', fontSize: '0.68rem', fontWeight: 800, padding: '0.15rem 0.4rem', borderRadius: '4px', whiteSpace: 'nowrap' }}>
                            Fit {cand.fit_score}/100
                          </span>
                        </div>
                        <div style={{ marginTop: '0.4rem', display: 'flex', flexDirection: 'column', gap: '0.2rem', fontSize: '0.74rem' }}>
                          {cand.email && (
                            <div style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', flexWrap: 'wrap' }}>
                              <Mail size={12} color="#2563eb" />
                              <span style={{ fontWeight: 600, color: '#1d4ed8', overflowWrap: 'anywhere' }}>{cand.email}</span>
                              <span style={{
                                fontSize: '0.64rem',
                                fontWeight: 700,
                                padding: '0.08rem 0.35rem',
                                borderRadius: '4px',
                                backgroundColor: cand.email_status === 'verified_public' ? '#dcfce7' : '#fef3c7',
                                color: cand.email_status === 'verified_public' ? '#166534' : '#92400e',
                              }}>
                                {cand.email_status === 'verified_public' ? 'Público Verificado' : 'Padrão + MX OK'}
                              </span>
                            </div>
                          )}
                          {cand.linkedin_url && (
                            <a href={cand.linkedin_url} target="_blank" rel="noreferrer" style={{ color: '#0077b5', fontSize: '0.72rem', textDecoration: 'underline' }}>
                              LinkedIn: {cand.linkedin_url}
                            </a>
                          )}
                          <div style={{ fontSize: '0.69rem', color: '#64748b' }}>
                            <strong>Fonte:</strong> {cand.source_name}
                            {cand.source_url && (
                              <>
                                {' • '}
                                <a href={cand.source_url} target="_blank" rel="noreferrer" style={{ color: '#2563eb', textDecoration: 'underline' }}>evidência</a>
                              </>
                            )}
                          </div>
                          {cand.evidence_snippet && (
                            <div style={{ fontSize: '0.68rem', color: '#475569', backgroundColor: '#f8fafc', padding: '0.3rem 0.45rem', borderRadius: '4px', marginTop: '0.15rem' }}>
                              {cand.evidence_snippet}
                            </div>
                          )}
                        </div>
                      </div>
                      <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: '0.2rem' }}>
                        {cand.is_primary === 1 ? (
                          <span style={{ fontSize: '0.7rem', fontWeight: 700, color: '#059669' }}>✓ Decisor Principal Selecionado</span>
                        ) : (
                          cand.id && (
                            <button
                              onClick={() => handleSelectDecisionMaker(cand.id!)}
                              disabled={selectingDmId === cand.id}
                              style={{
                                backgroundColor: '#f1f5f9',
                                color: '#0f172a',
                                border: '1px solid #cbd5e1',
                                borderRadius: '5px',
                                padding: '0.25rem 0.55rem',
                                fontSize: '0.71rem',
                                fontWeight: 600,
                                cursor: 'pointer',
                              }}
                            >
                              {selectingDmId === cand.id ? 'A selecionar...' : 'Usar como Principal'}
                            </button>
                          )
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <div style={{ backgroundColor: '#ffffff', borderRadius: '8px', padding: '0.75rem', border: '1px solid #fde68a', fontSize: '0.78rem', color: '#78350f' }}>
                  Nenhuma pessoa nominal foi exposta nas fontes públicas desta empresa ({enrichment.last_run?.general_email ? `canal geral detetado: ${enrichment.last_run.general_email}` : 'sem email geral detetado'}). Use o link direto "Pesquisar LinkedIn Manual" acima para verificação humana sem risco de nomes fictícios.
                </div>
              )}

              {enrichment.last_run?.sources_trace && enrichment.last_run.sources_trace.length > 0 && (
                <div>
                  <div style={{ fontSize: '0.73rem', fontWeight: 700, color: '#1e3a8a', marginBottom: '0.35rem' }}>
                    Auditoria Waterfall ({enrichment.last_run.sources_trace.length} fontes consultadas):
                  </div>
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(190px, 1fr))', gap: '0.4rem' }}>
                    {enrichment.last_run.sources_trace.map((st, sidx) => (
                      <div key={sidx} style={{ backgroundColor: '#ffffff', padding: '0.4rem 0.55rem', borderRadius: '6px', border: '1px solid #dbeafe', fontSize: '0.7rem' }}>
                        <div style={{ fontWeight: 700, color: '#0f172a' }}>{st.source}</div>
                        <div style={{ color: st.status === 'ok' ? '#059669' : st.status === 'error' || st.status === 'unreachable' ? '#dc2626' : '#64748b' }}>
                          {st.status}
                          {typeof st.count === 'number' ? ` • ${st.count} cands.` : ''}
                          {st.domain ? ` • ${st.domain}` : ''}
                          {typeof st.ms === 'number' ? ` (${st.ms}ms)` : ''}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Porque esta Empresa é Candidata? (Rastreabilidade dos 4 Pilares) */}
          {dossier && (
            <div style={{ backgroundColor: '#f8fafc', borderRadius: '12px', border: '1px solid #cbd5e1', padding: '1.1rem 1.25rem', display: 'flex', flexDirection: 'column', gap: '0.85rem' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.6rem' }}>
                <div>
                  <div style={{ fontSize: '0.92rem', fontWeight: 800, color: '#0f172a' }}>
                    Porque esta Empresa se Tornou Candidata? (Evidência de Problema &amp; 4 Pilares)
                  </div>
                  <p style={{ margin: '0.25rem 0 0', fontSize: '0.8rem', color: '#334155', lineHeight: 1.4 }}>
                    {dossier.primary_story}
                  </p>
                </div>
                <button
                  onClick={handleRefreshOriginDossier}
                  disabled={refreshingOrigin}
                  style={{
                    backgroundColor: '#0f766e',
                    color: '#ffffff',
                    border: 'none',
                    borderRadius: '7px',
                    padding: '0.45rem 0.75rem',
                    fontSize: '0.75rem',
                    fontWeight: 600,
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '0.35rem',
                    cursor: refreshingOrigin ? 'wait' : 'pointer',
                    whiteSpace: 'nowrap',
                  }}
                >
                  {refreshingOrigin ? <Loader2 size={13} className="spin" /> : <RefreshCw size={13} />}
                  {refreshingOrigin ? 'A pesquisar Notícias & ESG...' : 'Pesquisar Notícias & Relatório ESG'}
                </button>
              </div>

              {/* Bloco Explícito do Problema / Necessidade Comprovada */}
              {(dossier as any).commercial_approach && (() => {
                const ca = (dossier as any).commercial_approach;
                const isHot = ca.tipo_dor_lead === 'Dor Explícita';
                const isWarm = ca.tipo_dor_lead === 'I&D Ativo / Histórico';
                const bg = isHot ? '#FEF2F2' : isWarm ? '#EFF6FF' : '#F8FAFC';
                const border = isHot ? '#FECACA' : isWarm ? '#BFDBFE' : '#CBD5E1';
                const accent = isHot ? '#B91C1C' : isWarm ? '#1D4ED8' : '#334155';
                return (
                  <div style={{ backgroundColor: bg, border: `1px solid ${border}`, borderLeft: `4px solid ${accent}`, borderRadius: '2px', padding: '0.65rem 0.9rem', fontSize: '0.77rem' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.4rem', marginBottom: '0.2rem' }}>
                      <strong style={{ color: accent }}>Abordagem Comercial ({ca.badge_label}): {ca.approach_title}</strong>
                      <span style={{ fontSize: '0.68rem', fontWeight: 700, color: accent }}>{ca.score_band}</span>
                    </div>
                    <div style={{ color: '#1E293B', lineHeight: 1.4 }}>{ca.approach_summary}</div>
                  </div>
                );
              })()}

              <div style={{
                backgroundColor: dossier.has_explicit_problem !== false ? '#ecfdf5' : '#fffbeb',
                border: dossier.has_explicit_problem !== false ? '1px solid #6ee7b7' : '1px solid #fde68a',
                borderRadius: '8px',
                padding: '0.7rem 0.9rem',
                fontSize: '0.78rem',
              }}>
                <div style={{ fontWeight: 800, color: dossier.has_explicit_problem !== false ? '#065f46' : '#92400e', marginBottom: '0.2rem' }}>
                  {dossier.has_explicit_problem !== false
                    ? `Problema / Necessidade Comprovada${dossier.problem_category ? ` • ${dossier.problem_category}` : ''}`
                    : 'Sem problema explícito confirmado nos sinais atuais'}
                </div>
                <div style={{ color: '#0f172a', lineHeight: 1.45 }}>
                  {dossier.problem_summary || 'Sem resumo técnico explícito registado nos sinais atuais.'}
                </div>
              </div>

              {/* Bloco Diagnóstico de Oportunidade & Ângulo Science 351 */}
              {dossier.opportunity_diagnosis && (
                <div style={{
                  backgroundColor: '#F4F8FF',
                  border: '1px solid #C7D7FE',
                  borderRadius: '2px',
                  padding: '0.85rem 1rem',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '0.6rem',
                }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.4rem' }}>
                    <div style={{ fontSize: '0.84rem', fontWeight: 700, color: '#031B4E', display: 'flex', alignItems: 'center', gap: '0.4rem', fontFamily: "'Ubuntu', sans-serif" }}>
                      <Beaker size={15} color="#1724A9" />
                      Diagnóstico de Oportunidade &amp; Ângulo Science 351
                    </div>
                    {dossier.opportunity_diagnosis.detected_consortia.length > 0 && (
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.35rem' }}>
                        {dossier.opportunity_diagnosis.detected_consortia.map((cons) => (
                          <span
                            key={cons}
                            style={{
                              fontSize: '0.68rem',
                              fontWeight: 700,
                              backgroundColor: '#EEF2FF',
                              color: '#1724A9',
                              border: '1px solid #C7D7FE',
                              padding: '0.15rem 0.5rem',
                              borderRadius: '2px',
                            }}
                          >
                            {cons}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>

                  <div style={{
                    backgroundColor: '#ffffff',
                    borderRadius: '2px',
                    border: '1px solid #E4E4E4',
                    padding: '0.65rem 0.85rem',
                    fontSize: '0.77rem',
                    color: '#000000',
                    lineHeight: 1.45,
                  }}>
                    <strong style={{ color: '#031B4E' }}>Gargalo Químico / Industrial Implícito: </strong>
                    {dossier.opportunity_diagnosis.chemical_bottleneck}
                  </div>
                </div>
              )}

              {(() => {
                const newsFound = dossier.pillars.media_news.found;
                const jobsFound = dossier.pillars.job_postings.found;
                const esgRdFound = dossier.pillars.esg_and_rd.found;
                const esgRdAny = dossier.pillars.esg_and_rd as any;
                const p4ProjectNames: string[] = Array.isArray(esgRdAny.project_names) ? esgRdAny.project_names : [];
                const p4TriggeringPain: string = esgRdAny.triggering_technical_pain || '';

                const emptyBadges: { label: string; status: string }[] = [];
                if (!newsFound) emptyBadges.push({ label: 'Comunicação Social', status: 'Sem registo' });
                if (!jobsFound) emptyBadges.push({ label: 'Vagas Técnicas', status: 'Sem registo' });
                if (!esgRdFound) emptyBadges.push({ label: 'ESG / I&D', status: 'Sem dor aberta detetada' });

                return (
                  <>
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: '0.75rem' }}>
                      {/* Pilar 1: Contexto Setorial & Regulatório */}
                      <div style={{ backgroundColor: '#ffffff', borderRadius: '2px', padding: '0.85rem', border: '1px solid #E4E4E4' }}>
                        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '0.35rem' }}>
                          <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem', fontWeight: 700, fontSize: '0.78rem', color: '#031B4E', fontFamily: "'Ubuntu', sans-serif" }}>
                            <Scale size={14} color="#1724A9" /> 1. Contexto Setorial &amp; Regulatório
                          </span>
                          <span style={{ fontSize: '0.62rem', fontWeight: 700, backgroundColor: '#F4F8FF', color: '#1724A9', border: '1px solid #C7D7FE', padding: '0.1rem 0.35rem', borderRadius: '2px' }}>
                            Enquadramento
                          </span>
                        </div>
                        <div style={{ fontSize: '0.75rem', fontWeight: 600, color: '#000000', marginBottom: '0.25rem' }}>
                          {dossier.pillars.regulatory_typology.summary}
                        </div>
                        <p style={{ margin: 0, fontSize: '0.73rem', color: '#4A5568', lineHeight: 1.4 }}>
                          {dossier.pillars.regulatory_typology.explanation}
                        </p>
                      </div>

                      {/* Pilar 2: Comunicação Social / Notícias (apenas se houver provas reais) */}
                      {newsFound && (
                        <div style={{ backgroundColor: '#ffffff', borderRadius: '2px', padding: '0.85rem', border: dossier.pillars.media_news.was_primary_creation_reason ? '2px solid #1724A9' : '1px solid #E4E4E4' }}>
                          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '0.35rem' }}>
                            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem', fontWeight: 700, fontSize: '0.78rem', color: '#031B4E', fontFamily: "'Ubuntu', sans-serif" }}>
                              <Newspaper size={14} color="#1724A9" /> 2. Comunicação Social / Notícias
                            </span>
                            <span style={{ fontSize: '0.64rem', fontWeight: 700, backgroundColor: '#EEF2FF', color: '#1724A9', border: '1px solid #C7D7FE', padding: '0.1rem 0.35rem', borderRadius: '2px' }}>
                              {dossier.pillars.media_news.count} encontrada(s)
                            </span>
                          </div>
                          <p style={{ margin: '0 0 0.35rem', fontSize: '0.73rem', color: '#4A5568', lineHeight: 1.4 }}>
                            {dossier.pillars.media_news.summary}
                          </p>
                          {dossier.pillars.media_news.items.slice(0, 2).map((n) => (
                            <div key={n.id} style={{ fontSize: '0.72rem', backgroundColor: '#F8FAFC', padding: '0.35rem 0.45rem', borderRadius: '2px', border: '1px solid #E4E4E4', marginTop: '0.25rem' }}>
                              <div style={{ fontWeight: 600, color: '#000000' }}>{n.title}</div>
                              {n.source_url && (
                                <a href={n.source_url} target="_blank" rel="noreferrer" style={{ color: '#1724A9', fontSize: '0.68rem', textDecoration: 'underline' }}>
                                  Abrir notícia ({n.source_name})
                                </a>
                              )}
                            </div>
                          ))}
                        </div>
                      )}

                      {/* Pilar 3: Anúncios de Emprego (apenas se houver vagas técnicas reais) */}
                      {jobsFound && (
                        <div style={{ backgroundColor: '#ffffff', borderRadius: '2px', padding: '0.85rem', border: dossier.pillars.job_postings.was_primary_creation_reason ? '2px solid #B45309' : '1px solid #E4E4E4' }}>
                          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '0.35rem' }}>
                            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem', fontWeight: 700, fontSize: '0.78rem', color: '#92400e', fontFamily: "'Ubuntu', sans-serif" }}>
                              <Briefcase size={14} /> 3. Anúncio de Emprego / Competências
                            </span>
                            <span style={{ fontSize: '0.64rem', fontWeight: 700, backgroundColor: '#fef3c7', color: '#92400e', padding: '0.1rem 0.35rem', borderRadius: '2px' }}>
                              {dossier.pillars.job_postings.count} vaga(s)
                            </span>
                          </div>
                          <p style={{ margin: '0 0 0.35rem', fontSize: '0.73rem', color: '#4A5568', lineHeight: 1.4 }}>
                            {dossier.pillars.job_postings.summary}
                          </p>
                          {dossier.pillars.job_postings.items.slice(0, 2).map((j) => (
                            <div key={j.id} style={{ fontSize: '0.72rem', backgroundColor: '#fffbeb', padding: '0.35rem 0.45rem', borderRadius: '2px', border: '1px solid #fde68a', marginTop: '0.25rem' }}>
                              <div style={{ fontWeight: 600, color: '#000000' }}>{j.title}</div>
                              <div style={{ fontSize: '0.68rem', color: '#78350f' }}>{j.source_name}</div>
                              {j.source_url && (
                                <a href={j.source_url} target="_blank" rel="noreferrer" style={{ color: '#b45309', fontSize: '0.68rem', textDecoration: 'underline' }}>
                                  Ver anúncio original
                                </a>
                              )}
                            </div>
                          ))}
                        </div>
                      )}

                      {/* Pilar 4: Relatório ESG / Lacunas & Projetos I&D com Dor Técnica Despoletadora */}
                      {esgRdFound && (
                        <div style={{ backgroundColor: '#ffffff', borderRadius: '2px', padding: '0.85rem', border: dossier.pillars.esg_and_rd.was_primary_creation_reason ? '2px solid #1724A9' : '1px solid #E4E4E4' }}>
                          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '0.4rem', flexWrap: 'wrap', gap: '0.3rem' }}>
                            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem', fontWeight: 700, fontSize: '0.78rem', color: '#031B4E', fontFamily: "'Ubuntu', sans-serif" }}>
                              <Leaf size={14} color="#0D7A5F" /> 4. Relatório ESG / Lacunas &amp; I&amp;D
                            </span>
                            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.25rem' }}>
                              {p4ProjectNames.slice(0, 3).map((pname) => (
                                <span key={pname} style={{ fontSize: '0.64rem', fontWeight: 700, backgroundColor: '#EEF2FF', color: '#1724A9', border: '1px solid #C7D7FE', padding: '0.1rem 0.4rem', borderRadius: '2px' }}>
                                  {pname}
                                </span>
                              ))}
                              {dossier.pillars.esg_and_rd.esg_count > 0 && (
                                <span style={{ fontSize: '0.64rem', fontWeight: 700, backgroundColor: '#ECFDF5', color: '#065F46', border: '1px solid #A7F3D0', padding: '0.1rem 0.4rem', borderRadius: '2px' }}>
                                  {dossier.pillars.esg_and_rd.esg_count} ESG/EINF
                                </span>
                              )}
                            </div>
                          </div>

                          {p4TriggeringPain && (
                            <div style={{ fontSize: '0.73rem', color: '#000000', backgroundColor: '#F4F8FF', borderLeft: '3px solid #1724A9', padding: '0.45rem 0.6rem', marginBottom: '0.4rem', lineHeight: 1.4 }}>
                              <strong style={{ color: '#031B4E' }}>Dor Técnica Despoletadora: </strong>
                              {p4TriggeringPain}
                            </div>
                          )}

                          {[...dossier.pillars.esg_and_rd.esg_items, ...dossier.pillars.esg_and_rd.rd_items].slice(0, 2).map((item) => (
                            <div key={item.id} style={{ fontSize: '0.72rem', backgroundColor: '#F8FAFC', padding: '0.35rem 0.5rem', borderRadius: '2px', border: '1px solid #E4E4E4', marginTop: '0.25rem' }}>
                              <div style={{ fontWeight: 600, color: '#000000' }}>{(item as any).project_display_name || item.title}</div>
                              {item.excerpt && <div style={{ fontSize: '0.68rem', color: '#4A5568', marginTop: '0.1rem' }}>{item.excerpt}</div>}
                              {item.source_url && (
                                <a href={item.source_url} target="_blank" rel="noreferrer" style={{ color: '#1724A9', fontSize: '0.68rem', textDecoration: 'underline' }}>
                                  Abrir fonte ({item.signal_type})
                                </a>
                              )}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>

                    {/* Badges discretos para pilares sem evidências (compactados em vez de cartões vazios) */}
                    {emptyBadges.length > 0 && (
                      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '0.45rem', paddingTop: '0.15rem' }}>
                        <span style={{ fontSize: '0.68rem', fontWeight: 600, color: '#64748B' }}>Pilares sem evidência ativa:</span>
                        {emptyBadges.map((b) => (
                          <span
                            key={b.label}
                            style={{
                              fontSize: '0.68rem',
                              color: '#64748B',
                              backgroundColor: '#FFFFFF',
                              border: '1px solid #E4E4E4',
                              borderRadius: '2px',
                              padding: '0.12rem 0.45rem',
                            }}
                          >
                            {b.label}: <strong>{b.status}</strong>
                          </span>
                        ))}
                      </div>
                    )}
                  </>
                );
              })()}
            </div>
          )}

          {/* Sinais de Mercado & Provas de Dor Técnica Detetados (apenas provas factuais; badges de ecossistema movidos para o cabeçalho) */}
          {(() => {
            const proofSignals = signals.filter(
              (s: any) => s.signal_role !== 'ecosystem_badge' && s.signal_role !== 'internal_hypothesis'
            );

            if (proofSignals.length === 0) return null;

            return (
              <div style={{ backgroundColor: '#FFFFFF', borderRadius: '2px', border: '1px solid #E4E4E4', padding: '1rem 1.25rem' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', color: '#031B4E', fontWeight: 700, fontSize: '0.88rem', marginBottom: '0.65rem', fontFamily: "'Ubuntu', sans-serif" }}>
                  <Radio size={16} color="#1724A9" /> Sinais de Mercado &amp; Provas de Dor Técnica Detetados ({proofSignals.length})
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
                  {proofSignals.map((sig) => (
                    <div key={sig.id} style={{ backgroundColor: '#F8FAFC', borderRadius: '2px', border: '1px solid #E4E4E4', padding: '0.65rem 0.85rem', fontSize: '0.8rem' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.4rem' }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', flexWrap: 'wrap' }}>
                          <span style={{ backgroundColor: '#EEF2FF', color: '#1724A9', border: '1px solid #C7D7FE', fontSize: '0.68rem', fontWeight: 700, padding: '0.1rem 0.45rem', borderRadius: '2px' }}>
                            {sig.signal_type}
                          </span>
                          <strong style={{ color: '#000000' }}>{sig.title}</strong>
                        </div>
                        {sig.source_url && (
                          <a
                            href={sig.source_url}
                            target="_blank"
                            rel="noreferrer"
                            style={{ color: '#1724A9', fontSize: '0.73rem', fontWeight: 600, display: 'inline-flex', alignItems: 'center', gap: '0.2rem', textDecoration: 'underline' }}
                          >
                            Ver Fonte Original <ExternalLink size={11} />
                          </a>
                        )}
                      </div>
                      {sig.excerpt && <p style={{ margin: '0.3rem 0 0', color: '#334155', fontSize: '0.76rem', lineHeight: 1.4 }}>{sig.excerpt}</p>}
                      <div style={{ fontSize: '0.68rem', color: '#64748B', marginTop: '0.25rem' }}>
                        Fonte: {sig.source_name}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            );
          })()}

          {/* PASSO 1: Motor Científico Multi-Fonte (Química + Mecânica + Anti-Alucinação) */}
          <div style={{
            border: '1px solid #E4E4E4',
            borderLeft: '4px solid #1724A9',
            backgroundColor: '#FFFFFF',
            borderRadius: '2px',
            padding: '1.4rem'
          }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.75rem', flexWrap: 'wrap', gap: '0.5rem' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                <Sparkles size={18} color="#1724A9" />
                <h4 style={{ fontSize: '0.96rem', fontWeight: 700, color: '#031B4E', textTransform: 'uppercase', letterSpacing: '0.04em', margin: 0 }}>
                  Passo 1: Análise Científica Multi-Fonte (Química + Mecânica)
                </h4>
              </div>
              <button
                onClick={fetchRAGSimulation}
                disabled={loadingRag}
                style={{
                  backgroundColor: loadingRag ? '#8A91AC' : '#1724A9',
                  color: '#FFFFFF',
                  border: 'none',
                  padding: '0.5rem 1rem',
                  borderRadius: '2px',
                  fontSize: '0.74rem',
                  fontWeight: 700,
                  textTransform: 'uppercase',
                  letterSpacing: '0.04em',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '0.4rem',
                  cursor: loadingRag ? 'not-allowed' : 'pointer'
                }}
              >
                {loadingRag
                  ? 'A consultar OpenAlex, S2, EPMC, NTRS & PubChem...'
                  : ragBrief
                  ? 'Reatualizar Pesquisa Científica Multi-Fonte'
                  : 'Acionar Pesquisa Científica Multi-Fonte'}
              </button>
            </div>

            {ragBrief ? (
              <FeasibilityReportView report={ragBrief} country={lead.country} />
            ) : (
              <p style={{ fontSize: '0.85rem', color: '#047857' }}>
                A pesquisa científica multi-fonte corre automaticamente em fila para todas as leads encontradas (consultando OpenAlex, Semantic Scholar, Europe PMC, Crossref, PubChem, EPO OPS, DIGITAL.CSIC, OEPM/INVENES e CORDIS UE). Se esta lead ainda estiver em fila, pode clicar no botão acima para a priorizar de imediato.
              </p>
            )}

            {(lead.feasibility_status === 'NO_VIABLE_SOLUTION' || ragBrief?.feasibility_status === 'NO_VIABLE_SOLUTION') && (
              <div style={{ marginTop: '1.1rem', padding: '1rem', borderRadius: '10px', backgroundColor: '#fffbeb', border: '1px solid #f59e0b' }}>
                <div style={{ fontSize: '0.9rem', fontWeight: 800, color: '#92400e', marginBottom: '0.5rem' }}>
                  Área 2 — Revisão Manual pelo Cientista (Lead sem Solução Automática)
                </div>
                <p style={{ fontSize: '0.78rem', color: '#78350f', margin: '0 0 0.75rem' }}>
                  Insira uma solução alternativa manual (promovendo a lead para <strong>VIABLE_CANDIDATES (Solução Cientista)</strong>) ou reescreva o desafio técnico para re-executar o motor RAG global.
                </p>

                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '0.75rem', marginBottom: '0.75rem' }}>
                  <div>
                    <label style={{ display: 'block', fontSize: '0.73rem', fontWeight: 700, color: '#78350f', marginBottom: '0.2rem' }}>
                      Título da Formulação / Rota Alternativa:
                    </label>
                    <input
                      value={manualTitle}
                      onChange={(e) => setManualTitle(e.target.value)}
                      placeholder="Ex: Dispersão aquosa híbrida sílica-polímero PFAS-free"
                      style={{ width: '100%', fontSize: '0.8rem' }}
                    />
                  </div>
                  <div>
                    <label style={{ display: 'block', fontSize: '0.73rem', fontWeight: 700, color: '#78350f', marginBottom: '0.2rem' }}>
                      Compostos / Ativos (separados por vírgula):
                    </label>
                    <input
                      value={manualCompounds}
                      onChange={(e) => setManualCompounds(e.target.value)}
                      placeholder="Ex: Poliéster aquoso, Sílica coloidal, Cera de carnaúba"
                      style={{ width: '100%', fontSize: '0.8rem' }}
                    />
                  </div>
                  <div>
                    <label style={{ display: 'block', fontSize: '0.73rem', fontWeight: 700, color: '#78350f', marginBottom: '0.2rem' }}>
                      Ensaios Laboratoriais (ASTM/ISO separados por ;):
                    </label>
                    <input
                      value={manualTests}
                      onChange={(e) => setManualTests(e.target.value)}
                      style={{ width: '100%', fontSize: '0.8rem' }}
                    />
                  </div>
                  <div>
                    <label style={{ display: 'block', fontSize: '0.73rem', fontWeight: 700, color: '#78350f', marginBottom: '0.2rem' }}>
                      Patamar de Custo (1–5):
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={5}
                      value={manualCostTier}
                      onChange={(e) => setManualCostTier(Number(e.target.value))}
                      style={{ width: '100%', fontSize: '0.8rem' }}
                    />
                  </div>
                </div>

                <div style={{ marginBottom: '0.75rem' }}>
                  <label style={{ display: 'block', fontSize: '0.73rem', fontWeight: 700, color: '#78350f', marginBottom: '0.2rem' }}>
                    Racional Técnico-Científico da Solução Manual:
                  </label>
                  <textarea
                    rows={2}
                    value={manualRationale}
                    onChange={(e) => setManualRationale(e.target.value)}
                    placeholder="Descreva o mecanismo químico, janela térmica e aplicabilidade na linha do cliente..."
                    style={{ width: '100%', fontSize: '0.8rem', padding: '0.45rem', borderRadius: '6px', border: '1px solid #fcd34d' }}
                  />
                </div>

                <button
                  type="button"
                  onClick={handleSaveManualSolution}
                  disabled={savingManualSolution || !manualTitle.trim() || !manualRationale.trim()}
                  style={{
                    backgroundColor: '#059669',
                    color: '#ffffff',
                    border: 'none',
                    borderRadius: '6px',
                    padding: '0.45rem 0.95rem',
                    fontSize: '0.78rem',
                    fontWeight: 700,
                    cursor: 'pointer',
                  }}
                >
                  {savingManualSolution ? 'A gravar...' : 'Gravar Solução Manual → VIABLE_CANDIDATES (Solução Cientista)'}
                </button>

                <div style={{ marginTop: '0.9rem', paddingTop: '0.75rem', borderTop: '1px dashed #f59e0b' }}>
                  <div style={{ fontSize: '0.76rem', fontWeight: 700, color: '#78350f', marginBottom: '0.4rem' }}>
                    Ou reescrever Substrato / Desafio Técnico e re-executar RAG Global:
                  </div>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.6rem', marginBottom: '0.5rem' }}>
                    <input
                      value={rewriteSubstrate}
                      onChange={(e) => setRewriteSubstrate(e.target.value)}
                      placeholder="Substrato / Material"
                      style={{ width: '100%', fontSize: '0.78rem' }}
                    />
                    <input
                      value={rewriteChallenge}
                      onChange={(e) => setRewriteChallenge(e.target.value)}
                      placeholder="Novo Desafio Técnico"
                      style={{ width: '100%', fontSize: '0.78rem' }}
                    />
                  </div>
                  <button
                    type="button"
                    onClick={handleRewriteAndRerunRag}
                    disabled={rewritingRag || !rewriteChallenge.trim()}
                    style={{
                      backgroundColor: '#d97706',
                      color: '#ffffff',
                      border: 'none',
                      borderRadius: '6px',
                      padding: '0.4rem 0.85rem',
                      fontSize: '0.76rem',
                      fontWeight: 700,
                      cursor: 'pointer',
                    }}
                  >
                    {rewritingRag ? 'A re-executar RAG Global...' : 'Reescrever Desafio & Re-executar RAG'}
                  </button>
                </div>

                {manualStatusMsg && (
                  <div style={{ marginTop: '0.6rem', fontSize: '0.76rem', fontWeight: 700, color: '#065f46' }}>
                    {manualStatusMsg}
                  </div>
                )}
              </div>
            )}
          </div>

          {/* PASSO 2: Validação Humana Obrigatória pelos Cientistas (Fase 3 da proposta) */}
          <div style={{
            border: '1px solid #E4E4E4',
            borderLeft: '4px solid #031B4E',
            backgroundColor: '#F4F8FF',
            borderRadius: '2px',
            padding: '1.4rem'
          }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.6rem' }}>
              <CheckCircle size={18} color="#031B4E" />
              <h4 style={{ fontSize: '0.96rem', fontWeight: 700, color: '#031B4E', textTransform: 'uppercase', letterSpacing: '0.04em', margin: 0 }}>
                Passo 2: Validação Humana Obrigatória (Cientistas Seniores da Science 351)
              </h4>
            </div>
            <p style={{ fontSize: '0.78rem', color: '#3368C6', marginBottom: '1rem' }}>
              "Validação Humana Obrigatória: cientistas seniores revêem antes de qualquer proposta comercial formal."
            </p>

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: '1rem' }}>
              <div>
                <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#031B4E', marginBottom: '0.3rem' }}>
                  Cientista Responsável pela Homologação:
                </label>
                <input 
                  type="text" 
                  value={scientistName} 
                  onChange={(e) => setScientistName(e.target.value)}
                  style={{ width: '100%', fontSize: '0.85rem' }} 
                />
              </div>

              <div>
                <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#031B4E', marginBottom: '0.3rem' }}>
                  Parecer Técnico &amp; Incompatibilidades Reportadas:
                </label>
                <input 
                  type="text" 
                  value={scientistNotes} 
                  onChange={(e) => setScientistNotes(e.target.value)}
                  style={{ width: '100%', fontSize: '0.85rem' }} 
                />
              </div>
            </div>

            <div style={{ display: 'flex', gap: '0.75rem', marginTop: '1rem' }}>
              <button
                onClick={() => handleScientistApproval(true)}
                disabled={savingScientist}
                style={{
                  backgroundColor: '#1724A9',
                  color: '#FFFFFF',
                  border: 'none',
                  padding: '0.5rem 1rem',
                  borderRadius: '2px',
                  fontSize: '0.75rem',
                  fontWeight: 700,
                  textTransform: 'uppercase',
                  letterSpacing: '0.04em',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '0.4rem',
                  cursor: 'pointer'
                }}
              >
                <CheckCircle size={15} /> Homologar Hipóteses Científicas
              </button>
              <button
                onClick={() => handleScientistApproval(false)}
                disabled={savingScientist}
                style={{
                  backgroundColor: '#FFFFFF',
                  color: '#B91C1C',
                  border: '1px solid #FECACA',
                  padding: '0.5rem 1rem',
                  borderRadius: '2px',
                  fontSize: '0.75rem',
                  fontWeight: 700,
                  textTransform: 'uppercase',
                  letterSpacing: '0.04em',
                  cursor: 'pointer'
                }}
              >
                Solicitar Revisão Adicional
              </button>
            </div>
          </div>

          {/* PASSO 3: Orçamentação Paramétrica & CPQ Assistido (Fase 4 da proposta) */}
          {(() => {
            const leadTaxRule = getTaxIncentiveRule(lead.country);
            const isPtLead = leadTaxRule.country === 'PT';
            const isChLead = leadTaxRule.country === 'CH';
            const trackTaxTag = isPtLead
              ? 'SIFIDE'
              : isChLead
              ? 'Bilateral CH (sem STAF)'
              : leadTaxRule.country === 'ES'
              ? 'Líq. est. Art. 35 LIS'
              : `Líq. est. ${leadTaxRule.country}`;
            const getTrackNetCost = (t: ProjectTrack) =>
              isChLead
                ? t.estimated_price
                : t.net_cost_after_tax_credit ??
                  (t.tax_credit_rate != null
                    ? t.net_cost_sifide
                    : isPtLead
                    ? t.net_cost_sifide
                    : Math.round(t.estimated_price * (1 - leadTaxRule.rate) * 100) / 100);
            return (
          <div style={{
            border: '1px solid #E4E4E4',
            borderLeft: '4px solid #3368C6',
            backgroundColor: '#FFFFFF',
            borderRadius: '2px',
            padding: '1.4rem'
          }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: '0.5rem', marginBottom: '0.75rem' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                <Calculator size={18} color="#1724A9" />
                <h4 style={{ fontSize: '0.96rem', fontWeight: 700, color: '#031B4E', textTransform: 'uppercase', letterSpacing: '0.04em', margin: 0 }}>
                  Passo 3: Orçamentação Paramétrica CPQ &amp; {isPtLead ? 'Simulação Fiscal SIFIDE II' : isChLead ? 'Enquadramento Bilateral CH (Sem STAF Art. 25a)' : `Enquadramento Fiscal (${leadTaxRule.label})`}
                </h4>
              </div>
              {(ragBrief?.cost_unit || ragBrief?.sector_regime?.cost_unit) && (
                <span style={{ fontSize: '0.7rem', fontWeight: 700, backgroundColor: '#F4F8FF', color: '#031B4E', border: '1px solid #C7D2FE', padding: '0.18rem 0.55rem', borderRadius: '2px' }}>
                  Unidade: {ragBrief.cost_unit || ragBrief.sector_regime?.cost_unit}
                </span>
              )}
            </div>

            {isChLead && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.55rem', marginBottom: '1rem' }}>
                {lead.is_open_innovation ? (
                  <div style={{ backgroundColor: '#ECFDF5', border: '1px solid #6EE7B7', borderLeft: '4px solid #059669', borderRadius: '2px', padding: '0.7rem 0.9rem', fontSize: '0.76rem', color: '#064E3B', lineHeight: 1.45 }}>
                    <div style={{ fontWeight: 800, color: '#047857', display: 'flex', alignItems: 'center', gap: '0.35rem', marginBottom: '0.2rem' }}>
                      🚀 Exceção Legal Suíça (UWG Art. 3(1)(o)) — Resposta Direta a Desafio Público Desbloqueada
                    </div>
                    Esta empresa publicou um <strong>Desafio de Inovação Aberta Ativo</strong>. Responder diretamente a um chamamento público de inovação constitui contacto legítimo B2B solicitado, desbloqueando a resposta direta com identificação completa do remetente e opção de opt-out.
                  </div>
                ) : (
                  <div style={{ backgroundColor: '#FEF2F2', border: '1px solid #FECACA', borderLeft: '4px solid #DC2626', borderRadius: '2px', padding: '0.7rem 0.9rem', fontSize: '0.76rem', color: '#7F1D1D', lineHeight: 1.45 }}>
                    <div style={{ fontWeight: 800, color: '#B91C1C', display: 'flex', alignItems: 'center', gap: '0.35rem', marginBottom: '0.2rem' }}>
                      <AlertTriangle size={14} /> Conformidade Legal Suíça (UWG Art. 3(1)(o) &amp; revFADP) — Cold Email em Massa BLOQUEADO
                    </div>
                    Envio automatizado de cold emails em massa exige opt-in prévio na Suíça. Canal obrigatório de 1.º contacto:{' '}
                    <strong>LinkedIn / Telefone / Abordagem Executiva 1-a-1</strong>, com identificação completa do remetente e opção explícita de opt-out.
                  </div>
                )}
                <div style={{ backgroundColor: '#EFF6FF', border: '1px solid #BFDBFE', borderLeft: '4px solid #1D4ED8', borderRadius: '2px', padding: '0.7rem 0.9rem', fontSize: '0.76rem', color: '#1E3A8A', lineHeight: 1.45 }}>
                  <div style={{ fontWeight: 800, color: '#1E40AF', marginBottom: '0.2rem' }}>
                    Rigor Fiscal Suíça (Art. 25a STAF) &amp; Enquadramento Bilateral CH–PT
                  </div>
                  A super-dedução cantonal suíça <strong>Art. 25a STAF não se aplica a I&amp;D executado em Portugal</strong> (0% crédito STAF). O retorno económico assenta na eficiência de custo laboratorial em Portugal face aos custos internos na Suíça, na conformidade regulatória para exportação UE (<strong>PPWR, REACH, ESPR</strong>) e na elegibilidade para projetos colaborativos bilaterais <strong>Innosuisse + ANI / Eurostars / Eureka</strong>.
                </div>
              </div>
            )}

            {ragBrief?.project_tracks && ragBrief.project_tracks.length > 0 && (() => {
              const tracks = ragBrief.project_tracks;
              const trackA = tracks.find((t) => t.track_id === 'A');
              const trackB = tracks.find((t) => t.track_id === 'B');
              const hasBoth = Boolean(trackA && trackB);
              const totalPriceAll = tracks.reduce((acc, t) => acc + (Number(t.estimated_price) || 0), 0);
              const totalNetAll = tracks.reduce((acc, t) => acc + (Number(getTrackNetCost(t)) || 0), 0);

              return (
                <div style={{ backgroundColor: '#F4F8FF', border: '1px solid #C7D2FE', borderRadius: '2px', padding: '0.85rem', marginBottom: '1rem' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', fontSize: '0.74rem', fontWeight: 700, color: '#031B4E', marginBottom: '0.55rem', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                    <Layers size={15} color="#1724A9" />
                    Adjudicação Modular por Dor Identificada
                  </div>
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: '0.55rem' }}>
                    {trackA && (
                      <button
                        type="button"
                        onClick={() => handleSelectProjectTracks('A')}
                        style={{
                          textAlign: 'left',
                          padding: '0.6rem 0.75rem',
                          borderRadius: '2px',
                          border: selectedTracks === 'A' ? '2px solid #1724A9' : '1px solid #E4E4E4',
                          backgroundColor: selectedTracks === 'A' ? '#EEF2FF' : '#FFFFFF',
                          cursor: 'pointer',
                        }}
                      >
                        <div style={{ fontSize: '0.75rem', fontWeight: 700, color: selectedTracks === 'A' ? '#1724A9' : '#031B4E' }}>
                          {hasBoth ? 'Apenas Linha A' : 'Linha A'}
                        </div>
                        <div style={{ fontSize: '0.71rem', color: '#656565', marginTop: '0.15rem', lineHeight: 1.3 }}>
                          {trackA.pain_title}
                        </div>
                        <div style={{ fontSize: '0.72rem', fontWeight: 700, color: '#1724A9', marginTop: '0.25rem' }}>
                          €{trackA.estimated_price.toLocaleString('pt-PT')} ({trackTaxTag}: €{getTrackNetCost(trackA).toLocaleString('pt-PT')})
                        </div>
                      </button>
                    )}

                    {trackB && (
                      <button
                        type="button"
                        onClick={() => handleSelectProjectTracks('B')}
                        style={{
                          textAlign: 'left',
                          padding: '0.6rem 0.75rem',
                          borderRadius: '2px',
                          border: selectedTracks === 'B' ? '2px solid #1724A9' : '1px solid #E4E4E4',
                          backgroundColor: selectedTracks === 'B' ? '#EEF2FF' : '#FFFFFF',
                          cursor: 'pointer',
                        }}
                      >
                        <div style={{ fontSize: '0.75rem', fontWeight: 700, color: selectedTracks === 'B' ? '#1724A9' : '#031B4E' }}>
                          Apenas Linha B
                        </div>
                        <div style={{ fontSize: '0.71rem', color: '#656565', marginTop: '0.15rem', lineHeight: 1.3 }}>
                          {trackB.pain_title}
                        </div>
                        <div style={{ fontSize: '0.72rem', fontWeight: 700, color: '#1724A9', marginTop: '0.25rem' }}>
                          €{trackB.estimated_price.toLocaleString('pt-PT')} ({trackTaxTag}: €{getTrackNetCost(trackB).toLocaleString('pt-PT')})
                        </div>
                      </button>
                    )}

                    {hasBoth && (
                      <button
                        type="button"
                        onClick={() => handleSelectProjectTracks('ALL')}
                        style={{
                          textAlign: 'left',
                          padding: '0.6rem 0.75rem',
                          borderRadius: '2px',
                          border: selectedTracks === 'ALL' ? '2px solid #1724A9' : '1px solid #E4E4E4',
                          backgroundColor: selectedTracks === 'ALL' ? '#EEF2FF' : '#FFFFFF',
                          cursor: 'pointer',
                        }}
                      >
                        <div style={{ fontSize: '0.75rem', fontWeight: 700, color: selectedTracks === 'ALL' ? '#1724A9' : '#031B4E' }}>
                          Ambas (Linha A + B)
                        </div>
                        <div style={{ fontSize: '0.71rem', color: '#656565', marginTop: '0.15rem', lineHeight: 1.3 }}>
                          Programa completo integrado ({tracks.length} linhas de I&amp;D)
                        </div>
                        <div style={{ fontSize: '0.72rem', fontWeight: 700, color: '#1724A9', marginTop: '0.25rem' }}>
                          €{totalPriceAll.toLocaleString('pt-PT')} ({trackTaxTag}: €{totalNetAll.toLocaleString('pt-PT')})
                        </div>
                      </button>
                    )}
                  </div>
                </div>
              );
            })()}

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: '1rem', marginTop: '1rem' }}>
              <div>
                <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#7c2d12', marginBottom: '0.3rem' }}>
                  Horas Investigador Sénior (120€/h):
                </label>
                <input 
                  type="number" 
                  value={benchHours} 
                  onChange={(e) => setBenchHours(Number(e.target.value))}
                  style={{ width: '100%', fontSize: '0.85rem' }} 
                />
              </div>

              <div>
                <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#7c2d12', marginBottom: '0.3rem' }}>
                  Horas Técnico Bancada (65€/h):
                </label>
                <input 
                  type="number" 
                  value={technicianHours} 
                  onChange={(e) => setTechnicianHours(Number(e.target.value))}
                  style={{ width: '100%', fontSize: '0.85rem' }} 
                />
              </div>

              <div>
                <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#7c2d12', marginBottom: '0.3rem' }}>
                  Consumíveis & Reagentes (€):
                </label>
                <input 
                  type="number" 
                  value={consumables} 
                  onChange={(e) => setConsumables(Number(e.target.value))}
                  style={{ width: '100%', fontSize: '0.85rem' }} 
                />
              </div>

              <div>
                <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#7c2d12', marginBottom: '0.3rem' }}>
                  Ajuste Comercial / Desconto (%):
                </label>
                <input 
                  type="number" 
                  value={discount} 
                  onChange={(e) => setDiscount(Number(e.target.value))}
                  style={{ width: '100%', fontSize: '0.85rem' }} 
                />
              </div>

              <div>
                <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#7c2d12', marginBottom: '0.3rem' }}>
                  Regime de Avença (160 créditos/mês):
                </label>
                <select
                  value={durationMonths}
                  onChange={(e) => setDurationMonths(Number(e.target.value) === 6 ? 6 : 3)}
                  style={{ width: '100%', fontSize: '0.85rem' }}
                >
                  <option value={3}>3 meses (renovável 3+3)</option>
                  <option value={6}>6 meses</option>
                </select>
              </div>

              <div>
                <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#7c2d12', marginBottom: '0.3rem' }}>
                  Índice Big Mac ({(lead.country || 'PT').toUpperCase()}):
                </label>
                <input
                  type="number"
                  step="0.01"
                  min="0.5"
                  max="3.0"
                  value={bigMacMultiplier}
                  onChange={(e) => setBigMacMultiplier(Number(e.target.value))}
                  style={{ width: '100%', fontSize: '0.85rem' }}
                />
              </div>

              <div>
                <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, color: '#7c2d12', marginBottom: '0.3rem' }}>
                  Idioma da Proposta / Comunicação:
                </label>
                <select
                  aria-label="Idioma da Proposta"
                  value={proposalLanguage}
                  onChange={(e) => setProposalLanguage(e.target.value as 'PT' | 'ES' | 'EN')}
                  style={{ width: '100%', fontSize: '0.85rem' }}
                >
                  <option value="PT">Português (PT)</option>
                  <option value="ES">Español (ES)</option>
                  <option value="EN">English (EN)</option>
                </select>
              </div>

              <div style={{ display: 'flex', alignItems: 'flex-end', paddingBottom: '0.2rem' }}>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', fontSize: '0.76rem', fontWeight: 700, color: '#7c2d12', cursor: 'pointer' }}>
                  <input
                    type="checkbox"
                    checked={firstContactNoPrice}
                    onChange={(e) => setFirstContactNoPrice(e.target.checked)}
                  />
                  1.º Contacto sem Preço (omitir valores ao cliente)
                </label>
              </div>
            </div>

            <div style={{ marginTop: '1.25rem' }}>
              <button
                onClick={handleGenerateProposal}
                disabled={generatingProposal}
                style={{
                  backgroundColor: '#1724A9',
                  color: '#FFFFFF',
                  border: 'none',
                  padding: '0.62rem 1.3rem',
                  borderRadius: '2px',
                  fontSize: '0.76rem',
                  fontWeight: 700,
                  textTransform: 'uppercase',
                  letterSpacing: '0.05em',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '0.5rem',
                  cursor: 'pointer'
                }}
              >
                <Calculator size={16} /> Calcular CPQ &amp; Gerar Minuta de Proposta Formal
              </button>
            </div>

            {/* Resultado do Cálculo CPQ */}
            {cpqResult && (
              <div style={{ marginTop: '1.25rem', backgroundColor: '#ffffff', padding: '1.25rem', borderRadius: '10px', border: '1px solid #fdba74' }}>
                {(cpqResult.selected_tracks || (cpqResult.selected_tracks_summary && cpqResult.selected_tracks_summary.length > 0)) && (
                  <div style={{ marginBottom: '0.85rem', padding: '0.55rem 0.75rem', backgroundColor: '#eef2ff', border: '1px solid #c7d2fe', borderRadius: '8px', display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: '0.4rem' }}>
                    <div style={{ fontSize: '0.76rem', fontWeight: 700, color: '#312e81' }}>
                      Adjudicação Modular: {cpqResult.selected_tracks === 'ALL' ? 'Ambas (Linha A + B)' : `Linha ${cpqResult.selected_tracks}`}
                      {cpqResult.selected_tracks_summary && cpqResult.selected_tracks_summary.length > 0 && (
                        <span style={{ fontWeight: 500, color: '#4338ca' }}>
                          {' — '}
                          {cpqResult.selected_tracks_summary.map((t) => `${t.track_id}: ${t.pain_title}`).join(' | ')}
                        </span>
                      )}
                    </div>
                    {cpqResult.cost_unit && (
                      <span style={{ fontSize: '0.7rem', fontWeight: 700, color: '#047857', backgroundColor: '#ecfdf5', padding: '0.12rem 0.45rem', borderRadius: '9999px' }}>
                        {cpqResult.cost_unit}
                      </span>
                    )}
                  </div>
                )}

                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '1rem', marginBottom: '1rem' }}>
                  <div>
                    <span style={{ fontSize: '0.75rem', color: '#64748b' }}>Avença I&amp;D ({cpqResult.duration_label || '3 meses'}):</span>
                    <div style={{ fontSize: '1.1rem', fontWeight: 700, color: '#0f172a' }}>
                      {cpqResult.credits_used_total ?? 0} / {cpqResult.total_credits_capacity ?? 480} créditos
                    </div>
                    <div style={{ fontSize: '0.7rem', color: '#64748b' }}>
                      {cpqResult.bench_hours}h Investigador + {cpqResult.technician_hours}h Técnico • Big Mac {cpqResult.big_mac_multiplier ?? 1}x
                    </div>
                  </div>

                  <div>
                    <span style={{ fontSize: '0.75rem', color: '#64748b' }}>
                      Valor Interno ({cpqResult.first_contact_no_price ? 'Omitido no 1.º Contacto' : 'Visível ao Cliente'}):
                    </span>
                    <div style={{ fontSize: '1.3rem', fontWeight: 800, color: '#059669' }}>
                      €{(cpqResult.monthly_retainer_eur ?? cpqResult.total_proposal_price).toLocaleString()}/mês
                    </div>
                    <div style={{ fontSize: '0.72rem', color: '#475569' }}>
                      Total: €{cpqResult.total_proposal_price.toLocaleString()} + IVA
                    </div>
                    {cpqResult.country === 'CH' && (() => {
                      const ext = cpqResult as CPQCalculationResult & {
                        monthly_retainer_chf?: number;
                        total_proposal_price_chf?: number;
                      };
                      const mChf = ext.monthly_retainer_chf ?? Math.round((cpqResult.monthly_retainer_eur ?? 0) * 0.94);
                      const tChf = ext.total_proposal_price_chf ?? Math.round(cpqResult.total_proposal_price * 0.94);
                      return (
                        <div style={{ fontSize: '0.7rem', color: '#1e40af', fontWeight: 700, marginTop: '0.2rem' }}>
                          Equiv. indicativa CHF: ~CHF {mChf.toLocaleString()}/mês · Total ~CHF {tChf.toLocaleString()}
                        </div>
                      );
                    })()}
                  </div>

                  <div style={{ backgroundColor: cpqResult.country === 'PT' ? '#f0fdf4' : '#eff6ff', padding: '0.75rem', borderRadius: '8px', border: `1px solid ${cpqResult.country === 'PT' ? '#bbf7d0' : '#bfdbfe'}` }}>
                    <span style={{ fontSize: '0.75rem', fontWeight: 700, color: cpqResult.country === 'PT' ? '#166534' : '#1e40af' }}>
                      {cpqResult.fiscal_framework?.program_name || (cpqResult.country === 'PT' ? `SIFIDE II (${cpqResult.sifide_rate})` : 'Enquadramento Fiscal & Bilateral')}
                    </span>
                    {cpqResult.country !== 'PT' ? (
                      <div style={{ fontSize: '0.74rem', color: '#1e3a8a', marginTop: '0.25rem', lineHeight: 1.4 }}>
                        {cpqResult.fiscal_framework?.summary}
                      </div>
                    ) : (
                      <>
                        <div style={{ fontSize: '1.1rem', fontWeight: 700, color: '#16a34a' }}>
                          -€{cpqResult.sifide_tax_credit.toLocaleString()} (IRC)
                        </div>
                        <div style={{ fontSize: '0.8rem', fontWeight: 700, color: '#0f172a', marginTop: '0.2rem' }}>
                          Custo Líquido Real p/ Cliente: €{cpqResult.net_cost_for_client.toLocaleString()}
                        </div>
                      </>
                    )}
                  </div>
                </div>

                {cpqResult.client_export_summary && (
                  <div style={{ marginBottom: '0.85rem', padding: '0.85rem', borderRadius: '8px', backgroundColor: '#f8fafc', border: '1px solid #cbd5e1', fontSize: '0.76rem', color: '#334155', lineHeight: 1.5 }}>
                    <div style={{ fontWeight: 700, color: '#0f172a', marginBottom: '0.45rem', display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: '0.4rem' }}>
                      <span>
                        Proposta / Comunicação Gerada ({cpqResult.proposal_language_label || proposalLanguage} • {cpqResult.first_contact_no_price ? '1.º Contacto sem Preço' : 'Com Preço Desbloqueado'})
                      </span>
                      <span style={{ fontSize: '0.7rem', color: '#475569' }}>
                        {cpqResult.multilingual_proposal?.legal_compliance_localized?.framework || cpqResult.legal_compliance?.framework}
                      </span>
                    </div>
                    <pre style={{ margin: 0, whiteSpace: 'pre-wrap', fontFamily: 'inherit', fontSize: '0.75rem', color: '#1e293b', maxHeight: '260px', overflowY: 'auto' }}>
                      {cpqResult.client_export_summary}
                    </pre>
                  </div>
                )}

                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', borderTop: '1px solid #fed7aa', paddingTop: '0.75rem' }}>
                  <span style={{ fontSize: '0.8rem', color: '#475569' }}>
                    Ficheiro Gerado: <strong>{cpqResult.pdf_filename}</strong> (Idioma: {cpqResult.proposal_language_label || proposalLanguage})
                  </span>
                  <button
                    onClick={() => {
                      const content = cpqResult.client_export_summary || '';
                      const blob = new Blob([content], { type: 'text/plain;charset=utf-8' });
                      const url = URL.createObjectURL(blob);
                      const a = document.createElement('a');
                      a.href = url;
                      a.download = cpqResult.pdf_filename || `Science351_Proposta_${lead.id}_${proposalLanguage}.txt`;
                      document.body.appendChild(a);
                      a.click();
                      document.body.removeChild(a);
                      URL.revokeObjectURL(url);
                    }}
                    style={{
                      backgroundColor: '#0f172a',
                      color: '#ffffff',
                      border: 'none',
                      padding: '0.4rem 0.8rem',
                      borderRadius: '6px',
                      fontSize: '0.8rem',
                      fontWeight: 600,
                      display: 'flex',
                      alignItems: 'center',
                      gap: '0.4rem'
                    }}
                  >
                    <Download size={14} /> Descarregar Minuta Formal em PDF
                  </button>
                </div>
              </div>
            )}
          </div>
            );
          })()}

        </div>

        {/* Footer */}
        <div style={{
          padding: '1.25rem 2rem',
          borderTop: '1px solid #e2e8f0',
          display: 'flex',
          justifyContent: 'flex-end',
          gap: '1rem',
          backgroundColor: '#f8fafc'
        }}>
          <button
            onClick={onClose}
            style={{
              backgroundColor: '#ffffff',
              border: '1px solid #cbd5e1',
              color: '#475569',
              padding: '0.5rem 1rem',
              borderRadius: '6px',
              fontWeight: 600,
              fontSize: '0.85rem'
            }}
          >
            Fechar
          </button>
          <button
            onClick={async () => {
              setExportingDossierXlsx(true);
              try {
                await downloadLeadsXlsx({ lead_id: lead.id }, `Science351_Lead_${lead.id}.xlsx`);
              } catch (e) {
                console.error(e);
                alert('Erro ao exportar XLSX desta lead.');
              } finally {
                setExportingDossierXlsx(false);
              }
            }}
            disabled={exportingDossierXlsx}
            style={{
              backgroundColor: '#0f5132',
              color: '#ffffff',
              border: 'none',
              padding: '0.5rem 1.15rem',
              borderRadius: '6px',
              fontWeight: 600,
              fontSize: '0.85rem',
              display: 'flex',
              alignItems: 'center',
              gap: '0.45rem',
              cursor: exportingDossierXlsx ? 'wait' : 'pointer'
            }}
          >
            {exportingDossierXlsx ? <Loader2 size={15} className="spin" /> : <Download size={15} />}
            {exportingDossierXlsx ? 'A exportar...' : 'Exportar Dossiê XLSX'}
          </button>
          <button
            disabled={!isScientificallyApproved || syncingCrm}
            title={
              !isScientificallyApproved
                ? 'Bloqueado: requer homologação prévia de um cientista sénior (Passo 2).'
                : 'Enviar dossiê homologado para o CRM Zoho Bigin'
            }
            onClick={async () => {
              if (!isScientificallyApproved) return;
              setSyncingCrm(true);
              try {
                const res = await fetch('http://127.0.0.1:8000/api/crm/zoho-bigin/sync-lead', {
                  method: 'POST',
                  headers: { 'Content-Type': 'application/json' },
                  body: JSON.stringify({ lead_id: lead.id }),
                });
                const payload = await res.json();
                if (!res.ok) {
                  alert(payload.detail || 'Operação bloqueada: a proposta requer homologação científica prévia.');
                  return;
                }
                alert(`Sincronização Zoho Bigin Validada: Dossiê homologado da ${lead.company_name} preparado (${payload.deals_count ?? 1} negócio(s) Deals).`);
              } catch (e) {
                console.error(e);
                alert('Erro de comunicação ao sincronizar com o Zoho Bigin.');
              } finally {
                setSyncingCrm(false);
              }
            }}
            style={{
              backgroundColor: !isScientificallyApproved ? '#E2E8F0' : '#031B4E',
              color: !isScientificallyApproved ? '#64748B' : '#FFFFFF',
              border: !isScientificallyApproved ? '1px solid #CBD5E1' : '1px solid #031B4E',
              padding: '0.5rem 1.25rem',
              borderRadius: '2px',
              fontWeight: 700,
              fontSize: '0.84rem',
              display: 'flex',
              alignItems: 'center',
              gap: '0.5rem',
              cursor: !isScientificallyApproved ? 'not-allowed' : syncingCrm ? 'wait' : 'pointer',
              opacity: !isScientificallyApproved ? 0.78 : 1,
            }}
          >
            {!isScientificallyApproved ? <Lock size={14} /> : syncingCrm ? <Loader2 size={15} className="spin" /> : <Send size={15} />}
            {syncingCrm ? 'A sincronizar...' : 'Sincronizar Dossiê Completo no CRM'}
          </button>
        </div>

      </div>
    </div>
  );
};
