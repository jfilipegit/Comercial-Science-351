from typing import Optional
from datetime import datetime
from pydantic import BaseModel

class LeadBase(BaseModel):
    company_name: str
    nif: Optional[str] = None
    cae: Optional[str] = None
    cae_description: Optional[str] = None
    country: Optional[str] = "PT"
    city: Optional[str] = None
    website: Optional[str] = None
    size_employees: Optional[str] = None
    primary_directive: str
    regulatory_trigger: Optional[str] = None
    regulatory_deadline: Optional[str] = None
    urgency_level: Optional[str] = "Média"
    substrate_material: Optional[str] = None
    technical_challenge: Optional[str] = None
    target_trl: Optional[str] = "TRL 4-6"
    estimated_budget: Optional[float] = 25000.0
    contact_name: Optional[str] = None
    contact_role: Optional[str] = None
    contact_email: Optional[str] = None
    contact_linkedin: Optional[str] = None
    lead_score: Optional[int] = 50
    status: Optional[str] = "Novo"
    notes: Optional[str] = None

class LeadCreate(LeadBase):
    pass

class LeadUpdate(BaseModel):
    company_name: Optional[str] = None
    status: Optional[str] = None
    lead_score: Optional[int] = None
    notes: Optional[str] = None
    contact_name: Optional[str] = None
    contact_role: Optional[str] = None
    contact_email: Optional[str] = None
    technical_challenge: Optional[str] = None
    substrate_material: Optional[str] = None
    urgency_level: Optional[str] = None
    estimated_budget: Optional[float] = None

class LeadResponse(LeadBase):
    id: int
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

class LeadStats(BaseModel):
    total_leads: int
    by_status: dict[str, int]
    by_directive: dict[str, int]
    by_urgency: dict[str, int]
    total_pipeline_value: float
