"""BILL-RC53 — captures de l'écran « Relevés UBS » à 390 et 1280 px : dépôt d'un CSV à la structure réelle (soldes vides), d'un relevé PDF, et parcours
« Associer les colonnes » (puis « Oublier »), diagnostic anonymisé. Instance de TEST jetable sur 127.0.0.1:8766, base fictive neuve par scénario, Playwright
(Node, déjà installé). Données entièrement inventées (tests/fixtures_fin_annee_rc53.py). Aucun réseau externe.
Usage : /root/venvs/rc25-test-venv/bin/python -I outils/capture_rc53_releves.py [dossier_de_sortie]"""
import os, shutil, subprocess, sys, tempfile, threading
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
sys.path.insert(0, ROOT)
sortie = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(ROOT, "docs", "rapports", "BILL-RC53-RELEVES-captures")
os.makedirs(sortie, exist_ok=True)
work = tempfile.mkdtemp(prefix="rc53-capture-")
os.environ.update({"SECRET_KEY": "0" * 64, "COOKIE_SECURE": "0", "INVOICE_CHECK_WORDS": "", "APP_PASSWORD": "synthetic-test-password", "DB_PATH": os.path.join(work, "t.db"),
                   "FIN_ANNEE_ENABLED": "1", "FIN_ANNEE_DB_PATH": os.path.join(work, "fin-annee.db")})
for k in ("APP_USER", "APP_PASSWORD_HASH", "TRUST_PROXY"): os.environ.pop(k, None)
import app.app as m
from werkzeug.serving import make_server
from tests import fixtures_fin_annee as fx
from tests import fixtures_fin_annee_rc53 as f
m.DB = os.environ["DB_PATH"]; m.init()
for nom, octets in (("export-ubs-novembre.csv", f.csv_nouveau()), ("releve-ubs-novembre.pdf", f.pdf_ubs()), ("export-autre-banque.csv", f.csv_inconnu()),
                    ("sans-titres.csv", f.csv_sans_entete())):
    open(os.path.join(work, nom), "wb").write(octets)
srv = make_server("127.0.0.1", 8766, m.APP, threaded=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = dict(os.environ, BASE="http://127.0.0.1:8766", USER_NAME=m.SEC["user"], PASS="synthetic-test-password", WORK=work, OUT=sortie, IBAN=fx.IBAN_ESPACES,
            NODE_PATH="/root/node_modules")
code = 0
try:
    for vue in ("mobile", "bureau"):
        for scenario in ("reel", "pdf", "associer"):          # base Fin d'année neuve par scénario (un PDF et un CSV de la même période s'excluent)
            os.environ["FIN_ANNEE_DB_PATH"] = os.path.join(work, "fin-annee-%s-%s.db" % (vue, scenario))
            r = subprocess.run(["node", os.path.join(ROOT, "outils", "capture_rc53_releves.js")], timeout=240,
                               env=dict(base, VUE=vue, SCENARIO=scenario, FIN_ANNEE_DB_PATH=os.environ["FIN_ANNEE_DB_PATH"]))
            code = code or r.returncode
finally:
    srv.shutdown(); shutil.rmtree(work, ignore_errors=True)
sys.exit(code)
