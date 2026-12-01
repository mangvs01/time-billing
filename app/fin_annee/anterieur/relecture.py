"""BILL-RC54-RELECTURE — relecture de TOUTES les saisies de l'exercice face au grand livre précédent de la fiduciaire.

Ordre du propriétaire (01/12/2026) : « Fais une relecture de toutes les saisies en les faisant comparer aux grand livre précédent. Faut que ce soit consistant avec
les saisies précédentes des fiduciaires. »

Pour chaque mouvement de l'exercice (classé à la main, classé d'office, proposé ou pas encore examiné, y compris les parties d'ordres groupés ; jamais le total d'un
ordre découpé) : le compte retenu, le compte où la fiduciaire a rangé CE TIERS dans les grands livres des années précédentes (avec le nombre d'écritures), et un état :
  comme      : même compte que la fiduciaire (une vente encaissée, passée en 3xxx chez elle, est « comme » en 1100 Débiteurs ici : la facture compte déjà le produit) ;
  different  : autre compte que la fiduciaire ;
  nouveau    : tiers absent des grands livres : classé par une règle (dite) ou par vous ;
  a_classer  : pas encore classé (proposé ou pas examiné).
« Classer comme la fiduciaire » : un geste de la personne, un lot annulable (« Derniers gestes »), comme toute correction ; jamais d'écriture silencieuse.

BILL-RC54-RAPPROCHEMENT : un tiers absent du grand livre (« Magasin Exemple Services ») qui partage au moins un mot SIGNIFICATIF (4 lettres ou plus, hors mots vides,
mots bancaires et formes juridiques : MOTS_COMMUNS) avec un tiers du grand livre (« Telecom Exemple ») reçoit une PROPOSITION « peut-être le même tiers », jamais
appliquée d'office. Un seul candidat par ligne : le plus de mots communs, puis le plus d'écritures. « C'est le même tiers » pose une règle « reprise du grand livre »
pour ce tiers (le lien lui-même, visible dans « Tiers et règles ») et classe la ligne comme la fiduciaire si le compte diffère : un lot annulable. « Pas le même » :
la proposition de ce couple ne revient plus (empreinte du couple dans fin_reglage : aucun nom gardé, aucune migration) ; « Proposer à nouveau » la remet.
Aucune IA, aucun réseau ; journal : codes et compteurs seulement."""
import hashlib
from collections import Counter

from .. import journal
from ..comptabilite import apprentissage as appr, classement as classt, service as compta
from . import service as ant

ETATS = ("comme", "different", "nouveau", "a_classer")
FILTRES = ("ecarts", "a_classer", "nouveaux", "rapprochements", "tous")

# BILL-RC54-RAPPROCHEMENT — mots qui ne disent pas QUI est le tiers : formes juridiques, banque et paiement, mots génériques d'enseigne (liste courte, testée).
# S'ajoutent aux mots vides du grand livre (ant.BRUIT : mois, « facture », « salaire »…) ; les mots de moins de MOT_MIN lettres ne comptent jamais.
MOTS_COMMUNS = frozenset("""sa ag gmbh sarl sagl ltd inc cie bank banque bancaire paiement paiements virement virements ordre ordres carte cartes twint ebanking
banking client clients kunde suisse schweiz swiss services service group groupe holding assurance assurances versicherung""".split())
MOT_MIN = 4
REFUS_PREFIXE = "rapp_non_"                                  # clé fin_reglage d'un couple écarté (« Pas le même ») : préfixe + empreinte en lettres (aucun nom)


def mots_significatifs(cle):
    """Clé de tiers normalisée (« telecom exemple ») -> mots qui peuvent rapprocher deux tiers (4 lettres ou plus, ni mot vide, ni mot bancaire ou juridique)."""
    return frozenset(m for m in (cle or "").split() if len(m) >= MOT_MIN and m not in ant.BRUIT and m not in MOTS_COMMUNS)


def _cle_refus(cle, sens, cle_gl):
    """Clé fin_reglage (lettres et « _ » seulement, 40 caractères au plus) du couple (tiers du relevé, sens, tiers du grand livre) : une empreinte, jamais le nom."""
    h = hashlib.sha256(("%s|%s|%s" % (cle, sens, cle_gl)).encode("utf-8")).hexdigest()[:24]
    return REFUS_PREFIXE + h.translate(str.maketrans("0123456789abcdef", "abcdefghijklmnop"))


def _refus(c):
    try:
        return {r[0] for r in c.execute("SELECT cle FROM fin_reglage WHERE cle LIKE ? ESCAPE '\\'", (REFUS_PREFIXE.replace("_", "\\_") + "%",))}
    except Exception:                                                           # noqa: BLE001 — base ancienne : aucun couple écarté
        return set()


def _liens(c):
    """Tiers reliés au grand livre (règle « reprise du grand livre » active, par le nom) -> {(clé, sens): compte}."""
    return {(r[0], r[1]): r[2] for r in c.execute("SELECT cle, sens, compte FROM fin_regle_tiers WHERE source='grand_livre' AND genre='nom' AND active=1")}


def _annees(c):
    return [int(r[0]) for r in c.execute("SELECT DISTINCT substr(date,1,4) FROM fin_mouvement WHERE date IS NOT NULL ORDER BY 1 DESC") if (r[0] or "").isdigit()]


def _grand_livre(c, annee):
    """Écritures des grands livres des années AVANT `annee` -> (index des tiers connus, tiers du grand livre {(clé, sens): dict(cle, sens, nom, mots, fid)}) ;
    le compte d'une écriture est (compte ici, compte de la fiduciaire, sans équivalent ?) ; `fid` = résumé de l'année la plus récente du tiers (`_resume`)."""
    ecr = [e for e in ant._ecritures_banque(c) if e["tiers"] and e["annee"] < annee]
    utiles = [(e["annee"], e["tiers"], e["sens"], (e["compte"] or e["brut"], e["brut"], e["compte"] is None)) for e in ecr]
    groupes = {}
    for e, u in zip(ecr, utiles):
        g = groupes.setdefault((e["tiers"], e["sens"]), dict(cle=e["tiers"], sens=e["sens"], noms=Counter(), par_annee={}))
        g["noms"][ant.tiers_libelle_gl(e["libelle"])[0] or e["tiers"]] += 1
        g["par_annee"].setdefault(e["annee"], Counter())[u[3]] += 1
    tiers = {}
    for k, g in groupes.items():
        recente = max(g["par_annee"])
        tiers[k] = dict(cle=g["cle"], sens=g["sens"], nom=g["noms"].most_common(1)[0][0], mots=mots_significatifs(g["cle"]), fid=_resume(recente, g["par_annee"][recente]))
    return ant._index(utiles), tiers


def candidats(tiers_gl, cle, sens, montant, c=None):
    """BILL-RC54-RAPPROCHEMENT — tiers du grand livre qui partagent au moins un mot significatif avec le tiers `cle` (même sens), du meilleur au moins bon (le plus de
    mots communs, puis le plus d'écritures) ; seulement ceux dont la fiduciaire a un compte habituel qui a un équivalent ici et peut recevoir ce mouvement.
    -> [dict(cle, nom, communs (triés), fid)]."""
    mots = mots_significatifs(cle)
    if not mots:
        return []
    out = []
    for g in tiers_gl.values():
        communs = mots & g["mots"]
        if g["sens"] != sens or not communs or g["cle"] == cle:
            continue
        f = g["fid"]
        if not f["compte"] or f["compte"] in f["sans_equivalent"] or (c is not None and appr.verifier_compte(c, montant, f["compte"])):
            continue
        out.append(dict(cle=g["cle"], nom=g["nom"], communs=sorted(communs), fid=f))
    out.sort(key=lambda x: (-len(x["communs"]), -x["fid"]["total"], -x["fid"]["n"], x["cle"]))
    return out


def _fiduciaire(index, cle, sens):
    """Où la fiduciaire a rangé ce tiers -> dict(annee, compte (plus de la moitié des écritures) ou None, n, total, repartition [(compte, n)], sans_equivalent,
    bruts {compte ici: [comptes de la fiduciaire différents]}) ou None (tiers nouveau)."""
    a = ant._appui(index, cle, sens) if cle else None
    if not a:
        return None
    return _resume(*a)


def _resume(annee, cnt):
    """Écritures d'une année d'un tiers du grand livre (Counter {(compte ici, compte de la fiduciaire, sans équivalent ?): n}) -> dict de `_fiduciaire`."""
    par, sans, bruts = Counter(), set(), {}
    for (k, brut, sans_eq), n in cnt.items():
        par[k] += n
        if sans_eq:
            sans.add(k)
        elif brut != k:
            bruts.setdefault(k, set()).add(brut)
    maj = ant._majoritaire(par)
    return dict(annee=annee, compte=maj, n=par[maj] if maj else 0, total=sum(par.values()), repartition=par.most_common(), sans_equivalent=sans,
                bruts={k: sorted(v) for k, v in bruts.items()})


def _regle(r, al):
    """Ce qui a classé (ou proposé) le mouvement, en clair. « compte habituel de votre fiduciaire » seulement si le compte retenu (ou proposé) EST celui-là ; un
    mouvement classé par la règle AVANT le dépôt du grand livre le dit (et porte le bouton « Classer comme la fiduciaire »)."""
    g = r["regle"] or ""
    if g.startswith("b-"):
        txt = "règle « %s »" % ant.nom_regle(g)
        if g not in al:
            return txt
        if (r["compte"] or r["propose"]) == al[g]["compte"]:
            return txt + " ; compte habituel de votre fiduciaire"
        return txt + " (avant le grand livre ; votre fiduciaire range ces écritures en %s)" % al[g]["compte"]
    return classt._source(r)


def _lignes(c, annee, al, ids=None):
    ventiles = appr.parents_ventiles(c)
    parties = appr.parties(c)
    index, tiers_gl = _grand_livre(c, annee)
    liens, ecartes_cles = _liens(c), _refus(c)
    noms = {r[0]: r[1] for r in c.execute("SELECT numero, libelle FROM fin_compte")}
    out = []
    for r in c.execute("""SELECT m.*, z.compte, z.propose, z.source, z.regle, z.etat, z.motif FROM fin_mouvement m LEFT JOIN fin_categorisation z ON z.mouvement_id=m.id
                          WHERE m.date BETWEEN ? AND ? ORDER BY m.date, m.id""", ("%04d-01-01" % annee, "%04d-12-31" % annee)).fetchall():
        if r["id"] in ventiles or (ids is not None and r["id"] not in ids):
            continue
        l = compta._ligne_mouvement(r)
        classe = r["etat"] in ("categorisee", "validee")
        compte = r["compte"] if classe else None
        fid = _fiduciaire(index, l["tiers_cle"], l["sens"])
        proposition = relie_a = None
        ecartes = []
        if fid is None and l["tiers_cle"]:                                      # BILL-RC54-RAPPROCHEMENT : tiers absent du grand livre
            cands = candidats(tiers_gl, l["tiers_cle"], l["sens"], r["montant_centimes"], c)
            lien = liens.get((l["tiers_cle"], l["sens"]))
            if lien is not None:                                                # « C'est le même tiers » déjà dit : la ligne se compare à ce tiers du grand livre
                x = next((x for x in cands if x["fid"]["compte"] == lien), None)
                if x is not None:
                    fid, relie_a = x["fid"], x["nom"]
            else:
                for x in cands:
                    if _cle_refus(l["tiers_cle"], l["sens"], x["cle"]) in ecartes_cles:
                        ecartes.append(x)
                    elif proposition is None:
                        proposition = x
        rapproche = r["source"] == "rapprochement"
        if not classe:
            etat = "a_classer"
        elif fid is None:
            etat = "nouveau"
        elif fid["compte"]:
            etat = "comme" if compte == fid["compte"] else "different"
        else:                                                                   # la fiduciaire elle-même a dispersé ce tiers : « comme » si l'un de ses comptes
            etat = "comme" if compte in dict(fid["repartition"]) else "different"
        cible = None
        if fid is not None:
            if fid["compte"] and fid["compte"] not in fid["sans_equivalent"] and fid["compte"] != compte:
                cible = fid["compte"]
        elif (r["regle"] or "") in al and al[r["regle"]]["compte"] != compte:     # tiers nouveau : la règle suit maintenant l'habitude de la fiduciaire
            cible = al[r["regle"]]["compte"]
        refus = None
        if cible and (rapproche or r["etat"] == "validee" and r["regle"] == appr.REGLE_ANTERIEUR):
            cible, refus = None, "relie"
        if cible:
            refus = appr.verifier_compte(c, r["montant_centimes"], cible)
            if refus:
                cible = None
        l.update(compte=compte, compte_libelle=noms.get(compte, ""), propose=r["propose"] if not classe else None, propose_libelle=noms.get(r["propose"], ""),
                 etat=etat, source=_regle(r, al), humain=r["etat"] == "validee", fid=fid, cible=cible, cible_libelle=noms.get(cible, ""), refus=refus,
                 partie_de=parties.get(r["id"]), proposition=proposition, relie_a=relie_a, ecartes=ecartes)
        out.append(l)
    return out


def relecture(path, annee=None, filtre="ecarts"):
    """Écran « Relecture » : -> dict(annee, annees, lignes (filtrées), compteurs, total, ecarts_par_classes, grands_livres, incoherences, alignements, filtre)."""
    compta.initialiser(path)
    al = compta.alignements(path)
    c = compta._open(path)
    try:
        annees = _annees(c)
        if annee not in annees:
            annee = annees[0] if annees else None
        lignes = _lignes(c, annee, al) if annee else []
        gls = sorted({r[0] for r in c.execute("SELECT annee FROM fin_anterieur_document WHERE genre='grand_livre'") if annee is None or r[0] < annee}, reverse=True)
        noms = {r[0]: r[1] for r in c.execute("SELECT numero, libelle FROM fin_compte")}
    finally:
        c.close()
    filtre = filtre if filtre in FILTRES else "ecarts"
    compteurs = Counter(l["etat"] for l in lignes)
    if filtre == "rapprochements":
        gardees = [l for l in lignes if l["proposition"]]
    else:
        garde = {"ecarts": ("different",), "a_classer": ("a_classer",), "nouveaux": ("nouveau",), "tous": ETATS}[filtre]
        gardees = [l for l in lignes if l["etat"] in garde]
    ecartes, vus = [], set()
    for l in lignes:                                                            # couples écartés (« Pas le même ») : un par couple, pour « Proposer à nouveau »
        for x in l["ecartes"]:
            if (l["tiers_cle"], l["sens"], x["cle"]) not in vus:
                vus.add((l["tiers_cle"], l["sens"], x["cle"]))
                ecartes.append(dict(id=l["id"], tiers=l["tiers"] or l["affiche"], gl_cle=x["cle"], gl_nom=x["nom"]))
    proposes = [l for l in lignes if l["proposition"]]
    return dict(annee=annee, annees=annees, lignes=gardees, total=len(lignes), compteurs={e: compteurs.get(e, 0) for e in ETATS},
                rapprochements=len(proposes), rapprochements_tiers=len({(l["tiers_cle"], l["sens"]) for l in proposes}), ecartes=ecartes,
                relies=sum(1 for l in lignes if l["relie_a"]),
                ecarts_par_classes=_par_classes(lignes), grands_livres=gls, incoherences=ant.incoherences(path), filtre=filtre,
                alignements=[dict(a, regle=ant.nom_regle(k), libelle=noms.get(a["compte"], ""), initial_libelle=noms.get(a["initial"], "")) for k, a in sorted(al.items())],
                boutons=sum(1 for l in lignes if l["cible"]), noms=noms)


def _par_classes(lignes):
    """Écarts par classes de comptes « appli -> fiduciaire » (premier chiffre seulement)."""
    n = Counter()
    for l in lignes:
        if l["etat"] == "different" and l["compte"]:
            k = l["fid"]["compte"] or (l["fid"]["repartition"][0][0] if l["fid"]["repartition"] else None)
            if k:
                n["%s→%s" % (l["compte"][0], k[0])] += 1
    return dict(sorted(n.items()))


def classer_comme_fiduciaire(path, mouvement_id):
    """« Classer comme la fiduciaire » sur une ligne : le compte est RECALCULÉ ici (jamais pris du formulaire) ; le mouvement est classé par vous dans ce compte,
    la règle du tiers suit (les mouvements du même tiers pas classés à la main suivent aussi) ; un lot annulable.
    -> dict(code, compte, propages, lot). Codes : ok, mouvement_inconnu, mouvement_ventile, sans_compte_fiduciaire, ou un refus du compte."""
    al = compta.alignements(path)
    c = compta._open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            r = c.execute("SELECT date FROM fin_mouvement WHERE id=?", (mouvement_id,)).fetchone()
            if r is None or not (r["date"] or "")[:4].isdigit():
                c.execute("ROLLBACK")
                return dict(code="mouvement_inconnu")
            l = _lignes(c, int(r["date"][:4]), al, ids={mouvement_id})
            if not l:
                c.execute("ROLLBACK")
                return dict(code="mouvement_ventile")
            cible = l[0]["cible"]
            if not cible:
                c.execute("ROLLBACK")
                return dict(code=l[0]["refus"] or "sans_compte_fiduciaire")
            lot = appr.ouvrir_lot(c, "mouvement")          # même geste qu'« un mouvement classé » (genre de lot existant : le schéma v9 ne change pas)
            code, motifs = appr.classer_a_la_main(c, lot, mouvement_id, cible, True)
            if code != "ok":
                c.execute("ROLLBACK")
                return dict(code=code)
            n = appr.propager(c, lot, compta._ensemble(c), motifs)
            appr.fermer_lot(c, lot)
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    finally:
        c.close()
    journal.log(path, "relecture_fiduciaire", compteur=1 + n)
    return dict(code="ok", compte=cible, propages=n, lot=lot)


def _ligne_seule(c, mouvement_id, al):
    """Dans la transaction ouverte : la ligne de relecture du mouvement -> (code, ligne | None)."""
    r = c.execute("SELECT date FROM fin_mouvement WHERE id=?", (mouvement_id,)).fetchone()
    if r is None or not (r["date"] or "")[:4].isdigit():
        return "mouvement_inconnu", None
    l = _lignes(c, int(r["date"][:4]), al, ids={mouvement_id})
    return ("ok", l[0]) if l else ("mouvement_ventile", None)


def meme_tiers(path, mouvement_id, cle_gl):
    """« C'est le même tiers » : `cle_gl` doit être LA proposition actuelle de la ligne (recalculée ici). Pose la règle « reprise du grand livre » du tiers (le lien,
    compte habituel de la fiduciaire), puis, si le compte de la ligne diffère, la classe par vous dans ce compte (la règle apprise du tiers suit) ; les mouvements du
    même tiers pas classés à la main suivent. Un lot annulable (« Derniers gestes »).
    -> dict(code, compte, classe (ligne reclassée ?), propages, lot). Codes : ok, mouvement_inconnu, mouvement_ventile, sans_proposition."""
    al = compta.alignements(path)
    c = compta._open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            code, l = _ligne_seule(c, mouvement_id, al)
            p = l and l["proposition"]
            if code == "ok" and (not p or p["cle"] != (cle_gl or "")):
                code = "sans_proposition"
            if code != "ok":
                c.execute("ROLLBACK")
                return dict(code=code)
            compte = p["fid"]["compte"]
            lot = appr.ouvrir_lot(c, "tiers")
            appr._poser_regle(c, lot, "nom", l["tiers_cle"], l["sens"], compte, l["tiers"] or l["tiers_cle"], source="grand_livre")
            motifs, classe = ["nom:" + l["tiers_cle"]], False
            apres = _lignes(c, int(l["date"][:4]), al, ids={mouvement_id})[0]          # la ligne se compare maintenant à ce tiers : bouton « comme la fiduciaire » ?
            if apres["cible"]:
                code, m2 = appr.classer_a_la_main(c, lot, mouvement_id, apres["cible"], True)
                if code != "ok":
                    c.execute("ROLLBACK")
                    return dict(code=code)
                motifs += m2
                classe = True
            n = appr.propager(c, lot, compta._ensemble(c), motifs)
            appr.fermer_lot(c, lot)
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    finally:
        c.close()
    journal.log(path, "rapprochement_confirme", compteur=(1 if classe else 0) + n)
    return dict(code="ok", compte=compte, classe=classe, propages=n, lot=lot)


def pas_le_meme(path, mouvement_id, cle_gl):
    """« Pas le même » : le couple (tiers de la ligne, tiers du grand livre proposé) n'est plus proposé (empreinte gardée dans fin_reglage, aucun nom).
    -> dict(code). Codes : ok, mouvement_inconnu, mouvement_ventile, sans_proposition."""
    al = compta.alignements(path)
    c = compta._open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            code, l = _ligne_seule(c, mouvement_id, al)
            if code == "ok" and (not l["proposition"] or l["proposition"]["cle"] != (cle_gl or "")):
                code = "sans_proposition"
            if code != "ok":
                c.execute("ROLLBACK")
                return dict(code=code)
            c.execute("INSERT OR REPLACE INTO fin_reglage(cle,valeur) VALUES(?,?)", (_cle_refus(l["tiers_cle"], l["sens"], cle_gl), appr._now()))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    finally:
        c.close()
    journal.log(path, "rapprochement_ecarte", compteur=1)
    return dict(code="ok")


def proposer_a_nouveau(path, mouvement_id, cle_gl):
    """Défait « Pas le même » pour le couple (tiers de la ligne, `cle_gl`). -> dict(code) : ok, mouvement_inconnu, mouvement_ventile, pas_ecarte."""
    al = compta.alignements(path)
    c = compta._open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            code, l = _ligne_seule(c, mouvement_id, al)
            if code == "ok" and not any(x["cle"] == (cle_gl or "") for x in l["ecartes"]):
                code = "pas_ecarte"
            if code != "ok":
                c.execute("ROLLBACK")
                return dict(code=code)
            c.execute("DELETE FROM fin_reglage WHERE cle=?", (_cle_refus(l["tiers_cle"], l["sens"], cle_gl),))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    finally:
        c.close()
    journal.log(path, "rapprochement_remis", compteur=1)
    return dict(code="ok")


def comptages(path, annee=None):
    """Pour le superviseur : NOMBRES seulement (aucun nom, montant, date, libellé ni numéro de compte ; les écarts par CLASSE de compte, premier chiffre).
    -> dict(mouvements, comme, different, nouveau, a_classer, écarts par classes et par origine, tiers connus / nouveaux, règles alignées…)."""
    d = relecture(path, annee, "tous")
    lignes = d["lignes"]
    par_source = lambda etat: dict(Counter("vous" if l["humain"] else ("relie" if l["source"] == "relié à une facture" else "regle") for l in lignes if l["etat"] == etat))  # noqa: E731
    tiers = lambda etat: len({(l["tiers_cle"] or ("#%d" % l["id"]), l["sens"]) for l in lignes if l["etat"] == etat})                                                   # noqa: E731
    return dict(grand_livre_precedent=bool(d["grands_livres"]), mouvements=d["total"], **d["compteurs"],
                different_par_classes=d["ecarts_par_classes"], different_par_origine=par_source("different"), comme_par_origine=par_source("comme"),
                nouveau_par_origine=par_source("nouveau"), tiers_connus=len({(l["tiers_cle"], l["sens"]) for l in lignes if l["fid"]}),
                tiers_nouveaux=tiers("nouveau"), a_classer_avec_compte_fiduciaire=sum(1 for l in lignes if l["etat"] == "a_classer" and l["fid"] and l["fid"]["compte"]),
                nouveau_regle_alignee=sum(1 for l in lignes if l["etat"] == "nouveau" and "habituel" in l["source"]),
                nouveau_differents_de_la_regle_alignee=sum(1 for l in lignes if l["etat"] == "nouveau" and l["cible"]),
                boutons_classer_comme_la_fiduciaire=d["boutons"], regles_de_base_alignees=len(d["alignements"]), incoherences_du_grand_livre=len(d["incoherences"]),
                rapprochements_proposes=d["rapprochements"], rapprochements_proposes_tiers=d["rapprochements_tiers"],
                rapprochements_proposes_compte_different=sum(1 for l in lignes if l["proposition"] and l["compte"] and l["compte"] != l["proposition"]["fid"]["compte"]),
                rapprochements_relies=d["relies"], rapprochements_ecartes=len(d["ecartes"]))
