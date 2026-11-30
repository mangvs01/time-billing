"""BILL-RC53 — essai HORS APPLICATION d'un relevé UBS (CSV ou PDF) par le lecteur de Fin d'année, pour l'étalonnage sur de vrais fichiers.

N'affiche JAMAIS une valeur du fichier (ni date, ni montant, ni libellé, ni IBAN) : seulement le format reconnu, le nombre de mouvements, le contrôle des
soldes, les avertissements et les codes de refus. N'écrit rien, n'ouvre aucune base, aucun réseau.

    /root/venvs/rc25-test-venv/bin/python -I outils/essai_releve_ubs.py FICHIER [FICHIER…] [--poppler] [--forme]

--poppler : PDF lu par `pdftotext -bbox-layout` (outils/pdf_poppler.py) au lieu du lecteur intégré (le seul de l'application, l'image de production
            n'ayant pas poppler) — pour comparer les deux lectures.
--forme   : en cas de refus, montre la FORME anonymisée des premières lignes (chiffres -> 9, lettres -> x) et les titres de colonnes trouvés."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.fin_annee.importation import lecture, releve_pdf, service  # noqa: E402
from app.fin_annee.importation.lecture import Refus  # noqa: E402
from app.fin_annee.importation.modele import ErreurFormat  # noqa: E402


def extracteur_poppler(octets):
    from outils import pdf_poppler
    return [[releve_pdf.Mot(m.x0, m.x1, (m.y0 + m.y1) / 2, m.y1 - m.y0, m.texte) for m in p.mots] for p in pdf_poppler.extraire(octets)]


extracteur_poppler.nom = "poppler"


def essayer(octets, poppler=False):
    """-> (« Lu » | « Refus », détails sans aucune donnée)."""
    try:
        if poppler and octets[:5] == b"%PDF-":
            try:
                l = releve_pdf.lire_releve_pdf(octets, extracteur_poppler)
            except ErreurFormat as e:
                raise Refus((str(e), 1)) from None
            lu = lecture._terminer(l.releve, "pdf", "pdf-ubs-" + l.source, octets, 0, list(l.avertissements), l.iban, True, soldes_obligatoires=True)
        else:
            lu = lecture.lire(octets, None, None, compte_confirme=True)
    except Refus as r:
        return "Refus", {"codes": list(r.codes)}
    return "Lu", {"format": lu.format, "version": lu.version, "mouvements": len(lu.transactions), "controle": lu.controle,
                  "iban_dans_le_fichier": lu.iban_empreinte is not None, "avertissements": list(lu.avertissements)}


def main(argv):
    poppler, forme = "--poppler" in argv, "--forme" in argv
    fichiers = [a for a in argv if not a.startswith("--")]
    if not fichiers:
        print(__doc__)
        return 2
    for k, chemin in enumerate(fichiers, 1):
        with open(chemin, "rb") as f:
            octets = f.read(lecture.TAILLE_MAX + 1)
        etat, d = essayer(octets, poppler)
        print("fichier %d : %s %s" % (k, etat, d))
        if etat == "Refus":
            for code, _ in d["codes"]:
                print("    %s : %s" % (code, service.message(code)))
            if forme:
                a = service.analyser_colonnes(octets)
                if a.get("etat") == "colonnes":
                    print("    titres de colonnes : %s" % " | ".join(a["titres"]))
                for l in a.get("apercu") or []:
                    print("    forme : %s" % l)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
