"""
Classificador Multi-Setor (7 setores industriais PT) & Extrator de Sinais de Dor Técnica.
Suporta enriquecimento opcional via Gemini API com fallback determinístico imediato.
"""
import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

import requests

# Catálogo conhecido de grupos/empresas industriais portuguesas para deteção precisa em notícias
KNOWN_PT_INDUSTRIAL_COMPANIES: List[Tuple[str, str, str]] = [
    ("Logoplaste", "Embalagens & Plásticos", "Cascais"),
    ("The Navigator Company", "Papel & Cartão", "Setúbal"),
    ("Navigator", "Papel & Cartão", "Setúbal"),
    ("Altri", "Papel & Cartão", "Porto"),
    ("Renova", "Papel & Cartão", "Torres Novas"),
    ("Portucel", "Papel & Cartão", "Setúbal"),
    ("DS Smith", "Papel & Cartão", "Guilhabreu"),
    ("Smurfit Kappa", "Papel & Cartão", "Portugal"),
    ("Europac", "Papel & Cartão", "Viana do Castelo"),
    ("Colep", "Vidro, Metais & Cortiça", "Vale de Cambra"),
    ("BA Glass", "Vidro, Metais & Cortiça", "Porto"),
    ("Vidrala", "Vidro, Metais & Cortiça", "Marinha Grande"),
    ("Amorim", "Vidro, Metais & Cortiça", "Santa Maria da Feira"),
    ("Resiquímica", "Tintas, Resinas & Químicos", "Sintra"),
    ("BARBOT", "Tintas, Resinas & Químicos", "Vila Nova de Gaia"),
    ("CIN", "Tintas, Resinas & Químicos", "Maia"),
    ("Robbialac", "Tintas, Resinas & Químicos", "Loures"),
    ("Bondalti", "Tintas, Resinas & Químicos", "Estarreja"),
    ("Cires", "Tintas, Resinas & Químicos", "Estarreja"),
    ("Sonae Arauco", "Tintas, Resinas & Químicos", "Maia"),
    ("Polivouga", "Embalagens & Plásticos", "Albergaria-a-Velha"),
    ("Vizelpas", "Embalagens & Plásticos", "Vizela"),
    ("Silpo", "Embalagens & Plásticos", "Leiria"),
    ("Monteiro Ribas", "Calçado & Borrachas Técnicas", "Porto"),
    ("Bolflex", "Calçado & Borrachas Técnicas", "Felgueiras"),
    ("Atlanta Steps", "Calçado & Borrachas Técnicas", "Felgueiras"),
    ("Kyaia", "Calçado & Borrachas Técnicas", "Guimarães"),
    ("ECCO Portugal", "Calçado & Borrachas Técnicas", "Santa Maria da Feira"),
    ("Carité", "Calçado & Borrachas Técnicas", "Felgueiras"),
    ("Riopele", "Têxteis Funcionais", "Famalicão"),
    ("TMG", "Têxteis Funcionais", "Famalicão"),
    ("Tintex", "Têxteis Funcionais", "Vila Nova de Cerveira"),
    ("Somelos", "Têxteis Funcionais", "Guimarães"),
    ("Lameirinho", "Têxteis Funcionais", "Guimarães"),
    ("MTEX", "Têxteis Funcionais", "Esmeriz"),
    ("Mistolin", "Cosmética & Detergentes", "Vagos"),
    ("Fapil", "Cosmética & Detergentes", "Alcochete"),
    ("Ach. Brito", "Cosmética & Detergentes", "Vila do Conde"),
    ("Castelbel", "Cosmética & Detergentes", "Maia"),
    ("Benamôr", "Cosmética & Detergentes", "Lisboa"),
    ("Sovena", "Cosmética & Detergentes", "Algés"),
    ("Colquímica", "Tintas, Resinas & Químicos", "Valongo"),
    ("Hychem", "Tintas, Resinas & Químicos", "Póvoa de Santa Iria"),
    ("Kerakoll", "Tintas, Resinas & Químicos", "Pombal"),
    ("Mapei", "Tintas, Resinas & Químicos", "Valadares"),
    ("Artevasi", "Embalagens & Plásticos", "Valongo"),
    ("Sumol+Compal", "Embalagens & Plásticos", "Carnaxide"),
    ("Super Bock", "Embalagens & Plásticos", "Leça do Balio"),
    ("Lactogal", "Embalagens & Plásticos", "Porto"),
    ("Delta Cafés", "Embalagens & Plásticos", "Campo Maior"),
    ("Sogrape", "Vidro, Metais & Cortiça", "Avintes"),
    ("Saint-Gobain", "Vidro, Metais & Cortiça", "Aveiro"),
    ("Jerónimo Martins", "Embalagens & Plásticos", "Lisboa"),
    ("Sonae", "Embalagens & Plásticos", "Maia"),
    ("Corticeira Amorim", "Vidro, Metais & Cortiça", "Santa Maria da Feira"),
    ("Frulact", "Agroindústria & Subprodutos", "Maia"),
    ("Sovena", "Agroindústria & Subprodutos", "Algés"),
]

SECTOR_TEMPLATES: Dict[str, Dict[str, Any]] = {
    "Embalagens & Plásticos": {
        "cae": "22220",
        "cae_description": "Fabricação de embalagens e filmes plásticos",
        "primary_directive": "PPWR",
        "regulatory_deadline": "2026-2030",
        "urgency_level": "Crítica",
        "substrate_material": "rPET, HDPE, PP / Filmes MDO-PE",
        "technical_challenge": "Compatibilização de reciclados pós-consumo (PCR) e conversão para estruturas monomaterial recicláveis mantendo propriedades mecânicas e barreira.",
        "regulatory_trigger": "Metas vinculativas de incorporação de PCR e Design for Recycling Grau A/B sob o regulamento PPWR.",
        "estimated_budget": 42000.0,
        "target_role": "Diretor(a) de I&D / Engenharia de Embalagem",
    },
    "Papel & Cartão": {
        "cae": "17120",
        "cae_description": "Fabricação de pasta, papel e embalagens celulósicas",
        "primary_directive": "PPWR",
        "regulatory_deadline": "2026",
        "urgency_level": "Crítica",
        "substrate_material": "Fibras celulósicas / revestimentos aquosos",
        "technical_challenge": "Substituição de barreiras fluoradas (PFAS-free) por revestimentos hidrofóbicos e lipofóbicos com resistência mecânica ao vinco e dobragem.",
        "regulatory_trigger": "Proibição de PFAS em embalagens de papel/cartão para contacto alimentar (Art. 5.º PPWR).",
        "estimated_budget": 48000.0,
        "target_role": "Responsável de I&D / Revestimentos & Qualidade",
    },
    "Tintas, Resinas & Químicos": {
        "cae": "20300",
        "cae_description": "Fabricação de tintas, vernizes, resinas e químicos industriais",
        "primary_directive": "REACH",
        "regulatory_deadline": "2026",
        "urgency_level": "Alta",
        "substrate_material": "Resinas alquídicas, acrílicas aquosas e polímeros funcionais",
        "technical_challenge": "Eliminação de solventes aromáticos, COVs e biocidas sensibilizantes (MIT/BIT) mantendo reologia, cura e durabilidade mecânica.",
        "regulatory_trigger": "Restrições ECHA/REACH a substâncias SVHC, COVs e biocidas isotiazolinonas.",
        "estimated_budget": 36000.0,
        "target_role": "Diretor(a) Técnico / Formulação Química",
    },
    "Vidro, Metais & Cortiça": {
        "cae": "25920",
        "cae_description": "Embalagens metálicas, vidro técnico e compósitos de cortiça",
        "primary_directive": "ESPR",
        "regulatory_deadline": "2027",
        "urgency_level": "Alta",
        "substrate_material": "Folha-de-flandres, vidro sodo-cálcico ou granulado de cortiça",
        "technical_challenge": "Desenvolvimento de vernizes internos BPA-NI, revestimentos sol-gel de proteção ao risco ou bio-ligantes sem isocianatos.",
        "regulatory_trigger": "Diretiva ESPR (Ecodesign) e normas CSRD/ESRS de circularidade e eliminação de bisfenóis/isocianatos.",
        "estimated_budget": 40000.0,
        "target_role": "Diretor(a) de Inovação Industrial & Materiais",
    },
    "Calçado & Borrachas Técnicas": {
        "cae": "15201",
        "cae_description": "Fabricação de calçado, solas e componentes elastoméricos",
        "primary_directive": "ESPR",
        "regulatory_deadline": "2027-2028",
        "urgency_level": "Alta",
        "substrate_material": "TPU, EVA, borracha vulcanizada e adesivos aquosos",
        "technical_challenge": "Formulação de solas com elastómeros bio-based/reciclados e adesivos aquosos sem solventes mantendo força de descolagem (SATRA TM411) e abrasão DIN.",
        "regulatory_trigger": "Passaporte Digital de Produto (ESPR Calçado) e restrições REACH a solventes aromáticos e isocianatos em colagens.",
        "estimated_budget": 38000.0,
        "target_role": "Responsável de Desenvolvimento de Materiais & Laboratório",
    },
    "Têxteis Funcionais": {
        "cae": "13950",
        "cae_description": "Acabamento e revestimento de têxteis técnicos e funcionais",
        "primary_directive": "ESPR",
        "regulatory_deadline": "2026-2028",
        "urgency_level": "Alta",
        "substrate_material": "Fibras têxteis técnicas + acabamentos DWR aquosos",
        "technical_challenge": "Acabamentos hidrofóbicos e antimicrobianos 100% livres de flúor (PFAS-free) e consolidação de fibras para reduzir libertação de microfibras na lavagem.",
        "regulatory_trigger": "Estratégia UE para Têxteis Sustentáveis (ESPR) e eliminação vinculativa de PFAS (C6/C8) em acabamentos DWR.",
        "estimated_budget": 40000.0,
        "target_role": "Diretor(a) de Acabamentos, Tinturaria & I&D",
    },
    "Cosmética & Detergentes": {
        "cae": "20410",
        "cae_description": "Fabricação de detergentes, tensioativos e cosmética formulada",
        "primary_directive": "REACH",
        "regulatory_deadline": "2026-2029",
        "urgency_level": "Crítica",
        "substrate_material": "Emulsões aquosas, tensioativos bio-based e biopolímeros reológicos",
        "technical_challenge": "Substituição de microplásticos sintéticos (acrilatos, microesferas) e conservantes restritos por modificadores reológicos biodegradáveis mantendo viscosidade e estabilidade.",
        "regulatory_trigger": "Proibição de microplásticos intencionalmente adicionados (REACH Entrada 78 / Reg. UE 2023/2055).",
        "estimated_budget": 35000.0,
        "target_role": "Responsável de Formulação Cosmética/Detergência & Assuntos Regulatórios",
    },
    "Agroindústria & Subprodutos": {
        "cae": "10890",
        "cae_description": "Agroindústria, transformação alimentar e valorização de subprodutos",
        "primary_directive": "ESPR",
        "regulatory_deadline": "2026-2030",
        "urgency_level": "Alta",
        "substrate_material": "Subprodutos agroindustriais ricos em celulose, lignina, polifenóis ou proteínas",
        "technical_challenge": "Extração, purificação e conversão de subprodutos agroindustriais em bio-polímeros, barreiras ou ingredientes funcionais.",
        "regulatory_trigger": "Metas de economia circular agroindustrial, redução de desperdício orgânico e substituição de aditivos/embalagens sintéticas.",
        "estimated_budget": 36000.0,
        "target_role": "Diretor(a) de Inovação / Qualidade & Valorização de Subprodutos",
    },
    "Agroalimentar & Subprodutos": {
        "cae": "10890",
        "cae_description": "Agroalimentar, processamento e valorização química/material de subprodutos",
        "primary_directive": "ESPR",
        "regulatory_deadline": "2026-2030",
        "urgency_level": "Alta",
        "substrate_material": "Subprodutos agroalimentares (bagaços, soro, borras, cascas) e correntes orgânicas",
        "technical_challenge": "Valorização química, extração de bioativos/polifenóis e conversão em biomateriais funcionais.",
        "regulatory_trigger": "Economia circular agroalimentar e substituição de aditivos/embalagens sintéticas.",
        "estimated_budget": 38000.0,
        "target_role": "Diretor(a) de Qualidade, I&D & Valorização de Subprodutos",
    },
    "Cortiça & Compósitos": {
        "cae": "16293",
        "cae_description": "Indústria da cortiça, aglomerados e compósitos estruturais",
        "primary_directive": "ESPR",
        "regulatory_deadline": "2026-2029",
        "urgency_level": "Alta",
        "substrate_material": "Grânulos/subprodutos de cortiça, resinas ligantes e matrizes poliméricas compósitas",
        "technical_challenge": "Ligantes bio-based livres de isocianatos/VOC e compatibilização de cortiça em matrizes poliméricas recicladas.",
        "regulatory_trigger": "Conformidade REACH (restrição diisocianatos) e requisitos ESPR de circularidade.",
        "estimated_budget": 40000.0,
        "target_role": "Diretor(a) de I&D / Materiais & Compósitos",
    },
}


NON_INDUSTRIAL_NOISE = (
    "anónimo", "anonimo", "confidencial", "confidential", "restaurante",
    "bocconcino", "hito solutions", "randstad", "adecco", "manpower",
    "kelly services", "michael page", "hays", "multitempo", "talenter",
    "amkor", "wistadts", "faze clan", "draft5", "metrópoles",
)
NOISE_TOPIC_TERMS = (
    "system-in-package", "semiconductor", "wafer", "microchip",
    "restaurante", "cozinha", "faze clan", "robban", "e-sports", "cerveja com anticorpos",
    "central de biomassa", "painéis solares", "energia fotovoltaica",
    "software developer", "full stack", "frontend", "backend", "ui/ux", "ux designer",
    "helpdesk", "cibersegurança", "cybersecurity", "salesforce",
)

# Regra 2: Blacklist canónica de entidades NÃO-clientes (instituições I&D, universidades, CoLABs,
# associações setoriais/entidades gestoras e distribuidores químicos).
NON_CLIENT_ACRONYMS = (
    "isq", "citeve", "centimfe", "inesc", "inl", "piep", "centi", "inegi",
    "ctcp", "ctcor", "ctcv", "ceii", "ceiia", "lneg", "ibmc", "i3s", "ciimar",
    "ipn", "cebal", "b2e", "ait", "aimplas", "fraunhofer", "spv",
    "apip", "cotec", "bcsd", "dksh", "imcd", "univar",
)

NON_CLIENT_PHRASES = (
    "universidade", "university", "instituto", "institute", "politécnico", "politecnico",
    "escola superior", "faculdade", "centro tecnológico", "centro tecnologico",
    "laboratório nacional", "laboratorio nacional", "colab", "collaborative laboratory",
    "laboratório colaborativo", "laboratorio colaborativo",
    "sociedade ponto verde", "pacto português", "pacto portugues",
    "novo verde", "eletrão", "eletrao", "valormed", "valorcar", "valorpneu",
    "entidade gestora", "associação", "associacao", "association",
    "confederação", "confederacao", "federação", "federacao",
    "câmara municipal", "camara municipal", "município", "municipio",
    "biesterfeld", "brenntag", "azelis", "safic-alcan", "quimidroga",
    "caldic", "nordmann", "distribuição química", "distribuicao quimica",
    "chemical distributor", "distribuidor químico", "distribuidor quimico",
    "randstad", "adecco", "michael page", "manpower", "multitempo", "talenter",
    "hays", "kelly services", "serlima", "vertente humana", "synergie", "gi group",
    "vidarural", "vida económica", "hipersuper", "marketeer", "ambiente magazine",
    "consultancy", "magellan", "inova+", "f6s",
)


def is_non_client_entity(name: str, context_text: str = "") -> bool:
    """Devolve True se a entidade for instituição I&D/universidade/CoLAB, associação, consultora RH, imprensa ou distribuidor químico."""
    name_low = (name or "").lower().strip()
    combo = f"{name_low} {(context_text or '').lower()}".strip()
    if any(phrase in name_low for phrase in NON_CLIENT_PHRASES):
        return True
    for acr in NON_CLIENT_ACRONYMS:
        if re.search(rf"(?<![a-z0-9]){re.escape(acr)}(?![a-z0-9])", name_low):
            return True
    # Verificar também contexto para frases inequívocas de distribuidor, consultora RH ("para empresa cliente") ou entidade pública
    if any(
        p in combo
        for p in (
            "entidade gestora de",
            "distribuidor de produtos químicos",
            "chemical distribution",
            "para empresa cliente",
            "recrutar para empresa",
            "empresa de trabalho temporário",
        )
    ):
        return True
    return False


def _infer_sector(text: str, sector_hint: str = "") -> Optional[str]:
    low = f"{text} {sector_hint}".lower()
    if any(n in low for n in NOISE_TOPIC_TERMS):
        return None
    if any(k in low for k in ["calçado", "calcado", "borracha", "footwear", "elastómer"]) or re.search(
        r"(?<![a-z0-9])(sola|solas|tpu|eva)(?![a-z0-9])", low
    ):
        return "Calçado & Borrachas Técnicas"
    if any(k in low for k in ["têxtil", "textil", "tecido", "fibra", "tinturaria", "textile", "dwr", "vestuário"]):
        return "Têxteis Funcionais"
    if any(k in low for k in ["cosmétic", "cosmetic", "detergente", "sabão", "higiene", "tensioativo", "surfactant", "skincare", "hair"]) or (
        "microplástico" in low and not any(p in low for p in ["microplásticos group", "mold", "injeç", "injec", "termoplást", "extrus", "qualidade série"])
    ):
        return "Cosmética & Detergentes"
    if any(k in low for k in ["papel", "cartão", "cartao", "celulos", "celulós", "pasta"]):
        return "Papel & Cartão"
    if any(k in low for k in ["vidro", "folha-de-flandres", "cortiça", "cortica", "cork", "alumínio"]) or re.search(
        r"(?<![a-z0-9])(lata|latas)(?![a-z0-9])", low
    ):
        return "Vidro, Metais & Cortiça"
    if any(k in low for k in ["agroindústr", "agroindustr", "bagaço", "bagaco", "soro lácteo", "vinícola", "azeite", "cervejeir", "agroalimentar"]):
        return "Agroindústria & Subprodutos"
    if any(k in low for k in ["verniz", "resina", "químic", "quimic", "coating", "abrasiv", "biocida", "solvente", "formulador"]) or re.search(
        r"(?<![a-z0-9])(tinta|tintas|inks?)(?![a-z0-9])", low
    ):
        return "Tintas, Resinas & Químicos"
    if any(k in low for k in ["microplásticos group", "embalag", "plástic", "plastic", "rpet", "hdpe", "poliolefin", "ppwr", "garrafa", "recicla", "espuma", "termoplást", "termoplast", "extrus", "moldação", "moldacao"]):
        return "Embalagens & Plásticos"
    if re.search(r"(?<![a-z0-9])(pet|pp)(?![a-z0-9])", low):
        return "Embalagens & Plásticos"
    if any(k in low for k in ["polímer", "polimer", "material", "materiais", "laboratór", "subproduto"]):
        return "Tintas, Resinas & Químicos"
    return None


def _extract_company_from_news_title(title: str, gemini_state: Dict[str, bool]) -> Optional[Tuple[str, str, str]]:
    """Extrai nome de empresa industrial portuguesa de manchetes jornalísticas."""
    low = title.lower()
    for name, sec, city in KNOWN_PT_INDUSTRIAL_COMPANIES:
        if re.search(rf"(?<![a-z]){re.escape(name.lower())}(?![a-z])", low):
            return name, sec, city

    # Tentar extrair entidades com sufixo empresarial português (S.A., SA, Lda, Group)
    m = re.search(r"\b([A-ZÁÉÍÓÚÂÊÔÃÕÇ][A-Za-zÁÉÍÓÚáéíóúÂÊÔâêôÃÕãõÇç0-9&\-\s]{2,35}?\s(?:S\.?A\.?|Lda\.?|Group|Portugal))\b", title)
    if m:
        candidate = m.group(1).strip(" -–—:")
        inferred = _infer_sector(title)
        if inferred and len(candidate) >= 4 and not any(bad in candidate.lower() for bad in ["portugal", "união europeia", "governo", "diário"]):
            return candidate, inferred, "Portugal"

    # Opcional: Gemini para extração apenas se tiver créditos disponíveis
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if api_key and not gemini_state.get("disabled", False):
        try:
            resp = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent",
                params={"key": api_key},
                json={
                    "contents": [{
                        "parts": [{
                            "text": (
                                f"Analisa este título de notícia em Portugal: '{title}'. "
                                "Se mencionar explicitamente uma empresa industrial privada (fábrica/produtor), devolve JSON "
                                '{"company": "Nome", "city": "Cidade"}. Caso seja notícia genérica sem empresa específica, devolve {"company": ""}.'
                            )
                        }]
                    }],
                    "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json"},
                },
                timeout=6,
            )
            if resp.status_code in (402, 403, 429):
                gemini_state["disabled"] = True
                return None
            if resp.status_code == 200:
                parsed = json.loads(resp.json()["candidates"][0]["content"]["parts"][0]["text"])
                cname = (parsed.get("company") or "").strip()
                inferred = _infer_sector(title)
                if cname and inferred and len(cname) >= 3:
                    return cname, inferred, (parsed.get("city") or "Portugal").strip()
        except Exception:
            pass

    return None


# Regra 1 (Signal-First): Mapeamento direto de sinais reais de texto para competências da Science 351
# (Nunca injeta PFAS/PCR ou outros desafios pelo CAE se o sinal não os mencionar)
SIGNAL_ANGLE_MAP: List[Tuple[Tuple[str, ...], Dict[str, str]]] = [
    (
        ("pfas", "flúor", "fluor", "bopa", "bopet", "revestiment", "barreira", "coating", "tinta", "verniz", "solvent", "bpa"),
        {
            "angle": "Desenvolvimento de revestimentos funcionais, barreiras hidro/lipofóbicas e formulações químicas livres de solventes ou substâncias restritas (PFAS/BPA)",
            "substrate": "Revestimentos barreira, substratos celulósicos ou matrizes poliméricas funcionais",
            "directive": "REACH",
            "trigger": "Restrição direta a substâncias químicas críticas / revestimentos referenciada no sinal detetado.",
        },
    ),
    (
        ("tensioativo", "surfactant", "cosmétic", "cosmetic", "detergente", "microplástic", "microplastic", "emulsão", "emulsao"),
        {
            "angle": "Reformulação de emulsões, tensioativos bio-based e substituição de microplásticos ou conservantes em detergência e cosmética",
            "substrate": "Emulsões aquosas, tensioativos e modificadores reológicos biodegradáveis",
            "directive": "REACH",
            "trigger": "Sinal explícito de formulação ou eliminação de ingredientes sintéticos restritos em cosmética/detergência.",
        },
    ),
    (
        ("pcr", "recicl", "plástic", "plastic", "polímer", "polymer", "bioplástic", "bio-based", "monomaterial", "ppwr", "extrus", "injeç", "injec"),
        {
            "angle": "Engenharia de polímeros, compatibilização de reciclados pós-consumo (PCR), conversão monomaterial ou formulação de bioplásticos",
            "substrate": "Termoplásticos industriais, poliolefinas, reciclados PCR ou biopolímeros",
            "directive": "PPWR",
            "trigger": "Requisito de reciclabilidade, incorporação PCR ou substituição polimérica explicitado no sinal.",
        },
    ),
    (
        ("adesiv", "cola", "resina", "borracha", "elastóm", "sola", "compósito", "composito", "cortiça", "cork"),
        {
            "angle": "Formulação de resinas, adesivos industriais de baixo VOC e compósitos/elastómeros com desempenho mecânico validado",
            "substrate": "Resinas, elastómeros, adesivos industriais ou compósitos de cortiça",
            "directive": "ESPR",
            "trigger": "Desafio em materiais compósitos, elastómeros ou sistemas adesivos evidenciado no sinal.",
        },
    ),
    (
        ("têxtil", "textil", "fibra", "tinturaria", "textile", "dwr"),
        {
            "angle": "Acabamentos têxteis funcionais, tinturaria sustentável e mitigação de libertação de microfibras",
            "substrate": "Fibras têxteis técnicas e banhos/acabamentos funcionais aquosos",
            "directive": "ESPR",
            "trigger": "Necessidade técnica em processos têxteis, acabamentos ou resíduos fibrosos documentada no sinal.",
        },
    ),
    (
        ("subproduto", "agroindústr", "bagaço", "soro", "efluente", "águas residuais", "resíduos", "residuos", "lamas", "valorização"),
        {
            "angle": "Valorização química e material de subprodutos agroindustriais ou tratamento avançado de efluentes e correntes residuais",
            "substrate": "Subprodutos orgânicos/industriais, lamas ou correntes de efluentes fabris",
            "directive": "ESPR",
            "trigger": "Sinal de valorização de subprodutos industriais ou mitigação de passivo/efluente detetado na empresa.",
        },
    ),
    (
        ("ensaio", "laborat", "caracterização", "caracterizacao", "formulador", "formulação", "formulacao", "engenheiro de materiais", "qualidade e produto"),
        {
            "angle": "I&D aplicada, formulação à escala laboratorial/piloto e ensaios físico-químicos e mecânicos para validação industrial",
            "substrate": "Materiais e formulações industriais abrangidas pelo sinal técnico detetado",
            "directive": "ESPR",
            "trigger": "Procura ativa de competências de materiais/formulação/qualidade ou ensaios de produto identificada na empresa.",
        },
    ),
]


def derive_signal_first_technical_challenge(
    evidence_text: str,
    sector: str,
    problem_category: str = "",
) -> Dict[str, str]:
    """
    Regra 1 (Proibição de Template Injection):
    Constrói o desafio técnico, substrato e enquadramento exclusivamente a partir do sinal detetado,
    sem injetar templates regulatórios pelo CAE quando o texto não os refere.
    """
    low = (evidence_text or "").lower()
    clean_ev = re.sub(r"\s+", " ", (evidence_text or "")).strip()

    from .problem_detector import NON_SCIENCE351_DOMAIN_PATTERNS, SOLVED_OR_SHIPPED_PATTERNS

    if any(np in low for np in NON_SCIENCE351_DOMAIN_PATTERNS) and not any(
        hard_chem in low
        for hard_chem in ("pfas", "polímer", "polymer", "formulação", "formulacao", "revestiment", "tensioativo", "microplástic", "efluente")
    ):
        return {
            "technical_challenge": "",
            "substrate_material": "",
            "primary_directive": "",
            "regulatory_trigger": "",
        }
    if any(sp in low for sp in SOLVED_OR_SHIPPED_PATTERNS) and "biomassa" in low:
        return {
            "technical_challenge": "",
            "substrate_material": "",
            "primary_directive": "",
            "regulatory_trigger": "",
        }

    def _kw_match(text_low: str, kw: str) -> bool:
        if kw in ("cola", "sola", "cork", "pcr", "dwr"):
            return bool(re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", text_low))
        return kw in text_low

    for keywords, mapping in SIGNAL_ANGLE_MAP:
        if any(_kw_match(low, k) for k in keywords):
            return {
                "technical_challenge": f"[Sinal Direto: {clean_ev[:180]}] {mapping['angle']}." if clean_ev else mapping["angle"],
                "substrate_material": mapping["substrate"],
                "primary_directive": mapping["directive"],
                "regulatory_trigger": mapping["trigger"],
            }

    # Regra 1: Sem sinal compatível com química, polímeros, revestimentos, adesivos, tensioativos, subprodutos ou ensaios -> NÃO injetar desafio por CAE
    return {
        "technical_challenge": "",
        "substrate_material": "",
        "primary_directive": "",
        "regulatory_trigger": "",
    }


def detect_pt_funding_and_outsourcing_trigger(text: str, is_job_signal: bool = False) -> Dict[str, Any]:
    """
    Regra 6 (Gatilho Financeiro e Fiscal PT):
    Identifica elegibilidade/histórico em incentivos PT (ANI/SIFIDE, Portugal 2030, Compete 2030, PRR)
    ou recrutamento de Produto/Qualidade/Processos sem laboratório químico interno avançado.
    """
    low = (text or "").lower()
    funding_kws = (
        "sifide", "ani", "portugal 2030", "pt2030", "compete 2030", "compete2030",
        "prr", "agenda mobilizadora", "copromoção", "copromocao", "siid",
    )
    has_funding_history = any(k in low for k in funding_kws)

    outsourcing_roles = (
        "engenheiro de produto", "engenharia de produto", "engenheiro de qualidade",
        "qualidade e produto", "engenheiro de processos", "engenheiro de processo",
        "técnico de qualidade", "tecnico de qualidade", "técnico de desenvolvimento de produto",
    )
    has_own_chem_lab = any(
        lab in low
        for lab in ("laboratório próprio de química", "laboratório avançado de química", "centro de i&d químico próprio")
    )
    has_outsourcing_profile = (
        (is_job_signal or any(r in low for r in outsourcing_roles))
        and any(r in low for r in outsourcing_roles)
        and not has_own_chem_lab
    )

    if has_funding_history and has_outsourcing_profile:
        return {
            "has_funding_bonus": True,
            "funding_type": "funding_and_outsourcing",
            "funding_label": "Histórico ANI/SIFIDE/PT2030 + Recrutamento Produto/Qualidade sem laboratório químico próprio",
            "bonus_points": 12,
        }
    if has_funding_history:
        return {
            "has_funding_bonus": True,
            "funding_type": "public_funding",
            "funding_label": "Histórico/Sinal ANI · SIFIDE · Portugal 2030 / Compete 2030 / PRR",
            "bonus_points": 10,
        }
    if has_outsourcing_profile:
        return {
            "has_funding_bonus": True,
            "funding_type": "rd_outsourcing_profile",
            "funding_label": "Recrutamento Produto/Qualidade/Processos sem laboratório avançado próprio (alta propensão à subcontratação SIFIDE II)",
            "bonus_points": 8,
        }
    return {
        "has_funding_bonus": False,
        "funding_type": "none",
        "funding_label": "Elegível para crédito fiscal SIFIDE II (até 82,5% via entidade acreditada ANI Science 351) ou Portugal 2030",
        "bonus_points": 0,
    }


def compute_calibrated_lead_score(
    *,
    has_specific_problem: bool,
    has_pt_industrial_capacity: bool,
    has_validated_technical_dm: bool,
    problem_strength: int = 40,
    funding_bonus_pts: int = 0,
) -> Dict[str, Any]:
    """
    Regra 4 (Recalibração do Lead Score 0–100):
    - Remove qualquer bónus automático de "Contexto Legal por CAE" sem prova da empresa.
    - O score SÓ pode ultrapassar 75 pontos quando existem em simultâneo:
      (a) dor técnica específica comprovada + (b) capacidade industrial em PT + (c) decisor técnico/I&D/Operações com domínio validado.
    """
    prob_pts = max(0, min(48, int(problem_strength))) if has_specific_problem else 0
    pt_pts = 18 if has_pt_industrial_capacity else 0
    dm_pts = 22 if has_validated_technical_dm else 0
    fund_pts = max(0, min(12, int(funding_bonus_pts))) if has_specific_problem else 0

    raw_total = max(0, min(100, prob_pts + pt_pts + dm_pts + fund_pts))
    all_three_verified = bool(has_specific_problem and has_pt_industrial_capacity and has_validated_technical_dm)
    final_score = raw_total if all_three_verified else min(raw_total, 74)

    return {
        "score": final_score,
        "all_three_verified": all_three_verified,
        "capped_below_75": not all_three_verified,
        "breakdown": {
            "problem_evidence": prob_pts,
            "pt_industrial_capacity": pt_pts,
            "validated_technical_dm": dm_pts,
            "pt_funding_sifide_bonus": fund_pts,
        },
    }


def build_real_product_technical_challenge(
    company_name: str,
    real_product_activity: str,
    sector: str,
    ecosystem: str = "",
) -> Dict[str, str]:
    """
    Constrói `technical_challenge` e `problem_summary` ancorados no produto real extraído do website
    da empresa (nunca usando um template cego desconectado da atividade real).
    """
    clean_prod = re.sub(r"\s+", " ", (real_product_activity or "")).strip(" |•-–—")
    clean_eco = re.sub(r"\s+", " ", (ecosystem or "")).strip()
    tpl = SECTOR_TEMPLATES.get(sector) or {}
    directive = tpl.get("primary_directive") or "ESPR"
    substrate = tpl.get("substrate_material") or f"Materiais e formulações ({sector or 'Indústria PT'})"

    if clean_prod:
        sig_first = derive_signal_first_technical_challenge(
            evidence_text=f"{clean_prod}. {clean_eco}",
            sector=sector,
        )
        if sig_first.get("technical_challenge"):
            challenge = (
                f"Produto/Atividade real ({company_name}): {clean_prod[:180]}. "
                f"Foco I&D Science 351: {sig_first['technical_challenge']}"
            )
            return {
                "technical_challenge": challenge[:420],
                "problem_summary": f"{clean_prod[:120]} — {sig_first['technical_challenge'][:110]}"[:240],
                "substrate_material": sig_first.get("substrate_material") or substrate,
                "primary_directive": sig_first.get("primary_directive") or directive,
                "regulatory_trigger": sig_first.get("regulatory_trigger") or (
                    f"Otimização material/regulatória ({sig_first.get('primary_directive') or directive}) "
                    f"aplicada à gama real: {clean_prod[:140]}"
                ),
            }

        challenge = (
            f"Otimização química/material e conformidade regulatória ({directive}) aplicada ao produto real "
            f"de {company_name}: {clean_prod[:200]} (reformulação, validação laboratorial e escala piloto)."
        )
        return {
            "technical_challenge": challenge[:420],
            "problem_summary": f"Produto real: {clean_prod[:150]} — Desafio I&D ({directive})"[:240],
            "substrate_material": f"{clean_prod[:120]} ({substrate})"[:180],
            "primary_directive": directive,
            "regulatory_trigger": (
                f"Conformidade {directive} / economia circular e desempenho técnico para {clean_prod[:140]}."
            ),
        }

    # Sem texto de produto disponível: manter mínimo transparente ligado ao ecossistema
    eco_label = clean_eco or sector or "Indústria PT"
    return {
        "technical_challenge": (
            f"Diagnóstico técnico I&D ({directive}) para operações industriais de {company_name} "
            f"no ecossistema {eco_label}."
        ),
        "problem_summary": f"{company_name} ({eco_label}) — Validação técnica e I&D ({directive})"[:240],
        "substrate_material": substrate,
        "primary_directive": directive,
        "regulatory_trigger": tpl.get("regulatory_trigger") or f"Enquadramento {directive} ({eco_label}).",
    }


def compute_two_tier_lead_score(
    *,
    has_pt_industrial_capacity: bool,
    has_explicit_query_evidence: bool,
    has_validated_technical_dm: bool,
    is_ecosystem_member: bool = False,
    has_real_product_activity: bool = False,
    evidence_count: int = 0,
    funding_bonus_pts: int = 0,
) -> Dict[str, Any]:
    """
    Scoring estrito de qualificação em 2 Tiers:
    - TIER 1 (80–100 — Sinal Explícito): Empresa industrial PT validada + evidência direta nas Queries A/B/C
      (projeto I&D, alvo material/embalagem/sustentabilidade no site/PDF ou vaga técnica) + decisor técnico validado.
    - TIER 2 (65–79 — Conta Alvo de Alto Fit / Sinais de Ecossistema): Empresa industrial PT validada
      pertencente ao Pacto dos Plásticos, APIP ou Agendas PRR/PT2030 (ou atividade real extraída do site),
      mesmo com texto técnico curto, com narrativa SIFIDE II (82,5% ANI) ativa.
    """
    if not has_pt_industrial_capacity:
        base = compute_calibrated_lead_score(
            has_specific_problem=bool(has_explicit_query_evidence or has_real_product_activity),
            has_pt_industrial_capacity=False,
            has_validated_technical_dm=has_validated_technical_dm,
            problem_strength=30 if has_explicit_query_evidence else 20,
            funding_bonus_pts=funding_bonus_pts,
        )
        return {
            "score": min(64, int(base["score"])),
            "tier": "Unqualified",
            "tier_label": "Sem Capacidade Industrial PT Validada",
            "breakdown": base["breakdown"],
        }

    ev_pts = min(12, max(0, int(evidence_count)) * 2)
    fund_pts = min(8, max(0, int(funding_bonus_pts)))

    if has_explicit_query_evidence and has_validated_technical_dm:
        raw_t1 = 80 + ev_pts + fund_pts
        score = max(80, min(100, raw_t1))
        return {
            "score": score,
            "tier": "Tier 1",
            "tier_label": "Tier 1 — Sinal Explícito",
            "breakdown": {
                "pt_industrial_capacity": 18,
                "query_abc_evidence": 38 + ev_pts,
                "validated_technical_dm": 24,
                "pt_funding_sifide_bonus": fund_pts,
            },
        }

    if is_ecosystem_member or has_real_product_activity or has_explicit_query_evidence:
        raw_t2 = (
            65
            + (5 if has_explicit_query_evidence else 0)
            + (4 if is_ecosystem_member else 0)
            + (3 if has_real_product_activity else 0)
            + min(2, max(0, int(evidence_count)))
        )
        score = max(65, min(79, raw_t2))
        return {
            "score": score,
            "tier": "Tier 2",
            "tier_label": "Tier 2 — Conta Alvo de Alto Fit / Sinais de Ecossistema",
            "breakdown": {
                "pt_industrial_capacity": 18,
                "ecosystem_fit": 28 + (4 if is_ecosystem_member else 0),
                "real_product_grounding": 19 if has_real_product_activity else 14,
                "query_abc_partial": 5 if has_explicit_query_evidence else 0,
            },
        }

    return {
        "score": 45,
        "tier": "Unqualified",
        "tier_label": "Sem Sinais ou Enquadramento Suficiente",
        "breakdown": {
            "pt_industrial_capacity": 18,
            "ecosystem_fit": 0,
            "real_product_grounding": 0,
        },
    }


def classify_signal_to_lead(raw_signal: Dict[str, Any], gemini_state: Dict[str, bool]) -> Optional[Dict[str, Any]]:
    """Converte um sinal bruto numa oportunidade estruturada pronta para o CRM Science 351 (Signal-First)."""
    company_name = (raw_signal.get("company_name") or "").strip()
    city = (raw_signal.get("city") or "Portugal").strip()
    title = (raw_signal.get("title") or "").strip()
    sector_hint = raw_signal.get("sector_hint") or ""
    excerpt_raw = raw_signal.get("excerpt") or ""
    body_raw = raw_signal.get("body_text") or ""
    source_url = raw_signal.get("source_url") or ""
    website = (raw_signal.get("website") or "").strip()

    if company_name and (
        any(noise in company_name.lower() for noise in NON_INDUSTRIAL_NOISE)
        or is_non_client_entity(company_name, f"{title} {excerpt_raw} {body_raw[:500]}")
    ):
        return None

    if not company_name:
        extracted = _extract_company_from_news_title(title, gemini_state)
        if not extracted:
            return None
        company_name, inferred_sec, inferred_city = extracted
        if any(noise in company_name.lower() for noise in NON_INDUSTRIAL_NOISE) or is_non_client_entity(company_name, title):
            return None
        sector = inferred_sec
        if city == "Portugal" and inferred_city:
            city = inferred_city
    else:
        sector = _infer_sector(
            f"{company_name} {title} {excerpt_raw} {body_raw[:1200]}",
            sector_hint,
        )
        if not sector:
            return None

    # Regra 2 (Checklist final sobre nome/contexto completo)
    if is_non_client_entity(company_name, f"{title} {excerpt_raw} {website}"):
        return None

    # Regra 3: Validar identidade/domínio PT se já existir URL corporativo conhecido
    from .enrichment import has_active_pt_presence, validate_pt_company_identity_and_domain

    if website:
        id_ok, _ = validate_pt_company_identity_and_domain(
            company_name=company_name,
            domain_or_url=website,
            page_text=f"{title} {excerpt_raw} {body_raw[:1000]}",
            title=title,
            city=city,
        )
        if not id_ok:
            return None

    from .problem_detector import evaluate_problem_evidence

    signal_type = raw_signal.get("signal_type", "Imprensa PT")

    # Regra estrita: nenhuma empresa se torna Lead sem evidência comprovada de problema/necessidade compatível com Science 351
    problem_eval = evaluate_problem_evidence(
        signal_type=signal_type,
        title=title,
        excerpt=excerpt_raw,
        body_text=body_raw,
        source_url=source_url,
    )
    if not problem_eval["has_explicit_problem"]:
        return None

    tpl = SECTOR_TEMPLATES[sector]
    problem_summary = (raw_signal.get("problem_summary") or problem_eval["problem_summary"]).strip()
    problem_category = (raw_signal.get("problem_category") or problem_eval["problem_category"]).strip()
    evidence_quote = problem_eval["evidence_quote"] or excerpt_raw

    # Regra 1: Sem template injection — derivar desafio/substrato diretamente do sinal comprovado
    signal_first = derive_signal_first_technical_challenge(
        evidence_text=f"{title}. {evidence_quote}. {body_raw[:800]}",
        sector=sector,
        problem_category=problem_category,
    )
    if not signal_first.get("technical_challenge"):
        return None

    # Regra 6: Gatilho Financeiro/Fiscal PT (ANI/SIFIDE/PT2030 ou outsourcing sem lab próprio)
    funding_info = detect_pt_funding_and_outsourcing_trigger(
        f"{title} {excerpt_raw} {body_raw[:1500]} {evidence_quote}",
        is_job_signal=(signal_type in ("Vaga Ativa", "BEP Pública")),
    )

    # Regra 3 + 4: Confirmar presença industrial PT; decisor técnico validado inicia False até Waterfall/enriquecimento
    pt_confirmed = has_active_pt_presence(
        company_name=company_name,
        domain_or_url=website or source_url,
        text=f"{city} {title} {excerpt_raw} {body_raw[:1000]}",
        city=city,
    )
    prob_pts = 46 if "Substituição" in problem_category or "Passivo" in problem_category else 40
    score_res = compute_calibrated_lead_score(
        has_specific_problem=True,
        has_pt_industrial_capacity=pt_confirmed,
        has_validated_technical_dm=False,
        problem_strength=prob_pts,
        funding_bonus_pts=funding_info["bonus_points"],
    )

    raw_size = (raw_signal.get("size_employees") or "").strip()
    size_employees = raw_size or "Indústria PT"

    funding_note = f" | Incentivo/Subcontratação: {funding_info['funding_label']}" if funding_info["has_funding_bonus"] else ""

    return {
        "company_name": company_name,
        "nif": "Por validar",
        "cae": tpl["cae"],
        "cae_description": f"{sector} • {tpl['cae_description']}",
        "country": "PT",
        "city": city,
        "website": website,
        "size_employees": size_employees,
        "primary_directive": signal_first["primary_directive"],
        "regulatory_trigger": signal_first["regulatory_trigger"],
        "regulatory_deadline": tpl["regulatory_deadline"],
        "urgency_level": "Crítica" if problem_category in ("Substituição Química / Material Obrigatória", "Passivo / Pressão Ambiental & Incidente") else "Alta",
        "substrate_material": signal_first["substrate_material"],
        "technical_challenge": signal_first["technical_challenge"],
        "target_trl": "TRL 4-6",
        "estimated_budget": tpl["estimated_budget"],
        "contact_name": "Decisor Técnico por Enriquecer (Clay/LinkedIn)",
        "contact_role": tpl["target_role"],
        "contact_email": "",
        "contact_phone": "",
        "contact_linkedin": "",
        "lead_score": score_res["score"],
        "status": "Novo",
        "notes": f"Evidência ({problem_category}) via {raw_signal.get('source_name')}: {evidence_quote}{funding_note}",
        "signal_origin": signal_type,
        "sector": sector,
        "problem_summary": problem_summary,
        "problem_category": problem_category,
        "signal_payload": {
            "signal_type": signal_type,
            "source_name": raw_signal.get("source_name", ""),
            "title": title,
            "excerpt": f"{evidence_quote}"[:300],
            "source_url": source_url,
        },
    }
