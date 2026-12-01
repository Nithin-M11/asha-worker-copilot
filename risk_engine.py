"""risk_engine.py - Antenatal risk rules for ASHA Worker Copilot."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

HIGH, MEDIUM, LOW = "High", "Medium", "Low"

SYMPTOM_ALIASES = {
    "bleeding": "vaginal_bleeding", "spotting": "vaginal_bleeding",
    "fits": "convulsions", "seizure": "convulsions", "seizures": "convulsions",
    "less_fetal_movement": "reduced_fetal_movement",
    "no_fetal_movement": "reduced_fetal_movement",
    "baby_not_moving": "reduced_fetal_movement",
    "water_leaking": "leaking_fluid", "fluid_leakage": "leaking_fluid",
    "abdominal_pain": "severe_abdominal_pain",
    "stomach_pain": "severe_abdominal_pain",
    "shortness_of_breath": "breathlessness", "chest_pain": "breathlessness",
    "face_swelling": "swelling", "hand_swelling": "swelling",
    "swollen_face": "swelling", "swollen_hands": "swelling",
    "yellow_eyes": "jaundice", "blurry_vision": "blurred_vision",
    "pale": "pallor", "weakness": "pallor", "fatigue": "pallor",
}


def normalize_symptoms(symptoms) -> set[str]:
    out = set()
    for s in symptoms or []:
        key = str(s).strip().lower().replace("-", "_").replace(" ", "_")
        out.add(SYMPTOM_ALIASES.get(key, key))
    return out


def to_date(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()


def _bp(v):
    return v.get("systolic_bp"), v.get("diastolic_bp")


def _high_bp(sbp, dbp) -> bool:
    return (sbp is not None and sbp >= 140) or (dbp is not None and dbp >= 90)


@dataclass
class Flag:
    code: str
    message: str
    severity: str  # "High" or "Medium"

    def to_dict(self):
        return {"code": self.code, "message": self.message, "severity": self.severity}


@dataclass
class RiskResult:
    risk_level: str
    flags: list[Flag] = field(default_factory=list)
    referral_prompt: str = ""

    def to_dict(self):
        return {
            "risk_level": self.risk_level,
            "risk_flags": [f.to_dict() for f in self.flags],
            "referral_prompt": self.referral_prompt,
        }


RULES = []


def rule(fn):
    RULES.append(fn)
    return fn


@rule
def severe_hypertension(v, s, prev):
    sbp, dbp = _bp(v)
    if (sbp is not None and sbp >= 160) or (dbp is not None and dbp >= 110):
        return Flag("SEVERE_HTN", f"Severe high BP ({sbp}/{dbp}).", HIGH)


@rule
def hypertension(v, s, prev):
    sbp, dbp = _bp(v)
    severe = (sbp is not None and sbp >= 160) or (dbp is not None and dbp >= 110)
    if _high_bp(sbp, dbp) and not severe:
        return Flag("HIGH_BP", f"High BP ({sbp}/{dbp}); possible pregnancy-induced hypertension.", HIGH)


@rule
def borderline_bp(v, s, prev):
    sbp, dbp = _bp(v)
    if _high_bp(sbp, dbp):
        return None
    if (sbp is not None and sbp >= 130) or (dbp is not None and dbp >= 85):
        return Flag("BORDERLINE_BP", f"Borderline BP ({sbp}/{dbp}); recheck in a few days.", MEDIUM)


@rule
def preeclampsia_signs(v, s, prev):
    sbp, dbp = _bp(v)
    months = v.get("pregnancy_months") or 0
    bp_signs = {"headache", "blurred_vision", "swelling", "severe_abdominal_pain"}
    if months >= 5 and _high_bp(sbp, dbp) and s & bp_signs:
        return Flag("PREECLAMPSIA", "High BP with headache/swelling/vision or pain: possible pre-eclampsia.", HIGH)
    if {"headache", "blurred_vision"} <= s:
        return Flag("PREECLAMPSIA", "Headache with blurred vision: possible pre-eclampsia.", HIGH)


def _symptom_rule(code, symptom, severity, message, min_months=0):
    def check(v, s, prev):
        if symptom in s and (v.get("pregnancy_months") or 0) >= min_months:
            return Flag(code, message, severity)
    check.__name__ = code.lower()
    rule(check)


_symptom_rule("CONVULSIONS", "convulsions", HIGH, "Convulsions/fits: emergency (eclampsia).")
_symptom_rule("BLEEDING", "vaginal_bleeding", HIGH, "Vaginal bleeding in pregnancy.")
_symptom_rule("LOW_FETAL_MOVEMENT", "reduced_fetal_movement", HIGH,
              "Reduced or absent baby movement.", min_months=5)
_symptom_rule("FLUID_LEAK", "leaking_fluid", HIGH, "Leaking of fluid: possible ruptured membranes.")
_symptom_rule("ABDOMINAL_PAIN", "severe_abdominal_pain", HIGH, "Severe abdominal pain.")
_symptom_rule("BREATHLESSNESS", "breathlessness", HIGH, "Breathlessness or chest pain.")
_symptom_rule("JAUNDICE", "jaundice", HIGH, "Yellow eyes/skin (jaundice).")
_symptom_rule("FEVER", "fever", MEDIUM, "Fever: look for infection/malaria.")
_symptom_rule("SWELLING", "swelling", MEDIUM, "Swelling of face/hands.")


@rule
def anaemia(v, s, prev):
    hb = v.get("hemoglobin")
    if hb is not None:
        if hb < 7:
            return Flag("SEVERE_ANAEMIA", f"Severe anaemia (Hb {hb} g/dL).", HIGH)
        if hb < 11:
            return Flag("ANAEMIA", f"Anaemia (Hb {hb} g/dL).", MEDIUM)
    elif "pallor" in s:
        return Flag("SUSPECTED_ANAEMIA", "Pallor/weakness: suspect anaemia, check Hb.", MEDIUM)


@rule
def weight_change(v, s, prev):
    w = v.get("weight")
    if w is None:
        return None
    if prev and prev.get("weight") is not None:
        days = max((to_date(v["visit_date"]) - to_date(prev["visit_date"])).days, 1)
        diff = w - prev["weight"]
        if diff <= -2:
            return Flag("WEIGHT_LOSS", f"Weight dropped {abs(diff):.1f} kg since last visit.", MEDIUM)
        if diff > 2 and days <= 14:
            return Flag("RAPID_GAIN", f"Weight up {diff:.1f} kg in {days} days: check swelling/BP.", MEDIUM)
    if w < 45:
        return Flag("LOW_WEIGHT", f"Low weight ({w} kg): nutrition support needed.", MEDIUM)


def _referral_prompt(level, flags):
    top = [f.message for f in flags if f.severity == HIGH] or [f.message for f in flags]
    if level == HIGH:
        return ("REFER NOW to PHC/FRU (call 108 if convulsions, bleeding or fluid leak). "
                "Reason: " + " ".join(top))
    if level == MEDIUM:
        return ("Advise visit to PHC/ANM within 2-3 days and revisit in 1-2 weeks. "
                "Reason: " + " ".join(top))
    return "No danger signs. Continue routine ANC, IFA tablets and nutrition advice."


def assess_visit(visit: dict, previous: dict | None = None) -> RiskResult:
    """Run every rule on one visit; return level, flags and referral prompt."""
    symptoms = normalize_symptoms(visit.get("symptoms"))
    flags = []
    for r in RULES:
        f = r(visit, symptoms, previous)
        if f:
            flags.append(f)
    flags.sort(key=lambda f: f.severity != HIGH)
    if any(f.severity == HIGH for f in flags):
        level = HIGH
    elif flags:
        level = MEDIUM
    else:
        level = LOW
    return RiskResult(level, flags, _referral_prompt(level, flags))


def assess_and_update(visit: dict, previous: dict | None = None) -> dict:
    """Return a copy of the visit with risk_level, risk_flags, referral_prompt filled in."""
    res = assess_visit(visit, previous)
    out = dict(visit)
    out.update(res.to_dict())
    return out