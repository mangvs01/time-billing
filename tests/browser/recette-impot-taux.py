"""BILLING-IMPOT-TAUX — recette navigateur de l'écran « Impôt » et de la « Vue d'ensemble » (téléphone 390 px et bureau 1280 px) : aucun débordement horizontal,
message « Où trouver les taux » visible, barème officiel pas à pas, estimation d'après l'an dernier proposée puis utilisée puis annulée, saisie par les montants de l'avis,
exercice sans barème « à calculer — voir comment » depuis la vue d'ensemble.

Instance JETABLE lancée ici même (au premier plan, arrêtée à la fin) : bases temporaires, données ENTIÈREMENT INVENTÉES (scénario F4 + comptes annuels 2025 inventés),
jamais la production (8091) ni le staging (8092). Puis tests/browser/recette-impot-taux.js (Playwright) la pilote.

Usage :  HOME=/root OUT_DIR=docs/captures-impot-taux /root/venvs/rc25-test-venv/bin/python -I tests/browser/recette-impot-taux.py   (depuis la racine du dépôt)
Code de sortie 0 = tous les contrôles PASS."""
import os, shutil, subprocess, sys, tempfile, threading

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="impot-taux-")
PW = "mot-de-passe-recette-impot-taux"
for k in ("FIN_ANNEE_DB_PATH", "QR_BILL_ENABLED", "APP_PW_HASH", "APP_USER"): os.environ.pop(k, None)
os.environ.update(APP_PASSWORD=PW, SECRET_KEY="r" * 40, COOKIE_SECURE="0", FIN_ANNEE_ENABLED="1", INVOICE_CHECK_WORDS="", DB_PATH=os.path.join(TMP, "timebilling.db"))

from werkzeug.serving import make_server                                                             # noqa: E402
import app.app as m                                                                                   # noqa: E402
from app.fin_annee import schema                                                                      # noqa: E402
from app.fin_annee.importation import service as releves                                              # noqa: E402
from app.fin_annee.comptabilite import service as cs                                                  # noqa: E402
from app.fin_annee.anterieur import service as ant                                                    # noqa: E402
from app.fin_annee.grandlivre import service as gl                                                    # noqa: E402
from tests import fixtures_fin_annee as fx, fixtures_fin_annee_f2 as f2, fixtures_fin_annee_f3 as f3, fixtures_fin_annee_f4 as f4      # noqa: E402
from tests.test_fin_annee_impot_taux import ca_15_pour_cent                                         # noqa: E402


def preparer():
    """Scénario F4 (bénéfice avant impôt 2026 inventé, capital propre d'ouverture 50 000) + comptes annuels 2025 inventés (impôts 4 500 sur 30 000 avant impôts : 15 %)."""
    m.DB = os.environ["DB_PATH"]; m.init(); f2.base_facturation(m.DB); f4.base_f4(m.DB)
    fin = os.path.join(TMP, "fin-annee.db")
    schema.migrate(fin); assert releves.configurer_iban(fin, fx.IBAN_ESPACES)
    assert releves.importer(fin, f3.camt_f3()).statut == "importe"
    cs.initialiser(fin); cs.classer(fin)
    for n, v in f4.OUVERTURE.items(): assert gl.enregistrer_ouverture(fin, 2026, n, v) == "ok"
    gl.regler_cout_horaire(fin, 9000); gl.ajouter_echeance(fin, "Assurance RC fictive", "6300", "debit", 15000, "2026-11-15", "mensuelle")
    r = ant.deposer(fin, ca_15_pour_cent()); assert r["ok"], r


def main():
    preparer()
    srv = make_server("127.0.0.1", 0, m.APP, threaded=True)
    port = srv.server_port
    assert port not in (8091, 8092)
    t = threading.Thread(target=srv.serve_forever, daemon=True); t.start()
    try:
        env = dict(os.environ, BASE_URL="http://127.0.0.1:%d" % port, RECETTE_PW=PW, HOME=os.environ.get("HOME") or "/root")
        return subprocess.run(["node", os.path.join(ROOT, "tests", "browser", "recette-impot-taux.js")], env=env, cwd=ROOT, timeout=540).returncode
    finally:
        srv.shutdown(); shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
