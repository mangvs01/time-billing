"""BILL-ALERTES-QUITTANCER — recette navigateur : « Vu, ne plus afficher » sur les alertes « À regarder » du grand livre, ligne repliée « Alertes quittancées (N) »
avec la date et « Réafficher ». Retour du propriétaire du 02/12/2026 (« on ne peut pas quittancer ces messages »).

Instance JETABLE lancée ici même (au premier plan, arrêtée à la fin) : bases temporaires, données ENTIÈREMENT INVENTÉES (jeu de tests/test_fin_annee_rapprocher_historique.py + une facture avec TVA et une facture ancienne),
jamais la production (8091) ni le staging (8092). Puis tests/browser/recette-alertes-quittancer.js (Playwright, un seul Chromium) la pilote, bureau (1280 px) puis téléphone (390 px).

Usage :  flock /tmp/chromium.lock env HOME=/root OUT_DIR=docs/rapports/BILL-ALERTES-QUITTANCER-captures /root/venvs/rc25-test-venv/bin/python -I tests/browser/recette-alertes-quittancer.py
Code de sortie 0 = tous les contrôles PASS."""
import os, shutil, sqlite3, subprocess, sys, tempfile, threading

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="alertes-quittancer-")
PW = "mot-de-passe-recette-quittancer"
for k in ("FIN_ANNEE_DB_PATH", "QR_BILL_ENABLED", "APP_PW_HASH", "APP_USER"): os.environ.pop(k, None)
os.environ.update(APP_PASSWORD=PW, SECRET_KEY="r" * 40, COOKIE_SECURE="0", FIN_ANNEE_ENABLED="1", INVOICE_CHECK_WORDS="", DB_PATH=os.path.join(TMP, "timebilling.db"))

from werkzeug.serving import make_server                                                             # noqa: E402
import app.app as m                                                                                   # noqa: E402
from app.fin_annee import schema                                                                      # noqa: E402
from app.fin_annee.importation import service as releves                                              # noqa: E402
from app.fin_annee.comptabilite import service as cs                                                  # noqa: E402
from app.fin_annee.impot import donnees as dfisc                                                      # noqa: E402
from tests import fixtures_fin_annee as fx                                                            # noqa: E402
from tests import test_fin_annee_rapprocher_historique as jeu                                         # noqa: E402


def preparer():
    m.DB = os.environ["DB_PATH"]; m.init(); jeu.base_facturation(m.DB)
    c = sqlite3.connect(m.DB)
    try:          # une facture inventée avec TVA (alerte « TVA ») et une facture inventée échue avant le premier relevé (alerte « factures anciennes »)
        for iid, numero, jour, tarif, tva in ((20, "2026-20", "2026-06-10", 1000, 8.1), (30, "2025-30", "2025-10-01", 700, 0)):
            c.execute("INSERT INTO invoices(id,number,project_id,period_from,period_to,qty,unit,unit_rate,vat,status,issued_at,invoice_date) VALUES(?,?,3,?,?,1,'day',?,?,'issued',?,?)",
                      (iid, numero, jour, jour, tarif, tva, jour + "T08:00:00Z", jour))
        c.commit()
    finally: c.close()
    fin = os.path.join(TMP, "fin-annee.db")
    schema.migrate(fin); assert releves.configurer_iban(fin, fx.IBAN_ESPACES); cs.initialiser(fin)
    assert releves.importer(fin, jeu.camt()).statut == "importe"


def main():
    preparer()
    srv = make_server("127.0.0.1", 0, m.APP, threaded=True)
    port = srv.server_port
    assert port not in (8091, 8092)
    t = threading.Thread(target=srv.serve_forever, daemon=True); t.start()
    try:
        env = dict(os.environ, BASE_URL="http://127.0.0.1:%d" % port, RECETTE_PW=PW, HOME=os.environ.get("HOME") or "/root")
        return subprocess.run(["node", os.path.join(ROOT, "tests", "browser", "recette-alertes-quittancer.js")], env=env, cwd=ROOT, timeout=540).returncode
    finally:
        srv.shutdown(); shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
