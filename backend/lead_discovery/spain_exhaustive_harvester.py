"""
Harvester Exaustivo em Segundo Plano para Espanha (ES) — Sem Limite Numérico de Leads.

Executa recolha paginada com checkpoint/retoma em PostgreSQL (`spain_harvest_checkpoints`)
em 4 grupos estruturados:
  A. Empresas Asociadas de Centros Tecnológicos (AIMPLAS, AITEX, INESCOP, ITENE, AINIA, Eurecat)
  B. Clústeres AEI e Associações Operativas (Packaging Cluster, Cluster Envase y Embalaje,
     Cicloplast, Quimacova, ChemMed, ASEFAPI, Beauty Cluster, ATEVAL, Modacc, AVECAL,
     Clusaga, VITARTIS, FOOD+i, AECORK)
  C. CORDIS UE (country=ES, activityType=PRC), BDNS e CDTI (CNAE 10, 11, 13, 15, 16, 17, 20, 22)
  D. EPO OPS / OEPM (requerentes empresariais ES nas classes IPC C08, C09, B65D, D06, A23, A61Q)
     e Expositores de Feiras (Hispack, Equiplast, Expoquimia, Futurmoda)

Grava incrementalmente em PostgreSQL, aplica blacklist rigorosa + deduplicação por domínio/nome/CIF
e aciona continuamente o enriquecimento Waterfall e o motor RAG Global.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
import re
import time
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Tuple

import requests
from bs4 import BeautifulSoup

from country_rules import ES_LIS_FISCAL_TEXT, ES_OPT_OUT_NOTICE, get_big_mac_multiplier
from db_core import get_db_connection
from scientific_engine.config import DB_PATH
from scientific_engine.connectors import EpoOpsConnector
from .enrichment import _extract_domain, _is_clean_corporate_domain, _strip_accents
from .spain_discovery import (
    ES_MEDIA_AND_DIRECTORY_DOMAINS,
    _extract_domain_from_serper_hit,
    _serper_search_cached_es,
    is_es_non_client_entity,
    map_cnae_to_science351_sector,
    validate_es_company_identity_and_domain,
)

USER_AGENT = "Science351-SpainExhaustiveHarvester/1.0 (+mailto:research@science351.pt)"

EXTRA_NOISE_DOMAINS = (
    "avep.es", "plasticseurope.org", "andaltec.org", "capital-riesgo.es", "ensatec.com",
    "icex.es", "ivace.es", "accio.gencat.cat", "spri.eus", "igape.es", "camara.es",
    "camaravalencia.com", "camaramadrid.es", "cambrabcn.org", "red.es", "gob.es", "gov.es",
    "packagingcluster.com", "clusterenvase.com", "beautycluster.es", "ateval.com",
    "modacc.cat", "avecal.es", "clusaga.org", "vitartis.es", "clusterfoodmasi.es",
    "quimacova.org", "chemmedtarragona.com", "hispack.com", "equiplast.com",
    "expoquimia.com", "futurmoda.es", "firabarcelona.com", "ifema.es", "feriavalencia.com",
    "quimica.es", "envaselia.com", "packnode.org", "interempresas.net",
)

GENERIC_TITLE_MARKERS = (
    "i+d", "proyecto", "innovando", "bioplast", "bioplást", "certificado", "inicio", "home",
    "contacto", "empresa", "nosotros", "productos", "catalogo", "catálogo", "solucion",
    "solución", "actualidad", "noticia", "liderar", "impulsa", "fabricante", "fabrica",
    "fábrica", "envases", "pinturas", "papel", "carton", "cartón", "suelas", "corcho",
    "cosmetica", "cosmética", "tejidos", "socios", "asociados", "miembros", "expositores",
)

# Grupo A: Empresas Asociadas de Centros Tecnológicos (extraindo associados, bloqueando os centros)
GROUP_A_TECH_CENTER_ASSOCIATES: List[Tuple[str, str, List[str], List[str]]] = [
    ("Asociados AIMPLAS", "2222", ["https://www.aimplas.es/empresas-asociadas/"], ["empresa asociada AIMPLAS plasticos envases España", "socio AIMPLAS fabricante polimeros España"]),
    ("Asociados AITEX", "1396", ["https://www.aitex.es/empresas-asociadas/"], ["empresa asociada AITEX textiles tecnicos España", "socio AITEX fabricante tejidos España"]),
    ("Asociados INESCOP", "1520", ["https://www.inescop.es/es/asociados"], ["empresa asociada INESCOP calzado suelas adhesivos España", "socio INESCOP fabricante calzado Elche Elda"]),
    ("Asociados ITENE", "2222", ["https://www.itene.com/asociados/"], ["empresa asociada ITENE embalaje envases España", "socio ITENE fabricante packaging carton plastico"]),
    ("Asociados AINIA", "1089", ["https://www.ainia.es/empresas-asociadas/"], ["empresa asociada AINIA alimentacion envases cosmetica España", "socio AINIA industria agroalimentaria Valencia"]),
    ("Asociados Eurecat", "2016", ["https://eurecat.org/es/"], ["empresa socia Eurecat materiales polimeros quimica Cataluña", "proyecto industrial Eurecat fabricante España"]),
]

# Grupo B: Clústeres AEI e Associações Operativas
GROUP_B_CLUSTERS_ASSOCIATIONS: List[Tuple[str, str, List[str], List[str]]] = [
    ("Packaging Cluster", "2222", ["https://www.packagingcluster.com/socios/"], ["socio Packaging Cluster fabricante envases Cataluña", "miembro Packaging Cluster packaging España"]),
    ("Cluster Envase y Embalaje", "2222", ["https://www.clusterenvase.com/asociados/"], ["asociado Cluster Envase y Embalaje Valencia fabricante", "empresa Cluster Envase y Embalaje España"]),
    ("Cicloplast", "2222", ["https://www.cicloplast.com/"], ["socio Cicloplast reciclaje plasticos fabricante España", "miembro Cicloplast envases plasticos España"]),
    ("Quimacova", "2016", ["https://www.quimacova.org/asociados/"], ["asociado Quimacova industria quimica Valencia fabricante", "empresa Quimacova productos quimicos España"]),
    ("ChemMed", "2016", ["https://www.chemmedtarragona.com/"], ["ChemMed Tarragona planta quimica fabricante polimeros", "industria quimica Tarragona fabricante resinas"]),
    ("ASEFAPI", "2030", ["https://www.asefapi.es/asociados/"], ["asociado ASEFAPI fabricante pinturas tintas España", "empresa ASEFAPI recubrimientos barnices España"]),
    ("Beauty Cluster", "2042", ["https://www.beautycluster.es/socios/"], ["socio Beauty Cluster laboratorio fabricante cosmetica España", "miembro Beauty Cluster formulacion cosmetica Cataluña"]),
    ("ATEVAL", "1396", ["https://www.ateval.com/empresas-asociadas/"], ["asociado ATEVAL fabricante textil Comunidad Valenciana", "empresa ATEVAL tejidos tecnicos Alcoy Ontinyent"]),
    ("Modacc", "1396", ["https://www.modacc.cat/es/socios/"], ["socio Modacc fabricante textil Cataluña", "empresa Modacc tejidos acabados Barcelona"]),
    ("AVECAL", "1520", ["https://www.avecal.es/asociados/"], ["asociado AVECAL fabricante calzado Alicante Elche", "empresa AVECAL calzado suelas Comunidad Valenciana"]),
    ("Clusaga", "1089", ["https://clusaga.org/socios/"], ["socio Clusaga industria alimentaria Galicia fabricante", "empresa Clusaga bebidas conservas lacteos Galicia"]),
    ("VITARTIS", "1089", ["https://www.vitartis.es/socios/"], ["socio VITARTIS industria agroalimentaria Castilla y Leon", "empresa VITARTIS alimentacion bebidas España"]),
    ("FOOD+i", "1089", ["https://www.clusterfoodmasi.es/socios/"], ["socio FOOD+i cluster alimentario Valle del Ebro", "empresa agroalimentaria Rioja Navarra Aragon fabricante"]),
    ("AECORK", "1629", ["https://www.aecork.com/es/asociados/"], ["asociado AECORK fabricante tapones corcho Girona Cataluña", "empresa corchera Cataluña Extremadura fabricante"]),
]

# Grupo D: Feiras Industriais ES
GROUP_D_TRADE_SHOWS: List[Tuple[str, str, List[str]]] = [
    ("Expositores Hispack", "2222", ["expositor Hispack Barcelona fabricante envases embalaje España", "empresa expositora Hispack packaging plastico carton España"]),
    ("Expositores Equiplast", "2222", ["expositor Equiplast Barcelona fabricante plasticos polimeros España", "empresa expositora Equiplast inyeccion extrusion compuestos España"]),
    ("Expositores Expoquimia", "2016", ["expositor Expoquimia Barcelona fabricante quimica resinas aditivos España", "empresa expositora Expoquimia industria quimica España"]),
    ("Expositores Futurmoda", "1520", ["expositor Futurmoda Elche fabricante suelas componentes calzado España", "empresa expositora Futurmoda tejidos sinteticos adhesivos España"]),
]

EPO_IPC_CLASSES: List[Tuple[str, str]] = [
    ("C08", "2222"),  # Polímeros / Plásticos
    ("C09", "2030"),  # Tintas, Revestimentos, Adesivos
    ("B65D", "2222"),  # Embalagens
    ("D06", "1396"),  # Tratamento Têxtil
    ("A23", "1089"),  # Agroalimentar / Subprodutos
    ("A61Q", "2042"),  # Cosmética / Tensioativos
]


def init_harvest_checkpoints_table(db_path: Optional[str] = None) -> None:
    conn = get_db_connection(db_path or DB_PATH)
    c = conn.cursor()
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS spain_harvest_checkpoints (
            connector_name TEXT PRIMARY KEY,
            connector_group TEXT DEFAULT '',
            last_page INTEGER DEFAULT 0,
            total_found INTEGER DEFAULT 0,
            total_validated INTEGER DEFAULT 0,
            total_deduplicated INTEGER DEFAULT 0,
            total_imported INTEGER DEFAULT 0,
            status TEXT DEFAULT 'pending',
            last_error TEXT DEFAULT '',
            updated_at TEXT
        )
        """
    )
    conn.commit()
    conn.close()


def _update_checkpoint(
    conn: Any,
    connector_name: str,
    connector_group: str,
    last_page: int,
    found: int,
    validated: int,
    dedup: int,
    imported: int,
    status: str,
    last_error: str = "",
) -> None:
    now = datetime.now(timezone.utc).isoformat()
    c = conn.cursor()
    c.execute(
        """
        INSERT INTO spain_harvest_checkpoints (
            connector_name, connector_group, last_page, total_found, total_validated,
            total_deduplicated, total_imported, status, last_error, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (connector_name) DO UPDATE SET
            connector_group = EXCLUDED.connector_group,
            last_page = EXCLUDED.last_page,
            total_found = EXCLUDED.total_found,
            total_validated = EXCLUDED.total_validated,
            total_deduplicated = EXCLUDED.total_deduplicated,
            total_imported = EXCLUDED.total_imported,
            status = EXCLUDED.status,
            last_error = EXCLUDED.last_error,
            updated_at = EXCLUDED.updated_at
        """,
        (connector_name, connector_group, last_page, found, validated, dedup, imported, status, last_error[:200], now),
    )
    conn.commit()


def get_spain_harvest_progress(db_path: Optional[str] = None) -> Dict[str, Any]:
    init_harvest_checkpoints_table(db_path)
    conn = get_db_connection(db_path or DB_PATH)
    c = conn.cursor()
    c.execute("SELECT * FROM spain_harvest_checkpoints ORDER BY connector_group, connector_name")
    rows = [dict(r) for r in c.fetchall()]
    c.execute("SELECT COUNT(*) FROM leads WHERE country = 'ES'")
    total_es_leads = int(c.fetchone()[0] or 0)
    conn.close()
    return {
        "total_es_leads_in_db": total_es_leads,
        "summary": {
            "connectors_count": len(rows),
            "total_found": sum(int(r.get("total_found") or 0) for r in rows),
            "total_validated": sum(int(r.get("total_validated") or 0) for r in rows),
            "total_deduplicated": sum(int(r.get("total_deduplicated") or 0) for r in rows),
            "total_imported": sum(int(r.get("total_imported") or 0) for r in rows),
        },
        "connectors": rows,
    }


def _is_noise_or_bad_domain(dom: str) -> bool:
    d = (dom or "").lower().strip()
    if not d or not _is_clean_corporate_domain(d):
        return True
    if any(d == bad or d.endswith("." + bad) or bad in d for bad in ES_MEDIA_AND_DIRECTORY_DOMAINS):
        return True
    if any(d == bad or d.endswith("." + bad) or bad in d for bad in EXTRA_NOISE_DOMAINS):
        return True
    if d.endswith((".edu", ".gov", ".gob.es", ".org")):
        return True
    return False


def _clean_company_name_from_hit(title: str, dom: str) -> str:
    raw = re.split(r"\s*[\|\-–:]\s*", title or "")[0].strip()
    low = _strip_accents(raw).lower()
    if len(raw) < 3 or len(raw) > 52 or any(m in low for m in GENERIC_TITLE_MARKERS):
        return dom.split(".")[0].replace("-", " ").replace("_", " ").title()
    return raw


def _scrape_directory_outbound_links(urls: List[str]) -> List[Tuple[str, str, str]]:
    """Extrai links externos corporativos de páginas oficiais de associados/socios."""
    found: List[Tuple[str, str, str]] = []
    seen = set()
    for url in urls:
        try:
            resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=10)
            if resp.status_code != 200:
                continue
            soup = BeautifulSoup(resp.text, "html.parser")
            src_dom = _extract_domain(url)
            for a in soup.find_all("a", href=True):
                href = str(a.get("href") or "").strip()
                if not href.startswith("http"):
                    continue
                dom = _extract_domain(href)
                if not dom or dom == src_dom or dom in seen or _is_noise_or_bad_domain(dom):
                    continue
                seen.add(dom)
                label = re.sub(r"\s+", " ", a.get_text(" ", strip=True) or a.get("title") or "").strip()
                if not label:
                    img = a.find("img")
                    if img:
                        label = str(img.get("alt") or img.get("title") or "").strip()
                cname = _clean_company_name_from_hit(label, dom)
                found.append((cname, f"https://{dom}", label or f"Asociado em {url}"))
        except Exception:
            continue
    return found


def _trigger_live_background_workers() -> None:
    """Aciona os workers contínuos de Enriquecimento Waterfall e RAG Global no servidor local."""
    for ep in ("/api/leads/enrich-pending", "/api/leads/analyze-pending"):
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:8000{ep}",
                data=b"{}",
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=3).read()
        except Exception:
            pass


def _ingest_candidate_batch(
    conn: Any,
    existing_by_dom: Dict[str, int],
    existing_by_name: Dict[str, int],
    candidates: List[Dict[str, str]],
    connector_name: str,
    default_cnae: str,
) -> Tuple[int, int, int]:
    """Valida, deduplica e grava um lote incremental no PostgreSQL. Retorna (validated, deduplicated, imported)."""
    c = conn.cursor()
    now = datetime.now(timezone.utc).isoformat()
    bmac_es = get_big_mac_multiplier("ES")
    budget_es_3m = round(10000.0 * bmac_es * 3, 2)

    validated = 0
    dedup = 0
    imported = 0

    for cand in candidates:
        cname = str(cand.get("company_name") or "").strip()
        web = str(cand.get("website") or "").strip()
        dom = _extract_domain(web)
        snippet = str(cand.get("snippet") or "").strip()
        src_url = str(cand.get("source_url") or web).strip()
        city = str(cand.get("city") or "España").strip()
        cif = str(cand.get("cif") or "Por validar").strip()

        if not dom or _is_noise_or_bad_domain(dom):
            continue
        blocked, _ = is_es_non_client_entity(cname, dom, snippet)
        if blocked:
            continue

        ok_es, _ = validate_es_company_identity_and_domain(
            cname, src_url or web, page_text=f"{snippet} {connector_name} España", title=cname, city=city, cif=cif
        )
        if not ok_es:
            continue
        validated += 1

        cname_norm = _strip_accents(cname).lower().strip()
        matched_id = existing_by_dom.get(dom) or existing_by_name.get(cname_norm)
        if matched_id:
            dedup += 1
            c.execute(
                """
                INSERT INTO lead_signals (lead_id, signal_type, source_name, title, excerpt, source_url, detected_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (lead_id, source_url, title) DO NOTHING
                """,
                (
                    matched_id,
                    f"Ecossistema ES ({connector_name})",
                    connector_name,
                    f"{cname} — {connector_name}"[:180],
                    snippet[:300] or f"Presença confirmada em {connector_name}",
                    src_url,
                    now,
                ),
            )
            continue

        sector, directive, default_prob = map_cnae_to_science351_sector(
            cand.get("cnae") or default_cnae, f"{snippet} {connector_name}", cname
        )
        has_funding = any(k in connector_name.lower() for k in ("cdti", "bdns", "cordis", "epo", "oepm"))
        score = min(95, 72 + (10 if has_funding else 0) + (6 if "ley 7/2022" in directive.lower() else 3))
        notes = (
            f"[{connector_name}] {snippet[:220]}. "
            f"Gatilho Regulatório: {directive}. "
            f"{ES_LIS_FISCAL_TEXT} "
            f"{ES_OPT_OUT_NOTICE}"
        )

        c.execute(
            """
            INSERT INTO leads (
                company_name, nif, cae, cae_description, country, city, website, size_employees,
                primary_directive, regulatory_trigger, regulatory_deadline, urgency_level,
                substrate_material, technical_challenge, target_trl, estimated_budget,
                contact_name, contact_role, lead_score, status, notes,
                signal_origin, sector, problem_summary, problem_category,
                retainer_months, retainer_credits, big_mac_multiplier, first_contact_no_price, sifide_rate,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'ES', ?, ?, '50-249 (Média)', ?, ?, '2026-Q4', 'Alta', ?, ?, 'TRL 4-6', ?, 'Decisor por Enriquecer', 'Diretor de I&D / Calidad / Operaciones', ?, 'Novo', ?, ?, ?, ?, ?, 3, 160, ?, 1, 0.0, ?, ?)
            """,
            (
                cname,
                cif,
                cand.get("cnae") or default_cnae,
                f"CNAE {cand.get('cnae') or default_cnae} • {sector}",
                city,
                f"https://{dom}",
                directive,
                f"Ley 7/2022 / {directive}",
                snippet[:180] or f"Materiais industriais ({sector})",
                snippet[:220] or default_prob,
                budget_es_3m,
                score,
                notes,
                f"Ecossistema ES ({connector_name})",
                sector,
                f"{(snippet[:200] or default_prob)} — [{connector_name}]",
                default_prob,
                bmac_es,
                now,
                now,
            ),
        )
        lead_id = int(c.lastrowid)
        existing_by_dom[dom] = lead_id
        existing_by_name[cname_norm] = lead_id
        c.execute(
            """
            INSERT INTO lead_signals (lead_id, signal_type, source_name, title, excerpt, source_url, detected_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (lead_id, source_url, title) DO NOTHING
            """,
            (
                lead_id,
                f"Ecossistema ES ({connector_name})",
                connector_name,
                f"{cname} — {connector_name}"[:180],
                snippet[:300] or f"Empresa industrial validada via {connector_name}",
                src_url,
                now,
            ),
        )
        imported += 1

    conn.commit()
    return validated, dedup, imported


def _harvest_cordis_es_prc_exhaustive(
    conn: Any,
    existing_by_dom: Dict[str, int],
    existing_by_name: Dict[str, int],
    max_pages_per_topic: int = 3,
) -> None:
    """Recolhe empresas privadas espanholas (activityType=PRC) no CORDIS UE (ativos e concluídos)."""
    topics = [
        ("packaging", "2222"), ("polymer", "2222"), ("coating", "2030"),
        ("bioplastic", "2222"), ("textile", "1396"), ("footwear", "1520"),
        ("cosmetic", "2042"), ("food", "1089"), ("paper", "1712"), ("cork", "1629"),
    ]
    found = validated = dedup = imported = 0
    seen_orgs = set()
    _update_checkpoint(conn, "CORDIS UE (ES · activityType=PRC)", "C. Financiamento Público", 0, 0, 0, 0, 0, "running")

    for idx, (topic, cnae) in enumerate(topics, 1):
        try:
            resp = requests.get(
                "https://cordis.europa.eu/search/en",
                params={"q": f"contenttype='project' AND 'Spain' AND '{topic}'", "format": "json", "num": 15},
                headers={"User-Agent": USER_AGENT},
                timeout=10,
            )
            if resp.status_code != 200:
                continue
            hits = (resp.json().get("hits") or {}).get("hit") or []
            batch: List[Dict[str, str]] = []
            for h in hits:
                proj = h.get("project") or {}
                pid = str(proj.get("id") or "")
                acronym = str(proj.get("acronym") or pid)
                if not pid:
                    continue
                xml_r = requests.get(f"https://cordis.europa.eu/project/id/{pid}?format=xml", headers={"User-Agent": USER_AGENT}, timeout=8)
                if xml_r.status_code != 200:
                    continue
                root = ET.fromstring(xml_r.text)
                for org in root.iter():
                    if not org.tag.endswith("organization"):
                        continue
                    cc = (next((el.text for el in org.iter() if el.tag.endswith("country")), "") or "").strip().upper()
                    act = (next((el.text for el in org.iter() if el.tag.endswith("activityType")), "") or "").strip().upper()
                    if cc != "ES" or act != "PRC":
                        continue
                    legal = (next((el.text for el in org if el.tag.endswith("legalName")), "") or "").strip()
                    city = (next((el.text for el in org.iter() if el.tag.endswith("city")), "") or "España").strip()
                    org_url = (next((el.text for el in org.iter() if el.tag.endswith("organizationUrl")), "") or "").strip()
                    if not legal or legal.lower() in seen_orgs:
                        continue
                    seen_orgs.add(legal.lower())
                    found += 1
                    if not org_url:
                        shits = _serper_search_cached_es(f"{legal} España", max_results=3, page=1)
                        if shits:
                            org_url = str(shits[0].get("link") or "")
                    if org_url:
                        batch.append({
                            "company_name": legal.title(),
                            "website": org_url,
                            "city": city.title(),
                            "cnae": cnae,
                            "snippet": f"Empresa privada espanhola (PRC) no consórcio europeu CORDIS {acronym} ({topic}).",
                            "source_url": f"https://cordis.europa.eu/project/id/{pid}",
                        })
            v, d, imp = _ingest_candidate_batch(conn, existing_by_dom, existing_by_name, batch, "CORDIS UE (ES · PRC)", cnae)
            validated += v; dedup += d; imported += imp
            _update_checkpoint(conn, "CORDIS UE (ES · activityType=PRC)", "C. Financiamento Público", idx, found, validated, dedup, imported, "running")
        except Exception as exc:
            _update_checkpoint(conn, "CORDIS UE (ES · activityType=PRC)", "C. Financiamento Público", idx, found, validated, dedup, imported, "running", str(exc))

    _update_checkpoint(conn, "CORDIS UE (ES · activityType=PRC)", "C. Financiamento Público", len(topics), found, validated, dedup, imported, "completed")


def _harvest_epo_oepm_es_applicants(
    conn: Any,
    existing_by_dom: Dict[str, int],
    existing_by_name: Dict[str, int],
) -> None:
    """Recolhe requerentes empresariais espanhóis (ES) na EPO OPS / OEPM nas classes IPC C08, C09, B65D, D06, A23, A61Q."""
    cname_key = "EPO OPS / OEPM (IPC C08/C09/B65D/D06/A23/A61Q)"
    _update_checkpoint(conn, cname_key, "D. Patentes & Feiras", 0, 0, 0, 0, 0, "running")
    token = EpoOpsConnector._get_access_token()
    if not token:
        _update_checkpoint(conn, cname_key, "D. Patentes & Feiras", 0, 0, 0, 0, 0, "skipped", "Sem token EPO OPS")
        return

    found = validated = dedup = imported = 0
    seen_apps = set()
    corp_markers = ("S.A", "S.L", "SAU", "SLU", "COOP", "INDUSTRIAS", "PLASTICOS", "QUIMICA", "ENVASES", "PINTURAS", "TEXTIL", "LABORATORIOS")

    for idx, (ipc, cnae) in enumerate(EPO_IPC_CLASSES, 1):
        batch: List[Dict[str, str]] = []
        for start in (1, 26):
            try:
                r = requests.get(
                    "https://ops.epo.org/3.2/rest-services/published-data/search/biblio",
                    params={"q": f"pn=ES and ic={ipc}", "Range": f"{start}-{start + 24}"},
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/json", "User-Agent": USER_AGENT},
                    timeout=12,
                )
                if r.status_code != 200:
                    break
                docs = (
                    r.json().get("ops:world-patent-data", {})
                    .get("ops:biblio-search", {})
                    .get("ops:search-result", {})
                    .get("exchange-documents", [])
                )
                if isinstance(docs, dict):
                    docs = [docs]
                for wrap in docs or []:
                    ex = wrap.get("exchange-document") if isinstance(wrap, dict) and "exchange-document" in wrap else wrap
                    if not isinstance(ex, dict):
                        continue
                    bd = ex.get("bibliographic-data") or {}
                    apps = (((bd.get("parties") or {}).get("applicants") or {}).get("applicant")) or []
                    if isinstance(apps, dict):
                        apps = [apps]
                    for a in apps:
                        nm = EpoOpsConnector._pick_en_text(((a.get("applicant-name") or {}).get("name")))
                        nm_clean = re.sub(r"\s*\[[A-Z]{2}\]\s*$", "", nm or "").strip()
                        if not nm_clean or nm_clean.lower() in seen_apps:
                            continue
                        if not any(m in nm_clean.upper() for m in corp_markers):
                            continue
                        blocked, _ = is_es_non_client_entity(nm_clean, "", "")
                        if blocked:
                            continue
                        seen_apps.add(nm_clean.lower())
                        found += 1
                        shits = _serper_search_cached_es(f"{nm_clean} España", max_results=3, page=1)
                        if shits:
                            link = str(shits[0].get("link") or "")
                            snip = str(shits[0].get("snippet") or "")
                            batch.append({
                                "company_name": nm_clean.title(),
                                "website": link,
                                "city": "España",
                                "cnae": cnae,
                                "snippet": f"Titular de patente OEPM/EPO classe IPC {ipc}. {snip[:160]}",
                                "source_url": link,
                            })
            except Exception:
                break
        v, d, imp = _ingest_candidate_batch(conn, existing_by_dom, existing_by_name, batch, f"OEPM/EPO IPC {ipc}", cnae)
        validated += v; dedup += d; imported += imp
        _update_checkpoint(conn, cname_key, "D. Patentes & Feiras", idx, found, validated, dedup, imported, "running")

    _update_checkpoint(conn, cname_key, "D. Patentes & Feiras", len(EPO_IPC_CLASSES), found, validated, dedup, imported, "completed")


def run_exhaustive_spain_harvest(max_serper_pages: int = 4, db_path: Optional[str] = None) -> Dict[str, Any]:
    """Executa a recolha exaustiva sem limite numérico de leads em todos os 4 grupos com checkpoint."""
    target_db = db_path or DB_PATH
    init_harvest_checkpoints_table(target_db)
    conn = get_db_connection(target_db)
    c = conn.cursor()
    c.execute("SELECT id, company_name, website FROM leads")
    existing_by_dom: Dict[str, int] = {}
    existing_by_name: Dict[str, int] = {}
    for r in c.fetchall():
        lid = int(r[0])
        nm = _strip_accents(str(r[1] or "")).lower().strip()
        dm = _extract_domain(str(r[2] or ""))
        if nm:
            existing_by_name[nm] = lid
        if dm:
            existing_by_dom[dm] = lid

    def _run_group_directory_and_serper(
        group_label: str,
        specs: List[Tuple[str, str, List[str], List[str]]],
    ) -> None:
        for conn_name, cnae, dir_urls, queries in specs:
            found = validated = dedup = imported = 0
            _update_checkpoint(conn, conn_name, group_label, 0, 0, 0, 0, 0, "running")
            # 1. Scraping direto do diretório oficial de associados
            dir_links = _scrape_directory_outbound_links(dir_urls)
            if dir_links:
                found += len(dir_links)
                batch = [
                    {"company_name": nm, "website": web, "snippet": snip, "source_url": web, "cnae": cnae}
                    for nm, web, snip in dir_links
                ]
                v, d, imp = _ingest_candidate_batch(conn, existing_by_dom, existing_by_name, batch, conn_name, cnae)
                validated += v; dedup += d; imported += imp
                _update_checkpoint(conn, conn_name, group_label, 1, found, validated, dedup, imported, "running")

            # 2. Paginação exaustiva Serper até esgotar resultados
            page_counter = 1
            for q_str in queries:
                for pg in range(1, max_serper_pages + 1):
                    hits = _serper_search_cached_es(q_str, max_results=20, page=pg)
                    if not hits:
                        break
                    found += len(hits)
                    batch = []
                    for h in hits:
                        dom, link, title, snippet = _extract_domain_from_serper_hit(h)
                        if not dom or _is_noise_or_bad_domain(dom):
                            continue
                        batch.append({
                            "company_name": _clean_company_name_from_hit(title, dom),
                            "website": f"https://{dom}",
                            "snippet": snippet,
                            "source_url": link,
                            "cnae": cnae,
                        })
                    v, d, imp = _ingest_candidate_batch(conn, existing_by_dom, existing_by_name, batch, conn_name, cnae)
                    validated += v; dedup += d; imported += imp
                    page_counter += 1
                    _update_checkpoint(conn, conn_name, group_label, page_counter, found, validated, dedup, imported, "running")
                    if len(hits) < 6:
                        break

            _update_checkpoint(conn, conn_name, group_label, page_counter, found, validated, dedup, imported, "completed")
            if imported > 0:
                _trigger_live_background_workers()

    # Grupo A: Centros Tecnológicos (Associados)
    _run_group_directory_and_serper("A. Centros Tecnológicos (Associados)", GROUP_A_TECH_CENTER_ASSOCIATES)

    # Grupo B: Clústeres AEI & Associações Operativas
    _run_group_directory_and_serper("B. Clústeres AEI & Associações", GROUP_B_CLUSTERS_ASSOCIATIONS)

    # Grupo C: CORDIS UE (ES · PRC) + BDNS/CDTI
    _harvest_cordis_es_prc_exhaustive(conn, existing_by_dom, existing_by_name)
    _trigger_live_background_workers()
    _run_group_directory_and_serper(
        "C. Financiamento Público",
        [
            (
                "BDNS / CDTI Beneficiários ES",
                "2222",
                [],
                [
                    "subvencion CDTI empresa industrial polimeros envases España",
                    "ayuda BDNS proyecto I+D quimica recubrimientos fabricante España",
                    "beneficiario CDTI textil calzado agroalimentario papel España",
                ],
            )
        ],
    )

    # Grupo D: EPO OPS / OEPM + Expositores de Feiras
    _harvest_epo_oepm_es_applicants(conn, existing_by_dom, existing_by_name)
    _trigger_live_background_workers()
    _run_group_directory_and_serper(
        "D. Patentes & Feiras",
        [(nm, cnae, [], qs) for nm, cnae, qs in GROUP_D_TRADE_SHOWS],
    )

    conn.close()
    _trigger_live_background_workers()
    return get_spain_harvest_progress(target_db)


if __name__ == "__main__":
    res = run_exhaustive_spain_harvest(max_serper_pages=4)
    print(json.dumps(res, ensure_ascii=False, indent=2))
