"""Recette de bout en bout du module « Fin d'année » (BFA-F8, rejouée par BFA-RECETTE2) sur une copie FICTIVE d'une année entière : base de facturation et relevé UBS inventés (tests/recette_fin_annee.py), parcours joué par
les écrans de l'application, comparaison de chaque chiffre à la vérité calculée à part, puis les nouveautés depuis F8 (tests/recette_fin_annee_nouveautes.py : aide courte, plan Abacus de la fiduciaire, export Excel, simulateur en POST,
PDF « en une page ») et le même parcours refait avec dix exports CSV de l'e-banking au lieu du camt.053 ; captures à 390 et 1280 px avec Playwright (Node). Un seul processus au premier plan, serveur local
(127.0.0.1, port libre) dans un fil, arrêt à la fin. Aucune donnée réelle, aucune base de production, aucun réseau externe. La date du jour est figée au 18/11/2026.
Usage : /root/venvs/rc25-test-venv/bin/python -I outils/recette_fin_annee.py [dossier_de_captures]      (sans dossier : pas de captures, tableau de comparaison seulement)"""
import datetime, json, os, shutil, subprocess, sys, tempfile, threading
from unittest import mock
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
sys.path.insert(0, ROOT)
sortie = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else None
work = tempfile.mkdtemp(prefix="fin-annee-f8-recette-")
os.environ.update({"SECRET_KEY": "0" * 64, "COOKIE_SECURE": "0", "INVOICE_CHECK_WORDS": "", "APP_PASSWORD": "synthetic-test-password", "DB_PATH": os.path.join(work, "t.db"),
                   "FIN_ANNEE_ENABLED": "1", "FIN_ANNEE_DB_PATH": os.path.join(work, "fin-annee.db")})
for k in ("APP_USER", "APP_PASSWORD_HASH", "TRUST_PROXY"): os.environ.pop(k, None)
import app.app as m
from werkzeug.serving import make_server
from tests import recette_fin_annee as rc, recette_fin_annee_nouveautes as nv

m.DB = os.environ["DB_PATH"]; m.init(); m.APP.config["TESTING"] = True; rc.base_facturation(m.DB)
c = m.APP.test_client(); assert c.post("/login", data={"username": m.SEC["user"], "password": "synthetic-test-password"}).status_code == 302
code = 0
try:
    with mock.patch("app.billing_rules.local_today", return_value=rc.AUJOURDHUI):
        mes = rc.parcours(work, c, m.DB, os.environ["FIN_ANNEE_DB_PATH"]); v = rc.verite()
        chf = lambda n: "%s%s.%02d" % ("-" if n < 0 else "", "{:,}".format(abs(n) // 100).replace(",", "’"), abs(n) % 100)
        lignes = [("Mouvements lus (10 relevés mensuels, 1 fichier)", v["nb_mouvements"], mes["nb_mouvements"], False), ("Solde de clôture au 31.10", v["cloture_31_10"], mes["cloture"], True),
                  ("Factures ouvertes au 31.10 (débiteurs)", v["debiteurs"], sum(mes["factures_ouvertes"].values()), True), ("Produits réels (factures − avoir)", v["produits_reels"], mes["produits_reels"], True),
                  ("Charges réelles", v["charges_reelles"], mes["charges_reelles"], True), ("Carnet de commandes (prévu)", v["carnet"], mes["carnet"], True), ("Travaux en cours au coût (prévu)", v["travaux_en_cours"], mes["travaux_en_cours"], True),
                  ("Bénéfice avant impôt au 31.12", v["avant_impot"], mes["avant_impot"], True), ("Impôt fédéral direct", v["impot_ifd"], mes["impot_ifd"], True), ("Impôt Genève sur le bénéfice", v["impot_ge"], mes["impot_ge"], True),
                  ("Impôt sur le capital", v["impot_capital"], mes["impot_capital"], True), ("Impôt estimé total", v["impot_total"], mes["impot_total"], True), ("Acomptes versés", v["acomptes"], mes["acomptes"], True),
                  ("Reste à payer (réserve d'impôt)", v["reste_a_payer"], mes["reste"], True), ("Marge de sécurité (3 mois de charges fixes)", v["marge"], mes["tres_marge"], True), ("Compte UBS au 31.12, scénario normal", v["solde_31_12"], mes["tres_31_12"], True)]
        print("| Chiffre | Vérité calculée à part | Application | Écart |\n|---|---:|---:|---:|")
        for nom, a, b, argent in lignes:
            ecart = (a is not None and b is not None) and a - b
            print("| %s | %s | %s | %s |" % (nom, chf(a) if argent else a, chf(b) if argent else b, "**0**" if ecart == 0 else "**%s**" % ecart)); code = code or (0 if ecart == 0 else 1)
        print("\nRapprochements posés : %d (dont automatiques sûrs : %d, confirmés un à un : %d) ; paiements à classer à la main : %d" % (mes["rapproches"], mes["auto"], mes["confirmes"], len(mes["a_traiter"])))
        print("Contrôles du grand livre : " + ", ".join("%s=%s" % x for x in mes["controles"])); print("Alertes trésorerie : " + (", ".join(mes["tres_alertes"]) or "aucune"))
        print("Point bas (scénario prudent) : %s le %s" % (chf(mes["tres_bas_prudent"]["solde"]), mes["tres_bas_prudent"]["date"]))
        srv = None
        try:
            if sortie:
                os.makedirs(sortie, exist_ok=True)
                srv = make_server("127.0.0.1", 0, m.APP, threaded=True); threading.Thread(target=srv.serve_forever, daemon=True).start()
                plan_abacus = os.path.join(work, "plan-abacus.csv"); open(plan_abacus, "wb").write(nv.plan_abacus()[0])
                base = dict(os.environ, BASE="http://127.0.0.1:%d" % srv.server_port, USER_NAME=m.SEC["user"], PASS="synthetic-test-password", OUT=sortie, PLAN=plan_abacus, NODE_PATH="/root/node_modules")
                for vue in ("mobile", "bureau"):      # captures AVANT les nouveautés qui écrivent (plan appliqué, scénario gardé puis supprimé) : l'aperçu du plan montre « rien n'est encore enregistré »
                    r = subprocess.run(["node", os.path.join(ROOT, "outils", "recette_fin_annee.js")], env=dict(base, VUE=vue), timeout=300); code = code or r.returncode
            # ---------------------------------------------------------------- les nouveautés depuis F8, jouées par les écrans (client HTTP)
            n = nv.parcours_nouveautes(work, c, m.DB, os.environ["FIN_ANNEE_DB_PATH"], v); ctl = n["export_controles"]; pdf = n["pdf"]; sim = n["simu"]
            def ligne(libelle, ok, detail=""):
                global code
                print("| %s | %s | %s |" % (libelle, "OK" if ok else "**ÉCHEC**", detail)); code = code or (0 if ok else 1)
            print("\n| Nouveauté depuis la recette F8 | Résultat | Détail |\n|---|---|---|")
            ligne("Aide « À quoi sert cet écran ? » sur les 8 écrans (+ l'aperçu du plan) (repliée, 3 phrases, une seule par écran)", all(a["nb"] == 1 and a["ecran"] == k and a["phrases"] == 3 and a["repliee"] for k, a in n["aides"].items()), ", ".join(n["aides"]))
            pa = n["plan_apercu"]; ligne("Plan de la fiduciaire (Abacus, Windows-1252, titres, groupes, numéros « 10 200 ») : aperçu sans rien écrire", pa["statut"] == 200 and pa["comptes_lus"] and pa["rien_enregistre"] and not pa["ecrit"] and pa["ecartees"] and pa["renumerotes"] and pa["windows1252"] and pa["aide"], "%d comptes lus, aide courte de l'aperçu présente" % pa["nb"])
            ligne("Plan de la fiduciaire : application (comptes lus, reliés au plan de départ, ajoutés)", n["plan_applique"] == (pa["nb"], pa["nb"], 0), str(n["plan_applique"]))
            ligne("Plan de la fiduciaire : un relevé de banque est refusé en clair, rien d'écrit", n["plan_refus"] == (True, True))
            ligne("Export Excel : téléchargement (200, .xlsx, nom du fichier)", n["export_statut"] == (200, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", True))
            ligne("Export Excel relu cellule par cellule (%d contrôles : feuilles, numéros de la fiduciaire, pièces, balance, impôt estimé…)" % len(ctl), all(x[1] for x in ctl), "%d échec(s)" % sum(1 for x in ctl if not x[1]))
            ligne("Export Excel : numéros de la fiduciaire repris (1020→10200, 1100→11000, 2800→28000, 5700→57000, 6000→60000) ; 3 comptes sans numéro signalés « à rattacher »",
                  n["export_numeros"] == {"1020": "10200", "1100": "11000", "2800": "28000", "5700": "57000", "6000": "60000"} and sorted(n["export_sans_numero"]) == ["6570", "6940", "6950"])
            ligne("Simulateur : une saisie privée dans l'adresse (GET) est ignorée, rien n'est calculé ni répété", sim["get_ignore_saisies"])
            L = sim["lpp_societe"]; ligne("Simulateur POST, rachat financé par la société : bénéfice, impôt, après impôt et économie privée recalculés à part", L["statut"] == 200 and L["benefice"] and L["impot"] and L["apres_impot"] and L["economie_privee"] and L["adresse_propre"], "économie d'impôt de la société : %s" % chf(L["economie_attendue"]))
            ligne("Simulateur POST, rachat « cas général » : société inchangée, économie privée 3 000,00", sim["lpp_general"])
            A = sim["achat"]; ligne("Simulateur POST, achat : amortissement d'un mois (40 % l'an), bénéfice et impôt après", A["statut"] == 200 and A["benefice"] and A["impot"] and A["amortissement"], "amortissement %s, bénéfice %s, impôt %s" % (chf(A["attendu"][0]), chf(A["attendu"][1]), chf(A["attendu"][2])))
            ligne("Simulateur POST, 3e pilier A : plafond du fichier et économie à 30 %", all(sim["pilier3a"].values()))
            S = sim["salaire_dividende"]; ligne("Simulateur POST, salaire ou dividende : net dans la poche (salaire / dividende) recalculé à part", S["statut"] == 200 and S["net_salaire"] and S["net_dividende"], "salaire %s, dividende %s" % (chf(S["attendu"][0]), chf(S["attendu"][1])))
            ligne("Simulateur POST, report de facture : bénéfice inchangé", sim.get("report", {}).get("benefice_inchange", False))
            sc = sim["scenario"]; ligne("Scénario gardé (saisies seulement, aucun résultat stocké), puis supprimé", sc["garde"] and sc["aucun_resultat_stocke"] and sc["nb"] == 1 and sc["apres_suppression"] == 0)
            ligne("Simulateur : aucun effet sur les chiffres réels (mouvements, rapprochements, classements, imports) ni sur la Vue d'ensemble", sim["reel_inchange"] and sim["ensemble_apres"])
            ligne("PDF « en une page » : 200, application/pdf, nom du fichier, une seule page", pdf["statut"] == 200 and pdf["type"] == "application/pdf" and pdf["entete"] and pdf["pages"] == 1, "%d octets" % pdf["octets"])
            ligne("PDF : bénéfice 24 581,40, impôt estimé 4 114,09, réserve 2 114,09 = vérité calculée à part", pdf["benefice"] and pdf["impot"] and pdf["reserve"])
            ligne("PDF : point bas de trésorerie, mot « Estimation… pas une taxation », trois actions", pdf["point_bas"] and pdf["estimation"] and pdf["actions"] == 3)
            # ---------------------------------------------------------------- le même parcours, avec dix exports CSV de l'e-banking (une forme différente par mois) au lieu du camt.053
            work2 = os.path.join(work, "csv"); os.makedirs(work2)
            with mock.patch.dict(os.environ, {"FIN_ANNEE_DB_PATH": os.path.join(work2, "fin-annee.db")}):
                c2 = m.APP.test_client(); assert c2.post("/login", data={"username": m.SEC["user"], "password": "synthetic-test-password"}).status_code == 302
                mc = rc.parcours(work2, c2, m.DB, os.environ["FIN_ANNEE_DB_PATH"], source="csv")
            comp = [("Mouvements lus", v["nb_mouvements"], mes["nb_mouvements"], mc["nb_mouvements"], False), ("Solde de clôture au 31.10", v["cloture_31_10"], mes["cloture"], mc["cloture"], True), ("Factures ouvertes (débiteurs)", v["debiteurs"], sum(mes["factures_ouvertes"].values()), sum(mc["factures_ouvertes"].values()), True),
                    ("Charges réelles", v["charges_reelles"], mes["charges_reelles"], mc["charges_reelles"], True), ("Bénéfice avant impôt au 31.12", v["avant_impot"], mes["avant_impot"], mc["avant_impot"], True), ("Impôt estimé total", v["impot_total"], mes["impot_total"], mc["impot_total"], True),
                    ("Reste à payer (réserve d'impôt)", v["reste_a_payer"], mes["reste"], mc["reste"], True), ("Marge de sécurité", v["marge"], mes["tres_marge"], mc["tres_marge"], True), ("Compte UBS au 31.12, scénario normal", v["solde_31_12"], mes["tres_31_12"], mc["tres_31_12"], True)]
            print("\n| Même année par dix exports CSV (un par forme) | Vérité à part | camt.053 | CSV | Écart CSV |\n|---|---:|---:|---:|---:|")
            for nom, a, b1, b2, argent in comp:
                print("| %s | %s | %s | %s | %s |" % (nom, chf(a) if argent else a, chf(b1) if argent else b1, chf(b2) if argent else b2, "**0**" if a == b2 else "**%s**" % (a - b2))); code = code or (0 if a == b2 else 1)
            print("\nCSV : %d exports (dix mois dans dix formes : fr/en/de, UTF-8, Windows-1252, « ; » ou « , », dates ISO ou JJ.MM.AAAA, milliers « ' » « ’ » « , », Débit/Crédit ou montant signé, ordre inversé) + un onzième qui recoupe mars et avril ; mouvements après chaque import : %s ; format inconnu refusé, rien d'écrit : %s ; rapprochements : %d (dont %d automatiques sûrs, %d confirmés)."
                  % (len(mc["csv_cumul"]), mc["csv_cumul"], "oui" if mc["csv_refus"] == (True, True) else "NON", mc["rapproches"], mc["auto"], mc["confirmes"]))
            code = code or (0 if mc["csv_cumul"][9] == mc["csv_cumul"][10] == v["nb_mouvements"] and mc["csv_refus"] == (True, True) and mc["factures_ouvertes"] == v["ouvertes"] else 1)
            if sortie:                         # le PDF et l'export fictifs sont gardés avec les captures (rendu image du PDF avec pdftoppm)
                r = c.get("/fin-annee/vue-ensemble/une-page.pdf?annee=2026"); chemin = os.path.join(sortie, "fin-annee-2026-en-une-page.pdf"); open(chemin, "wb").write(r.get_data())
                subprocess.run(["pdftoppm", "-r", "110", "-png", "-singlefile", chemin, os.path.join(sortie, "fin-annee-2026-en-une-page")], check=True)
                open(os.path.join(sortie, "fin-annee-2026-FICTIF-pour-la-fiduciaire.xlsx"), "wb").write(c.get("/fin-annee/grand-livre/export.xlsx?annee=2026").get_data())
        finally:
            if srv: srv.shutdown()
finally:
    shutil.rmtree(work, ignore_errors=True)
sys.exit(code)
