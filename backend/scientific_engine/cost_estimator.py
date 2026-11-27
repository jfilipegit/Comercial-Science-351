"""
Avaliação Económica de Formulações Químicas e Ensaios (Mecânicos / Analíticos / Barreira).
Calcula custo estimado na unidade exata da matriz dos 8 setores e atribui patamares de preço
numa escala normalizada de 1 a 5 (incluindo fallback transparente quando o preço exato é difícil de apurar).
"""
from typing import Any, Dict, List, Optional, Tuple

from .knowledge_guardrails import SECTOR_REGIMES, classify_validation_regime


TIER_LABELS: Dict[int, str] = {
    1: "Muito Económico (€)",
    2: "Económico / Competitivo (€€)",
    3: "Intermédio (€€€)",
    4: "Elevado / Especialidade (€€€€)",
    5: "Premium / Nicho (€€€€€)",
}

# Perfis de unidade exata por setor/domínio conforme Matriz Científica dos 8 Setores
PRODUCT_UNIT_PROFILES: Dict[str, Dict[str, Any]] = {
    "sector_1_paper_board": {
        "unit_label": "€/m² de papel/cartão revestido",
        "unit_short": "€/m² papel/cartão",
        "mode": "areal_coating",
        "coat_weight_kg_m2": (0.005, 0.012),  # 5 a 12 g/m² em base seca
        "dosage_by_role": {
            "matrix": (0.45, 0.70),
            "binder": (0.35, 0.65),
            "compatibilizer": (0.05, 0.15),
            "functional": (0.10, 0.30),
            "nanofiller": (0.05, 0.20),
            "surfactant": (0.01, 0.05),
            "preservative": (0.005, 0.02),
        },
        "tier_thresholds": [0.03, 0.07, 0.15, 0.32],
        "notes": "Gramagem seca típica de revestimento barreira em papel/cartão entre 5 e 12 g/m².",
    },
    "sector_2_textiles": {
        "unit_label": "€/m² de têxtil revestido ou €/kg de formulação/adesivo",
        "unit_short": "€/m² têxtil | €/kg adesivo",
        "mode": "per_kg_compound",
        "dosage_by_role": {
            "matrix": (0.25, 0.55),
            "binder": (0.20, 0.50),
            "compatibilizer": (0.02, 0.08),
            "functional": (0.04, 0.15),
            "nanofiller": (0.01, 0.05),
            "surfactant": (0.01, 0.03),
            "preservative": (0.002, 0.01),
        },
        "tier_thresholds": [0.80, 1.90, 3.80, 7.50],
        "notes": "Estimativa de formulação/adesivo de laminação ou acabamento têxtil técnico (aplicação em têxtil/automóvel/calçado).",
    },
    "sector_3_plastics_packaging": {
        "unit_label": "€/kg de composto ou filme",
        "unit_short": "€/kg composto/filme",
        "mode": "per_kg_compound",
        "dosage_by_role": {
            "matrix": (0.20, 0.45),
            "binder": (0.04, 0.12),
            "compatibilizer": (0.015, 0.05),
            "functional": (0.01, 0.04),
            "nanofiller": (0.01, 0.035),
            "surfactant": (0.005, 0.02),
            "preservative": (0.002, 0.01),
        },
        "tier_thresholds": [0.45, 1.15, 2.60, 5.50],
        "notes": "Custo incremental de aditivação, compatibilização em extrusão ou camada barreira pós-extrusão por kg de composto/filme.",
    },
    "sector_4_footwear_rubber": {
        "unit_label": "€/kg de composto elastomérico ou adesivo",
        "unit_short": "€/kg composto/adesivo",
        "mode": "per_kg_compound",
        "dosage_by_role": {
            "matrix": (0.35, 0.65),
            "binder": (0.15, 0.35),
            "compatibilizer": (0.02, 0.06),
            "functional": (0.03, 0.10),
            "nanofiller": (0.05, 0.18),  # sílica amorfa / cargas reforçantes em borracha
            "surfactant": (0.005, 0.02),
            "preservative": (0.002, 0.01),
        },
        "tier_thresholds": [1.20, 2.60, 4.80, 9.00],
        "notes": "Reflete fração elastomérica/adesiva aquosa + cargas reforçantes (ex.: sílica amorfa) em composto de sola ou dispersão.",
    },
    "sector_5_coatings_resins_adhesives": {
        "unit_label": "€/L de tinta/verniz ou €/kg de resina/adesivo",
        "unit_short": "€/L tinta | €/kg resina",
        "mode": "per_liter_liquid",
        "solids_kg_per_liter": (0.35, 0.55),
        "dosage_by_role": {
            "matrix": (0.40, 0.65),
            "binder": (0.40, 0.70),
            "compatibilizer": (0.02, 0.08),
            "functional": (0.05, 0.18),
            "nanofiller": (0.02, 0.08),
            "surfactant": (0.01, 0.04),
            "preservative": (0.003, 0.015),
        },
        "tier_thresholds": [1.50, 3.20, 6.00, 11.50],
        "notes": "Estimativa de matéria-prima ativa por litro de tinta/verniz ou kg de resina/adesivo (35%–55% sólidos/ativos).",
    },
    "sector_6_cosmetics_detergents": {
        "unit_label": "€/L ou €/kg de produto formulado",
        "unit_short": "€/L ou €/kg produto",
        "mode": "per_liter_liquid",
        "solids_kg_per_liter": (0.20, 0.40),
        "dosage_by_role": {
            "matrix": (0.15, 0.35),
            "binder": (0.05, 0.15),
            "compatibilizer": (0.02, 0.06),
            "functional": (0.02, 0.08),
            "nanofiller": (0.01, 0.04),
            "surfactant": (0.15, 0.45),
            "preservative": (0.005, 0.025),
        },
        "tier_thresholds": [0.90, 2.20, 4.80, 10.50],
        "notes": "Estimativa de ingredientes ativos biodegradáveis (tensioativos, reologia e conservantes) por L ou kg formulado.",
    },
    "sector_7_cork_forest": {
        "unit_label": "€/kg de aglomerado/ligante ou €/m² de revestimento",
        "unit_short": "€/kg ligante | €/m²",
        "mode": "per_kg_compound",
        "dosage_by_role": {
            "matrix": (0.15, 0.30),
            "binder": (0.08, 0.18),
            "compatibilizer": (0.01, 0.04),
            "functional": (0.015, 0.05),
            "nanofiller": (0.01, 0.03),
            "surfactant": (0.005, 0.015),
            "preservative": (0.002, 0.01),
        },
        "tier_thresholds": [0.60, 1.40, 3.00, 6.00],
        "notes": "Calculado para incorporação típica de 8%–18% m/m de bio-ligante sobre granulado de cortiça ou compósito florestal.",
    },
    "sector_8a_agrofood_ingredients": {
        "unit_label": "€/kg de extrato/ingrediente",
        "unit_short": "€/kg extrato/ingrediente",
        "mode": "per_kg_compound",
        "dosage_by_role": {
            "matrix": (0.30, 0.60),
            "binder": (0.15, 0.35),
            "compatibilizer": (0.02, 0.08),
            "functional": (0.10, 0.35),
            "nanofiller": (0.02, 0.06),
            "surfactant": (0.02, 0.10),
            "preservative": (0.005, 0.02),
        },
        "tier_thresholds": [1.50, 4.00, 9.00, 18.00],
        "notes": "Estimativa de custo de purificação/formulação por kg de extrato ou ingrediente valorizado.",
    },
    "sector_8b_food_packaging": {
        "unit_label": "€/m² ou €/kg",
        "unit_short": "€/m² ou €/kg",
        "mode": "areal_coating",
        "coat_weight_kg_m2": (0.006, 0.015),
        "dosage_by_role": {
            "matrix": (0.40, 0.65),
            "binder": (0.30, 0.60),
            "compatibilizer": (0.05, 0.15),
            "functional": (0.10, 0.25),
            "nanofiller": (0.04, 0.15),
            "surfactant": (0.01, 0.04),
            "preservative": (0.005, 0.02),
        },
        "tier_thresholds": [0.04, 0.09, 0.20, 0.45],
        "notes": "Revestimento ou estrutura de embalagem alimentar conforme Reg. (UE) 1935/2004 e 10/2011.",
    },
    "sector_9_automotive_polymers": {
        "unit_label": "€/kg de composto ou peça técnica automóvel",
        "unit_short": "€/kg composto/peça",
        "mode": "per_kg_compound",
        "dosage_by_role": {
            "matrix": (0.35, 0.65),
            "binder": (0.10, 0.25),
            "compatibilizer": (0.02, 0.07),
            "functional": (0.02, 0.08),
            "nanofiller": (0.02, 0.12),
            "surfactant": (0.005, 0.02),
            "preservative": (0.002, 0.01),
        },
        "tier_thresholds": [0.90, 2.20, 4.50, 9.00],
        "notes": "Composto ou peça técnica automóvel PP/PA/PU compatibilizada sob Diretiva ELV / VDA 278.",
    },
    "generic": {
        "unit_label": "€/kg de produto formulado",
        "unit_short": "€/kg produto",
        "mode": "per_kg_compound",
        "dosage_by_role": {
            "matrix": (0.25, 0.55),
            "binder": (0.10, 0.30),
            "compatibilizer": (0.02, 0.07),
            "functional": (0.03, 0.10),
            "nanofiller": (0.01, 0.05),
            "surfactant": (0.02, 0.08),
            "preservative": (0.005, 0.02),
        },
        "tier_thresholds": [1.00, 2.50, 5.50, 11.00],
        "notes": "Estimativa indicativa B2B de ativos funcionais por kg de produto formulado.",
    },
}

# Aliases de domínio legado -> chave da matriz dos 8 setores
DOMAIN_TO_UNIT_PROFILE: Dict[str, str] = {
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

# Preços industriais indicativos B2B na Europa (EUR/kg matéria-prima ativa)
# Tuple: (raw_low_eur_kg, raw_high_eur_kg, role_class, tier_1_5, confidence)
CHEMICAL_COST_BENCHMARKS: Dict[str, Tuple[float, float, str, int, str]] = {
    "chitosan": (18.0, 45.0, "binder", 4, "indicative"),
    "polyvinyl alcohol": (2.8, 5.5, "binder", 2, "indicative"),
    "carboxymethyl cellulose": (2.2, 4.8, "binder", 2, "indicative"),
    "cellulose nanofibril": (22.0, 65.0, "nanofiller", 4, "wide_estimate"),
    "nanocrystalline cellulose": (30.0, 90.0, "nanofiller", 5, "wide_estimate"),
    "cellulose acetate": (3.5, 6.5, "matrix", 3, "indicative"),
    "montmorillonite": (3.0, 9.0, "nanofiller", 3, "indicative"),
    "kaolin": (0.25, 0.85, "functional", 1, "indicative"),
    "bentonite": (0.30, 1.10, "functional", 1, "indicative"),
    "halloysite": (8.0, 25.0, "nanofiller", 4, "wide_estimate"),
    "silicon dioxide": (2.5, 8.0, "nanofiller", 2, "indicative"),
    "tetraethoxysilane": (5.5, 12.0, "functional", 3, "indicative"),
    "organosilane": (9.0, 22.0, "compatibilizer", 4, "indicative"),
    "citric acid": (1.2, 2.5, "preservative", 1, "indicative"),
    "carnauba wax": (6.5, 14.0, "functional", 3, "indicative"),
    "beeswax": (7.0, 15.0, "functional", 3, "indicative"),
    "candelilla wax": (7.5, 16.0, "functional", 3, "indicative"),
    "rosin": (1.8, 4.0, "functional", 2, "indicative"),
    "epoxidized soybean oil": (2.0, 3.8, "compatibilizer", 2, "indicative"),
    "epoxidized linseed oil": (2.8, 5.0, "compatibilizer", 2, "indicative"),
    "castor oil": (2.2, 4.5, "binder", 2, "indicative"),
    "maleic anhydride": (3.2, 6.2, "compatibilizer", 2, "indicative"),
    "glycidyl methacrylate": (7.5, 16.0, "compatibilizer", 4, "indicative"),
    "zinc oxide": (2.8, 6.5, "functional", 2, "indicative"),
    "lignin": (0.8, 2.5, "binder", 1, "indicative"),
    "tannic acid": (12.0, 28.0, "functional", 4, "indicative"),
    "vanillin": (14.0, 32.0, "binder", 4, "indicative"),
    "cardanol": (2.5, 5.5, "binder", 2, "indicative"),
    "glycerol": (0.8, 1.8, "functional", 1, "indicative"),
    "sorbitol": (1.1, 2.4, "functional", 1, "indicative"),
    "sodium alginate": (8.5, 19.0, "binder", 3, "indicative"),
    "starch": (0.9, 2.2, "matrix", 1, "indicative"),
    "polylactic acid": (2.4, 4.2, "matrix", 2, "indicative"),
    "polyhydroxyalkanoate": (5.5, 11.0, "matrix", 4, "indicative"),
    "polyhydroxybutyrate": (5.0, 10.5, "matrix", 4, "indicative"),
    "polybutylene succinate": (3.8, 6.8, "matrix", 3, "indicative"),
    "polybutylene adipate terephthalate": (3.2, 5.8, "matrix", 3, "indicative"),
    "polycaprolactone": (6.0, 11.5, "matrix", 3, "indicative"),
    "polyethylene furanoate": (7.0, 15.0, "matrix", 4, "wide_estimate"),
    "itaconic acid": (2.5, 5.0, "binder", 2, "indicative"),
    "azelaic acid": (4.5, 9.0, "binder", 3, "indicative"),
    "sebacic acid": (3.8, 7.5, "binder", 3, "indicative"),
    "zein": (18.0, 40.0, "binder", 4, "indicative"),
    "shellac": (9.0, 22.0, "binder", 3, "indicative"),
    "calcium carbonate": (0.15, 0.45, "functional", 1, "indicative"),
    "acrylic": (2.2, 4.8, "binder", 2, "indicative"),
    "acrylic acid": (1.8, 3.6, "binder", 2, "indicative"),
    "polyester": (2.5, 5.2, "binder", 2, "indicative"),
    "cyclic carbonate": (6.5, 14.0, "binder", 4, "wide_estimate"),
    "phytic acid": (11.0, 26.0, "functional", 4, "indicative"),
    "graphene oxide": (150.0, 550.0, "nanofiller", 5, "wide_estimate"),
    "polydimethylsiloxane": (4.5, 10.5, "functional", 3, "indicative"),
    "natural rubber": (1.8, 3.5, "matrix", 2, "indicative"),
    "alkyl polyglucoside": (2.5, 5.2, "surfactant", 2, "indicative"),
    "rhamnolipid": (35.0, 110.0, "surfactant", 5, "wide_estimate"),
    "sophorolipid": (22.0, 65.0, "surfactant", 4, "wide_estimate"),
    "cocamidopropyl betaine": (1.6, 3.4, "surfactant", 1, "indicative"),
    "xanthan gum": (3.5, 7.5, "surfactant", 2, "indicative"),
    "guar gum": (2.2, 5.0, "surfactant", 2, "indicative"),
    "cyclodextrin": (9.0, 24.0, "functional", 4, "indicative"),
    "curcumin": (25.0, 70.0, "preservative", 5, "wide_estimate"),
    "indigo": (12.0, 30.0, "functional", 4, "indicative"),
    "pectin": (9.0, 18.0, "binder", 3, "indicative"),
    "carrageenan": (8.0, 16.0, "binder", 3, "indicative"),
    "potassium sorbate": (3.2, 6.0, "preservative", 2, "indicative"),
    "sodium benzoate": (1.5, 3.2, "preservative", 1, "indicative"),
    "sorbitan": (2.6, 5.2, "surfactant", 2, "indicative"),
    "lecithin": (2.5, 5.5, "surfactant", 2, "indicative"),
    "silicone": (4.5, 11.0, "binder", 3, "indicative"),
    "alumina": (1.5, 4.5, "matrix", 2, "indicative"),
    "zirconia": (22.0, 60.0, "matrix", 5, "indicative"),
    "silicon carbide": (4.0, 12.0, "matrix", 3, "indicative"),
    "stearic acid": (1.4, 2.8, "functional", 1, "indicative"),
    "oleic acid": (1.6, 3.2, "functional", 2, "indicative"),
    "polyethylene glycol": (1.5, 3.4, "functional", 1, "indicative"),
    "titanium dioxide": (2.6, 4.8, "functional", 2, "indicative"),
    "talc": (0.35, 1.0, "functional", 1, "indicative"),
    "polyurethane": (3.0, 6.5, "binder", 3, "indicative"),
    "waterborne polyurethane": (3.8, 7.5, "binder", 3, "indicative"),
    "bio-polyurethane": (4.5, 9.0, "binder", 3, "indicative"),
    "thermoplastic polyurethane": (3.5, 7.0, "matrix", 3, "indicative"),
    "polyamide": (3.2, 6.8, "matrix", 3, "indicative"),
    "polyphenols": (15.0, 42.0, "functional", 4, "indicative"),
    "gelatin": (4.5, 10.0, "binder", 3, "indicative"),
    "urea": (0.4, 1.0, "functional", 1, "indicative"),
}

# Custos laboratoriais indicativos por ensaio normalizado (EUR por série de campanha TRL 4-6)
# Tuple: (keyword_match, category, eur_low, eur_high, cost_basis)
# category: "mechanical" | "barrier_surface" | "analytical_bio"
TEST_COST_BENCHMARKS: List[Tuple[str, str, int, int, str]] = [
    ("d638", "mechanical", 250, 450, "Ensaio mecânico de tração (5–10 provetes)"),
    ("d882", "mechanical", 220, 400, "Tração em filmes finos MD/TD"),
    ("527", "mechanical", 250, 450, "Tração ISO 527 em polímeros/filmes"),
    ("d256", "mechanical", 220, 380, "Impacto Izod com entalhe"),
    ("180", "mechanical", 220, 380, "Impacto Izod ISO 180"),
    ("d1709", "mechanical", 220, 380, "Impacto por dardo em queda livre"),
    ("d1238", "mechanical", 150, 280, "Índice de fluidez / reologia capilar"),
    ("1133", "mechanical", 150, 280, "Índice de fluidez MFI (ISO 1133)"),
    ("d1922", "mechanical", 200, 360, "Rasgo Elmendorf & resistência à dobragem"),
    ("mit fold", "mechanical", 200, 350, "Resistência à dobragem MIT Fold"),
    ("d2794", "mechanical", 260, 460, "Deformação por impacto e dobragem em cunha"),
    ("tm411", "mechanical", 240, 420, "Descolagem / Peel Strength (SATRA TM411)"),
    ("2411", "mechanical", 240, 420, "Peel Strength de laminados têxteis (ISO 2411)"),
    ("17708", "mechanical", 240, 420, "Adesão sola-corte (ISO 17708)"),
    ("4649", "mechanical", 220, 390, "Abrasão DIN de elastómeros"),
    ("20344", "mechanical", 280, 500, "Flexão contínua / Ross Flex"),
    ("d1052", "mechanical", 280, 500, "Resistência à fadiga Ross Flex (ASTM D1052)"),
    ("d2240", "mechanical", 120, 220, "Dureza Shore A/D"),
    ("7619", "mechanical", 120, 220, "Dureza Shore ISO 7619"),
    ("d3363", "mechanical", 150, 280, "Dureza ao lápis / abrasão húmida"),
    ("7322", "mechanical", 260, 480, "Compressibilidade e recuperação elástica (ISO 7322)"),
    ("taber", "mechanical", 280, 490, "Abrasão superficial Taber (ASTM D4060 / ISO 5470)"),
    ("d4060", "mechanical", 280, 490, "Abrasão Taber"),
    ("d1037", "mechanical", 260, 460, "Tração perpendicular e flexão"),
    ("dma", "mechanical", 450, 850, "Análise Dinâmico-Mecânica (varrimento térmico)"),
    ("c147", "mechanical", 320, 600, "Pressão hidrostática interna em vidro"),
    ("c149", "mechanical", 300, 550, "Risco (Scratch) e coeficiente de atrito"),
    ("c148", "mechanical", 280, 500, "Impacto pendular e choque térmico"),
    ("12947", "mechanical", 340, 620, "Abrasão Martindale (ISO 12947)"),
    ("13934", "mechanical", 220, 380, "Tração e alongamento de tecidos"),
    ("f904", "mechanical", 220, 400, "Força de selagem térmica e delaminação"),
    ("f88", "mechanical", 220, 400, "Força de selagem térmica ASTM F88"),
    ("6330", "barrier_surface", 260, 480, "Lavagem normalizada ISO 6330"),
    ("1419", "mechanical", 320, 580, "Envelhecimento térmico e hidrólise (ISO 1419)"),
    ("hidrólise", "mechanical", 320, 580, "Envelhecimento térmico e resistência à hidrólise"),
    ("d3359", "barrier_surface", 140, 260, "Adesão por corte em grelha (Cross-Hatch)"),
    ("t559", "barrier_surface", 180, 320, "Kit Test óleo/gordura (TAPPI T559)"),
    ("cobb60", "barrier_surface", 150, 280, "Absorção de água Cobb60 (ISO 535)"),
    ("repulpab", "analytical_bio", 320, 580, "Repulpabilidade / reciclabilidade de fibra"),
    ("f1249", "barrier_surface", 420, 780, "Permeabilidade WVTR / OTR instrumentada"),
    ("d3985", "barrier_surface", 420, 780, "Permeabilidade OTR / WVTR"),
    ("d7334", "barrier_surface", 160, 300, "Ângulo de contacto superficial"),
    ("4920", "barrier_surface", 180, 340, "Spray Test de repelência à água"),
    ("b117", "barrier_surface", 380, 700, "Corrosão / névoa salina / impedância EIS"),
    ("d5402", "barrier_surface", 140, 250, "Resistência a solventes (MEK Rubs)"),
    ("d4287", "analytical_bio", 180, 360, "Reologia rotacional / Brookfield"),
    ("3219", "analytical_bio", 180, 360, "Viscosidade rotacional ISO 3219"),
    ("11890", "analytical_bio", 340, 620, "Teor de COVs ISO 11890"),
    ("22196", "analytical_bio", 450, 820, "Eficácia antimicrobiana / preservação ISO 22196"),
    ("vda 278", "analytical_bio", 580, 980, "Emissões COV e Fogging automóvel (VDA 278)"),
    ("301b", "analytical_bio", 2200, 3800, "Biodegradabilidade pronta OECD 301B (28 dias)"),
    ("11930", "analytical_bio", 650, 1200, "Teste de desafio conservante ISO 11930"),
    ("d2574", "analytical_bio", 550, 950, "Estabilidade microbiológica in-can (ASTM D2574)"),
    ("estabilidade acelerada", "analytical_bio", 350, 650, "Estabilidade acelerada (40 °C / 75% RH)"),
    ("entrada 78", "analytical_bio", 420, 780, "Auditoria microplásticos/D4-D6 REACH Entrada 78"),
    ("717-1", "analytical_bio", 380, 680, "Emissões de formaldeído EN 717-1 / ISO 16000"),
    ("20752", "analytical_bio", 360, 640, "Controlo sensorial / TCA enológico"),
    ("extração", "analytical_bio", 280, 520, "Rendimento de extração e balanço de massa"),
    ("efsa", "analytical_bio", 450, 850, "Dossier técnico de conformidade EFSA"),
    ("1935/2004", "analytical_bio", 650, 1250, "Migração global/específica Reg. UE 1935/2004 e 10/2011"),
    ("gc-ms", "analytical_bio", 380, 720, "Análise cromatográfica (GC-MS / HPLC / COVs)"),
    ("hplc", "analytical_bio", 350, 680, "Identificação química e pureza (HPLC/FTIR)"),
    ("tga", "analytical_bio", 280, 520, "Estabilidade térmica TGA / DSC"),
    ("zeta", "analytical_bio", 220, 400, "Estabilidade coloidal e potencial Zeta"),
]


def _tier_from_value(value: float, thresholds: List[float]) -> int:
    for idx, th in enumerate(thresholds, start=1):
        if value <= th:
            return idx
    return 5


def _infer_unknown_chemical_tier(chem_key: str) -> Tuple[int, str, str]:
    """Classifica patamar 1-5 quando o preço exato B2B não consta da base de referência."""
    low = chem_key.lower()
    if any(k in low for k in ["nano", "graphene", "peptide", "enzyme", "rhamno", "fullerene", "quantum", "zircon"]):
        return 5, "nanofiller", "Composto emergente/especialidade sem cotação padrão (patamar premium estimado)."
    if any(k in low for k in ["silane", "methacrylate", "chitosan", "lactide", "furanoate", "alkaloid", "polyphenol"]):
        return 4, "functional", "Especialidade química sem cotação direta (patamar elevado estimado)."
    if any(k in low for k in ["acid", "ester", "wax", "gum", "resin", "oxide", "polymer", "glycol"]):
        return 3, "functional", "Sem cotação direta; patamar intermédio atribuído por família química."
    return 3, "functional", "Preço unitário exato dependente de especificação/fornecedor (patamar estimado)."


def _classify_test_cost(test: Dict[str, str]) -> Dict[str, Any]:
    std = test.get("standard", "")
    name = test.get("name", "")
    hay = f"{std} {name}".lower()

    for kw, cat, low_eur, high_eur, basis in TEST_COST_BENCHMARKS:
        if kw in hay:
            return {
                "standard": std,
                "name": name,
                "category": cat,
                "eur_low": low_eur,
                "eur_high": high_eur,
                "cost_basis": basis,
            }

    if any(k in hay for k in ["tração", "tensile", "impact", "izod", "rasgo", "abras", "flex", "peel", "descolagem", "compress", "shore", "mfi", "selagem"]):
        return {
            "standard": std,
            "name": name,
            "category": "mechanical",
            "eur_low": 240,
            "eur_high": 450,
            "cost_basis": "Ensaio mecânico normalizado (estimativa laboratorial indicativa)",
        }
    if any(k in hay for k in ["wvtr", "otr", "barreira", "contacto", "corros", "lavagem", "cobb"]):
        return {
            "standard": std,
            "name": name,
            "category": "barrier_surface",
            "eur_low": 250,
            "eur_high": 500,
            "cost_basis": "Ensaio instrumental de barreira/superfície",
        }
    return {
        "standard": std,
        "name": name,
        "category": "analytical_bio",
        "eur_low": 240,
        "eur_high": 460,
        "cost_basis": "Caracterização analítica / estabilidade físico-química",
    }


def _resolve_unit_profile(
    domain: str,
    regime: Dict[str, Any],
) -> Tuple[str, Dict[str, Any]]:
    """
    Resolve o perfil de unidade exato da matriz dos 8 setores.
    Nunca devolve '€/m² de papel' fora do Setor 1 (Papel) ou Setor 8b (Embalagem Alimentar).
    """
    skey = str(regime.get("sector_key") or "")
    if skey in PRODUCT_UNIT_PROFILES:
        return skey, PRODUCT_UNIT_PROFILES[skey]

    mapped_key = DOMAIN_TO_UNIT_PROFILE.get(domain, "generic")
    profile = dict(PRODUCT_UNIT_PROFILES.get(mapped_key, PRODUCT_UNIT_PROFILES["generic"]))

    # Se o regime trouxe explicitamente cost_unit da matriz de 8 setores, garantir correspondência exata
    if regime.get("cost_unit"):
        profile["unit_label"] = regime["cost_unit"]
    if regime.get("cost_unit_short"):
        profile["unit_short"] = regime["cost_unit_short"]

    return mapped_key, profile


def evaluate_candidate_cost(
    agents: List[str],
    agent_display_names: Optional[Dict[str, str]] = None,
    domain: str = "generic",
    regime: Optional[Dict[str, Any]] = None,
    selected_tests: Optional[List[Dict[str, str]]] = None,
    cae: str = "",
    sector: str = "",
    substrate: str = "",
    challenge: str = "",
) -> Dict[str, Any]:
    """
    Avalia o custo de cada formulação candidata com unidade estritamente alinhada à matriz dos 8 setores:
    1. Custo dos componentes químicos na unidade exata do setor (ou patamar 1-5 se incerto);
    2. Custo dos ensaios mecânicos (caso existam) e demais ensaios de validação;
    3. Patamar global de preço (1 a 5) para apoiar a decisão comercial.
    """
    agent_display_names = agent_display_names or {}

    if regime is None or not regime.get("sector_key"):
        inferred_regime = classify_validation_regime(
            substrate=substrate,
            challenge=challenge,
            domain=domain,
            cae=cae,
            sector=sector,
        )
        if regime:
            # Preservar flags explícitas do caller (ex.: requires_mechanics em testes unitários)
            merged_regime = dict(inferred_regime)
            merged_regime.update({k: v for k, v in regime.items() if v is not None})
            resolved_regime = merged_regime
        else:
            resolved_regime = inferred_regime
    else:
        resolved_regime = regime

    sector_key, profile = _resolve_unit_profile(domain, resolved_regime)
    exact_unit_label = (
        SECTOR_REGIMES.get(sector_key, {}).get("cost_unit")
        or profile["unit_label"]
    )
    exact_unit_short = (
        SECTOR_REGIMES.get(sector_key, {}).get("cost_unit_short")
        or profile["unit_short"]
    )

    dosage_map: Dict[str, Tuple[float, float]] = profile["dosage_by_role"]
    mode = profile["mode"]

    if mode == "areal_coating":
        mult_low, mult_high = profile["coat_weight_kg_m2"]
    elif mode == "per_liter_liquid":
        mult_low, mult_high = profile["solids_kg_per_liter"]
    else:
        mult_low, mult_high = 1.0, 1.0

    component_items: List[Dict[str, Any]] = []
    priced_count = 0
    wide_estimate_count = 0
    unit_cost_low = 0.0
    unit_cost_high = 0.0
    comp_tiers: List[int] = []

    n_agents = max(len(agents), 1)
    norm_factor = 1.0 if n_agents <= 2 else (2.4 / n_agents)

    for ag in agents:
        disp = agent_display_names.get(ag, ag.title())
        bench = CHEMICAL_COST_BENCHMARKS.get(ag.lower())
        if bench:
            raw_low, raw_high, role_cls, raw_tier, conf = bench
            priced_count += 1
            if conf == "wide_estimate":
                wide_estimate_count += 1
            d_low, d_high = dosage_map.get(role_cls, (0.02, 0.08))
            d_low *= norm_factor
            d_high *= norm_factor

            contrib_low = round(raw_low * d_low * mult_low, 4)
            contrib_high = round(raw_high * d_high * mult_high, 4)
            unit_cost_low += contrib_low
            unit_cost_high += contrib_high
            comp_tiers.append(raw_tier)

            component_items.append({
                "name": disp,
                "scientific_key": ag,
                "role_class": role_cls,
                "raw_eur_kg_range": [raw_low, raw_high],
                "typical_dosage_pct": [round(d_low * 100, 1), round(d_high * 100, 1)],
                "unit_contribution_eur": [round(contrib_low, 3), round(contrib_high, 3)],
                "price_tier": raw_tier,
                "pricing_confidence": "Estimativa larga" if conf == "wide_estimate" else "Referência B2B",
            })
        else:
            est_tier, role_cls, note = _infer_unknown_chemical_tier(ag)
            tier_raw_ranges = {
                1: (1.2, 3.5),
                2: (2.8, 7.5),
                3: (6.0, 16.0),
                4: (14.0, 42.0),
                5: (32.0, 110.0),
            }
            est_low, est_high = tier_raw_ranges.get(est_tier, (6.0, 16.0))
            d_low, d_high = dosage_map.get(role_cls, (0.02, 0.08))
            d_low *= norm_factor
            d_high *= norm_factor
            contrib_low = round(est_low * d_low * mult_low, 4)
            contrib_high = round(est_high * d_high * mult_high, 4)
            unit_cost_low += contrib_low
            unit_cost_high += contrib_high
            wide_estimate_count += 1
            comp_tiers.append(est_tier)
            component_items.append({
                "name": disp,
                "scientific_key": ag,
                "role_class": role_cls,
                "raw_eur_kg_range": [est_low, est_high],
                "typical_dosage_pct": [round(d_low * 100, 1), round(d_high * 100, 1)],
                "unit_contribution_eur": [round(contrib_low, 3), round(contrib_high, 3)],
                "price_tier": est_tier,
                "pricing_confidence": note,
            })

    priced_ratio = priced_count / n_agents
    exact_unit_cost_available = priced_ratio >= 0.67 and wide_estimate_count < n_agents
    has_numeric_range = bool(agents) and unit_cost_high > 0

    unit_mid = (unit_cost_low + unit_cost_high) / 2.0
    if has_numeric_range and unit_mid > 0:
        components_tier = _tier_from_value(unit_mid, profile["tier_thresholds"])
        if max(comp_tiers, default=1) == 5 and components_tier < 3:
            components_tier = 3
    else:
        avg_t = sum(comp_tiers) / max(len(comp_tiers), 1)
        components_tier = max(1, min(5, int(round(avg_t))))

    decimals = 3 if profile["tier_thresholds"][0] < 0.1 else 2
    unit_range_rounded = (
        [round(unit_cost_low, decimals), round(unit_cost_high, decimals)]
        if has_numeric_range
        else None
    )

    if unit_range_rounded and unit_range_rounded[1] > 0:
        unit_cost_display = (
            f"{unit_range_rounded[0]:.{decimals}f} – {unit_range_rounded[1]:.{decimals}f} {exact_unit_short}"
        )
    else:
        unit_cost_display = "Sob cotação"

    # 2. Avaliação dos Ensaios Mecânicos e restantes ensaios de validação
    tests_to_price = selected_tests if selected_tests is not None else resolved_regime.get("mandatory_tests", [])
    test_items = [_classify_test_cost(t) for t in (tests_to_price or [])]
    mech_items = [t for t in test_items if t["category"] == "mechanical"]
    non_mech_items = [t for t in test_items if t["category"] != "mechanical"]

    mech_low = sum(t["eur_low"] for t in mech_items)
    mech_high = sum(t["eur_high"] for t in mech_items)
    other_low = sum(t["eur_low"] for t in non_mech_items)
    other_high = sum(t["eur_high"] for t in non_mech_items)
    total_test_low = mech_low + other_low
    total_test_high = mech_high + other_high
    total_test_mid = (total_test_low + total_test_high) / 2.0

    testing_tier = _tier_from_value(total_test_mid, [650, 1250, 2200, 3800]) if test_items else 1
    has_mechanical_tests = len(mech_items) > 0
    requires_mechanics = bool(resolved_regime.get("requires_mechanics", False))

    if not requires_mechanics and not has_mechanical_tests:
        mech_note = (
            "Ensaios mecânicos estruturais dispensados neste regime setorial (custo mecânico: 0 €). "
            "Campanha focada em ensaios analíticos, reológicos, de barreira ou biológicos."
        )
    elif has_mechanical_tests:
        mech_note = (
            f"{len(mech_items)} ensaio(s) mecânico(s) aplicável(eis) ({mech_low}–{mech_high} € indicativos)"
            + (f" + {len(non_mech_items)} ensaio(s) de barreira/analítica ({other_low}–{other_high} €)." if non_mech_items else ".")
        )
    else:
        # Caso requires_mechanics == True: nunca declarar "Sem ensaios mecânicos estruturais"
        mech_note = (
            "Regime exige ensaios mecânicos setoriais obrigatórios na campanha laboratorial "
            f"({len(non_mech_items)} ensaio(s) complementar(es) orçamentado(s) em {other_low}–{other_high} €)."
        )

    # 3. Patamar Global (1 a 5): combina matérias-primas (65%) + campanha de ensaios (35%)
    weighted_tier = 0.65 * components_tier + 0.35 * testing_tier
    overall_tier = max(1, min(5, int(round(weighted_tier))))
    overall_label = TIER_LABELS[overall_tier]

    testing_cost_payload = {
        "has_mechanical_tests": has_mechanical_tests,
        "mechanical_tests_count": len(mech_items),
        "mechanical_range_eur": [mech_low, mech_high],
        "other_validation_count": len(non_mech_items),
        "other_validation_range_eur": [other_low, other_high],
        "total_campaign_range_eur": [total_test_low, total_test_high],
        "testing_tier": testing_tier,
        "mechanical_note": mech_note,
        "test_items": test_items,
    }

    if overall_tier <= 2:
        decision_note = (
            f"Custo muito competitivo ({overall_label}): viabilidade económica favorável para adoção industrial rápida."
        )
    elif overall_tier == 3:
        decision_note = (
            f"Patamar intermédio ({overall_label}): relação custo-desempenho equilibrada para adoção industrial."
        )
    else:
        decision_note = build_high_tier_decision_note(
            overall_tier=overall_tier,
            overall_label=overall_label,
            testing_cost=testing_cost_payload,
            current_unit_display=unit_cost_display,
        )

    return {
        "sector_key": sector_key,
        "unit": exact_unit_label,
        "overall_cost_tier": overall_tier,
        "overall_cost_label": overall_label,
        "decision_note": decision_note,
        "unit_cost": {
            "exact_cost_available": exact_unit_cost_available,
            "unit": exact_unit_label,
            "unit_label": exact_unit_label,
            "unit_short": exact_unit_short,
            "estimated_range_eur": unit_range_rounded,
            "display_text": unit_cost_display,
            "components_tier": components_tier,
            "methodology_note": profile["notes"],
        },
        "components_breakdown": component_items,
        "testing_cost": testing_cost_payload,
    }


def format_tests_validation_summary(testing_cost: Dict[str, Any]) -> str:
    """Formata lista e valores indicativos dos ensaios mecânicos/analíticos aplicáveis."""
    test_items = testing_cost.get("test_items") or []
    if test_items:
        parts = [
            f"{ti.get('standard') or ti.get('name')} ({ti.get('eur_low', 0)}–{ti.get('eur_high', 0)} €)"
            for ti in test_items[:5]
        ]
        tot = testing_cost.get("total_campaign_range_eur") or [0, 0]
        if tot and len(tot) == 2 and tot[1] > 0:
            return f"{', '.join(parts)} (campanha estimada: {tot[0]}–{tot[1]} €)."
        return f"{', '.join(parts)}."
    return str(testing_cost.get("mechanical_note") or "Validação laboratorial segundo normas setoriais aplicáveis.")


def build_high_tier_decision_note(
    overall_tier: int,
    overall_label: str,
    testing_cost: Dict[str, Any],
    directive: str = "",
    lower_cost_alt: Optional[Dict[str, Any]] = None,
    current_unit_display: str = "",
) -> str:
    """Gera o Parecer de Decisão Económica dinâmico para Patamares 4 e 5 (sem nunca mandar o utilizador procurar rotas)."""
    val_summary = format_tests_validation_summary(testing_cost)
    if lower_cost_alt:
        alt_title = str(lower_cost_alt.get("title") or "Rota otimizada").strip()
        alt_tier = int(lower_cost_alt.get("overall_cost_tier") or 3)
        alt_display = str(lower_cost_alt.get("unit_cost_display") or "").strip()
        red_txt = str(lower_cost_alt.get("cost_reduction_text") or "").strip()
        dir_clause = f", mantendo conformidade {directive}" if directive else ""
        cost_part = f"Patamar {alt_tier}/5"
        if alt_display and alt_display != "Sob cotação":
            cost_part += f" — {alt_display}"
        if red_txt:
            cost_part += f", {red_txt}"
        elif current_unit_display and current_unit_display != "Sob cotação":
            cost_part += f" face a {current_unit_display}"
        return (
            f"Rota alternativa de menor custo identificada automaticamente: «{alt_title}» "
            f"({cost_part}{dir_clause}). "
            f"Validação laboratorial prevista: {val_summary}"
        )

    tier_tag = overall_label if overall_label else ("Especialidade" if overall_tier >= 5 else "Elevado")
    return (
        f"Embora a solução sugerida apresente um custo unitário elevado (Patamar {overall_tier}/5 — {tier_tag}), "
        "o sistema analisou as rotas disponíveis e não identificou nenhuma alternativa válida de menor custo "
        "que cumpra os requisitos técnicos e regulatórios exigidos. "
        f"Validação laboratorial prevista: {val_summary}"
    )


def _unit_cost_midpoint(ce: Dict[str, Any]) -> Optional[float]:
    rng = ((ce or {}).get("unit_cost") or {}).get("estimated_range_eur")
    if isinstance(rng, (list, tuple)) and len(rng) == 2 and rng[1] and float(rng[1]) > 0:
        return (float(rng[0]) + float(rng[1])) / 2.0
    return None


def enrich_candidates_with_lower_cost_search(
    candidates: List[Dict[str, Any]],
    domain: str = "generic",
    regime: Optional[Dict[str, Any]] = None,
    directive: str = "",
) -> List[Dict[str, Any]]:
    """
    Regra 1 & 2: Para qualquer candidato no Patamar 4 ou 5, avalia automaticamente
    os candidatos concorrentes validados e o catálogo de formulações RTC do mesmo domínio/setor
    para identificar rotas de menor custo que cumpram os mesmos requisitos técnicos e regulatórios,
    atualizando o `decision_note` dinamicamente.
    """
    if not candidates:
        return candidates

    from .knowledge_guardrails import SCIENCE351_RTCS, SUBSTRATE_PROFILES

    resolved_regime = regime or {}
    sector_key = str(resolved_regime.get("sector_key") or "")
    # Pré-avaliar rotas RTC do mesmo domínio ou setor como alternativas candidatas
    rtc_alternatives: List[Dict[str, Any]] = []
    for rtc in SCIENCE351_RTCS:
        rtc_dom = str(rtc.get("domain") or "")
        rtc_sec = str((SUBSTRATE_PROFILES.get(rtc_dom) or {}).get("sector_key") or "")
        if domain and rtc_dom != domain and (not sector_key or rtc_sec != sector_key):
            continue
        agents = list(rtc.get("agents") or rtc.get("chemical_agents") or [])
        if not agents:
            continue
        try:
            alt_ce = evaluate_candidate_cost(
                agents=agents,
                domain=rtc_dom or domain,
                regime=resolved_regime if resolved_regime else None,
            )
            rtc_alternatives.append({
                "title": str(rtc.get("title") or ""),
                "overall_cost_tier": int(alt_ce.get("overall_cost_tier") or 5),
                "unit_cost_display": str((alt_ce.get("unit_cost") or {}).get("display_text") or ""),
                "unit_short": str((alt_ce.get("unit_cost") or {}).get("unit_short") or ""),
                "unit_mid": _unit_cost_midpoint(alt_ce),
                "source": "catalog_rtc",
            })
        except Exception:
            continue

    for cand in candidates:
        ce = cand.get("cost_evaluation")
        if not isinstance(ce, dict):
            continue
        cur_tier = int(ce.get("overall_cost_tier") or 3)
        if cur_tier < 4:
            continue

        cur_title = str(cand.get("title") or "").strip().lower()
        cur_mid = _unit_cost_midpoint(ce)
        cur_display = str((ce.get("unit_cost") or {}).get("display_text") or "")
        cur_unit_short = str((ce.get("unit_cost") or {}).get("unit_short") or "€/kg")

        # 1. Reunir alternativas válidas dos candidatos concorrentes do mesmo relatório + catálogo RTC
        pool: List[Dict[str, Any]] = []
        for other in candidates:
            if other is cand:
                continue
            other_prob = float(other.get("solution_probability") or 0.0)
            if other_prob < 50.0:
                continue
            oce = other.get("cost_evaluation")
            if not isinstance(oce, dict):
                continue
            pool.append({
                "title": str(other.get("title") or ""),
                "overall_cost_tier": int(oce.get("overall_cost_tier") or 5),
                "unit_cost_display": str((oce.get("unit_cost") or {}).get("display_text") or ""),
                "unit_short": str((oce.get("unit_cost") or {}).get("unit_short") or cur_unit_short),
                "unit_mid": _unit_cost_midpoint(oce),
                "source": "validated_candidate",
            })
        pool.extend(rtc_alternatives)

        best_alt: Optional[Dict[str, Any]] = None
        for alt in pool:
            alt_title_low = alt["title"].strip().lower()
            if not alt_title_low or alt_title_low == cur_title:
                continue
            alt_tier = int(alt["overall_cost_tier"])
            alt_mid = alt.get("unit_mid")
            is_lower_tier = alt_tier < cur_tier
            same_unit = (not alt.get("unit_short") or alt["unit_short"] == cur_unit_short)
            is_lower_unit = bool(
                same_unit and cur_mid and alt_mid and cur_mid > 0 and alt_mid < cur_mid * 0.85
            )
            if not (is_lower_tier or is_lower_unit):
                continue
            if best_alt is None or (alt_tier, alt_mid if alt_mid is not None else 1e9) < (
                int(best_alt["overall_cost_tier"]),
                best_alt["unit_mid"] if best_alt.get("unit_mid") is not None else 1e9,
            ):
                best_alt = dict(alt)

        if best_alt:
            red_txt = ""
            alt_mid = best_alt.get("unit_mid")
            same_unit = (not best_alt.get("unit_short") or best_alt["unit_short"] == cur_unit_short)
            if same_unit and cur_mid and alt_mid and cur_mid > alt_mid:
                diff = cur_mid - alt_mid
                pct = round((diff / cur_mid) * 100.0)
                dec = 3 if cur_mid < 0.2 else 2
                red_txt = f"redução estimada de {diff:.{dec}f} {cur_unit_short} (-{pct}%)"
            best_alt["cost_reduction_text"] = red_txt
            ce["lower_cost_alternative"] = {
                "title": best_alt["title"],
                "overall_cost_tier": best_alt["overall_cost_tier"],
                "unit_cost_display": best_alt["unit_cost_display"],
                "cost_reduction_text": red_txt,
                "source": best_alt["source"],
            }
        else:
            ce["lower_cost_alternative"] = None

        ce["decision_note"] = build_high_tier_decision_note(
            overall_tier=cur_tier,
            overall_label=str(ce.get("overall_cost_label") or TIER_LABELS.get(cur_tier, "Elevado")),
            testing_cost=ce.get("testing_cost") or {},
            directive=directive,
            lower_cost_alt=ce["lower_cost_alternative"],
            current_unit_display=cur_display,
        )

    return candidates
