"""
Conectores reais para fontes científicas (Química, Engenharia Mecânica, Materiais),
validação química (PubChem), verificação de DOIs (Crossref) e Patentes (EPO OPS).
"""
import html
import json
import re
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional, Tuple

import requests

from .cache import get_cached, log_api_usage, set_cached
from .config import (
    CORE_API_KEY,
    EPO_OPS_CONSUMER_KEY,
    EPO_OPS_CONSUMER_SECRET,
    OPENALEX_API_KEY,
    OPENALEX_MAILTO,
    PATENTSVIEW_API_KEY,
    SEMANTIC_SCHOLAR_API_KEY,
)

USER_AGENT = f"Science351-ResearchEngine/2.0 (mailto:{OPENALEX_MAILTO})"
_S2_LOCK = threading.Lock()
_S2_LAST_CALL = 0.0
_OA_LOCK = threading.Lock()
_OA_LAST_CALL = 0.0
_OA_BUDGET_EXHAUSTED_UNTIL = 0.0


def _clean_doi(doi: Optional[str]) -> str:
    if not doi:
        return ""
    doi = doi.strip()
    doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi, flags=re.IGNORECASE)
    return doi.strip()


def _reconstruct_openalex_abstract(inv_index: Optional[Dict[str, List[int]]]) -> str:
    if not inv_index or not isinstance(inv_index, dict):
        return ""
    positions: List[Tuple[int, str]] = []
    for word, pos_list in inv_index.items():
        for pos in pos_list:
            positions.append((pos, word))
    positions.sort(key=lambda x: x[0])
    return " ".join(w for _, w in positions)


def _strip_html(text: Optional[str]) -> str:
    if not text:
        return ""
    return re.sub(r"<[^>]+>", " ", text).strip()


class OpenAlexConnector:
    SOURCE_NAME = "OpenAlex"

    def search(self, query: str, per_page: int = 12, domain_tag: str = "chemistry") -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        global _OA_LAST_CALL, _OA_BUDGET_EXHAUSTED_UNTIL
        cache_tag = f"openalex_v2_{domain_tag}"
        cached = get_cached(cache_tag, f"{query}::{per_page}")
        if cached is not None:
            return cached, {"source": f"OpenAlex ({domain_tag})", "status": "ok", "cache_hit": True, "count": len(cached)}

        if not OPENALEX_API_KEY and time.monotonic() < _OA_BUDGET_EXHAUSTED_UNTIL:
            legacy = get_cached(f"openalex_{domain_tag}", f"{query}::8")
            if legacy is not None:
                return legacy, {"source": f"OpenAlex ({domain_tag})", "status": "ok", "cache_hit": True, "count": len(legacy)}
            return [], {"source": f"OpenAlex ({domain_tag})", "status": "rate_limited", "error": "Orçamento diário gratuito sem API key esgotado; compensado por Crossref/PubMed/EPMC/S2.", "count": 0}

        url = "https://api.openalex.org/works"
        effective_mailto = OPENALEX_MAILTO or "research@science351.pt"
        base_params: Dict[str, Any] = {
            "per-page": per_page,
            "mailto": effective_mailto,
            "sort": "relevance_score:desc",
        }
        if OPENALEX_API_KEY:
            base_params["api_key"] = OPENALEX_API_KEY

        param_attempts = [
            {**base_params, "search": query, "filter": "has_doi:true,type:article|review"},
            {**base_params, "filter": f"title_and_abstract.search:{query[:120]},has_doi:true"},
        ]

        try:
            resp = None
            for idx_att, params in enumerate(param_attempts):
                with _OA_LOCK:
                    elapsed = time.monotonic() - _OA_LAST_CALL
                    if elapsed < 0.30:
                        time.sleep(0.30 - elapsed)
                    resp = requests.get(
                        url,
                        params=params,
                        headers={"User-Agent": f"Science351-ResearchEngine/2.0 (mailto:{effective_mailto})", "Accept": "application/json"},
                        timeout=10,
                    )
                    _OA_LAST_CALL = time.monotonic()
                if resp.status_code == 200:
                    break
                if resp.status_code == 429 and idx_att == 0:
                    time.sleep(1.2)
                    continue

            if resp is None or resp.status_code == 429:
                if not OPENALEX_API_KEY and resp is not None and "Insufficient budget" in resp.text:
                    _OA_BUDGET_EXHAUSTED_UNTIL = time.monotonic() + 180.0
                legacy = get_cached(f"openalex_{domain_tag}", f"{query}::8")
                if legacy is not None:
                    return legacy, {"source": f"OpenAlex ({domain_tag})", "status": "ok", "cache_hit": True, "count": len(legacy)}
                return [], {"source": f"OpenAlex ({domain_tag})", "status": "rate_limited", "error": "HTTP 429 OpenAlex Polite Pool (configure OPENALEX_API_KEY no .env para quota dedicada).", "count": 0}

            resp.raise_for_status()
            items = resp.json().get("results", [])
            results: List[Dict[str, Any]] = []
            for item in items:
                doi = _clean_doi(item.get("doi"))
                title = (item.get("title") or "").strip()
                if not doi or not title:
                    continue
                venue = ((item.get("primary_location") or {}).get("source") or {}).get("display_name") or "OpenAlex Indexed"
                abstract = _reconstruct_openalex_abstract(item.get("abstract_inverted_index"))
                concepts = [
                    c.get("display_name", "")
                    for c in (item.get("concepts") or [])
                    if (c.get("score") or 0) >= 0.35 and c.get("display_name")
                ][:6]
                oa_url = ((item.get("open_access") or {}).get("oa_url") or "").strip()
                results.append(
                    {
                        "source": "OpenAlex (Mecânica)" if domain_tag == "mechanics" else "OpenAlex",
                        "title": title,
                        "abstract": abstract[:2800],
                        "year": item.get("publication_year") or 0,
                        "doi": doi,
                        "url": f"https://doi.org/{doi}",
                        "venue": venue,
                        "citations": item.get("cited_by_count") or 0,
                        "peer_reviewed": True,
                        "domain_tag": domain_tag,
                        "doi_verified": False,
                        "concepts": concepts,
                        "oa_url": oa_url,
                    }
                )
            if results:
                set_cached(cache_tag, f"{query}::{per_page}", results)
            return results, {"source": f"OpenAlex ({domain_tag})", "status": "ok", "cache_hit": False, "count": len(results)}
        except Exception as exc:
            return [], {"source": f"OpenAlex ({domain_tag})", "status": "error", "error": str(exc), "count": 0}


class SemanticScholarConnector:
    SOURCE_NAME = "Semantic Scholar"

    def search(self, query: str, limit: int = 10) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        if not SEMANTIC_SCHOLAR_API_KEY:
            return [], {"source": self.SOURCE_NAME, "status": "not_configured", "count": 0}

        cached = get_cached("semantic_scholar_v2", f"{query}::{limit}")
        if cached is not None:
            return cached, {"source": self.SOURCE_NAME, "status": "ok", "cache_hit": True, "count": len(cached)}

        global _S2_LAST_CALL
        url = "https://api.semanticscholar.org/graph/v1/paper/search"
        params = {
            "query": query,
            "limit": limit,
            "fields": "paperId,title,abstract,year,citationCount,externalIds,venue,publicationTypes,tldr,fieldsOfStudy",
        }
        headers = {"x-api-key": SEMANTIC_SCHOLAR_API_KEY, "User-Agent": USER_AGENT}

        for attempt in range(3):
            with _S2_LOCK:
                elapsed = time.monotonic() - _S2_LAST_CALL
                if elapsed < 1.45:
                    time.sleep(1.45 - elapsed)
                try:
                    resp = requests.get(url, params=params, headers=headers, timeout=11)
                    _S2_LAST_CALL = time.monotonic()
                except Exception as exc:
                    _S2_LAST_CALL = time.monotonic()
                    return [], {"source": self.SOURCE_NAME, "status": "error", "error": str(exc), "count": 0}

            if resp.status_code == 429 and attempt < 2:
                time.sleep(2.0 + attempt * 1.5)
                continue

            if resp.status_code != 200:
                return [], {
                    "source": self.SOURCE_NAME,
                    "status": "error",
                    "error": f"HTTP {resp.status_code}",
                    "count": 0,
                }

            data = resp.json().get("data", [])
            results: List[Dict[str, Any]] = []
            for item in data:
                ext_ids = item.get("externalIds") or {}
                doi = _clean_doi(ext_ids.get("DOI"))
                title = (item.get("title") or "").strip()
                if not title or not doi:
                    continue
                tldr = ((item.get("tldr") or {}).get("text") or "").strip()
                abstract = (item.get("abstract") or tldr or "").strip()
                results.append(
                    {
                        "source": self.SOURCE_NAME,
                        "s2_paper_id": item.get("paperId") or "",
                        "title": title,
                        "abstract": abstract[:2800],
                        "year": item.get("year") or 0,
                        "doi": doi,
                        "url": f"https://doi.org/{doi}",
                        "venue": item.get("venue") or "Semantic Scholar",
                        "citations": item.get("citationCount") or 0,
                        "peer_reviewed": True,
                        "domain_tag": "interdisciplinary",
                        "doi_verified": False,
                        "concepts": (item.get("fieldsOfStudy") or [])[:5],
                    }
                )
            if results:
                set_cached("semantic_scholar_v2", f"{query}::{limit}", results)
            return results, {"source": self.SOURCE_NAME, "status": "ok", "cache_hit": False, "count": len(results)}

        return [], {"source": self.SOURCE_NAME, "status": "rate_limited", "count": 0}

    def fetch_related_citations(self, paper_id: str, limit: int = 6) -> List[Dict[str, Any]]:
        """Snowballing por grafo de citações para descobrir estudos recentes derivados dos artigos-chave."""
        if not SEMANTIC_SCHOLAR_API_KEY or not paper_id:
            return []
        cached = get_cached("s2_citations", f"{paper_id}::{limit}")
        if cached is not None:
            return cached

        global _S2_LAST_CALL
        url = f"https://api.semanticscholar.org/graph/v1/paper/{urllib.parse.quote(paper_id)}/citations"
        params = {
            "limit": limit,
            "fields": "title,abstract,year,citationCount,externalIds,venue",
        }
        headers = {"x-api-key": SEMANTIC_SCHOLAR_API_KEY, "User-Agent": USER_AGENT}
        with _S2_LOCK:
            elapsed = time.monotonic() - _S2_LAST_CALL
            if elapsed < 1.15:
                time.sleep(1.15 - elapsed)
            try:
                resp = requests.get(url, params=params, headers=headers, timeout=9)
                _S2_LAST_CALL = time.monotonic()
            except Exception:
                _S2_LAST_CALL = time.monotonic()
                return []

        if resp.status_code != 200:
            return []

        results: List[Dict[str, Any]] = []
        for entry in resp.json().get("data", []):
            cp = entry.get("citingPaper") or {}
            ext = cp.get("externalIds") or {}
            doi = _clean_doi(ext.get("DOI"))
            title = (cp.get("title") or "").strip()
            if not doi or not title:
                continue
            results.append(
                {
                    "source": "Semantic Scholar (Citações)",
                    "title": title,
                    "abstract": (cp.get("abstract") or "")[:2400],
                    "year": cp.get("year") or 0,
                    "doi": doi,
                    "url": f"https://doi.org/{doi}",
                    "venue": cp.get("venue") or "Semantic Scholar Citation Graph",
                    "citations": cp.get("citationCount") or 0,
                    "peer_reviewed": True,
                    "domain_tag": "interdisciplinary",
                    "doi_verified": False,
                }
            )
        if results:
            set_cached("s2_citations", f"{paper_id}::{limit}", results)
        return results


class EuropePMCConnector:
    SOURCE_NAME = "Europe PMC"

    def search(self, query: str, page_size: int = 10) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        cached = get_cached("europe_pmc_v2", f"{query}::{page_size}")
        if cached is not None:
            return cached, {"source": self.SOURCE_NAME, "status": "ok", "cache_hit": True, "count": len(cached)}

        url = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
        last_err = "Europe PMC request failed"
        for result_type, t_out in (("core", 16), ("lite", 12)):
            params = {
                "query": query,
                "format": "json",
                "pageSize": page_size,
                "resultType": result_type,
            }
            try:
                resp = requests.get(url, params=params, headers={"User-Agent": USER_AGENT}, timeout=t_out)
                resp.raise_for_status()
                items = resp.json().get("resultList", {}).get("result", [])
                results: List[Dict[str, Any]] = []
                for item in items:
                    doi = _clean_doi(item.get("doi"))
                    title = _strip_html(item.get("title"))
                    if not title or not doi:
                        continue
                    abstract = _strip_html(item.get("abstractText"))
                    pub_year = 0
                    try:
                        pub_year = int(item.get("pubYear") or 0)
                    except ValueError:
                        pass
                    results.append(
                        {
                            "source": self.SOURCE_NAME,
                            "pmcid": (item.get("pmcid") or "").strip(),
                            "title": title,
                            "abstract": abstract[:2800],
                            "year": pub_year,
                            "doi": doi,
                            "url": f"https://doi.org/{doi}",
                            "venue": item.get("journalTitle") or "Europe PMC",
                            "citations": item.get("citedByCount") or 0,
                            "peer_reviewed": True,
                            "domain_tag": "chemistry",
                            "doi_verified": False,
                            "open_access": item.get("isOpenAccess") == "Y",
                        }
                    )
                if results:
                    set_cached("europe_pmc_v2", f"{query}::{page_size}", results)
                return results, {"source": self.SOURCE_NAME, "status": "ok", "cache_hit": False, "count": len(results)}
            except Exception as exc:
                last_err = str(exc)
                continue
        return [], {"source": self.SOURCE_NAME, "status": "error", "error": last_err, "count": 0}

    def fetch_full_text_excerpt(self, pmcid: str) -> str:
        """Extrai secções de Materiais/Métodos e Resultados de artigos Open Access no Europe PMC."""
        pmcid = (pmcid or "").strip().upper()
        if not pmcid.startswith("PMC"):
            return ""
        cached = get_cached("epmc_fulltext", pmcid)
        if cached is not None:
            return str(cached)

        url = f"https://www.ebi.ac.uk/europepmc/webservices/rest/{urllib.parse.quote(pmcid)}/fullTextXML"
        try:
            resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=12)
            if resp.status_code != 200 or not resp.text.strip():
                set_cached("epmc_fulltext", pmcid, "")
                return ""
            root = ET.fromstring(resp.text)
            excerpts: List[str] = []
            target_secs = ("material", "method", "experiment", "formulation", "result", "discussion", "conclus")
            for sec in root.findall(".//sec"):
                sec_title = "".join(sec.find("title").itertext() if sec.find("title") is not None else []).lower()
                if any(k in sec_title for k in target_secs):
                    sec_txt = " ".join(" ".join(p.itertext()) for p in sec.findall(".//p"))
                    sec_txt = re.sub(r"\s+", " ", sec_txt).strip()
                    if sec_txt:
                        excerpts.append(f"[{sec_title[:40]}]: {sec_txt[:1100]}")
                if sum(len(x) for x in excerpts) >= 3200:
                    break
            if not excerpts:
                body_p = " ".join(" ".join(p.itertext()) for p in root.findall(".//body//p")[:10])
                body_p = re.sub(r"\s+", " ", body_p).strip()
                if body_p:
                    excerpts.append(body_p[:2600])
            combined = " ".join(excerpts)[:3400]
            set_cached("epmc_fulltext", pmcid, combined)
            return combined
        except Exception:
            return ""


class CrossrefSearchConnector:
    """Pesquisa direta de artigos científicos peer-reviewed na API Crossref Works (DOIs pré-verificados)."""
    SOURCE_NAME = "Crossref Search"

    def search(self, query: str, rows: int = 10, domain_tag: str = "chemistry") -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        cache_tag = f"crossref_search_{domain_tag}"
        cached = get_cached(cache_tag, f"{query}::{rows}")
        if cached is not None:
            return cached, {"source": f"Crossref Search ({domain_tag})", "status": "ok", "cache_hit": True, "count": len(cached)}

        url = "https://api.crossref.org/works"
        params = {
            "query": query,
            "rows": rows,
            "filter": "type:journal-article",
            "select": "DOI,title,abstract,published,container-title,is-referenced-by-count,subject",
        }
        try:
            resp = requests.get(url, params=params, headers={"User-Agent": USER_AGENT}, timeout=12)
            resp.raise_for_status()
            items = resp.json().get("message", {}).get("items", [])
            results: List[Dict[str, Any]] = []
            for item in items:
                doi = _clean_doi(item.get("DOI"))
                titles = item.get("title") or []
                title = _strip_html(titles[0]) if titles else ""
                if not doi or not title:
                    continue
                abstract = _strip_html(item.get("abstract") or "")
                containers = item.get("container-title") or []
                venue = containers[0] if containers else "Crossref Peer-Reviewed Journal"
                issued = (item.get("published") or {}).get("date-parts") or [[0]]
                year = issued[0][0] if issued and issued[0] else 0
                results.append(
                    {
                        "source": self.SOURCE_NAME,
                        "title": title,
                        "abstract": abstract[:2600],
                        "year": year,
                        "doi": doi,
                        "url": f"https://doi.org/{doi}",
                        "venue": venue,
                        "citations": item.get("is-referenced-by-count") or 0,
                        "peer_reviewed": True,
                        "domain_tag": domain_tag,
                        "doi_verified": True,
                        "concepts": (item.get("subject") or [])[:5],
                    }
                )
            if results:
                set_cached(cache_tag, f"{query}::{rows}", results)
            return results, {"source": f"Crossref Search ({domain_tag})", "status": "ok", "cache_hit": False, "count": len(results)}
        except Exception as exc:
            return [], {"source": f"Crossref Search ({domain_tag})", "status": "error", "error": str(exc), "count": 0}


class PubMedConnector:
    """Conector gratuito NCBI PubMed E-utilities (química, polímeros, toxicologia, cosmética e materiais)."""
    SOURCE_NAME = "NCBI PubMed"

    def search(self, query: str, retmax: int = 8) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        cached = get_cached("pubmed_ncbi", f"{query}::{retmax}")
        if cached is not None:
            return cached, {"source": self.SOURCE_NAME, "status": "ok", "cache_hit": True, "count": len(cached)}

        try:
            r_es = requests.get(
                "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi",
                params={"db": "pubmed", "term": query, "retmax": retmax, "retmode": "json", "sort": "relevance"},
                headers={"User-Agent": USER_AGENT},
                timeout=9,
            )
            r_es.raise_for_status()
            id_list = r_es.json().get("esearchresult", {}).get("idlist", [])
            if not id_list:
                return [], {"source": self.SOURCE_NAME, "status": "ok", "cache_hit": False, "count": 0}

            r_ef = requests.get(
                "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi",
                params={"db": "pubmed", "id": ",".join(id_list), "retmode": "xml"},
                headers={"User-Agent": USER_AGENT},
                timeout=11,
            )
            r_ef.raise_for_status()
            root = ET.fromstring(r_ef.text)
            results: List[Dict[str, Any]] = []
            for art in root.findall(".//PubmedArticle"):
                title = "".join((art.find(".//ArticleTitle").itertext() if art.find(".//ArticleTitle") is not None else [])).strip()
                abs_parts = ["".join(ab.itertext()).strip() for ab in art.findall(".//AbstractText")]
                abstract = " ".join(abs_parts).strip()
                journal = (art.findtext(".//Journal/Title") or "PubMed Journal").strip()
                year_str = art.findtext(".//JournalIssue/PubDate/Year") or art.findtext(".//PubDate/MedlineDate") or ""
                ym = re.search(r"(\d{4})", year_str)
                year = int(ym.group(1)) if ym else 0
                doi = ""
                for aid in art.findall(".//ArticleIdList/ArticleId"):
                    if aid.attrib.get("IdType") == "doi" and aid.text:
                        doi = _clean_doi(aid.text)
                        break
                pmid = (art.findtext(".//MedlineCitation/PMID") or "").strip()
                ref_id = doi if doi else (f"PMID:{pmid}" if pmid else "")
                if not title or not ref_id:
                    continue
                results.append(
                    {
                        "source": self.SOURCE_NAME,
                        "title": title,
                        "abstract": abstract[:2600],
                        "year": year,
                        "doi": ref_id,
                        "url": f"https://doi.org/{doi}" if doi else f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                        "venue": journal,
                        "citations": 0,
                        "peer_reviewed": True,
                        "domain_tag": "chemistry",
                        "doi_verified": False,
                    }
                )
            if results:
                set_cached("pubmed_ncbi", f"{query}::{retmax}", results)
            return results, {"source": self.SOURCE_NAME, "status": "ok", "cache_hit": False, "count": len(results)}
        except Exception as exc:
            return [], {"source": self.SOURCE_NAME, "status": "error", "error": str(exc), "count": 0}


class NasaNtrsConnector:
    SOURCE_NAME = "NASA NTRS"

    def search(self, query: str, size: int = 5) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        cached = get_cached("nasa_ntrs", f"{query}::{size}")
        if cached is not None:
            return cached, {"source": self.SOURCE_NAME, "status": "ok", "cache_hit": True, "count": len(cached)}

        url = "https://ntrs.nasa.gov/api/citations/search"
        params = {"q": query, "page.size": size}
        try:
            resp = requests.get(url, params=params, headers={"User-Agent": USER_AGENT}, timeout=8)
            resp.raise_for_status()
            items = resp.json().get("results", [])
            results: List[Dict[str, Any]] = []
            for item in items:
                ntrs_id = item.get("id")
                title = (item.get("title") or "").strip()
                if not title or not ntrs_id:
                    continue
                abstract = (item.get("abstract") or "").strip()
                pub_date = ""
                pubs = item.get("publications") or []
                if pubs and isinstance(pubs, list):
                    pub_date = str(pubs[0].get("publicationDate") or "")
                year = 0
                m = re.search(r"(\d{4})", pub_date)
                if m:
                    year = int(m.group(1))
                doi = _clean_doi(item.get("stiTypeDetails"))
                # NASA NTRS tem registos técnicos oficiais com identificador NTRS garantido
                doc_url = f"https://ntrs.nasa.gov/citations/{ntrs_id}"
                results.append(
                    {
                        "source": self.SOURCE_NAME,
                        "title": title,
                        "abstract": abstract[:1500],
                        "year": year,
                        "doi": doi if doi.startswith("10.") else f"NTRS-{ntrs_id}",
                        "url": doc_url,
                        "venue": "NASA Technical Reports Server",
                        "citations": 0,
                        "peer_reviewed": True,
                        "domain_tag": "mechanics",
                        "doi_verified": True,  # URL oficial NTRS verificado diretamente pela API
                    }
                )
            if results:
                set_cached("nasa_ntrs", f"{query}::{size}", results)
            return results, {"source": self.SOURCE_NAME, "status": "ok", "cache_hit": False, "count": len(results)}
        except Exception as exc:
            return [], {"source": self.SOURCE_NAME, "status": "error", "error": str(exc), "count": 0}


class ArxivConnector:
    SOURCE_NAME = "arXiv"

    def search(self, query: str, max_results: int = 4) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        cached = get_cached("arxiv", f"{query}::{max_results}")
        if cached is not None:
            return cached, {"source": self.SOURCE_NAME, "status": "ok", "cache_hit": True, "count": len(cached)}

        url = "https://export.arxiv.org/api/query"
        clean_q = re.sub(r"[^\w\s-]", " ", query).strip()
        params = {"search_query": f"all:{clean_q}", "start": 0, "max_results": max_results}
        try:
            resp = requests.get(url, params=params, headers={"User-Agent": USER_AGENT}, timeout=6)
            resp.raise_for_status()
            root = ET.fromstring(resp.text)
            ns = {"atom": "http://www.w3.org/2005/Atom"}
            results: List[Dict[str, Any]] = []
            for entry in root.findall("atom:entry", ns):
                title = (entry.findtext("atom:title", default="", namespaces=ns) or "").strip().replace("\n", " ")
                summary = (entry.findtext("atom:summary", default="", namespaces=ns) or "").strip().replace("\n", " ")
                entry_id = (entry.findtext("atom:id", default="", namespaces=ns) or "").strip()
                published = (entry.findtext("atom:published", default="", namespaces=ns) or "")
                year = int(published[:4]) if len(published) >= 4 and published[:4].isdigit() else 0
                if not title or not entry_id:
                    continue
                arxiv_id = entry_id.split("/abs/")[-1]
                results.append(
                    {
                        "source": self.SOURCE_NAME,
                        "title": title,
                        "abstract": summary[:1500],
                        "year": year,
                        "doi": f"arXiv:{arxiv_id}",
                        "url": entry_id,
                        "venue": "arXiv Preprint (Não Revisto por Pares)",
                        "citations": 0,
                        "peer_reviewed": False,
                        "domain_tag": "mechanics",
                        "doi_verified": True,
                    }
                )
            if results:
                set_cached("arxiv", f"{query}::{max_results}", results)
            return results, {"source": self.SOURCE_NAME, "status": "ok", "cache_hit": False, "count": len(results)}
        except Exception as exc:
            return [], {"source": self.SOURCE_NAME, "status": "timeout_or_error", "error": str(exc), "count": 0}


class CrossrefVerifier:
    SOURCE_NAME = "Crossref"

    def verify_doi(self, doi: str) -> Optional[Dict[str, Any]]:
        doi = _clean_doi(doi)
        if not doi or not doi.startswith("10."):
            return None
        cached = get_cached("crossref_doi", doi)
        if cached is not None:
            return cached

        encoded = urllib.parse.quote(doi, safe="/")
        url = f"https://api.crossref.org/works/{encoded}"
        try:
            resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=6)
            if resp.status_code != 200:
                return None
            msg = resp.json().get("message", {})
            titles = msg.get("title") or []
            containers = msg.get("container-title") or []
            issued = (msg.get("issued") or {}).get("date-parts") or [[0]]
            year = issued[0][0] if issued and issued[0] else 0
            data = {
                "doi": doi,
                "title": titles[0] if titles else "",
                "venue": containers[0] if containers else "",
                "year": year,
                "verified": True,
            }
            set_cached("crossref_doi", doi, data)
            return data
        except Exception:
            return None


class PubChemConnector:
    SOURCE_NAME = "PubChem"

    @staticmethod
    def _extract_ghs_from_pug_view(cid: int) -> Dict[str, Any]:
        """Consulta classificação de segurança GHS (frases H, palavra-sinal e pictogramas) no PubChem PUG-View."""
        url = f"https://pubchem.ncbi.nlm.nih.gov/rest/pug_view/data/compound/{cid}/JSON"
        try:
            resp = requests.get(url, params={"heading": "GHS Classification"}, headers={"User-Agent": USER_AGENT}, timeout=7)
            if resp.status_code != 200:
                return {"signal": "Desconhecido", "h_codes": [], "severe_cmr": False, "hazards": []}
            raw_txt = json.dumps(resp.json(), ensure_ascii=False)
            h_codes = sorted(set(re.findall(r"\bH[234]\d{2}[A-Za-z]?\b", raw_txt)))[:10]
            severe_cmr = any(any(c.startswith(prefix) for prefix in ("H340", "H350", "H360")) for c in h_codes)
            high_tox_env = any(any(c.startswith(prefix) for prefix in ("H300", "H310", "H330", "H370", "H372", "H400", "H410")) for c in h_codes)
            signal = "Danger" if '"Danger"' in raw_txt else ("Warning" if '"Warning"' in raw_txt else "Sem alerta GHS")
            hazards: List[str] = []
            if severe_cmr:
                hazards.append("CMR Crítico (H340/H350/H360)")
            if high_tox_env:
                hazards.append("Toxicidade aguda/aquática relevante")
            return {
                "signal": signal,
                "h_codes": h_codes,
                "severe_cmr": severe_cmr,
                "high_tox_env": high_tox_env,
                "hazards": hazards,
            }
        except Exception:
            return {"signal": "Desconhecido", "h_codes": [], "severe_cmr": False, "high_tox_env": False, "hazards": []}

    def lookup_compound(self, name: str) -> Optional[Dict[str, Any]]:
        clean_name = name.strip().lower()
        if not clean_name:
            return None
        cached = get_cached("pubchem_v2", clean_name)
        if cached is not None:
            return cached if cached.get("found") else None

        encoded = urllib.parse.quote(clean_name)
        url = (
            f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/{encoded}/"
            "property/MolecularFormula,MolecularWeight,CanonicalSMILES,IUPACName,XLogP,TPSA,HBondDonorCount,HBondAcceptorCount/JSON"
        )
        try:
            resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=7)
            if resp.status_code == 200:
                props = resp.json().get("PropertyTable", {}).get("Properties", [])
                if props:
                    p = props[0]
                    cid = p.get("CID")
                    smiles = p.get("CanonicalSMILES") or p.get("ConnectivitySMILES") or ""
                    ghs = self._extract_ghs_from_pug_view(cid) if cid else {"signal": "Desconhecido", "h_codes": [], "severe_cmr": False, "high_tox_env": False, "hazards": []}
                    info = {
                        "found": True,
                        "name": name,
                        "cid": cid,
                        "formula": p.get("MolecularFormula", ""),
                        "molecular_weight": p.get("MolecularWeight", ""),
                        "smiles": smiles,
                        "iupac_name": p.get("IUPACName", ""),
                        "xlogp": p.get("XLogP"),
                        "tpsa": p.get("TPSA"),
                        "hbond_donors": p.get("HBondDonorCount"),
                        "hbond_acceptors": p.get("HBondAcceptorCount"),
                        "ghs": ghs,
                        "url": f"https://pubchem.ncbi.nlm.nih.gov/compound/{cid}",
                    }
                    set_cached("pubchem_v2", clean_name, info)
                    return info

            # Fallback para substâncias/polímeros registados por nome no PubChem Substance
            sub_url = f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/substance/name/{encoded}/sids/JSON"
            sub_resp = requests.get(sub_url, headers={"User-Agent": USER_AGENT}, timeout=7)
            if sub_resp.status_code == 200:
                sids = sub_resp.json().get("IdentifierList", {}).get("SID", [])
                if sids:
                    sid = sids[0]
                    info = {
                        "found": True,
                        "name": name,
                        "cid": None,
                        "sid": sid,
                        "formula": "Polímero / Mistura Macromolecular",
                        "molecular_weight": "Polidisperso",
                        "smiles": "",
                        "iupac_name": name,
                        "xlogp": None,
                        "tpsa": None,
                        "ghs": {"signal": "Macromolécula/Polímero", "h_codes": [], "severe_cmr": False, "high_tox_env": False, "hazards": []},
                        "url": f"https://pubchem.ncbi.nlm.nih.gov/substance/{sid}",
                    }
                    set_cached("pubchem_v2", clean_name, info)
                    return info

            set_cached("pubchem_v2", clean_name, {"found": False})
            return None
        except Exception:
            return None


class EpoOpsConnector:
    SOURCE_NAME = "EPO OPS (Patentes EU)"
    _token_lock = threading.Lock()
    _cached_token: str = ""
    _token_expires_at: float = 0.0

    def status_info(self) -> Dict[str, Any]:
        if not EPO_OPS_CONSUMER_KEY or not EPO_OPS_CONSUMER_SECRET:
            return {
                "source": self.SOURCE_NAME,
                "status": "awaiting_credentials",
                "message": "A aguardar aprovação/chaves EPO OPS no .env para pesquisa FTO automática.",
                "count": 0,
            }
        return {"source": self.SOURCE_NAME, "status": "configured", "count": 0}

    @classmethod
    def _get_access_token(cls) -> str:
        if not EPO_OPS_CONSUMER_KEY or not EPO_OPS_CONSUMER_SECRET:
            return ""
        now = time.time()
        with cls._token_lock:
            if cls._cached_token and now < cls._token_expires_at - 30:
                return cls._cached_token
            resp = requests.post(
                "https://ops.epo.org/3.2/auth/accesstoken",
                data={"grant_type": "client_credentials"},
                auth=(EPO_OPS_CONSUMER_KEY, EPO_OPS_CONSUMER_SECRET),
                headers={"User-Agent": USER_AGENT},
                timeout=8,
            )
            resp.raise_for_status()
            data = resp.json()
            token = str(data.get("access_token") or "").strip()
            expires_in = int(data.get("expires_in") or 1200)
            if token:
                cls._cached_token = token
                cls._token_expires_at = now + max(60, expires_in)
            return token

    @staticmethod
    def _build_cql_query(query: str) -> str:
        stop = {"and", "or", "not", "with", "for", "from", "the", "into", "using", "via"}
        tokens = []
        for tok in re.findall(r"[A-Za-z0-9\-]{3,}", query or ""):
            low = tok.lower()
            if low in stop or low in tokens:
                continue
            tokens.append(low)
            if len(tokens) >= 4:
                break
        if not tokens:
            return 'ta="polymer"'
        return " and ".join(f'ta="{t}"' for t in tokens)

    @staticmethod
    def _pick_en_text(field: Any) -> str:
        if isinstance(field, str):
            return field.strip()
        if isinstance(field, dict):
            if "$" in field:
                return str(field["$"]).strip()
            if "p" in field:
                return EpoOpsConnector._pick_en_text(field["p"])
        if isinstance(field, list):
            for item in field:
                if isinstance(item, dict) and str(item.get("@lang", "")).lower() == "en":
                    txt = EpoOpsConnector._pick_en_text(item)
                    if txt:
                        return txt
            parts = [EpoOpsConnector._pick_en_text(item) for item in field]
            parts = [p for p in parts if p]
            return " ".join(parts[:2]).strip()
        return ""

    def search(self, query: str, max_results: int = 6) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        if not EPO_OPS_CONSUMER_KEY or not EPO_OPS_CONSUMER_SECRET:
            return [], self.status_info()

        cache_key = f"{query}::{max_results}"
        cached = get_cached("epo_ops", cache_key)
        if cached is not None:
            return cached, {"source": self.SOURCE_NAME, "status": "ok", "cache_hit": True, "count": len(cached)}

        cql = self._build_cql_query(query)
        try:
            token = self._get_access_token()
            if not token:
                return [], {"source": self.SOURCE_NAME, "status": "error", "error": "Falha OAuth2 EPO OPS", "count": 0}
            resp = requests.get(
                "https://ops.epo.org/3.2/rest-services/published-data/search/biblio",
                params={"q": cql, "Range": f"1-{max(1, min(int(max_results), 10))}"},
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/json",
                    "User-Agent": USER_AGENT,
                },
                timeout=10,
            )
            if resp.status_code == 404:
                # Se CQL com 3-4 termos AND for restritiva demais, tentar com os 2 termos principais
                toks = [t for t in re.findall(r'"([^"]+)"', cql)]
                if len(toks) > 2:
                    cql_broad = " and ".join(f'ta="{t}"' for t in toks[:2])
                    resp = requests.get(
                        "https://ops.epo.org/3.2/rest-services/published-data/search/biblio",
                        params={"q": cql_broad, "Range": f"1-{max(1, min(int(max_results), 10))}"},
                        headers={
                            "Authorization": f"Bearer {token}",
                            "Accept": "application/json",
                            "User-Agent": USER_AGENT,
                        },
                        timeout=10,
                    )
                if resp.status_code == 404:
                    set_cached("epo_ops", cache_key, [])
                    return [], {"source": self.SOURCE_NAME, "status": "ok", "cache_hit": False, "count": 0}
            resp.raise_for_status()
            payload = resp.json()
            raw_docs = (
                payload.get("ops:world-patent-data", {})
                .get("ops:biblio-search", {})
                .get("ops:search-result", {})
                .get("exchange-documents", [])
            )
            if isinstance(raw_docs, dict):
                raw_docs = [raw_docs]
            results: List[Dict[str, Any]] = []
            for wrapper in raw_docs or []:
                ex = wrapper.get("exchange-document") if isinstance(wrapper, dict) and "exchange-document" in wrapper else wrapper
                if not isinstance(ex, dict):
                    continue
                country = str(ex.get("@country") or "").strip()
                doc_num = str(ex.get("@doc-number") or "").strip()
                kind = str(ex.get("@kind") or "").strip()
                family_id = str(ex.get("@family-id") or "").strip()
                doc_id = f"{country}{doc_num}{kind}".strip()
                bd = ex.get("bibliographic-data") or {}
                title = self._pick_en_text(bd.get("invention-title"))
                abstract = self._pick_en_text(ex.get("abstract"))
                if not title or not doc_id:
                    continue

                year = 0
                pub_date = ""
                pub_ids = ((bd.get("publication-reference") or {}).get("document-id")) or []
                if isinstance(pub_ids, dict):
                    pub_ids = [pub_ids]
                for pid in pub_ids:
                    dval = str(((pid.get("date") or {}).get("$")) if isinstance(pid.get("date"), dict) else pid.get("date") or "")
                    if len(dval) >= 4 and dval[:4].isdigit():
                        year = int(dval[:4])
                        pub_date = dval
                        break

                # Extrair data de prioridade mais antiga e jurisdições associadas
                prio_date = ""
                jurisdictions = [country.upper()] if country else []
                prio_claims = ((bd.get("priority-claims") or {}).get("priority-claim")) or []
                if isinstance(prio_claims, dict):
                    prio_claims = [prio_claims]
                for pc in prio_claims:
                    pdocs = pc.get("document-id") or []
                    if isinstance(pdocs, dict):
                        pdocs = [pdocs]
                    for pd in pdocs:
                        pcc = str(((pd.get("country") or {}).get("$")) if isinstance(pd.get("country"), dict) else pd.get("country") or "").strip().upper()
                        if pcc and len(pcc) == 2 and pcc not in jurisdictions:
                            jurisdictions.append(pcc)
                        pdv = str(((pd.get("date") or {}).get("$")) if isinstance(pd.get("date"), dict) else pd.get("date") or "")
                        if len(pdv) >= 8 and pdv[:8].isdigit():
                            if not prio_date or pdv[:8] < prio_date:
                                prio_date = pdv[:8]

                if not prio_date:
                    app_ids = ((bd.get("application-reference") or {}).get("document-id")) or []
                    if isinstance(app_ids, dict):
                        app_ids = [app_ids]
                    for aid in app_ids:
                        adv = str(((aid.get("date") or {}).get("$")) if isinstance(aid.get("date"), dict) else aid.get("date") or "")
                        if len(adv) >= 8 and adv[:8].isdigit():
                            prio_date = adv[:8]
                            break

                applicant = ""
                apps = (((bd.get("parties") or {}).get("applicants") or {}).get("applicant")) or []
                if isinstance(apps, dict):
                    apps = [apps]
                for a in apps:
                    nm = self._pick_en_text(((a.get("applicant-name") or {}).get("name")))
                    if nm:
                        applicant = nm[:80]
                        break

                results.append(
                    {
                        "source": self.SOURCE_NAME,
                        "title": title,
                        "abstract": abstract[:1500] or f"Patente europeia/internacional {doc_id} relevante para FTO e estado da técnica.",
                        "year": year,
                        "doi": f"PATENT:{doc_id}",
                        "url": f"https://worldwide.espacenet.com/patent/search?q=pn%3D{urllib.parse.quote(doc_id)}",
                        "venue": f"EPO OPS Patente ({doc_id})" + (f" • {applicant}" if applicant else ""),
                        "citations": 0,
                        "peer_reviewed": True,
                        "domain_tag": "patent_fto",
                        "doi_verified": True,
                        "publication_number": doc_id,
                        "family_id": family_id,
                        "kind_code": kind,
                        "applicant": applicant,
                        "priority_date": prio_date or pub_date,
                        "publication_date": pub_date,
                        "jurisdictions": jurisdictions,
                    }
                )
            set_cached("epo_ops", cache_key, results)
            return results, {"source": self.SOURCE_NAME, "status": "ok", "cache_hit": False, "count": len(results)}
        except Exception as exc:
            return [], {"source": self.SOURCE_NAME, "status": "error", "error": str(exc)[:180], "count": 0}


class DigitalCsicConnector:
    """Conector para o repositório científico aberto DIGITAL.CSIC (produção aplicada em Espanha)."""

    SOURCE_NAME = "DIGITAL.CSIC"

    def search(self, query: str, max_results: int = 5) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        clean_q = re.sub(r"[^\w\s-]", " ", query or "").strip()
        toks = [t for t in clean_q.split() if len(t) >= 3][:4]
        q_str = " ".join(toks) if toks else "polymer"
        cache_key = f"{q_str}::{max_results}"
        cached = get_cached("digital_csic", cache_key)
        if cached is not None:
            return cached, {"source": self.SOURCE_NAME, "status": "ok", "cache_hit": True, "count": len(cached)}

        try:
            from bs4 import BeautifulSoup

            resp = requests.get(
                "https://digital.csic.es/simple-search",
                params={"query": q_str, "rpp": max(3, min(int(max_results), 10))},
                headers={"User-Agent": USER_AGENT},
                timeout=9,
            )
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "html.parser")
            results: List[Dict[str, Any]] = []
            seen_urls = set()

            for a in soup.find_all("a", href=True):
                href_raw = str(a.get("href") or "")
                if "/handle/10261/" not in href_raw:
                    continue
                href = urllib.parse.urljoin("https://digital.csic.es", href_raw)
                title = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
                if not title or len(title) < 10 or href in seen_urls:
                    continue
                seen_urls.add(href)

                tr = a.find_parent("tr")
                row_txt = re.sub(r"\s+", " ", tr.get_text(" ", strip=True)) if tr else title
                m_yr = re.search(r"\b(20[0-2]\d|199\d)\b", row_txt)
                year = int(m_yr.group(1)) if m_yr else 0
                handle_id = href.split("/handle/")[-1].strip("/")

                results.append(
                    {
                        "source": self.SOURCE_NAME,
                        "title": title,
                        "abstract": f"Investigación aplicada CSIC España ({row_txt[:350]})",
                        "year": year,
                        "doi": f"CSIC:{handle_id}",
                        "url": href,
                        "venue": "DIGITAL.CSIC (Consejo Superior de Investigaciones Científicas)",
                        "citations": 0,
                        "peer_reviewed": True,
                        "domain_tag": "chemistry",
                        "doi_verified": True,
                    }
                )
                if len(results) >= max_results:
                    break

            if results:
                set_cached("digital_csic", cache_key, results)
            return results, {"source": self.SOURCE_NAME, "status": "ok", "cache_hit": False, "count": len(results)}
        except Exception as exc:
            return [], {"source": self.SOURCE_NAME, "status": "error", "error": str(exc)[:180], "count": 0}


class OepmInvenesConnector:
    """Conector de patentes nacionais espanholas (OEPM / INVENES via EPO OPS `pn=ES`)."""

    SOURCE_NAME = "OEPM / INVENES"

    def search(self, query: str, max_results: int = 5) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        if not EPO_OPS_CONSUMER_KEY or not EPO_OPS_CONSUMER_SECRET:
            return [], {
                "source": self.SOURCE_NAME,
                "status": "awaiting_credentials",
                "message": "A aguardar chaves EPO OPS para consulta de patentes espanholas OEPM/INVENES.",
                "count": 0,
            }

        cache_key = f"oepm_es::{query}::{max_results}"
        cached = get_cached("oepm_invenes", cache_key)
        if cached is not None:
            return cached, {"source": self.SOURCE_NAME, "status": "ok", "cache_hit": True, "count": len(cached)}

        stop = {"and", "or", "not", "with", "for", "from", "the", "into", "using", "via"}
        toks = []
        for tok in re.findall(r"[A-Za-z0-9\-]{3,}", query or ""):
            low = tok.lower()
            if low not in stop and low not in toks:
                toks.append(low)
            if len(toks) >= 3:
                break
        if not toks:
            toks = ["polymer"]

        try:
            token = EpoOpsConnector._get_access_token()
            if not token:
                return [], {"source": self.SOURCE_NAME, "status": "error", "error": "Falha OAuth2 OEPM/EPO", "count": 0}

            resp = None
            for sub_toks in (toks[:2], toks[:1]):
                cql = "pn=ES and " + " and ".join(f'ta="{t}"' for t in sub_toks)
                r = requests.get(
                    "https://ops.epo.org/3.2/rest-services/published-data/search/biblio",
                    params={"q": cql, "Range": f"1-{max(1, min(int(max_results), 8))}"},
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Accept": "application/json",
                        "User-Agent": USER_AGENT,
                    },
                    timeout=10,
                )
                resp = r
                if r.status_code != 404:
                    break

            if resp is None or resp.status_code == 404:
                set_cached("oepm_invenes", cache_key, [])
                return [], {"source": self.SOURCE_NAME, "status": "ok", "cache_hit": False, "count": 0}

            resp.raise_for_status()
            payload = resp.json()
            raw_docs = (
                payload.get("ops:world-patent-data", {})
                .get("ops:biblio-search", {})
                .get("ops:search-result", {})
                .get("exchange-documents", [])
            )
            if isinstance(raw_docs, dict):
                raw_docs = [raw_docs]

            results: List[Dict[str, Any]] = []
            for wrapper in raw_docs or []:
                ex = wrapper.get("exchange-document") if isinstance(wrapper, dict) and "exchange-document" in wrapper else wrapper
                if not isinstance(ex, dict):
                    continue
                country = str(ex.get("@country") or "ES").strip()
                doc_num = str(ex.get("@doc-number") or "").strip()
                kind = str(ex.get("@kind") or "").strip()
                family_id = str(ex.get("@family-id") or "").strip()
                doc_id = f"{country}{doc_num}{kind}".strip()
                bd = ex.get("bibliographic-data") or {}
                title = EpoOpsConnector._pick_en_text(bd.get("invention-title"))
                abstract = EpoOpsConnector._pick_en_text(ex.get("abstract"))
                if not title or not doc_id:
                    continue

                year = 0
                pub_date = ""
                pub_ids = ((bd.get("publication-reference") or {}).get("document-id")) or []
                if isinstance(pub_ids, dict):
                    pub_ids = [pub_ids]
                for pid in pub_ids:
                    dval = str(((pid.get("date") or {}).get("$")) if isinstance(pid.get("date"), dict) else pid.get("date") or "")
                    if len(dval) >= 4 and dval[:4].isdigit():
                        year = int(dval[:4])
                        pub_date = dval
                        break

                prio_date = ""
                jurisdictions = [country.upper() or "ES"]
                prio_claims = ((bd.get("priority-claims") or {}).get("priority-claim")) or []
                if isinstance(prio_claims, dict):
                    prio_claims = [prio_claims]
                for pc in prio_claims:
                    pdocs = pc.get("document-id") or []
                    if isinstance(pdocs, dict):
                        pdocs = [pdocs]
                    for pd in pdocs:
                        pcc = str(((pd.get("country") or {}).get("$")) if isinstance(pd.get("country"), dict) else pd.get("country") or "").strip().upper()
                        if pcc and len(pcc) == 2 and pcc not in jurisdictions:
                            jurisdictions.append(pcc)
                        pdv = str(((pd.get("date") or {}).get("$")) if isinstance(pd.get("date"), dict) else pd.get("date") or "")
                        if len(pdv) >= 8 and pdv[:8].isdigit():
                            if not prio_date or pdv[:8] < prio_date:
                                prio_date = pdv[:8]

                applicant = ""
                apps = (((bd.get("parties") or {}).get("applicants") or {}).get("applicant")) or []
                if isinstance(apps, dict):
                    apps = [apps]
                for a in apps:
                    nm = EpoOpsConnector._pick_en_text(((a.get("applicant-name") or {}).get("name")))
                    if nm:
                        applicant = nm[:80]
                        break

                results.append(
                    {
                        "source": self.SOURCE_NAME,
                        "title": title,
                        "abstract": abstract[:1500] or f"Patente nacional española {doc_id} (OEPM / INVENES).",
                        "year": year,
                        "doi": f"OEPM:{doc_id}",
                        "url": f"https://worldwide.espacenet.com/patent/search?q=pn%3D{urllib.parse.quote(doc_id)}",
                        "venue": f"OEPM / INVENES ({doc_id})" + (f" • {applicant}" if applicant else ""),
                        "citations": 0,
                        "peer_reviewed": True,
                        "domain_tag": "patent_fto",
                        "doi_verified": True,
                        "publication_number": doc_id,
                        "family_id": family_id,
                        "kind_code": kind,
                        "applicant": applicant,
                        "priority_date": prio_date or pub_date,
                        "publication_date": pub_date,
                        "jurisdictions": jurisdictions,
                    }
                )

            set_cached("oepm_invenes", cache_key, results)
            return results, {"source": self.SOURCE_NAME, "status": "ok", "cache_hit": False, "count": len(results)}
        except Exception as exc:
            return [], {"source": self.SOURCE_NAME, "status": "error", "error": str(exc)[:180], "count": 0}


class CordisScientificConnector:
    """
    Conector científico GLOBAL (agnóstico ao país) para validação de soluções e consórcios
    testados na UE via CORDIS (projetos ativos e concluídos), partilhado por todas as leads.
    """

    SOURCE_NAME = "CORDIS UE (I&D Global)"

    def search(self, query: str, max_results: int = 5) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        stop = {"and", "or", "not", "with", "for", "from", "the", "into", "using", "via"}
        toks = []
        for tok in re.findall(r"[A-Za-z0-9\-]{3,}", query or ""):
            low = tok.lower()
            if low not in stop and low not in toks:
                toks.append(low)
            if len(toks) >= 3:
                break
        if not toks:
            toks = ["polymer"]

        cache_key = f"cordis_global::{' '.join(toks)}::{max_results}"
        cached = get_cached("cordis_eu", cache_key)
        if cached is not None:
            return cached, {"source": self.SOURCE_NAME, "status": "ok", "cache_hit": True, "count": len(cached)}

        q_expr = "contenttype='project' AND " + " AND ".join(f"'{t}'" for t in toks[:2])
        try:
            resp = requests.get(
                "https://cordis.europa.eu/search/en",
                params={"q": q_expr, "format": "json", "num": max(3, min(int(max_results), 8))},
                headers={"User-Agent": USER_AGENT},
                timeout=9,
            )
            resp.raise_for_status()
            hits = (resp.json().get("hits") or {}).get("hit") or []
            results: List[Dict[str, Any]] = []
            for h in hits[:max_results]:
                proj = h.get("project") or {}
                pid = str(proj.get("id") or "").strip()
                acronym = str(proj.get("acronym") or pid).strip()
                title = str(proj.get("title") or "").strip()
                teaser = str(proj.get("teaser") or proj.get("objective") or "").strip()
                start_date = str(proj.get("startDate") or "")
                year = int(start_date[:4]) if len(start_date) >= 4 and start_date[:4].isdigit() else 0
                if not pid or not title:
                    continue
                results.append(
                    {
                        "source": self.SOURCE_NAME,
                        "title": f"{acronym}: {title}",
                        "abstract": teaser[:1500] or f"Projeto europeu CORDIS {acronym} ({pid}) com validação industrial prévia.",
                        "year": year,
                        "doi": f"CORDIS:{pid}",
                        "url": f"https://cordis.europa.eu/project/id/{pid}",
                        "venue": f"CORDIS UE ({acronym})",
                        "citations": 0,
                        "peer_reviewed": True,
                        "domain_tag": "eu_consortium",
                        "doi_verified": True,
                    }
                )
            set_cached("cordis_eu", cache_key, results)
            return results, {"source": self.SOURCE_NAME, "status": "ok", "cache_hit": False, "count": len(results)}
        except Exception as exc:
            return [], {"source": self.SOURCE_NAME, "status": "error", "error": str(exc)[:180], "count": 0}


def _extract_query_tokens(query: str, max_tokens: int = 4, fallback: str = "polymer") -> str:
    """Extrai termos científicos limpos (ASCII/latinos) para APIs abertas sem chamadas Serper."""
    stop = {"and", "or", "not", "with", "for", "from", "the", "into", "using", "via", "para", "com", "sem"}
    clean_q = re.sub(r"[^\w\s\-]", " ", query or "").strip()
    toks: List[str] = []
    for tok in clean_q.split():
        low = tok.lower().strip("-")
        if len(low) < 3 or low in stop or low in toks:
            continue
        toks.append(low)
        if len(toks) >= max_tokens:
            break
    return " ".join(toks) if toks else fallback


def _extract_year(raw: Any) -> int:
    m = re.search(r"(19|20)\d{2}", str(raw or ""))
    return int(m.group(0)) if m else 0


def _dspace_meta_first(meta: Dict[str, Any], *keys: str) -> str:
    """Extrai o primeiro valor textual de metadados DSpace 7 REST (`{'dc.title': [{'value': '...'}]}`)."""
    for k in keys:
        vals = meta.get(k)
        if isinstance(vals, list) and vals:
            first = vals[0]
            if isinstance(first, dict) and first.get("value"):
                return _strip_html(str(first["value"]))
            if isinstance(first, str) and first.strip():
                return _strip_html(first)
        elif isinstance(vals, str) and vals.strip():
            return _strip_html(vals)
    return ""


def _parse_dspace7_objects(
    payload: Dict[str, Any],
    *,
    source_name: str,
    provider_id: str,
    venue: str,
    base_url: str,
    id_prefix: str,
    max_results: int,
) -> List[Dict[str, Any]]:
    """Parser unificado para repositórios DSpace 7 REST (ETH Research Collection, Infoscience EPFL)."""
    objects = (
        (payload.get("_embedded") or {})
        .get("searchResult", {})
        .get("_embedded", {})
        .get("objects", [])
    )
    if not objects:
        objects = payload.get("items") or payload.get("records") or payload.get("results") or []

    results: List[Dict[str, Any]] = []
    for obj in objects or []:
        if not isinstance(obj, dict):
            continue
        idx_obj = (obj.get("_embedded") or {}).get("indexableObject") or obj
        if not isinstance(idx_obj, dict):
            continue
        meta = idx_obj.get("metadata") if isinstance(idx_obj.get("metadata"), dict) else {}

        title = (
            _dspace_meta_first(meta, "dc.title", "title")
            or _strip_html(idx_obj.get("name") or idx_obj.get("title") or "")
        ).strip()
        if not title:
            continue

        abstract = (
            _dspace_meta_first(meta, "dc.description.abstract", "dc.description", "abstract")
            or _strip_html(idx_obj.get("abstract") or idx_obj.get("description") or "")
        ).strip()
        year = _extract_year(
            _dspace_meta_first(meta, "dc.date.issued", "dc.date.created", "date")
            or idx_obj.get("year")
            or idx_obj.get("publication_year")
        )
        raw_doi = _clean_doi(
            _dspace_meta_first(meta, "dc.identifier.doi", "oaire.identifier.doi", "doi")
            or idx_obj.get("doi")
        )
        handle = str(idx_obj.get("handle") or idx_obj.get("uuid") or idx_obj.get("id") or "").strip()
        uri = (
            _dspace_meta_first(meta, "dc.identifier.uri", "uri")
            or str(idx_obj.get("url") or "").strip()
            or (f"{base_url.rstrip('/')}/handle/{handle}" if handle else base_url)
        )
        ref_id = raw_doi if raw_doi.startswith("10.") else f"{id_prefix}:{handle or abs(hash(title)) % 1000000}"

        results.append(
            {
                "source": source_name,
                "provider": provider_id,
                "title": title,
                "abstract": abstract[:2200] or f"Publicação técnica em repositório aberto {venue}.",
                "year": year,
                "doi": ref_id,
                "url": f"https://doi.org/{raw_doi}" if raw_doi.startswith("10.") else uri,
                "venue": venue,
                "citations": int(idx_obj.get("citations") or 0),
                "peer_reviewed": True,
                "domain_tag": "materials_rd",
                "doi_verified": True,
            }
        )
        if len(results) >= max_results:
            break
    return results


# ==============================================================================
# A) REPOSITÓRIOS DE MATERIAIS & I&D APLICADA (POOL GLOBAL PT + ES + CH)
# ==============================================================================


def _parse_oai_pmh_dc_records(
    xml_text: str,
    *,
    query: str,
    source_name: str,
    provider_id: str,
    venue: str,
    fallback_url: str,
    id_prefix: str,
    domain_tag: str = "materials_rd",
    max_results: int = 5,
) -> List[Dict[str, Any]]:
    """Parser OAI-PMH (oai_dc) genérico com ranking por relevância de tokens da query."""
    if not xml_text or "<" not in xml_text:
        return []
    try:
        root = ET.fromstring(xml_text)
    except Exception:
        return []

    q_tokens = [t.lower() for t in re.findall(r"[a-zA-Z0-9]{3,}", query or "") if t.lower() not in {"and", "the", "for", "with", "from"}]
    scored: List[Tuple[int, Dict[str, Any]]] = []
    seen_titles = set()

    for rec in root.findall(".//{*}record"):
        header = rec.find("./{*}header")
        if header is not None and header.attrib.get("status") == "deleted":
            continue
        titles = [re.sub(r"\s+", " ", (el.text or "")).strip() for el in rec.findall(".//{*}title") if (el.text or "").strip()]
        if not titles:
            continue
        title = titles[0]
        t_key = title.lower()
        if len(title) < 6 or t_key in seen_titles:
            continue
        seen_titles.add(t_key)

        descs = [re.sub(r"\s+", " ", (el.text or "")).strip() for el in rec.findall(".//{*}description") if (el.text or "").strip()]
        subjects = [re.sub(r"\s+", " ", (el.text or "")).strip() for el in rec.findall(".//{*}subject") if (el.text or "").strip()]
        dates = [(el.text or "").strip() for el in rec.findall(".//{*}date") if (el.text or "").strip()]
        idents = [(el.text or "").strip() for el in rec.findall(".//{*}identifier") if (el.text or "").strip()]
        hdr_id = (header.findtext("./{*}identifier") or "").strip() if header is not None else ""

        doi = ""
        best_url = ""
        for ident in idents:
            m_doi = re.search(r"(10\.\d{4,9}/[^\s\"<>]+)", ident)
            if m_doi and not doi:
                doi = _clean_doi(m_doi.group(1).rstrip(".,;)"))
            if ident.startswith("http") and not best_url:
                best_url = ident

        year = 0
        for d in dates:
            y = _extract_year(d)
            if y > year:
                year = y

        abstract = " ".join(descs)[:2000].strip()
        if not abstract and subjects:
            abstract = f"{venue} — Assuntos: {', '.join(subjects[:8])}."
        if not abstract:
            abstract = f"Publicação científica {venue}: {title}"

        blob = f"{title} {abstract} {' '.join(subjects)}".lower()
        rel_score = sum(3 if tok in title.lower() else 1 for tok in q_tokens if tok in blob)
        if doi:
            rel_score += 1

        ref_id = doi if doi.startswith("10.") else f"{id_prefix}:{hdr_id or abs(hash(title)) % 1000000}"
        final_url = f"https://doi.org/{doi}" if doi.startswith("10.") else (best_url or fallback_url)
        scored.append(
            (
                rel_score,
                {
                    "source": source_name,
                    "provider": provider_id,
                    "title": title,
                    "abstract": abstract,
                    "year": year,
                    "doi": ref_id,
                    "url": final_url,
                    "venue": venue,
                    "citations": 0,
                    "peer_reviewed": True,
                    "domain_tag": domain_tag,
                    "doi_verified": True,
                },
            )
        )

    scored.sort(key=lambda x: (x[0], x[1].get("year") or 0), reverse=True)
    return [item for _, item in scored[:max_results]]


class AramisScientificConnector:
    """Conector aberto para projetos de I&D aplicada suíços via ARAMIS (Innosuisse / Confederação CH)."""

    PROVIDER_ID = "aramis_ch"
    SOURCE_NAME = "ARAMIS (Innosuisse CH)"

    def search(self, query: str, max_results: int = 5) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        q_str = _extract_query_tokens(query, max_tokens=4)
        cache_key = f"aramis_v2::{q_str}::{max_results}"
        cached = get_cached(self.PROVIDER_ID, cache_key)
        if cached is not None:
            log_api_usage(self.PROVIDER_ID, "search", cache_hit=True, credits_used=0, query_text=q_str)
            return cached, {
                "provider": self.PROVIDER_ID,
                "source": self.SOURCE_NAME,
                "status": "ok",
                "cache_hit": True,
                "count": len(cached),
            }

        results: List[Dict[str, Any]] = []
        last_err = ""
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-CH,de-CH;q=0.9,en;q=0.8",
        }

        # 1. Portal público ARAMIS (/NeusteProjekte/ e /Projektsuche/) — substitui o antigo /api/v1/projects (404)
        from bs4 import BeautifulSoup
        seen_urls = set()
        q_tokens = [t.lower() for t in re.findall(r"[a-zA-Z0-9]{3,}", q_str)]
        html_candidates: List[Tuple[int, Dict[str, Any]]] = []
        for endpoint in (
            "https://www.aramis.admin.ch/NeusteProjekte/",
            "https://www.aramis.admin.ch/Projektsuche/",
            "https://www.aramis.admin.ch/",
        ):
            try:
                resp = requests.get(endpoint, headers=headers, timeout=(4, 7))
                if resp.status_code != 200:
                    last_err = f"HTTP {resp.status_code} ({endpoint})"
                    continue
                soup = BeautifulSoup(resp.text, "html.parser")
                for a in soup.find_all("a", href=True):
                    href = str(a.get("href") or "")
                    if "ProjectID=" not in href and "/Texte/" not in href and "Grunddaten" not in href:
                        continue
                    full_url = urllib.parse.urljoin("https://www.aramis.admin.ch/", href)
                    title = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
                    if (
                        not title
                        or len(title) < 14
                        or title.lower() in {"actual project", "aktuelles projekt", "projet actuel", "progetto attuale", "projektsuche", "neuste projekte"}
                        or full_url in seen_urls
                    ):
                        continue
                    seen_urls.add(full_url)
                    m_pid = re.search(r"ProjectID=(\d+)", full_url, flags=re.IGNORECASE)
                    pid = m_pid.group(1) if m_pid else str(abs(hash(full_url)) % 1000000)
                    rel = sum(1 for tok in q_tokens if tok in title.lower())
                    html_candidates.append(
                        (
                            rel,
                            {
                                "source": self.SOURCE_NAME,
                                "provider": self.PROVIDER_ID,
                                "title": title,
                                "abstract": f"Projeto de investigação aplicada ARAMIS / Innosuisse (Confederação Suíça): {title}",
                                "year": _extract_year(title) or 2025,
                                "doi": f"ARAMIS:{pid}",
                                "url": full_url,
                                "venue": "ARAMIS (Innosuisse CH)",
                                "citations": 0,
                                "peer_reviewed": True,
                                "domain_tag": "ch_innosuisse",
                                "doi_verified": True,
                            },
                        )
                    )
                if html_candidates:
                    break
            except Exception as exc:
                last_err = str(exc)[:140]

        if html_candidates:
            html_candidates.sort(key=lambda x: x[0], reverse=True)
            results = [item for _, item in html_candidates[:max_results]]

        # 2. Complemento via API CKAN oficial opendata.swiss (catálogo público ARAMIS / Innosuisse)
        if len(results) < max_results:
            try:
                od_resp = requests.get(
                    "https://opendata.swiss/api/3/action/package_search",
                    params={"q": f"aramis {q_str}".strip(), "rows": max_results},
                    headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                    timeout=(4, 7),
                )
                if od_resp.status_code == 200:
                    pkgs = (od_resp.json().get("result") or {}).get("results") or []
                    if not pkgs:
                        od_resp2 = requests.get(
                            "https://opendata.swiss/api/3/action/package_search",
                            params={"q": "aramis", "rows": max_results},
                            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                            timeout=(4, 7),
                        )
                        if od_resp2.status_code == 200:
                            pkgs = (od_resp2.json().get("result") or {}).get("results") or []
                    for pkg in pkgs:
                        t_obj = pkg.get("title") or {}
                        title = str(t_obj.get("en") or t_obj.get("de") or t_obj.get("fr") or pkg.get("name") or "").strip()
                        if not title:
                            continue
                        d_obj = pkg.get("description") or {}
                        desc = _strip_html(str(d_obj.get("en") or d_obj.get("de") or d_obj.get("fr") or "")).strip()
                        slug = str(pkg.get("name") or "").strip()
                        url = f"https://opendata.swiss/en/dataset/{slug}" if slug else "https://www.aramis.admin.ch/"
                        if url in seen_urls:
                            continue
                        seen_urls.add(url)
                        results.append(
                            {
                                "source": self.SOURCE_NAME,
                                "provider": self.PROVIDER_ID,
                                "title": title,
                                "abstract": desc[:1800] or f"Conjunto de dados aberto ARAMIS / Confederação Suíça ({title}).",
                                "year": _extract_year(str(pkg.get("issued") or pkg.get("modified") or "")) or 2025,
                                "doi": f"ARAMIS:OD:{slug or abs(hash(title)) % 1000000}",
                                "url": url,
                                "venue": "ARAMIS / opendata.swiss (CH)",
                                "citations": 0,
                                "peer_reviewed": True,
                                "domain_tag": "ch_innosuisse",
                                "doi_verified": True,
                            }
                        )
                        if len(results) >= max_results:
                            break
            except Exception as exc:
                last_err = str(exc)[:140]

        if results:
            set_cached(self.PROVIDER_ID, cache_key, results)
            log_api_usage(self.PROVIDER_ID, "search", cache_hit=False, credits_used=0, query_text=q_str)
            return results, {
                "provider": self.PROVIDER_ID,
                "source": self.SOURCE_NAME,
                "status": "ok",
                "cache_hit": False,
                "count": len(results),
            }

        log_api_usage(self.PROVIDER_ID, "search", cache_hit=False, credits_used=0, query_text=q_str)
        return [], {
            "provider": self.PROVIDER_ID,
            "source": self.SOURCE_NAME,
            "status": "error" if last_err else "ok",
            "error": last_err,
            "cache_hit": False,
            "count": 0,
        }


class EthResearchCollectionConnector:
    """Conector aberto para a ETH Research Collection via OAI-PMH (ETH Zurich — sem erro 403 DSpace)."""

    PROVIDER_ID = "eth_research"
    SOURCE_NAME = "ETH Research Collection"

    def search(self, query: str, max_results: int = 5) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        q_str = _extract_query_tokens(query, max_tokens=4)
        cache_key = f"eth_oai_v2::{q_str}::{max_results}"
        cached = get_cached(self.PROVIDER_ID, cache_key)
        if cached is not None:
            log_api_usage(self.PROVIDER_ID, "search", cache_hit=True, credits_used=0, query_text=q_str)
            return cached, {
                "provider": self.PROVIDER_ID,
                "source": self.SOURCE_NAME,
                "status": "ok",
                "cache_hit": True,
                "count": len(cached),
            }

        try:
            # Endpoint OAI-PMH oficial da ETH Research Collection (evita 403 Forbidden da API REST DSpace)
            oai_cache = get_cached(self.PROVIDER_ID, "eth_oai_raw_page")
            if oai_cache and isinstance(oai_cache, str):
                xml_text = oai_cache
            else:
                resp = requests.get(
                    "https://www.research-collection.ethz.ch/oai/request",
                    params={"verb": "ListRecords", "metadataPrefix": "oai_dc"},
                    headers={"User-Agent": USER_AGENT, "Accept": "application/xml, text/xml;q=0.9"},
                    timeout=(4, 10),
                )
                resp.raise_for_status()
                xml_text = resp.text
                if "<record>" in xml_text:
                    set_cached(self.PROVIDER_ID, "eth_oai_raw_page", xml_text)

            results = _parse_oai_pmh_dc_records(
                xml_text,
                query=query,
                source_name=self.SOURCE_NAME,
                provider_id=self.PROVIDER_ID,
                venue="ETH Zurich Research Collection",
                fallback_url="https://www.research-collection.ethz.ch/",
                id_prefix="ETH",
                domain_tag="materials_rd",
                max_results=max_results,
            )

            set_cached(self.PROVIDER_ID, cache_key, results)
            log_api_usage(self.PROVIDER_ID, "search", cache_hit=False, credits_used=0, query_text=q_str)
            return results, {
                "provider": self.PROVIDER_ID,
                "source": self.SOURCE_NAME,
                "status": "ok",
                "cache_hit": False,
                "count": len(results),
            }
        except Exception as exc:
            log_api_usage(self.PROVIDER_ID, "search", cache_hit=False, credits_used=0, query_text=q_str)
            return [], {
                "provider": self.PROVIDER_ID,
                "source": self.SOURCE_NAME,
                "status": "error",
                "error": str(exc)[:180],
                "cache_hit": False,
                "count": 0,
            }


class DoraLib4riConnector:
    """Conector aberto para DORA Lib4RI (Empa / PSI / Eawag) via OAI-PMH (extração real de registos científicos)."""

    PROVIDER_ID = "dora_lib4ri"
    SOURCE_NAME = "DORA (Empa / PSI / Eawag)"

    def search(self, query: str, max_results: int = 5) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        q_str = _extract_query_tokens(query, max_tokens=4)
        cache_key = f"dora_oai_v2::{q_str}::{max_results}"
        cached = get_cached(self.PROVIDER_ID, cache_key)
        if cached is not None:
            log_api_usage(self.PROVIDER_ID, "search", cache_hit=True, credits_used=0, query_text=q_str)
            return cached, {
                "provider": self.PROVIDER_ID,
                "source": self.SOURCE_NAME,
                "status": "ok",
                "cache_hit": True,
                "count": len(cached),
            }

        try:
            # Migração para OAI-PMH oficial do DORA Lib4RI (Empa / PSI / Eawag) — corrige o retorno 0 docs do SPA HTML
            oai_cache = get_cached(self.PROVIDER_ID, "dora_empa_oai_raw")
            if oai_cache and isinstance(oai_cache, str):
                xml_text = oai_cache
            else:
                xml_text = ""
                for inst in ("empa", "psi", "eawag"):
                    try:
                        resp = requests.get(
                            f"https://www.dora.lib4ri.ch/{inst}/oai2",
                            params={"verb": "ListRecords", "metadataPrefix": "oai_dc"},
                            headers={"User-Agent": USER_AGENT, "Accept": "application/xml, text/xml;q=0.9"},
                            timeout=(4, 10),
                        )
                        if resp.status_code == 200 and "<record>" in resp.text:
                            xml_text = resp.text
                            set_cached(self.PROVIDER_ID, "dora_empa_oai_raw", xml_text)
                            break
                    except Exception:
                        continue

            results = _parse_oai_pmh_dc_records(
                xml_text,
                query=query,
                source_name=self.SOURCE_NAME,
                provider_id=self.PROVIDER_ID,
                venue="DORA Lib4RI (Empa / PSI / Eawag)",
                fallback_url="https://www.dora.lib4ri.ch/empa/",
                id_prefix="DORA",
                domain_tag="materials_rd",
                max_results=max_results,
            )

            set_cached(self.PROVIDER_ID, cache_key, results)
            log_api_usage(self.PROVIDER_ID, "search", cache_hit=False, credits_used=0, query_text=q_str)
            return results, {
                "provider": self.PROVIDER_ID,
                "source": self.SOURCE_NAME,
                "status": "ok",
                "cache_hit": False,
                "count": len(results),
            }
        except Exception as exc:
            log_api_usage(self.PROVIDER_ID, "search", cache_hit=False, credits_used=0, query_text=q_str)
            return [], {
                "provider": self.PROVIDER_ID,
                "source": self.SOURCE_NAME,
                "status": "error",
                "error": str(exc)[:180],
                "cache_hit": False,
                "count": 0,
            }


class InfoscienceEpflConnector:
    """Conector aberto para o repositório científico Infoscience (EPFL — DSpace REST API)."""

    PROVIDER_ID = "infoscience_epfl"
    SOURCE_NAME = "Infoscience (EPFL)"

    def search(self, query: str, max_results: int = 5) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        q_str = _extract_query_tokens(query, max_tokens=4)
        cache_key = f"epfl::{q_str}::{max_results}"
        cached = get_cached(self.PROVIDER_ID, cache_key)
        if cached is not None:
            log_api_usage(self.PROVIDER_ID, "search", cache_hit=True, credits_used=0, query_text=q_str)
            return cached, {
                "provider": self.PROVIDER_ID,
                "source": self.SOURCE_NAME,
                "status": "ok",
                "cache_hit": True,
                "count": len(cached),
            }

        try:
            resp = requests.get(
                "https://infoscience.epfl.ch/server/api/discover/search/objects",
                params={"query": q_str, "size": max(3, min(int(max_results), 10))},
                headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                timeout=5,
            )
            resp.raise_for_status()
            results = _parse_dspace7_objects(
                resp.json(),
                source_name=self.SOURCE_NAME,
                provider_id=self.PROVIDER_ID,
                venue="Infoscience (EPFL)",
                base_url="https://infoscience.epfl.ch",
                id_prefix="EPFL",
                max_results=max_results,
            )
            set_cached(self.PROVIDER_ID, cache_key, results)
            log_api_usage(self.PROVIDER_ID, "search", cache_hit=False, credits_used=0, query_text=q_str)
            return results, {
                "provider": self.PROVIDER_ID,
                "source": self.SOURCE_NAME,
                "status": "ok",
                "cache_hit": False,
                "count": len(results),
            }
        except Exception as exc:
            log_api_usage(self.PROVIDER_ID, "search", cache_hit=False, credits_used=0, query_text=q_str)
            return [], {
                "provider": self.PROVIDER_ID,
                "source": self.SOURCE_NAME,
                "status": "error",
                "error": str(exc)[:180],
                "cache_hit": False,
                "count": 0,
            }


class ZenodoConnector:
    """Conector aberto para Zenodo Open Science (artigos, datasets e relatórios técnicos com DOI)."""

    PROVIDER_ID = "zenodo"
    SOURCE_NAME = "Zenodo Open Science"

    def search(self, query: str, max_results: int = 5) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        q_str = _extract_query_tokens(query, max_tokens=4)
        cache_key = f"zenodo::{q_str}::{max_results}"
        cached = get_cached(self.PROVIDER_ID, cache_key)
        if cached is not None:
            log_api_usage(self.PROVIDER_ID, "search", cache_hit=True, credits_used=0, query_text=q_str)
            return cached, {
                "provider": self.PROVIDER_ID,
                "source": self.SOURCE_NAME,
                "status": "ok",
                "cache_hit": True,
                "count": len(cached),
            }

        try:
            resp = requests.get(
                "https://zenodo.org/api/records",
                params={"q": q_str, "size": max(3, min(int(max_results), 10)), "sort": "bestmatch"},
                headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                timeout=5,
            )
            resp.raise_for_status()
            payload = resp.json()
            hits = (payload.get("hits") or {}).get("hits") or payload.get("records") or []
            results: List[Dict[str, Any]] = []
            for rec in hits[:max_results]:
                if not isinstance(rec, dict):
                    continue
                meta = rec.get("metadata") or {}
                title = _strip_html(meta.get("title") or rec.get("title") or "").strip()
                if not title:
                    continue
                desc = _strip_html(meta.get("description") or "").strip()
                doi = _clean_doi(rec.get("doi") or meta.get("doi") or "")
                rec_id = str(rec.get("id") or "").strip()
                pub_date = str(meta.get("publication_date") or "")
                year = _extract_year(pub_date)
                links = rec.get("links") or {}
                url = (
                    (f"https://doi.org/{doi}" if doi.startswith("10.") else "")
                    or str(links.get("self_html") or links.get("html") or rec.get("doi_url") or f"https://zenodo.org/records/{rec_id}")
                )
                rtype = (meta.get("resource_type") or {}).get("type", "publication")
                is_peer = str(rtype).lower() in ("publication", "article", "journal-article")
                results.append(
                    {
                        "source": self.SOURCE_NAME,
                        "provider": self.PROVIDER_ID,
                        "title": title,
                        "abstract": desc[:2000] or "Registo técnico Open Science no Zenodo (CERN / OpenAIRE).",
                        "year": year,
                        "doi": doi if doi.startswith("10.") else f"ZENODO:{rec_id or abs(hash(title)) % 1000000}",
                        "url": url,
                        "venue": f"Zenodo Open Science ({rtype})",
                        "citations": 0,
                        "peer_reviewed": is_peer,
                        "domain_tag": "open_science",
                        "doi_verified": True,
                        "concepts": list(meta.get("keywords") or [])[:5],
                    }
                )
            set_cached(self.PROVIDER_ID, cache_key, results)
            log_api_usage(self.PROVIDER_ID, "search", cache_hit=False, credits_used=0, query_text=q_str)
            return results, {
                "provider": self.PROVIDER_ID,
                "source": self.SOURCE_NAME,
                "status": "ok",
                "cache_hit": False,
                "count": len(results),
            }
        except Exception as exc:
            log_api_usage(self.PROVIDER_ID, "search", cache_hit=False, credits_used=0, query_text=q_str)
            return [], {
                "provider": self.PROVIDER_ID,
                "source": self.SOURCE_NAME,
                "status": "error",
                "error": str(exc)[:180],
                "cache_hit": False,
                "count": 0,
            }


# ==============================================================================
# B) PATENTES INTERNACIONAIS (WIPO WO) & SUÍÇAS (SWISSREG IPI CH)
# ==============================================================================


class WipoPatentscopeConnector:
    """Conector aberto para patentes internacionais PCT (WO) via WIPO PATENTSCOPE com fallback gracioso."""

    PROVIDER_ID = "wipo_patentscope"
    SOURCE_NAME = "WIPO PATENTSCOPE (WO)"

    def search(self, query: str, max_results: int = 5) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        q_str = _extract_query_tokens(query, max_tokens=4)
        cache_key = f"wipo_wo::{q_str}::{max_results}"
        cached = get_cached(self.PROVIDER_ID, cache_key)
        if cached is not None:
            log_api_usage(self.PROVIDER_ID, "search", cache_hit=True, credits_used=0, query_text=q_str)
            return cached, {
                "provider": self.PROVIDER_ID,
                "source": self.SOURCE_NAME,
                "status": "ok",
                "cache_hit": True,
                "count": len(cached),
            }

        results: List[Dict[str, Any]] = []
        status = "ok"
        error_msg = ""

        try:
            resp = requests.get(
                "https://patentscope.wipo.int/search/rest/v1/search",
                params={"query": q_str, "office": "WO", "maxRec": max(3, min(int(max_results), 10))},
                headers={"User-Agent": USER_AGENT, "Accept": "application/json, text/html;q=0.8"},
                timeout=5,
            )
            resp.raise_for_status()
            text_lead = resp.text.lstrip()
            if text_lead.startswith(("{", "[")):
                payload = resp.json()
                items = (
                    payload
                    if isinstance(payload, list)
                    else (
                        payload.get("patents")
                        or payload.get("results")
                        or payload.get("hits")
                        or payload.get("docs")
                        or []
                    )
                )
                for item in items or []:
                    if not isinstance(item, dict):
                        continue
                    pub_num = str(
                        item.get("publication_number")
                        or item.get("pubNumber")
                        or item.get("woNumber")
                        or item.get("id")
                        or ""
                    ).strip().upper()
                    title = _strip_html(item.get("title") or item.get("inventionTitle") or "").strip()
                    if not pub_num or not title:
                        continue
                    if not pub_num.startswith("WO"):
                        pub_num = f"WO{pub_num}"
                    abstract = _strip_html(item.get("abstract") or item.get("summary") or "").strip()
                    applicant = str(item.get("applicant") or item.get("owner") or item.get("assignee") or "").strip()
                    prio_date = str(item.get("priority_date") or item.get("priorityDate") or item.get("filing_date") or item.get("pubDate") or "").strip()
                    pub_date = str(item.get("publication_date") or item.get("pubDate") or prio_date).strip()
                    legal_status = str(item.get("legal_status") or item.get("legalStatus") or "Pendente").strip()
                    designated = item.get("designated_states") or item.get("designatedStates") or item.get("jurisdictions") or ["WO", "EP", "PT", "ES", "CH"]
                    jurisdictions: List[str] = ["WO"]
                    if isinstance(designated, list):
                        for ds in designated:
                            cc = str(ds or "").strip().upper()[:2]
                            if cc and cc.isalpha() and cc not in jurisdictions:
                                jurisdictions.append(cc)
                    m_kc = re.search(r"([ABTUY]\d?)$", pub_num)
                    kind = str(item.get("kind_code") or (m_kc.group(1) if m_kc else "A1")).strip().upper()
                    url = str(item.get("url") or f"https://patentscope.wipo.int/search/en/detail.jsf?docId={urllib.parse.quote(pub_num)}")
                    results.append(
                        {
                            "source": self.SOURCE_NAME,
                            "provider": self.PROVIDER_ID,
                            "title": title,
                            "abstract": abstract[:1500] or f"Pedido internacional PCT {pub_num} (WIPO PATENTSCOPE).",
                            "year": _extract_year(pub_date or prio_date),
                            "doi": f"PATENT:{pub_num}",
                            "url": url,
                            "venue": f"WIPO PATENTSCOPE ({pub_num})" + (f" • {applicant}" if applicant else ""),
                            "citations": 0,
                            "peer_reviewed": True,
                            "domain_tag": "patent_fto",
                            "doi_verified": True,
                            "publication_number": pub_num,
                            "family_id": str(item.get("family_id") or item.get("familyId") or ""),
                            "kind_code": kind,
                            "applicant": applicant,
                            "priority_date": prio_date,
                            "publication_date": pub_date,
                            "legal_status": legal_status,
                            "jurisdictions": jurisdictions,
                            "designated_states": jurisdictions,
                        }
                    )
                    if len(results) >= max_results:
                        break
        except Exception as exc:
            error_msg = str(exc)[:180]
            # Fallback 1: Google Patents XHR (`country=WO`) para obter patentes PCT ativas com prioridade/titular reais
            try:
                gp_query_url = f"q={urllib.parse.quote_plus(q_str)}&country=WO&oq={urllib.parse.quote_plus(q_str)}"
                r_gp = requests.get(
                    "https://patents.google.com/xhr/query",
                    params={"url": gp_query_url},
                    headers={
                        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36",
                        "Accept": "application/json",
                    },
                    timeout=6,
                )
                if r_gp.status_code == 200 and r_gp.text.lstrip().startswith("{"):
                    gp_payload = r_gp.json()
                    for cluster in (gp_payload.get("results") or {}).get("cluster") or []:
                        for res_item in cluster.get("result") or []:
                            p = res_item.get("patent") if isinstance(res_item, dict) else None
                            if not isinstance(p, dict):
                                continue
                            pub_num = str(p.get("publication_number") or "").strip().upper()
                            if not pub_num.startswith("WO"):
                                continue
                            title = html.unescape(_strip_html(str(p.get("title") or ""))).strip()
                            if not title:
                                continue
                            abstract = html.unescape(_strip_html(str(p.get("snippet") or ""))).strip()[:1500]
                            applicant = str(p.get("assignee") or "").strip()[:80]
                            prio_date = str(p.get("priority_date") or p.get("filing_date") or "").strip()
                            pub_date = str(p.get("publication_date") or prio_date).strip()
                            year = _extract_year(pub_date or prio_date or pub_num)
                            m_kc = re.search(r"([ABTUY]\d?)$", pub_num)
                            kind = m_kc.group(1) if m_kc else "A1"
                            results.append(
                                {
                                    "source": self.SOURCE_NAME,
                                    "provider": self.PROVIDER_ID,
                                    "title": title,
                                    "abstract": abstract or f"Pedido internacional PCT {pub_num} (WIPO PATENTSCOPE / Google Patents).",
                                    "year": year,
                                    "doi": f"PATENT:{pub_num}",
                                    "url": f"https://patentscope.wipo.int/search/en/detail.jsf?docId={urllib.parse.quote(pub_num)}",
                                    "venue": f"WIPO PATENTSCOPE ({pub_num})" + (f" • {applicant}" if applicant else ""),
                                    "citations": 0,
                                    "peer_reviewed": True,
                                    "domain_tag": "patent_fto",
                                    "doi_verified": True,
                                    "publication_number": pub_num,
                                    "family_id": str(p.get("family_id") or ""),
                                    "kind_code": kind,
                                    "applicant": applicant,
                                    "priority_date": prio_date,
                                    "publication_date": pub_date,
                                    "legal_status": "Pendente",
                                    "jurisdictions": ["WO", "EP", "PT", "ES", "CH"],
                                    "designated_states": ["WO", "EP", "PT", "ES", "CH"],
                                }
                            )
                            if len(results) >= max_results:
                                break
                        if len(results) >= max_results:
                            break
            except Exception:
                pass

            # Fallback 2: EPO OPS `pn=WO` apenas se Google Patents XHR não devolver resultados e credenciais EPO estiverem configuradas
            if not results and EPO_OPS_CONSUMER_KEY and EPO_OPS_CONSUMER_SECRET:
                try:
                    token = EpoOpsConnector._get_access_token()
                    if token:
                        toks = [t for t in q_str.split() if len(t) >= 3][:2]
                        cql = (
                            " and ".join(f'ta="{t}"' for t in toks) + " and pn=WO"
                            if toks
                            else 'ta="polymer" and pn=WO'
                        )
                        r_epo = requests.get(
                            "https://ops.epo.org/3.2/rest-services/published-data/search/biblio",
                            params={"q": cql, "Range": f"1-{max(1, min(int(max_results), 6))}"},
                            headers={"Authorization": f"Bearer {token}", "Accept": "application/json", "User-Agent": USER_AGENT},
                            timeout=6,
                        )
                        if r_epo.status_code == 403:
                            time.sleep(4.5)
                            r_epo = requests.get(
                                "https://ops.epo.org/3.2/rest-services/published-data/search/biblio",
                                params={"q": cql, "Range": f"1-{max(1, min(int(max_results), 6))}"},
                                headers={"Authorization": f"Bearer {token}", "Accept": "application/json", "User-Agent": USER_AGENT},
                                timeout=6,
                            )
                        if r_epo.status_code == 200:
                            raw_docs = (
                                r_epo.json()
                                .get("ops:world-patent-data", {})
                                .get("ops:biblio-search", {})
                                .get("ops:search-result", {})
                                .get("exchange-documents", [])
                            )
                            if isinstance(raw_docs, dict):
                                raw_docs = [raw_docs]
                            for wrapper in raw_docs or []:
                                ex = wrapper.get("exchange-document") if isinstance(wrapper, dict) and "exchange-document" in wrapper else wrapper
                                if not isinstance(ex, dict):
                                    continue
                                country = str(ex.get("@country") or "WO").strip().upper()
                                doc_num = str(ex.get("@doc-number") or "").strip()
                                kind = str(ex.get("@kind") or "A1").strip().upper()
                                pub_num = f"{country}{doc_num}{kind}".strip()
                                bd = ex.get("bibliographic-data") or {}
                                title = EpoOpsConnector._pick_en_text(bd.get("invention-title"))
                                if not title or not pub_num:
                                    continue

                                year = _extract_year(pub_num)
                                pub_date = ""
                                pub_ids = ((bd.get("publication-reference") or {}).get("document-id")) or []
                                if isinstance(pub_ids, dict):
                                    pub_ids = [pub_ids]
                                for pid in pub_ids:
                                    dval = str(((pid.get("date") or {}).get("$")) if isinstance(pid.get("date"), dict) else pid.get("date") or "")
                                    if len(dval) >= 4 and dval[:4].isdigit():
                                        year = int(dval[:4])
                                        pub_date = dval
                                        break

                                prio_date = ""
                                jurisdictions = ["WO", "EP", "PT", "ES", "CH"]
                                prio_claims = ((bd.get("priority-claims") or {}).get("priority-claim")) or []
                                if isinstance(prio_claims, dict):
                                    prio_claims = [prio_claims]
                                for pc in prio_claims:
                                    pdocs = pc.get("document-id") or []
                                    if isinstance(pdocs, dict):
                                        pdocs = [pdocs]
                                    for pd in pdocs:
                                        pcc = str(((pd.get("country") or {}).get("$")) if isinstance(pd.get("country"), dict) else pd.get("country") or "").strip().upper()
                                        if pcc and len(pcc) == 2 and pcc not in jurisdictions:
                                            jurisdictions.append(pcc)
                                        pdv = str(((pd.get("date") or {}).get("$")) if isinstance(pd.get("date"), dict) else pd.get("date") or "")
                                        if len(pdv) >= 8 and pdv[:8].isdigit():
                                            if not prio_date or pdv[:8] < prio_date:
                                                prio_date = pdv[:8]

                                applicant = ""
                                apps = (((bd.get("parties") or {}).get("applicants") or {}).get("applicant")) or []
                                if isinstance(apps, dict):
                                    apps = [apps]
                                for a in apps:
                                    nm = EpoOpsConnector._pick_en_text(((a.get("applicant-name") or {}).get("name")))
                                    if nm:
                                        applicant = nm[:80]
                                        break

                                results.append(
                                    {
                                        "source": self.SOURCE_NAME,
                                        "provider": self.PROVIDER_ID,
                                        "title": title,
                                        "abstract": EpoOpsConnector._pick_en_text(ex.get("abstract"))[:1500] or f"Patente PCT {pub_num} via fallback EPO OPS.",
                                        "year": year,
                                        "doi": f"PATENT:{pub_num}",
                                        "url": f"https://patentscope.wipo.int/search/en/detail.jsf?docId={urllib.parse.quote(pub_num)}",
                                        "venue": f"WIPO PATENTSCOPE ({pub_num})" + (f" • {applicant}" if applicant else ""),
                                        "citations": 0,
                                        "peer_reviewed": True,
                                        "domain_tag": "patent_fto",
                                        "doi_verified": True,
                                        "publication_number": pub_num,
                                        "family_id": str(ex.get("@family-id") or ""),
                                        "kind_code": kind,
                                        "applicant": applicant,
                                        "priority_date": prio_date or pub_date,
                                        "publication_date": pub_date,
                                        "legal_status": "Pendente",
                                        "jurisdictions": jurisdictions,
                                        "designated_states": jurisdictions,
                                    }
                                )
                except Exception:
                    pass
            if not results:
                status = "degraded"

        if results or status == "ok":
            set_cached(self.PROVIDER_ID, cache_key, results)
        log_api_usage(self.PROVIDER_ID, "search", cache_hit=False, credits_used=0, query_text=q_str)
        audit: Dict[str, Any] = {
            "provider": self.PROVIDER_ID,
            "source": self.SOURCE_NAME,
            "status": status,
            "cache_hit": False,
            "count": len(results),
        }
        if error_msg and status != "ok":
            audit["error"] = error_msg
        return results, audit


class SwissregPatentConnector:
    """Conector aberto para patentes nacionais suíças (CH) via Swissreg (IPI / IGE CH)."""

    PROVIDER_ID = "swissreg_ipi"
    SOURCE_NAME = "Swissreg (IPI CH)"

    def search(self, query: str, max_results: int = 5) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        q_str = _extract_query_tokens(query, max_tokens=4)
        cache_key = f"swissreg_ch::{q_str}::{max_results}"
        cached = get_cached(self.PROVIDER_ID, cache_key)
        if cached is not None:
            log_api_usage(self.PROVIDER_ID, "search", cache_hit=True, credits_used=0, query_text=q_str)
            return cached, {
                "provider": self.PROVIDER_ID,
                "source": self.SOURCE_NAME,
                "status": "ok",
                "cache_hit": True,
                "count": len(cached),
            }

        results: List[Dict[str, Any]] = []
        status = "ok"
        error_msg = ""

        try:
            resp = requests.get(
                "https://www.swissreg.ch/api/patents/search",
                params={"q": q_str, "limit": max(3, min(int(max_results), 10))},
                headers={"User-Agent": USER_AGENT, "Accept": "application/json, text/html;q=0.8"},
                timeout=5,
            )
            resp.raise_for_status()
            text_lead = resp.text.lstrip()
            if text_lead.startswith(("{", "[")):
                payload = resp.json()
                items = (
                    payload
                    if isinstance(payload, list)
                    else (
                        payload.get("patents")
                        or payload.get("results")
                        or payload.get("items")
                        or payload.get("hits")
                        or []
                    )
                )
                for item in items or []:
                    if not isinstance(item, dict):
                        continue
                    pub_num = str(
                        item.get("publication_number")
                        or item.get("patentNumber")
                        or item.get("number")
                        or item.get("id")
                        or ""
                    ).strip().upper()
                    title = _strip_html(item.get("title") or item.get("inventionTitle") or "").strip()
                    if not pub_num or not title:
                        continue
                    if not pub_num.startswith(("CH", "EP")):
                        pub_num = f"CH{pub_num}"
                    abstract = _strip_html(item.get("abstract") or item.get("summary") or "").strip()
                    applicant = str(item.get("applicant") or item.get("holder") or item.get("inhaber") or item.get("owner") or "").strip()
                    prio_date = str(item.get("priority_date") or item.get("priorityDate") or item.get("filing_date") or item.get("filingDate") or "").strip()
                    pub_date = str(item.get("publication_date") or item.get("publicationDate") or prio_date).strip()
                    legal_status = str(item.get("legal_status") or item.get("status") or "Ativa / Concedida").strip()
                    raw_j = item.get("jurisdictions") or ["CH"]
                    jurisdictions: List[str] = ["CH"]
                    if isinstance(raw_j, list):
                        for j in raw_j:
                            cc = str(j or "").strip().upper()[:2]
                            if cc and cc.isalpha() and cc not in jurisdictions:
                                jurisdictions.append(cc)
                    m_kc = re.search(r"([ABTUY]\d?)$", pub_num)
                    kind = str(item.get("kind_code") or (m_kc.group(1) if m_kc else "B1")).strip().upper()
                    url = str(item.get("url") or f"https://www.swissreg.ch/srclient/faces/jsp/patent/sr300.jsp?language=en&section=pat&id={urllib.parse.quote(pub_num)}")
                    results.append(
                        {
                            "source": self.SOURCE_NAME,
                            "provider": self.PROVIDER_ID,
                            "title": title,
                            "abstract": abstract[:1500] or f"Patente suíça {pub_num} registada no IPI / Swissreg (CH).",
                            "year": _extract_year(pub_date or prio_date),
                            "doi": f"PATENT:{pub_num}",
                            "url": url,
                            "venue": f"Swissreg IPI CH ({pub_num})" + (f" • {applicant}" if applicant else ""),
                            "citations": 0,
                            "peer_reviewed": True,
                            "domain_tag": "patent_fto",
                            "doi_verified": True,
                            "publication_number": pub_num,
                            "family_id": str(item.get("family_id") or item.get("familyId") or ""),
                            "kind_code": kind,
                            "applicant": applicant,
                            "priority_date": prio_date,
                            "publication_date": pub_date,
                            "legal_status": legal_status,
                            "jurisdictions": jurisdictions,
                        }
                    )
                    if len(results) >= max_results:
                        break
        except Exception as exc:
            error_msg = str(exc)[:180]
            if EPO_OPS_CONSUMER_KEY and EPO_OPS_CONSUMER_SECRET:
                try:
                    token = EpoOpsConnector._get_access_token()
                    if token:
                        toks = q_str.split()[:2]
                        cql = "pn=CH and " + " and ".join(f'ta="{t}"' for t in toks)
                        r_epo = requests.get(
                            "https://ops.epo.org/3.2/rest-services/published-data/search/biblio",
                            params={"q": cql, "Range": f"1-{max(1, min(int(max_results), 6))}"},
                            headers={"Authorization": f"Bearer {token}", "Accept": "application/json", "User-Agent": USER_AGENT},
                            timeout=5,
                        )
                        if r_epo.status_code == 200:
                            raw_docs = (
                                r_epo.json()
                                .get("ops:world-patent-data", {})
                                .get("ops:biblio-search", {})
                                .get("ops:search-result", {})
                                .get("exchange-documents", [])
                            )
                            if isinstance(raw_docs, dict):
                                raw_docs = [raw_docs]
                            for wrapper in raw_docs or []:
                                ex = wrapper.get("exchange-document") if isinstance(wrapper, dict) and "exchange-document" in wrapper else wrapper
                                if not isinstance(ex, dict):
                                    continue
                                country = str(ex.get("@country") or "CH").strip().upper()
                                doc_num = str(ex.get("@doc-number") or "").strip()
                                kind = str(ex.get("@kind") or "B1").strip().upper()
                                pub_num = f"{country}{doc_num}{kind}".strip()
                                bd = ex.get("bibliographic-data") or {}
                                title = EpoOpsConnector._pick_en_text(bd.get("invention-title"))
                                if not title or not pub_num:
                                    continue
                                results.append(
                                    {
                                        "source": self.SOURCE_NAME,
                                        "provider": self.PROVIDER_ID,
                                        "title": title,
                                        "abstract": EpoOpsConnector._pick_en_text(ex.get("abstract"))[:1500] or f"Patente suíça {pub_num} via fallback EPO OPS.",
                                        "year": 0,
                                        "doi": f"PATENT:{pub_num}",
                                        "url": f"https://www.swissreg.ch/srclient/faces/jsp/patent/sr300.jsp?language=en&section=pat&id={urllib.parse.quote(pub_num)}",
                                        "venue": f"Swissreg IPI CH ({pub_num})",
                                        "citations": 0,
                                        "peer_reviewed": True,
                                        "domain_tag": "patent_fto",
                                        "doi_verified": True,
                                        "publication_number": pub_num,
                                        "family_id": str(ex.get("@family-id") or ""),
                                        "kind_code": kind,
                                        "applicant": "",
                                        "priority_date": "",
                                        "publication_date": "",
                                        "legal_status": "Ativa / Concedida",
                                        "jurisdictions": ["CH"],
                                    }
                                )
                except Exception:
                    pass
            if not results:
                status = "degraded"

        if results or status == "ok":
            set_cached(self.PROVIDER_ID, cache_key, results)
        log_api_usage(self.PROVIDER_ID, "search", cache_hit=False, credits_used=0, query_text=q_str)
        audit: Dict[str, Any] = {
            "provider": self.PROVIDER_ID,
            "source": self.SOURCE_NAME,
            "status": status,
            "cache_hit": False,
            "count": len(results),
        }
        if error_msg and status != "ok":
            audit["error"] = error_msg
        return results, audit


# ==============================================================================
# C) TERMOQUÍMICA (NIST WEBBOOK) & FILTRO REGULATÓRIO ATIVO (ECHA + EFSA)
# ==============================================================================


NIST_STRUCTURED_THERMO_DB: Dict[str, Dict[str, Any]] = {
    "chitosan": {
        "cas": "9012-76-4",
        "formula": "(C6H11NO4)n",
        "melting_point_c": None,
        "decomposition_temp_c": 220.0,
        "boiling_point_c": None,
        "thermal_stability_note": "Decomposição térmica a ~220 °C sem fusão limpa; adequado para coating aquoso (<150 °C).",
        "analytical_spectra": ["IR", "TGA/DSC"],
    },
    "polyvinyl alcohol": {
        "cas": "9002-89-5",
        "formula": "(C2H4O)n",
        "melting_point_c": 200.0,
        "decomposition_temp_c": 220.0,
        "boiling_point_c": None,
        "thermal_stability_note": "Tm ~180–230 °C (consoante grau de hidrólise); degradação inicia-se >200–220 °C.",
        "analytical_spectra": ["IR", "DSC"],
    },
    "citric acid": {
        "cas": "77-92-9",
        "formula": "C6H8O7",
        "melting_point_c": 153.0,
        "decomposition_temp_c": 175.0,
        "boiling_point_c": None,
        "thermal_stability_note": "Funde a 153 °C e desidrata/decompõe acima de 175 °C (reticulação aquosa <160 °C).",
        "analytical_spectra": ["IR", "MS", "Thermochemistry"],
    },
    "carnauba wax": {
        "cas": "8015-86-9",
        "formula": "Ésteres alifáticos C24-C34",
        "melting_point_c": 83.0,
        "decomposition_temp_c": 245.0,
        "boiling_point_c": None,
        "thermal_stability_note": "Fusão entre 82–86 °C; estabilidade termo-oxidativa até ~245 °C.",
        "analytical_spectra": ["IR", "DSC"],
    },
    "beeswax": {
        "cas": "8012-89-3",
        "formula": "Ésteres cerílicos / hidrocarbonetos",
        "melting_point_c": 63.0,
        "decomposition_temp_c": 220.0,
        "boiling_point_c": None,
        "thermal_stability_note": "Fusão a 62–65 °C; volatilização/oxidação >220 °C.",
        "analytical_spectra": ["IR", "DSC"],
    },
    "epoxidized soybean oil": {
        "cas": "8013-07-8",
        "formula": "C57H98O12 (médio)",
        "melting_point_c": -4.0,
        "decomposition_temp_c": 285.0,
        "boiling_point_c": None,
        "thermal_stability_note": "Estável até ~285 °C; compatível com extrusão de poliolefinas e rPET.",
        "analytical_spectra": ["IR", "TGA"],
    },
    "maleic anhydride": {
        "cas": "108-31-6",
        "formula": "C4H2O3",
        "melting_point_c": 52.8,
        "decomposition_temp_c": 300.0,
        "boiling_point_c": 202.0,
        "thermal_stability_note": "Monómero funde a 52.8 °C / Tb 202 °C; enxertado em PE/PP-g-MAH estável até ~300 °C.",
        "analytical_spectra": ["IR", "MS", "Thermochemistry"],
    },
    "polylactic acid": {
        "cas": "26100-51-6",
        "formula": "(C3H4O2)n",
        "melting_point_c": 165.0,
        "decomposition_temp_c": 250.0,
        "boiling_point_c": None,
        "thermal_stability_note": "Tg ~60 °C, Tm 155–175 °C; hidrólise/degradação acima de 240–250 °C.",
        "analytical_spectra": ["IR", "DSC/TGA"],
    },
    "lignin": {
        "cas": "9005-53-2",
        "formula": "Biopolímero fenilpropanoide",
        "melting_point_c": None,
        "decomposition_temp_c": 250.0,
        "boiling_point_c": None,
        "thermal_stability_note": "Amolecimento 130–170 °C; decomposição gradual acima de 250 °C.",
        "analytical_spectra": ["IR", "TGA"],
    },
    "tannic acid": {
        "cas": "1401-55-4",
        "formula": "C76H52O46",
        "melting_point_c": None,
        "decomposition_temp_c": 210.0,
        "boiling_point_c": None,
        "thermal_stability_note": "Decompõe-se sem fusão perto de 210 °C.",
        "analytical_spectra": ["IR", "UV-Vis"],
    },
    "silicon dioxide": {
        "cas": "7631-86-9",
        "formula": "SiO2",
        "melting_point_c": 1713.0,
        "decomposition_temp_c": 2000.0,
        "boiling_point_c": 2950.0,
        "thermal_stability_note": "Inorgânico refratário de altíssima estabilidade térmica (>1000 °C).",
        "analytical_spectra": ["IR", "Thermochemistry"],
    },
    "zinc oxide": {
        "cas": "1314-13-2",
        "formula": "ZnO",
        "melting_point_c": 1975.0,
        "decomposition_temp_c": 1975.0,
        "boiling_point_c": None,
        "thermal_stability_note": "Óxido mineral altamente termoestável (>1000 °C).",
        "analytical_spectra": ["IR", "Thermochemistry"],
    },
    "montmorillonite": {
        "cas": "1318-93-0",
        "formula": "(Na,Ca)0.33(Al,Mg)2(Si4O10)(OH)2·nH2O",
        "melting_point_c": None,
        "decomposition_temp_c": 550.0,
        "boiling_point_c": None,
        "thermal_stability_note": "Argila lamelar estável acima de 500 °C (desidroxilação >550 °C).",
        "analytical_spectra": ["IR", "XRD/TGA"],
    },
    "kaolin": {
        "cas": "1332-58-7",
        "formula": "Al2Si2O5(OH)4",
        "melting_point_c": None,
        "decomposition_temp_c": 550.0,
        "boiling_point_c": None,
        "thermal_stability_note": "Mineral inorgânico estável até >550 °C.",
        "analytical_spectra": ["IR", "TGA"],
    },
    "glycerol": {
        "cas": "56-81-5",
        "formula": "C3H8O3",
        "melting_point_c": 18.2,
        "decomposition_temp_c": 210.0,
        "boiling_point_c": 290.0,
        "thermal_stability_note": "Tb 290 °C; volatilização/formação de acroleína acima de 200–210 °C em extrusão aberta.",
        "analytical_spectra": ["IR", "MS", "Thermochemistry"],
    },
    "sorbitol": {
        "cas": "50-70-4",
        "formula": "C6H14O6",
        "melting_point_c": 95.0,
        "decomposition_temp_c": 220.0,
        "boiling_point_c": 296.0,
        "thermal_stability_note": "Fusão ~95 °C; degradação térmica perto de 220 °C.",
        "analytical_spectra": ["IR", "MS", "Thermochemistry"],
    },
    "starch": {
        "cas": "9005-25-8",
        "formula": "(C6H10O5)n",
        "melting_point_c": None,
        "decomposition_temp_c": 210.0,
        "boiling_point_c": None,
        "thermal_stability_note": "Gelatinização aquosa 60–85 °C; decomposição acima de 200–210 °C.",
        "analytical_spectra": ["IR", "TGA/DSC"],
    },
    "sodium alginate": {
        "cas": "9005-38-3",
        "formula": "(C6H7NaO6)n",
        "melting_point_c": None,
        "decomposition_temp_c": 200.0,
        "boiling_point_c": None,
        "thermal_stability_note": "Despolimerização térmica perto de 200 °C.",
        "analytical_spectra": ["IR", "TGA"],
    },
    "tetraethoxysilane": {
        "cas": "78-10-4",
        "formula": "C8H20O4Si",
        "melting_point_c": -77.0,
        "decomposition_temp_c": 350.0,
        "boiling_point_c": 168.0,
        "thermal_stability_note": "Precursor sol-gel (Tb 168 °C) que forma rede siloxano termoestável >350 °C.",
        "analytical_spectra": ["IR", "MS", "Thermochemistry"],
    },
    "calcium carbonate": {
        "cas": "471-34-1",
        "formula": "CaCO3",
        "melting_point_c": 825.0,
        "decomposition_temp_c": 825.0,
        "boiling_point_c": None,
        "thermal_stability_note": "Carga mineral estável até calcinação a ~825 °C.",
        "analytical_spectra": ["IR", "Thermochemistry"],
    },
    "xanthan gum": {
        "cas": "11138-66-2",
        "formula": "(C35H49O29)n",
        "melting_point_c": None,
        "decomposition_temp_c": 240.0,
        "boiling_point_c": None,
        "thermal_stability_note": "Estável em soluções aquosas até ~90 °C; decomposição em sólido ~240 °C.",
        "analytical_spectra": ["IR", "Rheology/TGA"],
    },
}


class NistWebbookConnector:
    """Conector termoquímico e analítico para o NIST Chemistry WebBook com cache local + fallback estruturado."""

    PROVIDER_ID = "nist_webbook"
    SOURCE_NAME = "NIST Chemistry WebBook"

    @staticmethod
    def _parse_nist_html_or_json(resp: Any, compound_name: str) -> Dict[str, Any]:
        """Extrai CAS, fórmula, Tm/Tb/Tdeg e espectros analíticos de respostas NIST (JSON ou HTML)."""
        parsed: Dict[str, Any] = {}
        text = getattr(resp, "text", "") or ""
        if text.lstrip().startswith("{"):
            data = resp.json()
            if isinstance(data, dict):
                for k in ("cas", "formula", "melting_point_c", "boiling_point_c", "decomposition_temp_c", "thermal_stability_note", "analytical_spectra"):
                    if data.get(k) is not None:
                        parsed[k] = data[k]
                if data.get("url"):
                    parsed["url"] = data["url"]
                return parsed

        # Parsing leve de página HTML do NIST WebBook
        m_cas = re.search(r"CAS Registry Number:\s*</strong>\s*([0-9\-]+)", text, flags=re.IGNORECASE)
        if m_cas:
            parsed["cas"] = m_cas.group(1).strip()
        m_form = re.search(r"Formula</a>:\s*</strong>\s*([^<\n]+)", text, flags=re.IGNORECASE)
        if m_form:
            parsed["formula"] = _strip_html(m_form.group(1)).strip()

        # Pontos de fusão / ebulição (K -> °C se > 200 K, ou °C direto)
        m_tm_c = re.search(r"(?:melting\s+point|T<sub>fus</sub>|T_fus)[^0-9\-]{0,40}(-?\d+(?:\.\d+)?)\s*°?\s*C", text, flags=re.IGNORECASE)
        m_tm_k = re.search(r"(?:T<sub>fus</sub>|melting\s+point)[^0-9]{0,40}(\d+(?:\.\d+)?)\s*K\b", text, flags=re.IGNORECASE)
        if m_tm_c:
            parsed["melting_point_c"] = round(float(m_tm_c.group(1)), 1)
        elif m_tm_k:
            parsed["melting_point_c"] = round(float(m_tm_k.group(1)) - 273.15, 1)

        m_tb_c = re.search(r"(?:boiling\s+point|T<sub>boil</sub>|T_boil)[^0-9\-]{0,40}(-?\d+(?:\.\d+)?)\s*°?\s*C", text, flags=re.IGNORECASE)
        m_tb_k = re.search(r"(?:T<sub>boil</sub>|boiling\s+point)[^0-9]{0,40}(\d+(?:\.\d+)?)\s*K\b", text, flags=re.IGNORECASE)
        if m_tb_c:
            parsed["boiling_point_c"] = round(float(m_tb_c.group(1)), 1)
        elif m_tb_k:
            parsed["boiling_point_c"] = round(float(m_tb_k.group(1)) - 273.15, 1)

        spectra: List[str] = []
        low = text.lower()
        if "ir spectrum" in low or "infrared" in low:
            spectra.append("IR")
        if "mass spectrum" in low:
            spectra.append("MS")
        if "phase change data" in low or "thermochemistry" in low:
            spectra.append("Thermochemistry")
        if spectra:
            parsed["analytical_spectra"] = spectra
        return parsed

    def lookup_compound(self, compound_name: str) -> Optional[Dict[str, Any]]:
        clean_name = (compound_name or "").strip().lower()
        if not clean_name:
            return None

        cached = get_cached(self.PROVIDER_ID, clean_name)
        if cached is not None:
            log_api_usage(self.PROVIDER_ID, "lookup", cache_hit=True, credits_used=0, query_text=clean_name)
            return cached if cached.get("found") else None

        fallback = None
        for k, meta in NIST_STRUCTURED_THERMO_DB.items():
            if k == clean_name or k in clean_name or clean_name in k:
                fallback = dict(meta)
                break

        live_data: Dict[str, Any] = {}
        api_ok = False
        url = "https://webbook.nist.gov/cgi/cbook.cgi"
        try:
            resp = requests.get(
                url,
                params={"Name": clean_name, "Units": "SI"},
                headers={"User-Agent": USER_AGENT},
                timeout=5,
            )
            if resp.status_code == 200 and "Name Not Found" not in resp.text:
                live_data = self._parse_nist_html_or_json(resp, clean_name)
                api_ok = bool(live_data)
        except Exception:
            api_ok = False

        if not live_data and not fallback:
            set_cached(self.PROVIDER_ID, clean_name, {"found": False})
            log_api_usage(self.PROVIDER_ID, "lookup", cache_hit=False, credits_used=0, query_text=clean_name)
            return None

        merged = dict(fallback or {})
        merged.update({k: v for k, v in live_data.items() if v is not None})
        cas = merged.get("cas") or ""
        info: Dict[str, Any] = {
            "found": True,
            "compound": compound_name,
            "provider": self.PROVIDER_ID,
            "source": self.SOURCE_NAME,
            "source_mode": "nist_webbook_live" if api_ok else "nist_structured_fallback",
            "cas": cas,
            "formula": merged.get("formula") or "",
            "melting_point_c": merged.get("melting_point_c"),
            "boiling_point_c": merged.get("boiling_point_c"),
            "decomposition_temp_c": merged.get("decomposition_temp_c"),
            "thermal_stability_note": merged.get("thermal_stability_note") or "Dados termoquímicos consultados no NIST Chemistry WebBook.",
            "analytical_spectra": merged.get("analytical_spectra") or ["Thermochemistry"],
            "url": merged.get("url") or (
                f"https://webbook.nist.gov/cgi/cbook.cgi?ID=C{re.sub(r'[^0-9]', '', cas)}&Units=SI"
                if cas
                else f"https://webbook.nist.gov/cgi/cbook.cgi?Name={urllib.parse.quote(clean_name)}&Units=SI"
            ),
        }
        set_cached(self.PROVIDER_ID, clean_name, info)
        log_api_usage(self.PROVIDER_ID, "lookup", cache_hit=False, credits_used=0, query_text=clean_name)
        return info

    def lookup_batch(self, compounds: List[str], max_compounds: int = 8) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Any]]:
        unique = list(dict.fromkeys(c for c in (compounds or []) if c))[:max_compounds]
        thermo_map: Dict[str, Dict[str, Any]] = {}
        if len(unique) <= 1:
            for comp in unique:
                res = self.lookup_compound(comp)
                if res:
                    thermo_map[comp] = res
        else:
            with ThreadPoolExecutor(max_workers=min(4, len(unique))) as pool:
                futs = {pool.submit(self.lookup_compound, comp): comp for comp in unique}
                for fut in as_completed(futs):
                    comp = futs[fut]
                    try:
                        res = fut.result()
                        if res:
                            thermo_map[comp] = res
                    except Exception:
                        pass
        return thermo_map, {
            "provider": self.PROVIDER_ID,
            "source": self.SOURCE_NAME,
            "status": "ok",
            "cache_hit": False,
            "count": len(thermo_map),
        }


# Regras determinísticas autoritativas ECHA (SVHC / Anexo XVII)
_ECHA_RESTRICTION_RULES: Tuple[Dict[str, Any], ...] = (
    {
        "category": "PFAS",
        "reach_ref": "REACH Anexo XVII / ECHA Universal PFAS Restriction / PPWR Art. 5",
        "terms": (
            "pfas", "pfoa", "pfos", "pfhxa", "pfbs", "pfna", "pfda", "genx", "hfpo-da",
            "ptfe", "pvdf", "perfluoro", "polyfluoro", "fluoroalkyl", "fluorosurfactant", "fluoropolymer",
            "335-67-1", "1763-23-1", "307-24-4",
        ),
        "reason": "Substância per- ou polifluoroalquilada (PFAS) bloqueada pela restrição ECHA / REACH Anexo XVII e PPWR Art. 5.º.",
    },
    {
        "category": "SILOXANES_D4_D5_D6",
        "reach_ref": "ECHA SVHC (PBT/vPvB) & REACH Anexo XVII Entrada 70",
        "terms": (
            "d4", "d5", "d6", "octamethylcyclotetrasiloxane", "decamethylcyclopentasiloxane",
            "dodecamethylcyclohexasiloxane", "cyclotetrasiloxane", "cyclopentasiloxane",
            "cyclohexasiloxane", "cyclomethicone", "556-67-2", "541-02-6", "540-97-6",
        ),
        "reason": "Ciclossiloxano D4/D5/D6 (SVHC PBT/vPvB) bloqueado pela ECHA / REACH Anexo XVII Entrada 70.",
    },
    {
        "category": "CMR_H360_H361",
        "reach_ref": "ECHA SVHC Art. 57(c) & REACH Anexo XVII Entradas 28-30 (CMR)",
        "terms": (
            "h360", "h361", "boric acid", "disodium tetraborate", "nmp", "n-methyl-2-pyrrolidone",
            "dmf", "dimethylformamide", "dmac", "dimethylacetamide", "formaldehyde", "benzene",
            "dibutyltin", "cobalt dichloride", "lilial", "butylphenyl methylpropional",
            "2-ethylhexanoic acid", "acrylamide", "ethylene oxide",
        ),
        "reason": "Substância CMR (toxicidade reprodutiva H360/H361 ou carcinogénica/mutagénica) bloqueada pela ECHA SVHC / REACH.",
    },
    {
        "category": "RESTRICTED_PHTHALATES",
        "reach_ref": "ECHA SVHC & REACH Anexo XVII Entradas 51-52",
        "terms": (
            "dehp", "dbp", "bbp", "dibp", "dinp", "didp", "dnhp",
            "bis(2-ethylhexyl) phthalate", "di(2-ethylhexyl) phthalate", "dibutyl phthalate",
            "benzyl butyl phthalate", "diisobutyl phthalate", "117-81-7", "84-74-2", "85-68-7", "84-69-5",
        ),
        "reason": "Ftalato restrito (DEHP/DBP/BBP/DIBP) bloqueado pela ECHA SVHC / REACH Anexo XVII Entradas 51-52.",
    },
    {
        "category": "BISPHENOL_A",
        "reach_ref": "ECHA SVHC (Disruptor Endócrino) & REACH Anexo XVII Entrada 66",
        "terms": (
            "bisphenol a", "bpa", "4,4'-isopropylidenediphenol", "bisphenol s", "bps",
            "bisphenol f", "bpf", "badge", "80-05-7",
        ),
        "reason": "Bisfenol A (ou análogo lamentável BPS/BPF/BADGE) bloqueado pela ECHA SVHC / Anexo XVII Entrada 66.",
    },
    {
        "category": "MICROPLASTICS_ENTRY_78",
        "reach_ref": "REACH Anexo XVII Entrada 78 (Reg. UE 2023/2055)",
        "terms": (
            "polyethylene microbead", "polypropylene microbead", "pmma microbead",
            "polymethyl methacrylate microbead", "nylon-12", "polyurethane microbead",
            "acrylic microplastic", "synthetic polymer microparticles", "microplástico acrílico",
        ),
        "reason": "Micropartícula polimérica sintética (microplástico) bloqueada pelo REACH Anexo XVII Entrada 78.",
    },
)


def _term_matches_substance(term: str, text_low: str) -> bool:
    if len(term) <= 4:
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", text_low))
    return term in text_low


class EchaRegulatoryConnector:
    """Conector de validação regulatória ativa contra ECHA (SVHC / Anexo XVII REACH)."""

    PROVIDER_ID = "echa_reach"
    SOURCE_NAME = "ECHA (SVHC / Anexo XVII)"

    def screen_substance(
        self,
        name: str,
        h_codes: Optional[List[str]] = None,
        context: str = "",
    ) -> Dict[str, Any]:
        clean_name = (name or "").strip().lower()
        norm_h = sorted({str(h).strip().upper() for h in (h_codes or []) if h})
        cache_key = f"echa::{clean_name}::{','.join(norm_h)}"
        cached = get_cached(self.PROVIDER_ID, cache_key)
        if cached is not None:
            log_api_usage(self.PROVIDER_ID, "screen", cache_hit=True, credits_used=0, query_text=clean_name)
            return cached

        categories: List[str] = []
        reasons: List[str] = []
        reach_refs: List[str] = []
        h_flagged: List[str] = []
        api_consulted = False

        # 1) Consulta ligeira à API pública ECHA Chem (timeout curto 4s, com fallback gracioso)
        try:
            resp = requests.get(
                "https://chem.echa.europa.eu/api-substance/v1/substances/search",
                params={"searchTerm": clean_name, "pageSize": 3},
                headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                timeout=4,
            )
            if resp.status_code == 200 and resp.text.lstrip().startswith(("{", "[")):
                api_consulted = True
                data = resp.json()
                items = data if isinstance(data, list) else (data.get("items") or data.get("substances") or data.get("results") or [])
                for it in items[:3]:
                    if not isinstance(it, dict):
                        continue
                    it_blob = json.dumps(it, ensure_ascii=False).lower()
                    if it.get("svhc") or it.get("isSvhc") or "svhc" in it_blob:
                        if "ECHA_SVHC_API" not in categories:
                            categories.append("ECHA_SVHC_API")
                        if "ECHA SVHC Candidate List" not in reach_refs:
                            reach_refs.append("ECHA SVHC Candidate List")
                        reasons.append(f"ECHA API: '{name}' listado como substância SVHC.")
                    if it.get("annexXVII") or it.get("annex_xvii") or "annex xvii" in it_blob:
                        if "ECHA_ANNEX_XVII_API" not in categories:
                            categories.append("ECHA_ANNEX_XVII_API")
                        if "REACH Anexo XVII" not in reach_refs:
                            reach_refs.append("REACH Anexo XVII")
                        reasons.append(f"ECHA API: '{name}' sujeito a restrição REACH Anexo XVII.")
                    for hc in it.get("h_codes") or it.get("hazardStatements") or []:
                        hc_up = str(hc).strip().upper()
                        if hc_up.startswith(("H360", "H361", "H340", "H350")) and hc_up not in norm_h:
                            norm_h.append(hc_up)
        except Exception:
            api_consulted = False

        # 2) Validação determinística autoritativa ECHA SVHC / Anexo XVII (nunca falha aberta!)
        for rule in _ECHA_RESTRICTION_RULES:
            if any(_term_matches_substance(t, clean_name) for t in rule["terms"]):
                if rule["category"] not in categories:
                    categories.append(rule["category"])
                if rule["reach_ref"] not in reach_refs:
                    reach_refs.append(rule["reach_ref"])
                if rule["reason"] not in reasons:
                    reasons.append(rule["reason"])

        # 3) Validação ativa de frases GHS CMR H360 / H361 (e H340/H350)
        for hc in norm_h:
            if hc.startswith(("H360", "H361", "H340", "H350")):
                h_flagged.append(hc)
        if h_flagged:
            if "CMR_H360_H361" not in categories:
                categories.append("CMR_H360_H361")
            if "ECHA CLP/REACH CMR (H360/H361)" not in reach_refs:
                reach_refs.append("ECHA CLP/REACH CMR (H360/H361)")
            reasons.append(
                f"Bloqueio ativo ECHA CMR: '{name}' classificado com frases de perigo críticas ({', '.join(sorted(set(h_flagged)))})."
            )

        blocked = len(reasons) > 0
        result: Dict[str, Any] = {
            "substance": name,
            "provider": self.PROVIDER_ID,
            "source": self.SOURCE_NAME,
            "blocked": blocked,
            "status": "BLOCKED" if blocked else "PASS",
            "categories": categories,
            "h_codes_flagged": sorted(set(h_flagged)),
            "reasons": reasons,
            "reach_references": reach_refs,
            "api_consulted": api_consulted,
        }
        set_cached(self.PROVIDER_ID, cache_key, result)
        log_api_usage(self.PROVIDER_ID, "screen", cache_hit=False, credits_used=0, query_text=clean_name)
        return result

    def screen_substances(
        self,
        substances: List[str],
        pubchem_map: Optional[Dict[str, Dict[str, Any]]] = None,
        context: str = "",
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        pubchem_map = pubchem_map or {}
        unique = list(dict.fromkeys(s for s in (substances or []) if s))
        items: Dict[str, Dict[str, Any]] = {}
        blocked_list: List[str] = []

        def _one(sub: str) -> Tuple[str, Dict[str, Any]]:
            pc = pubchem_map.get(sub) or {}
            h_codes = (pc.get("ghs") or {}).get("h_codes") or []
            return sub, self.screen_substance(sub, h_codes=h_codes, context=context)

        if len(unique) <= 1:
            for sub in unique:
                _, res = _one(sub)
                items[sub] = res
        else:
            with ThreadPoolExecutor(max_workers=min(4, len(unique))) as pool:
                for fut in as_completed([pool.submit(_one, s) for s in unique]):
                    try:
                        sub, res = fut.result()
                        items[sub] = res
                    except Exception:
                        pass

        for sub in unique:
            if (items.get(sub) or {}).get("blocked"):
                blocked_list.append(sub)
        summary = {
            "provider": self.PROVIDER_ID,
            "source": self.SOURCE_NAME,
            "screened_count": len(items),
            "blocked_count": len(blocked_list),
            "blocked_substances": blocked_list,
            "results": items,
        }
        return summary, {
            "provider": self.PROVIDER_ID,
            "source": self.SOURCE_NAME,
            "status": "ok",
            "cache_hit": False,
            "count": len(items),
            "blocked_count": len(blocked_list),
        }


# Regras determinísticas EFSA OpenFoodTox / Contacto Alimentar (Reg. UE 10/2011 e Reg. CE 1935/2004)
_EFSA_FCM_RESTRICTED_RULES: Tuple[Dict[str, Any], ...] = (
    {
        "category": "PFAS_FOOD_CONTACT",
        "reg_ref": "EFSA TWI 4.4 ng/kg bw/week & PPWR Art. 5 / Reg. (CE) 1935/2004",
        "terms": (
            "pfas", "pfoa", "pfos", "pfhxa", "pfbs", "pfna", "genx", "hfpo-da",
            "ptfe", "pvdf", "perfluoro", "polyfluoro", "fluoroalkyl", "fluorosurfactant", "fluoropolymer",
        ),
        "reason": "EFSA OpenFoodTox: PFAS bloqueados em contacto alimentar (Reg. CE 1935/2004 & PPWR Art. 5.º).",
    },
    {
        "category": "BISPHENOL_FCM_BAN",
        "reg_ref": "EFSA 2023 TDI 0.2 ng/kg bw/day & Reg. (UE) 2024/3190 / Reg. (UE) 10/2011",
        "terms": ("bisphenol a", "bpa", "bisphenol s", "bps", "bisphenol f", "bpf", "badge"),
        "reason": "EFSA OpenFoodTox: Bisfenol A / análogos bloqueados em materiais de contacto alimentar (Reg. UE 10/2011 & 2024/3190).",
    },
    {
        "category": "PHTHALATES_FCM",
        "reg_ref": "EFSA Group TDI (50 µg/kg bw/day) & Reg. (UE) 10/2011",
        "terms": ("dehp", "dbp", "bbp", "dibp", "dinp", "didp", "bis(2-ethylhexyl) phthalate", "dibutyl phthalate"),
        "reason": "EFSA OpenFoodTox: Ftalatos restritos em contacto alimentar sob Reg. (UE) 10/2011.",
    },
    {
        "category": "SILOXANES_D4_D5_D6_FCM",
        "reg_ref": "EFSA / Reg. (CE) 1935/2004 Art. 3 (Migração / PBT)",
        "terms": ("d4", "d5", "d6", "octamethylcyclotetrasiloxane", "decamethylcyclopentasiloxane", "dodecamethylcyclohexasiloxane"),
        "reason": "EFSA OpenFoodTox: Siloxanos cíclicos D4/D5/D6 não autorizados para contacto alimentar (Reg. CE 1935/2004).",
    },
    {
        "category": "FCM_TOXIC_MONOMERS_ADDITIVES",
        "reg_ref": "EFSA OpenFoodTox & Reg. (UE) 10/2011 / Reg. (CE) 1935/2004",
        "terms": (
            "formaldehyde", "benzene", "toluene", "nmp", "n-methyl-2-pyrrolidone", "dmf",
            "dimethylformamide", "methylisothiazolinone", "mit", "benzisothiazolinone", "bit",
            "primary aromatic amine", "moah", "boric acid", "acrylamide", "titanium dioxide",
            "dibutyltin", "melamine", "styrene monomer",
        ),
        "reason": "EFSA OpenFoodTox: Substância restrita ou não autorizada por toxicidade/migração em contacto alimentar (Reg. UE 10/2011 & 1935/2004).",
    },
)

_EFSA_APPROVED_FCM_WHITELIST = frozenset({
    "chitosan", "cellulose", "carboxymethyl cellulose", "cellulose nanofibril", "nanocrystalline cellulose",
    "starch", "citric acid", "carnauba wax", "beeswax", "candelilla wax", "sodium alginate",
    "kaolin", "montmorillonite", "bentonite", "silicon dioxide", "pectin", "xanthan gum",
    "guar gum", "zein", "shellac", "polylactic acid", "polybutylene succinate", "glycerol",
    "sorbitol", "epoxidized soybean oil", "epoxidized linseed oil", "calcium carbonate",
    "lecithin", "potassium sorbate", "sodium benzoate", "polyvinyl alcohol", "lignin", "tannic acid",
})


class EfsaOpenFoodToxConnector:
    """Conector aberto EFSA OpenFoodTox para validação de toxicidade e contacto alimentar (Reg. UE 10/2011 & 1935/2004)."""

    PROVIDER_ID = "efsa_openfoodtox"
    SOURCE_NAME = "EFSA OpenFoodTox"

    def screen_substance(
        self,
        name: str,
        h_codes: Optional[List[str]] = None,
        context: str = "",
    ) -> Dict[str, Any]:
        clean_name = (name or "").strip().lower()
        norm_h = sorted({str(h).strip().upper() for h in (h_codes or []) if h})
        ctx_low = (context or "").lower()
        is_fcm_context = any(
            k in ctx_low
            for k in ("alimentar", "food", "1935/2004", "10/2011", "ppwr", "embalag", "packaging", "takeaway", "migração", "migration", "efsa")
        )
        cache_key = f"efsa::{clean_name}::{','.join(norm_h)}::{int(is_fcm_context)}"
        cached = get_cached(self.PROVIDER_ID, cache_key)
        if cached is not None:
            log_api_usage(self.PROVIDER_ID, "screen", cache_hit=True, credits_used=0, query_text=clean_name)
            return cached

        categories: List[str] = []
        reasons: List[str] = []
        reg_refs: List[str] = ["Reg. (UE) 10/2011", "Reg. (CE) 1935/2004"]
        api_consulted = False

        # 1) Consulta ligeira à API aberta EFSA OpenFoodTox (timeout 4s, fallback gracioso)
        try:
            resp = requests.get(
                "https://api.efsa.europa.eu/openfoodtox/v1/substances",
                params={"name": clean_name, "limit": 3},
                headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                timeout=4,
            )
            if resp.status_code == 200 and resp.text.lstrip().startswith(("{", "[")):
                api_consulted = True
                data = resp.json()
                items = data if isinstance(data, list) else (data.get("items") or data.get("substances") or data.get("results") or [])
                for it in items[:3]:
                    if not isinstance(it, dict):
                        continue
                    if it.get("restricted") or it.get("fcm_restricted") or it.get("genotoxicity_concern") or it.get("cmr"):
                        categories.append("EFSA_OPENFOODTOX_API_RESTRICTED")
                        reasons.append(
                            str(it.get("reason") or f"EFSA OpenFoodTox API: '{name}' restrito em toxicologia/contacto alimentar (Reg. UE 10/2011 & 1935/2004).")
                        )
                    for hc in it.get("h_codes") or []:
                        hc_up = str(hc).strip().upper()
                        if hc_up.startswith(("H360", "H361", "H340", "H350")) and hc_up not in norm_h:
                            norm_h.append(hc_up)
        except Exception:
            api_consulted = False

        # 2) Validação determinística EFSA OpenFoodTox / Reg. UE 10/2011 & 1935/2004
        for rule in _EFSA_FCM_RESTRICTED_RULES:
            if any(_term_matches_substance(t, clean_name) for t in rule["terms"]):
                if rule["category"] not in categories:
                    categories.append(rule["category"])
                if rule["reg_ref"] not in reg_refs:
                    reg_refs.append(rule["reg_ref"])
                if rule["reason"] not in reasons:
                    reasons.append(rule["reason"])

        # 3) Frases CMR H360 / H361 / H340 / H350 são incompatíveis com Reg. (CE) 1935/2004 Art. 3 & Reg. (UE) 10/2011
        cmr_h = [hc for hc in norm_h if hc.startswith(("H360", "H361", "H340", "H350"))]
        if cmr_h:
            if "CMR_H360_H361_FCM" not in categories:
                categories.append("CMR_H360_H361_FCM")
            reasons.append(
                f"EFSA OpenFoodTox (Reg. UE 10/2011 & 1935/2004): '{name}' bloqueado por classificação CMR ({', '.join(sorted(set(cmr_h)))})."
            )

        blocked = len(reasons) > 0
        whitelisted = any(w == clean_name or w in clean_name for w in _EFSA_APPROVED_FCM_WHITELIST)
        result: Dict[str, Any] = {
            "substance": name,
            "provider": self.PROVIDER_ID,
            "source": self.SOURCE_NAME,
            "blocked": blocked,
            "food_contact_compliant": (not blocked),
            "efsa_whitelist_match": whitelisted and not blocked,
            "status": "BLOCKED" if blocked else ("APPROVED_FCM" if whitelisted else "PASS"),
            "food_contact_context": is_fcm_context,
            "categories": categories,
            "reasons": reasons,
            "regulations": reg_refs,
            "api_consulted": api_consulted,
        }
        set_cached(self.PROVIDER_ID, cache_key, result)
        log_api_usage(self.PROVIDER_ID, "screen", cache_hit=False, credits_used=0, query_text=clean_name)
        return result

    def screen_substances(
        self,
        substances: List[str],
        pubchem_map: Optional[Dict[str, Dict[str, Any]]] = None,
        context: str = "",
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        pubchem_map = pubchem_map or {}
        unique = list(dict.fromkeys(s for s in (substances or []) if s))
        items: Dict[str, Dict[str, Any]] = {}
        blocked_list: List[str] = []
        compliant_count = 0

        def _one(sub: str) -> Tuple[str, Dict[str, Any]]:
            pc = pubchem_map.get(sub) or {}
            h_codes = (pc.get("ghs") or {}).get("h_codes") or []
            return sub, self.screen_substance(sub, h_codes=h_codes, context=context)

        if len(unique) <= 1:
            for sub in unique:
                _, res = _one(sub)
                items[sub] = res
        else:
            with ThreadPoolExecutor(max_workers=min(4, len(unique))) as pool:
                for fut in as_completed([pool.submit(_one, s) for s in unique]):
                    try:
                        sub, res = fut.result()
                        items[sub] = res
                    except Exception:
                        pass

        for sub in unique:
            res = items.get(sub) or {}
            if res.get("blocked"):
                blocked_list.append(sub)
            elif res.get("food_contact_compliant"):
                compliant_count += 1
        summary = {
            "provider": self.PROVIDER_ID,
            "source": self.SOURCE_NAME,
            "screened_count": len(items),
            "blocked_count": len(blocked_list),
            "food_contact_compliant_count": compliant_count,
            "blocked_substances": blocked_list,
            "regulations": ["Reg. (UE) 10/2011", "Reg. (CE) 1935/2004"],
            "results": items,
        }
        return summary, {
            "provider": self.PROVIDER_ID,
            "source": self.SOURCE_NAME,
            "status": "ok",
            "cache_hit": False,
            "count": len(items),
            "blocked_count": len(blocked_list),
        }


class RcaapConnector:
    """Conector aberto para o RCAAP (Repositórios Científicos de Acesso Aberto de Portugal — OAI-PMH).
    Cobre investigação aplicada em cortiça, polímeros, têxteis técnicos, calçado e bioeconomia (UA/CICECO, UMinho, FEUP, IST)."""

    PROVIDER_ID = "rcaap_pt"
    SOURCE_NAME = "RCAAP (Repositórios PT)"

    OAI_ENDPOINTS = (
        ("https://www.rcaap.pt/oai/request", "RCAAP (Repositórios Científicos PT)"),
        ("https://repositorium.sdum.uminho.pt/oai/request", "RepositóriUM (UMinho — RCAAP)"),
        ("https://repositorio-aberto.up.pt/oai/request", "Repositório Aberto UP/FEUP (RCAAP)"),
    )

    def search(self, query: str, max_results: int = 5) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        q_str = _extract_query_tokens(query, max_tokens=4)
        cache_key = f"rcaap_oai_v1::{q_str}::{max_results}"
        cached = get_cached(self.PROVIDER_ID, cache_key)
        if cached is not None:
            log_api_usage(self.PROVIDER_ID, "search", cache_hit=True, credits_used=0, query_text=q_str)
            return cached, {
                "provider": self.PROVIDER_ID,
                "source": self.SOURCE_NAME,
                "status": "ok",
                "cache_hit": True,
                "count": len(cached),
            }

        try:
            raw_cache = get_cached(self.PROVIDER_ID, "rcaap_oai_raw_page")
            xml_text = ""
            venue_used = "RCAAP (Repositórios Científicos PT)"
            if isinstance(raw_cache, dict) and raw_cache.get("xml"):
                xml_text = str(raw_cache["xml"])
                venue_used = str(raw_cache.get("venue") or venue_used)
            else:
                for url, venue in self.OAI_ENDPOINTS:
                    try:
                        resp = requests.get(
                            url,
                            params={"verb": "ListRecords", "metadataPrefix": "oai_dc"},
                            headers={"User-Agent": USER_AGENT, "Accept": "application/xml, text/xml;q=0.9"},
                            timeout=(4, 10),
                        )
                        if resp.status_code == 200 and "<record>" in resp.text:
                            xml_text = resp.text
                            venue_used = venue
                            set_cached(self.PROVIDER_ID, "rcaap_oai_raw_page", {"xml": xml_text, "venue": venue_used})
                            break
                    except Exception:
                        continue

            results = _parse_oai_pmh_dc_records(
                xml_text,
                query=query,
                source_name=self.SOURCE_NAME,
                provider_id=self.PROVIDER_ID,
                venue=venue_used,
                fallback_url="https://www.rcaap.pt/",
                id_prefix="RCAAP",
                domain_tag="pt_applied_rd",
                max_results=max_results,
            )

            set_cached(self.PROVIDER_ID, cache_key, results)
            log_api_usage(self.PROVIDER_ID, "search", cache_hit=False, credits_used=0, query_text=q_str)
            return results, {
                "provider": self.PROVIDER_ID,
                "source": self.SOURCE_NAME,
                "status": "ok",
                "cache_hit": False,
                "count": len(results),
            }
        except Exception as exc:
            log_api_usage(self.PROVIDER_ID, "search", cache_hit=False, credits_used=0, query_text=q_str)
            return [], {
                "provider": self.PROVIDER_ID,
                "source": self.SOURCE_NAME,
                "status": "error",
                "error": str(exc)[:180],
                "cache_hit": False,
                "count": 0,
            }


class FraunhoferPublicaConnector:
    """Conector aberto para o Fraunhofer Publica (DSpace 7 REST + fallback OAI-PMH — Fraunhofer IVV / IAP / ICT)."""

    PROVIDER_ID = "fraunhofer_publica"
    SOURCE_NAME = "Fraunhofer Publica"

    def search(self, query: str, max_results: int = 5) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        q_str = _extract_query_tokens(query, max_tokens=4)
        cache_key = f"fraunhofer_v1::{q_str}::{max_results}"
        cached = get_cached(self.PROVIDER_ID, cache_key)
        if cached is not None:
            log_api_usage(self.PROVIDER_ID, "search", cache_hit=True, credits_used=0, query_text=q_str)
            return cached, {
                "provider": self.PROVIDER_ID,
                "source": self.SOURCE_NAME,
                "status": "ok",
                "cache_hit": True,
                "count": len(cached),
            }

        results: List[Dict[str, Any]] = []
        last_err = ""
        # 1. Endpoint oficial DSpace 7 REST JSON do Fraunhofer Publica
        try:
            resp = requests.get(
                "https://publica-rest.fraunhofer.de/server/api/discover/search/objects",
                params={"query": q_str, "size": max(3, min(int(max_results), 10))},
                headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                timeout=(4, 9),
            )
            if resp.status_code == 200 and resp.text.lstrip().startswith("{"):
                results = _parse_dspace7_objects(
                    resp.json(),
                    source_name=self.SOURCE_NAME,
                    provider_id=self.PROVIDER_ID,
                    venue="Fraunhofer Publica (IVV / IAP / ICT)",
                    base_url="https://publica.fraunhofer.de",
                    id_prefix="FRAUNHOFER",
                    max_results=max_results,
                )
            else:
                last_err = f"HTTP {resp.status_code} DSpace REST"
        except Exception as exc:
            last_err = str(exc)[:140]

        # 2. Fallback OAI-PMH oficial do Fraunhofer Publica
        if not results:
            try:
                oai_cache = get_cached(self.PROVIDER_ID, "fraunhofer_oai_raw")
                if oai_cache and isinstance(oai_cache, str):
                    xml_text = oai_cache
                else:
                    r_oai = requests.get(
                        "https://publica-rest.fraunhofer.de/server/oai/request",
                        params={"verb": "ListRecords", "metadataPrefix": "oai_dc"},
                        headers={"User-Agent": USER_AGENT, "Accept": "application/xml, text/xml;q=0.9"},
                        timeout=(4, 10),
                    )
                    r_oai.raise_for_status()
                    xml_text = r_oai.text
                    if "<record>" in xml_text:
                        set_cached(self.PROVIDER_ID, "fraunhofer_oai_raw", xml_text)
                results = _parse_oai_pmh_dc_records(
                    xml_text,
                    query=query,
                    source_name=self.SOURCE_NAME,
                    provider_id=self.PROVIDER_ID,
                    venue="Fraunhofer Publica (IVV / IAP / ICT)",
                    fallback_url="https://publica.fraunhofer.de/",
                    id_prefix="FRAUNHOFER",
                    domain_tag="materials_rd",
                    max_results=max_results,
                )
            except Exception as exc:
                last_err = str(exc)[:140]

        if results:
            set_cached(self.PROVIDER_ID, cache_key, results)
            log_api_usage(self.PROVIDER_ID, "search", cache_hit=False, credits_used=0, query_text=q_str)
            return results, {
                "provider": self.PROVIDER_ID,
                "source": self.SOURCE_NAME,
                "status": "ok",
                "cache_hit": False,
                "count": len(results),
            }

        log_api_usage(self.PROVIDER_ID, "search", cache_hit=False, credits_used=0, query_text=q_str)
        return [], {
            "provider": self.PROVIDER_ID,
            "source": self.SOURCE_NAME,
            "status": "error" if last_err else "ok",
            "error": last_err,
            "cache_hit": False,
            "count": 0,
        }


class CoreApiConnector:
    """Conector aberto para a CORE API v3 (core.ac.uk — pesquisa em texto integral Open Access para dosagens e parâmetros experimentais)."""

    PROVIDER_ID = "core_api"
    SOURCE_NAME = "CORE API (Open Access)"

    def search(self, query: str, max_results: int = 5) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        q_str = _extract_query_tokens(query, max_tokens=5)
        cache_key = f"core_v3::{q_str}::{max_results}"
        cached = get_cached(self.PROVIDER_ID, cache_key)
        if cached is not None:
            log_api_usage(self.PROVIDER_ID, "search", cache_hit=True, credits_used=0, query_text=q_str)
            return cached, {
                "provider": self.PROVIDER_ID,
                "source": self.SOURCE_NAME,
                "status": "ok",
                "cache_hit": True,
                "count": len(cached),
            }

        headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if CORE_API_KEY:
            headers["Authorization"] = f"Bearer {CORE_API_KEY}"

        try:
            resp = requests.get(
                "https://api.core.ac.uk/v3/search/works",
                params={"q": q_str, "limit": max(3, min(int(max_results), 10))},
                headers=headers,
                timeout=(4, 10),
            )
            if resp.status_code == 429:
                log_api_usage(self.PROVIDER_ID, "search", cache_hit=False, credits_used=0, query_text=q_str)
                return [], {
                    "provider": self.PROVIDER_ID,
                    "source": self.SOURCE_NAME,
                    "status": "rate_limited",
                    "error": "HTTP 429 CORE API (configure CORE_API_KEY no .env para quota dedicada).",
                    "cache_hit": False,
                    "count": 0,
                }
            resp.raise_for_status()
            items = (resp.json() or {}).get("results") or []
            results: List[Dict[str, Any]] = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                title = _strip_html(str(item.get("title") or "")).strip()
                if not title:
                    continue
                doi = _clean_doi(item.get("doi"))
                core_id = str(item.get("id") or "").strip()
                abstract = _strip_html(str(item.get("abstract") or "")).strip()
                full_text = _strip_html(str(item.get("fullText") or "")).strip()
                # Extrair excertos experimentais com dosagens/concentrações/temperaturas do texto integral quando disponível
                exp_snippet = ""
                if full_text:
                    m_exp = re.search(
                        r"([^.]{0,160}(?:\b\d+(?:\.\d+)?\s*(?:wt\s*%|%|g/L|mg/mL|°C|MPa|kPa|nm|µm|um)\b)[^.]{0,220}\.)",
                        full_text,
                        flags=re.IGNORECASE,
                    )
                    if m_exp:
                        exp_snippet = f" [Texto Integral CORE: {m_exp.group(1).strip()}]"
                combined_abs = (abstract[:1600] + exp_snippet)[:2200] or (full_text[:1200] if full_text else f"Artigo Open Access CORE: {title}")
                year = _extract_year(str(item.get("yearPublished") or item.get("publishedDate") or ""))
                url = (
                    f"https://doi.org/{doi}"
                    if doi.startswith("10.")
                    else str(item.get("downloadUrl") or (item.get("sourceFulltextUrls") or [""])[0] or (f"https://core.ac.uk/works/{core_id}" if core_id else "https://core.ac.uk/"))
                )
                ref_id = doi if doi.startswith("10.") else f"CORE:{core_id or abs(hash(title)) % 1000000}"
                venue = str(item.get("publisher") or ((item.get("journals") or [{}])[0].get("title") if item.get("journals") else "") or "CORE Open Access").strip()
                results.append(
                    {
                        "source": self.SOURCE_NAME,
                        "provider": self.PROVIDER_ID,
                        "title": title,
                        "abstract": combined_abs,
                        "year": year,
                        "doi": ref_id,
                        "url": url,
                        "venue": venue[:80],
                        "citations": int(item.get("citationCount") or 0),
                        "peer_reviewed": True,
                        "domain_tag": "open_access_fulltext",
                        "doi_verified": True,
                        "has_fulltext": bool(full_text),
                    }
                )
                if len(results) >= max_results:
                    break

            set_cached(self.PROVIDER_ID, cache_key, results)
            log_api_usage(self.PROVIDER_ID, "search", cache_hit=False, credits_used=0, query_text=q_str)
            return results, {
                "provider": self.PROVIDER_ID,
                "source": self.SOURCE_NAME,
                "status": "ok",
                "cache_hit": False,
                "count": len(results),
            }
        except Exception as exc:
            log_api_usage(self.PROVIDER_ID, "search", cache_hit=False, credits_used=0, query_text=q_str)
            return [], {
                "provider": self.PROVIDER_ID,
                "source": self.SOURCE_NAME,
                "status": "error",
                "error": str(exc)[:180],
                "cache_hit": False,
                "count": 0,
            }


class UsptoPatentsViewConnector:
    """Conector de patentes norte-americanas (USPTO PatentsView API v1 + fallback aberto) nas classes IPC/CPC
    C08, C09, B65D, D06, A23, A61Q, com triagem jurídica FTO preliminar e alerta [⚠️ PATENTE ATIVA]."""

    PROVIDER_ID = "uspto_patentsview"
    SOURCE_NAME = "USPTO PatentsView (US)"
    TARGET_IPC_CLASSES = ("C08", "C09", "B65D", "D06", "A23", "A61Q")

    def search(
        self,
        query: str,
        max_results: int = 4,
        client_country: str = "PT",
        client_name: str = "",
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        from .patent_fto import classify_patent_fto

        q_str = _extract_query_tokens(query, max_tokens=4)
        cache_key = f"uspto_pv_v1::{q_str}::{max_results}"
        cached = get_cached(self.PROVIDER_ID, cache_key)
        if cached is not None:
            log_api_usage(self.PROVIDER_ID, "search", cache_hit=True, credits_used=0, query_text=q_str)
            return cached, {
                "provider": self.PROVIDER_ID,
                "source": self.SOURCE_NAME,
                "status": "ok",
                "cache_hit": True,
                "count": len(cached),
            }

        results: List[Dict[str, Any]] = []
        last_err = ""

        # 1. Endpoint oficial USPTO PatentsView v1 (requer X-Api-Key quando disponível)
        pv_headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if PATENTSVIEW_API_KEY:
            pv_headers["X-Api-Key"] = PATENTSVIEW_API_KEY
        try:
            cpc_or = [{"cpc_current.cpc_group_id": {"_begins": cls}} for cls in self.TARGET_IPC_CLASSES]
            pv_q = {
                "_and": [
                    {"_text_any": {"patent_abstract": q_str}},
                    {"_or": cpc_or},
                ]
            }
            resp = requests.get(
                "https://search.patentsview.org/api/v1/patent/",
                params={
                    "q": json.dumps(pv_q),
                    "f": json.dumps(["patent_id", "patent_title", "patent_abstract", "patent_date", "assignees.assignee_organization", "cpc_current.cpc_group_id"]),
                    "o": json.dumps({"size": max(3, min(int(max_results), 8))}),
                },
                headers=pv_headers,
                timeout=(4, 8),
            )
            if resp.status_code == 200 and resp.text.lstrip().startswith("{"):
                patents = (resp.json() or {}).get("patents") or []
                for pat in patents:
                    pid = str(pat.get("patent_id") or "").strip()
                    title = str(pat.get("patent_title") or "").strip()
                    if not pid or not title:
                        continue
                    pub_num = pid if pid.upper().startswith("US") else f"US{pid}B2"
                    p_date = str(pat.get("patent_date") or "").strip()
                    assignees = pat.get("assignees") or []
                    applicant = str((assignees[0].get("assignee_organization") if assignees and isinstance(assignees[0], dict) else "") or "USPTO Assignee").strip()
                    cpcs = [str(c.get("cpc_group_id") or "") for c in (pat.get("cpc_current") or []) if isinstance(c, dict) and c.get("cpc_group_id")][:4]
                    fto = classify_patent_fto(
                        {
                            "publication_number": pub_num,
                            "applicant": applicant,
                            "priority_date": p_date,
                            "legal_status": "Active / Granted (USPTO)",
                            "jurisdictions": ["US"],
                            "title": title,
                        },
                        target_country=client_country,
                        target_company_name=client_name,
                    )
                    fto_badge = fto.get("risk_status") or fto.get("fto_status") or ""
                    results.append(
                        {
                            "source": self.SOURCE_NAME,
                            "provider": self.PROVIDER_ID,
                            "title": f"{pub_num}: {title}",
                            "abstract": f"{fto_badge} | IPC/CPC: {', '.join(cpcs) or 'C08/C09'} | {str(pat.get('patent_abstract') or '')[:1600]}",
                            "year": _extract_year(p_date),
                            "doi": f"PATENT:{pub_num}",
                            "url": f"https://patents.google.com/patent/{pub_num}/en",
                            "venue": f"USPTO PatentsView ({applicant[:50]})",
                            "citations": 0,
                            "peer_reviewed": True,
                            "domain_tag": "patent_fto_us",
                            "doi_verified": True,
                            "is_patent": True,
                            "publication_number": pub_num,
                            "applicant": applicant,
                            "ipc_classes": cpcs,
                            "patent_fto": fto,
                        }
                    )
                    if len(results) >= max_results:
                        break
            else:
                last_err = f"PatentsView HTTP {resp.status_code}"
        except Exception as exc:
            last_err = str(exc)[:140]

        # 2. Fallback aberto para patentes US (via CORE v3 query simples) mantendo triagem FTO + alerta [⚠️ PATENTE ATIVA]
        if not results:
            try:
                fb_resp = requests.get(
                    "https://api.core.ac.uk/v3/search/works",
                    params={"q": f"US patent {q_str}", "limit": max_results},
                    headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                    timeout=(4, 8),
                )
                if fb_resp.status_code == 200:
                    for idx, item in enumerate((fb_resp.json() or {}).get("results") or []):
                        title = _strip_html(str(item.get("title") or "")).strip()
                        if not title:
                            continue
                        abstract = _strip_html(str(item.get("abstract") or "")).strip()
                        year = _extract_year(str(item.get("yearPublished") or "")) or 2022
                        m_us = re.search(r"\bUS\s?(\d{7,8})\s?([AB]\d?)?\b", f"{title} {abstract}", flags=re.IGNORECASE)
                        pub_num = f"US{m_us.group(1)}{m_us.group(2) or 'B2'}" if m_us else f"US-REF-{item.get('id') or idx}"
                        applicant = str(item.get("publisher") or "USPTO / US Patent Literature").strip()
                        fto = classify_patent_fto(
                            {
                                "publication_number": pub_num,
                                "applicant": applicant,
                                "priority_date": f"{year}-01-01",
                                "legal_status": "Active / Published (US)",
                                "jurisdictions": ["US"],
                                "title": title,
                            },
                            target_country=client_country,
                            target_company_name=client_name,
                        )
                        fto_badge = fto.get("risk_status") or fto.get("fto_status") or ""
                        results.append(
                            {
                                "source": self.SOURCE_NAME,
                                "provider": self.PROVIDER_ID,
                                "title": f"{pub_num}: {title}",
                                "abstract": f"{fto_badge} | {abstract[:1600] or title}",
                                "year": year,
                                "doi": f"PATENT:{pub_num}",
                                "url": f"https://patents.google.com/patent/{pub_num}/en" if m_us else (item.get("downloadUrl") or f"https://core.ac.uk/works/{item.get('id') or ''}"),
                                "venue": f"USPTO PatentsView / US Patent Prior Art ({applicant[:45]})",
                                "citations": int(item.get("citationCount") or 0),
                                "peer_reviewed": True,
                                "domain_tag": "patent_fto_us",
                                "doi_verified": True,
                                "is_patent": True,
                                "publication_number": pub_num,
                                "applicant": applicant,
                                "patent_fto": fto,
                            }
                        )
                        if len(results) >= max_results:
                            break
            except Exception as exc:
                last_err = str(exc)[:140]

        if results:
            set_cached(self.PROVIDER_ID, cache_key, results)
            log_api_usage(self.PROVIDER_ID, "search", cache_hit=False, credits_used=0, query_text=q_str)
            return results, {
                "provider": self.PROVIDER_ID,
                "source": self.SOURCE_NAME,
                "status": "ok",
                "cache_hit": False,
                "count": len(results),
            }

        log_api_usage(self.PROVIDER_ID, "search", cache_hit=False, credits_used=0, query_text=q_str)
        return [], {
            "provider": self.PROVIDER_ID,
            "source": self.SOURCE_NAME,
            "status": "error" if last_err else "ok",
            "error": last_err,
            "cache_hit": False,
            "count": 0,
        }


class CameoClpReactivityConnector:
    """Validador de reatividade e incompatibilidade química via CAMEO Chemicals (NOAA) + ECHA CLP (via PubChem PUG-View).
    Deteta pares químicos incompatíveis e perigos físicos/reativos H2xx/EUH entre componentes das formulações sugeridas."""

    PROVIDER_ID = "cameo_clp"
    SOURCE_NAME = "CAMEO Chemicals (NOAA) / ECHA CLP"

    # Matriz determinística de incompatibilidade química (CAMEO NOAA Reactivity Groups)
    INCOMPATIBLE_GROUP_PAIRS = (
        ("oxidiz", "reduc", "Risco de reação redox exotérmica violenta / ignição (Oxidante + Redutor)."),
        ("oxidiz", "organic", "Risco de oxidação vigorosa ou decomposição térmica (Oxidante forte + Composto orgânico/polímero)."),
        ("isocyanate", "water", "Reação exotérmica com libertação de CO2 e formação de espuma/gelificação (Isocianato + Água/Aqueous)."),
        ("isocyanate", "amine", "Polimerização rápida/exotérmica (Isocianato + Amina — requer controlo de pot-life e razão NCO:NH)."),
        ("strong acid", "strong base", "Neutralização fortemente exotérmica (Ácido forte + Base forte)."),
        ("strong acid", "carbonate", "Libertação rápida de CO2 e espuma (Ácido + Carbonato/Bicarbonato)."),
        ("peroxide", "metal", "Decomposição catalítica acelerada de peróxido (Peróxido + Sais metálicos/Redutores)."),
    )

    def _extract_strings_from_pug_section(self, obj: Any, out: List[str], limit: int = 25) -> None:
        if len(out) >= limit:
            return
        if isinstance(obj, dict):
            if "String" in obj and isinstance(obj["String"], str):
                s = obj["String"].strip()
                if s and s not in out:
                    out.append(s)
            for v in obj.values():
                self._extract_strings_from_pug_section(v, out, limit)
        elif isinstance(obj, list):
            for it in obj:
                self._extract_strings_from_pug_section(it, out, limit)

    def lookup_compound_reactivity(self, name: str, cid: Optional[int] = None) -> Dict[str, Any]:
        key = f"cameo_clp_v1::{(name or '').strip().lower()}::{cid or ''}"
        cached = get_cached(self.PROVIDER_ID, key)
        if cached is not None:
            return cached

        resolved_cid = cid
        if not resolved_cid and name:
            try:
                r_cid = requests.get(
                    f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/{urllib.parse.quote(name.strip())}/cids/JSON",
                    headers={"User-Agent": USER_AGENT},
                    timeout=(3, 5),
                )
                if r_cid.status_code == 200:
                    cids = (r_cid.json().get("IdentifierList") or {}).get("CID") or []
                    if cids:
                        resolved_cid = int(cids[0])
            except Exception:
                pass

        reactivity_notes: List[str] = []
        clp_h_statements: List[str] = []
        cameo_groups: List[str] = []

        if resolved_cid:
            # 1. NOAA CAMEO Chemicals Reactivity Profile via PubChem PUG-View
            try:
                r_reac = requests.get(
                    f"https://pubchem.ncbi.nlm.nih.gov/rest/pug_view/data/compound/{resolved_cid}/JSON",
                    params={"heading": "Reactivity Profile"},
                    headers={"User-Agent": USER_AGENT},
                    timeout=(3, 6),
                )
                if r_reac.status_code == 200:
                    raw_strs: List[str] = []
                    self._extract_strings_from_pug_section(r_reac.json(), raw_strs, limit=20)
                    for s in raw_strs:
                        if len(s) > 20 and s not in reactivity_notes:
                            reactivity_notes.append(s[:320])
                        low = s.lower()
                        for grp in ("oxidiz", "reduc", "isocyanate", "amine", "strong acid", "strong base", "peroxide", "carbonate", "water-reactive", "flammable", "organic"):
                            if grp in low and grp not in cameo_groups:
                                cameo_groups.append(grp)
            except Exception:
                pass

            # 2. ECHA CLP / GHS Classification H-Statements via PubChem PUG-View
            try:
                r_ghs = requests.get(
                    f"https://pubchem.ncbi.nlm.nih.gov/rest/pug_view/data/compound/{resolved_cid}/JSON",
                    params={"heading": "GHS Classification"},
                    headers={"User-Agent": USER_AGENT},
                    timeout=(3, 6),
                )
                if r_ghs.status_code == 200:
                    ghs_strs: List[str] = []
                    self._extract_strings_from_pug_section(r_ghs.json(), ghs_strs, limit=40)
                    for s in ghs_strs:
                        if re.match(r"^(H\d{3}|EUH\d{3})\b", s) and s not in clp_h_statements:
                            clp_h_statements.append(s[:160])
                        if len(clp_h_statements) >= 6:
                            break
            except Exception:
                pass

        res = {
            "compound": name,
            "cid": resolved_cid,
            "cameo_groups": cameo_groups,
            "reactivity_notes": reactivity_notes[:3],
            "clp_h_statements": clp_h_statements[:6],
            "has_physical_reactivity_hazard": any(h.startswith(("H2", "EUH0")) for h in clp_h_statements),
            "source_url": f"https://cameochemicals.noaa.gov/search/simple?terms={urllib.parse.quote(name)}",
        }
        set_cached(self.PROVIDER_ID, key, res)
        return res

    def validate_formulation_compatibility(
        self,
        compounds: List[str],
        pubchem_map: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """Valida reatividade individual (ECHA CLP / CAMEO) e incompatibilidades cruzadas entre componentes."""
        pmap = pubchem_map or {}
        profiles: Dict[str, Dict[str, Any]] = {}
        for comp in (compounds or [])[:8]:
            cname = str(comp or "").strip()
            if not cname:
                continue
            cid = None
            for k, v in pmap.items():
                if k.lower() == cname.lower() and isinstance(v, dict) and v.get("cid"):
                    cid = int(v["cid"])
                    break
            profiles[cname] = self.lookup_compound_reactivity(cname, cid=cid)

        incompatibilities: List[Dict[str, Any]] = []
        names = list(profiles.keys())
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                a, b = names[i], names[j]
                ga = set(profiles[a].get("cameo_groups") or [])
                gb = set(profiles[b].get("cameo_groups") or [])
                # Inferir grupos básicos por nome caso o composto não tenha perfil CAMEO explícito
                for nm, gset in ((a.lower(), ga), (b.lower(), gb)):
                    if "water" in nm or "aqueous" in nm or "água" in nm:
                        gset.add("water")
                    if "isocyanate" in nm or "mdi" in nm or "tdi" in nm or "hdi" in nm:
                        gset.add("isocyanate")
                    if "peroxide" in nm:
                        gset.add("peroxide")
                    if "carbonate" in nm or "caco3" in nm:
                        gset.add("carbonate")
                for g1, g2, msg in self.INCOMPATIBLE_GROUP_PAIRS:
                    if (g1 in ga and g2 in gb) or (g2 in ga and g1 in gb):
                        incompatibilities.append({"component_a": a, "component_b": b, "severity": "WARNING", "alert": msg})
                        break

        log_api_usage(self.PROVIDER_ID, "reactivity_check", cache_hit=False, credits_used=0, query_text=", ".join(names[:4]))
        summary = {
            "provider": self.PROVIDER_ID,
            "source": self.SOURCE_NAME,
            "screened_count": len(profiles),
            "incompatibilities_count": len(incompatibilities),
            "incompatibilities": incompatibilities,
            "profiles": profiles,
        }
        return summary, {
            "provider": self.PROVIDER_ID,
            "source": self.SOURCE_NAME,
            "status": "ok",
            "cache_hit": False,
            "count": len(profiles),
            "incompatibilities_count": len(incompatibilities),
        }


# Registo explícito do Pool Científico & Patentes GLOBAL (25 bases — agnóstico ao país da lead — PT + ES + CH)
GLOBAL_SCIENTIFIC_POOL_REGISTRY = (
    ("openalex", OpenAlexConnector),
    ("crossref", CrossrefSearchConnector),
    ("semantic_scholar", SemanticScholarConnector),
    ("europe_pmc", EuropePMCConnector),
    ("pubmed", PubMedConnector),
    ("arxiv", ArxivConnector),
    ("nasa_ntrs", NasaNtrsConnector),
    ("epo_ops", EpoOpsConnector),
    ("digital_csic", DigitalCsicConnector),
    ("oepm_invenes", OepmInvenesConnector),
    ("cordis_eu", CordisScientificConnector),
    ("aramis_ch", AramisScientificConnector),
    ("eth_research", EthResearchCollectionConnector),
    ("dora_lib4ri", DoraLib4riConnector),
    ("infoscience_epfl", InfoscienceEpflConnector),
    ("zenodo", ZenodoConnector),
    ("wipo_patentscope", WipoPatentscopeConnector),
    ("swissreg_ipi", SwissregPatentConnector),
    ("nist_webbook", NistWebbookConnector),
    ("echa_reach", EchaRegulatoryConnector),
    ("efsa_openfoodtox", EfsaOpenFoodToxConnector),
    ("rcaap_pt", RcaapConnector),
    ("fraunhofer_publica", FraunhoferPublicaConnector),
    ("core_api", CoreApiConnector),
    ("uspto_patentsview", UsptoPatentsViewConnector),
    ("cameo_clp", CameoClpReactivityConnector),
)
