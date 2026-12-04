"""
Bot offerte Amazon - copia i nuovi post dal canale sorgente,
sostituisce il tag affiliato e li pubblica sul canale di destinazione.

Gira ogni 10 minuti su GitHub Actions (gratis). Nessun server da gestire.
Le impostazioni si cambiano nel file config.json.
"""

import html
import json
import os
import re
import sys
from datetime import datetime, timezone
from urllib.parse import urlparse, urlencode, parse_qsl, urlunparse

import requests
from bs4 import BeautifulSoup, NavigableString, Tag

BASE = os.path.dirname(os.path.abspath(__file__))
CONFIG = json.load(open(os.path.join(BASE, "config.json"), encoding="utf-8"))
STATE_FILE = os.path.join(BASE, "state.json")

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
DRY_RUN = os.environ.get("DRY_RUN") == "1"

SOURCE = CONFIG["canale_sorgente"].lstrip("@")
DEST = "@" + CONFIG["canale_destinazione"].lstrip("@")
TAG = CONFIG["tag_affiliato"]
MAX_AGE_MIN = int(CONFIG.get("max_minuti_vecchiaia_post", 60))
ONLY_AMAZON = bool(CONFIG.get("solo_offerte_amazon", True))
BUTTON_TEXT = CONFIG.get("testo_pulsante", "🛒 Vai all'offerta")
SKIP_WORDS = [w.lower() for w in CONFIG.get("parole_da_escludere", [])]
REPLACE_TEXT = CONFIG.get("sostituzioni_testo", {})

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"}
ASIN_RE = re.compile(r"/(?:dp|gp/product|gp/aw/d|o/ASIN)/([A-Z0-9]{10})", re.I)
AMAZON_HOSTS = ("amazon.", "amzn.to", "amzn.eu", "a.co")


# ---------- stato (ultimo post già gestito) ----------

def load_state():
    try:
        return json.load(open(STATE_FILE, encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
        f.write("\n")


# ---------- link Amazon ----------

def is_amazon(url):
    host = (urlparse(url).hostname or "").lower()
    return any(h in host for h in AMAZON_HOSTS)


def resolve_short(url):
    """amzn.to / amzn.eu -> link completo (legge solo il redirect, non apre Amazon)."""
    try:
        for _ in range(3):
            r = requests.get(url, headers=UA, allow_redirects=False, timeout=10)
            loc = r.headers.get("Location")
            if not loc:
                break
            url = loc
            if "amazon." in (urlparse(url).hostname or ""):
                break
    except requests.RequestException:
        pass
    return url


def convert_amazon(url):
    """Restituisce il link pulito col TUO tag. None se non è un link Amazon."""
    if not is_amazon(url):
        return None
    host = (urlparse(url).hostname or "").lower()
    if "amazon." not in host:
        url = resolve_short(url)
    m = ASIN_RE.search(url)
    if m:
        return f"https://www.amazon.it/dp/{m.group(1).upper()}/?tag={TAG}"
    # link Amazon senza ASIN (es. pagina coupon/ricerca): sostituisco solo il tag
    p = urlparse(url)
    q = [(k, v) for k, v in parse_qsl(p.query) if k.lower() not in ("tag", "linkcode", "linkid", "ref_", "ascsubtag")]
    q.append(("tag", TAG))
    return urlunparse(p._replace(query=urlencode(q)))


# ---------- lettura canale sorgente ----------

def fetch_posts():
    r = requests.get(f"https://t.me/s/{SOURCE}", headers=UA, timeout=20)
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
    lp = msg.select_one("a.tgme_widget_message_link_preview")
    if lp and lp.get("href") and lp.select_one(".link_preview_image, .link_preview_right_image"):
        return lp["href"]
    for el in msg.select(".tgme_widget_message_photo_wrap, .link_preview_image, .link_preview_right_image"):
        m = re.search(r"url\(['\"]?([^'\")]+)", el.get("style", ""))
        if m:
            return m.group(1)
    return None


# ---------- conversione testo (HTML Telegram) ----------

KEEP = {"b": "b", "strong": "b", "i": "i", "em": "i", "u": "u", "s": "s",
        "del": "s", "code": "code", "pre": "pre", "blockquote": "blockquote"}


def to_tg_html(node, links):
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
            new = convert_amazon(href)
            if new:
                links.append(new)
                shown = new if text.strip().startswith("http") else html.escape(text, quote=False)
                out.append(f'<a href="{html.escape(new)}">{shown}</a>')
            elif "t.me/" in href and SOURCE.lower() in href.lower():
                # link interni del canale sorgente (es. #adv, hashtag): solo testo
                out.append(html.escape(text, quote=False))
            else:
                out.append(f'<a href="{html.escape(href)}">{to_tg_html(ch, links)}</a>')
        elif name in KEEP:
            inner = to_tg_html(ch, links)
            out.append(f"<{KEEP[name]}>{inner}</{KEEP[name]}>" if inner.strip() else inner)
        else:
            out.append(to_tg_html(ch, links))
    return "".join(out)


def build_post(msg):
    body = msg.select_one(".tgme_widget_message_text")
    if not body:
        return None
    links = []
    text = to_tg_html(body, links).strip()
    plain = body.get_text(" ").lower()
    if ONLY_AMAZON and not links:
        return None
    if any(w in plain for w in SKIP_WORDS):
        return None
    for old, new in REPLACE_TEXT.items():
        text = text.replace(old, new)
    text = re.sub(r"(?i)@?" + re.escape(SOURCE), "@" + DEST.lstrip("@"), text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return {"text": text, "image": find_image(msg), "link": links[0] if links else None}


# ---------- pubblicazione ----------

def tg(method, payload):
    r = requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/{method}", json=payload, timeout=20)
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"{method}: {data.get('description')}")
    return data


def publish(post):
    payload = {"chat_id": DEST, "text": post["text"], "parse_mode": "HTML"}
    if post["link"] and BUTTON_TEXT:
        payload["reply_markup"] = {"inline_keyboard": [[{"text": BUTTON_TEXT, "url": post["link"]}]]}
    if post["image"]:
        payload["link_preview_options"] = {"url": post["image"], "prefer_large_media": True,
                                           "show_above_text": True}
    else:
        payload["link_preview_options"] = {"is_disabled": True}
    if DRY_RUN:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    try:
        tg("sendMessage", payload)
    except RuntimeError as e:
        # piano B: senza anteprima immagine
        print("Riprovo senza immagine:", e)
        payload["link_preview_options"] = {"is_disabled": True}
        try:
            tg("sendMessage", payload)
        except RuntimeError as e2:
            # piano C: testo semplice se la formattazione dà problemi
            print("Riprovo senza formattazione:", e2)
            payload.pop("parse_mode")
            payload["text"] = BeautifulSoup(post["text"], "html.parser").get_text()
            tg("sendMessage", payload)


# ---------- main ----------

def main():
    if not BOT_TOKEN and not DRY_RUN:
        sys.exit("Manca BOT_TOKEN (va inserito nei Secrets di GitHub).")
    state = load_state()
    posts = fetch_posts()
    if not posts:
        print("Nessun post letto dal canale sorgente.")
        return
    last = state.get("ultimo_post")
    if last is None:
        # primo avvio: segno il punto di partenza senza pubblicare l'arretrato
        state["ultimo_post"] = posts[-1]["id"]
        save_state(state)
        print(f"Primo avvio: parto dal post {posts[-1]['id']}, pubblico solo i nuovi.")
        return

    now = datetime.now(timezone.utc)
    pubblicati = 0
    for p in posts:
        if p["id"] <= last:
            continue
        state["ultimo_post"] = p["id"]
        if p["when"] and (now - p["when"]).total_seconds() > MAX_AGE_MIN * 60:
            print(f"#{p['id']} troppo vecchio, salto.")
            continue
        post = build_post(p["node"])
        if not post:
            print(f"#{p['id']} non Amazon o escluso, salto.")
            continue
        try:
            publish(post)
            pubblicati += 1
            print(f"#{p['id']} pubblicato.")
        except Exception as e:  # un post difettoso non blocca gli altri
            print(f"#{p['id']} errore: {e}")
    save_state(state)
    print(f"Fatto. Pubblicati: {pubblicati}.")


if __name__ == "__main__":
    main()
