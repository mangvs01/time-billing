"""BFA-F2 : rapprochement paiements UBS <-> factures émises (plan § 2.4) — chaque règle, ambiguïtés « à vérifier », annulation, idempotence, lecture seule de la facturation,
écran « Paiements et factures », aucune donnée dans les journaux, aucun réseau. Données SYNTHÉTIQUES (société, clients, montants, références inventés), bases jetables dans un
dossier temporaire. Run:  python -m unittest tests.test_fin_annee_rapprochement
"""
import hashlib, html, io, os, re, shutil, socket, sqlite3, tempfile, unittest
from datetime import date
from unittest import mock

os.environ.setdefault("APP_PASSWORD", "mot-de-passe-de-test-123"); os.environ.setdefault("SECRET_KEY", "k" * 40); os.environ.setdefault("COOKIE_SECURE", "0")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), "bfa-f2-boot.db"))
import app.app as m
from app import qr_bill
from app.fin_annee import journal, schema
from app.fin_annee.importation import service as releves
from app.fin_annee.paiements import facturation, regles, service as pay
from tests import fixtures_fin_annee as fx, fixtures_fin_annee_f2 as f2

JOUR = "2026-11-18"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def lire(chemin, mode="r"):
    with open(chemin, mode) as f: return f.read()


def F(i, numero, jour, client, du, ttc=None):
    return dict(id=i, numero=numero, date=jour, client=client, noms=(client,), ttc=du if ttc is None else ttc, avoirs=0, compensations=0, du=du)


def M(i, jour, montant, libelle="", contrepartie="", reference=""):
    return dict(id=i, date=jour, valeur=jour, montant_centimes=montant, libelle=libelle, contrepartie=contrepartie, reference=reference)


def analyse(mouvements, factures, liens=(), annules=(), delai=30):
    return regles.analyser(mouvements, factures, list(liens), set(annules), delai)


class Regles(unittest.TestCase):
    """Règles pures (aucune base) : chaque critère du plan § 2.4, les ambiguïtés, les paires annulées."""

    def test_numero_dans_le_message_mot_entier_zeros_de_tete_ignores(self):
        self.assertTrue(regles.numero_dans_texte("2026-31", "Paiement Facture N°2026-31."))
        self.assertTrue(regles.numero_dans_texte("2026-9", "fact 2026-09"))
        self.assertTrue(regles.numero_dans_texte("2026-31", "Facture – 2026–31 merci"))
        self.assertFalse(regles.numero_dans_texte("2026-3", "facture 2026-31")); self.assertFalse(regles.numero_dans_texte("2026-3", "facture 12026-3"))
        self.assertFalse(regles.numero_dans_texte("2026-31", "FA2026-31")); self.assertFalse(regles.numero_dans_texte("2026-3", "2026-3-1"))
        self.assertTrue(regles.numero_dans_texte("F/2026/5", "ref F/2026/5 ok")); self.assertFalse(regles.numero_dans_texte("2026-5", ""))

    def test_references_calculees_dans_le_sens_facture_vers_reference(self):
        r = regles.references_facture("2026-31")
        self.assertEqual(r, {qr_bill.payment_reference("2026-31", "CH4431999123000889012"), qr_bill.payment_reference("2026-31", None)})
        self.assertEqual(len(r), 2); self.assertTrue(any(x.startswith("RF") for x in r)); self.assertTrue(any(re.fullmatch(r"\d{27}", x) for x in r))
        self.assertEqual(regles.references_facture("A" * 40), set())         # numéro trop long pour une référence : ignoré, pas d'erreur
        self.assertEqual(regles.references_facture("ABC"), {qr_bill.scor_reference("ABC")})      # sans chiffre : pas de QRR (ce serait celle du numéro « 1 », commune à tous)

    def test_noms_proches(self):
        self.assertTrue(regles.noms_proches(["Client Fictif SA"], ["CLIENT FICTIF S.A."])); self.assertTrue(regles.noms_proches(["Client Fictif SA"], [], ["Paiement client fictif 2"]))
        self.assertTrue(regles.noms_proches(["Société Générale Imaginaire"], ["Societe Generale Imaginaire SA"])); self.assertTrue(regles.noms_proches(["Client Fictif SA"], ["Client Fictiv SA"]))
        self.assertFalse(regles.noms_proches(["Client Fictif SA"], ["Autre Client Fictif Sàrl"]))       # une contrepartie plus longue est une AUTRE société
        self.assertFalse(regles.noms_proches(["Client Fictif SA"], ["Dupont Imaginaire SA"], ["x"])); self.assertFalse(regles.noms_proches(["Client Fictif SA"], ["", None], [None]))
        self.assertFalse(regles.noms_proches(["SA"], ["SA"], ["SA"]))      # une forme juridique seule n'est pas un nom

    def test_regle_1_reference_et_montant_exact_sur_sur(self):
        a = analyse([M(1, "2026-10-04", 195000, reference=qr_bill.qrr_reference("2026-2"))], [F(2, "2026-2", "2026-09-15", "Client Fictif SA", 195000)])
        self.assertEqual([(x["mouvement_id"], x["facture_id"], x["montant"], x["methode"]) for x in a["auto"]], [(1, 2, 195000, "reference")])
        self.assertEqual(a["a_verifier"], []); self.assertEqual(a["du"][2], 0)
        b = analyse([M(1, "2026-10-04", 195000, reference=" ".join(qr_bill.scor_reference("2026-2")[i:i + 4] for i in range(0, 12, 4)))], [F(2, "2026-2", "2026-09-15", "X", 195000)])
        self.assertEqual(b["auto"][0]["methode"], "reference")            # référence SCOR, écrite avec des espaces

    def test_regle_1_reference_avec_montant_different_proposition_jamais_automatique(self):
        a = analyse([M(1, "2026-10-04", 100000, reference=qr_bill.qrr_reference("2026-2"))], [F(2, "2026-2", "2026-09-15", "X", 195000)])
        self.assertEqual(a["auto"], []); v = a["a_verifier"][0]
        self.assertEqual((v["motif"], len(v["options"]), v["options"][0]["lignes"][0]["montant"], v["options"][0]["lignes"][0]["reste"]), ("montant_different", 1, 100000, 95000))
        self.assertIn("paiement partiel", v["options"][0]["note"]); self.assertEqual(v["options"][0]["methode"], "reference")

    def test_regle_1_deux_numeros_pour_la_meme_reference_ambiguite(self):
        fs = [F(1, "2026-9", "2026-09-01", "X", 1000), F(2, "2026/9", "2026-09-02", "X", 1000)]
        self.assertEqual(regles.references_facture("2026-9"), regles.references_facture("2026/9"))      # les deux formes donnent les MÊMES références (chiffres identiques)
        a = analyse([M(1, "2026-10-04", 1000, reference=qr_bill.qrr_reference("2026-9"))], fs)
        self.assertEqual(a["auto"], []); self.assertEqual(a["a_verifier"][0]["motif"], "reference_multiple"); self.assertEqual(len(a["a_verifier"][0]["options"]), 2)

    def test_regle_2_numero_dans_le_message_et_montant_exact_sur_sur(self):
        a = analyse([M(1, "2026-10-03", 130000, "Paiement facture 2026-1 merci", "Client Fictif SA")], [F(1, "2026-1", "2026-09-01", "Client Fictif SA", 130000)])
        self.assertEqual([(x["facture_id"], x["methode"]) for x in a["auto"]], [(1, "numero_montant")])

    def test_regle_2_numero_cite_mais_montant_different_ou_deja_payee_ou_plusieurs(self):
        fs = [F(1, "2026-1", "2026-09-01", "X", 130000), F(2, "2026-2", "2026-09-02", "X", 50000)]
        a = analyse([M(1, "2026-10-03", 90000, "facture 2026-1")], fs)                          # moins que le solde
        self.assertEqual((a["auto"], a["a_verifier"][0]["motif"]), ([], "montant_different"))
        a = analyse([M(1, "2026-10-03", 150000, "facture 2026-1")], fs)                         # plus que le solde : on propose le solde, l'excédent est signalé
        o = a["a_verifier"][0]["options"][0]; self.assertEqual(o["lignes"][0]["montant"], 130000); self.assertIn("dépasse", o["note"])
        a = analyse([M(1, "2026-10-03", 130000, "facture 2026-1"), M(2, "2026-10-09", 130000, "facture 2026-1")], fs)    # deux fois la même facture
        self.assertEqual([x["mouvement_id"] for x in a["auto"]], [1]); self.assertEqual(a["a_verifier"][0]["motif"], "deja_payee"); self.assertEqual(a["a_verifier"][0]["options"], [])
        a = analyse([M(1, "2026-10-03", 180000, "factures 2026-1 et 2026-2")], fs)             # somme exacte des deux soldes : groupé
        self.assertEqual((a["auto"], a["a_verifier"][0]["motif"], a["a_verifier"][0]["options"][0]["cle"]), ([], "groupe", "1+2"))
        a = analyse([M(1, "2026-10-03", 170000, "factures 2026-1 et 2026-2")], fs)             # somme différente : au choix
        self.assertEqual(a["a_verifier"][0]["motif"], "plusieurs_factures")

    def test_regle_3_meme_montant_meme_client_date_proche_est_une_proposition(self):
        fs = [F(1, "2026-1", "2026-09-01", "Client Fictif SA", 130000), F(2, "2026-2", "2026-09-02", "Autre Client Fictif Sàrl", 130000)]
        a = analyse([M(1, "2026-09-20", 130000, "Virement", "Client Fictif SA")], fs)
        self.assertEqual(a["auto"], []); v = a["a_verifier"][0]
        self.assertEqual((v["motif"], [o["cle"] for o in v["options"]], v["options"][0]["methode"]), ("probable", ["1"], "montant_client_date"))

    def test_regle_3_ambiguite_plusieurs_factures_de_meme_montant(self):
        fs = [F(3, "2026-3", "2026-09-20", "Autre Client Fictif Sàrl", 480000), F(4, "2026-4", "2026-09-25", "Autre Client Fictif Sàrl", 480000)]
        a = analyse([M(1, "2026-10-10", 480000, "Virement", "Autre Client Fictif Sàrl")], fs)
        v = a["a_verifier"][0]; self.assertEqual((a["auto"], v["motif"], [o["cle"] for o in v["options"]]), ([], "plusieurs_factures", ["3", "4"]))

    def test_regle_3_hors_fenetre_ou_autre_nom_ou_deja_soldee_sans_piste(self):
        f = [F(1, "2026-1", "2026-09-01", "Client Fictif SA", 130000)]
        for mv in (M(1, "2026-08-30", 130000, "x", "Client Fictif SA"),                         # avant la facture
                   M(1, "2027-01-15", 130000, "x", "Client Fictif SA"),                         # plus de 30 + 60 jours après
                   M(1, "2026-09-20", 130000, "x", "Dupont Imaginaire SA")):                    # autre nom
            a = analyse([mv], f); self.assertEqual((a["auto"], a["a_verifier"], [x["id"] for x in a["sans_piste"]]), ([], [], [1]), mv)
        a = analyse([M(1, "2026-09-20", 130000, "x", "Client Fictif SA")], f, liens=[dict(mouvement_id=9, facture_id=1, montant_centimes=130000)])
        self.assertEqual(a["a_verifier"], [])                                                   # facture déjà soldée par un autre paiement

    def test_regle_4_partiel_ecart_de_frais_surplus_et_groupe_par_nom(self):
        f = [F(1, "2026-1", "2026-09-01", "Client Fictif SA", 130000)]
        a = analyse([M(1, "2026-09-20", 129750, "Paiement", "Client Fictif SA")], f); o = a["a_verifier"][0]["options"][0]
        self.assertEqual((a["a_verifier"][0]["motif"], o["lignes"][0]["montant"], o["lignes"][0]["reste"], o["methode"]), ("montant_different", 129750, 250, "groupe_partiel"))
        self.assertIn("frais bancaires possibles", o["note"]); self.assertNotIn("arrondi", o["note"])
        a = analyse([M(1, "2026-09-20", 80000, "Paiement", "Client Fictif SA")], f); self.assertNotIn("frais bancaires", a["a_verifier"][0]["options"][0]["note"])
        fg = [F(1, "2026-1", "2026-09-01", "Client Fictif SA", 130000), F(2, "2026-2", "2026-09-05", "Client Fictif SA", 50000), F(3, "2026-3", "2026-09-06", "Client Fictif SA", 70000)]
        a = analyse([M(1, "2026-09-20", 180000, "Paiement", "Client Fictif SA")], fg); v = a["a_verifier"][0]
        self.assertEqual((v["motif"], [o["cle"] for o in v["options"]], v["options"][0]["methode"]), ("groupe", ["1+2"], "groupe_partiel"))

    def test_paire_deja_liee_n_est_pas_reproposee_pour_le_reste_du_paiement(self):
        fs = [F(1, "2026-1", "2026-09-01", "X", 130000)]
        a = analyse([M(1, "2026-10-03", 200000, "facture 2026-1")], fs, liens=[dict(mouvement_id=1, facture_id=1, montant_centimes=100000)])
        self.assertEqual((a["auto"], a["a_verifier"], [x["id"] for x in a["sans_piste"]], a["restant"][1]), ([], [], [1], 100000))

    def test_paire_annulee_n_est_plus_reproposee_ni_posee_automatiquement(self):
        fs = [F(2, "2026-2", "2026-09-15", "Client Fictif SA", 195000)]
        mv = M(1, "2026-10-04", 195000, "facture 2026-2", "Client Fictif SA", qr_bill.qrr_reference("2026-2"))
        self.assertEqual(len(analyse([mv], fs)["auto"]), 1)
        a = analyse([mv], fs, annules=[(1, 2)]); self.assertEqual((a["auto"], a["a_verifier"], [x["id"] for x in a["sans_piste"]]), ([], [], [1]))

    def test_deux_paiements_de_meme_reference_le_second_est_signale(self):
        fs = [F(2, "2026-2", "2026-09-15", "X", 195000)]; ref = qr_bill.qrr_reference("2026-2")
        a = analyse([M(1, "2026-10-04", 195000, reference=ref), M(2, "2026-10-05", 195000, reference=ref)], fs)
        self.assertEqual([x["mouvement_id"] for x in a["auto"]], [1]); self.assertEqual(a["a_verifier"][0]["motif"], "deja_payee")

    def test_idempotence_rejouer_apres_pose_ne_donne_rien_de_plus(self):
        fs = [F(1, "2026-1", "2026-09-01", "X", 130000), F(2, "2026-2", "2026-09-15", "X", 195000)]
        mvs = [M(1, "2026-10-03", 130000, "facture 2026-1"), M(2, "2026-10-04", 195000, reference=qr_bill.qrr_reference("2026-2"))]
        a = analyse(mvs, fs); self.assertEqual(len(a["auto"]), 2)
        liens = [dict(mouvement_id=x["mouvement_id"], facture_id=x["facture_id"], montant_centimes=x["montant"]) for x in a["auto"]]
        b = analyse(mvs, fs, liens=liens); self.assertEqual((b["auto"], b["a_verifier"], b["sans_piste"], b["restant"]), ([], [], [], {1: 0, 2: 0}))

    def test_les_sorties_et_les_paiements_deja_affectes_sont_ignores(self):
        a = analyse([M(1, "2026-10-04", -5000, "frais"), M(2, "2026-10-05", 1000, "facture 2026-1")], [F(1, "2026-1", "2026-09-01", "X", 1000)],
                    liens=[dict(mouvement_id=2, facture_id=1, montant_centimes=1000)])
        self.assertEqual((a["auto"], a["a_verifier"], a["sans_piste"]), ([], [], []))

    def test_situation_des_factures_retard_reel(self):
        f = F(1, "2026-1", "2026-09-01", "X", 100000)                                           # échéance : 1er octobre (30 jours)
        s = regles.statut_facture(f, 100000, [], date(2026, 9, 20), 30); self.assertEqual((s["statut"], s["retard_jours"]), ("ouverte", 0))
        s = regles.statut_facture(f, 100000, [], date(2026, 10, 11), 30); self.assertEqual((s["statut"], s["retard_jours"], s["echeance"]), ("en_retard", 10, "2026-10-01"))
        s = regles.statut_facture(f, 40000, [("2026-09-25", 60000)], date(2026, 10, 11), 30); self.assertEqual((s["statut"], s["paye"], s["retard_jours"]), ("partielle", 60000, 10))
        s = regles.statut_facture(f, 0, [("2026-10-06", 100000)], date(2026, 11, 1), 30); self.assertEqual((s["statut"], s["delai_reel_jours"], s["retard_jours"]), ("payee", 35, 5))
        s = regles.statut_facture(f, 0, [("2026-09-21", 60000), ("2026-09-25", 40000)], date(2026, 11, 1), 30); self.assertEqual((s["date_paiement"], s["retard_jours"]), ("2026-09-25", 0))
        s = regles.statut_facture(dict(f, du=0, ttc=100000), 0, [], date(2026, 11, 1), 30); self.assertEqual(s["statut"], "soldee_avoir")


class Base(unittest.TestCase):
    def setUp(self):
        self._env = {k: os.environ.pop(k, None) for k in ("FIN_ANNEE_ENABLED", "FIN_ANNEE_DB_PATH", "QR_BILL_ENABLED", "INVOICE_CHECK_WORDS")}
        os.environ["INVOICE_CHECK_WORDS"] = ""; os.environ["FIN_ANNEE_ENABLED"] = "1"
        self.tmp = tempfile.mkdtemp(); self.db = os.path.join(self.tmp, "timebilling.db"); self.fin = os.path.join(self.tmp, "fin-annee.db")
        m.DB = self.db; m.init(); m.APP.config["TESTING"] = True
        f2.base_facturation(self.db)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        for k, v in self._env.items():
            os.environ.pop(k, None)
            if v is not None: os.environ[k] = v

    def importe(self, octets=None):
        schema.migrate(self.fin); self.assertTrue(releves.configurer_iban(self.fin, fx.IBAN_ESPACES))
        r = releves.importer(self.fin, octets or f2.camt_f2()); self.assertEqual(r.statut, "importe"); return r

    def tab(self): return pay.tableau(self.fin, self.db, JOUR)
    def sql(self, q, a=(), base=None):
        c = sqlite3.connect(base or self.fin)
        try: return c.execute(q, a).fetchall()
        finally: c.close()
    def mvt(self, ref_banque_suffixe):         # id du mouvement F2-00x (ordre du relevé : position)
        return self.sql("SELECT id FROM fin_mouvement WHERE position=?", (ref_banque_suffixe,))[0][0]
    def sha(self, p):
        with open(p, "rb") as f: return hashlib.sha256(f.read()).hexdigest()


class Facturation(Base):
    def test_lit_les_factures_emises_avec_les_montants_du_pdf_et_ignore_les_brouillons(self):
        fs = {f["numero"]: f for f in facturation.factures(self.db)}
        self.assertEqual(sorted(fs), sorted(x[1] for x in f2.FACTURES)); self.assertNotIn(None, fs)           # le brouillon n°99 n'y est pas
        self.assertEqual((fs["2026-1"]["ttc"], fs["2026-3"]["du"], fs["2026-31"]["du"]), (130000, 480000, 150000))
        self.assertEqual((fs["2026-9"]["ttc"], fs["2026-9"]["avoirs"], fs["2026-9"]["du"]), (200000, 50000, 150000))      # avoir émis déduit du solde dû
        self.assertEqual(fs["2026-3"]["noms"], ("Autre Client Fictif Sàrl",)); self.assertEqual(fs["2026-31"]["client"], "Dupont Imaginaire SA")
        for f in fs.values(): self.assertEqual(f["date"], dict((x[1], x[3]) for x in f2.FACTURES)[f["numero"]])

    def test_montants_identiques_au_centime_a_ceux_du_calcul_de_la_facturation(self):
        from app import billing_rules as rules
        c = sqlite3.connect(self.db); c.row_factory = sqlite3.Row
        try:
            for i in c.execute("SELECT * FROM invoices WHERE status='issued'"):
                self.assertEqual(facturation.centimes(rules.invoice_amounts(i, [])["ttc"]), next(f for f in facturation.factures(self.db) if f["id"] == i["id"])["ttc"])
        finally: c.close()

    def test_avoir_annule_ne_reduit_plus_le_solde(self):
        c = sqlite3.connect(self.db)
        c.execute("INSERT INTO credit_note_cancellations(credit_note_id,reference,issued_at,reason,header_json,pdf,pdf_sha256) VALUES(1,'AN-1','2026-10-26T08:00:00Z','erreur','{}',x'00','0')"); c.commit(); c.close()
        self.assertEqual(next(f for f in facturation.factures(self.db) if f["numero"] == "2026-9")["du"], 200000)

    def test_delai_de_paiement_du_reglage_sinon_30(self):
        self.assertEqual(facturation.delai_paiement(self.db), 30)
        c = sqlite3.connect(self.db); c.execute("INSERT INTO settings(key,value) VALUES('cal_paiement_jours','45')"); c.commit()
        self.assertEqual(facturation.delai_paiement(self.db), 45)
        c.execute("UPDATE settings SET value='abc' WHERE key='cal_paiement_jours'"); c.commit(); self.assertEqual(facturation.delai_paiement(self.db), 30)
        c.execute("UPDATE settings SET value='999' WHERE key='cal_paiement_jours'"); c.commit(); c.close(); self.assertEqual(facturation.delai_paiement(self.db), 30)

    def test_base_de_facturation_absente_leve_une_erreur_sqlite_sans_creer_de_fichier(self):
        absent = os.path.join(self.tmp, "absent.db")
        with self.assertRaises(sqlite3.Error): facturation.factures(absent)
        self.assertFalse(os.path.exists(absent))


class LectureSeule(Base):
    def test_la_connexion_refuse_toute_ecriture(self):
        c = facturation._ouvrir(self.db)
        try:
            for q in ("INSERT INTO settings(key,value) VALUES('x','y')", "UPDATE invoices SET qty=1", "DELETE FROM invoices", "CREATE TABLE fin_x(a)", "DROP TABLE invoices"):
                with self.assertRaises(sqlite3.Error, msg=q): c.execute(q)
        finally: c.close()

    def test_parcours_complet_ne_change_pas_un_octet_de_la_base_de_facturation(self):
        self.importe(); avant = self.sha(self.db)
        self.tab(); pay.rapprocher_auto(self.fin, self.db)
        t = self.tab(); m3 = next(x for x in t["non_rapproches"] if x["verif"] and x["verif"]["motif"] == "plusieurs_factures")
        self.assertEqual(pay.lier(self.fin, self.db, m3["id"], 3, None), "ok"); lien = self.sql("SELECT id FROM fin_rapprochement ORDER BY id DESC")[0][0]
        self.assertTrue(pay.annuler(self.fin, lien)); self.tab()
        releves.supprimer(self.fin, 1)
        self.assertEqual(self.sha(self.db), avant)

    def test_seul_le_fichier_de_lecture_ouvre_la_base_de_facturation_et_sans_requete_d_ecriture(self):
        dossier = os.path.join(ROOT, "app", "fin_annee", "paiements")
        src = lire(os.path.join(dossier, "facturation.py"))
        self.assertIn("mode=ro", src); self.assertIn("query_only", src)
        sql = " ".join(re.findall(r'"([^"\n]*)"', src) + re.findall(r'"""(.*?)"""', src, re.S)).upper()
        for mot in ("INSERT ", "UPDATE ", "DELETE ", "REPLACE ", "ALTER ", "DROP ", "CREATE "): self.assertNotIn(mot, sql, mot)
        for nom in ("regles.py", "service.py", "__init__.py"):          # les autres fichiers ne connaissent pas la base de facturation autrement que par facturation.py
            with self.subTest(nom): self.assertNotRegex(lire(os.path.join(dossier, nom)), r"timebilling|billing_path\s*\)\s*$|sqlite3\.connect\([^)]*billing")


class Rapprochement(Base):
    def setUp(self):
        super().setUp(); self.importe()

    def test_sans_rapprochement_tout_est_ouvert_et_les_trois_surs_sont_annonces(self):
        t = self.tab(); r = t["resume"]
        self.assertEqual((r["emises_n"], r["encaisse"], r["debiteurs_n"], r["auto_n"], r["a_verifier_n"], r["non_rapproches_n"]), (9, 0, 9, 3, 3, 7))
        self.assertEqual(sum(f["du"] for f in t["factures"]), r["emises"]); self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_rapprochement"), [(0,)])

    def test_bouton_automatique_pose_exactement_les_rapprochements_surs_et_est_idempotent(self):
        self.assertEqual(pay.rapprocher_auto(self.fin, self.db), 3)
        lignes = self.sql("SELECT facture_numero,montant_centimes,methode,par,statut FROM fin_rapprochement ORDER BY facture_numero")
        self.assertEqual(lignes, [("2026-1", 130000, "numero_montant", "auto", "actif"), ("2026-2", 195000, "reference", "auto", "actif"), ("2026-31", 150000, "numero_montant", "auto", "actif")])
        self.assertEqual((pay.rapprocher_auto(self.fin, self.db), pay.rapprocher_auto(self.fin, self.db)), (0, 0))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_rapprochement"), [(3,)])

    def test_2026_31_n_est_pas_confondue_avec_2026_3(self):
        pay.rapprocher_auto(self.fin, self.db)
        self.assertEqual(self.sql("SELECT facture_numero FROM fin_rapprochement WHERE mouvement_id=?", (self.mvt(4),)), [("2026-31",)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_rapprochement WHERE facture_numero='2026-3'"), [(0,)])

    def test_etat_des_factures_apres_le_rapprochement_automatique_et_retard_reel(self):
        pay.rapprocher_auto(self.fin, self.db); t = self.tab(); par = {f["numero"]: f for f in t["factures"]}
        self.assertEqual([par[n]["statut"] for n in ("2026-1", "2026-2", "2026-31")], ["payee"] * 3)
        self.assertEqual((par["2026-1"]["delai_reel_jours"], par["2026-1"]["retard_jours"], par["2026-1"]["date_paiement"]), (32, 2, "2026-10-03"))   # payée 2 jours après l'échéance
        self.assertEqual((par["2026-2"]["delai_reel_jours"], par["2026-2"]["retard_jours"]), (19, 0))
        self.assertEqual((par["2026-3"]["statut"], par["2026-3"]["retard_jours"]), ("en_retard", 29))           # échue le 20/10 : 29 jours au 18/11
        self.assertEqual((par["2026-9"]["statut"], par["2026-9"]["retard_jours"]), ("ouverte", 0))              # échéance 19/11 : pas encore échue
        self.assertEqual([f["numero"] for f in t["debiteurs"]][:2], ["2026-3", "2026-4"])                       # le plus en retard d'abord
        self.assertEqual(t["resume"]["encaisse"], 130000 + 195000 + 150000); self.assertEqual(t["resume"]["ouvert"], 1985000 - 475000)
        self.assertIn(("Client Fictif SA", 26, 2), t["delai_moyen"])      # (32 + 19) / 2 arrondi

    def test_ambiguite_deux_factures_de_4800_reste_a_verifier_jusqu_au_choix_humain(self):
        pay.rapprocher_auto(self.fin, self.db); mid = self.mvt(3)
        v = next(x for x in self.tab()["non_rapproches"] if x["id"] == mid)["verif"]
        self.assertEqual((v["motif"], [o["cle"] for o in v["options"]]), ("plusieurs_factures", ["3", "4"]))
        self.assertEqual(pay.confirmer(self.fin, self.db, mid, "4"), 1)
        self.assertEqual(self.sql("SELECT facture_numero,methode,par FROM fin_rapprochement WHERE mouvement_id=?", (mid,)), [("2026-4", "montant_client_date", "humain")])
        self.assertEqual(next(f for f in self.tab()["factures"] if f["numero"] == "2026-4")["statut"], "payee")

    def test_paiement_partiel_propose_avec_le_reste_ouvert_puis_confirme(self):
        mid = self.mvt(5); v = next(x for x in self.tab()["non_rapproches"] if x["id"] == mid)["verif"]
        self.assertEqual(v["motif"], "montant_different"); self.assertEqual((v["options"][0]["lignes"][0]["montant"], v["options"][0]["lignes"][0]["reste"]), (40000, 60000))
        self.assertEqual(pay.confirmer(self.fin, self.db, mid, "6"), 1)
        f = next(f for f in self.tab()["factures"] if f["numero"] == "2026-6"); self.assertEqual((f["statut"], f["paye"], f["du_restant"]), ("partielle", 40000, 60000))

    def test_paiement_groupe_deux_liens_pour_un_virement(self):
        mid = self.mvt(6); v = next(x for x in self.tab()["non_rapproches"] if x["id"] == mid)["verif"]
        self.assertEqual((v["motif"], v["options"][0]["cle"]), ("groupe", "7+8")); self.assertEqual(pay.confirmer(self.fin, self.db, mid, "7+8"), 2)
        self.assertEqual(self.sql("SELECT facture_numero,montant_centimes,methode FROM fin_rapprochement WHERE mouvement_id=? ORDER BY facture_numero", (mid,)),
                         [("2026-7", 200000, "groupe_partiel"), ("2026-8", 100000, "groupe_partiel")])
        self.assertNotIn(mid, [x["id"] for x in self.tab()["non_rapproches"]])

    def test_proposition_devenue_fausse_est_refusee_sans_rien_ecrire(self):
        mid = self.mvt(3); self.assertIsNone(pay.confirmer(self.fin, self.db, mid, "999")); self.assertIsNone(pay.confirmer(self.fin, self.db, mid, "3+4"))
        pay.confirmer(self.fin, self.db, mid, "3"); self.assertIsNone(pay.confirmer(self.fin, self.db, mid, "3"))      # déjà pris : plus de proposition
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_rapprochement"), [(1,)])

    def test_manuel_montants_refus_et_maximum_par_defaut(self):
        sans = self.mvt(7)                                                                                   # 777,00 sans piste
        self.assertEqual(pay.lier(self.fin, self.db, sans, 9, 0), "montant_invalide"); self.assertEqual(pay.lier(self.fin, self.db, sans, 9, -5), "montant_invalide")
        self.assertEqual(pay.lier(self.fin, self.db, sans, 777, 100), "facture_inconnue"); self.assertEqual(pay.lier(self.fin, self.db, 99999, 9, 100), "mouvement_inconnu")
        self.assertEqual(pay.lier(self.fin, self.db, self.mvt(8), 9, 100), "mouvement_inconnu")              # une sortie n'est pas un encaissement
        self.assertEqual(pay.lier(self.fin, self.db, sans, 9, 77701), "depasse_paiement")
        self.assertEqual(pay.lier(self.fin, self.db, sans, 8, 100001), "depasse_paiement" if 100001 > 77700 else "depasse_facture")
        self.assertEqual(pay.lier(self.fin, self.db, self.mvt(6), 8, 100001), "depasse_facture")             # 3 000,00 disponibles mais 1 000,00 dus
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_rapprochement"), [(0,)])
        self.assertEqual(pay.lier(self.fin, self.db, sans, 9, None), "ok")                                   # maximum : 777,00 sur 1 500,00 (après avoir)
        self.assertEqual(self.sql("SELECT montant_centimes,methode,par FROM fin_rapprochement"), [(77700, "manuel", "humain")])
        self.assertEqual(pay.lier(self.fin, self.db, sans, 8, None), "rien_a_affecter")                      # paiement épuisé (777,00 sur 777,00)
        self.assertEqual(pay.lier(self.fin, self.db, sans, 9, None), "deja_lie")
        f = next(f for f in self.tab()["factures"] if f["numero"] == "2026-9"); self.assertEqual((f["statut"], f["du_restant"]), ("partielle", 150000 - 77700))

    def test_manuel_ne_depasse_jamais_le_solde_ni_n_arrondit(self):
        mid = self.mvt(6)
        self.assertEqual(pay.lier(self.fin, self.db, mid, 7, 150000), "ok"); self.assertEqual(pay.lier(self.fin, self.db, mid, 7, 50000), "deja_lie")      # un seul lien actif par paire : annuler pour modifier
        self.assertEqual(pay.lier(self.fin, self.db, mid, 8, 100001), "depasse_facture"); self.assertEqual(pay.lier(self.fin, self.db, mid, 8, 100000), "ok")
        self.assertEqual(pay.lier(self.fin, self.db, mid, 8, 1), "deja_lie"); self.assertEqual(pay.lier(self.fin, self.db, mid, 9, 50000), "ok")
        self.assertEqual(pay.lier(self.fin, self.db, mid, 6, 1), "depasse_paiement"); self.assertEqual(pay.lier(self.fin, self.db, mid, 6, None), "rien_a_affecter")      # 3 000,00 entièrement affectés (1 500 + 1 000 + 500)

    def test_annulation_remet_a_rapprocher_garde_la_trace_et_ne_repropose_plus_automatiquement(self):
        pay.rapprocher_auto(self.fin, self.db); lien = self.sql("SELECT id,mouvement_id FROM fin_rapprochement WHERE facture_numero='2026-2'")[0]
        self.assertTrue(pay.annuler(self.fin, lien[0])); self.assertFalse(pay.annuler(self.fin, lien[0])); self.assertFalse(pay.annuler(self.fin, 9999))
        self.assertEqual(self.sql("SELECT statut,annule_le IS NOT NULL FROM fin_rapprochement WHERE id=?", (lien[0],)), [("annule", 1)])
        t = self.tab(); self.assertEqual(next(f for f in t["factures"] if f["numero"] == "2026-2")["statut"], "en_retard")
        self.assertIn(lien[1], [x["id"] for x in t["non_rapproches"]]); self.assertEqual(t["resume"]["auto_n"], 0)       # pas reproposé
        self.assertEqual(pay.rapprocher_auto(self.fin, self.db), 0)
        self.assertEqual(pay.lier(self.fin, self.db, lien[1], 2, None), "ok")                                                  # mais l'humain peut le refaire
        self.assertEqual(self.sql("SELECT statut FROM fin_rapprochement WHERE facture_numero='2026-2' ORDER BY id"), [("annule",), ("actif",)])

    def test_une_ligne_de_rapprochement_ne_se_modifie_pas(self):
        pay.rapprocher_auto(self.fin, self.db)
        c = sqlite3.connect(self.fin)
        try:
            for q in ("UPDATE fin_rapprochement SET montant_centimes=1", "UPDATE fin_rapprochement SET facture_numero='x'", "UPDATE fin_rapprochement SET methode='manuel'",
                      "UPDATE fin_rapprochement SET statut='actif', annule_le=NULL"):
                with self.assertRaises(sqlite3.Error, msg=q): c.execute(q)
            c.execute("UPDATE fin_rapprochement SET statut='annule', annule_le='2026-11-18T10:00:00Z' WHERE id=1"); c.commit()
            with self.assertRaises(sqlite3.Error): c.execute("UPDATE fin_rapprochement SET statut='actif', annule_le=NULL WHERE id=1")       # annulé = définitif
            with self.assertRaises(sqlite3.Error): c.execute("INSERT INTO fin_rapprochement(mouvement_id,facture_id,facture_numero,montant_centimes,methode,par,statut,cree_le) VALUES(1,1,'x',0,'manuel','humain','actif','2026-11-18T10:00:00Z')")
            with self.assertRaises(sqlite3.Error): c.execute("INSERT INTO fin_rapprochement(mouvement_id,facture_id,facture_numero,montant_centimes,methode,par,statut,cree_le) VALUES(1,1,'x',5,'magie','humain','actif','2026-11-18T10:00:00Z')")
        finally: c.close()

    def test_un_paiement_ne_peut_pas_etre_lie_deux_fois_a_la_meme_facture_au_meme_moment(self):
        mid = self.mvt(6); self.assertEqual(pay.lier(self.fin, self.db, mid, 7, 100000), "ok")
        c = sqlite3.connect(self.fin)
        try:
            with self.assertRaises(sqlite3.IntegrityError): c.execute("INSERT INTO fin_rapprochement(mouvement_id,facture_id,facture_numero,montant_centimes,methode,par,statut,cree_le) VALUES(?,7,'2026-7',5,'manuel','humain','actif','2026-11-18T10:00:00Z')", (mid,))
        finally: c.close()

    def test_supprimer_un_releve_retire_ses_mouvements_et_leurs_rapprochements(self):
        pay.rapprocher_auto(self.fin, self.db); self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_rapprochement"), [(3,)])
        releves.supprimer(self.fin, 1)
        self.assertEqual((self.sql("SELECT COUNT(*) FROM fin_rapprochement"), self.sql("SELECT COUNT(*) FROM fin_mouvement")), ([(0,)], [(0,)]))
        self.importe(); self.assertEqual(pay.rapprocher_auto(self.fin, self.db), 3)            # réimport : tout est retrouvé

    def test_retour_arriere_du_schema_supprime_la_table_f2_puis_migration_la_recree(self):
        self.assertIn("fin_rapprochement", schema.tables(self.fin)); schema.rollback(self.fin); self.assertEqual(schema.tables(self.fin), [])
        self.assertEqual(schema.migrate(self.fin), schema.VERSION); self.assertIn("fin_rapprochement", schema.tables(self.fin))

    def test_migration_additive_les_donnees_du_lot_f1_survivent_au_passage_en_v3(self):
        schema.rollback(self.fin); c = sqlite3.connect(self.fin)
        for v, stmts in schema.MIGRATIONS[:2]:
            for s in stmts: c.execute(s)
        c.execute("INSERT INTO fin_meta(key,value) VALUES('schema_version',2)"); c.commit(); c.close()
        self.assertEqual(schema.version(self.fin), 2); self.assertEqual(schema.migrate(self.fin), schema.VERSION); self.assertEqual(schema.migrate(self.fin), schema.VERSION)

    def test_la_base_de_facturation_n_a_aucune_table_fin(self):
        pay.rapprocher_auto(self.fin, self.db)
        self.assertEqual(self.sql("SELECT name FROM sqlite_master WHERE name LIKE 'fin\\_%' ESCAPE '\\'", base=self.db), [])

    def test_journal_codes_et_compteurs_seulement(self):
        pay.rapprocher_auto(self.fin, self.db); pay.confirmer(self.fin, self.db, self.mvt(3), "3"); pay.lier(self.fin, self.db, self.mvt(7), 9, None)
        pay.annuler(self.fin, 1); pay.rapprocher_auto(self.fin, self.db)
        rows = self.sql("SELECT action,compteur,empreinte FROM fin_journal WHERE action LIKE 'rapprochement%' ORDER BY id")
        self.assertEqual([r[0] for r in rows], ["rapprochement_auto", "rapprochement_confirme", "rapprochement_manuel", "rapprochement_annule"])
        self.assertEqual([r[1] for r in rows], [3, 1, 1, 1]); self.assertTrue(all(r[2] is None for r in rows))
        texte = repr(self.sql("SELECT * FROM fin_journal"))
        for marque in ("Client Fictif", "Dupont", "2026-31", "RF", "1300", "Virement", "F2-00", "Facture"): self.assertNotIn(marque, texte)
        with self.assertRaises(ValueError): journal.log(self.fin, "rapprochement_auto", compteur="2026-1")       # le journal refuse tout texte

    def test_parse_montant(self):
        for t, n in (("1250.50", 125050), ("1'250.5", 125050), ("1 250,50", 125050), ("300", 30000), ("0.05", 5), ("1’000", 100000)): self.assertEqual(pay.parse_montant(t), n, t)
        for t in ("", "abc", "-5", "0", "0.00", "12.345", "1e3", "1.2.3", None): self.assertIsNone(pay.parse_montant(t), t)


class Ecran(Base):
    def setUp(self):
        super().setUp()
        self._sock = socket.socket.connect
        def refuse(*a, **k): raise AssertionError("accès réseau interdit")
        socket.socket.connect = refuse
        self._jour = mock.patch("app.billing_rules.local_today", return_value=date(2026, 11, 18)); self._jour.start()
        self.c = m.APP.test_client()
        self.assertEqual(self.c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code, 302)

    def tearDown(self):
        self._jour.stop(); socket.socket.connect = self._sock; super().tearDown()

    def txt(self, r): return html.unescape(r.get_data(as_text=True))
    def page(self): return self.txt(self.c.get("/fin-annee/paiements"))
    def depose(self):
        self.c.post("/fin-annee/releves/compte", data={"iban": fx.IBAN_ESPACES})
        return self.c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(f2.camt_f2()), "r.xml")}, content_type="multipart/form-data")
    def post(self, u, **d): return self.c.post(u, data=d, follow_redirects=True)

    def test_drapeau_eteint_404_meme_hors_connexion_et_rien_cree(self):
        os.environ.pop("FIN_ANNEE_ENABLED", None); anon = m.APP.test_client()
        for u in ("/fin-annee/paiements",):
            self.assertEqual((self.c.get(u).status_code, anon.get(u).status_code), (404, 404))
        for u in ("/fin-annee/paiements/auto", "/fin-annee/paiements/confirmer", "/fin-annee/paiements/lier", "/fin-annee/paiements/1/annuler"):
            self.assertEqual((self.c.post(u).status_code, anon.post(u).status_code), (404, 404), u)
        self.assertFalse(os.path.exists(self.fin))

    def test_garde_d_acces_et_methodes(self):
        anon = m.APP.test_client(); self.assertEqual(anon.get("/fin-annee/paiements").status_code, 302)
        for u in ("/fin-annee/paiements/auto", "/fin-annee/paiements/confirmer", "/fin-annee/paiements/lier", "/fin-annee/paiements/1/annuler"):
            self.assertEqual(anon.post(u).status_code, 302, u); self.assertEqual(self.c.get(u).status_code, 405, u)

    def test_page_sans_releve_dit_que_tout_apparait_non_paye(self):
        h = self.page(); self.assertIn("Paiements et factures", h); self.assertIn("Aucun relevé importé", h); self.assertIn("apparaissent comme non payées", h)
        self.assertIn("2026-9", h); self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_rapprochement"), [(0,)])

    def test_parcours_complet_par_l_ecran(self):
        self.depose(); h = self.page()
        self.assertIn("jusqu'au 30.11.2026", h) if "jusqu'au 30.11.2026" in h else self.assertIn("relevés importés jusqu'au", h)
        for t in ("3 paiements peuvent être rapprochés sans risque", "Rapprocher automatiquement (3)", "Paiements à rapprocher", "Débiteurs ouverts", "Factures émises", "À vérifier",
                  "Confirmer ce rapprochement", "Choisir la facture à la main", "factures de ce client ont exactement ce montant"):
            self.assertIn(t, h, t)
        h = self.post("/fin-annee/paiements/auto").get_data(as_text=True); h = html.unescape(h)
        self.assertIn("3 paiements rapprochés automatiquement", h); self.assertIn("Aucun rapprochement automatique à faire", h)
        self.assertIn("Payée", h); self.assertIn("jours de retard", h); self.assertIn("Annuler", h)
        self.assertIn("Aucun paiement de plus à rapprocher automatiquement", html.unescape(self.post("/fin-annee/paiements/auto").get_data(as_text=True)))
        # confirmation d'une proposition par l'écran, puis proposition périmée
        mid = self.sql("SELECT id FROM fin_mouvement WHERE position=3")[0][0]
        self.assertIn("Rapprochement confirmé (1 facture)", html.unescape(self.post("/fin-annee/paiements/confirmer", mouvement_id=str(mid), cle="3").get_data(as_text=True)))
        self.assertIn("n'est plus valable", html.unescape(self.post("/fin-annee/paiements/confirmer", mouvement_id=str(mid), cle="3").get_data(as_text=True)))
        self.assertIn("n'est plus valable", html.unescape(self.post("/fin-annee/paiements/confirmer", mouvement_id="abc", cle="3").get_data(as_text=True)))
        # rapprochement à la main : refus lisibles, puis succès, puis annulation
        sans = self.sql("SELECT id FROM fin_mouvement WHERE position=7")[0][0]
        self.assertIn("Choisir d'abord la facture", html.unescape(self.post("/fin-annee/paiements/lier", mouvement_id=str(sans), facture_id="").get_data(as_text=True)))
        self.assertIn("Montant invalide", html.unescape(self.post("/fin-annee/paiements/lier", mouvement_id=str(sans), facture_id="9", montant="abc").get_data(as_text=True)))
        self.assertIn("dépasse ce qu'il reste de ce paiement", html.unescape(self.post("/fin-annee/paiements/lier", mouvement_id=str(sans), facture_id="9", montant="800").get_data(as_text=True)))
        self.assertIn("Rapprochement enregistré à la main", html.unescape(self.post("/fin-annee/paiements/lier", mouvement_id=str(sans), facture_id="9", montant="100,50").get_data(as_text=True)))
        self.assertEqual(self.sql("SELECT montant_centimes FROM fin_rapprochement WHERE methode='manuel'"), [(10050,)])
        lien = self.sql("SELECT id FROM fin_rapprochement WHERE methode='manuel'")[0][0]
        self.assertIn("Rapprochement annulé", html.unescape(self.post("/fin-annee/paiements/%d/annuler" % lien).get_data(as_text=True)))
        self.assertIn("n'existe plus ou est déjà annulé", html.unescape(self.post("/fin-annee/paiements/%d/annuler" % lien).get_data(as_text=True)))
        self.assertEqual(self.sql("SELECT statut FROM fin_rapprochement WHERE id=?", (lien,)), [("annule",)])

    def test_page_dans_les_deux_tailles_sans_ressource_externe_ni_jargon(self):
        self.depose(); pay.rapprocher_auto(self.fin, self.db); h = self.page()
        self.assertNotRegex(h, r'(?:src|href|action)="https?://'); self.assertNotIn("@import", h)
        for jargon in ("camt", "sha256", "SHA-256", "ISO 20022", "Traceback", "fin_rapprochement", "montant_client_date", "numero_montant", "groupe_partiel", "None"):
            self.assertNotIn(jargon, h, jargon)
        self.assertIn("référence de paiement", h); self.assertIn("numéro de facture dans le message", h)
        self.assertEqual(self.c.get("/fin-annee/paiements").headers["Content-Security-Policy"].count("nonce-"), 1)

    def test_le_menu_et_les_pages_voisines_marchent_et_le_lien_vers_les_paiements_existe(self):
        self.assertIn('href="/fin-annee/paiements"', self.txt(self.c.get("/fin-annee"))); self.assertIn('href="/fin-annee"', self.page())
        h = self.txt(self.c.get("/")); self.assertIn("Fin d'année", h); self.assertIn("--ico:url", h[h.index('id="finAnneeCss"'):h.index('id="finAnneeCss"') + 600])

    def test_base_de_facturation_illisible_message_clair_sans_planter(self):
        self.depose()
        with mock.patch("app.fin_annee.paiements.facturation.factures", side_effect=sqlite3.OperationalError("unable to open database file")):
            r = self.c.get("/fin-annee/paiements"); h = self.txt(r)
            self.assertEqual(r.status_code, 200); self.assertIn("Impossible de lire", h); self.assertIn("Rien n'a été modifié", h); self.assertNotIn("unable to open", h)
            self.assertIn("Action impossible", self.txt(self.c.post("/fin-annee/paiements/auto", follow_redirects=True)))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_rapprochement"), [(0,)])

    def test_confidentialite_rien_de_financier_dans_la_table_audit_les_journaux_ni_hors_des_bases(self):
        self.depose(); self.post("/fin-annee/paiements/auto"); self.page()
        c = sqlite3.connect(self.db); audit = repr(c.execute("SELECT * FROM audit").fetchall()); c.close()
        for marque in ("Client Fictif", "Dupont", "2026-31", "1300", "rapprochement", "F2-00"): self.assertNotIn(marque, audit)
        for racine, _, fichiers in os.walk(self.tmp):
            for f in fichiers:
                if f.endswith((".db", "-wal", "-shm", "-journal")): continue
                self.assertNotIn(b"Client Fictif", lire(os.path.join(racine, f), "rb"), f)

    def sql(self, q, a=()):
        c = sqlite3.connect(self.fin)
        try: return c.execute(q, a).fetchall()
        finally: c.close()


class SansReseau(unittest.TestCase):
    def test_les_nouveaux_fichiers_n_importent_aucun_module_reseau(self):
        import ast
        interdits = {"socket", "ssl", "http", "urllib", "urllib3", "requests", "httpx", "aiohttp", "smtplib", "subprocess", "asyncio", "ctypes"}
        for nom in ("facturation.py", "regles.py", "service.py", "__init__.py"):
            src = lire(os.path.join(ROOT, "app", "fin_annee", "paiements", nom))
            for n in ast.walk(ast.parse(src)):
                for mod in ([a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""] if isinstance(n, ast.ImportFrom) else []):
                    self.assertNotIn(mod.split(".")[0], interdits, (nom, mod))


if __name__ == "__main__":
    unittest.main()
