"""Fase 11 — Ukur SQL percakapan multi-turn di eval/conversations.jsonl.

Setiap percakapan dijalankan seperti pengguna sungguhan: giliran lanjutan memakai
hasil MODEL SENDIRI dari giliran sebelumnya (kalau giliran sebelumnya salah, kesalahannya ikut terbawa).

    python scripts/eval_conversations.py --model chat2sql-v3 --approach condense
    python scripts/eval_conversations.py --model chat2sql-v3 --approach edit

Metrik:
  - EX giliran pertama   : pertanyaan biasa (sama untuk kedua pendekatan)
  - EX giliran lanjutan  : yang diukur di fase ini
  - percakapan sukses    : SEMUA giliran dalam satu percakapan benar
Hasil: eval/results/conversations_<model>_<approach>.jsonl dan ringkasan di eval/results/conversations_eval.json
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from conversation import followup_sql  # noqa: E402
from data_utils import load_jsonl, save_jsonl  # noqa: E402
from execution_evaluator import (  # noqa: E402
    QueryError, _has_top_level_order_by, open_readonly, read_schema, results_match, run_query,
)
from inference import REWRITE_MODEL, generate_sql  # noqa: E402

sys.path.insert(0, str(ROOT / "scripts"))
from build_conversations import DB_PATHS  # noqa: E402

RESULTS = ROOT / "eval" / "results"


def is_correct(db_path, gold, pred) -> bool:
    if not pred:
        return False
    conn = open_readonly(str(db_path))
    try:
        _, g = run_query(conn, gold)
        try:
            _, p = run_query(conn, pred)
        except QueryError:
            return False
        return results_match(g, p, _has_top_level_order_by(gold))
    finally:
        conn.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="chat2sql-v3", help="model SQL")
    ap.add_argument("--approach", choices=["condense", "edit"], required=True)
    ap.add_argument("--condense-model", default=REWRITE_MODEL)
    args = ap.parse_args()

    convs = load_jsonl(ROOT / "eval" / "conversations.jsonl")
    records, first_ok, follow_ok, n_follow, conv_ok = [], 0, 0, 0, 0
    for c in convs:
        db = DB_PATHS[c["db"]]
        schema = read_schema(str(db))
        prev_q = prev_sql = ""
        all_ok = True
        for t, turn in enumerate(c["turns"]):
            if t == 0:
                sql, _ = generate_sql(schema, turn["question"], model=args.model)
                sent = turn["question"]
            else:
                sql, sent = followup_sql(schema, turn["question"], approach=args.approach, model=args.model,
                                         previous_question=prev_q, previous_sql=prev_sql,
                                         condense_model=args.condense_model)
            ok = is_correct(db, turn["answer"], sql)
            all_ok &= ok
            if t == 0:
                first_ok += ok
            else:
                n_follow += 1
                follow_ok += ok
            records.append({"conv": c["id"], "turn": t, "db": c["db"], "question": turn["question"],
                            "sent_to_sql_model": sent, "answer": turn["answer"], "pred": sql, "correct": ok})
            print(f"  [{c['id']:2d}.{t}] {'✓' if ok else '✗'} {turn['question']}")
            # pendekatan A: pertanyaan utuh hasil gabungan menjadi "pertanyaan sebelumnya" berikutnya
            prev_q = sent if t > 0 else turn["question"]
            prev_sql = sql
        conv_ok += all_ok

    name = f"{args.model.replace(':', '_')}_{args.approach}"
    save_jsonl(records, RESULTS / f"conversations_{name}.jsonl")
    summary = {
        "model": args.model, "approach": args.approach,
        "condense_model": args.condense_model if args.approach == "condense" else None,
        "ex_first_turn": round(first_ok / len(convs), 4),
        "ex_followup": round(follow_ok / n_follow, 4),
        "conversation_success": round(conv_ok / len(convs), 4),
        "n_conversations": len(convs), "n_followups": n_follow,
    }
    path = RESULTS / "conversations_eval.json"
    allsum = json.loads(path.read_text()) if path.exists() else {}
    allsum[name] = summary
    path.write_text(json.dumps(allsum, indent=2, ensure_ascii=False))
    print(f"\n{name}: giliran pertama {first_ok}/{len(convs)} · lanjutan {follow_ok}/{n_follow} "
          f"· percakapan sukses {conv_ok}/{len(convs)}")


if __name__ == "__main__":
    main()
