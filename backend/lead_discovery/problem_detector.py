"""
Detetor Estrito de Evidência de Problema / Necessidade Não Resolvida (Science 351).

Regra fundamental de qualificação:
- Uma empresa NÃO se torna Lead por mera aplicabilidade regulamentar (ex.: CAE/dimensão abrangida pelo PPWR),
  por pertencer a uma associação/diretório (APIP, BCSD, COTEC), nem por notícias institucionais/RH ou vagas operacionais de turno.
- Só há Lead quando existe pelo menos um sinal probatório que evidencie um PROBLEMA, DIFICULDADE, DÉFICE,
  SUBSTITUIÇÃO OBRIGATÓRIA, INCIDENTE/PRESSÃO AMBIENTAL ou NECESSIDADE ATIVA DE I&D POR RESOLVER.
"""
from difflib import SequenceMatcher
import re
from typing import Any, Dict, List, Tuple
import urllib.parse

from bs4 import BeautifulSoup
from difflib import SequenceMatcher
import requests

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

# Padrões que denunciam ruído de PR, RH, prémios ou boilerplate de navegação (NUNCA comprovam um problema técnico)
NON_PROBLEM_NOISE_PATTERNS = (
    "atrativa para trabalhar",
    "mais atrativa",
    "great place to work",
    "melhores empresas para trabalhar",
    "distinguida como",
    "distinguido como",
    "distinguida internacionalmente",
    "galardoada",
    "galardoado",
    "vencedor do prémio",
    "prémio de excelência",
    "top employer",
    "ecovadis",
    "consulte o relatório",
    "consulte aqui a infografia",
    "aviso geral de proteção de dados",
    "política de cookies",
    "política de privacidade",
    "livro de reclamações",
    "favorecimento por parte de",
    "anulação de multa",
    "cartel no setor",
    "aniversário",
    "patrocina",
    "table 1:",
    "table 2:",
    "economia circular / resíduos & efluentes",
    "desafios internacionais",
    "transformar desafios em resultados",
    "enfrentar os desafios com resiliência",
    "ano letivo",
    "abertura do ano",
    "o desafio de criar valor",
    "faze clan",
    "draft5",
    "cerveja com anticorpos",
    "para substituir vacina",
    "metrópoles",
    "chuvas ácidas",
    "marés negras",
    "resíduos radioativos",
    "economizar energia traz benefícios",
    "business areas household utilities",
    "news contacts contact recruitment",
    "sustainability 101 report",
    "about who we are",
    "certificações clientes perguntas frecuentes",
    "sectores petróleo y gas",
    "verification statement",
    "resíduos não perigosos",
    "resíduos perigosos cód",
)

DIRECTORY_BOILERPLATE_PATTERNS = (
    "compromisso esg bcsd",
    "gestão e valorização de resíduos industriais",
    "gestão, tratamento e valorização de resíduos urbanos",
    "transformação da cortiça e ao desenvolvimento",
)

_PR_ANNIVERSARY_RE = re.compile(r"\b(?:faz|celebra|comemora|assinala)\s+\d+\s+anos\b", re.I)
_EXPIRED_DEADLINE_RE = re.compile(r"(?:application\s+deadline|prazo\s+de\s+candidatura)\s*[:\-]?\s*(?:\d{1,2}\s+[a-zçãõé]+\s+)?202[0-5]\b", re.I)

# Prémios, distinções e reconhecimento institucional sem conteúdo técnico/I&D acionável
AWARD_RECOGNITION_PATTERNS = (
    "wins prize",
    "wins a prize",
    "wins the biggest",
    "worldwide prize",
    "wins award",
    "won award",
    "recebe reconhecimento",
    "reconhecimento internacional",
    "reconhecimento nacional",
    "innovation awards",
    "esg awards",
    "forbes green esg awards",
    "vencedor do prémio",
    "vencedora do prémio",
    "vence prémio",
    "venceu prémio",
    "prémios -",
    "prémios design",
    "cinco estrelas",
    "escolha do consumidor",
    "pme líder",
    "pme excelência",
    "premiado nos",
    "premiada nos",
    "award winner",
)
_AWARD_VERB_NOUN_RE = re.compile(
    r"\b(?:wins?|won|vence|venceu|recebe|recebeu|conquista|conquistou|galardoad[oa]?|premiad[oa]?|awarded)\b"
    r".{0,45}\b(?:prize|award|pr[eé]mio|reconhecimento|distin[cç][aã]o|trof[eé]u|galard[aã]o)\b",
    re.I,
)

# Páginas institucionais genéricas ("Sobre nós", "Empresa", "Política de sustentabilidade" genérica)
_GENERIC_INSTITUTIONAL_TITLE_RE = re.compile(
    r"^(?:sobre\s+n[oó]s|about\s+us|who\s+we\s+are|quem\s+somos|a\s+empresa|empresa\s*[\|\-]|"
    r"corporate\s*[\|\-]|institucional|pol[ií]tica\s+de\s+sustentabilidade|pr[eé]mios\b|certifica[cç][oõ]es\b|"
    r"contactos?\b|contacts?\b|home\s*[\|\-])",
    re.I,
)
_GENERIC_INSTITUTIONAL_SUBSTRINGS = (
    "| about us",
    "- about us",
    "about us -",
    "about us |",
    "| sobre nós",
    "- sobre nós",
    "sobre nós -",
    "sobre nós |",
    "política de sustentabilidade",
    "politica de sustentabilidade",
    "sustainability policy",
)
_GENERIC_INSTITUTIONAL_PATH_RE = re.compile(
    r"/(?:sobre(?:-nos|-n[oó]s)?|about(?:-us)?|quem-somos|who-we-are|a-empresa|empresa|corporate|"
    r"institucional|politica-de-sustentabilidade|sustainability-policy|premios[^/]*|"
    r"certificacoes[^/]*|contactos?|contacts?)(?:\.html?)?/?$",
    re.I,
)

# Sinais que comprovam substância técnica / I&D / métrica real (resgatam páginas que contenham estas provas)
_CONCRETE_RD_PROGRAM_MARKERS = (
    "cordis",
    "prr",
    "plano de recuperação",
    "compete 2030",
    "compete 2020",
    "portugal 2030",
    "pt2030",
    "sifide",
    "horizon europe",
    "h2020",
    "pacto de inovação",
    "agenda mobilizadora",
    "texp@ct",
    "textended",
    "bioshoes4all",
    "from fossil to forest",
    "linhas de inovação",
)
_QUANTITATIVE_PCT_RE = re.compile(r"\b\d+(?:[.,]\d+)?\s*%")
_MATERIAL_TECH_ANCHORS = (
    "pcr", "recicl", "recycl", "pfas", "flúor", "fluor", "plástic", "plastic", "polímer", "polymer",
    "embalag", "packaging", "revestiment", "coating", "barreira", "barrier", "adesiv", "adhesive",
    "solvente", "solvent", "cov", "voc", "isocianato", "isocyanate", "resina", "resin",
    "bio-based", "biobased", "biodegradáv", "biodegradab", "compostáv", "compostab", "monomaterial",
    "compósit", "composit", "têxtil", "textile", "fibra", "fiber", "efluente", "wastewater",
    "subproduto", "byproduct", "by-product", "tensioativ", "surfactant", "elastóm", "elastomer",
    "borracha", "rubber", "espuma", "foam", "vulcaniz", "cortiça", "cork", "calçado", "footwear",
    "formulaç", "formulat", "novos materiais", "new materials", "substituição de", "reformulação",
    "reach", "ppwr", "laborat", "i&d", "r&d",
)

# Problemas já resolvidos, projetos inaugurados/concluídos, prémios ou soluções comerciais já à venda
# (Nestes casos a empresa já resolveu ou está a vender a solução — não há dor aberta para a Science 351)
SOLVED_OR_SHIPPED_PATTERNS = (
    "inaugura ",
    "inaugurou ",
    "inaugurates ",
    "entrou em funcionamento",
    "conclui projeto",
    "concluiu projeto",
    "conclui o projeto",
    "consegue resultados",
    "já implementou",
    "permite eliminar",
    "acolhe um projeto-piloto",
    "lança nova linha",
    "lançou nova",
    "as nossas soluções",
    "ver detalhe",
    "we guarantee",
    "c30 circular films",
    "c30 films",
    "allocate 30%",
    "minimal water-intensive",
    "were able to achieve",
    "achieved sustainable growth",
    "substituição regular",
    "manutenção aos filtros",
    "carried out the assessment",
)

# Temas fora do escopo I&D de Materiais/Química/Formulações da Science 351
# (Ex.: energia/caldeiras/biomassa, contabilidade Scope 3 pura, robótica COVID, manutenção HVAC, logística)
NON_SCIENCE351_DOMAIN_PATTERNS = (
    "central de biomassa",
    "painéis solares",
    "energia fotovoltaica",
    "parque solar",
    "frota elétrica",
    "carbon footprint assessment",
    "assessment of scope 3",
    "scope 3 carbon footprint",
    "purchased goods and services by",
    "gases renovables",
    "petróleo y gas",
    "documentación técnica",
    "tecnologia robotizada",
    "sars-cov-2",
    "covid-19",
    "delivery and production bottlenecks",
    "geopolitical tension",
    "sistemas de ventilação",
    "ensaios físico-químicos em amostras ambientais",
    "software developer",
    "full stack",
    "frontend",
    "backend",
    "ui/ux",
    "ux/ui",
    "devops",
    "cibersegurança",
    "cybersecurity",
    "realidade virtual",
    "virtual reality",
    "desenvolvimento de software",
    "engenharia informática",
    "scope 1 e 2",
    "scope 1 & 2",
    "autoconsumo fotovoltaico",
    "caldeira de biomassa",
    "central termoelétrica",
    "ver oferta",
    "ofertas em destaque",
)

# Padrões de vagas puramente operacionais / QC / laboratório de ensaios terceiros / substituição temporária
ROUTINE_JOB_REJECT_PATTERNS = (
    "licença maternidade",
    "substituição temporária",
    "atividades em escolas",
    "estudantes universitários",
    "docentes",
    "educador/a",
    "professor",
    "operador de embalagem",
    "operador de produção",
    "operador industrial",
    "embalador",
    "fiel de armazém",
    "empilhador",
    "limpeza",
    "analista de laboratório de turno",
    "laboratório - turno",
    "laboratório controlo de qualidade",
    "controlo de qualidade",
    "inspetor de qualidade",
    "quality control technician",
    "ações corretivas e preventivas",
    "ensaios físico-químicos em amostras ambientais",
)

# Categorias reais de problemas por resolver COM fit direto para a I&D da Science 351
# (Química, Materiais, Embalagens/Polímeros, Revestimentos PFAS-free, Têxteis, Efluentes/Resíduos valorizáveis)
PROBLEM_CATEGORY_RULES: List[Tuple[str, int, Tuple[str, ...]]] = [
    (
        "Passivo / Pressão Ambiental & Incidente",
        92,
        (
            "coima",
            "multa ambiental",
            "queixa de odores",
            "queixa ambiental",
            "mau cheiro",
            "poluição industrial",
            "crime ambiental",
            "contaminação industrial",
            "descarga de efluentes",
            "águas residuais perigosas",
            "eliminação de águas residuais",
            "resíduos perigosos",
            "passivo ambiental",
            "falha na reciclagem",
            "recolha de produto",
            "embargo",
            "lamas industriais",
        ),
    ),
    (
        "Substituição Química / Material Obrigatória",
        90,
        (
            "substituição de pfas",
            "substituição de solventes",
            "substituição de plástico",
            "substituição de plásticos",
            "substituição de bopet",
            "substituição de bopa",
            "substituição de matérias-primas",
            "substituir plástico",
            "substituir pfas",
            "substituir solventes",
            "substituir microplásticos",
            "para substituir pfas",
            "para substituir plástico",
            "eliminação de pfas",
            "eliminar pfas",
            "eliminação pendente de revestimentos",
            "eliminação pendente",
            "livre de flúor",
            "pfas-free",
            "sem solventes",
            "bpa-ni",
            "alternativa ao plástico",
            "alternativas ao plástico",
            "alternative to plastic",
            "alternativa biodegradável",
            "revestimentos plásticos",
            "plásticos de uso único",
            "microplásticos",
            "reformulação de",
            "incompatibilidade química",
            "compatibilização de",
            "replace pfas",
            "replace plastic",
        ),
    ),
    (
        "Défice / Lacuna ESG ou Meta Por Atingir",
        86,
        (
            "vs meta",
            "abaixo da meta",
            "ainda não recicláv",
            "meta pcr",
            "meta de redução de plástico",
            "meta de reciclabilidade",
            "lacuna esg",
            "lacuna técnica",
            "lacuna na reciclagem",
            "défice de reciclagem",
            "principal desafio",
            "desafio ambiental",
            "desafio de reciclagem",
            "combater poluição",
            "combater o desperdício",
            "valorização de subprodutos",
        ),
    ),
    (
        "Desafio Técnico / I&D por Resolver",
        85,
        (
            "desenvolvimento de novos produtos",
            "desenvolvimento de novas formulações",
            "projetos de i&d de materiais",
            "redução de refugo",
            "resolução de problemas técnicos",
            "conformidade reach",
            "conformidade ppwr",
            "reduction of textile waste",
            "major contributor to global water consumption",
            "an innovative polymer",
            "toxic-free alternative",
            "need to replace",
            "struggling to recycle",
        ),
    ),
]


_NAV_MENU_WORDS = (
    "grupo", "quem somos", "onde estamos", "liderança", "inovação", "estratégia",
    "location", "leadership", "innovation", "strategy", "ethics", "about us",
    "who we are", "contactos", "contacts", "download", "carreiras", "careers",
    "notícias", "news", "media", "imprensa", "sobre nós", "inicio", "home",
    "política de", "ethics and", "sustainability report", "relatório de gestão",
)

_EMOJI_RE = re.compile(
    "[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]+",
    flags=re.UNICODE,
)

_LOOSE_TIMESTAMP_RE = re.compile(
    r"(?:\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+20\d{2}\b"
    r"|\b\d{1,2}\s+de\s+(?:Janeiro|Fevereiro|Março|Marco|Abril|Maio|Junho|Julho|Agosto|Setembro|Outubro|Novembro|Dezembro)\s+de\s+20\d{2}\b)",
    re.IGNORECASE,
)

_GENERIC_CSR_FLUFF_PATTERNS = (
    "creating value in portugal begins long before",
    "defendemos o consumo responsável",
    "sabe mais aqui sobre consumo responsável",
    "a cultura de superação que nos move",
    "aposta constante na inovação e nas pessoas",
    "somos a empresa do setor das bebidas que mais investiu",
    "encontramos a alternativa sustentável para o presente e futuro",
)

_ESG_PRESS_TECH_ANCHORS = (
    "embalag", "packaging", "envase", "polímer", "polymer", "plástic", "plastic",
    "recicl", "recycl", "pcr", "pfas", "flúor", "fluor", "solvente", "solvent",
    "biocompósit", "biocomposit", "biopolímer", "biopolymer", "bioplástic", "bioplastic",
    "subproduto", "byproduct", "by-product", "ppwr", "reach", "einf", "csrd", "svhc",
    "adesiv", "adhesive", "revestiment", "coating", "barreira", "barrier",
    "têxtil", "textile", "fibra", "fiber", "compósit", "composit", "resina", "resin",
    "borracha", "rubber", "elastóm", "elastomer", "cortiça", "cork",
    "efluente", "águas residuais", "wastewater", "biodegrad", "compost", "monomaterial",
    "formulaç", "formulat", "microplástic", "cov", "voc", "isocianat", "tensioativ",
    "huella de carbono", "descarboniza", "economia circular", "valorização de resíduos",
    "resíduos industriais", "dreche", "celulósic", "celulos",
)

_REGULATORY_DEADLINE_RE = re.compile(r"\b20(?:2[6-9]|3[05]|40)\b")

# Regra 1: Padrões de conquistas passadas, prémios, certificações antigas e autopromoção institucional
# (NUNCA constituem sinal de abertura de lead nem "lacuna" técnica)
_ACHIEVEMENT_SELF_PROMO_PATTERNS = (
    "primeira empresa",
    "primeiro fabricante",
    "primera empresa",
    "pioneira em",
    "pioneiro em",
    "pioneira na",
    "pioneiro na",
    "liderar o setor",
    "líder de mercado",
    "líder mundial",
    "lider mundial",
    "líder em ",
    "lider en ",
    "maior fábrica",
    "maior grupo",
    "força de inovação",
    "força na inovação",
    "uma estratégia sólida",
    "grupo virado para o futuro",
    "da nossa aposta na inovação nascem",
    "da nossa aposta pela inovação nascem",
    "produtos que se destacam pela inovação",
    "produtos inovadores e de alta qualidade",
    "compromisso com a qualidade",
    "a winning partnership",
    "atribuído pela scs",
    "obtiene el sello de pyme innovadora",
    "el sello de pyme innovadora",
    "sello pyme innovadora",
    "cómo solicitar el sello",
    "todo sobre el sello",
    "ha distinguido a ",
    "melhor organização innovadora",
    "mejor organización innovadora",
    "organiza um open day",
    "secretário de estado do trabalho visita",
    "no jogo do galo, basta uma linha",
    "nutanix disaster recovery",
    "transition to data",
    "implementação iso 9001",
    "certificação iso 9001",
    "certificación iso 9001",
    "certificação iso 14001",
    "social start in",
    "información y herramientas para el emprendedor",
    "sustainability 101",
    "tailored to market demand",
)

_HISTORICAL_FOUNDING_RE = re.compile(
    r"\b(?:desde|fundada\s+em|fundada\s+en|em\s+atividade\s+desde)\s+(?:18\d\d|19\d\d|20[01]\d)\b",
    re.IGNORECASE,
)

_SELF_PROMO_TITLES = {
    "produtos inovadores",
    "company",
    "medical",
    "investidores",
    "apresentação",
    "sustainability 101",
    "oportunidades de carreira",
    "comercial sénior",
    "inovação",
}

_OPEN_PAIN_RESCUE_MARKERS = (
    "lacuna", "ainda não", "não adequada", "não recicláv", "défice", "defice",
    "substituir", "substituição", "eliminar", "eliminação", "reformul", "compatibiliz",
    "gargalo", "barreira", "repolpáv", "pfas", "svhc", "ppwr", "reach", "ley 7/2022",
    "einf", "csrd", "0% desperdício", "valorização de subprodutos", "valorização de resíduos",
    "desarrollará materiales", "desarrollar nuevos materiales", "reducción de plástico",
    "meta de ", "até 202", "até 203", "hasta 202", "hasta 203", "em 2026", "en 2026",
    "resíduos industriais", "dreche", "revestimento barreira", "monomaterial",
)

# Projetos / programas de I&D fora do escopo de materiais/química/embalagens da Science 351
_OUT_OF_SCOPE_RD_MARKERS = (
    "smartencity",
    "smart city",
    "smart cities",
    "social start in",
    "disaster recovery",
    "nutanix",
    "eficiência energética direcionada",
    "autoconsumo fotovoltaico",
    "central de biomassa",
    "programa qualifica",
    "open day e 'pitch'",
    "obra civil",
    "facility services",
    "transition to data",
    "no jogo do galo",
    "visita cindo",
    "sello de pyme innovadora",
    "cómo solicitar el sello",
    "todo sobre el sello",
    "información y herramientas para el emprendedor",
    "obtiene el sello de pyme innovadora",
)

_RD_MATERIALS_SCOPE_MARKERS = (
    "polímer", "polymer", "plástic", "plastic", "embalag", "packaging", "envase",
    "celul", "papel", "cartão", "carton", "fossil to forest", "bioshoes4all", "texp@ct",
    "textended", "h2color", "rehap", "nanocoatings", "revitalise", "susaan", "recicl",
    "recycl", "pcr", "bioplástic", "biopolímer", "biocompósit", "compósit", "composit",
    "revestiment", "coating", "barreira", "barrier", "pfas", "adesiv", "adhesiv",
    "resina", "resin", "tinta", "pintura", "verniz", "borracha", "elastóm", "calçado",
    "calzado", "curtume", "cuero", "têxtil", "textil", "fibra", "cortiça", "corcho",
    "subproduto", "subproducto", "agroaliment", "biodegrad", "compost", "solvente",
    "tensioativ", "cosmétic", "detergent", "química", "quimic", "materiai", "materiales",
    "perte", "bdns", "cdti", "embalagem do futuro", "pacto da bioeconomia azul",
    "greenauto", "lusitano", "ecomaterial", "monomaterial", "formulaç", "formulac",
)


def is_achievement_or_self_promo_signal(
    signal_type: str,
    source_name: str,
    title: str,
    excerpt: str,
) -> Tuple[bool, str]:
    """
    Regra 1: Conquistas passadas, prémios, certificações antigas ou marketing institucional
    (ex.: 'primeira empresa a...', 'desde 1968...', 'produtos inovadores') NUNCA constituem
    sinal de abertura de lead nem podem ser rotulados como 'lacuna'.
    """
    st_low = (signal_type or "").strip().lower()
    t_str = (title or "").strip()
    t_low = t_str.lower()
    e_str = (excerpt or "").strip()
    e_low = e_str.lower()
    comb = f"{t_low} {e_low}"

    # Apenas aplicar a sinais de ESG/Gestão/Imprensa/I&D/PYME (não a badges de diretórios oficiais nem patentes/vagas)
    is_checkable = any(
        k in st_low
        for k in ("relatório esg", "relatorio esg", "relatório de gestão", "relatorio de gestao", "einf", "imprensa", "projeto i&d", "pyme innovadora", "cordis")
    )
    if not is_checkable:
        return False, ""

    # Excertos com dor aberta / meta futura / lacuna técnica concreta são preservados (exceto ruído óbvio de selos/prémios)
    has_open_pain = any(m in comb for m in _OPEN_PAIN_RESCUE_MARKERS)

    # Títulos puramente de marketing / catálogo / carreiras / feiras
    if (
        t_low in _SELF_PROMO_TITLES
        or "at the exhibition" in t_low
        or t_low.startswith(("sharpak ", "rolo de vácuo", "sacos de vácuo", "comercial sénior", "oportunidades de carreira"))
    ) and not has_open_pain:
        return True, "Página institucional/catálogo de produto ou marketing sem dor técnica aberta."

    # Padrões explícitos de conquista passada, selo, prémio ou texto autopromocional
    if any(pat in comb for pat in _ACHIEVEMENT_SELF_PROMO_PATTERNS):
        # Selos PYME/Prémios/IT/Eventos são sempre rejeitados mesmo que mencionem 'inovação'
        if any(hard in comb for hard in ("sello de pyme innovadora", "sello pyme innovadora", "cómo solicitar el sello", "todo sobre el sello", "disaster recovery", "no jogo do galo", "visita cindo", "transition to data", "social start in", "primeira empresa", "atribuído pela scs", "tailored to market demand")):
            return True, "Conquista passada, certificação/selo ou texto autopromocional sem dor técnica aberta."
        if not has_open_pain:
            return True, "Texto autopromocional ou conquista institucional sem lacuna técnica aberta."

    # Histórico institucional ("desde 1968...", "fundada em 1982...") sem lacuna nem meta futura
    if _HISTORICAL_FOUNDING_RE.search(comb) and not has_open_pain:
        return True, "Histórico institucional de fundação sem dor técnica ou meta futura aberta."

    return False, ""


def extract_rd_project_display_name(signal: Dict[str, Any]) -> str:
    """Extrai o nome real legível do projeto/consórcio de I&D a partir de um sinal validado."""
    st = (signal.get("signal_type") or "").strip()
    sn = (signal.get("source_name") or "").strip()
    t = (signal.get("title") or "").strip()
    ex = (signal.get("excerpt") or "").strip()
    comb_low = f"{st} {sn} {t} {ex}".lower()

    known_projects = (
        ("from fossil to forest", "From Fossil to Forest (PRR)"),
        ("bioshoes4all", "BioShoes4All (PRR)"),
        ("texp@ct", "TEXP@CT (PRR)"),
        ("textended", "tExtended (CORDIS UE)"),
        ("h2color", "H2COLOR (CORDIS UE)"),
        ("embalagem do futuro", "Agenda Embalagem do Futuro (PRR)"),
        ("bioeconomia azul", "Pacto da Bioeconomia Azul (PRR)"),
        ("greenauto", "GreenAuto (PRR)"),
        ("lusitano", "Agenda Lusitano (PRR)"),
        ("produtech r3", "PRODUTECH R3 (PRR)"),
    )
    for needle, nice in known_projects:
        if needle in comb_low:
            return nice

    # CORDIS: "Consórcio CORDIS UE (ACRONIMO) — ..." ou "Projeto Europeu ACRONIMO: ..."
    m_cordis = re.search(r"Cons[óo]rcio\s+CORDIS\s+UE\s*\(([^)]+)\)", t, re.IGNORECASE)
    if m_cordis:
        return f"{m_cordis.group(1).strip()} (CORDIS UE)"
    m_proj_eu = re.search(r"Projeto\s+Europeu\s+([A-Za-z0-9\-_]+)", t, re.IGNORECASE)
    if m_proj_eu:
        return f"{m_proj_eu.group(1).strip()} (CORDIS UE)"

    # BDNS / PERTE / CDTI
    if "bdns" in comb_low or "perte" in comb_low or "cdti" in comb_low:
        m_perte = re.search(r"(PERTE\s+[A-Za-zÁÉÍÓÚáéíóúñÑ\s]{3,32})", f"{t} {ex}", re.IGNORECASE)
        if m_perte:
            return f"{m_perte.group(1).strip()} (BDNS/CDTI)"
        if "cdti" in comb_low:
            return "Projeto I+D+i CDTI / BDNS"
        return "Convocatória I+D+i BDNS / PERTE"

    if "compete" in comb_low or "portugal 2030" in comb_low or "pt2030" in comb_low:
        return f"{t[:52]} (PT2030/Compete)"
    if "prr" in comb_low:
        return f"{t[:52]} (PRR)"
    return t[:58] or sn[:58] or st


def validate_rd_project_open_pain(
    signal_type: str,
    source_name: str,
    title: str,
    excerpt: str,
    lead_sector: str = "",
    lead_directive: str = "",
) -> Tuple[bool, str, str]:
    """
    Regra 1 & 2: A mera participação num projeto de I&D (PRR, PT2030, CDTI, BDNS, CORDIS)
    NÃO abre lead por si só. Só valida oportunidade se existir escopo de materiais/química/embalagens
    com gargalo técnico aberto, prazo regulatório vinculativo em risco (PPWR, REACH, PFAS, ESPR, ELV)
    ou necessidade de scale-up industrial / apropriação exclusiva de IP fora do consórcio.

    Devolve: (is_valid, project_display_name, triggering_technical_pain)
    """
    st = (signal_type or "").strip()
    sn = (source_name or "").strip()
    t = (title or "").strip()
    ex = (excerpt or "").strip()
    comb_low = f"{st} {sn} {t} {ex}".lower()
    ctx_low = f"{comb_low} {(lead_sector or '').lower()} {(lead_directive or '').lower()}"

    # 1. Rejeitar projetos claramente fora de escopo (Smart Cities, energia pura, TI, formação, selos/prémios)
    if any(oos in comb_low for oos in _OUT_OF_SCOPE_RD_MARKERS):
        return False, "", "Projeto fora do escopo I&D de materiais/química ou mera distinção/selo sem dor aberta."

    # 2. Rejeitar conquistas / autopromoção disfarçadas de I&D
    is_ach, ach_reason = is_achievement_or_self_promo_signal(st, sn, t, ex)
    if is_ach:
        return False, "", ach_reason

    # 3. Exigir encaixe real em materiais/química/embalagens/circularidade industrial
    has_materials_scope = any(mk in comb_low for mk in _RD_MATERIALS_SCOPE_MARKERS)
    has_binding_reg = any(reg in ctx_low for reg in ("ppwr", "reach", "pfas", "espr", "elv", "ley 7/2022"))
    # Para CORDIS/Projeto I&D PT/PYME Innovadora, exigir evidência de materiais no próprio sinal (não apenas no setor genérico da lead)
    st_low = st.lower()
    if st_low in ("cordis i&d", "projeto i&d pt", "pyme innovadora (ministerio ciencia)"):
        if not has_materials_scope:
            return False, "", "Participação genérica em I&D sem gargalo aberto de materiais, formulação química ou embalagens."
        # Projetos CORDIS específicos conhecidos sem dor química/materiais Science 351 (ex: INGUMA sensores/máquinas, FIBRESHIP naval)
        if any(non_chem in comb_low for non_chem in ("(inguma)", "(fibreship)", "(smartencity)")):
            return False, "", "Consórcio CORDIS fora do domínio de formulação química/polímeros/embalagens da Science 351."

    if not (has_materials_scope or has_binding_reg):
        return False, "", "Participação em I&D sem dor técnica aberta ou prazo regulatório vinculativo."

    proj_name = extract_rd_project_display_name({
        "signal_type": st, "source_name": sn, "title": t, "excerpt": ex,
    })

    # 4. Explicitar a Dor Técnica Despoletadora concreta (Regra 2)
    if any(k in ctx_low for k in ("from fossil to forest", "celul", "papel", "cartão", "carton", "barreira", "pfas")):
        pain = "Substituição de barreiras fluoradas (PFAS) e camadas plásticas em substratos celulósicos por dispersões repolpáveis, exigindo formulação proprietária e scale-up fora do consórcio (PPWR)."
    elif any(k in ctx_low for k in ("textended", "texp@ct", "h2color", "têxtil", "textil", "fibra")):
        pain = "Reciclabilidade e deslaminagem de têxteis multimaterial / acabamentos sem PFAS e tinturaria limpa, exigindo compatibilização química e apropriação exclusiva de IP industrial (ESPR/REACH)."
    elif any(k in ctx_low for k in ("bioshoes4all", "calçado", "calzado", "borracha", "sola", "elastóm", "curtume")):
        pain = "Formulação de compósitos elastoméricos/reciclados e adesivos sem solventes/isocianatos para calçado sustentável, com foco em desempenho mecânico e redução de refugo em moldação (ESPR/REACH)."
    elif any(k in ctx_low for k in ("embalagem do futuro", "pcr", "plástic", "plastic", "embalag", "envase", "polímer", "monomaterial")):
        pain = "Compatibilização química de resinas recicladas pós-consumo (PCR) e conversão para embalagens monomaterial recicláveis sem perda de barreira ou selagem térmica (PPWR / Ley 7/2022)."
    elif any(k in ctx_low for k in ("nanocoatings", "rehap", "resina", "coating", "revestiment", "tinta", "pintura", "adesiv", "compósit", "composit", "termoestables")):
        pain = "Reformulação de resinas, revestimentos ou compósitos de base biológica/sem COVs ou SVHC, exigindo validação reológica e scale-up industrial com IP 100% exclusiva (REACH/ESPR)."
    elif any(k in ctx_low for k in ("subproduto", "agroaliment", "bioeconomia", "dreche", "alimento", "bebida")):
        pain = "Valorização química de subprodutos agroalimentares em biopolímeros/ingredientes funcionais e adaptação de embalagens alimentares às metas vinculativas de reciclabilidade (PPWR / Ley 7/2022)."
    elif any(k in ctx_low for k in ("greenauto", "automóvel", "automoc", "elv")):
        pain = "Substituição de polímeros/espumas e revestimentos automóvel com SVHC por compósitos reciclados e leves compatíveis com o regulamento ELV e requisitos OEM."
    else:
        pain = f"Scale-up industrial (TRL 4→7), otimização de formulação/materiais e apropriação exclusiva de IP fora do consórcio para cumprimento regulatório ({lead_directive or 'PPWR/REACH'})."

    return True, proj_name, pain


def sanitize_signal_excerpt(text: str) -> str:
    """Remove emojis, timestamps soltos de scraping e fragmentos quebrados ('Risco Regulatório: e.')."""
    raw = (text or "").strip()
    if not raw:
        return ""
    cleaned = _EMOJI_RE.sub(" ", raw)
    cleaned = re.sub(r"Risco\s+Regulat[óo]rio\s*:\s*[a-z]{1,2}\.?", " ", cleaned, flags=re.IGNORECASE)
    cleaned = _LOOSE_TIMESTAMP_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" \t\r\n·|•-")
    return cleaned


def _looks_like_nav_menu(text: str) -> bool:
    """Deteta excertos de menus/navegação HTML (ex: sequências com '·' ou '|' como 'Grupo · Quem Somos · Liderança')."""
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    if len(cleaned) < 20:
        return True
    low = cleaned.lower()
    # Sequências de navegação separadas por '·' ou '|'
    sep_dots = cleaned.count("·")
    sep_pipes = cleaned.count("|")
    if sep_dots >= 2:
        nav_hits = sum(1 for nw in _NAV_MENU_WORDS if nw in low)
        if sep_dots >= 3 or nav_hits >= 1:
            return True
    if sep_pipes >= 3:
        nav_hits = sum(1 for nw in _NAV_MENU_WORDS if nw in low)
        if nav_hits >= 1:
            return True
    words = cleaned.split()
    if len(words) >= 6:
        punct_count = sum(cleaned.count(ch) for ch in (".", ";", ":", ","))
        titlecase_ratio = sum(1 for w in words if w[:1].isupper()) / len(words)
        if punct_count == 0 and titlecase_ratio > 0.58:
            return True
    return False


_SOCIAL_VIDEO_DOMAINS = (
    "youtube.com",
    "youtu.be",
    "facebook.com",
    "fb.com",
    "instagram.com",
    "tiktok.com",
    "twitter.com",
    "x.com",
)

_FOOTER_CONGRATS_PATTERNS = (
    re.compile(r"\btodos\s+os\s+direitos\s+reservados\b", re.IGNORECASE),
    re.compile(r"\bpol[íi]tica\s+de\s+privacidade\b", re.IGNORECASE),
    re.compile(r"\bredicom\b", re.IGNORECASE),
    re.compile(r"\bparticular\s+profissional\b", re.IGNORECASE),
    re.compile(r"\bsiga-nos\b", re.IGNORECASE),
    re.compile(r"\b\d[\d.,\s]*\s*views\b", re.IGNORECASE),
    re.compile(r"\b\d[\d.,\s]*\s*visualiza[çc][õo]es\b", re.IGNORECASE),
    re.compile(r"#[a-z0-9áàâãéêíóôõúçñ_]{3,}", re.IGNORECASE),
    re.compile(r"©\s*20\d\d", re.IGNORECASE),
    re.compile(r"\bparab[eé]ns(?:\s+pela\s+conquista)?\b", re.IGNORECASE),
    re.compile(r"\bfelicitamos\b", re.IGNORECASE),
    re.compile(r"\bcandidatura\s+espont[âa]nea\b", re.IGNORECASE),
    re.compile(r"\bgerencie\s+esta\s+vaga\s+gratuitamente\b", re.IGNORECASE),
)

_OLD_CERTIFICATION_RE = re.compile(
    r"\b(?:certifica[çc][aã]o|certificaci[oó]n|certificad[oa]|atribu[íi]do\s+pela)\b.{0,70}\b(201\d|202[0-3])\b",
    re.IGNORECASE,
)

_FUTURE_TARGET_YEAR_RE = re.compile(r"\b20(?:2[5-9]|3[0-9]|40)\b")

_VACANCY_REJECT_PATTERNS = (
    "engenheiro mecânico",
    "engenheiro mecanico",
    "eletromecânico",
    "electromecânico",
    "eletromecanico",
    "electromecanico",
    "manutenção",
    "manutencao",
    "mantenimiento",
    "operador de ",
    "operador(",
    "operador ",
    "operadorarmazem",
    "chefe de turno",
    "afinador",
    "comercial",
    "vendas",
    "ventas",
    "marketing digital",
    "digital marketing",
    "recursos humanos",
    "agente de viagens",
    "candidatura espontânea",
    "estágio académico",
    "quanto custa rebocar",
    "pedra &cal",
    "citado por ",
    "address.",
    "engenheiro civil",
    "empreiteiro",
    "arquiteto",
    "engenheiro químico - produção",
    "engenheiro quimico - producao",
)

_VACANCY_RD_WHITELIST = (
    "i&d",
    "i+d",
    "r&d",
    "investigação e desenvolvimento",
    "investigacion y desarrollo",
    "investigación y desarrollo",
    "formulação",
    "formulacao",
    "formulación",
    "formulador",
    "engenheiro químico",
    "engenheiro quimico",
    "ingeniero químico",
    "ingeniero quimico",
    "químico de",
    "quimico de",
    "engenharia de materiais",
    "engenheiro de materiais",
    "ingeniero de materiales",
    "polímeros",
    "polimeros",
    "polímero",
    "packaging sustentável",
    "embalagem sustentável",
    "embalagens sustentáveis",
    "envase sostenible",
    "assuntos regulatórios",
    "asuntos regulatorios",
    "regulatory affairs",
    "reach",
    "ppwr",
    "laboratório",
    "laboratorio",
    "qualidade de produto",
    "qualidade e produto",
    "calidad de producto",
    "técnico(a) de qualidade",
    "técnico de qualidade",
    "biocompósitos",
    "biopolímeros",
    "engenheiro de produto",
    "ingeniero de producto",
)


def is_blacklisted_social_or_video_url(source_url: str, source_name: str = "") -> bool:
    """Regra 1: Bloqueia completamente URLs de redes sociais e vídeo (YouTube, Facebook, Instagram, TikTok, X/Twitter)."""
    u = (source_url or "").strip()
    if u:
        try:
            host = (urllib.parse.urlparse(u).netloc or "").lower().split(":")[0]
            if host.startswith("www."):
                host = host[4:]
            for dom in _SOCIAL_VIDEO_DOMAINS:
                if host == dom or host.endswith("." + dom):
                    return True
        except Exception:
            pass
    sn = (source_name or "").lower()
    for dom in _SOCIAL_VIDEO_DOMAINS:
        if f"({dom})" in sn or f" {dom}" in sn:
            return True
    return False


def is_footer_congrats_or_self_promo_excerpt(title: str, excerpt: str) -> Tuple[bool, str]:
    """Regra 2: Rejeita rodapés/copyright, hashtags, views, felicitações e certificações anteriores a 2024 sem meta futura."""
    comb = f"{title or ''} {excerpt or ''}".strip()
    if not comb:
        return False, ""
    for pat in _FOOTER_CONGRATS_PATTERNS:
        if pat.search(comb):
            return True, "Excerto contém rodapé/copyright, hashtag, contador de views ou felicitação institucional."
    if _OLD_CERTIFICATION_RE.search(comb) and not _FUTURE_TARGET_YEAR_RE.search(comb):
        return True, "Certificação anterior a 2024 sem meta futura ou dor técnica aberta."
    return False, ""


def is_valid_technical_rd_vacancy(title: str, excerpt: str) -> Tuple[bool, str]:
    """Regra 3: Só aceita vagas de I&D, Formulação, Química, Materiais, Polímeros, Packaging Sustentável,
    Regulatório (REACH/PPWR) ou Laboratório/Qualidade de Produto; descarta manutenção, produção corrente e vendas."""
    comb = f"{title or ''} {excerpt or ''}".lower()
    if any(rej in comb for rej in _VACANCY_REJECT_PATTERNS):
        return False, "Vaga de manutenção fabril, produção corrente, vendas ou perfil fora de I&D/materiais."
    if not any(ok in comb for ok in _VACANCY_RD_WHITELIST):
        return False, "Vaga sem funções explícitas de I&D, formulação, química, materiais, polímeros, regulatório ou laboratório."
    return True, ""


_DOWNLOAD_OR_UI_EXCERPT_PATTERNS = (
    re.compile(r"\bdownload\s+and\s+read\b", re.IGNORECASE),
    re.compile(r"\bread\s+our\s+latest\b", re.IGNORECASE),
    re.compile(r"\bdownload\s+(?:our|the|full)?\s*(?:sustainability|esg|annual|management)?\s*report\b", re.IGNORECASE),
    re.compile(r"\barrow\s*\.", re.IGNORECASE),
    re.compile(r"\bcontact\s+us\s*\.", re.IGNORECASE),
    re.compile(r"\baddress\s*\.", re.IGNORECASE),
    re.compile(r"\bread\s+more\b", re.IGNORECASE),
    re.compile(r"\blearn\s+more\b", re.IGNORECASE),
    re.compile(r"\bmeet\s+our\b.{0,30}\bsolutions\b", re.IGNORECASE),
    re.compile(r"\bcrafted\s+with\s+purpose\b", re.IGNORECASE),
    re.compile(r"\bsaber\s+mais\b", re.IGNORECASE),
    re.compile(r"\bver\s+mais\b", re.IGNORECASE),
    re.compile(r"\bplay\s+video\b", re.IGNORECASE),
    re.compile(r"\bveja\s+o\s+nosso\s+v[íi]deo\b", re.IGNORECASE),
    re.compile(r"\bclique\s+aqui\b|\bclick\s+here\b", re.IGNORECASE),
)

_HOMEPAGE_META_DESC_PATTERNS = (
    re.compile(r"^discover\s+[a-z0-9\s\-&]+,\s+a\s+(?:portuguese|spanish|leading|global|european|family)", re.IGNORECASE),
    re.compile(r"^discover\s+the\s+new\s+", re.IGNORECASE),
    re.compile(r"\bcombining\s+innovation\s+and\s+sustainability\b", re.IGNORECASE),
    re.compile(r"\boffering\s+innovative,\s+sustainable\b", re.IGNORECASE),
    re.compile(r"\ba\s+leader\s+in\b.{0,50}\boffering\s+innovative\b", re.IGNORECASE),
    re.compile(r"\bdestaca-se\s+pelo\s+desenvolvimento\s+de\s+solu[çc][õo]es\s+criativas\b", re.IGNORECASE),
    re.compile(r"\btecidos\s+que\s+contam\s+hist[óo]rias\b", re.IGNORECASE),
)

_OFFICIAL_CONSORTIUM_DESCRIPTIONS = (
    ("agenda lusitano", "Copromotor industrial na Agenda Mobilizadora PRR Lusitano (têxteis técnicos sustentáveis, tingimento/acabamento de baixo impacto e circularidade de fibras)."),
    ("lusitano", "Copromotor industrial na Agenda Mobilizadora PRR Lusitano (têxteis técnicos sustentáveis, tingimento/acabamento de baixo impacto e circularidade de fibras)."),
    ("bioeconomia azul", "Copromotor industrial no Pacto da Bioeconomia Azul (PRR — biomateriais marinhos, algas, biopolímeros, têxteis e embalagens sustentáveis)."),
    ("from fossil to forest", "Parceiro industrial na Agenda Mobilizadora PRR From Fossil to Forest (embalagens celulósicas, revestimentos barreira sem PFAS e biocompósitos)."),
    ("bioshoes4all", "Parceiro industrial na Agenda Mobilizadora PRR BioShoes4All (calçado sustentável, elastómeros reciclados, adesivos sem solventes e eco-materiais)."),
    ("texp@ct", "Parceiro industrial no Pacto de Inovação PRR TEXP@CT (têxteis funcionais, reciclagem de fibras e digitalização industrial)."),
    ("embalagem do futuro", "Parceiro industrial na Agenda Mobilizadora PRR Embalagem do Futuro (embalagens monomaterial, incorporação de PCR e ecodesign)."),
    ("greenauto", "Parceiro industrial na Agenda Mobilizadora PRR GreenAuto (compósitos leves, polímeros reciclados e interior automóvel sem SVHC)."),
    ("be.neutral", "Parceiro industrial na Agenda Mobilizadora PRR Be.Neutral (materiais sustentáveis e mobilidade neutra em carbono)."),
    ("pacto português para os plásticos", "Membro Efetivo do Pacto Português para os Plásticos (redução, reciclabilidade e incorporação de reciclado PCR em embalagens plásticas)."),
    ("pacto portugues para os plasticos", "Membro Efetivo do Pacto Português para os Plásticos (redução, reciclabilidade e incorporação de reciclado PCR em embalagens plásticas)."),
    ("smart waste portugal", "Associado da Smart Waste Portugal (economia circular, valorização de materiais, reciclagem e embalagens)."),
    ("apquímica", "Associado industrial da APQuímica (química industrial, formulações, sustentabilidade e conformidade REACH)."),
    ("apquimica", "Associado industrial da APQuímica (química industrial, formulações, sustentabilidade e conformidade REACH)."),
    ("apip", "Associado industrial da APIP — Associação Portuguesa da Indústria de Plásticos (embalagens, polímeros e reciclagem)."),
    ("compete 2030", "Beneficiário industrial de projetos cofinanciados de I&D e inovação produtiva no âmbito do Compete 2030 / Portugal 2030."),
    ("portugal 2030", "Beneficiário industrial de projetos cofinanciados de I&D e inovação produtiva no âmbito do Portugal 2030 / Compete 2030."),
    ("prr", "Parceiro/beneficiário industrial em Agenda Mobilizadora do Plano de Recuperação e Resiliência (PRR)."),
)

# Indicadores estritos de conteúdo real de Relatório ESG (Regra 2: meta quantitativa, indicador ambiental, material específico ou restrição regulatória)
_STRICT_ESG_CONTENT_ANCHORS = (
    "pfas", "svhc", "ppwr", "reach", "espr", "csrd", "einf", "ley 7/2022", "elv",
    "pcr", "reciclado pós-consumo", "reciclado pos-consumo", "post-consumer",
    "fibra reciclada", "fibras recicladas", "recycled fibers", "recycled content",
    "teor de reciclado", "conteúdo reciclado", "contenido reciclado",
    "bio-based", "biobased", "biocompósit", "biocomposit", "biopolímer", "biopolymer",
    "bioplástic", "bioplastic", "compostáv", "compostab", "biodegradáv", "biodegradab",
    "monomaterial", "repolpáv", "repolpab", "barreira", "barrier",
    "eliminação de químicos", "substituição química", "sem solventes", "solvent-free",
    "microplástic", "microplastic", "cov", "voc", "isocianat",
    "consumo de água", "water consumption", "consumo energético", "consumo de energia",
    "emissões de co2", "emissões gee", "huella de carbono", "descarbonização", "scope 3",
    "efluente", "águas residuais", "wastewater", "subproduto", "valorização de resíduos",
    "0% desperdício", "resíduos industriais", "lacuna", "meta de ", "metas de ",
    "até 202", "até 203", "hasta 202", "hasta 203", "by 202", "by 203",
    "em 2026", "en 2026", "em 2030", "en 2030",
)


def is_homepage_url(url: str) -> bool:
    """Deteta se o URL aponta apenas para a homepage raiz da empresa (ex: https://empresa.com/)."""
    u = (url or "").strip()
    if not u.startswith("http"):
        return False
    try:
        path = (urllib.parse.urlparse(u).path or "/").strip().lower()
    except Exception:
        return False
    return path in ("", "/", "/pt", "/pt/", "/en", "/en/", "/es", "/es/", "/home", "/home/", "/index.html", "/index.php")


def is_homepage_meta_description(title: str, excerpt: str, source_url: str = "") -> bool:
    """Regra 1: Identifica meta-descriptions ou introduções institucionais genéricas da homepage."""
    ex = re.sub(r"\s+", " ", (excerpt or "")).strip()
    if not ex:
        return False
    if any(pat.search(ex) for pat in _HOMEPAGE_META_DESC_PATTERNS):
        return True
    # Se o URL é a homepage raiz e o excerto não tem meta quantitativa/regulatória concreta
    if source_url and is_homepage_url(source_url):
        ex_low = ex.lower()
        has_quant = bool(_QUANTITATIVE_PCT_RE.search(ex))
        has_reg = any(r in ex_low for r in ("pfas", "svhc", "ppwr", "reach", "espr", "csrd", "einf", "pcr", "lacuna", "meta 202", "meta 203"))
        if not (has_quant or has_reg):
            return True
    return False


def is_download_or_ui_landing_page(excerpt: str) -> bool:
    """Regra 2: Rejeita páginas HTML que sejam apenas convites de download ou elementos de UI/navegação."""
    ex = re.sub(r"\s+", " ", (excerpt or "")).strip()
    if not ex:
        return False
    return any(pat.search(ex) for pat in _DOWNLOAD_OR_UI_EXCERPT_PATTERNS)


def get_official_consortium_description(source_name: str, title: str) -> str:
    """Devolve a descrição técnica oficial do consórcio/agenda mobilizadora em vez da homepage da empresa."""
    comb = f"{source_name or ''} {title or ''}".lower()
    for needle, desc in _OFFICIAL_CONSORTIUM_DESCRIPTIONS:
        if needle in comb:
            return desc
    clean_lbl = re.sub(r"^(?:Lista\s+Oficial|Cons[óo]rcio\s+PT)\s*\(?\s*", "", (source_name or ""), flags=re.IGNORECASE).rstrip(")").strip()
    if clean_lbl:
        return f"Parceiro/associado industrial identificado em {clean_lbl}."
    return "Parceiro industrial em consórcio ou associação setorial validada."


def are_excerpts_near_duplicate(ex1: str, ex2: str, threshold: float = 0.75) -> bool:
    """Regra 3: Verifica se dois excertos são idênticos ou têm semelhança > 75%."""
    a = re.sub(r"[^a-z0-9áàâãéêíóôõúçñ]+", " ", (ex1 or "").lower()).strip()
    b = re.sub(r"[^a-z0-9áàâãéêíóôõúçñ]+", " ", (ex2 or "").lower()).strip()
    if not a or not b or min(len(a), len(b)) < 20:
        return False
    if a == b or a in b or b in a:
        return True
    return SequenceMatcher(None, a, b).ratio() > threshold


def is_boilerplate_or_non_technical_signal(
    signal_type: str,
    source_name: str,
    title: str,
    excerpt: str,
    source_url: str = "",
) -> Tuple[bool, str]:
    """Regras 1–3: Bloqueia redes sociais/vídeo, páginas de download/UI, meta-descriptions da homepage,
    rodapés/parabéns/autopromoção, menus de navegação, vagas fora de I&D/materiais e sinais ESG/Imprensa sem prova técnica."""
    st = (signal_type or "").strip()
    st_low = st.lower()
    ex = (excerpt or "").strip()
    t = (title or "").strip()
    combined = f"{t} {ex}".strip()
    low = combined.lower()

    # 0. Regra 1: Blacklist de domínios de redes sociais e vídeo
    if is_blacklisted_social_or_video_url(source_url, source_name):
        return True, "URL de rede social ou vídeo (YouTube/Facebook/Instagram/TikTok/X) bloqueado nos sinais técnicos."

    # 0b. Regra 2: Rodapés, copyright, hashtags, views, felicitações e certificações pré-2024
    is_foot, foot_reason = is_footer_congrats_or_self_promo_excerpt(t, ex)
    if is_foot:
        return True, foot_reason

    # 0c. Regra 3: Filtro rigoroso nas Vagas Ativas (apenas I&D, Química, Materiais, Polímeros, Regulatório, Lab/Qualidade)
    if st in ("Vaga Ativa", "EURAXESS I&D", "BEP Pública"):
        ok_vac, vac_reason = is_valid_technical_rd_vacancy(t, ex)
        if not ok_vac:
            return True, vac_reason

    # 1. Menus de navegação explícitos no excerto
    if ex and _looks_like_nav_menu(ex):
        return True, "Excerto de menu de navegação / boilerplate HTML."

    # 1b. Páginas de download ou elementos UI ("Download and read...", "Arrow.", "Contact us.", "Address.")
    if ex and is_download_or_ui_landing_page(ex):
        return True, "Excerto de página de download ou elementos de UI/navegação sem conteúdo técnico."

    # 2. Fluff institucional/CSR genérico sem conteúdo técnico
    if any(fluff in low for fluff in _GENERIC_CSR_FLUFF_PATTERNS):
        return True, "Texto institucional/CSR genérico sem indicador técnico ou material."

    # 2b. Conquistas passadas, prémios, certificações antigas ou autopromoção institucional
    is_ach, ach_reason = is_achievement_or_self_promo_signal(st, source_name, t, ex)
    if is_ach:
        return True, ach_reason

    # 3. Para sinais de Relatório ESG / EINF / Gestão ou Imprensa:
    #    - Bloquear <meta name="description"> da homepage
    #    - Exigir conteúdo real (meta quantitativa, indicador ambiental, material específico ou restrição regulatória)
    is_esg_or_press = any(
        k in st_low
        for k in ("relatório esg", "relatorio esg", "relatório de gestão", "relatorio de gestao", "einf", "imprensa")
    )
    if is_esg_or_press:
        if is_homepage_meta_description(t, ex, source_url=source_url):
            return True, "Meta-description ou texto institucional da homepage rejeitado como sinal ESG/Imprensa."
        clean_ex = sanitize_signal_excerpt(ex)
        if not clean_ex or len(clean_ex) < 25:
            return True, "Sinal ESG/Imprensa sem excerto técnico válido após limpeza."
        if "download" in clean_ex.lower() and ("·" in ex or "report" in clean_ex.lower() or "relatório" in clean_ex.lower()):
            return True, "Página de índice/download de relatório sem evidência técnica."
        clean_low = clean_ex.lower()
        has_strict_esg = any(anc in clean_low for anc in _STRICT_ESG_CONTENT_ANCHORS)
        has_quant_target = bool(_QUANTITATIVE_PCT_RE.search(clean_ex))
        if not (has_strict_esg or has_quant_target):
            return True, "Sinal ESG/Imprensa sem meta quantitativa, indicador ambiental, material específico ou restrição regulatória."

    return False, ""


_FUNDED_RD_MARKERS = (
    "prr", "portugal 2030", "pt2030", "compete", "bdns", "cdti", "perte", "cordis",
    "horizon europe", "pyme innovadora", "agenda mobilizadora", "from fossil to forest",
    "bioshoes4all", "bioeconomia azul", "greenauto", "texp@ct", "textended",
    "si inovação", "financiamento", "projeto i&d", "openalex",
)

_ECOSYSTEM_LABEL_PATTERNS = (
    ("pacto da bioeconomia azul", "Pacto da Bioeconomia Azul (PRR)"),
    ("bioeconomia azul", "Pacto da Bioeconomia Azul (PRR)"),
    ("agenda lusitano", "PRR Agenda Lusitano"),
    ("from fossil to forest", "PRR From Fossil to Forest"),
    ("bioshoes4all", "PRR BioShoes4All"),
    ("texp@ct", "PRR TEXP@CT"),
    ("embalagem do futuro", "PRR Embalagem do Futuro"),
    ("greenauto", "PRR GreenAuto"),
    ("be.neutral", "PRR Be.Neutral"),
    ("pacto português para os plásticos", "Pacto Português para os Plásticos"),
    ("pacto portugues para os plasticos", "Pacto Português para os Plásticos"),
    ("pacto español por los plásticos", "Pacto Español por los Plásticos"),
    ("smart waste portugal", "Smart Waste Portugal"),
    ("apquímica", "APQuímica"),
    ("apquimica", "APQuímica"),
    ("apip", "APIP"),
    ("clusaga", "Clusaga"),
    ("ceaga", "CEAGA"),
    ("sernauto", "SERNAUTO"),
    ("food+i", "FOOD+i"),
    ("avia", "AVIA"),
    ("avecal", "AVECAL"),
    ("aspapel", "ASPAPEL"),
    ("anaip", "ANAIP"),
    ("feique", "FEIQUE"),
    ("asefapi", "ASEFAPI"),
    ("chemmed", "ChemMed"),
    ("aecork", "AECORK"),
    ("cicloplast", "Cicloplast"),
    ("beauty cluster", "Beauty Cluster"),
    ("vitartis", "VITARTIS"),
    ("modacc", "Modacc"),
    ("fice", "FICE"),
    ("quimacova", "Quimacova"),
    ("ateval", "ATEVAL"),
    ("packaging cluster", "Packaging Cluster"),
    ("cluster envase", "Cluster Envase y Embalaje"),
    ("fiab", "FIAB"),
    ("ainia", "AINIA"),
    ("eurecat", "Eurecat"),
    ("itene", "ITENE"),
    ("inescop", "INESCOP"),
    ("aitex", "AITEX"),
    ("aimplas", "AIMPLAS"),
    ("equiplast", "Expositor Equiplast"),
    ("hispack", "Expositor Hispack"),
    ("expoquimia", "Expositor Expoquimia"),
    ("futurmoda", "Expositor Futurmoda"),
    ("forética", "Forética"),
    ("foretica", "Forética"),
    ("pacto mundial", "Pacto Mundial ONU España"),
    ("grace portugal", "GRACE Portugal"),
    ("bcsd", "BCSD Portugal"),
)


def classify_market_signal_role(
    signal_type: str,
    source_name: str,
    title: str,
    excerpt: str,
) -> Tuple[str, str, str]:
    """
    Classifica cada sinal em:
      - 'internal_hypothesis': hipóteses internas de CAE / Seed Tier 1-2 ('Atividade Industrial (Tier X)')
      - 'ecosystem_badge': mera pertença a associação, diretório, clúster ou feira
      - 'technical_proof': consórcio/projeto I&D financiado, ESG/EINF com evidência, vaga técnica, patente, notícia industrial
    Devolve: (role, dedup_key, badge_label)
    """
    st = (signal_type or "").strip()
    st_low = st.lower()
    sn = (source_name or "").strip()
    sn_low = sn.lower()
    t = (title or "").strip()
    t_low = t.lower()
    ex = (excerpt or "").strip()
    ex_low = ex.lower()
    full_low = f"{st_low} {sn_low} {t_low} {ex_low}"

    # 1. Hipóteses internas de CAE / Seed (nunca devem misturar-se nos cartões de sinais externos)
    if (
        st == "Conta-Alvo Seed PT"
        or t_low.startswith("atividade industrial (tier")
        or ex_low.startswith("desafio químico alvo:")
    ):
        return "internal_hypothesis", f"internal_seed:{re.sub(r'[^a-z0-9]+', '_', t_low)[:40]}", ""

    # 2. Regra 3: Registos de Ecossistema PT (Consórcio / Lista Oficial) e Diretórios/Clústeres ES -> Badges compactos no cabeçalho
    is_ecosystem = (
        st in ("Diretório Oficial ES", "Ecossistema PT (Consórcio)", "Ecossistema PT (Lista Oficial)")
        or st.startswith("Ecossistema ES (")
        or t_low.startswith("membro/parceiro")
        or t_low.startswith("membro/beneficiário")
        or t_low.startswith("conta-alvo tier")
    )
    if is_ecosystem and st != "Ecossistema ES (BDNS / CDTI Beneficiários ES)" and "oepm" not in st_low and "epo" not in st_low:
        badge_label = ""
        for pat, nice_label in _ECOSYSTEM_LABEL_PATTERNS:
            if pat in f"{sn_low} {st_low} {t_low}":
                badge_label = nice_label
                break
        if not badge_label:
            m_paren = re.search(r"\(([^)]+)\)", st) or re.search(r"\(([^)]+)\)", sn)
            badge_label = (m_paren.group(1) if m_paren else sn or st).strip()[:48]
        dedup = f"assoc:{re.sub(r'[^a-z0-9]+', '_', badge_label.lower()).strip('_')}"
        return "ecosystem_badge", dedup, badge_label

    # 3. Projetos de I&D financiados com desafio técnico identificado (BDNS/PERTE/CDTI, CORDIS, Projeto I&D PT)
    if (
        st in ("CORDIS I&D", "Financiamento BDNS / PERTE", "Financiamento CDTI / BDNS", "Ecossistema ES (BDNS / CDTI Beneficiários ES)", "PYME Innovadora (Ministerio Ciencia)", "Projeto I&D PT")
        or any(mk in f"{st_low} {sn_low} {t_low}" for mk in _FUNDED_RD_MARKERS)
    ):
        norm_key = re.sub(r"[^a-z0-9]+", "_", f"{st_low}_{sn_low}_{t_low[:60]}").strip("_")
        for prog in ("from fossil to forest", "bioshoes4all", "bioeconomia azul", "greenauto", "texp@ct", "textended", "lusitano"):
            if prog in full_low:
                norm_key = f"prr:{prog}"
                break
        return "technical_proof", f"rd:{norm_key[:80]}", ""

    # 4. Patentes e Vagas Técnicas Ativas
    if st in ("Vaga Ativa", "EURAXESS I&D", "BEP Pública") or "patente" in st_low or "oepm" in st_low or "epo" in st_low:
        norm_key = re.sub(r"[^a-z0-9]+", "_", f"{st_low}_{t_low[:70]}").strip("_")
        return "technical_proof", f"tech:{norm_key[:80]}", ""

    # 5. Relatórios ESG / EINF / Gestão e Imprensa Industrial
    if any(k in st_low for k in ("relatório esg", "relatorio esg", "relatório de gestão", "relatorio de gestao", "einf", "imprensa")):
        year_m = re.search(r"\b(202[0-6])\b", f"{t} {ex}")
        if any(k in st_low for k in ("relatório", "relatorio", "einf")):
            year_tag = year_m.group(1) if year_m else re.sub(r"[^a-z0-9]+", "_", t_low[:40]).strip("_")
            dedup = f"esg_report:{sn_low[:25]}:{year_tag}"
        else:
            dedup = f"press:{re.sub(r'[^a-z0-9]+', '_', t_low[:60]).strip('_')}"
        return "technical_proof", dedup, ""

    # Fallback: sinal técnico genérico
    norm_key = re.sub(r"[^a-z0-9]+", "_", f"{st_low}_{t_low[:60]}").strip("_")
    return "technical_proof", f"other:{norm_key[:80]}", ""


def _is_disqualified_text(text: str, check_directory_boilerplate: bool = True) -> str:
    """Devolve motivo de desqualificação se o texto for PR, já resolvido, expirado ou fora de escopo Science 351."""
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    if not cleaned:
        return "Texto vazio."
    low = cleaned.lower()
    if any(bad in low for bad in NON_PROBLEM_NOISE_PATTERNS) or _PR_ANNIVERSARY_RE.search(cleaned):
        return "Comunicação institucional/PR, aniversário ou prémio sem problema aberto."
    if any(solved in low for solved in SOLVED_OR_SHIPPED_PATTERNS):
        return "Solução/projeto já inaugurado, concluído ou comercializado (sem dor aberta para I&D)."
    if any(oos in low for oos in NON_SCIENCE351_DOMAIN_PATTERNS):
        return "Tema de energia/capex, contabilidade Scope 3 ou operação fora do escopo I&D da Science 351."
    if _EXPIRED_DEADLINE_RE.search(cleaned):
        return "Anúncio antigo com prazo de candidatura expirado."
    if check_directory_boilerplate and any(bp in low for bp in DIRECTORY_BOILERPLATE_PATTERNS):
        return "Texto institucional genérico de diretório sem problema específico."
    return ""


def _extract_matching_sentence(text: str, triggers: Tuple[str, ...]) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    if not cleaned:
        return ""
    for sent in re.split(r"(?<=[\.\!\?\;\n])\s+", cleaned):
        s = sent.strip()
        if len(s) < 25:
            continue
        if _is_disqualified_text(s):
            continue
        s_low = s.lower()
        matched_tr = next((t for t in triggers if t in s_low), None)
        if not matched_tr:
            continue
        if len(s) <= 360:
            return s
        idx = s_low.find(matched_tr)
        start = max(0, idx - 90)
        end = min(len(s), idx + 150)
        snippet = s[start:end].strip(" ,;:-")
        if not _is_disqualified_text(snippet):
            return snippet
    # Fallback sem pontuação: centrar na ocorrência válida desde que não caia em texto desqualificado
    low = cleaned.lower()
    for t in triggers:
        idx = low.find(t)
        if idx != -1:
            start = max(0, idx - 80)
            end = min(len(cleaned), idx + 160)
            snippet = cleaned[start:end].strip(" ,;:-")
            if len(snippet) >= 25 and not _is_disqualified_text(snippet):
                return snippet
    return ""


def fetch_job_description_text(url: str, timeout: int = 6) -> str:
    """
    Lê a página da oferta de emprego (Net-Empregos, LinkedIn guest ou EURAXESS)
    para avaliar o conteúdo real da função além do título curto.
    """
    if not url or not url.startswith("http"):
        return ""
    try:
        r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
        if r.status_code != 200:
            return ""
        soup = BeautifulSoup(r.text, "html.parser")
        for sel in (".show-more-less-html__markup", ".description__text", "#job-details", "main", "article"):
            el = soup.select_one(sel)
            if el:
                txt = re.sub(r"\s+", " ", el.get_text(" ", strip=True))
                for cut_marker in ("Ofertas Similares", "Outras Ofertas", "Oferta em Destaque"):
                    if cut_marker in txt:
                        txt = txt.split(cut_marker, 1)[0].strip()
                if len(txt) > 120:
                    return txt[:3500]
        full_txt = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
        idx = full_txt.find("Detalhe da Oferta")
        if idx != -1:
            body = full_txt[idx : idx + 2500]
            for cut_marker in ("Ofertas Similares", "Outras Ofertas", "Oferta em Destaque"):
                if cut_marker in body:
                    body = body.split(cut_marker, 1)[0].strip()
            return body
        return ""
    except Exception:
        return ""


def validate_unresolved_science351_challenge(
    signal_type: str,
    title: str,
    quote: str,
    body_text: str = "",
) -> Tuple[bool, str]:
    """
    2.º Estágio de Validação: garante que o sinal detetado representa um desafio
    AINDA POR RESOLVER e com encaixe direto nas competências I&D da Science 351
    (química, formulações, materiais, embalagens, revestimentos PFAS-free, têxteis, efluentes).
    """
    disq = _is_disqualified_text(quote, check_directory_boilerplate=True)
    if disq:
        return False, disq
    if _looks_like_nav_menu(quote):
        return False, "Excerto aparenta menu de navegação HTML sem estrutura de problema."
    q_low = (quote or "").lower()
    # Exigir âncora real no domínio químico/materiais/embalagem/efluentes/ensaios quando o sinal vem de notícias ou PDFs genéricos
    science351_anchors = (
        "pfas", "flúor", "fluor", "plástic", "plastic", "polímer", "polymer", "bopet", "bopa",
        "embalag", "packaging", "revestiment", "coating", "barreira", "adesiv", "solvente",
        "tinta", "resina", "borracha", "elastóm", "microplástic", "têxtil", "textile",
        "fibra", "efluente", "águas residuais", "wastewater", "subproduto", "lamas",
        "formulaç", "matérias-primas", "materiais", "bio-based", "biodegradáv", "recicl",
        "pcr", "ppwr", "reach", "toxic", "refugo", "resíduos perigosos", "poluição industrial",
        "mau cheiro", "queixa de odores", "coima", "multa ambiental", "i&d",
        "tensioativ", "cosmétic", "detergent", "compósit", "cortiça", "calçado",
        "ensaio laboratorial", "ensaios laboratoriais", "laboratorial", "caracterização",
        "valorização de resíduos", "valorização de subprodutos",
    )
    if not any(anchor in q_low for anchor in science351_anchors):
        return False, "Sem ligação concreta a materiais, formulações químicas, embalagens, revestimentos ou resíduos industriais."
    # Para notícias em Imprensa PT / Relatório ESG que mencionem apenas "projeto concluído / investe X milhões em energia"
    if signal_type in ("Imprensa PT", "Relatório ESG / Sustentabilidade", "Relatório de Gestão"):
        if any(done in f"{title} {quote}".lower() for done in ("inaugura", "inaugurou", "conclui ", "concluiu ", "distinguida", "central de biomassa")):
            return False, "Notícia reporta iniciativa já inaugurada/concluída ou investimento energético fora de I&D de materiais."
    return True, ""


def is_noisy_market_signal(
    signal_type: str,
    title: str,
    excerpt: str = "",
    source_url: str = "",
    source_name: str = "",
) -> Tuple[bool, str]:
    """
    Filtro Anti-Ruído para Sinais de Mercado & Provas de Dor Técnica.

    Descarta automaticamente:
      a) Descrições base do perfil LinkedIn da empresa (`linkedin.com/company/...` sem `/jobs`).
      b) Notícias de prémios ou distinções institucionais ("wins prize", "recebe reconhecimento", "award").
      c) Páginas institucionais genéricas sem conteúdo técnico/I&D ("Sobre nós", "Empresa", "Política de sustentabilidade").
      d) Sinais puramente energéticos (central de biomassa, fotovoltaico) ou TI fora do escopo Science 351.
    """
    sig_type = (signal_type or "").strip()
    t_str = re.sub(r"\s+", " ", (title or "")).strip()
    e_str = re.sub(r"\s+", " ", (excerpt or "")).strip()
    u_str = (source_url or "").strip()
    s_str = (source_name or "").strip()

    t_low = t_str.lower()
    e_low = e_str.lower()
    u_low = urllib.parse.unquote(u_str).lower()
    comb_low = f"{t_low} {e_low}"

    # 1. Perfis institucionais do LinkedIn (/company/...) não são provas de dor técnica nem vagas
    if "linkedin.com/company/" in u_low and "/jobs" not in u_low:
        return True, "Perfil institucional base do LinkedIn da empresa sem vaga ou evidência técnica."

    # Preservar âncoras estruturais validadas (exceto se URL for /company/ já acima filtrada)
    if sig_type in (
        "Conta-Alvo Seed PT",
        "Ecossistema PT (Lista Oficial)",
        "CORDIS I&D",
        "OpenAlex Indústria PT",
        "Decisor Técnico PT",
    ):
        return False, ""

    # 2. Notícias de prémios, galardões ou distinções institucionais
    if (
        _AWARD_VERB_NOUN_RE.search(comb_low)
        or any(ap in comb_low or ap in u_low for ap in AWARD_RECOGNITION_PATTERNS)
        or any(tok in u_low for tok in ("/premios", "/awards", "premios-e-certificacoes", "reconhecimento-internacional"))
    ):
        # Apenas descartar se não houver menção explícita a programa de I&D financiado (ex.: ficha técnica PDF PRR)
        if not u_low.endswith(".pdf") or not any(rd in comb_low for rd in ("plano de recuperação", "portugal 2030", "compete 2030", "cordis")):
            return True, "Notícia de prémio ou distinção institucional sem evidência técnica aberta."

    # 3. Sinais puramente energéticos / software / Scope 1-2 fora do escopo material/químico Science 351
    if any(np in comb_low for np in NON_SCIENCE351_DOMAIN_PATTERNS):
        has_chem_scope = any(
            ch in comb_low
            for ch in ("pfas", "polímer", "plástic", "adesiv", "revestiment", "têxtil", "solvente", "efluente", "subproduto", "tensioativ", "formulaç")
        )
        if not has_chem_scope or "central de biomassa" in comb_low:
            return True, "Sinal puramente energético/TI ou projeto energético inaugurado fora do escopo material Science 351."

    # 4. Páginas institucionais genéricas ("Sobre nós", "Empresa", "Política de sustentabilidade" genérica)
    parsed_path = ""
    if u_low.startswith("http"):
        try:
            parsed_path = urllib.parse.urlparse(u_low).path or "/"
        except Exception:
            parsed_path = ""

    is_generic_url = bool(parsed_path and _GENERIC_INSTITUTIONAL_PATH_RE.search(parsed_path))
    is_generic_title = bool(
        _GENERIC_INSTITUTIONAL_TITLE_RE.search(t_str)
        or any(sub in t_low for sub in _GENERIC_INSTITUTIONAL_SUBSTRINGS)
        or any(sub in e_low[:120] for sub in ("política de sustentabilidade", "politica de sustentabilidade", "sustainability policy"))
    )
    if sig_type != "Produto Real (Site Oficial)" and (is_generic_url or is_generic_title):
        # Páginas de carreiras/vagas com programa R&D explícito não devem cair como "Sobre nós" genérico
        is_careers = any(ck in u_low or ck in t_low for ck in ("carreiras", "careers", "recrutamento", "vagas", "/jobs"))
        has_rd_program = any(rd in comb_low for rd in _CONCRETE_RD_PROGRAM_MARKERS)
        has_quant_material = bool(_QUANTITATIVE_PCT_RE.search(e_low)) and any(ma in e_low for ma in _MATERIAL_TECH_ANCHORS)
        if not (is_careers or has_rd_program or has_quant_material):
            return True, "Página institucional genérica (Empresa/Sobre Nós/Política genérica) sem conteúdo técnico ou métrica material."

    # 5. Para páginas web não-vaga / não-PDF / não-consórcio com apenas texto corporativo vazio sem termos materiais/I&D
    if sig_type in ("Imprensa PT", "Relatório ESG / Sustentabilidade", "Relatório de Gestão"):
        is_formal_esg_report = any(
            rep in comb_low
            for rep in (
                "relatório de sustentabilidade",
                "sustainability report",
                "gri sustainability",
                "relatório esg",
                "esg report",
                "relatório e contas",
                "relatório anual",
                "annual report",
            )
        )
        has_rd_or_esg_metric = (
            is_formal_esg_report
            or any(rd in comb_low for rd in _CONCRETE_RD_PROGRAM_MARKERS)
            or any(ma in comb_low for ma in _MATERIAL_TECH_ANCHORS)
            or u_low.endswith(".pdf")
        )
        # "Sustainability 101" / "People & Culture" sem material/químico continua a ser ruído genérico
        if "sustainability 101" in t_low and not any(ma in e_low for ma in ("pcr", "pfas", "polímer", "plástic", "embalag", "packaging", "recicl", "recycl")):
            has_rd_or_esg_metric = False
        if not has_rd_or_esg_metric and "linkedin.com/jobs" not in u_low and s_str != "Benchmark Regulatório":
            return True, "Sinal web sem evidência material, química, métrica ESG ou projeto de I&D concreto."

    return False, ""


def evaluate_problem_evidence(
    signal_type: str,
    title: str,
    excerpt: str = "",
    body_text: str = "",
    source_url: str = "",
) -> Dict[str, Any]:
    """
    Avalia rigorosamente em dois estágios se um sinal contém evidência concreta de um problema
    AINDA POR RESOLVER com fit direto para a Science 351.
    """
    sig_low = (signal_type or "").lower()
    t_str = (title or "").strip()
    ex_str = (excerpt or "").strip()
    b_str = (body_text or "").strip()
    combined = f"{t_str}. {ex_str}. {b_str}".strip()

    # 0. Contas-Alvo validadas do Seed Industrial PT preservam o desafio técnico real sem sobrescrita por template
    if signal_type == "Conta-Alvo Seed PT" and (ex_str or b_str or t_str):
        quote_seed = (b_str or ex_str or t_str)[:300]
        return {
            "has_explicit_problem": True,
            "problem_category": "Desafio Químico/Material Alvo (Seed Validado PT)",
            "problem_summary": quote_seed[:220],
            "evidence_quote": quote_seed,
            "problem_score": 90,
            "rejection_reason": "",
        }

    # 0.5 Filtro Anti-Ruído: descartar prémios, LinkedIn /company/ e páginas institucionais genéricas
    noisy, noisy_reason = is_noisy_market_signal(
        signal_type,
        t_str,
        f"{ex_str} {b_str}".strip(),
        source_url=source_url,
    )
    if noisy:
        return {
            "has_explicit_problem": False,
            "problem_category": "",
            "problem_summary": "",
            "evidence_quote": "",
            "problem_score": 0,
            "rejection_reason": noisy_reason,
        }

    # 1. Fontes que isoladamente nunca comprovam uma dor/problema específico da empresa
    if signal_type in ("Benchmark Regulatório", "Associação Setorial (PPWR)", "Inovação COTEC PT"):
        return {
            "has_explicit_problem": False,
            "problem_category": "",
            "problem_summary": "",
            "evidence_quote": "",
            "problem_score": 0,
            "rejection_reason": f"Apenas enquadramento/filiação ({signal_type}) sem evidência de problema por resolver.",
        }

    if "membro bcsd portugal" in t_str.lower() and not b_str:
        return {
            "has_explicit_problem": False,
            "problem_category": "",
            "problem_summary": "",
            "evidence_quote": "",
            "problem_score": 0,
            "rejection_reason": "Membro BCSD sem documento ou excerto de lacuna/problema específico.",
        }

    # 2. Rejeição estrita de PR, prémios RH, projetos já inaugurados/concluídos ou fora de escopo Science 351
    head_disq = _is_disqualified_text(f"{t_str} {ex_str}", check_directory_boilerplate=(not b_str))
    if head_disq:
        return {
            "has_explicit_problem": False,
            "problem_category": "",
            "problem_summary": "",
            "evidence_quote": "",
            "problem_score": 0,
            "rejection_reason": head_disq,
        }

    # 3. Avaliação estrita de vagas de emprego: não basta ter vaga aberta; exige desafio I&D aberto em materiais/química
    is_job = signal_type in ("Vaga Ativa", "EURAXESS I&D", "BEP Pública")
    if is_job:
        job_raw = f"{t_str}. {b_str or ex_str}".strip()
        job_hay = job_raw.lower()
        job_disq = _is_disqualified_text(job_raw, check_directory_boilerplate=True)
        if job_disq or any(bad in job_hay for bad in ROUTINE_JOB_REJECT_PATTERNS):
            return {
                "has_explicit_problem": False,
                "problem_category": "",
                "problem_summary": "",
                "evidence_quote": "",
                "problem_score": 0,
                "rejection_reason": job_disq or "Vaga operacional/QC/análises de rotina sem desafio I&D aberto para a Science 351.",
            }

        job_need_triggers = (
            "novas formulações",
            "novas formulas",
            "desenvolvimento de formulações",
            "desenvolvimento de novos produtos",
            "projetos de i&d de materiais",
            "investigação e desenvolvimento de materiais",
            "siid – i&d empresarial",
            "reformulação",
            "substituição de",
            "substituir",
            "redução de refugo",
            "redução de desperdício",
            "tratamento de efluentes",
            "conformidade reach",
            "conformidade ppwr",
            "pfas",
            "polímeros biodegradáveis",
            "biomateriais",
            "bioplásticos",
            "ecodesign",
            "engenheiro de materiais",
            "formulador",
            "qualidade e produto",
            "engenheiro de produto",
            "engenheiro de processos",
            "diretor de i&d",
            "ensaios laboratoriais",
            "caracterização de materiais",
            "tensioativos",
            "compósitos",
            "valorização de subprodutos",
            "sifide",
            "portugal 2030",
            "compete 2030",
        )
        matched_job_triggers = [kw for kw in job_need_triggers if kw in job_hay]
        job_domain_anchors = (
            "químic", "materiai", "polímer", "plástic", "embalag", "revestiment",
            "barreira", "adesiv", "tinta", "resina", "tensioativ", "cosmétic", "detergent",
            "têxtil", "fibra", "calçado", "elastóm", "cortiça", "compósit", "subproduto",
            "resíduo", "efluente", "formulaç", "pfas", "bioplástic", "laboratori", "ensaio",
            "produção industrial", "fabril", "manufatura", "fábrica",
        )
        if not matched_job_triggers or not any(anc in job_hay for anc in job_domain_anchors):
            return {
                "has_explicit_problem": False,
                "problem_category": "",
                "problem_summary": "",
                "evidence_quote": "",
                "problem_score": 0,
                "rejection_reason": "Anúncio de emprego sem evidência explícita de formulações, materiais industriais, ensaios laboratoriais ou lacuna I&D Science 351.",
            }

        quote = _extract_matching_sentence(b_str or ex_str or t_str, tuple(matched_job_triggers))
        if not quote:
            return {
                "has_explicit_problem": False,
                "problem_category": "",
                "problem_summary": "",
                "evidence_quote": "",
                "problem_score": 0,
                "rejection_reason": "Excerto da vaga rejeitado na validação de ruído/escopo.",
            }
        summary = f"Necessidade técnica comprovada em recrutamento ({matched_job_triggers[0]}): {t_str[:90]}"
        return {
            "has_explicit_problem": True,
            "problem_category": "Lacuna Técnica / Necessidade I&D (Recrutamento)",
            "problem_summary": summary[:220],
            "evidence_quote": quote[:300],
            "problem_score": 86,
            "rejection_reason": "",
        }

    # 4. Avaliação de Relatórios ESG / Gestão, Imprensa e Consórcios I&D (CORDIS/OpenAlex)
    # Limpar prefixos e rótulos sintéticos para nunca gerar auto-match em etiquetas internas
    clean_body = re.sub(
        r"(Notícia detetada na comunicação social \([^)]+\):|"
        r"Compromissos & Lacunas ESG:|Lacuna / Desafio ESG:|"
        r"Frentes detetadas:[^.!\n]*[\.\)]?|"
        r"Descarbonização / Energia / E1 CSRD[\.\)]*|"
        r"Embalagens / Plástico & Reciclagem \(PPWR\)[\.\)]*|"
        r"Substâncias Químicas / PFAS / SVHC \(REACH\)[\.\)]*|"
        r"Economia Circular / Resíduos & Efluentes[\.\)]*|"
        r"Extração PDF[^:]*:|Evidência:|Sinal em [^:]+:|Empresa portuguesa [^:]+:)",
        " ",
        combined,
        flags=re.I,
    )
    clean_body = re.sub(r"\s+", " ", clean_body).strip()
    clean_low = clean_body.lower()

    for category, score, triggers in PROBLEM_CATEGORY_RULES:
        matched = [t for t in triggers if t in clean_low]
        if not matched:
            continue
        quote = _extract_matching_sentence(clean_body, tuple(matched))
        if not quote:
            continue
        ok_stage2, _ = validate_unresolved_science351_challenge(signal_type, t_str, quote, clean_body)
        if not ok_stage2:
            continue
        summary = f"{category}: {quote[:165]}"
        return {
            "has_explicit_problem": True,
            "problem_category": category,
            "problem_summary": summary[:220],
            "evidence_quote": quote[:300],
            "problem_score": score,
            "rejection_reason": "",
        }

    return {
        "has_explicit_problem": False,
        "problem_category": "",
        "problem_summary": "",
        "evidence_quote": "",
        "problem_score": 0,
        "rejection_reason": f"Texto de '{sig_low}' sem evidência concreta de desafio por resolver alinhado com a Science 351.",
    }
