"""BFA-REPET — RÉPÉTITION de la procédure docs/FIN-ANNEE-MISE-EN-PRODUCTION.md sur une COPIE FICTIVE.

Tout se passe dans un dossier temporaire privé (mode 0700, hors dépôt), avec des données INVENTÉES (tests/recette_fin_annee.py : société fictive, vingt factures, un relevé UBS camt.053 de dix mois).
Aucun conteneur, aucun port ni dossier de production, aucun réseau externe : un vrai serveur gunicorn (mêmes options que le Dockerfile) est lancé en local sur un port libre de 127.0.0.1, redémarré à chaque
étape comme le serait le conteneur, et arrêté à la fin. Un seul processus au premier plan (ce script), rien en arrière-plan après lui.

Étapes jouées (numéros de la procédure) :
  A. état de départ « version actuelle » : drapeau absent, base de facturation fictive, empreinte métier E0, PDF des factures, JSON /backup           (§ 2.2 : « drapeau éteint »)
  B. activation : redémarrage drapeau allumé, création de fin-annee.db, import du relevé fictif, parcours COMPLET (rapprochement, classement, grand livre, impôt, trésorerie, Et si ?), tous les écrans   (§ 2.3-2.6)
  C. sauvegardes : JSON de facturation, JSON Fin d'année, restauration par la commande de la procédure, sauvegarde SQLite « quotidienne » (existante : facturation seule ; proposée : + fin-annee.db)       (§ 3)
  D. retour arrière : 1 drapeau éteint (base laissée), 2 suppression des tables, 3 suppression du fichier puis réactivation propre et restauration du JSON, 4 ancien code (9.2-rc50, la production sans Fin d'année) sur les mêmes données   (§ 4)
  E. empreinte métier finale = E0 ; octets du fichier de facturation inchangés pendant tout le parcours Fin d'année (sauf session et journal)
  F. volume : un relevé annuel de 2 400 mouvements (durées, tailles)
Usage : /root/venvs/rc25-test-venv/bin/python -I outils/repetition_fin_annee.py [--sans-volume]      Code retour 0 = tout est conforme.
"""
import atexit, datetime, hashlib, http.client, io, json, os, shutil, signal, socket, sqlite3, subprocess, sys, tempfile, time, uuid
from unittest import mock

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
GUNICORN = os.path.join(os.path.dirname(sys.executable), "gunicorn")
PY = sys.executable
RC50 = "be77084"                                   # 9.2-rc50 (ligne de production avant la fusion de Fin d'année, BILL-RC51) : l'« ancien code » du retour arrière n° 4 (avant rc51 : c1aa397 = 9.2-rc46)
MOT_DE_PASSE = "synthetic-test-password"
CLE = "r" * 64
BANCAIRES = ("Régie Imaginaire", "Propriétaire Fictif", "Microsoft Irlande", "Fiduciaire Imaginaire", "Fondation collective", "00230000000777771", "Salaire propriétaire", "Prime assurance")
SENSIBLES = ("Régie Imaginaire", "Propriétaire Fictif", "Microsoft Irlande", "Fiduciaire Imaginaire", "Delta Immobilier", "Alpha Conseil", "Beta Industrie", "00230000000777771", "Fondation collective")

WORK = os.path.realpath(tempfile.mkdtemp(prefix="bfa-repet-"))
if WORK == ROOT or WORK.startswith(ROOT + os.sep) or WORK.startswith("/opt/") or WORK.startswith("/data"): sys.exit("dossier de travail refusé : " + WORK)
atexit.register(shutil.rmtree, WORK, True)
DATA = os.path.join(WORK, "data"); os.makedirs(DATA, mode=0o700)
DB = os.path.join(DATA, "timebilling.db"); FIN = os.path.join(DATA, "fin-annee.db")
os.environ.update({"SECRET_KEY": CLE, "COOKIE_SECURE": "0", "INVOICE_CHECK_WORDS": "", "APP_PASSWORD": MOT_DE_PASSE, "DB_PATH": DB})
for k in ("APP_USER", "APP_PASSWORD_HASH", "TRUST_PROXY", "FIN_ANNEE_ENABLED", "FIN_ANNEE_DB_PATH"): os.environ.pop(k, None)

from outils import empreinte_metier as emp                       # noqa: E402

RES = []                                                         # (phase, intitulé, ok, détail)
MES = {}                                                         # mesures : nom -> valeur
T0 = time.perf_counter()


def verifie(phase, nom, cond, detail=""):
    RES.append((phase, nom, bool(cond), str(detail))); print("  %s %s%s" % ("OK    " if cond else "ÉCHEC ", nom, (" — " + str(detail)) if detail else ""), flush=True); return bool(cond)


def mesure(nom, valeur): MES[nom] = valeur; return valeur


def sha(chemin):
    with open(chemin, "rb") as f: return hashlib.sha256(f.read()).hexdigest()


def taille(chemin): return os.path.getsize(chemin) if os.path.exists(chemin) else None


def ko(n):
    return "%.1f Ko" % (n / 1024) if n < 1024 * 1024 else "%.2f Mo" % (n / 1024 / 1024)


def sec(s): return "%.2f s" % s if s < 60 else "%d min %02d s" % (s // 60, s % 60)


def listing(dossier):
    return sorted((os.path.relpath(os.path.join(d, f), dossier), os.path.getsize(os.path.join(d, f)), oct(os.stat(os.path.join(d, f)).st_mode & 0o777)) for d, _, fs in os.walk(dossier) for f in fs)


# ---------------------------------------------------------------------------------------------------------------------------------------------- client HTTP minimal (127.0.0.1 seulement)
class Rep:
    def __init__(self, status, headers, corps, dt): self.status_code, self.headers, self.corps, self.dt = status, headers, corps, dt

    def get_data(self, as_text=False): return self.corps.decode("utf-8", "replace") if as_text else self.corps


class Client:
    def __init__(self, port):
        self.port, self.cookies, self.journal = port, {}, []

    def _envoi(self, methode, url, corps=None, entetes=None):
        h = {"Cookie": "; ".join("%s=%s" % kv for kv in self.cookies.items())} if self.cookies else {}
        h.update(entetes or {}); t = time.perf_counter()
        cnx = http.client.HTTPConnection("127.0.0.1", self.port, timeout=300)
        try:
            cnx.request(methode, url, body=corps, headers=h); r = cnx.getresponse(); b = r.read(); dt = time.perf_counter() - t
            for k, v in r.getheaders():
                if k.lower() == "set-cookie": nom, _, val = v.split(";", 1)[0].partition("="); self.cookies[nom] = val
            rep = Rep(r.status, dict((k.lower(), v) for k, v in r.getheaders()), b, dt)
        finally: cnx.close()
        self.journal.append((methode, url.split("?")[0], rep.status_code, dt, len(b))); return rep

    def get(self, url): return self._envoi("GET", url)

    def post(self, url, data=None, content_type=None):
        data = data or {}
        if content_type == "multipart/form-data":
            lim = uuid.uuid4().hex; out = io.BytesIO()
            for k, v in data.items():
                if isinstance(v, tuple):
                    f, nom = v; out.write(('--%s\r\nContent-Disposition: form-data; name="%s"; filename="%s"\r\nContent-Type: application/octet-stream\r\n\r\n' % (lim, k, nom)).encode()); out.write(f.read()); out.write(b"\r\n")
                else: out.write(('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n' % (lim, k, v)).encode())
            out.write(("--%s--\r\n" % lim).encode())
            return self._envoi("POST", url, out.getvalue(), {"Content-Type": "multipart/form-data; boundary=" + lim})
        from urllib.parse import urlencode
        return self._envoi("POST", url, urlencode(data).encode(), {"Content-Type": "application/x-www-form-urlencoded"})

    def options(self, url): return self._envoi("OPTIONS", url)

    def connecter(self):
        r = self.post("/login", {"username": "admin", "password": MOT_DE_PASSE}); assert r.status_code == 302, "connexion refusée : %s" % r.status_code; return r


# ---------------------------------------------------------------------------------------------------------------------------------------------- serveur gunicorn local (options du Dockerfile)
class Serveur:
    """Un processus gunicorn de test : mêmes options que le CMD du Dockerfile, mais 127.0.0.1 et un port libre (jamais 8091 ni un port de production)."""
    def __init__(self, nom, code=ROOT, donnees=DATA, drapeau=False, extra_env=None):
        s = socket.socket(); s.bind(("127.0.0.1", 0)); self.port = s.getsockname()[1]; s.close()
        assert self.port not in (8000, 8091, 8092, 80, 443)
        self.nom, self.journal = nom, os.path.join(WORK, "serveur-%s.log" % nom)
        env = {"PATH": "/usr/bin:/bin", "HOME": WORK, "PYTHONDONTWRITEBYTECODE": "1", "SECRET_KEY": CLE, "COOKIE_SECURE": "0", "INVOICE_CHECK_WORDS": "", "APP_PASSWORD": MOT_DE_PASSE,
               "APP_USER": "admin", "DB_PATH": os.path.join(donnees, "timebilling.db")}
        if drapeau: env["FIN_ANNEE_ENABLED"] = "1"
        env.update(extra_env or {})
        self.log = open(self.journal, "wb"); self.t_depart = time.perf_counter()
        self.p = subprocess.Popen([GUNICORN, "-w", "2", "--worker-class", "gthread", "--threads", "8", "--worker-tmp-dir", "/dev/shm", "--timeout", "60", "--graceful-timeout", "20",
                                   "--access-logfile", "-", "-b", "127.0.0.1:%d" % self.port, "app.app:APP"], cwd=code, env=env, stdout=self.log, stderr=subprocess.STDOUT)
        for _ in range(300):
            try:
                c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=2); c.request("GET", "/health"); r = c.getresponse(); corps = r.read(); c.close()
                if r.status == 200: self.sante = corps.decode(); break
            except OSError: time.sleep(0.1)
            if self.p.poll() is not None: raise RuntimeError("gunicorn s'est arrêté : voir " + self.journal)
        else: raise RuntimeError("gunicorn ne répond pas")
        self.duree_demarrage = time.perf_counter() - self.t_depart; self.c = Client(self.port)

    def arreter(self):
        t = time.perf_counter(); self.p.send_signal(signal.SIGTERM)
        try: self.p.wait(30)
        except subprocess.TimeoutExpired: self.p.kill(); self.p.wait()
        self.log.close(); self.duree_arret = time.perf_counter() - t
        return open(self.journal, "rb").read().decode("utf-8", "replace")


# ---------------------------------------------------------------------------------------------------------------------------------------------- aides de contrôle
def tables_metier_backup(corps):
    """empreinte du JSON /backup limitée aux tables métier (le journal d'audit grandit à chaque export : exclu)."""
    t = json.loads(corps)["tables"]; return {k: hashlib.sha256(json.dumps(t[k], sort_keys=True, ensure_ascii=False).encode()).hexdigest() for k in emp.TABLES_METIER if k in t}, sorted(t)


def pdfs(c, ids):
    out = {}
    for i in ids:
        r = c.get("/invoice/%d.pdf" % i)
        if r.status_code != 200 or not r.corps.startswith(b"%PDF"): return None
        out[i] = hashlib.sha256(r.corps).hexdigest()
    return out


def ids_emises():
    c = sqlite3.connect("file:%s?mode=ro" % DB, uri=True)
    try: return [r[0] for r in c.execute("SELECT id FROM invoices WHERE status='issued' ORDER BY id")]
    finally: c.close()


def tables_fin(chemin):
    c = sqlite3.connect("file:%s?mode=ro" % chemin, uri=True)
    try: return sorted(r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'fin\\_%' ESCAPE '\\'"))
    finally: c.close()


def sans_fin_navigation(c, ok_menu):
    h = c.get("/").get_data(as_text=True); return ("Fin d'année" in h) == ok_menu


def dump_complet(chemin):
    """Empreinte STRICTE d'une base de facturation : schéma complet (tables, index, déclencheurs) + toutes les lignes de TOUTES les tables, sauf les transitoires (sessions, échecs de connexion, formulaires
    gardés, journal d'audit, séquences) : plus large que la liste de 16 tables de outils/empreinte_metier.py."""
    c = sqlite3.connect("file:%s?mode=ro" % chemin, uri=True); h = hashlib.sha256()
    try:
        for ligne in c.execute("SELECT type, name, sql FROM sqlite_master ORDER BY type, name"): h.update(repr(ligne).encode())
        noms = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        n = {}
        for t in noms:
            if t in emp.HORS_COMPARAISON: continue
            cols = [r[1] for r in c.execute("PRAGMA table_info([%s])" % t)]; k = 0
            for r in c.execute("SELECT * FROM [%s] ORDER BY %s" % (t, ",".join("[%s]" % x for x in cols))): h.update(repr(tuple(r)).encode()); k += 1
            n[t] = k
        return h.hexdigest(), n, {t: c.execute("SELECT COUNT(*) FROM [%s]" % t).fetchone()[0] for t in noms if t in emp.HORS_COMPARAISON}
    finally: c.close()


def lancer(cmd, **kw):
    t = time.perf_counter(); r = subprocess.run(cmd, capture_output=True, text=True, timeout=600, **kw); return r, time.perf_counter() - t


def fond_masque(octets, liste=None): return any(s.encode() in octets for s in (liste or SENSIBLES))


# ================================================================================================================================================================================== A. départ
def phase_a():
    print("\nA. État de départ : version actuelle, drapeau ABSENT, base de facturation fictive", flush=True)
    import app.app as m
    from tests import recette_fin_annee as rc
    t = time.perf_counter(); m.DB = DB; m.init(); rc.base_facturation(DB); m.init()                 # 2e init : gel des copies figées éventuelles AVANT l'empreinte de départ
    mesure("A. création de la base fictive (init + jeu de données)", time.perf_counter() - t)
    A = {}; A["fichier_sha"] = sha(DB); A["taille"] = taille(DB)
    s = Serveur("A-eteint"); mesure("A. démarrage gunicorn, drapeau éteint", s.duree_demarrage)
    c = s.c; c.connecter()
    verifie("A", "page d'accueil protégée avant connexion, 200 après", Client(s.port).get("/").status_code == 302 and c.get("/").status_code == 200)
    anon = Client(s.port)
    for methode, url in (("GET", "/fin-annee"), ("GET", "/fin-annee/vue-ensemble"), ("GET", "/fin-annee/sauvegarde.json"), ("POST", "/fin-annee/releves/importer"), ("POST", "/fin-annee/impot/taux"), ("OPTIONS", "/fin-annee/releves/importer")):
        r1 = (c if methode != "OPTIONS" else anon)._envoi(methode, url); r2 = anon._envoi(methode, url)
        verifie("A", "drapeau éteint : %s %s → 404 connecté et hors connexion" % (methode, url), r1.status_code == 404 and r2.status_code == 404, "%s/%s" % (r1.status_code, r2.status_code))
    verifie("A", "aucun onglet « Fin d'année » dans le menu (tableau de bord)", sans_fin_navigation(c, False))
    verifie("A", "aucun fichier fin-annee.db créé", not os.path.exists(FIN) and not any("fin-annee" in f for f, _, _ in listing(DATA)), listing(DATA))
    ids = ids_emises(); A["ids"] = ids
    A["pdf"] = pdfs(c, ids); A["pdf2"] = pdfs(c, ids)
    verifie("A", "PDF des %d factures émises : lisibles et identiques d'un appel à l'autre" % len(ids), A["pdf"] is not None and A["pdf"] == A["pdf2"])
    t = time.perf_counter(); r = c.get("/backup"); dt = time.perf_counter() - t
    A["backup"], noms = tables_metier_backup(r.corps); mesure("A. JSON de sauvegarde de facturation (durée)", dt); mesure("A. JSON de sauvegarde de facturation (taille)", len(r.corps))
    verifie("A", "JSON /backup : aucune table fin_*", not any(n.startswith("fin_") for n in noms), "%d tables" % len(noms))
    A["sante"] = s.sante; log = s.arreter(); mesure("A. arrêt gunicorn (durée)", s.duree_arret)
    verifie("A", "journal du serveur sans libellé, nom ni IBAN", not fond_masque(log.encode(), BANCAIRES))
    A["emp"] = emp.empreinte(DB); A["liste"] = listing(DATA); A["ref"] = os.path.join(WORK, "E0.db"); shutil.copy2(DB, A["ref"]); os.chmod(A["ref"], 0o400)     # copie de référence (lecture seule) pour outils/empreinte_metier.py comparer
    verifie("A", "empreinte métier E0 prise (%d tables métier) et copie de référence conservée" % len(A["emp"]["tables_metier"]), len(A["emp"]["tables_metier"]) > 5 and emp.comparer(A["ref"], DB) == [])
    mesure("A. taille de timebilling.db", taille(DB))
    return A


# ================================================================================================================================================================================== B. activation
def phase_b(A):
    print("\nB. Activation : redémarrage drapeau ALLUMÉ, création de fin-annee.db, import, parcours complet, tous les écrans", flush=True)
    from tests import recette_fin_annee as rc
    avant_liste = listing(DATA)
    s = Serveur("B-allume", drapeau=True); mesure("B. redémarrage gunicorn, drapeau allumé", s.duree_demarrage); c = s.c; c.connecter()
    verifie("B", "dès le redémarrage drapeau allumé (aucun écran ouvert, connexion seulement) : fin-annee.db existe déjà (créé et migré au démarrage — app.py : FIN_ENSURE) — la procédure d'origine disait « à la première ouverture d'un écran »", os.path.exists(FIN), listing(DATA))
    mesure("B. fin-annee.db créé au démarrage (taille, version du schéma)", "%s ; v%d" % (ko(taille(FIN)), __import__("app.fin_annee.schema", fromlist=["x"]).version(FIN)))
    verifie("B", "onglet « Fin d'année » présent dans le menu", sans_fin_navigation(c, True))
    S_AVANT = sha(DB); n_audit_avant = emp.empreinte(DB)["hors_comparaison"]
    t = time.perf_counter(); r = c.get("/fin-annee"); mesure("B. première ouverture de l'écran Fin d'année", time.perf_counter() - t)
    verifie("B", "première ouverture : 200", r.status_code == 200, r.status_code)
    verifie("B", "fin-annee.db à côté de timebilling.db (chemin par défaut, FIN_ANNEE_DB_PATH absent)", os.path.dirname(FIN) == DATA and os.path.exists(FIN))
    st = os.stat(FIN); verifie("B", "droits 0600 et propriétaire = celui du processus", oct(st.st_mode & 0o777) == "0o600" and st.st_uid == os.getuid(), "%s uid %d" % (oct(st.st_mode & 0o777), st.st_uid))
    verifie("B", "aucun fichier -wal/-shm (mode journal par défaut)", not any(f.endswith(("-wal", "-shm")) for f, _, _ in listing(DATA)), [f for f, _, _ in listing(DATA)])
    from app.fin_annee import schema
    verifie("B", "schéma Fin d'année version %d" % schema.VERSION, schema.version(FIN) == schema.VERSION, "%d tables fin_*" % len(tables_fin(FIN)))
    mesure("B. fin-annee.db juste après création (taille)", taille(FIN))
    verifie("B", "Vue d'ensemble sans relevé : 200", c.get("/fin-annee/vue-ensemble").status_code == 200)
    # parcours complet par HTTP, comme le propriétaire (reprend tests/recette_fin_annee.parcours)
    t = time.perf_counter()
    with mock.patch("app.billing_rules.local_today", return_value=rc.AUJOURDHUI):
        mes = rc.parcours(WORK, c, DB, FIN, log=lambda *a: None); v = rc.verite()
    d_parcours = mesure("B. parcours complet (import, rapprochement, classement, grand livre, impôt, trésorerie, Et si ?)", time.perf_counter() - t)
    verifie("B", "import : relevé fictif lu (un fichier de 10 relevés mensuels, 85 mouvements), réimport reconnu", mes["nb_mouvements"] == 85 and mes["nb_releves"] == 1 and mes["reimport_deja_connu"], "%d mouvements, %d import(s) en base, réimport reconnu : %s" % (mes["nb_mouvements"], mes["nb_releves"], mes["reimport_deja_connu"]))
    cmp = (("nb_mouvements", "nb_mouvements"), ("cloture_31_10", "cloture"), ("produits_reels", "produits_reels"), ("charges_reelles", "charges_reelles"), ("carnet", "carnet"), ("travaux_en_cours", "travaux_en_cours"),
           ("avant_impot", "avant_impot"), ("impot_ifd", "impot_ifd"), ("impot_ge", "impot_ge"), ("impot_capital", "impot_capital"), ("impot_total", "impot_total"), ("acomptes", "acomptes"),
           ("reste_a_payer", "reste"), ("marge", "tres_marge"), ("solde_31_12", "tres_31_12"))
    ecarts = [k for k, k2 in cmp if v[k] != mes[k2]] + ([] if v["debiteurs"] == sum(mes["factures_ouvertes"].values()) else ["debiteurs"])
    verifie("B", "16 chiffres de l'application = vérité calculée à part (recette F8)", not ecarts, "écarts : %s" % ecarts if ecarts else "écart 0 partout")
    verifie("B", "contrôles comptables (partie double, bilan équilibré, banque = relevé)", mes["partie_double"] and mes["bilan_equilibre"] and all(n in ("ok", "info", "alerte") for _, n in mes["controles"]) and not any(n == "bloquant" for _, n in mes["controles"]), "%s (« seuil_tva : alerte » attendu : 83,4 %% du seuil)" % mes["controles"])
    mesure("B. chiffres (centimes) : bénéfice avant impôt / impôt estimé / compte UBS au 31.12", "%d / %d / %d" % (mes["avant_impot"], mes["impot_total"], mes["tres_31_12"]))
    # tous les écrans (GET) + export + POST « Et si ? »
    ecrans = ["/fin-annee", "/fin-annee/vue-ensemble", "/fin-annee/paiements", "/fin-annee/comptes", "/fin-annee/grand-livre", "/fin-annee/impot", "/fin-annee/tresorerie", "/fin-annee/et-si",
              "/fin-annee/grand-livre?annee=2025", "/fin-annee/impot?annee=2026", "/fin-annee/tresorerie?annee=2026"]
    lignes = []
    for u in ecrans:
        r = c.get(u); h = r.get_data(as_text=True); lignes.append((u, r.status_code, r.dt, len(r.corps)))
        verifie("B", "écran %s : 200, sans trace d'erreur" % u, r.status_code == 200 and "Traceback" not in h and "Internal Server Error" not in h, "%d o en %.2f s" % (len(r.corps), r.dt))
    r = c.post("/fin-annee/et-si", {"fiche": "lpp", "montant": "10000", "lacune": "50000", "taux_marginal": "30", "employeur": ""}); lignes.append(("POST /fin-annee/et-si (rachat LPP)", r.status_code, r.dt, len(r.corps)))
    verifie("B", "Et si ? : scénario de rachat calculé (POST), saisies absentes de l'adresse", r.status_code == 200 and "30" in r.get_data(as_text=True), "%.2f s" % r.dt)
    r = c.get("/fin-annee/grand-livre/export.xlsx"); lignes.append(("/fin-annee/grand-livre/export.xlsx", r.status_code, r.dt, len(r.corps)))
    verifie("B", "export Excel du grand livre : fichier .xlsx valide", r.status_code == 200 and r.corps[:2] == b"PK", "%s" % ko(len(r.corps)))
    MES["B. écrans"] = lignes
    # le fichier de facturation n'a pas bougé d'un octet pendant TOUT le parcours Fin d'année (hors journal d'audit / session : voir ci-dessous)
    S_APRES = sha(DB)
    if S_AVANT == S_APRES: verifie("B", "timebilling.db : octet pour octet identique avant/après le parcours Fin d'année (connexion déjà faite)", True, "sha256 %s…" % S_APRES[:16])
    else:
        e1 = emp.empreinte(DB); e2 = emp.empreinte(DB)                                              # diagnostic : quelles tables ont bougé ?
        verifie("B", "timebilling.db : octet pour octet identique avant/après le parcours Fin d'année", False, "fichier modifié (diagnostic : %s)" % e2["hors_comparaison"])
    mesure("B. timebilling.db : octet identique pendant le parcours", S_AVANT == S_APRES)
    verifie("B", "PDF des factures identiques à l'état de départ", pdfs(c, A["ids"]) == A["pdf"])
    # relecture : journal du module et journal du serveur sans donnée bancaire
    cnx = sqlite3.connect("file:%s?mode=ro" % FIN, uri=True); jr = cnx.execute("SELECT action, compteur, empreinte FROM fin_journal").fetchall(); cnx.close()
    verifie("B", "fin_journal : codes et compteurs seulement (%d lignes)" % len(jr), not fond_masque(json.dumps(jr).encode()) and all(isinstance(a, str) for a, _, _ in jr))
    MES["B. fin_journal"] = len(jr)
    mesure("B. fin-annee.db après le parcours (taille)", taille(FIN)); mesure("B. sha fin-annee.db", sha(FIN))
    top = sorted(c.journal, key=lambda x: -x[3])[:6]; MES["B. requêtes les plus lentes"] = [(m, u, st, dt) for m, u, st, dt, _ in top]; MES["B. nombre de requêtes"] = len(c.journal)
    return s, c, mes, S_AVANT, lignes


# ================================================================================================================================================================================== C. sauvegardes
def phase_c(A, s, c):
    print("\nC. Sauvegardes (serveur allumé)", flush=True)
    t = time.perf_counter(); r = c.get("/backup"); dt = time.perf_counter() - t
    bk, noms = tables_metier_backup(r.corps)
    verifie("C", "JSON de facturation : aucune table fin_* (ne contient pas fin-annee.db)", not any(n.startswith("fin_") for n in noms) and not fond_masque(r.corps, BANCAIRES), "%s en %.2f s" % (ko(len(r.corps)), dt))
    verifie("C", "JSON de facturation : tables métier identiques à l'état de départ", bk == A["backup"])
    t = time.perf_counter(); r = c.get("/fin-annee/sauvegarde.json"); dtj = time.perf_counter() - t
    JSON = r.corps; mesure("C. JSON Fin d'année (durée)", dtj); mesure("C. JSON Fin d'année (taille)", len(JSON))
    doc = json.loads(JSON); nb = sum(doc["lignes"].values())
    verifie("C", "JSON Fin d'année : 200, format reconnu, %d lignes dans %d tables" % (nb, len(doc["tables"])), r.status_code == 200 and doc["format"] == "time-billing-fin-annee-sauvegarde-1" and nb > 200, "%s en %.2f s" % (ko(len(JSON)), dtj))
    verifie("C", "JSON Fin d'année : contient bien les données bancaires (à traiter comme un relevé de banque)", fond_masque(JSON))
    verifie("C", "JSON Fin d'année : en-tête Cache-Control: no-store, téléchargement", r.headers.get("cache-control") == "no-store" and "attachment" in r.headers.get("content-disposition", ""))
    jfile = os.path.join(WORK, "sauvegarde-fin-annee.json"); open(jfile, "wb").write(JSON); os.chmod(jfile, 0o600)
    # --- restauration : commande EXACTE de la procédure (python3 -c "from app.fin_annee import sauvegarde; sauvegarde.restaurer(...)"), dans une base neuve
    from app.fin_annee import sauvegarde
    for variante, prefixe in (("telle qu'écrite avant la répétition (sans umask)", ""), ("corrigée (umask 077)", "umask 077; ")):
        d = os.path.join(WORK, "restauration-" + ("a" if not prefixe else "b")); os.makedirs(d, mode=0o700); cible = os.path.join(d, "fin-annee.db")
        cmd = "%s%s -c \"from app.fin_annee import sauvegarde; print(sauvegarde.restaurer('%s', open('%s','rb').read()))\"" % (prefixe, PY, cible, jfile)
        r2, dt2 = lancer(["/bin/bash", "-c", "umask 022; " + cmd], cwd=ROOT, env={"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"})
        mode = oct(os.stat(cible).st_mode & 0o777) if os.path.exists(cible) else None
        verifie("C", "restauration (%s) : réussie" % variante, r2.returncode == 0 and os.path.exists(cible), (r2.stderr.strip().splitlines() or ["ok"])[-1][:120])
        MES["C. restauration %s : droits du fichier créé" % variante] = mode
        if prefixe == "": verifie("C", "restauration SANS umask : fichier créé en 0644 (lisible par tous) — défaut de la procédure d'origine", mode == "0o644", mode)
        else: verifie("C", "restauration AVEC umask 077 : fichier créé en 0600", mode == "0o600", mode)
        if prefixe: mesure("C. restauration du JSON dans une base neuve (durée)", dt2)
        a, b = json.loads(sauvegarde.exporter(cible))["tables"], doc["tables"]
        verifie("C", "restauration (%s) : toutes les tables relues à l'identique" % variante, a == b)
    r3, _ = lancer(["/bin/bash", "-c", "umask 077; %s -c \"from app.fin_annee import sauvegarde; sauvegarde.restaurer('%s', open('%s','rb').read())\"" % (PY, cible, jfile)], cwd=ROOT)
    verifie("C", "restauration dans une base NON vide : refusée (base_non_vide), rien modifié", r3.returncode != 0 and "base_non_vide" in r3.stderr)
    # --- sauvegarde quotidienne : le script existant ne sauvegarde que timebilling.db ; essai de la sauvegarde en ligne SQLite (même code que backup-quotidien.sh) sur les deux bases
    src = open(os.path.join(ROOT, "procedure", "backup-quotidien.sh"), encoding="utf-8").read()
    verifie("C", "backup-quotidien.sh (lu) : ne mentionne que /data/timebilling.db, jamais fin-annee.db", "timebilling.db" in src and "fin-annee" not in src)
    bkdir = os.path.join(WORK, "sauvegardes"); os.makedirs(bkdir, mode=0o700)
    def sauve_en_ligne(source, nom):
        """copie à chaud par l'API de sauvegarde SQLite + contrôle d'intégrité et de clés étrangères (code de backup-quotidien.sh) + empreinte"""
        dst = os.path.join(bkdir, nom); t0 = time.perf_counter()
        a = sqlite3.connect(source, timeout=30); b = sqlite3.connect(dst); a.backup(b); b.close(); a.close()
        chk = sqlite3.connect("file:%s?mode=ro" % dst, uri=True); ok = chk.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and chk.execute("PRAGMA foreign_key_check").fetchall() == []; chk.close()
        os.chmod(dst, 0o600); return dst, ok, time.perf_counter() - t0, sha(dst)
    f1, ok1, dt1, h1 = sauve_en_ligne(DB, "timebilling-20261119T100000Z.db"); f2, ok2, dt2, h2 = sauve_en_ligne(FIN, "fin-annee-20261119T100000Z.db")
    verifie("C", "sauvegarde en ligne de timebilling.db : intégrité ok (%s, %.2f s)" % (ko(taille(f1)), dt1), ok1); verifie("C", "sauvegarde en ligne de fin-annee.db (proposition) : intégrité ok (%s, %.2f s)" % (ko(taille(f2)), dt2), ok2)
    mesure("C. sauvegarde en ligne timebilling.db (durée, taille)", "%.3f s ; %s" % (dt1, ko(taille(f1)))); mesure("C. sauvegarde en ligne fin-annee.db (durée, taille)", "%.3f s ; %s" % (dt2, ko(taille(f2))))
    A["sauve_fin_sha"] = h2
    # la copie de fin-annee.db est complète : mêmes tables fin_*, même contenu (comparée par l'export JSON)
    verifie("C", "copie fin-annee.db : contenu identique à la base vivante (export JSON comparé)", json.loads(sauvegarde.exporter(f2))["tables"] == doc["tables"])
    # copie d'une base de sauvegarde sous le nom `timebilling.db` : verifier-sauvegarde.sh (lu) lit les tables de facturation → inapplicable à fin-annee-*.db
    chk = sqlite3.connect("file:%s?mode=ro" % f2, uri=True); manque = chk.execute("SELECT COUNT(*) FROM sqlite_master WHERE name IN ('projects','invoices','invoice_snapshots')").fetchone()[0]; chk.close()
    verifie("C", "verifier-sauvegarde.sh ne peut pas valider fin-annee-*.db (aucune table de facturation) : contrôle propre à prévoir", manque == 0)
    # rétention du script : la ligne `ls timebilling-*.db` ne verrait pas fin-annee-*.db
    verifie("C", "rétention de backup-quotidien.sh (lue) : motif timebilling-*.db seulement → fin-annee-*.db ne serait jamais effacé sans ligne dédiée", "timebilling-*.db" in src and "fin-annee-*.db" not in src)
    return JSON, jfile, doc


# ================================================================================================================================================================================== D. retour arrière
def phase_d(A, s, c, JSON, jfile, doc):
    print("\nD. Retour arrière (du plus léger au plus complet)", flush=True)
    log = s.arreter(); mesure("B/C. arrêt gunicorn, drapeau allumé (durée)", s.duree_arret)
    verifie("D", "journal du serveur (drapeau allumé, accès compris) : aucun libellé, nom, IBAN ni montant bancaire", not fond_masque(log.encode(), BANCAIRES))
    acces = [l for l in log.splitlines() if "GET /" in l or "POST /" in l]
    verifie("D", "journal d'accès (%d lignes) : aucune saisie du simulateur dans les adresses" % len(acces), not any(("montant=" in l or "taux_marginal=" in l or "lacune=" in l) for l in acces))
    sha_fin = sha(FIN); liste_fin = listing(DATA)
    # ---- niveau 1 : éteindre le drapeau, redémarrer
    s1 = Serveur("D1-eteint"); mesure("D1. redémarrage gunicorn, drapeau éteint", s1.duree_demarrage); c1 = s1.c; c1.connecter()
    for methode, url in (("GET", "/fin-annee"), ("GET", "/fin-annee/vue-ensemble"), ("GET", "/fin-annee/sauvegarde.json"), ("POST", "/fin-annee/releves/importer")):
        r = c1._envoi(methode, url); verifie("D1", "drapeau éteint : %s %s → 404" % (methode, url), r.status_code == 404)
    verifie("D1", "onglet « Fin d'année » disparu du menu", sans_fin_navigation(c1, False))
    verifie("D1", "fin-annee.db laissée intacte (même empreinte, même taille)", sha(FIN) == sha_fin and listing(DATA) == liste_fin)
    verifie("D1", "PDF des factures identiques à l'état de départ", pdfs(c1, A["ids"]) == A["pdf"])
    r = c1.get("/backup"); bk, noms = tables_metier_backup(r.corps); verifie("D1", "JSON /backup : tables métier identiques à l'état de départ", bk == A["backup"])
    verifie("D1", "santé : même version qu'au départ", s1.sante == A["sante"], s1.sante.strip())
    s1.arreter(); mesure("D1. arrêt gunicorn (durée)", s1.duree_arret)
    verifie("D1", "empreinte métier (outils/empreinte_metier.py comparer E0 → base vivante) : aucune différence", emp.comparer(A["ref"], DB) == [], emp.comparer(A["ref"], DB))
    # ---- niveau 2 : supprimer les objets du module en gardant le fichier (sur une copie : on veut garder la base pour la suite)
    d2 = os.path.join(WORK, "niveau2"); os.makedirs(d2, mode=0o700); f2 = os.path.join(d2, "fin-annee.db"); shutil.copy2(FIN, f2)
    cmd = "from app.fin_annee import schema; print(schema.rollback('%s'))" % f2
    t = time.perf_counter(); r, _ = lancer([PY, "-c", cmd], cwd=ROOT, env={"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}); mesure("D2. schema.rollback (durée)", time.perf_counter() - t)
    verifie("D2", "schema.rollback (commande de la procédure) : réussi", r.returncode == 0, (r.stderr.strip().splitlines() or ["ok"])[-1][:100])
    verifie("D2", "plus aucune table fin_* ; fichier toujours présent", tables_fin(f2) == [] and os.path.exists(f2), "%s" % ko(taille(f2)))
    sd = sqlite3.connect(":memory:").execute("PRAGMA secure_delete").fetchone()[0]; mesure("D2. SQLite de ce poste : PRAGMA secure_delete par défaut", "%s (%s)" % (sd, sqlite3.sqlite_version))
    residu = fond_masque(open(f2, "rb").read()); mesure("D2. libellés bancaires encore lisibles après schema.rollback (ce poste)", residu)
    # démonstration : le même retour arrière avec une SQLite SANS effacement sécurisé des pages libres (réglage qui dépend de la bibliothèque de l'image)
    f2b = os.path.join(d2, "sans-secure-delete.db"); shutil.copy2(FIN, f2b)
    code = ("import sqlite3; from app.fin_annee import schema as s; c=sqlite3.connect('%s', isolation_level=None); c.execute('PRAGMA secure_delete=0'); c.execute('BEGIN IMMEDIATE')\n"
            "for x in s.ROLLBACK_V8+s.ROLLBACK_V7+s.ROLLBACK_V6+s.ROLLBACK_V5+s.ROLLBACK_V4+s.ROLLBACK_V3+s.ROLLBACK_V2+s.ROLLBACK_V1: c.execute(x)\n"
            "c.execute('COMMIT'); c.close()") % f2b
    r, _ = lancer([PY, "-c", code], cwd=ROOT, env={"PATH": "/usr/bin:/bin"}); lisible = fond_masque(open(f2b, "rb").read())
    verifie("D2", "SANS effacement sécurisé, les tables supprimées laissent les libellés bancaires lisibles dans le fichier (%s) — d'où le VACUUM ajouté à la procédure" % ko(taille(f2b)), r.returncode == 0 and lisible)
    for cible in (f2, f2b):
        r, dtv = lancer([PY, "-c", "import sqlite3; c=sqlite3.connect('%s'); c.execute('VACUUM'); c.close()" % cible], cwd=ROOT, env={"PATH": "/usr/bin:/bin"})
        verifie("D2", "après VACUUM (%s) : plus aucun libellé, nom ni IBAN dans le fichier (%s)" % (os.path.basename(cible), ko(taille(cible))), r.returncode == 0 and not fond_masque(open(cible, "rb").read()))
    mesure("D2. VACUUM après rollback (durée)", dtv)
    # ---- niveau 3 : supprimer le fichier, puis réactiver (repart de zéro) et restaurer la sauvegarde JSON
    n3 = [f for f, _, _ in listing(DATA) if f.startswith("fin-annee")]
    for f in n3: os.remove(os.path.join(DATA, f))                                                   # la procédure : « supprimer /data/fin-annee.db (et ses éventuels -wal/-shm) » — dans le dossier fictif
    verifie("D3", "fichier(s) %s supprimé(s) ; timebilling.db seule restante" % n3, [f for f, _, _ in listing(DATA)] == ["timebilling.db"])
    s3 = Serveur("D3-reactive", drapeau=True); c3 = s3.c; c3.connecter()
    r = c3.get("/fin-annee"); verifie("D3", "réactivation : l'écran s'ouvre, fin-annee.db recréé, vide (aucun relevé)", r.status_code == 200 and os.path.exists(FIN) and "Aucun relevé" in r.get_data(as_text=True) or "aucun relevé" in r.get_data(as_text=True).lower())
    verifie("D3", "base recréée : 0 mouvement", sqlite3.connect("file:%s?mode=ro" % FIN, uri=True).execute("SELECT COUNT(*) FROM fin_mouvement").fetchone()[0] == 0)
    s3.arreter()
    # restauration du JSON dans cette base recréée (déjà migrée mais vide) : commande de la procédure corrigée (serveur arrêté)
    r, dt = lancer(["/bin/bash", "-c", "umask 077; %s -c \"from app.fin_annee import sauvegarde; print(sauvegarde.restaurer('%s', open('%s','rb').read()))\"" % (PY, FIN, jfile)], cwd=ROOT)
    verifie("D3", "restauration du JSON dans la base recréée et vide", r.returncode == 0, r.stdout.strip() or r.stderr.strip()[-100:])
    from app.fin_annee import sauvegarde
    verifie("D3", "base restaurée = base d'origine (toutes les tables fin_*)", json.loads(sauvegarde.exporter(FIN))["tables"] == doc["tables"])
    s3b = Serveur("D3b-restaure", drapeau=True); c3b = s3b.c; c3b.connecter()
    h = c3b.get("/fin-annee/vue-ensemble").get_data(as_text=True)
    verifie("D3", "après restauration : la Vue d'ensemble affiche de nouveau les données (relevés, rapprochements)", "Aucun relevé" not in h and c3b.get("/fin-annee/grand-livre").status_code == 200)
    cb = c3b.get("/fin-annee/sauvegarde.json"); d_new = json.loads(cb.corps)["tables"]
    verifie("D3", "nouveau JSON Fin d'année identique à l'ancien (round-trip)", d_new == doc["tables"])
    s3b.arreter()
    # ---- niveau 4 : retour au code précédent (rc50) sur les mêmes données, fin-annee.db présent
    old = os.path.join(WORK, "code-rc50"); os.makedirs(old, mode=0o700)
    g = subprocess.run(["git", "-C", ROOT, "archive", RC50, "app", "requirements.lock"], capture_output=True)
    if g.returncode == 0: import tarfile; tarfile.open(fileobj=io.BytesIO(g.stdout)).extractall(old, filter="data")
    verifie("D4", "ancien code 9.2-rc50 extrait (lecture seule du dépôt, aucun checkout)", g.returncode == 0 and os.path.isdir(os.path.join(old, "app")) and not os.path.exists(os.path.join(old, "app", "fin_annee")), g.stderr.decode()[:100])
    verifie("D4", "fin-annee.db présent dans le dossier de données de l'ancien code", os.path.exists(FIN))
    so = Serveur("D4-ancien", code=old, drapeau=True, extra_env={})                                     # même drapeau allumé : l'ancien code ne le connaît pas
    mesure("D4. démarrage de l'ancien code (durée)", so.duree_demarrage); co = so.c; co.connecter()
    verifie("D4", "ancien code : tableau de bord 200, /fin-annee → 404, pas d'onglet", co.get("/").status_code == 200 and co.get("/fin-annee").status_code == 404 and sans_fin_navigation(co, False))
    verifie("D4", "ancien code : PDF des factures identiques à l'état de départ", pdfs(co, A["ids"]) == A["pdf"])
    verifie("D4", "ancien code : santé identique", so.sante == A["sante"], so.sante.strip())
    sha_av = sha(FIN); so.arreter(); verifie("D4", "ancien code : fin-annee.db ignoré (non modifié)", sha(FIN) == sha_av)
    verifie("D4", "empreinte métier après l'ancien code : égale à E0", emp.comparer(A["ref"], DB) == [])
    return d_new


# ================================================================================================================================================================================== F. volume
def phase_f():
    print("\nF. Volume : un relevé annuel de 2 400 mouvements (200 par mois)", flush=True)
    from tests import fixtures_fin_annee as fx
    import app.app as m
    vol = os.path.join(WORK, "volume"); os.makedirs(vol, mode=0o700); vdb = os.path.join(vol, "timebilling.db")
    m.DB = vdb; m.init(); os.environ["DB_PATH"] = DB; m.DB = DB                                          # base de facturation vide, dossier à part
    stmts = []; solde = 5000000; E = fx.ecriture
    for mois in range(1, 13):
        du, au = "2026-%02d-01" % mois, "2026-%02d-%02d" % (mois, [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][mois - 1]); lignes = []
        for i in range(200):
            jour = "2026-%02d-%02d" % (mois, 1 + i % 28)
            if i % 10 == 0: lignes.append(E(jour, 150000 + i, libelle="Paiement client fictif %d-%d" % (mois, i), nom="Client Fictif %d" % (i % 17), ref_banque="V-%02d-%04d" % (mois, i)))
            else: lignes.append(E(jour, -(1000 + (i * 37) % 9000), libelle="Achat fictif %d-%d carte" % (mois, i), nom="Fournisseur Fictif %d" % (i % 23), ref_banque="V-%02d-%04d" % (mois, i)))
        stmts.append(fx.stmt(lignes, solde, du, au, identifiant="V%02d" % mois)); solde += sum(l["montant"] for l in lignes)
    fichier = fx.camt(*stmts); mesure("F. fichier camt.053 de volume (taille)", len(fichier))
    verifie("F", "fichier de volume sous la limite de 10 Mo de l'import (%s)" % ko(len(fichier)), len(fichier) < 10 * 1024 * 1024)
    sv = Serveur("F-volume", donnees=vol, drapeau=True); c = sv.c; c.connecter()
    t = time.perf_counter(); c.get("/fin-annee"); c.post("/fin-annee/releves/compte", {"iban": fx.IBAN_ESPACES}); mesure("F. première ouverture + IBAN", time.perf_counter() - t)
    t = time.perf_counter(); r = c.post("/fin-annee/releves/importer", {"releve": (io.BytesIO(fichier), "annee-volume.xml")}, content_type="multipart/form-data"); dt = time.perf_counter() - t
    h = r.get_data(as_text=True); verifie("F", "import de 2 400 mouvements : cohérent au centime", r.status_code == 200 and "cohérent au centime" in h, "%.2f s" % dt); mesure("F. import de 2 400 mouvements (12 relevés, %s)" % ko(len(fichier)), dt)
    t = time.perf_counter(); r = c.post("/fin-annee/comptes/classer"); mesure("F. classement automatique des 2 400 mouvements", time.perf_counter() - t); verifie("F", "classement : réussi", r.status_code in (200, 302))
    t = time.perf_counter(); r = c.post("/fin-annee/paiements/auto"); mesure("F. rapprochement automatique (aucune facture)", time.perf_counter() - t)
    lignes = []
    for u in ("/fin-annee", "/fin-annee/vue-ensemble", "/fin-annee/paiements", "/fin-annee/comptes", "/fin-annee/grand-livre", "/fin-annee/impot", "/fin-annee/tresorerie", "/fin-annee/et-si", "/fin-annee/sauvegarde.json", "/fin-annee/grand-livre/export.xlsx"):
        r = c.get(u); lignes.append((u, r.status_code, r.dt, len(r.corps)))
    verifie("F", "tous les écrans répondent 200 sur le gros relevé (le plus lent : %.2f s)" % max(x[2] for x in lignes), all(x[1] == 200 for x in lignes)); MES["F. écrans"] = lignes
    vf = os.path.join(vol, "fin-annee.db"); mesure("F. fin-annee.db avec 2 400 mouvements (taille)", taille(vf))
    jf = [x for x in lignes if x[0].endswith("sauvegarde.json")][0]; mesure("F. JSON Fin d'année avec 2 400 mouvements (durée, taille)", "%.2f s ; %s" % (jf[2], ko(jf[3])))
    t = time.perf_counter(); a = sqlite3.connect(vf); b = sqlite3.connect(os.path.join(vol, "copie.db")); a.backup(b); b.close(); a.close(); mesure("F. sauvegarde en ligne fin-annee.db (volume)", "%.3f s ; %s" % (time.perf_counter() - t, ko(taille(os.path.join(vol, "copie.db")))))
    sv.arreter()


# ================================================================================================================================================================================== E. clôture
def main():
    sans_volume = "--sans-volume" in sys.argv[1:]
    A = phase_a()
    s, c, mes, S_AVANT, lignes = phase_b(A)
    JSON, jfile, doc = phase_c(A, s, c)
    phase_d(A, s, c, JSON, jfile, doc)
    print("\nE. Bilan : la facturation est-elle identique avant / après toute la répétition ?", flush=True)
    e_fin = emp.empreinte(DB)
    verifie("E", "empreinte métier finale = E0 (toutes les tables métier, lignes et PDF figés ; comparer rc=0)", e_fin["tables_metier"] == A["emp"]["tables_metier"] and emp.comparer(A["ref"], DB) == [] and emp.main(["x", "comparer", A["ref"], DB]) == 0, "%d tables" % len(e_fin["tables_metier"]))
    verifie("E", "chiffres de contrôle (saisies, heures, mandats, factures par statut) identiques", e_fin["chiffres"] == A["emp"]["chiffres"], e_fin["chiffres"].get("factures_par_statut"))
    d0, n0, t0 = dump_complet(A["ref"]); d1, n1, t1 = dump_complet(DB)
    verifie("E", "empreinte STRICTE (schéma complet + toutes les lignes de toutes les tables, hors sessions/journal d'audit) : identique à E0 — %d tables, %d lignes" % (len(n0), sum(n0.values())), d0 == d1 and n0 == n1, "transitoires E0 %s → final %s" % (t0, t1))
    mesure("E. tables transitoires (sessions, échecs de connexion, audit…) : seules à avoir bougé", "%s → %s" % (t0, t1))
    sf = Serveur("E-final"); cf = sf.c; cf.connecter()
    verifie("E", "PDF des %d factures émises : octet pour octet ceux de l'état de départ" % len(A["ids"]), pdfs(cf, A["ids"]) == A["pdf"])
    rb = cf.get("/backup"); verifie("E", "JSON /backup final : tables métier identiques à l'état de départ", tables_metier_backup(rb.corps)[0] == A["backup"])
    sf.arreter()
    mesure("timebilling.db : taille finale", taille(DB)); mesure("timebilling.db : taille de départ", A["taille"])
    if not sans_volume: phase_f()
    echecs = [r for r in RES if not r[2]]
    print("\n=== MESURES ===")
    for k, v in MES.items():
        if isinstance(v, float): print("%s : %s" % (k, sec(v)))
        elif isinstance(v, int) and not isinstance(v, bool) and ("taille" in k or "octet" in k): print("%s : %s" % (k, ko(v)))
        elif isinstance(v, list):
            print("%s :" % k)
            for x in v: print("   ", "  ".join(("%.2f s" % y if isinstance(y, float) else str(y)) for y in x))
        else: print("%s : %s" % (k, v))
    print("\nDurée totale : %s ; %d contrôles, %d échec(s)" % (sec(time.perf_counter() - T0), len(RES), len(echecs)))
    for p, n, ok, d in echecs: print("ÉCHEC [%s] %s — %s" % (p, n, d))
    return 1 if echecs else 0


if __name__ == "__main__":
    sys.exit(main())
