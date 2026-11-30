import React, { useState } from 'react';
import type { FeasibilityReport } from '../types';
import { getTaxIncentiveRule } from '../config/taxIncentiveRules';
import {
  AlertOctagon,
  AlertTriangle,
  Beaker,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Cog,
  Coins,
  ExternalLink,
  FlaskConical,
  Layers,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';

interface Props {
  report: FeasibilityReport;
  country?: string;
}

const ScoreBar: React.FC<{ label: string; weight: string; value: number; color: string }> = ({
  label,
  weight,
  value,
  color,
}) => (
  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.2rem' }}>
    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.72rem', color: '#475569' }}>
      <span>
        {label} <span style={{ color: '#94a3b8' }}>({weight})</span>
      </span>
      <strong style={{ color: '#0f172a' }}>{value.toFixed(0)}%</strong>
    </div>
    <div style={{ width: '100%', height: '6px', backgroundColor: '#e2e8f0', borderRadius: '9999px', overflow: 'hidden' }}>
      <div style={{ width: `${Math.min(100, Math.max(0, value))}%`, height: '100%', backgroundColor: color }} />
    </div>
  </div>
);

const sanitizeInternalCodes = (raw?: string): string => {
  if (!raw) return '';
  return raw
    .replace(/\(\s*RTC-351-[A-Z0-9_-]+\s*\)/gi, '')
    .replace(/\bRTC-351-[A-Z0-9_-]+\b/gi, '')
    .replace(/\(\s*LIT-SYNTH-\d+\s*\)/gi, '')
    .replace(/\bLIT-SYNTH-\d+\b/gi, '')
    .replace(/\bhybrid_gemini_grounded\b/gi, '')
    .replace(/\(\s*gemini-[0-9a-z.-]+\s*\)/gi, '')
    .replace(/\bgemini-[0-9a-z.-]+\b/gi, '')
    .replace(/\(\s*\)/g, '')
    .replace(/\s{2,}/g, ' ')
    .trim();
};

const formatCleanScientificOrigin = (rawOrigin?: string): string => {
  const cleaned = sanitizeInternalCodes(rawOrigin)
    .replace(/\s*[•|·\-:]+\s*$/g, '')
    .replace(/^\s*[•|·\-:]+\s*/g, '')
    .trim();
  if (!cleaned || cleaned.length < 4) return 'Base Científica Multi-Fonte';
  return cleaned;
};

export const FeasibilityReportView: React.FC<Props> = ({ report, country }) => {
  const [copiedQuestion, setCopiedQuestion] = useState<string | null>(null);
  const [showAudit, setShowAudit] = useState(false);
  const activeCountry = (country || report.country || 'PT').toUpperCase();
  const taxRule = getTaxIncentiveRule(activeCountry);
  const isPt = taxRule.country === 'PT';

  const handleCopy = (q: string) => {
    navigator.clipboard.writeText(q);
    setCopiedQuestion(q);
    setTimeout(() => setCopiedQuestion(null), 2000);
  };

  const isNoSolution = report.feasibility_status === 'NO_VIABLE_SOLUTION';
  const candidates = report.candidate_solutions || [];
  const sectorRegime = report.sector_regime;
  const activeCostUnit =
    report.cost_unit || sectorRegime?.cost_unit || report.validation_regime?.cost_unit;
  const activeSectorName =
    sectorRegime?.sector_name || report.validation_regime?.sector_name || report.domain_detected;
  const activeCae = sectorRegime?.cae || report.validation_regime?.cae;
  const coherence = report.validation_coherence;
  const projectTracks = report.project_tracks || [];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem', marginTop: '0.75rem' }}>
      {/* Badge do Regime Científico Setorial Ativo + Coerência */}
      {(sectorRegime || activeCostUnit || coherence) && (
        <div
          style={{
            backgroundColor: '#F4F8FF',
            border: '1px solid #E4E4E4',
            borderRadius: '2px',
            padding: '0.7rem 0.95rem',
            display: 'flex',
            flexDirection: 'column',
            gap: '0.45rem',
          }}
        >
          <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: '0.5rem' }}>
            <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '0.45rem' }}>
              <span
                style={{
                  fontSize: '0.7rem',
                  fontWeight: 700,
                  backgroundColor: '#031B4E',
                  color: '#FFFFFF',
                  padding: '0.2rem 0.6rem',
                  borderRadius: '2px',
                  textTransform: 'uppercase',
                  letterSpacing: '0.04em',
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '0.3rem',
                }}
              >
                <ShieldCheck size={13} color="#5A84D6" />
                Regime Setorial: {activeSectorName}
                {activeCae ? ` (CAE ${activeCae})` : ''}
              </span>

              {activeCostUnit && (
                <span
                  style={{
                    fontSize: '0.7rem',
                    fontWeight: 700,
                    backgroundColor: '#FFFFFF',
                    color: '#1724A9',
                    border: '1px solid #C7D2FE',
                    padding: '0.18rem 0.55rem',
                    borderRadius: '2px',
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '0.25rem',
                  }}
                >
                  <Coins size={12} />
                  Unidade de Custo: {activeCostUnit}
                </span>
              )}

              {sectorRegime && (
                <span
                  style={{
                    fontSize: '0.7rem',
                    fontWeight: 700,
                    backgroundColor: '#EEF2FF',
                    color: '#031B4E',
                    border: '1px solid #D5E0F7',
                    padding: '0.18rem 0.5rem',
                    borderRadius: '2px',
                  }}
                >
                  {sectorRegime.requires_mechanics
                    ? 'Validação Mecânica/Física Obrigatória'
                    : 'Validação Analítica / Formulativa'}
                </span>
              )}
            </div>

            {coherence && (
              <span
                style={{
                  fontSize: '0.7rem',
                  fontWeight: 700,
                  backgroundColor: coherence.valid ? '#dcfce7' : '#fef2f2',
                  color: coherence.valid ? '#166534' : '#b91c1c',
                  border: `1px solid ${coherence.valid ? '#86efac' : '#fca5a5'}`,
                  padding: '0.18rem 0.55rem',
                  borderRadius: '9999px',
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '0.25rem',
                }}
              >
                {coherence.valid ? <CheckCircle2 size={12} /> : <AlertTriangle size={12} />}
                {coherence.valid ? 'Coerência Setorial Validada' : `Coerência: ${coherence.violations.length} alerta(s)`}
              </span>
            )}
          </div>

          {coherence && !coherence.valid && coherence.violations.length > 0 && (
            <div
              style={{
                backgroundColor: '#fef2f2',
                border: '1px solid #fecaca',
                borderRadius: '6px',
                padding: '0.45rem 0.65rem',
                fontSize: '0.73rem',
                color: '#991b1b',
              }}
            >
              <strong>Desvios detetados pelo validador anti-contaminação:</strong>{' '}
              {coherence.violations.join(' | ')}
            </div>
          )}
        </div>
      )}

      {/* Banner de Estado Científico */}
      {isNoSolution ? (
        <div
          style={{
            backgroundColor: '#fef2f2',
            border: '2px solid #ef4444',
            borderRadius: '10px',
            padding: '1.1rem',
            display: 'flex',
            flexDirection: 'column',
            gap: '0.6rem',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', color: '#b91c1c', fontWeight: 800, fontSize: '0.95rem' }}>
            <AlertOctagon size={20} />
            SEM SOLUÇÃO VIÁVEL VALIDADA (Bloqueio Anti-Alucinação Ativado)
          </div>
          <p style={{ margin: 0, fontSize: '0.85rem', color: '#7f1d1d', lineHeight: 1.45 }}>
            {report.no_solution_reason || report.executive_summary}
          </p>
          {report.gap_analysis && report.gap_analysis.length > 0 && (
            <div style={{ backgroundColor: '#ffffff', borderRadius: '8px', padding: '0.75rem', border: '1px solid #fecaca' }}>
              <div style={{ fontSize: '0.75rem', fontWeight: 700, color: '#991b1b', textTransform: 'uppercase', marginBottom: '0.35rem' }}>
                Gap Analysis — Porque não foram emitidas hipóteses:
              </div>
              <ul style={{ margin: 0, paddingLeft: '1.1rem', fontSize: '0.8rem', color: '#7f1d1d', display: 'flex', flexDirection: 'column', gap: '0.3rem' }}>
                {report.gap_analysis.map((g, i) => (
                  <li key={i}>{g}</li>
                ))}
              </ul>
            </div>
          )}

          {report.diagnostic_explanation && (
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: '0.85rem', marginTop: '0.2rem' }}>
              <div style={{ backgroundColor: '#ffffff', padding: '0.8rem', borderRadius: '8px', border: '1px solid #fca5a5' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', fontSize: '0.76rem', fontWeight: 800, color: '#991b1b', marginBottom: '0.4rem', textTransform: 'uppercase' }}>
                  <FlaskConical size={15} /> Porquê nenhuma mistura química é viável?
                </div>
                <p style={{ margin: '0 0 0.5rem', fontSize: '0.79rem', color: '#450a0a', lineHeight: 1.48 }}>
                  {report.diagnostic_explanation.why_no_mixture_viable}
                </p>
                {report.diagnostic_explanation.evaluated_compounds && report.diagnostic_explanation.evaluated_compounds.length > 0 && (
                  <div style={{ marginTop: '0.45rem' }}>
                    <div style={{ fontSize: '0.69rem', fontWeight: 700, color: '#991b1b', marginBottom: '0.2rem' }}>
                      Sistemas químicos / moléculas avaliados e descartados:
                    </div>
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.25rem' }}>
                      {report.diagnostic_explanation.evaluated_compounds.map((comp, ci) => (
                        <span
                          key={ci}
                          style={{
                            fontSize: '0.68rem',
                            backgroundColor: '#fef2f2',
                            border: '1px solid #fecaca',
                            color: '#7f1d1d',
                            padding: '0.12rem 0.4rem',
                            borderRadius: '4px',
                          }}
                        >
                          {comp}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
                {report.rejected_hypotheses && report.rejected_hypotheses.length > 0 && (
                  <div style={{ marginTop: '0.55rem', display: 'flex', flexDirection: 'column', gap: '0.25rem' }}>
                    {report.rejected_hypotheses.map((rh, ri) => (
                      <div key={ri} style={{ fontSize: '0.72rem', color: '#7f1d1d', backgroundColor: '#fff5f5', padding: '0.35rem 0.5rem', borderRadius: '5px', border: '1px solid #fee2e2' }}>
                        <strong>{rh.candidate_title}:</strong> {rh.reason}
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div style={{ backgroundColor: '#ffffff', padding: '0.8rem', borderRadius: '8px', border: '1px solid #ddd6fe' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', fontSize: '0.76rem', fontWeight: 800, color: '#5b21b6', marginBottom: '0.4rem', textTransform: 'uppercase' }}>
                  <Cog size={15} /> Porquê estes ensaios de diagnóstico / mecânicos?
                </div>
                <p style={{ margin: '0 0 0.55rem', fontSize: '0.79rem', color: '#1e1b4b', lineHeight: 1.48 }}>
                  {report.diagnostic_explanation.why_diagnostic_tests_suggested}
                </p>
                {report.diagnostic_explanation.diagnostic_tests && report.diagnostic_explanation.diagnostic_tests.length > 0 && (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.35rem' }}>
                    {report.diagnostic_explanation.diagnostic_tests.map((test, ti) => (
                      <div
                        key={ti}
                        style={{
                          backgroundColor: '#f5f3ff',
                          padding: '0.4rem 0.55rem',
                          borderRadius: '6px',
                          border: '1px solid #ede9fe',
                          fontSize: '0.74rem',
                        }}
                      >
                        <div style={{ fontWeight: 700, color: '#4c1d95' }}>
                          {test.standard} — {test.name}
                        </div>
                        <div style={{ color: '#475569', fontSize: '0.7rem', marginTop: '0.1rem' }}>{test.purpose}</div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      ) : (
        <div
          style={{
            backgroundColor: '#ffffff',
            border: '1px solid #86efac',
            borderRadius: '10px',
            padding: '1rem',
            display: 'flex',
            flexDirection: 'column',
            gap: '0.45rem',
          }}
        >
          <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'center', gap: '0.5rem' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', color: '#166534', fontWeight: 800, fontSize: '0.9rem' }}>
              <ShieldCheck size={18} color="#059669" />
              Combinações Químico-Mecânicas Validadas ({candidates.length})
            </div>
            <div style={{ display: 'flex', gap: '0.4rem', flexWrap: 'wrap' }}>
              {report.domain_detected && (
                <span style={{ fontSize: '0.7rem', backgroundColor: '#F4F8FF', color: '#031B4E', border: '1px solid #C7D7FE', padding: '0.15rem 0.5rem', borderRadius: '2px', fontWeight: 700 }}>
                  {report.domain_detected}
                </span>
              )}
              <span style={{ fontSize: '0.7rem', backgroundColor: '#EEF2FF', color: '#1724A9', border: '1px solid #C7D7FE', padding: '0.15rem 0.5rem', borderRadius: '2px', fontWeight: 700 }}>
                Síntese Científica Validada
              </span>
            </div>
          </div>
          <p style={{ margin: 0, fontSize: '0.83rem', color: '#1e293b', lineHeight: 1.45 }}>
            {sanitizeInternalCodes(report.executive_summary)}
          </p>
        </div>
      )}

      {/* Bloco Dedicado: Propostas Técnicas Modulares por Dor Identificada (Linhas de Projeto) */}
      {projectTracks.length > 0 && (
        <div
          style={{
            backgroundColor: '#ffffff',
            border: '2px solid #c7d2fe',
            borderRadius: '10px',
            padding: '1rem',
            display: 'flex',
            flexDirection: 'column',
            gap: '0.85rem',
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.5rem' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', color: '#312e81', fontWeight: 800, fontSize: '0.92rem' }}>
              <Layers size={18} color="#4f46e5" />
              Propostas Técnicas Modulares por Dor Identificada (Linhas de Projeto)
            </div>
            <span
              style={{
                fontSize: '0.7rem',
                fontWeight: 700,
                backgroundColor: '#e0e7ff',
                color: '#3730a3',
                padding: '0.18rem 0.55rem',
                borderRadius: '9999px',
              }}
            >
              {projectTracks.length} {projectTracks.length === 1 ? 'Linha Modular' : 'Linhas Modulares (Adjudicação Independente ou Conjunta)'}
            </span>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: '0.85rem' }}>
            {projectTracks.map((track) => {
              const isTrackA = track.track_id === 'A';
              const accentColor = isTrackA ? '#047857' : '#4338ca';
              const accentBg = isTrackA ? '#ecfdf5' : '#eef2ff';
              const accentBorder = isTrackA ? '#6ee7b7' : '#a5b4fc';

              return (
                <div
                  key={track.track_id}
                  style={{
                    backgroundColor: '#f8fafc',
                    border: `1.5px solid ${accentBorder}`,
                    borderRadius: '10px',
                    padding: '0.95rem',
                    display: 'flex',
                    flexDirection: 'column',
                    justifyContent: 'space-between',
                    gap: '0.65rem',
                  }}
                >
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '0.45rem', flexWrap: 'wrap' }}>
                      <span
                        style={{
                          fontSize: '0.71rem',
                          fontWeight: 800,
                          backgroundColor: accentBg,
                          color: accentColor,
                          border: `1px solid ${accentBorder}`,
                          padding: '0.15rem 0.5rem',
                          borderRadius: '6px',
                          textTransform: 'uppercase',
                        }}
                      >
                        Linha {track.track_id} • {track.track_label}
                      </span>
                      <span
                        style={{
                          fontSize: '0.68rem',
                          fontWeight: 700,
                          backgroundColor: '#ffffff',
                          color: '#334155',
                          border: '1px solid #cbd5e1',
                          padding: '0.15rem 0.45rem',
                          borderRadius: '6px',
                        }}
                      >
                        {track.cost_unit}
                      </span>
                    </div>

                    <h5 style={{ margin: 0, fontSize: '0.92rem', fontWeight: 800, color: '#0f172a', lineHeight: 1.3 }}>
                      {track.pain_title}
                    </h5>

                    <div style={{ fontSize: '0.73rem', color: '#475569', backgroundColor: '#ffffff', padding: '0.4rem 0.55rem', borderRadius: '6px', border: '1px solid #e2e8f0' }}>
                      <strong style={{ color: '#0f172a' }}>Fonte da Dor:</strong> {track.pain_source}
                    </div>

                    <div style={{ fontSize: '0.77rem', color: '#1e293b', lineHeight: 1.45 }}>
                      <strong style={{ color: accentColor }}>Abordagem Química / Técnica:</strong> {track.technical_approach}
                    </div>

                    {track.recommended_candidate && (
                      <div style={{ fontSize: '0.74rem', color: '#334155' }}>
                        <strong>Candidato Recomendado:</strong> {track.recommended_candidate}
                      </div>
                    )}

                    {track.mandatory_tests && track.mandatory_tests.length > 0 && (
                      <div>
                        <div style={{ fontSize: '0.69rem', fontWeight: 700, color: '#4c1d95', textTransform: 'uppercase', marginBottom: '0.25rem' }}>
                          Ensaios Obrigatórios (ASTM / ISO / VDA / SATRA):
                        </div>
                        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.25rem' }}>
                          {track.mandatory_tests.map((testName, idx) => (
                            <span
                              key={idx}
                              style={{
                                fontSize: '0.69rem',
                                fontWeight: 600,
                                backgroundColor: '#f5f3ff',
                                color: '#4c1d95',
                                border: '1px solid #ddd6fe',
                                padding: '0.12rem 0.4rem',
                                borderRadius: '4px',
                              }}
                            >
                              {testName}
                            </span>
                          ))}
                        </div>
                      </div>
                    )}

                    {track.deliverables && track.deliverables.length > 0 && (
                      <div>
                        <div style={{ fontSize: '0.69rem', fontWeight: 700, color: '#334155', textTransform: 'uppercase', marginBottom: '0.2rem' }}>
                          Entregáveis da Linha {track.track_id}:
                        </div>
                        <ul style={{ margin: 0, paddingLeft: '1.1rem', fontSize: '0.74rem', color: '#334155', display: 'flex', flexDirection: 'column', gap: '0.15rem' }}>
                          {track.deliverables.map((deliv, dIdx) => (
                            <li key={dIdx}>{deliv}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </div>

                  {/* Estimativa CPQ & SIFIDE II da Linha */}
                  <div
                    style={{
                      backgroundColor: '#ffffff',
                      border: '1px solid #cbd5e1',
                      borderRadius: '8px',
                      padding: '0.6rem 0.75rem',
                      display: 'flex',
                      flexWrap: 'wrap',
                      justifyContent: 'space-between',
                      alignItems: 'center',
                      gap: '0.5rem',
                    }}
                  >
                    <div style={{ fontSize: '0.71rem', color: '#475569' }}>
                      <div>
                        <strong>{track.bench_hours}h</strong> Inv. Sénior • <strong>{track.technician_hours}h</strong> Técnico
                      </div>
                      <div>
                        Consumíveis: <strong>€{track.consumables_cost.toLocaleString('pt-PT')}</strong>
                      </div>
                    </div>
                    <div style={{ textAlign: 'right' }}>
                      <div style={{ fontSize: '0.72rem', color: '#64748b' }}>
                        Bruto: <strong>€{track.estimated_price.toLocaleString('pt-PT')}</strong>
                      </div>
                      {(() => {
                        const isCh = taxRule.country === 'CH';
                        const netCost = isCh
                          ? track.estimated_price
                          : track.net_cost_after_tax_credit ??
                            (track.tax_credit_rate != null
                              ? track.net_cost_sifide
                              : isPt
                              ? track.net_cost_sifide
                              : Math.round(track.estimated_price * (1 - taxRule.rate) * 100) / 100);
                        const netLabel = isPt
                          ? 'Líquido SIFIDE II'
                          : isCh
                          ? 'Bilateral CH (sem STAF Art. 25a)'
                          : taxRule.country === 'ES'
                          ? 'Líq. est. Art. 35 LIS'
                          : `Líq. est. (${taxRule.country})`;
                        return (
                          <div style={{ fontSize: '0.86rem', fontWeight: 800, color: isCh ? '#1e40af' : '#059669' }}>
                            {netLabel}: €{netCost.toLocaleString('pt-PT')}
                          </div>
                        );
                      })()}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Cards de Soluções Candidatas (Química + Validação Adaptativa + Probabilidade) */}
      {candidates.map((cand, idx) => {
        const prob = cand.solution_probability;
        const probColor = prob >= 75 ? '#059669' : prob >= 55 ? '#d97706' : '#dc2626';
        const probBg = prob >= 75 ? '#dcfce7' : prob >= 55 ? '#fef3c7' : '#fee2e2';
        const regime = cand.validation_regime || report.validation_regime;
        const valBreakdownLabel = regime?.breakdown_label || 'Mecânica & Processo';
        const valBreakdownWeight = regime?.breakdown_weight_pct || '20%';
        const valSectionTitle = regime?.section_title || 'ENGENHARIA MECÂNICA & ENSAIOS ASTM/ISO';
        const valSignalsLabel = regime?.signals_label || 'Sinais Mecânicos Detetados na Literatura:';
        const requiresMechanics = regime?.requires_mechanics ?? true;

        return (
          <div
            key={cand.id || idx}
            style={{
              backgroundColor: '#ffffff',
              borderRadius: '10px',
              border: idx === 0 ? '2px solid #10b981' : '1px solid #cbd5e1',
              padding: '1.15rem',
              display: 'flex',
              flexDirection: 'column',
              gap: '0.9rem',
              boxShadow: '0 1px 3px rgba(0,0,0,0.04)',
            }}
          >
            {/* Cabeçalho do Candidato + Probabilidade + Patamar de Custo */}
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '1rem', flexWrap: 'wrap' }}>
              <div style={{ flex: 1 }}>
                <div style={{ fontSize: '0.7rem', fontWeight: 700, color: '#64748b', textTransform: 'uppercase' }}>
                  Opção #{idx + 1} • {formatCleanScientificOrigin(cand.origin)}
                </div>
                <h5 style={{ margin: '0.2rem 0 0', fontSize: '0.98rem', fontWeight: 800, color: '#0f172a' }}>
                  {sanitizeInternalCodes(cand.title)}
                </h5>
              </div>

              <div style={{ display: 'flex', gap: '0.55rem', flexWrap: 'wrap', alignItems: 'stretch' }}>
                {cand.cost_evaluation && (() => {
                  const ce = cand.cost_evaluation;
                  const t = ce.overall_cost_tier;
                  const cColor = t <= 2 ? '#047857' : t === 3 ? '#b45309' : '#b91c1c';
                  const cBg = t <= 2 ? '#ecfdf5' : t === 3 ? '#fffbeb' : '#fef2f2';
                  const cBorder = t <= 2 ? '#6ee7b7' : t === 3 ? '#fcd34d' : '#fca5a5';
                  return (
                    <div
                      style={{
                        backgroundColor: cBg,
                        border: `1px solid ${cBorder}`,
                        borderRadius: '10px',
                        padding: '0.45rem 0.8rem',
                        textAlign: 'center',
                        minWidth: '155px',
                        display: 'flex',
                        flexDirection: 'column',
                        justifyContent: 'center',
                      }}
                    >
                      <div style={{ fontSize: '0.66rem', fontWeight: 700, color: cColor, textTransform: 'uppercase' }}>
                        Patamar de Custo (1–5)
                      </div>
                      <div style={{ fontSize: '1.15rem', fontWeight: 800, color: cColor, lineHeight: 1.2 }}>
                        Nível {t}/5 • {'€'.repeat(t)}
                      </div>
                      <div style={{ fontSize: '0.67rem', fontWeight: 600, color: '#334155', marginTop: '0.1rem' }}>
                        {ce.unit_cost.display_text}
                      </div>
                    </div>
                  );
                })()}

                <div
                  style={{
                    backgroundColor: probBg,
                    border: `1px solid ${probColor}`,
                    borderRadius: '10px',
                    padding: '0.45rem 0.85rem',
                    textAlign: 'center',
                    minWidth: '150px',
                  }}
                >
                  <div style={{ fontSize: '0.68rem', fontWeight: 700, color: probColor, textTransform: 'uppercase' }}>
                    Possibilidade de Solução
                  </div>
                  <div style={{ fontSize: '1.4rem', fontWeight: 800, color: probColor, lineHeight: 1.15 }}>
                    {prob.toFixed(1)}%
                  </div>
                </div>
              </div>
            </div>

            {/* Decomposição Transparente do Score */}
            <div
              style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(auto-fit, minmax(175px, 1fr))',
                gap: '0.65rem',
                backgroundColor: '#f8fafc',
                padding: '0.75rem',
                borderRadius: '8px',
                border: '1px solid #e2e8f0',
              }}
            >
              <ScoreBar label="Consenso Científico" weight="30%" value={cand.score_breakdown.literature_consensus} color="#2563eb" />
              <ScoreBar label="Química & Térmica" weight="25%" value={cand.score_breakdown.chemical_thermodynamic_fit} color="#059669" />
              <ScoreBar label={valBreakdownLabel} weight={valBreakdownWeight} value={cand.score_breakdown.mechanical_process_viability} color="#7c3aed" />
              <ScoreBar label="Regulação UE" weight="15%" value={cand.score_breakdown.regulatory_safety_clearance} color="#0d9488" />
              <ScoreBar label="TRL & Bancada 351" weight="10%" value={cand.score_breakdown.trl_lab_readiness} color="#ea580c" />
            </div>

            {/* Grelha 2 Colunas: Química vs. Mecânica */}
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: '0.85rem' }}>
              {/* Dimensão Química */}
              <div style={{ backgroundColor: '#f0fdf4', padding: '0.85rem', borderRadius: '8px', border: '1px solid #bbf7d0' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', fontSize: '0.78rem', fontWeight: 700, color: '#166534', marginBottom: '0.4rem' }}>
                  <FlaskConical size={15} /> FORMULAÇÃO QUÍMICA & MISTURA
                </div>
                <p style={{ margin: '0 0 0.65rem', fontSize: '0.8rem', color: '#1e293b', lineHeight: 1.45 }}>
                  {cand.chemical_formulation.summary}
                </p>
                {cand.scientific_rationale?.why_this_mixture && (
                  <div
                    style={{
                      backgroundColor: '#dcfce7',
                      borderLeft: '3px solid #16a34a',
                      padding: '0.5rem 0.65rem',
                      borderRadius: '6px',
                      marginBottom: '0.65rem',
                      fontSize: '0.76rem',
                      color: '#14532d',
                      lineHeight: 1.45,
                    }}
                  >
                    <div style={{ fontWeight: 800, fontSize: '0.7rem', textTransform: 'uppercase', marginBottom: '0.15rem', color: '#166534' }}>
                      Porquê esta mistura química?
                    </div>
                    {cand.scientific_rationale.why_this_mixture}
                  </div>
                )}
                <div style={{ display: 'flex', flexDirection: 'column', gap: '0.35rem' }}>
                  {cand.chemical_formulation.active_compounds.map((comp, ci) => (
                    <div
                      key={ci}
                      style={{
                        backgroundColor: '#ffffff',
                        padding: '0.4rem 0.55rem',
                        borderRadius: '6px',
                        border: '1px solid #dcfce7',
                        fontSize: '0.76rem',
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '0.35rem', flexWrap: 'wrap' }}>
                        <strong style={{ color: '#0f172a' }}>{comp.name}</strong>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '0.25rem', flexWrap: 'wrap' }}>
                          {typeof comp.pubchem?.xlogp === 'number' && (
                            <span style={{ fontSize: '0.65rem', backgroundColor: '#f1f5f9', color: '#334155', padding: '0.08rem 0.35rem', borderRadius: '4px', fontWeight: 600 }}>
                              LogP {comp.pubchem.xlogp}
                            </span>
                          )}
                          {comp.pubchem?.ghs?.signal && comp.pubchem.ghs.signal !== 'Desconhecido' && (
                            <span
                              title={(comp.pubchem.ghs.h_codes || []).join(', ')}
                              style={{
                                fontSize: '0.65rem',
                                backgroundColor: comp.pubchem.ghs.severe_cmr || comp.pubchem.ghs.high_tox_env ? '#fef2f2' : comp.pubchem.ghs.signal === 'Danger' ? '#fffbeb' : '#ecfdf5',
                                color: comp.pubchem.ghs.severe_cmr || comp.pubchem.ghs.high_tox_env ? '#b91c1c' : comp.pubchem.ghs.signal === 'Danger' ? '#b45309' : '#047857',
                                border: '1px solid rgba(0,0,0,0.08)',
                                padding: '0.08rem 0.35rem',
                                borderRadius: '4px',
                                fontWeight: 700,
                              }}
                            >
                              GHS: {comp.pubchem.ghs.signal}
                            </span>
                          )}
                          {comp.pubchem?.found && (
                            <a
                              href={comp.pubchem.url}
                              target="_blank"
                              rel="noreferrer"
                              style={{
                                fontSize: '0.68rem',
                                backgroundColor: '#eff6ff',
                                color: '#1d4ed8',
                                padding: '0.1rem 0.4rem',
                                borderRadius: '4px',
                                textDecoration: 'none',
                                fontWeight: 600,
                                display: 'inline-flex',
                                alignItems: 'center',
                                gap: '0.2rem',
                              }}
                            >
                              PubChem {comp.pubchem.cid ? `CID ${comp.pubchem.cid}` : `SID ${comp.pubchem.sid}`} ({comp.pubchem.formula})
                              <ExternalLink size={10} />
                            </a>
                          )}
                        </div>
                      </div>
                      <div style={{ color: '#475569', fontSize: '0.72rem', marginTop: '0.15rem' }}>{comp.role}</div>
                    </div>
                  ))}
                </div>
              </div>

              {/* Dimensão Validação Adaptativa (Mecânica / Barreira / Analítica-Bio) */}
              <div style={{ backgroundColor: '#f5f3ff', padding: '0.85rem', borderRadius: '8px', border: '1px solid #ddd6fe' }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '0.4rem', flexWrap: 'wrap', marginBottom: '0.4rem' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', fontSize: '0.78rem', fontWeight: 700, color: '#5b21b6' }}>
                    <Cog size={15} /> {valSectionTitle}
                  </div>
                  {!requiresMechanics && (
                    <span style={{ fontSize: '0.66rem', backgroundColor: '#ede9fe', color: '#5b21b6', padding: '0.12rem 0.45rem', borderRadius: '999px', fontWeight: 700 }}>
                      Sem ensaios mecânicos estruturais
                    </span>
                  )}
                </div>
                <p style={{ margin: '0 0 0.65rem', fontSize: '0.8rem', color: '#1e293b', lineHeight: 1.45 }}>
                  {cand.mechanical_synergy.process_rationale}
                </p>
                {cand.scientific_rationale?.why_these_tests && (
                  <div
                    style={{
                      backgroundColor: '#ede9fe',
                      borderLeft: '3px solid #7c3aed',
                      padding: '0.5rem 0.65rem',
                      borderRadius: '6px',
                      marginBottom: '0.65rem',
                      fontSize: '0.76rem',
                      color: '#3b0764',
                      lineHeight: 1.45,
                    }}
                  >
                    <div style={{ fontWeight: 800, fontSize: '0.7rem', textTransform: 'uppercase', marginBottom: '0.15rem', color: '#5b21b6' }}>
                      {requiresMechanics ? 'Porquê estes ensaios mecânicos / processo?' : 'Porquê estes ensaios (e dispensa mecânica)?'}
                    </div>
                    {cand.scientific_rationale.why_these_tests}
                  </div>
                )}

                {cand.mechanical_synergy.literature_mechanical_signals.length > 0 && (
                  <div style={{ marginBottom: '0.55rem' }}>
                    <div style={{ fontSize: '0.7rem', fontWeight: 700, color: '#6d28d9', marginBottom: '0.2rem' }}>
                      {valSignalsLabel}
                    </div>
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.25rem' }}>
                      {cand.mechanical_synergy.literature_mechanical_signals.map((sig, si) => (
                        <span
                          key={si}
                          style={{
                            fontSize: '0.68rem',
                            backgroundColor: '#ffffff',
                            border: '1px solid #c4b5fd',
                            color: '#4c1d95',
                            padding: '0.12rem 0.4rem',
                            borderRadius: '4px',
                          }}
                        >
                          {sig}
                        </span>
                      ))}
                    </div>
                  </div>
                )}

                <div style={{ display: 'flex', flexDirection: 'column', gap: '0.35rem' }}>
                  {cand.mechanical_synergy.recommended_astm_iso_tests.map((test, ti) => (
                    <div
                      key={ti}
                      style={{
                        backgroundColor: '#ffffff',
                        padding: '0.4rem 0.55rem',
                        borderRadius: '6px',
                        border: '1px solid #ede9fe',
                        fontSize: '0.75rem',
                      }}
                    >
                      <div style={{ fontWeight: 700, color: '#4c1d95' }}>
                        {test.standard} — {test.name}
                      </div>
                      <div style={{ color: '#475569', fontSize: '0.71rem', marginTop: '0.1rem' }}>{test.purpose}</div>
                    </div>
                  ))}
                </div>
              </div>
            </div>

            {/* Avaliação Económica: Componentes + Ensaios + Custo por Unidade / Patamar 1-5 */}
            {cand.cost_evaluation && (() => {
              const ce = cand.cost_evaluation;
              const tier = ce.overall_cost_tier;
              const tierColor = tier <= 2 ? '#059669' : tier === 3 ? '#d97706' : '#dc2626';
              const tc = ce.testing_cost;
              return (
                <div
                  style={{
                    backgroundColor: '#f8fafc',
                    border: '1px solid #cbd5e1',
                    borderRadius: '8px',
                    padding: '0.85rem',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: '0.65rem',
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', fontSize: '0.78rem', fontWeight: 800, color: '#0f172a', textTransform: 'uppercase' }}>
                      <Coins size={15} color={tierColor} /> Avaliação de Custo & Fator de Decisão
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.3rem' }}>
                      <span style={{ fontSize: '0.7rem', color: '#475569', fontWeight: 600 }}>Escala (1–5):</span>
                      {[1, 2, 3, 4, 5].map((step) => (
                        <span
                          key={step}
                          style={{
                            width: '20px',
                            height: '18px',
                            display: 'inline-flex',
                            alignItems: 'center',
                            justifyContent: 'center',
                            borderRadius: '4px',
                            fontSize: '0.68rem',
                            fontWeight: 800,
                            backgroundColor: step <= tier ? tierColor : '#e2e8f0',
                            color: step <= tier ? '#ffffff' : '#64748b',
                          }}
                        >
                          {step}
                        </span>
                      ))}
                      <span style={{ fontSize: '0.72rem', fontWeight: 700, color: tierColor, marginLeft: '0.25rem' }}>
                        {ce.overall_cost_label}
                      </span>
                    </div>
                  </div>

                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: '0.7rem' }}>
                    {/* Sub-card: Custo dos Componentes por Unidade */}
                    <div style={{ backgroundColor: '#ffffff', border: '1px solid #e2e8f0', borderRadius: '6px', padding: '0.65rem' }}>
                      <div style={{ fontSize: '0.71rem', fontWeight: 800, color: '#0f172a', textTransform: 'uppercase', marginBottom: '0.25rem' }}>
                        Custo por Unidade de Produto & Componentes
                      </div>
                      <div style={{ fontSize: '0.86rem', fontWeight: 800, color: tierColor }}>
                        {ce.unit_cost.exact_cost_available
                          ? ce.unit_cost.display_text
                          : `Patamar ${ce.unit_cost.components_tier}/5 (custo exato sob cotação)`}
                      </div>
                      <div style={{ fontSize: '0.69rem', color: '#64748b', marginBottom: '0.45rem' }}>
                        Unidade: <strong>{ce.unit_cost.unit_label}</strong> • {ce.unit_cost.methodology_note}
                      </div>
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.25rem' }}>
                        {ce.components_breakdown.map((ci, cIdx) => (
                          <div
                            key={cIdx}
                            style={{
                              display: 'flex',
                              justifyContent: 'space-between',
                              alignItems: 'center',
                              gap: '0.4rem',
                              fontSize: '0.71rem',
                              backgroundColor: '#f8fafc',
                              padding: '0.25rem 0.45rem',
                              borderRadius: '4px',
                            }}
                          >
                            <span style={{ fontWeight: 600, color: '#1e293b' }}>
                              {ci.name}{' '}
                              <span style={{ color: '#64748b', fontWeight: 400 }}>
                                ({ci.typical_dosage_pct[0]}–{ci.typical_dosage_pct[1]}% m/m)
                              </span>
                            </span>
                            <span style={{ fontWeight: 700, color: '#334155', whiteSpace: 'nowrap' }}>
                              {ci.raw_eur_kg_range
                                ? `${ci.raw_eur_kg_range[0]}–${ci.raw_eur_kg_range[1]} €/kg`
                                : `Patamar ${ci.price_tier}/5`}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>

                    {/* Sub-card: Custo dos Ensaios Mecânicos e Validação */}
                    <div style={{ backgroundColor: '#ffffff', border: '1px solid #e2e8f0', borderRadius: '6px', padding: '0.65rem' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.25rem' }}>
                        <span style={{ fontSize: '0.71rem', fontWeight: 800, color: '#4c1d95', textTransform: 'uppercase' }}>
                          Ensaios Mecânicos & Validação (TRL 4–6)
                        </span>
                        <span style={{ fontSize: '0.68rem', fontWeight: 700, color: '#5b21b6', backgroundColor: '#ede9fe', padding: '0.08rem 0.4rem', borderRadius: '999px' }}>
                          Patamar {tc.testing_tier}/5
                        </span>
                      </div>
                      <div style={{ fontSize: '0.84rem', fontWeight: 800, color: '#4c1d95' }}>
                        Campanha Total: {tc.total_campaign_range_eur[0]} – {tc.total_campaign_range_eur[1]} € indicativos
                      </div>
                      <div style={{ fontSize: '0.7rem', color: '#475569', marginTop: '0.15rem', marginBottom: '0.4rem' }}>
                        {tc.has_mechanical_tests
                          ? `Ensaios Mecânicos (${tc.mechanical_tests_count}): ${tc.mechanical_range_eur[0]}–${tc.mechanical_range_eur[1]} €`
                          : 'Ensaios Mecânicos Estruturais: 0 € (Dispensados neste regime)'}
                        {tc.other_validation_count > 0 &&
                          ` • Barreira/Analítica (${tc.other_validation_count}): ${tc.other_validation_range_eur[0]}–${tc.other_validation_range_eur[1]} €`}
                      </div>
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.25rem' }}>
                        {tc.test_items.map((ti, tIdx) => (
                          <div
                            key={tIdx}
                            style={{
                              display: 'flex',
                              justifyContent: 'space-between',
                              alignItems: 'center',
                              gap: '0.4rem',
                              fontSize: '0.7rem',
                              backgroundColor: ti.category === 'mechanical' ? '#f5f3ff' : '#f8fafc',
                              padding: '0.25rem 0.45rem',
                              borderRadius: '4px',
                            }}
                          >
                            <span style={{ color: '#1e293b', fontWeight: 600 }}>
                              {ti.standard}{' '}
                              <span style={{ fontWeight: 400, color: '#64748b' }}>
                                ({ti.category === 'mechanical' ? 'Mecânico' : ti.category === 'barrier_surface' ? 'Barreira' : 'Analítica/Bio'})
                              </span>
                            </span>
                            <span style={{ fontWeight: 700, color: '#4c1d95', whiteSpace: 'nowrap' }}>
                              {ti.eur_low}–{ti.eur_high} €
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  </div>

                  <div style={{ fontSize: '0.74rem', color: '#334155', backgroundColor: '#ffffff', padding: '0.45rem 0.65rem', borderRadius: '6px', border: '1px dashed #cbd5e1', lineHeight: 1.45 }}>
                    <strong>Parecer de Decisão Económica:</strong>{' '}
                    {ce.decision_note}
                    {ce.decision_note && !ce.decision_note.includes('Validação laboratorial prevista:') && tc.mechanical_note
                      ? ` ${tc.mechanical_note}`
                      : ''}
                  </div>
                </div>
              );
            })()}

            {/* Parâmetros Experimentais Quantitativos Extraídos */}
            {cand.quantitative_evidence && cand.quantitative_evidence.length > 0 && (
              <div
                style={{
                  backgroundColor: '#f0f9ff',
                  border: '1px solid #bae6fd',
                  borderRadius: '8px',
                  padding: '0.6rem 0.85rem',
                  fontSize: '0.76rem',
                  color: '#0c4a6e',
                }}
              >
                <div style={{ fontWeight: 800, fontSize: '0.7rem', textTransform: 'uppercase', marginBottom: '0.25rem', color: '#0369a1' }}>
                  Parâmetros Experimentais Detetados na Literatura (Abstracts / Full-Text OA):
                </div>
                <ul style={{ margin: 0, paddingLeft: '1.1rem', display: 'flex', flexDirection: 'column', gap: '0.2rem' }}>
                  {cand.quantitative_evidence.map((qm, qi) => (
                    <li key={qi}>{qm}</li>
                  ))}
                </ul>
              </div>
            )}

            {/* Riscos / Alertas Térmicos */}
            {cand.risks_and_constraints.length > 0 && (
              <div
                style={{
                  backgroundColor: '#fffbeb',
                  border: '1px solid #fde68a',
                  borderRadius: '8px',
                  padding: '0.6rem 0.85rem',
                  fontSize: '0.78rem',
                  color: '#92400e',
                  display: 'flex',
                  alignItems: 'flex-start',
                  gap: '0.45rem',
                }}
              >
                <AlertTriangle size={15} style={{ flexShrink: 0, marginTop: '0.1rem' }} />
                <div>
                  <strong>Restrições & Pontos de Atenção:</strong> {cand.risks_and_constraints.join(' | ')}
                </div>
              </div>
            )}

            {/* Artigos Científicos Verificados */}
            <div style={{ backgroundColor: '#f8fafc', padding: '0.75rem', borderRadius: '8px', border: '1px solid #e2e8f0' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', fontSize: '0.74rem', fontWeight: 700, color: '#1e293b', textTransform: 'uppercase', marginBottom: '0.45rem' }}>
                <BookOpen size={14} color="#059669" /> Evidência Científica Verificada ({cand.supporting_references.length})
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.4rem' }}>
                {cand.supporting_references.map((ref, rIdx) => (
                  <div key={rIdx} style={{ fontSize: '0.78rem', display: 'flex', flexDirection: 'column', gap: '0.15rem', borderBottom: rIdx < cand.supporting_references.length - 1 ? '1px solid #e2e8f0' : 'none', paddingBottom: '0.35rem' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', flexWrap: 'wrap' }}>
                      <span style={{ fontWeight: 600, color: '#0f172a' }}>{ref.title}</span>
                      {ref.year ? <span style={{ color: '#64748b' }}>({ref.year})</span> : null}
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', flexWrap: 'wrap', fontSize: '0.7rem' }}>
                      {ref.source && (
                        <span style={{ backgroundColor: '#e2e8f0', color: '#334155', padding: '0.08rem 0.38rem', borderRadius: '4px', fontWeight: 600 }}>
                          {ref.source}
                        </span>
                      )}
                      {ref.doi_verified && (
                        <span style={{ backgroundColor: '#dcfce7', color: '#15803d', padding: '0.08rem 0.38rem', borderRadius: '4px', fontWeight: 700, display: 'inline-flex', alignItems: 'center', gap: '0.2rem' }}>
                          <CheckCircle2 size={10} /> DOI Verificado
                        </span>
                      )}
                      {ref.peer_reviewed === false && (
                        <span style={{ backgroundColor: '#fef3c7', color: '#b45309', padding: '0.08rem 0.38rem', borderRadius: '4px', fontWeight: 600 }}>
                          Preprint (Não Revisto por Pares)
                        </span>
                      )}
                      {ref.venue && <span style={{ color: '#64748b' }}>{ref.venue}</span>}
                      {typeof ref.citations === 'number' && ref.citations > 0 && (
                        <span style={{ color: '#475569' }}>• {ref.citations} citações</span>
                      )}
                      <a
                        href={ref.url || `https://doi.org/${ref.doi}`}
                        target="_blank"
                        rel="noreferrer"
                        style={{ color: '#2563eb', textDecoration: 'underline', display: 'inline-flex', alignItems: 'center', gap: '0.15rem' }}
                      >
                        {ref.doi} <ExternalLink size={10} />
                      </a>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        );
      })}

      {/* Requisitos de Processo & Caderno de Encargos (A Recolher com o Cliente) */}
      {report.discovery_questions && report.discovery_questions.length > 0 && (
        <div style={{ backgroundColor: '#ffffff', padding: '0.95rem 1.05rem', borderRadius: '2px', border: '1px solid #C7D7FE' }}>
          <div style={{ fontSize: '0.76rem', fontWeight: 700, color: '#031B4E', textTransform: 'uppercase', letterSpacing: '0.04em', marginBottom: '0.5rem', display: 'flex', alignItems: 'center', gap: '0.4rem', fontFamily: "'Ubuntu', sans-serif" }}>
            <Beaker size={14} color="#1724A9" /> Requisitos de Processo &amp; Caderno de Encargos (A Recolher com o Cliente)
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.35rem' }}>
            {report.discovery_questions.slice(0, 4).map((q, idx) => (
              <div key={idx} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '0.45rem 0.65rem', backgroundColor: '#F4F8FF', borderRadius: '2px', border: '1px solid #E4E4E4', fontSize: '0.79rem', color: '#000000', gap: '0.5rem' }}>
                <span>
                  {idx + 1}. {q}
                </span>
                <button
                  onClick={() => handleCopy(q)}
                  style={{
                    background: '#ffffff',
                    border: '1px solid #cbd5e1',
                    padding: '0.15rem 0.45rem',
                    borderRadius: '4px',
                    fontSize: '0.7rem',
                    cursor: 'pointer',
                    flexShrink: 0,
                  }}
                >
                  {copiedQuestion === q ? 'Copiado!' : 'Copiar'}
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Blindagem de Propriedade Intelectual & FTO Preliminar */}
      {(report.patent_fto_assessment || report.fto_legal_disclaimer) && (() => {
        const fto = report.patent_fto_assessment;
        const patents = fto?.patents || [];
        const hasActiveRisk = Boolean(fto?.design_around_required);
        return (
          <div
            style={{
              backgroundColor: hasActiveRisk ? '#fffbeb' : '#f8fafc',
              border: `1px solid ${hasActiveRisk ? '#fcd34d' : '#cbd5e1'}`,
              borderRadius: '10px',
              padding: '0.95rem 1.05rem',
              display: 'flex',
              flexDirection: 'column',
              gap: '0.7rem',
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.5rem' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', fontSize: '0.8rem', fontWeight: 800, color: '#0f172a', textTransform: 'uppercase' }}>
                <ShieldAlert size={15} color={hasActiveRisk ? '#d97706' : '#059669'} />
                Blindagem de Propriedade Intelectual &amp; FTO Preliminar ({fto?.target_country || 'PT'})
              </div>
              {fto && (
                <div style={{ display: 'flex', gap: '0.35rem', flexWrap: 'wrap', fontSize: '0.69rem', fontWeight: 700 }}>
                  <span style={{ backgroundColor: '#dcfce7', color: '#166534', padding: '0.12rem 0.45rem', borderRadius: '4px' }}>
                    Via Livre: {fto.via_livre_count}
                  </span>
                  <span style={{ backgroundColor: fto.active_risk_count > 0 ? '#fee2e2' : '#f1f5f9', color: fto.active_risk_count > 0 ? '#b91c1c' : '#475569', padding: '0.12rem 0.45rem', borderRadius: '4px' }}>
                    Patente Ativa: {fto.active_risk_count}
                  </span>
                  <span style={{ backgroundColor: '#dbeafe', color: '#1e40af', padding: '0.12rem 0.45rem', borderRadius: '4px' }}>
                    Cliente/Parceiro: {fto.client_partner_count}
                  </span>
                </div>
              )}
            </div>

            {patents.length > 0 && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.45rem' }}>
                {patents.map((p, idx) => {
                  const isRisk = p.fto_code === 'ACTIVE_PATENT_RISK';
                  const isPartner = p.fto_code === 'CLIENT_OR_PARTNER';
                  const badgeBg = isRisk ? '#fee2e2' : isPartner ? '#dbeafe' : '#dcfce7';
                  const badgeFg = isRisk ? '#b91c1c' : isPartner ? '#1d4ed8' : '#166534';
                  return (
                    <div
                      key={idx}
                      style={{
                        backgroundColor: '#ffffff',
                        border: `1px solid ${isRisk ? '#fca5a5' : '#e2e8f0'}`,
                        borderRadius: '8px',
                        padding: '0.6rem 0.75rem',
                        fontSize: '0.75rem',
                        display: 'flex',
                        flexDirection: 'column',
                        gap: '0.25rem',
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.4rem' }}>
                        <strong style={{ color: '#0f172a' }}>
                          {p.publication_number} {p.family_id && p.family_id !== 'N/D' ? `(Família ${p.family_id})` : ''} — {p.title}
                        </strong>
                        <span style={{ backgroundColor: badgeBg, color: badgeFg, padding: '0.12rem 0.45rem', borderRadius: '4px', fontSize: '0.68rem', fontWeight: 800 }}>
                          {p.fto_classification}
                        </span>
                      </div>
                      <div style={{ fontSize: '0.71rem', color: '#475569', display: 'flex', flexWrap: 'wrap', gap: '0.75rem' }}>
                        <span><strong>Titular:</strong> {p.applicant}</span>
                        <span><strong>Prioridade:</strong> {p.priority_date}</span>
                        <span><strong>Expiração prevista:</strong> {p.expected_expiration_date}</span>
                        <span><strong>Estado:</strong> {p.legal_status}</span>
                        <span><strong>Jurisdições:</strong> {(p.jurisdictions || []).join(', ')}</span>
                      </div>
                      <div style={{ fontSize: '0.71rem', color: '#334155' }}>
                        {p.fto_rationale} <strong>Ação:</strong> {p.recommended_action}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            {hasActiveRisk && (fto?.design_around_recommendations || []).length > 0 && (
              <div style={{ backgroundColor: '#fef2f2', border: '1px solid #fecaca', borderRadius: '8px', padding: '0.7rem 0.85rem', fontSize: '0.74rem', color: '#7f1d1d' }}>
                <div style={{ fontWeight: 800, marginBottom: '0.35rem' }}>
                  Rotas Obrigatórias de Design-Around (Proibida Cópia Direta de Claims Ativas):
                </div>
                <ul style={{ margin: 0, paddingLeft: '1.1rem', display: 'flex', flexDirection: 'column', gap: '0.3rem' }}>
                  {fto?.design_around_recommendations.map((rec, ri) => (
                    <li key={ri}>
                      <strong>{rec.strategy}:</strong> {rec.rationale} <em>({rec.ip_outcome})</em>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <div style={{ fontSize: '0.71rem', color: '#475569', backgroundColor: '#ffffff', padding: '0.55rem 0.7rem', borderRadius: '6px', border: '1px dashed #94a3b8', lineHeight: 1.45 }}>
              {fto?.legal_disclaimer || report.fto_legal_disclaimer}
            </div>
          </div>
        );
      })()}

      {/* Auditoria Colapsável das Fontes e Hipóteses Rejeitadas */}
      {report.sources_audit && report.sources_audit.length > 0 && (
        <div style={{ backgroundColor: '#f8fafc', borderRadius: '8px', border: '1px solid #cbd5e1', overflow: 'hidden' }}>
          <button
            onClick={() => setShowAudit(!showAudit)}
            style={{
              width: '100%',
              background: 'none',
              border: 'none',
              padding: '0.65rem 0.9rem',
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              fontSize: '0.78rem',
              fontWeight: 700,
              color: '#334155',
              cursor: 'pointer',
            }}
          >
            <span style={{ display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
              <ShieldAlert size={14} color="#2563eb" />
              Auditoria de Fontes Consultadas ({report.sources_audit.length} conectores) & Filtros Anti-Alucinação
            </span>
            {showAudit ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
          </button>

          {showAudit && (
            <div style={{ padding: '0.75rem 0.9rem', borderTop: '1px solid #e2e8f0', display: 'flex', flexDirection: 'column', gap: '0.6rem' }}>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: '0.5rem' }}>
                {report.sources_audit.map((s, idx) => (
                  <div key={idx} style={{ backgroundColor: '#ffffff', padding: '0.5rem 0.65rem', borderRadius: '6px', border: '1px solid #e2e8f0', fontSize: '0.73rem' }}>
                    <div style={{ fontWeight: 700, color: '#0f172a' }}>{s.source}</div>
                    <div style={{ color: s.status === 'ok' ? '#059669' : s.status === 'awaiting_credentials' ? '#d97706' : '#dc2626', marginTop: '0.15rem' }}>
                      Estado: <strong>{s.status}</strong> • Resultados: {s.count}
                      {s.cache_hit ? ' (cache)' : ''}
                    </div>
                    {s.message && <div style={{ color: '#64748b', fontSize: '0.68rem', marginTop: '0.1rem' }}>{s.message}</div>}
                    {s.error && <div style={{ color: '#dc2626', fontSize: '0.68rem', marginTop: '0.1rem' }}>{s.error}</div>}
                  </div>
                ))}
              </div>

              {report.rejected_hypotheses && report.rejected_hypotheses.length > 0 && (
                <div style={{ backgroundColor: '#fef2f2', padding: '0.6rem', borderRadius: '6px', border: '1px solid #fecaca', fontSize: '0.75rem', color: '#991b1b' }}>
                  <strong>Hipóteses Bloqueadas por Regulação/Termodinâmica:</strong>
                  <ul style={{ margin: '0.25rem 0 0', paddingLeft: '1.1rem' }}>
                    {report.rejected_hypotheses.map((r, ri) => (
                      <li key={ri}>
                        <strong>{r.candidate_title}:</strong> {r.reason}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
};
