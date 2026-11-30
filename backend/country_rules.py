"""
Regras multi-país (Portugal PT, Espanha ES & Suíça CH) para a plataforma Science 351:
1. Normalização de país (`PT` / `ES` / `CH`, padrão `PT`)
2. Enquadramento fiscal rigoroso por país:
   - PT: SIFIDE II (até 82,5% ANI)
   - ES: Art. 35 LIS (sem alegar acreditação local em ES)
   - CH: Rigor Art. 25a STAF (NUNCA alegar super-dedução cantonal para I&D executado em PT;
     foco em eficiência de custo lab PT vs CH, conformidade UE PPWR/REACH/ESPR e projetos bilaterais Innosuisse + ANI / Eurostars)
3. Conformidade legal B2B:
   - PT: RGPD Art. 6.1.f / Lei 41/2004
   - ES: RGPD / LOPDGDD / LSSI-CE
   - CH: UWG Art. 3(1)(o) & revFADP (cold email em massa BLOQUEADO; 1.º contacto via LinkedIn / Telefone / Abordagem Executiva 1-a-1)
4. Regime de Avença Mensal de I&D (160 créditos/mês, base 10.000 €/mês PT, 3 ou 6 meses, Índice Big Mac e 1.º Contacto sem Preço)
"""
from __future__ import annotations

import os
from typing import Any, Dict, Optional

BASE_MONTHLY_RETAINER_EUR_PT = 10000.0
BASE_MONTHLY_CREDITS = 160
DEFAULT_EUR_TO_CHF_RATE = 0.94

# Tabela de configuração de incentivos fiscais I&D por código ISO-2 de país
TAX_INCENTIVE_RULES: Dict[str, Dict[str, Any]] = {
    "PT": {
        "country": "PT",
        "country_name": "Portugal",
        "label": "SIFIDE II (até 82,5% ANI)",
        "rate": 0.825,
        "has_local_accreditation": True,
    },
    "ES": {
        "country": "ES",
        "country_name": "Espanha",
        "label": "Deducciones I+D+i — Art. 35 LIS (25%–42%)",
        "rate": 0.335,
        "has_local_accreditation": False,
    },
    "FR": {
        "country": "FR",
        "country_name": "França",
        "label": "Crédit d'Impôt Recherche — CIR (30%)",
        "rate": 0.30,
        "has_local_accreditation": False,
    },
    "DE": {
        "country": "DE",
        "country_name": "Alemanha",
        "label": "Forschungszulage — FZulG (25%)",
        "rate": 0.25,
        "has_local_accreditation": False,
    },
    "NL": {
        "country": "NL",
        "country_name": "Países Baixos",
        "label": "WBSO R&D Credit (32%)",
        "rate": 0.32,
        "has_local_accreditation": False,
    },
    "IT": {
        "country": "IT",
        "country_name": "Itália",
        "label": "Credito d'Imposta R&S (20%)",
        "rate": 0.20,
        "has_local_accreditation": False,
    },
    "US": {
        "country": "US",
        "country_name": "Estados Unidos",
        "label": "Federal R&D Credit — IRC Sec. 41 (20%)",
        "rate": 0.20,
        "has_local_accreditation": False,
    },
    "BR": {
        "country": "BR",
        "country_name": "Brasil",
        "label": "Lei do Bem — Lei 11.196/05 (20,4%)",
        "rate": 0.204,
        "has_local_accreditation": False,
    },
    "CH": {
        "country": "CH",
        "country_name": "Suíça",
        "label": "Enquadramento Bilateral CH (Innosuisse + ANI / Eurostars · Sem dedução Art. 25a STAF em I&D executado em PT)",
        "rate": 0.0,
        "has_local_accreditation": False,
    },
    "SG": {
        "country": "SG",
        "country_name": "Singapura",
        "label": "Enterprise Innovation Scheme — EIS (25%)",
        "rate": 0.25,
        "has_local_accreditation": False,
    },
    "BE": {
        "country": "BE",
        "country_name": "Bélgica",
        "label": "R&D Tax Credit / Innovation Income Deduction (20,5%)",
        "rate": 0.205,
        "has_local_accreditation": False,
    },
    "LU": {
        "country": "LU",
        "country_name": "Luxemburgo",
        "label": "IP Box & R&D Investment Tax Credit (18%)",
        "rate": 0.18,
        "has_local_accreditation": False,
    },
    "DK": {
        "country": "DK",
        "country_name": "Dinamarca",
        "label": "Ligningsloven § 8 B — R&D Super-Deduction (22%)",
        "rate": 0.22,
        "has_local_accreditation": False,
    },
    "AE": {
        "country": "AE",
        "country_name": "Emirados Árabes Unidos",
        "label": "UAE Corporate Tax R&D Incentive (15%)",
        "rate": 0.15,
        "has_local_accreditation": False,
    },
    "SA": {
        "country": "SA",
        "country_name": "Arábia Saudita",
        "label": "RDIA / ZATCA R&D Tax & Grant Incentive (15%)",
        "rate": 0.15,
        "has_local_accreditation": False,
    },
    "TW": {
        "country": "TW",
        "country_name": "Taiwan",
        "label": "Statute for Industrial Innovation — Art. 10 (15%)",
        "rate": 0.15,
        "has_local_accreditation": False,
    },
    "JP": {
        "country": "JP",
        "country_name": "Japão",
        "label": "R&D Tax Credit — Special Taxation Measures Act (14%)",
        "rate": 0.14,
        "has_local_accreditation": False,
    },
    "UK": {
        "country": "UK",
        "country_name": "Reino Unido",
        "label": "RDEC / Merged R&D Expenditure Credit (20%)",
        "rate": 0.20,
        "has_local_accreditation": False,
    },
}

DEFAULT_TAX_INCENTIVE_RULE: Dict[str, Any] = {
    "country": "GLOBAL",
    "country_name": "Internacional",
    "label": "Incentivos Fiscais I&D Locais (estimativa conservadora 20%)",
    "rate": 0.20,
    "has_local_accreditation": False,
}

_COUNTRY_ALIASES: Dict[str, str] = {
    "PT": "PT", "PRT": "PT", "PORTUGAL": "PT",
    "ES": "ES", "ESP": "ES", "ESPAÑA": "ES", "ESPANHA": "ES", "SPAIN": "ES",
    "FR": "FR", "FRA": "FR", "FRANCE": "FR", "FRANÇA": "FR",
    "DE": "DE", "DEU": "DE", "GERMANY": "DE", "ALEMANHA": "DE",
    "NL": "NL", "NLD": "NL", "NETHERLANDS": "NL", "PAÍSES BAIXOS": "NL", "HOLANDA": "NL",
    "IT": "IT", "ITA": "IT", "ITALY": "IT", "ITÁLIA": "IT",
    "US": "US", "USA": "US", "UNITED STATES": "US", "ESTADOS UNIDOS": "US",
    "BR": "BR", "BRA": "BR", "BRAZIL": "BR", "BRASIL": "BR",
    "CH": "CH", "CHE": "CH", "SWITZERLAND": "CH", "SUÍÇA": "CH", "SUICA": "CH", "SCHWEIZ": "CH", "SUISSE": "CH", "SVIZZERA": "CH",
    "SG": "SG", "SGP": "SG", "SINGAPORE": "SG", "SINGAPURA": "SG",
    "BE": "BE", "BEL": "BE", "BELGIUM": "BE", "BÉLGICA": "BE",
    "LU": "LU", "LUX": "LU", "LUXEMBOURG": "LU", "LUXEMBURGO": "LU",
    "DK": "DK", "DNK": "DK", "DENMARK": "DK", "DINAMARCA": "DK",
    "AE": "AE", "ARE": "AE", "UAE": "AE",
    "SA": "SA", "SAU": "SA", "SAUDI ARABIA": "SA",
    "TW": "TW", "TWN": "TW", "TAIWAN": "TW",
    "JP": "JP", "JPN": "JP", "JAPAN": "JP", "JAPÃO": "JP",
    "UK": "UK", "GB": "UK", "GBR": "UK", "UNITED KINGDOM": "UK", "REINO UNIDO": "UK",
}


def normalize_iso_country_code(country: Optional[str]) -> str:
    """Normaliza um código/nome de país para ISO-2 (preservando códigos multi-país; vazio -> 'PT')."""
    raw = (country or "").strip().upper()
    if not raw:
        return "PT"
    if raw in _COUNTRY_ALIASES:
        return _COUNTRY_ALIASES[raw]
    if len(raw) == 2 and raw.isalpha():
        return raw
    return "PT"


def get_tax_incentive_rule(country: Optional[str]) -> Dict[str, Any]:
    """Devolve a regra de incentivo fiscal I&D configurada para o código ISO-2 do país."""
    code = normalize_iso_country_code(country)
    rule = TAX_INCENTIVE_RULES.get(code)
    if rule:
        return dict(rule)
    fallback = dict(DEFAULT_TAX_INCENTIVE_RULE)
    fallback["country"] = code
    return fallback


def get_eprivacy_channel_rules(country: Optional[str]) -> Dict[str, Any]:
    """
    Devolve as regras RGPD / ePrivacy / UWG de canais comerciais B2B permitidos por país,
    sinalizando explicitamente países onde cold email B2B é bloqueado (ex: CH, DE, DK, AT).
    """
    code = normalize_iso_country_code(country)
    if code == "CH":
        return {
            "country": "CH",
            "cold_email_allowed": False,
            "automated_bulk_email_blocked": True,
            "opt_in_required": True,
            "opt_out_required": True,
            "sender_identification_required": True,
            "channel_status": "BLOQUEADO Cold Email em Massa (UWG Art. 3(1)(o) · Opt-in obrigatório)",
            "recommended_channel": "LinkedIn / Telefone / Abordagem Executiva 1-a-1",
            "first_contact_channel": "LinkedIn / Telefone / Abordagem Executiva 1-a-1",
            "allowed_channels": [
                "LinkedIn / Abordagem Executiva 1-a-1",
                "Telefone B2B (identificação completa do remetente)",
                "Introdução via Clúster / Feira Industrial ou Email após Opt-in explícito",
            ],
            "legal_framework": "UWG Art. 3(1)(o) + revFADP (Suíça) — Opt-in prévio obrigatório para comunicação eletrónica em massa",
            "warning": (
                "Envio automatizado de cold emails em massa bloqueado na Suíça (UWG Art. 3(1)(o) & revFADP) sem opt-in prévio. "
                "Canal de 1.º contacto: LinkedIn / Telefone / Abordagem Executiva 1-a-1 com identificação completa do remetente e opt-out explícito."
            ),
        }
    if code in ("DE", "DK", "AT"):
        law = (
            "UWG § 7 (Alemanha) — Opt-in prévio obrigatório"
            if code == "DE"
            else "Markedsføringsloven § 10 (Dinamarca) — Opt-in prévio obrigatório"
            if code == "DK"
            else "TKG § 174 (Áustria) — Opt-in prévio obrigatório"
        )
        return {
            "country": code,
            "cold_email_allowed": False,
            "channel_status": "BLOQUEADO Cold Email (Opt-in obrigatório)",
            "recommended_channel": "LinkedIn B2B / Introdução via Clúster / Telefone B2B",
            "allowed_channels": [
                "LinkedIn InMail / Mensagem Direta B2B",
                "Introdução via Clúster ou Feira Industrial",
                "Correio Postal Corporativo / Telefone B2B (interesse presumido)",
            ],
            "legal_framework": f"RGPD + ePrivacy · {law}",
            "warning": f"Cold email B2B bloqueado em {code} sem consentimento prévio explícito.",
        }
    if code == "ES":
        return {
            "country": "ES",
            "cold_email_allowed": True,
            "channel_status": "Email B2B Permitido (com Opt-out)",
            "recommended_channel": "Email Corporativo B2B + LinkedIn",
            "allowed_channels": ["Email Corporativo B2B (com opt-out LSSI-CE)", "LinkedIn B2B", "Telefone B2B"],
            "legal_framework": "RGPD Art. 6.1.f + LOPDGDD + Art. 21.2 LSSI-CE",
            "warning": "",
        }
    if code == "PT":
        return {
            "country": "PT",
            "cold_email_allowed": True,
            "channel_status": "Email B2B Permitido (com Opt-out)",
            "recommended_channel": "Email Corporativo B2B + LinkedIn",
            "allowed_channels": ["Email Corporativo B2B (com opt-out Lei 41/2004)", "LinkedIn B2B", "Telefone B2B"],
            "legal_framework": "RGPD Art. 6.1.f + Lei n.º 41/2004",
            "warning": "",
        }
    if code == "UK":
        return {
            "country": "UK",
            "cold_email_allowed": True,
            "channel_status": "Corporate Email B2B Permitido (PECR + Opt-out)",
            "recommended_channel": "Corporate Email B2B + LinkedIn",
            "allowed_channels": ["Corporate Subscriber Email (PECR Opt-out)", "LinkedIn B2B", "Telephone B2B (CTPS check)"],
            "legal_framework": "UK GDPR Art. 6.1.f + PECR (Corporate Subscribers)",
            "warning": "",
        }
    if code in ("FR", "NL", "BE", "IT"):
        return {
            "country": code,
            "cold_email_allowed": True,
            "channel_status": "Email B2B Profissional Permitido (com Opt-out)",
            "recommended_channel": "Email Profissional B2B (função técnica) + LinkedIn",
            "allowed_channels": ["Email Profissional B2B relacionado com a função + Opt-out", "LinkedIn B2B"],
            "legal_framework": f"RGPD Art. 6.1.f + Diretiva ePrivacy ({code} B2B soft opt-out)",
            "warning": "",
        }
    return {
        "country": code,
        "cold_email_allowed": True,
        "channel_status": "Email B2B Permitido (com Opt-out)",
        "recommended_channel": "Email Corporativo B2B + LinkedIn",
        "allowed_channels": ["Email Corporativo B2B com Opt-out", "LinkedIn B2B"],
        "legal_framework": f"RGPD / Regulação B2B aplicável ({code})",
        "warning": "",
    }

ES_LIS_FISCAL_TEXT = (
    "Como entidade de I&D sediada na União Europeia (Portugal), os projetos contratados à Science 351 "
    "são elegíveis para as Deducciones Fiscales por I+D+i previstas no Art. 35 de la Ley del Impuesto "
    "sobre Sociedades (LIS) em Espanha, sendo os nossos Relatórios Técnico-Científicos estruturados para "
    "suportar a respetiva certificação técnica (ENAC / Informe Motivado Vinculante), sujeito a validação "
    "fiscal do cliente."
)

PT_SIFIDE_FISCAL_TEXT = (
    "Crédito fiscal de até 82,5% em IRC via SIFIDE II (projetos elegíveis através da acreditação oficial ANI "
    "detida pela Science 351 em Portugal)."
)

CH_BILATERAL_FISCAL_TEXT = (
    "Enquadramento Financeiro & Bilateral Suíça–Portugal: A super-dedução cantonal suíça de I&D "
    "(Art. 25a STAF / RFFA) aplica-se exclusivamente a I&D executado em território suíço e NÃO se aplica "
    "a atividades laboratoriais executadas em Portugal. O retorno económico para clientes suíços resulta "
    "da eficiência de custo laboratorial em Portugal face aos custos internos na Suíça, da conformidade "
    "regulatória garantida para exportação para a UE (PPWR, REACH, ESPR) e da elegibilidade para projetos "
    "colaborativos bilaterais Innosuisse + ANI / Eurostars / Eureka (sujeito a enquadramento de consórcio)."
)

PT_OPT_OUT_NOTICE = (
    "Informação RGPD / Lei 41/2004: Este contacto comercial B2B é realizado ao abrigo do Interesse Legítimo "
    "(Art. 6.1.f do RGPD) para apresentação de soluções de I&D relevantes para a sua atividade industrial. "
    "Pode exercer o seu direito de oposição (opt-out) a qualquer momento respondendo com 'REMOVER' ou "
    "escrevendo para privacidade@science351.pt."
)

ES_OPT_OUT_NOTICE = (
    "Información RGPD / LOPDGDD / LSSI-CE: Esta comunicación B2B se realiza bajo la base del Interés Legítimo "
    "(Art. 6.1.f RGPD, LOPDGDD y Art. 21.2 LSSI-CE) para presentar soluciones de I+D+i aplicables a su actividad "
    "industrial. Puede oponerse (opt-out) en cualquier momento respondiendo con 'BAJA' o escribiendo a "
    "privacidade@science351.pt."
)

CH_OPT_OUT_NOTICE = (
    "Conformidade Legal Suíça (UWG Art. 3(1)(o) & revFADP): O envio automatizado de cold emails em massa "
    "sem opt-in prévio é estritamente proibido na Suíça. O 1.º contacto decorre exclusivamente via "
    "LinkedIn / Telefone / Abordagem Executiva 1-a-1 por Science 351 (Science 351 — Investigação e "
    "Desenvolvimento, Lda., Portugal · www.science351.pt · privacidade@science351.pt), com identificação "
    "completa do remetente. Pode exercer o seu direito de oposição (opt-out) a qualquer momento sem custos "
    "respondendo com 'UNSUBSCRIBE' / 'REMOVER' ou escrevendo para privacidade@science351.pt."
)


def normalize_country(country: Optional[str]) -> str:
    """Normaliza qualquer representação de país operacional para 'PT', 'ES' ou 'CH' (padrão 'PT')."""
    raw = (country or "").strip().upper()
    if raw in ("ES", "ESP", "ESPAÑA", "ESPANHA", "SPAIN"):
        return "ES"
    if raw in ("CH", "CHE", "SUÍÇA", "SUICA", "SWITZERLAND", "SCHWEIZ", "SUISSE", "SVIZZERA"):
        return "CH"
    return "PT"


def get_eur_to_chf_rate() -> float:
    """Devolve a taxa indicativa EUR -> CHF configurável via ambiente (padrão 0.94)."""
    raw = os.environ.get("EUR_TO_CHF_RATE", str(DEFAULT_EUR_TO_CHF_RATE)).strip()
    try:
        val = float(raw)
        return round(val, 4) if 0.5 <= val <= 1.5 else DEFAULT_EUR_TO_CHF_RATE
    except (TypeError, ValueError):
        return DEFAULT_EUR_TO_CHF_RATE


def get_big_mac_multiplier(country: Optional[str], override: Optional[float] = None) -> float:
    """Devolve o multiplicador configurável do Índice Big Mac para o país ('PT', 'ES' ou 'CH')."""
    if override is not None:
        try:
            val = float(override)
            if 0.5 <= val <= 3.0:
                return round(val, 4)
        except (TypeError, ValueError):
            pass

    code = normalize_country(country)
    if code == "ES":
        env_val = os.environ.get("BIG_MAC_MULTIPLIER_ES", "1.12").strip()
        default = 1.12
    elif code == "CH":
        env_val = os.environ.get("BIG_MAC_MULTIPLIER_CH", "1.55").strip()
        default = 1.55
    else:
        env_val = os.environ.get("BIG_MAC_MULTIPLIER_PT", "1.00").strip()
        default = 1.00
    try:
        parsed = float(env_val)
        return round(parsed, 4) if 0.5 <= parsed <= 3.0 else default
    except (TypeError, ValueError):
        return default


def get_fiscal_framework(country: Optional[str]) -> Dict[str, Any]:
    """Devolve o enquadramento fiscal rigoroso por país (sem alegar acreditação ES nem STAF Art. 25a para I&D em PT)."""
    code = normalize_country(country)
    if code == "ES":
        return {
            "country": "ES",
            "program_name": "Deducciones Fiscales I+D+i (Art. 35 LIS)",
            "rate": 0.0,
            "rate_label": "Art. 35 LIS (sujeito a validação fiscal)",
            "has_local_accreditation": False,
            "summary": ES_LIS_FISCAL_TEXT,
            "certification_support": "ENAC / Informe Motivado Vinculante",
        }
    if code == "CH":
        return {
            "country": "CH",
            "program_name": "Enquadramento Bilateral CH (Innosuisse + ANI / Eurostars)",
            "rate": 0.0,
            "rate_label": "Sem dedução Art. 25a STAF (I&D executado em PT) · Eficiência de Custo & Innosuisse/Eurostars",
            "has_local_accreditation": False,
            "staf_art_25a_eligible": False,
            "summary": CH_BILATERAL_FISCAL_TEXT,
            "certification_support": "Projetos Bilaterais Innosuisse + ANI / Eurostars / Eureka & Conformidade UE (PPWR, REACH, ESPR)",
        }
    return {
        "country": "PT",
        "program_name": "SIFIDE II",
        "rate": 0.825,
        "rate_label": "82.5%",
        "has_local_accreditation": True,
        "summary": PT_SIFIDE_FISCAL_TEXT,
        "certification_support": "Acreditação Oficial ANI (Science 351)",
    }


def get_legal_compliance(country: Optional[str], contact_email: str = "") -> Dict[str, Any]:
    """Valida contacto B2B corporativo e devolve enquadramento legal (RGPD/LSSI-CE/UWG Art. 3(1)(o) & revFADP)."""
    code = normalize_country(country)
    em = (contact_email or "").strip().lower()
    generic_domains = {
        "gmail.com", "hotmail.com", "hotmail.pt", "outlook.com", "outlook.pt",
        "yahoo.com", "sapo.pt", "live.com", "icloud.com",
    }
    email_dom = em.split("@")[-1] if "@" in em else ""
    is_corporate_b2b = bool(email_dom and email_dom not in generic_domains)

    if code == "CH":
        return {
            "country": "CH",
            "framework": "UWG Art. 3(1)(o) / revFADP (Suíça)",
            "legal_basis": (
                "Proibição de envio eletrónico em massa sem opt-in prévio (UWG Art. 3(1)(o) · revFADP) — "
                "1.º contacto via LinkedIn / Telefone / Abordagem Executiva 1-a-1 com identificação completa do remetente e opt-out explícito"
            ),
            "cold_email_allowed": False,
            "automated_bulk_email_blocked": True,
            "first_contact_channel": "LinkedIn / Telefone / Abordagem Executiva 1-a-1",
            "recommended_channel": "LinkedIn / Telefone / Abordagem Executiva 1-a-1",
            "b2b_corporate_validated": is_corporate_b2b,
            "sender_identification_required": True,
            "opt_in_required": True,
            "opt_out_required": True,
            "opt_out_notice": CH_OPT_OUT_NOTICE,
            "warning": (
                "Cold email automatizado em massa bloqueado na Suíça (UWG Art. 3(1)(o) & revFADP). "
                "Utilizar LinkedIn / Telefone / Abordagem Executiva 1-a-1 com identificação completa do remetente e opt-out explícito."
            ),
        }
    if code == "ES":
        return {
            "country": "ES",
            "framework": "RGPD / LOPDGDD / LSSI-CE",
            "legal_basis": "Interesse Legítimo B2B (Art. 6.1.f RGPD · LOPDGDD · Art. 21.2 LSSI-CE)",
            "cold_email_allowed": True,
            "first_contact_channel": "Email Corporativo B2B + LinkedIn",
            "recommended_channel": "Email Corporativo B2B + LinkedIn",
            "b2b_corporate_validated": is_corporate_b2b,
            "opt_out_required": True,
            "opt_out_notice": ES_OPT_OUT_NOTICE,
        }
    return {
        "country": "PT",
        "framework": "RGPD / Lei n.º 41/2004",
        "legal_basis": "Interesse Legítimo B2B (Art. 6.1.f RGPD · Lei n.º 41/2004)",
        "cold_email_allowed": True,
        "first_contact_channel": "Email Corporativo B2B + LinkedIn",
        "recommended_channel": "Email Corporativo B2B + LinkedIn",
        "b2b_corporate_validated": is_corporate_b2b,
        "opt_out_required": True,
        "opt_out_notice": PT_OPT_OUT_NOTICE,
    }


def get_legal_compliance_framework(country: Optional[str], contact_email: str = "") -> Dict[str, Any]:
    """Alias canónico de `get_legal_compliance` para auditoria multi-país (incluindo UWG Art. 3(1)(o) & revFADP em CH)."""
    return get_legal_compliance(country, contact_email=contact_email)


def calculate_retainer_cpq(
    *,
    country: Optional[str],
    bench_hours: float,
    technician_hours: float,
    consumables_cost: float,
    duration_months: int = 3,
    margin_discount: float = 0.0,
    big_mac_multiplier: Optional[float] = None,
    first_contact_no_price: bool = True,
    company_name: str = "",
    contact_email: str = "",
) -> Dict[str, Any]:
    """
    Calcula o regime de Avença Mensal de I&D (160 créditos/mês; base 10.000 €/mês PT),
    aplicando o multiplicador do Índice Big Mac por país (PT 1.00x, ES 1.12x, CH 1.55x),
    enquadramento fiscal rigoroso, conformidade legal (RGPD/LSSI-CE/UWG Art. 3(1)(o) & revFADP)
    e modo '1.º Contacto sem Preço'.
    """
    code = normalize_country(country)
    months = 6 if int(duration_months or 3) >= 6 else 3
    duration_label = "6 meses" if months == 6 else "3 meses (renovável 3+3)"
    bmac = get_big_mac_multiplier(code, override=big_mac_multiplier)

    monthly_base_eur = BASE_MONTHLY_RETAINER_EUR_PT * bmac
    monthly_retainer_eur = round(monthly_base_eur * (1.0 - (float(margin_discount or 0.0) / 100.0)), 2)
    total_contract_price = round(monthly_retainer_eur * months, 2)

    eur_to_chf = get_eur_to_chf_rate() if code == "CH" else None
    monthly_retainer_chf = round(monthly_retainer_eur * eur_to_chf, 2) if eur_to_chf else None
    total_contract_price_chf = round(total_contract_price * eur_to_chf, 2) if eur_to_chf else None

    # Consumo de créditos (160 créditos/mês):
    # - Investigador Sénior: 1.0 crédito/h
    # - Técnico Laboratorial: 0.6 créditos/h
    # - Ensaios / Consumíveis: 1 crédito por cada 250 €
    credits_bench = round(float(bench_hours or 0.0) * 1.0, 1)
    credits_tech = round(float(technician_hours or 0.0) * 0.6, 1)
    credits_consumables = round(float(consumables_cost or 0.0) / 250.0, 1)
    credits_used_total = round(credits_bench + credits_tech + credits_consumables, 1)
    total_credits_capacity = BASE_MONTHLY_CREDITS * months
    credits_utilization_pct = round(min(999.0, (credits_used_total / total_credits_capacity) * 100.0), 1) if total_credits_capacity else 0.0

    fiscal = get_fiscal_framework(code)
    if code == "PT":
        tax_credit = round(total_contract_price * 0.825, 2)
        net_cost_for_client = round(total_contract_price - tax_credit, 2)
    else:
        # Em ES (Art. 35 LIS variável) e CH (sem dedução Art. 25a STAF para I&D executado em PT), não abater crédito falso
        tax_credit = 0.0
        net_cost_for_client = total_contract_price

    compliance = get_legal_compliance(code, contact_email=contact_email)

    if first_contact_no_price:
        client_export_summary = (
            f"Proposta Técnica de Avença I&D Science 351 ({company_name or 'Cliente'}) — "
            f"Regime de {BASE_MONTHLY_CREDITS} créditos/mês com duração de {duration_label} "
            f"(alocação estimada: {credits_used_total}/{total_credits_capacity} créditos para ensaios e formulação). "
            f"[1.º Contacto sem Preço ativo: valores financeiros omitidos para envio comercial inicial]. "
            f"Enquadramento Fiscal: {fiscal['summary']} "
            f"{compliance['opt_out_notice']}"
        )
    else:
        price_line = (
            f"Avença Mensal: €{monthly_retainer_eur:,.2f}/mês | Total ({duration_label}): €{total_contract_price:,.2f} + IVA"
        )
        if code == "CH" and monthly_retainer_chf is not None and total_contract_price_chf is not None:
            price_line += (
                f" (equiv. indicativa: ~CHF {monthly_retainer_chf:,.2f}/mês | "
                f"Total ~CHF {total_contract_price_chf:,.2f})"
            )
        elif code == "PT":
            price_line += f" | Crédito Fiscal SIFIDE II (82,5%): -€{tax_credit:,.2f} | Custo Líquido Estimado: €{net_cost_for_client:,.2f}"
        client_export_summary = (
            f"Proposta Técnica & Comercial Science 351 ({company_name or 'Cliente'}) — "
            f"Avença {BASE_MONTHLY_CREDITS} créditos/mês ({duration_label}, Índice Big Mac {code}: {bmac:.2f}x). "
            f"{price_line}. "
            f"Enquadramento Fiscal: {fiscal['summary']} "
            f"{compliance['opt_out_notice']}"
        )

    result: Dict[str, Any] = {
        "country": code,
        "pricing_model": "Avença Mensal I&D (160 créditos/mês)",
        "duration_months": months,
        "duration_label": duration_label,
        "monthly_credits_capacity": BASE_MONTHLY_CREDITS,
        "total_credits_capacity": total_credits_capacity,
        "credits_used_total": credits_used_total,
        "credits_breakdown": {
            "bench_credits": credits_bench,
            "technician_credits": credits_tech,
            "consumables_credits": credits_consumables,
        },
        "credits_utilization_pct": credits_utilization_pct,
        "base_monthly_eur_pt": BASE_MONTHLY_RETAINER_EUR_PT,
        "big_mac_multiplier": bmac,
        "monthly_retainer_eur": monthly_retainer_eur,
        "total_proposal_price": total_contract_price,
        "first_contact_no_price": bool(first_contact_no_price),
        "price_visible_to_client": not bool(first_contact_no_price),
        "sifide_rate": fiscal["rate_label"],
        "sifide_tax_credit": tax_credit,
        "net_cost_for_client": net_cost_for_client,
        "fiscal_framework": fiscal,
        "legal_compliance": compliance,
        "eprivacy_channel_rules": get_eprivacy_channel_rules(code),
        "client_export_summary": client_export_summary,
    }
    if code == "CH":
        result["eur_to_chf_rate"] = eur_to_chf
        result["monthly_retainer_chf"] = monthly_retainer_chf
        result["total_proposal_price_chf"] = total_contract_price_chf
    return result
