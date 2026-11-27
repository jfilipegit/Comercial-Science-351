"""
Motor de Geração Multilingue de Propostas Comerciais & Técnicas Science 351 (PT, ES, EN).

- Mantém a interface da plataforma em Português, gerando todos os textos de saída para o cliente
  (abordagem comercial, resumo executivo científico, formulações propostas, ensaios laboratoriais,
  perguntas de descoberta técnica, enquadramento fiscal e nota RGPD/LSSI-CE) no idioma escolhido.
- Idioma padrão por país: ES -> 'ES', PT -> 'PT', restantes mercados -> 'EN' (sempre alterável).
- Respeita estritamente a regra '1.º Contacto sem Preço' (omissão total de valores monetários €
  no texto exportado salvo desbloqueio manual).
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from country_rules import (
    BASE_MONTHLY_CREDITS,
    ES_LIS_FISCAL_TEXT,
    ES_OPT_OUT_NOTICE,
    PT_OPT_OUT_NOTICE,
    PT_SIFIDE_FISCAL_TEXT,
    get_tax_incentive_rule,
    normalize_country,
    normalize_iso_country_code,
)
from scientific_engine.patent_fto import get_fto_legal_disclaimer

SUPPORTED_PROPOSAL_LANGUAGES = ("PT", "ES", "EN")

LANGUAGE_LABELS = {
    "PT": "Português",
    "ES": "Español",
    "EN": "English",
}


def normalize_proposal_language(lang: Optional[str], country: Optional[str] = None) -> str:
    """Normaliza o idioma da proposta ('PT', 'ES', 'EN') com padrão automático por país."""
    raw = (lang or "").strip().upper()
    if raw in ("PT", "PT-PT", "PORTUGUES", "PORTUGUÊS", "PORTUGUESE"):
        return "PT"
    if raw in ("ES", "ES-ES", "ESPANOL", "ESPAÑOL", "ESPANHOL", "SPANISH"):
        return "ES"
    if raw in ("EN", "EN-US", "EN-GB", "ENGLISH", "INGLES", "INGLÊS"):
        return "EN"

    c_raw = (country or "").strip().upper()
    if c_raw in ("ES", "ESP", "ESPAÑA", "ESPANHA", "SPAIN"):
        return "ES"
    if c_raw in ("PT", "PRT", "PORTUGAL", ""):
        return "PT"
    return "EN"


def get_localized_fiscal_text(country: Optional[str], language: str) -> str:
    """Devolve o enquadramento fiscal rigoroso do país da lead, redigido no idioma da proposta."""
    iso_code = normalize_iso_country_code(country)
    lang = normalize_proposal_language(language, iso_code)

    if iso_code == "ES":
        if lang == "ES":
            return (
                "Como entidad de I+D con sede en la Unión Europea (Portugal), los proyectos contratados a "
                "Science 351 son elegibles para las Deducciones Fiscales por I+D+i previstas en el Art. 35 "
                "de la Ley del Impuesto sobre Sociedades (LIS) en España, estructurando nuestros Informes "
                "Técnico-Científicos para respaldar la correspondiente certificación técnica (ENAC / Informe "
                "Motivado Vinculante), sujeto a validación fiscal del cliente."
            )
        if lang == "EN":
            return (
                "As an R&D entity based in the European Union (Portugal), projects contracted to Science 351 "
                "are eligible for Spanish R&D+i Corporate Tax Deductions under Article 35 of the Spanish "
                "Corporate Income Tax Law (LIS), with our Technical-Scientific Reports structured to support "
                "technical certification (ENAC / Binding Reasoned Report — Informe Motivado Vinculante), "
                "subject to the client's tax validation."
            )
        return ES_LIS_FISCAL_TEXT

    if iso_code != "PT":
        rule = get_tax_incentive_rule(iso_code)
        lbl = rule["label"]
        if lang == "EN":
            return (
                f"As an EU-based private R&D laboratory (Portugal), projects contracted to Science 351 can be "
                f"structured with full Technical-Scientific documentation to support local R&D tax incentives "
                f"in {rule['country_name']} ({lbl}), subject to the client's local tax advisor validation."
            )
        if lang == "ES":
            return (
                f"Como centro privado de I+D con sede en la UE (Portugal), los proyectos contratados a Science 351 "
                f"incluyen documentación técnico-científica estructurada para respaldar incentivos fiscales locales "
                f"en {rule['country_name']} ({lbl}), sujeto a validación fiscal local del cliente."
            )
        return (
            f"Como entidade de I&D sediada na União Europeia (Portugal), os projetos contratados à Science 351 "
            f"incluem Relatórios Técnico-Científicos estruturados para suportar o incentivo fiscal local em "
            f"{rule['country_name']} ({lbl}), sujeito a validação fiscal local do cliente."
        )

    # Portugal (PT)
    if lang == "ES":
        return (
            "Crédito fiscal de hasta el 82,5% en IRC a través de SIFIDE II en Portugal "
            "(proyectos elegibles mediante la acreditación oficial ANI de Science 351 en Portugal)."
        )
    if lang == "EN":
        return (
            "Up to 82.5% corporate income tax credit under Portugal's SIFIDE II regime "
            "(eligible R&D projects through Science 351's official ANI accreditation in Portugal)."
        )
    return PT_SIFIDE_FISCAL_TEXT


def get_localized_compliance_notice(country: Optional[str], language: str) -> Dict[str, str]:
    """Devolve a base legal B2B e nota obrigatória de opt-out no idioma da proposta."""
    c_code = normalize_country(country)
    lang = normalize_proposal_language(language, c_code)

    if c_code == "ES":
        if lang == "ES":
            return {
                "framework": "RGPD / LOPDGDD / LSSI-CE",
                "legal_basis": "Interés Legítimo B2B (Art. 6.1.f RGPD · LOPDGDD · Art. 21.2 LSSI-CE)",
                "opt_out_notice": ES_OPT_OUT_NOTICE,
            }
        if lang == "EN":
            return {
                "framework": "GDPR / LOPDGDD / LSSI-CE",
                "legal_basis": "B2B Legitimate Interest (Art. 6.1.f GDPR · Spanish LOPDGDD & Art. 21.2 LSSI-CE)",
                "opt_out_notice": (
                    "GDPR / LOPDGDD / LSSI-CE Notice: This B2B communication is sent under Legitimate Interest "
                    "(Art. 6.1.f GDPR and Spanish LOPDGDD/LSSI-CE) to share R&D solutions relevant to your industrial "
                    "operations. You may opt out at any time by replying 'UNSUBSCRIBE' or emailing privacidade@science351.pt."
                ),
            }
        return {
            "framework": "RGPD / LOPDGDD / LSSI-CE",
            "legal_basis": "Interesse Legítimo B2B (Art. 6.1.f RGPD · LOPDGDD · Art. 21.2 LSSI-CE)",
            "opt_out_notice": (
                "Informação RGPD / LOPDGDD / LSSI-CE: Este contacto B2B realiza-se ao abrigo do Interesse Legítimo "
                "(Art. 6.1.f RGPD, LOPDGDD e LSSI-CE) para apresentar soluções de I&D aplicáveis à sua atividade industrial. "
                "Pode opor-se (opt-out) a qualquer momento respondendo com 'REMOVER' ou escrevendo para privacidade@science351.pt."
            ),
        }

    # Portugal (PT)
    if lang == "ES":
        return {
            "framework": "RGPD / Ley n.º 41/2004 (Portugal)",
            "legal_basis": "Interés Legítimo B2B (Art. 6.1.f RGPD · Ley n.º 41/2004)",
            "opt_out_notice": (
                "Información RGPD / Ley 41/2004: Esta comunicación comercial B2B se realiza bajo la base del Interés "
                "Legítimo (Art. 6.1.f RGPD) para presentar soluciones de I+D relevantes para su actividad industrial. "
                "Puede ejercer su derecho de oposición (opt-out) en cualquier momento respondiendo con 'BAJA' o "
                "escribiendo a privacidade@science351.pt."
            ),
        }
    if lang == "EN":
        return {
            "framework": "GDPR / Portuguese Law No. 41/2004",
            "legal_basis": "B2B Legitimate Interest (Art. 6.1.f GDPR · Law No. 41/2004)",
            "opt_out_notice": (
                "GDPR / Law 41/2004 Notice: This B2B communication is conducted under Legitimate Interest "
                "(Art. 6.1.f GDPR) to present R&D solutions relevant to your industrial activity. You may opt out "
                "at any time by replying 'UNSUBSCRIBE' or writing to privacidade@science351.pt."
            ),
        }
    return {
        "framework": "RGPD / Lei n.º 41/2004",
        "legal_basis": "Interesse Legítimo B2B (Art. 6.1.f RGPD · Lei n.º 41/2004)",
        "opt_out_notice": PT_OPT_OUT_NOTICE,
    }


def _strip_monetary_mentions(text: str, lang: str = "PT") -> str:
    """Remove qualquer valor monetário em € caso '1.º Contacto sem Preço' esteja ativo."""
    placeholder = (
        "[bajo consulta]" if lang == "ES" else "[upon request]" if lang == "EN" else "[sob consulta]"
    )
    cleaned = re.sub(r"€\s*\d[\d.,\s\-–]*(?:/[a-zA-Z²2]+)?", placeholder, text or "")
    cleaned = re.sub(r"~?\s*\d[\d.,\-–]*\s*(?:€|EUR|euros?)(?:/[a-zA-Z²2]+)?", placeholder, cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"€/[\w²2]+", placeholder, cleaned)
    return cleaned


def _deterministic_translate_pt_text(text: str, target_lang: str) -> str:
    """Fallback determinístico de termos técnico-industriais PT -> ES / EN quando LLM não está disponível."""
    if not text or target_lang == "PT":
        return text

    out = str(text)
    if target_lang == "ES":
        replacements = [
            (r"\bSubstituição de\b", "Sustitución de"),
            (r"\bsubstituição de\b", "sustitución de"),
            (r"\bDesenvolvimento de\b", "Desarrollo de"),
            (r"\bdesenvolvimento de\b", "desarrollo de"),
            (r"\bFormulação de\b", "Formulación de"),
            (r"\bformulação de\b", "formulación de"),
            (r"\bValorização de\b", "Valorización de"),
            (r"\bvalorização de\b", "valorización de"),
            (r"\bCompatibilização de\b", "Compatibilización de"),
            (r"\bcompatibilização de\b", "compatibilización de"),
            (r"\bRedesenho para\b", "Rediseño para"),
            (r"\bRevestimentos\b", "Recubrimientos"),
            (r"\brevestimentos\b", "recubrimientos"),
            (r"\bEmbalagens\b", "Envases"),
            (r"\bembalagens\b", "envases"),
            (r"\bEnsaios laboratoriais\b", "Ensayos de laboratorio"),
            (r"\bensaios laboratoriais\b", "ensayos de laboratorio"),
            (r"\bEnsaios\b", "Ensayos"),
            (r"\bensaios\b", "ensayos"),
            (r"\bbarreira à gordura e humidade\b", "barrera a grasas y humedad"),
            (r"\bsem solventes orgânicos\b", "sin disolventes orgánicos"),
            (r"\bsem isocianatos livres\b", "sin isocianatos libres"),
            (r"\brecicláveis\b", "reciclables"),
            (r"\breciclável\b", "reciclable"),
            (r"\bpolímeros\b", "polímeros"),
            (r"\badesivos termoplásticos\b", "adhesivos termoplásticos"),
            (r"\badesivos aquosos\b", "adhesivos acuosos"),
            (r"\bsubprodutos agroalimentares\b", "subproductos agroalimentarios"),
            (r"\bconteúdo reciclado pós-consumo\b", "contenido reciclado posconsumo"),
            (r"\bincorporação de\b", "incorporación de"),
            (r"\bconforme\b", "conforme a"),
            (r"\bpara aplicações\b", "para aplicaciones"),
            (r"\bem conformidade\b", "en cumplimiento de"),
            (r"\bQual a\b", "¿Cuál es la"),
            (r"\bQual o\b", "¿Cuál es el"),
            (r"\bQuais os\b", "¿Cuáles son los"),
        ]
    else:  # EN
        replacements = [
            (r"\bSubstituição de\b", "Replacement of"),
            (r"\bsubstituição de\b", "replacement of"),
            (r"\bDesenvolvimento de\b", "Development of"),
            (r"\bdesenvolvimento de\b", "development of"),
            (r"\bFormulação de\b", "Formulation of"),
            (r"\bformulação de\b", "formulation of"),
            (r"\bValorização de\b", "Valorization of"),
            (r"\bvalorização de\b", "valorization of"),
            (r"\bCompatibilização de\b", "Compatibilization of"),
            (r"\bcompatibilização de\b", "compatibilization of"),
            (r"\bRedesenho para\b", "Redesign toward"),
            (r"\bRevestimentos\b", "Coatings"),
            (r"\brevestimentos\b", "coatings"),
            (r"\bEmbalagens\b", "Packaging"),
            (r"\bembalagens\b", "packaging"),
            (r"\bEnsaios laboratoriais\b", "Laboratory testing"),
            (r"\bensaios laboratoriais\b", "laboratory testing"),
            (r"\bEnsaios\b", "Tests"),
            (r"\bensaios\b", "tests"),
            (r"\bbarreira à gordura e humidade\b", "grease and moisture barrier"),
            (r"\bsem solventes orgânicos\b", "free of organic solvents"),
            (r"\bsem isocianatos livres\b", "free of unbound isocyanates"),
            (r"\brecicláveis\b", "recyclable"),
            (r"\breciclável\b", "recyclable"),
            (r"\bpolímeros\b", "polymers"),
            (r"\badesivos termoplásticos\b", "thermoplastic adhesives"),
            (r"\badesivos aquosos\b", "waterborne adhesives"),
            (r"\bsubprodutos agroalimentares\b", "agri-food by-products"),
            (r"\bconteúdo reciclado pós-consumo\b", "post-consumer recycled (PCR) content"),
            (r"\bincorporação de\b", "incorporation of"),
            (r"\bconforme\b", "in compliance with"),
            (r"\bpara aplicações\b", "for applications"),
            (r"\bem conformidade\b", "in compliance with"),
            (r"\bLaminados Têxteis\b", "Textile Laminates"),
            (r"\bespumas de PU convencionais em laminação por\b", "conventional PU foams in lamination with"),
            (r"\be monomateriais\b", "and mono-material structures"),
            (r"\bQual a\b", "What is the"),
            (r"\bQual o\b", "What is the"),
            (r"\bQuais os\b", "What are the"),
        ]

    for pat, repl in replacements:
        out = re.sub(pat, repl, out)
    return out


def _llm_translate_proposal_sections(payload: Dict[str, Any], target_lang: str) -> Optional[Dict[str, Any]]:
    """Usa o router Gemini leve para tradução técnico-científica nativa (ES/EN) de todo o payload."""
    if target_lang == "PT":
        return payload
    try:
        from scientific_engine.config import GEMINI_API_KEY
        from scientific_engine.gemini_router import call_best_lightweight_gemini

        if not GEMINI_API_KEY:
            return None

        lang_full = "Spanish (Español técnico industrial de España)" if target_lang == "ES" else "English (Technical Industrial English)"
        prompt = (
            f"Translate and technically adapt ALL string values in the JSON below into native, rigorous {lang_full}. "
            "Rules:\n"
            "1. Keep the exact JSON structure and keys unchanged.\n"
            "2. Do NOT leave ANY Portuguese words or mixed-language phrases anywhere in the output.\n"
            "3. Preserve all ASTM/ISO/VDA/TAPPI standard codes, chemical names, and regulatory directive acronyms (PPWR, REACH, ESPR, ELV, Ley 7/2022, SIFIDE II, LIS Art. 35, ENAC).\n"
            "4. Never invent prices or monetary values.\n"
            "5. Return ONLY valid JSON.\n\n"
            f"INPUT_JSON:\n{json.dumps(payload, ensure_ascii=False)}"
        )
        raw_text, _model_used = call_best_lightweight_gemini(prompt, temperature=0.12, json_mode=True, timeout=28)
        if not raw_text:
            return None
        cleaned_txt = raw_text.strip()
        if cleaned_txt.startswith("```"):
            cleaned_txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned_txt, flags=re.IGNORECASE | re.DOTALL).strip()
        res = json.loads(cleaned_txt)
        if isinstance(res, list) and res and isinstance(res[0], dict):
            res = res[0]
        if isinstance(res, dict) and res.get("executive_summary") and res.get("commercial_outreach_narrative"):
            return res
    except Exception:
        pass
    return None


def _build_native_defaults(
    *,
    lang: str,
    company_name: str,
    sector: str,
    directive: str,
    substrate: str,
    challenge: str,
    duration_months: int,
    monthly_retainer_eur: float,
    total_proposal_price: float,
    credits_used_total: float,
    total_credits_capacity: int,
    big_mac_multiplier: float,
    first_contact_no_price: bool,
    country: str,
    tax_credit: float,
    net_cost_for_client: float,
    raw_formulations: List[Dict[str, Any]],
    raw_tests: List[Dict[str, Any]],
    raw_questions: List[str],
    raw_exec_summary: str,
) -> Dict[str, Any]:
    """Constrói todas as secções estruturais nativamente no idioma alvo (PT, ES ou EN)."""
    dur_label = (
        ("6 meses" if duration_months == 6 else "3 meses (renovável 3+3)")
        if lang == "PT"
        else ("6 meses" if duration_months == 6 else "3 meses (renovable 3+3)")
        if lang == "ES"
        else ("6 months" if duration_months == 6 else "3 months (renewable 3+3)")
    )

    if lang == "ES":
        sub_t = _deterministic_translate_pt_text(substrate, "ES")
        chl_t = _deterministic_translate_pt_text(challenge, "ES")
        outreach = (
            f"Estimado equipo técnico de {company_name}, desde Science 351 (laboratorio independiente de I+D en química aplicada "
            f"y ciencia de materiales) hemos identificado oportunidades concretas para acelerar su hoja de ruta en {sector} "
            f"bajo el marco regulatorio {directive}. Nuestro enfoque combina formulación a medida sobre {sub_t} con validación "
            f"experimental en laboratorio (TRL 4–7) orientada a resolver: {chl_t}. "
            f"Trabajamos bajo un modelo ágil de Cuota Mensual de I+D ({BASE_MONTHLY_CREDITS} créditos/mes, duración estándar de {dur_label}) "
            f"con 100% de propiedad intelectual transferida al cliente."
        )
        exec_sum = (
            _deterministic_translate_pt_text(raw_exec_summary, "ES")
            if raw_exec_summary
            else (
                f"Evaluación técnico-científica multi-fuente orientada a {sub_t} y al reto industrial '{chl_t}' "
                f"bajo {directive}. Las rutas candidatas priorizan viabilidad en línea industrial, estabilidad físico-química "
                f"y conformidad normativa europea."
            )
        )
        default_qs = [
            f"¿Qué especificaciones críticas de proceso (temperatura, viscosidad o tiempo de ciclo) debe cumplir la formulación en su línea actual de {sector}?",
            f"¿Cuál es el objetivo de incorporación de material reciclado/bio-based o de eliminación de sustancias restringidas bajo {directive}?",
            "¿Disponen de muestras de sustrato de referencia para iniciar los ensayos piloto de validación en laboratorio?",
        ]
        retainer_text = (
            f"Modalidad: Cuota Mensual de I+D ({BASE_MONTHLY_CREDITS} créditos/mes) · Duración: {dur_label} · "
            f"Consumo estimado: {credits_used_total}/{total_credits_capacity} créditos."
        )
        if not first_contact_no_price:
            retainer_text += (
                f" Inversión estimada (Índice Big Mac {country}: {big_mac_multiplier:.2f}x): "
                f"€{monthly_retainer_eur:,.2f}/mes · Total: €{total_proposal_price:,.2f} + IVA."
            )
            if country == "PT":
                retainer_text += f" Crédito fiscal SIFIDE II (82,5%): -€{tax_credit:,.2f} · Coste neto: €{net_cost_for_client:,.2f}."
        else:
            retainer_text += " [Primer Contacto sin Precio: condiciones económicas detalladas disponibles tras reunión técnica de alcance]."

    elif lang == "EN":
        sub_t = _deterministic_translate_pt_text(substrate, "EN")
        chl_t = _deterministic_translate_pt_text(challenge, "EN")
        outreach = (
            f"Dear {company_name} R&D and Operations team, at Science 351 (an independent applied chemistry and materials "
            f"science R&D laboratory) we have mapped concrete experimental pathways to accelerate your {sector} roadmap "
            f"under {directive}. Our methodology combines custom formulation on {sub_t} with bench-to-pilot validation "
            f"(TRL 4–7) targeting: {chl_t}. "
            f"We operate through a dedicated Monthly R&D Retainer ({BASE_MONTHLY_CREDITS} credits/month, standard {dur_label} term) "
            f"with 100% exclusive intellectual property assigned to the client."
        )
        exec_sum = (
            _deterministic_translate_pt_text(raw_exec_summary, "EN")
            if raw_exec_summary
            else (
                f"Multi-source scientific feasibility assessment targeting {sub_t} and the industrial challenge '{chl_t}' "
                f"under {directive}. Candidate formulations prioritize drop-in line compatibility, verified physico-chemical "
                f"performance, and EU regulatory compliance."
            )
        )
        default_qs = [
            f"What critical processing parameters (temperature, viscosity, line speed, or cure time) must the formulation meet on your {sector} production line?",
            f"What target recycled/bio-based content or restricted-substance phase-out threshold are you aiming for under {directive}?",
            "Can you provide reference substrate samples to initiate baseline laboratory validation trials?",
        ]
        retainer_text = (
            f"Engagement Model: Monthly R&D Retainer ({BASE_MONTHLY_CREDITS} credits/month) · Term: {dur_label} · "
            f"Estimated allocation: {credits_used_total}/{total_credits_capacity} credits."
        )
        if not first_contact_no_price:
            retainer_text += (
                f" Estimated investment (Big Mac Index {country}: {big_mac_multiplier:.2f}x): "
                f"€{monthly_retainer_eur:,.2f}/month · Total: €{total_proposal_price:,.2f} + VAT."
            )
            if country == "PT":
                retainer_text += f" SIFIDE II tax credit (82.5%): -€{tax_credit:,.2f} · Net client cost: €{net_cost_for_client:,.2f}."
        else:
            retainer_text += " [First Contact Without Pricing: detailed financial terms shared after technical scoping call]."

    else:  # PT
        outreach = (
            f"Exma. Equipa Técnica da {company_name}, na Science 351 (laboratório independente de I&D em química aplicada "
            f"e ciência de materiais) identificámos rotas experimentais concretas para acelerar a vossa transição em {sector} "
            f"face a {directive}. A nossa abordagem combina formulação à medida sobre {substrate} com validação laboratorial "
            f"(TRL 4–7) focada em: {challenge}. "
            f"Operamos em regime de Avença Mensal de I&D ({BASE_MONTHLY_CREDITS} créditos/mês, duração padrão de {dur_label}) "
            f"com 100% da propriedade intelectual exclusiva do cliente."
        )
        exec_sum = (
            raw_exec_summary
            or (
                f"Avaliação técnico-científica multi-fonte focada em {substrate} e no desafio '{challenge}' sob {directive}. "
                f"As rotas candidatas priorizam compatibilidade com a linha industrial, desempenho físico-químico e conformidade regulamentar."
            )
        )
        default_qs = [
            f"Quais os parâmetros críticos de processo (temperatura, viscosidade, velocidade de linha) que a formulação deve cumprir em {sector}?",
            f"Qual a meta de incorporação de reciclado/bio-based ou eliminação de substâncias restritas sob {directive}?",
            "Existem amostras de substrato de referência disponíveis para iniciar os ensaios laboratoriais de linha de base?",
        ]
        retainer_text = (
            f"Regime: Avença Mensal de I&D ({BASE_MONTHLY_CREDITS} créditos/mês) · Duração: {dur_label} · "
            f"Alocação estimada: {credits_used_total}/{total_credits_capacity} créditos."
        )
        if not first_contact_no_price:
            retainer_text += (
                f" Investimento estimado (Índice Big Mac {country}: {big_mac_multiplier:.2f}x): "
                f"€{monthly_retainer_eur:,.2f}/mês · Total: €{total_proposal_price:,.2f} + IVA."
            )
            if country == "PT":
                retainer_text += f" Crédito fiscal SIFIDE II (82,5%): -€{tax_credit:,.2f} · Custo líquido: €{net_cost_for_client:,.2f}."
        else:
            retainer_text += " [1.º Contacto sem Preço ativo: valores financeiros omitidos no envio inicial até validação técnica]."

    formulations = [
        {
            "title": _deterministic_translate_pt_text(str(f.get("title") or ""), lang),
            "summary": _deterministic_translate_pt_text(str(f.get("summary") or ""), lang),
            "compounds": [str(c) for c in (f.get("compounds") or [])[:5]],
        }
        for f in raw_formulations[:3]
    ]
    tests = [
        {
            "standard": str(t.get("standard") or ""),
            "name": _deterministic_translate_pt_text(str(t.get("name") or ""), lang),
            "objective": _deterministic_translate_pt_text(str(t.get("objective") or ""), lang),
        }
        for t in raw_tests[:5]
    ]
    questions = (
        [_deterministic_translate_pt_text(q, lang) for q in raw_questions[:4]]
        if raw_questions
        else default_qs
    )

    return {
        "commercial_outreach_narrative": outreach,
        "executive_summary": exec_sum,
        "proposed_formulations": formulations,
        "suggested_lab_tests": tests,
        "discovery_questions": questions,
        "retainer_summary": retainer_text,
    }


def generate_multilingual_proposal_content(
    *,
    language: Optional[str],
    country: Optional[str],
    company_name: str,
    sector: str,
    directive: str,
    substrate: str,
    challenge: str,
    report_data: Optional[Dict[str, Any]],
    retainer_res: Dict[str, Any],
    use_llm_translation: bool = True,
    tipo_dor_lead: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Gera o pacote completo da proposta técnica e comercial no idioma selecionado ('PT', 'ES', 'EN'),
    com adaptação técnica integral, enquadramento fiscal rigoroso do país, nota RGPD/LSSI-CE
    e aplicação estrita da regra '1.º Contacto sem Preço'.
    """
    c_code = normalize_country(country)
    lang = normalize_proposal_language(language, c_code)
    rep = report_data if isinstance(report_data, dict) else {}

    raw_exec_summary = str(rep.get("executive_summary") or "").strip()
    raw_formulations: List[Dict[str, Any]] = []
    raw_tests: List[Dict[str, Any]] = []
    seen_stds = set()

    for cand in (rep.get("candidate_solutions") or [])[:3]:
        if not isinstance(cand, dict):
            continue
        cf = cand.get("chemical_formulation") or {}
        comps = [str(ac.get("name") or "") for ac in (cf.get("active_compounds") or []) if ac.get("name")]
        raw_formulations.append({
            "title": str(cand.get("title") or cand.get("name") or "Rota Formulada"),
            "summary": str(cf.get("summary") or cand.get("rationale") or ""),
            "compounds": comps[:5],
        })
        ms = cand.get("mechanical_synergy") or {}
        for t in (ms.get("recommended_astm_iso_tests") or []):
            if not isinstance(t, dict):
                continue
            std = str(t.get("standard") or "").strip()
            if std and std not in seen_stds:
                seen_stds.add(std)
                raw_tests.append({
                    "standard": std,
                    "name": str(t.get("test_name") or t.get("name") or std),
                    "objective": str(t.get("purpose") or t.get("objective") or ""),
                })

    raw_questions = [str(q).strip() for q in (rep.get("discovery_questions") or []) if str(q).strip()]
    first_contact_no_price = bool(retainer_res.get("first_contact_no_price", True))

    sections = _build_native_defaults(
        lang=lang,
        company_name=company_name,
        sector=sector or "Indústria Transformadora",
        directive=directive or "PPWR",
        substrate=substrate or "Substrato industrial",
        challenge=challenge or "Inovação material e conformidade regulamentar",
        duration_months=int(retainer_res.get("duration_months") or 3),
        monthly_retainer_eur=float(retainer_res.get("monthly_retainer_eur") or 10000.0),
        total_proposal_price=float(retainer_res.get("total_proposal_price") or 30000.0),
        credits_used_total=float(retainer_res.get("credits_used_total") or 0.0),
        total_credits_capacity=int(retainer_res.get("total_credits_capacity") or 480),
        big_mac_multiplier=float(retainer_res.get("big_mac_multiplier") or 1.0),
        first_contact_no_price=first_contact_no_price,
        country=c_code,
        tax_credit=float(retainer_res.get("sifide_tax_credit") or 0.0),
        net_cost_for_client=float(retainer_res.get("net_cost_for_client") or 0.0),
        raw_formulations=raw_formulations,
        raw_tests=raw_tests,
        raw_questions=raw_questions,
        raw_exec_summary=raw_exec_summary,
    )

    if tipo_dor_lead:
        try:
            from lead_discovery.pain_maturity import get_commercial_approach_profile

            prof = get_commercial_approach_profile(
                tipo_dor_lead,
                company_name=company_name,
                directive=directive or "PPWR",
                sector=sector or "Indústria Transformadora",
                language=lang,
            )
            opening = str(prof.get("proposal_opening") or "").strip()
            if opening:
                existing_narr = str(sections.get("commercial_outreach_narrative") or "").strip()
                sections["commercial_outreach_narrative"] = (
                    f"{opening}\n\n{existing_narr}" if existing_narr else opening
                )
        except Exception:
            pass

    # Quando ES ou EN, refinar com LLM técnico para eliminar 100% qualquer resíduo em Português
    translation_mode = "native_pt" if lang == "PT" else "deterministic_fallback"
    if lang in ("ES", "EN") and use_llm_translation:
        llm_payload = {
            "commercial_outreach_narrative": sections["commercial_outreach_narrative"],
            "executive_summary": sections["executive_summary"],
            "proposed_formulations": sections["proposed_formulations"],
            "suggested_lab_tests": sections["suggested_lab_tests"],
            "discovery_questions": sections["discovery_questions"],
        }
        translated = _llm_translate_proposal_sections(llm_payload, lang)
        if translated:
            for k in llm_payload:
                if k in translated and translated[k]:
                    sections[k] = translated[k]
            translation_mode = f"gemini_native_{lang.lower()}"

    fiscal_text = get_localized_fiscal_text(c_code, lang)
    compliance_loc = get_localized_compliance_notice(c_code, lang)
    fto_disclaimer = get_fto_legal_disclaimer(lang)
    patent_fto = (report_data or {}).get("patent_fto_assessment") if isinstance(report_data, dict) else None
    ip_fto_lines: List[str] = []
    if isinstance(patent_fto, dict) and (patent_fto.get("patents") or []):
        for pat in (patent_fto.get("patents") or [])[:5]:
            jurs = ", ".join(pat.get("jurisdictions") or [])
            ip_fto_lines.append(
                f"  - {pat.get('publication_number')} ({pat.get('applicant')}) | "
                f"Prioridade: {pat.get('priority_date')} | Expiração prevista: {pat.get('expected_expiration_date')} | "
                f"Estado: {pat.get('legal_status')} | Jurisdições: {jurs} -> {pat.get('fto_classification')}"
            )
        if patent_fto.get("design_around_required"):
            for rec in (patent_fto.get("design_around_recommendations") or [])[:2]:
                ip_fto_lines.append(f"    * Design-Around ({rec.get('strategy')}): {rec.get('rationale')}")
    ip_fto_header = {
        "PT": "9. PROPRIEDADE INTELECTUAL & SALVAGUARDA FTO PRELIMINAR",
        "ES": "9. PROPIEDAD INDUSTRIAL Y SALVAGUARDA FTO PRELIMINAR",
        "EN": "9. INTELLECTUAL PROPERTY & PRELIMINARY FTO SAFEGUARD",
    }[lang]

    if first_contact_no_price:
        sections["commercial_outreach_narrative"] = _strip_monetary_mentions(sections["commercial_outreach_narrative"], lang)
        sections["executive_summary"] = _strip_monetary_mentions(sections["executive_summary"], lang)
        sections["retainer_summary"] = _strip_monetary_mentions(sections["retainer_summary"], lang)

    headers = {
        "PT": (
            f"PROPOSTA TÉCNICA E COMERCIAL — SCIENCE 351 ({company_name})",
            "1. ABORDAGEM COMERCIAL",
            "2. RESUMO EXECUTIVO CIENTÍFICO",
            "3. FORMULAÇÕES PROPOSTAS",
            "4. ENSAIOS LABORATORIAIS SUGERIDOS",
            "5. PERGUNTAS DE DESCOBERTA TÉCNICA",
            "6. REGIME DE AVENÇA I&D",
            "7. ENQUADRAMENTO FISCAL",
            "8. CONFORMIDADE LEGAL & OPT-OUT",
        ),
        "ES": (
            f"PROPUESTA TÉCNICA Y COMERCIAL — SCIENCE 351 ({company_name})",
            "1. ENFOQUE COMERCIAL",
            "2. RESUMEN EJECUTIVO CIENTÍFICO",
            "3. FORMULACIONES PROPUESTAS",
            "4. ENSAYOS DE LABORATORIO SUGERIDOS",
            "5. PREGUNTAS DE DESCUBRIMIENTO TÉCNICO",
            "6. MODELO DE CUOTA MENSUAL DE I+D",
            "7. MARCO FISCAL",
            "8. CUMPLIMIENTO LEGAL Y OPT-OUT",
        ),
        "EN": (
            f"TECHNICAL & COMMERCIAL PROPOSAL — SCIENCE 351 ({company_name})",
            "1. COMMERCIAL APPROACH",
            "2. SCIENTIFIC EXECUTIVE SUMMARY",
            "3. PROPOSED FORMULATIONS",
            "4. SUGGESTED LABORATORY TESTS",
            "5. TECHNICAL DISCOVERY QUESTIONS",
            "6. R&D RETAINER STRUCTURE",
            "7. TAX INCENTIVE FRAMEWORK",
            "8. LEGAL COMPLIANCE & OPT-OUT",
        ),
    }[lang]

    lines = [
        headers[0],
        "=" * len(headers[0]),
        "",
        headers[1],
        sections["commercial_outreach_narrative"],
        "",
        headers[2],
        sections["executive_summary"],
        "",
        headers[3],
    ]
    for idx, f in enumerate(sections["proposed_formulations"], 1):
        comps = f" [{', '.join(f['compounds'])}]" if f.get("compounds") else ""
        lines.append(f"  {idx}. {f.get('title', '')}{comps}: {f.get('summary', '')}")
    if not sections["proposed_formulations"]:
        lines.append("  - " + ("A definir após validação de amostras em bancada." if lang == "PT" else "A definir tras validación de muestras en laboratorio." if lang == "ES" else "To be finalized after baseline sample validation."))

    lines.extend(["", headers[4]])
    for t in sections["suggested_lab_tests"]:
        lines.append(f"  - {t.get('standard', '')} ({t.get('name', '')}): {t.get('objective', '')}")
    if not sections["suggested_lab_tests"]:
        lines.append("  - " + ("Plano ASTM/ISO ajustado ao substrato industrial." if lang == "PT" else "Plan ASTM/ISO adaptado al sustrato industrial." if lang == "ES" else "ASTM/ISO test plan tailored to the industrial substrate."))

    lines.extend(["", headers[5]])
    for q in sections["discovery_questions"]:
        lines.append(f"  - {q}")

    lines.extend([
        "",
        headers[6],
        sections["retainer_summary"],
        "",
        headers[7],
        fiscal_text,
        "",
        headers[8],
        f"{compliance_loc['legal_basis']}",
        compliance_loc["opt_out_notice"],
        "",
        ip_fto_header,
        *ip_fto_lines,
        fto_disclaimer,
    ])

    document_text = "\n".join(lines)
    if first_contact_no_price:
        document_text = _strip_monetary_mentions(document_text, lang)

    return {
        "proposal_language": lang,
        "proposal_language_label": LANGUAGE_LABELS[lang],
        "translation_mode": translation_mode,
        "first_contact_no_price": first_contact_no_price,
        "commercial_outreach_narrative": sections["commercial_outreach_narrative"],
        "executive_summary": sections["executive_summary"],
        "proposed_formulations": sections["proposed_formulations"],
        "suggested_lab_tests": sections["suggested_lab_tests"],
        "discovery_questions": sections["discovery_questions"],
        "retainer_summary": sections["retainer_summary"],
        "fiscal_framework_text": fiscal_text,
        "legal_compliance_localized": compliance_loc,
        "ip_fto_safeguard": {
            "disclaimer": fto_disclaimer,
            "patent_fto_assessment": patent_fto,
        },
        "proposal_document_text": document_text,
    }
