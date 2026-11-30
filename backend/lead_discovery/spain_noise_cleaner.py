"""
Limpeza cirúrgica e Blacklist reforçada para leads de Espanha (ES).

Remove da base de dados espanhola qualquer entrada que não seja uma empresa
industrial privada (revistas, jornais, diretórios, universidades, centros
tecnológicos, clústeres, organismos públicos, dicionários, plataformas genéricas
e títulos de notícias sem correspondência industrial).
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from db_core import get_db_connection
from scientific_engine.config import DB_PATH
from .enrichment import _extract_domain, _strip_accents

# 1. Revistas, jornais, portais de notícias, imprensa setorial, feiras e diretórios
ES_BLACKLIST_MEDIA_AND_DIRECTORIES = (
    "auto-revista", "envaspres", "revistabeautyprof", "beautyprof", "revistavpc",
    "revistaplasticosmodernos", "plasticosmodernos", "newspackaging", "diariodeburgos",
    "diariodecastillayleon", "agronews", "atresmedia", "rtve.", "pagina66", "estoeselche",
    "paxinasgalegas", "eurocarne", "harodigital", "marketing4food", "elconfidencial",
    "ondacero", "vivirenelche", "todoalicante", "foodretail", "revistamercados",
    "oleorevista", "farmaindustrial", "imprempres", "logisticaprofesional", "eventseye",
    "feriasinfo", "tecnoaqua", "pmfarma", "plastics-rubber", "makingpharmaspain",
    "eltextil", "poscosecha", "interempresas", "alimarket", "expansion.com",
    "eleconomista.es", "cincodias", "elpais.com", "elmundo.es", "abc.es", "lavanguardia",
    "elperiodico", "20minutos", "europapress", "efe.com", "larazon.es", "lasprovincias",
    "levante-emv", "informacion.es", "diarioinformacion", "farodevigo", "lavozdegalicia",
    "elcorreo.com", "diariovasco", "heraldo.es", "laverdad.es", "ideal.es", "diariosur",
    "diariodesevilla", "diariodecadiz", "diariodemallorca", "diariodenavarra",
    "noticiasdenavarra", "larioja.com", "elnortedecastilla", "eldiario.es", "publico.es",
    "okdiario", "vozpopuli", "theobjective", "bolsamania", "dirigentesdigital",
    "emprendedores.es", "compromisorse", "corresponsables", "residuosprofesional",
    "retema.es", "aguasresiduales", "ambientum", "futurenviro", "industriaspesqueras",
    "infopack.es", "ide-e.com", "packagingnews", "packagingeurope", "plasticsnews",
    "chemeurope", "quimica.es", "industriasquimicas", "quimicaysociedad", "modaes",
    "pinkermoda", "noticierotextil", "revistacalzado", "revistadelcalzado", "sweetpress",
    "tecnifood", "qcom.es", "financialfood", "distribucionactualidad", "granconsumo",
    "restauracionnews", "profesionalhoreca", "vinetur", "tecnovino", "mercacei",
    "olimerca", "agrodigital", "agroinformacion", "agropopular", "chilebio", "intereconomia",
    "economiadigital", "valenciaplaza", "alicanteplaza", "castellonplaza", "murciaplaza",
    "galiciapress", "elprogreso.es", "diariodepontevedra", "atlantico.net", "laopinioncoruna",
    "elidealgallego", "diariodeferrol", "diariodearousa", "elcorreogallego", "nosdiario",
    "galiciaconfidencial", "mundiario", "elespanol.com", "libertaddigital", "cope.es",
    "cadenaser.com", "antena3.com", "telecinco.es", "lasexta.com", "cuatro.com",
    "eldebatedehoy", "eldebate.com", "huffingtonpost", "esdiario", "periodistadigital",
    "blueprintexhibits", "smarthotel", "ikonic360", "eventbrite", "meetup.com",
    "10times.com", "tradefairdates", "nferias.com", "feriaonline", "kompass.com",
    "einforma.com", "axesor.es", "infocif.es", "iberinform", "empresia.es",
    "guiaempresas", "paginasamarillas", "qdq.com", "europages", "directindustry",
    "alibaba.com", "amazon.", "mercadolibre", "proveedoresdeportugal", "cylex",
    "vulka.es", "infoisinfo", "yalwa", "hotfrog", "empresite", "eleconomista",
    "expansion", "datacentric", "sabi.bvdinfo", "dnb.com", "zoominfo", "crunchbase",
    "glassdoor", "indeed.", "infojobs.", "tecnoempleo", "computrabajo", "jooble",
    "talent.com", "trabajos.com", "adecco", "randstad", "manpower", "hays.",
    "michaelpage", "robertwalters", "kpmg.", "pwc.", "deloitte.", "ey.com",
    "mckinsey", "bcg.com", "bain.com", "garrigues", "cuatrecasas", "uria.com",
    "perezllorca", "zabala.es", "fi-group", "leyton.com", "almira", "evalueinnovacion",
    "eurofunding", "incotec", "finnova", "aristoconsulting", "capital-riesgo.es",
    "ensatec.com", "packnode.org", "envaselia.com", "barcelona-packaging-hub",
    "hispack.com", "equiplast.com", "expoquimia.com", "expoquimica.com", "futurmoda.es",
    "firabarcelona", "ifema.es", "feriavalencia", "bec.eu", "feval.com", "fycma.com",
    "fibes.es", "feriazaragoza", "feriamurcia", "ifa-alicante", "ifevi.com",
    "revistajaraysedal", "revistaindustria", "revistahosteleria", "revistalimentaria",
    "foodnews", "just-food", "foodnavigator", "cosmeticsdesign", "cosmeticsbusiness",
    "premiumbeautynews", "specialchem", "plasticsportal", "european-coatings",
    "coatingsworld", "paintcoatingsindustry", "pulpandpaper", "euwid", "fastmarkets",
    "icis.com", "spglobal", "statista.com", "ibisworld", "marketresearch", "mordorintelligence",
    "grandviewresearch", "prnewswire", "businesswire", "globenewswire", "efeagro",
    "agrodiario", "revistaaral", "aral.es", "alforja", "campogalego", "campocyl",
    "elperiodicodearagon", "elperiodicodemediterraneo", "diariodeibiza", "diariodeleon",
    "diariopalentino", "diariodeavila", "diariodesoria", "diariodelaltoaragon",
    "diariodejerez", "diariodealmeria", "diariodehuelva", "eldiariomontanes",
    "elcomercio.es", "lne.es", "regio7.cat", "diaridegirona", "diaridetarragona",
    "segre.com", "el9nou.cat", "vilaweb.cat", "naciodigital", "ara.cat", "elpuntavui",
    "ccma.cat", "3cat.cat", "eitb.eus", "crtvg.es", "canalsur.es", "telemadrid.es",
    "apuntmedia.es", "ib3.org", "rtpa.es", "rtvcyl.es", "aragontv.es", "cmmedia.es",
    "canalextremadura", "7tvregiondemurcia", "rtvc.es", "serma.net", "cotacreativa.es",
    "thekollective.es", "expecto.es",
)

# 2. Universidades, centros tecnológicos, clústeres, associações e organismos públicos
ES_BLACKLIST_INSTITUTIONS = (
    "packnet.es", "packnet",
    "usc.es", "uvigo.es", "udc.es", "uji.es", "umh.es", "upv.es", "uv.es", "ua.es",
    "ub.edu", "uab.cat", "upc.edu", "upf.edu", "udg.edu", "urv.cat", "ucm.es",
    "upm.es", "uam.es", "uc3m.es", "urjc.es", "uah.es", "usal.es", "uva.es", "ubu.es",
    "unileon.es", "unizar.es", "ehu.eus", "unavarra.es", "unirioja.es", "us.es",
    "ugr.es", "uma.es", "uco.es", "uca.es", "ual.es", "ujaen.es", "uhu.es", "um.es",
    "upct.es", "uniovi.es", "unican.es", "unex.es", "uclm.es", "ull.es", "ulpgc.es",
    "uib.es", "uned.es", "deusto.es", "mondragon.edu", "unav.es", "comillas.edu",
    "ceu.es", "ie.edu", "iese.edu", "esade.edu", "eada.edu", "csic.es", "ciemat.es",
    "inta.es", "inia.es", "irta.cat", "azti.es", "neiker.eus", "cnta.es", "itg.es",
    "ceteca.net", "aimplas.", "aitex.", "inescop.", "itene.", "ainia.", "eurecat.",
    "tecnalia.", "gaiker.", "cidetec.", "leitat.", "cetim.", "aicia.", "itcl.",
    "ctag.", "ctnc.", "cetem.", "aidimme.", "ibv.org", "aiju.", "andaltec.",
    "fedit.", "redidi.", "tekniker.", "ikerlan.", "vicomtech.", "ceit.es", "cener.com",
    "ain.es", "naitec.", "ita.es", "itainnova.", "aitiiip.", "aitiip.", "itma.",
    "idonial.", "prodintec.", "ctcic.", "ctme.", "cartif.", "cidaut.", "itacyl.",
    "cetemas.", "anfaco.", "anfaco-cecopesca", "cetmar.", "aimen.", "gradiant.",
    "energylab.", "ctag.com", "citic.", "imdea.", "fundacioncajamar", "fundaula",
    "ine.es", "sepe.es", "cnmc.es", "bde.es", "femp.es", "ceoe.es", "cev.es",
    "femeval.es", "afe.es", "ecoembes", "ecovidrio", "sigre.", "cicloplast.",
    "anaip.", "feique.", "aspapel.", "fice.", "aecork.", "stanpa.", "fiab.",
    "asefapi.", "avep.es", "cep-plasticos.", "packagingcluster.", "clusterenvase.",
    "beautycluster.", "ateval.", "modacc.", "avecal.", "clusaga.", "vitartis.",
    "clusterfoodmasi.", "quimacova.", "chemmed", "sernauto.", "ciac.cat",
    "avia.com.es", "acicae.", "ceaga.", "facyl.", "gob.es", "gov.es", "europa.eu",
    "gencat.cat", "gva.es", "euskadi.eus", "xunta.gal", "juntadeandalucia",
    "comunidad.madrid", "jcyl.es", "aragon.es", "navarra.es", "larioja.org",
    "carm.es", "asturias.es", "cantabria.es", "juntaex.es", "castillalamancha.es",
    "caib.es", "gobiernodecanarias", "cdti.es", "icex.es", "ivace.es", "spri.eus",
    "igape.es", "accio.gencat", "camara.es", "camaravalencia", "camaramadrid",
    "cambrabcn", "camarabilbao", "camarazaragoza", "camarasevilla", "camaravigo",
    "camaracoruna", "red.es", "enisa.es", "ico.es", "cesce.es", "cofides.es",
    "aenor.com", "une.org", "enac.es", "oepm.es", "epo.org", "wipo.int",
    "plasticseurope", "cefic.org", "cepi.org", "euratex.eu", "cosmeticseurope",
    "fooddrinkeurope", "clepa.eu", "acea.auto", "feve.org", "foment.com",
    "pimec.org", "cepyme.es", "ceim.es", "confebask.es", "ceg.es", "cea.es",
    "ceoe-cepyme", "femepa", "femete", "fremm", "femeval", "asime.es", "metalasturias",
    "fvem.es", "ade.es", "fedea.net", "funcas.es", "cajamar.es", "caixabank",
    "bancosantander", "bbva.es", "bancosabadell", "bankinter", "unicaja",
    "abanca.com", "kutxabank", "ibercaja", "cajarural", "mapfre", "mutua.es",
)

# 3. Dicionários, plataformas de vídeo, redes sociais, subdomínios de imprensa/blog
ES_BLACKLIST_INVALID_PLATFORMS = (
    "merriam-webster", "dictionary.com", "rae.es", "wordreference", "linguee",
    "deepl.com", "wikipedia.org", "wikimedia.org", "wiktionary.org", "vimeo.com",
    "youtube.com", "youtu.be", "tiktok.com", "instagram.com", "facebook.com",
    "twitter.com", "x.com", "linkedin.com", "pinterest.com", "slideshare.net",
    "issuu.com", "scribd.com", "github.com", "gitlab.com", "medium.com",
    "wordpress.com", "blogspot.com", "wixsite.com", "google.com", "bing.com",
    "yahoo.com", "adobe.com", "microsoft.com", "apple.com", "dropbox.com",
    "whatsapp.com", "telegram.org", "reddit.com", "quora.com", "flickr.com",
    "soundcloud.com", "spotify.com", "ivoox.com", "substack.com", "linktr.ee",
    "bit.ly", "t.co", "tinyurl.com", "canva.com", "figma.com", "notion.so",
    "typeform.com", "surveymonkey.com", "mailchimp.com", "hubspot.com",
    "salesforce.com", "zendesk.com", "shopify.com", "prestashop.com",
    "woocommerce.com", "godaddy.com", "ionos.es", "arsys.es", "dinahosting.com",
    "siteground", "cloudflare.com", "amazonaws.com",
)

BAD_SUBDOMAIN_PREFIXES = (
    "press.", "news.", "newsroom.", "media.", "blog.", "agenda.", "portal.",
    "sede.", "transparencia.", "biblioteca.", "repositorio.", "digital.",
    "revista.", "diario.", "catedra", "campus.", "alumni.", "empleo.",
    "jobs.", "careers.", "tienda.", "shop.", "store.", "docs.", "help.",
    "support.", "status.", "community.", "forum.", "wiki.", "events.",
)

BAD_DOMAIN_SUBSTRINGS = (
    "revista", "diario", "noticias", "periodico", "prensa", "press",
    "cluster", "asociacion", "federacion", "confederacion", "fundacion",
    "camara", "ayuntamiento", "ajuntament", "diputacion", "gobierno",
    "ministerio", "conselleria", "consejeria", "universidad", "universitat",
    "politecnica", "instituto", "centro-tecnologico", "centrotecnologico",
    "colegio", "sindicato", "ong", "feria", "congreso", "salon-",
    "turismo", "hotel", "hostal", "restaurante", "inmobiliaria",
    "abogados", "asesoria", "consultoria", "seguros", "banco",
)

GENERIC_EXACT_NAMES = {
    "vimeo", "socio", "socios", "asociado", "asociados", "miembro", "miembros",
    "cnae", "inicio", "home", "contacto", "empresa", "empresas", "nosotros",
    "productos", "servicios", "actualidad", "noticias", "noticia", "blog",
    "feria", "expositor", "expositores", "hispack", "equiplast", "expoquimia",
    "expoquimica", "futurmoda", "cdti", "bdns", "perte", "cluster", "clúster",
    "pdf", "boletin", "boe", "indice", "directorio", "catalogo", "catálogo",
    "login", "acceso", "privacidad", "cookies", "aviso legal", "mapa web",
    "beauty cluster", "packaging cluster", "clusaga", "food+i", "chemmed",
    "vitartis", "quimacova", "ateval", "modacc", "avecal", "aecork", "asefapi",
    "anaip", "feique", "aspapel", "fice", "stanpa", "fiab", "cicloplast",
    "aimplas", "aitex", "inescop", "itene", "ainia", "eurecat", "tecnalia",
    "gaiker", "cnta", "itg", "ceteca", "ecoembes", "femeval", "ceoe", "cev",
    "afe", "ine", "sepe", "cnmc", "bde", "femp", "sernauto", "ciac", "avia",
    "acicae", "ceaga", "facyl", "es", "spain", "españa", "espanha",
}

HEADLINE_VERBS_OR_PHRASES = (
    " firman ", " firma ", " celebra ", " celebrará ", " reivindica ", " impulsa ",
    " lidera ", " presenta ", " anuncia ", " gana ", " invierte ", " recibe ",
    " participa en ", " estará en ", " apuesta por ", " lanza ", " abre ", " cierra ",
    " crece ", " sube ", " baja ", " analiza ", " destaca ", " explica ", " muestra ",
    " la feria de ", " el sector del ", " el sector de ", " presencia en ferias ",
    " guía de ", " guia de ", " qué es ", " que es ", " cómo ", " como hacer ",
    " listado de ", " directorio de ", " empresas asociadas ", " socios de ",
    " seis generaciones ", " pacto para ", " informe sobre ", " noticias de ",
    " actualidad de ", " novedades de ", " edición de ", " edicion de ",
)

LEGAL_OR_INDUSTRIAL_NAME_MARKERS = (
    " s.a", " s.l", " s.l.u", " s.l.p", " s.coop", " s.a.u", " sa", " sl", " slu",
    " gmbh", " ltd", " inc", " corp", " group", " grupo", " industrias", " industria",
    " plasticos", " plásticos", " polimeros", " polímeros", " quimica", " química",
    " quimicos", " químicos", " laboratorios", " laboratorio", " envases", " embalajes",
    " packaging", " pinturas", " barnices", " recubrimientos", " adhesivos",
    " textiles", " textil", " tejidos", " hilados", " calzado", " suelas",
    " corcho", " papel", " carton", " cartón", " cosmetica", " cosmética",
    " alimentacion", " alimentación", " conservas", " lacteos", " lácteos",
    " bodegas", " bebidas", " componentes", " automocion", " automoción",
    " composites", " espumas", " caucho", " gomas", " resinas", " tintas",
    " inyeccion", " inyección", " extrusion", " extrusión", " manufacturas",
    " transformados", " derivados", " soluciones", " tecnologias", " tecnologías",
)


def _normalize_host(website: str) -> str:
    raw = (website or "").strip().lower()
    if not raw:
        return ""
    if "://" not in raw:
        raw = "https://" + raw
    try:
        host = (urlparse(raw).netloc or "").lower().strip()
    except Exception:
        host = ""
    if host.startswith("www."):
        host = host[4:]
    return host.split(":")[0]


def _domain_matches(host: str, dom: str, marker: str) -> bool:
    m = marker.strip().lower()
    if not m:
        return False
    if m.endswith("."):
        # Prefixo de domínio (ex: 'aimplas.', 'rtve.')
        return dom.startswith(m) or host.startswith(m) or f".{m}" in host
    if "." in m:
        # Domínio exato ou subdomínio (evita falsos positivos como 't.co' em 'gruart.com')
        return host == m or dom == m or host.endswith(f".{m}") or dom.endswith(f".{m}")
    # Stem longo sem ponto (ex: 'auto-revista', 'revistabeautyprof', 'merriam-webster')
    return m in host or m in dom


def classify_es_lead_noise(company_name: str, website: str, signal_origin: str = "") -> Tuple[bool, str]:
    """
    Avalia se uma lead ES é ruído (não-fabricante / media / instituição / inválida).
    Retorna `(is_noise, reason)`.
    """
    host = _normalize_host(website)
    dom = _extract_domain(website) or host
    name_raw = (company_name or "").strip()
    name_norm = _strip_accents(name_raw).lower().strip()

    if not dom or "." not in dom:
        return True, "sem_dominio_valido"

    # TLDs não-industriais (universidades, governo, associações/ONGs)
    if dom.endswith((".edu", ".edu.es", ".gob.es", ".gov", ".gov.es", ".mil", ".org", ".org.es", ".int")):
        return True, f"tld_nao_industrial:{dom}"

    # Subdomínios de imprensa/blog/portal institucional
    for pref in BAD_SUBDOMAIN_PREFIXES:
        if host.startswith(pref):
            return True, f"subdominio_nao_corporativo:{host}"

    # Listas explícitas de media, instituições e plataformas inválidas (boundary-safe)
    for marker in ES_BLACKLIST_MEDIA_AND_DIRECTORIES:
        if _domain_matches(host, dom, marker):
            return True, f"media_ou_diretorio:{marker}"
    for marker in ES_BLACKLIST_INSTITUTIONS:
        if _domain_matches(host, dom, marker):
            return True, f"instituicao_ou_cluster:{marker}"
    for marker in ES_BLACKLIST_INVALID_PLATFORMS:
        if _domain_matches(host, dom, marker):
            return True, f"plataforma_invalida:{marker}"

    # Substrings fortes no domínio (ex: revistaxxx, diarioxxx, clusterxxx)
    dom_base = dom.split(".")[0]
    for sub in BAD_DOMAIN_SUBSTRINGS:
        if sub in dom_base:
            return True, f"padrao_dominio_nao_industrial:{sub}"

    # Nome genérico exato ou sigla sem correspondência industrial
    if not name_norm or len(name_norm) <= 2 or name_norm in GENERIC_EXACT_NAMES:
        return True, f"nome_generico:{name_raw}"
    if name_norm in ("our history", "quienes somos", "about us", "sobre nosotros", "premios", "awards"):
        return True, f"nome_generico:{name_raw}"

    # Nomes que são claramente instituições/revistas/feiras/prémios pelo texto
    inst_name_markers = (
        "universidad ", "universitat ", "centro tecnologico", "centro tecnológico",
        "instituto tecnologico", "instituto tecnológico", "asociacion ", "asociación ",
        "federacion ", "federación ", "confederacion ", "confederación ",
        "camara de comercio", "cámara de comercio", "ayuntamiento de", "diputacion de",
        "diputación de", "ministerio de", "gobierno de", "junta de ", "generalitat ",
        "revista ", "diario ", "periodico ", "periódico ", "noticias ", "feria ",
        "salon internacional", "salón internacional", "congreso ", "clúster ", "cluster ",
        "fundacion ", "fundación ", "colegio oficial", "beauty awards", "premios ",
    )
    for im in inst_name_markers:
        if im in name_norm:
            return True, f"nome_instituicao_ou_media:{im.strip()}"

    # Títulos de notícias / frases longas sem marcador empresarial
    padded = f" {name_norm} "
    has_legal_or_ind = any(m in padded for m in LEGAL_OR_INDUSTRIAL_NAME_MARKERS)
    if any(v in padded for v in HEADLINE_VERBS_OR_PHRASES):
        return True, f"titulo_noticia:{name_raw[:50]}"
    if "..." in name_raw or "?" in name_raw or "!" in name_raw:
        return True, f"pontuacao_noticia:{name_raw[:50]}"

    words = [w for w in re.split(r"\s+", name_norm) if w]
    if len(words) >= 7 and not has_legal_or_ind:
        return True, f"frase_longa_sem_empresa:{name_raw[:50]}"

    return False, ""


def repair_es_company_name_if_event_tagged(company_name: str, website: str) -> Optional[str]:
    """
    Se uma empresa real tiver o título poluído com o nome de uma feira
    (ex: 'Synthelast en FUTURMODA Octubre 2026' -> 'Synthelast'), limpa o nome.
    """
    raw = (company_name or "").strip()
    low = _strip_accents(raw).lower()
    event_tokens = ("futurmoda", "hispack", "equiplast", "expoquimia", "expoquimica", "2023", "2024", "2025", "2026", "2027")
    if not any(t in low for t in event_tokens):
        return None
    # Tentar extrair parte antes de " en FUTURMODA" / " - " / " | "
    cleaned = re.split(r"\s+(?:en|at|in)\s+(?:futurmoda|hispack|equiplast|expoquimia|expoquimica)", raw, flags=re.IGNORECASE)[0]
    cleaned = re.sub(r"\b(?:futurmoda|hispack|equiplast|expoquimia|expoquimica|feria|barcelona|elche|alicante|octubre|mayo|202\d)\b", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"[\|\-–—:/®]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) >= 3 and _strip_accents(cleaned).lower() not in GENERIC_EXACT_NAMES:
        return cleaned[:80]
    # Fallback limpo a partir do domínio corporativo validado
    dom = _extract_domain(website)
    if dom:
        stem = dom.split(".")[0].replace("-", " ").replace("_", " ").strip()
        if len(stem) >= 3 and stem.lower() not in GENERIC_EXACT_NAMES:
            return stem.title()
    return None


def clean_es_noise_leads(dry_run: bool = False, db_path: Optional[str] = None) -> Dict[str, Any]:
    """Audita e remove (ou simula em dry_run) todas as leads ES não-industriais no PostgreSQL."""
    conn = get_db_connection(db_path or DB_PATH)
    c = conn.cursor()
    c.execute(
        """
        SELECT id, company_name, website, signal_origin, sector
        FROM leads
        WHERE UPPER(TRIM(COALESCE(country, 'PT'))) = 'ES'
        ORDER BY id ASC
        """
    )
    rows = [dict(r) for r in c.fetchall()]

    to_delete: List[Tuple[int, str, str, str]] = []
    to_repair: List[Tuple[int, str, str]] = []
    reason_counts: Dict[str, int] = {}

    for r in rows:
        lid = int(r["id"])
        cname = str(r.get("company_name") or "")
        web = str(r.get("website") or "")
        orig = str(r.get("signal_origin") or "")

        is_noise, reason = classify_es_lead_noise(cname, web, orig)
        if is_noise:
            # Verificar se o domínio é corporativo limpo e só o nome tinha tag de feira
            if reason.startswith(("nome_generico", "nome_instituicao_ou_media", "titulo_noticia")):
                repaired = repair_es_company_name_if_event_tagged(cname, web)
                if repaired:
                    # Re-testar sem o nome poluído
                    still_noise, _ = classify_es_lead_noise(repaired, web, orig)
                    if not still_noise:
                        to_repair.append((lid, cname, repaired))
                        continue
            to_delete.append((lid, cname, web, reason))
            cat = reason.split(":")[0]
            reason_counts[cat] = reason_counts.get(cat, 0) + 1
        else:
            repaired = repair_es_company_name_if_event_tagged(cname, web)
            if repaired and repaired != cname:
                to_repair.append((lid, cname, repaired))

    deleted_count = 0
    repaired_count = 0
    if not dry_run:
        if to_delete:
            del_ids = [x[0] for x in to_delete]
            placeholders = ",".join("?" for _ in del_ids)
            for child_table in ("lead_signals", "lead_decision_makers", "lead_enrichment_runs", "feasibility_reports"):
                try:
                    c.execute(f"DELETE FROM {child_table} WHERE lead_id IN ({placeholders})", tuple(del_ids))
                except Exception:
                    conn.rollback()
            c.execute(f"DELETE FROM leads WHERE id IN ({placeholders})", tuple(del_ids))
            deleted_count = len(del_ids)

        for lid, _old_name, new_name in to_repair:
            c.execute("UPDATE leads SET company_name = ? WHERE id = ?", (new_name, lid))
            repaired_count += 1

        conn.commit()

    c.execute("SELECT COUNT(*) FROM leads WHERE UPPER(TRIM(COALESCE(country, 'PT'))) = 'ES'")
    remaining_es = int(c.fetchone()[0])
    conn.close()

    return {
        "dry_run": dry_run,
        "scanned_es": len(rows),
        "flagged_noise": len(to_delete),
        "deleted_count": deleted_count,
        "repaired_names_count": repaired_count if not dry_run else len(to_repair),
        "remaining_es": remaining_es if not dry_run else (len(rows) - len(to_delete)),
        "reason_breakdown": dict(sorted(reason_counts.items(), key=lambda kv: -kv[1])),
        "sample_removed": [
            {"id": lid, "company_name": nm, "website": wb, "reason": rs}
            for lid, nm, wb, rs in to_delete[:25]
        ],
        "sample_repaired": [
            {"id": lid, "old_name": old_n, "new_name": new_n}
            for lid, old_n, new_n in to_repair[:15]
        ],
    }


if __name__ == "__main__":
    import json
    import sys

    dry = "--apply" not in sys.argv
    res = clean_es_noise_leads(dry_run=dry)
    print(json.dumps(res, ensure_ascii=False, indent=2))
