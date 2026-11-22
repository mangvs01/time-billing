"""BILL-AP-AFFICHAGE-1280 : deux défauts d'affichage du lot « affaires / paiements » vus à 1280 px.
  1. « Détail des mandats » : la case de confirmation du dépassement (rouge, puis grise) était rendue DANS la cellule étroite « Solde contractuel », rognée par la colonne « Actions »
     collée à droite. Drapeau allumé, elle est désormais sur sa propre ligne (<tr class="subrow q-row"><td colspan="12">), hors de toute cellule étroite.
  2. « Position des mandats actifs » : la boîte orange « Réalisé > commandé » ne prenait que la moitié de la largeur, à côté du nom du mandat.
Ce que ces tests prouvent : la STRUCTURE du rendu (où est rendue la case, quelles règles de style la visent). Ils ne prouvent pas l'aspect : voir les captures de docs/captures-affaires-paiements/rc50-affichage/.
Le drapeau éteint (rendu strictement identique) est gardé par tests/test_ap_drapeau_eteint_rendu.py ; un test de plus ci-dessous vérifie la cellule d'origine.
Lancer :  python -m unittest tests.test_ap_affichage_1280
"""
import os, re, unittest
from datetime import timedelta

import app.app as m
from app import affaires_paiements as ap
from tests.test_affaires_paiements import AP, TODAY, iso


def detail(html):
    """Le tableau « Détail des mandats » : {rangées <tr> sous forme de texte brut HTML}."""
    a = html.index('data-panel="mandates"><h2>Détail des mandats</h2>'); b = html.index("</table>", a)
    return re.findall(r"(?s)<tr\b.*?</tr>", html[a:b])


def cellules(tr): return re.findall(r"(?s)<td\b[^>]*>.*?</td>", tr)


class Base(AP):
    def depassement(self, nom):
        """Mandat à 3 j commandés, 5 j facturés et émis : solde contractuel négatif (message rouge)."""
        pid = self.mandate(name=nom, start="2019-01-01", months="200", ordered="3")
        d = iso(TODAY - timedelta(days=3)); iid = self.draft(pid, d, d, 5, invoice_date=d)[0]; self.issue(iid); return pid

    def mandats(self, q="?tab=mandates"): return self.home(q)

    def rangee(self, html, pid_nom):
        rows = detail(html); i = next(i for i, r in enumerate(rows) if pid_nom in r and "q-cell" not in r); return rows, i


class CaseDeConfirmationDuDetail(Base):
    def test_rouge_hors_de_la_cellule_etroite_sur_sa_propre_ligne(self):
        pid = self.depassement("Mandat dépassé 1280")
        rows, i = self.rangee(self.mandats(), "Mandat dépassé 1280")
        principale = rows[i]
        self.assertNotIn("data-quittance", principale); self.assertNotIn("quittance-form", principale); self.assertNotIn("Confirmer le dépassement", principale)   # plus rien dans les cellules étroites
        self.assertNotIn("Dépassement à examiner", principale)
        self.assertEqual(len(cellules(principale)), 12)                      # les 12 colonnes habituelles, « Actions » toujours là
        self.assertIn("Saisies", principale); self.assertIn("Modifier", principale); self.assertIn("Clôturer l'affaire", principale)
        sous = rows[i + 1]                                                   # la ligne juste dessous
        self.assertRegex(sous, r'^<tr class="subrow q-row"><td colspan="12" class="q-cell">')
        self.assertEqual(len(cellules(sous)), 1)                             # une seule cellule, sur toute la largeur
        self.assertIn('data-quittance="red"', sous); self.assertIn(f'data-key="po_solde:{pid}"', sous)
        self.assertIn("Dépassement à examiner", sous); self.assertIn("Confirmer le dépassement", sous); self.assertIn('action="/quittance/confirmer"', sous)
        self.assertIn('name="reason"', sous)                                 # le motif reste saisissable depuis le tableau

    def test_gris_apres_confirmation_et_annulation_possible_depuis_le_tableau(self):
        pid = self.depassement("Mandat confirmé 1280")
        self.assertEqual(self.c.post("/quittance/confirmer", data={"key": f"po_solde:{pid}", "reason": "accord signé (fictif)", "next": "/?tab=mandates"}).status_code, 302)
        rows, i = self.rangee(self.mandats(), "Mandat confirmé 1280")
        self.assertNotIn("data-quittance", rows[i]); sous = rows[i + 1]
        self.assertIn("q-cell", sous); self.assertIn('data-quittance="confirmed"', sous); self.assertNotIn('data-quittance="red"', sous)
        self.assertIn("accord signé (fictif)", sous); self.assertIn("Annuler la confirmation", sous); self.assertIn('action="/quittance/annuler"', sous)

    def test_pas_de_ligne_de_confirmation_sans_depassement_ni_sans_po(self):
        ok = self.mandate(name="Mandat sans dépassement 1280", start="2019-01-01", months="200", ordered="900")
        sans_po = self.mandate(name="Mandat sans PO 1280", start="2019-01-01", months="200", ordered="")
        html = self.mandats(); rows = detail(html)
        self.assertTrue(any("Mandat sans dépassement 1280" in r for r in rows))              # le mandat est bien dans le tableau
        self.assertEqual(sum("q-row" in r for r in rows), 0, "aucune ligne de confirmation : personne n'est en dépassement")
        i = next(i for i, r in enumerate(rows) if "Mandat sans PO 1280" in r); self.assertIn("sans PO : aucun solde", rows[i])

    def test_une_ligne_par_mandat_en_depassement_et_dans_le_bon_ordre(self):
        a = self.depassement("Mandat A dépassé"); b = self.depassement("Mandat B dépassé")
        rows = detail(self.mandats()); idx = [i for i, r in enumerate(rows) if "q-row" in r]
        self.assertEqual(len(idx), 2)
        for i in idx:                                                         # chaque ligne de confirmation suit immédiatement la ligne de SON mandat
            nom = "Mandat A dépassé" if f'po_solde:{a}"' in rows[i] else "Mandat B dépassé"
            self.assertIn(nom, rows[i - 1]); self.assertNotIn("q-row", rows[i - 1])

    def test_la_colonne_collee_a_droite_ne_vise_pas_la_ligne_de_confirmation(self):
        css = self.mandats()
        self.assertIn(".p-detail.ap-suivi table.cards td.q-cell:last-child{position:static;right:auto;min-width:0;max-width:none", css)      # sinon la cellule pleine largeur serait collée à droite, large de 240 à 280 px
        self.assertRegex(css, r"\.p-detail\.ap-suivi table\.cards tr\.q-row td\.q-cell\{[^}]*padding:")
        self.assertIn(".p-detail.ap-suivi table.cards .q-wrap{position:sticky;left:0", css)   # reste visible même si le tableau défile horizontalement


class BoiteOrangeDePosition(Base):
    def realise(self, nom, jours=5):
        pid = self.mandate(name=nom, start="2019-01-01", months="200", ordered="3")
        self.sqlw("INSERT INTO entries(work_date,project_id,hours) VALUES(?,?,?)", (iso(TODAY - timedelta(days=2)), pid, jours * 8)); return pid

    def entete(self, html, pid):
        a = html.index(f'id="mandat-{pid}"'); b = html.index('<div class="bal-bar', a) if '<div class="bal-bar' in html[a:] else a + 3000
        return html[a:b]

    def test_la_boite_orange_est_un_enfant_direct_de_l_entete_et_prend_la_largeur(self):
        pid = self.realise("Mandat orange 1280"); h = self.mandats(); bloc = self.entete(h, pid)
        self.assertRegex(bloc, r'<div class="bal-h"><b><a [^>]*>Mandat orange 1280</a></b><small>[^<]*</small><div class="quittance-orange" data-quittance="orange"')   # sœur du nom, pas dans une cellule
        self.assertIn(".bal-h>.quittance-orange,.bal-h>.quittance-ok{flex:0 0 100%", h)       # règle : toute la largeur de la ligne, donc sous le nom
        self.assertNotRegex(h, r"\.bal-h>\.quittance-orange[^}]*max-width:\s*\d+px")          # pas de plafond en pixels qui la rendrait étroite

    def test_confirmee_elle_garde_la_meme_place(self):
        pid = self.realise("Mandat orange confirmé 1280")
        self.c.post("/quittance/confirmer", data={"key": f"realise_depasse:{pid}", "reason": "avenant (fictif)", "next": "/?tab=mandates"})
        h = self.mandats(); bloc = self.entete(h, pid)
        self.assertRegex(bloc, r'<div class="bal-h"><b>.*?</b><small>[^<]*</small><div class="quittance-ok" data-quittance="confirmed"')   # même position, même règle (.bal-h>.quittance-ok)
        self.assertIn("avenant (fictif)", bloc); self.assertIn("Annuler la confirmation", bloc)

    def test_la_boite_rouge_de_la_position_n_a_pas_change(self):
        pid = self.depassement("Mandat rouge position 1280"); h = self.mandats(); a = h.index(f'id="mandat-{pid}"')
        rouge = h[a:a + 4000]; self.assertIn('<div class="warnbox" data-quittance="red"', rouge); self.assertNotIn("q-row", rouge)

    def test_la_carte_de_la_premiere_page_garde_sa_regle(self):
        self.assertIn(".ringcard.over>.quittance-orange,.ringcard.over>.quittance-ok{grid-column:1/-1", self.home())


class DrapeauEteintCellule(Base):
    FLAG = False

    def test_la_cellule_d_origine_est_intacte_et_il_n_y_a_pas_de_ligne_supplementaire(self):
        os.environ.pop(ap.FLAG, None)
        pid = self.mandate(name="Mandat éteint 1280", start="2019-01-01", months="200", ordered="3")
        d = iso(TODAY - timedelta(days=3)); iid = self.draft(pid, d, d, 5, invoice_date=d)[0]; self.issue(iid)
        h = self.mandats(); rows = detail(h); i = next(i for i, r in enumerate(rows) if "Mandat éteint 1280" in r)
        self.assertIn('<br><span class="warnbox" role="status"><strong>Dépassement à examiner</strong></span></td>', rows[i])          # exactement le rendu d'avant
        self.assertEqual(sum("q-row" in r or "q-cell" in r or "q-wrap" in r for r in rows), 0)
        self.assertNotIn("data-quittance", h); self.assertNotIn("quittance-form", h.split("</style>", 1)[1])


if __name__ == "__main__":
    unittest.main()
