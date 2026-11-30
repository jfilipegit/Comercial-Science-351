"""
Motor Híbrido de Síntese Científico-Mecânica (Química + Engenharia Mecânica + Regulação).
Combina recuperação multi-fonte em tempo real, validação factual (Crossref + PubChem),
salvaguardas térmicas/regulatórias, pontuação transparente de viabilidade e porta lógica
estrita para declarar ausência de solução viável quando a evidência é insuficiente.
"""
import json
import math
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional, Tuple

import requests

from country_rules import get_fiscal_framework, get_tax_incentive_rule, normalize_iso_country_code
from db_core import get_db_connection
from lead_discovery.pain_maturity import OPEN_INNOVATION_SIGNAL_TYPE, extract_open_innovation_challenge

from .cache import ensure_report_coherence, get_cached, save_feasibility_report, set_cached
from .config import GEMINI_API_KEY, MIN_VERIFIED_SOURCES, MIN_VIABILITY_THRESHOLD
from .patent_fto import (
    LLM_PATENT_FTO_POLICY_BLOCK,
    build_patent_fto_assessment,
    get_fto_legal_disclaimer,
)
from .cost_estimator import enrich_candidates_with_lower_cost_search, evaluate_candidate_cost
from .gemini_router import call_best_lightweight_gemini, get_router_diagnostics
from .connectors import (
    AramisScientificConnector,
    ArxivConnector,
    CameoClpReactivityConnector,
    CordisScientificConnector,
    CoreApiConnector,
    CrossrefSearchConnector,
    CrossrefVerifier,
    DigitalCsicConnector,
    DoraLib4riConnector,
    EchaRegulatoryConnector,
    EfsaOpenFoodToxConnector,
    EpoOpsConnector,
    EthResearchCollectionConnector,
    EuropePMCConnector,
    FraunhoferPublicaConnector,
    InfoscienceEpflConnector,
    NasaNtrsConnector,
    NistWebbookConnector,
    OepmInvenesConnector,
    OpenAlexConnector,
    PubChemConnector,
    PubMedConnector,
    RcaapConnector,
    SemanticScholarConnector,
    SwissregPatentConnector,
    UsptoPatentsViewConnector,
    WipoPatentscopeConnector,
    ZenodoConnector,
)
from .knowledge_guardrails import (
    ANALYTICAL_BIO_FALLBACK_TESTS,
    SCIENCE351_RTCS,
    SECTOR_REGIMES,
    SUBSTRATE_PROFILES,
    SURFACE_BARRIER_FALLBACK_TESTS,
    check_regulatory_conflicts,
    check_thermal_compatibility,
    classify_validation_regime,
    detect_physical_contradictions,
    evaluate_active_regulatory_filter,
    evaluate_sector_chemical_compliance,
    identify_substrate_domain,
    is_banned_chemical_name,
    resolve_sector_regime,
    validate_synthesis_coherence,
)

# Tradução de termos técnicos PT -> EN para maximizar precisão em OpenAlex / Semantic Scholar / EPMC / NTRS
PT_TO_EN_TERMS: Dict[str, str] = {
    "embalagens": "packaging",
    "embalagem": "packaging",
    "plástico": "plastic",
    "plásticos": "plastics",
    "reciclado": "recycled",
    "reciclável": "recyclable",
    "reciclabilidade": "recyclability",
    "compatibilizantes": "compatibilizer",
    "compatibilização": "compatibilization",
    "barreira": "barrier",
    "barreiras": "barrier",
    "hidrofóbicas": "hydrophobic",
    "hidrofóbica": "hydrophobic",
    "lipofóbicas": "oleophobic grease-resistant",
    "óleo": "oil",
    "gordura": "grease",
    "papel": "paper",
    "cartão": "paperboard",
    "celulósicas": "cellulose",
    "celulose": "cellulose",
    "virgens": "",
    "dobragem": "folding creasing",
    "rasgo": "tear",
    "mantendo": "",
    "takeaway": "food packaging",
    "contacto alimentar": "food contact",
    "flúor": "fluorine-free",
    "isentas de flúor": "fluorine-free",
    "verniz": "coating varnish",
    "vernizes": "coatings",
    "folha-de-flandres": "tinplate",
    "alumínio": "aluminum",
    "corrosão": "corrosion",
    "cura térmica": "thermal cure",
    "resina": "resin",
    "resinas": "resins",
    "alquídicas": "alkyd",
    "polióis": "polyols",
    "tinta": "paint",
    "tintas": "paints coatings",
    "emulsão aquosa": "waterborne emulsion",
    "biocida": "biocide antimicrobial",
    "biocidas": "biocides antimicrobial",
    "antimicrobiana": "antimicrobial",
    "cortiça": "cork",
    "compósitos": "composites",
    "compósito": "composite",
    "ligantes": "binders adhesive",
    "ligante": "binder adhesive",
    "isocianatos": "isocyanate-free",
    "vidro": "glass",
    "garrafa": "glass bottle",
    "espessura": "lightweighting thickness",
    "pressão interna": "internal pressure strength",
    "revestimentos": "coatings",
    "revestimento": "coating",
    "filmes": "films",
    "filme": "film",
    "multicamada": "multilayer",
    "monomaterial": "monomaterial",
    "estiramento": "stretching orientation",
    "mecânicas": "mechanical properties",
    "mecânica": "mechanical",
    "viscosidade": "viscosity rheology",
    "solventes": "solvent-free",
    "biodegradável": "biodegradable",
    "solúvel em água": "water-soluble",
    "adesivo": "adhesive",
    "resistência": "strength resistance",
    "tração": "tensile",
    "impacto": "impact",
    "delaminação": "delamination peel",
    "calçado": "footwear shoe",
    "sola": "sole outsole",
    "solas": "outsole footwear",
    "borracha": "rubber elastomer",
    "borrachas": "rubber elastomers",
    "têxtil": "textile",
    "têxteis": "textiles",
    "tecido": "fabric textile",
    "repelência": "water repellent DWR",
    "microfibra": "microfiber",
    "microfibras": "microfiber",
    "cosmética": "cosmetic",
    "cosmético": "cosmetic",
    "cosméticos": "cosmetics",
    "creme": "cosmetic cream",
    "loção": "cosmetic lotion",
    "parabenos": "paraben",
    "parabeno": "paraben",
    "isotiazolinonas": "isothiazolinone",
    "isotiazolinona": "isothiazolinone",
    "detergente": "detergent surfactant",
    "detergentes": "detergents surfactants",
    "microplásticos": "microplastics",
    "tensioativo": "surfactant",
    "tensioativos": "surfactants",
    "algodão": "cotton",
    "tingimento": "dyeing",
    "corante": "dye colorant",
    "corantes": "dyes colorants",
    "natural": "natural bio-based",
    "naturais": "natural bio-based",
    "cerâmica": "ceramic",
    "refractária": "refractory",
    "refratária": "refractory",
    "silicone": "silicone polysiloxane",
    "alimentar": "food contact",
    "temperatura": "temperature thermal",
    "conservante": "preservative",
    "conservantes": "preservatives",
    "preservação": "preservation",
    "espessante": "thickener rheology",
    "emulsão": "emulsion",
    "biodegradabilidade": "biodegradability",
    "despolimerização": "depolymerization",
    "enzimática": "enzymatic",
    "catalisador": "catalyst",
    "antioxidante": "antioxidant",
    "nanopartículas": "nanoparticles",
    "madeira": "wood",
    "espuma": "foam",
    "poliuretano": "polyurethane",
    "elastómero": "elastomer",
    "puro": "pure",
    "água": "water",
    "fibras": "fibers",
    "fibra": "fiber",
    "esfoliante": "exfoliating",
    "cera": "wax",
    "ceras": "wax",
    "amido": "starch",
    "quitosano": "chitosan",
    "lignina": "lignin",
    "sílica": "silica",
    "espessantes": "thickener",
    "biodegradáveis": "biodegradable",
    "acrílicos": "acrylic",
    "acrílicas": "acrylic",
    "acrílico": "acrylic",
    "concentrado": "concentrated",
    "lata": "can",
    "latas": "can",
    "estampagem": "stamping forming",
    "resistente": "resistant",
    "sopro": "blow molding",
    "injeção": "injection molding",
    "extrusão": "extrusion",
    "compostável": "compostable",
    "cura": "curing",
    "uv": "UV curing",
    "envelhecimento": "aging durability",
    "migração": "migration",
    "embalagens alimentares": "food packaging",
    "solventes orgânicos": "organic solvent-free",
    "laminação": "lamination",
    "deslaminação": "delamination",
    "automóvel": "automotive",
    "estofos": "upholstery",
    "desperdícios": "waste",
    "multimaterial": "multilayer multimaterial",
    "termoplásticos": "thermoplastic",
    "termoplástico": "thermoplastic",
    "arquitetónica": "architectural",
    "arquitetónicas": "architectural",
    "subprodutos": "byproducts",
    "bagaço": "pomace",
    "extração": "extraction",
    "polifenóis": "polyphenols",
    "enológico": "wine cork",
    "monomateriais": "monomaterial",
}

# Léxico expandido de agentes químicos reais validáveis no PubChem e em literatura científica
CHEMICAL_LEXICON: List[Tuple[str, str, str]] = [
    ("chitosan", "Quitosano", "Biopolímero catiónico filmogénico com barreira a óleos e atividade antimicrobiana"),
    ("polyvinyl alcohol", "Álcool Polivinílico (PVOH)", "Polímero hidrossolúvel de alta barreira ao oxigénio"),
    ("carboxymethyl cellulose", "Carboximetilcelulose (CMC)", "Derivado celulósico espessante e formador de película"),
    ("cellulose nanofibril", "Nanofibrilas de Celulose (CNF)", "Reforço mecânico e rede densa de barreira a gases"),
    ("nanocrystalline cellulose", "Nanocristais de Celulose (CNC)", "Reforço cristalino de barreira e módulo mecânico"),
    ("cellulose acetate", "Acetato de Celulose", "Éster celulósico termoplástico ou filmogénico para barreira e fibras"),
    ("montmorillonite", "Montmorilonite / Argila Lamelar (MMT)", "Nanocarga lamelar inorgânica para caminho tortuoso de difusão"),
    ("kaolin", "Caulinite", "Carga mineral lamelar para revestimentos barreira em papel"),
    ("bentonite", "Bentonite", "Argila esmectítica lamelar para barreira gasosa e reologia"),
    ("halloysite", "Halosite (HNTs)", "Nanotubos naturais de aluminossilicato para reforço e libertação controlada"),
    ("silicon dioxide", "Sílica Coloidal / SiO2", "Reforço inorgânico de dureza superficial, abrasão e barreira"),
    ("tetraethoxysilane", "Tetraetoxissilano (TEOS)", "Precursor sol-gel formador de rede híbrida siloxano"),
    ("organosilane", "Organossilanos (GPTMS / Silanos)", "Agente de acoplamento interfacial substrato-matriz"),
    ("citric acid", "Ácido Cítrico", "Reticulante polifuncional bio-baseado (esterificação com hidroxilos)"),
    ("carnauba wax", "Cera de Carnaúba", "Modificador hidrofóbico natural para redução de WVTR"),
    ("beeswax", "Cera de Abelha", "Emulsão lipídica hidrofóbica natural de baixa permeabilidade ao vapor"),
    ("candelilla wax", "Cera de Candelila", "Cera vegetal dura hidrofóbica para revestimentos barreira"),
    ("rosin", "Colofónia / Ésteres de Resina", "Resina terpénica natural promotora de hidrofobicidade e adesão (tackifier)"),
    ("epoxidized soybean oil", "Óleo de Soja Epoxidado (ESBO)", "Plastificante reativo e extensor de cadeia bio-baseado"),
    ("epoxidized linseed oil", "Óleo de Linhaça Epoxidado (ELO)", "Reticulante e plastificante epoxídico bio-baseado de maior funcionalidade"),
    ("castor oil", "Óleo de Rícino / Polióis de Rícino", "Poliol natural hidrofóbico para poliuretanos e revestimentos bio-based"),
    ("maleic anhydride", "Polímero Enxertado com Anidrido Maleico (PE/PP-g-MAH)", "Compatibilizante interfacial entre fases poliméricas imiscíveis"),
    ("glycidyl methacrylate", "Copolímero com Metacrilato de Glicidilo (GMA)", "Extensor de cadeia reativo para reconstrução de massa molar em rPET"),
    ("zinc oxide", "Óxido de Zinco (ZnO)", "Agente antimicrobiano e filtro UV mineral sem libertação de COVs"),
    ("lignin", "Lignina Técnica", "Polifenol natural para bio-adesivos, antioxidante e barreira UV"),
    ("tannic acid", "Ácido Tânico", "Polifenol bio-baseado com capacidade quelante, adesiva e antimicrobiana"),
    ("vanillin", "Vanilina / Epóxi de Vanilina", "Monómero fenólico renovável para resinas termoendurecíveis e vitrímeros"),
    ("cardanol", "Cardanol", "Fenol alquilado bio-based para resinas epóxi/fenólicas flexíveis e hidrofóbicas"),
    ("glycerol", "Glicerol", "Plastificante e poliol bio-baseado"),
    ("sorbitol", "Sorbitol", "Plastificante resistente para matrizes celulósicas/amido"),
    ("sodium alginate", "Alginato de Sódio", "Polissacarídeo gelificante para revestimentos barreira em papel"),
    ("starch", "Amido Modificado", "Matriz polissacarídica bio-baseada para revestimentos"),
    ("polylactic acid", "Ácido Polilático (PLA)", "Biopoliéster termoplástico compostável"),
    ("polyhydroxyalkanoate", "Polihidroxialcanoatos (PHA)", "Biopoliéster microbiano com barreira moderada ao vapor de água"),
    ("polyhydroxybutyrate", "Polihidroxibutirato (PHB/PHBV)", "Biopoliéster fermentativo cristalino para barreira e filmes biodegradáveis"),
    ("polybutylene succinate", "Polibutileno Succinato (PBS)", "Biopoliéster tenaz para extrusão, selagem térmica e filmes compostáveis"),
    ("polybutylene adipate terephthalate", "PBAT (Polibutileno Adipato Tereftalato)", "Copoliéster biodegradável dúctil para compatibilização de filmes"),
    ("polycaprolactone", "Policaprolactona (PCL)", "Poliéster biodegradável de baixo ponto de fusão para revestimentos e tenacificação"),
    ("polyethylene furanoate", "Polietileno Furanoato (PEF)", "Poliéster bio-based de altíssima barreira a O2/CO2 alternativa ao PET"),
    ("itaconic acid", "Ácido Itacónico", "Monómero vinílico bio-based para resinas acrílicas/poliéster sustentáveis"),
    ("azelaic acid", "Ácido Azelaico", "Diácido alifático bio-based para poliésteres flexíveis e revestimentos"),
    ("sebacic acid", "Ácido Sebácico", "Diácido bio-based de cadeia longa para poliésteres hidrofóbicos e poliamidas"),
    ("zein", "Zeína (Proteína de Milho)", "Proteína hidrofóbica natural formadora de filme resistente a gorduras"),
    ("shellac", "Goma-laca (Shellac)", "Resina natural lipofóbica e barreira à humidade"),
    ("calcium carbonate", "Carbonato de Cálcio (CaCO3)", "Carga mineral para rigidez e modulação de porosidade"),
    ("acrylic", "Resinas Acrílicas Funcionais", "Base aquosa ou termoendurecível isenta de BPA para revestimentos"),
    ("polyester", "Poliéster Saturado Carboxilado", "Resina base para vernizes metálicos BPA-NI de elevada flexibilidade"),
    ("cyclic carbonate", "Carbonatos Cíclicos / NIPU", "Precursores para poliuretanos livres de isocianatos"),
    ("phytic acid", "Ácido Fítico", "Reticulante e promotor de adesão/retardância natural"),
    ("graphene oxide", "Óxido de Grafeno", "Nanoplaquetas bidimensionais de alta barreira gasosa"),
    ("polydimethylsiloxane", "Polidimetilsiloxano (PDMS)", "Modificador hidrofóbico e lubrificante superficial sem flúor"),
    ("natural rubber", "Borracha Natural / Bio-Elastómero", "Matriz elastomérica renovável para solas e compósitos técnicos"),
    ("alkyl polyglucoside", "Alquilpoliglucósidos (APG)", "Tensioativo não-iónico bio-based e prontamente biodegradável"),
    ("rhamnolipid", "Ramnolípidos (Biossurfactantes)", "Biossurfactante glicolipídico biodegradável de origem microbiana"),
    ("sophorolipid", "Soforolípidos", "Biossurfactante bio-based com ação emulsionante e antimicrobiana"),
    ("cocamidopropyl betaine", "Cocamidopropil Betaína", "Tensioativo anfotérico suave compatível com formulações sem sulfatos"),
    ("xanthan gum", "Goma Xantana", "Modificador reológico natural substituto de espessantes acrílicos sintéticos"),
    ("guar gum", "Goma Guar / Guar Modificado", "Hidrocoloide espessante e condicionador biodegradável"),
    ("cyclodextrin", "Ciclodextrinas", "Oligossacarídeo cíclico para encapsulação de ativos e captura de odores/VOCs"),
    ("curcumin", "Curcumina / Pigmentos Polifenólicos", "Corante e agente bioativo natural de origem vegetal"),
    ("indigo", "Índigo / Corantes Naturais", "Corante têxtil natural alternativo a corantes azoicos"),
    ("pectin", "Pectina", "Polissacarídeo bio-based gelificante, espessante e encapsulante"),
    ("carrageenan", "Carragenina", "Hidrocoloide marinho para reologia, filmes e encapsulamento"),
    ("potassium sorbate", "Sorbato de Potássio / Ácidos Orgânicos", "Sistema conservante suave alternativo a isotiazolinonas"),
    ("sodium benzoate", "Benzoato de Sódio / Conservantes Orgânicos", "Conservante hidrossolúvel de baixa sensibilização"),
    ("sorbitan", "Ésteres de Sorbitano", "Emulsionante não-iónico derivado de sorbitol e ácidos gordos"),
    ("lecithin", "Lecitina Vegetal", "Emulsionante e dispersante fosfolipídico natural"),
    ("silicone", "Polissiloxanos / Elastómeros de Silicone", "Matriz ou modificador siloxano de elevada estabilidade térmica"),
    ("alumina", "Alumina (Al2O3)", "Cerâmico técnico refratário de elevada estabilidade térmica e mecânica"),
    ("zirconia", "Zircónia (ZrO2)", "Cerâmico refratário de alta tenacidade e resistência térmica"),
    ("silicon carbide", "Carboneto de Silício (SiC)", "Material cerâmico refratário de alta condutividade e resistência"),
    ("waterborne polyurethane", "Dispersão Aquosa de Bio-Poliuretano (WPU)", "Ligante aquoso flexível sem DMF nem isocianatos livres para têxteis e laminação"),
    ("bio-polyurethane", "Poliuretano Bio-Baseado (Bio-PU)", "Poliuretano de fontes renováveis para revestimentos e adesivos técnicos"),
    ("thermoplastic polyurethane", "Poliuretano Termoplástico (TPU)", "Adesivo/elastómero termoplástico reciclável para laminação têxtil e calçado"),
    ("polyurethane", "Poliuretano Aquoso / Termoplástico", "Matriz polimérica flexível para laminação e revestimento técnico"),
    ("polyamide", "Poliamida Termoplástica (co-PA)", "Adesivo hot-melt/termoplástico reciclável de elevada adesão têxtil"),
    ("polyphenols", "Polifenóis Bio-Baseados", "Agentes antioxidantes, quelantes e bio-adesivos extraídos de subprodutos"),
    ("oleic acid", "Ácido Oleico", "Modificador hidrofóbico e plastificante bio-baseado"),
    ("stearic acid", "Ácido Esteárico", "Agente hidrofóbico e lubrificante alifático natural"),
]

NEGATIVE_EVIDENCE_PATTERNS: List[Tuple[str, str]] = [
    ("poor water vapor barrier", "Perda de barreira ao vapor de água (WVTR) em humidade elevada"),
    ("moisture sensitivity", "Sensibilidade elevada à humidade relativa"),
    ("high moisture absorption", "Absorção excessiva de humidade com plastificação indesejada"),
    ("brittle", "Tendência para fragilização mecânica (baixo alongamento)"),
    ("brittleness", "Fragilidade mecânica reportada sem plastificante/compatibilizante"),
    ("phase separation", "Risco de separação de fases / imiscibilidade interfacial"),
    ("poor adhesion", "Adesão interfacial insuficiente ao substrato sem primário"),
    ("delamination", "Risco de delaminação sob esforço mecânico ou térmico"),
    ("high viscosity", "Aumento severo de viscosidade com impacto na processabilidade"),
    ("thermal degradation", "Degradação térmica parcial na janela de processamento"),
    ("yellowing", "Amarelecimento ótico após cura térmica ou exposição UV"),
    ("leaching", "Lixiviação ou migração de aditivos de baixa massa molar"),
    ("high cost", "Custo de matéria-prima / escalabilidade industrial desafiante"),
    ("cytotoxic", "Alertas de citotoxicidade dependentes da dosagem"),
]

# Léxico de processos e ensaios mecânicos estruturais detetáveis nos abstracts/full-text
MECHANICAL_LEXICON: List[Tuple[str, str]] = [
    ("tensile", "Ensaio de tração uniaxial (resistência e módulo elástico)"),
    ("elongation", "Avaliação de alongamento à rutura / ductilidade"),
    ("impact", "Resistência ao impacto mecânico (Izod / Dart Drop)"),
    ("tear", "Resistência ao rasgo (Elmendorf)"),
    ("flexural", "Ensaio de flexão e rigidez estrutural"),
    ("adhesion", "Teste de adesão interfacial / arrancamento (Peel / Cross-Hatch)"),
    ("delamination", "Ensaio de resistência à delaminação"),
    ("melt flow", "Índice de Fluidez (MFI)"),
    ("extrusion", "Processamento por extrusão em dupla-hélice (controlo de cisalhamento)"),
    ("orientation", "Orientação mecânica uniaxial/biaxial (MDO / BOPE)"),
    ("stretching", "Estiramento controlado para alinhamento cristalino"),
    ("hardness", "Dureza superficial / resistência ao risco (Scratch / Pencil Hardness)"),
    ("compression", "Ensaio de compressibilidade e recuperação elástica"),
    ("dma", "Análise Dinâmico-Mecânica (DMA: E', E'', tan δ)"),
    ("abrasion", "Resistência à abrasão e desgaste (Martindale / DIN)"),
    ("calender", "Calandragem termo-mecânica para densificação superficial"),
]

# Léxico de caracterização analítica, reológica, microbiológica e de superfície
ANALYTICAL_LEXICON: List[Tuple[str, str]] = [
    ("rheolog", "Caracterização reológica / viscosidade e tixotropia"),
    ("viscosity", "Controlo viscosimétrico e estabilidade de fluido"),
    ("biodegrad", "Biodegradabilidade pronta (OECD 301B)"),
    ("antimicrobial", "Eficácia antimicrobiana / teste de desafio (ISO 11930 / MIC)"),
    ("antibacterial", "Atividade antibacteriana e preservação sem biocidas restritos"),
    ("emulsion", "Estabilidade física de emulsão / potencial Zeta"),
    ("barrier", "Medição de taxas de permeação OTR / WVTR"),
    ("wvtr", "Taxa de Transmissão de Vapor de Água (WVTR)"),
    ("otr", "Taxa de Transmissão de Oxigénio (OTR)"),
    ("contact angle", "Ângulo de contacto superficial (hidrofobicidade / energia livre)"),
    ("corrosion", "Resistência eletroquímica à corrosão (EIS)"),
    ("ftir", "Espetroscopia FTIR para confirmação estrutural de ligações"),
    ("hplc", "Cromatografia líquida/gasosa (HPLC / GC-MS) e migração"),
    ("thermal stability", "Estabilidade térmica por TGA / DSC"),
    ("colorfastness", "Solidez da cor à lavagem e à luz (ISO 105)"),
    ("zeta potential", "Potencial Zeta e estabilidade coloidal"),
]


def _translate_to_english_keywords(text: str) -> str:
    low = text.lower()
    for pt_term, en_term in sorted(PT_TO_EN_TERMS.items(), key=lambda x: len(x[0]), reverse=True):
        if pt_term in low:
            low = low.replace(pt_term, f" {en_term} ")
    # Capturar palavras completas incluindo acentos antes de filtrar termos PT não traduzidos
    tokens = re.findall(r"[a-zA-ZÀ-ÿ0-9][a-zA-ZÀ-ÿ0-9\-]*", low)
    stop_pt = {
        "de", "da", "do", "das", "dos", "em", "no", "na", "nos", "nas", "ao", "aos", "ou", "um", "uma", "uns",
        "para", "com", "sem", "sob", "até", "por", "que", "como", "mais", "menos", "entre", "sobre", "através",
        "partir", "alvo", "manutenção", "desenvolvimento", "formulação", "substituição", "conversão", "redução",
        "soluções", "estabilidade", "eficácia", "propriedades", "aplicações", "matrizes", "diretiva",
        "regulamento", "europeu", "metas", "obrigatórias", "incorporação", "mínima", "grau", "total",
        "exigência", "normas", "europeias", "industrial", "indústria", "equivalente", "gases", "interna",
        "quente", "frio", "alta", "baixa", "novo", "novos", "livre", "livres", "isento", "isenta",
        "isentos", "isentas", "sistema", "sistemas",
        "aquoso", "aquosos", "aquosas", "estrutura", "estruturas", "precursor", "precursores",
        "projeto", "projetos", "sinal", "recrutamento", "produto", "segurança", "descolagem",
        "frasco", "frascos", "pote", "potes", "garrafa", "recipiente",
    }
    filtered: List[str] = []
    seen = set()
    for t in tokens:
        t_clean = t.strip("-")
        if len(t_clean) < 3 or t_clean in stop_pt or not t_clean.isascii():
            continue
        if t_clean not in seen:
            seen.add(t_clean)
            filtered.append(t_clean)

    # Se o dicionário PT->EN devolver poucos termos (substrato/desafio raro), expandir via melhor modelo leve
    if len(filtered) < 3 and GEMINI_API_KEY:
        cache_q = text.strip()[:240]
        cached_kw = get_cached("llm_query_expand", cache_q)
        if isinstance(cached_kw, str) and cached_kw.strip():
            return cached_kw.strip()
        exp_prompt = (
            "Extrai exatamente 4 a 6 palavras-chave científicas em Inglês (ASCII, separadas por espaço, "
            "sem pontuação nem explicação) para pesquisar artigos científicos sobre este problema industrial:\n"
            f"{cache_q}\n"
            'Responde em JSON: {"keywords": "..."}'
        )
        raw_kw, _ = call_best_lightweight_gemini(exp_prompt, temperature=0.0, json_mode=True, timeout=6, max_attempts=8)
        if raw_kw:
            try:
                kw_str = json.loads(raw_kw).get("keywords", "")
                extra_toks = [w.lower() for w in re.findall(r"[a-zA-Z0-9\-]{3,}", kw_str) if w.isascii()]
                for w in extra_toks:
                    if w not in seen and w not in stop_pt:
                        seen.add(w)
                        filtered.append(w)
                expanded = " ".join(filtered[:6])
                if expanded:
                    set_cached("llm_query_expand", cache_q, expanded)
                    return expanded
            except Exception:
                pass

    return " ".join(filtered[:6])


def _strip_generic_boilerplate(text: str, sector_key: str) -> str:
    """Remove boilerplate genérico de seed (ex.: 'substratos celulósicos') fora de Papel/Embalagem Alimentar."""
    if sector_key in ("sector_1_paper_board", "sector_8b_food_packaging"):
        return text
    cleaned = re.sub(
        r"revestimentos\s+barreira,\s*substratos\s+celulósicos\s+ou\s+matrizes\s+poliméricas\s+funcionais",
        "",
        text,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"substratos\s+celulósicos", "", cleaned, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", cleaned).strip()


def build_open_innovation_rag_context(
    lead_signals: Optional[List[Dict[str, Any]]],
) -> Optional[Dict[str, Any]]:
    """
    Inspeciona `lead_signals` à procura de sinais com `signal_type == "Desafio de Inovação Aberta Ativo"`.
    Quando presente, constrói o bloco estruturado de contexto científico e prompt para injeção no
    Just-in-Time RAG (`DESAFIO PÚBLICO DE INOVAÇÃO ABERTA ATIVO: ...`) e inclusão em `feasibility_reports`.
    """
    challenge = extract_open_innovation_challenge(lead_signals)
    if not challenge:
        return None
    title = challenge.get("title") or "Desafio de Inovação Aberta Ativo"
    source_name = challenge.get("source_name") or "Portal de Inovação Aberta"
    source_url = challenge.get("source_url") or ""
    excerpt = challenge.get("excerpt") or ""
    source_line = f"{source_name} ({source_url})" if source_url else source_name
    prompt_block = (
        "DESAFIO PÚBLICO DE INOVAÇÃO ABERTA ATIVO:\n"
        f"- Título do Desafio: {title}\n"
        f"- Portal / Fonte: {source_line}\n"
        f"- Texto Técnico do Chamamento: {excerpt or title}\n"
        "DIRETRIZ PRIORITÁRIA: A formulação candidata, o resumo executivo e a seleção de ensaios devem "
        "responder diretamente aos requisitos técnicos deste chamamento público de Inovação Aberta."
    )
    query_enrichment = f"{title} {excerpt[:240]}".strip()
    return {
        "active": True,
        "signal_type": OPEN_INNOVATION_SIGNAL_TYPE,
        "title": title,
        "source_name": source_name,
        "source_url": source_url,
        "excerpt": excerpt,
        "prompt_block": prompt_block,
        "query_enrichment": query_enrichment,
    }


def _build_domain_queries(
    substrate: str,
    challenge: str,
    directive: str,
    domain: str,
    regime: Optional[Dict[str, Any]] = None,
    open_innovation_context: Optional[Dict[str, Any]] = None,
) -> Dict[str, str]:
    """
    Constrói queries científicas ancoradas no setor/regime ativo (Matriz 8 Setores) e no desafio
    concreto, bloqueando contaminação cruzada de literatura (ex.: paper food packaging em têxteis).
    Quando existe um Desafio Público de Inovação Aberta Ativo, injeta o título e texto técnico na query.
    """
    sector_key = (regime or {}).get("sector_key", "")
    clean_substrate = _strip_generic_boilerplate(substrate, sector_key)
    oi_enrichment = str((open_innovation_context or {}).get("query_enrichment") or "").strip()
    combined_challenge = f"{challenge} {oi_enrichment}".strip() if oi_enrichment else challenge
    clean_challenge = _strip_generic_boilerplate(combined_challenge, sector_key)
    en_base = _translate_to_english_keywords(f"{clean_substrate} {clean_challenge}".strip() or combined_challenge)
    low_all = f"{clean_substrate} {clean_challenge} {directive}".lower()

    base_tokens = en_base.split()[:5]
    # Para Setor 2 (Têxteis), garantir que 'textile' entra sempre nas queries e 'cellulose'/'paper' não entram
    if sector_key == "sector_2_textiles":
        base_tokens = [t for t in base_tokens if t not in ("cellulose", "paper", "paperboard", "food")]
        if "textile" not in base_tokens and "fabric" not in base_tokens:
            base_tokens.insert(0, "textile")
        base_tokens = base_tokens[:5]

    short_tokens = base_tokens[:4]
    short_en = " ".join(short_tokens).strip()

    reg_qualifier = ""
    if any(k in low_all for k in ["pfas-free", "sem flúor", "isentas de flúor", "fluorine-free"]):
        reg_qualifier = "fluorine-free PFAS-free"
    elif any(k in low_all for k in ["bpa-ni", "bisfenol", "bpa-free"]):
        reg_qualifier = "BPA-free"
    elif any(k in low_all for k in ["microplástico", "microplastic"]):
        reg_qualifier = "biodegradable microplastic-free"
    elif any(k in low_all for k in ["sem isocianat", "isocyanate-free", "nipu", "poliuretano", "espumas de pu"]):
        reg_qualifier = "isocyanate-free waterborne"

    sector_fallback = {
        "sector_1_paper_board": "cellulose paper hydrophobic grease barrier coating",
        "sector_2_textiles": "textile lamination waterborne polyurethane isocyanate-free adhesive",
        "sector_3_plastics_packaging": "rPET polyolefin extrusion compatibilizer chain extender",
        "sector_4_footwear_rubber": "footwear rubber outsole amorphous silica waterborne adhesive",
        "sector_5_coatings_resins_adhesives": "waterborne bio-based resin low VOC preservative coating",
        "sector_6_cosmetics_detergents": "cosmetic detergent rheology biosurfactant biodegradable microplastic-free",
        "sector_7_cork_forest": "cork composite non-isocyanate polyurethane bio-binder",
        "sector_8a_agrofood_ingredients": "agrofood byproduct extraction polyphenols pectin enzymatic",
        "sector_8b_food_packaging": "food contact packaging barrier migration 1935/2004",
        "sector_9_automotive_polymers": "automotive polymer PP PA PU recycled compatibilizer VDA 278",
    }
    domain_fallback = {
        "rpet_polyolefin": "rPET polyolefin compatibilizer chain extender",
        "cellulose_paper": "cellulose paper hydrophobic grease barrier coating",
        "flexible_film_mdo": "monomaterial polyethylene MDO barrier film",
        "metal_can_coating": "BPA-free polyester metal can internal coating",
        "glass_coating": "glass bottle sol-gel protective coating",
        "cork_composites": "cork composite bio-adhesive polyurethane",
        "resins_paints": "waterborne bio-based resin antimicrobial coating",
        "footwear_rubber": "footwear elastomer rubber sole silica bio-adhesive",
        "functional_textiles": "textile lamination waterborne polyurethane PFAS-free",
        "cosmetics_detergents": "cosmetic detergent rheology biosurfactant natural",
        "automotive_polymers": "automotive polymer PP PA PU recycled compatibilizer",
    }

    proc_rules = (regime or {}).get("process_rules") or {}
    if sector_key == "sector_3_plastics_packaging" and proc_rules.get("process_mode") == "post_extrusion_coating":
        default_anchor = "post-extrusion barrier coating polyethylene film"
    elif sector_key == "sector_5_coatings_resins_adhesives" and proc_rules.get("curing_mode") == "ambient_cure":
        default_anchor = "waterborne wood architectural paint ambient cure low VOC"
    else:
        default_anchor = sector_fallback.get(sector_key) or domain_fallback.get(domain, f"{short_en} polymer chemistry".strip())

    if sector_key == "sector_2_textiles":
        # Garantir foco explícito em bio-PU aquoso / adesivos termoplásticos / DWR PFAS-free
        anchor = short_en if len(short_tokens) >= 3 else default_anchor
        if "polyurethane" not in anchor and "adhesive" not in anchor and "dwr" not in anchor:
            anchor = f"{anchor} polyurethane adhesive".strip()
    elif sector_key == "sector_6_cosmetics_detergents":
        cos_base = [t for t in base_tokens if t not in ("plastic", "bottle")]
        if "preservatives" in en_base or "preservative" in en_base or "paraben" in en_base:
            anchor = "cosmetic emulsion natural preservative"
        else:
            anchor = " ".join(cos_base[:4]) if len(cos_base) >= 3 else default_anchor
    else:
        anchor = short_en if len(short_tokens) >= 2 else default_anchor

    chem_q = f"{anchor} {reg_qualifier}".strip() if reg_qualifier and reg_qualifier.split()[0].lower() not in anchor.lower() else f"{anchor} formulation".strip()
    combined_q = f"{' '.join(base_tokens[:3]) or anchor} bio-based".strip()

    regime_id = (regime or {}).get("id", "structural_mechanical")
    if sector_key == "sector_2_textiles":
        val_q = "textile lamination peel strength abrasion Martindale polyurethane"
        val_tag = "mechanics"
    elif regime_id == "chemical_analytical_bio":
        val_q = f"{' '.join(short_tokens[:3]) or anchor} rheology viscosity biodegradability".strip()
        val_tag = "analytical_bio"
    elif regime_id == "surface_barrier":
        val_q = f"{' '.join(short_tokens[:3]) or anchor} WVTR contact angle adhesion".strip()
        val_tag = "surface_barrier"
    else:
        val_q = f"{' '.join(short_tokens[:3]) or anchor} tensile mechanical properties extrusion".strip()
        val_tag = "mechanics"

    chem_q = re.sub(r"\s+", " ", chem_q).strip()
    val_q = re.sub(r"\s+", " ", val_q).strip()
    combined_q = re.sub(r"\s+", " ", combined_q).strip()

    out_queries: Dict[str, Any] = {
        "chemistry": chem_q,
        "validation": val_q,
        "validation_tag": val_tag,
        "combined": combined_q,
        "anchor": " ".join(short_tokens[:3]) or anchor,
        "sector_fallback": default_anchor,
        "en_tokens": f"{en_base} {chem_q} {val_q}".strip(),
    }
    if open_innovation_context and open_innovation_context.get("active"):
        oi_en = _translate_to_english_keywords(str(open_innovation_context.get("query_enrichment") or ""))
        if oi_en:
            oi_extra_toks = [t for t in oi_en.split() if t not in out_queries["chemistry"].lower()][:2]
            if oi_extra_toks:
                out_queries["chemistry"] = f"{out_queries['chemistry']} {' '.join(oi_extra_toks)}".strip()
                out_queries["combined"] = f"{out_queries['combined']} {' '.join(oi_extra_toks)}".strip()
            out_queries["en_tokens"] = f"{out_queries['en_tokens']} {oi_en}".strip()
        out_queries["open_innovation_injected"] = True
        out_queries["open_innovation_title"] = str(open_innovation_context.get("title") or "")
    return out_queries


def _paper_full_text(paper: Dict[str, Any]) -> str:
    """Agrega título, abstract, excerto full-text (Europe PMC OA) e conceitos indexados."""
    concepts = " ".join(paper.get("concepts") or [])
    return f"{paper.get('title', '')} {paper.get('abstract', '')} {paper.get('full_text_excerpt', '')} {concepts}".strip()


def _filter_papers_by_sector(
    papers: List[Dict[str, Any]],
    regime: Optional[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """
    Bloqueia literatura contaminada fora do setor ativo (ex.: 'paper food packaging',
    'food wrapping paper', 'TAPPI T559', 'Cobb60' em Têxteis/Calçado/Plásticos/Tintas/Cosmética).
    """
    if not regime:
        return papers
    sector_key = str(regime.get("sector_key", ""))
    blocked_terms = [t.lower() for t in (regime.get("blocked_literature_terms") or []) if t]
    extra_paper_blocks = []
    if sector_key not in ("sector_1_paper_board", "sector_8b_food_packaging", "generic", ""):
        extra_paper_blocks = [
            "paper food packaging",
            "food packaging paper",
            "greaseproof paper",
            "food wrapping paper",
            "paperboard packaging",
            "kraft paper coating",
            "tappi t559",
            "cobb60",
        ]
    all_blocks = list(dict.fromkeys(blocked_terms + extra_paper_blocks))
    off_domain_cues = (
        "pedagogia", "ensino superior", "educação infantil", "sociologia", "psicologia",
        "direito constitucional", "jurisprudência", "literatura comparada", "história da arte",
        "social media marketing", "political science", "student perception", "classroom",
        "patient", "patients", "clinical", "neonatal", "bullying", "cancer", "tumor",
        "surgery", "surgical", "hospital", "corruption", "medical society", "pediatric", "psychiatric",
        "epidemiolog", "teologia", "theology", "remote center of motion", "anatomia", "anatomy",
        "cinema", "gvexec", "pucrio.ateo",
    )
    sci_cues = (
        "polymer", "polímer", "chemical", "químic", "coating", "resin", "resina",
        "adhesive", "adesivo", "extract", "extrato", "surfactant", "tensioativo", "cellulose",
        "celulose", "rubber", "borracha", "textile", "têxtil", "cork", "cortiça", "composite",
        "compósito", "viscosity", "tensile", "barrier", "barreira", "biodegrad", "formulation",
        "polypropylene", "polyamide", "polyurethane", "rpet", "hdpe", "ldpe", "plastic", "plástic",
        "packaging", "embalagem", "glass", "vidro", "ceramic", "tinplate",
        "leather", "couro", "tannin", "tanino", "paint", "tinta", "varnish", "verniz", "wax", "cera",
        "starch", "amido", "chitosan", "quitosano", "lignin", "lignina", "silica", "sílica",
        "emulsion", "emulsão", "pigment", "polyphenol", "polifenol", "pectin", "pectina",
        "protein", "proteína", "antimicrobial", "preservative", "conservante", "rheolog", "reolog",
        "wvtr", "otr", "elastomer", "elastómero", "compatibiliz", "extrusion", "extrusão",
        "cosmetic", "cosmétic", "detergent", "detergente", "agrofood", "byproduct", "subproduto",
    )

    kept: List[Dict[str, Any]] = []
    for p in papers:
        txt = _paper_full_text(p).lower()
        doi_low = str(p.get("doi") or "").lower()
        if all_blocks and any(bt in txt for bt in all_blocks):
            continue
        has_sci = any(sc in txt for sc in sci_cues)
        if any(od in txt for od in off_domain_cues) and not has_sci:
            continue
        if doi_low.startswith(("arxiv:math/", "arxiv:hep-", "arxiv:astro-ph/", "arxiv:quant-ph/", "arxiv:cs.")) and not has_sci:
            continue
        if sector_key and sector_key != "generic" and not has_sci:
            continue
        kept.append(p)
    return kept


def _filter_chemicals_by_sector(
    chem_hits: Dict[str, List[Dict[str, Any]]],
    regime: Optional[Dict[str, Any]],
) -> Dict[str, List[Dict[str, Any]]]:
    """Filtra compostos inadequados ao setor ativo ou fragmentos/stopwords proibidos."""
    clean_hits = {k: v for k, v in chem_hits.items() if not is_banned_chemical_name(k)}
    if not regime:
        return clean_hits
    sector_key = str(regime.get("sector_key", ""))
    if sector_key == "sector_2_textiles":
        paper_only_chems = {"beeswax", "candelilla wax", "kaolin", "shellac", "zein"}
        return {k: v for k, v in clean_hits.items() if k.lower() not in paper_only_chems}
    if sector_key == "sector_6_cosmetics_detergents":
        ban_siloxanes = {"polydimethylsiloxane", "silicone"}
        return {k: v for k, v in clean_hits.items() if k.lower() not in ban_siloxanes}
    return clean_hits


def _load_lead_context(lead_id: Optional[int]) -> Dict[str, Any]:
    """Carrega cae, sector, company_name e lead_signals da BD para hard routing e decomposição multi-dor."""
    if lead_id is None:
        return {}
    try:
        conn = get_db_connection()
        c = conn.cursor()
        row = c.execute(
            "SELECT * FROM leads WHERE id = ?",
            (int(lead_id),),
        ).fetchone()
        sigs = c.execute(
            "SELECT signal_type, source_name, title, excerpt, source_url FROM lead_signals WHERE lead_id = ? ORDER BY id DESC",
            (int(lead_id),),
        ).fetchall()
        conn.close()
        res = dict(row) if row else {}
        res["lead_signals"] = [dict(s) for s in sigs]
        return res
    except Exception:
        return {}


def _compute_relevance(paper: Dict[str, Any], problem_tokens: List[str]) -> float:
    text = _paper_full_text(paper).lower()
    if not text:
        return 0.0
    hits = 0
    for tok in problem_tokens:
        if len(tok) >= 3 and tok in text:
            hits += 1
    base = hits / max(len(problem_tokens), 1)
    if paper.get("abstract"):
        base += 0.14
    if paper.get("full_text_excerpt"):
        base += 0.10
    if paper.get("domain_tag") in ("mechanics", "surface_barrier", "analytical_bio"):
        lex = MECHANICAL_LEXICON if paper.get("domain_tag") == "mechanics" else ANALYTICAL_LEXICON
        sig_hits = sum(1 for kw, _ in lex if kw in text)
        if sig_hits >= 2:
            base += 0.12
    return round(min(base, 1.0), 3)


def _discover_open_chemicals(papers: List[Dict[str, Any]], substrate: str, existing_keys: set) -> List[str]:
    """
    Descoberta química aberta: extrai moléculas e biopolímeros recorrentes fora do léxico estático
    (através de conceitos OpenAlex e padrões IUPAC/poliméricos em títulos, abstracts e full-text).
    """
    stop_concepts = {
        "chemistry", "chemical engineering", "materials science", "polymer", "polymer chemistry",
        "composite material", "coating", "packaging", "adhesion", "tensile strength", "viscosity",
        "rheology", "nanoparticle", "biodegradability", "surface", "water", "film", "paper",
        "plastic", "plastics", "glass", "textile", "cosmetics", "detergent", "rubber", "cork",
        "polyethylene", "polypropylene", "polyethylene terephthalate", "cellulose",
        "ultimate tensile strength", "amino acid", "fatty acid",
    }
    sub_low = substrate.lower()
    counts: Dict[str, int] = {}

    chem_suffix_pat = re.compile(
        r"\b([a-z][a-z\-]{2,22}\s+(?:acid|acrylate|methacrylate|siloxane|silane|carbonate|lactone|succinate|furanoate|cellulose|glucoside|glycol|wax|oil|ester|gum))\b"
    )

    for p in papers:
        seen_in_paper = set()
        for c in p.get("concepts") or []:
            clow = c.strip().lower()
            if (
                len(clow) >= 4
                and clow not in stop_concepts
                and clow not in existing_keys
                and clow not in sub_low
                and not is_banned_chemical_name(clow)
                and any(w in clow for w in ("acid", "poly", "ester", "wax", "oil", "oxide", "cellulose", "chito", "lignin", "sil", "glyc", "amine", "amide", "resin", "starch", "alginate", "tannin"))
            ):
                seen_in_paper.add(clow)

        txt = _paper_full_text(p).lower()
        for m in chem_suffix_pat.finditer(txt):
            cand = m.group(1).strip()
            if (
                len(cand) >= 6
                and cand not in stop_concepts
                and cand not in existing_keys
                and cand not in sub_low
                and not is_banned_chemical_name(cand)
            ):
                seen_in_paper.add(cand)

        for tok in seen_in_paper:
            counts[tok] = counts.get(tok, 0) + 1

    emerging = [k for k, cnt in sorted(counts.items(), key=lambda x: x[1], reverse=True) if cnt >= 2]
    return emerging[:5]


def _extract_quantitative_metrics(papers: List[Dict[str, Any]]) -> List[str]:
    """Extrai métricas experimentais reais (% dosagem, WVTR, OTR, MPa, °C, ângulo de contacto) dos artigos."""
    metric_pat = re.compile(
        r"(\b\d+(?:\.\d+)?(?:\s*[–-]\s*\d+(?:\.\d+)?)?\s*(?:wt\s*%|%\s*w/w|g/m2|g/m²|MPa|GPa|mPa·s|cP|°C|nm|μm)\b|"
        r"(?:WVTR|OTR|contact angle|elongation at break)\s*(?:of|was|were|reached|decreased to|around|<|>)?\s*\d+(?:\.\d+)?\s*(?:%|°|g/m2|g/m²|cc/m2|MPa)?)",
        flags=re.IGNORECASE,
    )
    findings: List[str] = []
    seen = set()
    for p in papers[:8]:
        txt = f"{p.get('abstract', '')} {p.get('full_text_excerpt', '')}"
        for m in metric_pat.finditer(txt):
            snippet = txt[max(0, m.start() - 32):min(len(txt), m.end() + 36)].strip()
            snippet = re.sub(r"\s+", " ", snippet)
            val_key = m.group(0).lower()
            if val_key not in seen and len(snippet) > 12:
                seen.add(val_key)
                findings.append(f"'{snippet}' (DOI: {p.get('doi')})")
            if len(findings) >= 6:
                return findings
    return findings


def _extract_literature_limitations(papers: List[Dict[str, Any]]) -> List[str]:
    """Deteta riscos e limitações negativas reportadas explicitamente nos abstracts e texto completo."""
    detected: List[str] = []
    counts: Dict[str, int] = {}
    for p in papers:
        txt = _paper_full_text(p).lower()
        for kw, label in NEGATIVE_EVIDENCE_PATTERNS:
            if kw in txt:
                counts[label] = counts.get(label, 0) + 1
    for label, cnt in sorted(counts.items(), key=lambda x: x[1], reverse=True):
        if cnt >= 1:
            detected.append(f"{label} (reportado em {cnt} estudo(s))")
    return detected[:4]


def _estimate_literature_trl(papers: List[Dict[str, Any]]) -> Tuple[float, str]:
    """Estima TRL real a partir de sinais experimentais nos artigos (evita TRL estático)."""
    if not papers:
        return 42.0, "TRL 1-2 (Exploratório)"
    pilot_cues = ("pilot", "industrial", "commercial", "twin-screw", "roll-to-roll", "extrusion line", "scale-up", "blown film", "coating line", "iso ", "astm ")
    bench_cues = ("laboratory", "film casting", "bench", "synthesis", "characterization", "specimen", "tensile", "wvtr", "contact angle", "ftir")
    sim_cues = ("molecular dynamics", "dft", "simulation", "theoretical", "computational", "in silico")

    pilot_hits = 0
    bench_hits = 0
    sim_hits = 0
    for p in papers:
        txt = _paper_full_text(p).lower()
        if any(k in txt for k in pilot_cues):
            pilot_hits += 1
        if any(k in txt for k in bench_cues):
            bench_hits += 1
        if any(k in txt for k in sim_cues):
            sim_hits += 1

    has_ft = sum(1 for p in papers if p.get("full_text_excerpt"))
    if pilot_hits >= 2:
        score = min(88.0, 74.0 + pilot_hits * 2.5 + has_ft * 1.5)
        return round(score, 1), "TRL 5-6 (Validação Piloto/Industrial na Literatura)"
    if bench_hits >= 2:
        score = min(76.0, 58.0 + bench_hits * 2.5 + has_ft * 2.0)
        return round(score, 1), "TRL 3-4 (Comprovação Laboratorial em Bancada)"
    if sim_hits > bench_hits:
        return 46.0, "TRL 1-2 (Predominância Teórica / Simulação)"
    return 56.0, "TRL 2-3 (Prova de Conceito Inicial)"


def _extract_chemicals_and_validation_signals(
    papers: List[Dict[str, Any]],
    regime_id: str,
    open_chemicals: Optional[List[str]] = None,
) -> Tuple[Dict[str, List[Dict[str, Any]]], Dict[str, List[Dict[str, Any]]]]:
    chem_hits: Dict[str, List[Dict[str, Any]]] = {}
    val_hits: Dict[str, List[Dict[str, Any]]] = {}

    if regime_id == "chemical_analytical_bio":
        active_lex = ANALYTICAL_LEXICON
    elif regime_id == "surface_barrier":
        active_lex = ANALYTICAL_LEXICON + [
            x for x in MECHANICAL_LEXICON if x[0] in ("tear", "adhesion", "abrasion", "calender")
        ]
    else:
        active_lex = MECHANICAL_LEXICON + [
            x for x in ANALYTICAL_LEXICON if x[0] in ("rheolog", "barrier", "wvtr", "otr", "corrosion")
        ]

    all_chem_keys = [
        k for k in ([k for k, _, _ in CHEMICAL_LEXICON] + [k for k in (open_chemicals or []) if k not in {c[0] for c in CHEMICAL_LEXICON}])
        if not is_banned_chemical_name(k)
    ]

    for p in papers:
        text = _paper_full_text(p).lower()
        for chem_key in all_chem_keys:
            if chem_key in text:
                chem_hits.setdefault(chem_key, []).append(p)
        for val_key, _ in active_lex:
            if val_key in text:
                val_hits.setdefault(val_key, []).append(p)

    return chem_hits, val_hits


def _build_candidate_scientific_rationale(
    substrate: str,
    challenge: str,
    directive: str,
    domain: str,
    regime: Dict[str, Any],
    agents: List[str],
    chem_desc_map: Dict[str, Tuple[str, str]],
    supporting_papers: List[Dict[str, Any]],
    pubchem_verified: List[Dict[str, Any]],
    thermal_ok: bool,
    thermal_warnings: List[str],
    selected_tests: List[Dict[str, str]],
    detected_val_signals: List[str],
) -> Dict[str, str]:
    """Gera explicação científica explícita do PORQUÊ da mistura química e do PORQUÊ dos ensaios recomendados."""
    profile = SUBSTRATE_PROFILES.get(domain)
    proc_rules = regime.get("process_rules") or {}
    proc_range = regime.get("processing_temp_c") or (profile.get("processing_temp_c") if profile else None)
    if regime.get("sector_key") == "sector_5_coatings_resins_adhesives" and proc_rules.get("curing_mode") == "ambient_cure":
        proc_range = (15.0, 45.0)
    elif regime.get("sector_key") == "sector_3_plastics_packaging" and proc_rules.get("process_mode") == "post_extrusion_coating":
        proc_range = (80.0, 140.0)

    role_parts = []
    for a in agents[:4]:
        pt_name, role = chem_desc_map.get(a, (a, "agente funcional identificado na literatura"))
        role_parts.append(f"{pt_name} ({role[0].lower() + role[1:]})")
    roles_txt = "; ".join(role_parts)

    if proc_range:
        thermal_txt = (
            f"Todos os componentes respeitam a janela térmica de processamento ({proc_range[0]:.0f}–{proc_range[1]:.0f} °C)."
            if thermal_ok and not thermal_warnings
            else f"Janela térmica do processo ({proc_range[0]:.0f}–{proc_range[1]:.0f} °C) monitorizada: {thermal_warnings[0]}"
            if thermal_warnings
            else f"Avaliar compatibilidade com a janela térmica de {proc_range[0]:.0f}–{proc_range[1]:.0f} °C."
        )
    else:
        thermal_txt = "Compatibilidade térmica enquadrada nos limites experimentais da matriz analisada."

    sector_label = regime.get("sector_name") or substrate
    why_mixture = (
        f"Porquê esta mistura ({sector_label}): Para responder a '{challenge[:130]}' sob a diretiva {directive}, "
        f"esta combinação atua por complementaridade funcional — {roles_txt}. "
        f"A sinergia é sustentada por {len(supporting_papers)} publicações indexadas ({len(pubchem_verified)} moléculas validadas no PubChem) "
        f"e passou sem substituições lamentáveis pelos filtros REACH/PPWR/ESPR. {thermal_txt}"
    )

    test_summary = "; ".join(f"{t['standard']} ({t['name']})" for t in selected_tests[:4])
    signals_txt = f" Os abstracts recuperados reforçam esta exigência ({', '.join(detected_val_signals[:2])})." if detected_val_signals else ""

    if regime.get("requires_mechanics") or regime["id"] == "structural_mechanical":
        why_tests = (
            f"Porquê estes ensaios mecânicos e setoriais: Alterar a formulação química em '{sector_label}' pode induzir fragilização, "
            f"perda de adesão interfacial (peel/delaminação) ou degradação ao desgaste em serviço. "
            f"Os ensaios obrigatórios recomendados ({test_summary}) medem objetivamente se a formulação cumpre os limites mecânicos e funcionais do setor.{signals_txt}"
        )
    elif regime["id"] == "surface_barrier":
        mech_clause = (
            "Incluem-se ainda verificações de integridade após vinco/lavagem por haver solicitação superficial."
            if regime.get("requires_mechanics")
            else "O foco recai na ancoragem interfacial, bloqueio de permeação e conformidade específica da matriz."
        )
        why_tests = (
            f"Porquê estes ensaios de superfície/barreira: O desempenho deste sistema depende da ancoragem interfacial e bloqueio de permeação "
            f"em '{sector_label}', validados diretamente por {test_summary}. {mech_clause}{signals_txt}"
        )
    else:
        why_tests = (
            f"Porquê estes ensaios analíticos/reológicos: Tratando-se de uma formulação química/fluida ou extrato em '{sector_label}', "
            f"ensaios mecânicos de tração em massa não se aplicam; em alternativa, {test_summary} comprovam reologia, "
            f"estabilidade coloidal/acelerada, preservação ou biodegradabilidade conforme {directive}.{signals_txt}"
        )

    return {
        "why_this_mixture": why_mixture,
        "why_these_tests": why_tests,
    }


def _select_relevant_tests(
    domain: str,
    regime: Dict[str, Any],
    substrate: str,
    challenge: str,
    val_hits: Dict[str, List[Dict[str, Any]]],
) -> List[Dict[str, str]]:
    """Seleciona os ensaios obrigatórios da matriz setorial ativa (ASTM/ISO/VDA/SATRA/OECD)."""
    profile = SUBSTRATE_PROFILES.get(domain)
    regime_id = regime["id"]
    mandatory_tests = regime.get("mandatory_tests") or []

    # Sub-modos específicos com perfil próprio dentro dos Setores 3 e 5
    if domain in ("metal_can_coating", "glass_coating", "flexible_film_mdo") and profile:
        return [dict(t) for t in profile["mechanical_tests"]][:4]

    # Se o regime trouxe a matriz dos 8 setores, priorizar as normas obrigatórias do setor!
    if mandatory_tests:
        tests = [dict(t) for t in mandatory_tests]
        low = f"{substrate} {challenge}".lower()
        if regime_id == "chemical_analytical_bio" and any(k in low for k in ["corante", "tingimento", "dye", "cor"]):
            tests.insert(0, {
                "standard": "ISO 105-C06 / B02",
                "name": "Solidez da Cor à Lavagem e à Luz",
                "purpose": "Validar fixação química do corante natural sem perda de tonalidade ou desbotamento.",
            })
        return tests[:5]

    if regime_id == "chemical_analytical_bio":
        if profile and profile.get("validation_regime") == "chemical_analytical_bio":
            base_tests = list(profile["mechanical_tests"])
        else:
            base_tests = list(ANALYTICAL_BIO_FALLBACK_TESTS)
        low = f"{substrate} {challenge}".lower()
        if any(k in low for k in ["corante", "tingimento", "dye", "cor"]):
            base_tests.insert(0, {
                "standard": "ISO 105-C06 / B02",
                "name": "Solidez da Cor à Lavagem e à Luz",
                "purpose": "Validar fixação química do corante natural sem perda de tonalidade ou desbotamento.",
            })
        if not any(k in low for k in ["película", "filme", "abrasão", "dureza"]):
            base_tests = [t for t in base_tests if "Abrasão" not in t["name"] and "Dureza" not in t["name"]]
        return base_tests[:4]

    if regime_id == "surface_barrier":
        base_tests = list(profile["mechanical_tests"]) if profile else list(SURFACE_BARRIER_FALLBACK_TESTS)
        if not regime.get("requires_mechanics", False):
            filtered = [
                t for t in base_tests
                if not any(w in t["name"].lower() for w in ["tração", "impacto"])
            ]
            if len(filtered) >= 2:
                return filtered[:4]
        return base_tests[:4]

    if profile:
        return list(profile["mechanical_tests"])[:4]
    return [
        {"standard": "ASTM D638 / ISO 527", "name": "Ensaio de Tração Uniaxial", "purpose": "Avaliação de resistência mecânica, módulo e alongamento do material formulado."},
        {"standard": "DMA / TGA / DSC", "name": "Caracterização Termomecânica e Viscoelástica", "purpose": "Confirmar janela térmica de processamento e estabilidade estrutural."},
        {"standard": "ASTM D3359 / D256", "name": "Adesão Interfacial ou Impacto Estrutural", "purpose": "Validar integridade mecânica sob solicitação de serviço."},
    ]


def _evaluate_ghs_and_polarity(
    agents: List[str],
    domain: str,
    pubchem_map: Dict[str, Dict[str, Any]],
    problem_context: str,
    regime: Optional[Dict[str, Any]] = None,
    echa_screening: Optional[Dict[str, Any]] = None,
    efsa_screening: Optional[Dict[str, Any]] = None,
) -> Tuple[List[str], List[str], float, float]:
    """
    Avalia perigosidade real (GHS PubChem PUG-View), filtro regulatório ativo ECHA/EFSA
    (PFAS, D4/D5/D6, CMR H360/H361, ftalatos, BPA, microplásticos Entrada 78), regras setoriais
    (ex.: isenção de sílica amorfa SiO2 no Setor 4) e afinidade XLogP.
    Devolve: (severe_cmr_reasons, safety_warnings, reg_deduction, polarity_bonus).
    """
    low_ctx = problem_context.lower()
    is_sensitive_app = any(
        k in low_ctx for k in ("alimentar", "food", "cosmétic", "cosmetic", "pele", "skin", "infantil", "detergente", "ppwr", "reach")
    )
    hydrophilic_domain = domain in ("cellulose_paper", "cosmetics_detergents", "resins_paints", "functional_textiles")
    hydrophobic_domain = domain in ("rpet_polyolefin", "flexible_film_mdo", "footwear_rubber", "cork_composites")

    cmr_blocks: List[str] = []
    warnings: List[str] = []
    reg_deduction = 0.0
    xlogps: List[float] = []

    exempted_set: set = set()
    if regime:
        compliance = evaluate_sector_chemical_compliance(
            agents=agents,
            sector_regime=regime,
            pubchem_map=pubchem_map,
            process_context=problem_context,
            echa_screening=echa_screening,
            efsa_screening=efsa_screening,
        )
        exempted_set = {a.lower() for a in compliance.get("exempted_cmr_agents", [])}
        cmr_blocks.extend(compliance.get("blocked_reasons", []))
        warnings.extend(compliance.get("warnings", []))
    else:
        active_reg = evaluate_active_regulatory_filter(
            agents=agents,
            problem_context=problem_context,
            pubchem_map=pubchem_map,
            echa_screening=echa_screening,
            efsa_screening=efsa_screening,
        )
        cmr_blocks.extend(active_reg.get("blocked_reasons", []))
        warnings.extend(active_reg.get("warnings", []))

    for ag in agents:
        if ag.lower() in exempted_set:
            continue
        pc = pubchem_map.get(ag)
        if not pc or not pc.get("found"):
            continue
        ghs = pc.get("ghs") or {}
        h_codes = ghs.get("h_codes") or []
        if ghs.get("severe_cmr") and is_sensitive_app:
            msg = f"Agente '{ag}' sinalizado no PubChem GHS com frases CMR críticas ({', '.join(h_codes[:4])})."
            if msg not in cmr_blocks:
                cmr_blocks.append(msg)
        elif ghs.get("severe_cmr"):
            reg_deduction += 16.0
            warnings.append(f"Alerta GHS CMR para '{ag}' ({', '.join(h_codes[:3])}): exige encapsulamento/controlo rigoroso de migração.")
        elif ghs.get("high_tox_env"):
            reg_deduction += 7.5 if is_sensitive_app else 4.0
            warnings.append(f"Atenção GHS ({ghs.get('signal', 'Warning')}) em '{ag}': frases {', '.join(h_codes[:4])}.")
        elif ghs.get("signal") == "Danger":
            reg_deduction += 4.5
            warnings.append(f"Manuseamento industrial com sinal GHS 'Danger' para '{ag}'.")

        xlogp = pc.get("xlogp")
        if isinstance(xlogp, (int, float)):
            xlogps.append(float(xlogp))

    polarity_bonus = 0.0
    if xlogps:
        avg_logp = sum(xlogps) / len(xlogps)
        if hydrophilic_domain:
            polarity_bonus = 6.0 if -2.5 <= avg_logp <= 3.5 else 1.5
        elif hydrophobic_domain:
            polarity_bonus = 6.5 if avg_logp >= 0.0 else -1.5
        else:
            polarity_bonus = 4.0

    return cmr_blocks, warnings, min(reg_deduction, 34.0), polarity_bonus


def _build_cooccurrence_clusters(
    ranked_chems: List[Tuple[str, List[Dict[str, Any]]]],
    verified_papers: List[Dict[str, Any]],
) -> List[Tuple[List[str], List[Dict[str, Any]], bool]]:
    """
    Constrói até 3 clusters químicos concorrentes ancorados em CO-OCORRÊNCIA REAL nos mesmos artigos
    (evitando misturar à força compostos que nunca coexistiram em ensaios experimentais).
    Devolve lista de (agents, supporting_papers, true_cooccurrence).
    """
    if not ranked_chems:
        return []

    top_keys = [k for k, plist in ranked_chems if len(plist) >= 1][:12]
    paper_chems: Dict[str, List[str]] = {}
    for p in verified_papers:
        doi = p.get("doi") or p.get("title", "")
        txt = _paper_full_text(p).lower()
        present = [ck for ck in top_keys if ck in txt]
        if len(present) >= 2:
            paper_chems[doi] = present

    # Pontuar pares que co-ocorrem realmente no mesmo estudo
    pair_papers: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    paper_by_key = {(p.get("doi") or p.get("title", "")): p for p in verified_papers}
    for pkey, chems in paper_chems.items():
        pobj = paper_by_key[pkey]
        for i in range(len(chems)):
            for j in range(i + 1, len(chems)):
                pair = tuple(sorted((chems[i], chems[j])))
                pair_papers.setdefault(pair, []).append(pobj)

    clusters: List[Tuple[List[str], List[Dict[str, Any]], bool]] = []
    used_sets: List[set] = []

    # 1) Clusters verdadeiramente co-ocorrentes (ordenados por nº de estudos partilhados + relevância média)
    sorted_pairs = sorted(
        pair_papers.items(),
        key=lambda kv: (len(kv[1]), sum(x.get("relevance", 0) for x in kv[1])),
        reverse=True,
    )
    for (a, b), shared_list in sorted_pairs:
        # Expandir até 3-4 agentes se um 3.º composto também co-ocorrer com a maioria dos artigos do par
        group = [a, b]
        for cand_k in top_keys:
            if cand_k in group:
                continue
            overlap = sum(1 for sp in shared_list if cand_k in _paper_full_text(sp).lower())
            if overlap >= 1 and len(group) < 4:
                group.append(cand_k)

        gset = set(group)
        if any(len(gset & us) / max(len(gset | us), 1) >= 0.5 for us in used_sets):
            continue

        lit_map: Dict[str, Dict[str, Any]] = {}
        chem_lookup = dict(ranked_chems)
        for ck in group:
            for p in chem_lookup.get(ck, []):
                lit_map[p["doi"]] = p
        lit_papers = sorted(lit_map.values(), key=lambda x: (x.get("relevance", 0), x.get("citations", 0)), reverse=True)
        if len(lit_papers) >= 2:
            clusters.append((group, lit_papers, True))
            used_sets.append(gset)
        if len(clusters) >= 2:
            break

    # 2) Fallback caso nenhum par co-ocorra diretamente: 1 cluster simples sem fingir co-ocorrência perfeita
    if not clusters:
        primary = [k for k, _ in ranked_chems[:3]]
        lit_map = {}
        chem_lookup = dict(ranked_chems)
        for ck in primary:
            for p in chem_lookup.get(ck, []):
                lit_map[p["doi"]] = p
        lit_papers = sorted(lit_map.values(), key=lambda x: (x.get("relevance", 0), x.get("citations", 0)), reverse=True)
        if len(lit_papers) >= 2:
            clusters.append((primary, lit_papers, False))

    return clusters


def _score_candidate_metrics(
    agents: List[str],
    supporting_papers: List[Dict[str, Any]],
    domain: str,
    regime: Dict[str, Any],
    pubchem_map: Dict[str, Dict[str, Any]],
    thermal_ok: bool,
    thermal_warnings: List[str],
    ghs_reg_deduction: float,
    polarity_bonus: float,
    quant_metrics: List[str],
    limitations: List[str],
    true_cooccurrence: bool,
    rtc_lab_trl_str: Optional[str] = None,
    kw_hits: int = 0,
) -> Tuple[float, Dict[str, float]]:
    """
    Fórmula unificada, calibrada e discriminante de probabilidade de solução (sem inflação artificial para 95%).
    Penaliza ausência de co-ocorrência, alertas GHS, limitações experimentais e falta de métricas quantitativas.
    """
    profile = SUBSTRATE_PROFILES.get(domain)
    weights = regime["weights"]
    active_lex = MECHANICAL_LEXICON if regime["id"] == "structural_mechanical" else ANALYTICAL_LEXICON

    val_papers = [
        p for p in supporting_papers
        if p.get("domain_tag") in ("mechanics", "surface_barrier", "analytical_bio")
        or any(m in _paper_full_text(p).lower() for m, _ in active_lex)
    ]
    peer_count = sum(1 for p in supporting_papers if p.get("peer_reviewed", True))
    pre_count = len(supporting_papers) - peer_count
    eff = peer_count + 0.4 * pre_count
    unique_src = len({p["source"].split(" (")[0] for p in supporting_papers})
    avg_rel = sum(p.get("relevance", 0.25) for p in supporting_papers) / max(len(supporting_papers), 1)
    avg_cites = sum(min(p.get("citations", 0), 120) for p in supporting_papers) / max(len(supporting_papers), 1)
    recent_papers = sum(1 for p in supporting_papers if (p.get("year") or 0) >= 2021)
    ft_papers = sum(1 for p in supporting_papers if p.get("full_text_excerpt"))

    # Penalização por evidência negativa reportada nos estudos + falta de co-ocorrência direta
    lim_penalty = min(14.0, len(limitations) * 3.5)
    cooc_bonus = 7.0 if true_cooccurrence else -10.0

    s_lit = (
        22.0
        + min(30.0, eff * 5.5)
        + min(14.0, unique_src * 4.5)
        + avg_rel * 16.0
        + min(8.0, avg_cites * 0.08)
        + min(6.0, recent_papers * 2.0)
        + min(5.0, ft_papers * 2.5)
        + cooc_bonus
        - lim_penalty
    )
    s_lit = max(20.0, min(94.0, s_lit))

    pubchem_verified = [pubchem_map[a] for a in agents if a in pubchem_map and pubchem_map[a]]
    agent_lit_matches = sum(
        1 for ag in agents if any(ag in _paper_full_text(p).lower() for p in supporting_papers)
    )
    quant_bonus = min(7.0, len(quant_metrics) * 2.0)

    s_quim = (
        38.0
        + min(20.0, len(pubchem_verified) * 5.5)
        + min(12.0, agent_lit_matches * 3.5)
        + polarity_bonus
        + quant_bonus
        + (10.0 if thermal_ok else -26.0)
        - (4.5 * len(thermal_warnings) if thermal_ok else 0.0)
        - (lim_penalty * 0.4)
    )
    s_quim = max(15.0, min(94.0, s_quim))

    val_ratio = len(val_papers) / max(len(supporting_papers), 1)
    s_val = (
        34.0
        + min(28.0, len(val_papers) * 5.8)
        + val_ratio * 14.0
        + quant_bonus
        + (9.0 if profile else 3.0)
        - (3.0 * len(limitations))
    )
    s_val = max(20.0, min(93.0, s_val))

    # Regulação dinâmica com base em alertas reais GHS + diretiva
    s_reg = max(35.0, min(93.0, 91.0 - ghs_reg_deduction + (1.5 if len(pubchem_verified) >= 2 and ghs_reg_deduction == 0 else 0.0)))

    trl_lit_score, _ = _estimate_literature_trl(supporting_papers)
    if rtc_lab_trl_str:
        rtc_base = 80.0 if any(t in rtc_lab_trl_str for t in ["5", "6"]) else 68.0
        s_trl = round(0.55 * trl_lit_score + 0.45 * rtc_base + min(3.0, kw_hits * 1.0), 1)
    else:
        s_trl = trl_lit_score
    s_trl = max(30.0, min(90.0, s_trl))

    prob = round(
        weights["lit"] * s_lit
        + weights["chem"] * s_quim
        + weights["val"] * s_val
        + weights["reg"] * s_reg
        + weights["trl"] * s_trl,
        1,
    )
    breakdown = {
        "literature_consensus": round(s_lit, 1),
        "chemical_thermodynamic_fit": round(s_quim, 1),
        "mechanical_process_viability": round(s_val, 1),
        "regulatory_safety_clearance": round(s_reg, 1),
        "trl_lab_readiness": round(s_trl, 1),
    }
    return prob, breakdown


def _build_candidates(
    domain: str,
    regime: Dict[str, Any],
    substrate: str,
    challenge: str,
    directive: str,
    target_trl: str,
    verified_papers: List[Dict[str, Any]],
    chem_hits: Dict[str, List[Dict[str, Any]]],
    val_hits: Dict[str, List[Dict[str, Any]]],
    pubchem_map: Dict[str, Dict[str, Any]],
    problem_context: str,
    quant_metrics: Optional[List[str]] = None,
    echa_screening: Optional[Dict[str, Any]] = None,
    efsa_screening: Optional[Dict[str, Any]] = None,
    nist_thermochemistry: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Constrói combinações candidatas concorrentes com base em co-ocorrência experimental real,
    GHS/polaridade PubChem, filtro regulatório ativo ECHA/EFSA, termoquímica NIST,
    limitações extraídas dos artigos e RTCs da Science 351.
    """
    candidates: List[Dict[str, Any]] = []
    rejected: List[Dict[str, Any]] = []
    selected_tests = _select_relevant_tests(domain, regime, substrate, challenge, val_hits)
    echa_results = (echa_screening or {}).get("results") or {}
    efsa_results = (efsa_screening or {}).get("results") or {}
    nist_map = nist_thermochemistry or {}

    chem_desc_map = {k: (pt_name, role) for k, pt_name, role in CHEMICAL_LEXICON}
    sig_desc_map = {k: desc for k, desc in (MECHANICAL_LEXICON + ANALYTICAL_LEXICON)}

    detected_val_signals = [
        f"{sig_desc_map[k]} ({len(plist)} artigos)"
        for k, plist in sorted(val_hits.items(), key=lambda x: len(x[1]), reverse=True)[:4]
        if k in sig_desc_map
    ]

    # 1) Rotas descobertas por CO-OCORRÊNCIA REAL na literatura científica
    ranked_chems = sorted(chem_hits.items(), key=lambda kv: len(kv[1]), reverse=True)
    cooc_clusters = _build_cooccurrence_clusters(ranked_chems, verified_papers)

    for idx_c, (top_chems, lit_papers, true_cooc) in enumerate(cooc_clusters):
        comp_names = [chem_desc_map[c][0] if c in chem_desc_map else c.title() for c in top_chems]
        cooc_txt = "em co-ocorrência direta" if true_cooc else "em estudos paralelos complementares"
        cand_summary = (
            f"Rota baseada em sinergia de {', '.join(comp_names)} identificada {cooc_txt} em {len(lit_papers)} publicações "
            f"científicas indexadas para {substrate} ({challenge[:95]}...)."
        )

        reg_violations = check_regulatory_conflicts(
            " ".join(top_chems) + " " + " ".join(comp_names) + " " + cand_summary,
            problem_context,
        )
        cmr_blocks, ghs_warnings, ghs_ded, pol_bonus = _evaluate_ghs_and_polarity(
            top_chems,
            domain,
            pubchem_map,
            problem_context,
            regime=regime,
            echa_screening=echa_screening,
            efsa_screening=efsa_screening,
        )
        if reg_violations or cmr_blocks:
            rejected.append({
                "candidate_title": f"Rota Extraída da Literatura: {', '.join(comp_names[:3])}",
                "reason": "Bloqueio Regulatório Ativo (ECHA/EFSA / GHS CMR): " + "; ".join(reg_violations + cmr_blocks),
            })
            continue

        thermal_ok, thermal_warnings = check_thermal_compatibility(
            top_chems, domain, process_context=problem_context
        )
        pubchem_verified = [pubchem_map[a] for a in top_chems if a in pubchem_map and pubchem_map[a]]
        cluster_quant = _extract_quantitative_metrics(lit_papers) or (quant_metrics or [])[:3]
        cluster_lims = _extract_literature_limitations(lit_papers)

        prob, breakdown = _score_candidate_metrics(
            agents=top_chems,
            supporting_papers=lit_papers,
            domain=domain,
            regime=regime,
            pubchem_map=pubchem_map,
            thermal_ok=thermal_ok,
            thermal_warnings=thermal_warnings,
            ghs_reg_deduction=ghs_ded,
            polarity_bonus=pol_bonus,
            quant_metrics=cluster_quant,
            limitations=cluster_lims,
            true_cooccurrence=true_cooc,
        )

        if regime.get("requires_mechanics"):
            rationale = (
                f"O regime setorial ({regime.get('sector_name', domain)}) exige controlo de processo "
                f"e ensaios mecânicos/funcionais normalizados obrigatórios ({', '.join(t['standard'] for t in selected_tests[:3])})."
            )
        else:
            rationale = (
                "A evidência experimental recuperada exige validar estabilidade reológica, eficácia funcional "
                "e caracterização analítica/barreira normalizada adequada ao setor."
            )
        sci_rationale = _build_candidate_scientific_rationale(
            substrate=substrate,
            challenge=challenge,
            directive=directive,
            domain=domain,
            regime=regime,
            agents=top_chems,
            chem_desc_map=chem_desc_map,
            supporting_papers=lit_papers,
            pubchem_verified=pubchem_verified,
            thermal_ok=thermal_ok,
            thermal_warnings=thermal_warnings + ghs_warnings + cluster_lims,
            selected_tests=selected_tests,
            detected_val_signals=detected_val_signals,
        )

        risks = thermal_warnings + ghs_warnings + cluster_lims
        if not true_cooc:
            risks.append("Atenção experimental: compostos não testados juntos no mesmo artigo — validar compatibilidade de fase em bancada.")
        if not risks:
            risks = ["Rota extraída da literatura: validar dosagem exata (wt%) e escala piloto antes da produção."]

        agent_names_map = {a: (chem_desc_map[a][0] if a in chem_desc_map else a.title()) for a in top_chems}
        cost_eval = evaluate_candidate_cost(
            agents=top_chems,
            agent_display_names=agent_names_map,
            domain=domain,
            regime=regime,
            selected_tests=selected_tests,
            cae=regime.get("cae", ""),
            sector=regime.get("sector_name", ""),
            substrate=substrate,
            challenge=challenge,
        )

        candidates.append({
            "id": f"LIT-SYNTH-0{idx_c + 1}",
            "title": f"Formulação {'Co-Ocorrente' if true_cooc else 'Exploratória'}: {' + '.join(comp_names[:3])}",
            "origin": "Descoberta Profunda Multi-Fonte (OpenAlex / S2 Graph / EPMC Full-Text)",
            "solution_probability": prob,
            "validation_regime": {k: v for k, v in regime.items() if k != "process_rules"},
            "scientific_rationale": sci_rationale,
            "score_breakdown": breakdown,
            "cost_evaluation": cost_eval,
            "chemical_formulation": {
                "summary": cand_summary,
                "active_compounds": [
                    {
                        "name": chem_desc_map[a][0] if a in chem_desc_map else a.title(),
                        "scientific_key": a,
                        "role": chem_desc_map[a][1] if a in chem_desc_map else "Composto emergente identificado na literatura/conceitos OpenAlex",
                        "pubchem": pubchem_map.get(a),
                        "nist_thermochemistry": nist_map.get(a),
                        "regulatory_screening": {
                            "echa_status": (echa_results.get(a) or {}).get("status", "PASS"),
                            "efsa_status": (efsa_results.get(a) or {}).get("status", "PASS"),
                        },
                    }
                    for a in top_chems
                ],
            },
            "mechanical_synergy": {
                "process_rationale": rationale,
                "literature_mechanical_signals": detected_val_signals,
                "recommended_astm_iso_tests": selected_tests,
            },
            "quantitative_evidence": cluster_quant[:4],
            "risks_and_constraints": risks[:5],
            "supporting_references": [
                {
                    "title": p["title"],
                    "doi": p["doi"],
                    "url": p["url"],
                    "year": p["year"],
                    "venue": p["venue"],
                    "source": p["source"],
                    "citations": p["citations"],
                    "peer_reviewed": p["peer_reviewed"],
                    "doi_verified": p["doi_verified"],
                    "domain_tag": p["domain_tag"],
                }
                for p in lit_papers[:5]
            ],
        })

    # 2) Avaliar RTCs da Science 351 com a MESMA régua rigorosa e isolamento estrito de setor
    ctx_sub_chal = f"{substrate} {challenge}".lower()
    active_sector_key = regime.get("sector_key", "")
    for rtc in SCIENCE351_RTCS:
        kw_hits = sum(1 for kw in rtc["trigger_keywords"] if kw in ctx_sub_chal)
        domain_match = domain in rtc["domains"]
        # Se o setor já está resolvido na matriz de 8 setores, nunca permitir RTC de outro setor via keywords soltas
        if not (domain_match or (active_sector_key in ("", "generic") and kw_hits >= 3)):
            continue
        supporting = [
            p for p in verified_papers
            if p.get("relevance", 0) >= 0.25 and (
                any(ag in _paper_full_text(p).lower() for ag in rtc["chemical_agents"])
                or p.get("relevance", 0) >= 0.35
            )
        ]
        if len(supporting) < 2:
            continue

        agents = rtc["chemical_agents"]
        reg_violations = check_regulatory_conflicts(
            f"{rtc['title']} {rtc['formulation_summary']} {' '.join(agents)}",
            problem_context,
        )
        cmr_blocks, ghs_warnings, ghs_ded, pol_bonus = _evaluate_ghs_and_polarity(
            agents,
            domain,
            pubchem_map,
            problem_context,
            regime=regime,
            echa_screening=echa_screening,
            efsa_screening=efsa_screening,
        )
        if reg_violations or cmr_blocks:
            rejected.append({
                "candidate_title": rtc["title"],
                "reason": "Bloqueio Regulatório Ativo (ECHA/EFSA / GHS CMR): " + "; ".join(reg_violations + cmr_blocks),
            })
            continue

        # Evitar redundância se já existe candidato quase idêntico (>65% Jaccard)
        ag_set = set(agents)
        if any(
            len(ag_set & {x["scientific_key"] for x in c["chemical_formulation"]["active_compounds"]})
            / max(len(ag_set | {x["scientific_key"] for x in c["chemical_formulation"]["active_compounds"]}), 1)
            >= 0.65
            for c in candidates
        ):
            continue

        thermal_ok, thermal_warnings = check_thermal_compatibility(
            agents, domain, process_context=problem_context
        )
        pubchem_verified = [pubchem_map[a] for a in agents if a in pubchem_map and pubchem_map[a]]
        rtc_quant = _extract_quantitative_metrics(supporting) or (quant_metrics or [])[:3]
        rtc_lims = _extract_literature_limitations(supporting)

        prob, breakdown = _score_candidate_metrics(
            agents=agents,
            supporting_papers=supporting,
            domain=domain,
            regime=regime,
            pubchem_map=pubchem_map,
            thermal_ok=thermal_ok,
            thermal_warnings=thermal_warnings,
            ghs_reg_deduction=ghs_ded,
            polarity_bonus=pol_bonus,
            quant_metrics=rtc_quant,
            limitations=rtc_lims,
            true_cooccurrence=True,
            rtc_lab_trl_str=rtc["trl_lab"],
            kw_hits=kw_hits,
        )

        sci_rationale_rtc = _build_candidate_scientific_rationale(
            substrate=substrate,
            challenge=challenge,
            directive=directive,
            domain=domain,
            regime=regime,
            agents=agents,
            chem_desc_map=chem_desc_map,
            supporting_papers=supporting,
            pubchem_verified=pubchem_verified,
            thermal_ok=thermal_ok,
            thermal_warnings=thermal_warnings + ghs_warnings + rtc_lims,
            selected_tests=selected_tests,
            detected_val_signals=detected_val_signals,
        )

        rtc_risks = thermal_warnings + ghs_warnings + rtc_lims
        if not rtc_risks:
            rtc_risks = ["Validar escala piloto e janela operacional em linha industrial do cliente."]

        rtc_names_map = {a: (chem_desc_map[a][0] if a in chem_desc_map else a.title()) for a in agents}
        cost_eval_rtc = evaluate_candidate_cost(
            agents=agents,
            agent_display_names=rtc_names_map,
            domain=domain,
            regime=regime,
            selected_tests=selected_tests,
            cae=regime.get("cae", ""),
            sector=regime.get("sector_name", ""),
            substrate=substrate,
            challenge=challenge,
        )

        candidates.append({
            "id": rtc["rtc_id"],
            "title": rtc["title"],
            "origin": "Literatura Multi-Fonte + Rota Laboratorial Science 351",
            "solution_probability": prob,
            "validation_regime": {k: v for k, v in regime.items() if k != "process_rules"},
            "scientific_rationale": sci_rationale_rtc,
            "score_breakdown": breakdown,
            "cost_evaluation": cost_eval_rtc,
            "chemical_formulation": {
                "summary": rtc["formulation_summary"],
                "active_compounds": [
                    {
                        "name": chem_desc_map[a][0] if a in chem_desc_map else a.title(),
                        "scientific_key": a,
                        "role": chem_desc_map[a][1] if a in chem_desc_map else "Agente funcional identificado na literatura",
                        "pubchem": pubchem_map.get(a),
                        "nist_thermochemistry": nist_map.get(a),
                        "regulatory_screening": {
                            "echa_status": (echa_results.get(a) or {}).get("status", "PASS"),
                            "efsa_status": (efsa_results.get(a) or {}).get("status", "PASS"),
                        },
                    }
                    for a in agents
                ],
            },
            "mechanical_synergy": {
                "process_rationale": rtc["mechanical_synergy"],
                "literature_mechanical_signals": detected_val_signals,
                "recommended_astm_iso_tests": selected_tests,
            },
            "quantitative_evidence": rtc_quant[:4],
            "risks_and_constraints": rtc_risks[:5],
            "supporting_references": [
                {
                    "title": p["title"],
                    "doi": p["doi"],
                    "url": p["url"],
                    "year": p["year"],
                    "venue": p["venue"],
                    "source": p["source"],
                    "citations": p["citations"],
                    "peer_reviewed": p["peer_reviewed"],
                    "doi_verified": p["doi_verified"],
                    "domain_tag": p["domain_tag"],
                }
                for p in supporting[:5]
            ],
        })

    candidates.sort(key=lambda x: x["solution_probability"], reverse=True)
    top_candidates = candidates[:3]
    enrich_candidates_with_lower_cost_search(
        top_candidates,
        domain=domain,
        regime=regime,
        directive=directive,
    )
    return top_candidates, rejected


def _build_gemini_synthesis_prompt(
    substrate: str,
    challenge: str,
    directive: str,
    cand_pack: List[Dict[str, Any]],
    evidence_pack: List[Dict[str, Any]],
    quant_metrics: Optional[List[str]] = None,
    regime: Optional[Dict[str, Any]] = None,
    open_innovation_context: Optional[Dict[str, Any]] = None,
) -> str:
    sector_key = (regime or {}).get("sector_key", "")
    sector_name = (regime or {}).get("sector_name", "Domínio Industrial Geral")
    cost_unit = (regime or {}).get("cost_unit", "€/kg")
    req_mech = bool((regime or {}).get("requires_mechanics", True))
    sector_rules = (
        f"5. CONTEXTO SETORIAL OBRIGATÓRIO: Setor={sector_name} ({sector_key}); Unidade de Custo={cost_unit}; "
        f"Exige Ensaios Mecânicos={'SIM (PROIBIDO escrever dispensa mecânica ou Sem ensaios mecânicos estruturais)' if req_mech else 'NÃO (foco analítico/estabilidade/OECD)'}.\n"
    )
    if sector_key not in ("sector_1_paper_board", "sector_8b_food_packaging", ""):
        sector_rules += "6. PROIBIDO mencionar 'paper food packaging', 'TAPPI T559', 'Cobb60' ou '€/m² de papel'.\n"
    if sector_key == "sector_5_coatings_resins_adhesives" and any(w in f"{substrate} {challenge}".lower() for w in ("madeira", "wood", "ambiente", "ambient", "arquitet")):
        sector_rules += "7. Substrato madeira/cura ambiente: PROIBIDO recomendar cura térmica em estufa a 190 °C.\n"
    if sector_key == "sector_6_cosmetics_detergents":
        sector_rules += "7. Cosmética/Detergentes: PROIBIDO recomendar ciclossiloxanos D4/D5/D6 ou microplásticos acrílicos.\n"

    oi_prompt_section = ""
    if open_innovation_context and open_innovation_context.get("prompt_block"):
        oi_prompt_section = f"\n{open_innovation_context['prompt_block']}\n\n"

    return (
        "És o Diretor Científico (PhD em Química de Polímeros e Engenharia de Materiais) da Science 351.\n"
        "REGRAS ANTI-ALUCINAÇÃO INVIOLÁVEIS:\n"
        "1. Responde APENAS em JSON válido.\n"
        "2. NÃO inventes nenhum DOI, concentração, composto químico, preço ou artigo fora dos dados fornecidos abaixo.\n"
        "3. Compara objetivamente os candidatos concorrentes em termos de trade-off (desempenho vs. risco GHS/regulatório vs. patamar de custo/ensaios vs. TRL) e justifica PORQUE a melhor rota compensa (ou quando uma alternativa de menor custo é preferível).\n"
        "4. Se a evidência fornecida claramente NÃO resolver o problema físico/químico ou tiver bloqueio severo, define 'confirm_viable': false.\n"
        "8. REGRAS PARA 'discovery_questions' (Requisitos de Processo & Caderno de Encargos a recolher com o cliente): "
        "gera exatamente 4 perguntas curtas e práticas sobre (1) condições reais das linhas de produção atuais do cliente "
        "(temperaturas máximas, equipamentos de extrusão/injeção/revestimento disponíveis), (2) especificações técnicas mínimas "
        "exigidas pelo produto ou cliente final (MFI alvo, resistência mecânica, barreira, selagem térmica), "
        "(3) restrições regulatórias ou de homologação específicas (contacto alimentar, compostabilidade, normas setoriais, % mínima de PCR) "
        "e (4) volume anual estimado ou janela temporal de entrada em produção industrial. "
        "PROIBIDO perguntar ao cliente a solução química, proporções em wt%, escolha de aditivos/compatibilizantes ou parâmetros ótimos de formulação/processo "
        "(descobrir a formulação ótima é o serviço de I&D da Science 351).\n"
        f"{LLM_PATENT_FTO_POLICY_BLOCK}"
        f"{sector_rules}\n"
        f"Problema industrial:\n- Substrato: {substrate}\n- Desafio: {challenge}\n- Diretiva: {directive}\n"
        f"{oi_prompt_section}"
        f"Métricas experimentais detetadas na literatura:\n{json.dumps(quant_metrics or [], ensure_ascii=False)}\n\n"
        f"Candidatos pré-validados e perfis PubChem/GHS:\n{json.dumps(cand_pack, ensure_ascii=False)}\n\n"
        f"Evidência científica verificada (abstracts + excerto Open Access full-text):\n{json.dumps(evidence_pack, ensure_ascii=False)}\n\n"
        "Devolve JSON exato com as chaves:\n"
        '{"confirm_viable": true/false, '
        '"executive_summary": "Síntese comparativa explicando a melhor rota vs. alternativas e trade-offs, citando DOIs permitidos.", '
        '"candidate_notes": [{"id": "...", "chemical_rationale": "...", "mechanical_rationale": "...", '
        '"why_this_mixture": "Explicação científica profunda do mecanismo da mistura e compatibilidade química/GHS.", '
        '"why_these_tests": "Explicação do porquê dos ensaios recomendados e normas ASTM/ISO/VDA/SATRA/OECD do setor."}], '
        '"discovery_questions": ["q1_linha_producao", "q2_especificacoes_minimas", "q3_homologacao_regulacao", "q4_volume_janela"]}'
    )


def _refine_with_gemini_grounded(
    substrate: str,
    challenge: str,
    directive: str,
    candidates: List[Dict[str, Any]],
    verified_papers: List[Dict[str, Any]],
    quant_metrics: Optional[List[str]] = None,
    regime: Optional[Dict[str, Any]] = None,
    open_innovation_context: Optional[Dict[str, Any]] = None,
) -> Tuple[Optional[Dict[str, Any]], str]:
    """
    Opção B (Híbrida Estritamente Fundamentada — Deep Comparative Reasoning):
    Usa Gemini API APENAS sobre os textos (abstract + excerto full-text OA), DOIs, métricas
    experimentais extraídas e perfis PubChem/GHS já recuperados e verificados.
    """
    if not GEMINI_API_KEY or not candidates:
        return None, "deterministic_grounded"

    allowed_dois = {p["doi"].strip().lower() for p in verified_papers if p.get("doi")}
    evidence_pack = [
        {
            "doi": p["doi"],
            "title": p["title"],
            "year": p["year"],
            "citations": p.get("citations", 0),
            "source": p["source"],
            "abstract": p["abstract"][:900],
            "full_text_excerpt": (p.get("full_text_excerpt") or "")[:900],
        }
        for p in verified_papers[:10]
    ]
    cand_pack = [
        {
            "id": c["id"],
            "title": c["title"],
            "probability": c["solution_probability"],
            "score_breakdown": c["score_breakdown"],
            "chemicals": [
                {
                    "name": x["name"],
                    "xlogp": (x.get("pubchem") or {}).get("xlogp"),
                    "ghs_signal": ((x.get("pubchem") or {}).get("ghs") or {}).get("signal"),
                    "ghs_codes": (((x.get("pubchem") or {}).get("ghs") or {}).get("h_codes") or [])[:4],
                }
                for x in c["chemical_formulation"]["active_compounds"]
            ],
            "tests": [t["standard"] for t in c["mechanical_synergy"]["recommended_astm_iso_tests"]],
            "cost_tier_1_5": (c.get("cost_evaluation") or {}).get("overall_cost_tier"),
            "cost_label": (c.get("cost_evaluation") or {}).get("overall_cost_label"),
            "unit_cost": ((c.get("cost_evaluation") or {}).get("unit_cost") or {}).get("display_text"),
            "testing_cost_eur": ((c.get("cost_evaluation") or {}).get("testing_cost") or {}).get("total_campaign_range_eur"),
            "risks": c.get("risks_and_constraints", [])[:3],
        }
        for c in candidates
    ]

    prompt = _build_gemini_synthesis_prompt(
        substrate=substrate,
        challenge=challenge,
        directive=directive,
        cand_pack=cand_pack,
        evidence_pack=evidence_pack,
        quant_metrics=quant_metrics,
        regime=regime,
        open_innovation_context=open_innovation_context,
    )

    raw_text, used_model = call_best_lightweight_gemini(
        prompt=prompt,
        temperature=0.1,
        json_mode=True,
        timeout=22,
        max_attempts=10,
    )
    if not raw_text or not used_model:
        return None, "deterministic_grounded_fallback"

    try:
        parsed = json.loads(raw_text)
        # Auditoria pós-LLM: rejeitar qualquer DOI inventado no texto gerado (limpar pontuação final)
        mentioned_dois = re.findall(r"10\.\d{4,9}/[-._;()/:A-Za-z0-9]+", raw_text)
        for raw_doi in mentioned_dois:
            clean_d = raw_doi.rstrip(").,;:\"'").lower()
            if clean_d not in allowed_dois:
                return None, "deterministic_grounded_llm_rejected_unverified_doi"

        return parsed, f"hybrid_gemini_grounded ({used_model})"
    except Exception:
        return None, "deterministic_grounded_fallback"


def _filter_clean_pain_signals(lead_signals: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Garante que apenas sinais técnicos limpos alimentam 'Fonte da Dor' (exclui autopromoção, rodapés, redes sociais e hipóteses Seed)."""
    from lead_discovery.problem_detector import (
        is_achievement_or_self_promo_signal,
        is_boilerplate_or_non_technical_signal,
        is_noisy_market_signal,
    )

    clean: List[Dict[str, Any]] = []
    for sig in lead_signals:
        st = str(sig.get("signal_type") or "").strip()
        sn = str(sig.get("source_name") or "").strip()
        t = str(sig.get("title") or "").strip()
        ex = str(sig.get("excerpt") or "").strip()
        u = str(sig.get("source_url") or "").strip()
        if st == OPEN_INNOVATION_SIGNAL_TYPE:
            clean.append(sig)
            continue
        if st == "Conta-Alvo Seed PT" or t.lower().startswith("atividade industrial (tier"):
            continue
        if is_noisy_market_signal(st, t, ex, source_url=u, source_name=sn)[0]:
            continue
        if is_boilerplate_or_non_technical_signal(st, sn, t, ex, source_url=u)[0]:
            continue
        if is_achievement_or_self_promo_signal(st, sn, t, ex)[0]:
            continue
        clean.append(sig)
    return clean


def _match_pain_signals(
    lead_signals: List[Dict[str, Any]],
    keywords: Tuple[str, ...],
) -> List[Dict[str, Any]]:
    matched: List[Dict[str, Any]] = []
    for sig in _filter_clean_pain_signals(lead_signals):
        blob = " ".join(
            str(sig.get(k) or "") for k in ("signal_type", "source_name", "title", "excerpt")
        ).lower()
        if any(kw in blob for kw in keywords):
            matched.append(sig)
    return matched


def _format_signal_sources(signals: List[Dict[str, Any]], default_src: str) -> str:
    clean_sigs = _filter_clean_pain_signals(signals)
    if not clean_sigs:
        return default_src
    labels: List[str] = []
    for sig in clean_sigs[:3]:
        src = (sig.get("source_name") or "").strip()
        title = (sig.get("title") or "").strip()
        if src and title:
            short_title = title if len(title) <= 48 else title[:45].rstrip() + "..."
            labels.append(f"{src}: {short_title}")
        elif title or src:
            labels.append(title or src)
    return " | ".join(dict.fromkeys(labels)) if labels else default_src


_INVALID_FORMULATION_QUESTION_PATTERNS = (
    "wt%",
    "% em peso",
    "proporção exata",
    "proporcao exata",
    "dosagem ótima",
    "dosagem otima",
    "dosagem exata",
    "concentração ótima",
    "concentracao otima",
    "parâmetros ótimos",
    "parametros otimos",
    "parâmetro ótimo",
    "compatibilizante reativo",
    "qual o compatibilizante",
    "qual o aditivo",
    "qual a formulação",
    "qual a formulacao",
    "formulação ótima",
    "formulacao otima",
    "razão molar",
    "razao molar",
    "velocidade ótima de",
    "temperatura ótima de extrusão",
    "temperatura otima de extrusao",
    "teor ótimo",
    "teor otimo",
    "mecanismo de reticulação",
    "grau de enxertia",
    "catalisador ideal",
)


def is_invalid_formulation_question(question: str) -> bool:
    """Deteta perguntas científicas de formulação/parâmetros ótimos que nunca devem ser feitas ao cliente."""
    low = (question or "").strip().lower()
    if not low:
        return True
    return any(pat in low for pat in _INVALID_FORMULATION_QUESTION_PATTERNS)


def build_client_spec_questions(
    substrate: str,
    directive: str,
    regime: Optional[Dict[str, Any]] = None,
    first_test_std: str = "",
) -> List[str]:
    """
    Gera exatamente 4 perguntas curtas e práticas de Caderno de Encargos & Restrições Industriais
    a recolher com o cliente (nunca perguntando formulações químicas ou parâmetros ótimos de I&D):
      1) Condições reais das linhas de produção atuais;
      2) Especificações técnicas mínimas exigidas pelo produto/cliente final;
      3) Restrições regulatórias ou de homologação específicas;
      4) Volume anual estimado e janela temporal de entrada em produção.
    """
    reg = regime or {}
    sector_key = str(reg.get("sector_key") or "")
    dir_clean = (directive or "PPWR / REACH").strip()
    sub_low = (substrate or "").lower()

    if sector_key in ("sector_1_paper_board", "sector_8b_food_packaging"):
        q1 = "Quais os equipamentos de revestimento/laminação disponíveis em fábrica (ex.: lâmina, rolo, cortina) e a temperatura máxima de secagem da linha atual?"
        q2 = f"Quais as especificações mínimas exigidas pelo cliente final em barreira a gorduras/humidade (OTR/WVTR), selagem térmica ou repolpabilidade{f' ({first_test_std})' if first_test_std else ''}?"
        q3 = f"Que certificações ou homologações são obrigatórias para o produto (ex.: contacto alimentar Reg. UE 1935/2004, isenção de PFAS, conformidade {dir_clean})?"
    elif sector_key == "sector_2_textiles":
        q1 = "Que equipamentos de revestimento, laminação ou acabamento têxtil operam na linha atual e qual o limite máximo de temperatura de cura/secagem?"
        q2 = f"Quais os requisitos mínimos exigidos pelo cliente final (ex.: resistência ao descolamento/abrasão, lavabilidade, hidrofobicidade{f' — {first_test_std}' if first_test_std else ''})?"
        q3 = f"Existem restrições específicas de homologação (ex.: OEKO-TEX, ausência total de PFAS/DMF/isocianatos, normas OEM automóvel ou {dir_clean})?"
    elif sector_key == "sector_4_footwear_rubber":
        q1 = "Quais os processos e temperaturas máximas das prensas de moldação/injeção ou linhas de colagem atualmente instaladas em fábrica?"
        q2 = f"Quais os valores mínimos exigidos em desempenho mecânico (ex.: resistência à abrasão, flexão, rasgamento ou descolamento{f' — {first_test_std}' if first_test_std else ''})?"
        q3 = f"Que requisitos regulatórios ou de marca são obrigatórios (ex.: teor mínimo de material reciclado/bio-based, limites REACH/SVHC ou {dir_clean})?"
    elif sector_key == "sector_5_coatings_resins_adhesives":
        q1 = "Quais as condições reais de aplicação e cura na linha do cliente (ex.: temperatura ambiente vs. estufa, tempo máximo de secagem, viscosidade de aplicação)?"
        q2 = f"Quais as especificações mínimas de desempenho exigidas ao produto final (ex.: aderência, resistência química/abrasão, brilho ou estabilidade em prateleira{f' — {first_test_std}' if first_test_std else ''})?"
        q3 = f"Que limites de homologação ou rotulagem são mandatórios (ex.: tetos de COV, ausência de biocidas/isocianatos/BPA, conformidade {dir_clean})?"
    elif sector_key == "sector_6_cosmetics_detergents":
        q1 = "Quais as capacidades de agitação, emulsificação e limites de temperatura/pH das linhas de fabrico e enchimento atuais?"
        q2 = f"Quais os requisitos mínimos de textura, viscosidade, estabilidade acelerada e eficácia conservante exigidos pelo produto final{f' ({first_test_std})' if first_test_std else ''}?"
        q3 = f"Que restrições regulatórias ou selos são obrigatórios no mercado-alvo (ex.: zero microplásticos REACH Entrada 78, biodegradabilidade OECD 301B, COSMOS/Ecolabel)?"
    elif sector_key == "sector_9_automotive_polymers":
        q1 = "Quais os equipamentos de injeção/extrusão ou termoconformação existentes em fábrica e a janela máxima de temperatura e tempo de ciclo admissível?"
        q2 = f"Quais as especificações mínimas do caderno de encargos OEM (ex.: MFI alvo, resistência ao impacto/tração, emissões VDA 278{f' — {first_test_std}' if first_test_std else ''})?"
        q3 = f"Que requisitos de homologação OEM e regulatórios se aplicam (ex.: % mínima de polímero reciclado ELV, ausência de SVHC/REACH, normas internas do construtor)?"
    elif sector_key == "sector_8a_agrofood_ingredients":
        q1 = "Qual o estado físico, teor de humidade e disponibilidade sazonal do subproduto/matéria-prima na unidade industrial atual?"
        q2 = f"Quais as especificações mínimas exigidas para aplicação final (ex.: pureza, estabilidade físico-química, perfil sensorial ou granulometria{f' — {first_test_std}' if first_test_std else ''})?"
        q3 = f"Que homologações regulatórias são necessárias para comercialização (ex.: grau alimentar EFSA, contacto alimentar ou conformidade {dir_clean})?"
    elif "flex" in sub_low or "filme" in sub_low or "saco" in sub_low or "ldpe" in sub_low or "biopl" in sub_low:
        q1 = "Quais as condições reais das linhas atuais de extrusão de filme soprado/cast e soldadura (temperaturas máximas, espessuras e velocidade de linha)?"
        q2 = f"Quais as especificações técnicas mínimas exigidas pelo produto ou cliente final (ex.: MFI alvo, resistência ao impacto/rasgo, selagem térmica e barreira{f' — {first_test_std}' if first_test_std else ''})?"
        q3 = f"Que homologações ou metas regulatórias são obrigatórias (ex.: contacto alimentar UE 10/2011, compostabilidade EN 13432, percentagem mínima de PCR sob {dir_clean})?"
    else:
        q1 = "Quais as condições reais das linhas de produção atuais (equipamentos de extrusão, injeção ou revestimento disponíveis e temperaturas máximas de operação)?"
        q2 = f"Quais as especificações técnicas mínimas exigidas pelo produto ou cliente final (ex.: MFI alvo, resistência mecânica, barreira ou selagem térmica{f' — {first_test_std}' if first_test_std else ''})?"
        q3 = f"Que restrições regulatórias ou de homologação específicas se aplicam (ex.: contacto alimentar, compostabilidade, percentagem mínima de PCR ou normas {dir_clean})?"

    q4 = "Qual o volume anual estimado de produção (toneladas ou unidades/ano) e a janela temporal pretendida para entrada em escala industrial?"
    return [q1, q2, q3, q4]


def sanitize_or_build_discovery_questions(
    llm_questions: Optional[List[str]],
    substrate: str,
    directive: str,
    regime: Optional[Dict[str, Any]] = None,
    first_test_std: str = "",
) -> List[str]:
    """Filtra perguntas de formulação/parâmetros ótimos e garante 4 perguntas práticas de Caderno de Encargos."""
    defaults = build_client_spec_questions(
        substrate=substrate,
        directive=directive,
        regime=regime,
        first_test_std=first_test_std,
    )
    if not llm_questions or not isinstance(llm_questions, list):
        return defaults
    valid_llm = [
        str(q).strip()
        for q in llm_questions
        if isinstance(q, str)
        and len(q.strip()) >= 18
        and not is_invalid_formulation_question(q)
        and "sifide" not in q.lower()
        and "art. 35" not in q.lower()
    ]
    if len(valid_llm) >= 3:
        return valid_llm[:4]
    return defaults


def _get_fiscal_discovery_question(country: str) -> str:
    code = normalize_iso_country_code(country)
    if code == "PT":
        return "A empresa pretende enquadrar o desenvolvimento laboratorial (TRL 4-6) no incentivo fiscal SIFIDE II?"
    if code == "ES":
        return (
            "A empresa pretende enquadrar o desenvolvimento laboratorial (TRL 4-6) nas Deducciones Fiscales por I+D+i "
            "(Art. 35 LIS), com relatório técnico estruturado para certificação ENAC / Informe Motivado Vinculante?"
        )
    rule = get_tax_incentive_rule(code)
    return f"A empresa pretende enquadrar o desenvolvimento laboratorial (TRL 4-6) no incentivo fiscal local ({rule['label']})?"


def _build_project_tracks(
    substrate: str,
    challenge: str,
    directive: str,
    regime: Dict[str, Any],
    candidates: List[Dict[str, Any]],
    lead_signals: Optional[List[Dict[str, Any]]] = None,
    regulatory_trigger: str = "",
    country: str = "PT",
) -> List[Dict[str, Any]]:
    """
    Decompõe sinais reais da empresa (lead_signals) + desafio técnico em 1 ou 2 linhas
    modulares de projeto (Track A / Track B) com entregas, normas e CPQ próprio.
    """
    signals = lead_signals or []
    tax_rule = get_tax_incentive_rule(country)
    tax_rate = float(tax_rule.get("rate") or 0.0)
    tax_program = str(tax_rule.get("label") or "SIFIDE II")
    sector_key = str(regime.get("sector_key") or "")
    sector_name = str(regime.get("sector_name") or "Domínio Industrial")
    cost_unit = str(regime.get("cost_unit") or "€/kg")
    raw_mand_tests = list(regime.get("mandatory_tests") or [])
    mand_tests = [
        f"{t.get('standard', '')} ({t.get('name', '')})".strip()
        if isinstance(t, dict)
        else str(t)
        for t in raw_mand_tests
        if t
    ]
    if candidates and candidates[0].get("mechanical_synergy", {}).get("recommended_astm_iso_tests"):
        cand_tests = [
            f"{t['standard']} ({t['name']})"
            if isinstance(t, dict)
            else str(t)
            for t in candidates[0]["mechanical_synergy"]["recommended_astm_iso_tests"][:4]
        ]
    else:
        cand_tests = mand_tests[:4]

    low_chal = f"{challenge} {regulatory_trigger} {substrate}".lower()

    recyc_kws = (
        "textended", "recicl", "deslamin", "delamin", "desperd", "waste",
        "circular", "monomaterial", "monomater", "end-of-life", "fim de vida",
        "triagem", "depolim", "multimaterial", "reprocess",
    )
    form_kws = (
        "bioshoes4all", "texp@ct", "adesiv", "revestiment", "bio-based", "biobase",
        "isocianat", "cov", "voc", "lamina", "pfas", "dwr", "espuma", "coating",
        "emuls", "dispers", "silox", "micropl", "barreira", "substitu",
    )

    sig_recyc = _match_pain_signals(signals, recyc_kws)
    sig_form = _match_pain_signals(signals, form_kws)
    chal_recyc = any(k in low_chal for k in ("deslamin", "delamin", "desperd", "textended", "reciclabil", "circular", "monomaterial", "multimaterial"))
    chal_form = any(k in low_chal for k in ("adesiv", "revestiment", "lamina", "isocianat", "cov", "voc", "bio-based", "espuma", "pfas", "dwr", "barreira", "substitu"))

    has_dual_pain = bool(
        (sig_recyc and (sig_form or chal_form))
        or (sig_form and chal_recyc)
        or (
            any(k in low_chal for k in ("deslamin", "delamin", "desperd", "textended"))
            and any(k in low_chal for k in ("adesiv", "isocianat", "bioshoes", "lamina"))
        )
    )

    def _make_track(
        track_id: str,
        track_label: str,
        pain_title: str,
        pain_source: str,
        technical_approach: str,
        cand_obj: Optional[Dict[str, Any]],
        tests_list: List[str],
        deliverables: List[str],
        bench_hours: int,
        technician_hours: int,
        consumables_cost: float,
    ) -> Dict[str, Any]:
        price = round(bench_hours * 120.0 + technician_hours * 65.0 + consumables_cost, 2)
        net_after_tax = round(price * (1.0 - tax_rate), 2)
        cand_title = cand_obj.get("title", "Rota Formulativa Validada") if cand_obj else "Estudo Exploratório TRL 1-2"
        if cand_obj:
            c_unit = ((cand_obj.get("cost_evaluation") or {}).get("unit_cost") or {}).get("unit") or cost_unit
        else:
            c_unit = cost_unit
        dedup_tests = list(dict.fromkeys(tests_list if tests_list else cand_tests))
        return {
            "track_id": track_id,
            "track_label": track_label,
            "pain_title": pain_title,
            "pain_source": pain_source,
            "technical_approach": technical_approach,
            "recommended_candidate": cand_title,
            "mandatory_tests": dedup_tests[:4],
            "deliverables": deliverables,
            "bench_hours": bench_hours,
            "technician_hours": technician_hours,
            "consumables_cost": round(consumables_cost, 2),
            "estimated_price": price,
            "net_cost_sifide": net_after_tax,
            "net_cost_after_tax_credit": net_after_tax,
            "tax_credit_rate": tax_rate,
            "tax_credit_program": tax_program,
            "cost_unit": c_unit,
        }

    cand_a = candidates[0] if candidates else None
    cand_b = candidates[1] if len(candidates) > 1 else cand_a

    if has_dual_pain:
        if sector_key == "sector_2_textiles":
            pain_a_title = "Reciclabilidade e Deslaminação Seletiva de Desperdícios Multimaterial (PET/PU)"
            approach_a = (
                "Desenvolvimento de protocolo de deslaminação seletiva e redesenho monomaterial termoplástico (PET/TPU) "
                "para recuperação de frações têxteis pós-industriais sem contaminação cruzada de poliuretanos termofixos."
            )
            tests_a = [
                t for t in (mand_tests + cand_tests)
                if any(tok in t.upper() for tok in ("13934", "2411", "4920", "1833", "DSC", "FTIR", "ISO"))
            ][:4] or cand_tests[:4]
            deliv_a = [
                "Protocolo laboratorial de deslaminação e separação PET/PU (TRL 4-5)",
                "Caracterização de pureza polimérica pós-recuperação (FTIR / DSC)",
                "Relatório normativo de reciclabilidade monomaterial e balanço de massa",
            ]

            pain_b_title = "Adesivos e Revestimentos Bio-based Livres de COVs/Isocianatos para Laminação Automóvel/Calçado"
            approach_b = (
                "Formulação de dispersões aquosas bio-PU sem DMF/isocianatos livres e adesivos termoplásticos hot-melt "
                "compatíveis com laminação de têxteis técnicos para interiores automóvel e componentes de calçado."
            )
            tests_b = [
                t for t in (cand_tests + mand_tests)
                if any(tok in t.upper() for tok in ("2411", "VDA", "13934", "4920", "105", "REACH", "PEEL"))
            ][:4] or cand_tests[:4]
            deliv_b = [
                "Protótipos formulativos bio-PU aquosos / hot-melt monomaterial sem COVs",
                "Ensaios comparativos de aderência pós-laminação (ISO 2411) e emissão VDA 278",
                "Ficha técnica de aplicação industrial e estimativa de custo por m² laminado",
            ]
        else:
            pain_a_title = f"Circularidade, Reciclabilidade e Separação de Matriz ({sector_name})"
            approach_a = (
                f"Otimização físico-química de compatibilização e reciclabilidade/deslaminação em {substrate}, "
                f"com foco em conformidade {directive} e eliminação de fases incompatíveis."
            )
            tests_a = cand_tests[:4]
            deliv_a = [
                f"Protocolo experimental de reciclabilidade/compatibilidade para {substrate}",
                "Protótipos validados em bancada com matriz de ensaios normativos",
                "Relatório de conformidade técnica e viabilidade industrial",
            ]

            pain_b_title = f"Formulação Bio-based / Substituição Química Conforme ({sector_name})"
            approach_b = (
                f"Desenvolvimento de formulação alternativa de baixo risco GHS/REACH para {challenge[:140]}, "
                f"substituindo aditivos críticos mantendo janela de processo industrial."
            )
            tests_b = (
                [f"{t['standard']} ({t['name']})" for t in cand_b["mechanical_synergy"]["recommended_astm_iso_tests"][:4]]
                if cand_b and cand_b.get("mechanical_synergy", {}).get("recommended_astm_iso_tests")
                else cand_tests[:4]
            )
            deliv_b = [
                "Screening comparativo de formulações bio-based em bancada (TRL 4-6)",
                "Dossier analítico/normativo de desempenho e conformidade regulatória",
                "Especificação de matéria-prima e estimativa de custo unitário",
            ]

        src_a = _format_signal_sources(sig_recyc, f"Sinais de Circularidade / {directive}")
        src_b = _format_signal_sources(sig_form, "Sinais Industriais / Desafio Técnico")

        return [
            _make_track(
                track_id="A",
                track_label="Linha A — Reciclabilidade & Deslaminação",
                pain_title=pain_a_title,
                pain_source=src_a,
                technical_approach=approach_a,
                cand_obj=cand_a,
                tests_list=tests_a,
                deliverables=deliv_a,
                bench_hours=65,
                technician_hours=50,
                consumables_cost=3200.0,
            ),
            _make_track(
                track_id="B",
                track_label="Linha B — Formulação Bio-based / Substituição Química",
                pain_title=pain_b_title,
                pain_source=src_b,
                technical_approach=approach_b,
                cand_obj=cand_b,
                tests_list=tests_b,
                deliverables=deliv_b,
                bench_hours=75,
                technician_hours=55,
                consumables_cost=3800.0,
            ),
        ]

    # Caso de dor técnica única -> 1 linha modular estruturada (Track A)
    single_source = _format_signal_sources(signals, f"Desafio Técnico / {directive}")
    cand_summary = (
        cand_a["chemical_formulation"]["summary"]
        if cand_a and cand_a.get("chemical_formulation", {}).get("summary")
        else f"Desenvolvimento formulativo e validação normativa em {sector_name} para {challenge[:140]}."
    )
    return [
        _make_track(
            track_id="A",
            track_label=f"Linha A — {sector_name}",
            pain_title=challenge[:140] if challenge else f"Otimização Técnica em {substrate}",
            pain_source=single_source,
            technical_approach=cand_summary,
            cand_obj=cand_a,
            tests_list=cand_tests[:4],
            deliverables=[
                f"Desenvolvimento formulativo em bancada para {substrate} (TRL 4-6)",
                "Campanha experimental segundo normas obrigatórias do setor",
                "Relatório técnico-económico e dossier de conformidade regulatória",
            ],
            bench_hours=90,
            technician_hours=70,
            consumables_cost=4800.0,
        )
    ]


def _clean_contaminated_text(text: str, sector_key: str, requires_mechanics: bool, is_wood_ambient: bool) -> str:
    if not text:
        return text
    out = text
    if sector_key not in ("sector_1_paper_board", "sector_8b_food_packaging", "", "generic"):
        for pat in (
            r"paper\s+food\s+packaging",
            r"food\s+packaging\s+paper",
            r"food\s+wrapping\s+paper",
            r"greaseproof\s+paper",
            r"ceras?\s+alimentares?\s+de\s+papel",
            r"TAPPI\s*T\s*559",
            r"Cobb\s*60",
            r"EUR/m[²2]\s+de\s+papel",
            r"€/m[²2]\s+de\s+papel",
        ):
            out = re.sub(pat, "substrato setorial validado", out, flags=re.IGNORECASE)
    if requires_mechanics:
        for pat in (
            r"Sem\s+ensaios\s+mecânicos\s+estruturais",
            r"Ensaios\s+mecânicos\s+estruturais\s+dispensados",
            r"dispensando\s+ensaios\s+mecânicos\s+estruturais",
            r"ou\s+da\s+dispensa\s+mecânica",
        ):
            out = re.sub(pat, "ensaios mecânicos e funcionais obrigatórios do setor", out, flags=re.IGNORECASE)
    if sector_key == "sector_5_coatings_resins_adhesives" and is_wood_ambient:
        out = re.sub(r"190\s*°?\s*C\b", "25-40 °C (cura ambiente controlada)", out, flags=re.IGNORECASE)
    return out


def _sanitize_and_regenerate_report(
    report: Dict[str, Any],
    regime: Dict[str, Any],
    domain: str,
    substrate: str,
    challenge: str,
    directive: str,
    val_hits: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    lead_signals: Optional[List[Dict[str, Any]]] = None,
    regulatory_trigger: str = "",
) -> Dict[str, Any]:
    """
    Valida coerência pós-síntese (`validate_synthesis_coherence`). Se falhar, limpa termos
    contaminantes/candidatos inválidos e regenera determinísticamente antes de persistir.
    """
    coherence = validate_synthesis_coherence(report, regime)
    if coherence.get("valid"):
        report["validation_coherence"] = coherence
        if lead_signals and not report.get("open_innovation_context"):
            report["open_innovation_context"] = build_open_innovation_rag_context(lead_signals)
        return report

    sector_key = str(regime.get("sector_key") or "")
    requires_mechanics = bool(regime.get("requires_mechanics", True))
    is_wood_ambient = any(w in f"{substrate} {challenge}".lower() for w in ("madeira", "wood", "ambiente", "ambient", "arquitet"))

    # 1. Remover candidatos contaminados ou com compostos proibidos e limpar textos residuais
    clean_cands: List[Dict[str, Any]] = []
    for cand in (report.get("candidate_solutions") or []):
        cand_body = {k: v for k, v in cand.items() if k not in ("validation_regime", "sector_regime")}
        cand_str = json.dumps(cand_body, ensure_ascii=False).lower()
        if sector_key == "sector_6_cosmetics_detergents" and any(b in cand_str for b in ("h360", "h361", "h370", "h372", "cyclopentasiloxane", "cyclotetrasiloxane", "cyclohexasiloxane", "microbead", "microplástico acrílico")):
            continue
        if sector_key == "sector_2_textiles" and any(b in cand_str for b in ("beeswax", "candelilla wax", "paper food packaging", "tappi t559", "cobb60")):
            continue
        # Limpar textos internos do candidato
        cf = cand.get("chemical_formulation") or {}
        if cf.get("summary"):
            cf["summary"] = _clean_contaminated_text(cf["summary"], sector_key, requires_mechanics, is_wood_ambient)
        ms = cand.get("mechanical_synergy") or {}
        if ms.get("process_rationale"):
            ms["process_rationale"] = _clean_contaminated_text(ms["process_rationale"], sector_key, requires_mechanics, is_wood_ambient)
        ms["recommended_astm_iso_tests"] = _select_relevant_tests(domain, regime, substrate, challenge, val_hits or {})
        sr = cand.get("scientific_rationale") or {}
        for k in ("why_this_mixture", "why_these_tests", "expected_gains", "limitations_from_literature"):
            if isinstance(sr.get(k), str):
                sr[k] = _clean_contaminated_text(sr[k], sector_key, requires_mechanics, is_wood_ambient)
        clean_cands.append(cand)

    report["candidate_solutions"] = clean_cands
    report["doi_references"] = [
        r for r in (report.get("doi_references") or [])
        if sector_key in ("sector_1_paper_board", "sector_8b_food_packaging", "", "generic")
        or not any(bt in (r.get("title") or "").lower() for bt in ("paper food packaging", "greaseproof paper", "tappi t559", "cobb60"))
    ]

    # Regenerar resumo executivo e rota RTC de forma determinística limpa
    if clean_cands:
        top_cand = clean_cands[0]
        top_cost = top_cand.get("cost_evaluation") or {}
        top_unit_disp = ((top_cost.get("unit_cost") or {}).get("display_text") or "").strip()
        if not top_unit_disp or "patamar " in top_unit_disp.lower():
            top_unit_disp = "Sob cotação"
            if isinstance(top_cost.get("unit_cost"), dict):
                top_cost["unit_cost"]["display_text"] = top_unit_disp
        report["top_unit_cost_summary"] = top_unit_disp
        route_kind = "químico-mecânicas" if requires_mechanics else "químico-analíticas/formulativas"
        val_short = "Mecânica" if requires_mechanics else "Validação"
        report["executive_summary"] = (
            f"Síntese regenerada em regime determinístico setorial ({regime.get('sector_name', 'Geral')}): "
            f"{len(clean_cands)} rota(s) {route_kind} validada(s), melhor probabilidade {top_cand.get('solution_probability', 0)}% "
            f"(Unidade de custo: {regime.get('cost_unit', '€/kg')}; "
            f"Custo unitário estimado: {top_unit_disp})."
        )
        report["suggested_rtc_route"] = (
            top_cand.get("chemical_formulation", {}).get("summary", "")
            + f" | {val_short}: "
            + top_cand.get("mechanical_synergy", {}).get("process_rationale", "")
        )
    else:
        report["feasibility_status"] = "NO_VIABLE_SOLUTION"
        report["top_solution_probability"] = 0.0
        report["executive_summary"] = (
            "SEM SOLUÇÃO VIÁVEL VALIDADA: Após filtragem anti-contaminação setorial, "
            "nenhum candidato cumpriu integralmente as restrições do setor ativo."
        )
        report["suggested_rtc_route"] = "BLOQUEADO PELO VALIDADOR SETORIAL: Sem rota limpa disponível."

    report["discovery_questions"] = [
        _clean_contaminated_text(q, sector_key, requires_mechanics, is_wood_ambient)
        for q in (report.get("discovery_questions") or [])
    ]
    report["project_tracks"] = _build_project_tracks(
        substrate=substrate,
        challenge=challenge,
        directive=directive,
        regime=regime,
        candidates=clean_cands,
        lead_signals=lead_signals,
        regulatory_trigger=regulatory_trigger,
    )
    report["synthesis_mode"] = "deterministic_coherence_regenerated"
    rechecked = validate_synthesis_coherence(report, regime)
    report["validation_coherence"] = rechecked
    if lead_signals and not report.get("open_innovation_context"):
        report["open_innovation_context"] = build_open_innovation_rag_context(lead_signals)
    return report


def analyze_feasibility(
    substrate: str,
    challenge: str,
    directive: str = "PPWR",
    company_name: str = "Análise Laboratorial",
    target_trl: str = "TRL 4-6",
    regulatory_trigger: str = "",
    lead_id: Optional[int] = None,
    cae: str = "",
    sector: str = "",
    lead_signals: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Pipeline Deep Research Multi-Ronda (Ronda 1 Ampla -> Ronda 2 Full-Text OA + Citation Graph
    -> Verificação Crossref + Descoberta Química Aberta + PubChem GHS/XLogP + Scoring Calibrado -> Gemini 3).
    """
    lead_ctx = _load_lead_context(lead_id)
    effective_cae = (cae or lead_ctx.get("cae") or "").strip()
    effective_sector = (sector or lead_ctx.get("sector") or "").strip()
    effective_company = (
        lead_ctx.get("company_name")
        if (company_name == "Análise Laboratorial" and lead_ctx.get("company_name"))
        else company_name
    )
    effective_country = (lead_ctx.get("country") or "PT").strip().upper()
    effective_signals = lead_signals if lead_signals is not None else (lead_ctx.get("lead_signals") or [])
    open_innovation_context = build_open_innovation_rag_context(effective_signals)
    oi_extra_txt = (open_innovation_context or {}).get("query_enrichment", "")

    full_problem_text = f"{substrate} {challenge} {oi_extra_txt} {directive} {regulatory_trigger} {effective_sector} {effective_cae}".strip()
    domain = identify_substrate_domain(
        f"{substrate} {challenge} {oi_extra_txt}".strip(),
        cae=effective_cae,
        sector=effective_sector,
        company_name=effective_company,
    )
    if domain == "generic" and regulatory_trigger:
        domain = identify_substrate_domain(
            regulatory_trigger,
            cae=effective_cae,
            sector=effective_sector,
            company_name=effective_company,
        )
    regime = classify_validation_regime(
        substrate,
        f"{challenge} {oi_extra_txt}".strip() if oi_extra_txt else challenge,
        domain,
        cae=effective_cae,
        sector=effective_sector,
        company_name=effective_company,
    )
    domain = regime.get("domain") or domain
    contradictions = detect_physical_contradictions(full_problem_text)
    queries = _build_domain_queries(
        substrate,
        challenge,
        directive,
        domain,
        regime,
        open_innovation_context=open_innovation_context,
    )
    problem_tokens = [t.lower() for t in re.findall(r"[a-zA-Z0-9\-]{3,}", queries["en_tokens"])]

    # 1. Ronda 1: Pesquisa Paralela Alargada Multi-Fonte (Pool Científico Global PT + ES + CH — ZERO Serper)
    oa = OpenAlexConnector()
    cr_search = CrossrefSearchConnector()
    s2 = SemanticScholarConnector()
    epmc = EuropePMCConnector()
    pm = PubMedConnector()
    ntrs = NasaNtrsConnector()
    arxiv = ArxivConnector()
    epo = EpoOpsConnector()
    csic = DigitalCsicConnector()
    oepm = OepmInvenesConnector()
    cordis_sci = CordisScientificConnector()
    aramis_ch = AramisScientificConnector()
    eth_rc = EthResearchCollectionConnector()
    dora_lib = DoraLib4riConnector()
    epfl_info = InfoscienceEpflConnector()
    zenodo = ZenodoConnector()
    wipo_ps = WipoPatentscopeConnector()
    swissreg = SwissregPatentConnector()
    rcaap_pt = RcaapConnector()
    fraunhofer = FraunhoferPublicaConnector()
    core_api = CoreApiConnector()
    uspto_pv = UsptoPatentsViewConnector()

    raw_papers: List[Dict[str, Any]] = []
    sources_audit: List[Dict[str, Any]] = []

    # Pool Científico & Patentes GLOBAL (25 bases — agnóstico ao país da lead, execução paralela)
    with ThreadPoolExecutor(max_workers=22) as pool:
        futures = {
            pool.submit(oa.search, queries["chemistry"], 12, "chemistry"): ("openalex", "OpenAlex Chem"),
            pool.submit(oa.search, queries["validation"], 10, queries["validation_tag"]): ("openalex", "OpenAlex Val"),
            pool.submit(cr_search.search, queries["chemistry"], 10, "chemistry"): ("crossref", "Crossref Search Chem"),
            pool.submit(s2.search, queries["combined"], 10): ("semantic_scholar", "Semantic Scholar"),
            pool.submit(epmc.search, queries["chemistry"], 10): ("europe_pmc", "Europe PMC"),
            pool.submit(pm.search, queries["chemistry"], 8): ("pubmed", "NCBI PubMed"),
            pool.submit(arxiv.search, queries["combined"], 4): ("arxiv", "arXiv"),
            pool.submit(csic.search, queries["chemistry"], 5): ("digital_csic", "DIGITAL.CSIC"),
            pool.submit(cordis_sci.search, queries["chemistry"], 5): ("cordis_eu", "CORDIS UE (I&D Global)"),
            pool.submit(aramis_ch.search, queries["chemistry"], 4): ("aramis_ch", AramisScientificConnector.SOURCE_NAME),
            pool.submit(eth_rc.search, queries["chemistry"], 4): ("eth_research", EthResearchCollectionConnector.SOURCE_NAME),
            pool.submit(dora_lib.search, queries["chemistry"], 4): ("dora_lib4ri", DoraLib4riConnector.SOURCE_NAME),
            pool.submit(epfl_info.search, queries["chemistry"], 4): ("infoscience_epfl", InfoscienceEpflConnector.SOURCE_NAME),
            pool.submit(zenodo.search, queries["chemistry"], 4): ("zenodo", ZenodoConnector.SOURCE_NAME),
            pool.submit(wipo_ps.search, queries["chemistry"], 4): ("wipo_patentscope", WipoPatentscopeConnector.SOURCE_NAME),
            pool.submit(swissreg.search, queries["chemistry"], 4): ("swissreg_ipi", SwissregPatentConnector.SOURCE_NAME),
            pool.submit(rcaap_pt.search, queries["chemistry"], 4): ("rcaap_pt", RcaapConnector.SOURCE_NAME),
            pool.submit(fraunhofer.search, queries["chemistry"], 4): ("fraunhofer_publica", FraunhoferPublicaConnector.SOURCE_NAME),
            pool.submit(core_api.search, queries["chemistry"], 4): ("core_api", CoreApiConnector.SOURCE_NAME),
            pool.submit(uspto_pv.search, queries["chemistry"], 4): ("uspto_patentsview", UsptoPatentsViewConnector.SOURCE_NAME),
        }
        if regime["id"] != "chemical_analytical_bio":
            futures[pool.submit(ntrs.search, queries["validation"], 5)] = ("nasa_ntrs", "NASA NTRS")
        if queries.get("sector_fallback") and queries["sector_fallback"].lower() != queries["chemistry"].lower():
            futures[pool.submit(oa.search, queries["sector_fallback"], 8, "chemistry")] = ("openalex", "OpenAlex Sector Anchor")
        epo_configured = epo.status_info().get("status") == "configured"
        if epo_configured:
            futures[pool.submit(epo.search, queries["chemistry"], 6)] = ("epo_ops", "EPO OPS (Patentes EU)")
            futures[pool.submit(oepm.search, queries["chemistry"], 5)] = ("oepm_invenes", "OEPM / INVENES")
        for fut in as_completed(futures):
            prov_id, label = futures[fut]
            try:
                papers, audit = fut.result()
                if isinstance(audit, dict) and not audit.get("provider"):
                    audit["provider"] = prov_id
                raw_papers.extend(papers)
                sources_audit.append(audit)
            except Exception as exc:
                sources_audit.append({
                    "provider": prov_id,
                    "source": label,
                    "status": "error",
                    "error": str(exc)[:180],
                    "count": 0,
                })

    if not epo_configured:
        epo_aud = epo.status_info()
        epo_aud["provider"] = "epo_ops"
        sources_audit.append(epo_aud)

    # Deduplicação inicial para selecionar alvos da Ronda 2 (Snowballing + Full-Text)
    dedup_r1: Dict[str, Dict[str, Any]] = {}
    for p in raw_papers:
        key = p["doi"].lower() if p.get("doi") else p["title"].lower()
        rel = _compute_relevance(p, problem_tokens)
        p["relevance"] = rel
        if key not in dedup_r1 or rel > dedup_r1[key]["relevance"]:
            dedup_r1[key] = p

    ranked_r1 = sorted(
        _filter_papers_by_sector(list(dedup_r1.values()), regime),
        key=lambda x: (x.get("relevance", 0), min(x.get("citations", 0), 200)),
        reverse=True,
    )

    # Identificar composto emergente principal para pesquisa dirigida de otimização/limitações na Ronda 2
    prelim_chems, _ = _extract_chemicals_and_validation_signals(ranked_r1[:14], regime["id"])
    top_prelim_chem = max(prelim_chems.items(), key=lambda kv: len(kv[1]))[0] if prelim_chems else ""

    # 2. Ronda 2: Aprofundamento (Full-Text XML Europe PMC OA + Citation Graph S2 + OpenAlex/Crossref Limitações)
    ft_targets = [p for p in ranked_r1 if p.get("pmcid") and p.get("open_access")][:3]
    s2_targets = [p for p in ranked_r1 if p.get("s2_paper_id") and (p.get("citations") or 0) >= 3][:2]

    ft_count = 0
    s2_cit_papers: List[Dict[str, Any]] = []
    r2_papers: List[Dict[str, Any]] = []

    def _deepen_search(chem_term: str, anchor_q: str) -> List[Dict[str, Any]]:
        oa_res, oa_aud = oa.search(f"{chem_term} {anchor_q} properties", 8, "deepening")
        if oa_res:
            return oa_res
        cr_res, _ = cr_search.search(f"{chem_term} {anchor_q} properties", 8, queries["validation_tag"])
        return cr_res

    with ThreadPoolExecutor(max_workers=5) as pool:
        ft_futs = {pool.submit(epmc.fetch_full_text_excerpt, p["pmcid"]): p for p in ft_targets}
        s2_futs = [pool.submit(s2.fetch_related_citations, p["s2_paper_id"], 5) for p in s2_targets]
        r2_fut = (
            pool.submit(_deepen_search, top_prelim_chem, queries["anchor"])
            if top_prelim_chem
            else None
        )

        for f, paper_obj in ft_futs.items():
            excerpt = f.result()
            if excerpt:
                paper_obj["full_text_excerpt"] = excerpt
                ft_count += 1
        for f in s2_futs:
            s2_cit_papers.extend(f.result())
        if r2_fut is not None:
            r2_papers.extend(r2_fut.result())

    raw_papers.extend(s2_cit_papers)
    raw_papers.extend(r2_papers)

    sources_audit.append({
        "source": "Europe PMC Full-Text OA (Métodos/Resultados)",
        "status": "ok",
        "count": ft_count,
    })
    sources_audit.append({
        "source": "Semantic Scholar Citations Graph (Snowball)",
        "status": "ok",
        "count": len(s2_cit_papers),
    })
    if top_prelim_chem:
        sources_audit.append({
            "source": f"Ronda 2 Aprofundamento ({top_prelim_chem})",
            "status": "ok",
            "count": len(r2_papers),
        })

    # Re-deduplicação final + Filtro de Relevância já enriquecido com Full-Text
    dedup: Dict[str, Dict[str, Any]] = {}
    for p in raw_papers:
        key = p["doi"].lower() if p.get("doi") else p["title"].lower()
        rel = _compute_relevance(p, problem_tokens)
        p["relevance"] = rel
        if key not in dedup:
            dedup[key] = p
        else:
            # Preservar excerto full_text / pmcid se já existir
            if p.get("full_text_excerpt") and not dedup[key].get("full_text_excerpt"):
                dedup[key]["full_text_excerpt"] = p["full_text_excerpt"]
            if rel > dedup[key]["relevance"]:
                dedup[key] = p

    relevant_papers = _filter_papers_by_sector(
        [p for p in dedup.values() if p["relevance"] >= 0.20],
        regime,
    )
    # Fallback técnico por CAE/setor quando a descrição curta da lead não trouxe artigos suficientes
    if not contradictions and (
        len(relevant_papers) < 4
        or sum(1 for p in relevant_papers if p.get("relevance", 0) >= 0.35) < 2
        or sum(1 for p in relevant_papers if p.get("peer_reviewed", True)) < 1
    ):
        fb_q = queries.get("sector_fallback") or queries["chemistry"]
        fb_papers: List[Dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=3) as pool:
            fb_futs = [
                pool.submit(oa.search, fb_q, 10, "chemistry"),
                pool.submit(cr_search.search, fb_q, 8, "chemistry"),
                pool.submit(epmc.search, fb_q, 8),
            ]
            for f in as_completed(fb_futs):
                try:
                    res_p, _ = f.result()
                    fb_papers.extend(res_p)
                except Exception:
                    pass
        for p in fb_papers:
            key = p["doi"].lower() if p.get("doi") else p["title"].lower()
            p["relevance"] = max(_compute_relevance(p, problem_tokens), 0.25)
            if key not in dedup:
                dedup[key] = p
        relevant_papers = _filter_papers_by_sector(
            [p for p in dedup.values() if p["relevance"] >= 0.12],
            regime,
        )
        sources_audit.append({
            "source": "Fallback Técnico CAE/Setor",
            "status": "ok",
            "count": len(fb_papers),
        })

    relevant_papers.sort(key=lambda x: (x["peer_reviewed"], x["relevance"], min(x["citations"], 200)), reverse=True)

    # 3. Verificação Factual de DOIs no Crossref (Top 16 artigos relevantes)
    crossref = CrossrefVerifier()
    verified_papers: List[Dict[str, Any]] = []
    rejected_dois = 0

    def _verify_one(paper: Dict[str, Any]) -> Dict[str, Any]:
        if paper.get("doi_verified"):
            return paper
        cr = crossref.verify_doi(paper["doi"])
        if cr:
            paper["doi_verified"] = True
            if cr.get("venue"):
                paper["venue"] = cr["venue"]
            if cr.get("year"):
                paper["year"] = cr["year"]
            return paper
        if (
            paper["source"].startswith("OpenAlex")
            or paper["source"].startswith("Semantic Scholar")
            or paper["source"] == "Europe PMC"
            or paper.get("provider") in ("aramis_ch", "eth_research", "dora_lib4ri", "infoscience_epfl", "zenodo", "wipo_patentscope", "swissreg_ipi")
        ):
            paper["doi_verified"] = False
            return paper
        return {}

    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = [pool.submit(_verify_one, p) for p in relevant_papers[:16]]
        for f in as_completed(futs):
            res = f.result()
            if res:
                verified_papers.append(res)
            else:
                rejected_dois += 1

    verified_papers.sort(
        key=lambda x: (x["doi_verified"], bool(x.get("full_text_excerpt")), x["peer_reviewed"], x["relevance"]),
        reverse=True,
    )
    crossref_verified_count = sum(1 for p in verified_papers if p.get("doi_verified"))
    sources_audit.append({
        "source": "Crossref (Validador de DOIs)",
        "status": "ok",
        "verified_dois": crossref_verified_count,
        "rejected_dois": rejected_dois,
        "count": crossref_verified_count,
    })

    # 4. Descoberta Química Aberta + Extração de Sinais + Validação PubChem (Identidade + XLogP + GHS)
    static_keys = {k for k, _, _ in CHEMICAL_LEXICON}
    open_chems = _discover_open_chemicals(verified_papers, substrate, static_keys)
    chem_hits, val_hits = _extract_chemicals_and_validation_signals(verified_papers, regime["id"], open_chemicals=open_chems)
    chem_hits = _filter_chemicals_by_sector(chem_hits, regime)
    quant_metrics = _extract_quantitative_metrics(verified_papers)

    candidate_chems = list(chem_hits.keys())
    ctx_sub_chal = f"{substrate} {challenge}".lower()
    active_sector_key = str(regime.get("sector_key") or "")
    paper_only_agents = {"beeswax", "candelilla wax", "kaolin", "shellac", "zein"}
    for rtc in SCIENCE351_RTCS:
        kw_hits = sum(1 for kw in rtc["trigger_keywords"] if kw in ctx_sub_chal)
        if domain in rtc["domains"] and kw_hits >= 1:
            if active_sector_key == "sector_2_textiles" and any(ag.lower() in paper_only_agents for ag in rtc["chemical_agents"]):
                continue
            for ag in rtc["chemical_agents"]:
                if active_sector_key == "sector_2_textiles" and ag.lower() in paper_only_agents:
                    continue
                if ag not in candidate_chems:
                    candidate_chems.append(ag)

    pubchem = PubChemConnector()
    pubchem_map: Dict[str, Dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        pc_futs = {pool.submit(pubchem.lookup_compound, c): c for c in candidate_chems[:14]}
        for f in as_completed(pc_futs):
            cname = pc_futs[f]
            info = f.result()
            if info:
                pubchem_map[cname] = info

    sources_audit.append({
        "provider": "pubchem",
        "source": "PubChem (Identidade + Polaridade XLogP + GHS)",
        "status": "ok",
        "count": len(pubchem_map),
    })

    # 4b. Termoquímica (NIST) + Filtro Regulatório Ativo (ECHA SVHC + EFSA OpenFoodTox) + Reatividade (CAMEO NOAA / ECHA CLP) em paralelo
    nist_conn = NistWebbookConnector()
    echa_conn = EchaRegulatoryConnector()
    efsa_conn = EfsaOpenFoodToxConnector()
    cameo_conn = CameoClpReactivityConnector()

    nist_map: Dict[str, Dict[str, Any]] = {}
    echa_summary: Dict[str, Any] = {"provider": "echa_reach", "source": EchaRegulatoryConnector.SOURCE_NAME, "screened_count": 0, "blocked_count": 0, "blocked_substances": [], "results": {}}
    efsa_summary: Dict[str, Any] = {"provider": "efsa_openfoodtox", "source": EfsaOpenFoodToxConnector.SOURCE_NAME, "screened_count": 0, "blocked_count": 0, "food_contact_compliant_count": 0, "blocked_substances": [], "results": {}}
    cameo_summary: Dict[str, Any] = {"provider": "cameo_clp", "source": CameoClpReactivityConnector.SOURCE_NAME, "screened_count": 0, "incompatibilities_count": 0, "incompatibilities": [], "profiles": {}}

    with ThreadPoolExecutor(max_workers=4) as pool:
        f_nist = pool.submit(nist_conn.lookup_batch, candidate_chems[:10], 8)
        f_echa = pool.submit(echa_conn.screen_substances, candidate_chems[:14], pubchem_map, full_problem_text)
        f_efsa = pool.submit(efsa_conn.screen_substances, candidate_chems[:14], pubchem_map, full_problem_text)
        f_cameo = pool.submit(cameo_conn.validate_formulation_compatibility, candidate_chems[:8], pubchem_map)
        try:
            nist_map, nist_audit = f_nist.result()
            sources_audit.append(nist_audit)
        except Exception as exc:
            sources_audit.append({"provider": "nist_webbook", "source": NistWebbookConnector.SOURCE_NAME, "status": "error", "error": str(exc)[:180], "count": 0})
        try:
            echa_summary, echa_audit = f_echa.result()
            sources_audit.append(echa_audit)
        except Exception as exc:
            sources_audit.append({"provider": "echa_reach", "source": EchaRegulatoryConnector.SOURCE_NAME, "status": "error", "error": str(exc)[:180], "count": 0})
        try:
            efsa_summary, efsa_audit = f_efsa.result()
            sources_audit.append(efsa_audit)
        except Exception as exc:
            sources_audit.append({"provider": "efsa_openfoodtox", "source": EfsaOpenFoodToxConnector.SOURCE_NAME, "status": "error", "error": str(exc)[:180], "count": 0})
        try:
            cameo_summary, cameo_audit = f_cameo.result()
            sources_audit.append(cameo_audit)
        except Exception as exc:
            sources_audit.append({"provider": "cameo_clp", "source": CameoClpReactivityConnector.SOURCE_NAME, "status": "error", "error": str(exc)[:180], "count": 0})

    blocked_reg_union = sorted(
        set((echa_summary.get("blocked_substances") or []) + (efsa_summary.get("blocked_substances") or []))
    )
    regulatory_screening: Dict[str, Any] = {
        "active_filter_enabled": True,
        "providers": ["echa_reach", "efsa_openfoodtox", "cameo_clp"],
        "echa": echa_summary,
        "efsa": efsa_summary,
        "cameo_clp": cameo_summary,
        "blocked_substances": blocked_reg_union,
        "blocked_count": len(blocked_reg_union),
        "incompatibilities_count": int(cameo_summary.get("incompatibilities_count") or 0),
        "food_contact_compliant_count": int(efsa_summary.get("food_contact_compliant_count") or 0),
    }
    nist_thermochemistry: Dict[str, Any] = {
        "provider": "nist_webbook",
        "source": NistWebbookConnector.SOURCE_NAME,
        "count": len(nist_map),
        "compounds": nist_map,
    }

    # 5. Se houver contradições físicas/regulatórias absolutas -> Bloquear imediatamente
    if contradictions:
        report = _build_no_solution_report(
            company_name=effective_company,
            directive=directive,
            substrate=substrate,
            challenge=challenge,
            domain=domain,
            regime=regime,
            reasons=contradictions,
            rejected_hypotheses=[],
            verified_papers=verified_papers,
            chem_hits=chem_hits,
            val_hits=val_hits,
            sources_audit=sources_audit,
            synthesis_mode="epistemic_contradiction_gate",
            regulatory_screening=regulatory_screening,
            nist_thermochemistry=nist_thermochemistry,
            raw_papers=raw_papers,
            target_country=effective_country,
        )
        report = _sanitize_and_regenerate_report(
            report,
            regime=regime,
            domain=domain,
            substrate=substrate,
            challenge=challenge,
            directive=directive,
            val_hits=val_hits,
            lead_signals=effective_signals,
            regulatory_trigger=regulatory_trigger,
        )
        save_feasibility_report(lead_id, substrate, challenge, directive, report)
        return report

    # 6. Construir, comparar e pontuar rotas concorrentes com base em co-ocorrência, GHS, ECHA/EFSA, NIST e métricas reais
    candidates, rejected_hypotheses = _build_candidates(
        domain=domain,
        regime=regime,
        substrate=substrate,
        challenge=challenge,
        directive=directive,
        target_trl=target_trl,
        verified_papers=verified_papers,
        chem_hits=chem_hits,
        val_hits=val_hits,
        pubchem_map=pubchem_map,
        problem_context=full_problem_text,
        quant_metrics=quant_metrics,
        echa_screening=echa_summary,
        efsa_screening=efsa_summary,
        nist_thermochemistry=nist_map,
    )

    # Fallback técnico por CAE/consórcio se nenhuma rota emergiu mas há literatura válida e sem contradição física
    if not candidates and not contradictions and verified_papers:
        fallback_rtcs = [
            rtc for rtc in SCIENCE351_RTCS
            if domain in rtc["domains"] or (active_sector_key == "sector_9_automotive_polymers" and "automotive_polymers" in rtc["domains"])
        ]
        if fallback_rtcs:
            for rtc in fallback_rtcs[:2]:
                for ag in rtc["chemical_agents"]:
                    if not is_banned_chemical_name(ag) and ag not in chem_hits:
                        chem_hits[ag] = verified_papers[:2]
            chem_hits = _filter_chemicals_by_sector(chem_hits, regime)
            candidates, rejected_hypotheses = _build_candidates(
                domain=domain,
                regime=regime,
                substrate=substrate,
                challenge=challenge,
                directive=directive,
                target_trl=target_trl,
                verified_papers=verified_papers,
                chem_hits=chem_hits,
                val_hits=val_hits,
                pubchem_map=pubchem_map,
                problem_context=full_problem_text,
                quant_metrics=quant_metrics,
                echa_screening=echa_summary,
                efsa_screening=efsa_summary,
                nist_thermochemistry=nist_map,
            )

    # 7. Porta Lógica Estrita "NO_VIABLE_SOLUTION"
    top_prob = max((c["solution_probability"] for c in candidates), default=0.0)
    peer_reviewed_total = sum(1 for p in verified_papers if p.get("peer_reviewed", True))

    gap_reasons: List[str] = []
    if len(verified_papers) < MIN_VERIFIED_SOURCES:
        gap_reasons.append(
            f"Evidência científica insuficiente: apenas {len(verified_papers)} artigo(s) relevante(s) verificado(s) "
            f"(mínimo exigido: {MIN_VERIFIED_SOURCES} fontes independentes)."
        )
    elif peer_reviewed_total < 1:
        gap_reasons.append(
            f"Sem artigos revistos por pares confirmados ({len(verified_papers)} documentos encontrados eram apenas preprints/registos não peer-reviewed)."
        )
    if not candidates:
        gap_reasons.append(
            "Nenhuma combinação químico-mecânica com suporte bibliográfico sobreviveu aos filtros regulatórios, GHS e termodinâmicos."
        )
    elif top_prob < MIN_VIABILITY_THRESHOLD:
        gap_reasons.append(
            f"Probabilidade máxima calculada ({top_prob}%) abaixo do limiar mínimo de rigor científico ({MIN_VIABILITY_THRESHOLD}%)."
        )

    if gap_reasons:
        report = _build_no_solution_report(
            company_name=effective_company,
            directive=directive,
            substrate=substrate,
            challenge=challenge,
            domain=domain,
            regime=regime,
            reasons=gap_reasons,
            rejected_hypotheses=rejected_hypotheses,
            verified_papers=verified_papers,
            chem_hits=chem_hits,
            val_hits=val_hits,
            sources_audit=sources_audit,
            synthesis_mode="strict_feasibility_gate",
            regulatory_screening=regulatory_screening,
            nist_thermochemistry=nist_thermochemistry,
            raw_papers=raw_papers,
            target_country=effective_country,
        )
        report = _sanitize_and_regenerate_report(
            report,
            regime=regime,
            domain=domain,
            substrate=substrate,
            challenge=challenge,
            directive=directive,
            val_hits=val_hits,
            lead_signals=effective_signals,
            regulatory_trigger=regulatory_trigger,
        )
        save_feasibility_report(lead_id, substrate, challenge, directive, report)
        return report

    # 8. Síntese Híbrida Comparativa via melhor modelo leve Gemini disponível
    llm_refinement, synthesis_mode = _refine_with_gemini_grounded(
        substrate=substrate,
        challenge=challenge,
        directive=directive,
        candidates=candidates,
        verified_papers=verified_papers,
        quant_metrics=quant_metrics,
        regime=regime,
        open_innovation_context=open_innovation_context,
    )
    if GEMINI_API_KEY:
        rdiag = get_router_diagnostics()
        sources_audit.append({
            "source": "Gemini Router (Seleção Dinâmica)",
            "status": "ok" if "hybrid_gemini_grounded" in synthesis_mode else "degraded",
            "count": rdiag.get("discovered_count", 0),
            "message": f"Ativo: {synthesis_mode} | Topo API: {rdiag.get('top_discovered_model')}",
        })

    if isinstance(llm_refinement, list):
        llm_refinement = llm_refinement[0] if (llm_refinement and isinstance(llm_refinement[0], dict)) else None
    elif not isinstance(llm_refinement, dict):
        llm_refinement = None

    if llm_refinement and llm_refinement.get("confirm_viable") is False:
        report = _build_no_solution_report(
            company_name=effective_company,
            directive=directive,
            substrate=substrate,
            challenge=challenge,
            domain=domain,
            regime=regime,
            reasons=[llm_refinement.get("executive_summary", "A revisão científica fundamentada não confirmou viabilidade prática.")],
            rejected_hypotheses=rejected_hypotheses,
            verified_papers=verified_papers,
            chem_hits=chem_hits,
            val_hits=val_hits,
            sources_audit=sources_audit,
            synthesis_mode=synthesis_mode,
            regulatory_screening=regulatory_screening,
            nist_thermochemistry=nist_thermochemistry,
            raw_papers=raw_papers,
            target_country=effective_country,
        )
        report = _sanitize_and_regenerate_report(
            report,
            regime=regime,
            domain=domain,
            substrate=substrate,
            challenge=challenge,
            directive=directive,
            val_hits=val_hits,
            lead_signals=effective_signals,
            regulatory_trigger=regulatory_trigger,
        )
        save_feasibility_report(lead_id, substrate, challenge, directive, report)
        return report

    if llm_refinement:
        notes_by_id = {n["id"]: n for n in llm_refinement.get("candidate_notes", []) if "id" in n}
        for c in candidates:
            if c["id"] in notes_by_id:
                note = notes_by_id[c["id"]]
                if note.get("chemical_rationale"):
                    c["chemical_formulation"]["summary"] = note["chemical_rationale"]
                if note.get("mechanical_rationale"):
                    c["mechanical_synergy"]["process_rationale"] = note["mechanical_rationale"]
                if note.get("why_this_mixture"):
                    c.setdefault("scientific_rationale", {})["why_this_mixture"] = note["why_this_mixture"]
                if note.get("why_these_tests"):
                    c.setdefault("scientific_rationale", {})["why_these_tests"] = note["why_these_tests"]

    top_candidate = candidates[0]
    first_test_std = (
        top_candidate["mechanical_synergy"]["recommended_astm_iso_tests"][0]["standard"]
        if top_candidate["mechanical_synergy"]["recommended_astm_iso_tests"]
        else "ISO / ASTM aplicável"
    )
    discovery_questions = sanitize_or_build_discovery_questions(
        llm_refinement.get("discovery_questions") if llm_refinement else None,
        substrate=substrate,
        directive=directive,
        regime=regime,
        first_test_std=first_test_std,
    )

    all_refs = []
    seen_dois = set()
    for c in candidates:
        for r in c["supporting_references"]:
            if r["doi"] not in seen_dois:
                seen_dois.add(r["doi"])
                all_refs.append(r)

    route_kind_label = "químico-mecânicas" if regime["requires_mechanics"] else "químico-analíticas/formulativas"
    val_label_short = "Mecânica" if regime["requires_mechanics"] else "Validação"

    top_cost_eval = top_candidate.get("cost_evaluation") or {}
    sector_regime_payload = {
        "sector_key": regime.get("sector_key", ""),
        "sector_name": regime.get("sector_name", "Domínio Industrial Geral"),
        "cost_unit": regime.get("cost_unit", "€/kg"),
        "requires_mechanics": regime.get("requires_mechanics", True),
        "mandatory_tests": regime.get("mandatory_tests", []),
    }
    report_regime_payload = {k: v for k, v in regime.items() if k != "process_rules"}
    effective_cost_unit = (
        regime.get("cost_unit")
        or (top_cost_eval.get("unit_cost") or {}).get("unit")
        or "€/kg"
    )
    project_tracks = _build_project_tracks(
        substrate=substrate,
        challenge=challenge,
        directive=directive,
        regime=regime,
        candidates=candidates,
        lead_signals=effective_signals,
        regulatory_trigger=regulatory_trigger,
        country=effective_country,
    )

    patent_fto_assessment = build_patent_fto_assessment(
        raw_papers,
        target_country=effective_country,
        target_company_name=effective_company,
        substrate=substrate,
        challenge=challenge,
        sector_name=regime.get("sector_name", ""),
        language="PT",
    )

    oi_exec_prefix = (
        f"DESAFIO PÚBLICO DE INOVAÇÃO ABERTA ATIVO ({open_innovation_context['title']} — "
        f"{open_innovation_context['source_name']}): Formulação direcionada diretamente ao chamamento público da empresa. "
        if open_innovation_context
        else ""
    )

    report = {
        "company": effective_company,
        "country": effective_country,
        "fiscal_framework": get_fiscal_framework(effective_country),
        "tax_incentive_rule": get_tax_incentive_rule(effective_country),
        "directive": directive,
        "substrate": substrate,
        "challenge": challenge,
        "open_innovation_context": open_innovation_context,
        "domain_detected": SUBSTRATE_PROFILES.get(domain, {}).get("label", "Domínio Industrial Geral"),
        "validation_regime": report_regime_payload,
        "sector_regime": sector_regime_payload,
        "cost_unit": effective_cost_unit,
        "project_tracks": project_tracks,
        "feasibility_status": "VIABLE_CANDIDATES",
        "synthesis_mode": synthesis_mode,
        "top_solution_probability": top_prob,
        "top_cost_tier": top_cost_eval.get("overall_cost_tier"),
        "top_cost_label": top_cost_eval.get("overall_cost_label"),
        "top_unit_cost_summary": (
            (top_cost_eval.get("unit_cost") or {}).get("display_text")
            if (top_cost_eval.get("unit_cost") or {}).get("display_text")
            and "patamar " not in str((top_cost_eval.get("unit_cost") or {}).get("display_text")).lower()
            else "Sob cotação"
        ),
        "executive_summary": (
            llm_refinement.get("executive_summary")
            if llm_refinement and llm_refinement.get("executive_summary")
            else (
                f"{oi_exec_prefix}Foram identificadas {len(candidates)} combinações {route_kind_label} viáveis sustentadas por "
                f"{len(verified_papers)} artigos verificados ({crossref_verified_count} DOIs confirmados via Crossref) "
                f"e {len(pubchem_map)} compostos validados no PubChem. Melhor rota: {top_prob}% de probabilidade "
                f"(Custo unitário estimado: {(top_cost_eval.get('unit_cost') or {}).get('display_text') or 'Sob cotação'})."
            )
        ),
        "quantitative_evidence": quant_metrics[:6],
        "candidate_solutions": candidates,
        "rejected_hypotheses": rejected_hypotheses,
        "gap_analysis": [],
        "sources_audit": sources_audit,
        "queries_executed": queries,
        "doi_references": all_refs[:6],
        "suggested_rtc_route": top_candidate["chemical_formulation"]["summary"] + f" | {val_label_short}: " + top_candidate["mechanical_synergy"]["process_rationale"],
        "discovery_questions": discovery_questions,
        "patent_fto_assessment": patent_fto_assessment,
        "fto_legal_disclaimer": patent_fto_assessment["legal_disclaimer"],
        "regulatory_screening": regulatory_screening,
        "nist_thermochemistry": nist_thermochemistry,
    }
    report = _sanitize_and_regenerate_report(
        report,
        regime=regime,
        domain=domain,
        substrate=substrate,
        challenge=challenge,
        directive=directive,
        val_hits=val_hits,
        lead_signals=effective_signals,
        regulatory_trigger=regulatory_trigger,
    )
    save_feasibility_report(lead_id, substrate, challenge, directive, report)
    return report


def _build_no_solution_report(
    company_name: str,
    directive: str,
    substrate: str,
    challenge: str,
    domain: str,
    regime: Dict[str, Any],
    reasons: List[str],
    rejected_hypotheses: List[Dict[str, Any]],
    verified_papers: List[Dict[str, Any]],
    chem_hits: Dict[str, List[Dict[str, Any]]],
    val_hits: Dict[str, List[Dict[str, Any]]],
    sources_audit: List[Dict[str, Any]],
    synthesis_mode: str,
    regulatory_screening: Optional[Dict[str, Any]] = None,
    nist_thermochemistry: Optional[Dict[str, Any]] = None,
    raw_papers: Optional[List[Dict[str, Any]]] = None,
    target_country: str = "PT",
) -> Dict[str, Any]:
    low = f"{substrate} {challenge}".lower()
    chem_desc_map = {k: pt_name for k, pt_name, _ in CHEMICAL_LEXICON}
    found_chems = [chem_desc_map.get(k, k) for k in list(chem_hits.keys())[:4]]

    # 1. Explicar objetivamente PORQUE nenhuma mistura química é viável
    mixture_parts = [
        f"Para o substrato '{substrate}' e desafio '{challenge[:140]}' ({directive}), o motor bloqueou a emissão de uma formulação comercial viável."
    ]
    if reasons:
        mixture_parts.append("Causas físico-químicas ou de evidência identificadas: " + " | ".join(reasons))
    if rejected_hypotheses:
        rej_txt = "; ".join(f"{r['candidate_title']} -> {r['reason']}" for r in rejected_hypotheses[:3])
        mixture_parts.append(f"Hipóteses químicas avaliadas e descartadas pelos filtros regulatórios/térmicos: {rej_txt}.")
    elif found_chems:
        mixture_parts.append(
            f"Compostos isolados detetados na literatura ({', '.join(found_chems)}) não atingem os requisitos simultâneos nem formam consenso experimental suficiente ({len(verified_papers)} artigo(s) relevantes)."
        )
    else:
        mixture_parts.append(
            f"A pesquisa multi-fonte ({len(verified_papers)} artigo(s) verificados) não encontrou agentes químicos seguros capazes de conciliar todos os requisitos sem violar leis termodinâmicas ou limites regulatórios."
        )

    # 2. Selecionar ensaios diagnósticos que COMPROVAM o limite / impossibilidade e explicar PORQUÊ
    diagnostic_tests: List[Dict[str, str]] = []
    if any(k in low for k in ["solúvel em água", "water-soluble", "dissolve"]) and any(k in low for k in ["wvtr", "barreira", "impermeável"]):
        diagnostic_tests.append({
            "standard": "ASTM F1249 + Ensaio de Dissolução Gravimétrica (20 °C)",
            "name": "Contraste Permeabilidade vs. Solubilidade",
            "purpose": "Demonstra experimentalmente a impossibilidade de manter barreira WVTR < 0,1 g/m²·dia numa matriz hidrofílica sem camada protetora.",
        })
    if re.search(r"(\d{3,4})\s*°?\s*c\b", low):
        diagnostic_tests.append({
            "standard": "TGA / DSC (Análise Termogravimétrica até 700 °C)",
            "name": "Perfil de Degradação Térmica e Pirólise",
            "purpose": "Identifica a temperatura exata de perda de massa/decomposição da matriz orgânica face à meta térmica pedida pelo cliente.",
        })
    if rejected_hypotheses:
        diagnostic_tests.append({
            "standard": "GC-MS / LC-MS Screening Regulatório",
            "name": "Rastreio de Substâncias Restritas (REACH / PPWR / ESPR)",
            "purpose": "Comprova ausência ou presença de bisfenóis, PFAS, isotiazolinonas ou microplásticos acima dos limiares legais.",
        })
    if not diagnostic_tests:
        diagnostic_tests = _select_relevant_tests(domain, regime, substrate, challenge, val_hits)

    test_names_txt = "; ".join(f"{t['standard']} ({t['name']})" for t in diagnostic_tests[:3])
    if regime["id"] == "chemical_analytical_bio" and not any("TGA" in t["standard"] or "F1249" in t["standard"] for t in diagnostic_tests):
        why_diag_tests = (
            f"Porquê estes ensaios de diagnóstico (sem ensaios mecânicos estruturais): Mesmo sem mistura viável, não faz sentido aplicar tração ou impacto mecânico a este sistema fluido/químico. "
            f"Recomendam-se apenas ensaios analíticos/funcionais de linha de base ({test_names_txt}) caso o cliente aceite ajustar os requisitos para um estudo exploratório TRL 1-2."
        )
    else:
        why_diag_tests = (
            f"Porquê estes ensaios de diagnóstico/mecânicos recomendados: Embora nenhuma formulação resolva todas as restrições em simultâneo, "
            f"os testes indicados ({test_names_txt}) servem para comprovar objetivamente em bancada o limite físico/térmico ou regulatório ao cliente "
            f"e definir qual o parâmetro a flexibilizar numa eventual fase exploratória (TRL 1-2)."
        )

    diagnostic_explanation = {
        "why_no_mixture_viable": " ".join(mixture_parts),
        "why_diagnostic_tests_suggested": why_diag_tests,
        "diagnostic_tests": diagnostic_tests[:4],
        "evaluated_compounds": found_chems,
    }

    sector_regime_payload = {
        "sector_key": regime.get("sector_key", ""),
        "sector_name": regime.get("sector_name", "Domínio Industrial Geral"),
        "cost_unit": regime.get("cost_unit", "€/kg"),
        "requires_mechanics": regime.get("requires_mechanics", True),
        "mandatory_tests": regime.get("mandatory_tests", []),
    }
    report_regime_payload = {k: v for k, v in regime.items() if k != "process_rules"}
    # Passar também open_innovation_context nos ramos NO_VIABLE_SOLUTION via _sanitize_and_regenerate_report
    report_out = {
        "company": company_name,
        "directive": directive,
        "substrate": substrate,
        "challenge": challenge,
        "open_innovation_context": None,
        "domain_detected": SUBSTRATE_PROFILES.get(domain, {}).get("label", "Domínio Não Mapeado / Caso Limite"),
        "validation_regime": report_regime_payload,
        "sector_regime": sector_regime_payload,
        "cost_unit": regime.get("cost_unit", "€/kg"),
        "project_tracks": [],
        "feasibility_status": "NO_VIABLE_SOLUTION",
        "synthesis_mode": synthesis_mode,
        "top_solution_probability": 0.0,
        "executive_summary": (
            "SEM SOLUÇÃO VIÁVEL VALIDADA: O motor científico bloqueou a emissão de hipóteses porque "
            "as fontes consultadas ou os limites termodinâmicos/regulatórios impedem uma solução segura e conforme."
        ),
        "no_solution_reason": " ".join(reasons),
        "diagnostic_explanation": diagnostic_explanation,
        "candidate_solutions": [],
        "rejected_hypotheses": rejected_hypotheses,
        "gap_analysis": reasons + [
            "Recomendação Science 351: Não prometer formulação ao cliente nesta fase; caso o cliente queira explorar o conceito, propor apenas estudo exploratório de viabilidade fundamental (TRL 1-2) com metas físicas reajustadas."
        ],
        "sources_audit": sources_audit,
        "doi_references": [
            {
                "title": p["title"],
                "doi": p["doi"],
                "url": p["url"],
                "year": p["year"],
                "venue": p["venue"],
                "source": p["source"],
                "citations": p["citations"],
                "peer_reviewed": p["peer_reviewed"],
                "doi_verified": p["doi_verified"],
                "domain_tag": p["domain_tag"],
            }
            for p in verified_papers[:4]
        ],
        "suggested_rtc_route": "BLOQUEADO PELO MOTOR ANTI-ALUCINAÇÃO: Nenhuma rota viável validada para os requisitos indicados.",
        "discovery_questions": [
            "Quais os requisitos físicos ou térmicos absolutos que podem ser flexibilizados para tornar o sistema termodinamicamente viável?",
            "O cliente aceita introduzir uma camada barreira ou tratamento superficial secundário em alternativa a um material único?",
            "Existe disponibilidade para financiar uma fase exploratória fundamental (TRL 1-2) antes de qualquer compromisso de formulação?",
        ],
        "patent_fto_assessment": build_patent_fto_assessment(
            raw_papers if raw_papers is not None else verified_papers,
            target_country=target_country,
            target_company_name=company_name,
            substrate=substrate,
            challenge=challenge,
            sector_name=regime.get("sector_name", ""),
            language="PT",
        ),
        "fto_legal_disclaimer": get_fto_legal_disclaimer("PT"),
        "regulatory_screening": regulatory_screening or {
            "active_filter_enabled": True,
            "providers": ["echa_reach", "efsa_openfoodtox"],
            "blocked_substances": [],
            "blocked_count": 0,
        },
        "nist_thermochemistry": nist_thermochemistry or {
            "provider": "nist_webbook",
            "source": NistWebbookConnector.SOURCE_NAME,
            "count": 0,
            "compounds": {},
        },
    }
    report_out["validation_coherence"] = validate_synthesis_coherence(report_out, regime)
    return report_out
