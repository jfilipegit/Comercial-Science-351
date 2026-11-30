"""
Servidor REST API em Python puro com suporte ao ciclo completo:
1. Triagem e enriquecimento de leads reais com contactos de decisores
2. Triagem documental RAG com referências científicas verificáveis
3. Validação Técnica Humana Obrigatória por Cientistas Seniores da Science 351
4. Motor de Orçamentação Paramétrica CPQ (bancada, técnicos, reagentes)
5. Simulação de Benefício Fiscal SIFIDE II (dedução IRC até 82.5%)
6. Emissão de Proposta Formal em PDF / Minuta Comercial
"""
import json
import os
import sys
import threading
import time
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from datetime import datetime, timezone
from typing import List, Optional

if os.path.dirname(__file__) not in sys.path:
    sys.path.insert(0, os.path.dirname(__file__))

from analytics import (
    _SIGNAL_CATEGORY_ORDER,
    compute_lead_ids_by_signal_source,
    get_executive_dashboard_overview,
    get_pipeline_analytics_overview,
    get_signal_source_counts,
    get_sql_health_summary,
)
from country_rules import (
    calculate_retainer_cpq,
    get_big_mac_multiplier,
    get_eprivacy_channel_rules,
    get_fiscal_framework,
    get_legal_compliance,
    normalize_country,
)
from proposal_i18n import generate_multilingual_proposal_content, normalize_proposal_language
from ideas_and_manual import (
    apply_idea_to_lead,
    create_science_idea,
    init_ideas_table,
    list_science_ideas,
    rewrite_lead_challenge_and_rerun_rag,
    save_manual_scientist_solution,
)
from db_core import ensure_open_innovation_schema, get_database_runtime_status, get_db_connection
from scientific_engine import analyze_feasibility
from scientific_engine.cache import init_scientific_tables
from scientific_engine.config import DB_PATH
from lead_discovery.pain_maturity import OPEN_INNOVATION_SIGNAL_TYPE, extract_open_innovation_challenge
from lead_discovery import (
    DEFAULT_SEED_CSV,
    build_lead_qualification_dossier,
    enrich_and_synthesize_seed_account,
    enrich_lead_decision_makers,
    ensure_benchmark_origin_signal,
    export_leads_xlsx_bytes,
    get_lead_enrichment_details,
    get_seed_enrichment_progress,
    ingest_seed_100_pt,
    ingest_seed_and_official_lists_pt,
    init_enrichment_tables,
    refresh_lead_origin_evidence,
    requalify_database_by_problem_evidence,
    run_portuguese_signal_scan,
    select_primary_decision_maker,
    start_seed_enrichment_worker,
)
from lead_discovery.scanner import get_signals_for_lead, init_lead_discovery_tables


ZOHO_HOMOLOGATION_BLOCK_MSG = "Operação bloqueada: a proposta requer homologação científica prévia."


def _verify_zoho_scientific_homologation(
    db_path: str,
    lead_ids: Optional[List[int]] = None,
    cluster_id: Optional[int] = None,
    idea_id: Optional[int] = None,
):
    """
    Gate de Segurança Obrigatório para qualquer exportação/sincronização com o Zoho Bigin.
    Valida no servidor (PostgreSQL/SQLite) que todas as leads, clusters ou ideias alvo têm
    homologação científica aprovada (Passo 2 concluído por um cientista).
    Devolve: (ok: bool, http_status: int, error_payload: dict)
    """
    conn = get_db_connection(db_path)
    c = conn.cursor()
    try:
        if idea_id is not None:
            row = c.execute(
                "SELECT id, status, target_lead_id FROM science351_ideas WHERE id = ?",
                (int(idea_id),),
            ).fetchone()
            if not row:
                return False, 404, {"detail": "Ideia Science 351 não encontrada."}
            status_val = str(row["status"] or "").strip()
            approved = status_val in ("Homologada", "Validado Cientistas", "Validada")
            if not approved and row["target_lead_id"]:
                lrow = c.execute(
                    "SELECT scientist_approved FROM leads WHERE id = ?",
                    (int(row["target_lead_id"]),),
                ).fetchone()
                approved = bool(lrow and int(lrow["scientist_approved"] or 0) == 1)
            if not approved:
                return False, 403, {"detail": ZOHO_HOMOLOGATION_BLOCK_MSG, "idea_id": int(idea_id)}
            return True, 200, {}

        target_lead_ids: List[int] = list(lead_ids or [])

        if cluster_id is not None:
            crow = c.execute(
                "SELECT id, anchor_validated FROM solution_clusters WHERE id = ?",
                (int(cluster_id),),
            ).fetchone()
            if not crow:
                return False, 404, {"detail": "Cluster não encontrado."}
            if not target_lead_ids:
                if int(crow["anchor_validated"] or 0) != 1:
                    return False, 403, {"detail": ZOHO_HOMOLOGATION_BLOCK_MSG, "cluster_id": int(cluster_id)}
                mrows = c.execute(
                    "SELECT lead_id FROM solution_cluster_members WHERE cluster_id = ? AND lead_id IS NOT NULL",
                    (int(cluster_id),),
                ).fetchall()
                target_lead_ids = [int(r["lead_id"]) for r in mrows]

        if not target_lead_ids:
            return False, 403, {"detail": ZOHO_HOMOLOGATION_BLOCK_MSG}

        placeholders = ",".join("?" for _ in target_lead_ids)
        rows = c.execute(
            f"SELECT id, scientist_approved FROM leads WHERE id IN ({placeholders})",
            tuple(target_lead_ids),
        ).fetchall()
        found_map = {int(r["id"]): int(r["scientist_approved"] or 0) for r in rows}
        missing = [lid for lid in target_lead_ids if lid not in found_map]
        if missing:
            return False, 404, {"detail": f"Lead(s) não encontrada(s): {missing}"}
        unapproved = [lid for lid in target_lead_ids if found_map.get(lid, 0) != 1]
        if unapproved:
            return False, 403, {
                "detail": ZOHO_HOMOLOGATION_BLOCK_MSG,
                "homologacao_cientifica": False,
                "unapproved_lead_ids": unapproved,
            }
        return True, 200, {}
    finally:
        conn.close()

PORTUGUESE_INDUSTRIAL_LEADS = [
    {
        "company_name": "Logoplaste Portugal",
        "nif": "500123987",
        "cae": "22220",
        "cae_description": "Fabricação de embalagens de plástico rígido",
        "country": "PT",
        "city": "Cascais",
        "website": "https://www.logoplaste.com",
        "size_employees": "500+",
        "primary_directive": "PPWR",
        "regulatory_trigger": "Metas obrigatórias de incorporação mínima de PCR (reciclado pós-consumo) e taxas de reutilização até 2030 sob o regulamento europeu PPWR.",
        "regulatory_deadline": "2026-2030",
        "urgency_level": "Crítica",
        "substrate_material": "rPET, HDPE, PP",
        "technical_challenge": "Manutenção de propriedades mecânicas e barreira em embalagens com >50% de rPET e reciclados mecânicos para contacto alimentar.",
        "target_trl": "TRL 5-7",
        "estimated_budget": 45000.0,
        "contact_name": "Francisco Alves",
        "contact_role": "Director / VP Europe (Logoplaste Innovation Lab)",
        "contact_email": "francisco.alves@logoplaste.com",
        "contact_phone": "+351 214 858 000",
        "contact_linkedin": "https://www.linkedin.com/in/francisco-alves-logoplaste",
        "lead_score": 94,
        "status": "Qualificado",
        "notes": "Decisor validado do Logoplaste Innovation Lab. Foco imediato em soluções compatibilizantes e redução de peso."
    },
    {
        "company_name": "The Navigator Company",
        "nif": "503025798",
        "cae": "17120",
        "cae_description": "Fabricação de pasta, papel e soluções celulósicas",
        "country": "PT",
        "city": "Setúbal",
        "website": "https://www.thenavigatorcompany.com",
        "size_employees": "1000+",
        "primary_directive": "PPWR",
        "regulatory_trigger": "Proibição da utilização de PFAS em embalagens de papel e cartão em contacto alimentar (Artigo 5º do PPWR).",
        "regulatory_deadline": "2026",
        "urgency_level": "Crítica",
        "substrate_material": "Fibras celulósicas virgens / revestimentos aquosos",
        "technical_challenge": "Desenvolvimento de barreiras hidrofóbicas e lipofóbicas (óleo/gordura) 100% isentas de flúor (PFAS-free) para packaging takeaway.",
        "target_trl": "TRL 5-6",
        "estimated_budget": 60000.0,
        "contact_name": "Prof. Doutor Carlos Pascoal Neto",
        "contact_role": "Diretor-Geral do RAIZ & Diretor de I&D (The Navigator Company)",
        "contact_email": "carlos.pascoal@thenavigatorcompany.com",
        "contact_phone": "+351 234 920 130",
        "contact_linkedin": "https://www.linkedin.com/in/carlos-pascoal-neto-raiz",
        "lead_score": 98,
        "status": "Qualificado",
        "notes": "Líder de I&D da Navigator e do Instituto RAIZ. Prioridade máxima em barreiras minerais e bio-baseadas sem PFAS."
    },
    {
        "company_name": "Colep Packaging",
        "nif": "506789123",
        "cae": "25920",
        "cae_description": "Fabricação de embalagens metálicas e aerossóis",
        "country": "PT",
        "city": "Vale de Cambra",
        "website": "https://www.colep-packaging.com",
        "size_employees": "500+",
        "primary_directive": "ESPR",
        "regulatory_trigger": "Diretiva de Ecodesign para Produtos Sustentáveis (ESPR) e restrições a vernizes de BPA e PFAS interiores.",
        "regulatory_deadline": "2027",
        "urgency_level": "Alta",
        "substrate_material": "Folha-de-flandres, Alumínio com verniz interno",
        "technical_challenge": "Formulação de vernizes poliméricos epóxi BPA-NI (Non-Intent) de cura térmica com resistência à corrosão agressiva.",
        "target_trl": "TRL 4-6",
        "estimated_budget": 42000.0,
        "contact_name": "José Oliveira",
        "contact_role": "Innovation Director (Diretor de Inovação Industrial)",
        "contact_email": "jose.oliveira@colep-pk.com",
        "contact_phone": "+351 256 426 000",
        "contact_linkedin": "https://www.linkedin.com/in/jose-oliveira-colep",
        "lead_score": 89,
        "status": "Novo",
        "notes": "Decisor oficial de inovação da Colep Packaging. Contacto prioritário para reformulação de revestimentos não-intencionais de bisfenol."
    },
    {
        "company_name": "Resiquímica - Resinas Sintéticas",
        "nif": "500245671",
        "cae": "20160",
        "cae_description": "Fabricação de matérias plásticas sob formas primárias e resinas",
        "country": "PT",
        "city": "Sintra",
        "website": "https://www.resiquimica.pt",
        "size_employees": "100-250",
        "primary_directive": "REACH",
        "regulatory_trigger": "Restrição de solventes aromáticos e monómeros voláteis SVHC sob a diretiva REACH da ECHA.",
        "regulatory_deadline": "2026",
        "urgency_level": "Alta",
        "substrate_material": "Resinas alquídicas, poliésteres bio-based",
        "technical_challenge": "Substituição de precursores petroquímicos por polióis de fontes renováveis mantendo estabilidade de cura e viscosidade.",
        "target_trl": "TRL 4-5",
        "estimated_budget": 35000.0,
        "contact_name": "Eng. Jorge Moniz / Dr. Marcos Lagoa",
        "contact_role": "Responsável de I&D de Polímeros / CEO",
        "contact_email": "jorge.moniz@resiquimica.pt",
        "contact_phone": "+351 219 157 000",
        "contact_linkedin": "https://www.linkedin.com/company/resiquimica",
        "lead_score": 86,
        "status": "Novo",
        "notes": "Parcerias de I&D ativas com universidades portuguesas em polímeros verdes."
    },
    {
        "company_name": "BARBOT - Tintas e Vernizes",
        "nif": "500054321",
        "cae": "20300",
        "cae_description": "Fabricação de tintas, vernizes e revestimentos funcionais",
        "country": "PT",
        "city": "Vila Nova de Gaia",
        "website": "https://www.barbot.pt",
        "size_employees": "250-500",
        "primary_directive": "REACH",
        "regulatory_trigger": "Eliminação de compostos orgânicos voláteis (COVs) e biocidas de isotiazolinonas (MIT/BIT) restritos pela ECHA.",
        "regulatory_deadline": "2026",
        "urgency_level": "Alta",
        "substrate_material": "Tintas de emulsão aquosa, polímeros acrílicos",
        "technical_challenge": "Preservação em lata e eficácia antimicrobiana com biocidas naturais ou tecnologia mineral sem libertação de COVs.",
        "target_trl": "TRL 4-6",
        "estimated_budget": 32000.0,
        "contact_name": "Diogo Barbot",
        "contact_role": "Strategy & Innovation Director",
        "contact_email": "diogo.barbot@barbot.pt",
        "contact_phone": "+351 227 155 500",
        "contact_linkedin": "https://www.linkedin.com/in/diogobarbot",
        "lead_score": 84,
        "status": "Novo",
        "notes": "Liderança de inovação da marca. Foco em soluções de pintura ecológica com certificação europeia."
    },
    {
        "company_name": "Amorim Cork Composites",
        "nif": "501432109",
        "cae": "16292",
        "cae_description": "Fabricação de compósitos técnicos de cortiça",
        "country": "PT",
        "city": "Santa Maria da Feira",
        "website": "https://www.amorimcorkcomposites.com",
        "size_employees": "500+",
        "primary_directive": "CSRD",
        "regulatory_trigger": "Normas europeias ESRS E5 (Economia Circular) com exigência de circularidade total e adesivos bio-based.",
        "regulatory_deadline": "2026",
        "urgency_level": "Média",
        "substrate_material": "Granulado de cortiça + ligantes poliméricos",
        "technical_challenge": "Substituição de ligantes de poliuretano sintético à base de isocianatos por bio-adesivos de origem natural.",
        "target_trl": "TRL 4-5",
        "estimated_budget": 38000.0,
        "contact_name": "Dr. Eduardo Soares / Roberto Teixeira",
        "contact_role": "Head of Innovation & Product Management / R&D Director",
        "contact_email": "eduardo.soares@amorim.com",
        "contact_phone": "+351 227 475 300",
        "contact_linkedin": "https://www.linkedin.com/in/eduardo-soares-amorim",
        "lead_score": 81,
        "status": "Em Análise Técnica",
        "notes": "Equipa de inovação muito receptiva a novos ligantes de biopolímeros para aplicações em mobilidade e aeronáutica."
    },
    {
        "company_name": "BA Glass Portugal",
        "nif": "500133444",
        "cae": "23130",
        "cae_description": "Fabricação de vidro de embalagem de alta performance",
        "country": "PT",
        "city": "Porto",
        "website": "https://www.baglass.com",
        "size_employees": "1000+",
        "primary_directive": "CSRD",
        "regulatory_trigger": "Relatórios de descarbonização industrial ESRS E1 e redução de peso (lightweighting) para mitigação de pegada de carbono.",
        "regulatory_deadline": "2026",
        "urgency_level": "Média",
        "substrate_material": "Vidro sodo-cálcico + revestimentos poliméricos a frio",
        "technical_challenge": "Revestimentos de proteção a quente e a frio para permitir redução de espessura de garrafa sem perda de resistência à pressão interna.",
        "target_trl": "TRL 5-7",
        "estimated_budget": 50000.0,
        "contact_name": "Reinaldo Coelho",
        "contact_role": "Chief Innovation & Technical Officer (CITO)",
        "contact_email": "reinaldo.coelho@baglass.com",
        "contact_phone": "+351 220 101 000",
        "contact_linkedin": "https://www.linkedin.com/company/ba-glass",
        "lead_score": 78,
        "status": "Novo",
        "notes": "Supervisiona toda a estratégia de engenharia, fornos híbridos e revestimentos de resistência mecânica do grupo BA."
    },
    {
        "company_name": "Polivouga - Filmes Plásticos",
        "nif": "501234567",
        "cae": "22210",
        "cae_description": "Fabricação de chapas, filmes multicamada e perfis plásticos",
        "country": "PT",
        "city": "Albergaria-a-Velha",
        "website": "https://www.polivouga.pt",
        "size_employees": "250-500",
        "primary_directive": "PPWR",
        "regulatory_trigger": "Obrigação de concepção para reciclabilidade (Design for Recycling) grau A/B e monomateriais sob PPWR.",
        "regulatory_deadline": "2028-2030",
        "urgency_level": "Crítica",
        "substrate_material": "Filmes multicamada (PE, PA, EVOH)",
        "technical_challenge": "Conversão de filmes flexíveis multicamada não recicláveis em estruturas monomaterial MDO-PE com barreira equivalente a gases.",
        "target_trl": "TRL 5-6",
        "estimated_budget": 48000.0,
        "contact_name": "Tiago Barros",
        "contact_role": "Diretor Executivo / Liderança de I&D e Qualidade",
        "contact_email": "tiago.barros@polivouga.pt",
        "contact_phone": "+351 234 529 390",
        "contact_linkedin": "https://www.linkedin.com/company/polivouga",
        "lead_score": 91,
        "status": "Qualificado",
        "notes": "Líder de consórcios de embalagens sustentáveis (Smart Pack). Fortemente motivado a antecipar o cumprimento das metas europeias."
    }
]

def init_db():
    conn = get_db_connection(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS leads (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        company_name TEXT NOT NULL,
        nif TEXT,
        cae TEXT,
        cae_description TEXT,
        country TEXT DEFAULT 'PT',
        city TEXT,
        website TEXT,
        size_employees TEXT,
        primary_directive TEXT NOT NULL,
        regulatory_trigger TEXT,
        regulatory_deadline TEXT,
        urgency_level TEXT DEFAULT 'Média',
        substrate_material TEXT,
        technical_challenge TEXT,
        target_trl TEXT DEFAULT 'TRL 4-6',
        estimated_budget REAL DEFAULT 25000.0,
        contact_name TEXT,
        contact_role TEXT,
        contact_email TEXT,
        contact_phone TEXT,
        contact_linkedin TEXT,
        lead_score INTEGER DEFAULT 50,
        status TEXT DEFAULT 'Novo',
        notes TEXT,
        
        -- Novos campos para Cientistas & CPQ (Fase 3 & 4)
        scientist_approved INTEGER DEFAULT 0,
        scientist_name TEXT,
        scientist_notes TEXT,
        bench_hours INTEGER DEFAULT 80,
        technician_hours INTEGER DEFAULT 60,
        consumables_cost REAL DEFAULT 4500.0,
        proposal_discount REAL DEFAULT 0.0,
        sifide_rate REAL DEFAULT 0.825,
        retainer_months INTEGER DEFAULT 3,
        retainer_credits INTEGER DEFAULT 160,
        big_mac_multiplier REAL DEFAULT 1.0,
        first_contact_no_price INTEGER DEFAULT 1,
        is_open_innovation INTEGER DEFAULT 0,
        proposal_generated INTEGER DEFAULT 0,
        proposal_pdf_url TEXT,
        
        created_at TEXT,
        updated_at TEXT
    )
    """)
    for col_def in (
        ("retainer_months", "INTEGER DEFAULT 3"),
        ("retainer_credits", "INTEGER DEFAULT 160"),
        ("big_mac_multiplier", "REAL DEFAULT 1.0"),
        ("first_contact_no_price", "INTEGER DEFAULT 1"),
        ("is_open_innovation", "INTEGER DEFAULT 0"),
    ):
        try:
            cursor.execute(f"ALTER TABLE leads ADD COLUMN {col_def[0]} {col_def[1]}")
        except Exception:
            pass
    ensure_open_innovation_schema(conn)
    try:
        cursor.execute(
            "UPDATE leads SET country = 'PT' WHERE country IS NULL OR TRIM(country) = '' OR LOWER(TRIM(country)) IN ('portugal', 'pt')"
        )
        cursor.execute(
            "UPDATE leads SET country = 'ES' WHERE LOWER(TRIM(country)) IN ('es', 'esp', 'espanha', 'españa', 'spain')"
        )
        cursor.execute(
            "UPDATE leads SET country = 'CH' WHERE LOWER(TRIM(country)) IN ('ch', 'che', 'suíça', 'suica', 'switzerland', 'schweiz', 'suisse', 'svizzera')"
        )
    except Exception:
        pass
    conn.commit()

    cursor.execute("SELECT COUNT(*) FROM leads")
    count = cursor.fetchone()[0]
    if count == 0:
        now = datetime.now(timezone.utc).isoformat()
        for item in PORTUGUESE_INDUSTRIAL_LEADS:
            cursor.execute("""
            INSERT INTO leads (
                company_name, nif, cae, cae_description, country, city, website, size_employees,
                primary_directive, regulatory_trigger, regulatory_deadline, urgency_level,
                substrate_material, technical_challenge, target_trl, estimated_budget,
                contact_name, contact_role, contact_email, contact_phone, contact_linkedin,
                lead_score, status, notes,
                bench_hours, technician_hours, consumables_cost, sifide_rate,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                item["company_name"], item.get("nif"), item.get("cae"), item.get("cae_description"),
                item.get("country", "PT"), item.get("city"), item.get("website"), item.get("size_employees"),
                item["primary_directive"], item.get("regulatory_trigger"), item.get("regulatory_deadline"),
                item.get("urgency_level", "Média"), item.get("substrate_material"), item.get("technical_challenge"),
                item.get("target_trl", "TRL 4-6"), item.get("estimated_budget", 25000.0),
                item.get("contact_name"), item.get("contact_role"), item.get("contact_email"),
                item.get("contact_phone"), item.get("contact_linkedin"),
                item.get("lead_score", 50), item.get("status", "Novo"), item.get("notes"),
                100, 75, 5200.0, 0.825,
                now, now
            ))
        conn.commit()
    conn.close()


_analysis_lock = threading.Lock()
_analysis_state = {
    "running": False,
    "current_company": None,
}

_enrichment_lock = threading.Lock()
_enrichment_state = {
    "running": False,
    "current_company": None,
}


def _attach_feasibility_summary(rows):
    """Enriquece linhas de leads com viabilidade, patamar de custo e resumo dos pilares de qualificação."""
    if not rows:
        return rows
    init_scientific_tables()
    init_lead_discovery_tables()
    conn = get_db_connection(DB_PATH)
    c = conn.cursor()
    c.execute(
        """
        SELECT fr.lead_id, fr.feasibility_status, fr.top_probability, fr.report_json, fr.created_at
        FROM feasibility_reports fr
        INNER JOIN (
            SELECT lead_id, MAX(id) AS max_id
            FROM feasibility_reports
            WHERE lead_id IS NOT NULL
            GROUP BY lead_id
        ) latest ON fr.id = latest.max_id
        """
    )
    by_lead = {r["lead_id"]: dict(r) for r in c.fetchall()}

    c.execute(
        "SELECT lead_id, signal_type, source_name, title, excerpt, source_url FROM lead_signals ORDER BY id DESC"
    )
    sigs_by_lead = {}
    for sr in c.fetchall():
        sigs_by_lead.setdefault(sr["lead_id"], []).append(dict(sr))
    conn.close()

    for row in rows:
        info = by_lead.get(row["id"])
        row["feasibility_status"] = info["feasibility_status"] if info else None
        row["solution_probability"] = info["top_probability"] if info else None
        row["feasibility_updated_at"] = info["created_at"] if info else None
        row["cost_tier"] = None
        row["cost_label"] = None
        row["unit_cost_summary"] = None
        row["testing_cost_summary"] = None
        row["cost_unit"] = None
        row["sector_name"] = None
        row["project_tracks_count"] = 0
        if info and info.get("report_json"):
            try:
                rep = json.loads(info["report_json"])
                row["cost_tier"] = rep.get("top_cost_tier")
                row["cost_label"] = rep.get("top_cost_label")
                row["unit_cost_summary"] = rep.get("top_unit_cost_summary")
                row["cost_unit"] = rep.get("cost_unit") or (rep.get("sector_regime") or {}).get("cost_unit")
                row["sector_name"] = (rep.get("sector_regime") or {}).get("sector_name") or (rep.get("validation_regime") or {}).get("sector_name")
                row["project_tracks_count"] = len(rep.get("project_tracks") or [])
                top_cand = (rep.get("candidate_solutions") or [None])[0]
                if top_cand and isinstance(top_cand, dict):
                    tc = (top_cand.get("cost_evaluation") or {}).get("testing_cost")
                    if tc:
                        tot = tc.get("total_campaign_range_eur")
                        if tc.get("has_mechanical_tests") and tc.get("mechanical_range_eur"):
                            mr = tc["mechanical_range_eur"]
                            row["testing_cost_summary"] = f"Mecânicos: {mr[0]}–{mr[1]} € (Total: {tot[0]}–{tot[1]} €)"
                        elif tot:
                            row["testing_cost_summary"] = f"Sem mecânicos · Validação: {tot[0]}–{tot[1]} €"
            except Exception:
                pass

        # Resumo dos 4 pilares de origem (Inovação Aberta, Contexto Legal, Notícias, Emprego, ESG/I&D) e problema comprovado
        lead_sigs = sigs_by_lead.get(row["id"], [])
        oi_challenge = extract_open_innovation_challenge(lead_sigs)
        is_oi = bool(row.get("is_open_innovation")) or (oi_challenge is not None)
        row["is_open_innovation"] = is_oi
        row["open_innovation_challenge"] = oi_challenge

        pillars = []
        job_sig = next((s for s in lead_sigs if s["signal_type"] in ("Vaga Ativa", "EURAXESS I&D", "BEP Pública")), None)
        news_sig = next((s for s in lead_sigs if s["signal_type"] == "Imprensa PT"), None)
        esg_sig = next((s for s in lead_sigs if s["signal_type"] in ("Relatório ESG / Sustentabilidade", "Relatório de Gestão")), None)
        rd_sig = next((s for s in lead_sigs if s["signal_type"] in ("CORDIS I&D", "OpenAlex Indústria PT")), None)

        if is_oi:
            pillars.append("Inovação Aberta")
        if esg_sig:
            pillars.append("ESG")
        if news_sig:
            pillars.append("Notícia")
        if job_sig:
            pillars.append("Emprego")
        if rd_sig:
            pillars.append("I&D")
        pillars.append("Contexto Legal")

        prob_summary = (row.get("problem_summary") or "").strip()
        if oi_challenge and oi_challenge.get("title") and not prob_summary:
            row["qualification_summary"] = f"Inovação Aberta: {oi_challenge['title'][:75]}"
        elif prob_summary:
            row["qualification_summary"] = prob_summary[:105]
        elif esg_sig:
            row["qualification_summary"] = f"ESG/Gestão: {esg_sig['title'][:75]}"
        elif news_sig:
            row["qualification_summary"] = f"Notícia: {news_sig['title'][:75]}"
        elif job_sig:
            row["qualification_summary"] = f"Vaga I&D: {job_sig['title'][:75]}"
        elif rd_sig:
            row["qualification_summary"] = f"I&D: {rd_sig['title'][:75]}"
        else:
            row["qualification_summary"] = "Sem evidência explícita de dor registada"
        row["active_pillars"] = pillars
        norm_c = normalize_country(row.get("country"))
        row["country"] = norm_c
        row["pais"] = norm_c
        row["fiscal_framework"] = get_fiscal_framework(norm_c)
        row["legal_compliance"] = get_legal_compliance(norm_c, contact_email=row.get("contact_email") or "")
        row["eprivacy_channel_rules"] = get_eprivacy_channel_rules(norm_c)
        if row.get("first_contact_no_price") is None:
            row["first_contact_no_price"] = 1
        if not row.get("retainer_months"):
            row["retainer_months"] = 3
        if not row.get("retainer_credits"):
            row["retainer_credits"] = 160
        raw_bmac = row.get("big_mac_multiplier")
        if not raw_bmac or (norm_c != "PT" and not row.get("proposal_generated") and abs(float(raw_bmac) - 1.0) < 1e-6):
            row["big_mac_multiplier"] = get_big_mac_multiplier(norm_c)
    return rows


def get_analysis_progress():
    init_scientific_tables()
    conn = get_db_connection(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM leads")
    total_leads = c.fetchone()[0]
    c.execute(
        """
        SELECT COUNT(*) FROM leads l
        WHERE EXISTS (SELECT 1 FROM feasibility_reports fr WHERE fr.lead_id = l.id)
        """
    )
    analyzed_leads = c.fetchone()[0]
    conn.close()
    pending_leads = max(0, total_leads - analyzed_leads)
    return {
        "running": _analysis_state["running"],
        "total_leads": total_leads,
        "analyzed_leads": analyzed_leads,
        "pending_leads": pending_leads,
        "current_company": _analysis_state["current_company"],
    }


def start_pending_feasibility_worker():
    """Executa automaticamente a pesquisa científica multi-fonte para todas as leads sem relatório."""
    with _analysis_lock:
        if _analysis_state["running"]:
            return False
        _analysis_state["running"] = True
        _analysis_state["current_company"] = None

    def _worker():
        attempted_ids: set[int] = set()
        try:
            init_scientific_tables()
            while True:
                conn = get_db_connection(DB_PATH)
                c = conn.cursor()
                if attempted_ids:
                    placeholders = ",".join("?" for _ in attempted_ids)
                    sql = f"""
                    SELECT * FROM leads l
                    WHERE NOT EXISTS (
                        SELECT 1 FROM feasibility_reports fr WHERE fr.lead_id = l.id
                    )
                      AND l.id NOT IN ({placeholders})
                    ORDER BY l.lead_score DESC, l.id ASC
                    LIMIT 1
                    """
                    c.execute(sql, tuple(attempted_ids))
                else:
                    c.execute(
                        """
                        SELECT * FROM leads l
                        WHERE NOT EXISTS (
                            SELECT 1 FROM feasibility_reports fr WHERE fr.lead_id = l.id
                        )
                        ORDER BY l.lead_score DESC, l.id ASC
                        LIMIT 1
                        """
                    )
                row = c.fetchone()
                conn.close()
                if not row:
                    break
                lead_id_cur = int(row["id"])
                attempted_ids.add(lead_id_cur)
                _analysis_state["current_company"] = row["company_name"]
                try:
                    rkeys = row.keys() if hasattr(row, "keys") else []
                    analyze_feasibility(
                        substrate=row["substrate_material"] or "Polímero / Substrato industrial",
                        challenge=row["technical_challenge"] or "Transição regulamentar",
                        directive=row["primary_directive"] or "PPWR",
                        company_name=row["company_name"],
                        target_trl=row["target_trl"] or "TRL 4-6",
                        regulatory_trigger=row["regulatory_trigger"] or "",
                        lead_id=lead_id_cur,
                        cae=(row["cae"] if "cae" in rkeys else "") or "",
                        sector=(row["sector"] if "sector" in rkeys else (row["cae_description"] if "cae_description" in rkeys else "")) or "",
                    )
                except Exception as exc:
                    print(f"[AutoFeasibility] Erro na lead {lead_id_cur} ({row['company_name']}) [ignorado para continuar fila]: {exc}")
                time.sleep(0.25)
        finally:
            with _analysis_lock:
                _analysis_state["running"] = False
                _analysis_state["current_company"] = None

    threading.Thread(target=_worker, daemon=True, name="AutoFeasibilityWorker").start()
    return True


def get_enrichment_progress():
    init_enrichment_tables()
    conn = get_db_connection(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM leads")
    total_leads = c.fetchone()[0]
    c.execute(
        """
        SELECT COUNT(*) FROM leads
        WHERE LOWER(COALESCE(contact_name, '')) NOT LIKE '%por enriquecer%'
          AND TRIM(COALESCE(contact_name, '')) != ''
        """
    )
    with_decision_maker = c.fetchone()[0]
    c.execute(
        """
        SELECT COUNT(*) FROM leads l
        WHERE LOWER(COALESCE(l.contact_name, '')) LIKE '%por enriquecer%'
          AND NOT EXISTS (SELECT 1 FROM lead_enrichment_runs r WHERE r.lead_id = l.id)
        """
    )
    pending_waterfall = c.fetchone()[0]
    conn.close()
    return {
        "running": _enrichment_state["running"],
        "total_leads": total_leads,
        "with_decision_maker": with_decision_maker,
        "pending_waterfall": pending_waterfall,
        "current_company": _enrichment_state["current_company"],
    }


def start_pending_enrichment_worker(force_rerun: bool = False):
    """Executa em cascata o enriquecimento Waterfall para leads sem decisor identificado."""
    with _enrichment_lock:
        if _enrichment_state["running"]:
            return False
        _enrichment_state["running"] = True
        _enrichment_state["current_company"] = None

    def _worker():
        try:
            init_enrichment_tables()
            processed_ids = set()
            while True:
                conn = get_db_connection(DB_PATH)
                c = conn.cursor()
                if force_rerun:
                    c.execute(
                        """
                        SELECT id, company_name FROM leads
                        WHERE LOWER(COALESCE(contact_name, '')) LIKE '%por enriquecer%'
                        ORDER BY lead_score DESC, id ASC
                        """
                    )
                else:
                    c.execute(
                        """
                        SELECT id, company_name FROM leads l
                        WHERE LOWER(COALESCE(l.contact_name, '')) LIKE '%por enriquecer%'
                          AND NOT EXISTS (SELECT 1 FROM lead_enrichment_runs r WHERE r.lead_id = l.id)
                        ORDER BY l.lead_score DESC, l.id ASC
                        """
                    )
                rows = c.fetchall()
                conn.close()
                next_row = next((r for r in rows if r["id"] not in processed_ids), None)
                if not next_row:
                    break
                processed_ids.add(next_row["id"])
                _enrichment_state["current_company"] = next_row["company_name"]
                try:
                    enrich_lead_decision_makers(next_row["id"])
                except Exception as exc:
                    print(f"[WaterfallEnrich] Erro na lead {next_row['id']} ({next_row['company_name']}): {exc}")
                time.sleep(0.2)
        finally:
            with _enrichment_lock:
                _enrichment_state["running"] = False
                _enrichment_state["current_company"] = None

    threading.Thread(target=_worker, daemon=True, name="WaterfallEnrichWorker").start()
    return True


class ScienceHandler(BaseHTTPRequestHandler):
    def _send_json(self, data, status_code=200):
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.end_headers()
        self.wfile.write(json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def _send_bytes(self, payload: bytes, content_type: str, filename: str, status_code=200):
        self.send_response(status_code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Expose-Headers", "Content-Disposition")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.end_headers()
        self.wfile.write(payload)

    def _query_filtered_leads(self, query):
        conn = get_db_connection(DB_PATH)
        ensure_open_innovation_schema(conn)
        c = conn.cursor()

        sql = "SELECT * FROM leads WHERE 1=1"
        params = []

        if "lead_id" in query and query["lead_id"][0]:
            try:
                sql += " AND id = ?"
                params.append(int(query["lead_id"][0]))
            except ValueError:
                pass

        if "directive" in query and query["directive"][0]:
            sql += " AND primary_directive = ?"
            params.append(query["directive"][0])

        if "status" in query and query["status"][0]:
            sql += " AND status = ?"
            params.append(query["status"][0])

        if "urgency" in query and query["urgency"][0]:
            sql += " AND urgency_level = ?"
            params.append(query["urgency"][0])

        if "tipo_dor_lead" in query and query["tipo_dor_lead"][0]:
            sql += " AND TRIM(COALESCE(tipo_dor_lead, '')) = ?"
            params.append(query["tipo_dor_lead"][0].strip())

        country_param = (query.get("country", [""])[0] or query.get("pais", [""])[0] or "").strip()
        if country_param:
            c_norm = normalize_country(country_param)
            if c_norm == "PT":
                sql += " AND (country IS NULL OR TRIM(country) = '' OR UPPER(TRIM(country)) IN ('PT', 'PRT', 'PORTUGAL'))"
            elif c_norm == "ES":
                sql += " AND UPPER(TRIM(COALESCE(country, ''))) IN ('ES', 'ESP', 'ESPANHA', 'ESPAÑA', 'SPAIN')"
            elif c_norm == "CH":
                sql += " AND UPPER(TRIM(COALESCE(country, ''))) IN ('CH', 'CHE', 'SUÍÇA', 'SUICA', 'SWITZERLAND', 'SCHWEIZ', 'SUISSE', 'SVIZZERA')"
            else:
                sql += " AND UPPER(TRIM(COALESCE(country, ''))) = ?"
                params.append(c_norm)

        if "signal_origin" in query and query["signal_origin"][0]:
            origin_val = query["signal_origin"][0].strip()
            if origin_val in _SIGNAL_CATEGORY_ORDER:
                matched_ids = compute_lead_ids_by_signal_source(conn, c).get(origin_val, [])
                if not matched_ids:
                    sql += " AND 1=0"
                else:
                    placeholders = ",".join("?" for _ in matched_ids)
                    sql += f" AND id IN ({placeholders})"
                    params.extend(matched_ids)
            else:
                sql += """ AND (
                    LOWER(COALESCE(signal_origin, '')) = LOWER(?)
                    OR EXISTS (
                        SELECT 1 FROM lead_signals ls
                        WHERE ls.lead_id = leads.id
                          AND LOWER(COALESCE(ls.signal_type, '')) = LOWER(?)
                    )
                )"""
                params.extend([origin_val, origin_val])

        if "sector" in query and query["sector"][0]:
            sec_val = query["sector"][0].strip()
            if sec_val == "Não Classificado":
                sql += " AND (sector IS NULL OR TRIM(sector) = '')"
            else:
                sql += " AND TRIM(COALESCE(sector, '')) = ?"
                params.append(sec_val)

        if "missing_dm" in query and str(query["missing_dm"][0]).strip().lower() in ("1", "true", "yes"):
            sql += """ AND (
                LOWER(COALESCE(contact_name, '')) LIKE ?
                OR TRIM(COALESCE(contact_name, '')) = ''
                OR NOT EXISTS (
                    SELECT 1 FROM lead_decision_makers dm
                    WHERE dm.lead_id = leads.id AND dm.fit_score >= 40
                )
            )"""
            params.append("%por enriquecer%")

        if "open_innovation" in query and str(query["open_innovation"][0]).strip().lower() in ("1", "true", "yes"):
            sql += """ AND (
                COALESCE(is_open_innovation, 0) = 1
                OR EXISTS (
                    SELECT 1 FROM lead_signals ls
                    WHERE ls.lead_id = leads.id
                      AND ls.signal_type = ?
                )
            )"""
            params.append(OPEN_INNOVATION_SIGNAL_TYPE)

        if "date_from" in query and query["date_from"][0]:
            sql += " AND SUBSTR(COALESCE(created_at, ''), 1, 10) >= ?"
            params.append(query["date_from"][0].strip()[:10])

        if "date_to" in query and query["date_to"][0]:
            sql += " AND SUBSTR(COALESCE(created_at, ''), 1, 10) <= ?"
            params.append(query["date_to"][0].strip()[:10])

        if "search" in query and query["search"][0]:
            term = f"%{query['search'][0]}%"
            sql += " AND (LOWER(COALESCE(company_name, '')) LIKE LOWER(?) OR LOWER(COALESCE(substrate_material, '')) LIKE LOWER(?) OR LOWER(COALESCE(technical_challenge, '')) LIKE LOWER(?) OR LOWER(COALESCE(contact_name, '')) LIKE LOWER(?) OR LOWER(COALESCE(cae_description, '')) LIKE LOWER(?))"
            params.extend([term, term, term, term, term])

        sql += " ORDER BY COALESCE(is_open_innovation, 0) DESC, lead_score DESC"
        c.execute(sql, params)
        rows = [dict(r) for r in c.fetchall()]
        conn.close()
        enriched_rows = _attach_feasibility_summary(rows)
        bucket = (query.get("feasibility_bucket", [""])[0] or "").strip().lower()
        if bucket == "viable":
            return [r for r in enriched_rows if str(r.get("feasibility_status") or "").startswith("VIABLE_CANDIDATES")]
        if bucket == "no_solution":
            return [r for r in enriched_rows if str(r.get("feasibility_status") or "") == "NO_VIABLE_SOLUTION"]
        return enriched_rows

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path == "/api/health":
            db_stat = get_database_runtime_status()
            return self._send_json({
                "status": "ok",
                "service": "Science 351 Native API",
                "version": "1.2.0",
                "db_engine": db_stat.get("active_engine"),
                "postgres_reachable": db_stat.get("postgres_reachable"),
            })

        if path == "/api/spain/harvest-progress":
            from lead_discovery.spain_exhaustive_harvester import get_spain_harvest_progress
            return self._send_json(get_spain_harvest_progress(DB_PATH))

        if path == "/api/clusters":
            try:
                from solution_clustering import list_solution_clusters
                ctry = (query.get("country", [""])[0] or query.get("pais", [""])[0] or "").strip()
                val_st = (query.get("validation_status", [""])[0] or "").strip()
                srch = (query.get("search", [""])[0] or "").strip()
                return self._send_json(list_solution_clusters(country=ctry, validation_status=val_st, search=srch, db_path=DB_PATH))
            except Exception as e:
                return self._send_json({"detail": str(e)}, 500)

        if path.startswith("/api/clusters/") and path.endswith("/zoho-bigin-payload"):
            try:
                from solution_clustering import build_zoho_bigin_deals_payload
                cid = int(path.split("/")[3])
                ok_gate, gate_status, gate_err = _verify_zoho_scientific_homologation(DB_PATH, cluster_id=cid)
                if not ok_gate:
                    return self._send_json(gate_err, gate_status)
                return self._send_json(build_zoho_bigin_deals_payload(cluster_id=cid, db_path=DB_PATH))
            except Exception as e:
                return self._send_json({"detail": str(e)}, 500)

        if path.startswith("/api/clusters/"):
            try:
                from solution_clustering import get_solution_cluster_detail
                cid = int(path.split("/")[3])
                ctry = (query.get("country", [""])[0] or query.get("pais", [""])[0] or "").strip()
                val_st = (query.get("validation_status", [""])[0] or "").strip()
                detail = get_solution_cluster_detail(cid, country=ctry, validation_status=val_st, db_path=DB_PATH)
                if not detail:
                    return self._send_json({"detail": "Cluster não encontrado"}, 404)
                return self._send_json(detail)
            except Exception as e:
                return self._send_json({"detail": str(e)}, 500)

        if path.startswith("/api/leads/") and path.endswith("/zoho-bigin-payload"):
            try:
                from solution_clustering import build_zoho_bigin_deals_payload
                lid = int(path.split("/")[3])
                ok_gate, gate_status, gate_err = _verify_zoho_scientific_homologation(DB_PATH, lead_ids=[lid])
                if not ok_gate:
                    return self._send_json(gate_err, gate_status)
                return self._send_json(build_zoho_bigin_deals_payload(lead_id=lid, db_path=DB_PATH))
            except Exception as e:
                return self._send_json({"detail": str(e)}, 500)

        if path == "/api/analytics/overview":
            top_limit = int(query.get("top_limit", ["15"])[0]) if query.get("top_limit") else 15
            return self._send_json(get_pipeline_analytics_overview(top_limit=top_limit))

        if path == "/api/dashboard/overview":
            try:
                sector = (query.get("sector", [""])[0] or "").strip()
                date_from = (query.get("date_from", [""])[0] or "").strip()
                date_to = (query.get("date_to", [""])[0] or "").strip()
                country = (query.get("country", [""])[0] or query.get("pais", [""])[0] or "").strip()
                return self._send_json(
                    get_executive_dashboard_overview(
                        sector=sector,
                        date_from=date_from,
                        date_to=date_to,
                        country=country,
                        db_path=DB_PATH,
                    )
                )
            except Exception as e:
                return self._send_json({"detail": str(e)}, 500)

        if path == "/api/analytics/sql-health":
            return self._send_json(get_sql_health_summary())

        if path == "/api/leads/analysis-progress":
            return self._send_json(get_analysis_progress())

        if path == "/api/leads/enrichment-progress":
            return self._send_json(get_enrichment_progress())

        if path == "/api/leads/seed-progress":
            return self._send_json(get_seed_enrichment_progress())

        if path == "/api/leads/stats":
            conn = get_db_connection(DB_PATH)
            ensure_open_innovation_schema(conn)
            c = conn.cursor()
            country_param = (query.get("country", [""])[0] or query.get("pais", [""])[0] or "").strip()
            c_where = ""
            if country_param:
                c_norm = normalize_country(country_param)
                if c_norm == "PT":
                    c_where = " WHERE (country IS NULL OR TRIM(country) = '' OR UPPER(TRIM(country)) IN ('PT', 'PRT', 'PORTUGAL'))"
                elif c_norm == "ES":
                    c_where = " WHERE UPPER(TRIM(COALESCE(country, ''))) IN ('ES', 'ESP', 'ESPANHA', 'ESPAÑA', 'SPAIN')"
                elif c_norm == "CH":
                    c_where = " WHERE UPPER(TRIM(COALESCE(country, ''))) IN ('CH', 'CHE', 'SUÍÇA', 'SUICA', 'SWITZERLAND', 'SCHWEIZ', 'SUISSE', 'SVIZZERA')"

            c.execute(f"SELECT COUNT(*) FROM leads{c_where}")
            total = c.fetchone()[0]

            c.execute(f"SELECT status, count(*) FROM leads{c_where} GROUP BY status")
            by_status = {r[0]: r[1] for r in c.fetchall()}

            c.execute(f"SELECT primary_directive, count(*) FROM leads{c_where} GROUP BY primary_directive")
            by_directive = {r[0]: r[1] for r in c.fetchall()}

            c.execute(f"SELECT urgency_level, count(*) FROM leads{c_where} GROUP BY urgency_level")
            by_urgency = {r[0]: r[1] for r in c.fetchall()}

            by_tipo_dor_lead = {
                "Dor Explícita": 0,
                "I&D Ativo / Histórico": 0,
                "Pressão Regulatória": 0,
            }
            try:
                c.execute(f"SELECT COALESCE(NULLIF(TRIM(tipo_dor_lead), ''), 'Pressão Regulatória'), count(*) FROM leads{c_where} GROUP BY 1")
                for r in c.fetchall():
                    k = str(r[0] or "Pressão Regulatória").strip()
                    by_tipo_dor_lead[k] = by_tipo_dor_lead.get(k, 0) + int(r[1] or 0)
            except Exception:
                pass

            c.execute("SELECT country, count(*) FROM leads GROUP BY country")
            by_country = {"PT": 0, "ES": 0, "CH": 0}
            for r in c.fetchall():
                nc = normalize_country(r[0])
                by_country[nc] = by_country.get(nc, 0) + int(r[1] or 0)

            c.execute(f"SELECT COALESCE(SUM(estimated_budget), 0) FROM leads{c_where}")
            total_value = c.fetchone()[0]

            c.execute(f"SELECT COUNT(*) FROM leads{c_where + (' AND' if c_where else ' WHERE')} scientist_approved = 1")
            approved_by_scientists = c.fetchone()[0]

            c.execute(f"SELECT COUNT(*) FROM leads{c_where + (' AND' if c_where else ' WHERE')} proposal_generated = 1")
            proposals_ready = c.fetchone()[0]

            open_innovation_count = 0
            try:
                c.execute(
                    f"""
                    SELECT COUNT(*) FROM leads{c_where + (' AND' if c_where else ' WHERE')} (
                        COALESCE(is_open_innovation, 0) = 1
                        OR EXISTS (
                            SELECT 1 FROM lead_signals ls
                            WHERE ls.lead_id = leads.id AND ls.signal_type = ?
                        )
                    )
                    """,
                    (OPEN_INNOVATION_SIGNAL_TYPE,),
                )
                open_innovation_count = int(c.fetchone()[0] or 0)
            except Exception:
                pass

            by_signal_source = get_signal_source_counts(conn, c)

            # Contadores dedicados para as 3 áreas de navegação (Leads com Solução, Sem Solução, Ideias)
            viable_leads_count = 0
            no_solution_leads_count = 0
            try:
                c.execute(
                    """
                    SELECT fr.feasibility_status, COUNT(*)
                    FROM feasibility_reports fr
                    INNER JOIN (
                        SELECT lead_id, MAX(id) AS max_id
                        FROM feasibility_reports
                        WHERE lead_id IS NOT NULL
                        GROUP BY lead_id
                    ) latest ON fr.id = latest.max_id
                    INNER JOIN leads l ON l.id = fr.lead_id
                    GROUP BY fr.feasibility_status
                    """
                )
                for st_row in c.fetchall():
                    st_val = str(st_row[0] or "")
                    cnt_val = int(st_row[1] or 0)
                    if st_val.startswith("VIABLE_CANDIDATES"):
                        viable_leads_count += cnt_val
                    elif st_val == "NO_VIABLE_SOLUTION":
                        no_solution_leads_count += cnt_val
            except Exception:
                pass

            ideas_count = 0
            try:
                init_ideas_table(DB_PATH)
                c.execute("SELECT COUNT(*) FROM science351_ideas")
                ideas_count = int(c.fetchone()[0] or 0)
            except Exception:
                pass

            conn.close()

            return self._send_json({
                "total_leads": total,
                "by_status": by_status,
                "by_directive": by_directive,
                "by_urgency": by_urgency,
                "by_tipo_dor_lead": by_tipo_dor_lead,
                "by_country": by_country,
                "by_signal_source": by_signal_source,
                "viable_leads_count": viable_leads_count,
                "no_solution_leads_count": no_solution_leads_count,
                "ideas_count": ideas_count,
                "total_pipeline_value": total_value,
                "approved_by_scientists": approved_by_scientists,
                "proposals_ready": proposals_ready,
                "open_innovation_count": open_innovation_count,
            })

        if path == "/api/ideas":
            try:
                return self._send_json(list_science_ideas(DB_PATH))
            except Exception as e:
                return self._send_json({"detail": str(e)}, 500)

        if path == "/api/leads/export-xlsx":
            try:
                rows = self._query_filtered_leads(query)
                xlsx_bytes = export_leads_xlsx_bytes(rows, db_path=DB_PATH)
                stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
                if "lead_id" in query and query["lead_id"][0] and len(rows) == 1:
                    slug = "".join(ch if ch.isalnum() else "_" for ch in rows[0]["company_name"]).strip("_")[:40]
                    fname = f"Science351_Lead_{slug}_{stamp}.xlsx"
                else:
                    fname = f"Science351_Leads_Pipeline_{stamp}.xlsx"
                return self._send_bytes(
                    xlsx_bytes,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    fname,
                )
            except Exception as e:
                return self._send_json({"detail": str(e)}, 500)

        if path == "/api/leads":
            return self._send_json(self._query_filtered_leads(query))

        if path.startswith("/api/leads/") and path.endswith("/signals"):
            try:
                lead_id = int(path.split("/")[3])
                return self._send_json(get_signals_for_lead(lead_id))
            except Exception as e:
                return self._send_json({"detail": str(e)}, 500)

        if path.startswith("/api/leads/") and path.endswith("/decision-makers"):
            try:
                lead_id = int(path.split("/")[3])
                return self._send_json(get_lead_enrichment_details(lead_id))
            except Exception as e:
                return self._send_json({"detail": str(e)}, 500)

        if path.startswith("/api/leads/") and path.endswith("/qualification-dossier"):
            try:
                lead_id = int(path.split("/")[3])
                res = build_lead_qualification_dossier(lead_id)
                if res.get("error"):
                    return self._send_json(res, 404)
                return self._send_json(res)
            except Exception as e:
                return self._send_json({"detail": str(e)}, 500)

        if path.startswith("/api/leads/") and path.endswith("/latest-feasibility"):
            try:
                lead_id = int(path.split("/")[3])
                init_scientific_tables()
                conn = get_db_connection(DB_PATH)
                c = conn.cursor()
                c.execute(
                    "SELECT report_json FROM feasibility_reports WHERE lead_id = ? ORDER BY id DESC LIMIT 1",
                    (lead_id,),
                )
                row = c.fetchone()
                conn.close()
                if not row:
                    return self._send_json({"found": False})
                report = json.loads(row["report_json"])
                report["found"] = True
                return self._send_json(report)
            except Exception as e:
                return self._send_json({"detail": str(e)}, 500)

        if path.startswith("/api/leads/") and not path.endswith("/stats"):
            try:
                lead_id = int(path.split("/")[-1])
                conn = get_db_connection(DB_PATH)
                c = conn.cursor()
                c.execute("SELECT * FROM leads WHERE id = ?", (lead_id,))
                row = c.fetchone()
                conn.close()
                if not row:
                    return self._send_json({"detail": "Lead não encontrada"}, 404)
                enriched = _attach_feasibility_summary([dict(row)])[0]
                return self._send_json(enriched)
            except ValueError:
                pass

        return self._send_json({"detail": "Not Found"}, 404)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path

        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length).decode("utf-8") if content_length > 0 else "{}"
        try:
            data = json.loads(body) if body else {}
        except Exception:
            data = {}

        if path == "/api/leads/scan-now":
            result = run_portuguese_signal_scan()
            start_pending_feasibility_worker()
            start_pending_enrichment_worker()
            result["analysis_started"] = True
            result["enrichment_started"] = True
            return self._send_json(result)

        if path == "/api/leads/requalify":
            result = requalify_database_by_problem_evidence()
            return self._send_json(result)

        if path == "/api/leads/import-seed":
            try:
                csv_path = (data.get("csv_path") or DEFAULT_SEED_CSV).strip()
                purge_invalid = bool(data.get("purge_invalid", True))
                include_official = bool(data.get("include_official_lists", False))
                use_web_scrape = bool(data.get("use_web_scrape", True))
                use_serper = bool(data.get("use_serper", True))
                enrich_mode = str(data.get("enrich_mode", "background")).strip().lower()
                max_cap = 300 if include_official else 100
                enrich_limit = max(0, min(int(data.get("enrich_limit", max_cap)), max_cap))
                generate_rag = bool(data.get("generate_rag", True))

                result = ingest_seed_100_pt(
                    csv_path=csv_path,
                    db_path=DB_PATH,
                    purge_invalid=purge_invalid,
                    include_official_lists=include_official,
                    use_web_scrape=use_web_scrape,
                    use_serper=use_serper,
                )
                target_ids = result["lead_ids"][:enrich_limit]
                if enrich_mode == "sync" and target_ids:
                    result["enriched_accounts"] = [
                        enrich_and_synthesize_seed_account(lid, db_path=DB_PATH, generate_rag=generate_rag)
                        for lid in target_ids
                    ]
                elif enrich_mode == "background" and target_ids:
                    started = start_seed_enrichment_worker(
                        lead_ids=target_ids,
                        db_path=DB_PATH,
                        generate_rag=generate_rag,
                        max_items=enrich_limit,
                    )
                    result["enrichment_worker_started"] = started
                    result["progress"] = get_seed_enrichment_progress()
                return self._send_json(result)
            except FileNotFoundError as exc:
                return self._send_json({"detail": str(exc)}, 404)
            except Exception as exc:
                return self._send_json({"detail": str(exc)}, 500)

        if path == "/api/leads/harvest-official-lists":
            try:
                csv_path = (data.get("csv_path") or DEFAULT_SEED_CSV).strip()
                include_official = bool(data.get("include_official_lists", True))
                use_web_scrape = bool(data.get("use_web_scrape", True))
                use_serper = bool(data.get("use_serper", True))
                purge_invalid = bool(data.get("purge_invalid", True))
                enrich_mode = str(data.get("enrich_mode", "background")).strip().lower()
                enrich_limit = max(0, min(int(data.get("enrich_limit", 250)), 300))
                generate_rag = bool(data.get("generate_rag", True))

                result = ingest_seed_and_official_lists_pt(
                    csv_path=csv_path,
                    include_official_lists=include_official,
                    use_web_scrape=use_web_scrape,
                    use_serper=use_serper,
                    db_path=DB_PATH,
                    purge_invalid=purge_invalid,
                )
                target_ids = result["lead_ids"][:enrich_limit]
                if enrich_mode == "sync" and target_ids:
                    result["enriched_accounts"] = [
                        enrich_and_synthesize_seed_account(lid, db_path=DB_PATH, generate_rag=generate_rag)
                        for lid in target_ids
                    ]
                elif enrich_mode == "background" and target_ids:
                    started = start_seed_enrichment_worker(
                        lead_ids=target_ids,
                        db_path=DB_PATH,
                        generate_rag=generate_rag,
                        max_items=enrich_limit,
                    )
                    result["enrichment_worker_started"] = started
                    result["progress"] = get_seed_enrichment_progress()
                return self._send_json(result)
            except FileNotFoundError as exc:
                return self._send_json({"detail": str(exc)}, 404)
            except Exception as exc:
                return self._send_json({"detail": str(exc)}, 500)

        if path == "/api/clusters/rebuild":
            try:
                from solution_clustering import rebuild_solution_clusters
                thr = float(data.get("similarity_threshold", 80.0))
                return self._send_json(rebuild_solution_clusters(similarity_threshold=thr, db_path=DB_PATH))
            except Exception as e:
                return self._send_json({"detail": str(e)}, 500)

        if path.startswith("/api/clusters/") and path.endswith("/validate-batch"):
            try:
                from solution_clustering import validate_cluster_batch
                cid = int(path.split("/")[3])
                res = validate_cluster_batch(
                    cid,
                    scientist_name=str(data.get("scientist_name") or "Equipa Científica Science 351"),
                    scientist_notes=str(data.get("scientist_notes") or ""),
                    lead_ids=data.get("lead_ids"),
                    db_path=DB_PATH,
                )
                return self._send_json(res)
            except Exception as e:
                return self._send_json({"detail": str(e)}, 500)

        if path.startswith("/api/clusters/") and path.endswith("/generate-proposals-batch"):
            try:
                from solution_clustering import generate_cluster_proposals_batch
                cid = int(path.split("/")[3])
                res = generate_cluster_proposals_batch(
                    cid,
                    lead_ids=data.get("lead_ids"),
                    first_contact_no_price=bool(data.get("first_contact_no_price", True)),
                    duration_months=int(data.get("duration_months", 3)),
                    db_path=DB_PATH,
                )
                return self._send_json(res)
            except Exception as e:
                return self._send_json({"detail": str(e)}, 500)

        if path == "/api/leads/analyze-pending":
            started = start_pending_feasibility_worker()
            progress = get_analysis_progress()
            progress["started"] = started
            return self._send_json(progress)

        if path == "/api/leads/enrich-pending":
            force_rerun = bool(data.get("force", True))
            started = start_pending_enrichment_worker(force_rerun=force_rerun)
            progress = get_enrichment_progress()
            progress["started"] = started
            return self._send_json(progress)

        if path.startswith("/api/leads/") and path.endswith("/enrich-decision-maker"):
            try:
                lead_id = int(path.split("/")[3])
                overwrite = bool(data.get("overwrite", True))
                res = enrich_lead_decision_makers(lead_id, overwrite_existing=overwrite)
                if res.get("error"):
                    return self._send_json(res, 404)
                return self._send_json(res)
            except Exception as e:
                return self._send_json({"detail": str(e)}, 500)

        if path.startswith("/api/leads/") and path.endswith("/refresh-origin-dossier"):
            try:
                lead_id = int(path.split("/")[3])
                res = refresh_lead_origin_evidence(lead_id)
                if res.get("error"):
                    return self._send_json(res, 404)
                return self._send_json(res)
            except Exception as e:
                return self._send_json({"detail": str(e)}, 500)

        if "/decision-makers/" in path and path.endswith("/select") and path.startswith("/api/leads/"):
            try:
                parts = path.strip("/").split("/")
                # api / leads / {lead_id} / decision-makers / {dm_id} / select
                lead_id = int(parts[2])
                dm_id = int(parts[4])
                selected = select_primary_decision_maker(lead_id, dm_id)
                if not selected:
                    return self._send_json({"detail": "Candidato não encontrado"}, 404)
                return self._send_json({"message": "Decisor principal atualizado", "selected": selected})
            except Exception as e:
                return self._send_json({"detail": str(e)}, 500)

        # Fase 3: Laboratório Livre de Viabilidade Química-Mecânica
        if path == "/api/scientific-research/analyze":
            substrate = (data.get("substrate") or "").strip()
            challenge = (data.get("challenge") or "").strip()
            if not substrate or not challenge:
                return self._send_json({"detail": "Os campos 'substrate' e 'challenge' são obrigatórios."}, 400)
            brief = analyze_feasibility(
                substrate=substrate,
                challenge=challenge,
                directive=(data.get("directive") or "PPWR").strip(),
                company_name=(data.get("company_name") or "Simulação Livre Science 351").strip(),
                target_trl=(data.get("target_trl") or "TRL 4-6").strip(),
                regulatory_trigger=(data.get("regulatory_trigger") or "").strip(),
                lead_id=data.get("lead_id"),
                cae=(data.get("cae") or "").strip(),
                sector=(data.get("sector") or "").strip(),
            )
            return self._send_json(brief)

        # Fase 3: Motor Científico Multi-Fonte Real (Química + Mecânica + Regulação)
        if path.startswith("/api/leads/") and path.endswith("/simulate-rag-brief"):
            lead_id = int(path.split("/")[3])
            conn = get_db_connection(DB_PATH)
            c = conn.cursor()
            c.execute("SELECT * FROM leads WHERE id = ?", (lead_id,))
            row = c.fetchone()
            conn.close()
            if not row:
                return self._send_json({"detail": "Lead não encontrada"}, 404)

            rkeys = row.keys() if hasattr(row, "keys") else []
            brief = analyze_feasibility(
                substrate=row["substrate_material"] or "Polímero / Substrato industrial",
                challenge=row["technical_challenge"] or "Transição regulamentar",
                directive=row["primary_directive"] or "PPWR",
                company_name=row["company_name"],
                target_trl=row["target_trl"] or "TRL 4-6",
                regulatory_trigger=row["regulatory_trigger"] or "",
                lead_id=lead_id,
                cae=(row["cae"] if "cae" in rkeys else "") or "",
                sector=(row["sector"] if "sector" in rkeys else (row["cae_description"] if "cae_description" in rkeys else "")) or "",
            )
            return self._send_json(brief)

        # Fase 3: Validação Humana Obrigatória pelos Cientistas Seniores
        if path.startswith("/api/leads/") and path.endswith("/scientist-approval"):
            lead_id = int(path.split("/")[3])
            scientist_name = data.get("scientist_name", "Doutor Cientista Sénior (Science 351)")
            scientist_notes = data.get("scientist_notes", "Hipóteses de bancada e viabilidade técnica revistas e aprovadas.")
            approved = data.get("approved", True)

            conn = get_db_connection(DB_PATH)
            c = conn.cursor()
            now = datetime.now(timezone.utc).isoformat()
            new_status = "Em Análise Técnica" if approved else "Revisão Científica Solicitada"
            c.execute("""
            UPDATE leads SET 
                scientist_approved = ?, 
                scientist_name = ?, 
                scientist_notes = ?,
                status = ?,
                updated_at = ?
            WHERE id = ?
            """, (1 if approved else 0, scientist_name, scientist_notes, new_status, now, lead_id))
            conn.commit()
            conn.close()
            return self._send_json({"message": "Validação científica registada com sucesso", "approved": approved, "scientist": scientist_name})

        # Fase 4: Cálculo CPQ Paramétrico + SIFIDE II + Geração de Proposta
        if path.startswith("/api/leads/") and path.endswith("/generate-proposal"):
            lead_id = int(path.split("/")[3])
            raw_selected = data.get("selected_tracks")
            margin_discount = float(data.get("proposal_discount", 0.0) or 0.0)

            conn = get_db_connection(DB_PATH)
            c = conn.cursor()
            rep_row = c.execute(
                "SELECT report_json FROM feasibility_reports WHERE lead_id = ? ORDER BY id DESC LIMIT 1",
                (lead_id,),
            ).fetchone()

            project_tracks = []
            report_cost_unit = ""
            rep_data = {}
            if rep_row and rep_row["report_json"]:
                try:
                    rep_data = json.loads(rep_row["report_json"])
                    project_tracks = rep_data.get("project_tracks") or []
                    report_cost_unit = rep_data.get("cost_unit") or (rep_data.get("sector_regime") or {}).get("cost_unit") or ""
                except Exception:
                    pass

            matched_tracks = []
            normalized_sel = "CUSTOM"
            if raw_selected is not None and project_tracks:
                if isinstance(raw_selected, list):
                    wanted_ids = {str(x).strip().upper() for x in raw_selected if str(x).strip()}
                    if "ALL" in wanted_ids:
                        matched_tracks = list(project_tracks)
                        normalized_sel = "ALL"
                    else:
                        matched_tracks = [t for t in project_tracks if str(t.get("track_id", "")).upper() in wanted_ids]
                        normalized_sel = ",".join(str(t.get("track_id", "")).upper() for t in matched_tracks) or "NONE"
                else:
                    sel_str = str(raw_selected).strip().upper()
                    if sel_str == "ALL":
                        matched_tracks = list(project_tracks)
                        normalized_sel = "ALL"
                    elif sel_str in ("A", "B"):
                        matched_tracks = [t for t in project_tracks if str(t.get("track_id", "")).upper() == sel_str]
                        normalized_sel = sel_str

            if matched_tracks:
                default_bench = sum(float(t.get("bench_hours", 0)) for t in matched_tracks)
                default_tech = sum(float(t.get("technician_hours", 0)) for t in matched_tracks)
                default_cons = sum(float(t.get("consumables_cost", 0.0)) for t in matched_tracks)
            elif raw_selected is None and project_tracks and all(data.get(k) is None for k in ("bench_hours", "technician_hours", "consumables_cost")):
                matched_tracks = list(project_tracks)
                normalized_sel = "ALL"
                default_bench = sum(float(t.get("bench_hours", 0)) for t in matched_tracks)
                default_tech = sum(float(t.get("technician_hours", 0)) for t in matched_tracks)
                default_cons = sum(float(t.get("consumables_cost", 0.0)) for t in matched_tracks)
            else:
                default_bench = 90
                default_tech = 70
                default_cons = 4800.0

            bench_hours = float(data["bench_hours"]) if data.get("bench_hours") is not None else default_bench
            technician_hours = float(data["technician_hours"]) if data.get("technician_hours") is not None else default_tech
            consumables = float(data["consumables_cost"]) if data.get("consumables_cost") is not None else default_cons

            ensure_open_innovation_schema(conn)
            lead_row = c.execute(
                "SELECT company_name, country, contact_email, sector, primary_directive, substrate_material, technical_challenge, retainer_months, big_mac_multiplier, first_contact_no_price, proposal_generated, tipo_dor_lead, is_open_innovation FROM leads WHERE id = ?",
                (lead_id,),
            ).fetchone()
            lead_info = dict(lead_row) if lead_row else {}
            sig_rows = c.execute(
                "SELECT signal_type, source_name, title, excerpt, source_url FROM lead_signals WHERE lead_id = ? ORDER BY id DESC",
                (lead_id,),
            ).fetchall()
            oi_challenge = extract_open_innovation_challenge([dict(s) for s in sig_rows])
            is_oi_lead = bool(lead_info.get("is_open_innovation")) or (oi_challenge is not None)
            lead_country = normalize_country(data.get("country") or lead_info.get("country"))
            proposal_lang = normalize_proposal_language(
                data.get("proposal_language") or data.get("language"),
                lead_country,
            )
            duration_months = int(data.get("duration_months") or data.get("retainer_months") or lead_info.get("retainer_months") or 3)
            if data.get("big_mac_multiplier") is not None:
                raw_bmac = data.get("big_mac_multiplier")
            elif lead_info.get("proposal_generated") and lead_info.get("big_mac_multiplier") is not None:
                raw_bmac = lead_info.get("big_mac_multiplier")
            else:
                db_bmac = lead_info.get("big_mac_multiplier")
                raw_bmac = None if (lead_country != "PT" and (db_bmac is None or abs(float(db_bmac) - 1.0) < 1e-6)) else db_bmac
            if "first_contact_no_price" in data and data.get("first_contact_no_price") is not None:
                first_contact_no_price = bool(data.get("first_contact_no_price"))
            else:
                db_fcnp = lead_info.get("first_contact_no_price")
                first_contact_no_price = True if db_fcnp is None else bool(int(db_fcnp))

            # Modelo de custos paramétricos Science 351 (horas de referência) + Regime de Avença 160 créditos/mês
            cost_bench = bench_hours * 120.0
            cost_tech = technician_hours * 65.0
            retainer_res = calculate_retainer_cpq(
                country=lead_country,
                bench_hours=bench_hours,
                technician_hours=technician_hours,
                consumables_cost=consumables,
                duration_months=duration_months,
                margin_discount=margin_discount,
                big_mac_multiplier=float(raw_bmac) if raw_bmac is not None else None,
                first_contact_no_price=first_contact_no_price,
                company_name=str(lead_info.get("company_name") or ""),
                contact_email=str(lead_info.get("contact_email") or ""),
            )
            multilingual_proposal = generate_multilingual_proposal_content(
                language=proposal_lang,
                country=lead_country,
                company_name=str(lead_info.get("company_name") or f"Lead {lead_id}"),
                sector=str(lead_info.get("sector") or ""),
                directive=str(lead_info.get("primary_directive") or "PPWR"),
                substrate=str(lead_info.get("substrate_material") or ""),
                challenge=str(lead_info.get("technical_challenge") or ""),
                tipo_dor_lead=str(lead_info.get("tipo_dor_lead") or ""),
                report_data=rep_data,
                retainer_res=retainer_res,
                use_llm_translation=bool(data.get("use_llm_translation", True)),
                is_open_innovation=is_oi_lead,
                open_innovation_challenge=oi_challenge,
            )

            total_proposal_price = retainer_res["total_proposal_price"]
            sifide_tax_credit = retainer_res["sifide_tax_credit"]
            net_cost_for_client = retainer_res["net_cost_for_client"]

            now = datetime.now(timezone.utc).isoformat()
            c.execute("""
            UPDATE leads SET 
                bench_hours = ?,
                technician_hours = ?,
                consumables_cost = ?,
                proposal_discount = ?,
                retainer_months = ?,
                big_mac_multiplier = ?,
                first_contact_no_price = ?,
                estimated_budget = ?,
                proposal_generated = 1,
                proposal_pdf_url = ?,
                status = 'RAG Gerado',
                updated_at = ?
            WHERE id = ?
            """, (
                bench_hours, technician_hours, consumables, margin_discount,
                retainer_res["duration_months"], retainer_res["big_mac_multiplier"],
                1 if first_contact_no_price else 0,
                total_proposal_price, f"/propostas/Science351_Proposta_Lead_{lead_id}_{proposal_lang}.txt",
                now, lead_id
            ))
            conn.commit()
            conn.close()

            return self._send_json({
                "bench_hours": bench_hours,
                "bench_rate": 120.0,
                "bench_total": cost_bench,
                "technician_hours": technician_hours,
                "technician_rate": 65.0,
                "technician_total": cost_tech,
                "consumables_cost": consumables,
                "total_proposal_price": round(total_proposal_price, 2),
                "sifide_rate": retainer_res["sifide_rate"],
                "sifide_tax_credit": round(sifide_tax_credit, 2),
                "net_cost_for_client": round(net_cost_for_client, 2),
                "country": retainer_res["country"],
                "proposal_language": proposal_lang,
                "proposal_language_label": multilingual_proposal["proposal_language_label"],
                "pricing_model": retainer_res["pricing_model"],
                "duration_months": retainer_res["duration_months"],
                "duration_label": retainer_res["duration_label"],
                "monthly_credits_capacity": retainer_res["monthly_credits_capacity"],
                "total_credits_capacity": retainer_res["total_credits_capacity"],
                "credits_used_total": retainer_res["credits_used_total"],
                "credits_breakdown": retainer_res["credits_breakdown"],
                "credits_utilization_pct": retainer_res["credits_utilization_pct"],
                "base_monthly_eur_pt": retainer_res["base_monthly_eur_pt"],
                "big_mac_multiplier": retainer_res["big_mac_multiplier"],
                "monthly_retainer_eur": retainer_res["monthly_retainer_eur"],
                "eur_to_chf_rate": retainer_res.get("eur_to_chf_rate"),
                "monthly_retainer_chf": retainer_res.get("monthly_retainer_chf"),
                "total_proposal_price_chf": retainer_res.get("total_proposal_price_chf"),
                "first_contact_no_price": retainer_res["first_contact_no_price"],
                "price_visible_to_client": retainer_res["price_visible_to_client"],
                "fiscal_framework": retainer_res["fiscal_framework"],
                "legal_compliance": retainer_res["legal_compliance"],
                "eprivacy_channel_rules": retainer_res.get("eprivacy_channel_rules"),
                "client_export_summary": multilingual_proposal["proposal_document_text"],
                "multilingual_proposal": multilingual_proposal,
                "selected_tracks": normalized_sel,
                "selected_track_ids": [t.get("track_id") for t in matched_tracks],
                "selected_tracks_summary": [
                    {
                        "track_id": t.get("track_id"),
                        "track_label": t.get("track_label"),
                        "pain_title": t.get("pain_title"),
                        "estimated_price": t.get("estimated_price"),
                        "net_cost_sifide": t.get("net_cost_sifide"),
                        "cost_unit": t.get("cost_unit"),
                    }
                    for t in matched_tracks
                ],
                "cost_unit": report_cost_unit,
                "pdf_filename": f"Science351_Proposta_Tecnica_Lead_{lead_id}_{proposal_lang}.txt"
            })

        # Área 2: Solução Alternativa Manual pelo Cientista -> VIABLE_CANDIDATES (Solução Cientista)
        if path.startswith("/api/leads/") and path.endswith("/manual-solution"):
            try:
                lead_id = int(path.split("/")[3])
                rep = save_manual_scientist_solution(lead_id, data, db_path=DB_PATH)
                return self._send_json(rep)
            except ValueError as ve:
                return self._send_json({"detail": str(ve)}, 400)
            except Exception as e:
                return self._send_json({"detail": str(e)}, 500)

        # Área 2: Reescrever desafio técnico e re-executar motor RAG global
        if path.startswith("/api/leads/") and path.endswith("/rewrite-challenge"):
            try:
                lead_id = int(path.split("/")[3])
                rep = rewrite_lead_challenge_and_rerun_rag(lead_id, data, db_path=DB_PATH)
                return self._send_json(rep)
            except ValueError as ve:
                return self._send_json({"detail": str(ve)}, 400)
            except Exception as e:
                return self._send_json({"detail": str(e)}, 500)

        # Área 3: Criar Ideia Science 351 (cliente específico ou setor/indústria)
        if path == "/api/ideas":
            try:
                idea = create_science_idea(data, db_path=DB_PATH)
                return self._send_json(idea, 201)
            except ValueError as ve:
                return self._send_json({"detail": str(ve)}, 400)
            except Exception as e:
                return self._send_json({"detail": str(e)}, 500)

        # Área 3: Aplicar / duplicar Ideia Science 351 a uma empresa existente ou nova
        if path.startswith("/api/ideas/") and path.endswith("/apply-to-lead"):
            try:
                idea_id = int(path.split("/")[3])
                res = apply_idea_to_lead(idea_id, data, db_path=DB_PATH)
                return self._send_json(res)
            except ValueError as ve:
                return self._send_json({"detail": str(ve)}, 400)
            except Exception as e:
                return self._send_json({"detail": str(e)}, 500)

        # Área 3: Homologação Científica de Ideia Science 351 (desbloqueia Zoho Bigin)
        if path.startswith("/api/ideas/") and path.endswith("/scientist-approval"):
            try:
                idea_id = int(path.split("/")[3])
                approved = bool(data.get("approved", True))
                new_status = "Homologada" if approved else "Ativa"
                now = datetime.now(timezone.utc).isoformat()
                conn = get_db_connection(DB_PATH)
                c = conn.cursor()
                c.execute(
                    "UPDATE science351_ideas SET status = ?, updated_at = ? WHERE id = ?",
                    (new_status, now, idea_id),
                )
                conn.commit()
                conn.close()
                return self._send_json({"idea_id": idea_id, "approved": approved, "status": new_status})
            except Exception as e:
                return self._send_json({"detail": str(e)}, 500)

        # Gate de Segurança Obrigatório: Sincronização / Exportação Zoho Bigin (`POST /api/crm/zoho-bigin/...`)
        if path.startswith("/api/crm/zoho-bigin"):
            try:
                from solution_clustering import build_zoho_bigin_deals_payload

                lead_ids_req = data.get("lead_ids")
                lead_id_req = data.get("lead_id")
                cluster_id_req = data.get("cluster_id")
                idea_id_req = data.get("idea_id")

                # Suportar também IDs no path: /api/crm/zoho-bigin/leads/<id>, /clusters/<id>, /ideas/<id>
                parts = [p for p in path.split("/") if p]
                if len(parts) >= 5 and parts[4].isdigit():
                    if parts[3] == "leads" and lead_id_req is None:
                        lead_id_req = int(parts[4])
                    elif parts[3] == "clusters" and cluster_id_req is None:
                        cluster_id_req = int(parts[4])
                    elif parts[3] == "ideas" and idea_id_req is None:
                        idea_id_req = int(parts[4])

                if idea_id_req is not None:
                    ok_gate, gate_status, gate_err = _verify_zoho_scientific_homologation(
                        DB_PATH, idea_id=int(idea_id_req)
                    )
                    if not ok_gate:
                        return self._send_json(gate_err, gate_status)
                    conn = get_db_connection(DB_PATH)
                    c = conn.cursor()
                    row = c.execute("SELECT id, title, country, proposal_language, status FROM science351_ideas WHERE id = ?", (int(idea_id_req),)).fetchone()
                    conn.close()
                    if not row:
                        return self._send_json({"detail": "Ideia não encontrada"}, 404)
                    return self._send_json({
                        "status": "ready_for_crm",
                        "crm_target": "Zoho Bigin",
                        "homologacao_cientifica": True,
                        "idea_id": row["id"],
                        "title": row["title"],
                        "country": row["country"],
                        "proposal_language": row["proposal_language"],
                        "message": f"Proposta da Ideia #{row['id']} ({row['title']}) homologada e preparada para envio ao Zoho Bigin.",
                    })

                if cluster_id_req is not None:
                    cid = int(cluster_id_req)
                    target_lids = [int(x) for x in lead_ids_req] if isinstance(lead_ids_req, list) and lead_ids_req else None
                    ok_gate, gate_status, gate_err = _verify_zoho_scientific_homologation(
                        DB_PATH, cluster_id=cid, lead_ids=target_lids
                    )
                    if not ok_gate:
                        return self._send_json(gate_err, gate_status)
                    payload = build_zoho_bigin_deals_payload(cluster_id=cid, db_path=DB_PATH)
                    payload["homologacao_cientifica"] = True
                    return self._send_json(payload)

                check_lids: List[int] = []
                if isinstance(lead_ids_req, list) and lead_ids_req:
                    check_lids = [int(x) for x in lead_ids_req]
                elif lead_id_req is not None:
                    check_lids = [int(lead_id_req)]

                if not check_lids:
                    return self._send_json(
                        {"detail": "Operação bloqueada: a proposta requer homologação científica prévia."},
                        403,
                    )

                ok_gate, gate_status, gate_err = _verify_zoho_scientific_homologation(
                    DB_PATH, lead_ids=check_lids
                )
                if not ok_gate:
                    return self._send_json(gate_err, gate_status)

                if len(check_lids) == 1:
                    payload = build_zoho_bigin_deals_payload(lead_id=check_lids[0], db_path=DB_PATH)
                    payload["homologacao_cientifica"] = True
                    return self._send_json(payload)

                batch_deals = []
                for lid in check_lids:
                    p = build_zoho_bigin_deals_payload(lead_id=lid, db_path=DB_PATH)
                    batch_deals.extend(p.get("data") or [])
                return self._send_json({
                    "crm_target": "Zoho Bigin",
                    "module": "Deals",
                    "homologacao_cientifica": True,
                    "deals_count": len(batch_deals),
                    "data": batch_deals,
                })
            except Exception as e:
                return self._send_json({"detail": str(e)}, 500)

        return self._send_json({"detail": "Not Found"}, 404)

    def do_PATCH(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path.startswith("/api/leads/"):
            try:
                lead_id = int(path.split("/")[-1])
                content_length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(content_length).decode("utf-8")
                data = json.loads(body)

                conn = get_db_connection(DB_PATH)
                ensure_open_innovation_schema(conn)
                c = conn.cursor()

                fields = []
                values = []
                allowed_fields = [
                    "status", "lead_score", "notes", "contact_name", "contact_role", 
                    "contact_email", "contact_phone", "urgency_level", "estimated_budget",
                    "scientist_approved", "scientist_name", "scientist_notes",
                    "country", "retainer_months", "big_mac_multiplier", "first_contact_no_price",
                    "is_open_innovation"
                ]
                for f in allowed_fields:
                    if f in data:
                        if f == "country":
                            val = normalize_country(data[f])
                        elif f == "is_open_innovation":
                            val = 1 if data[f] else 0
                        else:
                            val = data[f]
                        fields.append(f"{f} = ?")
                        values.append(val)

                if fields:
                    fields.append("updated_at = ?")
                    values.append(datetime.now(timezone.utc).isoformat())
                    values.append(lead_id)
                    query = f"UPDATE leads SET {', '.join(fields)} WHERE id = ?"
                    c.execute(query, values)
                    conn.commit()

                c.execute("SELECT * FROM leads WHERE id = ?", (lead_id,))
                updated_row = c.fetchone()
                conn.close()
                return self._send_json(dict(updated_row))
            except Exception as e:
                return self._send_json({"detail": str(e)}, 500)

        return self._send_json({"detail": "Not Found"}, 404)

if __name__ == "__main__":
    init_db()
    init_scientific_tables()
    init_lead_discovery_tables()
    init_enrichment_tables()
    start_pending_feasibility_worker()
    start_pending_enrichment_worker()
    server_address = ("127.0.0.1", 8000)
    httpd = ThreadingHTTPServer(server_address, ScienceHandler)
    print("API Science 351 (Multi-Fonte Química+Mecânica) a correr em http://127.0.0.1:8000")
    httpd.serve_forever()
