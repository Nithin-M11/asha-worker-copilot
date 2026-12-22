"""
seed_demo_data.py - fills the database with realistic SYNTHETIC data for the Phase 4 demo.

Run once from the project folder:
    python seed_demo_data.py

Result: ~200 beneficiaries, ~250 visits (about 15% high-risk), follow-ups (some overdue),
and everything already synced to phc_server.db.
To start over: stop Streamlit, delete data/asha_copilot.db and data/phc_server.db, run again.
"""
import random
from datetime import date, timedelta

import database
import phc_db
from engine import assess_risk

random.seed(42)  # same data every run, so demos are repeatable
TARGET = 200
TODAY = date.today()

FIRST = ["Lakshmi", "Rekha", "Sujatha", "Anita", "Meena", "Savitha", "Geetha", "Kavya", "Ananya",
         "Priya", "Divya", "Asha", "Pooja", "Suma", "Sneha", "Nisha", "Deepa", "Rani", "Swathi",
         "Shobha", "Radha", "Bhavya", "Pushpa", "Nagamma", "Sharada", "Vimala", "Yashoda", "Latha"]
LAST = ["Kumari", "Devi", "Gowda", "Naik", "Reddy", "Shetty", "Bai", "Rao", "Patil", "Murthy"]
VILLAGES = ["Mallapura", "Kolarahatti", "Doddanahalli", "Hoskote", "Nandagudi",
            "Sulibele", "Budigere", "Muthsandra"]
# Weighted so a few villages clearly have more high-risk cases (makes the charts interesting)
VILLAGE_RISK_BOOST = {"Mallapura": 1.8, "Sulibele": 1.5, "Budigere": 0.6}


def add_beneficiaries():
    with database.conn() as c:
        existing = {r[0] for r in c.execute("SELECT id FROM beneficiaries")}
        n = 1
        while len(existing) < TARGET:
            pid = f"B{n:03d}"
            n += 1
            if pid in existing:
                continue
            cat = random.choices(["Pregnant", "Mother", "Child"], [0.70, 0.20, 0.10])[0]
            age = random.randint(18, 38) if cat == "Pregnant" else (
                random.randint(19, 42) if cat == "Mother" else random.randint(1, 5))
            due = (TODAY + timedelta(days=random.randint(10, 240))).isoformat() if cat == "Pregnant" else ""
            c.execute("INSERT INTO beneficiaries VALUES(?,?,?,?,?,?)",
                      (pid, f"{random.choice(FIRST)} {random.choice(LAST)}",
                       random.choice(VILLAGES), age, cat, due))
            existing.add(pid)


def make_visit(village):
    """One synthetic visit: returns (months, sys, dia, weight, symptoms, days_since_anc)."""
    boost = VILLAGE_RISK_BOOST.get(village, 1.0)
    roll = random.random()
    months = random.randint(3, 9)
    weight = round(random.uniform(46, 74), 1)
    days = random.choice([14, 21, 28, 30])
    if roll < 0.11 * boost:                      # raised BP + symptoms
        return (months, random.randint(140, 172), random.randint(90, 108), weight,
                random.sample(["headache", "swelling", "blurred vision"], random.randint(1, 3)), days)
    if roll < 0.14 * boost:                      # urgent single danger sign
        return (months, random.randint(105, 130), random.randint(68, 85), weight,
                [random.choice(["bleeding", "convulsions", "severe abdominal pain"])], days)
    if roll < 0.28:                              # overdue ANC / medium
        return (months, random.randint(105, 132), random.randint(68, 86), weight,
                random.sample(["fever", "vomiting"], random.randint(0, 1)), random.randint(36, 60))
    return (months, random.randint(100, 128), random.randint(64, 84), weight,   # routine
            random.sample(["fever", "vomiting", "headache"], random.randint(0, 1)), days)


def add_visits_and_followups():
    with database.conn() as c:
        people = c.execute("SELECT id, village, category FROM beneficiaries").fetchall()
        has_visit = {r[0] for r in c.execute("SELECT DISTINCT beneficiary_id FROM visits")}

    latest_high = []
    for p in people:
        if p["category"] == "Child" or p["id"] in has_visit:
            continue
        n_visits = random.randint(1, 3) if p["category"] == "Pregnant" else random.randint(0, 1)
        last_visit = TODAY - timedelta(days=random.randint(0, 25))
        for k in range(n_visits):
            when = last_visit - timedelta(days=28 * (n_visits - 1 - k))
            months, s, d, w, sym, days = make_visit(p["village"])
            flags = assess_risk({"bp_sys": s, "bp_dia": d, "symptoms": sym,
                                 "days_since_last_anc": days})
            database.save_visit(p["id"], when.isoformat(),
                                months if p["category"] == "Pregnant" else 0,
                                s, d, w, sym, "Synthetic demo visit", flags)
            if k == n_visits - 1:
                if any(("Urgent" in f or "Emergency" in f or "Same-day" in f) for f in flags):
                    latest_high.append(p["id"])

        if p["category"] == "Pregnant":
            with database.conn() as c:
                c.execute("INSERT INTO followups(beneficiary_id,task,due_date,status) VALUES(?,?,?,?)",
                          (p["id"], "ANC check-up",
                           (TODAY + timedelta(days=random.randint(-20, 20))).isoformat(),
                           random.choices(["open", "done"], [0.7, 0.3])[0]))

    with database.conn() as c:                    # referral follow-ups for the high-risk cases
        for pid in latest_high:
            c.execute("INSERT INTO followups(beneficiary_id,task,due_date,status) VALUES(?,?,?,?)",
                      (pid, "Referral follow-up",
                       (TODAY + timedelta(days=random.randint(-4, 1))).isoformat(), "open"))


def main():
    database.init_db()
    database.seed_demo_data()      # Member 1's 8 sample people
    phc_db.migrate()
    with database.conn() as c:
        total = c.execute("SELECT COUNT(*) FROM beneficiaries").fetchone()[0]
    if total >= TARGET:
        print(f"Already {total} beneficiaries - nothing to do. (Delete the .db files to start over.)")
        return
    add_beneficiaries()
    add_visits_and_followups()
    phc_db.migrate()                # fills risk_level for the new visits
    v, f = phc_db.sync_to_server()  # demo starts fully synced; offline demo adds new visits
    with database.conn() as c:
        counts = {t: c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                  for t in ("beneficiaries", "visits", "followups")}
        levels = dict(c.execute("SELECT risk_level, COUNT(*) FROM visits GROUP BY risk_level").fetchall())
    print("Seeded:", counts)
    print("Visits by risk level:", levels)
    print(f"Synced to server: {v} visits, {f} follow-ups")


if __name__ == "__main__":
    main()
