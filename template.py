"""
Template grafico unico per i post.
Estrae titolo, prezzi, condizioni, coupon e venditore dal testo della fonte
e li ricompone nello stile del canale. Se non riconosce il post restituisce None
(il bot allora pubblica il testo originale ripulito).
"""

import html
import re

PRICE = r"(\d{1,3}(?:[.\s]\d{3})*(?:,\d{1,2})?|\d+(?:,\d{1,2})?)"
PRICE_RE = re.compile(r"(?:€\s?" + PRICE + r"|" + PRICE + r"\s?€)")
OLD_HINT = re.compile(r"invece di|anzich[eé]|nuovo a|prima|listino|era a|prezzo pieno|consigliato", re.I)
SAVING_HINT = re.compile(r"\(\s*-|risparmi|-\s*$", re.I)
HEADERS = re.compile(
    r"occasione amazon seconda mano|offerta amazon seconda mano|amazon seconda mano|occasione|seconda mano|prezzo bomba!*|offerta lampo|"
    r"minimo storico|prezzo al minimo storico|errore di prezzo|super offerta|offertona|"
    r"top offerta|warehouse|🇨🇳 ?aliexpress|prezzo top|prezzo pazzo|prezzo assurdo", re.I)
CUT_TITLE = re.compile(r"💰|📉|🔎|🛒|👉|💶|💸|🏷|€|https?://")
SKIP_LINE = re.compile(r"venduto|spedit|condizion|link affiliato|acquista|#adv|#aff|condiviso da|iscriviti|coupon|codice|"
                       r"consegna|garanzia|pezzo unico|disponibil", re.I)

COND = [
    (r"come nuovo", "Come nuovo"),
    (r"ottime condizioni|condizioni ottime", "Ottime condizioni"),
    (r"buone condizioni|condizioni buone", "Buone condizioni"),
    (r"condizioni accettabili|accettabile", "Condizioni accettabili"),
    (r"ricondizionat", "Ricondizionato"),
]
SHOUT = re.compile(r"prezzo|offerta|affare|sconto|imperdibile|assurdo|bomba|pazzesco|errore|top|wow|"
                   r"black friday|cyber monday|check-?out|extra|occasion|seconda mano", re.I)

CATEGORIE = [
    ("obiettivi", r"obiettiv|\blens\b|\bmm f/?\d|teleobiettivo|grandangolo"),
    ("fotocamere", r"fotocamer|mirrorless|reflex|compatta|instax|polaroid|usa e getta"),
    ("droni", r"\bdrone|\bdji (mini|air|mavic|avata|neo|flip)"),
    ("gimbal", r"gimbal|stabilizzator|\bosmo (mobile|pocket)|\brs ?\d"),
    ("actioncam", r"action ?cam|gopro|insta360|osmo action"),
    ("audio", r"microfon|\brode\b|røde|hollyland|saramonic|\bboya\b|lavalier|registratore|cuffie|auricolari|airpods"),
    ("luci", r"\bflash\b|\bled\b|softbox|illuminator|pannello|godox|aputure|neewer.*luce|luce"),
    ("treppiedi", r"treppiede|cavallett|monopiede|tripod"),
    ("memorie", r"\bsd\b|microsd|cfexpress|\bssd\b|hard disk|disco|sandisk|lexar|chiavetta"),
    ("computer", r"macbook|\bimac\b|mac mini|\bipad\b|laptop|notebook|\bpc\b|monitor|tablet|tastiera|mouse"),
    ("accessori", r"smallrig|cage|gabbia|zaino|borsa|filtr|batteri|caricator|power ?bank|cavo|hub"),
]
MARCHI = ["sony", "canon", "nikon", "fujifilm", "panasonic", "lumix", "olympus", "sigma", "tamron",
          "samyang", "viltrox", "dji", "gopro", "insta360", "godox", "smallrig", "rode", "ulanzi",
          "neewer", "manfrotto", "apple", "sandisk", "lexar", "samsung", "logitech", "kodak", "zhiyun",
          "hollyland", "elgato", "aputure", "tilta", "leica", "ricoh"]


def _href(url):
    """Link dentro href="...": la & va scritta &amp; (regola di Telegram per l'HTML).
    Lasciata nuda, Telegram salvava il link con "&amp;tag=" e Amazon perdeva il tag affiliato."""
    return html.escape(html.unescape(url), quote=True)


def _to_float(p):
    p = p.replace(" ", "").replace(".", "").replace(",", ".")
    try:
        return float(p)
    except ValueError:
        return None


def _fmt(p):
    v = _to_float(p)
    if v is None:
        return p + "€"
    s = f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return s + "€"


def _prices(line):
    out = []
    for m in PRICE_RE.finditer(line):
        raw = m.group(1) or m.group(2)
        before = line[max(0, m.start() - 3):m.start()]
        out.append((raw, m.start(), "-" in before or "(" in before))
    return out


def _clean_title(t, max_len):
    t = HEADERS.sub(" ", t)
    t = re.split(r"\s\d[\d.,]*\s?€", t)[0]     # prezzo in coda ("... 189€")
    t = CUT_TITLE.split(t)[0]
    t = re.sub(r"^[^\wÀ-ÿ]+", "", t)          # emoji/simboli iniziali
    t = re.sub(r"^\d{1,2}\s?%[^\wÀ-ÿ]*", "", t)  # sconto in testa ("-43%‼️ Nome")
    t = re.sub(r"[\s\-–|:,]+$", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    # titoli Amazon "Nome - descrizione, specifiche…": tengo il nome se basta
    if len(t) > 90:
        m = re.match(r"(.{30,}?)\s+[-–|]\s+", t) or re.match(r"(.{40,}?),\s", t)
        if m and len(m.group(1)) <= max_len:
            t = m.group(1).strip()
    if len(t) > max_len:
        cut = t[:max_len].rsplit(" ", 1)[0].rstrip(",;-–")
        t = cut + "…"
    return t


def estrai(plain):
    """plain: testo del post con \\n al posto degli a-capo."""
    lines = [l.strip() for l in plain.split("\n") if l.strip()]
    low = plain.lower()
    dati = {"titolo": None, "prezzo": None, "vecchio": None, "condizione": None,
            "venditore": None, "coupon": None, "minimo": "minimo storico" in low,
            "lampo": "lampo" in low,  # i ⚡️ da soli sono decorazione, non offerta lampo
            "usato": bool(re.search(r"seconda mano|usato|ricondizionat|warehouse", low))}

    # titolo: se la fonte lo marca con 📦 o 👀 uso quella riga, altrimenti la prima riga "vera"
    marcate = [l for l in lines if l.startswith(("📦", "👀"))]
    for l in marcate + lines:
        if SKIP_LINE.search(l) and not HEADERS.search(l):
            continue
        letters = re.sub(r"[^A-Za-zÀ-ÿ]", "", l)
        if letters and letters.isupper() and SHOUT.search(l) and not PRICE_RE.search(l):
            continue  # intestazioni urlate tipo "PREZZO ASSURDO!!!"
        t = _clean_title(l, 130)
        if len(re.sub(r"[^A-Za-zÀ-ÿ]", "", t)) >= 4 and not t.lower().startswith(("http", "solo ", "a soli")):
            dati["titolo"] = t
            break

    # prezzi
    for l in lines:
        ps = _prices(l)
        if not ps:
            continue
        for raw, pos, is_saving in ps:
            if is_saving or SAVING_HINT.search(l[max(0, pos - 12):pos]):
                continue
            hint_before = OLD_HINT.search(l[:pos])
            if dati["prezzo"] is None and not hint_before:
                dati["prezzo"] = raw
            elif dati["vecchio"] is None and (hint_before or dati["prezzo"] is not None):
                dati["vecchio"] = raw
        if dati["prezzo"] and dati["vecchio"]:
            break

    # condizioni: accetto solo le diciture ufficiali Amazon
    for rx, nome in COND:
        if re.search(rx, low):
            dati["condizione"] = nome
            dati["usato"] = True
            break

    m = re.search(r"(venduto (?:e spedito )?da [^\n•#|👉🛒]{2,60})", plain, re.I)
    if m:
        dati["venditore"] = m.group(1).strip().rstrip(".")[:70]
        dati["venditore"] = dati["venditore"][0].upper() + dati["venditore"][1:]

    if not dati["venditore"] and dati["usato"] and re.search(r"garanzia amazon|spedizione e garanzia|spedito da amazon", low):
        dati["venditore"] = "Garanzia e spedizione Amazon"

    if re.search(r"coupon", low):
        dati["coupon"] = "Spunta la casella coupon nella pagina"
    m = re.search(r"codice(?: sconto)?\s*:?\s*[\"“«]?([A-Z0-9]{4,20})\b", plain)
    if m:
        dati["coupon"] = f"Codice sconto: <code>{m.group(1)}</code>"
    return dati


def hashtags(titolo):
    t = titolo.lower()
    tags = []
    for nome, rx in CATEGORIE:
        if re.search(rx, t):
            tags.append("#" + nome)
            break
    for marca in MARCHI:
        if re.search(r"(?<![a-z])" + marca + r"(?![a-z])", t):
            tags.append("#" + marca)
            break
    return " ".join(tags)


def componi(plain, cfg, link=None):
    """Testo HTML del post nello stile del canale, oppure None se non riconosciuto."""
    d = estrai(plain)
    if not d["titolo"] or not d["prezzo"]:
        return None
    cur = _to_float(d["prezzo"])
    old = _to_float(d["vecchio"]) if d["vecchio"] else None
    if old is not None and (cur is None or old <= cur):
        old = None

    righe = []
    if d["usato"]:
        righe += ["♻️ <b><i>OFFERTA USATO GARANTITO AMAZON</i></b> ♻️",
                  "🏷️ <b>OFFERTA WAREHOUSE</b>"]
    elif d["lampo"]:
        righe.append("⚡️ <b><i>OFFERTA LAMPO</i></b> ⚡️")
    elif d["minimo"]:
        righe.append("📉 <b><i>MINIMO STORICO</i></b> 📉")
    else:
        righe.append("🔥 <b><i>OFFERTA DEL GIORNO</i></b> 🔥")
    righe += ["", f"👀 {html.escape(d['titolo'])}", ""]

    if d["usato"]:
        righe.append("🔍 Stato: <b>" + html.escape("Usato - " + d["condizione"] if d["condizione"] else "Usato") + "</b>")
    elif d["lampo"] and d["minimo"]:
        righe.append("‼️ Minimo Storico")

    if old:
        pct = round((1 - cur / old) * 100)
        prezzo = f"💰 <s>{_fmt(d['vecchio'])}</s> ➜ A soli <b>{_fmt(d['prezzo'])}</b>"
        if pct >= 1:
            prezzo += f" <b>(-{pct}%)</b>"
    else:
        prezzo = f"💰 A soli <b>{_fmt(d['prezzo'])}</b>"
    righe.append(prezzo)
    if d["coupon"]:
        righe.append("🎟️ " + (d["coupon"] if d["coupon"].startswith("Codice") else html.escape(d["coupon"]) + "!"))

    if link:
        righe += ["", f'🔎 <a href="{_href(link)}">{html.escape(link)}</a>']
    if d["venditore"]:
        icona = "🛡️" if "Garanzia" in d["venditore"] else "🚚"
        righe += ["", f"{icona} " + html.escape(d["venditore"])]
    return "\n".join(righe).strip()


def componi_manuale(nota, link):
    """Post per un link mandato a mano: nota libera (facoltativa) con eventuali prezzi."""
    nota = (nota or "").strip()
    low = nota.lower()
    d = estrai(nota) if nota else {"prezzo": None, "vecchio": None, "coupon": None, "condizione": None}
    usato = bool(re.search(r"usato|seconda mano|warehouse|ricondizionat", low))
    if usato:
        righe = ["♻️ <b><i>OFFERTA USATO GARANTITO AMAZON</i></b> ♻️", "🏷️ <b>OFFERTA WAREHOUSE</b>"]
    elif "lampo" in low:
        righe = ["⚡️ <b><i>OFFERTA LAMPO</i></b> ⚡️"]
    elif "minimo" in low:
        righe = ["📉 <b><i>MINIMO STORICO</i></b> 📉"]
    else:
        righe = ["🔥 <b><i>OFFERTA DEL GIORNO</i></b> 🔥"]

    # testo libero: le righe senza prezzi diventano la descrizione
    descr = []
    for l in nota.split("\n"):
        l2 = l.strip()
        if not l2 or PRICE_RE.search(l2) or re.search(r"https?://", l2):
            continue
        if re.fullmatch(r"(?i)(usato|seconda mano|warehouse|lampo|offerta lampo|minimo|minimo storico)[!. ]*", l2):
            continue
        descr.append(html.escape(l2))
    if descr:
        righe += ["", "👀 " + "\n".join(descr)]

    if usato and d.get("condizione"):
        righe += ["", "🔍 Stato: <b>Usato - " + html.escape(d["condizione"]) + "</b>"]
    cur = _to_float(d["prezzo"]) if d.get("prezzo") else None
    old = _to_float(d["vecchio"]) if d.get("vecchio") else None
    if cur:
        if not (usato and d.get("condizione")):
            righe.append("")
        if old and old > cur:
            pct = round((1 - cur / old) * 100)
            righe.append(f"💰 <s>{_fmt(d['vecchio'])}</s> ➜ A soli <b>{_fmt(d['prezzo'])}</b> <b>(-{pct}%)</b>")
        else:
            righe.append(f"💰 A soli <b>{_fmt(d['prezzo'])}</b>")
    if d.get("coupon"):
        righe.append("🎟️ " + (d["coupon"] if d["coupon"].startswith("Codice") else html.escape(d["coupon"]) + "!"))
    righe += ["", f'🔎 <a href="{_href(link)}">{html.escape(link)}</a>']
    return "\n".join(righe)


def etichetta(d):
    if d.get("usato"):
        return "USATO GARANTITO AMAZON"
    if d.get("lampo"):
        return "OFFERTA LAMPO"
    if d.get("minimo"):
        return "MINIMO STORICO"
    return "OFFERTA DEL GIORNO"


def dati_grafica(testo):
    """Prezzo, prezzo vecchio (solo se più alto) ed etichetta per la grafica."""
    d = estrai(testo or "")
    if not d["prezzo"]:
        low = (testo or "").lower()
        d["usato"] = bool(re.search(r"usato|seconda mano|warehouse|ricondizionat", low))
        d["lampo"] = "lampo" in low
        d["minimo"] = "minimo" in low
    cur = _to_float(d["prezzo"]) if d["prezzo"] else None
    old = _to_float(d["vecchio"]) if d["vecchio"] else None
    return {"prezzo": _fmt(d["prezzo"]) if cur else None,
            "vecchio": _fmt(d["vecchio"]) if (cur and old and old > cur) else None,
            "etichetta": etichetta(d)}


def sconto_debole(plain, cfg):
    """True se lo sconto è troppo piccolo: sotto il X% (salvo risparmi grossi) o pochi euro."""
    s = (cfg or {}).get("sconto_minimo") or {}
    d = estrai(plain)
    if not d["prezzo"] or not d["vecchio"]:
        return False
    cur, old = _to_float(d["prezzo"]), _to_float(d["vecchio"])
    if not cur or not old or old <= cur:
        return False
    risparmio, pct = old - cur, (old - cur) / old * 100
    if risparmio < s.get("euro", 5):
        return True
    return pct < s.get("percento", 10) and risparmio < s.get("percento_ok_sopra_euro", 50)
