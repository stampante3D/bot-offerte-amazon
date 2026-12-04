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


# colore per tipo di offerta (fascia bassa + badge prezzo)
STILI = {
    "OFFERTA LAMPO": (226, 35, 45),
    "MINIMO STORICO": (22, 163, 74),
    "USATO GARANTITO AMAZON": (14, 132, 214),
    "OFFERTA DEL GIORNO": ARANCIO,
}


def _colore(etichetta):
    return STILI.get(etichetta, ARANCIO)


def _icona(d, tipo, cx, cy, r, col=(255, 255, 255)):
    """Icone vettoriali semplici: fulmine, grafico in discesa, ricicla, fiamma."""
    if tipo == "OFFERTA LAMPO":
        d.polygon([(cx + r*0.15, cy - r), (cx - r*0.6, cy + r*0.1), (cx - r*0.05, cy + r*0.1),
                   (cx - r*0.2, cy + r), (cx + r*0.6, cy - r*0.15), (cx + r*0.05, cy - r*0.15)], fill=col)
    elif tipo == "MINIMO STORICO":
        pts = [(cx - r, cy - r*0.7), (cx - r*0.3, cy - r*0.05), (cx + r*0.05, cy - r*0.4), (cx + r*0.7, cy + r*0.45)]
        d.line(pts, fill=col, width=max(4, int(r*0.28)), joint="curve")
        d.polygon([(cx + r, cy + r*0.8), (cx + r*0.25, cy + r*0.75), (cx + r*0.9, cy + r*0.05)], fill=col)
    elif tipo == "USATO GARANTITO AMAZON":
        w = max(4, int(r*0.26))
        d.arc([cx - r*0.85, cy - r*0.85, cx + r*0.85, cy + r*0.85], 200, 340, fill=col, width=w)
        d.arc([cx - r*0.85, cy - r*0.85, cx + r*0.85, cy + r*0.85], 20, 160, fill=col, width=w)
        d.polygon([(cx + r*0.95, cy - r*0.55), (cx + r*0.95, cy + r*0.05), (cx + r*0.4, cy - r*0.2)], fill=col)
        d.polygon([(cx - r*0.95, cy + r*0.55), (cx - r*0.95, cy - r*0.05), (cx - r*0.4, cy + r*0.2)], fill=col)
    else:  # fiamma
        d.polygon([(cx, cy - r), (cx + r*0.55, cy - r*0.1), (cx + r*0.65, cy + r*0.45), (cx + r*0.35, cy + r*0.9),
                   (cx - r*0.35, cy + r*0.9), (cx - r*0.65, cy + r*0.45), (cx - r*0.5, cy - r*0.05),
                   (cx - r*0.2, cy + r*0.15)], fill=col)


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
        d.text((x, y), prezzo, font=fp, fill=_colore(etichetta), stroke_width=2, stroke_fill=SCURO)

    # 4) fascia bassa del canale con etichetta
    col = _colore(etichetta)
    d.polygon([(0, H - 98), (W, H - 12), (W, H), (0, H)], fill=col)
    d.polygon([(0, H - 106), (W, H - 20), (W, H - 12), (0, H - 98)], fill=SCURO)
    fe = _font(34)
    _icona(d, etichetta, 36, H - 36, 17)
    d.text((64, H - 56), etichetta, font=fe, fill=(255, 255, 255))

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
    s = min(box_w / src.width, box_h / src.height, 2.2)  # foto piccole: ingrandisco al massimo 2,2x
    ph = src.resize((max(1, int(src.width * s)), max(1, int(src.height * s))), Image.LANCZOS)
    if s > 1.3:
        from PIL import ImageFilter
        ph = ph.filter(ImageFilter.UnsharpMask(radius=2, percent=80, threshold=2))
    img.paste(ph, ((W - ph.width) // 2, top + 5 + (box_h - ph.height) // 2))

    # fascia alta
    d.polygon([(0, 0), (W, 0), (W, 104), (0, 84)], fill=SCURO)
    d.polygon([(0, 84), (W, 104), (W, 112), (0, 92)], fill=ARANCIO)
    f = _font(46)
    tw = d.textlength(titolo_canale, font=f)
    d.text(((W - tw) / 2, 14), titolo_canale, font=f, fill=(255, 255, 255))

    # fascia bassa colorata per tipo, con icona
    col = _colore(etichetta)
    d.polygon([(0, H - 84), (W, H - 104), (W, H), (0, H)], fill=col)
    d.polygon([(0, H - 92), (W, H - 112), (W, H - 104), (0, H - 84)], fill=SCURO)
    fe = _font(42)
    te = d.textlength(etichetta, font=fe)
    x = (W - te + 56) / 2
    _icona(d, etichetta, x - 34, H - 44, 20)
    d.text((x, H - 72), etichetta, font=fe, fill=(255, 255, 255))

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
        d.rounded_rectangle([x0, y0, x1, y2], radius=18, fill=_colore(etichetta), outline=SCURO, width=4)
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


def _a_capo(d, testo, font, larghezza, max_righe):
    parole, righe, cur = testo.split(), [], ""
    for p in parole:
        prova = (cur + " " + p).strip()
        if d.textlength(prova, font=font) <= larghezza:
            cur = prova
        else:
            if cur:
                righe.append(cur)
            cur = p
        if len(righe) == max_righe:
            break
    if cur and len(righe) < max_righe:
        righe.append(cur)
    if len(righe) == max_righe and " ".join(righe) != " ".join(parole):
        righe[-1] = righe[-1].rstrip(",;:-") + "…"
    return righe


def scheda(titolo, prezzo=None, vecchio=None, etichetta="OFFERTA DEL GIORNO",
           titolo_canale="OFFERTE AMAZON FOTOGRAFIA"):
    """Card grafica del canale senza foto: nome prodotto e prezzo in grande."""
    W, H = 800, 800
    col = _colore(etichetta)
    img = Image.new("RGB", (W, H), (255, 255, 255))
    d = ImageDraw.Draw(img)
    # fondo: leggera sfumatura del colore dell'offerta
    for y in range(112, H - 84):
        t = (y - 112) / (H - 196)
        c = tuple(int(255 - (255 - v) * 0.10 * t) for v in col)
        d.line([(0, y), (W, y)], fill=c)

    # fascia alta
    d.polygon([(0, 0), (W, 0), (W, 104), (0, 84)], fill=SCURO)
    d.polygon([(0, 84), (W, 104), (W, 112), (0, 92)], fill=ARANCIO)
    f = _font(46)
    tw = d.textlength(titolo_canale, font=f)
    d.text(((W - tw) / 2, 14), titolo_canale, font=f, fill=(255, 255, 255))

    # icona grande del tipo di offerta
    d.ellipse([W / 2 - 46, 150, W / 2 + 46, 242], fill=col)
    _icona(d, etichetta, W / 2, 196, 28)

    # nome prodotto (fino a 3 righe)
    titolo = (titolo or "").upper()
    for size in (66, 58, 50, 44):
        ft = _font(size)
        righe = _a_capo(d, titolo, ft, W - 90, 3)
        if len(righe) <= 3 and not righe[-1].endswith("…") or size == 44:
            break
    y = 268
    for r in righe:
        rw = d.textlength(r, font=ft)
        d.text(((W - rw) / 2, y), r, font=ft, fill=SCURO)
        y += int(size * 1.18)

    # prezzo
    if prezzo:
        y = max(y + 18, 470)
        fp, fv = _font(104), _font(44)
        if vecchio:
            tv = d.textlength(vecchio, font=fv)
            xv = (W - tv) / 2
            d.text((xv, y), vecchio, font=fv, fill=GRIGIO)
            bb = d.textbbox((xv, y), vecchio, font=fv)
            ym = (bb[1] + bb[3]) // 2
            d.line([(bb[0] - 4, ym), (bb[2] + 4, ym)], fill=ROSSO, width=5)
            y += 52
        tp = d.textlength(prezzo, font=fp)
        bw, bh = tp + 60, 140
        x0, y0 = (W - bw) / 2, y
        d.rounded_rectangle([x0 + 6, y0 + 7, x0 + bw + 6, y0 + bh + 7], radius=22, fill=(0, 0, 0))
        d.rounded_rectangle([x0, y0, x0 + bw, y0 + bh], radius=22, fill=col, outline=SCURO, width=4)
        d.text(((W - tp) / 2, y0 + 6), prezzo, font=fp, fill=(255, 255, 255), stroke_width=2, stroke_fill=SCURO)

    # fascia bassa
    d.polygon([(0, H - 84), (W, H - 104), (W, H), (0, H)], fill=col)
    d.polygon([(0, H - 92), (W, H - 112), (W, H - 104), (0, H - 84)], fill=SCURO)
    fe = _font(42)
    te = d.textlength(etichetta, font=fe)
    x = (W - te + 56) / 2
    _icona(d, etichetta, x - 34, H - 44, 20)
    d.text((x, H - 72), etichetta, font=fe, fill=(255, 255, 255))

    out = io.BytesIO()
    img.save(out, "JPEG", quality=90)
    return out.getvalue()
