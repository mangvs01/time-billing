"""Base jetable FICTIVE pour les captures BILL-AP-CAPTURES (drapeau éteint pendant le semis).
Usage : python -I seed.py DOSSIER_NEUF_HORS_DEPOT   (crée DOSSIER/timebilling.db ; aucune donnée réelle)"""
import os, sys
from datetime import date
OUT = os.path.realpath(sys.argv[1]); CODE = "/root/billing-mdp"
assert not OUT.startswith(CODE) and os.path.isdir(OUT) and not os.listdir(OUT), "dossier neuf et vide hors du dépôt exigé"
os.environ.update({"SECRET_KEY": "1"*64, "COOKIE_SECURE": "0", "INVOICE_CHECK_WORDS": "", "APP_PASSWORD": "synthetic-test-password", "DB_PATH": OUT + "/timebilling.db"})
for k in ("APP_USER", "APP_PASSWORD_HASH", "QR_BILL_ENABLED", "AFFAIRES_PAIEMENTS_ENABLED"): os.environ.pop(k, None)
sys.dont_write_bytecode = True; sys.path.insert(0, CODE); sys.path.insert(0, CODE + "/outils")
from reportlab import rl_config; rl_config.invariant = 1
import app.app as m
from app import billing_rules as rules, post_billing
import generer_base_perf as g
m.DB = OUT + "/timebilling.db"; m.init(); m.APP.config["TESTING"] = True
c = m.APP.test_client(); clk = g.Horloge(rules); clk.set(date(2025, 12, 1))
assert c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code == 302
c.post("/settings", data=g.EMETTEUR)
def rajeunir():
    cn = m.connect(m.DB); cn.execute("UPDATE web_sessions SET created_at=?", (rules.utc_now_iso(),)); cn.commit(); cn.close()
clk.conn_session = rajeunir
MAND = [("Alpha", "Client Alpha", 10, "2025-11-01"), ("Beta", "Client Beta", 40, "2026-03-01"), ("Gamma", "Client Gamma", 3, "2026-08-01"),
        ("Delta", "Client Delta", 8, "2026-01-01"), ("Epsilon", "Client Epsilon", 30, "2026-09-01")]
for n, cl, od, st in MAND:
    r = c.post("/project", data={"name": f"Mandat {n} (fictif)", "rate": "1000", "day_hours": "8", "vat": "8.1", "client": cl, "start_date": st, "duration_months": "24",
        "ordered_days": str(od), "po": f"BC-{n[:3].upper()}", "project_number": f"P-{n[:3].upper()}", "billing_address": f"{cl} SA\nRue Imaginaire 1\n9999 Nulle-Part"})
    assert r.status_code == 302
cn = m.connect(m.DB); ids = {r["name"]: r["id"] for r in cn.execute("SELECT id,name FROM projects")}; cn.close()
def saisie(n, d, h):
    cn = m.connect(m.DB)
    cn.execute(f"INSERT INTO entries(id,work_date,project_id,start_time,end_time,hours,description,created_at) VALUES({post_billing.NEXT_ENTRY_ID},?,?,?,?,?,?,?)",
        (d, ids[f"Mandat {n} (fictif)"], "08:00", f"{8+h:02d}:00", float(h), "Travail fictif", d + " 18:00:00")); cn.commit(); cn.close()
def emettre(n, f, t, jours, quand, brouillon=False):
    for i in range(int(jours)): saisie(n, f"{f[:8]}{10+i:02d}", 8)
    clk.set(quand); pid = ids[f"Mandat {n} (fictif)"]
    c.post("/invoice", data={"project_id": str(pid), "period_from": f, "period_to": t, "qty": str(jours), "unit": "day"})
    cn = m.connect(m.DB); iid = cn.execute("SELECT MAX(id) FROM invoices").fetchone()[0]; cn.close()
    if brouillon: print(n, f, "brouillon"); return iid
    with c.session_transaction() as s: s.pop("_flashes", None)
    c.post(f"/issue/{iid}", data={"reliquat_treatment": "reporte"})
    cn = m.connect(m.DB); st = cn.execute("SELECT status FROM invoices WHERE id=?", (iid,)).fetchone()[0]; cn.close()
    print(n, f, st); return iid
D = date
emettre("Alpha", "2025-11-01", "2025-11-30", 2, D(2025, 12, 5))     # > 6 mois : présumée payée
emettre("Alpha", "2025-12-01", "2025-12-31", 3, D(2026, 1, 8))
emettre("Alpha", "2026-01-01", "2026-01-31", 2, D(2026, 2, 6))
emettre("Beta", "2026-03-01", "2026-03-31", 5, D(2026, 4, 6))
emettre("Beta", "2026-04-01", "2026-04-30", 4, D(2026, 5, 6))       # 6 mai : plus de 6 mois (limite 21 mai) -> présumée payée
emettre("Beta", "2026-05-01", "2026-05-31", 6, D(2026, 6, 5))       # < 6 mois, > 40 j : à confirmer + relance
emettre("Beta", "2026-06-01", "2026-06-30", 5, D(2026, 7, 6))
emettre("Beta", "2026-07-01", "2026-07-31", 4, D(2026, 8, 5))
emettre("Beta", "2026-08-01", "2026-08-31", 6, D(2026, 9, 4))
emettre("Beta", "2026-09-01", "2026-09-30", 5, D(2026, 10, 6))      # 46 j
emettre("Beta", "2026-10-01", "2026-10-31", 7, D(2026, 11, 5))      # 16 j : récente
emettre("Gamma", "2026-08-01", "2026-08-31", 5, D(2026, 9, 3))      # 5 j réalisés pour 3 j commandés : dépassement du bon de commande
emettre("Delta", "2026-01-01", "2026-01-31", 4, D(2026, 2, 5))
emettre("Delta", "2026-02-01", "2026-02-28", 4, D(2026, 3, 5))      # affaire entièrement facturée : à clôturer
emettre("Epsilon", "2026-09-01", "2026-09-30", 3, D(2026, 10, 5))
emettre("Epsilon", "2026-10-01", "2026-10-31", 3, D(2026, 11, 10), brouillon=True)
cn = m.connect(m.DB); print(cn.execute("SELECT status,COUNT(*) FROM invoices GROUP BY status").fetchall()); cn.close()
