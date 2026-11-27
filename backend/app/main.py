from typing import List, Optional
from fastapi import FastAPI, Depends, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
from sqlalchemy import func

from .database import engine, Base, get_db
from .models import Lead
from .schemas import LeadCreate, LeadUpdate, LeadResponse, LeadStats
from .scrapers.pt_companies import scan_portuguese_industrial_leads

# Cria as tabelas na base de dados SQLite
Base.metadata.create_all(bind=engine)

app = FastAPI(
    title="Science 351 • Motor Comercial & Gestão de Leads IA",
    description="Backend API para prospeção baseada em sinais regulatórios europeus e gestão de leads técnicas.",
    version="0.1.0"
)

# Configuração de CORS para ligação ao Frontend React
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("startup")
def startup_populate():
    """Inicializa com dados de benchmark se a base estiver vazia"""
    db = next(get_db())
    if db.query(Lead).count() == 0:
        leads_data = scan_portuguese_industrial_leads()
        for l in leads_data:
            db_lead = Lead(**l)
            db.add(db_lead)
        db.commit()

@app.get("/api/health")
def health_check():
    return {"status": "ok", "service": "Science 351 Commercial Engine", "version": "0.1.0"}

@app.get("/api/leads", response_model=List[LeadResponse])
def get_leads(
    directive: Optional[str] = Query(None, description="Filtrar por diretiva: PPWR, REACH, ESPR, CSRD"),
    status: Optional[str] = Query(None, description="Filtrar por status"),
    urgency: Optional[str] = Query(None, description="Filtrar por urgência"),
    search: Optional[str] = Query(None, description="Pesquisar por nome ou material"),
    db: Session = Depends(get_db)
):
    query = db.query(Lead)
    if directive:
        query = query.filter(Lead.primary_directive == directive)
    if status:
        query = query.filter(Lead.status == status)
    if urgency:
        query = query.filter(Lead.urgency_level == urgency)
    if search:
        search_filter = f"%{search}%"
        query = query.filter(
            (Lead.company_name.ilike(search_filter)) |
            (Lead.substrate_material.ilike(search_filter)) |
            (Lead.technical_challenge.ilike(search_filter))
        )
    return query.order_by(Lead.lead_score.desc()).all()

@app.get("/api/leads/stats", response_model=LeadStats)
def get_lead_stats(db: Session = Depends(get_db)):
    total = db.query(Lead).count()
    
    # Agrupamentos
    by_status = {}
    for st, count in db.query(Lead.status, func.count(Lead.id)).group_by(Lead.status).all():
        by_status[st] = count
        
    by_directive = {}
    for dirt, count in db.query(Lead.primary_directive, func.count(Lead.id)).group_by(Lead.primary_directive).all():
        by_directive[dirt] = count
        
    by_urgency = {}
    for urg, count in db.query(Lead.urgency_level, func.count(Lead.id)).group_by(Lead.urgency_level).all():
        by_urgency[urg] = count

    total_value = db.query(func.sum(Lead.estimated_budget)).scalar() or 0.0

    return LeadStats(
        total_leads=total,
        by_status=by_status,
        by_directive=by_directive,
        by_urgency=by_urgency,
        total_pipeline_value=total_value
    )

@app.get("/api/leads/{lead_id}", response_model=LeadResponse)
def get_lead(lead_id: int, db: Session = Depends(get_db)):
    lead = db.query(Lead).filter(Lead.id == lead_id).first()
    if not lead:
        raise HTTPException(status_code=404, detail="Lead não encontrada")
    return lead

@app.post("/api/leads", response_model=LeadResponse)
def create_lead(lead_in: LeadCreate, db: Session = Depends(get_db)):
    lead = Lead(**lead_in.dict())
    db.add(lead)
    db.commit()
    db.refresh(lead)
    return lead

@app.patch("/api/leads/{lead_id}", response_model=LeadResponse)
def update_lead(lead_id: int, lead_in: LeadUpdate, db: Session = Depends(get_db)):
    lead = db.query(Lead).filter(Lead.id == lead_id).first()
    if not lead:
        raise HTTPException(status_code=404, detail="Lead não encontrada")
    
    update_data = lead_in.dict(exclude_unset=True)
    for key, value in update_data.items():
        setattr(lead, key, value)
        
    db.commit()
    db.refresh(lead)
    return lead

@app.post("/api/leads/scan-now")
def trigger_scan(db: Session = Depends(get_db)):
    """Ação para importar/atualizar leads da base aberta industrial"""
    leads_data = scan_portuguese_industrial_leads()
    added_count = 0
    for item in leads_data:
        exists = db.query(Lead).filter(Lead.company_name == item["company_name"]).first()
        if not exists:
            db.add(Lead(**item))
            added_count += 1
    db.commit()
    return {"message": f"Varredura concluída. {added_count} novas empresas industriais adicionadas.", "added": added_count}

@app.post("/api/leads/{lead_id}/simulate-rag-brief")
def simulate_rag_brief(lead_id: int, db: Session = Depends(get_db)):
    """Simulação do motor RAG (Fase 3): gera minuta de viabilidade e referências científicas verificáveis"""
    lead = db.query(Lead).filter(Lead.id == lead_id).first()
    if not lead:
        raise HTTPException(status_code=404, detail="Lead não encontrada")

    brief = {
        "company": lead.company_name,
        "directive": lead.primary_directive,
        "substrate": lead.substrate_material,
        "challenge": lead.technical_challenge,
        "doi_references": [
            {"title": "Fluorine-free barrier coatings for paper packaging: A review", "doi": "10.1016/j.porgcoat.2023.107890", "year": 2023},
            {"title": "Recyclability and mechanical properties of post-consumer polyolefins", "doi": "10.1021/acs.est.2c04512", "year": 2024}
        ],
        "suggested_rtc_route": f"Adaptação de formulação hidrofóbica com base em polímeros bio-based e nanocelulose, assegurando compatibilidade com a diretiva {lead.primary_directive}.",
        "discovery_questions": [
            f"Qual o volume anual de material em risco de incumprimento com a diretiva {lead.primary_directive}?",
            "Qual é o tempo de prateleira (shelf-life) exigido para a barreira a vapor/oxigénio?",
            "Existem linhas de produção contínua ou o processo atual é por batelada?",
            "Qual o orçamento de dedução fiscal via SIFIDE II previsto para o atual exercício financeiro?"
        ]
    }
    return brief
