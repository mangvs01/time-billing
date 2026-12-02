"""BILL-REVENUS-ENCAISSEMENT — recette navigateur : « Catégories » (revenus à la date d'encaissement) et « Factures à arbitrer » (avant / après choix).

Instance JETABLE lancée ici même (au premier plan, arrêtée à la fin) : bases temporaires, données ENTIÈREMENT INVENTÉES (tests/fixtures_fin_annee_categories.py, trois ans),
jamais la production (8091) ni le staging (8092). Puis tests/browser/recette-revenus-encaissement.js (Playwright, un seul Chromium) la pilote : bureau 1280 px en thème sombre
(thème par défaut de l'application) et en thème clair, puis téléphone 390 px.

Usage :  flock /tmp/chromium.lock env HOME=/root OUT_DIR=docs/rapports/BILL-REVENUS-ENCAISSEMENT-captures /root/venvs/rc25-test-venv/bin/python -I tests/browser/recette-revenus-encaissement.py
Code de sortie 0 = tous les contrôles PASS."""
import os, shutil, subprocess, sys, tempfile, threading
from datetime import date
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="revenus-encaissement-")
PW = "mot-de-passe-recette-encaissement"
for k in ("FIN_ANNEE_DB_PATH", "QR_BILL_ENABLED", "APP_PW_HASH", "APP_USER"): os.environ.pop(k, None)
os.environ.update(APP_PASSWORD=PW, SECRET_KEY="r" * 40, COOKIE_SECURE="0", FIN_ANNEE_ENABLED="1", INVOICE_CHECK_WORDS="", DB_PATH=os.path.join(TMP, "timebilling.db"))

from werkzeug.serving import make_server                                                             # noqa: E402
import app.app as m                                                                                   # noqa: E402
from app.fin_annee import schema                                                                      # noqa: E402
from tests import fixtures_fin_annee_categories as jeu                                                # noqa: E402


def preparer():
    m.DB = os.environ["DB_PATH"]; m.init()
    fin = os.path.join(TMP, "fin-annee.db")
    schema.migrate(fin); jeu.construire(m.DB, fin)


def main():
    preparer()
    jour = mock.patch("app.billing_rules.local_today", return_value=date(2026, 11, 18)); jour.start()          # « aujourd'hui » figé : 18.11.2026 (comme le jeu)
    srv = make_server("127.0.0.1", 0, m.APP, threaded=True)
    port = srv.server_port
    assert port not in (8091, 8092)
    t = threading.Thread(target=srv.serve_forever, daemon=True); t.start()
    try:
        env = dict(os.environ, BASE_URL="http://127.0.0.1:%d" % port, RECETTE_PW=PW, HOME=os.environ.get("HOME") or "/root")
        return subprocess.run(["node", os.path.join(ROOT, "tests", "browser", "recette-revenus-encaissement.js")], env=env, cwd=ROOT, timeout=540).returncode
    finally:
        srv.shutdown(); jour.stop(); shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
