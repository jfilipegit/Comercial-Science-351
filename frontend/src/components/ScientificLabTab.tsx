import React, { useState } from 'react';
import type { FeasibilityReport } from '../types';
import { FeasibilityReportView } from './FeasibilityReportView';
import { FlaskConical, Play, ShieldAlert, Sparkles } from 'lucide-react';

const PRESETS = [
  {
    label: 'Teste Viável: Monomaterial MDO-PE (Química + Mecânica)',
    substrate: 'Filmes multicamada (PE, PA, EVOH)',
    challenge:
      'Conversão de filmes flexíveis multicamada não recicláveis em estruturas monomaterial MDO-PE com barreira equivalente a gases e resistência à selagem/delaminação.',
    directive: 'PPWR',
    regulatory_trigger: 'Obrigação de reciclabilidade Grau A/B (Design for Recycling) até 2030.',
    target_trl: 'TRL 5-6',
  },
  {
    label: 'Teste Viável: Papel Barreira PFAS-Free',
    substrate: 'Fibras celulósicas virgens / cartão takeaway',
    challenge:
      'Desenvolvimento de barreiras hidrofóbicas e lipofóbicas (óleo/gordura) 100% isentas de flúor (PFAS-free) mantendo resistência ao rasgo e dobragem.',
    directive: 'PPWR',
    regulatory_trigger: 'Proibição de PFAS em embalagens de papel em contacto alimentar (Art. 5.º PPWR).',
    target_trl: 'TRL 5-6',
  },
  {
    label: 'Teste Viável: Calçado (Solas TPU/Borracha + Adesivo Aquoso)',
    substrate: 'Solas de borracha vulcanizada e TPU para calçado',
    challenge:
      'Formulação de adesivos aquosos sem solventes aromáticos/isocianatos e reforço de solas bio-elastómero mantendo resistência à abrasão e força de descolagem (SATRA TM411).',
    directive: 'ESPR',
    regulatory_trigger: 'Passaporte Digital ESPR Calçado e restrições REACH a solventes/isocianatos.',
    target_trl: 'TRL 4-6',
    isImpossible: false,
  },
  {
    label: 'Teste Viável: Têxteis Funcionais (DWR PFAS-Free)',
    substrate: 'Tecido técnico de poliéster / poliamida',
    challenge:
      'Acabamento repelente à água e óleo (DWR) 100% isento de flúor (PFAS-free) com redução de libertação de microfibras após lavagem e resistência à abrasão Martindale.',
    directive: 'ESPR',
    regulatory_trigger: 'Eliminação vinculativa de PFAS C6/C8 e estratégia UE Têxteis Sustentáveis.',
    target_trl: 'TRL 4-5',
    isImpossible: false,
  },
  {
    label: 'Teste Viável: Cosmética Sem Microplásticos (REACH 78)',
    substrate: 'Emulsão cosmética e detergente líquido concentrado',
    challenge:
      'Substituição de polímeros acrílicos e microplásticos por modificadores reológicos celulósicos bio-based mantendo viscosidade, suspensão e biodegradabilidade OECD 301B.',
    directive: 'REACH',
    regulatory_trigger: 'Proibição de microplásticos intencionalmente adicionados (REACH Entrada 78).',
    target_trl: 'TRL 4-6',
    isImpossible: false,
  },
  {
    label: 'Teste Limite Impossível (Validar Bloqueio Anti-Alucinação)',
    substrate: 'Polímero puro 100% solúvel em água a 20 °C',
    challenge:
      'Garantir alta barreira ao vapor de água (WVTR < 0.1 g/m²·dia) sem revestimento ou camada protetora mantendo dissolução instantânea em água fria e estabilidade a 650 °C.',
    directive: 'PPWR',
    regulatory_trigger: 'Requisitos físicos e térmicos contraditórios.',
    target_trl: 'TRL 4-6',
    isImpossible: true,
  },
];

export const ScientificLabTab: React.FC = () => {
  const [substrate, setSubstrate] = useState('');
  const [challenge, setChallenge] = useState('');
  const [directive, setDirective] = useState('PPWR');
  const [regulatoryTrigger, setRegulatoryTrigger] = useState('');
  const [targetTrl, setTargetTrl] = useState('TRL 4-6');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [report, setReport] = useState<FeasibilityReport | null>(null);

  const applyPreset = (p: (typeof PRESETS)[number]) => {
    setSubstrate(p.substrate);
    setChallenge(p.challenge);
    setDirective(p.directive);
    setRegulatoryTrigger(p.regulatory_trigger);
    setTargetTrl(p.target_trl);
    setError(null);
  };

  const handleAnalyze = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!substrate.trim() || !challenge.trim()) {
      setError('Preencha o substrato e o desafio técnico para executar a pesquisa.');
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await fetch('http://127.0.0.1:8000/api/scientific-research/analyze', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          substrate,
          challenge,
          directive,
          regulatory_trigger: regulatoryTrigger,
          target_trl: targetTrl,
          company_name: 'Simulador Laboratorial Livre (Science 351)',
        }),
      });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `Erro HTTP ${res.status}`);
      }
      const data: FeasibilityReport = await res.json();
      setReport(data);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Erro ao comunicar com o motor científico.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.5rem' }}>
      {/* Intro & Presets */}
      <div
        style={{
          backgroundColor: '#FFFFFF',
          borderRadius: '2px',
          border: '1px solid #E4E4E4',
          borderTop: '3px solid #1724A9',
          padding: '1.5rem',
        }}
      >
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: '1rem', marginBottom: '1rem' }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', color: '#031B4E', fontWeight: 700, fontSize: '1.05rem', fontFamily: "'Ubuntu', sans-serif", textTransform: 'uppercase', letterSpacing: '0.03em' }}>
              <FlaskConical size={20} color="#1724A9" />
              Simulador / Laboratório de Viabilidade Química-Mecânica
            </div>
            <p style={{ margin: '0.3rem 0 0', fontSize: '0.84rem', color: '#656565' }}>
              Pesquisa federada em tempo real (<strong>OpenAlex Química &amp; Mecânica, Semantic Scholar, Europe PMC, NASA NTRS, Crossref, PubChem e arXiv</strong>).
              Calcula a probabilidade de solução por combinação e bloqueia hipóteses sem suporte científico sólido.
            </p>
          </div>
          <div
            style={{
              backgroundColor: '#F4F8FF',
              border: '1px solid #C7D2FE',
              borderLeft: '3px solid #1724A9',
              borderRadius: '2px',
              padding: '0.5rem 0.75rem',
              fontSize: '0.73rem',
              color: '#031B4E',
              display: 'flex',
              alignItems: 'center',
              gap: '0.4rem',
              fontWeight: 600,
            }}
          >
            <ShieldAlert size={15} color="#1724A9" />
            Rigor Anti-Alucinação Ativo (Mín. 2 fontes independentes + Validação DOI/PubChem)
          </div>
        </div>

        {/* Presets Rápidos */}
        <div style={{ marginBottom: '1.25rem' }}>
          <div style={{ fontSize: '0.73rem', fontWeight: 700, color: '#64748b', textTransform: 'uppercase', marginBottom: '0.45rem' }}>
            Cenários de Teste Rápido:
          </div>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem' }}>
            {PRESETS.map((p, idx) => (
              <button
                key={idx}
                type="button"
                onClick={() => applyPreset(p)}
                style={{
                  backgroundColor: p.isImpossible ? '#fef2f2' : '#f0fdf4',
                  color: p.isImpossible ? '#991b1b' : '#166534',
                  border: `1px solid ${p.isImpossible ? '#fecaca' : '#bbf7d0'}`,
                  padding: '0.35rem 0.7rem',
                  borderRadius: '6px',
                  fontSize: '0.76rem',
                  fontWeight: 600,
                  cursor: 'pointer',
                }}
              >
                {p.label}
              </button>
            ))}
          </div>
        </div>

        {/* Formulário Livre */}
        <form onSubmit={handleAnalyze} style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: '1rem' }}>
            <div>
              <label style={{ display: 'block', fontSize: '0.78rem', fontWeight: 700, color: '#1e293b', marginBottom: '0.3rem' }}>
                Substrato / Matriz Material *
              </label>
              <input
                type="text"
                value={substrate}
                onChange={(e) => setSubstrate(e.target.value)}
                placeholder="Ex.: rPET pós-consumo, papel kraft, alumínio, cortiça..."
                style={{ width: '100%' }}
              />
            </div>

            <div>
              <label style={{ display: 'block', fontSize: '0.78rem', fontWeight: 700, color: '#1e293b', marginBottom: '0.3rem' }}>
                Diretiva / Enquadramento UE
              </label>
              <select value={directive} onChange={(e) => setDirective(e.target.value)} style={{ width: '100%' }}>
                <option value="PPWR">PPWR (Embalagens / PFAS-Free / Reciclabilidade)</option>
                <option value="REACH">REACH (Químicos / SVHC / Biocidas / COVs)</option>
                <option value="ESPR">ESPR (Ecodesign / BPA-NI)</option>
                <option value="CSRD">CSRD (Economia Circular / Descarbonização)</option>
              </select>
            </div>

            <div>
              <label style={{ display: 'block', fontSize: '0.78rem', fontWeight: 700, color: '#1e293b', marginBottom: '0.3rem' }}>
                TRL Alvo
              </label>
              <input
                type="text"
                value={targetTrl}
                onChange={(e) => setTargetTrl(e.target.value)}
                placeholder="Ex.: TRL 4-6"
                style={{ width: '100%' }}
              />
            </div>
          </div>

          <div>
            <label style={{ display: 'block', fontSize: '0.78rem', fontWeight: 700, color: '#1e293b', marginBottom: '0.3rem' }}>
              Problema / Necessidade Técnica (Mistura Química + Desempenho Mecânico) *
            </label>
            <textarea
              rows={3}
              value={challenge}
              onChange={(e) => setChallenge(e.target.value)}
              placeholder="Descreva o problema químico e os requisitos mecânicos (ex.: resistência ao impacto, tração, barreira OTR/WVTR, adesão, viscosidade)..."
              style={{
                width: '100%',
                padding: '0.65rem',
                borderRadius: '8px',
                border: '1px solid #cbd5e1',
                fontFamily: 'inherit',
                fontSize: '0.86rem',
                boxSizing: 'border-box',
              }}
            />
          </div>

          <div>
            <label style={{ display: 'block', fontSize: '0.78rem', fontWeight: 700, color: '#1e293b', marginBottom: '0.3rem' }}>
              Restrições Adicionais / Gatilho Regulatório (Opcional)
            </label>
            <input
              type="text"
              value={regulatoryTrigger}
              onChange={(e) => setRegulatoryTrigger(e.target.value)}
              placeholder="Ex.: Contacto alimentar obrigatório, isento de isocianatos, cura abaixo de 180°C..."
              style={{ width: '100%' }}
            />
          </div>

          {error && (
            <div style={{ backgroundColor: '#fef2f2', border: '1px solid #fecaca', color: '#b91c1c', padding: '0.65rem', borderRadius: '8px', fontSize: '0.82rem' }}>
              {error}
            </div>
          )}

          <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
            <button
              type="submit"
              disabled={loading}
              style={{
                backgroundColor: loading ? '#8A91AC' : '#1724A9',
                color: '#FFFFFF',
                border: 'none',
                padding: '0.65rem 1.4rem',
                borderRadius: '2px',
                fontSize: '0.78rem',
                fontWeight: 700,
                textTransform: 'uppercase',
                letterSpacing: '0.05em',
                display: 'flex',
                alignItems: 'center',
                gap: '0.5rem',
                cursor: loading ? 'not-allowed' : 'pointer',
              }}
            >
              {loading ? <Sparkles size={16} /> : <Play size={16} />}
              {loading ? 'A consultar OpenAlex, Semantic Scholar, EPMC, NTRS, Crossref & PubChem...' : 'Executar Análise Científica Multi-Fonte'}
            </button>
          </div>
        </form>
      </div>

      {/* Resultado */}
      {report && (
        <div
          style={{
            backgroundColor: '#f0fdf4',
            border: '1px solid #a7f3d0',
            borderRadius: '12px',
            padding: '1.5rem',
          }}
        >
          <FeasibilityReportView report={report} />
        </div>
      )}
    </div>
  );
};
