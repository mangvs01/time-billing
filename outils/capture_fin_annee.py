"""Captures de l'écran « Relevés UBS » (BFA-F1) à 390 et 1280 px, avec Playwright (Node, déjà installé sur la machine), sur une base FICTIVE jetable.
Un seul processus au premier plan : serveur local (127.0.0.1, port libre) dans un fil, navigateur lancé par `node`, arrêt à la fin. Aucune donnée réelle, aucun réseau externe.
Usage : /root/venvs/rc25-test-venv/bin/python -I outils/capture_fin_annee.py [dossier_de_sortie]"""
import os, shutil, subprocess, sys, tempfile, threading
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
sys.path.insert(0, ROOT)
sortie = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(ROOT, "docs", "captures-fin-annee-f1")
os.makedirs(sortie, exist_ok=True)
work = tempfile.mkdtemp(prefix="fin-annee-capture-")
os.environ.update({"SECRET_KEY": "0" * 64, "COOKIE_SECURE": "0", "INVOICE_CHECK_WORDS": "", "APP_PASSWORD": "synthetic-test-password", "DB_PATH": os.path.join(work, "t.db"),
                   "FIN_ANNEE_ENABLED": "1", "FIN_ANNEE_DB_PATH": os.path.join(work, "fin-annee.db")})
for k in ("APP_USER", "APP_PASSWORD_HASH", "TRUST_PROXY"): os.environ.pop(k, None)
import app.app as m
from werkzeug.serving import make_server
from tests import fixtures_fin_annee as fx
m.DB = os.environ["DB_PATH"]; m.init()
for nom, octets in (("releve-octobre.xml", fx.camt_octobre()), ("export-octobre.csv", fx.csv_octobre("fr")), ("casse.xml", fx.camt(fx.stmt(fx.ecritures_octobre(), fx.OUVERTURE_OCTOBRE, "2026-10-01", "2026-10-31", cloture=1)))):
    open(os.path.join(work, nom), "wb").write(octets)
srv = make_server("127.0.0.1", 0, m.APP, threaded=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = dict(os.environ, BASE="http://127.0.0.1:%d" % srv.server_port, USER_NAME=m.SEC["user"], PASS="synthetic-test-password", WORK=work, OUT=sortie, IBAN=fx.IBAN_ESPACES,
            NODE_PATH="/root/node_modules")
code = 0
try:
    for vue in ("mobile", "bureau"):                 # base Fin d'année neuve pour chaque taille d'écran (sinon le 2e passage ne verrait que « déjà importé »)
        os.environ["FIN_ANNEE_DB_PATH"] = os.path.join(work, "fin-annee-%s.db" % vue)
        r = subprocess.run(["node", os.path.join(ROOT, "outils", "capture_fin_annee.js")], env=dict(base, VUE=vue, FIN_ANNEE_DB_PATH=os.environ["FIN_ANNEE_DB_PATH"]), timeout=240)
        code = code or r.returncode
finally:
    srv.shutdown(); shutil.rmtree(work, ignore_errors=True)
sys.exit(code)
