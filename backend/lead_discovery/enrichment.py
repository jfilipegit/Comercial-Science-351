"""
Motor Waterfall de Descoberta & Enriquecimento de Decisores (estilo Clay) para Portugal.

Orquestra múltiplas fontes públicas em cascata e paralelo para identificar o decisor
técnico/industrial ideal (I&D, Formulação, Qualidade, Operações, Direção Geral), validar o
domínio e registos MX da empresa, extrair/inferir emails corporativos e guardar toda a
trilha de auditoria sem nunca inventar nomes fictícios.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
import os
import re
import time
import unicodedata
from typing import Any, Dict, List, Optional, Tuple
import urllib.parse
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup
import requests

from db_core import get_db_connection

DB_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "science351_leads.db"))

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

AGGREGATOR_DOMAINS = {
    "linkedin.com", "facebook.com", "instagram.com", "twitter.com", "x.com",
    "youtube.com", "wikipedia.org", "wikidata.org", "racius.com", "einforma.pt",
    "portugalio.com", "iberinform.pt", "infonif.pt", "dnb.com", "bloomberg.com",
    "zoominfo.com", "crunchbase.com", "glassdoor.com", "indeed.com", "net-empregos.com",
    "sapo.pt", "expresso.pt", "eco.sapo.pt", "jornaldenegocios.pt", "publico.pt",
    "reddit.com", "tiktok.com", "pinterest.com", "duckduckgo.com", "google.com",
}

GENERIC_EMAIL_PREFIXES = {
    "geral", "info", "contacto", "contactos", "contact", "office", "admin", "administracao",
    "comercial", "sales", "vendas", "marketing", "rh", "hr", "recrutamento", "careers",
    "suporte", "support", "help", "privacidade", "privacy", "rgpd", "gdpr", "dpo",
    "financeiro", "contabilidade", "faturacao", "compras", "noreply", "no-reply",
}

LEGAL_SUFFIXES_RE = re.compile(
    r"\b(s\.?a\.?|lda\.?|limitada|unipessoal|group|grupo|portugal|sgps|inc\.?|gmbh|b\.?v\.?|llc|ltd\.?)\b",
    re.IGNORECASE,
)

EMAIL_RE = re.compile(r"\b[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}\b")
PT_PHONE_RE = re.compile(r"(?:\+351[\s\-]?|\b)(?:2\d{2}|9[1236]\d)[\s\-]?\d{3}[\s\-]?\d{3}\b")
CH_PHONE_RE = re.compile(r"(?:\+41|0041)[\s\-\.]?(?:\(0\)\s*)?\d{2}[\s\-\.]?\d{3}[\s\-\.]?\d{2}[\s\-\.]?\d{2}\b")
ES_PHONE_RE = re.compile(r"(?:\+34|0034)[\s\-\.]?[6789]\d{2}[\s\-\.]?\d{3}[\s\-\.]?\d{3}\b")
LINKEDIN_IN_RE = re.compile(r"https?://(?:[a-z]{2,3}\.)?linkedin\.com/in/[a-zA-Z0-9\-_%]+/?", re.IGNORECASE)

TARGET_ROLE_WEIGHTS: List[Tuple[List[str], int, str]] = [
    (["r&d", "i&d", "i+d", "p&d", "f&e", "research", "forschung", "investigação", "investigacao", "investigación", "formulação", "formulacao", "formulation",
      "cso", "chief scientific", "diretor científico", "diretor cientifico", "head of science", "leiter entwicklung", "leiter f&e"], 97, "I&D / Ciência"),
    (["inovação", "inovacao", "innovación", "innovation", "cto", "technology", "materiais", "materials", "materiales", "polímer", "polymer", "químic", "quimic", "chemie", "packaging", "envases", "verpackung"], 93, "Inovação, Materiais & Packaging"),
    (["diretor técnico", "diretor tecnico", "director técnico", "director tecnico", "technical director", "directeur technique", "technischer leiter", "head of technical", "engenharia de produto", "product development", "diretor de produto", "head of product", "product manager", "gestor de produto"], 90, "Direção Técnica & Produto"),
    (["qualidade", "quality", "calidad", "qualität", "qualite", "regulament", "regulatory", "qa", "qc", "compliance", "sustentabilidade", "sustainability", "sostenibilidad", "nachhaltigkeit"], 86, "Qualidade & Regulamentação"),
    (["industrial", "operações", "operacoes", "operaciones", "operations", "produção", "producao", "producción", "produktion", "manufacturing", "plant director", "betriebsleiter", "produktionsleiter", "coo"], 82, "Operações Industriais"),
    (["ceo", "managing director", "geschäftsführer", "geschaeftsfuehrer", "geschäftsleitung", "verwaltungsrat", "inhaber", "direktor", "directeur général", "directeur general", "director general", "diretor geral", "diretor-geral", "administrador", "administração", "administracao", "founder", "fundador", "presidente", "general manager"], 78, "Direção Executiva"),
    (["investigador", "researcher", "scientist", "chemist", "engineer", "engenheiro", "ingeniero", "ingenieur"], 72, "Especialista I&D"),
]


_TABLES_INITIALIZED = False


def init_enrichment_tables(db_path: str = DB_PATH) -> None:
    global _TABLES_INITIALIZED
    if _TABLES_INITIALIZED and db_path == DB_PATH:
        return
    conn = get_db_connection(db_path)
    c = conn.cursor()
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS lead_decision_makers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lead_id INTEGER NOT NULL,
            full_name TEXT NOT NULL,
            role TEXT,
            department TEXT,
            fit_score INTEGER DEFAULT 50,
            email TEXT,
            email_status TEXT,
            phone TEXT,
            linkedin_url TEXT,
            source_name TEXT,
            source_url TEXT,
            evidence_snippet TEXT,
            is_primary INTEGER DEFAULT 0,
            created_at TEXT NOT NULL,
            UNIQUE(lead_id, full_name)
        )
        """
    )
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS lead_enrichment_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lead_id INTEGER NOT NULL,
            status TEXT NOT NULL,
            discovered_domain TEXT,
            mx_valid INTEGER DEFAULT 0,
            email_pattern TEXT,
            general_email TEXT,
            general_phone TEXT,
            company_linkedin TEXT,
            sources_trace_json TEXT,
            candidates_count INTEGER DEFAULT 0,
            executed_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    conn.close()
    if db_path == DB_PATH:
        _TABLES_INITIALIZED = True


def _clean_brand_query(company_name: str) -> str:
    """Remove sufixos legais, parênteses e sufixos geográficos para melhorar recall em ORCID/EuropePMC/Wikidata."""
    s = re.sub(r"\([^)]*\)", " ", company_name or "")
    s = re.sub(
        r"\b(s\.?a\.?u?\.?|s\.?l\.?u?\.?|lda\.?|limitada|unipessoal|ag|gmbh|sarl|sàrl|sagl|inc\.?|ltd\.?|llc|b\.?v\.?|co\.?|cie\.?|kg|klg|schweiz|switzerland|suisse|espana|españa|spain|portugal|international|holding|group|grupo)\b",
        " ",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(r"[,;/\-]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) >= 3 else (company_name or "").strip()


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def _core_company_tokens(company_name: str) -> List[str]:
    cleaned = LEGAL_SUFFIXES_RE.sub(" ", _strip_accents(company_name or "").lower())
    cleaned = re.sub(r"[^a-z0-9\s]", " ", cleaned)
    stop = {"de", "da", "do", "das", "dos", "e", "and", "the", "of", "for", "by", "in", "company"}
    generic_ind = {
        "industria", "industrial", "industriais", "sociedade", "fabrica", "fabricacao",
        "plasticos", "plastico", "embalagens", "embalagem", "textil", "texteis",
        "tintas", "resinas", "quimica", "quimicos", "calcado", "companhia", "empresa",
        "produtos", "solucoes", "solutions", "packaging", "innovation", "lab",
        "recuperados", "recuperacao", "comercio", "artigos", "termoplasticos", "cortica",
        "papeis", "papel", "international", "internacional", "portuguesa", "iberica",
    }
    raw_tokens = [t for t in cleaned.split() if len(t) >= 2 and t not in stop]
    brand_tokens = [t for t in raw_tokens if t not in generic_ind]
    return brand_tokens if brand_tokens else raw_tokens


def _company_matches_affiliation(company_name: str, affiliation: str) -> bool:
    if not company_name or not affiliation:
        return False
    comp_norm = _strip_accents(company_name).lower().strip()
    aff_norm = _strip_accents(affiliation).lower().strip()
    tokens = _core_company_tokens(company_name)
    if not tokens:
        return comp_norm in aff_norm

    # Para nomes curtos/siglas (ex.: ISQ, INEGI), exige correspondência de palavra inteira
    if len(tokens) == 1:
        tok = tokens[0]
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(tok)}(?![a-z0-9])", aff_norm))

    # Para nomes compostos (ex.: "Microplásticos Group" -> ["microplasticos"]), exige todos os tokens nucleares
    return all(re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", aff_norm) for t in tokens[:2])


def _extract_domain(url_or_domain: str) -> str:
    val = (url_or_domain or "").strip().lower()
    if not val:
        return ""
    if "://" not in val:
        val = "https://" + val
    try:
        host = urllib.parse.urlparse(val).netloc.lower()
        if host.startswith("www."):
            host = host[4:]
        return host.split(":")[0]
    except Exception:
        return ""


def _is_clean_corporate_domain(domain: str) -> bool:
    if not domain or "." not in domain:
        return False
    return not any(domain == agg or domain.endswith("." + agg) for agg in AGGREGATOR_DOMAINS)


PT_GEO_MARKERS = (
    "portugal", "+351", "lisboa", "porto", "aveiro", "braga", "coimbra", "setubal", "setúbal",
    "leiria", "guimaraes", "guimarães", "famalicao", "famalicão", "maia", "felgueiras",
    "estarreja", "sintra", "oeiras", "viana do castelo", "santa maria da feira", "torres novas",
    "torres vedras", "covilha", "covilhã", "viseu", "marinha grande", "valongo", "albergaria",
    "vizela", "anadia", "ovar", "agueda", "águeda", "oliveira de azemeis", "azeméis", "palmela", "sines",
    "campo maior", "trofa", "santo tirso", "barcelos", "pombal", "vagos", "lousada", "alcochete",
    "vale de cambra", "cascais", "seia", "ourem", "ourém", "cesar", "grijo", "grijó",
    "sao joao da madeira", "são joão da madeira", "vila nova de gaia", "gaia", "carregado",
    "benavente", "alcanena", "matosinhos", "sao mamede", "leca do balio", "povoa de lanhoso",
)

FOREIGN_MISMATCH_MARKERS = (
    "india", "bengaluru", "bangalore", "mumbai", "hyderabad", "new delhi", "noida", "pune",
    "virtual reality", "vr studio", "vr training", "gaming studio", "united states", "san francisco",
    "california", "texas", "shenzhen", "beijing", "shanghai",
)

ALLOWED_PT_OR_GLOBAL_TLDS = (".pt", ".com", ".eu", ".net", ".org")

FOREIGN_COUNTRY_TLDS = (
    ".in", ".cn", ".ru", ".tr", ".br", ".mx", ".ar", ".uk",
    ".pl", ".cz", ".es", ".fr", ".de", ".it", ".nl", ".be", ".us", ".ca", ".au", ".jp",
)

PT_OFFICIAL_LIST_MARKERS = (
    "seed list", "conta-alvo seed pt", "conta-alvo ecossistema pt", "prr", "portugal 2030",
    "pt2030", "compete 2030", "compete 2020", "apip", "apquimica", "apquímica",
    "pacto portugues para os plasticos", "bioshoes4all", "from fossil to forest",
    "bioeconomia azul", "smart waste portugal", "sifide", "ecossistema pt",
)

PT_PLANT_OR_HQ_MARKERS = (
    "fabrica em portugal", "unidade fabril em portugal", "unidade industrial em portugal",
    "sede em portugal", "manufacturing in portugal", "plant in portugal", "factory in portugal",
    "instalacoes em portugal", "produzido em portugal", "fabrica na maia", "fabrica em aveiro",
    "fabrica em sines", "zona industrial", "parque industrial", "sede social",
)

EXCLUDED_DM_ROLE_MARKERS = (
    "recursos humanos", "human resources", "talent acquisition", "recruiter", "recruitment",
    "people operations", "hr manager", "hr director", "head of hr", "chief people",
    "responsavel rh", "responsável rh", "grh", "gestao de recursos humanos",
    "ui/ux", "ux/ui", "ux designer", "ui designer", "product designer", "graphic designer",
    "frontend", "back-end", "backend", "full stack", "software engineer", "software developer",
    "devops", "it support", "social media", "copywriter",
    "operador", "operadora", "operator", "operario", "operário",
    "assistente administrativ", "assistente de loja", "assistente comercial",
    "assistente de direcao", "assistente de direção", "administrative assistant", "office assistant",
    "formador", "formadora",
    "tecnico de manutencao", "técnico de manutenção", "tecnica de manutencao", "técnica de manutenção",
    "maintenance technician", "manutencao industrial", "manutenção industrial",
    "rececionista", "recepcionista", "receptionist", "secretaria", "secretario", "secretário",
    "fiel de armazem", "fiel de armazém", "armazenista", "operador de armazem", "operador de armazém",
    "auxiliar", "servente", "motorista", "embalador", "embaladora", "limpeza", "vigilante", "portaria",
    "estagiario", "estagiário", "estagiaria", "estagiária", "trainee", "intern ",
    "administrativa", "executive assistant", "administrative assistance", "assistant manager",
    "international student", "student", "becario", "becaria", "practicas", "prácticas",
    "feira internacional", "feria internacional", "it operations", "informatica / redes",
    "sistemas operativos", "tecnico superior administracion", "técnico superior administración",
)

BLOCKED_EMAIL_DOMAINS = {
    "gmail.com", "googlemail.com", "hotmail.com", "hotmail.pt", "outlook.com", "outlook.pt",
    "live.com", "live.com.pt", "msn.com", "yahoo.com", "yahoo.pt", "icloud.com", "me.com",
    "sapo.pt", "clix.pt", "iol.pt", "netcabo.pt", "mail.pt", "proton.me", "protonmail.com",
    "gmx.com", "aol.com", "yandex.com", "zoho.com",
    "readymag.com", "wix.com", "wixpress.com", "squarespace.com", "webflow.com",
    "wordpress.com", "wordpress.org", "shopify.com", "sentry.io", "example.com",
}


def is_blocked_email_domain(email: str) -> bool:
    """Devolve True se o email pertencer a webmail genérico ou plataforma externa (gmail, readymag, wix, etc.)."""
    em = (email or "").strip().lower()
    if "@" not in em:
        return True
    dom = em.split("@")[-1].strip()
    if not dom or "." not in dom:
        return True
    return any(dom == bad or dom.endswith("." + bad) for bad in BLOCKED_EMAIL_DOMAINS)


def is_valid_corporate_email(email: str, company_domain: str = "") -> bool:
    """Valida se o email não é genérico/externo e, havendo domínio da empresa, pertence ao mesmo ou grupo."""
    em = (email or "").strip().lower()
    if not em or "@" not in em or is_blocked_email_domain(em):
        return False
    if any(em.endswith(ext) for ext in (".png", ".jpg", ".svg", ".webp", ".css", ".js", ".woff")):
        return False
    comp_dom = _extract_domain(company_domain)
    if not comp_dom:
        return True
    em_dom = em.split("@")[-1].strip()
    if em_dom == comp_dom or em_dom.endswith("." + comp_dom) or comp_dom.endswith("." + em_dom):
        return True
    tokens_norm = [t for t in re.split(r"[^a-z0-9]", comp_dom.split(".")[0].lower()) if len(t) >= 3]
    return bool(tokens_norm and any(t in em_dom for t in tokens_norm))


def _is_pt_local_subdomain(dom: str, raw_url: str = "") -> bool:
    d = (dom or "").lower().strip()
    u = (raw_url or "").lower().strip()
    if d.startswith(("pt.", "prt.", "portugal.")):
        return True
    if any(seg in u for seg in ("/pt/", "/pt-pt/", "/portugal/", "/portugal")):
        return True
    return False


def _has_explicit_pt_plant_or_presence(combo: str, dom: str = "", raw_url: str = "") -> bool:
    """Verifica se existe sinal industrial ou geográfico explícito em Portugal (NIF 5xx, código postal, +351, listas oficiais PT, sede/fábrica ou subdomínio local PT)."""
    if _is_pt_local_subdomain(dom, raw_url):
        return True
    if re.search(r"\b\d{4}-\d{3}\b", combo):
        return True
    if re.search(r"(?:\+|00)351\b", combo):
        return True
    if re.search(r"\b(?:pt\s*)?5\d{8}\b", combo):
        return True
    if any(m in combo for m in PT_OFFICIAL_LIST_MARKERS):
        return True
    if any(m in combo for m in PT_PLANT_OR_HQ_MARKERS):
        return True
    if any(_strip_accents(m) in combo for m in PT_GEO_MARKERS):
        return True
    return False


def _is_foreign_country_tld(dom: str) -> bool:
    d = (dom or "").lower().strip()
    if not d or "." not in d:
        return False
    if any(d.endswith(tld) for tld in ALLOWED_PT_OR_GLOBAL_TLDS):
        return False
    if any(d.endswith(ftld) for ftld in FOREIGN_COUNTRY_TLDS):
        return True
    # Outros ccTLDs nacionais não listados em ALLOWED_PT_OR_GLOBAL_TLDS (ex: .de, .fr, etc.)
    last_label = d.rsplit(".", 1)[-1]
    return len(last_label) == 2 and last_label != "pt"


def has_active_pt_presence(
    company_name: str,
    domain_or_url: str = "",
    text: str = "",
    city: str = "",
    nif: str = "",
) -> bool:
    """
    Confirma presença industrial em Portugal:
    1. Aceita .pt, .com, .eu, .net, .org (e subdomínios locais PT como prt.sika.com, pt.weber).
    2. Rejeita TLDs nacionais estrangeiros (.in, .cn, .ru, .tr, .br, .mx, .ar, .uk, etc.)
       a menos que o URL ou o conteúdo indique explicitamente unidade fabril/presença em Portugal.
    3. Para domínios não-.pt (.com/.eu/.net/.org), exige pelo menos um sinal de presença em Portugal
       (NIF 5xxxxxxxx, listas oficiais PT, código postal XXXX-XXX, +351, ou sede/fábrica em Portugal).
    """
    dom = _extract_domain(domain_or_url)
    raw_url = (domain_or_url or "").strip()
    combo = _strip_accents(f"{company_name} {city} {nif} {text}").lower()

    if any(fk in combo for fk in FOREIGN_MISMATCH_MARKERS) and not dom.endswith(".pt"):
        if "portugal" not in combo and "+351" not in combo:
            return False

    if _is_foreign_country_tld(dom) and not _is_pt_local_subdomain(dom, raw_url):
        # TLD nacional estrangeiro só passa se o URL ou texto indicar explicitamente unidade fabril/operação em Portugal
        has_pt_factory_in_text = (
            ("portugal" in combo and any(w in combo for w in ("fabrica", "unidade", "sede", "industrial", "plant", "factory", "produc")))
            or bool(re.search(r"(?:\+|00)351\b", combo))
            or bool(re.search(r"\b(?:pt\s*)?5\d{8}\b", combo))
            or bool(re.search(r"\b\d{4}-\d{3}\b", combo))
            or any(m in combo for m in PT_PLANT_OR_HQ_MARKERS)
        )
        return has_pt_factory_in_text

    if dom.endswith(".pt"):
        return True

    if dom:
        is_allowed_ext = any(dom.endswith(tld) for tld in ALLOWED_PT_OR_GLOBAL_TLDS) or _is_pt_local_subdomain(dom, raw_url)
        if not is_allowed_ext:
            return False

    return _has_explicit_pt_plant_or_presence(combo, dom=dom, raw_url=raw_url)


def validate_pt_company_identity_and_domain(
    company_name: str,
    domain_or_url: str,
    page_text: str = "",
    title: str = "",
    city: str = "",
    nif: str = "",
) -> Tuple[bool, str]:
    """
    Regra 3: Garante que domínio/PDF pertence exatamente à empresa portuguesa alvo e valida
    presença industrial em Portugal para domínios não-.pt (.com/.eu/.net/.org e subdomínios PT).
    """
    dom = _extract_domain(domain_or_url)
    raw_url = (domain_or_url or "").strip()
    if dom and not _is_clean_corporate_domain(dom):
        return False, "Domínio agregador/redes sociais inválido."

    tokens = _core_company_tokens(company_name)
    dom_parts = dom.split(".") if dom else []
    dom_root = dom_parts[0] if dom_parts else ""
    dom_norm = re.sub(r"[^a-z0-9]", "", dom_root)
    dom_full_norm = re.sub(r"[^a-z0-9]", "", dom or "")
    raw_words = re.findall(r"[a-z0-9]+", _strip_accents(company_name or "").lower())
    abbr = "".join(w[0] for w in raw_words[:4]) if len(raw_words) >= 2 else ""
    check_text = _strip_accents(f"{title} {page_text} {nif}").lower()

    if any(fk in check_text for fk in FOREIGN_MISMATCH_MARKERS) and not dom.endswith(".pt"):
        if "portugal" not in check_text and "+351" not in check_text:
            return False, "Detetada empresa/conteúdo estrangeiro (ex.: Índia/VR/EUA) sem operação PT."

    if dom and _is_foreign_country_tld(dom) and not _is_pt_local_subdomain(dom, raw_url):
        if not has_active_pt_presence(company_name, raw_url or dom, f"{title} {page_text[:2000]}", city, nif=nif):
            return False, f"TLD estrangeiro '{dom}' rejeitado sem indicação explícita de unidade fabril em Portugal."

    if dom:
        domain_matches_company = bool(
            (tokens and any((t in dom_full_norm or (len(dom_norm) >= 3 and dom_norm in t)) for t in tokens if len(t) >= 3))
            or (len(abbr) >= 2 and abbr in dom_norm)
            or re.sub(r"[^a-z0-9]", "", _strip_accents(company_name or "").lower()).startswith(dom_norm[:6]) and len(dom_norm) >= 4
        )
        # Se o domínio tem um nome de empresa distinto e os tokens não batem no domínio nem no título, rejeitar mismatch
        title_norm = _strip_accents(title or "").lower()
        company_in_title = bool(tokens and all(re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", title_norm) for t in tokens[:2]))
        if not domain_matches_company and not company_in_title:
            # Só permitir domínio diferente (ex.: grupo empresarial) se o nome exato da empresa constar na página/título sem outro nome raiz dominante
            if not page_text or not _company_matches_affiliation(company_name, f"{title} {page_text[:1500]}"):
                return False, f"Domínio '{dom}' não corresponde aos identificadores de '{company_name}'."
            # Se o domínio raiz tem >=4 letras e não surge no nome da empresa enquanto aparece no título como outra marca (ex.: GEPACK vs CIN), rejeitar
            if len(dom_norm) >= 4 and dom_norm not in _strip_accents(company_name).lower() and dom_norm in title_norm:
                return False, f"Documento/domínio '{dom}' pertence a outra entidade ('{dom_root}'), não a '{company_name}'."

    if not has_active_pt_presence(company_name, raw_url or dom, f"{title} {page_text[:2000]}", city, nif=nif):
        return False, "Sem confirmação de presença industrial em Portugal (NIF 5xx, código postal, +351, lista oficial ou sede/fábrica PT)."

    return True, ""


def is_excluded_decision_maker_role(role: str, snippet: str = "") -> bool:
    """Exclui decisores de RH, UI/UX, software puro ou perfis estrangeiros fora de Portugal (Regra 4)."""
    low = _strip_accents(f"{role} {snippet}").lower()
    if any(bad in low for bad in EXCLUDED_DM_ROLE_MARKERS):
        return True
    if any(fk in low for fk in FOREIGN_MISMATCH_MARKERS) and "portugal" not in low:
        return True
    return False


def _check_domain_mx(domain: str) -> Tuple[bool, List[str]]:
    if not domain:
        return False, []
    try:
        resp = requests.get(
            "https://dns.google/resolve",
            params={"name": domain, "type": "MX"},
            timeout=4,
        )
        if resp.status_code == 200:
            answers = resp.json().get("Answer") or []
            mx_hosts = [str(a.get("data", "")).strip() for a in answers if a.get("type") == 15]
            return len(mx_hosts) > 0, mx_hosts[:3]
    except Exception:
        pass
    return False, []


def _score_role_fit(role: str) -> Tuple[int, str]:
    if is_excluded_decision_maker_role(role or ""):
        return 10, "Operacional / Excluído"
    low = (role or "").lower()
    for keywords, score, dept in TARGET_ROLE_WEIGHTS:
        if any(k in low for k in keywords):
            return score, dept
    return 60, "Liderança / Equipa"


JOB_TITLE_NAME_WORDS = {
    "chief", "officer", "director", "diretor", "diretora", "manager", "gestor", "gestora",
    "head", "president", "presidente", "vice", "ceo", "cto", "coo", "cfo", "cso", "cmo", "cio",
    "engineer", "engenheiro", "engenheira", "scientist", "cientista", "researcher",
    "investigador", "investigadora", "specialist", "especialista", "analyst", "analista",
    "coordinator", "coordenador", "coordenadora", "supervisor", "supervisora",
    "operator", "operador", "operadora", "assistant", "assistente",
    "technician", "tecnico", "tecnica", "administrator", "administrador", "administradora",
    "production", "producao", "operating", "operations", "operacoes", "quality", "qualidade",
    "innovation", "inovacao", "development", "desenvolvimento", "marketing", "sales", "vendas",
    "comercial", "commercial", "finance", "financeiro", "financeira", "resources", "recursos",
    "logistics", "logistica", "maintenance", "manutencao", "procurement", "compras",
    "sustainability", "sustentabilidade", "executive", "executivo", "executiva",
    "founder", "fundador", "fundadora", "gerente", "chefe", "responsavel", "encarregado",
    "formador", "formadora", "rececionista", "recepcionista",
}


def _clean_person_name(name: str) -> Optional[str]:
    n = re.sub(r"\s+", " ", (name or "").strip(" \t\r\n|,.-–—:;"))
    if not n or len(n) < 5 or len(n) > 65:
        return None
    if any(ch.isdigit() for ch in n):
        return None
    parts = [p for p in n.split() if len(p) >= 2]
    if len(parts) < 2 or len(parts) > 5:
        return None
    bad_words = {
        "portugal", "lisboa", "porto", "coimbra", "aveiro", "braga", "linkedin", "unknown",
        "decisor", "empresa", "grupo", "indústria", "industria", "universidade", "instituto",
        "laboratório", "laboratorio", "tecnologia", "engenharia", "quimica", "química",
        "sa", "lda", "group", "solutions", "packaging", "cookies", "política", "politica",
        "privacidade", "termos", "condições", "condicoes", "sobre", "contactos", "equipa",
    }
    norm_parts = [_strip_accents(p).lower() for p in parts]
    if any(np in bad_words or np in JOB_TITLE_NAME_WORDS for np in norm_parts):
        return None
    # Deve começar maioritariamente por maiúscula (evitar frases comuns apanhadas por engano)
    cap_words = sum(1 for p in parts if p[0].isupper())
    if cap_words < 2:
        return None
    return n


def _infer_email_pattern(nominal_emails: List[str]) -> str:
    for em in nominal_emails:
        local = em.split("@")[0].lower()
        if "." in local:
            left, right = local.split(".", 1)
            if len(left) == 1 and len(right) >= 2:
                return "f.last"
            if len(left) >= 2 and len(right) >= 2:
                return "first.last"
        elif "_" in local:
            return "first_last"
    return "first.last"


def _build_inferred_email(full_name: str, domain: str, pattern: str = "first.last") -> str:
    if not full_name or not domain:
        return ""
    clean = re.sub(r"\b(prof\.?|doutor|dr\.?|dra\.?|eng\.?|m\.?sc\.?|ph\.?d\.?)\b", "", _strip_accents(full_name).lower())
    parts = [re.sub(r"[^a-z]", "", p) for p in clean.split() if re.sub(r"[^a-z]", "", p)]
    parts = [p for p in parts if p not in {"de", "da", "do", "das", "dos", "e"}]
    if len(parts) < 2:
        return ""
    first, last = parts[0], parts[-1]
    if pattern == "f.last":
        return f"{first[0]}.{last}@{domain}"
    if pattern == "first_last":
        return f"{first}_{last}@{domain}"
    return f"{first}.{last}@{domain}"


# ---------------------------------------------------------------------------
# Fontes Individuais do Waterfall
# ---------------------------------------------------------------------------

def _source_clearbit_domain(company_name: str) -> Dict[str, Any]:
    t0 = time.time()
    tokens = _core_company_tokens(company_name)
    query = " ".join(tokens[:3]) or company_name
    try:
        resp = requests.get(
            "https://autocomplete.clearbit.com/v1/companies/suggest",
            params={"query": query},
            timeout=5,
        )
        if resp.status_code != 200:
            return {"source": "Clearbit Autocomplete", "status": f"http_{resp.status_code}", "domain": "", "ms": int((time.time() - t0) * 1000)}
        items = resp.json() or []
        best_domain = ""
        best_score = -1
        for item in items:
            cname = (item.get("name") or "")
            dom = _extract_domain(item.get("domain") or "")
            if not _is_clean_corporate_domain(dom):
                continue
            item_tokens = _core_company_tokens(cname)
            if not _company_matches_affiliation(company_name, cname) and not any(t in dom for t in tokens):
                continue
            sc = 10
            # Penalizar fortemente falsos positivos com palavras extra (ex.: "ISQ Turística" para "ISQ")
            extra_tokens = [it for it in item_tokens if it not in tokens]
            if extra_tokens:
                sc -= 12 * len(extra_tokens)
            elif set(item_tokens) == set(tokens):
                sc += 10
            if dom.endswith(".pt"):
                sc += 6
            elif dom.endswith(".com") or dom.endswith(".eu"):
                sc += 4
            if sc > best_score and sc >= 8:
                best_score = sc
                best_domain = dom
        return {
            "source": "Clearbit Autocomplete",
            "status": "ok" if best_domain else "no_match",
            "domain": best_domain,
            "ms": int((time.time() - t0) * 1000),
        }
    except Exception as exc:
        return {"source": "Clearbit Autocomplete", "status": "error", "error": str(exc)[:80], "domain": "", "ms": int((time.time() - t0) * 1000)}


def _source_wikidata(company_name: str) -> Dict[str, Any]:
    t0 = time.time()
    candidates: List[Dict[str, Any]] = []
    domain = ""
    company_linkedin = ""
    try:
        search_resp = requests.get(
            "https://www.wikidata.org/w/api.php",
            params={"action": "wbsearchentities", "search": company_name, "language": "pt", "format": "json", "limit": 4},
            headers={"User-Agent": "Science351-Enrichment/2.0 (mailto:research@science351.pt)"},
            timeout=5,
        )
        if search_resp.status_code != 200:
            return {"source": "Wikidata Knowledge Graph", "status": f"http_{search_resp.status_code}", "domain": "", "candidates": [], "ms": int((time.time() - t0) * 1000)}

        hits = search_resp.json().get("search") or []
        entity_id = ""
        for h in hits:
            desc = (h.get("description") or "").lower()
            label = (h.get("label") or "")
            if _company_matches_affiliation(company_name, label) and (
                "portug" in desc or "company" in desc or "empresa" in desc or "institut" in desc or not desc
            ):
                entity_id = h.get("id") or ""
                break
        if not entity_id and hits:
            if _company_matches_affiliation(company_name, hits[0].get("label") or ""):
                entity_id = hits[0].get("id") or ""

        if entity_id:
            ent_resp = requests.get(
                "https://www.wikidata.org/w/api.php",
                params={"action": "wbgetentities", "ids": entity_id, "props": "claims", "format": "json"},
                headers={"User-Agent": "Science351-Enrichment/2.0"},
                timeout=5,
            )
            if ent_resp.status_code == 200:
                claims = ((ent_resp.json().get("entities") or {}).get(entity_id) or {}).get("claims") or {}
                # P856 = official website
                for cl in claims.get("P856", []):
                    val = ((cl.get("mainsnak") or {}).get("datavalue") or {}).get("value")
                    if isinstance(val, str):
                        dom = _extract_domain(val)
                        if _is_clean_corporate_domain(dom):
                            domain = dom
                            break
                # P4264 = LinkedIn company ID
                for cl in claims.get("P4264", []):
                    val = ((cl.get("mainsnak") or {}).get("datavalue") or {}).get("value")
                    if isinstance(val, str) and val:
                        company_linkedin = f"https://www.linkedin.com/company/{val}"
                        break

                # P169 (CEO), P112 (Fundador), P488 (Presidente)
                person_props = [("P169", "CEO / Diretor Executivo", 80), ("P488", "Presidente / Diretor", 78), ("P112", "Fundador / Direção", 75)]
                person_ids: List[Tuple[str, str, int]] = []
                for prop, role_lbl, base_fit in person_props:
                    for cl in claims.get(prop, []):
                        val = ((cl.get("mainsnak") or {}).get("datavalue") or {}).get("value")
                        if isinstance(val, dict) and val.get("id"):
                            person_ids.append((val["id"], role_lbl, base_fit))

                if person_ids:
                    ids_str = "|".join(p[0] for p in person_ids[:4])
                    lbl_resp = requests.get(
                        "https://www.wikidata.org/w/api.php",
                        params={"action": "wbgetentities", "ids": ids_str, "props": "labels|claims", "languages": "pt|en", "format": "json"},
                        headers={"User-Agent": "Science351-Enrichment/2.0"},
                        timeout=5,
                    )
                    if lbl_resp.status_code == 200:
                        ents = lbl_resp.json().get("entities") or {}
                        for qid, role_lbl, base_fit in person_ids[:4]:
                            e = ents.get(qid) or {}
                            labels = e.get("labels") or {}
                            pname = (labels.get("pt") or labels.get("en") or {}).get("value") or ""
                            clean_n = _clean_person_name(pname)
                            if clean_n:
                                p_claims = e.get("claims") or {}
                                li = ""
                                for lcl in p_claims.get("P6634", []):
                                    lval = ((lcl.get("mainsnak") or {}).get("datavalue") or {}).get("value")
                                    if isinstance(lval, str) and lval:
                                        li = f"https://www.linkedin.com/in/{lval}"
                                        break
                                candidates.append({
                                    "full_name": clean_n,
                                    "role": role_lbl,
                                    "department": "Direção Executiva",
                                    "fit_score": base_fit,
                                    "email": "",
                                    "email_status": "unverified",
                                    "phone": "",
                                    "linkedin_url": li,
                                    "source_name": "Wikidata Knowledge Graph",
                                    "source_url": f"https://www.wikidata.org/wiki/{entity_id}",
                                    "evidence_snippet": f"Registo estruturado Wikidata ({entity_id}): {clean_n} — {role_lbl}.",
                                })

        return {
            "source": "Wikidata Knowledge Graph",
            "status": "ok" if (domain or candidates) else "no_match",
            "domain": domain,
            "company_linkedin": company_linkedin,
            "candidates": candidates,
            "ms": int((time.time() - t0) * 1000),
        }
    except Exception as exc:
        return {"source": "Wikidata Knowledge Graph", "status": "error", "error": str(exc)[:80], "domain": "", "candidates": [], "ms": int((time.time() - t0) * 1000)}


def _ddg_html_search(query: str, max_results: int = 8) -> List[Dict[str, str]]:
    results: List[Dict[str, str]] = []
    resp = requests.post(
        "https://html.duckduckgo.com/html/",
        data={"q": query},
        headers={"User-Agent": USER_AGENT, "Referer": "https://html.duckduckgo.com/"},
        timeout=7,
    )
    if resp.status_code != 200:
        return results
    soup = BeautifulSoup(resp.text, "html.parser")
    for res in soup.select("div.result")[:max_results]:
        a = res.select_one("a.result__a")
        snip = res.select_one("a.result__snippet")
        if not a:
            continue
        href = a.get("href") or ""
        if "uddg=" in href:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
            href = (qs.get("uddg") or [href])[0]
        results.append({
            "title": a.get_text(" ", strip=True),
            "url": href,
            "snippet": snip.get_text(" ", strip=True) if snip else "",
        })
    return results


def _source_web_domain_and_linkedin(
    company_name: str,
    existing_domain: str = "",
    country: str = "PT",
    use_serper: bool = False,
) -> Dict[str, Any]:
    t0 = time.time()
    discovered_domain = existing_domain
    candidates: List[Dict[str, Any]] = []
    ctry = (country or "PT").upper().strip()

    def _run_search(q: str) -> List[Dict[str, str]]:
        if use_serper:
            from .connectors import _serper_or_cse_search

            indexed_hits, _mode = _serper_or_cse_search(q, max_results=8)
            if indexed_hits:
                return [
                    {"title": it.get("title", ""), "url": it.get("link", ""), "snippet": it.get("snippet", "")}
                    for it in indexed_hits
                ]
        return _ddg_html_search(q, max_results=8)

    try:
        if not discovered_domain:
            if ctry == "CH":
                site_hits = _run_search(f'"{company_name}" (Switzerland OR Schweiz OR Suisse)')
            elif ctry == "ES":
                site_hits = _run_search(f'"{company_name}" España')
            else:
                site_hits = _run_search(f'"{company_name}" Portugal')
            for h in site_hits:
                dom = _extract_domain(h.get("url", ""))
                if not _is_clean_corporate_domain(dom):
                    continue
                if ctry == "CH":
                    if dom.endswith(".pt") or "expired" in dom:
                        continue
                    discovered_domain = dom
                    break
                elif ctry == "ES":
                    if dom.endswith(".pt") or "expired" in dom:
                        continue
                    discovered_domain = dom
                    break
                else:
                    id_ok, _ = validate_pt_company_identity_and_domain(
                        company_name,
                        dom,
                        page_text=h.get("snippet", ""),
                        title=h.get("title", ""),
                    )
                    if id_ok:
                        discovered_domain = dom
                        break

        # Pesquisa de perfis LinkedIn públicos por país para decisores R&D / Quality / Packaging / Technical / Operations / CEO
        if ctry == "CH":
            li_query = (
                f'site:linkedin.com/in "{company_name}" (Switzerland OR Schweiz OR Suisse) '
                '("R&D" OR "Quality" OR "Packaging" OR "Technical Director" OR "Operations" OR "Geschäftsführer" OR "Head of" OR CEO OR CTO)'
            )
        elif ctry == "ES":
            li_query = (
                f'site:linkedin.com/in "{company_name}" (España OR Spain) '
                '("Director" OR "I+D" OR "R&D" OR "Calidad" OR "Quality" OR "Packaging" OR "Envases" OR "Operaciones" OR "Técnico" OR CEO OR CTO)'
            )
        else:
            li_query = (
                f'site:linkedin.com/in "{company_name}" Portugal '
                '("Diretor" OR "Director" OR "I&D" OR "R&D" OR "Qualidade" OR "Quality" OR "Produto" OR "Operações" OR "Operations" OR "Administração" OR "Administrador" OR CEO OR CTO)'
            )
        li_hits = _run_search(li_query)
        seen_names = set()
        for h in li_hits:
            url = (h.get("url") or "").split("?")[0]
            if "linkedin.com/in/" not in url.lower():
                continue
            title = h.get("title") or ""
            snippet = h.get("snippet") or ""
            combined = f"{title} {snippet}"
            if not _company_matches_affiliation(company_name, combined):
                continue

            # Formato típico LinkedIn: "Maria Silva - Diretora de I&D - Empresa | LinkedIn"
            cleaned_title = re.sub(r"\s*\|\s*LinkedIn.*$", "", title, flags=re.IGNORECASE).strip()
            segments = re.split(r"\s+[-–—]\s+", cleaned_title)
            raw_name = segments[0] if segments else ""
            clean_name = _clean_person_name(raw_name)
            if not clean_name or clean_name.lower() in seen_names:
                continue

            role = " • ".join(segments[1:3]).strip() if len(segments) > 1 else ""
            if not role:
                role = "Decisor Técnico / Liderança (LinkedIn)"
            if is_excluded_decision_maker_role(role, snippet):
                continue
            fit_score, dept = _score_role_fit(f"{role} {snippet[:120]}")
            seen_names.add(clean_name.lower())
            candidates.append({
                "full_name": clean_name,
                "role": role[:120],
                "department": dept,
                "fit_score": fit_score,
                "email": "",
                "email_status": "unverified",
                "phone": "",
                "linkedin_url": url,
                "source_name": "Pesquisa Web / Perfis LinkedIn",
                "source_url": url,
                "evidence_snippet": (snippet or title)[:220],
            })

        return {
            "source": "Pesquisa Web / Perfis LinkedIn",
            "status": "ok",
            "domain": discovered_domain,
            "candidates": candidates,
            "ms": int((time.time() - t0) * 1000),
        }
    except Exception as exc:
        return {
            "source": "Pesquisa Web / Perfis LinkedIn",
            "status": "error",
            "error": str(exc)[:80],
            "domain": discovered_domain,
            "candidates": candidates,
            "ms": int((time.time() - t0) * 1000),
        }


def _extract_people_from_html_text(text: str, company_name: str, page_url: str) -> List[Dict[str, Any]]:
    candidates: List[Dict[str, Any]] = []
    seen = set()
    role_pattern = (
        r"(?:Diretor(?:a)?(?:\s+de)?\s+(?:I&D|Inovação|Qualidade|Técnico|Industrial|Operações|Geral|Desenvolvimento|Sustentabilidade|Comercial)"
        r"|Director(?:a)?(?:\s+de)?\s+(?:I\+D|Innovación|Calidad|Técnico|Industrial|Operaciones|General|Desarrollo|Packaging|Envases|Producción|Sostenibilidad)"
        r"|Directeur(?:\s+Général|\s+Technique|\s+R&D|\s+Qualité|\s+Industriel|\s+des\s+Opérations)"
        r"|Geschäftsführer(?:in)?|Geschäftsleitung|Verwaltungsratspräsident(?:in)?|Verwaltungsrat|Inhaber(?:in)?"
        r"|Leiter(?:in)?\s+(?:F&E|Entwicklung|Forschung|Qualität|Produktion|Technik|Verpackung|Betrieb)"
        r"|Technischer\s+Leiter|Betriebsleiter(?:in)?|Produktionsleiter(?:in)?|Qualitätsleiter(?:in)?"
        r"|(?:R&D|Technical|Quality|Packaging|Operations|Innovation|Plant)\s+(?:Director|Manager|Lead)"
        r"|Head\s+of\s+(?:R&D|Innovation|Quality|Technical|Operations|Science|Packaging|Development|Production|Sustainability)"
        r"|Chief\s+(?:Executive|Scientific|Technology|Operating)\s+Officer"
        r"|CEO|CTO|CSO|COO|Managing\s+Director|Administrador(?:a)?|Responsável\s+de\s+(?:I&D|Qualidade|Laboratório|Inovação)"
        r"|Responsable\s+de\s+(?:I\+D|Calidad|Laboratorio|Innovación|Packaging|Producción|Operaciones))"
    )
    name_pat = r"([A-ZÁÉÍÓÚÂÊÔÃÕÇÄÖÜÑ][a-záéíóúâêôãõçäöüßñ]{1,18}(?:\s+(?:de|da|do|dos|das|von|van|der|del|la|[A-ZÁÉÍÓÚÂÊÔÃÕÇÄÖÜÑ][a-záéíóúâêôãõçäöüßñ]{1,20})){1,3})"

    # Padrão 1: "Nome Apelido - Cargo" ou "Nome Apelido, Cargo"
    for m in re.finditer(rf"{name_pat}\s*[,|\-–—\n]\s*({role_pattern})", text):
        cname = _clean_person_name(m.group(1))
        role = re.sub(r"\s+", " ", m.group(2)).strip()
        if cname and cname.lower() not in seen:
            seen.add(cname.lower())
            fit, dept = _score_role_fit(role)
            candidates.append({
                "full_name": cname,
                "role": role[:110],
                "department": dept,
                "fit_score": fit,
                "email": "",
                "email_status": "unverified",
                "phone": "",
                "linkedin_url": "",
                "source_name": "Website Corporativo Oficial",
                "source_url": page_url,
                "evidence_snippet": m.group(0)[:180],
            })

    # Padrão 2: "Cargo: Nome Apelido"
    for m in re.finditer(rf"({role_pattern})\s*[:\-–—]\s*{name_pat}", text):
        role = re.sub(r"\s+", " ", m.group(1)).strip()
        cname = _clean_person_name(m.group(2))
        if cname and cname.lower() not in seen:
            seen.add(cname.lower())
            fit, dept = _score_role_fit(role)
            candidates.append({
                "full_name": cname,
                "role": role[:110],
                "department": dept,
                "fit_score": fit,
                "email": "",
                "email_status": "unverified",
                "phone": "",
                "linkedin_url": "",
                "source_name": "Website Corporativo Oficial",
                "source_url": page_url,
                "evidence_snippet": m.group(0)[:180],
            })

    return candidates


def _source_corporate_website(domain: str, company_name: str, country: str = "PT") -> Dict[str, Any]:
    t0 = time.time()
    if not domain:
        return {"source": "Website Corporativo Oficial", "status": "skipped_no_domain", "candidates": [], "nominal_emails": [], "general_emails": [], "phones": [], "ms": 0}

    ctry = (country or "PT").upper().strip()
    candidate_roots = [f"https://www.{domain}", f"https://{domain}", f"http://www.{domain}"]
    resolved_base = ""
    pages_to_visit: List[str] = []
    visited = set()
    nominal_emails: List[str] = []
    general_emails: List[str] = []
    phones: List[str] = []
    linkedin_profiles: List[str] = []
    company_linkedin = ""
    candidates: List[Dict[str, Any]] = []
    seen_people = set()

    try:
        # 1. Homepage (testa https://www., https:// e http://www.) + descoberta de subpáginas relevantes
        resp = None
        for root_url in candidate_roots:
            try:
                r0 = requests.get(root_url, headers={"User-Agent": USER_AGENT}, timeout=(3, 4), allow_redirects=True)
                if r0.status_code == 200:
                    resp = r0
                    parsed_r = urllib.parse.urlparse(r0.url)
                    resolved_base = f"{parsed_r.scheme}://{parsed_r.netloc}"
                    pages_to_visit.append(r0.url)
                    break
            except Exception:
                continue

        if resp is not None:
            visited.add(resp.url)
            soup = BeautifulSoup(resp.text, "html.parser")
            priority_tokens = (
                "sobre", "about", "equipa", "equipo", "equipe", "team", "leadership", "management",
                "contact", "kontakt", "contacto", "empresa", "quem-somos", "quienes-somos", "nosotros",
                "inovacao", "innovacion", "innovation", "orgaos", "rd", "investigacao",
                "impressum", "ueber-uns", "uber-uns", "unternehmen", "geschaeftsleitung", "leitung", "direction", "a-propos",
            )
            for a in soup.select("a[href]"):
                href = urllib.parse.urljoin(resp.url, a.get("href") or "")
                low_href = href.lower()
                if "linkedin.com/company/" in low_href and not company_linkedin:
                    company_linkedin = href.split("?")[0]
                if "linkedin.com/in/" in low_href:
                    linkedin_profiles.append(href.split("?")[0])
                parsed_href = urllib.parse.urlparse(href)
                if domain in parsed_href.netloc.lower() and any(tok in low_href for tok in priority_tokens):
                    clean_url = f"{parsed_href.scheme}://{parsed_href.netloc}{parsed_href.path}"
                    if clean_url not in pages_to_visit and len(pages_to_visit) < 8:
                        pages_to_visit.append(clean_url)

        base_url = resolved_base or f"https://www.{domain}"
        if ctry == "CH":
            fallback_suffixes = ("/impressum", "/team", "/management", "/ueber-uns", "/kontakt", "/about", "/equipe")
        elif ctry == "ES":
            fallback_suffixes = ("/equipo", "/nosotros", "/quienes-somos", "/empresa", "/contacto", "/about", "/team")
        else:
            fallback_suffixes = ("/contactos", "/contacts", "/sobre", "/about", "/equipa", "/team")
        for suffix in fallback_suffixes:
            if len(pages_to_visit) >= 8:
                break
            cand_u = base_url + suffix
            if cand_u not in pages_to_visit:
                pages_to_visit.append(cand_u)

        phone_re = CH_PHONE_RE if ctry == "CH" else (ES_PHONE_RE if ctry == "ES" else PT_PHONE_RE)
        for url in pages_to_visit[:6]:
            try:
                r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=(3, 4))
                if r.status_code != 200:
                    continue
                visited.add(url)
                html = r.text
                soup = BeautifulSoup(html, "html.parser")
                text = soup.get_text(" | ", strip=True)

                for em in set(EMAIL_RE.findall(html)):
                    em_low = em.lower()
                    if not is_valid_corporate_email(em_low, domain):
                        continue
                    local = em_low.split("@")[0]
                    if local in GENERIC_EMAIL_PREFIXES or not ("." in local or "_" in local):
                        if em_low not in general_emails:
                            general_emails.append(em_low)
                    else:
                        if em_low not in nominal_emails:
                            nominal_emails.append(em_low)

                for ph in phone_re.findall(text):
                    ph_clean = re.sub(r"\s+", " ", ph.strip())
                    digits_only = re.sub(r"\D", "", ph_clean)
                    if digits_only.endswith("000000"):
                        continue
                    if ph_clean not in phones:
                        phones.append(ph_clean)

                for li in LINKEDIN_IN_RE.findall(html):
                    if li not in linkedin_profiles:
                        linkedin_profiles.append(li)

                for p in _extract_people_from_html_text(text, company_name, url):
                    if p["full_name"].lower() not in seen_people:
                        seen_people.add(p["full_name"].lower())
                        # Associar perfil LinkedIn encontrado na mesma página se corresponder ao nome
                        p_tokens = [t for t in _strip_accents(p["full_name"]).lower().split() if len(t) >= 3]
                        for li_u in linkedin_profiles:
                            li_low = li_u.lower()
                            if len(p_tokens) >= 2 and p_tokens[0] in li_low and p_tokens[-1] in li_low:
                                p["linkedin_url"] = li_u
                                break
                        candidates.append(p)
            except Exception:
                continue

        return {
            "source": "Website Corporativo Oficial",
            "status": "ok" if visited or candidates or general_emails or phones else "unreachable",
            "candidates": candidates,
            "nominal_emails": nominal_emails[:8],
            "general_emails": general_emails[:5],
            "phones": phones[:4],
            "linkedin_profiles": list(dict.fromkeys(linkedin_profiles))[:5],
            "company_linkedin": company_linkedin,
            "ms": int((time.time() - t0) * 1000),
        }
    except Exception as exc:
        return {
            "source": "Website Corporativo Oficial",
            "status": "unreachable",
            "error": str(exc)[:80],
            "candidates": candidates,
            "nominal_emails": nominal_emails,
            "general_emails": general_emails,
            "phones": phones,
            "ms": int((time.time() - t0) * 1000),
        }


def _source_orcid(company_name: str) -> Dict[str, Any]:
    t0 = time.time()
    candidates: List[Dict[str, Any]] = []
    brand_q = _clean_brand_query(company_name)
    try:
        resp = requests.get(
            "https://pub.orcid.org/v3.0/expanded-search/",
            params={"q": f'affiliation-org-name:"{brand_q}"', "rows": 8},
            headers={"Accept": "application/json", "User-Agent": "Science351-Enrichment/2.0"},
            timeout=(3, 5),
        )
        if resp.status_code != 200:
            return {"source": "ORCID Public API (Investigadores)", "status": f"http_{resp.status_code}", "candidates": [], "ms": int((time.time() - t0) * 1000)}

        seen = set()
        for item in (resp.json().get("expanded-result") or []):
            insts = item.get("institution-name") or []
            matched_inst = next((inst for inst in insts if _company_matches_affiliation(company_name, inst)), None)
            if not matched_inst:
                continue
            given = (item.get("given-names") or "").strip()
            family = (item.get("family-names") or "").strip()
            full_raw = f"{given} {family}".strip() or (item.get("credit-name") or "")
            cname = _clean_person_name(full_raw)
            if not cname or cname.lower() in seen:
                continue
            seen.add(cname.lower())

            emails = [e.lower() for e in (item.get("email") or []) if "@" in e]
            tokens = _core_company_tokens(company_name)
            corp_email = next((e for e in emails if any(t in e.split("@")[-1] for t in tokens)), "")
            pub_email = corp_email or (emails[0] if emails else "")
            orcid_id = item.get("orcid-id") or ""
            fit = 89 if corp_email else 82
            candidates.append({
                "full_name": cname,
                "role": f"Investigador / Quadro Técnico ({matched_inst})",
                "department": "I&D / Ciência",
                "fit_score": fit,
                "email": pub_email,
                "email_status": "verified_public" if pub_email else "unverified",
                "phone": "",
                "linkedin_url": "",
                "source_name": "ORCID Public API (Investigadores)",
                "source_url": f"https://orcid.org/{orcid_id}" if orcid_id else "https://orcid.org",
                "evidence_snippet": f"Registo ORCID afiliado a {matched_inst}" + (f" • email público {pub_email}" if pub_email else ""),
            })

        return {
            "source": "ORCID Public API (Investigadores)",
            "status": "ok",
            "candidates": candidates,
            "ms": int((time.time() - t0) * 1000),
        }
    except Exception as exc:
        return {"source": "ORCID Public API (Investigadores)", "status": "error", "error": str(exc)[:80], "candidates": [], "ms": int((time.time() - t0) * 1000)}


def _source_europepmc(company_name: str) -> Dict[str, Any]:
    t0 = time.time()
    candidates: List[Dict[str, Any]] = []
    brand_q = _clean_brand_query(company_name)
    try:
        resp = requests.get(
            "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
            params={"query": f'AFF:"{brand_q}"', "format": "json", "pageSize": 3, "resultType": "core"},
            timeout=(3, 6),
        )
        if resp.status_code != 200:
            return {"source": "EuropePMC (Autores I&D)", "status": f"http_{resp.status_code}", "candidates": [], "ms": int((time.time() - t0) * 1000)}

        seen = set()
        results = (resp.json().get("resultList") or {}).get("result") or []
        for art in results:
            title = (art.get("title") or "").strip()
            pmid = art.get("pmid") or art.get("id") or ""
            art_url = f"https://europepmc.org/article/MED/{pmid}" if pmid else "https://europepmc.org"
            authors = (art.get("authorList") or {}).get("author") or []
            # Último autor ou autor afiliado costuma ser PI / Diretor I&D
            for idx, au in enumerate(reversed(authors)):
                affs = []
                if au.get("affiliation"):
                    affs.append(au["affiliation"])
                for ainfo in (au.get("authorAffiliationDetailsList") or {}).get("authorAffiliation") or []:
                    if ainfo.get("affiliation"):
                        affs.append(ainfo["affiliation"])
                matched_aff = next((a for a in affs if _company_matches_affiliation(company_name, a)), None)
                if not matched_aff:
                    continue
                raw_name = au.get("fullName") or f"{au.get('firstName', '')} {au.get('lastName', '')}".strip()
                cname = _clean_person_name(raw_name)
                if not cname or cname.lower() in seen:
                    continue
                seen.add(cname.lower())
                emails_in_aff = EMAIL_RE.findall(matched_aff)
                pub_email = emails_in_aff[0] if emails_in_aff else ""
                is_senior = idx == 0
                candidates.append({
                    "full_name": cname,
                    "role": "Investigador Sénior / Líder de I&D (Publicação)" if is_senior else "Investigador / Co-autor I&D",
                    "department": "I&D / Ciência",
                    "fit_score": 88 if is_senior else 76,
                    "email": pub_email,
                    "email_status": "verified_public" if pub_email else "unverified",
                    "phone": "",
                    "linkedin_url": "",
                    "source_name": "EuropePMC (Autores I&D)",
                    "source_url": art_url,
                    "evidence_snippet": f"Publicação '{title[:95]}...' • Afiliação: {matched_aff[:100]}",
                })
                if len(candidates) >= 5:
                    break
            if len(candidates) >= 5:
                break

        return {"source": "EuropePMC (Autores I&D)", "status": "ok", "candidates": candidates, "ms": int((time.time() - t0) * 1000)}
    except Exception as exc:
        return {"source": "EuropePMC (Autores I&D)", "status": "error", "error": str(exc)[:80], "candidates": [], "ms": int((time.time() - t0) * 1000)}


def _source_crossref_authors(company_name: str) -> Dict[str, Any]:
    t0 = time.time()
    candidates: List[Dict[str, Any]] = []
    try:
        resp = requests.get(
            "https://api.crossref.org/works",
            params={"query.affiliation": company_name, "rows": 4, "select": "title,author,DOI"},
            headers={"User-Agent": "Science351-Enrichment/2.0 (mailto:research@science351.pt)"},
            timeout=6,
        )
        if resp.status_code != 200:
            return {"source": "CrossRef (Investigadores & Patentes)", "status": f"http_{resp.status_code}", "candidates": [], "ms": int((time.time() - t0) * 1000)}
        seen = set()
        for item in (resp.json().get("message") or {}).get("items") or []:
            title = ((item.get("title") or [""])[0] or "").strip()
            doi = item.get("DOI") or ""
            authors = item.get("author") or []
            for idx, au in enumerate(reversed(authors)):
                affs = [a.get("name", "") for a in (au.get("affiliation") or []) if a.get("name")]
                matched_aff = next((a for a in affs if _company_matches_affiliation(company_name, a)), None)
                if not matched_aff:
                    continue
                cname = _clean_person_name(f"{au.get('given', '')} {au.get('family', '')}".strip())
                if not cname or cname.lower() in seen:
                    continue
                seen.add(cname.lower())
                is_senior = idx == 0
                candidates.append({
                    "full_name": cname,
                    "role": "Investigador Principal / Co-autor I&D (CrossRef)" if is_senior else "Investigador I&D (CrossRef)",
                    "department": "I&D / Ciência",
                    "fit_score": 86 if is_senior else 75,
                    "email": "",
                    "email_status": "unverified",
                    "phone": "",
                    "linkedin_url": "",
                    "source_name": "CrossRef (Investigadores & Patentes)",
                    "source_url": f"https://doi.org/{doi}" if doi else "https://api.crossref.org",
                    "evidence_snippet": f"Publicação '{title[:90]}' • Afiliação: {matched_aff[:100]}",
                })
                if len(candidates) >= 4:
                    break
            if len(candidates) >= 4:
                break
        return {"source": "CrossRef (Investigadores & Patentes)", "status": "ok", "candidates": candidates, "ms": int((time.time() - t0) * 1000)}
    except Exception as exc:
        return {"source": "CrossRef (Investigadores & Patentes)", "status": "error", "error": str(exc)[:80], "candidates": [], "ms": int((time.time() - t0) * 1000)}


def _source_github_org(company_name: str) -> Dict[str, Any]:
    t0 = time.time()
    tokens = _core_company_tokens(company_name)
    query = " ".join(tokens[:2]) or company_name
    candidates: List[Dict[str, Any]] = []
    domain = ""
    try:
        r = requests.get(
            "https://api.github.com/search/users",
            params={"q": f"{query} type:org", "per_page": 2},
            headers={"Accept": "application/vnd.github+json", "User-Agent": "Science351-Enrichment"},
            timeout=5,
        )
        if r.status_code != 200:
            return {"source": "GitHub Organizations", "status": f"http_{r.status_code}", "domain": "", "candidates": [], "ms": int((time.time() - t0) * 1000)}
        items = r.json().get("items") or []
        for it in items[:1]:
            login = it.get("login") or ""
            if not login or not any(t in login.lower() for t in tokens):
                continue
            org_r = requests.get(f"https://api.github.com/orgs/{login}", headers={"Accept": "application/vnd.github+json"}, timeout=5)
            if org_r.status_code == 200:
                org_data = org_r.json()
                dom = _extract_domain(org_data.get("blog") or "")
                if _is_clean_corporate_domain(dom):
                    domain = dom
            mem_r = requests.get(f"https://api.github.com/orgs/{login}/public_members", params={"per_page": 3}, timeout=5)
            if mem_r.status_code == 200:
                for m in mem_r.json()[:3]:
                    u_r = requests.get(m.get("url") or "", timeout=4)
                    if u_r.status_code == 200:
                        ud = u_r.json()
                        cname = _clean_person_name(ud.get("name") or "")
                        if cname:
                            candidates.append({
                                "full_name": cname,
                                "role": "Equipa Técnica / Engenharia & Software",
                                "department": "Inovação & Tecnologia",
                                "fit_score": 74,
                                "email": ud.get("email") or "",
                                "email_status": "verified_public" if ud.get("email") else "unverified",
                                "phone": "",
                                "linkedin_url": "",
                                "source_name": "GitHub Organizations",
                                "source_url": ud.get("html_url") or f"https://github.com/{login}",
                                "evidence_snippet": f"Membro público da org GitHub '{login}'" + (f" • {ud.get('bio')[:80]}" if ud.get("bio") else ""),
                            })
        return {"source": "GitHub Organizations", "status": "ok" if (domain or candidates) else "no_match", "domain": domain, "candidates": candidates, "ms": int((time.time() - t0) * 1000)}
    except Exception as exc:
        return {"source": "GitHub Organizations", "status": "error", "error": str(exc)[:80], "domain": "", "candidates": [], "ms": int((time.time() - t0) * 1000)}


def _probe_pt_domain_fallback(company_name: str, country: str = "PT") -> str:
    """Se Clearbit/Wikidata/Web não descobrirem domínio, testa slugs do país correto (nunca .pt para CH/ES)."""
    ctry = (country or "PT").upper().strip()
    tokens = _core_company_tokens(company_name)
    if not tokens:
        return ""
    joined = "".join(tokens)
    dashed = "-".join(tokens)
    if ctry == "CH":
        tlds = (".ch", ".swiss", ".com")
    elif ctry == "ES":
        tlds = (".es", ".com")
    else:
        tlds = (".pt", ".com")
    slugs: List[str] = []
    for tld in tlds:
        if len(tokens) == 1:
            slugs.append(f"{tokens[0]}{tld}")
        else:
            slugs.append(f"{joined}{tld}")
            slugs.append(f"{dashed}{tld}")
            if ctry == "PT":
                slugs.append(f"{tokens[0]}{tld}")
    for dom in slugs[:5]:
        mx_ok, _ = _check_domain_mx(dom)
        if mx_ok:
            return dom
    return ""


def _source_google_news_executives(company_name: str, country: str = "PT") -> Dict[str, Any]:
    t0 = time.time()
    ctry = (country or "PT").upper().strip()
    candidates: List[Dict[str, Any]] = []
    try:
        if ctry == "CH":
            q = f'"{company_name}" (CEO OR Geschäftsführer OR CTO OR "Head of" OR Director OR Direktor OR Leiter)'
            url = f"https://news.google.com/rss/search?q={urllib.parse.quote(q)}&hl=de-CH&gl=CH&ceid=CH:de"
            src_label = "Imprensa CH (Google News)"
        elif ctry == "ES":
            q = f'"{company_name}" (director OR CEO OR "I+D" OR calidad OR packaging OR operaciones OR innovación)'
            url = f"https://news.google.com/rss/search?q={urllib.parse.quote(q)}&hl=es-ES&gl=ES&ceid=ES:es"
            src_label = "Imprensa ES (Google News)"
        else:
            q = f'"{company_name}" (diretor OR CEO OR administrador OR inovação OR "I&D" OR responsável)'
            url = f"https://news.google.com/rss/search?q={urllib.parse.quote(q)}&hl=pt-PT&gl=PT&ceid=PT:pt-150"
            src_label = "Imprensa PT (Google News)"
        resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=6)
        if resp.status_code != 200 or "<item>" not in resp.text:
            return {"source": src_label, "status": "ok", "candidates": [], "ms": int((time.time() - t0) * 1000)}

        root = ET.fromstring(resp.text)
        name_pat = r"([A-ZÁÉÍÓÚÂÊÔÃÕÇÄÖÜÑ][a-záéíóúâêôãõçäöüßñ]{1,18}(?:\s+(?:de|da|do|dos|das|von|van|der|del|[A-ZÁÉÍÓÚÂÊÔÃÕÇÄÖÜÑ][a-záéíóúâêôãõçäöüßñ]{1,20})){1,3})"
        role_pat = r"(diretor(?:a)?(?:\s+de)?\s+(?:I&D|inovação|qualidade|geral|técnico|industrial|operações)|director(?:a)?(?:\s+de)?\s+(?:I\+D|innovación|calidad|general|técnico|industrial|operaciones|packaging)|Geschäftsführer(?:in)?|Direktor|Head\s+of\s+\w+|CEO|CTO|administrador(?:a)?|presidente)"
        seen = set()

        for item in root.findall("./channel/item")[:10]:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            if not _company_matches_affiliation(company_name, title):
                continue
            for m in re.finditer(rf"{name_pat}\s*,\s*({role_pat})", title, re.IGNORECASE):
                cname = _clean_person_name(m.group(1))
                role = m.group(2).strip()
                if cname and cname.lower() not in seen:
                    seen.add(cname.lower())
                    fit, dept = _score_role_fit(role)
                    candidates.append({
                        "full_name": cname,
                        "role": role,
                        "department": dept,
                        "fit_score": fit,
                        "email": "",
                        "email_status": "unverified",
                        "phone": "",
                        "linkedin_url": "",
                        "source_name": src_label,
                        "source_url": link,
                        "evidence_snippet": title[:180],
                    })
        return {"source": src_label, "status": "ok", "candidates": candidates, "ms": int((time.time() - t0) * 1000)}
    except Exception as exc:
        return {"source": "Google News", "status": "error", "error": str(exc)[:80], "candidates": [], "ms": int((time.time() - t0) * 1000)}


# ---------------------------------------------------------------------------
# Motor Principal Waterfall + Persistência
# ---------------------------------------------------------------------------

def _merge_and_score_candidates(
    raw_candidates: List[Dict[str, Any]],
    domain: str,
    mx_valid: bool,
    email_pattern: str,
    nominal_emails: List[str],
    general_phone: str,
    country: str = "PT",
) -> List[Dict[str, Any]]:
    merged: Dict[str, Dict[str, Any]] = {}

    for c in raw_candidates:
        if not _clean_person_name(c.get("full_name", "")):
            continue
        if is_excluded_decision_maker_role(c.get("role", ""), c.get("evidence_snippet", "")):
            continue
        if c.get("email") and is_blocked_email_domain(c["email"]):
            c["email"] = ""
            c["email_status"] = "unverified"
        key = _strip_accents(c["full_name"]).lower().strip()
        if key not in merged:
            merged[key] = dict(c)
            merged[key]["sources_list"] = [c["source_name"]]
        else:
            ex = merged[key]
            if c["source_name"] not in ex["sources_list"]:
                ex["sources_list"].append(c["source_name"])
                # Bónus de confiança por confirmação cruzada em múltiplas fontes
                ex["fit_score"] = min(99, ex["fit_score"] + 4)
            if c["fit_score"] > ex["fit_score"] and "LinkedIn" in c["source_name"]:
                ex["role"] = c["role"]
                ex["department"] = c["department"]
                ex["fit_score"] = c["fit_score"]
            if not ex.get("email") and c.get("email"):
                ex["email"] = c["email"]
                ex["email_status"] = c.get("email_status", "verified_public")
            if not ex.get("linkedin_url") and c.get("linkedin_url"):
                ex["linkedin_url"] = c["linkedin_url"]
            if not ex.get("phone") and c.get("phone"):
                ex["phone"] = c["phone"]
            if c.get("evidence_snippet") and c["evidence_snippet"] not in (ex.get("evidence_snippet") or ""):
                ex["evidence_snippet"] = f"{ex.get('evidence_snippet', '')} | {c['evidence_snippet']}"[:350]

    # Tentar correspondência com emails nominais públicos do website + inferência MX se faltar email
    tokens_norm = [t for t in re.split(r"[^a-z0-9]", domain.split(".")[0].lower()) if len(t) >= 2] if domain else []
    academic_markers = (".edu", ".ac.", "ulisboa.pt", "up.pt", "uc.pt", "uminho.pt", "ua.pt", "unl.pt", "utl.pt", "gmail.com", "hotmail.com")

    def _is_corporate_email(em: str) -> bool:
        if not em or "@" not in em:
            return False
        dom_part = em.split("@")[-1].lower()
        if domain and dom_part == domain:
            return True
        if any(mk in dom_part for mk in academic_markers):
            return False
        return bool(tokens_norm and any(t in dom_part for t in tokens_norm))

    result = list(merged.values())
    for item in result:
        item["source_name"] = " + ".join(item.pop("sources_list", [item.get("source_name", "")]))
        existing_email = (item.get("email") or "").lower().strip()
        if existing_email and domain and not _is_corporate_email(existing_email) and mx_valid:
            # Investigador mudou/tem email académico antigo; guardá-lo na evidência e gerar email corporativo MX
            item["evidence_snippet"] = f"{item.get('evidence_snippet', '')} (Email público alternativo: {existing_email})"[:350]
            item["email"] = _build_inferred_email(item["full_name"], domain, email_pattern)
            item["email_status"] = "pattern_inferred_mx_ok"
        elif not existing_email and domain:
            parts = _strip_accents(item["full_name"]).lower().split()
            if len(parts) >= 2:
                f, l = parts[0], parts[-1]
                matched_pub = next((em for em in nominal_emails if f in em and l in em), None)
                if matched_pub:
                    item["email"] = matched_pub
                    item["email_status"] = "verified_public"
                elif mx_valid:
                    item["email"] = _build_inferred_email(item["full_name"], domain, email_pattern)
                    item["email_status"] = "pattern_inferred_mx_ok"
        if not item.get("phone") and general_phone:
            item["phone"] = general_phone

    ctry = (country or "PT").upper().strip()

    def _rank_key(x: Dict[str, Any]) -> Tuple[int, int, int, int]:
        em = x.get("email", "")
        is_pub_corp = 1 if (x.get("email_status") == "verified_public" and _is_corporate_email(em)) else 0
        if ctry == "CH":
            # UWG Art. 3(1)(o): Na Suíça, priorizar candidatos com URL de LinkedIn + cargo técnico
            return (
                1 if x.get("linkedin_url") else 0,
                x.get("fit_score", 0),
                is_pub_corp,
                1 if em else 0,
            )
        return (
            x.get("fit_score", 0),
            is_pub_corp,
            1 if em else 0,
            1 if x.get("linkedin_url") else 0,
        )

    result.sort(key=_rank_key, reverse=True)
    return result


def enrich_lead_decision_makers(
    lead_id: int,
    db_path: str = DB_PATH,
    overwrite_existing: bool = True,
    use_serper: bool = False,
) -> Dict[str, Any]:
    """
    Executa o Waterfall Clay-like completo para uma lead (country-aware PT/ES/CH):
    1) Descoberta de domínio + validação DNS MX
    2) Recolha paralela multi-fonte (Wikidata, Website Corporativo, Web/LinkedIn, ORCID, EuropePMC, CrossRef, Imprensa)
    3) Fusão, ranking por persona ideal (priorizando LinkedIn na Suíça por UWG Art. 3(1)(o))
    4) Persistência e atualização da lead quando aplicável
    """
    init_enrichment_tables(db_path)

    conn = get_db_connection(db_path)
    c = conn.cursor()
    c.execute("SELECT * FROM leads WHERE id = ?", (lead_id,))
    row = c.fetchone()
    conn.close()

    if not row:
        return {"error": "Lead não encontrada", "lead_id": lead_id}

    company_name = row["company_name"]
    country = (row["country"] or "PT").upper().strip() if "country" in row.keys() else "PT"
    existing_domain = _extract_domain(row["website"] or "")
    if not _is_clean_corporate_domain(existing_domain):
        existing_domain = ""

    sources_trace: List[Dict[str, Any]] = []
    raw_candidates: List[Dict[str, Any]] = []
    company_linkedin = ""

    # Fase 1: Descoberta paralela de domínio + fontes independentes de domínio
    with ThreadPoolExecutor(max_workers=8) as pool:
        f_cb = pool.submit(_source_clearbit_domain, company_name) if not existing_domain else None
        f_wd = pool.submit(_source_wikidata, company_name)
        f_web = pool.submit(_source_web_domain_and_linkedin, company_name, existing_domain, country, use_serper)
        f_orcid = pool.submit(_source_orcid, company_name)
        f_epmc = pool.submit(_source_europepmc, company_name)
        f_xref = pool.submit(_source_crossref_authors, company_name)
        f_gh = pool.submit(_source_github_org, company_name)
        f_gnews = pool.submit(_source_google_news_executives, company_name, country)

        domain_candidates: List[str] = [existing_domain] if existing_domain else []
        if f_cb:
            res_cb = f_cb.result()
            sources_trace.append({k: res_cb.get(k) for k in ("source", "status", "domain", "ms")})
            if res_cb.get("domain"):
                domain_candidates.append(res_cb["domain"])

        res_wd = f_wd.result()
        sources_trace.append({
            "source": res_wd["source"], "status": res_wd["status"],
            "domain": res_wd.get("domain", ""), "count": len(res_wd.get("candidates", [])), "ms": res_wd.get("ms", 0),
        })
        if res_wd.get("domain"):
            domain_candidates.append(res_wd["domain"])
        if res_wd.get("company_linkedin"):
            company_linkedin = res_wd["company_linkedin"]
        raw_candidates.extend(res_wd.get("candidates", []))

        res_web = f_web.result()
        sources_trace.append({
            "source": res_web["source"], "status": res_web["status"],
            "domain": res_web.get("domain", ""), "count": len(res_web.get("candidates", [])), "ms": res_web.get("ms", 0),
        })
        if res_web.get("domain"):
            domain_candidates.append(res_web["domain"])
        raw_candidates.extend(res_web.get("candidates", []))

        res_gh = f_gh.result()
        sources_trace.append({
            "source": res_gh["source"], "status": res_gh["status"],
            "domain": res_gh.get("domain", ""), "count": len(res_gh.get("candidates", [])), "ms": res_gh.get("ms", 0),
        })
        if res_gh.get("domain"):
            domain_candidates.append(res_gh["domain"])
        raw_candidates.extend(res_gh.get("candidates", []))

        for fut in (f_orcid, f_epmc, f_xref, f_gnews):
            r = fut.result()
            sources_trace.append({
                "source": r["source"], "status": r["status"],
                "count": len(r.get("candidates", [])), "ms": r.get("ms", 0),
            })
            raw_candidates.extend(r.get("candidates", []))

    # Se algum candidato público trouxe email corporativo correspondente à empresa, priorizá-lo como domínio real
    tokens = _core_company_tokens(company_name)
    for rc in raw_candidates:
        em = (rc.get("email") or "").lower()
        if "@" in em:
            ed = em.split("@")[-1]
            if _is_clean_corporate_domain(ed) and any(t in ed for t in tokens):
                domain_candidates.insert(0 if not existing_domain else 1, ed)
                break

    discovered_domain = next((d for d in domain_candidates if _is_clean_corporate_domain(d)), "")
    if not discovered_domain:
        discovered_domain = _probe_pt_domain_fallback(company_name, country=country)
        if discovered_domain:
            sources_trace.append({"source": f"DNS {country} Slug Probe", "status": "ok", "domain": discovered_domain})

    # Fase 2: Crawling ao website corporativo + validação MX em paralelo
    with ThreadPoolExecutor(max_workers=2) as pool2:
        f_site = pool2.submit(_source_corporate_website, discovered_domain, company_name, country)
        f_mx = pool2.submit(_check_domain_mx, discovered_domain)
        res_site = f_site.result()
        mx_valid, mx_hosts = f_mx.result()

    sources_trace.append({
        "source": res_site["source"],
        "status": res_site["status"],
        "count": len(res_site.get("candidates", [])),
        "emails_found": len(res_site.get("nominal_emails", [])) + len(res_site.get("general_emails", [])),
        "phones_found": len(res_site.get("phones", [])),
        "ms": res_site.get("ms", 0),
    })
    sources_trace.append({
        "source": "DNS MX Verification (Google DoH)",
        "status": "ok" if mx_valid else ("no_mx" if discovered_domain else "skipped"),
        "mx_hosts": mx_hosts,
    })

    raw_candidates.extend(res_site.get("candidates", []))
    if not company_linkedin and res_site.get("company_linkedin"):
        company_linkedin = res_site["company_linkedin"]

    nominal_emails = res_site.get("nominal_emails", [])
    general_emails = res_site.get("general_emails", [])
    phones = res_site.get("phones", [])
    email_pattern = _infer_email_pattern(nominal_emails) if nominal_emails else "first.last"
    general_email = general_emails[0] if general_emails else (f"info@{discovered_domain}" if country != "PT" and discovered_domain and mx_valid else (f"geral@{discovered_domain}" if discovered_domain and mx_valid else ""))
    general_phone = phones[0] if phones else ""

    ranked_candidates = _merge_and_score_candidates(
        raw_candidates=raw_candidates,
        domain=discovered_domain,
        mx_valid=mx_valid,
        email_pattern=email_pattern,
        nominal_emails=nominal_emails,
        general_phone=general_phone,
        country=country,
    )

    now = datetime.now(timezone.utc).isoformat()
    run_status = (
        "enriched"
        if ranked_candidates
        else ("partial_company_only" if (discovered_domain or general_email or general_phone) else "no_public_contacts")
    )

    conn = get_db_connection(db_path)
    c = conn.cursor()

    # Persistir candidatos
    for idx, cand in enumerate(ranked_candidates):
        is_prim = 1 if idx == 0 else 0
        c.execute(
            """
            INSERT INTO lead_decision_makers (
                lead_id, full_name, role, department, fit_score, email, email_status,
                phone, linkedin_url, source_name, source_url, evidence_snippet, is_primary, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(lead_id, full_name) DO UPDATE SET
                role = excluded.role,
                department = excluded.department,
                fit_score = excluded.fit_score,
                email = COALESCE(NULLIF(excluded.email, ''), lead_decision_makers.email),
                email_status = excluded.email_status,
                phone = COALESCE(NULLIF(excluded.phone, ''), lead_decision_makers.phone),
                linkedin_url = COALESCE(NULLIF(excluded.linkedin_url, ''), lead_decision_makers.linkedin_url),
                source_name = excluded.source_name,
                source_url = excluded.source_url,
                evidence_snippet = excluded.evidence_snippet,
                is_primary = excluded.is_primary
            """,
            (
                lead_id, cand["full_name"], cand["role"], cand["department"], cand["fit_score"],
                cand["email"], cand["email_status"], cand["phone"], cand["linkedin_url"],
                cand["source_name"], cand["source_url"], cand["evidence_snippet"], is_prim, now,
            ),
        )

    # Registar execução waterfall
    c.execute(
        """
        INSERT INTO lead_enrichment_runs (
            lead_id, status, discovered_domain, mx_valid, email_pattern, general_email,
            general_phone, company_linkedin, sources_trace_json, candidates_count, executed_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            lead_id, run_status, discovered_domain, 1 if mx_valid else 0, email_pattern,
            general_email, general_phone, company_linkedin, json.dumps(sources_trace, ensure_ascii=False),
            len(ranked_candidates), now,
        ),
    )

    # Atualizar lead principal se tiver candidato ou se estava por enriquecer
    row_dict = dict(row)
    current_contact = (row_dict.get("contact_name") or "").lower()
    is_placeholder = "por enriquecer" in current_contact or not current_contact
    update_fields: Dict[str, Any] = {"updated_at": now}
    if discovered_domain and not (row_dict.get("website") or "").strip():
        update_fields["website"] = f"https://{discovered_domain}"

    if ranked_candidates and (overwrite_existing or is_placeholder):
        top = ranked_candidates[0]
        update_fields["contact_name"] = top["full_name"]
        update_fields["contact_role"] = top["role"]
        top_em = (top.get("email") or "").strip().lower()
        # Regra 4: Garantir email nominal do decisor (nunca colocar geral@/info@ em Email Decisor)
        from .quality_gates import is_generic_email
        if top_em and not is_generic_email(top_em) and is_valid_corporate_email(top_em, discovered_domain):
            update_fields["contact_email"] = top_em
        elif discovered_domain and mx_valid:
            inferred_nom = _build_inferred_email(top["full_name"], discovered_domain, email_pattern or "first.last")
            if inferred_nom and not is_generic_email(inferred_nom):
                update_fields["contact_email"] = inferred_nom
        if top.get("phone"):
            update_fields["contact_phone"] = top["phone"]
        if top.get("linkedin_url"):
            update_fields["contact_linkedin"] = top["linkedin_url"]
        elif company_linkedin and not row_dict.get("contact_linkedin"):
            update_fields["contact_linkedin"] = company_linkedin
    elif not ranked_candidates and is_placeholder:
        # Regra 4: NUNCA gravar email genérico (geral@, info@) em contact_email (Email Decisor);
        # o email genérico fica exclusivamente em lead_enrichment_runs.general_email (Email Geral).
        if general_phone and not row_dict.get("contact_phone"):
            update_fields["contact_phone"] = general_phone
        if company_linkedin and not row_dict.get("contact_linkedin"):
            update_fields["contact_linkedin"] = company_linkedin

    # Regra 4: Recalibrar Lead Score (0-100) após validação de decisor técnico & domínio PT (apenas PT; ES/CH usam pain_maturity)
    if "lead_score" in row_dict and country == "PT":
        from .classifier import compute_calibrated_lead_score, detect_pt_funding_and_outsourcing_trigger

        has_problem = bool((row_dict.get("problem_summary") or "").strip())
        prob_cat = (row_dict.get("problem_category") or "").strip()
        pt_ok = has_active_pt_presence(
            company_name,
            domain_or_url=discovered_domain or (row_dict.get("website") or ""),
            text=f"{row_dict.get('city', '')} {general_phone} {' '.join(general_emails)}",
            city=row_dict.get("city") or "",
        )
        valid_dm = bool(
            ranked_candidates
            and discovered_domain
            and (mx_valid or res_site.get("status") == "ok")
            and not is_excluded_decision_maker_role(ranked_candidates[0].get("role", ""))
        )
        funding = detect_pt_funding_and_outsourcing_trigger(
            f"{row_dict.get('problem_summary', '')} {row_dict.get('notes', '')} {row_dict.get('technical_challenge', '')}",
            is_job_signal=(row_dict.get("signal_origin") in ("Vaga Ativa", "BEP Pública")),
        )
        prob_pts = 46 if ("Substituição" in prob_cat or "Passivo" in prob_cat) else 40
        cal = compute_calibrated_lead_score(
            has_specific_problem=has_problem,
            has_pt_industrial_capacity=pt_ok,
            has_validated_technical_dm=valid_dm,
            problem_strength=prob_pts,
            funding_bonus_pts=funding["bonus_points"],
        )
        update_fields["lead_score"] = cal["score"]

    set_clause = ", ".join(f"{k} = ?" for k in update_fields)
    c.execute(f"UPDATE leads SET {set_clause} WHERE id = ?", (*update_fields.values(), lead_id))

    conn.commit()
    conn.close()

    return {
        "lead_id": lead_id,
        "company_name": company_name,
        "status": run_status,
        "discovered_domain": discovered_domain,
        "mx_valid": mx_valid,
        "email_pattern": email_pattern,
        "general_email": general_email,
        "general_phone": general_phone,
        "company_linkedin": company_linkedin,
        "candidates": ranked_candidates,
        "sources_trace": sources_trace,
        "executed_at": now,
    }


def get_lead_enrichment_details(lead_id: int, db_path: str = DB_PATH) -> Dict[str, Any]:
    init_enrichment_tables(db_path)
    conn = get_db_connection(db_path)
    c = conn.cursor()
    c.execute(
        "SELECT * FROM lead_decision_makers WHERE lead_id = ? ORDER BY is_primary DESC, fit_score DESC",
        (lead_id,),
    )
    candidates = [dict(r) for r in c.fetchall()]
    c.execute(
        "SELECT * FROM lead_enrichment_runs WHERE lead_id = ? ORDER BY id DESC LIMIT 1",
        (lead_id,),
    )
    run_row = c.fetchone()
    conn.close()

    last_run = None
    if run_row:
        last_run = dict(run_row)
        try:
            last_run["sources_trace"] = json.loads(last_run.pop("sources_trace_json") or "[]")
        except Exception:
            last_run["sources_trace"] = []

    return {"lead_id": lead_id, "candidates": candidates, "last_run": last_run}


def select_primary_decision_maker(lead_id: int, dm_id: int, db_path: str = DB_PATH) -> Optional[Dict[str, Any]]:
    init_enrichment_tables(db_path)
    conn = get_db_connection(db_path)
    c = conn.cursor()
    c.execute("SELECT * FROM lead_decision_makers WHERE id = ? AND lead_id = ?", (dm_id, lead_id))
    dm = c.fetchone()
    if not dm:
        conn.close()
        return None

    now = datetime.now(timezone.utc).isoformat()
    c.execute("UPDATE lead_decision_makers SET is_primary = 0 WHERE lead_id = ?", (lead_id,))
    c.execute("UPDATE lead_decision_makers SET is_primary = 1 WHERE id = ?", (dm_id,))
    c.execute(
        """
        UPDATE leads SET
            contact_name = ?,
            contact_role = ?,
            contact_email = COALESCE(NULLIF(?, ''), contact_email),
            contact_phone = COALESCE(NULLIF(?, ''), contact_phone),
            contact_linkedin = COALESCE(NULLIF(?, ''), contact_linkedin),
            updated_at = ?
        WHERE id = ?
        """,
        (dm["full_name"], dm["role"], dm["email"], dm["phone"], dm["linkedin_url"], now, lead_id),
    )
    conn.commit()
    conn.close()
    return dict(dm)
