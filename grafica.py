"""
Copre la grafica della fonte (fascia col logo e prezzo) con la grafica del canale.
Funziona solo sullo schema riconosciuto (800x650 con fascia scura in alto),
altrimenti restituisce l'immagine originale invariata.
"""
import io
import os

from PIL import Image, ImageDraw, ImageFont

BASE = os.path.dirname(os.path.abspath(__file__))
FONT = os.path.join(BASE, "Anton-Regular.ttf")

SCURO = (23, 23, 28)
ARANCIO = (255, 106, 19)
ROSSO = (226, 45, 35)
GRIGIO = (120, 120, 128)


def _font(size):
    try:
        return ImageFont.truetype(FONT, size)
    except OSError:
        return ImageFont.load_default()


def schema_warehouse(img):
    if img.size != (800, 650):
        return False
    px = img.convert("RGB").load()
    scuro = lambda p: sum(p) < 200
    # fascia scura in alto a sinistra e in basso a sinistra, fondo chiaro a destra sotto il prezzo
    return scuro(px[5, 5]) and scuro(px[5, 640]) and (sum(px[790, 330]) > 600 or sum(px[700, 400]) > 600)


def copri(data, prezzo=None, vecchio=None, titolo_canale="OFFERTE AMAZON FOTOGRAFIA",
          etichetta="USATO GARANTITO AMAZON"):
    try:
        img = Image.open(io.BytesIO(data)).convert("RGB")
    except Exception:
        return data
    if not schema_warehouse(img):
        return data
    W, H = img.size
    d = ImageDraw.Draw(img)

    # 1) riquadro bianco dove c'era il loro prezzo
    d.rectangle([405, 140, 795, 300], fill=(255, 255, 255))

    # 2) fascia alta del canale (copre la loro, leggermente più ampia)
    d.polygon([(0, 0), (W, 0), (W, 178), (0, 94)], fill=SCURO)
    d.polygon([(0, 94), (W, 178), (W, 186), (0, 102)], fill=ARANCIO)
    f = _font(46)
    tw = d.textlength(titolo_canale, font=f)
    d.text((W - 24 - tw, 14), titolo_canale, font=f, fill=(255, 255, 255))

    # 3) prezzi: vecchio barrato sopra, nuovo grande
    y = 196
    if vecchio:
        fv = _font(40)
        tv = d.textlength(vecchio, font=fv)
        x = W - 28 - tv
        d.text((x, y), vecchio, font=fv, fill=GRIGIO)
        bb = d.textbbox((x, y), vecchio, font=fv)
        ym = (bb[1] + bb[3]) // 2
        d.line([(bb[0] - 4, ym), (bb[2] + 4, ym)], fill=ROSSO, width=5)
        y += 46
    if prezzo:
        fp = _font(86 if not vecchio else 78)
        tp = d.textlength(prezzo, font=fp)
        x = W - 26 - tp
        d.text((x + 3, y + 3), prezzo, font=fp, fill=(0, 0, 0, 60))
        d.text((x, y), prezzo, font=fp, fill=ARANCIO, stroke_width=2, stroke_fill=SCURO)

    # 4) fascia bassa del canale con etichetta
    d.polygon([(0, H - 98), (W, H - 12), (W, H), (0, H)], fill=SCURO)
    d.polygon([(0, H - 106), (W, H - 20), (W, H - 12), (0, H - 98)], fill=ARANCIO)
    fe = _font(34)
    d.text((22, H - 56), etichetta, font=fe, fill=(255, 255, 255))

    out = io.BytesIO()
    img.save(out, "JPEG", quality=90)
    return out.getvalue()
