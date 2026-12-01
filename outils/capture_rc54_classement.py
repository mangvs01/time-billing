"""BILL-RC54 — captures à 390 et 1280 px : page « À classer » (un formulaire, « Valider la page »), relevé suivant classé seul, filtre « tous », « Tiers et règles »,
ordre groupé découpé en factures, « Bilan de l'an dernier » et comparaison du grand livre. Instance de TEST jetable sur 127.0.0.1:8767, base fictive neuve par vue,
Playwright (Node, déjà installé). Données entièrement inventées (tests/fixtures_fin_annee_rc54.py). Aucun réseau externe.
Usage : /root/venvs/rc25-test-venv/bin/python -I outils/capture_rc54_classement.py [dossier_de_sortie]"""
import os, shutil, subprocess, sys, tempfile, threading
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
sys.path.insert(0, ROOT)
sortie = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(ROOT, "docs", "rapports", "BILL-RC54-CLASSEMENT-captures")
os.makedirs(sortie, exist_ok=True)
work = tempfile.mkdtemp(prefix="rc54-capture-")
os.environ.update({"SECRET_KEY": "0" * 64, "COOKIE_SECURE": "0", "INVOICE_CHECK_WORDS": "", "APP_PASSWORD": "synthetic-test-password", "DB_PATH": os.path.join(work, "t.db"),
                   "FIN_ANNEE_ENABLED": "1", "FIN_ANNEE_DB_PATH": os.path.join(work, "fin-annee.db")})
for k in ("APP_USER", "APP_PASSWORD_HASH", "TRUST_PROXY"): os.environ.pop(k, None)
import app.app as m
from werkzeug.serving import make_server
from tests import fixtures_fin_annee as fx
from tests import fixtures_fin_annee_rc54 as f
m.DB = os.environ["DB_PATH"]; m.init()
for nom, octets in (("ubs-septembre.csv", f.csv_ubs(9)), ("ubs-octobre.csv", f.csv_ubs(10)), ("comptes-annuels-2025.pdf", f.pdf_comptes_annuels()),
                    ("grand-livre-2025.pdf", f.pdf_grand_livre())):
    open(os.path.join(work, nom), "wb").write(octets)
srv = make_server("127.0.0.1", 8767, m.APP, threaded=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = dict(os.environ, BASE="http://127.0.0.1:8767", USER_NAME=m.SEC["user"], PASS="synthetic-test-password", WORK=work, OUT=sortie, IBAN=fx.IBAN_ESPACES,
            NODE_PATH="/root/node_modules")
code = 0
try:
    for vue in ("mobile", "bureau"):
        os.environ["FIN_ANNEE_DB_PATH"] = os.path.join(work, "fin-annee-%s.db" % vue)
        r = subprocess.run(["node", os.path.join(ROOT, "outils", "capture_rc54_classement.js")], timeout=300, env=dict(base, VUE=vue, FIN_ANNEE_DB_PATH=os.environ["FIN_ANNEE_DB_PATH"]))
        code = code or r.returncode
finally:
    srv.shutdown(); shutil.rmtree(work, ignore_errors=True)
sys.exit(code)
