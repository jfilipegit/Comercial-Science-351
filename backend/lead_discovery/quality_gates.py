"""
Quality Gates & Entity Resolution Engine (Arquitetura Permanente Science 351).

Centraliza as 5 regras estruturais obrigatórias de admissão, resolução de entidades,
validação cruzada de website/identidade fiscal e higiene de decisores/emails nominais:
1. Porta de Admissão Industrial (Blacklist Sistémica + Consistência Setor vs. Atividade)
2. Resolução Canónica de Entidades & Deduplicação Sem Perda de Sinais (NIF/CIF -> Domínio Raiz -> Fuzzy >= 90%)
3. Validação Cruzada de Website Corporativo & Identidade Fiscal/Geográfica
4. Hierarquia Estrita de Decisores & Regra de Email Nominal vs. Email Geral
5. Migração / Higienização Completa da Base de Dados Atual (PT + ES)
"""
from __future__ import annotations

from datetime import datetime, timezone
from difflib import SequenceMatcher
import json
import re
import sys
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from db_core import get_db_connection
from scientific_engine.config import DB_PATH
from .enrichment import (
    BLOCKED_EMAIL_DOMAINS,
    EXCLUDED_DM_ROLE_MARKERS,
    _build_inferred_email,
    _check_domain_mx,
    _extract_domain,
    _infer_email_pattern,
    _is_clean_corporate_domain,
    _strip_accents,
    is_blocked_email_domain,
    is_excluded_decision_maker_role,
    is_valid_corporate_email,
)
from .spain_noise_cleaner import (
    ES_BLACKLIST_INSTITUTIONS,
    ES_BLACKLIST_INVALID_PLATFORMS,
    ES_BLACKLIST_MEDIA_AND_DIRECTORIES,
    _domain_matches,
)

# =============================================================================
# 1. PORTA DE ADMISSÃO INDUSTRIAL (BLACKLIST SISTÉMICA PT + ES + GLOBAL)
# =============================================================================
NON_INDUSTRIAL_NAME_MARKERS = (
    # Restauração, catering, hotelaria, turismo, viticultura/adegas primárias
    "restaurante", "catering", "hotel ", " hotel", "hostal", "pousada", "turismo", "turista",
    "agencia de viajes", "agencia de viagens", "cafeteria", "pastelaria ", "padaria ",
    "gastronomia", "resort", "alojamento", "smarthotel", "hospitality", "holiday",
    "bar guillermo", "elturistatranquil",
    "bodega ", "bodegas ", "vinedos", "vitivinicola", "adega ", "adegas ", "celler ",
    # Educação, academias, escolas
    "educacio", "educacion", "educacao", "academia", "academic ", "colegio ", "escuela ",
    "escola ", "profesorado", "equelite",
    # Instituições sociais / IPSS / ONGs
    "ipss", "santa casa da misericordia", "misericordia de", "caritas", "cruz roja",
    "cruz vermelha", "ong ", "associacao benefica", "asociacion benefica", "obra social",
    "fundacion social", "instituicao particular de solidariedade",
    # Clínicas / saúde / medicina dentária
    "clinica ", "clínica ", "medicina dentaria", "odontolog", "dentista", "estomatolog",
    "hospital ", "centro medico", "fisioterapia", "policlinica", "farmacia ", "optica ",
    "academia dental",
    # Comunicação, marketing, eventos, publicidade
    "agencia de comunicacao", "agencia de comunicacion", "agencia de marketing",
    "marketing inteligente", "clubmarketing", "publicidad", "publicidade",
    "servicios y eventos", "organizacion de eventos", "event management",
    "ayhe productions", "imagina radio", "audiovisual", "producoes audiovisuais",
    "estudo de mercado", "branding studio", "agencia digital", "avante evolucion de medios",
    "feira internacional", "feria internacional", "distritodigital",
    # Imprensa, rádio, TV, revistas, jornais, editoras
    "revista ", "diario ", "periodico ", "jornal ", "prensa", "servimedia",
    "valencianews", "editorial ", "editora ", "televisao", "television", "radiodifusao",
    "radiociutat", "elbierzodigital", "extremadura21", "la veu de l", "thefoodtech",
    "cicconstruccion", "digitalinside", "elconsultor",
    # Consultoras, advocacia, auditoria, RH, banca, seguros
    "abogados", "advogados", "law firm", "despacho juridico", "bufete", "sociedade de advogados",
    "consulting", "consultoria", "consultores", "regulatory consulting", "asesoria ",
    "gestoria ", "auditoria ", "recursos humanos", "trabajo temporal", "trabalho temporario",
    "selecao de pessoal", "seleccion de personal", "correduria de seguros", "seguros ",
    "seguradora", "banco ", "bankinter", "caixa economica", "capital riesgo", "venture capital",
    "estrategia y direccion", "ayming", "alten ", "broseta", "ideaconsulting",
    # Logística, transportes, entregas
    "dhl supply chain", "supply chain", "operador logistico", "transporte y logistica",
    "transportes ", "logistica ", "logística ", "transitario", "transitário",
    "mensajeria", "courier", "mudanzas", "almacenaje", "freight forwarding",
    "across logistics", "kaleido, ideas & logistics", "augusto logistica",
    "technical logistic transport",
    # Software / IT puro, engenharia civil sem fabrico, energia/telecom, retalho puro
    "desarrollo de software", "soluciones informaticas", "desenvolvimento de software",
    "software house", "it consulting", "ciberseguridad", "telecomunicaciones",
    "telecomunicacoes", "ingenieria civil", "engenharia civil", "arquitectura",
    "inmobiliaria", "imobiliaria", "promotora inmobiliaria", "supermercado",
    "hipermercado", "comercio al por menor", "retalho alimentar", "bazar ",
    "proteccion y deteccion de incendios", "contra incendios", "batteryfly smart energy",
    "mytra control", "tetra proyectos", "prisma soporte industrial", "junta 3",
    "investigaciones economicas", "seguridad laboral", "inovalabs digital",
    "ceeielche", "ceeialcoi", "ceeivalencia", "ceei ", "infonif", "informa", "economia3",
    "componentes calzado", "docuten tech", "oveun software", "xymbot digital", "somtech",
    "instalaciones electricas", "instalaciones y mantenimiento", "instalacion, mantenimiento",
    "mantenimientos industriales", "construcciones garcia rama", "eiffage infraestructuras",
    "pintura industrial en valencia", "planta quimica covestro", "nuestras instalaciones",
    "operador/a de planta", "industria agroalimentaria", "ma angeles lopez", "mª angeles lopez", "oasis",
)

INSTITUTIONAL_ECOSYSTEM_MARKERS = (
    # Centros tecnológicos PT & ES
    "ctcp", "citeve", "raiz - instituto", "centi ", "inegi", "inesc", "piep",
    "ctcv", "catim", "ctimm", "ceiiA", "ceii", "inova+", "ani - agencia", "iapmei",
    "aimplas", "itene", "aitex", "inescop", "ainia", "eurecat", "tecnalia", "gaiker",
    "cidetec", "leitat", "ctag", "cnta", "itg", "ceteca", "cartif", "cidaut",
    "aidimme", "aiju", "andaltec", "fedit", "csic", "ciemat", "irta", "azti",
    # Universidades & politécnicos
    "universidade ", "universidad ", "universitat ", "instituto politecnico",
    "instituto politécnico", "escola superior", "faculdade de", "facultad de",
    # Associações, clústeres, gestoras de resíduos e organismos públicos
    "associacao ", "associação ", "asociacion ", "asociación ", "federacao ",
    "federacion ", "confederacion ", "confederação ", "camara de comercio",
    "cámara de comercio", "camara municipal", "ayuntamiento", "diputacion",
    "ministerio ", "ministério ", "gobierno de", "junta de ", "generalitat",
    "sociedade ponto verde", "ecoembes", "ecovidrio", "sigre", "cicloplast",
    "valorpneu", "electrao", "cluster ", "clúster ", "global cosmetics cluster",
    "aragon food & nutrition cluster", "beauty cluster", "packaging cluster",
    "clusaga", "food+i", "vitartis", "chemmed", "quimacova", "sernauto", "ceaga",
    "ciac", "acicae", "facyl", "avecal", "ateval", "modacc", "fice", "anaip",
    "feique", "aspapel", "asefapi", "stanpa", "fiab", "aecork", "femeval",
)

THIRD_PARTY_FORBIDDEN_DOMAINS = (
    "boe.es", "dre.pt", "diariodarepublica.pt", "industriaquimica.es",
    "retailactual.com", "iymagazine.es", "interempresas.net", "alimarket.es",
    "einforma.com", "informa.es", "emprenemjunts.es", "economia3.com", "ceei.es",
    "axesor.es", "infocif.es", "racius.com", "einforma.pt", "onekin.eus",
    "iberinform.pt", "iberinform.es", "kompass.com", "europages.com",
    "paginasamarillas.es", "pai.pt", "infojobs.net", "linkedin.com",
    "facebook.com", "instagram.com", "youtube.com", "vimeo.com", "wikipedia.org",
    "merriam-webster.com", "dictionary.com", "rae.es", "semfyc.es", "laboraenruta.es",
    "plasticsacademy.es", "sie.fer.es", "ferreroacademy.com", "aranzadilaley.es",
)

INVALID_SCRAPING_NAME_PREFIXES = (
    "ley ", "decreto ", "decreto-lei", "regulamento ", "proyecto ", "projecto ",
    "sector de ", "el sector ", "la feria ", "feria ", "directorio de ", "listado de ",
    "como ", "cómo ", "guia ", "guía ", "noticias ", "actualidad ", "informe ",
    "boletin ", "boletín ", "entrevista ", "presencia en ", "subvenciones ",
    "ue y ", "maxima calidad", "máxima calidad", "elche y la ", "el consorcio",
    "asociaciones", "zapatos elche", "pyd socio de",
)

GENERIC_SINGLE_WORD_NAMES = {
    "vimeo", "socio", "socios", "asociado", "asociados", "asociaciones", "cnae",
    "inicio", "home", "contacto", "empresa", "empresas", "nosotros", "productos",
    "noticias", "feria", "hispack", "equiplast", "expoquimia", "futurmoda",
    "cdti", "bdns", "perte", "cluster", "it8", "es", "pt", "spain", "portugal",
    "espana", "españa", "espanha", "quimica", "química", "plasticos", "plásticos",
    "poliuretanos", "envases", "calzado", "textil", "papel", "corcho",
}

LEGAL_FORM_REGEX = re.compile(
    r"\b(s\.?a\.?u?\.?|s\.?l\.?u?\.?|s\.?l\.?p\.?|s\.?coop\.?|lda\.?|limitada|unipessoal|gmbh|ltd\.?|inc\.?|s\.?r\.?l\.?|s\.?a\.?s\.?)\b",
    re.IGNORECASE,
)

EMOJI_REGEX = re.compile(r"[\U00010000-\U0010ffff\u2600-\u27bf]")

GENERIC_EMAIL_PREFIXES = (
    "info@", "geral@", "general@", "contacto@", "contact@", "comercial@", "ventas@",
    "sales@", "salescentral", "admin@", "administracion@", "administracao@", "recepcion@", "rececao@",
    "hola@", "hello@", "mail@", "office@", "oficina@", "support@", "soporte@", "suporte@", "help@",
    "atencion@", "atencionalcliente@", "atencioncliente@", "atencionclientes@", "atendimento@", "sac@", "atc",
    "pedidos@", "encomendas@", "compras@", "clientes@", "client@", "customerservice@",
    "rrhh@", "rh@", "hr@", "empleo@", "jobs@", "careers@", "bewerbung@", "recrutamento@",
    "privacidad@", "privacidade@", "privacy@", "rgpd@", "gdpr@", "dpo@", "dpd@", "legal@",
    "protecciondedatos@", "lopd@", "press@", "prensa@", "imprensa@", "marketing@", "comunicacion@",
    "comunicacao@", "noreply@", "no-reply@", "webmaster@", "secretaria@", "secretaria.", "direcao@",
    "direccion@", "gerencia@", "gerente@", "qualidade@", "calidad@", "envios@", "facturacion@",
    "faturacao@", "contabilidad@", "contabilidade@", "financeiro@", "finanzas@",
    "export@", "exportacion@", "import@", "fabrica@", "factory@", "produccion@", "operacions@",
    "central@", "sede@", "tienda@", "shop@", "store@", "web@", "online@", "inquiries@",
    "enquiries@", "service@", "servicios@", "servicos@", "tecnico@", "laboratory@",
    "laboratorio@", "i+d@", "id@", "rd@", "innovacion@", "inovacao@", "reservas@", "sugerencias@",
    "participa@",
)

# =============================================================================
# FUNÇÕES DE NORMALIZAÇÃO CANÓNICA
# =============================================================================
def normalize_tax_id(raw_tax_id: str) -> str:
    """Normaliza NIF (PT: 9 dígitos) ou CIF (ES: letra + 7 dígitos + controlo); ignora placeholders."""
    s = re.sub(r"[^A-Z0-9]", "", str(raw_tax_id or "").upper())
    if s.startswith("PT") and len(s) == 11 and s[2:].isdigit():
        s = s[2:]
    elif s.startswith("ES") and len(s) == 11 and s[2] in "ABCDEFGHJNPQRSUVW":
        s = s[2:]
    if re.fullmatch(r"[1-9]\d{8}", s):
        return s
    if re.fullmatch(r"[ABCDEFGHJNPQRSUVW]\d{7}[0-9A-J]", s):
        return s
    return ""


def normalize_root_domain(raw_url: str) -> str:
    """Extrai o domínio raiz normalizado (sem protocolo, www, subdomínios de país ou caminhos)."""
    dom = _extract_domain(raw_url)
    if not dom:
        return ""
    parts = [p for p in dom.lower().strip().split(".") if p]
    if len(parts) <= 2:
        return ".".join(parts)
    # Remover subdomínios de país / portal comuns (es., pt., prt., sines., secure., empresa., corporate.)
    cc_or_portal_subs = {
        "es", "pt", "prt", "en", "fr", "de", "it", "uk", "eu", "www", "empresa", "empresas",
        "corporate", "group", "grupo", "shop", "store", "web", "m", "secure", "sines", "spain",
        "portugal", "iberia", "iberica", "portal",
    }
    while len(parts) > 2 and parts[0] in cc_or_portal_subs:
        parts.pop(0)
    # Preservar SLDs compostos (co.uk, com.es, com.pt, org.es)
    if len(parts) >= 3 and parts[-2] in {"co", "com", "org", "net", "gob", "gov", "edu"} and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def normalize_canonical_company_name(name: str) -> str:
    """Normaliza nome empresarial removendo formas jurídicas, geografias, acentos e pontuação."""
    s = _strip_accents(name or "").lower()
    s = LEGAL_FORM_REGEX.sub(" ", s)
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    drop_tokens = {
        "group", "grupo", "iberica", "iberia", "spain", "espana", "espanha", "portugal",
        "sa", "sl", "slu", "sau", "slp", "lda", "limitada", "unipessoal", "sociedad",
        "sociedade", "anonima", "limitada", "cooperativa", "coop", "de", "del", "da",
        "do", "das", "dos", "la", "el", "los", "las", "y", "e", "the", "and",
    }
    tokens = [t for t in s.split() if t and t not in drop_tokens]
    return ".".join(tokens).replace(".", " ").strip()


def is_generic_email(email: str, company_domain: str = "") -> bool:
    em = (email or "").strip().lower()
    if not em or "@" not in em:
        return False
    if any(em.startswith(p) for p in GENERIC_EMAIL_PREFIXES):
        return True
    local, dom = em.split("@", 1)
    local_clean = re.sub(r"[^a-z0-9]", "", local)
    dom_sld = re.sub(r"[^a-z0-9]", "", dom.split(".")[0])
    if local_clean and dom_sld and (local_clean == dom_sld or (len(local_clean) >= 4 and local_clean in dom_sld and len(dom_sld) - len(local_clean) <= 4)):
        return True
    if company_domain:
        comp_sld = re.sub(r"[^a-z0-9]", "", normalize_root_domain(company_domain).split(".")[0])
        if local_clean and comp_sld and local_clean == comp_sld:
            return True
    return False


def is_valid_human_dm_name(name: str) -> bool:
    raw = (name or "").strip()
    if not raw or len(raw) < 4 or len(raw) > 70:
        return False
    low = _strip_accents(raw).lower()
    bad_markers = (
        "por enriquecer", "waterfall", "equipa ", "equipo ", "direcao ", "direccion ",
        "departamento", "admin", "contacto", "geral", "info ", "comercial", "vendas",
        "recursos humanos", "sem decisor", "n/a", "desconhecido", "suporte", "nombramiento",
        "corcho extremadura",
    )
    if any(b in low for b in bad_markers):
        return False
    # Permitir "A. Coyopol" ou "D. S. Reid" (inicial + apelido) bem como "Nome Apelido"
    tokens = [p for p in re.findall(r"[A-Za-zÀ-ÿ]+", raw) if p]
    long_tokens = [p for p in tokens if len(p) >= 2]
    if len(long_tokens) >= 2 and len(tokens) <= 6:
        return True
    if len(tokens) >= 2 and len(long_tokens) >= 1 and len(tokens[-1]) >= 3 and len(tokens) <= 4:
        return True
    return False


# =============================================================================
# REGRA 1: PORTA DE ADMISSÃO INDUSTRIAL + CONSISTÊNCIA SETOR VS. ATIVIDADE
# =============================================================================
def validate_sector_activity_consistency(
    company_name: str,
    sector: str,
    activity_text: str = "",
) -> Tuple[bool, Optional[str], str]:
    """
    Valida consistência entre o Setor Science 351 atribuído e a atividade real.
    Retorna `(is_consistent, suggested_sector_or_none, reason)`.
    """
    blob = _strip_accents(f"{company_name} {activity_text}").lower()
    sec = (sector or "").strip()

    # Fabricantes de eletrodomésticos nunca pertencem a Têxteis, Cosmética ou Embalagens
    if any(k in blob for k in ("electrodomestic", "eletrodomestic", "bsh ", "jata", "lavadora", "lavavajillas")):
        if sec in ("Têxteis Funcionais", "Cosmética & Tensioativos", "Embalagens & Plásticos", "Agroindústria & Subprodutos"):
            return False, "Vidro, Metais & Cortiça", "fabricante_eletrodomesticos_desalinhado"

    # Fabricantes automóvel não devem ficar em Têxteis ou Cosmética salvo têxtil técnico automóvel
    if any(k in blob for k in ("automocion", "automoción", "automotive", "sernauto", "ceaga", "acicae", "vehiculo")) and sec == "Cosmética & Tensioativos":
        return False, "Automóvel & Compósitos", "automovel_em_cosmetica"

    # Fabricantes de máquinas / caldeiraria pura sem menção a polímeros/embalagens/tintas
    if any(k in blob for k in ("maquinaria ", "taller mecanico", "mecanizados ", "torneria", "caldereria")) and sec in ("Cosmética & Tensioativos", "Têxteis Funcionais"):
        return False, None, "metalomecanica_sem_aderencia_quimica"

    return True, None, ""


def is_third_party_website(url: str) -> bool:
    """Devolve True se o URL pertencer a diretório, jornal, portal de notícias, clúster ou TLD institucional."""
    web = (url or "").strip()
    if not web:
        return False
    dom = _extract_domain(web) or ""
    if not dom:
        return False
    try:
        host = (urlparse(web if "://" in web else "https://" + web).netloc or "").lower()
        if host.startswith("www."):
            host = host[4:]
    except Exception:
        host = dom
    if dom.endswith((".edu", ".edu.es", ".edu.pt", ".gob.es", ".gov", ".gov.pt", ".gov.es", ".org", ".org.es", ".org.pt", ".mil", ".int")):
        return True
    for bad in THIRD_PARTY_FORBIDDEN_DOMAINS:
        if _domain_matches(host, dom, bad):
            return True
    for bad in ES_BLACKLIST_MEDIA_AND_DIRECTORIES:
        if _domain_matches(host, dom, bad):
            return True
    for bad in ES_BLACKLIST_INSTITUTIONS:
        if _domain_matches(host, dom, bad):
            return True
    for bad in ES_BLACKLIST_INVALID_PLATFORMS:
        if _domain_matches(host, dom, bad):
            return True
    return False


_MX_CACHE: Dict[str, bool] = {}


def _check_mx_cached(domain: str) -> bool:
    dom = (domain or "").strip().lower()
    if not dom or "." not in dom:
        return False
    if dom in _MX_CACHE:
        return _MX_CACHE[dom]
    try:
        ok, _hosts = _check_domain_mx(dom)
    except Exception:
        ok = False
    _MX_CACHE[dom] = bool(ok)
    return bool(ok)


def evaluate_industrial_admission(
    *,
    company_name: str,
    website: str,
    sector: str = "",
    activity_text: str = "",
    country: str = "ES",
    signal_origin: str = "",
    allow_strip_third_party_url: bool = False,
) -> Tuple[bool, str, Optional[str]]:
    """
    Porta de Admissão Industrial permanente.
    Retorna `(admitted, reject_reason, suggested_sector_fix)`.
    """
    cname = (company_name or "").strip()
    norm = _strip_accents(cname).lower().strip()
    web = (website or "").strip()
    dom = _extract_domain(web) or ""
    host = ""
    if web:
        try:
            host = (urlparse(web if "://" in web else "https://" + web).netloc or "").lower()
            if host.startswith("www."):
                host = host[4:]
        except Exception:
            host = dom

    # 1. Nomes inválidos de scraping (emojis, frases/legislação, >80 chars sem forma jurídica, siglas genéricas)
    if not norm or len(norm) <= 2 or norm in GENERIC_SINGLE_WORD_NAMES:
        return False, f"nome_generico_ou_curto:{cname}", None
    if EMOJI_REGEX.search(cname):
        return False, f"nome_com_emoji:{cname[:40]}", None
    if len(cname) > 80 and not LEGAL_FORM_REGEX.search(cname):
        return False, f"nome_longo_sem_forma_juridica:{cname[:45]}", None
    if any(norm.startswith(pref) for pref in INVALID_SCRAPING_NAME_PREFIXES):
        return False, f"titulo_artigo_ou_legislacao:{cname[:45]}", None
    if "..." in cname or "?" in cname or "!" in cname:
        return False, f"pontuacao_titulo_noticia:{cname[:45]}", None

    # 2. Entidades não-industriais & serviços pelo nome
    padded = f" {norm} "
    for m in NON_INDUSTRIAL_NAME_MARKERS:
        if m in padded or norm == m.strip():
            return False, f"entidade_nao_industrial:{m.strip()}", None

    # 3. Ecossistema institucional (universidades, centros tecnológicos, clústeres, gestoras — boundary-safe)
    for m in INSTITUTIONAL_ECOSYSTEM_MARKERS:
        ms = m.strip().lower()
        matched_inst = bool(re.search(rf"(?<![a-z0-9]){re.escape(ms)}(?![a-z0-9])", norm))
        if matched_inst:
            if not LEGAL_FORM_REGEX.search(cname) or ms in ("ecoembes", "ecovidrio", "sigre", "sociedade ponto verde", "aimplas", "itene", "aitex", "inescop", "ainia", "eurecat", "tecnalia"):
                return False, f"instituicao_ou_centro:{ms}", None

    # 4. Domínio de terceiros / imprensa / diretório / instituição proibido
    if dom and not allow_strip_third_party_url:
        if dom.endswith((".edu", ".edu.es", ".edu.pt", ".gob.es", ".gov", ".gov.pt", ".gov.es", ".org", ".org.es", ".org.pt", ".mil", ".int")):
            return False, f"tld_institucional:{dom}", None
        for bad in THIRD_PARTY_FORBIDDEN_DOMAINS:
            if _domain_matches(host, dom, bad):
                return False, f"dominio_terceiros_proibido:{bad}", None
        for bad in ES_BLACKLIST_MEDIA_AND_DIRECTORIES:
            if _domain_matches(host, dom, bad):
                return False, f"media_ou_diretorio:{bad}", None
        for bad in ES_BLACKLIST_INSTITUTIONS:
            if _domain_matches(host, dom, bad):
                return False, f"ecossistema_institucional:{bad}", None
        for bad in ES_BLACKLIST_INVALID_PLATFORMS:
            if _domain_matches(host, dom, bad):
                return False, f"plataforma_invalida:{bad}", None

    # 5. Consistência Setor vs. Atividade
    consistent, suggested_sector, reason = validate_sector_activity_consistency(cname, sector, activity_text)
    if not consistent and not suggested_sector:
        return False, reason, None
    return True, "", suggested_sector


# =============================================================================
# REGRA 2: RESOLUÇÃO CANÓNICA DE ENTIDADES & DEDUPLICAÇÃO SEM PERDA DE SINAIS
# =============================================================================
def find_canonical_duplicate(
    conn: Any,
    *,
    company_name: str,
    website: str = "",
    nif: str = "",
    country: str = "PT",
    exclude_lead_id: Optional[int] = None,
) -> Tuple[Optional[int], str]:
    """
    Procura duplicado canónico obrigatório antes de qualquer INSERT/UPSERT:
      1.º Match exato por NIF/CIF normalizado;
      2.º Match exato por domínio web raiz normalizado;
      3.º Match por nome canónico normalizado com similaridade fuzzy >= 90%.
    Retorna `(existing_lead_id, match_type)`.
    """
    c = conn.cursor()
    norm_nif = normalize_tax_id(nif)
    root_dom = normalize_root_domain(website)
    norm_name = normalize_canonical_company_name(company_name)
    ctry = (country or "PT").strip().upper()

    c.execute(
        "SELECT id, company_name, nif, website, UPPER(TRIM(COALESCE(country, 'PT'))) AS ctry FROM leads"
    )
    rows = c.fetchall()

    # 1.º Match exato por NIF / CIF
    if norm_nif and len(norm_nif) >= 8:
        for r in rows:
            lid = int(r[0])
            if exclude_lead_id is not None and lid == exclude_lead_id:
                continue
            if normalize_tax_id(str(r[2] or "")) == norm_nif:
                return lid, "nif_exact"

    # 2.º Match exato por domínio raiz normalizado
    if root_dom:
        for r in rows:
            lid = int(r[0])
            if exclude_lead_id is not None and lid == exclude_lead_id:
                continue
            if normalize_root_domain(str(r[3] or "")) == root_dom:
                return lid, "domain_exact"

    # 3.º Match por nome canónico normalizado (fuzzy >= 90%, mesmo país)
    if norm_name and len(norm_name) >= 4:
        for r in rows:
            lid = int(r[0])
            if exclude_lead_id is not None and lid == exclude_lead_id:
                continue
            if str(r[4] or "PT") != ctry:
                continue
            other_norm = normalize_canonical_company_name(str(r[1] or ""))
            if not other_norm or len(other_norm) < 4:
                continue
            if other_norm == norm_name:
                return lid, "name_exact"
            if abs(len(other_norm) - len(norm_name)) <= 4:
                ratio = SequenceMatcher(None, norm_name, other_norm).ratio()
                if ratio >= 0.90:
                    return lid, f"name_fuzzy_{int(round(ratio * 100))}"

    return None, ""


def _table_exists(conn: Any, table_name: str) -> bool:
    c = conn.cursor()
    is_pg = "pg" in conn.__class__.__name__.lower()
    if is_pg:
        c.execute(
            "SELECT 1 FROM information_schema.tables WHERE table_schema = 'public' AND table_name = ?",
            (table_name,),
        )
    else:
        c.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table_name,))
    return c.fetchone() is not None


def merge_lead_into_survivor(conn: Any, survivor_id: int, duplicate_id: int, match_reason: str = "") -> None:
    """Funde `duplicate_id` em `survivor_id` preservando 100% dos sinais, decisores, runs e RAG."""
    c = conn.cursor()
    c.execute("SELECT * FROM leads WHERE id IN (?, ?)", (survivor_id, duplicate_id))
    by_id = {int(r["id"]): dict(r) for r in c.fetchall()}
    surv = by_id.get(survivor_id)
    dup = by_id.get(duplicate_id)
    if not surv or not dup:
        return

    now = datetime.now(timezone.utc).isoformat()
    updates: Dict[str, Any] = {"updated_at": now}

    # Preencher campos ausentes no survivor com os mais completos do duplicado
    if not normalize_tax_id(str(surv.get("nif") or "")) and normalize_tax_id(str(dup.get("nif") or "")):
        updates["nif"] = dup["nif"]
    bad_cities = {"", "portugal", "espanha", "españa", "spain"}
    if (surv.get("city") or "").strip().lower() in bad_cities and (dup.get("city") or "").strip().lower() not in bad_cities:
        updates["city"] = dup["city"]
    if not (surv.get("website") or "").strip() and (dup.get("website") or "").strip():
        updates["website"] = dup["website"]
    if not is_valid_human_dm_name(str(surv.get("contact_name") or "")) and is_valid_human_dm_name(str(dup.get("contact_name") or "")):
        updates["contact_name"] = dup["contact_name"]
        updates["contact_role"] = dup.get("contact_role") or surv.get("contact_role") or ""
        if dup.get("contact_email"):
            updates["contact_email"] = dup["contact_email"]
        if dup.get("contact_linkedin"):
            updates["contact_linkedin"] = dup["contact_linkedin"]
    if int(dup.get("scientist_approved") or 0) == 1 and int(surv.get("scientist_approved") or 0) == 0:
        updates["scientist_approved"] = 1
        updates["scientist_name"] = dup.get("scientist_name") or ""
        updates["scientist_notes"] = dup.get("scientist_notes") or ""
    if int(dup.get("proposal_generated") or 0) == 1:
        updates["proposal_generated"] = 1

    # Reforçar Lead Score por corroboração multi-fonte
    new_score = min(98, max(int(surv.get("lead_score") or 70), int(dup.get("lead_score") or 70)) + 2)
    updates["lead_score"] = new_score

    set_clause = ", ".join(f"{k} = ?" for k in updates)
    c.execute(f"UPDATE leads SET {set_clause} WHERE id = ?", (*updates.values(), survivor_id))

    # Migrar lead_signals sem perder nenhum sinal (evitando conflito UNIQUE)
    c.execute(
        "SELECT signal_type, source_name, title, excerpt, source_url, detected_at FROM lead_signals WHERE lead_id = ?",
        (duplicate_id,),
    )
    for sig in c.fetchall():
        c.execute(
            """
            INSERT INTO lead_signals (lead_id, signal_type, source_name, title, excerpt, source_url, detected_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (lead_id, source_url, title) DO NOTHING
            """,
            (survivor_id, sig[0], sig[1], sig[2], sig[3], sig[4], sig[5]),
        )

    # Registar origem fundida como sinal adicional se distinta
    dup_origin = str(dup.get("signal_origin") or "").strip()
    if dup_origin and dup_origin != str(surv.get("signal_origin") or "").strip():
        c.execute(
            """
            INSERT INTO lead_signals (lead_id, signal_type, source_name, title, excerpt, source_url, detected_at)
            VALUES (?, 'Corroboração Multi-Fonte', ?, ?, ?, ?, ?)
            ON CONFLICT (lead_id, source_url, title) DO NOTHING
            """,
            (
                survivor_id,
                dup_origin,
                f"Entidade consolidada ({match_reason}): {dup.get('company_name')}",
                f"Registo duplicado #{duplicate_id} fundido automaticamente sem perda de sinais.",
                str(dup.get("website") or surv.get("website") or ""),
                now,
            ),
        )

    # Migrar decisores sem duplicar (UNIQUE lead_id, full_name)
    c.execute(
        """
        SELECT full_name, role, department, fit_score, email, email_status, phone,
               linkedin_url, source_name, source_url, evidence_snippet, is_primary, created_at
        FROM lead_decision_makers WHERE lead_id = ?
        """,
        (duplicate_id,),
    )
    for dm in c.fetchall():
        c.execute(
            """
            INSERT INTO lead_decision_makers (
                lead_id, full_name, role, department, fit_score, email, email_status,
                phone, linkedin_url, source_name, source_url, evidence_snippet, is_primary, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (lead_id, full_name) DO NOTHING
            """,
            (survivor_id, *tuple(dm[i] for i in range(13))),
        )

    # Migrar enrichment runs & feasibility_reports
    c.execute("UPDATE lead_enrichment_runs SET lead_id = ? WHERE lead_id = ?", (survivor_id, duplicate_id))
    c.execute("UPDATE feasibility_reports SET lead_id = ? WHERE lead_id = ?", (survivor_id, duplicate_id))
    if _table_exists(conn, "solution_cluster_members"):
        c.execute("DELETE FROM solution_cluster_members WHERE lead_id = ?", (duplicate_id,))

    # Remover registo duplicado (childs já migrados)
    c.execute("DELETE FROM lead_signals WHERE lead_id = ?", (duplicate_id,))
    c.execute("DELETE FROM lead_decision_makers WHERE lead_id = ?", (duplicate_id,))
    c.execute("DELETE FROM leads WHERE id = ?", (duplicate_id,))


# =============================================================================
# REGRA 4: HIERARQUIA DE DECISORES & PROMOÇÃO DE EMAIL NOMINAL VS. EMAIL GERAL
# =============================================================================
def enforce_dm_and_nominal_email_on_db(conn: Any, dry_run: bool = False) -> Dict[str, Any]:
    """
    Aplica a Regra 4 sobre todas as leads em PostgreSQL/SQLite:
    - Bloqueia cargos operacionais/RH/estagiários/assistentes;
    - Remove emails externos/desalinhados (gmail, readymag, agências, etc.);
    - Move emails genéricos (geral@, info@, comercial@...) EXCLUSIVAMENTE para `general_email`
      (em `lead_enrichment_runs`);
    - Sempre que exista Decisor Principal nomeado + domínio corporativo válido (+ MX válido ou padrão),
      preenche `leads.contact_email` com o email nominal inferido do decisor.
    """
    c = conn.cursor()
    now = datetime.now(timezone.utc).isoformat()

    # Carregar último run de enriquecimento por lead_id (SQL portável PG + SQLite)
    c.execute(
        """
        SELECT r.id, r.lead_id, r.discovered_domain, r.mx_valid, r.email_pattern, r.general_email
        FROM lead_enrichment_runs r
        INNER JOIN (
            SELECT lead_id, MAX(id) AS max_id
            FROM lead_enrichment_runs
            GROUP BY lead_id
        ) latest ON latest.max_id = r.id
        """
    )
    latest_runs = {int(r["lead_id"]): dict(r) for r in c.fetchall()}

    c.execute("SELECT id, company_name, website, contact_name, contact_role, contact_email FROM leads")
    leads_rows = [dict(r) for r in c.fetchall()]

    blocked_roles_cleared = 0
    external_emails_cleared = 0
    generic_moved_to_general = 0
    nominal_emails_promoted = 0

    for lead in leads_rows:
        lid = int(lead["id"])
        web = str(lead.get("website") or "")
        run = latest_runs.get(lid) or {}
        raw_dom = _extract_domain(str(run.get("discovered_domain") or web))
        comp_dom = normalize_root_domain(raw_dom) or raw_dom
        if comp_dom and is_third_party_website(comp_dom):
            comp_dom = ""
        mx_valid = bool(run.get("mx_valid"))
        pattern = str(run.get("email_pattern") or "first.last").strip() or "first.last"
        existing_gen_email = str(run.get("general_email") or "").strip().lower()

        cname = str(lead.get("contact_name") or "").strip()
        crole = str(lead.get("contact_role") or "").strip()
        cemail = str(lead.get("contact_email") or "").strip().lower()

        new_cname = cname
        new_crole = crole
        new_cemail = cemail
        new_gen_email = existing_gen_email

        # 1. Bloquear cargos operacionais / RH / estagiários / assistentes ou tentar promover DM elegível se placeholder
        need_dm_lookup = (crole and is_excluded_decision_maker_role(crole)) or (not is_valid_human_dm_name(cname))
        if need_dm_lookup:
            was_excluded_role = bool(crole and is_excluded_decision_maker_role(crole))
            c.execute(
                """
                SELECT full_name, role, email FROM lead_decision_makers
                WHERE lead_id = ? AND fit_score >= 40
                ORDER BY is_primary DESC, fit_score DESC
                """,
                (lid,),
            )
            replacement = None
            for dm in c.fetchall():
                if not is_excluded_decision_maker_role(str(dm[1] or "")) and is_valid_human_dm_name(str(dm[0] or "")):
                    replacement = dm
                    break
            if replacement:
                new_cname = str(replacement[0])
                new_crole = str(replacement[1] or "Direção Técnica / I&D")
                rep_em = str(replacement[2] or "").strip().lower()
                if rep_em and not is_generic_email(rep_em, comp_dom):
                    new_cemail = rep_em
                if was_excluded_role:
                    blocked_roles_cleared += 1
            elif was_excluded_role:
                new_cname = "Por enriquecer (Waterfall)"
                new_crole = "Direção I&D / Técnica"
                new_cemail = ""
                blocked_roles_cleared += 1

        # 2. Validar domínio do Email Decisor (bloquear gmail, readymag, agências externas)
        if new_cemail:
            if is_blocked_email_domain(new_cemail) or (comp_dom and not is_valid_corporate_email(new_cemail, comp_dom)):
                new_cemail = ""
                external_emails_cleared += 1

        # 3. Se Email Decisor for genérico (geral@, info@, empresa@empresa...) OU não existir DM nomeado,
        # mover EXCLUSIVAMENTE para Email Geral
        if new_cemail and (is_generic_email(new_cemail, comp_dom) or not is_valid_human_dm_name(new_cname)):
            if not new_gen_email:
                new_gen_email = new_cemail
            new_cemail = ""
            generic_moved_to_general += 1

        # 4. Se existir Decisor Principal nomeado + domínio corporativo raiz com MX válido, promover email nominal inferido
        if is_valid_human_dm_name(new_cname) and comp_dom and not new_cemail:
            mx_ok = mx_valid or (not run) or _check_mx_cached(comp_dom)
            if mx_ok:
                inferred = _build_inferred_email(new_cname, comp_dom, pattern)
                if inferred and is_valid_corporate_email(inferred, comp_dom) and not is_generic_email(inferred, comp_dom):
                    new_cemail = inferred
                    nominal_emails_promoted += 1

        if not dry_run:
            if (new_cname, new_crole, new_cemail) != (cname, crole, cemail):
                c.execute(
                    "UPDATE leads SET contact_name = ?, contact_role = ?, contact_email = ?, updated_at = ? WHERE id = ?",
                    (new_cname, new_crole, new_cemail, now, lid),
                )
            if new_gen_email and new_gen_email != existing_gen_email:
                if run.get("id"):
                    c.execute(
                        "UPDATE lead_enrichment_runs SET general_email = ? WHERE id = ?",
                        (new_gen_email, int(run["id"])),
                    )
                else:
                    c.execute(
                        """
                        INSERT INTO lead_enrichment_runs (
                            lead_id, status, discovered_domain, mx_valid, email_pattern, general_email,
                            general_phone, company_linkedin, sources_trace_json, candidates_count, executed_at
                        ) VALUES (?, 'hygiene_migrated', ?, 1, ?, ?, '', '', '[]', 0, ?)
                        """,
                        (lid, comp_dom, pattern, new_gen_email, now),
                    )
            if is_valid_human_dm_name(new_cname) and new_cemail and not is_generic_email(new_cemail):
                c.execute(
                    """
                    UPDATE lead_decision_makers
                    SET email = ?
                    WHERE lead_id = ? AND LOWER(full_name) = LOWER(?) AND (COALESCE(email, '') = '' OR email LIKE 'info@%' OR email LIKE 'geral@%')
                    """,
                    (new_cemail, lid, new_cname),
                )

    if not dry_run:
        # Purgar também candidatos com cargos excluídos ou domínios externos na tabela lead_decision_makers
        c.execute("SELECT id, role, email FROM lead_decision_makers")
        bad_dm_ids = []
        for dm in c.fetchall():
            if is_excluded_decision_maker_role(str(dm[1] or "")):
                bad_dm_ids.append(int(dm[0]))
        if bad_dm_ids:
            placeholders = ",".join("?" for _ in bad_dm_ids)
            c.execute(f"DELETE FROM lead_decision_makers WHERE id IN ({placeholders})", tuple(bad_dm_ids))
        conn.commit()

    # Calcular estatísticas finais de emails nominais vs genéricos
    c.execute("SELECT contact_name, contact_email FROM leads")
    final_rows = c.fetchall()
    total_leads = len(final_rows)
    with_named_dm = 0
    named_dm_with_nominal_email = 0
    nominal_dm_emails = 0
    generic_in_dm_slot = 0
    for r in final_rows:
        nm = str(r[0] or "")
        em = str(r[1] or "").strip().lower()
        has_named = is_valid_human_dm_name(nm)
        if has_named:
            with_named_dm += 1
        if em:
            if is_generic_email(em):
                generic_in_dm_slot += 1
            else:
                nominal_dm_emails += 1
                if has_named:
                    named_dm_with_nominal_email += 1

    c.execute(
        """
        SELECT COUNT(DISTINCT lead_id) FROM lead_enrichment_runs
        WHERE COALESCE(TRIM(general_email), '') != ''
        """
    )
    leads_with_general_email = int(c.fetchone()[0])

    return {
        "blocked_roles_cleared": blocked_roles_cleared,
        "external_emails_cleared": external_emails_cleared,
        "generic_moved_to_general": generic_moved_to_general,
        "nominal_emails_promoted": nominal_emails_promoted,
        "total_leads": total_leads,
        "with_named_dm": with_named_dm,
        "named_dm_with_nominal_email": named_dm_with_nominal_email,
        "nominal_dm_emails": nominal_dm_emails,
        "generic_remaining_in_dm_slot": generic_in_dm_slot,
        "leads_with_general_email": leads_with_general_email,
        "nominal_rate_among_named_dm_pct": round(100.0 * named_dm_with_nominal_email / max(1, with_named_dm), 1),
        "nominal_vs_generic_in_dm_slot_pct": round(100.0 * nominal_dm_emails / max(1, nominal_dm_emails + generic_in_dm_slot), 1),
    }


# =============================================================================
# REGRA 5: MIGRAÇÃO COMPLETA DE HIGIENIZAÇÃO & REVALIDAÇÃO (PT + ES)
# =============================================================================
def run_full_database_hygiene_migration(dry_run: bool = True, db_path: Optional[str] = None) -> Dict[str, Any]:
    conn = get_db_connection(db_path or DB_PATH)
    c = conn.cursor()

    c.execute(
        """
        SELECT id, company_name, nif, website, sector, city,
               UPPER(TRIM(COALESCE(country, 'PT'))) AS country,
               signal_origin, substrate_material, technical_challenge,
               lead_score, scientist_approved, proposal_generated, contact_name
        FROM leads
        ORDER BY id ASC
        """
    )
    all_leads = [dict(r) for r in c.fetchall()]
    before_counts = {"PT": sum(1 for x in all_leads if x["country"] == "PT"), "ES": sum(1 for x in all_leads if x["country"] == "ES")}

    # --- FASE A: Porta de Admissão Industrial, Consistência Setor vs Atividade & Regra 3 (URLs de Terceiros) ---
    non_industrial_to_remove: List[Tuple[int, str, str, str, str]] = []
    sector_fixes: List[Tuple[int, str, str, str]] = []
    third_party_urls_stripped: List[Tuple[int, str, str]] = []
    removal_reasons: Dict[str, int] = {}

    for lead in all_leads:
        admitted, reason, suggested_sec = evaluate_industrial_admission(
            company_name=str(lead.get("company_name") or ""),
            website=str(lead.get("website") or ""),
            sector=str(lead.get("sector") or ""),
            activity_text=f"{lead.get('substrate_material') or ''} {lead.get('technical_challenge') or ''}",
            country=lead["country"],
            signal_origin=str(lead.get("signal_origin") or ""),
            allow_strip_third_party_url=True,
        )
        if not admitted:
            non_industrial_to_remove.append((int(lead["id"]), lead["country"], lead["company_name"], str(lead.get("website") or ""), reason))
            cat = reason.split(":")[0]
            removal_reasons[cat] = removal_reasons.get(cat, 0) + 1
        else:
            if suggested_sec and suggested_sec != lead.get("sector"):
                sector_fixes.append((int(lead["id"]), lead["company_name"], str(lead.get("sector") or ""), suggested_sec))
            wb = str(lead.get("website") or "").strip()
            if wb and is_third_party_website(wb):
                third_party_urls_stripped.append((int(lead["id"]), lead["company_name"], wb))
                lead["website"] = ""

    removed_ids_set = {x[0] for x in non_industrial_to_remove}
    if not dry_run:
        if non_industrial_to_remove:
            del_ids = [x[0] for x in non_industrial_to_remove]
            ph = ",".join("?" for _ in del_ids)
            for child in ("lead_signals", "lead_decision_makers", "lead_enrichment_runs", "feasibility_reports", "solution_cluster_members"):
                if _table_exists(conn, child):
                    c.execute(f"DELETE FROM {child} WHERE lead_id IN ({ph})", tuple(del_ids))
            c.execute(f"DELETE FROM leads WHERE id IN ({ph})", tuple(del_ids))
        for lid, _nm, _old_s, new_s in sector_fixes:
            c.execute("UPDATE leads SET sector = ? WHERE id = ?", (new_s, lid))
        for lid, _nm, _bad_url in third_party_urls_stripped:
            c.execute("UPDATE leads SET website = '' WHERE id = ?", (lid,))
        conn.commit()

    # --- FASE B: Resolução Canónica de Entidades & Fusão de Duplicados Sem Perda ---
    remaining_leads = [x for x in all_leads if int(x["id"]) not in removed_ids_set]

    def _completeness_rank(x: Dict[str, Any]) -> Tuple[int, int, int, int, int, int]:
        return (
            int(x.get("scientist_approved") or 0),
            int(x.get("proposal_generated") or 0),
            1 if normalize_tax_id(str(x.get("nif") or "")) else 0,
            1 if is_valid_human_dm_name(str(x.get("contact_name") or "")) else 0,
            int(x.get("lead_score") or 0),
            -int(x["id"]),
        )

    remaining_leads.sort(key=_completeness_rank, reverse=True)
    seen_nif: Dict[str, int] = {}
    seen_dom: Dict[str, int] = {}
    seen_name_by_ctry: Dict[Tuple[str, str], int] = {}
    seen_names_list_by_ctry: Dict[str, List[Tuple[str, int]]] = {"PT": [], "ES": []}

    merges: List[Tuple[int, int, str, str, str]] = []
    merge_reasons: Dict[str, int] = {}

    for lead in remaining_leads:
        lid = int(lead["id"])
        ctry = lead["country"]
        nif_k = normalize_tax_id(str(lead.get("nif") or ""))
        dom_k = normalize_root_domain(str(lead.get("website") or ""))
        name_k = normalize_canonical_company_name(str(lead.get("company_name") or ""))

        matched_surv: Optional[int] = None
        m_reason = ""

        if nif_k and len(nif_k) >= 8 and nif_k in seen_nif:
            matched_surv = seen_nif[nif_k]
            m_reason = "nif_exact"
        elif dom_k and dom_k in seen_dom:
            matched_surv = seen_dom[dom_k]
            m_reason = "domain_exact"
        elif name_k and len(name_k) >= 4:
            if (ctry, name_k) in seen_name_by_ctry:
                matched_surv = seen_name_by_ctry[(ctry, name_k)]
                m_reason = "name_exact"
            else:
                for prev_nm, prev_id in seen_names_list_by_ctry.get(ctry, []):
                    if abs(len(prev_nm) - len(name_k)) <= 3:
                        ratio = SequenceMatcher(None, name_k, prev_nm).ratio()
                        if ratio >= 0.90:
                            matched_surv = prev_id
                            m_reason = "name_fuzzy_90"
                            break

        if matched_surv is not None and matched_surv != lid:
            merges.append((matched_surv, lid, ctry, str(lead.get("company_name") or ""), m_reason))
            merge_reasons[m_reason] = merge_reasons.get(m_reason, 0) + 1
            if not dry_run:
                merge_lead_into_survivor(conn, matched_surv, lid, m_reason)
        else:
            if nif_k and len(nif_k) >= 8:
                seen_nif[nif_k] = lid
            if dom_k:
                seen_dom[dom_k] = lid
            if name_k and len(name_k) >= 4:
                seen_name_by_ctry[(ctry, name_k)] = lid
                seen_names_list_by_ctry.setdefault(ctry, []).append((name_k, lid))

    if not dry_run:
        conn.commit()

    # --- FASE C: Hierarquia de Decisores & Promoção de Emails Nominais vs. Gerais ---
    dm_email_stats = enforce_dm_and_nominal_email_on_db(conn, dry_run=dry_run)

    c.execute("SELECT UPPER(TRIM(COALESCE(country, 'PT'))), COUNT(*) FROM leads GROUP BY UPPER(TRIM(COALESCE(country, 'PT')))")
    after_counts = {str(r[0]): int(r[1]) for r in c.fetchall()}
    conn.close()

    return {
        "dry_run": dry_run,
        "before_counts": before_counts,
        "after_counts": after_counts if not dry_run else {
            "PT": before_counts["PT"] - sum(1 for x in non_industrial_to_remove if x[1] == "PT") - sum(1 for x in merges if x[2] == "PT"),
            "ES": before_counts["ES"] - sum(1 for x in non_industrial_to_remove if x[1] == "ES") - sum(1 for x in merges if x[2] == "ES"),
        },
        "non_industrial_removed_count": len(non_industrial_to_remove),
        "non_industrial_by_country": {
            "PT": sum(1 for x in non_industrial_to_remove if x[1] == "PT"),
            "ES": sum(1 for x in non_industrial_to_remove if x[1] == "ES"),
        },
        "removal_reasons": dict(sorted(removal_reasons.items(), key=lambda kv: -kv[1])),
        "sample_removed": [
            {"id": i, "country": ct, "company_name": nm, "website": wb, "reason": rs}
            for i, ct, nm, wb, rs in non_industrial_to_remove[:25]
        ],
        "sector_consistency_fixes": [
            {"id": i, "company_name": nm, "old_sector": os_, "new_sector": ns_}
            for i, nm, os_, ns_ in sector_fixes[:15]
        ],
        "third_party_urls_stripped": [
            {"id": i, "company_name": nm, "stripped_url": u}
            for i, nm, u in third_party_urls_stripped[:20]
        ],
        "duplicates_merged_count": len(merges),
        "duplicates_by_country": {
            "PT": sum(1 for x in merges if x[2] == "PT"),
            "ES": sum(1 for x in merges if x[2] == "ES"),
        },
        "merge_reasons": merge_reasons,
        "sample_merged": [
            {"survivor_id": s, "duplicate_id": d, "country": ct, "duplicate_name": nm, "reason": rs}
            for s, d, ct, nm, rs in merges[:25]
        ],
        "dm_and_email_hygiene": dm_email_stats,
    }


if __name__ == "__main__":
    dry = "--apply" not in sys.argv
    out = run_full_database_hygiene_migration(dry_run=dry)
    print(json.dumps(out, ensure_ascii=False, indent=2))
