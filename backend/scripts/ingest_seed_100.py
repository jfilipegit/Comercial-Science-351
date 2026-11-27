r"""
Script CLI de ingestão e enriquecimento para as 100 empresas industriais PT validadas
(`Science351_Seed_100_Industrias_PT.csv`).

Exemplo de utilização:
  .\venv\Scripts\python.exe backend\scripts\ingest_seed_100.py --enrich-limit 100
  .\venv\Scripts\python.exe backend\scripts\ingest_seed_100.py --skip-enrich
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from lead_discovery.seed_importer import (  # noqa: E402
    DEFAULT_SEED_CSV,
    enrich_and_synthesize_seed_account,
    get_seed_enrichment_progress,
    ingest_seed_100_pt,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingestão & Enriquecimento das 100 Indústrias PT (Science 351)")
    parser.add_argument("--csv", default=DEFAULT_SEED_CSV, help="Caminho para o CSV seed")
    parser.add_argument("--no-purge", action="store_true", help="Não limpar leads inválidas antes da ingestão")
    parser.add_argument("--skip-enrich", action="store_true", help="Apenas carregar/atualizar as 100 contas sem enriquecimento online")
    parser.add_argument("--skip-rag", action="store_true", help="Saltar síntese RAG científica durante o enriquecimento")
    parser.add_argument("--enrich-limit", type=int, default=100, help="Número máximo de contas a enriquecer (default: 100)")
    parser.add_argument("--workers", type=int, default=4, help="Workers paralelos para enriquecimento (default: 4)")
    args = parser.parse_args()

    res = ingest_seed_100_pt(
        csv_path=args.csv,
        purge_invalid=not args.no_purge,
    )
    print("=== RESULTADO INGESTÃO SEED ===")
    print(json.dumps({k: v for k, v in res.items() if k != "lead_ids"}, ensure_ascii=False, indent=2))

    if args.skip_enrich or args.enrich_limit <= 0:
        print("Progresso atual:", json.dumps(get_seed_enrichment_progress(), ensure_ascii=False))
        return 0

    target_ids = res["lead_ids"][: args.enrich_limit]
    print(f"\nA enriquecer {len(target_ids)} contas-alvo (Serper cache + ORCID/CrossRef/LinkedIn + RAG + SIFIDE II)...")
    done = 0
    errors = 0
    with ThreadPoolExecutor(max_workers=max(1, min(args.workers, 6))) as pool:
        futs = {
            pool.submit(
                enrich_and_synthesize_seed_account,
                lid,
                generate_rag=not args.skip_rag,
            ): lid
            for lid in target_ids
        }
        for fut in as_completed(futs):
            done += 1
            lid = futs[fut]
            try:
                r = fut.result()
                print(
                    f"[{done}/{len(target_ids)}] {r.get('company_name')} | score={r.get('lead_score')} "
                    f"| sigs+={r.get('added_signals')} | dm={r.get('dm_count')} | rag={r.get('rag_status')} "
                    f"| sifide_82.5={r.get('has_sifide_narrative')}"
                )
            except Exception as exc:
                errors += 1
                print(f"[{done}/{len(target_ids)}] lead_id={lid} | ERRO={exc}")

    print(f"\n=== RESUMO FINAL (errors={errors}) ===")
    print(json.dumps(get_seed_enrichment_progress(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
