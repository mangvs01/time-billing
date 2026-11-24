"""Contrôle et captures de l'aide contextuelle « À quoi sert cet écran ? » (BFA-AIDE) sur chaque écran Fin d'année, à 390 et 1280 px, en clair et en sombre, avec Playwright (Node) et axe-core local.
Base FICTIVE d'une année entière (tests/recette_fin_annee.py) ; date figée. Un seul processus au premier plan : serveur local (127.0.0.1, port libre) dans un fil, navigateur lancé par `node`.
Vérifie aussi que la facturation n'a pas bougé (empreinte métier avant / après). Aucune donnée réelle, aucun réseau externe.
Usage : /root/venvs/rc25-test-venv/bin/python -I outils/capture_fin_annee_aide.py [dossier_de_sortie]   (défaut : docs/captures-fin-annee-aide)
Code de sortie : 0 si tous les contrôles passent, 1 sinon."""
import json, os, shutil, sqlite3, subprocess, sys, tempfile, threading
from unittest import mock
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
sys.path.insert(0, ROOT)
sortie = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(ROOT, "docs", "captures-fin-annee-aide")
os.makedirs(sortie, exist_ok=True)
AXE = os.environ.get("AXE_JS", "/opt/chess-academy/wt-ch-e2e/node_modules/axe-core/axe.min.js")
assert os.path.exists(AXE), "axe-core introuvable : " + AXE
work = tempfile.mkdtemp(prefix="fin-annee-aide-capture-")
os.environ.update({"SECRET_KEY": "0" * 64, "COOKIE_SECURE": "0", "INVOICE_CHECK_WORDS": "", "APP_PASSWORD": "synthetic-test-password", "DB_PATH": os.path.join(work, "t.db"),
                   "FIN_ANNEE_ENABLED": "1", "FIN_ANNEE_DB_PATH": os.path.join(work, "fin-annee.db")})
for k in ("APP_USER", "APP_PASSWORD_HASH", "TRUST_PROXY"): os.environ.pop(k, None)
import app.app as m
from werkzeug.serving import make_server
from tests import recette_fin_annee as rc
shutil.copy(os.path.join(ROOT, "tests", "fixtures", "plan_fictifs", "abacus-fr-windows1252-classe-type-tva-pied.csv"), os.path.join(work, "abacus.csv"))
m.DB = os.environ["DB_PATH"]; m.init(); m.APP.config["TESTING"] = True; rc.base_facturation(m.DB)
def copie(src, dst):
    a = sqlite3.connect(src); b = sqlite3.connect(dst); a.backup(b); a.close(); b.close()
copie(m.DB, os.path.join(work, "avant.db"))
QA = "?annee=2026"
PAGES = [["ensemble", "Vue d'ensemble", "/fin-annee/vue-ensemble" + QA, None], ["releves", "Relevés UBS", "/fin-annee", None], ["paiements", "Paiements et factures", "/fin-annee/paiements", None],
         ["comptes", "Plan comptable", "/fin-annee/comptes", None], ["apercu", "Plan de la fiduciaire (aperçu)", "/fin-annee/comptes", "plan-apercu"], ["grand_livre", "Grand livre", "/fin-annee/grand-livre" + QA, None],
         ["impot", "Impôt", "/fin-annee/impot" + QA, None], ["tresorerie", "Trésorerie", "/fin-annee/tresorerie", None], ["et_si", "Et si ?", "/fin-annee/et-si" + QA, None]]
code = 0
try:
    with mock.patch("app.billing_rules.local_today", return_value=rc.AUJOURDHUI):
        c = m.APP.test_client(); assert c.post("/login", data={"username": m.SEC["user"], "password": "synthetic-test-password"}).status_code == 302
        rc.parcours(work, c, m.DB, os.environ["FIN_ANNEE_DB_PATH"], log=lambda *a: None)
        srv = make_server("127.0.0.1", 0, m.APP, threaded=True); threading.Thread(target=srv.serve_forever, daemon=True).start()
        env = dict(os.environ, BASE="http://127.0.0.1:%d" % srv.server_port, USER_NAME=m.SEC["user"], PASS="synthetic-test-password", WORK=work, OUT=sortie, AXE_JS=AXE, PAGES=json.dumps(PAGES), NODE_PATH="/root/node_modules")
        try: code = subprocess.run(["node", os.path.join(ROOT, "outils", "capture_fin_annee_aide.js")], env=env, timeout=580).returncode
        finally: srv.shutdown()
    copie(m.DB, os.path.join(work, "apres.db"))
    for f in ("avant.db", "apres.db"):       # la connexion note seule l'heure du dernier rappel QR (mémo étranger à la facturation) : retiré des COPIES jetables avant de comparer
        x = sqlite3.connect(os.path.join(work, f)); x.execute("DELETE FROM settings WHERE key='qr_rappel_dernier'"); x.commit(); x.close()
    r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "outils", "empreinte_metier.py"), "comparer", os.path.join(work, "avant.db"), os.path.join(work, "apres.db")], capture_output=True, text=True)
    print("Empreinte métier (facturation avant / après) :", "IDENTIQUE" if r.returncode == 0 else "DIFFÉRENTE", r.stdout.strip()[-300:]); code = code or r.returncode
finally:
    shutil.rmtree(work, ignore_errors=True)
sys.exit(code)
