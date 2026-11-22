#!/usr/bin/env python3
"""Générateur DÉTERMINISTE d'une base Time Billing FICTIVE « chargée », pour mesurer la tenue des écrans (docs/PERF-ECRANS.md).

Charge par défaut (échelle 1) : 30 clients, 120 mandats (4 par client), 3 000 saisies, 600 factures (570 émises + 30 brouillons), 80 avoirs
(72 émis + 8 brouillons), sur 3 ans (nov. 2023 → oct. 2026). Aucune donnée réelle : noms « Client 07 », « Mandat 07-3 », montants et dates tirés
d'un générateur pseudo-aléatoire à graine fixe (random.Random(graine)) : mêmes paramètres → mêmes lignes métier (le contrôle de déterminisme
écarte seulement les colonnes d'horodatage que SQLite remplit lui-même avec l'horloge de la machine : created_at, updated_at ; les PDF figés sont sans date ni identifiant aléatoire : reportlab.rl_config.invariant=1, pendant la génération seulement).

Les mandats, les factures (création, émission, PDF figé, instantané, annexe) et les avoirs passent par l'APPLICATION elle-même (client de test Flask,
mêmes routes, mêmes contrôles que l'utilisateur) : la base obtenue est valide du point de vue des règles et des déclencheurs. Seules les saisies sont
écrites en SQL (même requête que la route /entry, avec created_at explicite) : 3 000 formulaires n'apportent rien de plus.
L'horloge de l'application (billing_rules.utc_now / local_today) est FIGÉE pendant la génération sur la date de chaque émission : les factures sont
émises « le jour dit », sans antidatage, et la numérotation suit l'ordre chronologique.

Usage :
  /root/venvs/rc25-test-venv/bin/python -I outils/generer_base_perf.py --out /chemin/neuf/hors/depot [--echelle 1.0] [--graine 20261120]
--out : dossier NEUF ou vide, hors du dépôt, jamais sous /opt ni /data. Il reçoit timebilling.db (+ import-staging éventuel).
Le code importé est celui du dépôt où se trouve ce fichier, ou celui de --code DOSSIER (ex. export de git archive pour mesurer l'état « avant »).
"""
import argparse, os, random, shutil, sys, time
from datetime import date, datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
DEBUT = date(2023, 11, 1)          # début de la fenêtre de 3 ans
FIN_PERIODES = date(2026, 9, 30)   # dernière fin de période facturée
FIN_EMISSIONS = date(2026, 10, 31) # aucune émission après cette date

EMETTEUR = {"issuer_name": "Émetteur Fictif Sàrl", "issuer_address": "Rue de Test 2\n1200 Genève", "account_holder": "Émetteur Fictif Sàrl",
            "iban": "CH00 0000 0000 0000 0000 0", "payment_terms": "Paiement à 30 jours sur le compte:", "issuer_vat_number": "CHE-000.000.000 TVA (fictif)"}


def _refuser(msg):
    sys.stderr.write("generer_base_perf : refusé : " + msg + "\n"); sys.exit(2)


def _dossier_sur(out, code_root):
    w = os.path.realpath(out)
    for interdit in ("/opt", "/data", "/etc", "/var/lib"):
        if w == interdit or w.startswith(interdit + os.sep): _refuser(f"{out} est sous {interdit}")
    for racine in {os.path.realpath(code_root), os.path.realpath(os.path.dirname(HERE))}:
        if w == racine or w.startswith(racine + os.sep) or racine.startswith(w + os.sep): _refuser("le dossier de sortie doit être hors du dépôt")
    if os.path.lexists(w) and (not os.path.isdir(w) or os.listdir(w)): _refuser("le dossier de sortie existe et n'est pas vide")
    os.makedirs(w, mode=0o700, exist_ok=True)
    return w


class Horloge:
    """Horloge figée de l'application : set(jour) place « maintenant » à 10:00 locale de ce jour (+ quelques secondes d'incrément, pour que deux émissions du même jour
    n'aient pas le même horodatage)."""
    def __init__(self, rules):
        self.rules, self.jour, self.n, self.conn_session = rules, DEBUT, 0, None
        rules.utc_now = self.utc_now
        rules.local_today = self.local_today

    def set(self, jour):
        if jour != self.jour:
            self.n = 0; self.jour = jour
            if self.conn_session: self.conn_session()      # la session web de la génération reste « jeune » aux yeux de l'horloge figée
        self.jour = jour

    def utc_now(self):
        self.n += 1
        return datetime(self.jour.year, self.jour.month, self.jour.day, 9, 0, 0) + timedelta(seconds=self.n)

    def local_today(self): return self.jour


def planifier(echelle, graine):
    """Plan complet et déterministe (aucune base touchée) : mandats, saisies, périodes de facturation. Renvoie un dict de listes."""
    rnd = random.Random(graine)
    n_clients = max(1, round(30 * echelle)); n_mandats = max(1, round(120 * echelle)); n_saisies = max(1, round(3000 * echelle))
    n_factures = max(1, round(600 * echelle)); n_avoirs = max(0, round(80 * echelle)); n_brouillons = max(0, round(30 * echelle)); n_avoirs_brouillons = round(8 * echelle)
    par_client = max(1, -(-n_mandats // n_clients))
    mandats = []
    for i in range(n_mandats):
        cl = i // par_client + 1
        debut = DEBUT + timedelta(days=(i * 7) % 180)
        mandats.append({"i": i, "client": f"Client {cl:02d}", "name": f"Mandat {cl:02d}-{i % par_client + 1} (fictif)", "rate": rnd.choice((900, 1000, 1100, 1200, 1300)),
                        "vat": rnd.choice((8.1, 8.1, 8.1, 0.0)), "start": debut, "ordered": 60 + rnd.randrange(0, 40)})
    par_mandat_f = max(1, round(n_factures / n_mandats)); par_mandat_s = max(par_mandat_f, round(n_saisies / n_mandats))
    # périodes : la fenêtre [début du mandat, FIN_PERIODES] coupée en par_mandat_f tranches contiguës de même longueur
    for m in mandats:
        total = (FIN_PERIODES - m["start"]).days + 1; pas = total // par_mandat_f; per = []
        for k in range(par_mandat_f):
            d0 = m["start"] + timedelta(days=k * pas); d1 = FIN_PERIODES if k == par_mandat_f - 1 else m["start"] + timedelta(days=(k + 1) * pas - 1)
            per.append((d0, d1))
        m["periodes"] = per
        # saisies : chaque tranche reçoit au moins 1 saisie, au total par_mandat_s ; durées multiples de 2 h (la quantité en jours reste un multiple de 0,25)
        reparti = [par_mandat_s // par_mandat_f + (1 if k < par_mandat_s % par_mandat_f else 0) for k in range(par_mandat_f)]
        saisies = []
        for (d0, d1), n in zip(per, reparti):
            jours = sorted(rnd.sample(range((d1 - d0).days + 1), min(n, (d1 - d0).days + 1)))
            for j in jours:
                h = rnd.choice((2, 2, 4, 4, 6, 8)); debut_h = rnd.choice((8, 9, 13, 14))
                fin = debut_h + h
                saisies.append({"date": d0 + timedelta(days=j), "start": f"{debut_h:02d}:00", "end": f"{fin:02d}:00", "hours": float(h),
                                "description": rnd.choice(("Analyse du besoin", "Réunion de suivi", "Développement", "Recette et corrections", "Documentation", "Atelier avec le client",
                                                           "Préparation de la livraison", "Support utilisateurs")) + f" — lot {rnd.randrange(1, 40)}"})
        m["saisies"] = saisies
    # émissions : une par (mandat, tranche) ; les n_brouillons dernières tranches de mandats tirés au sort restent des brouillons
    emissions = []
    for m in mandats:
        for k, (d0, d1) in enumerate(m["periodes"]):
            heures = sum(s["hours"] for s in m["saisies"] if d0 <= s["date"] <= d1)
            if heures > 0: emissions.append({"mandat": m["i"], "k": k, "from": d0, "to": d1, "hours": heures, "date": min(d1 + timedelta(days=3 + (m["i"] % 5)), FIN_EMISSIONS)})
    derniers = [e for e in emissions if e["k"] == par_mandat_f - 1]
    for e in rnd.sample(derniers, min(n_brouillons, len(derniers))): e["brouillon"] = True
    emissions.sort(key=lambda e: (e["date"], e["mandat"], e["k"]))
    emises = [e for e in emissions if not e.get("brouillon")]
    for k, e in enumerate(rnd.sample(emises, min(n_avoirs, len(emises)))):
        e["avoir"] = rnd.choice((5, 10, 15, 20, 25)); e["rembourse"] = rnd.random() < 0.5
        if k < n_avoirs_brouillons: e["avoir_brouillon"] = True
    return {"mandats": mandats, "emissions": emissions, "n_clients": n_clients}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True); ap.add_argument("--echelle", type=float, default=1.0); ap.add_argument("--graine", type=int, default=20261120)
    ap.add_argument("--code", default=os.path.dirname(HERE), help="racine du code à charger (défaut : ce dépôt)")
    a = ap.parse_args(argv)
    code = os.path.realpath(a.code)
    out = _dossier_sur(a.out, code)
    os.environ.update({"SECRET_KEY": "1" * 64, "COOKIE_SECURE": "0", "INVOICE_CHECK_WORDS": "", "APP_PASSWORD": "synthetic-test-password",
                       "DB_PATH": os.path.join(out, "timebilling.db")})
    for k in ("APP_USER", "APP_PASSWORD_HASH", "TRUST_PROXY", "SESSION_HOURS", "EXTERNAL_INVOICE_NUMBERS", "LICENSED_FONT_DIR", "BASE_DB", "QR_BILL_ENABLED"): os.environ.pop(k, None)
    sys.dont_write_bytecode = True; sys.path.insert(0, code)
    from reportlab import rl_config
    rl_config.invariant = 1      # PDF sans date ni identifiant aléatoires (génération seulement) : mêmes lignes → mêmes octets, donc mêmes empreintes de PDF figés
    import app.app as m
    from app import billing_rules as rules, post_billing
    assert os.path.realpath(m.__file__).startswith(code + os.sep), "mauvais code chargé"
    plan = planifier(a.echelle, a.graine)
    t0 = time.time(); clk = Horloge(rules); clk.set(DEBUT)
    m.DB = os.path.join(out, "timebilling.db"); m.init(); m.APP.config["TESTING"] = True
    c = m.APP.test_client()
    assert c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code == 302
    c.post("/settings", data=EMETTEUR)
    def rajeunir_session():
        cn = m.connect(m.DB)
        try: cn.execute("UPDATE web_sessions SET created_at=?", (rules.utc_now_iso(),)); cn.commit()
        finally: cn.close()
    clk.conn_session = rajeunir_session
    # --- mandats (par l'application)
    for mm in plan["mandats"]:
        r = c.post("/project", data={"name": mm["name"], "rate": str(mm["rate"]), "day_hours": "8", "vat": str(mm["vat"]), "client": mm["client"], "start_date": mm["start"].isoformat(),
                                     "duration_months": "36", "ordered_days": str(mm["ordered"]), "po": f"BC-{mm['i'] + 1:04d}", "project_number": f"P-{mm['i'] + 1:04d}",
                                     "billing_address": f"{mm['client']} SA\nRue Imaginaire {mm['i'] % 90 + 1}\n9999 Nulle-Part"})
        assert r.status_code == 302
    conn = sqlite3_connect(m)
    ids = {r["name"]: r["id"] for r in conn.execute("SELECT id,name FROM projects")}
    for mm in plan["mandats"]: mm["id"] = ids[mm["name"]]
    # --- saisies (SQL : la requête de la route /entry, created_at explicite)
    n = 0
    for mm in plan["mandats"]:
        for s in mm["saisies"]:
            conn.execute(f"INSERT INTO entries(id,work_date,project_id,start_time,end_time,hours,description,created_at) VALUES({post_billing.NEXT_ENTRY_ID},?,?,?,?,?,?,?)",
                         (s["date"].isoformat(), mm["id"], s["start"], s["end"], s["hours"], s["description"], s["date"].isoformat() + " 18:00:00")); n += 1
    conn.commit(); conn.close()
    print(f"mandats : {len(plan['mandats'])} · saisies : {n} · {time.time() - t0:.1f} s", flush=True)
    # --- factures puis avoirs, dans l'ordre chronologique des émissions
    refus = []; nf = na = nbr = nab = nrb = 0; cn_after = []
    for e in plan["emissions"]:
        mm = plan["mandats"][e["mandat"]]
        _flashes(c); clk.set(e["date"])
        qty = e["hours"] / 8.0
        r = c.post("/invoice", data={"project_id": str(mm["id"]), "period_from": e["from"].isoformat(), "period_to": e["to"].isoformat(), "qty": f"{qty:.4f}".rstrip("0").rstrip("."), "unit": "day"})
        iid = m_scalar(m, "SELECT MAX(id) FROM invoices")
        if iid is None: refus.append((mm["name"], e["from"].isoformat(), [x for _, x in _flashes(c)][:3])); continue
        if e.get("brouillon"): nbr += 1; e["id"] = iid; continue
        _flashes(c); r = c.post(f"/issue/{iid}", data={"reliquat_treatment": "reporte"})
        st = m_scalar(m, "SELECT status FROM invoices WHERE id=?", (iid,))
        if st != "issued": refus.append((mm["name"], e["from"].isoformat(), [x for _, x in _flashes(c)][:3])); continue
        e["id"] = iid; nf += 1
        if e.get("avoir"):
            clk.set(min(e["date"] + timedelta(days=9), FIN_EMISSIONS))
            ht = round(e["hours"] / 8.0 * mm["rate"] * e["avoir"] / 100.0, 2)
            r = c.post(f"/invoice/{iid}/credit", data={"reason": "Remise commerciale fictive", "treatment": "remboursement", "amount": f"{ht:.2f}"})
            cid = m_scalar(m, "SELECT MAX(id) FROM credit_notes")
            cx = m.connect(m.DB); cx.execute("UPDATE credit_notes SET created_at=? WHERE id=? AND status='draft'", (clk.utc_now().isoformat(sep=" "), cid)); cx.commit(); cx.close()   # created_at est figé dans le PDF/l'instantané de l'avoir : horloge figée, pas celle de SQLite
            if e.get("avoir_brouillon"): nab += 1; continue
            _flashes(c); c.post(f"/credit/{cid}/issue")
            if m_scalar(m, "SELECT status FROM credit_notes WHERE id=?", (cid,)) == "issued":
                na += 1
                if e["rembourse"]:     # un avoir sur deux est remboursé (en entier, 5 jours plus tard) : des opérations d'avoir existent dans la base
                    cx = m.connect(m.DB); cnr = cx.execute("SELECT * FROM credit_notes WHERE id=?", (cid,)).fetchone()
                    solde = m.credits.position(cx, cnr)["balance"]; cx.close()
                    clk.set(min(e["date"] + timedelta(days=14), FIN_EMISSIONS)); _flashes(c)
                    c.post(f"/credit/{cid}/refund", data={"amount": f"{solde:.2f}", "executed_on": clk.local_today().isoformat(), "note": "Remboursement fictif"})
                    nrb += 1
            else: refus.append((mm["name"], "avoir", [x for _, x in _flashes(c)][:3]))
        if nf % 100 == 0: print(f"  … {nf} factures émises, {na} avoirs · {time.time() - t0:.0f} s", flush=True)
    print(f"factures émises : {nf} · brouillons : {nbr} · avoirs émis : {na} · avoirs brouillons : {nab} · remboursements : {nrb} · refus : {len(refus)} · {time.time() - t0:.1f} s")
    for x in refus[:10]: print("  refus :", x)
    clk.set(FIN_EMISSIONS)
    return 0 if not refus else 1


def sqlite3_connect(m):
    conn = m.connect(m.DB); return conn


def m_scalar(m, q, a=()):
    conn = m.connect(m.DB)
    try: return conn.execute(q, a).fetchone()[0]
    finally: conn.close()


def _flashes(c):
    with c.session_transaction() as s: return s.pop("_flashes", [])      # lit ET vide les messages (sinon le cookie de session grossit)


if __name__ == "__main__":
    sys.exit(main())
