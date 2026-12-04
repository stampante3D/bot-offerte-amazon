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


def cornice(data, prezzo=None, vecchio=None, etichetta="OFFERTA DEL GIORNO",
            titolo_canale="OFFERTE AMAZON FOTOGRAFIA"):
    """Mette qualsiasi foto dentro la grafica del canale (fascia alta, badge prezzo, fascia bassa)."""
    try:
        src = Image.open(io.BytesIO(data)).convert("RGB")
    except Exception:
        return data
    W, H = 800, 800
    img = Image.new("RGB", (W, H), (255, 255, 255))
    d = ImageDraw.Draw(img)

    # foto al centro, adattata senza deformarla
    top, bottom = 118, H - 112
    box_w, box_h = W - 40, bottom - top - 10
    s = min(box_w / src.width, box_h / src.height)
    ph = src.resize((max(1, int(src.width * s)), max(1, int(src.height * s))), Image.LANCZOS)
    img.paste(ph, ((W - ph.width) // 2, top + 5 + (box_h - ph.height) // 2))

    # fascia alta
    d.polygon([(0, 0), (W, 0), (W, 104), (0, 84)], fill=SCURO)
    d.polygon([(0, 84), (W, 104), (W, 112), (0, 92)], fill=ARANCIO)
    f = _font(46)
    tw = d.textlength(titolo_canale, font=f)
    d.text(((W - tw) / 2, 14), titolo_canale, font=f, fill=(255, 255, 255))

    # fascia bassa con etichetta
    d.polygon([(0, H - 84), (W, H - 104), (W, H), (0, H)], fill=SCURO)
    d.polygon([(0, H - 92), (W, H - 112), (W, H - 104), (0, H - 84)], fill=ARANCIO)
    fe = _font(40)
    te = d.textlength(etichetta, font=fe)
    d.text(((W - te) / 2, H - 70), etichetta, font=fe, fill=(255, 255, 255))

    # badge prezzo (in basso a destra, sopra la foto)
    if prezzo:
        fp, fv = _font(64), _font(32)
        tp = d.textlength(prezzo, font=fp)
        tv = d.textlength(vecchio, font=fv) if vecchio else 0
        bw = int(max(tp, tv) + 44)
        bh = 96 + (40 if vecchio else 0)
        x1, y2 = W - 24, H - 126
        x0, y0 = x1 - bw, y2 - bh
        d.rounded_rectangle([x0 + 5, y0 + 6, x1 + 5, y2 + 6], radius=18, fill=(0, 0, 0))
        d.rounded_rectangle([x0, y0, x1, y2], radius=18, fill=ARANCIO, outline=SCURO, width=4)
        y = y0 + 12
        if vecchio:
            xv = x1 - 22 - tv
            d.text((xv, y), vecchio, font=fv, fill=(255, 235, 220))
            bb = d.textbbox((xv, y), vecchio, font=fv)
            ym = (bb[1] + bb[3]) // 2
            d.line([(bb[0] - 3, ym), (bb[2] + 3, ym)], fill=SCURO, width=4)
            y += 40
        d.text((x1 - 22 - tp, y), prezzo, font=fp, fill=(255, 255, 255), stroke_width=2, stroke_fill=SCURO)

    out = io.BytesIO()
    img.save(out, "JPEG", quality=90)
    return out.getvalue()


def applica(data, prezzo=None, vecchio=None, etichetta="OFFERTA DEL GIORNO"):
    """Warehouse Club: copre la loro fascia. Tutto il resto: cornice del canale."""
    try:
        img = Image.open(io.BytesIO(data))
        if schema_warehouse(img.convert("RGB")):
            return copri(data, prezzo, vecchio, etichetta="USATO GARANTITO AMAZON")
    except Exception:
        return data
    return cornice(data, prezzo, vecchio, etichetta)
