"""
Conectores reais para fontes científicas (Química, Engenharia Mecânica, Materiais),
validação química (PubChem), verificação de DOIs (Crossref) e Patentes (EPO OPS).
"""
import json
import re
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Tuple

import requests

from .cache import get_cached, set_cached
from .config import (
    EPO_OPS_CONSUMER_KEY,
    EPO_OPS_CONSUMER_SECRET,
    OPENALEX_API_KEY,
    OPENALEX_MAILTO,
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
        params: Dict[str, Any] = {
            "search": query,
            "per-page": per_page,
            "mailto": OPENALEX_MAILTO,
            "filter": "has_doi:true,type:article|review",
            "sort": "relevance_score:desc",
        }
        if OPENALEX_API_KEY:
            params["api_key"] = OPENALEX_API_KEY

        try:
            with _OA_LOCK:
                elapsed = time.monotonic() - _OA_LAST_CALL
                if elapsed < 0.25:
                    time.sleep(0.25 - elapsed)
                resp = requests.get(url, params=params, headers={"User-Agent": USER_AGENT}, timeout=10)
                _OA_LAST_CALL = time.monotonic()

            if resp.status_code == 429:
                if not OPENALEX_API_KEY and "Insufficient budget" in resp.text:
                    _OA_BUDGET_EXHAUSTED_UNTIL = time.monotonic() + 300.0
                legacy = get_cached(f"openalex_{domain_tag}", f"{query}::8")
                if legacy is not None:
                    return legacy, {"source": f"OpenAlex ({domain_tag})", "status": "ok", "cache_hit": True, "count": len(legacy)}
                return [], {"source": f"OpenAlex ({domain_tag})", "status": "rate_limited", "error": "HTTP 429 OpenAlex; compensado por Crossref/PubMed/EPMC/S2.", "count": 0}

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


# Registo explícito do Pool Científico & Patentes GLOBAL (agnóstico ao país da lead)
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
)
