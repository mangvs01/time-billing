"""BILL-RC54 — classement appris par TIERS, ordres groupés découpés, ventilation, page « Valider la page », « Tiers et règles », règles de base suisses,
comptes annuels et grands livres des exercices précédents, règlements de l'exercice précédent. Données ENTIÈREMENT INVENTÉES (tests/fixtures_fin_annee_rc54.py,
structure des vrais exports UBS relevée par le superviseur), bases jetables. Run:  python -m unittest tests.test_fin_annee_rc54_classement"""
import hashlib, html, io, os, re, shutil, socket, sqlite3, tempfile, unittest
from unittest import mock

os.environ.setdefault("APP_PASSWORD", "mot-de-passe-de-test-123"); os.environ.setdefault("SECRET_KEY", "k" * 40); os.environ.setdefault("COOKIE_SECURE", "0")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), "bill-rc54-boot.db"))
import app.app as m
from app.fin_annee import journal, schema
from app.fin_annee.importation import service as releves, iban as ibanlib
from app.fin_annee.comptabilite import categorisation as cat, plan, service as cs
from app.fin_annee.grandlivre import service as gl
from app.fin_annee.tresorerie import service as tres
try:
    from app.fin_annee.importation import tiers as tierslib
    from app.fin_annee.comptabilite import apprentissage as appr, classement as cl
    from app.fin_annee.anterieur import service as ant
except ImportError:            # code antérieur à rc54 (preuve d'échec sur 3eb06b6, extrait par git archive) : chaque test échoue alors séparément
    tierslib = appr = cl = ant = None
from tests import fixtures_fin_annee as fx, fixtures_fin_annee_f2 as f2, fixtures_fin_annee_rc54 as f
from tests import fixtures_fin_annee_rc53 as f53

AUJ = "2026-12-01"


class Base(unittest.TestCase):
    def setUp(self):
        self._env = {k: os.environ.pop(k, None) for k in ("FIN_ANNEE_ENABLED", "FIN_ANNEE_DB_PATH", "QR_BILL_ENABLED", "INVOICE_CHECK_WORDS")}
        os.environ["INVOICE_CHECK_WORDS"] = ""; os.environ["FIN_ANNEE_ENABLED"] = "1"
        self.tmp = tempfile.mkdtemp(); self.db = os.path.join(self.tmp, "timebilling.db"); self.fin = os.path.join(self.tmp, "fin-annee.db")
        m.DB = self.db; m.init(); m.APP.config["TESTING"] = True; f2.base_facturation(self.db)
        schema.migrate(self.fin); self.assertTrue(releves.configurer_iban(self.fin, fx.IBAN_ESPACES)); cs.initialiser(self.fin)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        for k, v in self._env.items():
            os.environ.pop(k, None)
            if v is not None: os.environ[k] = v

    def sql(self, q, a=()):
        c = sqlite3.connect(self.fin)
        try: return c.execute(q, a).fetchall()
        finally: c.close()

    def importe(self, octets):
        r = releves.importer(self.fin, octets); self.assertIn(r.statut, ("importe", "deja_importe"), r.rejets); return r

    def mid(self, nom, mois, annee=2026):
        """Identifiant du mouvement du tiers `nom` (contrepartie) du mois donné."""
        r = self.sql("SELECT id FROM fin_mouvement WHERE contrepartie=? AND substr(date,1,7)=?", (nom, "%04d-%02d" % (annee, mois)))
        self.assertEqual(len(r), 1, (nom, mois, r)); return r[0][0]

    def etat(self, mid):
        r = self.sql("SELECT compte, source, regle, etat FROM fin_categorisation WHERE mouvement_id=?", (mid,)); return r[0] if r else None


# ---------------------------------------------------------------------------------------------------------------------------------------- 1. le tiers
class TiersUBS(unittest.TestCase):
    def test_nom_sans_adresse_iban_en_empreinte_mode_et_motif_court(self):
        ops = {o[1][0].split(";")[0]: o for o in f.operations(9)}
        t = tierslib.extraire(ops["Jean Exemple"][1])
        self.assertEqual((t.nom, t.cle, t.mode, t.motif), ("Jean Exemple", "jean exemple", "ebanking", "Salaire septembre 2026"))
        self.assertEqual(t.iban, ibanlib.empreinte(f.IBAN_EMPLOYE)); self.assertEqual(t.iban_fin, ibanlib.fin(f.IBAN_EMPLOYE)); self.assertNotIn("CH", t.iban)
        self.assertEqual(t.affiche(), "Jean Exemple — Salaire septembre 2026")
        for nom, attendu in (("Gérance du Lac SA", "gerance du lac"), ("Caisse cantonale genevoise de compensation", "caisse cantonale genevoise de compensation"),
                             ("Client Exemple SA", "client exemple"), ("Migros Genève Fictive", "migros geneve fictive")):
            self.assertEqual(tierslib.extraire(ops[nom][1]).cle, attendu)
        self.assertEqual(tierslib.extraire(ops["Client Exemple SA"][1]).mode, "credit"); self.assertEqual(tierslib.extraire(ops["Migros Genève Fictive"][1]).mode, "carte")

    def test_meme_tiers_d_un_mois_a_l_autre_alors_que_le_libelle_change(self):
        for nom in ("Jean Exemple", "Gérance du Lac SA", "Caisse cantonale genevoise de compensation"):
            a = [o for o in f.operations(9) if o[1][0].startswith(nom)][0][1]; b = [o for o in f.operations(11) if o[1][0].startswith(nom)][0][1]
            self.assertNotEqual(" ".join(a), " ".join(b))                                              # le libellé recollé change (mois, référence)
            self.assertEqual(tierslib.extraire(a).cle, tierslib.extraire(b).cle); self.assertEqual(tierslib.extraire(a).iban, tierslib.extraire(b).iban)
            self.assertEqual(tierslib.depuis_libelle(" ".join(a)).cle, tierslib.extraire(a).cle)      # mouvements importés avant rc54 (libellé recollé) : même clé

    def test_ligne_totale_d_un_ordre_groupe_n_a_pas_de_tiers_et_le_detail_en_a_un(self):
        total = [o for o in f.operations(9) if o[3]][0]
        self.assertEqual(tierslib.extraire(total[1]).nom, ""); self.assertIsNone(tierslib.extraire(total[1]).cle)
        d = tierslib.extraire(total[3][0][1]); self.assertEqual((d.nom, d.cle), ("Fournisseur Alpha Sàrl", "fournisseur alpha")); self.assertEqual(d.iban, ibanlib.empreinte(f.IBAN_ALPHA))


# ---------------------------------------------------------------------------------------------------------------------------------------- 2. import, ordres groupés
class OrdresGroupes(Base):
    def test_contrepartie_le_nom_du_tiers_et_un_mouvement_par_sous_montant(self):
        r = self.importe(f.csv_ubs(9)); self.assertEqual(r.groupes, dict(decoupes=1, parties=3, signales=0, laisses=0))
        noms = {x[0] for x in self.sql("SELECT contrepartie FROM fin_mouvement")}
        self.assertTrue({"Jean Exemple", "Gérance du Lac SA", "Fournisseur Alpha Sàrl", "Imprimerie Beta SA", "Gamma Conseil"} <= noms)
        parent = self.sql("SELECT id, montant_centimes, date FROM fin_mouvement WHERE libelle LIKE 'Ordre groupé%'")[0]
        parts = self.sql("SELECT m.montant_centimes, m.date, s.rang, s.origine FROM fin_sous_mouvement s JOIN fin_mouvement m ON m.id=s.mouvement_id WHERE s.parent_id=? ORDER BY s.rang", (parent[0],))
        self.assertEqual([p[0] for p in parts], [-80000, -42050, -15000]); self.assertEqual(sum(p[0] for p in parts), parent[1]); self.assertEqual({p[1] for p in parts}, {parent[2]})
        self.assertEqual({p[3] for p in parts}, {"releve"})
        cs.classer(self.fin); self.assertIsNone(self.etat(parent[0]))                                  # le total ne se classe plus : ses parties oui
        self.assertTrue(all(self.etat(i) for (i,) in self.sql("SELECT mouvement_id FROM fin_sous_mouvement")))

    def test_ordres_de_2_a_5_sous_montants(self):
        for n in (2, 3, 4, 5):
            with self.subTest(n=n):
                self.tearDown(); self.setUp()
                g = [(-(10000 + 100 * k), (f"Fournisseur {chr(65 + k)}{chr(65 + k)} SA;Rue {k}; 1000 Lausanne", "", f"Facture {k}; IBAN: {f.iban(50 + k)}")) for k in range(n)]
                r = self.importe(f.csv_ubs(9, groupe=g)); self.assertEqual((r.groupes["decoupes"], r.groupes["parties"]), (1, n))
                self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_sous_mouvement")[0][0], n)

    def test_detail_qui_ne_tombe_pas_juste_garde_l_ordre_entier_et_le_signale(self):
        r = self.importe(f.csv_ubs(9, total_force=-137000))                                            # total imprimé ≠ somme des sous-montants (−1370.50)
        self.assertEqual(r.groupes["signales"], 1); self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_sous_mouvement")[0][0], 0)
        self.assertEqual(self.sql("SELECT motif, nb_lignes FROM fin_ordre_signale"), [("sous_montants_differents", 3)])
        cs.classer(self.fin); pid = self.sql("SELECT mouvement_id FROM fin_ordre_signale")[0][0]; self.assertIsNotNone(self.etat(pid))    # gardé entier : il se classe

    def test_grand_livre_et_tresorerie_ne_comptent_jamais_deux_fois(self):
        self.importe(f.csv_ubs(9)); cs.classer(self.fin)
        g = gl.construire(self.fin, self.db, 2026, AUJ)
        banque = sum(d - c for e in g["ecritures"] if e.source == "releve" for k, d, c in e.lignes if k == "1020")
        self.assertEqual(banque, sum(o[2] for o in f.operations(9)))                                   # = mouvements du relevé, total de l'ordre compté une fois
        libelles = [e.libelle for e in g["ecritures"] if e.source == "releve"]
        self.assertFalse(any(l.startswith("Ordre groupé") for l in libelles)); self.assertTrue(any(l.startswith("Imprimerie Beta SA") for l in libelles))
        with mock.patch.object(tres.suivi, "credits_libres", wraps=tres.suivi.credits_libres) as espion:
            tres.construire(self.fin, self.db, AUJ)
        vus = espion.call_args[0][0]; self.assertEqual(len(vus), len(f.operations(9)))                    # la trésorerie voit l'argent : le total, pas les parties
        self.assertEqual(sum(x["montant_centimes"] for x in vus), sum(o[2] for o in f.operations(9)))

    def test_releve_rc53_redepose_decoupe_ses_ordres_sauf_classe_a_la_main(self):
        octets = f.csv_ubs(9); self.importe(octets)
        schema.retour_v8(self.fin); schema.migrate(self.fin)                                           # état d'une base rc53 : total sans détail
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_sous_mouvement")[0][0], 0)
        r = self.importe(octets); self.assertEqual(r.statut, "deja_importe"); self.assertEqual((r.groupes["decoupes"], r.groupes["parties"]), (1, 3))
        self.tearDown(); self.setUp(); self.importe(octets); schema.retour_v8(self.fin); schema.migrate(self.fin)
        pid = self.sql("SELECT id FROM fin_mouvement WHERE libelle LIKE 'Ordre groupé%'")[0][0]; self.assertEqual(cs.valider(self.fin, pid, "6500", apprendre=False), "ok")
        r = self.importe(octets); self.assertEqual((r.groupes["decoupes"], r.groupes["laisses"]), (0, 1)); self.assertEqual(self.etat(pid)[0:2], ("6500", "humain"))


# ---------------------------------------------------------------------------------------------------------------------------------------- 3. apprentissage
class Apprentissage(Base):
    def trois_mois_et_classer_le_premier(self, apprendre=True):
        self.importe(f.csv_ubs(9))                                                                    # pas encore examinés : la personne les classe elle-même
        d = [(self.mid("Jean Exemple", 9), "5000", apprendre), (self.mid("Gérance du Lac SA", 9), "6000", apprendre),
             (self.mid("Caisse cantonale genevoise de compensation", 9), "5700", apprendre)]
        return cl.valider_page(self.fin, d)

    def test_salaire_loyer_avs_du_premier_mois_classes_a_la_main_les_deux_suivants_seuls(self):
        r = self.trois_mois_et_classer_le_premier(); self.assertEqual(r["classes"], 3); self.assertTrue(r["lot"])
        for mois in (10, 11):
            self.importe(f.csv_ubs(mois)); n = cs.appliquer_tiers(self.fin); self.assertGreaterEqual(n, 3)
            for nom, compte in (("Jean Exemple", "5000"), ("Gérance du Lac SA", "6000"), ("Caisse cantonale genevoise de compensation", "5700")):
                e = self.etat(self.mid(nom, mois)); self.assertEqual((e[0], e[1], e[3]), (compte, "regle", "categorisee"), (nom, mois)); self.assertTrue(e[2].startswith("tiers-"))
        regles = self.sql("SELECT genre, sens, compte, source FROM fin_regle_tiers ORDER BY id")
        self.assertIn(("iban", "debit", "5000", "appris"), regles); self.assertIn(("nom", "debit", "5000", "appris"), regles)
        self.assertNotIn("CH", repr(self.sql("SELECT cle FROM fin_regle_tiers WHERE genre='iban'")))                   # l'IBAN n'est gardé qu'en empreinte

    def test_mois_deja_importes_classes_tout_de_suite_par_propagation(self):
        for mois in (9, 10, 11): self.importe(f.csv_ubs(mois))
        cs.classer(self.fin)
        r = cl.valider_page(self.fin, [(self.mid("Jean Exemple", 9), "5000", True)]); self.assertEqual(r["propages"], 2)
        self.assertEqual([self.etat(self.mid("Jean Exemple", k))[0] for k in (10, 11)], ["5000", "5000"])

    def test_un_classement_humain_n_est_jamais_ecrase_par_une_regle(self):
        for mois in (9, 10, 11): self.importe(f.csv_ubs(mois))
        self.assertEqual(cs.valider(self.fin, self.mid("Jean Exemple", 10), "5800", apprendre=False), "ok")
        self.assertEqual(cs.valider(self.fin, self.mid("Jean Exemple", 9), "5000"), "ok")
        self.assertEqual(self.etat(self.mid("Jean Exemple", 10))[:2], ("5800", "humain")); self.assertEqual(self.etat(self.mid("Jean Exemple", 11))[0], "5000")
        cs.classer(self.fin); cs.appliquer_tiers(self.fin); self.assertEqual(self.etat(self.mid("Jean Exemple", 10))[:2], ("5800", "humain"))

    def test_sans_la_case_aucune_regle_et_les_suivants_ne_bougent_pas(self):
        self.trois_mois_et_classer_le_premier(apprendre=False); self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_regle_tiers")[0][0], 0)
        self.importe(f.csv_ubs(10)); self.assertEqual(cs.appliquer_tiers(self.fin), 0)                 # « même tiers que l'an dernier » ne vaut que pour les ANNÉES précédentes
        self.assertIsNone(self.etat(self.mid("Jean Exemple", 10)))

    def test_l_iban_passe_avant_le_nom(self):
        self.importe(f.csv_ubs(9)); cs.valider(self.fin, self.mid("Jean Exemple", 9), "5000")
        ops = [o for o in f.operations(10) if o[1][0].startswith("Jean Exemple")]
        d, desc, c, s = ops[0]; autre = [(d, ("J. Exemple Jean;Chemin Inventé 9; 1227 Carouge", desc[1], desc[2]), c, s)]       # autre nom, MÊME IBAN
        self.importe(f.csv_ubs(10, ops=autre)); cs.appliquer_tiers(self.fin)
        e = self.etat(self.mid("J. Exemple Jean", 10)); self.assertEqual(e[0], "5000"); regle = self.sql("SELECT genre FROM fin_regle_tiers WHERE id=?", (int(e[2][6:]),))
        self.assertEqual(regle, [("iban",)])

    def test_meme_tiers_autre_sens_n_est_pas_touche(self):
        self.importe(f.csv_ubs(9)); cs.valider(self.fin, self.mid("Client Exemple SA", 9), "1100")
        self.assertEqual(self.sql("SELECT DISTINCT sens FROM fin_regle_tiers"), [("credit",)])

    def test_une_regle_de_base_est_remplacee_par_le_choix_humain_pour_ce_tiers(self):
        for mois in (9, 10): self.importe(f.csv_ubs(mois))
        cs.classer(self.fin); self.assertEqual(self.etat(self.mid("Caisse cantonale genevoise de compensation", 10))[:3], ("5700", "regle", "b-avs"))
        cs.valider(self.fin, self.mid("Caisse cantonale genevoise de compensation", 9), "5720")
        self.assertEqual(self.etat(self.mid("Caisse cantonale genevoise de compensation", 10))[0], "5720")

    def test_gros_montant_du_meme_tiers_classe_seul_apres_choix_humain(self):
        self.importe(f.csv_ubs(9)); cs.classer(self.fin); self.assertEqual(self.etat(self.mid("Gérance du Lac SA", 9))[3], "a_valider")    # 3 200 ≥ seuil 3 000
        cs.valider(self.fin, self.mid("Gérance du Lac SA", 9), "6000"); self.importe(f.csv_ubs(10)); cs.appliquer_tiers(self.fin)
        self.assertEqual(self.etat(self.mid("Gérance du Lac SA", 10))[0::3], ("6000", "categorisee"))

    def test_annuler_la_page_defait_tout_y_compris_les_regles(self):
        for mois in (9, 10): self.importe(f.csv_ubs(mois))
        cs.classer(self.fin); avant = self.sql("SELECT * FROM fin_categorisation ORDER BY mouvement_id")
        r = cl.valider_page(self.fin, [(self.mid("Jean Exemple", 9), "5000", True), (self.mid("Gérance du Lac SA", 9), "6000", True)])
        self.assertNotEqual(self.sql("SELECT compte FROM fin_categorisation ORDER BY mouvement_id"), [x[1:2] for x in avant])
        a = cl.annuler(self.fin, r["lot"]); self.assertEqual(a["laisses"], 0)
        self.assertEqual([x[:7] for x in self.sql("SELECT * FROM fin_categorisation ORDER BY mouvement_id")], [x[:7] for x in avant])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_regle_tiers")[0][0], 0); self.assertIsNone(cl.annuler(self.fin, r["lot"]))

    def test_annuler_reexamine_ce_que_la_regle_a_classe_depuis(self):
        r = self.trois_mois_et_classer_le_premier(); self.importe(f.csv_ubs(10)); cs.appliquer_tiers(self.fin)
        self.assertTrue(self.etat(self.mid("Jean Exemple", 10))[2].startswith("tiers-"))
        cl.annuler(self.fin, r["lot"]); e = self.etat(self.mid("Jean Exemple", 10)); self.assertFalse((e[2] or "").startswith("tiers-"))

    def test_journal_sans_contenu(self):
        self.trois_mois_et_classer_le_premier(); self.importe(f.csv_ubs(10)); cs.appliquer_tiers(self.fin)
        texte = repr(self.sql("SELECT * FROM fin_journal"))
        for marque in ("Jean", "Exemple", "Gérance", "5000", "6000", "CH"): self.assertNotIn(marque, texte)


# ---------------------------------------------------------------------------------------------------------------------------------------- 4. règles de base suisses
class ReglesDeBase(Base):
    def regle(self, libelle, montant=-10000, contrepartie=None):
        c = sqlite3.connect(self.fin); c.row_factory = sqlite3.Row
        try: ens = cs._ensemble(c)
        finally: c.close()
        t = tierslib.pour_mouvement(libelle, contrepartie)
        r = cat.appliquer_regles(ens, cs.Mvt("1", libelle, contrepartie, None, montant, tiers_iban=t.iban, tiers_cle=t.cle)); return (r.categorie, r.a_confirmer) if r else None

    def test_libelles_suisses_courants(self):
        cas = (("SUVA;Fluhmattstrasse 1; 6002 Luzern Ordre e-banking Raison du paiement: Prime LAA 2026", "5730", False),
               ("Groupe Mutuel Entreprise;Rue 1; 1920 Martigny Ordre e-banking Raison du paiement: IJM indemnités journalières", "5740", False),        # BILL-RC54-GL : IJM en 5740
               ("Ausgleichskasse Fictive;Strasse 1; 8000 Zürich Ordre e-banking Raison du paiement: AHV Beiträge", "5700", False),
               ("FER CIAM;Rue 2; 1205 Genève Ordre e-banking Raison du paiement: allocations familiales", "5700", False),
               ("Fondation collective LPP Fictive;Rue 3; 1000 Lausanne Ordre e-banking Raison du paiement: cotisations 2e pilier", "5720", False),
               ("ESTV Eidg. Steuerverwaltung;Eigerstrasse 65; 3003 Bern Ordre e-banking Raison du paiement: Verrechnungssteuer", "2206", True),
               ("AFC Genève;Rue du Stand 26; 1204 Genève Ordre e-banking Raison du paiement: ICC acompte 2026", "2208", True),
               ("Jean Exemple;Rue 4; 1227 Carouge Ordre e-banking Raison du paiement: Salaire novembre 2026", "5000", True),
               ("Wincasa SA;Rue 5; 8000 Zürich Ordre e-banking Raison du paiement: Mietzins Dezember", "6000", False),
               ("AMAG Leasing AG;Rue 6; 8000 Zürich Ordre e-banking Raison du paiement: Leasing 12/2026", "6200", False),
               ("SIG Services Industriels de Genève;Ch. du Château-Bloch 2; 1219 Le Lignon Ordre e-banking Raison du paiement: électricité", "6400", False),
               ("Romande Energie SA;Rue 7; 1110 Morges Ordre e-banking Raison du paiement: facture 123", "6400", False),
               ("Swisscom (Schweiz) AG;Alte Tiefenaustrasse 6; 3050 Bern Ordre e-banking Raison du paiement: facture mobile", "6510", False),
               ("Prix pour ordres de paiement e-banking Frais Décompte 11.2026", "6940", False),
               ("Frais de tenue de compte Décompte de prix 4e trimestre", "6940", False),
               ("Viseca Card Services SA;Rue 8; 8152 Glattbrugg Ordre e-banking Raison du paiement: décompte carte de crédit", "6500", True),
               ("Infomaniak Network SA;Rue 9; 1227 Carouge Paiement carte de débit No de carte XXXX 1234", "6570", False),
               ("CFF SBB;Hilfikerstrasse 1; 3000 Bern Paiement carte de débit billet", "6640", False),
               ("Restaurant du Parc Fictif;Rue 10; 1201 Genève Paiement carte de débit", "6640", False),
               ("Lyreco Switzerland AG;Rue 11; 8000 Zürich Ordre e-banking Raison du paiement: fournitures de bureau", "6500", False),
               ("Zurich Compagnie d'Assurances SA;Rue 12; 8002 Zürich Ordre e-banking Raison du paiement: RC entreprise", "6300", False))
        for lib, compte, prop in cas:
            with self.subTest(lib=lib[:40]): self.assertEqual(self.regle(lib), (compte, prop))

    def test_une_adresse_a_zurich_n_est_pas_une_assurance(self):
        self.assertIsNone(self.regle("Atelier Fictif GmbH;Bahnhofstrasse 1; 8001 Zürich Ordre e-banking Raison du paiement: Facture 2026-5"))

    def test_meme_tiers_que_l_an_dernier(self):
        ops = [o for o in f.operations(11, annee=2025) if o[1][0].startswith("Gamma") or o[3]]
        self.importe(f.csv_ubs(11, annee=2025)); cs.valider(self.fin, self.mid("Gamma Conseil", 11, 2025), "6530", apprendre=False)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_regle_tiers")[0][0], 0)
        self.importe(f.csv_ubs(9)); cs.classer(self.fin)
        e = self.etat(self.mid("Gamma Conseil", 9)); self.assertEqual(e[0], "6530"); self.assertTrue(e[2].startswith("historique-"))

    def test_regles_apprises_avant_regles_de_base(self):
        self.assertLess(appr.PRIO_IBAN, appr.PRIO_NOM); self.assertLess(appr.PRIO_NOM, appr.PRIO_GL); self.assertLess(appr.PRIO_GL, cs.PRIORITE_APPRISE)
        self.assertLess(appr.PRIO_HISTORIQUE, min(r.priorite for r in cat.charger_regles(open(cs.FICHIER_REGLES, "rb").read(),
                        {c["numero"]: cat.Compte(c["numero"], c["libelle"], c["nature"]) for c in plan.lire_plan_pme()["comptes"]}).regles))


# ---------------------------------------------------------------------------------------------------------------------------------------- 5. page « Valider la page », tiers
class PageEtTiers(Base):
    def test_page_pre_remplie_cent_lignes_et_filtre_tous(self):
        for mois in (9, 10, 11): self.importe(f.csv_ubs(mois))
        cs.classer(self.fin); p = cl.page_classement(self.fin)
        self.assertEqual(p["total"], self.sql("SELECT COUNT(*) FROM fin_categorisation WHERE etat='a_valider'")[0][0])
        self.assertTrue(all(l["choix"] == (l["propose"] or "") for l in p["lignes"]))
        self.assertEqual(cl.page_classement(self.fin, "tous")["total"], self.sql("SELECT COUNT(*) FROM fin_mouvement WHERE id NOT IN (SELECT parent_id FROM fin_sous_mouvement)")[0][0])
        with mock.patch.object(cl, "PAGE", 5):
            p2 = cl.page_classement(self.fin, "tous", 2); self.assertEqual((len(p2["lignes"]), p2["page"]), (5, 2))
        self.assertEqual(cl.PAGE, 100)

    def test_valider_la_page_ne_touche_pas_une_ligne_inchangee_et_refuse_en_clair(self):
        self.importe(f.csv_ubs(9)); cs.classer(self.fin)
        frais = self.sql("SELECT id FROM fin_mouvement WHERE libelle LIKE 'Prix pour%'")[0][0]; avant = self.etat(frais)
        r = cl.valider_page(self.fin, [(frais, "6940", True), (self.mid("Client Exemple SA", 9), "3400", True), (self.mid("Gamma Conseil", 9), "", True)])
        self.assertEqual(r["classes"], 0); self.assertEqual(r["refus"], [(self.mid("Client Exemple SA", 9), "encaissement_en_produit")]); self.assertEqual(self.etat(frais), avant)

    def test_liste_des_tiers_et_changer_le_compte_d_un_tiers(self):
        for mois in (9, 10, 11): self.importe(f.csv_ubs(mois))
        cs.classer(self.fin); cs.valider(self.fin, self.mid("Jean Exemple", 11), "5000", apprendre=False)
        t = [x for x in cl.liste_tiers(self.fin)["tiers"] if x["nom"] == "Jean Exemple"][0]; self.assertEqual((t["n"], t["humains"], t["sens"]), (3, 1, "debit"))
        r = cl.changer_tiers(self.fin, t["cle"], "debit", "5800"); self.assertEqual((r["code"], r["reclasses"], r["humains"]), ("ok", 2, 0))
        self.assertEqual([self.etat(self.mid("Jean Exemple", k))[0] for k in (9, 10, 11)], ["5800", "5800", "5000"])         # celui classé à la main ne bouge pas…
        r2 = cl.changer_tiers(self.fin, t["cle"], "debit", "5810", aussi=[str(self.mid("Jean Exemple", 11))]); self.assertEqual(r2["humains"], 1)     # … sauf si on le coche
        self.assertEqual(self.etat(self.mid("Jean Exemple", 11))[:2], ("5810", "humain"))
        cl.annuler(self.fin, r2["lot"]); self.assertEqual([self.etat(self.mid("Jean Exemple", k))[0] for k in (9, 10, 11)], ["5800", "5800", "5000"])
        self.assertEqual(cl.changer_tiers(self.fin, "nom:inconnu", "debit", "5800")["code"], "tiers_inconnu")

    def test_desactiver_une_regle_reexamine_ses_mouvements(self):
        for mois in (9, 10): self.importe(f.csv_ubs(mois))
        cs.valider(self.fin, self.mid("Gamma Conseil", 9), "6530")
        ids = [g["id"] for g in cl.regles_tiers(self.fin)]; self.assertTrue(ids)
        for i in ids: cl.desactiver_regle_tiers(self.fin, i)
        self.assertEqual(self.etat(self.mid("Gamma Conseil", 9))[:2], ("6530", "humain")); self.assertNotEqual((self.etat(self.mid("Gamma Conseil", 10)) or (None,))[0], "6530")


# ---------------------------------------------------------------------------------------------------------------------------------------- 6. ventilation, exercice précédent
class Ventilation(Base):
    def test_ventiler_a_la_main_un_ordre_sans_detail_puis_annuler(self):
        self.importe(f.csv_ubs(9, total_force=-137000)); pid = self.sql("SELECT mouvement_id FROM fin_ordre_signale")[0][0]
        self.assertEqual(cl.ventiler(self.fin, pid, [(100000, "Fournisseur Alpha", "6500"), (30000, "Beta", None)])["code"], "somme_differente")
        r = cl.ventiler(self.fin, pid, [(80000, "Fournisseur Alpha", "6500"), (42000, "Imprimerie Beta", "6600"), (15000, "Gamma Conseil", None)]); self.assertEqual(r["code"], "ok")
        parts = self.sql("SELECT m.id, m.montant_centimes FROM fin_sous_mouvement s JOIN fin_mouvement m ON m.id=s.mouvement_id WHERE s.parent_id=? ORDER BY s.rang", (pid,))
        self.assertEqual([p[1] for p in parts], [-80000, -42000, -15000]); self.assertEqual(self.etat(parts[0][0])[:2], ("6500", "humain")); self.assertIsNone(self.etat(pid))
        self.assertEqual(cl.ventiler(self.fin, pid, [(137000, "x", None)])["code"], "deja_ventile")
        g = gl.construire(self.fin, self.db, 2026, AUJ); self.assertEqual(sum(d - c for e in g["ecritures"] for k, d, c in e.lignes if k in ("6500", "6600")), 122000)
        cl.annuler(self.fin, r["lot"]); self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_sous_mouvement")[0][0], 0); self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_mouvement")[0][0], 7)

    def test_rattacher_a_l_exercice_precedent_sans_effet_sur_le_resultat(self):
        ops = [(f.dt.date(2026, 1, 5), ("Client Exemple SA;Avenue Fictive 10; 1204 Genève", "Crédit", "Raison du paiement: Facture 2025-40"), 412100, None)]
        self.importe(f.csv_ubs(1, ops=ops)); mid = self.mid("Client Exemple SA", 1)
        avant = gl.construire(self.fin, self.db, 2026, AUJ)["etats"]["resultat"]["total"]["total"]
        r = cl.rattacher(self.fin, mid); self.assertEqual(r["code"], "ok"); self.assertEqual(self.etat(mid), ("1100", "humain", "anterieur", "validee"))
        apres = gl.construire(self.fin, self.db, 2026, AUJ)["etats"]["resultat"]["total"]["total"]; self.assertEqual(avant, apres)
        cl.annuler(self.fin, r["lot"]); r2 = cl.rattacher(self.fin, mid, 400000); self.assertEqual(r2["code"], "ok")
        parts = self.sql("SELECT m.id, m.montant_centimes, s.origine FROM fin_sous_mouvement s JOIN fin_mouvement m ON m.id=s.mouvement_id ORDER BY s.rang")
        self.assertEqual([(p[1], p[2]) for p in parts], [(400000, "anterieur"), (12100, "manuel")]); self.assertEqual(self.etat(parts[0][0])[0::2], ("1100", "anterieur"))
        self.assertEqual(cl.rattacher(self.fin, mid, 400000)["code"], "mouvement_ventile")

    def test_virement_entre_comptes_de_la_societe_sans_effet_sur_le_resultat(self):
        ops = [(f.dt.date(2026, 9, 7), ("Virement compte épargne Société Exemple", "Ordre e-banking", "Raison du paiement: transfert"), -500000, None)]
        self.importe(f.csv_ubs(9, ops=ops)); mid = self.sql("SELECT id FROM fin_mouvement")[0][0]
        avant = gl.construire(self.fin, self.db, 2026, AUJ)["etats"]["resultat"]["total"]["total"]
        self.assertEqual(cs.valider(self.fin, mid, "1000"), "ok")
        self.assertEqual(gl.construire(self.fin, self.db, 2026, AUJ)["etats"]["resultat"]["total"]["total"], avant)


# ---------------------------------------------------------------------------------------------------------------------------------------- 7. exercices précédents
class ExercicesPrecedents(Base):
    def test_bilan_2025_soldes_d_ouverture_2026_saisie_manuelle_prioritaire(self):
        r = ant.deposer(self.fin, f.pdf_comptes_annuels()); self.assertEqual((r["ok"], r["genre"], r["annee"], r["controle"]), (True, "comptes_annuels", 2025, "ok"))
        g = gl.construire(self.fin, self.db, 2026, AUJ); self.assertEqual(g["ouverture"], {})                         # rien tant que la reprise n'est pas confirmée
        self.assertEqual(ant.reprendre(self.fin, r["document_id"], {}), "ok")
        g = gl.construire(self.fin, self.db, 2026, AUJ)
        self.assertEqual(g["ouverture"]["1020"], 6234500); self.assertEqual(g["ouverture"]["1100"], 412100); self.assertEqual(g["ouverture"]["2970"], -3408400)
        self.assertTrue(g["etats"]["bilan"]["affiche"])
        self.assertEqual(gl.enregistrer_ouverture(self.fin, 2026, "1020", 6000000), "ok")
        g = gl.construire(self.fin, self.db, 2026, AUJ); self.assertEqual(g["ouverture"]["1020"], 6000000); self.assertIn("1020", g["ouverture_saisie"])
        self.assertEqual(ant.deposer(self.fin, f.pdf_comptes_annuels())["code"], "deja_depose")

    def test_ecart_actif_passif_liste_jamais_corrige(self):
        r = ant.deposer(self.fin, f.pdf_comptes_annuels(ecart=12345)); self.assertEqual((r["controle"], r["ecart"]), ("ecart", -12345))
        self.assertEqual(self.sql("SELECT montant FROM fin_anterieur_poste WHERE libelle='Total passif'"), [(7066600 + 12345,)])

    def test_le_pdf_n_est_pas_garde_et_le_journal_est_sans_contenu(self):
        octets = f.pdf_comptes_annuels(); ant.deposer(self.fin, octets)
        with open(self.fin, "rb") as fh: brut = fh.read()
        self.assertNotIn(b"%PDF", brut); self.assertNotIn(octets[200:260], brut)
        self.assertEqual(self.sql("SELECT action, empreinte FROM fin_journal WHERE action='anterieur_depose'"), [("anterieur_depose", hashlib.sha256(octets).hexdigest())])
        self.assertNotIn("Liquidit", repr(self.sql("SELECT * FROM fin_journal")))

    def test_refus_en_clair(self):
        self.assertEqual(ant.deposer(self.fin, b"pas un pdf")["code"], "pas_un_pdf"); self.assertEqual(ant.deposer(self.fin, f53.pdf_scan())["code"], "pdf_sans_texte")
        self.assertEqual(ant.deposer(self.fin, f53.pdf_inconnu())["code"], "document_non_reconnu"); self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_anterieur_document")[0][0], 0)

    def test_grand_livre_2025_classement_appris_incoherences_et_comparaison(self):
        self.importe(f.csv_ubs(9))
        r = ant.deposer(self.fin, f.pdf_grand_livre()); self.assertEqual((r["genre"], r["annee"], r["controle"]), ("grand_livre", 2025, "ok")); self.assertGreaterEqual(r["regles"], 3)
        regles = {(g["nom"], g["sens"]): g["compte"] for g in cl.regles_tiers(self.fin) if g["source"] == "grand_livre"}
        self.assertEqual(regles.get(("Jean Exemple", "debit")), "5000"); self.assertEqual(regles.get(("Gérance du Lac SA", "debit")), "6000")
        self.assertEqual(regles.get(("Fournisseur Alpha Sàrl", "debit")), "6500"); self.assertEqual(regles.get(("Client Exemple SA", "credit")), "1100")
        # BILL-RC54-GL : les règles reprises classent dès le dépôt les mouvements déjà importés (4) ; plus rien à faire ensuite
        self.assertEqual(r["classes"], 4); self.assertEqual(cs.appliquer_tiers(self.fin), 0); self.assertEqual(self.etat(self.mid("Jean Exemple", 9))[:2], ("5000", "regle"))
        cs.valider(self.fin, self.mid("Gérance du Lac SA", 9), "6100")                                              # l'humain passe avant le grand livre
        self.importe(f.csv_ubs(10)); cs.appliquer_tiers(self.fin); self.assertEqual(self.etat(self.mid("Gérance du Lac SA", 10))[0], "6100")
        inc = ant.incoherences(self.fin); self.assertEqual([(i["tiers"], i["par_annee"]) for i in inc], [("swisscom abonnement", {2025: ["6510", "6570"]})])
        self.assertNotIn(("Swisscom", "debit"), regles)
        cmp = ant.comparaison(self.fin, 2026); self.assertEqual(cmp["5000"][2025], 650000); self.assertEqual(cmp["1020"][2025], 5100000 + 1450000 - 1067800)

    def test_grand_livre_ajoute_au_plan_un_compte_de_la_fiduciaire(self):
        pages = f.pages_grand_livre(); pages[0] += [[(0, "Compte", "g"), (8, "6599", "g"), (14, "Frais divers fiduciaire", "g")],
                                                    [(0, "Date", "g"), (12, "C/P", "g"), (18, "Pièce", "g"), (26, "Libellé", "g"), (67, "Débit", "g"), (80, "Crédit", "g"), (95, "Solde", "g")],
                                                    [(26, "Solde à nouveau 6599", "g"), (100, "0.00", "d")], [(0, "20.11.2025", "g"), (12, "1020", "g"), (18, "99", "g"), (26, "Divers fictif", "g"), (72, "10.00", "d"), (100, "10.00", "d")]]
        r = ant.deposer(self.fin, f53.pdf_courier(pages)); self.assertTrue(r["ok"])
        self.assertEqual(self.sql("SELECT origine, libelle FROM fin_compte WHERE numero='6599'"), [("fiduciaire", "Frais divers fiduciaire")])

    def test_encaissement_de_janvier_egal_a_un_debiteur_d_ouverture_propose_reglement_2025(self):
        ops = [(f.dt.date(2026, 1, 5), ("Client Exemple SA;Avenue Fictive 10; 1204 Genève", "Crédit", "Raison du paiement: Facture 2025-40"), 412100, None),
               (f.dt.date(2026, 2, 9), ("Autre Client Fictif Sàrl;Rue 1; 1000 Lausanne", "Crédit", "Raison du paiement: Facture 2026-02"), 250000, None)]
        self.importe(f.csv_ubs(1, ops=ops)); cs.classer(self.fin); self.assertIsNone(self.etat(self.mid("Client Exemple SA", 1))[0])
        self.assertNotEqual(self.sql("SELECT regle FROM fin_categorisation WHERE mouvement_id=?", (self.mid("Client Exemple SA", 1),))[0][0], "reglement-anterieur")   # sans bilan : rien
        r = ant.deposer(self.fin, f.pdf_comptes_annuels()); ant.reprendre(self.fin, r["document_id"], {}); cs.classer(self.fin)
        self.assertEqual(self.sql("SELECT propose, regle, etat FROM fin_categorisation WHERE mouvement_id=?", (self.mid("Client Exemple SA", 1),)), [("1100", "reglement-anterieur", "a_valider")])
        self.assertNotEqual(self.sql("SELECT regle FROM fin_categorisation WHERE mouvement_id=?", (self.mid("Autre Client Fictif Sàrl", 2),))[0][0], "reglement-anterieur")
        p = cl.page_classement(self.fin); l = [x for x in p["lignes"] if x["id"] == self.mid("Client Exemple SA", 1)][0]
        self.assertEqual((l["choix"], l["source"]), ("1100", "proposé : règlement de l'exercice précédent"))


# ---------------------------------------------------------------------------------------------------------------------------------------- 8. schéma v9 additif, aller-retour
class Schema(Base):
    def test_v9_additive_aller_retour_avec_donnees(self):
        self.assertEqual(schema.VERSION, 12); self.importe(f.csv_ubs(9)); cs.classer(self.fin)
        n_parents = self.sql("SELECT COUNT(*) FROM fin_mouvement WHERE id NOT IN (SELECT mouvement_id FROM fin_sous_mouvement)")[0][0]
        self.assertEqual(schema.retour_v8(self.fin), 8); self.assertEqual(schema.version(self.fin), 8)
        self.assertFalse({"fin_regle_tiers", "fin_sous_mouvement", "fin_lot", "fin_anterieur_document"} & set(schema.tables(self.fin)))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_mouvement")[0][0], n_parents)                        # le relevé redevient celui de rc53
        self.assertEqual(schema.migrate(self.fin), 12); self.assertEqual(schema.retour_v8(self.fin), 8); self.assertEqual(schema.retour_v8(self.fin), 8); self.assertEqual(schema.migrate(self.fin), 12)          # v10 (BILL-RAPPROCHER-HISTORIQUE), v11 (BILL-ALERTES-QUITTANCER) et v12 (BILL-REVENUS-ENCAISSEMENT) : retour_v8 les retire aussi
        schema.rollback(self.fin); self.assertEqual(schema.tables(self.fin), [])

    def test_aucune_ecriture_dans_la_base_de_facturation(self):
        def sha(p):
            with open(p, "rb") as fh: return hashlib.sha256(fh.read()).hexdigest()
        avant = sha(self.db); self.importe(f.csv_ubs(9)); cs.classer(self.fin); cl.valider_page(self.fin, [(self.mid("Jean Exemple", 9), "5000", True)])
        ant.deposer(self.fin, f.pdf_comptes_annuels()); gl.construire(self.fin, self.db, 2026, AUJ); self.assertEqual(sha(self.db), avant)


# ---------------------------------------------------------------------------------------------------------------------------------------- 9. écrans
class Ecrans(Base):
    def setUp(self):
        super().setUp()
        self._sock = socket.socket.connect
        def refuse(*a, **k): raise AssertionError("accès réseau interdit")
        socket.socket.connect = refuse
        os.environ["FIN_ANNEE_DB_PATH"] = self.fin
        self.c = m.APP.test_client(); self.assertEqual(self.c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code, 302)

    def tearDown(self):
        socket.socket.connect = self._sock; super().tearDown()

    def txt(self, r): self.assertEqual(r.status_code, 200); return html.unescape(r.get_data(as_text=True))

    def test_page_a_classer_un_formulaire_deux_boutons_sans_script_et_validation(self):
        r = self.c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(f.csv_ubs(9)), "sept.csv")}, content_type="multipart/form-data")
        h = self.txt(r); self.assertIn("1 ordre groupé découpé", h)
        self.c.post("/fin-annee/comptes/classer")
        h = self.txt(self.c.get("/fin-annee/classement"))
        self.assertEqual(h.count("Valider la page</button>"), 2); self.assertEqual(h.count('<form method="post" action="/fin-annee/classement/valider"'), 1)
        self.assertIn("aussi les suivantes (même tiers)", h); self.assertIn("Jean Exemple", h); self.assertIn("Imprimerie Beta SA", h)
        corps = h.split('<section class="panel" id="classement">')[1].split("</section>")[0]; self.assertNotIn("<script", corps)       # aucun script dans la page (hors menu commun)
        jean, gerance = self.mid("Jean Exemple", 9), self.mid("Gérance du Lac SA", 9)
        r = self.c.post("/fin-annee/classement/valider", data={"ids": [str(jean), str(gerance)], "compte_%d" % jean: "5000", "suivantes_%d" % jean: "1", "compte_%d" % gerance: "6000"},
                        follow_redirects=True)
        h = self.txt(r); self.assertIn("Page validée : 2 mouvements classés par vous", h); self.assertEqual(self.etat(jean)[:2], ("5000", "humain"))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_regle_tiers WHERE genre='nom'")[0][0], 1)                    # seule la ligne cochée apprend
        lot = self.sql("SELECT MAX(id) FROM fin_lot")[0][0]; h = self.txt(self.c.post("/fin-annee/lot/%d/annuler" % lot, follow_redirects=True)); self.assertIn("Geste annulé", h)
        self.assertNotEqual((self.etat(jean) or (None, None))[1], "humain")
        r = self.c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(f.csv_ubs(10)), "oct.csv")}, content_type="multipart/form-data"); self.txt(r)

    def test_import_suivant_classe_seul_et_le_dit(self):
        self.c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(f.csv_ubs(9)), "sept.csv")}, content_type="multipart/form-data")
        self.c.post("/fin-annee/comptes/valider", data={"mouvement_id": str(self.mid("Jean Exemple", 9)), "compte": "5000", "suivantes": "1"})
        h = self.txt(self.c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(f.csv_ubs(10)), "oct.csv")}, content_type="multipart/form-data"))
        self.assertIn("1 mouvement classé tout seul", h); self.assertEqual(self.etat(self.mid("Jean Exemple", 10))[0], "5000")

    def test_tiers_mouvement_ventiler_et_bilan_de_l_an_dernier(self):
        self.c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(f.csv_ubs(9, total_force=-137000)), "sept.csv")}, content_type="multipart/form-data")
        h = self.txt(self.c.get("/fin-annee/tiers")); self.assertIn("Tiers et règles", h); self.assertIn("Gérance du Lac SA", h)
        cle = [t for t in cl.liste_tiers(self.fin)["tiers"] if t["nom"] == "Jean Exemple"][0]["cle"]
        h = self.txt(self.c.get("/fin-annee/tiers/detail", query_string={"cle": cle, "sens": "debit"})); self.assertIn("Changer le compte de ce tiers", h)
        h = self.txt(self.c.post("/fin-annee/tiers/changer", data={"cle": cle, "sens": "debit", "compte": "5000"}, follow_redirects=True)); self.assertIn("Compte du tiers changé : 1 mouvement reclassé", h)
        pid = self.sql("SELECT mouvement_id FROM fin_ordre_signale")[0][0]
        h = self.txt(self.c.get("/fin-annee/mouvement/%d" % pid)); self.assertIn("Ordre groupé gardé entier", h); self.assertIn("Ventiler", h)
        h = self.txt(self.c.post("/fin-annee/mouvement/%d/ventiler" % pid, data={"montant_1": "800", "libelle_1": "Fournisseur Alpha", "compte_1": "6500", "montant_2": "570", "libelle_2": "Beta"},
                                 follow_redirects=True)); self.assertIn("Mouvement ventilé en 2 parties", h); self.assertIn("Parties (2)", h)
        h = self.txt(self.c.post("/fin-annee/exercices-precedents/deposer", data={"document": (io.BytesIO(f.pdf_comptes_annuels()), "bilan-2025.pdf")}, content_type="multipart/form-data",
                                 follow_redirects=True)); self.assertIn("Comptes annuels 2025 lus", h); self.assertIn("contrôle OK", h); self.assertIn("Reprendre comme soldes d'ouverture 2026", h)
        did = self.sql("SELECT id FROM fin_anterieur_document")[0][0]
        h = self.txt(self.c.post("/fin-annee/exercices-precedents/%d/reprendre" % did, data={}, follow_redirects=True)); self.assertIn("Soldes repris", h)
        h = self.txt(self.c.get("/fin-annee/grand-livre?annee=2026")); self.assertIn("repris du bilan 2025", h); self.assertIn("Comparaison avec les exercices précédents", h)
        for u in ("/fin-annee/classement", "/fin-annee/tiers", "/fin-annee/exercices-precedents", "/fin-annee/classement?filtre=tous"):
            h = self.txt(self.c.get(u))
            for lien in ('href="/fin-annee/classement"', 'href="/fin-annee/tiers"', 'href="/fin-annee/exercices-precedents"'): self.assertIn(lien, h)

    def test_drapeau_eteint_404(self):
        os.environ.pop("FIN_ANNEE_ENABLED", None)
        for u in ("/fin-annee/classement", "/fin-annee/tiers", "/fin-annee/exercices-precedents", "/fin-annee/mouvement/1"):
            self.assertEqual(self.c.get(u).status_code, 404)


if __name__ == "__main__":
    unittest.main()
