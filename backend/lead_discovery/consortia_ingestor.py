"""
Ingestor, Deduplicador & Classificador de Consórcios Industriais PT (Science 351).

Cruza os candidatos extraídos de consórcios/associações (ex.: APIP, Pacto dos Plásticos,
Agenda BioShoes4All, Agenda From Fossil to Forest, Pacto da Bioeconomia Azul, APQuímica,
Smart Waste Portugal) com a base de dados PostgreSQL (`leads` e `lead_signals`):

1. Empresas JÁ existentes (por NIF, domínio web normalizado ou nome normalizado):
   - Não duplica o registo em `leads`.
   - Anexa o novo consórcio/associação como sinal probatório em `lead_signals`.
   - Reforça o `lead_score` e enriquece a narrativa comercial em `notes` (SIFIDE II / pós-PRR / PT2030).

2. NOVAS empresas válidas:
   - Aplica blacklist rigorosa (0 universidades, centros tecnológicos, CoLABs, municípios/JFs,
     entidades gestoras, distribuidores puros, consultoras, certificação, energia/IT pura).
   - Valida domínio corporativo oficial PT e extrai atividade industrial real + desafio
     técnico/material concreto a partir do website oficial ou cache Serper (sem template injection cego).
   - Atribui um dos 8 Setores Science 351 + CAE e associa o gatilho comercial
     SIFIDE II (até 82,5% via ANI) / pós-PRR / Portugal 2030.
   - Insere em `leads` e `lead_signals`.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Tuple

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from db_core import get_db_connection
from scientific_engine.config import DB_PATH

from lead_discovery.classifier import (
    SECTOR_TEMPLATES,
    _infer_sector,
    build_real_product_technical_challenge,
    compute_two_tier_lead_score,
    detect_pt_funding_and_outsourcing_trigger,
    is_non_client_entity,
)
from lead_discovery.enrichment import (
    _core_company_tokens,
    _extract_domain,
    _is_clean_corporate_domain,
    _strip_accents,
    validate_pt_company_identity_and_domain,
)
from lead_discovery.official_lists import (
    INSTITUTIONAL_OR_BAD_DOMAINS,
    KNOWN_DOMAIN_OVERRIDES,
    _domain_matches_company_tokens,
    _fetch_homepage_metadata,
    _fetch_serper_product_snippet,
    _is_blocked_official_entity,
    _is_junk_snippet,
    _normalize_url,
    _resolve_domain_via_serper,
    _short_company_brand,
)
from lead_discovery.problem_detector import (
    NON_SCIENCE351_DOMAIN_PATTERNS,
    SOLVED_OR_SHIPPED_PATTERNS,
    is_noisy_market_signal,
)
from lead_discovery.scanner import init_lead_discovery_tables
from lead_discovery.seed_importer import INSTITUTIONAL_DOMAIN_MARKERS, _build_seed_commercial_note

DEFAULT_CANDIDATES_JSON = (
    r"C:\Users\jfili\.gemini\antigravity\brain\b7fa71ab-f533-4c09-80e1-2f68f08b5271\scratch\consortia_candidates.json"
)

# Os 8 Setores Canónicos Science 351 + CAE base
CANONICAL_8_SECTORS: Dict[str, str] = {
    "Embalagens & Plásticos": "22220",
    "Papel & Cartão": "17120",
    "Tintas, Resinas & Químicos": "20300",
    "Vidro, Metais & Cortiça": "25920",
    "Calçado & Borrachas Técnicas": "15201",
    "Têxteis Funcionais": "13950",
    "Cosmética & Detergentes": "20410",
    "Agroindústria & Subprodutos": "10890",
}

# Blacklist adicional específica para diretórios de consórcios (municípios, JFs, consultoras,
# certificadoras, TI/software, logística/retalho, distribuidores e portais de clusters)
CONSORTIA_EXTRA_BLOCK_PHRASES: Tuple[str, ...] = (
    "junta de freguesia",
    "jf-",
    "freguesia de",
    "camara municipal",
    "câmara municipal",
    "municipio",
    "município",
    "marinha.pt",
    "mar2030",
    "forum oceano",
    "forumoceano",
    "conservasdeportugal",
    "centralcompras",
    "quimitecnica",
    "quimitécnica",
    "consulting",
    "consultoria",
    "inspireit",
    "kiwa",
    "fomentinvest",
    "certificacao",
    "certificação",
    "inspecao",
    "inspeção",
    "auditoria",
    "software",
    "ciberseguranca",
    "cibersegurança",
    "telecomunicacoes",
    "telecomunicações",
    "associacao portuguesa",
    "associação portuguesa",
    "smart waste portugal",
    "cluster ",
    "entidade gestora",
    "gestao de residuos urbanos",
    "gestão de resíduos urbanos",
    "recolha de residuos",
    "recolha de resíduos",
    "energia fotovoltaica",
    "parque solar",
    "biodouro gas",
    "biodouro gás",
    "produtora de gas combustivel",
    "produtora de gás combustível",
    "sociedade de advogados",
    "hotels and resorts",
    "postos de abastecimento",
    "instituto politecnico",
    "instituto politécnico",
    "universidade",
    "university",
    "servico publico",
    "serviço público",
    "empresa municipal",
    "saneamento",
    "design & build",
    "manutencao",
    "manutenção",
    "securing funding",
    "maquinas de venda reversa",
    "máquinas de venda reversa",
    "payt",
    "site em manutencao",
    "site em manutenção",
    "come back in a few days",
    "gestao global de residuos",
    "gestão global de resíduos",
    "gestao de residuos",
    "gestão de resíduos",
    "servicos urbanos",
    "serviços urbanos",
)

CONSORTIA_BAD_DOMAINS: Tuple[str, ...] = (
    "forumoceano.pt",
    "conservasdeportugal.com",
    "marinha.pt",
    "mar2030.pt",
    "mediotejo.pt",
    "jf-ramalde.pt",
    "humbconsulting.com",
    "inspireit.pt",
    "kiwa.com",
    "fomentinvest.com",
    "webnode.pt",
    "wixsite.com",
    "blogspot.com",
    "wordpress.com",
    "rudolf-duraner.com.tr",
    "ucp.pt",
    "ipvc.pt",
    "ipp.pt",
    "vda.pt",
    "mcdonalds.pt",
    "pestana.com",
    "simdouro.pt",
    "vitrusambiente.pt",
    "pnoinnovation.com",
    "prio.pt",
    "publiccom.pt",
    "garcia.pt",
    "havelar.com",
    "mota-engil.com",
    "otiima.com",
    "olimec.pt",
    "rvmsystems.pt",
    "wastetome.com",
    "pellencst.com",
    "prezero.com",
    "linhambiente.pt",
    "pinhosmouro.com",
    "recivalongo.pt",
    "mjd.pt",
    "rduz.pt",
    "hrv.pt",
)

# Aliases comerciais conhecidos para deduplicação entre razão social em consórcios e DB
KNOWN_COMPANY_ALIASES: Dict[str, str] = {
    "bondalti chemicals": "bondalti",
    "comp ind resinas sinteticas cires": "cires",
    "hychem ex solvay portugal produtos quimicos": "hychem",
    "synthomer portugal ex omnova resiquimica": "resiquimica",
    "navigator paper setubal": "the navigator company",
    "novadelta": "delta cafes",
    "monteiro ribas embalagens flexiveis": "monteiro ribas",
    "fortunato o frederico": "kyaia",
    "intraplas": "intraplas",
    "lactogal": "lactogal produtos alimentares",
    "ba glass": "ba glass",
    "baglass": "ba glass",
    "vidrala": "vidrala",
    "tintex texteis": "tintex",
    "amorimcorksolutions": "amorim",
    "gln plast": "glnplast",
    "ernestosaosimao": "ernesto sao simao",
}


def _normalize_nif(nif: Any) -> str:
    digits = re.sub(r"\D", "", str(nif or ""))
    return digits if len(digits) == 9 else ""


def _normalize_company_name(name: str) -> str:
    txt = _strip_accents(name or "").lower().strip()
    txt = re.sub(r"\([^)]*\)", " ", txt)
    txt = re.sub(
        r"\b(s\.?a\.?|lda\.?|limitada|unipessoal|sgps|slu|sl|b\.?v\.?|gmbh|inc|llc|sucrs|ca)\b",
        " ",
        txt,
    )
    txt = re.sub(r"[^a-z0-9]+", " ", txt).strip()
    return re.sub(r"\s+", " ", txt)


def _brand_token_key(name: str) -> str:
    tokens = _core_company_tokens(name)
    return " ".join(tokens)


def _is_strictly_blocked(name: str, domain: str = "", context: str = "") -> Tuple[bool, str]:
    """Verifica blacklist rigorosa (instituições, municípios, distribuidores, consultoras, IT/energia pura)."""
    if _is_blocked_official_entity(name, f"{domain} {context}"):
        return True, "entidade não-cliente (academia/CoLAB/associação/distribuidor/RH)"

    if is_non_client_entity(name, f"{domain} {context}"):
        return True, "entidade não-cliente (classifier)"

    dom_low = (domain or "").lower().strip()
    if dom_low:
        if any(bad in dom_low for bad in INSTITUTIONAL_OR_BAD_DOMAINS) or any(
            bad in dom_low for bad in CONSORTIA_BAD_DOMAINS
        ):
            return True, f"domínio institucional/não-corporativo ({dom_low})"
        if any(inst in dom_low for inst in INSTITUTIONAL_DOMAIN_MARKERS):
            return True, f"marcador institucional no domínio ({dom_low})"
        # Rejeitar TLDs nacionais estrangeiros (.in, .cn, .ru, .tr, .br, .mx, .ar, .uk, etc.) se não houver presença explícita em PT
        if dom_low.endswith((".in", ".cn", ".ru", ".tr", ".br", ".mx", ".ar", ".uk", ".pl", ".cz")):
            ctx_low = _strip_accents(context or "").lower()
            if not any(pt_k in ctx_low for pt_k in ("portugal", "+351", "unidade fabril", "fabrica em portugal")) and not dom_low.startswith(("pt.", "prt.")):
                return True, f"domínio estrangeiro não-PT ({dom_low})"

    combo_norm = _strip_accents(f"{name} {dom_low} {context}").lower()
    for phrase in CONSORTIA_EXTRA_BLOCK_PHRASES:
        p_norm = _strip_accents(phrase).lower()
        if p_norm in combo_norm:
            return True, f"blacklist consórcios ({phrase})"

    return False, ""


def _resolve_canonical_override(name: str) -> str:
    name_low = _strip_accents(name or "").lower()
    for frag, dom in KNOWN_DOMAIN_OVERRIDES.items():
        if _strip_accents(frag).lower() in name_low:
            return dom
    return ""


def _map_to_canonical_sector(
    company_name: str,
    activity_text: str,
    consortium: str,
    focus_tags: List[str],
    raw_description: str,
) -> Tuple[Optional[str], str]:
    """Atribui um dos 8 Setores Science 351 + CAE, rejeitando ruído fora de escopo."""
    company_ctx = f"{company_name} {activity_text}".strip()
    low_company = company_ctx.lower()

    # Verificar se o texto da própria empresa indica tema fora do escopo Science 351 (energia pura, TI, consultoria)
    if any(pat in low_company for pat in NON_SCIENCE351_DOMAIN_PATTERNS):
        has_chem = any(
            k in low_company
            for k in (
                "polímer", "plástic", "embalag", "revestiment", "tinta", "verniz",
                "resina", "adesiv", "têxtil", "calçado", "borracha", "cortiça",
                "cosmétic", "detergente", "papel", "celulos", "subproduto", "químic",
            )
        )
        if not has_chem:
            return None, ""

    # 1. Inferir primeiro APENAS com o nome e atividade real do site (nunca poluir com descrição do consórcio)
    inferred = None
    if any(k in low_company for k in ("vidro", "glass", "cortiça", "cortica", "cork", "verallia")):
        inferred = "Vidro, Metais & Cortiça"
    elif any(k in low_company for k in ("gln plast", "plast", "filkemp", "biopolymer", "tetrapak", "emba ")):
        inferred = "Embalagens & Plásticos"
    elif any(k in low_company for k in ("pino pine", "produtos químicos", "produtos quimicos", "smallmatek", "hovione", "cipan", "biotrend", "adiquímica", "adiquimica", "adp fertilizantes")):
        inferred = "Tintas, Resinas & Químicos"
    elif any(
        k in low_company
        for k in (
            "alimentar", "food", "aquacultura", "aquafeed", "bivalves", "robalo", "dourada",
            "sementes", "agronóm", "agronom", "agricult", "algas", "seaweed", "nutricion",
            "sebo", "rações", "racoes", "avicola", "avícola", "conservas", "pesca", "fertiprado",
        )
    ):
        inferred = "Agroindústria & Subprodutos"
    else:
        inferred = _infer_sector(company_ctx)

    # 2. Só se a atividade real não der setor claro, usar tags/consórcio como apoio
    if not inferred:
        tags_str = " ".join(focus_tags or [])
        inferred = _infer_sector(f"{company_ctx} {raw_description} {tags_str}".strip())

    if inferred == "Agroalimentar & Subprodutos":
        inferred = "Agroindústria & Subprodutos"
    elif inferred == "Cortiça & Compósitos":
        inferred = "Vidro, Metais & Cortiça"

    if inferred in CANONICAL_8_SECTORS:
        return inferred, CANONICAL_8_SECTORS[inferred]

    # 3. Fallback controlado pelo consórcio apenas se houver atividade industrial real confirmada
    if activity_text:
        cons_low = (consortium or "").lower()
        if "bioshoes" in cons_low:
            return "Calçado & Borrachas Técnicas", CANONICAL_8_SECTORS["Calçado & Borrachas Técnicas"]
        if "fossil to forest" in cons_low:
            return "Papel & Cartão", CANONICAL_8_SECTORS["Papel & Cartão"]
        if "apip" in cons_low or "plásticos" in cons_low or "plasticos" in cons_low:
            return "Embalagens & Plásticos", CANONICAL_8_SECTORS["Embalagens & Plásticos"]
        if "apquímica" in cons_low or "apquimica" in cons_low:
            return "Tintas, Resinas & Químicos", CANONICAL_8_SECTORS["Tintas, Resinas & Químicos"]
        if "bioeconomia azul" in cons_low:
            return "Agroindústria & Subprodutos", CANONICAL_8_SECTORS["Agroindústria & Subprodutos"]

    return None, ""


def _enrich_and_validate_new_candidate(
    cand: Dict[str, Any],
    *,
    use_web_scrape: bool = True,
    use_serper: bool = True,
    timeout: int = 6,
) -> Dict[str, Any]:
    """Valida domínio oficial PT, extrai atividade industrial real e classifica setor/CAE."""
    name = re.sub(r"\s+", " ", (cand.get("company_name") or "").strip())
    consortium = (cand.get("source_consortium") or "Consórcio Industrial PT").strip()
    source_url = (cand.get("source_url") or "").strip()
    raw_dom = (cand.get("website_or_domain") or "").strip()
    raw_desc = re.sub(r"\s+", " ", (cand.get("raw_description") or "").strip())
    focus_tags = cand.get("focus_tags") or []

    override_dom = _resolve_canonical_override(name)
    cand_dom = override_dom or _extract_domain(raw_dom)

    blocked, reason = _is_strictly_blocked(name, cand_dom, "")
    if blocked:
        return {"status": "rejected_blacklist", "reason": reason, "candidate": cand}

    if cand_dom and not _is_clean_corporate_domain(cand_dom):
        cand_dom = ""

    meta = {"url": "", "domain": "", "title": "", "snippet": "", "body_text": ""}
    if use_web_scrape and cand_dom:
        meta = _fetch_homepage_metadata(f"https://{cand_dom}", company_name=name, timeout=timeout)
        fetched_dom = meta.get("domain") or ""
        if (
            not override_dom
            and fetched_dom
            and _is_clean_corporate_domain(fetched_dom)
            and not any(b in fetched_dom for b in INSTITUTIONAL_OR_BAD_DOMAINS)
            and not any(b in fetched_dom for b in CONSORTIA_BAD_DOMAINS)
        ):
            cand_dom = fetched_dom

    # Re-verificar blacklist com conteúdo da homepage
    blocked_post, reason_post = _is_strictly_blocked(
        name, cand_dom, f"{meta.get('title', '')} {meta.get('snippet', '')}"
    )
    if blocked_post:
        return {"status": "rejected_blacklist", "reason": reason_post, "candidate": cand}

    id_ok = False
    if cand_dom:
        page_ctx = f"{meta.get('snippet', '')} {meta.get('body_text', '')[:1200]} {raw_desc} Portugal"
        id_ok, _ = validate_pt_company_identity_and_domain(
            name,
            cand_dom,
            page_text=page_ctx,
            title=meta.get("title", ""),
            city="Portugal",
            nif=cand.get("nif_if_known", ""),
        )

    serper_snippet = ""
    if (not cand_dom or not id_ok) and use_serper and not override_dom:
        s_dom, _s_web, s_snip = _resolve_domain_via_serper(name, city="Portugal")
        if s_dom:
            blocked_s, reason_s = _is_strictly_blocked(name, s_dom, s_snip)
            if blocked_s:
                return {"status": "rejected_blacklist", "reason": reason_s, "candidate": cand}
            cand_dom = s_dom
            serper_snippet = s_snip
            if use_web_scrape:
                meta = _fetch_homepage_metadata(f"https://{cand_dom}", company_name=name, timeout=timeout)
            id_ok, _ = validate_pt_company_identity_and_domain(
                name,
                cand_dom,
                page_text=f"{meta.get('snippet', '')} {serper_snippet} {meta.get('body_text', '')[:1200]} Portugal",
                title=meta.get("title", ""),
                city="Portugal",
            )

    if not cand_dom or not id_ok:
        return {
            "status": "rejected_domain",
            "reason": f"domínio PT oficial não validado ({cand_dom or 'ausente'})",
            "candidate": cand,
        }

    # Extrair atividade industrial real (site oficial -> Serper cacheado -> título limpo)
    real_activity = ""
    for txt in (meta.get("snippet", ""), serper_snippet, meta.get("title", "")):
        cleaned = re.sub(r"\s+", " ", (txt or "").strip())
        if cleaned and not _is_junk_snippet(cleaned, name, cand_dom):
            real_activity = cleaned[:280]
            break

    if not real_activity and use_serper:
        s_prod = _fetch_serper_product_snippet(name, cand_dom)
        if s_prod and not _is_junk_snippet(s_prod, name, cand_dom):
            real_activity = s_prod[:280]

    # Se ainda vazio, usar descrição do consórcio se contiver substância técnica/material concreta
    if not real_activity and raw_desc and not _is_junk_snippet(raw_desc, name, cand_dom):
        real_activity = raw_desc[:280]

    if not real_activity:
        return {
            "status": "rejected_noise",
            "reason": "sem atividade industrial real extraível do site ou Serper",
            "candidate": cand,
        }

    # Filtrar ruído / sinais puramente energéticos ou TI / soluções já vendidas
    noisy, noisy_reason = is_noisy_market_signal(
        signal_type="Ecossistema PT (Consórcio)",
        title=meta.get("title", "") or name,
        excerpt=real_activity,
        source_url=f"https://{cand_dom}",
        source_name=consortium,
    )
    if noisy:
        return {"status": "rejected_noise", "reason": noisy_reason, "candidate": cand}

    blocked_act, reason_act = _is_strictly_blocked(name, cand_dom, real_activity)
    if blocked_act:
        return {"status": "rejected_blacklist", "reason": reason_act, "candidate": cand}

    sector, cae = _map_to_canonical_sector(name, real_activity, consortium, focus_tags, raw_desc)
    if not sector:
        return {
            "status": "rejected_noise",
            "reason": "fora dos 8 setores industriais Science 351 (sem enquadramento material/químico)",
            "candidate": cand,
        }

    # Garantir que o snippet de atividade não tem frases genéricas de solução já fechada como único texto
    if any(p in real_activity.lower() for p in SOLVED_OR_SHIPPED_PATTERNS) and len(real_activity) < 90:
        real_activity = f"{_short_company_brand(name)} — {raw_desc or real_activity}"[:280]

    return {
        "status": "valid_new",
        "candidate": cand,
        "company_name": name,
        "domain": cand_dom,
        "website": f"https://{cand_dom}",
        "sector": sector,
        "cae": cae,
        "consortium": consortium,
        "source_url": source_url or f"https://{cand_dom}",
        "real_activity": real_activity,
        "raw_description": raw_desc,
        "focus_tags": focus_tags,
    }


def ingest_consortia_candidates(
    candidates_path: str = DEFAULT_CANDIDATES_JSON,
    db_path: str = DB_PATH,
    *,
    use_web_scrape: bool = True,
    use_serper: bool = True,
    max_workers: int = 8,
) -> Dict[str, Any]:
    """Executa deduplicação, enriquecimento de existentes e ingestão de novas leads de consórcios."""
    init_lead_discovery_tables(db_path)

    src_file = Path(candidates_path)
    if not src_file.exists():
        raise FileNotFoundError(f"Ficheiro de candidatos não encontrado: {src_file}")

    candidates: List[Dict[str, Any]] = json.loads(src_file.read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc).isoformat()

    conn = get_db_connection(db_path)
    c = conn.cursor()

    existing_leads = [
        dict(r)
        for r in c.execute(
            "SELECT id, company_name, nif, website, lead_score, notes, sector FROM leads"
        ).fetchall()
    ]
    dm_lead_ids = {
        int(r[0])
        for r in c.execute(
            "SELECT DISTINCT lead_id FROM lead_decision_makers WHERE fit_score >= 40"
        ).fetchall()
    }
    existing_signal_keys = {
        (int(r[0]), str(r[1] or "").strip())
        for r in c.execute("SELECT lead_id, title FROM lead_signals").fetchall()
    }

    by_nif: Dict[str, Dict[str, Any]] = {}
    by_domain: Dict[str, Dict[str, Any]] = {}
    by_norm_name: Dict[str, Dict[str, Any]] = {}

    def _register_lead_indices(lead_dict: Dict[str, Any]) -> None:
        nif_k = _normalize_nif(lead_dict.get("nif"))
        if nif_k:
            by_nif[nif_k] = lead_dict
        dom_k = _extract_domain(lead_dict.get("website") or "")
        if dom_k:
            by_domain[dom_k] = lead_dict
        cname = lead_dict.get("company_name") or ""
        norm_k = _normalize_company_name(cname)
        if norm_k:
            by_norm_name.setdefault(norm_k, lead_dict)
        tok_k = _brand_token_key(cname)
        if tok_k and (len(tok_k.split()) >= 2 or len(tok_k) >= 5):
            by_norm_name.setdefault(tok_k, lead_dict)

    for ld in existing_leads:
        _register_lead_indices(ld)

    def _find_existing_match(cand: Dict[str, Any], resolved_dom: str = "") -> Optional[Dict[str, Any]]:
        nif_k = _normalize_nif(cand.get("nif_if_known"))
        if nif_k and nif_k in by_nif:
            return by_nif[nif_k]

        dom_k = resolved_dom or _extract_domain(cand.get("website_or_domain") or "")
        if not dom_k:
            dom_k = _resolve_canonical_override(cand.get("company_name") or "")
        if dom_k and dom_k in by_domain:
            return by_domain[dom_k]

        cname = cand.get("company_name") or ""
        norm_k = _normalize_company_name(cname)
        if norm_k in by_norm_name:
            return by_norm_name[norm_k]
        alias_k = KNOWN_COMPANY_ALIASES.get(norm_k)
        if alias_k and alias_k in by_norm_name:
            return by_norm_name[alias_k]
        tok_k = _brand_token_key(cname)
        if tok_k and tok_k in by_norm_name:
            return by_norm_name[tok_k]
        return None

    def _enrich_existing_lead(lead_row: Dict[str, Any], cand: Dict[str, Any], resolved_dom: str = "") -> bool:
        lid = int(lead_row["id"])
        consortium = (cand.get("source_consortium") or "Consórcio Industrial PT").strip()
        cname = (cand.get("company_name") or lead_row.get("company_name") or "").strip()
        raw_desc = re.sub(r"\s+", " ", (cand.get("raw_description") or "").strip())
        src_url = (cand.get("source_url") or lead_row.get("website") or "").strip()

        sig_title = f"Membro/Parceiro {consortium}: {cname}"[:160]
        sig_source = f"Consórcio PT ({consortium})"[:120]
        sig_excerpt = (
            raw_desc or f"{cname} identificada como membro/parceiro ativo em {consortium}."
        )[:300]

        is_new_signal = (lid, sig_title) not in existing_signal_keys
        c.execute(
            """
            INSERT OR IGNORE INTO lead_signals (
                lead_id, signal_type, source_name, title, excerpt, source_url, detected_at
            ) VALUES (?, 'Ecossistema PT (Consórcio)', ?, ?, ?, ?, ?)
            """,
            (lid, sig_source, sig_title, sig_excerpt, src_url, now),
        )
        existing_signal_keys.add((lid, sig_title))

        old_score = int(lead_row.get("lead_score") or 50)
        cap = 100 if lid in dm_lead_ids else 79
        new_score = min(cap, old_score + 3) if is_new_signal else old_score

        old_notes = lead_row.get("notes") or ""
        new_notes = old_notes
        if consortium.lower() not in old_notes.lower():
            addon = (
                f" | [Consórcio PT] {consortium} — sinal de I&D colaborativo "
                f"(elegível SIFIDE II até 82,5% via ANI / pós-PRR / PT2030)."
            )
            new_notes = f"{old_notes}{addon}".strip(" |")
            lead_row["notes"] = new_notes

        new_website = lead_row.get("website") or (f"https://{resolved_dom}" if resolved_dom else "")
        if is_new_signal or new_notes != old_notes or (new_website and not lead_row.get("website")):
            c.execute(
                """
                UPDATE leads
                SET lead_score = ?, notes = ?, website = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_score, new_notes, new_website, now, lid),
            )
            lead_row["lead_score"] = new_score
            lead_row["website"] = new_website
        return is_new_signal

    report: Dict[str, Any] = {
        "total_candidates": len(candidates),
        "existing_enriched": 0,
        "existing_signals_added": 0,
        "new_inserted": 0,
        "new_by_sector": Counter(),
        "rejected_blacklist": 0,
        "rejected_domain": 0,
        "rejected_noise": 0,
        "rejected_samples": [],
        "new_samples": [],
    }

    enriched_lead_ids: set[int] = set()
    to_validate: List[Dict[str, Any]] = []

    # Fase 1: Pré-cruzamento rápido contra a DB existente
    for cand in candidates:
        match = _find_existing_match(cand)
        if match:
            added = _enrich_existing_lead(match, cand)
            enriched_lead_ids.add(int(match["id"]))
            if added:
                report["existing_signals_added"] += 1
        else:
            to_validate.append(cand)

    # Fase 2: Validação paralela (blacklist, domínio PT, scraping/Serper, setor/CAE)
    validated_results: List[Dict[str, Any]] = []
    if to_validate:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futs = [
                pool.submit(
                    _enrich_and_validate_new_candidate,
                    cand,
                    use_web_scrape=use_web_scrape,
                    use_serper=use_serper,
                )
                for cand in to_validate
            ]
            for fut in as_completed(futs):
                validated_results.append(fut.result())

    # Fase 3: Deduplicação pós-resolução de domínio + inserção em PostgreSQL
    for res in validated_results:
        status = res["status"]
        cand = res["candidate"]
        if status != "valid_new":
            report[status] += 1
            if len(report["rejected_samples"]) < 25:
                report["rejected_samples"].append(
                    {
                        "company_name": cand.get("company_name"),
                        "consortium": cand.get("source_consortium"),
                        "status": status,
                        "reason": res.get("reason"),
                    }
                )
            continue

        resolved_dom = res["domain"]
        match_after = _find_existing_match(cand, resolved_dom=resolved_dom)
        if match_after:
            added = _enrich_existing_lead(match_after, cand, resolved_dom=resolved_dom)
            enriched_lead_ids.add(int(match_after["id"]))
            if added:
                report["existing_signals_added"] += 1
            continue

        cname = res["company_name"]
        website = res["website"]
        sector = res["sector"]
        cae = res["cae"]
        consortium = res["consortium"]
        source_url = res["source_url"]
        real_activity = res["real_activity"]
        raw_desc = res["raw_description"]

        grounded = build_real_product_technical_challenge(
            company_name=cname,
            real_product_activity=real_activity,
            sector=sector,
            ecosystem=consortium,
        )
        funding_info = detect_pt_funding_and_outsourcing_trigger(
            f"{consortium} {raw_desc} {real_activity}",
            is_job_signal=False,
        )
        score_res = compute_two_tier_lead_score(
            has_pt_industrial_capacity=True,
            has_explicit_query_evidence=bool(raw_desc and len(raw_desc) >= 40),
            has_validated_technical_dm=False,
            is_ecosystem_member=True,
            has_real_product_activity=True,
            evidence_count=1,
            funding_bonus_pts=int(funding_info.get("bonus_points", 0)),
        )
        score_val = int(score_res["score"])
        eff_tier = score_res["tier"]
        tpl = SECTOR_TEMPLATES.get(sector) or {}
        budget = float(tpl.get("estimated_budget") or 36000.0)
        target_role = tpl.get("target_role") or "Diretor(a) de I&D / Qualidade / Produto / Operações"
        size_label = f"Conta-Alvo {eff_tier} ({consortium})"[:120]
        problem_category = f"Conta-Alvo Prioritária ({eff_tier} • {sector})"
        cae_desc = f"{sector} • {real_activity or tpl.get('cae_description', 'Indústria PT')}"[:180]
        notes = _build_seed_commercial_note(
            company_name=cname,
            tier=eff_tier,
            ecosystem=consortium,
            activity=real_activity,
            challenge=grounded["technical_challenge"],
            funding_label=funding_info.get("funding_label") or f"{consortium} · SIFIDE II / pós-PRR / PT2030",
        )

        c.execute(
            """
            INSERT INTO leads (
                company_name, nif, cae, cae_description, country, city, website, size_employees,
                primary_directive, regulatory_trigger, regulatory_deadline, urgency_level,
                substrate_material, technical_challenge, target_trl, estimated_budget,
                contact_name, contact_role, contact_email, contact_phone, contact_linkedin,
                lead_score, status, notes, sifide_rate, created_at, updated_at,
                signal_origin, sector, problem_summary, problem_category
            ) VALUES (?, 'Por validar', ?, ?, 'PT', 'Portugal', ?, ?, ?, ?, ?, 'Alta', ?, ?, 'TRL 4-6', ?, ?, ?, '', '', '', ?, 'Novo', ?, 0.825, ?, ?, 'Conta-Alvo Ecossistema PT', ?, ?, ?)
            """,
            (
                cname,
                cae,
                cae_desc,
                website,
                size_label,
                grounded["primary_directive"],
                grounded["regulatory_trigger"],
                tpl.get("regulatory_deadline", "2026-2030"),
                grounded["substrate_material"],
                grounded["technical_challenge"],
                budget,
                "Decisor I&D/Qualidade/Produto por Enriquecer",
                target_role,
                score_val,
                notes,
                now,
                now,
                sector,
                grounded["problem_summary"],
                problem_category,
            ),
        )
        new_lid = int(c.lastrowid)

        sig_title = f"Membro/Parceiro {consortium}: {cname}"[:160]
        c.execute(
            """
            INSERT OR IGNORE INTO lead_signals (
                lead_id, signal_type, source_name, title, excerpt, source_url, detected_at
            ) VALUES (?, 'Ecossistema PT (Consórcio)', ?, ?, ?, ?, ?)
            """,
            (
                new_lid,
                f"Consórcio PT ({consortium})"[:120],
                sig_title,
                (real_activity or grounded["problem_summary"])[:300],
                source_url,
                now,
            ),
        )
        existing_signal_keys.add((new_lid, sig_title))

        new_lead_dict = {
            "id": new_lid,
            "company_name": cname,
            "nif": "Por validar",
            "website": website,
            "lead_score": score_val,
            "notes": notes,
            "sector": sector,
        }
        _register_lead_indices(new_lead_dict)

        report["new_inserted"] += 1
        report["new_by_sector"][sector] += 1
        if len(report["new_samples"]) < 15:
            report["new_samples"].append(
                {
                    "id": new_lid,
                    "company_name": cname,
                    "website": website,
                    "sector": sector,
                    "cae": cae,
                    "score": score_val,
                    "consortium": consortium,
                }
            )

    report["existing_enriched"] = len(enriched_lead_ids)
    report["new_by_sector"] = dict(report["new_by_sector"])

    conn.commit()
    conn.close()
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingestor e deduplicador de consórcios industriais PT")
    parser.add_argument("--input", default=DEFAULT_CANDIDATES_JSON, help="Caminho para consortia_candidates.json")
    parser.add_argument("--no-scrape", action="store_true", help="Desativar scraping HTTP da homepage")
    parser.add_argument("--no-serper", action="store_true", help="Desativar fallback Serper")
    args = parser.parse_args()

    res = ingest_consortia_candidates(
        candidates_path=args.input,
        use_web_scrape=not args.no_scrape,
        use_serper=not args.no_serper,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
