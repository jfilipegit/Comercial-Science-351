"""
Motor de Blindagem de Propriedade Intelectual (PI) & FTO Preliminar da Science 351.

Implementa as 4 regras obrigatórias de PI sobre patentes consultadas (EPO OPS, OEPM/INVENES,
Google Patents, Lens):
1. Extração de Estado Jurídico e Geográfico (número de publicação/família, titular,
   data de prioridade e expiração prevista, estado legal e jurisdições com proteção vigente).
2. Classificação Operativa de Risco (FTO Preliminar):
   - [VIA LIVRE]
   - [⚠️ PATENTE ATIVA — REQUER DESIGN-AROUND OU LICENCIAMENTO]
   - [PATENTE DO CLIENTE / PARCEIRO]
3. Proibição de cópia direta de reivindicações (claims) de patentes ativas e geração de
   rotas químicas/processuais alternativas (Design-Around) para criação de nova PI exclusiva.
4. Salvaguarda Jurídica Automática (PT, ES, EN) para todos os relatórios RAG e propostas.
"""
from __future__ import annotations

from datetime import date, datetime
import re
from typing import Any, Dict, List, Optional, Tuple

from country_rules import normalize_iso_country_code

FTO_STATUS_FREE = "[VIA LIVRE]"
FTO_STATUS_ACTIVE_RISK = "[⚠️ PATENTE ATIVA — REQUER DESIGN-AROUND OU LICENCIAMENTO]"
FTO_STATUS_CLIENT_PARTNER = "[PATENTE DO CLIENTE / PARCEIRO]"

# Estados membros da Convenção da Patente Europeia (EPC) cobertos por patentes EP
EPC_MEMBER_STATES = {
    "PT", "ES", "FR", "DE", "NL", "IT", "BE", "LU", "DK", "CH", "UK", "GB",
    "AT", "IE", "SE", "FI", "NO", "PL", "CZ", "HU", "RO", "GR", "BG", "HR",
    "SK", "SI", "EE", "LV", "LT", "CY", "MT", "TR",
}

# Fornecedores estratégicos globais de matérias-primas químicas/poliméricas (parceiros de licenciamento/scale-up)
KNOWN_RAW_MATERIAL_SUPPLIERS = (
    "basf", "dow ", "dow chemical", "covestro", "evonik", "clariant", "arkema",
    "solvay", "syensqo", "lanxess", "wacker", "eastman", "dsm", "corbion",
    "totalenergies", "sabic", "borealis", "repsol", "braskem", "henkel", "huntsman",
    "dupont", "celanese", "lyondellbasell", "exxonmobil", "ineos", "sika", "akzonobel",
    "ppg", "sherwin-williams", "byk", "altana", "croda", "cargill", "roquette",
    "novozymes", "novonesis", "natureworks", "ingredion", "upm", "stora enso",
)

FTO_LEGAL_DISCLAIMERS: Dict[str, str] = {
    "PT": (
        "Salvaguarda Jurídica (FTO Preliminar): A presente análise de patentes constitui um rastreio técnico "
        "preliminar de estado da técnica e liberdade de operação (Freedom-to-Operate — FTO) baseado em bases "
        "públicas (EPO OPS, OEPM/INVENES, WIPO PATENTSCOPE, Swissreg IPI CH, USPTO PatentsView, Google Patents, Lens) e NÃO constitui um parecer jurídico formal de FTO. "
        "A Science 351 proíbe a reprodução comercial direta de reivindicações (claims) de patentes ativas no "
        "território do cliente, orientando os projetos de I&D para rotas de Design-Around e geração de nova "
        "Propriedade Intelectual exclusiva. Antes de qualquer industrialização ou comercialização, recomenda-se "
        "validação jurídica formal por um Agente Oficial da Propriedade Industrial (AOPI) ou European Patent Attorney."
    ),
    "ES": (
        "Salvaguarda Jurídica (FTO Preliminar): El presente análisis de patentes constituye un cribado técnico "
        "preliminar del estado de la técnica y libertad de operación (Freedom-to-Operate — FTO) basado en bases "
        "públicas (EPO OPS, OEPM/INVENES, WIPO PATENTSCOPE, Swissreg IPI CH, Google Patents, Lens) y NO constituye un dictamen jurídico formal de FTO. "
        "Science 351 prohíbe la reproducción comercial directa de reivindicaciones (claims) de patentes activas en "
        "el territorio del cliente, orientando los proyectos de I+D+i hacia rutas de Design-Around y generación de "
        "nueva Propiedad Industrial exclusiva. Antes de cualquier industrialización o comercialización, se recomienda "
        "validación legal formal por un Agente Oficial de la Propiedad Industrial o European Patent Attorney."
    ),
    "EN": (
        "Legal Safeguard (Preliminary FTO Disclaimer): This patent analysis is a preliminary technical prior-art "
        "and Freedom-to-Operate (FTO) screening based on public patent databases (EPO OPS, OEPM/INVENES, WIPO PATENTSCOPE, "
        "Swissreg IPI CH, Google Patents, Lens) and does NOT constitute a formal legal FTO opinion. Science 351 strictly prohibits direct "
        "commercial reproduction of active patent claims in the client's territory, steering R&D projects toward "
        "Design-Around routes and proprietary IP generation. Formal legal clearance by a qualified Patent Attorney "
        "or European Patent Attorney is recommended prior to industrial scale-up or commercialization."
    ),
}

LLM_PATENT_FTO_POLICY_BLOCK = (
    "REGRA INVIOLÁVEL DE PROPRIEDADE INTELECTUAL (FTO & DESIGN-AROUND):\n"
    "- NUNCA recomendar a reprodução comercial direta de reivindicações (claims) de patentes ativas no território do cliente.\n"
    "- Sempre que a evidência incluir uma patente classificada como [⚠️ PATENTE ATIVA — REQUER DESIGN-AROUND OU LICENCIAMENTO], "
    "deves analisar explicitamente os limites das suas reivindicações e propor rotas químicas ou processuais alternativas "
    "(Design-Around — ex.: substituição do agente reticulante, alteração da matriz polimérica, uso de co-polímero ou via de "
    "síntese distinta) que contornem a proteção vigente e permitam gerar nova Propriedade Intelectual exclusiva para o cliente.\n"
    "- Patentes classificadas como [VIA LIVRE] (expiradas, caducadas ou sem proteção no país do cliente) podem ser usadas como "
    "referência livre de estado da técnica; patentes [PATENTE DO CLIENTE / PARCEIRO] representam oportunidade de scale-up ou licenciamento direto.\n"
)


def get_fto_legal_disclaimer(language: str = "PT") -> str:
    lang = (language or "PT").strip().upper()
    if lang.startswith("ES"):
        return FTO_LEGAL_DISCLAIMERS["ES"]
    if lang.startswith("EN"):
        return FTO_LEGAL_DISCLAIMERS["EN"]
    return FTO_LEGAL_DISCLAIMERS["PT"]


def _parse_yyyymmdd_or_year(raw: Any) -> Tuple[str, Optional[int]]:
    s = re.sub(r"[^0-9\-]", "", str(raw or "")).strip()
    if re.fullmatch(r"\d{8}", s):
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}", int(s[:4])
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return s, int(s[:4])
    m = re.search(r"(19|20)\d{2}", s)
    if m:
        yr = int(m.group(0))
        return f"{yr}-01-01", yr
    return "", None


def _compute_expiration(priority_date_str: str, priority_year: Optional[int]) -> Tuple[str, Optional[int]]:
    if priority_date_str and len(priority_date_str) >= 10:
        try:
            yr = int(priority_date_str[:4]) + 20
            return f"{yr}{priority_date_str[4:10]}", yr
        except Exception:
            pass
    if priority_year:
        exp_yr = priority_year + 20
        return f"{exp_yr}-01-01", exp_yr
    return "", None


def _infer_legal_status(
    doc_id: str,
    kind_code: str,
    explicit_status: str,
    expiration_year: Optional[int],
    current_year: Optional[int] = None,
) -> str:
    cy = current_year or date.today().year
    exp_low = (explicit_status or "").strip().lower()
    if any(
        k in exp_low
        for k in (
            "caduc", "lapsed", "withdrawn", "revoked", "cease", "abandoned",
            "erloschen", "radié", "gelöscht", "zurückgezogen", "inactive", "extinta",
        )
    ):
        return "Caducada"
    if any(k in exp_low for k in ("expir", "expired", "abgelaufen")):
        return "Expirada"
    if expiration_year is not None and expiration_year < cy:
        return "Expirada"

    kc = (kind_code or "").strip().upper()
    if not kc:
        m_kc = re.search(r"([ABTUY]\d?)$", (doc_id or "").strip().upper())
        kc = m_kc.group(1) if m_kc else ""

    if any(
        k in exp_low
        for k in (
            "active", "ativa", "granted", "concedida", "vigente",
            "in kraft", "en vigueur", "in force", "erteilt", "délivré", "valid",
        )
    ):
        return "Ativa / Concedida"
    if any(
        k in exp_low
        for k in (
            "pending", "pendente", "application", "anhängig", "en suspens", "published", "pct",
        )
    ):
        return "Pendente"

    if kc.startswith(("B", "T", "E")):
        return "Ativa / Concedida"
    if kc.startswith(("A", "U", "Y")):
        return "Pendente"
    return "Ativa / Concedida" if (expiration_year is None or expiration_year >= cy) else "Expirada"


def _infer_jurisdictions(doc_id: str, raw_jurisdictions: Any, designated_states: Any = None) -> List[str]:
    out: List[str] = []
    for bucket in (raw_jurisdictions, designated_states):
        if isinstance(bucket, list):
            for j in bucket:
                code = str(j or "").strip().upper()[:2]
                if code and code.isalpha() and code not in out:
                    out.append(code)
    m = re.match(r"^(?:PATENT:|OEPM:|WIPO:|SWISSREG:)?([A-Z]{2})", (doc_id or "").strip().upper())
    if m:
        cc = m.group(1)
        if cc not in out:
            out.insert(0, cc)
    return out or ["EP"]


def _is_protected_in_territory(jurisdictions: List[str], target_country: str) -> bool:
    tc = normalize_iso_country_code(target_country)
    jset = {j.upper() for j in jurisdictions}
    if tc in jset:
        return True
    if "EP" in jset and tc in EPC_MEMBER_STATES:
        return True
    if "WO" in jset:
        # Pedido PCT internacional em fase potencial de entrada nacional/regional (designando EP/CH/PT/ES)
        return True
    return False


def _matches_client_or_supplier(applicant: str, target_company_name: str) -> Tuple[bool, str]:
    app_low = (applicant or "").strip().lower()
    if not app_low:
        return False, ""
    comp_low = (target_company_name or "").strip().lower()
    stop = {"sa", "sl", "slu", "lda", "ltd", "inc", "gmbh", "ag", "group", "grupo", "industrias", "industria", "s.a", "s.l", "portugal", "espana", "españa", "spain", "schweiz", "suisse", "switzerland"}
    comp_tokens = [t for t in re.findall(r"[a-z0-9]{4,}", comp_low) if t not in stop]
    if comp_tokens and any(tok in app_low for tok in comp_tokens[:2]):
        return True, "Titularidade da própria empresa-alvo"
    for sup in KNOWN_RAW_MATERIAL_SUPPLIERS:
        if sup in app_low:
            return True, f"Fornecedor de matérias-primas / parceiro ({applicant})"
    return False, ""


def is_patent_record(doc: Dict[str, Any]) -> bool:
    if not isinstance(doc, dict):
        return False
    if doc.get("domain_tag") == "patent_fto":
        return True
    provider = str(doc.get("provider") or "").strip().lower()
    if provider in ("epo_ops", "oepm_invenes", "wipo_patentscope", "swissreg_ipi"):
        return True
    src = str(doc.get("source") or "").lower()
    doi = str(doc.get("doi") or "").upper()
    url = str(doc.get("url") or "").lower()
    if any(
        k in src
        for k in (
            "epo ops", "oepm", "invenes", "google patents", "lens.org", "patent",
            "wipo", "patentscope", "swissreg", "ipi ch", "ipi (",
        )
    ):
        return True
    if doi.startswith(("PATENT:", "OEPM:", "WIPO:", "SWISSREG:")):
        return True
    if doi.startswith(("EP", "WO", "US", "ES", "CH", "PT")) and any(
        u in url for u in ("espacenet", "patents.google", "lens.org", "patentscope.wipo", "swissreg.ch")
    ):
        return True
    return False


def classify_patent_fto(
    patent_doc: Dict[str, Any],
    *,
    target_country: str = "PT",
    target_company_name: str = "",
    current_year: Optional[int] = None,
) -> Dict[str, Any]:
    """Extrai estado jurídico/geográfico e classifica a patente num dos 3 cenários FTO."""
    raw_doi = str(patent_doc.get("doi") or "")
    pub_num = str(
        patent_doc.get("publication_number")
        or re.sub(r"^(?:PATENT:|OEPM:|WIPO:|SWISSREG:)", "", raw_doi, flags=re.IGNORECASE)
        or ""
    ).strip().upper()
    family_id = str(patent_doc.get("family_id") or "").strip()
    applicant = str(
        patent_doc.get("applicant")
        or patent_doc.get("holder")
        or patent_doc.get("owner")
        or ""
    ).strip()
    if not applicant:
        venue = str(patent_doc.get("venue") or "")
        if "•" in venue:
            applicant = venue.split("•", 1)[1].strip()
    kind_code = str(patent_doc.get("kind_code") or "").strip().upper()

    prio_raw = patent_doc.get("priority_date") or patent_doc.get("filing_date") or patent_doc.get("publication_date") or patent_doc.get("year")
    priority_date, prio_year = _parse_yyyymmdd_or_year(prio_raw)
    expected_expiration, exp_year = _compute_expiration(priority_date, prio_year)

    legal_status = _infer_legal_status(
        pub_num,
        kind_code,
        str(patent_doc.get("legal_status") or ""),
        exp_year,
        current_year=current_year,
    )
    jurisdictions = _infer_jurisdictions(
        pub_num,
        patent_doc.get("jurisdictions"),
        patent_doc.get("designated_states"),
    )
    tc = normalize_iso_country_code(target_country)
    protected_in_target = _is_protected_in_territory(jurisdictions, tc)

    is_client_or_partner, owner_note = _matches_client_or_supplier(applicant, target_company_name)

    fto_warning = ""
    if is_client_or_partner:
        fto_class = FTO_STATUS_CLIENT_PARTNER
        fto_code = "CLIENT_OR_PARTNER"
        rationale = f"{owner_note}. Oportunidade direta de scale-up industrial ou licenciamento/fornecimento de matéria-prima."
        action = "Validar licença de uso comercial ou acordo de fornecimento com o titular."
    elif legal_status in ("Expirada", "Caducada"):
        fto_class = FTO_STATUS_FREE
        fto_code = "FREE_TO_OPERATE"
        rationale = f"Patente {legal_status.lower()} (expiração prevista {expected_expiration or 'anterior ao período vigente'}). Domínio público técnico."
        action = "Utilizável como base livre de estado da técnica (validar patentes de melhoria posteriores)."
    elif not protected_in_target:
        fto_class = FTO_STATUS_FREE
        fto_code = "FREE_TO_OPERATE"
        rationale = f"Sem proteção territorial vigente em {tc} (jurisdições identificadas: {', '.join(jurisdictions)})."
        action = f"Via livre territorial preliminar em {tc}; verificar proteção caso o cliente exporte para {', '.join(jurisdictions)}."
    else:
        fto_class = FTO_STATUS_ACTIVE_RISK
        fto_code = "ACTIVE_PATENT_RISK"
        fto_warning = FTO_STATUS_ACTIVE_RISK
        rationale = (
            f"{FTO_STATUS_ACTIVE_RISK} Patente {legal_status.lower()} com proteção vigente/potencial em {tc} "
            f"(jurisdições: {', '.join(jurisdictions)}; expiração prevista: {expected_expiration or 'em vigor'}). "
            f"Proibida cópia direta das reivindicações (claims)."
        )
        action = (
            f"{FTO_STATUS_ACTIVE_RISK} Proibida cópia direta de claims — aplicar estratégia de Design-Around "
            "(substituição de reticulante/matriz/via de síntese fora dos limites das claims) ou avaliar licenciamento formal junto do titular."
        )

    return {
        "publication_number": pub_num or "N/D",
        "family_id": family_id or "N/D",
        "title": str(patent_doc.get("title") or "").strip(),
        "applicant": applicant or "Titular não especificado na fonte pública",
        "priority_date": priority_date or "N/D",
        "expected_expiration_date": expected_expiration or "N/D",
        "legal_status": legal_status,
        "jurisdictions": jurisdictions,
        "target_country": tc,
        "protected_in_target_country": protected_in_target,
        "fto_classification": fto_class,
        "fto_warning": fto_warning,
        "warning": fto_warning,
        "fto_code": fto_code,
        "fto_rationale": rationale,
        "recommended_action": action,
        "direct_copying_prohibited": True,
        "source": str(patent_doc.get("source") or "EPO OPS / OEPM / WIPO / Swissreg"),
        "provider": str(patent_doc.get("provider") or ""),
        "url": str(patent_doc.get("url") or ""),
    }


def build_design_around_recommendations(
    active_patents: List[Dict[str, Any]],
    *,
    substrate: str = "",
    challenge: str = "",
    sector_name: str = "",
) -> List[Dict[str, str]]:
    """Gera rotas concretas de Design-Around sempre que existam patentes ativas no mercado-alvo."""
    if not active_patents:
        return []
    blob = f"{substrate} {challenge} {sector_name}".lower()
    recs: List[Dict[str, str]] = [
        {
            "strategy": "Substituição do Agente Reticulante / Aditivo Funcional",
            "rationale": (
                "Reestruturar o sistema de reticulação ou compatibilização usando química alternativa fora do "
                "âmbito das reivindicações independentes (ex.: trocar isocianatos/epóxis protegidos por "
                "ácido cítrico, taninos, carbodiimidas bio-based ou enxertia reativa alternativa), gerando PI própria."
            ),
            "ip_outcome": "Contorno direto das claims de composição + patenteabilidade de nova formulação exclusiva do cliente.",
        },
        {
            "strategy": "Alteração da Matriz Polimérica ou Arquitetura de Camada",
            "rationale": (
                f"Modificar a matriz base ou arquitetura interfacial aplicada em '{substrate or sector_name or 'substrato industrial'}' "
                "(ex.: dispersão aquosa biopolimérica híbrida, blenda com razão estequiométrica fora da faixa reivindicada "
                "ou revestimento em monocamada funcional vs. multicamada patenteada)."
            ),
            "ip_outcome": "Eliminação de dependência de licenciamento e redução do risco de infração literal ou por equivalentes.",
        },
        {
            "strategy": "Via de Síntese / Processo Industrial Distinto",
            "rationale": (
                "Alterar os parâmetros críticos de processo (ex.: extrusão reativa sem solvente, cura UV/EB a baixa "
                "temperatura ou emulsificação enzimática em vez da rota térmica/solvente reivindicada nas patentes ativas)."
            ),
            "ip_outcome": "Proteção por segredo industrial (know-how) ou novo pedido de patente de processo em nome do cliente.",
        },
    ]
    if any(k in blob for k in ("papel", "cart", "celulos", "embalag", "plast", "film")):
        recs[0]["rationale"] = (
            "Substituir o agente barreira/reticulante reivindicado por combinação alternativa PFAS-free "
            "(ex.: celulose microfibrilada + cera vegetal/zeína ou compatibilizante reativo bio-based fora das faixas % reivindicadas)."
        )
    return recs


def build_patent_fto_assessment(
    papers: List[Dict[str, Any]],
    *,
    target_country: str = "PT",
    target_company_name: str = "",
    substrate: str = "",
    challenge: str = "",
    sector_name: str = "",
    language: str = "PT",
) -> Dict[str, Any]:
    """Constrói o bloco completo de blindagem PI / FTO preliminar para o relatório RAG e propostas."""
    classified: List[Dict[str, Any]] = []
    seen_nums = set()
    for doc in papers or []:
        if not is_patent_record(doc):
            continue
        item = classify_patent_fto(
            doc,
            target_country=target_country,
            target_company_name=target_company_name,
        )
        key = item["publication_number"]
        if key != "N/D" and key in seen_nums:
            continue
        seen_nums.add(key)
        classified.append(item)

    active_risk = [p for p in classified if p["fto_code"] == "ACTIVE_PATENT_RISK"]
    free_list = [p for p in classified if p["fto_code"] == "FREE_TO_OPERATE"]
    client_list = [p for p in classified if p["fto_code"] == "CLIENT_OR_PARTNER"]

    design_around = build_design_around_recommendations(
        active_risk,
        substrate=substrate,
        challenge=challenge,
        sector_name=sector_name,
    )

    overall_status = (
        FTO_STATUS_ACTIVE_RISK
        if active_risk
        else FTO_STATUS_CLIENT_PARTNER
        if client_list and not free_list
        else FTO_STATUS_FREE
    )

    tc_norm = normalize_iso_country_code(target_country)
    if active_risk:
        active_ids = ", ".join(p["publication_number"] for p in active_risk[:5])
        fto_summary = (
            f"{FTO_STATUS_ACTIVE_RISK} Detetada(s) {len(active_risk)} patente(s) vigente(s) com proteção no "
            f"mercado-alvo {tc_norm} ({active_ids}). Proibida cópia direta de reivindicações (claims); "
            f"obrigatória estratégia de Design-Around ou licenciamento junto do titular."
        )
    elif client_list:
        fto_summary = (
            f"{FTO_STATUS_CLIENT_PARTNER} Identificada(s) {len(client_list)} patente(s) de titularidade do "
            f"cliente/parceiro de matérias-primas em {tc_norm} (oportunidade de scale-up/licenciamento)."
        )
    else:
        fto_summary = (
            f"{FTO_STATUS_FREE} Triagem preliminar sem patentes ativas bloqueantes identificadas em {tc_norm} "
            f"({len(classified)} patente(s) analisada(s)). Proibida cópia direta de claims sem validação jurídica formal."
        )

    return {
        "overall_fto_status": overall_status,
        "fto_summary": fto_summary,
        "target_country": tc_norm,
        "patents_analyzed_count": len(classified),
        "via_livre_count": len(free_list),
        "active_risk_count": len(active_risk),
        "client_partner_count": len(client_list),
        "direct_copying_prohibited": True,
        "patents": classified,
        "design_around_required": len(active_risk) > 0,
        "design_around_recommendations": design_around,
        "legal_disclaimer": get_fto_legal_disclaimer(language),
        "legal_disclaimers_i18n": FTO_LEGAL_DISCLAIMERS,
    }
