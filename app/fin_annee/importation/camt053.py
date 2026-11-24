# COPIE (BFA-F1, 18/11/2026) de /root/akin-etape1-finances/infra/vault-mac/finances-ingest/akin_finances/camt053.py — dépôt Akin Finances au commit 1cae42d, sha256 de l'original 486c23885ffe4aaf…
# Copie, pas dépendance : adaptations éventuelles listées dans docs/FIN-ANNEE-F1.md (section « Origine des copies »).
"""camt.053 (ISO 20022, relevé de compte) : versions .02 à .08 (espace de noms ignoré, structure commune).
XML lu avec le parseur standard, DOCTYPE et entités refusés (pas de lecture externe, pas d'expansion d'entités)."""
import xml.etree.ElementTree as ET
from xml.parsers import expat
from dataclasses import replace

from .modele import ErreurFormat, Releve, Transaction
from .montants import parse_date, parse_montant, qrr_valide
from .normalisation import espaces, finaliser, nettoyer, sha256

TAILLE_MAX = 50 * 1024 * 1024


def _refuse(*_a):
    raise ErreurFormat("DOCTYPE/entité refusé")


def _arbre(donnees):
    garde = expat.ParserCreate()  # première passe : refuse tout DOCTYPE / entité avant de construire l'arbre
    garde.StartDoctypeDeclHandler = _refuse
    garde.EntityDeclHandler = _refuse
    try:
        garde.Parse(donnees, True)
        racine = ET.fromstring(donnees)
    except (ET.ParseError, expat.ExpatError):
        raise ErreurFormat("XML mal formé") from None
    for e in racine.iter():
        e.tag = e.tag.rsplit("}", 1)[-1]
    return racine


def _txt(e, chemin):
    n = e.find(chemin) if e is not None else None
    return espaces(n.text) if n is not None and n.text else None


def _date(e, chemin):
    v = _txt(e, chemin + "/Dt") or _txt(e, chemin + "/DtTm") or _txt(e, chemin)
    return parse_date(v[:10]) if v else None        # date calendaire ISO exigée : une chaîne quelconque ne devient jamais une date


def _montant(e):
    a = e.find("Amt")
    if a is None or not a.text:
        raise ErreurFormat("montant absent")
    v = abs(parse_montant(a.text, "."))
    return v, (a.get("Ccy") or "").upper()


def _signe(e, inverse=False):
    sens = _txt(e, "CdtDbtInd")
    if sens not in ("CRDT", "DBIT"):
        raise ErreurFormat("sens CRDT/DBIT absent")
    return 1 if (sens == "CRDT") != inverse else -1


def parse_camt053(donnees, *, comptes=None, opaque=False):
    """-> liste de Releve (un par <Stmt>). `comptes` : {IBAN sans espaces: identifiant interne}, sinon l'IBAN sert d'identifiant.
    `opaque=True` : le numéro de compte du fichier n'est JAMAIS conservé. Il est cherché (majuscules, sans espaces) dans `comptes` ; trouvé, le relevé porte
    l'identifiant interne ; sinon `compte` = « non-relie-N » (N = rang du relevé) et `compte_relie` = False : l'appelant décide, sans déduire quoi que ce soit du texte."""
    if len(donnees) > TAILLE_MAX:
        raise ErreurFormat("fichier trop volumineux")
    racine = _arbre(donnees)
    if racine.tag != "Document" or racine.find("BkToCstmrStmt") is None:
        raise ErreurFormat("ce n'est pas un camt.053")
    empreinte = sha256(donnees)
    sortie = []
    for rang, stmt in enumerate(racine.findall("BkToCstmrStmt/Stmt"), 1):
        iban = (_txt(stmt, "Acct/Id/IBAN") or _txt(stmt, "Acct/Id/Othr/Id") or "").replace(" ", "")
        if not iban:
            raise ErreurFormat("compte absent")
        relie = True
        if opaque:
            compte = (comptes or {}).get(iban.upper())
            relie = compte is not None
            compte = compte or "non-relie-%d" % rang
        else:
            compte = (comptes or {}).get(iban, iban)
        devise = _txt(stmt, "Acct/Ccy")
        soldes = {}
        for b in stmt.findall("Bal"):
            code = _txt(b, "Tp/CdOrPrtry/Cd")
            v, ccy = _montant(b)
            soldes.setdefault(code, (v * _signe(b), ccy, _date(b, "Dt")))
        ouv = soldes.get("OPBD") or soldes.get("PRCD")
        clo = soldes.get("CLBD")
        devise = devise or (ouv or clo or (None, "CHF"))[1]
        anomalies, txs, ignorees = [], [], 0
        for ntry in stmt.findall("Ntry"):
            statut = _txt(ntry, "Sts/Cd") or _txt(ntry, "Sts")
            if statut and statut != "BOOK":
                ignorees += 1
                continue
            v, ccy = _montant(ntry)
            signe = _signe(ntry, inverse=(_txt(ntry, "RvslInd") or "").lower() == "true")
            comptable = _date(ntry, "BookgDt")
            if not comptable:
                raise ErreurFormat("date comptable absente")
            valeur = _date(ntry, "ValDt") or comptable
            details = ntry.findall("NtryDtls/TxDtls")
            parts = []
            if len(details) > 1:  # écriture groupée : une transaction par TxDtls si chacune porte son montant
                for d in details:
                    a = d.find("AmtDtls/TxAmt/Amt") if d.find("AmtDtls/TxAmt/Amt") is not None else d.find("Amt")
                    if a is None or not a.text:
                        parts = []
                        break
                    parts.append((d, abs(parse_montant(a.text, ".")), (a.get("Ccy") or ccy).upper()))
                if parts and sum(p[1] for p in parts) != v:
                    anomalies.append("ecriture_groupee_incoherente")
                    parts = []
            if not parts:
                parts = [(details[0] if details else None, v, ccy)]
            for d, mt, dv in parts:
                txs.append(_transaction(ntry, d, compte, comptable, valeur, signe * mt, dv, signe))
        periode = (_date(stmt, "FrToDt/FrDtTm"), _date(stmt, "FrToDt/ToDtTm"))
        debut = periode[0] or (ouv[2] if ouv else None)
        fin = periode[1] or (clo[2] if clo else None)
        txs = finaliser([replace(t, source=empreinte) for t in txs])
        sortie.append(Releve(compte=compte, format="camt053", sha256=empreinte, devise=devise, transactions=txs,
                             solde_ouverture=ouv[0] if ouv else None, solde_cloture=clo[0] if clo else None,
                             origine_soldes="fichier" if ouv and clo else None, periode_debut=debut, periode_fin=fin,
                             periode_declaree=bool(debut and fin), version=_version(donnees), ignorees=ignorees,
                             anomalies=anomalies, compte_relie=relie))
    if not sortie:
        raise ErreurFormat("aucun relevé dans le fichier")
    return sortie


def _version(donnees):
    i = donnees.find(b"camt.053.")
    return donnees[i:i + 15].decode("ascii", "replace") if i >= 0 else None


def _transaction(ntry, d, compte, comptable, valeur, montant, devise, signe):
    ustrd = [espaces(u.text) for u in (d.findall("RmtInf/Ustrd") if d is not None else []) if u.text]
    brut = " ".join(ustrd) or (_txt(d, "AddtlTxInf") if d is not None else None) or _txt(ntry, "AddtlNtryInf") or ""
    propre, mode, ref_libre = nettoyer(brut)
    ref, type_ref = None, None
    if d is not None:
        ref = _txt(d, "RmtInf/Strd/CdtrRefInf/Ref")
        type_ref = _txt(d, "RmtInf/Strd/CdtrRefInf/Tp/CdOrPrtry/Prtry") or _txt(d, "RmtInf/Strd/CdtrRefInf/Tp/CdOrPrtry/Cd")
    if ref and not type_ref:
        type_ref = "QRR" if qrr_valide(ref) else None
    if not ref and ref_libre:
        ref, type_ref = ref_libre, "QRR"
    partie = "Dbtr" if signe > 0 else "Cdtr"
    nm = None
    if d is not None:
        n = d.find("RltdPties/%s" % partie)
        nm = _txt(n, ".//Nm") if n is not None else None
    ref_banque = _txt(ntry, "AcctSvcrRef") or (_txt(d, "Refs/AcctSvcrRef") if d is not None else None) or _txt(ntry, "NtryRef")
    return Transaction(compte=compte, date=comptable, valeur=valeur, montant_centimes=montant, devise=devise, libelle=propre,
                       libelle_brut=brut, contrepartie=nm, reference=ref, type_reference=type_ref, ref_banque=ref_banque, mode=mode)
