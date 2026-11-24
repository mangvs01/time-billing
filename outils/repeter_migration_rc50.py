"""BILL-RC50-REPETITION — répétition de la migration « Fin d'année » (rc50) sur une COPIE de base, jamais la vraie.

Tout se passe dans un dossier temporaire privé (0700, hors dépôt, supprimé à la fin). Source de la copie :
  - par défaut une base de facturation FICTIVE générée ici (app.init() puis outils/generer_annee_chargee.generer_facturation : 20 mandats, 600 factures, avoirs, saisies) ;
  - ou --base CHEMIN : une sauvegarde à copier (lue en lecture seule via l'API de sauvegarde SQLite ; l'original n'est jamais modifié, son SHA-256 est contrôlé avant/après).
Aucun conteneur, aucun port, aucun réseau, aucun déploiement. Les démarrages de l'application sont de courts sous-processus au premier plan (import de app.app).

Contrôles :
  1. drapeau absent (état par défaut) : tout /fin-annee répond 404 (GET et POST, sans connexion), aucun fichier fin-annee.db, FIN_ANNEE_ENABLED absent des fichiers de déploiement (Dockerfile, docker-compose.yml) ;
  2. migration par le démarrage drapeau allumé sur la copie : fin-annee.db créé, version = dernière version du paquet ;
  3. empreinte de schéma : base de facturation identique avant/après (SHA-256 de sqlite_master) ; fin-annee.db identique à celle d'une migration neuve, idempotente (2e passage), et atteinte depuis
     chaque état antérieur (v1, v1-v2, …) ;
  4. comptes de lignes avant/après PAR TABLE : tables de facturation inchangées (tables transitoires audit/web_sessions/… signalées à part), tables fin_* vides sauf fin_meta ;
  5. empreinte métier (outils/empreinte_metier) de la facturation identique ;
  6. drapeau éteint de nouveau, fin-annee.db présent : application sans route Fin d'année, facturation inchangée ; retour arrière schema.rollback : plus aucune table fin_*, facturation inchangée.
Usage : /root/venvs/rc25-test-venv/bin/python -I outils/repeter_migration_rc50.py [--base SAUVEGARDE] [--json]     Code retour 0 = tout est conforme.
"""
import atexit, hashlib, json, os, shutil, sqlite3, subprocess, sys, tempfile

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TRANSITOIRES = ("audit", "web_sessions", "login_failures", "kept_forms", "sqlite_sequence")
ENV_BASE = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "SECRET_KEY": "k" * 40, "APP_PASSWORD": "mot-de-passe-de-test-123", "COOKIE_SECURE": "0", "INVOICE_CHECK_WORDS": ""}
RES = []


def verifie(nom, cond, detail=""):
    RES.append((nom, bool(cond), str(detail)))
    print("  %s %s%s" % ("OK    " if cond else "ÉCHEC ", nom, (" — " + str(detail)) if detail else ""), flush=True)
    return bool(cond)


def sha_fichier(p):
    with open(p, "rb") as f: return hashlib.sha256(f.read()).hexdigest()


def empreinte_schema(chemin):
    """SHA-256 des objets du schéma (type, nom, table, SQL), triés, hors tables internes sqlite_*."""
    c = sqlite3.connect("file:%s?mode=ro" % chemin, uri=True)
    try:
        objets = c.execute("SELECT type,name,tbl_name,COALESCE(sql,'') FROM sqlite_master WHERE name NOT LIKE 'sqlite\\_%' ESCAPE '\\' ORDER BY type,name").fetchall()
    finally: c.close()
    return hashlib.sha256(json.dumps(objets).encode()).hexdigest(), len(objets)


def comptes(chemin):
    c = sqlite3.connect("file:%s?mode=ro" % chemin, uri=True)
    try:
        noms = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\' ORDER BY name")]
        return {n: c.execute('SELECT COUNT(*) FROM "%s"' % n.replace('"', '""')).fetchone()[0] for n in noms}
    finally: c.close()


def empreinte_metier(chemin):
    from outils import empreinte_metier as emp
    c = emp.ouvrir(chemin)
    try: return {t: emp.empreinte_table(c, t) for t in emp.TABLES_METIER}
    finally: c.close()


def copier(source, cible):
    """Copie cohérente par l'API de sauvegarde SQLite (source ouverte en lecture seule)."""
    s = sqlite3.connect("file:%s?mode=ro" % source, uri=True); d = sqlite3.connect(cible)
    try: s.backup(d)
    finally: d.close(); s.close()
    os.chmod(cible, 0o600)


def demarrer(base, drapeau, fin_db=None):
    """Démarre l'application (import de app.app) dans un processus neuf sur la copie ; renvoie (code, sortie JSON : drapeau lu, statuts HTTP de 4 URL Fin d'année sans connexion)."""
    env = dict(ENV_BASE, DB_PATH=base)
    if drapeau: env["FIN_ANNEE_ENABLED"] = "1"
    if fin_db: env["FIN_ANNEE_DB_PATH"] = fin_db
    code = ("import sys, json; sys.path.insert(0, %r); import app.app as a; from app import fin_annee; c = a.APP.test_client(); "
            "st = {m + ' ' + u: getattr(c, m.lower())(u).status_code for m, u in (('GET', '/fin-annee'), ('GET', '/fin-annee/vue-ensemble'), ('GET', '/fin-annee/sauvegarde.json'), ('POST', '/fin-annee/releves/importer'))}; "
            "print(json.dumps({'statuts': st, 'drapeau': fin_annee.enabled()}))") % ROOT
    r = subprocess.run([sys.executable, "-I", "-c", code], env=env, capture_output=True, text=True, timeout=180, cwd=os.path.dirname(base))
    try: sortie = json.loads(r.stdout.strip().splitlines()[-1])
    except Exception: sortie = {"statuts": None, "drapeau": None, "stderr": r.stderr[-300:]}
    return r.returncode, sortie


def generer_source(chemin):
    r = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, %r); import app.app" % ROOT], env=dict(ENV_BASE, DB_PATH=chemin), capture_output=True, text=True, timeout=180, cwd=os.path.dirname(chemin))
    if r.returncode: sys.exit("génération de la base fictive impossible : " + r.stderr[-300:])
    from outils import generer_annee_chargee as gen
    gen.generer_facturation(chemin)


def main(argv):
    args = list(argv); json_out = "--json" in args
    if json_out: args.remove("--json")
    source = None
    if "--base" in args:
        i = args.index("--base"); source = os.path.realpath(args[i + 1]); del args[i:i + 2]
    if args: sys.exit("usage : repeter_migration_rc50.py [--base SAUVEGARDE] [--json]")
    travail = os.path.realpath(tempfile.mkdtemp(prefix="rc50-repet-"))
    if travail == ROOT or travail.startswith(ROOT + os.sep) or travail.startswith(("/opt/", "/data")): sys.exit("dossier de travail refusé : " + travail)
    atexit.register(shutil.rmtree, travail, True); os.chmod(travail, 0o700)

    from app.fin_annee import schema, DB_FILENAME
    derniere = schema.MIGRATIONS[-1][0]
    copie = os.path.join(travail, "timebilling.db"); fin = os.path.join(travail, DB_FILENAME)
    if source:
        sha_src = sha_fichier(source); copier(source, copie); origine = "sauvegarde fournie (copie)"
    else:
        sha_src = None; src = os.path.join(travail, "source-fictive.db"); generer_source(src); copier(src, copie); os.remove(src); origine = "base fictive générée"
    print("Répétition rc50 — %s ; dossier temporaire privé ; version cible du schéma Fin d'année : v%d" % (origine, derniere), flush=True)

    # ---- mise à niveau préalable : la base fictive est générée avec des factures émises sans instantané ; le premier démarrage (drapeau absent, code rc46 inchangé) les gèle (freeze_legacy_issued).
    # Une base réelle l'a déjà fait : on le joue AVANT de mesurer le départ pour que les écarts ne viennent que de Fin d'année.
    code, _ = demarrer(copie, False)
    if code: sys.exit("démarrage préalable (drapeau éteint) en échec")
    # ---- état de départ
    sch0, nobj0 = empreinte_schema(copie); cpt0 = comptes(copie); met0 = empreinte_metier(copie)
    print("A. départ : %d tables de facturation, %d lignes ; empreinte de schéma %s…" % (len(cpt0), sum(cpt0.values()), sch0[:16]), flush=True)
    verifie("A1 copie non vide (au moins 500 lignes sur invoices+entries)", cpt0.get("invoices", 0) + cpt0.get("entries", 0) >= 500, "invoices=%s entries=%s" % (cpt0.get("invoices"), cpt0.get("entries")))
    verifie("A2 aucune table fin_* ni fin-annee.db au départ", not [t for t in cpt0 if t.startswith("fin_")] and not os.path.exists(fin))

    # ---- 1. drapeau absent
    code, s = demarrer(copie, False)
    verifie("B1 démarrage drapeau absent : code 0, drapeau lu = éteint", code == 0 and s.get("drapeau") is False, s)
    verifie("B2 drapeau absent : /fin-annee (GET et POST, sans connexion) répond 404 partout", bool(s.get("statuts")) and set(s["statuts"].values()) == {404}, s.get("statuts"))
    verifie("B3 drapeau absent : aucun fichier fin-annee.db créé", not os.path.exists(fin))
    for nom in ("Dockerfile", "docker-compose.yml"):
        p = os.path.join(ROOT, nom); txt = open(p, encoding="utf-8").read() if os.path.exists(p) else ""
        verifie("B4 %s ne contient pas FIN_ANNEE_ENABLED (éteint par défaut)" % nom, "FIN_ANNEE_ENABLED" not in txt)

    # ---- 2. migration par le démarrage drapeau allumé
    code, s = demarrer(copie, True)
    verifie("C1 démarrage drapeau allumé : code 0, plus aucun 404 (connexion exigée)", code == 0 and s.get("drapeau") is True and bool(s.get("statuts")) and 404 not in s["statuts"].values(), s.get("statuts"))
    verifie("C2 fin-annee.db créé à côté de la base", os.path.exists(fin))
    v = schema.version(fin) if os.path.exists(fin) else 0
    verifie("C3 version du schéma = dernière version (v%d)" % derniere, v == derniere, "v%s" % v)
    verifie("C4 fin-annee.db en mode 0600", os.path.exists(fin) and (os.stat(fin).st_mode & 0o777) == 0o600, oct(os.stat(fin).st_mode & 0o777) if os.path.exists(fin) else "absent")

    # ---- 3. empreintes de schéma
    sch1, _ = empreinte_schema(copie)
    verifie("D1 schéma de la base de facturation identique avant/après", sch1 == sch0, "%s… -> %s…" % (sch0[:16], sch1[:16]))
    ef, nf = empreinte_schema(fin)
    neuf = os.path.join(travail, "neuf.db"); schema.migrate(neuf); en, _ = empreinte_schema(neuf)
    verifie("D2 fin-annee.db = migration neuve indépendante", ef == en, "%d objets, %s…" % (nf, ef[:16]))
    schema.migrate(fin); ef2, _ = empreinte_schema(fin)
    verifie("D3 migration idempotente (2e passage : même empreinte, même version)", ef2 == ef and schema.version(fin) == derniere)
    orig = schema.MIGRATIONS; mauvais = []
    try:
        for k in range(1, len(orig)):
            p = os.path.join(travail, "etat-v%d.db" % k); schema.MIGRATIONS = orig[:k]; schema.migrate(p); schema.MIGRATIONS = orig; schema.migrate(p)
            if empreinte_schema(p)[0] != en or schema.version(p) != derniere: mauvais.append(k)
    finally: schema.MIGRATIONS = orig
    verifie("D4 montée depuis chaque état antérieur (v1..v%d -> v%d) = migration neuve" % (derniere - 1, derniere), not mauvais, "états en écart : %s" % mauvais if mauvais else "%d états rejoués" % (len(orig) - 1))

    # ---- 4. comptes de lignes par table
    cpt1 = comptes(copie); metier = [t for t in cpt0 if t not in TRANSITOIRES]
    ecarts = {t: (cpt0[t], cpt1.get(t)) for t in metier if cpt0[t] != cpt1.get(t)}
    print("E. comptes de lignes avant -> après (tables de facturation non vides) :", flush=True)
    for t in sorted(cpt0):
        if cpt0[t] or cpt1.get(t): print("     %-28s %7d -> %7d%s" % (t, cpt0[t], cpt1.get(t, -1), "   (transitoire)" if t in TRANSITOIRES else ""), flush=True)
    verifie("E1 comptes de lignes identiques pour les %d tables de facturation hors transitoires" % len(metier), not ecarts, ecarts or "%d lignes" % sum(cpt0[t] for t in metier))
    verifie("E2 aucune table fin_* dans la base de facturation", not [t for t in cpt1 if t.startswith("fin_")])
    cf = comptes(fin); tf = [t for t in cf if t.startswith("fin_")]
    non_vides = {t: n for t, n in cf.items() if n and t not in ("fin_meta", "fin_journal")}
    print("     fin-annee.db : %d tables fin_*, lignes : %s" % (len(tf), {t: n for t, n in cf.items() if n}), flush=True)
    verifie("E3 fin-annee.db : toutes les tables fin_* vides sauf fin_meta (schema_version) et fin_journal (1 ligne de création, codes seulement)", not non_vides and cf.get("fin_meta") == 1 and cf.get("fin_journal", 0) <= 1, non_vides or "fin_meta=1, fin_journal=%s" % cf.get("fin_journal"))
    verifie("E4 tables fin_* = celles de schema.tables()", sorted(tf) == schema.tables(fin), "%d tables" % len(tf))
    verifie("E5 empreinte métier de la facturation identique", empreinte_metier(copie) == met0, "%d tables métier" % len(met0))

    # ---- 5. drapeau éteint de nouveau, puis retour arrière
    code, s = demarrer(copie, False)
    verifie("F1 drapeau éteint, fin-annee.db présent : démarrage 0, /fin-annee répond 404 partout", code == 0 and s.get("drapeau") is False and bool(s.get("statuts")) and set(s["statuts"].values()) == {404}, s)
    verifie("F2 le fichier fin-annee.db n'a pas été touché par ce démarrage", schema.version(fin) == derniere and empreinte_schema(fin)[0] == ef)
    schema.rollback(fin)
    verifie("F3 retour arrière : plus aucune table fin_*", schema.tables(fin) == [])
    verifie("F4 retour arrière : base de facturation identique (schéma, métier)", empreinte_schema(copie)[0] == sch0 and empreinte_metier(copie) == met0)
    if source: verifie("G1 la sauvegarde d'origine n'a pas été modifiée (SHA-256)", sha_fichier(source) == sha_src)

    ok = all(r[1] for r in RES)
    print("\nRésultat : %d contrôles, %d échec(s) -> %s" % (len(RES), sum(1 for r in RES if not r[1]), "CONFORME" if ok else "NON CONFORME"), flush=True)
    if json_out: print(json.dumps({"ok": ok, "version": derniere, "comptes_facturation": cpt0, "comptes_fin": cf, "empreinte_schema_facturation": sch0, "empreinte_schema_fin": ef, "controles": RES}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
