"""BFA-UBS-CSV : robustesse de l'import UBS aux variantes connues de l'export CSV de l'e-banking et du camt.053 suisse.
Un fichier FICTIF par variante (tests/fixtures/ubs_fictifs/, produit par tests/fixtures_fin_annee_ubs.py) et un test par variante ; chaque rejet donne un code et
une phrase en français, jamais un montant décalé ou deviné. Run:  python -m unittest tests.test_fin_annee_ubs_variantes
Ce que ces tests ne prouvent pas : la lecture d'un VRAI export UBS (les variantes viennent de la documentation publique, pas d'un relevé réel)."""
import os, re, shutil, tempfile, unittest

from app.fin_annee import schema
from app.fin_annee.importation import iban as ibanlib, service
from app.fin_annee.importation.lecture import Refus, lire
from tests import fixtures_fin_annee as fx
from tests import fixtures_fin_annee_ubs as ubs
from tests import test_fin_annee_import as _import
from tests.test_fin_annee_import import SansReseau

CATALOGUE = ubs.catalogue()
REFERENCE = sorted((d, c) for d, c, _l, _s in ubs.mouvements())
OUV, CLO = fx.OUVERTURE_OCTOBRE, ubs.mouvements()[-1][3]


def fichier(nom):
    """Lit le fichier fictif écrit sur disque (et vérifie qu'il est identique à ce que produit le générateur : pas de dérive)."""
    with open(os.path.join(ubs.DOSSIER, nom), "rb") as f:
        octets = f.read()
    assert octets == CATALOGUE[nom], "fichier fictif périmé : relancer python -I tests/fixtures_fin_annee_ubs.py (%s)" % nom
    return octets


def codes(octets, **kw):
    try:
        lire(octets, **kw)
    except Refus as r:
        return r.codes
    raise AssertionError("le fichier aurait dû être refusé")


class Base(SansReseau):
    def verifie_octobre(self, nom, *, format="csv", ouverture=OUV, cloture=CLO, **kw):
        l = lire(fichier(nom), **kw)
        self.assertEqual((l.format, l.controle, l.solde_ouverture, l.solde_cloture), (format, "ok", ouverture, cloture), nom)
        self.assertEqual(sorted((t.date, t.montant_centimes) for t in l.transactions), REFERENCE, nom)
        self.assertEqual(l.iban_empreinte, ibanlib.empreinte(fx.IBAN), nom)
        return l


class FichiersFictifs(Base):
    def test_les_fichiers_du_dossier_sont_ceux_du_generateur(self):
        presents = set(os.listdir(ubs.DOSSIER))
        self.assertEqual(presents, set(CATALOGUE))
        for nom in CATALOGUE:
            fichier(nom)

    def test_aucun_iban_reel_dans_les_fichiers(self):
        permis = {fx.IBAN, fx.IBAN_AUTRE}
        for nom, octets in CATALOGUE.items():
            if octets.startswith(b"\xff\xfe"):
                continue
            vus = {m.replace(" ", "") for m in re.findall(r"CH\d{2}(?: ?\d{4}){4} ?\d", octets.decode("latin-1"))}
            self.assertLessEqual(vus, permis, nom)


class CsvSeparateurEncodageDate(Base):
    def test_point_virgule_utf8_avec_bom_debit_credit(self):
        self.assertTrue(fichier("csv-fr-debit-credit-utf8-bom.csv").startswith(b"\xef\xbb\xbf"))
        l = self.verifie_octobre("csv-fr-debit-credit-utf8-bom.csv"); self.assertEqual(l.version, "ubs-fr")

    def test_trois_langues_debit_credit(self):
        for lg in ("en", "de"):
            self.assertEqual(self.verifie_octobre("csv-%s-debit-credit.csv" % lg).version, "ubs-" + lg)

    def test_virgule_comme_separateur_champs_entre_guillemets(self):
        d = fichier("csv-fr-virgule-guillemets.csv"); self.assertIn(b'"12,500.00"', d)       # le séparateur de milliers « , » est protégé par des guillemets
        self.assertEqual(self.verifie_octobre("csv-fr-virgule-guillemets.csv").version, "ubs-fr")
        self.verifie_octobre("csv-fr-virgule-montant-signe.csv")

    def test_windows_1252(self):
        d = fichier("csv-fr-windows1252.csv"); self.assertRaises(UnicodeDecodeError, d.decode, "utf-8")
        l = self.verifie_octobre("csv-fr-windows1252.csv")
        self.assertIn("Café Imaginaire", [t.libelle for t in l.transactions]); self.assertIn("Paiement client fictif 2", [t.libelle for t in l.transactions])

    def test_dates_jour_point_mois_point_annee(self):
        d = fichier("csv-fr-dates-jj-mm-aaaa.csv"); self.assertIn(b"31.10.2026", d)
        self.verifie_octobre("csv-fr-dates-jj-mm-aaaa.csv")

    def test_annee_a_deux_chiffres(self):
        x = fichier("csv-fr-dates-jj-mm-aaaa.csv").replace(b".2026", b".26")
        l = lire(x); self.assertEqual(sorted((t.date, t.montant_centimes) for t in l.transactions), REFERENCE)

    def test_fins_de_ligne_unix(self):
        d = fichier("csv-fr-fins-de-ligne-unix.csv"); self.assertNotIn(b"\r", d); self.verifie_octobre("csv-fr-fins-de-ligne-unix.csv")

    def test_ancien_vers_recent_comme_recent_vers_ancien(self):
        self.verifie_octobre("csv-fr-ancien-vers-recent.csv")


class CsvMontants(Base):
    def test_milliers_apostrophe_droite(self):
        self.assertIn(b"12'500.00", fichier("csv-fr-milliers-apostrophe.csv")); self.verifie_octobre("csv-fr-milliers-apostrophe.csv")

    def test_milliers_apostrophe_typographique(self):
        self.assertIn("12’500.00".encode("utf-8"), fichier("csv-fr-milliers-apostrophe-typographique.csv")); self.verifie_octobre("csv-fr-milliers-apostrophe-typographique.csv")

    def test_deux_colonnes_debit_et_credit_ou_une_colonne_signee(self):
        a = lire(fichier("csv-fr-debit-credit-utf8-bom.csv")); b = lire(fichier("csv-fr-montant-signe.csv"))
        self.assertEqual(sorted((t.date, t.montant_centimes) for t in a.transactions), sorted((t.date, t.montant_centimes) for t in b.transactions))
        self.assertEqual(b.version, "ubs-fr-montant")

    def test_une_colonne_signee_en_trois_langues(self):
        for lg in ("fr", "en", "de"):
            self.assertEqual(self.verifie_octobre("csv-%s-montant-signe.csv" % lg).version, "ubs-%s-montant" % lg)

    def test_colonne_signee_sens_inverse_detecte_par_les_soldes(self):
        """Un signe retourné (dépenses positives) ne passe jamais : les soldes ne tombent plus juste."""
        x = fichier("csv-fr-montant-signe.csv").replace(b";-1800.00;", b";1800.00;")
        self.assertTrue({c for c, _ in codes(x)} & {"ecart_solde", "solde_ligne_incoherent"})

    def test_decimale_a_virgule_refusee_jamais_lue(self):
        self.assertEqual(codes(fichier("rejet-csv-decimale-virgule.csv"))[0][0], "montant_illisible")

    def test_virgule_non_protegee_refusee_jamais_decalee(self):
        self.assertEqual(codes(fichier("rejet-csv-virgule-non-guillemetee.csv")), [("ligne_trop_longue", 1)])

    def test_montants_ambigus_refuses(self):
        base = fichier("csv-fr-debit-credit-utf8-bom.csv")
        for avant, apres in ((b"-1800.00", b"-1.800,00"), (b"-1800.00", b"-18 00.00"), (b"-1800.00", b"-1800.005"), (b"3200.00", b"32OO.00")):
            with self.subTest(apres=apres):
                self.assertEqual(codes(base.replace(avant, apres, 1))[0][0], "montant_illisible")


class CsvSoldesEtPied(Base):
    def test_soldes_en_tete(self):
        l = self.verifie_octobre("csv-fr-debit-credit-utf8-bom.csv"); self.assertEqual(l.avertissements, [])

    def test_soldes_et_mentions_en_pied(self):
        d = fichier("csv-fr-soldes-en-pied.csv"); self.assertNotIn(b"\nSolde initial:;41250.00\r\nSolde final:;55037.00\r\nEvaluation", d)
        l = self.verifie_octobre("csv-fr-soldes-en-pied.csv"); self.assertIn("lignes_de_pied_ignorees", l.avertissements)
        self.assertEqual(len(l.transactions), 6)                            # ni le nombre de transactions ni la mention de bas de page ne deviennent des mouvements

    def test_lignes_de_solde_dans_le_tableau(self):
        l = self.verifie_octobre("csv-fr-lignes-de-solde-dans-le-tableau.csv"); self.assertEqual(len(l.transactions), 6)

    def test_ligne_de_solde_fausse_dans_le_tableau_est_detectee(self):
        d = fichier("csv-fr-lignes-de-solde-dans-le-tableau.csv").decode("utf-8-sig")
        lignes = d.split("\r\n"); i = next(k for k, l in enumerate(lignes) if ";Solde final;" in l)
        lignes[i] = lignes[i].replace("55037.00", "55037.01")
        self.assertTrue({c for c, _ in codes("\r\n".join(lignes).encode("utf-8-sig"))} & {"ecart_solde", "solde_ligne_incoherent"})

    def test_solde_du_pied_faux_refuse(self):
        d = fichier("csv-fr-soldes-en-pied.csv").replace(b"Solde final:;55037.00", b"Solde final:;55037.50")
        self.assertIn(("ecart_solde", 1), codes(d))

    def test_texte_de_bas_de_page_sans_montant_n_est_pas_un_mouvement_mais_une_ligne_avec_montant_inconnu_est_refusee(self):
        d = fichier("csv-fr-debit-credit-utf8-bom.csv") + b"2026-10-31;;2026-10-31;2026-10-31;CHF;;;;;;Ligne sans montant;;;;\r\n"
        self.assertEqual(codes(d)[0][0], "montant_absent")


class CsvLibellesMultilignes(Base):
    def test_libelle_entre_guillemets_sur_deux_lignes(self):
        d = fichier("csv-fr-libelle-sur-plusieurs-lignes-guillemets.csv"); self.assertIn("sur une deuxième ligne".encode(), d)
        l = self.verifie_octobre("csv-fr-libelle-sur-plusieurs-lignes-guillemets.csv")
        self.assertIn("Loyer bureau fictif octobre suite du libellé sur une deuxième ligne", [t.libelle for t in l.transactions])

    def test_suite_du_libelle_sur_la_ligne_suivante(self):
        l = self.verifie_octobre("csv-fr-libelle-suite-ligne-suivante.csv")
        self.assertEqual(len(l.transactions), 6); self.assertIn("libelles_sur_plusieurs_lignes", l.avertissements)
        self.assertIn("Loyer bureau fictif octobre reste du libellé sur la ligne d'après", [t.libelle for t in l.transactions])


class CsvFormatInconnu(Base):
    def test_colonnes_inconnues(self):
        self.assertEqual(codes(fichier("rejet-csv-colonnes-inconnues.csv")), [("profil_ubs_non_reconnu", 1)])

    def test_utf16_et_tableur_et_pdf(self):
        # BILL-RC53 : l'UTF-16 (« Unicode » d'un tableur) est désormais LU (avant : refus encodage_utf16) ; un PDF abîmé est refusé comme PDF illisible
        # (avant : format_inconnu, les PDF n'étaient pas lus) ; le classeur .xlsx reste refusé
        self.verifie_octobre("rejet-utf16.csv")
        self.assertEqual(codes(fichier("rejet-tableur.xlsx")), [("format_inconnu", 1)])
        self.assertEqual(codes(b"%PDF-1.7\n..."), [("pdf_illisible", 1)])

    def test_tabulation_lue_par_les_titres(self):
        # BILL-RC53 : la tabulation (export ré-enregistré par un tableur) est désormais lue par les titres de colonnes, avec les mêmes contrôles
        x = fichier("csv-fr-debit-credit-utf8-bom.csv").replace(b";", b"\t")
        l = lire(x)
        self.assertEqual((l.controle, l.solde_ouverture, l.solde_cloture), ("ok", OUV, CLO))
        self.assertEqual(sorted((t.date, t.montant_centimes) for t in l.transactions), REFERENCE)

    def test_chaque_code_de_rejet_a_une_phrase_en_francais(self):
        for nom in ("rejet-csv-decimale-virgule.csv", "rejet-csv-virgule-non-guillemetee.csv", "rejet-csv-colonnes-inconnues.csv", "rejet-tableur.xlsx"):
            for code, _ in codes(fichier(nom)):
                self.assertNotIn("Fichier refusé (code", service.message(code), code)
                self.assertGreater(len(service.message(code)), 25)


class Camt(Base):
    def test_deux_comptes_sans_compte_attendu_refuse(self):
        self.assertEqual(codes(fichier("camt053-deux-comptes.xml")), [("plusieurs_comptes", 1)])

    def test_deux_comptes_le_compte_attendu_seul_est_lu(self):
        e = ibanlib.empreinte(fx.IBAN)
        l = self.verifie_octobre("camt053-deux-comptes.xml", format="camt053", iban_attendu=e)
        self.assertIn("autres_comptes_ecartes", l.avertissements); self.assertEqual(len(l.transactions), 6)
        autre = lire(fichier("camt053-deux-comptes.xml"), iban_attendu=ibanlib.empreinte(fx.IBAN_AUTRE))
        self.assertEqual((autre.solde_ouverture, autre.solde_cloture, [t.montant_centimes for t in autre.transactions], autre.iban_empreinte),
                         (900000, 900000 - 777700, [-777700], ibanlib.empreinte(fx.IBAN_AUTRE)))

    def test_deux_comptes_aucun_n_est_le_compte_attendu(self):
        self.assertEqual(codes(fichier("camt053-deux-comptes.xml"), iban_attendu=ibanlib.empreinte("CH9300762011623852957")), [("iban_inattendu", 1)])

    def test_releves_journaliers_chaines_de_deux_comptes_entrelaces(self):
        l = self.verifie_octobre("camt053-releves-journaliers-deux-comptes.xml", format="camt053", iban_attendu=ibanlib.empreinte(fx.IBAN))
        self.assertEqual(len(l.transactions), 6)
        self.assertEqual(codes(fichier("camt053-releves-journaliers-deux-comptes.xml")), [("plusieurs_comptes", 1)])

    def test_releve_journalier_manquant_chaine_rompue(self):
        x = fichier("camt053-releves-journaliers-deux-comptes.xml").decode()
        debut = x.index("<Stmt><Id>J2</Id>"); fin = x.index("</Stmt>", debut) + len("</Stmt>")
        self.assertIn("ouverture_differente_precedent", [c for c, _ in codes((x[:debut] + x[fin:]).encode(), iban_attendu=ibanlib.empreinte(fx.IBAN))])

    def test_camt_version_08_avec_bom_utf8(self):
        d = fichier("camt053-v08-bom-utf8.xml"); self.assertTrue(d.startswith(b"\xef\xbb\xbf"))
        l = self.verifie_octobre("camt053-v08-bom-utf8.xml", format="camt053"); self.assertEqual((l.version, l.ignorees), ("camt.053.001.08", 1))

    def test_camt_declare_en_iso_8859_1(self):
        l = self.verifie_octobre("camt053-iso-8859-1.xml", format="camt053")
        self.assertIn("Café Imaginaire", [t.libelle for t in l.transactions])

    def test_plusieurs_releves_d_un_seul_compte(self):
        a = fx.stmt([fx.ecriture("2026-09-10", 10000, "Premier")], 100000, "2026-09-01", "2026-09-30", identifiant="A")
        b = fx.stmt([fx.ecriture("2026-10-10", -2500, "Second")], 110000, "2026-10-01", "2026-10-31", identifiant="B")
        l = lire(fx.camt(b, a)); self.assertEqual((l.solde_ouverture, l.solde_cloture, len(l.transactions)), (100000, 107500, 2))     # même dans le désordre

    def test_camt_sans_compte_ou_sans_sens_refuse_avec_un_code(self):
        x = fx.camt_octobre().decode().replace("<CdtDbtInd>CRDT</CdtDbtInd><Sts>", "<Sts>", 1)
        self.assertEqual(codes(x.encode())[0][0], "sens_absent")
        y = fx.camt_octobre().decode().replace("<Acct><Id><IBAN>%s</IBAN></Id>" % fx.IBAN, "<Acct><Id></Id>")
        self.assertEqual(codes(y.encode()), [("compte_absent", 1)])


class ServiceVariantes(SansReseau):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp(); self.db = os.path.join(self.tmp, "fin-annee.db"); schema.migrate(self.db)
        self.assertTrue(service.configurer_iban(self.db, fx.IBAN_ESPACES))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True); super().tearDown()

    def test_camt_deux_comptes_importe_seulement_le_compte_configure(self):
        r = service.importer(self.db, fichier("camt053-deux-comptes.xml"))
        self.assertEqual((r.statut, r.nb_nouveaux, r.controle, r.ouverture, r.cloture), ("importe", 6, "ok", OUV, CLO))
        self.assertIn("autres_comptes_ecartes", r.avertissements)
        self.assertEqual(service.importer(self.db, fichier("camt053-deux-comptes.xml")).statut, "deja_importe")

    def test_camt_deux_comptes_sans_compte_configure_refuse(self):
        autre = os.path.join(self.tmp, "autre.db"); schema.migrate(autre)
        r = service.importer(autre, fichier("camt053-deux-comptes.xml"))
        self.assertEqual((r.statut, r.rejets[0][0]), ("rejete", "plusieurs_comptes"))
        self.assertIn("IBAN", r.rejets[0][2])

    def test_camt_d_un_autre_compte_seulement_refuse(self):
        e = fx.camt(fx.stmt([fx.ecriture("2026-10-08", -100, "Autre")], 5000, "2026-10-01", "2026-10-31", iban=fx.IBAN_AUTRE))
        self.assertEqual(service.importer(self.db, e).rejets[0][0], "iban_inattendu")

    def test_chaque_variante_csv_s_importe_une_fois_et_rien_n_est_ecrit_si_refus(self):
        n = 0
        for nom in sorted(CATALOGUE):
            if not nom.startswith("csv-"):
                continue
            db = os.path.join(self.tmp, "v%d.db" % n); n += 1; schema.migrate(db); service.configurer_iban(db, fx.IBAN)
            r = service.importer(db, fichier(nom))
            self.assertEqual((r.statut, r.nb_nouveaux, r.controle), ("importe", 6, "ok"), nom)
        for nom in sorted(CATALOGUE):
            if nom.startswith("rejet-") and nom != "rejet-utf16.csv":          # BILL-RC53 : l'UTF-16 est désormais lu (test_utf16_et_tableur_et_pdf)
                r = service.importer(self.db, fichier(nom)); self.assertEqual(r.statut, "rejete", nom)
                self.assertTrue(r.rejets[0][2], nom)
        self.assertEqual(service.totaux(self.db), 0)


class EcranVariantes(_import.Ecran):
    """Par la page « Relevés » : ce que la personne lit pour une variante acceptée (avertissement en français) et pour un format inconnu (rejet clair)."""
    locals().update({n: None for n in dir(_import.Ecran) if n.startswith("test_")})      # les tests déjà couverts par test_fin_annee_import ne sont pas rejoués ici

    def test_avertissements_en_francais_et_pas_un_faux_message_d_iban(self):
        self.compte()
        h = self.depose(fichier("camt053-deux-comptes.xml")).get_data(as_text=True)
        self.assertIn("Relevé importé", h); self.assertIn("d'autres comptes que le compte UBS attendu", h); self.assertNotIn("forme inhabituelle", h)

    def test_csv_avec_pied_avertissement_en_francais(self):
        self.compte()
        h = self.depose(fichier("csv-fr-soldes-en-pied.csv"), "export.csv").get_data(as_text=True)
        self.assertIn("Relevé importé", h); self.assertIn("lignes de solde ou de bas de page", h); self.assertNotIn("forme inhabituelle", h)
        self.assertNotIn("code lignes_de_pied", h)

    def test_format_inconnu_refus_lisible_et_rien_d_ecrit(self):
        self.compte()
        for nom, phrase in (("rejet-csv-colonnes-inconnues.csv", "ne correspondent à aucun modèle UBS connu"),      # BILL-RC53 : l'UTF-16 est désormais lu
                            ("rejet-tableur.xlsx", "n'est pas pris en charge"), ("rejet-csv-decimale-virgule.csv", "montant du fichier est illisible"),
                            ("rejet-csv-virgule-non-guillemetee.csv", "plus de cellules que de titres")):
            h = self.depose(fichier(nom), nom).get_data(as_text=True)
            self.assertIn("Relevé refusé", h, nom); self.assertIn("rien n'a été enregistré", h, nom); self.assertIn(phrase, h, nom)
        self.assertEqual(service.totaux(self.fin), 0)


if __name__ == "__main__":
    unittest.main()
