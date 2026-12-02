"""BILL-SIMU-PREREMPLI — valeurs PROPOSÉES dans les fiches « Et si ? » (demande du propriétaire, 02/12/2026 : « pré-remplir, tu peux les retrouver sur les documents… estime »).

Chaque valeur est DÉRIVÉE à l'exécution, jamais écrite dans le code :
  - cotisations de la société et cotisations retenues sur le salaire : d'après le dernier grand livre (ou, à défaut, les derniers comptes annuels) d'un exercice
    PRÉCÉDENT, déposé dans « Exercices précédents » (tables fin_anterieur_*, LECTURE seule) ;
  - ce qui ne se dérive pas (part salarié AVS/AI/APG et chômage quand le grand livre ne la distingue pas, taux marginal d'impôt privé, part du dividende imposée,
    participation minimale) : fichier de données sourcé donnees-simulateur.json (statut « à vérifier ») ;
  - montant à sortir et date : bénéfice avant impôt du grand livre prévisionnel et jour de paiement proposé (contexte du simulateur).
Une valeur proposée est toujours MODIFIABLE et dite « estimation, à confirmer par la fiduciaire » ; une valeur saisie passe toujours avant. Le seul écrit de ce module
est le taux marginal gardé par la personne (fin_reglage, clé « simu_taux_marginal », annulable) ; journal : codes et compteurs seulement."""
import re
import sqlite3
from decimal import Decimal, ROUND_HALF_UP

from .. import journal
from ..importation.releve_pdf import norme
from ..impot import service as imp
from . import fiches

R_TAUX = "simu_taux_marginal"
DIXIEME = Decimal("0.1")
CENT_FRANCS = 10000                                   # centimes : le montant proposé est arrondi aux 100 francs inférieurs
LIEN_DEPOT = "/fin-annee/exercices-precedents"

# catégories des charges sociales (comptes 5700 à 5799) : d'abord les mots du libellé du compte, sinon son numéro (plans des fiduciaires : 5700 AVS, 5710/5730 accidents,
# 5720/5750 prévoyance) ; le reste (indemnités journalières maladie…) est montré à part et compté dans la part de la société.
CATEGORIES = (("prevoyance", "Prévoyance professionnelle (caisse de pension)", r"prevoyance|\blpp\b|\bbvg\b|caisse de pension|pension"),
              ("accidents", "Assurance-accidents", r"accident|\blaa\b|\buvg\b|\bsuva\b"),
              ("avs", "AVS, AI, APG, chômage et allocations familiales", r"\bavs\b|\bahv\b|\bai\b|\bapg\b|\bac\b|chomage|compensation|familiales|charges sociales|assurances sociales"),
              ("autres", "Autres assurances du personnel (indemnités journalières maladie…)", r"."))
ORDRE = ("avs", "accidents", "prevoyance", "autres")       # ordre d'affichage du détail
LIBELLES = {k: dict((x, l) for x, l, _ in CATEGORIES)[k] for k in ORDRE}
PAR_NUMERO = (("5700", "5709", "avs"), ("5710", "5719", "accidents"), ("5730", "5739", "accidents"), ("5720", "5729", "prevoyance"), ("5750", "5759", "prevoyance"))
RE_PART_SALARIE = re.compile(r"charges sociales|cotisations? sociales|part (du )?salarie|retenues? (sociales|salariales)")
RE_LPP = re.compile(r"prevoyance|\blpp\b|\bbvg\b|pension")

MOTIFS = {
    "aucun_document": "Aucun grand livre d'un exercice précédent n'est déposé : déposer le grand livre de l'an dernier pour que ce taux soit estimé.",
    "sans_salaire": "Le grand livre de l'an dernier ne montre aucun salaire (comptes 5000 à 5699) : pas de taux à en tirer.",
    "sans_detail": "Les comptes annuels de l'an dernier ne séparent pas les salaires des charges sociales : déposer le grand livre de l'an dernier pour que ce taux soit estimé.",
    "sans_charges": "Le grand livre de l'an dernier ne montre aucune charge sociale (comptes 5700 à 5799) : pas de taux à en tirer.",
}


def _open(path):
    c = sqlite3.connect(path, timeout=15, isolation_level=None)
    c.row_factory = sqlite3.Row
    return c


def _pct(part, total): return (Decimal(part) * 100 / Decimal(total)).quantize(DIXIEME, ROUND_HALF_UP)
def texte_taux(t): return format(Decimal(t).normalize(), "f").replace(".", ",") if t is not None else ""
def _txt(t): return format(Decimal(t).quantize(DIXIEME, ROUND_HALF_UP).normalize(), "f").replace(".", ",")


def categorie(numero, libelle):
    """Compte de charges sociales -> 'avs' | 'accidents' | 'prevoyance' | 'autres'."""
    n = norme(libelle or "")
    for k, _, motif in CATEGORIES[:-1]:
        if re.search(motif, n): return k
    for bas, haut, k in PAR_NUMERO:
        if numero and bas <= numero[:4] <= haut: return k
    return "autres"


def _numero(p):
    n = (p["numero"] or "").replace(".", "")
    return n if re.fullmatch(r"[0-9]{4,8}", n) else ""


# ------------------------------------------------------------------------------------------------------------------------------------------ lecture de l'an dernier
def lire_an_dernier(path, annee):
    """Cotisations sociales d'après le dernier document d'un exercice AVANT `annee` (grand livre d'abord, sinon comptes annuels). Lecture seule.
    -> dict(ok, motif, texte, annee_doc, genre, controle_ecart, salaires, employeur {categorie: centimes}, total_employeur, taux_employeur (Decimal %),
            detail [(libellé, centimes, taux)], part_salarie (centimes ou None : non distinguée), part_salarie_detail, taux_salarie (Decimal ou None))."""
    c = _open(path)
    try:
        try:
            docs = [dict(r) for r in c.execute("SELECT * FROM fin_anterieur_document WHERE annee<? ORDER BY annee DESC, genre='grand_livre' DESC, id DESC", (annee,))]
        except sqlite3.OperationalError:
            docs = []
        if not docs: return dict(ok=False, motif="aucun_document", texte=MOTIFS["aucun_document"], annee_doc=None, genre=None)
        doc = docs[0]
        postes = [dict(r) for r in c.execute("SELECT * FROM fin_anterieur_poste WHERE document_id=? AND section IN ('resultat','charge') AND montant IS NOT NULL ORDER BY rang", (doc["id"],))]
        ecritures = [dict(r) for r in c.execute("SELECT compte, libelle, debit, credit FROM fin_anterieur_ecriture WHERE document_id=?", (doc["id"],))] if doc["genre"] == "grand_livre" else []
    finally:
        c.close()
    base = dict(ok=False, annee_doc=doc["annee"], genre=doc["genre"], controle_ecart=doc["controle"] == "ecart")
    numerotes = [p for p in postes if p["nature"] == "compte" and _numero(p)]
    salaires, sociaux, comptes_salaire = 0, [], set()
    if numerotes:
        for p in numerotes:
            n = _numero(p)
            if n[0] == "5" and n[:4] < "5700":
                salaires += p["montant"]; comptes_salaire.add(p["compte"] or n)
            elif "5700" <= n[:4] <= "5799":
                sociaux.append((categorie(n, p["libelle"]), p["libelle"], p["montant"]))
    else:                                                  # comptes annuels sans numéros : postes lus par leurs mots
        lignes = [p for p in postes if p["nature"] in ("poste", "compte")]
        for p in lignes:
            l = norme(p["libelle"] or "")
            if re.search(r"\bsalaires?\b", l) and not re.search(r"charges sociales|assurances sociales", l): salaires += p["montant"]
            elif re.search(r"charges sociales|assurances sociales|prevoyance|\blpp\b|accident", l): sociaux.append((categorie("", p["libelle"]), p["libelle"], p["montant"]))
        if not salaires and any(re.search(r"charges de personnel", norme(p["libelle"] or "")) for p in lignes):
            return dict(base, motif="sans_detail", texte=MOTIFS["sans_detail"])
    if salaires <= 0: return dict(base, motif="sans_salaire", texte=MOTIFS["sans_salaire"])
    employeur = {k: 0 for k in LIBELLES}
    for k, _, v in sociaux: employeur[k] += v
    total = sum(employeur.values())
    if total <= 0: return dict(base, motif="sans_charges", texte=MOTIFS["sans_charges"])
    # part du salarié : écritures de clôture « charges sociales » (et « charges sociales LPP ») portées au compte des salaires
    part = {"avs": 0, "prevoyance": 0}; vu = False
    for e in ecritures:
        if e["compte"] not in comptes_salaire: continue
        l = norme(e["libelle"] or "")
        if RE_PART_SALARIE.search(l):
            vu = True; part["prevoyance" if RE_LPP.search(l) else "avs"] += (e["debit"] or 0) - (e["credit"] or 0)
    part = {k: abs(v) for k, v in part.items()}
    part_total = sum(part.values()) if vu else None
    detail = [(LIBELLES[k], v, _pct(v, salaires)) for k, v in employeur.items() if v]
    return dict(base, ok=True, motif="", texte="", salaires=salaires, employeur=employeur, total_employeur=total, taux_employeur=_pct(total, salaires), detail=detail,
                part_salarie=part_total, part_salarie_detail=[("AVS, AI, APG et chômage", part["avs"], _pct(part["avs"], salaires)), ("Prévoyance professionnelle", part["prevoyance"], _pct(part["prevoyance"], salaires))] if vu else [],
                taux_salarie=_pct(part_total, salaires) if vu and part_total else None)


# ------------------------------------------------------------------------------------------------------------------------------------------ taux marginal gardé
def taux_garde(path):
    """Taux marginal gardé par la personne (Decimal) ou None."""
    c = _open(path)
    try:
        try: r = c.execute("SELECT valeur FROM fin_reglage WHERE cle=?", (R_TAUX,)).fetchone()
        except sqlite3.OperationalError: r = None
    finally: c.close()
    return imp.parse_taux(r["valeur"]) if r else None


def garder_taux(path, texte):
    """« Garder ce taux pour les trois fiches » -> 'ok' | 'taux_invalide' | 'taux_vide'."""
    if not (texte or "").strip(): return "taux_vide"
    t = imp.parse_taux(texte)
    if t is None: return "taux_invalide"
    c = _open(path)
    try: c.execute("INSERT INTO fin_reglage(cle,valeur) VALUES(?,?) ON CONFLICT(cle) DO UPDATE SET valeur=excluded.valeur", (R_TAUX, format(t, "f")))
    finally: c.close()
    journal.log(path, "simu_taux_garde", compteur=1)
    return "ok"


def oublier_taux(path):
    c = _open(path)
    try: n = c.execute("DELETE FROM fin_reglage WHERE cle=?", (R_TAUX,)).rowcount
    finally: c.close()
    if n: journal.log(path, "simu_taux_oublie", compteur=n)
    return bool(n)


# ------------------------------------------------------------------------------------------------------------------------------------------ propositions (calcul pur)
def _p(valeur, phrase, origine, detail=(), aides=(), condition=""):
    return dict(valeur=valeur, phrase=phrase, origine=origine, detail=list(detail), aides=list(aides), condition=condition)


def propositions(ctx, an, garde):
    """Valeurs proposées par fiche et par champ (calcul pur) : {fiche: {champ: dict(valeur (texte du champ), phrase, origine, detail, aides, condition)}}, plus
    « vides » {fiche: {champ: dict(texte, lien)}} pour un champ qui reste vide faute de document (avec le lien pour le déposer).
    ctx : contexte du simulateur (avant_impot, date_defaut, val) ; an : résultat de lire_an_dernier ; garde : taux marginal gardé (Decimal) ou None."""
    val = ctx["val"]; out = {k: {} for k in fiches.CHAMPS}; vides = {k: {} for k in fiches.CHAMPS}
    a_doc = "votre grand livre %s" % an["annee_doc"] if an.get("genre") == "grand_livre" else "vos comptes annuels %s" % an.get("annee_doc")
    ecart = " Attention : le contrôle du dépôt de ce document a trouvé un écart ; chiffres à vérifier." if an.get("controle_ecart") else ""
    # -- taux marginal (partagé par les trois fiches)
    if garde is not None:
        tm = _p(texte_taux(garde), "Votre taux, gardé pour les trois fiches (rachat de caisse de pension, 3e pilier A, salaire ou dividende) : %s %%." % texte_taux(garde), "garde")
    else:
        v = val("prive.taux_marginal_estimation")
        tm = _p(texte_taux(v), "Estimation générale pour Genève (impôts cantonal, communal et fédéral compris) : %s %%, à remplacer par la ligne de votre avis de taxation." % texte_taux(v), "general") if v is not None else None
    for f in ("lpp", "pilier3a", "salaire_dividende"):
        if tm: out[f]["taux_marginal"] = tm
    # -- dates : jour de paiement proposé (le lendemain du dernier relevé, ou aujourd'hui)
    jour = ctx.get("date_defaut")
    if jour:
        dj = _p(jour, "Date proposée : le lendemain du dernier relevé importé (ou aujourd'hui s'il est plus tard), %s." % fiches._jj(jour), "defaut")
        out["salaire_dividende"]["date"] = dj; out["achat"]["date_paiement"] = dj; out["lpp"]["date"] = dj
    # -- cotisations
    sal = out["salaire_dividende"]
    if an.get("ok"):
        te = an["taux_employeur"]
        sal["cot_employeur"] = _p(texte_taux(te), "Estimé d'après %s : %s %% (charges sociales de la société %s ÷ salaires bruts %s).%s" % (a_doc, _txt(te), fiches.chf(an["total_employeur"]), fiches.chf(an["salaires"]), ecart),
                                  "document", [("%s : %s, soit %s %% des salaires" % (l, fiches.chf(m), _txt(t))) for l, m, t in an["detail"]])
        if an.get("taux_salarie") is None:
            sal["cot_employeur"]["phrase"] += " Ce grand livre ne sépare pas les parts retenues sur le salaire : si la fiduciaire a passé les factures entières des assurances sociales en charges, ce taux les contient aussi."
        if an.get("taux_salarie") is not None:
            ts = an["taux_salarie"]
            sal["cot_employe"] = _p(texte_taux(ts), "Estimé d'après %s : %s %% (parts retenues sur les salaires, écritures « charges sociales », %s ÷ salaires bruts %s).%s" % (a_doc, _txt(ts), fiches.chf(an["part_salarie"]), fiches.chf(an["salaires"]), ecart),
                                    "document", [("%s : %s, soit %s %% des salaires" % (l, fiches.chf(m), _txt(t))) for l, m, t in an["part_salarie_detail"] if m])
        else:
            a, ch = val("cotisations.avs_ai_apg_salarie"), val("cotisations.chomage_salarie")
            prev = Decimal(an["employeur"].get("prevoyance", 0)) * 100 / Decimal(an["salaires"])
            if a is not None and ch is not None:
                t = (a + ch + prev).quantize(DIXIEME, ROUND_HALF_UP)
                sal["cot_employe"] = _p(texte_taux(t), "Estimation générale : %s ne distingue pas les parts retenues sur le salaire. AVS, AI, APG %s %% + chômage %s %% (fichier de données, à vérifier) + prévoyance professionnelle au même taux que la part de la société (%s %%) = %s %%." % (
                    a_doc, _txt(a), _txt(ch), _txt(prev), _txt(t)), "general")
        # 3e pilier A : une caisse de pension apparaît dans les charges de la société
        if an["employeur"].get("prevoyance", 0) > 0:
            out["pilier3a"]["affilie"] = _p("oui", "Estimé d'après %s : la société y paie des cotisations de prévoyance professionnelle (caisse de pension). À confirmer : vous êtes peut-être assuré ailleurs, ou pas du tout." % a_doc, "document")
    else:
        vides["salaire_dividende"]["cot_employeur"] = dict(texte=an.get("texte") or MOTIFS["aucun_document"], lien=LIEN_DEPOT if an.get("motif") in ("aucun_document", "sans_detail") else "")
        a, ch = val("cotisations.avs_ai_apg_salarie"), val("cotisations.chomage_salarie")
        if a is not None and ch is not None:
            t = (a + ch).quantize(DIXIEME, ROUND_HALF_UP)
            sal["cot_employe"] = _p(texte_taux(t), "Estimation générale, SANS la prévoyance professionnelle (inconnue sans le grand livre de l'an dernier) : AVS, AI, APG %s %% + chômage %s %% (fichier de données, à vérifier) = %s %%." % (_txt(a), _txt(ch), _txt(t)), "general")
    # -- part du dividende imposée
    q = val("dividende.quote_part_imposee")
    if q is not None:
        sal["quote_part"] = _p(texte_taux(q), "Estimation : %s %% à Genève et pour l'impôt fédéral direct (imposition partielle des dividendes, fichier de données, à vérifier)." % _txt(q), "general",
                               condition=fiches.condition_quote_part(ctx))
    # -- montant à sortir : bénéfice avant impôt prévu, arrondi aux 100 francs inférieurs ; jamais plus
    plafond = (ctx["avant_impot"] // CENT_FRANCS) * CENT_FRANCS if ctx.get("avant_impot") and ctx["avant_impot"] >= CENT_FRANCS else None
    if plafond is not None:
        aides = []
        if an.get("ok"):
            cout = an["salaires"] + an["total_employeur"]
            prop = min((cout // CENT_FRANCS) * CENT_FRANCS, plafond)
            if prop >= CENT_FRANCS:
                aides.append(dict(valeur=str(prop // 100), libelle="Salaire de l'an dernier : %s brut, soit %s avec les cotisations de la société%s — utiliser %s" % (
                    fiches.chf(an["salaires"]), fiches.chf(cout), " (plafonné au bénéfice avant impôt)" if prop < (cout // CENT_FRANCS) * CENT_FRANCS else "", fiches.chf(prop))))
        sal["montant"] = _p(str(plafond // 100), "Proposé : le bénéfice %d avant impôt prévu par le grand livre (%s), arrondi aux 100 francs inférieurs : %s. Jamais plus que ce bénéfice." % (
            ctx["annee"], fiches.chf(ctx["avant_impot"]), fiches.chf(plafond)), "benefice", aides=aides)
    else:
        vides["salaire_dividende"]["montant"] = dict(texte="Pas de bénéfice avant impôt prévu pour %d (grand livre) : aucun montant proposé." % ctx["annee"], lien="")
    return dict(champs=out, vides=vides, an=an)


def construire(path, ctx):
    """Propositions pour l'écran (lecture seule). Une base illisible ne bloque pas l'écran : propositions sans document."""
    try: an = lire_an_dernier(path, ctx["annee"])
    except sqlite3.Error: an = dict(ok=False, motif="aucun_document", texte=MOTIFS["aucun_document"], annee_doc=None, genre=None)
    try: g = taux_garde(path)
    except sqlite3.Error: g = None
    return dict(propositions(ctx, an, g), garde=g)
