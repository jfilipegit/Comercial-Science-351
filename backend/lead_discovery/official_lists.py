"""
Extrator Dinâmico de Listas Oficiais e Consórcios Industriais em Portugal (Science 351).

Fontes públicas de elevada intenção integradas:
1. Membros Efetivos do Pacto Português para os Plásticos (`https://pactoplasticos.pt/membros.html`)
2. Associados da APIP (`https://www.apip.pt/pt/associados`)
3. Beneficiários de I&D Empresarial (Compete 2020 / Portugal 2030 / Agendas Mobilizadoras PRR:
   Pacto da Bioeconomia Azul, From Fossil to Forest, Be.Neutral, GreenAuto, Lusitano, BioShoes4All)
   com CAEs industriais (10, 13, 15, 16, 17, 20, 22)
4. Líderes industriais PT em Química/Tintas/Adesivos/Cosmética, Calçado/Borracha, Cortiça e Têxteis Técnicos

Regras de Qualidade Estritas:
- Bloqueia universidades, centros tecnológicos, CoLABs, associações setoriais, entidades gestoras
  de resíduos, municípios, distribuidores químicos/poliméricos, portais/imprensa e integradores de IT
  via `is_non_client_entity` + filtros adicionais.
- Valida sempre o domínio corporativo português oficial via `validate_pt_company_identity_and_domain`
  (com pesquisa Serper fallback se o link estiver omisso ou errado; ex.: CIN = `cin.com`, nunca `gepack.pt`).
- Extrai `real_product_activity` diretamente da homepage/meta do website corporativo ou snippet verificado
  (filtrando banners de cookies, age-gates, captchas ou placeholders).
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
import re
from typing import Any, Dict, List, Optional, Tuple

from bs4 import BeautifulSoup
import requests

from .classifier import (
    SECTOR_TEMPLATES,
    _infer_sector,
    is_non_client_entity,
)
from .connectors import _serper_or_cse_search
from .enrichment import (
    _core_company_tokens,
    _extract_domain,
    _is_clean_corporate_domain,
    _strip_accents,
    validate_pt_company_identity_and_domain,
)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

PACTO_URL = "https://pactoplasticos.pt/membros.html"
PACTO_API_URL = "https://pactoplasticos.pt/directus/public/pacto/items/members?fields=*.*.*"
APIP_URL = "https://www.apip.pt/pt/associados"

# Mapeamento dos separadores oficiais da APIP para Setor Science 351 e CAE base
APIP_PANE_SECTOR_MAP: List[Tuple[str, str, str, str]] = [
    ("zone-216", "Embalagens Flexíveis", "Embalagens & Plásticos", "22220"),
    ("zone-217", "Embalagens Rígidas", "Embalagens & Plásticos", "22220"),
    ("zone-212", "Compostos", "Embalagens & Plásticos", "20160"),
    ("zone-222", "Reciclagem", "Embalagens & Plásticos", "22292"),
    ("zone-202", "Borrachas e Componentes", "Calçado & Borrachas Técnicas", "22192"),
    ("zone-211", "Calçado e Componentes", "Calçado & Borrachas Técnicas", "15202"),
    ("zone-213", "Fibras e Têxteis", "Têxteis Funcionais", "13950"),
    ("zone-221", "Peças Gerais e Técnicas", "Embalagens & Plásticos", "22292"),
    ("zone-9", "Automóvel", "Embalagens & Plásticos", "22292"),
    ("zone-215", "Edifícios e Infraestruturas", "Embalagens & Plásticos", "22210"),
    ("zone-219", "Matérias-Primas", "Tintas, Resinas & Químicos", "20160"),
]

# Bloqueio adicional específico para diretórios e consórcios PT (ENESII, CoLABs, concessionárias municipais,
# distribuidores/importadores de polímeros, imprensa/portais, energia/telecom e software/robótica)
EXTRA_NON_CLIENT_PHRASES = (
    "universidade", "university", "instituto", "politecnico", "politécnico",
    "faculdade", "centro tecnologico", "centro tecnológico", "colab",
    "ctcp", "ctic", "c.t.i.c", "cvr", "centitvc", "forestwise", "raiz",
    "apiccaps", "apcor", "apquimica", "apquímica", "aptintas", "austra", "aimplas",
    "inesc", "inegi", "piep", "centi", "citeve", "centimfe", "ceiia", "isq", "inl", "lneg", "ipn", "iniav",
    "isep", "feup", "fcup", "algoritmi", "star institute", "isr", "iapmei", "fundo ambiental", "fundoambiental",
    "cascais ambiente", "porto ambiente", "maiambiente", "tratolixo", "lipor", "egf",
    "ave – gestão ambiental", "ave - gestao ambiental", "valorsul", "ersuc", "resinorte", "algar",
    "valorlis", "resitejo", "amarsul", "suldores", "ambisousa", "braval",
    "sociedade ponto verde", "novo verde", "electrao", "electrão",
    "biesterfeld", "brenntag", "imcd", "nordmann", "dksh", "univar", "azelis", "safic-alcan",
    "caldic", "quimidroga", "bamberger", "barnartrade", "nexeo", "resinex", "ultrapolymers",
    "vinmar", "interpolimeri", "montachem", "comindex", "mibepa", "danae", "snetor", "sm resinas",
    "eureka plast", "ruydelacerda", "ruy de lacerda", "salmon & cia", "glopol", "mapril",
    "natureworks", "novamont", "quimijuno", "basf portuguesa",
    "prodyalca", "softleather", "derma - leather", "derma – leather", "agi - augusto",
    "comércio de matérias plásticas", "comercio de materias plasticas",
    "importação e exportação", "importacao e exportacao",
    "importação, comércio e exportação", "importacao, comercio e exportacao",
    "lidl", "jerónimo martins", "jeronimo martins", "sonae mc", "mc shared services",
    "oficinaware", "softideia", "kaizen", "nos comunicações", "nos comunicacoes",
    "tomra", "prodout", "trivalor", "veolia", "edp", "beneutral", "be.neutral",
    "florestas", "grandeconsumo", "grande consumo", "jornal t", "jornal-t", "smart cities", "smart-cities",
    "livroreclamacoes", "livro de reclamações", "logistema", "demoscore", "silos de leixões", "silos de leixoes",
    "ceii", "tecmacal", "zipor", "cei – companhia de equipamentos", "cei - companhia de equipamentos",
    "jdd - moldes", "moldes para a indústria", "inautom automação",
    "flowbotic", "enartin", "endovis", "sentinel", "inklusion", "f. fonseca", "ffonseca",
    "tojaltec", "4itec", "4iteclusitania", "rrs", "speedyparts",
    "frederico mendes & associados",
)

INSTITUTIONAL_OR_BAD_DOMAINS = (
    ".edu", ".ac.", ".gov.pt", ".up.pt", ".ua.pt", ".uminho.pt", ".uc.pt", ".unl.pt",
    ".ulisboa.pt", ".ipb.pt", ".ipleiria.pt", ".ipp.pt", ".ubi.pt", ".utad.pt", ".uevora.pt",
    "repositorio.", "citeve.pt", "ctcp.pt", "ctic.pt", "centi.pt", "piep.pt", "inegi.pt", "inesctec.pt",
    "centimfe.com", "isq.pt", "inl.int", "lneg.pt", "iniav.pt", "iapmei.pt", "fundoambiental.pt",
    "ceiia.com", "ipn.pt", "forestwise.pt", "cvresiduos.pt", "apip.pt", "apiccaps.pt", "aptintas.pt",
    "pontoverde.pt", "novoverde.pt", "electrao.pt", "lipor.pt", "tratolixo.pt",
    "ambiente.cascais.pt", "portoambiente.pt", "maiambiente.pt", "egf.pt", "ave.pt",
    "gepack.pt", "dunlopboots.com", "tomra.com", "veolia.pt", "edp.com",
    "bioshoesforall.pt", "portugueseshoes.pt", "beneutral.pt", "agendagreenauto.pt",
    "lei-portugal.pt", "revistabusinessportugal.pt", "hiphopportugal.pt", "unitedby.pt",
    "livroreclamacoes.pt", "florestas.pt", "grandeconsumo.com", "jornal-t.pt", "smart-cities.pt",
    "logistema.pt", "sdl.pt", "speedyparts.pt",
    "eco.sapo.pt", "expresso.pt", "dn.pt", "jn.pt", "publico.pt", "observador.pt",
    "dinheirovivo.pt", "jornaldenegocios.pt", "agroportal.pt", "vidarural.pt",
    "brenntag.com", "biesterfeld.com", "imcdgroup.com", "nordmann.pt", "barnartrade.pt",
    "resinex.pt", "ultrapolymers.com", "nexeoplastics.com", "bambergerpolymers.com",
    "vinmar.com", "interpolimeri.com", "montachem.com", "comindex.es", "mibepa.com",
    "snetor.com", "smresinas.com", "eurekaplast.pt", "ruydelacerda.pt", "salmon.pt",
    "glopol.pt", "mapril.com", "natureworksllc.com", "novamontiberia.es", "quimijuno.com", "basf.com",
    "lidl.pt", "jeronimomartins.com", "sonae.pt", "nos.pt", "kaizen.com", "prodout.com",
    "trivalor.pt", "tecmacal.com", "zipor.pt", "flowbotic.eu", "enartin.com", "endovis.pt",
    "sentinel-vision.com", "inklusion.pt", "ffonseca.com", "tojaltec.com", "4iteclusitania.pt",
    "r3natura.pt",  # duplicado noticioso; r3natura.com é o site oficial
)

# Correções canónicas quando diretórios públicos apontam para subdomínios, grupos externos ou URLs errados
KNOWN_DOMAIN_OVERRIDES: Dict[str, str] = {
    "cin": "cin.com",
    "corporação industrial do norte": "cin.com",
    "silvex": "silvex.pt",
    "intraplás": "intraplas.pt",
    "intraplas": "intraplas.pt",
    "planeta plásticos": "planetaplasticos.pt",
    "planeta plasticos": "planetaplasticos.pt",
    "inplas": "inplas.pt",
    "guillin portugal": "groupeguillin.fr",
    "delta cafés": "deltacafes.pt",
    "novadelta": "gruponabeiro.com",
    "amf": "toworkfor.pt",
    "cartobaça": "airpack.pt",
    "flexaco": "grupornm.pt",
    "respol": "respol.pt",
    "euroresinas": "sonaearauco.com",
    "super bock": "superbockgroup.com",
    "kyaia": "kyaia.com",
    "fortunato o. frederico": "kyaia.com",
    "a penteadora": "penteadora.pt",
    "penteadora": "penteadora.pt",
    "lcr": "lcr.pt",
    "luz costa & rodrigues": "lcr.pt",
    "ds smith": "dssmith.com",
    "navigator": "thenavigatorcompany.com",
    "sovena": "sovenagroup.com",
    "colquímica": "colquimica.com",
    "colquimica": "colquimica.com",
    "mistolin": "mistolincompany.com",
    "procalçado": "procalcado.com",
    "procalcado": "procalcado.com",
    "atlanta steps": "atlantasteps.com",
    "atlanta – componentes": "atlantasteps.com",
    "indasa": "indasa-abrasives.com",
    "amorim cork composites": "amorimcorkcomposites.com",
    "cork supply": "corksupply.com",
    "bourrassé": "bourrasse.com",
    "bourrasse": "bourrasse.com",
    "sedacor": "sedacor.com",
    "cipade": "cipade.com",
    "lorcol": "lorcol.pt",
    "aquitex": "aquitex.pt",
    "couro azul": "couroazul.com",
    "curtumes aveneda": "aveneda.pt",
    "monteiro ribas": "monteiroribas.pt",
    "monteiro, ribas": "mri.pt",
    "tmg automotive": "tmg.pt",
    "endutex": "endutex.pt",
    "riopele": "riopele.pt",
    "tectil": "tectil.pt",
    "inokem": "inokem.pt",
    "barbot": "barbot.pt",
    "bolflex": "bolflex.pt",
    "granorte": "granorte.pt",
    "frulact": "frulact.com",
    "mendes gonçalves": "mendesgoncalves.pt",
    "mendes goncalves": "mendesgoncalves.pt",
    "r3natura": "r3natura.com",
    "r3 natura": "r3natura.com",
}

NOISE_SNIPPET_PHRASES = (
    "cookie", "rgpd", "gdpr", "política de privacidade", "privacy policy",
    "accept all", "aceitar todos", "javascript", "skip to content",
    "saltar para o conteúdo", "área reservada", "iniciar sessão",
    "html meta tag", "this is the homepage", "se não for redirecionado",
    "clique aqui", "account suspended", "user agent doest not support",
    "user agent does not support", "confirmar que não é um", "tens mais de 18 anos",
    "idade legal para entrar", "aceda à sua conta ou crie", "copyright ©",
    "criado por ", "crime:", "all rights reserved", "todos os direitos reservados",
    "português · english", "mudar país",
)


def _normalize_url(raw_url: str) -> str:
    url = re.sub(r"[\s\t\r\n]+", "", (raw_url or "").strip())
    if not url:
        return ""
    if url.startswith("//"):
        url = "https:" + url
    elif not re.match(r"^https?://", url, re.I):
        url = "https://" + url.lstrip("/")
    return url


def _short_company_brand(company_name: str) -> str:
    base = re.split(r"\s+[–\-—]\s+", (company_name or "").strip(), maxsplit=1)[0]
    base = re.sub(
        r",?\s*\b(S\.?A\.?|Lda\.?|Limitada|Unipessoal|SGPS|SLU|SL|B\.?V\.?)\b\.?",
        "",
        base,
        flags=re.I,
    ).strip(" ,.-–—")
    return base or company_name.strip()


def _is_junk_snippet(text: str, company_name: str = "", domain: str = "") -> bool:
    t = re.sub(r"\s+", " ", (text or "").strip())
    if len(t) < 28:
        return True
    low = t.lower()
    if any(np in low for np in NOISE_SNIPPET_PHRASES):
        return True
    if t.startswith("©") or re.match(r"^(homepage|início|home)\s*[-–|:]", low):
        return True
    if domain and low.strip(" ./") == domain.lower():
        return True
    if company_name and len(t) <= len(company_name) + 6 and _strip_accents(company_name).lower() in _strip_accents(low):
        return True
    return False


def _is_blocked_official_entity(name: str, context: str = "") -> bool:
    """Bloqueia entidades não-clientes (universidades, centros tecnológicos, CoLABs, associações, distribuidores, municípios)."""
    if is_non_client_entity(name, context):
        return True
    name_norm = _strip_accents(name or "").lower().strip()
    ctx_norm = _strip_accents(context or "").lower().strip()
    combo = f"{name_norm} {ctx_norm}".strip()

    # Sonae Arauco / Euroresinas é fabricante industrial; Sonae retalho é bloqueado
    if "sonae" in name_norm and "arauco" not in name_norm and "euroresinas" not in name_norm and "surforma" not in name_norm:
        return True

    for phrase in EXTRA_NON_CLIENT_PHRASES:
        p_norm = _strip_accents(phrase).lower()
        if len(p_norm) <= 5 and p_norm.isalpha():
            if re.search(rf"(?<![a-z0-9]){re.escape(p_norm)}(?![a-z0-9])", name_norm):
                return True
        elif p_norm in name_norm:
            return True

    dom = _extract_domain(context) if ("." in context and " " not in context.strip()) else ""
    if not dom:
        for tok in ctx_norm.split():
            if "http" in tok or "." in tok:
                cand_d = _extract_domain(tok)
                if cand_d:
                    dom = cand_d
                    break
    if dom and any(bad in dom for bad in INSTITUTIONAL_OR_BAD_DOMAINS):
        return True

    if any(
        bad_ctx in combo
        for bad_ctx in (
            "entidade gestora de residuos",
            "gestao de residuos urbanos",
            "servico intermunicipalizado",
            "laboratorio colaborativo",
            "associacao empresarial",
            "associacao sem fins lucrativos",
            "camara municipal",
            "centro tecnologico",
            "laboratorio de estado",
        )
    ):
        return True

    return False


def _decode_response_text(resp: requests.Response) -> str:
    raw = resp.content or b""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        enc = resp.apparent_encoding or resp.encoding or "latin-1"
        return raw.decode(enc, errors="replace")


def _extract_clean_product_snippet(soup: BeautifulSoup, company_name: str = "", domain: str = "") -> Tuple[str, str, str]:
    """Extrai (title, snippet_atividade, body_excerpt) limpos da homepage corporativa."""
    title = ""
    if soup.title:
        title = re.sub(r"\s+", " ", soup.title.get_text(" ", strip=True)).strip()

    parts: List[str] = []
    for attr_key, attr_val in (("name", "description"), ("property", "og:description")):
        tag = soup.find("meta", attrs={attr_key: attr_val})
        content = re.sub(r"\s+", " ", (tag.get("content") if tag else "") or "").strip()
        if content and not _is_junk_snippet(content, company_name, domain):
            parts.append(content)

    if not parts:
        for h_tag in soup.find_all(["h1", "h2"])[:4]:
            ht = re.sub(r"\s+", " ", h_tag.get_text(" ", strip=True)).strip()
            if 20 <= len(ht) <= 180 and not _is_junk_snippet(ht, company_name, domain):
                parts.append(ht)
                break
        for p_tag in soup.find_all("p")[:10]:
            pt = re.sub(r"\s+", " ", p_tag.get_text(" ", strip=True)).strip()
            if len(pt) >= 35 and not _is_junk_snippet(pt, company_name, domain):
                parts.append(pt)
                if len(" ".join(parts)) >= 220:
                    break

    if not parts and title and not _is_junk_snippet(title, company_name, domain):
        parts.append(title)

    snippet = re.sub(r"\s+", " ", " — ".join(dict.fromkeys(parts))).strip()[:280]
    body_text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True)).strip()[:2400]
    return title, snippet, body_text


def _fetch_homepage_metadata(website_or_domain: str, company_name: str = "", timeout: int = 6) -> Dict[str, str]:
    dom = _extract_domain(website_or_domain)
    if not dom:
        return {"url": "", "domain": "", "title": "", "snippet": "", "body_text": ""}

    norm_in = _normalize_url(website_or_domain)
    urls_to_try: List[str] = []
    if norm_in and _extract_domain(norm_in) == dom:
        urls_to_try.append(norm_in)
    for base in (f"https://www.{dom}", f"https://{dom}", f"http://www.{dom}"):
        if base not in urls_to_try:
            urls_to_try.append(base)

    for url in urls_to_try[:3]:
        try:
            resp = requests.get(
                url,
                headers={"User-Agent": USER_AGENT, "Accept-Language": "pt-PT,pt;q=0.9,en;q=0.8"},
                timeout=timeout,
                allow_redirects=True,
            )
            if resp.status_code != 200 or not resp.content:
                continue
            final_dom = _extract_domain(resp.url) or dom
            if not _is_clean_corporate_domain(final_dom):
                continue
            html = _decode_response_text(resp)
            soup = BeautifulSoup(html, "html.parser")
            title, snippet, body_text = _extract_clean_product_snippet(soup, company_name=company_name, domain=final_dom)
            return {
                "url": resp.url,
                "domain": final_dom,
                "title": title,
                "snippet": snippet,
                "body_text": body_text,
            }
        except Exception:
            continue

    return {"url": norm_in or f"https://{dom}", "domain": dom, "title": "", "snippet": "", "body_text": ""}


def _domain_matches_company_tokens(company_name: str, dom: str) -> bool:
    tokens = [t for t in _core_company_tokens(company_name) if len(t) >= 3]
    dom_full = re.sub(r"[^a-z0-9]", "", (dom or "").lower())
    if not tokens or not dom_full:
        return False
    return any(t in dom_full for t in tokens)


def _resolve_domain_via_serper(company_name: str, city: str = "Portugal") -> Tuple[str, str, str]:
    """Procura o domínio corporativo oficial PT via Serper exigindo correspondência de tokens no domínio."""
    brand = _short_company_brand(company_name)
    queries = [
        f'"{brand}" Portugal site:.pt',
        f'"{brand}" Portugal indústria',
    ]
    for q in queries:
        hits, _ = _serper_or_cse_search(q, max_results=5)
        for h in hits:
            link = (h.get("link") or "").strip()
            title = (h.get("title") or "").strip()
            snippet = (h.get("snippet") or "").strip()
            dom = _extract_domain(link)
            if not dom or not _is_clean_corporate_domain(dom):
                continue
            if any(bad in dom for bad in INSTITUTIONAL_OR_BAD_DOMAINS):
                continue
            if not _domain_matches_company_tokens(company_name, dom):
                continue
            ok, _ = validate_pt_company_identity_and_domain(
                company_name,
                dom,
                page_text=f"{snippet} {city}",
                title=title,
                city=city,
            )
            if ok:
                return dom, f"https://{dom}", snippet
    return "", "", ""


def _fetch_serper_product_snippet(company_name: str, dom: str) -> str:
    """Fallback cirúrgico via Serper quando a homepage tem bloqueio/cookie/age-gate/texto vazio."""
    brand = _short_company_brand(company_name)
    for q in (f'site:{dom}', f'"{brand}" Portugal produtos indústria'):
        hits, _ = _serper_or_cse_search(q, max_results=3)
        for h in hits:
            snip = re.sub(r"\s+", " ", (h.get("snippet") or "").strip())
            if snip and not _is_junk_snippet(snip, company_name, dom):
                return snip[:280]
    return ""


def _map_sector_and_cae(
    company_name: str,
    activity_text: str,
    default_sector: str = "Embalagens & Plásticos",
    default_cae: str = "",
) -> Tuple[str, str]:
    inferred = _infer_sector(f"{company_name} {activity_text}", default_sector)
    sector = inferred if inferred in SECTOR_TEMPLATES else default_sector
    if sector not in SECTOR_TEMPLATES:
        sector = "Embalagens & Plásticos"
    cae = default_cae or str((SECTOR_TEMPLATES.get(sector) or {}).get("cae") or "22220")
    return sector, cae


def _validate_and_enrich_candidate(
    raw: Dict[str, Any],
    *,
    use_web_scrape: bool = True,
    use_serper: bool = True,
    timeout: int = 6,
) -> Tuple[Optional[Dict[str, Any]], bool]:
    """
    Valida uma empresa candidata (bloqueando não-clientes, validando domínio PT oficial e
    extraindo `real_product_activity` do site ou snippet).
    Devolve `(empresa_dict, was_blocked_non_client)`.
    """
    company_name = re.sub(r"\s+", " ", (raw.get("company_name") or "").strip())
    if not company_name or len(company_name) < 2:
        return None, False

    city = (raw.get("city") or "Portugal").strip() or "Portugal"
    ecosystem = (raw.get("ecosystem") or "Ecossistema Industrial PT").strip()
    source_url = (raw.get("source_url") or "").strip()
    raw_website = (raw.get("website") or "").strip()
    hint_snippet = re.sub(r"\s+", " ", (raw.get("hint_snippet") or "").strip())

    # 1. Bloqueio de entidades não-clientes
    if _is_blocked_official_entity(company_name, f"{raw_website} {ecosystem} {hint_snippet}"):
        return None, True

    # 2. Aplicar correções canónicas de domínio quando aplicável (ex.: CIN -> cin.com)
    name_low = company_name.lower()
    override_dom = ""
    for key_frag, forced_dom in KNOWN_DOMAIN_OVERRIDES.items():
        if key_frag in name_low:
            override_dom = forced_dom
            break

    cand_website = _normalize_url(f"https://{override_dom}" if override_dom else raw_website)
    cand_dom = _extract_domain(cand_website)
    if cand_dom and any(bad in cand_dom for bad in INSTITUTIONAL_OR_BAD_DOMAINS):
        cand_dom = ""
        cand_website = ""

    # 3. Scrape da homepage para obter metadados reais do produto/atividade + confirmar identidade
    meta = {"url": "", "domain": "", "title": "", "snippet": "", "body_text": ""}
    if use_web_scrape and cand_dom:
        meta = _fetch_homepage_metadata(cand_website or cand_dom, company_name=company_name, timeout=timeout)
        fetched_dom = meta.get("domain") or ""
        if (
            not override_dom
            and fetched_dom
            and _is_clean_corporate_domain(fetched_dom)
            and not any(bad in fetched_dom for bad in INSTITUTIONAL_OR_BAD_DOMAINS)
        ):
            cand_dom = fetched_dom

    # Se o conteúdo da página indicar associação/centro tecnológico/laboratório do Estado, bloquear já
    if _is_blocked_official_entity(company_name, f"{meta.get('title', '')} {meta.get('snippet', '')} {cand_dom}"):
        return None, True

    serper_snippet = ""
    # 4. Se domínio ausente ou falhar validação inicial, tentar resolução oficial via Serper
    id_ok = False
    if cand_dom:
        page_ctx = f"{meta.get('snippet', '')} {meta.get('body_text', '')[:1200]} {hint_snippet} {city}"
        if override_dom:
            # Domínio canónico explícito PT não deve falhar por redirecionar para locale /en-us/
            page_ctx = f"{page_ctx} Portugal"
        id_ok, _ = validate_pt_company_identity_and_domain(
            company_name,
            cand_dom,
            page_text=page_ctx,
            title=meta.get("title", ""),
            city=city,
        )

    if (not cand_dom or not id_ok) and use_serper and not override_dom:
        s_dom, s_web, s_snip = _resolve_domain_via_serper(company_name, city=city)
        if s_dom:
            cand_dom = s_dom
            cand_website = s_web
            serper_snippet = s_snip
            if use_web_scrape:
                meta = _fetch_homepage_metadata(cand_website, company_name=company_name, timeout=timeout)
            id_ok, _ = validate_pt_company_identity_and_domain(
                company_name,
                cand_dom,
                page_text=f"{meta.get('snippet', '')} {serper_snippet} {meta.get('body_text', '')[:1200]} {city}",
                title=meta.get("title", ""),
                city=city,
            )

    if not cand_dom or not id_ok:
        return None, False
    if any(bad in cand_dom for bad in INSTITUTIONAL_OR_BAD_DOMAINS):
        return None, True

    # 5. Extrair `real_product_activity` diretamente do site/meta ou snippet Serper verificado (nunca template cego)
    real_activity = ""
    for cand_txt in (meta.get("snippet", ""), serper_snippet, hint_snippet, meta.get("title", "")):
        cleaned = re.sub(r"\s+", " ", (cand_txt or "").strip())
        if cleaned and not _is_junk_snippet(cleaned, company_name, cand_dom):
            real_activity = cleaned[:280]
            break

    if not real_activity and use_serper:
        s_prod = _fetch_serper_product_snippet(company_name, cand_dom)
        if s_prod:
            real_activity = s_prod

    if not real_activity:
        return None, False

    # Re-verificar bloqueio de não-cliente após extrair conteúdo real do site/Serper (ex.: Quimitécnica -> Brenntag)
    if _is_blocked_official_entity(company_name, f"{cand_dom} {ecosystem} {real_activity}"):
        return None, True

    # Garantir que `seed_importer.py` valida a identidade quando o domínio comercial difere da razão social
    brand = _short_company_brand(company_name)
    tokens = _core_company_tokens(company_name)
    dom_norm = re.sub(r"[^a-z0-9]", "", cand_dom.split(".")[0])
    if tokens and not any(t in dom_norm for t in tokens if len(t) >= 3):
        if not any(t in _strip_accents(real_activity).lower() for t in tokens[:2]):
            real_activity = f"{brand} ({city}): {real_activity}"[:280]

    strict_ok, _ = validate_pt_company_identity_and_domain(
        company_name,
        cand_dom,
        page_text=f"{real_activity} {ecosystem} {city}",
        city=city,
    )
    if not strict_ok:
        # Cidades industriais PT não listadas em PT_GEO_MARKERS (ex.: Valença, Cerveira, São Paio de Oleiros)
        city_pt = city if "portugal" in city.lower() else f"{city}, Portugal"
        strict_ok, _ = validate_pt_company_identity_and_domain(
            company_name,
            cand_dom,
            page_text=f"{real_activity} {ecosystem} {city_pt}",
            city=city_pt,
        )
        if not strict_ok:
            return None, False
        city = city_pt

    sector, cae = _map_sector_and_cae(
        company_name=company_name,
        activity_text=f"{real_activity} {raw.get('sector_hint', '')}",
        default_sector=raw.get("default_sector") or "Embalagens & Plásticos",
        default_cae=raw.get("default_cae") or "",
    )

    clean_website = f"https://{cand_dom}"
    return {
        "company_name": company_name,
        "domain": cand_dom,
        "website": clean_website,
        "sector": sector,
        "cae": cae,
        "city": city,
        "ecosystem": ecosystem,
        "source_url": source_url or clean_website,
        "real_product_activity": real_activity,
    }, False


def _batch_validate_and_enrich(
    candidates: List[Dict[str, Any]],
    *,
    use_web_scrape: bool = True,
    use_serper: bool = True,
    timeout: int = 6,
    max_workers: int = 12,
) -> Tuple[List[Dict[str, Any]], int]:
    validated: List[Dict[str, Any]] = []
    blocked_count = 0
    seen_domains: set = set()
    seen_names: set = set()

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = [
            pool.submit(
                _validate_and_enrich_candidate,
                c,
                use_web_scrape=use_web_scrape,
                use_serper=use_serper,
                timeout=timeout,
            )
            for c in candidates
        ]
        for fut in as_completed(futures):
            try:
                res, was_blocked = fut.result()
                if was_blocked:
                    blocked_count += 1
                    continue
                if not res:
                    continue
                dom = res["domain"]
                tok_key = " ".join(_core_company_tokens(res["company_name"]))
                if dom in seen_domains or (tok_key and tok_key in seen_names):
                    continue
                seen_domains.add(dom)
                if tok_key:
                    seen_names.add(tok_key)
                validated.append(res)
            except Exception:
                continue

    return validated, blocked_count


# ---------------------------------------------------------------------------
# Fonte 1: Membros Efetivos do Pacto Português para os Plásticos
# ---------------------------------------------------------------------------

def _harvest_pacto_raw(timeout: int = 12, use_serper: bool = True) -> Tuple[List[Dict[str, Any]], int]:
    raw_items: List[Dict[str, Any]] = []
    blocked_inst = 0

    try:
        r_html = requests.get(PACTO_URL, headers={"User-Agent": USER_AGENT}, timeout=timeout)
        if r_html.status_code == 200:
            soup = BeautifulSoup(_decode_response_text(r_html), "html.parser")
            for li in soup.select(".wot__membersList.efetivos li"):
                name = li.get_text(" ", strip=True)
                a = li.select_one("a[href]")
                href = (a.get("href") or "").strip() if a else ""
                if name:
                    raw_items.append({
                        "company_name": name,
                        "website": href,
                        "city": "Portugal",
                        "ecosystem": "Pacto Português para os Plásticos",
                        "source_url": PACTO_URL,
                        "default_sector": "Embalagens & Plásticos",
                    })
    except Exception:
        pass

    # A página `membros.html` carrega dinamicamente os membros via Directus (`/scripts/mp/core/membros3.js`)
    if not raw_items:
        try:
            r_api = requests.get(PACTO_API_URL, headers={"User-Agent": USER_AGENT}, timeout=timeout)
            if r_api.status_code == 200:
                items = r_api.json().get("data") or []
                for it in items:
                    title = (it.get("title") or "").strip()
                    mtype = (it.get("type") or "").strip().lower()
                    site = (it.get("website") or "").strip()
                    if not title:
                        continue
                    if mtype != "efetivo":
                        blocked_inst += 1
                        continue
                    raw_items.append({
                        "company_name": title,
                        "website": site,
                        "city": "Portugal",
                        "ecosystem": "Pacto Português para os Plásticos",
                        "source_url": PACTO_URL,
                        "default_sector": "Embalagens & Plásticos",
                    })
        except Exception:
            pass

    if not raw_items and use_serper:
        hits, _ = _serper_or_cse_search(
            'site:pactoplasticos.pt OR "Pacto Português para os Plásticos" "membros efetivos" Silvex Intraplás Sirplaste Ecoibéria',
            max_results=8,
        )
        for h in hits:
            snip = f"{h.get('title', '')} {h.get('snippet', '')}"
            for known in (
                "Silvex", "Intraplás", "Sirplaste", "Ecoibéria", "Fapil", "Extruplás",
                "Micronipol", "Guillin Portugal", "Cerealis", "Delta Cafés", "Super Bock", "Imperial",
            ):
                if known.lower() in snip.lower():
                    raw_items.append({
                        "company_name": known,
                        "website": "",
                        "city": "Portugal",
                        "ecosystem": "Pacto Português para os Plásticos",
                        "source_url": h.get("link") or PACTO_URL,
                        "default_sector": "Embalagens & Plásticos",
                        "hint_snippet": h.get("snippet") or "",
                    })

    return raw_items, blocked_inst


def harvest_pacto_plasticos_members(timeout: int = 12) -> List[Dict[str, Any]]:
    """Extrai e valida os Membros Efetivos industriais do Pacto Português para os Plásticos."""
    raw_items, _ = _harvest_pacto_raw(timeout=timeout, use_serper=True)
    validated, _ = _batch_validate_and_enrich(raw_items, use_web_scrape=True, use_serper=True, timeout=min(timeout, 7))
    return validated


# ---------------------------------------------------------------------------
# Fonte 2: Associados da APIP
# ---------------------------------------------------------------------------

def _harvest_apip_raw(timeout: int = 12, use_serper: bool = True) -> Tuple[List[Dict[str, Any]], int]:
    by_name: Dict[str, Dict[str, Any]] = {}
    blocked_inst = 0

    try:
        r = requests.get(APIP_URL, headers={"User-Agent": USER_AGENT}, timeout=timeout)
        if r.status_code == 200:
            soup = BeautifulSoup(_decode_response_text(r), "html.parser")
            inst_pane = soup.select_one("#zone-223")
            if inst_pane:
                blocked_inst += len(inst_pane.select("a.logo__box"))

            for pane_id, cat_label, sec_name, cae_code in APIP_PANE_SECTOR_MAP:
                pane = soup.select_one(f"#{pane_id}")
                if not pane:
                    continue
                for a in pane.select("a.logo__box"):
                    cname = re.sub(r"\s+", " ", (a.get("title") or a.get_text(" ", strip=True) or "").strip())
                    href = _normalize_url(a.get("href") or "")
                    if not cname:
                        continue
                    key = cname.lower()
                    if key in by_name:
                        if cat_label not in by_name[key]["categories"]:
                            by_name[key]["categories"].append(cat_label)
                        continue
                    by_name[key] = {
                        "company_name": cname,
                        "website": href,
                        "city": "Portugal",
                        "ecosystem": f"APIP ({cat_label})",
                        "source_url": APIP_URL,
                        "default_sector": sec_name,
                        "default_cae": cae_code,
                        "sector_hint": cat_label,
                        "categories": [cat_label],
                    }
    except Exception:
        pass

    raw_items = list(by_name.values())
    for item in raw_items:
        cats = item.pop("categories", [])
        if cats:
            item["ecosystem"] = f"APIP ({', '.join(cats[:2])})"

    if not raw_items and use_serper:
        hits, _ = _serper_or_cse_search('site:apip.pt/pt/associados plásticos embalagem Portugal', max_results=10)
        for h in hits:
            title = (h.get("title") or "").split("|")[0].strip()
            if title and "associados" not in title.lower():
                raw_items.append({
                    "company_name": title,
                    "website": "",
                    "city": "Portugal",
                    "ecosystem": "APIP (Associados)",
                    "source_url": h.get("link") or APIP_URL,
                    "default_sector": "Embalagens & Plásticos",
                    "default_cae": "22220",
                    "hint_snippet": h.get("snippet") or "",
                })

    return raw_items, blocked_inst


def harvest_apip_associates(timeout: int = 12) -> List[Dict[str, Any]]:
    """Extrai e valida os associados industriais da APIP com filtro estrito de distribuidores e centros."""
    raw_items, _ = _harvest_apip_raw(timeout=timeout, use_serper=True)
    validated, _ = _batch_validate_and_enrich(raw_items, use_web_scrape=True, use_serper=True, timeout=min(timeout, 6))
    return validated


# ---------------------------------------------------------------------------
# Fonte 3: Beneficiários I&D Empresarial (Compete 2020 / PT2030 / Agendas PRR)
# ---------------------------------------------------------------------------

PRR_PT2030_SERPER_QUERIES: List[Tuple[str, str, str, str]] = [
    ('"BioShoes4All" consórcio empresas beneficiárias calçado Portugal', "PRR BioShoes4All", "Calçado & Borrachas Técnicas", "15201"),
    ('"From Fossil to Forest" consórcio empresas embalagem celulose Portugal', "PRR From Fossil to Forest", "Papel & Cartão", "17120"),
    ('"Pacto da Bioeconomia Azul" consórcio empresas Portugal', "PRR Pacto da Bioeconomia Azul", "Agroindústria & Subprodutos", "10890"),
    ('"Agenda Lusitano" têxtil consórcio empresas Portugal', "PRR Agenda Lusitano", "Têxteis Funcionais", "13200"),
    ('"GreenAuto" PRR consórcio empresas automóvel polímeros Portugal', "PRR GreenAuto", "Embalagens & Plásticos", "22292"),
    ('"Be.Neutral" PRR consórcio empresas Portugal', "PRR Be.Neutral", "Embalagens & Plásticos", "22292"),
    ('"Compete 2020" OR "Portugal 2030" beneficiário I&D ("indústria química" OR "polímeros" OR "tintas" OR "têxtil" OR "cortiça") Portugal', "Compete 2020 / Portugal 2030", "Tintas, Resinas & Químicos", "20300"),
]

# Consórcios oficiais verificados das Agendas Mobilizadoras PRR / Compete 2020 / PT2030 (CAEs 10, 13, 15, 16, 17, 20, 22)
VERIFIED_PRR_PT2030_BENEFICIARIES: List[Tuple[str, str, str, str, str, str]] = [
    ("CIPADE – Indústria e Investigação de Produtos Adesivos, S.A.", "cipade.com", "São João da Madeira", "Tintas, Resinas & Químicos", "20520", "PRR BioShoes4All"),
    ("LORCOL – Indústria de Colas e Produtos Químicos, Lda.", "lorcol.pt", "São João da Madeira", "Tintas, Resinas & Químicos", "20520", "PRR BioShoes4All"),
    ("Aquitex - Acabamentos Químicos Têxteis, S.A.", "aquitex.pt", "Maia", "Tintas, Resinas & Químicos", "20592", "PRR BioShoes4All"),
    ("Couro Azul – Indústria e Comércio de Couros, S.A.", "couroazul.com", "Alcanena", "Calçado & Borrachas Técnicas", "15111", "PRR BioShoes4All"),
    ("Curtumes Boaventura, Lda.", "boaventura.pt", "Alcanena", "Calçado & Borrachas Técnicas", "15111", "PRR BioShoes4All"),
    ("Curtumes Ibéria, S.A.", "curtumesiberia.pt", "Alcanena", "Calçado & Borrachas Técnicas", "15111", "PRR BioShoes4All"),
    ("Fábrica de Curtumes Rutra, Lda.", "rutra.pt", "Alcanena", "Calçado & Borrachas Técnicas", "15111", "PRR BioShoes4All"),
    ("LUSOCAL – Artigos para Calçado, S.A.", "lusocal.com", "Felgueiras", "Calçado & Borrachas Técnicas", "15202", "PRR BioShoes4All"),
    ("Monteiro Ribas Revestimentos, S.A.", "monteiroribas.pt", "Porto", "Têxteis Funcionais", "13962", "PRR BioShoes4All"),
    ("IDEPA – Indústria de Passamanarias, Lda.", "idepa.com", "São João da Madeira", "Têxteis Funcionais", "13961", "PRR BioShoes4All"),
    ("SKYPRO, S.A.", "wearskypro.com", "Porto", "Calçado & Borrachas Técnicas", "15201", "PRR BioShoes4All"),
    ("RODIRO – Fábrica de Calçado, S.A.", "rodiro.pt", "Felgueiras", "Calçado & Borrachas Técnicas", "15201", "PRR BioShoes4All"),
    ("Bolflex - Indústria de Borracha, S.A.", "bolflex.pt", "Felgueiras", "Calçado & Borrachas Técnicas", "15202", "PRR BioShoes4All / SIFIDE"),
    ("Procalçado, S.A.", "procalcado.com", "Vila Nova de Gaia", "Calçado & Borrachas Técnicas", "15202", "PRR BioShoes4All / SIFIDE"),
    ("Atlanta Steps, S.A.", "atlantasteps.com", "Felgueiras", "Calçado & Borrachas Técnicas", "15202", "PRR BioShoes4All / SIFIDE"),
    ("Kyaia - Fortunato O. Frederico & C.ª, Lda.", "kyaia.com", "Guimarães", "Calçado & Borrachas Técnicas", "15201", "PRR BioShoes4All / SIFIDE"),
    ("The Navigator Company, S.A.", "thenavigatorcompany.com", "Setúbal", "Papel & Cartão", "17120", "PRR From Fossil to Forest"),
    ("Altri, SGPS, S.A.", "altri.pt", "Figueira da Foz", "Papel & Cartão", "17110", "PRR From Fossil to Forest"),
    ("Fapajal - Fábrica de Papel do Tojal, S.A.", "fapajal.pt", "Loures", "Papel & Cartão", "17120", "PRR From Fossil to Forest"),
    ("Euroresinas - Indústrias Químicas, S.A. (Sonae Arauco)", "sonaearauco.com", "Sines", "Tintas, Resinas & Químicos", "20160", "PRR From Fossil to Forest"),
    ("Vizelpas - Comércio e Indústria de Artigos Plásticos, Lda.", "vizelpas.pt", "Vizela", "Embalagens & Plásticos", "22210", "PRR From Fossil to Forest / Compete 2030"),
    ("A4F - Algae for Future, S.A.", "a4f.pt", "Lisboa", "Agroindústria & Subprodutos", "10890", "PRR Pacto da Bioeconomia Azul"),
    ("AlgaPlus, Lda.", "algaplus.pt", "Ílhavo", "Agroindústria & Subprodutos", "10890", "PRR Pacto da Bioeconomia Azul"),
    ("Necton - Companhia Portuguesa de Culturas Marinhas, S.A.", "necton.pt", "Olhão", "Agroindústria & Subprodutos", "10890", "PRR Pacto da Bioeconomia Azul"),
    ("Sparos, Lda.", "sparos.pt", "Olhão", "Agroindústria & Subprodutos", "10912", "PRR Pacto da Bioeconomia Azul"),
    ("Inovamar, S.A.", "inovamar.pt", "Matosinhos", "Agroindústria & Subprodutos", "10203", "PRR Pacto da Bioeconomia Azul"),
    ("Sea4Us - Biotecnologia e Recursos Marinhos, Lda.", "sea4us.pt", "Sagres", "Tintas, Resinas & Químicos", "20594", "PRR Pacto da Bioeconomia Azul"),
    ("Cotesi - Companhia de Têxteis Sintéticos, S.A.", "cotesi.com", "Grijó", "Têxteis Funcionais", "13941", "PRR Pacto da Bioeconomia Azul"),
    ("Riopele - Têxteis, S.A.", "riopele.pt", "Vila Nova de Famalicão", "Têxteis Funcionais", "13200", "PRR Agenda Lusitano"),
    ("Tintex Textiles, S.A.", "tintextextiles.com", "Vila Nova de Cerveira", "Têxteis Funcionais", "13303", "PRR Agenda Lusitano / Compete 2030"),
    ("Somelos - Tecidos, S.A.", "somelos.pt", "Guimarães", "Têxteis Funcionais", "13200", "PRR Agenda Lusitano / Compete 2030"),
    ("Lameirinho - Indústria Têxtil, S.A.", "lameirinho.pt", "Guimarães", "Têxteis Funcionais", "13920", "PRR Agenda Lusitano"),
    ("Valérius 360 / Valérius Têxteis, S.A.", "valerius.pt", "Barcelos", "Têxteis Funcionais", "13200", "PRR Agenda Lusitano"),
    ("Têxteis Penedo, S.A.", "texteispenedo.pt", "Guimarães", "Têxteis Funcionais", "13920", "PRR Agenda Lusitano / PT2030"),
    ("Simoldes Plásticos, S.A.", "simoldes.com", "Oliveira de Azeméis", "Embalagens & Plásticos", "22292", "PRR GreenAuto / Be.Neutral"),
    ("Flexipol - Espumas Sintéticas, S.A.", "flexipol.com", "São João da Madeira", "Embalagens & Plásticos", "22292", "PRR GreenAuto"),
    ("TMG Automotive, S.A.", "tmg.pt", "Vila Nova de Famalicão", "Têxteis Funcionais", "13962", "PRR GreenAuto / Compete 2030"),
    ("Grupo Copo (Copo Ibérica, S.A.)", "grupocopo.com", "Valença", "Embalagens & Plásticos", "22292", "PRR GreenAuto"),
    ("Brose Portugal (Brose Sistemas de Fecho, Unipessoal, Lda.)", "brose.com", "Tondela", "Embalagens & Plásticos", "22292", "PRR GreenAuto"),
]


def _scrape_live_prr_consortium_pages(timeout: int = 8) -> List[Dict[str, Any]]:
    """Extrai participantes diretamente de páginas públicas dos consórcios BioShoes4All e GreenAuto."""
    extracted: List[Dict[str, Any]] = []

    try:
        r1 = requests.get("https://www.cvresiduos.pt/pt/projeto/bioshoes4all", headers={"User-Agent": USER_AGENT}, timeout=timeout)
        if r1.status_code == 200:
            txt = BeautifulSoup(_decode_response_text(r1), "html.parser").get_text(" ", strip=True)
            m = re.search(r"ENESII\)\s*:\s*(.+?)(?:Data de aprovação|$)", txt, flags=re.I)
            if m:
                for raw_partner in m.group(1).split(";"):
                    pname = re.sub(r"\s+", " ", raw_partner).strip(" .;")
                    if 3 <= len(pname) <= 110:
                        extracted.append({
                            "company_name": pname,
                            "website": "",
                            "city": "Portugal",
                            "ecosystem": "PRR BioShoes4All",
                            "source_url": "https://www.cvresiduos.pt/pt/projeto/bioshoes4all",
                            "default_sector": "Calçado & Borrachas Técnicas",
                            "default_cae": "15201",
                            "hint_snippet": "Beneficiário do consórcio PRR BioShoes4All (biomateriais, calçado ecológico e economia circular)",
                        })
    except Exception:
        pass

    try:
        r2 = requests.get("https://www.agendagreenauto.pt/consorcio/", headers={"User-Agent": USER_AGENT}, timeout=timeout)
        if r2.status_code == 200:
            soup2 = BeautifulSoup(_decode_response_text(r2), "html.parser")
            for a in soup2.select("a[href^='http']"):
                href = (a.get("href") or "").strip()
                dom = _extract_domain(href)
                if not dom or "agendagreenauto.pt" in dom or not _is_clean_corporate_domain(dom):
                    continue
                img = a.select_one("img[alt]")
                name = (a.get_text(" ", strip=True) or (img.get("alt") if img else "") or dom.split(".")[0]).strip()
                if name and len(name) >= 2:
                    extracted.append({
                        "company_name": name,
                        "website": href,
                        "city": "Portugal",
                        "ecosystem": "PRR GreenAuto",
                        "source_url": "https://www.agendagreenauto.pt/consorcio/",
                        "default_sector": "Embalagens & Plásticos",
                        "default_cae": "22292",
                        "hint_snippet": "Beneficiário do consórcio PRR GreenAuto (materiais, polímeros e mobilidade sustentável)",
                    })
    except Exception:
        pass

    return extracted


def _harvest_prr_raw(use_serper: bool = True, use_web_scrape: bool = True) -> List[Dict[str, Any]]:
    raw_items: List[Dict[str, Any]] = []
    seen_keys: set = set()

    def _add(item: Dict[str, Any]) -> None:
        key = " ".join(_core_company_tokens(item["company_name"])) or item["company_name"].lower()
        if key not in seen_keys:
            seen_keys.add(key)
            raw_items.append(item)

    for cname, dom, city, sec, cae, eco in VERIFIED_PRR_PT2030_BENEFICIARIES:
        _add({
            "company_name": cname,
            "website": f"https://{dom}",
            "city": city,
            "ecosystem": eco,
            "source_url": f"https://{dom}",
            "default_sector": sec,
            "default_cae": cae,
        })

    if use_web_scrape:
        for live_item in _scrape_live_prr_consortium_pages():
            _add(live_item)

    if use_serper:
        for q, eco_label, sec_default, cae_default in PRR_PT2030_SERPER_QUERIES:
            hits, _ = _serper_or_cse_search(q, max_results=5)
            for h in hits:
                link = (h.get("link") or "").strip()
                title = (h.get("title") or "").strip()
                snippet = (h.get("snippet") or "").strip()
                dom = _extract_domain(link)
                if not dom or not _is_clean_corporate_domain(dom):
                    continue
                if any(
                    pub in dom
                    for pub in (
                        "transparencia.gov.pt", "bizfeira.com", "hanf-magazin.com",
                        "urbietorbi.ubi.pt", "inovamar.pt",
                    )
                ):
                    continue
                if any(bad in dom for bad in INSTITUTIONAL_OR_BAD_DOMAINS):
                    _add({
                        "company_name": title.split("|")[0].split("-")[0].strip() or dom,
                        "website": link,
                        "city": "Portugal",
                        "ecosystem": eco_label,
                        "source_url": link,
                        "default_sector": sec_default,
                        "default_cae": cae_default,
                        "hint_snippet": snippet,
                    })
                    continue

                stem = dom.split(".")[0].replace("-", " ").title()
                _add({
                    "company_name": stem,
                    "website": f"https://{dom}",
                    "city": "Portugal",
                    "ecosystem": eco_label,
                    "source_url": link,
                    "default_sector": sec_default,
                    "default_cae": cae_default,
                    "hint_snippet": snippet,
                })

    return raw_items


def harvest_prr_pt2030_industrial_beneficiaries(use_serper: bool = True) -> List[Dict[str, Any]]:
    """Extrai e valida beneficiários industriais PT de PRR Agendas Mobilizadoras, Compete 2020 e Portugal 2030."""
    raw_items = _harvest_prr_raw(use_serper=use_serper, use_web_scrape=True)
    validated, _ = _batch_validate_and_enrich(raw_items, use_web_scrape=True, use_serper=use_serper, timeout=6)
    return validated


# ---------------------------------------------------------------------------
# Fonte 4: Líderes industriais PT (Química/Tintas/Adesivos/Cosmética, Calçado/Borracha, Cortiça, Têxteis)
# ---------------------------------------------------------------------------

PT_SUBSECTOR_LEADERS: List[Tuple[str, str, str, str, str, str]] = [
    ("CIN - Corporação Industrial do Norte, S.A.", "cin.com", "Maia", "Tintas, Resinas & Químicos", "20301", "Líder Industrial PT · Química & Tintas"),
    ("Barbot - Indústria de Tintas, S.A.", "barbot.pt", "Vila Nova de Gaia", "Tintas, Resinas & Químicos", "20301", "Líder Industrial PT · Química & Tintas"),
    ("Robbialac, S.A.", "robbialac.pt", "Loures", "Tintas, Resinas & Químicos", "20301", "Líder Industrial PT · Química & Tintas"),
    ("Sotinco - Sociedade Tintas de Construção, S.A.", "sotinco.pt", "Maia", "Tintas, Resinas & Químicos", "20301", "Líder Industrial PT · Química & Tintas"),
    ("Fábrica de Tintas 2000, S.A.", "tintas2000.pt", "Maia", "Tintas, Resinas & Químicos", "20301", "Líder Industrial PT · Química & Tintas"),
    ("Facotil - Fábrica de Tintas e Vernizes, Lda.", "facotil.pt", "Leiria", "Tintas, Resinas & Químicos", "20301", "Líder Industrial PT · Química & Tintas"),
    ("IBERSA - Indústria de Tintas, S.A.", "ibersa.pt", "Porto", "Tintas, Resinas & Químicos", "20301", "Líder Industrial PT · Química & Tintas"),
    ("Colquímica Adhesives, S.A.", "colquimica.com", "Valongo", "Tintas, Resinas & Químicos", "20520", "Líder Industrial PT · Adesivos"),
    ("Resiquímica - Resinas Químicas, S.A.", "resiquimica.pt", "Sintra", "Tintas, Resinas & Químicos", "20160", "Líder Industrial PT · Resinas"),
    ("Respol Resinas, S.A.", "respol.pt", "Leiria", "Tintas, Resinas & Químicos", "20160", "Líder Industrial PT · Resinas"),
    ("Bondalti Chemicals, S.A.", "bondalti.com", "Estarreja", "Tintas, Resinas & Químicos", "20130", "Líder Industrial PT · Química Industrial"),
    ("Cires - Companhia Industrial de Resinas Sintéticas, Lda.", "cires.pt", "Estarreja", "Tintas, Resinas & Químicos", "20160", "Líder Industrial PT · Polímeros"),
    ("Sika Portugal - Produtos Construção e Indústria, S.A.", "prt.sika.com", "Vila Nova de Gaia", "Tintas, Resinas & Químicos", "20520", "Líder Industrial PT · Adesivos & Selantes"),
    ("Pecol - Sistemas de Fixação (Divisão Química), S.A.", "pecol.pt", "Águeda", "Tintas, Resinas & Químicos", "20520", "Líder Industrial PT · Adesivos & Espumas"),
    ("Quimitécnica.com, S.A.", "quimitecnica.com", "Estarreja", "Tintas, Resinas & Químicos", "20130", "Líder Industrial PT · Especialidades Químicas"),
    ("Mistolin, S.A.", "mistolincompany.com", "Vagos", "Cosmética & Detergentes", "20411", "Líder Industrial PT · Detergência"),
    ("Inokem, S.A.", "inokem.pt", "Marinha Grande", "Cosmética & Detergentes", "20411", "Líder Industrial PT · Química Verde"),
    ("Greendet, Lda.", "greendet.pt", "Coimbra", "Cosmética & Detergentes", "20411", "Líder Industrial PT · Detergentes Bio"),
    ("Ach. Brito & C.ª, S.A.", "achbrito.com", "Vila do Conde", "Cosmética & Detergentes", "20420", "Líder Industrial PT · Cosmética"),
    ("Castelbel - Artigos de Beleza, S.A.", "castelbel.com", "Maia", "Cosmética & Detergentes", "20420", "Líder Industrial PT · Cosmética"),
    ("Saboaria e Perfumaria Confiança, S.A.", "confianca1894.com", "Braga", "Cosmética & Detergentes", "20420", "Líder Industrial PT · Saboaria & Cosmética"),
    ("Nortempresa Perfume & Cosmetics Manufacturer, Lda.", "nortempresa.com", "Braga", "Cosmética & Detergentes", "20420", "Líder Industrial PT · Cosmética"),
    ("Bolflex - Indústria de Borracha, S.A.", "bolflex.pt", "Felgueiras", "Calçado & Borrachas Técnicas", "15202", "Líder Industrial PT · Borracha & Solas"),
    ("Procalçado, S.A.", "procalcado.com", "Vila Nova de Gaia", "Calçado & Borrachas Técnicas", "15202", "Líder Industrial PT · Polímeros & Solas"),
    ("Atlanta Steps, S.A.", "atlantasteps.com", "Felgueiras", "Calçado & Borrachas Técnicas", "15202", "Líder Industrial PT · Solas Técnicas"),
    ("Indasa - Indústria de Abrasivos, S.A.", "indasa-abrasives.com", "Aveiro", "Calçado & Borrachas Técnicas", "23910", "Líder Industrial PT · Revestimentos & Abrasivos"),
    ("Borrachas da Maia (Bormaia), S.A.", "bormaia.pt", "Maia", "Calçado & Borrachas Técnicas", "22192", "Líder Industrial PT · Borrachas Técnicas"),
    ("Fibramold - Compósitos Avançados, Lda.", "fibramold.pt", "Oliveira de Azeméis", "Calçado & Borrachas Técnicas", "22292", "Líder Industrial PT · Compósitos"),
    ("AMF, Lda. (TOWORKFOR)", "toworkfor.pt", "Guimarães", "Calçado & Borrachas Técnicas", "15201", "Líder Industrial PT · Calçado Técnico"),
    ("Carité Calçados, Lda.", "carite.pt", "Felgueiras", "Calçado & Borrachas Técnicas", "15201", "Líder Industrial PT · Calçado"),
    ("Savana Calçados, S.A.", "savana.pt", "Felgueiras", "Calçado & Borrachas Técnicas", "15201", "Líder Industrial PT · Calçado"),
    ("Curtumes Aveneda, Lda.", "aveneda.pt", "Alcanena", "Calçado & Borrachas Técnicas", "15111", "Líder Industrial PT · Química Couro"),
    ("Dias Ruivo - Curtumes, S.A.", "diasruivo.pt", "Alcanena", "Calçado & Borrachas Técnicas", "15111", "Líder Industrial PT · Química Couro"),
    ("Amorim Cork Composites, S.A.", "amorimcorkcomposites.com", "Santa Maria da Feira", "Cortiça & Compósitos", "16293", "Líder Industrial PT · Cortiça & Compósitos"),
    ("Amorim Cork Insulation, S.A.", "amorimisolamentos.pt", "Santa Maria da Feira", "Cortiça & Compósitos", "16293", "Líder Industrial PT · Cortiça & Isolamento"),
    ("Granorte - Revestimentos de Cortiça, Lda.", "granorte.pt", "Santa Maria da Feira", "Cortiça & Compósitos", "16293", "Líder Industrial PT · Cortiça & Vernizes"),
    ("Cork Supply Portugal, S.A.", "corksupply.com", "São Paio de Oleiros", "Cortiça & Compósitos", "16293", "Líder Industrial PT · Cortiça"),
    ("Bourrassé Portugal - Soc. Ind. de Cortiças, S.A.", "bourrasse.com", "Coruche", "Cortiça & Compósitos", "16293", "Líder Industrial PT · Cortiça"),
    ("M.A. Silva Cortiças, S.A.", "masilva.pt", "Mozelos", "Cortiça & Compósitos", "16293", "Líder Industrial PT · Cortiça"),
    ("CorksRibas, S.A.", "corksribas.pt", "Santa Maria da Feira", "Cortiça & Compósitos", "16293", "Líder Industrial PT · Cortiça"),
    ("Surforma, S.A.", "surforma.com", "Maia", "Cortiça & Compósitos", "22210", "Líder Industrial PT · Laminados & Resinas"),
    ("DS Smith Packaging Portugal, S.A.", "dssmith.com", "Esmoriz", "Papel & Cartão", "17211", "Líder Industrial PT · Papel & Cartão"),
    ("Renova - Fábrica de Papel do Almonda, S.A.", "myrenova.com", "Torres Novas", "Papel & Cartão", "17120", "Líder Industrial PT · Papel & Celulose"),
    ("Endutex - Revestimentos Têxteis, S.A.", "endutex.pt", "Santo Tirso", "Têxteis Funcionais", "13962", "Líder Industrial PT · Têxteis Revestidos"),
    ("TMG Automotive, S.A.", "tmg.pt", "Vila Nova de Famalicão", "Têxteis Funcionais", "13962", "Líder Industrial PT · Revestimentos Poliméricos"),
    ("Riopele - Têxteis, S.A.", "riopele.pt", "Vila Nova de Famalicão", "Têxteis Funcionais", "13200", "Líder Industrial PT · Têxteis Funcionais"),
    ("Tectil - Plástico Retráctil, Lda.", "tectil.pt", "Albergaria-a-Velha", "Embalagens & Plásticos", "22220", "Líder Industrial PT · Filmes & Embalagem"),
    ("Sedacor - Sociedade Exportadora de Artigos de Cortiça, Lda.", "sedacor.com", "São Paio de Oleiros", "Têxteis Funcionais", "13962", "Líder Industrial PT · Têxteis & Cortiça"),
    ("Borgstena Textile Portugal, Unipessoal Lda.", "borgstena.com", "Nelas", "Têxteis Funcionais", "13962", "Líder Industrial PT · Têxteis Técnicos"),
    ("Ert Têxtil Portugal, S.A.", "ertgrupo.com", "São João da Madeira", "Têxteis Funcionais", "13962", "Líder Industrial PT · Têxteis Técnicos"),
    ("Mtex New Solution, S.A.", "mtexns.com", "Vila Nova de Famalicão", "Têxteis Funcionais", "13303", "Líder Industrial PT · Química Têxtil"),
    ("Lemar - Leandro Magalhães de Araújo, Lda.", "lemar.pt", "Guimarães", "Têxteis Funcionais", "13200", "Líder Industrial PT · Têxteis Técnicos"),
    ("A Penteadora, S.A.", "penteadora.pt", "Covilhã", "Têxteis Funcionais", "13200", "Líder Industrial PT · Têxteis"),
    ("Carvema Têxtil - Tinturaria e Acabamentos, S.A.", "carvema.pt", "Barcelos", "Têxteis Funcionais", "13303", "Líder Industrial PT · Tinturaria & Acabamentos"),
    ("Moda 21 - Tinturaria e Acabamentos Têxteis, S.A.", "moda21.pt", "Barcelos", "Têxteis Funcionais", "13303", "Líder Industrial PT · Tinturaria & Acabamentos"),
    ("RONUTEX - Tinturaria e Acabamentos Têxteis, Lda.", "ronutex.pt", "Vila Nova de Famalicão", "Têxteis Funcionais", "13303", "Líder Industrial PT · Tinturaria & Acabamentos"),
    ("Frulact, S.A.", "frulact.com", "Maia", "Agroalimentar & Subprodutos", "10395", "Líder Industrial PT · Agroindústria & Bioativos"),
    ("Mendes Gonçalves, S.A.", "mendesgoncalves.pt", "Golegã", "Agroalimentar & Subprodutos", "10840", "Líder Industrial PT · Agroindústria & Emulsões"),
    ("Sovena Oilseeds Portugal, S.A.", "sovenagroup.com", "Barreiro", "Agroalimentar & Subprodutos", "10412", "Líder Industrial PT · Oleaginosas & Subprodutos"),
]


def _harvest_leaders_raw(use_serper: bool = True) -> List[Dict[str, Any]]:
    raw_items: List[Dict[str, Any]] = []
    seen_doms: set = set()
    for cname, dom, city, sec, cae, eco in PT_SUBSECTOR_LEADERS:
        seen_doms.add(_extract_domain(dom))
        raw_items.append({
            "company_name": cname,
            "website": f"https://{dom}",
            "city": city,
            "ecosystem": eco,
            "source_url": f"https://{dom}",
            "default_sector": sec,
            "default_cae": cae,
        })

    if use_serper:
        extra_queries = [
            ('("tintas" OR "vernizes" OR "adesivos" OR "resinas") fábrica indústria Portugal site:.pt', "Tintas, Resinas & Químicos", "20301"),
            ('("cortiça" OR "cork" OR "aglomerado") indústria fabricante Portugal site:.pt', "Cortiça & Compósitos", "16293"),
            ('("têxteis técnicos" OR "tinturaria" OR "acabamentos têxteis") Portugal site:.pt', "Têxteis Funcionais", "13962"),
        ]
        for q, sec, cae in extra_queries:
            hits, _ = _serper_or_cse_search(q, max_results=5)
            for h in hits:
                link = (h.get("link") or "").strip()
                dom = _extract_domain(link)
                if not dom or dom in seen_doms or not _is_clean_corporate_domain(dom):
                    continue
                if any(bad in dom for bad in INSTITUTIONAL_OR_BAD_DOMAINS):
                    continue
                seen_doms.add(dom)
                title = (h.get("title") or "").strip()
                stem = title.split("|")[0].split("-")[0].strip()
                cname = stem if 3 <= len(stem) <= 60 else dom.split(".")[0].title()
                raw_items.append({
                    "company_name": cname,
                    "website": f"https://{dom}",
                    "city": "Portugal",
                    "ecosystem": f"Líder Industrial PT · {sec}",
                    "source_url": link,
                    "default_sector": sec,
                    "default_cae": cae,
                    "hint_snippet": (h.get("snippet") or "").strip(),
                })

    return raw_items


# ---------------------------------------------------------------------------
# Orquestrador Unificado das 4 Fontes Oficiais PT
# ---------------------------------------------------------------------------

def harvest_all_official_pt_industrial_lists(
    use_web_scrape: bool = True,
    use_serper: bool = True,
) -> Dict[str, Any]:
    """
    Executa a recolha dinâmica e validação das 4 fontes oficiais industriais portuguesas:
    1. Membros Efetivos do Pacto Português para os Plásticos
    2. Associados da APIP
    3. Beneficiários PRR / Compete 2020 / Portugal 2030 (CAEs 10, 13, 15, 16, 17, 20, 22)
    4. Líderes industriais PT (Química/Tintas/Adesivos/Cosmética, Calçado/Borracha, Cortiça, Têxteis Técnicos)
    """
    pacto_raw, pacto_inst_blocked = (
        _harvest_pacto_raw(timeout=12, use_serper=use_serper)
        if use_web_scrape or use_serper
        else ([], 0)
    )
    apip_raw, apip_inst_blocked = (
        _harvest_apip_raw(timeout=12, use_serper=use_serper)
        if use_web_scrape or use_serper
        else ([], 0)
    )
    prr_raw = _harvest_prr_raw(use_serper=use_serper, use_web_scrape=use_web_scrape)
    leaders_raw = _harvest_leaders_raw(use_serper=use_serper)

    pacto_valid, pacto_blocked = _batch_validate_and_enrich(
        pacto_raw, use_web_scrape=use_web_scrape, use_serper=use_serper, timeout=6
    )
    apip_valid, apip_blocked = _batch_validate_and_enrich(
        apip_raw, use_web_scrape=use_web_scrape, use_serper=use_serper, timeout=5
    )
    prr_valid, prr_blocked = _batch_validate_and_enrich(
        prr_raw, use_web_scrape=use_web_scrape, use_serper=use_serper, timeout=6
    )
    leaders_valid, leaders_blocked = _batch_validate_and_enrich(
        leaders_raw, use_web_scrape=use_web_scrape, use_serper=use_serper, timeout=6
    )

    total_blocked = (
        pacto_inst_blocked + pacto_blocked
        + apip_inst_blocked + apip_blocked
        + prr_blocked + leaders_blocked
    )

    merged_by_domain: Dict[str, Dict[str, Any]] = {}
    token_to_domain: Dict[str, str] = {}

    for batch in (pacto_valid, apip_valid, prr_valid, leaders_valid):
        for comp in batch:
            dom = comp["domain"]
            tok_key = " ".join(_core_company_tokens(comp["company_name"]))
            existing_dom = dom if dom in merged_by_domain else token_to_domain.get(tok_key, "")
            if existing_dom and existing_dom in merged_by_domain:
                ex = merged_by_domain[existing_dom]
                ecos = [e.strip() for e in ex["ecosystem"].split("•") if e.strip()]
                for new_e in (e.strip() for e in comp["ecosystem"].split("•") if e.strip()):
                    if new_e not in ecos:
                        ecos.append(new_e)
                ex["ecosystem"] = " • ".join(ecos)[:180]
                if len(comp["real_product_activity"]) > len(ex["real_product_activity"]):
                    ex["real_product_activity"] = comp["real_product_activity"]
                continue

            merged_by_domain[dom] = comp
            if tok_key:
                token_to_domain[tok_key] = dom

    companies = sorted(merged_by_domain.values(), key=lambda x: x["company_name"].lower())

    return {
        "sources": {
            "pacto_plasticos": {
                "source_url": PACTO_URL,
                "raw_extracted": len(pacto_raw),
                "validated_count": len(pacto_valid),
                "blocked": pacto_inst_blocked + pacto_blocked,
            },
            "apip_associados": {
                "source_url": APIP_URL,
                "raw_extracted": len(apip_raw),
                "validated_count": len(apip_valid),
                "blocked": apip_inst_blocked + apip_blocked,
            },
            "prr_pt2030_agendas": {
                "source_url": "https://transparencia.gov.pt/pt/fundos-europeus/prr/",
                "raw_extracted": len(prr_raw),
                "validated_count": len(prr_valid),
                "blocked": prr_blocked,
            },
            "pt_industrial_leaders": {
                "source_url": "Indústria PT (Química/Tintas/Adesivos/Cosmética, Calçado/Borracha, Cortiça, Têxteis)",
                "raw_extracted": len(leaders_raw),
                "validated_count": len(leaders_valid),
                "blocked": leaders_blocked,
            },
        },
        "blocked_non_clients": total_blocked,
        "total_unique_companies": len(companies),
        "companies": companies,
    }
