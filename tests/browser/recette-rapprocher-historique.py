"""BILL-RAPPROCHER-HISTORIQUE — recette navigateur : factures historiques proposées dans « Paiements et factures », alerte « semble déjà payée » explicite avec
« Ce n'est pas elle », premier relevé « c'est normal », seuil de TVA « volontaire ». Retour du propriétaire du 02/12/2026.

Instance JETABLE lancée ici même (au premier plan, arrêtée à la fin) : bases temporaires, données ENTIÈREMENT INVENTÉES (jeu de tests/test_fin_annee_rapprocher_historique.py),
jamais la production (8091) ni le staging (8092). Puis tests/browser/recette-rapprocher-historique.js (Playwright, un seul Chromium) la pilote, bureau (1280 px) puis téléphone (390 px).

Usage :  flock /tmp/chromium.lock env HOME=/root OUT_DIR=docs/rapports/BILL-RAPPROCHER-HISTORIQUE-captures /root/venvs/rc25-test-venv/bin/python -I tests/browser/recette-rapprocher-historique.py
Code de sortie 0 = tous les contrôles PASS."""
import os, shutil, sqlite3, subprocess, sys, tempfile, threading

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="rapprocher-historique-")
PW = "mot-de-passe-recette-historique"
for k in ("FIN_ANNEE_DB_PATH", "QR_BILL_ENABLED", "APP_PW_HASH", "APP_USER"): os.environ.pop(k, None)
os.environ.update(APP_PASSWORD=PW, SECRET_KEY="r" * 40, COOKIE_SECURE="0", FIN_ANNEE_ENABLED="1", INVOICE_CHECK_WORDS="", DB_PATH=os.path.join(TMP, "timebilling.db"))

from werkzeug.serving import make_server                                                             # noqa: E402
import app.app as m                                                                                   # noqa: E402
from app.fin_annee import schema                                                                      # noqa: E402
from app.fin_annee.importation import service as releves                                              # noqa: E402
from app.fin_annee.comptabilite import service as cs                                                  # noqa: E402
from app.fin_annee.impot import donnees as dfisc                                                      # noqa: E402
from decimal import Decimal                                                                           # noqa: E402
from tests import fixtures_fin_annee as fx                                                            # noqa: E402
from tests import test_fin_annee_rapprocher_historique as jeu                                         # noqa: E402


def preparer():
    m.DB = os.environ["DB_PATH"]; m.init(); jeu.base_facturation(m.DB)
    # une grosse facture historique inventée (80 % du seuil de TVA LU dans le fichier de données fiscales) : le chiffre d'affaires dépasse 80 % du seuil -> alerte TVA avec son bouton
    gros = dfisc.decimal(dfisc.lire(), "tva.seuil_chiffre_affaires") * Decimal("0.80")
    c = sqlite3.connect(m.DB)
    try:
        c.execute("""INSERT INTO historical_invoices(id,project_id,source_file,source_sheet,source_cell,invoice_date,qty_days,amount_ht,basis,status,created_at,validated_at,validated_by)
                     VALUES(7,3,'SUIVI-INVENTE.xlsx','Feuille','A7','2026-10-01',NULL,?,'amount','validated','2026-10-01','2026-10-01','admin')""", (float(gros),)); c.commit()
    finally: c.close()
    fin = os.path.join(TMP, "fin-annee.db")
    schema.migrate(fin); assert releves.configurer_iban(fin, fx.IBAN_ESPACES); cs.initialiser(fin)
    assert releves.importer(fin, jeu.camt()).statut == "importe"
    c = sqlite3.connect(fin)
    try: ids = {r: c.execute("SELECT id FROM fin_mouvement WHERE ref_banque=?", (r,)).fetchone()[0] for r in ("H-P1", "H-P2", "H-PN")}
    finally: c.close()
    return ids


def main():
    ids = preparer()
    srv = make_server("127.0.0.1", 0, m.APP, threaded=True)
    port = srv.server_port
    assert port not in (8091, 8092)
    t = threading.Thread(target=srv.serve_forever, daemon=True); t.start()
    try:
        env = dict(os.environ, BASE_URL="http://127.0.0.1:%d" % port, RECETTE_PW=PW, HOME=os.environ.get("HOME") or "/root",
                   P1_ID=str(ids["H-P1"]), P2_ID=str(ids["H-P2"]), PN_ID=str(ids["H-PN"]))
        return subprocess.run(["node", os.path.join(ROOT, "tests", "browser", "recette-rapprocher-historique.js")], env=env, cwd=ROOT, timeout=540).returncode
    finally:
        srv.shutdown(); shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
