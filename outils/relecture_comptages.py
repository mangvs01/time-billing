"""BILL-RC54-RELECTURE — comptages de la relecture « vos classements face au grand livre de la fiduciaire », pour le superviseur, sur une base et un grand livre donnés.

N'écrit QUE des nombres (JSON) : mouvements comme la fiduciaire / différents (par classes de comptes « appli→fiduciaire », premier chiffre seulement, et par origine :
vous / règle / relié à une facture) / tiers nouveaux / à classer, tiers connus et nouveaux, règles de base alignées, incohérences du grand livre. Jamais un nom, un
montant, une date, un libellé, un numéro de compte ni le nom d'un fichier.

La base donnée n'est JAMAIS modifiée : elle est copiée (sauvegarde SQLite cohérente) dans un dossier temporaire, effacé à la fin ; le grand livre (PDF) est déposé
dans la COPIE seulement (comme le ferait l'écran « Bilan de l'an dernier » : règles reprises, classement d'office de ce qui n'est pas classé à la main).
Aucun réseau.

    /root/venvs/rc25-test-venv/bin/python -I outils/relecture_comptages.py COPIE-fin-annee.db [GRAND-LIVRE.pdf …] [--annee 2026] [--classer]

--classer : passe aussi les mouvements pas encore examinés (ou seulement proposés) aux règles, comme le bouton « Classer » (règles de base alignées comprises).
Sortie : {"avant": {…}, "depot": [{…}], "apres": {…}} — « avant » = la copie telle quelle, « apres » = après dépôt (et classement si demandé)."""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.fin_annee import schema  # noqa: E402
from app.fin_annee.anterieur import relecture as relec, service as ant  # noqa: E402
from app.fin_annee.comptabilite import service as compta  # noqa: E402


def _copier(source, cible):
    s = sqlite3.connect("file:%s?mode=ro" % urllib.request.pathname2url(os.path.abspath(source)), uri=True)        # lecture seule : la base donnée n'est jamais écrite
    try:
        d = sqlite3.connect(cible)
        try:
            s.backup(d)
        finally:
            d.close()
    finally:
        s.close()


def compter(base, pdfs=(), annee=None, classer=False):
    """-> dict(avant, depot, apres) : nombres seulement. `base` n'est pas modifiée."""
    tmp = tempfile.mkdtemp(prefix="relecture-")                 # dossier temporaire à soi, effacé à la fin (mkdtemp : compatible avec le lanceur de tests isolés)
    try:
        p = os.path.join(tmp, "fin-annee.db")
        _copier(base, p)
        schema.migrate(p)
        compta.initialiser(p)
        avant = relec.comptages(p, annee)
        depot = []
        for chemin in pdfs:
            with open(chemin, "rb") as f:
                r = ant.deposer(p, f.read())
            depot.append(dict(lu=bool(r.get("ok")), refus=None if r.get("ok") else r.get("code"), lignes=r.get("nb_lignes", 0), non_comprises=r.get("nb_non_comprises", 0),
                              regles_reprises=r.get("regles", 0), classes_d_office=r.get("classes", 0)))
        if classer:
            n = compta.classer(p)
            depot.append(dict(classer=dict(examines=n["traites"], classes_par_regle=n["regle"], a_valider=n["a_valider"])))
        apres = relec.comptages(p, annee)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return dict(avant=avant, depot=depot, apres=apres)


def main(argv):
    args = list(argv)
    annee, classer = None, False
    if "--classer" in args:
        args.remove("--classer")
        classer = True
    if "--annee" in args:
        i = args.index("--annee")
        annee = int(args[i + 1])
        del args[i:i + 2]
    if not args or not os.path.isfile(args[0]):
        print("usage : relecture_comptages.py COPIE-fin-annee.db [GRAND-LIVRE.pdf …] [--annee AAAA] [--classer]", file=sys.stderr)
        return 2
    print(json.dumps(compter(args[0], args[1:], annee, classer), ensure_ascii=False, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
