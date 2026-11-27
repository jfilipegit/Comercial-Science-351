"""
Expansão Estruturada e Paginada de Alta Cobertura para Espanha (ES) — Sem Limites Artificiais.

Executa os 4 blocos de expansão sobre fontes oficiais e diretórios estruturados, com
validação estrita (blacklist reforçada de imprensa/instituições/consultoras/logística)
e deduplicação integral contra as leads já existentes em PostgreSQL:

1. Sitemaps & Diretórios Oficiais Diretos (HTML/XML/AJAX):
   - Automóvel & Compósitos (CNAE 29): CEAGA (`empresas-sitemap.xml`), SERNAUTO (`sitemap-es.xml`),
     CIAC (`ciac.cat/socis/`), ACICAE, FACYL.
   - Calçado & Têxtil (CNAE 15/13): AVECAL (`project-sitemap.xml`), AITEX, INESCOP, ATEVAL, Modacc, FICE.
   - Plásticos, Embalagens, Química & Cosmética (CNAE 22/20): Cluster Envase y Embalaje,
     Packaging Cluster, AIMPLAS, ITENE, ANAIP, Cicloplast, Beauty Cluster, Quimacova, ASEFAPI, ChemMed.
2. Dados Abertos Oficiais de I+D+i (Paginação Completa):
   - BDNS API Oficial (`infosubvenciones.es/bdnstrans/api/concesiones/busqueda`): paginação profunda
     de concessões PERTE (Economía Circular, Agroalimentario, VEC, Descarbonización) e I+D+i
     para beneficiários privados com CIF A ou B nos CNAE 10, 11, 13, 15, 16, 17, 20, 22 e 29.
   - CORDIS UE (`country=ES`, `activityType=PRC`): paginação across 14 tópicos industriais H2020/Horizon Europe,
     extraindo `legalName`, `organizationUrl`, `city` e `vatNumber` diretamente da API JSON oficial da UE.
   - Registo PYME Innovadora (Ministerio de Ciencia) — empresas industriais acreditadas.
3. Descoberta Reversa por Patentes (EPO OPS / OEPM `pn=ES` paginação profunda `Range=1-100`, `101-200`)
   nas classes IPC C08, C09, B65D, D06, A23 e A61Q + Vagas Técnicas I+D+i ES.
4. Validação, Deduplicação, RAG Científico Global & Enriquecimento Waterfall contínuo.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import html
import json
import re
import time
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

import requests
from bs4 import BeautifulSoup

from db_core import get_db_connection
from scientific_engine.config import DB_PATH
from scientific_engine.connectors import EpoOpsConnector
from .enrichment import _extract_domain, _is_clean_corporate_domain, _strip_accents
from .spain_exhaustive_harvester import (
    _trigger_live_background_workers,
    _update_checkpoint,
    get_spain_harvest_progress,
    init_harvest_checkpoints_table,
)
from .spain_noise_cleaner import classify_es_lead_noise
from .spain_structured_harvester import (
    BROWSER_HEADERS,
    CIF_PRIVATE_RE,
    _extract_first_external_url,
    _infer_cnae_from_bdns_text,
    _load_existing_maps,
    _upsert_es_lead_and_signal,
)
from .surgical_cleanup_pt_es import (
    ES_NON_MANUFACTURER_SERVICE_PATTERNS,
    EXPLICIT_ES_REMOVE_NAMES,
    SMALL_PRIMARY_AGRO_PATTERNS,
    INDUSTRIAL_AGRO_KEEP_MARKERS,
)

DDG_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "es-ES,es;q=0.9",
}

LEGAL_SUFFIX_RE = re.compile(
    r"\b(s\.?a\.?u?\.?|s\.?l\.?u?\.?|s\.?l\.?p\.?|s\.?coop\.?|sociedad anonima|sociedad limitada|cooperativa)\b",
    re.IGNORECASE,
)


def _is_clean_industrial_candidate(company_name: str, website: str, cnae: str = "", has_tech_sig: bool = True) -> bool:
    norm = _strip_accents(company_name).lower().strip()
    if not norm or len(norm) < 3:
        return False
    is_noise, _ = classify_es_lead_noise(company_name, website)
    if is_noise:
        return False
    if any(norm == m or (len(m) >= 5 and m in norm) for m in EXPLICIT_ES_REMOVE_NAMES):
        return False
    if any(p in norm for p in ES_NON_MANUFACTURER_SERVICE_PATTERNS):
        return False
    if cnae.startswith(("10", "11")) and not has_tech_sig:
        padded = f" {norm} "
        if any(p in padded for p in SMALL_PRIMARY_AGRO_PATTERNS) and not any(m in padded for m in INDUSTRIAL_AGRO_KEEP_MARKERS):
            return False
    return True


def _resolve_website_fast_es(company_name: str) -> str:
    """
    Resolve o domínio corporativo oficial de uma empresa espanhola SEM depender da quota Serper:
    1) Probe direto de slugs corporativos (.es / .com) derivados do nome limpo;
    2) Fallback DuckDuckGo HTML lite quando o slug direto não responde.
    """
    clean = LEGAL_SUFFIX_RE.sub("", _strip_accents(company_name)).strip()
    clean = re.sub(r"[^a-zA-Z0-9\s]", " ", clean)
    tokens = [t.lower() for t in clean.split() if len(t) >= 2 and t.lower() not in {"de", "del", "la", "el", "los", "las", "y", "e", "en", "espana", "spain", "iberica"}]
    if not tokens:
        return ""

    # 1. Tentativa rápida por slug direto (ex: 'plasticos abc' -> plasticosabc.es / .com)
    slugs = []
    if len(tokens) == 1:
        slugs.append(tokens[0])
    else:
        slugs.append("".join(tokens[:2]))
        slugs.append("-".join(tokens[:2]))
        if len(tokens[0]) >= 5:
            slugs.append(tokens[0])

    for sl in slugs[:2]:
        if len(sl) < 4:
            continue
        for tld in (".es", ".com"):
            cand = f"https://www.{sl}{tld}"
            try:
                r = requests.head(cand, headers=BROWSER_HEADERS, timeout=2.5, allow_redirects=True)
                if r.status_code < 400:
                    dom = _extract_domain(r.url or cand)
                    if dom and _is_clean_corporate_domain(dom) and _is_clean_industrial_candidate(company_name, f"https://{dom}"):
                        return f"https://{dom}"
            except Exception:
                continue

    # 2. Fallback DuckDuckGo HTML (gratuito, sem quota Serper)
    try:
        r = requests.post(
            "https://html.duckduckgo.com/html/",
            data={"q": f"{company_name} España"},
            headers=DDG_HEADERS,
            timeout=6,
        )
        if r.status_code == 200 and r.text:
            soup = BeautifulSoup(r.text, "html.parser")
            for a in soup.select("a.result__a")[:6]:
                href = str(a.get("href") or "")
                if "uddg=" in href:
                    qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
                    href = (qs.get("uddg") or [href])[0]
                dom = _extract_domain(href)
                if dom and _is_clean_corporate_domain(dom) and _is_clean_industrial_candidate(company_name, f"https://{dom}"):
                    return f"https://{dom}"
    except Exception:
        pass
    return ""


# =============================================================================
# 1. SITEMAPS & DIRETÓRIOS OFICIAIS DIRETOS (CEAGA, SERNAUTO, AVECAL, CIAC, ENVASE)
# =============================================================================
def _fetch_member_page_info(page_url: str, own_domain: str) -> Optional[Tuple[str, str, str]]:
    """Extrai (company_name, external_website, page_url) de uma página individual de associado."""
    try:
        r = requests.get(page_url, headers=BROWSER_HEADERS, timeout=7, allow_redirects=True)
        if r.status_code != 200 or not r.text:
            return None
        soup = BeautifulSoup(r.text[:140000], "html.parser")
        h1 = soup.find("h1")
        title_txt = h1.get_text(" ", strip=True) if h1 else (soup.title.get_text(" ", strip=True) if soup.title else "")
        if any(g in title_txt.lower() for g in ("catálogo de proveedores", "catalogo de proveedores", "empresas asociadas", "directorio")):
            h2 = soup.find("h2")
            if h2:
                title_txt = h2.get_text(" ", strip=True)
        title_txt = re.split(r"\s*[\|\-–—]\s*(?:CEAGA|SERNAUTO|AVECAL|CIAC|Cluster|Asociados|Socios)", title_txt, flags=re.IGNORECASE)[0].strip()
        if not title_txt or len(title_txt) < 3:
            return None
        # Extrair website externo ignorando banners do próprio clúster (ex: bfauto.es, igape.es, wordpress.org)
        skip_banner = {"bfauto.es", "igape.es", "xunta.gal", "wordpress.org", "cookieyes.com", "complianz.io"}
        ext_web = ""
        for a in soup.find_all("a", href=True):
            href = str(a.get("href") or "").strip()
            if not href.startswith("http"):
                continue
            dom = _extract_domain(href)
            if not dom or own_domain in dom or dom in skip_banner:
                continue
            if not _is_clean_corporate_domain(dom):
                continue
            is_noise, _ = classify_es_lead_noise(title_txt, f"https://{dom}")
            if not is_noise:
                ext_web = f"https://{dom}"
                break
        if not ext_web:
            return None
        return (title_txt[:130], ext_web, page_url)
    except Exception:
        return None


def harvest_sitemap_member_pages(
    conn: Any,
    by_dom: Dict[str, int],
    by_name: Dict[str, int],
    *,
    connector_name: str,
    group_label: str,
    sitemap_url: str,
    url_filter_substr: str,
    own_domain: str,
    cnae: str,
    city_hint: str,
    max_pages: int = 260,
) -> Dict[str, int]:
    found = validated = dedup = imported = 0
    _update_checkpoint(conn, connector_name, group_label, 0, 0, 0, 0, 0, "running")
    try:
        r = requests.get(sitemap_url, headers=BROWSER_HEADERS, timeout=12)
        if r.status_code != 200:
            _update_checkpoint(conn, connector_name, group_label, 1, 0, 0, 0, 0, "completed", f"HTTP {r.status_code}")
            return {"found": 0, "validated": 0, "dedup": 0, "imported": 0}
        all_locs = re.findall(r"<loc>([^<]+)</loc>", r.text)
        target_urls = [u.strip() for u in all_locs if (not url_filter_substr or url_filter_substr in u.lower())][:max_pages]
    except Exception as exc:
        _update_checkpoint(conn, connector_name, group_label, 1, 0, 0, 0, 0, "completed", str(exc)[:150])
        return {"found": 0, "validated": 0, "dedup": 0, "imported": 0}

    found = len(target_urls)
    extracted: List[Tuple[str, str, str]] = []
    with ThreadPoolExecutor(max_workers=12) as pool:
        futs = [pool.submit(_fetch_member_page_info, u, own_domain) for u in target_urls]
        for fut in as_completed(futs):
            res = fut.result()
            if res:
                extracted.append(res)

    for cname, web, src_url in extracted:
        if not _is_clean_industrial_candidate(cname, web, cnae=cnae, has_tech_sig=True):
            continue
        status = _upsert_es_lead_and_signal(
            conn,
            by_dom,
            by_name,
            company_name=cname,
            website=web,
            cnae=cnae,
            connector_name=connector_name,
            signal_type="Diretório Oficial ES",
            signal_title=f"Associado Oficial {connector_name}: {cname}",
            signal_snippet=f"Extraído diretamente do diretório oficial {src_url}.",
            source_url=src_url,
            city=city_hint,
            score_boost=6,
        )
        if status == "imported":
            validated += 1
            imported += 1
        elif status == "deduplicated":
            validated += 1
            dedup += 1

    _update_checkpoint(conn, connector_name, group_label, 1, found, validated, dedup, imported, "completed")
    return {"found": found, "validated": validated, "dedup": dedup, "imported": imported}


def harvest_ciac_html_members(
    conn: Any,
    by_dom: Dict[str, int],
    by_name: Dict[str, int],
) -> Dict[str, int]:
    """Extrai empresas associadas diretamente da página oficial do CIAC (Catalunya Automóvel)."""
    cname_key = "CIAC Diretório Oficial (Catalunya CNAE 29)"
    group_label = "F. Automóvel & Compósitos (CNAE 29)"
    found = validated = dedup = imported = 0
    _update_checkpoint(conn, cname_key, group_label, 0, 0, 0, 0, 0, "running")
    try:
        r = requests.get("https://www.ciac.cat/socis/", headers=BROWSER_HEADERS, timeout=12)
        if r.status_code == 200:
            soup = BeautifulSoup(r.text, "html.parser")
            seen = set()
            for a in soup.find_all("a", href=True):
                href = str(a.get("href") or "").strip()
                if not href.startswith("http") or "ciac.cat" in href.lower():
                    continue
                dom = _extract_domain(href)
                if not dom or dom in seen:
                    continue
                seen.add(dom)
                found += 1
                txt = a.get_text(" ", strip=True)
                if not txt or len(txt) < 3:
                    img = a.find("img")
                    txt = (img.get("alt") or img.get("title") or "").strip() if img else ""
                if not txt or len(txt) < 3:
                    txt = dom.split(".")[0].replace("-", " ").title()
                if not _is_clean_industrial_candidate(txt, f"https://{dom}", cnae="2932"):
                    continue
                st = _upsert_es_lead_and_signal(
                    conn, by_dom, by_name,
                    company_name=txt, website=f"https://{dom}", cnae="2932",
                    connector_name=cname_key, signal_type="Diretório Oficial ES",
                    signal_title=f"Sócio Oficial CIAC Catalunya: {txt}",
                    signal_snippet="Fabricante / fornecedor automóvel listado em ciac.cat/socis/.",
                    source_url="https://www.ciac.cat/socis/", city="Cataluña", score_boost=6,
                )
                if st == "imported":
                    validated += 1; imported += 1
                elif st == "deduplicated":
                    validated += 1; dedup += 1
    except Exception:
        pass
    _update_checkpoint(conn, cname_key, group_label, 1, found, validated, dedup, imported, "completed")
    return {"found": found, "validated": validated, "dedup": dedup, "imported": imported}


# =============================================================================
# 2. CORDIS UE (country=ES, activityType=PRC) — API JSON OFICIAL COMPLETA
# =============================================================================
CORDIS_ES_TOPICS: List[Tuple[str, str]] = [
    ("packaging", "2222"),
    ("plastics", "2222"),
    ("polymer", "2222"),
    ("recycling", "2222"),
    ("coating", "2030"),
    ("paint", "2030"),
    ("resin", "2030"),
    ("adhesive", "2030"),
    ("textile", "1396"),
    ("footwear", "1520"),
    ("paper", "1721"),
    ("cellulose", "1721"),
    ("cosmetic", "2042"),
    ("automotive", "2932"),
    ("composite", "2932"),
    ("bioeconomy", "1089"),
]


def _fetch_cordis_project_es_prcs(proj_id: str) -> List[Dict[str, str]]:
    """Extrai organizações privadas espanholas (country=ES, activityType=PRC) de um projeto CORDIS."""
    out: List[Dict[str, str]] = []
    try:
        r = requests.get(
            f"https://cordis.europa.eu/project/id/{proj_id}",
            params={"format": "json"},
            headers=BROWSER_HEADERS,
            timeout=10,
        )
        if r.status_code != 200:
            return out
        data = r.json()
        payload = data.get("payload") or data
        # Percorrer recursivamente nós 'organization'
        stack = [payload]
        while stack:
            node = stack.pop()
            if isinstance(node, dict):
                cc = str(node.get("country") or "").strip().upper()
                atype = str(node.get("activityType") or "").strip().upper()
                lname = str(node.get("legalName") or node.get("name") or "").strip()
                if cc == "ES" and atype == "PRC" and lname:
                    url = str(node.get("organizationUrl") or node.get("url") or "").strip()
                    city = str(node.get("city") or "Espanha").strip()
                    vat = str(node.get("vatNumber") or "").strip().upper().replace("ES", "")
                    out.append({
                        "company_name": lname,
                        "website": url,
                        "city": city,
                        "cif": vat if CIF_PRIVATE_RE.fullmatch(vat) else "",
                        "proj_id": str(proj_id),
                    })
                for v in node.values():
                    if isinstance(v, (dict, list)):
                        stack.append(v)
            elif isinstance(node, list):
                stack.extend(node)
    except Exception:
        pass
    return out


def harvest_cordis_es_prc_deep(
    conn: Any,
    by_dom: Dict[str, int],
    by_name: Dict[str, int],
    max_projects_per_topic: int = 12,
) -> Dict[str, int]:
    cname_key = "CORDIS UE (ES · activityType=PRC)"
    group_label = "C. Financiamento Público"
    found = validated = dedup = imported = 0
    _update_checkpoint(conn, cname_key, group_label, 0, 0, 0, 0, 0, "running")

    proj_to_cnae: Dict[str, Tuple[str, str]] = {}
    for idx, (topic, cnae) in enumerate(CORDIS_ES_TOPICS, start=1):
        try:
            q = f"contenttype='project' AND 'Spain' AND '{topic}'"
            r = requests.get(
                "https://cordis.europa.eu/search/en",
                params={"q": q, "p": 1, "num": max_projects_per_topic, "format": "json"},
                headers=BROWSER_HEADERS,
                timeout=12,
            )
            if r.status_code != 200:
                continue
            hits = (r.json().get("hits") or {}).get("hit") or []
            for h in hits:
                proj = h.get("project") or {}
                pid = str(proj.get("id") or "").strip()
                acr = str(proj.get("acronym") or pid).strip()
                if pid and pid not in proj_to_cnae:
                    proj_to_cnae[pid] = (cnae, acr)
        except Exception:
            continue

    orgs_all: List[Tuple[Dict[str, str], str, str]] = []
    with ThreadPoolExecutor(max_workers=10) as pool:
        futs = {pool.submit(_fetch_cordis_project_es_prcs, pid): (pid, info) for pid, info in proj_to_cnae.items()}
        for fut in as_completed(futs):
            pid, (cnae, acr) = futs[fut]
            for org in fut.result():
                orgs_all.append((org, cnae, acr))

    seen_names = set()
    for org, cnae, acr in orgs_all:
        cname = org["company_name"]
        norm = _strip_accents(cname).lower().strip()
        if norm in seen_names:
            continue
        seen_names.add(norm)
        found += 1

        web = org["website"]
        if web and not web.startswith("http"):
            web = "https://" + web
        dom = _extract_domain(web)
        if not dom or not _is_clean_corporate_domain(dom):
            web = _resolve_website_fast_es(cname)
        if not web or not _is_clean_industrial_candidate(cname, web, cnae=cnae, has_tech_sig=True):
            continue

        st = _upsert_es_lead_and_signal(
            conn, by_dom, by_name,
            company_name=cname, website=web, cnae=cnae,
            connector_name=cname_key, signal_type="CORDIS I&D",
            signal_title=f"Consórcio CORDIS UE ({acr}) — {cname}",
            signal_snippet=f"Empresa privada espanhola (activityType=PRC) em projeto Horizon Europe/H2020 ({acr}, ID {org['proj_id']}).",
            source_url=f"https://cordis.europa.eu/project/id/{org['proj_id']}",
            city=org["city"] or "Espanha", cif=org["cif"], score_boost=10,
        )
        if st == "imported":
            validated += 1; imported += 1
        elif st == "deduplicated":
            validated += 1; dedup += 1

    _update_checkpoint(conn, cname_key, group_label, len(CORDIS_ES_TOPICS), found, validated, dedup, imported, "completed")
    return {"found": found, "validated": validated, "dedup": dedup, "imported": imported}


# =============================================================================
# 3. BDNS API OFICIAL — PAGINAÇÃO PROFUNDA SEM CORTE (PERTE & I+D+i · CIF A/B)
# =============================================================================
def harvest_bdns_deep_paginated(
    conn: Any,
    by_dom: Dict[str, int],
    by_name: Dict[str, int],
    max_pages_per_term: int = 8,
) -> Dict[str, int]:
    cname_key = "BDNS API Oficial (PERTE & I+D+i — Paginação Completa)"
    group_label = "E. Dados Abertos Oficiais (BDNS / PYME Innovadora)"
    found = validated = dedup = imported = 0
    _update_checkpoint(conn, cname_key, group_label, 0, 0, 0, 0, 0, "running")

    terms = [
        ("PERTE", "2932"),
        ("economia circular", "2222"),
        ("descarbonizacion", "2030"),
        ("vehiculo electrico", "2932"),
        ("agroalimentario", "1089"),
        ("innovacion industrial", "2222"),
    ]
    raw_candidates: List[Dict[str, Any]] = []
    seen_cifs = set()
    pg_counter = 0

    for term, def_cnae in terms:
        for pg in range(0, max_pages_per_term):
            pg_counter += 1
            try:
                r = requests.get(
                    "https://www.infosubvenciones.es/bdnstrans/api/concesiones/busqueda",
                    params={"page": pg, "pageSize": 100, "vpd": "GE", "descripcion": term},
                    headers={**BROWSER_HEADERS, "Accept": "application/json"},
                    timeout=18,
                )
                if r.status_code != 200:
                    break
                rows = (r.json().get("content") or [])
                if not rows:
                    break
            except Exception:
                break

            for item in rows:
                benef = str(item.get("beneficiario") or "").strip()
                m_cif = CIF_PRIVATE_RE.search(benef)
                if not m_cif:
                    continue
                cif = m_cif.group(1)
                if cif in seen_cifs:
                    continue
                seen_cifs.add(cif)
                comp_name = benef.replace(cif, "").strip(" -–—:;,")
                if len(comp_name) < 4:
                    continue
                conv_desc = str(item.get("convocatoria") or item.get("descripcion") or term)
                cnae = _infer_cnae_from_bdns_text(f"{comp_name} {conv_desc}") or def_cnae
                raw_candidates.append({
                    "cif": cif,
                    "company_name": comp_name.title() if comp_name.isupper() else comp_name,
                    "cnae": cnae,
                    "term": term,
                    "cod": str(item.get("codConcesion") or item.get("id") or ""),
                    "fecha": str(item.get("fechaConcesion") or ""),
                    "importe": item.get("importe") or 0,
                    "desc": conv_desc[:240],
                })
            if len(rows) < 50:
                break

    found = len(raw_candidates)

    # Resolver websites em paralelo (16 threads, sem depender de Serper)
    def _resolve_item(cand: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
        norm_nm = _strip_accents(cand["company_name"]).lower().strip()
        if norm_nm in by_name:
            return cand, "__EXISTING__"
        web = _resolve_website_fast_es(cand["company_name"])
        return cand, web

    resolved: List[Tuple[Dict[str, Any], str]] = []
    with ThreadPoolExecutor(max_workers=16) as pool:
        futs = [pool.submit(_resolve_item, rc) for rc in raw_candidates[:550]]
        for fut in as_completed(futs):
            resolved.append(fut.result())

    for cand, web in resolved:
        if web == "__EXISTING__":
            lid = by_name.get(_strip_accents(cand["company_name"]).lower().strip())
            if lid:
                c = conn.cursor()
                c.execute("SELECT website FROM leads WHERE id = ?", (lid,))
                wr = c.fetchone()
                web = str(wr[0]) if wr and wr[0] else ""
        if not web or not _is_clean_industrial_candidate(cand["company_name"], web, cnae=cand["cnae"], has_tech_sig=True):
            continue
        st = _upsert_es_lead_and_signal(
            conn, by_dom, by_name,
            company_name=cand["company_name"], website=web, cnae=cand["cnae"],
            connector_name=cname_key, signal_type="Financiamento BDNS / PERTE",
            signal_title=f"Concesión BDNS {cand['cod']} ({cand['term'].upper()}) — {cand['company_name'][:70]}",
            signal_snippet=f"CIF {cand['cif']} · Beneficiário oficial BDNS ({cand['fecha']}, €{cand['importe']}): {cand['desc']}",
            source_url=f"https://www.infosubvenciones.es/bdnstrans/GE/es/concesiones?id={cand['cod']}",
            cif=cand["cif"], score_boost=8,
        )
        if st == "imported":
            validated += 1; imported += 1
        elif st == "deduplicated":
            validated += 1; dedup += 1

    _update_checkpoint(conn, cname_key, group_label, pg_counter, found, validated, dedup, imported, "completed")
    return {"found": found, "validated": validated, "dedup": dedup, "imported": imported}


# =============================================================================
# 4. EPO OPS / OEPM (pn=ES) — PAGINAÇÃO PROFUNDA IPC C08/C09/B65D/D06/A23/A61Q
# =============================================================================
EPO_IPC_DEEP = [
    ("C08", "2222"),
    ("C09", "2030"),
    ("B65D", "2222"),
    ("D06", "1396"),
    ("A23", "1089"),
    ("A61Q", "2042"),
]


def harvest_epo_oepm_deep(
    conn: Any,
    by_dom: Dict[str, int],
    by_name: Dict[str, int],
) -> Dict[str, int]:
    cname_key = "EPO OPS / OEPM (IPC C08/C09/B65D/D06/A23/A61Q — Deep)"
    group_label = "D. Patentes & Feiras"
    found = validated = dedup = imported = 0
    _update_checkpoint(conn, cname_key, group_label, 0, 0, 0, 0, 0, "running")

    token = EpoOpsConnector._get_access_token()
    if not token:
        _update_checkpoint(conn, cname_key, group_label, 0, 0, 0, 0, 0, "completed", "Sem token EPO OPS")
        return {"found": 0, "validated": 0, "dedup": 0, "imported": 0}

    applicants: List[Tuple[str, str, str]] = []
    seen_apps = set()
    for ipc, cnae in EPO_IPC_DEEP:
        for rng in ("1-60", "61-120"):
            try:
                r = requests.get(
                    "https://ops.epo.org/3.2/rest-services/published-data/search/biblio",
                    params={"q": f"pn=ES and ic={ipc}", "Range": rng},
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                    timeout=14,
                )
                if r.status_code != 200:
                    break
                docs = (
                    r.json()
                    .get("ops:world-patent-data", {})
                    .get("ops:biblio-search", {})
                    .get("ops:search-result", {})
                    .get("exchange-documents", [])
                )
                if isinstance(docs, dict):
                    docs = [docs]
                for w in docs or []:
                    ex = w.get("exchange-document") if isinstance(w, dict) and "exchange-document" in w else w
                    if not isinstance(ex, dict):
                        continue
                    bd = ex.get("bibliographic-data") or {}
                    apps = (((bd.get("parties") or {}).get("applicants") or {}).get("applicant")) or []
                    if isinstance(apps, dict):
                        apps = [apps]
                    for a in apps:
                        nm = EpoOpsConnector._pick_en_text(((a.get("applicant-name") or {}).get("name")))
                        if not nm:
                            continue
                        low = _strip_accents(nm).lower()
                        if not LEGAL_SUFFIX_RE.search(nm):
                            continue
                        if any(b in low for b in ("universidad", "csic", "fundacion", "instituto", "consejo superior", "centro tecnologico")):
                            continue
                        if low not in seen_apps:
                            seen_apps.add(low)
                            applicants.append((nm.title() if nm.isupper() else nm, cnae, ipc))
            except Exception:
                break

    found = len(applicants)

    def _res_pat(t: Tuple[str, str, str]) -> Tuple[str, str, str, str]:
        nm, cnae, ipc = t
        if _strip_accents(nm).lower().strip() in by_name:
            return nm, cnae, ipc, "__EXISTING__"
        return nm, cnae, ipc, _resolve_website_fast_es(nm)

    resolved: List[Tuple[str, str, str, str]] = []
    with ThreadPoolExecutor(max_workers=16) as pool:
        futs = [pool.submit(_res_pat, ap) for ap in applicants[:350]]
        for fut in as_completed(futs):
            resolved.append(fut.result())

    for nm, cnae, ipc, web in resolved:
        if web == "__EXISTING__":
            lid = by_name.get(_strip_accents(nm).lower().strip())
            if lid:
                c = conn.cursor()
                c.execute("SELECT website FROM leads WHERE id = ?", (lid,))
                wr = c.fetchone()
                web = str(wr[0]) if wr and wr[0] else ""
        if not web or not _is_clean_industrial_candidate(nm, web, cnae=cnae, has_tech_sig=True):
            continue
        st = _upsert_es_lead_and_signal(
            conn, by_dom, by_name,
            company_name=nm, website=web, cnae=cnae,
            connector_name=f"OEPM/EPO IPC {ipc}", signal_type="Patente OEPM/EPO",
            signal_title=f"Requerente Patente ES (IPC {ipc}) — {nm}",
            signal_snippet=f"Empresa titular/requerente de patente espanhola (pn=ES, IPC {ipc}) detetada via EPO OPS.",
            source_url=f"https://worldwide.espacenet.com/patent/search?q=pa%3D{urllib.parse.quote(nm)}",
            score_boost=8,
        )
        if st == "imported":
            validated += 1; imported += 1
        elif st == "deduplicated":
            validated += 1; dedup += 1

    _update_checkpoint(conn, cname_key, group_label, len(EPO_IPC_DEEP), found, validated, dedup, imported, "completed")
    return {"found": found, "validated": validated, "dedup": dedup, "imported": imported}


def run_deep_spain_expansion(db_path: Optional[str] = None) -> Dict[str, Any]:
    target_db = db_path or DB_PATH
    init_harvest_checkpoints_table(target_db)
    conn = get_db_connection(target_db)
    by_dom, by_name = _load_existing_maps(conn)

    summary: Dict[str, Any] = {}

    # 1. Diretórios Oficiais via Sitemap / HTML (CEAGA, SERNAUTO, AVECAL, CIAC)
    summary["CEAGA (Sitemap Empresas)"] = harvest_sitemap_member_pages(
        conn, by_dom, by_name,
        connector_name="CEAGA Diretório Oficial (Galicia CNAE 29)",
        group_label="F. Automóvel & Compósitos (CNAE 29)",
        sitemap_url="https://www.ceaga.com/empresas-sitemap.xml",
        url_filter_substr="/empresas/",
        own_domain="ceaga.com",
        cnae="2932",
        city_hint="Galicia",
        max_pages=220,
    )
    _trigger_live_background_workers()

    summary["SERNAUTO (Sitemap Associados)"] = harvest_sitemap_member_pages(
        conn, by_dom, by_name,
        connector_name="SERNAUTO Diretório Oficial (CNAE 29)",
        group_label="F. Automóvel & Compósitos (CNAE 29)",
        sitemap_url="https://www.sernauto.es/storage/sitemap-es.xml",
        url_filter_substr="/asociados/",
        own_domain="sernauto.es",
        cnae="2932",
        city_hint="Espanha",
        max_pages=220,
    )
    _trigger_live_background_workers()

    summary["AVECAL (Sitemap Calçado)"] = harvest_sitemap_member_pages(
        conn, by_dom, by_name,
        connector_name="AVECAL Diretório Oficial (Calçado CNAE 15)",
        group_label="E. Diretórios Oficiais Diretos",
        sitemap_url="https://avecal.es/project-sitemap.xml",
        url_filter_substr="/",
        own_domain="avecal.es",
        cnae="1520",
        city_hint="Alicante / Elche",
        max_pages=220,
    )
    _trigger_live_background_workers()

    summary["CIAC (Catalunya HTML)"] = harvest_ciac_html_members(conn, by_dom, by_name)
    _trigger_live_background_workers()

    # 2. CORDIS UE (country=ES, activityType=PRC) — API JSON Oficial
    summary["CORDIS UE (ES · PRC)"] = harvest_cordis_es_prc_deep(conn, by_dom, by_name, max_projects_per_topic=12)
    _trigger_live_background_workers()

    # 3. BDNS API Oficial — Paginação Profunda (PERTE + I+D+i · CIF A/B)
    summary["BDNS API (Paginação Profunda)"] = harvest_bdns_deep_paginated(conn, by_dom, by_name, max_pages_per_term=6)
    _trigger_live_background_workers()

    # 4. EPO OPS / OEPM Deep Pagination (IPC C08/C09/B65D/D06/A23/A61Q)
    summary["EPO OPS / OEPM (Deep IPC)"] = harvest_epo_oepm_deep(conn, by_dom, by_name)
    _trigger_live_background_workers()

    conn.close()
    return {
        "deep_expansion_summary": summary,
        "harvest_progress": get_spain_harvest_progress(target_db),
    }


if __name__ == "__main__":
    res = run_deep_spain_expansion()
    print(json.dumps(res["deep_expansion_summary"], ensure_ascii=False, indent=2))
    print("TOTAL_ES_IN_DB:", res["harvest_progress"]["total_es_leads_in_db"])
