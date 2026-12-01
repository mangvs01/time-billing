"""Impôt estimé (lot F5) : réglages saisis, acomptes, estimation. Lit fin-annee.db (et le fichier de données fiscales versionné) ; n'écrit QUE les saisies (taux de l'avis de taxation, corrections,
acomptes manuels, mouvements écartés) : aucun montant calculé n'est stocké, donc rien n'est jamais périmé. N'ouvre jamais la base de facturation. Journal : codes et compteurs seulement.
Aucune constante fiscale ici : le taux fédéral et les règles de déduction viennent de donnees/donnees-fiscales.json, le taux cantonal et communal est saisi."""
import re, sqlite3
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from .. import journal
from . import calcul, donnees

# comptes du plan (numérotation indicative [S] du plan de départ ; le plan de la fiduciaire s'y rattache) — ce sont des comptes, pas des constantes fiscales
ACOMPTES, IMPOTS_COURUS, CHARGE_IMPOT = "2208", "2300", "8900"
CLES = ("ge_taux_benefice", "ge_taux_capital", "ge_base", "capital_impose", "perte_reportee")
LIBELLE_MAX, SOURCE_MAX = 80, 80
PLAFOND = 10 ** 11


def _now(): return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _open(path):
    c = sqlite3.connect(path, timeout=15, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c


def _iso(s):
    try: return date.fromisoformat(s).isoformat() == s
    except (TypeError, ValueError): return False


def parse_taux(texte, maximum=Decimal(100)):
    """« 14,5 » / « 14.5 % » -> Decimal (0 ≤ x < maximum, 4 décimales au plus) ; None si invalide."""
    t = (texte or "").strip().replace("%", "").replace("‰", "").replace(" ", "").replace(",", ".")
    if not re.fullmatch(r"\d{1,3}(\.\d{1,4})?", t): return None
    v = Decimal(t)
    return v if v < maximum else None


def centimes(texte):
    """« 1'250.50 », « 1 250,5 », « 300 » -> centimes ; None si invalide. Positif ou nul."""
    t = (texte or "").strip().replace("'", "").replace("’", "").replace(" ", "").replace(",", ".")
    if not re.fullmatch(r"\d{1,12}(\.\d{1,2})?", t): return None
    try: v = int((Decimal(t) * 100).to_integral_value())
    except InvalidOperation: return None
    return v if v <= PLAFOND else None


# ----------------------------------------------------------------------------------------------------------------------------------------------- paramètres saisis
def parametres(path, annee):
    """{cle: {valeur, source, maj_le, annee_saisie, repris}} pour l'exercice. Les taux et la base cantonale se REPRENNENT de la dernière année saisie avant (l'avis de taxation de l'an dernier
    sert tant que le nouveau n'est pas reçu : `repris` = vrai) ; le capital imposable forcé et les pertes reportées sont propres à l'exercice (jamais repris)."""
    c = _open(path)
    try:
        rows = c.execute("SELECT annee, cle, valeur, source, maj_le FROM fin_impot_parametre WHERE annee<=? ORDER BY annee", (annee,)).fetchall()
    finally: c.close()
    out = {}
    for r in rows:
        if r["annee"] != annee and r["cle"] not in ("ge_taux_benefice", "ge_taux_capital", "ge_base"): continue
        out[r["cle"]] = dict(valeur=r["valeur"], source=r["source"] or "", maj_le=r["maj_le"], annee_saisie=r["annee"], repris=r["annee"] != annee)
    return out


def enregistrer(path, annee, cle, valeur, source=""):
    """Pose (ou remplace) un réglage de l'exercice. valeur : texte saisi. -> 'ok' | 'cle_inconnue' | 'valeur_invalide' | 'source_invalide'."""
    if cle not in CLES: return "cle_inconnue"
    source = " ".join((source or "").split())
    if len(source) > SOURCE_MAX: return "source_invalide"
    if cle in ("ge_taux_benefice", "ge_taux_capital"):
        v = parse_taux(valeur, Decimal(100))
        if v is None: return "valeur_invalide"
        val = format(v.normalize(), "f")
    elif cle == "ge_base":
        if valeur not in calcul.BASES: return "valeur_invalide"
        val = valeur
    else:
        n = centimes(valeur)
        if n is None: return "valeur_invalide"
        val = str(n)
    c = _open(path)
    try: c.execute("INSERT INTO fin_impot_parametre(annee,cle,valeur,source,maj_le) VALUES(?,?,?,?,?) ON CONFLICT(annee,cle) DO UPDATE SET valeur=excluded.valeur, source=excluded.source, maj_le=excluded.maj_le",
                   (annee, cle, val, source or None, _now()))
    finally: c.close()
    journal.log(path, "impot_parametre_enregistre", compteur=1)
    return "ok"


def effacer(path, annee, cle):
    c = _open(path)
    try: n = c.execute("DELETE FROM fin_impot_parametre WHERE annee=? AND cle=?", (annee, cle)).rowcount
    finally: c.close()
    if n: journal.log(path, "impot_parametre_efface", compteur=n)
    return bool(n)


# ----------------------------------------------------------------------------------------------------------------------------------------------- corrections fiscales
def corrections(path, annee):
    c = _open(path)
    try: return [dict(r) for r in c.execute("SELECT id, libelle, montant FROM fin_impot_correction WHERE annee=? ORDER BY id", (annee,))]
    finally: c.close()


def ajouter_correction(path, annee, libelle, montant):
    """montant : centimes signés (positif = charge non admise, à ajouter au bénéfice ; négatif = déduction). -> 'ok' | 'libelle_invalide' | 'montant_invalide'."""
    libelle = " ".join((libelle or "").split())
    if not 1 <= len(libelle) <= LIBELLE_MAX: return "libelle_invalide"
    if type(montant) is not int or montant == 0 or abs(montant) > PLAFOND: return "montant_invalide"
    c = _open(path)
    try: c.execute("INSERT INTO fin_impot_correction(annee,libelle,montant,cree_le) VALUES(?,?,?,?)", (annee, libelle, montant, _now()))
    finally: c.close()
    journal.log(path, "correction_ajoutee", compteur=1)
    return "ok"


def supprimer_correction(path, annee, correction_id):
    c = _open(path)
    try: n = c.execute("DELETE FROM fin_impot_correction WHERE id=? AND annee=?", (correction_id, annee)).rowcount
    finally: c.close()
    if n: journal.log(path, "correction_supprimee", compteur=n)
    return bool(n)


# ----------------------------------------------------------------------------------------------------------------------------------------------- acomptes
def acomptes(path, annee):
    """Acomptes de l'exercice. detectes : mouvements UBS classés au compte 2208 (virements vers l'administration fiscale) dans l'année, avec leur état « compté / écarté » ; saisis : acomptes ajoutés
    à la main (paiements qui ne sont pas dans les relevés importés). Un paiement (débit) compte positivement ; un remboursement (crédit) négativement. -> dict."""
    debut, fin = "%04d-01-01" % annee, "%04d-12-31" % annee
    c = _open(path)
    try:
        det = [dict(r) for r in c.execute("""SELECT m.id, m.date, -m.montant_centimes AS montant, COALESCE(NULLIF(m.contrepartie,''), m.libelle) AS libelle, (x.mouvement_id IS NOT NULL) AS ecarte
                                              FROM fin_mouvement m JOIN fin_categorisation z ON z.mouvement_id=m.id AND z.etat IN ('categorisee','validee') AND z.compte=?
                                              LEFT JOIN fin_impot_acompte_exclu x ON x.mouvement_id=m.id WHERE m.date BETWEEN ? AND ? ORDER BY m.date, m.id""", (ACOMPTES, debut, fin))]
        sai = [dict(r) for r in c.execute("SELECT id, date, montant, libelle FROM fin_impot_acompte WHERE annee=? ORDER BY date, id", (annee,))]
    finally: c.close()
    for d in det: d["libelle"] = (d["libelle"] or "")[:LIBELLE_MAX]; d["ecarte"] = bool(d["ecarte"])
    t_det = sum(d["montant"] for d in det if not d["ecarte"]); t_sai = sum(s["montant"] for s in sai)
    return dict(detectes=det, saisis=sai, total_detecte=t_det, total_saisi=t_sai, total=t_det + t_sai)


def ajouter_acompte(path, annee, jour, montant, libelle):
    """-> 'ok' | 'date_invalide' | 'montant_invalide' | 'libelle_invalide'."""
    libelle = " ".join((libelle or "").split())
    if not _iso(jour): return "date_invalide"
    if type(montant) is not int or not 0 < montant <= PLAFOND: return "montant_invalide"
    if not 1 <= len(libelle) <= LIBELLE_MAX: return "libelle_invalide"
    c = _open(path)
    try: c.execute("INSERT INTO fin_impot_acompte(annee,date,montant,libelle,cree_le) VALUES(?,?,?,?,?)", (annee, jour, montant, libelle, _now()))
    finally: c.close()
    journal.log(path, "acompte_ajoute", compteur=1)
    return "ok"


def supprimer_acompte(path, annee, acompte_id):
    c = _open(path)
    try: n = c.execute("DELETE FROM fin_impot_acompte WHERE id=? AND annee=?", (acompte_id, annee)).rowcount
    finally: c.close()
    if n: journal.log(path, "acompte_supprime", compteur=n)
    return bool(n)


def ecarter_acompte(path, mouvement_id):
    """Un mouvement classé en acompte qui ne concerne pas cet exercice (par exemple le solde de l'an dernier) : écarté du calcul. -> False si ce n'est pas un acompte détecté."""
    c = _open(path)
    try:
        if not c.execute("SELECT 1 FROM fin_categorisation WHERE mouvement_id=? AND compte=? AND etat IN ('categorisee','validee')", (mouvement_id, ACOMPTES)).fetchone(): return False
        n = c.execute("INSERT OR IGNORE INTO fin_impot_acompte_exclu(mouvement_id, exclu_le) VALUES(?,?)", (mouvement_id, _now())).rowcount
    finally: c.close()
    if n: journal.log(path, "acompte_exclu", compteur=1)
    return True


def reprendre_acompte(path, mouvement_id):
    c = _open(path)
    try: n = c.execute("DELETE FROM fin_impot_acompte_exclu WHERE mouvement_id=?", (mouvement_id,)).rowcount
    finally: c.close()
    if n: journal.log(path, "acompte_repris", compteur=n)
    return bool(n)


# ----------------------------------------------------------------------------------------------------------------------------------------------- estimation
FONDS_PROPRES = ("2800", "2900", "2950", "2970", "2979")        # capital, réserves, bénéfice ou perte reporté : PAS le compte courant de l'actionnaire (2850), qui est une dette de la société


def capital_propre_ouverture(ouverture_naturelle):
    """Capital propre au 1er janvier d'après les soldes d'ouverture saisis, sur les seuls comptes de fonds propres (capital, réserves, bénéfice reporté ; sens naturel : crédit positif).
    None (inconnu) si aucun de ces comptes n'est saisi : jamais un 0 à la place d'une valeur manquante."""
    if not ouverture_naturelle: return None
    propres = [v for n, v in ouverture_naturelle.items() if n in FONDS_PROPRES]
    return sum(propres) if propres else None


# ----------------------------------------------------------------------------------------------------------------------------------------------- BILLING-IMPOT-TAUX
# Réglages sans migration (table fin_reglage, déjà là depuis F1 ; clé en lettres seulement, valeur ≤ 64 caractères) :
#   impot_ge_commune  = nom de la commune du siège (une commune du fichier de données, sinon ignorée) ;
#   impot_estimation  = « année|taux|genre|année du document » : estimation d'après l'an dernier CHOISIE par la personne (bouton « Utiliser cette estimation »), pour cet exercice seulement.
R_COMMUNE, R_ESTIMATION = "impot_ge_commune", "impot_estimation"
PLAGES = {"ge_taux_benefice": (Decimal(3), Decimal(20), "pour cent"), "ge_taux_capital": (Decimal(0), Decimal(10), "pour mille")}      # larges : avertir, jamais refuser
TAUX_GLOBAL_MAX = Decimal(40)            # au-delà, l'impôt de l'an dernier comprend sûrement autre chose (rattrapage, ligne mal lue) : pas de proposition


def _reglage(path, cle):
    c = _open(path)
    try:
        r = c.execute("SELECT valeur FROM fin_reglage WHERE cle=?", (cle,)).fetchone()
    except sqlite3.OperationalError: r = None
    finally: c.close()
    return r["valeur"] if r else None


def _regler(path, cle, valeur):
    c = _open(path)
    try:
        if valeur is None: n = c.execute("DELETE FROM fin_reglage WHERE cle=?", (cle,)).rowcount
        else: n = c.execute("INSERT INTO fin_reglage(cle,valeur) VALUES(?,?) ON CONFLICT(cle) DO UPDATE SET valeur=excluded.valeur", (cle, valeur)).rowcount
    finally: c.close()
    return n


def commune_choisie(path):
    return _reglage(path, R_COMMUNE)


def choisir_commune(path, nom, chemin_donnees=None):
    """-> 'ok' | 'commune_inconnue' (seules les communes du fichier de données sont acceptées)."""
    try: d = donnees.lire(chemin_donnees)
    except donnees.ErreurDonnees: return "commune_inconnue"
    if nom not in [x["nom"] for x in donnees.communes(d)]: return "commune_inconnue"
    _regler(path, R_COMMUNE, nom)
    journal.log(path, "impot_commune_choisie", compteur=1)
    return "ok"


def estimation_choisie(path, annee):
    """dict(taux, genre, annee_doc) si la personne a choisi « Utiliser cette estimation » pour CET exercice ; sinon None."""
    v = _reglage(path, R_ESTIMATION)
    if not v: return None
    try:
        a, t, genre, ad = v.split("|"); a = int(a); ad = int(ad); t = parse_taux(t)
    except ValueError: return None
    if a != annee or t is None: return None
    return dict(taux=t, genre=genre, annee_doc=ad)


def utiliser_estimation(path, annee):
    """« Utiliser cette estimation » : recalcule la proposition d'après l'an dernier (jamais un chiffre venu du formulaire) et la garde pour cet exercice. -> 'ok' | motif."""
    p = an_dernier(path, annee)
    if not p["ok"]: return p["motif"]
    _regler(path, R_ESTIMATION, "%d|%s|%s|%d" % (annee, format(p["taux"], "f"), p["genre"], p["annee_doc"]))
    journal.log(path, "impot_estimation_utilisee", compteur=1)
    return "ok"


def annuler_estimation(path):
    n = _regler(path, R_ESTIMATION, None)
    if n: journal.log(path, "impot_estimation_annulee", compteur=n)
    return bool(n)


def effacer_taux(path, annee):
    """« Effacer mes taux » : retire les taux de Genève saisis POUR CET EXERCICE (un taux d'une année précédente reste repris). -> nombre de réglages retirés."""
    c = _open(path)
    try: n = c.execute("DELETE FROM fin_impot_parametre WHERE annee=? AND cle IN ('ge_taux_benefice','ge_taux_capital','ge_base')", (annee,)).rowcount
    finally: c.close()
    if n: journal.log(path, "impot_parametre_efface", compteur=n)
    return n


def plausibilite(cle, valeur):
    """Texte d'avertissement (jamais un refus) si un taux saisi sort d'une plage large ; '' sinon."""
    if cle not in PLAGES or valeur is None: return ""
    try: v = Decimal(str(valeur))
    except InvalidOperation: return ""
    bas, haut, unite = PLAGES[cle]
    if bas <= v <= haut: return ""
    quoi = "sur le bénéfice" if cle == "ge_taux_benefice" else "sur le capital"
    autre = " Vérifiez l'unité : ce taux s'écrit en pour mille (‰), pas en pour cent." if cle == "ge_taux_capital" else (" Vérifiez l'unité : ce taux s'écrit en pour cent (%)." if v < bas else "")
    return "Le taux %s (%s %s) sort de la plage habituelle (%s à %s %s) : il est gardé, mais vérifiez-le sur l'avis de taxation.%s" % (
        quoi, format(v.normalize(), "f").replace(".", ","), unite, format(bas, "f"), format(haut, "f"), unite, autre)


def taux_depuis_montants(impot_texte, base_texte, par=100):
    """Taux = impôt ÷ base × 100 (pour cent) ou × 1000 (pour mille), 4 décimales, à partir de deux montants lus sur l'avis de taxation. -> texte « 8.7 » ou None si invalide."""
    i, b = centimes(impot_texte), centimes(base_texte)
    if i is None or not b: return None
    t = (Decimal(i) * par / Decimal(b)).quantize(calcul.QUATRE_DECIMALES, rounding=ROUND_HALF_UP)
    return format(t.normalize(), "f") if t < 100 else None


# --- estimation d'après l'an dernier (comptes annuels ou grand livre déposés dans « Bilan de l'an dernier ») : PROPOSÉE, jamais appliquée d'office
def _lire_an_dernier(c, doc):
    """-> dict(impot, benefice_avant, benefice_net, lignes_impot) ou dict(motif) pour un document déposé."""
    rows = [dict(r) for r in c.execute("SELECT * FROM fin_anterieur_poste WHERE document_id=? ORDER BY rang", (doc["id"],))]
    res = [r for r in rows if r["section"] == "resultat"]
    est_impot = lambda r: r["compte"] == CHARGE_IMPOT or (r["numero"] or "") == CHARGE_IMPOT                              # noqa: E731
    if doc["genre"] == "grand_livre":
        comptes = [r for r in res if r["nature"] == "compte" and r["montant"] is not None and (r["numero"] or "")[:1] in "345678"]
        if not comptes: return dict(motif="sans_resultat")
        impots = [r for r in comptes if est_impot(r)]
        if not impots: return dict(motif="sans_impot")
        net = sum(r["montant"] if r["numero"][0] in "37" else -r["montant"] for r in comptes)              # produits au crédit, charges au débit (sens naturel du dépôt)
        impot = sum(r["montant"] for r in impots)
    else:
        numerotes = any(r["nature"] == "compte" for r in res)
        lignes = [r for r in res if r["nature"] == ("compte" if numerotes else "poste") and r["montant"] is not None]
        impots = [r for r in lignes if est_impot(r)]
        if not impots: return dict(motif="sans_impot")
        resultat = [r for r in res if r["nature"] == "resultat" and r["montant"] is not None] or [r for r in rows if r["nature"] == "resultat" and r["section"] == "passif" and r["montant"] is not None]
        if not resultat: return dict(motif="sans_resultat")
        r0 = resultat[-1]; net = r0["montant"]
        if re.match(r"\s*perte", (r0["libelle"] or "").lower()) and net > 0: net = -net                    # « Perte de l'exercice 12'000 » : une perte
        impot = sum(r["montant"] for r in impots)
    return dict(impot=impot, benefice_net=net, benefice_avant=net + impot, lignes_impot=[(r["libelle"], r["montant"]) for r in impots])


def projeter(calc, taux):
    """Ce que donnerait l'estimation d'après l'an dernier pour l'exercice (affiché à côté du bouton ; rien n'est enregistré) : même calcul que la méthode « estimation »."""
    r = calcul.estimer_global(avant_impot=calc["avant_impot"], corrections=calc["corrections"], perte_reportee=calc["perte_reportee"], taux_global=taux, taux_ifd="0")
    return dict(base=r["base_estimation"], impot=r["impot_total"])


MOTIFS_AN_DERNIER = {
    "aucun_document": "Aucun document de l'an dernier n'est déposé dans « Bilan de l'an dernier ».",
    "sans_impot": "Le document de l'an dernier ne contient pas de ligne d'impôts (impôts directs, compte 8900) que le programme sait lire.",
    "sans_resultat": "Le bénéfice de l'an dernier n'a pas pu être lu dans le document.",
    "controle": "Le document de l'an dernier ne s'équilibre pas (le contrôle du dépôt a trouvé un écart) : ses chiffres ne sont pas sûrs.",
    "impot_negatif": "L'impôt de l'an dernier est lu en négatif (remboursement, ou charges imprimées en négatif) : impossible d'en tirer un taux sans l'avis de la fiduciaire.",
    "pas_de_benefice": "L'an dernier, la société n'avait pas de bénéfice avant impôt : on ne peut pas en tirer un taux.",
    "trop_eleve": "Le taux obtenu dépasse 40 % : l'impôt de l'an dernier comprend sûrement autre chose (rattrapage d'années précédentes, ligne mal lue). À voir avec la fiduciaire.",
}


def an_dernier(path, annee):
    """Proposition « estimé d'après l'an dernier » pour l'exercice `annee`, d'après les documents de l'exercice `annee - 1` (comptes annuels d'abord, sinon grand livre).
    -> dict(ok, motif, texte, taux (Decimal %), impot, benefice_avant, benefice_net, genre, annee_doc, lignes_impot, autre (même calcul sur l'autre document, si différent)).
    Aucun chiffre inventé : une donnée manquante ou incohérente donne ok=False et le motif."""
    c = _open(path)
    try:
        try: docs = [dict(r) for r in c.execute("SELECT * FROM fin_anterieur_document WHERE annee=? ORDER BY genre='comptes_annuels' DESC, id DESC", (annee - 1,))]
        except sqlite3.OperationalError: docs = []
        lus = [(d, _lire_an_dernier(c, d)) for d in docs]
    finally: c.close()
    base = dict(ok=False, annee_doc=annee - 1, taux=None)
    if not lus: return dict(base, motif="aucun_document", texte=MOTIFS_AN_DERNIER["aucun_document"])
    resultats = []
    for d, r in lus:
        if "motif" in r: resultats.append(dict(base, motif=r["motif"], genre=d["genre"])); continue
        motif = ""
        if d["controle"] == "ecart": motif = "controle"
        elif r["impot"] < 0: motif = "impot_negatif"
        elif r["benefice_avant"] <= 0: motif = "pas_de_benefice"
        t = calcul.taux_effectif_an_dernier(r["impot"], r["benefice_avant"]) if not motif else None
        if t is not None and t > TAUX_GLOBAL_MAX: motif, t = "trop_eleve", None
        resultats.append({**base, **r, "ok": not motif, "motif": motif, "genre": d["genre"], "taux": t})
    for x in resultats: x["texte"] = MOTIFS_AN_DERNIER.get(x["motif"], "")
    bons = [x for x in resultats if x["ok"]]
    choix = bons[0] if bons else resultats[0]
    autres = [x for x in bons[1:] if x["genre"] != choix["genre"] and x["taux"] != choix["taux"]]
    choix["autre"] = autres[0] if autres else None
    return choix


def estimation(path, annee, avant_impot, ouverture_naturelle, charge_deja_comptee=0, chemin_donnees=None):
    """Tout ce que la page « Impôt » affiche. avant_impot : bénéfice du grand livre AVANT impôt sur le bénéfice (centimes) ; ouverture_naturelle : {compte: solde saisi} ;
    charge_deja_comptee : charge déjà portée au compte 8900 par le grand livre (par exemple une facture d'impôt classée à la main) : elle est incluse dans l'estimation, pas ajoutée.
    -> dict(erreur, donnees, parametres, calcul, acomptes, reste, credit, reserve, a_ecrire, methode …). Si le fichier de données est illisible : erreur et rien n'est calculé.

    BILLING-IMPOT-TAUX — méthode (dans cet ordre) :
      « estimation » : la personne a choisi « Utiliser cette estimation » (taux effectif de l'an dernier) pour cet exercice ;
      « avis »       : au moins un taux de Genève est saisi d'après l'avis de taxation (l'avis prévaut toujours sur le barème) ;
      « bareme »     : barème officiel de la calculette de Genève, si l'exercice est celui de la période fiscale relevée (2026) et la commune connue du fichier ;
      sinon « avis » sans taux : « à calculer » (le programme n'invente jamais un taux)."""
    try: d = donnees.lire(chemin_donnees)
    except donnees.ErreurDonnees as e:
        return dict(erreur=str(e), donnees=None, calculable=False, a_ecrire=0)
    par = parametres(path, annee); cor = corrections(path, annee); ac = acomptes(path, annee)
    def val(cle):
        v = par.get(cle); return v["valeur"] if v else None
    forcer = val("capital_impose")
    capital = int(forcer) if forcer is not None else capital_propre_ouverture(ouverture_naturelle)
    base = val("ge_base") or calcul.BASES[0]
    def effectif(cle_saisie, cle_fichier):
        """Taux effectif : la valeur SAISIE d'après l'avis de taxation passe toujours en premier ; à défaut, une valeur éventuelle du fichier de données (barème sourcé) ; sinon rien (à saisir)."""
        if val(cle_saisie) is not None: return dict(valeur=val(cle_saisie), origine="saisi")
        try: f = donnees.decimal(d, cle_fichier)
        except donnees.ErreurDonnees: f = None
        return dict(valeur=format(f.normalize(), "f"), origine="fichier") if f is not None else None
    t_ben, t_cap = effectif("ge_taux_benefice", "ge.taux_benefice"), effectif("ge_taux_capital", "ge.taux_capital")
    commune = commune_choisie(path)
    bar, motif_bareme = donnees.bareme_ge(d, annee, commune)
    if bar is None and motif_bareme == "commune_inconnue": bar, motif_bareme = donnees.bareme_ge(d, annee, None)      # commune retirée du fichier : retour à la commune par défaut
    choisie = estimation_choisie(path, annee)
    methode = "estimation" if choisie else ("avis" if (t_ben or t_cap) else ("bareme" if not motif_bareme else "avis"))
    kw = dict(avant_impot=avant_impot, corrections=[(x["libelle"], x["montant"]) for x in cor], perte_reportee=int(val("perte_reportee") or 0))
    try:
        taux_ifd = donnees.exiger(d, "ifd.taux_benefice"); ifd_ded = donnees.booleen(d, "ifd.impots_deductibles")
        if methode == "estimation":
            r = calcul.estimer_global(taux_global=choisie["taux"], taux_ifd=taux_ifd, ifd_deductible=ifd_ded, **kw)
        elif methode == "bareme":
            r = calcul.estimer_bareme(capital_propre=capital, taux_ifd=taux_ifd, bareme=bar, ifd_deductible=ifd_ded, capital_deductible=donnees.booleen(d, "capital.impot_deductible"), **kw)
        else:
            r = calcul.estimer(capital_propre=capital, taux_ifd=taux_ifd, taux_benefice=t_ben["valeur"] if t_ben else None, taux_capital=t_cap["valeur"] if t_cap else None, base=base,
                               ifd_deductible=ifd_ded, capital_deductible=donnees.booleen(d, "capital.impot_deductible"), **kw)
    except (donnees.ErreurDonnees, calcul.ErreurCalcul) as e:
        return dict(erreur=str(e), donnees=d, calculable=False, a_ecrire=0)
    out = dict(erreur="", donnees=d, parametres=par, corrections=cor, acomptes=ac, calcul=r, capital_source="saisi" if forcer is not None else ("ouverture" if capital is not None else ""),
               calculable=r["calculable"], taux_benefice=t_ben, taux_capital=t_cap, taux_ifd=taux_ifd, a_ecrire=0, reste=None, credit=None, reserve=None, charge_deja_comptee=charge_deja_comptee,
               methode=methode, bareme=bar, motif_bareme=motif_bareme, commune=(bar or {}).get("commune"), estimation_choisie=choisie,
               avertissements=[a for a in (plausibilite("ge_taux_benefice", val("ge_taux_benefice")), plausibilite("ge_taux_capital", val("ge_taux_capital"))) if a])
    if r["calculable"]:
        out["a_ecrire"] = r["impot_total"] - charge_deja_comptee        # écriture ajoutée au grand livre : 8900 / 2300 (impôts courus)
        rp = calcul.reste_a_payer(r["impot_total"], ac["total"]); out["reste"], out["credit"] = rp["reste"], rp["credit"]; out["reserve"] = rp["reste"]
    return out
