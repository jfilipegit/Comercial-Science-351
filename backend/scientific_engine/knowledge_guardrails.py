"""
Base de Salvaguardas Químicas, Mecânicas, Termodinâmicas e Regulatórias (Anti-Alucinação).
Impede substituições lamentáveis (regrettable substitution), incompatibilidades térmicas,
contaminação inter-setorial e emissão de hipóteses fisicamente impossíveis.
"""
import re
from typing import Any, Dict, List, Optional, Tuple

# Substâncias proibidas/restritas por contexto regulamentar (ECHA SVHC / REACH / PPWR / ESPR)
REGULATORY_EXCLUSIONS: Dict[str, Dict[str, Any]] = {
    "pfas_free": {
        "triggers": ["pfas", "pfos", "pfoa", "pfhxa", "fluor", "flúor", "ptfe", "ppwr", "contacto alimentar", "food contact"],
        "banned_terms": [
            "pfas", "pfoa", "pfos", "pfhxa", "ptfe", "pvdf", "fluoropolymer",
            "fluorosurfactant", "perfluoro", "polyfluoro", "fluoroalkyl", "c6 fluor", "c8 fluor"
        ],
        "reason": "Proibição de PFAS em embalagens de contacto alimentar e têxteis PFAS-free (PPWR Art. 5.º / ECHA).",
    },
    "bpa_ni": {
        "triggers": ["bpa", "bisfenol", "espr", "verniz", "epóxi", "epoxy", "folha-de-flandres", "alumínio", "can coating"],
        "banned_terms": [
            "bisphenol a", "bpa", "bisphenol s", "bps", "bisphenol f", "bpf",
            "badge", "diglycidyl ether of bisphenol"
        ],
        "reason": "Restrição a bisfenóis (BPA e substituições lamentáveis BPS/BPF) sob ESPR e EFSA.",
    },
    "voc_biocide_free": {
        "triggers": ["reach", "svhc", "cov", "voc", "biocida", "mit/bit", "isotiazolinona", "tinta", "solvente", "têxtil", "laminação"],
        "banned_terms": [
            "methylisothiazolinone", "mit", "benzisothiazolinone", "bit", "cmit",
            "toluene", "xylene", "benzene", "formaldehyde", "nmp", "dmf", "dimethylformamide"
        ],
        "reason": "Restrição REACH/ECHA a isotiazolinonas sensibilizantes, COVs aromáticos e solventes SVHC (DMF/NMP).",
    },
    "isocyanate_free": {
        "triggers": ["isocianato", "isocyanate", "poliuretano sintético", "bio-adesivo", "nipu", "têxtil", "laminação", "cortiça"],
        "banned_terms": [
            "mdi", "tdi", "hdi", "methylene diphenyl diisocyanate", "toluene diisocyanate", "diisocyanate"
        ],
        "reason": "Substituição obrigatória de isocianatos livres sujeitos a restrição REACH (Entrada 74).",
    },
    "microplastics_free": {
        "triggers": ["microplástico", "microplastic", "cosmétic", "detergente", "esfoliante", "microbead", "entrada 78", "entry 78", "cae 204"],
        "banned_terms": [
            "polyethylene microbead", "polypropylene microbead", "polymethyl methacrylate", "pmma microbead",
            "nylon-12", "polyurethane microbead", "polyquaternium insoluble",
            "d4", "d5", "d6", "octamethylcyclotetrasiloxane", "decamethylcyclopentasiloxane", "dodecamethylcyclohexasiloxane",
        ],
        "reason": "Proibição europeia de microplásticos sintéticos (REACH Entrada 78 / Reg. UE 2023/2055) e siloxanos D4/D5/D6.",
    },
}

# Blacklist de fragmentos genéricos / stopwords inglesas proibidos no extrator químico (Lit-Synth)
BANNED_CHEMICAL_TERMS = frozenset({
    "the oil",
    "and oil",
    "from oil",
    "in oil",
    "with oil",
    "of oil",
    "to oil",
    "by oil",
    "for oil",
    "as oil",
    "or oil",
    "using oil",
    "and cellulose",
    "using cellulose",
    "from cellulose",
    "in cellulose",
    "with cellulose",
    "the cellulose",
    "of cellulose",
    "amino acid",
    "fatty acid",
    "ultimate tensile strength",
    "tensile strength",
})

BANNED_CHEMICAL_PREFIXES = (
    "the ", "and ", "from ", "in ", "with ", "using ", "of ", "to ", "by ", "for ", "as ", "or ", "an ",
)


def is_banned_chemical_name(name: str) -> bool:
    """Devolve True se o nome de composto for um fragmento genérico/stopword proibido no extrator químico."""
    if not name:
        return True
    cleaned = re.sub(r"\s+", " ", str(name)).strip().lower()
    if not cleaned or len(cleaned) < 3:
        return True
    if cleaned in BANNED_CHEMICAL_TERMS:
        return True
    if any(term in cleaned for term in (
        "ultimate tensile strength",
        "the oil",
        "and oil",
        "from oil",
        "in oil",
        "with oil",
        "and cellulose",
        "using cellulose",
        "from cellulose",
        "amino acid",
        "fatty acid",
    )):
        return True
    if any(cleaned.startswith(pref) for pref in BANNED_CHEMICAL_PREFIXES):
        return True
    return False

# Limites térmicos aproximados de degradação (°C) de aditivos/biopolímeros comuns
CHEMICAL_THERMAL_LIMITS: Dict[str, Tuple[float, str]] = {
    "chitosan": (220.0, "Degradação térmica do quitosano inicia-se perto de 220 °C (inadequado para extrusão em fundido >200 °C; usar em coating pós-extrusão)."),
    "starch": (210.0, "Amido termoplástico degrada-se acima de 200-210 °C em extrusão aberta sem plastificação controlada."),
    "sodium alginate": (200.0, "Alginato sofre despolimerização térmica perto de 200 °C."),
    "citric acid": (175.0, "Ácido cítrico funde a 153 °C e decompõe-se acima de 175 °C (usar apenas em cura aquosa <160 °C ou sais modificados)."),
    "carnauba wax": (245.0, "Cera de carnaúba funde a ~83 °C e volatiliza/oxida acima de 240 °C."),
    "beeswax": (220.0, "Cera de abelha tem estabilidade térmica limitada (<220 °C)."),
    "epoxidized soybean oil": (285.0, "Óleo de soja epoxidado (ESBO) estável até ~280-290 °C."),
    "maleic anhydride": (300.0, "Poliolefinas enxertadas com anidrido maleico (PE-g-MAH / PP-g-MAH) estáveis na janela de extrusão (190-260 °C)."),
    "montmorillonite": (550.0, "Argila lamelar (MMT) inorgânica estável termicamente (>500 °C)."),
    "kaolin": (800.0, "Caulinite/argila mineral inorgânica altamente termoestável."),
    "silicon dioxide": (1000.0, "Sílica amorfa (SiO2) termicamente estável; carga reforçante padrão em borrachas/solas e redes sol-gel."),
    "tetraethoxysilane": (350.0, "Precursor sol-gel TEOS cura e forma rede siloxano termoestável."),
    "polyvinyl alcohol": (200.0, "PVOH sofre degradação térmica acima de 200-220 °C em extrusão em fundido (adequado para coating pós-extrusão ou co-extrusão controlada)."),
    "lignin": (250.0, "Lignina Kraft/organosolv inicia decomposição gradual acima de 240-260 °C."),
    "tannic acid": (210.0, "Ácido tânico degrada-se acima de ~205-215 °C."),
    "zinc oxide": (1000.0, "Óxido de zinco (ZnO) mineral altamente estável; aplicável como agente antimicrobiano/UV."),
    "sorbitol": (220.0, "Sorbitol como plastificante tem limite próximo de 220 °C."),
    "glycerol": (210.0, "Glicerol volatiliza perto do ponto de ebulição (290 °C) mas pode gerar bolhas acima de 200 °C em extrusão aberta."),
}

# ==============================================================================
# MATRIZ OBRIGATÓRIA DE REGIME CIENTÍFICO POR 8 SETORES / SUBSTRATOS (HARD ROUTING)
# ==============================================================================
SECTOR_REGIMES: Dict[str, Dict[str, Any]] = {
    "sector_1_paper_board": {
        "sector_key": "sector_1_paper_board",
        "sector_number": "1",
        "sector_name": "Papel & Cartão",
        "cae": "17",
        "cae_prefixes": ["17"],
        "domain": "cellulose_paper",
        "validation_regime_id": "surface_barrier",
        "requires_mechanics": False,
        "cost_unit": "€/m² de papel/cartão revestido",
        "cost_unit_short": "€/m² papel/cartão",
        "processing_temp_c": (80.0, 140.0),
        "mandatory_tests": [
            {"standard": "TAPPI T559 (Kit Test)", "name": "Resistência a Óleos e Gorduras (Kit Test)", "purpose": "Validar desempenho lipofóbico PFAS-free em papel/cartão."},
            {"standard": "Cobb60 (ISO 535)", "name": "Absorção Superficial de Água (Cobb60)", "purpose": "Quantificar resistência à absorção de água durante 60 s."},
            {"standard": "ASTM F1249 / ASTM D3985", "name": "Permeabilidade WVTR e OTR", "purpose": "Medir taxa de transmissão de vapor de água e oxigénio após vinco."},
            {"standard": "ASTM D1922 / MIT Fold", "name": "Resistência ao Rasgo & Dobra (MIT Fold)", "purpose": "Garantir que o revestimento barreira não fissura nas linhas de dobragem e vincagem."},
            {"standard": "PTS-RH 021 / CEPI", "name": "Ensaio de Repulpabilidade e Reciclabilidade", "purpose": "Confirmar dispersibilidade das fibras celulósicas em circuito de reciclagem de papel."},
        ],
        "blocked_literature_terms": [],
        "preferred_chemistry": [
            "dispersões aquosas celulósicas PFAS-free",
            "biopolímeros filmogénicos (quitosano/PVOH/CMC) reticulados",
            "argilas lamelares (caulinite/montmorilonite)",
            "ceras vegetais naturais",
        ],
        "process_rules": {
            "allow_paper_food_packaging_unit": True,
            "allow_amorphous_silica": True,
            "curing_mode": "drying_cylinder_80_140C",
        },
    },
    "sector_2_textiles": {
        "sector_key": "sector_2_textiles",
        "sector_number": "2",
        "sector_name": "Têxteis Funcionais & Laminação Automóvel/Calçado",
        "cae": "13",
        "cae_prefixes": ["13"],
        "domain": "functional_textiles",
        "validation_regime_id": "structural_mechanical",
        "requires_mechanics": True,
        "cost_unit": "€/m² de têxtil revestido ou €/kg de formulação/adesivo",
        "cost_unit_short": "€/m² têxtil | €/kg adesivo",
        "processing_temp_c": (110.0, 180.0),
        "mandatory_tests": [
            {"standard": "ISO 2411 / SATRA TM411", "name": "Peel Strength (Adesão Interfacial de Laminados)", "purpose": "Validar resistência à descolagem entre têxtil, espuma/PU e substratos automóveis ou de calçado."},
            {"standard": "ISO 12947 (Martindale)", "name": "Abrasão Martindale e Libertação de Microfibras", "purpose": "Quantificar durabilidade superficial ao desgaste em estofos automóveis, calçado e têxteis técnicos."},
            {"standard": "ISO 6330", "name": "Lavagem Doméstica/Industrial e Retenção Funcional", "purpose": "Avaliar estabilidade do acabamento e adesão após ciclos normalizados de lavagem."},
            {"standard": "ISO 1419 (Tropical / Envelhecimento Térmico)", "name": "Envelhecimento Térmico e Resistência à Hidrólise", "purpose": "Garantir integridade do bio-PU ou adesivo sem delaminação sob calor e humidade."},
            {"standard": "VDA 278", "name": "Emissões COV e Fogging Automóvel", "purpose": "Certificar baixas emissões orgânicas voláteis e condensáveis (sem DMF/isocianatos livres)."},
        ],
        "blocked_literature_terms": [
            "paper food packaging", "food packaging paper", "tappi t559", "cobb60", "kit test",
            "€/m² de papel", "embalagem alimentar de papel", "ceras alimentares de papel",
            "repulpabilidade", "takeaway paper",
        ],
        "preferred_chemistry": [
            "dispersões bio-PU aquosas sem DMF nem isocianatos livres",
            "acabamentos DWR PFAS-free (ceras vegetais/siloxanos dendriméricos)",
            "adesivos termoplásticos monomaterial recicláveis (TPU/co-PES/co-PA)",
            "deslaminação química/seletiva de desperdícios multimaterial PET/PU",
        ],
        "process_rules": {
            "allow_paper_food_packaging_unit": False,
            "allow_amorphous_silica": True,
            "ban_dmf_and_isocyanates": True,
            "curing_mode": "pad_dry_cure_lamination",
        },
    },
    "sector_3_plastics_packaging": {
        "sector_key": "sector_3_plastics_packaging",
        "sector_number": "3",
        "sector_name": "Embalagens & Plásticos",
        "cae": "222",
        "cae_prefixes": ["222"],
        "domain": "rpet_polyolefin",
        "validation_regime_id": "structural_mechanical",
        "requires_mechanics": True,
        "cost_unit": "€/kg de composto ou filme",
        "cost_unit_short": "€/kg composto/filme",
        "processing_temp_c": (185.0, 280.0),
        "mandatory_tests": [
            {"standard": "ASTM D638 / ASTM D882 / ISO 527", "name": "Tração Uniaxial (Compostos Rígidos & Filmes MD/TD)", "purpose": "Validar módulo elástico, tensão de cedência e alongamento à rutura após incorporação de PCR/MDO."},
            {"standard": "ISO 180 / ASTM D1709", "name": "Impacto Izod / Dart Drop", "purpose": "Detetar fragilização por degradação de cadeia ou imiscibilidade de fases."},
            {"standard": "ISO 1133 (ASTM D1238)", "name": "Índice de Fluidez (MFI)", "purpose": "Controlar viscosidade de fusão para estabilidade de extrusão, sopro e injeção."},
            {"standard": "ASTM F88 / ASTM F904", "name": "Força de Selagem Térmica (Heat Seal)", "purpose": "Assegurar soldabilidade em linha de enchimento sem delaminação de camadas."},
            {"standard": "ASTM D3985 / ASTM F1249", "name": "Permeabilidade OTR e WVTR", "purpose": "Confirmar barreira a oxigénio e vapor de água da estrutura polimérica ou coating pós-extrusão."},
        ],
        "blocked_literature_terms": [
            "€/m² de papel", "tappi t559", "cobb60", "kit test", "repulpabilidade",
        ],
        "preferred_chemistry": [
            "extensores de cadeia epoxidados (GMA/ESBO) e compatibilizantes PE-g-MAH/PP-g-MAH em extrusão em fundido (>200 °C)",
            "revestimentos barreira pós-extrusão (PVOH/quitosano/SiOx) aplicados offline (<140 °C)",
            "estruturas monomaterial MDO-PE / PP recicláveis",
        ],
        "process_rules": {
            "allow_paper_food_packaging_unit": False,
            "allow_amorphous_silica": True,
            "distinguish_melt_extrusion_vs_coating": True,
            "melt_extrusion_threshold_c": 200.0,
            "melt_sensitive_polymers": [
                "polyvinyl alcohol", "pvoh", "chitosan", "quitosano",
                "starch", "amido", "sodium alginate", "alginato",
            ],
        },
    },
    "sector_4_footwear_rubber": {
        "sector_key": "sector_4_footwear_rubber",
        "sector_number": "4",
        "sector_name": "Calçado, Solas & Borrachas Técnicas",
        "cae": "15 / 221",
        "cae_prefixes": ["15", "221"],
        "domain": "footwear_rubber",
        "validation_regime_id": "structural_mechanical",
        "requires_mechanics": True,
        "cost_unit": "€/kg de composto elastomérico ou adesivo",
        "cost_unit_short": "€/kg composto/adesivo",
        "processing_temp_c": (130.0, 195.0),
        "mandatory_tests": [
            {"standard": "SATRA TM411 / ISO 17708", "name": "Força de Descolagem Sola-Corte (Peel Strength)", "purpose": "Validar aderência de adesivos aquosos/bio-based livres de solventes aromáticos e isocianatos."},
            {"standard": "ISO 4649 (DIN Abrasão)", "name": "Abrasão DIN de Elastómeros", "purpose": "Garantir durabilidade ao desgaste de solas com borracha reciclada, bio-TPU ou cargas de sílica."},
            {"standard": "ISO 20344 / ASTM D1052 (Ross Flex)", "name": "Resistência à Flexão Contínua (Ross Flex)", "purpose": "Prevenir fissuração da sola sob flexão repetida e baixa temperatura."},
            {"standard": "ASTM D2240 / ISO 7619", "name": "Dureza Shore A / D", "purpose": "Assegurar conforto mecânico, rigidez e retorno elástico conforme especificação."},
        ],
        "blocked_literature_terms": [
            "€/m² de papel", "tappi t559", "cobb60", "kit test", "food packaging", "repulpabilidade",
        ],
        "preferred_chemistry": [
            "sílica amorfa precipitada (SiO2) funcionalizada com silanos (carga reforçante segura em borrachas/solas)",
            "elastómeros bio-TPU / borracha natural / borracha vulcanizada reciclada",
            "dispersões aquosas de poliuretano/bio-poliéster para colagem sola-corte sem solventes",
        ],
        "process_rules": {
            "allow_paper_food_packaging_unit": False,
            "allow_amorphous_silica": True,
            "exempt_cmr_agents": ["silicon dioxide", "silica", "amorphous silica", "sio2", "sílica", "sílica amorfa"],
        },
    },
    "sector_5_coatings_resins_adhesives": {
        "sector_key": "sector_5_coatings_resins_adhesives",
        "sector_number": "5",
        "sector_name": "Tintas, Vernizes, Resinas & Adesivos",
        "cae": "201 / 203 / 205",
        "cae_prefixes": ["201", "203", "205"],
        "domain": "resins_paints",
        "validation_regime_id": "chemical_analytical_bio",
        "requires_mechanics": False,
        "cost_unit": "€/L de tinta/verniz ou €/kg de resina/adesivo",
        "cost_unit_short": "€/L tinta | €/kg resina",
        "processing_temp_c": (20.0, 160.0),
        "mandatory_tests": [
            {"standard": "ASTM D4287 / ISO 3219", "name": "Reologia Brookfield e Viscosidade Rotacional", "purpose": "Assegurar perfil tixotrópico, estabilidade em lata e nivelamento após substituição de solventes."},
            {"standard": "ISO 11890 (GC-MS)", "name": "Teor de COV e Emissões Voláteis", "purpose": "Certificar ausência de solventes aromáticos e conformidade com limites de emissão COV."},
            {"standard": "ISO 22196 / ASTM D2574", "name": "Preservação In-Can sem MIT/BIT", "purpose": "Confirmar estabilidade microbiológica em lata sem isotiazolinonas sensibilizantes."},
            {"standard": "ASTM D3359", "name": "Adesão Cross-Hatch (Corte em Grelha)", "purpose": "Verificar ancoragem da película ao substrato (cura ambiente vs estufa industrial)."},
        ],
        "blocked_literature_terms": [
            "€/m² de papel", "tappi t559", "cobb60", "kit test", "food packaging", "repulpabilidade",
        ],
        "preferred_chemistry": [
            "resinas alquídicas/acrílicas aquosas bio-baseadas de cura ambiente",
            "preservação in-can mineral/polifenólica livre de MIT/BIT",
            "poliésteres BPA-NI e silanos híbridos para cura em estufa industrial (apenas metal/latas)",
        ],
        "process_rules": {
            "allow_paper_food_packaging_unit": False,
            "allow_amorphous_silica": True,
            "distinguish_ambient_vs_oven_cure": True,
            "no_190c_bake_substrates": [
                "madeira", "wood", "arquitetónic", "architectural", "parede",
                "decorativ", "termossensível", "thermosensitive", "fachada",
            ],
        },
    },
    "sector_6_cosmetics_detergents": {
        "sector_key": "sector_6_cosmetics_detergents",
        "sector_number": "6",
        "sector_name": "Cosmética & Detergentes",
        "cae": "204",
        "cae_prefixes": ["204"],
        "domain": "cosmetics_detergents",
        "validation_regime_id": "chemical_analytical_bio",
        "requires_mechanics": False,
        "cost_unit": "€/L ou €/kg de produto formulado",
        "cost_unit_short": "€/L ou €/kg produto",
        "processing_temp_c": (20.0, 85.0),
        "mandatory_tests": [
            {"standard": "ASTM D4287 / Brookfield", "name": "Reologia Brookfield e Tensão de Cedência", "purpose": "Validar textura, viscosidade e suspensão de ativos sem microplásticos acrílicos."},
            {"standard": "40 °C / 75% RH (Estabilidade Acelerada)", "name": "Estabilidade Acelerada de Emulsão/Formulação", "purpose": "Confirmar ausência de separação de fases, coalescência ou variação de pH."},
            {"standard": "OECD 301B", "name": "Biodegradabilidade Pronta", "purpose": "Comprovar biodegradabilidade aeróbia de tensioativos e espessantes naturais."},
            {"standard": "ISO 11930", "name": "Teste de Desafio Conservante (Challenge Test)", "purpose": "Provar proteção microbiológica eficaz sem MIT/BIT nem ingredientes H360/H361/H370/H372."},
            {"standard": "REACH Anexo XVII Entrada 78", "name": "Conformidade Zero Microplásticos Acrílicos & D4/D5/D6", "purpose": "Garantir ausência total de microesferas/espessantes acrílicos sintéticos e siloxanos cíclicos D4/D5/D6."},
        ],
        "blocked_literature_terms": [
            "€/m² de papel", "tappi t559", "cobb60", "kit test", "food packaging", "repulpabilidade",
            "d4", "d5", "d6", "octamethylcyclotetrasiloxane", "decamethylcyclopentasiloxane", "dodecamethylcyclohexasiloxane",
            "polyethylene microbead", "pmma microbead", "microplástico acrílico",
        ],
        "preferred_chemistry": [
            "tensioativos bio-baseados (APG, ramnolípidos, soforolípidos)",
            "modificadores reológicos polissacarídicos (goma xantana, alginato, celulose micro/nanofibrilada)",
            "conservantes cosméticos suaves sem toxicidade reprodutiva/sistémica (zero H360/H361/H370/H372)",
        ],
        "process_rules": {
            "allow_paper_food_packaging_unit": False,
            "allow_amorphous_silica": True,
            "block_ghs_danger_h_codes": ["H360", "H361", "H370", "H372"],
            "ban_cyclic_siloxanes": ["d4", "d5", "d6", "cyclotetrasiloxane", "cyclopentasiloxane", "cyclohexasiloxane"],
            "ban_acrylic_microplastics": True,
        },
    },
    "sector_7_cork_forest": {
        "sector_key": "sector_7_cork_forest",
        "sector_number": "7",
        "sector_name": "Cortiça & Compósitos Florestais",
        "cae": "1629",
        "cae_prefixes": ["1629", "162"],
        "domain": "cork_composites",
        "validation_regime_id": "structural_mechanical",
        "requires_mechanics": True,
        "cost_unit": "€/kg de aglomerado/ligante ou €/m² de revestimento",
        "cost_unit_short": "€/kg ligante | €/m²",
        "processing_temp_c": (100.0, 175.0),
        "mandatory_tests": [
            {"standard": "ISO 7322", "name": "Compressibilidade e Recuperação Elástica", "purpose": "Garantir comportamento viscoelástico da cortiça com bio-ligantes sem isocianatos."},
            {"standard": "Abrasão Taber (ASTM D4060 / ISO 5470)", "name": "Resistência à Abrasão Taber", "purpose": "Validar resistência ao desgaste em pavimentos, revestimentos de cortiça e compósitos florestais."},
            {"standard": "EN 717-1 / ISO 16000", "name": "Emissões de Formaldeído e COVs", "purpose": "Certificar baixas emissões interiores sem resinas ureia-formaldeído."},
            {"standard": "ISO 20752 (Análise TCA)", "name": "Neutralidade Sensorial e Controlo de TCA", "purpose": "Assegurar ausência de tricloroanisol (TCA) e desvios organoléticos em aplicações enológicas."},
        ],
        "blocked_literature_terms": [
            "€/m² de papel", "tappi t559", "cobb60", "kit test", "food packaging", "repulpabilidade",
        ],
        "preferred_chemistry": [
            "poliuretanos não-isocianatos (NIPU) baseados em carbonatos cíclicos + aminas bio-baseadas",
            "ligantes naturais de taninos, lignina e ácidos policarboxílicos",
            "acabamentos aquosos zero-formaldeído de baixa emissão COV",
        ],
        "process_rules": {
            "allow_paper_food_packaging_unit": False,
            "allow_amorphous_silica": True,
        },
    },
    "sector_8a_agrofood_ingredients": {
        "sector_key": "sector_8a_agrofood_ingredients",
        "sector_number": "8a",
        "sector_name": "Agroalimentar & Valorização de Subprodutos (Ingredientes)",
        "cae": "10 / 11",
        "cae_prefixes": ["10", "11"],
        "domain": "agrofood_ingredients",
        "validation_regime_id": "chemical_analytical_bio",
        "requires_mechanics": False,
        "cost_unit": "€/kg de extrato/ingrediente",
        "cost_unit_short": "€/kg extrato/ingrediente",
        "processing_temp_c": (20.0, 110.0),
        "mandatory_tests": [
            {"standard": "Rendimento de Extração (% m/m)", "name": "Rendimento de Extração e Balanço de Massa", "purpose": "Quantificar recuperação de bioativos/ingredientes a partir de subprodutos agroalimentares."},
            {"standard": "HPLC / GC-MS", "name": "Pureza Química e Perfil Analítico", "purpose": "Caracterizar frações bioativas (polifenóis, pectinas, proteínas) e ausência de resíduos solventes."},
            {"standard": "ASTM D4287 / Estabilidade de Emulsão", "name": "Estabilidade de Emulsão e Reologia", "purpose": "Validar desempenho funcional como espessante, emulsionante ou conservante natural."},
            {"standard": "EFSA / Grau Alimentar", "name": "Conformidade Regulamentar EFSA", "purpose": "Avaliar enquadramento Novel Food / aditivo alimentar seguro."},
        ],
        "blocked_literature_terms": [
            "€/m² de papel", "tappi t559", "cobb60", "kit test", "repulpabilidade",
        ],
        "preferred_chemistry": [
            "extração verde aquosa/enzimática de subprodutos agroalimentares",
            "pectinas, polifenóis, proteínas vegetais e fibras funcionais",
        ],
        "process_rules": {
            "allow_paper_food_packaging_unit": False,
            "allow_amorphous_silica": True,
        },
    },
    "sector_8b_food_packaging": {
        "sector_key": "sector_8b_food_packaging",
        "sector_number": "8b",
        "sector_name": "Agroalimentar — Embalagem Alimentar",
        "cae": "10 / 11 (Embalagem)",
        "cae_prefixes": ["10", "11"],
        "domain": "agrofood_packaging",
        "validation_regime_id": "surface_barrier",
        "requires_mechanics": False,
        "cost_unit": "€/m² ou €/kg",
        "cost_unit_short": "€/m² ou €/kg",
        "processing_temp_c": (60.0, 160.0),
        "mandatory_tests": [
            {"standard": "Reg. (UE) 1935/2004 e 10/2011", "name": "Conformidade de Contacto Alimentar", "purpose": "Garantir conformidade de materiais e revestimentos em contacto direto com géneros alimentícios."},
            {"standard": "ASTM D3985 / ASTM F1249", "name": "Permeabilidade OTR e WVTR", "purpose": "Medir barreira a oxigénio e vapor de água para conservação alimentar."},
            {"standard": "EN 1186 / EN 13130", "name": "Migração Global e Específica", "purpose": "Quantificar transferência para simulantes alimentares dentro dos limites legais UE."},
        ],
        "blocked_literature_terms": [],
        "preferred_chemistry": [
            "revestimentos barreira certificados para contacto alimentar (Reg. UE 1935/2004 e 10/2011)",
            "soluções PFAS-free e BPA-NI aprovadas em simulantes alimentares",
        ],
        "process_rules": {
            "allow_paper_food_packaging_unit": True,
            "allow_amorphous_silica": True,
        },
    },
    "sector_9_automotive_polymers": {
        "sector_key": "sector_9_automotive_polymers",
        "sector_number": "9",
        "sector_name": "Polímeros & Compósitos Automóvel",
        "cae": "2932",
        "cae_prefixes": ["29", "293", "291"],
        "domain": "automotive_polymers",
        "validation_regime_id": "structural_mechanical",
        "requires_mechanics": True,
        "cost_unit": "€/kg de composto ou peça técnica automóvel",
        "cost_unit_short": "€/kg composto/peça",
        "processing_temp_c": (190.0, 290.0),
        "mandatory_tests": [
            {"standard": "VDA 278", "name": "Emissões Orgânicas Voláteis e Fogging (VDA 278)", "purpose": "Quantificar VOC e FOG em polímeros, espumas e compósitos para interior automóvel (ELV/OEM)."},
            {"standard": "ISO 527 / ASTM D638", "name": "Ensaio de Tração (Resistência e Alongamento)", "purpose": "Validar desempenho estrutural de reciclados técnicos PP/PA/PU em componentes automóveis."},
            {"standard": "ISO 179 (Charpy) / ISO 180 (Izod)", "name": "Resistência ao Impacto Charpy/Izod", "purpose": "Garantir tenacidade ao impacto em para-choques, painéis e peças técnicas sob carga dinâmica."},
            {"standard": "ISO 188 / ISO 11357", "name": "Envelhecimento Térmico e Estabilidade Oxidativa", "purpose": "Confirmar retenção de propriedades mecânicas após ciclos de envelhecimento térmico sob capot/habitáculo."},
            {"standard": "ISO 1133 / ISO 1183", "name": "Índice de Fluidez (MFI) e Densidade", "purpose": "Controlar processabilidade em moldagem por injeção/extrusão e conformidade com reciclados técnicos ELV."},
        ],
        "blocked_literature_terms": [
            "paper food packaging", "food packaging paper", "tappi t559", "cobb60", "kit test",
            "€/m² de papel", "embalagem alimentar de papel", "repulpabilidade", "cosmetic", "shampoo",
        ],
        "preferred_chemistry": [
            "reciclados técnicos PP/PA/PU compatibilizados (PP-g-MAH / elastómeros POE)",
            "extensores de cadeia epoxídicos (GMA) e estabilizantes termo-oxidativos",
            "cargas minerais e fibras naturais/vidro para aligeiramento (lightweight)",
            "espumas de PU e sistemas livres de isocianatos/VOCs críticos (VDA 278)",
        ],
        "process_rules": {
            "allow_paper_food_packaging_unit": False,
            "allow_amorphous_silica": True,
            "process_mode": "melt_extrusion_injection",
        },
    },
}

# Perfis de substrato: janela térmica de processamento, regime de validação e ensaios normalizados
SUBSTRATE_PROFILES: Dict[str, Dict[str, Any]] = {
    "rpet_polyolefin": {
        "keywords": ["rpet", "pet", "hdpe", "pp", "polipropileno", "poliolefina", "polyolefin", "embalagens de plástico rígido", "polímero reciclado", "pcr", "plástico"],
        "label": "Polímeros Rígidos & Embalagens Plásticas (rPET / HDPE / PP)",
        "sector_key": "sector_3_plastics_packaging",
        "validation_regime": "structural_mechanical",
        "processing_temp_c": (210.0, 280.0),
        "mechanical_tests": [
            {"standard": "ASTM D638 / ASTM D882 / ISO 527", "name": "Ensaio de Tração Uniaxial", "purpose": "Validar retenção de módulo elástico, tensão de cedência e alongamento à rutura após incorporação de >50% PCR."},
            {"standard": "ISO 180 / ASTM D256 / ASTM D1709", "name": "Resistência ao Impacto Izod / Dart Drop", "purpose": "Detetar fragilização por degradação de cadeia ou imiscibilidade de fases no reciclado."},
            {"standard": "ISO 1133 / ASTM D1238", "name": "Índice de Fluidez (MFI) e Reologia Capilar", "purpose": "Controlar viscosidade de fusão para estabilidade de moldagem por extrusão/injeção/sopro."},
            {"standard": "ASTM F88 / ASTM D3985 / ASTM F1249", "name": "Força de Selagem Térmica (Heat Seal) & OTR/WVTR", "purpose": "Confirmar soldabilidade térmica e manutenção da barreira a oxigénio e vapor de água."},
        ],
    },
    "cellulose_paper": {
        "keywords": ["celul", "papel", "cartão", "paper", "cardboard", "fibras celulósicas", "takeaway"],
        "label": "Substratos Celulósicos (Papel & Cartão)",
        "sector_key": "sector_1_paper_board",
        "validation_regime": "surface_barrier",
        "processing_temp_c": (80.0, 140.0),
        "mechanical_tests": [
            {"standard": "TAPPI T559 (Kit Test) / Cobb60 (ISO 535)", "name": "Resistência a Óleos, Gorduras e Absorção de Água", "purpose": "Validar desempenho lipofóbico e hidrofóbico equivalente a PFAS em contacto alimentar."},
            {"standard": "ASTM F1249 / ASTM D3985", "name": "Barreira WVTR e OTR", "purpose": "Medir taxa de transmissão de vapor de água e oxigénio após vinco (creasing test)."},
            {"standard": "ASTM D1922 / MIT Fold / ISO 1974", "name": "Resistência ao Rasgo (Elmendorf) & Dobra (MIT Fold)", "purpose": "Garantir que o revestimento barreira não fissura nas linhas de dobragem e vincagem da embalagem."},
            {"standard": "PTS-RH 021 / CEPI", "name": "Repulpabilidade e Reciclabilidade em Circuito Papel", "purpose": "Confirmar desintegração da folha revestida sem rejeitos nem perda de fibra."},
        ],
    },
    "flexible_film_mdo": {
        "keywords": [
            "filme", "filmes", "film", "saco", "sacos", "bolsa", "bolsas", "bobina", "bobinas",
            "multicamada", "mdo", "mdo-pe", "evoh", "flexível", "flexíveis", "flexible",
            "ldpe", "rldpe", "lldpe", "bioplástico", "bioplásticos", "compostável", "compostáveis",
        ],
        "label": "Filmes Flexíveis & Poliolefinas (rLDPE / Bioplásticos)",
        "sector_key": "sector_3_plastics_packaging",
        "validation_regime": "structural_mechanical",
        "processing_temp_c": (180.0, 240.0),
        "mechanical_tests": [
            {"standard": "ASTM D882 / ISO 527", "name": "Propriedades de Tração de Filmes Finos (MD / TD)", "purpose": "Quantificar ganho de módulo e rigidez na direção da máquina (MDO) e evitar rasgo longitudinal."},
            {"standard": "ASTM D1709 / ISO 180", "name": "Impacto por Dardo em Queda Livre (Dart Drop)", "purpose": "Avaliar tenacidade biaxial após estiramento MDO."},
            {"standard": "ASTM F88 / ASTM F904", "name": "Força de Selagem Térmica (Heat Seal) & Delaminação", "purpose": "Assegurar soldabilidade em linha de enchimento sem delaminação de camadas barreira."},
            {"standard": "ISO 1133 / ASTM D3985 / ASTM F1249", "name": "MFI & Barreira OTR/WVTR", "purpose": "Confirmar processabilidade em extrusão/coating pós-extrusão e barreira a gases."},
        ],
    },
    "metal_can_coating": {
        "keywords": ["folha-de-flandres", "alumínio", "tinplate", "aluminum", "verniz interno", "aeross", "can coating", "lata"],
        "label": "Substratos Metálicos com Verniz Interno (BPA-NI)",
        "sector_key": "sector_5_coatings_resins_adhesives",
        "validation_regime": "structural_mechanical",
        "processing_temp_c": (170.0, 215.0),
        "mechanical_tests": [
            {"standard": "ASTM D2794 / Wedge Bend (ECCA T7)", "name": "Deformação por Impacto e Dobragem em Cunha", "purpose": "Verificar que o verniz BPA-NI não fissura nem delamina durante a estampagem/repuxo da lata."},
            {"standard": "ASTM D5402 / ISO 11890", "name": "Resistência a Solventes (Cura Estufa) & COV", "purpose": "Confirmar grau de reticulação da rede polimérica após estufagem industrial."},
            {"standard": "ASTM B117 / EIS (Impedância Eletroquímica)", "name": "Resistência à Corrosão e Porosidade (Enamel Rater)", "purpose": "Validar proteção contra meios agressivos (ácidos/aerossóis) sem microfissuras."},
            {"standard": "ASTM D3359", "name": "Adesão Cross-Hatch Pós-Esterilização", "purpose": "Testar aderência do revestimento após choque térmico e vapor pressurizado."},
        ],
    },
    "glass_coating": {
        "keywords": ["vidro", "glass", "sodo-cálcico", "garrafa", "lightweighting"],
        "label": "Vidro de Embalagem (Hot/Cold-End Coating)",
        "sector_key": "sector_3_plastics_packaging",
        "validation_regime": "structural_mechanical",
        "processing_temp_c": (90.0, 550.0),
        "mechanical_tests": [
            {"standard": "ASTM C147 / ISO 7458", "name": "Resistência à Pressão Hidrostática Interna", "purpose": "Confirmar suporte mecânico após redução de espessura da parede da garrafa."},
            {"standard": "ASTM C149 / AGR Line Simulator", "name": "Resistência ao Risco (Scratch) e Coeficiente de Atrito", "purpose": "Evitar microfissuras por contacto vidro-vidro nas linhas de engarrafamento rápidas."},
            {"standard": "ASTM C148 / Impacto Pendular", "name": "Resistência ao Impacto Mecânico e Choque Térmico", "purpose": "Validar ganho de tenacidade superficial conferido pelo revestimento polimérico/sol-gel."},
        ],
    },
    "cork_composites": {
        "keywords": ["cortiça", "cork", "aglomerado", "granulado", "rolha", "nipu"],
        "label": "Cortiça & Compósitos Florestais",
        "sector_key": "sector_7_cork_forest",
        "validation_regime": "structural_mechanical",
        "processing_temp_c": (100.0, 170.0),
        "mechanical_tests": [
            {"standard": "ISO 7322 / ASTM F36", "name": "Compressibilidade e Recuperação Elástica", "purpose": "Garantir comportamento viscoelástico típico da cortiça com bio-ligantes sem isocianatos."},
            {"standard": "ASTM D4060 / ISO 5470 (Taber)", "name": "Resistência à Abrasão Taber", "purpose": "Validar durabilidade superficial de revestimentos de cortiça e compósitos florestais."},
            {"standard": "EN 717-1 / ISO 16000", "name": "Emissões de Formaldeído e COVs", "purpose": "Certificar ausência de formaldeído livre e baixas emissões interiores."},
            {"standard": "ISO 20752 / Análise TCA", "name": "Neutralidade Sensorial e Controlo de TCA", "purpose": "Assegurar conformidade enológica sem tricloroanisol (TCA)."},
        ],
    },
    "resins_paints": {
        "keywords": ["resina", "tinta", "alquídica", "alkyd", "acrílica", "acrylic", "emulsão aquosa", "biocida", "poliol", "verniz aquoso", "verniz", "adesivo"],
        "label": "Tintas, Vernizes, Resinas & Adesivos",
        "sector_key": "sector_5_coatings_resins_adhesives",
        "validation_regime": "chemical_analytical_bio",
        "processing_temp_c": (20.0, 160.0),
        "mechanical_tests": [
            {"standard": "ASTM D4287 / ISO 3219", "name": "Reologia Brookfield e Viscosidade Rotacional", "purpose": "Assegurar perfil de fluxo, estabilidade em lata e nivelamento após substituição de solventes/COVs."},
            {"standard": "ISO 11890 (GC-MS)", "name": "Teor de COVs e Emissões Voláteis", "purpose": "Certificar ausência de solventes aromáticos e conformidade com limites de emissão."},
            {"standard": "ISO 22196 / ASTM D2574", "name": "Preservação In-Can sem MIT/BIT e Eficácia Conservante", "purpose": "Confirmar preservação sem isotiazolinonas (MIT/BIT) nem libertação de COVs."},
            {"standard": "ASTM D3359", "name": "Adesão Cross-Hatch (Corte em Grelha)", "purpose": "Verificar ancoragem da película ao substrato alvo (cura ambiente vs estufa industrial)."},
        ],
    },
    "footwear_rubber": {
        "keywords": ["calçado", "sola", "borracha", "footwear", "elastómero", "tpu", "eva", "vulcaniz", "rubber", "colagem"],
        "label": "Calçado, Solas & Borrachas Técnicas",
        "sector_key": "sector_4_footwear_rubber",
        "validation_regime": "structural_mechanical",
        "processing_temp_c": (130.0, 195.0),
        "mechanical_tests": [
            {"standard": "SATRA TM411 / ISO 17708", "name": "Força de Descolagem Sola-Corte (Peel Strength)", "purpose": "Validar aderência de adesivos aquosos/bio-based livres de solventes aromáticos e isocianatos."},
            {"standard": "ISO 4649 / DIN Abrasão", "name": "Resistência à Abrasão DIN de Elastómeros", "purpose": "Garantir durabilidade ao desgaste de solas formuladas com borracha reciclada, bio-TPU ou sílica amorfa."},
            {"standard": "ISO 20344 / Ross Flex (ASTM D1052)", "name": "Resistência à Flexão Contínua (Ross Flex)", "purpose": "Prevenir fissuração da sola em baixas temperaturas após incorporação de bio-cargas."},
            {"standard": "ASTM D2240 / ISO 7619", "name": "Dureza Shore A / D e Resiliência", "purpose": "Assegurar conforto mecânico e retorno elástico conforme especificação."},
        ],
    },
    "functional_textiles": {
        "keywords": ["têxtil", "têxteis", "tecido", "textile", "fibra", "microfibra", "dwr", "repelência", "vestuário", "algodão", "tingimento", "laminação", "estofo", "automóvel"],
        "label": "Têxteis Funcionais & Laminação Automóvel/Calçado",
        "sector_key": "sector_2_textiles",
        "validation_regime": "structural_mechanical",
        "processing_temp_c": (110.0, 180.0),
        "mechanical_tests": [
            {"standard": "ISO 2411 / SATRA TM411", "name": "Peel Strength de Laminados Têxteis", "purpose": "Validar adesão interfacial entre camadas têxteis, espumas/PU e substratos automóveis ou de calçado."},
            {"standard": "ISO 12947 (Martindale)", "name": "Abrasão Martindale e Libertação de Microfibras", "purpose": "Quantificar resistência ao desgaste superficial e desprendimento de microfibras sintéticas."},
            {"standard": "ISO 6330", "name": "Lavagem Doméstica/Industrial e Solidez Funcional", "purpose": "Avaliar durabilidade do acabamento DWR PFAS-free e da adesão após lavagem."},
            {"standard": "ISO 1419 / VDA 278", "name": "Envelhecimento Térmico/Hidrólise e Emissões COV/Fogging", "purpose": "Comprovar estabilidade à hidrólise e baixas emissões VDA 278 sem DMF nem isocianatos livres."},
        ],
    },
    "cosmetics_detergents": {
        "keywords": ["cosmétic", "detergente", "tensioativo", "surfactant", "microplástico", "microplastic", "xampu", "creme", "encapsul", "cosmetic", "sabão"],
        "label": "Cosmética, Higiene & Detergentes Bio-Based",
        "sector_key": "sector_6_cosmetics_detergents",
        "validation_regime": "chemical_analytical_bio",
        "processing_temp_c": (20.0, 85.0),
        "mechanical_tests": [
            {"standard": "ASTM D4287 / Reologia Brookfield", "name": "Viscosidade Brookfield e Estabilidade de Emulsão", "purpose": "Validar textura, suspensão de partículas e ausência de separação de fases sem microplásticos acrílicos."},
            {"standard": "40 °C / 75% RH", "name": "Estabilidade Acelerada Físico-Química", "purpose": "Confirmar estabilidade coloidal, pH e cor durante envelhecimento térmico acelerado."},
            {"standard": "ISO 11930", "name": "Teste de Desafio Conservante (Challenge Test)", "purpose": "Provar proteção microbiológica sem MIT/BIT, parabenos ou compostos H360/H361/H370/H372."},
            {"standard": "OECD 301B / REACH Entrada 78", "name": "Biodegradabilidade Pronta & Zero Microplásticos/D4-D6", "purpose": "Comprovar biodegradabilidade pronta e ausência de microplásticos acrílicos e D4/D5/D6."},
        ],
    },
    "agrofood_ingredients": {
        "keywords": ["agroalimentar", "subproduto", "bagaço", "extrato", "polifenol", "azeite", "vinho", "lacticínio", "soro", "farinha", "efsa"],
        "label": "Agroalimentar & Valorização de Subprodutos (Ingredientes)",
        "sector_key": "sector_8a_agrofood_ingredients",
        "validation_regime": "chemical_analytical_bio",
        "processing_temp_c": (20.0, 110.0),
        "mechanical_tests": [
            {"standard": "Rendimento de Extração (% m/m)", "name": "Rendimento de Extração e Balanço de Massa", "purpose": "Quantificar taxa de recuperação do extrato/ingrediente a partir do subproduto."},
            {"standard": "HPLC / GC-MS", "name": "Pureza e Perfil Analítico", "purpose": "Determinar pureza química dos compostos bioativos e ausência de contaminantes."},
            {"standard": "ASTM D4287 / Potencial Zeta", "name": "Estabilidade de Emulsão e Reologia", "purpose": "Avaliar viscosidade e estabilidade coloidal em matrizes alimentares."},
            {"standard": "EFSA / Grau Alimentar", "name": "Conformidade Regulamentar EFSA", "purpose": "Validar requisitos de segurança alimentar para comercialização do ingrediente."},
        ],
    },
    "agrofood_packaging": {
        "keywords": ["embalagem alimentar", "food packaging", "1935/2004", "10/2011", "migração global", "simulante alimentar"],
        "label": "Agroalimentar — Embalagem Alimentar",
        "sector_key": "sector_8b_food_packaging",
        "validation_regime": "surface_barrier",
        "processing_temp_c": (60.0, 160.0),
        "mechanical_tests": [
            {"standard": "Reg. (UE) 1935/2004 e 10/2011", "name": "Conformidade de Contacto Alimentar", "purpose": "Validar lista positiva e requisitos regulamentares UE para contacto direto com alimentos."},
            {"standard": "ASTM D3985 / ASTM F1249", "name": "Barreira OTR e WVTR", "purpose": "Medir permeabilidade a oxigénio e vapor de água para preservação de alimentos."},
            {"standard": "EN 1186 / EN 13130", "name": "Migração Global e Específica", "purpose": "Verificar limites legais de migração em simulantes alimentares."},
        ],
    },
    "automotive_polymers": {
        "keywords": ["automóvel", "automotive", "elv", "vda 278", "para-choques", "habitáculo", "tablier", "stellantis", "simoldes", "flexipol", "plastivaloire", "brose", "celoplás", "glnplast", "inplas", "steep plastique", "eurostyle", "microplásticos", "grupo copo", "safe-life"],
        "label": "Polímeros & Compósitos Automóvel (PP / PA / PU Técnico — Diretiva ELV)",
        "sector_key": "sector_9_automotive_polymers",
        "validation_regime": "structural_mechanical",
        "processing_temp_c": (190.0, 290.0),
        "mechanical_tests": [
            {"standard": "VDA 278", "name": "Emissões Orgânicas Voláteis e Fogging (VDA 278)", "purpose": "Certificar limites de VOC/FOG para interior automóvel segundo normas OEM/ELV."},
            {"standard": "ISO 527 / ASTM D638", "name": "Ensaio de Tração Uniaxial", "purpose": "Validar módulo elástico e alongamento à rutura em reciclados técnicos PP/PA/PU."},
            {"standard": "ISO 179 (Charpy) / ISO 180 (Izod)", "name": "Resistência ao Impacto Charpy/Izod", "purpose": "Avaliar tenacidade ao impacto em componentes estruturais e interiores automóveis."},
            {"standard": "ISO 188 / ISO 11357", "name": "Envelhecimento Térmico", "purpose": "Confirmar estabilidade termo-oxidativa prolongada sob condições de serviço automóvel."},
        ],
    },
}

ANALYTICAL_BIO_FALLBACK_TESTS: List[Dict[str, str]] = [
    {"standard": "Reologia Rotacional / ASTM D4287", "name": "Perfil Viscosimétrico & Estabilidade Físico-Química", "purpose": "Avaliar viscosidade, estabilidade coloidal e compatibilidade de mistura sem separação de fases."},
    {"standard": "HPLC / GC-MS / FTIR-ATR", "name": "Identidade Química, Pureza & Cinética de Reação", "purpose": "Confirmar conversão química, ausência de subprodutos restritos e integridade dos grupos funcionais."},
    {"standard": "OECD 301B / ISO 11930", "name": "Biodegradabilidade Pronta ou Eficácia Biológica/Conservante", "purpose": "Validar desempenho biológico/ambiental da formulação (quando aplicável a detergência, cosmética ou preservação)."},
]

SURFACE_BARRIER_FALLBACK_TESTS: List[Dict[str, str]] = [
    {"standard": "Ângulo de Contacto (ASTM D7334)", "name": "Hidrofobicidade / Energia Livre Superficial", "purpose": "Quantificar repelência a água/óleos e eficácia da funcionalização superficial."},
    {"standard": "ASTM F1249 / ASTM D3985", "name": "Permeabilidade WVTR / OTR", "purpose": "Medir taxa de barreira a vapor de água e oxigénio do revestimento aplicado."},
    {"standard": "ASTM D3359 (Cross-Hatch)", "name": "Adesão Superficial ao Substrato", "purpose": "Confirmar ancoragem química da camada funcional sem necessidade de ensaios estruturais em massa."},
]

# Rotas Tecnológicas Science 351 (apenas usadas como reforço se houver suporte bibliográfico real!)
SCIENCE351_RTCS: List[Dict[str, Any]] = [
    {
        "rtc_id": "RTC-351-BARRIER-PFAS",
        "title": "Dispersão Barreira Celulósica Bio-Baseada + Nanocarga Lamelar (PFAS-Free)",
        "domains": ["cellulose_paper"],
        "trigger_keywords": ["pfas", "barreira", "papel", "cartão", "lipofób", "hidrofób", "óleo", "gordura", "celul"],
        "chemical_agents": ["chitosan", "montmorillonite", "citric acid", "carnauba wax", "polyvinyl alcohol"],
        "formulation_summary": "Sistema multicamada ou blend aquoso de biopolímero filmogénico (quitosano/álcool polivinílico ou carboximetilcelulose) reticulado com ácido cítrico e reforçado com plaquetas inorgânicas lamelares (caulinite/montmorilonite) + emulsão cerosa natural.",
        "mechanical_synergy": "Aplicação em lâmina/rod coat controlada em duas passagens com secagem térmica moderada (105-120 °C) e calandragem superficial para fechar poros inter-fibra sem comprometer o rasgo (ASTM D1922) nem a repulpabilidade.",
        "trl_lab": "TRL 5-6",
    },
    {
        "rtc_id": "RTC-351-RPET-COMPAT",
        "title": "Compatibilização Reativa de Misturas PCR (rPET/HDPE/PP) com Extensores de Cadeia",
        "domains": ["rpet_polyolefin"],
        "trigger_keywords": ["rpet", "pcr", "reciclado", "poliolefin", "compatibiliz", "hdpe", "mecânic", "cadeia"],
        "chemical_agents": ["epoxidized soybean oil", "maleic anhydride", "glycidyl methacrylate"],
        "formulation_summary": "Incorporação em fusão (>200 °C) de extensores de cadeia multifuncionais epoxidados (ex.: copolímeros acrílicos com metacrilato de glicidilo ou óleos vegetais epoxidados) combinados com compatibilizantes enxertados com anidrido maleico (PE-g-MAH / SEBS-g-MAH) para reconstruir massa molar e interface.",
        "mechanical_synergy": "Extrusão reativa em dupla-hélice (twin-screw) com perfil de cisalhamento moderado, degasagem a vácuo para evitar hidrólise do rPET e validação obrigatória por tração (ASTM D638 / ISO 527), impacto Izod (ISO 180) e MFI (ISO 1133).",
        "trl_lab": "TRL 5-6",
    },
    {
        "rtc_id": "RTC-351-MDO-MONO",
        "title": "Monomaterial MDO-PE com Revestimento Barreira Pós-Extrusão e Promotor de Adesão",
        "domains": ["flexible_film_mdo"],
        "trigger_keywords": ["mdo", "filme", "monomaterial", "multicamada", "evoh", "gases", "otr", "recicl"],
        "chemical_agents": ["polyvinyl alcohol", "silicon dioxide", "maleic anhydride"],
        "formulation_summary": "Substituição de camadas incompatíveis de PA/EVOH por estrutura monomaterial PE de alta densidade/linear com camada ultrafina pós-extrusão (<5% massa total para manter reciclabilidade Grau A) de PVOH ou óxido de silício/nanocompósito com primer enxertado.",
        "mechanical_synergy": "Orientação na Direção da Máquina (MDO) seguida de tratamento corona/plasma e coating pós-extrusão (<140 °C para preservar integridade do PVOH), validada por ASTM D882, Dart Drop (ASTM D1709), selagem ASTM F88 e OTR/WVTR.",
        "trl_lab": "TRL 5",
    },
    {
        "rtc_id": "RTC-351-BPA-NI",
        "title": "Verniz Interno BPA-NI Poliéster-Acrílico / Silano Híbrido para Metal",
        "domains": ["metal_can_coating"],
        "trigger_keywords": ["bpa", "verniz", "folha-de-flandres", "alumínio", "corrosão", "epóxi", "lata"],
        "chemical_agents": ["tetraethoxysilane", "acrylic acid", "maleic anhydride"],
        "formulation_summary": "Formulação termoendurecível isenta de bisfenóis (BPA-NI) baseada em resina de poliéster saturado carboxilado reticulada com acrílicos funcionais ou promotores de adesão organossilano (TEOS/GPTMS) para elevada densidade de reticulação.",
        "mechanical_synergy": "Otimização da rampa de estufagem térmica industrial em metal (190-205 °C) para equilibrar reticulação (resistência química MEK/EIS) sem perda de ductilidade durante estampagem profunda (ensaio Wedge Bend ECCA T7 e impacto ASTM D2794).",
        "trl_lab": "TRL 4-5",
    },
    {
        "rtc_id": "RTC-351-CORK-NIPU",
        "title": "Bio-Ligante Livre de Isocianatos (NIPU / Tanino-Furânico / Lignina) para Cortiça",
        "domains": ["cork_composites"],
        "trigger_keywords": ["cortiça", "isocianato", "ligante", "bio-adesivo", "poliuretano", "compósito"],
        "chemical_agents": ["tannic acid", "lignin", "citric acid", "glycerol"],
        "formulation_summary": "Substituição de pré-polímeros MDI/TDI por poliuretanos não-isocianatos (NIPU via carbonatos cíclicos + aminas bio-baseadas) ou resinas fenol-naturais de ácido tânico/lignina reticuladas com ácidos policarboxílicos.",
        "mechanical_synergy": "Prensagem termo-mecânica controlada com ciclos de desgaseificação e caracterização por recuperação elástica (ISO 7322), abrasão Taber, emissões EN 717-1/ISO 16000 e neutralidade sensorial TCA.",
        "trl_lab": "TRL 4-5",
    },
    {
        "rtc_id": "RTC-351-RESIN-BIOCIDE",
        "title": "Resinas Bio-Baseadas & Preservação Mineral/Polifenólica Livre de COVs e MIT/BIT",
        "domains": ["resins_paints"],
        "trigger_keywords": ["resina", "tinta", "biocida", "cov", "voc", "alquíd", "poliol", "antimicrob", "solvent"],
        "chemical_agents": ["zinc oxide", "citric acid", "tannic acid", "glycerol", "epoxidized soybean oil"],
        "formulation_summary": "Substituição de precursores petroquímicos por polióis derivados de óleos vegetais epoxidados/glicerol em dispersão aquosa de cura ambiente e substituição de isotiazolinonas por sistemas sinérgicos de óxido de zinco com ácidos orgânicos/polifenóis.",
        "mechanical_synergy": "Moagem/dispersão de alto cisalhamento controlada para evitar aglomeração, validação reológica Brookfield (ASTM D4287 / ISO 3219), COV (ISO 11890), preservação in-can (ISO 22196 / ASTM D2574) e adesão Cross-Hatch (ASTM D3359).",
        "trl_lab": "TRL 4-5",
    },
    {
        "rtc_id": "RTC-351-GLASS-SOLGEL",
        "title": "Revestimento Híbrido Orgânico-Inorgânico Sol-Gel para Vidro Aligeirado",
        "domains": ["glass_coating"],
        "trigger_keywords": ["vidro", "garrafa", "lightweight", "espessura", "pressão", "risco", "a frio", "a quente"],
        "chemical_agents": ["tetraethoxysilane", "silicon dioxide", "polyvinyl alcohol"],
        "formulation_summary": "Deposição híbrida organossilano (TEOS/silanos funcionalizados com epóxi/acrilato) combinada com cera/polímero lubrificante no cold-end para selar microdefeitos superficiais (efeito Griffith) e reduzir atrito vidro-vidro.",
        "mechanical_synergy": "Aplicação por spray eletrostático ou imersão controlada com cura térmica pós-recocção, validada por pressão hidrostática interna (ASTM C147), ensaio de risco sob carga (scratch test) e impacto pendular.",
        "trl_lab": "TRL 5",
    },
    {
        "rtc_id": "RTC-351-FOOTWEAR-BIO",
        "title": "Elastómeros Bio-TPU / Borracha Reciclada com Sílica Amorfa e Adesivos Aquosos para Calçado",
        "domains": ["footwear_rubber"],
        "trigger_keywords": ["calçado", "sola", "borracha", "tpu", "eva", "adesivo", "colagem", "footwear"],
        "chemical_agents": ["epoxidized soybean oil", "silicon dioxide", "maleic anhydride", "natural rubber"],
        "formulation_summary": "Composição de elastómeros bio-baseados ou borrachas técnicas com cargas reforçantes de sílica amorfa (SiO2) funcionalizada com silanos e substituição de adesivos policloropreno com solventes por dispersões aquosas de poliuretano/bio-poliéster.",
        "mechanical_synergy": "Mistura interna com controlo de vulcanização/reologia e validação obrigatória de descolagem sola-corte (SATRA TM411 / ISO 17708), abrasão DIN (ISO 4649), Ross Flex (ISO 20344) e dureza Shore A/D.",
        "trl_lab": "TRL 4-6",
    },
    {
        "rtc_id": "RTC-351-TEXTILE-DWR",
        "title": "Bio-PU Aquoso (Sem DMF/Isocianatos), DWR PFAS-Free & Adesivos Termoplásticos Têxteis",
        "domains": ["functional_textiles"],
        "trigger_keywords": ["têxtil", "têxteis", "tecido", "dwr", "repelência", "microfibra", "lavagem", "acabamento", "laminação", "automóvel"],
        "chemical_agents": ["polyurethane", "polydimethylsiloxane", "oleic acid", "citric acid"],
        "formulation_summary": "Dispersões aquosas de poliuretano bio-baseado (bio-PU) livres de DMF e isocianatos livres, associadas a acabamentos DWR PFAS-free e adesivos termoplásticos monomaterial recicláveis para laminação automóvel/calçado.",
        "mechanical_synergy": "Aplicação por laminação/foulardagem controlada com validação mecânica obrigatória: Peel Strength (ISO 2411 / SATRA TM411), abrasão Martindale (ISO 12947), lavagem (ISO 6330), envelhecimento térmico/hidrólise e emissões COV/Fogging (VDA 278).",
        "trl_lab": "TRL 4-5",
    },
    {
        "rtc_id": "RTC-351-COSMETIC-BIO",
        "title": "Reologia & Esferas Biodegradáveis Celulósicas/Polissacarídicas Sem Microplásticos (REACH 78)",
        "domains": ["cosmetics_detergents"],
        "trigger_keywords": ["cosmétic", "detergente", "microplástico", "tensioativo", "emulsão", "biodegrad", "esfoliante"],
        "chemical_agents": ["cellulose nanofibril", "sodium alginate", "glycerol", "tannic acid", "zinc oxide"],
        "formulation_summary": "Substituição de polímeros acrílicos/microesferas sintéticas e siloxanos D4/D5/D6 por modificadores reológicos celulósicos/alginato reticulados, tensioativos suaves de base glicosídica e conservantes livres de H360/H361/H370/H372.",
        "mechanical_synergy": "Homogeneização de alto cisalhamento com reologia Brookfield, estabilidade acelerada (40 °C / 75% RH), teste de desafio conservante (ISO 11930) e biodegradabilidade pronta (OECD 301B).",
        "trl_lab": "TRL 4-6",
    },
    {
        "rtc_id": "RTC-351-AUTO-POLYMERS",
        "title": "Reciclados Técnicos PP/PA/PU Compatibilizados e Baixo Fogging (ELV / VDA 278)",
        "domains": ["automotive_polymers", "rpet_polyolefin"],
        "trigger_keywords": ["automóvel", "automotive", "elv", "vda 278", "pp", "pa", "pu", "espuma", "injeção", "compósito", "reciclado", "pcr"],
        "chemical_agents": ["maleic anhydride", "epoxidized soybean oil", "glycidyl methacrylate", "montmorillonite"],
        "formulation_summary": "Compatibilização reativa de reciclados técnicos PP/PA pós-industriais ou ELV com poliolefinas enxertadas com anidrido maleico (PP-g-MAH), extensores epoxídicos (GMA) e aditivos de baixo VOC/fogging para moldagem por injeção automóvel.",
        "mechanical_synergy": "Extrusão reativa/injeção com validação obrigatória de emissões/fogging (VDA 278), tração (ISO 527), impacto Charpy/Izod (ISO 179/180) e envelhecimento térmico (ISO 188).",
        "trl_lab": "TRL 5-6",
    },
    {
        "rtc_id": "RTC-351-AGROFOOD-INGREDIENTS",
        "title": "Extração Verde & Valorização Funcional de Subprodutos Agroalimentares (EFSA / Clean-Label)",
        "domains": ["agrofood_ingredients"],
        "trigger_keywords": ["agroalimentar", "subproduto", "extrato", "bagaço", "polifenol", "farinha", "proteína", "soro", "ingrediente", "fermentação", "azeite", "vinho"],
        "chemical_agents": ["citric acid", "tannic acid", "chitosan", "sodium alginate"],
        "formulation_summary": "Extração aquosa/enzimática assistida com ácido cítrico e estabilização/encapsulação com biopolímeros alimentares (quitosano, alginato de sódio) e antioxidantes polifenólicos naturais para valorização de subprodutos agroindustriais.",
        "mechanical_synergy": "Caracterização analítica de rendimento de extração, HPLC/GC-MS, atividade antioxidante, estabilidade acelerada e dossiê de conformidade EFSA (sem ensaios mecânicos estruturais).",
        "trl_lab": "TRL 4-6",
    },
    {
        "rtc_id": "RTC-351-AGROFOOD-PACKAGING",
        "title": "Barreira Bio-Baseada para Embalagem Alimentar (Reg. UE 1935/2004 & 10/2011)",
        "domains": ["agrofood_packaging"],
        "trigger_keywords": ["embalagem alimentar", "food packaging", "1935/2004", "10/2011", "migração", "otr", "wvtr"],
        "chemical_agents": ["chitosan", "polyvinyl alcohol", "carnauba wax", "montmorillonite"],
        "formulation_summary": "Revestimento barreira aquoso bio-baseado (quitosano/PVOH/cera de carnaúba + argila lamelar) isento de PFAS e bisfenóis, formulado para contacto alimentar direto.",
        "mechanical_synergy": "Validação de permeabilidade OTR/WVTR (ASTM D3985 / F1249) e ensaios de migração global e específica em simulantes alimentares (EN 1186 / Reg. UE 1935/2004).",
        "trl_lab": "TRL 4-5",
    },
]


def _keyword_matches(kw: str, low_text: str) -> bool:
    """Corresponde termos curtos/acrónimos apenas por palavra inteira e radicais por início de palavra."""
    kw_l = kw.lower().strip()
    if not kw_l:
        return False
    if len(kw_l) <= 4 or kw_l in {"rpet", "hdpe", "ldpe", "mdo-pe", "evoh", "cork", "glass", "paper"}:
        return bool(re.search(rf"(?<![a-z0-9à-ú]){re.escape(kw_l)}(?![a-z0-9à-ú])", low_text))
    return bool(re.search(rf"(?<![a-z0-9à-ú]){re.escape(kw_l)}", low_text))


def _extract_cae_digits(cae: str) -> str:
    """Extrai a sequência numérica principal de uma string de CAE (ex.: 'CAE 13920' -> '13920')."""
    if not cae:
        return ""
    m = re.search(r"(\d{2,5})", str(cae))
    return m.group(1) if m else ""


def _route_sector_from_cae(cae: str, combined_text: str) -> Optional[str]:
    """Determina a chave exata da matriz de 8 setores a partir do código CAE oficial."""
    digits = _extract_cae_digits(cae)
    if not digits:
        return None
    low = combined_text.lower()

    if digits.startswith("29"):
        return "sector_9_automotive_polymers"
    if digits.startswith("1629") or digits.startswith("162"):
        return "sector_7_cork_forest"
    if digits.startswith("222"):
        return "sector_3_plastics_packaging"
    if digits.startswith("221") or digits.startswith("15"):
        return "sector_4_footwear_rubber"
    if digits.startswith("204"):
        return "sector_6_cosmetics_detergents"
    if digits.startswith("201") or digits.startswith("203") or digits.startswith("205"):
        return "sector_5_coatings_resins_adhesives"
    if digits.startswith("17"):
        return "sector_1_paper_board"
    if digits.startswith("13"):
        return "sector_2_textiles"
    if digits.startswith("10") or digits.startswith("11"):
        pkg_cues = ("embalagem", "packaging", "contacto alimentar", "food contact", "1935/2004", "10/2011", "filme", "bandeja", "tray", "otr", "wvtr")
        ing_cues = ("subproduto", "byproduct", "extrato", "extract", "bagaço", "polifenol", "farinha", "proteína", "soro", "ingrediente", "efsa")
        pkg_hits = sum(1 for k in pkg_cues if k in low)
        ing_hits = sum(1 for k in ing_cues if k in low)
        if pkg_hits > ing_hits and pkg_hits >= 1:
            return "sector_8b_food_packaging"
        return "sector_8a_agrofood_ingredients"
    if digits.startswith("22"):
        if any(_keyword_matches(k, low) for k in ("borracha", "rubber", "sola", "calçado", "elastómero", "vulcaniz")):
            return "sector_4_footwear_rubber"
        return "sector_3_plastics_packaging"
    if digits.startswith("20"):
        if any(_keyword_matches(k, low) for k in ("cosmétic", "detergente", "tensioativo", "xampu", "creme", "sabão")):
            return "sector_6_cosmetics_detergents"
        return "sector_5_coatings_resins_adhesives"
    if digits.startswith("16") and any(_keyword_matches(k, low) for k in ("cortiça", "cork", "rolha", "aglomerado", "florestal")):
        return "sector_7_cork_forest"
    return None


def _route_sector_from_context(
    substrate: str,
    challenge: str,
    domain: str,
    sector: str,
    company_name: str,
) -> Optional[str]:
    """
    Routing determinístico por setor/substrato (impede sequestro por palavras soltas como 'barreira' ou 'revestimento').
    """
    anchor_text = f"{sector} {company_name} {substrate}".lower()
    full_text = f"{sector} {company_name} {substrate} {challenge}".lower()

    # Regras determinísticas de alta prioridade baseadas no substrato/setor/empresa antes de palavras genéricas
    sector_rules: List[Tuple[str, Tuple[str, ...], int]] = [
        ("sector_9_automotive_polymers", ("polímeros & compósitos automóvel", "automóvel", "automotive", "elv", "vda 278", "stellantis", "simoldes", "flexipol", "safe-life", "dalphi", "plastivaloire", "brose", "grupo copo", "glnplast", "celoplás", "steep plastique", "eurostyle", "inplas", "microplásticos"), 1),
        ("sector_6_cosmetics_detergents", ("cosmétic", "detergente", "tensioativo", "surfactant", "xampu", "shampoo", "creme", "sabão", "microplástico", "entrada 78"), 1),
        ("sector_4_footwear_rubber", ("calçado", "sola", "borracha", "footwear", "elastómero", "vulcaniz", "rubber", "satra", "colagem sola"), 1),
        ("sector_7_cork_forest", ("cortiça", "cork", "rolha", "aglomerado", "florestal", "enológ", "tca", "amorim"), 1),
        ("sector_2_textiles", ("têxtil", "têxteis", "tecido", "textile", "laminação automóvel", "laminação", "estofo", "dwr", "martindale", "foulardagem", "algodão", "tingimento", "vestuário", "malha", "fibra têxtil", "ert"), 1),
        ("sector_1_paper_board", ("papel", "cartão", "paper", "cardboard", "celul", "fibras celulósicas", "takeaway", "repulpab", "tappi", "cobb60", "navigator", "ds smith"), 1),
        ("sector_3_plastics_packaging", ("rpet", "poliolefina", "polipropileno", "hdpe", "ldpe", "mdo", "mdo-pe", "evoh", "filme flexível", "plástico", "polímero reciclado", "pcr", "extrusão", "injeção", "sopro", "garrafa", "vidro"), 1),
        ("sector_5_coatings_resins_adhesives", ("tinta", "verniz", "resina", "alquídica", "alkyd", "acrílica", "folha-de-flandres", "alumínio", "tinplate", "can coating", "lata", "biocida", "mit/bit", "adesivo", "cin", "barbot", "colquímica"), 1),
        ("sector_8a_agrofood_ingredients", ("agroalimentar", "subproduto", "bagaço", "azeite", "vinho", "lacticínio", "soro", "extrato", "polifenol", "efsa", "frulact", "sovena", "sumol"), 1),
        ("sector_8b_food_packaging", ("embalagem alimentar", "food packaging", "1935/2004", "10/2011", "simulante alimentar"), 1),
    ]

    # Avaliar primeiro âncoras fortes (sector + company_name + substrate) para evitar desvio pelo texto livre de challenge
    best_sector: Optional[str] = None
    best_score = (0, 0)
    for skey, kws, _ in sector_rules:
        anchor_hits = sum(1 for kw in kws if _keyword_matches(kw, anchor_text))
        full_hits = sum(1 for kw in kws if _keyword_matches(kw, full_text))
        if anchor_hits > 0 or full_hits > 0:
            # Desempate: se agroalimentar + embalagem alimentar, distinguir 8a vs 8b
            score = (anchor_hits * 3 + full_hits, anchor_hits)
            if score > best_score:
                best_score = score
                best_sector = skey

    if best_sector == "sector_8a_agrofood_ingredients":
        pkg_hits = sum(1 for kw in ("embalagem alimentar", "food packaging", "1935/2004", "10/2011", "filme", "otr", "wvtr") if kw in full_text)
        ing_hits = sum(1 for kw in ("subproduto", "extrato", "bagaço", "polifenol", "ingrediente", "efsa", "rendimento de extração") if kw in full_text)
        if pkg_hits > ing_hits and pkg_hits >= 1:
            return "sector_8b_food_packaging"

    if best_sector:
        return best_sector

    # Fallback para domain explícito se fornecido
    domain_to_sector = {
        "cellulose_paper": "sector_1_paper_board",
        "functional_textiles": "sector_2_textiles",
        "rpet_polyolefin": "sector_3_plastics_packaging",
        "flexible_film_mdo": "sector_3_plastics_packaging",
        "glass_coating": "sector_3_plastics_packaging",
        "footwear_rubber": "sector_4_footwear_rubber",
        "resins_paints": "sector_5_coatings_resins_adhesives",
        "metal_can_coating": "sector_5_coatings_resins_adhesives",
        "cosmetics_detergents": "sector_6_cosmetics_detergents",
        "cork_composites": "sector_7_cork_forest",
        "agrofood_ingredients": "sector_8a_agrofood_ingredients",
        "agrofood_packaging": "sector_8b_food_packaging",
        "automotive_polymers": "sector_9_automotive_polymers",
    }
    return domain_to_sector.get(domain)


def _is_explicit_automotive_context(sector: str, company_name: str, text: str) -> bool:
    """Deteta explicitamente o setor Polímeros & Compósitos Automóvel antes de fallbacks por CAE 222."""
    sec_low = (sector or "").lower()
    if "automóvel" in sec_low or "automotive" in sec_low:
        return True
    comp_low = (company_name or "").lower()
    auto_companies = (
        "stellantis", "simoldes", "flexipol", "safe-life", "dalphi", "plastivaloire",
        "brose", "grupo copo", "copo ibérica", "glnplast", "gln plast", "celoplás",
        "steep plastique", "eurostyle", "inplas", "microplásticos",
    )
    if any(c in comp_low for c in auto_companies):
        return True
    txt_low = (text or "").lower()
    if any(k in txt_low for k in ("vda 278", "diretiva elv", "directive elv")):
        return True
    return False


def _is_flexible_film_or_bag_context(text: str, cae: str = "") -> bool:
    low = (text or "").lower()
    flex_markers = (
        "filme", "filmes", "film ", "films", "saco", "sacos", "bolsa", "bolsas",
        "bobina", "bobinas", "embalagens flexíveis", "embalagem flexível", "envases flexibles",
        "flexível", "flexíveis", "flexible", "rldpe", "ldpe", "lldpe", "mdo-pe", "mdo",
        "bioplástic", "bioplastic", "compostáv", "compostab", "multicamada",
    )
    rigid_only_markers = (
        "embalagens rígidas", "embalagem rígida", "plástico rígido", "garrafas pet",
        "preforma", "tampas", "bidões", "baldes", "caixas rígidas", "termoformado rígido",
    )
    has_flex = any(m in low for m in flex_markers)
    has_rigid_only = any(m in low for m in rigid_only_markers)
    return has_flex and not has_rigid_only


def identify_substrate_domain(
    text: str,
    cae: str = "",
    sector: str = "",
    company_name: str = "",
) -> str:
    """Identifica o domínio de substrato com prioridade determinística para CAE/setor quando fornecido."""
    if _is_explicit_automotive_context(sector, company_name, text):
        return "automotive_polymers"
    full_ctx = f"{sector} {company_name} {text}"
    if cae:
        skey = _route_sector_from_cae(cae, full_ctx)
        if skey and skey in SECTOR_REGIMES:
            dom = SECTOR_REGIMES[skey]["domain"]
            if dom == "rpet_polyolefin" and _is_flexible_film_or_bag_context(full_ctx, cae):
                return "flexible_film_mdo"
            return dom

    low = full_ctx.lower() if (sector or company_name) else text.lower()
    best_domain = "generic"
    best_score = (0, 0)
    for domain, profile in SUBSTRATE_PROFILES.items():
        matched = [kw for kw in profile["keywords"] if _keyword_matches(kw, low)]
        if matched:
            score = (len(matched), max(len(k) for k in matched))
            if score > best_score:
                best_score = score
                best_domain = domain
    if best_domain == "rpet_polyolefin" and _is_flexible_film_or_bag_context(full_ctx, cae):
        return "flexible_film_mdo"
    return best_domain


def resolve_sector_regime(
    substrate: str = "",
    challenge: str = "",
    domain: str = "",
    cae: str = "",
    sector: str = "",
    company_name: str = "",
) -> Dict[str, Any]:
    """
    Resolve a entrada exata na matriz de 8 setores (SECTOR_REGIMES) com hard routing determinístico.
    """
    combined = f"{substrate} {challenge} {sector} {company_name}"
    if _is_explicit_automotive_context(sector, company_name, combined):
        skey = "sector_9_automotive_polymers"
    else:
        skey = _route_sector_from_cae(cae, combined)
        if not skey:
            skey = _route_sector_from_context(substrate, challenge, domain, sector, company_name)

    if not skey or skey not in SECTOR_REGIMES:
        return {
            "sector_key": "generic",
            "sector_number": "0",
            "sector_name": "Domínio Industrial Geral",
            "cae": cae or "",
            "domain": domain or "generic",
            "validation_regime_id": "chemical_analytical_bio",
            "requires_mechanics": False,
            "cost_unit": "€/kg de produto formulado",
            "cost_unit_short": "€/kg produto",
            "processing_temp_c": (20.0, 160.0),
            "mandatory_tests": list(ANALYTICAL_BIO_FALLBACK_TESTS),
            "blocked_literature_terms": ["€/m² de papel", "tappi t559", "cobb60", "food packaging"],
            "preferred_chemistry": [],
            "process_rules": {
                "allow_paper_food_packaging_unit": False,
                "allow_amorphous_silica": True,
            },
        }

    base = dict(SECTOR_REGIMES[skey])
    # Cópia profunda defensiva das coleções mutáveis
    base["mandatory_tests"] = [dict(t) for t in base.get("mandatory_tests", [])]
    base["blocked_literature_terms"] = list(base.get("blocked_literature_terms", []))
    base["preferred_chemistry"] = list(base.get("preferred_chemistry", []))
    base["process_rules"] = dict(base.get("process_rules", {}))
    if cae:
        base["input_cae"] = cae

    low = combined.lower()

    # Regras específicas de sub-modo por setor
    if skey == "sector_3_plastics_packaging":
        if domain == "flexible_film_mdo":
            base["domain"] = "flexible_film_mdo"
        elif domain == "glass_coating":
            base["domain"] = "glass_coating"
        has_melt = any(_keyword_matches(k, low) for k in ("extrusão", "extrusion", "fundido", "melt", "injeção", "injection", "sopro", "compounding"))
        has_post_coat = any(_keyword_matches(k, low) for k in ("pós-extrusão", "post-extrusion", "coating", "revestimento", "lacagem"))
        if has_melt and has_post_coat:
            base["process_rules"]["process_mode"] = "melt_extrusion_and_post_coating_separated"
        elif has_post_coat and not has_melt:
            base["process_rules"]["process_mode"] = "post_extrusion_coating"
        else:
            base["process_rules"]["process_mode"] = "melt_extrusion"

    elif skey == "sector_5_coatings_resins_adhesives":
        if domain == "metal_can_coating" or any(_keyword_matches(k, low) for k in ("folha-de-flandres", "lata", "can coating", "estampagem", "estufagem", "estufa")):
            base["domain"] = "metal_can_coating" if "lata" in low or "flandres" in low or "can coating" in low else base["domain"]
            base["process_rules"]["curing_mode"] = "industrial_oven"
            base["requires_mechanics"] = True
            base["validation_regime_id"] = "structural_mechanical"
        elif any(_keyword_matches(k, low) for k in base["process_rules"].get("no_190c_bake_substrates", [])):
            base["process_rules"]["curing_mode"] = "ambient_cure"
            base["process_rules"]["max_safe_cure_temp_c"] = 60.0
        else:
            base["process_rules"]["curing_mode"] = "ambient_or_low_temp"

    return base


def classify_validation_regime(
    substrate: str,
    challenge: str,
    domain: str = "",
    cae: str = "",
    sector: str = "",
    company_name: str = "",
) -> Dict[str, Any]:
    """
    Determina o regime científico e de validação por matriz determinística dos 8 setores,
    mantendo assinatura retrocompatível com (substrate, challenge, domain) e argumentos opcionais.
    """
    sec = resolve_sector_regime(
        substrate=substrate,
        challenge=challenge,
        domain=domain,
        cae=cae,
        sector=sector,
        company_name=company_name,
    )
    low = f"{substrate} {challenge} {sector}".lower()

    structural_kw = [
        "tração", "tensile", "impacto", "impact", "izod", "rasgo", "tear", "flexão", "flexural",
        "abrasão", "abrasion", "descolagem", "peel", "estampagem", "extrusão", "extrusion",
        "moldagem", "injection", "orientação", "mdo", "sola", "outsole", "vulcaniz", "fratura",
        "fatigue", "fadiga", "módulo", "modulus", "risco", "scratch", "lightweight", "aligeirado",
        "selagem", "seal", "delaminação", "delamination", "pressão hidrostática", "rígido", "rigid",
        "dobra", "vinco", "fold", "shore", "martindale",
    ]
    mech_hits = sum(1 for k in structural_kw if _keyword_matches(k, low))

    skey = sec["sector_key"]
    regime_id = sec["validation_regime_id"]
    requires_mechanics = bool(sec["requires_mechanics"])

    # Setores 1 e 8b podem ativar verificação mecânica de dobra/rasgo se explicitamente pedido no desafio
    if skey in ("sector_1_paper_board", "sector_8b_food_packaging") and mech_hits >= 1:
        requires_mechanics = True

    if regime_id == "structural_mechanical" or (skey == "generic" and mech_hits >= 1):
        requires_mechanics = True
        regime_payload: Dict[str, Any] = {
            "id": "structural_mechanical",
            "requires_mechanics": True,
            "section_title": "ENGENHARIA MECÂNICA & ENSAIOS ASTM/ISO",
            "signals_label": "Sinais Mecânicos Detetados na Literatura:",
            "breakdown_label": "Mecânica & Processo",
            "breakdown_weight_pct": "20%",
            "weights": {"lit": 0.30, "chem": 0.25, "val": 0.20, "reg": 0.15, "trl": 0.10},
            "mechanics_note": "",
        }
    elif regime_id == "surface_barrier":
        regime_payload = {
            "id": "surface_barrier",
            "requires_mechanics": requires_mechanics,
            "section_title": "ENSAIOS DE BARREIRA, SUPERFÍCIE & PROCESSO",
            "signals_label": "Sinais de Barreira, Superfície e Processo na Literatura:",
            "breakdown_label": "Barreira & Processo",
            "breakdown_weight_pct": "15%",
            "weights": {"lit": 0.30, "chem": 0.30, "val": 0.15, "reg": 0.15, "trl": 0.10},
            "mechanics_note": "Foco principal em barreira/superfície; testes de dobragem/rasgo incluídos quando aplicável ao substrato.",
        }
    else:
        regime_payload = {
            "id": "chemical_analytical_bio",
            "requires_mechanics": False,
            "section_title": (
                "VALIDAÇÃO ANALÍTICA, REOLÓGICA & BIOENSAIOS"
                if skey != "generic"
                else "VALIDAÇÃO FÍSICO-QUÍMICA & ANALÍTICA"
            ),
            "signals_label": "Sinais Analíticos, Reológicos e Biológicos na Literatura:",
            "breakdown_label": "Analítica & Bio-Reologia",
            "breakdown_weight_pct": "10%",
            "weights": {"lit": 0.30, "chem": 0.35, "val": 0.10, "reg": 0.15, "trl": 0.10},
            "mechanics_note": (
                "Ensaios mecânicos estruturais dispensados: problema químico/fluido validado por analítica, reologia e bioensaios."
                if skey != "generic"
                else "Sem exigência mecânica estrutural explícita; foco na caracterização físico-química e analítica."
            ),
        }

    # Enriquecer com metadados completos da matriz de 8 setores
    regime_payload.update({
        "sector_key": sec["sector_key"],
        "sector_number": sec["sector_number"],
        "sector_name": sec["sector_name"],
        "cae": sec["cae"],
        "domain": sec["domain"],
        "cost_unit": sec["cost_unit"],
        "cost_unit_short": sec["cost_unit_short"],
        "mandatory_tests": sec["mandatory_tests"],
        "mandatory_test_names": [f"{t['standard']} - {t['name']}" for t in sec["mandatory_tests"]],
        "blocked_literature_terms": sec["blocked_literature_terms"],
        "preferred_chemistry": sec["preferred_chemistry"],
        "process_rules": sec["process_rules"],
        "regime_version": "v2_8sector_matrix",
    })
    return regime_payload


def _collect_active_text_fragments(
    obj: Any,
    skip_keys: Tuple[str, ...] = (
        "rejected_candidates",
        "rejected_hypotheses",
        "validation_coherence",
        "blocked_literature_terms",
        "regulatory_screening",
        "nist_thermochemistry",
        "patent_fto_assessment",
    ),
    path: str = "",
) -> List[Tuple[str, str]]:
    """Recolhe pares (path, texto) de um relatório excluindo logs de rejeição e metadados de bloqueio."""
    items: List[Tuple[str, str]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in skip_keys:
                continue
            sub_path = f"{path}.{k}" if path else str(k)
            items.extend(_collect_active_text_fragments(v, skip_keys=skip_keys, path=sub_path))
    elif isinstance(obj, list):
        for idx, v in enumerate(obj):
            items.extend(_collect_active_text_fragments(v, skip_keys=skip_keys, path=f"{path}[{idx}]"))
    elif isinstance(obj, str) and obj.strip():
        items.append((path, obj))
    return items


def validate_synthesis_coherence(
    report_dict: Dict[str, Any],
    regime: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Validador determinístico pós-síntese anti-contaminação e de coerência inter-setorial.
    Devolve {"valid": bool, "violations": List[str]}.
    """
    active_regime = regime or report_dict.get("sector_regime") or report_dict.get("validation_regime") or {}
    sector_key = str(active_regime.get("sector_key", ""))
    domain = str(active_regime.get("domain", report_dict.get("domain_detected", "")))
    requires_mechanics = bool(active_regime.get("requires_mechanics", False))

    is_paper_or_food_pkg = (
        sector_key in ("sector_1_paper_board", "sector_8b_food_packaging")
        or domain in ("cellulose_paper", "agrofood_packaging")
    )
    is_plastics = sector_key == "sector_3_plastics_packaging" or domain in ("polymer_films", "plastics")

    fragments = _collect_active_text_fragments(report_dict)
    violations: List[str] = []
    seen_violations = set()

    def _add_violation(msg: str) -> None:
        if msg not in seen_violations:
            seen_violations.add(msg)
            violations.append(msg)

    # 1. Regra de contaminação Papel / Food Packaging fora do Setor 1 e Setor 8b
    # Nota: no Setor 3 (Embalagens & Plásticos, ex: cuvetes PET/PP para alimentação),
    # "food packaging" em matriz polimérica é legítimo; apenas "paper food packaging",
    # TAPPI T559, Cobb60 e €/m² de papel constituem contaminação inter-setorial.
    if not is_paper_or_food_pkg:
        paper_leak_patterns = [
            (r"€/m²\s*de\s*papel", "€/m² de papel"),
            (r"eur/m[²2]\s*de\s*papel", "EUR/m² de papel"),
            (r"€/m2\s*de\s*papel", "€/m2 de papel"),
            (r"tappi\s*t?\s*559", "TAPPI T559"),
            (r"\bcobb\s*60\b", "Cobb60"),
            (r"ceras\s+alimentares\s+de\s+papel", "ceras alimentares de papel"),
        ]
        if is_plastics:
            paper_leak_patterns.append(
                (r"(?:paper|celul[oó]sic\w*|cart[aã]o)\s+food\s*packaging|food\s*packaging\s+paper", "paper food packaging")
            )
        else:
            paper_leak_patterns.append((r"\bfood\s*packaging\b", "food packaging"))

        for path, text in fragments:
            if path in ("substrate", "challenge", "problem_context", "company", "company_name") or path.startswith(
                ("queries_executed", "sources_audit")
            ):
                continue
            low = text.lower()
            for pat, label in paper_leak_patterns:
                if re.search(pat, low):
                    _add_violation(
                        f"Contaminação inter-setorial ({sector_key or domain}): termo proibido '{label}' detetado em '{path}'."
                    )

    # 2. Regra de coerência mecânica: se requires_mechanics == True, nunca aceitar "Sem ensaios mecânicos estruturais"
    if requires_mechanics:
        for path, text in fragments:
            low = text.lower()
            if "sem ensaios mecânicos estruturais" in low or "ensaios mecânicos estruturais dispensados" in low:
                _add_violation(
                    f"Contradição de regime mecânico: '{sector_key or domain}' tem requires_mechanics=True, mas '{path}' declara 'Sem ensaios mecânicos estruturais'."
                )
        rep_reg = report_dict.get("validation_regime")
        if isinstance(rep_reg, dict) and rep_reg.get("requires_mechanics") is False:
            _add_violation(
                "Contradição de regime mecânico: validation_regime.requires_mechanics está False quando o setor exige True."
            )

    # 3. Regra de Setor 5 (Madeira / Arquitetónicas / Termossensíveis): proibir recomendação de cura térmica a 190°C
    if sector_key == "sector_5_coatings_resins_adhesives" or domain == "resins_paints":
        curing_mode = (active_regime.get("process_rules") or {}).get("curing_mode", "")
        full_problem = " ".join(
            str(report_dict.get(k, "")) for k in ("substrate", "challenge", "problem_context", "company_name")
        ).lower()
        is_ambient_target = curing_mode == "ambient_cure" or any(
            k in full_problem for k in ("madeira", "wood", "arquitetónic", "architectural", "parede", "termossensível")
        )
        if is_ambient_target:
            for path, text in fragments:
                if path in ("substrate", "challenge", "problem_context"):
                    continue
                low = text.lower()
                if re.search(r"\b1[89]\d\s*°?\s*c\b|\b20\d\s*°?\s*c\b|estufa\s+a\s+190", low) and not any(
                    neg in low for neg in ("não recomendar", "evitar", "proibido", "sem cura a 190")
                ):
                    _add_violation(
                        f"Incompatibilidade térmica (Setor 5 cura ambiente/madeira): temperatura de estufa (~190 °C) detetada em '{path}'."
                    )

    # 4. Regra de Setor 6 (Cosmética & Detergentes): proibir H360/H361/H370/H372 Danger, microplásticos acrílicos e D4/D5/D6
    if sector_key == "sector_6_cosmetics_detergents" or domain == "cosmetics_detergents":
        cos_banned = [
            (r"\b(?:h360|h361|h370|h372)\b", "alerta GHS reprodutivo/sistémico (H360/H361/H370/H372)"),
            (r"\b(?:octamethylcyclotetrasiloxane|decamethylcyclopentasiloxane|dodecamethylcyclohexasiloxane)\b", "siloxano cíclico D4/D5/D6"),
            (r"\b(?:pmma microbead|polyethylene microbead|polypropylene microbead)\b", "microplástico sintético"),
        ]
        for path, text in fragments:
            if path in ("substrate", "challenge", "problem_context"):
                continue
            low = text.lower()
            for pat, label in cos_banned:
                if re.search(pat, low) and not any(
                    neg in low for neg in ("zero ", "sem ", "livre de ", "isento de ", "ausência de ", "bloque", "proibi")
                ):
                    _add_violation(
                        f"Violação regulatória Setor 6 (Cosmética/Detergentes): menção ativa a {label} em '{path}'."
                    )

    # 5. Regra de integridade química (Lit-Synth): proibir fragmentos genéricos / stopwords nos compostos
    for cand in report_dict.get("candidate_solutions") or []:
        if not isinstance(cand, dict):
            continue
        compounds = (cand.get("chemical_formulation") or {}).get("active_compounds") or []
        for comp in compounds:
            cname = comp.get("name", "") if isinstance(comp, dict) else str(comp)
            ckey = comp.get("scientific_key", "") if isinstance(comp, dict) else ""
            if is_banned_chemical_name(cname) or (ckey and is_banned_chemical_name(ckey)):
                _add_violation(
                    f"Extração química inválida (stopword/fragmento proibido): '{cname or ckey}' em '{cand.get('id', 'CAND')}'."
                )

    return {
        "valid": len(violations) == 0,
        "violations": violations,
    }


# Filtro Regulatório Ativo Global ECHA (SVHC / Anexo XVII) + EFSA OpenFoodTox (Reg. UE 10/2011 & 1935/2004)
ACTIVE_ECHA_EFSA_BANNED_CLASSES: Tuple[Dict[str, Any], ...] = (
    {
        "code": "echa_pfas",
        "label": "PFAS (ECHA / REACH Anexo XVII / PPWR Art. 5)",
        "terms": (
            "pfas", "pfoa", "pfos", "pfhxa", "pfbs", "pfna", "pfda", "genx", "hfpo-da",
            "ptfe", "pvdf", "perfluoro", "polyfluoro", "fluoroalkyl", "fluorosurfactant", "fluoropolymer",
        ),
        "reason": "Bloqueio ativo ECHA/EFSA: substância PFAS proibida (REACH Anexo XVII / PPWR Art. 5.º).",
    },
    {
        "code": "echa_d4_d5_d6",
        "label": "Siloxanos Cíclicos D4/D5/D6 (ECHA SVHC / REACH Entrada 70)",
        "terms": (
            "d4", "d5", "d6", "octamethylcyclotetrasiloxane", "decamethylcyclopentasiloxane",
            "dodecamethylcyclohexasiloxane", "cyclotetrasiloxane", "cyclopentasiloxane",
            "cyclohexasiloxane", "cyclomethicone",
        ),
        "reason": "Bloqueio ativo ECHA/EFSA: siloxano cíclico D4/D5/D6 listado como SVHC PBT/vPvB (REACH Anexo XVII Entrada 70).",
    },
    {
        "code": "echa_cmr_h360_h361",
        "label": "Substâncias CMR H360/H361 (ECHA SVHC / CLP / EFSA)",
        "terms": (
            "h360", "h361", "boric acid", "disodium tetraborate", "nmp", "n-methyl-2-pyrrolidone",
            "dmf", "dimethylformamide", "dmac", "dimethylacetamide", "formaldehyde", "benzene",
            "dibutyltin", "cobalt dichloride", "lilial", "butylphenyl methylpropional",
            "2-ethylhexanoic acid", "acrylamide", "ethylene oxide",
        ),
        "reason": "Bloqueio ativo ECHA/EFSA: substância CMR (H360/H361 ou equivalente SVHC) incompatível com formulações seguras.",
    },
    {
        "code": "echa_phthalates",
        "label": "Ftalatos Restritos (ECHA SVHC / REACH Entradas 51-52 / EFSA 10/2011)",
        "terms": (
            "dehp", "dbp", "bbp", "dibp", "dinp", "didp", "dnhp",
            "bis(2-ethylhexyl) phthalate", "di(2-ethylhexyl) phthalate", "dibutyl phthalate",
            "benzyl butyl phthalate", "diisobutyl phthalate",
        ),
        "reason": "Bloqueio ativo ECHA/EFSA: ftalato restrito (REACH Anexo XVII Entradas 51-52 / Reg. UE 10/2011).",
    },
    {
        "code": "echa_efsa_bpa",
        "label": "Bisfenol A e Análogos (ECHA SVHC Entrada 66 / EFSA 2023)",
        "terms": ("bisphenol a", "bpa", "bisphenol s", "bps", "bisphenol f", "bpf", "badge"),
        "reason": "Bloqueio ativo ECHA/EFSA: Bisfenol A ou substituição lamentável BPS/BPF/BADGE restrita sob SVHC e EFSA.",
    },
    {
        "code": "echa_microplastics_78",
        "label": "Microplásticos Sintéticos (REACH Anexo XVII Entrada 78)",
        "terms": (
            "polyethylene microbead", "polypropylene microbead", "pmma microbead",
            "polymethyl methacrylate microbead", "nylon-12", "polyurethane microbead",
            "acrylic microplastic", "synthetic polymer microparticles", "microplástico acrílico",
        ),
        "reason": "Bloqueio ativo ECHA: micropartícula polimérica sintética proibida pelo REACH Anexo XVII Entrada 78.",
    },
)


def _match_active_banned_term(term: str, text_low: str) -> bool:
    if len(term) <= 4:
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", text_low))
    return term in text_low


def evaluate_active_regulatory_filter(
    agents: List[str],
    problem_context: str = "",
    pubchem_map: Optional[Dict[str, Dict[str, Any]]] = None,
    echa_screening: Optional[Dict[str, Any]] = None,
    efsa_screening: Optional[Dict[str, Any]] = None,
    sector_regime: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Filtro regulatório ativo ECHA (SVHC / Anexo XVII) + EFSA OpenFoodTox (Reg. UE 10/2011 & 1935/2004).
    Bloqueia ativamente candidatos com PFAS, D4/D5/D6, CMR H360/H361, ftalatos restritos, BPA ou microplásticos Entrada 78.
    """
    pubchem_map = pubchem_map or {}
    echa_results = (echa_screening or {}).get("results") if isinstance(echa_screening, dict) else {}
    if not isinstance(echa_results, dict):
        echa_results = {}
    efsa_results = (efsa_screening or {}).get("results") if isinstance(efsa_screening, dict) else {}
    if not isinstance(efsa_results, dict):
        efsa_results = {}

    process_rules = (sector_regime or {}).get("process_rules") or {}
    exempt_cmr = {x.lower() for x in process_rules.get("exempt_cmr_agents", [])}
    ctx_low = (problem_context or "").lower()
    is_fcm_context = any(
        k in ctx_low
        for k in ("alimentar", "food", "1935/2004", "10/2011", "ppwr", "embalag", "packaging", "takeaway", "efsa")
    )

    blocked_reasons: List[str] = []
    warnings: List[str] = []
    blocked_agents: List[str] = []
    echa_flags: List[str] = []
    efsa_flags: List[str] = []

    for ag in agents or []:
        ag_low = str(ag or "").strip().lower()
        if not ag_low:
            continue

        # Proteção explícita para sílica amorfa (SiO2) no Setor 4 / quando permitido
        if process_rules.get("allow_amorphous_silica") and (
            ag_low in exempt_cmr or "silicon dioxide" in ag_low or "amorphous silica" in ag_low or ag_low in ("silica", "sio2", "sílica")
        ):
            continue

        ag_blocked = False

        # 1) Resultados ativos do conector ECHA
        echa_rec = echa_results.get(ag) or echa_results.get(ag_low)
        if isinstance(echa_rec, dict) and echa_rec.get("blocked"):
            ag_blocked = True
            for r in echa_rec.get("reasons") or []:
                if r not in blocked_reasons:
                    blocked_reasons.append(r)
            for cat in echa_rec.get("categories") or []:
                flag = f"{ag}:{cat}"
                if flag not in echa_flags:
                    echa_flags.append(flag)

        # 2) Resultados ativos do conector EFSA OpenFoodTox
        efsa_rec = efsa_results.get(ag) or efsa_results.get(ag_low)
        if isinstance(efsa_rec, dict) and efsa_rec.get("blocked"):
            efsa_cats = list(efsa_rec.get("categories") or [])
            hard_efsa = any(
                c in ("PFAS_FOOD_CONTACT", "SILOXANES_D4_D5_D6_FCM", "CMR_H360_H361_FCM", "BISPHENOL_FCM_BAN", "PHTHALATES_FCM", "EFSA_OPENFOODTOX_API_RESTRICTED")
                for c in efsa_cats
            )
            if is_fcm_context or hard_efsa:
                ag_blocked = True
                for r in efsa_rec.get("reasons") or []:
                    if r not in blocked_reasons:
                        blocked_reasons.append(r)
                for cat in efsa_cats:
                    flag = f"{ag}:{cat}"
                    if flag not in efsa_flags:
                        efsa_flags.append(flag)
            else:
                for r in efsa_rec.get("reasons") or []:
                    if r not in warnings:
                        warnings.append(r)

        # 3) Verificação determinística direta (garante bloqueio mesmo sem pré-consulta aos conectores)
        for rule in ACTIVE_ECHA_EFSA_BANNED_CLASSES:
            if any(_match_active_banned_term(t, ag_low) for t in rule["terms"]):
                ag_blocked = True
                msg = f"[{rule['code']}] Agente '{ag}': {rule['reason']}"
                if msg not in blocked_reasons:
                    blocked_reasons.append(msg)
                flag = f"{ag}:{rule['code']}"
                if flag not in echa_flags:
                    echa_flags.append(flag)

        # 4) Verificação ativa de frases GHS CMR H360 / H361 (PubChem GHS)
        pc = pubchem_map.get(ag) or pubchem_map.get(ag_low) or {}
        h_codes = [str(h).strip().upper() for h in ((pc.get("ghs") or {}).get("h_codes") or []) if h]
        cmr_h = [h for h in h_codes if h.startswith(("H360", "H361"))]
        if cmr_h:
            ag_blocked = True
            msg = f"[echa_cmr_h360_h361] Agente '{ag}' bloqueado pelo filtro ativo ECHA/EFSA por classificação CMR ({', '.join(sorted(set(cmr_h)))})."
            if msg not in blocked_reasons:
                blocked_reasons.append(msg)
            flag = f"{ag}:CMR_{'_'.join(sorted(set(cmr_h)))}"
            if flag not in echa_flags:
                echa_flags.append(flag)

        if ag_blocked and ag not in blocked_agents:
            blocked_agents.append(ag)

    return {
        "compliant": len(blocked_reasons) == 0,
        "blocked_reasons": blocked_reasons,
        "warnings": warnings,
        "blocked_agents": blocked_agents,
        "echa_flags": echa_flags,
        "efsa_flags": efsa_flags,
        "providers_enforced": ["echa_reach", "efsa_openfoodtox"],
    }


def evaluate_sector_chemical_compliance(
    agents: List[str],
    sector_regime: Dict[str, Any],
    pubchem_map: Optional[Dict[str, Dict[str, Any]]] = None,
    process_context: str = "",
    echa_screening: Optional[Dict[str, Any]] = None,
    efsa_screening: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Avalia regras químicas setoriais explícitas + filtro regulatório ativo ECHA/EFSA:
    - Filtro ativo ECHA/EFSA: bloqueia PFAS, D4/D5/D6, CMR H360/H361, ftalatos restritos, BPA e microplásticos Entrada 78.
    - Setor 4 (Calçado/Borrachas): NÃO bloqueia sílica amorfa (SiO2) como risco CMR crítico.
    - Setor 6 (Cosmética/Detergentes): bloqueia ingredientes com sinal GHS 'Danger' e H360/H361/H370/H372, além de D4/D5/D6.
    - Setor 2 (Têxteis): bloqueia DMF, isocianatos livres e ceras alimentares de papel.
    - Setor 3 (Plásticos): distingue extrusão em fundido (>200 °C) vs coating pós-extrusão para PVOH/quitosano.
    """
    pubchem_map = pubchem_map or {}
    sector_key = str(sector_regime.get("sector_key", ""))
    process_rules = sector_regime.get("process_rules") or {}
    exempt_cmr = {x.lower() for x in process_rules.get("exempt_cmr_agents", [])}
    blocked_h_codes = set(process_rules.get("block_ghs_danger_h_codes", []))

    blocked_reasons: List[str] = []
    warnings: List[str] = []
    exempted_agents: List[str] = []

    # Filtro regulatório ativo global ECHA (SVHC / Anexo XVII) + EFSA OpenFoodTox
    active_reg = evaluate_active_regulatory_filter(
        agents=agents,
        problem_context=process_context,
        pubchem_map=pubchem_map,
        echa_screening=echa_screening,
        efsa_screening=efsa_screening,
        sector_regime=sector_regime,
    )
    blocked_reasons.extend(active_reg.get("blocked_reasons") or [])
    warnings.extend(active_reg.get("warnings") or [])

    for ag in agents:
        ag_low = ag.lower().strip()

        # Setor 4: proteção explícita para sílica amorfa (SiO2)
        if process_rules.get("allow_amorphous_silica") and (
            ag_low in exempt_cmr or "silicon dioxide" in ag_low or "silica" in ag_low or "sio2" in ag_low
        ):
            exempted_agents.append(ag)
            continue

        pc = pubchem_map.get(ag) or {}
        ghs = pc.get("ghs") or {}
        signal = str(ghs.get("signal", ""))
        h_codes = [str(h).upper() for h in (ghs.get("h_codes") or [])]

        # Setor 6: bloquear GHS Danger com H360, H361, H370, H372
        if sector_key == "sector_6_cosmetics_detergents" and blocked_h_codes:
            matched_h = [h for h in h_codes if any(h.startswith(code) for code in blocked_h_codes)]
            if signal == "Danger" and matched_h:
                msg = f"Setor 6 (Cosmética/Detergentes): '{ag}' bloqueado por GHS 'Danger' com toxicidade reprodutiva/sistémica ({', '.join(matched_h)})."
                if msg not in blocked_reasons:
                    blocked_reasons.append(msg)
            elif matched_h:
                msg = f"Setor 6 (Cosmética/Detergentes): '{ag}' sinalizado com frases críticas ({', '.join(matched_h)})."
                if msg not in blocked_reasons:
                    blocked_reasons.append(msg)
            for sil in process_rules.get("ban_cyclic_siloxanes", []):
                if re.search(rf"(?<![a-z0-9]){re.escape(sil)}(?![a-z0-9])", ag_low):
                    msg = f"Setor 6 (REACH Entrada 78 / ECHA): siloxano cíclico restrito '{ag}' bloqueado."
                    if msg not in blocked_reasons:
                        blocked_reasons.append(msg)
                    break

    # Setor 3: alerta/bloqueio térmico extrusão >200 °C vs coating pós-extrusão
    if sector_key == "sector_3_plastics_packaging":
        proc_mode = process_rules.get("process_mode", "melt_extrusion")
        ctx_low = process_context.lower()
        is_post_coat = proc_mode == "post_extrusion_coating" or any(
            k in ctx_low for k in ("pós-extrusão", "post-extrusion", "revestimento offline")
        )
        melt_sensitive = process_rules.get("melt_sensitive_polymers", [])
        for ag in agents:
            ag_low = ag.lower()
            if any(ms in ag_low for ms in melt_sensitive):
                if is_post_coat:
                    warnings.append(
                        f"Setor 3 (Coating pós-extrusão <140 °C): '{ag}' válido apenas como revestimento superficial pós-extrusão (não adicionar na tremonha de extrusão em fundido >200 °C)."
                    )
                else:
                    warnings.append(
                        f"Restrição de processo Setor 3 (Extrusão em fundido >200 °C): '{ag}' degrada acima de 200 °C — usar apenas em camada de coating pós-extrusão (<140 °C), nunca em blend fundido direto."
                    )

    return {
        "compliant": len(blocked_reasons) == 0,
        "blocked_reasons": blocked_reasons,
        "warnings": warnings,
        "exempted_cmr_agents": exempted_agents,
        "echa_flags": active_reg.get("echa_flags") or [],
        "efsa_flags": active_reg.get("efsa_flags") or [],
    }


def detect_physical_contradictions(problem_text: str) -> List[str]:
    """Deteta contradições físicas, termodinâmicas ou regulamentares impossíveis."""
    low = problem_text.lower()
    contradictions: List[str] = []

    if (
        any(k in low for k in ["solúvel em água", "water-soluble", "dissolve em água", "water soluble"])
        and any(k in low for k in ["wvtr <", "alta barreira ao vapor de água", "impermeável", "water vapor barrier"])
        and any(k in low for k in ["sem revestimento", "without coating", "no coating", "sem camada", "puro"])
    ):
        contradictions.append(
            "Contradição termodinâmica: um polímero hidrofílico rapidamente solúvel em água a temperatura ambiente não pode simultaneamente apresentar barreira elevada ao vapor de água (WVTR ultra-baixo) sem modificação hidrofóbica ou camada barreira protetora."
        )

    temp_matches = re.findall(r"(\d{3,4})\s*°?\s*c\b", low)
    for t_str in temp_matches:
        temp_val = int(t_str)
        if temp_val >= 450 and any(k in low for k in ["polímero", "biopolímero", "bio-based", "celulose", "plástico", "cortiça", "resina orgânica", "pcr", "pe", "pet"]):
            contradictions.append(
                f"Impossibilidade térmica: matrizes poliméricas orgânicas ou celulósicas sofrem pirólise/degradação estrutural severa antes de atingir {temp_val} °C."
            )

    if any(k in low for k in ["pfas-free", "sem pfas", "isento de flúor", "fluorine-free"]) and any(
        k in low for k in ["usar ptfe", "com pfos", "com pfoa", "fluoropolímero obrigatório", "with ptfe"]
    ):
        contradictions.append(
            "Contradição regulamentar: não é possível formular com PTFE ou compostos perfluorados cumprindo simultaneamente requisitos PFAS-free (Art. 5.º PPWR)."
        )

    if any(k in low for k in ["barreira infinita", "permeabilidade zero absoluta", "zero permeability", "espessura zero"]):
        contradictions.append(
            "Impossibilidade física: nenhum revestimento polimérico ou híbrido de espessura finita garante permeação zero absoluta (OTR/WVTR = 0) em regime estacionário."
        )

    return contradictions


def check_regulatory_conflicts(text: str, problem_context: str) -> List[str]:
    """Verifica se uma rota proposta contém substâncias proibidas no contexto do cliente."""
    low_candidate = text.lower()
    low_ctx = problem_context.lower()
    violations: List[str] = []

    neg_prefixes = (
        "sem ", "zero ", "livre de ", "livres de ", "isento de ", "isenta de ", "isentos de ", "isentas de ",
        "free of ", "free from ", "without ", "non-", "não contém ", "ausência de ", "absence of ",
        "substituição de ", "substituir ", "eliminação de ", "eliminar ",
        "alternativa ao ", "alternativas ao ", "replacing ", "replacement of ",
    )

    for rule_name, rule in REGULATORY_EXCLUSIONS.items():
        if any(trig in low_ctx for trig in rule["triggers"]):
            for banned in rule["banned_terms"]:
                pattern = rf"(?<![a-z0-9]){re.escape(banned)}(?![a-z0-9])"
                for m in re.finditer(pattern, low_candidate):
                    ctx_before = low_candidate[max(0, m.start() - 48):m.start()]
                    ctx_after = low_candidate[m.end():min(len(low_candidate), m.end() + 14)]
                    if ctx_after.startswith("-free") or ctx_after.startswith("-ni"):
                        continue
                    if any(neg in ctx_before for neg in neg_prefixes):
                        continue
                    violations.append(f"[{rule_name}] Menção a '{banned}': {rule['reason']}")
                    break

    # Filtro ativo incondicional ECHA/EFSA: PFAS, D4/D5/D6 e CMR H360/H361 são sempre bloqueados quando não negados
    for active_rule in ACTIVE_ECHA_EFSA_BANNED_CLASSES[:3]:
        for banned in active_rule["terms"]:
            pattern = rf"(?<![a-z0-9]){re.escape(banned)}(?![a-z0-9])"
            for m in re.finditer(pattern, low_candidate):
                ctx_before = low_candidate[max(0, m.start() - 48):m.start()]
                ctx_after = low_candidate[m.end():min(len(low_candidate), m.end() + 14)]
                if ctx_after.startswith("-free") or ctx_after.startswith("-ni"):
                    continue
                if any(neg in ctx_before for neg in neg_prefixes):
                    continue
                msg = f"[{active_rule['code']}] Menção a '{banned}': {active_rule['reason']}"
                if msg not in violations:
                    violations.append(msg)
                break
    return violations


def check_thermal_compatibility(
    chemicals: List[str],
    domain: str,
    process_context: str = "",
) -> Tuple[bool, List[str]]:
    """Verifica compatibilidade entre T_deg dos aditivos e T_proc do substrato/processo."""
    profile = SUBSTRATE_PROFILES.get(domain)
    if not profile:
        return True, []
    proc_min, proc_max = profile["processing_temp_c"]

    low_proc = (process_context or "").lower()
    # Setor 3: distinguir extrusão em fundido (>200°C) vs coating pós-extrusão (<140°C)
    is_post_extrusion_coat = domain in ("rpet_polyolefin", "flexible_film_mdo") and any(
        k in low_proc for k in ("pós-extrusão", "post-extrusion", "revestimento offline", "coating pós")
    ) and not any(k in low_proc for k in ("extrusão em fundido", "melt extrusion"))
    if is_post_extrusion_coat:
        proc_min, proc_max = (80.0, 140.0)

    # Setor 5: distinguir cura ambiente (madeira/arquitetónicas/termossensíveis) vs estufa industrial
    if domain == "resins_paints" and any(
        k in low_proc for k in ("madeira", "wood", "arquitetónic", "architectural", "parede", "termossensível", "ambiente")
    ):
        proc_min, proc_max = (15.0, 60.0)

    warnings: List[str] = []
    compatible = True

    for chem in chemicals:
        c_low = chem.lower()
        for known, (t_deg, note) in CHEMICAL_THERMAL_LIMITS.items():
            if known in c_low:
                if proc_min > t_deg + 15.0:
                    compatible = False
                    warnings.append(
                        f"Risco térmico crítico para '{chem}' (~{t_deg:.0f} °C) face ao substrato ({proc_min:.0f}-{proc_max:.0f} °C): {note}"
                    )
                elif proc_max > t_deg:
                    warnings.append(
                        f"Atenção térmica para '{chem}' (limite ~{t_deg:.0f} °C): aplicar preferencialmente em revestimento pós-processamento ou com estabilizante térmico."
                    )
    return compatible, warnings
