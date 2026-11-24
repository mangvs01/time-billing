"""Capture du PDF « Fin d'année en une page » (BFA-PDF) : génère le PDF avec la base FICTIVE d'une année entière (tests/recette_fin_annee.py, date figée au 18.11.2026), le rend en image (pdftoppm) et vérifie
l'empreinte métier (facturation inchangée avant / après). Aucune donnée réelle, aucun réseau. Un seul processus au premier plan.
Usage : /root/venvs/rc25-test-venv/bin/python -I outils/capture_fin_annee_pdf.py [dossier_de_sortie]   (défaut : docs/captures-fin-annee-pdf)
Sortie : fin-annee-2026-en-une-page.pdf (cas complet), .png (même cas), sans-taux.pdf/.png (taux d'impôt non saisi). Code de sortie : 0 si tout passe."""
import os, shutil, sqlite3, subprocess, sys, tempfile
from unittest import mock
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
sys.path.insert(0, ROOT)
sortie = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(ROOT, "docs", "captures-fin-annee-pdf")
os.makedirs(sortie, exist_ok=True)
work = tempfile.mkdtemp(prefix="fin-annee-pdf-capture-")
os.environ.update({"SECRET_KEY": "0" * 64, "COOKIE_SECURE": "0", "INVOICE_CHECK_WORDS": "", "APP_PASSWORD": "synthetic-test-password", "DB_PATH": os.path.join(work, "t.db"),
                   "FIN_ANNEE_ENABLED": "1", "FIN_ANNEE_DB_PATH": os.path.join(work, "fin-annee.db")})
for k in ("APP_USER", "APP_PASSWORD_HASH", "TRUST_PROXY"): os.environ.pop(k, None)
import app.app as m
from tests import recette_fin_annee as rc
m.DB = os.environ["DB_PATH"]; m.init(); m.APP.config["TESTING"] = True; rc.base_facturation(m.DB)
def copie(src, dst):
    a = sqlite3.connect(src); b = sqlite3.connect(dst); a.backup(b); a.close(); b.close()
copie(m.DB, os.path.join(work, "avant.db"))
code = 0
try:
    with mock.patch("app.billing_rules.local_today", return_value=rc.AUJOURDHUI):
        c = m.APP.test_client(); assert c.post("/login", data={"username": m.SEC["user"], "password": "synthetic-test-password"}).status_code == 302
        rc.parcours(work, c, m.DB, os.environ["FIN_ANNEE_DB_PATH"], log=lambda *a: None)
        sans = os.path.join(work, "sans-taux.db"); copie(os.environ["FIN_ANNEE_DB_PATH"], sans)
        x = sqlite3.connect(sans); x.execute("DELETE FROM fin_impot_parametre"); x.commit(); x.close()
        for nom, base in (("fin-annee-2026-en-une-page", os.environ["FIN_ANNEE_DB_PATH"]), ("sans-taux", sans)):
            with mock.patch.dict(os.environ, {"FIN_ANNEE_DB_PATH": base}):
                r = c.get("/fin-annee/vue-ensemble/une-page.pdf?annee=2026")
            assert r.status_code == 200 and r.mimetype == "application/pdf", (nom, r.status_code)
            pdf = os.path.join(sortie, nom + ".pdf")
            with open(pdf, "wb") as f: f.write(r.get_data())
            subprocess.run(["pdftoppm", "-r", "110", "-png", "-singlefile", pdf, os.path.join(sortie, nom)], check=True)
            print("écrit :", nom + ".pdf", len(r.get_data()), "octets,", subprocess.run(["pdfinfo", pdf], capture_output=True, text=True).stdout.split("Pages:")[1].split()[0], "page(s)")
    copie(m.DB, os.path.join(work, "apres.db"))
    for f in ("avant.db", "apres.db"):       # mémo étranger à la facturation (rappel QR) retiré des COPIES jetables avant de comparer
        x = sqlite3.connect(os.path.join(work, f)); x.execute("DELETE FROM settings WHERE key='qr_rappel_dernier'"); x.commit(); x.close()
    r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "outils", "empreinte_metier.py"), "comparer", os.path.join(work, "avant.db"), os.path.join(work, "apres.db")], capture_output=True, text=True)
    print("Empreinte métier (facturation avant / après) :", "IDENTIQUE" if r.returncode == 0 else "DIFFÉRENTE", r.stdout.strip()[-300:]); code = r.returncode
finally:
    shutil.rmtree(work, ignore_errors=True)
sys.exit(code)
