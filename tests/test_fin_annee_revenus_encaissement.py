"""BILL-REVENUS-ENCAISSEMENT (retour du propriétaire, 02/12/2026 : « un revenu compte à la date d'encaissement seulement ; pour faire une projection du bilan, tu dois me
permettre d'arbitrer si les factures ont été payées ou pas, si elles doivent être comptabilisées ou pas »).
1) Calcul pur : parts de revenu par cumul (au centime, même en plusieurs versements, avec TVA et rabais), règle « comptée », état suivant.
2) Jeu INVENTÉ (tests/fixtures_fin_annee_categories.py) : facture payée en 2 fois sur 2 mois, facture jamais payée, facture d'une autre année encaissée cette année,
   catégories à la date d'encaissement ; paiement de client sans facture et remboursement à un client.
3) « Factures à arbitrer » : défauts, facture marquée payée sans relevé, facture exclue, facture en partie payée, « Remettre comme avant », rien ne s'efface,
   la facture et le grand livre ne changent jamais, pas de double comptage quand le relevé arrive, effet sur l'impôt.
4) Base : v12 additive, retour_v11 exact ; retours plus anciens.  5) Écran : boutons, garde d'accès, journal (compteurs seulement).
Données ENTIÈREMENT INVENTÉES, bases jetables, aucun réseau.
Run:  python -m unittest tests.test_fin_annee_revenus_encaissement"""
import ast, hashlib, html, os, re, shutil, socket, sqlite3, tempfile, unittest
from datetime import date
from unittest import mock

os.environ.setdefault("APP_PASSWORD", "mot-de-passe-de-test-123"); os.environ.setdefault("SECRET_KEY", "k" * 40); os.environ.setdefault("COOKIE_SECURE", "0")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), "bfa-encaissement-boot.db"))
import app.app as m
from app import billing_rules as rules
from app.fin_annee import schema
from app.fin_annee.categories import calcul as C, service as S
from app.fin_annee.comptabilite import service as cs
from app.fin_annee.encaissements import calcul as K, service as E
from app.fin_annee.grandlivre import service as gl
from app.fin_annee.impot import service as imp
from app.fin_annee.importation import service as releves
from app.fin_annee.paiements import service as pay
from tests import fixtures_fin_annee as fx, fixtures_fin_annee_categories as fc

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AUJ = fc.AUJ


def ht(numero):
    """HT (= TTC : pas de TVA dans le jeu) d'une facture inventée, en centimes."""
    return next(j for _, n, _, j in fc.toutes_factures() if n == numero) * fc.TARIF * 100


def chf(centimes):
    return rules.fr_chf("%s%d.%02d" % ("-" if centimes < 0 else "", abs(centimes) // 100, abs(centimes) % 100))


# ============================================================================================================================================ 1. calcul pur
class CalculPur(unittest.TestCase):
    def test_arrondi(self):
        self.assertEqual([K.arrondi(n, 2) for n in (1, 3, -1, -3, 4)], [1, 2, -1, -2, 2])
        self.assertEqual(K.arrondi(10, 3), 3); self.assertEqual(K.arrondi(20, 3), 7)
        with self.assertRaises(ValueError): K.arrondi(1, 0)

    def test_versements_par_cumul_exacts_au_centime(self):
        """Facture 1 000,00 HT avec un rabais de 100,00 (honoraires bruts 1 100,00) et 8,1 % de TVA (81,00) : TTC 1 081,00 payé en trois fois inégales."""
        f = dict(ht=100000, remise=10000, ttc=108100)
        vs = K.versements(f, [33333, 33333, 41434])
        self.assertEqual(sum(h for h, _ in vs), 110000); self.assertEqual(sum(r for _, r in vs), 10000)          # rien de perdu ni de gagné, TVA exclue
        self.assertEqual(sum(h - r for h, r in vs), 100000)
        self.assertEqual(K.versements(dict(ht=5000, remise=0, ttc=5000), [2500, 2500]), [(2500, 0), (2500, 0)])
        self.assertEqual(K.versements(dict(ht=0, remise=0, ttc=0), [700]), [(700, 0)])                           # TTC illisible : tout en honoraires
        self.assertEqual(K.revenu_entre(f, 33333, 108100), 100000 - (vs[0][0] - vs[0][1]))

    def test_comptee_et_etat_suivant(self):
        self.assertEqual([K.comptee(p, c) for p, c in ((0, None), (1, None), (1, 0), (0, 1), (1, 1), (0, 0))], [False, True, False, True, True, False])
        self.assertEqual(K.etat_suivant(K.DEFAUT, "payee", 1), (1, None)); self.assertEqual(K.etat_suivant((1, None), "compter", 0), (1, 0))
        for champ, v in (("x", 1), ("payee", 2), ("compter", -1)):
            with self.assertRaises(ValueError): K.etat_suivant(K.DEFAUT, champ, v)
        self.assertIn("pas encore payée ne compte pas", K.raison(0, None)); self.assertIn("marquée payée", K.raison(1, None)); self.assertIn("votre choix", K.raison(1, 0))

    def test_bibliotheque_standard_seulement(self):
        with open(os.path.join(ROOT, "app", "fin_annee", "encaissements", "calcul.py"), encoding="utf-8") as fh: arbre = ast.parse(fh.read())
        self.assertEqual([n for n in ast.walk(arbre) if isinstance(n, (ast.Import, ast.ImportFrom))], [])


# ============================================================================================================================================ base commune
_MODELE = []


def _modele():
    """Le jeu inventé est construit UNE fois pour tout le module (34 s d'écritures disque) ; chaque test en reçoit une copie."""
    if not _MODELE:
        d = tempfile.mkdtemp(); db = os.path.join(d, "timebilling.db"); fin = os.path.join(d, "fin-annee.db")
        m.DB = db; m.init(); schema.migrate(fin); fc.construire(db, fin); _MODELE.append(d)
    return _MODELE[0]


def tearDownModule():
    for d in _MODELE: shutil.rmtree(d, ignore_errors=True)


class _Jeu(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._env = {k: os.environ.pop(k, None) for k in ("FIN_ANNEE_ENABLED", "FIN_ANNEE_DB_PATH", "QR_BILL_ENABLED", "INVOICE_CHECK_WORDS")}
        os.environ["INVOICE_CHECK_WORDS"] = ""; os.environ["FIN_ANNEE_ENABLED"] = "1"
        cls._sock = socket.socket.connect
        def refuse(*a, **k): raise AssertionError("accès réseau interdit")
        socket.socket.connect = refuse
        cls.modele = _modele(); m.APP.config["TESTING"] = True

    @classmethod
    def tearDownClass(cls):
        socket.socket.connect = cls._sock
        for k, v in cls._env.items():
            os.environ.pop(k, None)
            if v is not None: os.environ[k] = v

    def setUp(self):
        """Chaque test travaille sur sa propre copie des deux bases (les choix, imports et migrations ne débordent pas d'un test à l'autre)."""
        self.tmp = tempfile.mkdtemp(); self.db = os.path.join(self.tmp, "timebilling.db"); self.fin = os.path.join(self.tmp, "fin-annee.db")
        for n in ("timebilling.db", "fin-annee.db"): shutil.copy(os.path.join(self.modele, n), os.path.join(self.tmp, n))
        m.DB = self.db

    def tearDown(self): shutil.rmtree(self.tmp, ignore_errors=True)

    def sql(self, q, a=()):
        c = sqlite3.connect(self.fin)
        try: return c.execute(q, a).fetchall()
        finally: c.close()

    def fid(self, numero):
        c = sqlite3.connect(self.db)
        try: return c.execute("SELECT id FROM invoices WHERE number=?", (numero,)).fetchone()[0]
        finally: c.close()

    def ecran(self, annee=2026): return E.ecran(self.fin, self.db, annee, AUJ)
    def item(self, e, numero): return next(x for x in e["liste"] if x["numero"] == numero)
    def choisir(self, numero, champ, valeur): return E.choisir(self.fin, self.db, self.fid(numero), champ, valeur)
    def cats(self, genre, cle, voir=None): return S.ecran(self.fin, self.db, genre, cle, AUJ, voir=voir)
    def rev(self, genre, cle): return {x["cle"]: x["montant"] for x in self.cats(genre, cle)["analyse"]["blocs"]["revenu"]["categories"]}

    def importer_novembre(self, *lignes):
        """Relevé inventé de novembre 2026 (après le dernier relevé du jeu) -> {ref_banque: id du mouvement}."""
        r = self.sql("SELECT solde_cloture FROM fin_import ORDER BY periode_fin DESC, id DESC LIMIT 1")[0][0]
        res = releves.importer(self.fin, fx.camt(fx.stmt(list(lignes), r, "2026-11-01", "2026-11-15", identifiant="NOV26")))
        self.assertEqual(res.statut, "importe", res.rejets)
        return dict(self.sql("SELECT ref_banque, id FROM fin_mouvement WHERE date>='2026-11-01'"))


# ============================================================================================================================================ 2. revenus à l'encaissement
class RevenusEncaissement(_Jeu):
    def test_facture_payee_en_deux_fois_sur_deux_mois(self):
        self.assertNotIn("3400", self.rev("mois", "2026-03"))                                         # facturée en mars : rien en mars
        for mois, attendu in (("2026-04", ht("F-2026-04") + ht("F-2026-03") // 2), ("2026-05", ht("F-2026-05") + ht("F-2026-03") // 2)):
            self.assertEqual(self.rev("mois", mois)["3400"], attendu, mois)
        d = self.cats("mois", "2026-05", voir="revenu:3400")["detail"]
        x = next(l for l in d["lignes"] if "F-2026-03" in l.libelle)
        self.assertEqual((x.date, x.montant), ("2026-05-20", ht("F-2026-03") // 2)); self.assertIn("versement 2 sur 2", x.libelle)
        self.assertIn("Relevé UBS du 20.05.2026", x.piece); self.assertIn("facture F-2026-03 du 26.03.2026", x.piece)

    def test_facture_jamais_payee_absente_des_revenus(self):
        ls, _, _ = S.lignes(self.fin, self.db, [2024, 2025, 2026], AUJ)
        revenus = [l for l in ls if l.cote == C.REVENU]
        for n in fc.JAMAIS_PAYEES: self.assertFalse([l for l in revenus if n + " " in l.libelle + " "], n)
        self.assertEqual(self.rev("mois", "2026-10"), {"3400": ht("F-2026-09") // 2})                # octobre : seulement la moitié reçue de F-2026-09
        self.assertFalse([l for l in revenus if l.libelle.startswith(("Facture ", "Avoir"))])        # plus jamais une facture à sa date

    def test_facture_d_une_autre_annee_encaissee_cette_annee(self):
        self.assertEqual(self.rev("mois", "2026-01")["3400"], ht("F-2025-12") + ht("F-2026-01"))
        self.assertEqual(self.rev("mois", "2025-12"), {"6950": 1250})                                # facturée en décembre 2025 : seuls les intérêts du mois, pas d'honoraires
        a25 = sum(mt for d, n, mt in fc.paiements() if d[:4] == "2025")
        self.assertEqual(self.rev("annee", "2025")["3400"], a25); self.assertNotIn(("2025-12-28", "F-2025-12", ht("F-2025-12")), fc.paiements())

    def test_paiement_de_client_sans_facture_et_remboursement_a_un_client(self):
        ids = self.importer_novembre(fx.ecriture("2026-11-03", 30000, libelle="Acompte fictif", nom="Client Orion Imaginaire SA", ref_banque="NOV-1"),
                                     fx.ecriture("2026-11-06", -10000, libelle="Remboursement fictif trop-perçu", nom="Client Orion Imaginaire SA", ref_banque="NOV-2"))
        for rb in ("NOV-1", "NOV-2"): self.assertEqual(cs.valider(self.fin, ids[rb], compte="1100", apprendre=False), "ok")
        d = self.cats("mois", "2026-11", voir="revenu:3400")
        self.assertEqual(d["analyse"]["blocs"]["revenu"]["total_net"], 20000)
        libs = sorted((l.montant, l.libelle) for l in d["detail"]["lignes"])
        self.assertEqual(libs, [(-10000, "Remboursement à un client — Client Orion Imaginaire SA"), (30000, "Paiement de client pas encore relié à une facture — Client Orion Imaginaire SA")])

    def test_encaissement_classe_en_produit_compte_une_seule_fois(self):
        ids = self.importer_novembre(fx.ecriture("2026-11-04", 480000, libelle="Virement fictif", nom="Client Orion Imaginaire SA", ref_banque="NOV-3"))
        self.assertEqual(pay.lier(self.fin, self.db, ids["NOV-3"], self.fid("F-2026-10B"), None), "ok")
        c = sqlite3.connect(self.fin)          # classé à la main en produit (ce que le grand livre signale comme une erreur) : le revenu ne doit compter qu'une fois
        try: c.execute("INSERT OR REPLACE INTO fin_categorisation(mouvement_id,compte,source,etat,maj_le) VALUES(?, '3400', 'humain', 'validee', '2026-11-05T00:00:00Z')", (ids["NOV-3"],)); c.commit()
        finally: c.close()
        self.assertEqual(self.rev("mois", "2026-11"), {"3400": 480000})                              # par son classement, pas une seconde fois par son rapprochement


# ============================================================================================================================================ 3. factures à arbitrer
class Arbitrage(_Jeu):
    def test_par_defaut_pas_encore_payee_et_pas_comptee(self):
        e = self.ecran()
        self.assertEqual([x["numero"] for x in e["liste"]], ["F-2026-06B", "F-2026-09", "F-2026-10", "F-2026-10B"])
        self.assertTrue(all(not x["comptee"] and not x["payee"] and x["compter"] is None and not x["choisi"] for x in e["liste"]))
        x = self.item(e, "F-2026-09"); self.assertEqual((x["paye"], x["reste"], x["partielle"], x["recus"]), (ht("F-2026-09") // 2, ht("F-2026-09") // 2, True, [("2026-10-20", ht("F-2026-09") // 2)]))
        B = e["benefice"]
        r_fact = sum(ht(n) for _, n, d, _ in fc.toutes_factures() if d[:4] == "2026")
        r_enc = sum(mt for d, _, mt in fc.paiements() if d[:4] == "2026")
        self.assertEqual((B["factures"], B["encaisse"], B["carnet_apres"]), (r_fact, r_enc, 0))
        self.assertEqual(B["grand_livre"], gl.construire(self.fin, self.db, 2026, AUJ)["impot"]["avant"]["total"])
        self.assertEqual(B["avant"], B["grand_livre"] - r_fact + r_enc); self.assertEqual((B["apres"], B["effet"]), (B["avant"], 0))
        self.assertEqual((e["comptees"]["nombre"], e["pas_comptees"]["nombre"], e["pas_comptees"]["reste"]), (0, 4, sum(x["reste"] for x in e["liste"])))

    def test_facture_marquee_payee_sans_releve_est_comptee(self):
        avant = self.ecran()["benefice"]["avant"]
        self.assertEqual(self.choisir("F-2026-10B", "payee", 1), "ok")
        e = self.ecran(); x = self.item(e, "F-2026-10B")
        self.assertEqual((x["payee"], x["comptee"], x["choisi"]), (1, True, True)); self.assertIn("marquée payée", x["raison"])
        self.assertEqual((e["benefice"]["avant"], e["benefice"]["apres"], e["benefice"]["effet"]), (avant, avant + ht("F-2026-10B"), ht("F-2026-10B")))
        self.assertEqual((e["comptees"]["nombre"], e["comptees"]["reste"], e["nb_marquees"]), (1, ht("F-2026-10B"), 1))

    def test_facture_exclue_payee_mais_a_ne_pas_compter(self):
        self.assertEqual(self.choisir("F-2026-06B", "payee", 1), "ok"); self.assertEqual(self.choisir("F-2026-06B", "compter", 0), "ok")
        e = self.ecran(); x = self.item(e, "F-2026-06B")
        self.assertEqual((x["payee"], x["compter"], x["comptee"]), (1, 0, False)); self.assertIn("votre choix", x["raison"])
        self.assertEqual(e["benefice"]["effet"], 0)

    def test_facture_en_partie_payee_seul_le_reste_compte(self):
        self.assertEqual(self.choisir("F-2026-09", "compter", 1), "ok")
        e = self.ecran(); self.assertEqual(e["benefice"]["effet"], ht("F-2026-09") // 2)          # pas la facture entière : la moitié reçue est déjà dans les encaissements
        self.assertEqual(self.item(e, "F-2026-09")["payee"], 0)

    def test_facture_jamais_payee_reste_hors_projection_et_peut_etre_comptee(self):
        self.assertFalse(self.item(self.ecran(), "F-2026-10")["comptee"])
        self.choisir("F-2026-10", "compter", 1); self.assertEqual(self.ecran()["benefice"]["effet"], ht("F-2026-10"))

    def test_remettre_comme_avant_et_rien_ne_s_efface(self):
        f = self.fid("F-2026-06B")
        self.choisir("F-2026-06B", "payee", 1); self.choisir("F-2026-06B", "compter", 0)
        self.assertEqual(self.choisir("F-2026-06B", "compter", 0), "deja")
        self.assertTrue(E.remettre(self.fin, f)); self.assertFalse(E.remettre(self.fin, f))
        x = self.item(self.ecran(), "F-2026-06B"); self.assertEqual((x["payee"], x["compter"], x["choisi"], x["comptee"]), (0, None, False, False))
        self.assertEqual(self.sql("SELECT payee, compter, statut FROM fin_facture_arbitrage WHERE facture_id=? ORDER BY id", (f,)), [(1, None, "remplace"), (1, 0, "remis")])
        with self.assertRaises(sqlite3.IntegrityError): self.sql("DELETE FROM fin_facture_arbitrage")
        with self.assertRaises(sqlite3.IntegrityError): self.sql("UPDATE fin_facture_arbitrage SET payee=0 WHERE id=1")
        # revenir au réglage par défaut par les boutons = remis aussi
        self.choisir("F-2026-10B", "payee", 1); self.choisir("F-2026-10B", "payee", 0)
        self.assertEqual(self.sql("SELECT statut FROM fin_facture_arbitrage WHERE facture_id=? ORDER BY id", (self.fid("F-2026-10B"),)), [("remis",)])

    def test_refus(self):
        self.assertEqual(E.choisir(self.fin, self.db, 99999, "payee", 1), "facture_inconnue")
        for champ, v in (("payee", 2), ("autre", 1), ("compter", "x"), ("payee", None)): self.assertEqual(self.choisir("F-2026-10", champ, v), "choix_invalide", (champ, v))
        self.assertEqual(self.choisir("F-2026-10", "payee", 0), "deja")                              # déjà le réglage par défaut : rien d'écrit
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_facture_arbitrage"), [(0,)])

    def test_choix_lie_au_numero_de_la_facture(self):
        c = sqlite3.connect(self.fin)
        try: c.execute("INSERT INTO fin_facture_arbitrage(facture_id,facture_numero,payee,compter,statut,cree_le) VALUES(?,?,1,NULL,'actif','2026-12-02T10:00:00Z')", (self.fid("F-2026-10"), "AUTRE-1")); c.commit()
        finally: c.close()
        self.assertFalse(self.item(self.ecran(), "F-2026-10")["comptee"])                            # numéro différent (base restaurée…) : le choix ne s'applique pas

    def test_ni_la_facture_ni_le_grand_livre_ne_changent(self):
        def empreinte(p, sauf=()):
            c = sqlite3.connect(p)
            try: return {t: hashlib.sha256(repr(c.execute("SELECT * FROM %s ORDER BY 1" % t).fetchall()).encode()).hexdigest()
                         for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name") if t not in sauf}
            finally: c.close()
        def livre():
            g = gl.construire(self.fin, self.db, 2026, AUJ)
            return [(x.date, x.statut, x.source, x.libelle, tuple(x.lignes)) for x in g["ecritures"]], g["impot"]["avant"], g["etats"]["resultat"]["total"]
        bill, gl0 = empreinte(self.db, ("audit", "web_sessions")), livre()
        fin0 = empreinte(self.fin, ("fin_journal", "fin_facture_arbitrage", "sqlite_sequence"))          # sqlite_sequence : compteur de numéros de la nouvelle table
        self.choisir("F-2026-10B", "payee", 1); self.choisir("F-2026-06B", "compter", 0); self.choisir("F-2026-10", "compter", 1)
        self.assertEqual(empreinte(self.db, ("audit", "web_sessions")), bill); self.assertEqual(livre(), gl0)
        f1 = empreinte(self.fin, ("fin_journal", "fin_facture_arbitrage", "sqlite_sequence")); self.assertEqual([t for t in f1 if f1[t] != fin0.get(t)], [])
        self.assertNotEqual(self.ecran()["benefice"]["apres"], self.ecran()["benefice"]["avant"])

    def test_pas_de_double_comptage_quand_le_releve_arrive(self):
        self.choisir("F-2026-10B", "payee", 1)
        e0 = self.ecran()
        ids = self.importer_novembre(fx.ecriture("2026-11-09", ht("F-2026-10B"), libelle="Virement fictif", nom="Client Orion Imaginaire SA", ref_banque="NOV-4"))
        self.assertEqual(pay.lier(self.fin, self.db, ids["NOV-4"], self.fid("F-2026-10B"), None), "ok")
        e1 = self.ecran()
        self.assertNotIn("F-2026-10B", [x["numero"] for x in e1["liste"]])
        self.assertEqual(e1["benefice"]["avant"], e0["benefice"]["avant"] + ht("F-2026-10B")); self.assertEqual(e1["benefice"]["apres"], e0["benefice"]["apres"])
        self.assertEqual(self.rev("mois", "2026-11"), {"3400": ht("F-2026-10B")})

    def test_annee_precedente_paye_l_annee_suivante(self):
        e = self.ecran(2025)
        self.assertEqual(e["liste"], [])                                                               # F-2025-12 est payée (en 2026) : rien à arbitrer
        self.assertEqual(e["benefice"]["factures"] - e["benefice"]["encaisse"], ht("F-2025-12"))       # mais ses 10 800 CHF ne sont pas dans le bénéfice 2025 à l'encaissement
        self.assertEqual(E.annees(self.db, AUJ), [2024, 2025, 2026])

    def test_effet_sur_l_impot(self):
        for cle, v in (("ge_taux_benefice", "11.5"), ("ge_taux_capital", "0.5"), ("capital_impose", "100000")): self.assertEqual(imp.enregistrer(self.fin, 2026, cle, v), "ok")
        e = self.ecran(); self.assertIsNotNone(e["benefice"]["impot_avant"]); self.assertEqual(e["benefice"]["impot_avant"], e["benefice"]["impot_apres"])
        self.choisir("F-2026-10", "compter", 1)
        e = self.ecran(); self.assertGreater(e["benefice"]["impot_apres"], e["benefice"]["impot_avant"])


# ============================================================================================================================================ 4. base v12
class Migration(_Jeu):
    def contenu(self):
        c = sqlite3.connect(self.fin)
        try:
            obj = sorted(c.execute("SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall())
            return obj, {t: sorted(map(repr, c.execute("SELECT * FROM %s" % t).fetchall())) for k, t, _ in obj if k == "table" and t != "fin_journal"}
        finally: c.close()

    def test_v12_additive_et_retour_v11_exact(self):
        self.choisir("F-2026-10B", "payee", 1)
        self.assertEqual((schema.VERSION, schema.version(self.fin)), (12, 12))
        self.assertEqual(schema.retour_v11(self.fin), 11); avant = self.contenu()
        self.assertNotIn("fin_facture_arbitrage", schema.tables(self.fin)); self.assertEqual(schema.version(self.fin), 11)
        e = self.ecran(); self.assertFalse(any(x["comptee"] for x in e["liste"]))                     # l'application tourne sur une base v11 (aucun choix)
        S.ecran(self.fin, self.db, "annee", "2026", AUJ)
        self.assertEqual(schema.migrate(self.fin), 12); apres = self.contenu()
        self.assertEqual({k: v for k, v in apres[1].items() if k not in ("fin_facture_arbitrage", "fin_meta")}, {k: v for k, v in avant[1].items() if k != "fin_meta"})
        self.assertEqual(set(o for o in apres[0] if "fin_facture_arbitrage" not in o[1]), set(avant[0]))           # que des créations
        self.choisir("F-2026-10B", "payee", 1); self.choisir("F-2026-10", "compter", 1); E.remettre(self.fin, self.fid("F-2026-10"))
        self.assertEqual(schema.retour_v11(self.fin), 11); self.assertEqual(schema.retour_v11(self.fin), 11)            # idempotent
        self.assertEqual(self.contenu(), avant)                                                                          # exactement la base d'avant
        self.assertEqual(schema.migrate(self.fin), 12); self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_facture_arbitrage"), [(0,)])

    def test_retours_plus_anciens_retirent_aussi_la_v12(self):
        self.choisir("F-2026-10B", "payee", 1)
        self.assertEqual(schema.retour_v10(self.fin), 10); self.assertFalse({"fin_facture_arbitrage", "fin_alerte_vue"} & set(schema.tables(self.fin)))
        self.assertEqual(schema.migrate(self.fin), 12); self.choisir("F-2026-10B", "payee", 1)
        self.assertEqual(schema.retour_v9(self.fin), 9); self.assertNotIn("fin_facture_arbitrage", schema.tables(self.fin))
        self.assertEqual(schema.migrate(self.fin), 12); schema.rollback(self.fin); self.assertEqual(schema.tables(self.fin), [])


# ============================================================================================================================================ 5. écran
class Ecran(_Jeu):
    def setUp(self):
        super().setUp()
        self._jour = mock.patch("app.billing_rules.local_today", return_value=date(2026, 11, 18)); self._jour.start()
        self.c = m.APP.test_client()
        self.assertEqual(self.c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code, 302)

    def tearDown(self):
        self._jour.stop(); super().tearDown()

    def page(self, q="?annee=2026"):
        r = self.c.get("/fin-annee/factures-a-arbitrer" + q); self.assertEqual(r.status_code, 200)
        return html.unescape(r.get_data(as_text=True))

    def carte(self, h, numero):
        return re.search(r'<li class="arb-f [^"]*" id="f\d+" data-numero="%s">.*?</li>' % re.escape(numero), h, re.S).group(0)

    def test_page_liste_groupes_et_benefice(self):
        h = self.page()
        for t in ("Factures à arbitrer — 2026", "Bénéfice projeté pour 2026, avant impôt", "Avec les seuls paiements reçus", "Avec vos choix ci-dessous",
                  "Comptées dans la projection", "Pas comptées", "La facture et le grand livre ne changent pas.", "D'où viennent ces chiffres ?"):
            self.assertIn(t, h)
        self.assertIn('class="active" aria-current="page">Factures à arbitrer</a>', h); self.assertIn('data-ecran="arbitrage"', h)
        self.assertEqual(len(re.findall(r'<li class="arb-f ', h)), 4)
        k = self.carte(h, "F-2026-09")
        self.assertIn("payée en partie : %s reçus le 20.10.2026 · reste <b>%s</b>" % (chf(ht("F-2026-09") // 2), chf(ht("F-2026-09") // 2)), re.sub(r"[ \n\t]+", " ", k))
        self.assertIn('aria-pressed="true"><span aria-hidden="true">✓ </span>Pas encore payée', k); self.assertIn('aria-pressed="false">Payée', k)
        self.assertIn('aria-pressed="true"><span aria-hidden="true">✓ </span>À ne pas compter', k)
        self.assertNotIn("Remettre comme avant", h)
        self.assertIn("Vos choix ne changent rien pour l'instant", h)

    def test_clic_payee_puis_remettre(self):
        f = self.fid("F-2026-10B")
        r = self.c.post("/fin-annee/factures-a-arbitrer/choisir", data=dict(annee="2026", facture_id=str(f), champ="payee", valeur="1"))
        self.assertEqual(r.status_code, 302); self.assertTrue(r.headers["Location"].endswith("/fin-annee/factures-a-arbitrer?annee=2026"))          # règle BILL-RC55-HAUT : retour en haut, sans ancre
        h = self.page(); k = self.carte(h, "F-2026-10B")
        self.assertIn("C'est noté. La facture n'est pas modifiée", h)
        self.assertIn('aria-pressed="true"><span aria-hidden="true">✓ </span>Payée', k); self.assertIn('aria-pressed="true"><span aria-hidden="true">✓ </span>À compter', k)
        self.assertIn("Elle ajoute %s au bénéfice projeté." % chf(ht("F-2026-10B")), k); self.assertIn("Remettre comme avant", k)
        self.assertIn("Effet de vos choix : +%s (1 facture comptée en plus)." % chf(ht("F-2026-10B")), h)
        r = self.c.post("/fin-annee/factures-a-arbitrer/remettre", data=dict(annee="2026", facture_id=str(f))); self.assertEqual(r.status_code, 302)
        h = self.page(); self.assertIn("Remis comme avant", h); self.assertNotIn("Remettre comme avant", self.carte(h, "F-2026-10B"))

    def test_annee_sans_facture_a_arbitrer_et_navigation(self):
        h = self.page("?annee=2025")
        self.assertIn("Aucune facture de 2025 n'attend de paiement", h); self.assertIn('href="/fin-annee/factures-a-arbitrer?annee=2026"', h)
        self.assertIn('<b aria-current="true">2025</b>', h)

    def test_lien_depuis_categories(self):
        r = self.c.get("/fin-annee/categories"); h = html.unescape(r.get_data(as_text=True))
        self.assertIn('id="catVersArbitrage"', h); self.assertIn("Un revenu compte à la date où l'argent arrive", h)

    def test_journal_compteurs_seulement(self):
        self.page(); self.c.post("/fin-annee/factures-a-arbitrer/choisir", data=dict(annee="2026", facture_id=str(self.fid("F-2026-10")), champ="compter", valeur="1"))
        self.c.post("/fin-annee/factures-a-arbitrer/remettre", data=dict(annee="2026", facture_id=str(self.fid("F-2026-10"))))
        r = self.sql("SELECT action, compteur, empreinte FROM fin_journal WHERE action LIKE 'arbitrage_%' ORDER BY id")
        self.assertEqual(r, [("arbitrage_ouvert", 4, None), ("arbitrage_choisi", 1, None), ("arbitrage_remis", 1, None)])

    def test_garde_d_acces_methodes_et_drapeau(self):
        anon = m.APP.test_client()
        self.assertEqual(anon.get("/fin-annee/factures-a-arbitrer").status_code, 302)
        self.assertEqual(anon.post("/fin-annee/factures-a-arbitrer/choisir", data=dict(facture_id="1", champ="payee", valeur="1")).status_code, 302)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_facture_arbitrage"), [(0,)])
        self.assertEqual(self.c.get("/fin-annee/factures-a-arbitrer/choisir").status_code, 405); self.assertEqual(self.c.post("/fin-annee/factures-a-arbitrer").status_code, 405)
        r = self.c.post("/fin-annee/factures-a-arbitrer/choisir", data=dict(annee="2026", facture_id="abc", champ="payee", valeur="1"))
        self.assertEqual(r.status_code, 302); self.assertIn("Cette facture n'existe plus", html.unescape(self.c.get("/fin-annee/factures-a-arbitrer").get_data(as_text=True)))
        os.environ.pop("FIN_ANNEE_ENABLED", None)
        try: self.assertEqual((self.c.get("/fin-annee/factures-a-arbitrer").status_code, anon.get("/fin-annee/factures-a-arbitrer").status_code), (404, 404))
        finally: os.environ["FIN_ANNEE_ENABLED"] = "1"

    def test_base_indisponible_message_clair(self):
        with mock.patch("app.fin_annee.encaissements.service.ecran", side_effect=sqlite3.OperationalError("x")):
            h = self.page()
        self.assertIn("Écran indisponible.", h); self.assertNotIn("Comptées dans la projection", h)


if __name__ == "__main__":
    unittest.main()
