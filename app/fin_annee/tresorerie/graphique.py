"""Courbe de trésorerie en SVG (lot F6), construite côté serveur : aucun script, aucune bibliothèque externe, aucun réseau. Pas de texte dans le dessin (il resterait illisible sur un petit écran) :
la légende, les chiffres et le tableau sont en HTML autour. Trait plein = réel (relevés), tirets = prévu (normal, prudent), pointillés = marge de sécurité, trait fin = zéro."""
from datetime import date

from markupsafe import Markup, escape

L, H, MG = 640, 260, 8


def _jour(iso): return date.fromisoformat(iso).toordinal()


def _pas(points):
    """Courbe en escalier : un solde reste vrai jusqu'au mouvement suivant."""
    out = []
    for i, (d, v) in enumerate(points):
        if i: out.append((d, points[i - 1][1]))
        out.append((d, v))
    return out


def svg(reel, normal, prudent, marge, fin, titre):
    """reel : [(date, solde)] ; normal, prudent : [(date, solde)] (le premier point est le dernier relevé) ; marge : centimes ; fin : date ISO. -> texte SVG sûr (aucune donnée libre dedans)."""
    pts = reel + normal + prudent
    d0 = min(_jour(d) for d, _ in pts); d1 = max(_jour(fin), max(_jour(d) for d, _ in pts))
    vals = [v for _, v in pts] + [0, marge]
    lo, hi = min(vals), max(vals)
    if hi == lo: hi = lo + 100
    x = lambda d: MG + (L - 2 * MG) * (_jour(d) - d0) / max(1, d1 - d0)
    y = lambda v: H - MG - (H - 2 * MG) * (v - lo) / (hi - lo)
    def chemin(points, **kw):
        if len(points) < 1: return ""
        pts_ = _pas(points) if kw.pop("pas", True) else points
        d = " ".join("%s%.1f,%.1f" % ("M" if i == 0 else "L", x(a), y(b)) for i, (a, b) in enumerate(pts_))
        attrs = " ".join('%s="%s"' % (k.replace("_", "-"), v) for k, v in kw.items())
        return '<path d="%s" fill="none" %s/>' % (d, attrs)
    parts = ['<svg viewBox="0 0 %d %d" role="img" aria-label="%s" preserveAspectRatio="none" style="width:100%%;height:auto;display:block" id="courbeTreso">' % (L, H, escape(titre))]
    parts.append('<line x1="%d" x2="%d" y1="%.1f" y2="%.1f" stroke="#888" stroke-width="1"/>' % (MG, L - MG, y(0), y(0)))
    if marge: parts.append('<line x1="%d" x2="%d" y1="%.1f" y2="%.1f" stroke="#2f8f4e" stroke-width="2" stroke-dasharray="2 5" id="ligneMarge"/>' % (MG, L - MG, y(marge), y(marge)))
    parts.append(chemin(prudent, stroke="#b45309", stroke_width=2.5, stroke_dasharray="8 5", id="lignePrudente"))
    parts.append(chemin(normal, stroke="#0a64c8", stroke_width=2.5, stroke_dasharray="8 5", id="ligneNormale"))
    parts.append(chemin(reel, stroke="#0a64c8", stroke_width=3.5, pas=False, id="ligneReelle"))
    parts.append("</svg>")
    return Markup("".join(parts))
