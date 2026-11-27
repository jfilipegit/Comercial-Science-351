"""
Conector & Motor de Varredura de Relatórios ESG / Sustentabilidade / EINF (PT & ES).

Implementa dois fluxos automáticos permanentes:
1. Descoberta de novas leads industriais via relatórios públicos (`filetype:pdf` EINF,
   Memorias/Relatórios de Sustentabilidade, Registro Huella de Carbono MITECO, Pacto Mundial,
   BCSD Portugal, GRACE) com Quality Gates & Deduplicação Canónica obrigatórios.
2. Varredura dirigida em lote sobre as leads já existentes na base de dados (PT & ES)
   para extrair lacunas (metas vs. estado atual), riscos regulatórios (PPWR, REACH, ESPR,
   Ley 7/2022) e projetos de I&D/ecodesign, gravando em `lead_signals` e recalculando
   `lead_score` e narrativa principal.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import io
import logging
import re
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup
import requests

from db_core import get_db_connection
from scientific_engine.config import DB_PATH
from .enrichment import _extract_domain, _strip_accents
from .quality_gates import (
    evaluate_industrial_admission,
    find_canonical_duplicate,
    is_third_party_website,
    merge_lead_into_survivor,
    normalize_root_domain,
    normalize_tax_id,
)

logging.getLogger("pypdf").setLevel(logging.ERROR)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

# Bloqueio adicional específico para energia/utilities/banca/infraestruturas/serviços/retalho em relatórios ESG
ESG_NON_MANUFACTURING_EXTRA = (
    "iberdrola", "endesa", "naturgy", "repsol electric", "edp ", "galp energia",
    "ren ", "rede electrica", "red electrica", "ree.es", "enagas", "acciona energia",
    "agbar", "aqualia", "canal isabel", "suez ", "veolia", "cellnex", "amadeus",
    "telefonica", "vodafone", "orange ", "masmovil", "nos ", "meo ", "altice",
    "santander", "bbva", "caixabank", "sabadell", "bankinter", "millennium", "abanca",
    "bpi ", "novo banco", "cgd ", "caixa geral", "mapfre", "mutua ", "fidelidade",
    "allianz", "axa ", "generali", "zurich", "sanitas", "quironsalud", "dkv", "asisa", "adeslas",
    "el corte ingles", "mercadona", "carrefour", "jerónimo martins", "jeronimo martins",
    "sonae mc", "continente", "pingo doce", "dia ", "diacorporate", "alcampo", "lidl", "aldi",
    "eroski", "consum", "leroymerlin", "ikea", "decathlon", "amazon", "mercasa",
    "aena", "adif", "renfe", "iberia", "vueling", "alsa ", "tap air", "cp ", "correos", "seur",
    "infraestruturas", "ferrovial", "acs ", "fcc ", "sacyr", "ohl", "mota-engil", "teixeira duarte",
    "casais", "creamadridnuevonorte", "merlin properties", "colonial", "metrovacesa", "neinor",
    "bsmsa", "albia", "funeraria", "prosegur", "securitas", "ilunion", "eulen", "clece",
    "adecco", "randstad", "manpower", "atresmedia", "mediaset", "prisa", "vocento",
    "melia", "nh-hotels", "barcelo", "paradores", "iberostar",
    "pwc", "deloitte", "kpmg", "ey ", "ernst & young", "accenture", "mckinsey", "indra",
    "cavala", "grant thornton", "bdo ", "mazars", "garrigues", "cuatrecasas", "uria ",
    "inditex", "pull&bear", "zara ", "mango ", "tendam",
)

# Queries de descoberta pública (Flow 1)
ES_ESG_DISCOVERY_QUERIES: List[Tuple[str, str]] = [
    ('"Estado de Información No Financiera" filetype:pdf (PFAS OR envases OR PPWR OR reciclado OR polímeros)', "EINF"),
    ('"Estado de Información No Financiera" filetype:pdf ("Ley 7/2022" OR ecodiseño OR "economía circular") (S.A. OR S.L.)', "EINF"),
    ('"Memoria de Sostenibilidad" filetype:pdf (envases OR plásticos OR embalaje OR biopolímeros OR reciclabilidad)', "Memoria Sostenibilidad"),
    ('"Memoria de Sostenibilidad" filetype:pdf (química OR recubrimientos OR solventes OR adhesivos OR cosmética)', "Memoria Sostenibilidad"),
    ('"Informe de Sostenibilidad" filetype:pdf (textil OR calzado OR alimentación OR agroalimentaria) (ecodiseño OR subproductos)', "Informe Sostenibilidad"),
    ('"Registro de Huella de Carbono" site:miteco.gob.es (envases OR plásticos OR química OR alimentación OR textil)', "MITECO Huella Carbono"),
    ('"Pacto Mundial" España (envases OR química OR plásticos OR cosmética OR textil) (ecodiseño OR circularidad)', "Pacto Mundial ES"),
]

PT_ESG_DISCOVERY_QUERIES: List[Tuple[str, str]] = [
    ('"Relatório de Sustentabilidade" filetype:pdf (embalagens OR plásticos OR PPWR OR reciclado OR polímeros)', "Relatório Sustentabilidade PT"),
    ('"Relatório de Sustentabilidade" filetype:pdf (têxtil OR calçado OR química OR revestimentos OR cortiça OR papel)', "Relatório Sustentabilidade PT"),
    ('"Relatório Não Financeiro" OR "Relatório de Gestão e Sustentabilidade" filetype:pdf (resíduos OR solventes OR PFAS OR subprodutos)', "Relatório Não Financeiro PT"),
    ('"BCSD Portugal" OR "GRACE" (embalagens OR química OR têxtil OR agroalimentar OR plásticos) sustentabilidade', "BCSD / GRACE PT"),
]

ESG_URL_PATH_CANDIDATES = (
    "/sustentabilidade",
    "/sostenibilidad",
    "/esg",
    "/sustainability",
    "/relatorios-e-contas",
    "/relatorio-de-sustentabilidade",
    "/memoria-de-sostenibilidad",
    "/informe-de-sostenibilidad",
    "/einf",
    "/compromiso",
    "/medio-ambiente",
    "/ambiente",
    "/qualidade-e-ambiente",
    "/calidad-y-medio-ambiente",
)

ESG_LINK_KEYWORDS = (
    "sustentab", "sostenibil", "einf", "no-financ", "no_financ", "nao-financ",
    "non-financ", "esg", "memoria", "relatorio", "informe", "huella", "circular",
    "ecodis", "ecodesign", "rsc", "csr", "ambient",
)


def _infer_sector_from_text(text: str, default_sector: str = "Embalagens & Plásticos") -> Tuple[str, str, str]:
    low = _strip_accents(text or "").lower()
    if any(k in low for k in ("textil", "fios", "malha", "tecido", "tingimento", "confeccao", "confeccion", "cnae 13")):
        return "Têxteis Funcionais", "13", "PPWR / ESPR"
    if any(k in low for k in ("calcado", "calzado", "couro", "pele", "sola", "zapatos", "cnae 15")):
        return "Calçado & Polímeros", "15", "ESPR / REACH"
    if any(k in low for k in ("cosmet", "perfum", "tensioativ", "tensioact", "skincare", "detergente", "cnae 20.4")):
        return "Cosmética & Tensioativos", "20.4", "REACH / PFAS"
    if any(k in low for k in ("agroaliment", "alimenta", "bebida", "conserva", "lactic", "lacte", "subproduto", "subproducto", "cnae 10", "cnae 11")):
        return "Agroindústria & Subprodutos", "10", "PPWR / EUDR"
    if any(k in low for k in ("papel", "cartao", "carton", "celulose", "celulosa", "cnae 17")):
        return "Papel & Cartão", "17", "PPWR / EUDR"
    if any(k in low for k in ("cortica", "corcho", "vidro", "vidrio", "aluminio", "lata", "metal", "cnae 16", "cnae 23")):
        return "Vidro, Metais & Cortiça", "16", "PPWR / CBAM"
    if any(k in low for k in ("automocion", "automovel", "vehiculo", "composito", "compósito", "cnae 29")):
        return "Automóvel & Compósitos", "29", "ELV / REACH"
    if any(k in low for k in ("quimica", "resina", "tinta", "pintura", "adesiv", "adhesiv", "solvente", "revestiment", "recubrim", "cnae 20")):
        return "Química & Revestimentos", "20", "REACH / PFAS"
    if any(k in low for k in ("envase", "embalag", "plastico", "polimero", "film", "pet ", "hdpe", "ppwr", "cnae 22")):
        return "Embalagens & Plásticos", "22", "PPWR"
    return default_sector, "22", "PPWR / REACH"


def extract_esg_evidences_from_text(text: str, company_name: str = "") -> Dict[str, Any]:
    """
    Extrai evidências estruturadas de Relatórios ESG / EINF:
      1. Lacunas (metas públicas vs estado atual: % PCR, COVs, PFAS, reciclabilidade)
      2. Riscos regulatórios declarados (PPWR, REACH, ESPR, Ley 7/2022, EUDR)
      3. Projetos de I&D / Ecodesign / Valorização em curso
      4. NIF/CIF quando presente no documento
    """
    raw = re.sub(r"\s+", " ", text or "").strip()
    low = _strip_accents(raw).lower()
    if len(low) < 120:
        return {"has_evidence": False, "gaps": [], "regulations": [], "rd_projects": [], "nif": "", "summary": "", "score_boost": 0}

    # Verificar se é realmente um documento com conteúdo ESG/industrial relevante
    esg_markers = (
        "sostenibilidad", "sustentabilidade", "informacion no financiera", "einf",
        "economia circular", "economía circular", "ecodiseno", "ecodesign",
        "envases", "embalagens", "plastico reciclado", "plastico pos-consumo",
        "huella de carbono", "pegada de carbono", "ppwr", "reach", "espr",
        "ley 7/2022", "pfas", "svhc", "subproductos", "subprodutos", "biopolimer",
    )
    if not any(m in low for m in esg_markers):
        return {"has_evidence": False, "gaps": [], "regulations": [], "rd_projects": [], "nif": "", "summary": "", "score_boost": 0}

    # Quebrar em frases curtas para extrair trechos reais
    sentences = [s.strip() for s in re.split(r"(?<=[\.\!\?\n])\s+", raw) if 30 <= len(s.strip()) <= 340]

    gap_patterns = (
        r"(?:\d{1,3}\s*%\s*(?:de\s*)?(?:plastico|plástico|envase|embalag|reciclad|pcr|reutiliz|compost|biobase))",
        r"(?:objetivo|meta|compromiso|target|reducir|reduzir|eliminar|sustituir|substituir).{0,90}(?:pfas|svhc|cov|voc|solvent|ftalat|bisfenol|plastico|envase|embalag|residuo|desperd)",
        r"(?:pcr|contenido reciclado|conteudo reciclado|reciclabilidad|reciclabilidade).{0,60}\d{1,3}\s*%",
    )
    reg_patterns = (
        r"\b(ppwr|reglamento\s*\(ue\)\s*2025/40|regulamento\s*\(ue\)\s*2025/40|ley\s*7/2022|reach|svhc|espr|eudr|rap|epr)\b",
    )
    rd_patterns = (
        r"\b(ecodiseno|ecodiseño|ecodesign|biopolimer|biopolímer|bioplast|valorizacion de subproductos|valorização de subprodutos|deslamin|monomaterial|i\+d\+i|i&d|formulacion|formulação|sustitucion quimica|substituição química)\b",
    )

    gaps: List[str] = []
    regs: List[str] = []
    rd_projects: List[str] = []

    for s in sentences:
        sl = _strip_accents(s).lower()
        if len(gaps) < 3 and any(re.search(p, sl) for p in gap_patterns):
            gaps.append(s[:220])
        if len(regs) < 3 and any(re.search(p, sl) for p in reg_patterns):
            regs.append(s[:220])
        if len(rd_projects) < 3 and any(re.search(p, sl) for p in rd_patterns):
            rd_projects.append(s[:220])

    # Fallback se o documento mencionou termos técnicos mas não casou frases curtas
    if not (gaps or regs or rd_projects):
        for kw, bucket in (
            ("ppwr", regs), ("ley 7/2022", regs), ("reach", regs), ("espr", regs),
            ("pfas", gaps), ("pcr", gaps), ("solvente", gaps), ("reciclad", gaps),
            ("ecodiseno", rd_projects), ("ecodesign", rd_projects), ("subproducto", rd_projects),
            ("subproduto", rd_projects), ("biopolimer", rd_projects), ("economia circular", rd_projects),
        ):
            idx = low.find(kw)
            if idx != -1 and len(bucket) < 2:
                snippet = raw[max(0, idx - 80):min(len(raw), idx + 180)].strip()
                if snippet:
                    bucket.append(snippet)

    has_ev = bool(gaps or regs or rd_projects)
    if not has_ev:
        return {"has_evidence": False, "gaps": [], "regulations": [], "rd_projects": [], "nif": "", "summary": "", "score_boost": 0}

    # Extrair NIF/CIF se constar no relatório
    nif = ""
    for m in re.finditer(r"\b(?:CIF|NIF|N\.I\.F\.|C\.I\.F\.)[:\s\-]*([A-Z]?\d{7,8}[A-Z0-9]?)\b", raw, re.I):
        cand_nif = normalize_tax_id(m.group(1))
        if cand_nif:
            nif = cand_nif
            break

    parts: List[str] = []
    if gaps:
        parts.append(f"Lacuna/Meta ESG: {gaps[0]}")
    if regs:
        parts.append(f"Risco Regulatório: {regs[0]}")
    if rd_projects:
        parts.append(f"Projeto I&D/Ecodesign: {rd_projects[0]}")

    summary = " | ".join(parts)[:500]
    score_boost = 4 if (gaps and regs) else 3
    return {
        "has_evidence": True,
        "gaps": gaps,
        "regulations": regs,
        "rd_projects": rd_projects,
        "nif": nif,
        "summary": summary,
        "score_boost": score_boost,
    }


def fetch_and_parse_pdf_text(url: str, max_bytes: int = 3_500_000, max_pages: int = 18) -> str:
    """Descarrega PDF público (até 3.5 MB) e extrai texto das primeiras páginas via pypdf."""
    try:
        from pypdf import PdfReader

        resp = requests.get(
            url,
            headers={"User-Agent": USER_AGENT, "Accept": "application/pdf,*/*"},
            timeout=12,
            stream=True,
        )
        if resp.status_code != 200:
            return ""
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if "pdf" not in ctype and not url.lower().split("?")[0].endswith(".pdf"):
            return ""
        chunks = bytearray()
        for chunk in resp.iter_content(chunk_size=65536):
            if not chunk:
                break
            chunks.extend(chunk)
            if len(chunks) >= max_bytes:
                break
        if len(chunks) < 512:
            return ""
        reader = PdfReader(io.BytesIO(bytes(chunks)))
        texts: List[str] = []
        for page in reader.pages[:max_pages]:
            try:
                t = page.extract_text() or ""
                if t.strip():
                    texts.append(t)
            except Exception:
                continue
        return "\n".join(texts)
    except Exception:
        return ""


def _ddg_search(query: str, max_results: int = 10) -> List[Dict[str, str]]:
    """Pesquisa DuckDuckGo HTML sem custo de créditos."""
    results: List[Dict[str, str]] = []
    try:
        resp = requests.post(
            "https://html.duckduckgo.com/html/",
            data={"q": query},
            headers={"User-Agent": USER_AGENT},
            timeout=12,
        )
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "html.parser")
        for res in soup.select("div.result")[:max_results]:
            a = res.select_one("a.result__a")
            snip = res.select_one("a.result__snippet")
            if not a or not a.get("href"):
                continue
            results.append({
                "title": a.get_text(" ", strip=True),
                "url": str(a["href"]).strip(),
                "snippet": snip.get_text(" ", strip=True) if snip else "",
            })
    except Exception:
        return []
    return results


def _clean_company_name_from_pdf(title: str, url: str) -> str:
    t = re.sub(r"\[PDF\]|\(PDF\)|\.pdf\b", "", title or "", flags=re.I).strip()
    t = re.sub(
        r"\b(estado de informaci[oó]n no financiera|einf|memoria de sostenibilidad|informe de sostenibilidad|relat[oó]rio de sustentabilidade|relat[oó]rio n[aã]o financeiro|202\d)\b",
        "",
        t,
        flags=re.I,
    ).strip(" -–|:,")
    if len(t) >= 4 and len(t) <= 75:
        return t
    dom = normalize_root_domain(url)
    if dom:
        return dom.split(".")[0].replace("-", " ").title()
    return ""


def _is_non_manufacturing_esg_entity(company_name: str, website: str, text_sample: str = "") -> bool:
    blob = _strip_accents(f"{company_name} {website} {text_sample[:400]}").lower()
    if any(m in blob for m in ESG_NON_MANUFACTURING_EXTRA):
        return True
    return False


# =============================================================================
# FLUXO 1: DESCOBERTA DE NOVAS LEADS INDUSTRIAIS VIA RELATÓRIOS ESG / EINF
# =============================================================================
def discover_leads_from_esg_einf(country: str = "BOTH", db_path: Optional[str] = None) -> Dict[str, Any]:
    """
    Pesquisa pública de PDFs EINF / Sustentabilidade / MITECO / Pacto Mundial / BCSD / GRACE
    para descobrir novos fabricantes industriais em PT & ES com Quality Gates & Deduplicação Canónica.
    """
    target = (country or "BOTH").strip().upper()
    conn = get_db_connection(db_path or DB_PATH)
    c = conn.cursor()
    now = datetime.now(timezone.utc).isoformat()

    queries: List[Tuple[str, str, str]] = []
    if target in ("ES", "BOTH"):
        for q, src in ES_ESG_DISCOVERY_QUERIES:
            queries.append(("ES", q, src))
    if target in ("PT", "BOTH"):
        for q, src in PT_ESG_DISCOVERY_QUERIES:
            queries.append(("PT", q, src))

    candidates: List[Dict[str, str]] = []
    for ctry, q, src in queries:
        for hit in _ddg_search(q, max_results=10):
            hit["country"] = ctry
            hit["source_label"] = src
            candidates.append(hit)
        time.sleep(0.35)

    # Também extrair empresas de portais diretos ES (Forética, Pacto Mundial, Club Sostenibilidad, MITECO)
    # e PT (BCSD Portugal, GRACE) sem depender de créditos de API de pesquisa paga
    if target in ("ES", "BOTH"):
        # 1. Forética — Diretório Nuestros Socios
        try:
            rf = requests.get("https://foretica.org/socios/nuestros-socios/", headers={"User-Agent": USER_AGENT}, timeout=12)
            if rf.status_code == 200:
                sf = BeautifulSoup(rf.text, "html.parser")
                for a in sf.select("a[href^='http']"):
                    href = str(a.get("href") or "").strip()
                    if not href or is_third_party_website(href) or "foretica.org" in href.lower() or "sprintfinal.com" in href.lower():
                        continue
                    dom = normalize_root_domain(href)
                    if not dom:
                        continue
                    nm = a.get_text(" ", strip=True)
                    if not nm or len(nm) < 3 or "http" in nm.lower():
                        nm = dom.split(".")[0].replace("-", " ").title()
                    candidates.append({
                        "country": "ES",
                        "title": nm,
                        "url": f"https://{dom}",
                        "snippet": "Socio de Forética (España) con compromiso ESG y reporting de sostenibilidad.",
                        "source_label": "Forética ES",
                    })
        except Exception:
            pass

        # 2. Pacto Mundial ONU España (WP-JSON posts — páginas 1 a 3)
        for pm_page in (1, 2, 3):
            try:
                rp_es = requests.get(
                    f"https://www.pactomundial.org/wp-json/wp/v2/posts?per_page=100&page={pm_page}",
                    headers={"User-Agent": USER_AGENT},
                    timeout=12,
                )
                if rp_es.status_code != 200:
                    break
                posts_json = rp_es.json()
                if not posts_json:
                    break
                for post in posts_json:
                    html_c = str((post.get("content") or {}).get("rendered") or "")
                    soup_c = BeautifulSoup(html_c, "html.parser")
                    for a in soup_c.select("a[href^='http']"):
                        href = str(a.get("href") or "").strip()
                        if not href or is_third_party_website(href) or "pactomundial.org" in href.lower():
                            continue
                        dom = normalize_root_domain(href)
                        if not dom:
                            continue
                        nm = a.get_text(" ", strip=True)
                        if not nm or len(nm) < 3 or "http" in nm.lower() or "aquí" in nm.lower() or "ver " in nm.lower():
                            nm = dom.split(".")[0].replace("-", " ").title()
                        candidates.append({
                            "country": "ES",
                            "title": nm,
                            "url": f"https://{dom}",
                            "snippet": BeautifulSoup(str((post.get("excerpt") or {}).get("rendered") or ""), "html.parser").get_text(" ", strip=True),
                            "source_label": "Pacto Mundial ES",
                        })
            except Exception:
                break

        # 3. Club de Excelencia en Sostenibilidad (notas-prensa & el-club-en-la-prensa)
        for club_ep in (
            "https://clubsostenibilidad.org/wp-json/wp/v2/notas-prensa?per_page=100",
            "https://clubsostenibilidad.org/wp-json/wp/v2/el-club-en-la-prensa?per_page=100",
        ):
            try:
                rc = requests.get(club_ep, headers={"User-Agent": USER_AGENT}, timeout=12)
                if rc.status_code == 200:
                    for post in rc.json():
                        html_c = str((post.get("content") or {}).get("rendered") or "")
                        soup_c = BeautifulSoup(html_c, "html.parser")
                        for a in soup_c.select("a[href^='http']"):
                            href = str(a.get("href") or "").strip()
                            if not href or is_third_party_website(href) or "clubsostenibilidad.org" in href.lower():
                                continue
                            dom = normalize_root_domain(href)
                            if not dom:
                                continue
                            nm = a.get_text(" ", strip=True)
                            if not nm or len(nm) < 3 or "http" in nm.lower():
                                nm = dom.split(".")[0].replace("-", " ").title()
                            candidates.append({
                                "country": "ES",
                                "title": nm,
                                "url": f"https://{dom}",
                                "snippet": "Miembro/colaborador del Club de Excelencia en Sostenibilidad (España).",
                                "source_label": "Club Sostenibilidad ES",
                            })
            except Exception:
                continue

        # 4. Registro de Huella de Carbono (MITECO)
        try:
            rm = requests.get(
                "https://www.miteco.gob.es/es/cambio-climatico/temas/mitigacion-politicas-y-medidas/registro-huella/organizaciones.html",
                headers={"User-Agent": USER_AGENT},
                timeout=12,
            )
            if rm.status_code == 200:
                sm = BeautifulSoup(rm.text, "html.parser")
                for a in sm.select("a[href^='http']"):
                    href = str(a.get("href") or "").strip()
                    if not href or is_third_party_website(href) or "miteco.gob.es" in href.lower() or "aepd.es" in href.lower():
                        continue
                    dom = normalize_root_domain(href)
                    if not dom:
                        continue
                    nm = a.get_text(" ", strip=True) or dom.split(".")[0].title()
                    candidates.append({
                        "country": "ES",
                        "title": nm,
                        "url": f"https://{dom}",
                        "snippet": "Organización inscrita en el Registro de Huella de Carbono (MITECO).",
                        "source_label": "MITECO Huella Carbono",
                    })
        except Exception:
            pass

    if target in ("PT", "BOTH"):
        for portal_url, src_label in (
            ("https://bcsdportugal.org/membros/", "BCSD Portugal"),
            ("https://www.grace.pt/associados/", "GRACE Portugal"),
        ):
            try:
                rp = requests.get(portal_url, headers={"User-Agent": USER_AGENT}, timeout=12)
                if rp.status_code == 200:
                    soup = BeautifulSoup(rp.text, "html.parser")
                    for a in soup.select("a[href^='http']"):
                        href = str(a.get("href") or "").strip()
                        if not href or is_third_party_website(href):
                            continue
                        dom = normalize_root_domain(href)
                        if not dom or any(x in dom for x in ("bcsdportugal", "grace.pt", "google.", "apple.", "cookie")):
                            continue
                        nm = a.get_text(" ", strip=True) or dom.split(".")[0].title()
                        if len(nm) >= 3:
                            candidates.append({
                                "country": "PT",
                                "title": nm,
                                "url": f"https://{dom}",
                                "snippet": f"Membro {src_label} com compromisso de sustentabilidade empresarial.",
                                "source_label": src_label,
                            })
            except Exception:
                continue

    inserted = {"PT": 0, "ES": 0}
    merged_existing = {"PT": 0, "ES": 0}
    new_lead_ids: List[int] = []
    by_portal_candidates: Dict[str, int] = {}
    blocked_non_industrial = 0
    seen_urls: set[str] = set()
    unique_cands: List[Dict[str, str]] = []
    for cand in candidates:
        u = cand["url"]
        if u not in seen_urls:
            seen_urls.add(u)
            unique_cands.append(cand)
            src_k = cand.get("source_label") or "Outro"
            by_portal_candidates[src_k] = by_portal_candidates.get(src_k, 0) + 1

    def _inspect_discovery_cand(cand: Dict[str, str]) -> Tuple[str, Optional[Dict[str, Any]]]:
        url = cand["url"]
        ctry = cand["country"]
        dom = normalize_root_domain(url)
        if not dom or is_third_party_website(url):
            if "miteco.gob.es" in url.lower() or "pactomundial" in url.lower():
                return "skip", None
            return "skip", None
        cname = _clean_company_name_from_pdf(cand["title"], url)
        if not cname:
            return "skip", None
        if _is_non_manufacturing_esg_entity(cname, url, cand.get("snippet") or ""):
            return "blocked", None

        text_body = ""
        if url.lower().split("?")[0].endswith(".pdf"):
            text_body = fetch_and_parse_pdf_text(url)
        combined_text = f"{cand['title']} {cand['snippet']} {text_body[:12000]}"
        if _is_non_manufacturing_esg_entity(cname, url, combined_text[:800]):
            return "blocked", None

        sector, cae_guess, directive = _infer_sector_from_text(combined_text)
        admitted, _rej, suggested_sec = evaluate_industrial_admission(
            company_name=cname,
            website=f"https://{dom}",
            sector=sector,
            activity_text=combined_text[:1500],
            country=ctry,
            signal_origin=f"Relatório ESG / {cand['source_label']}",
        )
        if not admitted:
            return "blocked", None
        if suggested_sec:
            sector = suggested_sec

        ev = extract_esg_evidences_from_text(combined_text, cname)
        if not ev["has_evidence"] and cand["source_label"] in (
            "BCSD Portugal", "GRACE Portugal", "Pacto Mundial ES", "Forética ES", "Club Sostenibilidad ES", "MITECO Huella Carbono"
        ):
            site_ev = _scan_single_lead_for_esg({"website": f"https://{dom}", "company_name": cname})
            if site_ev and site_ev.get("has_evidence"):
                ev = site_ev
                url = site_ev.get("source_url") or url
                combined_text = f"{combined_text} {ev.get('summary') or ''}"
                sector, cae_guess, directive = _infer_sector_from_text(combined_text)
        if not ev["has_evidence"]:
            return "skip", None

        # Garantir aderência industrial real aos setores-alvo CNAE (10, 11, 13, 15, 16, 17, 20, 22, 29)
        target_ind_kws = (
            "fabric", "manufac", "industr", "envase", "embalag", "plast", "polimer",
            "quimic", "resina", "pintura", "recubrim", "revestim", "adhesiv", "adesiv",
            "cosmet", "textil", "calzad", "calcado", "papel", "carton", "cartao",
            "corcho", "cortica", "aliment", "agro", "bebida", "automoc", "automov",
            "composito", "compósito", "biopolimer", "ecodiseno", "ecodesign",
        )
        if not any(k in _strip_accents(combined_text).lower() for k in target_ind_kws):
            return "blocked", None

        return "ok", {
            "ctry": ctry,
            "cname": cname,
            "dom": dom,
            "url": url,
            "sector": sector,
            "cae_guess": cae_guess,
            "directive": directive,
            "source_label": cand["source_label"],
            "ev": ev,
        }

    inspected_ok: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=16) as pool:
        futs = [pool.submit(_inspect_discovery_cand, cand) for cand in unique_cands]
        for fut in as_completed(futs):
            try:
                status, payload = fut.result()
                if status == "blocked":
                    blocked_non_industrial += 1
                elif status == "ok" and payload:
                    inspected_ok.append(payload)
            except Exception:
                continue

    for item in inspected_ok:
        ctry = item["ctry"]
        cname = item["cname"]
        dom = item["dom"]
        url = item["url"]
        sector = item["sector"]
        cae_guess = item["cae_guess"]
        directive = item["directive"]
        source_label = item["source_label"]
        ev = item["ev"]

        corp_web = f"https://{dom}"
        dup_id, _mreason = find_canonical_duplicate(
            conn,
            company_name=cname,
            website=corp_web,
            nif=ev.get("nif") or "",
            country=ctry,
        )

        sig_title = f"Relatório ESG / EINF ({source_label}): {cname}"
        sig_type = "Relatório ESG / EINF" if ctry == "ES" else "Relatório ESG / Sustentabilidade"

        if dup_id:
            c.execute(
                """
                INSERT INTO lead_signals (lead_id, signal_type, source_name, title, excerpt, source_url, detected_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (lead_id, source_url, title) DO NOTHING
                """,
                (dup_id, sig_type, source_label, sig_title[:240], ev["summary"], url, now),
            )
            c.execute("SELECT lead_score FROM leads WHERE id = ?", (dup_id,))
            cur_score_row = c.fetchone()
            cur_score = int(cur_score_row[0] or 72) if cur_score_row else 72
            c.execute(
                "UPDATE leads SET lead_score = ?, updated_at = ? WHERE id = ?",
                (min(98, cur_score + int(ev["score_boost"])), now, dup_id),
            )
            merged_existing[ctry] = merged_existing.get(ctry, 0) + 1
        else:
            city_val = "Madrid / Espanha" if ctry == "ES" else "Portugal"
            c.execute(
                """
                INSERT INTO leads (
                    company_name, nif, cae, cae_description, country, city, website,
                    size_employees, primary_directive, regulatory_trigger, regulatory_deadline,
                    urgency_level, substrate_material, technical_challenge, target_trl,
                    estimated_budget, contact_name, contact_role, contact_email,
                    lead_score, status, notes, signal_origin, sector, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'Média/Grande Empresa', ?, ?, '2026-2030', 'Alta', ?, ?, 'TRL 4-6', 30000.0,
                          ?, 'Direção I&D / Sustentabilidade', '', ?, 'Descoberta Automática', ?, ?, ?, ?, ?)
                """,
                (
                    cname,
                    ev.get("nif") or "",
                    cae_guess,
                    f"Indústria Transformadora — {sector}",
                    ctry,
                    city_val,
                    corp_web,
                    directive,
                    ev["summary"][:280],
                    sector,
                    ev["summary"][:360],
                    "Por enriquecer (Waterfall ES)" if ctry == "ES" else "Por enriquecer (Waterfall)",
                    min(96, 78 + ev["score_boost"]),
                    f"Evidência ESG/EINF extraída ({source_label}): {ev['summary']}",
                    "Relatório ESG / Sustentabilidade",
                    sector,
                    now,
                    now,
                ),
            )
            new_lid = int(c.lastrowid)
            new_lead_ids.append(new_lid)
            c.execute(
                """
                INSERT INTO lead_signals (lead_id, signal_type, source_name, title, excerpt, source_url, detected_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (lead_id, source_url, title) DO NOTHING
                """,
                (new_lid, sig_type, source_label, sig_title[:240], ev["summary"], url, now),
            )
            inserted[ctry] = inserted.get(ctry, 0) + 1

    conn.commit()
    conn.close()
    return {
        "candidates_inspected": len(seen_urls),
        "by_portal_candidates": by_portal_candidates,
        "new_leads_discovered": inserted,
        "new_leads_total": inserted["PT"] + inserted["ES"],
        "new_lead_ids": new_lead_ids,
        "existing_leads_enriched": merged_existing,
        "blocked_non_industrial": blocked_non_industrial,
    }


# =============================================================================
# FLUXO 2: VARREDURA DE RELATÓRIOS ESG / EINF NAS LEADS EXISTENTES (LOTE)
# =============================================================================
def _scan_single_lead_for_esg(lead: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    web = str(lead.get("website") or "").strip()
    dom = normalize_root_domain(web)
    if not dom or is_third_party_website(web):
        return None

    base = f"https://{dom}"
    pdf_candidates: List[str] = []
    html_texts: List[Tuple[str, str]] = []

    sess = requests.Session()
    sess.headers.update({"User-Agent": USER_AGENT})

    # 1. Homepage + caminhos comuns de Sustentabilidade / EINF
    urls_to_try = [base] + [base + p for p in ESG_URL_PATH_CANDIDATES[:8]]
    for u in urls_to_try:
        try:
            r = sess.get(u, timeout=5, allow_redirects=True)
            if r.status_code != 200 or "html" not in (r.headers.get("Content-Type") or "").lower():
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            for a in soup.select("a[href]"):
                href = str(a.get("href") or "").strip()
                if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
                    continue
                abs_u = urljoin(r.url, href)
                low_href = (abs_u + " " + a.get_text(" ", strip=True)).lower()
                if ".pdf" in abs_u.lower() and any(k in low_href for k in ESG_LINK_KEYWORDS):
                    if abs_u not in pdf_candidates:
                        pdf_candidates.append(abs_u)
            if u != base:
                txt = soup.get_text(" ", strip=True)
                if len(txt) > 300:
                    html_texts.append((r.url, txt[:10000]))
            if len(pdf_candidates) >= 2:
                break
        except Exception:
            continue

    # 2. Analisar primeiro os PDFs encontrados no site corporativo
    for pdf_u in pdf_candidates[:2]:
        pdf_txt = fetch_and_parse_pdf_text(pdf_u, max_bytes=2_500_000, max_pages=14)
        if pdf_txt:
            ev = extract_esg_evidences_from_text(pdf_txt, str(lead.get("company_name") or ""))
            if ev["has_evidence"]:
                ev["source_url"] = pdf_u
                ev["source_kind"] = "PDF ESG / EINF"
                return ev

    # 3. Fallback: analisar texto das páginas dedicadas de Sustentabilidade/ESG do site
    for page_u, page_txt in html_texts[:2]:
        ev = extract_esg_evidences_from_text(page_txt, str(lead.get("company_name") or ""))
        if ev["has_evidence"]:
            ev["source_url"] = page_u
            ev["source_kind"] = "Página ESG Corporativa"
            return ev

    return None


def scan_existing_leads_for_esg_einf(
    db_path: Optional[str] = None,
    workers: int = 16,
    max_leads: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Varre em lote paralelo todas as leads PT e ES atualmente sem evidência ESG/EINF
    (priorizando empresas médias/grandes e maior score), extrai lacunas, riscos regulatórios
    e projetos I&D, e grava em `lead_signals` + recalcula `lead_score` e narrativa.
    """
    conn = get_db_connection(db_path or DB_PATH)
    c = conn.cursor()

    # Contagem inicial de leads com evidência ESG
    c.execute(
        """
        SELECT UPPER(TRIM(COALESCE(l.country, 'PT'))) AS ctry, COUNT(DISTINCT l.id) AS cnt
        FROM leads l
        INNER JOIN lead_signals s ON s.lead_id = l.id
        WHERE LOWER(s.signal_type) LIKE '%esg%'
           OR LOWER(s.signal_type) LIKE '%einf%'
           OR LOWER(s.signal_type) LIKE '%relatório de gestão%'
           OR LOWER(s.signal_type) LIKE '%sustentabilidade%'
        GROUP BY UPPER(TRIM(COALESCE(l.country, 'PT')))
        """
    )
    before_esg = {str(r["ctry"]): int(r["cnt"]) for r in c.fetchall()}

    # Selecionar leads sem sinal ESG/EINF e com website próprio
    c.execute(
        """
        SELECT l.id, l.company_name, UPPER(TRIM(COALESCE(l.country, 'PT'))) AS country,
               l.website, l.nif, l.lead_score, l.estimated_budget, l.problem_summary,
               l.technical_challenge, l.notes
        FROM leads l
        WHERE COALESCE(TRIM(l.website), '') != ''
          AND NOT EXISTS (
              SELECT 1 FROM lead_signals s
              WHERE s.lead_id = l.id
                AND (
                    LOWER(s.signal_type) LIKE '%esg%'
                    OR LOWER(s.signal_type) LIKE '%einf%'
                    OR LOWER(s.signal_type) LIKE '%relatório de gestão%'
                    OR LOWER(s.signal_type) LIKE '%sustentabilidade%'
                )
          )
        ORDER BY COALESCE(l.estimated_budget, 0) DESC, COALESCE(l.lead_score, 0) DESC, l.id ASC
        """
    )
    targets = [dict(r) for r in c.fetchall()]
    if max_leads is not None and max_leads > 0:
        targets = targets[:max_leads]
    conn.close()

    found_results: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(_scan_single_lead_for_esg, lead): lead for lead in targets}
        for fut in as_completed(futs):
            lead = futs[fut]
            try:
                res = fut.result()
                if res and res.get("has_evidence"):
                    found_results.append((lead, res))
            except Exception:
                continue

    # Persistir evidências em PostgreSQL/SQLite
    conn = get_db_connection(db_path or DB_PATH)
    c = conn.cursor()
    now = datetime.now(timezone.utc).isoformat()
    added_by_country = {"PT": 0, "ES": 0}

    for lead, ev in found_results:
        lid = int(lead["id"])
        ctry = str(lead.get("country") or "PT")
        sig_type = "Relatório ESG / EINF" if ctry == "ES" else "Relatório ESG / Sustentabilidade"
        title = f"{ev['source_kind']}: {lead['company_name']}"[:240]
        c.execute(
            """
            INSERT INTO lead_signals (lead_id, signal_type, source_name, title, excerpt, source_url, detected_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (lead_id, source_url, title) DO NOTHING
            """,
            (lid, sig_type, ev["source_kind"], title, ev["summary"], ev["source_url"], now),
        )

        new_score = min(98, int(lead.get("lead_score") or 72) + int(ev.get("score_boost") or 3))
        old_prob = str(lead.get("problem_summary") or "").strip()
        new_prob = old_prob if old_prob else ev["summary"][:280]
        old_chal = str(lead.get("technical_challenge") or "").strip()
        new_chal = old_chal if len(old_chal) >= 60 else ev["summary"][:360]
        new_nif = str(lead.get("nif") or "").strip()
        if not normalize_tax_id(new_nif) and ev.get("nif"):
            new_nif = ev["nif"]

        c.execute(
            """
            UPDATE leads
            SET lead_score = ?,
                problem_summary = ?,
                technical_challenge = ?,
                nif = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (new_score, new_prob, new_chal, new_nif, now, lid),
        )
        added_by_country[ctry] = added_by_country.get(ctry, 0) + 1

    conn.commit()
    c.execute(
        """
        SELECT UPPER(TRIM(COALESCE(l.country, 'PT'))) AS ctry, COUNT(DISTINCT l.id) AS cnt
        FROM leads l
        INNER JOIN lead_signals s ON s.lead_id = l.id
        WHERE LOWER(s.signal_type) LIKE '%esg%'
           OR LOWER(s.signal_type) LIKE '%einf%'
           OR LOWER(s.signal_type) LIKE '%relatório de gestão%'
           OR LOWER(s.signal_type) LIKE '%sustentabilidade%'
        GROUP BY UPPER(TRIM(COALESCE(l.country, 'PT')))
        """
    )
    after_esg = {str(r["ctry"]): int(r["cnt"]) for r in c.fetchall()}
    conn.close()

    return {
        "leads_scanned": len(targets),
        "new_esg_evidences_found": len(found_results),
        "added_by_country": added_by_country,
        "before_leads_with_esg": before_esg,
        "after_leads_with_esg": after_esg,
        "total_leads_with_esg_now": sum(after_esg.values()),
    }
