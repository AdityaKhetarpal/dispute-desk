"""The refund rules, as plain functions. No model is involved in anything in this file.

Two RBI directions are used:

* FRAUD  = Commercial Banks - Responsible Business Conduct, Third Amendment Directions, 2026 (RBI/2026-27/167).
  https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=13543
* FAILED = Digital Payments - Customer Protection Directions, 2026 (RBI/DPSS/2026-27/484).
  https://taxguru.in/rbi/rbi-digital-payments-customer-protection-directions-2026.html

Amounts are held in paise, so there is no rounding drift.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

START = date(2027, 1, 1)           # 3(2): applies to transactions on or after this date
COMPENSATION_END = date(2027, 12, 31)  # 76U: losses up to one year from the effective date
REPORT_DAYS = 5                    # 76M, 76T(1)(b): calendar days from the date the payment happened
LOSS_LIMIT = 50_000_00             # 76T(1)
COMPENSATION_CAP = 25_000_00       # 76T(1)
DELAY_PER_DAY = 100_00             # FAILED, Table 1
# FAILED, Table 1: days allowed for an automatic reversal. "card_online" has a row in the table, but the row is blank.
REVERSAL_DAYS = {"atm": 5, "card_shop": 5, "imps": 1, "upi_transfer": 1, "upi_shop": 5, "card_online": None}

CAUSES = ("bank_fault", "partner_breach", "customer_tricked", "customer_made_it", "unclear")


def paise(rupees: float | int | str) -> int:
    return int((Decimal(str(rupees)) * 100).quantize(Decimal(1), ROUND_HALF_UP))


def money(p: int) -> str:
    """Indian digit grouping: 12345600 -> '₹1,23,456'."""
    rupees, rest = divmod(p, 100)
    s = str(rupees)
    head, tail = s[:-3], s[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return "₹" + ",".join([*groups, tail]) + (f".{rest:02d}" if rest else "")


def compensation(gross: int, recovered: int = 0) -> int:
    """76T(1): 85% of the net loss or ₹25,000, whichever is less."""
    net = max(gross - recovered, 0)
    return min(int((Decimal(net) * 85 / 100).quantize(Decimal(1), ROUND_HALF_UP)), COMPENSATION_CAP)


def _line(txn: str | None, amount: int, rule: str, why: str, tell: str) -> dict:
    """``why`` is for the person who approves, ``tell`` is the same thing said to the customer."""
    return {"txn": txn, "amount": amount, "rule": rule, "why": why, "tell": tell}


def _no(why: str, tell: str = "") -> dict:
    return {"why": why, "tell": tell}


def _result(action: str, lines: list[dict], reasons: list[dict] = ()) -> dict:
    return {"action": action, "total": sum(x["amount"] for x in lines), "lines": lines, "reasons": list(reasons)}


def refer(why: str) -> dict:
    return _result("refer", [], [_no(why)])


def _in_time(txns: list[dict], day: date | None) -> bool:
    return day is not None and all(day <= t["date"] + timedelta(days=REPORT_DAYS) for t in txns)


def fraud(cause: str, txns: list[dict], *, told_bank: dict | None, told_1930: date | None, individual: bool, past_compensation: bool,
          recovered: int = 0) -> dict:
    """Decide a fraud claim once its cause is known.

    ``txns`` need id, date, time and amount (paise). ``told_bank`` is the first report: {"date", "time"}.
    """
    if not txns:
        return refer("No payment was matched to the claim.")
    if any(t["date"] < START for t in txns):
        return refer("A disputed payment was made before 1 January 2027, so the older rules apply to it.")
    bank_day = told_bank["date"] if told_bank else None

    if cause == "bank_fault":
        return _result("pay", [_line(t["id"], t["amount"], "76L", "The bank refunds everything, however late the customer reported it.",
                                     "We are sorry. The fault was ours, so you get all of it back.") for t in txns])

    if cause == "customer_made_it":
        return _result("decline", [], [_no("The merchant's records show this is not fraud. The customer must be told why (RBI rule 76S).",
                                        "The merchant's records show that you made this payment.")])

    if cause == "partner_breach":
        if _in_time(txns, bank_day):
            return _result("pay", [_line(t["id"], t["amount"], "76M", "The customer told the bank within 5 days, so they get a full refund.",
                                         "Another company's systems were breached and you told us in time, so you get all of it back.") for t in txns])
        return refer("Another company was breached, but the customer told the bank after more than 5 days. RBI rule 76M leaves this to the bank's own policy.")

    if cause == "customer_tricked":
        reported = (told_bank["date"], told_bank["time"]) if told_bank else None
        after = [t for t in txns if reported and (t["date"], t["time"]) > reported]
        before = [t for t in txns if t not in after]
        lines = [_line(t["id"], t["amount"], "76O", "Taken after the customer had already told the bank.",
                       f"{money(t['amount'])} left your account after you told us about the fraud, so that loss is ours.") for t in after]
        reasons = []
        if before:
            gross = sum(t["amount"] for t in before)
            if not individual:
                reasons.append(_no("The account belongs to a company. Compensation is only for individuals and sole proprietors.",
                                   "Fraud compensation is only for individuals and sole proprietors, and this account belongs to a company."))
            if gross > LOSS_LIMIT:
                reasons.append(_no(f"The loss of {money(gross)} is above the {money(LOSS_LIMIT)} limit for compensation.",
                                   f"Fraud compensation covers losses up to {money(LOSS_LIMIT)}, and this loss was {money(gross)}."))
            if not _in_time(before, bank_day):
                reasons.append(_no("The bank was not told within 5 days of the payment.",
                                   "Fraud compensation needs a report to the bank within 5 days of the payment."))
            if not _in_time(before, told_1930):
                reasons.append(_no("The fraud was not reported to 1930 or the cybercrime portal within 5 days of the payment.",
                                   "Fraud compensation needs a report to 1930 or the cybercrime portal within 5 days of the payment."))
            if past_compensation:
                reasons.append(_no("The customer has already had this compensation, which is paid only once in a lifetime.",
                                   "Fraud compensation can be paid once in a lifetime, and you have already received it."))
            if any(t["date"] > COMPENSATION_END for t in before):
                reasons.append(_no("The compensation scheme covers payments made in 2027 only.", "The fraud compensation scheme covers payments made in 2027 only."))
            if not reasons:
                amount = compensation(gross, recovered)
                how = "at the ₹25,000 maximum" if amount == COMPENSATION_CAP else f"85% of the {money(max(gross - recovered, 0))} lost"
                covers = "the most we can pay" if amount == COMPENSATION_CAP else f"which covers 85% of the {money(max(gross - recovered, 0))} you lost"
                if amount:
                    lines.append(_line(before[0]["id"] if len(before) == 1 else None, amount, "76T", f"Compensation for tricked customers, {how}.",
                                       f"{money(amount)} is fraud compensation, {covers}. You can get this compensation only once in your lifetime."))
                else:
                    reasons.append(_no("The money has already been recovered.", "Your money has already been recovered."))
        return _result("pay" if lines else "decline", lines, reasons)

    return refer("The records do not show who was at fault, and the bank cannot blame a customer without proof (RBI rule 76K). A person needs to look into it.")


def failed_payment(txn: dict, today: date) -> dict:
    """Decide a claim that money left the account but the payment did not complete."""
    if txn["date"] < START:
        return refer("The payment was made before 1 January 2027.")
    if txn["credited"]:
        return _result("decline", [], [_no("The money arrived, so the payment did not fail.",
                                        f"Our records show that your {money(txn['amount'])} reached {txn['to']}, so the payment did not fail.")])
    days = REVERSAL_DAYS[txn["channel"]]
    if days is None:
        return refer("The payment failed, but RBI's table gives no deadline or compensation for online card payments.")
    due = txn["date"] + timedelta(days=days)
    late = max((min(txn["reversed"] or today, today) - due).days, 0)
    lines = []
    if not txn["reversed"]:
        lines.append(_line(txn["id"], txn["amount"], "Table 1", "The payment failed and the money has not come back.",
                           f"{money(txn['amount'])} is the payment that did not go through."))
    if late:
        lines.append(_line(txn["id"], late * DELAY_PER_DAY, "Table 1", f"₹100 a day for {late} day{'s' if late > 1 else ''} past the {days}-day deadline.",
                           f"{money(late * DELAY_PER_DAY)} is for our delay of {late} day{'s' if late > 1 else ''}, at ₹100 a day."))
    if lines:
        return _result("pay", lines)
    return _result("decline", [], [_no(f"The money came back on {txn['reversed']:%-d %B}, inside the {days}-day deadline, so nothing more is due.",
                                    f"Your money came back on {txn['reversed']:%-d %B}. That is inside the {days}-day deadline, so no payment for delay is due.")])


def deadlines(problem: str, opened: date, credit_card: bool, told_bank: date | None) -> list[dict]:
    """Dates the bank has to meet on a fraud complaint."""
    if problem != "fraud":
        return []
    out = [{"what": "Decide and reply to the customer", "by": opened + timedelta(days=45), "rule": "76Q"}]
    if credit_card and told_bank:
        out.insert(0, {"what": "Put a temporary credit on the card", "by": told_bank + timedelta(days=5), "rule": "76R"})
    return out


def letter(name: str, proposal: dict, disputed: list[dict]) -> str:
    """The letter to the customer. Written by code: when a model wrote it, the amounts were right but the meaning often was not."""
    groups: dict[str, list[str]] = {}
    for t in disputed:
        groups.setdefault(t["to"], []).append(money(t["amount"]))
    what = " and ".join(f"{' and '.join(amounts)} paid to {to}" for to, amounts in groups.items())
    said = list(dict.fromkeys(x["tell"] for x in [*proposal["lines"], *proposal["reasons"]]))  # the same reason is given once
    if proposal["action"] == "pay":
        opening = f"We have looked into your dispute about the {what}. We will pay {money(proposal['total'])} into your account."
    else:
        opening = f"We have looked into your dispute about the {what}. We cannot refund it."
    return f"Dear {name},\n\n{opening} {' '.join(said)}\n\nIf you disagree, reply to this letter and we will look at your case again."
