"""BILL-RC51-PREPARER — captures de rc51 drapeau ALLUMÉ, à 390 et 1280 px, sur une base FICTIVE jetable : menu « Plus » (liens « Fin d'année » et « Mot de passe »), Vue d'ensemble,
Grand livre (bilan et résultat), Impôt, Trésorerie, Calendrier (échéances d'impôt : la date sans le montant, choix n° 3 du propriétaire).

Déroulé, tout au premier plan :
  1. données inventées dans un dossier temporaire privé (factures des jeux F2/F4, relevé UBS fictif F3 importé et classé, bilan d'ouverture, taux d'impôt, échéances fiscales aux
     montants inhabituels 3 217,45 et 7 093,10) ; coût horaire NON réglé (choix n° 4 : zéro par défaut) ;
  2. une instance de test de l'application, processus à part, sur 127.0.0.1:8765 SEULEMENT (refus si le port est pris), date du jour figée au 18/11/2026 ;
  3. captures par Playwright (Node, /root/node_modules) ;
  4. arrêt de l'instance par son PID (SIGTERM, puis attente), suppression du dossier temporaire.
Aucune donnée réelle, aucun réseau externe, aucun conteneur.
Usage : /root/venvs/rc25-test-venv/bin/python -I outils/capture_rc51.py [dossier_de_sortie]      (défaut : docs/captures-rc51)"""
import json, os, shutil, signal, socket, subprocess, sys, tempfile, time, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
sys.path.insert(0, ROOT)
PORT = 8765
sortie = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(ROOT, "docs", "captures-rc51")
os.makedirs(sortie, exist_ok=True)
work = os.path.realpath(tempfile.mkdtemp(prefix="rc51-capture-"))
if work.startswith((ROOT + os.sep, "/opt/", "/data")): sys.exit("dossier de travail refusé : " + work)
MDP = "synthetic-test-password"
ENV = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "SECRET_KEY": "0" * 64, "COOKIE_SECURE": "0", "INVOICE_CHECK_WORDS": "", "APP_PASSWORD": MDP,
       "DB_PATH": os.path.join(work, "timebilling.db"), "FIN_ANNEE_ENABLED": "1", "FIN_ANNEE_DB_PATH": os.path.join(work, "fin-annee.db")}

# ---- 1. données fictives (même processus que l'application de préparation ; rien n'est servi sur le réseau ici)
PREPARER = r'''
import datetime, io, json, os, sys; sys.dont_write_bytecode = True; sys.path.insert(0, %(root)r)
from unittest import mock
import app.app as m
from tests import fixtures_fin_annee as fx, fixtures_fin_annee_f2 as f2, fixtures_fin_annee_f3 as f3, fixtures_fin_annee_f4 as f4
m.DB = os.environ["DB_PATH"]; m.init(); f2.base_facturation(m.DB); f4.base_f4(m.DB); m.APP.config["TESTING"] = True
with mock.patch("app.billing_rules.local_today", return_value=datetime.date(2026, 11, 18)):
    c = m.APP.test_client(); assert c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code == 302
    def P(u, **d):
        r = c.post(u, data=d, follow_redirects=True); assert r.status_code == 200, (u, r.status_code); return r
    c.get("/fin-annee"); P("/fin-annee/releves/compte", iban=fx.IBAN_ESPACES)
    r = c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(f3.camt_f3()), "releve-fictif.xml")}, content_type="multipart/form-data", follow_redirects=True); assert "cohérent au centime" in r.get_data(as_text=True)
    P("/fin-annee/comptes/classer", annee="2026")
    for f in ({"taux_benefice": "11.5"}, {"taux_capital": "0.5"}, {"base": "apres_impot"}): P("/fin-annee/impot/taux", annee="2026", **f)
    for n, v in f4.OUVERTURE.items(): P("/fin-annee/grand-livre/ouverture", compte=n, montant="%%d.%%02d" %% (v // 100, v %% 100), annee="2026")
    P("/fin-annee/grand-livre/echeance", libelle="Assurance RC fictive", compte="6300", sens="debit", montant="150", premiere="2026-11-15", periodicite="mensuelle", annee="2026")
    for d in ({"genre": "acompte", "date": "2026-12-15", "montant": "3217.45", "libelle": "Acompte provisionnel fictif n° 1"}, {"genre": "pilier3a", "date": "2026-12-31", "montant": "7093.10", "libelle": ""},
              {"genre": "solde", "date": "2027-01-31", "libelle": "Solde d'impôt fictif"}, {"genre": "declaration", "date": "2027-06-30", "libelle": ""}):
        r = P("/fin-annee/tresorerie/echeance", annee="2026", **d); assert "Échéance ajoutée" in r.get_data(as_text=True), d
print(json.dumps({"utilisateur": m.SEC["user"]}))
'''

# ---- 2. instance de test servie sur 127.0.0.1:8765, date figée (processus à part, arrêté par son PID)
SERVEUR = r'''
import datetime, sys; sys.dont_write_bytecode = True; sys.path.insert(0, %(root)r)
from unittest import mock
mock.patch("app.billing_rules.local_today", return_value=datetime.date(2026, 11, 18)).start()
import app.app as m
from werkzeug.serving import make_server
srv = make_server("127.0.0.1", %(port)d, m.APP, threaded=True)
print("prêt", flush=True); srv.serve_forever()
'''


def port_libre(p):
    """Personne n'écoute sur le port (les connexions déjà fermées, en TIME-WAIT, ne comptent pas : même option SO_REUSEADDR que le serveur de werkzeug)."""
    s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try: s.bind(("127.0.0.1", p)); return True
    except OSError: return False
    finally: s.close()


code = 1; serveur = None
try:
    r = subprocess.run([sys.executable, "-I", "-c", PREPARER % {"root": ROOT}], env=ENV, capture_output=True, text=True, timeout=300, cwd=work)
    if r.returncode: sys.exit("préparation des données fictives en échec : " + (r.stdout + r.stderr)[-800:])
    utilisateur = json.loads(r.stdout.strip().splitlines()[-1])["utilisateur"]
    if not port_libre(PORT): sys.exit("le port %d est déjà pris : rien n'est lancé (aucun autre port n'est autorisé)" % PORT)
    serveur = subprocess.Popen([sys.executable, "-I", "-c", SERVEUR % {"root": ROOT, "port": PORT}], env=ENV, cwd=work, stdout=subprocess.PIPE, stderr=open(os.path.join(work, "serveur.log"), "w"), text=True)
    print("instance de test : PID %d, http://127.0.0.1:%d" % (serveur.pid, PORT), flush=True)
    for _ in range(100):
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/health" % PORT, timeout=2) as h: sante = json.loads(h.read()); break
        except OSError: time.sleep(0.2)
    else: sys.exit("l'instance ne répond pas sur /health")
    print("santé :", sante, flush=True)
    for vue in ("390", "1280"):
        r = subprocess.run(["node", os.path.join(ROOT, "outils", "capture_rc51.js")], env=dict(ENV, BASE="http://127.0.0.1:%d" % PORT, USER_NAME=utilisateur, PASS=MDP, OUT=sortie, VUE=vue, NODE_PATH="/root/node_modules"), timeout=300)
        if r.returncode: sys.exit("captures %s en échec" % vue)
    code = 0
finally:
    if serveur is not None:
        os.kill(serveur.pid, signal.SIGTERM)
        try: serveur.wait(timeout=15)
        except subprocess.TimeoutExpired: os.kill(serveur.pid, signal.SIGKILL); serveur.wait(timeout=15)
        print("instance de test arrêtée (PID %d, code %s) ; port %d libre : %s" % (serveur.pid, serveur.returncode, PORT, port_libre(PORT)), flush=True)
    shutil.rmtree(work, ignore_errors=True)
sys.exit(code)
