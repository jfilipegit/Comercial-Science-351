from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, Float, DateTime, Boolean
from .database import Base

class Lead(Base):
    __tablename__ = "leads"

    id = Column(Integer, primary_key=True, index=True)
    company_name = Column(String, index=True, nullable=False)
    nif = Column(String, index=True, nullable=True)
    cae = Column(String, index=True, nullable=True)
    cae_description = Column(String, nullable=True)
    country = Column(String, default="PT")
    city = Column(String, nullable=True)
    website = Column(String, nullable=True)
    size_employees = Column(String, nullable=True)
    
    # Sinais Regulatórios & Mercado
    primary_directive = Column(String, nullable=False)  # PPWR, REACH, ESPR, CSRD
    regulatory_trigger = Column(Text, nullable=True)     # Descrição do gatilho vinculativo
    regulatory_deadline = Column(String, nullable=True)    # ex: 2026/2030
    urgency_level = Column(String, default="Média")       # Crítica, Alta, Média, Baixa
    
    # Parâmetros Técnicos de Materiais
    substrate_material = Column(String, nullable=True)   # ex: Poliolefinas (PE/PP), PET, Celulose, etc.
    technical_challenge = Column(Text, nullable=True)    # ex: Substituição de PFAS em revestimentos barreira
    target_trl = Column(String, default="TRL 4-6")       # ex: TRL 3, TRL 5, TRL 7
    estimated_budget = Column(Float, default=25000.0)    # Estimativa de projeto em €
    
    # Decisor Técnico
    contact_name = Column(String, nullable=True)
    contact_role = Column(String, nullable=True)         # ex: Diretor de I&D, Responsável de Sustentabilidade
    contact_email = Column(String, nullable=True)
    contact_linkedin = Column(String, nullable=True)
    
    # Pipeline & Scoring
    lead_score = Column(Integer, default=50)             # 0 a 100
    status = Column(String, default="Novo")              # Novo, Qualificado, Em Análise Técnica, RAG Gerado, Reunião Agendada, Perdido
    notes = Column(Text, nullable=True)
    
    # Metadados de Auditoria
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
