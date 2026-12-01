"""BILL-RC54-RELECTURE — captures à 390 et 1280 px de l'écran « Relecture » (écarts par défaut, tous les mouvements, après « Classer comme la fiduciaire »).
Instance de TEST jetable sur 127.0.0.1:8768, base fictive neuve par vue, Playwright (Node, déjà installé). Données entièrement inventées
(tests/test_fin_annee_rc54_relecture.py). Aucun réseau externe.
Usage : /root/venvs/rc25-test-venv/bin/python -I outils/capture_rc54_relecture.py [dossier_de_sortie]"""
import os, shutil, subprocess, sys, tempfile, threading
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
sys.path.insert(0, ROOT)
sortie = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(ROOT, "docs", "rapports", "BILL-RC54-RELECTURE-captures")
os.makedirs(sortie, exist_ok=True)
work = tempfile.mkdtemp(prefix="rc54-relecture-")
os.environ.update({"SECRET_KEY": "0" * 64, "COOKIE_SECURE": "0", "INVOICE_CHECK_WORDS": "", "APP_PASSWORD": "synthetic-test-password", "DB_PATH": os.path.join(work, "t.db"),
                   "FIN_ANNEE_ENABLED": "1", "FIN_ANNEE_DB_PATH": os.path.join(work, "fin-annee.db")})
for k in ("APP_USER", "APP_PASSWORD_HASH", "TRUST_PROXY"): os.environ.pop(k, None)
import app.app as m
from werkzeug.serving import make_server
from app.fin_annee import schema
from app.fin_annee.importation import service as releves
from app.fin_annee.comptabilite import service as cs
from app.fin_annee.anterieur import service as ant
from tests import fixtures_fin_annee as fx, fixtures_fin_annee_rc54 as f
from tests import test_fin_annee_rc54_relecture as t
m.DB = os.environ["DB_PATH"]; m.init()


def preparer(path):
    schema.migrate(path); releves.configurer_iban(path, fx.IBAN_ESPACES); cs.initialiser(path)
    releves.importer(path, f.csv_ubs(1, ops=t.ops_janvier())); releves.importer(path, f.csv_ubs(2, ops=t.ops_fevrier_ordre_groupe(), avec_ordre=False))
    cs.classer(path)
    import sqlite3
    c = sqlite3.connect(path)
    try: mid = c.execute("SELECT id FROM fin_mouvement WHERE contrepartie='Gérance Fictive SA'").fetchone()[0]
    finally: c.close()
    cs.valider(path, mid, "6100")                                    # saisie à la main différente de la fiduciaire
    ant.deposer(path, t.pdf_gl_plus()); cs.classer(path)


srv = make_server("127.0.0.1", 8768, m.APP, threaded=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = dict(os.environ, BASE="http://127.0.0.1:8768", USER_NAME=m.SEC["user"], PASS="synthetic-test-password", OUT=sortie, NODE_PATH="/root/node_modules")
code = 0
try:
    for vue in ("mobile", "bureau"):
        os.environ["FIN_ANNEE_DB_PATH"] = os.path.join(work, "fin-annee-%s.db" % vue); preparer(os.environ["FIN_ANNEE_DB_PATH"])
        r = subprocess.run(["node", os.path.join(ROOT, "outils", "capture_rc54_relecture.js")], timeout=300, env=dict(base, VUE=vue, FIN_ANNEE_DB_PATH=os.environ["FIN_ANNEE_DB_PATH"]))
        code = code or r.returncode
finally:
    srv.shutdown(); shutil.rmtree(work, ignore_errors=True)
sys.exit(code)
