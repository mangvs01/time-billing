"""Service d'import des relevés UBS dans fin-annee.db : réglage du compte attendu, import idempotent en UNE transaction (tout ou rien), liste, suppression.

Garanties : le fichier d'origine n'est jamais écrit ; si on le reçoit par chemin il est SUPPRIMÉ après lecture (même refusé) ; seule l'empreinte SHA-256 reste dans
fin_journal ; l'IBAN n'est conservé que sous forme d'empreinte et de 4 derniers caractères ; messages et journal = codes seulement. Aucun réseau."""
import hashlib
import os
import sqlite3
from datetime import datetime, timezone
from types import SimpleNamespace

from .. import journal
from . import iban as ibanlib
from . import csv_detecte, releve_pdf
from .dedup import dedoublonner
from .lecture import Refus, lire
from .modele import ErreurFormat

MESSAGES = {
    "fichier_vide": "Le fichier est vide.",
    "fichier_trop_volumineux": "Le fichier est trop volumineux (10 Mo au plus).",
    "format_inconnu": "Ce type de fichier n'est pas pris en charge : déposer l'export CSV (.csv) ou le relevé PDF (.pdf) de l'e-banking UBS.",
    "format_illisible": "Le fichier n'a pas pu être lu : ce n'est ni un export CSV, ni un relevé PDF, ni un fichier XML de relevé UBS reconnu.",
    "xml_mal_forme": "Le fichier XML est mal formé (peut-être coupé ou modifié).",
    "xml_entite_refusee": "Le fichier XML contient une déclaration interdite (DOCTYPE ou entité) : refusé par sécurité.",
    "pas_camt053": "Ce fichier XML n'est pas un relevé camt.053.",
    "aucun_releve": "Le fichier ne contient aucun relevé de compte.",
    "compte_absent": "Le fichier n'indique pas de numéro de compte.",
    "montant_illisible": "Un montant du fichier est illisible.",
    "date_illisible": "Une date du fichier est illisible.",
    "sens_absent": "Le sens (crédit ou débit) d'une écriture est absent.",
    "plusieurs_comptes": "Le fichier contient plusieurs comptes : indiquer d'abord le compte UBS attendu (IBAN) ci-dessus, ou exporter un seul compte à la fois.",
    "ligne_trop_longue": "Une ligne du CSV a plus de cellules que de titres (un montant contient peut-être le séparateur) : refusé plutôt que décalé.",
    "profil_ubs_non_reconnu": "Les colonnes du CSV ne correspondent à aucun modèle UBS connu (français, allemand, anglais, italien) : voir ci-dessous comment le lire quand même.",
    "colonne_absente": "Une colonne attendue manque dans le CSV.",
    "colonne_ambigue": "Une colonne du CSV apparaît deux fois.",
    "entete_absent": "La ligne des titres de colonnes est introuvable dans le CSV.",
    "encodage_incorrect": "Les accents du fichier n'ont pas pu être lus (encodage inattendu).",
    "octets_nuls": "Le fichier contient des caractères illisibles.",
    "csv_mal_forme": "Le CSV est mal formé.",
    "trop_de_lignes": "Le fichier contient trop de lignes.",
    "aucune_ligne": "Le CSV ne contient aucun mouvement.",
    "ligne_trop_courte": "Une ligne du CSV est incomplète.",
    "date_absente": "Une ligne du CSV n'a pas de date.", "date_hors_plage": "Une date du CSV est hors des années admises.",
    "montant_absent": "Une ligne du CSV n'a pas de montant.", "montant_trop_grand": "Un montant du CSV est démesuré.",
    "signe_contradictoire": "Une ligne du CSV a un crédit négatif : refusé plutôt que corrigé en silence.",
    "debit_et_credit": "Une ligne du CSV a à la fois un débit et un crédit.",
    "libelle_absent": "Une ligne du CSV n'a pas de libellé.", "devise_invalide": "Une devise du CSV est invalide.",
    "iban_absent": "Le fichier n'indique pas l'IBAN du compte : impossible de vérifier que c'est le bon compte. Si c'est bien le relevé du compte attendu, cochez la case « C'est bien le relevé de ce compte » et déposez-le de nouveau.",
    "solde_preambule_illisible": "Le solde de début ou de fin indiqué en tête du CSV est illisible.",
    "pdf_illisible": "Le PDF n'a pas pu être lu (fichier abîmé ou d'une forme inattendue). Essayer l'export CSV du même relevé depuis l'e-banking UBS.",
    "pdf_sans_texte": "Ce PDF ne contient pas de texte (c'est une image ou un document scanné) : il ne peut pas être lu. Télécharger le relevé PDF directement depuis l'e-banking UBS, ou l'export CSV.",
    "pdf_protege": "Ce PDF est protégé par un mot de passe : il ne peut pas être lu. Télécharger le relevé sans protection, ou l'export CSV.",
    "pdf_tableau_introuvable": "Le tableau des mouvements (colonnes Date, Texte, Débit, Crédit, Solde) n'a pas été trouvé dans ce PDF. Essayer l'export CSV du même relevé.",
    "pdf_trop_de_pages": "Le PDF est trop long (plus de 200 pages).",
    "pdf_soldes_absents": "Le PDF ne donne pas à la fois le solde de début et le solde de fin : la lecture ne peut pas être vérifiée, le relevé est refusé.",
    "report_incoherent": "Un report de solde d'une page à l'autre du PDF ne correspond pas au solde calculé.",
    "sens_incoherent": "Le sens d'un montant du PDF (débit ou crédit) contredit le solde affiché à côté.",
    "dates_hors_ordre": "Les dates des mouvements du PDF ne se suivent pas : lecture douteuse, refusée.",
    "totaux_imprimes_differents": "Le total imprimé dans le fichier ne correspond pas à la somme des mouvements lus.",
    "ligne_illisible": "Une ligne de mouvement du PDF n'a pas pu être lue.",
    "ligne_sans_montant": "Une ligne de mouvement du PDF n'a pas de montant lisible.",
    "periode_illisible": "La période indiquée en tête du PDF est illisible.",
    "association_invalide": "Le choix des colonnes n'est pas valable : recommencer.",
    "association_incomplete": "Indiquer au moins la colonne de la date et celle du libellé.",
    "association_sans_montant": "Indiquer la colonne du montant (signé), ou bien les deux colonnes Débit et Crédit.",
    "association_montant_ambigu": "Choisir soit une colonne de montant signé, soit les colonnes Débit et Crédit, pas les deux.",
    "association_colonne_repetee": "Une même colonne a été choisie deux fois.",
    "association_autre_fichier": "Ce fichier n'a pas les mêmes titres de colonnes que celui pour lequel les menus ont été préparés : déposez-le d'abord avec le bouton « Lire et importer le relevé ».",
    "devise_incoherente": "Les devises du fichier se mélangent ou ne sont pas en francs suisses (CHF).",
    "devise_non_chf": "Le compte n'est pas en francs suisses (CHF) : refusé.",
    "ecart_solde": "Les soldes ne tombent pas juste : le solde d'ouverture plus les mouvements ne donne pas le solde de clôture.",
    "solde_ligne_incoherent": "Le solde affiché après un mouvement ne correspond pas au calcul.",
    "ouverture_differente_precedent": "Le solde d'ouverture d'un relevé ne reprend pas la clôture du précédent.",
    "date_hors_periode": "Un mouvement est daté hors de la période du relevé.",
    "ecriture_groupee_incoherente": "Le détail d'une écriture groupée ne correspond pas à son total.",
    "autre_format_meme_periode": "Cette période a déjà été importée dans un autre format (CSV, PDF ou XML) : les libellés diffèrent, les mouvements seraient comptés deux fois. Supprimer d'abord l'ancien relevé, ou rester dans un seul format.",
    "iban_non_configure": "Indiquer d'abord le numéro du compte UBS attendu (IBAN) ci-dessus.",
    "iban_inattendu": "Ce relevé concerne un autre compte que celui attendu.",
}


# Avertissements d'un import ACCEPTÉ (ADAPTATION BFA-UBS-CSV) : une phrase par code, jamais de contenu du fichier.
AVERTISSEMENTS = {
    "iban_forme_inhabituelle": "l'IBAN du fichier a une forme inhabituelle.",
    "autres_comptes_ecartes": "le fichier contenait d'autres comptes que le compte UBS attendu : seuls les mouvements du compte attendu ont été importés.",
    "lignes_de_pied_ignorees": "des lignes de solde ou de bas de page du CSV ont été laissées de côté (ce ne sont pas des mouvements).",
    "libelles_sur_plusieurs_lignes": "des libellés écrits sur plusieurs lignes ont été recollés en un seul.",
    "soldes_partiels": "le CSV ne donne pas tous les soldes : l'ordre exact des opérations d'une même journée n'a pas pu être contrôlé.",
    "colonnes_associees": "le fichier a été lu avec les colonnes que vous avez associées.",
    "nombre_annonce_different": "le nombre de transactions annoncé en tête du fichier diffère du nombre de mouvements lus (la banque compte peut-être à part les ordres groupés).",
    "reports_de_solde_controles": "les reports de solde d'une page à l'autre du PDF ont été contrôlés.",
    "compte_confirme_sans_iban": "le fichier n'indique pas d'IBAN : il a été importé parce que vous avez confirmé que c'est bien le relevé du compte attendu.",
}


def message(code):
    return MESSAGES.get(code, "Fichier refusé (code %s)." % code)


def avertissement(code):
    return AVERTISSEMENTS.get(code, "remarque sur le fichier (code %s)." % code)


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _open(path):
    c = sqlite3.connect(path, timeout=15, isolation_level=None)
    c.execute("PRAGMA foreign_keys=ON")
    return c


# ---------------------------------------------------------------- compte attendu
def configurer_iban(path, texte):
    """Enregistre le compte attendu (empreinte + 4 derniers caractères). False si l'IBAN est invalide ou n'est pas suisse (rien n'est écrit)."""
    if not ibanlib.valide(texte) or ibanlib.normaliser(texte)[:2] not in ("CH", "LI"):
        return False
    c = _open(path)
    try:
        for cle, val in (("iban_empreinte", ibanlib.empreinte(texte)), ("iban_fin", ibanlib.fin(texte))):
            c.execute("INSERT INTO fin_reglage(cle,valeur) VALUES(?,?) ON CONFLICT(cle) DO UPDATE SET valeur=excluded.valeur", (cle, val))
    finally:
        c.close()
    journal.log(path, "compte_configure")
    return True


def compte_attendu(path):
    """-> (empreinte, 4 derniers caractères) ou (None, None)."""
    c = _open(path)
    try:
        r = dict(c.execute("SELECT cle,valeur FROM fin_reglage WHERE cle IN ('iban_empreinte','iban_fin')").fetchall())
    finally:
        c.close()
    return r.get("iban_empreinte"), r.get("iban_fin")


# ---------------------------------------------------------------- import
def _resultat(statut, **kw):
    base = dict(statut=statut, format="", nb_lus=0, nb_nouveaux=0, nb_doublons=0, nb_ignorees=0, controle="", ouverture=None, cloture=None, periode=("", ""),
                rejets=[], avertissements=[], sha256="")
    base.update(kw)
    return SimpleNamespace(**base)


def _reglages(path, *cles):
    c = _open(path)
    try:
        return dict(c.execute("SELECT cle,valeur FROM fin_reglage WHERE cle IN (%s)" % ",".join("?" * len(cles)), cles).fetchall())
    finally:
        c.close()


# ---------------------------------------------------------------- BILL-RC53 : colonnes associées (« Associer les colonnes »), gardées pour le compte UBS
# Deux réglages : l'EMPREINTE des titres de colonnes (jamais les titres en clair) et le choix (« sep=pv,date=0,lib=1.2,mt=3 ») ; 64 caractères au plus chacun.
def association_gardee(path):
    r = _reglages(path, "csv_assoc_titres", "csv_assoc_colonnes")
    return csv_detecte.association_depuis_texte(r.get("csv_assoc_colonnes"), r.get("csv_assoc_titres"))


def _garder_association(c, a):
    for cle, val in (("csv_assoc_titres", a["titres"]), ("csv_assoc_colonnes", csv_detecte.association_vers_texte(a))):
        c.execute("INSERT INTO fin_reglage(cle,valeur) VALUES(?,?) ON CONFLICT(cle) DO UPDATE SET valeur=excluded.valeur", (cle, val))


def oublier_association(path):
    c = _open(path)
    try:
        n = c.execute("DELETE FROM fin_reglage WHERE cle IN ('csv_assoc_titres','csv_assoc_colonnes')").rowcount
    finally:
        c.close()
    if n:
        journal.log(path, "association_oubliee")
    return bool(n)


def analyser_colonnes(octets):
    """Pour l'écran « Associer les colonnes » : titres des colonnes (jamais une valeur) et proposition, ou 3 lignes anonymisées. Rien n'est écrit."""
    if (octets or b"")[:5] == b"%PDF-":
        return {"etat": "pdf", "apercu": releve_pdf.apercu(octets)}
    return csv_detecte.analyser(octets or b"")


def associer_et_importer(path, octets, choix, empreinte_titres, compte_confirme=False):
    """Applique le choix de colonnes à CE fichier, l'importe, et garde le choix pour le compte SEULEMENT si l'import réussit. Tout ou rien."""
    analyse = csv_detecte.analyser(octets or b"")
    if analyse.get("etat") != "colonnes" or analyse.get("empreinte") != empreinte_titres:
        return _rejet(path, octets, [("association_autre_fichier", 1)])
    try:
        a = csv_detecte.association(analyse, choix)
    except ErreurFormat as e:
        return _rejet(path, octets, [(str(e), 1)])
    return importer(path, octets, compte_confirme=compte_confirme, association=a, garder=True)


# ---------------------------------------------------------------- import
def importer(path, octets, compte_confirme=False, association=None, garder=False):
    """Lit et importe un relevé. -> résultat (statut « importe », « deja_importe » ou « rejete ») ; ne lève pas pour un fichier refusé. Tout ou rien.
    `compte_confirme` : la personne a confirmé que c'est le relevé du compte attendu (pris en compte seulement si le fichier n'a pas d'IBAN).
    `association` : colonnes choisies à l'écran (sinon : celles gardées pour le compte) ; `garder` : enregistrer ce choix si l'import réussit."""
    attendu, _ = compte_attendu(path)
    if association is None:
        association = association_gardee(path)
    try:
        lu = lire(octets, attendu, association, compte_confirme)
    except Refus as r:
        return _rejet(path, octets, r.codes)
    if attendu is None:
        return _rejet(path, octets, [("iban_non_configure", 1)], lu.sha256)
    if lu.iban_empreinte is not None and lu.iban_empreinte != attendu:
        return _rejet(path, octets, [("iban_inattendu", 1)], lu.sha256)
    if lu.iban_empreinte is None and not compte_confirme:
        return _rejet(path, octets, [("iban_absent", 1)], lu.sha256)
    if lu.devise != "CHF" or any(t.devise != "CHF" for t in lu.transactions):
        return _rejet(path, octets, [("devise_non_chf", 1)], lu.sha256)
    _, fin = compte_attendu(path)
    c = _open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        # BILL-RC53 : un relevé PDF est rangé avec format « csv » et version « pdf-… » (la colonne format n'admet que camt053/csv : pas de migration) ;
        # la « famille » (camt053, csv, pdf) sert à refuser deux formats différents sur la même période (libellés différents = mouvements comptés deux fois)
        if lu.periode_debut and lu.periode_fin and c.execute(
                "SELECT 1 FROM fin_import WHERE (CASE WHEN version LIKE 'pdf%' THEN 'pdf' ELSE format END)<>? AND sha256<>? AND periode_debut<=? AND periode_fin>=? LIMIT 1",
                (lu.format, lu.sha256, lu.periode_fin, lu.periode_debut)).fetchone():
            c.execute("ROLLBACK")
            return _rejet(path, octets, [("autre_format_meme_periode", 1)], lu.sha256)
        try:
            if c.execute("SELECT 1 FROM fin_import WHERE sha256=?", (lu.sha256,)).fetchone():
                res = _resultat("deja_importe", format=lu.format, nb_lus=len(lu.transactions), nb_doublons=len(lu.transactions), sha256=lu.sha256)
                evt, n = "import_deja_connu", 0
            else:
                res = _ecrire(c, lu, fin)
                evt, n = "import_ok", res.nb_nouveaux
            if garder and association:
                _garder_association(c, association)
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    finally:
        c.close()
    journal.log(path, evt, compteur=n, empreinte=lu.sha256)
    if garder and association:
        journal.log(path, "association_gardee")
    return res


def _rejet(path, octets, codes, sha=None):

    sha = sha or hashlib.sha256(octets or b"").hexdigest()
    journal.log(path, "import_rejete", compteur=sum(n for _, n in codes), empreinte=sha)
    return _resultat("rejete", rejets=[(c, n, message(c)) for c, n in codes], sha256=sha)


def _ecrire(c, lu, fin):
    txs = lu.transactions
    if txs:
        bas, haut = min(t.date for t in txs), max(t.date for t in txs)
        connues = [SimpleNamespace(identifiant="%s#%d" % (cle, rang)) for cle, rang in
                   c.execute("SELECT cle_dedup,rang FROM fin_mouvement WHERE date BETWEEN ? AND ?", (bas, haut))]
    else:
        connues = []
    d = dedoublonner(connues, txs)
    cur = c.execute("""INSERT INTO fin_import(sha256,format,version,compte_fin,devise,periode_debut,periode_fin,solde_ouverture,solde_cloture,controle,nb_lus,nb_nouveaux,
                       nb_doublons,nb_ignorees,importe_le) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (lu.sha256, "csv" if lu.format == "pdf" else lu.format, lu.version[:20], fin, lu.devise, lu.periode_debut, lu.periode_fin, lu.solde_ouverture, lu.solde_cloture, lu.controle,
                     len(txs), len(d.nouvelles), len(d.deja_connues), lu.ignorees, _now()))
    iid = cur.lastrowid
    for t in d.nouvelles:
        c.execute("""INSERT INTO fin_mouvement(import_id,position,date,valeur,montant_centimes,devise,libelle,contrepartie,reference,type_reference,mode,ref_banque,cle_dedup,rang)
                     VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (iid, t.position, t.date, t.valeur, t.montant_centimes, t.devise, t.libelle, t.contrepartie, t.reference, t.type_reference, t.mode, t.ref_banque,
                   t.cle_dedup, t.rang_jour))
    return _resultat("importe", format=lu.format, nb_lus=len(txs), nb_nouveaux=len(d.nouvelles), nb_doublons=len(d.deja_connues), nb_ignorees=lu.ignorees,
                     controle=lu.controle, ouverture=lu.solde_ouverture, cloture=lu.solde_cloture, periode=(lu.periode_debut or "", lu.periode_fin or ""),
                     avertissements=list(lu.avertissements), sha256=lu.sha256)


def importer_depuis_fichier(path, chemin):
    """Dépôt par chemin (répertoire de transit) : lecture, import, puis SUPPRESSION du fichier d'origine, que le relevé soit accepté ou refusé."""
    try:
        with open(chemin, "rb") as f:
            octets = f.read(11 * 1024 * 1024)
    except OSError:
        return _rejet(path, b"", [("fichier_vide", 1)])
    finally:
        try:
            os.remove(chemin)
        except OSError:
            pass
    return importer(path, octets)


# ---------------------------------------------------------------- liste et suppression
def lister(path):
    c = _open(path)
    try:
        c.row_factory = sqlite3.Row
        return [dict(r) for r in c.execute("SELECT * FROM fin_import ORDER BY COALESCE(periode_fin,'') DESC, id DESC")]
    finally:
        c.close()


def totaux(path):
    c = _open(path)
    try:
        return c.execute("SELECT COUNT(*) FROM fin_mouvement").fetchone()[0]
    finally:
        c.close()


def supprimer(path, import_id):
    """Supprime un import et ses mouvements (cascade). -> nombre de mouvements retirés, ou None si l'import n'existe pas. Le journal garde l'empreinte."""
    c = _open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            r = c.execute("SELECT sha256 FROM fin_import WHERE id=?", (import_id,)).fetchone()
            if not r:
                c.execute("ROLLBACK")
                return None
            n = c.execute("SELECT COUNT(*) FROM fin_mouvement WHERE import_id=?", (import_id,)).fetchone()[0]
            c.execute("DELETE FROM fin_import WHERE id=?", (import_id,))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    finally:
        c.close()
    journal.log(path, "import_supprime", compteur=n, empreinte=r[0])
    return n
