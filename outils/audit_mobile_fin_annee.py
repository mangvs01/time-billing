"""Audit « téléphone et accessibilité » (BFA-MOBILE) de tous les écrans « Fin d'année » sur la copie FICTIVE d'une année entière (tests/recette_fin_annee.py) :
débordement horizontal à 390 px, cibles tactiles >= 44 px, axe-core (critique / sérieux), contraste en clair et en sombre, en-têtes de tableaux, alignement des chiffres, captures 390 / 1280 px.
Deux états de la base fictive : « étape » (relevé importé, rapprochement automatique, classement par règles : il reste des propositions et des mouvements à valider, donc des boutons)
et « final » (parcours complet de la recette). Un seul processus au premier plan, serveur local (127.0.0.1, port libre) dans un fil, navigateur lancé par `node`. Aucune donnée réelle, aucun réseau.
Usage : /root/venvs/rc25-test-venv/bin/python -I outils/audit_mobile_fin_annee.py DOSSIER_DE_SORTIE
Variable AXE_JS : chemin d'un axe.min.js local (défaut : copie d'axe-core 4.14 du poste). Code de sortie : 0 si tous les critères sont tenus, 1 sinon."""
import datetime, json, os, shutil, subprocess, sys, tempfile, threading
from unittest import mock
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
sys.path.insert(0, ROOT)
if len(sys.argv) < 2: sys.exit(__doc__)
sortie = os.path.abspath(sys.argv[1]); os.makedirs(sortie, exist_ok=True)
AXE = os.environ.get("AXE_JS", "/opt/chess-academy/wt-ch-e2e/node_modules/axe-core/axe.min.js")
assert os.path.exists(AXE), "axe-core introuvable : " + AXE
work = tempfile.mkdtemp(prefix="fin-annee-mobile-audit-")
os.environ.update({"SECRET_KEY": "0" * 64, "COOKIE_SECURE": "0", "INVOICE_CHECK_WORDS": "", "APP_PASSWORD": "synthetic-test-password", "DB_PATH": os.path.join(work, "t.db"),
                   "FIN_ANNEE_ENABLED": "1", "FIN_ANNEE_DB_PATH": os.path.join(work, "fin-etape.db")})
for k in ("APP_USER", "APP_PASSWORD_HASH", "TRUST_PROXY"): os.environ.pop(k, None)
import app.app as m
from werkzeug.serving import make_server
from tests import recette_fin_annee as rc, fixtures_fin_annee as fx

FIX = os.path.join(ROOT, "tests", "fixtures", "plan_fictifs")
shutil.copy(os.path.join(FIX, "abacus-fr-windows1252-classe-type-tva-pied.csv"), os.path.join(work, "abacus.csv"))
m.DB = os.environ["DB_PATH"]; m.init(); m.APP.config["TESTING"] = True; rc.base_facturation(m.DB)
import sqlite3
def copie(src, dst):
    a = sqlite3.connect(src); b = sqlite3.connect(dst); a.backup(b); a.close(); b.close()
copie(m.DB, os.path.join(work, "facturation-avant.db"))                  # empreinte métier : la facturation ne doit pas bouger pendant l'audit
c = m.APP.test_client(); assert c.post("/login", data={"username": m.SEC["user"], "password": "synthetic-test-password"}).status_code == 302
QA = "?annee=2026"
PAGES_ETAPE = [("1b-vue-ensemble-etape", "/fin-annee/vue-ensemble" + QA, None), ("2b-releves-etape", "/fin-annee", None), ("3b-paiements-etape", "/fin-annee/paiements", None),
               ("4b-plan-comptable-etape", "/fin-annee/comptes", "ouvrir-details"), ("4c-plan-apercu", "/fin-annee/comptes", "plan-apercu")]
PAGES_FINAL = [("1-vue-ensemble", "/fin-annee/vue-ensemble" + QA, None), ("2-releves", "/fin-annee", "ouvrir-details"), ("3-paiements", "/fin-annee/paiements", "ouvrir-details"),
               ("4-plan-comptable", "/fin-annee/comptes", "ouvrir-details"), ("5-grand-livre", "/fin-annee/grand-livre" + QA, "ouvrir-details"), ("6-impot", "/fin-annee/impot" + QA, "ouvrir-details"),
               ("7-tresorerie", "/fin-annee/tresorerie", "ouvrir-details"), ("8-et-si", "/fin-annee/et-si" + QA, "ouvrir-details"),
               ("8b-et-si-achat", "/fin-annee/et-si" + QA, "et-si-achat")]       # BFA-RECETTE2 : depuis F9 le calcul passe par le formulaire (POST) ; l'ancienne adresse avec « &calculer=1&prix=… » est ignorée et ne montrait que le formulaire vide
code = 0
try:
    with mock.patch("app.billing_rules.local_today", return_value=rc.AUJOURDHUI):
        # état « étape » : import + rapprochement automatique + classement par règles, rien de plus
        def post(url, **data):
            r = c.post(url, data=data); assert r.status_code in (200, 302), (url, r.status_code); return r
        post("/fin-annee/releves/compte", iban=fx.IBAN_ESPACES)
        chemin = os.path.join(work, "releve-fictif.xml"); open(chemin, "wb").write(rc.camt())
        with open(chemin, "rb") as f: r = c.post("/fin-annee/releves/importer", data={"releve": (f, "releve-fictif.xml")}, content_type="multipart/form-data")
        assert r.status_code == 200, "import refusé"; os.remove(chemin)
        post("/fin-annee/paiements/auto"); post("/fin-annee/comptes/classer")
        srv = make_server("127.0.0.1", 0, m.APP, threaded=True); threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = dict(os.environ, BASE="http://127.0.0.1:%d" % srv.server_port, USER_NAME=m.SEC["user"], PASS="synthetic-test-password", WORK=work, AXE_JS=AXE, NODE_PATH="/root/node_modules")
        def lancer(pages, dossier):
            os.makedirs(dossier, exist_ok=True)
            r = subprocess.run(["node", os.path.join(ROOT, "outils", "audit_mobile_fin_annee.js")], env=dict(base, PAGES=json.dumps(pages), OUT=dossier, TOUTES_CAPTURES=os.environ.get("TOUTES_CAPTURES", "0")), timeout=580)
            return r.returncode
        try:
            code = lancer(PAGES_ETAPE, os.path.join(work, "etape"))
            # état « final » : parcours complet de la recette sur une base Fin d'année neuve
            os.environ["FIN_ANNEE_DB_PATH"] = os.path.join(work, "fin-final.db")
            c2 = m.APP.test_client(); assert c2.post("/login", data={"username": m.SEC["user"], "password": "synthetic-test-password"}).status_code == 302
            rc.parcours(work, c2, m.DB, os.environ["FIN_ANNEE_DB_PATH"], log=lambda *a: None)
            code = code or lancer(PAGES_FINAL, os.path.join(work, "final"))
        finally: srv.shutdown()
        copie(m.DB, os.path.join(work, "facturation-apres.db"))
        # la connexion (page d'accueil) note seule l'heure du dernier rappel QR-facture : mémo propre à l'application, étranger à la facturation ; retiré de la COPIE jetable avant de comparer
        _x = sqlite3.connect(os.path.join(work, "facturation-apres.db")); _x.execute("DELETE FROM settings WHERE key='qr_rappel_dernier'"); _x.commit(); _x.close()
        _x = sqlite3.connect(os.path.join(work, "facturation-avant.db")); _x.execute("DELETE FROM settings WHERE key='qr_rappel_dernier'"); _x.commit(); _x.close()
        r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "outils", "empreinte_metier.py"), "comparer", os.path.join(work, "facturation-avant.db"), os.path.join(work, "facturation-apres.db")], capture_output=True, text=True)
        print("Empreinte métier (facturation avant / après l'audit) :", "IDENTIQUE" if r.returncode == 0 else "DIFFÉRENTE", r.stdout.strip()[-300:]); code = code or r.returncode
        if r.returncode:
            ks = lambda f: {k for (k,) in sqlite3.connect(os.path.join(work, f)).execute("SELECT key FROM settings")}
            print("Réglages apparus :", sorted(ks("facturation-apres.db") - ks("facturation-avant.db")))
        bilan = []
        for d in ("etape", "final"):
            if not os.path.isdir(os.path.join(work, d)): continue
            for f in os.listdir(os.path.join(work, d)):
                src = os.path.join(work, d, f)
                if f == "audit.json": bilan += json.load(open(src))
                else: shutil.copy(src, os.path.join(sortie, f))
        json.dump(bilan, open(os.path.join(sortie, "audit.json"), "w"), ensure_ascii=False, indent=1)
finally:
    shutil.rmtree(work, ignore_errors=True)
sys.exit(code)
