"""BILLING-AUTRES-NEGATIF : les PDF des factures SANS remise doivent rester identiques octet pour octet avant / après le changement.

Deux usages (jeux FICTIFS, base jetable créée par init() dans le dossier de travail du lanceur isolé ; aucune base réelle) :
  1. produire les PDF d'un arbre (à lancer dans CHAQUE arbre : l'arbre d'avant exporté par « git archive », puis l'arbre modifié) :
       PDF_DUMP=/chemin/absolu/avant /root/venvs/rc25-test-venv/bin/python -I outils/run_tests_isolated.py outils.pdf_sans_remise_avant_apres
  2. comparer les deux dossiers :
       /root/venvs/rc25-test-venv/bin/python -I outils/pdf_sans_remise_avant_apres.py /chemin/avant /chemin/apres
Le jeu : facture sans « AUTRES », « AUTRES » positif hors TVA et soumis à TVA, lignes manuelles, QR-facture, TVA 0 et 8,1 %, brouillons et factures émises, note de crédit
partielle et totale (sur « AUTRES » positif) ; reportlab en mode invariant (aucune date de création dans le fichier).
"""
import hashlib, os, sys, unittest

if __name__ != "__main__":
    from tests.test_qr_bill_option import Option, STRUCT_CLIENT, CLIENT_COLS

    class Dump(Option):
        def runTest(self):
            out = os.environ.get("PDF_DUMP")
            if not out: self.skipTest("PDF_DUMP non défini")
            os.makedirs(out, exist_ok=True); os.environ["QR_BILL_ENABLED"] = "1"
            for k, v in {"issuer_street": "Rue du Lac", "issuer_house_num": "1", "issuer_pcode": "1800", "issuer_city": "Vevey", "issuer_country": "CH"}.items():
                self.sqlw("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
            cas = [("sans-autres-tva0", "0", {}), ("sans-autres-tva81", "8.1", {}),
                   ("autres-positif-hors-tva", "8.1", dict(other_amount="120", other_label="Frais de déplacement", other_vat_mode="hors_tva")),
                   ("autres-positif-soumis", "8.1", dict(other_amount="250.55", other_label="Débours", other_vat_mode="soumis")),
                   ("autres-zero-avec-libelle", "8.1", dict(other_amount="0", other_label="Frais"))]
            pdfs = {}
            for n, (nom, vat, kw) in enumerate(cas, 1):
                pid = self.mandate(name=f"Mandat Avant Apres {n}", vat=vat, ordered="60")
                self.sqlw("UPDATE projects SET client='Client SA', client_legal_name='Client SA' WHERE id=?", (pid,))
                iid = self.draft(pid, "2026-09-01", "2026-09-30", 22, **kw)[0]
                pdfs[nom + "-brouillon"] = self.pdf(iid)
                self.issue(iid); assert self.scalar("SELECT status FROM invoices WHERE id=?", (iid,)) == "issued", nom
                pdfs[nom + "-emise"] = self.pdf(iid)
                if nom == "autres-positif-hors-tva":
                    self.c.post(f"/invoice/{iid}/credit", data={"scope": "partial", "qty": "2", "other_amount": "20", "reason": "motif fictif", "treatment": "remboursement"})
                    cid = self.scalar("SELECT MAX(id) FROM credit_notes"); pdfs["nc-partielle-brouillon"] = self.c.get(f"/credit/{cid}.pdf").data
                    self.c.post(f"/credit/{cid}/issue"); pdfs["nc-partielle-emise"] = self.c.get(f"/credit/{cid}.pdf").data
                    self.c.post(f"/invoice/{iid}/credit", data={"scope": "total", "reason": "motif fictif", "treatment": "remboursement"})
                    cid = self.scalar("SELECT MAX(id) FROM credit_notes"); self.c.post(f"/credit/{cid}/issue"); pdfs["nc-totale-emise"] = self.c.get(f"/credit/{cid}.pdf").data
            # lignes manuelles (une soumise, une hors TVA) et QR-facture
            pid = self.mandate(name="Mandat Avant Apres QR", vat="8.1", ordered="60")
            self.sqlw("UPDATE projects SET client='Client SA', client_legal_name='Client SA', " + ",".join(f"{k}=?" for k in CLIENT_COLS) + ",client_addr_verified=1 WHERE id=?",
                      (*STRUCT_CLIENT.values(), pid))
            iid = self.draft(pid, "2026-09-01", "2026-09-30", 22, other_amount="75", other_label="Frais", other_vat_mode="hors_tva")[0]
            i = dict(self.sql("SELECT * FROM invoices WHERE id=?", (iid,))[0])
            self.c.post(f"/invoice/{iid}/edit", data={"period_from": i["period_from"], "period_to": i["period_to"], "qty": "22", "unit": "day", "rounding": "exact", "rounding_step": "0.25",
                                                      "vat": "8.1", "description": i["description"], "other_amount": "75", "other_label": "Frais", "other_vat_mode": "hors_tva",
                                                      "revision": str(i["revision"]), "line_id": ["", ""], "line_uid": ["a1", "a2"], "line_description": ["Licence", "Débours"],
                                                      "line_qty": ["1", "2"], "line_unit": ["flat", "piece"], "line_rate": ["300", "12.5"], "line_vat_mode": ["soumis", "hors_tva"]})
            self.c.post(f"/invoice/{iid}/qr-bill", data={"qr_bill": "1"})
            pdfs["lignes-et-qr-brouillon"] = self.pdf(iid)
            self.issue(iid); assert self.scalar("SELECT status FROM invoices WHERE id=?", (iid,)) == "issued"
            pdfs["lignes-et-qr-emise"] = self.pdf(iid)
            for nom, data in pdfs.items():
                with open(os.path.join(out, nom + ".pdf"), "wb") as f: f.write(data)


def compare(a, b):
    noms = sorted(set(os.listdir(a)) | set(os.listdir(b))); diff = 0
    for n in noms:
        pa, pb = os.path.join(a, n), os.path.join(b, n)
        if not (os.path.exists(pa) and os.path.exists(pb)): print(f"ABSENT  {n}"); diff += 1; continue
        da, db = open(pa, "rb").read(), open(pb, "rb").read()
        same = da == db; diff += not same
        print(f"{'IDENTIQUE' if same else 'DIFFÉRENT'}  {n}  {len(da)} / {len(db)} octets  sha256 {hashlib.sha256(da).hexdigest()[:16]} / {hashlib.sha256(db).hexdigest()[:16]}")
    print(f"{len(noms)} PDF comparés, {diff} différence(s)")
    return diff


if __name__ == "__main__":
    sys.exit(1 if compare(sys.argv[1], sys.argv[2]) else 0)
