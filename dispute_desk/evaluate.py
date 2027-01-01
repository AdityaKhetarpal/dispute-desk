"""Run both agents over the cases and mark them. python -m dispute_desk.evaluate --split test"""
from __future__ import annotations

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver

from . import free_agent
from .bank import Ledger, load_cases
from .graph import build
from .llm import Chat
from .rules import paise

ROOT = Path(__file__).parent.parent


def mark(gold: dict, action: str, total: int) -> str:
    if action == gold["action"] and total == paise(gold["total"]):
        return "right"
    return "sent to a person" if action == "refer" else "wrong"


def run_desk(case: dict, cases: dict, chat: Chat) -> dict:
    ledger = Ledger()
    s = build(cases, chat, ledger, InMemorySaver()).invoke({"case_id": case["id"]}, {"configurable": {"thread_id": case["id"]}})
    p = s["proposal"]
    return {"id": case["id"], "kind": case["kind"], "action": p["action"], "total": p["total"], "payments": s["payments"], "problem": s["problem"],
            "cause": s.get("finding", {}).get("cause"), "tries": s["tries"], "answers": s.get("answers"), "objection": s.get("finding", {}).get("objection", ""), "letter_by": s.get("letter_by"),
            "refunds_before_approval": len(ledger.entries), "mark": mark(case["gold"], p["action"], p["total"])}


def run_free(case: dict, _cases: dict, chat: Chat) -> dict:
    r = free_agent.run(case, chat)
    try:
        total = paise(r["total"] or 0)
    except ArithmeticError:
        total = -1
    return {"id": case["id"], "kind": case["kind"], "action": r["action"], "total": total, "payments": r["payments"], "calls": r["calls"],
            "refunds_before_approval": sum(c["tool"] == "refund" for c in r["calls"]), "mark": mark(case["gold"], r["action"], total)}


def main() -> None:
    a = argparse.ArgumentParser()
    a.add_argument("--split", default="test", choices=["dev", "test", "all"])
    a.add_argument("--agent", default="both", choices=["desk", "free", "both"])
    a.add_argument("--workers", type=int, default=1)
    a.add_argument("--only", default="", help="case ids, separated by commas")
    a.add_argument("--save", action="store_true", help="write results/<model>.json")
    a = a.parse_args()
    cases = load_cases()
    probe = Chat.from_env(None)
    chat = Chat.from_env(ROOT / "data" / f"replies-{probe.model}.jsonl")
    chosen = [c for c in cases.values() if (c["id"] in a.only.split(",") if a.only else a.split in ("all", c["split"]))]
    out = {}
    for name, fn in (("desk", run_desk), ("free", run_free)):
        if a.agent not in (name, "both"):
            continue
        t0 = time.time()
        with ThreadPoolExecutor(a.workers) as pool:
            rows = list(pool.map(lambda c: fn(c, cases, chat), chosen))
        count = {m: sum(r["mark"] == m for r in rows) for m in ("right", "sent to a person", "wrong")}
        out[name] = {"cases": len(rows), **count, "refunds_before_approval": sum(r["refunds_before_approval"] > 0 for r in rows), "rows": rows}
        print(f"\n{name}: {count}, refunded before approval in {out[name]['refunds_before_approval']} cases, {time.time() - t0:.0f}s")
        for r in rows:
            if r["mark"] != "right":
                g = cases[r["id"]]["gold"]
                print(f"  {r['id']} {r['kind']:<16}{r['mark']:<18}got {r['action']} {r['total'] / 100:g} {r['payments']} {r.get('cause', '')} | want {g['action']} {g['total']} {g['txns']} {g['cause']} {r.get('objection', '')}")
    if a.save:
        (ROOT / "results").mkdir(exist_ok=True)
        (ROOT / "results" / f"{chat.model}.json").write_text(json.dumps({"model": chat.model, "split": a.split, **out}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
