"""Règles de rapprochement paiements UBS <-> factures émises (lot F2, plan § 2.4). Fonctions PURES : aucune base, aucun réseau, aucune écriture ; elles reçoivent des
listes et rendent des décisions. Montants en centimes entiers (jamais de flottant), dates ISO.

Ordre de décision (le premier critère suffisant gagne) :
  1. RÉFÉRENCE de paiement (QRR de 27 chiffres ou SCOR « RF… » tirée du numéro de facture) : une référence = une facture (BQR9). Sûr seulement si le montant est EXACTEMENT le
     solde dû ; sinon (paiement partiel, excédent) : proposition.
  2. NUMÉRO de facture lu dans le message ET montant égal au solde dû : sûr. Numéro cité mais montant différent, ou plusieurs numéros : proposition.
  3. Montant exact + contrepartie qui ressemble au client + date dans la fenêtre de paiement : PROPOSITION (jamais automatique). Plusieurs factures possibles : « à vérifier ».
  4. Paiement partiel, groupé (un virement pour plusieurs factures) ou écart de quelques francs (frais ?) : PROPOSITION avec le reste ouvert ; jamais d'arrondi silencieux.
  5. Sinon : à la main.
Seuls les rapprochements « sûrs » (règles 1 et 2) peuvent être posés par le bouton automatique ; une paire que l'utilisateur a annulée n'est plus jamais reproposée."""
import functools
import itertools
import re
import unicodedata
from datetime import date, timedelta
from difflib import SequenceMatcher

from app import billing_rules as rules
from app import qr_bill

METHODES = ("reference", "numero_montant", "montant_client_date", "groupe_partiel", "manuel")
MARGE_RETARD_JOURS = 60          # fenêtre de la règle 3 : de la date de facture à (délai de paiement + cette marge) — un paiement plus tardif n'est pas proposé seul
ECART_FRAIS_CENTIMES = 1000      # un écart inférieur à 10 CHF est signalé « frais bancaires possibles ? » (jamais absorbé)
MAX_GROUPE = 3                   # un virement groupé couvre au plus 3 factures proposées automatiquement
MAX_CANDIDATS_GROUPE = 12        # bornes de la recherche de groupe
MAX_OPTIONS = 6                  # propositions affichées par paiement

_STOP = frozenset("sa sarl sàrl gmbh ag ltd inc llc co cie sas snc de du des la le les et the and fondation association".split()) | {"sarl"}


def _plat(s):
    """Minuscules sans accents ; un autre signe non latin (« ° », « – »…) devient une espace, il ne colle pas deux mots."""
    return "".join(ch if ch.isascii() else ("" if unicodedata.combining(ch) else " ") for ch in unicodedata.normalize("NFKD", str(s or ""))).lower()


def _jetons(s):
    return {t for t in re.split(r"[^a-z0-9]+", _plat(s)) if len(t) >= 3 and not t.isdigit() and t not in _STOP}


def noms_proches(noms, contreparties, libelles=()):
    """Vrai si le paiement ressemble à un paiement de ce client. Une CONTREPARTIE (un nom) doit être presque identique au nom du client (mêmes mots significatifs, ou chaînes
    à 85 % : faute de frappe) : « Autre Client Fictif Sàrl » n'est PAS « Client Fictif SA ». Un LIBELLÉ (texte libre) peut contenir le nom du client parmi d'autres mots. C'est un
    indice pour une PROPOSITION, jamais une preuve."""
    for t in contreparties:
        tt = _jetons(t)
        for n in noms:
            nn = _jetons(n)
            if tt and nn and (nn == tt or SequenceMatcher(None, " ".join(sorted(nn)), " ".join(sorted(tt))).ratio() >= 0.85): return True
    for t in libelles:
        tt = _jetons(t)
        for n in noms:
            nn = _jetons(n)
            if tt and nn and nn <= tt: return True
    return False


def norm_ref(r):
    return "".join(str(r or "").split()).upper()


def references_facture(numero):
    """Les deux références de paiement que peut porter cette facture (QRR si un QR-IBAN est réglé, SCOR sinon) : calculées dans le sens facture -> référence, avec les mêmes
    fonctions que le bulletin QR (BQR9) ; jamais en défaisant les chiffres d'une référence."""
    out = set()
    try: out.add(qr_bill.scor_reference(numero))
    except qr_bill.QrBillError: pass
    if any(ch.isdigit() for ch in str(numero or "")):       # sans chiffre, la bibliothèque donnerait la référence de « 1 » : une fausse référence commune à tous ces numéros
        try: out.add(qr_bill.qrr_reference(numero))
        except qr_bill.QrBillError: pass
    return out


@functools.lru_cache(maxsize=8192)       # BFA-PERF : le cache de « re » ne garde que 512 motifs ; avec 600 factures chaque motif était recompilé pour chaque mouvement (74 s sur 5 000 mouvements)
def _motif_numero(numero):
    k = rules.number_key(numero)
    if re.fullmatch(r"[0-9]{1,6}(?:-[0-9]{1,6}){1,2}", k): corps = "-".join("0*%d" % int(g) for g in k.split("-")); requis = tuple("%d" % int(g) for g in k.split("-"))
    else: corps = re.escape(k); requis = (k,)
    return re.compile(r"(?<![0-9A-Z/-])" + corps + r"(?![0-9A-Z/-])"), requis


def _dans(numero, texte):
    """Recherche dans un texte DÉJÀ normalisé (_texte_pour_numero). Pré-filtre : les chiffres du numéro (sans zéros de tête) doivent figurer dans le texte, condition nécessaire du motif : même résultat, bien moins de recherches."""
    motif, requis = _motif_numero(numero)
    for r in requis:
        if r not in texte: return False
    return bool(motif.search(texte))


def numero_dans_texte(numero, texte):
    """Le numéro de facture figure-t-il dans le texte, comme mot entier ? (« 2026-3 » n'est pas dans « 2026-31 » ni « 12026-3 » ; les zéros de tête ne comptent pas.)"""
    return _dans(numero, _texte_pour_numero(texte))


def _texte_pour_numero(texte):
    """Le texte d'un paiement mis sous la forme où l'on cherche un numéro de facture (tirets unifiés, sans accents, majuscules) : à faire UNE fois par paiement, pas une fois par facture."""
    t = str(texte or "").replace("–", "-").replace("—", "-")
    return _plat(t).upper()


def _jour(s):
    return date.fromisoformat(s)


def _ligne(f, montant, du):
    return dict(facture_id=f["id"], numero=f["numero"], client=f["client"], montant=montant, du=du[f["id"]], reste=du[f["id"]] - montant)


def _option(lignes, methode, note=""):
    return dict(cle="+".join(str(l["facture_id"]) for l in lignes), lignes=lignes, methode=methode, note=note)


def _note_ecart(f, montant, du):
    d = du[f["id"]] - montant
    if d > 0 and montant > 0: return "paiement partiel : il restera %d,%02d à payer%s" % (d // 100, d % 100, " (frais bancaires possibles ?)" if d <= ECART_FRAIS_CENTIMES else "")
    if d < 0: return "le paiement dépasse le solde dû de %d,%02d (la différence reste à vérifier)" % (-d // 100, -d % 100)
    return ""


def etat_depart(factures, liens):
    """(du restant par facture, restant par mouvement) après les rapprochements ACTIFS déjà posés."""
    du = {f["id"]: f["du"] for f in factures}
    for l in liens: du[l["facture_id"]] = du.get(l["facture_id"], 0) - l["montant_centimes"]
    du = {k: max(0, v) for k, v in du.items()}
    pris = {}
    for l in liens: pris[l["mouvement_id"]] = pris.get(l["mouvement_id"], 0) + l["montant_centimes"]
    return du, pris


def analyser(mouvements, factures, liens, annules, delai, aujourd_hui=None):
    """-> dict(auto=[décisions sûres à poser], a_verifier=[…], sans_piste=[mouvements], du={id facture: solde}, restant={id mouvement: reste à affecter}).
    mouvements : {id, date, montant_centimes, libelle, contrepartie, reference} ; factures : voir facturation.factures ; liens : rapprochements actifs
    {mouvement_id, facture_id, montant_centimes} ; annules : ensemble de paires (mouvement_id, facture_id) annulées par l'utilisateur ; delai : jours de paiement."""
    annules = set(annules) | {(l["mouvement_id"], l["facture_id"]) for l in liens}       # une paire déjà liée (ou annulée) n'est jamais reproposée : un seul lien actif par paire
    du, pris = etat_depart(factures, liens)
    restant = {m["id"]: m["montant_centimes"] - pris.get(m["id"], 0) for m in mouvements if m["montant_centimes"] > 0}
    refs = {}
    for f in factures:
        for r in references_facture(f["numero"]): refs.setdefault(r, []).append(f)
    ordre = sorted((m for m in mouvements if restant.get(m["id"], 0) > 0), key=lambda m: (m["date"], m["id"]))

    def identite(m):
        """('reference'|'numero', [factures]) quand le paiement désigne lui-même une ou plusieurs factures, sinon (None, [])."""
        r = norm_ref(m["reference"])
        if r and r in refs:
            fs = [f for f in refs[r] if (m["id"], f["id"]) not in annules]
            if fs: return "reference", fs
        texte = _texte_pour_numero("%s %s" % (m["libelle"] or "", m["contrepartie"] or ""))
        fs = [f for f in factures if (m["id"], f["id"]) not in annules and _dans(f["numero"], texte)]
        return ("numero", fs) if fs else (None, [])

    # --- passe 1 : les rapprochements SÛRS, posés l'un après l'autre (un solde déjà couvert par un paiement précédent n'est plus disponible)
    auto = []
    for m in ordre:
        src, fs = identite(m)
        if src and len(fs) == 1 and du[fs[0]["id"]] > 0 and restant[m["id"]] == du[fs[0]["id"]]:
            f = fs[0]
            auto.append(dict(mouvement_id=m["id"], facture_id=f["id"], numero=f["numero"], montant=restant[m["id"]], methode="reference" if src == "reference" else "numero_montant"))
            du[f["id"]] = 0; restant[m["id"]] = 0
    deja = {a["mouvement_id"] for a in auto}

    # --- passe 2 : ce qui reste est « à vérifier » (proposition, ambiguïté) ou sans piste
    a_verifier, sans_piste = [], []
    for m in ordre:
        if m["id"] in deja: continue
        r = restant[m["id"]]
        src, fs = identite(m)
        verif = None
        if src:
            meth = "reference" if src == "reference" else "numero_montant"
            ouvertes = [f for f in fs if du[f["id"]] > 0]
            if len(fs) == 1 and not ouvertes:
                verif = dict(motif="deja_payee", texte="Ce paiement désigne la facture %s, qui est déjà soldée : paiement en double, ou autre facture ?" % fs[0]["numero"], options=[])
            elif len(fs) == 1:
                f = fs[0]; verif = dict(motif="montant_different", texte="Ce paiement désigne la facture %s mais le montant ne correspond pas au solde dû." % f["numero"],
                                        options=[_option([_ligne(f, min(r, du[f["id"]]), du)], meth, _note_ecart(f, r, du))])
            elif src == "reference":
                verif = dict(motif="reference_multiple", texte="Cette référence de paiement correspond à plusieurs numéros de facture : choisir la bonne.",
                             options=[_option([_ligne(f, min(r, du[f["id"]]), du)], meth) for f in ouvertes[:MAX_OPTIONS]])
            else:
                if len(ouvertes) >= 2 and sum(du[f["id"]] for f in ouvertes) == r:
                    verif = dict(motif="groupe", texte="Un virement pour plusieurs factures : le total correspond exactement à la somme de leurs soldes.",
                                 options=[_option([_ligne(f, du[f["id"]], du) for f in ouvertes], "groupe_partiel")])
                else:
                    verif = dict(motif="plusieurs_factures", texte="Plusieurs numéros de facture sont cités dans ce paiement : choisir la ou les bonnes.",
                                 options=[_option([_ligne(f, min(r, du[f["id"]]), du)], meth) for f in ouvertes[:MAX_OPTIONS]])
        else:
            fenetre = []
            for f in factures:
                if du[f["id"]] <= 0 or (m["id"], f["id"]) in annules: continue
                try: d0 = _jour(f["date"]); dm = _jour(m["date"])
                except (TypeError, ValueError): continue
                if d0 <= dm <= d0 + timedelta(days=delai + MARGE_RETARD_JOURS): fenetre.append(f)
            nommees = [f for f in fenetre if noms_proches(f["noms"], [m["contrepartie"]], [m["libelle"]])]
            exactes = [f for f in nommees if du[f["id"]] == r]
            if exactes:
                verif = (dict(motif="probable", texte="Même montant et même nom que la facture %s : à confirmer." % exactes[0]["numero"], options=[_option([_ligne(exactes[0], r, du)], "montant_client_date")])
                         if len(exactes) == 1 else
                         dict(motif="plusieurs_factures", texte="%d factures de ce client ont exactement ce montant : choisir la bonne." % len(exactes),
                              options=[_option([_ligne(f, r, du)], "montant_client_date") for f in exactes[:MAX_OPTIONS]]))
            elif nommees:
                groupes = []
                pool = nommees[:MAX_CANDIDATS_GROUPE]
                for k in range(2, MAX_GROUPE + 1):
                    groupes += [g for g in itertools.combinations(pool, k) if sum(du[f["id"]] for f in g) == r]
                if groupes:
                    verif = dict(motif="groupe", texte="Un virement pour plusieurs factures de ce client : le total correspond exactement à la somme de leurs soldes.",
                                 options=[_option([_ligne(f, du[f["id"]], du) for f in g], "groupe_partiel") for g in groupes[:MAX_OPTIONS]])
                elif len(nommees) == 1:
                    f = nommees[0]
                    verif = dict(motif="montant_different", texte="Ce paiement ressemble à un paiement de %s mais le montant ne correspond pas au solde de la facture %s." % (f["client"], f["numero"]),
                                 options=[_option([_ligne(f, min(r, du[f["id"]]), du)], "groupe_partiel", _note_ecart(f, r, du))])
                else:
                    verif = dict(motif="plusieurs_factures", texte="Ce paiement ressemble à un paiement de ce client, qui a plusieurs factures ouvertes : choisir laquelle (ou lesquelles).",
                                 options=[_option([_ligne(f, min(r, du[f["id"]]), du)], "groupe_partiel", _note_ecart(f, r, du)) for f in nommees[:MAX_OPTIONS]])
        if verif: a_verifier.append(dict(mouvement=m, restant=r, **verif))
        else: sans_piste.append(m)
    return dict(auto=auto, a_verifier=a_verifier, sans_piste=sans_piste, du=du, restant=restant)


def candidats_historiques(paiement, historiques, refus=()):
    """BILL-RAPPROCHER-HISTORIQUE — factures historiques qu'un paiement peut régler : montant IDENTIQUE au centime (TTC = HT, pas de TVA) et facture datée au plus tard le
    jour du paiement ; la plus proche en date d'abord (puis la plus ancienne saisie). Jamais une décision : une proposition à confirmer.
    paiement : {id, date, montant} (montant = part pas encore reliée) ; historiques : [{id, date, montant, …}] PAS encore reliées ; refus : paires (paiement, historique) annulées."""
    out = [h for h in historiques if h["montant"] == paiement["montant"] and h["date"] <= paiement["date"] and (paiement["id"], h["id"]) not in refus]
    return sorted(out, key=lambda h: ((_jour(paiement["date"]) - _jour(h["date"])).days, h["id"]))


def affecter_historiques(paiements, historiques, refus=()):
    """Chaque paiement (du plus ancien au plus récent) reçoit au plus UNE facture historique candidate, la plus proche en date, chacune servant une seule fois.
    -> {id paiement: facture historique}. Les candidates d'un paiement plus ancien le sont aussi d'un plus récent (hors paires refusées) : cet ordre en relie le plus grand nombre."""
    prises, out = set(), {}
    for p in sorted(paiements, key=lambda p: (p["date"], p["id"])):
        h = next((h for h in candidats_historiques(p, historiques, refus) if h["id"] not in prises), None)
        if h is not None: prises.add(h["id"]); out[p["id"]] = h
    return out


def statut_facture(f, du_restant, paiements, aujourd_hui, delai):
    """Situation d'une facture : {statut, echeance, retard_jours, date_paiement, delai_reel_jours, paye, du_restant}.
    paiements : [(date ISO, centimes)] des rapprochements actifs de cette facture.
    statut : « soldee_avoir » (rien à payer après avoirs), « payee », « partielle », « ouverte » (pas encore échue), « en_retard » (échue, rien ou presque payé)."""
    paye = sum(c for _, c in paiements)
    echeance = _jour(f["date"]) + timedelta(days=delai)
    r = dict(echeance=echeance.isoformat(), paye=paye, du_restant=du_restant, retard_jours=0, date_paiement=None, delai_reel_jours=None)
    if f["du"] == 0 and f["ttc"] > 0: r["statut"] = "soldee_avoir"; return r
    if du_restant == 0:
        dp = max((_jour(d) for d, _ in paiements), default=None)
        r.update(statut="payee", date_paiement=dp.isoformat() if dp else None)
        if dp: r.update(delai_reel_jours=(dp - _jour(f["date"])).days, retard_jours=max(0, (dp - echeance).days))
        return r
    r["statut"] = "partielle" if paye > 0 else "ouverte"
    retard = (aujourd_hui - echeance).days if aujourd_hui else 0
    if retard > 0:
        r["retard_jours"] = retard
        if r["statut"] == "ouverte": r["statut"] = "en_retard"
    return r
