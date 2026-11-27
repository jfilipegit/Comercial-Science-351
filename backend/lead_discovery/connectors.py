"""
Conectores reais de prospeção em Portugal (Portais de Emprego, Instituições I&D, Imprensa e APIs Científicas).
Fontes integradas:
1. Net-Empregos (Vagas Técnicas PT)
2. LinkedIn Jobs PT (Endpoint público guest)
3. EURAXESS Portugal (Investigação & Instituições I&D)
4. BEP - Bolsa de Emprego Público PT (Direto + Hook Serper)
5. Indeed Portugal (Probe + Hook Serper / Google CSE perante proteção anti-bot)
6. Hays Portugal & Michael Page Portugal (Vagas técnicas + sinais confidenciais de mercado)
7. Google News RSS PT, CORDIS EU, OpenAlex Indústria PT
"""
import os
import re
import urllib.parse
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Tuple

import requests
from bs4 import BeautifulSoup

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"

# Palavras-chave que validam que a vaga é técnica/científica/industrial relevante (evita ruído administrativo)
RELEVANT_JOB_TITLE_KEYWORDS = [
    "químic", "quimic", "chemist", "laborat", "analista", "materiais", "materials", "polímer", "polimer",
    "polymer", "formula", "formulation", "formulador", "i&d", "r&d", "investig", "research", "qualidade", "quality",
    "qualidade e produto", "produto", "ambiente", "environment", "sustentabilidade", "sustainab", "embalag", "packaging",
    "tinta", "verniz", "resina", "revestimento", "coating", "barreira", "têxtil", "textil", "tinturaria", "acabamento",
    "calçado", "calcado", "sola", "borracha", "elastóm", "elastomer", "cortiça", "compósit", "composit",
    "cosmétic", "cosmetic", "detergente", "tensioativ", "agroind", "subproduto", "produção", "producao",
    "processo", "industrial", "regulat", "reach", "engenheir", "engineer", "biotech", "biotec", "bio-", "pharma", "farmac",
]

EXCLUDE_JOB_TITLES = [
    "motorista", "comercial", "vendedor", "business developer", "account manager", "administrativ",
    "rececionista", "contabil", "faturação", "recursos humanos", "recrutamento", "talent acquisition",
    "limpeza", "armazém", "empilhador", "estafeta", "call center", "segurança no trabalho",
    "cozinheir", "empregado de mesa", "loja", "retail",
    "software", "developer", "programador", "full stack", "frontend", "backend",
    "ui/ux", "ux/ui", "devops", "helpdesk", "it support", "cibersegurança", "cybersecurity",
    "realidade virtual", "virtual reality", "web designer", "data engineer",
]

RECRUITMENT_AGENCIES = [
    "randstad", "adecco", "kelly", "synergie", "manpower", "multitempo", "egor",
    "hays", "michael page", "gi group", "eurofirms", "talenter", "vertente humana", "serlima",
]

# Entidades municipais/não-técnicas a excluir sempre; instituições I&D reais são permitidas quando há sinal técnico
EXCLUDE_PT_NON_COMPANIES = [
    "camara municipal", "câmara municipal", "municipio", "município", "junta de freguesia",
    "consultancy", "magellan", "f6s", "inova+", "construções", "construcoes",
]

INSTITUTION_KEYWORDS = [
    "universidade", "university", "instituto", "institute", "politecnico", "politécnico",
    "centro tecnologico", "centro tecnológico", "inesc", "citeve", "ctcp", "centi", "piep",
    "inegi", "inl", "ceii", "lneg", "ibmc", "i3s", "centimfe", "colab", "ciimar", "isq",
    "laboratorio nacional", "laboratório nacional", "fundacao", "fundação", "associacao", "associação",
]

PT_GEO_TOKENS = [
    "portugal", "lisboa", "lisbon", "porto", "aveiro", "braga", "coimbra", "setúbal", "setubal",
    "guimarães", "guimaraes", "famalicão", "famalicao", "maia", "leiria", "sintra", "oeiras",
    "algarve", "faro", "évora", "evora", "covilhã", "covilha", "viseu", "viana do castelo",
    "santa maria da feira", "felgueiras", "estarreja", "torres novas",
]


def is_relevant_technical_title(title: str) -> bool:
    low = (title or "").lower()
    if not low or any(bad in low for bad in EXCLUDE_JOB_TITLES):
        return False
    return any(good in low for good in RELEVANT_JOB_TITLE_KEYWORDS)


def is_excluded_employer(company_name: str) -> bool:
    low = (company_name or "").lower().strip()
    if not low or len(low) < 3:
        return True
    if any(skip in low for skip in ["confidencial", "anónimo", "anonimo", "confidential"]):
        return True
    if any(rh in low for rh in RECRUITMENT_AGENCIES):
        return True
    if any(ex in low for ex in EXCLUDE_PT_NON_COMPANIES):
        return True
    try:
        from .classifier import is_non_client_entity
        if is_non_client_entity(company_name):
            return True
    except Exception:
        pass
    return False


GOOGLE_CSE_DAILY_LIMIT = 90


def google_cse_search(
    query: str,
    max_results: int = 10,
    gl: str = "pt",
    db_path: Optional[str] = None,
) -> Tuple[List[Dict[str, str]], str]:
    """
    Pesquisa Google Programmable Search Engine (CSE) com:
      1. Cache obrigatória no PostgreSQL/SQLite (`scientific_cache` via `get_cached`/`set_cached`);
      2. Limite rígido diário de 90 pedidos reais por dia (`GOOGLE_CSE_DAILY_LIMIT = 90`).
    """
    cse_key = os.environ.get("GOOGLE_CSE_API_KEY", "").strip()
    cse_cx = os.environ.get("GOOGLE_CSE_CX", "").strip()
    if not (cse_key and cse_cx):
        return [], "no_credentials"

    cache_key = f"cse::{gl}::{max_results}::{query}"
    from scientific_engine.cache import (
        get_cached,
        get_daily_api_usage_count,
        log_api_usage,
        set_cached,
    )

    cached = get_cached("web_search", cache_key, db_path=db_path)
    if isinstance(cached, dict) and "items" in cached:
        log_api_usage("google_cse", "search", cache_hit=True, credits_used=0, query_text=query, db_path=db_path)
        return cached["items"][:max_results], "ok_cse_cached"

    used_today = get_daily_api_usage_count("google_cse", db_path=db_path)
    if used_today >= GOOGLE_CSE_DAILY_LIMIT:
        return [], "cse_daily_limit_reached"

    try:
        r = requests.get(
            "https://www.googleapis.com/customsearch/v1",
            params={"key": cse_key, "cx": cse_cx, "q": query, "gl": gl, "num": min(max_results, 10)},
            timeout=8,
        )
        log_api_usage("google_cse", "search", cache_hit=False, credits_used=1, query_text=query, db_path=db_path)
        if r.status_code == 200:
            items = [
                {
                    "title": o.get("title", ""),
                    "link": o.get("link", ""),
                    "snippet": o.get("snippet", ""),
                }
                for o in r.json().get("items", [])[:max_results]
            ]
            set_cached("web_search", cache_key, {"items": items, "mode": "ok_cse"}, db_path=db_path)
            return items, "ok_cse"
        return [], f"cse_http_{r.status_code}"
    except Exception:
        return [], "cse_error"


def _serper_or_cse_search(query: str, max_results: int = 6, gl: str = "pt") -> Tuple[List[Dict[str, str]], str]:
    """Pesquisa indexada oficial (Serper ou Google CSE como fallback) com cache SQL obrigatória e teto de 90/dia no CSE."""
    serper_key = os.environ.get("SERPER_API_KEY", "").strip()
    cse_key = os.environ.get("GOOGLE_CSE_API_KEY", "").strip()
    cse_cx = os.environ.get("GOOGLE_CSE_CX", "").strip()

    if not serper_key and not (cse_key and cse_cx):
        return [], "no_credentials"

    cache_key = f"{max_results}::{query}"
    try:
        from scientific_engine.cache import get_cached, log_api_usage, set_cached

        cached = get_cached("web_search", cache_key)
        if isinstance(cached, dict) and "items" in cached:
            provider = "google_cse" if cached.get("mode") == "ok_cse" else "serper"
            log_api_usage(provider, "search", cache_hit=True, credits_used=0, query_text=query)
            return cached["items"][:max_results], f"{cached.get('mode', 'ok')}_cached"
    except Exception:
        set_cached = None  # type: ignore[assignment]
        log_api_usage = None  # type: ignore[assignment]

    if serper_key:
        try:
            r = requests.post(
                "https://google.serper.dev/search",
                headers={"X-API-KEY": serper_key, "Content-Type": "application/json"},
                json={"q": query, "gl": gl, "hl": gl, "num": max_results},
                timeout=8,
            )
            if r.status_code == 200:
                items = [
                    {
                        "title": o.get("title", ""),
                        "link": o.get("link", ""),
                        "snippet": o.get("snippet", ""),
                    }
                    for o in r.json().get("organic", [])[:max_results]
                ]
                try:
                    if log_api_usage:
                        log_api_usage("serper", "search", cache_hit=False, credits_used=1, query_text=query)
                    if set_cached:
                        set_cached("web_search", cache_key, {"items": items, "mode": "ok_serper"})
                except Exception:
                    pass
                return items, "ok_serper"
        except Exception:
            pass

    if cse_key and cse_cx:
        return google_cse_search(query, max_results=max_results, gl=gl)
    return [], "no_credentials"


class NetEmpregosConnector:
    SOURCE_NAME = "Net-Empregos (Vagas Técnicas PT)"

    SEARCH_QUERIES = [
        ("quimica+formulacao+laboratorio", "Tintas/Revestimentos/Adesivos"),
        ("engenheiro+materiais+polimeros", "Embalagem & Plásticos"),
        ("qualidade+e+produto+industria", "Embalagem & Plásticos"),
        ("formulador+tintas+adesivos+cosmetica", "Cosmética & Detergentes"),
        ("textil+calcado+acabamentos+elastomer", "Têxteis Técnicos"),
        ("cortica+compositos+subprodutos", "Cortiça & Compósitos"),
    ]

    def fetch_signals(self, max_per_query: int = 8) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        signals: List[Dict[str, Any]] = []
        seen_urls = set()
        errors = 0

        for q, sector_hint in self.SEARCH_QUERIES:
            url = f"https://www.net-empregos.com/pesquisa-empregos.asp?chaves={q}"
            try:
                resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=8)
                if resp.status_code != 200:
                    errors += 1
                    continue
                soup = BeautifulSoup(resp.text, "html.parser")
                cards = soup.select(".job-item")
                count_for_q = 0
                for card in cards:
                    if count_for_q >= max_per_query:
                        break
                    link_el = card.select_one("a.oferta-link")
                    if not link_el:
                        continue
                    title = link_el.get_text(strip=True)
                    href = link_el.get("href") or ""
                    if not title or not href or not is_relevant_technical_title(title):
                        continue

                    full_url = urllib.parse.urljoin("https://www.net-empregos.com", href)
                    if full_url in seen_urls:
                        continue

                    bits = [x.strip() for x in card.get_text(" | ", strip=True).split(" | ") if x.strip()]
                    bits = [b for b in bits if b not in ("Oferta em Destaque", "Ver Oferta", title)]
                    company_name = bits[-1] if bits else ""
                    if is_excluded_employer(company_name):
                        continue

                    city = "Portugal"
                    date_str = ""
                    for b in bits:
                        if re.match(r"^\d{2}-\d{2}-\d{4}$", b):
                            date_str = b
                        elif b != company_name and "/" not in b and "(" not in b and len(b) < 28 and not b.startswith("Ref"):
                            city = b

                    seen_urls.add(full_url)
                    count_for_q += 1
                    signals.append({
                        "signal_type": "Vaga Ativa",
                        "source_name": self.SOURCE_NAME,
                        "company_name": company_name,
                        "city": city,
                        "title": title,
                        "excerpt": f"Recrutamento ativo detetado ({sector_hint}): {title} em {city} ({date_str}).",
                        "source_url": full_url,
                        "sector_hint": sector_hint,
                    })
            except Exception:
                errors += 1

        status = "ok" if signals or errors < len(self.SEARCH_QUERIES) else "error"
        return signals, {"source": self.SOURCE_NAME, "status": status, "count": len(signals)}


class GoogleNewsPTConnector:
    SOURCE_NAME = "Google News PT (Imprensa Económica & Setorial)"

    NEWS_QUERIES = [
        ('("novo material" OR "materiais sustentáveis" OR bioplásticos OR reciclagem) ("embalagem" OR "plástico" OR cortiça) indústria Portugal', "Embalagem & Plásticos"),
        ('(PFAS OR "matérias-primas" OR barreira OR revestimento) ("papel" OR "cartão" OR embalagem OR têxtil) Portugal', "Papel & Cartão"),
        ('("Portugal 2030" OR "Compete 2030" OR SIFIDE OR ANI) ("formulação" OR "polímeros" OR "revestimentos" OR "bio-based" OR "subprodutos") empresa Portugal', "Embalagem & Plásticos"),
        ('(efluentes OR "águas residuais" OR coima OR "valorização de subprodutos") (fábrica OR indústria OR cortiça OR agroindústria OR curtumes) Portugal', "Agroindústria & Subprodutos"),
        ('(solventes OR adesivos OR borracha OR elastómeros OR compósitos OR calçado) ("substituir" OR "formulação" OR "novos materiais") Portugal', "Calçado & Elastómeros"),
        ('(tensioativos OR cosmética OR detergentes OR tintas) ("formulação" OR biodegradável OR "matérias-primas" OR ensaios) Portugal', "Cosmética & Detergentes"),
    ]

    def fetch_signals(self, max_per_query: int = 5) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        signals: List[Dict[str, Any]] = []
        seen_links = set()
        errors = 0

        for q, sector_hint in self.NEWS_QUERIES:
            encoded = urllib.parse.quote(q)
            url = f"https://news.google.com/rss/search?q={encoded}&hl=pt-PT&gl=PT&ceid=PT:pt-150"
            try:
                resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=8)
                if resp.status_code != 200:
                    errors += 1
                    continue
                root = ET.fromstring(resp.text)
                items = root.findall("./channel/item")[:max_per_query]
                for item in items:
                    title = (item.findtext("title") or "").strip()
                    link = (item.findtext("link") or "").strip()
                    pub_date = (item.findtext("pubDate") or "").strip()
                    source_el = item.find("source")
                    media_name = source_el.text.strip() if source_el is not None and source_el.text else "Imprensa PT"
                    if not title or not link or link in seen_links:
                        continue
                    seen_links.add(link)
                    signals.append({
                        "signal_type": "Imprensa PT",
                        "source_name": f"{media_name} (via Google News)",
                        "company_name": "",  # Será extraído pelo classificador
                        "city": "Portugal",
                        "title": title,
                        "excerpt": f"Notícia setorial ({sector_hint}) publicada em {media_name} ({pub_date[:16]}): {title}",
                        "source_url": link,
                        "sector_hint": sector_hint,
                    })
            except Exception:
                errors += 1

        status = "ok" if signals or errors < len(self.NEWS_QUERIES) else "error"
        return signals, {"source": self.SOURCE_NAME, "status": status, "count": len(signals)}


class CordisPTConnector:
    SOURCE_NAME = "CORDIS UE (Projetos I&D com Empresas PT)"

    TOPICS = [
        ("packaging", "Embalagens & Plásticos"),
        ("footwear", "Calçado & Borrachas Técnicas"),
        ("textile", "Têxteis Funcionais"),
        ("coating", "Tintas, Resinas & Químicos"),
        ("cosmetic", "Cosmética & Detergentes"),
    ]

    def fetch_signals(self, max_projects_per_topic: int = 2, country: str = "PT") -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        signals: List[Dict[str, Any]] = []
        seen_pairs = set()
        cc = (country or "PT").strip().upper()
        country_kw = "Spain" if cc == "ES" else "Portugal"
        source_label = "CORDIS UE (Projetos I&D com Empresas ES)" if cc == "ES" else self.SOURCE_NAME

        for topic, sector_hint in self.TOPICS:
            q = f"contenttype='project' AND '{country_kw}' AND '{topic}'"
            url = "https://cordis.europa.eu/search/en"
            try:
                resp = requests.get(
                    url,
                    params={"q": q, "format": "json"},
                    headers={"User-Agent": USER_AGENT},
                    timeout=9,
                )
                if resp.status_code != 200:
                    continue
                hits = resp.json().get("hits", {}).get("hit", [])[:max_projects_per_topic]
                for h in hits:
                    proj = h.get("project") or {}
                    proj_id = proj.get("id")
                    acronym = proj.get("acronym") or proj_id
                    proj_title = proj.get("title") or ""
                    teaser = proj.get("teaser") or proj.get("objective") or ""
                    if not proj_id:
                        continue

                    # Consultar XML do projeto para obter empresas privadas do país alvo (ativos e concluídos)
                    xml_resp = requests.get(
                        f"https://cordis.europa.eu/project/id/{proj_id}?format=xml",
                        headers={"User-Agent": USER_AGENT},
                        timeout=8,
                    )
                    if xml_resp.status_code != 200:
                        continue
                    root = ET.fromstring(xml_resp.text)
                    for org in root.iter():
                        if not org.tag.endswith("organization"):
                            continue
                        org_country = (next((el.text for el in org.iter() if el.tag.endswith("country")), "") or "").strip().upper()
                        if org_country != cc:
                            continue
                        legal_name = (next((el.text for el in org if el.tag.endswith("legalName")), "") or "").strip()
                        city = (next((el.text for el in org.iter() if el.tag.endswith("city")), "") or country_kw).strip()
                        if not legal_name:
                            continue
                        if is_excluded_employer(legal_name):
                            continue
                        pair_key = f"{legal_name.lower()}::{proj_id}"
                        if pair_key in seen_pairs:
                            continue
                        seen_pairs.add(pair_key)
                        signals.append({
                            "signal_type": "CORDIS I&D",
                            "source_name": source_label,
                            "country": cc,
                            "company_name": legal_name.title(),
                            "city": city.title() if city else country_kw,
                            "title": f"Projeto Europeu {acronym}: {proj_title[:120]}",
                            "excerpt": f"Empresa ({cc}) parceira no consórcio europeu {acronym} ({sector_hint}): {teaser[:220]}",
                            "source_url": f"https://cordis.europa.eu/project/id/{proj_id}",
                            "sector_hint": sector_hint,
                        })
            except Exception:
                continue

        return signals, {"source": source_label, "status": "ok", "count": len(signals)}


class OpenAlexPTIndustryConnector:
    SOURCE_NAME = "OpenAlex Indústria PT (Co-autores Empresariais)"

    QUERIES = [
        ("polymer packaging coating barrier", "Embalagem & Plásticos"),
        ("cork composite bio-based polymer", "Cortiça & Compósitos"),
        ("footwear rubber elastomer adhesive", "Calçado & Elastómeros"),
        ("textile functional coating fiber", "Têxteis Técnicos"),
        ("cosmetic surfactant detergent formulation", "Cosmética & Detergentes"),
        ("agro-industrial byproduct valorization chemistry", "Agroindústria & Subprodutos"),
    ]

    def fetch_signals(self, per_query: int = 5) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        signals: List[Dict[str, Any]] = []
        seen_orgs = set()

        for q, sector_hint in self.QUERIES:
            try:
                resp = requests.get(
                    "https://api.openalex.org/works",
                    params={
                        "search": q,
                        "filter": "authorships.institutions.country_code:PT,authorships.institutions.type:company",
                        "per-page": per_query,
                        "sort": "publication_year:desc",
                    },
                    headers={"User-Agent": "Science351-LeadDiscovery/2.0 (mailto:research@science351.pt)"},
                    timeout=8,
                )
                if resp.status_code != 200:
                    continue
                for w in resp.json().get("results", []):
                    title = (w.get("title") or "").strip()
                    doi = w.get("doi") or ""
                    year = w.get("publication_year") or ""
                    for auth in w.get("authorships", []):
                        for inst in auth.get("institutions", []):
                            if inst.get("country_code") != "PT" or inst.get("type") != "company":
                                continue
                            cname = (inst.get("display_name") or "").replace(" (Portugal)", "").strip()
                            if not cname or is_excluded_employer(cname):
                                continue
                            key = f"{cname.lower()}::{doi}"
                            if key in seen_orgs:
                                continue
                            seen_orgs.add(key)
                            signals.append({
                                "signal_type": "OpenAlex Indústria PT",
                                "source_name": self.SOURCE_NAME,
                                "company_name": cname,
                                "city": "Portugal",
                                "title": f"I&D Industrial ({year}): {title[:120]}",
                                "excerpt": f"Empresa portuguesa identificada como co-autora científica em {sector_hint}: {title}",
                                "source_url": doi or w.get("id") or "https://openalex.org",
                                "sector_hint": sector_hint,
                            })
            except Exception:
                continue

        return signals, {"source": self.SOURCE_NAME, "status": "ok", "count": len(signals)}


class SerperFutureConnector:
    SOURCE_NAME = "Serper PT Indústria & SIFIDE (Pesquisa Focada)"

    PT_INDUSTRIAL_QUERIES = [
        (
            '("Portugal 2030" OR "Compete 2030" OR SIFIDE OR ANI) ("formulação" OR "novos materiais" OR "bioplásticos" OR "revestimentos" OR "polímeros") empresa indústria portugal -site:gov.pt -site:ips.pt -site:up.pt -site:ua.pt -site:uminho.pt',
            "Projeto I&D PT",
            "Embalagem & Plásticos",
        ),
        (
            '("Engenheiro de Materiais" OR "Formulador" OR "Diretor de I&D" OR "Qualidade e Produto") ("polímeros" OR "tintas" OR "adesivos" OR "embalagem" OR "cosmética" OR "cortiça") portugal',
            "Vaga Ativa",
            "Tintas/Revestimentos/Adesivos",
        ),
        (
            '("substituição de" OR "matérias-primas" OR "barreira" OR "PFAS" OR "bio-based") ("embalagem" OR "papel" OR "cartão" OR "plásticos") fábrica OR indústria portugal',
            "Imprensa PT",
            "Embalagem & Plásticos",
        ),
        (
            '("compósitos" OR "elastómeros" OR "revestimentos" OR "têxteis técnicos" OR "calçado") ("I&D" OR "novos materiais" OR "sustentável" OR "ensaios") empresa portugal',
            "Imprensa PT",
            "Cortiça & Compósitos",
        ),
        (
            '("valorização de subprodutos" OR "resíduos industriais" OR "efluentes" OR "tensioativos") ("agroindústria" OR "detergentes" OR "cosmética" OR "fábrica") portugal',
            "Imprensa PT",
            "Agroindústria & Subprodutos",
        ),
    ]

    def fetch_industrial_signals(self, per_query: int = 6) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """Regra 5 & 6: Queries via Serper/Google CSE focadas exclusivamente nos 8 setores industriais PT e incentivos SIFIDE/PT2030."""
        from .enrichment import _extract_domain, validate_pt_company_identity_and_domain
        from .classifier import (
            KNOWN_PT_INDUSTRIAL_COMPANIES,
            _extract_company_from_news_title,
            is_non_client_entity,
        )

        signals: List[Dict[str, Any]] = []
        seen_urls = set()
        modes = set()
        for q, default_sig_type, sector_hint in self.PT_INDUSTRIAL_QUERIES:
            hits, mode = _serper_or_cse_search(q, max_results=per_query)
            modes.add(mode)
            for hit in hits:
                url = (hit.get("link") or hit.get("url") or "").strip()
                title = (hit.get("title") or "").strip()
                snippet = (hit.get("snippet") or "").strip()
                if not url or url in seen_urls:
                    continue
                low_all = f"{title} {snippet} {url}".lower()
                # Ignorar domínios académicos/governamentais ou notícias puramente energéticas/IT
                if any(dom in url.lower() for dom in (".edu", ".ac.", ".up.pt", ".ua.pt", ".uminho.pt", ".uc.pt", ".unl.pt", ".ulisboa.pt", "inesctec", "citeve", "centimfe", "piep.pt", "centi.pt", "inegi.pt", "isq.pt")):
                    continue
                if is_non_client_entity(title, f"{snippet} {url}"):
                    continue

                cname = ""
                for known_name, _, _ in KNOWN_PT_INDUSTRIAL_COMPANIES:
                    if re.search(rf"(?<![a-z0-9]){re.escape(known_name.lower())}(?![a-z0-9])", low_all):
                        cname = known_name
                        break
                if not cname:
                    extracted = _extract_company_from_news_title(f"{title}. {snippet}", {"configured": False})
                    if extracted:
                        cname = extracted[0]
                if not cname:
                    dom = _extract_domain(url)
                    if dom and not any(
                        pub in dom
                        for pub in (
                            "linkedin.", "net-empregos", "sapo.", "eco.pt", "jornaldenegocios",
                            "dinheirovivo", "observador", "publico.pt", "expresso.pt", "rtp.pt",
                            "portugal2030", "compete2030", "ani.pt", "vidarural", "agronegocios",
                            "ambientemagazine", "hipersuper", "marketeer", "vidaeconomica",
                            "vozdocampo", "agroportal", "jornaleconomico", "dn.pt", "jn.pt",
                        )
                    ):
                        stem = dom.split(".")[0]
                        if len(stem) >= 3:
                            cname = stem.capitalize()

                if not cname or is_excluded_employer(cname):
                    continue
                ok_id, _ = validate_pt_company_identity_and_domain(cname, url, page_text=snippet, title=title)
                if not ok_id:
                    continue
                seen_urls.add(url)
                sig_type = default_sig_type
                if any(jk in low_all for jk in ("vaga", "emprego", "recruta", "engenheiro de materiais", "formulador", "diretor de i&d", "qualidade e produto", "linkedin.com/jobs", "net-empregos")):
                    sig_type = "Vaga Ativa"
                signals.append({
                    "signal_type": sig_type,
                    "source_name": self.SOURCE_NAME,
                    "company_name": cname,
                    "city": "Portugal",
                    "title": title[:160],
                    "excerpt": f"{title}. {snippet}"[:480],
                    "body_text": f"{title}. {snippet}",
                    "source_url": url,
                    "sector_hint": sector_hint,
                })
        return signals, {"source": self.SOURCE_NAME, "status": "ok" if signals or "no_credentials" not in modes else "awaiting_credentials", "count": len(signals)}

    def status_info(self) -> Dict[str, Any]:
        serper_key = os.environ.get("SERPER_API_KEY", "").strip()
        cse_key = os.environ.get("GOOGLE_CSE_API_KEY", "").strip()
        cse_cx = os.environ.get("GOOGLE_CSE_CX", "").strip()
        if serper_key or (cse_key and cse_cx):
            provider = "Serper" if serper_key else "Google CSE"
            return {
                "source": self.SOURCE_NAME,
                "status": "configured",
                "message": f"Pesquisa web alargada ativa via {provider}.",
                "count": 0,
            }
        if cse_key and not cse_cx:
            return {
                "source": self.SOURCE_NAME,
                "status": "awaiting_cx",
                "message": (
                    "Chave GOOGLE_CSE_API_KEY gravada no .env; falta definir GOOGLE_CSE_CX "
                    "(ID do Programmable Search Engine em programmablesearchengine.google.com) para ativar consultas."
                ),
                "count": 0,
            }
        return {
            "source": self.SOURCE_NAME,
            "status": "awaiting_credentials",
            "message": "Lembrete: Pronto para integrar Serper ou Google CSE no .env para alargar vagas e páginas corporativas.",
            "count": 0,
        }


class LinkedInPTConnector:
    SOURCE_NAME = "LinkedIn Jobs PT (Vagas Técnicas & I&D)"

    SEARCH_QUERIES = [
        ("engenheiro de materiais polimeros", "Embalagem & Plásticos"),
        ("formulador tintas revestimentos adesivos", "Tintas/Revestimentos/Adesivos"),
        ("diretor i&d qualidade e produto industria", "Papel & Cartão"),
        ("cosmetica detergentes formulacao quimica", "Cosmética & Detergentes"),
        ("textil calcado elastomer cortica compositos", "Calçado & Elastómeros"),
    ]

    def fetch_signals(self, max_per_query: int = 6) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        signals: List[Dict[str, Any]] = []
        seen_urls = set()
        errors = 0

        for q, sector_hint in self.SEARCH_QUERIES:
            url = (
                "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
                f"?keywords={urllib.parse.quote(q)}&location=Portugal"
            )
            try:
                resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=9)
                if resp.status_code != 200:
                    errors += 1
                    continue
                soup = BeautifulSoup(resp.text, "html.parser")
                count_q = 0
                for card in soup.select("li"):
                    if count_q >= max_per_query:
                        break
                    t_el = card.select_one("h3.base-search-card__title")
                    c_el = card.select_one("h4.base-search-card__subtitle")
                    loc_el = card.select_one("span.job-search-card__location")
                    a_el = card.select_one("a.base-card__full-link")
                    title = t_el.get_text(strip=True) if t_el else ""
                    company_name = c_el.get_text(strip=True) if c_el else ""
                    city = (loc_el.get_text(strip=True).split(",")[0] if loc_el else "Portugal") or "Portugal"
                    href = (a_el.get("href") or "").split("?")[0] if a_el else ""

                    if not href or href in seen_urls:
                        continue
                    if not is_relevant_technical_title(title) or is_excluded_employer(company_name):
                        continue

                    seen_urls.add(href)
                    count_q += 1
                    signals.append({
                        "signal_type": "Vaga Ativa",
                        "source_name": self.SOURCE_NAME,
                        "company_name": company_name,
                        "city": city,
                        "title": title,
                        "excerpt": f"Vaga ativa detetada no LinkedIn PT ({sector_hint}): {title} em {city}.",
                        "source_url": href,
                        "sector_hint": sector_hint,
                    })
            except Exception:
                errors += 1

        status = "ok" if signals or errors < len(self.SEARCH_QUERIES) else "error"
        return signals, {"source": self.SOURCE_NAME, "status": status, "count": len(signals)}


class EuraxessPTConnector:
    SOURCE_NAME = "EURAXESS Portugal (Investigação & Instituições I&D)"

    def fetch_signals(self, max_items: int = 8) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        signals: List[Dict[str, Any]] = []
        seen_urls = set()

        # 1. Feed RSS oficial EURAXESS (filtra instituições portuguesas e áreas de materiais/química)
        try:
            resp = requests.get(
                "https://euraxess.ec.europa.eu/job-feed",
                headers={"User-Agent": USER_AGENT},
                timeout=9,
            )
            if resp.status_code == 200 and "<item" in resp.text:
                root = ET.fromstring(resp.text)
                ns_dc = "{http://purl.org/dc/elements/1.1/}creator"
                for item in root.findall("./channel/item"):
                    title = (item.findtext("title") or "").strip()
                    link = (item.findtext("link") or "").strip()
                    desc = (item.findtext("description") or "").strip()
                    creator = (item.findtext(ns_dc) or "").replace(" via MyNetwork", "").strip()
                    hay = f"{title} {desc} {creator}".lower()
                    if not link or link in seen_urls:
                        continue
                    is_pt = any(tok in hay for tok in PT_GEO_TOKENS)
                    if not is_pt or not is_relevant_technical_title(f"{title} {desc[:180]}"):
                        continue
                    if is_excluded_employer(creator):
                        continue
                    seen_urls.add(link)
                    signals.append({
                        "signal_type": "EURAXESS I&D",
                        "source_name": self.SOURCE_NAME,
                        "company_name": creator,
                        "city": "Portugal",
                        "title": title[:140],
                        "excerpt": f"Bolsa/posição de investigação EURAXESS PT: {title[:160]}",
                        "source_url": link,
                        "sector_hint": "Tintas, Resinas & Químicos",
                    })
                    if len(signals) >= max_items:
                        break
        except Exception:
            pass

        # 2. Se houver Serper/Google CSE, ampliar para todo o índice EURAXESS Portugal
        serper_hits, mode = _serper_or_cse_search(
            'site:euraxess.ec.europa.eu/jobs Portugal (chemistry OR polymer OR materials OR packaging OR coating)',
            max_results=max_items,
        )
        for item in serper_hits:
            link = item.get("link", "")
            if not link or link in seen_urls:
                continue
            title = item.get("title", "")
            snippet = item.get("snippet", "")
            seen_urls.add(link)
            signals.append({
                "signal_type": "EURAXESS I&D",
                "source_name": self.SOURCE_NAME,
                "company_name": "",
                "city": "Portugal",
                "title": f"{title} {snippet[:120]}".strip(),
                "excerpt": snippet[:220],
                "source_url": link,
                "sector_hint": "Tintas, Resinas & Químicos",
            })

        msg = (
            "Feed RSS EURAXESS consultado"
            + (" + índice Serper/CSE." if mode != "no_credentials" else " (janela RSS recente; adicione SERPER_API_KEY para pesquisa histórica em PT).")
        )
        return signals, {"source": self.SOURCE_NAME, "status": "ok", "count": len(signals), "message": msg}


class BepPTConnector:
    SOURCE_NAME = "BEP - Bolsa de Emprego Público PT"

    def fetch_signals(self, max_items: int = 6) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        signals: List[Dict[str, Any]] = []
        seen_urls = set()

        # 1. Via pesquisa indexada oficial se Serper/CSE configurado
        serper_hits, mode = _serper_or_cse_search(
            'site:bep.gov.pt ("química" OR "materiais" OR "laboratório" OR "investigador" OR "polímeros")',
            max_results=max_items,
        )
        for item in serper_hits:
            link = item.get("link", "")
            if not link or link in seen_urls:
                continue
            title = item.get("title", "")
            if not is_relevant_technical_title(title):
                continue
            seen_urls.add(link)
            signals.append({
                "signal_type": "BEP Pública",
                "source_name": self.SOURCE_NAME,
                "company_name": "",
                "city": "Portugal",
                "title": title[:140],
                "excerpt": item.get("snippet", "")[:220],
                "source_url": link,
                "sector_hint": "Tintas, Resinas & Químicos",
            })

        if signals:
            return signals, {"source": self.SOURCE_NAME, "status": "ok", "count": len(signals)}

        # 2. Tentativa direta respeitosa ao portal BEP (algumas redes externas recebem timeout)
        try:
            r = requests.get(
                "https://www.bep.gov.pt/pages/oferta/Oferta_Pesquisa_basica.aspx",
                headers={"User-Agent": USER_AGENT},
                timeout=5,
            )
            if r.status_code == 200:
                soup = BeautifulSoup(r.text, "html.parser")
                for a in soup.select("a[href*='Oferta_Detalhes']"):
                    title = a.get_text(strip=True)
                    href = urllib.parse.urljoin("https://www.bep.gov.pt", a.get("href", ""))
                    if not is_relevant_technical_title(title) or href in seen_urls:
                        continue
                    row_txt = a.parent.parent.get_text(" | ", strip=True) if a.parent and a.parent.parent else ""
                    parts = [p.strip() for p in row_txt.split("|") if p.strip() and p.strip() != title]
                    org = parts[0] if parts else ""
                    if is_excluded_employer(org):
                        continue
                    seen_urls.add(href)
                    signals.append({
                        "signal_type": "BEP Pública",
                        "source_name": self.SOURCE_NAME,
                        "company_name": org,
                        "city": "Portugal",
                        "title": title,
                        "excerpt": f"Concurso público BEP: {title} ({org}).",
                        "source_url": href,
                        "sector_hint": "Tintas, Resinas & Químicos",
                    })
                    if len(signals) >= max_items:
                        break
                return signals, {"source": self.SOURCE_NAME, "status": "ok", "count": len(signals)}
            return [], {
                "source": self.SOURCE_NAME,
                "status": "unreachable_timeout",
                "count": 0,
                "message": f"Portal BEP respondeu HTTP {r.status_code}; configure SERPER_API_KEY para indexação site:bep.gov.pt.",
            }
        except Exception:
            return [], {
                "source": self.SOURCE_NAME,
                "status": "unreachable_timeout",
                "count": 0,
                "message": "Portal www.bep.gov.pt inacessível diretamente desta rede (timeout); configure SERPER_API_KEY para pesquisa site:bep.gov.pt.",
            }


class IndeedPTConnector:
    SOURCE_NAME = "Indeed Portugal"

    def fetch_signals(self, max_items: int = 6) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        signals: List[Dict[str, Any]] = []
        serper_hits, mode = _serper_or_cse_search(
            'site:pt.indeed.com ("química" OR "polímeros" OR "materiais" OR "embalagem" OR "laboratório")',
            max_results=max_items,
        )
        for item in serper_hits:
            title = item.get("title", "")
            if not is_relevant_technical_title(title):
                continue
            signals.append({
                "signal_type": "Vaga Ativa",
                "source_name": self.SOURCE_NAME,
                "company_name": "",
                "city": "Portugal",
                "title": f"{title} {item.get('snippet', '')[:100]}".strip(),
                "excerpt": item.get("snippet", "")[:220],
                "source_url": item.get("link", "https://pt.indeed.com"),
                "sector_hint": "Tintas, Resinas & Químicos",
            })

        if mode != "no_credentials":
            return signals, {"source": self.SOURCE_NAME, "status": "ok", "count": len(signals)}

        try:
            r = requests.get(
                "https://pt.indeed.com/jobs?q=quimica&l=Portugal",
                headers={"User-Agent": USER_AGENT},
                timeout=6,
            )
            if r.status_code == 403:
                return [], {
                    "source": self.SOURCE_NAME,
                    "status": "blocked_antibot",
                    "count": 0,
                    "message": "Bloqueado por proteção anti-bot (HTTP 403); ative SERPER_API_KEY ou GOOGLE_CSE_API_KEY para consultar via índice web.",
                }
            return [], {
                "source": self.SOURCE_NAME,
                "status": "ok",
                "count": 0,
                "message": f"HTTP {r.status_code} obtido sem cartões estáticos (renderização dinâmica).",
            }
        except Exception as exc:
            return [], {
                "source": self.SOURCE_NAME,
                "status": "unreachable_timeout",
                "count": 0,
                "message": f"Falha de ligação ao Indeed PT: {str(exc)[:90]}",
            }


def _scan_agency_listings(
    source_name: str,
    urls_with_hints: List[Tuple[str, str]],
    selector: str,
    base_url: str,
    max_per_url: int = 5,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    """
    Lê vagas técnicas de consultoras (Hays / Michael Page):
    Como o cliente final é normalmente confidencial, separa sinais de mercado anónimos
    para não poluir o CRM com leads falsas da agência.
    """
    named_signals: List[Dict[str, Any]] = []
    market_signals: List[Dict[str, Any]] = []
    seen_urls = set()
    errors = 0

    for url, sector_hint in urls_with_hints:
        try:
            resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=8)
            if resp.status_code != 200:
                errors += 1
                continue
            soup = BeautifulSoup(resp.text, "html.parser")
            cnt = 0
            for a in soup.select(selector):
                if cnt >= max_per_url:
                    break
                title = a.get_text(" ", strip=True)
                href = urllib.parse.urljoin(base_url, a.get("href") or "")
                if not href or href in seen_urls or title.lower() in ("detalhes da oferta", "ver oferta"):
                    continue
                if not is_relevant_technical_title(title):
                    continue
                seen_urls.add(href)
                cnt += 1
                card_txt = a.parent.parent.get_text(" | ", strip=True)[:220] if a.parent and a.parent.parent else title
                market_signals.append({
                    "source_name": source_name,
                    "title": title,
                    "sector_hint": sector_hint,
                    "city": "Portugal",
                    "excerpt": card_txt,
                    "source_url": href,
                })
        except Exception:
            errors += 1

    total = len(market_signals) + len(named_signals)
    status = "ok" if total or errors < len(urls_with_hints) else "error"
    msg = (
        f"{len(market_signals)} procura(s) técnica(s) detetada(s) em regime confidencial de agência (visível nos sinais de mercado)."
        if market_signals
        else "Sem novas vagas técnicas relevantes no momento."
    )
    return named_signals, market_signals, {"source": source_name, "status": status, "count": total, "message": msg}


class HaysPTConnector:
    SOURCE_NAME = "Hays Portugal (Sinais de Recrutamento)"

    URLS = [
        ("https://www.hays.pt/emprego-pesquisa?q=quimica", "Tintas, Resinas & Químicos"),
        ("https://www.hays.pt/emprego-pesquisa?q=laboratorio", "Tintas, Resinas & Químicos"),
        ("https://www.hays.pt/emprego-pesquisa?q=materiais+embalagem", "Embalagens & Plásticos"),
    ]

    def fetch_signals(self, max_per_query: int = 5) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
        return _scan_agency_listings(
            source_name=self.SOURCE_NAME,
            urls_with_hints=self.URLS,
            selector="div.job-container h3 a",
            base_url="https://www.hays.pt",
            max_per_url=max_per_query,
        )


class MichaelPagePTConnector:
    SOURCE_NAME = "Michael Page Portugal (Engenharia & Indústria)"

    URLS = [
        ("https://www.michaelpage.pt/jobs/engenharia-e-producao", "Embalagens & Plásticos"),
        ("https://www.michaelpage.pt/jobs/healthcare-life-sciences", "Cosmética & Detergentes"),
    ]

    def fetch_signals(self, max_per_url: int = 6) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
        return _scan_agency_listings(
            source_name=self.SOURCE_NAME,
            urls_with_hints=self.URLS,
            selector="a[href*='/job-detail/']",
            base_url="https://www.michaelpage.pt",
            max_per_url=max_per_url,
        )
