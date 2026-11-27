"""
Dossiê de Justificação e Rastreabilidade de Leads (4 Pilares Science 351).

Responde de forma transparente e baseada em evidências reais a:
1. Tipologia / Dimensão / CAE & Regulamento aplicável
2. Notícias na Comunicação Social (Imprensa PT)
3. Anúncios de Emprego & Competências procuradas
4. Relatório ESG / Sustentabilidade (lacunas CSRD/Ecodesign/PPWR/REACH) & I&D
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import re
from typing import Any, Dict, List, Optional
import urllib.parse
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup
import requests

from db_core import get_db_connection
from scientific_engine.config import DB_PATH

from .enrichment import _company_matches_affiliation
from .esg_reports import discover_company_esg_and_management_reports
from .pain_maturity import (
    PAIN_MATURITY_EXPLICIT,
    PAIN_MATURITY_RD_ACTIVE,
    PAIN_MATURITY_REGULATORY,
    classify_lead_pain_maturity,
    get_commercial_approach_profile,
)
from .problem_detector import (
    evaluate_problem_evidence,
    is_achievement_or_self_promo_signal,
    is_boilerplate_or_non_technical_signal,
    is_noisy_market_signal,
    validate_rd_project_open_pain,
)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

_GENERIC_SLOGAN_PATTERNS = (
    re.compile(r"encontramos\s+a\s+alternativa\s+sustent[áa]vel\s+para\s+o\s+presente\s+e\s+futuro\.?", re.IGNORECASE),
    re.compile(r"inovando\s+sua\s+vida\s+com\s+[áa]gua\s+pura\s+e\s+sa[úu]de\.?", re.IGNORECASE),
    re.compile(r"conecte-se\s+com\s+um\s+estilo(?:\s+de\s+vida)?[^.]*\.?", re.IGNORECASE),
    re.compile(r"superando\s+as\s+necessidades\s*/?\s*expectativas\s+dos\s+clientes[^.]*\.?", re.IGNORECASE),
    re.compile(r"solu[çc][õo]es\s+sustent[áa]veis\s+para\s+o\s+futuro\.?", re.IGNORECASE),
    re.compile(r"compromisso\s+com\s+o\s+futuro\s+e\s+a\s+excel[êe]ncia\.?", re.IGNORECASE),
)

_FOOTER_NOISE_PATTERNS = (
    # Blocos internos [Sinal Direto: ...] (fechados ou truncados até ao fim)
    re.compile(r"\[Sinal\s+Direto:[^\]]*(?:\]|$)", re.IGNORECASE),
    # Prefixos internos de síntese (suporta parênteses aninhados no nome da empresa)
    re.compile(r"Produto/Atividade\s+real\s*\((?:[^()]|\([^()]*\))*\)\s*:\s*", re.IGNORECASE),
    re.compile(r"Foco\s+I&D\s+Science\s*351\s*:\s*", re.IGNORECASE),
    # Avisos legais de chamadas (completos ou truncados), cookies, privacidade e mapas
    re.compile(r"\(?\s*chamada\s+(?:para\s+(?:a\s+)?)?rede\s+(?:fixa|m[óo]vel)[^.)|;]*(?:\)|\.|$)", re.IGNORECASE),
    re.compile(r"\b(?:pol[íi]tica\s+de\s+(?:privacidade|cookies)|aviso\s+legal|termos\s+e\s+condi[çc][õo]es|todos\s+os\s+direitos\s+reservados|gest[ãa]o\s+de\s+cookies|aceitar\s+cookies|cookies)\b[^.;|—]*", re.IGNORECASE),
    re.compile(r"\b(?:coordenadas\s+gps|ver\s+no\s+mapa|mapa\s+do\s+site|subscrever\s+newsletter)\b[^.;|—]*", re.IGNORECASE),
    # E-mails e URLs
    re.compile(r"\b(?:e-?mail|correio\s+eletr[óo]nico)\s*[:.]?\s*[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", re.IGNORECASE),
    re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    re.compile(r"\b(?:site|website|web)\s*[:.]?\s*(?:https?://\S+|www\.\S+)", re.IGNORECASE),
    re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE),
    # Telefones internacionais (+351, +34, etc., mesmo truncados) e labels Tel./Tlf./Fax
    re.compile(r"(?:\b(?:tel|tlf|telefone|tel[ée]fono|fax|m[óo]vel|chamada)\.?\s*[:.]?\s*)?(?:\+|00)\s*(?:351|34|33|49|44|41|39|1)(?:\s*[\d\s.\-()]{0,18})", re.IGNORECASE),
    re.compile(r"\b(?:tel|tlf|telefone|tel[ée]fono|fax)\.?\s*[:.]?\s*[\d\s.\-()]{2,16}", re.IGNORECASE),
    re.compile(r"\bSede\s*/\s*F[áa]brica\s*:\s*[\d\s]+(?:Fa\b|Fax\b)?", re.IGNORECASE),
    # Labels órfãs deixadas para trás (ex: "E-mail. ; Site.")
    re.compile(r"\b(?:e-?mail|site|website|telefone|tel|tlf|fax|morada|endere[çc]o)\s*[:.]\s*(?=$|[;|—\-])", re.IGNORECASE),
    # Remover texto comercial genérico de incentivos fiscais (pertence apenas à proposta comercial/orçamento)
    re.compile(r"Enquadramento\s+Financeiro\s*&\s*Fiscal[^.]*\.?", re.IGNORECASE),
    re.compile(r"[^.]*(?:entidade\s+acreditada\s+pela\s+ANI|acredita[çc][ãa]o\s+ANI|recuperar\s+at[ée]\s+82[.,]5%|SIFIDE\s*II|Deducciones\s+Fiscales\s+por\s+I\+D\+i|Art\.\s*35\s*LIS)[^.]*\.?", re.IGNORECASE),
)

_TRAILING_DANGLING_WORDS = {
    "de", "da", "do", "das", "dos", "para", "com", "em", "no", "na", "nos", "nas",
    "por", "pelos", "pelas", "e", "ou", "a", "o", "as", "os", "um", "uma", "que",
    "del", "las", "los", "con", "en", "y",
}


def sanitize_technical_evidence(text: str, max_len: int = 340) -> str:
    """Remove dados de contacto (telefones, e-mails, rodapés legais), prefixos `[Sinal Direto: ...]`,
    slogans genéricos e cortes abruptos, devolvendo apenas evidência técnica limpa e legível."""
    raw = (text or "").strip()
    if not raw:
        return ""

    cleaned = raw
    for pat in _FOOTER_NOISE_PATTERNS:
        cleaned = pat.sub(" ", cleaned)
    for pat in _GENERIC_SLOGAN_PATTERNS:
        cleaned = pat.sub(" ", cleaned)

    # Normalizar separadores e deduplicar segmentos repetidos
    raw_segments = re.split(r"\s*(?:—|\||;|\n)+\s*", cleaned)
    kept_segments: List[str] = []
    seen_norm: List[str] = []

    for seg in raw_segments:
        seg = re.sub(r"\s+", " ", seg).strip(" \t\r\n.,;:-–—|·•")
        if len(seg) < 12:
            continue
        # Ignorar segmentos que são apenas códigos/moradas/rótulos sem substância
        if re.fullmatch(r"[\d\s.,:/+\-()]+", seg):
            continue
        seg_norm = re.sub(r"[^a-z0-9áàâãéêíóôõúçñ]+", " ", seg.lower()).strip()
        if not seg_norm or len(seg_norm) < 10:
            continue
        # Evitar duplicação exata ou por prefixo (ex: segmento repetido e truncado)
        is_dup = False
        for idx, prev in enumerate(seen_norm):
            if seg_norm == prev or seg_norm in prev:
                is_dup = True
                break
            if prev in seg_norm:
                kept_segments[idx] = seg
                seen_norm[idx] = seg_norm
                is_dup = True
                break
        if not is_dup:
            kept_segments.append(seg)
            seen_norm.append(seg_norm)

    result = ". ".join(kept_segments)
    result = re.sub(r"\.{2,}", ".", result)
    result = re.sub(r"\s+([.,;:])", r"\1", result)
    result = re.sub(r"\s+", " ", result).strip(" \t\r\n,;:-–—|·•")
    if not result:
        return ""

    # Se o texto exceder max_len, cortar numa fronteira de frase ou palavra inteira
    if len(result) > max_len:
        cut = result[:max_len]
        last_dot = cut.rfind(".")
        if last_dot >= int(max_len * 0.55):
            result = cut[: last_dot + 1].strip()
        else:
            result = cut.rsplit(" ", 1)[0].rstrip(" ,;:-–—")

    # Corrigir preposições/artigos soltos no fim (sinal de truncagem anterior na BD)
    words = result.rstrip(".").split()
    while len(words) > 4 and words[-1].lower().strip(".,;:-") in _TRAILING_DANGLING_WORDS:
        words.pop()
    result = " ".join(words).rstrip(" ,;:-–—")

    if result and result[-1] not in ".!?":
        result += "."
    return result


def _build_technical_candidate_narrative(
    lead: Dict[str, Any],
    esg_items: List[Dict[str, Any]],
    rd_items: List[Dict[str, Any]],
    job_items: List[Dict[str, Any]],
    news_items: List[Dict[str, Any]],
    patent_items: Optional[List[Dict[str, Any]]] = None,
    rd_project_names: Optional[List[str]] = None,
) -> str:
    """Gera a Narrativa Principal focada exclusivamente no contexto técnico e industrial da empresa:
    1) atividade industrial e substrato/material;
    2) pressão regulatória aplicável;
    3) evidências concretas encontradas nos 4 pilares (explicitando nomes reais dos projetos, sem argumento fiscal)."""
    company = (lead.get("company_name") or "A empresa").strip()
    sector = (lead.get("sector") or "indústria transformadora").strip()
    directive = (lead.get("primary_directive") or "PPWR / REACH").strip()
    deadline = (lead.get("regulatory_deadline") or "").strip()
    substrate = sanitize_technical_evidence(str(lead.get("substrate_material") or ""), max_len=140).rstrip(".")

    subject_clause = f"no setor de {sector}"
    if substrate:
        subject_clause += f" (substrato/matriz: {substrate})"

    reg_clause = f"sob pressão regulatória associada a {directive}"
    if deadline:
        reg_clause += f" ({deadline})"

    evidence_parts: List[str] = []
    if rd_project_names:
        evidence_parts.append("consórcios/projetos I&D (" + ", ".join(rd_project_names[:3]) + ")")
    elif rd_items:
        evidence_parts.append(f"{len(rd_items)} projeto(s)/consórcio(s) de I&D com dor técnica aberta")
    if esg_items:
        evidence_parts.append(f"{len(esg_items)} lacuna(s)/meta(s) em relatórios ESG/EINF")
    if job_items:
        evidence_parts.append(f"{len(job_items)} vaga(s) técnica(s) de engenharia/I&D")
    if patent_items:
        evidence_parts.append(f"{len(patent_items)} patente(s) industrial(is)")
    if news_items:
        evidence_parts.append(f"{len(news_items)} notícia(s) industrial(is)")

    if evidence_parts:
        ev_sentence = "Evidências técnicas validadas nos pilares: " + ", ".join(evidence_parts) + "."
    else:
        cae_desc = (lead.get("cae_description") or "").strip()
        if cae_desc:
            ev_sentence = f"Enquadramento industrial confirmado pela atividade principal ({cae_desc[:110]})."
        else:
            ev_sentence = "Enquadramento industrial confirmado pela tipologia produtiva e requisitos técnicos do setor."

    return f"{company} opera {subject_clause}, {reg_clause}. {ev_sentence}"


def _build_regulatory_rationale(lead: Dict[str, Any]) -> Dict[str, Any]:
    cae = (lead.get("cae") or "").strip()
    cae_desc = (lead.get("cae_description") or "").strip()
    size = (lead.get("size_employees") or "Indústria PT").strip()
    directive = (lead.get("primary_directive") or "PPWR").strip()
    trigger = (lead.get("regulatory_trigger") or "").strip()
    deadline = (lead.get("regulatory_deadline") or "2026–2030").strip()
    substrate = (lead.get("substrate_material") or "").strip()

    size_low = size.lower()
    is_large_enterprise = any(tok in size_low for tok in ("500+", "1000+", "250+", "grande"))
    is_institution = "instituição" in size_low or "pública" in size_low

    if is_institution:
        typology_note = (
            f"Entidade não-cliente / institucional ('{size}'): universidades, centros tecnológicos, CoLABs, associações e distribuidores "
            f"não devem entrar como leads comerciais (0 pontos de score; apenas parceiros de consórcio sob {directive}). "
            f"Mera tipologia/CAE sem evidência técnica específica NÃO constitui lead."
        )
    elif is_large_enterprise:
        typology_note = (
            f"Enquadramento setorial ({size} colaboradores, CAE {cae or 'N/D'}): contexto informativo ({directive}). "
            "Regra Signal-First: 0 pontos de score sem prova técnica na empresa — por si só, este enquadramento NÃO constitui lead nem gera desafios por CAE."
        )
    else:
        typology_note = (
            f"Enquadramento setorial (CAE {cae or 'N/D'}: {cae_desc or 'setor transformador'}, substrato {substrate or 'materiais industriais'}). "
            "Regra Signal-First: 0 pontos de score isolados (NÃO constitui lead sem evidência técnica específica na empresa)."
        )

    summary = f"Contexto legal complementar (0 pts isolados): {directive or 'Signal-First'} (CAE {cae or 'N/D'})"

    return {
        "active": True,
        "was_primary_creation_reason": False,
        "directive": directive,
        "deadline": deadline,
        "cae": cae,
        "cae_description": cae_desc,
        "size_employees": size,
        "summary": summary,
        "explanation": f"{typology_note} Risco aplicável: {trigger}" if trigger else typology_note,
    }


def _fetch_company_news_signals(company_name: str, max_items: int = 4) -> List[Dict[str, Any]]:
    found: List[Dict[str, Any]] = []
    q = (
        f'"{company_name}" (PFAS OR "novos materiais" OR formulação OR polímeros OR revestimentos '
        'OR efluentes OR coima OR multa OR substituir OR resíduos OR reciclagem OR SIFIDE OR "Portugal 2030")'
    )
    url = f"https://news.google.com/rss/search?q={urllib.parse.quote(q)}&hl=pt-PT&gl=PT&ceid=PT:pt-150"
    try:
        resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=7)
        if resp.status_code != 200 or "<item>" not in resp.text:
            return found
        root = ET.fromstring(resp.text)
        for item in root.findall("./channel/item"):
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            pub_date = (item.findtext("pubDate") or "").strip()
            if not title or not link:
                continue
            if not _company_matches_affiliation(company_name, title):
                continue
            ev = evaluate_problem_evidence("Imprensa PT", title, excerpt=title, source_url=link)
            if not ev["has_explicit_problem"]:
                continue
            found.append({
                "signal_type": "Imprensa PT",
                "source_name": "Google News PT (Imprensa Setorial)",
                "title": title[:180],
                "excerpt": f"{ev['problem_category']} ({pub_date[:16]}): {ev['evidence_quote']}"[:280],
                "source_url": link,
            })
            if len(found) >= max_items:
                break
    except Exception:
        pass
    return found


def _fetch_company_esg_signals(company_name: str, website: str = "", max_items: int = 3) -> List[Dict[str, Any]]:
    # 1. Pesquisar páginas e PDFs de Relatórios ESG / Sustentabilidade / Gestão no website corporativo
    found = discover_company_esg_and_management_reports(company_name, website=website, max_items=max_items)
    seen_urls = {f["source_url"] for f in found if f.get("source_url")}

    # 2. Complementar com menções a Relatório de Sustentabilidade / Gestão / ESG / CSRD na imprensa PT
    q_esg = (
        f'"{company_name}" ("relatório de sustentabilidade" OR "relatório de gestão" '
        'OR "sustainability report" OR ESG OR CSRD OR "economia circular" OR descarbonização)'
    )
    rss_url = f"https://news.google.com/rss/search?q={urllib.parse.quote(q_esg)}&hl=pt-PT&gl=PT&ceid=PT:pt-150"
    try:
        resp = requests.get(rss_url, headers={"User-Agent": USER_AGENT}, timeout=6)
        if resp.status_code == 200 and "<item>" in resp.text:
            root = ET.fromstring(resp.text)
            for item in root.findall("./channel/item"):
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                if not title or not link or link in seen_urls:
                    continue
                if not _company_matches_affiliation(company_name, title):
                    continue
                is_mgmt = "gestão" in title.lower() or "contas" in title.lower()
                sig_type = "Relatório de Gestão" if is_mgmt else "Relatório ESG / Sustentabilidade"
                ev = evaluate_problem_evidence(sig_type, title, excerpt=title, source_url=link)
                if not ev["has_explicit_problem"]:
                    continue
                seen_urls.add(link)
                found.append({
                    "signal_type": sig_type,
                    "source_name": "Comunicação ESG / Imprensa PT",
                    "title": title[:180],
                    "excerpt": f"{ev['problem_category']}: {ev['evidence_quote']}"[:280],
                    "source_url": link,
                })
                if len(found) >= max_items:
                    break
    except Exception:
        pass

    return found


def ensure_benchmark_origin_signal(lead_id: int, lead: Optional[Dict[str, Any]] = None, db_path: str = DB_PATH) -> None:
    """Garante que leads benchmark têm registo explícito de origem em `lead_signals`."""
    conn = get_db_connection(db_path)
    c = conn.cursor()
    if lead is None:
        c.execute("SELECT * FROM leads WHERE id = ?", (lead_id,))
        row = c.fetchone()
        if not row:
            conn.close()
            return
        lead = dict(row)

    origin = (lead.get("signal_origin") or "Benchmark Regulatório").strip()
    if origin != "Benchmark Regulatório":
        conn.close()
        return

    c.execute(
        "SELECT COUNT(*) FROM lead_signals WHERE lead_id = ? AND signal_type = 'Benchmark Regulatório'",
        (lead_id,),
    )
    exists = c.fetchone()[0] > 0
    if not exists:
        now = lead.get("created_at") or datetime.now(timezone.utc).isoformat()
        title = (
            f"Enquadramento Legal {lead.get('primary_directive', 'PPWR')} "
            f"(CAE {lead.get('cae') or 'N/D'} • {lead.get('size_employees') or 'Indústria PT'})"
        )
        excerpt = (
            f"Selecionada pelo enquadramento da tipologia/CAE ({lead.get('cae_description') or 'Indústria PT'}) "
            f"sob a diretiva {lead.get('primary_directive')} (prazo {lead.get('regulatory_deadline')}). "
            f"{lead.get('regulatory_trigger') or ''}"
        ).strip()
        try:
            c.execute(
                """
                INSERT OR IGNORE INTO lead_signals (
                    lead_id, signal_type, source_name, title, excerpt, source_url, detected_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    lead_id,
                    "Benchmark Regulatório",
                    "Motor Regulatório Science 351 (CAE & Diretivas UE)",
                    title[:180],
                    excerpt[:320],
                    lead.get("website") or "",
                    now,
                ),
            )
            conn.commit()
        except Exception:
            pass
    conn.close()


def refresh_lead_origin_evidence(lead_id: int, db_path: str = DB_PATH) -> Dict[str, Any]:
    """
    Pesquisa ativamente na comunicação social (Google News PT) e em relatórios/páginas ESG
    evidências complementares para explicar por que a empresa é candidata.
    """
    conn = get_db_connection(db_path)
    c = conn.cursor()
    c.execute("SELECT * FROM leads WHERE id = ?", (lead_id,))
    row = c.fetchone()
    conn.close()
    if not row:
        return {"error": "Lead não encontrada"}

    lead = dict(row)
    ensure_benchmark_origin_signal(lead_id, lead=lead, db_path=db_path)

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_news = pool.submit(_fetch_company_news_signals, lead["company_name"], 4)
        f_esg = pool.submit(_fetch_company_esg_signals, lead["company_name"], lead.get("website") or "", 3)
        new_signals = f_news.result() + f_esg.result()

    now = datetime.now(timezone.utc).isoformat()
    inserted = 0
    conn = get_db_connection(db_path)
    c = conn.cursor()
    for sig in new_signals:
        noisy, _ = is_noisy_market_signal(
            sig.get("signal_type", ""),
            sig.get("title", ""),
            excerpt=sig.get("excerpt", ""),
            source_url=sig.get("source_url", ""),
            source_name=sig.get("source_name", ""),
        )
        if noisy:
            continue
        try:
            c.execute(
                """
                INSERT OR IGNORE INTO lead_signals (
                    lead_id, signal_type, source_name, title, excerpt, source_url, detected_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    lead_id,
                    sig["signal_type"],
                    sig["source_name"],
                    sig["title"],
                    sig["excerpt"],
                    sig["source_url"],
                    now,
                ),
            )
            if c.rowcount > 0:
                inserted += 1
        except Exception:
            continue
    conn.commit()
    conn.close()

    dossier = build_lead_qualification_dossier(lead_id, db_path=db_path)
    dossier["newly_attached_signals"] = inserted
    return dossier


_KNOWN_CONSORTIA_CATALOG = (
    ("textended", "tExtended (CORDIS UE — Circularidade Têxtil)"),
    ("texp@ct", "TEXP@CT (PRR — Pacto de Inovação Têxtil)"),
    ("bioshoes4all", "BioShoes4All (PRR — Bioeconomia & Calçado)"),
    ("from fossil to forest", "From Fossil to Forest (PRR — Embalagem Celulósica)"),
    ("bioeconomia azul", "Pacto da Bioeconomia Azul (PRR)"),
    ("be.neutral", "Be.Neutral (PRR — Mobilidade & Materiais)"),
    ("greenauto", "GreenAuto (PRR — Materiais Automóvel)"),
    ("agenda lusitano", "Agenda Lusitano (PRR)"),
)


def _infer_chemical_bottleneck(
    lead: Dict[str, Any],
    detected_consortia: List[str],
    signal_corpus: str,
) -> str:
    """Traduz projetos UE/PRR e setor da empresa no gargalo químico/industrial real implícito."""
    tech_challenge = (lead.get("technical_challenge") or "").strip()
    substrate = (lead.get("substrate_material") or "").strip()
    sector = (lead.get("sector") or "").strip()
    corpus_low = f"{tech_challenge} {substrate} {sector} {signal_corpus}".lower()

    if any(k in corpus_low for k in ("textended", "texp@ct", "lamina", "têxtil", "textil", "bioshoes4all", "espuma", "pu ", "poliu")):
        base_bottleneck = (
            "Mesmo com participação em projetos UE/PRR, subsiste o gargalo químico crítico na fábrica: "
            "separação e reciclabilidade de laminados multimaterial (ex.: PET/PU, espuma/têxtil), "
            "formulação de adesivos termoplásticos ou bio-based sem COVs/isocianatos e adaptação reológica à linha industrial existente."
        )
    elif any(k in corpus_low for k in ("from fossil to forest", "celul", "papel", "cartão", "pfas", "barreira")):
        base_bottleneck = (
            "O projeto de consórcio valida a pressão para substituir barreiras fluoradas (PFAS) ou revestimentos plásticos "
            "em substratos celulósicos; o gargalo real está na formulação de dispersões barreira repolpáveis com resistência a óleos/humidade em alta velocidade de revestimento."
        )
    elif any(k in corpus_low for k in ("pcr", "ppwr", "polímer", "plástic", "filme", "embalag")):
        base_bottleneck = (
            "Subsiste o gargalo de compatibilização química de resina reciclada pós-consumo (PCR) e estruturas monomaterial: "
            "evitar perda de resistência mecânica, delaminação ou defeitos óticos durante extrusão e selagem térmica."
        )
    elif any(k in corpus_low for k in ("solvente", "tinta", "verniz", "adesiv", "resina", "cov", "cosmétic", "tensioativ", "detergent")):
        base_bottleneck = (
            "O desafio químico central é a reformulação sem solventes/COVs ou ingredientes restritos (REACH/microplásticos), "
            "mantendo estabilidade de emulsão, tempo de cura e aderência interfacial em escala industrial."
        )
    elif any(k in corpus_low for k in ("borracha", "elastóm", "calçado", "sola", "cortiça", "compósit")):
        base_bottleneck = (
            "O gargalo de produção reside na compatibilização interfacial entre matrizes elastoméricas/recicladas (EVA, TPU, borracha, cortiça), "
            "otimização de agentes de reticulação e redução de refugo na moldação."
        )
    else:
        base_bottleneck = (
            "O sinal técnico evidencia desafios abertos de reformulação química, compatibilização de matérias-primas "
            "sustentáveis e validação laboratorial/piloto antes de estabilização na linha fabril."
        )

    return base_bottleneck


def build_opportunity_diagnosis(
    lead: Dict[str, Any],
    clean_signals: List[Dict[str, Any]],
    problem_summary: str = "",
) -> Dict[str, Any]:
    """
    Gera o bloco 'Diagnóstico de Oportunidade & Ângulo Science 351'.

    Nunca trata participação em projetos UE (CORDIS) ou PRR como problema resolvido:
    explica o gargalo químico/industrial implícito e por que razão a Science 351 é necessária
    (TRL 4->7, PI 100% exclusiva fora do consórcio e otimização fiscal SIFIDE II até 82,5%).
    """
    detected_consortia: List[str] = []
    seen_labels = set()

    def _add_label(label: str) -> None:
        clean = label.strip()
        if clean and clean.lower() not in seen_labels:
            seen_labels.add(clean.lower())
            detected_consortia.append(clean)

    corpus_parts = [
        problem_summary,
        lead.get("technical_challenge") or "",
        lead.get("raw_evidence") or "",
    ]
    for s in clean_signals:
        st = (s.get("signal_type") or "").strip()
        src = (s.get("source_name") or "").strip()
        ttl = (s.get("title") or "").strip()
        exc = (s.get("excerpt") or "").strip()
        txt = f"{st} {src} {ttl} {exc}"
        corpus_parts.append(txt)
        low = txt.lower()

        for key, label in _KNOWN_CONSORTIA_CATALOG:
            if key in low:
                _add_label(label)

        if st == "CORDIS I&D" and not any(k in low for k, _ in _KNOWN_CONSORTIA_CATALOG):
            _add_label(f"{ttl[:60]} (CORDIS UE)")
        elif st == "Projeto I&D PT" and not any(k in low for k, _ in _KNOWN_CONSORTIA_CATALOG):
            if "prr" in low or "plano de recuperação" in low:
                _add_label(f"{ttl[:55]} (PRR)")
            elif "compete" in low:
                _add_label(f"{ttl[:55]} (Compete 2030)")
            elif "portugal 2030" in low or "pt2030" in low:
                _add_label(f"{ttl[:55]} (Portugal 2030)")
            else:
                _add_label(f"{ttl[:55]} (Projeto I&D PT)")
        elif st == "Ecossistema PT (Lista Oficial)":
            if "prr" in low and not any(k in low for k, _ in _KNOWN_CONSORTIA_CATALOG):
                _add_label(f"{src.replace('Lista Oficial (', '').rstrip(')')[:55]}")
            elif "compete" in low:
                _add_label("Beneficiário Compete 2020 / Portugal 2030")

    signal_corpus = " ".join(corpus_parts)
    low_corpus = signal_corpus.lower()
    if not detected_consortia:
        if "cordis" in low_corpus or "horizon europe" in low_corpus:
            _add_label("Consórcio Europeu CORDIS / Horizon")
        if "plano de recuperação" in low_corpus or re.search(r"\bprr\b", low_corpus):
            _add_label("Agenda Mobilizadora PRR")
        if "compete 2030" in low_corpus or "compete 2020" in low_corpus:
            _add_label("Projeto Cofinanciado Compete")

    has_consortium = bool(detected_consortia)
    chemical_bottleneck = _infer_chemical_bottleneck(lead, detected_consortia, signal_corpus)

    why_science351_pillars = [
        {
            "title": "Aceleração de Scale-up Industrial (TRL 4→7)",
            "detail": (
                "Consórcios UE/PRR produzem provas de conceito laboratoriais lentas (TRL 3–4); a Science 351 executa "
                "reformulação aplicada, otimização reológica e adaptação direta à linha fabril da empresa em semanas."
            ),
        },
        {
            "title": "Propriedade Intelectual 100% Exclusiva do Cliente",
            "detail": (
                "Em projetos financiados em consórcio (CORDIS/PRR), os resultados ficam sujeitos a partilha e licenciamento entre parceiros. "
                "A contratação bilateral com a Science 351 garante confidencialidade total e IP 100% exclusiva fora do consórcio."
            ),
        },
        {
            "title": "Validação Laboratorial & Conformidade Regulatória",
            "detail": (
                "Caracterização físico-química, ensaios de desempenho mecânico/barreira e documentação técnica de conformidade "
                "para responder diretamente aos requisitos de PPWR, REACH, ESPR ou ELV em condições reais de produção."
            ),
        },
    ]

    if has_consortium:
        consortia_str = ", ".join(detected_consortia)
        status_note = (
            f"Consórcio(s) de I&D ativo(s) ({consortia_str}) — indica dor técnica/química aberta "
            "e necessidade de apropriação industrial exclusiva."
        )
        narrative = (
            f"A participação em {consortia_str} confirma investimento técnico ativo no tema, mas o projeto em consórcio "
            "não entrega formulação proprietária pronta para linha fabril. "
            f"{chemical_bottleneck} A Science 351 acelera o scale-up (TRL 4→7) com formulação proprietária adaptada à linha industrial."
        )
    else:
        status_note = "Dor técnica/material validada com enquadramento direto para desenvolvimento laboratorial e scale-up (TRL 4→7)."
        narrative = (
            f"{chemical_bottleneck} A Science 351 acelera a passagem do laboratório à linha industrial (TRL 4→7) "
            "com validação experimental dedicada e Propriedade Intelectual 100% exclusiva do cliente."
        )

    return {
        "has_eu_prr_consortium": has_consortium,
        "detected_consortia": detected_consortia,
        "status_note": status_note,
        "chemical_bottleneck": chemical_bottleneck,
        "why_science351_pillars": why_science351_pillars,
        "narrative": narrative,
    }


def build_lead_qualification_dossier(lead_id: int, db_path: str = DB_PATH) -> Dict[str, Any]:
    """Constrói o dossiê completo dos 4 pilares para explicar por que a lead é candidata."""
    conn = get_db_connection(db_path)
    c = conn.cursor()
    c.execute("SELECT * FROM leads WHERE id = ?", (lead_id,))
    row = c.fetchone()
    if not row:
        conn.close()
        return {"error": "Lead não encontrada"}
    lead = dict(row)
    conn.close()

    conn = get_db_connection(db_path)
    c = conn.cursor()
    c.execute(
        "SELECT id, signal_type, source_name, title, excerpt, source_url, detected_at "
        "FROM lead_signals WHERE lead_id = ? ORDER BY id DESC",
        (lead_id,),
    )
    raw_signals = [dict(r) for r in c.fetchall()]
    conn.close()

    # Filtro Anti-Ruído & Anti-Boilerplate: descartar menus de navegação, prémios, perfis LinkedIn /company/ e páginas genéricas
    signals: List[Dict[str, Any]] = []
    for s in raw_signals:
        if is_noisy_market_signal(
            s.get("signal_type") or "",
            s.get("title") or "",
            excerpt=s.get("excerpt") or "",
            source_url=s.get("source_url") or "",
            source_name=s.get("source_name") or "",
        )[0]:
            continue
        if is_boilerplate_or_non_technical_signal(
            s.get("signal_type") or "",
            s.get("source_name") or "",
            s.get("title") or "",
            s.get("excerpt") or "",
            source_url=s.get("source_url") or "",
        )[0]:
            continue
        cleaned_sig = dict(s)
        cleaned_ex = sanitize_technical_evidence(str(s.get("excerpt") or ""), max_len=280)
        if cleaned_ex:
            cleaned_sig["excerpt"] = cleaned_ex
        signals.append(cleaned_sig)

    # Filtrar apenas sinais probatórios que demonstrem um problema/necessidade real
    valid_problem_signals: List[Dict[str, Any]] = []
    for s in signals:
        ev = evaluate_problem_evidence(
            s["signal_type"],
            s["title"],
            excerpt=s.get("excerpt") or "",
            body_text=s.get("excerpt") or "",
            source_url=s.get("source_url") or "",
        )
        if ev["has_explicit_problem"]:
            valid_problem_signals.append(s)

    reg_pillar = _build_regulatory_rationale(lead)
    _rd_program_markers = (
        "textended", "texp@ct", "bioshoes4all", "from fossil to forest",
        "embalagem do futuro", "bioeconomia azul", "greenauto", "agenda lusitano",
        "pacto de inovação", "plano de recuperação", "compete 2030", "portugal 2030",
        "cordis", "horizon europe", "bdns", "cdti", "perte",
    )
    rd_items: List[Dict[str, Any]] = []
    rd_project_names: List[str] = []
    rd_triggering_pains: List[str] = []
    seen_rd_names: set = set()
    for s in signals:
        st_val = s.get("signal_type") or ""
        st_low = st_val.lower()
        t_low = (s.get("title") or "").strip().lower()
        if st_val == "Conta-Alvo Seed PT" or t_low.startswith("atividade industrial (tier"):
            continue
        is_rd_candidate = (
            st_val in (
                "CORDIS I&D",
                "OpenAlex Indústria PT",
                "Projeto I&D PT",
                "Financiamento BDNS / PERTE",
                "Financiamento CDTI / BDNS",
                "Ecossistema ES (BDNS / CDTI Beneficiários ES)",
                "PYME Innovadora (Ministerio Ciencia)",
            )
            or (
                "esg" not in st_low
                and "einf" not in st_low
                and "gestão" not in st_low
                and any(mk in (f"{s.get('source_name') or ''} {s.get('title') or ''} {s.get('excerpt') or ''}").lower() for mk in _rd_program_markers)
            )
        )
        if not is_rd_candidate:
            continue
        ok_rd, proj_name, pain_text = validate_rd_project_open_pain(
            st_val,
            s.get("source_name") or "",
            s.get("title") or "",
            s.get("excerpt") or "",
            lead_sector=lead.get("sector") or "",
            lead_directive=lead.get("primary_directive") or "",
        )
        if not ok_rd:
            continue
        enriched_rd = dict(s)
        enriched_rd["project_display_name"] = proj_name
        enriched_rd["triggering_technical_pain"] = pain_text
        rd_items.append(enriched_rd)
        if proj_name and proj_name.lower() not in seen_rd_names:
            seen_rd_names.add(proj_name.lower())
            rd_project_names.append(proj_name)
        if pain_text and pain_text not in rd_triggering_pains:
            rd_triggering_pains.append(pain_text)

    rd_ids = {s["id"] for s in rd_items}
    news_items = [s for s in valid_problem_signals if s["signal_type"] == "Imprensa PT" and s["id"] not in rd_ids]
    job_items = [s for s in valid_problem_signals if s["signal_type"] in ("Vaga Ativa", "EURAXESS I&D", "BEP Pública")]
    esg_items = [
        s for s in signals
        if any(
            k in (s.get("signal_type") or "").lower()
            for k in ("relatório esg", "relatorio esg", "relatório de gestão", "relatorio de gestao", "einf", "sustentabilidade", "sostenibilidad", "huella de carbono")
        )
        and not is_achievement_or_self_promo_signal(
            s.get("signal_type") or "",
            s.get("source_name") or "",
            s.get("title") or "",
            s.get("excerpt") or "",
        )[0]
    ]

    origin = (lead.get("signal_origin") or "").strip()
    active_pillars: List[str] = ["Contexto Legal"]
    if job_items:
        active_pillars.append("Anúncio de Emprego")
    if news_items:
        active_pillars.append("Comunicação Social")
    if esg_items:
        active_pillars.append("Relatório ESG")
    if rd_items:
        active_pillars.append("Consórcio/I&D")

    raw_problem_summary = (lead.get("problem_summary") or "").strip()
    problem_summary = sanitize_technical_evidence(raw_problem_summary, max_len=320)
    problem_category = (lead.get("problem_category") or "").strip()
    if not problem_summary and valid_problem_signals:
        first = valid_problem_signals[0]
        ev0 = evaluate_problem_evidence(first["signal_type"], first["title"], excerpt=first.get("excerpt") or "")
        problem_summary = sanitize_technical_evidence(
            str(ev0.get("problem_summary") or first.get("excerpt") or first["title"]),
            max_len=320,
        )
        problem_category = ev0.get("problem_category") or first["signal_type"]

    technical_challenge = sanitize_technical_evidence(
        str(lead.get("technical_challenge") or ""),
        max_len=300,
    ) or "substituição química ou desenvolvimento de novos materiais."
    if not problem_summary:
        problem_summary = technical_challenge

    from .classifier import detect_pt_funding_and_outsourcing_trigger

    all_signal_text = " ".join(
        [
            problem_summary,
            technical_challenge,
            *(f"{s.get('title') or ''} {s.get('excerpt') or ''}" for s in signals),
        ]
    )
    funding_info = detect_pt_funding_and_outsourcing_trigger(
        all_signal_text,
        is_job_signal=any((s.get("signal_type") or "") in ("Vaga Ativa", "EURAXESS I&D", "BEP Pública") for s in signals),
    )

    patent_items = [
        s for s in signals
        if "patente" in (s.get("signal_type") or "").lower()
        or "oepm" in (s.get("signal_type") or "").lower()
        or "epo" in (s.get("signal_type") or "").lower()
    ]

    if problem_summary or job_items or esg_items or news_items or rd_items or patent_items:
        primary_story = _build_technical_candidate_narrative(
            lead,
            esg_items=esg_items,
            rd_items=rd_items,
            job_items=job_items,
            news_items=news_items,
            patent_items=patent_items,
            rd_project_names=rd_project_names,
        )
    else:
        primary_story = "Sem evidência explícita de problema por resolver nos documentos atuais (use 'Pesquisar Notícias & ESG')."

    lead_pain_type = (lead.get("tipo_dor_lead") or "").strip()
    if not lead_pain_type:
        lead_pain_type, _ = classify_lead_pain_maturity(lead, signals)
    commercial_approach = get_commercial_approach_profile(
        lead_pain_type,
        company_name=str(lead.get("company_name") or ""),
        directive=str(lead.get("primary_directive") or "PPWR"),
        sector=str(lead.get("sector") or ""),
        language="PT",
    )

    opportunity_diagnosis = build_opportunity_diagnosis(lead, signals, problem_summary=problem_summary)
    if lead_pain_type == PAIN_MATURITY_RD_ACTIVE and isinstance(opportunity_diagnosis, dict):
        opportunity_diagnosis["status_note"] = (
            "I&D Ativo / Histórico: sem assumir dor por resolver — foco em scale-up industrial (TRL 4→7), "
            "redução de custo unitário ou apropriação de PI 100% exclusiva fora do consórcio."
        )
    elif lead_pain_type == PAIN_MATURITY_REGULATORY and isinstance(opportunity_diagnosis, dict):
        opportunity_diagnosis["status_note"] = (
            "Pressão Regulatória: abordagem preventiva focada em auditoria de conformidade e antecipação "
            f"de prazos vinculativos ({lead.get('primary_directive') or 'PPWR / REACH'})."
        )

    p4_triggering_pain = (
        rd_triggering_pains[0]
        if rd_triggering_pains
        else (
            sanitize_technical_evidence(str(esg_items[0].get("excerpt") or ""), max_len=240)
            if esg_items
            else ""
        )
    )
    if rd_project_names and esg_items:
        p4_summary = (
            f"Projetos I&D: {', '.join(rd_project_names[:3])} + {len(esg_items)} evidência(s) ESG/EINF."
        )
    elif rd_project_names:
        p4_summary = f"Projetos / Consórcios I&D ativos: {', '.join(rd_project_names[:3])}."
    elif esg_items:
        p4_summary = f"Lacuna / meta técnica confirmada em Relatório ESG/EINF ({esg_items[0].get('source_name') or esg_items[0].get('signal_type')})."
    else:
        p4_summary = "Sem lacuna ESG ou projeto I&D com dor técnica aberta detetada."

    return {
        "lead_id": lead_id,
        "company_name": lead["company_name"],
        "signal_origin": origin,
        "tipo_dor_lead": lead_pain_type,
        "commercial_approach": commercial_approach,
        "has_explicit_problem": bool(problem_summary or valid_problem_signals or rd_items),
        "problem_category": problem_category,
        "problem_summary": problem_summary,
        "primary_story": primary_story,
        "opportunity_diagnosis": opportunity_diagnosis,
        "financial_trigger": funding_info,
        "active_pillars": active_pillars,
        "pillars": {
            "regulatory_typology": reg_pillar,
            "media_news": {
                "found": len(news_items) > 0,
                "count": len(news_items),
                "was_primary_creation_reason": bool(news_items and (origin == "Imprensa PT" or not (esg_items or job_items or rd_items))),
                "summary": (
                    f"{len(news_items)} notícia(s) com evidência concreta de pressão ambiental, substituição ou desafio."
                    if news_items
                    else "Nenhuma notícia com evidência de problema/necessidade por resolver."
                ),
                "items": news_items,
            },
            "job_postings": {
                "found": len(job_items) > 0,
                "count": len(job_items),
                "was_primary_creation_reason": bool(job_items and origin in ("Vaga Ativa", "EURAXESS I&D", "BEP Pública")),
                "summary": (
                    f"{len(job_items)} vaga(s) técnica(s) cuja descrição evidencia desafio de I&D / substituição / processo."
                    if job_items
                    else "Nenhuma vaga com necessidade técnica/I&D explícita (vagas operacionais de rotina são ignoradas)."
                ),
                "items": job_items,
            },
            "esg_and_rd": {
                "found": len(esg_items) > 0 or len(rd_items) > 0,
                "esg_count": len(esg_items),
                "rd_count": len(rd_items),
                "project_names": rd_project_names,
                "triggering_technical_pain": p4_triggering_pain,
                "was_primary_creation_reason": bool((esg_items or rd_items) and origin in ("CORDIS I&D", "OpenAlex Indústria PT", "Relatório ESG / Sustentabilidade", "Relatório ESG / EINF", "Relatório de Gestão")),
                "summary": p4_summary,
                "esg_items": esg_items,
                "rd_items": rd_items,
            },
        },
    }
