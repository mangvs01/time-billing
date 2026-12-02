"""BFA-F5 : impôt estimé — fichier de données fiscales (sources, statuts), calcul pur sur cas FICTIFS écrits à la main (montants ronds), taux saisi prioritaire, acomptes, reste à payer, réserve d'impôt
réinjectée dans le bilan du lot F4 (équilibré), drapeau éteint, lecture seule, écran, journal sans donnée, aucune constante fiscale dans le programme, aucun réseau. Données SYNTHÉTIQUES, bases jetables.
Les valeurs attendues sont calculées à la main (commentaires), jamais avec la fonction testée.  Run:  python -m unittest tests.test_fin_annee_impot"""
import datetime, hashlib, html, io, json, os, re, shutil, socket, sqlite3, tempfile, unittest
from unittest import mock

os.environ.setdefault("APP_PASSWORD", "mot-de-passe-de-test-123"); os.environ.setdefault("SECRET_KEY", "k" * 40); os.environ.setdefault("COOKIE_SECURE", "0")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), "bfa-f5-boot.db"))
import app.app as m
from app.fin_annee import journal, schema
from app.fin_annee.comptabilite import service as cs
from app.fin_annee.grandlivre import export, moteur as mo, service as gl
from app.fin_annee.importation import service as releves
from app.fin_annee.impot import calcul, donnees, service as imp
from tests import fixtures_fin_annee as fx, fixtures_fin_annee_f3 as f3, fixtures_fin_annee_f4 as f4
from tests import test_fin_annee_grandlivre as t4
from tests.fixtures_fin_annee_impot_taux import SansBareme

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ANNEE = 2026


def chf(n): return int(round(n * 100))


def chiffres(t): return re.sub(r"[’'\u202f\u00a0 ]", "", t).replace(",", ".")          # l'écran écrit « 4 220,72 » : on compare « 4220.72 »


def lire(chemin):
    with open(chemin, encoding="utf-8") as f: return f.read()


def estimer(**kw):
    base = dict(avant_impot=0, taux_ifd="8.5", taux_benefice="0", taux_capital="0", capital_propre=0)
    base.update(kw); return calcul.estimer(**base)


# ------------------------------------------------------------------------------------------------------------------------------------------ fichier de données fiscales
class Donnees(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.d = donnees.lire()

    def tearDown(self): shutil.rmtree(self.tmp, ignore_errors=True)

    def ecrire(self, doc):
        p = os.path.join(self.tmp, "d.json")
        with open(p, "w", encoding="utf-8") as f: f.write(doc if isinstance(doc, str) else json.dumps(doc))
        return p

    def test_le_fichier_versionne_se_lit_et_chaque_donnee_a_sa_source_et_son_statut(self):
        self.assertEqual(self.d["statut_global"], "a_verifier"); self.assertEqual(self.d["version"], 2)          # v2 : barème officiel 2026 de Genève (BILLING-IMPOT-TAUX)
        for cle, p in self.d["parametres"].items():
            self.assertTrue(p["source"].strip(), cle); self.assertIn(p["statut"], donnees.STATUTS, cle); self.assertTrue(p["libelle"].strip(), cle)

    def test_rien_n_est_confirme_tant_que_la_fiduciaire_ne_l_a_pas_relu(self):
        self.assertIsNone(self.d["revu_le"]); self.assertIn("a_verifier", {p["statut"] for p in self.d["parametres"].values()})
        self.assertNotIn("confirme", {p["statut"] for p in self.d["parametres"].values()})
        for cle in ("ifd.taux_benefice", "ifd.impots_deductibles", "capital.impot_deductible", "pertes.exercices_reportables"): self.assertEqual(self.d["parametres"][cle]["statut"], "a_verifier", cle)

    def test_les_taux_de_geneve_sont_a_saisir_sans_aucune_valeur_inventee(self):
        for cle in ("ge.taux_benefice", "ge.taux_capital"):
            p = self.d["parametres"][cle]; self.assertIsNone(p["valeur"]); self.assertEqual(p["statut"], "a_saisir"); self.assertIsNone(donnees.decimal(self.d, cle))
        with self.assertRaises(donnees.ErreurDonnees): donnees.exiger(self.d, "ge.taux_benefice")

    def test_les_valeurs_se_lisent_en_decimal_sans_flottant(self):
        self.assertEqual(donnees.exiger(self.d, "ifd.taux_benefice"), __import__("decimal").Decimal("8.5")); self.assertIs(donnees.booleen(self.d, "ifd.impots_deductibles"), True)
        self.assertIsNone(donnees.decimal(self.d, "inexistant")); self.assertIsNone(donnees.decimal(self.d, "ifd.impots_deductibles"))      # un booléen n'est pas un nombre

    def test_fichier_absent_illisible_ou_incoherent_refuse(self):
        for contenu in ("pas du json", "[]", {"statut_global": "inconnu", "parametres": []}, {"statut_global": "a_verifier", "parametres": "x"}):
            with self.assertRaises(donnees.ErreurDonnees) as e: donnees.lire(self.ecrire(contenu))
            self.assertNotIn("json", str(e.exception).lower().replace("fichier_illisible", ""))
        with self.assertRaises(donnees.ErreurDonnees): donnees.lire(os.path.join(self.tmp, "absent.json"))

    def test_une_donnee_sans_source_ou_en_double_ou_sans_valeur_est_refusee(self):
        ok = {"id": "a.b", "libelle": "x", "valeur": "1", "unite": "pour cent", "source": "Loi X", "statut": "a_verifier"}
        base = lambda *p: {"statut_global": "a_verifier", "parametres": list(p)}
        donnees.lire(self.ecrire(base(ok)))
        for mauvais in (base(dict(ok, source="")), base(dict(ok, source="   ")), base(ok, ok), base(dict(ok, statut="invente")), base(dict(ok, valeur=None))):
            with self.assertRaises(donnees.ErreurDonnees): donnees.lire(self.ecrire(mauvais))
        donnees.lire(self.ecrire(base(dict(ok, valeur=None, statut="a_saisir"))))         # à saisir : pas de valeur, c'est voulu

    def test_booleen_exige_un_vrai_booleen(self):
        with self.assertRaises(donnees.ErreurDonnees): donnees.booleen(self.d, "ifd.taux_benefice")


class AucuneConstante(unittest.TestCase):
    """Aucune constante fiscale dans le programme : tout vient du fichier de données ou d'une saisie."""
    def fichiers(self):
        return [os.path.join(ROOT, "app", "fin_annee", "impot", n) for n in ("calcul.py", "service.py", "donnees.py", "__init__.py")] + [os.path.join(ROOT, "app", "templates", "fin_annee_impot.html")]

    def test_aucun_taux_ni_coefficient_fiscal_ecrit_dans_le_code_ou_la_page(self):
        for f in self.fichiers():
            t = lire(f)
            for motif in (r"(?<![\d.,])8[.,]5(?![\d])", r"0[.,]085", r"108[.,]5", r"7[.,]83", r"(?<![\d.,])100[ '’]?000(?![\d])", r"Decimal\(\s*[\"']\d+[.,]\d"):
                self.assertIsNone(re.search(motif, t), "%s : %s" % (os.path.basename(f), motif))

    def test_le_calcul_ne_lit_ni_fichier_ni_base_ni_environnement(self):
        t = lire(os.path.join(ROOT, "app", "fin_annee", "impot", "calcul.py"))
        for interdit in ("import os", "sqlite3", "open(", "environ", "json", "import sys"): self.assertNotIn(interdit, t, interdit)

    def test_le_taux_de_geneve_n_est_nulle_part_dans_les_fichiers_de_donnees_du_projet(self):
        d = donnees.lire(); self.assertIsNone(d["parametres"]["ge.taux_benefice"]["valeur"]); self.assertIsNone(d["parametres"]["ge.taux_capital"]["valeur"])


# ------------------------------------------------------------------------------------------------------------------------------------------ calcul pur
class CalculPur(unittest.TestCase):
    """Montants en centimes ; chaque cas est écrit et calculé à la main (taux de TEST : 8,5 % fédéral comme dans le fichier, d'autres valeurs pour avoir des résultats ronds)."""

    def test_federal_seul_formule_du_plan_B_x_8_5_sur_108_5(self):
        r = estimer(avant_impot=chf(108500))          # N = 108 500 / 1,085 = 100 000 ; IFD = 8 500
        self.assertEqual((r["benefice_imposable"], r["ifd"], r["impot_benefice_cantonal"], r["impot_capital"], r["impot_total"]), (chf(100000), chf(8500), 0, 0, chf(8500)))

    def test_federal_arrondi_au_centime_7_83_pour_cent(self):
        r = estimer(avant_impot=chf(100))             # 100 × 8,5 / 108,5 = 7,8341… -> 7,83
        self.assertEqual(r["ifd"], 783); self.assertEqual(r["impot_total"], 783)

    def test_federal_plus_canton_a_taux_saisi_base_apres_impot(self):
        r = estimer(avant_impot=chf(120000), taux_benefice="11.5")          # N = 120 000 / (1 + 0,085 + 0,115) = 100 000 ; IFD 8 500 ; canton 11 500
        self.assertEqual((r["benefice_imposable"], r["ifd"], r["impot_benefice_cantonal"], r["impot_total"]), (chf(100000), chf(8500), chf(11500), chf(20000)))
        self.assertEqual(r["base_cantonale"], chf(100000)); self.assertEqual(r["base"], "apres_impot")

    def test_impots_non_deductibles_le_taux_s_applique_au_benefice_entier(self):
        r = estimer(avant_impot=chf(120000), taux_benefice="11.5", ifd_deductible=False)          # 8,5 % et 11,5 % de 120 000
        self.assertEqual((r["ifd"], r["impot_benefice_cantonal"], r["benefice_imposable"]), (chf(10200), chf(13800), chf(120000)))

    def test_base_avant_impot_le_taux_de_geneve_s_applique_avant_sa_propre_deduction(self):
        r = estimer(avant_impot=chf(110000), taux_ifd="10", taux_benefice="10", base="avant_impot")        # canton = 10 % × 110 000 = 11 000 ; N fédéral = (110 000 − 11 000) / 1,1 = 90 000 ; IFD = 9 000
        self.assertEqual((r["impot_benefice_cantonal"], r["benefice_imposable"], r["ifd"], r["base_cantonale"]), (chf(11000), chf(90000), chf(9000), chf(110000)))

    def test_impot_sur_le_capital_par_mille_et_deduction(self):
        r = estimer(avant_impot=chf(120200), taux_benefice="11.5", taux_capital="0.5", capital_propre=chf(400000))          # capital 400 000 × 0,5 ‰ = 200 ; Y0 = 120 200 − 200 = 120 000 -> 8 500 + 11 500
        self.assertEqual((r["impot_capital"], r["ifd"], r["impot_benefice_cantonal"], r["impot_total"], r["deduction_capital"]), (chf(200), chf(8500), chf(11500), chf(20200), chf(200)))

    def test_impot_sur_le_capital_non_deductible(self):
        r = estimer(avant_impot=chf(120000), taux_benefice="11.5", taux_capital="0.5", capital_propre=chf(400000), capital_deductible=False)
        self.assertEqual((r["deduction_capital"], r["ifd"], r["impot_benefice_cantonal"], r["impot_total"]), (0, chf(8500), chf(11500), chf(20200)))          # N = 120 000 / 1,2 = 100 000 ; + capital 200

    def test_capital_du_a_meme_sans_benefice(self):
        r = estimer(avant_impot=0, taux_benefice="11.5", taux_capital="1", capital_propre=chf(300000))          # capital 300 000 × 1 ‰ = 300 ; aucun impôt sur le bénéfice
        self.assertEqual((r["impot_capital"], r["ifd"], r["impot_benefice_cantonal"], r["impot_total"]), (chf(300), 0, 0, chf(300)))

    def test_perte_reportee_deduite_avant_les_impots(self):
        r = estimer(avant_impot=chf(170000), perte_reportee=chf(50000), taux_benefice="11.5")          # 170 000 − 50 000 = 120 000 -> 20 000
        self.assertEqual((r["benefice_imposable"], r["impot_total"]), (chf(100000), chf(20000)))
        r = estimer(avant_impot=chf(40000), perte_reportee=chf(50000), taux_benefice="11.5")          # la perte dépasse le bénéfice : 0, jamais négatif
        self.assertEqual((r["benefice_imposable"], r["ifd"], r["impot_benefice_cantonal"], r["impot_total"]), (0, 0, 0, 0))

    def test_benefice_negatif_donne_zero_jamais_un_impot_negatif_et_une_perte_a_reporter(self):
        r = estimer(avant_impot=-chf(50000), taux_benefice="11.5")
        self.assertEqual((r["ifd"], r["impot_benefice_cantonal"], r["impot_total"], r["benefice_imposable"]), (0, 0, 0, 0)); self.assertEqual(r["perte_fiscale"], chf(50000))
        r = estimer(avant_impot=-chf(50000), taux_benefice="11.5", taux_capital="1", capital_propre=chf(300000), base="avant_impot")
        self.assertEqual((r["impot_total"], r["perte_fiscale"]), (chf(300), chf(50000) + chf(300)))

    def test_corrections_fiscales_ajoutees_au_benefice(self):
        r = estimer(avant_impot=chf(100000), corrections=[("Amende fictive", chf(30000)), ("Déduction fictive", -chf(10000))], taux_benefice="11.5")          # 100 000 + 30 000 − 10 000 = 120 000
        self.assertEqual((r["apres_corrections"], r["total_corrections"], r["impot_total"]), (chf(120000), chf(20000), chf(20000))); self.assertEqual(len(r["corrections"]), 2)

    def test_taux_zero_donne_zero(self):
        r = estimer(avant_impot=chf(100000), taux_ifd="0", taux_benefice="0"); self.assertEqual(r["impot_total"], 0)

    def test_valeur_manquante_n_est_jamais_zero_pas_de_total(self):
        r = estimer(avant_impot=chf(108500), taux_benefice=None, taux_capital="0")
        self.assertFalse(r["calculable"]); self.assertEqual(r["manquants"], ["taux_benefice"]); self.assertNotIn("impot_total", r); self.assertNotIn("ifd", r)
        self.assertEqual(r["ifd_seul"], chf(8500))          # indicatif : fédéral seul, sans impôt de Genève
        r = estimer(avant_impot=chf(10000), taux_benefice="5", taux_capital=None); self.assertEqual(r["manquants"], ["taux_capital"])
        r = estimer(avant_impot=chf(10000), taux_benefice="5", taux_capital="1", capital_propre=None); self.assertEqual(r["manquants"], ["capital_propre"]); self.assertFalse(r["calculable"])
        r = estimer(avant_impot=chf(10000), taux_benefice=None, taux_capital=None, capital_propre=None); self.assertEqual(r["manquants"], ["taux_benefice", "taux_capital"])

    def test_taux_ou_montants_invalides_refuses_sans_valeur_dans_le_message(self):
        for kw in (dict(taux_benefice="100"), dict(taux_benefice="-1"), dict(taux_capital="100"), dict(taux_ifd="100"), dict(base="inconnue"), dict(avant_impot=1.5), dict(perte_reportee=-1)):
            with self.assertRaises(calcul.ErreurCalcul) as e: estimer(**kw)
            self.assertNotRegex(str(e.exception), r"\d{2,}")
        with self.assertRaises(calcul.ErreurCalcul): estimer(corrections=[("x", 1.5)])

    def test_reste_a_payer_et_credit(self):
        self.assertEqual(calcul.reste_a_payer(chf(20000), chf(5000)), dict(reste=chf(15000), credit=0))
        self.assertEqual(calcul.reste_a_payer(chf(20000), chf(20000)), dict(reste=0, credit=0))
        self.assertEqual(calcul.reste_a_payer(chf(20000), chf(25000)), dict(reste=0, credit=chf(5000)))

    def test_somme_des_impots_egale_le_total_et_la_formule_se_verifie_a_l_envers(self):
        r = estimer(avant_impot=chf(120000), taux_benefice="11.5")          # contrôle inverse : base imposable + impôts = bénéfice
        self.assertEqual(r["benefice_imposable"] + r["ifd"] + r["impot_benefice_cantonal"], chf(120000)); self.assertEqual(r["ifd"] + r["impot_benefice_cantonal"] + r["impot_capital"], r["impot_total"])


# ------------------------------------------------------------------------------------------------------------------------------------------ saisies (service) sur base jetable
class Reglages(t4.Base):
    def setUp(self): super().setUp(); schema.migrate(self.fin); cs.initialiser(self.fin)

    def test_lecture_des_taux_decimal_francais_ou_anglais(self):
        for texte, attendu in (("14.5", "14.5"), ("14,5 %", "14.5"), (" 1,25 ‰ ", "1.25"), ("0", "0"), ("99.9999", "99.9999")): self.assertEqual(str(imp.parse_taux(texte)), attendu, texte)
        for mauvais in ("", "abc", "-1", "100", "14.55555", "1e3", "14,5,5", None): self.assertIsNone(imp.parse_taux(mauvais), mauvais)

    def test_lecture_des_montants_en_centimes(self):
        for t, n in (("1250.50", 125050), ("1'250.5", 125050), ("1 250,50", 125050), ("300", 30000), ("0.05", 5), ("0", 0)): self.assertEqual(imp.centimes(t), n, t)
        for mauvais in ("", "-5", "abc", "1.234", "99999999999999", None): self.assertIsNone(imp.centimes(mauvais), mauvais)

    def test_enregistrer_remplacer_et_effacer_un_taux(self):
        self.assertEqual(imp.enregistrer(self.fin, ANNEE, "ge_taux_benefice", "11,5", "Avis de taxation fictif"), "ok")
        p = imp.parametres(self.fin, ANNEE)["ge_taux_benefice"]; self.assertEqual((p["valeur"], p["source"], p["repris"]), ("11.5", "Avis de taxation fictif", False))
        self.assertEqual(imp.enregistrer(self.fin, ANNEE, "ge_taux_benefice", "12"), "ok"); self.assertEqual(imp.parametres(self.fin, ANNEE)["ge_taux_benefice"]["valeur"], "12")
        self.assertTrue(imp.effacer(self.fin, ANNEE, "ge_taux_benefice")); self.assertNotIn("ge_taux_benefice", imp.parametres(self.fin, ANNEE)); self.assertFalse(imp.effacer(self.fin, ANNEE, "ge_taux_benefice"))

    def test_refus_en_clair_et_rien_enregistre(self):
        for cle, v in (("ge_taux_benefice", "100"), ("ge_taux_benefice", "abc"), ("ge_taux_capital", "-2"), ("ge_base", "n'importe quoi"), ("capital_impose", "-5"), ("perte_reportee", "x")): self.assertEqual(imp.enregistrer(self.fin, ANNEE, cle, v), "valeur_invalide", (cle, v))
        self.assertEqual(imp.enregistrer(self.fin, ANNEE, "ge_inconnu", "1"), "cle_inconnue"); self.assertEqual(imp.enregistrer(self.fin, ANNEE, "ge_taux_benefice", "5", "x" * 81), "source_invalide")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_impot_parametre"), [(0,)])

    def test_le_taux_saisi_une_annee_est_repris_les_annees_suivantes_pas_le_capital_ni_les_pertes(self):
        for cle, v in (("ge_taux_benefice", "11.5"), ("ge_taux_capital", "0.5"), ("ge_base", "avant_impot"), ("capital_impose", "400000"), ("perte_reportee", "5000")): self.assertEqual(imp.enregistrer(self.fin, 2025, cle, v, "avis 2025"), "ok")
        p = imp.parametres(self.fin, 2026); self.assertEqual(set(p), {"ge_taux_benefice", "ge_taux_capital", "ge_base"})
        self.assertTrue(all(x["repris"] and x["annee_saisie"] == 2025 for x in p.values()))
        self.assertEqual(imp.enregistrer(self.fin, 2026, "ge_taux_benefice", "12"), "ok"); p = imp.parametres(self.fin, 2026); self.assertEqual((p["ge_taux_benefice"]["valeur"], p["ge_taux_benefice"]["repris"]), ("12", False))
        self.assertEqual(imp.parametres(self.fin, 2024), {})          # jamais repris d'une année FUTURE

    def test_corrections_ajout_refus_et_suppression(self):
        self.assertEqual(imp.ajouter_correction(self.fin, ANNEE, "  Amende   fictive ", chf(300)), "ok"); self.assertEqual(imp.ajouter_correction(self.fin, ANNEE, "Déduction", -chf(50)), "ok")
        c = imp.corrections(self.fin, ANNEE); self.assertEqual([(x["libelle"], x["montant"]) for x in c], [("Amende fictive", chf(300)), ("Déduction", -chf(50))]); self.assertEqual(imp.corrections(self.fin, 2025), [])
        self.assertEqual(imp.ajouter_correction(self.fin, ANNEE, "", 5), "libelle_invalide"); self.assertEqual(imp.ajouter_correction(self.fin, ANNEE, "x" * 81, 5), "libelle_invalide")
        for mauvais in (0, 1.5, "5", 10 ** 12): self.assertEqual(imp.ajouter_correction(self.fin, ANNEE, "x", mauvais), "montant_invalide")
        self.assertFalse(imp.supprimer_correction(self.fin, 2025, c[0]["id"])); self.assertTrue(imp.supprimer_correction(self.fin, ANNEE, c[0]["id"])); self.assertEqual(len(imp.corrections(self.fin, ANNEE)), 1)

    def test_acomptes_saisis_ajout_refus_et_suppression(self):
        self.assertEqual(imp.ajouter_acompte(self.fin, ANNEE, "2026-03-15", chf(1200), "Acompte fictif"), "ok"); a = imp.acomptes(self.fin, ANNEE)
        self.assertEqual((a["total_saisi"], a["total_detecte"], a["total"], a["detectes"]), (chf(1200), 0, chf(1200), []))
        self.assertEqual(imp.ajouter_acompte(self.fin, ANNEE, "15.03.2026", 5, "x"), "date_invalide"); self.assertEqual(imp.ajouter_acompte(self.fin, ANNEE, "2026-03-15", 0, "x"), "montant_invalide")
        self.assertEqual(imp.ajouter_acompte(self.fin, ANNEE, "2026-03-15", 5, ""), "libelle_invalide")
        self.assertFalse(imp.supprimer_acompte(self.fin, 2025, a["saisis"][0]["id"])); self.assertTrue(imp.supprimer_acompte(self.fin, ANNEE, a["saisis"][0]["id"])); self.assertEqual(imp.acomptes(self.fin, ANNEE)["total"], 0)

    def test_journal_codes_et_compteurs_seulement(self):
        imp.enregistrer(self.fin, ANNEE, "ge_taux_benefice", "11.5", "Source Secrète"); imp.ajouter_correction(self.fin, ANNEE, "Libellé Secret", 98765); imp.ajouter_acompte(self.fin, ANNEE, "2026-03-15", 4321, "Autre Secret")
        imp.effacer(self.fin, ANNEE, "ge_taux_benefice"); texte = " ".join(str(r) for r in self.sql("SELECT * FROM fin_journal"))
        for code in ("impot_parametre_enregistre", "correction_ajoutee", "acompte_ajoute", "impot_parametre_efface"): self.assertIn(code, texte)
        for marque in ("Secr", "11.5", "98765", "4321", "987.65"): self.assertNotIn(marque, texte)

    def test_schema_v6_aller_retour_et_depuis_v5(self):
        self.assertEqual(schema.version(self.fin), schema.VERSION); self.assertEqual(schema.VERSION, 12); self.assertTrue({"fin_impot_parametre", "fin_impot_correction", "fin_impot_acompte", "fin_impot_acompte_exclu"} <= set(schema.tables(self.fin)))
        schema.rollback(self.fin); self.assertEqual(schema.tables(self.fin), []); self.assertEqual(schema.migrate(self.fin), schema.VERSION)
        c = sqlite3.connect(self.fin)
        for t in ("fin_impot_acompte_exclu", "fin_impot_acompte", "fin_impot_correction", "fin_impot_parametre"): c.execute("DROP TABLE " + t)
        c.execute("UPDATE fin_meta SET value=5 WHERE key='schema_version'"); c.commit(); c.close()
        self.assertEqual(schema.migrate(self.fin), schema.VERSION); self.assertIn("fin_impot_correction", schema.tables(self.fin))

    def test_contraintes_de_base(self):
        c = sqlite3.connect(self.fin); c.execute("PRAGMA foreign_keys=ON"); T = "2026-11-18T10:00:00Z"
        for q in ("INSERT INTO fin_impot_parametre VALUES(2026,'cle_inconnue','1',NULL,'%s')" % T, "INSERT INTO fin_impot_parametre VALUES(1999,'ge_base','x',NULL,'%s')" % T,
                  "INSERT INTO fin_impot_correction(annee,libelle,montant,cree_le) VALUES(2026,'x',0,'%s')" % T, "INSERT INTO fin_impot_acompte(annee,date,montant,libelle,cree_le) VALUES(2026,'2026-01-01',0,'x','%s')" % T,
                  "INSERT INTO fin_impot_acompte_exclu VALUES(999,'%s')" % T):
            with self.assertRaises(sqlite3.IntegrityError, msg=q): c.execute(q)
        c.close()


# ------------------------------------------------------------------------------------------------------------------------------------------ scénario complet : grand livre F4 + impôt
class Scenario(SansBareme, t4.Base):          # BILLING-IMPOT-TAUX : chemin « sans barème » (taux d'avis inventés ou aucun taux), voir tests/fixtures_fin_annee_impot_taux.py
    """Le scénario du lot F4 (bénéfice avant impôt calculé à la main : 25 199,34 — voir tests/fixtures_fin_annee_f4.py) + taux de TEST : Genève 11,5 % sur le bénéfice, 0,5 ‰ sur le capital.
    Capital propre = soldes d'ouverture 2800 (20 000) + 2970 (30 000) = 50 000 ; impôt sur le capital = 50 000 × 0,5 ‰ = 25,00 ; acompte fictif de l'octobre F3 : 1 200,00.
    Y0 = 25 199,34 − 25,00 = 25 174,34 ; N = 25 174,34 / 1,2 = 20 978,6167 ; IFD = 8,5 % N = 1 783,18 ; Genève = 11,5 % N = 2 412,54 ; total = 1 783,18 + 2 412,54 + 25,00 = 4 220,72 ;
    reste à payer = 4 220,72 − 1 200,00 = 3 020,72 ; bénéfice après impôt = 25 199,34 − 4 220,72 = 20 978,62 (= N + 1 ; contrôle : N + impôts sur le bénéfice = Y0)."""
    def setUp(self):
        super().setUp(); self.prepare(); gl.regler_cout_horaire(self.fin, chf(90))
        gl.ajouter_echeance(self.fin, "Assurance RC fictive", "6300", "debit", chf(150), "2026-11-15", "mensuelle")
        self.avant_sans_taux = self.g()

    def taux(self, benefice="11.5", capital="0.5", base="apres_impot"):
        imp.enregistrer(self.fin, ANNEE, "ge_taux_benefice", benefice, "Avis de taxation fictif"); imp.enregistrer(self.fin, ANNEE, "ge_taux_capital", capital); imp.enregistrer(self.fin, ANNEE, "ge_base", base)

    def acompte(self):
        mid = self.sql("SELECT id FROM fin_mouvement WHERE ref_banque='F3-05'")[0][0]; self.assertEqual(cs.valider(self.fin, mid, "2208"), "ok"); return mid

    def test_sans_taux_saisi_aucun_total_et_rien_n_est_ajoute_au_bilan(self):
        i = self.avant_sans_taux["impot"]; self.assertFalse(i["calculable"]); self.assertFalse(i["reinjecte"]); self.assertEqual(i["a_ecrire"], 0)
        self.assertEqual(i["calcul"]["manquants"], ["taux_benefice", "taux_capital"]); self.assertNotIn("impot_total", i["calcul"]); self.assertEqual(i["avant_impot"], chf(25199.34))
        self.assertEqual(self.lignes(self.avant_sans_taux, "impot"), []); self.assertEqual(self.avant_sans_taux["etats"]["resultat"]["total"]["total"], chf(25199.34))
        self.assertEqual(i["calcul"]["ifd_seul"], 197414)          # indicatif : 25 199,34 × 8,5 / 108,5 = 1 974,14

    def test_estimation_calculee_a_la_main(self):
        self.taux(); self.acompte(); g = self.g(); i = g["impot"]; c = i["calcul"]
        self.assertTrue(i["calculable"]); self.assertEqual(i["avant_impot"], chf(25199.34)); self.assertEqual(c["capital_propre"], chf(50000)); self.assertEqual(i["capital_source"], "ouverture")
        self.assertEqual((c["ifd"], c["impot_benefice_cantonal"], c["impot_capital"], c["impot_total"]), (chf(1783.18), chf(2412.54), chf(25.00), chf(4220.72)))
        self.assertEqual(c["benefice_imposable"], chf(20978.62)); self.assertEqual(c["deduction_capital"], chf(25))

    def test_acompte_detecte_dans_les_mouvements_classes_en_2208(self):
        self.taux(); a0 = imp.acomptes(self.fin, ANNEE); self.assertEqual((a0["detectes"], a0["total"]), ([], 0))          # la proposition n'est pas encore validée : pas un acompte
        mid = self.acompte(); a = imp.acomptes(self.fin, ANNEE)
        self.assertEqual([(d["id"], d["date"], d["montant"], d["ecarte"]) for d in a["detectes"]], [(mid, "2026-10-07", chf(1200), False)]); self.assertEqual(a["total"], chf(1200))
        self.assertEqual(a["detectes"][0]["libelle"], "Administration fiscale cantonale")

    def test_reste_a_payer_et_reserve(self):
        self.taux(); self.acompte(); i = self.g()["impot"]
        self.assertEqual((i["acomptes"]["total"], i["reste"], i["credit"], i["reserve"]), (chf(1200), chf(3020.72), 0, chf(3020.72)))

    def test_acompte_ecarte_puis_repris(self):
        self.taux(); mid = self.acompte()
        self.assertTrue(imp.ecarter_acompte(self.fin, mid)); i = self.g()["impot"]; self.assertEqual((i["acomptes"]["total"], i["reste"]), (0, chf(4220.72))); self.assertTrue(i["acomptes"]["detectes"][0]["ecarte"])
        self.assertTrue(imp.reprendre_acompte(self.fin, mid)); self.assertEqual(self.g()["impot"]["acomptes"]["total"], chf(1200)); self.assertFalse(imp.reprendre_acompte(self.fin, mid))

    def test_seul_un_mouvement_classe_en_acompte_peut_etre_ecarte(self):
        autre = self.sql("SELECT id FROM fin_mouvement WHERE ref_banque='F3-01'")[0][0]; self.assertFalse(imp.ecarter_acompte(self.fin, autre)); self.assertFalse(imp.ecarter_acompte(self.fin, 99999))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_impot_acompte_exclu"), [(0,)])

    def test_un_acompte_ecarte_disparait_avec_son_releve(self):
        mid = self.acompte(); imp.ecarter_acompte(self.fin, mid); iid = self.sql("SELECT import_id FROM fin_mouvement WHERE id=?", (mid,))[0][0]
        self.assertEqual(releves.supprimer(self.fin, iid) > 0, True); self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_impot_acompte_exclu"), [(0,)])

    def test_acomptes_saisis_s_ajoutent_et_un_exces_devient_un_credit_jamais_un_reste_negatif(self):
        self.taux(); self.acompte(); imp.ajouter_acompte(self.fin, ANNEE, "2026-02-01", chf(1000), "Acompte saisi fictif"); i = self.g()["impot"]
        self.assertEqual((i["acomptes"]["total_detecte"], i["acomptes"]["total_saisi"], i["reste"]), (chf(1200), chf(1000), chf(2020.72)))
        imp.ajouter_acompte(self.fin, ANNEE, "2026-02-02", chf(5000), "Gros acompte fictif"); i = self.g()["impot"]          # 1 200 + 1 000 + 5 000 = 7 200 > 4 220,73
        self.assertEqual((i["reste"], i["credit"], i["reserve"]), (0, chf(7200) - chf(4220.72), 0))

    def test_le_taux_saisi_prime_sur_le_fichier_de_donnees(self):
        tmp = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, tmp, True); doc = donnees.lire()
        doc["parametres"] = list(doc["parametres"].values())
        for p in doc["parametres"]:
            if p["id"] == "ge.taux_benefice": p.update(valeur="9", statut="a_verifier", source="Barème fictif de test")
            if p["id"] == "ge.taux_capital": p.update(valeur="0", statut="a_verifier", source="Barème fictif de test")
        chemin = os.path.join(tmp, "d.json"); open(chemin, "w", encoding="utf-8").write(json.dumps(doc))
        e = imp.estimation(self.fin, ANNEE, chf(118500), {"2800": 0}, chemin_donnees=chemin)          # sans saisie : le fichier sert -> (118 500) / (1 + 0,085 + 0,09) = 100 851,06 -> IFD 8 572,34 ; canton 9 076,60
        self.assertEqual((e["taux_benefice"], e["calcul"]["impot_benefice_cantonal"]), (dict(valeur="9", origine="fichier"), chf(9076.60)))
        imp.enregistrer(self.fin, ANNEE, "ge_taux_benefice", "11.5"); imp.enregistrer(self.fin, ANNEE, "ge_taux_capital", "0")
        e = imp.estimation(self.fin, ANNEE, chf(120000), {"2800": 0}, chemin_donnees=chemin)          # la saisie prime : 11,5 % -> 11 500 et 8 500
        self.assertEqual(e["taux_benefice"], dict(valeur="11.5", origine="saisi")); self.assertEqual((e["calcul"]["ifd"], e["calcul"]["impot_benefice_cantonal"], e["calcul"]["impot_total"]), (chf(8500), chf(11500), chf(20000)))

    def test_taux_repris_de_l_annee_precedente_tant_que_le_nouvel_avis_n_est_pas_saisi(self):
        for cle, v in (("ge_taux_benefice", "11.5"), ("ge_taux_capital", "0.5")): imp.enregistrer(self.fin, 2025, cle, v)
        i = self.g()["impot"]; self.assertTrue(i["calculable"]); self.assertEqual(i["calcul"]["impot_total"], chf(4220.72)); self.assertTrue(i["parametres"]["ge_taux_benefice"]["repris"])

    def test_capital_impose_saisi_prime_sur_les_soldes_d_ouverture(self):
        self.taux(); imp.enregistrer(self.fin, ANNEE, "capital_impose", "100000"); i = self.g()["impot"]; c = i["calcul"]          # 100 000 × 0,5 ‰ = 50,00
        self.assertEqual((i["capital_source"], c["capital_propre"], c["impot_capital"]), ("saisi", chf(100000), chf(50)))
        y0 = chf(25199.34) - chf(50); self.assertEqual(c["benefice_imposable"], int(round(y0 / 1.2)))          # 25 149,34 / 1,2 = 20 957,78

    def test_sans_soldes_d_ouverture_le_capital_est_a_saisir_et_rien_n_est_compte(self):
        self.taux()
        c = sqlite3.connect(self.fin); c.execute("DELETE FROM fin_ouverture"); c.commit(); c.close(); i = self.g()["impot"]
        self.assertFalse(i["calculable"]); self.assertEqual(i["calcul"]["manquants"], ["capital_propre"]); self.assertFalse(i["reinjecte"])
        imp.enregistrer(self.fin, ANNEE, "ge_taux_capital", "0"); self.assertTrue(self.g()["impot"]["calculable"])          # taux capital 0 : le capital n'a plus besoin d'être connu
        self.assertEqual(self.g()["impot"]["calcul"]["impot_capital"], 0)

    def test_pertes_reportees_et_corrections(self):
        self.taux(); imp.enregistrer(self.fin, ANNEE, "perte_reportee", "5000"); c = self.g()["impot"]["calcul"]
        self.assertEqual((c["ifd"], c["impot_benefice_cantonal"], c["impot_total"]), (chf(1429.02), chf(1933.37), chf(3387.39)))          # Y0 = 20 174,34 ; N = 16 811,95
        imp.effacer(self.fin, ANNEE, "perte_reportee"); imp.ajouter_correction(self.fin, ANNEE, "Amende fictive", chf(1000)); c = self.g()["impot"]["calcul"]
        self.assertEqual((c["ifd"], c["impot_benefice_cantonal"], c["impot_total"]), (chf(1854.02), chf(2508.37), chf(4387.39)))          # Y0 = 26 174,34 ; N = 21 811,95

    def test_base_avant_impot_se_choisit(self):
        self.taux(base="avant_impot"); c = self.g()["impot"]["calcul"]; y0 = chf(25174.34)          # canton = 11,5 % × 25 174,34 = 2 895,05 ; N = (25 174,34 − 2 895,0491) / 1,085 = 20 533,91 ; IFD = 1 745,38
        self.assertEqual((c["impot_benefice_cantonal"], c["base"]), (chf(2895.05), "avant_impot")); self.assertEqual(c["ifd"], chf(1745.38))

    def test_ecriture_reinjectee_charge_8900_et_impots_courus_2300(self):
        self.taux(); self.acompte(); g = self.g(); e = self.lignes(g, "impot")
        self.assertEqual(len(e), 1); self.assertEqual((e[0].date, e[0].statut, e[0].lignes), ("2026-12-31", "prevu", (("8900", chf(4220.72), 0), ("2300", 0, chf(4220.72)))))
        self.assertTrue(g["impot"]["reinjecte"]); self.assertEqual(g["impot"]["a_ecrire"], chf(4220.72))

    def test_le_bilan_de_f4_reste_equilibre_apres_la_reserve_d_impot(self):
        self.taux(); self.acompte(); g = self.g(); b = g["etats"]["bilan"]; mo.equilibre(g["ecritures"])
        self.assertTrue(b["affiche"] and b["equilibre"]); self.assertFalse(g["bloquant"])
        for col in ("reel", "prevu", "total"): self.assertEqual(b["total_actif"][col], b["total_passif"][col], col)
        passif = {l["numero"] or "res": l for l in b["passif"]}
        self.assertEqual(passif["2300"]["total"], chf(4220.72)); self.assertEqual(passif["2300"]["prevu"], chf(4220.72)); self.assertEqual(passif["2208"]["total"], -chf(1200))          # acompte : dette en moins
        self.assertEqual(passif["res"]["total"], chf(20978.62)); self.assertIn("après impôt", passif["res"]["libelle"])
        self.assertEqual(passif["2300"]["total"] + passif["2208"]["total"], g["impot"]["reste"])          # dette d'impôt au bilan = reste à payer

    def test_le_bilan_etait_equilibre_aussi_sans_impot_et_le_resultat_avant_impot_est_conserve(self):
        b0 = self.avant_sans_taux["etats"]["bilan"]; self.assertTrue(b0["equilibre"]); self.assertIn("avant impôt", [l for l in b0["passif"] if l.get("resultat")][0]["libelle"])
        self.taux(); g = self.g(); self.assertEqual(g["impot"]["avant"], dict(reel=chf(17706), prevu=chf(7493.34), total=chf(25199.34)))
        self.assertEqual(g["etats"]["resultat"]["total"]["total"], chf(25199.34) - chf(4220.72))
        self.assertEqual(sum(l["total"] for gr in g["etats"]["resultat"]["groupes"] for l in gr["lignes"] if l["numero"] == "8900"), -chf(4220.72))

    def test_une_charge_d_impot_deja_classee_en_8900_n_est_pas_comptee_deux_fois(self):
        self.taux(); mid = self.sql("SELECT id FROM fin_mouvement WHERE ref_banque='F3-10'")[0][0]; self.assertEqual(cs.valider(self.fin, mid, "8900"), "ok")          # papeterie 333,00 rangée par erreur en impôts
        g = self.g(); i = g["impot"]; self.assertEqual((i["charge_deja_comptee"], i["avant_impot"], i["a_ecrire"]), (chf(333), chf(25199.34), chf(4220.72) - chf(333)))
        self.assertEqual(sum(l["total"] for gr in g["etats"]["resultat"]["groupes"] for l in gr["lignes"] if l["numero"] == "8900"), -chf(4220.72)); self.assertTrue(g["etats"]["bilan"]["equilibre"])

    def test_effacer_les_taux_retire_la_reserve_du_bilan(self):
        self.taux(); self.assertEqual(len(self.lignes(self.g(), "impot")), 1)
        imp.effacer(self.fin, ANNEE, "ge_taux_benefice"); g = self.g(); self.assertEqual(self.lignes(g, "impot"), []); self.assertTrue(g["etats"]["bilan"]["equilibre"]); self.assertFalse(g["impot"]["reinjecte"])

    def test_perte_prevue_aucun_impot_sur_le_benefice_mais_l_impot_sur_le_capital_reste(self):
        self.taux()
        imp.ajouter_correction(self.fin, ANNEE, "Déduction fictive énorme", -chf(60000))          # bénéfice fiscal négatif
        g = self.g(); c = g["impot"]["calcul"]; self.assertEqual((c["ifd"], c["impot_benefice_cantonal"], c["impot_total"]), (0, 0, chf(25))); self.assertTrue(g["etats"]["bilan"]["equilibre"])

    def test_deux_calculs_successifs_donnent_exactement_le_meme_resultat(self):
        self.taux(); self.acompte(); a, b = self.g(), self.g(); self.assertEqual(a["ecritures"], b["ecritures"]); self.assertEqual(a["impot"]["calcul"], b["impot"]["calcul"])

    def test_un_fichier_de_donnees_illisible_refuse_le_calcul_sans_casser_le_grand_livre(self):
        self.taux()
        with mock.patch("app.fin_annee.impot.donnees.DONNEES", os.path.join(self.tmp, "absent.json")):
            g = self.g(); self.assertTrue(g["impot"]["erreur"]); self.assertFalse(g["impot"]["reinjecte"]); self.assertEqual(self.lignes(g, "impot"), []); self.assertTrue(g["etats"]["bilan"]["equilibre"])

    def test_la_base_de_facturation_n_est_pas_modifiee(self):
        self.taux(); self.acompte(); avant = self.sha(self.db); g = self.g(); export.classeur(g); imp.estimation(self.fin, ANNEE, 1, {}); self.assertEqual(self.sha(self.db), avant)

    def test_export_excel_indique_l_impot_estime_et_reste_equilibre(self):
        from openpyxl import load_workbook
        self.taux(); self.acompte(); wb = load_workbook(io.BytesIO(export.classeur(self.g()))); ws = wb["Compte de résultat"]
        textes = [str(c.value) for r in ws.iter_rows() for c in r if c.value is not None]
        self.assertIn("Résultat après impôt estimé", textes); self.assertIn("Résultat avant impôt sur le bénéfice", textes); self.assertTrue(any("après impôt estimé" in t for t in textes))
        self.assertTrue(any("8900" in t for t in textes))
        wb0 = load_workbook(io.BytesIO(export.classeur(self.avant_sans_taux))); t0 = [str(c.value) for r in wb0["Compte de résultat"].iter_rows() for c in r if c.value is not None]
        self.assertIn("Résultat avant impôt sur le bénéfice", t0); self.assertNotIn("Résultat après impôt estimé", t0)


# ------------------------------------------------------------------------------------------------------------------------------------------ écran
class Ecran(SansBareme, t4.Base):          # BILLING-IMPOT-TAUX : chemin « sans barème » (taux d'avis inventés ou aucun taux), voir tests/fixtures_fin_annee_impot_taux.py
    def setUp(self):
        super().setUp()
        self._sock = socket.socket.connect
        def refuse(*a, **k): raise AssertionError("accès réseau interdit")
        socket.socket.connect = refuse
        self.c = m.APP.test_client(); self.assertEqual(self.c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code, 302)
        self.patch = mock.patch("app.billing_rules.local_today", return_value=datetime.date(2026, 11, 18)); self.patch.start()

    def tearDown(self):
        self.patch.stop(); socket.socket.connect = self._sock; super().tearDown()

    def txt(self, r): return html.unescape(r.get_data(as_text=True))
    def page(self, annee=2026): return self.txt(self.c.get("/fin-annee/impot?annee=%d" % annee))
    def post(self, u, **d): return self.c.post(u, data=dict(d, annee="2026"), follow_redirects=True)
    def depose(self):
        self.c.post("/fin-annee/releves/compte", data={"iban": fx.IBAN_ESPACES})
        self.c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(f3.camt_f3()), "r.xml")}, content_type="multipart/form-data"); self.post("/fin-annee/comptes/classer")
        for n, v in f4.OUVERTURE.items(): self.post("/fin-annee/grand-livre/ouverture", compte=n, montant="%d.%02d" % (v // 100, v % 100))
        self.post("/fin-annee/grand-livre/cout-horaire", cout="90"); self.post("/fin-annee/grand-livre/echeance", libelle="Assurance RC fictive", compte="6300", sens="debit", montant="150", premiere="2026-11-15", periodicite="mensuelle")
    def saisir_taux(self, **kw):
        d = dict(taux_benefice="11.5", taux_capital="0.5", base="apres_impot", source="Avis de taxation fictif"); d.update(kw); return self.post("/fin-annee/impot/taux", **d)

    URLS_POST = ("/fin-annee/impot/taux", "/fin-annee/impot/parametre", "/fin-annee/impot/parametre/effacer", "/fin-annee/impot/correction", "/fin-annee/impot/correction/1/supprimer", "/fin-annee/impot/acompte",
                 "/fin-annee/impot/acompte/1/supprimer", "/fin-annee/impot/acompte/ecarter", "/fin-annee/impot/acompte/reprendre")

    def test_drapeau_eteint_404_meme_hors_connexion_et_rien_cree(self):
        os.environ.pop("FIN_ANNEE_ENABLED", None); anon = m.APP.test_client()
        self.assertEqual((self.c.get("/fin-annee/impot").status_code, anon.get("/fin-annee/impot").status_code), (404, 404))
        for u in self.URLS_POST: self.assertEqual((self.c.post(u).status_code, anon.post(u).status_code), (404, 404), u)
        self.assertFalse(os.path.exists(self.fin))

    def test_garde_d_acces_et_methodes(self):
        anon = m.APP.test_client(); self.assertEqual(anon.get("/fin-annee/impot").status_code, 302)
        for u in self.URLS_POST: self.assertEqual(anon.post(u).status_code, 302, u); self.assertEqual(self.c.get(u).status_code, 405, u)
        self.assertEqual(self.c.post("/fin-annee/impot").status_code, 405)

    def test_page_sans_taux_dit_ce_qui_manque_et_ne_plante_pas(self):
        t = self.page(); self.assertIn("Estimation, à confirmer par votre fiduciaire", t); self.assertIn("Taux d'impôt de Genève sur le bénéfice non saisi", t); self.assertIn("à calculer", t)
        self.assertNotIn("Traceback", t); self.assertIn('id="impotBandeau"', t)

    def test_page_complete_chiffres_marques_S_ou_E_et_phrase_claire(self):
        self.depose(); self.saisir_taux(); mid = self.sql("SELECT id FROM fin_mouvement WHERE ref_banque='F3-05'")[0][0]; self.post("/fin-annee/comptes/valider", mouvement_id=str(mid), compte="2208")
        t = self.page(); n = chiffres(t)
        for attendu in ("4220.72", "3020.72", "1200.00", "1783.18", "2412.54", "25.00", "25199.34", "20978.62"): self.assertIn(attendu, n, attendu)
        self.assertIn("[S]", t); self.assertIn("[E]", t); self.assertIn("Estimation, à confirmer par votre fiduciaire", t); self.assertIn("garderenviron", chiffres(re.sub(r"<[^>]+>", "", t)).replace("CHF", ""))
        for ident in ("tableBenefice", "tableImpots", "tableReste"):
            tab = re.search(r'<table[^>]*id="%s".*?</table>' % ident, self.c.get("/fin-annee/impot?annee=2026").get_data(as_text=True), re.S).group(0)
            for ligne in re.findall(r"<tr>.*?</tr>", tab, re.S)[1:]:
                if re.search(r"\d{2}", re.sub(r"<[^>]+>", "", ligne)): self.assertRegex(ligne, r"\[[SE]\]", ident)
        self.assertIn("est compté dans le", t)

    def test_le_grand_livre_montre_l_impot_et_le_bilan_reste_equilibre(self):
        self.depose(); self.saisir_taux(); g = self.txt(self.c.get("/fin-annee/grand-livre?annee=2026")); n = chiffres(g)
        self.assertIn("est compté comme une estimation", g); self.assertIn("après impôt estimé", g); self.assertIn("Contrôle OK", g); self.assertIn("4220.72", n); self.assertIn("25199.34", n); self.assertIn("20978.62", n)
        self.assertNotIn("n'est pas encore compté", g)

    def test_le_grand_livre_sans_taux_renvoie_vers_la_page_impot(self):
        self.depose(); g = self.txt(self.c.get("/fin-annee/grand-livre?annee=2026")); self.assertIn("n'est pas encore compté", g); self.assertIn('href="/fin-annee/impot?annee=2026"', g)

    def test_taux_saisi_depuis_l_ecran_prime_et_est_conserve(self):
        self.depose(); r = self.saisir_taux(); self.assertIn("Taux enregistrés : bénéfice 11,5 % ; capital 0,5 ‰", self.txt(r))          # BILLING-IMPOT-TAUX : message en clair
        self.assertEqual(imp.parametres(self.fin, ANNEE)["ge_taux_benefice"]["valeur"], "11.5"); self.assertEqual(imp.parametres(self.fin, ANNEE)["ge_taux_benefice"]["source"], "Avis de taxation fictif")
        self.saisir_taux(taux_benefice="12", taux_capital="", base=""); self.assertEqual(imp.parametres(self.fin, ANNEE)["ge_taux_benefice"]["valeur"], "12"); self.assertEqual(imp.parametres(self.fin, ANNEE)["ge_taux_capital"]["valeur"], "0.5")
        self.assertIn('value="12"', self.c.get("/fin-annee/impot?annee=2026").get_data(as_text=True))

    def test_refus_en_clair_et_rien_enregistre(self):
        self.depose()
        t = self.txt(self.saisir_taux(taux_benefice="abc", taux_capital="")); self.assertIn("Réglage refusé", t); self.assertIn("Valeur invalide", t)
        t = self.txt(self.saisir_taux(taux_benefice="100", taux_capital="")); self.assertIn("Réglage refusé", t)
        t = self.txt(self.saisir_taux(taux_benefice="", taux_capital="", base="")); self.assertIn("Rien à enregistrer", t)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_impot_parametre"), [(0,)])
        self.assertIn("Valeur invalide", self.txt(self.post("/fin-annee/impot/parametre", cle="capital_impose", valeur="abc"))); self.assertIn("Réglage inconnu", self.txt(self.post("/fin-annee/impot/parametre", cle="zzz", valeur="1")))
        self.assertIn("Correction refusée", self.txt(self.post("/fin-annee/impot/correction", libelle="x", montant="0", sens="ajout"))); self.assertIn("Correction refusée", self.txt(self.post("/fin-annee/impot/correction", libelle="x", montant="5", sens="autre")))
        self.assertIn("Correction refusée", self.txt(self.post("/fin-annee/impot/correction", libelle="", montant="5", sens="ajout")))
        self.assertIn("Acompte refusé", self.txt(self.post("/fin-annee/impot/acompte", libelle="x", montant="abc", date="2026-03-01"))); self.assertIn("Acompte refusé", self.txt(self.post("/fin-annee/impot/acompte", libelle="x", montant="5", date="demain")))
        self.assertEqual(self.sql("SELECT (SELECT COUNT(*) FROM fin_impot_correction) + (SELECT COUNT(*) FROM fin_impot_acompte)"), [(0,)])

    def test_parcours_acompte_correction_capital_pertes_depuis_l_ecran(self):
        self.depose(); self.saisir_taux()
        self.assertIn("Acompte ajouté", self.txt(self.post("/fin-annee/impot/acompte", libelle="Acompte fictif", montant="1000", date="2026-02-10")))
        self.assertIn("Correction ajoutée", self.txt(self.post("/fin-annee/impot/correction", libelle="Amende fictive", montant="1000", sens="ajout")))
        self.assertIn("Réglage enregistré", self.txt(self.post("/fin-annee/impot/parametre", cle="perte_reportee", valeur="5000")))
        t = self.page(); n = chiffres(t); self.assertIn("Acompte fictif", t); self.assertIn("Amende fictive", t)
        # Y0 = 25 199,34 + 1 000 − 25,00 − 5 000 = 21 174,34 ; N = 17 645,28 ; IFD 1 499,85 ; Genève 2 029,21 ; capital 25 -> 3 554,06
        self.assertIn("3554.06", n); self.assertIn("1000.00", n)
        a = self.sql("SELECT id FROM fin_impot_acompte")[0][0]; c = self.sql("SELECT id FROM fin_impot_correction")[0][0]
        self.assertIn("Acompte supprimé", self.txt(self.post("/fin-annee/impot/acompte/%d/supprimer" % a))); self.assertIn("Correction supprimée", self.txt(self.post("/fin-annee/impot/correction/%d/supprimer" % c)))
        self.assertIn("Réglage effacé", self.txt(self.post("/fin-annee/impot/parametre/effacer", cle="perte_reportee"))); self.assertIn("4220.72", chiffres(self.page()))

    def test_ecarter_et_reprendre_un_acompte_depuis_l_ecran(self):
        self.depose(); self.saisir_taux(); mid = self.sql("SELECT id FROM fin_mouvement WHERE ref_banque='F3-05'")[0][0]; self.post("/fin-annee/comptes/valider", mouvement_id=str(mid), compte="2208")
        self.assertIn("Ne concerne pas cet exercice", self.page()); self.assertIn("n'est plus compté", self.txt(self.post("/fin-annee/impot/acompte/ecarter", mouvement_id=str(mid))))
        self.assertIn("écarté", self.page()); self.assertIn("de nouveau compté", self.txt(self.post("/fin-annee/impot/acompte/reprendre", mouvement_id=str(mid))))
        self.assertIn("Ce mouvement n'est pas classé", self.txt(self.post("/fin-annee/impot/acompte/ecarter", mouvement_id="999999")))

    def test_annee_invalide_retombe_sur_l_annee_du_jour(self):
        self.assertIn("Impôt estimé 2026", self.txt(self.c.get("/fin-annee/impot?annee=abc"))); self.assertIn("Impôt estimé 2026", self.txt(self.c.get("/fin-annee/impot?annee=1500")))
        self.assertIn("Impôt estimé 2025", self.txt(self.c.get("/fin-annee/impot?annee=2025")))

    def test_fichier_de_donnees_illisible_message_clair(self):
        with mock.patch("app.fin_annee.impot.donnees.DONNEES", os.path.join(self.tmp, "absent.json")):
            t = self.page(); self.assertIn("Calcul refusé", t); self.assertNotIn("Traceback", t)

    def test_base_indisponible_message_clair_sans_planter(self):
        with mock.patch("app.fin_annee.grandlivre.service.construire", side_effect=sqlite3.OperationalError("x")): self.assertIn("Impossible de lire", self.page())
        with mock.patch("app.fin_annee.grandlivre.service.construire", side_effect=mo.ErreurComptable("ecriture_desequilibree")): t = self.page(); self.assertIn("Contrôle bloquant", t); self.assertNotIn("ecriture_desequilibree", t)

    def test_donnees_fiscales_affichees_avec_source_et_statut_a_verifier(self):
        t = self.page(); self.assertIn("LIFD", t); self.assertIn("à vérifier", t); self.assertIn("pas encore été relues par la fiduciaire", t); self.assertIn("À faire confirmer par votre fiduciaire", t)
        self.assertIn("à saisir", t)

    def test_langage_simple_sans_jargon_technique(self):
        self.depose(); self.saisir_taux(); t = self.page()
        for jargon in ("fin_impot", "fin_ouverture", "Traceback", "None", "sqlite", "ErreurCalcul", "ErreurDonnees", "manquants", "ge_taux", "{{", "{%", "undefined"): self.assertNotIn(jargon, t, jargon)

    def test_page_sans_ressource_externe(self):
        h = self.c.get("/fin-annee/impot").get_data(as_text=True); self.assertNotRegex(h, r'(?:src|href)="https?://'); self.assertNotIn("@import", h)

    def test_navigation_impot_present_sur_les_autres_ecrans(self):
        for u in ("/fin-annee", "/fin-annee/paiements", "/fin-annee/comptes", "/fin-annee/grand-livre", "/fin-annee/impot"): self.assertIn('href="/fin-annee/impot"', self.c.get(u).get_data(as_text=True), u)
        self.assertIn('aria-current="page">Impôt', self.c.get("/fin-annee/impot").get_data(as_text=True))

    def test_journal_et_audit_sans_aucune_donnee(self):
        self.depose(); self.saisir_taux(source="Source Secrète Fictive"); self.post("/fin-annee/impot/acompte", libelle="Libellé Secret Fictif", montant="987.65", date="2026-03-01")
        self.post("/fin-annee/impot/correction", libelle="Autre Secret Fictif", montant="4321", sens="ajout"); self.c.get("/fin-annee/impot"); self.c.get("/fin-annee/grand-livre")
        tout = " ".join(str(r) for r in self.sql("SELECT * FROM fin_journal")); audit = " ".join(str(r) for r in self.sql("SELECT * FROM audit", base=self.db))
        for marque in ("Secret", "Secrète", "987.65", "98765", "4321", "11.5", "Dupont", "Swisscom", fx.IBAN): self.assertNotIn(marque, tout); self.assertNotIn(marque, audit)
        for code in ("impot_ouvert", "impot_parametre_enregistre", "acompte_ajoute", "correction_ajoutee"): self.assertIn(code, tout)
        self.assertNotIn("fin_annee", audit)

    def test_lecture_seule_de_la_base_de_facturation_octet_pour_octet(self):
        self.depose(); self.saisir_taux(); avant = self.sha(self.db); self.page(); self.c.get("/fin-annee/grand-livre"); self.c.get("/fin-annee/grand-livre/export.xlsx")
        self.post("/fin-annee/impot/acompte", libelle="x", montant="5", date="2026-03-01"); self.assertEqual(self.sha(self.db), avant)


class StatiqueReseau(unittest.TestCase):
    def test_le_paquet_impot_n_importe_aucun_module_reseau_et_n_ouvre_pas_la_facturation(self):
        for nom in ("calcul.py", "service.py", "donnees.py"):
            t = lire(os.path.join(ROOT, "app", "fin_annee", "impot", nom))
            for interdit in ("import socket", "import urllib", "import http", "import requests", "import smtplib", "subprocess", "os.system", "billing"): self.assertNotIn(interdit, t, "%s : %s" % (nom, interdit))


if __name__ == "__main__":
    unittest.main()
