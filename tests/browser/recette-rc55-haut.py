"""BILL-RC55-HAUT — recette navigateur : après un clic dans Fin d'année, la nouvelle page s'affiche EN HAUT, message de confirmation visible.
Retour du propriétaire sur rc54 (01/12/2026) : « ok mais quand je clic je veux que ça retourne en haut de page directement ».

Instance JETABLE lancée ici même (au premier plan, arrêtée à la fin) : bases temporaires, données ENTIÈREMENT INVENTÉES (fixtures rc54 / rc54-GL),
jamais la production (8091) ni le staging (8092). Puis tests/browser/recette-rc55-haut.js (Playwright, Chromium et WebKit) la pilote.

Usage :  HOME=/root /root/venvs/rc25-test-venv/bin/python -I tests/browser/recette-rc55-haut.py   (depuis la racine du dépôt ; OUT_DIR=… pour les captures)
Code de sortie 0 = tous les contrôles PASS."""
import os, shutil, subprocess, sys, tempfile, threading

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="rc55-haut-")
PW = "mot-de-passe-recette-rc55"
for k in ("FIN_ANNEE_DB_PATH", "QR_BILL_ENABLED", "APP_PW_HASH", "APP_USER"): os.environ.pop(k, None)
os.environ.update(APP_PASSWORD=PW, SECRET_KEY="r" * 40, COOKIE_SECURE="0", FIN_ANNEE_ENABLED="1", INVOICE_CHECK_WORDS="", DB_PATH=os.path.join(TMP, "timebilling.db"))

from werkzeug.serving import make_server                                                             # noqa: E402
import app.app as m                                                                                   # noqa: E402
from app.fin_annee import schema                                                                      # noqa: E402
from app.fin_annee.importation import service as releves                                              # noqa: E402
from app.fin_annee.comptabilite import service as cs                                                  # noqa: E402
from app.fin_annee.anterieur import service as ant                                                    # noqa: E402
from tests import fixtures_fin_annee as fx, fixtures_fin_annee_f2 as f2, fixtures_fin_annee_rc54 as f  # noqa: E402
from tests.test_fin_annee_rc54_gl import _ops_2026                                                   # noqa: E402
from tests.test_fin_annee_rc54_relecture import pdf_gl_plus                                          # noqa: E402


def preparer():
    """Une base de facturation et une base Fin d'année jetables : grand livre 2025 inventé déposé, douze relevés 2026 inventés, 60 fournisseurs nouveaux
    en janvier (la page « À classer » est longue), et la gérance classée à la main ailleurs que chez la fiduciaire chaque mois (la « Relecture » a des écarts)."""
    m.DB = os.environ["DB_PATH"]; m.init(); f2.base_facturation(m.DB)
    fin = os.path.join(TMP, "fin-annee.db")
    schema.migrate(fin); assert releves.configurer_iban(fin, fx.IBAN_ESPACES); cs.initialiser(fin)
    r = ant.deposer(fin, pdf_gl_plus()); assert r["ok"], r
    for mois in range(1, 13):
        ops = _ops_2026(mois)
        if mois == 1:
            ops += [(f.dt.date(2026, 1, 1 + k % 28), f._desc("Fournisseur Recette %02d Sàrl" % k, "Rue %d; 1201 Genève; Suisse" % k, "Ordre e-banking",
                                                             "Facture %d" % k, f.iban(100 + k)), -(1000 + 37 * k), None) for k in range(60)]
        res = releves.importer(fin, f.csv_ubs(mois, ops=ops)); assert res.statut == "importe", res.rejets
    cs.appliquer_tiers(fin); cs.classer(fin)
    import sqlite3
    c = sqlite3.connect(fin)
    try: gerance = [i for (i,) in c.execute("SELECT id FROM fin_mouvement WHERE contrepartie='Gérance Fictive SA' ORDER BY date")]
    finally: c.close()
    for i in gerance: assert cs.valider(fin, i, "6100") == "ok"                                     # choix « humain » différent de la fiduciaire (6000)


def main():
    preparer()
    srv = make_server("127.0.0.1", 0, m.APP, threaded=True)
    port = srv.server_port
    assert port not in (8091, 8092)
    t = threading.Thread(target=srv.serve_forever, daemon=True); t.start()
    try:
        env = dict(os.environ, BASE_URL="http://127.0.0.1:%d" % port, RECETTE_PW=PW, HOME=os.environ.get("HOME") or "/root")
        return subprocess.run(["node", os.path.join(ROOT, "tests", "browser", "recette-rc55-haut.js")], env=env, cwd=ROOT, timeout=540).returncode
    finally:
        srv.shutdown(); shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
