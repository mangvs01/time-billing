"""BFA-F3 : plan comptable PME (données sourcées), import du plan de la fiduciaire (CSV), moteur de règles de catégorisation (copié d'Akin Finances), file « à valider »,
apprentissage par proposition de règle, comptes d'impôt/privé, écran « Plan comptable ». Données SYNTHÉTIQUES, bases jetables. Run:  python -m unittest tests.test_fin_annee_comptes"""
import hashlib, html, io, json, os, re, shutil, socket, sqlite3, tempfile, unittest
from datetime import date
from unittest import mock

os.environ.setdefault("APP_PASSWORD", "mot-de-passe-de-test-123"); os.environ.setdefault("SECRET_KEY", "k" * 40); os.environ.setdefault("COOKIE_SECURE", "0")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), "bfa-f3-boot.db"))
import app.app as m
from app.fin_annee import journal, schema
from app.fin_annee.importation import service as releves
from app.fin_annee.importation.modele import ErreurFormat
from app.fin_annee.paiements import service as pay
from app.fin_annee.comptabilite import categorisation as cat, plan, service as cs
from tests import fixtures_fin_annee as fx, fixtures_fin_annee_f2 as f2, fixtures_fin_annee_f3 as f3

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COMPTES = {n: cat.Compte(n, "c" + n, nat) for n, nat in (("1100", "actif"), ("2208", "passif"), ("3400", "produit"), ("5000", "charge"), ("6000", "charge"), ("6510", "charge"), ("6940", "charge"), ("2850", "passif"))}


def T(libelle="", contrepartie=None, montant=-1000, reference=None, i="1"):
    return cs.Mvt(i, libelle, contrepartie, reference, montant)


def R(**k):
    base = dict(id="r", priorite=10, type="mot_cle", motif="x", compte="6000"); base.update(k)
    return cat.regle_depuis_dict(base)


def ens(*regles, comptes=COMPTES):
    return cat.Regles(1, "0" * 64, dict(comptes), cat._trier(tuple(regles)))


class PlanDonnees(unittest.TestCase):
    def test_plan_pme_sourcee_numeros_uniques_et_statut(self):
        d = plan.lire_plan_pme()
        self.assertEqual(d["statut"], "a_verifier"); self.assertIn("Käfer", d["source"]); self.assertIn("959a", d["source"]); self.assertIn("INDICATIVE", d["avertissement"])
        nums = [c["numero"] for c in d["comptes"]]; self.assertEqual(len(nums), len(set(nums))); self.assertGreaterEqual(len(nums), 50)
        for c in d["comptes"]: self.assertEqual(c["classe"], int(c["numero"][0])); self.assertIn(c["nature"], cat.NATURES)
        classes = {c["classe"] for c in d["comptes"]}; self.assertEqual(classes, {1, 2, 3, 4, 5, 6, 8, 9})
        par = {c["numero"]: c for c in d["comptes"]}
        for n in ("1020", "1100", "1280", "2208", "2850", "5000", "5700", "6000", "6940", "8900"): self.assertIn(n, par)
        self.assertEqual(par["1100"]["nature"], "actif"); self.assertEqual(par["3400"]["nature"], "produit"); self.assertEqual(par["6000"]["nature"], "charge")

    def test_tva_due_utilisee_impot_prealable_non_utilise(self):
        # BILL-RC54-GL (superviseur, 01/12/2026) : société assujettie à la TVA -> 2200 « TVA due » utilisé (paiements à l'ESTV) ; 1170 (impôt préalable) reste non utilisé
        par = {c["numero"]: c for c in plan.lire_plan_pme()["comptes"]}
        self.assertEqual(par["2200"]["utilise"], 1); self.assertTrue(par["2200"]["note"].startswith("Société assujettie à la TVA"))
        self.assertEqual(par["1170"]["utilise"], 0)

    def test_les_regles_de_base_ne_ciblent_que_des_comptes_utilises_et_la_tva_due_seulement(self):
        regles = json.load(open(os.path.join(plan.DONNEES, "regles-societe.json"), encoding="utf-8"))
        self.assertTrue(regles["regles"]); cibles = {r["compte"] for r in regles["regles"]}
        self.assertNotIn("1170", cibles); self.assertIn("2200", cibles); par = {c["numero"]: c for c in plan.lire_plan_pme()["comptes"]}
        self.assertTrue(all(par[c]["utilise"] for c in cibles))

    def test_toutes_les_regles_de_base_se_chargent_et_pointent_un_compte_du_plan(self):
        comptes = {c["numero"]: cat.Compte(c["numero"], c["libelle"], c["nature"]) for c in plan.lire_plan_pme()["comptes"]}
        e = cat.charger_regles(open(cs.FICHIER_REGLES, "rb").read(), comptes); self.assertEqual(len(e.regles), 33); self.assertEqual(len(e.empreinte), 64)      # BILL-RC54 : 17 -> 29 règles de base ; BILL-RC54-GL : 33 (ESTV TVA en deux motifs, ESTV seule, impôt anticipé, IJM)

    def test_les_cas_qui_exigent_l_humain_sont_des_regles_a_confirmer(self):
        regles = {r["id"]: r for r in json.load(open(os.path.join(plan.DONNEES, "regles-societe.json"), encoding="utf-8"))["regles"]}
        for i, compte in (("b-salaire", "5000"), ("b-impot", "2208"), ("b-prive", "2850"), ("b-dividende", "2261"), ("b-prive-3e-pilier", "2850")):
            self.assertTrue(regles[i].get("a_confirmer"), i); self.assertEqual(regles[i]["compte"], compte)

    def test_plan_sans_source_refuse(self):
        d = tempfile.mkdtemp(); p = os.path.join(d, "p.json")
        try:
            for doc in ({"statut": "a_verifier", "comptes": [{"numero": "1020", "libelle": "x"}]}, {"source": "s", "statut": "bof", "comptes": []},
                        {"source": "s", "statut": "a_verifier", "comptes": [{"numero": "1020", "libelle": "x"}, {"numero": "1020", "libelle": "y"}]},
                        {"source": "s", "statut": "a_verifier", "comptes": [{"numero": "abc", "libelle": "x"}]}, {"source": "s", "statut": "a_verifier", "comptes": []}):
                with open(p, "w") as f: json.dump(doc, f)
                with self.assertRaises(ErreurFormat): plan.lire_plan_pme(p)
        finally: shutil.rmtree(d)


class CsvFiduciaire(unittest.TestCase):
    def test_lecture_nominale_trois_separateurs_et_deux_encodages(self):
        base = "Numéro;Libellé;PME\n1020;Banque;1020\n3400;Honoraires;\n"
        for sep in (";", ",", "\t"):
            for enc in ("utf-8-sig", "cp1252"):
                with self.subTest(sep=sep, enc=enc):
                    r = plan.lire_csv_fiduciaire(base.replace(";", sep).encode(enc)); self.assertEqual([(x["numero"], x["libelle"], x["pme"]) for x in r], [("1020", "Banque", "1020"), ("3400", "Honoraires", None)])

    def test_en_tetes_allemands_et_anglais_et_nature_par_classe(self):
        r = plan.lire_csv_fiduciaire(b"Konto;Bezeichnung\n1020;Bank\n6000;Miete\n2800;Kapital\n"); self.assertEqual([x["nature"] for x in r], ["actif", "charge", "passif"])
        self.assertEqual(plan.lire_csv_fiduciaire(b"Account;Name\n3400;Fees\n")[0]["nature"], "produit")

    def test_refus_avec_un_code_sans_contenu(self):
        cas = {b"": "fichier_vide", b"   \n": "fichier_vide", b"Numero;Libelle\n1020;x\n1020;y\n": "numero_en_double", b"Numero;Libelle\nabc;x\n": "numero_invalide", b"Numero;Libelle\n0123;x\n": "numero_invalide",
               b"Numero;Libelle\n1020;\n": "libelle_invalide", b"Numero;Autre\n1020;x\n": "colonne_absente", b"Numero;Numero;Libelle\n1;2;x\n": "colonne_ambigue", b"Numero;Libelle\n1020\n": "ligne_trop_courte",
               b"Numero;Libelle\n": "aucune_ligne", b"Numero Libelle\n1020 x\n": "entete_absent", b"Numero;Libelle\x00\n1020;x\n": "octets_nuls", b"Numero;Libelle;PME\n1020;x;zz\n": "numero_pme_invalide",
               b"Numero;Libelle\n1020;\xe9t\xe9\n": None}
        for octets, code in cas.items():
            with self.subTest(code=code):
                if code is None: plan.lire_csv_fiduciaire(octets); continue          # cp1252 accepte ces octets : pas un refus
                with self.assertRaises(ErreurFormat) as e: plan.lire_csv_fiduciaire(octets)
                self.assertEqual(str(e.exception), code)
        with self.assertRaises(ErreurFormat) as e: plan.lire_csv_fiduciaire(b"N;L\n" + b"1020;x\n" * (plan.LIGNES_MAX + 1))
        self.assertIn(str(e.exception), ("trop_de_lignes", "numero_en_double"))
        with self.assertRaises(ErreurFormat) as e: plan.lire_csv_fiduciaire(b"x" * (plan.TAILLE_MAX_CSV + 1))
        self.assertEqual(str(e.exception), "fichier_trop_volumineux")


class Moteur(unittest.TestCase):
    """Moteur de règles copié d'Akin : chaque type, sens, bornes, exceptions, priorité, confirmation, gros montant."""

    def test_types_de_regle(self):
        e = ens(R(id="a", type="mot_cle", motif="loyer", compte="6000"), R(id="b", type="marchand", motif="Swisscom (Suisse) SA", compte="6510", priorite=5),
                R(id="c", type="regex", motif=r"^prix du compte", compte="6940"), R(id="d", type="qr", motif="RF18*", compte="3400", sens="credit"))
        self.assertEqual(cat.appliquer_regles(e, T("Loyer octobre")).id, "a"); self.assertEqual(cat.appliquer_regles(e, T("x", "SWISSCOM  (Suisse) sa")).id, "b")
        self.assertEqual(cat.appliquer_regles(e, T("Prix du compte oct")).id, "c"); self.assertIsNone(cat.appliquer_regles(e, T("Le prix du compte")))      # ancre ^ champ par champ
        self.assertEqual(cat.appliquer_regles(e, T("z", reference="RF18ABC", montant=500)).id, "d"); self.assertIsNone(cat.appliquer_regles(e, T("z", reference="RF19ABC", montant=500)))
        self.assertIsNone(cat.appliquer_regles(e, T("Rien")))

    def test_marchand_est_exact_pas_une_sous_chaine(self):
        e = ens(R(type="marchand", motif="Swisscom", compte="6510")); self.assertIsNone(cat.appliquer_regles(e, T("Swisscom mobile"))); self.assertIsNotNone(cat.appliquer_regles(e, T("x", "swisscom")))

    def test_sens_bornes_et_exceptions(self):
        e = ens(R(motif="x", sens="debit", montant_min=1000, montant_max=5000, sauf=[{"type": "mot_cle", "motif": "retour"}]))
        self.assertIsNotNone(cat.appliquer_regles(e, T("x", montant=-1000))); self.assertIsNotNone(cat.appliquer_regles(e, T("x", montant=-5000)))
        self.assertIsNone(cat.appliquer_regles(e, T("x", montant=-999))); self.assertIsNone(cat.appliquer_regles(e, T("x", montant=-5001))); self.assertIsNone(cat.appliquer_regles(e, T("x", montant=2000)))
        self.assertIsNone(cat.appliquer_regles(e, T("x retour", montant=-2000))); self.assertIsNone(cat.appliquer_regles(ens(R(motif="x", active=False)), T("x")))

    def test_priorite_puis_type_puis_identifiant(self):
        e = ens(R(id="z", motif="x", compte="6510", priorite=20), R(id="a", motif="x", compte="6000", priorite=10), R(id="m", type="marchand", motif="x", compte="6940", priorite=10))
        self.assertEqual(cat.appliquer_regles(e, T("x")).id, "m")       # priorité 10 : le type « marchand » passe avant « mot_cle »

    def test_classe_seul_propose_ou_met_de_cote(self):
        e = ens(R(id="s", motif="loyer", compte="6000"), R(id="p", motif="salaire", compte="5000", a_confirmer=True))
        r = cat.categoriser([T("loyer", i="1"), T("salaire", i="2"), T("autre", i="3")], e)
        self.assertEqual((r[0].etat, r[0].categorie, r[0].source, r[0].regle), ("categorisee", "6000", "regle", "s"))
        self.assertEqual((r[1].etat, r[1].categorie, r[1].categorie_proposee, r[1].motif), ("a_valider", None, "5000", "confirmation_obligatoire"))      # propose, ne classe PAS
        self.assertEqual((r[2].etat, r[2].categorie_proposee, r[2].motif, r[2].priorite_file), ("a_valider", None, "aucune_regle", "examen"))

    def test_grosse_depense_jamais_classee_seule_mais_pas_les_encaissements_ni_les_petits(self):
        e = ens(R(id="l", motif="achat", compte="6000"), R(id="v", motif="vente", compte="3400"))
        r = cat.categoriser([T("achat", montant=-300000, i="1"), T("achat", montant=-299999, i="2"), T("vente", montant=900000, i="3")], e, 300000)
        self.assertEqual((r[0].etat, r[0].motif, r[0].categorie_proposee), ("a_valider", "grosse_depense", "6000")); self.assertEqual(r[1].etat, "categorisee"); self.assertEqual(r[2].etat, "categorisee")
        self.assertEqual(cat.categoriser([T("achat", montant=-9000000)], e, None)[0].etat, "categorisee")      # pas de seuil : classé

    def test_valider_corrige_ou_accepte_et_refuse_un_compte_inconnu(self):
        e = ens(R(id="p", motif="salaire", compte="5000", a_confirmer=True)); c = cat.categoriser([T("salaire")], e)[0]
        v = cat.valider(c, e); self.assertEqual((v.etat, v.categorie, v.source, v.categorie_proposee), ("validee", "5000", "humain", None))
        self.assertEqual(cat.valider(c, e, "2850").categorie, "2850")
        with self.assertRaises(ErreurFormat): cat.valider(c, e, "9999")
        with self.assertRaises(ErreurFormat): cat.valider(cat.categoriser([T("rien")], e)[0], e)                 # sans proposition ni choix

    def test_file_propositions_d_abord_puis_sans_proposition(self):
        e = ens(R(id="p", motif="salaire", compte="5000", a_confirmer=True))
        r = cat.categoriser([T("rien", i="2"), T("salaire", i="9"), T("salaire", i="1")], e)
        self.assertEqual([c.transaction for c in cat.file_a_valider(r)], ["1", "9", "2"])

    def test_proposer_regle_contrepartie_sinon_libelle_et_exige_une_validation(self):
        e = ens(R(id="p", motif="x", compte="5000", a_confirmer=True)); c = cat.categoriser([T("x", "Papeterie du Lac")], e)[0]
        with self.assertRaises(ErreurFormat): cat.proposer_regle(T("x", "Papeterie du Lac"), c, "n")
        v = cat.valider(c, e); p = cat.proposer_regle(T("x", "Papeterie du Lac"), v, "n"); self.assertEqual((p.type, p.motif, p.categorie, p.sens), ("marchand", "Papeterie du Lac", "5000", "debit"))
        self.assertEqual(cat.proposer_regle(T("Libellé seul", None, 500), v, "n").motif, "Libellé seul"); self.assertEqual(cat.proposer_regle(T("L", None, 500), v, "n").sens, "credit")
        self.assertEqual(len(e.avec_regle(p).regles), 2)
        with self.assertRaises(ErreurFormat): e.avec_regle(R(id="p"))

    def test_chargement_refuse_regle_invalide_avec_un_code(self):
        def charge(doc): return cat.charger_regles(json.dumps(doc).encode(), COMPTES)
        ok = {"id": "a", "priorite": 1, "type": "mot_cle", "motif": "x", "compte": "6000"}
        for regle, code in ((dict(ok, type="zz"), "regle_type_inconnu"), (dict(ok, motif=" "), "regle_motif_vide"), (dict(ok, type="regex", motif="("), "regle_regex_invalide"),
                            (dict(ok, compte="9999"), "regle_compte_inconnu"), (dict(ok, sens="x"), "regle_sens_invalide"), (dict(ok, priorite=True), "regle_priorite_invalide"),
                            (dict(ok, type="regex", motif="a" * 201), "regle_regex_trop_longue")):
            with self.subTest(code=code):
                with self.assertRaises(ErreurFormat) as e: charge({"version": 1, "regles": [regle]})
                self.assertEqual(str(e.exception), code)
        with self.assertRaises(ErreurFormat) as e: charge({"version": 1, "regles": [ok, ok]})
        self.assertEqual(str(e.exception), "regle_identifiant_en_double")
        for brut, code in ((b"\xff", "regles_illisibles"), (b"{}", "regles_version_absente"), (b'{"version":1}', "regles_structure_invalide")):
            with self.assertRaises(ErreurFormat) as e: cat.charger_regles(brut, COMPTES)
            self.assertEqual(str(e.exception), code)

    def test_resume_journal_compteurs_seulement(self):
        e = ens(R(id="s", motif="loyer", compte="6000")); r = cat.categoriser([T("loyer secret", "Nom Secret"), T("zzz")], e); n = cat.resume_journal(r)
        self.assertEqual((n["total"], n["regle"], n["a_valider"], n["sans_proposition"]), (2, 1, 1, 1)); self.assertNotIn("secret", repr(n).lower())

    def test_pas_d_ia_dans_la_copie(self):
        src = open(os.path.join(ROOT, "app", "fin_annee", "comptabilite", "categorisation.py"), encoding="utf-8").read()
        corps = src.split('"""Catégorisation')[1]
        for mot in ("FournisseurIA", "Suggestion", "score", "ia_locale"): self.assertNotIn(mot, corps)
        self.assertIn("1cae42d", src.splitlines()[0]); self.assertIn("5da08c5a70fffb25", src.splitlines()[0])


class Base(unittest.TestCase):
    def setUp(self):
        self._env = {k: os.environ.pop(k, None) for k in ("FIN_ANNEE_ENABLED", "FIN_ANNEE_DB_PATH", "QR_BILL_ENABLED", "INVOICE_CHECK_WORDS")}
        os.environ["INVOICE_CHECK_WORDS"] = ""; os.environ["FIN_ANNEE_ENABLED"] = "1"
        self.tmp = tempfile.mkdtemp(); self.db = os.path.join(self.tmp, "timebilling.db"); self.fin = os.path.join(self.tmp, "fin-annee.db")
        m.DB = self.db; m.init(); m.APP.config["TESTING"] = True; f2.base_facturation(self.db)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        for k, v in self._env.items():
            os.environ.pop(k, None)
            if v is not None: os.environ[k] = v

    def importe(self):
        schema.migrate(self.fin); self.assertTrue(releves.configurer_iban(self.fin, fx.IBAN_ESPACES))
        r = releves.importer(self.fin, f3.camt_f3()); self.assertEqual(r.statut, "importe"); cs.initialiser(self.fin); return r

    def sql(self, q, a=(), base=None):
        c = sqlite3.connect(base or self.fin)
        try: return c.execute(q, a).fetchall()
        finally: c.close()

    def mid(self, n): return self.sql("SELECT id FROM fin_mouvement WHERE ref_banque=?", ("F3-%02d" % n,))[0][0]
    def etat(self, n): return self.sql("SELECT compte,propose,source,regle,etat,motif FROM fin_categorisation WHERE mouvement_id=?", (self.mid(n),))
    def sha(self, p):
        with open(p, "rb") as f: return hashlib.sha256(f.read()).hexdigest()


class Classement(Base):
    def test_plan_installe_une_fois_idempotent(self):
        schema.migrate(self.fin); n = cs.initialiser(self.fin); self.assertEqual(n, len(plan.lire_plan_pme()["comptes"])); self.assertEqual(cs.initialiser(self.fin), 0)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_compte WHERE origine='pme'"), [(n,)]); self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_journal WHERE action='plan_initialise'"), [(1,)])

    def test_classement_des_14_mouvements(self):
        self.importe(); n = cs.classer(self.fin); self.assertEqual((n["traites"], n["regle"], n["rapproches"], n["a_valider"]), (14, 6, 0, 8))
        for i, compte, regle in ((1, "6000", "b-loyer"), (2, "6510", "b-telecom"), (3, "6940", "b-frais-bancaires"), (11, "6300", "b-assurances"), (12, "5700", "b-avs"), (14, "6950", "b-interets-crediteurs")):
            self.assertEqual(self.etat(i), [(compte, None, "regle", regle, "categorisee", None)], i)

    def test_les_cas_qui_exigent_l_humain_sont_seulement_proposes(self):
        self.importe(); cs.classer(self.fin)
        for i, propose, regle, motif in ((4, "5000", "b-salaire", "confirmation_obligatoire"), (5, "2208", "b-impot", "confirmation_obligatoire"), (13, "2850", "b-prive-3e-pilier", "confirmation_obligatoire"),
                                         (8, "6570", "b-informatique", "grosse_depense")):
            self.assertEqual(self.etat(i), [(None, propose, None, regle, "a_valider", motif)], i)
        for i in (6, 7, 10, 9): self.assertEqual(self.etat(i)[0][4], "a_valider")
        self.assertEqual(self.etat(6)[0][5], "aucune_regle")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_categorisation WHERE source='humain'"), [(0,)])      # rien n'est confirmé par l'humain sans lui

    def test_encaissement_relie_a_une_facture_va_en_debiteurs(self):
        self.importe(); self.assertEqual(pay.rapprocher_auto(self.fin, self.db), 1); n = cs.classer(self.fin); self.assertEqual(n["rapproches"], 1)
        self.assertEqual(self.etat(9), [("1100", None, "rapprochement", None, "categorisee", None)])
        pay.annuler(self.fin, 1); n = cs.classer(self.fin); self.assertEqual(n["rapproches"], 0)             # le rapprochement est annulé : le mouvement est de nouveau examiné
        self.assertEqual(self.etat(9)[0][4], "a_valider")

    def test_encaissement_partiellement_relie_n_est_pas_classe_en_debiteurs(self):
        self.importe(); cs.classer(self.fin); mid = self.mid(9)
        c = sqlite3.connect(self.fin); c.execute("INSERT INTO fin_rapprochement(mouvement_id,facture_id,facture_numero,montant_centimes,methode,par,statut,cree_le) VALUES(?,5,'2026-31',50000,'manuel','humain','actif','2026-11-01T00:00:00Z')", (mid,)); c.commit(); c.close()
        cs.classer(self.fin); self.assertEqual(self.etat(9)[0][4], "a_valider")

    def test_idempotent_et_ne_touche_pas_ce_que_l_humain_a_confirme(self):
        self.importe(); cs.classer(self.fin); self.assertEqual(cs.valider(self.fin, self.mid(4)), "ok"); avant = self.sql("SELECT * FROM fin_categorisation ORDER BY mouvement_id")
        n = cs.classer(self.fin); self.assertEqual(n["regle"], 0)
        self.assertEqual([r[:7] for r in self.sql("SELECT * FROM fin_categorisation ORDER BY mouvement_id")], [r[:7] for r in avant])
        self.assertEqual(self.etat(4), [("5000", None, "humain", None, "validee", None)])

    def test_seuil_reglable(self):
        self.importe(); self.assertEqual(cs.seuil(self.fin), cs.SEUIL_DEFAUT); self.assertTrue(cs.regler_seuil(self.fin, 500000)); cs.classer(self.fin)
        self.assertEqual(self.etat(8), [("6570", None, "regle", "b-informatique", "categorisee", None)])           # 3 500 < 5 000 : classé
        for mauvais in (-1, "x", 1.5, 10 ** 11, True): self.assertFalse(cs.regler_seuil(self.fin, mauvais), mauvais)

    def test_regle_base_qui_pointe_un_compte_disparu_est_refusee_pas_ignoree(self):
        self.importe(); c = sqlite3.connect(self.fin); c.execute("PRAGMA foreign_keys=OFF"); c.execute("DELETE FROM fin_compte WHERE numero='6940'"); c.commit(); c.close()
        with self.assertRaises(ErreurFormat): cs.classer(self.fin)

    def test_cascade_la_suppression_d_un_releve_supprime_ses_classements(self):
        r = self.importe(); cs.classer(self.fin); self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_categorisation"), [(14,)])
        iid = self.sql("SELECT id FROM fin_import")[0][0]; self.assertEqual(releves.supprimer(self.fin, iid), 14)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_categorisation"), [(0,)]); self.assertEqual(cs.classer(self.fin)["traites"], 0)

    def test_contraintes_du_schema_refusent_un_etat_incoherent(self):
        self.importe(); mid = self.mid(1); c = sqlite3.connect(self.fin); c.execute("PRAGMA foreign_keys=ON")
        for vals in (("a_valider", "6000", None), ("categorisee", None, "regle"), ("validee", "6000", "regle"), ("categorisee", "6000", "humain"), ("validee", "9999", "humain")):
            with self.subTest(vals=vals), self.assertRaises(sqlite3.IntegrityError):
                c.execute("INSERT INTO fin_categorisation(mouvement_id,compte,source,etat,maj_le) VALUES(?,?,?,?,'2026-11-01T00:00:00Z')", (mid, vals[1], vals[2], vals[0]))
        c.close()


class Validation(Base):
    def test_file_ordre_et_acceptation(self):
        self.importe(); cs.classer(self.fin); f = cs.file(self.fin); self.assertEqual(len(f), 8)
        avec = [x for x in f if x["propose"]]; sans = [x for x in f if not x["propose"]]; self.assertEqual(f, avec + sans); self.assertEqual((len(avec), len(sans)), (4, 4))
        self.assertEqual(cs.valider(self.fin, self.mid(5)), "ok"); self.assertEqual(self.etat(5), [("2208", None, "humain", None, "validee", None)]); self.assertEqual(len(cs.file(self.fin)), 7)

    def test_correction_d_un_classement_pose_par_une_regle(self):
        self.importe(); cs.classer(self.fin); self.assertEqual(cs.valider(self.fin, self.mid(1), "6100"), "ok"); self.assertEqual(self.etat(1), [("6100", None, "humain", None, "validee", None)])
        self.assertEqual([x["source"] for x in cs.classes(self.fin) if x["id"] == self.mid(1)], ["humain"])

    def test_refus_compte_inconnu_non_utilise_ou_sans_proposition(self):
        self.importe(); cs.classer(self.fin)
        self.assertEqual(cs.valider(self.fin, self.mid(6), "9999"), "compte_inconnu"); self.assertEqual(cs.valider(self.fin, self.mid(6), "1170"), "compte_non_utilise")
        self.assertEqual(cs.valider(self.fin, self.mid(6)), "sans_proposition"); self.assertEqual(cs.valider(self.fin, 99999, "6000"), "mouvement_inconnu")
        self.assertEqual(self.etat(6)[0][4], "a_valider")

    def test_valider_avant_de_classer_fonctionne_aussi(self):
        self.importe(); self.assertEqual(cs.valider(self.fin, self.mid(10), "4000"), "ok"); self.assertEqual(self.etat(10)[0][2], "humain")


class Apprentissage(Base):
    # BILL-RC54 : ces tests gardent l'ancien parcours « proposer une règle, l'humain l'accepte » ; ils classent donc SANS apprentissage automatique
    # (apprendre=False). L'apprentissage automatique par tiers (défaut depuis rc54) est testé dans tests/test_fin_annee_rc54_classement.py.
    def test_aucune_proposition_sans_correction_humaine(self):
        self.importe(); cs.classer(self.fin); self.assertEqual(cs.propositions(self.fin), [])

    def test_une_correction_propose_une_regle_et_ne_la_cree_jamais_seule(self):
        self.importe(); cs.classer(self.fin); cs.valider(self.fin, self.mid(6), "2850", apprendre=False)
        p = cs.propositions(self.fin); self.assertEqual([(x["motif"], x["sens"], x["compte"], x["n"]) for x in p], [("Propriétaire Fictif", "debit", "2850", 1)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_regle"), [(0,)]); self.assertEqual(self.etat(7)[0][4], "a_valider")      # le mouvement jumeau attend toujours

    def test_accepter_cree_la_regle_et_classe_le_jumeau_en_attente(self):
        self.importe(); cs.classer(self.fin); cs.valider(self.fin, self.mid(6), "2850", apprendre=False); p = cs.propositions(self.fin)[0]
        self.assertEqual(cs.accepter_regle(self.fin, p["cle"], p["sens"], p["compte"]), 1)
        self.assertEqual(self.sql("SELECT type,motif,compte,sens,priorite,a_confirmer,active FROM fin_regle"), [("marchand", "Propriétaire Fictif", "2850", "debit", cs.PRIORITE_APPRISE, 0, 1)])
        self.assertEqual(self.etat(7), [("2850", None, "regle", "apprise-1", "categorisee", None)]); self.assertEqual(cs.propositions(self.fin), [])
        self.assertTrue(any(r["apprise"] and r["motif"] == "Propriétaire Fictif" for r in cs.regles(self.fin)[0]))

    def test_refuser_n_est_plus_repropose(self):
        self.importe(); cs.classer(self.fin); cs.valider(self.fin, self.mid(6), "2850", apprendre=False); p = cs.propositions(self.fin)[0]
        self.assertTrue(cs.refuser_regle(self.fin, p["cle"], p["sens"], p["compte"])); self.assertEqual(cs.propositions(self.fin), [])
        cs.valider(self.fin, self.mid(7), "2850", apprendre=False); self.assertEqual(cs.propositions(self.fin), []); self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_regle"), [(0,)])

    def test_deux_corrections_identiques_comptent_deux(self):
        self.importe(); cs.classer(self.fin); cs.valider(self.fin, self.mid(6), "2850", apprendre=False); cs.valider(self.fin, self.mid(7), "2850", apprendre=False)
        self.assertEqual([x["n"] for x in cs.propositions(self.fin)], [2])

    def test_corrections_contradictoires_pas_de_proposition(self):
        self.importe(); cs.classer(self.fin); cs.valider(self.fin, self.mid(6), "2850", apprendre=False); cs.valider(self.fin, self.mid(7), "5800", apprendre=False); self.assertEqual(cs.propositions(self.fin), [])

    def test_proposition_obsolete_refusee_a_l_acceptation(self):
        self.importe(); cs.classer(self.fin); cs.valider(self.fin, self.mid(6), "2850", apprendre=False)
        self.assertIsNone(cs.accepter_regle(self.fin, "inconnu", "debit", "2850")); self.assertIsNone(cs.accepter_regle(self.fin, "proprietaire fictif", "credit", "2850")); self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_regle"), [(0,)])
        self.assertFalse(cs.refuser_regle(self.fin, "inconnu", "debit", "2850"))

    def test_deja_couvert_par_une_regle_sure_pas_de_proposition_mais_une_regle_a_confirmer_oui(self):
        self.importe(); cs.classer(self.fin); cs.valider(self.fin, self.mid(1), "6000", apprendre=False)             # la règle « loyer » classait déjà ainsi
        self.assertEqual(cs.propositions(self.fin), [])
        cs.valider(self.fin, self.mid(4), "5000", apprendre=False); p = cs.propositions(self.fin); self.assertEqual([(x["compte"], x["remplace"]) for x in p], [("5000", "b-salaire")])

    def test_regle_apprise_passe_avant_la_regle_de_base_et_se_desactive(self):
        self.importe(); cs.classer(self.fin); cs.valider(self.fin, self.mid(4), "5000", apprendre=False); p = cs.propositions(self.fin)[0]; cs.accepter_regle(self.fin, p["cle"], p["sens"], p["compte"])
        regles, _ = cs.regles(self.fin); self.assertEqual(regles[0]["id"], "apprise-1")           # priorité 5 : avant « b-salaire » (16)
        self.assertTrue(cs.desactiver_regle(self.fin, 1)); self.assertFalse(cs.desactiver_regle(self.fin, 1)); self.assertFalse([r for r in cs.regles(self.fin)[0] if r["id"] == "apprise-1" and r["active"]])

    def test_encaissement_et_paiement_meme_contrepartie_deux_sens_distincts(self):
        self.importe(); cs.classer(self.fin); cs.valider(self.fin, self.mid(6), "2850", apprendre=False); self.assertEqual({x["sens"] for x in cs.propositions(self.fin)}, {"debit"})


class PlanFiduciaire(Base):
    def test_import_relie_ajoute_et_est_idempotent(self):
        schema.migrate(self.fin); cs.initialiser(self.fin); r = cs.importer_plan(self.fin, f3.CSV_FIDUCIAIRE); self.assertEqual((r["ok"], r["nb"], r["relies"], r["ajoutes"]), (True, 6, 5, 1))
        self.assertEqual(self.sql("SELECT numero,origine,numero_fiduciaire,libelle_fiduciaire FROM fin_compte WHERE numero IN ('6510','6999','3400')"),
                         [("3400", "pme", "3400", "Honoraires"), ("6510", "pme", "6510", "Téléphone et internet"), ("6999", "fiduciaire", "6999", "Compte spécial fiduciaire")])
        avant = self.sql("SELECT * FROM fin_compte ORDER BY numero"); r2 = cs.importer_plan(self.fin, f3.CSV_FIDUCIAIRE); self.assertEqual((r2["relies"], r2["ajoutes"]), (5, 0)); self.assertEqual(self.sql("SELECT * FROM fin_compte ORDER BY numero"), avant)
        self.assertEqual(self.sql("SELECT action,compteur,empreinte FROM fin_journal WHERE action='plan_importe' ORDER BY id")[0], ("plan_importe", 6, hashlib.sha256(f3.CSV_FIDUCIAIRE).hexdigest()))

    def test_colonne_pme_relie_un_numero_different(self):
        schema.migrate(self.fin); cs.initialiser(self.fin); r = cs.importer_plan(self.fin, "Numero;Libelle;PME\n40100;Loyer fid;6000\n".encode()); self.assertEqual((r["ok"], r["relies"], r["ajoutes"]), (True, 1, 0))
        self.assertEqual(self.sql("SELECT numero,numero_fiduciaire,libelle,libelle_fiduciaire FROM fin_compte WHERE numero='6000'"), [("6000", "40100", "Loyer", "Loyer fid")])

    def test_refus_tout_ou_rien_et_journal_sans_contenu(self):
        schema.migrate(self.fin); cs.initialiser(self.fin); avant = self.sql("SELECT * FROM fin_compte ORDER BY numero")
        for octets, motif in ((b"Numero;Libelle\n1020;Banque Secrete\n1020;Autre\n", "numero_en_double"), ("Numero;Libelle;PME\n3400;H;9999\n".encode(), "numero_pme_inconnu"), (b"", "fichier_vide")):
            r = cs.importer_plan(self.fin, octets); self.assertEqual((r["ok"], r["motif"]), (False, motif)); self.assertTrue(r["texte"])
        self.assertEqual(self.sql("SELECT * FROM fin_compte ORDER BY numero"), avant)
        self.assertNotIn("Secrete", repr(self.sql("SELECT * FROM fin_journal")))

    def test_import_suivant_remplace_les_liens_precedents(self):
        schema.migrate(self.fin); cs.initialiser(self.fin); cs.importer_plan(self.fin, f3.CSV_FIDUCIAIRE); cs.importer_plan(self.fin, b"Numero;Libelle\n6000;Loyer seul\n")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_compte WHERE numero_fiduciaire IS NOT NULL"), [(2,)])             # 6000 + 6999 (compte ajouté auparavant, resté en place)

    def test_retirer_le_plan_defait_l_import_sauf_si_un_compte_sert(self):
        schema.migrate(self.fin); cs.initialiser(self.fin); cs.importer_plan(self.fin, f3.CSV_FIDUCIAIRE); self.assertEqual(cs.retirer_plan_fiduciaire(self.fin), 1)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_compte WHERE numero_fiduciaire IS NOT NULL OR origine='fiduciaire'"), [(0,)])
        cs.importer_plan(self.fin, f3.CSV_FIDUCIAIRE); self.importe(); cs.classer(self.fin); self.assertEqual(cs.valider(self.fin, self.mid(10), "6999", apprendre=False), "ok"); self.assertIsNone(cs.retirer_plan_fiduciaire(self.fin))

    def test_un_compte_fiduciaire_sert_au_classement_et_aux_regles_apprises(self):
        self.importe(); cs.importer_plan(self.fin, f3.CSV_FIDUCIAIRE); cs.classer(self.fin); self.assertEqual(cs.valider(self.fin, self.mid(10), "6999", apprendre=False), "ok")
        self.assertEqual([x["compte"] for x in cs.propositions(self.fin)], ["6999"]); self.assertEqual(sorted(k["numero"] for k in cs.comptes(self.fin) if k["usages"]), ["5700", "6000", "6300", "6510", "6940", "6950", "6999"])


class Schema(Base):
    def test_migration_v4_additive_aller_retour(self):
        self.assertEqual(schema.VERSION, 12); schema.migrate(self.fin); self.assertTrue({"fin_compte", "fin_regle", "fin_regle_refus", "fin_categorisation"} <= set(schema.tables(self.fin)))
        for _ in range(2): self.assertEqual(schema.migrate(self.fin), schema.VERSION)
        schema.rollback(self.fin); self.assertEqual(schema.tables(self.fin), []); self.assertEqual(schema.migrate(self.fin), schema.VERSION)

    def test_migration_depuis_la_v3_conserve_les_donnees(self):
        schema.migrate(self.fin); self.importe(); c = sqlite3.connect(self.fin)
        for s in schema.ROLLBACK_V5 + schema.ROLLBACK_V4: c.execute(s)
        c.execute("UPDATE fin_meta SET value=3 WHERE key='schema_version'"); c.commit(); n = c.execute("SELECT COUNT(*) FROM fin_mouvement").fetchone()[0]; c.close()
        self.assertEqual(schema.migrate(self.fin), schema.VERSION); self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_mouvement"), [(n,)]); self.assertIn("fin_categorisation", schema.tables(self.fin))

    def test_journal_codes_et_compteurs_seulement(self):
        self.importe(); cs.classer(self.fin); cs.valider(self.fin, self.mid(6), "2850", apprendre=False); p = cs.propositions(self.fin)[0]; cs.accepter_regle(self.fin, p["cle"], p["sens"], p["compte"])
        cs.importer_plan(self.fin, f3.CSV_FIDUCIAIRE); cs.retirer_plan_fiduciaire(self.fin)
        rows = [r[0] for r in self.sql("SELECT action FROM fin_journal WHERE id>0 ORDER BY id")]
        for a in ("plan_initialise", "categorisation_lancee", "categorisation_validee", "regle_acceptee", "plan_importe", "plan_fiduciaire_retire"): self.assertIn(a, rows)
        texte = repr(self.sql("SELECT * FROM fin_journal"))
        for marque in ("Propriétaire", "Proprietaire", "Fictif", "Swisscom", "Loyer", "2850", "6999", "Salaire", "Microsoft", "Fiduciaire", "Banque"): self.assertNotIn(marque, texte)
        with self.assertRaises(ValueError): journal.log(self.fin, "regle_acceptee", compteur="Swisscom")

    def test_aucune_ecriture_dans_la_base_de_facturation(self):
        self.importe(); avant = self.sha(self.db); cs.classer(self.fin); cs.valider(self.fin, self.mid(6), "2850", apprendre=False); cs.importer_plan(self.fin, f3.CSV_FIDUCIAIRE); cs.propositions(self.fin)
        self.assertEqual(self.sha(self.db), avant)

    def test_droits_du_fichier_inchanges(self):
        self.importe(); cs.classer(self.fin); self.assertEqual(os.stat(self.fin).st_mode & 0o077, 0)


class Ecran(Base):
    def setUp(self):
        super().setUp()
        self._sock = socket.socket.connect
        def refuse(*a, **k): raise AssertionError("accès réseau interdit")
        socket.socket.connect = refuse
        self.c = m.APP.test_client(); self.assertEqual(self.c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code, 302)

    def tearDown(self):
        socket.socket.connect = self._sock; super().tearDown()

    def txt(self, r): return html.unescape(r.get_data(as_text=True))
    def page(self): return self.txt(self.c.get("/fin-annee/comptes"))
    def post(self, u, **d): return self.c.post(u, data=d, follow_redirects=True)
    def depose(self):
        self.c.post("/fin-annee/releves/compte", data={"iban": fx.IBAN_ESPACES})
        return self.c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(f3.camt_f3()), "r.xml")}, content_type="multipart/form-data")
    def fid(self, n):
        self.depose(); return self.sql("SELECT id FROM fin_mouvement WHERE ref_banque=?", ("F3-%02d" % n,))[0][0]

    URLS_POST = ("/fin-annee/comptes/classer", "/fin-annee/comptes/valider", "/fin-annee/comptes/regle/accepter", "/fin-annee/comptes/regle/refuser", "/fin-annee/comptes/regle/1/desactiver",
                 "/fin-annee/comptes/plan/apercu", "/fin-annee/comptes/plan/importer", "/fin-annee/comptes/plan/retirer", "/fin-annee/comptes/seuil")

    def test_drapeau_eteint_404_meme_hors_connexion_et_rien_cree(self):
        os.environ.pop("FIN_ANNEE_ENABLED", None); anon = m.APP.test_client()
        self.assertEqual((self.c.get("/fin-annee/comptes").status_code, anon.get("/fin-annee/comptes").status_code), (404, 404))
        for u in self.URLS_POST: self.assertEqual((self.c.post(u).status_code, anon.post(u).status_code), (404, 404), u)
        self.assertFalse(os.path.exists(self.fin))

    def test_garde_d_acces_et_methodes(self):
        anon = m.APP.test_client(); self.assertEqual(anon.get("/fin-annee/comptes").status_code, 302)
        for u in self.URLS_POST: self.assertEqual(anon.post(u).status_code, 302, u); self.assertEqual(self.c.get(u).status_code, 405, u)

    def test_page_vide_dit_qu_il_n_y_a_pas_de_mouvement_et_le_plan_est_sourcé(self):
        h = self.page(); self.assertIn("Aucun mouvement", h); self.assertIn("indicative, à faire confirmer par la fiduciaire", h); self.assertIn("Käfer", h); self.assertIn("non utilisé (pas de TVA)", h)
        self.assertIn("vont au compte 2200 « TVA due »", h)          # BILL-RC54-GL : société assujettie (superviseur 01/12/2026); self.assertIn("Plan comptable", h)

    def test_parcours_classer_valider_apprendre(self):
        self.depose(); h = self.page(); self.assertIn("Classer les mouvements (14)", h)
        h = html.unescape(self.post("/fin-annee/comptes/classer").get_data(as_text=True))
        self.assertIn("14 mouvements examinés : 6 classés par une règle, 0 relié à une facture, 8 à valider", h)
        for t in ("À valider (8)", "Proposition", "À examiner", "Accepter cette proposition", "Classer en", "Gros montant", "À confirmer : ce genre de paiement", "Aucune règle ne reconnaît"): self.assertIn(t, h, t)
        mid = self.sql("SELECT id FROM fin_mouvement WHERE ref_banque='F3-06'")[0][0]
        h = html.unescape(self.post("/fin-annee/comptes/valider", mouvement_id=str(mid), compte="2850").get_data(as_text=True))
        self.assertIn("Classement enregistré (confirmé par vous)", h); self.assertIn("Règles proposées d'après vos choix (1)", h); self.assertIn("Toujours classer ainsi", h)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_regle"), [(0,)])
        p = cs.propositions(self.fin)[0]
        h = html.unescape(self.post("/fin-annee/comptes/regle/accepter", cle=p["cle"], sens=p["sens"], compte=p["compte"]).get_data(as_text=True))
        self.assertIn("Règle enregistrée : 1 mouvement en attente a été classé", h); self.assertIn("apprise", h); self.assertIn("À valider (6)", h)

    def test_refus_en_clair_sans_rien_ecrire(self):
        mid = self.fid(6); self.post("/fin-annee/comptes/classer")
        for compte, texte in (("9999", "n'existe pas"), ("1170", "non utilisé")):
            h = html.unescape(self.post("/fin-annee/comptes/valider", mouvement_id=str(mid), compte=compte).get_data(as_text=True)); self.assertIn("Classement refusé", h); self.assertIn(texte, h)
        h = html.unescape(self.post("/fin-annee/comptes/valider", mouvement_id="abc").get_data(as_text=True)); self.assertIn("Classement refusé", h)
        self.assertEqual(self.sql("SELECT etat FROM fin_categorisation WHERE mouvement_id=?", (mid,)), [("a_valider",)])
        h = html.unescape(self.post("/fin-annee/comptes/regle/accepter", cle="x", sens="debit", compte="2850").get_data(as_text=True)); self.assertIn("n'est plus valable", h)

    def apercu(self, octets, nom="plan.csv"): return self.c.post("/fin-annee/comptes/plan/apercu", data={"plan": (io.BytesIO(octets), nom)}, content_type="multipart/form-data")

    def test_import_du_plan_de_la_fiduciaire_par_l_ecran_en_deux_temps(self):
        r = self.apercu(f3.CSV_FIDUCIAIRE); h = self.txt(r); self.assertEqual(r.status_code, 200)
        self.assertIn("Voici ce que j'ai compris", h); self.assertIn("Rien n'est encore enregistré", h); self.assertIn("6999", h)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_compte WHERE origine='fiduciaire' OR numero_fiduciaire IS NOT NULL"), [(0,)])          # l'aperçu n'écrit rien
        champs = dict(re.findall(r'<input type="hidden" name="(donnees|empreinte)" value="([^"]*)"', r.get_data(as_text=True)))
        h = self.txt(self.post("/fin-annee/comptes/plan/importer", **champs))
        self.assertIn("Plan de la fiduciaire importé : 6 comptes lus, 5 reliés au plan de départ, 1 ajouté", h)
        self.assertIn("6999", h); self.assertIn("Retirer le plan de la fiduciaire", h)
        self.assertEqual(self.sql("SELECT empreinte FROM fin_journal WHERE action='plan_importe'"), [(hashlib.sha256(f3.CSV_FIDUCIAIRE).hexdigest(),)])
        h = self.txt(self.apercu(b"Numero;Libelle\nabc;x\n")); self.assertIn("Ce fichier n'a pas pu être lu", h); self.assertIn("ligne 2", h)
        h = self.txt(self.c.post("/fin-annee/comptes/plan/apercu", data={}, follow_redirects=True)); self.assertIn("Choisir d'abord le fichier CSV", h)
        h = self.txt(self.c.post("/fin-annee/comptes/plan/importer", data={"plan": (io.BytesIO(f3.CSV_FIDUCIAIRE), "plan.csv")}, content_type="multipart/form-data", follow_redirects=True)); self.assertIn("passez d'abord par", h)
        h = self.txt(self.post("/fin-annee/comptes/plan/retirer")); self.assertIn("Plan de la fiduciaire retiré", h)

    def test_seuil_par_l_ecran(self):
        self.depose(); h = self.txt(self.post("/fin-annee/comptes/seuil", seuil="5'000")); self.assertIn("Seuil enregistré", h); self.assertEqual(cs.seuil(self.fin), 500000)
        h = self.txt(self.post("/fin-annee/comptes/seuil", seuil="abc")); self.assertIn("Seuil invalide", h); self.assertEqual(cs.seuil(self.fin), 500000)

    def test_base_indisponible_dite_en_clair(self):
        with mock.patch("app.fin_annee.comptabilite.service.tableau", side_effect=sqlite3.OperationalError("x")):
            h = self.page(); self.assertIn("Écran indisponible", h)

    def test_aucune_donnee_dans_les_journaux_serveur_apres_parcours(self):
        import logging
        with self.assertLogs(level="DEBUG") as cm:
            logging.getLogger("probe").debug("sonde"); self.depose(); self.post("/fin-annee/comptes/classer"); self.page()
        self.assertEqual([l for l in cm.output if "Fictif" in l or "Swisscom" in l or "Loyer" in l], [])

    def sql(self, q, a=()):
        c = sqlite3.connect(self.fin)
        try: return c.execute(q, a).fetchall()
        finally: c.close()


if __name__ == "__main__":
    unittest.main()
