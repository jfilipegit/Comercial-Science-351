"""
Classificação Explícita de 3 Níveis de Maturidade da Dor (`tipo_dor_lead`) — Science 351.

Regra de prevalência estrita (do mais quente para o mais frio), sem descartar nenhuma lead válida:
  1. `Dor Explícita` (85–100 pts) — Quente:
     Pelo menos um sinal factual de problema técnico ativo ou necessidade declarada
     (desafios Open Innovation, metas/lacunas reais em relatórios ESG/CSRD/EINF,
      submissões ECHA, vagas técnicas de I&D/Formulação ou notícias de desafio industrial).
  2. `I&D Ativo / Histórico` (70–84 pts) — Morna:
     Sem sinal de dor explícita aberta, mas com projetos de I&D em curso ou passados
     (CORDIS, PRR, PT2030, BDNS/PERTE, CDTI, SIFIDE, patentes OEPM/EPO).
     Foco comercial: scale-up industrial (TRL 4->7), redução de custo ou PI exclusiva fora do consórcio.
  3. `Pressão Regulatória` (55–69 pts) — Fria:
     Empresa industrial qualificada por CAE/CNAE, dimensão e país sob impacto direto de legislação
     (PPWR, REACH/PFAS, ESPR, ELV, Ley 7/2022), sem sinal técnico específico nem histórico público de I&D.
     Foco comercial: diagnóstico preventivo regulatório.
"""
import re
from typing import Any, Dict, List, Optional, Tuple

PAIN_MATURITY_EXPLICIT = "Dor Explícita"
PAIN_MATURITY_RD_ACTIVE = "I&D Ativo / Histórico"
PAIN_MATURITY_REGULATORY = "Pressão Regulatória"

OPEN_INNOVATION_SIGNAL_TYPE = "Desafio de Inovação Aberta Ativo"
OPEN_INNOVATION_SCORE_BONUS = 20

PAIN_MATURITY_ORDER = (
    PAIN_MATURITY_EXPLICIT,
    PAIN_MATURITY_RD_ACTIVE,
    PAIN_MATURITY_REGULATORY,
)

_RD_HISTORY_SIGNAL_TYPES = {
    "CORDIS I&D",
    "Financiamento BDNS / PERTE",
    "Financiamento CDTI / BDNS",
    "Ecossistema ES (BDNS / CDTI Beneficiários ES)",
    "PYME Innovadora (Ministerio Ciencia)",
    "Projeto I&D PT",
    "Patente OEPM/EPO",
    "OpenAlex Indústria PT",
}

_RD_HISTORY_MARKERS = (
    "cordis",
    "horizon europe",
    "h2020",
    "prr",
    "plano de recuperação",
    "portugal 2030",
    "pt2030",
    "compete 2030",
    "compete 2020",
    "bdns",
    "cdti",
    "perte",
    "pyme innovadora",
    "sifide",
    "patente",
    "oepm",
    "epo ipc",
    "from fossil to forest",
    "bioshoes4all",
    "texp@ct",
    "textended",
    "bioeconomia azul",
    "agenda lusitano",
    "embalagem do futuro",
    "greenauto",
    "be.neutral",
    "h2color",
)

_EXPLICIT_OPEN_INNOVATION_MARKERS = (
    "open innovation",
    "desafio aberto",
    "submissão echa",
    "echa submission",
    "consulta pública echa",
    "lacuna esg",
    "lacuna técnica",
    "coima ambiental",
    "multa ambiental",
)


def is_open_innovation_signal(signal: Dict[str, Any]) -> bool:
    """Verifica se um sinal corresponde ao tipo canónico de Desafio de Inovação Aberta Ativo."""
    if not isinstance(signal, dict):
        return False
    st = str(signal.get("signal_type") or "").strip().lower()
    return st == OPEN_INNOVATION_SIGNAL_TYPE.lower()


def extract_open_innovation_challenge(signals: Optional[List[Dict[str, Any]]]) -> Optional[Dict[str, str]]:
    """
    Extrai o desafio de Inovação Aberta ativo mais recente a partir de `lead_signals`.
    Devolve dict `{title, source_name, source_url, excerpt}` ou `None`.
    """
    for s in signals or []:
        if is_open_innovation_signal(s):
            return {
                "title": str(s.get("title") or "").strip(),
                "source_name": str(s.get("source_name") or "").strip(),
                "source_url": str(s.get("source_url") or "").strip(),
                "excerpt": str(s.get("excerpt") or "").strip(),
            }
    return None


def classify_lead_pain_maturity(
    lead: Dict[str, Any],
    signals: List[Dict[str, Any]],
) -> Tuple[str, int]:
    """
    Classifica uma lead numa das 3 categorias de maturidade da dor (`tipo_dor_lead`)
    com prevalência estrita (Dor Explícita > I&D Ativo / Histórico > Pressão Regulatória)
    e calcula o `lead_score` calibrado na respetiva faixa:
      - Dor Explícita        : 85 – 100
      - I&D Ativo / Histórico: 70 – 84
      - Pressão Regulatória  : 55 – 69

    Regra de Inovação Aberta:
      Se existir sinal `Desafio de Inovação Aberta Ativo` (ou `lead.get("is_open_innovation")`),
      garante classificação `Dor Explícita` e aplica bónus explícito +20 pontos sobre o score
      calculado (capped em 100 e respeitando o piso de 85 pts da faixa Dor Explícita).
    """
    open_innovation_signals: List[Dict[str, Any]] = []
    explicit_signals: List[Dict[str, Any]] = []
    rd_signals: List[Dict[str, Any]] = []
    patent_signals: List[Dict[str, Any]] = []
    ecosystem_signals: List[Dict[str, Any]] = []

    for s in signals or []:
        st = (s.get("signal_type") or "").strip()
        st_low = st.lower()
        sn_low = (s.get("source_name") or "").lower()
        t_low = (s.get("title") or "").lower()
        ex_low = (s.get("excerpt") or "").lower()
        blob = f"{st_low} {sn_low} {t_low} {ex_low}"

        # 0. Sinal dedicado de Desafio de Inovação Aberta Ativo (contrato partilhado)
        if is_open_innovation_signal(s):
            open_innovation_signals.append(s)
            continue

        # Ignorar hipóteses internas de Seed na deteção de dor explícita (são apenas enquadramento base)
        if st == "Conta-Alvo Seed PT" or t_low.startswith("atividade industrial (tier"):
            # Verificar apenas se menciona explicitamente consórcio PRR/SIFIDE para I&D Histórico
            if any(mk in sn_low for mk in ("prr", "sifide", "cordis", "compete", "pt2030", "portugal 2030")):
                rd_signals.append(s)
            continue

        # 1. Sinais factuais de Dor Explícita:
        #    - Relatórios ESG / CSRD / EINF / Gestão (já limpos e validados na BD)
        #    - Vagas técnicas ativas de I&D / Formulação / Materiais / Laboratório
        #    - Notícias de desafio industrial (Imprensa PT)
        #    - Open Innovation / ECHA
        if (
            any(k in st_low for k in ("relatório esg", "relatorio esg", "relatório de gestão", "relatorio de gestao", "einf"))
            or st in ("Vaga Ativa", "EURAXESS I&D", "BEP Pública", "Imprensa PT")
            or any(mk in blob for mk in _EXPLICIT_OPEN_INNOVATION_MARKERS)
        ):
            explicit_signals.append(s)
            continue

        # 2. Patentes & I&D Ativo / Histórico (CORDIS, PRR, PT2030, BDNS/PERTE, CDTI, PYME Innovadora, Patentes OEPM/EPO)
        if "patente" in st_low or "oepm" in st_low or "epo" in st_low:
            patent_signals.append(s)
            rd_signals.append(s)
            continue

        if st in _RD_HISTORY_SIGNAL_TYPES or any(mk in f"{st_low} {sn_low} {t_low}" for mk in _RD_HISTORY_MARKERS):
            rd_signals.append(s)
            continue

        # 3. Ecossistema / Associações / Diretórios
        ecosystem_signals.append(s)

    # Verificar também o campo signal_origin da lead caso algum sinal de I&D ou ESG histórico exista na origem
    origin_low = (lead.get("signal_origin") or "").lower()
    if not explicit_signals and any(mk in origin_low for mk in ("vaga ativa", "imprensa pt", "open innovation", "echa")):
        explicit_signals.append({"signal_type": lead.get("signal_origin")})
    if not rd_signals and any(mk in origin_low for mk in ("cordis", "bdns", "cdti", "perte", "oepm", "epo", "prr", "portugal 2030", "pt2030", "pyme innovadora")):
        rd_signals.append({"signal_type": lead.get("signal_origin")})

    has_open_innovation = bool(open_innovation_signals) or bool(lead.get("is_open_innovation"))

    urgency = (lead.get("urgency_level") or "").strip().lower()
    urgency_bonus = 3 if urgency == "crítica" else (2 if urgency == "alta" else 0)
    has_dm = bool(
        (lead.get("contact_name") or "").strip()
        and "por enriquecer" not in (lead.get("contact_name") or "").lower()
    )
    has_site = bool((lead.get("website") or "").strip())
    size_low = (lead.get("size_employees") or "").lower()
    is_large = any(tok in size_low for tok in ("250+", "500+", "1000+", "grande"))

    # Regra de Prevalência (do mais quente para o mais frio) — score base
    if explicit_signals:
        # Categoria 1: Dor Explícita -> 85 a 100 pts
        score = 85
        score += min(6, (len(explicit_signals) - 1) * 3)
        if rd_signals:
            score += 3
        if patent_signals:
            score += 2
        score += urgency_bonus
        if has_dm:
            score += 2
        if is_large:
            score += 1
        base_category = PAIN_MATURITY_EXPLICIT
        base_score = max(85, min(100, int(score)))
    elif rd_signals or patent_signals:
        # Categoria 2: I&D Ativo / Histórico -> 70 a 84 pts
        score = 72
        score += min(4, max(0, len(rd_signals) - 1) * 2)
        if patent_signals:
            score += 3
        score += urgency_bonus
        if has_dm:
            score += 2
        if ecosystem_signals:
            score += 1
        base_category = PAIN_MATURITY_RD_ACTIVE
        base_score = max(70, min(84, int(score)))
    else:
        # Categoria 3: Pressão Regulatória -> 55 a 69 pts
        score = 57
        score += urgency_bonus
        if ecosystem_signals:
            score += 3
        if has_dm:
            score += 3
        if has_site:
            score += 2
        if is_large:
            score += 2
        base_category = PAIN_MATURITY_REGULATORY
        base_score = max(55, min(69, int(score)))

    if has_open_innovation:
        boosted = min(100, int(base_score) + OPEN_INNOVATION_SCORE_BONUS)
        return PAIN_MATURITY_EXPLICIT, max(85, boosted)

    return base_category, base_score


def get_commercial_approach_profile(
    tipo_dor_lead: Optional[str],
    *,
    company_name: str = "",
    directive: str = "PPWR",
    sector: str = "",
    language: str = "PT",
) -> Dict[str, Any]:
    """
    Devolve o perfil comercial, badges e narrativa adaptada à temperatura da lead
    para a Ficha de Detalhe ("Abrir Ciclo") e para a Proposta Comercial (PT/ES/EN).
    """
    cat = (tipo_dor_lead or PAIN_MATURITY_REGULATORY).strip()
    comp = (company_name or "a empresa").strip()
    dir_lbl = (directive or "PPWR / REACH").strip()
    sec_lbl = (sector or "indústria transformadora").strip()
    lang = (language or "PT").strip().upper()

    if cat == PAIN_MATURITY_EXPLICIT:
        openings = {
            "PT": (
                f"Abordagem de Resolução Direta: Foram identificadas evidências factuais de desafio técnico/ESG ativo em {comp}. "
                f"A Science 351 propõe atuar diretamente sobre esta dor declarada no setor de {sec_lbl} ({dir_lbl}), "
                "com formulação dedicada em bancada e validação normativa rápida para entrada em linha fabril."
            ),
            "ES": (
                f"Enfoque de Resolución Directa: Se han identificado evidencias factuales de reto técnico/ESG activo en {comp}. "
                f"Science 351 propone actuar directamente sobre esta necesidad en {sec_lbl} ({dir_lbl}), "
                "mediante formulación dedicada en laboratorio y validación normativa rápida para planta industrial."
            ),
            "EN": (
                f"Direct Problem-Solving Approach: Factual evidence of an active technical/ESG challenge has been identified at {comp}. "
                f"Science 351 proposes addressing this declared need in {sec_lbl} ({dir_lbl}) directly through dedicated bench formulation "
                "and rapid standardized validation for industrial deployment."
            ),
        }
        return {
            "tipo_dor_lead": PAIN_MATURITY_EXPLICIT,
            "temperature": "Quente",
            "badge_label": "Dor Explícita • Quente",
            "score_band": "85–100 pts",
            "approach_title": "Resolução Direta de Problema Técnico Declarado",
            "approach_summary": (
                "Lead com evidência factual de lacuna ESG, vaga técnica I&D, desafio aberto ou notícia industrial. "
                "Abordagem direta focada na resolução rápida do problema específico em bancada e validação normativa."
            ),
            "proposal_opening": openings.get(lang, openings["PT"]),
        }

    if cat == PAIN_MATURITY_RD_ACTIVE:
        openings = {
            "PT": (
                f"Abordagem de Complementaridade & Scale-up de I&D: {comp} demonstra atividade prévia/ativa em projetos de I&D ou patentes. "
                "Sem assumir problemas por resolver, a Science 351 posiciona-se como parceiro bilateral para acelerar o scale-up industrial (TRL 4→7), "
                f"otimizar custo unitário de formulação sob {dir_lbl} e assegurar Propriedade Intelectual 100% exclusiva fora de consórcios."
            ),
            "ES": (
                f"Enfoque de Complementariedad y Escalado de I+D: {comp} cuenta con trayectoria activa en proyectos de I+D+i o patentes. "
                "Sin asumir problemas sin resolver, Science 351 se posiciona como socio bilateral para acelerar el escalado industrial (TRL 4→7), "
                f"optimizar el coste unitario de formulación bajo {dir_lbl} y garantizar Propiedad Intelectual 100% exclusiva fuera de consorcios."
            ),
            "EN": (
                f"R&D Complementarity & Scale-up Approach: {comp} demonstrates active or historical R&D projects or patents. "
                "Without assuming unresolved issues, Science 351 positions itself as a bilateral lab partner to accelerate industrial scale-up (TRL 4→7), "
                f"reduce unit formulation cost under {dir_lbl}, and deliver 100% exclusive IP outside shared consortia."
            ),
        }
        return {
            "tipo_dor_lead": PAIN_MATURITY_RD_ACTIVE,
            "temperature": "Morna",
            "badge_label": "I&D Ativo • Morna",
            "score_band": "70–84 pts",
            "approach_title": "Complementaridade, Scale-up Industrial (TRL 4→7) & PI Exclusiva",
            "approach_summary": (
                "Empresa com histórico ou projetos de I&D/patentes sem dor aberta declarada. "
                "Não assumir problema por resolver: focar a abordagem em scale-up fabril (TRL 4→7), redução de custo unitário ou apropriação de PI exclusiva fora do consórcio."
            ),
            "proposal_opening": openings.get(lang, openings["PT"]),
        }

    openings = {
        "PT": (
            f"Abordagem de Diagnóstico Preventivo Regulatório: Como fabricante industrial no setor de {sec_lbl}, {comp} "
            f"está diretamente exposta aos prazos vinculativos de {dir_lbl}. "
            "A Science 351 propõe um diagnóstico preventivo de materiais e substratos para antecipar requisitos de conformidade, "
            "evitar bloqueios de fornecimento e planear reformulações com previsibilidade técnica."
        ),
        "ES": (
            f"Enfoque de Diagnóstico Preventivo Regulatorio: Como fabricante industrial en {sec_lbl}, {comp} "
            f"está directamente expuesta a los plazos vinculantes de {dir_lbl}. "
            "Science 351 propone un diagnóstico preventivo de materiales y sustratos para anticipar el cumplimiento normativo "
            "y planificar reformulaciones con rigor técnico antes de las fechas límite."
        ),
        "EN": (
            f"Preventive Regulatory Diagnostics Approach: As an industrial manufacturer in {sec_lbl}, {comp} "
            f"faces binding compliance milestones under {dir_lbl}. "
            "Science 351 proposes a preventive materials & substrate audit to anticipate regulatory obligations "
            "and prepare drop-in reformulations ahead of enforcement deadlines."
        ),
    }
    return {
        "tipo_dor_lead": PAIN_MATURITY_REGULATORY,
        "temperature": "Fria",
        "badge_label": "Pressão Regulatória • Fria",
        "score_band": "55–69 pts",
        "approach_title": "Diagnóstico Preventivo Regulatório & Antecipação de Conformidade",
        "approach_summary": (
            "Empresa industrial sob impacto direto de legislação (PPWR, REACH/PFAS, ESPR, ELV) sem sinal público de dor ou I&D detetado. "
            "Abordagem consultiva e preventiva focada em auditoria de risco regulatório e preparação de alternativas técnicas."
        ),
        "proposal_opening": openings.get(lang, openings["PT"]),
    }
