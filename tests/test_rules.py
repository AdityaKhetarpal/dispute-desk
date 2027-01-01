"""The refund rules, checked against RBI's own worked examples and the edges of each limit."""
from datetime import date

import pytest

from dispute_desk.rules import compensation, failed_payment, fraud, money, paise

D = date


def txn(amount=20000, day=D(2027, 1, 10), time="12:00", id="P1", **k):
    return {"id": id, "amount": paise(amount), "date": day, "time": time, "to": "Shop", **k}


def tricked(txns, told=D(2027, 1, 10), at="13:00", told_1930=D(2027, 1, 10), individual=True, past=False, recovered=0):
    return fraud("customer_tricked", txns, told_bank={"date": told, "time": at}, told_1930=told_1930, individual=individual, past_compensation=past, recovered=paise(recovered))


def test_rbi_illustrations():
    assert compensation(paise(40000), paise(15000)) == paise(21250)   # illustration 1
    assert compensation(paise(40000)) == paise(25000)                 # illustrations 2 and 3, before any recovery


@pytest.mark.parametrize("loss,pays", [(29411, 24999.35), (29412, 25000), (50000, 25000), (50001, 0), (100, 85)])
def test_compensation_limits(loss, pays):
    assert tricked([txn(loss)])["total"] == paise(pays)


@pytest.mark.parametrize("kw", [dict(told=D(2027, 1, 16)), dict(told_1930=D(2027, 1, 16)), dict(told_1930=None), dict(individual=False), dict(past=True)])
def test_each_condition_alone_stops_compensation(kw):
    r = tricked([txn()], **kw)
    assert (r["action"], r["total"], len(r["reasons"])) == ("decline", 0, 1)


def test_fifth_day_still_counts():
    assert tricked([txn()], told=D(2027, 1, 15), told_1930=D(2027, 1, 15))["total"] == paise(17000)


def test_loss_after_the_report_is_the_banks():
    r = tricked([txn(60000, time="11:00"), txn(30000, time="14:00", id="P2")], at="11:15")
    assert r["total"] == paise(30000) and [x["rule"] for x in r["lines"]] == ["76O"] and r["reasons"]


def test_bank_fault_has_no_deadline_but_partner_breach_does():
    late = {"date": D(2027, 3, 1), "time": "10:00"}
    kw = dict(told_1930=None, individual=True, past_compensation=False)
    assert fraud("bank_fault", [txn()], told_bank=late, **kw)["total"] == paise(20000)
    assert fraud("partner_breach", [txn()], told_bank=late, **kw)["action"] == "refer"
    assert fraud("partner_breach", [txn()], told_bank={"date": D(2027, 1, 15), "time": "23:59"}, **kw)["total"] == paise(20000)


def test_older_payments_go_to_a_person():
    r = fraud("bank_fault", [txn(day=D(2026, 12, 31))], told_bank=None, told_1930=None, individual=True, past_compensation=False)
    assert r["action"] == "refer"


@pytest.mark.parametrize("channel,credited,back,today,want", [
    ("atm", False, None, D(2027, 1, 15), ("pay", 20000)),          # due back on the 15th, so no delay yet
    ("atm", False, None, D(2027, 1, 16), ("pay", 20100)),
    ("upi_transfer", False, D(2027, 1, 14), D(2027, 2, 1), ("pay", 300)),
    ("upi_shop", False, D(2027, 1, 15), D(2027, 2, 1), ("decline", 0)),
    ("imps", True, None, D(2027, 2, 1), ("decline", 0)),
    ("card_online", False, None, D(2027, 2, 1), ("refer", 0)),     # RBI's table leaves this row blank
])
def test_failed_payments(channel, credited, back, today, want):
    r = failed_payment(txn(channel=channel, credited=credited, reversed=back), today)
    assert (r["action"], r["total"]) == (want[0], paise(want[1]))


def test_money():
    assert [money(paise(x)) for x in (5, 1250, 123456, 12345678.5)] == ["₹5", "₹1,250", "₹1,23,456", "₹1,23,45,678.50"]
