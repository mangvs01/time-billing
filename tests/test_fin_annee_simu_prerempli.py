"""BILL-SIMU-PREREMPLI — « Et si ? » : fiches préremplies avec des estimations tirées des documents (demande du propriétaire, 02/12/2026 : « pré-rempli les données, tu peux les
retrouver sur les documents, fiches de salaires, et/ou taux marginal d'impôt etc.. estime »).

Grands livres 2025 ENTIÈREMENT INVENTÉS (PDF fabriqués en mémoire), bases jetables, aucun réseau. Les valeurs attendues sont calculées À LA MAIN (commentaires).

Grand livre A (la fiduciaire sépare les parts retenues par des écritures de clôture portées au compte des salaires) :
  5000 Salaires : salaires nets payés 2 × 45 000 ; « Charges sociales » 6 400 ; « Charges sociales LPP » 3 600 -> salaires bruts 100 000.
  5700 AVS/AI/APG/AC : décompte de la caisse 13 000 ; « Charges sociales » −6 400 -> 6 600 (part de la société).
  5710 Assurance-accidents : 1 000.     5750 Prévoyance professionnelle : 7 200 ; « Charges sociales LPP » −3 600 -> 3 600.
  -> part de la société = (6 600 + 1 000 + 3 600) ÷ 100 000 = 11,2 % (AVS 6,6 % · accidents 1,0 % · prévoyance 3,6 %) ;
     part retenue sur le salaire = (6 400 + 3 600) ÷ 100 000 = 10,0 % (AVS… 6,4 % · prévoyance 3,6 %).
Grand livre B (salaires passés bruts, aucune écriture de clôture) : 5000 = 100 000 ; 5700 = 6 600 ; 5710 = 1 000 ; 5750 = 4 000
  -> société (6 600 + 1 000 + 4 000) ÷ 100 000 = 11,6 % ; part salarié NON distinguée -> estimation générale 5,3 + 1,1 + 4,0 (prévoyance au taux de la société) = 10,4 %.
Sans grand livre : part de la société vide (« déposer le grand livre de l'an dernier ») ; part salarié = 5,3 + 1,1 = 6,4 % (sans prévoyance, dit).
Montant à sortir : bénéfice avant impôt arrondi aux 100 francs inférieurs (25 199,34 -> 25 100) ; aide « salaire de l'an dernier » = 100 000 + 11 200 = 111 200, plafonnée au bénéfice.
Run:  python -m unittest tests.test_fin_annee_simu_prerempli"""
import datetime, html, json, os, re, shutil, socket, sqlite3, tempfile, unittest
from decimal import Decimal
from unittest import mock

os.environ.setdefault("APP_PASSWORD", "mot-de-passe-de-test-123"); os.environ.setdefault("SECRET_KEY", "k" * 40); os.environ.setdefault("COOKIE_SECURE", "0")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), "simu-prerempli-boot.db"))
import app.app as m
from app.fin_annee import journal, schema
from app.fin_annee.anterieur import service as ant
from app.fin_annee.grandlivre import service as gl
from app.fin_annee.impot import donnees as dfisc, service as imp
from app.fin_annee.simulateur import estimations as es, fiches as fi, service as sv
from tests import fixtures_fin_annee as fx, fixtures_fin_annee_f3 as f3, fixtures_fin_annee_f4 as f4, fixtures_fin_annee_rc54 as f54
from tests import test_fin_annee_grandlivre as t4
from tests.fixtures_fin_annee_impot_taux import SansBareme

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ANNEE = 2026
AUJ = "2026-11-18"


def chf(n): return int(round(n * 100))
def chiffres(t): return re.sub("[’'   ]", "", t).replace(",", ".")
def lire(chemin):
    with open(chemin, encoding="utf-8") as f: return f.read()


# ------------------------------------------------------------------------------------------------------------------------------------------ grands livres 2025 inventés
GL_A = [   # (compte, libellé, solde à nouveau, [(date, C/P, libellé, débit, crédit)]) — centimes
    ("1020", "Banque fictive", 5000000, [("2025-06-25", "5000", "Salaire juin Personne Fictive", 0, 4500000), ("2025-12-20", "5000", "Salaire décembre Personne Fictive", 0, 4500000),
                                         ("2025-12-10", "5700", "Caisse compensation fictive 2025", 0, 1300000), ("2025-03-01", "5710", "Assureur fictif accidents 2025", 0, 100000),
                                         ("2025-12-15", "5750", "Caisse de pension fictive 2025", 0, 720000), ("2025-11-30", "3400", "Client Imaginaire SA paiement", 15000000, 0)]),
    ("3400", "Honoraires", 0, [("2025-11-30", "1020", "Client Imaginaire SA paiement", 0, 15000000)]),
    ("5000", "Salaires", 0, [("2025-06-25", "1020", "Salaire juin Personne Fictive", 4500000, 0), ("2025-12-20", "1020", "Salaire décembre Personne Fictive", 4500000, 0),
                             ("2025-12-31", "5700", "Charges sociales", 640000, 0), ("2025-12-31", "5750", "Charges sociales LPP", 360000, 0)]),
    ("5700", "Charges sociales AVS/AI/APG/AC", 0, [("2025-12-10", "1020", "Caisse compensation fictive 2025", 1300000, 0), ("2025-12-31", "5000", "Charges sociales", 0, 640000)]),
    ("5710", "Assurance-accidents", 0, [("2025-03-01", "1020", "Assureur fictif accidents 2025", 100000, 0)]),
    ("5750", "Prévoyance professionnelle", 0, [("2025-12-15", "1020", "Caisse de pension fictive 2025", 720000, 0), ("2025-12-31", "5000", "Charges sociales LPP", 0, 360000)]),
]
GL_B = [
    ("1020", "Banque fictive", 5000000, [("2025-12-20", "5000", "Salaires 2025 Personne Fictive", 0, 10000000), ("2025-12-10", "5700", "Caisse compensation fictive", 0, 660000),
                                         ("2025-03-01", "5710", "Assureur fictif accidents", 0, 100000), ("2025-12-15", "5750", "Caisse de pension fictive", 0, 400000),
                                         ("2025-11-30", "3400", "Client Imaginaire SA paiement", 15000000, 0)]),
    ("3400", "Honoraires", 0, [("2025-11-30", "1020", "Client Imaginaire SA paiement", 0, 15000000)]),
    ("5000", "Salaires", 0, [("2025-12-20", "1020", "Salaires 2025 Personne Fictive", 10000000, 0)]),
    ("5700", "Charges sociales AVS/AI/APG/AC", 0, [("2025-12-10", "1020", "Caisse compensation fictive", 660000, 0)]),
    ("5710", "Assurance-accidents", 0, [("2025-03-01", "1020", "Assureur fictif accidents", 100000, 0)]),
    ("5750", "Prévoyance professionnelle", 0, [("2025-12-15", "1020", "Caisse de pension fictive", 400000, 0)]),
]


def pdf_gl(lignes, annee=2025):
    with mock.patch.object(f54, "GL_2025", lignes): return f54.pdf_grand_livre(annee)


DONNEES = sv.lire_donnees()


def ctx_faux(avant=chf(25199.34), jour=AUJ):
    return dict(annee=ANNEE, aujourd_hui=AUJ, date_defaut=jour, avant_impot=avant, val=lambda k: dfisc.decimal(DONNEES, k))


def an_a():
    """Résultat attendu de la lecture du grand livre A (écrit à la main, sans passer par la base) pour les tests du calcul pur."""
    return dict(ok=True, motif="", texte="", annee_doc=2025, genre="grand_livre", controle_ecart=False, salaires=chf(100000), employeur=dict(avs=chf(6600), accidents=chf(1000), prevoyance=chf(3600), autres=0),
                total_employeur=chf(11200), taux_employeur=Decimal("11.2"), detail=[("AVS…", chf(6600), Decimal("6.6")), ("Accidents", chf(1000), Decimal("1.0")), ("Prévoyance", chf(3600), Decimal("3.6"))],
                part_salarie=chf(10000), part_salarie_detail=[("AVS…", chf(6400), Decimal("6.4")), ("Prévoyance", chf(3600), Decimal("3.6"))], taux_salarie=Decimal("10.0"))


SANS = dict(ok=False, motif="aucun_document", texte=es.MOTIFS["aucun_document"], annee_doc=None, genre=None)


# ------------------------------------------------------------------------------------------------------------------------------------------ 1) fichier de données
class Donnees(unittest.TestCase):
    def test_estimations_generales_sourcees_a_verifier(self):
        p = sv.lire_donnees()["parametres"]
        attendu = {"cotisations.avs_ai_apg_salarie": "5.3", "cotisations.chomage_salarie": "1.1", "prive.taux_marginal_estimation": "30", "dividende.quote_part_imposee": "70", "dividende.participation_minimale": "10"}
        for k, v in attendu.items():
            self.assertEqual(p[k]["valeur"], v, k); self.assertEqual(p[k]["statut"], "a_verifier", k); self.assertTrue(p[k]["source"].strip(), k)
        q = p["dividende.quote_part_imposee"]["source"]
        for x in ("LIPP", "art. 22 al. 2", "LIFD", "art. 20 al. 1bis", "RFFA", "1er janvier 2020", "10 %", "fortune privée", "fiduciaire"): self.assertIn(x, q)
        self.assertIn("avis de taxation", p["prive.taux_marginal_estimation"]["source"]); self.assertIn("pas un chiffre officiel", p["prive.taux_marginal_estimation"]["source"])

    def test_aucune_constante_dans_le_code(self):
        """Les taux 5,3 / 1,1 / 30 / 70 / 10 ne vivent que dans le fichier de données : le module d'estimation et les fiches ne les écrivent pas."""
        t = lire(os.path.join(ROOT, "app", "fin_annee", "simulateur", "estimations.py"))
        for interdit in ("5.3", "5,3", "1.1", "1,1", '"30"', '"70"', "70 %", "30 %", "10 %", "Decimal(30)", "Decimal(70)", "6.4", "6,4"): self.assertNotIn(interdit, t, interdit)
        t = lire(os.path.join(ROOT, "app", "fin_annee", "simulateur", "fiches.py"))
        for interdit in ('"70"', "70 %", "10 %", "Decimal(70)", "Decimal(10)"): self.assertNotIn(interdit, t, interdit)

    def test_module_sans_reseau_et_n_ecrit_que_le_taux_garde(self):
        t = lire(os.path.join(ROOT, "app", "fin_annee", "simulateur", "estimations.py"))
        for interdit in ("import socket", "import urllib", "import http", "import requests", "subprocess", "os.system", "timebilling"): self.assertNotIn(interdit, t)
        ecritures = re.findall(r"(?:INSERT INTO|UPDATE(?! SET)|DELETE FROM|DROP TABLE|ALTER TABLE|CREATE TABLE)\s+(\w+)", t)
        self.assertEqual(set(ecritures), {"fin_reglage"})


# ------------------------------------------------------------------------------------------------------------------------------------------ 2) propositions (calcul pur)
class Propositions(unittest.TestCase):
    def test_avec_grand_livre_cotisations_derivees_et_detail(self):
        p = es.propositions(ctx_faux(), an_a(), None)["champs"]; s = p["salaire_dividende"]
        self.assertEqual((s["cot_employeur"]["valeur"], s["cot_employe"]["valeur"]), ("11,2", "10"))
        self.assertEqual((s["cot_employeur"]["origine"], s["cot_employe"]["origine"]), ("document", "document"))
        self.assertIn("estimé d'après votre grand livre 2025 : 11,2 %", s["cot_employeur"]["phrase"].replace("Estimé", "estimé"))
        self.assertEqual(len(s["cot_employeur"]["detail"]), 3); self.assertIn("6’600.00, soit 6,6 % des salaires", s["cot_employeur"]["detail"][0])
        self.assertEqual(len(s["cot_employe"]["detail"]), 2)
        self.assertEqual(p["pilier3a"]["affilie"]["valeur"], "oui")                          # la société paie une caisse de pension

    def test_part_salarie_non_distinguee_estimation_generale_dite(self):
        an = dict(an_a(), part_salarie=None, part_salarie_detail=[], taux_salarie=None, employeur=dict(avs=chf(6600), accidents=chf(1000), prevoyance=chf(4000), autres=0), total_employeur=chf(11600), taux_employeur=Decimal("11.6"))
        s = es.propositions(ctx_faux(), an, None)["champs"]["salaire_dividende"]
        self.assertEqual(s["cot_employe"]["valeur"], "10,4"); self.assertEqual(s["cot_employe"]["origine"], "general")            # 5,3 + 1,1 + 4,0
        for x in ("ne distingue pas", "5,3 %", "1,1 %", "(4 %)", "= 10,4 %", "à vérifier"): self.assertIn(x, s["cot_employe"]["phrase"])
        self.assertIn("ne sépare pas les parts retenues", s["cot_employeur"]["phrase"])
        self.assertNotIn("ne sépare pas", es.propositions(ctx_faux(), an_a(), None)["champs"]["salaire_dividende"]["cot_employeur"]["phrase"])

    def test_sans_grand_livre_part_societe_vide_et_phrase_de_depot(self):
        r = es.propositions(ctx_faux(), SANS, None); s = r["champs"]["salaire_dividende"]
        self.assertNotIn("cot_employeur", s); v = r["vides"]["salaire_dividende"]["cot_employeur"]
        self.assertIn("déposer le grand livre de l'an dernier", v["texte"]); self.assertEqual(v["lien"], "/fin-annee/exercices-precedents")
        self.assertEqual(s["cot_employe"]["valeur"], "6,4"); self.assertIn("SANS la prévoyance professionnelle", s["cot_employe"]["phrase"])
        self.assertNotIn("affilie", r["champs"]["pilier3a"])

    def test_taux_marginal_general_puis_garde_partage_par_les_trois_fiches(self):
        c = es.propositions(ctx_faux(), SANS, None)["champs"]
        for f in ("lpp", "pilier3a", "salaire_dividende"):
            self.assertEqual(c[f]["taux_marginal"]["valeur"], "30"); self.assertIn("estimation générale", c[f]["taux_marginal"]["phrase"].lower()); self.assertIn("avis de taxation", c[f]["taux_marginal"]["phrase"])
        c = es.propositions(ctx_faux(), SANS, Decimal("31.5"))["champs"]
        for f in ("lpp", "pilier3a", "salaire_dividende"): self.assertEqual((c[f]["taux_marginal"]["valeur"], c[f]["taux_marginal"]["origine"]), ("31,5", "garde"))
        self.assertNotIn("taux_marginal", c["achat"])

    def test_quote_part_70_avec_sa_condition(self):
        s = es.propositions(ctx_faux(), SANS, None)["champs"]["salaire_dividende"]["quote_part"]
        self.assertEqual(s["valeur"], "70"); self.assertIn("au moins 10 %", s["condition"]); self.assertIn("fortune privée", s["condition"]); self.assertIn("fiduciaire", s["condition"])

    def test_montant_benefice_arrondi_aux_100_francs_inferieurs_et_aide_plafonnee(self):
        s = es.propositions(ctx_faux(), an_a(), None)["champs"]["salaire_dividende"]["montant"]
        self.assertEqual(s["valeur"], "25100")                                                     # 25 199,34 -> 25 100
        self.assertEqual(len(s["aides"]), 1); a = s["aides"][0]
        self.assertEqual(a["valeur"], "25100"); self.assertIn("100’000.00 brut", a["libelle"]); self.assertIn("111’200.00", a["libelle"]); self.assertIn("plafonné", a["libelle"])
        s = es.propositions(ctx_faux(avant=chf(200000.99)), an_a(), None)["champs"]["salaire_dividende"]["montant"]
        self.assertEqual((s["valeur"], s["aides"][0]["valeur"]), ("200000", "111200")); self.assertNotIn("plafonné", s["aides"][0]["libelle"])
        for avant in (chf(100), chf(99.99), chf(1234.56), chf(25199.34), chf(1e6 + 0.5)):       # jamais plus que le bénéfice avant impôt
            r = es.propositions(ctx_faux(avant=avant), an_a(), None); s = r["champs"]["salaire_dividende"].get("montant")
            if s:
                self.assertLessEqual(int(s["valeur"]) * 100, avant); self.assertEqual(int(s["valeur"]) % 100, 0)
                for a in s["aides"]: self.assertLessEqual(int(a["valeur"]) * 100, avant)
            else: self.assertLess(avant, chf(100)); self.assertIn("aucun montant proposé", r["vides"]["salaire_dividende"]["montant"]["texte"])
        r = es.propositions(ctx_faux(avant=-chf(500)), an_a(), None); self.assertNotIn("montant", r["champs"]["salaire_dividende"])

    def test_dates_proposees_lendemain_du_dernier_releve(self):
        c = es.propositions(ctx_faux(jour="2026-11-19"), SANS, None)["champs"]
        self.assertEqual((c["salaire_dividende"]["date"]["valeur"], c["achat"]["date_paiement"]["valeur"], c["lpp"]["date"]["valeur"]), ("2026-11-19",) * 3)
        self.assertIn("19.11.2026", c["salaire_dividende"]["date"]["phrase"])

    def test_condition_affichee_dans_les_avertissements_sans_bloquer(self):
        from tests.test_fin_annee_simulateur import faux
        p = dict(montant=chf(10000), cot_employeur="11.2", cot_employe="10", taux_marginal="30", quote_part="70")
        r = fi.salaire_dividende(p, faux()); self.assertTrue(r["calculable"]); self.assertTrue(any("au moins 10 %" in a for a in r["avertissements"]))
        r = fi.salaire_dividende(dict(p, quote_part="100"), faux()); self.assertFalse(any("au moins 10 %" in a for a in r["avertissements"]))


# ------------------------------------------------------------------------------------------------------------------------------------------ 3) lecture des documents déposés (base jetable)
class Lecture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(); self.fin = os.path.join(self.tmp, "fin-annee.db"); schema.migrate(self.fin)

    def tearDown(self): shutil.rmtree(self.tmp, ignore_errors=True)

    def test_grand_livre_a_parts_salarie_distinguees(self):
        self.assertTrue(ant.deposer(self.fin, pdf_gl(GL_A))["ok"])
        a = es.lire_an_dernier(self.fin, ANNEE)
        self.assertTrue(a["ok"], a); self.assertEqual((a["annee_doc"], a["genre"]), (2025, "grand_livre"))
        self.assertEqual(a["salaires"], chf(100000))
        self.assertEqual(a["employeur"], dict(avs=chf(6600), accidents=chf(1000), prevoyance=chf(3600), autres=0))
        self.assertEqual((a["total_employeur"], a["taux_employeur"]), (chf(11200), Decimal("11.2")))
        self.assertEqual([(m, t) for _, m, t in a["detail"]], [(chf(6600), Decimal("6.6")), (chf(1000), Decimal("1.0")), (chf(3600), Decimal("3.6"))])
        self.assertEqual((a["part_salarie"], a["taux_salarie"]), (chf(10000), Decimal("10.0")))
        self.assertEqual([(m, t) for _, m, t in a["part_salarie_detail"]], [(chf(6400), Decimal("6.4")), (chf(3600), Decimal("3.6"))])

    def test_grand_livre_b_part_salarie_non_distinguee(self):
        self.assertTrue(ant.deposer(self.fin, pdf_gl(GL_B))["ok"])
        a = es.lire_an_dernier(self.fin, ANNEE)
        self.assertEqual((a["salaires"], a["total_employeur"], a["taux_employeur"]), (chf(100000), chf(11600), Decimal("11.6")))
        self.assertIsNone(a["part_salarie"]); self.assertIsNone(a["taux_salarie"])
        s = es.propositions(ctx_faux(), a, None)["champs"]["salaire_dividende"]
        self.assertEqual((s["cot_employeur"]["valeur"], s["cot_employe"]["valeur"]), ("11,6", "10,4"))

    def test_aucun_document_ou_document_d_un_exercice_posterieur(self):
        self.assertEqual(es.lire_an_dernier(self.fin, ANNEE)["motif"], "aucun_document")
        self.assertTrue(ant.deposer(self.fin, pdf_gl(GL_A, annee=2026))["ok"])                  # grand livre de l'exercice simulé lui-même : pas « l'an dernier »
        self.assertEqual(es.lire_an_dernier(self.fin, ANNEE)["motif"], "aucun_document")
        self.assertTrue(es.lire_an_dernier(self.fin, 2027)["ok"])

    def test_le_plus_recent_gagne_et_le_grand_livre_avant_les_comptes_annuels(self):
        self.assertTrue(ant.deposer(self.fin, pdf_gl(GL_B, annee=2024))["ok"]); self.assertTrue(ant.deposer(self.fin, pdf_gl(GL_A))["ok"])
        self.assertEqual(es.lire_an_dernier(self.fin, ANNEE)["taux_employeur"], Decimal("11.2"))
        self.assertTrue(ant.deposer(self.fin, f54.pdf_comptes_annuels(2025))["ok"])                # mêmes années : le grand livre reste préféré
        self.assertEqual(es.lire_an_dernier(self.fin, ANNEE)["genre"], "grand_livre")

    def test_comptes_annuels_sans_detail_des_charges_de_personnel(self):
        self.assertTrue(ant.deposer(self.fin, f54.pdf_comptes_annuels(2025))["ok"])                # « Charges de personnel » en un seul poste
        a = es.lire_an_dernier(self.fin, ANNEE); self.assertEqual(a["motif"], "sans_detail"); self.assertFalse(a["ok"])
        r = es.propositions(ctx_faux(), a, None); self.assertNotIn("cot_employeur", r["champs"]["salaire_dividende"])
        self.assertIn("grand livre", r["vides"]["salaire_dividende"]["cot_employeur"]["texte"])

    def test_taux_garde_puis_oublie_journal_sans_le_taux(self):
        self.assertIsNone(es.taux_garde(self.fin))
        self.assertEqual(es.garder_taux(self.fin, "31,5"), "ok"); self.assertEqual(es.taux_garde(self.fin), Decimal("31.5"))
        self.assertEqual(es.garder_taux(self.fin, "150"), "taux_invalide"); self.assertEqual(es.garder_taux(self.fin, " "), "taux_vide"); self.assertEqual(es.taux_garde(self.fin), Decimal("31.5"))
        self.assertTrue(es.oublier_taux(self.fin)); self.assertIsNone(es.taux_garde(self.fin)); self.assertFalse(es.oublier_taux(self.fin))
        j = journal.lire(self.fin, 20); self.assertIn("simu_taux_garde", [a for _, a, _ in j]); self.assertIn("simu_taux_oublie", [a for _, a, _ in j])
        for _, a, n in j: self.assertNotIn("31", str(n))


# ------------------------------------------------------------------------------------------------------------------------------------------ 4) scénario fictif complet (F4-F6) et écran
class Ecran(SansBareme, t4.Base):
    def setUp(self):
        super().setUp(); self._sock = socket.socket.connect
        def refuse(*a, **k): raise AssertionError("accès réseau interdit")
        socket.socket.connect = refuse
        self.c = m.APP.test_client(); self.assertEqual(self.c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code, 302)
        self.patch = mock.patch("app.billing_rules.local_today", return_value=datetime.date(2026, 11, 18)); self.patch.start()
        self.prepare(); gl.regler_cout_horaire(self.fin, chf(90))
        gl.ajouter_echeance(self.fin, "Assurance RC fictive", "6300", "debit", chf(150), "2026-11-15", "mensuelle")
        imp.enregistrer(self.fin, ANNEE, "ge_taux_benefice", "11.5", "Avis de taxation fictif"); imp.enregistrer(self.fin, ANNEE, "ge_taux_capital", "0.5"); imp.enregistrer(self.fin, ANNEE, "ge_base", "apres_impot")
        os.environ["FIN_ANNEE_DB_PATH"] = self.fin

    def tearDown(self): self.patch.stop(); socket.socket.connect = self._sock; os.environ.pop("FIN_ANNEE_DB_PATH", None); super().tearDown()

    def txt(self, r): self.assertEqual(r.status_code, 200); return html.unescape(r.get_data(as_text=True))
    def page(self): return self.txt(self.c.get("/fin-annee/et-si?annee=2026"))
    def fiche(self, t, k): return re.search(r'<details class="etsi-fiche" id="fiche-%s".*?(?=<details class="etsi-fiche"|<h3 )' % k, t, re.S).group(0)
    def valeur(self, t, k, champ):
        m_ = re.search(r'id="%s_%s"[^>]*value="([^"]*)"' % (k, champ), t)
        if m_: return m_.group(1)
        s = re.search(r'<select id="%s_%s".*?</select>' % (k, champ), t, re.S).group(0); x = re.search(r'<option value="([^"]*)" selected', s); return x.group(1) if x else ""

    def test_fiche_preremplie_avec_provenance_et_detail(self):
        self.assertTrue(ant.deposer(self.fin, pdf_gl(GL_A))["ok"])
        ctx = sv.contexte(self.fin, self.db, ANNEE, AUJ); plafond = ctx["avant_impot"] // 10000 * 100
        t = self.page(); f = self.fiche(t, "salaire_dividende")
        self.assertEqual([self.valeur(t, "salaire_dividende", c) for c in ("montant", "cot_employeur", "cot_employe", "taux_marginal", "quote_part", "date")],
                         [str(plafond), "11,2", "10", "30", "70", ctx["date_defaut"]])
        self.assertEqual(f.count("Estimation, à confirmer par la fiduciaire"), 6)
        for x in ("Estimé d'après votre grand livre 2025 : 11,2 %", "Estimé d'après votre grand livre 2025 : 10 %", "Estimation générale pour Genève", "à remplacer par la ligne de votre avis de taxation",
                  "Condition :", "au moins 10 %", "Voir le détail", "Assurance-accidents : 1’000.00, soit 1 % des salaires", "Salaire de l'an dernier : 100’000.00 brut", "Garder ce taux pour les trois fiches"):
            self.assertIn(x, f, x)
        self.assertNotIn("Oublier mon taux gardé", f)
        for k in ("lpp", "pilier3a"): self.assertEqual(self.valeur(t, k, "taux_marginal"), "30")
        self.assertEqual(self.valeur(t, "pilier3a", "affilie"), "oui"); self.assertEqual(self.valeur(t, "achat", "date_paiement"), ctx["date_defaut"])
        self.assertEqual(self.valeur(t, "lpp", "lacune"), "")                                       # aucune estimation raisonnable : reste vide

    def test_sans_grand_livre_phrase_de_depot_et_lien(self):
        t = self.page(); f = self.fiche(t, "salaire_dividende")
        self.assertEqual(self.valeur(t, "salaire_dividende", "cot_employeur"), ""); self.assertIn("déposer le grand livre de l'an dernier", f)
        self.assertIn('<a href="/fin-annee/exercices-precedents">Déposer le grand livre de l\'an dernier</a>', f)
        self.assertEqual(self.valeur(t, "salaire_dividende", "cot_employe"), "6,4")

    def test_calcul_avec_les_valeurs_preremplies_telles_quelles(self):
        """Ce que la page propose, renvoyé tel quel, calcule sans rien de manquant. Salaire : montant 25 100, société 11,2 %, retenues 10 %, taux marginal 30 % :
        brut = 25 100 ÷ 1,112 = 22 571,94 ; retenues 10 % = 2 257,19 ; imposable 20 314,75 ; impôt 30 % = 6 094,43 ; net 14 220,32."""
        self.assertTrue(ant.deposer(self.fin, pdf_gl(GL_A))["ok"]); t = self.page()
        envoi = {c: self.valeur(t, "salaire_dividende", c) for c in ("montant", "cot_employeur", "cot_employe", "taux_marginal", "quote_part", "date")}
        envoi["montant"] = "25100"
        r = self.txt(self.c.post("/fin-annee/et-si", data=dict(envoi, annee="2026", fiche="salaire_dividende")))
        self.assertIn('id="etsiResultat"', r); self.assertNotIn("Pour un chiffre complet, il manque", r)
        c = chiffres(r)
        for x in ("22571.94", "2257.19", "6094.43", "14220.32"): self.assertIn(x, c, x)
        self.assertIn("Valeur proposée utilisée.", self.fiche(r, "salaire_dividende")); self.assertIn("au moins 10 %", r.split('id="etsiAvertissements"')[1])

    def test_valeur_saisie_prioritaire(self):
        """Saisie 15 % (et non 11,2 % proposé) : brut = 10 000 ÷ 1,15 = 8 695,65 — le calcul prend la saisie et la page le dit."""
        self.assertTrue(ant.deposer(self.fin, pdf_gl(GL_A))["ok"])
        r = self.txt(self.c.post("/fin-annee/et-si", data=dict(annee="2026", fiche="salaire_dividende", montant="10000", cot_employeur="15", cot_employe="6", taux_marginal="30", quote_part="70")))
        self.assertIn("8695.65", chiffres(r)); self.assertEqual(self.valeur(r, "salaire_dividende", "cot_employeur"), "15")
        f = self.fiche(r, "salaire_dividende"); self.assertIn("Vous avez saisi une autre valeur : c'est la vôtre qui compte.", f)
        r = self.txt(self.c.post("/fin-annee/et-si", data=dict(annee="2026", fiche="salaire_dividende", montant="10000", cot_employeur="")))   # champ vidé : pas réinventé
        self.assertEqual(self.valeur(r, "salaire_dividende", "cot_employeur"), ""); self.assertIn("Champ vidé : l'estimation n'est pas utilisée.", self.fiche(r, "salaire_dividende"))
        self.assertIn("Pour un chiffre complet, il manque", r)

    def test_aide_salaire_de_l_an_dernier_cliquable(self):
        self.assertTrue(ant.deposer(self.fin, pdf_gl(GL_A))["ok"]); t = self.page()
        b = re.search(r'<button type="submit" class="secondary etsi-aide" name="aide_montant" value="(\d+)">', t); self.assertIsNotNone(b)
        r = self.txt(self.c.post("/fin-annee/et-si", data=dict(annee="2026", fiche="salaire_dividende", montant="1000", cot_employeur="11,2", cot_employe="10", taux_marginal="30", quote_part="70", aide_montant=b.group(1))))
        self.assertEqual(self.valeur(r, "salaire_dividende", "montant"), b.group(1)); self.assertIn('id="etsiResultat"', r)
        self.assertNotIn('aide_montant', re.sub(r'<button[^>]*name="aide_montant"[^>]*>', "", r))

    def test_garder_son_taux_pour_les_trois_fiches_puis_l_oublier(self):
        r = self.txt(self.c.post("/fin-annee/et-si/mon-taux", data=dict(annee="2026", fiche="lpp", montant="20000", taux_marginal="33,5")))
        self.assertIn("Taux gardé", r); self.assertIn('id="etsiResultat"', r)
        t = self.page()
        for k in ("lpp", "pilier3a", "salaire_dividende"): self.assertEqual(self.valeur(t, k, "taux_marginal"), "33,5", k)
        self.assertIn("Votre taux, gardé pour les trois fiches", t); self.assertIn("Oublier mon taux gardé", t); self.assertIn('<span class="badge">Votre taux gardé</span>', self.fiche(t, "lpp"))
        r = self.txt(self.c.post("/fin-annee/et-si/mon-taux/oublier", data=dict(annee="2026", fiche="pilier3a", montant="6000", affilie="oui", taux_marginal="33,5")))
        self.assertIn("Taux oublié", r); self.assertEqual(self.valeur(r, "pilier3a", "taux_marginal"), "30")
        self.assertEqual(self.valeur(self.page(), "salaire_dividende", "taux_marginal"), "30")
        r = self.txt(self.c.post("/fin-annee/et-si/mon-taux", data=dict(annee="2026", fiche="lpp", taux_marginal="abc"))); self.assertIn("Taux invalide", r); self.assertIsNone(es.taux_garde(self.fin))

    def test_ouvrir_la_page_n_ecrit_rien(self):
        self.assertTrue(ant.deposer(self.fin, pdf_gl(GL_A))["ok"])
        def etat():
            c = sqlite3.connect(self.fin); out = {}
            for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'fin\\_%' ESCAPE '\\' AND name NOT IN ('fin_journal','fin_scenario')").fetchall(): out[t] = c.execute("SELECT * FROM %s" % t).fetchall()
            c.close(); return out
        self.page(); a = etat(); self.page(); self.c.post("/fin-annee/et-si", data=dict(annee="2026", fiche="salaire_dividende", montant="10000", aide_montant="20000")); self.assertEqual(etat(), a)

    def test_bouton_par_defaut_reste_calculer(self):
        """Entrée dans un champ = premier bouton du formulaire : c'est « Calculer » (caché), jamais l'aide ni « Garder ce taux »."""
        self.assertTrue(ant.deposer(self.fin, pdf_gl(GL_A))["ok"]); f = self.fiche(self.page(), "salaire_dividende")
        premier = re.search(r"<button[^>]*>", f.split('<form class="fields"')[1]).group(0)
        self.assertNotIn("name=", premier); self.assertNotIn("formaction", premier)


if __name__ == "__main__":
    unittest.main()
