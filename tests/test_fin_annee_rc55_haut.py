"""BILL-RC55-HAUT — après un clic dans Fin d'année, la nouvelle page s'affiche EN HAUT, message de confirmation visible (retour du propriétaire sur rc54, 01/12/2026 :
« ok mais quand je clic je veux que ça retourne en haut de page directement »).
1) Aucune redirection après un envoi de formulaire (POST) de Fin d'année ne porte d'ancre (#…) : toutes les routes POST sont essayées, formulaire vide, formulaire
   plausible et montant invalide, plus les chemins « réussis » qui portaient une ancre jusqu'en rc54 ; et aucune chaîne « /fin-annee…#… » ne reste dans le code des redirections.
2) Le message s'affiche juste sous la barre « ← Retour » (là où le script le cherche) et le petit script de remontée porte le nonce de la politique de sécurité (CSP).
Le comportement dans un vrai navigateur est vérifié par tests/browser/recette-rc55-haut.py (Playwright). Données ENTIÈREMENT INVENTÉES, bases jetables.
Run:  python -m unittest tests.test_fin_annee_rc55_haut"""
import ast, io, os, re, socket, unittest

from tests.test_fin_annee_rc54_classement import Base, m
from tests.test_fin_annee_rc54_gl import _ops_2026
from tests.test_fin_annee_rc54_relecture import pdf_gl_plus
from tests import fixtures_fin_annee as fx, fixtures_fin_annee_rc54 as f
from app.fin_annee.comptabilite import service as cs
from app.fin_annee.anterieur import service as ant
from app.fin_annee.simulateur import fiches as simu_fiches
from app.fin_annee.tresorerie import service as tres

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "app", "fin_annee", "web.py")


class Haut(Base):
    def setUp(self):
        super().setUp()
        self._sock = socket.socket.connect
        def refuse(*a, **k): raise AssertionError("accès réseau interdit")
        socket.socket.connect = refuse
        os.environ["FIN_ANNEE_DB_PATH"] = self.fin
        self.c = m.APP.test_client(); self.assertEqual(self.c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code, 302)
        self.assertTrue(ant.deposer(self.fin, pdf_gl_plus())["ok"]); self.assertTrue(ant.deposer(self.fin, f.pdf_comptes_annuels())["ok"])
        self.importe(f.csv_ubs(1, ops=_ops_2026(1))); self.importe(f.csv_ubs(9, total_force=-137000)); cs.appliquer_tiers(self.fin); cs.classer(self.fin)
        self.gerance = self.mid("Gérance Fictive SA", 1); self.assertEqual(cs.valider(self.fin, self.gerance, "6100", apprendre=True), "ok")   # un écart avec la fiduciaire, un geste annulable

    def tearDown(self):
        socket.socket.connect = self._sock; super().tearDown()

    def ids(self):
        un = lambda q: (self.sql(q) or [(1,)])[0][0]                                                            # noqa: E731
        return dict(mouvement_id=self.gerance, lot_id=un("SELECT MAX(id) FROM fin_lot"), document_id=un("SELECT MIN(id) FROM fin_anterieur_document"),
                    regle_id=un("SELECT MIN(id) FROM fin_regle_tiers"), import_id=un("SELECT MIN(id) FROM fin_import"))

    def formulaires(self):
        mid = self.gerance; fiche = sorted(simu_fiches.CALCULS)[0]
        plausible = dict(montant="1800", compte="6000", annee="2026", sens="debit", cle="loyer", libelle="Loyer inventé", premiere="2026-01-31", derniere="2026-12-31",
                         periodicite="mensuel", cout="85", taux_benefice="3.33", taux_capital="0.2", base="100", source="avis inventé", valeur="1", date="2026-03-31",
                         genre="charge", fiche=fiche, nom="Scénario inventé", seuil="0.9", mouvement_id=str(mid), facture_id="1", filtre="tous", page="1",
                         retour="/fin-annee/tiers", gl="inconnu", ids=[str(mid)], iban=fx.IBAN_ESPACES, suivantes="1", aussi=[str(mid)], **{"compte_%d" % mid: "6000"})
        plausible.update({k: "10" for k in list(tres.REGLAGES)[:1]})
        return [{}, plausible, dict(plausible, montant="abc", cout="abc", seuil="abc", compte="")]

    def test_aucune_redirection_post_de_fin_d_annee_ne_porte_d_ancre(self):
        regles = [r for r in m.APP.url_map.iter_rules() if r.rule.startswith("/fin-annee") and "POST" in r.methods]
        self.assertGreaterEqual(len(regles), 50)
        vus = set(); redirections = 0
        for r in regles:
            for data in self.formulaires():
                ids = self.ids()                                                                                       # les gestes précédents ont pu en créer ou en retirer
                url = re.sub(r"<(?:int:)?(\w+)>", lambda x: str(ids.get(x.group(1), 1)), r.rule)
                rep = self.c.post(url, data=data)
                self.assertIn(rep.status_code, (200, 302, 303, 400, 404), (url, rep.status_code))
                if rep.status_code in (302, 303):
                    loc = rep.headers["Location"]; redirections += 1; vus.add(r.rule)
                    self.assertNotIn("#", loc, "%s %r -> %s" % (url, sorted(data), loc))
                    self.assertTrue(loc.startswith("/fin-annee"), (url, loc))
        self.assertGreaterEqual(redirections, 100); self.assertGreaterEqual(len(vus), 45, sorted({r.rule for r in regles} - vus))

    def test_les_chemins_qui_portaient_une_ancre_en_rc54_arrivent_en_haut(self):
        attendu = [  # (adresse, formulaire, destination SANS ancre) — rc54 : #releves, #propositions, #regles, #ventiler, #anterieur, #ouverture, #recurrences, #travaux, #reglages, #corrections, #acomptes, #echeances, #scenarios, #document…
            ("/fin-annee/releves/importer", {}, "/fin-annee"),
            ("/fin-annee/comptes/classer", {}, "/fin-annee/comptes"),
            ("/fin-annee/comptes/seuil", dict(seuil="0.9"), "/fin-annee/comptes"),
            ("/fin-annee/comptes/plan/importer", {}, "/fin-annee/comptes"),
            ("/fin-annee/regle-tiers/%d/desactiver" % self.ids()["regle_id"], {}, "/fin-annee/tiers"),
            ("/fin-annee/mouvement/%d/ventiler" % self.gerance, {}, "/fin-annee/mouvement/%d" % self.gerance),
            ("/fin-annee/mouvement/%d/rattacher" % self.gerance, dict(montant="abc"), "/fin-annee/mouvement/%d" % self.gerance),
            ("/fin-annee/grand-livre/ouverture?annee=2026", dict(compte="1020", montant="1800"), "/fin-annee/grand-livre?annee=2026"),
            ("/fin-annee/grand-livre/echeance?annee=2026", dict(montant="abc"), "/fin-annee/grand-livre?annee=2026"),
            ("/fin-annee/grand-livre/cout-horaire?annee=2026", dict(cout="85"), "/fin-annee/grand-livre?annee=2026"),
            ("/fin-annee/impot/taux?annee=2026", dict(taux_benefice="3.33"), "/fin-annee/impot?annee=2026"),
            ("/fin-annee/impot/correction?annee=2026", dict(montant="abc"), "/fin-annee/impot?annee=2026"),
            ("/fin-annee/impot/acompte?annee=2026", dict(montant="abc"), "/fin-annee/impot?annee=2026"),
            ("/fin-annee/tresorerie/reglages", {list(tres.REGLAGES)[0]: "abc"}, "/fin-annee/tresorerie"),
            ("/fin-annee/tresorerie/echeance", dict(montant="abc"), "/fin-annee/tresorerie"),
            ("/fin-annee/et-si/enregistrer?annee=2026", dict(fiche=sorted(simu_fiches.CALCULS)[0], nom="Scénario inventé"), "/fin-annee/et-si?annee=2026"),
            ("/fin-annee/exercices-precedents/%d/reprendre" % self.ids()["document_id"], {}, "/fin-annee/exercices-precedents"),
        ]
        for url, data, dest in attendu:
            rep = self.c.post(url, data=data)
            self.assertEqual((rep.status_code, rep.headers.get("Location")), (302, dest), url)

    def test_aucune_adresse_fin_annee_avec_ancre_dans_le_code_des_redirections(self):
        with open(WEB, encoding="utf-8") as fh: arbre = ast.parse(fh.read())
        fautifs = [(n.lineno, n.value) for n in ast.walk(arbre) if isinstance(n, ast.Constant) and isinstance(n.value, str) and "/fin-annee" in n.value and "#" in n.value]
        self.assertEqual(fautifs, [])
        for nom in ("gl_retour", "impot_retour", "tresorerie_retour"):                                              # plus de paramètre « ancre »
            fn = [n for n in ast.walk(arbre) if isinstance(n, ast.FunctionDef) and n.name == nom]
            self.assertEqual(len(fn), 1, nom); self.assertEqual(fn[0].args.args, [], nom)

    def test_seul_le_calcul_et_si_garde_une_ancre_dans_un_formulaire_et_il_ne_redirige_pas(self):
        """« Et si ? » › Calculer affiche le résultat dans la fiche ouverte (réponse directe, pas de redirection) : son ancre est voulue."""
        tpl = os.path.join(ROOT, "app", "templates")
        for nom in sorted(os.listdir(tpl)):
            if not nom.endswith(".html"): continue
            with open(os.path.join(tpl, nom), encoding="utf-8") as fh: texte = fh.read()
            for action in re.findall(r'action="(/fin-annee[^"]*)"', texte):
                # BILL-SIMU-PREREMPLI : « Garder ce taux » / « Oublier mon taux gardé » (boutons du formulaire d'une fiche) répondent aussi directement, dans la fiche ouverte
                if "#" in action: self.assertTrue(action.startswith(("/fin-annee/et-si#", "/fin-annee/et-si/mon-taux#", "/fin-annee/et-si/mon-taux/oublier#")), (nom, action))
        rep = self.c.post("/fin-annee/et-si", data=dict(annee="2026", fiche=sorted(simu_fiches.CALCULS)[0])); self.assertEqual(rep.status_code, 200)
        for u in ("/fin-annee/et-si/mon-taux", "/fin-annee/et-si/mon-taux/oublier"):                                  # pas de redirection : l'ancre est voulue
            self.assertEqual(self.c.post(u, data=dict(annee="2026", fiche="lpp", taux_marginal="30")).status_code, 200, u)

    def test_message_juste_sous_retour_et_script_avec_le_nonce_csp(self):
        cle = [t for t in __import__("app.fin_annee.comptabilite.classement", fromlist=["x"]).liste_tiers(self.fin)["tiers"] if t["nom"] == "Telecom Exemple AG"][0]["cle"]
        for url, data, mot in (("/fin-annee/tiers/changer", dict(cle=cle, sens="debit", compte="6500"), "Compte du tiers changé"),
                               ("/fin-annee/relecture/%d/fiduciaire" % self.gerance, dict(filtre="ecarts", annee="2026"), "Classé comme la fiduciaire"),
                               ("/fin-annee/classement/valider", dict(ids=[str(self.gerance)], filtre="tous", page="1"), "Page validée")):
            rep = self.c.post(url, data=data, follow_redirects=True); self.assertEqual(rep.status_code, 200, url)
            h = rep.get_data(as_text=True)
            self.assertRegex(h, r'<div class="pagebar">.*?</div>\s*<div class="msg[^"]*" role="(status|alert)">' + re.escape(mot))
            nonce = re.search(r"'nonce-([^']+)'", rep.headers["Content-Security-Policy"]).group(1)
            script = re.search(r'<script nonce="([^"]+)">/\* BILL-RC55-HAUT.*?</script>', h, re.S)
            self.assertIsNotNone(script, url); self.assertEqual(script.group(1), nonce)
            self.assertIn('document.querySelector("#contenu>.pagebar+.msg")', script.group(0)); self.assertIn('scrollRestoration="manual"', script.group(0))
        h = self.c.get("/fin-annee/classement").get_data(as_text=True)                                                # simple visite : aucun message, le script ne fait rien
        self.assertNotRegex(h, r'<div class="pagebar">.*?</div>\s*<div class="msg')

    def test_csv_importe_par_formulaire_toujours_vers_le_haut(self):
        rep = self.c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(b"pas un releve"), "x.csv")}, content_type="multipart/form-data")
        if rep.status_code == 302: self.assertNotIn("#", rep.headers["Location"])
        else: self.assertEqual(rep.status_code, 200)


if __name__ == "__main__":
    unittest.main()
