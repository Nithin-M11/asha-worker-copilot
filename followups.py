"""followups.py - Overdue ANC, pending follow-ups and the ASHA daily to-do list."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from risk_engine import HIGH, MEDIUM, LOW, assess_visit, to_date

# Days until the next visit is due, by risk level of the last visit.
REVISIT_DAYS = {HIGH: 7, MEDIUM: 14, LOW: 30}
RISK_BASE_SCORE = {HIGH: 100, MEDIUM: 50, LOW: 10}

# (completed pregnancy months reached, ANC visits expected by then)
ANC_MILESTONES = [(4, 1), (7, 2), (8, 3), (9, 4)]
DELIVERY_CHECK_MONTHS = 10.5


def group_by_beneficiary(visits):
    groups = defaultdict(list)
    for v in visits:
        groups[v["beneficiary_id"]].append(v)
    for hist in groups.values():
        hist.sort(key=lambda v: to_date(v["visit_date"]))
    return groups


def estimate_months(last_visit, today: date) -> float:
    elapsed = max((today - to_date(last_visit["visit_date"])).days, 0)
    return last_visit["pregnancy_months"] + elapsed / 30.4


def expected_anc_visits(months: float) -> int:
    n = 0
    for m, k in ANC_MILESTONES:
        if months >= m:
            n = k
    return n


def urgency_label(score: int) -> str:
    if score >= 100:
        return "URGENT"
    if score >= 50:
        return "SOON"
    return "ROUTINE"


def build_daily_todo(visits, today=None, pending_followups=None, names=None):
    """Return one to-do item per woman who needs attention today, most urgent first."""
    today = to_date(today) if today else date.today()
    names = names or {}
    items = {}

    def item(bid, risk=LOW):
        return items.setdefault(bid, {
            "beneficiary_id": bid, "name": names.get(bid, f"ID {bid}"),
            "risk_level": risk, "score": 0, "days_overdue": 0,
            "due_date": None, "reasons": [], "actions": [],
        })

    # 1) Overdue revisits and missed ANC check-ups
    for bid, hist in group_by_beneficiary(visits).items():
        last = hist[-1]
        prev = hist[-2] if len(hist) > 1 else None
        result = assess_visit(last, prev)
        risk = result.risk_level
        months = estimate_months(last, today)

        if months > DELIVERY_CHECK_MONTHS:
            it = item(bid, risk)
            it["score"] = max(it["score"], 20)
            it["reasons"].append("Expected delivery date has passed")
            it["actions"].append("Check delivery status and update record")
            continue

        due = to_date(last["visit_date"]) + timedelta(days=REVISIT_DAYS[risk])
        overdue = (today - due).days
        if overdue >= 0:
            it = item(bid, risk)
            it["due_date"] = due.isoformat()
            it["days_overdue"] = max(it["days_overdue"], overdue)
            it["score"] += RISK_BASE_SCORE[risk] + min(overdue, 30) * 2
            when = "due today" if overdue == 0 else f"overdue by {overdue} day(s)"
            it["reasons"].append(f"Follow-up visit {when} ({risk} risk)")
            it["actions"].append(result.referral_prompt)

        expected = expected_anc_visits(months)
        if len(hist) < expected:
            it = item(bid, risk)
            it["score"] += 20 + (RISK_BASE_SCORE[risk] if it["score"] == 0 else 0)
            it["reasons"].append(
                f"ANC check-up missed: {len(hist)} done, {expected} expected by month {int(months)}")
            it["actions"].append("Schedule ANC check-up at PHC/VHND")

    # 2) Pending follow-up tasks (e.g. confirm referral)
    for f in pending_followups or []:
        if f.get("done"):
            continue
        due = to_date(f["due_date"])
        if due > today:
            continue
        bid = f["beneficiary_id"]
        it = item(bid, items[bid]["risk_level"] if bid in items else LOW)
        overdue = (today - due).days
        it["days_overdue"] = max(it["days_overdue"], overdue)
        it["due_date"] = it["due_date"] or due.isoformat()
        it["score"] += RISK_BASE_SCORE[it["risk_level"]] + 15 + min(overdue, 30)
        it["reasons"].append(f"Pending: {f['task']} (due {due.isoformat()})")
        it["actions"].append(f["task"])

    todo = list(items.values())
    for it in todo:
        it["urgency"] = urgency_label(it["score"])
    todo.sort(key=lambda i: (-i["score"], -i["days_overdue"], i["beneficiary_id"]))
    return todo