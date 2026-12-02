"""BILL-SIMU-PREREMPLI — captures de la fiche « Salaire ou dividende » préremplie (écran « Et si ? ») à 390 et 1280 px, avec Playwright (Node, un seul Chromium), sur une base FICTIVE
jetable : factures, relevé et grand livre 2025 INVENTÉS (tests/test_fin_annee_simu_prerempli.py, grand livre A). Serveur local (127.0.0.1, port libre) dans un fil, arrêt à la fin.
Aucune donnée réelle, aucun réseau externe. Date du jour figée au 18/11/2026.
Usage : flock /tmp/chromium.lock /root/venvs/rc25-test-venv/bin/python -I outils/capture_simu_prerempli.py [dossier_de_sortie]"""
import datetime, json, os, shutil, subprocess, sys, tempfile, threading
from unittest import mock
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
sys.path.insert(0, ROOT)
sortie = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(ROOT, "docs", "rapports", "BILL-SIMU-PREREMPLI-captures")
os.makedirs(sortie, exist_ok=True)
work = tempfile.mkdtemp(prefix="simu-prerempli-capture-")
os.environ.update({"SECRET_KEY": "0" * 64, "COOKIE_SECURE": "0", "INVOICE_CHECK_WORDS": "", "APP_PASSWORD": "synthetic-test-password", "DB_PATH": os.path.join(work, "t.db"),
                   "FIN_ANNEE_ENABLED": "1", "FIN_ANNEE_DB_PATH": os.path.join(work, "fin-annee.db")})
for k in ("APP_USER", "APP_PASSWORD_HASH", "TRUST_PROXY"): os.environ.pop(k, None)
import app.app as m
from werkzeug.serving import make_server
from tests import fixtures_fin_annee as fx, fixtures_fin_annee_f2 as f2, fixtures_fin_annee_f3 as f3, fixtures_fin_annee_f4 as f4
from tests.test_fin_annee_simu_prerempli import GL_A, pdf_gl
m.DB = os.environ["DB_PATH"]; m.init(); f2.base_facturation(m.DB); f4.base_f4(m.DB)
open(os.path.join(work, "releve.xml"), "wb").write(f3.camt_f3())
open(os.path.join(work, "grand-livre-2025-fictif.pdf"), "wb").write(pdf_gl(GL_A))
srv = make_server("127.0.0.1", 0, m.APP, threaded=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = dict(os.environ, BASE="http://127.0.0.1:%d" % srv.server_port, USER_NAME=m.SEC["user"], PASS="synthetic-test-password", WORK=work, OUT=sortie, IBAN=fx.IBAN_ESPACES,
            OUVERTURE=json.dumps({n: "%d.%02d" % (v // 100, v % 100) for n, v in f4.OUVERTURE.items()}), NODE_PATH="/root/node_modules")
code = 0
try:
    with mock.patch("app.billing_rules.local_today", return_value=datetime.date(2026, 11, 18)):
        for vue in ("bureau", "mobile"):                 # base Fin d'année neuve pour chaque taille d'écran
            os.environ["FIN_ANNEE_DB_PATH"] = os.path.join(work, "fin-annee-%s.db" % vue)
            r = subprocess.run(["node", os.path.join(ROOT, "outils", "capture_simu_prerempli.js")], env=dict(base, VUE=vue), timeout=300)
            code = code or r.returncode
finally:
    srv.shutdown(); shutil.rmtree(work, ignore_errors=True)
sys.exit(code)
