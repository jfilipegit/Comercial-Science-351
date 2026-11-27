"""
Limpeza e deduplicação em lote no PostgreSQL ativo (Agente 2 - db-cleanup):
- Eliminar lead 371 (Europneumaq — robótica e pneumática) e todas as referências filhas.
- Fundir Delta Cafés: 362 -> 320.
- Fundir Micronipol: 415 -> 239.
- Consolidar Corticeira Amorim: 688 -> 357.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List

from backend.db_core import db_session, get_database_runtime_status


def _table_counts(cur) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for tbl in (
        "leads",
        "lead_signals",
        "lead_decision_makers",
        "feasibility_reports",
        "lead_enrichment_runs",
    ):
        cur.execute(f"SELECT COUNT(*) FROM {tbl}")
        counts[tbl] = int(cur.fetchone()[0])
    return counts


def _append_note(existing_notes: str, addition: str) -> str:
    base = (existing_notes or "").strip()
    add = (addition or "").strip()
    if not add:
        return base
    if add in base:
        return base
    return f"{base} | {add}" if base else add


def _merge_lead(
    cur,
    source_id: int,
    target_id: int,
    note_addition: str,
    promote_source_contact_if_placeholder: bool = False,
) -> Dict[str, Any]:
    cur.execute("SELECT * FROM leads WHERE id = %s", (source_id,))
    src = cur.fetchone()
    cur.execute("SELECT * FROM leads WHERE id = %s", (target_id,))
    tgt = cur.fetchone()

    if not src:
        return {"source_id": source_id, "target_id": target_id, "status": "source_not_found"}
    if not tgt:
        return {"source_id": source_id, "target_id": target_id, "status": "target_not_found"}

    src_d = dict(src)
    tgt_d = dict(tgt)

    # 1. Transferir sinais sem duplicar (UNIQUE (lead_id, source_url, title))
    cur.execute(
        """
        SELECT signal_type, source_name, title, excerpt, source_url, detected_at
        FROM lead_signals
        WHERE lead_id = %s
        ORDER BY id
        """,
        (source_id,),
    )
    src_signals = cur.fetchall()
    signals_transferred = 0
    for sig in src_signals:
        cur.execute(
            """
            INSERT INTO lead_signals (lead_id, signal_type, source_name, title, excerpt, source_url, detected_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (lead_id, source_url, title) DO NOTHING
            """,
            (
                target_id,
                sig["signal_type"],
                sig["source_name"],
                sig["title"],
                sig["excerpt"],
                sig["source_url"],
                sig["detected_at"],
            ),
        )
        signals_transferred += cur.rowcount or 0

    # 2. Transferir decisores sem duplicar (UNIQUE (lead_id, full_name))
    cur.execute(
        "SELECT COUNT(*) FROM lead_decision_makers WHERE lead_id = %s AND is_primary = 1",
        (target_id,),
    )
    target_has_primary = int(cur.fetchone()[0]) > 0

    cur.execute(
        """
        SELECT full_name, role, department, fit_score, email, email_status,
               phone, linkedin_url, source_name, source_url, evidence_snippet,
               is_primary, created_at
        FROM lead_decision_makers
        WHERE lead_id = %s
        ORDER BY is_primary DESC, fit_score DESC, id
        """,
        (source_id,),
    )
    src_dms = cur.fetchall()
    dms_transferred = 0
    for dm in src_dms:
        is_primary = 0 if target_has_primary else int(dm["is_primary"] or 0)
        if is_primary == 1:
            target_has_primary = True
        cur.execute(
            """
            INSERT INTO lead_decision_makers (
                lead_id, full_name, role, department, fit_score, email, email_status,
                phone, linkedin_url, source_name, source_url, evidence_snippet,
                is_primary, created_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (lead_id, full_name) DO NOTHING
            """,
            (
                target_id,
                dm["full_name"],
                dm["role"],
                dm["department"],
                dm["fit_score"],
                dm["email"],
                dm["email_status"],
                dm["phone"],
                dm["linkedin_url"],
                dm["source_name"],
                dm["source_url"],
                dm["evidence_snippet"],
                is_primary,
                dm["created_at"],
            ),
        )
        dms_transferred += cur.rowcount or 0

    # 3. Enriquecer notes, lead_score e contacto principal no registo destino
    new_score = max(int(tgt_d.get("lead_score") or 0), int(src_d.get("lead_score") or 0))
    new_notes = _append_note(tgt_d.get("notes") or "", note_addition)

    contact_name = tgt_d.get("contact_name") or ""
    contact_role = tgt_d.get("contact_role") or ""
    contact_email = tgt_d.get("contact_email") or ""
    contact_phone = tgt_d.get("contact_phone") or ""
    contact_linkedin = tgt_d.get("contact_linkedin") or ""

    if promote_source_contact_if_placeholder and (
        not contact_name or "por enriquecer" in contact_name.lower()
    ):
        if src_d.get("contact_name") and "por enriquecer" not in src_d["contact_name"].lower():
            contact_name = src_d.get("contact_name") or contact_name
            contact_role = src_d.get("contact_role") or contact_role
            contact_email = src_d.get("contact_email") or contact_email
            contact_phone = src_d.get("contact_phone") or contact_phone
            contact_linkedin = src_d.get("contact_linkedin") or contact_linkedin

    cur.execute(
        """
        UPDATE leads
        SET lead_score = %s,
            notes = %s,
            contact_name = %s,
            contact_role = %s,
            contact_email = %s,
            contact_phone = %s,
            contact_linkedin = %s,
            updated_at = CURRENT_TIMESTAMP::text
        WHERE id = %s
        """,
        (
            new_score,
            new_notes,
            contact_name,
            contact_role,
            contact_email,
            contact_phone,
            contact_linkedin,
            target_id,
        ),
    )

    # 4. Remover registos filhos do duplicado e eliminar o duplicado
    cur.execute("DELETE FROM feasibility_reports WHERE lead_id = %s", (source_id,))
    fr_deleted = cur.rowcount or 0
    cur.execute("DELETE FROM lead_enrichment_runs WHERE lead_id = %s", (source_id,))
    er_deleted = cur.rowcount or 0
    cur.execute("DELETE FROM lead_signals WHERE lead_id = %s", (source_id,))
    sig_deleted = cur.rowcount or 0
    cur.execute("DELETE FROM lead_decision_makers WHERE lead_id = %s", (source_id,))
    dm_deleted = cur.rowcount or 0
    cur.execute("DELETE FROM leads WHERE id = %s", (source_id,))
    lead_deleted = cur.rowcount or 0

    return {
        "source_id": source_id,
        "target_id": target_id,
        "status": "merged_and_deleted",
        "signals_transferred": signals_transferred,
        "dms_transferred": dms_transferred,
        "new_target_score": new_score,
        "deleted_child_rows": {
            "feasibility_reports": fr_deleted,
            "lead_enrichment_runs": er_deleted,
            "lead_signals": sig_deleted,
            "lead_decision_makers": dm_deleted,
            "leads": lead_deleted,
        },
    }


def _delete_lead_completely(cur, lead_id: int) -> Dict[str, Any]:
    cur.execute("SELECT id, company_name FROM leads WHERE id = %s", (lead_id,))
    row = cur.fetchone()
    if not row:
        return {"lead_id": lead_id, "status": "not_found"}

    cur.execute("DELETE FROM feasibility_reports WHERE lead_id = %s", (lead_id,))
    fr_deleted = cur.rowcount or 0
    cur.execute("DELETE FROM lead_enrichment_runs WHERE lead_id = %s", (lead_id,))
    er_deleted = cur.rowcount or 0
    cur.execute("DELETE FROM lead_signals WHERE lead_id = %s", (lead_id,))
    sig_deleted = cur.rowcount or 0
    cur.execute("DELETE FROM lead_decision_makers WHERE lead_id = %s", (lead_id,))
    dm_deleted = cur.rowcount or 0
    cur.execute("DELETE FROM leads WHERE id = %s", (lead_id,))
    lead_deleted = cur.rowcount or 0

    return {
        "lead_id": lead_id,
        "company_name": row["company_name"],
        "status": "deleted",
        "deleted_child_rows": {
            "feasibility_reports": fr_deleted,
            "lead_enrichment_runs": er_deleted,
            "lead_signals": sig_deleted,
            "lead_decision_makers": dm_deleted,
            "leads": lead_deleted,
        },
    }


def run_cleanup() -> Dict[str, Any]:
    runtime = get_database_runtime_status()
    if runtime.get("active_engine") != "postgresql":
        raise RuntimeError(f"PostgreSQL não está ativo: {runtime}")

    actions: List[Dict[str, Any]] = []
    with db_session(commit=True) as conn:
        cur = conn.cursor()
        before_counts = _table_counts(cur)

        # 1. Eliminar 371 (Europneumaq — robótica e pneumática)
        actions.append(_delete_lead_completely(cur, 371))

        # 2. Fundir Delta Cafés: 362 -> 320
        actions.append(
            _merge_lead(
                cur,
                source_id=362,
                target_id=320,
                note_addition="[Merge ID 362] Delta Cafés (deltacafes.pt) • Pacto Português para os Plásticos.",
                promote_source_contact_if_placeholder=False,
            )
        )

        # 3. Fundir Micronipol: 415 -> 239
        actions.append(
            _merge_lead(
                cur,
                source_id=415,
                target_id=239,
                note_addition=(
                    "[Merge ID 415] Micronipol, SA (micronipol.pt) • ~20 mil ton/ano plástico reciclado "
                    "• Pacto Português para os Plásticos & APIP."
                ),
                promote_source_contact_if_placeholder=True,
            )
        )

        # 4. Consolidar Corticeira Amorim: 688 -> 357
        actions.append(
            _merge_lead(
                cur,
                source_id=688,
                target_id=357,
                note_addition=(
                    "[Merge ID 688] Amorimcorksolutions (amorimcorksolutions.com) • "
                    "Compósitos sustentáveis de cortiça • Smart Waste Portugal."
                ),
                promote_source_contact_if_placeholder=False,
            )
        )

        after_counts = _table_counts(cur)

    return {
        "engine": runtime.get("active_engine"),
        "before_counts": before_counts,
        "after_counts": after_counts,
        "actions": actions,
    }


if __name__ == "__main__":
    result = run_cleanup()
    print(json.dumps(result, indent=2, ensure_ascii=False))
