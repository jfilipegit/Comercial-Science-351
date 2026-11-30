"""
Scanner Assíncrono de Inovação Aberta (Sitemaps & Websites Corporativos + Fallback Google CSE).

Responsabilidades:
1. Crawler assíncrono (`httpx.AsyncClient` + `BeautifulSoup`) sobre domínios corporativos
   validados de leads industriais (PT, ES, CH) com:
   - Semáforo de concorrência (`max_concurrency=10`), timeout curto `(4.0, 6.0)`,
     User-Agent realista, retry gracioso e cache obrigatória (`open_innovation_site_v1`
     via `scientific_engine.cache`).
   - Descoberta em `/sitemap.xml` e `/sitemap_index.xml` (com suporte a sub-sitemaps XML)
     e links internos da homepage (header/nav/footer) por rotas e âncoras de inovação aberta.
   - Extração de título real + excerto técnico com filtro anti-boilerplate rigoroso.
2. Fallback cirúrgico via Google CSE (`run_cse_open_innovation_fallback`) exclusivo para
   empresas Tier 1 (`lead_score >= 80`, PT/ES/CH) sem cobertura direta, com teto estrito
   `<= 80` req/dia e ZERO chamadas a Serper.dev.
3. Persistência idempotente em `lead_signals` (`Desafio de Inovação Aberta Ativo`),
   marcação de `leads.is_open_innovation = 1`, `tipo_dor_lead = 'Dor Explícita'` e
   bónus idempotente `+20` em `lead_score` (capped a `100`).
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import gzip
import os
import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
from urllib.parse import urljoin, urlparse, urlunparse
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup
import httpx

from db_core import get_db_connection
from scientific_engine.cache import (
    get_cached,
    get_daily_api_usage_count,
    log_api_usage,
    set_cached,
)
from scientific_engine.config import DB_PATH

from .connectors import google_cse_search
from .enrichment import _extract_domain, _strip_accents
from .quality_gates import is_third_party_website, normalize_root_domain

# =============================================================================
# CONTRATO PARTILHADO & CONSTANTES
# =============================================================================
OPEN_INNOVATION_SIGNAL_TYPE = "Desafio de Inovação Aberta Ativo"
OPEN_INNOVATION_CACHE_NAMESPACE = "open_innovation_site_v1"
CSE_OPEN_INNOVATION_DAILY_CAP = 80

SOURCE_NAME_SITEMAP = "Sitemap Corporativo (Open Innovation)"
SOURCE_NAME_WEBSITE = "Website Corporativo (Open Innovation)"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

DEFAULT_HTTP_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,pt;q=0.8,es;q=0.8,de;q=0.7",
}

DEFAULT_HTTP_TIMEOUT = httpx.Timeout(connect=4.0, read=6.0, write=4.0, pool=4.0)

OPEN_INNOVATION_URL_KEYWORDS: Tuple[str, ...] = (
    "open-innovation",
    "innovation-challenges",
    "challenges",
    "partnering",
    "tech-scouting",
    "co-creation",
    "startups",
    "inovacao-aberta",
    "desafios",
    "innovacion-abierta",
    "retos",
    "offene-innovation",
)

OPEN_INNOVATION_EXTENDED_KEYWORDS: Tuple[str, ...] = (
    "open_innovation",
    "openinnovation",
    "innovation-challenge",
    "innovation_challenges",
    "tech_scouting",
    "technology-scouting",
    "cocreation",
    "co_creation",
    "co-criacao",
    "co-creacion",
    "call-for-solutions",
    "open-calls",
    "startup-program",
    "venture-client",
    "innovation-portal",
    "innovationsplattform",
    "desafios-inovacao",
    "retos-innovacion",
)

OPEN_INNOVATION_ANCHOR_KEYWORDS: Tuple[str, ...] = (
    "open innovation",
    "innovation challenges",
    "innovation challenge",
    "tech scouting",
    "technology scouting",
    "co-creation",
    "cocreation",
    "co-criacao",
    "cocriacao",
    "co-creacion",
    "cocreacion",
    "partnering",
    "startups",
    "startup program",
    "inovacao aberta",
    "desafios de inovacao",
    "desafios abertos",
    "innovacion abierta",
    "retos de innovacion",
    "retos tecnologicos",
    "offene innovation",
    "call for solutions",
    "open call",
    "chamamentos abertos",
    "convocatoria abierta",
    "desafios",
    "retos",
    "challenges",
)

_EXCLUDED_URL_SEGMENTS: Tuple[str, ...] = (
    "/login",
    "/signin",
    "/sign-in",
    "/register",
    "/account",
    "/cart",
    "/checkout",
    "/privacy",
    "/cookies",
    "/cookie-policy",
    "/legal",
    "/terms",
    "/impressum",
    "/datenschutz",
    "/wp-json",
    "/wp-admin",
    "/xmlrpc",
    "/feed/",
    "/cdn-cgi/",
    "/careers",
    "/jobs",
    "/empleo",
    "/emprego",
    "/karriere",
    "/trabaja-con-nosotros",
    "/trabalhe-connosco",
    "/investor-relations/share",
    "/shareholder",
)

_BINARY_EXTENSIONS: Tuple[str, ...] = (
    ".pdf", ".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".ico",
    ".css", ".js", ".xml", ".json", ".zip", ".rar", ".gz", ".tar",
    ".mp4", ".mp3", ".avi", ".mov", ".woff", ".woff2", ".ttf", ".eot",
    ".xlsx", ".xls", ".docx", ".doc", ".pptx", ".ppt", ".csv",
)

_SUB_SITEMAP_SKIP_TOKENS: Tuple[str, ...] = (
    "image", "img", "video", "media", "attachment", "author", "tag",
    "category", "product-cat", "woocommerce", "shop_order", "post_tag",
)

_SUB_SITEMAP_PRIORITY_TOKENS: Tuple[str, ...] = (
    "innovation", "innovacion", "inovacao", "page", "pages", "corporate",
    "en", "pt", "es", "de", "main", "site",
)

_GENERIC_EXACT_TITLES: Set[str] = {
    "home", "homepage", "home page", "welcome", "bem-vindo", "bem vindo",
    "bienvenido", "bienvenidos", "willkommen", "index", "inicio", "startseite",
    "404", "403", "500", "502", "503", "not found", "page not found",
    "pagina nao encontrada", "pagina no encontrada", "seite nicht gefunden",
    "error", "erro", "access denied", "forbidden", "just a moment",
    "attention required", "cloudflare", "verify you are human",
    "login", "log in", "sign in", "sign up", "register", "iniciar sessao",
    "iniciar sesion", "anmelden", "my account",
    "cookie", "cookies", "cookie policy", "cookie settings", "politica de cookies",
    "privacy", "privacy policy", "politica de privacidade", "politica de privacidad",
    "datenschutz", "impressum", "legal", "legal notice", "aviso legal",
    "terms of use", "terms and conditions", "termos e condicoes", "condiciones de uso",
    "contact", "contact us", "contactos", "contacto", "kontakt",
    "about", "about us", "sobre nos", "sobre nosotros", "uber uns", "quem somos",
    "careers", "jobs", "carreiras", "emprego", "empleo", "karriere",
    "sitemap", "mapa do site", "search", "pesquisa", "buscar", "untitled",
}

_GENERIC_TITLE_SUBSTRINGS: Tuple[str, ...] = (
    "404",
    "page not found",
    "pagina nao encontrada",
    "pagina no encontrada",
    "seite nicht gefunden",
    "cookie policy",
    "cookie settings",
    "politica de cookies",
    "privacy policy",
    "politica de privacidade",
    "politica de privacidad",
    "access denied",
    "just a moment",
    "sign in to",
    "log in to",
)

_BOILERPLATE_ATTR_RE = re.compile(
    r"(?:cookie|consent|gdpr|onetrust|cookiebot|didomi|cybot|cmp[-_]|"
    r"navbar|nav[-_]|navigation|megamenu|submenu|breadcrumb|"
    r"site-header|site-footer|main-header|main-footer|top-bar|bottom-bar|"
    r"sidebar|social[-_]?share|share[-_]?bar|newsletter|subscribe|"
    r"popup|modal|overlay|login[-_]?box|signin|copyright|legal[-_]?bar|"
    r"skip[-_]?link|lang[-_]?switch|language[-_]?switch)",
    re.IGNORECASE,
)

_BOILERPLATE_LINE_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(?:we use cookies|this (?:site|website) uses cookies|este site utiliza cookies|utilizamos cookies|usamos cookies|wir verwenden cookies)\b", re.I),
    re.compile(r"\b(?:accept all cookies|reject all cookies|cookie settings|manage (?:your )?preferences|strictly necessary cookies|analytics cookies|marketing cookies|configurar cookies|aceptar todas las cookies|aceitar todos os cookies)\b", re.I),
    re.compile(r"\b(?:all rights reserved|todos os direitos reservados|todos los derechos reservados|alle rechte vorbehalten)\b", re.I),
    re.compile(r"(?:©|\bcopyright\b)\s*(?:19|20)\d{2}", re.I),
    re.compile(r"\b(?:privacy policy|politica de privacidade|politica de privacidad|datenschutzerklarung|terms of (?:use|service)|terms and conditions|aviso legal|livro de reclamacoes|impressum)\b", re.I),
    re.compile(r"\b(?:subscribe to our newsletter|subscreva a nossa newsletter|suscribete a nuestra newsletter|follow us on|siga-nos nas redes|siguenos en)\b", re.I),
    re.compile(r"^(?:home|menu|skip to (?:main )?content|back to top|read more|learn more|ver mais|saber mas|click here|contact us|login|sign in|search)\b[\s\W]*$", re.I),
)

# Termos que confirmam contexto real de inovação aberta / desafios / parcerias
_OPEN_INNOVATION_CONTEXT_TERMS: Tuple[str, ...] = (
    "open innovation",
    "inovacao aberta",
    "innovacion abierta",
    "offene innovation",
    "innovation challenge",
    "innovation challenges",
    "challenge",
    "challenges",
    "desafio",
    "desafios",
    "reto",
    "retos",
    "herausforderung",
    "partnering",
    "partnership",
    "partnerships",
    "parceria",
    "parcerias",
    "colaboracao",
    "colaboracion",
    "kooperation",
    "co-creation",
    "cocreation",
    "co-criacao",
    "cocriacao",
    "co-creacion",
    "cocreacion",
    "tech scouting",
    "technology scouting",
    "scouting",
    "startup",
    "startups",
    "call for solutions",
    "open call",
    "chamamento",
    "convocatoria",
    "ausschreibung",
    "submit your",
    "submeta a sua",
    "envia tu",
    "proof of concept",
    "pilot project",
    "projeto piloto",
    "proyecto piloto",
    "venture client",
    "r&d partner",
    "i&d",
    "i+d",
    "f&e",
)

# Termos que confirmam substância técnica / industrial relevante para a Science 351
_TECHNICAL_DOMAIN_TERMS: Tuple[str, ...] = (
    "technology", "tecnologia", "technologie",
    "solution", "solutions", "solucao", "solucoes", "solucion", "soluciones", "losung",
    "sustainability", "sustainable", "sustentabilidade", "sustentavel", "sostenibilidad", "sostenible", "nachhaltigkeit",
    "circular", "circularity", "circularidade", "circularidad", "decarbon", "descarbon",
    "material", "materials", "materiais", "materiales", "werkstoff",
    "packaging", "embalag", "envase", "verpackung",
    "chemistry", "chemical", "chemicals", "quimic", "chemie",
    "formulation", "formulacao", "formulacion", "formulierung",
    "polymer", "polymers", "polimer", "biopolymer", "biopolimer", "bio-based", "biobased",
    "biodegradable", "compostable", "compostavel", "recycl", "recicl",
    "coating", "coatings", "revestiment", "recubrim", "beschichtung",
    "barrier", "barreira", "barrera", "pfas",
    "adhesive", "adesiv", "adhesiv", "resin", "resina",
    "fiber", "fibre", "fibra", "cellulose", "celulose", "celulosa", "paperboard", "cartao", "carton",
    "textile", "textil", "composite", "composito", "elastomer", "rubber", "borracha",
    "membrane", "catalyst", "catalis", "solvent", "solvente", "surfactant", "tensioativ", "tensioact",
    "byproduct", "by-product", "subproduto", "subproducto", "valorization", "valorizacao", "valorizacion",
    "waste", "residuo", "efluente", "emission", "emiss", "energy", "energia",
    "manufacturing", "industrial", "production", "process", "processo", "proceso",
    "prototype", "prototipo", "scale-up", "scaleup", "trl", "laboratory", "laboratorio",
    "biotech", "biotec", "enzyme", "enzima", "microplastic", "microplastico", "nanomaterial",
)

_MARKETING_FLUFF_ONLY_RE = re.compile(
    r"\b(?:leading company|since 19\d\d|contact our sales team|trusted partner worldwide|"
    r"committed to excellence|discover our products|explore our catalog)\b",
    re.I,
)


# =============================================================================
# SCHEMA & PERSISTÊNCIA IDEMPOTENTE (PG + SQLITE)
# =============================================================================
def _table_columns(conn: Any, table_name: str) -> Set[str]:
    c = conn.cursor()
    c.execute(f"PRAGMA table_info({table_name})")
    rows = c.fetchall()
    cols: Set[str] = set()
    for r in rows:
        if isinstance(r, dict) or hasattr(r, "keys"):
            name = r["name"] if "name" in r.keys() else r[1]
        else:
            name = r[1]
        if name:
            cols.add(str(name).lower())
    return cols


def ensure_open_innovation_schema(conn: Any) -> None:
    """
    Garante idempotentemente a coluna `leads.is_open_innovation` (`INTEGER DEFAULT 0`),
    `leads.tipo_dor_lead` e a tabela `lead_signals`, tanto em PostgreSQL como em SQLite.
    """
    c = conn.cursor()
    is_pg = getattr(conn, "engine", "") == "postgresql"

    if is_pg:
        c.execute("ALTER TABLE leads ADD COLUMN IF NOT EXISTS is_open_innovation INTEGER DEFAULT 0")
        c.execute(
            "ALTER TABLE leads ADD COLUMN IF NOT EXISTS tipo_dor_lead TEXT DEFAULT 'Pressão Regulatória'"
        )
    else:
        existing_cols = _table_columns(conn, "leads")
        if existing_cols:
            if "is_open_innovation" not in existing_cols:
                c.execute("ALTER TABLE leads ADD COLUMN is_open_innovation INTEGER DEFAULT 0")
            if "tipo_dor_lead" not in existing_cols:
                c.execute(
                    "ALTER TABLE leads ADD COLUMN tipo_dor_lead TEXT DEFAULT 'Pressão Regulatória'"
                )

    c.execute(
        """
        CREATE TABLE IF NOT EXISTS lead_signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lead_id INTEGER NOT NULL,
            signal_type TEXT NOT NULL,
            source_name TEXT NOT NULL,
            title TEXT NOT NULL,
            excerpt TEXT,
            source_url TEXT,
            detected_at TEXT NOT NULL,
            UNIQUE(lead_id, source_url, title)
        )
        """
    )


def persist_open_innovation_challenge(
    conn: Any,
    lead_id: int,
    challenge: Dict[str, Any],
    *,
    commit: bool = True,
) -> Dict[str, Any]:
    """
    Persiste um desafio de inovação aberta de forma totalmente idempotente:
      1. Upsert em `lead_signals` com `signal_type = "Desafio de Inovação Aberta Ativo"`.
      2. Atualiza `leads.is_open_innovation = 1`, `tipo_dor_lead = 'Dor Explícita'`,
         e soma bónus `+20` em `lead_score` (capped a `100`), garantindo que não
         soma duas vezes caso a lead já tenha `is_open_innovation = 1`.
    """
    ensure_open_innovation_schema(conn)
    c = conn.cursor()
    now = datetime.now(timezone.utc).isoformat()

    c.execute(
        "SELECT id, lead_score, is_open_innovation, tipo_dor_lead FROM leads WHERE id = ?",
        (int(lead_id),),
    )
    lead_row = c.fetchone()
    if not lead_row:
        return {
            "updated": False,
            "lead_id": int(lead_id),
            "reason": "lead_not_found",
            "signal_created": False,
            "signal_updated": False,
            "bonus_applied": False,
        }

    old_score = int((lead_row["lead_score"] if isinstance(lead_row, dict) or hasattr(lead_row, "keys") else lead_row[1]) or 0)
    already_oi = int((lead_row["is_open_innovation"] if isinstance(lead_row, dict) or hasattr(lead_row, "keys") else lead_row[2]) or 0) == 1

    title = str(challenge.get("title") or "").strip()[:240]
    excerpt = str(challenge.get("excerpt") or "").strip()[:1000]
    source_url = str(challenge.get("source_url") or "").strip()[:500]
    source_name = str(challenge.get("source_name") or SOURCE_NAME_WEBSITE).strip()[:160]

    if not title or not excerpt:
        return {
            "updated": False,
            "lead_id": int(lead_id),
            "reason": "invalid_challenge_payload",
            "signal_created": False,
            "signal_updated": False,
            "bonus_applied": False,
        }

    # Upsert idempotente em lead_signals (compatível com PG e SQLite mesmo sem índice UNIQUE prévio)
    c.execute(
        """
        SELECT id FROM lead_signals
        WHERE lead_id = ? AND COALESCE(source_url, '') = ? AND title = ?
        """,
        (int(lead_id), source_url, title),
    )
    existing_sig = c.fetchone()
    signal_created = False
    signal_updated = False
    if existing_sig:
        sig_id = int(existing_sig["id"] if isinstance(existing_sig, dict) or hasattr(existing_sig, "keys") else existing_sig[0])
        c.execute(
            """
            UPDATE lead_signals
            SET signal_type = ?, source_name = ?, excerpt = ?, detected_at = ?
            WHERE id = ?
            """,
            (OPEN_INNOVATION_SIGNAL_TYPE, source_name, excerpt, now, sig_id),
        )
        signal_updated = True
    else:
        try:
            c.execute(
                """
                INSERT INTO lead_signals (lead_id, signal_type, source_name, title, excerpt, source_url, detected_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (lead_id, source_url, title) DO UPDATE SET
                    signal_type = EXCLUDED.signal_type,
                    source_name = EXCLUDED.source_name,
                    excerpt = EXCLUDED.excerpt,
                    detected_at = EXCLUDED.detected_at
                """,
                (int(lead_id), OPEN_INNOVATION_SIGNAL_TYPE, source_name, title, excerpt, source_url, now),
            )
        except Exception:
            c.execute(
                """
                INSERT INTO lead_signals (lead_id, signal_type, source_name, title, excerpt, source_url, detected_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (int(lead_id), OPEN_INNOVATION_SIGNAL_TYPE, source_name, title, excerpt, source_url, now),
            )
        signal_created = True

    # Recalibração idempotente de lead_score (+20 apenas na primeira ativação de is_open_innovation)
    if already_oi:
        new_score = min(100, old_score)
        bonus_applied = False
    else:
        new_score = min(100, old_score + 20)
        bonus_applied = True

    lead_cols = _table_columns(conn, "leads")
    if "updated_at" in lead_cols:
        c.execute(
            """
            UPDATE leads
            SET is_open_innovation = 1,
                tipo_dor_lead = 'Dor Explícita',
                lead_score = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (new_score, now, int(lead_id)),
        )
    else:
        c.execute(
            """
            UPDATE leads
            SET is_open_innovation = 1,
                tipo_dor_lead = 'Dor Explícita',
                lead_score = ?
            WHERE id = ?
            """,
            (new_score, int(lead_id)),
        )

    if commit:
        conn.commit()

    return {
        "updated": True,
        "lead_id": int(lead_id),
        "signal_created": signal_created,
        "signal_updated": signal_updated,
        "bonus_applied": bonus_applied,
        "previous_score": old_score,
        "new_score": new_score,
        "is_open_innovation": 1,
        "tipo_dor_lead": "Dor Explícita",
    }


# =============================================================================
# URL, SITEMAP & EXTRAÇÃO HTML ANTI-BOILERPLATE
# =============================================================================
def _normalize_url(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return ""
    # Remover fragmento (#...) e normalizar barra final
    clean_path = parsed.path or "/"
    if clean_path != "/" and clean_path.endswith("/"):
        clean_path = clean_path.rstrip("/")
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), clean_path, "", parsed.query, ""))


def _is_same_root_domain(url: str, root_domain: str) -> bool:
    if not url or not root_domain:
        return False
    host = (urlparse(url).hostname or "").lower().strip(".")
    rd = root_domain.lower().strip(".")
    if host.startswith("www."):
        host = host[4:]
    return host == rd or host.endswith("." + rd)


def is_open_innovation_url(url: str) -> bool:
    """Valida se o URL tem rota/slug de inovação aberta e não é página excluída ou binário."""
    norm = _normalize_url(url)
    if not norm:
        return False
    parsed = urlparse(norm)
    path_low = _strip_accents(parsed.path or "").lower()
    full_low = _strip_accents(f"{parsed.path}?{parsed.query}" if parsed.query else parsed.path).lower()

    if any(path_low.endswith(ext) for ext in _BINARY_EXTENSIONS):
        return False
    if any(seg in path_low for seg in _EXCLUDED_URL_SEGMENTS):
        return False

    all_keywords = OPEN_INNOVATION_URL_KEYWORDS + OPEN_INNOVATION_EXTENDED_KEYWORDS
    for kw in all_keywords:
        # Match por fronteira de segmento/palavra para evitar falsos positivos parciais
        if re.search(rf"(?:^|[/\-_?=&]){re.escape(kw)}(?:$|[/\-_?=&\.])", full_low):
            return True
    return False


def is_open_innovation_anchor(anchor_text: str) -> bool:
    """Valida se o texto âncora de um link interno aponta para inovação aberta / desafios."""
    clean = re.sub(r"\s+", " ", _strip_accents(anchor_text or "")).strip().lower()
    if not clean or len(clean) > 120:
        return False
    for kw in OPEN_INNOVATION_ANCHOR_KEYWORDS:
        if re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", clean):
            return True
    return False


def parse_sitemap_xml(xml_text: str) -> Tuple[List[str], List[str]]:
    """
    Faz parsing de um `sitemap.xml` ou `sitemap_index.xml`.
    Retorna `(page_urls, sub_sitemap_urls)`.
    Tolera namespaces XML arbitrários e faz fallback regex em XML malformado.
    """
    if not xml_text or "<" not in xml_text:
        return [], []

    page_urls: List[str] = []
    sub_sitemaps: List[str] = []
    seen_pages: Set[str] = set()
    seen_subs: Set[str] = set()

    try:
        root = ET.fromstring(xml_text.strip())
        root_tag = root.tag.rsplit("}", 1)[-1].lower()
        if root_tag == "sitemapindex":
            for child in root:
                if child.tag.rsplit("}", 1)[-1].lower() != "sitemap":
                    continue
                for el in child:
                    if el.tag.rsplit("}", 1)[-1].lower() == "loc" and el.text:
                        u = _normalize_url(el.text)
                        if u and u not in seen_subs:
                            seen_subs.add(u)
                            sub_sitemaps.append(u)
        else:
            for elem in root.iter():
                tag = elem.tag.rsplit("}", 1)[-1].lower()
                if tag == "sitemap":
                    for el in elem:
                        if el.tag.rsplit("}", 1)[-1].lower() == "loc" and el.text:
                            u = _normalize_url(el.text)
                            if u and u not in seen_subs:
                                seen_subs.add(u)
                                sub_sitemaps.append(u)
                elif tag == "url":
                    for el in elem:
                        if el.tag.rsplit("}", 1)[-1].lower() == "loc" and el.text:
                            u = _normalize_url(el.text)
                            if u and u not in seen_pages:
                                seen_pages.add(u)
                                page_urls.append(u)
    except ET.ParseError:
        # Fallback regex em XML malformado (comum em sites corporativos)
        is_index = "<sitemapindex" in xml_text.lower() or "<sitemap>" in xml_text.lower()
        for m in re.finditer(r"<loc>\s*(https?://[^<\s]+)\s*</loc>", xml_text, re.IGNORECASE):
            u = _normalize_url(m.group(1))
            if not u:
                continue
            if is_index and ("sitemap" in u.lower() or u.lower().endswith((".xml", ".xml.gz"))):
                if u not in seen_subs:
                    seen_subs.add(u)
                    sub_sitemaps.append(u)
            else:
                if u not in seen_pages:
                    seen_pages.add(u)
                    page_urls.append(u)

    return page_urls, sub_sitemaps


def _prioritize_sub_sitemaps(sub_sitemaps: Sequence[str], max_sub_sitemaps: int) -> List[str]:
    scored: List[Tuple[int, int, str]] = []
    for idx, u in enumerate(sub_sitemaps):
        low = u.lower()
        if any(tok in low for tok in _SUB_SITEMAP_SKIP_TOKENS):
            continue
        score = 0
        for tok in _SUB_SITEMAP_PRIORITY_TOKENS:
            if tok in low:
                score += 2
        if any(kw in low for kw in ("open-innovation", "innovation", "challenge", "startup")):
            score += 5
        scored.append((-score, idx, u))
    scored.sort()
    return [u for _, _, u in scored[:max_sub_sitemaps]]


def extract_homepage_open_innovation_links(
    html: str,
    base_url: str,
    root_domain: str,
    max_links: int = 8,
) -> List[str]:
    """
    Inspeciona links internos da homepage (header/nav/footer e corpo) à procura de rotas
    ou texto âncora de inovação aberta.
    """
    if not html:
        return []
    soup = BeautifulSoup(html, "html.parser")
    found: List[str] = []
    seen: Set[str] = set()
    base_norm = _normalize_url(base_url)

    # Priorizar links em header/nav/footer, depois restantes âncoras da página
    ordered_anchors = list(soup.select("header a[href], nav a[href], footer a[href]"))
    header_ids = {id(a) for a in ordered_anchors}
    for a in soup.select("a[href]"):
        if id(a) not in header_ids:
            ordered_anchors.append(a)

    for a in ordered_anchors:
        href = str(a.get("href") or "").strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        abs_url = _normalize_url(urljoin(base_url, href))
        if not abs_url or abs_url == base_norm or abs_url in seen:
            continue
        if not _is_same_root_domain(abs_url, root_domain):
            continue

        path_low = _strip_accents(urlparse(abs_url).path or "").lower()
        if any(path_low.endswith(ext) for ext in _BINARY_EXTENSIONS):
            continue
        if any(seg in path_low for seg in _EXCLUDED_URL_SEGMENTS):
            continue

        anchor_txt = a.get_text(" ", strip=True)
        if is_open_innovation_url(abs_url) or is_open_innovation_anchor(anchor_txt):
            seen.add(abs_url)
            found.append(abs_url)
            if len(found) >= max_links:
                break

    return found


def _clean_title_text(raw_title: str) -> str:
    txt = re.sub(r"\s+", " ", (raw_title or "")).strip()
    if not txt:
        return ""
    # Se tiver separador "| Empresa" ou " - Empresa", preferir segmento mais descritivo
    parts = [p.strip() for p in re.split(r"\s+[\|\-\–\—·]\s+", txt) if p.strip()]
    if len(parts) >= 2:
        # Escolher a parte com keywords de inovação aberta ou a primeira parte substantiva
        for p in parts:
            pl = _strip_accents(p).lower()
            if any(kw in pl for kw in _OPEN_INNOVATION_CONTEXT_TERMS):
                txt = p
                break
        else:
            if len(parts[0]) >= 8 and _strip_accents(parts[0]).lower() not in _GENERIC_EXACT_TITLES:
                txt = parts[0]
    return txt[:240].strip()


def is_generic_or_invalid_title(title: str, domain: str = "") -> bool:
    """Rejeita títulos genéricos de homepage, 404, login, cookies, privacidade ou nome nu do domínio."""
    clean = re.sub(r"\s+", " ", (title or "")).strip()
    if len(clean) < 5:
        return True
    low = _strip_accents(clean).lower().strip(" -|:•—–/.,!?")
    if not low or low.isdigit():
        return True
    if low in _GENERIC_EXACT_TITLES:
        return True
    if any(bad in low for bad in _GENERIC_TITLE_SUBSTRINGS):
        return True
    if domain:
        stem = domain.lower().split(".")[0]
        if low in (domain.lower(), stem, f"{stem} group", f"{stem} sa", f"{stem} lda"):
            return True
    return False


def _is_boilerplate_line(line: str) -> bool:
    clean = re.sub(r"\s+", " ", (line or "")).strip()
    if len(clean) < 20:
        return True
    norm = _strip_accents(clean)
    for pat in _BOILERPLATE_LINE_PATTERNS:
        if pat.search(norm):
            return True
    # Sopa de navegação (muitos separadores ou excesso de palavras soltas sem pontuação)
    if clean.count("|") >= 3 or clean.count("•") >= 3 or clean.count("»") >= 3:
        return True
    return False


def _has_open_innovation_and_technical_substance(text: str, title: str = "", url: str = "") -> bool:
    """
    Exige conteúdo substantivo (>= 80 chars) relacionado com inovação aberta / desafios /
    parcerias / tecnologia / sustentabilidade / materiais / embalagens / química.
    """
    clean = re.sub(r"\s+", " ", (text or "")).strip()
    if len(clean) < 80:
        return False

    norm_text = _strip_accents(clean).lower()
    norm_all = _strip_accents(f"{title} {clean}").lower()

    oi_hits = {t for t in _OPEN_INNOVATION_CONTEXT_TERMS if t in norm_all}
    tech_hits = {t for t in _TECHNICAL_DOMAIN_TERMS if t in norm_all}

    # Rejeitar marketing genérico sem nenhum sinal técnico nem de chamamento/desafio
    if _MARKETING_FLUFF_ONLY_RE.search(norm_text) and not oi_hits and len(tech_hits) < 2:
        return False

    # Exigir pelo menos 1 marcador de inovação aberta/desafio/parceria E 1 marcador técnico/setorial
    # (ou URL explicitamente de inovação aberta + >= 2 marcadores técnicos no corpo)
    if oi_hits and tech_hits:
        return True
    if url and is_open_innovation_url(url) and len(tech_hits) >= 2:
        return True
    return False


def clean_and_validate_excerpt(text: str, title: str = "", url: str = "") -> Optional[str]:
    """Limpa linhas de boilerplate de um texto livre e valida substância >= 80 chars."""
    if not text:
        return None
    raw_segments = [s.strip() for s in re.split(r"[\r\n]+|(?<=[\.\!\?])\s+", text) if s.strip()]
    kept: List[str] = []
    seen_low: Set[str] = set()
    for seg in raw_segments:
        if _is_boilerplate_line(seg):
            continue
        low = seg.lower()
        if low in seen_low:
            continue
        seen_low.add(low)
        kept.append(seg)

    combined = re.sub(r"\s+", " ", " ".join(kept)).strip()
    if not _has_open_innovation_and_technical_substance(combined, title=title, url=url):
        return None
    return combined[:700]


def extract_clean_challenge_from_html(
    html: str,
    url: str,
    domain: str = "",
    source_name: str = SOURCE_NAME_WEBSITE,
    country: str = "PT",
    lead_id: Optional[int] = None,
    discovery_method: str = "homepage_link",
) -> Optional[Dict[str, Any]]:
    """
    Extrai título real e excerto técnico de uma página HTML candidata, aplicando filtro
    anti-boilerplate rigoroso (remove `<nav>`, `<header>`, `<footer>`, `<script>`, `<style>`,
    banners de cookies, menus, copyright e marketing genérico).
    """
    if not html or len(html) < 80:
        return None

    soup = BeautifulSoup(html, "html.parser")

    # 1. Extrair título candidato ANTES de remover elementos estruturais (para ler <title>/og:title)
    title_candidates: List[str] = []
    main_container = soup.find("main") or soup.find("article") or soup.find(attrs={"role": "main"})
    if main_container:
        h1_main = main_container.find("h1")
        if h1_main:
            title_candidates.append(h1_main.get_text(" ", strip=True))
    for h1 in soup.find_all("h1")[:3]:
        # Ignorar h1 dentro de nav/header se houver outros candidatos
        if h1.find_parent(["nav", "footer"]):
            continue
        title_candidates.append(h1.get_text(" ", strip=True))

    og_title = soup.find("meta", attrs={"property": "og:title"}) or soup.find("meta", attrs={"name": "twitter:title"})
    if og_title and og_title.get("content"):
        title_candidates.append(str(og_title.get("content")))

    if soup.title and soup.title.string:
        title_candidates.append(soup.title.string)

    if main_container:
        h2_main = main_container.find("h2")
        if h2_main:
            title_candidates.append(h2_main.get_text(" ", strip=True))

    selected_title = ""
    for raw_t in title_candidates:
        cleaned_t = _clean_title_text(raw_t)
        if not is_generic_or_invalid_title(cleaned_t, domain=domain):
            selected_title = cleaned_t
            break

    if not selected_title:
        return None

    # 2. Filtro anti-boilerplate rigoroso na árvore DOM
    for noise_tag in soup.find_all(
        [
            "script", "style", "noscript", "svg", "iframe", "canvas",
            "video", "audio", "nav", "header", "footer", "aside",
            "form", "button", "select", "option", "input", "textarea",
            "template", "dialog", "menu",
        ]
    ):
        noise_tag.decompose()

    # Remover banners de cookies, menus, modais, widgets e barras legais por class/id/role
    to_remove = []
    for tag in soup.find_all(True):
        if tag.name in ("html", "body", "main", "article"):
            continue
        attr_tokens: List[str] = []
        if tag.get("id"):
            attr_tokens.append(str(tag.get("id")))
        cls = tag.get("class")
        if isinstance(cls, list):
            attr_tokens.extend(str(x) for x in cls)
        elif cls:
            attr_tokens.append(str(cls))
        if tag.get("role"):
            attr_tokens.append(str(tag.get("role")))
        if tag.get("aria-label"):
            attr_tokens.append(str(tag.get("aria-label")))
        attr_blob = " ".join(attr_tokens)
        if attr_blob and _BOILERPLATE_ATTR_RE.search(attr_blob):
            to_remove.append(tag)
    for tag in to_remove:
        if tag.parent is not None:
            tag.decompose()

    # 3. Extrair blocos de conteúdo substantivo preferindo <main>/<article>
    content_root = (
        soup.find("main")
        or soup.find("article")
        or soup.find(attrs={"role": "main"})
        or soup.body
        or soup
    )

    def _collect_blocks(root_el: Any) -> List[str]:
        blocks: List[str] = []
        seen_b: Set[str] = set()
        for el in root_el.find_all(["p", "li", "h2", "h3", "blockquote", "dd"]):
            txt = re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip()
            if not txt or _is_boilerplate_line(txt):
                continue
            low = txt.lower()
            if low in seen_b:
                continue
            seen_b.add(low)
            blocks.append(txt)
        if len(" ".join(blocks)) < 80:
            # Fallback para páginas que usam <div> sem <p>
            fallback_txt = root_el.get_text("\n", strip=True)
            for line in fallback_txt.splitlines():
                txt = re.sub(r"\s+", " ", line).strip()
                if not txt or _is_boilerplate_line(txt):
                    continue
                low = txt.lower()
                if low in seen_b:
                    continue
                seen_b.add(low)
                blocks.append(txt)
        return blocks

    blocks = _collect_blocks(content_root)
    if len(" ".join(blocks)) < 80 and content_root is not (soup.body or soup):
        blocks = _collect_blocks(soup.body or soup)

    if not blocks:
        return None

    # Priorizar blocos ricos em termos de inovação aberta e substância técnica
    def _block_priority(blk: str) -> Tuple[int, int]:
        nl = _strip_accents(blk).lower()
        oi_c = sum(1 for t in _OPEN_INNOVATION_CONTEXT_TERMS if t in nl)
        tech_c = sum(1 for t in _TECHNICAL_DOMAIN_TERMS if t in nl)
        return (oi_c * 3 + tech_c * 2, min(len(blk), 260))

    # Manter ordem natural dos blocos mais relevantes até ~650 chars
    indexed = list(enumerate(blocks))
    top_indices = {
        idx
        for idx, _ in sorted(indexed, key=lambda pair: _block_priority(pair[1]), reverse=True)[:6]
    }
    ordered_selected = [blk for idx, blk in indexed if idx in top_indices]
    excerpt = re.sub(r"\s+", " ", " ".join(ordered_selected)).strip()

    if not _has_open_innovation_and_technical_substance(excerpt, title=selected_title, url=url):
        return None

    return {
        "signal_type": OPEN_INNOVATION_SIGNAL_TYPE,
        "source_name": source_name,
        "title": selected_title,
        "excerpt": excerpt[:700],
        "source_url": _normalize_url(url) or url,
        "country": (country or "PT").strip().upper(),
        "lead_id": lead_id,
        "domain": domain,
        "discovery_method": discovery_method,
    }


# =============================================================================
# CRAWLER ASSÍNCRONO DE SITEMAPS & WEBSITES CORPORATIVOS
# =============================================================================
async def _async_get_with_retry(
    client: httpx.AsyncClient,
    url: str,
    *,
    retries: int = 1,
    retry_delay: float = 0.25,
) -> Optional[httpx.Response]:
    """Efetua GET assíncrono com retry gracioso em erros transitórios / 429 / 503."""
    attempts = max(1, retries + 1)
    for attempt in range(attempts):
        try:
            resp = await client.get(url)
            if resp.status_code in (429, 502, 503, 504) and attempt + 1 < attempts:
                if retry_delay > 0:
                    await asyncio.sleep(retry_delay * (attempt + 1))
                continue
            return resp
        except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError):
            if attempt + 1 < attempts:
                if retry_delay > 0:
                    await asyncio.sleep(retry_delay * (attempt + 1))
                continue
            return None
        except Exception:
            return None
    return None


def _decode_sitemap_response(resp: httpx.Response) -> str:
    content = (resp.content or b"")[:5_000_000]
    if content[:2] == b"\x1f\x8b":
        try:
            content = gzip.decompress(content)[:5_000_000]
        except Exception:
            return ""
    try:
        return content.decode(resp.encoding or "utf-8", errors="replace")
    except Exception:
        return content.decode("utf-8", errors="replace")


async def crawl_domain_open_innovation(
    domain: str,
    client: httpx.AsyncClient,
    *,
    country: str = "PT",
    lead_id: Optional[int] = None,
    db_path: Optional[str] = None,
    force_refresh: bool = False,
    cache_ttl_days: int = 14,
    max_sub_sitemaps: int = 5,
    max_candidate_pages: int = 5,
    retry_delay: float = 0.25,
) -> Dict[str, Any]:
    """
    Varre um domínio validado à procura de desafios de inovação aberta:
      1. Verifica cache SQL (`open_innovation_site_v1`) para skip imediato.
      2. Tenta `/sitemap.xml` e `/sitemap_index.xml` (com sub-sitemaps XML).
      3. Inspeciona links internos da homepage (header/nav/footer).
      4. Extrai título e excerto anti-boilerplate de cada página candidata (HTTP 200 HTML).
      5. Grava resultado em cache e regista métrica em `api_usage_logs`.
    """
    root_domain = normalize_root_domain(domain)
    norm_country = (country or "PT").strip().upper()
    if not root_domain or is_third_party_website(f"https://{root_domain}"):
        return {
            "domain": root_domain or domain,
            "country": norm_country,
            "lead_id": lead_id,
            "status": "invalid_domain",
            "cache_hit": False,
            "sitemap_accessible": False,
            "candidate_urls": [],
            "challenges": [],
        }

    if not force_refresh:
        cached = get_cached(
            OPEN_INNOVATION_CACHE_NAMESPACE,
            root_domain,
            ttl_days=cache_ttl_days,
            db_path=db_path,
        )
        if isinstance(cached, dict) and "challenges" in cached:
            log_api_usage(
                "open_innovation_crawler",
                "sitemap_scan",
                cache_hit=True,
                credits_used=0,
                query_text=root_domain,
                db_path=db_path,
            )
            hydrated_challenges = [
                {
                    **ch,
                    "country": norm_country,
                    "lead_id": lead_id,
                    "domain": root_domain,
                }
                for ch in (cached.get("challenges") or [])
            ]
            return {
                "domain": root_domain,
                "country": norm_country,
                "lead_id": lead_id,
                "status": cached.get("status", "ok"),
                "cache_hit": True,
                "sitemap_accessible": bool(cached.get("sitemap_accessible", False)),
                "candidate_urls": list(cached.get("candidate_urls") or []),
                "challenges": hydrated_challenges,
            }

    base_url = f"https://{root_domain}"
    sitemap_accessible = False
    candidate_sources: Dict[str, Tuple[str, str]] = {}  # url -> (source_name, discovery_method)

    # ------------------------------------------------------------------
    # (a) Sitemaps: /sitemap.xml e /sitemap_index.xml (+ sub-sitemaps XML)
    # ------------------------------------------------------------------
    sub_sitemaps_queue: List[str] = []
    for sm_path in ("/sitemap.xml", "/sitemap_index.xml"):
        sm_url = f"{base_url}{sm_path}"
        resp = await _async_get_with_retry(client, sm_url, retries=1, retry_delay=retry_delay)
        if not resp or resp.status_code != 200:
            continue
        xml_text = _decode_sitemap_response(resp)
        if "<urlset" not in xml_text.lower() and "<sitemapindex" not in xml_text.lower() and "<loc>" not in xml_text.lower():
            continue
        sitemap_accessible = True
        page_urls, sub_urls = parse_sitemap_xml(xml_text)
        for pu in page_urls:
            if _is_same_root_domain(pu, root_domain) and is_open_innovation_url(pu):
                candidate_sources.setdefault(pu, (SOURCE_NAME_SITEMAP, "sitemap"))
        for su in sub_urls:
            if _is_same_root_domain(su, root_domain) and su not in sub_sitemaps_queue:
                sub_sitemaps_queue.append(su)
        if candidate_sources or sub_sitemaps_queue:
            break

    if sub_sitemaps_queue and len(candidate_sources) < max_candidate_pages:
        selected_subs = _prioritize_sub_sitemaps(sub_sitemaps_queue, max_sub_sitemaps=max_sub_sitemaps)
        for sub_url in selected_subs:
            sub_resp = await _async_get_with_retry(client, sub_url, retries=1, retry_delay=retry_delay)
            if not sub_resp or sub_resp.status_code != 200:
                continue
            sub_xml = _decode_sitemap_response(sub_resp)
            sub_pages, _ = parse_sitemap_xml(sub_xml)
            for pu in sub_pages:
                if _is_same_root_domain(pu, root_domain) and is_open_innovation_url(pu):
                    candidate_sources.setdefault(pu, (SOURCE_NAME_SITEMAP, "sitemap"))
            if len(candidate_sources) >= max_candidate_pages * 2:
                break

    # ------------------------------------------------------------------
    # (b) Homepage internal links (header/nav/footer + corpo)
    # ------------------------------------------------------------------
    home_resp = await _async_get_with_retry(client, f"{base_url}/", retries=1, retry_delay=retry_delay)
    if home_resp is None and not sitemap_accessible:
        # Fallback para www.<domain> caso o domínio nu não resolva em DNS/TLS
        www_base = f"https://www.{root_domain}"
        home_resp = await _async_get_with_retry(client, f"{www_base}/", retries=0, retry_delay=0.0)
        if home_resp is not None:
            www_subs: List[str] = []
            for sm_path in ("/sitemap.xml", "/sitemap_index.xml"):
                sm_resp = await _async_get_with_retry(client, f"{www_base}{sm_path}", retries=0, retry_delay=0.0)
                if sm_resp and sm_resp.status_code == 200:
                    xml_text = _decode_sitemap_response(sm_resp)
                    if "<urlset" in xml_text.lower() or "<sitemapindex" in xml_text.lower() or "<loc>" in xml_text.lower():
                        sitemap_accessible = True
                        page_urls, sub_urls = parse_sitemap_xml(xml_text)
                        for pu in page_urls:
                            if _is_same_root_domain(pu, root_domain) and is_open_innovation_url(pu):
                                candidate_sources.setdefault(pu, (SOURCE_NAME_SITEMAP, "sitemap"))
                        for su in sub_urls:
                            if _is_same_root_domain(su, root_domain) and su not in www_subs:
                                www_subs.append(su)
                        if candidate_sources or www_subs:
                            break
            if www_subs and len(candidate_sources) < max_candidate_pages:
                for sub_url in _prioritize_sub_sitemaps(www_subs, max_sub_sitemaps=max_sub_sitemaps):
                    sub_resp = await _async_get_with_retry(client, sub_url, retries=0, retry_delay=0.0)
                    if not sub_resp or sub_resp.status_code != 200:
                        continue
                    sub_pages, _ = parse_sitemap_xml(_decode_sitemap_response(sub_resp))
                    for pu in sub_pages:
                        if _is_same_root_domain(pu, root_domain) and is_open_innovation_url(pu):
                            candidate_sources.setdefault(pu, (SOURCE_NAME_SITEMAP, "sitemap"))
                    if len(candidate_sources) >= max_candidate_pages * 2:
                        break
    if home_resp and home_resp.status_code == 200:
        ctype = (home_resp.headers.get("content-type") or "").lower()
        if not ctype or "html" in ctype or "xhtml" in ctype:
            home_links = extract_homepage_open_innovation_links(
                home_resp.text,
                str(home_resp.url or f"{base_url}/"),
                root_domain,
                max_links=max_candidate_pages,
            )
            for hl in home_links:
                candidate_sources.setdefault(hl, (SOURCE_NAME_WEBSITE, "homepage_link"))

    # ------------------------------------------------------------------
    # (c) Extrair e validar páginas candidatas (HTTP 200 HTML)
    # ------------------------------------------------------------------
    ordered_candidates = list(candidate_sources.items())[:max_candidate_pages]
    challenges: List[Dict[str, Any]] = []
    seen_title_keys: Set[str] = set()

    for cand_url, (src_name, disc_method) in ordered_candidates:
        page_resp = await _async_get_with_retry(client, cand_url, retries=1, retry_delay=retry_delay)
        if not page_resp or page_resp.status_code != 200:
            continue
        ctype = (page_resp.headers.get("content-type") or "").lower()
        if ctype and "html" not in ctype and "xhtml" not in ctype:
            continue
        final_url = _normalize_url(str(page_resp.url or cand_url)) or cand_url
        if not _is_same_root_domain(final_url, root_domain):
            continue
        extracted = extract_clean_challenge_from_html(
            page_resp.text,
            url=final_url,
            domain=root_domain,
            source_name=src_name,
            country=norm_country,
            lead_id=lead_id,
            discovery_method=disc_method,
        )
        if not extracted:
            continue
        tkey = _strip_accents(extracted["title"]).lower()
        if tkey in seen_title_keys:
            continue
        seen_title_keys.add(tkey)
        challenges.append(extracted)
        if len(challenges) >= 3:
            break

    status = "found" if challenges else ("no_match" if (sitemap_accessible or home_resp) else "unreachable")
    cache_payload = {
        "domain": root_domain,
        "status": status,
        "sitemap_accessible": sitemap_accessible,
        "candidate_urls": [u for u, _ in ordered_candidates],
        "challenges": [
            {
                "signal_type": ch["signal_type"],
                "source_name": ch["source_name"],
                "title": ch["title"],
                "excerpt": ch["excerpt"],
                "source_url": ch["source_url"],
                "discovery_method": ch["discovery_method"],
            }
            for ch in challenges
        ],
    }
    set_cached(OPEN_INNOVATION_CACHE_NAMESPACE, root_domain, cache_payload, db_path=db_path)
    log_api_usage(
        "open_innovation_crawler",
        "sitemap_scan",
        cache_hit=False,
        credits_used=0,
        query_text=root_domain,
        db_path=db_path,
    )

    return {
        "domain": root_domain,
        "country": norm_country,
        "lead_id": lead_id,
        "status": status,
        "cache_hit": False,
        "sitemap_accessible": sitemap_accessible,
        "candidate_urls": [u for u, _ in ordered_candidates],
        "challenges": challenges,
    }


async def crawl_domains_for_open_innovation(
    leads: Sequence[Dict[str, Any]],
    *,
    max_concurrency: int = 10,
    db_path: Optional[str] = None,
    force_refresh: bool = False,
    cache_ttl_days: int = 14,
    max_sub_sitemaps: int = 5,
    max_candidate_pages: int = 5,
    retry_delay: float = 0.25,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> Dict[str, Any]:
    """
    Executa varredura assíncrona concorrente (limitada por semáforo) sobre os domínios
    validados de uma lista de leads.
    """
    # Agrupar leads por domínio raiz para evitar pedidos duplicados ao mesmo domínio
    domain_to_leads: Dict[str, List[Dict[str, Any]]] = {}
    for lead in leads:
        raw_web = str(lead.get("website") or lead.get("domain") or "").strip()
        dom = normalize_root_domain(raw_web)
        if not dom or is_third_party_website(raw_web or f"https://{dom}"):
            continue
        domain_to_leads.setdefault(dom, []).append(dict(lead))

    sem = asyncio.Semaphore(max(1, int(max_concurrency)))
    results_by_domain: Dict[str, Dict[str, Any]] = {}

    client_kwargs: Dict[str, Any] = {
        "headers": DEFAULT_HTTP_HEADERS,
        "timeout": DEFAULT_HTTP_TIMEOUT,
        "follow_redirects": True,
        "limits": httpx.Limits(
            max_connections=max(10, int(max_concurrency) * 2),
            max_keepalive_connections=max(5, int(max_concurrency)),
        ),
    }
    if transport is not None:
        client_kwargs["transport"] = transport

    async with httpx.AsyncClient(**client_kwargs) as client:
        async def _worker(dom: str, grouped_leads: List[Dict[str, Any]]) -> Tuple[str, Dict[str, Any]]:
            primary = grouped_leads[0]
            async with sem:
                res = await crawl_domain_open_innovation(
                    dom,
                    client,
                    country=str(primary.get("country") or "PT").strip().upper(),
                    lead_id=primary.get("id"),
                    db_path=db_path,
                    force_refresh=force_refresh,
                    cache_ttl_days=cache_ttl_days,
                    max_sub_sitemaps=max_sub_sitemaps,
                    max_candidate_pages=max_candidate_pages,
                    retry_delay=retry_delay,
                )
                return dom, res

        tasks = [_worker(dom, grp) for dom, grp in domain_to_leads.items()]
        for dom, res in await asyncio.gather(*tasks):
            results_by_domain[dom] = res

    all_challenges: List[Dict[str, Any]] = []
    domains_cache_hit = 0
    domains_with_sitemap = 0
    domains_with_challenges = 0
    unmatched_leads: List[Dict[str, Any]] = []

    for dom, grp in domain_to_leads.items():
        res = results_by_domain[dom]
        if res.get("cache_hit"):
            domains_cache_hit += 1
        if res.get("sitemap_accessible"):
            domains_with_sitemap += 1
        dom_challenges = res.get("challenges") or []
        if dom_challenges:
            domains_with_challenges += 1
            for lead in grp:
                lid = lead.get("id")
                ctry = str(lead.get("country") or "PT").strip().upper()
                for ch in dom_challenges:
                    all_challenges.append(
                        {
                            **ch,
                            "lead_id": lid,
                            "country": ctry,
                            "domain": dom,
                        }
                    )
        else:
            for lead in grp:
                unmatched_leads.append(
                    {
                        **lead,
                        "_domain": dom,
                        "_sitemap_accessible": bool(res.get("sitemap_accessible")),
                    }
                )

    return {
        "domains_scanned": len(domain_to_leads),
        "domains_cache_hit": domains_cache_hit,
        "domains_with_sitemap": domains_with_sitemap,
        "domains_with_challenges": domains_with_challenges,
        "challenges": all_challenges,
        "unmatched_leads": unmatched_leads,
        "results_by_domain": results_by_domain,
    }


# =============================================================================
# FALLBACK CIRÚRGICO COM GOOGLE CSE (QUOTA GRATUITA <= 80 REQ/DIA, ZERO SERPER)
# =============================================================================
def build_cse_open_innovation_query(domain: str) -> str:
    """Constrói a query cirúrgica obrigatória para Google CSE."""
    dom = normalize_root_domain(domain) or domain.strip().lower()
    return f'site:{dom} ("open innovation" OR "challenge" OR "reto" OR "desafio")'


def _fetch_cse_page_html_sync(
    url: str,
    transport: Optional[httpx.BaseTransport] = None,
) -> Optional[str]:
    try:
        kwargs: Dict[str, Any] = {
            "headers": DEFAULT_HTTP_HEADERS,
            "timeout": DEFAULT_HTTP_TIMEOUT,
            "follow_redirects": True,
        }
        if transport is not None:
            kwargs["transport"] = transport
        with httpx.Client(**kwargs) as client:
            resp = client.get(url)
            if resp.status_code != 200:
                return None
            ctype = (resp.headers.get("content-type") or "").lower()
            if ctype and "html" not in ctype and "xhtml" not in ctype:
                return None
            return resp.text
    except Exception:
        return None


def run_cse_open_innovation_fallback(
    leads: Sequence[Dict[str, Any]],
    daily_cap: int = CSE_OPEN_INNOVATION_DAILY_CAP,
    *,
    db_path: Optional[str] = None,
    countries: Sequence[str] = ("PT", "ES", "CH"),
    min_tier1_score: int = 80,
    fetch_page_details: bool = True,
    use_serper: bool = False,
    transport: Optional[httpx.BaseTransport] = None,
) -> Dict[str, Any]:
    """
    Fallback cirúrgico com Google CSE para empresas Tier 1 (`lead_score >= 80`, PT/ES/CH)
    onde o crawler direto não acedeu ao sitemap ou não encontrou página de inovação aberta.

    Garantias:
    - ZERO chamadas a Serper.dev (`use_serper=False` obrigatório).
    - Teto estrito diário `<= 80` req/dia (via `get_daily_api_usage_count("google_cse")`).
    - Se `GOOGLE_CSE_API_KEY` ou `GOOGLE_CSE_CX` não existirem no ambiente, devolve
      graciosamente `status="not_configured"` sem erro.
    """
    if use_serper:
        raise ValueError("Serper.dev está estritamente proibido (use_serper=False obrigatório).")

    effective_cap = min(max(0, int(daily_cap)), CSE_OPEN_INNOVATION_DAILY_CAP)
    cse_key = os.environ.get("GOOGLE_CSE_API_KEY", "").strip()
    cse_cx = os.environ.get("GOOGLE_CSE_CX", "").strip()
    quota_before = get_daily_api_usage_count("google_cse", db_path=db_path)

    if not (cse_key and cse_cx):
        return {
            "status": "not_configured",
            "queried": 0,
            "live_requests": 0,
            "cache_hits": 0,
            "quota_used_before": quota_before,
            "quota_used_after": quota_before,
            "daily_cap": effective_cap,
            "skipped_quota": 0,
            "challenges": [],
        }

    allowed_countries = {str(c).strip().upper() for c in countries if str(c).strip()}
    # Filtrar estritamente empresas Tier 1 dos países-alvo com domínio corporativo válido
    eligible: List[Tuple[str, Dict[str, Any]]] = []
    seen_domains: Set[str] = set()
    sorted_leads = sorted(
        leads,
        key=lambda x: (-int(x.get("lead_score") or 0), int(x.get("id") or 0)),
    )
    for lead in sorted_leads:
        ctry = str(lead.get("country") or "PT").strip().upper()
        score = int(lead.get("lead_score") or 0)
        if ctry not in allowed_countries or score < int(min_tier1_score):
            continue
        raw_web = str(lead.get("_domain") or lead.get("website") or lead.get("domain") or "").strip()
        dom = normalize_root_domain(raw_web)
        if not dom or dom in seen_domains or is_third_party_website(raw_web or f"https://{dom}"):
            continue
        seen_domains.add(dom)
        eligible.append((dom, dict(lead)))

    queried = 0
    live_requests = 0
    cache_hits = 0
    skipped_quota = 0
    challenges: List[Dict[str, Any]] = []
    cap_reached = False

    for dom, lead in eligible:
        used_now = get_daily_api_usage_count("google_cse", db_path=db_path)
        if used_now >= effective_cap:
            cap_reached = True
            skipped_quota += 1
            continue

        ctry = str(lead.get("country") or "PT").strip().upper()
        gl = ctry.lower() if ctry in ("PT", "ES", "CH") else "pt"
        query = build_cse_open_innovation_query(dom)
        items, cse_status = google_cse_search(query, max_results=5, gl=gl, db_path=db_path)
        queried += 1

        if cse_status == "ok_cse_cached":
            cache_hits += 1
        elif cse_status == "ok_cse":
            live_requests += 1
        elif cse_status == "cse_daily_limit_reached":
            cap_reached = True
            skipped_quota += 1
            continue
        elif cse_status == "no_credentials":
            return {
                "status": "not_configured",
                "queried": queried,
                "live_requests": live_requests,
                "cache_hits": cache_hits,
                "quota_used_before": quota_before,
                "quota_used_after": get_daily_api_usage_count("google_cse", db_path=db_path),
                "daily_cap": effective_cap,
                "skipped_quota": skipped_quota,
                "challenges": challenges,
            }
        else:
            continue

        for hit in items:
            link = _normalize_url(str(hit.get("link") or ""))
            if not link or not _is_same_root_domain(link, dom):
                continue
            path_low = _strip_accents(urlparse(link).path or "").lower()
            if any(path_low.endswith(ext) for ext in _BINARY_EXTENSIONS):
                continue
            if any(seg in path_low for seg in _EXCLUDED_URL_SEGMENTS):
                continue

            extracted: Optional[Dict[str, Any]] = None
            if fetch_page_details:
                page_html = _fetch_cse_page_html_sync(link, transport=transport)
                if page_html:
                    extracted = extract_clean_challenge_from_html(
                        page_html,
                        url=link,
                        domain=dom,
                        source_name=SOURCE_NAME_WEBSITE,
                        country=ctry,
                        lead_id=lead.get("id"),
                        discovery_method="google_cse",
                    )

            if not extracted:
                hit_title = _clean_title_text(str(hit.get("title") or ""))
                hit_snippet = str(hit.get("snippet") or "").strip()
                if not is_generic_or_invalid_title(hit_title, domain=dom):
                    clean_ex = clean_and_validate_excerpt(hit_snippet, title=hit_title, url=link)
                    if clean_ex:
                        extracted = {
                            "signal_type": OPEN_INNOVATION_SIGNAL_TYPE,
                            "source_name": SOURCE_NAME_WEBSITE,
                            "title": hit_title,
                            "excerpt": clean_ex,
                            "source_url": link,
                            "country": ctry,
                            "lead_id": lead.get("id"),
                            "domain": dom,
                            "discovery_method": "google_cse",
                        }

            if extracted:
                challenges.append(extracted)
                break  # 1 desafio cirúrgico principal por empresa no fallback CSE

    quota_after = get_daily_api_usage_count("google_cse", db_path=db_path)
    status = "quota_cap_reached" if cap_reached and not challenges else ("ok_partial_quota" if cap_reached else "ok")
    return {
        "status": status,
        "queried": queried,
        "live_requests": live_requests,
        "cache_hits": cache_hits,
        "quota_used_before": quota_before,
        "quota_used_after": quota_after,
        "daily_cap": effective_cap,
        "skipped_quota": skipped_quota,
        "challenges": challenges,
    }


# =============================================================================
# ORQUESTRADOR PRINCIPAL (PRONTO PARA AGENTE 4)
# =============================================================================
def _run_coro_sync(coro: Any) -> Any:
    """Executa uma corrotina mesmo se já existir um event loop ativo no processo."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def scan_indexed_leads_open_innovation(
    countries: Sequence[str] = ("PT", "ES", "CH"),
    min_score: int = 65,
    limit: Optional[int] = None,
    run_cse_fallback: bool = True,
    dry_run: bool = False,
    *,
    db_path: Optional[str] = None,
    max_concurrency: int = 10,
    cse_daily_cap: int = CSE_OPEN_INNOVATION_DAILY_CAP,
    force_refresh: bool = False,
    retry_delay: float = 0.25,
    transport: Optional[httpx.AsyncBaseTransport] = None,
    cse_transport: Optional[httpx.BaseTransport] = None,
    fetch_cse_page_details: bool = True,
) -> Dict[str, Any]:
    """
    Orquestra a deteção de Desafios de Inovação Aberta Ativos nas leads já indexadas
    (PT, ES, CH):
      1. Seleciona leads viáveis com domínio próprio (`lead_score >= min_score`).
      2. Executa o crawler assíncrono (`httpx.AsyncClient` + `BeautifulSoup`) sobre
         sitemaps e homepages com cache `open_innovation_site_v1`.
      3. Opcionalmente executa fallback cirúrgico Google CSE (`<= 80 req/dia`,
         ZERO Serper) nas empresas Tier 1 (`lead_score >= 80`) sem resultado direto.
      4. Persiste sinais e recalibra `leads` (`is_open_innovation=1`,
         `tipo_dor_lead='Dor Explícita'`, `+20` idempotente capped a `100`),
         exceto quando `dry_run=True`.
    """
    target_db = db_path or DB_PATH
    norm_countries = [str(c).strip().upper() for c in countries if str(c).strip()]
    if not norm_countries:
        norm_countries = ["PT", "ES", "CH"]

    conn = get_db_connection(target_db)
    ensure_open_innovation_schema(conn)
    conn.commit()
    c = conn.cursor()

    placeholders = ", ".join("?" for _ in norm_countries)
    sql = f"""
        SELECT id, company_name, UPPER(TRIM(COALESCE(country, 'PT'))) AS country,
               website, lead_score, is_open_innovation, tipo_dor_lead
        FROM leads
        WHERE UPPER(TRIM(COALESCE(country, 'PT'))) IN ({placeholders})
          AND COALESCE(lead_score, 0) >= ?
          AND COALESCE(TRIM(website), '') != ''
        ORDER BY COALESCE(lead_score, 0) DESC, id ASC
    """
    params: List[Any] = list(norm_countries) + [int(min_score)]
    if limit is not None and int(limit) > 0:
        sql += " LIMIT ?"
        params.append(int(limit))

    c.execute(sql, params)
    selected_leads = [dict(r) for r in c.fetchall()]
    conn.close()

    crawl_res = _run_coro_sync(
        crawl_domains_for_open_innovation(
            selected_leads,
            max_concurrency=max_concurrency,
            db_path=target_db,
            force_refresh=force_refresh,
            retry_delay=retry_delay,
            transport=transport,
        )
    )

    direct_challenges: List[Dict[str, Any]] = list(crawl_res.get("challenges") or [])
    unmatched_leads: List[Dict[str, Any]] = list(crawl_res.get("unmatched_leads") or [])

    cse_summary: Dict[str, Any] = {
        "status": "skipped",
        "queried": 0,
        "live_requests": 0,
        "cache_hits": 0,
        "daily_cap": min(max(0, int(cse_daily_cap)), CSE_OPEN_INNOVATION_DAILY_CAP),
        "skipped_quota": 0,
        "challenges": [],
    }
    cse_challenges: List[Dict[str, Any]] = []
    if run_cse_fallback and unmatched_leads:
        cse_summary = run_cse_open_innovation_fallback(
            unmatched_leads,
            daily_cap=cse_daily_cap,
            db_path=target_db,
            countries=norm_countries,
            min_tier1_score=80,
            fetch_page_details=fetch_cse_page_details,
            use_serper=False,
            transport=cse_transport,
        )
        cse_challenges = list(cse_summary.get("challenges") or [])

    all_challenges = direct_challenges + cse_challenges
    leads_updated_ids: Set[int] = set()
    signals_persisted = 0
    by_country: Dict[str, int] = {cc: 0 for cc in norm_countries}

    for ch in all_challenges:
        cc = str(ch.get("country") or "PT").strip().upper()
        by_country[cc] = by_country.get(cc, 0) + 1

    if not dry_run and all_challenges:
        conn = get_db_connection(target_db)
        ensure_open_innovation_schema(conn)
        for ch in all_challenges:
            lid = ch.get("lead_id")
            if lid is None:
                continue
            pres = persist_open_innovation_challenge(conn, int(lid), ch, commit=False)
            if pres.get("updated"):
                leads_updated_ids.add(int(lid))
                if pres.get("signal_created") or pres.get("signal_updated"):
                    signals_persisted += 1
        conn.commit()
        conn.close()

    return {
        "status": "ok",
        "dry_run": bool(dry_run),
        "countries": norm_countries,
        "min_score": int(min_score),
        "leads_selected": len(selected_leads),
        "domains_scanned": int(crawl_res.get("domains_scanned") or 0),
        "domains_cache_hit": int(crawl_res.get("domains_cache_hit") or 0),
        "domains_with_sitemap": int(crawl_res.get("domains_with_sitemap") or 0),
        "domains_with_challenges": int(crawl_res.get("domains_with_challenges") or 0),
        "challenges_found_direct": len(direct_challenges),
        "challenges_found_cse": len(cse_challenges),
        "challenges_total": len(all_challenges),
        "leads_updated": len(leads_updated_ids),
        "signals_persisted": signals_persisted,
        "by_country": by_country,
        "cse_fallback": {k: v for k, v in cse_summary.items() if k != "challenges"},
        "challenges": all_challenges,
    }


__all__ = [
    "OPEN_INNOVATION_SIGNAL_TYPE",
    "OPEN_INNOVATION_CACHE_NAMESPACE",
    "CSE_OPEN_INNOVATION_DAILY_CAP",
    "SOURCE_NAME_SITEMAP",
    "SOURCE_NAME_WEBSITE",
    "OPEN_INNOVATION_URL_KEYWORDS",
    "ensure_open_innovation_schema",
    "persist_open_innovation_challenge",
    "is_open_innovation_url",
    "is_open_innovation_anchor",
    "parse_sitemap_xml",
    "extract_homepage_open_innovation_links",
    "is_generic_or_invalid_title",
    "clean_and_validate_excerpt",
    "extract_clean_challenge_from_html",
    "crawl_domain_open_innovation",
    "crawl_domains_for_open_innovation",
    "build_cse_open_innovation_query",
    "run_cse_open_innovation_fallback",
    "scan_indexed_leads_open_innovation",
]
