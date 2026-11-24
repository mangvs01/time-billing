"""BILL-RC51-PREPARER — répétition de la migration rc50 -> rc51 sur une base FICTIVE, jamais la vraie.

rc51 = 9.2-rc50 (en ligne, be77084) + le module « Fin d'année » ÉTEINT par défaut. Attendu : AUCUNE différence de schéma de la base de facturation ; drapeau absent, l'application
se comporte comme rc50 (pages, PDF) et ne crée pas fin-annee.db ; drapeau allumé, fin-annee.db est créée et migrée au démarrage ; retour à rc50 possible sur les mêmes données.

Tout se passe dans un dossier temporaire privé (0700, hors dépôt, supprimé à la fin) :
  - le code rc50 est extrait de l'historique git (`git archive be77084 app`, lecture seule du dépôt, aucun checkout) ; le code rc51 est celui de ce dépôt ;
  - la base est construite PAR le code rc50 (app.init) puis remplie de données inventées (outils/generer_annee_chargee.generer_facturation : 20 mandats, 600 factures émises,
    avoirs, ~3 000 saisies, 3 brouillons), puis redémarrée une fois par rc50 (gel des PDF des factures émises, comme en exploitation) : c'est « la production rc50 » fictive ;
  - chaque démarrage est un court sous-processus au premier plan (import de app.app, client de test Flask) : aucun conteneur, aucun port, aucun réseau, aucun déploiement ;
  - les essais qui se connectent (la connexion écrit au journal) tournent sur des COPIES, chacune dans son propre dossier.
Contrôles :
  A. code rc50 extrait (version 9.2-rc50, sans app/fin_annee) ; base neuve rc50 et base neuve rc51 : même schéma ;
  B. rc51 démarre sur la base rc50, drapeau absent : schéma, comptes de lignes et empreinte métier identiques ; /fin-annee 404 ; aucun fin-annee.db ;
  C. rc51 drapeau absent, connecté : version 9.2-rc51, mêmes pages (à la version et aux jetons près) et mêmes PDF (factures émises et brouillons) que rc50 ; /fin-annee 404 connecté aussi ;
  D. rc51 drapeau ALLUMÉ : fin-annee.db créée au démarrage, version = dernière migration, droits 0600, schéma = migration neuve ; base de facturation inchangée ; module accessible
     connecté ; PDF identiques à rc50 ;
  E. retour arrière : drapeau éteint de nouveau (404, fin-annee.db non touché) ; code rc50 sur les mêmes données avec fin-annee.db présent ET le drapeau posé : 404, pages et PDF de rc50,
     fin-annee.db non touché, schéma de facturation inchangé.
Usage : /root/venvs/rc25-test-venv/bin/python -I outils/repeter_migration_rc51.py [--json]     Code retour 0 = tout est conforme.
"""
import atexit, hashlib, io, json, os, re, shutil, sqlite3, subprocess, sys, tarfile, tempfile

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
RC50 = "be77084"                       # 9.2-rc50, en ligne depuis le 22/11/2026 (ligne de production avant la fusion de Fin d'année)
V50, V51 = "9.2-rc50", "9.2-rc51"
TRANSITOIRES = ("audit", "web_sessions", "login_failures", "kept_forms", "auth_credentials", "sqlite_sequence")
MOT_DE_PASSE = "mot-de-passe-de-test-123"
ENV_BASE = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "SECRET_KEY": "k" * 40, "APP_PASSWORD": MOT_DE_PASSE, "COOKIE_SECURE": "0", "INVOICE_CHECK_WORDS": ""}
FIN_URLS = (("GET", "/fin-annee"), ("GET", "/fin-annee/vue-ensemble"), ("GET", "/fin-annee/sauvegarde.json"), ("POST", "/fin-annee/releves/importer"))
RES = []

# Sonde lancée dans un processus neuf, sur le code de %(code)s et la base %(db)s : statuts Fin d'année sans connexion ; si connecter : version, pages (empreinte du HTML normalisé :
# nonce, jetons de formulaire et numéro de version neutralisés), PDF (factures émises et brouillons ; dates et identifiant du PDF neutralisés). Rien d'autre n'est écrit que ce
# qu'écrit une connexion (journal, session).
SONDE = r'''
import sys, json, hashlib, re, sqlite3, warnings; sys.dont_write_bytecode = True; sys.path.insert(0, %(code)r); warnings.filterwarnings("ignore")
import app.app as m
m.APP.config["TESTING"] = True
def norm(b):
    t = b.decode("utf-8", "replace"); t = re.sub(r'nonce="[^"]*"', 'nonce="N"', t); t = re.sub(r"nonce-[A-Za-z0-9_\-]+", "nonce-N", t)
    t = re.sub(r'(name="(?:uid|new_uid|csrf[^"]*|_token|form_token)"[^>]*value=")[^"]*"', r'\1X"', t); t = re.sub(r'(value=")[A-Za-z0-9_\-]{12}(" name="(?:uid|new_uid)")', r'\1X\2', t)
    return re.sub(r"9\.2-rc\d+", "9.2-rcNN", t).encode()
def norm_pdf(b):
    b = re.sub(rb"/(CreationDate|ModDate) \(D:[^)]*\)", b"/\\1 (D:X)", re.sub(rb"/ID\s*\[\s*<[0-9A-Fa-f]+>\s*<[0-9A-Fa-f]+>\s*\]", b"/ID [<X> <X>]", b))
    return re.sub(rb"9\.2-rc\d+", b"9.2-rcNN", b)
anon = m.APP.test_client(); out = {"version": m.VERSION}
out["fin_anonyme"] = {mt + " " + u: getattr(anon, mt.lower())(u).status_code for mt, u in %(fin)r}
try:
    from app import fin_annee; out["drapeau"] = fin_annee.enabled()
except ImportError: out["drapeau"] = None          # code rc50 : le module n'existe pas
if %(connecter)r:
    c = m.APP.test_client(); out["login"] = c.post("/login", data={"username": m.SEC["user"], "password": %(pw)r}).status_code
    out["health"] = c.get("/health").get_json().get("version")
    out["fin_connecte"] = c.get("/fin-annee/vue-ensemble").status_code
    out["pages"] = {}
    for u in ("/?tab=dashboard", "/?tab=time", "/?tab=mandates", "/?tab=billing", "/?tab=archive", "/?tab=settings", "/calendrier", "/entries", "/historique"):
        r = c.get(u); out["pages"][u] = [r.status_code, hashlib.sha256(norm(r.data)).hexdigest()]
    cx = sqlite3.connect("file:%%s?mode=ro" %% %(db)r, uri=True)
    ids = [x[0] for x in cx.execute("SELECT id FROM invoices WHERE status='issued' ORDER BY id LIMIT 3")] + [x[0] for x in cx.execute("SELECT id FROM invoices WHERE status='issued' ORDER BY id DESC LIMIT 2")]
    ids += [x[0] for x in cx.execute("SELECT id FROM invoices WHERE status='draft' ORDER BY id")]; cx.close()
    out["pdf"] = {}
    for i in ids:
        r = c.get("/invoice/%%d.pdf" %% i); out["pdf"][str(i)] = [r.status_code, r.data[:5] == b"%%PDF-", hashlib.sha256(norm_pdf(r.data)).hexdigest()]
print(json.dumps(out))
'''


def verifie(nom, cond, detail=""):
    RES.append((nom, bool(cond), str(detail)))
    print("  %s %s%s" % ("OK    " if cond else "ÉCHEC ", nom, (" — " + str(detail)) if detail else ""), flush=True)
    return bool(cond)


def sha_fichier(p):
    with open(p, "rb") as f: return hashlib.sha256(f.read()).hexdigest()


def empreinte_schema(chemin):
    """SHA-256 des objets du schéma (type, nom, table, SQL), triés, hors objets internes sqlite_* ; et leur nombre."""
    c = sqlite3.connect("file:%s?mode=ro" % chemin, uri=True)
    try: objets = c.execute("SELECT type,name,tbl_name,COALESCE(sql,'') FROM sqlite_master WHERE name NOT LIKE 'sqlite\\_%' ESCAPE '\\' ORDER BY type,name").fetchall()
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


def copier(source, dossier):
    """Copie cohérente (API de sauvegarde SQLite, source en lecture seule) dans un NOUVEAU dossier, sous le nom timebilling.db ; fin-annee.db voisine copiée aussi si elle existe."""
    os.makedirs(dossier, mode=0o700); cible = os.path.join(dossier, "timebilling.db")
    for src, dst in ((source, cible), (os.path.join(os.path.dirname(source), "fin-annee.db"), os.path.join(dossier, "fin-annee.db"))):
        if not os.path.exists(src): continue
        s = sqlite3.connect("file:%s?mode=ro" % src, uri=True); d = sqlite3.connect(dst)
        try: s.backup(d)
        finally: d.close(); s.close()
        os.chmod(dst, 0o600)
    return cible


def sonder(code, base, drapeau=False, connecter=False):
    """Démarre le code de `code` sur `base` (processus neuf) ; -> (code retour, sortie de la sonde ou {'erreur': …})."""
    env = dict(ENV_BASE, DB_PATH=base)
    if drapeau: env["FIN_ANNEE_ENABLED"] = "1"
    script = SONDE % {"code": code, "db": base, "fin": FIN_URLS, "connecter": connecter, "pw": MOT_DE_PASSE}
    r = subprocess.run([sys.executable, "-I", "-c", script], env=env, capture_output=True, text=True, timeout=300, cwd=os.path.dirname(base))
    try: return r.returncode, json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError): return r.returncode, {"erreur": (r.stdout + r.stderr)[-500:]}


def statuts(s, cle="fin_anonyme"): return set((s.get(cle) or {}).values())


def main(argv):
    json_out = "--json" in argv
    if [a for a in argv if a != "--json"]: sys.exit("usage : repeter_migration_rc51.py [--json]")
    travail = os.path.realpath(tempfile.mkdtemp(prefix="rc51-repet-"))
    if travail == ROOT or travail.startswith(ROOT + os.sep) or travail.startswith(("/opt/", "/data")): sys.exit("dossier de travail refusé : " + travail)
    atexit.register(shutil.rmtree, travail, True); os.chmod(travail, 0o700)
    from app.fin_annee import schema
    derniere = schema.MIGRATIONS[-1][0]
    print("Répétition rc50 (%s) -> rc51 (ce dépôt) — base fictive ; dossier temporaire privé ; schéma Fin d'année cible : v%d" % (RC50, derniere), flush=True)

    # ---- A. code rc50, bases neuves
    code50 = os.path.join(travail, "code-rc50"); os.makedirs(code50, mode=0o700)
    g = subprocess.run(["git", "-C", ROOT, "archive", RC50, "app"], capture_output=True)
    if g.returncode == 0: tarfile.open(fileobj=io.BytesIO(g.stdout)).extractall(code50, filter="data")
    v = re.search(r'^VERSION="([^"]+)"', open(os.path.join(code50, "app", "app.py"), encoding="utf-8").read(), re.M) if g.returncode == 0 else None
    if not verifie("A1 code rc50 extrait par git archive %s (version %s, sans app/fin_annee)" % (RC50, v and v.group(1)), g.returncode == 0 and v and v.group(1) == V50 and not os.path.exists(os.path.join(code50, "app", "fin_annee")), g.stderr.decode()[:200]):
        return 1
    n50 = os.path.join(travail, "neuve-rc50", "timebilling.db"); n51 = os.path.join(travail, "neuve-rc51", "timebilling.db")
    for d in (n50, n51): os.makedirs(os.path.dirname(d), mode=0o700)
    r50, s50 = sonder(code50, n50); r51, s51 = sonder(ROOT, n51)
    verifie("A2 base neuve créée par rc50 (version %s) et par rc51 (version %s)" % (s50.get("version"), s51.get("version")), r50 == 0 and r51 == 0 and s50.get("version") == V50 and s51.get("version") == V51, (s50.get("erreur") or "") + (s51.get("erreur") or ""))
    e50, k50 = empreinte_schema(n50); e51, _ = empreinte_schema(n51)
    verifie("A3 même schéma pour une base neuve rc50 et rc51 (%d objets)" % k50, e50 == e51, "%s… / %s…" % (e50[:16], e51[:16]))
    verifie("A4 rc51 drapeau absent : aucun fin-annee.db à côté de la base neuve", not os.path.exists(os.path.join(os.path.dirname(n51), "fin-annee.db")))

    # ---- « production rc50 » fictive
    prod = os.path.join(travail, "prod", "timebilling.db"); os.makedirs(os.path.dirname(prod), mode=0o700)
    r, s = sonder(code50, prod)
    if r: sys.exit("création de la base fictive par rc50 impossible : %s" % s)
    from outils import generer_annee_chargee as gen
    gen.generer_facturation(prod)
    r, s = sonder(code50, prod)          # 2e démarrage par rc50 : gel des PDF des factures émises, comme une base réelle l'a déjà fait
    if r: sys.exit("redémarrage rc50 impossible : %s" % s)
    sch0, nobj0 = empreinte_schema(prod); cpt0 = comptes(prod); met0 = empreinte_metier(prod)
    verifie("A5 base « production rc50 » fictive : %d objets de schéma, %d factures, %d saisies, %d instantanés PDF" % (nobj0, cpt0.get("invoices", 0), cpt0.get("entries", 0), cpt0.get("invoice_snapshots", 0)),
            cpt0.get("invoices", 0) >= 600 and cpt0.get("entries", 0) >= 1000 and cpt0.get("invoice_snapshots", 0) >= 600)
    r, ref = sonder(code50, copier(prod, os.path.join(travail, "sonde-rc50")), connecter=True)
    verifie("A6 référence rc50 connectée : version %s, connexion 302, pages 200, PDF lisibles" % ref.get("version"),
            r == 0 and ref.get("version") == V50 and ref.get("login") == 302 and ref.get("pages") and all(p[0] == 200 for p in ref["pages"].values()) and ref.get("pdf") and all(p[0] == 200 and p[1] for p in ref["pdf"].values()),
            ref.get("erreur") or "%d pages, %d PDF" % (len(ref.get("pages") or {}), len(ref.get("pdf") or {})))

    # ---- B. migration = démarrage rc51 drapeau absent
    migr = copier(prod, os.path.join(travail, "migree")); fin = os.path.join(os.path.dirname(migr), "fin-annee.db")
    r, s = sonder(ROOT, migr)
    verifie("B1 rc51 démarre sur la base rc50, drapeau absent (version %s, drapeau lu : %s)" % (s.get("version"), s.get("drapeau")), r == 0 and s.get("version") == V51 and s.get("drapeau") is False, s.get("erreur", ""))
    verifie("B2 drapeau absent : /fin-annee (GET et POST, sans connexion) répond 404 partout", statuts(s) == {404}, s.get("fin_anonyme"))
    verifie("B3 drapeau absent : aucun fichier fin-annee.db créé", not os.path.exists(fin))
    sch1, _ = empreinte_schema(migr); cpt1 = comptes(migr)
    verifie("B4 AUCUNE différence de schéma de la base de facturation (rc50 -> rc51)", sch1 == sch0, "%s… -> %s…" % (sch0[:16], sch1[:16]))
    ecarts = {t: (cpt0[t], cpt1.get(t)) for t in cpt0 if cpt0[t] != cpt1.get(t)}
    verifie("B5 comptes de lignes identiques pour les %d tables (aucune écriture au démarrage)" % len(cpt0), not ecarts and set(cpt1) == set(cpt0), ecarts or "%d lignes" % sum(cpt0.values()))
    verifie("B6 empreinte métier de la facturation identique", empreinte_metier(migr) == met0, "%d tables métier" % len(met0))

    # ---- C. rc51 drapeau absent, connecté, comparé à rc50
    copie_off = copier(migr, os.path.join(travail, "sonde-rc51-eteint"))
    r, off = sonder(ROOT, copie_off, connecter=True)
    verifie("C1 rc51 drapeau absent connecté : /health = %s, /fin-annee 404 même connecté" % off.get("health"), r == 0 and off.get("health") == V51 and off.get("login") == 302 and off.get("fin_connecte") == 404, off.get("erreur", ""))
    diff_pages = [u for u in ref.get("pages", {}) if (off.get("pages") or {}).get(u) != ref["pages"][u]]
    verifie("C2 mêmes pages que rc50, octet pour octet à la version et aux jetons près (%d écrans)" % len(ref.get("pages", {})), bool(ref.get("pages")) and not diff_pages, diff_pages)
    diff_pdf = [i for i in ref.get("pdf", {}) if (off.get("pdf") or {}).get(i) != ref["pdf"][i]]
    verifie("C3 mêmes PDF que rc50 (%d factures émises et brouillons)" % len(ref.get("pdf", {})), bool(ref.get("pdf")) and not diff_pdf, diff_pdf)
    verifie("C4 aucun fin-annee.db créé par la session connectée drapeau absent", not os.path.exists(os.path.join(os.path.dirname(copie_off), "fin-annee.db")))

    # ---- D. allumage : démarrage rc51 drapeau allumé sur la base migrée
    r, s = sonder(ROOT, migr, drapeau=True)
    verifie("D1 drapeau allumé : démarrage 0, drapeau lu = allumé, plus aucun 404 (connexion exigée)", r == 0 and s.get("drapeau") is True and statuts(s) and 404 not in statuts(s), s.get("fin_anonyme") or s.get("erreur"))
    verifie("D2 fin-annee.db créée AU DÉMARRAGE, à côté de la base", os.path.exists(fin))
    vfin = schema.version(fin) if os.path.exists(fin) else 0
    verifie("D3 fin-annee.db migrée : version du schéma = v%d" % derniere, vfin == derniere, "v%s" % vfin)
    verifie("D4 fin-annee.db en mode 0600", os.path.exists(fin) and (os.stat(fin).st_mode & 0o777) == 0o600, oct(os.stat(fin).st_mode & 0o777) if os.path.exists(fin) else "absent")
    neuf = os.path.join(travail, "fin-neuve.db"); schema.migrate(neuf)
    ef, nf = empreinte_schema(fin) if os.path.exists(fin) else ("", 0)
    verifie("D5 schéma de fin-annee.db = migration neuve indépendante (%d objets)" % nf, ef == empreinte_schema(neuf)[0])
    sch2, _ = empreinte_schema(migr); cpt2 = comptes(migr)
    verifie("D6 base de facturation inchangée après l'allumage (schéma, comptes, métier)", sch2 == sch0 and cpt2 == cpt0 and empreinte_metier(migr) == met0,
            {t: (cpt0.get(t), cpt2.get(t)) for t in set(cpt0) | set(cpt2) if cpt0.get(t) != cpt2.get(t)} or "")
    copie_on = copier(migr, os.path.join(travail, "sonde-rc51-allume"))
    r, on = sonder(ROOT, copie_on, drapeau=True, connecter=True)
    verifie("D7 drapeau allumé connecté : Vue d'ensemble 200", r == 0 and on.get("login") == 302 and on.get("fin_connecte") == 200, on.get("erreur") or on.get("fin_connecte"))
    diff_pdf = [i for i in ref.get("pdf", {}) if (on.get("pdf") or {}).get(i) != ref["pdf"][i]]
    verifie("D8 drapeau allumé : mêmes PDF que rc50", bool(on.get("pdf")) and not diff_pdf, diff_pdf)

    # ---- E. retour arrière
    sha_fin = sha_fichier(fin)
    r, s = sonder(ROOT, migr)
    verifie("E1 drapeau éteint de nouveau, fin-annee.db présent : démarrage 0, /fin-annee 404 partout", r == 0 and s.get("drapeau") is False and statuts(s) == {404}, s.get("fin_anonyme") or s.get("erreur"))
    verifie("E2 fin-annee.db non touché par ce démarrage (SHA-256)", sha_fichier(fin) == sha_fin)
    copie_ret = copier(migr, os.path.join(travail, "sonde-retour-rc50")); fin_ret = os.path.join(os.path.dirname(copie_ret), "fin-annee.db"); sha_ret = sha_fichier(fin_ret)
    r, back = sonder(code50, copie_ret, drapeau=True, connecter=True)
    verifie("E3 code rc50 sur les mêmes données, fin-annee.db présent et drapeau posé : version %s, /fin-annee 404 (connecté ou non)" % back.get("version"),
            r == 0 and back.get("version") == V50 and statuts(back) == {404} and back.get("fin_connecte") == 404, back.get("erreur", ""))
    verifie("E4 code rc50 : mêmes pages et mêmes PDF qu'avant la migration", back.get("pages") == ref.get("pages") and back.get("pdf") == ref.get("pdf"),
            [u for u in ref.get("pages", {}) if (back.get("pages") or {}).get(u) != ref["pages"][u]] + [i for i in ref.get("pdf", {}) if (back.get("pdf") or {}).get(i) != ref["pdf"][i]])
    verifie("E5 code rc50 : fin-annee.db ignoré (non modifié) ; schéma de facturation identique à rc50", sha_fichier(fin_ret) == sha_ret and empreinte_schema(copie_ret)[0] == sch0)
    verifie("E6 base « production rc50 » d'origine jamais modifiée par la répétition (schéma, comptes, métier)", empreinte_schema(prod)[0] == sch0 and comptes(prod) == cpt0 and empreinte_metier(prod) == met0)

    ok = all(x[1] for x in RES)
    print("\nRésultat : %d contrôles, %d échec(s) -> %s" % (len(RES), sum(1 for x in RES if not x[1]), "CONFORME" if ok else "NON CONFORME"), flush=True)
    if json_out: print(json.dumps({"ok": ok, "rc50": RC50, "version_fin": derniere, "comptes_facturation": cpt0, "empreinte_schema_facturation": sch0, "controles": RES}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
