"""BILL-RAPPROCHER-HISTORIQUE (retour du propriétaire, 02/12/2026) — Fin d'année :
1) « Paiements et factures » propose (jamais d'office) les FACTURES HISTORIQUES validées de même montant, datées au plus tard le jour du paiement, la plus proche d'abord ;
   confirmer / annuler ; aucun produit compté deux fois ; jamais une créance.
2) Ordre de priorité de suivi.partager : un paiement qui peut régler une facture historique ne fait plus supposer « déjà payée » une facture numérotée de même montant
   (cas inventé : deux factures de même montant et même date, l'une historique, l'autre numérotée).
3) Alerte « semble déjà payée » explicite (facture, mandat, date, montant ; paiement : date, montant, payeur ; pourquoi) + « Rapprocher » et « Ce n'est pas elle » (annulable).
4) Premier relevé : « C'est normal : pas de mouvements avant cette date » (mémorisé par exercice et par date, annulable) ; contrôle du solde d'ouverture inchangé.
5) Seuil de TVA : « c'est volontaire, ne pas dépasser » -> ligne d'information avec la marge ; ré-alerte en tête sous 5 % de marge ou au seuil ; seuil lu dans le fichier de données.
Données ENTIÈREMENT INVENTÉES (sociétés, mandats, montants, dates), bases jetables, aucun réseau.
Run:  python -m unittest tests.test_fin_annee_rapprocher_historique"""
import hashlib, html, io, os, re, shutil, socket, sqlite3, tempfile, unittest
from datetime import date
from decimal import Decimal
from unittest import mock

os.environ.setdefault("APP_PASSWORD", "mot-de-passe-de-test-123"); os.environ.setdefault("SECRET_KEY", "k" * 40); os.environ.setdefault("COOKIE_SECURE", "0")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), "bfa-hist-boot.db"))
import app.app as m
from app.fin_annee import schema, ensemble
from app.fin_annee.comptabilite import service as cs
from app.fin_annee.grandlivre import moteur as mo, service as gl
from app.fin_annee.impot import donnees as dfisc
from app.fin_annee.importation import service as releves
from app.fin_annee.paiements import facturation, regles, service as pay, suivi
from app.fin_annee.tresorerie import service as ts
from tests import fixtures_fin_annee as fx

AUJ = "2026-11-18"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# --- jeu inventé ----------------------------------------------------------------------------------------------------------------------------------------------------
MANDATS = ((1, "Mandat Alpha Printemps", "Client Alpha Fictif SA"), (2, "Mandat Alpha Automne", "Client Alpha Fictif SA"), (3, "Mandat Beta", "Beta Imaginaire Sàrl"))
# factures numérotées émises : (id, numéro, mandat, date, quantité, tarif) — TTC = HT (pas de TVA)
FACTURES = ((1, "2026-01", 2, "2026-03-16", 3, 1070),       # 3 210.00 : MÊME montant et MÊME date que la facture historique H1 (le cas à corriger)
            (2, "2026-02", 3, "2026-05-04", 2, 900))        # 1 800.00 : un paiement de 1 800 arrive le 20.05 (sans numéro) -> « semble déjà payée »
# factures historiques : (id, mandat, date, montant HT, statut)
HISTORIQUES = ((1, 1, "2026-03-16", "3210.00", "validated"),     # H1 : réglée par P1 (02.06)
               (2, 3, "2026-02-10", "2500.00", "validated"),     # H2 } deux candidates pour P2 (25.04) : H3 (15 jours avant) d'abord, puis H2 (74 jours avant)
               (3, 3, "2026-04-10", "2500.00", "validated"),     # H3 }
               (4, 1, "2026-07-01", "980.00", "validated"),      # H4 : datée APRÈS le paiement P3 (15.06) : jamais proposée
               (5, 1, "2025-12-15", "1234.50", "validated"),     # H5 : facture de l'an dernier réglée par P4 (20.01)
               (6, 1, "2026-08-01", "777.00", "proposed"))       # H6 : pas validée : jamais proposée (P5)


def ecritures():
    E = fx.ecriture
    return [E("2026-01-20", 123450, libelle="Virement", nom="Client Alpha Fictif SA", ref_banque="H-P4"),
            E("2026-02-01", -15000, libelle="Frais de tenue de compte fictifs", ref_banque="H-FR"),
            E("2026-04-25", 250000, libelle="Virement", nom="Beta Imaginaire Sàrl", ref_banque="H-P2"),
            E("2026-05-20", 180000, libelle="Paiement", nom="Beta Imaginaire Sàrl", ref_banque="H-PN"),
            E("2026-06-02", 321000, libelle="Virement", nom="Client Alpha Fictif SA", ref_banque="H-P1"),
            E("2026-06-15", 98000, libelle="Virement", nom="Client Alpha Fictif SA", ref_banque="H-P3"),
            E("2026-08-01", 77700, libelle="Virement", nom="Client Alpha Fictif SA", ref_banque="H-P5"),
            E("2026-09-01", 400000, libelle="Remboursement divers", nom="Inconnu Imaginaire SA", ref_banque="H-P6")]


def camt():
    return fx.camt(fx.stmt(ecritures(), 1000000, "2026-01-09", "2026-11-30"))


def base_facturation(chemin):
    c = sqlite3.connect(chemin)
    try:
        for pid, nom, client in MANDATS: c.execute("INSERT INTO projects(id,name,client,client_legal_name,rate,vat) VALUES(?,?,?,?,1000,0)", (pid, nom, client, client))
        for iid, numero, pid, jour, qte, tarif in FACTURES:
            c.execute("INSERT INTO invoices(id,number,project_id,period_from,period_to,qty,unit,unit_rate,vat,status,issued_at,invoice_date) VALUES(?,?,?,?,?,?,'day',?,0,'issued',?,?)",
                      (iid, numero, pid, jour, jour, qte, tarif, jour + "T08:00:00Z", jour))
        for hid, pid, jour, montant, statut in HISTORIQUES:
            c.execute("""INSERT INTO historical_invoices(id,project_id,source_file,source_sheet,source_cell,invoice_date,qty_days,amount_ht,basis,status,created_at,validated_at,validated_by)
                         VALUES(?,?,'SUIVI-INVENTE.xlsx','Feuille','A%d',?,NULL,?,'amount',?,?,?,?)""" % hid,
                      (hid, pid, jour, float(montant), statut, jour, jour if statut == "validated" else None, "admin" if statut == "validated" else None))
        c.commit()
    finally:
        c.close()


class Base(unittest.TestCase):
    def setUp(self):
        self._env = {k: os.environ.pop(k, None) for k in ("FIN_ANNEE_ENABLED", "FIN_ANNEE_DB_PATH", "QR_BILL_ENABLED", "INVOICE_CHECK_WORDS")}
        os.environ["INVOICE_CHECK_WORDS"] = ""; os.environ["FIN_ANNEE_ENABLED"] = "1"
        self.tmp = tempfile.mkdtemp(); self.db = os.path.join(self.tmp, "timebilling.db"); self.fin = os.path.join(self.tmp, "fin-annee.db")
        m.DB = self.db; m.init(); m.APP.config["TESTING"] = True
        base_facturation(self.db)
        schema.migrate(self.fin); self.assertTrue(releves.configurer_iban(self.fin, fx.IBAN_ESPACES))
        self.assertEqual(releves.importer(self.fin, camt()).statut, "importe"); cs.initialiser(self.fin)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        for k, v in self._env.items():
            os.environ.pop(k, None)
            if v is not None: os.environ[k] = v

    def sql(self, q, a=()):
        c = sqlite3.connect(self.fin)
        try: return c.execute(q, a).fetchall()
        finally: c.close()

    def mvt(self, ref):
        return self.sql("SELECT id FROM fin_mouvement WHERE ref_banque=?", (ref,))[0][0]

    def tab(self): return pay.tableau(self.fin, self.db, AUJ)
    def gl(self): return gl.construire(self.fin, self.db, 2026, AUJ)
    def ctl(self, g, cle): return [x for x in g["controles"] if x["cle"] == cle]
    def sha(self, p):
        with open(p, "rb") as f: return hashlib.sha256(f.read()).hexdigest()


# --------------------------------------------------------------------------------------------------------------------------------------------- règles pures
class Regles(unittest.TestCase):
    H = [dict(id=1, date="2026-02-10", montant=250000), dict(id=2, date="2026-04-10", montant=250000), dict(id=3, date="2026-05-01", montant=250000), dict(id=4, date="2026-01-05", montant=99)]

    def test_candidats_meme_montant_anterieurs_le_plus_proche_d_abord(self):
        p = dict(id=7, date="2026-04-25", montant=250000)
        self.assertEqual([h["id"] for h in regles.candidats_historiques(p, self.H)], [2, 1])                       # 15 jours, puis 74 jours ; H3 (01.05) est APRÈS le paiement
        self.assertEqual([h["id"] for h in regles.candidats_historiques(dict(p, date="2026-04-10"), self.H)], [2, 1])   # même jour accepté
        self.assertEqual([h["id"] for h in regles.candidats_historiques(p, self.H, refus={(7, 2)})], [1])          # paire annulée : plus proposée
        self.assertEqual(regles.candidats_historiques(dict(p, montant=250001), self.H), [])                       # au centime près

    def test_affectation_un_paiement_une_historique(self):
        ps = [dict(id=10, date="2026-05-02", montant=250000), dict(id=11, date="2026-04-20", montant=250000), dict(id=12, date="2026-03-01", montant=250000)]
        a = regles.affecter_historiques(ps, self.H)
        self.assertEqual({k: v["id"] for k, v in a.items()}, {12: 1, 11: 2, 10: 3})                                 # du plus ancien paiement au plus récent : tous reliés

    def test_ordre_de_priorite_deux_factures_meme_montant_meme_date(self):
        """Le cas du propriétaire (inventé) : une facture historique et une facture numérotée de même montant, même date ; un seul paiement après elles."""
        f = [dict(id=1, numero="2026-01", date="2026-03-16")]
        credit = [dict(id=5, date="2026-06-02", montant=321000, nom="Client Alpha Fictif SA")]
        avant = suivi.partager(f, {1: 321000}, credit, "2026-01-09", 30)                                            # sans les historiques : l'ancienne supposition
        self.assertEqual([x[0]["id"] for x in avant["deja_recu"]], [1]); self.assertEqual(avant["a_encaisser"], [])
        h = [dict(id=9, date="2026-03-16", montant=321000, mandat="Mandat Alpha Printemps")]
        apres = suivi.partager(f, {1: 321000}, credit, "2026-01-09", 30, historiques=h)
        self.assertEqual(apres["deja_recu"], []); self.assertEqual([(x[0]["id"], x[1]) for x in apres["a_encaisser"]], [(1, 321000)])     # la numérotée est à encaisser
        self.assertEqual([(c["id"], hh["id"]) for c, hh in apres["historiques_probables"]], [(5, 9)]); self.assertEqual(apres["credits_restants"], [])
        # un second paiement du même montant reste libre : la numérotée redevient « déjà reçue » (aucune historique ne peut l'absorber)
        deux = suivi.partager(f, {1: 321000}, credit + [dict(id=6, date="2026-07-01", montant=321000)], "2026-01-09", 30, historiques=h)
        self.assertEqual([x[2] for x in deux["deja_recu"]], [6])
        # paire refusée (rapprochement historique annulé) : retour à l'ancienne supposition
        self.assertEqual([x[2] for x in suivi.partager(f, {1: 321000}, credit, "2026-01-09", 30, historiques=h, refus_historiques={(5, 9)})["deja_recu"]], [5])
        # « ce n'est pas elle » : la facture numérotée est comptée à encaisser, le paiement reste libre
        x = suivi.partager(f, {1: 321000}, credit, "2026-01-09", 30, exclusions={(1, 5)})
        self.assertEqual((x["deja_recu"], len(x["a_encaisser"]), [c["id"] for c in x["credits_restants"]]), ([], 1, [5]))

    def test_seuil_tva_volontaire_marges(self):
        s = int(dfisc.decimal(dfisc.lire(), "tva.seuil_chiffre_affaires") * 100)          # le seuil vient du fichier de données fiscales, jamais d'ici
        self.assertEqual(gl.alerte_seuil_tva(s * 79 // 100), [])
        a = gl.alerte_seuil_tva(s * 85 // 100)[0]; self.assertEqual((a["niveau"], a["geste"]["type"], a.get("en_tete")), ("alerte", "tva_volontaire", None))
        i = gl.alerte_seuil_tva(s * 85 // 100, volontaire=True)[0]
        self.assertEqual((i["niveau"], i["geste"]["type"]), ("info", "tva_annuler")); self.assertIn("marge %s CHF" % gl._chf(s - s * 85 // 100), i["texte"])
        self.assertIn("sur seuil %s CHF" % gl._chf(s), i["texte"])
        self.assertEqual(gl.alerte_seuil_tva(s * 50 // 100, volontaire=True)[0]["niveau"], "info")                     # ligne d'information même loin du seuil
        self.assertEqual(gl.alerte_seuil_tva(s * 95 // 100, volontaire=True)[0]["niveau"], "info")                     # marge = 5 % pile : pas encore sous 5 %
        r = gl.alerte_seuil_tva(s * 95 // 100 + 1, volontaire=True)[0]; self.assertEqual((r["niveau"], r["en_tete"]), ("alerte", True))      # sous 5 % : ré-alerte en tête
        self.assertIn("il ne reste que %s CHF" % gl._chf(s - s * 95 // 100 - 1), r["texte"])
        for v in (False, True):
            x = gl.alerte_seuil_tva(s, volontaire=v)[0]; self.assertEqual((x["niveau"], x["en_tete"]), ("alerte", True)); self.assertIn("atteint ou dépasse", x["texte"])

    def test_le_seuil_n_est_ecrit_nulle_part_dans_le_code(self):
        s = dfisc.decimal(dfisc.lire(), "tva.seuil_chiffre_affaires")
        n = format(s.normalize(), "f").split(".")[0]
        variantes = {n, "{:,}".format(int(n)).replace(",", "'"), "{:,}".format(int(n)).replace(",", "’"), "{:,}".format(int(n)).replace(",", " "), str(int(n) * 100)}
        for chemin in ("app/fin_annee/grandlivre/service.py", "app/fin_annee/web.py", "app/templates/fin_annee_grand_livre.html"):
            with open(os.path.join(ROOT, chemin), encoding="utf-8") as f: src = f.read()
            for v in variantes: self.assertNotRegex(src, r"(?<![0-9])%s(?![0-9])" % re.escape(v), (chemin, v))


# --------------------------------------------------------------------------------------------------------------------------------------------- lecture de la facturation
class Lecture(Base):
    def test_historiques_validees_datees_chiffrees_avec_mandat(self):
        h = facturation.historiques(self.db)
        self.assertEqual([(x["id"], x["date"], x["montant"], x["mandat"]) for x in h],
                         [(5, "2025-12-15", 123450, "Mandat Alpha Printemps"), (2, "2026-02-10", 250000, "Mandat Beta"), (1, "2026-03-16", 321000, "Mandat Alpha Printemps"),
                          (3, "2026-04-10", 250000, "Mandat Beta"), (4, "2026-07-01", 98000, "Mandat Alpha Printemps")])       # H6 (proposée, pas validée) absente
        self.assertEqual({f["numero"]: f["projet"] for f in facturation.factures(self.db)}, {"2026-01": "Mandat Alpha Automne", "2026-02": "Mandat Beta"})


# --------------------------------------------------------------------------------------------------------------------------------------------- écran « Paiements et factures »
class Paiements(Base):
    def test_propositions_historiques_toutes_la_plus_proche_d_abord(self):
        t = self.tab(); par = {x["id"]: x for x in t["non_rapproches"]}
        P1, P2, P3, P4, P5, P6 = (self.mvt(r) for r in ("H-P1", "H-P2", "H-P3", "H-P4", "H-P5", "H-P6"))
        self.assertEqual([h["id"] for h in par[P2]["historiques"]], [3, 2])
        self.assertEqual([(h["id"], h["mandat"], h["date"]) for h in par[P1]["historiques"]], [(1, "Mandat Alpha Printemps", "2026-03-16")])
        self.assertEqual([h["id"] for h in par[P4]["historiques"]], [5])
        for p in (P3, P5, P6): self.assertEqual(par[p]["historiques"], [], p)                       # H4 datée après P3 ; H6 non validée ; P6 sans montant égal
        self.assertEqual(t["resume"]["historiques_n"], 3); self.assertEqual(t["historiques"], dict(validees=5, reliees=0))
        # P1 a aussi une proposition « même montant, même nom » pour la facture numérotée 2026-01 : elle passe APRÈS la facture historique
        self.assertEqual(par[P1]["verif"]["motif"], "probable"); self.assertTrue(par[P1]["historique_d_abord"])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_rapprochement_historique"), [(0,)])        # rien d'office

    def test_confirmer_puis_annuler_et_codes_de_refus(self):
        P1, P2, P3, P5 = (self.mvt(r) for r in ("H-P1", "H-P2", "H-P3", "H-P5"))
        self.assertEqual(pay.confirmer_historique(self.fin, self.db, P3, 4), "date_posterieure")
        self.assertEqual(pay.confirmer_historique(self.fin, self.db, P5, 6), "historique_inconnue")
        self.assertEqual(pay.confirmer_historique(self.fin, self.db, P2, 1), "montant_different")
        self.assertEqual(pay.confirmer_historique(self.fin, self.db, 999999, 1), "mouvement_inconnu")
        self.assertEqual(pay.confirmer_historique(self.fin, self.db, P1, 1), "ok")
        self.assertEqual(pay.confirmer_historique(self.fin, self.db, P1, 1), "deja_lie")
        self.assertEqual(self.sql("SELECT mouvement_id, historique_id, facture_date, montant_centimes, statut FROM fin_rapprochement_historique"), [(P1, 1, "2026-03-16", 321000, "actif")])
        self.assertEqual(pay.lier(self.fin, self.db, P1, 1, None), "deja_historique")                 # un paiement ne règle jamais deux fois
        t = self.tab()
        self.assertNotIn(P1, [x["id"] for x in t["non_rapproches"]]); self.assertEqual(t["historiques"], dict(validees=5, reliees=1))
        lien = next(l for l in t["liens"] if l["genre"] == "historique")
        self.assertEqual((lien["mouvement_id"], lien["mandat"], lien["facture_date"], lien["montant_centimes"], lien["introuvable"]), (P1, "Mandat Alpha Printemps", "2026-03-16", 321000, False))
        self.assertNotIn("2026-01", [f["numero"] for f in t["factures"] if f["statut"] == "payee"])     # la numérotée n'est pas « payée » par ce paiement
        self.assertNotIn(1, [h["id"] for x in t["non_rapproches"] for h in x["historiques"]])          # H1 n'est plus proposée à personne
        self.assertTrue(pay.annuler_historique(self.fin, lien["id"])); self.assertFalse(pay.annuler_historique(self.fin, lien["id"]))
        self.assertEqual(self.sql("SELECT statut FROM fin_rapprochement_historique"), [("annule",)])
        t = self.tab(); p1 = next(x for x in t["non_rapproches"] if x["id"] == P1)
        self.assertEqual(p1["historiques"], [])                                                         # paire annulée : plus proposée
        self.assertEqual(pay.confirmer_historique(self.fin, self.db, P1, 1), "ok")                       # mais reconfirmable à la main
        with self.assertRaises(sqlite3.Error):                                                          # une ligne ne se modifie pas
            c = sqlite3.connect(self.fin)
            try: c.execute("UPDATE fin_rapprochement_historique SET montant_centimes=1 WHERE statut='actif'"); c.commit()
            finally: c.close()

    def test_classement_en_debiteurs_et_retrait_a_l_annulation(self):
        P1 = self.mvt("H-P1"); self.assertEqual(pay.confirmer_historique(self.fin, self.db, P1, 1), "ok")
        cs.classer(self.fin)
        self.assertEqual(self.sql("SELECT compte, source FROM fin_categorisation WHERE mouvement_id=?", (P1,)), [("1100", "rapprochement")])
        lid = self.sql("SELECT id FROM fin_rapprochement_historique")[0][0]; self.assertTrue(pay.annuler_historique(self.fin, lid))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_categorisation WHERE mouvement_id=? AND source='rapprochement'", (P1,)), [(0,)])

    def test_la_base_de_facturation_ne_change_pas_d_un_octet(self):
        avant = self.sha(self.db); P1 = self.mvt("H-P1")
        self.tab(); pay.confirmer_historique(self.fin, self.db, P1, 1); self.gl(); pay.annuler_historique(self.fin, 1)
        pay.pas_ce_paiement(self.fin, self.db, 2, self.mvt("H-PN")); self.gl()
        self.assertEqual(self.sha(self.db), avant)

    def test_journal_codes_et_compteurs_seulement(self):
        P1 = self.mvt("H-P1"); pay.confirmer_historique(self.fin, self.db, P1, 1); pay.annuler_historique(self.fin, 1)
        gl.poser_avis(self.fin, "seuil_tva_volontaire", 2026); pay.pas_ce_paiement(self.fin, self.db, 2, self.mvt("H-PN"))
        actions = [r[0] for r in self.sql("SELECT action FROM fin_journal ORDER BY id")]
        for a in ("rapprochement_historique_confirme", "rapprochement_historique_annule", "avis_pose", "suivi_exclusion_posee"): self.assertIn(a, actions)
        self.assertEqual(self.sql("SELECT DISTINCT compteur FROM fin_journal WHERE action IN ('rapprochement_historique_confirme','rapprochement_historique_annule','avis_pose','suivi_exclusion_posee')"), [(1,)])


# --------------------------------------------------------------------------------------------------------------------------------------------- grand livre et trésorerie
class GrandLivre(Base):
    def test_sans_confirmation_les_historiques_passent_d_abord(self):
        g = self.gl(); s = g["suivi_paiements"]
        # libres : P4 (1 234.50), P2 (2 500), PN (1 800), P1 (3 210), P3 (980), P5 (777), P6 (4 000) ; historiques probables : P4->H5, P2->H3, P1->H1
        self.assertEqual((s["non_rapproches"], s["historiques"], s["deja_recus"]), (6, 3, 1))          # PN (1 800) est compté comme le règlement supposé de 2026-02
        self.assertEqual(s["montant"], 123450 + 250000 + 321000 + 98000 + 77700 + 400000)
        h = self.ctl(g, "historiques_a_confirmer")[0]
        self.assertIn("3 paiements reçus (6’944.50 CHF) correspondent chacun, au centime, à une facture historique", h["texte"])     # 1 234.50 + 2 500 + 3 210
        n = self.ctl(g, "paiements_non_rapproches")[0]; self.assertIn("3 paiements reçus (5’757.00 CHF)", n["texte"])                 # P3 980 + P5 777 + P6 4 000 (PN « règle » 2026-02)
        # la facture numérotée 2026-01 (même montant, même date que H1) est À ENCAISSER : écriture prévue au plus tôt le lendemain du dernier relevé
        prevus = [e for e in g["ecritures"] if e.source == "encaissement_prevu" and e.ref == "2026-01"]
        self.assertEqual([(e.date, e.lignes[0][1]) for e in prevus], [("2026-12-01", 321000)])
        self.assertEqual([e for e in g["ecritures"] if e.source == "encaissement_prevu" and e.ref == "2026-02"], [])           # 2026-02 semble déjà payée

    def test_alerte_deja_payee_explicite_et_ce_n_est_pas_elle(self):
        PN = self.mvt("H-PN"); g = self.gl(); d = self.ctl(g, "deja_recus")
        self.assertEqual(len(d), 1)
        self.assertEqual(d[0]["texte"], "La facture 2026-02 (mandat « Mandat Beta ») du 04.05.2026 (1’800.00 CHF) semble déjà payée : un paiement de 1’800.00 CHF reçu le 20.05.2026 de "
                                        "« Beta Imaginaire Sàrl » est dans le relevé, du même montant et arrivé après la date de la facture, sans être relié à aucune facture. "
                                        "L'application le suppose : elle ne compte donc pas cette facture comme encaissement à venir.")
        self.assertEqual(d[0]["geste"], dict(type="deja_recu", facture_id=2, mouvement_id=PN))
        self.assertEqual(pay.pas_ce_paiement(self.fin, self.db, 2, PN), "ok"); self.assertEqual(pay.pas_ce_paiement(self.fin, self.db, 2, PN), "ok")      # idempotent
        self.assertEqual(pay.pas_ce_paiement(self.fin, self.db, 77, PN), "facture_inconnue"); self.assertEqual(pay.pas_ce_paiement(self.fin, self.db, 2, self.mvt("H-FR")), "mouvement_inconnu")
        g = self.gl()
        self.assertEqual(self.ctl(g, "deja_recus"), [])
        x = self.ctl(g, "pas_ce_paiement")[0]
        self.assertEqual((x["niveau"], x["geste"]["type"]), ("ok", "exclusion_annuler"))
        self.assertIn("La facture 2026-02 est comptée à encaisser : vous avez indiqué que le paiement de 1’800.00 CHF reçu le 20.05.2026", x["texte"])
        self.assertEqual([(e.date, e.lignes[0][1]) for e in g["ecritures"] if e.source == "encaissement_prevu" and e.ref == "2026-02"], [("2026-12-01", 180000)])
        self.assertEqual(g["suivi_paiements"]["deja_recus"], 0)
        self.assertTrue(pay.reprendre_ce_paiement(self.fin, 2, PN)); self.assertFalse(pay.reprendre_ce_paiement(self.fin, 2, PN))
        self.assertEqual(len(self.ctl(self.gl(), "deja_recus")), 1)

    def test_rapprochement_historique_ne_double_pas_le_produit(self):
        g0 = self.gl(); P1 = self.mvt("H-P1")
        prod0 = g0["etats"]["resultat"]["produits"]["total"]
        sold0 = mo.soldes(g0["ecritures"])
        self.assertEqual(pay.confirmer_historique(self.fin, self.db, P1, 1), "ok")
        g1 = self.gl(); sold1 = mo.soldes(g1["ecritures"])
        self.assertEqual(g1["etats"]["resultat"]["produits"]["total"], prod0)                                                    # produit inchangé
        self.assertEqual(sold1[mo.DEBITEURS][mo.REEL] - sold0[mo.DEBITEURS][mo.REEL], -321000)                                   # le paiement solde les débiteurs
        self.assertEqual(sold1[mo.ATTENTE][mo.REEL] - sold0[mo.ATTENTE][mo.REEL], 321000)                                        # … et quitte le compte d'attente (où il était au crédit)
        self.assertTrue(any("historique du 16.03.2026" in (e.piece or "") for e in g1["ecritures"] if e.source == "releve"))
        self.assertEqual(g1["suivi_paiements"]["historiques"], 2); self.assertEqual(g1["suivi_paiements"]["non_rapproches"], 5)
        self.assertEqual(g1["totaux_partie_double"][0], g1["totaux_partie_double"][1])

    def test_premier_releve_c_est_normal_memorise_par_exercice_et_par_date(self):
        g = self.gl(); r = self.ctl(g, "releves")[0]; banque = self.ctl(g, "banque")
        self.assertEqual((r["niveau"], r["geste"]), ("alerte", dict(type="releves_normal", date="2026-01-09")))
        self.assertIn("Le premier relevé commence le 09.01.2026", r["texte"])
        self.assertEqual(gl.poser_avis(self.fin, "releves_debut_normal", 2026, "2026-02-01"), "ok")          # une autre date : l'alerte reste
        self.assertEqual(self.ctl(self.gl(), "releves")[0]["niveau"], "alerte")
        self.assertEqual(gl.poser_avis(self.fin, "releves_debut_normal", 2026, "2026-01-09"), "ok")
        g = self.gl(); r = self.ctl(g, "releves")[0]
        self.assertEqual((r["niveau"], r["texte"], r["geste"]["type"]), ("ok", "Premier relevé le 09.01.2026 : vous avez indiqué qu'il n'y a pas eu de mouvements avant cette date, rien ne manque.", "releves_annuler"))
        self.assertEqual(self.ctl(g, "banque"), banque)                                                    # contrôle du solde d'ouverture inchangé
        self.assertEqual(self.ctl(gl.construire(self.fin, self.db, 2027, AUJ), "releves"), [])            # un autre exercice : rien de mémorisé (ici : pas d'alerte, relevé d'une année antérieure)
        self.assertEqual(gl.poser_avis(self.fin, "releves_debut_normal", 2026, "pas-une-date"), "valeur_invalide")
        self.assertEqual(gl.poser_avis(self.fin, "autre", 2026), "genre_invalide")
        self.assertTrue(gl.retirer_avis(self.fin, "releves_debut_normal", 2026)); self.assertFalse(gl.retirer_avis(self.fin, "releves_debut_normal", 2026))
        self.assertEqual(self.ctl(self.gl(), "releves")[0]["niveau"], "alerte")

    def test_seuil_tva_volontaire_dans_le_grand_livre_et_la_vue_d_ensemble(self):
        self.assertEqual(self.ctl(self.gl(), "seuil_tva"), [])                                                 # chiffre d'affaires loin du seuil : rien
        gl.poser_avis(self.fin, "seuil_tva_volontaire", 2026)
        g = self.gl(); x = self.ctl(g, "seuil_tva")[0]
        self.assertEqual(x["niveau"], "info"); self.assertIs(g["controles"][-1], x)                          # ligne d'information, en fin de liste
        t = ts.construire(self.fin, self.db, AUJ)
        self.assertNotIn(x["texte"], [a["texte"] for a in ensemble.resume(g, t, 2026)["alertes"]])           # une information n'est pas une alerte de la vue d'ensemble
        s = int(dfisc.decimal(dfisc.lire(), "tva.seuil_chiffre_affaires") * 100)
        with mock.patch.object(gl, "alerte_seuil_tva", wraps=gl.alerte_seuil_tva) as espion:
            self.gl(); self.assertTrue(espion.call_args.kwargs["volontaire"])
        orig = dfisc.decimal; ca = g["etats"]["resultat"]["produits"]["total"]
        with mock.patch.object(gl.dfisc, "decimal", side_effect=lambda d, cle: Decimal(ca + 1) / 100 if cle == "tva.seuil_chiffre_affaires" else orig(d, cle)):
            g2 = self.gl()                                                                                     # seuil simulé à 1 centime au-dessus du chiffre d'affaires : marge < 5 %
        self.assertEqual((g2["controles"][0]["cle"], g2["controles"][0]["niveau"]), ("seuil_tva", "alerte"))   # ré-alerte EN TÊTE
        self.assertTrue(s > 0)
        self.assertTrue(gl.retirer_avis(self.fin, "seuil_tva_volontaire", 2026)); self.assertEqual(self.ctl(self.gl(), "seuil_tva"), [])

    def test_tresorerie_compte_la_facture_numerotee_et_signale_les_historiques(self):
        t = ts.construire(self.fin, self.db, AUJ)
        self.assertIn("historiques_a_confirmer", [a["cle"] for a in t["alertes"]])
        self.assertEqual([f["montant"] for f in t["flux"] if f["categorie"] == "facture" and "2026-01" in f["libelle"]], [321000])
        self.assertEqual([f for f in t["flux"] if f["categorie"] == "facture" and "2026-02" in f["libelle"]], [])

    def test_schema_v10_additif_aller_retour(self):
        P1 = self.mvt("H-P1"); pay.confirmer_historique(self.fin, self.db, P1, 1); cs.classer(self.fin)
        gl.poser_avis(self.fin, "seuil_tva_volontaire", 2026)
        n = self.sql("SELECT COUNT(*) FROM fin_mouvement")[0][0]
        self.assertEqual(schema.retour_v9(self.fin), 9); self.assertEqual(schema.version(self.fin), 9); self.assertEqual(schema.retour_v9(self.fin), 9)
        self.assertFalse({"fin_rapprochement_historique", "fin_suivi_exclusion", "fin_avis"} & set(schema.tables(self.fin)))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_mouvement")[0][0], n)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_categorisation WHERE mouvement_id=? AND source='rapprochement'", (P1,)), [(0,)])     # plus couvert : retiré
        self.gl(); self.tab()                                                                                      # l'application tourne encore sur une base v9
        self.assertEqual(schema.migrate(self.fin), schema.VERSION); self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_rapprochement_historique"), [(0,)])      # BILL-ALERTES-QUITTANCER : la dernière version (v11) est remise


# --------------------------------------------------------------------------------------------------------------------------------------------- écrans
class Ecrans(Base):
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
    def plat(self, h): return " ".join(re.sub(r"<[^>]+>", " ", h).replace("\u202f", " ").replace("\xa0", " ").split())
    def post(self, u, **d): return self.c.post(u, data=d)

    NOUVELLES = ("/fin-annee/paiements/historique/confirmer", "/fin-annee/paiements/historique/1/annuler", "/fin-annee/grand-livre/avis", "/fin-annee/grand-livre/avis/retirer",
                 "/fin-annee/grand-livre/pas-ce-paiement", "/fin-annee/grand-livre/pas-ce-paiement/annuler")

    def test_garde_d_acces_methodes_et_drapeau(self):
        anon = m.APP.test_client()
        for u in self.NOUVELLES:
            self.assertEqual(anon.post(u).status_code, 302, u); self.assertEqual(self.c.get(u).status_code, 405, u)
        os.environ.pop("FIN_ANNEE_ENABLED", None)
        for u in self.NOUVELLES: self.assertEqual((self.c.post(u).status_code, anon.post(u).status_code), (404, 404), u)

    def test_ecran_paiements_propose_et_confirme(self):
        h = self.txt(self.c.get("/fin-annee/paiements")); P1 = self.mvt("H-P1")
        self.assertIn("3 paiements correspondent chacun à une facture historique de même montant", h)
        bloc = self.plat(re.search(r'id="hist%d".*?</div>' % P1, h, re.S).group(0))
        self.assertIn("Facture historique du 16.03.2026 , mandat Mandat Alpha Printemps : 3 210,00 CHF", bloc)
        self.assertIn("Confirmer : ce paiement règle cette facture historique", bloc); self.assertIn("passe après", bloc)
        r = self.post("/fin-annee/paiements/historique/confirmer", mouvement_id=str(P1), historique_id="1")
        self.assertEqual((r.status_code, r.headers["Location"].endswith("/fin-annee/paiements")), (302, True))
        h = self.txt(self.c.get("/fin-annee/paiements"))
        self.assertIn("Rapprochement confirmé avec la facture historique", h); self.assertIn("Historique du 16.03.2026", h)
        self.assertIn("Factures historiques validées : 5, dont 1 reliée à un paiement", h)
        r = self.post("/fin-annee/paiements/historique/confirmer", mouvement_id=str(P1), historique_id="1"); h = self.txt(self.c.get("/fin-annee/paiements"))
        self.assertIn("Rapprochement refusé", h)
        self.post("/fin-annee/paiements/historique/1/annuler"); h = self.txt(self.c.get("/fin-annee/paiements"))
        self.assertIn("Rapprochement annulé. Le paiement redevient à rapprocher", h)
        self.post("/fin-annee/paiements/historique/confirmer", mouvement_id="x"); self.assertIn("Choisir d'abord la facture historique", self.txt(self.c.get("/fin-annee/paiements")))

    def test_grand_livre_boutons_et_retours(self):
        PN = self.mvt("H-PN")
        h = self.txt(self.c.get("/fin-annee/grand-livre?annee=2026"))
        self.assertIn("C'est normal : pas de mouvements avant cette date", h)
        self.assertIn("Ce n'est pas elle : la compter à encaisser", h); self.assertIn("Rapprocher : ce paiement règle cette facture", h)
        self.assertIn("semble déjà payée : un paiement de 1’800.00 CHF reçu le 20.05.2026 de « Beta Imaginaire Sàrl »", h)
        r = self.post("/fin-annee/grand-livre/avis", genre="releves_debut_normal", valeur="2026-01-09", annee="2026")
        self.assertTrue(r.headers["Location"].endswith("/fin-annee/grand-livre?annee=2026")); self.assertNotIn("#", r.headers["Location"])
        h = self.txt(self.c.get("/fin-annee/grand-livre?annee=2026"))
        self.assertIn("C'est noté : pas de mouvements avant le premier relevé", h); self.assertIn("Premier relevé le 09.01.2026 : vous avez indiqué", h)
        self.post("/fin-annee/grand-livre/pas-ce-paiement", facture_id="2", mouvement_id=str(PN), annee="2026")
        h = self.txt(self.c.get("/fin-annee/grand-livre?annee=2026"))
        self.assertIn("La facture 2026-02 est comptée à encaisser", h); self.assertNotIn("Ce n'est pas elle : la compter à encaisser", h)
        self.post("/fin-annee/grand-livre/pas-ce-paiement/annuler", facture_id="2", mouvement_id=str(PN), annee="2026")
        self.assertIn("Ce n'est pas elle : la compter à encaisser", self.txt(self.c.get("/fin-annee/grand-livre?annee=2026")))
        # « Rapprocher » depuis le grand livre : rapprochement à la main de la facture numérotée, retour au grand livre
        r = self.post("/fin-annee/paiements/lier", facture_id="2", mouvement_id=str(PN), retour="grand-livre", annee="2026")
        self.assertTrue(r.headers["Location"].endswith("/fin-annee/grand-livre?annee=2026"))
        self.assertEqual(self.sql("SELECT facture_numero, montant_centimes, methode FROM fin_rapprochement WHERE statut='actif'"), [("2026-02", 180000, "manuel")])
        self.assertNotIn("semble déjà payée", self.txt(self.c.get("/fin-annee/grand-livre?annee=2026")))
        self.post("/fin-annee/grand-livre/avis", genre="seuil_tva_volontaire", annee="2026")
        h = self.txt(self.c.get("/fin-annee/grand-livre?annee=2026")); self.assertIn("rester sous le seuil est volontaire", h); self.assertIn("Annuler « c'est volontaire »", h)
        self.post("/fin-annee/grand-livre/avis/retirer", genre="seuil_tva_volontaire", annee="2026")
        self.assertNotIn("rester sous le seuil est volontaire", self.txt(self.c.get("/fin-annee/grand-livre?annee=2026")))

    def test_vue_d_ensemble_dit_combien_ont_une_facture_historique(self):
        h = self.txt(self.c.get("/fin-annee/vue-ensemble?annee=2026"))
        self.assertIn("Dont 3 qui correspondent chacun à une facture historique de même montant", h)


if __name__ == "__main__":
    unittest.main()
