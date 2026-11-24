"""BFA-PLAN-CSV : import du plan comptable de la fiduciaire robuste aux exports courants (Abacus, Banana, Bexio, Sage 50, Excel) : séparateurs, encodages, colonnes en plus, lignes de titre
et de groupe, numéros écrits avec points ou espaces ; refus clair d'un format inconnu ; aperçu « voici ce que j'ai compris » avant d'appliquer. Fichiers FICTIFS (tests/fixtures/plan_fictifs/,
générés par outils/generer_plans_fictifs.py), bases jetables, aucun réseau. Run:  python -m unittest tests.test_fin_annee_plan_csv"""
import hashlib, html, io, os, re, socket, time, unittest

from app.fin_annee.importation.modele import ErreurFormat
from app.fin_annee.comptabilite import plan, service as cs
from app.fin_annee import schema
from tests import test_fin_annee_comptes as base_f3

DOSSIER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "plan_fictifs")
NUMEROS_13 = ["1000", "1020", "1100", "1500", "2000", "2800", "3400", "4000", "5000", "6000", "6510", "6940", "8900"]


def octets(nom):
    with open(os.path.join(DOSSIER, nom), "rb") as f: return f.read()


# fichier -> (nombre de comptes, encodage, séparateur, ligne de titres, lignes écartées, numéros réécrits, lignes vides)
ACCEPTES = {
    "abacus-de-windows1252-titres-groupes-tva.csv": (13, "Windows-1252", ";", 4, 2, 0, 1),
    "abacus-fr-windows1252-classe-type-tva-pied.csv": (13, "Windows-1252", ";", 2, 2, 0, 1),
    "abacus-fr-en-tete-repete-a-chaque-page.csv": (13, "Windows-1252", ";", 2, 2, 0, 0),
    "banana-de-tabulation-utf8-groupes.txt": (13, "UTF-8", "\t", 1, 3, 0, 0),
    "banana-en-tabulation-utf8-groupes.txt": (13, "UTF-8", "\t", 1, 3, 0, 0),
    "banana-fr-tabulation-utf8-groupes.txt": (13, "UTF-8", "\t", 1, 3, 0, 0),
    "bexio-de-utf8-bom-colonnes-en-plus.csv": (13, "UTF-8 avec BOM", ";", 1, 0, 0, 0),
    "bexio-fr-utf8-bom-colonnes-en-plus.csv": (13, "UTF-8 avec BOM", ";", 1, 0, 0, 0),
    "excel-de-point-virgule-numeros-point-zero.csv": (13, "Windows-1252", ";", 1, 0, 13, 0),
    "excel-en-virgule-utf8.csv": (13, "UTF-8", ",", 1, 0, 0, 0),
    "excel-fins-de-ligne-cr-seul-utf8.csv": (13, "UTF-8", ";", 1, 0, 0, 0),
    "excel-fr-point-virgule-windows1252-numeros-1020-virgule-00.csv": (13, "Windows-1252", ";", 1, 0, 13, 0),
    "excel-indication-sep-point-virgule-utf8-bom.csv": (13, "UTF-8 avec BOM", ";", 1, 0, 0, 0),
    "excel-texte-unicode-utf16-tabulation.txt": (13, "UTF-16", "\t", 1, 0, 0, 0),
    "libelle-sur-deux-lignes-entre-guillemets.csv": (3, "UTF-8", ";", 1, 0, 0, 0),
    "lignes-vides-totaux-colonnes-vides.csv": (3, "UTF-8", ";", 3, 1, 0, 3),
    "numeros-cinq-chiffres-groupes-courts.csv": (4, "UTF-8", ";", 1, 2, 0, 0),
    "numeros-formule-texte-apostrophe-excel.csv": (4, "UTF-8", ";", 1, 0, 2, 0),
    "numeros-points-espaces-apostrophes-sous-compte.csv": (11, "UTF-8", ";", 1, 0, 7, 0),
    "pme-colonne-equivalent-classe-type-tva.csv": (4, "UTF-8", ";", 1, 0, 0, 0),
    "sage50-de-titres-typ-titel.csv": (13, "Windows-1252", ";", 1, 2, 0, 0),
    "sage50-fr-virgule-guillemets-virgules-dans-libelles.csv": (13, "Windows-1252", ",", 1, 0, 0, 0),
    "sans-titres-numero-libelle.csv": (13, "Windows-1252", ";", None, 0, 0, 0),
}
# fichier -> (code du refus, texte attendu dans le message clair)
REFUSES = {
    "rejet-classeur-excel.xlsx": ("format_non_csv", "classeur Excel"),
    "rejet-document-pdf.pdf": ("format_non_csv", "PDF"),
    "rejet-fichier-json.json": ("format_non_csv", "JSON"),
    "rejet-fichier-camt-xml.xml": ("format_non_csv", "XML"),
    "rejet-releve-bancaire-pas-un-plan.csv": ("colonne_absente", "« Débit »"),
    "rejet-sans-colonne-libelle.csv": ("colonne_absente", "« Solde »"),
    "rejet-texte-libre.txt": ("entete_absent", "Je ne reconnais pas ce format"),
    "rejet-un-numero-invalide-ligne-4.csv": ("numero_invalide", "ligne 4"),
    "rejet-numero-en-double.csv": ("numero_en_double", "lignes 2 et 4"),
    "rejet-deux-colonnes-numero.csv": ("colonne_ambigue", "« N° »"),
    "rejet-libelle-vide.csv": ("libelle_invalide", "ligne 3"),
    "rejet-guillemets-non-fermes.csv": ("csv_mal_forme", "guillemets"),
}
LANGUE = {"abacus-fr-en-tete-repete-a-chaque-page.csv": "fr", "abacus-fr-windows1252-classe-type-tva-pied.csv": "fr", "abacus-de-windows1252-titres-groupes-tva.csv": "de", "banana-de-tabulation-utf8-groupes.txt": "de", "banana-en-tabulation-utf8-groupes.txt": "en", "banana-fr-tabulation-utf8-groupes.txt": "fr",
          "bexio-de-utf8-bom-colonnes-en-plus.csv": "de", "bexio-fr-utf8-bom-colonnes-en-plus.csv": "fr", "excel-de-point-virgule-numeros-point-zero.csv": "de", "excel-en-virgule-utf8.csv": "en",
          "excel-fins-de-ligne-cr-seul-utf8.csv": "fr", "excel-fr-point-virgule-windows1252-numeros-1020-virgule-00.csv": "fr", "excel-indication-sep-point-virgule-utf8-bom.csv": "en",
          "excel-texte-unicode-utf16-tabulation.txt": "fr", "sage50-de-titres-typ-titel.csv": "de", "sage50-fr-virgule-guillemets-virgules-dans-libelles.csv": "fr", "sans-titres-numero-libelle.csv": "fr"}
LIBELLE_6510 = {"fr": "Téléphone et internet", "de": "Telefon und Internet", "en": "Telephone and internet"}


class Variantes(unittest.TestCase):
    def test_chaque_fichier_du_dossier_est_couvert(self):
        self.assertEqual(sorted(os.listdir(DOSSIER)), sorted(list(ACCEPTES) + list(REFUSES)))

    def test_chaque_variante_est_lue_et_decrite(self):
        for nom, (nb, enc, sep, titres, ign, renum, vides) in ACCEPTES.items():
            with self.subTest(nom):
                a = plan.analyser_csv_fiduciaire(octets(nom))
                self.assertEqual((len(a["comptes"]), a["encodage"], a["separateur"], a["ligne_titres"], a["nb_ignorees"], a["nb_renumerotes"], a["nb_vides"]), (nb, enc, sep, titres, ign, renum, vides))
                self.assertEqual(a["sans_titres"], titres is None); self.assertFalse(a["accents_suspects"])

    def test_les_treize_comptes_sont_les_memes_quel_que_soit_le_logiciel(self):
        for nom, (nb, *_r) in ACCEPTES.items():
            if nb != 13: continue
            with self.subTest(nom):
                c = {x["numero"]: x["libelle"] for x in plan.lire_csv_fiduciaire(octets(nom))}
                self.assertEqual(list(c), NUMEROS_13)
                langue = LANGUE[nom]
                self.assertEqual(c["6510"], LIBELLE_6510[langue].replace("Téléphone et internet", "Téléphone, internet, abonnements") if nom.startswith("sage50-fr") else LIBELLE_6510[langue])
                self.assertEqual(c["1020"], {"fr": "Banque CHF", "de": "Bank CHF", "en": "Bank CHF"}[langue])

    def test_accents_allemands_et_francais_bien_decodes(self):
        self.assertEqual({x["numero"]: x["libelle"] for x in plan.lire_csv_fiduciaire(octets("abacus-de-windows1252-titres-groupes-tva.csv"))}["5000"], "Löhne")
        self.assertEqual({x["numero"]: x["libelle"] for x in plan.lire_csv_fiduciaire(octets("excel-texte-unicode-utf16-tabulation.txt"))}["1100"], "Créances clients")
        self.assertEqual({x["numero"]: x["libelle"] for x in plan.lire_csv_fiduciaire(octets("sage50-de-titres-typ-titel.csv"))}["2000"], "Verbindlichkeiten aus Lieferungen und Leistungen")

    def test_les_lignes_de_groupe_et_de_titre_ne_deviennent_pas_des_comptes(self):
        for nom in ("abacus-de-windows1252-titres-groupes-tva.csv", "banana-fr-tabulation-utf8-groupes.txt", "sage50-de-titres-typ-titel.csv", "numeros-cinq-chiffres-groupes-courts.csv",
                    "abacus-fr-windows1252-classe-type-tva-pied.csv"):
            with self.subTest(nom):
                a = plan.analyser_csv_fiduciaire(octets(nom)); nums = [x["numero"] for x in a["comptes"]]
                for groupe in ("1", "10", "100"): self.assertNotIn(groupe, nums)
                self.assertGreaterEqual(a["nb_ignorees"], 2); self.assertTrue(all(g["motif"] in ("titre", "groupe", "sans_numero") for g in a["ignorees"]))
        a = plan.analyser_csv_fiduciaire(octets("banana-en-tabulation-utf8-groupes.txt")); self.assertEqual({g["motif"] for g in a["ignorees"]}, {"sans_numero", "titre"})       # Banana : Groupe rempli, Compte vide
        a = plan.analyser_csv_fiduciaire(octets("abacus-fr-windows1252-classe-type-tva-pied.csv")); self.assertIn("Imprimé le", " ".join(g["texte"] for g in a["ignorees"]))

    def test_colonnes_en_plus_reperees_et_non_utilisees(self):
        a = plan.analyser_csv_fiduciaire(octets("abacus-de-windows1252-titres-groupes-tva.csv")); self.assertEqual(a["non_utilisees"], ["MWST-Code", "Währung"])
        self.assertEqual(a["colonnes"], {"Konto-Nr": "numéro de compte", "Kontobezeichnung": "libellé", "Kontoart": "type de ligne (sert à repérer les titres et les groupes)"})
        a = plan.analyser_csv_fiduciaire(octets("pme-colonne-equivalent-classe-type-tva.csv")); self.assertEqual(a["non_utilisees"], ["Classe", "TVA"]); self.assertIn("équivalent dans le plan de départ", a["colonnes"].values())
        self.assertEqual([x["pme"] for x in a["comptes"]], ["6000", "6510", "1020", None])
        self.assertEqual([x["nature"] for x in a["comptes"]], ["charge", "charge", "actif", "cloture"])

    def test_numeros_avec_points_espaces_apostrophes_et_decimales_de_tableur(self):
        a = plan.analyser_csv_fiduciaire(octets("numeros-points-espaces-apostrophes-sous-compte.csv"))
        self.assertEqual([x["numero"] for x in a["comptes"]], ["1000", "1020", "1100", "1500", "2000", "2800", "3400", "6000", "6000.1", "6510", "8900"])
        self.assertIn(("1 020", "1020"), a["renumerotes"]); self.assertIn(("1.000", "1000"), a["renumerotes"])
        a = plan.analyser_csv_fiduciaire(octets("numeros-formule-texte-apostrophe-excel.csv")); self.assertEqual([x["numero"] for x in a["comptes"]], ["1000", "1020", "1100", "3400"])

    def test_normaliser_numero(self):
        bon = {"1020": ("1020", False), " 1020 ": ("1020", False), "1 020": ("1020", True), "1 020": ("1020", True), "1 020": ("1020", True), "1'020": ("1020", True), "1’020": ("1020", True),
               "1.020": ("1020", True), "10.200": ("10200", True), "1.020.300": ("1020300", True), "1020.00": ("1020", True), "1020,0": ("1020", True), "1020.0": ("1020", True), "=\"1020\"": ("1020", True),
               "'1020": ("1020", True), "6000.1": ("6000.1", False), "6000.12": ("6000.12", False), "100.200": ("100.200", False), "10200": ("10200", False), "10 200 00": ("1020000", True)}
        for brut, attendu in bon.items(): self.assertEqual(plan.normaliser_numero(brut), attendu, brut)
        for brut in ("", "abc", "0123", "12", "1 2", "1020a", "1020,5", "1020.1234", "123456789", "-1020", "1e3", "１０２０"): self.assertEqual(plan.normaliser_numero(brut)[0], None, brut)

    def test_plan_a_trois_chiffres_reste_un_plan_de_comptes(self):
        a = plan.analyser_csv_fiduciaire("Compte;Libellé\n100;Caisse\n110;Banque\n300;Ventes\n".encode()); self.assertEqual([x["numero"] for x in a["comptes"]], ["100", "110", "300"])
        a = plan.analyser_csv_fiduciaire("Compte;Libellé\n10;Court\n1000;Caisse\n12;Autre\n".encode()); self.assertEqual([x["numero"] for x in a["comptes"]], ["1000"])      # 10 et 12 : groupes d'un plan à 4 chiffres

    def test_sans_titres_refuse_si_ce_n_est_pas_numero_libelle(self):
        a = plan.analyser_csv_fiduciaire(octets("sans-titres-numero-libelle.csv")); self.assertTrue(a["sans_titres"]); self.assertEqual(a["colonnes"], {})
        with self.assertRaises(ErreurFormat) as e: plan.analyser_csv_fiduciaire(b"Alpha;Beta\nfoo;bar\nbaz;qux\n")
        self.assertEqual(str(e.exception), "colonne_absente")

    def test_un_numero_douteux_n_est_jamais_ecarte_en_silence(self):
        for corps, code in ((b"Numero;Libelle\nabc;x\n", "numero_invalide"), (b"Numero;Libelle\n1O20;Caisse\n", "numero_invalide"), (b"Numero;Libelle\n1O20;\n", "numero_invalide"), (b"Numero;Libelle\n0123;x\n", "numero_invalide"),
                            (b"Numero;Libelle\n1020\n", "ligne_trop_courte")):
            with self.subTest(corps), self.assertRaises(ErreurFormat) as e: plan.analyser_csv_fiduciaire(corps)
            self.assertEqual(str(e.exception), code)

    def test_titres_choisis_par_niveau_precis_avant_generique(self):
        a = plan.analyser_csv_fiduciaire("Compte;Nom du compte;Solde\n1020;Banque;5\n".encode()); self.assertEqual(a["comptes"][0]["libelle"], "Banque")
        a = plan.analyser_csv_fiduciaire("Konto-Nr.;Name;Bezeichnung\n1020;Autre;Bank\n".encode()); self.assertEqual(a["comptes"][0]["libelle"], "Bank")           # « Bezeichnung » (précis) avant « Name » (générique)
        a = plan.analyser_csv_fiduciaire("N°;Désignation\n1020;Banque\n".encode()); self.assertEqual(a["comptes"][0]["numero"], "1020")
        a = plan.analyser_csv_fiduciaire("Kto-Nr;Text\n1020;Bank\n".encode()); self.assertEqual(a["comptes"][0]["libelle"], "Bank")

    def test_titres_au_dessus_du_tableau_ne_gênent_pas_le_separateur(self):
        txt = "Société Exemple SA, plan 2026, état au 18.11.2026\n\nNuméro,Libellé\n1020,\"Banque, compte courant\"\n3400,Honoraires\n"
        a = plan.analyser_csv_fiduciaire(txt.encode()); self.assertEqual((a["separateur"], a["ligne_titres"], [x["libelle"] for x in a["comptes"]]), (",", 3, ["Banque, compte courant", "Honoraires"]))

    def test_le_csv_propre_se_relit_identique(self):
        for nom in ACCEPTES:
            with self.subTest(nom):
                a = plan.analyser_csv_fiduciaire(octets(nom)); b = plan.analyser_csv_fiduciaire(a["normalise"])
                self.assertEqual(b["comptes"], a["comptes"]); self.assertEqual((b["encodage"], b["separateur"], b["nb_ignorees"], b["nb_renumerotes"]), ("UTF-8", ";", 0, 0))
                self.assertEqual(plan.depuis_formulaire(plan.vers_formulaire(a["normalise"])), a["normalise"])

    def test_formulaire_altere_ou_demesure_donne_rien(self):
        for t in ("", "!!!", "abc", plan.vers_formulaire(b"x" * 10)[:-6], "é"): self.assertEqual(plan.depuis_formulaire(t), b"", t)
        self.assertEqual(plan.depuis_formulaire(plan.vers_formulaire(b"a" * (plan.TAILLE_MAX_CSV + 10))), b"")

    def test_utf16_sans_bom_ou_octets_nuls_refuses(self):
        with self.assertRaises(ErreurFormat) as e: plan.analyser_csv_fiduciaire("Numéro;Libellé\n1020;x\n".encode("utf-16-le")); 
        self.assertEqual(str(e.exception), "octets_nuls")

    def test_mauvais_encodage_signale_dans_l_apercu(self):
        mauvais = "Numero;Libelle\n1020;Créances\n".encode("utf-8").decode("cp1252").encode("utf-8")           # UTF-8 lu comme Windows-1252 puis réenregistré : « CrÃ©ances »
        self.assertTrue(plan.analyser_csv_fiduciaire(mauvais)["accents_suspects"])

    def test_rapidite_sur_un_gros_plan(self):
        corps = "Numéro;Libellé;Type\n" + "".join("%d;Compte numéro %d;Compte\n" % (n, n) for n in range(1000, 3900))
        t = time.time(); a = plan.analyser_csv_fiduciaire(corps.encode()); self.assertEqual(len(a["comptes"]), 2900); self.assertLess(time.time() - t, 3)
        with self.assertRaises(ErreurFormat) as e: plan.analyser_csv_fiduciaire(("Numéro;Libellé\n" + "".join("%d;x\n" % n for n in range(1000, 4100))).encode())
        self.assertEqual(str(e.exception), "trop_de_lignes")

    def test_refus_des_formats_inconnus(self):
        for nom, (code, _t) in REFUSES.items():
            with self.subTest(nom), self.assertRaises(ErreurFormat) as e: plan.analyser_csv_fiduciaire(octets(nom))
            self.assertEqual(str(e.exception), code)


class Messages(unittest.TestCase):
    def test_chaque_refus_a_un_message_clair_en_francais_avec_le_detail_utile(self):
        for nom, (code, attendu) in REFUSES.items():
            with self.subTest(nom):
                try: plan.analyser_csv_fiduciaire(octets(nom))
                except ErreurFormat as e: texte = cs.message_plan(str(e), getattr(e, "detail", None))
                self.assertIn(attendu, texte); self.assertNotIn(code, texte); self.assertNotEqual(texte, "Fichier refusé."); self.assertTrue(texte[0].isupper() and texte.rstrip().endswith((".", ")")))
        for code in ("colonne_absente", "entete_absent"): self.assertIn("CSV UTF-8", cs.message_plan(code))
        for code in ("fichier_vide", "fichier_trop_volumineux", "octets_nuls", "encodage_incorrect", "csv_mal_forme", "trop_de_lignes", "aucune_ligne", "formulaire_invalide", "libelle_invalide", "ligne_trop_courte",
                     "numero_pme_invalide", "numero_invalide", "numero_en_double", "colonne_ambigue", "format_non_csv"): self.assertNotEqual(cs.message_plan(code), "Fichier refusé.", code)


class Service(base_f3.Base):
    def prepare(self): schema.migrate(self.fin); cs.initialiser(self.fin)

    def test_apercu_n_ecrit_rien_et_annonce_ce_que_l_import_fera(self):
        self.prepare(); avant = self.sql("SELECT * FROM fin_compte ORDER BY numero"); n_journal = self.sql("SELECT COUNT(*) FROM fin_journal")[0][0]
        for nom, (nb, *_r) in ACCEPTES.items():
            with self.subTest(nom):
                r = cs.apercu_plan(self.fin, octets(nom)); self.assertTrue(r["ok"]); self.assertEqual(len(r["analyse"]["comptes"]), nb); self.assertEqual(len(r["lignes"]), nb)
                self.assertEqual(r["relies"] + r["ajoutes"] + sum(1 for l in r["lignes"] if l[2] == "deja"), nb); self.assertEqual(r["empreinte"], hashlib.sha256(octets(nom)).hexdigest())
                self.assertEqual(self.sql("SELECT * FROM fin_compte ORDER BY numero"), avant)
        self.assertEqual(self.sql("SELECT COUNT(DISTINCT action) FROM fin_journal WHERE action='plan_apercu'"), [(1,)]); self.assertGreater(self.sql("SELECT COUNT(*) FROM fin_journal")[0][0], n_journal)

    def test_apercu_et_import_donnent_les_memes_chiffres_et_le_meme_resultat(self):
        self.prepare()
        for nom in ("abacus-de-windows1252-titres-groupes-tva.csv", "banana-fr-tabulation-utf8-groupes.txt", "pme-colonne-equivalent-classe-type-tva.csv", "excel-texte-unicode-utf16-tabulation.txt"):
            with self.subTest(nom):
                ap = cs.apercu_plan(self.fin, octets(nom)); im = cs.importer_plan(self.fin, ap["analyse"]["normalise"], ap["empreinte"])
                self.assertTrue(im["ok"]); self.assertEqual((ap["relies"], ap["ajoutes"], ap["sans_equivalent"], len(ap["analyse"]["comptes"])), (im["relies"], im["ajoutes"], im["sans_equivalent"], im["nb"]))
                im2 = cs.importer_plan(self.fin, octets(nom)); self.assertEqual((im2["relies"], im2["ajoutes"]), (im["relies"], 0))          # fichier d'origine = CSV propre : même résultat, réimport idempotent
                cs.retirer_plan_fiduciaire(self.fin)
        self.assertEqual(self.sql("SELECT empreinte FROM fin_journal WHERE action='plan_importe' ORDER BY id")[0], (hashlib.sha256(octets("abacus-de-windows1252-titres-groupes-tva.csv")).hexdigest(),))

    def test_import_direct_d_une_variante_relie_au_plan_de_depart(self):
        self.prepare(); r = cs.importer_plan(self.fin, octets("abacus-de-windows1252-titres-groupes-tva.csv")); self.assertEqual((r["ok"], r["nb"]), (True, 13))
        self.assertEqual(self.sql("SELECT numero,numero_fiduciaire,libelle_fiduciaire FROM fin_compte WHERE numero='5000'"), [("5000", "5000", "Löhne")])
        r = cs.importer_plan(self.fin, octets("pme-colonne-equivalent-classe-type-tva.csv")); self.assertEqual((r["relies"], r["ajoutes"]), (3, 1))
        self.assertEqual(self.sql("SELECT numero,numero_fiduciaire FROM fin_compte WHERE numero IN ('6000','99999') ORDER BY numero"), [("6000", "40100"), ("99999", "99999")])

    def test_refus_tout_ou_rien_pour_chaque_format_inconnu_et_journal_sans_contenu(self):
        self.prepare(); avant = self.sql("SELECT * FROM fin_compte ORDER BY numero")
        for nom, (code, _t) in REFUSES.items():
            with self.subTest(nom):
                for r in (cs.importer_plan(self.fin, octets(nom)), cs.apercu_plan(self.fin, octets(nom))): self.assertEqual((r["ok"], r["motif"]), (False, code)); self.assertTrue(r["texte"])
        self.assertEqual(self.sql("SELECT * FROM fin_compte ORDER BY numero"), avant)
        for mot in ("Caisse", "Compte douteux", "Solde", "Loyer fictif", "ABC"): self.assertNotIn(mot, repr(self.sql("SELECT * FROM fin_journal")))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_journal WHERE action='plan_importe'"), [(0,)])

    def test_apercu_refuse_un_equivalent_pme_inconnu_sans_rien_ecrire(self):
        self.prepare(); avant = self.sql("SELECT * FROM fin_compte ORDER BY numero")
        r = cs.apercu_plan(self.fin, "Numéro;Libellé;PME\n3400;H;9999\n".encode()); self.assertEqual((r["ok"], r["motif"]), (False, "numero_pme_inconnu")); self.assertIn("plan de départ", r["texte"])
        self.assertEqual(self.sql("SELECT * FROM fin_compte ORDER BY numero"), avant)

    def test_empreinte_inventee_n_est_pas_journalisee(self):
        self.prepare(); cs.importer_plan(self.fin, f3_csv(), "pas-une-empreinte"); self.assertEqual(self.sql("SELECT empreinte FROM fin_journal WHERE action='plan_importe'"), [(hashlib.sha256(f3_csv()).hexdigest(),)])


def f3_csv(): return base_f3.f3.CSV_FIDUCIAIRE


class Ecran(base_f3.Base):
    """Parcours par l'écran : choisir le fichier -> « voici ce que j'ai compris » -> appliquer ou annuler (mise en place de la base jetable héritée de F3, sans rejouer ses tests)."""
    def setUp(self):
        super().setUp()
        self._sock = socket.socket.connect
        def refuse(*a, **k): raise AssertionError("accès réseau interdit")
        socket.socket.connect = refuse
        self.c = base_f3.m.APP.test_client(); self.assertEqual(self.c.post("/login", data={"username": base_f3.m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code, 302)

    def tearDown(self):
        socket.socket.connect = self._sock; super().tearDown()

    def txt(self, r): return html.unescape(r.get_data(as_text=True))
    def page(self): return self.txt(self.c.get("/fin-annee/comptes"))
    def post(self, u, **d): return self.c.post(u, data=d, follow_redirects=True)

    def apercu(self, octets_, nom="plan.csv"): return self.c.post("/fin-annee/comptes/plan/apercu", data={"plan": (io.BytesIO(octets_), nom)}, content_type="multipart/form-data")

    def champs(self, r): return dict(re.findall(r'<input type="hidden" name="(donnees|empreinte)" value="([^"]*)"', r.get_data(as_text=True)))

    def test_l_apercu_dit_ce_qui_a_ete_compris_pour_chaque_variante(self):
        for nom, (nb, enc, sep, titres, ign, renum, vides) in ACCEPTES.items():
            with self.subTest(nom):
                r = self.apercu(octets(nom), nom); h = self.txt(r); self.assertEqual(r.status_code, 200)
                self.assertIn("Voici ce que j'ai compris du fichier « %s »" % nom, h); self.assertIn("Rien n'est encore enregistré", h); self.assertIn("Appliquer ce plan", h); self.assertIn("Annuler, ne rien enregistrer", h)
                self.assertIn("texte %s" % enc, h); self.assertIn("séparateur « %s »" % ("tabulation" if sep == "\t" else sep), h)
                self.assertEqual("Lignes écartées" in h, bool(ign or vides)); self.assertEqual("Numéros réécrits" in h, bool(renum)); self.assertEqual("n'a pas de ligne de titres" in h, titres is None)
                self.assertIn('id="apercuComptes"', h); self.assertNotIn("Ã", h)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_compte WHERE origine='fiduciaire' OR numero_fiduciaire IS NOT NULL"), [(0,)])

    def test_l_apercu_montre_colonnes_comprises_et_non_utilisees(self):
        h = self.txt(self.apercu(octets("abacus-de-windows1252-titres-groupes-tva.csv")))
        for morceau in ("« Konto-Nr » = numéro de compte", "« Kontobezeichnung » = libellé", "« MWST-Code »", "« Währung »", "titres à la ligne 4", "2 lignes de titre ou de groupe", "Löhne",
                        "13", "Reliés au plan de départ", "Nouveaux comptes"): self.assertIn(morceau, h)
        h = self.txt(self.apercu(octets("numeros-points-espaces-apostrophes-sous-compte.csv"))); self.assertIn("« 1 020 » → 1020", h); self.assertIn("7 numéros nettoyés", h)

    def test_le_refus_est_clair_en_francais_pour_chaque_format_inconnu(self):
        for nom, (code, attendu) in REFUSES.items():
            with self.subTest(nom):
                r = self.apercu(octets(nom), nom); h = self.txt(r); self.assertEqual(r.status_code, 200)
                self.assertIn("Ce fichier n'a pas pu être lu", h); self.assertIn("Format non reconnu ou fichier douteux", h); self.assertIn(attendu, h); self.assertIn("Rien n'a été enregistré", h)
                self.assertNotIn("Appliquer ce plan", h); self.assertNotIn(code, h); self.assertIn("Choisir un autre fichier", h)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_compte WHERE origine='fiduciaire' OR numero_fiduciaire IS NOT NULL"), [(0,)])

    def test_appliquer_apres_l_apercu_importe_ce_qui_a_ete_montre(self):
        r = self.apercu(octets("sage50-fr-virgule-guillemets-virgules-dans-libelles.csv")); h = self.txt(self.post("/fin-annee/comptes/plan/importer", **self.champs(r)))
        self.assertIn("Plan de la fiduciaire importé : 13 comptes lus, 13 reliés au plan de départ, 0 ajouté", h)
        self.assertEqual(self.sql("SELECT libelle_fiduciaire FROM fin_compte WHERE numero='6510'"), [("Téléphone, internet, abonnements",)])
        self.assertEqual(self.sql("SELECT empreinte FROM fin_journal WHERE action='plan_importe'"), [(hashlib.sha256(octets("sage50-fr-virgule-guillemets-virgules-dans-libelles.csv")).hexdigest(),)])

    def test_confirmation_alteree_ou_absente_ne_change_rien(self):
        self.apercu(octets("excel-en-virgule-utf8.csv")); avant = self.sql("SELECT * FROM fin_compte ORDER BY numero")
        for champs in ({}, {"donnees": ""}, {"donnees": "n'importe quoi"}, {"donnees": plan.vers_formulaire(b"Numero;Libelle\nabc;x\n")}, {"donnees": plan.vers_formulaire(b"Numero;Libelle;PME\n3400;H;9999\n")}):
            h = self.txt(self.post("/fin-annee/comptes/plan/importer", **champs)); self.assertNotIn("Plan de la fiduciaire importé", h); self.assertRegex(h, "Plan non importé|Plan refusé")
        self.assertEqual(self.sql("SELECT * FROM fin_compte ORDER BY numero"), avant)

    def test_fichier_envoye_directement_a_l_import_est_refuse(self):
        h = self.txt(self.c.post("/fin-annee/comptes/plan/importer", data={"plan": (io.BytesIO(f3_csv()), "plan.csv")}, content_type="multipart/form-data", follow_redirects=True))
        self.assertIn("passez d'abord par", h); self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_compte WHERE origine='fiduciaire'"), [(0,)])

    def test_fichier_trop_gros_refuse_clairement(self):
        h = self.txt(self.apercu(b"Numero;Libelle\n" + b"1020;x\n" * (plan.TAILLE_MAX_CSV // 6 + 5))); self.assertIn("dépasse 1 Mo", h)

    def test_nom_de_fichier_hostile_est_echappe(self):
        r = self.apercu(f3_csv(), "<script>alert(1)</script>.csv"); self.assertNotIn("<script>alert(1)", r.get_data(as_text=True)); self.assertIn("&lt;script&gt;", r.get_data(as_text=True))

    def test_page_du_plan_propose_l_apercu_et_plus_l_import_direct(self):
        h = self.page(); self.assertIn("Voir ce que j'ai compris", h); self.assertIn('/fin-annee/comptes/plan/apercu', h); self.assertNotIn('<form class="fields" method="post" action="/fin-annee/comptes/plan/importer"', h)
        for logiciel in ("Abacus", "Banana", "Bexio", "Sage 50", "Excel"): self.assertIn(logiciel, h)

