"""BILLING-IMPOT-TAUX — la projection d'impôt de « Fin d'année » compréhensible et utilisable (retour du propriétaire, 01/12/2026 : « il ne fait pas la projection de l'impôt »,
« c'est pas clair, et comment je suis censé le trouver ?? »).

1) Données : le barème officiel 2026 de Genève (calculette de l'administration fiscale cantonale) est dans le fichier de données AVEC sa source et le statut « a_verifier » (jamais
   « confirme ») ; communes = celles du relevé seulement ; un barème d'une autre année ou incomplet n'est jamais utilisé.
2) Calcul pur avec le barème : impôt de base, centimes cantonaux, complémentaires, communaux, péréquation, réduction de l'impôt sur le capital (LIPM art. 36A) — chiffres CALCULÉS À LA MAIN
   (commentaires), jamais avec la fonction testée.
3) Estimation d'après l'an dernier (comptes annuels ou grand livre 2025 INVENTÉS) : proposée, jamais appliquée d'office ; données manquantes ou incohérentes -> le motif, aucun chiffre.
4) Méthode choisie : estimation choisie > taux de l'avis > barème ; saisie par taux ou par deux montants ; plausibilité (avertir, jamais refuser) ; annuler.
5) Écran Impôt (message clair, trois façons, saisie, barème pas à pas) et vue d'ensemble (impôt fédéral visible, « impôt de Genève : à calculer — voir comment »).
Données ENTIÈREMENT INVENTÉES, bases jetables, aucun réseau.  Run:  python -m unittest tests.test_fin_annee_impot_taux"""
import datetime, html, io, json, os, re, shutil, socket, sqlite3, tempfile, unittest
from decimal import Decimal
from unittest import mock

os.environ.setdefault("APP_PASSWORD", "mot-de-passe-de-test-123"); os.environ.setdefault("SECRET_KEY", "k" * 40); os.environ.setdefault("COOKIE_SECURE", "0")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), "impot-taux-boot.db"))
import app.app as m
from app.fin_annee.anterieur import service as ant
from app.fin_annee.grandlivre import moteur as mo, service as gl
from app.fin_annee.impot import calcul, donnees, service as imp
from tests import fixtures_fin_annee as fx, fixtures_fin_annee_f3 as f3, fixtures_fin_annee_f4 as f4, fixtures_fin_annee_rc53 as f53, fixtures_fin_annee_rc54 as f54
from tests import test_fin_annee_grandlivre as t4
from tests.fixtures_fin_annee_impot_taux import chemin_sans_bareme

ANNEE = 2026


def chf(n): return int(round(n * 100))


def chiffres(t): return re.sub(r"[’'   ]", "", t).replace(",", ".")


def texte(h): return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h)))


def bareme(commune=None, annee=ANNEE):
    b, motif = donnees.bareme_ge(donnees.lire(), annee, commune); assert not motif, motif; return b


# ------------------------------------------------------------------------------------------------------------- comptes de l'an dernier INVENTÉS (PDF fabriqués en mémoire)
ACTIF_FIXE = 412100 + 120000 + 300000                         # créances, actifs de régularisation, mobilier (centimes) ; les liquidités équilibrent le bilan
PASSIF_FIXE = 95000 + 180000 + 10000000 + 200000 - 4108400    # dettes, passifs de régularisation, capital-actions, réserve, bénéfice reporté


def pdf_comptes(produits, charges, impots, ecart=0, resultat_libelle=None):
    """Comptes annuels 2025 inventés : `charges` = [(libellé, centimes)], `impots` = centimes (None : pas de ligne d'impôts). Bénéfice = produits − charges − impôts ; bilan équilibré."""
    net = produits - sum(v for _, v in charges) - (impots or 0)
    lib = resultat_libelle or ("Bénéfice de l'exercice" if net >= 0 else "Perte de l'exercice")
    bilan = [("actif", "Liquidités", PASSIF_FIXE + net - ACTIF_FIXE, 5100000), ("actif", "Créances résultant de prestations", 412100, 350000), ("actif", "Actifs de régularisation", 120000, 90000),
             ("actif", "Mobilier et installations", 300000, 360000), ("passif", "Dettes résultant d'achats et de prestations de services", 95000, 80000), ("passif", "Passifs de régularisation", 180000, 150000),
             ("passif", "Capital-actions", 10000000, 10000000), ("passif", "Réserve légale issue du bénéfice", 200000, 150000), ("passif", "Bénéfice reporté", -4108400, -5080000), ("passif", lib, net, 600000)]
    resultat = [("Produits des prestations de services", produits, 17200000)] + [(l, v, 100000) for l, v in charges] + ([("Impôts directs", impots, 100000)] if impots is not None else []) + [(lib, net, 600000)]
    with mock.patch.object(f54, "BILAN_2025", bilan), mock.patch.object(f54, "RESULTAT_2025", resultat):
        return f54.pdf_comptes_annuels(2025, ecart)


CHARGES = [("Charges de personnel", 9800000), ("Loyers", 3840000), ("Charges d'administration", 1800000), ("Amortissements", 60000)]      # 155 000 ; produits 185 000 -> 30 000 avant impôts


def ca_15_pour_cent(**kw):
    """Avant impôts 30 000 ; impôts 4 500 ; bénéfice 25 500 -> taux effectif = 4 500 ÷ 30 000 × 100 = 15 %."""
    return pdf_comptes(18500000, CHARGES, 450000, **kw)


GL_IMPOT = f54.GL_2025 + [("8900", "Impôts directs", 0, [("2025-12-31", "2300", "Impôts estimés 2025", 70000, 0)]),
                          ("2300", "Passifs de régularisation", 0, [("2025-12-31", "8900", "Impôts estimés 2025", 0, 70000)])]


def gl_avec_impot():
    """Grand livre 2025 inventé : produits 15 121 ; charges 6 500 + 3 200 + 89 + 89 + 800 = 10 678 ; impôts 700 -> bénéfice 3 743, avant impôts 4 443 ;
    taux = 700 ÷ 4 443 × 100 = 15,75512… -> 15,7551 %."""
    with mock.patch.object(f54, "GL_2025", GL_IMPOT):
        return f54.pdf_grand_livre(2025)


# ------------------------------------------------------------------------------------------------------------------------------------------ 1) données
class Donnees(unittest.TestCase):
    def setUp(self): self.d = donnees.lire()

    def test_bareme_present_source_citee_statut_a_verifier_jamais_confirme(self):
        ids = set(donnees.BAREME) | {"ge.capital.imputation", "ge.communes"}
        for k in ids:
            p = self.d["parametres"][k]
            self.assertEqual(p["statut"], "a_verifier", k); self.assertIn("calculette", p["source"].lower(), k); self.assertIn("caculette-pm-sa-icc-ifd-2026.xlsx", p["source"], k)
            self.assertIn("l'avis de taxation prévaut", p["source"], k); self.assertIn("fiduciaire", p["source"], k)
        self.assertNotIn("confirme", {p["statut"] for p in self.d["parametres"].values()}); self.assertIsNone(self.d["revu_le"])

    def test_valeurs_du_releve_et_rien_d_autre(self):
        v = lambda k: donnees.exiger(self.d, k)                                                                              # noqa: E731
        self.assertEqual([v(k) for k in donnees.BAREME], [Decimal(x) for x in ("2026", "3.33", "88.5", "28.5", "1.8", "77.5", "80", "20", "44.5")])
        self.assertIs(donnees.booleen(self.d, "ge.capital.imputation"), True)
        self.assertEqual({(c["nom"], c["centimes"]) for c in donnees.communes(self.d)},
                         {("Genève", "45.49"), ("Lancy", "47"), ("Carouge", "40"), ("Vernier", "50"), ("Onex", "50.5"), ("Cologny", "25")})          # les six communes du relevé, pas une de plus
        self.assertEqual([c.get("code") for c in donnees.communes(self.d) if c["nom"] == "Genève"], ["6621"])
        for k in ("ge.taux_benefice", "ge.taux_capital"): self.assertIsNone(self.d["parametres"][k]["valeur"])          # aucun taux « de l'avis » inventé

    def test_coefficients_du_fichier_officiel(self):
        b = bareme()
        self.assertEqual(calcul.coefficient(b["lignes_benefice"]), Decimal("2.62292"))          # 1 + 0,885 + 0,285 + 0,80 × 0,4549 + 0,20 × 0,445
        self.assertEqual(calcul.coefficient(b["lignes_capital"]), Decimal("2.22792"))           # 1 + 0,775 + 0,80 × 0,4549 + 0,20 × 0,445
        self.assertEqual(calcul.coefficient(bareme("Lancy")["lignes_benefice"]), Decimal("2.635"))      # 1 + 0,885 + 0,285 + 0,80 × 0,47 + 0,089

    def test_bareme_refuse_pour_une_autre_annee_une_commune_inconnue_ou_un_fichier_incomplet(self):
        self.assertEqual(donnees.bareme_ge(self.d, 2027)[1], "autre_annee"); self.assertEqual(donnees.bareme_ge(self.d, 2025)[1], "autre_annee")
        self.assertEqual(donnees.bareme_ge(self.d, 2026, "Commune inventée"), (None, "commune_inconnue"))
        self.assertEqual(donnees.bareme_ge(donnees.lire(chemin_sans_bareme()), 2026), (None, "incomplet"))

    def test_liste_de_communes_invalide_refusee(self):
        tmp = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, tmp, True)
        with open(donnees.DONNEES, encoding="utf-8") as f: doc = json.load(f)
        for mauvais in ([], [{"nom": "", "centimes": "1"}], [{"nom": "X", "centimes": "abc"}], [{"nom": "X", "centimes": "1"}, {"nom": "X", "centimes": "2"}], "pas une liste"):
            for p in doc["parametres"]:
                if p["id"] == "ge.communes": p["valeur"] = mauvais
            chemin = os.path.join(tmp, "d.json")
            with open(chemin, "w", encoding="utf-8") as f: json.dump(doc, f)
            with self.assertRaises(donnees.ErreurDonnees): donnees.lire(chemin)


# ------------------------------------------------------------------------------------------------------------------------------------------ 2) calcul pur, barème
class CalculBareme(unittest.TestCase):
    """Taux fédéral 8,5 % ; Genève : impôt de base 3,33 % du bénéfice net imposable × 2,62292 ; capital 1,8 ‰ × 2,22792 après réduction. Base = bénéfice APRÈS impôts :
    N = (bénéfice − impôt sur le capital) / (1 + 0,085 + 0,0333 × 2,62292) = … / 1,172343236."""
    def est(self, **kw):
        base = dict(taux_ifd="8.5", bareme=bareme()); base.update(kw); return calcul.estimer_bareme(**base)

    def test_benefice_100000_capital_20000_pas_d_impot_sur_le_capital_apres_reduction(self):
        r = self.est(avant_impot=chf(100000), capital_propre=chf(20000))
        # N = 100 000 / 1,172343236 = 85 299,251 ; fédéral 8,5 % = 7 250,44 ; impôt de base 3,33 % = 2 840,47 ; cantonaux 88,5 % = 2 513,81 ; complémentaires 28,5 % = 809,53 ;
        # communaux 45,49 % × 80 % = 1 033,70 ; péréquation 44,5 % × 20 % = 252,80 ; Genève bénéfice = 7 450,31 ; capital : 20 000 × 1,8 ‰ = 36 < 2 840,47 -> réduit à 0
        self.assertEqual(r["mode"], "bareme"); self.assertTrue(r["calculable"])
        self.assertEqual((r["benefice_imposable"], r["ifd"], r["impot_benefice_cantonal"], r["impot_capital"], r["impot_total"]), (8529925, 725044, 745031, 0, 725044 + 745031))
        db, dc = r["detail"]["benefice"], r["detail"]["capital"]
        self.assertEqual((db["impot_base"], [l["montant"] for l in db["lignes"]]), (284047, [251381, 80953, 103370, 25280]))
        self.assertEqual((dc["impot_base_brut"], dc["reduction"], dc["impot_base"], dc["total"]), (3600, 3600, 0, 0))
        self.assertEqual(r["taux_effectif_benefice"], Decimal("8.7343236")); self.assertEqual(r["taux_effectif_capital"], Decimal("4.010256"))

    def test_petit_benefice_gros_capital_impot_sur_le_capital_reduit_et_deduit_exactement(self):
        r = self.est(avant_impot=chf(20000), capital_propre=chf(2000000))
        # c0 = 2 000 000 × 1,8 ‰ = 3 600 ; cas « capital » : N = (20 000 − 2,22792 × 3 600) / (1,172343236 − 2,22792 × 0,0333) = 10 908,755 ;
        # fédéral 927,24 ; impôt de base bénéfice 363,26 -> Genève bénéfice 952,81 ; capital : 3 600 − 363,26 = 3 236,74 -> 3 236,74 + 2 508,47 + 1 177,91 + 288,07 = 7 211,19 ;
        # contrôle : N × 1,172343236 + 7 211,19 = 20 000 (l'impôt sur le capital est déduit du bénéfice)
        self.assertEqual((r["benefice_imposable"], r["ifd"], r["impot_benefice_cantonal"], r["impot_capital"], r["impot_total"]), (1090876, 92724, 95281, 721119, 909124))
        dc = r["detail"]["capital"]; self.assertEqual((dc["impot_base_brut"], dc["reduction"], dc["impot_base"], [l["montant"] for l in dc["lignes"]]), (360000, 36326, 323674, [250847, 117791, 28807]))
        self.assertEqual(r["deduction_capital"], 721119)

    def test_perte_impot_sur_le_benefice_nul_impot_sur_le_capital_entier(self):
        r = self.est(avant_impot=-chf(5000), capital_propre=chf(100000))
        # 100 000 × 1,8 ‰ = 180 ; réduction 0 (pas d'impôt sur le bénéfice) ; 180 + 139,50 + 65,51 + 16,02 = 401,03
        self.assertEqual((r["benefice_imposable"], r["ifd"], r["impot_benefice_cantonal"], r["impot_capital"]), (0, 0, 0, 40103)); self.assertGreater(r["perte_fiscale"], 0)

    def test_autre_commune_lancy(self):
        r = calcul.estimer_bareme(avant_impot=chf(100000), capital_propre=chf(20000), taux_ifd="8.5", bareme=bareme("Lancy"))
        # coefficient 2,635 : N = 100 000 / (1,085 + 0,0333 × 2,635) = 85 269,99 ; communaux 47 % × 80 % = 1 067,65 ; Genève bénéfice = 7 482,05
        self.assertEqual((r["benefice_imposable"], r["impot_benefice_cantonal"]), (8526999, 748205))
        self.assertEqual([l["montant"] for l in r["detail"]["benefice"]["lignes"] if l["cle"] == "communaux"], [106765])

    def test_capital_inconnu_pas_de_total_mais_federal_indicatif(self):
        r = self.est(avant_impot=chf(25199.34), capital_propre=None)
        self.assertFalse(r["calculable"]); self.assertEqual(r["manquants"], ["capital_propre"]); self.assertNotIn("impot_total", r)
        self.assertEqual(r["ifd_seul"], 197414)          # 25 199,34 × 8,5 / 108,5 = 1 974,14

    def test_taux_effectif_an_dernier_et_estimation_globale(self):
        self.assertEqual(calcul.taux_effectif_an_dernier(chf(4500), chf(30000)), Decimal("15.0000"))
        self.assertEqual(calcul.taux_effectif_an_dernier(chf(700), chf(4443)), Decimal("15.7551"))
        for i, b in ((chf(1), 0), (chf(1), -chf(5)), (-chf(1), chf(100)), (1.5, 100)): self.assertIsNone(calcul.taux_effectif_an_dernier(i, b))
        r = calcul.estimer_global(avant_impot=chf(25199.34), taux_global=Decimal("15"), taux_ifd="8.5")
        self.assertEqual((r["mode"], r["calculable"], r["impot_total"], r["ifd"]), ("estimation", True, 377990, None))          # 25 199,34 × 15 % = 3 779,90
        self.assertEqual(calcul.estimer_global(avant_impot=-chf(10), taux_global="15", taux_ifd="8.5")["impot_total"], 0)
        self.assertEqual(calcul.estimer_global(avant_impot=chf(1000), corrections=[("x", chf(200))], perte_reportee=chf(400), taux_global="10", taux_ifd="8.5")["impot_total"], chf(80))


# ------------------------------------------------------------------------------------------------------------------------------------------ 3) et 4) service
class Service(t4.Base):
    """Scénario F4 (bénéfice avant impôt 25 199,34 ; capital propre 50 000 d'après les soldes d'ouverture)."""
    def setUp(self):
        super().setUp(); self.prepare(); gl.regler_cout_horaire(self.fin, chf(90))
        gl.ajouter_echeance(self.fin, "Assurance RC fictive", "6300", "debit", chf(150), "2026-11-15", "mensuelle")

    def i(self, annee=ANNEE): return gl.construire(self.fin, self.db, annee, f4.AUJOURDHUI)["impot"]

    def test_sans_taux_2026_le_bareme_officiel_calcule_l_impot_et_le_bilan_reste_equilibre(self):
        g = gl.construire(self.fin, self.db, ANNEE, f4.AUJOURDHUI); i = g["impot"]; c = i["calcul"]
        # N = 25 199,34 / 1,172343236 = 21 494,85 ; fédéral 1 827,06 ; Genève 1 877,43 ; capital : 50 000 × 1,8 ‰ = 90 < 715,78 -> 0 ; total 3 704,49
        self.assertEqual((i["methode"], i["commune"], i["calculable"]), ("bareme", "Genève", True))
        self.assertEqual((c["benefice_imposable"], c["ifd"], c["impot_benefice_cantonal"], c["impot_capital"], c["impot_total"]), (2149485, 182706, 187743, 0, 370449))
        self.assertTrue(g["etats"]["bilan"]["equilibre"]); self.assertTrue(i["reinjecte"]); d, cr = mo.equilibre(g["ecritures"]); self.assertEqual(d, cr)

    def test_les_taux_de_l_avis_prevalent_sur_le_bareme_puis_effacer_revient_au_bareme(self):
        imp.enregistrer(self.fin, ANNEE, "ge_taux_benefice", "11.5"); imp.enregistrer(self.fin, ANNEE, "ge_taux_capital", "0.5")
        i = self.i(); self.assertEqual(i["methode"], "avis"); self.assertEqual(i["calcul"]["impot_total"], chf(4220.72))          # chiffre à la main du lot F5
        self.assertEqual(imp.effacer_taux(self.fin, ANNEE), 2); self.assertEqual(self.i()["methode"], "bareme")

    def test_un_seul_taux_saisi_l_autre_reste_a_saisir_pas_de_melange_avec_le_bareme(self):
        imp.enregistrer(self.fin, ANNEE, "ge_taux_benefice", "11.5"); i = self.i()
        self.assertEqual(i["methode"], "avis"); self.assertFalse(i["calculable"]); self.assertEqual(i["calcul"]["manquants"], ["taux_capital"])

    def test_autre_annee_pas_de_bareme_a_calculer_et_federal_indicatif(self):
        i = self.i(2027); self.assertEqual((i["methode"], i["motif_bareme"], i["calculable"]), ("avis", "autre_annee", False))
        self.assertEqual(i["calcul"]["manquants"], ["taux_benefice", "taux_capital"]); self.assertIn("ifd_seul", i["calcul"])

    def test_capital_propre_inconnu_le_bareme_ne_donne_pas_de_total(self):
        self.sql_exec("DELETE FROM fin_ouverture")
        i = self.i(); self.assertEqual(i["methode"], "bareme"); self.assertFalse(i["calculable"]); self.assertEqual(i["calcul"]["manquants"], ["capital_propre"]); self.assertEqual(i["a_ecrire"], 0)

    def sql_exec(self, q):
        c = sqlite3.connect(self.fin)
        try: c.execute(q); c.commit()
        finally: c.close()

    def test_commune_choisie_dans_la_liste_seulement(self):
        self.assertEqual(imp.choisir_commune(self.fin, "Lancy"), "ok"); i = self.i(); self.assertEqual(i["commune"], "Lancy")
        self.assertEqual(imp.choisir_commune(self.fin, "Commune inventée"), "commune_inconnue"); self.assertEqual(self.i()["commune"], "Lancy")
        self.sql_exec("UPDATE fin_reglage SET valeur='Retirée du fichier' WHERE cle='impot_ge_commune'"); self.assertEqual(self.i()["commune"], "Genève")          # jamais un barème inventé

    def test_estimation_d_apres_l_an_dernier_proposee_jamais_appliquee_puis_utilisee_puis_annulee(self):
        self.assertTrue(ant.deposer(self.fin, ca_15_pour_cent())["ok"])
        p = imp.an_dernier(self.fin, ANNEE)
        self.assertTrue(p["ok"]); self.assertEqual((p["taux"], p["impot"], p["benefice_avant"], p["benefice_net"], p["genre"], p["annee_doc"]), (Decimal("15.0000"), chf(4500), chf(30000), chf(25500), "comptes_annuels", 2025))
        self.assertEqual(self.i()["methode"], "bareme")                                                                                  # proposée seulement
        self.assertEqual(imp.utiliser_estimation(self.fin, ANNEE), "ok"); i = self.i()
        self.assertEqual((i["methode"], i["calcul"]["impot_total"]), ("estimation", 377990))                                            # 25 199,34 × 15 % = 3 779,90
        self.assertEqual(imp.projeter(i["calcul"], p["taux"])["impot"], 377990)
        self.assertEqual(self.i(2027)["methode"], "avis")                                                                                # pour cet exercice seulement
        imp.enregistrer(self.fin, ANNEE, "ge_taux_benefice", "11.5")
        self.assertEqual(self.i()["methode"], "estimation")                                                                              # le service garde le choix ; l'écran l'annule en enregistrant des taux
        self.assertTrue(imp.annuler_estimation(self.fin)); self.assertFalse(imp.annuler_estimation(self.fin)); self.assertEqual(self.i()["methode"], "avis")

    def test_estimation_depuis_le_grand_livre_et_desaccord_des_deux_documents(self):
        self.assertTrue(ant.deposer(self.fin, gl_avec_impot())["ok"])
        p = imp.an_dernier(self.fin, ANNEE); self.assertTrue(p["ok"], p); self.assertEqual((p["genre"], p["taux"], p["impot"], p["benefice_avant"]), ("grand_livre", Decimal("15.7551"), chf(700), chf(4443)))
        self.assertTrue(ant.deposer(self.fin, ca_15_pour_cent())["ok"])
        p = imp.an_dernier(self.fin, ANNEE); self.assertEqual((p["genre"], p["taux"]), ("comptes_annuels", Decimal("15.0000"))); self.assertEqual(p["autre"]["taux"], Decimal("15.7551"))

    def test_donnees_manquantes_ou_incoherentes_aucun_chiffre(self):
        cas = (("aucun_document", None), ("sans_impot", f54.pdf_comptes_annuels()),
               ("controle", ca_15_pour_cent(ecart=chf(10))),
               ("pas_de_benefice", pdf_comptes(10000000, CHARGES, 50000)),                                   # 100 000 − 155 000 − 500 : perte
               ("trop_eleve", pdf_comptes(18500000, CHARGES, 1500000)),                                     # 15 000 ÷ 30 000 = 50 %
               ("impot_negatif", pdf_comptes(18500000, CHARGES, -100000)))
        for motif, pdf in cas:
            with self.subTest(motif=motif):
                self.sql_exec("DELETE FROM fin_anterieur_document")
                if pdf: self.assertTrue(ant.deposer(self.fin, pdf)["ok"], motif)
                p = imp.an_dernier(self.fin, ANNEE)
                self.assertFalse(p["ok"]); self.assertEqual(p["motif"], motif); self.assertIsNone(p["taux"]); self.assertTrue(p["texte"])
                self.assertEqual(imp.utiliser_estimation(self.fin, ANNEE), motif); self.assertEqual(self.i()["methode"], "bareme")

    def test_saisie_par_montants_et_plausibilite_sans_refus(self):
        self.assertEqual(imp.taux_depuis_montants("3480", "40000"), "8.7"); self.assertEqual(imp.taux_depuis_montants("480", "120'000", 1000), "4")
        self.assertIsNone(imp.taux_depuis_montants("3480", "")); self.assertIsNone(imp.taux_depuis_montants("abc", "100")); self.assertIsNone(imp.taux_depuis_montants("100", "50"))
        self.assertEqual(imp.plausibilite("ge_taux_benefice", "8.7"), ""); self.assertEqual(imp.plausibilite("ge_taux_capital", "0"), "")
        self.assertIn("plage habituelle", imp.plausibilite("ge_taux_benefice", "25")); self.assertIn("pour cent", imp.plausibilite("ge_taux_benefice", "0.087"))
        self.assertIn("pour mille", imp.plausibilite("ge_taux_capital", "40"))
        imp.enregistrer(self.fin, ANNEE, "ge_taux_benefice", "25"); imp.enregistrer(self.fin, ANNEE, "ge_taux_capital", "0")
        i = self.i(); self.assertTrue(i["calculable"]); self.assertEqual(len(i["avertissements"]), 1)

    def test_journal_codes_et_compteurs_seulement(self):
        self.assertTrue(ant.deposer(self.fin, ca_15_pour_cent())["ok"]); imp.choisir_commune(self.fin, "Onex"); imp.utiliser_estimation(self.fin, ANNEE); imp.annuler_estimation(self.fin)
        rows = [tuple(r) for r in sqlite3.connect(self.fin).execute("SELECT action, compteur, empreinte FROM fin_journal WHERE action LIKE 'impot_%'")]
        self.assertEqual({r[0] for r in rows}, {"impot_commune_choisie", "impot_estimation_utilisee", "impot_estimation_annulee"})
        for r in rows: self.assertEqual((r[1], r[2]), (1, None))                                                    # aucun taux, aucun montant au journal
        imp.utiliser_estimation(self.fin, ANNEE)
        self.assertEqual(sqlite3.connect(self.fin).execute("SELECT valeur FROM fin_reglage WHERE cle='impot_estimation'").fetchall(), [("2026|15.0000|comptes_annuels|2025",)])



# ------------------------------------------------------------------------------------------------------------------------------------------ 5) écrans
class Ecran(t4.Base):
    def setUp(self):
        super().setUp()
        self._sock = socket.socket.connect
        def refuse(*a, **k): raise AssertionError("accès réseau interdit")
        socket.socket.connect = refuse
        self.c = m.APP.test_client(); self.assertEqual(self.c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code, 302)
        self.patch = mock.patch("app.billing_rules.local_today", return_value=datetime.date(2026, 11, 18)); self.patch.start()
        self.prepare(); gl.regler_cout_horaire(self.fin, chf(90))
        gl.ajouter_echeance(self.fin, "Assurance RC fictive", "6300", "debit", chf(150), "2026-11-15", "mensuelle")          # même scénario que la classe Service (avant impôt 25 199,34)
        os.environ["FIN_ANNEE_DB_PATH"] = self.fin

    def tearDown(self):
        self.patch.stop(); socket.socket.connect = self._sock; os.environ.pop("FIN_ANNEE_DB_PATH", None); super().tearDown()

    def get(self, u): r = self.c.get(u); self.assertEqual(r.status_code, 200, u); return r.get_data(as_text=True)
    def post(self, u, annee="2026", **d): return html.unescape(self.c.post(u, data=dict(d, annee=annee), follow_redirects=True).get_data(as_text=True))
    def bloc(self, h, ident): return texte(re.search(r'<div class="impot-box[^"]*" id="%s">.*?</div>\n' % ident, h, re.S).group(0))

    def test_message_clair_trois_facons_sans_sigle_non_explique(self):
        h = self.get("/fin-annee/impot?annee=2026"); t = self.bloc(h, "comment")
        for attendu in ("Où trouver les taux de Genève ? Trois façons", "avis de taxation", "bordereau", "administration fiscale cantonale de Genève", "fiduciaire", "bénéfice imposable",
                        "montant de l'impôt", "capital imposable", "Les comptes de l'an dernier", "Bilan de l'an dernier", "n'invente jamais un taux", "pour cent", "pour mille"):
            self.assertIn(attendu, t, attendu)
        self.assertEqual(len(re.findall(r"<li>", re.search(r'<ol class="impot-voies".*?</ol>', h, re.S).group(0))), 3)
        for sigle in (r"\bICC\b", r"\bIFD\b", r"\bAFC\b", r"\bLIPM\b", r"\bLIFD\b"): self.assertIsNone(re.search(sigle, t), sigle)
        self.assertIn('href="/fin-annee/exercices-precedents"', h); self.assertIn('id="phraseFiduciaire"', h)

    def test_bareme_par_defaut_mention_et_detail_pas_a_pas(self):
        h = self.get("/fin-annee/impot?annee=2026"); t = texte(h)
        self.assertIn("Calculette officielle 2026, commune de Genève ; à relire par la fiduciaire ; l'avis de taxation prévaut.", t)
        tab = texte(re.search(r'<table[^>]*id="tableBareme".*?</table>', h, re.S).group(0))
        for attendu in ("impôt de base", "3,33 %", "Centimes additionnels cantonaux : 88,5 %", "complémentaires : 28,5 %", "commune (Genève) : 45,49 % × 80 %", "péréquation intercommunale : 44,5 % × 20 %",
                        "réduction", "art. 36A", "1,8 ‰", "77,5 %"):
            self.assertIn(attendu, tab, attendu)
        self.assertIn("3704.49", chiffres(texte(re.search(r'id="impotTotal">.*?<', h).group(0))))
        self.assertIn("8,7343 %", t); self.assertIn("Pas repris du fichier officiel", t); self.assertIn("Commune du siège à confirmer", t)
        self.assertEqual(len(re.findall(r"<option value=", re.search(r'<select id="choixCommune".*?</select>', h, re.S).group(0))), 6)

    def test_choisir_une_commune_depuis_l_ecran(self):
        self.assertIn("Commune enregistrée : Carouge", self.post("/fin-annee/impot/commune", commune="Carouge"))
        self.assertIn("commune de Carouge", texte(self.get("/fin-annee/impot?annee=2026")))
        self.assertIn("Commune refusée", self.post("/fin-annee/impot/commune", commune="<b>X</b>"))

    def test_saisie_par_montants_de_l_avis_plausibilite_et_annuler(self):
        t = self.post("/fin-annee/impot/taux", avis_impot_benefice="3480", avis_benefice_imposable="40000", avis_impot_capital="480", avis_capital_imposable="120000", base="apres_impot")
        self.assertIn("Taux enregistrés : bénéfice 8,7 % ; capital 4 ‰", t)
        self.assertEqual((imp.parametres(self.fin, ANNEE)["ge_taux_benefice"]["valeur"], imp.parametres(self.fin, ANNEE)["ge_taux_capital"]["valeur"]), ("8.7", "4"))
        h = self.get("/fin-annee/impot?annee=2026"); self.assertIn("calculé avec les taux de votre avis de taxation", texte(h)); self.assertIn('id="btnEffacerTaux"', h)
        t = self.post("/fin-annee/impot/taux", taux_benefice="30", base="apres_impot"); self.assertIn("sort de la plage habituelle", t); self.assertIn("plage habituelle", texte(self.get("/fin-annee/impot?annee=2026")))
        self.assertEqual(imp.parametres(self.fin, ANNEE)["ge_taux_benefice"]["valeur"], "30")                                           # gardé, jamais refusé
        self.assertIn("Réglage refusé", self.post("/fin-annee/impot/taux", avis_impot_benefice="3480"))                                 # un seul des deux montants
        self.assertIn("Taux de l'avis effacés", self.post("/fin-annee/impot/taux/effacer")); self.assertNotIn("ge_taux_benefice", imp.parametres(self.fin, ANNEE))
        self.assertIn("Calculette officielle 2026", texte(self.get("/fin-annee/impot?annee=2026")))

    def test_estimation_d_apres_l_an_dernier_a_l_ecran(self):
        h = texte(self.get("/fin-annee/impot?annee=2026")); self.assertIn("Pas d'estimation possible", h); self.assertIn("Aucun document de l'an dernier", h)
        self.assertTrue(ant.deposer(self.fin, ca_15_pour_cent())["ok"])
        h = self.get("/fin-annee/impot?annee=2026"); b = self.bloc(h, "estimationAnDernier")
        self.assertIn("Estimation d'après l'an dernier, à confirmer par la fiduciaire", b)
        self.assertIn("impôts 2025 ÷ bénéfice avant impôts 2025 × 100", b); self.assertIn("15 %", b); self.assertIn("4500.00", chiffres(b)); self.assertIn("30000.00", chiffres(b))
        self.assertIn("(estimation)", b); self.assertIn('id="btnUtiliserEstimation"', h); self.assertIn("Rien n'est appliqué tant que vous ne cliquez pas", b)
        self.assertIn("Estimation d'après l'an dernier utilisée", self.post("/fin-annee/impot/estimation/utiliser"))
        h = self.get("/fin-annee/impot?annee=2026"); self.assertIn("L'impôt est calculé avec l'estimation d'après l'an dernier", texte(h)); self.assertIn("3779.90", chiffres(texte(h)))
        self.assertIn("n'est plus utilisée", self.post("/fin-annee/impot/estimation/annuler")); self.assertIn("Aucune estimation n'était utilisée", self.post("/fin-annee/impot/estimation/annuler"))
        self.post("/fin-annee/impot/estimation/utiliser"); self.post("/fin-annee/impot/taux", taux_benefice="9", taux_capital="0", base="apres_impot")
        self.assertIsNone(imp.estimation_choisie(self.fin, ANNEE))                                                                      # des taux saisis remplacent l'estimation choisie

    def test_estimation_incoherente_dit_pourquoi_sans_bouton(self):
        self.assertTrue(ant.deposer(self.fin, pdf_comptes(18500000, CHARGES, 1500000))["ok"])
        h = self.get("/fin-annee/impot?annee=2026"); b = self.bloc(h, "estimationAnDernier")
        self.assertIn("dépasse 40 %", b); self.assertNotIn('id="btnUtiliserEstimation"', h)
        self.assertIn("Estimation impossible", self.post("/fin-annee/impot/estimation/utiliser")); self.assertIsNone(imp.estimation_choisie(self.fin, ANNEE))

    def test_exercice_sans_bareme_a_calculer_voir_comment_et_federal_visible(self):
        h = self.get("/fin-annee/impot?annee=2027"); t = texte(h)
        self.assertIn("L'impôt de Genève n'est pas encore calculé", t); self.assertIn("n'invente jamais un taux", t); self.assertIn("il ne sert pas pour l'exercice 2027", t)
        self.assertIn("à calculer — voir comment", t); self.assertIn('id="ifdSeul"', h)
        e = self.get("/fin-annee/vue-ensemble?annee=2027")
        self.assertIn('href="/fin-annee/impot?annee=2027#comment" id="ensGeneveVoirComment">à calculer — voir comment</a>', e)
        tab = texte(re.search(r'<table[^>]*id="ensImpotDetail".*?</table>', e, re.S).group(0)); self.assertIn("Impôt fédéral direct", tab); self.assertIn("indicatif", tab); self.assertRegex(chiffres(tab), r"\d+\.\d{2}")

    def test_vue_d_ensemble_2026_montre_les_trois_impots_du_bareme(self):
        e = self.get("/fin-annee/vue-ensemble?annee=2026"); tab = texte(re.search(r'<table[^>]*id="ensImpotDetail".*?</table>', e, re.S).group(0))
        for attendu in ("Impôt fédéral direct", "1827.06", "Genève sur le bénéfice", "1877.43", "Genève sur le capital", "barème officiel 2026, commune de Genève"): self.assertIn(attendu, chiffres(tab) if attendu[0].isdigit() else tab, attendu)
        self.assertIn("3704.49", chiffres(texte(re.search(r'id="ensImpot">.*?<', e).group(0))))

    def test_routes_post_garde_et_methodes(self):
        anon = m.APP.test_client()
        for u in ("/fin-annee/impot/taux/effacer", "/fin-annee/impot/commune", "/fin-annee/impot/estimation/utiliser", "/fin-annee/impot/estimation/annuler"):
            self.assertEqual(anon.post(u).status_code, 302, u); self.assertEqual(self.c.get(u).status_code, 405, u)
            r = self.c.post(u, data={"annee": "2026"}); self.assertEqual(r.status_code, 302, u); self.assertNotIn("#", r.headers["Location"], u)


if __name__ == "__main__":
    unittest.main()
