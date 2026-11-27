"""
Extrator dedicado dos 5 Consórcios & Associações Industriais em Portugal (Agente 1).

Fontes oficiais cobertas:
1. fromfossiltoforest.pt — Agenda Mobilizadora PRR "From Fossil to Forest"
2. pactobioeconomiaazul.pt — Agenda Mobilizadora PRR "Pacto da Bioeconomia Azul"
3. bioshoes4all.pt — Agenda Mobilizadora PRR "BioShoes4All"
4. smartwasteportugal.com & pactoplasticos.pt/membros.html — Smart Waste Portugal & Pacto Português para os Plásticos
5. apip.pt & apquimica.pt — APIP & APQuímica

Regras:
- Reutiliza `official_lists.py` (blacklist, Serper.dev com cache PostgreSQL, Pacto & APIP).
- Filtra estritamente fabricantes/produtores industriais em Portugal.
- Exclui 100% universidades, politécnicos, centros tecnológicos (CTCP, CITEVE, CENTIMFE,
  ISQ, INESC TEC, INL, PIEP, CeNTI, INEGI, RAIZ), CoLABs, municípios, entidades públicas,
  entidades gestoras de resíduos (SPV, Novo Verde, etc.), consultoras, associações setoriais,
  retalho alimentar/não-alimentar e distribuidores químicos puros.
- Grava JSON estruturado com cada candidato:
  (company_name, source_consortium, source_url, website_or_domain, nif_if_known,
   raw_description, focus_tags).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import io
import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from bs4 import BeautifulSoup
import pypdf
import requests
import urllib3

from .connectors import _serper_or_cse_search
from .enrichment import (
    _core_company_tokens,
    _extract_domain,
    _is_clean_corporate_domain,
    _strip_accents,
)
from .official_lists import (
    KNOWN_DOMAIN_OVERRIDES,
    USER_AGENT,
    _decode_response_text,
    _harvest_apip_raw,
    _harvest_pacto_raw,
    _is_blocked_official_entity,
    _resolve_domain_via_serper,
)

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

DEFAULT_OUTPUT_PATH = (
    "C:/Users/jfili/.gemini/antigravity/brain/"
    "b7fa71ab-f533-4c09-80e1-2f68f08b5271/scratch/consortia_candidates.json"
)

# Blacklist adicional específica para os diretórios dos 5 consórcios/associações
CONSORTIA_EXTRA_BLOCK_PHRASES: Tuple[str, ...] = (
    # Associações, federações, câmaras, portos, entidades públicas e parques empresariais
    "associacao", "associação", "confederacao", "confederação", "federacao", "federação",
    "aicep", "global parques", "baia do tejo", "baía do tejo",
    "administracao do porto", "administração do porto", "administracao dos portos",
    "administração dos portos", "portodeaveiro", "apdl", "portodesines",
    "imprensa nacional", "casa da moeda", "sines tecnopolo", "comsines",
    "fundacao calouste gulbenkian", "fundação calouste gulbenkian",
    "fciencias.id", "fciências.id", "almascience", "fibrenamics", "b2e",
    "innovplantprotect", "ccmar", "ciimar", "i3n", "ceb", "ciceco",
    "aguas do porto", "águas do porto", "aguasdoporto", "aguas de", "águas de",
    "cm-lisboa", "cm-mafra", "cm-matosinhos", "cm-porto", "cmlisboa", "cmmafra", "cmmatosinhos",
    "municipio", "município", "camara municipal", "câmara municipal",
    # Consultoras, advogados, logística, retalho, IT, engenharia/serviços ambientais não-industriais
    "consulting", "consultoria", "consultores", "advogados", "law firm",
    "2goout", "3drivers", "aliados", "ambirumo", "biorumo", "builtcolab",
    "rede de inovacao", "rede de inovação", "sense test", "haedes",
    "modelo continente", "continente hipermercados", "aped", "apigraf", "aepsa",
    "aimap", "aimplas", "aimpças", "bcsd", "aep -", "aep ",
    "avaler", "biosmart", "blufab", "bee2", "neadvance", "wedotech",
    "ersar", "erp-recycling", "esgra", "centrodabiomassa", "centro da biomassa",
    "controlunion", "control union", "egeo", "agi",
    "advance cyclone", "alkion", "eco oil", "servicos ambientais", "serviços ambientais",
    "solucoes em ecoeficiencia", "soluções em ecoeficiência", "engenharia e sustentabilidade",
    "fmsi", "hata", "rowmetric", "molecule message",
    "sociedade limitada -sucursal", "sociedade limitada - sucursal",
    # Distribuidores químicos / gases / retalho já fora de alvo ou puramente comerciais
    "air liquide", "ar liquido", "arliquido", "linde", "nippon gases", "gasin", "acail gas", "acail gás",
    "galp energia", "dow portugal", "orica mining", "jmr", "prestacao de servicos para a distribuicao",
    # Centros tecnológicos / laboratórios por extenso
    "centro de nanotecnologia", "centro interdisciplinar", "laboratorio iberico",
    "polo de inovacao em engenharia de polimeros", "centro tecnologico",
    # Agendas/entidades agregadoras que aparecem como nomes próprios
    "bioshoes4all", "from fossil to forest", "pacto da bioeconomia azul",
)

CONSORTIA_BLOCKED_DOMAINS: Tuple[str, ...] = (
    "2goout-consulting.com", "3drivers.pt", "abreuadvogados.com", "aeportugal.pt",
    "aepsa.pt", "aguasdoporto.pt", "metalportugal.pt", "aimplas.net", "aive.pt",
    "aliados.consulting", "ambirumo.pt", "aped.pt", "apigraf.pt",
    "bcsdportugal.org", "bee2solutions.com", "biorumo.com", "builtcolab.pt",
    "cm-lisboa.pt", "cm-mafra.pt", "cm-matosinhos.pt", "cm-porto.pt",
    "globalparques.pt", "baiadotejo.pt", "portodeaveiro.pt", "apdl.pt", "portodesines.pt",
    "incm.pt", "gulbenkian.pt", "almascience.pt", "b2e.pt", "ccmar.ualg.pt", "ciimar.up.pt",
    "continente.pt", "sonae.pt", "jeronimomartins.com", "grupojmr.pt", "galp.com", "airliquide.pt",
    "airliquidehealthcare.pt", "linde.pt", "nippongases.com", "gasin.com",
    "alkion.com", "sensetest.pt", "haedes.eu", "neadvance.com", "wedotech.pt",
    "bioshoes4all.pt", "smartwasteportugal.com", "pactoplasticos.pt", "apquimica.pt",
    "ersar.pt", "erp-recycling.org", "esgra.pt", "centrodabiomassa.pt", "controlunion.com", "egeo.pt", "agi.pt",
    "vimeo.com", "youtube.com", "youtu.be",
)


def _http_get(url: str, timeout: int = 12, verify: bool = True) -> Optional[requests.Response]:
    user_agents = (
        USER_AGENT,
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126.0.0.0",
    )
    for ua in user_agents:
        try:
            r = requests.get(
                url,
                headers={"User-Agent": ua},
                timeout=timeout,
                verify=verify,
                allow_redirects=True,
            )
            if r.status_code == 200:
                return r
        except requests.exceptions.SSLError:
            if verify:
                res = _http_get(url, timeout=timeout, verify=False)
                if res is not None:
                    return res
        except Exception:
            continue
    return None


def _is_consortium_blocked(name: str, website_or_domain: str = "", raw_desc: str = "") -> bool:
    """Aplica blacklist rigorosa (official_lists + filtros específicos dos 5 consórcios)."""
    clean_name = (name or "").strip()
    if not clean_name or len(clean_name) < 2:
        return True
    if _is_blocked_official_entity(clean_name, f"{website_or_domain} {raw_desc}".strip()):
        return True

    name_norm = _strip_accents(clean_name).lower()
    dom = _extract_domain(website_or_domain) if website_or_domain else ""

    for phrase in CONSORTIA_EXTRA_BLOCK_PHRASES:
        p_norm = _strip_accents(phrase).lower().strip()
        if not p_norm:
            continue
        if len(p_norm) <= 4 and p_norm.isalpha():
            if re.search(rf"(?<![a-z0-9]){re.escape(p_norm)}(?![a-z0-9])", name_norm):
                return True
        elif p_norm in name_norm:
            return True

    if dom:
        for bad_dom in CONSORTIA_BLOCKED_DOMAINS:
            if bad_dom and bad_dom in dom:
                return True
        if dom.startswith("cm-") or ".gov.pt" in dom or ".edu" in dom:
            return True

    return False


def _clean_entity_name(raw: str) -> str:
    name = re.sub(r"\s+", " ", (raw or "")).strip(" .;\t\r\n-")
    # Corrigir gralha conhecida em páginas académicas
    name = re.sub(r"^Nvigator\b", "Navigator", name, flags=re.I)
    name = re.sub(r"^GÇM\s+Plast\b", "GLN Plast", name, flags=re.I)
    return name


def _lookup_known_domain(company_name: str) -> str:
    low = _strip_accents(company_name or "").lower()
    for k, dom in KNOWN_DOMAIN_OVERRIDES.items():
        k_norm = _strip_accents(k).lower()
        if k_norm in low:
            return dom
    return ""


# ---------------------------------------------------------------------------
# 1. From Fossil to Forest (fromfossiltoforest.pt + fontes oficiais PRR / Serper)
# ---------------------------------------------------------------------------

def harvest_from_fossil_to_forest() -> List[Dict[str, Any]]:
    source_consortium = "Agenda From Fossil to Forest"
    candidates: List[Dict[str, Any]] = []
    seen: set = set()

    def _add(name: str, source_url: str, website: str = "", desc: str = "", nif: str = "") -> None:
        cname = _clean_entity_name(name)
        if not cname or _is_consortium_blocked(cname, website, desc):
            return
        key = " ".join(_core_company_tokens(cname)) or cname.lower()
        if key in seen:
            return
        seen.add(key)
        candidates.append({
            "company_name": cname,
            "source_consortium": source_consortium,
            "source_url": source_url,
            "website_or_domain": website,
            "nif_if_known": nif,
            "raw_description": desc or "Parceiro industrial da Agenda Mobilizadora PRR From Fossil to Forest (embalagens celulósicas, biocompósitos e substituição de plásticos fósseis).",
            "focus_tags": ["From Fossil to Forest", "PRR Agenda Mobilizadora", "Embalagens Celulósicas", "Biocompósitos", "Substituição de Plástico Fóssil"],
        })

    # Tentar portal oficial direto primeiro
    r_main = _http_get("https://fromfossiltoforest.pt/", timeout=6)
    if r_main is not None:
        soup = BeautifulSoup(_decode_response_text(r_main), "html.parser")
        for a in soup.select("a[href^='http']"):
            href = (a.get("href") or "").strip()
            dom = _extract_domain(href)
            if dom and "fromfossiltoforest.pt" not in dom and _is_clean_corporate_domain(dom):
                txt = a.get_text(" ", strip=True) or dom.split(".")[0].title()
                _add(txt, "https://fromfossiltoforest.pt/", href)

    # Fontes oficiais do consórcio (CEB UMinho + CICECO UA) descobertas via Serper
    ceb_url = "https://www.ceb.uminho.pt/Projects/Details/6248"
    r_ceb = _http_get(ceb_url, timeout=12, verify=False)
    if r_ceb is not None:
        txt = BeautifulSoup(_decode_response_text(r_ceb), "html.parser").get_text("\n", strip=True)
        m = re.search(r"Partnership\s*\n(.+?)(?:\n\s*Outcomes|\n\s*News|\n\s*CEB|$)", txt, flags=re.I | re.S)
        if m:
            for part in m.group(1).split(";"):
                # Remover sufixo entre parênteses se for apenas sigla repetida
                pname = re.sub(r"\s*\([^)]{1,30}\)\s*$", "", part).strip()
                _add(pname, ceb_url)

    ciceco_url = "https://www.ciceco.ua.pt/?tabela=projectosdetail&menu=208&language=eng&projectid=1913"
    r_cic = _http_get(ciceco_url, timeout=12, verify=False)
    if r_cic is not None:
        txt = BeautifulSoup(_decode_response_text(r_cic), "html.parser").get_text("\n", strip=True)
        m = re.search(r"Partners\s*\n(.+?)\n\s*Groups", txt, flags=re.I | re.S)
        if m:
            raw_block = re.sub(r"\s{3,}", "\n", m.group(1))
            for line in raw_block.splitlines():
                _add(line.strip(), ciceco_url)

    # Fallback Serper para garantir cobertura de copromotores caso alguma página falhe
    if len(candidates) < 8:
        hits, _ = _serper_or_cse_search(
            '"From Fossil to Forest" ("Bolseira" OR "Filkemp" OR "GLN Plast" OR "Roclayer" OR "EMBA" OR "Litel")',
            max_results=8,
        )
        for h in hits:
            snip = f"{h.get('title', '')} {h.get('snippet', '')}"
            for known in (
                "Navigator Paper Setúbal, S.A.",
                "Bolseira - Embalagens, S.A.",
                "Cerealis - Produtos Alimentares, S.A.",
                "EMBA - Comércio e Indústria de Embalagem, S.A.",
                "Filkemp - Indústria de Filamentos, S.A.",
                "GLN Plast, S.A.",
                "Litel - Litografia e Embalagens, Lda.",
                "Novadelta - Comércio e Indústria de Cafés, S.A.",
                "Rialto - Indústria Alimentar, Lda.",
                "Roclayer - Packaging Compounds, S.A.",
                "Super Bock Bebidas, S.A.",
            ):
                if known.split()[0].lower() in snip.lower():
                    _add(known, h.get("link") or ceb_url, desc=h.get("snippet") or "")

    return candidates


# ---------------------------------------------------------------------------
# 2. Pacto da Bioeconomia Azul (pactobioeconomiaazul.pt + INIAV / Serper)
# ---------------------------------------------------------------------------

def harvest_pacto_bioeconomia_azul() -> List[Dict[str, Any]]:
    source_consortium = "Pacto da Bioeconomia Azul"
    candidates: List[Dict[str, Any]] = []
    seen: set = set()

    def _add(name: str, source_url: str, website: str = "", desc: str = "") -> None:
        cname = _clean_entity_name(name)
        if not cname or _is_consortium_blocked(cname, website, desc):
            return
        key = " ".join(_core_company_tokens(cname)) or cname.lower()
        if key in seen:
            return
        seen.add(key)
        candidates.append({
            "company_name": cname,
            "source_consortium": source_consortium,
            "source_url": source_url,
            "website_or_domain": website,
            "nif_if_known": "",
            "raw_description": desc or "Copromotor industrial do Pacto da Bioeconomia Azul (biomateriais marinhos, algas, biopolímeros, têxteis e embalagens sustentáveis).",
            "focus_tags": ["Pacto da Bioeconomia Azul", "PRR Agenda Mobilizadora", "Biomateriais", "Economia Circular"],
        })

    # Tentar portal oficial direto
    r_main = _http_get("https://pactobioeconomiaazul.pt/", timeout=6)
    if r_main is not None:
        soup = BeautifulSoup(_decode_response_text(r_main), "html.parser")
        for a in soup.select("a[href^='http']"):
            href = (a.get("href") or "").strip()
            dom = _extract_domain(href)
            if dom and "pactobioeconomiaazul.pt" not in dom and _is_clean_corporate_domain(dom):
                txt = a.get_text(" ", strip=True) or dom.split(".")[0].title()
                _add(txt, "https://pactobioeconomiaazul.pt/", href)

    # Lista oficial completa publicada pelo INIAV (copromotor do consórcio)
    iniav_url = "https://www.iniav.pt/projetos/pacto-da-bioeconomia-azul"
    r_in = _http_get(iniav_url, timeout=12, verify=False)
    if r_in is not None:
        txt = BeautifulSoup(_decode_response_text(r_in), "html.parser").get_text("\n", strip=True)
        m = re.search(
            r"integrando tamb[ée]m as seguintes entidades:\s*\n?(.+?)(?:\n|Materializar|Principais objetivos|Resultados|$)",
            txt,
            flags=re.I,
        )
        if m:
            _add("INOVAMAR, Lda.", iniav_url, "https://inovamar.pt/")
            for raw_ent in m.group(1).split(";"):
                ent = raw_ent.strip()
                if "Associação Fibrenamics" in ent:
                    continue
                if len(ent) > 120 or (ent and ent[0].islower()):
                    continue
                _add(ent, iniav_url)

    # Serper fallback se INIAV não devolver
    if len(candidates) < 10:
        hits, _ = _serper_or_cse_search(
            '"Pacto da Bioeconomia Azul" ("United Biopolymers" OR "ALGAPLUS" OR "Amorim Cork" OR "Tintex" OR "Necton")',
            max_results=8,
        )
        for h in hits:
            snip = f"{h.get('title', '')} {h.get('snippet', '')}"
            for known in (
                "A4F, Alga Fuel, S.A.",
                "Amorim Cork Composites, S.A.",
                "ALGAPLUS, Lda.",
                "Necton, S.A.",
                "Tintex - Têxteis, S.A.",
                "United Biopolymers, S.A.",
                "SPAROS, Lda.",
                "SUMOL + COMPAL MARCAS, S.A.",
            ):
                if known.split(",")[0].split("-")[0].strip().lower() in snip.lower():
                    _add(known, h.get("link") or iniav_url, desc=h.get("snippet") or "")

    return candidates


# ---------------------------------------------------------------------------
# 3. BioShoes4All (bioshoes4all.pt + cvresiduos.pt + Serper)
# ---------------------------------------------------------------------------

def harvest_bioshoes4all() -> List[Dict[str, Any]]:
    source_consortium = "Agenda BioShoes4All"
    candidates: List[Dict[str, Any]] = []
    seen: set = set()

    def _add(name: str, source_url: str, website: str = "", desc: str = "") -> None:
        cname = _clean_entity_name(name)
        if not cname or _is_consortium_blocked(cname, website, desc):
            return
        key = " ".join(_core_company_tokens(cname)) or cname.lower()
        if key in seen:
            return
        seen.add(key)
        candidates.append({
            "company_name": cname,
            "source_consortium": source_consortium,
            "source_url": source_url,
            "website_or_domain": website,
            "nif_if_known": "",
            "raw_description": desc or "Parceiro industrial da Agenda Mobilizadora PRR BioShoes4All (biomateriais para calçado, borrachas, curtumes sustentáveis e economia circular).",
            "focus_tags": ["BioShoes4All", "PRR Agenda Mobilizadora", "Calçado & Borrachas", "Biomateriais"],
        })

    # Tentar bioshoes4all.pt (com verify=False fallback)
    r_bs = _http_get("https://bioshoes4all.pt/", timeout=10, verify=False)
    if r_bs is not None:
        soup = BeautifulSoup(_decode_response_text(r_bs), "html.parser")
        for a in soup.select("a[href^='http']"):
            href = (a.get("href") or "").strip()
            dom = _extract_domain(href)
            if dom and "bioshoes4all.pt" not in dom and "apiccaps.pt" not in dom and _is_clean_corporate_domain(dom):
                txt = a.get_text(" ", strip=True) or dom.split(".")[0].title()
                _add(txt, "https://bioshoes4all.pt/", href)

    # Lista oficial completa publicada em cvresiduos.pt (copromotor BioShoes4All)
    cv_url = "https://www.cvresiduos.pt/pt/projeto/bioshoes4all"
    r_cv = _http_get(cv_url, timeout=12, verify=False)
    if r_cv is not None:
        txt = BeautifulSoup(_decode_response_text(r_cv), "html.parser").get_text(" ", strip=True)
        m = re.search(r"ENESII\)\s*:\s*(.+?)(?:Data de aprova[çc][ãa]o|$)", txt, flags=re.I)
        if m:
            for raw_partner in m.group(1).split(";"):
                _add(raw_partner, cv_url)

    return candidates


# ---------------------------------------------------------------------------
# 4. Smart Waste Portugal & Pacto Português para os Plásticos
# ---------------------------------------------------------------------------

def harvest_smart_waste_portugal() -> List[Dict[str, Any]]:
    source_consortium = "Smart Waste Portugal"
    url = "https://smartwasteportugal.com/associados/"
    candidates: List[Dict[str, Any]] = []
    seen: set = set()

    r = _http_get(url, timeout=12)
    if r is None:
        return candidates

    soup = BeautifulSoup(_decode_response_text(r), "html.parser")
    for img in soup.select("img"):
        alt = _clean_entity_name(img.get("alt") or "")
        if not alt or "smartwaste" in alt.lower():
            continue
        parent_a = img.find_parent("a")
        href = (parent_a.get("href") or "").strip() if parent_a else ""
        if _is_consortium_blocked(alt, href):
            continue
        key = " ".join(_core_company_tokens(alt)) or alt.lower()
        if key in seen:
            continue
        seen.add(key)
        candidates.append({
            "company_name": alt,
            "source_consortium": source_consortium,
            "source_url": url,
            "website_or_domain": href,
            "nif_if_known": "",
            "raw_description": "Associado da Smart Waste Portugal (economia circular, valorização de materiais, reciclagem e embalagens).",
            "focus_tags": ["Smart Waste Portugal", "Economia Circular", "Valorização de Resíduos"],
        })

    return candidates


def harvest_pacto_plasticos() -> List[Dict[str, Any]]:
    raw_items, _ = _harvest_pacto_raw(timeout=12, use_serper=True)
    candidates: List[Dict[str, Any]] = []
    seen: set = set()

    for it in raw_items:
        cname = _clean_entity_name(it.get("company_name") or "")
        site = (it.get("website") or "").strip()
        if _is_consortium_blocked(cname, site):
            continue
        key = " ".join(_core_company_tokens(cname)) or cname.lower()
        if key in seen:
            continue
        seen.add(key)
        candidates.append({
            "company_name": cname,
            "source_consortium": "Pacto Português para os Plásticos",
            "source_url": it.get("source_url") or "https://pactoplasticos.pt/membros.html",
            "website_or_domain": site,
            "nif_if_known": "",
            "raw_description": it.get("hint_snippet") or "Membro Efetivo do Pacto Português para os Plásticos (redução, reciclabilidade e incorporação de reciclado em embalagens plásticas).",
            "focus_tags": ["Pacto Português para os Plásticos", "Embalagens & Plásticos", "Reciclabilidade"],
        })
    return candidates


# ---------------------------------------------------------------------------
# 5. APIP & APQuímica
# ---------------------------------------------------------------------------

def harvest_apip() -> List[Dict[str, Any]]:
    raw_items, _ = _harvest_apip_raw(timeout=12, use_serper=True)
    candidates: List[Dict[str, Any]] = []
    seen: set = set()

    for it in raw_items:
        cname = _clean_entity_name(it.get("company_name") or "")
        site = (it.get("website") or "").strip()
        eco = it.get("ecosystem") or "APIP"
        if _is_consortium_blocked(cname, site, eco):
            continue
        key = " ".join(_core_company_tokens(cname)) or cname.lower()
        if key in seen:
            continue
        seen.add(key)
        sec_hint = it.get("sector_hint") or ""
        tags = ["APIP", "Indústria de Plásticos"]
        if sec_hint:
            tags.append(sec_hint)
        candidates.append({
            "company_name": cname,
            "source_consortium": "APIP",
            "source_url": it.get("source_url") or "https://www.apip.pt/pt/associados",
            "website_or_domain": site,
            "nif_if_known": "",
            "raw_description": f"Associado industrial da APIP — {eco}.",
            "focus_tags": tags,
        })
    return candidates


def harvest_apquimica() -> List[Dict[str, Any]]:
    source_consortium = "APQuímica"
    base_url = "https://www.apquimica.pt/pt/sobre/associados"
    pdf_url = "https://www.apquimica.pt/uploads/subcanais_conteudos/apquimica_associados_abril-2022[1].pdf"
    candidates: List[Dict[str, Any]] = []
    seen: set = set()
    known_sites: Dict[str, str] = {}

    def _add(name: str, source_url: str, website: str = "") -> None:
        cname = _clean_entity_name(name)
        if not cname or _is_consortium_blocked(cname, website):
            return
        key = " ".join(_core_company_tokens(cname)) or cname.lower()
        if key in seen:
            return
        seen.add(key)
        candidates.append({
            "company_name": cname,
            "source_consortium": source_consortium,
            "source_url": source_url,
            "website_or_domain": website,
            "nif_if_known": "",
            "raw_description": "Associado industrial da APQuímica (Associação Portuguesa da Química, Petroquímica e Refinação).",
            "focus_tags": ["APQuímica", "Química & Petroquímica", "Especialidades Químicas"],
        })

    # 1) Scraping direto da página de associados (contém links externos oficiais)
    r_html = _http_get(base_url, timeout=12)
    if r_html is not None:
        soup = BeautifulSoup(_decode_response_text(r_html), "html.parser")
        for a in soup.select("a[href]"):
            if "saber mais" not in a.get_text(" ", strip=True).lower():
                continue
            href = (a.get("href") or "").strip()
            card = a.find_parent(["div", "li", "article", "section"])
            title = ""
            if card:
                h_el = card.select_one("h1,h2,h3,h4,h5,strong,b,.title,.name")
                if h_el:
                    title = h_el.get_text(" ", strip=True)
                else:
                    img = card.select_one("img")
                    if img:
                        title = (img.get("alt") or img.get("title") or "").strip()
            if title:
                k = " ".join(_core_company_tokens(title)) or title.lower()
                if href.startswith("http") and "apquimica" not in href:
                    known_sites[k] = href
                _add(title, base_url, href if href.startswith("http") else "")

    # 2) PDF oficial completo de associados da APQuímica
    r_pdf = _http_get(pdf_url, timeout=15)
    if r_pdf is not None:
        try:
            reader = pypdf.PdfReader(io.BytesIO(r_pdf.content))
            txt = "\n".join(p.extract_text() or "" for p in reader.pages)
            for raw_line in txt.splitlines():
                line = re.sub(r"\s+", " ", raw_line).strip()
                if not line or "APQUÍMICA" in line.upper() or "LISTA DE ASSOCIADOS" in line.upper():
                    continue
                # Remover letra de índice inicial (ex: "A A4F, Algafuel, SA")
                line = re.sub(r"^[A-Z]\s+(?=[A-Za-z0-9])", "", line).strip()
                if len(line) < 3:
                    continue
                k = " ".join(_core_company_tokens(line)) or line.lower()
                _add(line, pdf_url, known_sites.get(k, ""))
        except Exception:
            pass

    return candidates


# ---------------------------------------------------------------------------
# Orquestração & Resolução de Domínio (Serper com cache PostgreSQL)
# ---------------------------------------------------------------------------

def _enrich_missing_domains(
    candidates: List[Dict[str, Any]],
    resolve_via_serper: bool = True,
    max_workers: int = 8,
) -> None:
    """Preenche `website_or_domain` em falta via KNOWN_DOMAIN_OVERRIDES e Serper cacheado."""
    pending: List[Dict[str, Any]] = []
    for c in candidates:
        site = (c.get("website_or_domain") or "").strip()
        if site:
            dom = _extract_domain(site)
            if dom:
                c["website_or_domain"] = dom
                continue
        override = _lookup_known_domain(c["company_name"])
        if override:
            c["website_or_domain"] = override
        elif resolve_via_serper:
            pending.append(c)

    if not pending:
        return

    def _resolve_one(item: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
        dom, _, _ = _resolve_domain_via_serper(item["company_name"], city="Portugal")
        return item, dom

    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futures = [ex.submit(_resolve_one, it) for it in pending]
        for fut in as_completed(futures):
            try:
                it, dom = fut.result()
                if dom:
                    it["website_or_domain"] = dom
            except Exception:
                pass


def harvest_all_consortia(
    output_path: str = DEFAULT_OUTPUT_PATH,
    resolve_via_serper: bool = True,
) -> Dict[str, Any]:
    """Executa a extração das 5 fontes oficiais, filtra blacklist e grava o JSON estruturado."""
    sources: List[Tuple[str, List[Dict[str, Any]]]] = [
        ("fromfossiltoforest.pt", harvest_from_fossil_to_forest()),
        ("pactobioeconomiaazul.pt", harvest_pacto_bioeconomia_azul()),
        ("bioshoes4all.pt", harvest_bioshoes4all()),
        ("smartwasteportugal.com", harvest_smart_waste_portugal()),
        ("pactoplasticos.pt", harvest_pacto_plasticos()),
        ("apip.pt", harvest_apip()),
        ("apquimica.pt", harvest_apquimica()),
    ]

    all_candidates: List[Dict[str, Any]] = []
    counts_by_source: Dict[str, int] = {}
    for src_key, items in sources:
        counts_by_source[src_key] = len(items)
        all_candidates.extend(items)

    _enrich_missing_domains(all_candidates, resolve_via_serper=resolve_via_serper)

    # Filtro final pós-resolução de domínio + deduplicação intra-fonte por domínio
    filtered: List[Dict[str, Any]] = []
    seen_intra: set = set()
    final_counts: Dict[str, int] = {k: 0 for k in counts_by_source}
    src_map = {
        "Agenda From Fossil to Forest": "fromfossiltoforest.pt",
        "Pacto da Bioeconomia Azul": "pactobioeconomiaazul.pt",
        "Agenda BioShoes4All": "bioshoes4all.pt",
        "Smart Waste Portugal": "smartwasteportugal.com",
        "Pacto Português para os Plásticos": "pactoplasticos.pt",
        "APIP": "apip.pt",
        "APQuímica": "apquimica.pt",
    }
    for c in all_candidates:
        dom = c.get("website_or_domain", "")
        if _is_consortium_blocked(c["company_name"], dom, c.get("raw_description", "")):
            continue
        sk = src_map.get(c["source_consortium"], c["source_consortium"])
        if dom:
            intra_key = (sk, dom)
            if intra_key in seen_intra:
                continue
            seen_intra.add(intra_key)
        filtered.append(c)
        final_counts[sk] = final_counts.get(sk, 0) + 1

    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(filtered, f, ensure_ascii=False, indent=2)

    return {
        "output_path": output_path,
        "total_candidates": len(filtered),
        "counts_by_source": final_counts,
    }


if __name__ == "__main__":
    summary = harvest_all_consortia()
    print(json.dumps(summary, ensure_ascii=False, indent=2))
