# ping-ebay-lotti

Bot che controlla **lotti e carte singole Pokémon e Yu-Gi-Oh!** su eBay (lotti da Italia e USA; singole da
Italia, Germania, Francia, Spagna e Giappone), stima quanto valgono rivendendo le carte su Cardmarket e manda su **Telegram** solo gli annunci
con un utile netto stimato interessante. Solo carte **italiane, inglesi, giapponesi, coreane e cinesi**. Progetto separato da `ping-carte` e `ping-pokemon`:
repository, bot Telegram e secret propri.

> La stima si basa **solo sul titolo**. È un filtro per trovare i lotti da guardare, non una perizia:
> apri sempre l'inserzione e guarda le foto prima di comprare.

## Provarlo subito, senza chiavi eBay

**Actions → Prova un titolo → Run workflow**: incolla il titolo di un annuncio (eBay, Vinted, Subito…),
prezzo e spedizione. Nel log del passo *Valuta* trovi la stima e il messaggio che arriverebbe su
Telegram. Con l'opzione *invia* (e i secret Telegram impostati) il messaggio arriva davvero.

Da computer: `pip install -r requirements.txt` e poi

```bash
python -m lotti analyze "Lotto 500 carte pokemon con 20 ex e 10 full art" --price 30 --shipping 5 --show-message
```

## Come ragiona

Per ogni inserzione nella categoria eBay "GCC: lotti misti" (183455):

1. **Legge il titolo** (italiano, inglese, tedesco, francese, spagnolo):
   - quante carte ci sono (`Lotto 500 carte`, `Konvolut 200x Karten`, `Lot of 50 cards`, `200+ card lot`);
   - le carte di valore con la quantità (`20 ex`, `3x Ghost Rare`, `10 full art`, `solo EX` = tutte ex);
   - i **nomi di carte specifiche** con il prezzo Cardmarket:
     - Pokémon: dai prezzi che `ping-pokemon` scarica ogni giorno (solo nomi "premium": ex, GX, V, VMAX,
       VSTAR…), 25° percentile tra le versioni, cioè vicino alla versione economica;
     - Yu-Gi-Oh!: da **YGOPRODeck**, nomi inglesi e italiani, prezzo della versione più economica;
     - se il titolo dice anche la rarità ("Umbreon VMAX alt art"), la carta vale almeno quanto quella rarità;
   - i segnali di rischio: falsi/proxy/orica/gold metal, codici digitali, accessori vuoti, mystery box,
     "fino a…", carte rovinate, lingua (giapponese ×0,75, coreano ×0,5, cinese ×0,4), lotti con altri
     giochi, prodotti sigillati (non valutabili dal titolo, scartati).
2. **Stima il valore**: carte di valore × valore unitario + carte restanti × valore "bulk"
   (0,02 € Pokémon moderni, 0,25 € Pokémon WOTC/vintage, 0,01 € Yu-Gi-Oh!, 0,08 € Yu-Gi-Oh! vintage).
   Valori prudenti, modificabili in `config.yaml`.
3. **Utile netto** = valore × (1 − 5% commissione Cardmarket) − prezzo − spedizione.
4. **Affidabilità** (alta / media / bassa): scende se manca il numero di carte, se le rarità non hanno
   quantità, se il titolo è pieno di parole chiave, se è un'asta, se la spedizione non è indicata, se il
   venditore ha pochi feedback, se il valore viene quasi tutto da nomi di carte.
5. **Notifica** se utile ≥ 15 €, valore/costo ≥ 1,6 e affidabilità almeno media. Ogni lotto arriva una
   volta; se il prezzo scende del 15% arriva un avviso "Ribasso".

Esempio:

```
🟢 Occasione Pokémon · eBay.it · Compralo Subito
Collezione 1500 carte pokemon con 40 ex 15 full art 5 alt art
💶 90,00 € + sped. 5,00 € = 95,00 €
📈 Valore stimato 228,80 € → utile netto ≈ 122,36 € (×2,4)
🎯 Affidabilità stima: alta
🃏 1.500 carte · 5× Alt Art (100,00 €) · 15× Full Art (60,00 €) · 40× EX/ex (40,00 €) · 1.440 comuni (28,80 €)
⭐ Venditore 99,8% (1.234) · spedisce da IT
🔗 Apri su eBay
```

## Carte singole

Cerca anche nella categoria eBay "GCC: carte singole" (183454), solo annunci da almeno 10 €.

- **Pokémon**: la carta si riconosce da **nome + numero di collezione** ("Charizard ex 199/165").
  Il riferimento è il prezzo minimo Cardmarket di quella stampa, dall'elenco carte di `ping-pokemon`
  (rarità Double Rare e superiori, set inglesi e giapponesi). Le carte giapponesi si valutano solo con il prezzo di una stampa
  giapponese: la numerazione è diversa da quella inglese. Carte coreane e cinesi: prezzo inglese
  o giapponese × 0,5 / × 0,4.
- **Yu-Gi-Oh!**: la carta si riconosce dal **codice di stampa** ("MACR-EN036"). Il riferimento è il
  prezzo YGOPRODeck di quella stampa (TCGplayer, in dollari) × 0,92 per l'euro × 0,75 per prudenza,
  con affidabilità "media". **Solo stampe inglesi**: per le edizioni italiane, europee e asiatiche dei
  vecchi set il prezzo americano è completamente diverso (es. RP01-IT, TP8-IT valutate centinaia di euro),
  quindi non vengono valutate. I lotti Yu-Gi-Oh! di tutte le lingue ammesse restano valutati.
- Valore = riferimento × 0,9 (condizione incerta). Notifica se utile ≥ 10 € e valore/costo ≥ 1,5.
- Non vengono valutate le carte **gradate** (PSA, BGS, CGC…) né quelle che non si riconoscono con certezza.

## Dove cerca i lotti

Solo due casi (`only: lots` in `marketplaces`):

- **in Italia, spediti in Italia** (eBay.it);
- **negli USA, spediti negli USA** (eBay.com). Per rivenderli su Cardmarket vanno portati in Italia, quindi al
  costo si aggiungono inoltro (stima: 20 € + 2 € ogni 100 carte, `import.forwarding.US`) e importazione
  (vedi sotto). Il messaggio lo segnala con 📦.
  In oltre metà di questi annunci eBay non comunica il costo della spedizione interna (dipende dall'indirizzo):
  il bot conta 5 € + 1 € ogni 100 carte e lo scrive nel messaggio ("non indicata, stimo …").

Un lotto di un altro Paese trovato fra le carte singole viene scartato ("fuori dai Paesi scelti").

## Singole dai venditori giapponesi

Oltre ai quattro siti europei il bot cerca le singole su eBay.com fra gli oggetti **che si trovano in Giappone**,
sia spediti in Italia sia **spediti solo in Giappone** (`item_country: JP` in `marketplaces`). Usa le stesse chiavi eBay.

- **Cambio**: dollari convertiti con il cambio BCE del giorno + 3% di ricarico (`fx` in `config.yaml`).
- **Importazione**: al costo si aggiungono 3 € di dazio, 2 € di tariffa UE e IVA 22% su prezzo,
  spedizione e diritti. Sopra 150 € di merce il dazio fisso è sostituito da una stima (3% + 15 € di
  pratica del corriere). Nel messaggio la voce è `+ import ≈ …`. Valori nella sezione `import`.
- **Spediti solo in Giappone**: per comprarli serve un servizio di inoltro con un indirizzo giapponese.
  Il bot aggiunge una stima (20 € + 2 € ogni 100 carte, anche questi con IVA) e il messaggio lo segnala con 📦.
  Controlla le tariffe del servizio che usi e correggi `import.forwarding.JP`. Per non vederli:
  `include_domestic_only: false`.
- Se la spedizione non è indicata si contano 15 € (5 € + 1 € ogni 100 carte se spedisce solo in Giappone), e l'affidabilità scende.
- I costi d'importazione valgono per ogni oggetto in Giappone o negli USA, anche se trovato su eBay.it, .de, .fr o .es.
  Per altri Paesi fuori UE (es. `GB`) **non** vengono aggiunti: per farlo, mettili in `import.countries`.
- Se eBay ha già incluso l'IVA nel prezzo mostrato, il bot la conta due volte: l'utile reale è più alto.
- Le singole **Yu-Gi-Oh! giapponesi** restano escluse (vedi sopra).

Esempio: 60 € + 10 € di spedizione → 5 € di diritti + 16,50 € di IVA → costo **91,50 €**.

## Lingue

Restano solo gli annunci di carte **italiane, inglesi, giapponesi, coreane e cinesi**
(`languages.allowed` in `config.yaml`). Se il titolo dichiara un'altra lingua (deutsch, français,
español…) l'annuncio viene scartato. Se non dice la lingua, la si deduce dal Paese del venditore: un
venditore tedesco che non scrive nulla ha probabilmente carte tedesche, quindi viene scartato; uno
italiano, americano o giapponese resta.

## Installazione

1. **Repository**: pubblico (i minuti di GitHub Actions sono gratis e illimitati; nel codice non ci sono
   segreti e lo stato contiene solo impronte anonime degli annunci).
2. **Chiavi eBay** (gratuite): registrati su <https://developer.ebay.com> (approvazione in circa un
   giorno lavorativo), poi **Application Keys** → keyset **Production**: *App ID* → `EBAY_CLIENT_ID`,
   *Cert ID* → `EBAY_CLIENT_SECRET`. Per attivare il keyset: **Alerts & Notifications** → Production →
   **Marketplace Account Deletion** → esenzione, motivo *I do not persist eBay data* (vero: il bot salva
   solo un'impronta anonima dell'id annuncio).
3. **Bot Telegram**: @BotFather → `/newbot` → token. Scrivi un messaggio al bot, apri
   `https://api.telegram.org/bot<TOKEN>/getUpdates` e copia `"chat":{"id": …}`.
4. **Secret** (Settings → Secrets and variables → Actions):

   | Secret | Obbligatorio | Contenuto |
   |---|---|---|
   | `EBAY_CLIENT_ID` | sì | App ID eBay |
   | `EBAY_CLIENT_SECRET` | sì | Cert ID eBay |
   | `TELEGRAM_BOT_TOKEN` | sì | token di @BotFather |
   | `TELEGRAM_CHAT_ID` | sì | chat predefinita |
   | `TELEGRAM_CHAT_ID_POKEMON` / `_YUGIOH` | no | chat separate per gioco |
   | `DELIVERY_POSTAL_CODE` | no | il tuo CAP, per spedizioni più precise |

5. **Verifica**: Actions → **Verifica configurazione** → Run workflow. Controlla chiavi, siti, Telegram
   e fa un giro a secco. L'ultima riga deve dire `Esito: tutto OK`.
6. **Avvio automatico**: il workflow **Lotti eBay** parte ogni 30 minuti; per non dipendere dal
   pianificatore di GitHub aggiungi un job su cron-job.org (POST a
   `https://api.github.com/repos/<utente>/ping-ebay-lotti/actions/workflows/lotti.yml/dispatches`,
   corpo `{"ref":"main"}`, header `Authorization: Bearer <token>` con permesso Actions: Read and write).

## Regolazioni (`config.yaml`)

| Vuoi… | Cambia |
|---|---|
| meno messaggi, solo affari grossi | `min_profit_eur: 30`, `min_ratio: 2` |
| più messaggi | `min_profit_eur: 10`, `min_ratio: 1.4`, `min_confidence: 0.4` |
| niente venditori giapponesi | togli la voce `EBAY_US` con `item_country: JP` in `marketplaces` |
| niente lotti americani | togli la voce `EBAY_US` con `item_country: US` in `marketplaces` |
| solo l'Italia | lascia solo le voci `EBAY_IT` in `marketplaces` |
| ignorare un venditore | `exclude_sellers: ["nome"]` |
| scartare certe parole | `exclude_words: ["energie", "deck"]` |
| dare valore a un nome | `extra_keywords: { "charizard": 8 }` |
| cambiare un valore | `values.pokemon.hits.ex: 1.5` |
| solo un gioco | `games.yugioh.enabled: false` |
| niente carte singole | `singles.enabled: false` |
| singole da almeno 20 € | `singles.min_price_eur: 20` |
| anche carte tedesche | aggiungi `german` a `languages.allowed` |
| niente aste | `search.auctions.enabled: false` |

## Limiti

- **API eBay**: 5.000 chiamate al giorno; un giro ne usa 32, cioè 1.536 al giorno ogni 30
  minuti e 3.072 ogni 15.
  Se la Browse API non è abilitata per il tuo keyset eBay risponde 403: la Verifica lo dice e il bot avvisa su Telegram al massimo ogni 6 ore.
- **Solo il titolo**: descrizioni e foto non vengono lette. Un lotto ottimo con titolo generico non viene
  segnalato.
- **Prezzi**: aggiornati una volta al giorno; se le fonti non rispondono si usa l'ultima copia salvata.
- **Aste**: il prezzo mostrato è quello attuale e salirà; solo aste che chiudono entro 12 ore.

## Struttura

```
lotti/
  __main__.py   comandi: run, check, analyze, refresh
  main.py       giro completo (ricerca → valutazione → notifica)
  ebay.py       eBay Browse API (token, ricerca, conversione annunci)
  parser.py     lettura del titolo
  rules.py      parole chiave in 5 lingue
  matcher.py    nomi di carte nel titolo
  valuation.py  valore, utile, affidabilità, esclusioni
  notify.py     messaggi Telegram
  state.py      annunci già notificati (impronte anonime)
  refdata/      prezzi di riferimento con copia in cache
tests/          test automatici (python -m pytest)
```
