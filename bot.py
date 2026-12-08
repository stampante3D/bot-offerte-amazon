"""
Bot offerte Amazon - legge i nuovi post da uno o più canali sorgente,
sostituisce il tag affiliato e li pubblica sul canale di destinazione.

Gira ogni 10 minuti su GitHub Actions (gratis). Nessun server da gestire.
Le impostazioni si cambiano nel file config.json.
"""

import html
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from urllib.parse import urlparse, urlencode, parse_qsl, urlunparse
from zoneinfo import ZoneInfo

import requests
import template
import grafica
from bs4 import BeautifulSoup, NavigableString, Tag

BASE = os.path.dirname(os.path.abspath(__file__))
CONFIG = json.load(open(os.path.join(BASE, "config.json"), encoding="utf-8"))
STATE_FILE = os.path.join(BASE, "state.json")

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
DRY_RUN = os.environ.get("DRY_RUN") == "1"
PROVA = int(os.environ.get("PROVA") or 0)  # >0: pubblica subito le ultime N offerte (test)

DEST = "@" + CONFIG["canale_destinazione"].lstrip("@")
TAG = CONFIG["tag_affiliato"]
MAX_AGE_MIN = int(CONFIG.get("max_minuti_vecchiaia_post", 60))
BUTTON_TEXT = CONFIG.get("testo_pulsante", "🛒 Vai all'offerta")
REPLACE_TEXT = CONFIG.get("sostituzioni_testo", {})
NO_DUP_DAYS = float(CONFIG.get("giorni_anti_doppioni", 3))
PAUSA = CONFIG.get("pausa_notturna") or {}
SEMPRE_ESCLUSE = CONFIG.get("parole_escluse_sempre", [])  # mai pubblicate, da nessuna fonte
TZ = ZoneInfo("Europe/Rome")

# Fonti: nuovo formato "fonti" oppure vecchio "canale_sorgente"
FONTI = CONFIG.get("fonti") or [{
    "canale": CONFIG["canale_sorgente"],
    "solo_offerte_amazon": CONFIG.get("solo_offerte_amazon", True),
    "parole_da_escludere": CONFIG.get("parole_da_escludere", []),
}]

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"}
ASIN_RE = re.compile(r"/(?:dp|gp/product|gp/aw/d|o/ASIN|gp/offer-listing)/([A-Z0-9]{10})", re.I)
AMAZON_HOSTS = ("amazon.", "amzn.to", "amzn.eu", "a.co", "link.amazon")
# parametri da conservare: indicano l'offerta usato/Seconda Mano o il venditore
KEEP_PARAMS = ("m", "smid", "condition", "aod")
# negozi/servizi che non portano mai ad Amazon: non li seguo
NON_AMAZON = ("aliexpress", "ebay.", "temu", "shein", "mediaworld", "unieuro", "euronics",
              "linktr.ee", "apple.com", "google.com", "whatsapp", "instagram", "facebook", "youtube")


# ---------- stato ----------

def load_state():
    try:
        s = json.load(open(STATE_FILE, encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        s = {}
    # migrazione dal vecchio formato (un solo canale)
    if isinstance(s.get("ultimo_post"), int):
        s["ultimo_post"] = {FONTI[0]["canale"].lstrip("@"): s["ultimo_post"]}
    s.setdefault("ultimo_post", {})
    s.setdefault("pubblicati", {})
    return s


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1, sort_keys=True)
        f.write("\n")


# ---------- link ----------

def is_amazon(url):
    host = (urlparse(url).hostname or "").lower()
    return any(h in host for h in AMAZON_HOSTS)


def resolve(url):
    """Segue i redirect di un link accorciato fino ad Amazon (senza aprire Amazon)."""
    try:
        for _ in range(5):
            if "amazon." in (urlparse(url).hostname or ""):
                break
            r = requests.get(url, headers=UA, allow_redirects=False, timeout=10)
            loc = r.headers.get("Location")
            if not loc:
                # alcuni accorciatori usano un redirect nella pagina
                m = re.search(r"""https?://(?:www\.)?amazon\.[a-z.]+/[^"'<>\s]+""", r.text or "")
                if m:
                    url = html.unescape(m.group(0))
                break
            url = requests.compat.urljoin(url, loc)
    except Exception:
        pass
    return url


def convert_amazon(url):
    """Restituisce il link col TUO tag (mantenendo l'offerta usato). None se non è Amazon."""
    host = (urlparse(url).hostname or "").lower()
    if not is_amazon(url):
        if host.endswith("t.me") or any(x in host for x in NON_AMAZON):
            return None
        url = resolve(url)  # accorciatori di terzi (es. amzlink.to)
        if not is_amazon(url):
            return None
    elif "amazon." not in host:
        url = resolve(url)
        if "amazon." not in (urlparse(url).hostname or ""):
            return None
    url = html.unescape(url)
    p = urlparse(url)
    params = dict(parse_qsl(p.query.replace("amp;", "")))
    keep = [(k, params[k]) for k in KEEP_PARAMS if params.get(k)]
    m = ASIN_RE.search(p.path)
    if m:
        asin = m.group(1).upper()
        path = f"/gp/offer-listing/{asin}/" if "offer-listing" in p.path else f"/dp/{asin}/"
        return "https://www.amazon.it" + path + "?" + urlencode(keep + [("tag", TAG)])
    # link Amazon senza ASIN (coupon, ricerche, pagine evento): cambio solo il tag
    q = [(k, v) for k, v in parse_qsl(p.query.replace("amp;", ""))
         if k.lower() not in ("tag", "linkcode", "linkid", "ref_", "ascsubtag")]
    return urlunparse(p._replace(query=urlencode(q + [("tag", TAG)])))


def offer_key(link):
    """Chiave anti-doppioni: ASIN + venditore (usato e nuovo restano distinti)."""
    m = ASIN_RE.search(link or "")
    if not m:
        return None
    q = dict(parse_qsl(urlparse(link).query))
    return m.group(1).upper() + ("-" + (q.get("m") or q.get("smid")) if (q.get("m") or q.get("smid")) else "")


# ---------- lettura canali ----------

def fetch_posts(channel):
    r = requests.get(f"https://t.me/s/{channel}", headers=UA, timeout=20)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    posts = []
    for msg in soup.select(".tgme_widget_message[data-post]"):
        try:
            pid = int(msg["data-post"].split("/")[-1])
        except ValueError:
            continue
        t = msg.select_one("time[datetime]")
        when = datetime.fromisoformat(t["datetime"]) if t else None
        posts.append({"id": pid, "when": when, "node": msg})
    return sorted(posts, key=lambda p: p["id"])


def find_image(msg):
    ph = msg.select_one(".tgme_widget_message_photo_wrap")
    if ph:
        m = re.search(r"url\(['\"]?([^'\")]+)", ph.get("style", ""))
        if m:
            return m.group(1)
    lp = msg.select_one("a.tgme_widget_message_link_preview")
    if lp and lp.get("href") and lp.select_one(".link_preview_image, .link_preview_right_image") \
            and not is_amazon(lp["href"]):
        return lp["href"]
    for el in msg.select(".tgme_widget_message_photo_wrap, .link_preview_image, .link_preview_right_image"):
        m = re.search(r"url\(['\"]?([^'\")]+)", el.get("style", ""))
        if m:
            return m.group(1)
    return None


# ---------- conversione testo (HTML Telegram) ----------

KEEP = {"b": "b", "strong": "b", "i": "i", "em": "i", "u": "u", "s": "s",
        "del": "s", "code": "code", "pre": "pre", "blockquote": "blockquote"}


def to_tg_html(node, links, source):
    out = []
    for ch in node.children:
        if isinstance(ch, NavigableString):
            out.append(html.escape(str(ch), quote=False))
            continue
        if not isinstance(ch, Tag):
            continue
        name = ch.name.lower()
        if name == "br":
            out.append("\n")
        elif name == "i" and "emoji" in (ch.get("class") or []):
            out.append(html.escape(ch.get_text(), quote=False))
        elif name == "a":
            href = ch.get("href", "")
            text = ch.get_text()
            host = (urlparse(href).hostname or "").lower()
            if host.endswith("t.me") or host == "linktr.ee":
                # link ad altri canali/pagine della fonte: solo testo
                out.append(html.escape(text, quote=False))
                continue
            new = convert_amazon(href)
            if new:
                links.append(new)
                shown = "Vedi su Amazon" if text.strip().startswith("http") else html.escape(text, quote=False)
                out.append(f'<a href="{_href(new)}">{shown}</a>')
            else:
                out.append(f'<a href="{_href(href)}">{to_tg_html(ch, links, source)}</a>')
        elif name in KEEP:
            inner = to_tg_html(ch, links, source)
            out.append(f"<{KEEP[name]}>{inner}</{KEEP[name]}>" if inner.strip() else inner)
        else:
            out.append(to_tg_html(ch, links, source))
    return "".join(out)


def _href(url):
    return template._href(url)


def plain_lines(body):
    """Testo del post con a-capo veri (i <br> diventano \n)."""
    b = BeautifulSoup(str(body), "html.parser")
    for br in b.find_all("br"):
        br.replace_with("\n")
    for e in b.select("i.emoji"):
        e.replace_with(e.get_text())
    return b.get_text()


def words_match(text, words):
    return any(re.search(r"(?<![a-z0-9])" + re.escape(w.lower()) + r"(?![a-z0-9])", text) for w in words)


def build_post(msg, fonte):
    body = msg.select_one(".tgme_widget_message_text")
    if not body:
        return None, "senza testo"
    source = fonte["canale"].lstrip("@")
    plain = body.get_text(" ").lower()
    incluse = fonte.get("parole_incluse") or []
    if isinstance(incluse, str):  # nome di una lista in "liste_parole"
        incluse = CONFIG.get("liste_parole", {}).get(incluse, [])
    if incluse and not words_match(plain, incluse):
        return None, "fuori tema"
    if words_match(plain, (fonte.get("parole_da_escludere") or []) + SEMPRE_ESCLUSE):
        return None, "parola esclusa"
    if template.sconto_debole(plain, CONFIG):
        return None, "sconto troppo piccolo"
    links = []
    text = to_tg_html(body, links, source).strip()
    if fonte.get("solo_offerte_amazon", True) and not links:
        return None, "non Amazon"
    if CONFIG.get("usa_template", True):
        pl = plain_lines(body)
        nuovo = template.componi(pl, CONFIG, links[0] if links else None)
        if nuovo:
            return dict({"text": nuovo, "image": find_image(msg), "link": links[0] if links else None,
                         "scheda_titolo": template.estrai(pl)["titolo"]},
                        **template.dati_grafica(pl)), None
        print(f"[{source}] formato non riconosciuto, uso il testo originale.")
    for old, new in REPLACE_TEXT.items():
        text = text.replace(old, new)
    text = re.sub(r"(?i)@?" + re.escape(source) + r"\b", DEST, text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return dict({"text": text, "image": find_image(msg), "link": links[0] if links else None},
                **template.dati_grafica(plain_lines(body))), None


def voci_lista(testo, links, fonte, massimo):
    """testo con i link sostituiti da ⟦n⟧: un post per ogni voce dell'elenco (righe con •)."""
    voci = re.split(r"\n\s*[•·▪️\-]\s+", "\n" + testo)[1:]
    a_blocchi = not any("⟦" in v for v in voci)
    if a_blocchi:  # elenchi senza puntini: un blocco (separato da riga vuota) per offerta
        voci = [v for v in re.split(r"\n\s*\n", testo) if len(re.findall(r"⟦\d+⟧", v)) == 1]
    incluse = fonte.get("parole_incluse") or []
    if isinstance(incluse, str):
        incluse = CONFIG.get("liste_parole", {}).get(incluse, [])
    posts = []
    for v in voci:
        m = re.search(r"⟦(\d+)⟧", v)
        if not m:
            continue
        link = links[int(m.group(1))]
        v = re.sub(r"⟦\d+⟧", "", v).strip()
        low = v.lower()
        if incluse and not words_match(low, incluse):
            continue
        if words_match(low, (fonte.get("parole_da_escludere") or []) + SEMPRE_ESCLUSE):
            continue
        if fonte and template.sconto_debole(re.sub(r"⟦\d+⟧", "", v), CONFIG):
            continue
        if a_blocchi:
            testo_post = template.componi(v, CONFIG, link)
            if testo_post:
                posts.append(dict({"text": testo_post, "image": None, "link": link, "anteprima_link": True,
                                   "scheda_titolo": template.estrai(v)["titolo"]},
                                  **template.dati_grafica(v)))
                if len(posts) >= massimo:
                    break
                continue
        righe = [l.strip() for l in v.split("\n") if l.strip()]
        titolo = re.sub(r"^[^\wÀ-ÿ]+", "", righe[0]).rstrip(":").strip() if righe else ""
        resto = " ".join(righe[1:]).replace("(", " ").replace(")", " ")
        nota = titolo + "\n" + resto + ("\nminimo storico" if "più basso" in low or "minimo" in low else "")
        testo_post = template.componi_manuale(nota, link)
        posts.append(dict({"text": testo_post, "image": None, "link": link, "anteprima_link": True,
                           "scheda_titolo": titolo},
                          **template.dati_grafica(nota)))
        if len(posts) >= massimo:
            break
    return posts


def n_link_amazon(msg):
    body = msg.select_one(".tgme_widget_message_text")
    if not body:
        return 0
    return len({a.get("href") for a in body.find_all("a")
                if is_amazon(a.get("href", "")) or "amzlink" in a.get("href", "")})


def build_lista(msg, fonte):
    """Post con un elenco di offerte (una per riga •): restituisce un post per ogni voce."""
    body = msg.select_one(".tgme_widget_message_text")
    if not body:
        return []
    b = BeautifulSoup(str(body), "html.parser")
    links = []
    for a in b.find_all("a"):
        new = convert_amazon(a.get("href", ""))
        if new:
            a.replace_with(f" ⟦{len(links)}⟧ ")
            links.append(new)
        else:
            a.replace_with(a.get_text())
    if len(links) < 2:
        return []
    for br in b.find_all("br"):
        br.replace_with("\n")
    return voci_lista(b.get_text(), links, fonte, int(fonte.get("max_offerte_da_lista", 4)))


def raccolta(voci, immagine=None):
    """Un solo post per un elenco di offerte: foto della fonte + ogni offerta con prezzo e link."""
    if len(voci) == 1:
        v = dict(voci[0])
        v["image"] = immagine or v.get("image")
        return v
    blocchi, usate = [], []
    testa = "🔥 <b><i>OFFERTE DEL GIORNO</i></b> 🔥"
    for v in voci:
        titolo = html.escape(template._clean_title(v.get("scheda_titolo") or "Offerta", 90))
        if v.get("vecchio") and v.get("prezzo"):
            prezzo = f"💰 <s>{v['vecchio']}</s> ➜ <b>{v['prezzo']}</b>"
        elif v.get("prezzo"):
            prezzo = f"💰 <b>{v['prezzo']}</b>"
        else:
            prezzo = ""
        et = v.get("etichetta")
        if et == "MINIMO STORICO":
            prezzo += " 📉 <i>minimo storico</i>"
        elif et == "USATO GARANTITO AMAZON":
            prezzo += " ♻️ <i>usato garantito</i>"
        elif et == "OFFERTA LAMPO":
            prezzo += " ⚡️ <i>lampo</i>"
        b = f"👀 <b>{titolo}</b>\n" + (prezzo.strip() + "\n" if prezzo.strip() else "") + \
            f'🔎 <a href="{_href(v["link"])}">Vedi su Amazon</a>'
        prova = "\n\n".join([testa] + blocchi + [b])
        if len(BeautifulSoup(prova, "html.parser").get_text()) > 1000:
            break
        blocchi.append(b)
        usate.append(v)
    pulsanti = [[{"text": "🛒 " + template._clean_title(v.get("scheda_titolo") or "Offerta", 28), "url": v["link"]}]
                for v in usate]
    return {"text": "\n\n".join([testa] + blocchi), "image": immagine, "link": None,
            "link_foto": usate[0]["link"] if usate else None, "pulsanti": pulsanti,
            "prezzo": None, "vecchio": None, "etichetta": "OFFERTA DEL GIORNO",
            "chiavi": [offer_key(v["link"]) for v in usate], "raccolta": True}


def lista_da_messaggio(testo, urls_extra=()):
    """Messaggio inoltrato al bot con un elenco di offerte: un post per voce (max 10)."""
    links = []

    def sost(m):
        new = convert_amazon(m.group(0).rstrip(").,;!"))
        if not new:
            return m.group(0)
        links.append(new)
        return f" ⟦{len(links) - 1}⟧ "
    t = re.sub(r"https?://\S+", sost, testo)
    if len(links) < 2:
        return []
    return voci_lista(t, links, {}, 10)


# ---------- foto dall'anteprima di Telegram (canale bozze pubblico) ----------

BOZZE = (CONFIG.get("canale_bozze") or "").lstrip("@")
_cache_anteprime = {}


def anteprima(link):
    """Pubblica il link nel canale bozze, legge foto e titolo dell'anteprima creata da Telegram,
    poi cancella la bozza. Restituisce {"img": url|None, "titolo": str|None}."""
    vuoto = {"img": None, "titolo": None}
    if not BOZZE or not link or DRY_RUN:
        return vuoto
    if link in _cache_anteprime:
        return _cache_anteprime[link]
    try:
        r = tg("sendMessage", {"chat_id": "@" + BOZZE, "text": link,
                               "link_preview_options": {"url": link, "prefer_large_media": True}})
        mid = r["result"]["message_id"]
    except Exception as e:
        print("bozza non inviata:", e)
        return vuoto
    out = dict(vuoto)
    inizio = time.time()
    rinnovato = False
    while time.time() - inizio < 50:
        time.sleep(3)
        # l'anteprima la crea Telegram con calma: se tarda, ritocco il messaggio per sollecitarla
        if not rinnovato and time.time() - inizio > 18:
            rinnovato = True
            try:
                tg("editMessageText", {"chat_id": "@" + BOZZE, "message_id": mid, "text": link + " ",
                                       "link_preview_options": {"url": link, "prefer_large_media": True}})
            except Exception:
                pass
        try:
            p = requests.get(f"https://t.me/{BOZZE}/{mid}", params={"embed": 1, "mode": "tme", "_": int(time.time())},
                             headers=UA, timeout=20)
            soup = BeautifulSoup(p.text, "html.parser")
            msg = soup.select_one(".tgme_widget_message")
            if not msg:
                continue
            el = msg.select_one(".link_preview_image, .link_preview_right_image")
            if el:
                m = re.search(r"url\(['\"]?([^'\")]+)", el.get("style", ""))
                if m:
                    out["img"] = m.group(1)
            t = msg.select_one(".link_preview_title")
            if t and t.get_text(strip=True):
                out["titolo"] = t.get_text(" ", strip=True)
            if out["img"]:
                break
        except Exception as e:
            print("anteprima non letta:", e)
    print(f"[bozze] anteprima {'trovata' if out['img'] else 'NON trovata'} in {int(time.time() - inizio)}s")
    try:
        tg("deleteMessage", {"chat_id": "@" + BOZZE, "message_id": mid})
    except Exception:
        pass
    _cache_anteprime[link] = out
    return out


# ---------- pubblicazione ----------

def tg(method, payload):
    r = requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/{method}", json=payload, timeout=20)
    data = r.json()
    if not data.get("ok"):
        retry = (data.get("parameters") or {}).get("retry_after")
        if retry and retry < 30:
            time.sleep(retry + 1)
            return tg(method, payload)
        raise RuntimeError(f"{method}: {data.get('description')}")
    return data


def scarica_immagine(url):
    try:
        r = requests.get(url, headers=UA, timeout=15)
        ctype = r.headers.get("Content-Type", "")
        if r.status_code == 200 and ctype.startswith("image/") and 1000 < len(r.content) < 9_000_000:
            return r.content, ctype
    except Exception:
        pass
    return None, None


def foto_amazon(link):
    """Foto pulita del prodotto presa da Amazon tramite il codice ASIN (non sempre disponibile)."""
    m = ASIN_RE.search(link or "")
    if not m or DRY_RUN:
        return None
    asin = m.group(1).upper()
    for url in (f"https://m.media-amazon.com/images/P/{asin}.01._SCLZZZZZZZ_.jpg",
                f"https://images-eu.ssl-images-amazon.com/images/P/{asin}.01.LZZZZZZZ.jpg"):
        data, ctype = scarica_immagine(url)
        if data and len(data) > 5000:
            return data
    return None


def foto_pulita(link):
    """Prima Amazon diretto, poi l'anteprima di Telegram nel canale bozze."""
    data = foto_amazon(link)
    if data:
        return data
    if BOZZE and link:
        img = anteprima(link)["img"]
        if img:
            data, _ = scarica_immagine(img)
            return data
    return None


def publish(post):
    markup = None
    if post.get("pulsanti"):
        markup = {"inline_keyboard": post["pulsanti"]}
    elif post["link"] and BUTTON_TEXT:
        markup = {"inline_keyboard": [[{"text": BUTTON_TEXT, "url": post["link"]}]]}

    # 0) foto pulita del prodotto (Amazon o anteprima Telegram): niente grafiche di altri canali
    #    con il loro prezzo stampato sopra. La foto della fonte resta solo come riserva.
    link_foto = post.get("link") or post.get("link_foto")
    pulita = foto_pulita(link_foto) if link_foto else None
    if pulita:
        post["image"] = "amazon"

    # 1) foto vera caricata dal bot (resa migliore, funziona con tutte le fonti)
    if post["image"] and len(BeautifulSoup(post["text"], "html.parser").get_text()) <= 1000:
        if pulita:
            data, ctype = pulita, "image/jpeg"
        else:
            data, ctype = (None, None) if DRY_RUN else scarica_immagine(post["image"])
        if DRY_RUN:
            print("[DRY] sendPhoto", post["image"]); print(post["text"]); return
        if data and CONFIG.get("grafica_canale", True):
            try:
                data = grafica.applica(data, post.get("prezzo"), post.get("vecchio"),
                                       post.get("etichetta") or "OFFERTA DEL GIORNO")
                ctype = "image/jpeg"
            except Exception as e:
                print("grafica non applicata:", e)
        if data:
            form = {"chat_id": DEST, "caption": post["text"], "parse_mode": "HTML"}
            if markup:
                form["reply_markup"] = json.dumps(markup)
            try:
                r = requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto", data=form,
                                  files={"photo": ("offerta.jpg", data, ctype)}, timeout=30)
                if r.json().get("ok"):
                    return
                print("sendPhoto non riuscito:", r.json().get("description"))
            except Exception as e:
                print("sendPhoto errore:", e)

    # 1b) nessuna foto ma nome e prezzo: card grafica del canale
    if not post["image"] and post.get("scheda_titolo") and post.get("prezzo") \
            and CONFIG.get("grafica_canale", True):
        if DRY_RUN:
            print("[DRY] scheda", post["scheda_titolo"], post.get("prezzo")); print(post["text"]); return
        try:
            data = grafica.scheda(post["scheda_titolo"], post.get("prezzo"), post.get("vecchio"),
                                  post.get("etichetta") or "OFFERTA DEL GIORNO")
            form = {"chat_id": DEST, "caption": post["text"], "parse_mode": "HTML"}
            if markup:
                form["reply_markup"] = json.dumps(markup)
            r = requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto", data=form,
                              files={"photo": ("offerta.jpg", data, "image/jpeg")}, timeout=30)
            if r.json().get("ok"):
                return
            print("scheda non inviata:", r.json().get("description"))
        except Exception as e:
            print("scheda errore:", e)

    # 2) testo con anteprima immagine
    payload = {"chat_id": DEST, "text": post["text"], "parse_mode": "HTML"}
    if markup:
        payload["reply_markup"] = markup
    if post["image"] and post["image"].startswith("http"):
        payload["link_preview_options"] = {"url": post["image"], "prefer_large_media": True,
                                           "show_above_text": True}
    elif post.get("anteprima_link") and post.get("link"):
        payload["link_preview_options"] = {"url": post["link"], "prefer_large_media": True,
                                           "show_above_text": True}
    else:
        payload["link_preview_options"] = {"is_disabled": True}
    if DRY_RUN:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    try:
        tg("sendMessage", payload)
    except RuntimeError as e:
        print("Riprovo senza immagine:", e)
        payload["link_preview_options"] = {"is_disabled": True}
        try:
            tg("sendMessage", payload)
        except RuntimeError as e2:
            print("Riprovo senza formattazione:", e2)
            payload.pop("parse_mode")
            payload["text"] = BeautifulSoup(post["text"], "html.parser").get_text()
            tg("sendMessage", payload)


def in_pausa(now):
    if not PAUSA:
        return False
    h = now.astimezone(TZ).hour
    a, b = int(PAUSA.get("dalle", 23)), int(PAUSA.get("alle", 7))
    return (h >= a or h < b) if a > b else (a <= h < b)


# ---------- main ----------

def run_fonte(fonte, state, now, pausa):
    ch = fonte["canale"].lstrip("@")
    try:
        posts = fetch_posts(ch)
    except Exception as e:
        print(f"[{ch}] impossibile leggere il canale: {e}")
        return 0
    if not posts:
        print(f"[{ch}] nessun post letto.")
        return 0
    last = state["ultimo_post"].get(ch)
    if last is None:
        state["ultimo_post"][ch] = posts[-1]["id"]
        print(f"[{ch}] primo avvio: parto dal post {posts[-1]['id']}, pubblico solo i nuovi.")
        return 0
    n = 0
    for p in posts:
        if p["id"] <= last:
            continue
        state["ultimo_post"][ch] = p["id"]
        if pausa:
            print(f"[{ch}] #{p['id']} pausa notturna, salto.")
            continue
        if p["when"] and (now - p["when"]).total_seconds() > MAX_AGE_MIN * 60:
            print(f"[{ch}] #{p['id']} troppo vecchio, salto.")
            continue
        lista = build_lista(p["node"], fonte) if fonte.get("elenchi", True) else []
        lista = [v for v in lista if offer_key(v["link"]) not in state["pubblicati"]]
        if lista:
            posts = [raccolta(lista, find_image(p["node"]))]
        elif n_link_amazon(p["node"]) >= 3:
            print(f"[{ch}] #{p['id']} elenco senza offerte valide, salto.")
            continue
        else:
            post, motivo = build_post(p["node"], fonte)
            if not post:
                print(f"[{ch}] #{p['id']} {motivo}, salto.")
                continue
            posts = [post]
        for post in posts:
            if not post.get("image"):
                post["anteprima_link"] = True  # senza foto: anteprima del prodotto Amazon
            key = offer_key(post["link"])
            if key and key in state["pubblicati"]:
                print(f"[{ch}] #{p['id']} già pubblicato di recente ({key}), salto.")
                continue
            try:
                publish(post)
                n += 1
                for k in [key] + post.get("chiavi", []):
                    if k:
                        state["pubblicati"][k] = int(now.timestamp())
                print(f"[{ch}] #{p['id']} pubblicato.")
            except Exception as e:  # un post difettoso non blocca gli altri
                print(f"[{ch}] #{p['id']} errore: {e}")
    return n


# ---------- link mandati a mano al bot in privato ----------

def admin_ids():
    try:
        r = tg("getChatAdministrators", {"chat_id": DEST})
        return {a["user"]["id"] for a in r["result"] if not a["user"].get("is_bot")}
    except Exception as e:
        print("Impossibile leggere gli amministratori:", e)
        return set()


def rispondi(chat_id, testo):
    try:
        tg("sendMessage", {"chat_id": chat_id, "text": testo, "parse_mode": "HTML",
                           "link_preview_options": {"is_disabled": True}})
    except Exception as e:
        print("Risposta non inviata:", e)


def scarica_foto_telegram(file_id):
    try:
        r = tg("getFile", {"file_id": file_id})
        path = r["result"]["file_path"]
        f = requests.get(f"https://api.telegram.org/file/bot{BOT_TOKEN}/{path}", timeout=20)
        return f.content if f.status_code == 200 else None
    except Exception as e:
        print("foto non scaricata:", e)
        return None


def invia_foto(post, data):
    if CONFIG.get("grafica_canale", True):
        try:
            data = grafica.applica(data, post.get("prezzo"), post.get("vecchio"), post.get("etichetta"))
        except Exception as e:
            print("grafica non applicata:", e)
    form = {"chat_id": DEST, "caption": post["text"], "parse_mode": "HTML"}
    if post.get("link") and BUTTON_TEXT:
        form["reply_markup"] = json.dumps({"inline_keyboard": [[{"text": BUTTON_TEXT, "url": post["link"]}]]})
    r = requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto", data=form,
                      files={"photo": ("offerta.jpg", data, "image/jpeg")}, timeout=30).json()
    if not r.get("ok"):
        raise RuntimeError("sendPhoto: " + str(r.get("description")))


def immagini_anteprima(m):
    """Link a immagini nel messaggio: anteprima scelta dalla fonte o link nascosti non Amazon."""
    urls = []
    lp = (m.get("link_preview_options") or {}).get("url")
    if lp:
        urls.append(lp)
    for ent in (m.get("entities") or []) + (m.get("caption_entities") or []):
        if ent.get("type") == "text_link":
            urls.append(ent["url"])
    return [u for u in urls if u and not is_amazon(u) and "t.me" not in u
            and (re.search(r"\.(jpe?g|png|webp)(\?|$)", u, re.I) or "img" in u)]


def link_manuali(state):
    """Legge i messaggi privati al bot: chi è admin del canale può far pubblicare un link Amazon."""
    try:
        r = tg("getUpdates", {"offset": state.get("tg_offset", 0), "timeout": 0,
                              "allowed_updates": ["message"]})
    except Exception as e:
        print("getUpdates non riuscito:", e)
        return 0
    updates = r.get("result", [])
    if not updates:
        return 0
    admins = admin_ids()
    n = 0
    for u in updates:
        state["tg_offset"] = u["update_id"] + 1
        m = u.get("message") or {}
        chat = m.get("chat", {})
        if chat.get("type") != "private":
            continue
        if m.get("from", {}).get("id") not in admins:
            print("Messaggio da utente non autorizzato, ignorato.")
            continue
        testo = m.get("text") or m.get("caption") or ""
        print("[manuale] ricevuto:", json.dumps({
            "inoltrato_da": ((m.get("forward_origin") or {}).get("chat") or {}).get("username")
                            or (m.get("forward_origin") or {}).get("type"),
            "foto": bool(m.get("photo")), "anteprima": (m.get("link_preview_options") or {}).get("url"),
            "entita": [e.get("type") for e in (m.get("entities") or []) + (m.get("caption_entities") or [])],
            "testo": testo[:400]}, ensure_ascii=False))
        if testo.strip().startswith("/start"):
            rispondi(chat["id"], "👋 Ciao! Mandami un link Amazon (anche dall'app) e lo pubblico su "
                     f"{DEST}.\nPuoi aggiungere una frase e i prezzi, es: <i>Obiettivo top 189€ invece di 279€</i>.\n"
                     "Scrivi <i>usato</i>, <i>lampo</i> o <i>minimo</i> per cambiare l'intestazione. "
                     "Se mandi una foto con il link nella didascalia, uso la tua foto.")
            continue
        urls = re.findall(r"https?://\S+", testo)
        for ent in (m.get("entities") or []) + (m.get("caption_entities") or []):
            if ent.get("type") == "text_link":
                urls.append(ent["url"])
        link = None
        for u2 in urls:
            link = convert_amazon(u2.rstrip(").,;!"))
            if link:
                break
        if not link:
            rispondi(chat["id"], "⚠️ Non trovo un link Amazon in questo messaggio.")
            continue
        inoltrato = bool(m.get("forward_origin") or m.get("forward_from_chat") or m.get("forward_from"))
        voci = lista_da_messaggio(testo)
        if voci:
            post = raccolta(voci)
            try:
                foto = scarica_foto_telegram(m["photo"][-1]["file_id"]) if m.get("photo") else None
                if foto:
                    post["image"] = "telegram"
                    invia_foto(post, foto)
                else:
                    publish(post)
                for k in post.get("chiavi", []) + [offer_key(post.get("link"))]:
                    if k:
                        state["pubblicati"][k] = int(datetime.now(timezone.utc).timestamp())
                n += 1
                rispondi(chat["id"], f"✅ Pubblicate {len(post.get('chiavi') or [1])} offerte in un post su {DEST}")
            except Exception as e:
                rispondi(chat["id"], f"❌ Non sono riuscito a pubblicare: {html.escape(str(e))}")
                print("[manuale] errore elenco:", e)
            continue
        nota = re.sub(r"https?://\S+", "", testo)
        inoltrato = bool(m.get("forward_origin") or m.get("forward_from_chat") or m.get("forward_from"))
        testo_post = template.componi(testo, CONFIG, link) if inoltrato else None
        ant = {"img": None, "titolo": None}
        if not testo_post:
            senza_parole = not re.sub(r"(?i)\b(usato|seconda mano|warehouse|lampo|minimo|storico)\b|[^A-Za-zÀ-ÿ]", "", nota)
            if senza_parole or not template.estrai(nota)["titolo"]:
                ant = anteprima(link)
                if ant["titolo"]:
                    nota = template._clean_title(ant["titolo"], 110) + "\n" + nota
            testo_post = template.componi_manuale(nota, link)
        post = dict({"text": testo_post, "link": link, "image": None, "anteprima_link": True,
                     "scheda_titolo": template.estrai(testo if inoltrato else nota)["titolo"]},
                    **template.dati_grafica(testo))
        try:
            data = None
            if m.get("photo") and not inoltrato:  # foto scattata/scelta da te: la uso così com'è
                data = scarica_foto_telegram(m["photo"][-1]["file_id"])
            if not data:  # post inoltrato: foto pulita del prodotto, non la grafica dell'altro canale
                data = foto_amazon(link)
                if not data and ant["img"]:
                    data, _ = scarica_immagine(ant["img"])
                if not data:
                    data = foto_pulita(link)
            if not data and m.get("photo"):
                data = scarica_foto_telegram(m["photo"][-1]["file_id"])
            if not data:  # ultima riserva: immagine dell'anteprima del post inoltrato
                for img_url in immagini_anteprima(m):
                    data, _ = scarica_immagine(img_url)
                    if data:
                        break
            if data:
                post["image"] = "telegram"
                invia_foto(post, data)
            else:
                # senza foto: un link singolo esce con l'anteprima Amazon (foto del prodotto)
                post.pop("scheda_titolo", None)
                publish(post)
            key = offer_key(link)
            if key:
                state["pubblicati"][key] = int(datetime.now(timezone.utc).timestamp())
            n += 1
            rispondi(chat["id"], "✅ Pubblicato su " + DEST)
            print("[manuale] link pubblicato.")
        except Exception as e:
            rispondi(chat["id"], f"❌ Non sono riuscito a pubblicare: {html.escape(str(e))}")
            print("[manuale] errore:", e)
    return n


def prova(n):
    """Pubblica subito le N offerte più recenti (alternando le fonti), senza toccare lo stato."""
    candidati = []
    for f in FONTI:
        ch = f["canale"].lstrip("@")
        try:
            posts = list(reversed(fetch_posts(ch)))
        except Exception as e:
            print(f"[{ch}] impossibile leggere: {e}")
            continue
        validi = []
        for p in posts:
            post, motivo = build_post(p["node"], f)
            if post:
                validi.append((ch, p["id"], post))
            if len(validi) >= n:
                break
        candidati.append(validi)
    ordine = [x for gruppo in zip(*[c + [None] * n for c in candidati]) for x in gruppo if x]
    for ch, pid, post in ordine[:n]:
        publish(post)
        print(f"[PROVA] [{ch}] #{pid} pubblicato.")


def main():
    if not BOT_TOKEN and not DRY_RUN:
        sys.exit("Manca BOT_TOKEN (va inserito nei Secrets di GitHub).")
    if PROVA > 0:
        prova(PROVA)
        return
    state = load_state()
    now = datetime.now(timezone.utc)
    limite = now.timestamp() - NO_DUP_DAYS * 86400
    state["pubblicati"] = {k: v for k, v in state["pubblicati"].items() if v >= limite}
    pausa = in_pausa(now)
    totale = link_manuali(state)  # i tuoi link: anche di notte
    totale += sum(run_fonte(f, state, now, pausa) for f in FONTI)
    save_state(state)
    print(f"Fatto. Pubblicati: {totale}." + (" (pausa notturna)" if pausa else ""))


if __name__ == "__main__":
    main()
