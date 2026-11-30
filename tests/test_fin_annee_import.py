"""BFA-F1 : import des relevés UBS (camt.053 et CSV UBS), contrôle d'intégrité, idempotence, rejets, suppression, écran « Relevés UBS », aucun réseau.
Données FICTIVES (tests/fixtures_fin_annee.py), bases jetables dans un dossier temporaire. Run:  python -m unittest tests.test_fin_annee_import
Ce que ces tests ne prouvent pas : la lecture d'un VRAI export UBS (profil CSV et détails camt « à confirmer sur un vrai relevé »)."""
import hashlib, html, io, os, re, shutil, socket, sqlite3, tempfile, unittest

from app.fin_annee import schema, journal
from app.fin_annee.importation import service, iban as ibanlib
from app.fin_annee.importation.lecture import Refus, lire
from app.fin_annee.importation.montants import parse_date, parse_montant, qrr_valide
from app.fin_annee.importation.normalisation import nettoyer
from app.fin_annee.importation.csv_profil import montant_strict, ErreurLigne
from app.fin_annee.importation.modele import ErreurFormat
from tests import fixtures_fin_annee as fx
from tests.test_fin_annee import Base


class SansReseau(unittest.TestCase):
    """Pendant chaque test de ce fichier, toute ouverture de connexion réseau fait échouer le test."""
    def setUp(self):
        self._sock = socket.socket.connect
        def refuse(*a, **k): raise AssertionError("accès réseau interdit")
        socket.socket.connect = refuse
        self._rep = os.environ.get("TMPDIR")

    def tearDown(self):
        socket.socket.connect = self._sock


class Outils(SansReseau):
    def test_montants_en_centimes_sans_flottant(self):
        for t, v in (("1'234.50", 123450), ("1.234,50", 123450), ("-12,5", -1250), ("(10.00)", -1000), ("12.00-", -1200), ("0", 0)):
            self.assertEqual(parse_montant(t), v, t)
        for t in ("abc", "", "1,2,3", "0,125", "１２"): self.assertRaises(ErreurFormat, parse_montant, t)
        self.assertEqual(montant_strict("1'234.50", "."), 123450); self.assertEqual(montant_strict("-0.05", "."), -5)
        for t in ("1.2.3", "12.345", "--1", "1 2"): self.assertRaises(ErreurLigne, montant_strict, t, ".")

    def test_dates_jour_avant_mois(self):
        self.assertEqual(parse_date("31.10.2026"), "2026-10-31"); self.assertEqual(parse_date("2026-10-31T10:00:00"), "2026-10-31")
        self.assertRaises(ErreurFormat, parse_date, "31.02.2026"); self.assertRaises(ErreurFormat, parse_date, "n'importe quoi")

    def test_reference_qr_et_nettoyage_du_libelle(self):
        r = fx.qrr(7); self.assertTrue(qrr_valide(r)); self.assertFalse(qrr_valide(r[:-1] + str((int(r[-1]) + 1) % 10)))
        propre, mode, ref = nettoyer("Achat carte débit Café Imaginaire " + r)
        self.assertEqual((propre, mode, ref), ("Café Imaginaire", "carte", r))

    def test_iban_fictif_valide_et_controle(self):
        self.assertTrue(ibanlib.valide(fx.IBAN)); self.assertTrue(ibanlib.valide(fx.IBAN_ESPACES)); self.assertFalse(ibanlib.valide(fx.IBAN[:-1] + "0" if fx.IBAN[-1] != "0" else fx.IBAN[:-1] + "1"))
        self.assertFalse(ibanlib.valide("CH12")); self.assertEqual(ibanlib.fin(fx.IBAN_ESPACES), fx.IBAN[-4:])


class LectureCamt(SansReseau):
    def test_nominal_soldes_et_mouvements(self):
        l = lire(fx.camt_octobre())
        self.assertEqual((l.format, l.controle, l.solde_ouverture, l.solde_cloture, l.ignorees), ("camt053", "ok", 4125000, 5503700, 1))
        self.assertEqual(len(l.transactions), 6); self.assertEqual((l.periode_debut, l.periode_fin), ("2026-10-01", "2026-10-31"))
        self.assertEqual(sum(t.montant_centimes for t in l.transactions), 5503700 - 4125000)
        self.assertEqual(l.transactions[0].reference, fx.qrr(2026100201)); self.assertEqual(l.transactions[0].type_reference, "QRR")
        self.assertEqual(l.transactions[0].contrepartie, "Client Fictif SA")

    def test_l_iban_n_entre_dans_aucune_cle(self):
        l = lire(fx.camt_octobre())
        for t in l.transactions: self.assertNotIn(fx.IBAN, t.cle_dedup); self.assertEqual(t.compte, "ubs")

    def test_deux_paiements_identiques_le_meme_jour_restent_deux(self):
        l = lire(fx.camt_octobre()); cafe = [t for t in l.transactions if "Café" in t.libelle]
        self.assertEqual([t.rang_jour for t in cafe], [1, 2]); self.assertEqual(len({t.identifiant for t in l.transactions}), 6)

    def test_ecart_de_solde_rejete(self):
        d = fx.camt(fx.stmt(fx.ecritures_octobre(), fx.OUVERTURE_OCTOBRE, "2026-10-01", "2026-10-31", cloture=5503701))
        with self.assertRaises(Refus) as r: lire(d)
        self.assertEqual(r.exception.codes, [("ecart_solde", 1)])

    def test_plusieurs_releves_chaines_et_chaine_rompue(self):
        a = fx.stmt([fx.ecriture("2026-09-10", 10000, "Premier")], 100000, "2026-09-01", "2026-09-30", identifiant="A")
        b = fx.stmt([fx.ecriture("2026-10-10", -2500, "Second")], 110000, "2026-10-01", "2026-10-31", identifiant="B")
        l = lire(fx.camt(a, b)); self.assertEqual((l.solde_ouverture, l.solde_cloture, len(l.transactions)), (100000, 107500, 2))
        casse = fx.stmt([fx.ecriture("2026-10-10", -2500, "Second")], 111000, "2026-10-01", "2026-10-31", identifiant="B")
        with self.assertRaises(Refus) as r: lire(fx.camt(a, casse))
        self.assertIn(("ouverture_differente_precedent", 1), r.exception.codes)

    def test_date_hors_periode_et_devise(self):
        d = fx.camt(fx.stmt([fx.ecriture("2026-11-02", 100, "Trop tard")], 0, "2026-10-01", "2026-10-31"))
        with self.assertRaises(Refus) as r: lire(d)
        self.assertEqual(r.exception.codes, [("date_hors_periode", 1)])
        eur = fx.camt(fx.stmt([fx.ecriture("2026-10-10", 100, "Euro")], 0, "2026-10-01", "2026-10-31", devise="EUR"))
        self.assertEqual(lire(eur).devise, "EUR")             # lu ; c'est le service qui refuse tout ce qui n'est pas CHF (voir Service)

    def test_xml_dangereux_ou_invalide_refuse_avec_un_code(self):
        casos = {fx.camt(fx.stmt([], 0, "2026-10-01", "2026-10-31"), doctype=True): "xml_entite_refusee", b"<Document><oups>": "xml_mal_forme", b"<Autre/>": "pas_camt053",
                 b"<Document><BkToCstmrStmt></BkToCstmrStmt></Document>": "aucun_releve", b"": "fichier_vide", b"   \n": "fichier_vide",
                 b"%PDF-1.4 ...": "pdf_illisible"}      # BILL-RC53 : les PDF sont désormais lus ; un PDF abîmé est refusé comme tel (avant : format_inconnu)
        for d, code in casos.items():
            with self.subTest(code=code):
                with self.assertRaises(Refus) as r: lire(d)
                self.assertEqual(r.exception.codes[0][0], code)

    def test_fichier_trop_gros(self):
        with self.assertRaises(Refus) as r: lire(b"<" + b" " * (10 * 1024 * 1024 + 1))
        self.assertEqual(r.exception.codes, [("fichier_trop_volumineux", 1)])

    def test_aucune_valeur_du_fichier_dans_le_message_d_erreur(self):
        d = fx.camt(fx.stmt([fx.ecriture("2026-10-10", 100, "SecretLibelleXYZ")], 0, "2026-10-01", "2026-10-31", cloture=777))
        with self.assertRaises(Refus) as r: lire(d)
        for marque in ("SecretLibelleXYZ", fx.IBAN, "7.77", "777"): self.assertNotIn(marque, str(r.exception) + repr(r.exception.codes))

    def test_non_verifiable_sans_soldes(self):
        x = fx.camt(fx.stmt([fx.ecriture("2026-10-10", 100, "Sans soldes")], 0, "2026-10-01", "2026-10-31")).decode()
        x = re.sub(r"<Bal>.*?</Bal>", "", x).encode()
        l = lire(x); self.assertEqual((l.controle, l.solde_ouverture, l.solde_cloture), ("non_verifiable", None, None)); self.assertEqual(len(l.transactions), 1)


class LectureCsv(SansReseau):
    def test_nominal_trois_langues_et_memes_mouvements_que_le_camt(self):
        ref = [(t.date, t.montant_centimes) for t in lire(fx.camt_octobre()).transactions]
        for lg in ("fr", "en", "de"):
            with self.subTest(langue=lg):
                l = lire(fx.csv_octobre(lg))
                self.assertEqual((l.format, l.controle, l.solde_ouverture, l.solde_cloture, l.version), ("csv", "ok", 4125000, 5503700, "ubs-" + lg))
                self.assertEqual(sorted((t.date, t.montant_centimes) for t in l.transactions), sorted(ref))
                self.assertEqual(l.iban_empreinte, ibanlib.empreinte(fx.IBAN))

    def test_ordre_du_plus_recent_au_plus_ancien_ou_inverse(self):
        mv = [e for e in fx.ecritures_octobre() if e["statut"] == "BOOK"]; s, lignes = fx.OUVERTURE_OCTOBRE, []
        for e in mv:
            s += e["montant"]; lignes.append(fx.ligne_csv(e["date"], e["montant"], s, e["libelle"] or e["nom"]))
        self.assertEqual(lire(fx.csv_ubs(lignes, fx.OUVERTURE_OCTOBRE, s)).controle, "ok")          # ancien -> récent
        self.assertEqual(lire(fx.csv_ubs(lignes[::-1], fx.OUVERTURE_OCTOBRE, s)).controle, "ok")    # récent -> ancien

    def test_encodage_cp1252_et_dates_jj_mm_aaaa_et_apostrophes(self):
        lignes = [fx.ligne_csv("31.10.2026", -1234567, 1000000 - 1234567 + 1234567 - 1234567 + 0, "Café du Marché fictif").replace("-12345.67", "-12'345.67")]
        # solde courant = ouverture + montant ; ouverture 13'234.56 -> clôture 888.89
        o, m = 1323456, -1234567
        lignes = [fx.ligne_csv("31.10.2026", m, o + m, "Café du Marché fictif").replace("-12345.67", "-12'345.67")]
        d = fx.csv_ubs(lignes, o, o + m, encodage="cp1252")
        l = lire(d); self.assertEqual((l.transactions[0].montant_centimes, l.transactions[0].libelle, l.transactions[0].date), (-1234567, "Café du Marché fictif", "2026-10-31"))

    def test_debit_avec_ou_sans_signe_moins(self):
        o = 500000; lignes = [fx.ligne_csv("2026-10-05", -10000, o - 10000, "Sans signe", signe_debit="")]
        self.assertEqual(lire(fx.csv_ubs(lignes, o, o - 10000)).transactions[0].montant_centimes, -10000)

    def test_lignes_de_detail_d_une_ecriture_groupee_ignorees(self):
        o = 100000
        lignes = [fx.ligne_csv("2026-10-05", -3000, o - 3000, "Paiements groupés fictifs"), fx.ligne_csv("2026-10-05", None, None, "Détail 1", sous=1000), fx.ligne_csv("2026-10-05", None, None, "Détail 2", sous=2000)]
        l = lire(fx.csv_ubs(lignes, o, o - 3000)); self.assertEqual((len(l.transactions), l.ignorees, l.controle), (1, 2, "ok"))

    def test_rejets_par_code_sans_contenu(self):
        o = 100000; bonne = fx.ligne_csv("2026-10-05", -3000, o - 3000, "SecretLibelleXYZ")
        for nom, ligne, code in (("date", bonne.replace("2026-10-05", "pas-une-date"), "date_illisible"), ("montant", bonne.replace("-30.00", "30.00.00"), "montant_illisible"),
                                 ("devise", bonne.replace("CHF", "chf1"), "devise_invalide")):
            with self.subTest(nom):
                with self.assertRaises(Refus) as r: lire(fx.csv_ubs([ligne], o, o - 3000))
                self.assertEqual(r.exception.codes[0][0], code); self.assertNotIn("SecretLibelleXYZ", repr(r.exception.codes))

    def test_ecart_de_solde_et_solde_de_ligne_incoherent(self):
        o = 100000; l1 = fx.ligne_csv("2026-10-05", -3000, o - 3000, "Un")
        with self.assertRaises(Refus) as r: lire(fx.csv_ubs([l1], o, o - 3001))
        self.assertIn(("ecart_solde", 1), r.exception.codes)
        with self.assertRaises(Refus) as r: lire(fx.csv_ubs([fx.ligne_csv("2026-10-05", -3000, o - 2999, "Un")], o, o - 3000))
        self.assertTrue({c for c, _ in r.exception.codes} & {"solde_ligne_incoherent", "ecart_solde"})

    def test_sans_iban_ou_en_tete_inconnu_ou_sans_mouvement(self):
        o = 100000; l1 = fx.ligne_csv("2026-10-05", -3000, o - 3000, "Un")
        with self.assertRaises(Refus) as r: lire(fx.csv_ubs([l1], o, o - 3000, sans_iban=True))
        self.assertEqual(r.exception.codes, [("iban_absent", 1)])
        with self.assertRaises(Refus) as r: lire(b"a;b;c\r\n1;2;3\r\n")
        self.assertEqual(r.exception.codes, [("profil_ubs_non_reconnu", 1)])
        with self.assertRaises(Refus) as r: lire(fx.csv_ubs([], o, o))
        self.assertEqual(r.exception.codes[0][0], "aucune_ligne")

    def test_sans_soldes_du_fichier_non_verifiable_si_pas_de_solde_courant(self):
        o = 100000; l1 = fx.ligne_csv("2026-10-05", -3000, None, "Un")
        l = lire(fx.csv_ubs([l1], o, o - 3000, preambule_soldes=False)); self.assertEqual(l.controle, "non_verifiable")

    def test_devise_euro_refusee_et_octets_nuls(self):
        o = 100000
        with self.assertRaises(Refus) as r: lire(fx.csv_ubs([fx.ligne_csv("2026-10-05", -3000, o - 3000, "Un", devise="EUR")], o, o - 3000, devise="EUR"))
        self.assertEqual(r.exception.codes[0][0], "devise_incoherente")
        with self.assertRaises(Refus) as r: lire(b"abc;def\x00ghi")
        self.assertEqual(r.exception.codes, [("format_inconnu", 1)])


class Service(SansReseau):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp(); self.db = os.path.join(self.tmp, "fin-annee.db"); schema.migrate(self.db)
        self.assertTrue(service.configurer_iban(self.db, fx.IBAN_ESPACES))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True); super().tearDown()

    def n(self, table):
        c = sqlite3.connect(self.db); v = c.execute("SELECT COUNT(*) FROM " + table).fetchone()[0]; c.close(); return v

    def test_import_camt_puis_meme_fichier_zero_nouveau(self):
        r = service.importer(self.db, fx.camt_octobre())
        self.assertEqual((r.statut, r.nb_lus, r.nb_nouveaux, r.nb_doublons, r.nb_ignorees, r.controle, r.ouverture, r.cloture), ("importe", 6, 6, 0, 1, "ok", 4125000, 5503700))
        self.assertEqual(self.n("fin_mouvement"), 6)
        r2 = service.importer(self.db, fx.camt_octobre()); self.assertEqual((r2.statut, r2.nb_nouveaux), ("deja_importe", 0))
        self.assertEqual((self.n("fin_mouvement"), self.n("fin_import")), (6, 1))

    def test_import_csv_puis_meme_fichier_zero_nouveau(self):
        d = fx.csv_octobre("en"); r = service.importer(self.db, d)
        self.assertEqual((r.statut, r.nb_nouveaux, r.controle), ("importe", 6, "ok")); self.assertEqual(service.importer(self.db, d).statut, "deja_importe"); self.assertEqual(self.n("fin_mouvement"), 6)

    def test_export_qui_recoupe_n_ajoute_que_les_nouveaux_mouvements(self):
        e = fx.ecritures_octobre()
        a = fx.camt(fx.stmt(e[:3], fx.OUVERTURE_OCTOBRE, "2026-10-01", "2026-10-15"))
        o2 = fx.OUVERTURE_OCTOBRE + sum(x["montant"] for x in e[:2])             # recoupe : repart avant la fin du premier
        b = fx.camt(fx.stmt(e[2:6], o2, "2026-10-12", "2026-10-31"))
        self.assertEqual(service.importer(self.db, a).nb_nouveaux, 3)
        r = service.importer(self.db, b); self.assertEqual((r.statut, r.nb_lus, r.nb_doublons, r.nb_nouveaux), ("importe", 4, 1, 3)); self.assertEqual(self.n("fin_mouvement"), 6)

    def test_autre_format_meme_periode_refuse_pour_ne_pas_compter_deux_fois(self):
        service.importer(self.db, fx.camt_octobre()); r = service.importer(self.db, fx.csv_octobre())
        self.assertEqual((r.statut, r.rejets[0][0]), ("rejete", "autre_format_meme_periode")); self.assertEqual(self.n("fin_mouvement"), 6)

    def test_rejet_n_ecrit_rien_et_donne_un_code_et_un_message_clair(self):
        d = fx.camt(fx.stmt(fx.ecritures_octobre(), fx.OUVERTURE_OCTOBRE, "2026-10-01", "2026-10-31", cloture=1))
        r = service.importer(self.db, d)
        self.assertEqual((r.statut, [c for c, _, _ in r.rejets]), ("rejete", ["ecart_solde"])); self.assertIn("soldes", r.rejets[0][2])
        self.assertEqual((self.n("fin_mouvement"), self.n("fin_import")), (0, 0))

    def test_mauvais_compte_et_compte_non_configure_et_devise_non_chf(self):
        autre = fx.camt(fx.stmt([fx.ecriture("2026-10-10", 100, "X")], 0, "2026-10-01", "2026-10-31", iban=fx.IBAN_AUTRE))
        self.assertEqual(service.importer(self.db, autre).rejets[0][0], "iban_inattendu")
        eur = fx.camt(fx.stmt([fx.ecriture("2026-10-10", 100, "X")], 0, "2026-10-01", "2026-10-31", devise="EUR"))
        self.assertEqual(service.importer(self.db, eur).rejets[0][0], "devise_non_chf")
        vierge = os.path.join(self.tmp, "autre.db"); schema.migrate(vierge)
        self.assertEqual(service.importer(vierge, fx.camt_octobre()).rejets[0][0], "iban_non_configure")
        self.assertEqual(self.n("fin_mouvement"), 0)

    def test_configuration_du_compte_refuse_un_iban_invalide_ou_etranger(self):
        for t in ("n'importe quoi", fx.IBAN[:-1] + "0", "DE89370400440532013000"):
            if t == fx.IBAN[:-1] + "0" and ibanlib.valide(t): continue
            self.assertFalse(service.configurer_iban(self.db, t), t)
        self.assertEqual(service.compte_attendu(self.db)[1], fx.IBAN[-4:])

    def test_l_iban_n_est_jamais_stocke_en_clair(self):
        service.importer(self.db, fx.camt_octobre()); service.importer(self.db, fx.csv_octobre("de"))
        brut = open(self.db, "rb").read()
        for marque in (fx.IBAN.encode(), fx.IBAN_ESPACES.encode(), fx.IBAN[2:].encode()): self.assertNotIn(marque, brut)

    def test_suppression_d_un_import_retire_ses_mouvements_puis_reimport_possible(self):
        service.importer(self.db, fx.camt_octobre()); iid = service.lister(self.db)[0]["id"]
        self.assertEqual(service.supprimer(self.db, iid), 6); self.assertEqual((self.n("fin_mouvement"), self.n("fin_import")), (0, 0))
        self.assertIsNone(service.supprimer(self.db, iid))
        self.assertEqual(service.importer(self.db, fx.camt_octobre()).nb_nouveaux, 6)

    def test_fichier_depose_par_chemin_supprime_apres_lecture_meme_refuse(self):
        ok, mauvais = os.path.join(self.tmp, "releve.xml"), os.path.join(self.tmp, "casse.xml")
        open(ok, "wb").write(fx.camt_octobre()); open(mauvais, "wb").write(b"<Document><oups>")
        self.assertEqual(service.importer_depuis_fichier(self.db, ok).statut, "importe"); self.assertFalse(os.path.exists(ok))
        self.assertEqual(service.importer_depuis_fichier(self.db, mauvais).statut, "rejete"); self.assertFalse(os.path.exists(mauvais))
        self.assertEqual(service.importer_depuis_fichier(self.db, os.path.join(self.tmp, "absent.xml")).statut, "rejete")

    def test_seule_l_empreinte_reste_dans_le_journal(self):
        d = fx.camt_octobre(); service.importer(self.db, d); service.importer(self.db, d)
        service.importer(self.db, b"<Document><oups>"); iid = service.lister(self.db)[0]["id"]; service.supprimer(self.db, iid)
        c = sqlite3.connect(self.db); lignes = c.execute("SELECT action,compteur,empreinte FROM fin_journal WHERE action LIKE 'import_%' ORDER BY id").fetchall(); c.close()
        self.assertEqual([a for a, _, _ in lignes], ["import_ok", "import_deja_connu", "import_rejete", "import_supprime"])
        self.assertEqual(lignes[0][2], hashlib.sha256(d).hexdigest()); self.assertEqual(lignes[3][2], lignes[0][2]); self.assertEqual((lignes[0][1], lignes[1][1], lignes[3][1]), (6, 0, 6))

    def test_donnees_reconnaissables_absentes_du_journal_et_des_codes(self):
        e = [fx.ecriture("2026-10-10", 123456789, "LibelleReconnaissableXYZ", nom="ContrepartieReconnaissableXYZ")]
        service.importer(self.db, fx.camt(fx.stmt(e, 0, "2026-10-01", "2026-10-31")))
        service.importer(self.db, fx.camt(fx.stmt(e, 0, "2026-10-01", "2026-10-31", cloture=5)))
        c = sqlite3.connect(self.db); j = repr(c.execute("SELECT * FROM fin_journal").fetchall()); c.close()
        for marque in ("LibelleReconnaissableXYZ", "ContrepartieReconnaissableXYZ", "1234567", fx.IBAN, fx.IBAN[-4:]): self.assertNotIn(marque, j)

    def test_aucun_fichier_cree_hors_de_la_base(self):
        service.importer(self.db, fx.camt_octobre()); service.importer(self.db, b"<Document><oups>")
        self.assertEqual(sorted(os.listdir(self.tmp)), ["fin-annee.db"])

    def test_import_tout_ou_rien_si_la_base_refuse(self):
        d = fx.camt_octobre()
        c = sqlite3.connect(self.db); c.execute("DROP INDEX fin_mouvement_date"); c.execute("CREATE TRIGGER casse BEFORE INSERT ON fin_mouvement WHEN NEW.position=4 BEGIN SELECT RAISE(ABORT,'panne'); END"); c.commit(); c.close()
        with self.assertRaises(sqlite3.Error): service.importer(self.db, d)
        self.assertEqual((self.n("fin_mouvement"), self.n("fin_import")), (0, 0))

    def test_retour_arriere_du_schema_supprime_les_tables_du_lot(self):
        service.importer(self.db, fx.camt_octobre()); schema.rollback(self.db)
        c = sqlite3.connect(self.db); t = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE name LIKE 'fin\\_%' ESCAPE '\\'")]; c.close(); self.assertEqual(t, [])


class Ecran(Base):
    def setUp(self):
        super().setUp(); self.on()
        self._sock = socket.socket.connect
        def refuse(*a, **k): raise AssertionError("accès réseau interdit")
        socket.socket.connect = refuse

    def tearDown(self):
        socket.socket.connect = self._sock; super().tearDown()

    def assertIn(self, a, b, msg=None):          # le HTML échappe les apostrophes : on compare au texte lu par la personne
        super().assertIn(a, html.unescape(b) if isinstance(b, str) else b, msg)

    def assertNotIn(self, a, b, msg=None):
        super().assertNotIn(a, html.unescape(b) if isinstance(b, str) else b, msg)

    def depose(self, octets, nom="releve.xml"):
        return self.c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(octets), nom)}, content_type="multipart/form-data")

    def compte(self, iban=fx.IBAN_ESPACES):
        return self.c.post("/fin-annee/releves/compte", data={"iban": iban}, follow_redirects=True)

    def test_drapeau_eteint_les_routes_d_import_n_existent_pas(self):
        os.environ.pop("FIN_ANNEE_ENABLED", None)
        for u in ("/fin-annee/releves/importer", "/fin-annee/releves/compte", "/fin-annee/releves/1/supprimer"):
            self.assertEqual(self.c.post(u).status_code, 404, u); self.assertEqual(self.anon().post(u).status_code, 404, u)
        self.assertFalse(os.path.exists(self.fin))

    def test_garde_d_acces_et_methode(self):
        a = self.anon()
        for u in ("/fin-annee/releves/importer", "/fin-annee/releves/compte", "/fin-annee/releves/1/supprimer"):
            r = a.post(u); self.assertEqual(r.status_code, 302, u); self.assertIn("/", r.headers["Location"])
            self.assertEqual(self.c.get(u).status_code, 405, u)
        self.assertEqual(service.lister(self.fin) if os.path.exists(self.fin) else [], [])

    def test_parcours_complet_compte_import_doublon_rejet_suppression(self):
        h = self.c.get("/fin-annee").get_data(as_text=True)
        self.assertIn("Relevés UBS", h); self.assertIn("Aucun compte n'est encore indiqué", h); self.assertIn("Aucune donnée importée", h)
        h = self.depose(fx.camt_octobre()).get_data(as_text=True); self.assertIn("Indiquer d'abord le numéro du compte", h)
        h = self.compte(fx.IBAN[:-1] + ("0" if fx.IBAN[-1] != "0" else "1")).get_data(as_text=True); self.assertIn("pas un IBAN suisse valide", h)
        h = self.compte().get_data(as_text=True); self.assertIn("…" + fx.IBAN[-4:], h); self.assertNotIn(fx.IBAN, h); self.assertNotIn(fx.IBAN_ESPACES, h)
        r = self.depose(fx.camt_octobre()); h = r.get_data(as_text=True)
        self.assertEqual(r.status_code, 200); self.assertIn("Relevé importé", h); self.assertIn("6 mouvements lus", h); self.assertIn("6 nouveaux", h); self.assertIn("cohérent au centime", h)
        self.assertIn("listeImports", h); self.assertIn("camt.053", h); self.assertIn("01.10.2026", h)
        self.assertIn("Ce fichier avait déjà été importé", self.depose(fx.camt_octobre()).get_data(as_text=True))
        h = self.depose(fx.camt(fx.stmt(fx.ecritures_octobre(), fx.OUVERTURE_OCTOBRE, "2026-10-01", "2026-10-31", cloture=9)), "autre.xml").get_data(as_text=True)
        self.assertIn("Relevé refusé", h); self.assertIn("rien n'a été enregistré", h); self.assertIn("ecart_solde", h)
        self.assertEqual(len(service.lister(self.fin)), 1)
        iid = service.lister(self.fin)[0]["id"]
        h = self.c.post("/fin-annee/releves/%d/supprimer" % iid, follow_redirects=True).get_data(as_text=True)
        self.assertIn("Relevé supprimé avec ses 6 mouvements", h); self.assertIn("Aucun relevé importé", h); self.assertEqual(service.totaux(self.fin), 0)
        self.assertIn("n'existe plus", self.c.post("/fin-annee/releves/%d/supprimer" % iid, follow_redirects=True).get_data(as_text=True))

    def test_csv_ubs_par_l_ecran_et_aucun_fichier_conserve(self):
        self.compte(); h = self.depose(fx.csv_octobre("fr"), "export.csv").get_data(as_text=True)
        self.assertIn("Relevé importé", h); self.assertIn("CSV UBS", h)
        for racine, _, fichiers in os.walk(self.tmp):
            for f in fichiers:
                if f.endswith(".db") or f.endswith("-wal") or f.endswith("-shm") or f.endswith("-journal"): continue
                self.assertNotIn(b"Client Fictif SA", open(os.path.join(racine, f), "rb").read(), f)

    def test_pas_de_fichier_choisi_message_simple(self):
        self.compte(); r = self.c.post("/fin-annee/releves/importer", data={}, content_type="multipart/form-data", follow_redirects=True)
        self.assertIn("Choisir d'abord un fichier", r.get_data(as_text=True))

    def test_confidentialite_rien_de_financier_dans_la_table_audit_ni_les_pages(self):
        self.compte(); self.depose(fx.camt_octobre())
        c = sqlite3.connect(self.db); audit = repr(c.execute("SELECT * FROM audit").fetchall()); c.close()
        for marque in ("Client Fictif", "FICT-0001", fx.IBAN, "12500.00", "fin_annee", "releve"): self.assertNotIn(marque, audit)
        self.assertEqual(self.c.get("/").status_code, 200); self.assertNotIn("Client Fictif", self.c.get("/").get_data(as_text=True))

    def test_ecran_sobre_pas_de_ressource_externe_et_langage_simple(self):
        self.compte(); h = self.c.get("/fin-annee").get_data(as_text=True)
        self.assertNotRegex(h, r'(?:src|href|action)="https?://'); self.assertNotIn("@import", h)
        for jargon in ("camt053", "sha256", "SHA-256", "ISO 20022", "stacktrace", "Traceback"): self.assertNotIn(jargon, h)


if __name__ == "__main__":
    unittest.main()
