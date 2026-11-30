"""
Conectores Diretos de Portais de Inovação Aberta & EEN (PT, ES, CH) — Science 351.

Arquitetura 100% direta (ZERO chamadas a Serper.dev), com cache SQL obrigatória
(`scientific_engine.cache.get_cached` / `set_cached` / `log_api_usage`), timeouts curtos
(`<= 10s`), tratamento resiliente de erros de rede/TLS e filtro anti-boilerplate rigoroso:

1. Enterprise Europe Network (EEN):
   - Extrai Technology Requests (`TRPT*`, `TRES*`, `TRCH*`) e R&D Requests (`RDRPT*`, `RDRES*`, `RDRCH*`)
     diretamente do portal público `een.ec.europa.eu/partnering-opportunities`, filtrados para
     materiais, química, polímeros, revestimentos, embalagens, têxteis técnicos e bioeconomia.
2. Ecossistema Suíça (CH):
   - Innosuisse Innovation Boosters (`innosuisse.admin.ch`, `futurefoodfarming.org`,
     `ibfashionandlifestyle.ch`, `cdr-booster.ch`, `swissfoodresearch.ch`,
     `circular-economy-switzerland.ch`), Kickstart Innovation (excluindo retalho puro)
     e MassChallenge Switzerland.
3. Ecossistema Espanha (ES):
   - TheCircularLab (Ecoembes), Packnet, SusChem-España (incl. InnogetCloud Marketplace),
     Materplat e Food for Life-Spain / FIAB.
4. Ecossistema Portugal (PT):
   - ANI / Born from Knowledge e portais corporativos de inovação aberta de grupos industriais
     portugueses (Bondalti, Corticeira Amorim, The Navigator Company / RAIZ, Sonae Arauco,
     Simoldes, Sogrape, BA Glass, Logoplaste, Hovione).
5. Match Automático, Porta de Admissão Industrial & Persistência:
   - Match canónico com `leads` existentes (domínio raiz, nome canónico ou país + tokens nucleares).
   - Criação de novas leads estritamente sujeita a `quality_gates.evaluate_industrial_admission`
     + bloqueio explícito de associações, portais, centros tecnológicos, universidades e retalho puro.
   - Desafios anónimos (ex.: `TRCH*` EEN) ou temáticos sem empresa promotora explícita são
     guardados em `unmatched_portal_challenges` sem poluir a tabela `leads`.
   - Upsert idempotente de sinal `Desafio de Inovação Aberta Ativo`, `leads.is_open_innovation = 1`,
     `tipo_dor_lead = 'Dor Explícita'` e bónus `+20` em `lead_score` (capped em `100`, idempotente).
"""
from __future__ import annotations

from datetime import datetime, timezone
import html as html_lib
import re
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import quote, urljoin, urlparse
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup
import httpx

from country_rules import get_tax_incentive_rule, normalize_iso_country_code as normalize_country_code
from db_core import get_db_connection
from scientific_engine.cache import get_cached, log_api_usage, set_cached
from scientific_engine.config import DB_PATH
from .classifier import SECTOR_TEMPLATES
from .enrichment import _extract_domain, _strip_accents
from .pain_maturity import PAIN_MATURITY_EXPLICIT
from .quality_gates import (
    evaluate_industrial_admission,
    find_canonical_duplicate,
    is_third_party_website,
    normalize_canonical_company_name,
    normalize_root_domain,
)

# =============================================================================
# CONTRATO PARTILHADO & CONSTANTES GLOBAIS
# =============================================================================
OPEN_INNOVATION_SIGNAL_TYPE = "Desafio de Inovação Aberta Ativo"
DEFAULT_HTTP_TIMEOUT = 8.0
MAX_HTTP_TIMEOUT = 10.0
DEFAULT_CACHE_TTL_DAYS = 3

PORTAL_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

DEFAULT_HEADERS: Dict[str, str] = {
    "User-Agent": PORTAL_USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.7",
    "Accept-Language": "en-US,en;q=0.9,pt;q=0.8,es;q=0.8,de;q=0.7",
}

# Palavras-chave de relevância técnica Science 351 (materiais, química, polímeros, revestimentos, embalagens, têxteis, bioeconomia)
SCIENCE351_TECH_KEYWORDS: Tuple[str, ...] = (
    # Materiais, polímeros, compósitos, borracha, cortiça, celulose
    "material", "materiais", "materiales", "polymer", "polimero", "polimeros",
    "biopolymer", "biopolimer", "plastic", "plastico", "plasticos", "bioplastic",
    "composite", "composito", "compuesto", "elastomer", "rubber", "borracha",
    "caucho", "devulcan", "cork", "cortica", "corcho", "cellulose", "celulose",
    "celulosa", "lignin", "lignina", "nanomaterial", "lightweight", "aligeramiento",
    "monomaterial", "recycled", "reciclado", "reciclaje", "reciclagem", "pcr",
    "biodegrad", "compostab", "bio-based", "biobased",
    # Química, formulação, revestimentos, tintas, adesivos, PFAS/REACH
    "chemical", "quimic", "chemistry", "coating", "revestiment", "recubrim",
    "resin", "resina", "adhesive", "adesiv", "adhesiv", "paint", "tinta", "pintura",
    "solvent", "solvente", "formulat", "formulac", "catalyst", "catalis",
    "surfactant", "tensioativ", "tensioact", "pfas", "fluor", "bisphenol", "bisfenol",
    "reach", "svhc", "voc", "cov", "biocide", "biocida", "additive", "aditiv",
    "carbon removal", "decarbon", "descarboniz", "e-nox", "by-product", "byproduct",
    "subproduto", "subproducto", "valoriz", "revaloriz", "side-stream", "sidestream",
    # Embalagens, papel, vidro, metais
    "packaging", "embalag", "envase", "embalaje", "ppwr", "ecodesign", "ecodiseno",
    "barrier", "barreira", "barrera", "paper", "papel", "cardboard", "cartao", "carton",
    "moulded fibre", "molded fiber", "fiber", "fibra", "glass", "vidro", "vidrio",
    "container", "bottle", "garrafa", "stopper", "rolha", "wood", "madeira", "madera",
    # Têxteis técnicos & calçado
    "textil", "textile", "fabric", "tecido", "tejido", "yarn", "fio", "hilo",
    "dyeing", "tingimento", "fashion", "footwear", "calcado", "calzado", "leather",
    "membrane", "membrana", "waterproof", "antimicrobial", "microfiber", "microfibra",
    # Bioeconomia, agroalimentar, ingredientes funcionais, economia circular
    "bioeconom", "circular", "circulari", "sustainable food", "food system",
    "agro-food", "agrofood", "agroaliment", "food packaging", "food waste",
    "feed formulation", "microalgae", "microalga", "marine lipid", "enzymatic",
    "biomass", "biomassa", "biomasa", "ferment", "protein", "proteina", "polyphenol",
    "cosmetic", "cosmet", "detergent", "cleaning", "waste to resource", "waste management",
    "containment", "thermal energy storage", "hydrogen", "hidrogenio", "hidrogeno",
)

# Exclusões explícitas de ruído fora de escopo (gaming, finanças puras, cripto, pharma clínica pura)
OUT_OF_SCOPE_MARKERS: Tuple[str, ...] = (
    "unreal engine", "videogame", "video game", "esports", "metaverse", "blockchain",
    "cryptocurrency", "crypto ", "impact finance tool", "fintech", "insurtech",
    "digital finance", "first-in-human", "clinical trial", "drug candidate",
    "gnss", "satellite navigation", "luxury jewellery", "luxury jewelry",
    "social media marketing", "seo agency", "podcast", "webinar recap",
    "asamblea general", "elige a ", "nuevo presidente", "crisis del golfo",
)

# Indicadores fortes de desafio/convocatória de inovação aberta (para filtrar notícias genéricas em WP-JSON)
OPEN_INNOVATION_CALL_CUES: Tuple[str, ...] = (
    "reto", "retos", "desafio", "desafios", "challenge", "challenges",
    "open innovation", "inovacao aberta", "innovacion abierta",
    "open call", "convocatoria", "convocatorias", "chamamento", "concurso",
    "demanda tecnologica", "technology request", "r&d request", "co-creation",
    "co-development", "co-desenvolvimento", "cocreacion", "cocrea",
    "busqueda de socios", "oportunidades de colaboracion", "innovation booster",
    "impact lab", "startup", "start-up", "seeks ", "looking for partners",
    "pilot", "piloto", "scale up", "scale-up", "valorization", "valorizacao",
    "revalorizacion", "ecodiseno", "ecodesign", "biopolymer", "biopolimer",
    "materiales avanzados", "packaging", "envase", "embalag", "circular",
    "born from knowledge", "bfk", "eureka", "innterconecta", "lightweighting",
    "innovation day", "innovation fund",
)

# Frases de boilerplate a descartar
BOILERPLATE_MARKERS: Tuple[str, ...] = (
    "cookies settings", "cookie policy", "accept all cookies", "manage consent",
    "privacy policy", "politica de privacidade", "politica de privacidad",
    "all rights reserved", "todos os direitos reservados", "todos los derechos reservados",
    "skip to main content", "toggle navigation", "page not found", "404 error",
    "sign in", "log in", "subscribe to our newsletter", "follow us on",
    "back to top", "read more", "leer mas", "ver mas",
    "news about ", "stay informed", "keep informed", "become a member", "contact us",
)

# Bloqueio rigoroso de portais, associações, agências públicas, consórcios, centros tecnológicos e retalho puro
# para GARANTIR que nunca entram na tabela `leads`
PORTAL_ASSOCIATION_RETAIL_BLOCKLIST: Tuple[str, ...] = (
    # Portais e entidades de inovação aberta
    "enterprise europe network", "een", "packnet", "ani", "agencia nacional de inovacao",
    "born from knowledge", "bfk", "ecoembes", "thecircularlab", "the circular lab",
    "suschem", "suschem-espana", "suschem spain", "materplat", "food for life",
    "foodforlife", "fiab", "innosuisse", "innovation booster", "kickstart",
    "kickstart innovation", "masschallenge", "swiss food research",
    "circular economy switzerland", "future food farming", "cdr-booster",
    "fashion & lifestyle", "sustainable digital finance", "innoget", "innogetcloud",
    # Agências, centros tecnológicos, universidades e associações
    "cdti", "csic", "miteco", "comision europea", "european commission", "eit food",
    "aimplas", "itene", "ctag", "anfaco", "anape", "giec", "conama", "bioplat",
    "raiz", "raiz - instituto", "citeve", "ctcp", "inegi", "inesc", "centi",
    "eth zurich", "epfl", "empa", "zhaw", "fhnw", "csem", "universidade",
    "universidad", "university", "instituto", "fundacion", "fundacao",
    "asociacion", "associacao", "federacion", "federacao", "plataforma tecnologica",
    "cluster", "clúster", "municipality", "ayuntamiento", "camara municipal",
    # Retalho puro & serviços excluídos (CH / ES / PT)
    "coop", "migros", "ikea", "carrefour", "mercadona", "lidl", "aldi",
    "el corte ingles", "continente", "pingo doce", "jeronimo martins", "sonae mc",
    "axa", "zurich insurance", "swisscom", "postfinance", "ubs", "credit suisse",
    "helvetia", "baloise", "sanitas", "vaudoise", "allianz", "deloitte", "pwc",
    "kpmg", "mckinsey", "accenture",
)

PORTAL_BLOCKED_DOMAINS: Tuple[str, ...] = (
    "een.ec.europa.eu", "ec.europa.eu", "europa.eu",
    "innosuisse.admin.ch", "innosuisse.ch", "admin.ch",
    "kickstart-innovation.com", "masschallenge.org",
    "swissfoodresearch.ch", "circular-economy-switzerland.ch",
    "futurefoodfarming.org", "ibfashionandlifestyle.ch", "cdr-booster.ch", "ibsdf.ch",
    "thecircularlab.com", "ecoembes.com", "packnet.es",
    "suschem-es.org", "innogetcloud.com", "innoget.com",
    "materplat.org", "foodforlife-spain.es", "fiab.es",
    "ani.pt", "bfk.ani.pt", "raiz-iifp.pt",
    "coop.ch", "migros.ch", "ikea.com", "swisscom.ch", "axa.ch", "postfinance.ch",
)

# Catálogo de portais corporativos industriais PT (empresas industriais reais com página pública de inovação)
PT_CORPORATE_OPEN_INNOVATION_SOURCES: Tuple[Dict[str, Any], ...] = (
    {
        "portal_id": "pt_corp_bondalti",
        "source_name": "Bondalti Impact Lab (Open Innovation PT)",
        "company_name": "Bondalti",
        "company_website": "https://www.bondalti.com",
        "sector": "Tintas, Resinas & Químicos",
        "urls": (
            "https://www.bondalti.com/en/tomorrow-matters/impact-lab",
            "https://www.bondalti.com/en/water/innovation",
        ),
    },
    {
        "portal_id": "pt_corp_amorim",
        "source_name": "Corticeira Amorim (Innovation Challenges PT)",
        "company_name": "Corticeira Amorim",
        "company_website": "https://www.amorim.com",
        "sector": "Vidro, Metais & Cortiça",
        "urls": (
            "https://www.amorim.com/en/corticeira-amorim/challenges/",
            "https://www.amorim.com/en/innovation/rd-and-inovation/innovation-in-coatings/4200/",
            "https://www.amorim.com/en/innovation/rd-and-inovation/innovation-on-cork-composite-solutions/4201/",
        ),
    },
    {
        "portal_id": "pt_corp_navigator",
        "source_name": "The Navigator Company (Innovation & Partnerships PT)",
        "company_name": "The Navigator Company",
        "company_website": "https://www.thenavigatorcompany.com",
        "sector": "Papel & Cartão",
        "urls": (
            "https://thenavigatorcompany.com/en/innovation-fund/project-lk2bm/",
            "https://thenavigatorcompany.com/en/sustainability/partnerships/",
        ),
    },
    {
        "portal_id": "pt_corp_sonae_arauco",
        "source_name": "Sonae Arauco (Forest R&D & Innovation PT)",
        "company_name": "Sonae Arauco",
        "company_website": "https://www.sonaearauco.com",
        "sector": "Tintas, Resinas & Químicos",
        "urls": (
            "https://www.sonaearauco.com/en/sustainability/forest-rd/",
        ),
    },
    {
        "portal_id": "pt_corp_simoldes",
        "source_name": "Simoldes (Open Innovation PT)",
        "company_name": "Simoldes",
        "company_website": "https://www.simoldes.com",
        "sector": "Embalagens & Plásticos",
        "urls": (
            "https://simoldes.com/en/innovation/",
        ),
    },
    {
        "portal_id": "pt_corp_sogrape",
        "source_name": "Sogrape (Innovation Day PT)",
        "company_name": "Sogrape",
        "company_website": "https://www.sogrape.com",
        "sector": "Vidro, Metais & Cortiça",
        "urls": (
            "https://www.sogrape.com/en/",
        ),
    },
    {
        "portal_id": "pt_corp_baglass",
        "source_name": "BA Glass (Innovation PT)",
        "company_name": "BA Glass",
        "company_website": "https://www.baglass.com",
        "sector": "Vidro, Metais & Cortiça",
        "urls": (
            "https://www.baglass.com/innovation",
            "https://www.baglass.com/",
        ),
    },
    {
        "portal_id": "pt_corp_logoplaste",
        "source_name": "Logoplaste (Innovation Lab PT)",
        "company_name": "Logoplaste",
        "company_website": "https://www.logoplaste.com",
        "sector": "Embalagens & Plásticos",
        "urls": (
            "https://www.logoplaste.com/innovation",
        ),
    },
    {
        "portal_id": "pt_corp_hovione",
        "source_name": "Hovione (Innovation PT)",
        "company_name": "Hovione",
        "company_website": "https://www.hovione.com",
        "sector": "Tintas, Resinas & Químicos",
        "urls": (
            "https://www.hovione.com/innovation",
        ),
    },
)

EEN_REFERENCE_RE = re.compile(r"\b((?:TR|RDR)([A-Z]{2})\d{8,14})\b")


# =============================================================================
# UTILITÁRIOS DE SCHEMA, TEXTO, ANTI-BOILERPLATE E CLASSIFICAÇÃO
# =============================================================================
def ensure_open_innovation_schema(conn: Any) -> None:
    """
    Garante idempotentemente a coluna `is_open_innovation` (e `tipo_dor_lead` caso ausente
    em BDs SQLite mínimas de teste) na tabela `leads` — compatível com PostgreSQL e SQLite.
    """
    c = conn.cursor()
    is_pg = "pg" in conn.__class__.__name__.lower()
    if is_pg:
        c.execute("ALTER TABLE leads ADD COLUMN IF NOT EXISTS is_open_innovation INTEGER DEFAULT 0")
        c.execute("ALTER TABLE leads ADD COLUMN IF NOT EXISTS tipo_dor_lead TEXT DEFAULT 'Pressão Regulatória'")
        return

    c.execute("PRAGMA table_info(leads)")
    cols = {
        (row["name"] if isinstance(row, dict) or hasattr(row, "keys") else row[1])
        for row in c.fetchall()
    }
    if "is_open_innovation" not in cols:
        c.execute("ALTER TABLE leads ADD COLUMN is_open_innovation INTEGER DEFAULT 0")
    if "tipo_dor_lead" not in cols:
        c.execute("ALTER TABLE leads ADD COLUMN tipo_dor_lead TEXT DEFAULT 'Pressão Regulatória'")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clamp_timeout(timeout: float) -> float:
    return max(1.0, min(float(timeout or DEFAULT_HTTP_TIMEOUT), MAX_HTTP_TIMEOUT))


def clean_html_text(raw_html_or_text: str) -> str:
    """Remove HTML, scripts/styles/menus e normaliza espaços."""
    if not raw_html_or_text:
        return ""
    if "<" in raw_html_or_text and ">" in raw_html_or_text:
        soup = BeautifulSoup(raw_html_or_text, "html.parser")
        for tag in soup.select("script, style, nav, header, footer, noscript, aside, form, button, iframe"):
            tag.decompose()
        text = soup.get_text(" ", strip=True)
    else:
        text = raw_html_or_text
    text = html_lib.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def is_boilerplate_text(text: str, *, min_len: int = 25) -> bool:
    """Deteta textos genéricos de navegação, cookies, 404 ou copyright."""
    cleaned = re.sub(r"\s+", " ", text or "").strip()
    if len(cleaned) < min_len:
        return True
    low = _strip_accents(cleaned).lower()
    if any(mk in low for mk in BOILERPLATE_MARKERS):
        if len(cleaned) < 160:
            return True
    alpha_chars = sum(1 for ch in cleaned if ch.isalpha())
    if alpha_chars < max(8, min_len - 7):
        return True
    return False


def is_science351_relevant(title: str, excerpt: str = "") -> bool:
    """
    Valida se o desafio pertence às áreas técnicas Science 351 (materiais, química, polímeros,
    revestimentos, embalagens, têxteis técnicos, cortiça/vidro/metais e bioeconomia)
    e exclui explicitamente domínios fora de escopo (gaming, finanças, clinical trials puros).
    """
    blob = _strip_accents(f"{title} {excerpt}").lower()
    if not blob.strip():
        return False
    if any(bad in blob for bad in OUT_OF_SCOPE_MARKERS):
        return False
    return any(kw in blob for kw in SCIENCE351_TECH_KEYWORDS)


def has_open_innovation_call_cue(title: str, excerpt: str = "") -> bool:
    """Verifica se um item editorial (ex.: WP-JSON de plataforma) representa um desafio/convocatória/colaboração."""
    blob = _strip_accents(f"{title} {excerpt}").lower()
    return any(cue in blob for cue in OPEN_INNOVATION_CALL_CUES)


def is_blocked_portal_or_institution(company_name: str, website: str = "") -> bool:
    """
    Bloqueia explicitamente nomes/domínios de portais, associações, agências públicas,
    consórcios, centros tecnológicos, universidades e retalho puro (ex.: Packnet, ANI,
    Innosuisse, Ecoembes, Coop, Migros).
    """
    norm = _strip_accents(company_name or "").lower().strip()
    if not norm:
        return True
    for bad in PORTAL_ASSOCIATION_RETAIL_BLOCKLIST:
        if re.search(rf"(?<![a-z0-9]){re.escape(bad)}(?![a-z0-9])", norm):
            return True
    if website:
        dom = normalize_root_domain(website) or _extract_domain(website) or ""
        dom = dom.lower().strip()
        if dom:
            for bdom in PORTAL_BLOCKED_DOMAINS:
                if dom == bdom or dom.endswith("." + bdom):
                    return True
    return False


def infer_sector_and_directive(text: str, default_sector: str = "Embalagens & Plásticos") -> Tuple[str, str]:
    """Classifica o setor Science 351 e diretiva primária a partir do texto técnico do desafio."""
    low = _strip_accents(text or "").lower()
    if any(k in low for k in ("cortica", "corcho", "cork", "vidro", "vidrio", "glass", "alumin", "metal")):
        return "Vidro, Metais & Cortiça", "ESPR"
    if any(k in low for k in ("papel", "cartao", "carton", "paper", "celulos", "cellulos", "moulded fibre", "lignin", "forest")):
        return "Papel & Cartão", "PPWR"
    if any(k in low for k in ("textil", "textile", "fabric", "tecido", "tejido", "fashion", "yarn", "microfib")):
        return "Têxteis Funcionais", "ESPR"
    if any(k in low for k in ("calcado", "calzado", "footwear", "rubber", "borracha", "caucho", "devulcan", "elastomer")):
        return "Calçado & Borrachas Técnicas", "ESPR"
    if any(k in low for k in ("cosmet", "detergent", "tensioativ", "tensioact", "surfactant")):
        return "Cosmética & Detergentes", "REACH"
    if any(k in low for k in ("coating", "revestiment", "recubrim", "resina", "resin", "tinta", "paint", "solvente", "chemical", "quimic", "pfas", "catalis", "catalyst", "e-nox", "hydrogen", "hidrogen")):
        return "Tintas, Resinas & Químicos", "REACH"
    if any(k in low for k in ("agrofood", "agro-food", "agroaliment", "food system", "food waste", "side-stream", "subproduto", "subproducto", "microalga", "feed formulation", "biomassa", "biomass", "ferment", "protein")):
        return "Agroindústria & Subprodutos", "ESPR"
    if any(k in low for k in ("embalag", "envase", "packaging", "plastico", "plastic", "polimer", "polymer", "biopolimer", "biopolymer", "monomaterial", "ppwr", "recicla")):
        return "Embalagens & Plásticos", "PPWR"
    sec = default_sector if default_sector in SECTOR_TEMPLATES else "Embalagens & Plásticos"
    return sec, str(SECTOR_TEMPLATES[sec]["primary_directive"])


def _build_challenge_record(
    *,
    portal_id: str,
    source_name: str,
    country: str,
    title: str,
    excerpt: str,
    source_url: str,
    reference_code: str = "",
    company_name: str = "",
    company_website: str = "",
    default_sector: str = "Embalagens & Plásticos",
) -> Dict[str, Any]:
    clean_title = re.sub(r"\s+", " ", (title or "")).strip()[:240]
    clean_excerpt = re.sub(r"\s+", " ", (excerpt or "")).strip()[:650]
    sector, directive = infer_sector_and_directive(
        f"{clean_title} {clean_excerpt}", default_sector=default_sector
    )
    return {
        "portal_id": portal_id,
        "source_name": source_name,
        "country": normalize_country_code(country),
        "reference_code": (reference_code or "").strip().upper(),
        "title": clean_title,
        "excerpt": clean_excerpt,
        "source_url": (source_url or "").strip(),
        "company_name": (company_name or "").strip(),
        "company_website": (company_website or "").strip(),
        "sector": sector,
        "primary_directive": directive,
        "signal_type": OPEN_INNOVATION_SIGNAL_TYPE,
        "detected_at": _now_iso(),
    }


def _http_get_text(
    url: str,
    *,
    timeout: float = DEFAULT_HTTP_TIMEOUT,
    client: Optional[httpx.Client] = None,
) -> Tuple[Optional[int], str, str, Optional[str]]:
    """
    Executa GET HTTP resiliente (timeout curto <= 10s, retry único em RemoteProtocolError).
    Retorna `(status_code, text, final_url, error_str_or_none)`.
    """
    t = _clamp_timeout(timeout)
    try:
        if client is not None:
            try:
                resp = client.get(url, headers=DEFAULT_HEADERS, timeout=t, follow_redirects=True)
            except httpx.RemoteProtocolError:
                with httpx.Client(headers=DEFAULT_HEADERS, timeout=t, follow_redirects=True) as fresh_client:
                    resp = fresh_client.get(url)
        else:
            with httpx.Client(headers=DEFAULT_HEADERS, timeout=t, follow_redirects=True) as local_client:
                resp = local_client.get(url)
        if resp.status_code >= 400:
            return resp.status_code, "", str(resp.url), f"HTTP {resp.status_code}"
        return resp.status_code, resp.text or "", str(resp.url), None
    except Exception as exc:
        return None, "", url, f"{type(exc).__name__}: {str(exc)[:140]}"


def _http_get_json(
    url: str,
    *,
    timeout: float = DEFAULT_HTTP_TIMEOUT,
    client: Optional[httpx.Client] = None,
) -> Tuple[Optional[int], Any, Optional[str]]:
    t = _clamp_timeout(timeout)
    req_headers = {**DEFAULT_HEADERS, "Accept": "application/json"}
    try:
        if client is not None:
            try:
                resp = client.get(url, headers=req_headers, timeout=t, follow_redirects=True)
            except httpx.RemoteProtocolError:
                with httpx.Client(headers=req_headers, timeout=t, follow_redirects=True) as fresh_client:
                    resp = fresh_client.get(url)
        else:
            with httpx.Client(headers=req_headers, timeout=t, follow_redirects=True) as local_client:
                resp = local_client.get(url)
        if resp.status_code >= 400:
            return resp.status_code, None, f"HTTP {resp.status_code}"
        return resp.status_code, resp.json(), None
    except Exception as exc:
        return None, None, f"{type(exc).__name__}: {str(exc)[:140]}"


def _cached_portal_fetch(
    *,
    cache_source: str,
    cache_key_query: str,
    provider: str,
    operation: str,
    fetcher: Callable[[], List[Dict[str, Any]]],
    use_cache: bool = True,
    ttl_days: int = DEFAULT_CACHE_TTL_DAYS,
    db_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Envolve qualquer conector de portal com cache SQL (`scientific_cache`) + auditoria (`api_usage_logs`)."""
    if use_cache:
        cached = get_cached(cache_source, cache_key_query, ttl_days=ttl_days, db_path=db_path)
        if isinstance(cached, list):
            log_api_usage(
                provider=provider,
                operation=operation,
                cache_hit=True,
                credits_used=0,
                query_text=cache_key_query,
                db_path=db_path,
            )
            return cached

    items = fetcher()
    log_api_usage(
        provider=provider,
        operation=operation,
        cache_hit=False,
        credits_used=0,
        query_text=cache_key_query,
        db_path=db_path,
    )
    if use_cache and items:
        try:
            set_cached(cache_source, cache_key_query, items, db_path=db_path)
        except Exception:
            pass
    return items


# =============================================================================
# PARSERS PUROS (TESTÁVEIS UNITARIAMENTE SEM REDE)
# =============================================================================
def parse_een_partnering_html(
    html_text: str,
    *,
    allowed_countries: Sequence[str] = ("PT", "ES", "CH"),
    base_url: str = "https://een.ec.europa.eu",
) -> List[Dict[str, Any]]:
    """
    Faz parsing de HTML real de `een.ec.europa.eu/partnering-opportunities` (`<article class="ecl-card">`).
    Extrai `TRPT*`, `TRES*`, `TRCH*` (e `RDRPT*`, `RDRES*`, `RDRCH*`), aplica filtro anti-boilerplate
    e filtro temático Science 351 (materiais, química, polímeros, revestimentos, embalagens, têxteis, bioeconomia).
    """
    if not html_text:
        return []
    allowed = {normalize_country_code(c) for c in allowed_countries}
    soup = BeautifulSoup(html_text, "html.parser")
    cards = soup.select("article.ecl-card")
    if not cards:
        # Fallback estrutural para variações ECL
        cards = soup.select("article, .ecl-content-block")

    results: List[Dict[str, Any]] = []
    seen_codes: set[str] = set()

    for card in cards:
        link = card.select_one("a[href*='/partnering-opportunities/']")
        if not link:
            continue
        href = str(link.get("href") or "").strip()
        if not href:
            continue
        title = re.sub(r"\s+", " ", link.get_text(" ", strip=True)).strip()
        card_text = re.sub(r"\s+", " ", card.get_text(" ", strip=True)).strip()

        m_ref = EEN_REFERENCE_RE.search(card_text)
        if not m_ref:
            continue
        ref_code = m_ref.group(1).upper()
        ref_country = m_ref.group(2).upper()
        if ref_country not in allowed:
            continue
        if ref_code in seen_codes:
            continue

        # Extrair descrição limpa (sem repetir título nem metadados de card)
        desc_el = card.select_one(".ecl-content-block__description, .ecl-card__description, p")
        if desc_el:
            excerpt = re.sub(r"\s+", " ", desc_el.get_text(" ", strip=True)).strip()
        else:
            excerpt = card_text.replace(title, "").replace(ref_code, "")
            excerpt = re.sub(r"^(?:Technology request|Research\s*&\s*Development Request)\s*", "", excerpt, flags=re.IGNORECASE).strip()

        if len(excerpt) < 40:
            excerpt = f"[{ref_code}] {title}"
        if is_boilerplate_text(title) and is_boilerplate_text(excerpt):
            continue
        if not is_science351_relevant(title, excerpt):
            continue

        seen_codes.add(ref_code)
        full_url = urljoin(base_url, href)
        results.append(
            _build_challenge_record(
                portal_id="een",
                source_name="Enterprise Europe Network (EEN)",
                country=ref_country,
                reference_code=ref_code,
                title=f"[{ref_code}] {title}",
                excerpt=excerpt,
                source_url=full_url,
                company_name="",  # Perfis EEN TR*/RDR* são por norma anónimos
                company_website="",
            )
        )
    return results


def parse_een_rss_xml(
    xml_text: str,
    *,
    allowed_countries: Sequence[str] = ("PT", "ES", "CH"),
) -> List[Dict[str, Any]]:
    """Fallback de parsing RSS público da EEN (`een.ec.europa.eu/rss.xml`)."""
    if not xml_text or "<item" not in xml_text.lower():
        return []
    allowed = {normalize_country_code(c) for c in allowed_countries}
    results: List[Dict[str, Any]] = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    for item in root.findall(".//item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        desc = clean_html_text(item.findtext("description") or "")
        blob = f"{title} {desc}"
        m_ref = EEN_REFERENCE_RE.search(blob)
        if not m_ref:
            continue
        ref_code = m_ref.group(1).upper()
        ref_country = m_ref.group(2).upper()
        if ref_country not in allowed:
            continue
        if not is_science351_relevant(title, desc):
            continue
        results.append(
            _build_challenge_record(
                portal_id="een",
                source_name="Enterprise Europe Network (EEN RSS)",
                country=ref_country,
                reference_code=ref_code,
                title=f"[{ref_code}] {title}" if ref_code not in title else title,
                excerpt=desc or title,
                source_url=link,
            )
        )
    return results


def parse_wp_json_posts(
    posts: Any,
    *,
    portal_id: str,
    source_name: str,
    country: str,
    require_call_cue: bool = True,
    company_name: str = "",
    company_website: str = "",
    default_sector: str = "Embalagens & Plásticos",
) -> List[Dict[str, Any]]:
    """
    Extrai desafios / convocatórias / projetos de inovação aberta a partir de endpoints
    WordPress REST API (`/wp-json/wp/v2/posts`), com filtro anti-boilerplate e filtro técnico.
    """
    if not isinstance(posts, list):
        return []
    results: List[Dict[str, Any]] = []
    seen_urls: set[str] = set()

    for post in posts:
        if not isinstance(post, dict):
            continue
        raw_title = (post.get("title") or {}).get("rendered", "") if isinstance(post.get("title"), dict) else str(post.get("title") or "")
        raw_excerpt = (post.get("excerpt") or {}).get("rendered", "") if isinstance(post.get("excerpt"), dict) else str(post.get("excerpt") or "")
        raw_content = (post.get("content") or {}).get("rendered", "") if isinstance(post.get("content"), dict) else str(post.get("content") or "")
        link = str(post.get("link") or "").strip()

        title = clean_html_text(raw_title)
        excerpt = clean_html_text(raw_excerpt) or clean_html_text(raw_content)[:550]
        if not title or not link or link in seen_urls:
            continue
        if is_boilerplate_text(title, min_len=12) or is_boilerplate_text(excerpt):
            continue
        if not is_science351_relevant(title, excerpt):
            continue
        if require_call_cue and not has_open_innovation_call_cue(title, excerpt):
            continue

        seen_urls.add(link)
        results.append(
            _build_challenge_record(
                portal_id=portal_id,
                source_name=source_name,
                country=country,
                title=title,
                excerpt=excerpt,
                source_url=link,
                company_name=company_name,
                company_website=company_website,
                default_sector=default_sector,
            )
        )
    return results


def parse_html_challenge_sections(
    html_text: str,
    *,
    page_url: str,
    portal_id: str,
    source_name: str,
    country: str,
    company_name: str = "",
    company_website: str = "",
    default_sector: str = "Embalagens & Plásticos",
    require_call_cue: bool = False,
    exclude_retail_mentions: bool = False,
    max_items: int = 8,
) -> List[Dict[str, Any]]:
    """
    Parser HTML anti-boilerplate para páginas de desafios/retos/boosters/open innovation.
    Remove `<nav>`, `<header>`, `<footer>`, `<script>`, `<style>`, banners de cookies e
    extrai blocos semânticos reais (`h1/h2/h3/h4` + parágrafos/cartões associados).
    """
    if not html_text:
        return []
    soup = BeautifulSoup(html_text, "html.parser")
    for tag in soup.select("script, style, nav, header, footer, noscript, aside, form, iframe, svg"):
        tag.decompose()
    # Remover containers óbvios de cookies/popups
    for el in soup.find_all(attrs={"class": re.compile(r"cookie|consent|gdpr|modal|popup|newsletter|breadcrumb", re.I)}):
        el.decompose()
    for el in soup.find_all(attrs={"id": re.compile(r"cookie|consent|gdpr|newsletter", re.I)}):
        el.decompose()

    results: List[Dict[str, Any]] = []
    seen_titles: set[str] = set()
    pure_retail_terms = ("coop ", " coop", "migros", "ikea switzerland", "finance & insurance", "new work & learning")

    headings = soup.select("article h2, article h3, main h2, main h3, section h2, section h3, h2, h3, h4")
    for h in headings:
        if len(results) >= max_items:
            break
        title = re.sub(r"\s+", " ", h.get_text(" ", strip=True)).strip()
        if not title or len(title) < 12 or len(title) > 220:
            continue
        t_key = _strip_accents(title).lower()
        if t_key in seen_titles:
            continue
        if is_boilerplate_text(title, min_len=12):
            continue

        # Recolher parágrafos vizinhos ou do cartão pai imediato
        snippets: List[str] = []
        sib = h.find_next_sibling()
        hops = 0
        while sib is not None and hops < 4:
            if sib.name in ("h1", "h2", "h3", "h4"):
                break
            txt = re.sub(r"\s+", " ", sib.get_text(" ", strip=True)).strip()
            if len(txt) >= 35 and not is_boilerplate_text(txt):
                snippets.append(txt)
                if sum(len(s) for s in snippets) >= 360:
                    break
            sib = sib.find_next_sibling()
            hops += 1

        if not snippets and h.parent is not None:
            parent_ps = [
                re.sub(r"\s+", " ", p.get_text(" ", strip=True)).strip()
                for p in h.parent.select("p, li")
            ]
            for ptxt in parent_ps:
                if len(ptxt) >= 35 and ptxt != title and not is_boilerplate_text(ptxt):
                    snippets.append(ptxt)
                    if sum(len(s) for s in snippets) >= 360:
                        break

        excerpt = " ".join(snippets).strip()[:600]
        if len(excerpt) < 45:
            continue

        blob_low = _strip_accents(f"{title} {excerpt}").lower()
        if exclude_retail_mentions and any(rt in blob_low for rt in pure_retail_terms):
            continue
        if not is_science351_relevant(title, excerpt):
            continue
        if require_call_cue and not has_open_innovation_call_cue(title, excerpt):
            continue

        # Descobrir link específico do cartão caso exista
        item_url = page_url
        link_el = h.find("a", href=True)
        if not link_el and h.parent is not None:
            link_el = h.parent.find("a", href=True)
        if link_el:
            href = str(link_el.get("href") or "").strip()
            if href and not href.startswith(("#", "mailto:", "javascript:", "tel:")):
                item_url = urljoin(page_url, href)

        seen_titles.add(t_key)
        results.append(
            _build_challenge_record(
                portal_id=portal_id,
                source_name=source_name,
                country=country,
                title=title,
                excerpt=excerpt,
                source_url=item_url,
                company_name=company_name,
                company_website=company_website,
                default_sector=default_sector,
            )
        )

    return results


def parse_suschem_innoget_html(html_text: str, base_url: str = "https://suschem-spain.innogetcloud.com/") -> List[Dict[str, Any]]:
    """Parser específico para o marketplace Open Innovation da SusChem-España (InnogetCloud)."""
    if not html_text:
        return []
    soup = BeautifulSoup(html_text, "html.parser")
    results: List[Dict[str, Any]] = []
    seen_urls: set[str] = set()

    for a in soup.select("a[href*='innoget.com/technology-'], a[href*='/technology-calls'], a[href*='/technology-needs'], a[href*='/technology-offers']"):
        href = str(a.get("href") or "").strip()
        if not href:
            continue
        full_url = urljoin(base_url, href)
        if full_url in seen_urls:
            continue
        title = re.sub(r"\s+", " ", a.get_text(" ", strip=True)).strip()
        if len(title) < 18:
            # Derivar título legível do slug apenas se o anchor não trouxer texto
            slug = urlparse(full_url).path.rstrip("/").split("/")[-1]
            if len(slug) >= 15 and "-" in slug:
                title = slug.replace("-", " ").strip().capitalize()
            else:
                continue
        parent = a.find_parent(["article", "div", "li", "section"])
        excerpt = re.sub(r"\s+", " ", parent.get_text(" ", strip=True)).strip()[:450] if parent else title
        if len(excerpt) < 40:
            excerpt = f"Oportunidade tecnológica SusChem-España Open Innovation: {title}"
        if not is_science351_relevant(title, excerpt):
            continue
        seen_urls.add(full_url)
        results.append(
            _build_challenge_record(
                portal_id="suschem_es",
                source_name="SusChem-España Open Innovation Marketplace",
                country="ES",
                title=title,
                excerpt=excerpt,
                source_url=full_url,
                default_sector="Tintas, Resinas & Químicos",
            )
        )
    return results


# =============================================================================
# 1. CONECTOR EEN (ENTERPRISE EUROPE NETWORK — PT, ES, CH)
# =============================================================================
def fetch_een_technology_requests(
    countries: Sequence[str] = ("PT", "ES", "CH"),
    *,
    use_cache: bool = True,
    db_path: Optional[str] = None,
    timeout: float = DEFAULT_HTTP_TIMEOUT,
    client: Optional[httpx.Client] = None,
    errors_out: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """
    Extrai Technology Requests (`TRPT*`, `TRES*`, `TRCH*`) e R&D Requests (`RDRPT*`, `RDRES*`, `RDRCH*`)
    diretamente do portal público da Enterprise Europe Network (`een.ec.europa.eu`), filtrados
    para as áreas técnicas Science 351.
    """
    norm_countries = tuple(dict.fromkeys(normalize_country_code(c) for c in countries if c))
    cache_q = "een_tr_rdr::" + ",".join(sorted(norm_countries))

    def _fetch() -> List[Dict[str, Any]]:
        collected: List[Dict[str, Any]] = []
        seen_refs: set[str] = set()

        # Facetas Drupal verificadas em produção:
        # p:4320 = Technology request (TR*), p:4355 = Research & Development Request (RDR*)
        profile_queries = [
            ("4320", "TR"),
            ("4355", "RDR"),
        ]
        for cc in norm_countries:
            for profile_id, prefix in profile_queries:
                kw = f"{prefix}{cc}"
                url = (
                    "https://een.ec.europa.eu/partnering-opportunities"
                    f"?f%5B0%5D=k%3A{quote(kw)}&f%5B1%5D=p%3A{profile_id}"
                )
                status, body, _, err = _http_get_text(url, timeout=timeout, client=client)
                if err or not body:
                    if errors_out is not None and err:
                        errors_out.append(f"een:{kw}:{err}")
                    continue
                parsed = parse_een_partnering_html(body, allowed_countries=(cc,))
                for item in parsed:
                    ref = item.get("reference_code") or item.get("source_url")
                    if ref and ref not in seen_refs:
                        seen_refs.add(ref)
                        collected.append(item)

        # Fallback/complemento RSS público da EEN se nenhum perfil HTML foi obtido
        if not collected:
            _, rss_body, _, rss_err = _http_get_text(
                "https://een.ec.europa.eu/rss.xml", timeout=timeout, client=client
            )
            if rss_err and errors_out is not None:
                errors_out.append(f"een:rss:{rss_err}")
            elif rss_body:
                for item in parse_een_rss_xml(rss_body, allowed_countries=norm_countries):
                    ref = item.get("reference_code") or item.get("source_url")
                    if ref and ref not in seen_refs:
                        seen_refs.add(ref)
                        collected.append(item)

        return collected

    return _cached_portal_fetch(
        cache_source="open_innovation_een_v1",
        cache_key_query=cache_q,
        provider="een_portal",
        operation="fetch_technology_requests",
        fetcher=_fetch,
        use_cache=use_cache,
        db_path=db_path,
    )


# =============================================================================
# 2. CONECTOR SUÍÇA (INNOSUISSE BOOSTERS, KICKSTART, MASSCHALLENGE CH)
# =============================================================================
def fetch_ch_open_innovation_portals(
    *,
    use_cache: bool = True,
    db_path: Optional[str] = None,
    timeout: float = DEFAULT_HTTP_TIMEOUT,
    client: Optional[httpx.Client] = None,
    errors_out: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """
    Extrai desafios abertos na Suíça diretamente de:
    - Innosuisse Innovation Boosters (`innosuisse.admin.ch`, `futurefoodfarming.org`,
      `ibfashionandlifestyle.ch`, `cdr-booster.ch`, `swissfoodresearch.ch`,
      `circular-economy-switzerland.ch`)
    - Kickstart Innovation (focando circular/foodtech/materials e excluindo retalho puro Coop/Migros)
    - MassChallenge Switzerland (Sustainable Food Systems & corporate challenges)
    """
    def _fetch() -> List[Dict[str, Any]]:
        collected: List[Dict[str, Any]] = []
        seen_keys: set[str] = set()

        def _append_unique(items: List[Dict[str, Any]]) -> None:
            for it in items:
                key = f"{it['portal_id']}::{_strip_accents(it['title']).lower()[:90]}"
                if key not in seen_keys:
                    seen_keys.add(key)
                    collected.append(it)

        html_targets: List[Dict[str, Any]] = [
            {
                "url": "https://www.innosuisse.admin.ch/en/calls-for-projects-and-applications",
                "portal_id": "innosuisse_boosters",
                "source_name": "Innosuisse Calls & Innovation Boosters (CH)",
                "default_sector": "Embalagens & Plásticos",
                "require_call_cue": False,
                "exclude_retail": False,
            },
            {
                "url": "https://www.innosuisse.admin.ch/en/innovation-booster-themes",
                "portal_id": "innosuisse_boosters",
                "source_name": "Innosuisse Innovation Boosters (CH)",
                "default_sector": "Embalagens & Plásticos",
                "require_call_cue": False,
                "exclude_retail": False,
            },
            {
                "url": "https://futurefoodfarming.org/",
                "portal_id": "innosuisse_boosters",
                "source_name": "Innosuisse Booster Future Food Farming (CH)",
                "default_sector": "Agroindústria & Subprodutos",
                "require_call_cue": False,
                "exclude_retail": False,
            },
            {
                "url": "https://ibfashionandlifestyle.ch/",
                "portal_id": "innosuisse_boosters",
                "source_name": "Innosuisse Booster Fashion & Lifestyle Materials (CH)",
                "default_sector": "Têxteis Funcionais",
                "require_call_cue": False,
                "exclude_retail": False,
            },
            {
                "url": "https://www.cdr-booster.ch/",
                "portal_id": "innosuisse_boosters",
                "source_name": "Innosuisse Booster Carbon Removal (CH)",
                "default_sector": "Tintas, Resinas & Químicos",
                "require_call_cue": False,
                "exclude_retail": False,
            },
            {
                "url": "https://www.swissfoodresearch.ch/en/agro-food-innovation/",
                "portal_id": "innosuisse_boosters",
                "source_name": "Swiss Food Research / NTN Booster (CH)",
                "default_sector": "Agroindústria & Subprodutos",
                "require_call_cue": False,
                "exclude_retail": False,
            },
            {
                "url": "https://circular-economy-switzerland.ch/en/",
                "portal_id": "innosuisse_boosters",
                "source_name": "Circular Economy Switzerland (CH)",
                "default_sector": "Embalagens & Plásticos",
                "require_call_cue": False,
                "exclude_retail": True,
            },
            {
                "url": "https://www.kickstart-innovation.com/circular-economy-initiative",
                "portal_id": "kickstart_ch",
                "source_name": "Kickstart Innovation Circular Economy (CH)",
                "default_sector": "Embalagens & Plásticos",
                "require_call_cue": False,
                "exclude_retail": True,
            },
            {
                "url": "https://www.kickstart-innovation.com/food-retail-area",
                "portal_id": "kickstart_ch",
                "source_name": "Kickstart Innovation FoodTech & Circular (CH)",
                "default_sector": "Agroindústria & Subprodutos",
                "require_call_cue": False,
                "exclude_retail": True,
            },
            {
                "url": "https://masschallenge.org/programs-switzerland/",
                "portal_id": "masschallenge_ch",
                "source_name": "MassChallenge Switzerland",
                "default_sector": "Agroindústria & Subprodutos",
                "require_call_cue": False,
                "exclude_retail": True,
            },
            {
                "url": "https://masschallenge.org/sustainable-food-systems/",
                "portal_id": "masschallenge_ch",
                "source_name": "MassChallenge Switzerland Sustainable Food Systems",
                "default_sector": "Agroindústria & Subprodutos",
                "require_call_cue": False,
                "exclude_retail": True,
            },
        ]

        for cfg in html_targets:
            _, body, final_url, err = _http_get_text(cfg["url"], timeout=timeout, client=client)
            if err or not body:
                if errors_out is not None and err:
                    errors_out.append(f"{cfg['portal_id']}:{cfg['url']}:{err}")
                continue
            items = parse_html_challenge_sections(
                body,
                page_url=final_url,
                portal_id=cfg["portal_id"],
                source_name=cfg["source_name"],
                country="CH",
                default_sector=cfg["default_sector"],
                require_call_cue=cfg["require_call_cue"],
                exclude_retail_mentions=cfg["exclude_retail"],
                max_items=5,
            )
            _append_unique(items)

        # MassChallenge WP-JSON (pesquisa Switzerland)
        _, mc_posts, mc_err = _http_get_json(
            "https://masschallenge.org/wp-json/wp/v2/posts?search=switzerland&per_page=12",
            timeout=timeout,
            client=client,
        )
        if mc_err and errors_out is not None:
            errors_out.append(f"masschallenge_ch:wp_json:{mc_err}")
        elif mc_posts:
            _append_unique(
                parse_wp_json_posts(
                    mc_posts,
                    portal_id="masschallenge_ch",
                    source_name="MassChallenge Switzerland",
                    country="CH",
                    require_call_cue=True,
                    default_sector="Agroindústria & Subprodutos",
                )
            )

        return collected

    return _cached_portal_fetch(
        cache_source="open_innovation_ch_v1",
        cache_key_query="ch_portals_all",
        provider="ch_open_innovation_portals",
        operation="fetch_ch_portals",
        fetcher=_fetch,
        use_cache=use_cache,
        db_path=db_path,
    )


# =============================================================================
# 3. CONECTOR ESPANHA (THECIRCULARLAB, PACKNET, SUSCHEM-ES, MATERPLAT, FOOD4LIFE)
# =============================================================================
def fetch_es_open_innovation_portals(
    *,
    use_cache: bool = True,
    db_path: Optional[str] = None,
    timeout: float = DEFAULT_HTTP_TIMEOUT,
    client: Optional[httpx.Client] = None,
    errors_out: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """
    Extrai secções públicas de Retos / Demandas Tecnológicas / Convocatorias / Innovación Abierta de:
    - TheCircularLab (Ecoembes)
    - Packnet
    - SusChem-España (portal + InnogetCloud Marketplace)
    - Materplat
    - Food for Life-Spain & FIAB
    """
    def _fetch() -> List[Dict[str, Any]]:
        collected: List[Dict[str, Any]] = []
        seen_keys: set[str] = set()

        def _append_unique(items: List[Dict[str, Any]]) -> None:
            for it in items:
                key = f"{it['portal_id']}::{it['source_url']}::{_strip_accents(it['title']).lower()[:70]}"
                if key not in seen_keys:
                    seen_keys.add(key)
                    collected.append(it)

        # 1. HTML direto de páginas de Retos / Convocatorias
        es_html_targets = [
            {
                "url": "https://www.thecircularlab.com/convocatorias/",
                "portal_id": "thecircularlab_es",
                "source_name": "TheCircularLab (Ecoembes ES)",
                "default_sector": "Embalagens & Plásticos",
                "require_call_cue": False,
            },
            {
                "url": "https://materplat.org/open-innovation/",
                "portal_id": "materplat_es",
                "source_name": "MATERPLAT Open Innovation (ES)",
                "default_sector": "Tintas, Resinas & Químicos",
                "require_call_cue": False,
            },
            {
                "url": "https://materplat.org/convocatorias-de-i-d-i/",
                "portal_id": "materplat_es",
                "source_name": "MATERPLAT Convocatorias I+D+i (ES)",
                "default_sector": "Tintas, Resinas & Químicos",
                "require_call_cue": True,
            },
            {
                "url": "https://www.suschem-es.org/",
                "portal_id": "suschem_es",
                "source_name": "SusChem-España",
                "default_sector": "Tintas, Resinas & Químicos",
                "require_call_cue": True,
            },
        ]
        for cfg in es_html_targets:
            _, body, final_url, err = _http_get_text(cfg["url"], timeout=timeout, client=client)
            if err or not body:
                if errors_out is not None and err:
                    errors_out.append(f"{cfg['portal_id']}:{cfg['url']}:{err}")
                continue
            _append_unique(
                parse_html_challenge_sections(
                    body,
                    page_url=final_url,
                    portal_id=cfg["portal_id"],
                    source_name=cfg["source_name"],
                    country="ES",
                    default_sector=cfg["default_sector"],
                    require_call_cue=cfg["require_call_cue"],
                    max_items=6,
                )
            )

        # 2. SusChem-España InnogetCloud Marketplace
        _, sc_body, sc_url, sc_err = _http_get_text(
            "https://suschem-spain.innogetcloud.com/", timeout=timeout, client=client
        )
        if sc_err and errors_out is not None:
            errors_out.append(f"suschem_es:innoget:{sc_err}")
        elif sc_body:
            _append_unique(parse_suschem_innoget_html(sc_body, base_url=sc_url))

        # 3. Endpoints WP-JSON oficiais das plataformas ES
        es_wp_targets = [
            (
                "https://www.thecircularlab.com/wp-json/wp/v2/posts?per_page=20",
                "thecircularlab_es",
                "TheCircularLab (Ecoembes ES)",
                "Embalagens & Plásticos",
            ),
            (
                "https://packnet.es/wp-json/wp/v2/posts?per_page=20",
                "packnet_es",
                "Packnet — Plataforma del Envase y Embalaje (ES)",
                "Embalagens & Plásticos",
            ),
            (
                "https://materplat.org/wp-json/wp/v2/posts?per_page=20",
                "materplat_es",
                "MATERPLAT (ES)",
                "Tintas, Resinas & Químicos",
            ),
            (
                "https://foodforlife-spain.es/wp-json/wp/v2/posts?per_page=20",
                "foodforlife_es",
                "Food for Life-Spain (ES)",
                "Agroindústria & Subprodutos",
            ),
            (
                "https://fiab.es/wp-json/wp/v2/posts?per_page=15",
                "foodforlife_es",
                "FIAB / Food for Life-Spain (ES)",
                "Agroindústria & Subprodutos",
            ),
        ]
        for ep, pid, sname, def_sec in es_wp_targets:
            _, posts, err = _http_get_json(ep, timeout=timeout, client=client)
            if err and errors_out is not None:
                errors_out.append(f"{pid}:wp_json:{err}")
                continue
            if posts:
                _append_unique(
                    parse_wp_json_posts(
                        posts,
                        portal_id=pid,
                        source_name=sname,
                        country="ES",
                        require_call_cue=True,
                        default_sector=def_sec,
                    )
                )

        return collected

    return _cached_portal_fetch(
        cache_source="open_innovation_es_v1",
        cache_key_query="es_portals_all",
        provider="es_open_innovation_portals",
        operation="fetch_es_portals",
        fetcher=_fetch,
        use_cache=use_cache,
        db_path=db_path,
    )


# =============================================================================
# 4. CONECTOR PORTUGAL (ANI / BFK + PORTAIS CORPORATIVOS INDUSTRIAIS PT)
# =============================================================================
def fetch_pt_open_innovation_portals(
    *,
    use_cache: bool = True,
    db_path: Optional[str] = None,
    timeout: float = DEFAULT_HTTP_TIMEOUT,
    client: Optional[httpx.Client] = None,
    errors_out: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """
    Extrai programas corporativos e desafios abertos de inovação em Portugal:
    - ANI / Born from Knowledge (`ani.pt` WP-JSON + HTML e tentativa resiliente em `bfk.ani.pt`)
    - Portais corporativos públicos de grupos industriais PT (Bondalti, Corticeira Amorim,
      The Navigator Company, Sonae Arauco, Simoldes, Sogrape, BA Glass, Logoplaste, Hovione).
    """
    def _fetch() -> List[Dict[str, Any]]:
        collected: List[Dict[str, Any]] = []
        seen_keys: set[str] = set()

        def _append_unique(items: List[Dict[str, Any]]) -> None:
            for it in items:
                key = f"{it['portal_id']}::{_strip_accents(it['title']).lower()[:80]}"
                if key not in seen_keys:
                    seen_keys.add(key)
                    collected.append(it)

        # 1. ANI WP-JSON (chamamentos, concursos, Born from Knowledge, EIT, EIC, desafios industriais)
        _, ani_posts, ani_err = _http_get_json(
            "https://ani.pt/wp-json/wp/v2/posts?per_page=25",
            timeout=timeout,
            client=client,
        )
        if ani_err and errors_out is not None:
            errors_out.append(f"ani_pt:wp_json:{ani_err}")
        elif ani_posts:
            _append_unique(
                parse_wp_json_posts(
                    ani_posts,
                    portal_id="ani_pt",
                    source_name="ANI / Born from Knowledge (PT)",
                    country="PT",
                    require_call_cue=True,
                    default_sector="Embalagens & Plásticos",
                )
            )

        # Tentativa resiliente em bfk.ani.pt (timeout curto para nunca bloquear se indisponível)
        _, bfk_body, bfk_url, bfk_err = _http_get_text(
            "https://bfk.ani.pt/", timeout=min(4.0, timeout), client=client
        )
        if bfk_err and errors_out is not None:
            errors_out.append(f"ani_bfk_pt:{bfk_err}")
        elif bfk_body:
            _append_unique(
                parse_html_challenge_sections(
                    bfk_body,
                    page_url=bfk_url,
                    portal_id="ani_pt",
                    source_name="ANI / Born from Knowledge (PT)",
                    country="PT",
                    require_call_cue=True,
                    max_items=5,
                )
            )

        # 2. Portais corporativos de inovação aberta de grupos industriais PT
        for corp in PT_CORPORATE_OPEN_INNOVATION_SOURCES:
            corp_found = 0
            for url in corp["urls"]:
                _, body, final_url, err = _http_get_text(url, timeout=timeout, client=client)
                if err or not body:
                    if errors_out is not None and err:
                        errors_out.append(f"{corp['portal_id']}:{url}:{err}")
                    continue
                items = parse_html_challenge_sections(
                    body,
                    page_url=final_url,
                    portal_id=corp["portal_id"],
                    source_name=corp["source_name"],
                    country="PT",
                    company_name=corp["company_name"],
                    company_website=corp["company_website"],
                    default_sector=corp["sector"],
                    require_call_cue=False,
                    max_items=3,
                )
                if items:
                    _append_unique(items)
                    corp_found += len(items)
                    if corp_found >= 3:
                        break

        return collected

    return _cached_portal_fetch(
        cache_source="open_innovation_pt_v1",
        cache_key_query="pt_portals_all",
        provider="pt_open_innovation_portals",
        operation="fetch_pt_portals",
        fetcher=_fetch,
        use_cache=use_cache,
        db_path=db_path,
    )


# =============================================================================
# 5. MATCH AUTOMÁTICO, PORTA DE ADMISSÃO INDUSTRIAL & PERSISTÊNCIA IDEMPOTENTE
# =============================================================================
def _tokenize_core_name(name: str) -> List[str]:
    """Devolve tokens nucleares (>= 3 chars) de um nome empresarial sem sufixos legais."""
    norm = normalize_canonical_company_name(name)
    generic_industry = {
        "industria", "industrias", "industrial", "industriais", "comercio", "servicos",
        "servicios", "solucoes", "soluciones", "solutions", "tecnologia", "tecnologias",
        "technology", "systems", "sistemas", "company", "holding", "sgps", "ag", "gmbh",
        "swiss", "suisse", "schweiz", "europe", "european", "international", "global",
        "packaging", "plastics", "chemicals", "materials", "food", "textiles",
    }
    return [tok for tok in norm.split() if len(tok) >= 3 and tok not in generic_industry]


def _find_lead_by_country_and_core_tokens(
    conn: Any,
    *,
    company_name: str,
    country: str,
) -> Tuple[Optional[int], str]:
    """Match complementar por país + tokens nucleares quando nome canónico tem variação de grupo/marca."""
    target_tokens = set(_tokenize_core_name(company_name))
    if not target_tokens:
        return None, ""
    ctry = normalize_country_code(country)
    c = conn.cursor()
    c.execute(
        "SELECT id, company_name, UPPER(TRIM(COALESCE(country, 'PT'))) AS ctry FROM leads"
    )
    best_id: Optional[int] = None
    best_overlap = 0.0

    for row in c.fetchall():
        lid = int(row["id"] if isinstance(row, dict) or hasattr(row, "keys") else row[0])
        other_name = str(row["company_name"] if isinstance(row, dict) or hasattr(row, "keys") else row[1] or "")
        other_ctry = normalize_country_code(str(row["ctry"] if isinstance(row, dict) or hasattr(row, "keys") else row[2] or "PT"))
        if other_ctry != ctry:
            continue
        other_tokens = set(_tokenize_core_name(other_name))
        if not other_tokens:
            continue
        inter = target_tokens & other_tokens
        if not inter:
            continue
        # Exigir todos os tokens nucleares do mais curto (mín. 1 token distintivo >= 6 chars, ou >= 2 tokens)
        min_len = min(len(target_tokens), len(other_tokens))
        if len(inter) == min_len and (len(inter) >= 2 or max(len(t) for t in inter) >= 6):
            score = len(inter) / max(len(target_tokens), len(other_tokens))
            if score > best_overlap:
                best_overlap = score
                best_id = lid

    if best_id is not None:
        return best_id, "country_core_tokens"
    return None, ""


def _infer_existing_lead_from_challenge_text(
    conn: Any,
    challenge: Dict[str, Any],
) -> Tuple[Optional[int], str, str]:
    """
    Quando o portal (ex.: Packnet, Materplat, ANI) não fornece campo `company_name` separado,
    tenta identificar se alguma empresa industrial JÁ indexada na tabela `leads` (no mesmo país)
    é mencionada explicitamente no título/excerto do desafio (match com fronteira de palavra).
    """
    title = str(challenge.get("title") or "")
    excerpt = str(challenge.get("excerpt") or "")
    blob = _strip_accents(f"{title} {excerpt}").lower()
    if len(blob) < 20:
        return None, "", ""

    ctry = normalize_country_code(str(challenge.get("country") or "PT"))
    c = conn.cursor()
    c.execute(
        "SELECT id, company_name, website, UPPER(TRIM(COALESCE(country, 'PT'))) AS ctry FROM leads"
    )
    for row in c.fetchall():
        lid = int(row["id"] if isinstance(row, dict) or hasattr(row, "keys") else row[0])
        cname = str(row["company_name"] if isinstance(row, dict) or hasattr(row, "keys") else row[1] or "")
        cweb = str(row["website"] if isinstance(row, dict) or hasattr(row, "keys") else row[2] or "")
        octry = normalize_country_code(str(row["ctry"] if isinstance(row, dict) or hasattr(row, "keys") else row[3] or "PT"))
        if octry != ctry:
            continue
        if is_blocked_portal_or_institution(cname, cweb):
            continue
        norm_cname = normalize_canonical_company_name(cname)
        if len(norm_cname) < 6:
            continue
        if re.search(rf"(?<![a-z0-9]){re.escape(norm_cname)}(?![a-z0-9])", blob):
            return lid, cname, "text_existing_lead_mention"
    return None, "", ""


def _validate_ch_extra_blacklist(company_name: str, website: str, activity_text: str) -> Tuple[bool, str]:
    """Reutiliza a blacklist rígida CH (`ch_discovery.is_ch_blacklisted_entity`) quando disponível."""
    try:
        from .ch_discovery import is_ch_blacklisted_entity
        blocked, reason = is_ch_blacklisted_entity(company_name, website, activity_text)
        return (not blocked), (reason or "")
    except Exception:
        return True, ""


def _persist_signal_and_upgrade_lead(
    conn: Any,
    lead_id: int,
    challenge: Dict[str, Any],
    *,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """
    Upsert idempotente de `Desafio de Inovação Aberta Ativo` em `lead_signals`,
    marca `leads.is_open_innovation = 1`, `tipo_dor_lead = 'Dor Explícita'` e aplica
    bónus `+20` em `lead_score` (capped em `100`, idempotente — nunca soma duas vezes).
    """
    c = conn.cursor()
    c.execute(
        "SELECT id, company_name, lead_score, COALESCE(is_open_innovation, 0) AS is_oi, tipo_dor_lead FROM leads WHERE id = ?",
        (lead_id,),
    )
    row = c.fetchone()
    if not row:
        return {"updated": False, "lead_id": lead_id}

    is_dict_like = isinstance(row, dict) or hasattr(row, "keys")
    current_score = int((row["lead_score"] if is_dict_like else row[2]) or 65)
    already_oi = bool(int((row["is_oi"] if is_dict_like else row[3]) or 0))

    # Verificar também se já existe algum sinal Open Innovation anterior (garantia dupla de idempotência)
    c.execute(
        "SELECT 1 FROM lead_signals WHERE lead_id = ? AND signal_type = ? LIMIT 1",
        (lead_id, OPEN_INNOVATION_SIGNAL_TYPE),
    )
    had_prior_oi_signal = c.fetchone() is not None

    bonus_applied = 0
    if already_oi or had_prior_oi_signal:
        new_score = min(100, current_score)
    else:
        new_score = min(100, current_score + 20)
        bonus_applied = new_score - current_score

    now = _now_iso()
    title = str(challenge.get("title") or "Desafio de Inovação Aberta")[:240]
    source_name = str(challenge.get("source_name") or "Portal de Inovação Aberta")[:160]
    excerpt = str(challenge.get("excerpt") or "")[:650]
    source_url = str(challenge.get("source_url") or "")[:500]

    if not dry_run:
        # Upsert idempotente em lead_signals (respeitando UNIQUE(lead_id, source_url, title))
        c.execute(
            "SELECT id FROM lead_signals WHERE lead_id = ? AND source_url = ? AND title = ?",
            (lead_id, source_url, title),
        )
        existing_sig = c.fetchone()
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
        else:
            c.execute(
                """
                INSERT INTO lead_signals (lead_id, signal_type, source_name, title, excerpt, source_url, detected_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (lead_id, OPEN_INNOVATION_SIGNAL_TYPE, source_name, title, excerpt, source_url, now),
            )

        c.execute(
            """
            UPDATE leads
            SET is_open_innovation = 1,
                tipo_dor_lead = ?,
                lead_score = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (PAIN_MATURITY_EXPLICIT, new_score, now, lead_id),
        )

    return {
        "updated": True,
        "lead_id": lead_id,
        "previous_score": current_score,
        "new_score": new_score,
        "bonus_applied": bonus_applied,
        "was_already_open_innovation": bool(already_oi or had_prior_oi_signal),
    }


def match_or_create_lead_for_portal_challenge(
    conn: Any,
    challenge: Dict[str, Any],
    *,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """
    Associa um desafio de portal a uma lead industrial existente ou cria uma nova lead
    APENAS se passar na Porta de Admissão Industrial (`quality_gates.evaluate_industrial_admission`)
    e NÃO for associação/portal/consórcio/universidade/retalho puro.

    Desafios sem empresa industrial promotora explícita (ex.: `TRCH*` anónimo da EEN ou desafio
    temático de Booster/Plataforma) são devolvidos com `status='unmatched'` para relatório
    estruturado `unmatched_portal_challenges`, sem poluir a tabela `leads`.
    """
    ensure_open_innovation_schema(conn)

    company_name = str(challenge.get("company_name") or "").strip()
    company_website = str(challenge.get("company_website") or "").strip()
    country = normalize_country_code(str(challenge.get("country") or "PT"))
    title = str(challenge.get("title") or "").strip()
    excerpt = str(challenge.get("excerpt") or "").strip()

    # 1. Caso exista empresa promotora explícita, rejeitar imediatamente se for associação/portal/retalho puro
    if company_name and is_blocked_portal_or_institution(company_name, company_website):
        return {
            "status": "rejected_non_industrial",
            "reason": f"portal_associacao_ou_retalho_bloqueado:{company_name}",
            "lead_id": None,
            "match_type": "",
            "challenge": challenge,
        }

    # 2. Tentar match com leads existentes
    matched_lead_id: Optional[int] = None
    match_type = ""

    if company_name or company_website:
        # 2a. Match canónico (NIF / domínio raiz / nome canónico fuzzy >= 90%)
        matched_lead_id, match_type = find_canonical_duplicate(
            conn,
            company_name=company_name,
            website=company_website,
            country=country,
        )
        # 2b. Match complementar por país + tokens nucleares
        if matched_lead_id is None and company_name:
            matched_lead_id, match_type = _find_lead_by_country_and_core_tokens(
                conn,
                company_name=company_name,
                country=country,
            )
    else:
        # 2c. Sem company_name explícito: tentar match seguro contra empresa já existente mencionada no texto
        matched_lead_id, inferred_name, match_type = _infer_existing_lead_from_challenge_text(conn, challenge)
        if matched_lead_id is not None and inferred_name:
            company_name = inferred_name

    if matched_lead_id is not None:
        upgrade = _persist_signal_and_upgrade_lead(conn, matched_lead_id, challenge, dry_run=dry_run)
        return {
            "status": "matched",
            "reason": match_type,
            "lead_id": matched_lead_id,
            "match_type": match_type,
            "score_update": upgrade,
            "challenge": challenge,
        }

    # 3. Se não há empresa industrial explícita, guardar apenas em `unmatched_portal_challenges`
    if not company_name:
        return {
            "status": "unmatched",
            "reason": "no_explicit_industrial_promoter",
            "lead_id": None,
            "match_type": "",
            "challenge": challenge,
        }

    # 4. Validar criação de nova lead pela Porta de Admissão Industrial obrigatória
    sector, primary_directive = infer_sector_and_directive(
        f"{title} {excerpt}",
        default_sector=str(challenge.get("sector") or "Embalagens & Plásticos"),
    )
    admitted, reject_reason, suggested_sector = evaluate_industrial_admission(
        company_name=company_name,
        website=company_website,
        sector=sector,
        activity_text=f"{title} {excerpt}",
        country=country,
        signal_origin=str(challenge.get("source_name") or ""),
    )
    if not admitted:
        return {
            "status": "rejected_non_industrial",
            "reason": reject_reason or "industrial_admission_rejected",
            "lead_id": None,
            "match_type": "",
            "challenge": challenge,
        }
    if country == "CH":
        ch_ok, ch_reason = _validate_ch_extra_blacklist(company_name, company_website, f"{title} {excerpt}")
        if not ch_ok:
            return {
                "status": "rejected_non_industrial",
                "reason": ch_reason or "ch_blacklist_rejected",
                "lead_id": None,
                "match_type": "",
                "challenge": challenge,
            }

    if suggested_sector:
        sector = suggested_sector

    # Limpar URL de terceiros se existir
    clean_website = "" if is_third_party_website(company_website) else company_website
    if clean_website and not clean_website.startswith(("http://", "https://")):
        clean_website = "https://" + clean_website

    tpl = SECTOR_TEMPLATES.get(sector) or SECTOR_TEMPLATES["Embalagens & Plásticos"]
    tax_rule = get_tax_incentive_rule(country)
    sifide_rate = float(tax_rule.get("rate", 0.0))
    now = _now_iso()
    base_score = 72
    initial_oi_score = min(100, base_score + 20)

    if dry_run:
        return {
            "status": "created_dry_run",
            "reason": "industrial_admission_passed",
            "lead_id": None,
            "match_type": "new_industrial_lead",
            "score_update": {"previous_score": base_score, "new_score": initial_oi_score, "bonus_applied": 20},
            "challenge": challenge,
        }

    c = conn.cursor()
    c.execute(
        """
        INSERT INTO leads (
            company_name, country, website, cae, cae_description,
            primary_directive, regulatory_trigger, regulatory_deadline, urgency_level,
            substrate_material, technical_challenge, target_trl, estimated_budget,
            lead_score, status, sifide_rate, signal_origin, sector,
            problem_summary, problem_category, tipo_dor_lead, is_open_innovation,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            company_name,
            country,
            clean_website,
            str(tpl.get("cae") or ""),
            str(tpl.get("cae_description") or ""),
            primary_directive or str(tpl.get("primary_directive") or "PPWR"),
            str(tpl.get("regulatory_trigger") or ""),
            str(tpl.get("regulatory_deadline") or "2026-2030"),
            str(tpl.get("urgency_level") or "Alta"),
            str(tpl.get("substrate_material") or ""),
            excerpt[:400] or str(tpl.get("technical_challenge") or ""),
            "TRL 4-6",
            float(tpl.get("estimated_budget") or 38000.0),
            base_score,  # `_persist_signal_and_upgrade_lead` aplica +20 idempotentemente -> 92
            "Novo",
            sifide_rate,
            str(challenge.get("source_name") or "Portal de Inovação Aberta"),
            sector,
            f"{title}: {excerpt[:260]}",
            OPEN_INNOVATION_SIGNAL_TYPE,
            PAIN_MATURITY_EXPLICIT,
            0,  # `_persist_signal_and_upgrade_lead` ativa para 1 + insere sinal + soma +20
            now,
            now,
        ),
    )
    new_lead_id = int(c.lastrowid)
    upgrade = _persist_signal_and_upgrade_lead(conn, new_lead_id, challenge, dry_run=False)
    return {
        "status": "created",
        "reason": "industrial_admission_passed",
        "lead_id": new_lead_id,
        "match_type": "new_industrial_lead",
        "score_update": upgrade,
        "challenge": challenge,
    }


# =============================================================================
# 6. ORQUESTRADOR PRINCIPAL
# =============================================================================
def run_open_innovation_portals(
    countries: Sequence[str] = ("PT", "ES", "CH"),
    *,
    dry_run: bool = False,
    use_cache: bool = True,
    db_path: Optional[str] = None,
    timeout: float = DEFAULT_HTTP_TIMEOUT,
) -> Dict[str, Any]:
    """
    Orquestrador completo dos conectores diretos de Portais de Inovação Aberta & EEN.
    ZERO chamadas a Serper.dev; cache PostgreSQL/SQLite obrigatória.
    Devolve métricas completas por portal, por país, leads matched, leads criadas
    e desafios temáticos/anónimos não-associados (`unmatched_portal_challenges`).
    """
    norm_countries = tuple(dict.fromkeys(normalize_country_code(c) for c in countries if c))
    target_db = db_path or DB_PATH
    portal_errors: List[str] = []
    all_challenges: List[Dict[str, Any]] = []

    with httpx.Client(headers=DEFAULT_HEADERS, timeout=_clamp_timeout(timeout), follow_redirects=True) as client:
        # 1. EEN Technology & R&D Requests para os países pedidos
        een_items = fetch_een_technology_requests(
            countries=norm_countries,
            use_cache=use_cache,
            db_path=target_db,
            timeout=timeout,
            client=client,
            errors_out=portal_errors,
        )
        all_challenges.extend(een_items)

        # 2. Portais Suíça
        if "CH" in norm_countries:
            all_challenges.extend(
                fetch_ch_open_innovation_portals(
                    use_cache=use_cache,
                    db_path=target_db,
                    timeout=timeout,
                    client=client,
                    errors_out=portal_errors,
                )
            )

        # 3. Portais Espanha
        if "ES" in norm_countries:
            all_challenges.extend(
                fetch_es_open_innovation_portals(
                    use_cache=use_cache,
                    db_path=target_db,
                    timeout=timeout,
                    client=client,
                    errors_out=portal_errors,
                )
            )

        # 4. Portais Portugal
        if "PT" in norm_countries:
            all_challenges.extend(
                fetch_pt_open_innovation_portals(
                    use_cache=use_cache,
                    db_path=target_db,
                    timeout=timeout,
                    client=client,
                    errors_out=portal_errors,
                )
            )

    # Deduplicação global de desafios recolhidos
    deduped: List[Dict[str, Any]] = []
    seen_ch: set[str] = set()
    for ch in all_challenges:
        ref = str(ch.get("reference_code") or "").strip().upper()
        key = (
            f"ref::{ref}"
            if ref
            else f"{ch.get('country')}::{ch.get('source_url')}::{_strip_accents(str(ch.get('title') or '')).lower()[:80]}"
        )
        if key not in seen_ch:
            seen_ch.add(key)
            deduped.append(ch)

    by_portal: Dict[str, Dict[str, int]] = {}
    by_country: Dict[str, Dict[str, int]] = {
        cc: {"fetched": 0, "matched": 0, "created": 0, "rejected": 0, "unmatched": 0}
        for cc in norm_countries
    }
    matched_lead_ids: List[int] = []
    created_lead_ids: List[int] = []
    unmatched_portal_challenges: List[Dict[str, Any]] = []
    matched_count = 0
    created_count = 0
    rejected_count = 0

    conn = get_db_connection(target_db)
    try:
        ensure_open_innovation_schema(conn)
        for ch in deduped:
            pid = str(ch.get("portal_id") or "unknown")
            cc = normalize_country_code(str(ch.get("country") or "PT"))
            by_portal.setdefault(pid, {"fetched": 0, "matched": 0, "created": 0, "rejected": 0, "unmatched": 0})
            by_country.setdefault(cc, {"fetched": 0, "matched": 0, "created": 0, "rejected": 0, "unmatched": 0})
            by_portal[pid]["fetched"] += 1
            by_country[cc]["fetched"] += 1

            res = match_or_create_lead_for_portal_challenge(conn, ch, dry_run=dry_run)
            st = res.get("status")
            if st == "matched":
                matched_count += 1
                by_portal[pid]["matched"] += 1
                by_country[cc]["matched"] += 1
                if res.get("lead_id") is not None and int(res["lead_id"]) not in matched_lead_ids:
                    matched_lead_ids.append(int(res["lead_id"]))
            elif st in ("created", "created_dry_run"):
                created_count += 1
                by_portal[pid]["created"] += 1
                by_country[cc]["created"] += 1
                if res.get("lead_id") is not None and int(res["lead_id"]) not in created_lead_ids:
                    created_lead_ids.append(int(res["lead_id"]))
            elif st == "rejected_non_industrial":
                rejected_count += 1
                by_portal[pid]["rejected"] += 1
                by_country[cc]["rejected"] += 1
                unmatched_portal_challenges.append({
                    **ch,
                    "unmatched_reason": res.get("reason") or "rejected_non_industrial",
                })
            else:
                by_portal[pid]["unmatched"] += 1
                by_country[cc]["unmatched"] += 1
                unmatched_portal_challenges.append({
                    **ch,
                    "unmatched_reason": res.get("reason") or "no_explicit_industrial_promoter",
                })

        if not dry_run:
            conn.commit()
    finally:
        conn.close()

    report: Dict[str, Any] = {
        "status": "ok",
        "dry_run": dry_run,
        "countries": list(norm_countries),
        "signal_type": OPEN_INNOVATION_SIGNAL_TYPE,
        "total_challenges_fetched": len(deduped),
        "matched_existing_leads": matched_count,
        "created_new_leads": created_count,
        "rejected_non_industrial": rejected_count,
        "unmatched_count": len(unmatched_portal_challenges),
        "by_portal": by_portal,
        "by_country": by_country,
        "matched_lead_ids": matched_lead_ids,
        "created_lead_ids": created_lead_ids,
        "unmatched_portal_challenges": unmatched_portal_challenges,
        "portal_errors": portal_errors,
        "executed_at": _now_iso(),
    }

    # Guardar snapshot estruturado de desafios temáticos/anónimos em scientific_cache
    if not dry_run and unmatched_portal_challenges:
        try:
            set_cached(
                "open_innovation_unmatched_report",
                "latest::" + ",".join(sorted(norm_countries)),
                {
                    "executed_at": report["executed_at"],
                    "countries": list(norm_countries),
                    "count": len(unmatched_portal_challenges),
                    "challenges": unmatched_portal_challenges,
                },
                db_path=target_db,
            )
        except Exception:
            pass

    return report


__all__ = [
    "OPEN_INNOVATION_SIGNAL_TYPE",
    "ensure_open_innovation_schema",
    "clean_html_text",
    "is_boilerplate_text",
    "is_science351_relevant",
    "is_blocked_portal_or_institution",
    "infer_sector_and_directive",
    "parse_een_partnering_html",
    "parse_een_rss_xml",
    "parse_wp_json_posts",
    "parse_html_challenge_sections",
    "parse_suschem_innoget_html",
    "fetch_een_technology_requests",
    "fetch_ch_open_innovation_portals",
    "fetch_es_open_innovation_portals",
    "fetch_pt_open_innovation_portals",
    "match_or_create_lead_for_portal_challenge",
    "run_open_innovation_portals",
]
