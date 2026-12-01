from risk_engine import assess_visit, normalize_symptoms
from followups import build_daily_todo


def visit(**kw):
    base = {"beneficiary_id": 1, "visit_date": "2026-11-18", "pregnancy_months": 7,
            "symptoms": [], "systolic_bp": 110, "diastolic_bp": 70, "weight": 58}
    base.update(kw)
    return base


def codes(res):
    return {f.code for f in res.flags}


# ---------- risk engine ----------

def test_healthy_visit_is_low():
    res = assess_visit(visit())
    assert res.risk_level == "Low" and res.flags == []


def test_sample_record_is_high_preeclampsia():
    res = assess_visit(visit(symptoms=["headache", "swelling"], systolic_bp=145, diastolic_bp=92))
    assert res.risk_level == "High"
    assert {"HIGH_BP", "PREECLAMPSIA"} <= codes(res)
    assert res.referral_prompt.startswith("REFER NOW")


def test_severe_bp_alone_is_high():
    assert assess_visit(visit(systolic_bp=165)).risk_level == "High"


def test_borderline_bp_is_medium():
    res = assess_visit(visit(systolic_bp=134, diastolic_bp=86))
    assert res.risk_level == "Medium" and "BORDERLINE_BP" in codes(res)


def test_bleeding_alias_and_case():
    assert assess_visit(visit(symptoms=["Bleeding"])).risk_level == "High"


def test_convulsions_high():
    assert "CONVULSIONS" in codes(assess_visit(visit(symptoms=["fits"])))


def test_fever_medium():
    assert assess_visit(visit(symptoms=["fever"])).risk_level == "Medium"


def test_reduced_movement_ignored_early_pregnancy():
    assert assess_visit(visit(pregnancy_months=3, symptoms=["reduced fetal movement"])).risk_level == "Low"
    assert assess_visit(visit(symptoms=["reduced fetal movement"])).risk_level == "High"


def test_anaemia_levels():
    assert assess_visit(visit(hemoglobin=6.5)).risk_level == "High"
    assert assess_visit(visit(hemoglobin=9.5)).risk_level == "Medium"


def test_weight_loss_uses_previous_visit():
    prev = visit(visit_date="2026-11-04", weight=60)
    assert "WEIGHT_LOSS" in codes(assess_visit(visit(weight=57.5), prev))


def test_rapid_gain():
    prev = visit(visit_date="2026-11-10", weight=58)
    assert "RAPID_GAIN" in codes(assess_visit(visit(weight=61), prev))


def test_missing_optional_fields_do_not_crash():
    res = assess_visit({"beneficiary_id": 2, "visit_date": "2026-11-01", "pregnancy_months": 4})
    assert res.risk_level == "Low"


def test_normalize_symptoms():
    assert normalize_symptoms(["Blurred Vision", "fits"]) == {"blurred_vision", "convulsions"}


# ---------- follow-ups ----------

TODAY = "2026-11-28"


def test_high_risk_overdue_listed_low_risk_not():
    visits = [
        visit(beneficiary_id=1, symptoms=["bleeding"], visit_date="2026-11-18", pregnancy_months=5),
        visit(beneficiary_id=2, visit_date="2026-11-20", pregnancy_months=5),
        visit(beneficiary_id=2, visit_date="2026-10-20", pregnancy_months=4),
    ]
    todo = build_daily_todo(visits, TODAY)
    assert [t["beneficiary_id"] for t in todo] == [1]
    assert todo[0]["urgency"] == "URGENT" and todo[0]["days_overdue"] == 3


def test_sorted_by_urgency():
    visits = [
        visit(beneficiary_id=1, visit_date="2026-10-19", pregnancy_months=4),
        visit(beneficiary_id=2, visit_date="2026-11-20", symptoms=["fits"], pregnancy_months=4),
        visit(beneficiary_id=3, visit_date="2026-11-09", symptoms=["fever"], pregnancy_months=4),
    ]
    order = [t["beneficiary_id"] for t in build_daily_todo(visits, TODAY)]
    assert order == [2, 3, 1]


def test_missed_anc_flagged():
    visits = [visit(beneficiary_id=5, visit_date="2026-11-25", pregnancy_months=7)]
    todo = build_daily_todo(visits, TODAY)
    assert any("ANC check-up missed" in r for r in todo[0]["reasons"])


def test_pending_followup_included_and_done_skipped():
    visits = [visit(beneficiary_id=1, visit_date="2026-11-27", pregnancy_months=2)]
    pending = [
        {"beneficiary_id": 1, "task": "Confirm PHC referral", "due_date": "2026-11-26", "done": False},
        {"beneficiary_id": 1, "task": "Old task", "due_date": "2026-11-01", "done": True},
        {"beneficiary_id": 1, "task": "Future task", "due_date": "2026-12-10"},
    ]
    todo = build_daily_todo(visits, TODAY, pending_followups=pending)
    reasons = " ".join(todo[0]["reasons"])
    assert "Confirm PHC referral" in reasons
    assert "Old task" not in reasons and "Future" not in reasons


def test_past_due_date_pregnancy_prompts_delivery_check():
    visits = [visit(beneficiary_id=9, visit_date="2026-03-01", pregnancy_months=8)]
    todo = build_daily_todo(visits, TODAY)
    assert "delivery" in todo[0]["reasons"][0].lower()
   
