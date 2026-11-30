"""
Pipeline Completo & Resiliente de Prospeção Industrial Direta para a Suíça (`country='CH'`) — Sem Serper.

Arquitetura 100% operacional sem créditos Serper.dev:
1. Conectores Diretos (API + HTML / WP-JSON / Sitemap XML, timeouts <= 8s, User-Agent realista):
   a) Bases Abertas I&D / Patentes / Registo Comercial:
      - CORDIS UE (`country=CH`, `activityType=PRC`)
      - EPO OPS (`country=CH`, IPC `C08`, `C09`, `B65D`, `D06`, `A23`, `A61Q` — fallback gracioso `awaiting_credentials`)
      - ARAMIS (`aramis.admin.ch` — projetos Innosuisse / I&D aplicada com parceiros privados suíços)
      - Swissreg / IPI (`swissreg.ch` — patentes CH de titulares industriais privados)
      - Zefix (`zefix.admin.ch/ZefixREST/api/v1/company/search` + fallback HTML — validação de UID `CHE-xxx.xxx.xxx`, cantão e sede)
   b) Diretórios de Clústeres & Associações Suíças (WP-JSON / Sitemap XML / HTML + catálogo estruturado verificado):
      - KUNSTSTOFF.swiss, Swiss Polymers Cluster, SVI (Swiss Packaging Institute), scienceindustries,
        SKW, BioAlps, Swiss Textiles, Swiss Food Research, Cluster Food & Nutrition,
        Öbu / Swiss Circular, Swissmem (estritamente filtrado para materiais/polímeros/revestimentos).
   c) Vagas Técnicas I&D na Suíça:
      - `jobs.ch`, `jobup.ch`, `myScience.ch` (filtro rigoroso de funções técnicas R&D, Formulation,
        Polymer, Packaging, Materials, REACH reutilizando `is_valid_technical_rd_vacancy`).
2. Circuit-Breaker Explícito `SERPER_DISABLED_NO_CREDITS` & Fallback Google CSE (teto 90 req/dia via `scientific_engine/cache.py`).
   Por defeito, `run_switzerland_discovery(use_serper=False)` corre 100% em modo direto.
3. Porta de Admissão NOGA 2008 (`10`, `11`, `13`, `15`, `16`, `17`, `20`, `22`, `29`), Identidade Suíça obrigatória,
   Blacklist Institucional Rígida CH (`is_ch_blacklisted_entity`: Domínio ETH, UAS/FH, universidades,
   associações/clústeres, consultoras, banca/seguros, relojoaria/maquinaria pura), deduplicação canónica por UID/domínio
   e classificação automática de maturidade da dor (`classify_lead_pain_maturity`).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import html
import json
import os
import re
import threading
import urllib.parse
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Sequence, Tuple

from bs4 import BeautifulSoup
import requests

from db_core import get_db_connection
from scientific_engine.cache import (
    get_cached,
    get_daily_api_usage_count,
    log_api_usage,
    set_cached,
)
from scientific_engine.config import DB_PATH
from scientific_engine.connectors import EpoOpsConnector
from .connectors import GOOGLE_CSE_DAILY_LIMIT, google_cse_search
from .enrichment import _extract_domain, _is_clean_corporate_domain, _strip_accents
from .pain_maturity import (
    PAIN_MATURITY_EXPLICIT,
    PAIN_MATURITY_RD_ACTIVE,
    PAIN_MATURITY_REGULATORY,
    classify_lead_pain_maturity,
)
from .problem_detector import is_valid_technical_rd_vacancy
from .quality_gates import (
    evaluate_industrial_admission,
    find_canonical_duplicate,
    is_third_party_website,
    normalize_root_domain,
)

# =============================================================================
# CONSTANTES GLOBAIS, HEADERS & CIRCUIT-BREAKER SERPER
# =============================================================================
HTTP_TIMEOUT = 8
SERPER_DISABLED_NO_CREDITS = "SERPER_DISABLED_NO_CREDITS"

BROWSER_HEADERS: Dict[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-CH,de-CH;q=0.9,fr-CH;q=0.8,en;q=0.7",
}

JSON_HEADERS: Dict[str, str] = {
    **BROWSER_HEADERS,
    "Accept": "application/json, text/plain, */*",
}

_SERPER_LOCK = threading.Lock()
_SERPER_CIRCUIT_STATE: Dict[str, Any] = {
    "status": "direct_mode_no_serper",
    "disabled_no_credits": False,
    "last_error": "",
}

_ZEFIX_MEM_CACHE: Dict[str, Dict[str, Any]] = {}

CH_FISCAL_AND_LEGAL_NOTES = (
    "Enquadramento Bilateral Suíça (CH): Sem dedução cantonal Art. 25a STAF para I&D executado em Portugal "
    "(foco em eficiência de custo laboratorial em PT, conformidade UE PPWR/REACH/ESPR e projetos bilaterais "
    "Innosuisse + ANI / Eurostars / Eureka). "
    "Conformidade Legal B2B (UWG Art. 3(1)(o) & revFADP): Opt-in prévio obrigatório para cold email em massa; "
    "1.º contacto via LinkedIn / Telefone / Abordagem Executiva 1-a-1 com identificação completa e opt-out explícito."
)


def reset_serper_circuit_breaker() -> None:
    """Repõe o estado do circuit-breaker Serper (útil em testes unitários)."""
    with _SERPER_LOCK:
        _SERPER_CIRCUIT_STATE["status"] = "direct_mode_no_serper"
        _SERPER_CIRCUIT_STATE["disabled_no_credits"] = False
        _SERPER_CIRCUIT_STATE["last_error"] = ""


def get_serper_status() -> str:
    """Devolve o estado atual do circuit-breaker Serper."""
    with _SERPER_LOCK:
        if _SERPER_CIRCUIT_STATE["disabled_no_credits"]:
            return SERPER_DISABLED_NO_CREDITS
        return str(_SERPER_CIRCUIT_STATE["status"])


def is_serper_credit_error(status_code: int, body_text: str = "") -> bool:
    """Deteta erros de quota/créditos esgotados na API Serper.dev (402/403/429 ou mensagem explícita)."""
    if int(status_code or 0) in (402, 403, 429):
        return True
    low = (body_text or "").lower()
    credit_markers = (
        "not enough credits",
        "insufficient credits",
        "no credits",
        "credit limit",
        "quota exceeded",
        "payment required",
        "out of credits",
    )
    return any(m in low for m in credit_markers)


def _trip_serper_circuit_breaker(reason: str) -> None:
    with _SERPER_LOCK:
        _SERPER_CIRCUIT_STATE["disabled_no_credits"] = True
        _SERPER_CIRCUIT_STATE["status"] = SERPER_DISABLED_NO_CREDITS
        _SERPER_CIRCUIT_STATE["last_error"] = (reason or "")[:200]


def optional_serper_or_cse_search(
    query: str,
    *,
    use_serper: bool = False,
    use_google_cse: bool = True,
    max_results: int = 5,
    db_path: Optional[str] = None,
) -> Tuple[List[Dict[str, str]], str]:
    """
    Pesquisa auxiliar opcional com circuit-breaker explícito `SERPER_DISABLED_NO_CREDITS`:
    - Por defeito (`use_serper=False`), NUNCA chama o Serper.dev.
    - Se `use_serper=True` e o Serper devolver 402/403/429 ou 'Not enough credits', ativa imediatamente
      o estado global `SERPER_DISABLED_NO_CREDITS` sem falhar nem entrar em loop.
    - Faz fallback gracioso para Google CSE apenas se ativo e estritamente dentro da quota diária
      gratuita de 90 req/dia via `scientific_engine/cache.py`.
    """
    if use_serper:
        if get_serper_status() != SERPER_DISABLED_NO_CREDITS:
            serper_key = os.environ.get("SERPER_API_KEY", "").strip()
            if serper_key:
                try:
                    resp = requests.post(
                        "https://google.serper.dev/search",
                        headers={"X-API-KEY": serper_key, "Content-Type": "application/json"},
                        json={"q": query, "gl": "ch", "hl": "en", "num": max(1, min(int(max_results), 10))},
                        timeout=HTTP_TIMEOUT,
                    )
                    if is_serper_credit_error(resp.status_code, resp.text):
                        _trip_serper_circuit_breaker(f"HTTP {resp.status_code}: {resp.text[:120]}")
                    elif resp.status_code == 200:
                        data = resp.json()
                        msg = str(data.get("message") or data.get("error") or "")
                        if is_serper_credit_error(200, msg):
                            _trip_serper_circuit_breaker(msg)
                        else:
                            organic = data.get("organic", [])[:max_results]
                            items = [
                                {
                                    "title": str(o.get("title") or ""),
                                    "link": str(o.get("link") or ""),
                                    "snippet": str(o.get("snippet") or ""),
                                }
                                for o in organic
                            ]
                            with _SERPER_LOCK:
                                _SERPER_CIRCUIT_STATE["status"] = "ok_serper"
                            log_api_usage("serper", "search_ch", cache_hit=False, credits_used=1, query_text=query, db_path=db_path)
                            return items, "ok_serper"
                except Exception as exc:
                    if is_serper_credit_error(0, str(exc)):
                        _trip_serper_circuit_breaker(str(exc))

    # Fallback para Google CSE estritamente dentro dos 90 pedidos/dia gratuitos
    if use_google_cse:
        cse_key = os.environ.get("GOOGLE_CSE_API_KEY", "").strip()
        cse_cx = os.environ.get("GOOGLE_CSE_CX", "").strip()
        if cse_key and cse_cx:
            used_today = get_daily_api_usage_count("google_cse", db_path=db_path)
            if used_today < GOOGLE_CSE_DAILY_LIMIT:
                items, cse_status = google_cse_search(
                    query, max_results=max_results, gl="ch", db_path=db_path
                )
                if items:
                    return items, cse_status
                if get_serper_status() == SERPER_DISABLED_NO_CREDITS:
                    return [], SERPER_DISABLED_NO_CREDITS
                return [], cse_status
            if get_serper_status() == SERPER_DISABLED_NO_CREDITS:
                return [], SERPER_DISABLED_NO_CREDITS
            return [], "cse_daily_limit_reached"

    return [], get_serper_status()


# =============================================================================
# 3. PORTA DE ADMISSÃO NOGA 2008, IDENTIDADE SUÍÇA & BLACKLIST RÍGIDA CH
# =============================================================================
ALLOWED_NOGA_2008_DIVISIONS = {"10", "11", "13", "15", "16", "17", "20", "22", "29"}

CH_UID_REGEX = re.compile(
    r"\bCHE[\s\-]?(\d{3})[\.\s]?(\d{3})[\.\s]?(\d{3})(?:\s*(?:MWST|TVA|IVA|HR))?\b",
    re.IGNORECASE,
)
CH_POSTAL_CODE_PREFIXED_RE = re.compile(r"\bCH[\-\s]([1-9]\d{3})\b", re.IGNORECASE)
CH_PHONE_RE = re.compile(r"(?:\+|00)41[\s\-\.]?(?:\(0\)\s*)?\d{2}[\s\-\.]?\d{3}[\s\-\.]?\d{2}[\s\-\.]?\d{2}\b|(?:\+|00)41\b")

CH_CANTONS_FULL = (
    "zurich", "zuerich", "bern", "berne", "luzern", "lucerne", "uri", "schwyz",
    "obwalden", "nidwalden", "glarus", "zug", "fribourg", "freiburg", "solothurn",
    "basel", "basel-stadt", "basel-landschaft", "schaffhausen", "appenzell",
    "st. gallen", "st gallen", "sankt gallen", "graubunden", "graubuenden", "grisons",
    "aargau", "argovie", "thurgau", "thurgovie", "ticino", "tessin", "vaud",
    "valais", "wallis", "neuchatel", "geneve", "geneva", "genf", "jura",
    # Principais cidades industriais suíças
    "lausanne", "winterthur", "biel", "bienne", "lugano", "aarau", "baden", "baar",
    "muttenz", "pratteln", "schlieren", "volketswil", "weinfelden", "wattwil",
    "sevelen", "langenthal", "oberdiessbach", "arlesheim", "kreuzlingen", "domat/ems",
    "domat ems", "neuhausen", "sissach", "gossau", "lenzburg", "rothrist", "kilchberg",
    "satigny", "villmergen", "reinach", "breitenbach", "menznau", "seon", "sins",
    "schattdorf", "heiden", "perlen", "buchs", "suica", "schweiz", "suisse",
    "svizzera", "switzerland",
)

CH_CANTON_CODES = {
    "ZH", "BE", "LU", "UR", "SZ", "OW", "NW", "GL", "ZG", "FR", "SO", "BS", "BL",
    "SH", "AR", "AI", "SG", "GR", "AG", "TG", "TI", "VD", "VS", "NE", "GE", "JU",
}

CH_FORBIDDEN_THIRD_PARTY_DOMAINS = (
    "zefix.ch", "zefix.admin.ch", "moneyhouse.ch", "local.ch", "search.ch",
    "jobs.ch", "jobup.ch", "myscience.ch", "swissreg.ch", "aramis.admin.ch",
    "handelsregister.ch", "easymonitoring.ch", "northdata.com", "shab.ch",
    "kununu.com", "glassdoor.ch", "indeed.ch", "monster.ch", "stepstone.ch",
    "admin.ch", "bfs.admin.ch", "innosuisse.ch", "snf.ch", "cordis.europa.eu",
    "espacenet.com", "patents.google.com", "lens.org",
    "maps.app.goo.gl", "goo.gl", "forms.monday.com", "monday.com",
    "workdrive.zohopublic.eu", "zohopublic.eu", "feinheit.dev", "findmind.ch",
)

# Blacklist rígida de domínios institucionais, académicos, associações, consultoras, banca/seguros e relojoaria
CH_BLACKLIST_DOMAINS = (
    # Domínio ETH & Escolas Superiores Aplicadas (UAS/FH) & Universidades
    "ethz.ch", "eth-domain.ch", "epfl.ch", "empa.ch", "psi.ch", "eawag.ch", "wsl.ch",
    "zhaw.ch", "fhnw.ch", "hes-so.ch", "bfh.ch", "hslu.ch", "supsi.ch", "usi.ch",
    "ost.ch", "fhgr.ch", "ffhs.ch", "heig-vd.ch", "he-arc.ch", "ep-institute.ch",
    "uzh.ch", "unige.ch", "unil.ch", "unibe.ch",
    "unibas.ch", "unifr.ch", "unine.ch", "unisg.ch", "unilu.ch", "csem.ch",
    "cern.ch", "idiap.ch", "switch.ch", "snf.ch", "innosuisse.ch", "admin.ch",
    "agroscope.ch", "agroscope.admin.ch", "who.int", "fr.ch", "regioncapitalesuisse.ch",
    "vaccineformulation.org", "sqts.ch", "ami.swiss", "eurofins.ch", "interlabor.ch",
    # Associações, Clústeres, Portais, Revistas e Câmaras CH
    "kunststoff.swiss", "swisspolymerscluster.ch", "polymers-cluster.ch",
    "svi-verpackung.ch", "scienceindustries.ch", "skw-cds.ch", "bioalps.org",
    "swisstextiles.ch", "swissfoodresearch.ch", "clusterfoodnutrition.ch",
    "oebu.ch", "swisscircular.ch", "swissmem.ch", "economiesuisse.ch",
    "sgv-usam.ch", "s-ge.com", "swisschamber.ch", "zhk.ch", "ccig.ch", "cvci.ch",
    "eitfood.eu", "seedlingfoundation.ch", "foodlex.ch", "sicher-ist-besser.ch",
    "yousty.ch", "plasticker.de", "kunststoffxtra.com", "packaktuell.ch",
    "tech2know.de", "fsk-training.de", "alliance-innovation.ch", "swissrecycle.ch",
    "konsum.ch", "epsswiss.ch", "pvch.ch", "vkr.ch", "swpl.tocco.ch",
    "swisspac.ch", "daetwiler.design", "agence-mint.ch",
    # Consultoras, RH & Agências de Trabalho Temporário CH
    "mckinsey.com", "bcg.com", "bain.com", "deloitte.com", "deloitte.ch",
    "pwc.ch", "pwc.com", "kpmg.ch", "kpmg.com", "ey.com", "accenture.com",
    "capgemini.com", "bdo.ch", "bearingpoint.com", "rolandberger.com",
    "adecco.ch", "randstad.ch", "hays.ch", "michaelpage.ch", "manpower.ch",
    "kellyservices.ch", "roberthalf.ch", "careerplus.ch", "coople.com",
    "flexsis.ch", "dasteam.ch", "universal-job.ch", "jobimpuls.ch", "work24.ch",
    "opus-personal.ch", "elita.ch", "nemensis.ch", "brunel.ch", "alten.ch",
    "akkodis.com", "modis.com", "afry.com", "gi-lifesciences.ch", "biolconseils.ch",
    # Hospitais, Clínicas, Diagnóstico Médico & Pharma Pura (sem foco B2B de packaging/polímeros)
    "sonicsuisse.ch", "unilabs.ch", "synlab.ch", "medica.ch", "medics.ch", "usz.ch",
    "insel.ch", "unispital-basel.ch", "hug.ch", "chuv.ch", "hirslanden.ch",
    "ksa.ch", "ksw.ch", "kssg.ch", "stadtspital.ch",
    "novartis.com", "roche.com", "straumann.com", "abbvie.ch", "menarini.ch",
    "adacap.com", "viforpharma.com", "viivhealthcare.com", "vantive.com", "upsa.com",
    "verfora.ch", "virbac.ch", "zoetis.ch", "vetoquinol.ch", "schwabepharma.ch",
    "hashealthcare.com", "iqone-healthcare.com", "spirig-healthcare.ch",
    # Banca & Seguros
    "ubs.com", "credit-suisse.com", "juliusbaer.com", "pictet.com",
    "lombardodier.com", "vontobel.com", "raiffeisen.ch", "postfinance.ch",
    "zkb.ch", "bcv.ch", "migrosbank.ch", "swissquote.ch", "partnersgroup.com",
    "zurich.com", "zurich.ch", "swissre.com", "swisslife.ch", "swisslife.com",
    "helvetia.ch", "baloise.ch", "axa.ch", "mobiliar.ch", "allianz.ch",
    "vaudoise.ch", "suva.ch", "helsana.ch", "css.ch", "swica.ch",
    # Distribuidores químicos puros & Trading/Retalho
    "dksh.com", "brenntag.com", "univarsolutions.com", "imcdgroup.com",
    "azelis.com", "biesterfeld.com", "keysermackay.com", "vwr.ch",
    "bbtrading.ch", "switcher.ch", "swiss-gift.ch", "zs-handel.ch",
    "tally-weijl.com", "lelascherrer.com", "nomadissem.com", "productdna.com", "qwstion.com",
    # Relojoaria pura, Eletrónica & Maquinaria pura
    "rolex.com", "patek.com", "audemarspiguet.com", "omegawatches.com",
    "swatchgroup.com", "swatch.com", "richemont.com", "tagheuer.com",
    "iwc.com", "breitling.com", "jaeger-lecoultre.com", "vacheron-constantin.com",
    "hublot.com", "tissotwatches.com", "longines.com", "chopard.com",
    "blancpain.com", "zenith-watches.com", "breguet.com", "panerai.com",
    "komaxgroup.com", "schindler.com", "staubli.com", "bystronic.com",
    "tornos.com", "starrag.com", "mikron.com", "rieter.com", "saurer.com",
    "bobst.com", "buhlergroup.com", "abb.ch", "abb.com", "escatec.com",
    "fptindustrial.com", "bruker.com", "schaltag.com", "tecan.com", "multivac.com",
)

# Marcadores nominais (boundary-safe) de instituições académicas, associações, banca, consultoras, relojoaria
CH_ACADEMIC_ENTITY_PATTERNS: Tuple[Tuple[str, str], ...] = (
    (r"\beth\s*z[uü]rich\b|\bethz\b|\beth\s+domain\b|\beth\s+rat\b", "dominio_eth"),
    (r"\bepfl\b|[eé]cole\s+polytechnique\s+f[eé]d[eé]rale", "dominio_eth_epfl"),
    (r"\bempa\b|eidgen[oö]ssische\s+materialpr[uü]fungs", "dominio_eth_empa"),
    (r"\bpsi\b|paul\s+scherrer\s+institut", "dominio_eth_psi"),
    (r"\beawag\b", "dominio_eth_eawag"),
    (r"\bwsl\b|eidg\.?\s*forschungsanstalt\s+f[uü]r\s+wald", "dominio_eth_wsl"),
    (r"\bzhaw\b|z[uü]rcher\s+hochschule\s+f[uü]r\s+angewandte", "uas_zhaw"),
    (r"\bfhnw\b|fachhochschule\s+nordwestschweiz", "uas_fhnw"),
    (r"\bhes[\-\s]?so\b|haute\s+[eé]cole\s+sp[eé]cialis[eé]e", "uas_hes_so"),
    (r"\bbfh\b|berner\s+fachhochschule", "uas_bfh"),
    (r"\bhslu\b|hochschule\s+luzern", "uas_hslu"),
    (r"\bsupsi\b|scuola\s+universitaria\s+professionale", "uas_supsi"),
    (r"\busi\b|universit[aà]\s+della\s+svizzera\s+italiana", "universidade_usi"),
    (r"\bfachhochschule\b|\bhochschule\b|\bhaute\s+[eé]cole\b|\bheig[\-\s]?vd\b|\bhe[\-\s]?arc\b|\bostschweizer\s+fachhochschule\b|\bfhgr\b|\bffhs\b", "uas_fachhochschule"),
    (r"\buniversit[aä]t\b|\buniversit[eé]\b|\buniversit[aà]\b|\buniversity\s+of\b|\buzh\b|\bunige\b|\bunil\b|\bunibe\b|\bunibas\b|\bunifr\b|\bunine\b", "universidade_ch"),
    (r"\bcsem\b|\bcern\b|\bidiap\b|\bagroscope\b|adolphe\s+merkle\s+institute|forschungsinstitut|research\s+institute", "instituto_investigacao_ch"),
)

CH_UI_LINK_NOISE_PATTERNS: Tuple[Tuple[str, str], ...] = (
    (
        r"^(?:mehr\s+dazu|website\s+besuchen|mitgliederbereich|auditbericht|newsletter|map|read\s+more|learn\s+more|impressum|datenschutz|member\s+area|login)$",
        "ui_cta_ou_menu_html",
    ),
    (
        r"^(?:rapport\s+annuel|annual\s+report|jahresbericht)(?:\s+\d{4})?$|\blogo$|\.(?:ch|com|de)$",
        "relatorio_ou_dominio_html",
    ),
    (
        r"\b(?:en\s+liquidation|in\s+liquidation|in\s+liquidazione)\b|\b(?:yousty|tech2know|kunststoffxtra|packaktuell|plasticker|e-learning-kurse)\b",
        "liquidacao_ou_portal_media_ch",
    ),
)

CH_ASSOCIATION_CLUSTER_PATTERNS: Tuple[Tuple[str, str], ...] = (
    (r"\bkunststoff\.swiss\b", "associacao_ch_kunststoff"),
    (r"swiss\s+polymers?\s+cluster", "cluster_ch_polymers"),
    (r"\bsvi\b|swiss\s+packaging\s+institute|schweizerisches\s+verpackungsinstitut", "associacao_ch_svi"),
    (r"\bscienceindustries\b", "associacao_ch_scienceindustries"),
    (r"\bskw\b|schweizerischer\s+kosmetik.*waschmittelverband", "associacao_ch_skw"),
    (r"\bbioalps\b", "cluster_ch_bioalps"),
    (r"swiss\s+textiles|textilverband\s+schweiz", "associacao_ch_textiles"),
    (r"swiss\s+food\s+research", "cluster_ch_food_research"),
    (r"cluster\s+food\s*(?:&|and)\s*nutrition", "cluster_ch_food_nutrition"),
    (r"\b[oö]bu\b|swiss\s+circular", "associacao_ch_oebu_circular"),
    (r"\bswissmem\b", "associacao_ch_swissmem"),
    (r"\beit\s+food\b|\bfoundation\b|\bfoodlex\b|world\s+health\s+organization|european\s+alliance\s+of\s+associations|konsumentenforum|swiss\s+recycle|armeeapotheke|etat\s+de\s+fribourg|region\s+capitale\s+suisse", "fundacao_ou_org_publica_ch"),
    (r"switzerland\s+global\s+enterprise|\bs-ge\b|\bswissnex\b|\beuresearch\b|pro\s+helvetia|presence\s+switzerland|swiss\s+tourism", "agencia_promocao_publica_ch"),
    (r"\beconomiesuisse\b|\binnosuisse\b|\bsnf\b|\bsnsf\b|\bbafu\b|\bseco\b", "agencia_ou_associacao_ch"),
    (r"\bhandelskammer\b|chambre\s+de\s+commerce|camera\s+di\s+commercio|\bchamber\s+of\s+commerce\b|gesellschaft\s+f[uü]r\s+(?:aligner|orthodont)", "camara_comercio_ch"),
    (r"\bverband\b|\bverein\b|\bgenossenschaft\s+f[uü]r\s+f[oö]rderung\b|\bstiftung\b|\bfondation\b|\bfederation\b|\bassociation\b|\bcluster\b", "associacao_ou_cluster_ch"),
)

CH_BANKING_INSURANCE_PATTERNS: Tuple[Tuple[str, str], ...] = (
    (r"\bubs\b|credit\s+suisse|julius\s+b[aä]r|julius\s+baer|\bpictet\b|lombard\s+odier|\bvontobel\b|\braiffeisen\b|\bpostfinance\b|z[uü]rcher\s+kantonalbank|\bzkb\b|\bbcv\b|migros\s+bank|\bswissquote\b|partners\s+group", "banca_ch"),
    (r"zurich\s+insurance|swiss\s+re\b|swiss\s+life|helvetia\s+(?:versicherung(?:en)?|insurance|assurance(?:s)?|holding|gruppe|group|schweiz|suisse)|\bbal[oô]ise\b|\baxa\s+(?:schweiz|winterthur|suisse)\b|die\s+mobiliar|la\s+mobili[eè]re|allianz\s+suisse|vaudoise\s+assurances|\bsuva\b|\bhelsana\b", "seguros_ch"),
    (r"\b(?:kantonal)?bank\b|\bbanque\b|\bbanca\b|\bversicherung(?:en)?\b|\bassurance(?:s)?\b|\bassicurazion[ei]\b|\binsurance\b|\breinsurance\b|asset\s+management|wealth\s+management|private\s+banking", "servicos_financeiros_ch"),
)

CH_CONSULTING_RECRUITING_PATTERNS: Tuple[Tuple[str, str], ...] = (
    (r"\bmckinsey\b|\bbcg\b|boston\s+consulting|\bbain\s*&|\bdeloitte\b|\bpwc\b|pricewaterhousecoopers|\bkpmg\b|\bey\b|ernst\s*&\s*young|\baccenture\b|\bcapgemini\b|\bbdo\b|\bbearingpoint\b|roland\s+berger", "consultora_ch"),
    (r"\bconsulting\b|\bconsultoria\b|unternehmensberatung|\bberatung\b|\btreuhand\b|anwaltskanzlei|rechtsanw[aä]lte|patentanw[aä]lte|\blaw\s+firm\b|\badvisory\b", "consultoria_juridica_ch"),
    (r"\badecco\b|\brandstad\b|\bhays\b|michael\s+page|\bmanpower\b|kelly\s+services|robert\s+half|\bcareerplus\b|\bcoople\b|\bflexsis\b|\bdasteam\b|universal[\-\s]job|job\s*impuls|\bwork24\b|opus\s+personal|elita\s+personal|\bnemensis\b|real\s+staffing|\bbrunel\b|\balten\b|\bakkodis\b|\bmodis\b|tempor[aä]r|personalberatung|stellenvermittlung|recruiting|recruitment\s+agency|human\s+resources", "recrutamento_ch"),
    (r"\bdksh\b|\bbrenntag\b|\bunivar\b|\bimcd\b|\bazelis\b|\bbiesterfeld\b", "distribuidor_quimico_puro"),
    (r"\bunispital\b|\bspital\b|\bklinik\b|\bh[oô]pital\b|\bchuv\b|centre\s+hospitalier|\bapotheke\b|\bpharmacie\b|sonic\s+suisse|\bunilabs\b|\bsynlab\b|medica\s+medizinische|etat\s+du\s+canton|milchproduzenten", "hospital_clinica_ou_org_ch"),
    (r"\babb\s+schweiz\b|\bescatec\b|motorenforschung|\bbruker\b|\bschaltag\b|\btecan\b|\bvwr\b|\bmultivac\b|\bnovartis\b|f\.\s*hoffmann[\-\s]la\s+roche|\bstraumann\b|\babbvie\b|\bmenarini\b|\bzoetis\b|\bvetoquinol\b|\bvirbac\b|viiv\s+healthcare|\bvantive\b|\bupsa\b|\bverfora\b|\bvifor\b|advanced\s+accelerator|iqone\s+healthcare|spirig\s+healthcare|has\s+healthcare|schwabe\s+pharma|keyser\s*&\s*mackay|mushroom\s+design\s+lab|vaccine\s+formulation\s+institute|eurofins|interlabor|medics\s+labor|stadtspital|biol\s+conseils|groupe\s+bader|gi\s+life\s+sciences|\bvont\s+ab\b|\bch\s*\[kr\]", "fora_escopo_pharma_eletronica_ou_lab"),
    (r"\b(?:textilreinigung|schneiderei|malerarbeiten|sanit[äa]r[\-\s]?service|autofolien|folienbox|folienservice|folienwerkstatt|folienxperte|geschenk[\-\s]?verpackungen|gift\s+selection|grooming\s+expert|afro\s+shop|werbeartikel|terroir\s+transport|controlling\b|fachberatung|kosmetikatelier|pflegekosmetik|kosmetikfachschule|nagelstudio|kosmetikstudio|kosmetiksalon)\b|media[\-\s]office|agence\s+mint", "servico_local_salao_ou_agencia_ch"),
    (r"\b(?:trading\s+(?:ag|gmbh|s[àa]rl)|handel\s+ag|z\s*&\s*s\s+handel|export\s+ag)\b|papier\s*\+\s*karton\s+agentur", "comercio_trading_puro_ch"),
    (r"\bsqts\b|\bswiss\s+pac\b|\bami\.swiss\b|\bd[aä]twiler\s+design\b", "associacao_lab_ou_agencia_ch"),
)

CH_WATCHMAKING_PATTERNS: Tuple[Tuple[str, str], ...] = (
    (r"\brolex\b|patek\s+philippe|audemars\s+piguet|\bomega\s+(?:sa|ag|watch)|\bswatch\b|\brichemont\b|tag\s+heuer|\biwc\b|\bbreitling\b|jaeger[\-\s]lecoultre|vacheron\s+constantin|\bhublot\b|\btissot\b|\blongines\b|\bchopard\b|\bblancpain\b|zenith\s+watch|\bbreguet\b|\bpanerai\b", "relojoaria_ch"),
    (r"\bhorlogerie\b|\buhrenfabrik\b|\buhrenmanufaktur\b|\bmontres\b|\bwatchmaking\b|\bwatches\s+(?:sa|ag|ltd)\b|\buhren\s+(?:ag|gmbh)\b|\btimepieces\b|composants\s+horlogers|\bebauches\b", "relojoaria_pura_ch"),
    (r"\bmanor\s+ag\b", "retalho_nao_industrial_ch"),
)

CH_PURE_MACHINERY_MARKERS = (
    "maschinenfabrik", "maschinenbau", "werkzeugmaschinen", "machine tools",
    "cnc-fertigung", "cnc machining", "feinmechanik", "prazisionsmechanik",
    "apparatebau", "anlagenbau", "packaging machinery", "textile machinery",
    "injection molding machine", "komax", "schindler", "staubli", "bystronic",
    "tornos", "starrag", "mikron", "rieter", "saurer", "bobst", "buhler",
    "elevator", "escalator", "robotics assembly", "industrial automation",
)

CH_CHEMISTRY_MATERIALS_RESCUE_MARKERS = (
    "polymer", "polimer", "plastic", "kunststoff", "resin", "harz", "coating",
    "beschichtung", "revestimento", "paint", "farbe", "lacquer", "lack", "ink",
    "adhesive", "klebstoff", "sealant", "dichtstoff", "formulation", "formulierung",
    "surfactant", "tensid", "detergent", "cosmetic", "kosmetik", "biopolymer",
    "biocomposite", "composite", "verbundwerkstoff", "barrier", "barriere",
    "packaging film", "verpackungsfolie", "monomaterial", "pfas", "elastomer",
    "rubber", "kautschuk", "cellulose", "zellulose", "paperboard", "karton",
    "textile finishing", "textilveredlung", "membrane", "dyes", "pigment",
    "additive", "masterbatch", "recycled pet", "rpet", "pcr", "specialty chemical",
    "spezialchemie", "bio-based", "biobased", "food packaging", "whey",
)


def normalize_ch_uid(raw_uid: str) -> str:
    """Normaliza UID suíço para o formato canónico `CHE-XXX.XXX.XXX`; rejeita placeholders óbvios."""
    raw = str(raw_uid or "").strip()
    if not raw:
        return ""
    m = CH_UID_REGEX.search(raw)
    if not m:
        return ""
    digits = f"{m.group(1)}{m.group(2)}{m.group(3)}"
    if len(set(digits)) == 1:  # rejeitar CHE-000.000.000, CHE-111.111.111, etc.
        return ""
    return f"CHE-{m.group(1)}.{m.group(2)}.{m.group(3)}"


def is_allowed_noga_2008(noga_code: str) -> bool:
    """Valida se o código NOGA 2008 pertence às divisões industriais permitidas (`10, 11, 13, 15, 16, 17, 20, 22, 29`)."""
    digits = re.sub(r"\D", "", str(noga_code or ""))
    if len(digits) < 2:
        return False
    return digits[:2] in ALLOWED_NOGA_2008_DIVISIONS


def infer_noga_2008_from_text(activity_text: str, company_name: str = "") -> Optional[str]:
    """Infere um código NOGA 2008 permitido a partir de texto técnico/industrial (retorna None se fora do escopo)."""
    low = _strip_accents(f"{company_name} {activity_text}").lower()
    if any(k in low for k in ("automotive", "automobil", "fahrzeug", "mobility composite", "bcomp", "autoneum", "elv")):
        return "2932"
    if any(k in low for k in ("cosmetic", "kosmetik", "skw", "personal care", "shampoo", "detergent", "waschmittel", "surfactant", "tensid", "fragrance")):
        return "2042"
    if any(k in low for k in ("paint", "farbe", "lacquer", "lack", "coating", "beschichtung", "ink", "resin", "adhesive", "klebstoff", "sealant", "specialty chemical", "spezialchemie", "chemie", "pigment", "dye")):
        return "2030"
    if any(k in low for k in ("paper", "papier", "cardboard", "karton", "corrugated", "cellulose", "zellulose", "pulp", "aseptic carton")):
        return "1721"
    if any(k in low for k in ("plastic", "kunststoff", "polymer", "polimer", "packaging", "verpackung", "emballage", "film", "pouch", "tube", "elastomer", "rubber", "foam", "composite", "thermoplastic", "masterbatch", "rpet", "pcr")):
        return "2222"
    if any(k in low for k in ("textile", "textil", "fabric", "gewebe", "yarn", "fiber", "fibre", "membrane", "technical textile")):
        return "1396"
    if any(k in low for k in ("footwear", "shoe", "schuh", "sole", "leather", "leder")):
        return "1520"
    if any(k in low for k in ("wood panel", "holzwerkstoff", "cork", "kork", "lignocellulos", "timber composite")):
        return "1621"
    if any(k in low for k in ("beverage", "getrank", "drink", "whey drink", "brewery", "brauerei")):
        return "1107"
    if any(k in low for k in ("food", "lebensmittel", "dairy", "milch", "molkerei", "chocolate", "cocoa", "agro", "nutrition", "fruit processing", "whey")):
        return "1089"
    return None


def map_noga_to_science351_sector(
    noga_code: str,
    activity_text: str = "",
    company_name: str = "",
) -> Tuple[bool, str, str, str]:
    """
    Porta de Admissão NOGA 2008:
    - Aceita exclusivamente divisões `10, 11, 13, 15, 16, 17, 20, 22, 29`.
    - Mapeia para o Setor Canónico Science 351 + Diretiva UE/CH (`PPWR`, `REACH`, `ESPR`, `ELV`) + Desafio técnico.
    Retorna: `(allowed, sector, primary_directive, technical_challenge)`.
    """
    digits = re.sub(r"\D", "", str(noga_code or ""))
    if not digits:
        inferred = infer_noga_2008_from_text(activity_text, company_name)
        if not inferred:
            return False, "", "", "Sem código NOGA 2008 permitido nem aderência técnica aos setores-alvo."
        digits = inferred

    code2 = digits[:2]
    code4 = digits[:4]
    if code2 not in ALLOWED_NOGA_2008_DIVISIONS:
        return False, "", "", f"Código NOGA 2008 fora do escopo industrial Science 351 ({digits})."

    low = _strip_accents(f"{company_name} {activity_text}").lower()
    if code2 in ("10", "11"):
        return (
            True,
            "Agroindústria & Subprodutos",
            "PPWR / REACH",
            "Valorização de subprodutos agroalimentares e embalagens circulares recicláveis para exportação UE (PPWR)",
        )
    if code2 == "13":
        return (
            True,
            "Têxteis Funcionais",
            "ESPR / REACH",
            "Revestimentos têxteis funcionais e membranas livres de PFAS e solventes (ESPR / REACH)",
        )
    if code2 == "15":
        return (
            True,
            "Calçado & Borrachas Técnicas",
            "ESPR / REACH",
            "Polímeros circulares, espumas elastoméricas bio-based e adesivos sem solventes/COVs (ESPR / REACH)",
        )
    if code2 == "16":
        return (
            True,
            "Vidro, Metais & Cortiça",
            "ESPR / PPWR",
            "Compósitos lenhocelulósicos/madeira e sistemas adesivos/revestimentos sem formaldeído nem COVs (ESPR / PPWR)",
        )
    if code2 == "17":
        return (
            True,
            "Papel & Cartão",
            "PPWR / REACH",
            "Barreiras celulósicas PFAS-free, repolpáveis e cartão funcional reciclável para exportação UE (PPWR)",
        )
    if code2 == "20":
        if code4 in ("2041", "2042") or any(
            k in low for k in ("cosmet", "kosmetik", "skw", "detergent", "waschmittel", "tensio", "surfactant", "shampoo", "personal care")
        ):
            return (
                True,
                "Cosmética & Tensioativos",
                "REACH / ESPR",
                "Substituição de microplásticos e silicones D4-D6 por tensioativos e emulsões biodegradáveis (REACH / ESPR)",
            )
        return (
            True,
            "Tintas, Resinas & Químicos",
            "REACH / ESPR",
            "Formulação de resinas, revestimentos, adesivos e especialidades químicas sem SVHC nem PFAS (REACH / ESPR)",
        )
    if code2 == "22":
        return (
            True,
            "Embalagens & Plásticos",
            "PPWR / REACH",
            "Compatibilização de reciclado pós-consumo (PCR) e embalagens poliméricas monomaterial recicláveis (PPWR / REACH)",
        )
    if code2 == "29":
        return (
            True,
            "Automóvel & Compósitos",
            "ELV / REACH",
            "Compósitos estruturais leves, polímeros reciclados e revestimentos automóvel sem SVHC (ELV / REACH)",
        )
    return False, "", "", f"Código NOGA 2008 não suportado ({digits})."


def is_ch_blacklisted_entity(
    company_name: str,
    website: str = "",
    activity_text: str = "",
) -> Tuple[bool, str]:
    """
    Blacklist Institucional e Setorial Rígida para a Suíça (CH):
    Bloqueia SEMPRE:
    - Domínio ETH (ETH Zürich/Zurich, EPFL, Empa, PSI, Paul Scherrer, Eawag, WSL)
    - Escolas Superiores Aplicadas & Universidades (ZHAW, FHNW, HES-SO, BFH, HSLU, SUPSI, USI, universidades)
    - Associações, Clústeres, Câmaras e Agências Públicas
    - Consultoras, Auditoria, Advocacia, RH/Recrutamento e Distribuidores químicos puros
    - Banca, Seguros e Serviços Financeiros (UBS, Credit Suisse, Zurich Insurance, Swiss Re, etc.)
    - Relojoaria pura e Maquinaria pura sem formulação química/polímeros/materiais/revestimentos.
    """
    cname = (company_name or "").strip()
    norm_name = _strip_accents(cname).lower()
    dom = _extract_domain(website or "")
    root_dom = normalize_root_domain(website or "") if dom else ""
    act_norm = _strip_accents(activity_text or "").lower()

    if not norm_name or len(norm_name) <= 2:
        return True, "nome_invalido_ou_curto"

    for pattern, reason in CH_UI_LINK_NOISE_PATTERNS:
        if re.search(pattern, norm_name, re.IGNORECASE):
            return True, f"ruido_html_ui_ch:{reason}"

    # 1. Verificação de domínio na blacklist CH & domínios de terceiros proibidos
    for check_dom in (dom, root_dom):
        if not check_dom:
            continue
        if check_dom.endswith((".edu", ".edu.ch", ".gov", ".gov.ch", ".mil", ".int")):
            return True, f"tld_institucional_ch:{check_dom}"
        for bad in CH_BLACKLIST_DOMAINS:
            if check_dom == bad or check_dom.endswith("." + bad):
                return True, f"dominio_blacklist_ch:{bad}"
        for bad in CH_FORBIDDEN_THIRD_PARTY_DOMAINS:
            if check_dom == bad or check_dom.endswith("." + bad):
                return True, f"dominio_diretorio_terceiros_ch:{bad}"

    # 2. Verificação no nome + domínio (NÃO na activity_text para não punir fabricantes que citam parceiros académicos/clústeres)
    identity_blob = f"{norm_name} {dom}".strip()

    for pattern, reason in CH_ACADEMIC_ENTITY_PATTERNS:
        if re.search(pattern, identity_blob, re.IGNORECASE):
            return True, f"academia_ou_eth_domain:{reason}"

    for pattern, reason in CH_ASSOCIATION_CLUSTER_PATTERNS:
        if re.search(pattern, identity_blob, re.IGNORECASE):
            return True, f"associacao_ou_cluster_ch:{reason}"

    for pattern, reason in CH_BANKING_INSURANCE_PATTERNS:
        if re.search(pattern, identity_blob, re.IGNORECASE):
            return True, f"banca_ou_seguros_ch:{reason}"

    for pattern, reason in CH_CONSULTING_RECRUITING_PATTERNS:
        if re.search(pattern, identity_blob, re.IGNORECASE):
            return True, f"consultora_rh_ou_distribuidor:{reason}"

    for pattern, reason in CH_WATCHMAKING_PATTERNS:
        if re.search(pattern, identity_blob, re.IGNORECASE):
            return True, f"relojoaria_pura_ch:{reason}"

    # 3. Relojoaria pura ou maquinaria pura na descrição de atividade sem formulação química/materiais
    combined_act = f"{norm_name} {act_norm}"
    has_chem_materials = any(m in combined_act for m in CH_CHEMISTRY_MATERIALS_RESCUE_MARKERS)

    if any(w in act_norm for w in ("watchmaking", "horlogerie", "uhrenmanufaktur", "mechanical watches", "luxury watches")) and not has_chem_materials:
        return True, "relojoaria_sem_formulacao_quimica"

    if any(m in combined_act for m in CH_PURE_MACHINERY_MARKERS) and not has_chem_materials:
        return True, "maquinaria_pura_sem_materiais_ou_quimica"

    # 4. Verificação transversal da Porta de Admissão Industrial (`quality_gates.py`)
    admitted, adm_reason, _sug = evaluate_industrial_admission(
        company_name=cname,
        website=website,
        activity_text=activity_text,
        country="CH",
        allow_strip_third_party_url=not bool(dom),
    )
    if not admitted:
        return True, f"quality_gate_rejeitado:{adm_reason}"

    return False, ""


def has_valid_ch_identity_marker(
    company_name: str,
    website: str = "",
    *,
    uid: str = "",
    city: str = "",
    canton: str = "",
    text: str = "",
    zefix_verified: bool = False,
) -> Tuple[bool, List[str]]:
    """
    Valida a presença obrigatória de pelo menos um marcador suíço autêntico:
    - UID suíço (`CHE-xxx.xxx.xxx`)
    - Código postal suíço de 4 dígitos (`1000–9999`, com prefixo `CH-` ou contexto de localidade/cantão CH)
    - Telefone suíço `+41` / `0041`
    - Cantão ou cidade/sede suíça confirmada
    - Domínio corporativo `.ch`
    - Sede confirmada via Zefix.
    """
    markers: List[str] = []
    dom = _extract_domain(website or "")
    combo_raw = f"{company_name} {uid} {city} {canton} {text}"
    combo_norm = _strip_accents(combo_raw).lower()

    norm_uid = normalize_ch_uid(uid) or normalize_ch_uid(text)
    if norm_uid:
        markers.append(f"uid:{norm_uid}")

    if dom.endswith(".ch"):
        markers.append("tld:.ch")

    if zefix_verified:
        markers.append("zefix_verified")

    if CH_PHONE_RE.search(combo_raw):
        markers.append("phone:+41")

    # Cantão explícito (sigla de 2 letras no campo canton ou entre parênteses/vírgula no texto)
    c_code = (canton or "").strip().upper()
    if c_code in CH_CANTON_CODES:
        markers.append(f"canton:{c_code}")
    else:
        for cc in CH_CANTON_CODES:
            if re.search(rf"(?:[\(\,\-\s]){cc}(?:[\)\,\s]|$)", f" {city} {text} "):
                # Evitar falsos positivos de "AG" como forma jurídica Aktiengesellschaft ou "AR"/"GE"
                if cc == "AG" and re.search(r"\bAG\b", company_name or "") and not re.search(r"(?:kanton|canton|aargau|\(\s*AG\s*\))", combo_raw, re.I):
                    continue
                if cc in ("ZH", "BE", "LU", "ZG", "BS", "BL", "SH", "SG", "GR", "TG", "TI", "VD", "VS", "NE", "GE", "JU", "SO", "SZ", "UR", "OW", "NW", "GL"):
                    if re.search(rf"(?:\(\s*{cc}\s*\)|,\s*{cc}\b|\bKanton\s+{cc}\b|\bCanton\s+{cc}\b)", f"{city} {text}"):
                        markers.append(f"canton:{cc}")
                        break

    # Nome de cantão / cidade suíça
    has_ch_geo = False
    for geo in CH_CANTONS_FULL:
        if re.search(rf"(?<![a-z]){re.escape(geo)}(?![a-z])", combo_norm):
            has_ch_geo = True
            markers.append(f"geo:{geo}")
            break

    # Código postal suíço de 4 dígitos (1000–9999):
    # Aceita "CH-8005" diretamente ou 4 dígitos (1000-9999, excluindo anos 1900-2099 se isolados) acompanhados de geo CH / PLZ / NPA / ZIP
    m_pref = CH_POSTAL_CODE_PREFIXED_RE.search(combo_raw)
    if m_pref:
        markers.append(f"postal:CH-{m_pref.group(1)}")
    else:
        for m_cp in re.finditer(r"\b([1-9]\d{3})\b", combo_raw):
            val = int(m_cp.group(1))
            if not (1000 <= val <= 9999):
                continue
            window = combo_norm[max(0, m_cp.start() - 20): min(len(combo_norm), m_cp.end() + 28)]
            is_likely_year = 1950 <= val <= 2039 and not any(k in window for k in ("plz", "npa", "zip", "ch-", "zurich", "basel", "bern", "genf", "geneve", "lausanne", "lugano", "winterthur", "zug", "luzern", "aargau", "st. gallen", "thurgau"))
            if is_likely_year:
                continue
            if has_ch_geo or any(k in window for k in ("plz", "npa", "ch ", "switzerland", "schweiz", "suisse")):
                markers.append(f"postal:{val}")
                break

    return bool(markers), markers


def validate_ch_company_identity(
    company_name: str,
    website: str,
    *,
    noga_code: str = "",
    uid: str = "",
    city: str = "",
    canton: str = "",
    activity_text: str = "",
    zefix_verified: bool = False,
    allow_missing_website_if_zefix: bool = False,
) -> Tuple[bool, str, Dict[str, Any]]:
    """
    Porta completa de admissão CH:
    1. Domínio corporativo próprio obrigatório (nunca redes sociais, portais de emprego ou diretórios);
       ou, quando `allow_missing_website_if_zefix=True`, registo Zefix confirmado com UID válido (`CHE-xxx.xxx.xxx`);
    2. Blacklist institucional/setorial rígida CH;
    3. Porta NOGA 2008 (`10, 11, 13, 15, 16, 17, 20, 22, 29`);
    4. Identidade suíça obrigatória (UID, CP 4 dígitos 1000–9999, +41, cantão/geo CH, `.ch` ou Zefix).
    """
    raw_web = (website or "").strip()
    dom = _extract_domain(raw_web) if raw_web else ""
    if raw_web:
        if not dom or not _is_clean_corporate_domain(dom) or is_third_party_website(raw_web):
            return False, "dominio_corporativo_invalido_ou_terceiros", {}
    else:
        if not (allow_missing_website_if_zefix and zefix_verified and normalize_ch_uid(uid)):
            return False, "dominio_corporativo_invalido_ou_terceiros", {}

    blocked, block_reason = is_ch_blacklisted_entity(company_name, website, activity_text)
    if blocked:
        return False, block_reason, {}

    noga_ok, sector, directive, challenge = map_noga_to_science351_sector(noga_code, activity_text, company_name)
    if not noga_ok:
        return False, f"noga_nao_permitido:{noga_code or 'desconhecido'}", {}

    has_ch, ch_markers = has_valid_ch_identity_marker(
        company_name,
        website,
        uid=uid,
        city=city,
        canton=canton,
        text=activity_text,
        zefix_verified=zefix_verified,
    )
    if not has_ch:
        return False, "sem_marcador_identidade_suica", {}

    norm_uid = normalize_ch_uid(uid) or normalize_ch_uid(activity_text)
    return True, "", {
        "domain": dom,
        "root_domain": normalize_root_domain(website),
        "uid": norm_uid,
        "sector": sector,
        "primary_directive": directive,
        "technical_challenge": challenge,
        "ch_markers": ch_markers,
    }


# =============================================================================
# VALIDAÇÃO DE VAGAS TÉCNICAS I&D NA SUÍÇA (reutilizando `is_valid_technical_rd_vacancy`)
# =============================================================================
_CH_VACANCY_EXTRA_REJECTS = (
    "sales manager", "account manager", "business development", "verkaufsberater",
    "aussendienst", "hr business partner", "human resources", "recruiter",
    "talent acquisition", "buchhalter", "accountant", "finance manager",
    "software engineer", "software developer", "full stack", "frontend", "backend",
    "devops", "cloud architect", "it support", "cybersecurity", "sap consultant",
    "maintenance technician", "instandhaltung", "anlagenfuhrer", "anlagenführer",
    "produktionsmitarbeiter", "production operator", "lagerist", "warehouse",
    "chauffeur", "driver", "uhrmacher", "horloger", "watchmaker", "bankberater",
    "client advisor", "underwriter", "versicherungsberater", "rechtsanwalt",
    "marketing manager", "marketing communications", "social media", "receptionist",
    "assistant administratif", "praktikum marketing", "lehrstelle kaufmann",
    "vertriebsmitarbeiter", "lernender", "lehrstelle", "gestionnaire rh",
    "facility services", "vorarbeiter", "linienführer", "linienfuhrer", "linienleiter",
    "montage & verpackung", "warenausgang", "warenkontrolle",
    "maschinenführer", "maschinenfuhrer", "anlageführer", "anlagefuhrer",
    "flachdach", "steildach", "aussendienstmitarbeiter", "sachbearbeiter",
    "kundenberater", "klinische chemie", "biomedizinische", "phd position",
    "postdoctoral", "tenure track", "technical intern", "assistant ",
    "logistiker", "servicetechniker", "service-techniker", "area service",
    "maschinenmonteur", "auszubildende", "berufsausbildung", "apprenti",
    "betriebselektriker", "betriebsmechaniker", "einkäufer", "einkaufer",
    "controller ", "beschaffung", "produktionsplanung", "supporter",
    "automatiker", "einrichter", "kunststoffpraktiker", "einrichtung",
    "collaborateur/trice vente", "emballage cadeaux", "table d'emballage", "boulangerie",
)

_CH_VACANCY_EN_DE_FR_TO_CANONICAL: Tuple[Tuple[str, str], ...] = (
    ("formulation", "r&d formulação"),
    ("formulierung", "r&d formulação"),
    ("polymer", "polímeros"),
    ("kunststoff", "polímeros"),
    ("polymere", "polímeros"),
    ("packaging", "packaging sustentável"),
    ("verpackung", "packaging sustentável"),
    ("emballage", "packaging sustentável"),
    ("materials scientist", "engenharia de materiais"),
    ("materials engineer", "engenharia de materiais"),
    ("materialwissenschaft", "engenharia de materiais"),
    ("werkstoff", "engenharia de materiais"),
    ("matériaux", "engenharia de materiais"),
    ("materiaux", "engenharia de materiais"),
    ("forschung & entwicklung", "r&d"),
    ("forschung und entwicklung", "r&d"),
    ("recherche et développement", "r&d"),
    ("recherche et developpement", "r&d"),
    ("chemiker", "engenheiro químico"),
    ("chemist", "engenheiro químico"),
    ("chimiste", "engenheiro químico"),
    ("coating", "r&d formulação"),
    ("beschichtung", "r&d formulação"),
    ("adhesive", "r&d formulação"),
    ("klebstoff", "r&d formulação"),
    ("biopolymer", "biopolímeros"),
    ("composite", "biocompósitos"),
    ("regulatory affairs", "regulatory affairs"),
    ("reach", "reach"),
    ("ppwr", "ppwr"),
    ("laborleiter", "laboratório"),
    ("lab manager", "laboratório"),
    ("laboratory", "laboratório"),
    ("laboratoire", "laboratório"),
)


def is_valid_ch_technical_rd_vacancy(title: str, excerpt: str = "") -> Tuple[bool, str]:
    """
    Filtra vagas técnicas I&D na Suíça (EN / DE / FR) reutilizando `is_valid_technical_rd_vacancy`
    de `problem_detector.py`. Rejeita perfis operacionais, vendas, IT, RH, manutenção e relojoaria.
    """
    comb = f"{title or ''} {excerpt or ''}".strip()
    low = comb.lower()
    if not low:
        return False, "Vaga vazia."
    if any(rej in low for rej in _CH_VACANCY_EXTRA_REJECTS):
        return False, "Vaga operacional, comercial, IT, RH, financeira ou de relojoaria fora do escopo I&D."

    ok_direct, reason_direct = is_valid_technical_rd_vacancy(title, excerpt)
    if ok_direct:
        return True, ""

    # Se falhou na lista de rejeição PT/ES do problem_detector, manter rejeição estrita
    if "manutenção" in reason_direct or "produção corrente" in reason_direct:
        return False, reason_direct

    # Mapear equivalentes EN/DE/FR de R&D / Formulation / Polymer / Packaging / Materials / REACH
    canonical_tokens: List[str] = []
    for kw, mapped in _CH_VACANCY_EN_DE_FR_TO_CANONICAL:
        if kw in low:
            canonical_tokens.append(mapped)

    if not canonical_tokens:
        return False, reason_direct

    augmented_excerpt = f"{excerpt or ''} ({' '.join(canonical_tokens)})"
    return is_valid_technical_rd_vacancy(title, augmented_excerpt)


# =============================================================================
# 1a) CONECTORES DIRETOS: ZEFIX, CORDIS CH, EPO OPS CH, ARAMIS CH, SWISSREG (IPI)
# =============================================================================
def _extract_canton_from_zefix_entry(entry: Dict[str, Any]) -> str:
    """Extrai o cantão suíço (2 letras) de `canton`, `cantonalExcerptWeb` ou `chidFormatted`."""
    c = str(entry.get("canton") or "").strip().upper()
    if c in CH_CANTON_CODES:
        return c
    url_ex = str(entry.get("cantonalExcerptWeb") or "").lower()
    m_url = re.search(r"https?://([a-z]{2})\.chregister\.ch", url_ex)
    if m_url and m_url.group(1).upper() in CH_CANTON_CODES:
        return m_url.group(1).upper()
    m_sub = re.search(r"/([a-z]{2})/", url_ex)
    if m_sub and m_sub.group(1).upper() in CH_CANTON_CODES:
        return m_sub.group(1).upper()
    return ""


def parse_zefix_response(payload: Any, target_name: str = "") -> Dict[str, Any]:
    """Parser puro para resposta JSON ou HTML do Zefix (extrai UID CHE-xxx.xxx.xxx, cantão, sede, ehraid e nome legal)."""
    target_norm = _strip_accents(target_name or "").lower().strip()

    def _score_match(legal_name: str) -> float:
        ln = _strip_accents(legal_name or "").lower().strip()
        if not ln:
            return 0.0
        if target_norm and (ln == target_norm or target_norm in ln or ln in target_norm):
            return 1.0
        t_toks = set(re.findall(r"[a-z0-9]{3,}", target_norm))
        l_toks = set(re.findall(r"[a-z0-9]{3,}", ln))
        if not t_toks or not l_toks:
            return 0.2
        return len(t_toks & l_toks) / max(1, len(t_toks))

    entries: List[Dict[str, Any]] = []
    if isinstance(payload, list):
        entries = [e for e in payload if isinstance(e, dict)]
    elif isinstance(payload, dict):
        if isinstance(payload.get("list"), list):
            entries = [e for e in payload["list"] if isinstance(e, dict)]
        elif payload.get("uid") or payload.get("name"):
            entries = [payload]

    if entries:
        best: Optional[Dict[str, Any]] = None
        best_score = -1.0
        for e in entries:
            status_val = str(e.get("status") or "").upper()
            if status_val in ("CANCELLED", "BEING_CANCELLED", "DELETED", "GELOESCHT"):
                continue
            uid = normalize_ch_uid(str(e.get("uidFormatted") or e.get("uid") or ""))
            name = str(e.get("name") or e.get("legalName") or "").strip()
            sc = _score_match(name) + (0.2 if uid else 0.0)
            if sc > best_score:
                best_score = sc
                best = e
        if best:
            uid = normalize_ch_uid(str(best.get("uidFormatted") or best.get("uid") or ""))
            canton = _extract_canton_from_zefix_entry(best)
            seat = str(best.get("legalSeat") or best.get("seat") or best.get("municipality") or "").strip()
            addr = best.get("address") if isinstance(best.get("address"), dict) else {}
            zip_code = str(addr.get("swissZipCode") or "").strip()
            if zip_code and seat and zip_code not in seat:
                seat = f"{zip_code} {seat}"
            legal_form = ""
            lf = best.get("legalForm")
            if isinstance(lf, dict):
                legal_form = str(lf.get("shortName", {}).get("de") or lf.get("shortName", {}).get("en") or lf.get("name", {}).get("de") or "")
            elif isinstance(lf, str):
                legal_form = lf
            purpose = str(best.get("purpose") or "").strip()
            return {
                "verified": bool(uid or seat or canton),
                "uid": uid,
                "ehraid": best.get("ehraid"),
                "legal_name": str(best.get("name") or best.get("legalName") or target_name).strip(),
                "canton": canton if canton in CH_CANTON_CODES else "",
                "seat": seat,
                "purpose": purpose,
                "legal_form": legal_form.strip(),
                "status": "ok",
            }

    # Fallback HTML scraping do Zefix
    if isinstance(payload, str) and payload.strip():
        uid = normalize_ch_uid(payload)
        soup = BeautifulSoup(payload, "html.parser")
        txt = soup.get_text(" ", strip=True)
        if not uid:
            uid = normalize_ch_uid(txt)
        canton_found = ""
        for cc in CH_CANTON_CODES:
            if re.search(rf"\b(?:Canton|Kanton)\s+{cc}\b|\({cc}\)", txt):
                canton_found = cc
                break
        if uid:
            return {
                "verified": True,
                "uid": uid,
                "ehraid": None,
                "legal_name": target_name,
                "canton": canton_found,
                "seat": "",
                "purpose": "",
                "legal_form": "",
                "status": "ok_html",
            }

    return {"verified": False, "uid": "", "ehraid": None, "legal_name": target_name, "canton": "", "seat": "", "purpose": "", "legal_form": "", "status": "not_found"}


_CH_LEGAL_SUFFIX_RE = re.compile(
    r"\b(ag|gmbh|sa|s\.?a\.?|sarl|sàrl|ltd\.?|inc\.?|co\.?|kg|mbh|schweiz|suisse|switzerland|holding|group|gruppe)\b",
    re.IGNORECASE,
)


def resolve_ch_corporate_website(
    company_name: str,
    *,
    timeout: float = 2.5,
    db_path: Optional[str] = None,
) -> str:
    """Resolve website corporativo próprio suíço via lookup conhecido, cache SQL ou sondagem rápida .ch/.com."""
    known = _lookup_known_ch_domain(company_name)
    if known:
        return known
    clean_name = (company_name or "").strip()
    if not clean_name:
        return ""
    cache_key = f"ch_web::{_strip_accents(clean_name).lower()}"
    try:
        cached = get_cached("ch_web_resolve", cache_key, db_path=db_path)
        if isinstance(cached, str):
            return cached
    except Exception:
        pass

    base = _CH_LEGAL_SUFFIX_RE.sub("", _strip_accents(clean_name))
    base = re.sub(r"[^a-zA-Z0-9\s\-]", " ", base)
    toks = [t.lower() for t in base.split() if len(t) >= 2]
    slugs: List[str] = []
    if toks:
        s1 = re.sub(r"[^a-z0-9]", "", "".join(toks[:2]))
        s2 = re.sub(r"[^a-z0-9\-]", "", "-".join(toks[:2]))
        s0 = re.sub(r"[^a-z0-9]", "", toks[0])
        for s in (s1, s2, s0):
            if len(s) >= 4 and s not in slugs:
                slugs.append(s)

    resolved = ""
    for sl in slugs[:2]:
        for tld in (".ch", ".com"):
            cand = f"https://www.{sl}{tld}"
            try:
                r = requests.head(cand, headers=BROWSER_HEADERS, timeout=timeout, allow_redirects=True)
                if r.status_code < 400:
                    dom = _extract_domain(r.url or cand)
                    if dom and _is_clean_corporate_domain(dom) and not is_third_party_website(f"https://{dom}"):
                        blk, _ = is_ch_blacklisted_entity(clean_name, f"https://{dom}")
                        if not blk:
                            resolved = f"https://{dom}"
                            break
            except Exception:
                continue
        if resolved:
            break

    try:
        set_cached("ch_web_resolve", cache_key, resolved, db_path=db_path)
    except Exception:
        pass
    return resolved


def validate_company_via_zefix(
    company_name: str,
    uid: str = "",
    *,
    timeout: int = HTTP_TIMEOUT,
    db_path: Optional[str] = None,
    fetch_detail: bool = True,
) -> Dict[str, Any]:
    """
    Valida empresa suíça via Zefix Public Search REST API (`www.zefix.ch/ZefixREST/api/v1/firm/search.json`)
    + detalhe (`/firm/{ehraid}/withoutShabPub.json`) para UID `CHE-xxx.xxx.xxx`, cantão, sede e finalidade (`purpose`),
    com fallback HTML e cache em memória/SQL. Nunca levanta exceção em caso de indisponibilidade.
    """
    clean_name = (company_name or "").strip()
    norm_uid = normalize_ch_uid(uid)
    cache_key = f"zefix::{norm_uid or _strip_accents(clean_name).lower()}"
    if cache_key in _ZEFIX_MEM_CACHE:
        return dict(_ZEFIX_MEM_CACHE[cache_key])

    try:
        cached = get_cached("zefix_ch", cache_key, db_path=db_path)
        if isinstance(cached, dict) and cached.get("status") in ("ok", "ok_html", "not_found"):
            _ZEFIX_MEM_CACHE[cache_key] = cached
            return dict(cached)
    except Exception:
        pass

    eff_timeout = min(int(timeout or HTTP_TIMEOUT), HTTP_TIMEOUT)
    result: Dict[str, Any] = {
        "verified": False,
        "uid": norm_uid,
        "ehraid": None,
        "legal_name": clean_name,
        "canton": "",
        "seat": "",
        "purpose": "",
        "legal_form": "",
        "status": "unavailable",
    }

    # 1. Zefix Public Search REST API (`www.zefix.ch/ZefixREST/api/v1/firm/search.json`)
    try:
        payload_req: Dict[str, Any] = {"activeOnly": True, "maxEntries": 10}
        if norm_uid:
            payload_req["name"] = norm_uid.replace("CHE-", "").replace(".", "")
        else:
            # Zefix search.json lida melhor com nomes sem pontuações raras
            payload_req["name"] = clean_name[:80]
        r = requests.post(
            "https://www.zefix.ch/ZefixREST/api/v1/firm/search.json",
            headers={**JSON_HEADERS, "Content-Type": "application/json"},
            json=payload_req,
            timeout=eff_timeout,
        )
        if r.status_code == 200:
            parsed = parse_zefix_response(r.json(), target_name=clean_name)
            if parsed.get("verified") and fetch_detail and parsed.get("ehraid") and not parsed.get("purpose"):
                try:
                    rd = requests.get(
                        f"https://www.zefix.ch/ZefixREST/api/v1/firm/{parsed['ehraid']}/withoutShabPub.json",
                        headers=JSON_HEADERS,
                        timeout=eff_timeout,
                    )
                    if rd.status_code == 200:
                        det = parse_zefix_response(rd.json(), target_name=parsed.get("legal_name") or clean_name)
                        if det.get("verified"):
                            for k in ("uid", "canton", "seat", "purpose", "legal_form"):
                                if det.get(k) and not parsed.get(k):
                                    parsed[k] = det[k]
                except Exception:
                    pass
            if parsed.get("verified"):
                _ZEFIX_MEM_CACHE[cache_key] = parsed
                try:
                    set_cached("zefix_ch", cache_key, parsed, db_path=db_path)
                except Exception:
                    pass
                return parsed
            result = parsed
        elif r.status_code in (401, 403):
            result["status"] = "auth_required_fallback"
    except Exception:
        result["status"] = "timeout_or_error"

    # 2. Fallback REST antigo / HTML público Zefix (mantido para testes e contingência)
    if not result.get("verified") and clean_name:
        try:
            r_html = requests.get(
                "https://www.zefix.ch/en/search/entity/list",
                params={"name": clean_name},
                headers=BROWSER_HEADERS,
                timeout=eff_timeout,
            )
            if r_html.status_code == 200 and r_html.text:
                parsed_html = parse_zefix_response(r_html.text, target_name=clean_name)
                if parsed_html.get("verified"):
                    _ZEFIX_MEM_CACHE[cache_key] = parsed_html
                    try:
                        set_cached("zefix_ch", cache_key, parsed_html, db_path=db_path)
                    except Exception:
                        pass
                    return parsed_html
        except Exception:
            pass

    _ZEFIX_MEM_CACHE[cache_key] = result
    return result


# --- CORDIS UE (country=CH, activityType=PRC) ---
CORDIS_CH_TOPICS: List[Tuple[str, str]] = [
    ("polymer", "2222"),
    ("packaging", "2222"),
    ("coating", "2030"),
    ("bioplastic", "2222"),
    ("textile", "1396"),
    ("biocomposite", "2229"),
    ("cellulose", "1721"),
    ("cosmetic", "2042"),
    ("adhesive", "2052"),
    ("biopolymer", "2222"),
    ("recycling", "2222"),
    ("food packaging", "1089"),
]


def _xml_local_tag(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def parse_cordis_project_xml_ch_prcs(
    xml_text: str,
    *,
    proj_id: str = "",
    acronym: str = "",
    title: str = "",
    objective: str = "",
    default_noga: str = "2222",
) -> List[Dict[str, Any]]:
    """Parser puro de XML de projeto CORDIS UE: extrai exclusivamente parceiros privados suíços (`country=CH`, `activityType=PRC`)."""
    out: List[Dict[str, Any]] = []
    if not xml_text or "<" not in xml_text:
        return out
    try:
        root = ET.fromstring(xml_text)
    except Exception:
        return out

    for el in root.iter():
        if _xml_local_tag(el.tag) != "organization":
            continue
        fields: Dict[str, str] = {}
        is_prc = False
        for child in el:
            ctag = _xml_local_tag(child.tag)
            if ctag in ("legalName", "shortName", "vatNumber", "organizationUrl", "activityType"):
                fields[ctag] = (child.text or "").strip()
                if ctag == "activityType" and fields[ctag].upper() == "PRC":
                    is_prc = True
            elif ctag == "address":
                for ac in child:
                    atag = _xml_local_tag(ac.tag)
                    if atag in ("country", "city", "url", "postalCode"):
                        fields[atag] = (ac.text or "").strip()
        if not is_prc:
            for sub in el.iter():
                if _xml_local_tag(sub.tag) == "code" and (sub.text or "").strip().upper() == "PRC":
                    is_prc = True
                    break

        cc = fields.get("country", "").upper()
        lname = fields.get("legalName", "").strip()
        if cc != "CH" or not is_prc or not lname:
            continue

        web = fields.get("url") or fields.get("organizationUrl") or ""
        if web and not web.startswith("http"):
            web = f"https://{web}"
        uid = normalize_ch_uid(fields.get("vatNumber", ""))
        city = fields.get("city", "") or "Switzerland"
        postal = fields.get("postalCode", "")
        inferred_noga = infer_noga_2008_from_text(f"{title} {objective}", lname) or default_noga

        out.append({
            "company_name": lname,
            "website": web,
            "uid": uid,
            "city": f"{postal} {city}".strip() if postal else city,
            "canton": "",
            "noga": inferred_noga,
            "portal": "CORDIS UE (CH)",
            "signal_type": "CORDIS I&D",
            "source_name": "CORDIS UE (CH · activityType=PRC)",
            "signal_title": f"Consórcio CORDIS UE ({acronym or proj_id}) — {title[:110] or 'Projeto I&D Materiais'}",
            "signal_snippet": (
                f"Parceiro privado suíço (PRC) no projeto europeu CORDIS {acronym or proj_id}: "
                f"{(objective or title)[:260]}"
            ),
            "source_url": f"https://cordis.europa.eu/project/id/{proj_id}" if proj_id else "https://cordis.europa.eu/",
            "substrate": f"Materiais/formulação industrial em consórcio europeu ({acronym or proj_id})",
        })
    return out


def parse_cordis_project_html_ch_prcs(
    html_text: str,
    *,
    proj_id: str = "",
    acronym: str = "",
    title: str = "",
    objective: str = "",
    default_noga: str = "2222",
) -> List[Dict[str, Any]]:
    """Parser de página HTML de projeto CORDIS UE: isola parceiros privados suíços (`Switzerland` + não académicos)."""
    out: List[Dict[str, Any]] = []
    if not html_text or "Switzerland" not in html_text:
        return out
    soup = BeautifulSoup(html_text, "html.parser")
    seen: set[str] = set()

    for c_div in soup.select(".c-part-info__country"):
        if "switzerland" not in (c_div.get_text(" ", strip=True) or "").lower():
            continue
        card = c_div.find_parent(["div", "li", "article", "section"])
        for _ in range(3):
            if card and card.parent and len(card.get_text(" ", strip=True)) < 50:
                card = card.parent
        if not card:
            continue
        card_txt = re.sub(r"\s+", " ", card.get_text(" | ", strip=True))
        if len(card_txt) > 900:
            continue

        # Nome da organização costuma aparecer em heading, strong, ou texto imediatamente antes do país
        name_el = card.select_one("h3, h4, .c-part-info__title, .c-organization__title, strong")
        cname = name_el.get_text(" ", strip=True) if name_el else ""
        if not cname:
            parts = [p.strip() for p in card_txt.split("|") if p.strip() and p.strip().lower() not in ("coordinated by", "participants", "switzerland", "participant")]
            cname = parts[0] if parts else ""
        cname = re.sub(r"\s*\([^)]{0,12}\)\s*$", "", cname).strip(" ,;:-")
        cname = re.sub(r"\s+Switzerland$", "", cname, flags=re.IGNORECASE).strip(" ,;:-")
        if not cname or len(cname) < 3:
            continue
        if not _looks_like_swiss_corporate_applicant(cname):
            continue

        web = ""
        for a in card.find_all("a", href=True):
            href = str(a.get("href") or "").strip()
            if href.startswith("http") and "cordis.europa.eu" not in href and "europa.eu" not in href:
                dom = _extract_domain(href)
                if dom and _is_clean_corporate_domain(dom):
                    web = f"https://{dom}"
                    break
        if not web:
            web = _lookup_known_ch_domain(cname)

        blocked, _ = is_ch_blacklisted_entity(cname, web, f"{title} {objective}")
        if blocked:
            continue
        k = _strip_accents(cname).lower()
        if k in seen:
            continue
        seen.add(k)

        inferred_noga = infer_noga_2008_from_text(f"{title} {objective}", cname) or default_noga
        out.append({
            "company_name": cname,
            "website": web,
            "uid": normalize_ch_uid(card_txt),
            "city": "Switzerland",
            "canton": "",
            "noga": inferred_noga,
            "portal": "CORDIS UE (CH)",
            "signal_type": "CORDIS I&D",
            "source_name": "CORDIS UE (CH · activityType=PRC)",
            "signal_title": f"Consórcio CORDIS UE ({acronym or proj_id}) — {title[:110] or 'Projeto I&D Materiais'}",
            "signal_snippet": (
                f"Parceiro privado suíço (PRC) no projeto europeu CORDIS {acronym or proj_id}: "
                f"{(objective or title)[:260]}"
            ),
            "source_url": f"https://cordis.europa.eu/project/id/{proj_id}" if proj_id else "https://cordis.europa.eu/",
            "substrate": f"Materiais/formulação industrial em consórcio europeu ({acronym or proj_id})",
        })
    return out


def fetch_cordis_ch_prc_candidates(
    max_leads: Optional[int] = None,
    topics: Optional[Sequence[Tuple[str, str]]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Recolhe empresas privadas suíças (`country=CH`, `activityType=PRC`) paginando a API aberta CORDIS UE."""
    candidates: List[Dict[str, Any]] = []
    seen_keys: set[str] = set()
    seen_projs: Dict[str, Tuple[str, str, str, str]] = {}
    errors = 0
    topic_list = list(topics or CORDIS_CH_TOPICS)
    limit = int(max_leads) if max_leads and int(max_leads) > 0 else None

    for topic, default_noga in topic_list:
        for page_num in (1, 2):
            if limit and len(seen_projs) >= max(limit * 2, 30):
                break
            try:
                q = f"contenttype='project' AND 'Switzerland' AND '{topic}'"
                r = requests.get(
                    "https://cordis.europa.eu/search/en",
                    params={"q": q, "p": page_num, "num": 20, "format": "json"},
                    headers=JSON_HEADERS,
                    timeout=HTTP_TIMEOUT,
                )
                if r.status_code != 200:
                    errors += 1
                    break
                data = r.json()
                raw_hits = (
                    (data.get("content") or {}).get("hits")
                    or (data.get("hits") or {}).get("hit")
                    or []
                )
                if not raw_hits:
                    break
                for h in raw_hits:
                    if not isinstance(h, dict):
                        continue
                    proj = h.get("source") or h.get("project") or {}
                    pid = str(proj.get("id") or "").strip()
                    if not pid or pid in seen_projs:
                        continue
                    acronym = str(proj.get("acronym") or pid).strip()
                    title = str(proj.get("title") or "").strip()
                    objective = str(proj.get("teaser") or proj.get("objective") or "").strip()
                    seen_projs[pid] = (acronym, title, objective, default_noga)
                if len(raw_hits) < 20:
                    break
            except Exception:
                errors += 1
                break

    def _fetch_one_proj(pid: str, meta: Tuple[str, str, str, str]) -> List[Dict[str, Any]]:
        acronym, title, objective, dnoga = meta
        try:
            rh = requests.get(
                f"https://cordis.europa.eu/project/id/{pid}",
                headers=BROWSER_HEADERS,
                timeout=HTTP_TIMEOUT,
            )
            if rh.status_code == 200 and rh.text:
                parsed = parse_cordis_project_html_ch_prcs(
                    rh.text,
                    proj_id=pid,
                    acronym=acronym,
                    title=title,
                    objective=objective,
                    default_noga=dnoga,
                )
                if parsed:
                    return parsed
        except Exception:
            pass
        return []

    proj_items = list(seen_projs.items())
    if limit:
        proj_items = proj_items[: max(limit * 3, 25)]
    else:
        proj_items = proj_items[:120]

    with ThreadPoolExecutor(max_workers=10) as pool:
        futs = [pool.submit(_fetch_one_proj, pid, meta) for pid, meta in proj_items]
        for fut in as_completed(futs):
            for item in fut.result() or []:
                k = _strip_accents(item["company_name"]).lower()
                if k not in seen_keys:
                    seen_keys.add(k)
                    candidates.append(item)

    out_list = candidates[:limit] if limit else candidates
    status = "ok" if out_list or errors < len(topic_list) else "error"
    return out_list, {"portal": "CORDIS UE (CH)", "status": status, "count": len(out_list), "projects_scanned": len(proj_items)}


# --- EPO OPS (country=CH, IPC C08, C09, B65D, D06, A23, A61Q) ---
CH_EPO_IPC_CLASSES: List[Tuple[str, str]] = [
    ("C08", "2222"),  # Polímeros / Plásticos
    ("C09", "2030"),  # Tintas, Revestimentos, Adesivos
    ("B65D", "2222"),  # Embalagens
    ("D06", "1396"),  # Tratamento Têxtil
    ("A23", "1089"),  # Agroalimentar / Subprodutos
    ("A61Q", "2042"),  # Cosmética / Tensioativos
]


def _looks_like_swiss_corporate_applicant(name: str) -> bool:
    """Distingue empresas industriais privadas suíças de inventores individuais (pessoas singulares)."""
    s = (name or "").strip()
    if len(s) < 3 or re.search(r"\[[A-Z]{2}\]$", s):
        return False
    if re.search(r"\b(ag|gmbh|sa|s\.a\.|sagl|sarl|sàrl|ltd|inc|holding|group|gruppe|chemie|pack|textil|farben|materials|plastics|polymers|werk|fabri[ck])\b", s, re.IGNORECASE):
        return True
    # EPO/ARAMIS sem sufixo societário -> rejeitar provável pessoa singular
    return False


def parse_epo_ops_ch_payload(
    payload: Dict[str, Any],
    ipc_code: str,
    default_noga: str,
) -> List[Dict[str, Any]]:
    """Parser puro de resposta JSON EPO OPS biblio-search para titulares industriais privados suíços."""
    out: List[Dict[str, Any]] = []
    if not isinstance(payload, dict):
        return out
    raw_docs = (
        payload.get("ops:world-patent-data", {})
        .get("ops:biblio-search", {})
        .get("ops:search-result", {})
        .get("exchange-documents", [])
    )
    if isinstance(raw_docs, dict):
        raw_docs = [raw_docs]

    seen: set[str] = set()
    for wrapper in raw_docs or []:
        ex = wrapper.get("exchange-document") if isinstance(wrapper, dict) and "exchange-document" in wrapper else wrapper
        if not isinstance(ex, dict):
            continue
        country = str(ex.get("@country") or "CH").strip()
        doc_num = str(ex.get("@doc-number") or "").strip()
        kind = str(ex.get("@kind") or "").strip()
        doc_id = f"{country}{doc_num}{kind}".strip()
        bd = ex.get("bibliographic-data") or {}
        title = EpoOpsConnector._pick_en_text(bd.get("invention-title")) or f"Patente IPC {ipc_code}"
        apps = (((bd.get("parties") or {}).get("applicants") or {}).get("applicant")) or []
        if isinstance(apps, dict):
            apps = [apps]

        for a in apps:
            applicant_raw = EpoOpsConnector._pick_en_text(((a.get("applicant-name") or {}).get("name")))
            applicant = re.sub(r"\s*\[CH\]\s*", "", applicant_raw or "", flags=re.IGNORECASE).strip(" ,;-")
            if not applicant or not _looks_like_swiss_corporate_applicant(applicant):
                continue
            blocked, _ = is_ch_blacklisted_entity(applicant)
            if blocked:
                continue
            key = _strip_accents(applicant).lower()
            if key in seen:
                continue
            seen.add(key)
            out.append({
                "company_name": applicant,
                "website": _lookup_known_ch_domain(applicant),
                "uid": "",
                "city": "Switzerland",
                "canton": "",
                "noga": default_noga,
                "portal": "EPO OPS (CH)",
                "signal_type": "Patente EPO / CH",
                "source_name": "EPO OPS (Patentes CH)",
                "signal_title": f"Patente EPO IPC {ipc_code} ({doc_id}): {title[:120]}",
                "signal_snippet": f"Titular industrial suíço {applicant} com patente {doc_id} na classe IPC {ipc_code}.",
                "source_url": f"https://worldwide.espacenet.com/patent/search?q=pn%3D{urllib.parse.quote(doc_id or ipc_code)}",
                "substrate": f"Propriedade Intelectual ativa em IPC {ipc_code} ({title[:100]})",
            })
    return out


def fetch_epo_ops_ch_candidates(max_leads: Optional[int] = None) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Consulta paginada EPO OPS para requerentes industriais suíços nas classes IPC `C08, C09, B65D, D06, A23, A61Q`.
    Complementa com registos CH já presentes em `scientific_cache` caso o EPO OPS aplique throttle temporário,
    ou devolve `awaiting_credentials` quando as chaves não estiverem configuradas.
    """
    limit = int(max_leads) if max_leads and int(max_leads) > 0 else None
    key = os.environ.get("EPO_OPS_CONSUMER_KEY", "").strip()
    secret = os.environ.get("EPO_OPS_CONSUMER_SECRET", "").strip()
    if not key or not secret:
        return [], {
            "portal": "EPO OPS (CH)",
            "status": "awaiting_credentials",
            "message": "Credenciais EPO_OPS_CONSUMER_KEY/SECRET ausentes — fallback gracioso ativo.",
            "count": 0,
        }

    candidates: List[Dict[str, Any]] = []
    seen_names: set[str] = set()

    def _add_epo_item(item: Dict[str, Any]) -> None:
        k = _strip_accents(item["company_name"]).lower()
        if k not in seen_names:
            seen_names.add(k)
            candidates.append(item)

    token = None
    try:
        token = EpoOpsConnector._get_access_token()
    except Exception:
        token = None

    throttled = False
    if token:
        for ipc_code, default_noga in CH_EPO_IPC_CLASSES:
            if limit and len(candidates) >= limit:
                break
            if throttled:
                break
            for rng in ("1-25", "26-50"):
                if limit and len(candidates) >= limit:
                    break
                try:
                    cql = f"ic={ipc_code} and (pn=CH or pa=CH)"
                    resp = requests.get(
                        "https://ops.epo.org/3.2/rest-services/published-data/search/biblio",
                        params={"q": cql, "Range": rng},
                        headers={
                            "Authorization": f"Bearer {token}",
                            "Accept": "application/json",
                            "User-Agent": BROWSER_HEADERS["User-Agent"],
                        },
                        timeout=HTTP_TIMEOUT,
                    )
                    if resp.status_code == 403:
                        throttled = True
                        break
                    if resp.status_code != 200:
                        break
                    items = parse_epo_ops_ch_payload(resp.json(), ipc_code, default_noga)
                    for item in items:
                        _add_epo_item(item)
                        if limit and len(candidates) >= limit:
                            break
                    if len(items) < 5:
                        break
                except Exception:
                    break

    # Aproveitar também patentes CH/EP com titular CH já em cache PostgreSQL (`scientific_cache`)
    try:
        conn_c = get_db_connection()
        cur_c = conn_c.cursor()
        cur_c.execute("SELECT payload_json FROM scientific_cache WHERE source IN ('epo_ops', 'swissreg_ipi')")
        for row_c in cur_c.fetchall():
            raw_p = row_c["payload_json"] if isinstance(row_c, dict) else row_c[0]
            data_p = json.loads(raw_p) if isinstance(raw_p, str) else (raw_p or [])
            if not isinstance(data_p, list):
                continue
            for rec in data_p:
                if not isinstance(rec, dict):
                    continue
                pub = str(rec.get("publication_number") or rec.get("doi") or "").upper()
                app = str(rec.get("applicant") or "").strip()
                jurs = [str(j).upper() for j in (rec.get("jurisdictions") or [])]
                if not app or ("CH" not in pub and "CH" not in jurs):
                    continue
                if not _looks_like_swiss_corporate_applicant(app):
                    continue
                blk, _ = is_ch_blacklisted_entity(app, "", str(rec.get("title") or ""))
                if blk:
                    continue
                _add_epo_item({
                    "company_name": app,
                    "website": _lookup_known_ch_domain(app),
                    "uid": "",
                    "city": "Switzerland",
                    "canton": "",
                    "noga": infer_noga_2008_from_text(str(rec.get("title") or ""), app) or "2222",
                    "portal": "EPO OPS (CH)",
                    "signal_type": "Patente EPO / CH",
                    "source_name": "EPO OPS (Patentes CH)",
                    "signal_title": f"Patente EPO/CH ({pub}): {str(rec.get('title') or '')[:115]}",
                    "signal_snippet": f"Titular industrial suíço {app} identificado em patente {pub}.",
                    "source_url": str(rec.get("url") or f"https://worldwide.espacenet.com/patent/search?q=pn%3D{urllib.parse.quote(pub)}"),
                    "substrate": f"Propriedade Intelectual ativa ({str(rec.get('title') or pub)[:100]})",
                })
        conn_c.close()
    except Exception:
        pass

    out_list = candidates[:limit] if limit else candidates
    status = "ok" if out_list else ("rate_limited_throttled" if throttled else ("auth_error" if not token else "ok"))
    return out_list, {"portal": "EPO OPS (CH)", "status": status, "count": len(out_list)}


# --- ARAMIS (aramis.admin.ch — Innosuisse / investigação aplicada com parceiros privados suíços) ---
ARAMIS_SEARCH_TERMS: List[Tuple[str, str]] = [
    ("polymer packaging", "2222"),
    ("biopolymer coating", "2030"),
    ("PFAS free barrier", "1721"),
    ("textile recycling", "1396"),
    ("cosmetic surfactant", "2042"),
    ("food by-product", "1089"),
]


def parse_aramis_projects_response(
    data_or_html: Any,
    default_noga: str = "2222",
) -> List[Dict[str, Any]]:
    """
    Parser puro de projetos ARAMIS (`aramis.admin.ch` JSON ou HTML):
    extrai projetos Innosuisse / investigação aplicada e isola parceiros industriais privados suíços
    (bloqueando instituições ETH/EPFL/Empa/UAS).
    """
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()

    def _emit_partner(partner_name: str, proj_title: str, proj_id: str, url: str, summary: str, website: str = "") -> None:
        pname = html.unescape(re.sub(r"\s+", " ", (partner_name or ""))).strip(" ,;:-")
        if not pname or len(pname) < 3:
            return
        blocked, _ = is_ch_blacklisted_entity(pname, website, summary)
        if blocked:
            return
        if not _looks_like_swiss_corporate_applicant(pname):
            return
        k = _strip_accents(pname).lower()
        if k in seen:
            return
        seen.add(k)
        inferred = infer_noga_2008_from_text(f"{proj_title} {summary}", pname) or default_noga
        out.append({
            "company_name": pname,
            "website": website or _lookup_known_ch_domain(pname),
            "uid": normalize_ch_uid(summary),
            "city": "Switzerland",
            "canton": "",
            "noga": inferred,
            "portal": "ARAMIS (Innosuisse CH)",
            "signal_type": "ARAMIS / Innosuisse CH",
            "source_name": "ARAMIS / Innosuisse CH",
            "signal_title": f"Projeto Innosuisse / ARAMIS ({proj_id or 'CH'}): {proj_title[:120]}",
            "signal_snippet": (
                f"Parceiro industrial privado suíço ({pname}) em projeto aplicado ARAMIS/Innosuisse: "
                f"{(summary or proj_title)[:260]}"
            ),
            "source_url": url or (f"https://www.aramis.admin.ch/Texte/?ProjectID={proj_id}" if proj_id else "https://www.aramis.admin.ch/"),
            "substrate": f"I&D aplicada Innosuisse/ARAMIS: {proj_title[:120]}",
        })

    # Caso JSON estruturado
    if isinstance(data_or_html, (dict, list)):
        rows = data_or_html if isinstance(data_or_html, list) else (
            data_or_html.get("projects")
            or data_or_html.get("items")
            or data_or_html.get("results")
            or data_or_html.get("Data")
            or []
        )
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            pid = str(row.get("ProjectID") or row.get("projectId") or row.get("id") or "").strip()
            ptitle = str(row.get("Title") or row.get("title") or row.get("ProjectTitle") or "").strip()
            summary = str(row.get("Abstract") or row.get("abstract") or row.get("Summary") or "").strip()
            url = str(row.get("url") or row.get("Url") or "").strip()
            partners_raw = (
                row.get("implementationPartners")
                or row.get("ImplementationPartners")
                or row.get("partners")
                or row.get("Partners")
                or []
            )
            if isinstance(partners_raw, str):
                partners_raw = [p.strip() for p in re.split(r"[;|]", partners_raw) if p.strip()]
            for p in partners_raw:
                if isinstance(p, dict):
                    _emit_partner(
                        str(p.get("name") or p.get("Name") or ""),
                        ptitle,
                        pid,
                        url,
                        summary,
                        str(p.get("website") or p.get("url") or ""),
                    )
                elif isinstance(p, str):
                    _emit_partner(p, ptitle, pid, url, summary)
        return out

    # Caso HTML público ARAMIS
    if isinstance(data_or_html, str) and data_or_html.strip():
        soup = BeautifulSoup(data_or_html, "html.parser")
        # Extrair linhas / cartões de projeto
        blocks = soup.select("tr, .project-item, .search-result, article, li")
        for blk in blocks:
            txt = re.sub(r"\s+", " ", blk.get_text(" ", strip=True))
            if len(txt) < 25:
                continue
            a = blk.find("a", href=True)
            href = urllib.parse.urljoin("https://www.aramis.admin.ch/", str(a["href"])) if a else "https://www.aramis.admin.ch/"
            m_pid = re.search(r"ProjectID=(\d+)", href, re.IGNORECASE)
            pid = m_pid.group(1) if m_pid else ""
            ptitle = a.get_text(" ", strip=True) if a else txt[:100]
            # Detetar empresas privadas suíças mencionadas (AG, GmbH, SA, Sàrl)
            for m_co in re.finditer(r"\b([A-ZÄÖÜ][A-Za-zÄÖÜäöüß0-9&\-\.\s]{2,45}\s+(?:AG|GmbH|SA|Sàrl|Ltd\.?))\b", txt):
                _emit_partner(m_co.group(1), ptitle, pid, href, txt[:320])

    return out


def fetch_aramis_ch_candidates(max_leads: Optional[int] = None) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Consulta aberta ao ARAMIS (`aramis.admin.ch`) + repositórios científicos abertos suíços
    (Zenodo Innosuisse, DORA Lib4RI Empa, Infoscience EPFL) para extrair parceiros privados industriais
    de projetos financiados pela Innosuisse (bloqueando ETH/EPFL/Empa/UAS).
    """
    limit = int(max_leads) if max_leads and int(max_leads) > 0 else None
    candidates: List[Dict[str, Any]] = []
    seen_names: set[str] = set()
    errors = 0

    def _add_aramis(item: Dict[str, Any]) -> None:
        k = _strip_accents(item["company_name"]).lower()
        if k not in seen_names:
            seen_names.add(k)
            candidates.append(item)

    # 1. Tentativa direta ARAMIS (`aramis.admin.ch`)
    for term, default_noga in ARAMIS_SEARCH_TERMS:
        if limit and len(candidates) >= limit:
            break
        try:
            r = requests.get(
                "https://www.aramis.admin.ch/Default.aspx",
                params={"page": "Suchresultat", "q": term},
                headers=BROWSER_HEADERS,
                timeout=HTTP_TIMEOUT,
            )
            if r.status_code == 404:
                errors += 1
                break
            if r.status_code != 200 or not r.text:
                errors += 1
                continue
            payload: Any = r.text
            if "application/json" in (r.headers.get("Content-Type") or "").lower():
                try:
                    payload = r.json()
                except Exception:
                    payload = r.text
            for item in parse_aramis_projects_response(payload, default_noga=default_noga):
                _add_aramis(item)
                if limit and len(candidates) >= limit:
                    break
        except Exception:
            errors += 1

    # 2. Complemento Innosuisse via Zenodo & DORA/Infoscience (registos abertos que citam parceiros privados AG/GmbH/SA)
    inno_queries = [
        ("Innosuisse polymer Switzerland", "2222"),
        ("Innosuisse coating packaging textile", "2030"),
        ("Innosuisse biopolymer agrofood cosmetic", "1089"),
    ]
    for iq, dnoga in inno_queries:
        if limit and len(candidates) >= limit:
            break
        try:
            rz = requests.get(
                "https://zenodo.org/api/records",
                params={"q": iq, "size": 25},
                headers=JSON_HEADERS,
                timeout=HTTP_TIMEOUT,
            )
            if rz.status_code == 200:
                for hit in (rz.json().get("hits") or {}).get("hits") or []:
                    meta = hit.get("metadata") or {}
                    title = str(meta.get("title") or "").strip()
                    desc = html.unescape(re.sub(r"<[^>]+>", " ", str(meta.get("description") or "")))
                    url = str((hit.get("links") or {}).get("html") or hit.get("doi_url") or "https://www.aramis.admin.ch/")
                    creators = " ".join(
                        f"{c.get('name', '')} {c.get('affiliation', '')}"
                        for c in (meta.get("creators") or []) if isinstance(c, dict)
                    )
                    blob = f"{title} {desc[:1200]} {creators}"
                    if "innosuisse" not in blob.lower() and "cti" not in blob.lower():
                        continue
                    for m_co in re.finditer(r"\b([A-ZÄÖÜ][A-Za-zÄÖÜäöüß0-9&\-\.\s]{2,42}\s+(?:AG|GmbH|SA|Sàrl))\b", blob):
                        co = m_co.group(1).strip(" ,;:-")
                        if not _looks_like_swiss_corporate_applicant(co):
                            continue
                        blk, _ = is_ch_blacklisted_entity(co, "", blob[:300])
                        if blk:
                            continue
                        _add_aramis({
                            "company_name": co,
                            "website": _lookup_known_ch_domain(co),
                            "uid": "",
                            "city": "Switzerland",
                            "canton": "",
                            "noga": infer_noga_2008_from_text(blob[:600], co) or dnoga,
                            "portal": "ARAMIS (Innosuisse CH)",
                            "signal_type": "ARAMIS / Innosuisse CH",
                            "source_name": "ARAMIS / Innosuisse CH",
                            "signal_title": f"Projeto Innosuisse (CH): {title[:120]}",
                            "signal_snippet": f"Parceiro privado industrial ({co}) em projeto financiado pela Innosuisse: {desc[:240]}",
                            "source_url": url,
                            "substrate": f"I&D aplicada Innosuisse: {title[:120]}",
                        })
        except Exception:
            continue

    out_list = candidates[:limit] if limit else candidates
    status = "ok" if out_list or errors < len(ARAMIS_SEARCH_TERMS) else "degraded"
    return out_list, {"portal": "ARAMIS (Innosuisse CH)", "status": status, "count": len(out_list)}


# --- Swissreg (IPI CH — patentes CH de titulares industriais privados) ---
SWISSREG_QUERIES: List[Tuple[str, str]] = [
    ("C08", "2222"),
    ("C09", "2030"),
    ("B65D", "2222"),
    ("D06", "1396"),
    ("A23", "1089"),
    ("A61Q", "2042"),
]


def parse_swissreg_html(html_text: str, ipc_hint: str = "C08", default_noga: str = "2222") -> List[Dict[str, Any]]:
    """Parser puro de resultados HTML/JSON do Swissreg (IPI CH) para titulares industriais privados de patentes CH."""
    out: List[Dict[str, Any]] = []
    if not html_text or not html_text.strip():
        return out
    seen: set[str] = set()

    soup = BeautifulSoup(html_text, "html.parser")
    rows = soup.select("tr, .result-item, .patent-row, article, li")
    for row in rows:
        txt = re.sub(r"\s+", " ", row.get_text(" ", strip=True))
        if len(txt) < 18:
            continue
        m_pat = re.search(r"\b(CH\s?\d{5,7}[A-Z]?\d?)\b", txt)
        pat_id = re.sub(r"\s+", "", m_pat.group(1)) if m_pat else ""
        # Procurar titular empresarial privado suíço
        for m_co in re.finditer(r"\b([A-ZÄÖÜ][A-Za-zÄÖÜäöüß0-9&\-\.\s]{2,45}\s+(?:AG|GmbH|SA|Sàrl|Ltd\.?))\b", txt):
            owner = m_co.group(1).strip(" ,;:-")
            blocked, _ = is_ch_blacklisted_entity(owner, "", txt)
            if blocked:
                continue
            k = _strip_accents(owner).lower()
            if k in seen:
                continue
            seen.add(k)
            a = row.find("a", href=True)
            href = urllib.parse.urljoin("https://www.swissreg.ch/", str(a["href"])) if a else "https://www.swissreg.ch/"
            inferred_noga = infer_noga_2008_from_text(txt, owner) or default_noga
            out.append({
                "company_name": owner,
                "website": _lookup_known_ch_domain(owner),
                "uid": normalize_ch_uid(txt),
                "city": "Switzerland",
                "canton": "",
                "noga": inferred_noga,
                "portal": "Swissreg (IPI CH)",
                "signal_type": "Patente Swissreg (IPI CH)",
                "source_name": "Swissreg / Patentes CH (IPI)",
                "signal_title": f"Patente Suíça {pat_id or ipc_hint} (Swissreg IPI): {owner}",
                "signal_snippet": f"Titular industrial privado registado no IPI/Swissreg ({pat_id or ipc_hint}): {txt[:260]}",
                "source_url": href,
                "substrate": f"Patente suíça registada no IPI/Swissreg (IPC {ipc_hint})",
            })
    return out


def fetch_swissreg_ch_candidates(max_leads: Optional[int] = None) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Pesquisa paginada no Swissreg (IPI CH) para patentes de titulares industriais privados suíços."""
    limit = int(max_leads) if max_leads and int(max_leads) > 0 else None
    candidates: List[Dict[str, Any]] = []
    seen_names: set[str] = set()
    errors = 0

    for ipc_code, default_noga in SWISSREG_QUERIES:
        if limit and len(candidates) >= limit:
            break
        try:
            r = requests.get(
                "https://www.swissreg.ch/srclient/faces/jsp/pat/sr30.jsp",
                params={"ipc": ipc_code},
                headers=BROWSER_HEADERS,
                timeout=HTTP_TIMEOUT,
            )
            if r.status_code == 404:
                errors += 1
                break
            if r.status_code != 200 or not r.text:
                errors += 1
                continue
            for item in parse_swissreg_html(r.text, ipc_hint=ipc_code, default_noga=default_noga):
                k = _strip_accents(item["company_name"]).lower()
                if k not in seen_names:
                    seen_names.add(k)
                    candidates.append(item)
                    if limit and len(candidates) >= limit:
                        break
        except Exception:
            errors += 1

    out_list = candidates[:limit] if limit else candidates
    status = "ok" if out_list or errors < len(SWISSREG_QUERIES) else "degraded"
    return out_list, {"portal": "Swissreg (IPI CH)", "status": status, "count": len(out_list)}


# =============================================================================
# 1b) DIRETÓRIOS DE CLÚSTERES & ASSOCIAÇÕES SUÍÇAS (HTML / WP-JSON / SITEMAP XML + CATÁLOGO ESTRUTURADO)
# =============================================================================
CH_CLUSTER_SPECS: List[Dict[str, Any]] = [
    {
        "name": "KUNSTSTOFF.swiss",
        "own_domain": "kunststoff.swiss",
        "html_urls": ["https://www.kunststoff.swiss/mitglieder/", "https://www.kunststoff.swiss/en/members/"],
        "wp_json_urls": ["https://www.kunststoff.swiss/wp-json/wp/v2/posts"],
        "sitemap_url": "https://www.kunststoff.swiss/sitemap.xml",
        "default_noga": "2222",
        "strict_materials_only": False,
    },
    {
        "name": "Swiss Polymers Cluster",
        "own_domain": "swisspolymerscluster.ch",
        "html_urls": ["https://www.swisspolymerscluster.ch/members/", "https://www.polymers-cluster.ch/members/"],
        "wp_json_urls": [],
        "sitemap_url": "https://www.swisspolymerscluster.ch/sitemap.xml",
        "default_noga": "2222",
        "strict_materials_only": False,
    },
    {
        "name": "SVI (Swiss Packaging Institute)",
        "own_domain": "svi-verpackung.ch",
        "html_urls": ["https://svi-verpackung.ch/mitgliederverzeichnis/", "https://www.svi-verpackung.ch/mitglieder/"],
        "wp_json_urls": ["https://svi-verpackung.ch/wp-json/wp/v2/business", "https://www.svi-verpackung.ch/wp-json/wp/v2/mitglieder"],
        "sitemap_url": "https://svi-verpackung.ch/sitemap.xml",
        "default_noga": "2222",
        "strict_materials_only": False,
    },
    {
        "name": "scienceindustries",
        "own_domain": "scienceindustries.ch",
        "html_urls": ["https://www.scienceindustries.ch/verband/mitglieder", "https://www.scienceindustries.ch/en/about-us/member-companies"],
        "wp_json_urls": [],
        "sitemap_url": "https://www.scienceindustries.ch/sitemap.xml",
        "default_noga": "2030",
        "strict_materials_only": False,
    },
    {
        "name": "SKW",
        "own_domain": "skw-cds.ch",
        "html_urls": ["https://www.skw-cds.ch/marken-produkte", "https://www.skw-cds.ch/en/association/members/"],
        "wp_json_urls": [],
        "sitemap_url": "https://www.skw-cds.ch/sitemap.xml",
        "default_noga": "2042",
        "strict_materials_only": False,
    },
    {
        "name": "BioAlps",
        "own_domain": "bioalps.org",
        "html_urls": ["https://bioalps.org/community/", "https://bioalps.org/network/"],
        "wp_json_urls": ["https://bioalps.org/wp-json/wp/v2/logo_entreprise", "https://bioalps.org/wp-json/wp/v2/organization"],
        "sitemap_url": "https://bioalps.org/sitemap_index.xml",
        "default_noga": "2059",
        "strict_materials_only": True,
    },
    {
        "name": "Swiss Textiles",
        "own_domain": "swisstextiles.ch",
        "html_urls": ["https://swisstextiles.ch/mitglieder/mitgliederverzeichnis", "https://www.swisstextiles.ch/en/association/members"],
        "wp_json_urls": [],
        "sitemap_url": "https://swisstextiles.ch/sitemap.xml",
        "default_noga": "1396",
        "strict_materials_only": False,
    },
    {
        "name": "Swiss Food Research",
        "own_domain": "swissfoodresearch.ch",
        "html_urls": ["https://www.swissfoodresearch.ch/de/uber-uns/#unsere-community", "https://www.swissfoodresearch.ch/en/network/members"],
        "wp_json_urls": [],
        "sitemap_url": "https://www.swissfoodresearch.ch/sitemap.xml",
        "default_noga": "1089",
        "strict_materials_only": False,
    },
    {
        "name": "Cluster Food & Nutrition",
        "own_domain": "clusterfoodnutrition.ch",
        "html_urls": ["https://www.clusterfoodnutrition.ch/fr/les-membres-du-cluster-food-nutrition", "https://www.clusterfoodnutrition.ch/en/members/"],
        "wp_json_urls": ["https://www.clusterfoodnutrition.ch/wp-json/wp/v2/members"],
        "sitemap_url": "https://www.clusterfoodnutrition.ch/sitemap.xml",
        "default_noga": "1089",
        "strict_materials_only": False,
    },
    {
        "name": "Öbu / Swiss Circular",
        "own_domain": "oebu.ch",
        "html_urls": ["https://www.oebu.ch/de/mitglieder", "https://www.swisscircular.ch/"],
        "wp_json_urls": [],
        "sitemap_url": "https://www.oebu.ch/sitemap.xml",
        "default_noga": "2222",
        "strict_materials_only": True,
    },
    {
        "name": "Swissmem",
        "own_domain": "swissmem.ch",
        "html_urls": ["https://www.swissmem.ch/en/members/member-directory.html"],
        "wp_json_urls": [],
        "sitemap_url": "https://www.swissmem.ch/sitemap.xml",
        "default_noga": "2229",
        # ESTRITAMENTE filtrado para materiais/polímeros/revestimentos — nunca maquinaria pura
        "strict_materials_only": True,
    },
]

# Catálogo estruturado de fabricantes industriais suíços reais (membros verificados dos 11 clústeres/associações)
# usado como complemento determinístico quando os portais usam JS pesado / SPAs sem renderização estática.
VERIFIED_CH_CLUSTER_MANUFACTURERS: List[Dict[str, str]] = [
    # KUNSTSTOFF.swiss & Swiss Polymers Cluster (NOGA 22 / 20)
    {
        "company_name": "EMS-CHEMIE AG",
        "website": "https://www.ems-group.com",
        "uid": "CHE-105.844.527",
        "city": "7013 Domat/Ems",
        "canton": "GR",
        "noga": "2016",
        "cluster": "KUNSTSTOFF.swiss",
        "substrate": "Poliamidas técnicas de alta performance, polímeros bio-based e compostos especiais",
    },
    {
        "company_name": "Wipf AG",
        "website": "https://www.wipf.ch",
        "uid": "CHE-105.950.258",
        "city": "8604 Volketswil",
        "canton": "ZH",
        "noga": "2222",
        "cluster": "KUNSTSTOFF.swiss",
        "substrate": "Filmes flexíveis de alta barreira, embalagens alimentares monomaterial recicláveis (PPWR)",
    },
    {
        "company_name": "Gurit (Wattwil) AG",
        "website": "https://www.gurit.com",
        "uid": "CHE-105.941.325",
        "city": "9630 Wattwil",
        "canton": "SG",
        "noga": "2229",
        "cluster": "Swiss Polymers Cluster",
        "substrate": "Compósitos estruturais, espumas de PET reciclado (rPET) e resinas epóxi formuladas",
    },
    {
        "company_name": "Airex AG",
        "website": "https://www.3accorematerials.com",
        "uid": "CHE-105.901.662",
        "city": "5643 Sins",
        "canton": "AG",
        "noga": "2221",
        "cluster": "Swiss Polymers Cluster",
        "substrate": "Espumas poliméricas estruturais recicladas (PET/PVC-free) para compósitos leves",
    },
    {
        "company_name": "Dätwyler Schweiz AG",
        "website": "https://www.datwyler.com",
        "uid": "CHE-105.906.035",
        "city": "6467 Schattdorf",
        "canton": "UR",
        "noga": "2219",
        "cluster": "KUNSTSTOFF.swiss",
        "substrate": "Elastómeros técnicos, compostos de vedação e revestimentos poliméricos sem PFAS",
    },
    # SVI (Swiss Packaging Institute) (NOGA 22 / 17)
    {
        "company_name": "Hoffmann Neopac AG",
        "website": "https://www.neopac.com",
        "uid": "CHE-105.932.238",
        "city": "3672 Oberdiessbach",
        "canton": "BE",
        "noga": "2222",
        "cluster": "SVI (Swiss Packaging Institute)",
        "substrate": "Tubos barreira Polyfoil recicláveis, resinas PE com PCR e embalagens monomaterial (PPWR)",
    },
    {
        "company_name": "Cellpack Packaging AG",
        "website": "https://www.cellpack-packaging.com",
        "uid": "CHE-105.944.912",
        "city": "5612 Villmergen",
        "canton": "AG",
        "noga": "2222",
        "cluster": "SVI (Swiss Packaging Institute)",
        "substrate": "Laminados flexíveis para embalagem alimentar, filmes mono-PE/PP e revestimentos barreira",
    },
    {
        "company_name": "Aluflexpack AG",
        "website": "https://www.aluflexpack.com",
        "uid": "CHE-344.222.049",
        "city": "5734 Reinach",
        "canton": "AG",
        "noga": "2222",
        "cluster": "SVI (Swiss Packaging Institute)",
        "substrate": "Embalagens flexíveis barreira, vernizes termosseláveis e estruturas recicláveis PPWR",
    },
    {
        "company_name": "Model AG",
        "website": "https://www.modelgroup.com",
        "uid": "CHE-105.920.992",
        "city": "8570 Weinfelden",
        "canton": "TG",
        "noga": "1721",
        "cluster": "SVI (Swiss Packaging Institute)",
        "substrate": "Cartão canelado, papel reciclado e revestimentos barreira PFAS-free para embalagem alimentar",
    },
    {
        "company_name": "PAWI Packaging Schweiz AG",
        "website": "https://www.pawi.com",
        "uid": "CHE-105.932.988",
        "city": "8404 Winterthur",
        "canton": "ZH",
        "noga": "1721",
        "cluster": "SVI (Swiss Packaging Institute)",
        "substrate": "Embalagens alimentares em papel e cartão com revestimentos barreira repolpáveis",
    },
    {
        "company_name": "SIG Group AG",
        "website": "https://www.sig.biz",
        "uid": "CHE-114.918.210",
        "city": "8212 Neuhausen am Rheinfall",
        "canton": "SH",
        "noga": "1721",
        "cluster": "SVI (Swiss Packaging Institute)",
        "substrate": "Embalagens asséticas de cartão sem alumínio e polímeros bio-based recicláveis",
    },
    {
        "company_name": "Perlen Papier AG",
        "website": "https://www.perlen.ch",
        "uid": "CHE-105.944.080",
        "city": "6035 Perlen",
        "canton": "LU",
        "noga": "1712",
        "cluster": "SVI (Swiss Packaging Institute)",
        "substrate": "Papéis técnicos celulósicos reciclados e revestimentos de superfície repolpáveis",
    },
    # scienceindustries (NOGA 20)
    {
        "company_name": "Sika AG",
        "website": "https://www.sika.com",
        "uid": "CHE-105.772.144",
        "city": "6341 Baar",
        "canton": "ZG",
        "noga": "2052",
        "cluster": "scienceindustries",
        "substrate": "Adesivos industriais, selantes poliuretânicos de baixo isocianato e revestimentos poliméricos",
    },
    {
        "company_name": "Clariant International AG",
        "website": "https://www.clariant.com",
        "uid": "CHE-105.953.558",
        "city": "4132 Muttenz",
        "canton": "BL",
        "noga": "2059",
        "cluster": "scienceindustries",
        "substrate": "Especialidades químicas, aditivos poliméricos, retardantes de chama sem halogéneos e bio-tensioativos",
    },
    {
        "company_name": "Archroma Management GmbH",
        "website": "https://www.archroma.com",
        "uid": "CHE-116.322.141",
        "city": "4133 Pratteln",
        "canton": "BL",
        "noga": "2012",
        "cluster": "scienceindustries",
        "substrate": "Químicos têxteis, revestimentos barreira sem PFAS para papel/embalagem e corantes sustentáveis",
    },
    {
        "company_name": "Karl Bubenhofer AG (KABE Farben)",
        "website": "https://www.kabe-farben.ch",
        "uid": "CHE-105.930.890",
        "city": "9201 Gossau",
        "canton": "SG",
        "noga": "2030",
        "cluster": "scienceindustries",
        "substrate": "Tintas industriais, revestimentos em pó e formulações aquosas de baixo teor em COVs (REACH)",
    },
    {
        "company_name": "Berlac AG",
        "website": "https://www.berlac.ch",
        "uid": "CHE-105.930.298",
        "city": "4450 Sissach",
        "canton": "BL",
        "noga": "2030",
        "cluster": "scienceindustries",
        "substrate": "Vernizes funcionais industriais, pastas pigmentares e revestimentos especiais para plásticos",
    },
    # SKW & BioAlps (NOGA 2041 / 2042 / 2053 / 2059)
    {
        "company_name": "Weleda AG",
        "website": "https://www.weleda.ch",
        "uid": "CHE-105.840.251",
        "city": "4144 Arlesheim",
        "canton": "BL",
        "noga": "2042",
        "cluster": "SKW",
        "substrate": "Cosmética natural, emulsões bio-based sem microplásticos nem silicones cíclicos D4/D5/D6",
    },
    {
        "company_name": "Mibelle AG (Mibelle Group)",
        "website": "https://www.mibellegroup.com",
        "uid": "CHE-105.961.224",
        "city": "5033 Buchs",
        "canton": "AG",
        "noga": "2042",
        "cluster": "SKW",
        "substrate": "Formulações cosméticas, detergentes biodegradáveis, bio-tensioativos e embalagens rPET/PCR",
    },
    {
        "company_name": "RAUSCH AG Kreuzlingen",
        "website": "https://www.rausch.ch",
        "uid": "CHE-105.948.942",
        "city": "8280 Kreuzlingen",
        "canton": "TG",
        "noga": "2042",
        "cluster": "SKW",
        "substrate": "Cosmética capilar botânica, tensioativos suaves biodegradáveis e frascos monomaterial recicláveis",
    },
    {
        "company_name": "Steinfels Swiss",
        "website": "https://www.steinfels-swiss.ch",
        "uid": "CHE-105.942.023",
        "city": "8404 Winterthur",
        "canton": "ZH",
        "noga": "2041",
        "cluster": "SKW",
        "substrate": "Detergentes industriais, tensioativos biodegradáveis e formulações de higiene sem SVHC",
    },
    {
        "company_name": "Firmenich SA (dsm-firmenich)",
        "website": "https://www.dsm-firmenich.com",
        "uid": "CHE-105.948.800",
        "city": "1242 Satigny",
        "canton": "GE",
        "noga": "2053",
        "cluster": "BioAlps",
        "substrate": "Cápsulas biodegradáveis sem microplásticos (REACH Entrada 78), ativos bio-based e formulações",
    },
    {
        "company_name": "HeiQ Materials AG",
        "website": "https://www.heiq.com",
        "uid": "CHE-112.567.856",
        "city": "8952 Schlieren",
        "canton": "ZH",
        "noga": "2059",
        "cluster": "BioAlps",
        "substrate": "Revestimentos têxteis funcionais, fibras celulósicas avançadas e formulações antimicrobianas bio-based",
    },
    # Swiss Textiles (NOGA 13)
    {
        "company_name": "Schoeller Textil AG",
        "website": "https://www.schoeller-textiles.com",
        "uid": "CHE-105.946.469",
        "city": "9475 Sevelen",
        "canton": "SG",
        "noga": "1396",
        "cluster": "Swiss Textiles",
        "substrate": "Têxteis técnicos funcionais, acabamentos hidrofóbicos sem PFAS e fibras circulares (ESPR/REACH)",
    },
    {
        "company_name": "Lantal Textiles AG",
        "website": "https://www.lantal.com",
        "uid": "CHE-105.937.394",
        "city": "4901 Langenthal",
        "canton": "BE",
        "noga": "1396",
        "cluster": "Swiss Textiles",
        "substrate": "Têxteis técnicos para aviação e transportes, revestimentos ignífugos sem halogéneos nem PFAS",
    },
    {
        "company_name": "Sefar AG",
        "website": "https://www.sefar.com",
        "uid": "CHE-105.902.830",
        "city": "9410 Heiden",
        "canton": "AR",
        "noga": "1396",
        "cluster": "Swiss Textiles",
        "substrate": "Tecidos técnicos de precisão em monofilamentos poliméricos e malhas funcionais de filtração",
    },
    {
        "company_name": "Mammut Sports Group AG",
        "website": "https://www.mammut.com",
        "uid": "CHE-105.936.934",
        "city": "5703 Seon",
        "canton": "AG",
        "noga": "1396",
        "cluster": "Swiss Textiles",
        "substrate": "Membranas têxteis outdoor PFAS-free e reciclagem química/mecânica de poliamidas técnicas",
    },
    # Swiss Food Research & Cluster Food & Nutrition (NOGA 10 / 11)
    {
        "company_name": "Emmi Schweiz AG",
        "website": "https://www.emmi.com",
        "uid": "CHE-105.964.458",
        "city": "6002 Luzern",
        "canton": "LU",
        "noga": "1051",
        "cluster": "Swiss Food Research",
        "substrate": "Lácteos, valorização de soro lácteo e transição para copos/embalagens monomaterial recicláveis",
    },
    {
        "company_name": "Hero AG",
        "website": "https://www.hero.ch",
        "uid": "CHE-105.925.819",
        "city": "5600 Lenzburg",
        "canton": "AG",
        "noga": "1039",
        "cluster": "Swiss Food Research",
        "substrate": "Processamento alimentar, valorização de subprodutos de fruta e embalagens barreira PPWR",
    },
    {
        "company_name": "Bell Food Group AG",
        "website": "https://www.bellfoodgroup.com",
        "uid": "CHE-105.927.273",
        "city": "4056 Basel",
        "canton": "BS",
        "noga": "1013",
        "cluster": "Swiss Food Research",
        "substrate": "Indústria alimentar, cuvetes termoformadas rPET monomaterial e filmes MAP de alta barreira",
    },
    {
        "company_name": "Rivella AG",
        "website": "https://www.rivella.ch",
        "uid": "CHE-105.929.757",
        "city": "4852 Rothrist",
        "canton": "AG",
        "noga": "1107",
        "cluster": "Cluster Food & Nutrition",
        "substrate": "Bebidas à base de soro lácteo, upcycling de subprodutos e garrafas circulares rPET",
    },
    {
        "company_name": "Chocoladefabriken Lindt & Sprüngli (Schweiz) AG",
        "website": "https://www.lindt-spruengli.com",
        "uid": "CHE-105.933.901",
        "city": "8802 Kilchberg",
        "canton": "ZH",
        "noga": "1082",
        "cluster": "Cluster Food & Nutrition",
        "substrate": "Valorização de subprodutos de cacau e invólucros barreira recicláveis em papel/polímero",
    },
    # Öbu / Swiss Circular (NOGA 15 / 16)
    {
        "company_name": "Swiss Krono AG",
        "website": "https://www.swisskrono.com",
        "uid": "CHE-105.934.093",
        "city": "6122 Menznau",
        "canton": "LU",
        "noga": "1621",
        "cluster": "Öbu / Swiss Circular",
        "substrate": "Painéis derivados de madeira, adesivos bio-based sem formaldeído e revestimentos de superfície",
    },
    {
        "company_name": "On AG",
        "website": "https://www.on.com",
        "uid": "CHE-115.320.237",
        "city": "8005 Zürich",
        "canton": "ZH",
        "noga": "1520",
        "cluster": "Öbu / Swiss Circular",
        "substrate": "Calçado circular, espumas elastoméricas bio-based (PEBA) e reciclagem de polímeros de solas",
    },
    # Swissmem — ESTRITAMENTE materiais / polímeros / compósitos / revestimentos (NUNCA maquinaria pura)
    {
        "company_name": "Autoneum Holding AG",
        "website": "https://www.autoneum.com",
        "uid": "CHE-116.298.807",
        "city": "8406 Winterthur",
        "canton": "ZH",
        "noga": "2932",
        "cluster": "Swissmem",
        "substrate": "Compósitos acústicos/térmicos leves automóvel em fibras PET recicladas (conformidade ELV)",
    },
    {
        "company_name": "Bcomp Ltd",
        "website": "https://www.bcomp.ch",
        "uid": "CHE-114.663.686",
        "city": "1700 Fribourg",
        "canton": "FR",
        "noga": "2932",
        "cluster": "Swissmem",
        "substrate": "Biocompósitos estruturais de fibra natural (linho) e matrizes poliméricas leves para automóvel",
    },
    {
        "company_name": "Von Roll Schweiz AG",
        "website": "https://www.vonroll.com",
        "uid": "CHE-105.949.090",
        "city": "4226 Breitenbach",
        "canton": "SO",
        "noga": "2229",
        "cluster": "Swissmem",
        "substrate": "Resinas termoendurecíveis, laminados compósitos isolantes e formulações epóxi sem halogéneos",
    },
]


def _lookup_known_ch_domain(company_name: str) -> str:
    """Resolve domínio corporativo verificado se a empresa constar no catálogo canónico CH (sem chamadas pagas)."""
    norm = _strip_accents(company_name or "").lower()
    for rec in VERIFIED_CH_CLUSTER_MANUFACTURERS:
        rec_norm = _strip_accents(rec["company_name"]).lower()
        core = re.sub(r"\b(ag|gmbh|sa|ltd|group|holding|schweiz|international|management)\b", "", rec_norm).strip()
        if core and len(core) >= 4 and (core in norm or norm in rec_norm):
            return rec["website"]
    return ""


def parse_cluster_html_members(
    html_text: str,
    *,
    cluster_name: str,
    own_domain: str,
    source_url: str,
    default_noga: str,
    strict_materials_only: bool = False,
) -> List[Dict[str, Any]]:
    """Parser puro de páginas HTML de diretórios de clústeres/associações suíças."""
    out: List[Dict[str, Any]] = []
    if not html_text or not html_text.strip():
        return out
    soup = BeautifulSoup(html_text, "html.parser")
    seen_doms: set[str] = set()

    for a in soup.find_all("a", href=True):
        href = str(a.get("href") or "").strip()
        if not href.startswith("http"):
            continue
        dom = _extract_domain(href)
        if not dom or own_domain in dom or dom in seen_doms:
            continue
        if not _is_clean_corporate_domain(dom) or is_third_party_website(href):
            continue

        txt = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
        if not txt or len(txt) < 3 or len(txt) > 90:
            img = a.find("img")
            txt = (img.get("alt") or img.get("title") or "").strip() if img else ""
        if not txt or len(txt) < 3:
            txt = dom.split(".")[0].replace("-", " ").title()

        parent_txt = ""
        parent = a.find_parent(["li", "div", "article", "tr", "section"])
        if parent:
            parent_txt = re.sub(r"\s+", " ", parent.get_text(" ", strip=True))[:300]

        if strict_materials_only:
            blob = _strip_accents(f"{txt} {parent_txt}").lower()
            if not any(m in blob for m in CH_CHEMISTRY_MATERIALS_RESCUE_MARKERS):
                continue

        blocked, _ = is_ch_blacklisted_entity(txt, f"https://{dom}", parent_txt)
        if blocked:
            continue

        seen_doms.add(dom)
        inferred_noga = infer_noga_2008_from_text(parent_txt, txt) or default_noga
        out.append({
            "company_name": html.unescape(txt),
            "website": f"https://{dom}",
            "uid": normalize_ch_uid(parent_txt),
            "city": "Switzerland",
            "canton": "",
            "noga": inferred_noga,
            "portal": f"Clúster CH ({cluster_name})",
            "signal_type": "Clústeres & Associações CH",
            "source_name": f"Clústeres & Associações CH ({cluster_name})",
            "signal_title": f"Membro Industrial {cluster_name}: {html.unescape(txt)}",
            "signal_snippet": f"Fabricante identificado no diretório oficial {cluster_name} ({source_url}). {parent_txt[:180]}",
            "source_url": source_url,
            "substrate": parent_txt[:180] or f"Fabricante industrial membro de {cluster_name}",
        })
    return out


def parse_wp_json_members(
    items: Any,
    *,
    cluster_name: str,
    own_domain: str,
    api_url: str,
    default_noga: str,
    strict_materials_only: bool = False,
) -> List[Dict[str, Any]]:
    """Parser puro de endpoints WP-JSON (`/wp-json/wp/v2/...`) de clústeres suíços."""
    out: List[Dict[str, Any]] = []
    if not isinstance(items, list):
        return out
    seen_doms: set[str] = set()
    for it in items:
        if not isinstance(it, dict):
            continue
        raw_title = (it.get("title") or {}).get("rendered") if isinstance(it.get("title"), dict) else it.get("title")
        cname = html.unescape(re.sub(r"<[^>]+>", "", str(raw_title or ""))).strip()
        if not cname or len(cname) < 3:
            continue
        content_html = str((it.get("content") or {}).get("rendered") if isinstance(it.get("content"), dict) else (it.get("content") or ""))
        excerpt_html = str((it.get("excerpt") or {}).get("rendered") if isinstance(it.get("excerpt"), dict) else (it.get("excerpt") or ""))
        acf_blob = json.dumps(it.get("acf") or {}, ensure_ascii=False)
        combined_html = f"{content_html} {excerpt_html} {acf_blob}"
        plain_txt = re.sub(r"<[^>]+>", " ", combined_html)

        if strict_materials_only:
            blob = _strip_accents(f"{cname} {plain_txt}").lower()
            if not any(m in blob for m in CH_CHEMISTRY_MATERIALS_RESCUE_MARKERS):
                continue

        # Extrair URL corporativo externo
        web = ""
        for url_m in re.findall(r"https?://[^\s\"'<>\\]+", combined_html):
            dom = _extract_domain(url_m)
            if dom and own_domain not in dom and _is_clean_corporate_domain(dom) and not is_third_party_website(url_m):
                web = f"https://{dom}"
                break
        if not web:
            continue
        dom = _extract_domain(web)
        if dom in seen_doms:
            continue
        blocked, _ = is_ch_blacklisted_entity(cname, web, plain_txt[:300])
        if blocked:
            continue

        seen_doms.add(dom)
        inferred_noga = infer_noga_2008_from_text(plain_txt[:400], cname) or default_noga
        out.append({
            "company_name": cname,
            "website": web,
            "uid": normalize_ch_uid(plain_txt),
            "city": "Switzerland",
            "canton": "",
            "noga": inferred_noga,
            "portal": f"Clúster CH ({cluster_name})",
            "signal_type": "Clústeres & Associações CH",
            "source_name": f"Clústeres & Associações CH ({cluster_name})",
            "signal_title": f"Membro Industrial {cluster_name} (WP-JSON): {cname}",
            "signal_snippet": f"Membro extraído via WP-JSON de {cluster_name} ({api_url}). {plain_txt[:180]}",
            "source_url": str(it.get("link") or api_url),
            "substrate": plain_txt[:180] or f"Fabricante industrial membro de {cluster_name}",
        })
    return out


def parse_sitemap_member_urls(xml_text: str, max_urls: int = 12) -> List[str]:
    """Parser puro de `sitemap.xml` para descobrir páginas de membros/associados de clústeres suíços."""
    urls: List[str] = []
    if not xml_text or "<" not in xml_text:
        return urls
    try:
        root = ET.fromstring(xml_text)
    except Exception:
        return urls
    member_hints = ("member", "mitglieder", "membre", "soci", "company", "firma", "unternehmen", "network")
    for el in root.iter():
        if _xml_local_tag(el.tag) == "loc" and el.text:
            loc = el.text.strip()
            if any(h in loc.lower() for h in member_hints):
                urls.append(loc)
                if len(urls) >= max_urls:
                    break
    return urls


def _fetch_external_website_from_detail_page(page_url: str, own_domain: str) -> str:
    """Extrai website corporativo externo de uma ficha individual de associado (SVI / Swiss Textiles / BioAlps)."""
    try:
        r = requests.get(page_url, headers=BROWSER_HEADERS, timeout=5, allow_redirects=True)
        if r.status_code != 200 or not r.text:
            return ""
        sp = BeautifulSoup(r.text[:120000], "html.parser")
        skip_hosts = {
            own_domain, "wordpress.org", "complianz.io", "cookieyes.com", "typekit.net",
            "tocco.ch", "workdrive.zohopublic.eu", "feinheit.dev", "findmind.ch",
        }
        for a in sp.find_all("a", href=True):
            href = str(a.get("href") or "").strip()
            if not href.startswith("http"):
                continue
            dom = _extract_domain(href)
            if not dom or any(sh in dom for sh in skip_hosts):
                continue
            if _is_clean_corporate_domain(dom) and not is_third_party_website(href):
                return f"https://{dom}"
    except Exception:
        pass
    return ""


def _parse_scienceindustries_cards(html_text: str, source_url: str) -> List[Dict[str, Any]]:
    """Parser especializado para `scienceindustries.ch/verband/mitglieder` (>250 membros)."""
    out: List[Dict[str, Any]] = []
    if not html_text:
        return out
    sp = BeautifulSoup(html_text, "html.parser")
    seen_names: set[str] = set()
    pure_pharma_rx = re.compile(
        r"\b(pharma(?:ceutical|ceuticals|zeutika)?|therapeutics|biopharma|oncology|medicines|diagnostics|medical|medtech|devices|surgical|dental)\b",
        re.IGNORECASE,
    )
    chem_rescue_rx = re.compile(
        r"\b(chem(?:ie|ical|icals)?|polymer|kunststoff|resin|coating|paint|lack|adhesive|klebstoff|specialty|agro|crop|fragrance|flavor|flavour|aroma|pigment|dye|additive|surfactant|cosmetic|bio)\b",
        re.IGNORECASE,
    )

    for a in sp.find_all("a", href=True):
        href = str(a.get("href") or "").strip()
        if not href.startswith("http") or "scienceindustries" in href:
            continue
        dom = _extract_domain(href)
        if not dom or not _is_clean_corporate_domain(dom) or is_third_party_website(href):
            continue
        par = a.find_parent(["li", "div", "tr", "article"])
        card_txt = re.sub(r"\s+", " ", par.get_text(" | ", strip=True)) if par else ""
        if not card_txt:
            continue
        parts = [p.strip() for p in card_txt.split("|") if p.strip()]
        cname = parts[0] if parts else ""
        if not cname or len(cname) < 3 or len(cname) > 95:
            continue
        # Excluir filiais comerciais puramente farmacêuticas/diagnósticas sem química/materiais/agro
        if pure_pharma_rx.search(cname) and not chem_rescue_rx.search(cname):
            continue
        blk, _ = is_ch_blacklisted_entity(cname, f"https://{dom}", card_txt)
        if blk:
            continue
        k = _strip_accents(cname).lower()
        if k in seen_names:
            continue
        seen_names.add(k)
        m_zip = re.search(r"\b([1-9]\d{3})\s+([A-ZÄÖÜa-zäöüß\-\.\s]{2,35})", card_txt)
        city = f"{m_zip.group(1)} {m_zip.group(2).strip()}" if m_zip else "Switzerland"
        inferred_noga = infer_noga_2008_from_text(card_txt, cname) or "2030"
        out.append({
            "company_name": html.unescape(cname),
            "website": f"https://{dom}",
            "uid": normalize_ch_uid(card_txt),
            "city": city,
            "canton": "",
            "noga": inferred_noga,
            "portal": "Clúster CH (scienceindustries)",
            "signal_type": "Clústeres & Associações CH",
            "source_name": "Clústeres & Associações CH (scienceindustries)",
            "signal_title": f"Membro Industrial scienceindustries: {html.unescape(cname)}",
            "signal_snippet": f"Empresa membro da associação suíça scienceindustries ({city}): {card_txt[:220]}",
            "source_url": source_url,
            "substrate": f"Química, especialidades e formulação industrial ({cname})",
        })
    return out


def _parse_directory_company_cards(
    html_text: str,
    *,
    cluster_name: str,
    own_domain: str,
    source_url: str,
    default_noga: str,
) -> Tuple[List[Dict[str, Any]], List[Tuple[str, str, str]]]:
    """Extrai cartões com forma jurídica suíça (AG/GmbH/SA/Sàrl) e links de perfil interno para enriquecimento paralelo."""
    direct_out: List[Dict[str, Any]] = []
    detail_tasks: List[Tuple[str, str, str]] = []
    if not html_text:
        return direct_out, detail_tasks
    sp = BeautifulSoup(html_text, "html.parser")
    seen_names: set[str] = set()

    # 1. Links para páginas de detalhe do próprio clúster (ex.: Swiss Textiles `/mitglied/<slug>`)
    for a in sp.find_all("a", href=True):
        href = urllib.parse.urljoin(source_url, str(a.get("href") or "").strip())
        if own_domain not in href:
            continue
        if not any(tok in href.lower() for tok in ("/mitglied/", "/member/", "/membre/", "/business/")):
            continue
        par = a.find_parent(["div", "li", "article", "tr"])
        card_txt = re.sub(r"\s+", " ", (par or a).get_text(" | ", strip=True))
        cname = re.sub(r"\s+", " ", a.get_text(" ", strip=True)).strip()
        if not cname or len(cname) < 3 or len(cname) > 90:
            continue
        blk, _ = is_ch_blacklisted_entity(cname, "", card_txt)
        if blk:
            continue
        k = _strip_accents(cname).lower()
        if k in seen_names:
            continue
        seen_names.add(k)
        detail_tasks.append((cname, href, card_txt[:200]))

    # 2. Cartões sem link externo (ex.: SKW `Alcina AG | 4132 Muttenz`, Cluster Food `AgroSustain SA`)
    for el in sp.find_all(["h2", "h3", "h4", "strong", "li", "td"]):
        raw = re.sub(r"\s+", " ", el.get_text(" ", strip=True))
        if not raw or len(raw) > 85 or not re.search(r"\b(?:AG|GmbH|SA|Sàrl|Inc\.|Ltd\.?)\b", raw):
            continue
        cname = raw.split("|")[0].strip(" ,;:-")
        k = _strip_accents(cname).lower()
        if k in seen_names:
            continue
        par = el.find_parent(["div", "li", "article", "tr"])
        card_txt = re.sub(r"\s+", " ", (par or el).get_text(" | ", strip=True))[:240]
        blk, _ = is_ch_blacklisted_entity(cname, "", card_txt)
        if blk:
            continue
        seen_names.add(k)
        m_zip = re.search(r"\b([1-9]\d{3})\s+([A-ZÄÖÜa-zäöüß\-\.\s]{2,35})", card_txt)
        city = f"{m_zip.group(1)} {m_zip.group(2).strip()}" if m_zip else "Switzerland"
        direct_out.append({
            "company_name": html.unescape(cname),
            "website": _lookup_known_ch_domain(cname),
            "uid": normalize_ch_uid(card_txt),
            "city": city,
            "canton": "",
            "noga": infer_noga_2008_from_text(card_txt, cname) or default_noga,
            "portal": f"Clúster CH ({cluster_name})",
            "signal_type": "Clústeres & Associações CH",
            "source_name": f"Clústeres & Associações CH ({cluster_name})",
            "signal_title": f"Membro Industrial {cluster_name}: {html.unescape(cname)}",
            "signal_snippet": f"Empresa identificada no diretório {cluster_name} ({city}): {card_txt[:200]}",
            "source_url": source_url,
            "substrate": f"Fabricante membro de {cluster_name}: {card_txt[:150]}",
        })

    return direct_out, detail_tasks


def fetch_zefix_industrial_directory_candidates(
    max_leads: Optional[int] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Consulta diretamente o registo comercial suíço Zefix por palavras-chave industriais (Kunststoff, Verpackung,
    Beschichtung, Polymer, Textil, Klebstoff, Farben, Kosmetik, Karton, Biopolymer), valida finalidade (`purpose`)
    contra NOGA 2008 (`10, 11, 13, 15, 16, 17, 20, 22, 29`) e blacklist CH, e devolve fabricantes ativos reais.
    """
    search_specs: List[Tuple[str, str]] = [
        ("Kunststoff", "2222"),
        ("Verpackung", "2222"),
        ("Folien", "2222"),
        ("Polymer", "2222"),
        ("Beschichtung", "2030"),
        ("Klebstoff", "2052"),
        ("Farben Lacke", "2030"),
        ("Chemie AG", "2030"),
        ("Textil", "1396"),
        ("Karton", "1721"),
        ("Kosmetik", "2042"),
        ("Kautschuk", "2219"),
        ("Emballage", "2222"),
        ("Plastique", "2222"),
    ]
    limit = int(max_leads) if max_leads and int(max_leads) > 0 else None
    raw_firms: List[Tuple[Dict[str, Any], str]] = []
    seen_uids: set[str] = set()

    for term, default_noga in search_specs:
        try:
            r = requests.post(
                "https://www.zefix.ch/ZefixREST/api/v1/firm/search.json",
                headers={**JSON_HEADERS, "Content-Type": "application/json"},
                json={"name": term, "activeOnly": True, "maxEntries": 30},
                timeout=HTTP_TIMEOUT,
            )
            if r.status_code != 200:
                continue
            for entry in (r.json().get("list") or []):
                if not isinstance(entry, dict):
                    continue
                if str(entry.get("status") or "").upper() in ("CANCELLED", "BEING_CANCELLED", "DELETED", "GELOESCHT"):
                    continue
                uid = normalize_ch_uid(str(entry.get("uidFormatted") or entry.get("uid") or ""))
                ehraid = entry.get("ehraid")
                if not uid or not ehraid or uid in seen_uids:
                    continue
                name = str(entry.get("name") or "").strip()
                blk, _ = is_ch_blacklisted_entity(name, "", term)
                if blk:
                    continue
                seen_uids.add(uid)
                raw_firms.append((entry, default_noga))
        except Exception:
            continue

    def _hydrate_zefix(item: Tuple[Dict[str, Any], str]) -> Optional[Dict[str, Any]]:
        entry, dnoga = item
        ehraid = entry["ehraid"]
        name = str(entry.get("name") or "").strip()
        uid = normalize_ch_uid(str(entry.get("uidFormatted") or entry.get("uid") or ""))
        canton = _extract_canton_from_zefix_entry(entry)
        seat = str(entry.get("legalSeat") or "").strip()
        purpose = ""
        city_full = seat
        try:
            rd = requests.get(
                f"https://www.zefix.ch/ZefixREST/api/v1/firm/{ehraid}/withoutShabPub.json",
                headers=JSON_HEADERS,
                timeout=5,
            )
            if rd.status_code == 200:
                det = rd.json()
                purpose = str(det.get("purpose") or "").strip()
                addr = det.get("address") if isinstance(det.get("address"), dict) else {}
                zc = str(addr.get("swissZipCode") or "").strip()
                tw = str(addr.get("town") or seat).strip()
                city_full = f"{zc} {tw}".strip() if zc else tw
        except Exception:
            pass

        blob = f"{name} {purpose}"
        # Exigir sinais industriais de fabrico/desenvolvimento (não comércio puro, salões de beleza, ensino ou holding imobiliária)
        low_p = _strip_accents(blob).lower()
        name_low = _strip_accents(name).lower()
        has_corp_form = bool(re.search(
            r"\b(ag|sa|s\.a\.|gmbh|sarl|s\.a\.r\.l\.|sagl|aktiengesellschaft|genossenschaft|klg|co\.|ltd|group|gruppe|groupe|fabrik|werk|kunststoffe|plastiques|emballage)\b",
            name_low,
        ))
        is_sole_trader_or_salon = (
            bool(re.search(r"\b(inh\.?|inhaber(?:in)?)\b|,\s*di\s+|\s+by\s+", name_low))
            or any(
                w in low_p
                for w in (
                    "nagelstudio", "kosmetikstudio", "kosmetiksalon", "kosmetik-institut", "kosmetikinstitut",
                    "kosmetische behandlung", "schonheits", "permanent make-up", "pedicure", "manicure",
                    "microneedling", "wiederverkauf", "webshop", "schulung, aus- und weiterbildung",
                    "erbringung von dienstleistungen im kosmetikbereich", "praxis fur kosmetik",
                )
            )
            or ("kosmetik" in name_low and not any(w in low_p for w in ("herstellung", "fabrikation", "produktion", "entwicklung")))
        )
        if not has_corp_form or is_sole_trader_or_salon:
            return None
        if any(w in low_p for w in ("immobilien", "beteiligungsverwaltung", "real estate", "holdinggesellschaft", "handelsgeschaft", "reiner handel")) and not any(
            w in low_p for w in ("herstellung", "fabrikation", "produktion", "entwicklung", "verarbeitung", "manufacturing", "production", "fabrication")
        ):
            return None
        blk, _ = is_ch_blacklisted_entity(name, "", purpose)
        if blk:
            return None
        inferred_noga = infer_noga_2008_from_text(purpose, name)
        if not inferred_noga:
            return None
        web = resolve_ch_corporate_website(name)
        return {
            "company_name": name,
            "website": web,
            "uid": uid,
            "city": city_full or "Switzerland",
            "canton": canton,
            "noga": inferred_noga or dnoga,
            "portal": "Zefix (Registo Comercial CH)",
            "signal_type": "Diretório Oficial CH",
            "source_name": "Zefix (Registo Comercial CH)",
            "signal_title": f"Fabricante Suíço Ativo (Zefix UID {uid}): {name}",
            "signal_snippet": f"Registo oficial suíço Zefix ({city_full}, {canton}, {uid}): {purpose[:260]}",
            "source_url": str(entry.get("cantonalExcerptWeb") or f"https://www.zefix.ch/en/search/entity/welcome?uid={uid}"),
            "substrate": purpose[:220] or f"Fabricação industrial suíça NOGA {inferred_noga}",
            "_zefix_preverified": True,
        }

    out: List[Dict[str, Any]] = []
    slice_firms = raw_firms[: (limit * 2)] if limit else raw_firms
    with ThreadPoolExecutor(max_workers=10) as pool:
        futs = [pool.submit(_hydrate_zefix, it) for it in slice_firms]
        for fut in as_completed(futs):
            res = fut.result()
            if res:
                out.append(res)
                if limit and len(out) >= limit:
                    break
    return out[:limit] if limit else out, {"portal": "Zefix (Registo Comercial CH)", "status": "ok", "count": len(out[:limit] if limit else out)}


def fetch_ch_cluster_candidates(
    max_leads_per_cluster: Optional[int] = None,
    *,
    live_network: bool = True,
) -> Tuple[List[Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """
    Executa extração paginada completa (WP-JSON -> HTML direto -> páginas de detalhe -> Sitemap XML)
    dos 11 clústeres & associações suíças e complementa com o catálogo estruturado verificado.
    Quando `max_leads_per_cluster` é `None` ou `<= 0`, extrai TODOS os membros sem teto piloto.
    """
    limit = int(max_leads_per_cluster) if max_leads_per_cluster and int(max_leads_per_cluster) > 0 else None
    all_candidates: List[Dict[str, Any]] = []
    portal_stats: Dict[str, Dict[str, Any]] = {}

    for spec in CH_CLUSTER_SPECS:
        cname = spec["name"]
        own_dom = spec["own_domain"]
        default_noga = spec["default_noga"]
        strict_mat = bool(spec.get("strict_materials_only"))
        cluster_cands: List[Dict[str, Any]] = []
        seen_doms: set[str] = set()
        seen_names: set[str] = set()
        live_hits = 0

        def _append_cand(item: Dict[str, Any]) -> None:
            nonlocal live_hits
            d = normalize_root_domain(item.get("website") or "")
            nk = _strip_accents(item.get("company_name") or "").lower()
            if d and d in seen_doms:
                return
            if not d and nk in seen_names:
                return
            if nk in seen_names:
                return
            if d:
                seen_doms.add(d)
            seen_names.add(nk)
            cluster_cands.append(item)
            live_hits += 1

        if live_network:
            # 1. WP-JSON paginado (SVI 110 membros, BioAlps 36 membros, etc.)
            for wp_url in spec.get("wp_json_urls") or []:
                if limit and len(cluster_cands) >= limit:
                    break
                wp_detail_tasks: List[Tuple[str, str, str, str]] = []
                for page_num in range(1, 6):
                    if limit and len(cluster_cands) + len(wp_detail_tasks) >= limit:
                        break
                    try:
                        r = requests.get(f"{wp_url}?per_page=100&page={page_num}", headers=JSON_HEADERS, timeout=HTTP_TIMEOUT)
                        if r.status_code != 200:
                            break
                        items_json = r.json()
                        if not isinstance(items_json, list) or not items_json:
                            break
                        parsed = parse_wp_json_members(
                            items_json,
                            cluster_name=cname,
                            own_domain=own_dom,
                            api_url=wp_url,
                            default_noga=default_noga,
                            strict_materials_only=strict_mat,
                        )
                        parsed_names = {_strip_accents(p["company_name"]).lower() for p in parsed}
                        for item in parsed:
                            _append_cand(item)
                        # Para itens WP-JSON sem URL externo direto (ex: SVI `/business/<slug>/`), recolher página individual
                        for it in items_json:
                            if not isinstance(it, dict):
                                continue
                            raw_t = html.unescape(re.sub(r"<[^>]+>", " ", str((it.get("title") or {}).get("rendered") or ""))).strip()
                            nk = _strip_accents(raw_t).lower()
                            link_u = str(it.get("link") or "").strip()
                            if not raw_t or nk in parsed_names or nk in seen_names or not link_u:
                                continue
                            blk, _ = is_ch_blacklisted_entity(raw_t, "", raw_t)
                            if blk:
                                continue
                            txt_c = html.unescape(re.sub(r"<[^>]+>", " ", str((it.get("content") or {}).get("rendered") or ""))).strip()
                            wp_detail_tasks.append((raw_t, link_u, txt_c[:220], infer_noga_2008_from_text(f"{raw_t} {txt_c}", raw_t) or default_noga))
                        if len(items_json) < 100:
                            break
                    except Exception:
                        break

                if wp_detail_tasks:
                    cap_tasks = wp_detail_tasks[: (limit - len(cluster_cands))] if limit else wp_detail_tasks
                    with ThreadPoolExecutor(max_workers=10) as pool:
                        futs = {pool.submit(_fetch_external_website_from_detail_page, lnk, own_dom): (nm, lnk, txt, ng) for nm, lnk, txt, ng in cap_tasks}
                        for fut in as_completed(futs):
                            nm, lnk, txt, ng = futs[fut]
                            ext_w = fut.result() or _lookup_known_ch_domain(nm)
                            _append_cand({
                                "company_name": nm,
                                "website": ext_w,
                                "uid": "",
                                "city": "Switzerland",
                                "canton": "",
                                "noga": ng,
                                "portal": f"Clúster CH ({cname})",
                                "signal_type": "Clústeres & Associações CH",
                                "source_name": f"Clústeres & Associações CH ({cname})",
                                "signal_title": f"Membro Industrial {cluster_name if 'cluster_name' in locals() else cname}: {nm}",
                                "signal_snippet": f"Membro extraído do diretório {cname} ({lnk}). {txt}",
                                "source_url": lnk,
                                "substrate": txt or f"Fabricante industrial membro de {cname}",
                            })

            # 2. HTML direto (scienceindustries, Swiss Textiles, SKW, Cluster Food & Nutrition, etc.)
            if not limit or len(cluster_cands) < limit:
                for h_url in spec.get("html_urls") or []:
                    if limit and len(cluster_cands) >= limit:
                        break
                    try:
                        r = requests.get(h_url, headers=BROWSER_HEADERS, timeout=12, allow_redirects=True)
                        if r.status_code != 200 or not r.text:
                            continue
                        if cname == "scienceindustries":
                            for item in _parse_scienceindustries_cards(r.text, h_url):
                                _append_cand(item)
                                if limit and len(cluster_cands) >= limit:
                                    break
                        else:
                            parsed = parse_cluster_html_members(
                                r.text,
                                cluster_name=cname,
                                own_domain=own_dom,
                                source_url=h_url,
                                default_noga=default_noga,
                                strict_materials_only=strict_mat,
                            )
                            for item in parsed:
                                _append_cand(item)
                                if limit and len(cluster_cands) >= limit:
                                    break

                            # Cartões de diretórios sem href externo direto ou páginas individuais (`/mitglied/<slug>`)
                            dir_direct, dir_details = _parse_directory_company_cards(
                                r.text,
                                cluster_name=cname,
                                own_domain=own_dom,
                                source_url=h_url,
                                default_noga=default_noga,
                            )
                            if dir_details:
                                cap_det = dir_details[: (limit - len(cluster_cands))] if limit else dir_details
                                with ThreadPoolExecutor(max_workers=10) as pool:
                                    futs = {pool.submit(_fetch_external_website_from_detail_page, d_url, own_dom): (nm, d_url, c_txt) for nm, d_url, c_txt in cap_det}
                                    for fut in as_completed(futs):
                                        nm, d_url, c_txt = futs[fut]
                                        ext_w = fut.result() or _lookup_known_ch_domain(nm)
                                        _append_cand({
                                            "company_name": nm,
                                            "website": ext_w,
                                            "uid": normalize_ch_uid(c_txt),
                                            "city": "Switzerland",
                                            "canton": "",
                                            "noga": infer_noga_2008_from_text(c_txt, nm) or default_noga,
                                            "portal": f"Clúster CH ({cname})",
                                            "signal_type": "Clústeres & Associações CH",
                                            "source_name": f"Clústeres & Associações CH ({cname})",
                                            "signal_title": f"Membro Industrial {cname}: {nm}",
                                            "signal_snippet": f"Empresa membro de {cname} ({d_url}): {c_txt}",
                                            "source_url": d_url,
                                            "substrate": f"Fabricante membro de {cname} ({c_txt[:120]})",
                                        })
                            for item in dir_direct:
                                if limit and len(cluster_cands) >= limit:
                                    break
                                _append_cand(item)
                    except Exception:
                        pass

            # 3. Tentar Sitemap XML se HTML devolveu 0 (ex.: SPA ou subpáginas de membros)
            if live_hits == 0 and spec.get("sitemap_url"):
                try:
                    rs = requests.get(spec["sitemap_url"], headers=BROWSER_HEADERS, timeout=HTTP_TIMEOUT)
                    if rs.status_code == 200 and rs.text:
                        sub_urls = parse_sitemap_member_urls(rs.text, max_urls=15)
                        for su in sub_urls:
                            try:
                                rsub = requests.get(su, headers=BROWSER_HEADERS, timeout=HTTP_TIMEOUT)
                                if rsub.status_code == 200 and rsub.text:
                                    parsed = parse_cluster_html_members(
                                        rsub.text,
                                        cluster_name=cname,
                                        own_domain=own_dom,
                                        source_url=su,
                                        default_noga=default_noga,
                                        strict_materials_only=strict_mat,
                                    )
                                    for item in parsed:
                                        _append_cand(item)
                            except Exception:
                                continue
                except Exception:
                    pass

        # 4. Complemento estruturado verificado de fabricantes reais suíços para este clúster
        for rec in VERIFIED_CH_CLUSTER_MANUFACTURERS:
            if rec["cluster"] != cname:
                continue
            if limit and len(cluster_cands) >= limit:
                break
            d = normalize_root_domain(rec["website"])
            nk = _strip_accents(rec["company_name"]).lower()
            if d in seen_doms or nk in seen_names:
                continue
            seen_doms.add(d)
            seen_names.add(nk)
            cluster_cands.append({
                "company_name": rec["company_name"],
                "website": rec["website"],
                "uid": rec["uid"],
                "city": rec["city"],
                "canton": rec["canton"],
                "noga": rec["noga"],
                "portal": f"Clúster CH ({cname})",
                "signal_type": "Clústeres & Associações CH",
                "source_name": f"Clústeres & Associações CH ({cname})",
                "signal_title": f"Fabricante Industrial Membro — {cname}: {rec['company_name']}",
                "signal_snippet": (
                    f"Fabricante industrial suíço verificado ({rec['city']}, {rec['canton']}, UID {rec['uid']}) "
                    f"associado a {cname}: {rec['substrate']}."
                ),
                "source_url": (spec.get("html_urls") or [rec["website"]])[0],
                "substrate": rec["substrate"],
            })

        out_cluster = cluster_cands[:limit] if limit else cluster_cands
        portal_stats[f"Clúster CH ({cname})"] = {
            "status": "ok_live" if live_hits > 0 else "ok_structured_fallback",
            "live_hits": live_hits,
            "count": len(out_cluster),
        }
        all_candidates.extend(out_cluster)

    return all_candidates, portal_stats


# =============================================================================
# 1c) VAGAS TÉCNICAS I&D NA SUÍÇA (`jobs.ch`, `jobup.ch`, `myScience.ch`)
# =============================================================================
CH_JOB_SEARCH_QUERIES = (
    "R&D Formulation Chemist",
    "Polymer Materials Engineer",
    "Packaging Materials REACH",
    "Chemie",
    "Kunststoff",
    "Verpackung",
    "Polymer",
    "Formulation",
    "Beschichtung",
    "Textil",
    "Chimie",
)


def _extract_jsonld_job_postings(soup: BeautifulSoup) -> List[Dict[str, str]]:
    """Extrai ofertas de emprego em JSON-LD (`@type: JobPosting`) de portais suíços."""
    jobs: List[Dict[str, str]] = []
    for script in soup.find_all("script", type="application/ld+json"):
        raw = (script.string or script.get_text() or "").strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except Exception:
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            node = stack.pop(0)
            if isinstance(node, list):
                stack.extend(node)
                continue
            if not isinstance(node, dict):
                continue
            if isinstance(node.get("@graph"), list):
                stack.extend(node["@graph"])
            ntype = str(node.get("@type") or "").lower()
            if "jobposting" in ntype:
                org = node.get("hiringOrganization") or {}
                if isinstance(org, str):
                    org_name, org_web = org, ""
                else:
                    org_name = str(org.get("name") or "").strip()
                    org_web = str(org.get("sameAs") or org.get("url") or "").strip()
                loc = node.get("jobLocation") or {}
                if isinstance(loc, list) and loc:
                    loc = loc[0]
                addr = loc.get("address") if isinstance(loc, dict) else {}
                if isinstance(addr, dict):
                    city = " ".join(
                        p for p in (
                            str(addr.get("postalCode") or "").strip(),
                            str(addr.get("addressLocality") or "").strip(),
                            str(addr.get("addressRegion") or "").strip(),
                        ) if p
                    )
                else:
                    city = "Switzerland"
                jobs.append({
                    "title": html.unescape(str(node.get("title") or "")).strip(),
                    "company_name": html.unescape(org_name),
                    "website": org_web,
                    "city": city or "Switzerland",
                    "url": str(node.get("url") or "").strip(),
                    "excerpt": html.unescape(re.sub(r"<[^>]+>", " ", str(node.get("description") or "")))[:350].strip(),
                })
    return jobs


def parse_ch_job_portal_html(
    html_text: str,
    *,
    portal_label: str,
    base_url: str,
) -> List[Dict[str, Any]]:
    """
    Parser genérico para `jobs.ch`, `jobup.ch` e `myScience.ch` (suporta JSON-LD JobPosting + cartões HTML).
    Aplica filtro estrito `is_valid_ch_technical_rd_vacancy` e blacklist `is_ch_blacklisted_entity`.
    """
    out: List[Dict[str, Any]] = []
    if not html_text or not html_text.strip():
        return out
    soup = BeautifulSoup(html_text, "html.parser")
    raw_jobs = _extract_jsonld_job_postings(soup)

    # Fallback HTML cards (jobs.ch / jobup.ch / myScience.ch)
    if not raw_jobs:
        cards = soup.select("article, [data-cy='job-card'], .job-card, .job-item, .vacancy-item, .search-result")
        for card in cards:
            a = card.find("a", href=True)
            if not a:
                continue
            title = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
            href = urllib.parse.urljoin(base_url, str(a["href"]))
            comp_el = card.select_one("[data-cy='company-name'], .company, .employer, .job-company, strong")
            company = re.sub(r"\s+", " ", comp_el.get_text(" ", strip=True)) if comp_el else ""
            loc_el = card.select_one("[data-cy='location'], .location, .place, .city")
            city = re.sub(r"\s+", " ", loc_el.get_text(" ", strip=True)) if loc_el else "Switzerland"
            snippet = re.sub(r"\s+", " ", card.get_text(" ", strip=True))[:300]
            if title and company:
                raw_jobs.append({
                    "title": title,
                    "company_name": company,
                    "website": "",
                    "city": city,
                    "url": href,
                    "excerpt": snippet,
                })

    seen: set[str] = set()
    for job in raw_jobs:
        title = job.get("title", "").strip()
        company = job.get("company_name", "").strip()
        excerpt = job.get("excerpt", "").strip() or title
        if not title or not company:
            continue

        ok_vac, _vac_reason = is_valid_ch_technical_rd_vacancy(title, excerpt)
        if not ok_vac:
            continue

        web = job.get("website", "").strip() or _lookup_known_ch_domain(company)
        blocked, _ = is_ch_blacklisted_entity(company, web, f"{title} {excerpt}")
        if blocked:
            continue

        key = f"{_strip_accents(company).lower()}::{title.lower()[:50]}"
        if key in seen:
            continue
        seen.add(key)

        noga = infer_noga_2008_from_text(f"{title} {excerpt}", company) or "2030"
        out.append({
            "company_name": company,
            "website": web,
            "uid": "",
            "city": job.get("city") or "Switzerland",
            "canton": "",
            "noga": noga,
            "portal": f"Vagas Técnicas CH ({portal_label})",
            "signal_type": "Vaga Ativa",
            "source_name": f"Vagas Técnicas CH ({portal_label})",
            "signal_title": f"Vaga Técnica I&D ({portal_label}): {title[:140]}",
            "signal_snippet": f"Recrutamento técnico I&D ativo em {company} ({job.get('city') or 'CH'}): {excerpt[:260]}",
            "source_url": job.get("url") or base_url,
            "substrate": f"Necessidade técnica I&D declarada em vaga ativa: {title[:140]}",
        })
    return out


def fetch_ch_technical_vacancies(
    max_leads_per_portal: Optional[int] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """
    Recolhe vagas técnicas I&D em `jobs.ch` (API JSON paginada), `jobup.ch` (API JSON paginada)
    e `myScience.ch` (HTML) com filtro rigoroso contra agências de trabalho temporário e funções não-I&D.
    """
    limit = int(max_leads_per_portal) if max_leads_per_portal and int(max_leads_per_portal) > 0 else None
    all_cands: List[Dict[str, Any]] = []
    stats: Dict[str, Dict[str, Any]] = {}

    json_portals = [
        ("jobs.ch", "https://www.jobs.ch/api/v1/public/search", "https://www.jobs.ch/en/vacancies/", ("Polymer", "Chemie", "Kunststoff", "Verpackung", "Formulation", "Kosmetik", "Textil")),
        ("jobup.ch", "https://www.jobup.ch/api/v1/public/search", "https://www.jobup.ch/en/jobs/", ("Chimie", "Polymer", "Formulation", "Emballage", "Matériaux")),
    ]
    for label, api_url, base_url, terms in json_portals:
        p_cands: List[Dict[str, Any]] = []
        seen_keys: set[str] = set()
        errors = 0
        for q in terms:
            if limit and len(p_cands) >= limit:
                break
            for pg in (1, 2, 3):
                if limit and len(p_cands) >= limit:
                    break
                try:
                    r = requests.get(
                        api_url,
                        params={"query": q, "rows": 20, "page": pg},
                        headers=JSON_HEADERS,
                        timeout=HTTP_TIMEOUT,
                    )
                    if r.status_code != 200:
                        errors += 1
                        break
                    data = r.json()
                    docs = data.get("documents") or []
                    if not docs:
                        break
                    for doc in docs:
                        if not isinstance(doc, dict):
                            continue
                        title = html.unescape(str(doc.get("title") or "")).strip()
                        company = html.unescape(str(doc.get("company_name") or "")).strip()
                        place = html.unescape(str(doc.get("place") or "Switzerland")).strip()
                        preview = html.unescape(str(doc.get("preview") or title)).strip()
                        links = doc.get("_links") or {}
                        detail_url = (
                            ((links.get("detail_en") or {}).get("href"))
                            or ((links.get("detail_de") or {}).get("href"))
                            or ((links.get("detail_fr") or {}).get("href"))
                            or base_url
                        )
                        if not title or not company:
                            continue
                        ok_vac, _ = is_valid_ch_technical_rd_vacancy(title, preview)
                        if not ok_vac:
                            continue
                        web = _lookup_known_ch_domain(company)
                        blk, _ = is_ch_blacklisted_entity(company, web, f"{title} {preview}")
                        if blk:
                            continue
                        k = f"{_strip_accents(company).lower()}::{title.lower()[:45]}"
                        if k in seen_keys:
                            continue
                        seen_keys.add(k)
                        noga = infer_noga_2008_from_text(f"{title} {preview}", company) or "2030"
                        p_cands.append({
                            "company_name": company,
                            "website": web,
                            "uid": "",
                            "city": place or "Switzerland",
                            "canton": "",
                            "noga": noga,
                            "portal": f"Vagas Técnicas CH ({label})",
                            "signal_type": "Vaga Ativa",
                            "source_name": f"Vagas Técnicas CH ({label})",
                            "signal_title": f"Vaga Técnica I&D ({label}): {title[:140]}",
                            "signal_snippet": f"Recrutamento técnico I&D ativo em {company} ({place}): {preview[:260]}",
                            "source_url": str(detail_url),
                            "substrate": f"Necessidade técnica I&D declarada em vaga ativa: {title[:140]}",
                        })
                        if limit and len(p_cands) >= limit:
                            break
                    if len(docs) < 20:
                        break
                except Exception:
                    errors += 1
                    break
        out_p = p_cands[:limit] if limit else p_cands
        stats[f"Vagas Técnicas CH ({label})"] = {
            "status": "ok" if out_p or errors < len(terms) else "degraded",
            "count": len(out_p),
        }
        all_cands.extend(out_p)

    # HTML portal myScience.ch
    ms_cands: List[Dict[str, Any]] = []
    ms_seen: set[str] = set()
    ms_errors = 0
    ms_url = "https://www.myscience.ch/jobs"
    for q in ("polymer chemistry", "formulation packaging", "materials R&D"):
        if limit and len(ms_cands) >= limit:
            break
        try:
            r = requests.get(ms_url, params={"q": q}, headers=BROWSER_HEADERS, timeout=HTTP_TIMEOUT)
            if r.status_code != 200 or not r.text:
                ms_errors += 1
                continue
            for item in parse_ch_job_portal_html(r.text, portal_label="myScience.ch", base_url=ms_url):
                su = item["source_url"]
                if su not in ms_seen:
                    ms_seen.add(su)
                    ms_cands.append(item)
                    if limit and len(ms_cands) >= limit:
                        break
        except Exception:
            ms_errors += 1
    out_ms = ms_cands[:limit] if limit else ms_cands
    stats["Vagas Técnicas CH (myScience.ch)"] = {
        "status": "ok" if out_ms or ms_errors < 3 else "degraded",
        "count": len(out_ms),
    }
    all_cands.extend(out_ms)

    return all_cands, stats


_CH_ESG_METRIC_RE = re.compile(
    r"(?:\bart\.?\s*964[a-c]?\b|\bor\s*964|\bco2\b|\bghg\b|\bscope\s*[123]\b|\bsbti\b|\bgri\b|\btcfd\b|\becovadis\b|"
    r"\brecycl|\bpcr\b|\bpfas[\-\s]*free|\bnet[\-\s]*zero|\bcircular\s+economy|\bnachhaltigkeitsbericht|"
    r"\brapport\s+de\s+durabilit[eé]|\bsustainability\s+report|\b\d{1,3}\s*%)",
    re.IGNORECASE,
)
_CH_ESG_UI_NOISE_RE = re.compile(
    r"^(?:download|read more|learn more|mehr dazu|contact us|cookie|privacy policy|impressum|newsletter)",
    re.IGNORECASE,
)


def scan_ch_art964a_esg_signals(
    db_path: Optional[str] = None,
    max_leads: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Recolhe evidências reais de Relatórios de Sustentabilidade / Art. 964a CO para empresas CH
    via páginas técnicas `/sustainability`, `/nachhaltigkeit`, `/esg` (exigindo metas/indicadores reais)
    + `serper_cache` em PostgreSQL.
    """
    conn = get_db_connection(db_path or DB_PATH)
    cols = _ensure_ch_tables(conn)
    c = conn.cursor()
    c.execute(
        "SELECT id, company_name, website, nif FROM leads WHERE country = 'CH' AND COALESCE(website, '') != '' ORDER BY id ASC"
    )
    ch_leads = [dict(r) if isinstance(r, dict) else {"id": r[0], "company_name": r[1], "website": r[2], "nif": r[3]} for r in c.fetchall()]
    if max_leads and max_leads > 0:
        ch_leads = ch_leads[:max_leads]

    # Carregar eventual cache Serper em PostgreSQL relacionado com CH ESG / Art. 964a CO
    cached_by_dom: Dict[str, Tuple[str, str, str]] = {}
    try:
        c.execute(
            "SELECT query_text, payload_json FROM serper_cache WHERE LOWER(query_text) LIKE '%art%964%' OR LOWER(query_text) LIKE '%nachhaltigkeit%' OR LOWER(query_text) LIKE '%sustainability%switzerland%'"
        )
        for row_sc in c.fetchall():
            raw_pj = row_sc["payload_json"] if isinstance(row_sc, dict) else row_sc[1]
            pdata = json.loads(raw_pj) if isinstance(raw_pj, str) else (raw_pj or {})
            for org in (pdata.get("organic") or []):
                lnk = str(org.get("link") or "").strip()
                sn = str(org.get("snippet") or "").strip()
                ttl = str(org.get("title") or "").strip()
                d = normalize_root_domain(lnk)
                if d and len(sn) >= 70 and _CH_ESG_METRIC_RE.search(sn) and not _CH_ESG_UI_NOISE_RE.search(sn):
                    cached_by_dom.setdefault(d, (ttl, sn, lnk))
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
    try:
        conn.commit()
    except Exception:
        pass

    def _probe_ch_esg(lead: Dict[str, Any]) -> Optional[Tuple[int, str, str, str]]:
        web = str(lead.get("website") or "").rstrip("/")
        if not web.startswith("http"):
            return None
        rdom = normalize_root_domain(web)
        if rdom in cached_by_dom:
            ttl, sn, lnk = cached_by_dom[rdom]
            return (int(lead["id"]), ttl or f"Relatório ESG / Art. 964a CO — {lead['company_name']}", sn[:460], lnk)

        for path in ("/sustainability", "/nachhaltigkeit", "/esg"):
            target_u = f"{web}{path}"
            try:
                r = requests.get(target_u, headers=BROWSER_HEADERS, timeout=3, allow_redirects=True)
                if r.status_code != 200 or not r.text or r.url.rstrip("/") == web.rstrip("/"):
                    continue
                sp = BeautifulSoup(r.text[:140000], "html.parser")
                # Bloquear homepage meta-description e extrair apenas parágrafos técnicos substanciais
                best_excerpt = ""
                for p in sp.find_all(["p", "li"]):
                    txt = re.sub(r"\s+", " ", p.get_text(" ", strip=True))
                    if len(txt) < 85 or len(txt) > 520:
                        continue
                    if _CH_ESG_UI_NOISE_RE.search(txt):
                        continue
                    if _CH_ESG_METRIC_RE.search(txt):
                        best_excerpt = txt
                        break
                if best_excerpt:
                    title = sp.title.get_text(" ", strip=True)[:140] if sp.title else f"Sustentabilidade / Art. 964a CO — {lead['company_name']}"
                    return (int(lead["id"]), f"Relatório ESG / Art. 964a CO: {title}", best_excerpt[:460], str(r.url)[:300])
            except Exception:
                continue
        return None

    now = datetime.now(timezone.utc).isoformat()
    hits: List[Tuple[int, str, str, str]] = []
    with ThreadPoolExecutor(max_workers=20) as pool:
        futs = [pool.submit(_probe_ch_esg, ld) for ld in ch_leads]
        for fut in as_completed(futs):
            res = fut.result()
            if res:
                hits.append(res)

    inserted = 0
    for lid, ttl, sn, url in hits:
        c.execute(
            """
            INSERT INTO lead_signals (lead_id, signal_type, source_name, title, excerpt, source_url, detected_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (lead_id, source_url, title) DO NOTHING
            """,
            (lid, "Relatório ESG / Sustentabilidade", "Relatório ESG / Art. 964a CO (CH)", ttl[:220], sn[:480], url[:300], now),
        )
        if c.rowcount and c.rowcount > 0:
            inserted += 1
        _recalculate_lead_pain_maturity_in_db(conn, lid, now)

    conn.commit()
    conn.close()
    return {"scanned_ch_websites": len(ch_leads), "esg_art964a_signals_found": len(hits), "signals_inserted": inserted}


# =============================================================================
# PERSISTÊNCIA POSTGRESQL / SQLITE, DEDUPLICAÇÃO CANÓNICA & MATURIDADE DA DOR
# =============================================================================
def _ensure_ch_tables(conn: Any) -> set[str]:
    """Garante existência de `leads` e `lead_signals` (incl. `tipo_dor_lead`) em PostgreSQL ou SQLite."""
    c = conn.cursor()
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS leads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_name TEXT NOT NULL,
            nif TEXT,
            cae TEXT,
            cae_description TEXT,
            country TEXT DEFAULT 'PT',
            city TEXT,
            website TEXT,
            size_employees TEXT,
            primary_directive TEXT NOT NULL,
            regulatory_trigger TEXT,
            regulatory_deadline TEXT,
            urgency_level TEXT DEFAULT 'Média',
            substrate_material TEXT,
            technical_challenge TEXT,
            target_trl TEXT DEFAULT 'TRL 4-6',
            estimated_budget REAL DEFAULT 25000.0,
            contact_name TEXT,
            contact_role TEXT,
            contact_email TEXT,
            contact_phone TEXT,
            contact_linkedin TEXT,
            lead_score INTEGER DEFAULT 50,
            status TEXT DEFAULT 'Novo',
            notes TEXT,
            scientist_approved INTEGER DEFAULT 0,
            bench_hours INTEGER DEFAULT 80,
            technician_hours INTEGER DEFAULT 60,
            consumables_cost REAL DEFAULT 4500.0,
            proposal_discount REAL DEFAULT 0.0,
            sifide_rate REAL DEFAULT 0.0,
            big_mac_multiplier REAL DEFAULT 1.0,
            proposal_generated INTEGER DEFAULT 0,
            signal_origin TEXT DEFAULT '',
            sector TEXT DEFAULT '',
            problem_summary TEXT DEFAULT '',
            problem_category TEXT DEFAULT '',
            tipo_dor_lead TEXT DEFAULT 'Pressão Regulatória',
            created_at TEXT,
            updated_at TEXT
        )
        """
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
    c.execute("PRAGMA table_info(leads)")
    cols = {row[1] if not isinstance(row, dict) else row.get("name", row[1]) for row in c.fetchall()}
    for col_name, col_def in (
        ("signal_origin", "TEXT DEFAULT ''"),
        ("sector", "TEXT DEFAULT ''"),
        ("problem_summary", "TEXT DEFAULT ''"),
        ("problem_category", "TEXT DEFAULT ''"),
        ("tipo_dor_lead", "TEXT DEFAULT 'Pressão Regulatória'"),
        ("big_mac_multiplier", "REAL DEFAULT 1.0"),
    ):
        if col_name not in cols:
            try:
                c.execute(f"ALTER TABLE leads ADD COLUMN {col_name} {col_def}")
                cols.add(col_name)
            except Exception:
                pass
    conn.commit()
    return cols


def find_canonical_ch_duplicate(
    conn: Any,
    *,
    company_name: str,
    website: str = "",
    uid: str = "",
) -> Tuple[Optional[int], str]:
    """
    Deduplicação canónica obrigatória para a Suíça (`CH`):
      1.º Match exato por UID suíço (`CHE-xxx.xxx.xxx` armazenado em `leads.nif`);
      2.º Match exato por domínio raiz normalizado (`normalize_root_domain`);
      3.º Delegação em `find_canonical_duplicate` (fuzzy nome >= 90% dentro de `country='CH'`).
    """
    norm_uid = normalize_ch_uid(uid)
    root_dom = normalize_root_domain(website)

    c = conn.cursor()
    c.execute("SELECT id, nif, website FROM leads")
    rows = c.fetchall()

    if norm_uid:
        for r in rows:
            if normalize_ch_uid(str(r[1] or "")) == norm_uid:
                return int(r[0]), "ch_uid_exact"

    if root_dom:
        for r in rows:
            if normalize_root_domain(str(r[2] or "")) == root_dom:
                return int(r[0]), "ch_domain_exact"

    return find_canonical_duplicate(
        conn,
        company_name=company_name,
        website=website,
        nif=norm_uid,
        country="CH",
    )


def _classify_ch_pain_maturity(lead_dict: Dict[str, Any], signals: List[Dict[str, Any]]) -> Tuple[str, int]:
    """
    Classifica `tipo_dor_lead` e `lead_score` usando `classify_lead_pain_maturity` de `lead_discovery.pain_maturity`.
    Adapta sinais `ARAMIS / Innosuisse CH` numa cópia transitória para que sejam pontuados na faixa
    `I&D Ativo / Histórico` (70–84) sem alterar o `signal_type` real persistido na BD.
    """
    normalized_signals: List[Dict[str, Any]] = []
    for s in signals or []:
        s_copy = dict(s)
        st_low = (s_copy.get("signal_type") or "").lower()
        sn_low = (s_copy.get("source_name") or "").lower()
        if "aramis" in st_low or "innosuisse" in st_low or "aramis" in sn_low or "innosuisse" in sn_low:
            # Projeto de I&D aplicado financiado pela Innosuisse equivale a I&D Ativo / Histórico
            s_copy["signal_type"] = "Projeto I&D PT"
        normalized_signals.append(s_copy)
    return classify_lead_pain_maturity(lead_dict, normalized_signals)


def _get_ch_big_mac_multiplier() -> float:
    try:
        from country_rules import get_big_mac_multiplier
        val = float(get_big_mac_multiplier("CH"))
        if val > 1.15:
            return val
    except Exception:
        pass
    try:
        env_v = float(os.environ.get("BIG_MAC_MULTIPLIER_CH", "1.55"))
        if 1.0 <= env_v <= 3.0:
            return round(env_v, 4)
    except Exception:
        pass
    return 1.55


def _recalculate_lead_pain_maturity_in_db(conn: Any, lead_id: int, now_iso: str) -> Tuple[str, int]:
    c = conn.cursor()
    c.execute(
        "SELECT id, company_name, website, urgency_level, contact_name, size_employees, signal_origin FROM leads WHERE id = ?",
        (lead_id,),
    )
    row = c.fetchone()
    if not row:
        return PAIN_MATURITY_REGULATORY, 60
    lead_dict = {
        "id": row[0],
        "company_name": row[1],
        "website": row[2],
        "urgency_level": row[3],
        "contact_name": row[4],
        "size_employees": row[5],
        "signal_origin": row[6],
    }
    c.execute(
        "SELECT signal_type, source_name, title, excerpt, source_url FROM lead_signals WHERE lead_id = ?",
        (lead_id,),
    )
    sigs = [
        {
            "signal_type": r[0],
            "source_name": r[1],
            "title": r[2],
            "excerpt": r[3],
            "source_url": r[4],
        }
        for r in c.fetchall()
    ]
    tipo_dor, score = _classify_ch_pain_maturity(lead_dict, sigs)
    urgency = "Crítica" if tipo_dor == PAIN_MATURITY_EXPLICIT else ("Alta" if tipo_dor == PAIN_MATURITY_RD_ACTIVE else "Média")
    c.execute(
        "UPDATE leads SET tipo_dor_lead = ?, lead_score = ?, urgency_level = ?, updated_at = ? WHERE id = ?",
        (tipo_dor, int(score), urgency, now_iso, lead_id),
    )
    return tipo_dor, int(score)


# =============================================================================
# 4. INTERFACE PRINCIPAL DE EXECUÇÃO PARA O AGENTE 4
# =============================================================================
def run_switzerland_discovery(
    db_path: Optional[str] = None,
    max_leads_per_source: Optional[int] = None,
    run_zefix_validation: bool = True,
    dry_run: bool = False,
    use_serper: bool = False,
    use_google_cse: bool = True,
    live_network: bool = True,
    include_zefix_directory: Optional[bool] = None,
    include_art964a_esg: Optional[bool] = None,
) -> Dict[str, Any]:
    """
    Orquestrador principal de prospeção industrial direta para a Suíça (`country='CH'`).
    Por defeito (`max_leads_per_source=None`), executa extração paginada completa em todos os conectores CH
    sem teto piloto e em modo direto (`use_serper=False`) sem depender de créditos Serper.dev.
    """
    if not use_serper and get_serper_status() != SERPER_DISABLED_NO_CREDITS:
        with _SERPER_LOCK:
            _SERPER_CIRCUIT_STATE["status"] = "direct_mode_no_serper"

    is_full_mode = max_leads_per_source is None or (isinstance(max_leads_per_source, int) and max_leads_per_source <= 0)
    run_zefix_dir = include_zefix_directory if include_zefix_directory is not None else is_full_mode
    run_art964a = include_art964a_esg if include_art964a_esg is not None else is_full_mode

    candidates_by_portal: Dict[str, int] = {}
    portal_statuses: Dict[str, str] = {}
    all_candidates: List[Dict[str, Any]] = []

    # 1a. Bases Abertas I&D / Patentes / Zefix (CORDIS CH, EPO OPS CH, ARAMIS CH, Swissreg IPI, Zefix Industrial)
    if live_network:
        cordis_cands, cordis_meta = fetch_cordis_ch_prc_candidates(max_leads=max_leads_per_source)
        candidates_by_portal["CORDIS UE (CH)"] = len(cordis_cands)
        portal_statuses["CORDIS UE (CH)"] = str(cordis_meta.get("status", "ok"))
        all_candidates.extend(cordis_cands)

        epo_cands, epo_meta = fetch_epo_ops_ch_candidates(max_leads=max_leads_per_source)
        candidates_by_portal["EPO OPS (CH)"] = len(epo_cands)
        portal_statuses["EPO OPS (CH)"] = str(epo_meta.get("status", "awaiting_credentials"))
        all_candidates.extend(epo_cands)

        aramis_cands, aramis_meta = fetch_aramis_ch_candidates(max_leads=max_leads_per_source)
        candidates_by_portal["ARAMIS (Innosuisse CH)"] = len(aramis_cands)
        portal_statuses["ARAMIS (Innosuisse CH)"] = str(aramis_meta.get("status", "ok"))
        all_candidates.extend(aramis_cands)

        swissreg_cands, swissreg_meta = fetch_swissreg_ch_candidates(max_leads=max_leads_per_source)
        candidates_by_portal["Swissreg (IPI CH)"] = len(swissreg_cands)
        portal_statuses["Swissreg (IPI CH)"] = str(swissreg_meta.get("status", "ok"))
        all_candidates.extend(swissreg_cands)

        if run_zefix_dir and run_zefix_validation:
            zefix_cands, zefix_meta = fetch_zefix_industrial_directory_candidates(max_leads=max_leads_per_source)
            candidates_by_portal["Zefix (Registo Comercial CH)"] = len(zefix_cands)
            portal_statuses["Zefix (Registo Comercial CH)"] = str(zefix_meta.get("status", "ok"))
            all_candidates.extend(zefix_cands)
    else:
        for pname, pstat in (
            ("CORDIS UE (CH)", "skipped_offline"),
            ("EPO OPS (CH)", "awaiting_credentials"),
            ("ARAMIS (Innosuisse CH)", "skipped_offline"),
            ("Swissreg (IPI CH)", "skipped_offline"),
        ):
            candidates_by_portal[pname] = 0
            portal_statuses[pname] = pstat

    # 1b. Clústeres & Associações Suíças (todos os 11 diretórios)
    cluster_cands, cluster_stats = fetch_ch_cluster_candidates(
        max_leads_per_cluster=max_leads_per_source,
        live_network=live_network,
    )
    for p_label, st_obj in cluster_stats.items():
        candidates_by_portal[p_label] = int(st_obj.get("count", 0))
        portal_statuses[p_label] = str(st_obj.get("status", "ok"))
    all_candidates.extend(cluster_cands)

    # 1c. Vagas Técnicas I&D na Suíça (jobs.ch, jobup.ch, myScience.ch)
    if live_network:
        vac_cands, vac_stats = fetch_ch_technical_vacancies(max_leads_per_portal=max_leads_per_source)
        for p_label, st_obj in vac_stats.items():
            candidates_by_portal[p_label] = int(st_obj.get("count", 0))
            portal_statuses[p_label] = str(st_obj.get("status", "ok"))
        all_candidates.extend(vac_cands)
    else:
        for label in ("jobs.ch", "jobup.ch", "myScience.ch"):
            candidates_by_portal[f"Vagas Técnicas CH ({label})"] = 0
            portal_statuses[f"Vagas Técnicas CH ({label})"] = "skipped_offline"

    # Pré-deduplicação rápida em memória antes da hidratação paralela Zefix/Website
    pre_seen_keys: set[str] = set()
    deduped_candidates: List[Dict[str, Any]] = []
    for cand in all_candidates:
        cname_raw = html.unescape(str(cand.get("company_name") or "")).strip()
        web_raw = str(cand.get("website") or "").strip()
        uid_raw = normalize_ch_uid(str(cand.get("uid") or ""))
        rdom_raw = normalize_root_domain(web_raw)
        key_pre = uid_raw or rdom_raw or _strip_accents(cname_raw).lower()
        if not key_pre or key_pre in pre_seen_keys:
            continue
        pre_seen_keys.add(key_pre)
        deduped_candidates.append(cand)

    print(
        f"[CH Harvest] Recolha bruta concluída: {len(all_candidates)} candidatos "
        f"({len(deduped_candidates)} únicos pré-Zefix). A validar Zefix & websites...",
        flush=True,
    )

    def _hydrate_candidate(cand: Dict[str, Any]) -> Dict[str, Any]:
        c_copy = dict(cand)
        cname_l = html.unescape(str(c_copy.get("company_name") or "")).strip()
        website_l = str(c_copy.get("website") or "").strip()
        uid_l = normalize_ch_uid(str(c_copy.get("uid") or ""))
        city_l = str(c_copy.get("city") or "").strip()
        canton_l = str(c_copy.get("canton") or "").strip().upper()
        noga_l = str(c_copy.get("noga") or "").strip()
        substrate_l = str(c_copy.get("substrate") or "").strip()
        sig_snip_l = str(c_copy.get("signal_snippet") or "").strip()

        if not website_l and (use_serper or use_google_cse) and live_network:
            hits, _ = optional_serper_or_cse_search(
                f"{cname_l} Switzerland official website",
                use_serper=use_serper,
                use_google_cse=use_google_cse,
                max_results=3,
                db_path=db_path,
            )
            for h in hits:
                dom_h = _extract_domain(h.get("link") or "")
                if dom_h and _is_clean_corporate_domain(dom_h) and not is_third_party_website(f"https://{dom_h}"):
                    blk_h, _ = is_ch_blacklisted_entity(cname_l, f"https://{dom_h}", sig_snip_l)
                    if not blk_h:
                        website_l = f"https://{dom_h}"
                        break

        blk_early, _ = is_ch_blacklisted_entity(cname_l, website_l, f"{sig_snip_l} {substrate_l}")
        if blk_early:
            c_copy["_early_blocked"] = True
            return c_copy

        zef_ok = bool(c_copy.get("_zefix_preverified"))
        if run_zefix_validation and live_network and (not uid_l or not canton_l):
            zres = validate_company_via_zefix(cname_l, uid=uid_l, db_path=db_path, fetch_detail=not bool(uid_l))
            if zres.get("verified"):
                zef_ok = True
                if zres.get("uid") and not uid_l:
                    uid_l = str(zres["uid"])
                if zres.get("canton") and not canton_l:
                    canton_l = str(zres["canton"])
                if zres.get("seat") and (not city_l or city_l.lower() == "switzerland"):
                    city_l = f"{zres['seat']} ({canton_l})" if canton_l else str(zres["seat"])
                if zres.get("purpose"):
                    purpose_txt = str(zres["purpose"])
                    blk_p, _ = is_ch_blacklisted_entity(cname_l, website_l, purpose_txt)
                    if blk_p:
                        c_copy["_early_blocked"] = True
                        return c_copy
                    noga_p = infer_noga_2008_from_text(purpose_txt, cname_l)
                    if noga_p:
                        noga_l = noga_p
                    if not substrate_l or substrate_l.startswith(("Fabricante", "Necessidade")):
                        substrate_l = purpose_txt[:220]

        if not website_l and live_network and zef_ok:
            website_l = resolve_ch_corporate_website(cname_l, db_path=db_path)

        c_copy.update({
            "company_name": cname_l,
            "website": website_l,
            "uid": uid_l,
            "city": city_l,
            "canton": canton_l,
            "noga": noga_l,
            "substrate": substrate_l,
            "_hydrated": True,
            "_zefix_verified": zef_ok,
        })
        return c_copy

    if live_network and len(deduped_candidates) > 1:
        hydrated_candidates: List[Dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=14) as pool:
            futs = [pool.submit(_hydrate_candidate, cand) for cand in deduped_candidates]
            for h_idx, fut in enumerate(as_completed(futs), start=1):
                hydrated_candidates.append(fut.result())
                if h_idx % 120 == 0 or h_idx == len(deduped_candidates):
                    print(f"[CH Harvest] Hidratação Zefix/Website: {h_idx}/{len(deduped_candidates)}", flush=True)
    else:
        hydrated_candidates = [_hydrate_candidate(cand) for cand in deduped_candidates]

    # Validação final, deduplicação canónica e persistência
    inserted_lead_ids: List[int] = []
    enriched_existing_ids: List[int] = []
    rejected_blacklist = 0
    rejected_noga = 0
    rejected_identity = 0
    zefix_validated_count = 0
    pain_maturity_breakdown: Dict[str, int] = {
        PAIN_MATURITY_EXPLICIT: 0,
        PAIN_MATURITY_RD_ACTIVE: 0,
        PAIN_MATURITY_REGULATORY: 0,
    }

    conn = None if dry_run else get_db_connection(db_path or DB_PATH)
    cols: set[str] = set()
    if conn is not None:
        cols = _ensure_ch_tables(conn)

    now = datetime.now(timezone.utc).isoformat()
    bmac_ch = _get_ch_big_mac_multiplier()
    budget_ch = round(30000.0 * bmac_ch, 2)
    dry_run_seen_doms: set[str] = set()
    dry_run_seen_uids: set[str] = set()

    try:
        for cand in hydrated_candidates:
            if cand.get("_early_blocked"):
                rejected_blacklist += 1
                continue
            cname = html.unescape(str(cand.get("company_name") or "")).strip()
            website = str(cand.get("website") or "").strip()
            uid = normalize_ch_uid(str(cand.get("uid") or ""))
            city = str(cand.get("city") or "").strip()
            canton = str(cand.get("canton") or "").strip().upper()
            noga = str(cand.get("noga") or "").strip()
            substrate = str(cand.get("substrate") or "").strip()
            sig_snippet = str(cand.get("signal_snippet") or "").strip()
            sig_title = str(cand.get("signal_title") or f"Sinal Industrial CH: {cname}").strip()
            sig_type = str(cand.get("signal_type") or "Clústeres & Associações CH").strip()
            source_name = str(cand.get("source_name") or cand.get("portal") or "Prospeção Direta CH").strip()
            source_url = str(cand.get("source_url") or website).strip()

            # 1. Blacklist rígida CH primeiro (para contagem rigorosa de `rejected_blacklist`)
            blocked, _blk_reason = is_ch_blacklisted_entity(cname, website, f"{sig_snippet} {substrate}")
            if blocked:
                rejected_blacklist += 1
                continue

            # 2. Contador Zefix
            zefix_verified = bool(cand.get("_zefix_verified") or cand.get("_zefix_preverified"))
            if zefix_verified:
                zefix_validated_count += 1

            # 3. Porta completa NOGA 2008 + Domínio Corporativo (ou Zefix UID verificado em modo completo) + Identidade CH
            ok_id, fail_reason, meta = validate_ch_company_identity(
                cname,
                website,
                noga_code=noga,
                uid=uid,
                city=city,
                canton=canton,
                activity_text=f"{sig_snippet} {substrate}",
                zefix_verified=zefix_verified,
                allow_missing_website_if_zefix=bool(is_full_mode and zefix_verified and uid),
            )
            if not ok_id:
                if fail_reason.startswith("noga_"):
                    rejected_noga += 1
                elif any(k in fail_reason for k in ("academia", "eth", "associacao", "cluster", "banca", "seguros", "consultor", "relojoaria", "maquinaria", "blacklist", "quality_gate", "hospital", "recrutamento")):
                    rejected_blacklist += 1
                else:
                    rejected_identity += 1
                continue

            dom = meta["domain"]
            root_dom = meta["root_domain"]
            website_val = f"https://{dom}" if dom else ""
            uid = meta["uid"] or uid
            sector = meta["sector"]
            directive = meta["primary_directive"]
            challenge = meta["technical_challenge"]
            display_city = city or (f"Canton {canton}" if canton else "Switzerland")
            if canton and canton not in display_city:
                display_city = f"{display_city} ({canton})"

            signal_obj = {
                "signal_type": sig_type,
                "source_name": source_name,
                "title": sig_title[:220],
                "excerpt": sig_snippet[:480],
                "source_url": (source_url or website_val or f"https://www.zefix.ch/en/search/entity/welcome?uid={uid}")[:300],
            }

            if dry_run or conn is None:
                if (uid and uid in dry_run_seen_uids) or (root_dom and root_dom in dry_run_seen_doms):
                    continue
                if uid:
                    dry_run_seen_uids.add(uid)
                if root_dom:
                    dry_run_seen_doms.add(root_dom)
                tipo_dor, _sc = _classify_ch_pain_maturity(
                    {"company_name": cname, "website": website_val, "urgency_level": "Alta", "signal_origin": source_name},
                    [signal_obj],
                )
                pain_maturity_breakdown[tipo_dor] = pain_maturity_breakdown.get(tipo_dor, 0) + 1
                continue

            # 4. Deduplicação canónica contra BD (UID `nif` -> Domínio Raiz -> Nome Fuzzy CH)
            existing_id, _dup_type = find_canonical_ch_duplicate(
                conn,
                company_name=cname,
                website=website_val,
                uid=uid,
            )
            c = conn.cursor()

            if existing_id:
                c.execute(
                    """
                    INSERT INTO lead_signals (lead_id, signal_type, source_name, title, excerpt, source_url, detected_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (lead_id, source_url, title) DO NOTHING
                    """,
                    (
                        existing_id,
                        signal_obj["signal_type"],
                        signal_obj["source_name"],
                        signal_obj["title"],
                        signal_obj["excerpt"],
                        signal_obj["source_url"],
                        now,
                    ),
                )
                if uid:
                    c.execute(
                        "UPDATE leads SET nif = CASE WHEN COALESCE(nif, '') = '' THEN ? ELSE nif END WHERE id = ?",
                        (uid, existing_id),
                    )
                if website_val:
                    c.execute(
                        "UPDATE leads SET website = CASE WHEN COALESCE(website, '') = '' THEN ? ELSE website END WHERE id = ?",
                        (website_val, existing_id),
                    )
                tipo_dor, _new_sc = _recalculate_lead_pain_maturity_in_db(conn, existing_id, now)
                conn.commit()
                if existing_id not in enriched_existing_ids and existing_id not in inserted_lead_ids:
                    enriched_existing_ids.append(existing_id)
                continue

            # 5. Classificação automática inicial via `classify_lead_pain_maturity`
            tipo_dor, lead_score = _classify_ch_pain_maturity(
                {
                    "company_name": cname,
                    "website": website_val,
                    "urgency_level": "Alta",
                    "contact_name": "Por enriquecer (Waterfall CH)",
                    "size_employees": "PME/Mid-Cap CH",
                    "signal_origin": source_name,
                },
                [signal_obj],
            )
            urgency = "Crítica" if tipo_dor == PAIN_MATURITY_EXPLICIT else ("Alta" if tipo_dor == PAIN_MATURITY_RD_ACTIVE else "Média")
            noga_clean = re.sub(r"\D", "", noga)[:4] or (infer_noga_2008_from_text(f"{sig_snippet} {substrate}", cname) or "2222")

            insert_cols = [
                "company_name", "nif", "cae", "cae_description", "country", "city", "website",
                "size_employees", "primary_directive", "regulatory_trigger", "regulatory_deadline",
                "urgency_level", "substrate_material", "technical_challenge", "target_trl",
                "estimated_budget", "contact_name", "contact_role", "contact_email", "contact_phone",
                "contact_linkedin", "lead_score", "status", "notes", "scientist_approved",
                "bench_hours", "technician_hours", "consumables_cost", "proposal_discount",
                "sifide_rate", "proposal_generated", "signal_origin", "sector",
                "problem_summary", "problem_category", "created_at", "updated_at",
            ]
            insert_vals: List[Any] = [
                cname[:140],
                uid,
                noga_clean,
                f"NOGA {noga_clean} ({sector})",
                "CH",
                display_city[:120],
                website_val,
                "PME/Mid-Cap CH",
                directive,
                f"{directive} · {source_name}",
                "2026-2030",
                urgency,
                (substrate or f"Substratos industriais ({sector}) — Suíça")[:280],
                challenge[:320],
                "TRL 4-6",
                budget_ch,
                "Por enriquecer (Waterfall CH)",
                "Head of R&D / Technical Director",
                "",
                "",
                "",
                int(lead_score),
                "Novo",
                CH_FISCAL_AND_LEGAL_NOTES,
                0,
                80,
                60,
                4500.0,
                0.0,
                0.0,  # NUNCA alegar crédito fiscal STAF Art. 25a para I&D executado em PT
                0,
                source_name[:120],
                sector,
                challenge[:220],
                f"{sector} · {directive}",
                now,
                now,
            ]
            if "tipo_dor_lead" in cols:
                insert_cols.append("tipo_dor_lead")
                insert_vals.append(tipo_dor)
            if "big_mac_multiplier" in cols:
                insert_cols.append("big_mac_multiplier")
                insert_vals.append(bmac_ch)

            placeholders = ", ".join("?" for _ in insert_cols)
            c.execute(
                f"INSERT INTO leads ({', '.join(insert_cols)}) VALUES ({placeholders})",
                tuple(insert_vals),
            )
            new_id = int(c.lastrowid or 0)
            if not new_id:
                c.execute(
                    "SELECT id FROM leads WHERE LOWER(company_name) = LOWER(?) AND country = 'CH' ORDER BY id DESC LIMIT 1",
                    (cname[:140],),
                )
                r_id = c.fetchone()
                new_id = int(r_id[0]) if r_id else 0

            if new_id:
                c.execute(
                    """
                    INSERT INTO lead_signals (lead_id, signal_type, source_name, title, excerpt, source_url, detected_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (lead_id, source_url, title) DO NOTHING
                    """,
                    (
                        new_id,
                        signal_obj["signal_type"],
                        signal_obj["source_name"],
                        signal_obj["title"],
                        signal_obj["excerpt"],
                        signal_obj["source_url"],
                        now,
                    ),
                )
                inserted_lead_ids.append(new_id)
                pain_maturity_breakdown[tipo_dor] = pain_maturity_breakdown.get(tipo_dor, 0) + 1
            conn.commit()
    finally:
        if conn is not None:
            conn.close()

    art964a_summary: Dict[str, Any] = {}
    if run_art964a and not dry_run and live_network:
        try:
            art964a_summary = scan_ch_art964a_esg_signals(db_path=db_path)
            candidates_by_portal["Relatório ESG / Art. 964a CO (CH)"] = int(art964a_summary.get("esg_art964a_signals_found", 0))
            portal_statuses["Relatório ESG / Art. 964a CO (CH)"] = "ok"
        except Exception:
            portal_statuses["Relatório ESG / Art. 964a CO (CH)"] = "degraded"

    return {
        "country": "CH",
        "dry_run": bool(dry_run),
        "candidates_by_portal": candidates_by_portal,
        "portal_statuses": portal_statuses,
        "total_candidates": len(all_candidates),
        "inserted_lead_ids": inserted_lead_ids,
        "inserted_count": len(inserted_lead_ids),
        "enriched_existing_ids": enriched_existing_ids,
        "enriched_count": len(enriched_existing_ids),
        "rejected_blacklist": rejected_blacklist,
        "rejected_noga": rejected_noga,
        "rejected_identity": rejected_identity,
        "zefix_validated_count": zefix_validated_count,
        "art964a_esg_summary": art964a_summary,
        "pain_maturity_breakdown": pain_maturity_breakdown,
        "serper_status": get_serper_status(),
    }
