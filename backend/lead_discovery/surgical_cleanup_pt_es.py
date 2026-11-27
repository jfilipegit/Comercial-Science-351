"""
Limpeza cirúrgica em Espanha (ES) e Portugal (PT) antes da abordagem comercial.

1. Espanha (ES):
   - Remove entidades de serviços, consultoria, advocacia, logística, média/rádio/AV,
     eventos, segurança contra incêndios, institutos económicos e nomes não-empresariais.
   - Corrige websites inválidos (boe.es, industriaquimica.es, retailactual.com, iymagazine.es)
     substituindo pelo domínio corporativo oficial (ou removendo se não for empresa industrial).
   - Filtra Agroindústria ES (FOOD+i / Clusaga / BDNS) mantendo apenas transformação industrial
     ou valorização de subprodutos/embalagem, removendo pequenos produtores primários/artesanais
     sem sinal técnico de I+D+i ou packaging.

2. Portugal (PT):
   - Remove ID 719 (Omnidea, Lda — aeroespacial/eólica fora do alvo industrial).
   - Corrige nomes concatenados: ID 305, ID 324, ID 271, ID 273.
   - Remove email de recrutamento 'bewerbung@fitesa.com' da Fitesa Portugal (ID 245).
"""
from __future__ import annotations

import json
import re
import sys
from typing import Any, Dict, List, Optional, Tuple

from db_core import get_db_connection
from scientific_engine.config import DB_PATH
from .enrichment import _extract_domain, _is_clean_corporate_domain, _strip_accents
from .spain_discovery import _extract_domain_from_serper_hit, _serper_search_cached_es
from .spain_noise_cleaner import classify_es_lead_noise

# Entidades ES específicas de serviços/consultoria/advocacia/logística/média/eventos/institutos
EXPLICIT_ES_REMOVE_NAMES = (
    "broseta abogados",
    "dhl supply chain",
    "movea consulting",
    "estrategia y direccion",
    "alten spain",
    "tetra proyectos",
    "prisma soporte industrial",
    "imagina radio",
    "ayhe productions",
    "proteccion y deteccion de incendios",
    "batteryfly smart energy",
    "mytra control",
    "it8",
    "junta 3",
    "ayming",
    "ideaconsulting",
    "ingenyus marketing inteligente",
    "azteca consulting",
    "green drop global consulting",
    "bspoke regulatory consulting",
    "clubmarketingmediterraneo",
    "grupo viube servicios y eventos",
    "instituto valenciano de investigaciones economicas",
    "servimedia",
    "valencianews",
    # Nomes não-empresariais
    "global cosmetics cluster",
    "aragon food & nutrition cluster",
    "aragon food and nutrition cluster",
    "pyd socio de beauty cluster",
    "elche y la industria del calzado",
    "maxima calidad y seguridad alimentaria",
    "asociaciones",
    "el consorcio",
    "zapatos elche",
    "seguridad laboral",
    "sector de belleza en catalunya",
)

# Padrões gerais de não-fabricantes de serviços em Espanha
ES_NON_MANUFACTURER_SERVICE_PATTERNS = (
    "abogados", "law firm", "despacho juridico", "bufete", "asesoria fiscal",
    "consulting", "consultoria", "consultores", "regulatory consulting",
    "marketing inteligente", "agencia de marketing", "clubmarketing",
    "servicios y eventos", "organizacion de eventos", "event management",
    "supply chain", "transporte y logistica", "operador logistico", "logistica ",
    "transportes ", "deteccion de incendios", "extintores", "contra incendios",
    "imagina radio", "productions", "audiovisual", "television",
    "investigaciones economicas", "servimedia", "valencianews",
    "soporte industrial", "estrategia y direccion", "recursos humanos",
    "seleccion de personal", "trabajo temporal", "correduria de seguros",
    "inmobiliaria", "promotora inmobiliaria", "arquitectura e ingenieria civil",
    "soluciones informaticas", "desarrollo de software", "agencia digital",
    "comunicacion y marketing", "estudio de diseno", "diseno grafico",
    "gestoria ", "auditoria ", "formacion empresarial",
)

ES_KNOWN_WEBSITE_CORRECTIONS: Dict[str, str] = {
    "pack2earth": "https://pack2earth.com",
}

ES_INVALID_MEDIA_OR_GOV_DOMAINS = (
    "boe.es",
    "industriaquimica.es",
    "retailactual.com",
    "iymagazine.es",
    "servimedia.es",
    "valencianews.es",
    "clubmarketingmediterraneo.com",
    "ivie.es",
)

# Pequenos produtores primários / artesanais sem transformação industrial ou I+D+i
SMALL_PRIMARY_AGRO_PATTERNS = (
    "charcuteria", "carniceria", "salsicharia", "jamoneria", "embutidos",
    "jamones ", "queseria", "quesos ", "ganaderia", "finca ", "huerta ",
    "fruteria", "frutas ", "verduras ", "pescaderia", "marisqueria", "mariscos ",
    "panaderia", "pasteleria", "confiteria", "chocolateria", "miel ",
    "apicultura", "vivero", "granja ", "criadero", "avicola ",
    "bodega ", "bodegas ", "vinedos ", "vinos ", "trufas ", "setas ",
    "hongos del cidacos", "conservas artesan", "aceites artesan", "almazara",
    "horno de pan", "obrador", "restaurante", "catering", "distribucion de bebidas",
    "comercial de carnes", "comercial ganadera", "cooperativa agraria",
    "sociedad agraria de transformacion", " sat ", "carnicas ", "matadero",
)

INDUSTRIAL_AGRO_KEEP_MARKERS = (
    " s.a", " s.a.u", " sa", "industrias", "grupo ", "alimentacion", "alimentaria",
    "ingredientes", "aditivos", "extractos", "biotecnolog", "biotech", "nutricion",
    "lacteos", "lacteas", "packaging", "envas", "subproducto", "valoriz",
    "laboratorio", "tecnologia", "innovacion", "i+d", "perte", "cdti", "einf",
)

PT_NAME_FIXES: Dict[int, Tuple[str, Optional[str]]] = {
    305: ("ICC - Indústrias e Comércio de Calçado, S.A. (Lavoro)", None),
    324: ("Vitacress Portugal, S.A.", None),
    271: ("Laboratórios Edol - Produtos Farmacêuticos, S.A.", "https://www.edol.pt"),
    273: ("Unilever Fima, Lda.", "https://www.unilever-fima.com"),
}


def _resolve_clean_es_website(company_name: str) -> str:
    hits = _serper_search_cached_es(f"{company_name} España web oficial", max_results=6, page=1)
    for h in hits:
        dom, _link, _title, _snip = _extract_domain_from_serper_hit(h)
        if not dom:
            continue
        if any(bad in dom for bad in ES_INVALID_MEDIA_OR_GOV_DOMAINS):
            continue
        is_noise, _ = classify_es_lead_noise(company_name, f"https://{dom}")
        if not is_noise and _is_clean_corporate_domain(dom):
            return f"https://{dom}"
    return ""


def _delete_lead_ids(conn: Any, lead_ids: List[int]) -> int:
    if not lead_ids:
        return 0
    c = conn.cursor()
    placeholders = ",".join("?" for _ in lead_ids)
    for child in ("lead_signals", "lead_decision_makers", "lead_enrichment_runs", "feasibility_reports"):
        try:
            c.execute(f"DELETE FROM {child} WHERE lead_id IN ({placeholders})", tuple(lead_ids))
        except Exception:
            conn.rollback()
    c.execute(f"DELETE FROM leads WHERE id IN ({placeholders})", tuple(lead_ids))
    return len(lead_ids)


def run_surgical_cleanup(dry_run: bool = True, db_path: Optional[str] = None) -> Dict[str, Any]:
    conn = get_db_connection(db_path or DB_PATH)
    c = conn.cursor()

    # =========================================================================
    # 1. ESPANHA (ES)
    # =========================================================================
    c.execute(
        """
        SELECT l.id, l.company_name, l.website, l.sector, l.signal_origin, l.nif,
               l.substrate_material, l.technical_challenge,
               EXISTS (
                   SELECT 1 FROM lead_signals ls
                   WHERE ls.lead_id = l.id
                     AND ls.signal_type IN (
                         'Financiamento BDNS / PERTE', 'Relatório ESG / Sustentabilidade',
                         'Vaga Ativa', 'PYME Innovadora (Ministerio Ciencia)', 'Patente OEPM/EPO'
                     )
               ) AS has_tech_signal
        FROM leads l
        WHERE UPPER(TRIM(COALESCE(l.country, 'PT'))) = 'ES'
        ORDER BY l.id ASC
        """
    )
    es_rows = [dict(r) for r in c.fetchall()]

    es_to_delete: List[Tuple[int, str, str, str]] = []
    es_web_fixes: List[Tuple[int, str, str, str]] = []
    es_reasons: Dict[str, int] = {}

    for r in es_rows:
        lid = int(r["id"])
        cname = str(r.get("company_name") or "").strip()
        web = str(r.get("website") or "").strip()
        sector = str(r.get("sector") or "").strip()
        orig = str(r.get("signal_origin") or "").strip()
        has_tech_sig = bool(r.get("has_tech_signal"))
        norm_name = _strip_accents(cname).lower().strip()
        dom = _extract_domain(web) or ""

        # A. Lista explícita de não-fabricantes e nomes não-empresariais
        matched_explicit = next(
            (m for m in EXPLICIT_ES_REMOVE_NAMES if norm_name == m or (len(m) >= 5 and m in norm_name)),
            None,
        )
        if matched_explicit:
            es_to_delete.append((lid, cname, web, f"explicito_nao_fabricante:{matched_explicit}"))
            es_reasons["explicito_nao_fabricante"] = es_reasons.get("explicito_nao_fabricante", 0) + 1
            continue

        # B. Padrões gerais de serviços / consultoria / advocacia / logística / eventos / rádio
        matched_svc = next((p for p in ES_NON_MANUFACTURER_SERVICE_PATTERNS if p in norm_name), None)
        if matched_svc:
            es_to_delete.append((lid, cname, web, f"servico_nao_fabricante:{matched_svc}"))
            es_reasons["servico_nao_fabricante"] = es_reasons.get("servico_nao_fabricante", 0) + 1
            continue

        # C. Websites inválidos de media/BOE associados a empresas reais -> corrigir ou remover
        if any(bad in dom for bad in ES_INVALID_MEDIA_OR_GOV_DOMAINS):
            new_web = ES_KNOWN_WEBSITE_CORRECTIONS.get(norm_name, "")
            if not new_web:
                if not dry_run:
                    new_web = _resolve_clean_es_website(cname)
                else:
                    new_web = "(dry-run lookup)"
            if new_web:
                es_web_fixes.append((lid, cname, web, new_web))
                continue
            es_to_delete.append((lid, cname, web, f"website_invalido_sem_alternativa:{dom}"))
            es_reasons["website_invalido"] = es_reasons.get("website_invalido", 0) + 1
            continue

        # D. Filtro Agroindústria ES: remover pequenos produtores primários / artesanais sem sinal técnico
        if sector == "Agroindústria & Subprodutos":
            padded = f" {norm_name} "
            is_small_primary = any(p in padded for p in SMALL_PRIMARY_AGRO_PATTERNS)
            has_ind_marker = any(m in padded for m in INDUSTRIAL_AGRO_KEEP_MARKERS)
            if is_small_primary and not has_tech_sig and not has_ind_marker:
                es_to_delete.append((lid, cname, web, "agro_primario_artesanal_sem_id"))
                es_reasons["agro_primario_artesanal_sem_id"] = es_reasons.get("agro_primario_artesanal_sem_id", 0) + 1
                continue

    # =========================================================================
    # 2. PORTUGAL (PT)
    # =========================================================================
    pt_actions: Dict[str, Any] = {
        "deleted_ids": [],
        "renamed_leads": [],
        "fitesa_email_cleaned": False,
    }

    c.execute("SELECT id, company_name, website, contact_email FROM leads WHERE id IN (719, 305, 324, 271, 273, 245)")
    pt_targets = {int(r["id"]): dict(r) for r in c.fetchall()}

    if 719 in pt_targets:
        pt_actions["deleted_ids"].append({"id": 719, "company_name": pt_targets[719]["company_name"]})

    for pid, (new_name, new_web) in PT_NAME_FIXES.items():
        if pid in pt_targets:
            pt_actions["renamed_leads"].append({
                "id": pid,
                "old_name": pt_targets[pid]["company_name"],
                "new_name": new_name,
                "new_website": new_web or pt_targets[pid]["website"],
            })

    if 245 in pt_targets:
        old_em = str(pt_targets[245].get("contact_email") or "")
        if "bewerbung@fitesa.com" in old_em.lower():
            pt_actions["fitesa_email_cleaned"] = True
        else:
            c.execute("SELECT COUNT(*) FROM lead_decision_makers WHERE lead_id = 245 AND LOWER(email) LIKE '%bewerbung@fitesa.com%'")
            if int(c.fetchone()[0]) > 0:
                pt_actions["fitesa_email_cleaned"] = True

    if not dry_run:
        # Aplicar ES deletions
        _delete_lead_ids(conn, [x[0] for x in es_to_delete])

        # Aplicar ES website fixes
        for lid, _cname, _old_w, new_w in es_web_fixes:
            if new_w.startswith("http"):
                c.execute("UPDATE leads SET website = ? WHERE id = ?", (new_w, lid))

        # Aplicar PT delete ID 719
        if 719 in pt_targets:
            _delete_lead_ids(conn, [719])

        # Aplicar PT renames
        for pid, (new_name, new_web) in PT_NAME_FIXES.items():
            if pid in pt_targets:
                if new_web:
                    c.execute("UPDATE leads SET company_name = ?, website = ? WHERE id = ?", (new_name, new_web, pid))
                else:
                    c.execute("UPDATE leads SET company_name = ? WHERE id = ?", (new_name, pid))

        # Limpar bewerbung@fitesa.com (ID 245)
        c.execute(
            "DELETE FROM lead_decision_makers WHERE lead_id = 245 AND LOWER(COALESCE(email, '')) LIKE '%bewerbung@fitesa.com%'"
        )
        c.execute(
            """
            UPDATE leads
            SET contact_email = ''
            WHERE id = 245 AND LOWER(COALESCE(contact_email, '')) LIKE '%bewerbung@fitesa.com%'
            """
        )
        # Se houver outro DM válido para ID 245, promover
        c.execute(
            """
            SELECT full_name, role, email, linkedin_url
            FROM lead_decision_makers
            WHERE lead_id = 245 AND LOWER(COALESCE(email, '')) NOT LIKE '%bewerbung%'
            ORDER BY is_primary DESC, fit_score DESC LIMIT 1
            """
        )
        alt = c.fetchone()
        if alt:
            c.execute(
                "UPDATE leads SET contact_name = ?, contact_role = ?, contact_email = ?, contact_linkedin = ? WHERE id = 245",
                (alt[0], alt[1], alt[2] or "", alt[3] or ""),
            )

        conn.commit()

    c.execute("SELECT UPPER(TRIM(COALESCE(country, 'PT'))), COUNT(*) FROM leads GROUP BY UPPER(TRIM(COALESCE(country, 'PT')))")
    counts = {str(r[0]): int(r[1]) for r in c.fetchall()}
    conn.close()

    return {
        "dry_run": dry_run,
        "es_removed_count": len(es_to_delete),
        "es_reasons": dict(sorted(es_reasons.items(), key=lambda kv: -kv[1])),
        "es_web_fixes": [
            {"id": lid, "company_name": nm, "old_web": ow, "new_web": nw}
            for lid, nm, ow, nw in es_web_fixes
        ],
        "es_removed_sample": [
            {"id": lid, "company_name": nm, "website": wb, "reason": rs}
            for lid, nm, wb, rs in es_to_delete[:40]
        ],
        "pt_actions": pt_actions,
        "counts_after": counts,
    }


if __name__ == "__main__":
    dry = "--apply" not in sys.argv
    out = run_surgical_cleanup(dry_run=dry)
    print(json.dumps(out, ensure_ascii=False, indent=2))
