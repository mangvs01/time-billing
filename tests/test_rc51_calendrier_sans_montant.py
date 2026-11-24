"""rc51 — choix n° 3 du propriétaire (24/11/2026, page « fin-annee-activation ») : les échéances d'impôt saisies dans Fin d'année apparaissent dans le calendrier SANS MONTANT
(intitulé et date seulement), sur la page /calendrier comme dans le fichier /calendrier.ics ; l'écran Trésorerie garde le montant. Le flux d'abonnement public n'en contient toujours aucune.
Montants volontairement inhabituels (3 217,45 et 7 093,10) pour qu'aucun autre chiffre de la page ne puisse les imiter. Données SYNTHÉTIQUES, bases jetables, aucun réseau.
Run:  python -m unittest tests.test_rc51_calendrier_sans_montant"""
import datetime, html, os, re, socket, unittest
from unittest import mock

from tests import test_fin_annee_grandlivre as t4
from tests.test_fin_annee_grandlivre import m
from app.fin_annee.tresorerie import calendrier as tcal, service as ts

TRACES = ("3’217", "3'217", "3 217", "3\u202f217", "3\u00a0217", "217.45", "217,45", "7’093", "7'093", "7 093", "7\u202f093", "7\u00a0093", "093.10", "093,10")     # montants formatés
CHIFFRES_NUS = ("3217", "7093")          # chiffres nus : cherchés seulement dans les textes affichés (un identifiant haché ou un nonce peut les contenir par hasard)


def chiffres(t): return re.sub("[\u2019'\u202f\u00a0 ]", "", t).replace(",", ".")


def deplier_ics(t):
    """Lignes iCalendar dépliées (RFC 5545 : une ligne longue continue après CRLF + espace) et caractères échappés rendus : un montant coupé en deux ne doit pas échapper au contrôle."""
    return t.replace("\r\n ", "").replace("\\,", ",").replace("\\;", ";").replace("\\n", "\n").replace("\\\\", "\\")


class CalendrierSansMontant(t4.Base):
    def setUp(self):
        super().setUp(); self._sock = socket.socket.connect
        def refuse(*a, **k): raise AssertionError("accès réseau interdit")
        socket.socket.connect = refuse
        self.c = m.APP.test_client(); self.assertEqual(self.c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code, 302)
        self.patch = mock.patch("app.billing_rules.local_today", return_value=datetime.date(2026, 11, 18)); self.patch.start()
        self.pf = mock.patch.dict(os.environ, {"FIN_ANNEE_DB_PATH": self.fin}); self.pf.start()
        self.prepare(); A = lambda *a, **k: self.assertEqual(ts.ajouter_echeance_fiscale(self.fin, *a, **k), "ok")
        A("acompte", 2026, "2026-12-15", 321745, "Acompte provisionnel n° 1"); A("pilier3a", 2026, "2026-12-31", 709310, ""); A("solde", 2026, "2027-01-31", None, ""); A("declaration", 2026, "2027-06-30", None, "")

    def tearDown(self): self.pf.stop(); self.patch.stop(); socket.socket.connect = self._sock; super().tearDown()

    def txt(self, r): self.assertEqual(r.status_code, 200); return html.unescape(r.get_data(as_text=True))
    def page(self, mois): return re.sub(r'nonce="[^"]*"', "", self.txt(self.c.get("/calendrier?mois=" + mois)))          # le nonce de sécurité change à chaque affichage

    def sans_trace(self, texte, ou, nus=False):
        for t in TRACES + (CHIFFRES_NUS if nus else ()): self.assertNotIn(t, texte, "%s : un montant d'échéance est visible (%r)" % (ou, t))

    def textes_ics(self, ics):
        """Ce qu'un agenda AFFICHE d'un événement : intitulé, catégorie, description (pas l'identifiant UID, haché)."""
        return "\n".join(l for l in ics.splitlines() if l.startswith(("SUMMARY:", "DESCRIPTION:", "CATEGORIES:", "X-WR-CALNAME:")))

    def test_les_evenements_n_ont_que_l_intitule_et_la_date(self):
        ev = tcal.evenements(self.fin, datetime.date(2026, 1, 1), datetime.date(2027, 12, 31))
        self.assertEqual([(e["date"].isoformat(), e["titre"]) for e in ev], [("2026-12-15", "Acompte d'impôt à payer"), ("2026-12-31", "Versement au 3e pilier A prévu"),
                                                                             ("2027-01-31", "Solde d'impôt à payer — exercice 2026"), ("2027-06-30", "Dépôt de la déclaration d'impôt de la société — exercice 2026")])
        for e in ev:
            self.sans_trace(e["titre"] + " " + e["detail"], e["titre"], nus=True)
            self.assertNotRegex(e["detail"], r"\d+[.,]\d\d", "aucun nombre à deux décimales")
            self.assertNotIn("payé depuis", e["detail"]); self.assertNotIn("Montant saisi", e["detail"])
        a, p, s = ev[0], ev[1], ev[2]
        self.assertEqual(a["detail"], "Acompte provisionnel n° 1 — " + tcal.SANS_MONTANT)          # l'intitulé saisi reste, le montant non
        for e in (p, s): self.assertTrue(e["detail"].endswith(" — " + tcal.SANS_MONTANT), e["detail"])      # même texte que le montant soit saisi (3e pilier) ou non (solde) : rien ne laisse deviner un montant

    def test_la_page_calendrier_montre_la_date_sans_le_montant(self):
        dec = self.page("2026-12"); jan = self.page("2027-01")
        self.assertIn("Acompte d'impôt à payer", dec); self.assertIn("Versement au 3e pilier A prévu", dec); self.assertIn("Acompte provisionnel n° 1", dec); self.assertIn("Solde d'impôt à payer", jan)
        self.assertIn("le calendrier ne montre que la date", dec)
        for nom, page in (("décembre", dec), ("janvier", jan), ("novembre (prochains 30 jours)", self.page("2026-11"))): self.sans_trace(page, "page /calendrier, " + nom)

    def test_le_fichier_ics_montre_la_date_sans_le_montant(self):
        ics = deplier_ics(self.txt(self.c.get("/calendrier.ics")))
        blocs = {re.search(r"SUMMARY:([^\r\n]*)", b).group(1): b for b in ics.split("BEGIN:VEVENT")[1:]}
        acompte = blocs["Acompte d'impôt à payer"]; self.assertIn("DTSTART;VALUE=DATE:20261215", acompte); self.assertIn("Acompte provisionnel n° 1", acompte)
        self.assertIn("DTSTART;VALUE=DATE:20261231", blocs["Versement au 3e pilier A prévu"])
        self.sans_trace(ics, "/calendrier.ics"); self.sans_trace(self.textes_ics(ics), "/calendrier.ics (textes affichés)", nus=True)

    def test_le_flux_d_abonnement_public_n_en_contient_toujours_aucune(self):
        r = self.c.post("/calendrier/abonnement"); tok = re.findall(r"http://localhost/calendrier/abonnement/([A-Za-z0-9_-]{43})\.ics", r.get_data(as_text=True))[0]
        pub = deplier_ics(self.txt(m.APP.test_client().get("/calendrier/abonnement/%s.ics" % tok)))
        self.assertIn("BEGIN:VCALENDAR", pub)
        for secret in ("Acompte d'impôt", "3e pilier A prévu", "Solde d'impôt", "Dépôt de la déclaration", "Provisionnel", "provisionnel"): self.assertNotIn(secret, pub)
        self.sans_trace(pub, "flux d'abonnement"); self.sans_trace(self.textes_ics(pub), "flux d'abonnement (textes affichés)", nus=True)

    def test_l_ecran_tresorerie_garde_le_montant(self):
        t = chiffres(self.txt(self.c.get("/fin-annee/tresorerie")))
        self.assertIn("3217.45", t); self.assertIn("7093.10", t)
        self.assertIn("sans les montants", self.txt(self.c.get("/fin-annee/tresorerie")))


if __name__ == "__main__":
    unittest.main()
