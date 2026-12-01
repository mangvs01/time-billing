"""BILL-RC56-VENTILER — jeux ENTIÈREMENT INVENTÉS, fabriqués en mémoire : export CSV UBS d'un mois avec des ordres groupés dont le DÉTAIL suit la ligne totale.

STRUCTURE reproduite : celle relevée par le superviseur le 01/12 sur les vrais exports du propriétaire (valeurs masquées, jamais vues ici) :
  ligne totale  : date;;date;date;CHF;-1234.50;;;solde;n° de transaction;Ordre groupé e-banking;;Total: 3 e-paiements effectués (*1);…
  lignes détail : ;;;;CHF;;;-800.00;;n° de transaction;<nom du bénéficiaire>;<adresse>;;<Notes : IBAN, référence QR, communication>
(sans date, ni débit/crédit, ni solde ; le bénéficiaire en Description1, son adresse en Description2, l'IBAN et la communication dans « Notes de bas de page »).
Noms, adresses, IBAN (clé valide, fictifs), références et montants inventés."""
import datetime as dt

from tests import fixtures_fin_annee as fx
from tests import fixtures_fin_annee_rc53 as f53
from tests import fixtures_fin_annee_rc54 as f54

iban = f54.iban
IBAN_DELTA, IBAN_EPSILON, IBAN_ZETA, IBAN_ANNA, IBAN_BRUNO = iban(11), iban(12), iban(13), iban(14), iban(15)


def _notes(ib, ref, communication):
    return "IBAN: %s; Référence QR: %s; Communication: %s" % (ib, ref, communication)


def factures(mois):
    """Ordre groupé de 3 factures fournisseurs (le même tiers revient chaque mois, la communication change)."""
    return [(-80000, "Fournisseur Delta Sàrl", "Rue Fictive 9, 1000 Lausanne", _notes(IBAN_DELTA, "21 00000 00003 13947 14300 0%02d01" % mois, "Facture D-%d" % (100 + mois))),
            (-42050, "Imprimerie Epsilon SA", "Route Inventée 4, 1700 Fribourg", _notes(IBAN_EPSILON, "21 00000 00003 13947 14300 0%02d02" % mois, "Facture E-%d" % (200 + mois))),
            (-15000, "Zeta Conseil", "Place Imaginaire 2, 1003 Lausanne", _notes(IBAN_ZETA, "21 00000 00003 13947 14300 0%02d03" % mois, "Note d'honoraires %d" % mois))]


def salaires(mois):
    m = f54.MOIS.get(mois, str(mois))
    return [(-520000, "Anna Fictive", "Chemin Inventé 1, 1227 Carouge", "IBAN: %s; Communication: Salaire %s 2026" % (IBAN_ANNA, m)),
            (-430000, "Bruno Exemple", "Avenue Fictive 3, 1205 Genève", "IBAN: %s; Communication: Salaire %s 2026" % (IBAN_BRUNO, m))]


def operations(mois, annee=2026, groupes=None):
    """[(date, (D1, D2, D3), centimes, [(sous-montant, nom, adresse, notes)] | None)] du mois. `groupes` : remplace les deux ordres groupés (liste de listes)."""
    d = lambda j: dt.date(annee, mois, j)                                       # noqa: E731
    ops = [
        (d(2), f54._desc("Client Exemple SA", "Avenue Fictive 10; 1204 Genève; Suisse", "Crédit", "Facture 2026-%02d honoraires" % mois, iban(90), "26%02d0201" % mois), 1450000, None),
        (d(3), f54._desc("Gérance du Lac SA", "Quai Imaginaire 1; 1201 Genève; Suisse", "Ordre e-banking", "Loyer bureaux %d" % mois, f54.IBAN_GERANCE, "26%02d0301" % mois), -320000, None),
        (d(28), ("Prix pour ordres de paiement e-banking", "Frais", "Décompte %02d.%d" % (mois, annee)), -350, None),
    ]
    for j, sous in zip((15, 25), groupes if groupes is not None else (factures(mois), salaires(mois))):
        ops.append((d(j), ("Ordre groupé e-banking", "", "Total: %d e-paiements effectués (*1)" % len(sous)), sum(v for v, *_ in sous), sous))
    return sorted(ops, key=lambda o: o[0])


def csv_ubs(mois, annee=2026, groupes=None, details=True, soldes=True, total_force=None):
    """Export CSV UBS (nouvel e-banking, français) inventé : du plus récent au plus ancien, BOM, préambule aux soldes vides. `details=False` : le même relevé SANS
    ses lignes « Sous-montant » (forme d'un fichier dont le détail manque) ; `total_force` : montant imposé à la 1re ligne totale."""
    ops = operations(mois, annee, groupes)
    debut, fin = dt.date(annee, mois, 1), (dt.date(annee + (mois == 12), mois % 12 + 1, 1) - dt.timedelta(days=1))
    pre, entete = f53.NOUVEAU["fr"]
    s, blocs, force = 50000000 + mois * 100, [], total_force
    for k, (d, desc, c, sous) in enumerate(ops):
        if sous is not None and force is not None:
            c, force = force, None
        s += c
        txn = "%04d%02d%02dFI%07d" % (annee, mois, d.day, k)
        cell = [d.isoformat(), "", d.isoformat(), d.isoformat(), "CHF", f53._mt(c) if c < 0 else "", f53._mt(c) if c > 0 else "", "", f53._mt(s) if soldes else "",
                txn, f53._q(desc[0]), f53._q(desc[1]), f53._q(desc[2]), f53._q("(*1) Détail de l'ordre ci-dessous") if sous else ""]
        bloc = [";".join(cell) + ";"]
        for v, nom, adresse, notes in (sous or ()) if details else ():
            bloc.append(";".join(["", "", "", "", "CHF", "", "", f53._mt(v), "", txn, f53._q(nom), f53._q(adresse), "", f53._q(notes)]) + ";")
        blocs.append(bloc)
    blocs.reverse()
    tete = ["%s;0230 00777771.M1;" % pre[0], "%s;%s;" % (pre[1], fx.IBAN_ESPACES), "%s;%s;" % (pre[2], debut.isoformat()), "%s;%s;" % (pre[3], fin.isoformat()),
            "%s;;" % pre[4], "%s;;" % pre[5], "%s;CHF;" % pre[6], "%s;%d;" % (pre[7], len(ops)), ""]
    lignes = tete + [entete] + [l for b in blocs for l in b]
    return b"\xef\xbb\xbf" + ("\r\n".join(lignes) + "\r\n").encode("utf-8")
