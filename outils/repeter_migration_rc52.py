"""BILL-RC52-PREPARER — répétition de la migration rc51 -> rc52 sur une base FICTIVE, jamais la vraie.

rc52 = 9.2-rc51 (en ligne depuis le 24/11/2026, `fa3370f`, Fin d'année ALLUMÉ) + la remise « AUTRES » négative (demande du propriétaire du 27/11) et son impression avant la TVA
(choix du 28/11). Attendu EXACT :
  - base de facturation : UN SEUL objet de schéma différent, le déclencheur `credit_ops_within_note` (réécrit au démarrage, plafond jamais plus bas) ; aucune table, colonne, index
    ni autre déclencheur ne change ; aucune ligne de données modifiée (comptes et empreinte métier identiques) ;
  - écrans identiques à rc51, sauf l'aide sous le champ « AUTRES » (« Un montant négatif est une remise… ») des écrans de l'accueil ; écrans Fin d'année identiques ;
  - PDF des factures existantes (sans remise) identiques à rc51, à l'octet près (dates de création et identifiant du fichier neutralisés, comme pour rc51) ;
  - `fin-annee.db` intacte (contenu, fichier) ;
  - un brouillon fictif avec remise s'imprime dans l'ordre choisi par le propriétaire (SOUS-TOTAL, libellé, TOTAL HT, TAUX TVA, TVA, TOTAL) ;
  - retour arrière : le code rc51 sur les données migrées redonne les écrans et PDF de rc51 (il garde le nouveau déclencheur, qui n'est jamais plus strict).

Tout se passe dans un dossier temporaire privé (0700, hors dépôt, supprimé à la fin) :
  - le code rc51 est extrait de l'historique git (`git archive fa3370f app`, lecture seule du dépôt, aucun checkout) ; le code rc52 est celui de ce dépôt ;
  - « la production rc51 » fictive : base construite PAR le code rc51 (app.init), remplie de données inventées (outils/generer_annee_chargee.generer_facturation : 20 mandats,
    600 factures émises, avoirs, ~2 700 saisies, 3 brouillons), redémarrée par rc51 drapeau ALLUMÉ (gel des PDF, création de fin-annee.db), puis un relevé UBS FICTIF importé et
    classé par rc51 (tests/fixtures_fin_annee_f3) pour que fin-annee.db ait un contenu ;
  - chaque démarrage est un court sous-processus au premier plan (import de app.app, client de test Flask) : aucun conteneur, aucun port, aucun réseau, aucun déploiement ;
  - les essais qui se connectent (la connexion écrit au journal) tournent sur des COPIES, chacune dans son propre dossier.
Contrôles :
  A. code rc51 extrait (version 9.2-rc51, avec app/fin_annee, sans la remise) ; bases neuves rc51 et rc52 : un seul objet différent, le déclencheur ;
  B. rc52 démarre sur la base rc51, drapeau allumé (comme en production) : un seul objet de schéma différent, le déclencheur réécrit = celui d'une base neuve rc52 ;
     comptes de lignes et empreinte métier identiques ; fin-annee.db intacte ; 2e démarrage : plus rien ne change ;
  C. rc52 connecté : version 9.2-rc52 ; mêmes écrans que rc51 une fois l'aide « AUTRES » ramenée à son texte d'avant (et cette aide présente sur chaque écran de l'accueil) ;
     mêmes PDF ; brouillon fictif avec remise imprimé dans l'ordre du propriétaire ;
  E. retour arrière : drapeau éteint (404, fin-annee.db non touchée) ; code rc51 sur les données migrées, drapeau allumé : version 9.2-rc51, écrans et PDF de rc51, fin-annee.db
     intacte, déclencheur rc52 conservé, base d'origine jamais modifiée.
Usage : /root/venvs/rc25-test-venv/bin/python -I outils/repeter_migration_rc52.py [--json]     Code retour 0 = tout est conforme.
"""
import atexit, hashlib, io, json, os, re, shutil, sqlite3, subprocess, sys, tarfile, tempfile

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
RC51 = "fa3370f"                       # 9.2-rc51, en ligne depuis le 24/11/2026 17:16 (Fin d'année allumé)
V51, V52 = "9.2-rc51", "9.2-rc52"
DECLENCHEUR = "credit_ops_within_note"
MOT_DE_PASSE = "mot-de-passe-de-test-123"
ENV_BASE = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "SECRET_KEY": "k" * 40, "APP_PASSWORD": MOT_DE_PASSE, "COOKIE_SECURE": "0", "INVOICE_CHECK_WORDS": ""}
FIN_URLS = (("GET", "/fin-annee"), ("GET", "/fin-annee/vue-ensemble"), ("GET", "/fin-annee/sauvegarde.json"), ("POST", "/fin-annee/releves/importer"))
ACCUEIL = ("/?tab=dashboard", "/?tab=time", "/?tab=mandates", "/?tab=billing", "/?tab=archive", "/?tab=settings")
PAGES = ACCUEIL + ("/calendrier", "/entries", "/historique", "/fin-annee/vue-ensemble", "/fin-annee/paiements", "/fin-annee/comptes", "/fin-annee/grand-livre",
                   "/fin-annee/impot", "/fin-annee/tresorerie")
# SEULE différence d'écran attendue (BILLING-AUTRES-NEGATIF) : l'aide sous le champ « AUTRES » du formulaire de brouillon de l'accueil, et le champ sans minimum (signe moins)
AIDE_RC52 = ('<input name="other_amount" type="number" step="0.01" value="0"><div class="hint">Un montant négatif est une remise (geste commercial). Le libellé est imprimé sur la facture.</div>')
AIDE_RC51 = '<input name="other_amount" type="number" step="0.01" min="0" value="0">'
# brouillon fictif avec remise (C6) : le premier des 3 brouillons du jeu (1 j × 500,00, TVA 0 %)
REMISE = {"other_amount": "-100", "other_label": "Remise fictive", "other_vat_mode": "soumis"}
TOTAUX_REMISE = [("SOUS-TOTAL", "500,00 CHF"), ("Remise fictive", "-100,00 CHF"), ("TOTAL HT", "400,00 CHF"), ("TAUX TVA", "0,00%"), ("TVA", "- CHF"), ("TOTAL", "400,00 CHF")]
RES = []

# Sonde lancée dans un processus neuf, sur le code de %(code)s et la base %(db)s : statuts Fin d'année sans connexion ; si connecter : version, pages (empreinte du HTML normalisé :
# nonce, jetons de formulaire et numéro de version neutralisés ; puis, pour rc52, l'aide « AUTRES » ramenée à son texte rc51, le nombre de remplacements étant rapporté), PDF
# (factures émises et brouillons ; dates et identifiant du PDF neutralisés). Si remise : enregistre la remise fictive sur un brouillon PAR L'ÉCRAN puis lit les totaux de son PDF.
SONDE = r'''
import sys, json, hashlib, re, sqlite3, warnings; sys.dont_write_bytecode = True; sys.path.insert(0, %(code)r); warnings.filterwarnings("ignore")
import app.app as m
m.APP.config["TESTING"] = True
def norm(b):
    t = b.decode("utf-8", "replace"); t = re.sub(r'nonce="[^"]*"', 'nonce="N"', t); t = re.sub(r"nonce-[A-Za-z0-9_\-]+", "nonce-N", t)
    t = re.sub(r'(name="(?:uid|new_uid|csrf[^"]*|_token|form_token)"[^>]*value=")[^"]*"', r'\1X"', t); t = re.sub(r'(value=")[A-Za-z0-9_\-]{12}(" name="(?:uid|new_uid)")', r'\1X\2', t)
    return re.sub(r"9\.2-rc\d+", "9.2-rcNN", t)
def norm_pdf(b):
    b = re.sub(rb"/(CreationDate|ModDate) \(D:[^)]*\)", b"/\\1 (D:X)", re.sub(rb"/ID\s*\[\s*<[0-9A-Fa-f]+>\s*<[0-9A-Fa-f]+>\s*\]", b"/ID [<X> <X>]", b))
    return re.sub(rb"9\.2-rc\d+", b"9.2-rcNN", b)
anon = m.APP.test_client(); out = {"version": m.VERSION}
out["fin_anonyme"] = {mt + " " + u: getattr(anon, mt.lower())(u).status_code for mt, u in %(fin)r}
try:
    from app import fin_annee; out["drapeau"] = fin_annee.enabled()
except ImportError: out["drapeau"] = None
if %(connecter)r:
    c = m.APP.test_client(); out["login"] = c.post("/login", data={"username": m.SEC["user"], "password": %(pw)r}).status_code
    out["health"] = c.get("/health").get_json().get("version")
    out["fin_connecte"] = c.get("/fin-annee/vue-ensemble").status_code
    out["pages"] = {}; out["remplacements"] = {}
    for u in %(pages)r:
        r = c.get(u); t = norm(r.data); n = t.count(%(aide_new)r) if %(aide_new)r else 0
        if n: t = t.replace(%(aide_new)r, %(aide_old)r)
        out["pages"][u] = [r.status_code, hashlib.sha256(t.encode()).hexdigest()]; out["remplacements"][u] = n
    cx = sqlite3.connect("file:%%s?mode=ro" %% %(db)r, uri=True)
    ids = [x[0] for x in cx.execute("SELECT id FROM invoices WHERE status='issued' ORDER BY id LIMIT 3")] + [x[0] for x in cx.execute("SELECT id FROM invoices WHERE status='issued' ORDER BY id DESC LIMIT 2")]
    ids += [x[0] for x in cx.execute("SELECT id FROM invoices WHERE status='draft' ORDER BY id")]; cx.close()
    out["pdf"] = {}
    for i in ids:
        r = c.get("/invoice/%%d.pdf" %% i); out["pdf"][str(i)] = [r.status_code, r.data[:5] == b"%%PDF-", hashlib.sha256(norm_pdf(r.data)).hexdigest()]
    if %(remise)r:
        from tests.test_functional import pdf_text
        cx = sqlite3.connect(%(db)r); cx.row_factory = sqlite3.Row
        i = dict(cx.execute("SELECT * FROM invoices WHERE status='draft' ORDER BY id LIMIT 1").fetchone()); cx.close()
        data = {"period_from": i["period_from"], "period_to": i["period_to"], "qty": str(i["qty"]), "unit": i["unit"], "rounding": i["rounding"] or "exact",
                "rounding_step": str(i["rounding_step"] or 0.25), "vat": str(i["vat"]), "description": i["description"] or "", "invoice_date": i["invoice_date"] or "",
                "note": i["note"] or "", "revision": str(i["revision"])}
        data.update(%(remise)r)
        r = c.post("/invoice/%%d/edit" %% i["id"], data=data)
        cx = sqlite3.connect("file:%%s?mode=ro" %% %(db)r, uri=True); out["remise_enregistree"] = cx.execute("SELECT other_amount FROM invoices WHERE id=?", (i["id"],)).fetchone()[0]; cx.close()
        t = pdf_text(c.get("/invoice/%%d.pdf" %% i["id"]).data).split("\n"); k = t.index("SOUS-TOTAL")
        out["remise_totaux"] = [[t[k + 2 * j], t[k + 2 * j + 1]] for j in range(6)]
print(json.dumps(out))
'''

# Remplissage de fin-annee.db par le code rc51 (drapeau allumé, connecté, comme le propriétaire) : compte UBS fictif, relevé camt.053 FICTIF importé, mouvements classés.
REMPLIR_FIN = r'''
import datetime, io, json, sys, warnings; sys.dont_write_bytecode = True; sys.path.insert(0, %(code)r); sys.path.append(%(root)r); warnings.filterwarnings("ignore")
from unittest import mock
import app.app as m
from tests import fixtures_fin_annee as fx, fixtures_fin_annee_f3 as f3
m.APP.config["TESTING"] = True
with mock.patch("app.billing_rules.local_today", return_value=datetime.date(2026, 11, 18)):
    c = m.APP.test_client(); assert c.post("/login", data={"username": m.SEC["user"], "password": %(pw)r}).status_code == 302
    c.get("/fin-annee"); c.post("/fin-annee/releves/compte", data={"iban": fx.IBAN_ESPACES}, follow_redirects=True)
    r = c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(f3.camt_f3()), "releve-fictif.xml")}, content_type="multipart/form-data", follow_redirects=True)
    importe = "cohérent au centime" in r.get_data(as_text=True)
    c.post("/fin-annee/comptes/classer", data={"annee": "2026"}, follow_redirects=True)
print(json.dumps({"version": m.VERSION, "importe": importe}))
'''


def verifie(nom, cond, detail=""):
    RES.append((nom, bool(cond), str(detail)))
    print("  %s %s%s" % ("OK    " if cond else "ÉCHEC ", nom, (" — " + str(detail)) if detail else ""), flush=True)
    return bool(cond)


def sha_fichier(p):
    with open(p, "rb") as f: return hashlib.sha256(f.read()).hexdigest()


def objets_schema(chemin):
    """{(type, nom): (table, SQL)} des objets du schéma, hors objets internes sqlite_*."""
    c = sqlite3.connect("file:%s?mode=ro" % chemin, uri=True)
    try: return {(t, n): (tb, s) for t, n, tb, s in c.execute("SELECT type,name,tbl_name,COALESCE(sql,'') FROM sqlite_master WHERE name NOT LIKE 'sqlite\\_%' ESCAPE '\\'")}
    finally: c.close()


def empreinte_schema(chemin):
    objets = sorted([k[0], k[1], v[0], v[1]] for k, v in objets_schema(chemin).items())
    return hashlib.sha256(json.dumps(objets).encode()).hexdigest(), len(objets)


def differents(a, b):
    """Objets de schéma ajoutés, retirés ou modifiés entre deux bases : [(type, nom)] triés."""
    oa, ob = objets_schema(a), objets_schema(b)
    return sorted(k for k in set(oa) | set(ob) if oa.get(k) != ob.get(k))


def sql_declencheur(chemin): return objets_schema(chemin).get(("trigger", DECLENCHEUR), ("", ""))[1]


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


def contenu_fin(chemin, sans_journal=False):
    """Empreinte du CONTENU de fin-annee.db (schéma et toutes les lignes, par iterdump) : indépendante de la disposition des pages du fichier.
    sans_journal : hors lignes de fin_journal (journal en ajout seul, codes et compteurs : chaque écran Fin d'année visité y ajoute une ligne)."""
    c = sqlite3.connect("file:%s?mode=ro" % chemin, uri=True)
    try: return hashlib.sha256("\n".join(l for l in c.iterdump() if not (sans_journal and de_journal(l))).encode()).hexdigest()
    finally: c.close()


def de_journal(ligne):
    """Ligne d'iterdump qui appartient au journal : ses lignes, et son compteur d'auto-incrément (sqlite_sequence)."""
    return ligne.startswith('INSERT INTO "fin_journal"') or (ligne.startswith('INSERT INTO "sqlite_sequence"') and "'fin_journal'" in ligne)


def tables_differentes_fin(a, b):
    """Noms des tables de fin-annee.db dont les lignes diffèrent entre a et b (hors fin_journal) : pour le détail d'un échec, sans aucune valeur."""
    def lignes(p):
        c = sqlite3.connect("file:%s?mode=ro" % p, uri=True)
        try: return set(l for l in c.iterdump() if l.startswith("INSERT INTO") and not de_journal(l))
        finally: c.close()
    la, lb = lignes(a), lignes(b)
    return sorted({l.split('"')[1] for l in la ^ lb})


def journal_fin(chemin):
    c = sqlite3.connect("file:%s?mode=ro" % chemin, uri=True)
    try: return c.execute("SELECT * FROM fin_journal ORDER BY id").fetchall()
    finally: c.close()


def lignes_fin(chemin):
    return sum(comptes(chemin).values())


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


def lancer(script, base, drapeau):
    env = dict(ENV_BASE, DB_PATH=base)
    if drapeau: env["FIN_ANNEE_ENABLED"] = "1"
    r = subprocess.run([sys.executable, "-I", "-c", script], env=env, capture_output=True, text=True, timeout=300, cwd=os.path.dirname(base))
    try: return r.returncode, json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError): return r.returncode, {"erreur": (r.stdout + r.stderr)[-500:]}


def sonder(code, base, drapeau=False, connecter=False, rc52=False, remise=None):
    """Démarre le code de `code` sur `base` (processus neuf) ; -> (code retour, sortie de la sonde ou {'erreur': …})."""
    script = SONDE % {"code": code, "db": base, "fin": FIN_URLS, "connecter": connecter, "pw": MOT_DE_PASSE, "pages": PAGES,
                      "aide_new": AIDE_RC52 if rc52 else "", "aide_old": AIDE_RC51, "remise": remise}
    return lancer(script, base, drapeau)


def statuts(s, cle="fin_anonyme"): return set((s.get(cle) or {}).values())


def main(argv):
    json_out = "--json" in argv
    if [a for a in argv if a != "--json"]: sys.exit("usage : repeter_migration_rc52.py [--json]")
    travail = os.path.realpath(tempfile.mkdtemp(prefix="rc52-repet-"))
    if travail == ROOT or travail.startswith(ROOT + os.sep) or travail.startswith(("/opt/", "/data")): sys.exit("dossier de travail refusé : " + travail)
    atexit.register(shutil.rmtree, travail, True); os.chmod(travail, 0o700)
    from app import credit_lines
    print("Répétition rc51 (%s) -> rc52 (ce dépôt) — base fictive ; dossier temporaire privé" % RC51, flush=True)

    # ---- A. code rc51, bases neuves
    code51 = os.path.join(travail, "code-rc51"); os.makedirs(code51, mode=0o700)
    g = subprocess.run(["git", "-C", ROOT, "archive", RC51, "app"], capture_output=True)
    if g.returncode == 0: tarfile.open(fileobj=io.BytesIO(g.stdout)).extractall(code51, filter="data")
    v = re.search(r'^VERSION="([^"]+)"', open(os.path.join(code51, "app", "app.py"), encoding="utf-8").read(), re.M) if g.returncode == 0 else None
    sans_remise = g.returncode == 0 and "def rebate_problem" not in open(os.path.join(code51, "app", "billing_rules.py"), encoding="utf-8").read()
    if not verifie("A1 code rc51 extrait par git archive %s (version %s, avec app/fin_annee, sans la remise)" % (RC51, v and v.group(1)),
                   g.returncode == 0 and v and v.group(1) == V51 and os.path.isdir(os.path.join(code51, "app", "fin_annee")) and sans_remise, g.stderr.decode()[:200]):
        return 1
    n51 = os.path.join(travail, "neuve-rc51", "timebilling.db"); n52 = os.path.join(travail, "neuve-rc52", "timebilling.db")
    for d in (n51, n52): os.makedirs(os.path.dirname(d), mode=0o700)
    r51, s51 = sonder(code51, n51); r52, s52 = sonder(ROOT, n52)
    verifie("A2 base neuve créée par rc51 (version %s) et par rc52 (version %s)" % (s51.get("version"), s52.get("version")),
            r51 == 0 and r52 == 0 and s51.get("version") == V51 and s52.get("version") == V52, (s51.get("erreur") or "") + (s52.get("erreur") or ""))
    dn = differents(n51, n52); _, k51 = empreinte_schema(n51)
    verifie("A3 bases neuves : un seul objet de schéma différent sur %d, le déclencheur %s" % (k51, DECLENCHEUR), dn == [("trigger", DECLENCHEUR)], dn)
    t51, t52 = sql_declencheur(n51), sql_declencheur(n52)
    verifie("A4 déclencheur : celui de rc51 sans la formule de la remise, celui de rc52 avec (marque « %s »)" % credit_lines.OPS_CAP_MARK,
            "lines_taxed" in t51 and credit_lines.OPS_CAP_MARK not in t51 and credit_lines.OPS_CAP_MARK in t52 and "lines_taxed" in t52)

    # ---- « production rc51 » fictive : créée par rc51, remplie, redémarrée drapeau ALLUMÉ, relevé UBS fictif importé
    prod = os.path.join(travail, "prod", "timebilling.db"); os.makedirs(os.path.dirname(prod), mode=0o700); fin_prod = os.path.join(os.path.dirname(prod), "fin-annee.db")
    r, s = sonder(code51, prod)
    if r: sys.exit("création de la base fictive par rc51 impossible : %s" % s)
    from outils import generer_annee_chargee as gen
    gen.generer_facturation(prod)
    r, s = sonder(code51, prod, drapeau=True)          # 2e démarrage par rc51, drapeau allumé : gel des PDF des factures émises, fin-annee.db créée
    if r: sys.exit("redémarrage rc51 impossible : %s" % s)
    r, s = lancer(REMPLIR_FIN % {"code": code51, "root": ROOT, "pw": MOT_DE_PASSE}, prod, True)
    nfin0 = lignes_fin(fin_prod) if os.path.exists(fin_prod) else 0
    verifie("A5 fin-annee.db de la production fictive remplie par rc51 (relevé UBS fictif importé : %s ; %d lignes)" % (s.get("importe"), nfin0), r == 0 and s.get("importe") is True and nfin0 > 0, s.get("erreur", ""))
    sch0, nobj0 = empreinte_schema(prod); cpt0 = comptes(prod); met0 = empreinte_metier(prod); fin0 = contenu_fin(fin_prod); shafin0 = sha_fichier(fin_prod)
    verifie("A6 base « production rc51 » fictive : %d objets de schéma, %d factures, %d saisies, %d instantanés PDF" % (nobj0, cpt0.get("invoices", 0), cpt0.get("entries", 0), cpt0.get("invoice_snapshots", 0)),
            cpt0.get("invoices", 0) >= 600 and cpt0.get("entries", 0) >= 1000 and cpt0.get("invoice_snapshots", 0) >= 600)
    r, ref = sonder(code51, copier(prod, os.path.join(travail, "sonde-rc51")), drapeau=True, connecter=True)
    verifie("A7 référence rc51 connectée, drapeau allumé : version %s, connexion 302, %d écrans 200, PDF lisibles" % (ref.get("version"), len(ref.get("pages") or {})),
            r == 0 and ref.get("version") == V51 and ref.get("login") == 302 and ref.get("pages") and all(p[0] == 200 for p in ref["pages"].values())
            and ref.get("pdf") and all(p[0] == 200 and p[1] for p in ref["pdf"].values()), ref.get("erreur") or "%d PDF" % len(ref.get("pdf") or {}))

    # ---- B. migration = démarrage rc52 drapeau allumé (le fichier d'environnement de rc52 garde FIN_ANNEE_ENABLED=1)
    migr = copier(prod, os.path.join(travail, "migree")); fin = os.path.join(os.path.dirname(migr), "fin-annee.db"); shafin_copie = sha_fichier(fin)
    r, s = sonder(ROOT, migr, drapeau=True)
    verifie("B1 rc52 démarre sur la base rc51, drapeau allumé (version %s, drapeau lu : %s)" % (s.get("version"), s.get("drapeau")), r == 0 and s.get("version") == V52 and s.get("drapeau") is True, s.get("erreur", ""))
    dm = differents(prod, migr)
    verifie("B2 UN SEUL objet de schéma différent (rc51 -> rc52) : le déclencheur %s ; aucune table, colonne, index ni autre déclencheur" % DECLENCHEUR, dm == [("trigger", DECLENCHEUR)], dm)
    verifie("B3 déclencheur réécrit = celui d'une base neuve rc52 (marque « %s »)" % credit_lines.OPS_CAP_MARK, sql_declencheur(migr) == t52 and credit_lines.OPS_CAP_MARK in sql_declencheur(migr))
    cpt1 = comptes(migr); ecarts = {t: (cpt0[t], cpt1.get(t)) for t in cpt0 if cpt0[t] != cpt1.get(t)}
    verifie("B4 comptes de lignes identiques pour les %d tables (aucune donnée modifiée)" % len(cpt0), not ecarts and set(cpt1) == set(cpt0), ecarts or "%d lignes" % sum(cpt0.values()))
    verifie("B5 empreinte métier de la facturation identique", empreinte_metier(migr) == met0, "%d tables métier" % len(met0))
    verifie("B6 fin-annee.db intacte : contenu identique (%d lignes) et fichier identique (SHA-256)" % nfin0, contenu_fin(fin) == fin0 and sha_fichier(fin) == shafin_copie,
            "contenu %s, fichier %s" % (contenu_fin(fin) == fin0, sha_fichier(fin) == shafin_copie))
    sch_migr = empreinte_schema(migr)[0]
    r, s = sonder(ROOT, migr, drapeau=True)
    verifie("B7 2e démarrage rc52 : plus rien ne change (schéma, comptes, fin-annee.db)", r == 0 and empreinte_schema(migr)[0] == sch_migr and comptes(migr) == cpt0 and contenu_fin(fin) == fin0)

    # ---- C. rc52 connecté, comparé à rc51
    r, on = sonder(ROOT, copier(migr, os.path.join(travail, "sonde-rc52")), drapeau=True, connecter=True, rc52=True)
    verifie("C1 rc52 connecté : /health = %s, Fin d'année accessible" % on.get("health"), r == 0 and on.get("health") == V52 and on.get("login") == 302 and on.get("fin_connecte") == 200, on.get("erreur", ""))
    rem = on.get("remplacements") or {}
    verifie("C2 l'aide « montant négatif = remise » est présente une fois sur chaque écran de l'accueil (%d) et nulle part ailleurs" % len(ACCUEIL),
            all(rem.get(u) == 1 for u in ACCUEIL) and all(rem.get(u) == 0 for u in PAGES if u not in ACCUEIL), rem)
    diff_pages = [u for u in ref.get("pages", {}) if (on.get("pages") or {}).get(u) != ref["pages"][u]]
    verifie("C3 mêmes écrans que rc51 (%d, dont 6 de Fin d'année), octet pour octet, l'aide « AUTRES » ramenée à son texte rc51" % len(ref.get("pages", {})), bool(ref.get("pages")) and not diff_pages, diff_pages)
    diff_pdf = [i for i in ref.get("pdf", {}) if (on.get("pdf") or {}).get(i) != ref["pdf"][i]]
    verifie("C4 mêmes PDF que rc51 (%d factures émises et brouillons, sans remise)" % len(ref.get("pdf", {})), bool(ref.get("pdf")) and not diff_pdf, diff_pdf)
    r, br = sonder(ROOT, copier(migr, os.path.join(travail, "sonde-rc52-remise")), drapeau=True, connecter=True, rc52=True, remise=REMISE)
    verifie("C5 brouillon fictif : remise -100,00 « Remise fictive » enregistrée par l'écran", r == 0 and br.get("remise_enregistree") == -100.0, br.get("erreur") or br.get("remise_enregistree"))
    verifie("C6 PDF du brouillon avec remise : SOUS-TOTAL, libellé, TOTAL HT, TAUX TVA, TVA, TOTAL (choix du propriétaire du 28/11)",
            [tuple(x) for x in br.get("remise_totaux") or []] == TOTAUX_REMISE, br.get("remise_totaux"))

    # ---- E. retour arrière
    shafin_av = sha_fichier(fin)
    r, s = sonder(ROOT, migr)
    verifie("E1 rc52 drapeau éteint, fin-annee.db présente : /fin-annee 404 partout, fin-annee.db non touchée", r == 0 and s.get("drapeau") is False and statuts(s) == {404} and sha_fichier(fin) == shafin_av,
            s.get("fin_anonyme") or s.get("erreur"))
    copie_ret = copier(migr, os.path.join(travail, "sonde-retour-rc51")); fin_ret = os.path.join(os.path.dirname(copie_ret), "fin-annee.db")
    r, back = sonder(code51, copie_ret, drapeau=True, connecter=True)
    verifie("E2 code rc51 sur les données migrées, drapeau allumé : version %s, connexion, Fin d'année accessible" % back.get("version"),
            r == 0 and back.get("version") == V51 and back.get("login") == 302 and back.get("fin_connecte") == 200, back.get("erreur", ""))
    verifie("E3 code rc51 : mêmes écrans et mêmes PDF qu'avant la migration", back.get("pages") == ref.get("pages") and back.get("pdf") == ref.get("pdf"),
            [u for u in ref.get("pages", {}) if (back.get("pages") or {}).get(u) != ref["pages"][u]] + [i for i in ref.get("pdf", {}) if (back.get("pdf") or {}).get(i) != ref["pdf"][i]])
    j0, jret = journal_fin(fin_prod), journal_fin(fin_ret)
    verifie("E4 code rc51 : déclencheur rc52 conservé (jamais plus strict), rien d'autre ne change ; fin-annee.db : données identiques à la production, journal d'origine conservé "
            "(+%d ligne(s) de journal écrites par la session connectée)" % (len(jret) - len(j0)),
            differents(migr, copie_ret) == [] and contenu_fin(fin_ret, True) == contenu_fin(fin_prod, True) and jret[:len(j0)] == j0,
            (differents(migr, copie_ret), tables_differentes_fin(fin_prod, fin_ret), jret[:len(j0)] == j0))
    verifie("E5 base « production rc51 » d'origine jamais modifiée par la répétition (schéma, comptes, métier, fin-annee.db)",
            empreinte_schema(prod)[0] == sch0 and comptes(prod) == cpt0 and empreinte_metier(prod) == met0 and contenu_fin(fin_prod) == fin0 and sha_fichier(fin_prod) == shafin0)

    ok = all(x[1] for x in RES)
    print("\nRésultat : %d contrôles, %d échec(s) -> %s" % (len(RES), sum(1 for x in RES if not x[1]), "CONFORME" if ok else "NON CONFORME"), flush=True)
    if json_out: print(json.dumps({"ok": ok, "rc51": RC51, "comptes_facturation": cpt0, "empreinte_schema_facturation": sch0, "controles": RES}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
