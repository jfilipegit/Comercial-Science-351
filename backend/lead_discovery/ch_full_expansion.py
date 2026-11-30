"""
Orquestrador Resumível de Expansão Industrial Completa da Suíça (`country='CH'`).

Fases:
  1) `--phase harvest`: Varredura completa paginada (zero teto piloto) em todos os conectores CH + Art. 964a CO ESG.
  2) `--phase dm`: Enriquecimento Waterfall de decisores nas leads CH sem run de enriquecimento + re-calibração da dor.
  3) `--phase rag`: Execução do motor RAG Global (20 bases científicas) nas leads CH sem relatório `feasibility_reports`.
  4) `--phase cluster`: Re-clustering agnóstico ao país (`PT + ES + CH`) + sumário completo por fonte e por setor.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
import os
import sys
import time
from typing import Any, Dict, List

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from db_core import DB_PATH, get_db_connection
from lead_discovery import ch_discovery, enrichment
from scientific_engine import synthesizer
import solution_clustering


def _assert_pg() -> None:
    conn = get_db_connection()
    is_pg = "pgconnectionwrapper" in type(conn).__name__.lower() or "psycopg" in str(type(conn)).lower()
    conn.close()
    if not is_pg:
        raise RuntimeError("PostgreSQL não está ativo (fallback SQLite detetado).")


def run_phase_harvest() -> Dict[str, Any]:
    _assert_pg()
    t0 = time.time()
    res = ch_discovery.run_switzerland_discovery(
        db_path=None,
        max_leads_per_source=None,
        run_zefix_validation=True,
        dry_run=False,
        use_serper=False,
        use_google_cse=False,
        live_network=True,
        include_zefix_directory=True,
        include_art964a_esg=True,
    )

    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM leads WHERE country = 'CH'")
    total_ch = int(c.fetchone()[0])

    c.execute("SELECT signal_origin, COUNT(*) AS cnt FROM leads WHERE country = 'CH' GROUP BY signal_origin ORDER BY cnt DESC")
    by_origin = [dict(r) for r in c.fetchall()]

    c.execute("SELECT sector, COUNT(*) AS cnt FROM leads WHERE country = 'CH' GROUP BY sector ORDER BY cnt DESC")
    by_sector = [dict(r) for r in c.fetchall()]

    c.execute("SELECT tipo_dor_lead, COUNT(*) AS cnt, MIN(lead_score) AS min_sc, MAX(lead_score) AS max_sc FROM leads WHERE country = 'CH' GROUP BY tipo_dor_lead ORDER BY cnt DESC")
    by_pain = [dict(r) for r in c.fetchall()]

    c.execute("SELECT id, company_name, website, nif, sector, signal_origin FROM leads WHERE country = 'CH' ORDER BY id DESC LIMIT 40")
    recent_sample = [dict(r) for r in c.fetchall()]
    conn.close()

    return {
        "phase": "harvest",
        "elapsed_sec": round(time.time() - t0, 2),
        "discovery_result": res,
        "total_ch_leads_in_db": total_ch,
        "ch_by_origin": by_origin,
        "ch_by_sector": by_sector,
        "ch_by_pain_maturity": by_pain,
        "recent_sample_40": recent_sample,
    }


def run_phase_dm(max_workers: int = 8) -> Dict[str, Any]:
    _assert_pg()
    t0 = time.time()
    enrichment.init_enrichment_tables(DB_PATH)
    conn = get_db_connection()
    c = conn.cursor()
    c.execute(
        """
        SELECT l.id, l.company_name
        FROM leads l
        WHERE l.country = 'CH'
          AND NOT EXISTS (SELECT 1 FROM lead_enrichment_runs r WHERE r.lead_id = l.id)
        ORDER BY l.id ASC
        """
    )
    targets = [(int(r[0]), str(r[1])) for r in c.fetchall()]
    conn.close()

    ok_cnt = 0
    dm_found_cnt = 0
    err_cnt = 0

    def _work(lid: int) -> Dict[str, Any]:
        return enrichment.enrich_lead_decision_makers(lead_id=lid, db_path=DB_PATH, overwrite_existing=False)

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = {pool.submit(_work, lid): (lid, cname) for lid, cname in targets}
        for idx, fut in enumerate(as_completed(futs), start=1):
            lid, cname = futs[fut]
            try:
                out = fut.result()
                ok_cnt += 1
                if int(out.get("decision_makers_count") or 0) > 0:
                    dm_found_cnt += 1
            except Exception as exc:
                err_cnt += 1
                print(f"[CH DM Err] lead={lid} ({cname}): {str(exc)[:120]}", flush=True)
            if idx % 30 == 0 or idx == len(targets):
                print(f"[CH Phase DM] {idx}/{len(targets)} concluídas ({time.time() - t0:.1f}s)", flush=True)

    # Re-calibrar sempre tipo_dor_lead e lead_score nas leads CH após enriquecimento Waterfall
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT id FROM leads WHERE country = 'CH'")
    all_ch_ids = [int(r[0]) for r in c.fetchall()]
    now_iso = datetime.now(timezone.utc).isoformat()
    for lid in all_ch_ids:
        ch_discovery._recalculate_lead_pain_maturity_in_db(conn, lid, now_iso)
    conn.commit()

    c.execute(
        """
        SELECT COUNT(DISTINCT l.id)
        FROM leads l
        JOIN lead_decision_makers dm ON dm.lead_id = l.id
        WHERE l.country = 'CH' AND dm.fit_score >= 40
        """
    )
    total_with_valid_dm = int(c.fetchone()[0])
    conn.close()

    return {
        "phase": "dm",
        "elapsed_sec": round(time.time() - t0, 2),
        "processed_new_dm_leads": len(targets),
        "ok_count": ok_cnt,
        "dm_found_in_batch": dm_found_cnt,
        "errors_count": err_cnt,
        "total_ch_with_valid_dm": total_with_valid_dm,
    }


def run_phase_rag(max_workers: int = 6) -> Dict[str, Any]:
    _assert_pg()
    t0 = time.time()
    conn = get_db_connection()
    c = conn.cursor()
    c.execute(
        """
        SELECT l.id, l.company_name, l.cae, l.sector, l.primary_directive,
               l.substrate_material, l.technical_challenge, l.target_trl, l.regulatory_trigger
        FROM leads l
        WHERE l.country = 'CH'
          AND NOT EXISTS (SELECT 1 FROM feasibility_reports fr WHERE fr.lead_id = l.id)
        ORDER BY l.id ASC
        """
    )
    targets = [dict(r) for r in c.fetchall()]

    sig_map: Dict[int, List[Dict[str, Any]]] = {int(t["id"]): [] for t in targets}
    if targets:
        ph = ",".join(["?"] * len(targets))
        c.execute(
            f"SELECT lead_id, signal_type, source_name, title, excerpt, source_url FROM lead_signals WHERE lead_id IN ({ph})",
            tuple(int(t["id"]) for t in targets),
        )
        for row in c.fetchall():
            sig_map.setdefault(int(row["lead_id"]), []).append(
                {
                    "signal_type": row["signal_type"],
                    "source_name": row["source_name"],
                    "title": row["title"],
                    "excerpt": row["excerpt"],
                    "source_url": row["source_url"],
                }
            )
    conn.close()

    viable_cnt = 0
    nosol_cnt = 0
    err_cnt = 0

    def _run_one(ld: Dict[str, Any]) -> str:
        lid = int(ld["id"])
        rep = synthesizer.analyze_feasibility(
            substrate=ld["substrate_material"] or "Polímero / Substrato industrial",
            challenge=ld["technical_challenge"] or "Transição regulamentar e substituição sustentável",
            directive=ld["primary_directive"] or "PPWR",
            company_name=ld["company_name"] or "Swiss Industrial AG",
            target_trl=ld["target_trl"] or "TRL 4-6",
            regulatory_trigger=ld["regulatory_trigger"] or "",
            lead_id=lid,
            cae=ld["cae"] or "",
            sector=ld["sector"] or "",
            lead_signals=sig_map.get(lid, []),
        )
        return str(rep.get("feasibility_status") or "")

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = {pool.submit(_run_one, ld): ld for ld in targets}
        for idx, fut in enumerate(as_completed(futs), start=1):
            ld = futs[fut]
            try:
                st = fut.result()
                if st.startswith("VIABLE_CANDIDATES"):
                    viable_cnt += 1
                else:
                    nosol_cnt += 1
            except Exception as exc:
                err_cnt += 1
                print(f"[CH RAG Err] lead={ld['id']} ({ld['company_name']}): {str(exc)[:120]}", flush=True)
            if idx % 25 == 0 or idx == len(targets):
                print(f"[CH Phase RAG] {idx}/{len(targets)} concluídas ({time.time() - t0:.1f}s)", flush=True)

    conn = get_db_connection()
    c = conn.cursor()
    c.execute(
        """
        WITH latest_fr AS (
            SELECT DISTINCT ON (lead_id) lead_id, feasibility_status
            FROM feasibility_reports
            ORDER BY lead_id, id DESC
        )
        SELECT COALESCE(fr.feasibility_status, 'NONE') AS status, COUNT(*) AS cnt
        FROM leads l
        LEFT JOIN latest_fr fr ON fr.lead_id = l.id
        WHERE l.country = 'CH'
        GROUP BY COALESCE(fr.feasibility_status, 'NONE')
        """
    )
    ch_rag_breakdown = [dict(r) for r in c.fetchall()]
    conn.close()

    return {
        "phase": "rag",
        "elapsed_sec": round(time.time() - t0, 2),
        "processed_new_rag_leads": len(targets),
        "viable_in_batch": viable_cnt,
        "no_solution_in_batch": nosol_cnt,
        "errors_count": err_cnt,
        "ch_rag_breakdown_total": ch_rag_breakdown,
    }


def run_phase_cluster() -> Dict[str, Any]:
    _assert_pg()
    t0 = time.time()
    rebuild = solution_clustering.rebuild_solution_clusters(similarity_threshold=80.0)

    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT country, COUNT(*) AS cnt FROM leads GROUP BY country ORDER BY cnt DESC")
    leads_by_country = [dict(r) for r in c.fetchall()]

    c.execute("SELECT signal_origin, COUNT(*) AS cnt FROM leads WHERE country = 'CH' GROUP BY signal_origin ORDER BY cnt DESC")
    ch_by_origin = [dict(r) for r in c.fetchall()]

    c.execute("SELECT sector, COUNT(*) AS cnt FROM leads WHERE country = 'CH' GROUP BY sector ORDER BY cnt DESC")
    ch_by_sector = [dict(r) for r in c.fetchall()]

    c.execute("SELECT tipo_dor_lead, COUNT(*) AS cnt, MIN(lead_score) AS min_sc, MAX(lead_score) AS max_sc FROM leads WHERE country = 'CH' GROUP BY tipo_dor_lead ORDER BY cnt DESC")
    ch_by_pain = [dict(r) for r in c.fetchall()]

    c.execute(
        """
        SELECT sc.cluster_code, sc.cluster_name, sc.member_count,
               SUM(CASE WHEN l.country = 'PT' THEN 1 ELSE 0 END) AS pt_cnt,
               SUM(CASE WHEN l.country = 'ES' THEN 1 ELSE 0 END) AS es_cnt,
               SUM(CASE WHEN l.country = 'CH' THEN 1 ELSE 0 END) AS ch_cnt
        FROM solution_clusters sc
        JOIN solution_cluster_members scm ON scm.cluster_id = sc.id
        JOIN leads l ON l.id = scm.lead_id
        GROUP BY sc.id, sc.cluster_code, sc.cluster_name, sc.member_count
        ORDER BY sc.member_count DESC
        """
    )
    clusters = [dict(r) for r in c.fetchall()]
    conn.close()

    tri = [r for r in clusters if int(r["pt_cnt"]) > 0 and int(r["es_cnt"]) > 0 and int(r["ch_cnt"]) > 0]
    multi = [r for r in clusters if sum(1 for k in ("pt_cnt", "es_cnt", "ch_cnt") if int(r[k]) > 0) >= 2]

    return {
        "phase": "cluster",
        "elapsed_sec": round(time.time() - t0, 2),
        "rebuild_result": rebuild,
        "leads_by_country": leads_by_country,
        "ch_by_origin": ch_by_origin,
        "ch_by_sector": ch_by_sector,
        "ch_by_pain_maturity": ch_by_pain,
        "total_clusters": len(clusters),
        "multi_country_clusters": len(multi),
        "tri_country_pt_es_ch_count": len(tri),
        "tri_country_pt_es_ch_clusters": tri,
        "top_10_clusters": clusters[:10],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Expansão Industrial Completa Suíça (CH)")
    parser.add_argument("--phase", choices=["harvest", "dm", "rag", "cluster", "all"], default="all")
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()

    out: Dict[str, Any] = {}
    if args.phase in ("harvest", "all"):
        out["harvest"] = run_phase_harvest()
    if args.phase in ("dm", "all"):
        out["dm"] = run_phase_dm(max_workers=max(4, args.workers))
    if args.phase in ("rag", "all"):
        out["rag"] = run_phase_rag(max_workers=args.workers)
    if args.phase in ("cluster", "all"):
        out["cluster"] = run_phase_cluster()

    print("=== CH_FULL_EXPANSION_SUMMARY_JSON ===")
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
