"""BILL-RC54-GL — essai HORS APPLICATION des documents de l'exercice précédent (grand livre, bilan / comptes annuels) par les lecteurs de Fin d'année, pour
l'étalonnage sur les vrais fichiers de la fiduciaire.

N'affiche JAMAIS une valeur du fichier (ni date, ni montant, ni libellé, ni numéro de compte, ni nom de tiers) : seulement la forme reconnue et des COMPTAGES
(comptes, écritures, lignes non comprises par raison, contrôles, formes de libellés bancaires, règles de tiers qui seraient reprises, incohérences).
N'écrit rien, n'ouvre aucune base, aucun réseau.

    /root/venvs/rc25-test-venv/bin/python -I outils/essai_anterieur.py FICHIER.pdf [FICHIER.pdf…] [--poppler]

--poppler : PDF lu par `pdftotext -bbox-layout` (outils/pdf_poppler.py) au lieu du lecteur intégré (le seul de l'application) — pour comparer."""
import json
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.fin_annee.anterieur import comptes_annuels as calib, document, grand_livre as gllib, service as ant  # noqa: E402
from app.fin_annee.importation import releve_pdf  # noqa: E402
from app.fin_annee.importation.modele import ErreurFormat  # noqa: E402


def extracteur_poppler(octets):
    from outils import pdf_poppler
    return [[releve_pdf.Mot(m.x0, m.x1, (m.y0 + m.y1) / 2, m.y1 - m.y0, m.texte) for m in p.mots] for p in pdf_poppler.extraire(octets)]


extracteur_poppler.nom = "poppler"


def apprentissage(gl):
    """Comptages de ce que le grand livre apprendrait (écritures du compte bancaire avec contre-partie), sans aucune valeur."""
    formes, par_tiers, sans_tiers, ignorees = Counter(), {}, 0, Counter()
    for k in gl.comptes.values():
        if not k.numero.startswith(ant.COMPTES_BANQUE):
            continue
        for e in k.ecritures:
            lib = " ".join(e.libelle)
            nom, facture = ant.tiers_libelle_gl(lib)
            formes["facture" if facture else ("tiers/motif ou tiers - motif" if nom else "aucune forme (libellé entier)")] += 1
            cle = ant.tiers_gl(lib)
            cp = e.cp or ""
            if not cp or cp.lower() in gllib.CP_DIVERS:
                ignorees["sans_contrepartie"] += 1
                continue
            if cp.startswith(ant.COMPTES_BANQUE) or cp[:1] == "9":
                ignorees["contrepartie_liquidites_ou_ouverture"] += 1
                continue
            if not cle:
                sans_tiers += 1
                continue
            sens = "credit" if e.debit and not e.credit else "debit"
            if sens == "credit" and cp[:1] == "3":
                if not cp.startswith(ant.COMPTES_VENTES):
                    ignorees["autre_produit_encaisse"] += 1
                    continue
                cp = "1100"
            par_tiers.setdefault((cle, sens), Counter())[cp] += 1
    unanimes = sum(1 for c in par_tiers.values() if len(c) == 1)
    majoritaires = sum(1 for c in par_tiers.values() if len(c) > 1 and ant._majoritaire(c))
    sans_regle = sum(1 for c in par_tiers.values() if not ant._majoritaire(c))
    return {"ecritures_bancaires": sum(formes.values()), "formes_de_libelle": dict(formes), "ecritures_ignorees": dict(ignorees), "ecritures_sans_tiers": sans_tiers,
            "tiers_distincts": len(par_tiers), "tiers_un_seul_compte": unanimes, "tiers_compte_majoritaire": majoritaires, "tiers_sans_regle_egalite": sans_regle,
            "ecritures_par_tiers_max": max((sum(c.values()) for c in par_tiers.values()), default=0)}


def essayer(octets, poppler=False):
    try:
        doc = document.lire_pdf(octets, extracteur_poppler if poppler else None)
    except ErreurFormat as e:
        return {"refus": str(e)}
    out = {"pages": doc.nb_pages, "source": doc.source}
    gl = gllib.lire_grand_livre(doc)
    if gl.comptes and sum(len(k.ecritures) for k in gl.comptes.values()):
        out["genre"] = "grand_livre"
        out["lecture"] = gllib.diagnostic(gl)
        out["anomalies"] = dict(Counter(a[0] for k in gl.comptes.values() for a in k.anomalies))
        out["apprentissage"] = apprentissage(gl)
        return out
    ca = calib.lire_comptes_annuels(doc)
    out["genre"] = "comptes_annuels" if ca.de("bilan") else "non_reconnu"
    out["lecture"] = ca.diagnostic()
    ctl, ecart = calib.controle_bilan(ca)
    out.update(forme_d_c=ca.forme_dc, sous_totaux_ignores=ca.sous_totaux, controle_bilan=ctl, ecart_nul=(ecart == 0) if ecart is not None else None,
               resultat_du_bilan_lu=calib.resultat_du_bilan(ca) is not None, non_comprises_par_raison=dict(Counter(r for _, _, r in ca.non_comprises)),
               grand_livre_lu_comme_tel={"comptes": len(gl.comptes), "non_comprises": len(gl.non_comprises)})
    return out


def main(argv):
    poppler = "--poppler" in argv
    fichiers = [a for a in argv if not a.startswith("--")]
    if not fichiers:
        print(__doc__)
        return 2
    for k, chemin in enumerate(fichiers, 1):
        with open(chemin, "rb") as fh:
            octets = fh.read()
        print("== document %d" % k)                                       # jamais le nom du fichier (il peut porter le nom de la société)
        print(json.dumps(essayer(octets, poppler), ensure_ascii=False, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
