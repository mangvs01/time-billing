"""Jeux de test FICTIFS pour les relevés UBS (lot F1) : tout est inventé (noms, montants, références) ; l'IBAN est un IBAN suisse fictif à clé de contrôle valide.
Aucun fichier réel, aucune donnée de production. Les formats imitent la documentation publique : camt.053.001.04 (ISO 20022) et export CSV de l'e-banking UBS
(préambule « clé;valeur », colonnes Débit / Crédit / Sous-montant / Solde / Description1-3). Le CSV est « à confirmer sur un vrai relevé »."""
from xml.sax.saxutils import escape

from app.fin_annee.importation import iban as ibanlib
from app.fin_annee.importation.montants import cle_modulo10

BBAN = "00230000000777771"                       # fictif : 5 chiffres d'établissement + 12 chiffres de compte
IBAN = "CH" + ibanlib.cle_controle("CH", BBAN) + BBAN
IBAN_AUTRE = "CH" + ibanlib.cle_controle("CH", "00230000000888882") + "00230000000888882"
IBAN_ESPACES = " ".join(IBAN[i:i + 4] for i in range(0, len(IBAN), 4))


def qrr(base):
    """Référence QR de 27 chiffres à clé valide, tirée d'un entier fictif."""
    s = str(base).zfill(26)
    return s + cle_modulo10(s)


def centimes(n):
    return "%s%d.%02d" % ("-" if n < 0 else "", abs(n) // 100, abs(n) % 100)


# ------------------------------------------------------------------ camt.053
# une écriture : dict(date, montant (centimes, signé), libelle, nom, ref, statut, ref_banque)
def ecriture(date, montant, libelle="", nom="", ref=None, statut="BOOK", ref_banque=None, valeur=None):
    return dict(date=date, montant=montant, libelle=libelle, nom=nom, ref=ref, statut=statut, ref_banque=ref_banque, valeur=valeur or date)


def _ntry(e, devise):
    sens = "CRDT" if e["montant"] > 0 else "DBIT"
    partie = "Dbtr" if e["montant"] > 0 else "Cdtr"
    rmt = ""
    if e["ref"]:
        rmt = "<RmtInf><Strd><CdtrRefInf><Tp><CdOrPrtry><Prtry>QRR</Prtry></CdOrPrtry></Tp><Ref>%s</Ref></CdtrRefInf></Strd></RmtInf>" % e["ref"]
    elif e["libelle"]:
        rmt = "<RmtInf><Ustrd>%s</Ustrd></RmtInf>" % escape(e["libelle"])
    nom = "<RltdPties><%s><Nm>%s</Nm></%s></RltdPties>" % (partie, escape(e["nom"]), partie) if e["nom"] else ""
    rb = "<AcctSvcrRef>%s</AcctSvcrRef>" % e["ref_banque"] if e["ref_banque"] else ""
    return ("<Ntry><Amt Ccy=\"%s\">%s</Amt><CdtDbtInd>%s</CdtDbtInd><Sts>%s</Sts><BookgDt><Dt>%s</Dt></BookgDt><ValDt><Dt>%s</Dt></ValDt>%s"
            "<NtryDtls><TxDtls>%s%s</TxDtls></NtryDtls></Ntry>" % (devise, centimes(abs(e["montant"])), sens, e["statut"], e["date"], e["valeur"], rb, nom, rmt))


def _bal(code, montant, date, devise):
    return ("<Bal><Tp><CdOrPrtry><Cd>%s</Cd></CdOrPrtry></Tp><Amt Ccy=\"%s\">%s</Amt><CdtDbtInd>%s</CdtDbtInd><Dt><Dt>%s</Dt></Dt></Bal>"
            % (code, devise, centimes(abs(montant)), "CRDT" if montant >= 0 else "DBIT", date))


def stmt(ecritures, ouverture, debut, fin, iban=IBAN, devise="CHF", cloture=None, identifiant="S1"):
    """Un <Stmt>. cloture=None : calculée (ouverture + écritures comptabilisées) ; sinon valeur imposée (pour fabriquer un fichier incohérent)."""
    somme = sum(e["montant"] for e in ecritures if e["statut"] == "BOOK")
    clo = ouverture + somme if cloture is None else cloture
    return ("<Stmt><Id>%s</Id><FrToDt><FrDtTm>%sT00:00:00</FrDtTm><ToDtTm>%sT23:59:59</ToDtTm></FrToDt><Acct><Id><IBAN>%s</IBAN></Id><Ccy>%s</Ccy></Acct>%s%s%s</Stmt>"
            % (identifiant, debut, fin, iban, devise, _bal("OPBD", ouverture, debut, devise), _bal("CLBD", clo, fin, devise),
               "".join(_ntry(e, devise) for e in ecritures)))


def camt(*stmts, version="camt.053.001.04", doctype=False):
    entete = "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n" + ("<!DOCTYPE Document [<!ENTITY x \"y\">]>\n" if doctype else "")
    return (entete + "<Document xmlns=\"urn:iso:std:iso:20022:tech:xsd:%s\"><BkToCstmrStmt><GrpHdr><MsgId>FICTIF-1</MsgId><CreDtTm>2026-10-31T10:00:00</CreDtTm></GrpHdr>%s"
            "</BkToCstmrStmt></Document>" % (version, "".join(stmts))).encode("utf-8")


# Octobre 2026 fictif : encaissement QR, loyer, abonnement, deux paiements identiques le même jour, frais.
def ecritures_octobre():
    return [
        ecriture("2026-10-02", 1250000, nom="Client Fictif SA", ref=qrr(2026100201), ref_banque="FICT-0001"),
        ecriture("2026-10-05", -180000, libelle="Loyer bureau fictif octobre", nom="Régie Imaginaire SA", ref_banque="FICT-0002"),
        ecriture("2026-10-12", -4900, libelle="Achat carte débit Café Imaginaire", ref_banque="FICT-0003"),
        ecriture("2026-10-12", -4900, libelle="Achat carte débit Café Imaginaire", ref_banque="FICT-0004"),
        ecriture("2026-10-20", 320000, libelle="Paiement client fictif 2", nom="Autre Client Fictif Sàrl", ref_banque="FICT-0005"),
        ecriture("2026-10-31", -1500, libelle="Frais de tenue de compte fictifs", ref_banque="FICT-0006"),
        ecriture("2026-10-31", 99900, libelle="Ecriture en attente", statut="PDNG"),
    ]


OUVERTURE_OCTOBRE = 4125000


def camt_octobre():
    return camt(stmt(ecritures_octobre(), OUVERTURE_OCTOBRE, "2026-10-01", "2026-10-31"))


# ------------------------------------------------------------------ CSV UBS (à confirmer)
ENTETES = {
    "fr": ("Numéro de compte:", "IBAN:", "Du:", "Au:", "Solde initial:", "Solde final:", "Evaluation en:", "Nombre de transactions dans cette période:",
           "Date de transaction;Heure de transaction;Date de comptabilisation;Date de valeur;Monnaie;Débit;Crédit;Sous-montant;Solde;N° de transaction;Description1;Description2;Description3;Notes de bas de page;"),
    "en": ("Account number:", "IBAN:", "From:", "Until:", "Opening balance:", "Closing balance:", "Valuation in:", "Number of transactions in this period:",
           "Trade date;Trade time;Booking date;Value date;Currency;Debit;Credit;Individual amount;Balance;Transaction no.;Description1;Description2;Description3;Footnotes;"),
    "de": ("Kontonummer:", "IBAN:", "Von:", "Bis:", "Anfangssaldo:", "Schlusssaldo:", "Bewertet in:", "Anzahl Transaktionen in diesem Zeitraum:",
           "Abschlussdatum;Abschlusszeit;Buchungsdatum;Valutadatum;Währung;Belastung;Gutschrift;Einzelbetrag;Saldo;Transaktions-Nr.;Beschreibung1;Beschreibung2;Beschreibung3;Fussnoten;"),
}


def ligne_csv(date, montant, solde, d1="", d2="", d3="", devise="CHF", sous=None, signe_debit="-", numero="9990001"):
    """Une ligne du tableau ; montant signé en centimes (None + sous = ligne de détail d'une écriture groupée)."""
    debit = credit = ""
    if montant is not None:
        if montant < 0: debit = signe_debit + centimes(abs(montant))
        else: credit = centimes(montant)
    return ";".join([date, "", date, date, devise, debit, credit, centimes(sous) if sous is not None else "", centimes(solde) if solde is not None else "", numero, d1, d2, d3, ""]) + ";"


def csv_ubs(lignes, ouverture, cloture, langue="fr", iban=IBAN_ESPACES, debut="2026-10-01", fin="2026-10-31", sans_iban=False, devise="CHF", encodage="utf-8-sig",
            preambule_soldes=True):
    """CSV UBS fictif. `lignes` : lignes déjà formatées (du plus récent au plus ancien, comme l'e-banking)."""
    e = ENTETES[langue]
    pre = ["%s;0230 00777771.M1;" % e[0]]
    if not sans_iban: pre.append("%s;%s;" % (e[1], iban))
    pre += ["%s;%s;" % (e[2], debut), "%s;%s;" % (e[3], fin)]
    if preambule_soldes: pre += ["%s;%s;" % (e[4], centimes(ouverture)), "%s;%s;" % (e[5], centimes(cloture))]
    pre += ["%s;%s;" % (e[6], devise), "%s;%d;" % (e[7], len(lignes)), "", e[8]]
    texte = "\r\n".join(pre + list(lignes)) + "\r\n"
    return texte.encode(encodage)


def csv_octobre(langue="fr", **kw):
    """Les mêmes mouvements que camt_octobre (sans l'écriture en attente), du plus récent au plus ancien, soldes courants cohérents."""
    mv = [e for e in ecritures_octobre() if e["statut"] == "BOOK"]
    solde, lignes = OUVERTURE_OCTOBRE, []
    for e in mv:
        solde += e["montant"]
        lignes.append(ligne_csv(e["date"], e["montant"], solde, e["libelle"] or e["nom"], "", "", numero="FICT-%s" % e["ref_banque"][-4:]))
    return csv_ubs(lignes[::-1], OUVERTURE_OCTOBRE, solde, langue, **kw)
