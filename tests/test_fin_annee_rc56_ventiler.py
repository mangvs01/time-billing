"""BILL-RC56-VENTILER — « ventiler ne marche pas dans billing, il faut que tu identifies les différentes transactions et les classe » (propriétaire, 01/12/2026 22:20).

Cause mesurée par le superviseur sur une copie de la base de production : les relevés CSV UBS importés en rc53 (avant la lecture des lignes « Sous-montant ») gardent
chaque ordre groupé en UN mouvement ; les redéposer était refusé par l'empreinte du fichier ; ventiler à la main obligeait à tout retaper.
Ce que ces tests vérifient :
1. Redéposer un relevé déjà importé (même fichier, ou autre fichier aux mêmes mouvements) découpe les ordres groupés restés entiers, exactement comme un import neuf,
   sans jamais dupliquer un mouvement ni toucher à ce qui est ventilé, signalé, relié à une facture ou rattaché à l'exercice précédent ; un ordre classé à la main en
   entier reste entier sauf si la personne coche « Découper aussi… » ; tout est annulable d'un coup (lot « import ») et journalisé (codes et compteurs).
2. Chaque facture découpée passe aussitôt par le classement (tiers lu dans le nom ET l'IBAN des « Notes de bas de page », règles apprises, règles de base).
3. L'écran « Relevés UBS » invite à redéposer les relevés, avec le nombre d'ordres groupés encore entiers ; plusieurs fichiers d'un coup.
4. « Ventiler » à la main de bout en bout (client Flask) : 1'234.50, virgule, signe, lignes vides, somme fausse (lignes gardées), ligne fautive, rapprochement, annulation.
Données ENTIÈREMENT INVENTÉES (tests/fixtures_fin_annee_rc56.py), bases jetables, aucun réseau.  Run:  python -m unittest tests.test_fin_annee_rc56_ventiler"""
import io, os, re, socket, unittest

from tests.test_fin_annee_rc54_classement import Base, m
from tests import fixtures_fin_annee_rc56 as f
from app.fin_annee import schema
from app.fin_annee.importation import service as releves, lecture
from app.fin_annee.comptabilite import service as cs
try:
    from app.fin_annee.comptabilite import classement as cl, apprentissage as appr
    from app.fin_annee.importation import tiers as tierslib
except ImportError:                                                         # code antérieur (preuve d'échec) : chaque test échoue alors séparément
    cl = appr = tierslib = None


def html_texte(h):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h)).replace("&#39;", "'").replace("&amp;", "&")


class Rc56(Base):
    def setUp(self):
        super().setUp()
        self._sock = socket.socket.connect
        def refuse(*a, **k): raise AssertionError("accès réseau interdit")
        socket.socket.connect = refuse
        os.environ["FIN_ANNEE_DB_PATH"] = self.fin

    def tearDown(self):
        socket.socket.connect = self._sock; super().tearDown()

    def client(self):
        c = m.APP.test_client()
        self.assertEqual(c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code, 302)
        return c

    def etat_rc53(self, *mois):
        """Base telle que la production : relevés importés AVANT la lecture des lignes « Sous-montant » (rc53) — ordres groupés d'un seul tenant."""
        fichiers = [f.csv_ubs(k) for k in mois]
        for o in fichiers:
            self.assertEqual(self.importe(o).statut, "importe")
        schema.retour_v8(self.fin); schema.migrate(self.fin); cs.initialiser(self.fin)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_sous_mouvement")[0][0], 0)
        return fichiers

    def ordres(self):
        return [r[0] for r in self.sql("SELECT id FROM fin_mouvement WHERE libelle LIKE 'Ordre groupé%' ORDER BY date, id")]

    def entiers(self):
        """Mouvements de la banque (pas les parties) : (id, montant) — ne doivent JAMAIS changer au redépôt."""
        return self.sql("SELECT id, montant_centimes, cle_dedup, rang FROM fin_mouvement WHERE id NOT IN (SELECT mouvement_id FROM fin_sous_mouvement) ORDER BY id")

    def parties(self, pid):
        return self.sql("SELECT m.id, m.montant_centimes, m.contrepartie, s.origine FROM fin_sous_mouvement s JOIN fin_mouvement m ON m.id=s.mouvement_id WHERE s.parent_id=? ORDER BY s.rang", (pid,))


# ------------------------------------------------------------------------------------------------------------------------------------------------ 1. redépôt
class Redepot(Rc56):
    def test_le_meme_fichier_redepose_decoupe_ses_ordres_groupes_sans_rien_dupliquer(self):
        (octets,) = self.etat_rc53(9)
        avant, imports = self.entiers(), self.sql("SELECT COUNT(*) FROM fin_import")[0][0]
        r = releves.importer(self.fin, octets)
        self.assertEqual(r.statut, "deja_importe"); self.assertEqual(r.nb_nouveaux, 0)
        self.assertEqual((r.completes["decoupes"], r.completes["parties"], r.completes["signales"], r.completes["laisses"]), (2, 5, 0, 0))
        self.assertEqual(self.entiers(), avant)                                                   # aucun mouvement de la banque ajouté, retiré ni modifié
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_import")[0][0], imports)
        for pid, total in self.sql("SELECT id, montant_centimes FROM fin_mouvement WHERE libelle LIKE 'Ordre groupé%'"):
            p = self.parties(pid); self.assertTrue(p); self.assertEqual(sum(x[1] for x in p), total); self.assertEqual({x[3] for x in p}, {"releve"})
            self.assertIsNone(self.etat(pid))                                                     # le total ne se classe plus : ses factures oui
        self.assertEqual(sorted(x[2] for pid in self.ordres() for x in self.parties(pid)),
                         sorted(["Fournisseur Delta Sàrl", "Imprimerie Epsilon SA", "Zeta Conseil", "Anna Fictive", "Bruno Exemple"]))
        self.assertEqual(self.sql("SELECT genre, nb FROM fin_lot"), [("import", 5)])
        j = self.sql("SELECT action, compteur, empreinte FROM fin_journal WHERE action='ordres_groupes_completes'")
        self.assertEqual(j, [("ordres_groupes_completes", 5, r.sha256)])
        again = releves.importer(self.fin, octets)                                                # une 2e fois : plus rien à faire
        self.assertEqual(again.completes["decoupes"], 0); self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_sous_mouvement")[0][0], 5)

    def test_un_autre_fichier_aux_memes_mouvements_complete_aussi(self):
        self.importe(f.csv_ubs(9, details=False))                                                # export sans ses lignes « Sous-montant »
        avant = self.entiers(); self.assertEqual(len(self.ordres()), 2)
        r = releves.importer(self.fin, f.csv_ubs(9))                                              # le même mois, avec le détail (autre empreinte)
        self.assertEqual(r.statut, "importe"); self.assertEqual(r.nb_nouveaux, 0)
        self.assertEqual((r.completes["decoupes"], r.completes["parties"]), (2, 5))
        self.assertEqual([x[:2] for x in self.entiers()], [x[:2] for x in avant])
        self.assertEqual(len(r.parties_ids), 5)

    def test_classe_a_la_main_reste_entier_sauf_si_demande_et_tout_s_annule(self):
        (octets,) = self.etat_rc53(9)
        pid, autre = self.ordres()
        self.assertEqual(cs.valider(self.fin, pid, "6500", apprendre=False), "ok")
        r = releves.importer(self.fin, octets)
        self.assertEqual((r.completes["decoupes"], r.completes["laisses"], r.completes["classes_entiers"]), (1, 1, 1))
        self.assertEqual(self.parties(pid), []); self.assertEqual(self.etat(pid)[:2], ("6500", "humain")); self.assertTrue(self.parties(autre))
        self.assertEqual(releves.ordres_entiers(self.fin)["classes"], 1)
        r = releves.importer(self.fin, octets, decouper_classes=True)                            # « Découper aussi les ordres classés en entier »
        self.assertEqual((r.completes["decoupes"], r.completes["parties"]), (1, 3)); self.assertIsNone(self.etat(pid))
        lot = r.lot; self.assertEqual(self.sql("SELECT genre FROM fin_lot WHERE id=?", (lot,)), [("import",)])
        self.assertEqual(cl.annuler(self.fin, lot)["laisses"], 0)                                 # « Annuler » : l'ordre redevient entier, avec son classement
        self.assertEqual(self.parties(pid), []); self.assertEqual(self.etat(pid)[:2], ("6500", "humain")); self.assertTrue(self.parties(autre))

    def test_rattache_a_l_exercice_precedent_et_relie_a_une_facture_ne_sont_jamais_decoupes(self):
        (octets,) = self.etat_rc53(9)
        a, b = self.ordres()
        self.assertEqual(cl.rattacher(self.fin, a)["code"], "ok")
        self.sql_ecrire("INSERT INTO fin_rapprochement(mouvement_id,facture_id,facture_numero,montant_centimes,methode,par,statut,cree_le) VALUES(?,?,?,?,?,?,?,?)",
                        (b, 1, "2026-001", 1000, "manuel", "humain", "actif", "2026-12-01T10:00:00Z"))
        self.assertEqual(releves.ordres_entiers(self.fin)["total"], 0)                          # ni l'un ni l'autre n'est « à redéposer »
        r = releves.importer(self.fin, octets, decouper_classes=True)
        self.assertEqual((r.completes["decoupes"], r.completes["laisses"], r.completes["classes_entiers"], r.completes["rapproches"]), (0, 1, 0, 1))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_sous_mouvement WHERE origine='releve'")[0][0], 0)

    def test_ventile_a_la_main_n_est_pas_retouche(self):
        (octets,) = self.etat_rc53(9)
        a, b = self.ordres()
        total = -self.sql("SELECT montant_centimes FROM fin_mouvement WHERE id=?", (a,))[0][0]
        self.assertEqual(cl.ventiler(self.fin, a, [(total - 100, "Fournisseur Delta Sàrl", None), (100, "Divers", None)])["code"], "ok")
        r = releves.importer(self.fin, octets)
        self.assertEqual((r.completes["decoupes"], r.completes["parties"]), (1, 2))              # seul l'autre (les salaires) est découpé
        self.assertEqual([x[3] for x in self.parties(a)], ["manuel", "manuel"])

    def test_detail_qui_ne_tombe_pas_juste_au_redepot_garde_l_ordre_entier_et_le_signale(self):
        octets = f.csv_ubs(9, total_force=-137000)                                              # total imprimé ≠ somme des factures
        self.importe(octets); schema.retour_v8(self.fin); schema.migrate(self.fin)
        r = releves.importer(self.fin, octets)
        self.assertEqual((r.completes["decoupes"], r.completes["signales"]), (1, 1))
        self.assertEqual(self.sql("SELECT motif, nb_lignes FROM fin_ordre_signale"), [("sous_montants_differents", 3)])
        again = releves.importer(self.fin, octets); self.assertEqual((again.completes["decoupes"], again.completes["signales"]), (0, 0))

    def sql_ecrire(self, q, a=()):
        import sqlite3
        c = sqlite3.connect(self.fin)
        try: c.execute(q, a); c.commit()
        finally: c.close()


# ------------------------------------------------------------------------------------------------------------------------------------------------ 2. classement des factures
class ClassementDesParties(Rc56):
    def test_notes_de_bas_de_page_lues_iban_et_communication(self):
        lu = lecture.lire(f.csv_ubs(9), None)
        ordre = [t for t in lu.transactions if t.details][0]
        noms = [tierslib.extraire_detail(d).nom for _, d in ordre.details]
        self.assertEqual(noms, ["Fournisseur Delta Sàrl", "Imprimerie Epsilon SA", "Zeta Conseil"])
        delta = tierslib.extraire_detail(ordre.details[0][1])
        self.assertEqual((delta.iban_fin, delta.motif), (f.IBAN_DELTA.replace(" ", "")[-4:], "Facture D-109"))   # le motif est la communication, pas l'adresse
        self.assertNotIn("Rue", delta.motif)

    def test_chaque_facture_passe_par_le_classement_regle_apprise_et_regle_de_base(self):
        (sept,) = self.etat_rc53(9)
        self.importe(f.csv_ubs(10))                                                              # octobre : import neuf, factures découpées d'office
        delta10 = self.mid("Fournisseur Delta Sàrl", 10)
        self.assertEqual(cs.valider(self.fin, delta10, "4400", apprendre=True), "ok")              # la personne classe Delta une fois (sous-traitance)
        c = self.client()
        h = c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(sept), "septembre.csv")}, content_type="multipart/form-data").get_data(as_text=True)
        t = html_texte(h)
        self.assertIn("2 ordres groupés découpés en 5 factures (fichier déjà importé : rien d'autre n'a changé)", t)
        self.assertIn("Chaque facture est passée par le classement", t)
        delta9 = self.mid("Fournisseur Delta Sàrl", 9)
        e = self.etat(delta9); self.assertEqual((e[0], e[3]), ("4400", "categorisee")); self.assertTrue(e[2].startswith("tiers-"))   # appris (même tiers, même IBAN)
        anna = self.etat(self.mid("Anna Fictive", 9)); self.assertEqual((anna[3],), ("a_valider",))
        self.assertEqual(self.sql("SELECT propose FROM fin_categorisation WHERE mouvement_id=?", (self.mid("Anna Fictive", 9),))[0][0], "5000")   # salaire proposé
        pid = [o for o in self.ordres() if self.sql("SELECT date FROM fin_mouvement WHERE id=?", (o,))[0][0] == "2026-09-15"][0]
        fiche = html_texte(c.get("/fin-annee/mouvement/%d" % pid).get_data(as_text=True))
        self.assertIn("Factures de cet ordre groupé (3)", fiche); self.assertIn("4400 — Prestations de tiers", fiche)
        self.assertIn("IBAN …" + f.IBAN_DELTA.replace(" ", "")[-4:], fiche)
        sal = [o for o in self.ordres() if self.sql("SELECT date FROM fin_mouvement WHERE id=?", (o,))[0][0] == "2026-09-25"][0]
        fiche = html_texte(c.get("/fin-annee/mouvement/%d" % sal).get_data(as_text=True))
        self.assertIn("5000 — Salaires", fiche); self.assertIn("proposé, à confirmer", fiche)
        page = c.get("/fin-annee/classement").get_data(as_text=True)                               # « À classer » : la facture, son compte proposé pré-choisi
        ligne = re.search(r'<tr id="ligne%d">.*?</tr>' % self.mid("Anna Fictive", 9), page, re.S).group(0)
        self.assertIn('<option value="5000" selected>', ligne); self.assertIn('href="/fin-annee/mouvement/%d"' % sal, ligne)


# ------------------------------------------------------------------------------------------------------------------------------------------------ 3. écran « Relevés UBS »
class EcranImporter(Rc56):
    def test_invitation_avec_le_nombre_puis_message_puis_plus_d_invitation(self):
        (octets,) = self.etat_rc53(9)
        c = self.client()
        h = c.get("/fin-annee").get_data(as_text=True)
        inv = html_texte(re.search(r'<div class="warnbox" id="finInvitationOrdres">.*?</div>', h, re.S).group(0))
        self.assertIn("2 ordres groupés ne sont pas encore découpés en factures", inv); self.assertIn("redéposez ci-dessous les relevés CSV déjà importés", inv)
        self.assertNotIn('name="decouper_classes"', h); self.assertRegex(h, r'<input id="fichierReleve" type="file" name="releve"[^>]* multiple')
        rep = c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(octets), "releve.csv")}, content_type="multipart/form-data")
        self.assertEqual(rep.status_code, 200)
        t = html_texte(rep.get_data(as_text=True))
        self.assertIn("2 ordres groupés découpés en 5 factures (fichier déjà importé : rien d'autre n'a changé)", t)
        self.assertNotIn("finInvitationOrdres", rep.get_data(as_text=True))
        self.assertNotIn("finInvitationOrdres", c.get("/fin-annee").get_data(as_text=True))

    def test_case_decouper_aussi_quand_un_ordre_est_classe_en_entier(self):
        (octets,) = self.etat_rc53(9)
        pid = self.ordres()[0]; self.assertEqual(cs.valider(self.fin, pid, "6500", apprendre=False), "ok")
        c = self.client()
        h = c.get("/fin-annee").get_data(as_text=True)
        self.assertIn('name="decouper_classes"', h); self.assertIn("1 d'entre eux, que vous aviez classé en entier, restera entier", html_texte(h))
        t = html_texte(c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(octets), "r.csv")}, content_type="multipart/form-data").get_data(as_text=True))
        self.assertIn("1 ordre groupé découpé en 2 factures", t); self.assertIn("1 ordre groupé que vous aviez classé en entier laissé tel quel", t)
        t = html_texte(c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(octets), "r.csv"), "decouper_classes": "1"},
                              content_type="multipart/form-data").get_data(as_text=True))
        self.assertIn("1 ordre groupé découpé en 3 factures", t); self.assertEqual(len(self.parties(pid)), 3)

    def test_ordres_venus_d_un_releve_pdf_ventiler_ou_remplacer(self):
        self.etat_rc53(9)
        self.sql_maj("UPDATE fin_import SET version='pdf-ubs-texte'")
        h = html_texte(self.client().get("/fin-annee").get_data(as_text=True))
        self.assertIn("2 viennent d'un relevé PDF ou XML, qui ne donne pas ce détail", h); self.assertNotIn("redéposez ci-dessous", h)

    def test_plusieurs_fichiers_d_un_coup(self):
        sept, octo = self.etat_rc53(9, 10)
        rep = self.client().post("/fin-annee/releves/importer", data={"releve": [(io.BytesIO(sept), "sept.csv"), (io.BytesIO(octo), "oct.csv")]},
                                 content_type="multipart/form-data")
        t = html_texte(rep.get_data(as_text=True))
        self.assertIn("2 fichiers déposés", t); self.assertIn("4 ordres groupés découpés en 10 factures (fichiers déjà importés : rien d'autre n'a changé)", t)
        self.assertIn("sept.csv", t); self.assertIn("oct.csv", t)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_sous_mouvement")[0][0], 10)

    def sql_maj(self, q):
        import sqlite3
        c = sqlite3.connect(self.fin)
        try: c.execute(q); c.commit()
        finally: c.close()


# ------------------------------------------------------------------------------------------------------------------------------------------------ 4. « Ventiler » à la main
class VentilerALaMain(Rc56):
    def setUp(self):
        super().setUp()
        self.importe(f.csv_ubs(9, details=False))                                                # relevé sans détail : l'ordre de 3 factures reste entier
        self.pid = [o for o in self.ordres() if self.sql("SELECT montant_centimes FROM fin_mouvement WHERE id=?", (o,))[0][0] == -137050][0]
        self.c = self.client()

    def post(self, lignes, suivre=False):
        data = {}
        for k, (mt, lib, cpt) in lignes.items():
            data.update({"montant_%d" % k: mt, "libelle_%d" % k: lib, "compte_%d" % k: cpt})
        return self.c.post("/fin-annee/mouvement/%d/ventiler" % self.pid, data=data, follow_redirects=suivre)

    def test_formulaire_trois_factures_montants_souples_puis_annulation(self):
        h = self.c.get("/fin-annee/mouvement/%d" % self.pid).get_data(as_text=True)
        self.assertIn('id="formVentiler"', h); self.assertIn("redéposez ce relevé CSV", html_texte(h))
        rep = self.post({1: ("800.00", "Fournisseur Delta Sàrl", "4400"), 2: ("420,50", "Imprimerie Epsilon SA", ""), 4: ("-150", "Zeta Conseil", ""), 3: ("", "", "")})
        self.assertEqual(rep.status_code, 302)
        p = self.parties(self.pid)
        self.assertEqual([x[1] for x in p], [-80000, -42050, -15000]); self.assertEqual({x[3] for x in p}, {"manuel"}); self.assertIsNone(self.etat(self.pid))
        self.assertEqual(self.etat(p[0][0])[:2], ("4400", "humain"))                                # compte choisi : classée par vous
        self.assertTrue(all(self.etat(x[0]) is not None for x in p[1:]))                           # sans compte : passées au classement
        fiche = html_texte(self.c.get("/fin-annee/mouvement/%d" % self.pid).get_data(as_text=True))
        self.assertIn("Parties (3)", fiche); self.assertIn("4400 — Prestations de tiers", fiche)
        self.assertNotIn('id="formVentiler"', self.c.get("/fin-annee/mouvement/%d" % p[0][0]).get_data(as_text=True))   # une partie ne se re-ventile pas
        lot = self.sql("SELECT id FROM fin_lot WHERE genre='ventilation'")[0][0]
        self.assertEqual(self.c.post("/fin-annee/lot/%d/annuler" % lot).status_code, 302)
        self.assertEqual(self.parties(self.pid), []); self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_mouvement WHERE libelle LIKE 'Zeta%'")[0][0], 0)

    def test_apostrophe_et_une_seule_ligne(self):
        self.assertEqual(self.post({1: ("1'370.50", "Fournisseur Delta Sàrl", "")}).status_code, 302)
        self.assertEqual([x[1] for x in self.parties(self.pid)], [-137050])

    def test_somme_fausse_garde_les_lignes_et_dit_ce_qui_manque(self):
        rep = self.post({1: ("800", "Fournisseur Delta Sàrl", "4400"), 2: ("420.50", "Imprimerie Epsilon SA", ""), 3: ("100", "Zeta Conseil", "")})
        self.assertEqual(rep.status_code, 200)
        h = rep.get_data(as_text=True); t = html_texte(h)
        self.assertIn("les lignes font 1’320.50 CHF, le mouvement fait 1’370.50 CHF : il manque 50.00 CHF", t)
        self.assertIn('name="montant_2" inputmode="decimal" autocomplete="off" size="10" value="420.50"', h)
        self.assertIn('value="Zeta Conseil"', h); self.assertRegex(h, r'<select id="vc1" name="compte_1">.*?<option value="4400" selected>', )
        self.assertEqual(self.parties(self.pid), [])

    def test_ligne_fautive_signalee_et_rien_n_est_perdu(self):
        rep = self.post({1: ("800", "Fournisseur Delta Sàrl", ""), 2: ("quatre cents", "Imprimerie Epsilon SA", ""), 3: ("150", "", "")})
        self.assertEqual(rep.status_code, 200)
        h = rep.get_data(as_text=True); t = html_texte(h)
        self.assertIn("ligne 2 : montant illisible", t); self.assertIn("ligne 3 : le fournisseur ou le motif manque", t)
        self.assertIn('value="quatre cents" aria-invalid="true"', h); self.assertIn('id="ventilerErreur3"', h)
        self.assertEqual(self.parties(self.pid), [])

    def test_formulaire_vide_et_mouvement_relie_a_une_facture(self):
        rep = self.c.post("/fin-annee/mouvement/%d/ventiler" % self.pid, data={})
        self.assertEqual((rep.status_code, rep.headers["Location"]), (302, "/fin-annee/mouvement/%d" % self.pid))
        import sqlite3
        c = sqlite3.connect(self.fin)
        c.execute("INSERT INTO fin_rapprochement(mouvement_id,facture_id,facture_numero,montant_centimes,methode,par,statut,cree_le) VALUES(?,1,'2026-001',1000,'manuel','humain','actif','2026-12-01T10:00:00Z')", (self.pid,))
        c.commit(); c.close()
        self.assertIn("il ne se ventile pas", html_texte(self.c.get("/fin-annee/mouvement/%d" % self.pid).get_data(as_text=True)))
        rep = self.post({1: ("1370.50", "Fournisseur Delta Sàrl", "")}, suivre=True)
        self.assertIn("relié à une facture", html_texte(rep.get_data(as_text=True))); self.assertEqual(self.parties(self.pid), [])


class MontantSaisi(unittest.TestCase):
    def test_formes_acceptees_et_refusees(self):
        ok = {"1'234.50": 123450, "1’234,50": 123450, "1 234.50": 123450, "1,234.50": 123450, "1.234,50": 123450, "420": 42000, "CHF 420.–": 42000,
              "-800.00": 80000, "800.00-": 80000, "−15.00": 1500, "420,5": 42050, "Fr. 99.95": 9995, "1 234.50": 123450}
        for t, n in ok.items():
            self.assertEqual(appr.montant_saisi(t), n, t)
        for t in ("", "0", "abc", "1,2345", "12.3.4", "1.234", "quatre cents"):
            self.assertIsNone(appr.montant_saisi(t), t)

class LibelleReel(unittest.TestCase):
    """Pilote 02/12 : les vrais exports CSV UBS du propriétaire écrivent « Ordre global e-banking » (forme mesurée sur la base de production, valeurs masquées) ;
    sans ce motif, l'encadré « redéposez vos relevés » et le repère « ordre groupé » d'« À classer » ne voyaient aucun ordre."""
    def test_ordre_global_e_banking_est_un_ordre_groupe(self):
        self.assertTrue(releves.est_ordre_groupe("Ordre global e-banking Total: 3 e-banking virements (*x); No de transaction: 9999999XX9999999"))
        self.assertTrue(releves.est_ordre_groupe("ORDRE GLOBAL E-BANKING"))
        self.assertTrue(releves.est_ordre_groupe("Ordre groupé e-banking"))
        self.assertFalse(releves.est_ordre_groupe("Ordre Paynet Xxxxx"))
        self.assertFalse(releves.est_ordre_groupe("Ordre permanent Xxxxx"))


if __name__ == "__main__":
    unittest.main()
