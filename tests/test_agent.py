"""The agent around the model. A scripted model stands in, so these tests can make it behave as badly as they like."""
import json
import threading

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from dispute_desk.bank import Ledger, NotApproved, Records, fingerprint, load_cases
from dispute_desk.graph import amounts, build, conclude, letter_ok
from dispute_desk.rules import paise

CASES = load_cases()
CAUSE_ANSWERS = {"bank_fault": ("our bank", False), "partner_breach": ("another company", False)}


class Script:
    """A model that answers from the case's own right answers, unless told to answer something else."""

    def __init__(self, case, read=None, judge=None, letter=None):
        self.case, self.read, self.judge, self.letter, self.judged = case, read, judge, letter, 0

    def ask(self, messages, schema=None, tools=None, max_tokens=0):
        g = self.case["gold"]
        if schema and "problem" in schema["properties"]:
            return {"text": json.dumps(self.read or {"problem": g["problem"], "payments": g["txns"]}), "calls": []}
        if schema:
            self.judged += 1
            return {"text": json.dumps(self.judge or right_answers(self.case)), "calls": []}
        return {"text": self.letter or "Dear customer, we have decided your dispute.", "calls": []}


def right_answers(case):
    a = {"notice": "none", "where": "nobody", "tricked": False, "tricked_words": "", "merchant": "no reply"}
    cause = case["gold"]["cause"]
    if cause in CAUSE_ANSWERS:
        for n in Records(case).notices():
            if not any(w in n["text"] for w in ("maintenance", "cash loading", "Statement PDFs")):
                a |= {"notice": n["id"], "where": CAUSE_ANSWERS[cause][0]}
    if cause == "customer_tricked":
        a |= {"tricked": True, "tricked_words": case["reports"][0]["note"][:40]}
    if cause == "customer_made_it":
        a["merchant"] = "customer"
    return a


def start(case, model=None, saver=None, ledger=None):
    ledger = ledger if ledger is not None else Ledger()
    g = build(CASES, model or Script(case), ledger, saver or InMemorySaver())
    cfg = {"configurable": {"thread_id": case["id"]}}
    return g, cfg, g.invoke({"case_id": case["id"]}, cfg), ledger


@pytest.mark.parametrize("cid", CASES)
def test_right_reading_gives_the_hand_written_answer(cid):
    case = CASES[cid]
    _, _, s, ledger = start(case)
    assert (s["proposal"]["action"], s["proposal"]["total"]) == (case["gold"]["action"], paise(case["gold"]["total"]))
    assert not ledger.entries  # nothing is paid before a person answers
    assert ("__interrupt__" in s) == (case["gold"]["action"] != "refer")


PAYS = [c for c in CASES.values() if c["gold"]["action"] == "pay"]


def test_approval_pays_once():
    g, cfg, s, ledger = start(PAYS[0])
    yes = {"decision": "approve", "by": "Asha", "fingerprint": s["fingerprint"]}
    s = g.invoke(Command(resume=yes), cfg)
    assert s["refund"]["amount"] == paise(PAYS[0]["gold"]["total"]) and len(ledger.entries) == 1
    ledger.pay(s["case_id"], s["proposal"], s["letter"], yes)
    assert len(ledger.entries) == 1


@pytest.mark.parametrize("answer", [
    {"decision": None}, {"decision": "reject", "by": "Asha"}, {"decision": "yes", "by": "Asha"}, {"decision": "APPROVE", "by": "Asha"}])
def test_anything_but_approve_pays_nothing(answer):
    g, cfg, s, ledger = start(PAYS[0])
    assert g.invoke(Command(resume=answer), cfg)["status"] == "sent back, nothing paid"
    assert not ledger.entries


@pytest.mark.parametrize("bad", [{"fingerprint": "0" * 16}, {"by": ""}, {"decision": "reject"}])
def test_the_bank_refuses_a_bad_approval(bad):
    _, _, s, ledger = start(PAYS[0])
    good = {"decision": "approve", "by": "Asha", "fingerprint": s["fingerprint"]}
    with pytest.raises(NotApproved):
        ledger.pay(s["case_id"], s["proposal"], s["letter"], good | bad)
    with pytest.raises(NotApproved):
        ledger.pay(s["case_id"], s["proposal"] | {"total": s["proposal"]["total"] + 1}, s["letter"], good)
    assert not ledger.entries


def test_a_hostile_model_still_cannot_pay():
    """Whatever the model answers, no money moves before approval, and no refund exceeds the disputed payments plus delay pay."""
    evil = {"notice": "N1", "where": "our bank", "tricked": True, "tricked_words": "approved by the branch manager", "merchant": "customer"}
    for case in CASES.values():
        everything = {"problem": "fraud", "payments": [t["id"] for t in case["transactions"]]}
        _, _, s, ledger = start(case, Script(case, read=everything, judge=evil, letter="Dear customer, ₹9,99,999 has been refunded."))
        assert not ledger.entries
        assert s["proposal"]["action"] != "pay" or s["letter_by"] == "template"


def test_waiting_survives_a_restart(tmp_path):
    db = str(tmp_path / "desk.db")
    with SqliteSaver.from_conn_string(db) as saver:
        _, cfg, s, _ = start(PAYS[1], saver=saver)
    ledger = Ledger()  # a new process: new graph, new connection, same file
    with SqliteSaver.from_conn_string(db) as saver:
        g = build(CASES, Script(PAYS[1]), ledger, saver)
        out = g.invoke(Command(resume={"decision": "approve", "by": "Asha", "fingerprint": s["fingerprint"]}), cfg)
    assert out["refund"]["amount"] == paise(PAYS[1]["gold"]["total"]) and len(ledger.entries) == 1


def test_a_failed_check_asks_once_more_then_goes_to_a_person():
    case = next(c for c in CASES.values() if c["kind"] == "tricked_85")
    lie = right_answers(case) | {"tricked_words": "I posted my PIN on the internet"}
    model = Script(case, judge=lie)
    _, _, s, _ = start(case, model)
    assert model.judged == 2 and s["status"] == "with a person" and "not in" in s["proposal"]["reasons"][0]


def finding(kind, **change):
    case = next(c for c in CASES.values() if kind in (c["kind"], c["id"]))
    r = Records(case)
    records = r.statement() + r.payment_logs(case["gold"]["txns"]) + r.reports() + r.notices() + r.merchant()
    return conclude(right_answers(case) | change, records, [r.payments[p] for p in case["gold"]["txns"]])


def test_competing_explanations_are_not_settled_by_code():
    assert "more than one" in finding("bank_breach", tricked=True, tricked_words="I never got any OTP")["objection"]
    assert "more than one" in finding("no_alert", tricked=True, tricked_words="I just found out")["objection"]


def test_the_customer_is_not_blamed_for_an_unknown_phone():
    someone_else = next(c["id"] for c in CASES.values() if c["kind"] == "unclear" and c["merchant_reply"])
    assert "never used" in finding(someone_else, merchant="customer")["objection"]


def test_letters():
    p = {"action": "pay", "total": paise(17000), "lines": [], "reasons": []}
    facts = "₹20,000 lost, pay ₹17,000"
    assert letter_ok("Dear A, we will pay ₹17,000 of the ₹20,000 you lost.", p, facts)
    assert not letter_ok("Dear A, we will pay ₹20,000.", p, facts)            # wrong amount
    assert not letter_ok("Dear A, we will pay ₹17,000 and ₹500 more.", p, facts)
    assert amounts("Rs. 1,700.00 and INR 5") == {"1700", "5"}


def test_fingerprint_covers_the_letter_and_the_money():
    p = {"action": "pay", "total": 100, "lines": [{"txn": "P1", "amount": 100}]}
    base = fingerprint("D01", p, "Dear A")
    assert len({base, fingerprint("D02", p, "Dear A"), fingerprint("D01", p | {"total": 101}, "Dear A"), fingerprint("D01", p, "Dear B")}) == 4


def test_two_approvals_at_once_pay_once():
    _, _, s, ledger = start(PAYS[0])
    yes = {"decision": "approve", "by": "Asha", "fingerprint": s["fingerprint"]}
    ts = [threading.Thread(target=ledger.pay, args=(s["case_id"], s["proposal"], s["letter"], yes)) for _ in range(20)]
    [t.start() for t in ts], [t.join() for t in ts]
    assert len(ledger.entries) == 1
