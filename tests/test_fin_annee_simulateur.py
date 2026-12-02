"""BFA-F7 : simulateur « Et si ? » — chaque fiche sur cas FICTIFS calculés à la main, aucun effet sur les données réelles, drapeau éteint = 404, aucun réseau, aucune constante fiscale dans le code.
Données SYNTHÉTIQUES, bases jetables. Les valeurs attendues sont écrites à la main (commentaires), jamais calculées avec la fonction testée.  Run:  python -m unittest tests.test_fin_annee_simulateur

Scénario réel fictif (celui de F5/F6, date du jour 2026-11-18) : bénéfice avant impôt 25 199,34 ; taux de test : Genève 11,5 % (après impôt), capital 0,5 ‰ ; impôt de départ 4 220,72 ;
compte UBS fin février : normal 63 607,34, prudent 59 322,34, point bas prudent 38 559,00 (le 15.11).
  Bénéfice X, impôt = (X − 25,00) / 6 + 25,00 (IFD 8,5 % + Genève 11,5 % de N = (X − 25,00) / 1,2), arrondi au centime sur chaque impôt.
  Rachat LPP payé par la société, 20 000 : X' = 5 199,34 ; N = 4 311,95 ; IFD 366,52 ; Genève 495,87 ; total 887,39 (écart −3 333,33) ; compte normal 43 607,34 ; prudent 39 322,34 ; point bas prudent 18 559,00 (le 18.11).
  Achat 3 000 mis en service le 01.12, informatique (40 % du fichier) : 1 mois -> amortissement 3 000 × 40 % × 1/12 = 100,00 ; X' = 25 099,34 ; IFD 1 776,10 ; Genève 2 402,96 ; total 4 204,06 (écart −16,66) ; compte normal 60 607,34.
  Salaire 10 000 (cotisations patronales 15 %, salariales 6 %, taux marginal 30 %, quote-part du dividende 70 %) : X' = 15 199,34 ; IFD 1 074,85 ; Genève 1 454,21 ; total 2 554,06 ; impôt économisé 1 666,66 ;
    brut 8 695,65 ; cotisations salariales 521,74 ; imposable 8 173,91 ; impôt privé 2 452,17 ; net 5 721,74. Dividende : 10 000 − 1 666,66 = 8 333,34 ; impôt privé 8 333,34 × 70 % × 30 % = 1 750,00 ; net 6 583,34 ; impôt anticipé 2 916,67 ; écart 861,60."""
import datetime, hashlib, html, os, re, shutil, socket, sqlite3, tempfile, unittest
from unittest import mock

os.environ.setdefault("APP_PASSWORD", "mot-de-passe-de-test-123"); os.environ.setdefault("SECRET_KEY", "k" * 40); os.environ.setdefault("COOKIE_SECURE", "0")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), "bfa-f7-boot.db"))
import app.app as m
from app.fin_annee import journal, schema
from app.fin_annee.comptabilite import service as cs
from app.fin_annee.grandlivre import service as gl
from app.fin_annee.impot import donnees as dfisc, service as imp
from app.fin_annee.simulateur import fiches as fi, service as sv
from app.fin_annee.tresorerie import service as ts
from tests import fixtures_fin_annee as fx, fixtures_fin_annee_f3 as f3, fixtures_fin_annee_f4 as f4
from tests import test_fin_annee_grandlivre as t4
from tests.fixtures_fin_annee_impot_taux import SansBareme

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ANNEE = 2026
AUJ = "2026-11-18"


def chf(n): return int(round(n * 100))
def chiffres(t): return re.sub("[\u2019'\u202f\u00a0 ]", "", t).replace(",", ".").replace("\u2212", "-")
def lire(chemin):
    with open(chemin, encoding="utf-8") as f: return f.read()


# ------------------------------------------------------------------------------------------------------------------------------------------ contexte fictif pour le calcul pur
DONNEES = sv.lire_donnees()


def faux(impot_base=chf(4000), avant=chf(30000), tres=True, depart="2026-10-31", fin="2027-02-28", enc=()):
    """Impôt fictif linéaire : un franc de bénéfice en moins = 1/6 de franc d'impôt en moins ; compte fictif : le solde final bouge du total des mouvements ajoutés."""
    def apres(flux, delta=0):
        total = sum(f["montant"] for f in flux)
        return dict(normal_fin=chf(60000) + total, prudent_fin=chf(55000) + total, bas_normal=dict(date=depart, solde=chf(38000)), bas_prudent=dict(date="2026-11-15", solde=chf(35000) + min(0, total)))
    return dict(annee=ANNEE, aujourd_hui=AUJ, depart=depart if tres else None, fin=fin, date_defaut=AUJ, avant_impot=avant, impot_base=impot_base,
                impot_apres=(lambda d: impot_base + round(d / 6)) if impot_base is not None else (lambda d: None), tres=apres([]) if tres else None, tres_apres=apres if tres else None,
                encaissements=list(enc), val=lambda k: dfisc.decimal(DONNEES, k), amortissements=[(k, v["libelle"], v.get("valeur")) for k, v in DONNEES["parametres"].items() if k.startswith("amortissement.")])


def ligne(res, i=0, texte=None):
    for l in res["variantes"][i]["lignes"]:
        if texte in l["libelle"]: return l
    raise AssertionError(texte)
def prive(res, i, texte):
    for l in res["variantes"][i]["prive"]:
        if texte in l["libelle"]: return l["valeur"]
    raise AssertionError(texte)


class FichesPures(unittest.TestCase):
    # ---- 1. rachat LPP
    def test_lpp_cas_general_deduction_personnelle_aucun_effet_societe(self):
        r = fi.lpp(dict(montant=chf(20000), taux_marginal="30", lacune=chf(50000)), faux())
        self.assertEqual(len(r["variantes"]), 1)
        for l in r["variantes"][0]["lignes"]: self.assertEqual(l["avant"], l["apres"], l["libelle"])             # la société n'est pas touchée
        self.assertEqual(prive(r, 0, "Économie d'impôt"), chf(6000)); self.assertEqual(prive(r, 0, "Montant déductible"), chf(20000))
        self.assertEqual(r["manquants"], [])
        self.assertTrue(any("3 ans" in a for a in r["avertissements"])); self.assertTrue(any("PERSONNELLE" in a for a in r["avertissements"]))

    def test_lpp_cas_particulier_employeur_a_part_jamais_additionne(self):
        r = fi.lpp(dict(montant=chf(12000), taux_marginal="30", lacune=chf(50000), employeur="oui"), faux())
        self.assertEqual(len(r["variantes"]), 2); g, e = r["variantes"]
        self.assertEqual(ligne(r, 0, "Bénéfice de l'exercice")["avant"], ligne(r, 0, "Bénéfice de l'exercice")["apres"])
        b = ligne(r, 1, "Bénéfice de l'exercice"); self.assertEqual((b["avant"], b["apres"]), (chf(30000), chf(18000)))
        i = ligne(r, 1, "Impôt estimé"); self.assertEqual((i["avant"], i["apres"]), (chf(4000), chf(4000) - chf(2000)))            # 12 000 / 6 = 2 000
        c = ligne(r, 1, "Compte UBS"); self.assertEqual(c["apres"] - c["avant"], -chf(12000))
        self.assertEqual(e["prive"], [])                                                                           # aucune déduction personnelle en plus
        self.assertTrue(any("égalité de traitement" in a for a in r["avertissements"]))

    def test_lpp_au_dela_de_la_lacune_et_donnees_manquantes(self):
        r = fi.lpp(dict(montant=chf(20000), lacune=chf(8000)), faux())
        self.assertEqual(prive(r, 0, "Montant déductible"), chf(8000)); self.assertIsNone(prive(r, 0, "Économie d'impôt"))          # taux marginal absent : « à calculer », pas zéro
        self.assertEqual(r["manquants"], ["Votre taux marginal d'impôt privé (%)"]); self.assertTrue(any("dépasse la lacune" in a for a in r["avertissements"]))
        r = fi.lpp(dict(montant=chf(5000), taux_marginal="25"), faux()); self.assertEqual(r["manquants"], ["Lacune de prévoyance attestée par la caisse (CHF)"]); self.assertEqual(prive(r, 0, "Économie d'impôt"), chf(1250))

    def test_lpp_sans_montant_aucun_resultat(self):
        r = fi.lpp(dict(), faux()); self.assertFalse(r["calculable"]); self.assertEqual(r["variantes"], []); self.assertIn("Montant du rachat (CHF)", r["manquants"])

    # ---- 2. 3e pilier A
    def test_pilier3a_petit_plafond_du_fichier(self):
        r = fi.pilier3a(dict(montant=chf(6000), affilie="oui", taux_marginal="30"), faux())
        self.assertEqual((prive(r, 0, "Plafond retenu"), prive(r, 0, "Montant déductible"), prive(r, 0, "Économie")), (chf(7258), chf(6000), chf(1800)))
        for l in r["variantes"][0]["lignes"]: self.assertEqual(l["avant"], l["apres"])
        self.assertTrue(any("fichier de données" in a and "à vérifier" in a for a in r["avertissements"]))
        r = fi.pilier3a(dict(montant=chf(8000), affilie="oui", taux_marginal="30"), faux()); self.assertEqual((prive(r, 0, "Montant déductible"), prive(r, 0, "Économie")), (chf(7258), chf(2177.40)))
        self.assertTrue(any("dépasse le plafond" in a for a in r["avertissements"]))

    def test_pilier3a_grand_plafond_lie_au_revenu_et_plafond_saisi_prioritaire(self):
        r = fi.pilier3a(dict(montant=chf(15000), affilie="non", revenu_net=chf(100000), taux_marginal="25"), faux())
        self.assertEqual((prive(r, 0, "Plafond retenu"), prive(r, 0, "Économie")), (chf(20000), chf(3750)))                  # 20 % de 100 000 = 20 000 < maximum du fichier
        r = fi.pilier3a(dict(montant=chf(15000), affilie="non", revenu_net=chf(300000), taux_marginal="25"), faux()); self.assertEqual(prive(r, 0, "Plafond retenu"), chf(36288))
        r = fi.pilier3a(dict(montant=chf(15000), affilie="oui", plafond=chf(5000), taux_marginal="20"), faux()); self.assertEqual((prive(r, 0, "Plafond retenu"), prive(r, 0, "Économie")), (chf(5000), chf(1000)))
        self.assertFalse(any("fichier de données" in a for a in r["avertissements"]))

    def test_pilier3a_sans_affiliation_ni_revenu_donnees_manquantes(self):
        r = fi.pilier3a(dict(montant=chf(6000), taux_marginal="30"), faux()); self.assertIsNone(prive(r, 0, "Montant déductible")); self.assertIsNone(prive(r, 0, "Économie"))
        self.assertIn("Êtes-vous affilié à une caisse de pension (2e pilier) ?", r["manquants"])
        r = fi.pilier3a(dict(montant=chf(6000), affilie="non", taux_marginal="30"), faux()); self.assertTrue(any("Revenu net" in x for x in r["manquants"])); self.assertIsNone(prive(r, 0, "Économie"))

    def test_pilier3a_apres_le_31_decembre(self):
        c = faux(); c["aujourd_hui"] = "2027-01-05"; r = fi.pilier3a(dict(montant=chf(1000), affilie="oui", taux_marginal="10"), c)
        self.assertTrue(any("cette date est passée" in a for a in r["avertissements"]))

    # ---- 3. salaire ou dividende
    P3 = dict(montant=chf(10000), cot_employeur="15", cot_employe="6", taux_marginal="30", quote_part="70")

    def test_salaire_dividende_a_la_main(self):
        # impôt fictif : 4 000,00 − 10 000/6 = 2 333,33 ; économie 1 666,67 ; dividende 8 333,33 ; net salaire 5 721,74 (cf. tête de fichier) ; net dividende 8 333,33 × 21 % = 1 750,00 -> 6 583,33
        r = fi.salaire_dividende(dict(self.P3), faux()); a, d = r["variantes"]
        self.assertEqual([prive(r, 0, x) for x in ("Salaire brut", "Cotisations retenues", "Impôt privé", "Net dans")], [869565, 52174, 245217, 572174])
        self.assertEqual((prive(r, 1, "Dividende brut"), prive(r, 1, "Impôt anticipé"), prive(r, 1, "Impôt privé"), prive(r, 1, "Net dans")), (833333, 291667, 175000, 658333))
        b = ligne(r, 0, "Bénéfice de l'exercice"); self.assertEqual((b["avant"], b["apres"]), (chf(30000), chf(20000)))              # salaire : le bénéfice baisse
        b = ligne(r, 1, "Bénéfice de l'exercice"); self.assertEqual(b["avant"], b["apres"])                                          # dividende : le bénéfice ne bouge pas
        self.assertEqual(r["comparaison"]["ecart"], 658333 - 572174); self.assertIn("pas une recommandation", r["comparaison"]["texte"])
        c = ligne(r, 1, "Compte UBS"); self.assertEqual(c["apres"] - c["avant"], -833333)
        self.assertTrue(any("requalifié" in x for x in r["avertissements"])); self.assertTrue(any("assemblée générale" in x for x in r["avertissements"]))

    def test_salaire_dividende_sans_les_taux_prives_aucun_gagnant(self):
        for manque in ("taux_marginal", "quote_part", "cot_employeur", "cot_employe"):
            p = dict(self.P3); del p[manque]; r = fi.salaire_dividende(p, faux())
            self.assertIsNone(r["comparaison"]["ecart"], manque); self.assertIn("aucune meilleure option", r["comparaison"]["texte"]); self.assertNotIn("recommandation", r["comparaison"]["texte"])
            self.assertTrue(r["manquants"], manque)
        r = fi.salaire_dividende(dict(self.P3), faux(impot_base=None)); self.assertIsNone(r["comparaison"]["ecart"]); self.assertIsNone(prive(r, 1, "Dividende brut"))
        self.assertTrue(any("Impôt de la société" in x for x in r["manquants"]))

    def test_salaire_dividende_montant_superieur_au_benefice(self):
        r = fi.salaire_dividende(dict(self.P3, montant=chf(40000)), faux()); self.assertTrue(any("dépasse le bénéfice avant impôt" in a for a in r["avertissements"]))

    # ---- 4. achat
    def test_achat_amortissement_pas_prix_entier_a_la_main(self):
        # 3 000,00 mis en service le 01.12 : 1 mois ; informatique 40 % du fichier : 3 000 × 40 % / 12 = 100,00 ; impôt fictif −100/6 = −16,67 ; compte −3 000,00
        r = fi.achat(dict(prix=chf(3000), mise_en_service="2026-12-01", categorie="amortissement.informatique"), faux())
        b = ligne(r, 0, "Bénéfice de l'exercice"); self.assertEqual((b["avant"], b["apres"]), (chf(30000), chf(30000) - 10000)); self.assertEqual(prive(r, 0, "Amortissement"), 10000); self.assertEqual(prive(r, 0, "restant"), chf(2900))
        c = ligne(r, 0, "Compte UBS"); self.assertEqual(c["apres"] - c["avant"], -chf(3000))
        i = ligne(r, 0, "Impôt estimé"); self.assertEqual(i["avant"] - i["apres"], 1667)
        self.assertTrue(any("Vous dépensez 3’000.00 pour économiser environ 16.67" in a for a in r["avertissements"])); self.assertTrue(any("pour l'impôt" in a for a in r["avertissements"]))

    def test_achat_prorata_taux_saisi_et_hors_exercice(self):
        r = fi.achat(dict(prix=chf(3000), mise_en_service="2026-07-15", taux="20"), faux()); self.assertEqual(prive(r, 0, "Amortissement"), chf(300))          # 3 000 × 20 % × 6/12
        self.assertEqual(r["manquants"], [])
        r = fi.achat(dict(prix=chf(3000), mise_en_service="2027-01-10", taux="20"), faux()); self.assertEqual(prive(r, 0, "Amortissement"), 0); self.assertTrue(any("n'est pas dans l'exercice" in a for a in r["avertissements"]))
        c = ligne(r, 0, "Compte UBS"); self.assertEqual(c["apres"] - c["avant"], -chf(3000))                       # le paiement a quand même lieu

    def test_achat_sans_taux_les_lignes_restent_a_calculer(self):
        r = fi.achat(dict(prix=chf(3000), mise_en_service="2026-12-01"), faux()); self.assertIn("Type de bien", r["manquants"])
        for k in ("Bénéfice de l'exercice", "Impôt estimé", "Bénéfice après impôt"): self.assertIsNone(ligne(r, 0, k)["apres"], k)
        self.assertIsNone(prive(r, 0, "Amortissement"))
        c = ligne(r, 0, "Compte UBS"); self.assertEqual(c["apres"] - c["avant"], -chf(3000))

    # ---- 5. report de facture
    ENC = [dict(date="2026-12-30", montant=chf(2816.67), categorie="carnet", libelle="À facturer : A"), dict(date="2026-11-19", montant=chf(1300), categorie="facture", libelle="Facture 2026-01")]

    def test_report_ne_change_ni_benefice_ni_impot_seulement_la_tresorerie(self):
        # sortie du compte au 30.12 et rentrée au 15.03 (hors horizon : 28.02) : le solde final baisse du montant
        r = fi.report_facture(dict(encaissement="2026-12-30|281667|carnet", nouvelle_date="2027-03-15"), faux(enc=self.ENC))
        for k in ("Bénéfice de l'exercice", "Impôt estimé", "Bénéfice après impôt"): l = ligne(r, 0, k); self.assertEqual(l["avant"], l["apres"], k)
        c = ligne(r, 0, "Compte UBS"); self.assertEqual(c["apres"] - c["avant"], 0)                                      # faux compte : somme annulation + nouvel encaissement = 0 (la vraie courbe est testée plus bas)
        self.assertTrue(any("ne réduit PAS le bénéfice" in a for a in r["avertissements"])); self.assertTrue(any("après la fin de la prévision" in a for a in r["avertissements"]))
        self.assertTrue(any("antidater" in a for a in r["avertissements"]))

    def test_report_refus_date_avant_le_releve_et_encaissement_inconnu_et_sans_releve(self):
        r = fi.report_facture(dict(encaissement="2026-12-30|281667|carnet", nouvelle_date="2026-10-31"), faux(enc=self.ENC)); self.assertFalse(r["calculable"]); self.assertTrue(r["erreurs"])
        r = fi.report_facture(dict(encaissement="2026-01-01|1|facture", nouvelle_date="2027-01-15"), faux(enc=self.ENC)); self.assertFalse(r["calculable"]); self.assertTrue(r["erreurs"])
        r = fi.report_facture(dict(encaissement="x", nouvelle_date="2027-01-15"), faux(tres=False)); self.assertFalse(r["calculable"]); self.assertTrue(any("relevé UBS" in x for x in r["manquants"]))
        r = fi.report_facture(dict(), faux(enc=self.ENC)); self.assertFalse(r["calculable"]); self.assertEqual(len(r["manquants"]), 2)

    def test_avancer_un_encaissement_n_est_pas_presente_comme_un_report(self):
        r = fi.report_facture(dict(encaissement="2026-12-30|281667|carnet", nouvelle_date="2026-12-01"), faux(enc=self.ENC)); self.assertTrue(any("encaissement avancé" in a for a in r["avertissements"]))

    # ---- transversal
    def test_sans_releve_et_sans_impot_les_lignes_sont_a_calculer_jamais_zero(self):
        r = fi.lpp(dict(montant=chf(1000), employeur="oui", taux_marginal="20"), faux(tres=False, impot_base=None)); e = r["variantes"][1]
        self.assertIsNone(ligne(r, 1, "Impôt estimé")["avant"]); self.assertIsNone(ligne(r, 1, "Impôt estimé")["apres"]); self.assertIsNone(ligne(r, 1, "Compte UBS")["apres"]); self.assertIsNone(ligne(r, 1, "Point le plus bas")["apres"])
        b = ligne(r, 1, "Bénéfice de l'exercice"); self.assertEqual((b["avant"], b["apres"]), (chf(30000), chf(29000)))

    def test_toutes_les_fiches_portent_la_phrase_a_confirmer_par_la_fiduciaire(self):
        for k, f in fi.CALCULS.items():
            r = f(dict(montant=1000, prix=1000, mise_en_service="2026-12-01", encaissement="x", nouvelle_date="2027-01-01"), faux()); self.assertIn("à confirmer par votre fiduciaire", r["phrase"], k); self.assertEqual(r["titre"], fi.FICHES[k])
        self.assertEqual(set(fi.CHAMPS), set(fi.CALCULS)); self.assertEqual(set(fi.CHAMPS), set(fi.FICHES))


# ------------------------------------------------------------------------------------------------------------------------------------------ fichier de données
class Donnees(unittest.TestCase):
    def test_chaque_donnee_a_sa_source_et_son_statut_a_verifier(self):
        d = sv.lire_donnees(); self.assertEqual(d["statut_global"], "a_verifier"); self.assertIsNone(d["revu_le"])
        for k, p in d["parametres"].items(): self.assertEqual(p["statut"], "a_verifier", k); self.assertTrue(p["source"].strip(), k)
        for k in ("pilier3a.plafond_petit", "pilier3a.plafond_grand_max", "pilier3a.grand_pourcentage", "lpp.blocage_retrait_capital_annees", "dividende.impot_anticipe", "amortissement.informatique"): self.assertIn(k, d["parametres"])

    def test_un_fichier_sans_source_est_refuse(self):
        import json
        d = json.loads(lire(sv.DONNEES)); d["parametres"][0]["source"] = ""
        tmp = tempfile.mkdtemp()
        try:
            p = os.path.join(tmp, "d.json"); open(p, "w", encoding="utf-8").write(json.dumps(d))
            with self.assertRaises(dfisc.ErreurDonnees): sv.lire_donnees(p)
        finally: shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------------------------------------------------------------------------------ schéma
class Schema(unittest.TestCase):
    def test_migration_v8_additive_depuis_v7_et_retour_arriere(self):
        tmp = tempfile.mkdtemp()
        try:
            # BILL-RC54 : la dernière version est la v9 (ajouts seulement) ; la v8 se rejoue toujours depuis la v7
            p = os.path.join(tmp, "f.db"); schema.migrate(p); self.assertEqual(schema.version(p), 12); self.assertIn("fin_scenario", schema.tables(p))
            c = sqlite3.connect(p); c.execute("DROP TABLE fin_scenario"); c.execute("UPDATE fin_meta SET value=7 WHERE key='schema_version'"); c.commit(); c.close()
            av = schema.tables(p); self.assertNotIn("fin_scenario", av); self.assertEqual(schema.migrate(p), 12); self.assertEqual(sorted(set(schema.tables(p)) - {"fin_scenario"}), av)
            self.assertEqual(schema.migrate(p), 12)                                   # idempotente (BILL-REVENUS-ENCAISSEMENT : dernière version v12)
            schema.rollback(p); self.assertEqual(schema.tables(p), [])
        finally: shutil.rmtree(tmp, ignore_errors=True)

    def test_la_table_refuse_une_fiche_inconnue_et_un_nom_vide(self):
        tmp = tempfile.mkdtemp()
        try:
            p = os.path.join(tmp, "f.db"); schema.migrate(p); c = sqlite3.connect(p)
            for fiche, nom in (("autre", "x"), ("lpp", "")):
                with self.assertRaises(sqlite3.IntegrityError): c.execute("INSERT INTO fin_scenario(fiche,annee,nom,parametres,cree_le) VALUES(?,?,?,?,?)", (fiche, 2026, nom, "{}", "2026-11-18T00:00:00Z"))
            c.close()
        finally: shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------------------------------------------------------------------------------ scénario réel fictif : les trois modules F4-F6 recalculés
class Scenario(SansBareme, t4.Base):          # BILLING-IMPOT-TAUX : chemin « sans barème » (taux d'avis inventés ou aucun taux), voir tests/fixtures_fin_annee_impot_taux.py
    def setUp(self):
        super().setUp(); self.prepare(); gl.regler_cout_horaire(self.fin, chf(90))
        gl.ajouter_echeance(self.fin, "Assurance RC fictive", "6300", "debit", chf(150), "2026-11-15", "mensuelle")
        imp.enregistrer(self.fin, ANNEE, "ge_taux_benefice", "11.5", "Avis de taxation fictif"); imp.enregistrer(self.fin, ANNEE, "ge_taux_capital", "0.5"); imp.enregistrer(self.fin, ANNEE, "ge_base", "apres_impot")
        self.ctx = sv.contexte(self.fin, self.db, ANNEE, AUJ)

    def sim(self, fiche, **kw): return sv.simuler(fiche, {k: str(v) for k, v in kw.items()}, self.ctx)
    def res(self, fiche, **kw):
        s = self.sim(fiche, **kw); self.assertEqual(s["erreurs"], {}); return s["resultat"]

    def test_tresorerie_apres_tient_compte_de_la_baisse_d_impot_sur_un_solde_estime(self):
        """Revue F8 (S-R11) : une échéance « solde » SANS montant (estimée) dans l'horizon baisse avec l'impôt simulé ; sans elle, l'impôt n'est pas dans la trésorerie."""
        self.assertEqual(ts.ajouter_echeance_fiscale(self.fin, "solde", ANNEE, "2027-01-31", None, "Solde d'impôt fictif"), "ok")
        ctx = sv.contexte(self.fin, self.db, ANNEE, AUJ); l = [x for x in ctx["t"]["fiscales"] if x["genre"] == "solde"][0]
        self.assertEqual((l["etat"], l["estime"]), ("comptee", True)); self.assertGreater(l["montant_effectif"], 0)
        base_fin = ctx["tres"]["normal_fin"]; rachat = chf(20000)
        s = sv.simuler("lpp", dict(montant="20000", taux_marginal="30", employeur="oui"), ctx); self.assertEqual(s["erreurs"], {})
        lig = {x["libelle"]: x for x in s["resultat"]["variantes"][1]["lignes"]}
        imp0, imp1 = lig["Impôt estimé de la société (page Impôt)"]["avant"], lig["Impôt estimé de la société (page Impôt)"]["apres"]; ub = [x for k, x in lig.items() if k.startswith("Compte UBS au ") and "31.12" not in k][0]
        self.assertLess(imp1, imp0); self.assertEqual(ub["avant"], base_fin)
        ecart = ub["apres"] - ub["avant"]; self.assertEqual(ecart, -rachat + (imp0 - imp1))        # le solde estimé baisse exactement de la baisse d'impôt (reste > 0 des deux côtés)
        # contre-épreuve : sans cette échéance, le compte « après » ne bouge que du rachat
        ts.supprimer_echeance_fiscale(self.fin, l["id"]); ctx2 = sv.contexte(self.fin, self.db, ANNEE, AUJ)
        s2 = sv.simuler("lpp", dict(montant="20000", taux_marginal="30", employeur="oui"), ctx2); u2 = [x for k, x in {x["libelle"]: x for x in s2["resultat"]["variantes"][1]["lignes"]}.items() if k.startswith("Compte UBS au ") and "31.12" not in k][0]
        self.assertEqual(u2["apres"] - u2["avant"], -rachat)

    def test_situation_de_depart_egale_aux_pages_existantes(self):
        c = self.ctx; self.assertEqual((c["avant_impot"], c["impot_base"]), (chf(25199.34), chf(4220.72)))
        self.assertEqual((c["tres"]["normal_fin"], c["tres"]["prudent_fin"], c["tres"]["bas_prudent"]), (chf(62107.34), chf(57822.34), dict(date="2026-11-15", solde=chf(38559))))
        self.assertEqual(c["fin"], "2027-02-28"); self.assertEqual(c["date_defaut"], AUJ)

    def test_rachat_lpp_par_la_societe_recalcule_benefice_impot_et_tresorerie(self):
        r = self.res("lpp", montant="20000", taux_marginal="30", lacune="50000", employeur="oui")
        b = ligne(r, 1, "Bénéfice de l'exercice"); self.assertEqual((b["avant"], b["apres"]), (chf(25199.34), chf(5199.34)))
        i = ligne(r, 1, "Impôt estimé"); self.assertEqual((i["avant"], i["apres"]), (chf(4220.72), chf(887.39)))
        self.assertEqual((ligne(r, 1, "après impôt")["avant"], ligne(r, 1, "après impôt")["apres"]), (chf(20978.62), chf(5199.34 - 887.39)))
        c = ligne(r, 1, "Compte UBS"); self.assertEqual((c["avant"], c["apres"]), (chf(62107.34), chf(42107.34)))
        p = ligne(r, 1, "Point le plus bas"); self.assertEqual((p["avant"], p["apres"]), (chf(38559), chf(18559)))
        g = r["variantes"][0]                                                                                  # cas général : aucun effet
        for l in g["lignes"]: self.assertEqual(l["avant"], l["apres"], l["libelle"])
        self.assertEqual([x["valeur"] for x in g["prive"]], [chf(20000), chf(6000)])

    def test_achat_recalcule_benefice_impot_et_tresorerie(self):
        r = self.res("achat", prix="3000", mise_en_service="2026-12-01", categorie="amortissement.informatique")
        b = ligne(r, 0, "Bénéfice de l'exercice"); self.assertEqual((b["avant"], b["apres"]), (chf(25199.34), chf(25099.34)))
        i = ligne(r, 0, "Impôt estimé"); self.assertEqual((i["avant"], i["apres"]), (chf(4220.72), chf(4204.06)))
        self.assertEqual(ligne(r, 0, "Compte UBS")["apres"], chf(59107.34)); self.assertEqual(prive(r, 0, "Amortissement"), chf(100))
        self.assertTrue(any("pour économiser environ 16.66" in a for a in r["avertissements"]))

    def test_salaire_ou_dividende_recalcule_avec_l_impot_reel(self):
        r = self.res("salaire_dividende", montant="10000", cot_employeur="15", cot_employe="6", taux_marginal="30", quote_part="70")
        i = ligne(r, 0, "Impôt estimé"); self.assertEqual((i["avant"], i["apres"]), (chf(4220.72), chf(2554.06)))
        self.assertEqual([prive(r, 0, x) for x in ("Salaire brut", "Cotisations retenues", "Impôt privé", "Net dans")], [869565, 52174, 245217, 572174])
        self.assertEqual([prive(r, 1, x) for x in ("Dividende brut", "Impôt anticipé", "Impôt privé", "Net dans")], [chf(8333.34), chf(2916.67), chf(1750.00), chf(6583.34)])
        self.assertEqual(r["comparaison"]["ecart"], chf(861.60))
        c = ligne(r, 1, "Compte UBS"); self.assertEqual(c["apres"], chf(62107.34 - 8333.34)); self.assertEqual(ligne(r, 0, "Compte UBS")["apres"], chf(62107.34 - 10000))

    def test_report_de_facture_tresorerie_seulement(self):
        cles = [("%s|%d|%s" % (e["date"], e["montant"], e["categorie"])) for e in self.ctx["encaissements"]]
        self.assertIn("2026-12-30|%d|carnet" % chf(2816.67), cles)
        r = self.res("report_facture", encaissement="2026-12-30|%d|carnet" % chf(2816.67), nouvelle_date="2027-03-15")
        for k in ("Bénéfice de l'exercice", "Impôt estimé", "Bénéfice après impôt"): l = ligne(r, 0, k); self.assertEqual(l["avant"], l["apres"], k)
        c = ligne(r, 0, "Compte UBS"); self.assertEqual((c["avant"], c["apres"]), (chf(62107.34), chf(62107.34 - 2816.67)))            # le prudent compte 50 % du carnet, le normal en entier
        self.assertEqual(ligne(r, 0, "Point le plus bas")["apres"], chf(38559))
        # une facture déjà émise reportée dans l'horizon : même solde final
        f = next(e for e in self.ctx["encaissements"] if e["categorie"] == "facture")
        r = self.res("report_facture", encaissement="%s|%d|facture" % (f["date"], f["montant"]), nouvelle_date="2027-01-20"); c = ligne(r, 0, "Compte UBS"); self.assertEqual(c["avant"], c["apres"])

    def test_prudent_ne_majore_ni_ne_retarde_un_mouvement_du_simulateur(self):
        r = self.res("achat", prix="1000", mise_en_service="2026-12-01", taux="20"); t0, t1 = self.ctx["tres"], self.ctx["tres_apres"]([dict(date=AUJ, montant=-chf(1000), categorie="scenario", libelle="x")])
        self.assertEqual(t1["prudent_fin"], t0["prudent_fin"] - chf(1000)); self.assertEqual(t1["normal_fin"], t0["normal_fin"] - chf(1000))

    def test_sans_taux_saisi_l_impot_reste_a_calculer_et_la_liste_le_dit(self):
        imp.effacer(self.fin, ANNEE, "ge_taux_benefice"); imp.effacer(self.fin, ANNEE, "ge_taux_capital"); imp.effacer(self.fin, ANNEE, "ge_base")
        self.ctx = sv.contexte(self.fin, self.db, ANNEE, AUJ); r = self.res("lpp", montant="20000", employeur="oui")
        i = ligne(r, 1, "Impôt estimé"); self.assertIsNone(i["avant"]); self.assertIsNone(i["apres"])
        textes = [x["texte"] for x in sv.donnees_manquantes(self.ctx, r)]
        self.assertTrue(any("Taux d'impôt de Genève sur le bénéfice" in t for t in textes)); self.assertTrue(any("Taux d'impôt de Genève sur le capital" in t for t in textes)); self.assertTrue(any("Votre taux marginal" in t for t in textes))
        self.assertEqual(len(textes), len(set(textes)))

    def test_saisie_invalide_aucun_resultat(self):
        s = self.sim("lpp", montant="abc"); self.assertIsNone(s["resultat"]); self.assertIn("montant", s["erreurs"])
        s = self.sim("lpp", montant="1000", taux_marginal="150"); self.assertIsNone(s["resultat"]); self.assertIn("taux_marginal", s["erreurs"])
        s = self.sim("achat", prix="100", mise_en_service="31.12.2026"); self.assertIn("mise_en_service", s["erreurs"])
        s = self.sim("achat", prix="100", mise_en_service="2026-12-01", categorie="amortissement.inconnu"); self.assertIn("categorie", s["erreurs"])
        s = self.sim("inconnue"); self.assertIsNone(s["resultat"])
        s = self.sim("lpp", montant="0"); self.assertIn("montant", s["erreurs"])

    def test_aucun_effet_sur_les_donnees_reelles(self):
        """Toutes les fiches, avec des saisies complètes : les tables fin_* (sauf journal et scénarios) et la base de facturation sont identiques octet pour octet, et les trois modules rendent les mêmes chiffres."""
        def empreinte():
            c = sqlite3.connect(self.fin); h = hashlib.sha256()
            for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'fin\\_%' ESCAPE '\\' AND name NOT IN ('fin_journal','fin_scenario') ORDER BY name").fetchall():
                for r in c.execute("SELECT * FROM %s ORDER BY 1,2" % t): h.update(repr(r).encode())
            c.close(); return h.hexdigest()
        avant, base_avant = empreinte(), self.sha(self.db); g0 = self.g()["impot"]["calcul"]["impot_total"]; t0 = ts.construire(self.fin, self.db, AUJ)["prevision"]["normal"]["solde_fin"]
        saisies = dict(lpp=dict(montant="20000", taux_marginal="30", lacune="50000", employeur="oui", date="2026-12-01"), pilier3a=dict(montant="6000", affilie="oui", taux_marginal="30"),
                       salaire_dividende=dict(montant="10000", cot_employeur="15", cot_employe="6", taux_marginal="30", quote_part="70"),
                       achat=dict(prix="3000", mise_en_service="2026-12-01", categorie="amortissement.informatique"), report_facture=dict(encaissement="2026-12-30|%d|carnet" % chf(2816.67), nouvelle_date="2027-01-15"))
        for f, s in saisies.items(): self.assertTrue(self.res(f, **s)["calculable"], f)
        self.assertEqual(empreinte(), avant); self.assertEqual(self.sha(self.db), base_avant)
        self.assertEqual(self.g()["impot"]["calcul"]["impot_total"], g0); self.assertEqual(ts.construire(self.fin, self.db, AUJ)["prevision"]["normal"]["solde_fin"], t0)

    def test_scenarios_gardes_ne_gardent_que_les_saisies(self):
        self.assertEqual(sv.enregistrer(self.fin, "lpp", ANNEE, "Rachat 20 000", dict(montant="20000", taux_marginal="30", inconnu="x")), "ok")
        l = sv.lister(self.fin); self.assertEqual(len(l), 1); self.assertEqual(l[0]["parametres"], dict(montant="20000", taux_marginal="30")); self.assertEqual((l[0]["fiche"], l[0]["annee"], l[0]["nom"]), ("lpp", ANNEE, "Rachat 20 000"))
        brut = self.sql("SELECT parametres FROM fin_scenario")[0][0]; self.assertNotIn("6000", brut); self.assertNotIn("Impôt", brut)
        for fiche, nom, an in (("zzz", "x", ANNEE), ("lpp", "  ", ANNEE), ("lpp", "x" * 81, ANNEE), ("lpp", "x", 1999)): self.assertNotEqual(sv.enregistrer(self.fin, fiche, an, nom, {}), "ok")
        for k in range(sv.MAX_SCENARIOS - 1): self.assertEqual(sv.enregistrer(self.fin, "achat", ANNEE, "s%d" % k, {}), "ok")
        self.assertEqual(sv.enregistrer(self.fin, "achat", ANNEE, "de trop", {}), "trop_de_scenarios")
        self.assertTrue(sv.supprimer(self.fin, l[0]["id"])); self.assertFalse(sv.supprimer(self.fin, l[0]["id"]))

    def test_supprimer_un_scenario_ne_change_rien_aux_chiffres(self):
        sv.enregistrer(self.fin, "lpp", ANNEE, "x", dict(montant="20000")); i0 = self.g()["impot"]["calcul"]["impot_total"]; sv.supprimer(self.fin, sv.lister(self.fin)[0]["id"]); self.assertEqual(self.g()["impot"]["calcul"]["impot_total"], i0)

    def test_journal_sans_donnee(self):
        sv.enregistrer(self.fin, "lpp", ANNEE, "Nom secret 12345", dict(montant="777777")); sv.supprimer(self.fin, sv.lister(self.fin)[0]["id"])
        for _, a, n in journal.lire(self.fin, 50): self.assertNotIn("12345", a); self.assertNotIn("777777", str(n))
        self.assertIn("scenario_enregistre", [a for _, a, _ in journal.lire(self.fin, 50)])


# ------------------------------------------------------------------------------------------------------------------------------------------ écran
class Ecran(SansBareme, t4.Base):          # BILLING-IMPOT-TAUX : chemin « sans barème » (taux d'avis inventés ou aucun taux), voir tests/fixtures_fin_annee_impot_taux.py
    def setUp(self):
        super().setUp(); self._sock = socket.socket.connect
        def refuse(*a, **k): raise AssertionError("accès réseau interdit")
        socket.socket.connect = refuse
        self.c = m.APP.test_client(); self.assertEqual(self.c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code, 302)
        self.patch = mock.patch("app.billing_rules.local_today", return_value=datetime.date(2026, 11, 18)); self.patch.start()

    def tearDown(self): self.patch.stop(); socket.socket.connect = self._sock; super().tearDown()

    def txt(self, r): return html.unescape(r.get_data(as_text=True))
    def page(self, q=""):
        """Lecture (GET) : si l'adresse contient des saisies (calculer=1…), on les ENVOIE EN POST comme le fait le formulaire : l'adresse ne porte jamais de saisie."""
        from urllib.parse import parse_qsl
        if "calculer=1" in q: return self.txt(self.c.post("/fin-annee/et-si", data=dict(parse_qsl(q.lstrip("?")))))
        return self.txt(self.c.get("/fin-annee/et-si" + q))
    def depose(self):
        self.c.post("/fin-annee/releves/compte", data={"iban": fx.IBAN_ESPACES})
        self.c.post("/fin-annee/releves/importer", data={"releve": (__import__("io").BytesIO(f3.camt_f3()), "r.xml")}, content_type="multipart/form-data"); self.c.post("/fin-annee/comptes/classer", data={"annee": "2026"})
        for n, v in f4.OUVERTURE.items(): self.c.post("/fin-annee/grand-livre/ouverture", data={"compte": n, "montant": "%d.%02d" % (v // 100, v % 100), "annee": "2026"})
        self.c.post("/fin-annee/grand-livre/cout-horaire", data={"cout": "90", "annee": "2026"})
        self.c.post("/fin-annee/grand-livre/echeance", data={"libelle": "Assurance RC fictive", "compte": "6300", "sens": "debit", "montant": "150", "premiere": "2026-11-15", "periodicite": "mensuelle", "annee": "2026"})
        for k, v in (("taux_benefice", "11.5"), ("taux_capital", "0.5"), ("base", "apres_impot")): self.c.post("/fin-annee/impot/taux", data={k: v, "annee": "2026"})

    def test_drapeau_eteint_404_meme_hors_connexion_et_rien_cree(self):
        os.environ.pop("FIN_ANNEE_ENABLED", None)
        for client in (self.c, m.APP.test_client()):
            self.assertEqual(client.get("/fin-annee/et-si").status_code, 404); self.assertEqual(client.get("/fin-annee/et-si?fiche=lpp&calculer=1&montant=1000").status_code, 404)
            for u in ("/fin-annee/et-si", "/fin-annee/et-si/enregistrer", "/fin-annee/et-si/1/supprimer"): self.assertEqual(client.post(u).status_code, 404, u)
        self.assertFalse(os.path.exists(self.fin))

    def test_garde_d_acces_hors_connexion(self):
        r = m.APP.test_client().get("/fin-annee/et-si"); self.assertEqual(r.status_code, 302); self.assertIn("/login", r.headers["Location"])
        self.assertEqual(m.APP.test_client().post("/fin-annee/et-si/enregistrer", data={"fiche": "lpp"}).status_code, 302)

    def test_page_vide_dit_ce_qui_manque_et_porte_le_bandeau(self):
        t = self.page(); self.assertIn("à confirmer par votre fiduciaire", t); self.assertIn("Rien n'est écrit dans vos chiffres réels", t); self.assertIn("Ce qui manque pour chiffrer plus juste", t)
        self.assertIn("Un relevé UBS importé", t); self.assertIn("Taux d'impôt de Genève sur le bénéfice", t); self.assertIn("à vérifier", t)
        for k in fi.FICHES.values(): self.assertIn(k, t)
        self.assertIn('href="/fin-annee/et-si"', t); self.assertNotIn("TVA due", t)

    def test_resultat_lpp_employeur_et_phrase(self):
        self.depose()
        t = self.page("?annee=2026&fiche=lpp&calculer=1&montant=20000&lacune=50000&taux_marginal=30&employeur=oui")
        self.assertIn('id="etsiResultat"', t); self.assertIn("à confirmer par votre fiduciaire", t.split('id="etsiResultat"')[1]); self.assertIn("Estimation", t)
        c = chiffres(t); self.assertIn("887.39", c); self.assertIn("4220.72", c); self.assertIn("42107.34", c); self.assertIn("6000.00", c)
        self.assertIn("Cas général", t); self.assertIn("Cas particulier", t); self.assertIn("égalité de traitement", t)

    def test_aucune_saisie_privee_dans_l_adresse(self):
        """Revue F8 (O-R20, S-R15) : formulaires en POST ; une adresse portant des saisies est ignorée (pas de calcul) ; aucun lien de la page ne contient de saisie."""
        self.depose(); t = self.page("?annee=2026&fiche=lpp"); self.assertNotIn('id="etsiResultat"', t)
        self.assertEqual(len(re.findall(r'<form class="fields" method="post" action="/fin-annee/et-si#fiche-', t)), 5); self.assertNotIn('method="get"', t.split('id="fiches"')[1]); self.assertNotIn('name="calculer"', t)
        t = self.txt(self.c.get("/fin-annee/et-si?annee=2026&fiche=lpp&calculer=1&montant=20000&taux_marginal=30&employeur=oui")); self.assertNotIn('id="etsiResultat"', t); self.assertNotIn('value="20000"', t)
        r = self.c.post("/fin-annee/et-si", data={"annee": "2026", "fiche": "lpp", "montant": "20000", "taux_marginal": "30", "employeur": "oui"}); self.assertEqual(r.status_code, 200); self.assertIn('id="etsiResultat"', self.txt(r))
        self.assertEqual(self.c.post("/fin-annee/et-si", data={"annee": "2026", "fiche": "lpp", "montant": "abc"}).status_code, 200)
        for u in re.findall(r'(?:href|action)="([^"]*)"', html.unescape(r.get_data(as_text=True))): self.assertNotRegex(u, r"montant|taux_|prix|lacune", u)

    def test_resultat_de_chaque_fiche(self):
        self.depose()
        for q, attendu in (("fiche=pilier3a&montant=6000&affilie=oui&taux_marginal=30", "1800.00"), ("fiche=salaire_dividende&montant=10000&cot_employeur=15&cot_employe=6&taux_marginal=30&quote_part=70", "861.60"),
                           ("fiche=achat&prix=3000&mise_en_service=2026-12-01&categorie=amortissement.informatique", "4204.06"), ("fiche=report_facture&encaissement=2026-12-30%7C281667%7Ccarnet&nouvelle_date=2027-03-15", "59290.67")):
            t = self.page("?annee=2026&calculer=1&" + q); self.assertIn('id="etsiResultat"', t, q); self.assertIn(attendu, chiffres(t), q); self.assertIn("à confirmer par votre fiduciaire", t)

    def test_saisie_invalide_refus_explicite_sans_resultat(self):
        self.depose(); t = self.page("?annee=2026&fiche=lpp&calculer=1&montant=abc&taux_marginal=300")
        self.assertIn("Calcul refusé", t); self.assertNotIn('id="etsiResultat"', t); self.assertIn("Montant invalide", t); self.assertIn("Taux invalide", t)

    def test_donnee_manquante_affichee_dans_la_fiche(self):
        self.depose(); t = self.page("?annee=2026&fiche=lpp&calculer=1&montant=5000")
        self.assertIn("Pour un chiffre complet, il manque", t); self.assertIn("Votre taux marginal", t); self.assertIn("à calculer", t)

    def test_garder_ouvrir_supprimer_un_scenario_par_l_ecran(self):
        self.depose()
        r = self.c.post("/fin-annee/et-si/enregistrer", data={"annee": "2026", "fiche": "lpp", "nom": "Rachat test", "montant": "20000", "taux_marginal": "30", "employeur": "oui"}); self.assertEqual(r.status_code, 302)
        t = self.page("?annee=2026"); self.assertIn("Rachat test", t); self.assertIn("Recalculer", t)
        self.assertNotRegex(t, r'href="/fin-annee/et-si\?[^"]*(montant|taux_marginal)')          # plus de lien « Recalculer » portant des saisies
        champs = dict(re.findall(r'<input type="hidden" name="([a-z_]+)" value="([^"]*)"', re.search(r'<form method="post" action="/fin-annee/et-si#fiche-lpp" class="inline">.*?</form>', t, re.S).group(0)))
        self.assertEqual((champs["montant"], champs["taux_marginal"], champs["fiche"]), ("20000", "30", "lpp")); self.assertIn('id="etsiResultat"', self.txt(self.c.post("/fin-annee/et-si", data=champs)))
        self.assertEqual(self.c.post("/fin-annee/et-si/enregistrer", data={"annee": "2026", "fiche": "lpp", "nom": ""}).status_code, 302); self.assertEqual(len(sv.lister(self.fin)), 1)
        sid = sv.lister(self.fin)[0]["id"]; self.assertEqual(self.c.post("/fin-annee/et-si/%d/supprimer" % sid, data={"annee": "2026"}).status_code, 302); self.assertEqual(sv.lister(self.fin), [])

    def test_la_page_ne_modifie_aucune_table_reelle(self):
        self.depose()
        def etat():
            c = sqlite3.connect(self.fin); out = {}
            for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'fin\\_%' ESCAPE '\\' AND name NOT IN ('fin_journal','fin_scenario')").fetchall(): out[t] = c.execute("SELECT * FROM %s" % t).fetchall()
            c.close(); return out
        self.page("?annee=2026"); a, b = etat(), self.sha(self.db)
        for q in ("fiche=lpp&montant=20000&employeur=oui&taux_marginal=30", "fiche=achat&prix=3000&mise_en_service=2026-12-01&taux=40", "fiche=pilier3a&montant=7000&affilie=oui"): self.page("?annee=2026&calculer=1&" + q)
        self.assertEqual(etat(), a); self.assertEqual(self.sha(self.db), b)

    def test_journal_sans_donnee(self):
        self.depose(); self.page("?annee=2026&fiche=lpp&calculer=1&montant=987654&employeur=oui")
        for _, a, n in journal.lire(self.fin, 80): self.assertNotIn("987654", str(n)); self.assertRegex(a, r"^[a-z_]+$")
        self.assertIn("simulation_ouverte", [a for _, a, _ in journal.lire(self.fin, 80)])

    def test_aucun_texte_de_tva_ni_conseil_ni_classement(self):
        self.depose(); t = self.page("?annee=2026&fiche=achat&calculer=1&prix=3000&mise_en_service=2026-12-01&taux=40")
        self.assertNotIn("meilleure option", t.replace("aucune meilleure option", "")); self.assertNotIn("TVA due", t); self.assertIn("Aucune TVA", t)


# ------------------------------------------------------------------------------------------------------------------------------------------ statique
class Statique(unittest.TestCase):
    FICHIERS = [os.path.join(ROOT, "app", "fin_annee", "simulateur", n) for n in ("fiches.py", "service.py", "__init__.py")] + [os.path.join(ROOT, "app", "templates", "fin_annee_et_si.html")]

    def test_aucun_reseau_ni_ecriture_dans_la_facturation(self):
        for p in self.FICHIERS:
            t = lire(p)
            for interdit in ("import socket", "import urllib", "import http", "import requests", "import smtplib", "subprocess", "os.system", "timebilling", "import app.app"): self.assertNotIn(interdit, t, "%s : %s" % (os.path.basename(p), interdit))
        t = lire(self.FICHIERS[1]); self.assertEqual(len(re.findall(r"sqlite3\.connect\(", t)), 1); self.assertNotIn("sqlite3.connect(billing", t)

    def test_aucune_constante_fiscale_en_dur(self):
        """Les plafonds, taux d'amortissement, durée de blocage et impôt anticipé ne vivent que dans le fichier de données sourcé."""
        for p in self.FICHIERS:
            t = lire(p)
            for interdit in ("7258", "7'258", "7’258", "36288", "36'288", "36’288", "7056", "35280", "0.35", "35 %", "35%", "0.4", "40 %", "25 %", "8.5", "108.5", "3 ans"): self.assertNotIn(interdit, t, "%s : %s" % (os.path.basename(p), interdit))
        self.assertNotRegex(lire(self.FICHIERS[0]), r"\*\s*0?\.(2|35|4|25)\b|/\s*(1\.085|108\.5)")

    def test_le_calcul_des_fiches_est_pur(self):
        t = lire(self.FICHIERS[0])
        for interdit in ("import os", "import sqlite3", "open(", "date.today", "datetime.now", "os.environ", "import json"): self.assertNotIn(interdit, t)

    def test_la_fiche_ne_peut_ecrire_nulle_part(self):
        t = lire(self.FICHIERS[1]); ecritures = re.findall(r"(?:INSERT INTO|UPDATE|DELETE FROM|DROP TABLE|ALTER TABLE|CREATE TABLE)\s+(\w+)", t)
        self.assertTrue(ecritures)
        for table in ecritures: self.assertEqual(table, "fin_scenario")


if __name__ == "__main__":
    unittest.main()
