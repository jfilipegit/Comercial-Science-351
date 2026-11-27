"""
Enriquecimento paralelo de NIF/CIF, Cidade/Província e Decisores Técnicos (PT + ES)
a partir dos websites oficiais corporativos + validação estrita de domínio de email.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
import re
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

import requests
from bs4 import BeautifulSoup

from db_core import get_db_connection
from scientific_engine.config import DB_PATH
from .enrichment import _extract_domain, _strip_accents

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "es-ES,es;q=0.9,pt-PT;q=0.8,en;q=0.7",
}

# Tabela oficial INE: 2 primeiros dígitos do CP espanhol -> Província
ES_PROVINCE_BY_CP2: Dict[str, str] = {
    "01": "Álava", "02": "Albacete", "03": "Alicante", "04": "Almería", "05": "Ávila",
    "06": "Badajoz", "07": "Illes Balears", "08": "Barcelona", "09": "Burgos", "10": "Cáceres",
    "11": "Cádiz", "12": "Castellón", "13": "Ciudad Real", "14": "Córdoba", "15": "A Coruña",
    "16": "Cuenca", "17": "Girona", "18": "Granada", "19": "Guadalajara", "20": "Gipuzkoa",
    "21": "Huelva", "22": "Huesca", "23": "Jaén", "24": "León", "25": "Lleida",
    "26": "La Rioja", "27": "Lugo", "28": "Madrid", "29": "Málaga", "30": "Murcia",
    "31": "Navarra", "32": "Ourense", "33": "Asturias", "34": "Palencia", "35": "Las Palmas",
    "36": "Pontevedra", "37": "Salamanca", "38": "Santa Cruz de Tenerife", "39": "Cantabria",
    "40": "Segovia", "41": "Sevilla", "42": "Soria", "43": "Tarragona", "44": "Teruel",
    "45": "Toledo", "46": "Valencia", "47": "Valladolid", "48": "Bizkaia", "49": "Zamora",
    "50": "Zaragoza", "51": "Ceuta", "52": "Melilla",
}

PT_CITY_BY_CP2: Dict[str, str] = {
    "10": "Lisboa", "11": "Lisboa", "12": "Lisboa", "13": "Lisboa", "14": "Lisboa",
    "15": "Lisboa", "16": "Lisboa", "17": "Lisboa", "18": "Lisboa", "19": "Lisboa",
    "24": "Leiria", "25": "Caldas da Rainha / Oeste", "26": "Loures / Sintra", "27": "Cascais / Oeiras",
    "28": "Almada / Setúbal", "29": "Setúbal", "30": "Coimbra", "35": "Viseu",
    "37": "Oliveira de Azeméis / Aveiro", "38": "Aveiro", "40": "Porto", "41": "Porto",
    "42": "Porto", "43": "Porto", "44": "Matosinhos / Maia / Gaia", "45": "Santa Maria da Feira / Paredes",
    "46": "Amarante / Felgueiras", "47": "Braga / Barcelos / Famalicão", "48": "Guimarães",
    "49": "Viana do Castelo", "50": "Vila Real", "60": "Castelo Branco", "70": "Évora", "80": "Faro",
}

PT_NIF_RE = re.compile(r"(?:NIF|NIPC|Contribuinte|VAT|PT)\s*[:º°\.\-]?\s*(?:PT)?\s*([5]\d{8})\b", re.IGNORECASE)
ES_CIF_RE = re.compile(r"(?:CIF|NIF|N\.I\.F\.|C\.I\.F\.|VAT|ES)\s*[:º°\.\-]?\s*(?:ES)?\s*([ABFG])[-\s]?(\d{7}[0-9A-J])\b", re.IGNORECASE)
ES_CIF_LOOSE_RE = re.compile(r"\b([AB])[-]?(0[1-9]|[1-4]\d|5[0-2]|7\d|8\d|9\d)\d{6}\b")
ES_CP_RE = re.compile(r"\b((?:0[1-9]|[1-4]\d|5[0-2])\d{3})\b")
PT_CP_RE = re.compile(r"\b(\d{4})-\d{3}\b")
EMAIL_RE = re.compile(r"\b([a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,})\b")

GENERIC_EMAIL_PREFIXES = (
    "info@", "geral@", "general@", "contacto@", "contact@", "comercial@", "ventas@",
    "sales@", "admin@", "administracion@", "recepcion@", "hola@", "hello@", "mail@",
    "office@", "support@", "soporte@", "atencion@", "pedidos@", "compras@", "clientes@",
    "rrhh@", "rh@", "empleo@", "jobs@", "careers@", "bewerbung@", "recrutamento@",
    "privacidad@", "privacy@", "rgpd@", "gdpr@", "dpo@", "legal@", "lopd@", "press@",
    "prensa@", "marketing@", "comunicacion@", "noreply@", "no-reply@", "webmaster@",
)

BAD_CITY_VALUES = {"", "espanha", "españa", "spain", "portugal", "n/a", "desconhecida"}


def _valid_pt_nif(nif: str) -> bool:
    if not re.fullmatch(r"5\d{8}", nif):
        return False
    total = sum(int(nif[i]) * (9 - i) for i in range(8))
    rem = total % 11
    check = 0 if rem < 2 else 11 - rem
    return check == int(nif[8])


def _extract_info_from_html(text: str, country: str, domain: str) -> Tuple[str, str, List[str]]:
    nif = ""
    city = ""
    emails: List[str] = []

    if country == "PT":
        for m in PT_NIF_RE.finditer(text):
            cand = m.group(1)
            if _valid_pt_nif(cand):
                nif = cand
                break
        m_cp = PT_CP_RE.search(text)
        if m_cp:
            cp2 = m_cp.group(1)[:2]
            if cp2 in PT_CITY_BY_CP2:
                city = PT_CITY_BY_CP2[cp2]
    else:
        m_cif = ES_CIF_RE.search(text)
        if m_cif:
            nif = f"{m_cif.group(1).upper()}{m_cif.group(2).upper()}"
        else:
            m_loose = ES_CIF_LOOSE_RE.search(text)
            if m_loose:
                nif = m_loose.group(0).replace("-", "").upper()
        for m_cp in ES_CP_RE.finditer(text):
            cp = m_cp.group(1)
            prov = ES_PROVINCE_BY_CP2.get(cp[:2])
            if prov:
                # Evitar falsos positivos de anos/números verificando contexto de morada/província
                ctx = text[max(0, m_cp.start() - 40):min(len(text), m_cp.end() + 50)].lower()
                if any(k in ctx for k in (prov.lower()[:5], "calle", "c/", "avda", "avenida", "pol.", "polígono", "poligono", "carrer", "españa", "spain", "c.p.", "cp ", "dirección", "direccion", "sede", "domicilio", "plaza")):
                    city = prov
                    break

    if domain:
        for em in EMAIL_RE.findall(text):
            low = em.lower()
            if low.endswith(f"@{domain}") or low.endswith(f".{domain}"):
                if low not in emails:
                    emails.append(low)

    return nif, city, emails


def _scrape_single_lead(lead: Dict[str, Any]) -> Dict[str, Any]:
    lid = int(lead["id"])
    country = str(lead.get("country") or "PT").upper()
    website = str(lead.get("website") or "").strip()
    dom = _extract_domain(website)
    need_nif = not bool(str(lead.get("nif") or "").strip())
    cur_city = str(lead.get("city") or "").strip()
    need_city = cur_city.lower() in BAD_CITY_VALUES
    need_dm_email = bool(lead.get("need_dm_email"))

    if not dom:
        return {"id": lid}

    base = f"https://{dom}"
    subpaths = (
        ["", "/aviso-legal", "/politica-de-privacidad", "/contacto"]
        if country == "ES"
        else ["", "/politica-de-privacidade", "/contactos", "/sobre"]
    )

    found_nif = ""
    found_city = ""
    found_emails: List[str] = []

    sess = requests.Session()
    sess.headers.update(HEADERS)
    for sp in subpaths:
        if (not need_nif or found_nif) and (not need_city or found_city) and (not need_dm_email or found_emails):
            break
        try:
            r = sess.get(base + sp, timeout=4.2, allow_redirects=True)
            if r.status_code != 200 or not r.text:
                continue
            soup = BeautifulSoup(r.text[:180000], "html.parser")
            txt = soup.get_text(" ", strip=True)
            n, ct, ems = _extract_info_from_html(txt, country, dom)
            if need_nif and not found_nif and n:
                found_nif = n
            if need_city and not found_city and ct:
                found_city = ct
            for e in ems:
                if e not in found_emails:
                    found_emails.append(e)
        except Exception:
            continue

    best_personal_email = next(
        (e for e in found_emails if not any(e.startswith(p) for p in GENERIC_EMAIL_PREFIXES)),
        "",
    )
    return {
        "id": lid,
        "nif": found_nif,
        "city": found_city,
        "personal_email": best_personal_email,
        "domain": dom,
    }


def run_completion_pass(db_path: Optional[str] = None) -> Dict[str, Any]:
    conn = get_db_connection(db_path or DB_PATH)
    c = conn.cursor()

    # 1. Garantir que emails guardados em leads.contact_email coincidem com o domínio oficial e não são caixas de recrutamento
    c.execute("SELECT id, website, contact_name, contact_email FROM leads")
    mismatched_cleaned = 0
    promoted_from_dm = 0
    for r in c.fetchall():
        lid = int(r[0])
        dom = _extract_domain(str(r[1] or ""))
        cname = str(r[2] or "")
        cem = str(r[3] or "").strip().lower()

        is_bad_email = False
        if cem:
            if any(cem.startswith(p) for p in ("bewerbung@", "rrhh@", "rh@", "empleo@", "jobs@", "careers@", "recrutamento@")):
                is_bad_email = True
            elif dom and "@" in cem:
                em_dom = cem.split("@")[-1]
                if em_dom != dom and not em_dom.endswith(f".{dom}"):
                    is_bad_email = True

        if is_bad_email:
            c.execute("UPDATE leads SET contact_email = '' WHERE id = ?", (lid,))
            mismatched_cleaned += 1
            cem = ""

        # Se faltar decisor ou email for genérico, tentar promover melhor DM da tabela lead_decision_makers com domínio coincidente
        is_generic = (not cem) or any(cem.startswith(p) for p in GENERIC_EMAIL_PREFIXES)
        if ("por enriquecer" in cname.lower() or is_generic) and dom:
            c.execute(
                """
                SELECT full_name, role, email, linkedin_url
                FROM lead_decision_makers
                WHERE lead_id = ?
                  AND fit_score >= 40
                ORDER BY is_primary DESC, fit_score DESC
                """,
                (lid,),
            )
            for dm in c.fetchall():
                dm_em = str(dm[2] or "").strip().lower()
                if dm_em and (dm_em.endswith(f"@{dom}") or dm_em.endswith(f".{dom}")):
                    if not any(dm_em.startswith(p) for p in GENERIC_EMAIL_PREFIXES):
                        c.execute(
                            "UPDATE leads SET contact_name = ?, contact_role = ?, contact_email = ?, contact_linkedin = COALESCE(NULLIF(?, ''), contact_linkedin) WHERE id = ?",
                            (dm[0], dm[1] or "Direção Técnica / I&D", dm_em, dm[3] or "", lid),
                        )
                        promoted_from_dm += 1
                        break
    conn.commit()

    # 2. Selecionar leads PT e ES que precisam de NIF/CIF, Cidade/Província ou Email Pessoal Corporativo
    c.execute(
        """
        SELECT id, country, website, nif, city, contact_name, contact_email
        FROM leads
        WHERE COALESCE(website, '') != ''
          AND (
              COALESCE(TRIM(nif), '') = ''
              OR LOWER(COALESCE(TRIM(city), '')) IN ('', 'espanha', 'españa', 'spain', 'portugal')
              OR LOWER(COALESCE(contact_name, '')) LIKE '%por enriquecer%'
              OR COALESCE(TRIM(contact_email), '') = ''
          )
        ORDER BY CASE WHEN UPPER(TRIM(COALESCE(country, 'PT'))) = 'PT' THEN 0 ELSE 1 END, lead_score DESC
        """
    )
    targets = []
    for r in c.fetchall():
        em = str(r[6] or "").strip().lower()
        need_em = (not em) or any(em.startswith(p) for p in GENERIC_EMAIL_PREFIXES)
        targets.append({
            "id": int(r[0]),
            "country": str(r[1] or "PT").upper(),
            "website": str(r[2] or ""),
            "nif": str(r[3] or ""),
            "city": str(r[4] or ""),
            "need_dm_email": need_em,
        })

    nif_updated_pt = 0
    nif_updated_es = 0
    city_updated_pt = 0
    city_updated_es = 0
    email_updated = 0

    with ThreadPoolExecutor(max_workers=24) as pool:
        futs = {pool.submit(_scrape_single_lead, t): t for t in targets}
        batch_ops = 0
        for fut in as_completed(futs):
            orig = futs[fut]
            try:
                res = fut.result()
            except Exception:
                continue
            lid = res["id"]
            sets = []
            vals: List[Any] = []
            if res.get("nif") and not orig["nif"]:
                sets.append("nif = ?")
                vals.append(res["nif"])
                if orig["country"] == "PT":
                    nif_updated_pt += 1
                else:
                    nif_updated_es += 1
            if res.get("city") and orig["city"].lower() in BAD_CITY_VALUES:
                sets.append("city = ?")
                vals.append(res["city"])
                if orig["country"] == "PT":
                    city_updated_pt += 1
                else:
                    city_updated_es += 1
            if res.get("personal_email") and orig["need_dm_email"]:
                sets.append("contact_email = ?")
                vals.append(res["personal_email"])
                email_updated += 1
            if sets:
                sets.append("updated_at = ?")
                vals.append(datetime.now(timezone.utc).isoformat())
                vals.append(lid)
                c.execute(f"UPDATE leads SET {', '.join(sets)} WHERE id = ?", tuple(vals))
                batch_ops += 1
                if batch_ops % 40 == 0:
                    conn.commit()
    conn.commit()
    conn.close()

    # 3. Acionar workers live no servidor backend (RAG pendentes + Waterfall decisores)
    for ep in ("/api/leads/analyze-pending", "/api/leads/enrich-pending"):
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:8000{ep}",
                data=b"{}",
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=5).read()
        except Exception:
            pass

    return {
        "targets_scanned": len(targets),
        "mismatched_or_hr_emails_cleaned": mismatched_cleaned,
        "promoted_domain_matched_dms": promoted_from_dm,
        "nif_extracted_pt": nif_updated_pt,
        "nif_extracted_es": nif_updated_es,
        "city_extracted_pt": city_updated_pt,
        "city_extracted_es": city_updated_es,
        "domain_matched_personal_emails_extracted": email_updated,
    }


if __name__ == "__main__":
    print(json.dumps(run_completion_pass(), ensure_ascii=False, indent=2))
