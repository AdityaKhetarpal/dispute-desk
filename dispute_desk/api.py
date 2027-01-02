"""The web service: open a case, then answer for it. Also serves the site from web/."""
from __future__ import annotations

import os
import re
import sqlite3
import tempfile
import threading
import uuid
from collections import OrderedDict
from pathlib import Path

from fastapi import FastAPI, HTTPException, Response
from fastapi.staticfiles import StaticFiles
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from pydantic import BaseModel, Field

from .bank import Ledger, Records, load_cases
from .graph import build
from .llm import Chat, MissingReply
from .rules import money

ROOT = Path(__file__).parent.parent
MAX_THREADS = 500

CASES = load_cases()
CHAT = Chat.from_env(ROOT / "data" / f"replies-{os.environ.get('DISPUTE_MODEL', 'Qwen3.5-4B')}.jsonl")
LEDGERS: OrderedDict[str, Ledger] = OrderedDict()  # one pretend bank for each visitor's case
DB = os.environ.get("DISPUTE_DB", str(Path(tempfile.gettempdir()) / "dispute-desk.db"))
SAVER = SqliteSaver(sqlite3.connect(DB, check_same_thread=False))
LOCK = threading.Lock()

app = FastAPI(title="Dispute Desk", docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)


class Answer(BaseModel):
    case_id: str = Field(max_length=8)
    decision: str = Field(pattern="^(approve|reject)$")
    fingerprint: str = Field(pattern="^[0-9a-f]{16}$")
    by: str = Field(default="Website visitor", min_length=1, max_length=60)


def view(state: dict) -> dict:
    """What the approver sees. Amounts are sent as text, so the page cannot round or reformat them."""
    case, r = CASES[state["case_id"]], Records(CASES[state["case_id"]])
    p = state["proposal"]
    proof = state.get("finding", {}).get("proof", []) if state["problem"] == "fraud" else list(state["payments"])
    words = state["answers"]["tricked_words"] if state.get("finding", {}).get("cause") == "customer_tricked" else ""
    records = sorted((x for x in state["records"] if x["id"] != "S1"), key=lambda x: ("PRHNM".index(x["id"][0]), x["id"]))
    return {
        "proof_words": words, "case_id": case["id"], "customer": case["customer"], "complaint": case["complaint"], "problem": state["problem"], "today": case["today"],
        "payments": state["payments"], "other_payments": len(r.payments) - len(state["payments"]),
        "records": [{**x, "proof": x["id"] in proof} for x in records],
        "cause": state.get("finding", {}).get("cause"),
        "decision": {"action": p["action"], "total": money(p["total"]), "lines": [{**x, "amount": money(x["amount"])} for x in p["lines"]], "reasons": p["reasons"], "deadlines": p["deadlines"]},
        "letter": state.get("letter"), "fingerprint": state.get("fingerprint"), "status": state["status"],
        "refund": {**state["refund"], "amount": money(state["refund"]["amount"])} if state.get("refund") else None,
    }


def _graph(thread: str):
    ledger = LEDGERS.setdefault(thread, Ledger())
    while len(LEDGERS) > MAX_THREADS:
        old, _ = LEDGERS.popitem(last=False)
        SAVER.delete_thread(old)
    return build(CASES, CHAT, ledger, SAVER), {"configurable": {"thread_id": thread}}


def _open(case_id: str, thread: str):
    if case_id not in CASES:
        raise HTTPException(404, "There is no such case.")
    graph, cfg = _graph(thread)
    try:
        graph.invoke({"case_id": case_id}, cfg)
    except MissingReply as e:
        raise HTTPException(503, "The agent cannot work on this case right now. Nothing was paid.") from e
    return graph, cfg


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "cases": len(CASES), "model": CHAT.model, "live_model": bool(CHAT.url)}


@app.post("/api/cases/{case_id}/open")
def open_case(case_id: str) -> dict:
    thread = uuid.uuid4().hex
    with LOCK:
        graph, cfg = _open(case_id, thread)
        return {"thread": thread, **view(graph.get_state(cfg).values)}


@app.post("/api/threads/{thread}/answer")
def answer(thread: str, a: Answer) -> dict:
    if not re.fullmatch(r"[0-9a-f]{32}", thread):
        raise HTTPException(404, "This case is no longer open. Pick it again.")
    with LOCK:
        graph, cfg = _graph(thread)
        state = graph.get_state(cfg)
        if not state.values:
            # Another copy of the server opened this case. The same case gives the same decision, so work it again up to
            # the pause. The fingerprint check below still holds the approval to exactly what the person saw.
            graph, cfg = _open(a.case_id, thread)
            state = graph.get_state(cfg)
        if state.values["case_id"] != a.case_id or state.values.get("fingerprint") != a.fingerprint:
            raise HTTPException(409, "This decision has changed since you opened it, so nothing was paid. Pick the case again to see the new one.")
        if state.next:  # an answer that was already given is not asked for twice
            graph.invoke(Command(resume=a.model_dump(include={"decision", "by", "fingerprint"})), cfg)
        return {"thread": thread, **view(graph.get_state(cfg).values)}


@app.middleware("http")
async def headers(request, call_next):
    response: Response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'" if not request.url.path.startswith("/api/docs") else "frame-ancestors 'none'"
    response.headers["Cache-Control"] = "public, max-age=31536000, immutable" if request.url.path.endswith(".woff2") else ("no-store" if request.url.path.startswith("/api/") else "public, max-age=0, s-maxage=300")
    return response


if (ROOT / "web").is_dir():
    app.mount("/", StaticFiles(directory=ROOT / "web", html=True), name="site")
