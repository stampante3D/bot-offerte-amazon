# Bot offerte Amazon → @amazon_fotografia

Ogni 10 minuti legge i nuovi post di @occasionifotografiche_tech, cambia il tag affiliato in `iliuks-21` e li pubblica su @amazon_fotografia.

## Attivazione (una volta sola)

1. **Crea il bot**: su Telegram apri @BotFather → `/newbot` → scegli nome e username (deve finire in "bot"). Copia il **token** che ti dà.
2. **Rendilo admin del canale**: @amazon_fotografia → Amministratori → Aggiungi amministratore → cerca il tuo bot → lascia attivo "Pubblica messaggi".
3. **GitHub** (gratis, account su github.com):
   - Nuovo repository **pubblico** (i minuti di esecuzione sono illimitati solo per i pubblici; il token resta comunque segreto).
   - Carica tutti i file di questa cartella, compresa `.github/workflows/offerte.yml`.
   - Settings → Secrets and variables → Actions → New repository secret → nome `BOT_TOKEN`, valore = il token di BotFather.
   - Scheda Actions → abilita i workflow → "Pubblica offerte" → **Run workflow**.

Il primo avvio segna solo il punto di partenza (non pubblica l'arretrato). Da lì in poi pubblica le offerte nuove.

## Impostazioni (file config.json)

- `solo_offerte_amazon`: true = scarta AliExpress e altri store.
- `max_minuti_vecchiaia_post`: post più vecchi di così non vengono pubblicati (prezzi a rischio).
- `testo_pulsante`: testo del pulsante sotto il post ("" per toglierlo).
- `parole_da_escludere`: es. `["iphone", "cover"]` per saltare quei post.
- `sostituzioni_testo`: es. `{"Link affiliato": "Link sponsorizzato"}`.

## Mettere in pausa

Scheda Actions → "Pubblica offerte" → menu "…" → Disable workflow.
