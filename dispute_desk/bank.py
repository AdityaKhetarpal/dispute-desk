"""The made-up bank: read-only records for one dispute, and the only function that can move money.

``Records`` is opened for one case, so nothing the model writes can reach another customer's data.
``Ledger.pay`` checks the approval itself. Even a bug elsewhere in the agent cannot pay without one.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path

from .rules import money, paise

DATA = Path(__file__).parent.parent / "data"
CHANNEL = {"atm": "ATM", "card_shop": "card in a shop", "card_online": "card, online", "imps": "IMPS transfer", "upi_transfer": "UPI transfer", "upi_shop": "UPI to a shop"}


def load_cases(path: Path | None = None) -> dict[str, dict]:
    return {c["id"]: c for c in json.loads((path or DATA / "cases.json").read_text(encoding="utf-8"))}


def day(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day} {d:%b}"


def record(rid: str, source: str, text: str) -> dict:
    return {"id": rid, "source": source, "text": text}


class Records:
    """Look-ups for one case. Each returns numbered records, so a finding can point at its proof."""

    def __init__(self, case: dict):
        self.case = case
        self.payments = {t["id"]: {**t, "amount": paise(t["amount"]), "date": date.fromisoformat(t["date"]),
                                   "reversed": date.fromisoformat(t["reversed"]) if t["reversed"] else None} for t in case["transactions"]}

    def statement(self) -> list[dict]:
        return [record("S1", "statement", self.case["complaint"])]

    def payment_list(self) -> str:
        return "\n".join(f"{t['id']}: {day(t['date'])} {t['time']}, {money(paise(t['amount']))}, {CHANNEL[t['channel']]}, to {t['to']}" for t in self.case["transactions"])

    def payment_logs(self, ids: list[str]) -> list[dict]:
        out = []
        for t in self.case["transactions"]:
            if t["id"] in ids:
                state = "Money reached the other side." if t["credited"] else "Money did NOT reach the other side." + (f" Returned on {day(t['reversed'])}." if t["reversed"] else " Not returned yet.")
                out.append(record(t["id"], "payment", f"{day(t['date'])} {t['time']}, {money(paise(t['amount']))} by {CHANNEL[t['channel']]} to {t['to']}. "
                                  f"Approved with: {t['approval']}. Device: {t['device']}. SMS alert: {t['alert']}. {state}"))
        return out

    def reports(self) -> list[dict]:
        out = []
        for n, r in enumerate(self.case["reports"], 1):
            who = "the bank" if r["to"] == "bank" else "the 1930 cybercrime line"
            out.append(record(f"R{n}", "report", f"{day(r['date'])}{' ' + r['time'] if r['time'] else ''}, customer told {who}. Note: {r['note']}"))
        if self.case["past_compensation"]:
            out.append(record("H1", "history", f"Fraud compensation already paid to this customer on {day(self.case['past_compensation'])}."))
        return out

    def notices(self) -> list[dict]:
        return [record(f"N{n}", "notice", f"{day(x['date'])}. {x['text']}") for n, x in enumerate(self.case["notices"], 1)]

    def merchant(self) -> list[dict]:
        return [record("M1", "merchant", self.case["merchant_reply"])] if self.case["merchant_reply"] else []

    def told(self, who: str) -> dict | None:
        found = [r for r in self.case["reports"] if r["to"] == who]
        return {"date": date.fromisoformat(found[0]["date"]), "time": found[0]["time"]} if found else None


def fingerprint(case_id: str, proposal: dict, letter: str) -> str:
    """Identifies exactly what the approver saw: change one rupee or one word and it no longer matches."""
    raw = json.dumps([case_id, proposal["action"], proposal["total"], proposal["lines"], letter], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


class NotApproved(Exception):
    pass


class Ledger:
    """Where refunds are recorded. Paying the same approval twice changes nothing."""

    def __init__(self):
        self.entries: dict[str, dict] = {}

    def pay(self, case_id: str, proposal: dict, letter: str, approval: dict | None) -> dict:
        seen = fingerprint(case_id, proposal, letter)
        if not approval or approval.get("decision") != "approve" or not approval.get("by"):
            raise NotApproved("No person has approved this refund.")
        if approval.get("fingerprint") != seen:
            raise NotApproved("The refund changed after it was approved.")
        if proposal["action"] != "pay" or proposal["total"] <= 0:
            raise NotApproved("There is nothing to pay in this decision.")
        return self.entries.setdefault(f"{case_id}:{seen}", {"case": case_id, "amount": proposal["total"], "approved_by": approval["by"], "ref": f"RF-{seen[:8].upper()}"})
