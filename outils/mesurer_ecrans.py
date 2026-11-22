#!/usr/bin/env python3
"""Mesure de la tenue des écrans de Time Billing sur une base FICTIVE chargée (voir outils/generer_base_perf.py, docs/PERF-ECRANS.md).

Pour chaque écran : temps de réponse SERVEUR (de l'appel de la route au corps de la réponse, client de test Flask : ni réseau ni navigateur), temps processeur
(le plus stable quand la machine est partagée), nombre de requêtes SQL, temps passé dans SQLite, taille de la réponse et EMPREINTE de la réponse (corps normalisé :
nonce de sécurité et jeton de formulaire neutralisés) pour prouver qu'une optimisation ne change rien de ce qui s'affiche. Les PDF sont rendus avec
reportlab.rl_config.invariant=1 (ni date ni identifiant aléatoire) : deux rendus identiques ont les mêmes octets.

La base source n'est JAMAIS ouverte en écriture : elle est copiée dans un dossier jetable (hors du dépôt), l'application tourne sur la copie. Les écrans qui écrivent
(émission d'une facture, export de sauvegarde) passent APRÈS l'empreinte métier de la copie, dans une phase à part.

Usage :
  /root/venvs/rc25-test-venv/bin/python -I outils/mesurer_ecrans.py --db /chemin/timebilling.db --json /chemin/hors/depot/mesure.json [--code RACINE] [--repet 7] [--travail DOSSIER]
  /root/venvs/rc25-test-venv/bin/python -I outils/mesurer_ecrans.py --comparer AVANT.json APRES.json        (tableau avant/après + écrans dont la réponse a changé)
--code : racine du code à mesurer (défaut : ce dépôt ; l'état « avant » = un export de git archive d'un commit, hors du dépôt).
Le temps réel (« mur ») varie avec la charge de la machine (2 cœurs partagés) : le tableau donne la médiane et le mini de N passages, et le temps processeur.
"""
import argparse, hashlib, json, os, re, shutil, sqlite3, statistics, sys, tempfile, time
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))


def _inside(p, base):
    p, base = os.path.realpath(p), os.path.realpath(base)
    return p == base or p.startswith(base + os.sep)


class _Etat:
    instrumente = False
    requetes = []          # (texte normalisé, secondes) de la requête en cours de mesure
    actif = False


def _fabriquer(sqlite3_mod):
    class Curseur(sqlite3_mod.Cursor):
        def execute(self, sql, *a):
            t = time.thread_time()
            try: return super().execute(sql, *a)
            finally: _Etat.requetes.append([" ".join(sql.split())[:300], time.thread_time() - t]) if _Etat.actif else None
        def fetchone(self):
            t = time.thread_time(); r = super().fetchone(); self._noter(t); return r
        def fetchall(self):
            t = time.thread_time(); r = super().fetchall(); self._noter(t); return r
        def fetchmany(self, *a):
            t = time.thread_time(); r = super().fetchmany(*a); self._noter(t); return r
        def __next__(self):
            t = time.thread_time()
            try: return super().__next__()
            finally: self._noter(t)
        def _noter(self, t):
            if _Etat.actif and _Etat.requetes: _Etat.requetes[-1][1] += time.thread_time() - t

    class Connexion(sqlite3_mod.Connection):
        def execute(self, sql, *a):
            cur = self.cursor(Curseur); cur.execute(sql, *a); return cur
        def executemany(self, sql, *a):
            cur = self.cursor(Curseur); cur.executemany(sql, *a); return cur
    return Connexion


def normaliser(corps):
    """neutralise ce qui change à chaque requête sans rien changer à ce que l'utilisateur voit : nonce CSP, identifiants aléatoires de formulaire"""
    t = corps.decode("utf-8", "replace") if isinstance(corps, bytes) else corps
    t = re.sub(r'nonce="[^"]*"', 'nonce="N"', t)
    t = re.sub(r"nonce-[A-Za-z0-9_\-]+", "nonce-N", t)
    t = re.sub(r'(name="(?:uid|new_uid|csrf[^"]*|_token|form_token)"[^>]*value=")[^"]*"', r'\1X"', t)
    t = re.sub(r'(value=")[A-Za-z0-9_\-]{12}(" name="(?:uid|new_uid)")', r'\1X\2', t)
    return t.encode("utf-8")


def normaliser_pdf(b):
    return re.sub(rb"/(CreationDate|ModDate) \(D:[^)]*\)", b"/\\1 (D:X)", re.sub(rb"/ID \[<[0-9A-Fa-f]+> <[0-9A-Fa-f]+>\]", b"/ID [<X> <X>]", b))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db"); ap.add_argument("--json"); ap.add_argument("--code", default=os.path.dirname(HERE)); ap.add_argument("--repet", type=int, default=7)
    ap.add_argument("--travail", help="dossier jetable (nouveau ou vide, hors du dépôt)"); ap.add_argument("--comparer", nargs=2, metavar=("AVANT", "APRES"))
    ap.add_argument("--date", default="2026-11-20", help="jour figé de l'application pendant la mesure (AAAA-MM-JJ) : mêmes réponses d'un passage à l'autre, avant comme après")
    ap.add_argument("--seuil-ms", type=float, default=500.0)
    ap.add_argument("--etiquette", default="")
    ap.add_argument("--seulement", help="ne mesure que les écrans dont le libellé ou l'adresse contient ce texte (réglage rapide ; pas de phase d'écriture)")
    a = ap.parse_args(argv)
    if a.comparer: return comparer(*a.comparer, seuil=a.seuil_ms)
    if not a.db or not a.json: ap.error("--db et --json sont obligatoires")
    code = os.path.realpath(a.code)
    for chemin in (a.json, a.travail or "/tmp"):
        if _inside(chemin, code) or _inside(chemin, os.path.dirname(HERE)) or any(_inside(chemin, x) for x in ("/opt", "/data")): sys.exit("mesurer_ecrans : refusé : chemin dans le dépôt, /opt ou /data : " + chemin)
    travail = a.travail or tempfile.mkdtemp(prefix="perf-ecrans-")
    os.makedirs(travail, mode=0o700, exist_ok=True)
    if os.listdir(travail): sys.exit("mesurer_ecrans : le dossier de travail n'est pas vide : " + travail)
    dbc = os.path.join(travail, "timebilling.db"); shutil.copyfile(a.db, dbc)
    os.environ.update({"SECRET_KEY": "2" * 64, "COOKIE_SECURE": "0", "INVOICE_CHECK_WORDS": "", "APP_PASSWORD": "synthetic-test-password", "DB_PATH": dbc})
    for k in ("APP_USER", "APP_PASSWORD_HASH", "TRUST_PROXY", "SESSION_HOURS", "EXTERNAL_INVOICE_NUMBERS", "LICENSED_FONT_DIR", "BASE_DB", "QR_BILL_ENABLED"): os.environ.pop(k, None)
    sys.dont_write_bytecode = True; sys.path.insert(0, code)
    import warnings; warnings.filterwarnings("ignore")
    from reportlab import rl_config; rl_config.invariant = 1
    import app.app as m
    assert _inside(m.__file__, code), "mauvais code chargé : " + m.__file__
    from datetime import date as _date, datetime as _dt
    from app import billing_rules as rules
    jour = _date.fromisoformat(a.date); rules.utc_now = lambda: _dt(jour.year, jour.month, jour.day, 11, 0, 0); rules.local_today = lambda: jour    # horloge figée (jour donné, 12:00 à Zurich)
    Connexion = _fabriquer(sqlite3)
    connect_origine = m.connect

    def connect(path, autocommit=False):
        if not _Etat.instrumente: return connect_origine(path, autocommit)
        c = sqlite3.connect(path, timeout=15, isolation_level=None if autocommit else "", factory=Connexion); c.row_factory = sqlite3.Row; c.execute("PRAGMA foreign_keys=ON"); return c
    m.connect = connect
    m.DB = dbc; m.APP.config["TESTING"] = True
    c = m.APP.test_client()
    assert c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code == 302
    cn = sqlite3.connect(dbc); cn.row_factory = sqlite3.Row
    q = lambda sql, p=(): cn.execute(sql, p).fetchall()
    gros = q("SELECT project_id,COUNT(*) n FROM entries GROUP BY project_id ORDER BY n DESC,project_id LIMIT 1")[0]["project_id"]
    brouillons = [r[0] for r in q("SELECT id FROM invoices WHERE status='draft' ORDER BY id")]
    emises = [r[0] for r in q("SELECT id FROM invoices WHERE status='issued' ORDER BY id")]
    fac_milieu = emises[len(emises) // 2]
    avoirs_e = [r[0] for r in q("SELECT id FROM credit_notes WHERE status='issued' ORDER BY id")]
    avoirs_b = [r[0] for r in q("SELECT id FROM credit_notes WHERE status='draft' ORDER BY id")]
    dernier_mois = q("SELECT substr(MAX(work_date),1,7) FROM entries")[0][0]
    taille = {t: q(f"SELECT COUNT(*) FROM {t}")[0][0] for t in ("projects", "entries", "invoices", "credit_notes", "invoice_snapshots", "invoice_annex_entries", "audit")}
    taille["clients"] = q("SELECT COUNT(DISTINCT client) FROM projects")[0][0]
    cn.close()
    pages = [  # (famille, libellé, url)
        ("Tableau de bord", "Tableau de bord", "/?tab=dashboard"),
        ("Saisie", "Saisie des heures (formulaire + 15 dernières)", "/?tab=time"),
        ("Saisie", "Liste des saisies (page 1)", "/entries"),
        ("Saisie", "Liste des saisies (page 30)", "/entries?page=30"),
        ("Saisie", "Liste des saisies filtrée sur un mandat", f"/entries?project={gros}"),
        ("Saisie", "Liste des saisies, recherche de texte", "/entries?q=lot%2012"),
        ("Mandats", "Mandats et prévisionnel", "/?tab=mandates"),
        ("Mandats", "Fiche d'un mandat", f"/project/{gros}/edit"),
        ("Mandats", "Adresses de facturation", "/adresses"),
        ("Mandats", "Registre des factures historiques", "/historique"),
        ("Factures", "Édition des factures", "/?tab=billing"),
        ("Factures", "Factures et brouillons", "/?tab=archive"),
        ("Une facture", "Éditeur d'un brouillon", f"/invoice/{brouillons[0]}/edit"),
        ("Une facture", "Confirmation d'émission d'un brouillon", f"/issue/{brouillons[0]}"),
        ("Une facture", "PDF d'une facture émise (copie figée)", f"/invoice/{fac_milieu}.pdf"),
        ("Une facture", "PDF d'un brouillon (rendu à la demande)", f"/invoice/{brouillons[1]}.pdf"),
        ("Une facture", "Page « créer un avoir » d'une facture émise", f"/invoice/{fac_milieu}/credit"),
        ("Avoirs", "Détail d'un avoir émis", f"/credit/{avoirs_e[len(avoirs_e) // 2]}"),
        ("Avoirs", "PDF d'un avoir émis (copie figée)", f"/credit/{avoirs_e[len(avoirs_e) // 2]}.pdf"),
        ("Avoirs", "Détail d'un brouillon d'avoir", f"/credit/{avoirs_b[0]}"),
        ("Avoirs", "PDF d'un brouillon d'avoir (rendu à la demande)", f"/credit/{avoirs_b[0]}.pdf"),
        ("Calendrier", "Calendrier (mois courant)", "/calendrier"),
        ("Calendrier", "Calendrier (mois de la dernière saisie)", f"/calendrier?mois={dernier_mois}"),
        ("Calendrier", "Calendrier : fichier .ics", "/calendrier.ics"),
        ("Paramètres", "Paramètres et sauvegardes", "/?tab=settings"),
        ("Paramètres", "Import historique", "/?tab=migration"),
        ("Paramètres", "Changer le mot de passe", "/compte/mot-de-passe"),
        ("Exports", "Export des saisies (.csv)", "/entries.csv"),
        ("Exports", "Archive ZIP de tous les documents émis", "/archive.zip"),
        ("Exports", "Classeur Excel (.xlsx)", "/export/classeur.xlsx"),
    ]
    res = {"etiquette": a.etiquette, "code": code, "base": taille, "repet": a.repet, "ecrans": [], "phase_ecriture": []}
    print(f"base : {taille}", flush=True)
    if a.seulement: pages = [x for x in pages if a.seulement.lower() in (x[1] + x[2]).lower()]
    for fam, lib, url in pages:
        one = lambda: _une(c, url)
        # passage à froid (compte à part), puis N passages non instrumentés (temps), puis 1 passage instrumenté (SQL)
        _Etat.instrumente = False; _Etat.actif = False
        froid = one()
        mesures = [one() for _ in range(a.repet)]
        _Etat.instrumente = True; _Etat.actif = True; _Etat.requetes = []
        sql = one(); reqs = _Etat.requetes; _Etat.actif = False; _Etat.instrumente = False
        rep = Counter(r[0] for r in reqs)
        duree = {}
        for r in reqs: duree[r[0]] = duree.get(r[0], 0) + r[1]
        res["ecrans"].append({"famille": fam, "libelle": lib, "url": url, "statut": froid["statut"], "octets": froid["octets"], "empreinte": froid["empreinte"],
                              "mur_ms_med": round(statistics.median(x["mur"] for x in mesures) * 1000, 1), "mur_ms_min": round(min(x["mur"] for x in mesures) * 1000, 1),
                              "mur_ms_max": round(max(x["mur"] for x in mesures) * 1000, 1), "cpu_ms_med": round(statistics.median(x["cpu"] for x in mesures) * 1000, 1),
                              "froid_ms": round(froid["mur"] * 1000, 1), "requetes": len(reqs), "sql_ms": round(sum(r[1] for r in reqs) * 1000, 1),
                              "repetees": [[k, n, round(duree[k] * 1000, 1)] for k, n in rep.most_common(6) if n >= 5],
                              "lentes": [[k, round(v * 1000, 1)] for k, v in sorted(duree.items(), key=lambda kv: -kv[1])[:3]]})
        e = res["ecrans"][-1]
        print(f"{lib:62s} {e['statut']}  mur {e['mur_ms_med']:8.1f} ms (min {e['mur_ms_min']:8.1f})  cpu {e['cpu_ms_med']:8.1f} ms  SQL {e['requetes']:5d} req {e['sql_ms']:8.1f} ms  {e['octets']:>9d} o", flush=True)
    if a.seulement:
        with open(a.json, "w", encoding="utf-8") as f: json.dump(res, f, ensure_ascii=False, indent=1)
        return 0
    # --- empreinte métier de la copie (lecture seule), AVANT toute écriture
    sys.path.insert(0, HERE); import empreinte_metier as em
    res["empreinte_metier"] = empreinte(dbc, em); res["empreinte_source"] = empreinte(a.db, em)
    # --- phase d'écriture : émission de 3 brouillons (rendu PDF + figeage), export de sauvegarde
    for iid in brouillons[2:5]:
        _Etat.instrumente = True; _Etat.actif = True; _Etat.requetes = []
        t0 = time.perf_counter(); p0 = time.process_time()
        r = c.post(f"/issue/{iid}", data={"reliquat_treatment": "reporte"})
        mur, cpu = time.perf_counter() - t0, time.process_time() - p0
        reqs = _Etat.requetes; _Etat.actif = False; _Etat.instrumente = False
        st = sqlite3.connect(f"file:{dbc}?mode=ro", uri=True).execute("SELECT status,length(pdf) FROM invoices i JOIN invoice_snapshots s ON s.invoice_id=i.id WHERE i.id=?", (iid,)).fetchall()
        with c.session_transaction() as s: s.pop("_flashes", None)
        res["phase_ecriture"].append({"libelle": f"Émission du brouillon {iid} (POST /issue : contrôles, numéro, rendu PDF, figeage)", "mur_ms": round(mur * 1000, 1), "cpu_ms": round(cpu * 1000, 1),
                                      "requetes": len(reqs), "sql_ms": round(sum(x[1] for x in reqs) * 1000, 1), "resultat": [list(x) for x in st], "document": [list(x) for x in sqlite3.connect(f"file:{dbc}?mode=ro", uri=True).execute("SELECT i.number,i.invoice_date,i.issued_at,s.pdf_sha256 FROM invoices i JOIN invoice_snapshots s ON s.invoice_id=i.id WHERE i.id=?", (iid,))]})
        print(res["phase_ecriture"][-1]["libelle"], res["phase_ecriture"][-1]["mur_ms"], "ms", res["phase_ecriture"][-1]["resultat"], flush=True)
    # rendu direct d'un PDF d'une facture et d'un avoir (sans HTTP) : le coût de la génération seule
    from app import invoice_service, pdf_layout
    cx = m.connect(dbc)
    try:
        h, annex = invoice_service.live_data(cx, brouillons[1])
        for lib, fn in (("rendu seul d'une facture (pdf_layout.render_invoice)", lambda: pdf_layout.render_invoice(h, annex, issued=False)),):
            ts = []
            for _ in range(a.repet):
                t0 = time.perf_counter(); p0 = time.process_time(); out = fn(); ts.append((time.perf_counter() - t0, time.process_time() - p0))
            res["phase_ecriture"].append({"libelle": lib, "mur_ms": round(statistics.median(x[0] for x in ts) * 1000, 1), "cpu_ms": round(statistics.median(x[1] for x in ts) * 1000, 1),
                                          "octets": len(out[0] if isinstance(out, tuple) else out)})
            print(lib, res["phase_ecriture"][-1], flush=True)
    finally: cx.close()
    _Etat.instrumente = False
    res["empreinte_apres_emissions"] = empreinte(dbc, em)
    r = c.get("/backup"); res["phase_ecriture"].append({"libelle": "Export de sauvegarde JSON (/backup)", "statut": r.status_code, "octets": len(r.data)})
    with open(a.json, "w", encoding="utf-8") as f: json.dump(res, f, ensure_ascii=False, indent=1)
    print("écrit :", a.json)
    return 0


def empreinte(chemin, em):
    """empreinte de chaque table métier (outils/empreinte_metier.py), lecture seule ; seule exception : la table settings sans les repères de rappel que la CONNEXION écrit
    (qr_rappel_dernier, sauvegarde_rappel_dernier…) ni la colonne updated_at, qui portent l'heure de la connexion de la mesure"""
    cn = em.ouvrir(chemin); out = {}
    for t in em.TABLES_METIER:
        if t not in em.tables(cn): continue
        if t != "settings": out[t] = em.empreinte_table(cn, t); continue
        h = hashlib.sha256(); n = 0
        for r in cn.execute("SELECT key,value FROM settings WHERE key NOT LIKE '%rappel%' ORDER BY key"): h.update(json.dumps(list(r), ensure_ascii=False).encode()); n += 1
        out[t] = (n, h.hexdigest())
    cn.close(); return out


def _une(c, url):
    t0 = time.perf_counter(); p0 = time.process_time()
    r = c.get(url)
    corps = r.get_data()
    mur, cpu = time.perf_counter() - t0, time.process_time() - p0
    ct = r.headers.get("Content-Type", "")
    if "calendar" in ct: corps = re.sub(rb"DTSTAMP:[0-9TZ]+", b"DTSTAMP:X", corps)
    emp = hashlib.sha256(normaliser_pdf(corps) if "pdf" in ct else (corps if ("zip" in ct or "spreadsheet" in ct) and False else normaliser(corps))).hexdigest()[:16]
    if "zip" in ct or "spreadsheet" in ct: emp = _empreinte_zip(corps)
    return {"mur": mur, "cpu": cpu, "statut": r.status_code, "octets": len(corps), "empreinte": emp}


def _empreinte_zip(b):
    import io, zipfile
    z = zipfile.ZipFile(io.BytesIO(b)); h = hashlib.sha256()
    for n in sorted(z.namelist()):
        if n == "docProps/core.xml": continue            # classeur : date de création écrite par openpyxl
        d = z.read(n)
        if n == "LISEZMOI.txt": d = re.sub("Générée le [^\r]*".encode(), b"", d)
        h.update(n.encode()); h.update(hashlib.sha256(d).digest())
    return h.hexdigest()[:16]


def comparer(avant, apres, seuil=500.0):
    A, B = (json.load(open(x, encoding="utf-8")) for x in (avant, apres))
    pa = {e["url"]: e for e in A["ecrans"]}
    print(f"{'écran':62s} {'avant ms':>9s} {'après ms':>9s} {'cpu av.':>8s} {'cpu ap.':>8s} {'SQL av.':>8s} {'SQL ap.':>8s}  réponse")
    diff = 0
    for e in B["ecrans"]:
        x = pa.get(e["url"])
        if not x: continue
        same = x["empreinte"] == e["empreinte"] and x["statut"] == e["statut"]
        diff += 0 if same else 1
        print(f"{e['libelle'][:62]:62s} {x['mur_ms_med']:9.1f} {e['mur_ms_med']:9.1f} {x['cpu_ms_med']:8.1f} {e['cpu_ms_med']:8.1f} {x['requetes']:8d} {e['requetes']:8d}  {'identique' if same else 'DIFFÉRENTE'}")
    emp = A.get("empreinte_metier") == B.get("empreinte_metier") == A.get("empreinte_source") == B.get("empreinte_source")
    ecr = A.get("empreinte_apres_emissions") == B.get("empreinte_apres_emissions") and [x.get("document") for x in A["phase_ecriture"]] == [x.get("document") for x in B["phase_ecriture"]]
    print("après l'émission de 3 brouillons (numéros, dates, PDF figés, tables métier) :", "identique" if ecr else "DIFFÉRENT")
    emp = emp and ecr
    print("empreinte métier (tables métier) :", "identique" if emp else "DIFFÉRENTE", "·", "écrans à réponse différente :", diff)
    return 0 if emp and not diff else 2


if __name__ == "__main__":
    sys.exit(main())
