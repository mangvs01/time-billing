#!/usr/bin/env python3
"""BILL-RC49-PREP puis BILL-RC49-FINAL : répétition de la migration rc48 -> rc49 sur une base FICTIVE au schéma de rc48.

Usage : /root/venvs/rc25-test-venv/bin/python -I outils/repeter_migration_rc49.py     (code 0 = toutes les vérifications passent)

rc49 = rc48 + test des journaux sensibles + écrans plus rapides (BILL-PERF) + le lot « clôture d'affaires, paiements, relances, messages confirmables » INSTALLÉ MAIS ÉTEINT
(drapeau AFFAIRES_PAIEMENTS_ENABLED absent). Différences de schéma, toutes créées par app.init() et toutes additives :
  - 3 index de lecture (idx_entries_project_date, idx_invoices_project_status, idx_audit_event) ;
  - 2 tables vides (invoice_payments, warning_confirmations) ;
  - 4 colonnes de projects (affaire_closed_at, affaire_closed_by, affaire_closed_note, payment_days), sans « NOT NULL » : le code rc48 les ignore.
Aucune donnée réelle, aucune base de production, aucun réseau. Tout se passe dans un dossier temporaire jetable (hors du dépôt, supprimé à la fin) :
  - le code rc48 est extrait de l'historique git (`git archive ab1d520`, lecture seule) ; le code rc47 (`git archive 2382090`) sert au contrôle du retour arrière ;
  - la base fictive est construite PAR le code rc48 (app.init) puis remplie de lignes synthétiques (mêmes fonctions que la répétition rc48, plus une vieille facture émise) ;
  - la migration = app.init() du code rc49 (celui de ce dépôt) sur une COPIE de cette base.
Vérifie (BILL-RC49-FINAL) : (a) changements uniquement additifs ; (b) nombre de lignes et contenu des tables existantes inchangés (factures émises et PDF figés à l'octet) ;
(c) drapeau éteint : aucune ligne dans les nouvelles tables, aucune ligne d'audit « paiements_migration », aucun marqueur — y compris avec une date de lancement posée mais le drapeau éteint,
et un TÉMOIN drapeau allumé qui, lui, écrit (preuve que le contrôle n'est pas aveugle) ; (d) 2e démarrage : aucun changement ; (e) le code rc48 démarre sur la base migrée, la LIT (pages, PDF figés,
sauvegarde JSON), y ÉCRIT (nouveau mandat, saisie) et relit aussi une base où l'allumage a déjà écrit des paiements et une clôture ; retour par outils/retour_rc47.py ; sauvegarde JSON de rc49 restaurable
par rc48 ; sauvegarde JSON de rc48 restaurable par rc49 (tables du lot recréées vides)."""
import hashlib, importlib.util, json, os, shutil, sqlite3, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RC48, RC47 = "ab1d520", "2382090"
INDEX_RC49 = {("index", "idx_entries_project_date"), ("index", "idx_invoices_project_status"), ("index", "idx_audit_event")}
NOUVEAUX = INDEX_RC49
TABLES_LOT = {"invoice_payments", "warning_confirmations"}
COLONNES_LOT = {"affaire_closed_at", "affaire_closed_by", "affaire_closed_note", "payment_days"}

spec = importlib.util.spec_from_file_location("rep48", os.path.join(ROOT, "outils", "repeter_migration_rc48.py"))
R = importlib.util.module_from_spec(spec); spec.loader.exec_module(R)      # mêmes aides (base fictive, retour), aucune exécution à l'import
check = R.check


def extraire(sha, dest):
    os.mkdir(dest); tar = subprocess.run(["git", "-C", ROOT, "archive", sha], capture_output=True, check=True).stdout
    subprocess.run(["tar", "-x", "-C", dest], input=tar, check=True)


def plan(db, sql):
    c = sqlite3.connect(db)
    try: return " | ".join(r[3] for r in c.execute("EXPLAIN QUERY PLAN " + sql))
    finally: c.close()


def run_init(code_dir, db, extra=None):
    """app.init() du code de code_dir sur db, dans un processus séparé ; `extra` = variables d'environnement en plus (jamais rien d'autre que ce que R.ENV pose)."""
    code = f"import sys; sys.dont_write_bytecode=True; sys.path.insert(0,{code_dir!r}); import app.app as m; m.DB={db!r}; m.init(); print(m.VERSION)"
    r = subprocess.run([R.PY, "-I", "-c", code], env={**R.ENV, "DB_PATH": db, **(extra or {})}, capture_output=True, text=True, cwd="/")
    return r.returncode, (r.stdout.strip() or r.stderr.strip()[-400:])


def colonnes(db):
    """{table: [(cid, nom, type, notnull, défaut, clé), ...]} de toutes les tables (hors tables internes de SQLite)."""
    c = sqlite3.connect(db)
    try: return {t: [tuple(r) for r in c.execute('PRAGMA table_info("%s")' % t)] for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()}
    finally: c.close()


def forme(cols):
    """colonnes sans leur numéro d'ordre : {table: {(nom, type, notnull, défaut, clé)}}"""
    return {t: {x[1:] for x in v} for t, v in cols.items()}


def empreinte(db, cols, skip=()):
    """(empreinte, {table: nombre de lignes}) des SEULES colonnes décrites par `cols` ({table: [info de colonne]}), toutes les lignes (BLOB des PDF figés compris), journal d'audit compris sauf `skip`."""
    c = sqlite3.connect(db); h = hashlib.sha256(); n = {}
    try:
        for t in sorted(cols):
            if t in skip: continue
            noms = [x[1] for x in cols[t]]; sel = ",".join('"%s"' % x for x in noms); ordre = ",".join(str(i + 1) for i in range(len(noms)))
            rows = c.execute('SELECT %s FROM "%s" ORDER BY %s' % (sel, t, ordre)).fetchall(); n[t] = len(rows); h.update(t.encode())
            for r in rows: h.update(repr(tuple(r)).encode())
        return h.hexdigest(), n
    finally: c.close()


BRUIT_LECTURE = ("audit", "web_sessions", "login_failures", "kept_forms", "auth_credentials", "settings", "projects", "entries")      # ce que la connexion, l'export et les deux formulaires de l'essai écrivent


def un(db, sql, args=()):
    c = sqlite3.connect(db)
    try: return c.execute(sql, args).fetchone()[0]
    finally: c.close()


def figees(db):
    """{id de facture émise: (numéro, empreinte enregistrée, empreinte recalculée du PDF, taille)} : les PDF figés des factures émises."""
    c = sqlite3.connect(db)
    try: return {r[0]: (r[1], r[2], hashlib.sha256(r[3]).hexdigest(), len(r[3])) for r in c.execute("SELECT s.invoice_id,s.number,s.pdf_sha256,s.pdf FROM invoice_snapshots s JOIN invoices i ON i.id=s.invoice_id WHERE i.status='issued' ORDER BY 1")}
    finally: c.close()


def peupler_plus(db):
    """Une vieille facture émise (plus de 6 mois avant n'importe quel lancement de 2026) et une saisie, en plus des données de la répétition rc48."""
    c = sqlite3.connect(db)
    c.execute("INSERT INTO invoices(id,number,project_id,period_from,period_to,qty,unit_rate,vat,status) VALUES(3,NULL,1,'2025-01-01','2025-01-31',1,650,8.1,'draft')")
    c.execute("INSERT INTO invoice_lines(invoice_id,position,description,qty,unit,unit_rate,vat_mode,created_at) VALUES(3,1,'Ligne fictive de la vieille facture',1,'flat',90,'soumis','2025-02-01T00:00:00')")
    c.execute("UPDATE invoices SET number='F-2025-0001', status='issued', issued_at='2025-02-03' WHERE id=3")
    c.execute("INSERT INTO entries(work_date,project_id,hours,description) VALUES('2026-10-05',1,8,'Saisie fictive')")
    c.commit(); c.close()


LECTURE_RC48 = r'''
import sys, json, hashlib, sqlite3; sys.dont_write_bytecode = True; sys.path.insert(0, %(code)r)
import warnings; warnings.filterwarnings("ignore")
import app.app as m
m.DB = %(db)r; m.init(); m.APP.config["TESTING"] = True
c = m.APP.test_client(); out = {"version": m.VERSION}
out["login"] = c.post("/login", data={"username": m.SEC["user"], "password": "synthetic-test-password"}).status_code
cx = sqlite3.connect(%(db)r)
issued = [x[0] for x in cx.execute("SELECT id FROM invoices WHERE status='issued' ORDER BY id")]; draft = cx.execute("SELECT id FROM invoices WHERE status='draft' ORDER BY id").fetchone()[0]
urls = ["/?tab=dashboard", "/?tab=time", "/?tab=mandates", "/?tab=billing", "/?tab=archive", "/?tab=settings", "/entries", "/historique", "/adresses", "/calendrier", "/project/1/edit",
        "/invoice/%%d/edit" %% draft, "/issue/%%d" %% draft, "/health"] + ["/invoice/%%d.pdf" %% i for i in issued]
out["pages"] = {u: c.get(u).status_code for u in urls}
out["pdf_figes_identiques"] = all(hashlib.sha256(c.get("/invoice/%%d.pdf" %% i).data).hexdigest() == cx.execute("SELECT pdf_sha256 FROM invoice_snapshots WHERE invoice_id=?", (i,)).fetchone()[0] for i in issued)
b = c.get("/backup"); out["sauvegarde_json"] = [b.status_code, len(b.data)]
n0 = cx.execute("SELECT COUNT(*) FROM projects").fetchone()[0]; e0 = cx.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
out["nouveau_mandat"] = c.post("/project", data={"name": "Mandat créé par rc48", "rate": "600", "ordered_days": "5", "start_date": "2026-11-01"}).status_code
pid = cx.execute("SELECT id FROM projects WHERE name='Mandat créé par rc48'").fetchone()[0]
out["nouvelle_saisie"] = c.post("/entry", data={"entry_mode": "duration", "work_date": "2026-11-02", "manual_hours": "3", "project_id": str(pid), "description": "Saisie créée par rc48"}).status_code
out["mandats_ajoutes"] = cx.execute("SELECT COUNT(*) FROM projects").fetchone()[0] - n0; out["saisies_ajoutees"] = cx.execute("SELECT COUNT(*) FROM entries").fetchone()[0] - e0
print(json.dumps(out))
'''


def alleger_json(src, dst):
    """Sauvegarde JSON de rc49 -> sauvegarde lisible par rc48 : sans les 2 tables du lot ni les 4 colonnes de projects (nombres de lignes déclarés ajustés)."""
    d = json.load(open(src, encoding="utf-8"))
    for t in TABLES_LOT: d["tables"].pop(t, None); (d["meta"].get("row_counts") or {}).pop(t, None)
    for r in d["tables"]["projects"]:
        for k in COLONNES_LOT: r.pop(k, None)
    json.dump(d, open(dst, "w", encoding="utf-8"), ensure_ascii=False)


def lecture_rc48(src48, db):
    """Le code rc48 démarre sur `db`, la lit (pages, PDF figés, sauvegarde JSON) et y écrit (nouveau mandat, nouvelle saisie). À lancer sur une COPIE (la connexion et l'export écrivent au journal)."""
    rc, out, err = R.run_py(LECTURE_RC48 % {"code": src48, "db": db}, db)
    try: return rc, json.loads(out.splitlines()[-1])
    except (ValueError, IndexError): return rc, {"erreur": (out + err)[-400:]}


def lecture_ok(o):
    return (o.get("version") == "9.2-rc48" and o.get("login") == 302 and o.get("pages") and all(v == 200 for v in o["pages"].values()) and o.get("pdf_figes_identiques") is True
            and o["sauvegarde_json"][0] == 200 and o["nouveau_mandat"] == 302 and o["nouvelle_saisie"] == 302 and o["mandats_ajoutes"] == 1 and o["saisies_ajoutees"] == 1)


def main():
    work = tempfile.mkdtemp(prefix="rc49-repetition-")
    try:
        if os.path.realpath(work).startswith(os.path.realpath(ROOT) + os.sep): raise SystemExit("dossier temporaire dans le dépôt : refus")
        src48, src47 = os.path.join(work, "rc48-src"), os.path.join(work, "rc47-src"); extraire(RC48, src48); extraire(RC47, src47)
        print(f"Dossier jetable : {work}\n== 1. Base fictive au schéma rc48 ==")
        base = os.path.join(work, "rc48.db")
        rc, out = run_init(src48, base); check("rc48 crée sa base (version annoncée " + out + ")", rc == 0 and out == "9.2-rc48", out)
        R.populate(base); peupler_plus(base); run_init(src48, base)      # 2e démarrage rc48 : état stable (PDF des factures émises figés), comme en exploitation
        cols48 = colonnes(base); fp0, n0 = empreinte(base, cols48); obj48 = R.objects(base); snap0 = figees(base)
        check("base fictive remplie (factures, lignes, avoir, adresses, saisies, journal)", n0.get("invoice_lines") == 6 and n0.get("billing_addresses") == 2 and n0.get("credit_note_lines") == 1 and n0.get("audit", 0) > 0 and n0.get("entries") == 1, n0)
        check("deux factures émises, PDF figés à l'octet (empreinte enregistrée = empreinte recalculée)", sorted(snap0) == [1, 3] and all(v[1] == v[2] and v[3] > 1000 for v in snap0.values()), snap0)
        check("rc48 n'a aucun des 3 index de rc49 ni aucune des tables et colonnes du lot", not (INDEX_RC49 & {(t, n) for t, n in obj48}) and not (TABLES_LOT & set(cols48)) and not (COLONNES_LOT & {x[1] for x in cols48["projects"]}), sorted(obj48))
        jour = R.run_py("import sys; sys.dont_write_bytecode=True; sys.path.insert(0,%r); from app import billing_rules as r; print(r.local_today().isoformat())" % ROOT, base)[1]
        check("date du jour de l'application relevée (sert au témoin « drapeau allumé »)", len(jour) == 10, jour)

        print("== 2. Migration aller, drapeau ÉTEINT (code rc49 de ce dépôt, sur une copie) ==")
        mig = os.path.join(work, "migre.db"); shutil.copy(base, mig)
        rc, out = run_init(ROOT, mig); check("rc49 démarre sur la base rc48, aucune variable du lot posée (version " + out + ")", rc == 0 and out == "9.2-rc49", out)
        colm = colonnes(mig); fp1, n1 = empreinte(mig, cols48)
        # (a) additif
        check("(a) tables : exactement 2 de plus (invoice_payments, warning_confirmations), aucune retirée", set(colm) - set(cols48) == TABLES_LOT and set(cols48) <= set(colm), sorted(set(colm) ^ set(cols48)))
        check("(a) chaque colonne d'avant est inchangée (nom, type, NOT NULL, défaut, clé) et à la même place", all(colm[t][:len(cols48[t])] == cols48[t] for t in cols48))
        ajout = {t: {x[1] for x in colm[t][len(cols48[t]):]} for t in cols48 if len(colm[t]) > len(cols48[t])}
        check("(a) colonnes ajoutées : 4, toutes dans projects, aucune « NOT NULL » (rc48 peut donc continuer d'y insérer)", ajout == {"projects": COLONNES_LOT} and all(x[3] == 0 for x in colm["projects"][len(cols48["projects"]):]), ajout)
        objm = R.objects(mig)
        check("(a) index et déclencheurs : exactement les 3 index de lecture en plus, aucun déclencheur ajouté, rien de retiré", objm - obj48 == NOUVEAUX and obj48 <= objm, sorted(objm ^ obj48))
        # (b) rien de modifié
        check("(b) contenu de TOUTES les colonnes d'avant de TOUTES les tables d'avant identique (journal d'audit et PDF figés compris)", fp1 == fp0)
        check("(b) nombre de lignes inchangé dans chacune des %d tables existantes" % len(cols48), n1 == n0, {t: (n0[t], n1.get(t)) for t in n0 if n0[t] != n1.get(t)})
        check("(b) factures émises : mêmes numéros ; PDF figés identiques à l'octet (empreinte enregistrée, recalculée et taille)", figees(mig) == snap0)
        check("(b) aucun mandat n'a de clôture, de note de clôture ni de délai de paiement", un(mig, "SELECT COUNT(*) FROM projects WHERE affaire_closed_at IS NOT NULL OR affaire_closed_by IS NOT NULL OR COALESCE(affaire_closed_note,'')<>'' OR payment_days IS NOT NULL") == 0)
        # (c) drapeau éteint : rien n'est écrit
        check("(c) drapeau éteint : les 2 nouvelles tables sont vides", un(mig, "SELECT COUNT(*) FROM invoice_payments") == 0 and un(mig, "SELECT COUNT(*) FROM warning_confirmations") == 0)
        check("(c) drapeau éteint : aucune ligne d'audit « paiements_migration », aucun marqueur de rattrapage, aucune date de rappel, journal d'audit au même nombre de lignes",
              un(mig, "SELECT COUNT(*) FROM audit WHERE event='paiements_migration'") == 0 and un(mig, "SELECT COUNT(*) FROM settings WHERE key='paiements_migration_6_mois' OR key LIKE 'impayes_rappel_dernier:%'") == 0
              and un(mig, "SELECT COUNT(*) FROM audit") == n0["audit"])
        migd = os.path.join(work, "migre-date-posee.db"); shutil.copy(base, migd)
        rc, out = run_init(ROOT, migd, {"AFFAIRES_PAIEMENTS_LANCEMENT": jour, "AFFAIRES_PAIEMENTS_ENABLED": "0"})
        check("(c) date de lancement posée mais drapeau à « 0 » : toujours rien d'écrit (tables du lot vides, ni audit, ni marqueur), même empreinte que sans variable",
              rc == 0 and un(migd, "SELECT COUNT(*) FROM invoice_payments") == 0 and un(migd, "SELECT COUNT(*) FROM audit WHERE event='paiements_migration'") == 0
              and un(migd, "SELECT COUNT(*) FROM settings WHERE key='paiements_migration_6_mois'") == 0 and empreinte(migd, colonnes(migd)) == empreinte(mig, colm), out)
        migo = os.path.join(work, "temoin-allume.db"); shutil.copy(base, migo)
        rc, out = run_init(ROOT, migo, {"AFFAIRES_PAIEMENTS_LANCEMENT": jour, "AFFAIRES_PAIEMENTS_ENABLED": "1"})
        c_ = sqlite3.connect(migo); orig = c_.execute("SELECT origin,paid,COUNT(*) FROM invoice_payments GROUP BY 1,2 ORDER BY 1").fetchall(); c_.close()
        check("TÉMOIN drapeau ALLUMÉ + date du jour : le rattrapage écrit (une ligne par facture émise, une ligne d'audit, un marqueur) — les contrôles (c) ne sont donc pas aveugles",
              rc == 0 and sum(r[2] for r in orig) == 2 and un(migo, "SELECT COUNT(*) FROM audit WHERE event='paiements_migration'") == 1 and un(migo, "SELECT COUNT(*) FROM settings WHERE key='paiements_migration_6_mois'") == 1, (out, orig))
        print("     témoin allumé :", orig)
        check("TÉMOIN allumé : la facture de plus de 6 mois est présumée payée, la récente est à confirmer ; date de paiement jamais inventée",
              orig == [("a_confirmer", 0, 1), ("presumee_6_mois", 1, 1)] and un(migo, "SELECT COUNT(*) FROM invoice_payments WHERE origin='presumee_6_mois' AND paid_on IS NOT NULL") == 0, orig)
        check("TÉMOIN allumé : même allumé, aucune table d'avant n'est modifiée (factures, lignes, PDF figés, mandats, saisies identiques ; seuls le journal et les paramètres reçoivent des lignes)",
              empreinte(migo, cols48, skip=("audit", "settings")) == empreinte(base, cols48, skip=("audit", "settings")) and figees(migo) == snap0)
        # (d) deuxième démarrage
        full1 = empreinte(mig, colm); sch1 = R.schema_text(mig)
        rc, out = run_init(ROOT, mig)
        check("(d) 2e démarrage rc49 : aucun changement (toutes colonnes de toutes les tables, nouvelles comprises ; mêmes colonnes ; mêmes objets et mêmes textes SQL)",
              rc == 0 and empreinte(mig, colonnes(mig)) == full1 and colonnes(mig) == colm and R.objects(mig) == objm and R.schema_text(mig) == sch1, out)
        rc, out = run_init(ROOT, mig, {"AFFAIRES_PAIEMENTS_ENABLED": "0", "AFFAIRES_PAIEMENTS_LANCEMENT": jour})
        check("(d) 3e démarrage avec une valeur qui n'allume pas : toujours aucun changement", rc == 0 and empreinte(mig, colonnes(mig)) == full1, out)
        rc, out, err = R.run_py("import sys; sys.dont_write_bytecode=True; sys.path.insert(0,%r); import sqlite3, app.app as m; from app import schema_checks as s; c=sqlite3.connect(m.DB); print(len(s.rc19_problems(c)))" % ROOT, mig)
        check("contrôle de schéma (rc19_problems) : aucun problème sur la base migrée", rc == 0 and out == "0", out + err)
        check("la position du contrat utilise idx_entries_project_date", "idx_entries_project_date" in plan(mig, "SELECT SUM(hours), MIN(work_date) FROM entries WHERE project_id=1"), plan(mig, "SELECT SUM(hours) FROM entries WHERE project_id=1"))
        check("la recherche des factures d'un mandat utilise idx_invoices_project_status", "idx_invoices_project_status" in plan(mig, "SELECT id FROM invoices WHERE project_id=1 AND status='issued'"))
        check("la recherche d'un type d'événement du journal utilise idx_audit_event", "idx_audit_event" in plan(mig, "SELECT id FROM audit WHERE event='x'"))
        essai = os.path.join(work, "essais.db"); shutil.copy(mig, essai)      # les essais d'écriture se font sur une copie : la base migrée reste intacte pour la suite
        check("les protections de rc48 restent actives (doublon d'adresse à la casse près refusé)", R.attempt(essai, R.ADDR, ("egg be",)) is not None)
        check("l'avoir sur demi-centime reste accepté (plafond rc48 intact)", R.attempt(essai, R.HALF) is None)
        check("les factures émises restent protégées : on ne peut ni les modifier ni les supprimer (déclencheurs d'origine)", R.attempt(essai, "UPDATE invoices SET qty=99 WHERE id=3") is not None and R.attempt(essai, "DELETE FROM invoices WHERE id=3") is not None)
        mig2 = os.path.join(work, "migre-vierge.db"); shutil.copy(base, mig2); run_init(ROOT, mig2)
        neuve = os.path.join(work, "neuve49.db"); rc, out = run_init(ROOT, neuve)
        check("une base neuve rc49 a exactement les mêmes objets (texte SQL compris), les mêmes tables et les mêmes colonnes qu'une base rc48 migrée", rc == 0 and R.schema_text(neuve) == R.schema_text(mig2) and forme(colonnes(neuve)) == forme(colonnes(mig2)), out)

        print("== 3. Retour arrière rc49 -> rc48 : le code rc48 sur la base migrée (e) ==")
        rb = os.path.join(work, "retour48.db"); shutil.copy(mig, rb)
        rc, out = run_init(src48, rb); check("rc48 démarre sur la base migrée par rc49 (version " + out + ")", rc == 0 and out == "9.2-rc48", out)
        check("rc48 n'a rien modifié : tables d'avant identiques ; tables et colonnes du lot toujours là et intactes ; objets identiques (les 3 index restent, inoffensifs)",
              empreinte(rb, cols48) == (fp0, n0) and empreinte(rb, colm) == full1 and colonnes(rb) == colm and R.objects(rb) == objm)
        rl = os.path.join(work, "lecture48.db"); shutil.copy(mig, rl); rc, o = lecture_rc48(src48, rl)
        check("(e) rc48 LIT la base migrée : 14 pages principales et les PDF figés répondent 200, les PDF servis sont identiques à ceux figés, la sauvegarde JSON se produit", rc == 0 and lecture_ok(o), o)
        check("(e) rc48 ÉCRIT dans la base migrée : un nouveau mandat et une nouvelle saisie par les formulaires (les colonnes du lot gardent leur valeur vide)",
              rc == 0 and un(rl, "SELECT COUNT(*) FROM projects WHERE name='Mandat créé par rc48' AND affaire_closed_at IS NULL AND payment_days IS NULL") == 1 and empreinte(rl, cols48, skip=BRUIT_LECTURE)[0] == empreinte(mig, cols48, skip=BRUIT_LECTURE)[0]
              and sqlite3.connect(rl).execute("SELECT * FROM projects WHERE name<>'Mandat créé par rc48' ORDER BY id").fetchall() == sqlite3.connect(mig).execute("SELECT * FROM projects ORDER BY id").fetchall())
        # après un allumage : paiements, clôture d'affaire et confirmation déjà écrits
        ra = os.path.join(work, "apres-allumage.db"); shutil.copy(migo, ra)
        c_ = sqlite3.connect(ra); c_.execute("UPDATE projects SET affaire_closed_at='2026-11-22T10:00:00', affaire_closed_by='admin', affaire_closed_note='clôturée (essai)', payment_days=30 WHERE id=1")
        c_.execute("INSERT INTO warning_confirmations(key,kind,value,label,reason,confirmed_by,confirmed_at) VALUES('po_solde:1','num','2.0','Dépassement','essai','admin','2026-11-22T10:00:00')"); c_.commit(); c_.close()
        cola = colonnes(ra); rc, out = run_init(src48, ra); fa = empreinte(ra, cola)
        check("(e) rc48 démarre aussi sur une base où l'allumage a déjà écrit (paiements, clôture d'affaire, confirmation) sans rien y modifier", rc == 0 and out == "9.2-rc48" and fa[1]["invoice_payments"] == 2 and fa[1]["warning_confirmations"] == 1, out)
        ra2 = os.path.join(work, "apres-allumage-lecture.db"); shutil.copy(ra, ra2); rc, o = lecture_rc48(src48, ra2)
        check("(e) rc48 lit cette base (pages, PDF figés, sauvegarde JSON) et y écrit ; la clôture et les paiements sont simplement ignorés", rc == 0 and lecture_ok(o), o)
        check("(e) rc48 n'a pas touché aux lignes du lot (paiements, clôture, délai, confirmation) : empreinte identique", empreinte(ra2, cola, skip=BRUIT_LECTURE)[0] == empreinte(ra, cola, skip=BRUIT_LECTURE)[0]
              and un(ra2, "SELECT affaire_closed_note FROM projects WHERE id=1") == "clôturée (essai)" and un(ra2, "SELECT payment_days FROM projects WHERE id=1") == 30)
        print("== 3 bis. Retour jusqu'à rc47 (outil retour_rc47) ==")
        rc, out = R.run_tool("base", rb); check("outil retour_rc47 (simulation) : s'exécute sans rien changer", rc == 0 and R.objects(rb) == objm and empreinte(rb, colm) == full1, out[-300:])
        rc, out = R.run_tool("base", rb, "--oui"); check("outil retour_rc47 --oui sur une base rc49 : réussi", rc == 0, out[-400:])
        objr = R.objects(rb)
        check("après l'outil : les objets propres à rc48 ont disparu, les 3 index de rc49 restent", NOUVEAUX <= objr and ("index", "idx_billing_addresses_label_nocase") not in objr, sorted(objr ^ objm))
        check("données identiques après l'outil (hors journal : une ligne rollback_rc47_schema ajoutée), tables du lot comprises", empreinte(rb, colonnes(rb), skip=("audit",)) == empreinte(mig, colm, skip=("audit",)), "")
        rc, out = run_init(src47, rb); check("rc47 démarre sur cette base (version " + out + ")", rc == 0 and out == "9.2-rc47", out)

        print("== 4. Sauvegardes JSON croisées rc49 <-> rc48 ==")
        js = os.path.join(work, "sauvegarde-rc49.json"); rc, out, err = R.export_json(ROOT, mig, js); check("sauvegarde JSON produite par rc49 (version " + out + ")", rc == 0 and out == "9.2-rc49", err)
        sk = R.SKIP_RESTORE
        cible = os.path.join(work, "restauree48.db"); rc, out, err = R.restore_rebuild(src48, js, cible)
        check("CONSTAT : rc48 REFUSE la sauvegarde JSON faite par rc49 (tables du lot et 4 colonnes de projects inconnues de lui) : message clair, la base visée reste vide (aucune ligne restaurée)",
              rc != 0 and "table inconnue : invoice_payments" in err and "colonnes inconnues" in err and un(cible, "SELECT COUNT(*) FROM projects") == 0 and un(cible, "SELECT COUNT(*) FROM invoices") == 0, err[-200:])
        allegee = os.path.join(work, "sauvegarde-rc49-allegee.json"); alleger_json(js, allegee)
        cible2 = os.path.join(work, "restauree48-allegee.db"); rc, out, err = R.restore_rebuild(src48, allegee, cible2)
        check("CONTOURNEMENT : la même sauvegarde allégée (2 tables du lot et 4 colonnes retirées, nombres de lignes ajustés) est restaurée par rc48, données d'avant identiques (hors journal et sessions)",
              rc == 0 and out == "reconstruite" and empreinte(cible2, cols48, skip=sk) == empreinte(mig, cols48, skip=sk), err)
        cible49 = os.path.join(work, "restauree49.db"); rc, out, err = R.restore_rebuild(ROOT, js, cible49)
        check("rc49 reconstruit une base depuis sa propre sauvegarde : tout est identique, tables du lot comprises (hors journal et sessions)", rc == 0 and out == "reconstruite" and empreinte(cible49, colonnes(cible49), skip=sk) == empreinte(mig, colm, skip=sk), err)
        js48 = os.path.join(work, "sauvegarde-rc48.json"); b48 = os.path.join(work, "pour-sauvegarde-rc48.db"); shutil.copy(base, b48)
        rc, out, err = R.export_json(src48, b48, js48); check("sauvegarde JSON produite par rc48, AVANT la mise en ligne (version " + out + ")", rc == 0 and out == "9.2-rc48", err)
        cible_x = os.path.join(work, "restauree-croisee.db"); rc, out, err = R.restore_rebuild(ROOT, js48, cible_x)
        cx_ = colonnes(cible_x) if rc == 0 else {}
        check("restauration croisée : rc49 reconstruit une base depuis la sauvegarde d'AVANT ; les tables du lot sont recréées VIDES, rien n'est présumé payé, données d'avant identiques",
              rc == 0 and out == "reconstruite" and TABLES_LOT <= set(cx_) and un(cible_x, "SELECT COUNT(*) FROM invoice_payments") == 0 and un(cible_x, "SELECT COUNT(*) FROM warning_confirmations") == 0
              and un(cible_x, "SELECT COUNT(*) FROM audit WHERE event='paiements_migration'") == 0 and empreinte(cible_x, cols48, skip=sk) == empreinte(b48, cols48, skip=sk), err)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print(f"\nRésultat : {len(R.OK)} vérifications réussies, {len(R.KO)} échec(s)." + ("" if not R.KO else " Échecs : " + "; ".join(R.KO)))
    return 1 if R.KO else 0


if __name__ == "__main__":
    sys.exit(main())
