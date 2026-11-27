import React, { useEffect, useState } from 'react';
import { Lightbulb, Sparkles, Building2, Factory, Download, Send, Loader2, BookOpen, CheckCircle2, Lock } from 'lucide-react';
import type { Lead, CPQCalculationResult } from '../types';

interface ScienceIdea {
  id: number;
  title: string;
  target_mode: 'client' | 'industry';
  target_lead_id?: number | null;
  target_company_name?: string;
  target_website?: string;
  target_sector?: string;
  country: string;
  substrate_material?: string;
  proposed_solution: string;
  technical_rationale?: string;
  scientific_evidence: Array<{
    source?: string;
    title?: string;
    year?: number;
    doi?: string;
    url?: string;
  }>;
  matched_leads: Array<{
    id: number;
    company_name: string;
    country: string;
    sector: string;
    website?: string;
    contact_name?: string;
    lead_score?: number;
  }>;
  proposal_language: 'PT' | 'ES' | 'EN';
  retainer_months: number;
  big_mac_multiplier: number;
  first_contact_no_price: boolean;
  proposal: CPQCalculationResult;
  status: string;
  created_at?: string;
}

interface ScienceIdeasTabProps {
  existingLeads: Lead[];
  onRefreshGlobal: () => void;
}

const SECTORS = [
  'Embalagens & Plásticos',
  'Tintas, Resinas & Químicos',
  'Agroindústria & Subprodutos',
  'Papel & Cartão',
  'Têxteis Funcionais',
  'Calçado & Borrachas Técnicas',
  'Cosmética & Tensioativos',
  'Vidro, Metais & Cortiça',
  'Polímeros & Compósitos Automóvel',
];

export const ScienceIdeasTab: React.FC<ScienceIdeasTabProps> = ({ existingLeads, onRefreshGlobal }) => {
  const [ideas, setIdeas] = useState<ScienceIdea[]>([]);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [applyingKey, setApplyingKey] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const [targetMode, setTargetMode] = useState<'industry' | 'client'>('industry');
  const [title, setTitle] = useState('');
  const [substrate, setSubstrate] = useState('');
  const [proposedSolution, setProposedSolution] = useState('');
  const [targetSector, setTargetSector] = useState('Embalagens & Plásticos');
  const [targetLeadId, setTargetLeadId] = useState<string>('');
  const [newCompanyName, setNewCompanyName] = useState('');
  const [newCompanyWebsite, setNewCompanyWebsite] = useState('');
  const [country, setCountry] = useState<'PT' | 'ES'>('PT');
  const [proposalLanguage, setProposalLanguage] = useState<'PT' | 'ES' | 'EN'>('PT');
  const [durationMonths, setDurationMonths] = useState<3 | 6>(3);
  const [bigMac, setBigMac] = useState<number>(1.0);
  const [firstContactNoPrice, setFirstContactNoPrice] = useState<boolean>(true);

  const loadIdeas = async () => {
    setLoading(true);
    try {
      const res = await fetch('http://127.0.0.1:8000/api/ideas');
      if (res.ok) {
        const data = await res.json();
        setIdeas(Array.isArray(data) ? data : []);
      }
    } catch (e) {
      console.error(e);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadIdeas();
  }, []);

  const handleCountryChange = (nextCountry: 'PT' | 'ES') => {
    setCountry(nextCountry);
    setProposalLanguage(nextCountry === 'ES' ? 'ES' : 'PT');
    setBigMac(nextCountry === 'ES' ? 1.12 : 1.0);
  };

  const handleCreateIdea = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim() || !proposedSolution.trim()) return;
    setSubmitting(true);
    setStatusMsg(null);
    try {
      const res = await fetch('http://127.0.0.1:8000/api/ideas', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title: title.trim(),
          target_mode: targetMode,
          target_lead_id: targetMode === 'client' && targetLeadId ? Number(targetLeadId) : null,
          target_company_name: targetMode === 'client' && !targetLeadId ? newCompanyName.trim() : '',
          target_website: targetMode === 'client' && !targetLeadId ? newCompanyWebsite.trim() : '',
          target_sector: targetSector,
          country,
          substrate_material: substrate.trim(),
          proposed_solution: proposedSolution.trim(),
          proposal_language: proposalLanguage,
          duration_months: durationMonths,
          big_mac_multiplier: bigMac,
          first_contact_no_price: firstContactNoPrice,
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: 'Erro ao criar ideia' }));
        throw new Error(err.detail || 'Erro ao criar ideia');
      }
      setTitle('');
      setSubstrate('');
      setProposedSolution('');
      setNewCompanyName('');
      setNewCompanyWebsite('');
      setTargetLeadId('');
      setStatusMsg('Ideia Science 351 registada com evidência científica global e proposta gerada.');
      await loadIdeas();
      onRefreshGlobal();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : 'Erro ao submeter ideia.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleApplyToLead = async (idea: ScienceIdea, leadId?: number) => {
    const key = `${idea.id}-${leadId || 'new'}`;
    setApplyingKey(key);
    try {
      const res = await fetch(`http://127.0.0.1:8000/api/ideas/${idea.id}/apply-to-lead`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          lead_id: leadId || idea.target_lead_id || null,
          company_name: idea.target_company_name,
          website: idea.target_website,
          country: idea.country,
          proposal_language: idea.proposal_language,
          first_contact_no_price: idea.first_contact_no_price,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Erro ao aplicar ideia');
      setStatusMsg(`Proposta aplicada à empresa "${data.company_name}" (ID ${data.lead_id} -> ${data.feasibility_status}) pronta para envio / Zoho Bigin.`);
      onRefreshGlobal();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : 'Erro ao aplicar ideia.');
    } finally {
      setApplyingKey(null);
    }
  };

  const downloadProposalText = (idea: ScienceIdea) => {
    const content = idea.proposal?.client_export_summary || '';
    const blob = new Blob([content], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `Science351_Ideia_${idea.id}_${idea.proposal_language}.txt`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
      <div style={{ backgroundColor: '#FFFFFF', borderRadius: '2px', border: '1px solid #E4E4E4', borderTop: '3px solid #1724A9', padding: '1.25rem' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', marginBottom: '0.85rem' }}>
          <Lightbulb size={20} color="#1724A9" />
          <div>
            <h2 style={{ margin: 0, fontSize: '1.02rem', fontWeight: 700, color: '#031B4E', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
              Área 3 — Ideias Science 351 (Oportunidades Proativas / Avulso)
            </h2>
            <p style={{ margin: '0.2rem 0 0', fontSize: '0.78rem', color: '#656565' }}>
              Registe oportunidades espontâneas por Cliente Específico ou por Indústria/Setor. O sistema consulta o repositório científico global, sugere empresas compatíveis e gera a proposta uniforme (PT/ES/EN).
            </p>
          </div>
        </div>

        <form onSubmit={handleCreateIdea} style={{ display: 'flex', flexDirection: 'column', gap: '0.9rem' }}>
          <div style={{ display: 'flex', gap: '0.6rem', flexWrap: 'wrap' }}>
            <button
              type="button"
              onClick={() => setTargetMode('industry')}
              style={{
                padding: '0.45rem 0.9rem',
                borderRadius: '2px',
                border: `1px solid ${targetMode === 'industry' ? '#1724A9' : '#CCCCCC'}`,
                backgroundColor: targetMode === 'industry' ? '#1724A9' : '#FFFFFF',
                color: targetMode === 'industry' ? '#FFFFFF' : '#32373C',
                fontWeight: 700,
                fontSize: '0.75rem',
                textTransform: 'uppercase',
                letterSpacing: '0.04em',
                display: 'flex',
                alignItems: 'center',
                gap: '0.4rem',
                cursor: 'pointer',
              }}
            >
              <Factory size={14} /> Direcionada a uma Indústria / Setor
            </button>
            <button
              type="button"
              onClick={() => setTargetMode('client')}
              style={{
                padding: '0.45rem 0.9rem',
                borderRadius: '2px',
                border: `1px solid ${targetMode === 'client' ? '#031B4E' : '#CCCCCC'}`,
                backgroundColor: targetMode === 'client' ? '#031B4E' : '#FFFFFF',
                color: targetMode === 'client' ? '#FFFFFF' : '#32373C',
                fontWeight: 700,
                fontSize: '0.75rem',
                textTransform: 'uppercase',
                letterSpacing: '0.04em',
                display: 'flex',
                alignItems: 'center',
                gap: '0.4rem',
                cursor: 'pointer',
              }}
            >
              <Building2 size={14} /> Direcionada a um Cliente Específico
            </button>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '0.85rem' }}>
            <div>
              <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 700, color: '#334155', marginBottom: '0.25rem' }}>
                Tema / Oportunidade *
              </label>
              <input
                required
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="Ex: Novo revestimento barreira PFAS-free para embalagens rígidas"
                style={{ width: '100%', padding: '0.5rem', borderRadius: '6px', border: '1px solid #cbd5e1', fontSize: '0.82rem' }}
              />
            </div>

            <div>
              <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 700, color: '#334155', marginBottom: '0.25rem' }}>
                Material / Substrato
              </label>
              <input
                value={substrate}
                onChange={(e) => setSubstrate(e.target.value)}
                placeholder="Ex: PET/PP rígido, cartão celulósico ou bagaço de azeitona"
                style={{ width: '100%', padding: '0.5rem', borderRadius: '6px', border: '1px solid #cbd5e1', fontSize: '0.82rem' }}
              />
            </div>

            {targetMode === 'industry' ? (
              <div>
                <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 700, color: '#334155', marginBottom: '0.25rem' }}>
                  Setor Industrial Alvo
                </label>
                <select
                  value={targetSector}
                  onChange={(e) => setTargetSector(e.target.value)}
                  style={{ width: '100%', padding: '0.5rem', borderRadius: '6px', border: '1px solid #cbd5e1', fontSize: '0.82rem' }}
                >
                  {SECTORS.map((s) => (
                    <option key={s} value={s}>{s}</option>
                  ))}
                </select>
              </div>
            ) : (
              <>
                <div>
                  <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 700, color: '#334155', marginBottom: '0.25rem' }}>
                    Selecionar Empresa Existente (opcional)
                  </label>
                  <select
                    value={targetLeadId}
                    onChange={(e) => setTargetLeadId(e.target.value)}
                    style={{ width: '100%', padding: '0.5rem', borderRadius: '6px', border: '1px solid #cbd5e1', fontSize: '0.82rem' }}
                  >
                    <option value="">-- Introduzir nova empresa abaixo --</option>
                    {existingLeads.slice(0, 120).map((l) => (
                      <option key={l.id} value={String(l.id)}>
                        {l.company_name} ({l.country || 'PT'})
                      </option>
                    ))}
                  </select>
                </div>
                {!targetLeadId && (
                  <>
                    <div>
                      <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 700, color: '#334155', marginBottom: '0.25rem' }}>
                        Nome da Nova Empresa
                      </label>
                      <input
                        value={newCompanyName}
                        onChange={(e) => setNewCompanyName(e.target.value)}
                        placeholder="Ex: Indústrias Polímeros Ibérica, S.A."
                        style={{ width: '100%', padding: '0.5rem', borderRadius: '6px', border: '1px solid #cbd5e1', fontSize: '0.82rem' }}
                      />
                    </div>
                    <div>
                      <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 700, color: '#334155', marginBottom: '0.25rem' }}>
                        Website
                      </label>
                      <input
                        value={newCompanyWebsite}
                        onChange={(e) => setNewCompanyWebsite(e.target.value)}
                        placeholder="https://..."
                        style={{ width: '100%', padding: '0.5rem', borderRadius: '6px', border: '1px solid #cbd5e1', fontSize: '0.82rem' }}
                      />
                    </div>
                  </>
                )}
              </>
            )}

            <div>
              <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 700, color: '#334155', marginBottom: '0.25rem' }}>
                País-Alvo
              </label>
              <select
                value={country}
                onChange={(e) => handleCountryChange(e.target.value as 'PT' | 'ES')}
                style={{ width: '100%', padding: '0.5rem', borderRadius: '6px', border: '1px solid #cbd5e1', fontSize: '0.82rem' }}
              >
                <option value="PT">Portugal (PT)</option>
                <option value="ES">Espanha (ES)</option>
              </select>
            </div>

            <div>
              <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 700, color: '#334155', marginBottom: '0.25rem' }}>
                Idioma da Proposta
              </label>
              <select
                value={proposalLanguage}
                onChange={(e) => setProposalLanguage(e.target.value as 'PT' | 'ES' | 'EN')}
                style={{ width: '100%', padding: '0.5rem', borderRadius: '6px', border: '1px solid #cbd5e1', fontSize: '0.82rem' }}
              >
                <option value="PT">Português (PT)</option>
                <option value="ES">Español (ES)</option>
                <option value="EN">English (EN)</option>
              </select>
            </div>

            <div>
              <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 700, color: '#334155', marginBottom: '0.25rem' }}>
                Avença (160 créditos/mês) &amp; Índice Big Mac
              </label>
              <div style={{ display: 'flex', gap: '0.4rem' }}>
                <select
                  value={durationMonths}
                  onChange={(e) => setDurationMonths(Number(e.target.value) === 6 ? 6 : 3)}
                  style={{ flex: 1, padding: '0.5rem', borderRadius: '6px', border: '1px solid #cbd5e1', fontSize: '0.8rem' }}
                >
                  <option value={3}>3 meses (3+3)</option>
                  <option value={6}>6 meses</option>
                </select>
                <input
                  type="number"
                  step="0.01"
                  value={bigMac}
                  onChange={(e) => setBigMac(Number(e.target.value))}
                  style={{ width: '78px', padding: '0.5rem', borderRadius: '6px', border: '1px solid #cbd5e1', fontSize: '0.8rem' }}
                />
              </div>
            </div>
          </div>

          <div>
            <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 700, color: '#334155', marginBottom: '0.25rem' }}>
              Solução Técnica Proposta pela Science 351 *
            </label>
            <textarea
              required
              rows={3}
              value={proposedSolution}
              onChange={(e) => setProposedSolution(e.target.value)}
              placeholder="Descreva a abordagem química/material, formulação sugerida e objetivos experimentais..."
              style={{ width: '100%', padding: '0.55rem', borderRadius: '6px', border: '1px solid #cbd5e1', fontSize: '0.82rem' }}
            />
          </div>

          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: '0.75rem' }}>
            <label style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', fontSize: '0.78rem', fontWeight: 700, color: '#334155' }}>
              <input
                type="checkbox"
                checked={firstContactNoPrice}
                onChange={(e) => setFirstContactNoPrice(e.target.checked)}
              />
              1.º Contacto sem Preço (omitir valores monetários na proposta exportada)
            </label>
            <button
              type="submit"
              disabled={submitting}
              style={{
                backgroundColor: '#1724A9',
                color: '#FFFFFF',
                border: 'none',
                borderRadius: '2px',
                padding: '0.58rem 1.2rem',
                fontSize: '0.76rem',
                fontWeight: 700,
                textTransform: 'uppercase',
                letterSpacing: '0.05em',
                display: 'flex',
                alignItems: 'center',
                gap: '0.45rem',
                cursor: submitting ? 'not-allowed' : 'pointer',
              }}
            >
              {submitting ? <Loader2 size={15} className="spin" /> : <Sparkles size={15} />}
              {submitting ? 'A consultar pool científico global & gerar proposta...' : 'Submeter Ideia & Gerar Proposta'}
            </button>
          </div>
        </form>

        {statusMsg && (
          <div style={{ marginTop: '0.75rem', padding: '0.6rem 0.85rem', borderRadius: '8px', backgroundColor: '#ecfdf5', border: '1px solid #a7f3d0', color: '#065f46', fontSize: '0.8rem', fontWeight: 600 }}>
            {statusMsg}
          </div>
        )}
      </div>

      {/* Lista de Ideias Science 351 */}
      {loading ? (
        <div style={{ textAlign: 'center', padding: '2rem', color: '#64748b' }}>A carregar Ideias Science 351...</div>
      ) : ideas.length === 0 ? (
        <div style={{ backgroundColor: '#ffffff', borderRadius: '12px', border: '1px solid #e2e8f0', padding: '2rem', textAlign: 'center', color: '#64748b', fontSize: '0.85rem' }}>
          Ainda não existem ideias registadas. Crie a primeira oportunidade proativa acima.
        </div>
      ) : (
        ideas.map((idea) => (
          <div key={idea.id} style={{ backgroundColor: '#ffffff', borderRadius: '12px', border: '1px solid #e2e8f0', padding: '1.25rem', display: 'flex', flexDirection: 'column', gap: '0.85rem' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: '0.5rem' }}>
              <div>
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', flexWrap: 'wrap' }}>
                  <span style={{ fontSize: '0.7rem', fontWeight: 700, padding: '0.15rem 0.5rem', borderRadius: '9999px', backgroundColor: idea.target_mode === 'client' ? '#dbeafe' : '#fef3c7', color: idea.target_mode === 'client' ? '#1e40af' : '#92400e' }}>
                    {idea.target_mode === 'client' ? `Cliente: ${idea.target_company_name || 'Novo'}` : `Indústria: ${idea.target_sector}`}
                  </span>
                  <span style={{ fontSize: '0.7rem', fontWeight: 700, padding: '0.15rem 0.5rem', borderRadius: '9999px', backgroundColor: '#f1f5f9', color: '#334155' }}>
                    {idea.country} • Idioma: {idea.proposal_language}
                  </span>
                  <span style={{ fontSize: '0.7rem', fontWeight: 700, padding: '0.15rem 0.5rem', borderRadius: '9999px', backgroundColor: '#ecfdf5', color: '#047857' }}>
                    Avença Interna: €{(idea.proposal?.monthly_retainer_eur ?? 10000).toLocaleString()}/mês ({idea.retainer_months}m)
                  </span>
                </div>
                <h3 style={{ margin: '0.4rem 0 0.2rem', fontSize: '1rem', fontWeight: 800, color: '#0f172a' }}>{idea.title}</h3>
                <div style={{ fontSize: '0.8rem', color: '#475569' }}>{idea.proposed_solution}</div>
              </div>

              <div style={{ display: 'flex', gap: '0.45rem', flexWrap: 'wrap', alignItems: 'center' }}>
                {(() => {
                  const isIdeaApproved =
                    idea.status === 'Homologada' ||
                    idea.status === 'Validado Cientistas' ||
                    (idea.target_lead_id != null &&
                      existingLeads.some((l) => l.id === idea.target_lead_id && l.scientist_approved === 1));
                  return (
                    <>
                      {!isIdeaApproved && (
                        <button
                          type="button"
                          onClick={async () => {
                            try {
                              const res = await fetch(`http://127.0.0.1:8000/api/ideas/${idea.id}/scientist-approval`, {
                                method: 'POST',
                                headers: { 'Content-Type': 'application/json' },
                                body: JSON.stringify({ approved: true }),
                              });
                              if (res.ok) {
                                setIdeas((prev) =>
                                  prev.map((it) => (it.id === idea.id ? { ...it, status: 'Homologada' } : it))
                                );
                                setStatusMsg(`Ideia #${idea.id} homologada cientificamente — envio para Zoho Bigin desbloqueado.`);
                              }
                            } catch (e) {
                              console.error(e);
                            }
                          }}
                          style={{
                            backgroundColor: '#0D7A5F',
                            color: '#FFFFFF',
                            border: 'none',
                            borderRadius: '2px',
                            padding: '0.4rem 0.75rem',
                            fontSize: '0.75rem',
                            fontWeight: 700,
                            display: 'flex',
                            alignItems: 'center',
                            gap: '0.35rem',
                            cursor: 'pointer',
                          }}
                        >
                          <CheckCircle2 size={13} /> Homologar Hipóteses Científicas
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => downloadProposalText(idea)}
                        style={{ backgroundColor: '#031B4E', color: '#ffffff', border: 'none', borderRadius: '2px', padding: '0.4rem 0.75rem', fontSize: '0.76rem', fontWeight: 700, display: 'flex', alignItems: 'center', gap: '0.35rem', cursor: 'pointer' }}
                      >
                        <Download size={13} /> Proposta ({idea.proposal_language})
                      </button>
                      <button
                        type="button"
                        disabled={!isIdeaApproved}
                        title={
                          !isIdeaApproved
                            ? 'Bloqueado: requer homologação prévia de um cientista sénior (Passo 2).'
                            : 'Enviar proposta homologada para o Zoho Bigin'
                        }
                        onClick={async () => {
                          if (!isIdeaApproved) return;
                          try {
                            const res = await fetch('http://127.0.0.1:8000/api/crm/zoho-bigin/sync-idea', {
                              method: 'POST',
                              headers: { 'Content-Type': 'application/json' },
                              body: JSON.stringify({ idea_id: idea.id }),
                            });
                            const data = await res.json();
                            if (!res.ok) {
                              alert(data.detail || 'Operação bloqueada: a proposta requer homologação científica prévia.');
                              return;
                            }
                            alert(data.message || `Proposta da Ideia #${idea.id} preparada para envio ao Zoho Bigin.`);
                          } catch (e) {
                            console.error(e);
                          }
                        }}
                        style={{
                          backgroundColor: !isIdeaApproved ? '#E2E8F0' : '#1724A9',
                          color: !isIdeaApproved ? '#64748B' : '#FFFFFF',
                          border: !isIdeaApproved ? '1px solid #CBD5E1' : 'none',
                          borderRadius: '2px',
                          padding: '0.4rem 0.75rem',
                          fontSize: '0.76rem',
                          fontWeight: 700,
                          display: 'flex',
                          alignItems: 'center',
                          gap: '0.35rem',
                          cursor: !isIdeaApproved ? 'not-allowed' : 'pointer',
                          opacity: !isIdeaApproved ? 0.78 : 1,
                        }}
                      >
                        {!isIdeaApproved ? <Lock size={13} /> : <Send size={13} />} Zoho Bigin
                      </button>
                    </>
                  );
                })()}
              </div>
            </div>

            {idea.scientific_evidence && idea.scientific_evidence.length > 0 && (
              <div style={{ padding: '0.65rem 0.8rem', borderRadius: '8px', backgroundColor: '#f8fafc', border: '1px solid #e2e8f0' }}>
                <div style={{ fontSize: '0.74rem', fontWeight: 700, color: '#0f172a', marginBottom: '0.35rem', display: 'flex', alignItems: 'center', gap: '0.35rem' }}>
                  <BookOpen size={13} color="#059669" /> Evidência Científica &amp; Patentes do Pool Global ({idea.scientific_evidence.length})
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: '0.2rem', fontSize: '0.73rem', color: '#334155' }}>
                  {idea.scientific_evidence.slice(0, 5).map((ev, i) => (
                    <div key={i}>
                      <strong>[{ev.source}]</strong> {ev.title} {ev.year ? `(${ev.year})` : ''}{' '}
                      {ev.url && <a href={ev.url} target="_blank" rel="noreferrer" style={{ color: '#2563eb' }}>Ver fonte</a>}
                    </div>
                  ))}
                </div>
              </div>
            )}

            {idea.target_mode === 'industry' && idea.matched_leads && idea.matched_leads.length > 0 && (
              <div style={{ padding: '0.65rem 0.8rem', borderRadius: '8px', backgroundColor: '#eff6ff', border: '1px solid #bfdbfe' }}>
                <div style={{ fontSize: '0.74rem', fontWeight: 700, color: '#1e3a8a', marginBottom: '0.4rem' }}>
                  Empresas Compatíveis Sugeridas na Base de Dados ({idea.matched_leads.length}) — clique para aplicar proposta:
                </div>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.4rem' }}>
                  {idea.matched_leads.map((ml) => (
                    <button
                      key={ml.id}
                      type="button"
                      disabled={applyingKey === `${idea.id}-${ml.id}`}
                      onClick={() => handleApplyToLead(idea, ml.id)}
                      style={{
                        backgroundColor: '#ffffff',
                        border: '1px solid #93c5fd',
                        color: '#1e40af',
                        borderRadius: '6px',
                        padding: '0.28rem 0.6rem',
                        fontSize: '0.73rem',
                        fontWeight: 700,
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: '0.3rem',
                        cursor: 'pointer',
                      }}
                    >
                      <CheckCircle2 size={12} /> {ml.company_name} ({ml.country})
                    </button>
                  ))}
                </div>
              </div>
            )}

            {idea.proposal?.client_export_summary && (
              <pre style={{ margin: 0, padding: '0.75rem', borderRadius: '8px', backgroundColor: '#f8fafc', border: '1px solid #cbd5e1', whiteSpace: 'pre-wrap', fontFamily: 'inherit', fontSize: '0.73rem', color: '#1e293b', maxHeight: '210px', overflowY: 'auto' }}>
                {idea.proposal.client_export_summary}
              </pre>
            )}
          </div>
        ))
      )}
    </div>
  );
};
