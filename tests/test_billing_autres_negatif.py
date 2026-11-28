"""BILLING-AUTRES-NEGATIF (demande du propriétaire, 27.11.2026) : un montant « AUTRES » NÉGATIF est une remise (geste commercial) accordée sur la facture même.
Exemple du propriétaire : 22 j × 650,00 = 14 300,00 CHF, « AUTRES » −1 300,00 « 2 days offered » soumis à TVA → 13 000,00 CHF HT après remise.

Jeux FICTIFS, sur une base jetable créée par init() dans un dossier temporaire (classe Option de test_qr_bill_option). Lancer :
  /root/venvs/rc25-test-venv/bin/python -I outils/run_tests_isolated.py tests.test_billing_autres_negatif
"""
import csv, html, io, os, re, sqlite3, zipfile
from decimal import Decimal as D

import app.app as m
from app import billing_rules as rules, credit_lines, credit_service, forecast, gsheet_export, invoice_service, pdf_layout, qr_bill, relance_pdf, schema_checks
from app.billing_rules import local_today
from tests.test_functional import pdf_text
from tests.test_qr_bill_option import Option, STRUCT_CLIENT, CLIENT_COLS

PERIOD = ("2026-09-01", "2026-09-30")
TODAY = local_today().isoformat()


def flat(s): return " ".join(html.unescape(s).replace(" ", " ").replace("\xa0", " ").split())
def text_of(page): return flat(re.sub(r"<script.*?</script>|<style.*?</style>|<[^>]+>", " ", page, flags=re.S))


class Remise(Option):
    """Mandat à 650 CHF/j, 22 j travaillés en septembre 2026 ; brouillons créés par l'écran (POST /invoice) comme l'utilisateur."""
    N = 0

    def mandat(self, vat="8.1", rate="650"):
        Remise.N += 1; name = f"Mandat Remise {Remise.N}"
        pid = self.mandate(name=name, vat=vat, rate=rate, ordered="60")
        self.sqlw("UPDATE projects SET client='Client SA', client_legal_name='Client SA' WHERE id=?", (pid,))
        return pid

    def brouillon(self, pid=None, qty=22, other="-1300", label="2 days offered", mode="soumis", vat="8.1", **kw):
        pid = pid or self.mandat(vat=vat)
        iid, fl = self.draft(pid, *PERIOD, qty, other_amount=other, other_label=label, other_vat_mode=mode, **kw)
        return pid, iid, " ".join(fl)

    def created(self, fl): return "Brouillon créé" in fl

    def emettre(self, iid):
        self.flashes(); r = self.issue(iid); fl = " ".join(self.flashes())
        self.assertEqual(self.scalar("SELECT status FROM invoices WHERE id=?", (iid,)), "issued", fl)
        return r

    def amounts(self, iid):
        c = m.db()
        try: return rules.invoice_amounts_full(c, c.execute("SELECT * FROM invoices WHERE id=?", (iid,)).fetchone())
        finally: c.close()

    def header(self, iid, frozen=False):
        c = m.db()
        try: return invoice_service.frozen_header(c, iid) if frozen else invoice_service.live_data(c, iid)[0]
        finally: c.close()

    def save(self, iid, **fields):
        i = dict(self.sql("SELECT * FROM invoices WHERE id=?", (iid,))[0])
        data = {"period_from": i["period_from"], "period_to": i["period_to"], "qty": str(i["qty"]), "unit": i["unit"], "rounding": i["rounding"] or "exact",
                "rounding_step": str(i["rounding_step"] or 0.25), "vat": str(i["vat"]), "description": i["description"] or "", "other_amount": str(i["other_amount"] or 0),
                "other_label": i["other_label"] or "", "other_vat_mode": i["other_vat_mode"] or "hors_tva", "invoice_date": i["invoice_date"] or "", "note": i["note"] or "",
                "revision": str(i["revision"])}
        data.update(fields); self.flashes()
        r = self.c.post(f"/invoice/{iid}/edit", data=data)
        return " ".join(self.flashes()) + " " + (flat(r.get_data(as_text=True)) if r.status_code == 200 else "")


# --- 1. saisie -------------------------------------------------------------------------------------------------------------------------------------------
class Saisie(Remise):
    def test_remise_valide_point_ou_virgule_est_enregistree(self):
        _, iid, fl = self.brouillon(other="-1300")
        self.assertTrue(self.created(fl), fl); self.assertEqual(self.scalar("SELECT other_amount FROM invoices WHERE id=?", (iid,)), -1300.0)
        _, iid2, fl = self.brouillon(other="-1300,50")
        self.assertTrue(self.created(fl), fl); self.assertEqual(self.scalar("SELECT other_amount FROM invoices WHERE id=?", (iid2,)), -1300.5)
        _, iid3, fl = self.brouillon(other="-0.05")
        self.assertTrue(self.created(fl), fl); self.assertEqual(self.scalar("SELECT other_amount FROM invoices WHERE id=?", (iid3,)), -0.05)

    def test_un_seul_signe_moins_les_autres_ecritures_sont_refusees_en_clair(self):
        pid = self.mandat()
        for v in ("(1300)", "−1300", "–1300", "1300-", "- 1300", "--1300", "-1 300"):
            n0 = self.scalar("SELECT COUNT(*) FROM invoices")
            _, _, fl = self.brouillon(pid=pid, other=v)
            self.assertIn("non créé", fl, v); self.assertEqual(self.scalar("SELECT COUNT(*) FROM invoices"), n0, v)
        _, _, fl = self.brouillon(pid=pid, other="(1300)")
        self.assertIn("un seul signe moins devant le nombre", fl)

    def test_l_ancien_message_de_refus_a_disparu(self):
        _, iid, fl = self.brouillon()
        self.assertNotIn("ne peut pas être négatif", fl)
        page = text_of(self.page(f"/invoice/{iid}/edit"))
        self.assertNotIn("ne peut pas être négatif", page); self.assertNotIn("Totaux non calculés", page)
        self.assertIn("Un montant négatif est une remise (geste commercial). Le libellé est imprimé sur la facture.", page)
        self.assertIn("Un montant négatif est une remise (geste commercial). Le libellé est imprimé sur la facture.", flat(self.page("/?tab=billing")))

    def test_champ_sans_minimum_pour_le_clavier_mobile(self):
        _, iid, _ = self.brouillon()
        page = self.page(f"/invoice/{iid}/edit")
        tag = page[page.index('id="tb-other-amount"'):]; tag = tag[:tag.index(">")]
        self.assertNotIn("min=", tag); self.assertIn('type="number"', tag); self.assertIn('step="0.01"', tag)
        idx = self.page("/?tab=billing"); tag = idx[idx.index('name="other_amount"'):]; tag = tag[:tag.index(">")]
        self.assertNotIn("min=", tag)

    def test_remise_sans_libelle_refusee(self):
        _, _, fl = self.brouillon(label="")
        self.assertIn("non créé", fl); self.assertIn("doit avoir un libellé", fl)

    def test_libelle_trop_long_pour_la_ligne_des_totaux_refuse(self):
        _, _, fl = self.brouillon(label="Remise exceptionnelle accordée pour deux jours offerts au client")
        self.assertIn("non créé", fl); self.assertIn("trop long pour la ligne des totaux", fl)


# --- 2. bornes : remise trop grande, total nul ----------------------------------------------------------------------------------------------------------
class Bornes(Remise):
    def test_remise_plus_grande_que_la_prestation_refusee(self):
        _, _, fl = self.brouillon(other="-14300.01")
        self.assertIn("non créé", fl); self.assertIn("dépasse le montant de la prestation et des lignes manuelles", fl)

    def test_total_nul_refuse_avec_message_simple(self):
        for mode in ("soumis", "hors_tva"):
            _, _, fl = self.brouillon(other="-14300", mode=mode)
            self.assertIn("non créé", fl, mode); self.assertIn("le total de la facture serait nul ou négatif", fl, mode)
            self.assertIn("une facture doit être d'un montant positif", fl, mode)

    def test_remise_juste_sous_le_total_acceptee(self):
        _, iid, fl = self.brouillon(other="-14299.95", mode="soumis")
        self.assertTrue(self.created(fl), fl)
        a = self.amounts(iid); self.assertEqual((a["subtotal"] + a["other"], a["tva"], a["ttc"]), (D("0.05"), D("0.00"), D("0.05")))

    def test_remise_soumise_bornee_a_la_base_tva(self):
        """Une ligne manuelle hors TVA de 1 000 : la remise hors TVA peut aller jusqu'au sous-total, la remise soumise seulement jusqu'à la base TVA (14 300)."""
        pid, iid, fl = self.brouillon(other="0", label="")
        self.assertTrue(self.created(fl), fl)
        rows = {"line_id": "", "line_uid": "u1", "line_description": "Forfait hors TVA", "line_qty": "1", "line_unit": "flat", "line_rate": "1000", "line_vat_mode": "hors_tva"}
        out = self.save(iid, **rows, other_amount="-14500", other_label="Remise", other_vat_mode="soumis")
        self.assertIn("non modifié", out); self.assertIn("dépasse la base TVA qu'elle réduit", out)
        out = self.save(iid, **rows, other_amount="-14500", other_label="Remise", other_vat_mode="hors_tva")
        self.assertIn("Brouillon modifié", out)
        a = self.amounts(iid); self.assertEqual((a["subtotal"], a["tva"], a["ttc"]), (D("15300.00"), D("1158.30"), D("1958.30")))

    def test_emission_refuse_un_total_nul_meme_force_en_base(self):
        _, iid, fl = self.brouillon()
        self.sqlw("UPDATE invoices SET other_amount=-14300 WHERE id=?", (iid,))      # brouillon d'avant une suppression de ligne, ou forgé
        ck = self.checks(iid)[16]; self.assertEqual(ck["status"], "fail"); self.assertIn("nul ou négatif", ck["detail"])
        self.flashes(); self.issue(iid)
        self.assertEqual(self.scalar("SELECT status FROM invoices WHERE id=?", (iid,)), "draft")
        self.assertTrue(any("nul ou négatif" in f for f in self.flashes()))

    def test_ecran_brouillon_signale_le_total_nul_sans_enregistrer(self):
        _, iid, _ = self.brouillon()
        before = self.sql("SELECT * FROM invoices WHERE id=?", (iid,))[0]
        out = self.save(iid, other_amount="-14300")
        self.assertIn("Brouillon non modifié", out); self.assertIn("le total de la facture serait nul ou négatif", out)
        self.assertIn("Brouillon non enregistrable", out)                        # l'aperçu des totaux le dit aussi, sous les totaux
        self.assertEqual(tuple(self.sql("SELECT * FROM invoices WHERE id=?", (iid,))[0]), tuple(before))


# --- 3. TVA, arrondis -----------------------------------------------------------------------------------------------------------------------------------
class Tva(Remise):
    CAS = {  # taux, traitement → (TVA, TTC) sur 22 × 650 − 1 300, calculés à la main dans le compte rendu
        ("8.1", "soumis"): ("1053.00", "14053.00"), ("8.1", "hors_tva"): ("1158.30", "14158.30"),
        ("2.6", "soumis"): ("338.00", "13338.00"), ("2.6", "hors_tva"): ("371.80", "13371.80"),
        ("3.8", "soumis"): ("494.00", "13494.00"), ("3.8", "hors_tva"): ("543.40", "13543.40"),
        ("0", "soumis"): ("0.00", "13000.00"), ("0", "hors_tva"): ("0.00", "13000.00")}

    def test_regle_de_calcul_tous_les_taux(self):
        for (vat, mode), (tva, ttc) in self.CAS.items():
            a = rules.amounts(22, 650, vat, -1300, mode)
            self.assertEqual((a["ht"], a["other"], a["subtotal"] + a["other"], a["tva"], a["ttc"]), (D("14300.00"), D("-1300.00"), D("13000.00"), D(tva), D(ttc)), (vat, mode))
            self.assertIsNone(rules.rebate_problem(a, mode))

    def test_brouillon_puis_emission_exemple_du_proprietaire(self):
        for (vat, mode) in (("8.1", "soumis"), ("8.1", "hors_tva"), ("0", "soumis")):
            _, iid, fl = self.brouillon(vat=vat, mode=mode)
            self.assertTrue(self.created(fl), fl)
            self.emettre(iid)
            a = self.amounts(iid); tva, ttc = self.CAS[(vat, mode)]
            self.assertEqual((a["tva"], a["ttc"]), (D(tva), D(ttc)), (vat, mode))
            h = self.header(iid, frozen=True); self.assertEqual(D(str(h["amounts"]["ttc"])), D(ttc))

    def test_decimales_exactes_et_arrondi_au_centime_demi_superieur(self):
        a = rules.amounts(22, 650, "8.1", -1300.33, "soumis")       # base 12 999,67 × 8,1 % = 1 052,97327 → 1 052,97
        self.assertEqual((a["tva"], a["ttc"]), (D("1052.97"), D("14052.64")))
        a = rules.amounts(22, 650, "10", -1299.95, "soumis")        # base 13 000,05 × 10 % = 1 300,005 → 1 300,01 (demi au-dessus)
        self.assertEqual((a["tva"], a["ttc"]), (D("1300.01"), D("14300.06")))
        a = rules.amounts(1, 650, "8.1", -0.05, "soumis")          # 649,95 × 8,1 % = 52,64595 → 52,65
        self.assertEqual((a["tva"], a["ttc"]), (D("52.65"), D("702.60")))
        for x in (a["tva"], a["ttc"], a["other"]): self.assertIsInstance(x, D)

    def test_pas_d_arrondi_a_cinq_centimes_le_total_reste_au_centime(self):
        """L'application n'arrondit aucun total à 5 centimes (ni avant ni après) : la remise ne change rien à cela ; PDF, QR et suivi portent le total au centime."""
        _, iid, fl = self.brouillon(other="-1300.33")
        self.assertTrue(self.created(fl), fl)
        self.assertEqual(self.amounts(iid)["ttc"], D("14052.64"))
        self.assertIn("14 052,64 CHF", pdf_text(self.pdf(iid)))


# --- 4. PDF et totaux imprimés -----------------------------------------------------------------------------------------------------------------------------
def totaux_pdf(data, n):
    """Les n premières paires (libellé, montant) des totaux de la page 1, dans l'ordre d'impression (le texte du PDF suit l'ordre de dessin)."""
    t = pdf_text(data).split("\n"); k = t.index("SOUS-TOTAL")
    return [(t[k + 2 * j], t[k + 2 * j + 1]) for j in range(n)]


class Pdf(Remise):
    """BILL-RC52, choix du propriétaire (28.11.2026, 08:50) : la remise s'imprime AVANT la TVA, suivie d'une ligne « TOTAL HT », pour que la base de la TVA se lise."""
    SOUMIS = [("SOUS-TOTAL", "14 300,00 CHF"), ("2 days offered", "-1 300,00 CHF"), ("TOTAL HT", "13 000,00 CHF"), ("TAUX TVA", "8,10%"), ("TVA", "1 053,00 CHF"),
              ("TOTAL", "14 053,00 CHF")]
    # remise HORS TVA : même place, libellé suivi de « (hors TVA) » ; la TVA reste calculée sur le SOUS-TOTAL (14 300,00 × 8,1 % = 1 158,30), pas sur le TOTAL HT
    HORS_TVA = [("SOUS-TOTAL", "14 300,00 CHF"), ("2 days offered (hors TVA)", "-1 300,00 CHF"), ("TOTAL HT", "13 000,00 CHF"), ("TAUX TVA", "8,10%"),
                ("TVA", "1 158,30 CHF"), ("TOTAL", "14 158,30 CHF")]

    def test_remise_soumise_imprimee_avant_la_tva_avec_total_ht(self):
        _, iid, _ = self.brouillon()
        self.assertEqual(totaux_pdf(self.pdf(iid), 6), self.SOUMIS)               # brouillon
        self.emettre(iid)
        self.assertEqual(totaux_pdf(self.pdf(iid), 6), self.SOUMIS)               # facture émise
        self.assertNotIn("AUTRES", pdf_text(self.pdf(iid)))                        # la ligne « AUTRES » n'est plus imprimée sous la TVA

    def test_remise_hors_tva_meme_place_tva_sur_le_sous_total(self):
        _, iid, _ = self.brouillon(mode="hors_tva")
        self.emettre(iid)
        self.assertEqual(totaux_pdf(self.pdf(iid), 6), self.HORS_TVA)

    def test_remise_avec_ligne_manuelle_total_ht(self):
        """Lignes manuelles : le SOUS-TOTAL les comprend, le TOTAL HT aussi (prestation 14 300 + ligne 200 − remise 1 300 = 13 200)."""
        pid, iid, fl = self.brouillon(other="0", label="")
        rows = {"line_id": "", "line_uid": "u1", "line_description": "Forfait", "line_qty": "1", "line_unit": "flat", "line_rate": "200", "line_vat_mode": "soumis"}
        self.assertIn("Brouillon modifié", self.save(iid, **rows, other_amount="-1300", other_label="2 days offered", other_vat_mode="soumis"))
        self.assertEqual(totaux_pdf(self.pdf(iid), 6),
                         [("SOUS-TOTAL", "14 500,00 CHF"), ("2 days offered", "-1 300,00 CHF"), ("TOTAL HT", "13 200,00 CHF"), ("TAUX TVA", "8,10%"),
                          ("TVA", "1 069,20 CHF"), ("TOTAL", "14 269,20 CHF")])

    def test_sans_remise_et_autres_positif_ordre_d_avant(self):
        _, iid, fl = self.brouillon(other="120", label="Frais", mode="hors_tva"); self.assertTrue(self.created(fl), fl)
        self.assertEqual(totaux_pdf(self.pdf(iid), 5), [("SOUS-TOTAL", "14 300,00 CHF"), ("TAUX TVA", "8,10%"), ("TVA", "1 158,30 CHF"),
                                                        ("AUTRES — Frais (hors TVA)", "120,00 CHF"), ("TOTAL", "15 578,30 CHF")])
        _, iid, fl = self.brouillon(other="0", label=""); self.assertTrue(self.created(fl), fl)
        self.assertEqual(totaux_pdf(self.pdf(iid), 5), [("SOUS-TOTAL", "14 300,00 CHF"), ("TAUX TVA", "8,10%"), ("TVA", "1 158,30 CHF"), ("AUTRES", "- CHF"),
                                                        ("TOTAL", "15 458,30 CHF")])

    def test_regle_des_totaux_sans_remise_identique_a_rc51(self):
        h = {"vat": 8.1, "other_label": "Frais", "other_vat_mode": "soumis"}
        for other in ("0", "120"):
            a = rules.amounts(22, 650, "8.1", other, "soumis"); sub = a["ht"] + a["lines_ht"]
            old = [("SOUS-TOTAL", pdf_layout.money(sub)), ("TAUX TVA", pdf_layout.num(8.1) + "%"), ("TVA", pdf_layout.money(a["tva"], True)),
                   (pdf_layout.other_label(h, a["other"]), pdf_layout.money(a["other"], True)), ("TOTAL", pdf_layout.money(a["ttc"]))]
            self.assertEqual(pdf_layout.invoice_totals(h, a, sub), old, other)

    def test_montant_nul_rien_de_change_autres_seul(self):
        _, iid, fl = self.brouillon(other="0", label="")
        self.assertTrue(self.created(fl), fl)
        t = pdf_text(self.pdf(iid)); self.assertIn("AUTRES", t); self.assertNotIn("AUTRES —", t); self.assertIn("- CHF", t)

    def test_page_un_tient_avec_la_remise(self):
        _, iid, _ = self.brouillon()
        self.assertLessEqual(pdf_layout.first_page_bottom(self.header(iid)), pdf_layout.PAGE_ONE_LIMIT)
        self.assertEqual(self.checks(iid)[11]["status"], "ok")

    def test_facture_emise_jamais_modifiee(self):
        _, iid, _ = self.brouillon(); self.emettre(iid)
        pdf, row = self.pdf(iid), tuple(self.sql("SELECT * FROM invoices WHERE id=?", (iid,))[0])
        self.flashes(); self.save(iid, other_amount="-100")
        self.assertEqual((self.pdf(iid), tuple(self.sql("SELECT * FROM invoices WHERE id=?", (iid,))[0])), (pdf, row))


# --- 5. contrôles d'émission (invoice_checks) : un test par règle du contrôle 16 -------------------------------------------------------------------------
class Controles(Remise):
    def test_16_absent_sans_remise_la_liste_reste_celle_d_avant(self):
        _, a, _ = self.brouillon(other="0", label="")
        _, b, _ = self.brouillon(other="120", label="Frais", mode="hors_tva")
        self.assertNotIn(16, self.checks(a)); self.assertNotIn(16, self.checks(b))
        self.assertEqual(sorted(self.checks(a)), sorted(self.checks(b)))

    def test_16_ok_remise_complete(self):
        _, iid, _ = self.brouillon()
        ck = self.checks(iid)[16]
        self.assertEqual(ck["status"], "ok", ck); self.assertIn("2 days offered", ck["detail"]); self.assertIn("soumise à TVA", ck["detail"])
        self.assertIn("13 000,00", flat(ck["detail"])); self.assertIn("14 053,00", flat(ck["detail"]))

    def test_16_libelle_obligatoire(self):
        _, iid, _ = self.brouillon(); self.sqlw("UPDATE invoices SET other_label='' WHERE id=?", (iid,))
        ck = self.checks(iid)[16]; self.assertEqual(ck["status"], "fail"); self.assertIn("remise sans libellé", ck["detail"])

    def test_16_remise_plus_grande_que_ce_qu_elle_reduit(self):
        _, iid, _ = self.brouillon(); self.sqlw("UPDATE invoices SET other_amount=-20000 WHERE id=?", (iid,))
        ck = self.checks(iid)[16]; self.assertEqual(ck["status"], "fail"); self.assertIn("dépasse le montant de la prestation", ck["detail"])

    def test_16_total_positif(self):
        _, iid, _ = self.brouillon(); self.sqlw("UPDATE invoices SET other_amount=-14300 WHERE id=?", (iid,))
        ck = self.checks(iid)[16]; self.assertEqual(ck["status"], "fail"); self.assertIn("nul ou négatif", ck["detail"])

    def test_11_libelle_qui_deborde_sur_le_montant_negatif(self):
        _, iid, _ = self.brouillon()
        self.sqlw("UPDATE invoices SET other_label=? WHERE id=?", ("Remise exceptionnelle accordée pour deux jours offerts au client", iid))
        ck = self.checks(iid)[11]; self.assertEqual(ck["status"], "fail"); self.assertIn("libellé « autres » trop long", ck["detail"])

    def test_4_tva_recalculee_avec_la_remise(self):
        for mode in ("soumis", "hors_tva"):
            _, iid, _ = self.brouillon(mode=mode)
            self.assertEqual(self.checks(iid)[4]["status"], "ok", mode)

    def test_16_non_derogeable(self):
        _, iid, _ = self.brouillon(); self.sqlw("UPDATE invoices SET other_label='' WHERE id=?", (iid,))
        self.flashes(); self.c.post(f"/issue/{iid}", data={"reliquat_treatment": "reporte", "derogation_16": "motif écrit"})
        self.assertEqual(self.scalar("SELECT status FROM invoices WHERE id=?", (iid,)), "draft")


# --- 6. interface : aperçu des totaux ---------------------------------------------------------------------------------------------------------------------
class Apercu(Remise):
    def preview(self, iid, **kw):
        data = {"period_from": PERIOD[0], "period_to": PERIOD[1], "qty": "22", "unit": "day", "other_amount": "-1300", "other_label": "2 days offered", "other_vat_mode": "soumis"}
        data.update(kw)
        return self.c.post(f"/invoice/{iid}/preview", data=data).get_json()

    def test_apercu_recalcule_avec_la_remise(self):
        _, iid, _ = self.brouillon(other="0", label="")
        j = self.preview(iid)
        self.assertTrue(j["ok"]); self.assertEqual(j["warning"], "")
        self.assertEqual([flat(j[k]) for k in ("service", "subtotal", "vat", "other", "total", "net_ht")],
                         ["14 300,00 CHF", "14 300,00 CHF", "1 053,00 CHF", "−1 300,00 CHF", "14 053,00 CHF", "13 000,00 CHF"])

    def test_apercu_dit_le_total_nul_en_clair(self):
        _, iid, _ = self.brouillon(other="0", label="")
        j = self.preview(iid, other_amount="-14300")
        self.assertTrue(j["ok"]); self.assertIn("le total de la facture serait nul ou négatif", j["warning"])
        j = self.preview(iid, other_amount="(1300)")
        self.assertFalse(j["ok"]); self.assertIn("un seul signe moins", j["error"])

    def test_apercu_sans_remise_inchange(self):
        _, iid, _ = self.brouillon(other="0", label="")
        j = self.preview(iid, other_amount="120", other_label="Frais", other_vat_mode="hors_tva")
        self.assertEqual((j["warning"], j["net_ht"], flat(j["total"])), ("", "", "15 578,30 CHF"))

    def test_ecran_brouillon_montre_le_total_apres_remise(self):
        _, iid, _ = self.brouillon()
        page = text_of(self.page(f"/invoice/{iid}/edit"))
        # BILL-RC52 : même ordre que le PDF, la remise et le TOTAL HT avant la TVA ; la ligne « AUTRES » sous la TVA est cachée
        self.assertIn("SOUS-TOTAL (prestation + lignes manuelles) 14 300,00 CHF Remise « AUTRES » −1 300,00 CHF TOTAL HT après remise 13 000,00 CHF TVA 1 053,00 CHF", page)
        self.assertIn("TOTAL TTC 14 053,00 CHF", page)
        raw = self.page(f"/invoice/{iid}/edit"); self.assertIn('<tr hidden><td>AUTRES</td>', raw); self.assertNotIn('id="tb-r-rebate-row" hidden', raw)
        _, iid2, _ = self.brouillon(other="0", label="")
        raw = self.page(f"/invoice/{iid2}/edit"); self.assertIn('id="tb-r-net-row" hidden', raw); self.assertIn('id="tb-r-warning" role="alert" hidden', raw)
        self.assertIn('id="tb-r-rebate-row" hidden', raw); self.assertIn('<tr><td>AUTRES</td>', raw)

    def test_liste_et_ecran_d_emission(self):
        _, iid, _ = self.brouillon()
        arch = flat(self.page("/?tab=archive")); self.assertIn("remise « AUTRES » −1 300,00 CHF, HT après remise 13 000,00 CHF (soumis à TVA)", arch)
        conf = flat(self.page(f"/issue/{iid}")); self.assertIn("Remise « AUTRES » −1 300,00 CHF (HT après remise 13 000,00 CHF) (soumis à TVA)", conf)
        self.assertIn("Total 14 053,00 CHF", conf)


# --- 7. QR-facture, paiements, rappels ---------------------------------------------------------------------------------------------------------------------
class QrPaiements(Remise):
    def setUp(self):
        super().setUp(); os.environ["QR_BILL_ENABLED"] = "1"
        for k, v in {"issuer_street": "Rue du Lac", "issuer_house_num": "1", "issuer_pcode": "1800", "issuer_city": "Vevey", "issuer_country": "CH"}.items():
            self.sqlw("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))

    def qr_draft(self, **kw):
        pid = self.mandat()
        self.sqlw("UPDATE projects SET " + ",".join(f"{k}=?" for k in CLIENT_COLS) + ",client_addr_verified=1 WHERE id=?", (*STRUCT_CLIENT.values(), pid))
        _, iid, fl = self.brouillon(pid=pid, **kw); self.assertTrue(self.created(fl), fl)
        self.c.post(f"/invoice/{iid}/qr-bill", data={"qr_bill": "1"})
        return iid

    def test_qr_montant_total_apres_remise(self):
        iid = self.qr_draft()
        self.assertEqual(self.checks(iid)[15]["status"], "ok")
        self.emettre(iid)
        bill, why = qr_bill.assess(self.header(iid, frozen=True))
        self.assertIsNone(why); self.assertEqual(D(str(bill.amount)), D("14053.00"))
        self.assertIn("14 053.00", " ".join(pdf_text(self.pdf(iid)).split()))        # le bulletin écrit le montant avec un point (norme QR)

    def test_montant_du_suivi_et_rappel_apres_remise(self):
        iid = self.qr_draft(mode="hors_tva"); self.emettre(iid)
        c = m.db()
        try:
            self.assertEqual(m.invoice_due_amounts(c)[iid], D("14158.30"))
            self.assertEqual(relance_pdf.amount_due(relance_pdf.header_of(c, iid)), D("14158.30"))
        finally: c.close()
        from app.fin_annee.paiements import facturation
        f = [x for x in facturation.factures(self.db) if x["id"] == iid][0]
        self.assertEqual((f["ttc"], f["du"]), (1415830, 1415830))


# --- 8. exports comptables, chiffre d'affaires, Fin d'année --------------------------------------------------------------------------------------------
class Exports(Remise):
    def test_archive_index_csv_porte_la_remise_signee(self):
        _, iid, _ = self.brouillon(); self.emettre(iid)
        number = self.scalar("SELECT number FROM invoices WHERE id=?", (iid,))
        z = zipfile.ZipFile(io.BytesIO(self.c.get("/archive.zip").data))
        name = [n for n in z.namelist() if n.endswith(".csv")][0]
        rows = list(csv.reader(io.StringIO(z.read(name).decode("utf-8-sig")), delimiter=";"))
        row = [r for r in rows if number in r][0]
        self.assertIn("-1300.00", row); self.assertIn("14053.00", row); self.assertIn("14300.00", row); self.assertIn("1053.00", row)

    def test_chiffre_d_affaires_apres_remise_previsions_et_classeur(self):
        _, iid, _ = self.brouillon(); self.emettre(iid)
        _, pos, _ = self.brouillon(other="120", label="Frais", mode="hors_tva"); self.emettre(pos)       # un « AUTRES » positif reste hors chiffre d'affaires (D6 = A)
        c = m.db()
        try:
            y = [x for x in forecast.build(c, local_today())["years"] if x["year"] == TODAY[:4]][0]
            self.assertEqual(y["actual"], D("13000.00") + D("14300.00"))
            docs = [d for d in gsheet_export.documents(c) if d["kind"] == "invoice"]
            self.assertEqual(sorted(d["ht"] for d in docs), [D("13000.00"), D("14300.00")])
        finally: c.close()

    def test_grand_livre_fin_d_annee_remise_au_compte_des_reductions(self):
        from app.fin_annee import schema
        from app.fin_annee.grandlivre import service as gl, moteur as mo
        _, iid, _ = self.brouillon(); self.emettre(iid)
        _, sans, _ = self.brouillon(other="0", label=""); self.emettre(sans)
        numero, numero2 = (self.scalar("SELECT number FROM invoices WHERE id=?", (i,)) for i in (iid, sans))
        fin = os.path.join(self.tmp, "fin-annee.db"); schema.migrate(fin)          # fichier Fin d'année séparé, jetable (jamais celui de la production)
        g = gl.construire(fin, self.db, int(TODAY[:4]), TODAY)
        self.assertFalse(g["bloquant"], g["controles"])
        e = [x for x in g["ecritures"] if x.source == "facture" and x.ref == numero][0]
        self.assertEqual(sorted(e.lignes), sorted([(mo.DEBITEURS, 1405300, 0), (mo.REDUCTIONS, 130000, 0), (mo.HONORAIRES, 0, 1430000), (mo.TVA_DUE, 0, 105300)]))
        e2 = [x for x in g["ecritures"] if x.source == "facture" and x.ref == numero2][0]      # sans remise : écriture d'avant, sans compte 3800
        self.assertEqual(sorted(e2.lignes), sorted([(mo.DEBITEURS, 1545830, 0), (mo.HONORAIRES, 0, 1430000), (mo.TVA_DUE, 0, 115830)]))
        self.assertEqual(g["etats"]["resultat"]["produits"]["reel"], 1300000 + 1430000)     # chiffre d'affaires réel = 3400 − 3800 : total après remise


# --- 9. notes de crédit ----------------------------------------------------------------------------------------------------------------------------------------
class NotesDeCredit(Remise):
    def credit(self, iid, **form):
        form.setdefault("reason", "motif fictif"); form.setdefault("treatment", "remboursement")
        self.flashes(); r = self.c.post(f"/invoice/{iid}/credit", data=form)
        return self.scalar("SELECT MAX(id) FROM credit_notes"), " ".join(self.flashes()) + (flat(r.get_data(as_text=True)) if r.status_code == 200 else "")

    def issue_cn(self, cid):
        self.flashes(); self.c.post(f"/credit/{cid}/issue")
        self.assertEqual(self.scalar("SELECT status FROM credit_notes WHERE id=?", (cid,)), "issued", self.flashes())

    def test_credit_total_rend_exactement_le_total_apres_remise_et_rembourse_en_entier(self):
        for mode, ttc in (("soumis", "14053.00"), ("hors_tva", "14158.30")):
            _, iid, _ = self.brouillon(mode=mode); self.emettre(iid)
            cid, fl = self.credit(iid, scope="total"); self.assertIn("Brouillon de note de crédit créé", fl)
            self.assertEqual(self.scalar("SELECT other_amount FROM credit_notes WHERE id=?", (cid,)), -1300.0)
            self.issue_cn(cid)
            c = m.db()
            try:
                p = credit_service.position(c, c.execute("SELECT * FROM credit_notes WHERE id=?", (cid,)).fetchone())
                self.assertEqual(p["ttc"], D(ttc), mode)
                self.assertTrue(credit_service.fully_credited(c, iid), mode)
            finally: c.close()
            self.flashes(); self.c.post(f"/credit/{cid}/refund", data={"amount": ttc, "executed_on": TODAY})      # hors TVA : refusé par l'ancien plafond SQL
            self.assertTrue(any("Remboursement enregistré" in f for f in self.flashes()), mode)
            t = pdf_text(self.c.get(f"/credit/{cid}.pdf").data)
            self.assertIn("AUTRES CRÉDITÉ — 2 days offered", t); self.assertIn("-1 300,00 CHF", t); self.assertIn(flat(rules.fr_chf(D(ttc))).replace("−", "-").replace(" CHF", ""), flat(t))

    def test_credit_partiel_limite_au_total_apres_remise_et_jamais_d_autres_positif(self):
        _, iid, _ = self.brouillon(); self.emettre(iid)
        _, fl = self.credit(iid, scope="partial", qty="21")             # 21 × 650 = 13 650 HT > 13 000 après remise
        self.assertIn("dépasse", fl); self.assertEqual(self.scalar("SELECT COUNT(*) FROM credit_notes"), 0)
        _, fl = self.credit(iid, scope="partial", other_amount="100")
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM credit_notes"), 0, fl)
        cid, fl = self.credit(iid, scope="partial", qty="2"); self.assertIn("Brouillon de note de crédit créé", fl)
        self.assertEqual(self.scalar("SELECT other_amount FROM credit_notes WHERE id=?", (cid,)), 0.0)

    def test_ecran_note_de_credit_explique_la_remise_sans_champ_autres(self):
        _, iid, _ = self.brouillon(); self.emettre(iid)
        page = self.page(f"/invoice/{iid}/credit")
        self.assertIn('id="creditRebate"', page); self.assertNotIn('name="other_amount"', page)
        self.assertIn("il rend exactement le total de la facture après remise", flat(page))
        _, pos, _ = self.brouillon(other="120", label="Frais", mode="hors_tva"); self.emettre(pos)
        self.assertIn('name="other_amount"', self.page(f"/invoice/{pos}/credit"))        # « AUTRES » positif : écran d'avant

    def test_liste_des_notes_sans_double_signe(self):
        _, iid, _ = self.brouillon(); self.emettre(iid)
        cid, _ = self.credit(iid, scope="total"); self.issue_cn(cid)
        arch = flat(self.page("/?tab=archive"))
        self.assertIn("remise « AUTRES » reprise −1 300,00 CHF", arch); self.assertNotIn("− −", arch)
        self.assertIn("remise « AUTRES » de la facture reprise −1 300,00 CHF", flat(self.page(f"/credit/{cid}")))

    def test_le_message_note_de_credit_reste_pour_une_facture_emise(self):
        _, iid, _ = self.brouillon(other="0", label=""); self.emettre(iid)
        self.flashes(); self.c.get(f"/invoice/{iid}/edit")
        self.assertTrue(any("se corrige par une note de crédit" in f for f in self.flashes()))

    def test_plafond_sql_des_operations_a_jour_et_signale_s_il_est_ancien(self):
        c = m.db()
        try:
            self.assertTrue(credit_lines.ops_cap_is_current(c))
            self.assertFalse([p for p in schema_checks.rc19_problems(c) if "credit_ops_within_note" in p])
        finally: c.close()
        w = sqlite3.connect(self.db)      # plafond de rc38 à rc51 (TVA sur « AUTRES » quel que soit son traitement)
        w.execute("DROP TRIGGER credit_ops_within_note")
        w.execute("""CREATE TRIGGER credit_ops_within_note BEFORE INSERT ON credit_operations WHEN NEW.kind IN ('refund','offset') AND
            COALESCE((SELECT SUM(CASE WHEN kind IN ('refund','offset') THEN amount ELSE -amount END) FROM credit_operations WHERE credit_note_id=NEW.credit_note_id),0)+NEW.amount >
            (SELECT (amount+COALESCE(other_amount,0)+COALESCE(lines_taxed,0))*(1+COALESCE(vat,0)/100.0)+COALESCE(lines_untaxed,0)+0.05 FROM credit_notes WHERE id=NEW.credit_note_id)
            BEGIN SELECT RAISE(ABORT,'The operations of a credit note cannot exceed its amount'); END;""")
        w.commit(); w.close()
        c = m.db()
        try:
            self.assertFalse(credit_lines.ops_cap_is_current(c))
            self.assertTrue([p for p in schema_checks.rc19_problems(c) if "remise hors TVA" in p])
        finally: c.close()
        m.init()                                                                        # redémarrage : le plafond exact est réinstallé
        c = m.db()
        try: self.assertTrue(credit_lines.ops_cap_is_current(c))
        finally: c.close()


# --- 10. non-régression : factures et brouillons d'avant -------------------------------------------------------------------------------------------------
class NonRegression(Remise):
    def test_factures_emises_avant_inchangees_apres_des_remises(self):
        _, a, _ = self.brouillon(other="0", label=""); self.emettre(a)
        _, b, _ = self.brouillon(other="120", label="Frais", mode="hors_tva"); self.emettre(b)
        snap = {i: (self.pdf(i), tuple(self.sql("SELECT * FROM invoices WHERE id=?", (i,))[0]), tuple(self.sql("SELECT * FROM invoice_snapshots WHERE invoice_id=?", (i,))[0]))
                for i in (a, b)}
        _, r, _ = self.brouillon(); self.emettre(r)
        cid = self.c.post(f"/invoice/{r}/credit", data={"scope": "total", "reason": "motif", "treatment": "remboursement"}) and self.scalar("SELECT MAX(id) FROM credit_notes")
        self.c.post(f"/credit/{cid}/issue")
        for i in (a, b):
            self.assertEqual((self.pdf(i), tuple(self.sql("SELECT * FROM invoices WHERE id=?", (i,))[0]), tuple(self.sql("SELECT * FROM invoice_snapshots WHERE invoice_id=?", (i,))[0])), snap[i])

    def test_ancien_brouillon_autres_positif_identique(self):
        _, iid, fl = self.brouillon(other="120", label="Frais de déplacement", mode="hors_tva")
        self.assertTrue(self.created(fl), fl)
        pdf, a = self.pdf(iid), self.amounts(iid)
        self.assertEqual((a["other"], a["tva"], a["ttc"]), (D("120.00"), D("1158.30"), D("15578.30")))
        t = pdf_text(pdf); self.assertIn("AUTRES — Frais de déplacement (hors TVA)", t); self.assertIn("120,00 CHF", t); self.assertNotIn("-1", t.split("AUTRES —")[1][:60])
        out = self.save(iid); self.assertIn("Brouillon modifié", out)
        self.assertEqual(self.pdf(iid), pdf); self.assertEqual(self.amounts(iid), a)
        self.assertNotIn(16, self.checks(iid))

    def test_sauvegarde_json_puis_restauration_garde_la_remise(self):
        import json
        _, iid, _ = self.brouillon(); self.emettre(iid)
        _, brouillon, _ = self.brouillon(other="-650.50", label="1 jour offert", mode="hors_tva")
        pdf = self.pdf(iid); raw = self.c.get("/backup").data
        rows = {r["id"]: r for r in json.loads(raw)["tables"]["invoices"]}
        self.assertEqual((rows[iid]["other_amount"], rows[brouillon]["other_amount"]), (-1300.0, -650.5))
        r = self.c.post("/restore", data={"backup": (io.BytesIO(raw), "b.json")}, content_type="multipart/form-data")
        token = r.headers["Location"].rsplit("/", 1)[-1]
        self.flashes(); self.c.post(f"/restore/{token}", data={"action": "restore", "confirm": "RESTAURER"})
        self.assertTrue(any("restaur" in f.lower() for f in self.flashes()))
        self.assertEqual(self.scalar("SELECT other_amount FROM invoices WHERE id=?", (brouillon,)), -650.5)
        self.assertEqual(self.pdf(iid), pdf); self.assertEqual(self.amounts(iid)["ttc"], D("14053.00"))

    def test_rebate_vaut_zero_sans_remise(self):
        for v in (None, 0, 120, "0.00"): self.assertEqual(rules.rebate(v), D(0))
        self.assertEqual(rules.rebate(-1300), D("-1300.00"))
        self.assertIsNone(rules.rebate_problem(rules.amounts(22, 650, "8.1", 120, "hors_tva"), "hors_tva"))
