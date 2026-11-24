"""Captures de l'aperçu de l'import du plan de la fiduciaire (écran « Plan comptable ») (BFA-PLAN-CSV) à 390 et 1280 px, avec Playwright (Node), sur une base FICTIVE jetable (factures et relevé inventés).
Un seul processus au premier plan : serveur local (127.0.0.1, port libre) dans un fil, navigateur lancé par `node`, arrêt à la fin. Aucune donnée réelle, aucun réseau externe.
La date du jour est figée au 18/11/2026 pour que les retards soient reproductibles.
Usage : /root/venvs/rc25-test-venv/bin/python -I outils/capture_fin_annee_plan_csv.py [dossier_de_sortie]"""
import datetime, os, shutil, subprocess, sys, tempfile, threading
from unittest import mock
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
sys.path.insert(0, ROOT)
sortie = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(ROOT, "docs", "captures-fin-annee-plan-csv")
os.makedirs(sortie, exist_ok=True)
work = tempfile.mkdtemp(prefix="fin-annee-plan-csv-capture-")
os.environ.update({"SECRET_KEY": "0" * 64, "COOKIE_SECURE": "0", "INVOICE_CHECK_WORDS": "", "APP_PASSWORD": "synthetic-test-password", "DB_PATH": os.path.join(work, "t.db"),
                   "FIN_ANNEE_ENABLED": "1", "FIN_ANNEE_DB_PATH": os.path.join(work, "fin-annee.db")})
for k in ("APP_USER", "APP_PASSWORD_HASH", "TRUST_PROXY"): os.environ.pop(k, None)
import app.app as m
from werkzeug.serving import make_server
from tests import fixtures_fin_annee as fx, fixtures_fin_annee_f2 as f2, fixtures_fin_annee_f3 as f3
m.DB = os.environ["DB_PATH"]; m.init(); f2.base_facturation(m.DB)
FIX = os.path.join(ROOT, "tests", "fixtures", "plan_fictifs")
for src, dst in (("abacus-fr-windows1252-classe-type-tva-pied.csv", "abacus.csv"), ("rejet-releve-bancaire-pas-un-plan.csv", "releve.csv"), ("numeros-points-espaces-apostrophes-sous-compte.csv", "numeros.csv")):
    shutil.copy(os.path.join(FIX, src), os.path.join(work, dst))
srv = make_server("127.0.0.1", 0, m.APP, threaded=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = dict(os.environ, BASE="http://127.0.0.1:%d" % srv.server_port, USER_NAME=m.SEC["user"], PASS="synthetic-test-password", WORK=work, OUT=sortie, IBAN=fx.IBAN_ESPACES,
            NODE_PATH="/root/node_modules")
code = 0
try:
    with mock.patch("app.billing_rules.local_today", return_value=datetime.date(2026, 11, 18)):
        for vue in ("mobile", "bureau"):                 # base Fin d'année neuve pour chaque taille d'écran
            chemin = os.path.join(work, "fin-annee-%s.db" % vue); os.environ["FIN_ANNEE_DB_PATH"] = chemin
            r = subprocess.run(["node", os.path.join(ROOT, "outils", "capture_fin_annee_plan_csv.js")], env=dict(base, VUE=vue), timeout=240)
            code = code or r.returncode
finally:
    srv.shutdown(); shutil.rmtree(work, ignore_errors=True)
sys.exit(code)
