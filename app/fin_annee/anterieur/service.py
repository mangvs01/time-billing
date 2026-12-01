"""BILL-RC54 — exercices précédents dans fin-annee.db : dépôt des comptes annuels et des grands livres de la fiduciaire (PDF avec texte), contrôle, reprise
des soldes d'ouverture de l'année suivante, colonnes de comparaison, classement appris des tiers d'après les grands livres, incohérences du classement passé,
règlements de l'exercice précédent.

Garanties : le PDF n'est JAMAIS gardé (ni dans la base, ni ailleurs) : seules les lignes lues le sont, dans fin-annee.db ; rien n'est corrigé en silence (actif ≠ passif,
compte qui ne boucle pas, même tiers dans des comptes différents : listés) ; une saisie manuelle des soldes d'ouverture passe TOUJOURS avant un solde repris ;
aucune IA, aucun réseau ; journal : codes, compteurs et empreinte SHA-256 du fichier seulement."""
import hashlib
import re
import sqlite3
from collections import Counter
from datetime import datetime, timezone

from .. import journal
from ..comptabilite import plan as planlib
from ..importation import tiers as tierslib
from ..importation.modele import ErreurFormat
from ..importation.releve_pdf import norme
from . import comptes_annuels as calib, document, grand_livre as gllib

TAILLE_MAX = 20 * 1024 * 1024
MESSAGES = {
    "fichier_vide": "Le fichier est vide.", "fichier_trop_volumineux": "Le fichier dépasse 20 Mo.",
    "pas_un_pdf": "Ce fichier n'est pas un PDF : déposer le PDF des comptes annuels (bilan et compte de résultat) ou du grand livre remis par la fiduciaire.",
    "pdf_illisible": "Le PDF n'a pas pu être lu (fichier abîmé ou d'une forme inattendue).",
    "pdf_sans_texte": "Ce PDF ne contient pas de texte (document scanné) : il ne peut pas être lu. Demander à la fiduciaire le PDF d'origine (exporté du logiciel comptable).",
    "pdf_protege": "Ce PDF est protégé par un mot de passe : il ne peut pas être lu.",
    "pdf_trop_de_pages": "Le PDF est trop long.",
    "document_non_reconnu": "Je ne reconnais ni un bilan (« Bilan au … » ou « Bilan » avec « Actif » et « Passif »), ni un grand livre (« Compte 1020 … » ou « Extrait de compte » puis les colonnes Date, Libellé, Débit, Crédit, Solde). Rien n'a été enregistré.",
    "annee_illisible": "L'exercice (l'année) du document n'a pas pu être lu. Rien n'a été enregistré.",
    "deja_depose": "Ce document a déjà été déposé (même fichier) : rien de nouveau.",
}

# Postes d'un bilan / compte de résultat suisse (CO art. 959a et 959b) -> compte du plan de départ. Lecture par mots du libellé (norme : sans accents, minuscules) ;
# le premier motif qui correspond gagne ; rien ne correspond -> pas de compte (la personne choisit, ou le poste reste hors reprise).
POSTES = (
    ("actif", r"ducroire|correction de valeur sur creances", "1109"),
    ("actif", r"creances resultant (de|des) (ventes|prestations)|creances clients|debiteurs|forderungen aus lieferungen", "1100"),
    ("actif", r"travaux en cours|prestations de services non facturees|non factur", "1280"),
    ("actif", r"actifs? de regularisation|comptes de regularisation|rechnungsabgrenzung|charges payees d'avance", "1300"),
    ("actif", r"impot anticipe|autres creances", "1176"),
    ("actif", r"vehicules?", "1530"),
    ("actif", r"informatique|machines de bureau", "1520"),
    ("actif", r"mobilier|installations", "1510"),
    ("actif", r"immobilisations corporelles|machines|appareils", "1500"),
    ("actif", r"liquidites|tresorerie|banques?|avoirs bancaires|postfinance|flussige mittel|\bubs\b", "1020"),
    ("actif", r"caisse", "1000"),
    ("passif", r"dettes resultant (d'achats|des achats)|creanciers|fournisseurs|verbindlichkeiten aus lieferungen", "2000"),
    ("passif", r"assurances sociales|institutions de prevoyance", "2270"),
    ("passif", r"impots? directs?|impots? a payer", "2208"),
    ("passif", r"impot anticipe", "2206"),
    ("passif", r"dividendes?", "2261"),
    ("passif", r"compte courant (de l'|d'un )?actionnaire|compte courant associe", "2850"),
    ("passif", r"passifs? de regularisation|provisions a court terme|impots courus|rechnungsabgrenzung", "2300"),
    ("passif", r"autres dettes a court terme|dettes a court terme", "2210"),
    ("passif", r"dettes financieres a long terme|dettes a long terme|emprunts?|prets?", "2400"),
    ("passif", r"provisions", "2600"),
    ("passif", r"capital-actions|capital social|capital-social|aktienkapital|stammkapital", "2800"),
    ("passif", r"reserves? legales? issues? du capital", "2900"),
    ("passif", r"reserves? legales? issues? du benefice|reserve legale|reserves? legales?", "2950"),
    ("passif", r"(benefice|perte|resultat)s? (reporte|au bilan)|report (de|du) (benefice|resultat)|gewinnvortrag|bilanzgewinn", "2970"),
    ("passif", r"(benefice|perte|resultat) (net )?de l'exercice|jahresgewinn|jahresverlust", "2970"),
    ("resultat", r"reductions? de produits|pertes sur debiteurs", "3800"),
    ("resultat", r"variation des (travaux|prestations)", "3900"),
    ("resultat", r"autres produits", "3600"),
    ("resultat", r"chiffre d'affaires|produits? (nets? )?des? (ventes|prestations)|honoraires|produits d'exploitation", "3400"),
    ("resultat", r"prestations de tiers|sous-traitance", "4400"),
    ("resultat", r"charges de materiel|achats? de marchandises", "4000"),
    ("resultat", r"charges sociales|assurances sociales", "5700"),
    ("resultat", r"prevoyance professionnelle|\blpp\b", "5720"),
    ("resultat", r"autres charges de personnel", "5800"),
    ("resultat", r"charges de personnel|salaires", "5000"),
    ("resultat", r"loyers?|charges de locaux", "6000"),
    ("resultat", r"entretien|reparations", "6100"),
    ("resultat", r"vehicules?|transports?", "6200"),
    ("resultat", r"assurances", "6300"),
    ("resultat", r"energie", "6400"),
    ("resultat", r"frais d'administration|charges d'administration|administration", "6500"),
    ("resultat", r"informatique", "6570"),
    ("resultat", r"publicite|marketing", "6600"),
    ("resultat", r"amortissements?", "6800"),
    ("resultat", r"charges financieres|interets? debiteurs?", "6900"),
    ("resultat", r"produits financiers|interets? crediteurs?", "6950"),
    ("resultat", r"frais bancaires", "6940"),
    ("resultat", r"autres charges d'exploitation|charges d'exploitation", "6700"),
    ("resultat", r"charges hors exploitation", "8000"),
    ("resultat", r"produits hors exploitation", "8100"),
    ("resultat", r"exceptionnel", "8500"),
    ("resultat", r"impots? (directs?|sur le benefice)|impots?", "8900"),
)
# mots qui ne disent rien du tiers dans un libellé de grand livre (« Salaire novembre Jean Exemple » -> « jean exemple »)
BRUIT = frozenset("""janvier fevrier mars avril mai juin juillet aout septembre octobre novembre decembre januar februar marz april juni juli august oktober dezember
january february march june july october december jan fev feb mar avr apr jun jul aou aug sep sept oct nov dec trimestre trim quartal semestre annee annuel annuelle
facture factures rechnung invoice paiement paiements zahlung payment versement virement ordre salaire salaires lohn salary loyer miete prime primes cotisation cotisations
acompte acomptes decompte abrechnung remboursement frais note notes de du des la le les et pour par sur au aux en no nr ref reference""".split())
COMPTES_BANQUE = ("10",)                      # un compte de liquidités n'apprend rien (c'est l'autre côté de chaque paiement)


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _open(path):
    c = sqlite3.connect(path, timeout=15, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c


def message(code):
    return MESSAGES.get(code, "Document refusé (code %s)." % code)


# BILL-RC54-GL : libellés bancaires du grand livre de la fiduciaire (forme relevée sur le vrai grand livre 2025, structure masquée) : « TIERS/ MOTIF »,
# « TIERS - MOTIF », « SOCIÉTÉ/ F : 2025-3 - CLIENT » (encaissement d'une facture de vente : le tiers est le CLIENT, après le numéro de facture).
_RE_GL_FACTURE = re.compile(r"^.{1,60}?/\s*(?:f|fact|facture|rg|rechnung|re)\.?\s*:?\s*[0-9][0-9a-z./-]*\s+-\s+(?P<client>.+)$", re.I)
_RE_GL_SLASH = re.compile(r"^(?P<tiers>[^/]{2,80}?)\s*/\s+\S")
_RE_GL_TIRET = re.compile(r"^(?P<tiers>.{2,80}?)\s+[-–]\s+\S")


def tiers_libelle_gl(libelle):
    """Libellé d'une écriture de grand livre -> (nom du tiers, encaissement de facture ?) d'après les formes « TIERS/ MOTIF », « TIERS - MOTIF »,
    « SOCIÉTÉ/ F : n - CLIENT » ; (None, False) si aucune forme ne correspond (le libellé entier sert alors, voir `cle_gl`)."""
    s = re.sub(r"\s+", " ", (libelle or "")).strip()
    m = _RE_GL_FACTURE.match(s)
    if m:
        client = re.split(r"\s+[-–]\s+", m.group("client"))[0].strip(" -–")
        return (client or None), bool(client)
    for rx in (_RE_GL_SLASH, _RE_GL_TIRET):
        m = rx.match(s)
        if m and re.search(r"[^\W\d_]{2}", m.group("tiers")):
            return m.group("tiers").strip(" -–/"), False
    return None, False


def tiers_gl(libelle):
    """Clé de tiers d'une écriture de grand livre : le tiers de la forme reconnue (`tiers_libelle_gl`), sinon les mots du libellé (`cle_gl`)."""
    nom, _ = tiers_libelle_gl(libelle)
    return (cle_gl(nom) if nom else None) or cle_gl(libelle)


def cle_gl(libelle):
    """Libellé d'une écriture de grand livre -> clé de tiers (mots du nom, sans mois, numéros, ni mots de paiement). None si rien ne reste."""
    k = tierslib.cle(libelle or "")
    if not k:
        return None
    mots = [m for m in k.split() if m not in BRUIT]
    return " ".join(mots)[:80] or None


def compte_pour_poste(section, libelle, numero, comptes):
    """Compte du plan pour une ligne lue : le numéro s'il existe dans le plan (ou comme numéro fiduciaire), sinon le poste reconnu par ses mots, sinon None."""
    if numero:
        if numero in comptes["numeros"]:
            return numero
        if numero in comptes["fiduciaires"]:
            return comptes["fiduciaires"][numero]
    n = norme(libelle)
    for s, motif, compte in POSTES:
        if (s == section or (s == "resultat" and section == "resultat")) and re.search(motif, n) and compte in comptes["numeros"]:
            return compte
    return None


def _comptes(c):
    return dict(numeros={r[0] for r in c.execute("SELECT numero FROM fin_compte")},
                fiduciaires={r[0]: r[1] for r in c.execute("SELECT numero_fiduciaire, numero FROM fin_compte WHERE numero_fiduciaire IS NOT NULL")})


def _annee_entete(doc):
    for l in list(doc.lignes())[:40]:
        m = re.search(r"(?:exercice|comptes annuels|geschaftsjahr|jahresrechnung|grand livre|hauptbuch|annee)\D{0,20}((?:19|20)[0-9]{2})\b", norme(l.texte))
        if m:
            return int(m.group(1))
    return None


# ------------------------------------------------------------------------------------------------------------------------- dépôt
def deposer(path, octets):
    """Lit le PDF, le reconnaît (comptes annuels ou grand livre), l'enregistre (lignes lues seulement) avec son contrôle. Tout ou rien.
    -> dict(ok, code, texte, document_id, genre, annee, controle, ecart, nb_lignes, nb_non_comprises)."""
    from ..comptabilite import service as compta
    compta.initialiser(path)
    sha = hashlib.sha256(octets or b"").hexdigest()

    def refus(code):
        journal.log(path, "anterieur_rejete", compteur=1, empreinte=sha)
        return dict(ok=False, code=code, texte=message(code))
    if not octets:
        return refus("fichier_vide")
    if len(octets) > TAILLE_MAX:
        return refus("fichier_trop_volumineux")
    try:
        doc = document.lire_pdf(octets)
    except ErreurFormat as e:
        return refus(str(e) if str(e) in MESSAGES else "pdf_illisible")
    gl = gllib.lire_grand_livre(doc)
    genre = None
    if gl.comptes and sum(len(k.ecritures) for k in gl.comptes.values()):
        genre = "grand_livre"
    else:
        ca = calib.lire_comptes_annuels(doc)
        if ca.de("bilan") and (ca.de("bilan", "actif") or ca.de("bilan", "passif")):
            genre = "comptes_annuels"
    if genre is None:
        return refus("document_non_reconnu")
    if genre == "grand_livre":
        dates = sorted(e.date for _, e in gl.ecritures())
        annee = int((gl.date_fin or dates[-1])[:4]) if (gl.date_fin or dates) else _annee_entete(doc)
    else:
        annee = int(ca.date_cloture[:4]) if ca.date_cloture else _annee_entete(doc)
    if not annee or not 2000 <= annee <= 2100:
        return refus("annee_illisible")
    c = _open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            if c.execute("SELECT 1 FROM fin_anterieur_document WHERE sha256=?", (sha,)).fetchone():
                c.execute("ROLLBACK")
                return dict(ok=False, code="deja_depose", texte=message("deja_depose"))
            if genre == "grand_livre":
                res = _enregistrer_gl(c, gl, annee, sha)
            else:
                res = _enregistrer_ca(c, ca, annee, sha)
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    finally:
        c.close()
    journal.log(path, "anterieur_depose", compteur=res["nb_lignes"], empreinte=sha)
    if genre == "grand_livre":
        n = aligner_chemin(path)
        if n:
            journal.log(path, "regles_grand_livre", compteur=n)
        res["regles"] = n
        # BILL-RC54-GL : les règles reprises s'appliquent tout de suite aux mouvements déjà importés pas encore classés ou seulement proposés (jamais à un classement
        # confirmé par vous ni à un classement déjà posé par une règle)
        res["classes"] = compta.appliquer_tiers(path, aussi_a_valider=True) if n else 0
    res.update(ok=True, code="ok", genre=genre, annee=annee)
    return res


def _enregistrer_ca(c, ca, annee, sha):
    comptes = _comptes(c)
    controle, ecart = calib.controle_bilan(ca)          # BILL-RC54-GL : actif = passif, ou = passif + « Résultat de l'exercice » imprimé après le total du passif (forme D/C)
    did = c.execute("""INSERT INTO fin_anterieur_document(genre,annee,sha256,nb_lignes,nb_non_comprises,controle,ecart,repris,depose_le) VALUES('comptes_annuels',?,?,0,?,?,?,0,?)""",
                    (annee, sha, len(ca.non_comprises), controle, ecart, _now())).lastrowid
    rang = 0
    for l in ca.lignes:
        if l.nature == "titre" or l.section not in ("bilan", "resultat") or (l.montant is None and l.precedent is None):
            continue
        section = l.cote if l.section == "bilan" else "resultat"
        if section not in ("actif", "passif", "resultat"):
            continue
        rang += 1
        numero = l.numero if l.numero and re.fullmatch(r"[0-9.]{3,12}", l.numero) else None
        compte = compte_pour_poste(section, l.libelle, numero, comptes) if l.nature in ("compte", "poste", "resultat") else None
        c.execute("""INSERT INTO fin_anterieur_poste(document_id,rang,section,numero,libelle,nature,montant,precedent,compte) VALUES(?,?,?,?,?,?,?,?,?)""",
                  (did, rang, section, numero, (l.libelle or "?")[:160], l.nature if l.nature in ("compte", "poste", "total", "resultat") else "poste", l.montant, l.precedent, compte))
    c.execute("UPDATE fin_anterieur_document SET nb_lignes=? WHERE id=?", (rang, did))
    return dict(document_id=did, controle=controle, ecart=ecart, nb_lignes=rang, nb_non_comprises=len(ca.non_comprises))


def _section_compte(numero, solde):
    k = numero[0]
    if k == "1":
        return "actif"
    if k == "2":
        return "passif"
    return "resultat"


def _enregistrer_gl(c, gl, annee, sha):
    """Comptes et écritures du grand livre. Un compte absent du plan est AJOUTÉ (origine « fiduciaire ») : le plan de la société est repris du document."""
    comptes = _comptes(c)
    natures = planlib.lire_plan_pme().get("nature_par_classe", {})
    ecarts = sum(1 for k in gl.comptes.values() if not gllib.controle_compte(k)["ok"])
    diff = gl.total_debit - gl.total_credit
    controle = "ok" if not ecarts and diff == 0 else "ecart"
    did = c.execute("""INSERT INTO fin_anterieur_document(genre,annee,sha256,nb_lignes,nb_non_comprises,controle,ecart,repris,depose_le) VALUES('grand_livre',?,?,0,?,?,?,0,?)""",
                    (annee, sha, len(gl.non_comprises), controle, diff if diff else (ecarts or None), _now())).lastrowid
    rang = n = 0
    for numero, k in gl.comptes.items():
        if not re.fullmatch(r"[1-9][0-9]{2,7}", numero):
            continue
        cible = numero if numero in comptes["numeros"] else comptes["fiduciaires"].get(numero)
        if cible is None:                                                     # plan de la société repris du grand livre
            nature = natures.get(numero[0], "charge")
            c.execute("""INSERT OR IGNORE INTO fin_compte(numero,libelle,classe,nature,origine,numero_fiduciaire,libelle_fiduciaire,utilise) VALUES(?,?,?,?,'fiduciaire',?,?,1)""",
                      (numero, (k.libelle or "Compte %s" % numero)[:160], int(numero[0]), nature, numero, (k.libelle or "")[:160] or None))
            comptes["numeros"].add(numero)
            cible = numero
        section = _section_compte(numero, k.solde_calcule)
        solde = k.solde_calcule if numero[0] == "1" or numero[0] in "4568" else -k.solde_calcule     # sens naturel : actif et charges au débit, passif et produits au crédit
        ouverture = k.ouverture if k.ouverture is not None else None
        if ouverture is not None and not (numero[0] == "1" or numero[0] in "4568"):
            ouverture = -ouverture
        rang += 1
        c.execute("""INSERT INTO fin_anterieur_poste(document_id,rang,section,numero,libelle,nature,montant,precedent,compte) VALUES(?,?,?,?,?,'compte',?,?,?)""",
                  (did, rang, section, numero, (k.libelle or "Compte %s" % numero)[:160], solde, ouverture, cible))
        for e in k.ecritures:
            n += 1
            lib = " ".join(e.libelle)[:300]
            c.execute("""INSERT INTO fin_anterieur_ecriture(document_id,rang,compte,compte_libelle,date,contrepartie,libelle,debit,credit,tiers) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                      (did, n, cible, (k.libelle or "")[:160] or None, e.date, (e.cp or "")[:12] or None, lib, e.debit or 0, e.credit or 0, tiers_gl(lib)))
    c.execute("UPDATE fin_anterieur_document SET nb_lignes=? WHERE id=?", (n, did))
    return dict(document_id=did, controle=controle, ecart=diff, nb_lignes=n, nb_non_comprises=len(gl.non_comprises), comptes_en_ecart=ecarts)


# ------------------------------------------------------------------------------------------------------------------------- écran
def documents(path):
    c = _open(path)
    try:
        return [dict(r) for r in c.execute("SELECT * FROM fin_anterieur_document ORDER BY annee DESC, genre, id DESC")]
    finally:
        c.close()


def postes(path, document_id):
    c = _open(path)
    try:
        return [dict(r) for r in c.execute("""SELECT p.*, k.libelle AS compte_libelle FROM fin_anterieur_poste p LEFT JOIN fin_compte k ON k.numero=p.compte
                                              WHERE p.document_id=? ORDER BY p.rang""", (document_id,))]
    finally:
        c.close()


def reprendre(path, document_id, choix):
    """« Reprendre comme soldes d'ouverture » : `choix` = {rang: numéro de compte | ''} pour les lignes du bilan (une ligne sans compte n'est pas reprise).
    Un compte de bilan seulement (classe 1 ou 2). -> 'ok' | 'document_inconnu' | 'compte_inconnu' | 'compte_hors_bilan'."""
    c = _open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            d = c.execute("SELECT * FROM fin_anterieur_document WHERE id=?", (document_id,)).fetchone()
            if d is None:
                c.execute("ROLLBACK")
                return "document_inconnu"
            numeros = {r[0]: r[1] for r in c.execute("SELECT numero, classe FROM fin_compte")}
            for rang, compte in choix.items():
                compte = (compte or "").strip() or None
                p = c.execute("SELECT section FROM fin_anterieur_poste WHERE document_id=? AND rang=?", (document_id, rang)).fetchone()
                if p is None:
                    continue
                if compte is not None and compte not in numeros:
                    c.execute("ROLLBACK")
                    return "compte_inconnu"
                if compte is not None and p["section"] in ("actif", "passif") and numeros[compte] not in (1, 2):
                    c.execute("ROLLBACK")
                    return "compte_hors_bilan"
                c.execute("UPDATE fin_anterieur_poste SET compte=? WHERE document_id=? AND rang=?", (compte, document_id, rang))
            c.execute("UPDATE fin_anterieur_document SET repris=1 WHERE id=?", (document_id,))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    finally:
        c.close()
    journal.log(path, "anterieur_repris", compteur=len(choix))
    return "ok"


def ne_plus_reprendre(path, document_id):
    c = _open(path)
    try:
        n = c.execute("UPDATE fin_anterieur_document SET repris=0 WHERE id=? AND repris=1", (document_id,)).rowcount
    finally:
        c.close()
    return bool(n)


def supprimer(path, document_id):
    """Retire le document et ses lignes (les règles reprises du grand livre restent : elles se désactivent dans « Tiers et règles »)."""
    c = _open(path)
    try:
        n = c.execute("DELETE FROM fin_anterieur_document WHERE id=?", (document_id,)).rowcount
    finally:
        c.close()
    if n:
        journal.log(path, "anterieur_supprime", compteur=n)
    return bool(n)


# ------------------------------------------------------------------------------------------------------------------------- soldes d'ouverture et comparaison
def _lignes_bilan(c, document_id):
    """Lignes du bilan d'un document qui comptent : les comptes numérotés s'il y en a (sinon les postes) ; jamais les totaux."""
    rows = c.execute("SELECT * FROM fin_anterieur_poste WHERE document_id=? AND section IN ('actif','passif')", (document_id,)).fetchall()
    comptes = [r for r in rows if r["nature"] == "compte"]
    if comptes:                                     # BILL-RC54-GL : « Résultat de l'exercice » (sans numéro) compte aussi à côté des comptes numérotés (forme D/C)
        return comptes + [r for r in rows if r["nature"] == "resultat"]
    return [r for r in rows if r["nature"] in ("poste", "resultat")]


def ouverture_reprise(c, annee):
    """{compte: montant dans le sens naturel} repris du bilan de l'exercice `annee - 1` (document « repris » ; comptes annuels d'abord, sinon grand livre).
    Le bénéfice de l'exercice précédent est rangé au bénéfice reporté (2970). {} si rien n'est repris."""
    try:
        docs = c.execute("SELECT * FROM fin_anterieur_document WHERE annee=? AND repris=1 ORDER BY genre='comptes_annuels' DESC, id DESC", (annee - 1,)).fetchall()
    except sqlite3.Error:
        return {}
    if not docs:
        return {}
    out = {}
    for r in _lignes_bilan(c, docs[0]["id"]):
        if r["compte"] and r["montant"] is not None and r["compte"][0] in "12":
            out[r["compte"]] = out.get(r["compte"], 0) + r["montant"]
    return {k: v for k, v in out.items() if v}


def ouverture_reprise_chemin(path, annee):
    c = _open(path)
    try:
        return ouverture_reprise(c, annee)
    finally:
        c.close()


def comparaison(path, annee):
    """Colonnes de comparaison : {compte: {année: montant (sens naturel)}} pour les deux exercices avant `annee`, d'après les documents déposés (comptes annuels, sinon
    grand livre ; la colonne « exercice précédent » d'un document sert à l'année d'avant s'il n'y a rien d'autre)."""
    c = _open(path)
    try:
        out = {}
        for a in (annee - 1, annee - 2):
            docs = c.execute("SELECT * FROM fin_anterieur_document WHERE annee=? ORDER BY genre='comptes_annuels' DESC, id DESC", (a,)).fetchall()
            source, colonne = (docs[0], "montant") if docs else (None, None)
            if source is None:
                suiv = c.execute("SELECT * FROM fin_anterieur_document WHERE annee=? AND genre='comptes_annuels' ORDER BY id DESC", (a + 1,)).fetchall()
                source, colonne = (suiv[0], "precedent") if suiv else (None, None)
            if source is None:
                continue
            rows = c.execute("SELECT * FROM fin_anterieur_poste WHERE document_id=?", (source["id"],)).fetchall()
            numerotes = any(r["nature"] == "compte" for r in rows)
            for r in rows:
                if not r["compte"] or r[colonne] is None or r["nature"] == "total" or (numerotes and r["nature"] != "compte"):
                    continue
                d = out.setdefault(r["compte"], {})
                d[a] = d.get(a, 0) + r[colonne]
        return out
    finally:
        c.close()


# ------------------------------------------------------------------------------------------------------------------------- classement appris des grands livres
COMPTES_VENTES = ("30", "31", "32", "33", "34")     # ventes et prestations : un encaissement de facture y passé par la fiduciaire va en Débiteurs (1100) ici


def _cible_cp(c):
    """{numéro lu dans le grand livre: compte du plan} (numéro du plan, ou numéro de la fiduciaire rattaché à un compte du plan)."""
    out = {r[0]: r[0] for r in c.execute("SELECT numero FROM fin_compte")}
    for r in c.execute("SELECT numero_fiduciaire, numero FROM fin_compte WHERE numero_fiduciaire IS NOT NULL"):
        out.setdefault(r[0], r[1])
    return out


def _ecritures_banque(c):
    """Écritures des grands livres qui disent où va un paiement, en détail -> [dict(annee, tiers, sens, compte, brut, libelle, montant)] :
    `compte` = compte équivalent ICI (None si la fiduciaire l'a passé dans un produit qui ne peut pas recevoir un encaissement dans Time Billing), `brut` = compte
    de la fiduciaire (rattaché au plan), `tiers` peut être None (libellé sans nom), `montant` en centimes (positif).

    BILL-RC54-GL : quand le grand livre a une colonne Contre-partie sur le compte BANCAIRE (forme « Extrait de compte »), ce sont les écritures de la banque qui
    parlent : tiers tiré du libellé (« TIERS/ MOTIF », « TIERS - MOTIF », « SOCIÉTÉ/ F : n - CLIENT ») -> compte de CONTRE-PARTIE ; débit de la banque = encaissement,
    crédit = paiement. Un encaissement que la fiduciaire a passé en ventes (classe 3) va ici aux Débiteurs (1100) : dans Time Billing la facture compte déjà le produit.
    Contre-partie de bilan d'ouverture (classe 9), autre compte de liquidités, ou absente : ignorée.
    Sinon (grand livre sans contre-partie sur la banque) : écritures des comptes hors liquidités dont l'autre côté est la banque (lecture d'origine)."""
    cible = _cible_cp(c)
    par_doc = {}
    for r in c.execute("""SELECT d.annee, e.* FROM fin_anterieur_ecriture e JOIN fin_anterieur_document d ON d.id=e.document_id WHERE d.genre='grand_livre'
                          ORDER BY e.document_id, e.rang"""):
        par_doc.setdefault(r["document_id"], []).append(r)
    out = []
    for rows in par_doc.values():
        banque = [r for r in rows if r["compte"].startswith(COMPTES_BANQUE) and r["contrepartie"] and not r["contrepartie"].startswith(COMPTES_BANQUE)]
        if banque:
            for r in banque:
                cp = cible.get(r["contrepartie"])
                if not cp or cp[0] == "9" or cp.startswith(COMPTES_BANQUE):
                    continue
                if r["debit"] and not r["credit"]:
                    sens = "credit"                                              # la banque reçoit : encaissement
                elif r["credit"] and not r["debit"]:
                    sens = "debit"
                else:
                    continue
                equivalent = cp
                if sens == "credit" and cp[0] == "3":
                    # vente encaissée -> Débiteurs ; autre produit encaissé : pas d'équivalent (un encaissement ne va jamais en produit ici)
                    equivalent = "1100" if cp.startswith(COMPTES_VENTES) else None
                out.append(dict(annee=r["annee"], tiers=r["tiers"], sens=sens, compte=equivalent, brut=cp, libelle=r["libelle"] or "", montant=r["debit"] or r["credit"]))
            continue
        for r in rows:
            if r["compte"].startswith(COMPTES_BANQUE):
                continue
            if r["contrepartie"] and not r["contrepartie"].startswith(COMPTES_BANQUE):
                continue
            if r["debit"] and not r["credit"]:
                sens = "debit"
            elif r["credit"] and not r["debit"]:
                sens = "credit"
            else:
                continue
            if not r["contrepartie"]:                                           # sans C/P : une facture émise (1100 au débit) n'est pas un paiement
                if r["compte"].startswith("11") and sens == "debit":
                    continue
                if r["compte"].startswith("2") and sens == "credit":
                    continue
            out.append(dict(annee=r["annee"], tiers=r["tiers"], sens=sens, compte=r["compte"], brut=r["compte"], libelle=r["libelle"] or "", montant=r["debit"] or r["credit"]))
    return out


def _ecritures_utiles(c):
    """Écritures des grands livres qui apprennent une règle de tiers -> [(année, clé tiers, sens du paiement, compte)] (celles qui ont un tiers et un compte
    équivalent ici ; voir `_ecritures_banque`)."""
    return [(e["annee"], e["tiers"], e["sens"], e["compte"]) for e in _ecritures_banque(c) if e["tiers"] and e["compte"]]


def incoherences(path):
    """Même tiers classé dans des comptes différents (d'une année à l'autre ou dans la même année) : listé, jamais corrigé.
    -> [dict(tiers, sens, par_annee={année: [comptes]}, nombres={année: {compte: nombre d'écritures}}, retenu=compte de la règle ou None)]."""
    c = _open(path)
    try:
        groupes = {}
        for annee, t, sens, compte in _ecritures_utiles(c):
            groupes.setdefault((t, sens), {}).setdefault(annee, Counter())[compte] += 1
        out = []
        for (t, sens), par in sorted(groupes.items()):
            tous = set().union(*par.values())
            if len(tous) > 1:
                recente = max(par)
                out.append(dict(tiers=t, sens=sens, par_annee={a: sorted(v) for a, v in sorted(par.items(), reverse=True)},
                                nombres={a: dict(v.most_common()) for a, v in sorted(par.items(), reverse=True)}, retenu=_majoritaire(par[recente])))
        return out
    finally:
        c.close()


def _majoritaire(compteur):
    """Compte choisi par plus de la moitié des écritures (règle « le plus fréquent », jamais une égalité ni une simple pluralité), ou None."""
    if not compteur:
        return None
    compte, n = compteur.most_common(1)[0]
    return compte if 2 * n > sum(compteur.values()) else None


def _index(utiles):
    index = {}
    for i, (annee, t, sens, compte) in enumerate(utiles):
        mots = frozenset(t.split())
        for m in mots:
            index.setdefault((m, sens), []).append((annee, mots, compte, i))
    return index


def _appui(index, cle, sens):
    """Écritures des grands livres d'un tiers : d'abord celles dont le tiers contient TOUS les mots de sa clé (hors mots vides) ; à défaut (BILL-RC54-GL), celles dont
    le tiers, plus court, est tout entier dans la clé (« Swisscom » au grand livre, « Swisscom (Schweiz) AG » au relevé) et porte au moins un mot de 4 lettres.
    L'année la plus récente qui en a décide. -> (année, Counter {compte: nombre}) ou None."""
    mots = frozenset((cle or "").split()) - BRUIT                        # « Gérance du Lac » : les mêmes petits mots sont retirés des deux côtés
    if not mots:
        return None
    premiers = index.get((next(iter(sorted(mots))), sens), [])
    cand = [(a, k) for a, ms, k, _ in premiers if mots <= ms]
    if not cand:
        vus = {}
        for m in mots:
            for a, ms, k, i in index.get((m, sens), []):
                if ms <= mots and any(len(x) >= 4 for x in ms):
                    vus[i] = (a, k)
        cand = list(vus.values())
    if not cand:
        return None
    recente = max(a for a, _ in cand)
    return recente, Counter(k for a, k in cand if a == recente)


def appuis(path):
    """BILL-RC54-GL — pour l'écran « Tiers et règles » : {(clé, sens): dict(annee, compte, n, total)} des règles reprises du grand livre (année du grand livre,
    compte le plus fréquent, nombre d'écritures qui le donnent, nombre d'écritures du tiers)."""
    c = _open(path)
    try:
        index = _index(_ecritures_utiles(c))
        out = {}
        for r in c.execute("SELECT cle, sens FROM fin_regle_tiers WHERE source='grand_livre' AND genre='nom'"):
            a = _appui(index, r["cle"], r["sens"])
            if a:
                compte, n = a[1].most_common(1)[0]
                out[(r["cle"], r["sens"])] = dict(annee=a[0], compte=compte, n=n, total=sum(a[1].values()))
        return out
    except sqlite3.Error:
        return {}
    finally:
        c.close()


def aligner(c):
    """Dans la transaction ouverte : pour chaque tiers des mouvements importés qui n'a encore aucune règle (apprise ou reprise), cherche ses écritures dans les grands
    livres (mots du tiers tous présents dans le tiers de l'écriture) ; l'année la plus récente qui en a décide ; le compte choisi par PLUS DE LA MOITIÉ de ses écritures
    -> règle « grand_livre » (visible, modifiable, désactivable ; BILL-RC54-GL : « le compte le plus fréquent ») ; égalité ou dispersion -> rien (incohérence listée).
    -> nombre de règles créées."""
    utiles = _ecritures_utiles(c)
    if not utiles:
        return 0
    index = _index(utiles)
    existantes = {(r[0], r[1], r[2]) for r in c.execute("SELECT genre, cle, sens FROM fin_regle_tiers")}
    from ..comptabilite import apprentissage as appr
    plan_ok = {r[0]: r[1] for r in c.execute("SELECT numero, utilise FROM fin_compte")}
    vus, n = set(), 0
    for r in c.execute("SELECT libelle, contrepartie, montant_centimes FROM fin_mouvement WHERE id NOT IN (SELECT parent_id FROM fin_sous_mouvement)").fetchall():
        t = appr.tiers_de(r)
        sens = appr.sens_de(r["montant_centimes"])
        if not t.cle or len(t.cle) < 3 or (t.cle, sens) in vus:
            continue
        vus.add((t.cle, sens))
        if ("nom", t.cle, sens) in existantes:
            continue
        a = _appui(index, t.cle, sens)
        compte = _majoritaire(a[1]) if a else None
        if compte is None:
            continue
        if not plan_ok.get(compte) or appr.verifier_compte(c, -1 if sens == "debit" else 1, compte):
            continue
        maintenant = _now()
        c.execute("INSERT OR IGNORE INTO fin_regle_tiers(genre,cle,sens,compte,source,nom,active,cree_le,maj_le) VALUES('nom',?,?,?,'grand_livre',?,1,?,?)",
                  (t.cle, sens, compte, (t.nom or t.cle)[:80], maintenant, maintenant))
        existantes.add(("nom", t.cle, sens))
        n += 1
    return n


def aligner_chemin(path):
    c = _open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            n = aligner(c)
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
        return n
    finally:
        c.close()


# ------------------------------------------------------------------------------------------------------------------------- règles de base alignées sur la fiduciaire
ALIGNEMENT_MIN = 2              # BILL-RC54-RELECTURE : au moins 2 écritures de la fiduciaire pour qu'une règle de base suive son habitude (une seule ne fait pas une habitude)


class _Ecr:
    """Écriture de grand livre vue par le moteur de règles (mêmes champs qu'un mouvement ; pas de tiers : seuls les mots du libellé comptent)."""
    __slots__ = ("identifiant", "libelle", "contrepartie", "reference", "montant_centimes", "tiers_iban", "tiers_cle")

    def __init__(self, libelle, montant):
        self.identifiant, self.libelle, self.contrepartie, self.reference, self.montant_centimes = "gl", libelle, None, None, montant
        self.tiers_iban = self.tiers_cle = None


def nom_regle(regle_id):
    """« b-frais-ubs » -> « frais ubs » (nom lisible d'une règle de base)."""
    return (regle_id or "")[2:].replace("-", " ") if (regle_id or "").startswith("b-") else (regle_id or "")


def alignement_base(c, regles, categories):
    """BILL-RC54-RELECTURE — règles de base alignées sur la fiduciaire. Chaque écriture bancaire des grands livres déposés passe dans les règles de base `regles`
    (dans leur ordre : la première qui s'applique la « prend », mêmes mots, même sens). Pour une règle qui propose X, si la fiduciaire a rangé ses écritures
    (année la plus récente) dans Y ≠ X pour PLUS DE LA MOITIÉ d'entre elles et au moins ALIGNEMENT_MIN fois, que Y est un compte du plan de MÊME NATURE que X
    (charge / charge…), utilisé, et qu'il peut recevoir ce sens de mouvement ici, la règle propose Y. Sans grand livre : {} (rien ne change).
    -> {identifiant de règle: dict(compte=Y, initial=X, n, total, annee)}."""
    try:
        ecritures = _ecritures_banque(c)
    except sqlite3.Error:
        return {}
    if not ecritures or not regles:
        return {}
    from ..comptabilite import apprentissage as appr, categorisation as cat
    par_regle = {}
    for e in ecritures:
        if not e["compte"] or not e["montant"]:
            continue
        t = _Ecr(e["libelle"], -e["montant"] if e["sens"] == "debit" else e["montant"])
        r = next((g for g in regles if cat.regle_applicable(g, t)), None)
        if r is not None:
            par_regle.setdefault(r.id, {}).setdefault(e["annee"], Counter())[e["compte"]] += 1
    out = {}
    for r in regles:
        p = par_regle.get(r.id)
        if not p:
            continue
        annee = max(p)
        y = _majoritaire(p[annee])
        if y is None or y == r.categorie or p[annee][y] < ALIGNEMENT_MIN:
            continue
        kx, ky = categories.get(r.categorie), categories.get(y)
        if kx is None or ky is None or kx.nature != ky.nature:
            continue
        if any(appr.verifier_compte(c, -1 if s == "debit" else 1, y) for s in ((r.sens,) if r.sens else ("debit", "credit"))):
            continue
        out[r.id] = dict(compte=y, initial=r.categorie, n=p[annee][y], total=sum(p[annee].values()), annee=annee)
    return out


# ------------------------------------------------------------------------------------------------------------------------- règlements de l'exercice précédent
def _ouvertures(c, annee):
    o = ouverture_reprise(c, annee)
    o.update({r["compte"]: r["montant"] for r in c.execute("SELECT compte, montant FROM fin_ouverture WHERE annee=?", (annee,))})     # la saisie manuelle passe avant
    return o


def proposeur(c):
    """-> fonction (ligne de mouvement -> vrai) : un encaissement (un paiement) de janvier à mars qui solde une créance (une dette) de l'exercice précédent — même montant
    que le solde d'ouverture des débiteurs (créanciers, passifs de régularisation), ou qu'une écriture de ce compte dans le grand livre de l'an dernier, ou tiers
    déjà vu dans ce compte l'an dernier — et seulement si ce solde d'ouverture existe."""
    cache = {}
    from ..comptabilite import apprentissage as appr

    def donnees(annee):
        if annee not in cache:
            o = _ouvertures(c, annee)
            montants, tiers_vus = {}, {}
            try:
                for r in c.execute("""SELECT e.compte, e.debit, e.credit, e.tiers FROM fin_anterieur_ecriture e JOIN fin_anterieur_document d ON d.id=e.document_id
                                      WHERE d.genre='grand_livre' AND d.annee=?""", (annee - 1,)):
                    k = r["compte"]
                    if k.startswith("11") and r["debit"]:
                        montants.setdefault(k[:4], set()).add(r["debit"])
                    if k.startswith("2") and r["credit"]:
                        montants.setdefault(k[:4], set()).add(r["credit"])
                    if r["tiers"]:
                        tiers_vus.setdefault(k[:4], set()).add(r["tiers"])
            except sqlite3.Error:
                pass
            cache[annee] = (o, montants, tiers_vus)
        return cache[annee]

    def f(r):
        d = r["date"] or ""
        if d[5:7] not in ("01", "02", "03"):
            return False
        o, montants, tiers_vus = donnees(int(d[:4]))
        m = r["montant_centimes"]
        comptes = ("1100",) if m > 0 else ("2000", "2300")
        t = None
        for k in comptes:
            if o.get(k, 0) <= 0:
                continue
            if abs(m) == o[k] or abs(m) in montants.get(k, ()):
                return True
            t = t or appr.tiers_de(r)
            mots = set(t.cle.split()) - BRUIT if t.cle else set()
            if mots and any(mots <= set(v.split()) for v in tiers_vus.get(k, ())):
                return True
        return False
    return f


def ecart_reglements(path, annee):
    """Somme des mouvements rattachés à l'exercice précédent (1100 et 2000) comparée au solde d'ouverture : -> [(compte, rattaché, ouverture)] où le rattaché dépasse."""
    c = _open(path)
    try:
        o = _ouvertures(c, annee)
        out = []
        for compte in ("1100", "2000"):
            s = c.execute("""SELECT COALESCE(SUM(ABS(m.montant_centimes)),0) FROM fin_categorisation z JOIN fin_mouvement m ON m.id=z.mouvement_id
                             WHERE z.compte=? AND z.regle='anterieur' AND m.date BETWEEN ? AND ?""", (compte, "%04d-01-01" % annee, "%04d-12-31" % annee)).fetchone()[0]
            if s and o.get(compte) is not None and s > o.get(compte, 0):
                out.append((compte, s, o.get(compte, 0)))
        return out
    finally:
        c.close()
