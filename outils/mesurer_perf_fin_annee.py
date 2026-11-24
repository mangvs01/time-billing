"""BFA-PERF — mesure la tenue des écrans « Fin d'année » sur l'année CHARGÉE FICTIVE (outils/generer_annee_chargee.py : 5 000 mouvements, 600 factures, 80 comptes, 3 ans).
Rejoue le travail du propriétaire PAR L'APPLICATION (client de test Flask, aucune base réelle, aucun réseau, date du jour figée au 18/11/2026) et chronomètre chaque écran et chaque action.
Écrit un rapport JSON : temps (ms) de chaque étape, mémoire (pic RSS, pic tracemalloc des écrans), EMPREINTE MÉTIER = tous les chiffres lus dans l'application + leur hachage (à comparer avant / après une optimisation : elle ne doit rien changer).

  python -m outils.mesurer_perf_fin_annee [--sortie rapport.json] [--repetitions 3]"""
import argparse, cProfile, hashlib, io, json, os, pstats, resource, shutil, sqlite3, sys, tempfile, time, tracemalloc
from unittest import mock

os.environ.setdefault("APP_PASSWORD", "mot-de-passe-de-test-123"); os.environ.setdefault("SECRET_KEY", "k" * 40); os.environ.setdefault("COOKIE_SECURE", "0")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), "bfa-perf-boot.db"))
import app.app as m
from outils import generer_annee_chargee as gen
from tests import fixtures_fin_annee as fx

ANNEE = 2026
SEUIL_MS = 2000


def trace(*a): print(time.strftime('%H:%M:%S'), *a, file=sys.stderr, flush=True)


ARRET = [None]           # --arreter-apres NOM : s'arrête après cette action (mesurer l'ancien code, trop lent pour finir le scénario complet en 10 minutes)


class Arret(Exception): pass


PROFIL = set()           # noms d'actions à profiler (option --profil) : affiche les 12 fonctions les plus coûteuses (temps cumulé)


class _Profil:
    def __init__(self, nom): self.nom = nom; self.p = cProfile.Profile() if nom in PROFIL else None
    def __enter__(self):
        if self.p: self.p.enable()
    def __exit__(self, *e):
        if self.p:
            self.p.disable(); print("\n--- PROFIL %s ---" % self.nom, file=sys.stderr); st = pstats.Stats(self.p, stream=sys.stderr); st.sort_stats("tottime").print_stats(12); st.sort_stats("cumulative").print_stats(r"fin_annee|categorisation|openpyxl/(workbook|worksheet)", 12)


CPU = {}                  # nom de l'étape -> temps CPU (ms) : le temps réel dépend de la charge de la machine (sessions voisines), pas le temps CPU


def _top(): return (time.perf_counter(), time.process_time())


def _fin(t, nom):
    CPU[nom] = round((time.process_time() - t[1]) * 1000, 1); return round((time.perf_counter() - t[0]) * 1000, 1)


def rss_mo(): return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


class Chrono:
    def __init__(self): self.etapes = []
    def mesure(self, nom, fn, *a, **k):
        t = time.perf_counter(); r = fn(*a, **k); ms = round((time.perf_counter() - t) * 1000, 1)
        self.etapes.append(dict(etape=nom, ms=ms, rss_mo=rss_mo())); return r


def _scalaire(db, q, *p):
    c = sqlite3.connect(db)
    try: return c.execute(q, p).fetchone()[0]
    finally: c.close()


def _empreinte(fin, billing, c, mes):
    """Tous les chiffres métier lus dans l'application (centimes) ; le hachage ne dépend que d'eux."""
    from app.fin_annee.grandlivre import service as gl
    from app.fin_annee.tresorerie import service as ts
    from app.fin_annee.simulateur import service as sv
    from app.fin_annee.paiements import regles as regles_pay, facturation
    aujourd = gen.AUJOURDHUI.isoformat()
    g = gl.construire(fin, billing, ANNEE, aujourd); i = g["impot"]; res = g["etats"]["resultat"]; e = {}
    e["nb_mouvements"] = _scalaire(fin, "SELECT COUNT(*) FROM fin_mouvement"); e["nb_releves"] = _scalaire(fin, "SELECT COUNT(*) FROM fin_import")
    e["somme_mouvements"] = _scalaire(fin, "SELECT SUM(montant_centimes) FROM fin_mouvement")
    e["rapprochements_actifs"] = _scalaire(fin, "SELECT COUNT(*) FROM fin_rapprochement WHERE statut='actif'"); e["somme_rapprochee"] = _scalaire(fin, "SELECT SUM(montant_centimes) FROM fin_rapprochement WHERE statut='actif'")
    e["liens"] = [tuple(r) for r in sqlite3.connect(fin).execute("SELECT mouvement_id, facture_id, montant_centimes FROM fin_rapprochement WHERE statut='actif' ORDER BY mouvement_id, facture_id")]
    e["classements"] = [tuple(r) for r in sqlite3.connect(fin).execute("SELECT mouvement_id, compte, etat FROM fin_categorisation ORDER BY mouvement_id")]
    e["produits"] = res["produits"]["reel"]; e["charges"] = res["charges"]["reel"]; e["bascule"] = g["bascule"]; e["travaux"] = g["travaux"]["valeur"]
    e["nb_ecritures"] = len(g["ecritures"]); e["ecritures"] = [(x.source, [tuple(l[:3]) for l in x.lignes]) for x in g["ecritures"]]
    e["totaux_pd"] = list(g["totaux_partie_double"]); e["non_classes"] = g["nb_non_classes"]; e["controles"] = [(x["cle"], x["niveau"]) for x in g["controles"]]
    e["bilan"] = [(l["numero"], l.get("reel"), l.get("prevu")) for l in g["etats"]["bilan"]["actif"] + g["etats"]["bilan"]["passif"]]; e["bilan_equilibre"] = g["etats"]["bilan"]["equilibre"]
    e["impot"] = dict(avant_impot=i["avant_impot"], total=i["calcul"]["impot_total"], ifd=i["calcul"]["ifd"], ge=i["calcul"]["impot_benefice_cantonal"], capital=i["calcul"].get("impot_capital"), acomptes=i["acomptes"]["total"], reste=i["reste"])
    t = ts.construire(fin, billing, aujourd); e["tres"] = dict(depart=t["solde_depart"], marge=t["marge"], bas_prudent=t["prevision"]["prudent"]["bas"], alertes=[a["cle"] for a in t["alertes"]],
                                                             normal=[(d, v) for d, v in t["prevision"]["normal"]["jours"]][:: 7], fin=t["prevision"]["normal"]["jours"][-1])
    ctx = sv.contexte(fin, billing, ANNEE, aujourd)
    e["simu_lpp"] = sv.simuler("lpp", dict(montant="10000", lacune="50000", taux_marginal="30", employeur=""), ctx)["resultat"]
    f = facturation.factures(billing); du, _ = regles_pay.etat_depart(f, [dict(mouvement_id=a, facture_id=b, montant_centimes=c_) for a, b, c_ in [x[:3] for x in e["liens"]]])
    e["factures_ouvertes"] = {x["numero"]: du[x["id"]] for x in f if du[x["id"]] > 0}
    e["pdf_une_page_octets_texte"] = None
    brut = json.dumps(e, sort_keys=True, default=str); e["hachage"] = hashlib.sha256(brut.encode()).hexdigest()
    return e


def mesurer(repetitions=3, log=print, garder=None):
    from app.fin_annee.paiements import regles as regles_pay, facturation
    work = tempfile.mkdtemp(prefix="bfa-perf-"); billing = os.path.join(work, "timebilling.db"); fin = os.path.join(work, "fin-annee.db")
    env = {k: os.environ.pop(k, None) for k in ("FIN_ANNEE_ENABLED", "FIN_ANNEE_DB_PATH", "QR_BILL_ENABLED", "INVOICE_CHECK_WORDS")}
    os.environ.update(INVOICE_CHECK_WORDS="", FIN_ANNEE_ENABLED="1", FIN_ANNEE_DB_PATH=fin)
    ch = Chrono(); r = {"volume": {}, "ecrans": {}, "actions": {}}
    try:
        m.DB = billing; m.init(); m.APP.config["TESTING"] = True
        ch.mesure("generer_facturation (hors mesure)", gen.generer_facturation, billing)
        mv = ch.mesure("generer_mouvements (hors mesure)", gen.mouvements); releves = ch.mesure("generer_camt (hors mesure)", gen.camt_mensuels)
        vrai = {(x["nom"], x["libelle"]): x["compte"] for x in mv}
        c = m.APP.test_client(); assert c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code == 302
        A = r["actions"]; E = r["ecrans"]
        def action(nom, fn):
            trace('action', nom); t = _top()
            with _Profil(nom): out = fn()
            A[nom] = _fin(t, nom); trace('  ->', A[nom], 'ms', 'cpu', CPU[nom])
            if ARRET[0] == nom: raise Arret(nom)
            return out
        def ecran(nom, url, attendu=200):
            ts = []; cs = []; trace('ecran', nom)
            for _ in range(repetitions):
                w = time.perf_counter(); cp = time.process_time(); rep = c.get(url)
                ts.append(round((time.perf_counter() - w) * 1000, 1)); cs.append(round((time.process_time() - cp) * 1000, 1)); assert rep.status_code == attendu, (url, rep.status_code)
            trace('  ->', ts, 'cpu', cs); E[nom] = dict(premier_ms=ts[0], min_ms=min(ts), cpu_min_ms=min(cs), octets=len(rep.get_data()))
            return rep
        def post(url, **data):
            rep = c.post(url, data=data); assert rep.status_code in (200, 302), (url, rep.status_code); return rep
        try:
            with mock.patch("app.billing_rules.local_today", return_value=gen.AUJOURDHUI):
                # --- 1. écran vide (base neuve)
                ecran("accueil (vide)", "/fin-annee")
                post("/fin-annee/releves/compte", iban=fx.IBAN_ESPACES)
                # --- 2. import : 34 relevés mensuels, un à un (le propriétaire dépose un fichier par mois)
                t0 = _top(); par_fichier = []
                for nom, octets in releves:
                    trace('import', nom); t = _top(); rep = c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(octets), nom)}, content_type="multipart/form-data")
                    par_fichier.append(round((time.perf_counter() - t[0]) * 1000, 1)); assert rep.status_code == 200 and "Relevé refusé" not in rep.get_data(as_text=True), nom
                A["import_34_releves_total"] = _fin(t0, "import_34_releves_total"); A["import_releve_mensuel_moyen"] = round(sum(par_fichier) / len(par_fichier), 1); A["import_releve_mensuel_max"] = max(par_fichier)
                A["import_releve_dernier"] = par_fichier[-1]
                r["volume"]["mouvements"] = _scalaire(fin, "SELECT COUNT(*) FROM fin_mouvement"); r["volume"]["factures"] = _scalaire(billing, "SELECT COUNT(*) FROM invoices WHERE status='issued'")
                r["volume"]["taille_fin_annee_db_ko"] = round(os.path.getsize(fin) / 1024); r["volume"]["taille_octets_camt_total_ko"] = round(sum(len(o) for _, o in releves) / 1024)
                octets = releves[-1][1]; A["reimport_dernier_releve (doublon refusé)"] = action("_", lambda: c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(octets), "x.xml")}, content_type="multipart/form-data") and 0) and 0
                A["reimport_dernier_releve (doublon refusé)"] = A.pop("_"); CPU["reimport_dernier_releve (doublon refusé)"] = CPU.pop("_")
                ecran("accueil (relevés importés)", "/fin-annee")
                # --- 3. rapprochement
                ecran("paiements (avant rapprochement)", "/fin-annee/paiements")
                action("rapprochement_auto", lambda: post("/fin-annee/paiements/auto"))
                ecran("paiements (après rapprochement)", "/fin-annee/paiements")
                cnx = sqlite3.connect(fin); cnx.row_factory = sqlite3.Row
                mvs = [dict(x) for x in cnx.execute("SELECT id, date, montant_centimes, libelle, contrepartie, reference FROM fin_mouvement")]
                liens = [dict(x) for x in cnx.execute("SELECT mouvement_id, facture_id, montant_centimes FROM fin_rapprochement WHERE statut='actif'")]
                annules = {(x[0], x[1]) for x in cnx.execute("SELECT mouvement_id, facture_id FROM fin_rapprochement WHERE statut='annule'")}; cnx.close()
                a = action("analyse_rapprochement (moteur seul)", lambda: regles_pay.analyser(mvs, facturation.factures(billing), liens, annules, facturation.delai_paiement(billing)))
                props = [(x["mouvement"]["id"], o["cle"]) for x in a["a_verifier"] for o in x["options"][:1]]; r["volume"]["propositions_a_confirmer"] = len(props)
                if props:
                    t = _top(); post("/fin-annee/paiements/confirmer", mouvement_id=str(props[0][0]), cle=props[0][1]); A["confirmer_un_rapprochement"] = _fin(t, "confirmer_un_rapprochement")
                    for mid, cle in props[1:]: post("/fin-annee/paiements/confirmer", mouvement_id=str(mid), cle=cle)
                # --- 4. plan comptable de 80 comptes puis classement
                ecran("comptes (avant classement)", "/fin-annee/comptes")
                plan = gen.csv_plan_80()
                rep = action("plan_apercu_80_comptes", lambda: c.post("/fin-annee/comptes/plan/apercu", data={"plan": (io.BytesIO(plan), "plan.csv")}, content_type="multipart/form-data"))
                html = rep.get_data(as_text=True); import re
                donnees = re.search(r'name="donnees"[^>]*value="([^"]*)"', html); emp = re.search(r'name="empreinte"[^>]*value="([^"]*)"', html)
                if donnees and emp:
                    import html as h; action("plan_importer_80_comptes", lambda: post("/fin-annee/comptes/plan/importer", donnees=h.unescape(donnees.group(1)), empreinte=h.unescape(emp.group(1))))
                else: A["plan_importer_80_comptes"] = None
                r["volume"]["comptes_au_plan"] = _scalaire(fin, "SELECT COUNT(*) FROM fin_compte")
                action("classer_automatique", lambda: post("/fin-annee/comptes/classer")); r["volume"]["a_valider"] = _scalaire(fin, "SELECT COUNT(*) FROM fin_categorisation WHERE etat='a_valider'")
                ecran("comptes (propositions à valider)", "/fin-annee/comptes")
                cnx = sqlite3.connect(fin); cnx.row_factory = sqlite3.Row
                a_traiter = [dict(x) for x in cnx.execute("SELECT m.id, m.libelle, m.contrepartie FROM fin_categorisation z JOIN fin_mouvement m ON m.id=z.mouvement_id WHERE z.etat='a_valider'")]; cnx.close()
                def valider(x): post("/fin-annee/comptes/valider", mouvement_id=str(x["id"]), compte=vrai[(x["contrepartie"], x["libelle"])])
                if a_traiter:
                    t = _top(); valider(a_traiter[0]); A["valider_un_classement"] = _fin(t, "valider_un_classement")
                    # le propriétaire classe quelques paiements de chaque fournisseur, l'application lui PROPOSE alors une règle, il l'accepte : les autres paiements se classent seuls
                    vus = {}; faits = 1; t = _top()
                    for x in a_traiter[1:]:
                        k = (x["contrepartie"], x["libelle"])
                        if vus.get(k, 0) < 3: vus[k] = vus.get(k, 0) + 1; valider(x); faits += 1
                    A["valider_%d_classements_a_la_main_total" % faits] = _fin(t, "valider_%d_classements_a_la_main_total" % faits)
                    from app.fin_annee.comptabilite import service as cs
                    props = cs.propositions(fin); r["volume"]["regles_proposees"] = len(props); ecran("comptes (règles proposées)", "/fin-annee/comptes")
                    if props:
                        action("accepter_une_regle", lambda: post("/fin-annee/comptes/regle/accepter", cle=props[0]["cle"], sens=props[0]["sens"], compte=props[0]["compte"]))
                        t = _top()
                        for pr in props[1:]: post("/fin-annee/comptes/regle/accepter", cle=pr["cle"], sens=pr["sens"], compte=pr["compte"])
                        A["accepter_%d_regles_total" % (len(props) - 1)] = _fin(t, "accepter_%d_regles_total" % (len(props) - 1))
                    cnx = sqlite3.connect(fin); cnx.row_factory = sqlite3.Row
                    reste = [dict(x) for x in cnx.execute("SELECT m.id, m.libelle, m.contrepartie FROM fin_categorisation z JOIN fin_mouvement m ON m.id=z.mouvement_id WHERE z.etat='a_valider'")]; cnx.close()
                    r["volume"]["restent_a_valider_apres_regles"] = len(reste)
                    for x in reste: valider(x)
                action("classer_automatique (2e passe)", lambda: post("/fin-annee/comptes/classer"))
                ecran("comptes (tout classé)", "/fin-annee/comptes")
                # --- 5. réglages puis écrans calculés
                for n, mnt in (("1020", gen.OUVERTURE), ("2800", 2000000), ("2970", gen.OUVERTURE - 2000000)): post("/fin-annee/grand-livre/ouverture", annee=str(ANNEE), compte=n, montant="%d.%02d" % (mnt // 100, mnt % 100))
                post("/fin-annee/grand-livre/cout-horaire", annee=str(ANNEE), cout="90")
                for k, val in (("taux_benefice", "11.5"), ("taux_capital", "0.5"), ("base", "apres_impot")): post("/fin-annee/impot/taux", annee=str(ANNEE), **{k: val})
                ecran("grand livre (2026)", "/fin-annee/grand-livre?annee=2026"); ecran("grand livre (2025)", "/fin-annee/grand-livre?annee=2025"); ecran("grand livre (2024)", "/fin-annee/grand-livre?annee=2024")
                ecran("impôt", "/fin-annee/impot?annee=2026"); ecran("trésorerie", "/fin-annee/tresorerie"); ecran("vue d'ensemble", "/fin-annee/vue-ensemble?annee=2026"); ecran("simulateur (ouverture)", "/fin-annee/et-si?annee=2026")
                t = _top(); rep = c.post("/fin-annee/et-si", data=dict(annee="2026", fiche="lpp", montant="10000", lacune="50000", taux_marginal="30", employeur="")); A["simulateur_calcul_lpp (POST)"] = _fin(t, "simulateur_calcul_lpp (POST)"); assert rep.status_code == 200
                # --- 6. exports
                rep = action("export_excel", lambda: c.get("/fin-annee/grand-livre/export.xlsx?annee=2026")); r["volume"]["export_excel_ko"] = round(len(rep.get_data()) / 1024); assert rep.status_code == 200 and rep.mimetype.endswith("sheet"), rep.status_code
                t = _top(); rep = c.get("/fin-annee/vue-ensemble/une-page.pdf?annee=2026"); A["export_pdf_une_page"] = _fin(t, "export_pdf_une_page"); r["volume"]["pdf_ko"] = round(len(rep.get_data()) / 1024); assert rep.status_code == 200 and rep.mimetype == "application/pdf"
                t = _top(); rep = c.get("/fin-annee/sauvegarde.json"); A["sauvegarde_json"] = _fin(t, "sauvegarde_json")
                # --- 7. mémoire : pic de chaque écran lourd (tracemalloc, une passe)
                mem = {}; tracemalloc.start()
                for nom, url in (("grand livre", "/fin-annee/grand-livre?annee=2026"), ("impôt", "/fin-annee/impot?annee=2026"), ("trésorerie", "/fin-annee/tresorerie"), ("vue d'ensemble", "/fin-annee/vue-ensemble?annee=2026"),
                                 ("paiements", "/fin-annee/paiements"), ("comptes", "/fin-annee/comptes"), ("export Excel", "/fin-annee/grand-livre/export.xlsx?annee=2026"), ("PDF", "/fin-annee/vue-ensemble/une-page.pdf?annee=2026")):
                    tracemalloc.reset_peak(); c.get(url); mem[nom] = round(tracemalloc.get_traced_memory()[1] / 1048576, 1)
                tracemalloc.stop(); r["memoire_pic_python_mo"] = mem
                # --- 8. empreinte métier
                r["empreinte"] = _empreinte(fin, billing, c, r)
                if garder:          # copie des deux bases FICTIVES (état de fin de scénario) pour itérer vite sur un écran sans rejouer tout le scénario
                    os.makedirs(garder, exist_ok=True); shutil.copy(billing, os.path.join(garder, "timebilling.db")); shutil.copy(fin, os.path.join(garder, "fin-annee.db"))
        except Arret: r["arrete_apres"] = ARRET[0]; r["cpu_ms"] = dict(CPU); return r
        r["memoire_pic_rss_mo"] = rss_mo(); r["cpu_ms"] = dict(CPU)
        r["lent_plus_de_2s"] = sorted([k for k, v in {**{k: x["cpu_min_ms"] for k, x in E.items()}, **{k: CPU.get(k, v) for k, v in A.items() if isinstance(v, (int, float))}}.items()
                                       if v > SEUIL_MS and "hors mesure" not in k and "total" not in k])     # le verdict porte sur le temps CPU (le temps réel gonfle quand la machine est chargée)
        return r
    finally:
        for k in ("FIN_ANNEE_DB_PATH", "FIN_ANNEE_ENABLED"): os.environ.pop(k, None)
        for k, v in env.items():
            if v is not None: os.environ[k] = v
        shutil.rmtree(work, ignore_errors=True)


def afficher(r):
    print("%-48s %10s %10s %10s" % ("ÉCRAN", "1re (ms)", "min (ms)", "CPU (ms)"))
    for k, v in r["ecrans"].items(): print("%-48s %10.1f %10.1f %10.1f   %s" % (k, v["premier_ms"], v["min_ms"], v["cpu_min_ms"], "⚠ > 2 s" if v["cpu_min_ms"] > SEUIL_MS else ""))
    print("\n%-48s %10s %10s" % ("ACTION", "ms", "CPU (ms)"))
    for k, v in r["actions"].items(): print("%-48s %10s %10s   %s" % (k, v, r["cpu_ms"].get(k, ""), "⚠ > 2 s" if isinstance(v, (int, float)) and r["cpu_ms"].get(k, v) > SEUIL_MS and "total" not in k else ""))
    print("\nvolume", r["volume"])
    if "empreinte" in r: print("mémoire pic RSS (Mo)", r["memoire_pic_rss_mo"], "; pic Python par écran (Mo)", r["memoire_pic_python_mo"]); print("lents (> 2 s CPU)", r["lent_plus_de_2s"]); print("empreinte", r["empreinte"]["hachage"])
    else: print("scénario arrêté après", r.get("arrete_apres"))


if __name__ == "__main__":
    p = argparse.ArgumentParser(); p.add_argument("--sortie"); p.add_argument("--repetitions", type=int, default=3); p.add_argument("--profil", action="append", default=[], help="nom d'une action à profiler (répétable)"); p.add_argument("--arreter-apres", help="s'arrêter après cette action (ex. rapprochement_auto)"); p.add_argument("--garder", help="dossier où copier les bases fictives de fin de scénario"); a = p.parse_args()
    PROFIL.update(a.profil); ARRET[0] = a.arreter_apres; r = mesurer(a.repetitions, garder=a.garder); afficher(r)
    if a.sortie: json.dump(r, open(a.sortie, "w"), indent=1, sort_keys=True, default=str)
