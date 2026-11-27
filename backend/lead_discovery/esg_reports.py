"""
Prospetor Documental ESG, Relatórios de Gestão e Ecossistemas Industriais PT.

Alarga a descoberta de leads industriais em Portugal além de portais de emprego e I&D,
cruzando:
1. BCSD Portugal (empresas membros comprometidas com Relatórios ESG / Sustentabilidade)
2. APIP - Associação Portuguesa da Indústria de Plásticos (~170+ transformadores & embalagem)
3. COTEC Portugal (empresas inovadoras selecionadas por setores industriais alvo)
4. Pacto Português para os Plásticos (leitura PDF real do 5º Relatório de Progresso)
   + Imprensa PT focada em Relatórios de Sustentabilidade, ESG/CSRD e Relatórios de Gestão
5. Leitura automática de HTML e PDFs (`pypdf`) de Relatórios ESG e Relatórios de Gestão
   nos websites corporativos das empresas detetadas.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
import io
import re
from typing import Any, Dict, List, Optional, Tuple
import urllib.parse
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup
from pypdf import PdfReader
import requests

from .enrichment import _extract_domain, _is_clean_corporate_domain
from .problem_detector import NON_PROBLEM_NOISE_PATTERNS, evaluate_problem_evidence

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

ESG_GAP_PATTERNS: List[Tuple[str, List[str]]] = [
    (
        "Embalagens / Plástico & Reciclagem (PPWR)",
        ["reciclad", "recicláv", "rpet", "pcr", "plástico virgem", "plastic", "embalag", "reutiliza", "packaging", "ppwr"],
    ),
    (
        "Substâncias Químicas / PFAS / SVHC (REACH)",
        ["pfas", "flúor", "fluor", "svhc", "microplástico", "bpa", "bisfenol", "solvente", "voc", "biocida", "reach"],
    ),
    (
        "Descarbonização / Energia / E1 CSRD",
        ["emissões", "scope 1", "scope 2", "scope 3", "descarboniz", "neutro em carbono", "co2", "pegada carbónica", "csrd", "esrs"],
    ),
    (
        "Economia Circular / Resíduos & Efluentes",
        ["economia circular", "desperdício", "resíduo", "efluente", "reaproveita", "subproduto", "circularidade", "bio-based", "biobasead"],
    ),
]

MANAGEMENT_REPORT_KEYWORDS = (
    "relatório de gestão",
    "relatório e contas",
    "relatório único",
    "relatório integrado",
    "management report",
    "annual report",
    "investimento",
    "eficiência energética",
    "inovação",
    "i&d",
    "sifide",
)

BCSD_EXCLUDE_PHRASES = (
    "consultoria",
    "sociedade de advogados",
    "serviços bancários",
    "companhia de seguros",
    "recursos humanos",
    "trabalho temporário",
    "agência de notícias",
    "empresa municipal",
    "entidade intermunicipal",
    "empreitadas",
    "execução de edifícios",
    "obras públicas",
    "engenharia e construção",
    "segurança, gestão de riscos",
    "mediação",
    "reparação, substituição e recalibração de vidros",
    "exploração mineira",
    "produtos de tabaco",
)

BCSD_INCLUDE_KEYWORDS = (
    "embalag",
    "plástic",
    "plastic",
    "polímer",
    "resina",
    "químic",
    "adesiv",
    "tinta",
    "verniz",
    "papel",
    "celul",
    "cortiça",
    "cork",
    "vidro",
    "têxtil",
    "textil",
    "vestuário",
    "calçado",
    "detergen",
    "higiene",
    "cosmét",
    "isolamento",
    "argamassa",
    "lã de rocha",
    "bebida",
    "cerveja",
    "café",
    "lácteo",
    "vinho",
    "alimentar",
    "óleo",
    "resíduos industriais",
    "valorização",
    "sistemas integrado de gestão de resíduos",
)

COTEC_SECTOR_HINTS: List[Tuple[str, str]] = [
    ("plástic", "Embalagens & Plásticos"),
    ("plastic", "Embalagens & Plásticos"),
    ("embalag", "Embalagens & Plásticos"),
    ("pack", "Embalagens & Plásticos"),
    ("polímer", "Embalagens & Plásticos"),
    ("mould", "Embalagens & Plásticos"),
    ("mold", "Embalagens & Plásticos"),
    ("papel", "Papel & Cartão"),
    ("cartão", "Papel & Cartão"),
    ("celulos", "Papel & Cartão"),
    ("químic", "Tintas, Resinas & Químicos"),
    ("quimic", "Tintas, Resinas & Químicos"),
    ("chem", "Tintas, Resinas & Químicos"),
    ("resina", "Tintas, Resinas & Químicos"),
    ("tinta", "Tintas, Resinas & Químicos"),
    ("coating", "Tintas, Resinas & Químicos"),
    ("algae", "Tintas, Resinas & Químicos"),
    ("biotec", "Tintas, Resinas & Químicos"),
    ("têxtil", "Têxteis Funcionais"),
    ("textil", "Têxteis Funcionais"),
    ("textile", "Têxteis Funcionais"),
    ("tinturaria", "Têxteis Funcionais"),
    ("fiação", "Têxteis Funcionais"),
    ("calçado", "Calçado & Borrachas Técnicas"),
    ("borracha", "Calçado & Borrachas Técnicas"),
    ("elast", "Calçado & Borrachas Técnicas"),
    ("cortiça", "Vidro, Metais & Cortiça"),
    ("cork", "Vidro, Metais & Cortiça"),
    ("vidro", "Vidro, Metais & Cortiça"),
    ("glass", "Vidro, Metais & Cortiça"),
    ("cosmét", "Cosmética & Detergentes"),
    ("cosmet", "Cosmética & Detergentes"),
    ("deterg", "Cosmética & Detergentes"),
]


def _normalize_url(raw_url: str) -> str:
    url = (raw_url or "").strip()
    if not url:
        return ""
    if url.startswith("//"):
        return f"https:{url}"
    if not re.match(r"^https?://", url, re.I):
        return f"https://{url.lstrip('/')}"
    return url


def extract_pdf_text_from_url(
    url: str,
    max_bytes: int = 12 * 1024 * 1024,
    max_pages: int = 28,
    timeout: int = 9,
) -> str:
    """
    Descarrega um PDF público de forma limitada e extrai texto com `pypdf`,
    varrendo até 90 páginas em memória e priorizando páginas que contenham
    métricas e problemas ESG / PPWR / Efluentes / Substituição / Gestão.
    """
    try:
        with requests.get(
            url,
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
            stream=True,
            allow_redirects=True,
        ) as resp:
            if resp.status_code != 200:
                return ""
            content_type = (resp.headers.get("Content-Type") or "").lower()
            chunks: List[bytes] = []
            downloaded = 0
            for chunk in resp.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                downloaded += len(chunk)
                if downloaded > max_bytes:
                    break
                chunks.append(chunk)
            raw = b"".join(chunks)
            if not raw or (b"%PDF" not in raw[:1024] and "pdf" not in content_type):
                return ""

        reader = PdfReader(io.BytesIO(raw))
        total_pages = len(reader.pages)
        scan_limit = min(total_pages, 90)
        priority_kws = (
            "pfas", "ppwr", "recicla", "plástic", "plastic", "efluentes", "águas residuais",
            "descarboniz", "scope 3", "escopo 3", "emissões", "substitu", "resíduos",
            "não conformidade", "coima", "passivo", "desafio", "lacuna", "meta 2030",
        )

        intro_texts: List[str] = []
        hit_texts: List[str] = []
        sample_texts: List[str] = []
        sample_step = max(1, (scan_limit - 4) // max(1, max_pages // 3))

        for idx in range(scan_limit):
            try:
                page_txt = reader.pages[idx].extract_text() or ""
                norm = re.sub(r"\s+", " ", page_txt).strip()
                if not norm:
                    continue
                if idx < 4:
                    intro_texts.append(norm)
                else:
                    low_n = norm.lower()
                    if any(kw in low_n for kw in priority_kws):
                        hit_texts.append(norm)
                    elif idx % sample_step == 0:
                        sample_texts.append(norm)
            except Exception:
                continue

        selected = intro_texts + hit_texts[: max(8, max_pages - 4)] + sample_texts[:6]
        return "\n".join(selected[:max_pages])[:26000]
    except Exception:
        return ""


def _pick_relevant_sentence(text: str) -> str:
    keywords = [k for _, kws in ESG_GAP_PATTERNS for k in kws] + list(MANAGEMENT_REPORT_KEYWORDS)
    for sent in re.split(r"(?<=[\.\!\?])\s+", text[:12000]):
        s_low = sent.lower()
        if 45 < len(sent) < 320 and any(k in s_low for k in keywords):
            return sent[:230]
    return ""


def discover_company_esg_and_management_reports(
    company_name: str,
    website: str = "",
    max_items: int = 3,
    timeout: int = 6,
) -> List[Dict[str, Any]]:
    """
    Inspecciona o website corporativo de uma empresa à procura de páginas e PDFs de:
    - Relatórios de Sustentabilidade / ESG / CSRD
    - Relatórios de Gestão / Relatórios e Contas / Relatórios Integrados
    Extrai excertos reais (incluindo via `pypdf` para PDFs).
    """
    found: List[Dict[str, Any]] = []
    seen_urls = set()

    domain = _extract_domain(website)
    has_clean_domain = _is_clean_corporate_domain(domain)

    roots = [f"https://www.{domain}", f"https://{domain}"] if has_clean_domain else []
    base_ok = ""
    candidate_pages: List[str] = []
    pdf_candidates: List[str] = []

    report_link_kws = (
        "sustentab", "sustainab", "esg", "relat", "report", "gestao", "gestão",
        "contas", "integrado", "ambiente", "environment", "circular", "csrd", "investidor",
    )

    for r_url in roots:
        try:
            r = requests.get(r_url, headers={"User-Agent": USER_AGENT}, timeout=timeout, allow_redirects=True)
            if r.status_code != 200:
                continue
            parsed_r = urllib.parse.urlparse(r.url)
            base_ok = f"{parsed_r.scheme}://{parsed_r.netloc}"
            soup = BeautifulSoup(r.text, "html.parser")
            for a in soup.select("a[href]"):
                href = urllib.parse.urljoin(r.url, a.get("href") or "")
                href_netloc = urllib.parse.urlparse(href).netloc.lower()
                if not href.startswith("http"):
                    continue
                if domain not in href_netloc and not href_netloc.endswith(f".{domain}"):
                    continue
                link_text = a.get_text(" ", strip=True)
                low_combo = f"{href} {link_text}".lower()
                if not any(k in low_combo for k in report_link_kws):
                    continue
                if href.lower().endswith(".pdf"):
                    if href not in pdf_candidates and len(pdf_candidates) < 4:
                        pdf_candidates.append(href)
                elif href not in candidate_pages and len(candidate_pages) < 5:
                    candidate_pages.append(href)
            break
        except Exception:
            continue

    if base_ok:
        for suffix in (
            "/sustentabilidade",
            "/sustainability",
            "/esg",
            "/relatorio-de-sustentabilidade",
            "/relatorios",
            "/relatorio-de-gestao",
        ):
            cand = base_ok + suffix
            if cand not in candidate_pages and len(candidate_pages) < 7:
                candidate_pages.append(cand)

    # Fallback via Serper / Google CSE se não descobrimos PDFs diretos no domínio (protegido por cache SQLite)
    if not pdf_candidates or not has_clean_domain:
        try:
            from .connectors import _serper_or_cse_search

            scope = f"site:{domain} filetype:pdf" if has_clean_domain else f'"{company_name}" Portugal filetype:pdf'
            indexed_esg, mode = _serper_or_cse_search(
                f'{scope} ("relatório de sustentabilidade" OR "relatório de gestão" OR "sustainability report" OR "relatório e contas" OR "ESG")',
                max_results=4,
            )
            if mode != "no_credentials":
                for it in indexed_esg:
                    lnk = (it.get("link") or "").strip()
                    if not lnk.startswith("http"):
                        continue
                    if lnk.lower().endswith(".pdf") or ".pdf?" in lnk.lower():
                        if lnk not in pdf_candidates:
                            pdf_candidates.append(lnk)
                    elif lnk not in candidate_pages:
                        candidate_pages.append(lnk)
        except Exception:
            pass

    # 1. Ler páginas HTML e descobrir links diretos para PDFs nessas páginas
    for page_url in candidate_pages[:5]:
        if page_url in seen_urls or len(found) >= max_items:
            break
        try:
            rp = requests.get(page_url, headers={"User-Agent": USER_AGENT}, timeout=timeout, allow_redirects=True)
            if rp.status_code != 200:
                continue
            soup = BeautifulSoup(rp.text, "html.parser")
            # Captar PDFs dentro da subpágina de Sustentabilidade / Relatórios
            for a in soup.select("a[href$='.pdf'], a[href*='.pdf?']"):
                pdf_href = urllib.parse.urljoin(rp.url, a.get("href") or "")
                low_p = f"{pdf_href} {a.get_text(' ', strip=True)}".lower()
                if any(k in low_p for k in ("sustentab", "sustainab", "esg", "gestao", "gestão", "contas", "relat", "integrado", "report")):
                    if pdf_href not in pdf_candidates and len(pdf_candidates) < 5:
                        pdf_candidates.append(pdf_href)

            text = soup.get_text(" ", strip=True)
            low_text = text.lower()
            matched_gaps = [lbl for lbl, kws in ESG_GAP_PATTERNS if any(k in low_text for k in kws)]
            is_mgmt = any(k in f"{page_url} {low_text[:2500]}".lower() for k in ("relatório de gestão", "relatório único", "relatório integrado", "relatório e contas"))
            if not matched_gaps and not is_mgmt:
                continue

            page_title = (soup.title.string.strip() if soup.title and soup.title.string else f"Sustentabilidade {company_name}")[:120]
            sig_type = "Relatório de Gestão" if (is_mgmt and not matched_gaps) else "Relatório ESG / Sustentabilidade"
            ev = evaluate_problem_evidence(sig_type, page_title, body_text=text[:12000], source_url=page_url)
            if not ev["has_explicit_problem"]:
                continue

            seen_urls.add(page_url)
            gaps_str = "; ".join(matched_gaps) if matched_gaps else ev["problem_category"]
            found.append({
                "signal_type": sig_type,
                "source_name": f"Portal Corporativo ({domain or _extract_domain(page_url) or 'web'})",
                "title": f"{'Relatório de Gestão / Integrado' if is_mgmt else 'Lacuna / Desafio ESG'}: {page_title}",
                "excerpt": f"Frentes detetadas: {gaps_str}. Evidência: {ev['evidence_quote']}",
                "body_text": ev["evidence_quote"],
                "problem_category": ev["problem_category"],
                "problem_summary": ev["problem_summary"],
                "source_url": page_url,
            })
        except Exception:
            continue

    # 2. Extrair conteúdo real de PDFs de Relatórios ESG / Gestão via pypdf (até 24 páginas prioritárias)
    for pdf_url in pdf_candidates[:3]:
        if pdf_url in seen_urls or len(found) >= max_items:
            break
        pdf_text = extract_pdf_text_from_url(pdf_url, max_bytes=12 * 1024 * 1024, max_pages=24, timeout=timeout + 3)
        if not pdf_text:
            continue
        low_pdf = pdf_text.lower()
        matched_gaps = [lbl for lbl, kws in ESG_GAP_PATTERNS if any(k in low_pdf for k in kws)]
        is_mgmt = any(k in f"{pdf_url} {low_pdf[:2500]}".lower() for k in ("gestao", "gestão", "contas", "integrado", "annual"))
        if not matched_gaps and not is_mgmt:
            continue

        filename = urllib.parse.unquote(pdf_url.split("/")[-1].split("?")[0])[:70]
        from .enrichment import validate_pt_company_identity_and_domain
        ok_pdf_id, _ = validate_pt_company_identity_and_domain(
            company_name, pdf_url, page_text=pdf_text[:2000], title=filename
        )
        if not ok_pdf_id:
            continue
        sig_type = "Relatório de Gestão" if (is_mgmt and "sustentab" not in pdf_url.lower() and "esg" not in pdf_url.lower()) else "Relatório ESG / Sustentabilidade"
        ev = evaluate_problem_evidence(sig_type, filename or company_name, body_text=pdf_text[:24000], source_url=pdf_url)
        if not ev["has_explicit_problem"]:
            continue

        seen_urls.add(pdf_url)
        gaps_str = "; ".join(matched_gaps) if matched_gaps else ev["problem_category"]
        found.append({
            "signal_type": sig_type,
            "source_name": f"PDF Corporativo ({domain or _extract_domain(pdf_url) or 'web'})",
            "title": f"PDF {'Relatório de Gestão' if sig_type == 'Relatório de Gestão' else 'Relatório ESG/Sustentabilidade'}: {filename or company_name}",
            "excerpt": f"Extração PDF ({gaps_str}). Evidência: {ev['evidence_quote']}",
            "body_text": ev["evidence_quote"],
            "problem_category": ev["problem_category"],
            "problem_summary": ev["problem_summary"],
            "source_url": pdf_url,
        })

    return found


class BCSDPortugalESGConnector:
    """
    Diretório oficial do BCSD Portugal (Business Council for Sustainable Development):
    empresas portuguesas com reporte ESG/CSRD e metas públicas de sustentabilidade.
    """

    SOURCE_NAME = "BCSD Portugal (Membros ESG & Sustentabilidade)"
    SECTORS = ["industria", "floresta", "retalho", "construcao", "agua-residuos-e-energia", "agricultura"]

    @staticmethod
    def _is_relevant_industrial_member(company: str, bcsd_sector: str, desc: str) -> bool:
        combo = f"{company} {bcsd_sector} {desc}".lower()
        if any(ex in combo for ex in BCSD_EXCLUDE_PHRASES):
            # Permitir exceção apenas se houver sinal forte químico/materiais/embalagem
            if not any(k in combo for k in ("químic", "plástic", "embalag", "polímer", "papel", "resina", "adesiv")):
                return False
        return any(inc in combo for inc in BCSD_INCLUDE_KEYWORDS)

    def fetch_signals(self, max_items: int = 45) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        signals: List[Dict[str, Any]] = []
        seen_names = set()
        errors = 0

        for sec_slug in self.SECTORS:
            url = f"https://bcsdportugal.org/membros/?membros_setor={sec_slug}"
            try:
                resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=9)
                if resp.status_code != 200:
                    errors += 1
                    continue
                soup = BeautifulSoup(resp.text, "html.parser")
                for card in soup.select("a.bcsd-membros__card"):
                    name = (card.get("data-title") or "").strip()
                    bcsd_sector = (card.get("data-setor") or "").strip()
                    dimensao = (card.get("data-dimensao") or "Grande empresa").strip()
                    desc = (card.get("data-descricao") or "").strip()
                    website = _normalize_url(card.get("data-website") or "")
                    profile_url = (card.get("href") or url).strip()

                    if not name or name.lower() in seen_names:
                        continue
                    from .classifier import is_non_client_entity
                    if is_non_client_entity(name, f"{bcsd_sector} {desc} {website}"):
                        continue
                    if not self._is_relevant_industrial_member(name, bcsd_sector, desc):
                        continue

                    seen_names.add(name.lower())
                    # Enquadrar retalho/agroindustrial sob Embalagens & Plásticos (PPWR) se aplicável
                    sector_hint = ""
                    low_combo = f"{name} {desc}".lower()
                    if any(k in low_combo for k in ("embalag", "bebida", "cerveja", "café", "lácteo", "retalho", "distribuição", "plástic", "vaso")):
                        sector_hint = "Embalagens & Plásticos"

                    signals.append({
                        "signal_type": "Relatório ESG / Sustentabilidade",
                        "source_name": self.SOURCE_NAME,
                        "company_name": name,
                        "city": "Portugal",
                        "website": website,
                        "size_employees": dimensao,
                        "title": f"Membro BCSD Portugal ({bcsd_sector} • {dimensao}) — Compromisso ESG/CSRD",
                        "excerpt": f"Compromisso ESG BCSD ({bcsd_sector}): {desc[:240]}",
                        "source_url": profile_url,
                        "sector_hint": sector_hint,
                        "is_directory_candidate": True,
                    })
                    if len(signals) >= max_items:
                        break
            except Exception:
                errors += 1
            if len(signals) >= max_items:
                break

        status = "ok" if signals or errors < len(self.SECTORS) else "error"
        return signals, {"source": self.SOURCE_NAME, "status": status, "count": len(signals)}


class APIPPlasticsPTConnector:
    """
    Associação Portuguesa da Indústria de Plásticos (APIP):
    produtores e recicladores industriais em Portugal diretamente abrangidos pelo regulamento PPWR.
    """

    SOURCE_NAME = "APIP (Indústria Portuguesa de Plásticos & Embalagem)"
    URL = "https://www.apip.pt/pt/associados"

    EXCLUDE_NON_PT_OR_NOISE = (
        "aimplas",
        "ficha hidden",
        "apip",
        "universidade",
        "instituto tecnológico",
    )

    def fetch_signals(self, max_items: int = 85) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        signals: List[Dict[str, Any]] = []
        seen = set()
        try:
            resp = requests.get(self.URL, headers={"User-Agent": USER_AGENT}, timeout=10)
            if resp.status_code != 200:
                return [], {"source": self.SOURCE_NAME, "status": f"http_{resp.status_code}", "count": 0}
            soup = BeautifulSoup(resp.text, "html.parser")
            for img in soup.select("img[alt]"):
                name = re.sub(r"\s+", " ", (img.get("alt") or "")).strip()
                if not name or len(name) < 3:
                    continue
                low = name.lower()
                if any(bad in low for bad in self.EXCLUDE_NON_PT_OR_NOISE):
                    continue
                if low in seen:
                    continue
                parent_a = img.find_parent("a")
                raw_href = (parent_a.get("href") or "").strip() if parent_a else ""
                if raw_href.lower().endswith(".pdf") or "/content/" in raw_href.lower():
                    raw_href = ""
                from .classifier import is_non_client_entity
                if is_non_client_entity(name, raw_href):
                    continue
                website = _normalize_url(raw_href)

                seen.add(low)
                signals.append({
                    "signal_type": "Associação Setorial (PPWR)",
                    "source_name": self.SOURCE_NAME,
                    "company_name": name,
                    "city": "Portugal",
                    "website": website,
                    "size_employees": "Indústria PT (APIP)",
                    "title": f"Associado APIP: {name} — Indústria de Plásticos / Embalagens PT",
                    "excerpt": (
                        f"Transformador/produtor associado da APIP ({name}), exposto às metas obrigatórias "
                        "do regulamento europeu PPWR (conteúdo reciclado PCR, Design for Recycling e eco-modulação)."
                    ),
                    "source_url": website or self.URL,
                    "sector_hint": "Embalagens & Plásticos",
                    "is_directory_candidate": True,
                })
                if len(signals) >= max_items:
                    break
            return signals, {"source": self.SOURCE_NAME, "status": "ok", "count": len(signals)}
        except Exception as exc:
            return [], {"source": self.SOURCE_NAME, "status": "error", "count": 0, "message": str(exc)[:90]}


class COTECInovacaoPTConnector:
    """
    COTEC Portugal (Associados): empresas inovadoras portuguesas filtradas estritamente
    para setores industriais e de materiais alinhados com a Science 351.
    """

    SOURCE_NAME = "COTEC Portugal (Empresas Inovadoras & I&D)"
    URL = "https://cotecportugal.pt/pt/quem-somos/associados/"

    def fetch_signals(self, max_items: int = 35) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        signals: List[Dict[str, Any]] = []
        seen = set()
        try:
            resp = requests.get(self.URL, headers={"User-Agent": USER_AGENT}, timeout=10)
            if resp.status_code != 200:
                return [], {"source": self.SOURCE_NAME, "status": f"http_{resp.status_code}", "count": 0}
            soup = BeautifulSoup(resp.text, "html.parser")
            for el in soup.select("h2, h3, h4, .elementor-heading-title, .entry-title"):
                name = re.sub(r"[\ufffc\s]+", " ", el.get_text(" ", strip=True)).strip()
                if not name or len(name) < 4 or len(name) > 75:
                    continue
                low = name.lower()
                if low in seen:
                    continue
                from .classifier import is_non_client_entity
                if is_non_client_entity(name):
                    continue
                if any(noise in low for noise in ("associados", "cotec", "banco", "seguros", "consulting", "software", "advogados", "energia", "telecom")):
                    continue

                matched_sector = next((sec for kw, sec in COTEC_SECTOR_HINTS if kw in low), "")
                if not matched_sector:
                    continue

                seen.add(low)
                signals.append({
                    "signal_type": "Inovação COTEC PT",
                    "source_name": self.SOURCE_NAME,
                    "company_name": name,
                    "city": "Portugal",
                    "website": "",
                    "size_employees": "Associado COTEC (I&D PT)",
                    "title": f"Associado COTEC Portugal ({matched_sector}): {name}",
                    "excerpt": f"Empresa portuguesa membro da rede de inovação COTEC Portugal com perfil industrial em {matched_sector}.",
                    "source_url": self.URL,
                    "sector_hint": matched_sector,
                    "is_directory_candidate": True,
                })
                if len(signals) >= max_items:
                    break
            return signals, {"source": self.SOURCE_NAME, "status": "ok", "count": len(signals)}
        except Exception as exc:
            return [], {"source": self.SOURCE_NAME, "status": "error", "count": 0, "message": str(exc)[:90]}


class PactoPlasticosAndEsgNewsConnector:
    """
    Pesquisa notícias e documentos públicos focados em:
    - Relatórios de Sustentabilidade & ESG / CSRD em Portugal
    - Relatórios de Gestão e Contas com planos de investimento / inovação
    - 5.º Relatório de Progresso do Pacto Português para os Plásticos (PDF real via pypdf)
    """

    SOURCE_NAME = "Relatórios ESG, Gestão & Pacto Plásticos PT"
    PPP_PDF_URL = "https://pactoplasticos.pt/docs/5_Relatorio_Progresso_PPP.pdf"

    QUERIES = [
        ('"relatorio de sustentabilidade" ("pfas" OR "revestimentos" OR "bioplasticos" OR "efluentes") industria Portugal', "Relatório ESG / Sustentabilidade"),
        ('"relatorio de gestao" ("substituicao de" OR "materias-primas" OR "formulacao" OR "SIFIDE" OR "Portugal 2030") industria Portugal', "Relatório de Gestão"),
        ('("alternativa ao plastico" OR "revestimentos" OR "cortica" OR "compositos" OR "subprodutos") ("novo material" OR PPWR OR reciclagem) empresa Portugal', "Relatório ESG / Sustentabilidade"),
        ('("cosmetica" OR "detergentes" OR "tintas" OR "adesivos" OR "calcado") ("formulacao" OR "tensioativos" OR "biodegradavel") Portugal', "Relatório ESG / Sustentabilidade"),
    ]

    SERPER_PDF_QUERIES = [
        ('site:.pt filetype:pdf "relatório de sustentabilidade" ("embalagens" OR "plástico" OR "PFAS" OR "bioplásticos" OR "cortiça" OR "efluentes") -banco -bank -seguro', "Relatório ESG / Sustentabilidade"),
        ('site:.pt filetype:pdf "relatório de sustentabilidade" ("substituição" OR "revestimento" OR "barreira" OR "polímeros" OR "subprodutos") ("indústria" OR "fábrica" OR "grupo") -banco -bank -seguro', "Relatório ESG / Sustentabilidade"),
        ('site:.pt filetype:pdf "relatório de gestão" ("SIFIDE" OR "Portugal 2030" OR "Compete 2030" OR "efluentes" OR "matérias-primas" OR "formulação") -banco -bank -seguro', "Relatório de Gestão"),
        ('site:.pt filetype:pdf ("sustainability report" OR "relatório integrado") Portugal ("packaging" OR "PFAS" OR "wastewater" OR "polymers" OR "coatings") -banco -bank -seguro', "Relatório ESG / Sustentabilidade"),
    ]

    NON_CORP_PDF_DOMAINS = (
        "gov.pt", ".edu", "up.pt", "uc.pt", "ua.pt", "ul.pt", "uminho.pt", "ipn.pt", "cm-", "mun-",
        "europa.eu", "apambiente.pt", "dgeg.pt", "cmvm.pt", "bportugal.pt", "parlamento.pt",
        "pactoplasticos.pt", "bcsdportugal.org", "apip.pt", "cotecportugal.pt", "lipor.pt",
        "pontoverde.pt", "electrao.pt", "valormed.pt", "citeve.pt", "centimfe.com", "centimfe.pt",
        "inesctec.pt", "piep.pt", "centi.pt", "inegi.pt", "isq.pt", "inl.int",
        "ersch.pt", "ersar.pt", "ine.pt", "dgae.pt", "iapmei.pt", "fct.pt",
        "banco", "montepio", "millennium", "santander", "cgd.pt", "novobanco", "seguros",
    )

    @staticmethod
    def _infer_pdf_company(domain: str, title: str, pdf_text: str, pdf_url: str = "") -> str:
        from .classifier import KNOWN_PT_INDUSTRIAL_COMPANIES, is_non_client_entity
        from .enrichment import validate_pt_company_identity_and_domain

        hay = f"{title} {domain} {pdf_text[:1500]}".lower()
        if any(fin in domain.lower() or fin in title.lower() for fin in ("banco", "bank", "seguro", "insurance")):
            return ""
        for cname, _, _ in KNOWN_PT_INDUSTRIAL_COMPANIES:
            if re.search(rf"(?<![a-z0-9]){re.escape(cname.lower())}(?![a-z0-9])", hay):
                if is_non_client_entity(cname, f"{title} {domain}"):
                    continue
                ok_id, _ = validate_pt_company_identity_and_domain(
                    cname, pdf_url or f"https://{domain}", page_text=pdf_text[:2000], title=title
                )
                if ok_id:
                    return cname
        for source_text in (title, pdf_text[:1000]):
            m = re.search(
                r"\b([A-ZÁÉÍÓÚÂÊÔÃÕÇ][A-Za-zÁÉÍÓÚáéíóúÂÊÔâêôÃÕãõÇç0-9&\-\s]{2,34}?\s(?:S\.?A\.?|Lda\.?|SGPS|Group))\b",
                source_text,
            )
            if m:
                cand = m.group(1).strip(" -–—:")
                bad_terms = ("relatório", "sustentabilidade", "gestão", "portugal", "conselho", "município", "câmara", "associação", "banco", "seguros", "instituto", "universidade")
                if len(cand) >= 4 and not any(b in cand.lower() for b in bad_terms) and not is_non_client_entity(cand, f"{title} {domain}"):
                    ok_id, _ = validate_pt_company_identity_and_domain(
                        cand, pdf_url or f"https://{domain}", page_text=pdf_text[:2000], title=title
                    )
                    if ok_id:
                        return cand
        dom_root = domain.split(".")[0].replace("-", " ").strip()
        skip_roots = ("publico", "observador", "jornal", "eco", "sapo", "noticias", "ambiente", "apambiente", "ersar", "zero", "banco", "seguros")
        if len(dom_root) >= 4 and not any(s in dom_root.lower() for s in skip_roots):
            cand_dom = dom_root.title()
            if not is_non_client_entity(cand_dom, f"{title} {domain}"):
                return cand_dom
        return ""

    def fetch_signals(self, max_per_query: int = 8) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        signals: List[Dict[str, Any]] = []
        seen_urls = set()

        # 1. RSS Google News PT focado em Relatórios ESG / Gestão / Sustentabilidade (apenas empresas industriais PT reais)
        for q, sig_type in self.QUERIES:
            rss_url = f"https://news.google.com/rss/search?q={urllib.parse.quote(q)}&hl=pt-PT&gl=PT&ceid=PT:pt-150"
            try:
                resp = requests.get(rss_url, headers={"User-Agent": USER_AGENT}, timeout=8)
                if resp.status_code != 200 or "<item>" not in resp.text:
                    continue
                root = ET.fromstring(resp.text)
                for item in root.findall("./channel/item")[:max_per_query]:
                    title = (item.findtext("title") or "").strip()
                    link = (item.findtext("link") or "").strip()
                    pub_date = (item.findtext("pubDate") or "").strip()
                    if not title or not link or link in seen_urls:
                        continue
                    seen_urls.add(link)
                    signals.append({
                        "signal_type": sig_type,
                        "source_name": "Imprensa & Reporte ESG/Gestão PT",
                        "company_name": "",
                        "city": "Portugal",
                        "title": title[:160],
                        "excerpt": f"Sinal em {sig_type} ({pub_date[:16]}): {title}"[:280],
                        "source_url": link,
                        "sector_hint": "",
                    })
            except Exception:
                continue

        # 3. Descoberta Ampla em Portugal (site:.pt filetype:pdf) via Serper/CSE com cache SQLite
        pdf_candidates: List[Tuple[str, str, str, str]] = []
        try:
            from .connectors import _serper_or_cse_search

            for sq, sig_type in self.SERPER_PDF_QUERIES:
                hits, mode = _serper_or_cse_search(sq, max_results=6)
                if mode == "no_credentials":
                    break
                for h in hits:
                    lnk = (h.get("link") or "").strip()
                    if not lnk.startswith("http") or lnk in seen_urls:
                        continue
                    dom = _extract_domain(lnk)
                    if not _is_clean_corporate_domain(dom) or any(bad in dom for bad in self.NON_CORP_PDF_DOMAINS):
                        continue
                    seen_urls.add(lnk)
                    pdf_candidates.append((lnk, h.get("title", ""), sig_type, dom))
        except Exception:
            pass

        if pdf_candidates:
            def _inspect_pt_pdf(entry: Tuple[str, str, str, str]) -> Optional[Dict[str, Any]]:
                try:
                    pdf_url, doc_title, sig_type, dom = entry
                    pdf_text = extract_pdf_text_from_url(pdf_url, max_bytes=12 * 1024 * 1024, max_pages=24, timeout=9)
                    if not pdf_text:
                        return None
                    cname = self._infer_pdf_company(dom, doc_title, pdf_text, pdf_url=pdf_url)
                    if not cname:
                        return None
                    from .classifier import is_non_client_entity
                    from .enrichment import validate_pt_company_identity_and_domain
                    if is_non_client_entity(cname, f"{doc_title} {dom} {pdf_text[:1000]}"):
                        return None
                    ok_id, _ = validate_pt_company_identity_and_domain(
                        cname, pdf_url, page_text=pdf_text[:2000], title=doc_title
                    )
                    if not ok_id:
                        return None
                    ev = evaluate_problem_evidence(sig_type, doc_title or cname, body_text=pdf_text[:24000], source_url=pdf_url)
                    if not ev["has_explicit_problem"]:
                        return None
                    return {
                        "signal_type": sig_type,
                        "source_name": f"PDF Corporativo PT ({dom})",
                        "company_name": cname,
                        "city": "Portugal",
                        "website": f"https://www.{dom}" if not dom.startswith("www.") else f"https://{dom}",
                        "title": (doc_title or f"{sig_type} — {cname}")[:160],
                        "excerpt": f"Extração PDF ESG/Gestão ({ev['problem_category']}): {ev['evidence_quote']}"[:300],
                        "body_text": pdf_text[:4000],
                        "problem_category": ev["problem_category"],
                        "problem_summary": ev["problem_summary"],
                        "source_url": pdf_url,
                        "sector_hint": "",
                    }
                except Exception:
                    return None

            with ThreadPoolExecutor(max_workers=6) as pool:
                for res in pool.map(_inspect_pt_pdf, pdf_candidates[:16]):
                    if res:
                        signals.append(res)

        return signals, {"source": self.SOURCE_NAME, "status": "ok", "count": len(signals)}
