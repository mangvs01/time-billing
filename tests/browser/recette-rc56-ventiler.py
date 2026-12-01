"""BILL-RC56-VENTILER — recette navigateur : redéposer les relevés CSV déjà importés découpe les ordres groupés restés entiers et classe chaque facture.
Plainte du propriétaire (01/12/2026) : « ventiler ne marche pas dans billing, il faut que tu identifies les différentes transactions et les classe ».

Instance JETABLE lancée ici même (au premier plan, arrêtée à la fin) : bases temporaires, données ENTIÈREMENT INVENTÉES (tests/fixtures_fin_annee_rc56.py), jamais la
production (8091) ni le staging (8092). État préparé = celui de la production : septembre et octobre importés AVANT la lecture des lignes « Sous-montant » (rc53),
novembre importé normalement et deux factures classées à la main (Delta en sous-traitance, Anna en salaire : règles apprises). Puis
tests/browser/recette-rc56-ventiler.js (Playwright, Chromium) la pilote, bureau puis téléphone (390 px).

Usage :  HOME=/root /root/venvs/rc25-test-venv/bin/python -I tests/browser/recette-rc56-ventiler.py   (depuis la racine du dépôt ; OUT_DIR=… pour les captures)
Code de sortie 0 = tous les contrôles PASS."""
import os, shutil, sqlite3, subprocess, sys, tempfile, threading

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="rc56-ventiler-")
PW = "mot-de-passe-recette-rc56"
for k in ("FIN_ANNEE_DB_PATH", "QR_BILL_ENABLED", "APP_PW_HASH", "APP_USER"): os.environ.pop(k, None)
os.environ.update(APP_PASSWORD=PW, SECRET_KEY="r" * 40, COOKIE_SECURE="0", FIN_ANNEE_ENABLED="1", INVOICE_CHECK_WORDS="", DB_PATH=os.path.join(TMP, "timebilling.db"))

from werkzeug.serving import make_server                                                             # noqa: E402
import app.app as m                                                                                   # noqa: E402
from app.fin_annee import schema                                                                      # noqa: E402
from app.fin_annee.importation import service as releves                                              # noqa: E402
from app.fin_annee.comptabilite import service as cs                                                  # noqa: E402
from tests import fixtures_fin_annee as fx, fixtures_fin_annee_f2 as f2, fixtures_fin_annee_rc56 as f  # noqa: E402


def preparer():
    m.DB = os.environ["DB_PATH"]; m.init(); f2.base_facturation(m.DB)
    fin = os.path.join(TMP, "fin-annee.db")
    schema.migrate(fin); assert releves.configurer_iban(fin, fx.IBAN_ESPACES); cs.initialiser(fin)
    fichiers = []
    for mois, nom in ((9, "releve-ubs-2026-09.csv"), (10, "releve-ubs-2026-10.csv")):
        octets = f.csv_ubs(mois)
        assert releves.importer(fin, octets).statut == "importe"
        chemin = os.path.join(TMP, nom)
        with open(chemin, "wb") as fh: fh.write(octets)
        fichiers.append(chemin)
    schema.retour_v8(fin); schema.migrate(fin); cs.initialiser(fin)                                 # = base de production : ordres groupés d'un seul tenant
    assert releves.importer(fin, f.csv_ubs(11)).statut == "importe"                                 # novembre (rc54+) : découpé à l'import
    c = sqlite3.connect(fin)
    try:
        delta = c.execute("SELECT id FROM fin_mouvement WHERE contrepartie='Fournisseur Delta Sàrl' AND date LIKE '2026-11%'").fetchone()[0]
        anna = c.execute("SELECT id FROM fin_mouvement WHERE contrepartie='Anna Fictive' AND date LIKE '2026-11%'").fetchone()[0]
        ordre = c.execute("SELECT id FROM fin_mouvement WHERE libelle LIKE 'Ordre groupé%' AND date='2026-09-15'").fetchone()[0]
        salaires = c.execute("SELECT id FROM fin_mouvement WHERE libelle LIKE 'Ordre groupé%' AND date='2026-09-25'").fetchone()[0]
    finally: c.close()
    assert cs.valider(fin, delta, "4400", apprendre=True) == "ok" and cs.valider(fin, anna, "5000", apprendre=True) == "ok"
    assert releves.ordres_entiers(fin)["csv"] == 4
    return fichiers, ordre, salaires


def main():
    fichiers, ordre, salaires = preparer()
    srv = make_server("127.0.0.1", 0, m.APP, threaded=True)
    port = srv.server_port
    assert port not in (8091, 8092)
    t = threading.Thread(target=srv.serve_forever, daemon=True); t.start()
    try:
        env = dict(os.environ, BASE_URL="http://127.0.0.1:%d" % port, RECETTE_PW=PW, HOME=os.environ.get("HOME") or "/root",
                   FICHIERS="|".join(fichiers), ORDRE_ID=str(ordre), SALAIRES_ID=str(salaires))
        return subprocess.run(["node", os.path.join(ROOT, "tests", "browser", "recette-rc56-ventiler.js")], env=env, cwd=ROOT, timeout=540).returncode
    finally:
        srv.shutdown(); shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
