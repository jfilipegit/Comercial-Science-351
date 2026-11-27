"""
Ronda Adicional Dedicada aos 3 Portais Estruturados de Espanha:
1. SERNAUTO (`directorio-proveedores/wp-json/wp/v2/empresas`, 162 fornecedores automóvel — CNAE 29)
2. AVECAL (`avecal.es/asociados/`, ~150 fabricantes de calçado — CNAE 15)
3. CORDIS UE (`country=ES`, `activityType=PRC` via API Search JSON + Project Detail XML oficial)

Aplica validação industrial estrita (blacklist reforçada), deduplicação contra a BD existente,
checkpoint em `spain_harvest_checkpoints` e aciona o RAG Global (com Blindagem PI/FTO) + Waterfall.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import html
import json
import re
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Tuple

import requests
from bs4 import BeautifulSoup

from db_core import get_db_connection
from scientific_engine.config import DB_PATH
from .enrichment import _extract_domain, _is_clean_corporate_domain, _strip_accents
from .spain_deep_expansion import (
    CORDIS_ES_TOPICS,
    _is_clean_industrial_candidate,
    _resolve_website_fast_es,
)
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
    _load_existing_maps,
    _upsert_es_lead_and_signal,
)

SERNAUTO_SKIP_DOMAINS = {
    "sernauto.es", "spainautoparts.com", "recambiosdeconfianza.com", "move2future.es",
    "m2f.es", "autopos.es", "posventa.info", "wordpress.org", "complianz.io",
}


# =============================================================================
# 1. SERNAUTO — WP-JSON OFICIAL (162 FORNECEDORES AUTOMÓVEL · CNAE 29)
# =============================================================================
def _extract_sernauto_company_website(profile_url: str, cname: str) -> str:
    try:
        r = requests.get(profile_url, headers=BROWSER_HEADERS, timeout=8, allow_redirects=True)
        if r.status_code != 200:
            return ""
        soup = BeautifulSoup(r.text[:160000], "html.parser")
        for a in soup.find_all("a", href=True):
            href = str(a.get("href") or "").strip()
            if not href.startswith("http"):
                continue
            dom = _extract_domain(href)
            if not dom or dom in SERNAUTO_SKIP_DOMAINS or "sernauto" in dom:
                continue
            if not _is_clean_corporate_domain(dom):
                continue
            is_noise, _ = classify_es_lead_noise(cname, f"https://{dom}")
            if not is_noise:
                return f"https://{dom}"
    except Exception:
        pass
    return ""


def harvest_sernauto_wp_json(
    conn: Any,
    by_dom: Dict[str, int],
    by_name: Dict[str, int],
) -> Dict[str, int]:
    cname_key = "SERNAUTO Diretório Oficial (WP-JSON · CNAE 29)"
    group_label = "F. Automóvel & Compósitos (CNAE 29)"
    found = validated = dedup = imported = 0
    _update_checkpoint(conn, cname_key, group_label, 0, 0, 0, 0, 0, "running")

    items_raw: List[Tuple[str, str]] = []
    for pg in range(1, 5):
        try:
            r = requests.get(
                "https://www.sernauto.es/directorio-proveedores/wp-json/wp/v2/empresas",
                params={"per_page": 100, "page": pg},
                headers=BROWSER_HEADERS,
                timeout=12,
            )
            if r.status_code != 200:
                break
            batch = r.json()
            if not isinstance(batch, list) or not batch:
                break
            for it in batch:
                title = html.unescape(re.sub(r"<[^>]+>", "", str((it.get("title") or {}).get("rendered") or ""))).strip()
                link = str(it.get("link") or "").strip()
                if title and link:
                    items_raw.append((title, link))
            total_pages = int(r.headers.get("X-WP-TotalPages", "1") or 1)
            if pg >= total_pages:
                break
        except Exception:
            break

    found = len(items_raw)

    def _resolve_sern(pair: Tuple[str, str]) -> Tuple[str, str, str]:
        title, link = pair
        web = _extract_sernauto_company_website(link, title)
        if not web:
            web = _resolve_website_fast_es(title)
        return title, link, web

    resolved: List[Tuple[str, str, str]] = []
    with ThreadPoolExecutor(max_workers=14) as pool:
        futs = [pool.submit(_resolve_sern, p) for p in items_raw]
        for fut in as_completed(futs):
            resolved.append(fut.result())

    for title, link, web in resolved:
        if not web or not _is_clean_industrial_candidate(title, web, cnae="2932", has_tech_sig=True):
            continue
        st = _upsert_es_lead_and_signal(
            conn, by_dom, by_name,
            company_name=title, website=web, cnae="2932",
            connector_name=cname_key, signal_type="Diretório Oficial ES",
            signal_title=f"Fornecedor Automóvel Oficial SERNAUTO: {title}",
            signal_snippet=f"Membro verificado no Directorio de Proveedores SERNAUTO ({link}).",
            source_url=link, city="Espanha", score_boost=8,
        )
        if st == "imported":
            validated += 1; imported += 1
        elif st == "deduplicated":
            validated += 1; dedup += 1

    _update_checkpoint(conn, cname_key, group_label, 2, found, validated, dedup, imported, "completed")
    return {"found": found, "validated": validated, "dedup": dedup, "imported": imported}


# =============================================================================
# 2. AVECAL — DIRETÓRIO OFICIAL DE ASSOCIADOS CALÇADO (CNAE 15)
# =============================================================================
def harvest_avecal_directory(
    conn: Any,
    by_dom: Dict[str, int],
    by_name: Dict[str, int],
) -> Dict[str, int]:
    cname_key = "AVECAL Diretório Oficial (Calçado CNAE 15)"
    group_label = "E. Diretórios Oficiais Diretos"
    found = validated = dedup = imported = 0
    _update_checkpoint(conn, cname_key, group_label, 0, 0, 0, 0, 0, "running")

    names: List[str] = []
    seen_norm = set()
    try:
        r = requests.get("https://avecal.es/asociados/", headers=BROWSER_HEADERS, timeout=12)
        if r.status_code == 200:
            soup = BeautifulSoup(r.text, "html.parser")
            for el in soup.find_all(["li", "p", "td", "div", "span", "a"]):
                txt = el.get_text(" ", strip=True)
                if not txt or len(txt) < 5 or len(txt) > 85:
                    continue
                low = txt.lower()
                if not re.search(r"\b(s\.l\.?u?\.?|s\.a\.?u?\.?|s\.coop\.?)\b", low):
                    continue
                if any(b in low for b in ("avecal", "distribucion", "distribución", "comercial ", "almacenes ", "import ", "export ", "consult", "abogad")):
                    continue
                norm = _strip_accents(txt).lower().strip()
                if norm not in seen_norm:
                    seen_norm.add(norm)
                    names.append(txt.title() if txt.isupper() else txt)
    except Exception:
        pass

    found = len(names)

    def _res_av(nm: str) -> Tuple[str, str]:
        if _strip_accents(nm).lower().strip() in by_name:
            return nm, "__EXISTING__"
        return nm, _resolve_website_fast_es(nm)

    resolved: List[Tuple[str, str]] = []
    with ThreadPoolExecutor(max_workers=16) as pool:
        futs = [pool.submit(_res_av, nm) for nm in names]
        for fut in as_completed(futs):
            resolved.append(fut.result())

    for nm, web in resolved:
        if web == "__EXISTING__":
            lid = by_name.get(_strip_accents(nm).lower().strip())
            if lid:
                c = conn.cursor()
                c.execute("SELECT website FROM leads WHERE id = ?", (lid,))
                wr = c.fetchone()
                web = str(wr[0]) if wr and wr[0] else ""
        if not web or not _is_clean_industrial_candidate(nm, web, cnae="1520", has_tech_sig=True):
            continue
        st = _upsert_es_lead_and_signal(
            conn, by_dom, by_name,
            company_name=nm, website=web, cnae="1520",
            connector_name=cname_key, signal_type="Diretório Oficial ES",
            signal_title=f"Fabricante de Calçado Oficial AVECAL: {nm}",
            signal_snippet="Fabricante de calçado e componentes listado oficialmente em avecal.es/asociados/.",
            source_url="https://avecal.es/asociados/", city="Alicante / Elche", score_boost=6,
        )
        if st == "imported":
            validated += 1; imported += 1
        elif st == "deduplicated":
            validated += 1; dedup += 1

    _update_checkpoint(conn, cname_key, group_label, 1, found, validated, dedup, imported, "completed")
    return {"found": found, "validated": validated, "dedup": dedup, "imported": imported}


# =============================================================================
# 3. CORDIS UE (country=ES, activityType=PRC) — XML OFICIAL POR PROJETO
# =============================================================================
def _local_tag(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _fetch_cordis_project_es_prcs_xml(proj_id: str) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    try:
        r = requests.get(
            f"https://cordis.europa.eu/project/id/{proj_id}",
            params={"format": "xml"},
            headers=BROWSER_HEADERS,
            timeout=12,
        )
        if r.status_code != 200 or not r.text:
            return out
        root = ET.fromstring(r.text)
        for el in root.iter():
            if _local_tag(el.tag) != "organization":
                continue
            fields: Dict[str, str] = {}
            is_prc = False
            for child in el:
                ctag = _local_tag(child.tag)
                if ctag in ("legalName", "shortName", "vatNumber", "organizationUrl"):
                    fields[ctag] = (child.text or "").strip()
                elif ctag == "address":
                    for ac in child:
                        atag = _local_tag(ac.tag)
                        if atag in ("country", "city", "url"):
                            fields[atag] = (ac.text or "").strip()
            for sub in el.iter():
                if _local_tag(sub.tag) == "code" and (sub.text or "").strip().upper() == "PRC":
                    is_prc = True
                    break
            cc = fields.get("country", "").upper()
            lname = fields.get("legalName", "").strip()
            if cc == "ES" and is_prc and lname:
                vat = fields.get("vatNumber", "").upper().replace("ES", "").strip()
                web = fields.get("url") or fields.get("organizationUrl") or ""
                out.append({
                    "company_name": lname,
                    "website": web,
                    "city": fields.get("city", "") or "Espanha",
                    "cif": vat if CIF_PRIVATE_RE.fullmatch(vat) else "",
                    "proj_id": str(proj_id),
                })
    except Exception:
        pass
    return out


def harvest_cordis_es_prc_xml(
    conn: Any,
    by_dom: Dict[str, int],
    by_name: Dict[str, int],
    max_projects_per_topic: int = 18,
) -> Dict[str, int]:
    cname_key = "CORDIS UE (ES · activityType=PRC)"
    group_label = "C. Financiamento Público"
    found = validated = dedup = imported = 0
    _update_checkpoint(conn, cname_key, group_label, 0, 0, 0, 0, 0, "running")

    proj_to_cnae: Dict[str, Tuple[str, str]] = {}
    for topic, cnae in CORDIS_ES_TOPICS:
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
    with ThreadPoolExecutor(max_workers=12) as pool:
        futs = {pool.submit(_fetch_cordis_project_es_prcs_xml, pid): (pid, info) for pid, info in proj_to_cnae.items()}
        for fut in as_completed(futs):
            pid, (cnae, acr) = futs[fut]
            for org in fut.result():
                orgs_all.append((org, cnae, acr))

    # Deduplicar nomes dentro do lote CORDIS
    unique_orgs: List[Tuple[Dict[str, str], str, str]] = []
    seen_names = set()
    for org, cnae, acr in orgs_all:
        norm = _strip_accents(org["company_name"]).lower().strip()
        if norm not in seen_names:
            seen_names.add(norm)
            unique_orgs.append((org, cnae, acr))

    found = len(unique_orgs)

    def _res_cordis(tup: Tuple[Dict[str, str], str, str]) -> Tuple[Dict[str, str], str, str, str]:
        org, cnae, acr = tup
        web = (org.get("website") or "").strip()
        if web and not web.startswith("http"):
            web = "https://" + web
        dom = _extract_domain(web)
        if not dom or not _is_clean_corporate_domain(dom):
            if _strip_accents(org["company_name"]).lower().strip() in by_name:
                web = "__EXISTING__"
            else:
                web = _resolve_website_fast_es(org["company_name"])
        return org, cnae, acr, web

    resolved: List[Tuple[Dict[str, str], str, str, str]] = []
    with ThreadPoolExecutor(max_workers=16) as pool:
        futs = [pool.submit(_res_cordis, t) for t in unique_orgs]
        for fut in as_completed(futs):
            resolved.append(fut.result())

    for org, cnae, acr, web in resolved:
        cname = org["company_name"].title() if org["company_name"].isupper() else org["company_name"]
        if web == "__EXISTING__":
            lid = by_name.get(_strip_accents(org["company_name"]).lower().strip())
            if lid:
                c = conn.cursor()
                c.execute("SELECT website FROM leads WHERE id = ?", (lid,))
                wr = c.fetchone()
                web = str(wr[0]) if wr and wr[0] else ""
        if not web or not _is_clean_industrial_candidate(cname, web, cnae=cnae, has_tech_sig=True):
            continue
        st = _upsert_es_lead_and_signal(
            conn, by_dom, by_name,
            company_name=cname, website=web, cnae=cnae,
            connector_name=cname_key, signal_type="CORDIS I&D",
            signal_title=f"Consórcio CORDIS UE ({acr}) — {cname}",
            signal_snippet=f"Empresa privada espanhola (activityType=PRC) em projeto Horizon Europe/H2020 ({acr}, ID {org['proj_id']}).",
            source_url=f"https://cordis.europa.eu/project/id/{org['proj_id']}",
            city=org["city"], cif=org["cif"], score_boost=10,
        )
        if st == "imported":
            validated += 1; imported += 1
        elif st == "deduplicated":
            validated += 1; dedup += 1

    _update_checkpoint(conn, cname_key, group_label, len(CORDIS_ES_TOPICS), found, validated, dedup, imported, "completed")
    return {"found": found, "validated": validated, "dedup": dedup, "imported": imported}


def run_three_portals_round(db_path: Optional[str] = None) -> Dict[str, Any]:
    target_db = db_path or DB_PATH
    init_harvest_checkpoints_table(target_db)
    conn = get_db_connection(target_db)
    by_dom, by_name = _load_existing_maps(conn)

    res: Dict[str, Any] = {}
    res["SERNAUTO (WP-JSON · 162 Fornecedores Automóvel)"] = harvest_sernauto_wp_json(conn, by_dom, by_name)
    _trigger_live_background_workers()

    res["AVECAL (Diretório Oficial Calçado)"] = harvest_avecal_directory(conn, by_dom, by_name)
    _trigger_live_background_workers()

    res["CORDIS UE (ES · activityType=PRC · XML Oficial)"] = harvest_cordis_es_prc_xml(conn, by_dom, by_name)
    _trigger_live_background_workers()

    conn.close()
    return {
        "three_portals_summary": res,
        "harvest_progress": get_spain_harvest_progress(target_db),
    }


if __name__ == "__main__":
    out = run_three_portals_round()
    print(json.dumps(out["three_portals_summary"], ensure_ascii=False, indent=2))
    print("TOTAL_ES_IN_DB:", out["harvest_progress"]["total_es_leads_in_db"])
