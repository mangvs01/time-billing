"""Ajoute une saisie fictive à une base JETABLE (hors dépôt). Usage : python -I ajouter_saisie.py DOSSIER "Mandat Gamma (fictif)" 2026-11-18 8"""
import os, sqlite3, sys
sys.dont_write_bytecode = True; sys.path.insert(0, "/root/billing-mdp")
from app import post_billing
db = os.path.join(os.path.realpath(sys.argv[1]), "timebilling.db"); assert not db.startswith("/root/billing-mdp") and os.path.isfile(db)
cn = sqlite3.connect(db, timeout=30); pid = cn.execute("SELECT id FROM projects WHERE name=?", (sys.argv[2],)).fetchone()[0]; h = float(sys.argv[4]); d = sys.argv[3]
cn.execute(f"INSERT INTO entries(id,work_date,project_id,start_time,end_time,hours,description,created_at) VALUES({post_billing.NEXT_ENTRY_ID},?,?,?,?,?,?,?)",
           (d, pid, "08:00", f"{8+int(h):02d}:00", h, "Travail fictif supplémentaire", d + " 18:00:00")); cn.commit(); cn.close(); print("saisie ajoutée")
