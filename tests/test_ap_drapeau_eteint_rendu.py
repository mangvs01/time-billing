"""BILL-RC49-FINAL : drapeau AFFAIRES_PAIEMENTS_ENABLED éteint = rien de visible. Les écrans principaux et les PDF rendus par le code actuel, drapeau éteint, sont comparés au rendu
du code d'AVANT le lot « affaires / paiements » (commit 5daeed2), sur un jeu de données fictif et une horloge figée (tests/fixtures/rendu_avant_lot/scenario.py).

Les fichiers de référence (tests/fixtures/rendu_avant_lot/avant/*.gz) ont été produits UNE fois par le même scénario sur `git archive 5daeed2` ; ils ne dépendent donc pas de l'historique git
(la suite tourne aussi dans une copie figée sans dossier .git). Seul le numéro de version est neutralisé (« 9.2-rcNN ») : le rendu doit être le même « à la version près ».

Ce que l'on exige, page par page :
  - le corps de la page (tout ce qui suit la feuille de style) est IDENTIQUE à l'octet ;
  - la feuille de style ne fait que GAGNER des règles, et chacune vise une classe que seul le suivi allumé produit (aucune de ces classes n'est présente dans la page éteinte) ;
  - les PDF (factures émises figées, brouillon) ont la même empreinte.
Un essai témoin (drapeau allumé) prouve que la comparaison sait voir une différence."""
import difflib, glob, gzip, os, re, shutil, subprocess, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ROOT, "tests", "fixtures", "rendu_avant_lot")
SCENARIO = os.path.join(FIX, "scenario.py")
# classes et ensembles de règles qui n'existent que si le suivi est allumé (quittances, clôture d'affaire, paiements)
CLASSES_SUIVI = ("quittance-ok", "quittance-orange", "quittance-form", "q-note", "q-worse", "aff-close", "aff-confirm", "aff-etat", "ap-suivi", "pay-un")
PAS_DE_SUIVI = {"PATH": os.environ.get("PATH", "/usr/bin:/bin")}


def lancer(extra=None):
    """Rend tous les écrans du scénario par le code de CE dépôt, dans un processus séparé, avec exactement les variables `extra` en plus d'un environnement vide. {nom: octets}"""
    parent = tempfile.mkdtemp(prefix="rendu-eteint-"); sortie = os.path.join(parent, "sortie")
    try:
        r = subprocess.run([sys.executable, "-I", SCENARIO, ROOT, sortie], env={**PAS_DE_SUIVI, **(extra or {})}, capture_output=True, text=True, cwd="/", timeout=600)
        assert r.returncode == 0, r.stdout[-500:] + r.stderr[-1500:]
        return {os.path.basename(f): open(f, "rb").read() for f in sorted(glob.glob(os.path.join(sortie, "*")))}
    finally: shutil.rmtree(parent, ignore_errors=True)


def reference():
    return {os.path.basename(f)[:-3]: gzip.open(f).read() for f in sorted(glob.glob(os.path.join(FIX, "avant", "*.gz")))}


# BILLING-AUTRES-NEGATIF (27.11.2026, voulu, sans rapport avec le suivi des paiements) : l'aide « montant négatif = remise » et la ligne « total HT après remise » de l'écran
# du brouillon. Chaque fragment NOUVEAU est ramené à son texte d'avant, à l'octet, avant la comparaison ; tout autre écart reste détecté (et un fragment absent fait échouer).
AUTRES_NEGATIF = (
    ('<input name="other_amount" type="number" step="0.01" value="0"><div class="hint">Un montant négatif est une remise (geste commercial). Le libellé est imprimé sur la facture.</div>',
     '<input name="other_amount" type="number" step="0.01" min="0" value="0">'),
    ("#tb-r-warning[hidden],.tb-recap tr[hidden]{display:none}#tb-r-warning{margin-top:6px}\n", ""),
    # BILL-RC52 (choix du propriétaire 28.11.2026) : la remise et le TOTAL HT après remise se lisent AVANT la TVA, comme sur le PDF (lignes cachées sans remise)
    ('</td></tr>\n<tr id="tb-r-rebate-row" hidden><td>Remise « AUTRES »</td><td id="tb-r-rebate"></td></tr>\n'
     '<tr id="tb-r-net-row" hidden><td>TOTAL HT après remise</td><td id="tb-r-net"></td></tr>\n<tr><td>TVA</td>', "</td></tr>\n<tr><td>TVA</td>"),
    ('<div class="hint" id="tb-r-error"></div>\n<div class="warnbox" id="tb-r-warning" role="alert" hidden></div></div>', '<div class="hint" id="tb-r-error"></div></div>'),
    ('<label for="tb-other-amount">Montant « AUTRES » HT (CHF)</label><input id="tb-other-amount" name="other_amount" type="number" step="0.01" value="0" aria-describedby="tb-other-hint">'
     '<div class="hint" id="tb-other-hint">Un montant négatif est une remise (geste commercial). Le libellé est imprimé sur la facture.</div></div>',
     '<label>Montant « AUTRES » HT (CHF)</label><input name="other_amount" type="number" min="0" step="0.01" value="0"></div>'),
    ("Imprimé dans les totaux, seulement si le montant n'est pas nul ; obligatoire pour une remise.", "Imprimé dans les totaux, et seulement si le montant est supérieur à 0."),
    ("set('tb-r-total',j.total);\nvar w=document.getElementById('tb-r-warning'),nr=document.getElementById('tb-r-net-row'),rr=document.getElementById('tb-r-rebate-row'),"
     "orow=document.getElementById('tb-r-other');if(w){w.hidden=!j.warning;w.textContent=j.warning?"
     "'Brouillon non enregistrable : '+j.warning+'.':''}if(nr){nr.hidden=!j.net_ht;set('tb-r-net',j.net_ht||'')}if(rr){rr.hidden=!j.net_ht;set('tb-r-rebate',j.net_ht?j.other:'')}"
     "if(orow)orow.parentNode.hidden=!!j.net_ht}", "set('tb-r-total',j.total)}"),
    ("« AUTRES » (ci-dessous) reste imprimé dans les totaux, sous la TVA ; une remise (montant négatif) s'imprime avant la TVA, suivie du TOTAL HT.</p>",
     "« AUTRES » (ci-dessous) reste imprimé dans les totaux, sous la TVA.</p>"))
PAGES_AUTRES_NEGATIF = {"09-brouillon-editeur.html": (1, 2, 3, 4, 5, 6, 7)}       # les écrans de l'accueil (01 à 06) ne portent que le 1er fragment


def sans_remise(nom, corps):
    """Le corps rendu, les fragments BILLING-AUTRES-NEGATIF ramenés à leur texte d'avant. Lève AssertionError si un fragment attendu manque (la neutralisation ne masque rien)."""
    attendus = PAGES_AUTRES_NEGATIF.get(nom, (0,) if 'name="other_amount"' in corps else ())
    for k in attendus:
        new, old = AUTRES_NEGATIF[k]
        if new not in corps: raise AssertionError("%s : fragment BILLING-AUTRES-NEGATIF n° %d absent" % (nom, k))
        corps = corps.replace(new, old)
    return corps


def coupe(page):
    """(feuille de style, corps) : tout ce qui précède / suit la première balise de fin de style."""
    t = page.decode("utf-8"); a, _, b = t.partition("</style>"); return a, b


def regles_ajoutees(avant, apres):
    """Lignes de style ajoutées entre deux feuilles ; échoue si une ligne a été retirée ou remplacée."""
    la, lb = avant.split("\n"), apres.split("\n"); ajout = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, la, lb, autojunk=False).get_opcodes():
        if tag == "equal": continue
        if tag != "insert": raise AssertionError("une règle de style a été retirée ou modifiée : %r -> %r" % (la[i1:i2][:3], lb[j1:j2][:3]))
        ajout += lb[j1:j2]
    return "\n".join(ajout)


class DrapeauEteintRendu(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ref = reference()
        cls.eteint = lancer()                                                           # variables absentes
        cls.zero = lancer({"AFFAIRES_PAIEMENTS_ENABLED": "0", "AFFAIRES_PAIEMENTS_LANCEMENT": "2026-11-20"})      # valeur qui n'allume pas, date de lancement posée : toujours éteint
        cls.allume = lancer({"AFFAIRES_PAIEMENTS_ENABLED": "1", "AFFAIRES_PAIEMENTS_LANCEMENT": "2026-11-20"})

    def test_le_jeu_de_reference_couvre_ce_qui_est_visible(self):
        noms = set(self.ref)
        for n in ("01-premiere-page.html", "03-mandats.html", "05-liste-des-factures.html", "09-brouillon-editeur.html", "20-pdf-facture-emise-ancienne.pdf.sha256"): self.assertIn(n, noms)
        premiere = self.ref["01-premiere-page.html"].decode("utf-8")
        for texte in ("Dépassement à examiner", "Réalisé &gt; commandé", "Position des mandats actifs", "Détail des mandats"): self.assertIn(texte, premiere)        # le scénario fait apparaître les messages rouge et orange
        self.assertNotIn("quittance", coupe(self.ref["01-premiere-page.html"])[1].lower())
        self.assertEqual(set(self.eteint), noms)                                                                                           # mêmes écrans, ni plus ni moins

    def ecarts(self, rendu):
        """Liste des différences avec le rendu d'avant le lot (vide = rien de visible n'a changé)."""
        out = []
        for nom, attendu in self.ref.items():
            obtenu = rendu[nom]
            if nom.endswith(".sha256") or nom.startswith("17-"):
                if obtenu != attendu: out.append("%s : différent" % nom)
                continue
            css_av, corps_av = coupe(attendu); css_ap, corps_ap = coupe(obtenu)
            try: corps_ap = sans_remise(nom, corps_ap)
            except AssertionError as e: out.append(str(e)); continue
            if corps_ap != corps_av: out.append("%s : le corps de la page a changé" % nom)
            try: ajout = regles_ajoutees(css_av, css_ap)
            except AssertionError as e: out.append("%s : %s" % (nom, e)); continue
            for tete in re.findall(r"([^{}]+)\{", re.sub(r"/\*.*?\*/", "", ajout, flags=re.S)):
                if not tete.strip().startswith("@media") and not any("." + c in tete for c in CLASSES_SUIVI): out.append("%s : règle ajoutée qui ne vise aucune classe du suivi : %r" % (nom, tete.strip()[:120]))
            for c in CLASSES_SUIVI:
                if re.search(r'class="[^"]*\b%s\b' % re.escape(c), corps_ap): out.append("%s : classe %s présente dans la page" % (nom, c))
        return out

    def test_variables_absentes(self):
        self.assertEqual(self.ecarts(self.eteint), [])

    def test_valeur_qui_n_allume_pas_et_date_de_lancement_posee(self):
        self.assertEqual(self.ecarts(self.zero), [])

    def test_les_pdf_sont_identiques_meme_drapeau_allume(self):
        """Une facture émise est figée : son PDF ne dépend pas du drapeau (empreinte égale à celle d'avant le lot, allumé comme éteint)."""
        for nom in (n for n in self.ref if n.endswith(".sha256")):
            self.assertEqual(self.allume[nom], self.ref[nom], nom)

    def test_temoin_drapeau_allume_la_comparaison_voit_la_difference(self):
        corps_av = coupe(self.ref["01-premiere-page.html"])[1]; corps_on = coupe(self.allume["01-premiere-page.html"])[1]
        self.assertNotEqual(corps_on, corps_av)
        self.assertIn("lienPaiements", corps_on); self.assertNotIn("lienPaiements", corps_av)
        self.assertRegex(corps_on, r'class="[^"]*\bquittance-orange\b')
        self.assertTrue(self.ecarts(self.allume), "la comparaison n'a vu aucune différence drapeau allumé : elle ne prouve rien")          # le même contrôle doit échouer drapeau allumé


class TransmissionAuConteneur(unittest.TestCase):
    """Même piège que la QR-facture : le service ne reçoit que les variables listées une à une dans le fichier compose. Une valeur écrite dans le fichier de secrets (.env) mais absente
    de cette liste n'arriverait jamais à l'application. Chaque fichier compose du dépôt doit donc transmettre les DEUX variables, avec une valeur vide par défaut (= éteint)."""
    FICHIERS = ("docker-compose.yml", os.path.join("procedure", "docker-compose.prod.yml"), os.path.join("procedure", "docker-compose.staging.yml"))

    def test_les_deux_variables_sont_transmises_et_vides_par_defaut(self):
        from app import affaires_paiements as ap
        for rel in self.FICHIERS:
            texte = open(os.path.join(ROOT, rel), encoding="utf-8").read()
            for var in (ap.FLAG, ap.LANCEMENT_VAR):
                lignes = [l for l in texte.splitlines() if l.strip().startswith(var + ":")]
                self.assertEqual(len(lignes), 1, "%s : %s doit figurer une seule fois" % (rel, var))
                self.assertRegex(lignes[0], r"^      %s: \$\{%s:-\}" % (var, var), rel)                  # 6 espaces (sous « environment: »), valeur par défaut vide
            self.assertEqual(texte.count("\n    environment:\n"), 1, rel)
            env = texte.split("\n    environment:\n", 1)[1].split("\n    volumes:", 1)[0]                  # les deux lignes sont bien DANS le bloc environment du service
            self.assertIn(ap.FLAG + ":", env, rel); self.assertIn(ap.LANCEMENT_VAR + ":", env, rel)

    def test_la_valeur_vide_de_la_variable_laisse_le_drapeau_eteint_et_sans_date(self):
        from unittest import mock
        from app import affaires_paiements as ap
        with mock.patch.dict(os.environ, {ap.FLAG: "", ap.LANCEMENT_VAR: ""}):
            self.assertFalse(ap.enabled()); self.assertIsNone(ap.launch_date())


if __name__ == "__main__":
    unittest.main()
