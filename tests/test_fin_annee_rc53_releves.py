"""BILL-RC53 : lire les relevés UBS en CSV (toutes les variantes connues) ET en PDF, et « Associer les colonnes » quand la détection échoue.
Le propriétaire n'a PAS le camt.053 : l'import doit marcher avec l'export CSV et le relevé PDF de l'e-banking UBS.

Données ENTIÈREMENT INVENTÉES (tests/fixtures_fin_annee_rc53.py, fabriquées en mémoire). La structure du CSV « nouvel e-banking » français reproduit celle de
10 vrais exports du propriétaire relevée valeurs masquées par le superviseur (29/11/2026) : soldes du préambule VIDES, solde de ligne vide, débit négatif,
descriptions entre guillemets avec des « ; », « ; » final, BOM. Run:  python -m unittest tests.test_fin_annee_rc53_releves
Ce que ces tests ne prouvent pas : la lecture d'un VRAI relevé PDF UBS (polices, positions) ni des variantes autres que la structure confirmée."""
import io, os, re, shutil, sqlite3, tempfile, unittest

from app.fin_annee import schema
from app.fin_annee.importation import iban as ibanlib, service
from app.fin_annee.importation.lecture import Refus, lire
try:                                     # absents avant BILL-RC53 : l'import ne doit pas masquer, test par test, la preuve d'échec sur 1652214
    from app.fin_annee.importation import csv_detecte, releve_pdf
except ImportError:
    csv_detecte = releve_pdf = None
from tests import fixtures_fin_annee as fx
from tests import fixtures_fin_annee_rc53 as f
from tests import test_fin_annee_import as _import
from tests.test_fin_annee_import import SansReseau

V = f.verite()
DONNEES = ("Client Exemple", "Gérance Fictive", "Papeterie", "Bénéficiaire", "FICT", "12500.00", "2345678.90", "2026-11-02", "02.11.2026", fx.IBAN)


def codes(octets, **kw):
    try:
        lire(octets, **kw)
    except Refus as r:
        return r.codes
    raise AssertionError("le fichier aurait dû être refusé")


def remplacer_une_fois(octets, avant, apres):
    assert octets.count(avant) == 1, avant
    return octets.replace(avant, apres)


class Base(SansReseau):
    def lu(self, octets, *, controle="ok", ouverture=V["ouverture"], cloture=V["cloture"], iban=True, **kw):
        l = lire(octets, **kw)
        self.assertEqual(sorted((str(t.date), t.montant_centimes) for t in l.transactions), V["ops"])
        self.assertEqual(l.controle, controle)
        if controle == "ok":
            self.assertEqual((l.solde_ouverture, l.solde_cloture), (ouverture, cloture))
        self.assertEqual(l.iban_empreinte, ibanlib.empreinte(fx.IBAN) if iban else None)
        self.assertTrue(all(t.devise == "CHF" and t.compte == "ubs" for t in l.transactions))
        return l


# ------------------------------------------------------------------------------------------------ CSV : structure réelle du propriétaire
class StructureReelle(Base):
    def test_preambule_aux_soldes_vides_lu_non_verifiable(self):
        """Mesure du superviseur (29/11) : sur 1652214 ces fichiers étaient refusés « solde_preambule_illisible ». Un solde VIDE = absent."""
        l = self.lu(f.csv_nouveau(), controle="non_verifiable")
        self.assertEqual((l.format, l.version, len(l.transactions)), ("csv", "ubs-fr", V["nombre"]))
        self.assertIsNone(l.solde_ouverture); self.assertIsNone(l.solde_cloture)

    def test_en_tete_exact_et_descriptions_avec_point_virgule(self):
        o = f.csv_nouveau()
        self.assertTrue(o.startswith(b"\xef\xbb\xbfNum\xc3\xa9ro de compte:;"))
        self.assertIn("Date de transaction;Heure de transaction;Date de comptabilisation;Date de valeur;Devise;Débit;Crédit;Sous-montant;Solde;No de transaction;"
                      "Description1;Description2;Description3;Notes de bas de page;\r\n".encode(), o)
        self.assertIn(b"Solde initial:;;\r\n", o); self.assertIn(b"Solde final:;;\r\n", o)
        libs = [t.libelle_brut for t in lire(o).transactions]
        self.assertTrue(any("Client Exemple A SA" in x and "honoraires" in x and "FICT-A-11" in x for x in libs), "Description1-3 recollées, « ; » compris")

    def test_soldes_du_preambule_presents_sont_controles(self):
        self.lu(f.csv_nouveau(soldes_preambule=True))
        faux = remplacer_une_fois(f.csv_nouveau(soldes_preambule=True), b";" + f._mt(V["cloture"]).encode() + b";", b";" + f._mt(V["cloture"] + 100).encode() + b";")
        self.assertEqual(codes(faux), [("ecart_solde", 1)])

    def test_un_seul_solde_present_ne_bloque_pas(self):
        o = remplacer_une_fois(f.csv_nouveau(soldes_preambule=True), b"Solde final:;" + f._mt(V["cloture"]).encode() + b";", b"Solde final:;;")
        l = lire(o)
        self.assertEqual(sorted((str(t.date), t.montant_centimes) for t in l.transactions), V["ops"])

    def test_solde_present_mais_illisible_reste_refuse(self):
        o = remplacer_une_fois(f.csv_nouveau(soldes_preambule=True), b"Solde initial:;" + f._mt(V["ouverture"]).encode() + b";", b"Solde initial:;douze;")
        self.assertEqual(codes(o), [("solde_preambule_illisible", 1)])

    def test_soldes_de_ligne(self):
        self.lu(f.csv_nouveau(soldes_lignes=True, soldes_preambule=True))

    def test_ordre_croissant_ou_decroissant_meme_resultat(self):
        a, d = lire(f.csv_nouveau(ordre="asc")), lire(f.csv_nouveau(ordre="desc"))
        self.assertEqual([(t.date, t.montant_centimes) for t in a.transactions], [(t.date, t.montant_centimes) for t in d.transactions])
        self.assertEqual([str(t.date) for t in d.transactions], sorted(str(t.date) for t in d.transactions), "remis de l'ancien au récent")

    def test_doublon_reel_du_meme_jour_garde(self):
        """Deux achats identiques le 12.11 (même libellé, même montant) : deux mouvements, jamais fusionnés."""
        self.assertEqual(sum(1 for t in lire(f.csv_nouveau()).transactions if str(t.date) == "2026-11-12" and t.montant_centimes == -4590), 2)


class CsvVariantes(Base):
    def test_langues_du_nouvel_e_banking(self):
        for langue in ("fr", "de", "en", "it"):
            with self.subTest(langue=langue):
                self.lu(f.csv_nouveau(langue=langue), controle="non_verifiable")
                self.lu(f.csv_nouveau(langue=langue, soldes_preambule=True))

    def test_encodages_et_fins_de_ligne(self):
        for enc in ("utf-8-sig", "utf-8", "utf-16-le", "utf-16-be", "utf-16-le-sans-bom", "cp1252"):
            for fin in ("\r\n", "\n"):
                with self.subTest(encodage=enc, fin=fin):
                    l = self.lu(f.csv_nouveau(encodage=enc, fin_ligne=fin, soldes_preambule=True))
                    self.assertTrue(any("Gérance Fictive" in t.libelle_brut for t in l.transactions), "accents intacts")

    def test_utf16_empreinte_du_fichier_depose(self):
        o = f.csv_nouveau(encodage="utf-16-le")
        self.assertEqual(lire(o).sha256, __import__("hashlib").sha256(o).hexdigest())

    def test_dates_milliers_et_signe_du_debit(self):
        for forme in ("iso", "ch", "ch2"):
            for milliers in ("", "'"):
                for negatif in (True, False):
                    with self.subTest(date=forme, milliers=milliers, debit_negatif=negatif):
                        self.lu(f.csv_nouveau(forme_date=forme, milliers=milliers, debit_negatif=negatif, soldes_preambule=True))

    def test_ordre_groupe_jamais_compte_deux_fois(self):
        for langue in ("fr", "de"):
            with self.subTest(langue=langue):
                l = self.lu(f.csv_nouveau(langue=langue, details=True, soldes_preambule=True))
                self.assertEqual(len(l.transactions), V["nombre"]); self.assertEqual(l.ignorees, 2)

    def test_pieds_total_et_notes(self):
        l = self.lu(f.csv_nouveau(pied="total", soldes_preambule=True)); self.assertIn("lignes_de_pied_ignorees", l.avertissements)
        l = self.lu(f.csv_nouveau(pied="note", soldes_preambule=True)); self.assertIn("lignes_de_pied_ignorees", l.avertissements)
        self.assertEqual(codes(f.csv_nouveau(pied="total_faux")), [("totaux_imprimes_differents", 1)])

    def test_ancien_e_banking_quatre_langues(self):
        for langue in ("de", "fr", "en", "it"):
            for enc in ("cp1252", "utf-8-sig"):
                with self.subTest(langue=langue, encodage=enc):
                    l = self.lu(f.csv_ancien(langue, encodage=enc))
                    self.assertEqual((l.version, l.ignorees), ("ubs-ancien", 2))

    def test_export_mouvements_sans_iban_demande_confirmation(self):
        for langue in ("fr", "de", "en", "it"):
            with self.subTest(langue=langue):
                o = f.csv_mouvements(langue)
                self.assertEqual(codes(o), [("iban_absent", 1)])
                l = self.lu(o, iban=False, compte_confirme=True)
                self.assertIn("compte_confirme_sans_iban", l.avertissements)

    def test_colonnes_inconnues_et_sans_titres_refuses_pour_associer(self):
        self.assertEqual(codes(f.csv_inconnu()), [("profil_ubs_non_reconnu", 1)])
        self.assertEqual(codes(f.csv_sans_entete()), [("profil_ubs_non_reconnu", 1)])

    def test_aucune_valeur_du_fichier_dans_un_refus(self):
        for o in (f.csv_nouveau(pied="total_faux"), f.csv_inconnu(), f.csv_mouvements(), f.pdf_ubs(report_faux=True), f.pdf_ubs(sens_faux=True)):
            try:
                lire(o)
            except Refus as r:
                texte = repr(r.codes) + " ".join(service.message(c) for c, _ in r.codes)
                for d in DONNEES:
                    self.assertNotIn(d, texte)


# ------------------------------------------------------------------------------------------------ PDF
class Pdf(Base):
    def test_releve_pdf_trois_langues_soldes_et_reports_controles(self):
        for langue in ("fr", "de", "en"):
            with self.subTest(langue=langue):
                l = self.lu(f.pdf_ubs(langue))
                self.assertEqual((l.format, l.version), ("pdf", "pdf-ubs-texte"))
                self.assertIn("reports_de_solde_controles", l.avertissements)

    def test_pdf_non_compresse_et_police_proportionnelle(self):
        self.lu(f.pdf_courier(f.pages_releve(), compresser=False))
        try:
            import reportlab  # noqa: F401
        except ImportError:
            self.skipTest("reportlab absent")
        self.lu(f.pdf_ubs_helvetica("fr"))

    def test_libelles_sur_plusieurs_lignes_recolles(self):
        libs = [t.libelle_brut for t in lire(f.pdf_ubs()).transactions]
        self.assertTrue(any("Gérance Fictive SA" in x and "Rue Inventée 1" in x and "FICT 0000 11" in x for x in libs))

    def test_une_seule_page_ou_beaucoup_de_pages(self):
        self.lu(f.pdf_courier(f.pages_releve(par_page=200)))
        self.lu(f.pdf_courier(f.pages_releve(par_page=4)))

    def test_refus_report_faux_sens_faux_sans_soldes(self):
        self.assertIn(("report_incoherent", 1), codes(f.pdf_ubs(report_faux=True)))
        self.assertIn(("sens_incoherent", 1), codes(f.pdf_ubs(sens_faux=True)))
        self.assertEqual(codes(f.pdf_ubs(sans_soldes=True)), [("pdf_soldes_absents", 1)])

    def test_scan_protege_abime_inconnu(self):
        self.assertEqual(codes(f.pdf_scan()), [("pdf_sans_texte", 1)])
        self.assertEqual(codes(f.pdf_inconnu()), [("pdf_tableau_introuvable", 1)])
        self.assertEqual(codes(b"%PDF-1.4 ..."), [("pdf_illisible", 1)])
        protege = f.pdf_ubs().replace(b"/Root 1 0 R", b"/Root 1 0 R /Encrypt 99 0 R")
        self.assertEqual(codes(protege), [("pdf_protege", 1)])

    def test_pdf_sans_iban(self):
        o = f.pdf_ubs(iban="")
        self.assertEqual(codes(o), [("iban_absent", 1)])
        self.lu(o, iban=False, compte_confirme=True)

    def test_apercu_anonymise_du_pdf_inconnu(self):
        a = releve_pdf.apercu(f.pdf_inconnu())
        self.assertTrue(a)
        for l in a:
            self.assertRegex(l, r"^[9x\W_ ]*$")

    def test_aucun_programme_externe_dans_l_application(self):
        src = open(releve_pdf.__file__, encoding="utf-8").read()
        self.assertNotRegex(src, r"import (subprocess|pdf_poppler)|from \. import .*pdf_poppler")
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(releve_pdf.__file__), "pdf_poppler.py")))


# ------------------------------------------------------------------------------------------------ service et « Associer les colonnes »
class Service(SansReseau):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp(); self.db = os.path.join(self.tmp, "fin-annee.db"); schema.migrate(self.db)
        self.assertTrue(service.configurer_iban(self.db, fx.IBAN_ESPACES))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True); super().tearDown()

    def n(self, table):
        c = sqlite3.connect(self.db); v = c.execute("SELECT COUNT(*) FROM " + table).fetchone()[0]; c.close(); return v

    def reglages(self):
        c = sqlite3.connect(self.db); v = dict(c.execute("SELECT cle,valeur FROM fin_reglage").fetchall()); c.close(); return v

    def journal(self):
        c = sqlite3.connect(self.db); v = [r[0] for r in c.execute("SELECT action FROM fin_journal ORDER BY id").fetchall()]; c.close(); return v

    def test_structure_reelle_importee_une_fois(self):
        r = service.importer(self.db, f.csv_nouveau())
        self.assertEqual((r.statut, r.nb_nouveaux, r.controle), ("importe", V["nombre"], "non_verifiable"))
        self.assertEqual(service.importer(self.db, f.csv_nouveau()).statut, "deja_importe")
        self.assertEqual(self.n("fin_mouvement"), V["nombre"])

    def test_pdf_importe_puis_csv_meme_periode_refuse(self):
        r = service.importer(self.db, f.pdf_ubs())
        self.assertEqual((r.statut, r.nb_nouveaux, r.controle), ("importe", V["nombre"], "ok"))
        imp = service.lister(self.db)[0]
        self.assertEqual((imp["format"], imp["version"]), ("csv", "pdf-ubs-texte"))
        r = service.importer(self.db, f.csv_nouveau())
        self.assertEqual((r.statut, r.rejets[0][0]), ("rejete", "autre_format_meme_periode"))
        self.assertEqual(self.n("fin_mouvement"), V["nombre"])

    def test_iban_d_un_autre_compte_refuse_meme_si_case_cochee(self):
        o = f.csv_nouveau(iban=fx.IBAN_AUTRE)
        r = service.importer(self.db, o, compte_confirme=True)
        self.assertEqual((r.statut, r.rejets[0][0]), ("rejete", "iban_inattendu"))

    def test_sans_iban_importe_seulement_si_confirme(self):
        r = service.importer(self.db, f.csv_mouvements()); self.assertEqual((r.statut, r.rejets[0][0]), ("rejete", "iban_absent"))
        self.assertEqual(self.n("fin_mouvement"), 0)
        r = service.importer(self.db, f.csv_mouvements(), compte_confirme=True); self.assertEqual((r.statut, r.nb_nouveaux), ("importe", V["nombre"]))

    def test_analyse_ne_donne_que_les_titres(self):
        a = service.analyser_colonnes(f.csv_inconnu())
        self.assertEqual(a["etat"], "colonnes")
        self.assertEqual(a["titres"], ["Buchungstag", "Verwendungszweck", "Umsatz", "Kontostand"])
        self.assertRegex(a["empreinte"], r"^[0-9a-f]{64}$")
        self.assertEqual(a["proposition"].get("date"), 0)
        texte = repr(a)
        for d in DONNEES:
            self.assertNotIn(d, texte)

    def test_diagnostic_anonymise_si_aucun_titre(self):
        a = service.analyser_colonnes(f.csv_sans_entete())
        self.assertEqual(a["etat"], "introuvable"); self.assertEqual(len(a["apercu"]), 3)
        for l in a["apercu"]:
            self.assertRegex(l, r"^[9x\W_ ]*$"); self.assertNotIn("Fictif", l)
        self.assertEqual(csv_detecte.anonymiser("Paiement 12.11.2026 -123.45"), "xxxxxxxx 99.99.9999 -999.99")

    def choix(self, **kw):
        c = {"date": "0", "libelle": "1", "montant": "2", "solde": "3"}
        c.update(kw)
        return c

    def test_associer_importe_garde_et_relit_puis_oublie(self):
        o = f.csv_inconnu()
        self.assertEqual(service.importer(self.db, o).rejets[0][0], "profil_ubs_non_reconnu")
        a = service.analyser_colonnes(o)
        r = service.associer_et_importer(self.db, o, self.choix(), a["empreinte"])
        self.assertEqual((r.statut, r.nb_nouveaux, r.controle), ("importe", V["nombre"], "ok"))      # colonne de solde associée : chaîne des soldes contrôlée
        self.assertEqual((r.ouverture, r.cloture), (V["ouverture"], V["cloture"]))
        self.assertIn("colonnes_associees", r.avertissements)
        self.assertEqual(sorted((str(t["date"]), t["montant"]) for t in service_mouvements(self.db)), V["ops"])
        gardes = self.reglages()
        self.assertEqual(gardes["csv_assoc_titres"], a["empreinte"]); self.assertLessEqual(len(gardes["csv_assoc_colonnes"]), 64)
        for v in gardes.values():
            self.assertNotIn("Buchungstag", v); self.assertNotIn("Umsatz", v)
        self.assertIsNotNone(service.association_gardee(self.db))
        self.assertIn("association_gardee", self.journal())
        # un fichier suivant de la MÊME forme est lu tout seul
        suivant = o.rsplit(b"\n", 2)[0] + b"\n"
        r = service.importer(self.db, suivant)
        self.assertEqual(r.statut, "importe"); self.assertEqual(r.nb_nouveaux, 0)
        # oublier
        self.assertTrue(service.oublier_association(self.db)); self.assertFalse(service.oublier_association(self.db))
        self.assertIsNone(service.association_gardee(self.db)); self.assertIn("association_oubliee", self.journal())
        self.assertEqual(service.importer(self.db, suivant + b"\n").rejets[0][0], "profil_ubs_non_reconnu")

    def test_association_debit_credit(self):
        o = ("Konto;%s\n\nTag;Zweck;Aus;Ein\n" % fx.IBAN_ESPACES + "".join(
            "%s;%s;%s;%s\n" % (d.strftime("%d.%m.%Y"), f._q(" ".join(x for x in desc if x)), f._mt(-c) if c < 0 else "", f._mt(c) if c > 0 else "")
            for d, desc, c, _ in f.operations())).encode("utf-8")
        a = service.analyser_colonnes(o); self.assertEqual(a["etat"], "colonnes")
        r = service.associer_et_importer(self.db, o, {"date": "0", "libelle": "1", "debit": "2", "credit": "3"}, a["empreinte"])
        self.assertEqual((r.statut, r.nb_nouveaux), ("importe", V["nombre"]))
        self.assertEqual(sorted((str(t["date"]), t["montant"]) for t in service_mouvements(self.db)), V["ops"])

    def test_choix_invalides_refuses_et_rien_garde(self):
        o = f.csv_inconnu(); e = service.analyser_colonnes(o)["empreinte"]
        for choix, code in ((self.choix(date=""), "association_incomplete"), (self.choix(libelle=""), "association_incomplete"),
                            (self.choix(montant=""), "association_sans_montant"), (self.choix(debit="3", credit="3", solde=""), "association_montant_ambigu"),
                            (self.choix(solde="2"), "association_colonne_repetee"), (self.choix(date="9"), "association_invalide"),
                            (self.choix(date="x"), "association_invalide")):
            with self.subTest(code=code):
                r = service.associer_et_importer(self.db, o, choix, e)
                self.assertEqual((r.statut, r.rejets[0][0]), ("rejete", code))
        r = service.associer_et_importer(self.db, o, self.choix(), "0" * 64)
        self.assertEqual(r.rejets[0][0], "association_autre_fichier")
        r = service.associer_et_importer(self.db, f.csv_sans_entete(), self.choix(), e)
        self.assertEqual(r.rejets[0][0], "association_autre_fichier")
        self.assertEqual((self.n("fin_mouvement"), self.n("fin_import")), (0, 0))
        self.assertNotIn("csv_assoc_colonnes", self.reglages())

    def test_mauvais_choix_de_colonnes_refuse_et_non_garde(self):
        """Montant pris dans la colonne du solde : la chaîne des soldes ne tient pas -> refus, l'association n'est PAS gardée."""
        o = f.csv_inconnu(); e = service.analyser_colonnes(o)["empreinte"]
        r = service.associer_et_importer(self.db, o, self.choix(montant="3", solde="2"), e)
        self.assertEqual(r.statut, "rejete")
        self.assertIsNone(service.association_gardee(self.db)); self.assertEqual(self.n("fin_mouvement"), 0)

    def test_chaque_nouveau_code_a_une_phrase_sans_camt_comme_seule_issue(self):
        nouveaux = ("pdf_illisible", "pdf_sans_texte", "pdf_protege", "pdf_tableau_introuvable", "pdf_trop_de_pages", "pdf_soldes_absents", "report_incoherent",
                    "sens_incoherent", "dates_hors_ordre", "totaux_imprimes_differents", "ligne_illisible", "ligne_sans_montant", "periode_illisible",
                    "association_invalide", "association_incomplete", "association_sans_montant", "association_montant_ambigu", "association_colonne_repetee",
                    "association_autre_fichier", "profil_ubs_non_reconnu", "iban_absent", "format_inconnu", "format_illisible")
        for c in nouveaux:
            with self.subTest(code=c):
                self.assertNotIn("Fichier refusé (code", service.message(c)); self.assertGreater(len(service.message(c)), 25)
        for c, t in service.MESSAGES.items():
            with self.subTest(message=c):
                self.assertNotRegex(t, r"(?i)déposer (un|le) camt|camt\.053 conseillé|camt\.053 \(\.xml\)")


def service_mouvements(db):
    c = sqlite3.connect(db); c.row_factory = sqlite3.Row
    v = [dict(r) for r in c.execute("SELECT date, montant_centimes AS montant FROM fin_mouvement").fetchall()]
    c.close(); return v


# ------------------------------------------------------------------------------------------------ écran
class Ecran(_import.Ecran):
    locals().update({n: None for n in dir(_import.Ecran) if n.startswith("test_")})      # les tests de test_fin_annee_import ne sont pas rejoués ici

    def associer(self, octets, empreinte, choix, nom="export.csv", confirme=False):
        data = dict(choix, releve=(io.BytesIO(octets), nom), empreinte=empreinte)
        if confirme:
            data["compte_confirme"] = "1"
        return self.c.post("/fin-annee/releves/associer", data=data, content_type="multipart/form-data")

    def test_ecran_n_invite_plus_au_camt(self):
        self.compte()
        h = self.c.get("/fin-annee").get_data(as_text=True)
        self.assertIn("export CSV (.csv) ou relevé PDF (.pdf)", h); self.assertNotIn("camt.053 conseillé", h)
        self.assertIn('accept=".csv,.txt,.pdf,.xml"', h); self.assertIn("C'est bien le relevé de ce compte UBS", h)

    def test_structure_reelle_par_l_ecran(self):
        self.compte()
        h = self.depose(f.csv_nouveau(), "export.csv").get_data(as_text=True)
        self.assertIn("Relevé importé", h); self.assertIn("non vérifié", h); self.assertIn("CSV UBS", h)

    def test_pdf_par_l_ecran(self):
        self.compte()
        h = self.depose(f.pdf_ubs(), "releve.pdf").get_data(as_text=True)
        self.assertIn("Relevé importé", h); self.assertIn("PDF UBS", h); self.assertIn("cohérent", h)

    def test_case_compte_confirme(self):
        self.compte()
        h = self.depose(f.csv_mouvements(), "mouvements.csv").get_data(as_text=True)
        self.assertIn("Relevé refusé", h); self.assertIn("cochez la case", h)
        r = self.c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(f.csv_mouvements()), "m.csv"), "compte_confirme": "1"},
                        content_type="multipart/form-data")
        h = r.get_data(as_text=True)
        self.assertIn("Relevé importé", h); self.assertIn("vous avez confirmé", h)

    def test_parcours_associer_les_colonnes(self):
        self.compte()
        o = f.csv_inconnu()
        h = self.depose(o, "inconnu.csv").get_data(as_text=True)
        self.assertIn("Relevé refusé", h); self.assertIn("Associer les colonnes", h); self.assertIn('action="/fin-annee/releves/associer"', h)
        for t in ("Buchungstag", "Verwendungszweck", "Umsatz", "Kontostand"):
            self.assertIn(">%s</option>" % t, h)
        for d in DONNEES:
            self.assertNotIn(d, h)
        e = re.search(r'name="empreinte" value="([0-9a-f]{64})"', h).group(1)
        self.assertRegex(h, r'<select id="assocDate" name="date">.*?<option value="0" selected>Buchungstag</option>')
        h = self.associer(o, e, {"date": "0", "libelle": "1", "montant": "2", "solde": "3"}).get_data(as_text=True)
        self.assertIn("Relevé importé", h); self.assertIn("colonnes que vous avez associées", h); self.assertIn("Oublier les colonnes associées", h)
        h = self.c.post("/fin-annee/releves/associer/oublier", follow_redirects=True).get_data(as_text=True)
        self.assertIn("ont été oubliées", h); self.assertNotIn("Oublier les colonnes associées", h)

    def test_associer_choix_incomplet_garde_le_formulaire(self):
        self.compte()
        o = f.csv_inconnu()
        e = service.analyser_colonnes(o)["empreinte"]
        h = self.associer(o, e, {"date": "0", "libelle": "1"}).get_data(as_text=True)
        self.assertIn("Indiquer la colonne du montant", h); self.assertIn("Associer les colonnes", h)
        self.assertIn('<option value="1" selected>Verwendungszweck</option>', h)
        self.assertEqual(service.totaux(self.fin), 0)

    def test_associer_sans_fichier(self):
        self.compte()
        h = self.c.post("/fin-annee/releves/associer", data={"date": "0"}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("choisir de nouveau le même fichier", h)

    def test_sans_titres_et_pdf_inconnu_diagnostic_anonymise(self):
        self.compte()
        h = self.depose(f.csv_sans_entete(), "x.csv").get_data(as_text=True)
        self.assertIn("Ligne des titres de colonnes introuvable", h); self.assertIn('id="apercuAnonyme"', h)
        self.assertNotIn("Fictif", h); self.assertNotIn("123.45", h); self.assertNotIn("<select", h)
        h = self.depose(f.pdf_inconnu(), "x.pdf").get_data(as_text=True)
        self.assertIn("Tableau des mouvements introuvable dans ce PDF", h); self.assertIn("export CSV", h); self.assertNotIn("Banque Fictive", h)

    def test_drapeau_eteint_et_garde_d_acces_des_nouvelles_routes(self):
        for u in ("/fin-annee/releves/associer", "/fin-annee/releves/associer/oublier"):
            r = self.anon().post(u); self.assertEqual(r.status_code, 302, u)
            self.assertEqual(self.c.get(u).status_code, 405, u)
        os.environ.pop("FIN_ANNEE_ENABLED", None)
        for u in ("/fin-annee/releves/associer", "/fin-annee/releves/associer/oublier"):
            self.assertEqual(self.c.post(u).status_code, 404, u); self.assertEqual(self.anon().post(u).status_code, 404, u)


if __name__ == "__main__":
    unittest.main()
