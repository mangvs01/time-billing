"""BILL-RC53 — relevés UBS ENTIÈREMENT INVENTÉS (CSV de toutes les variantes connues et PDF avec texte), fabriqués EN MÉMOIRE (aucun fichier écrit).
Société, noms, libellés, montants, numéros et références inventés ; IBAN = l'IBAN fictif des tests (tests/fixtures_fin_annee.py, clé valide, jamais réel).

STRUCTURE reproduite pour le nouvel e-banking français : celle de 10 vrais exports CSV UBS du propriétaire relevée par le superviseur le 29/11/2026 (valeurs
masquées, jamais vues ici) — UTF-8 AVEC BOM, « ; » en fin de chaque ligne, préambule de 9 lignes (« Numéro de compte:; », « IBAN:; », « Du:; », « Au:; »,
« Solde initial:;; » et « Solde final:;; » parfois VIDES, « Évaluation en:; », « Nombre de transactions dans cette période:; », ligne vide), en-tête EXACT
« Date de transaction;Heure de transaction;Date de comptabilisation;Date de valeur;Devise;Débit;Crédit;Sous-montant;Solde;No de transaction;Description1;
Description2;Description3;Notes de bas de page; », heure vide, débit NÉGATIF, sous-montant vide, solde parfois vide, descriptions entre guillemets AVEC des
« ; ». Équivalents allemand / anglais / italien, ancien e-banking, « Mouvements » et relevé PDF : RECONSTRUITS d'après la documentation publique et le jeu
inventé d'Akin Bilan Société (`/root/akin-m-bilan/infra/vault-mac/bilan-societe/tests/fabrique_ubs.py`, commit 2a27673) — non vérifiés sur un vrai fichier."""
import datetime as dt
import io
import zlib

from tests import fixtures_fin_annee as fx

IBAN = fx.IBAN
IBAN_ESPACES = fx.IBAN_ESPACES
NUMERO = "0230 00777771.M1"
OUVERTURE = 234567890                                # 2'345'678.90 au 01.11.2026 (inventé)
DEBUT, FIN = dt.date(2026, 11, 1), dt.date(2026, 11, 30)


def operations():
    """[(date, (description1, description2, description3), centimes, [sous-montants] ou None)] de novembre 2026, du plus ancien au plus récent."""
    d = lambda j: dt.date(2026, 11, j)                                   # noqa: E731
    return [
        (d(2), ("Crédit; Client Exemple A SA", "Facture 2026-11; honoraires", "Communication: FICT-A-11"), 1250000, None),
        (d(3), ("Paiement QR-facture; Gérance Fictive SA", "Loyer bureaux 11.2026; Rue Inventée 1", "Référence: FICT 0000 11"), -280000, None),
        (d(12), ("Achat carte de débit; Papeterie Fictive", "Fournitures; carte 0000", ""), -4590, None),
        (d(12), ("Achat carte de débit; Papeterie Fictive", "Fournitures; carte 0000", ""), -4590, None),
        (d(15), ("Ordre groupé e-banking; 2 paiements", "Fournisseurs fictifs", ""), -127050, [-85000, -42050]),
        (d(24), ("Virement; vers compte salaire fictif", "Salaires 11.2026", ""), -1500000, None),
        (d(28), ("Frais de tenue de compte", "", ""), -500, None),
    ]


def verite():
    ops = operations()
    clo = OUVERTURE + sum(o[2] for o in ops)
    return {"ops": sorted((o[0].isoformat(), o[2]) for o in ops), "ouverture": OUVERTURE, "cloture": clo, "nombre": len(ops)}


def _mt(c, milliers="", signe=True):
    e, f = divmod(abs(c), 100)
    ent = "{:,}".format(e).replace(",", milliers) if milliers else str(e)
    return ("-" if c < 0 and signe else "") + "%s.%02d" % (ent, f)


def _date(d, forme):
    return {"iso": d.isoformat(), "ch": d.strftime("%d.%m.%Y"), "ch2": d.strftime("%d.%m.%y")}[forme]


def _q(s):
    return '"%s"' % s.replace('"', '""') if s else ""


NOUVEAU = {
    "fr": (("Numéro de compte:", "IBAN:", "Du:", "Au:", "Solde initial:", "Solde final:", "Évaluation en:", "Nombre de transactions dans cette période:"),
           "Date de transaction;Heure de transaction;Date de comptabilisation;Date de valeur;Devise;Débit;Crédit;Sous-montant;Solde;No de transaction;"
           "Description1;Description2;Description3;Notes de bas de page;"),
    "de": (("Kontonummer:", "IBAN:", "Von:", "Bis:", "Anfangssaldo:", "Schlusssaldo:", "Bewertet in:", "Anzahl Transaktionen in diesem Zeitraum:"),
           "Abschlussdatum;Abschlusszeit;Buchungsdatum;Valutadatum;Währung;Belastung;Gutschrift;Einzelbetrag;Saldo;Transaktions-Nr.;Beschreibung1;Beschreibung2;"
           "Beschreibung3;Fussnoten;"),
    "en": (("Account number:", "IBAN:", "From:", "Until:", "Opening balance:", "Closing balance:", "Valued in:", "Numbers of transactions in this period:"),
           "Trade date;Trade time;Booking date;Value date;Currency;Debit;Credit;Individual amount;Balance;Transaction no.;Description1;Description2;Description3;"
           "Footnotes;"),
    "it": (("Numero di conto:", "IBAN:", "Dal:", "Al:", "Saldo iniziale:", "Saldo finale:", "Valutato in:", "Numero di transazioni in questo periodo:"),
           "Data dell'operazione;Ora dell'operazione;Data di registrazione;Data di valuta;Moneta;Addebito;Accredito;Importo singolo;Saldo;N. di transazione;"
           "Descrizione1;Descrizione2;Descrizione3;Note a piè di pagina;"),
}


def _encoder(texte, encodage):
    if encodage == "utf-8-sig":
        return b"\xef\xbb\xbf" + texte.encode("utf-8")
    if encodage in ("utf-16-le", "utf-16-be"):
        return ("﻿" + texte).encode(encodage)
    if encodage == "utf-16-le-sans-bom":
        return texte.encode("utf-16-le")
    return texte.encode(encodage)


def csv_nouveau(*, langue="fr", soldes_preambule=False, soldes_lignes=False, ordre="desc", forme_date="iso", milliers="", debit_negatif=True, details=False,
                pied=None, encodage="utf-8-sig", fin_ligne="\r\n", iban=IBAN_ESPACES, sep=";", alterer=None):
    """Export « nouvel e-banking » UBS inventé. Par défaut : EXACTEMENT la structure des vrais fichiers du propriétaire (soldes du préambule VIDES, solde
    de ligne vide, débit négatif, ordre du plus récent au plus ancien)."""
    ops = operations()
    pre, entete = NOUVEAU[langue]
    fd = lambda d: _date(d, forme_date)                                  # noqa: E731
    blocs, s = [], OUVERTURE
    for k, (d, desc, c, sous) in enumerate(ops):
        s += c
        deb = _mt(c if debit_negatif else -c, milliers, signe=debit_negatif) if c < 0 else ""
        cre = _mt(c, milliers) if c > 0 else ""
        cell = [fd(d), "", fd(d), fd(d), "CHF", deb, cre, "", _mt(s, milliers) if soldes_lignes else "", "%07dFI%07d" % (2026, k), _q(desc[0]), _q(desc[1]),
                _q(desc[2]), ""]
        if alterer:
            alterer(k, cell)
        bloc = [sep.join(cell) + sep]
        if sous and details:
            for j, x in enumerate(sous):
                dd = "" if langue == "fr" else fd(d)
                bloc.append(sep.join([dd, "", dd, dd, "CHF", "", "", _mt(x, milliers), "", "", _q("Bénéficiaire fictif %d" % j), "", "", ""]) + sep)
        blocs.append(bloc)
    if ordre == "desc":
        blocs.reverse()
    clo = s
    sp = (lambda v: _mt(v, milliers)) if soldes_preambule else (lambda v: "")
    tete = ["%s%s%s%s" % (pre[0], sep, NUMERO, sep), "%s%s%s%s" % (pre[1], sep, iban, sep) if iban else "%s%s%s" % (pre[1], sep, sep),
            "%s%s%s%s" % (pre[2], sep, fd(DEBUT), sep), "%s%s%s%s" % (pre[3], sep, fd(FIN), sep), "%s%s%s%s" % (pre[4], sep, sp(OUVERTURE), sep),
            "%s%s%s%s" % (pre[5], sep, sp(clo), sep), "%s%sCHF%s" % (pre[6], sep, sep), "%s%s%d%s" % (pre[7], sep, len(ops), sep), ""]
    lignes = tete + [entete.replace(";", sep)] + [l for b in blocs for l in b]
    if pied == "total":
        sorties, entrees = sum(-o[2] for o in ops if o[2] < 0), sum(o[2] for o in ops if o[2] > 0)
        lignes.append(sep.join(["", "", "", "", "", _mt(-sorties if debit_negatif else sorties, milliers, signe=debit_negatif), _mt(entrees, milliers), "", "", "",
                                "Total", "", "", ""]) + sep)
    elif pied == "total_faux":
        lignes.append(sep.join(["", "", "", "", "", _mt(-1, milliers), _mt(1, milliers), "", "", "", "Total", "", "", ""]) + sep)
    elif pied == "note":
        lignes += ["", "Données sans garantie (mention fictive)" + sep]
    return _encoder(fin_ligne.join(lignes) + fin_ligne, encodage)


ANCIEN = {
    "de": "Bewertungsdatum;Bankbeziehung;Portfolio;Produkt;IBAN;Whr.;Datum von;Datum bis;Beschreibung;Abschluss;Buchungsdatum;Valuta;Beschreibung 1;"
          "Beschreibung 2;Beschreibung 3;Transaktions-Nr.;Devisenkurs zum Abschluss;Einzelbetrag;Belastung;Gutschrift;Saldo",
    "fr": "Date d'évaluation;Relation bancaire;Portefeuille;Produit;IBAN;Monn.;Date du;Date au;Description;Date de transaction;Date de comptabilisation;"
          "Date de valeur;Description 1;Description 2;Description 3;N° de transaction;Cours des devises du montant initial en montant du décompte;Sous-montant;"
          "Débit;Crédit;Solde",
    "en": "Valuation date;Banking relationship;Portfolio;Product;IBAN;Ccy.;Date from;Date to;Description;Trade date;Booking date;Value date;Description 1;"
          "Description 2;Description 3;Transaction no.;Exchange rate in the original amount in settlement currency;Individual amount;Debit;Credit;Balance",
    "it": "Data di valutazione;Relazione bancaria;Portafoglio;Prodotto;IBAN;Mon.;Data dal;Data al;Descrizione;Data dell'operazione;Data di registrazione;"
          "Data di valuta;Descrizione 1;Descrizione 2;Descrizione 3;N. di transazione;Corso delle divise;Importo singolo;Addebito;Accredito;Saldo",
}


def csv_ancien(langue="de", encodage="cp1252"):
    """Ancien e-banking UBS inventé : pas de préambule, chaque ligne répète le compte, l'IBAN et la période ; débits en POSITIF ; JJ.MM.AAAA ; milliers « ' » ;
    lignes de détail d'ordre groupé (sous-montant seul)."""
    fd = lambda d: d.strftime("%d.%m.%Y")                                 # noqa: E731
    commun = [fd(FIN), "0230 FICT77", "0230-FICT77.01", "Compte courant fictif", IBAN_ESPACES, "CHF", fd(DEBUT), fd(FIN), "Compte courant fictif"]
    lignes, s = [ANCIEN[langue]], OUVERTURE
    for k, (d, desc, c, sous) in enumerate(operations()):
        s += c
        lignes.append(";".join(commun + [fd(d), fd(d), fd(d), _q(desc[0]), _q(desc[1]), _q(desc[2]), "FICT%04d" % k, "", "", _mt(-c, "'") if c < 0 else "",
                                         _mt(c, "'") if c > 0 else "", _mt(s, "'")]))
        for x in sous or ():
            lignes.append(";".join(commun + ["", "", "", "Bénéficiaire fictif", "", "", "", "", _mt(x, "'"), "", "", ""]))
    return ("\r\n".join(lignes) + "\r\n").encode(encodage)


MOUVEMENTS = {"fr": "Date;Texte;Débit;Crédit;Valeur;Solde", "de": "Datum;Text;Belastung;Gutschrift;Valuta;Saldo", "en": "Date;Text;Debit;Credit;Value;Balance",
              "it": "Data;Testo;Addebito;Accredito;Valuta;Saldo"}


def csv_mouvements(langue="fr", milliers="'", forme_date="ch2", encodage="cp1252"):
    """Export « Mouvements » simplifié inventé : pas d'IBAN, JJ.MM.AA, milliers « ' », débits positifs, du plus récent au plus ancien."""
    lignes, s = [], OUVERTURE
    for d, desc, c, _ in operations():
        s += c
        lignes.append(";".join([_date(d, forme_date), _q(" ".join(x for x in desc if x)), _mt(-c, milliers) if c < 0 else "", _mt(c, milliers) if c > 0 else "",
                                _date(d, forme_date), _mt(s, milliers)]))
    return ("\r\n".join([MOUVEMENTS[langue]] + lignes[::-1]) + "\r\n").encode(encodage)


def csv_inconnu():
    """CSV de titres que l'outil ne reconnaît PAS (« Buchungstag;Verwendungszweck;Umsatz;Kontostand ») : pour « Associer les colonnes ». IBAN en préambule."""
    lignes, s = ["Konto;%s" % IBAN_ESPACES, "", "Buchungstag;Verwendungszweck;Umsatz;Kontostand"], OUVERTURE
    for d, desc, c, _ in operations():
        s += c
        lignes.append(";".join([d.strftime("%d.%m.%Y"), _q(" ".join(x for x in desc if x)), _mt(c), _mt(s)]))
    return ("\n".join(lignes) + "\n").encode("utf-8")


def csv_sans_entete():
    """Données sans aucune ligne de titres : l'outil ne montre que 3 lignes ANONYMISÉES."""
    return "12.11.2026,Paiement Fictif Unique SA,-123.45\n13.11.2026,Crédit Fictif Unique SA,987.65\n14.11.2026,Frais fictifs,-5.00\n".encode("utf-8")


# ------------------------------------------------------------------------------------------------ relevé PDF UBS inventé (avec texte)
PDF = {
    "fr": {"titre": "Relevé de compte", "periode": "Période du %s au %s", "cols": ("Date", "Texte", "Débit", "Crédit", "Valeur", "Solde"),
           "ouv": "Solde reporté", "report": "Report", "total": "Total des mouvements", "clo": "Solde final", "page": "Page %d/%d"},
    "de": {"titre": "Kontoauszug", "periode": "Zeitraum %s bis %s", "cols": ("Datum", "Text", "Belastung", "Gutschrift", "Valuta", "Saldo"),
           "ouv": "Saldovortrag", "report": "Übertrag", "total": "Umsatztotal", "clo": "Schlusssaldo", "page": "Seite %d/%d"},
    "en": {"titre": "Account statement", "periode": "Period %s to %s", "cols": ("Date", "Text", "Debit", "Credit", "Value", "Balance"),
           "ouv": "Balance brought forward", "report": "Carried forward", "total": "Turnover total", "clo": "Closing balance", "page": "Page %d/%d"},
}
COL = {"date": 0, "texte": 12, "debit": 62, "credit": 76, "valeur": 79, "solde": 104}
CORPS, MARGE, INTERLIGNE = 6, 30, 10


def _couper(texte, largeur):
    lignes, cour = [], ""
    for mot in texte.split():
        if cour and len(cour) + 1 + len(mot) > largeur:
            lignes.append(cour)
            cour = mot
        else:
            cour = (cour + " " + mot).strip()
    if cour:
        lignes.append(cour)
    return lignes or [""]


def pages_releve(langue="fr", report_faux=False, par_page=18, iban=IBAN_ESPACES, sens_faux=False, sans_soldes=False):
    """Pages du relevé : listes de lignes ; ligne = [(colonne, texte, 'g'|'d')]. En-tête de banque et de colonnes RÉPÉTÉS sur chaque page, solde reporté en
    première ligne du tableau, libellés sur 3 lignes, colonne Valeur entre Crédit et Solde, report de solde en bas de page et en haut de la suivante, total
    des mouvements, solde final, pied de page centré."""
    t = PDF[langue]
    ops = operations()
    ch = lambda c: _mt(c, "'")                                            # noqa: E731
    fd = lambda d: d.strftime("%d.%m.%Y")                                 # noqa: E731
    blocs, s = [] if sans_soldes else [[[(COL["texte"], t["ouv"], "g"), (COL["solde"], ch(OUVERTURE), "d")]]], OUVERTURE
    soldes_apres = []
    for k, (d, desc, c, _) in enumerate(ops):
        s += c
        soldes_apres.append(s)
        lib = [m for x in desc if x for m in _couper(x, 34)]
        debit, credit = (ch(-c) if c < 0 else ""), (ch(c) if c > 0 else "")
        if sens_faux and k == 1:
            debit, credit = credit, debit                                  # un débit imprimé dans la colonne Crédit : le solde le contredit
        bloc = [[(COL["date"], fd(d), "g"), (COL["texte"], lib[0], "g"), (COL["debit"], debit, "d"), (COL["credit"], credit, "d"), (COL["valeur"], fd(d), "g"),
                 (COL["solde"], "" if sans_soldes else ch(s), "d")]]
        blocs.append(bloc + [[(COL["texte"], x, "g")] for x in lib[1:]] + [[]])
    morceaux, fins = [[]], [OUVERTURE]
    k = 0
    for b in blocs:
        if len(morceaux[-1]) + len(b) > par_page:
            morceaux.append([])
        morceaux[-1] += b
    pages, solde_courant, rang = [], OUVERTURE, 0
    for n, m in enumerate(morceaux, 1):
        tete = [[(0, "UBS Switzerland AG (fictif)", "g"), (104, t["titre"], "d")], [(0, "Société Exemple SA (fictive)", "g")], [(0, "IBAN %s" % iban, "g")] if iban else [],
                [(0, t["periode"] % (fd(DEBUT), fd(FIN)), "g"), (104, "CHF", "d")], [],
                [(COL["date"], t["cols"][0], "g"), (COL["texte"], t["cols"][1], "g"), (COL["debit"], t["cols"][2], "d"), (COL["credit"], t["cols"][3], "d"),
                 (COL["valeur"], t["cols"][4], "g"), (COL["solde"], t["cols"][5], "d")]]
        if n > 1 and not sans_soldes:
            tete.append([(COL["texte"], t["report"], "g"), (COL["solde"], ch(solde_courant + (100 if report_faux else 0)), "d")])
        for ligne in m:
            if ligne and ligne[0][0] == COL["date"] and ligne[0][1][:2].isdigit():
                solde_courant = soldes_apres[rang]
                rang += 1
        pied = []
        if n < len(morceaux):
            if not sans_soldes:
                pied.append([(COL["texte"], t["report"], "g"), (COL["solde"], ch(solde_courant), "d")])
        else:
            sorties, entrees = sum(-o[2] for o in ops if o[2] < 0), sum(o[2] for o in ops if o[2] > 0)
            pied.append([(COL["texte"], t["total"], "g"), (COL["debit"], ch(sorties), "d"), (COL["credit"], ch(entrees), "d")])
            if not sans_soldes:
                pied.append([(COL["texte"], t["clo"], "g"), (COL["solde"], ch(solde_courant), "d")])
        pied += [[], [(30, "%s  -  UBS Switzerland AG (fictif), case postale, 8098 Zurich" % (t["page"] % (n, len(morceaux))), "g")]]
        pages.append(tete + m + pied)
    return pages


def _esc(s):
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def pdf_courier(pages, compresser=True):
    """PDF minimal (bibliothèque standard), police Courier à chasse fixe : lisible par poppler ET par le lecteur intégré."""
    pas = 0.6 * CORPS
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", None, b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>"]
    kids = []
    for k, lignes in enumerate(pages):
        flux = []
        for r, cellules in enumerate(lignes):
            y = 800 - INTERLIGNE * r
            for col, txt, al in cellules:
                if not txt:
                    continue
                x = MARGE + (col - len(txt) if al == "d" else col) * pas
                flux.append("BT /F1 %d Tf 1 0 0 1 %.2f %d Tm (%s) Tj ET" % (CORPS, x, y, _esc(txt)))
        data = "\n".join(flux).encode("cp1252")
        kids.append(4 + 2 * k)
        objs.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % (5 + 2 * k))
        if compresser:
            z = zlib.compress(data)
            objs.append(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(z) + z + b"\nendstream")
        else:
            objs.append(b"<< /Length %d >>\nstream\n" % len(data) + data + b"\nendstream")
    objs[1] = ("<< /Type /Pages /Kids [%s] /Count %d >>" % (" ".join("%d 0 R" % x for x in kids), len(kids))).encode()
    return _ecrire(objs)


def pdf_scan(nb_pages=1):
    """« Scan » : aucune couche de texte, une image par page."""
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", None,
            b"<< /Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceGray /BitsPerComponent 8 /Length 1 >>\nstream\n\x80\nendstream"]
    kids = []
    for k in range(nb_pages):
        data = b"q 515 0 0 760 40 40 cm /Im0 Do Q"
        kids.append(4 + 2 * k)
        objs.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /XObject << /Im0 3 0 R >> >> /Contents %d 0 R >>" % (5 + 2 * k))
        objs.append(b"<< /Length %d >>\nstream\n" % len(data) + data + b"\nendstream")
    objs[1] = ("<< /Type /Pages /Kids [%s] /Count %d >>" % (" ".join("%d 0 R" % x for x in kids), len(kids))).encode()
    return _ecrire(objs)


def _ecrire(objs):
    out = bytearray(b"%PDF-1.4\n%FICTIF\n")
    pos = []
    for i, o in enumerate(objs, 1):
        pos.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for p in pos:
        out += b"%010d 00000 n \n" % p
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


def pdf_ubs(langue="fr", **kw):
    """Relevé PDF UBS inventé (Courier), sur 2 pages au moins."""
    return pdf_courier(pages_releve(langue, **kw))


def pdf_ubs_helvetica(langue="fr"):
    """Même relevé avec une police PROPORTIONNELLE (Helvetica, par reportlab) : la lecture par position doit venir de poppler."""
    from reportlab.pdfgen import canvas
    tampon = io.BytesIO()
    c = canvas.Canvas(tampon, pagesize=(595, 842), invariant=1)
    pas = 0.6 * CORPS
    for lignes in pages_releve(langue):
        c.setFont("Helvetica", CORPS)
        for r, cellules in enumerate(lignes):
            y = 800 - INTERLIGNE * r
            for col, txt, al in cellules:
                if not txt:
                    continue
                if al == "d":
                    c.drawRightString(MARGE + col * pas, y, txt)
                else:
                    c.drawString(MARGE + col * pas, y, txt)
        c.showPage()
    c.save()
    return tampon.getvalue()


def pdf_inconnu():
    """PDF avec texte dont le tableau n'a pas de colonnes reconnaissables."""
    return pdf_courier([[[(0, "Banque Fictive Inconnue", "g")], [(0, "Liste 2026 sans colonnes", "g")], [(0, "12.11.2026 Paiement fictif 123.45", "g")]]])
