<p align="center">
  <img src="https://raw.githubusercontent.com/giorgioparri/electr-it-ha/HEAD/images/logo.png" alt="electrITHA" width="320">
</p>

<p align="right"><a href="https://github.com/giorgioparri/electr-it-ha/blob/HEAD/README.md">🇬🇧 Read in English</a></p>

# electrITHA — Integrazione personalizzata per Home Assistant

[![hacs_badge](https://img.shields.io/badge/HACS-Default-orange.svg)](https://github.com/hacs/integration)
[![GitHub Release](https://img.shields.io/github/release/giorgioparri/electr-it-ha.svg)](https://github.com/giorgioparri/electr-it-ha/releases)
[![Validate](https://github.com/giorgioparri/electr-it-ha/actions/workflows/validate.yml/badge.svg)](https://github.com/giorgioparri/electr-it-ha/actions/workflows/validate.yml)
[![License](https://img.shields.io/github/license/giorgioparri/electr-it-ha)](https://github.com/giorgioparri/electr-it-ha/blob/HEAD/LICENSE)

[![Apri la tua istanza di Home Assistant e apri un repository nell'Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=giorgioparri&repository=electr-it-ha&category=integration)

Un'integrazione per [Home Assistant](https://www.home-assistant.io/) che ti dice quanto ti sta costando l'elettricità che prelevi dalla rete, quasi in tempo reale, applicando le regole di un **contratto di fornitura domestico italiano** alle letture dei tuoi contatori: prezzo dell'energia (indicizzato al PUN, fisso o regolato), perdite di rete, dispacciamento, trasporto, oneri di sistema, accise e IVA.

> **Perché esiste:** il PUN è solo una parte di quello che costa un kWh. Nelle bollette su cui questa integrazione è verificata valeva tra un terzo e poco più della metà del totale; il resto è trasporto, oneri di sistema, dispacciamento, accise e IVA, ciascuno con la sua regola. Questa integrazione le applica tutte, come fa il tuo venditore, ed è controllata su bollette vere.

---

## ⚠️ Note importanti

- **Durante il mese i valori sono stime.** La maggior parte dei contratti indicizzati fattura la *media mensile* del PUN per fascia, che è definitiva solo a mese concluso. Ogni valore stimato ha l'attributo `estimated`.
- **I valori regolati sono inclusi per il 2026, e scaricati dopo.** Trasporto, oneri di sistema, prezzi del servizio di tutela e imposte di ogni trimestre del 2026 sono inclusi, come pubblicati da ARERA. I trimestri successivi vengono scaricati una volta al giorno: dalle tabelle ARERA della maggior tutela, pubblicate negli ultimi giorni del trimestre precedente, che contengono tutto tranne le imposte, e dai parametri pubblicati dal Portale Offerte, che aggiungono accise e IVA. Finché i valori di un trimestre non escono, valgono gli ultimi noti e le cifre sono segnate `estimated`. Vedi [Come viene calcolato il costo](#come-viene-calcolato-il-costo).
- **Solo clienti domestici in bassa tensione.** Residenti e non residenti, qualsiasi potenza impegnata.
- **Non ancora applicati:** sconti, energia verde opzionale, prezzi validi per un periodo, scaglioni di consumo, fasce Peak/Off-Peak.
- La **franchigia delle accise** per i residenti fino a 3 kW segue la legge (primi 150 kWh al mese esenti, ridotti oltre la soglia) ma non è ancora stata verificata su una bolletta con il dettaglio.
- **Il PUN si può scaricare dal GME con il tuo account.** Le API ufficiali del GME sono gratuite ma personali: ogni utente si registra e riceve le sue credenziali, che non vanno condivise. Senza account puoi prendere il PUN da qualsiasi entità che hai già, oppure scriverlo a mano.
- **Il contratto si trova con il codice offerta della bolletta**, tra le offerte pubblicate sul Portale Offerte di ARERA, oppure scegliendo l'offerta dall'elenco dei venditori. Il Portale non dice tutto quello che dice una bolletta: confronta sempre il risultato con la tua. Vedi [Trovare il contratto con il codice offerta](#trovare-il-contratto-con-il-codice-offerta) e [Scegliere l'offerta dall'elenco](#scegliere-lofferta-dallelenco). Se non c'è, può scriverlo un'AI a partire dalla bolletta: vedi [Scrivere il contratto con un'AI](#scrivere-il-contratto-con-unai).
- **Dispacciamento, capacity market e CDispD vengono scaricati per te**, senza account: Terna pubblica i primi due ogni trimestre, ARERA il CDispD ogni mese. Vedi [Valori di mercato](#valori-di-mercato).
- Progetto non ufficiale, non affiliato ad ARERA, GME, Acquirente Unico, Terna né ad alcun venditore.

---

## Funzioni

- **Prezzo del prossimo kWh**, IVA inclusa, per la fascia in vigore: pronto per la plancia Energia
- **Costo del mese in corso** e **costo del mese precedente**, calcolati come una bolletta: una riga per ogni componente, ciascuna arrotondata al centesimo, IVA riga per riga
- **Costo fisso giornaliero**: quanto costa la fornitura senza consumi
- **Fasce F1 / F2 / F3** con le festività nazionali italiane, ed energia prelevata nel mese divisa per fascia
- **Uno o più contatori**: gli incrementi di più sensori di energia cumulativi vengono sommati (forniture trifase, più punti di misura)
- **PUN dal GME**: con un account GME la media mensile del PUN per fascia viene scaricata dalle API ufficiali, una volta per tutte le forniture, di solito una volta al giorno
- **Dispacciamento, capacity market e CDispD** come li pubblicano Terna e ARERA, scaricati una volta al giorno senza account; l'ultima copia resta nel tuo Home Assistant
- **Valori ufficiali**: i valori regolati e di mercato in vigore oggi, su cinque dispositivi raggruppati come le sezioni della bolletta, con la fonte, il periodo e il valore precedente; solo da vedere
- **Bollette conservate**: due anni di default, fino a dieci, ogni mese con il contratto con cui è stato fatturato, i valori di mercato usati e tutte le righe della bolletta; l'azione `get_bills` le restituisce
- **Qualsiasi contratto** che rientri nel modello, trovato con il codice offerta stampato in bolletta, scelto dall'elenco delle offerte del Portale Offerte oppure incollato in JSON, e validato subito; riconfigurabile in ogni momento senza perdere i contatori del mese
- Italiano e inglese

## Sensori

Ogni fornitura configurata è un dispositivo con otto sensori, più dodici disattivati di default.

| Sensore | Cosa mostra | Unità |
|---|---|---|
| Prezzo del prossimo kWh | Costo di un kWh in più adesso, IVA inclusa. Attributi: fascia, vendita, rete, oneri di sistema, accise, IVA | EUR/kWh |
| Costo fisso giornaliero | Quote fisse e di potenza di oggi, IVA inclusa | EUR/d |
| Costo del mese in corso | La bolletta dal primo del mese a ora. Attributi: imponibile, IVA, subtotali per sezione, il contratto (`supplier`, `offer_name`, `offer_code`), i valori di mercato usati (`market`) e le righe della bolletta (`lines`) | EUR |
| Costo del mese precedente | La bolletta del mese concluso, calcolata al cambio di mese. Attributi: imponibile, IVA, subtotali per sezione, kWh per fascia, il contratto, i valori di mercato usati (`market`) e le righe della bolletta (`lines`), così come erano quando il mese è stato fatturato. Mentre aspetta i valori di mercato di quel mese, l'attributo `waiting_for_market` è `true` | EUR |
| Bolletta in corso | La bolletta del periodo di fatturazione in corso, fino a ora: il mese in corso, più il mese precedente quando la fornitura è bimestrale e siamo nel secondo mese della coppia. Attributi: `billing`, mesi del periodo (`months`), imponibile, IVA, subtotali per sezione, codici dei contratti dei suoi mesi (`offer_codes`); `missing` indica un mese non ancora fatturato | EUR |
| Ultima bolletta | La bolletta del periodo precedente, quando tutti i suoi mesi sono fatturati. Stessi attributi | EUR |
| Energia prelevata nel mese | kWh prelevati nel mese. Attributi: kWh in F1, F2, F3 | kWh |
| Fascia oraria | La fascia in vigore: F1, F2 o F3 | — |

Quando un valore non è calcolabile lo stato è sconosciuto e l'attributo `problems` dice che cosa manca.

Ogni riga della bolletta ha il suo `code`, la sezione (`category`), `start` ed `end`, quantità (`quantity`) e unità (`unit`), prezzo unitario (`unit_price`), importo (`amount`) e IVA (`vat`). Gli attributi `lines` e `market` si vedono sull'entità ma non vengono scritti nel database di Home Assistant, che altrimenti ne salverebbe una copia nuova ogni minuto: le bollette le conserva l'integrazione (vedi [Bollette conservate](#bollette-conservate)). I mesi fatturati prima della v0.5.0 non hanno contratto, valori di mercato né righe.

Gli attributi non entrano nelle statistiche a lungo termine di Home Assistant, quindi le voci della bolletta sono anche sensori a sé, per i grafici e la scheda statistiche. Sono dodici, disattivati di default: attiva quelli che ti servono dalla pagina del dispositivo. Per il mese in corso e per il mese precedente: vendita energia, quota fissa di vendita, trasporto e contatore, oneri di sistema, accise e IVA. Per ogni mese la loro somma è il totale della bolletta. *Costo del mese in corso*, *Costo del mese precedente* e questi dodici sono totali che ripartono a ogni mese, così le statistiche tengono un valore per mese.

Dopo l'aggiornamento dalla v0.1.0 le voci ci sono dal primo mese che si chiude; l'ultimo mese fatturato dalla v0.1.0 ha solo il totale, e i suoi sensori per voce restano sconosciuti fino al prossimo cambio di mese.

L'account GME è un dispositivo con dieci sensori: il PUN medio di F0 (monorario), F1, F2, F3 e F23, del mese in corso e del mese precedente, in EUR/kWh. Gli attributi dicono a quale mese (`month`) si riferisce il valore, quante ore copre (`hours`) su quelle del mese (`expected_hours`) e se è definitivo (`complete`). Nei primi giorni del mese una fascia può non avere ancora ore (di domenica non c'è F1): finché non ne ha, il sensore del mese in corso mostra il valore del mese precedente, e l'attributo `month` lo indica.

I valori ufficiali sono cinque dispositivi, uno per sezione della bolletta, con i valori in vigore oggi: gli stessi che usa il calcolatore, presi dalla tabella interna, dal file del Portale Offerte o dai valori pubblicati da Terna e ARERA. Servono solo a mostrarli: ogni fornitura calcola il costo con i valori che il suo contratto richiede, che tu li aggiunga o no, e anche se poi ne disattivi alcuni sensori.

| Dispositivo | Sensori | Unità |
|---|---|---|
| Spesa per la materia energia | Dispacciamento, Capacity market, CDispD, DispBT | EUR/kWh; DispBT in EUR/y |
| Servizio di tutela | Prezzo energia PE (monorario, F1, F23), Prezzo dispacciamento PD, Prezzo perequazione PPE, Prezzo commercializzazione PCV: tutti disattivati di default | EUR/kWh; PCV in EUR/y |
| Spesa per il trasporto e la gestione del contatore | Quota fissa (σ1), Quota potenza (σ2), Quota energia (σ3); UC3, UC6 energia e UC6 potenza, disattivati di default | EUR/y, EUR/kW/y, EUR/kWh |
| Spesa per oneri di sistema | ASOS, ARIM; ASOS quota fissa non residenti, disattivato di default | EUR/kWh; quota fissa in EUR/y |
| Imposte | Accisa, Aliquota IVA | EUR/kWh, % |

I sensori disattivati di default riguardano poche forniture o cambiano poco: se ti servono, attivali dalla pagina del dispositivo. Ogni sensore ha gli stessi attributi:

- `valid_from` e `valid_to`: il periodo del valore;
- `source`: da dove viene il valore, cioè la pubblicazione ARERA della tabella interna, il foglio delle tabelle ARERA della maggior tutela e il file da cui è stato letto, il file del Portale Offerte del giorno in cui è stato letto, oppure il documento di Terna o di ARERA;
- `estimated`: `true` quando quel periodo è finito e il valore sostituisce uno non ancora pubblicato, come succede sempre al CDispD del mese in corso;
- `previous_value`, `previous_valid_from` e `previous_valid_to`: il periodo precedente, anche quando il valore è lo stesso.

I valori dei periodi passati sono nelle statistiche a lungo termine. I sensori si aggiornano a mezzanotte e quando cambia un file scaricato. Le perdite di rete non ci sono: valgono sempre il 10%, e il coefficiente fa parte del contratto.

## Bollette conservate

Ogni fornitura conserva le bollette dei mesi conclusi: due anni di default, da uno a dieci, come indicato in **Mesi di bollette da conservare** nella schermata della fornitura. Ogni mese conserva come è stato fatturato, così come calcolato alla chiusura e mai ricalcolato: il contratto, i consumi per fascia, totali e sezioni, i valori di mercato usati, tutte le righe ed eventuali avvisi. Abbassando il numero, i mesi più vecchi vengono cancellati subito.

L'azione **`electr_it_ha.get_bills`** li restituisce dal più vecchio, seguiti dal mese in corso fino a ora. Chiamala da **Strumenti per sviluppatori → Azioni**, oppure da uno script che ne chiede la risposta:

```yaml
action: electr_it_ha.get_bills
data:
  device_id: <il dispositivo della fornitura>
  from: "2026-01-01"
  to: "2026-12-31"
```

`from` e `to` accettano un giorno qualsiasi del mese e si possono omettere. La risposta contiene la fornitura (`supply`, il nome della voce) e le sue bollette (`bills`), ciascuna con `month`, `status` (`billed`, `failed` o `running`), `problem`, `supplier`, `offer_name`, `offer_code`, `energy` (kWh in totale e per fascia), `taxable`, `vat`, `total`, `sections`, `market`, `lines` e `warnings`. Gli importi sono in EUR, i valori di mercato in EUR/kWh. Quello che un mese non conosce è `null`: contratto, valori di mercato e righe di un mese fatturato prima della v0.5.0, il dettaglio di un mese che non si è potuto fatturare. L'azione legge soltanto.

L'account GME conserva la media del PUN di ogni fascia, mese per mese, per i due anni prima del mese in corso, qualunque siano le fasce del tuo contratto: servono a un futuro confronto con altre offerte, e non sono mostrate come sensori.

---

## Installazione

### Dal Marketplace (Home Assistant 2026.11 o successivo)

Da Home Assistant 2026.11 HACS è integrato, come Marketplace.

1. Apri **Impostazioni → Marketplace**, cerca **electrITHA** e apri la sua pagina, oppure premi il pulsante **Apri la tua istanza di Home Assistant** qui sopra
2. Scegli **Installa**. Se Home Assistant deve essere riavviato, lo dice una riparazione.

### Con HACS (Home Assistant da 2026.8 a 2026.10)

1. In HACS cerca **electrITHA** e scaricalo
2. Riavvia Home Assistant

Se la ricerca non lo trova, aggiungi il repository a mano: nel Marketplace scegli **Aggiungi da link** e incolla `https://github.com/giorgioparri/electr-it-ha`; in HACS apri il menu, scegli **Repository personalizzati** e aggiungi lo stesso indirizzo con tipo **Integrazione**.

### Manuale

1. Scarica `electr_it_ha.zip` dall'ultima [release](https://github.com/giorgioparri/electr-it-ha/releases/latest)
2. Estrailo in `/config/custom_components/electr_it_ha/`
3. Riavvia Home Assistant

Richiede Home Assistant 2026.8.0 o successivo.

---

## Configurazione

**Impostazioni → Dispositivi e servizi → Aggiungi integrazione → electrITHA.** La prima volta scegli cosa aggiungere: una fornitura, l'account GME o i valori ufficiali. Quando l'account GME e i valori ufficiali esistono, l'integrazione passa direttamente a una nuova fornitura. I valori ufficiali hanno una sola schermata di conferma e non hanno nulla da riconfigurare.

Una fornitura richiede tre schermate:

1. **Contratto di fornitura**: cerca il codice offerta stampato in bolletta (vedi [Trovare il contratto con il codice offerta](#trovare-il-contratto-con-il-codice-offerta)), scegli l'offerta dall'elenco (vedi [Scegliere l'offerta dall'elenco](#scegliere-lofferta-dallelenco)), oppure incolla il contratto in JSON (vedi [Il contratto](#il-contratto), e [Scrivere il contratto con un'AI](#scrivere-il-contratto-con-unai) per ricavarlo dalla bolletta). In entrambi i casi vedi il JSON prima di andare avanti: viene validato subito e ogni problema è elencato.
2. **Fornitura e contatori**: se sei residente, la potenza impegnata in kW, e uno o più sensori di energia cumulativi che misurano il prelievo dalla rete (kWh, Wh o MWh). La residenza è un dato della fornitura, non dell'offerta: prendila dalla bolletta. Decide la franchigia delle accise, che hanno solo i residenti fino a 3 kW (primi 150 kWh al mese esenti, meno oltre la soglia), e la quota fissa ASOS degli oneri di sistema, che pagano solo i non residenti. Se l'offerta trovata con il codice è riservata ai residenti o ai non residenti e la fornitura è dell'altro tipo, la schermata avvisa una volta: controlla la bolletta e invia di nuovo per proseguire. **Fatturazione** dice ogni quanto fattura il venditore e, se bimestrale, quali mesi stanno insieme (gennaio–febbraio o febbraio–marzo): guarda il periodo in bolletta. Decide solo *Bolletta in corso* e *Ultima bolletta*; i sensori mensili restano mensili. Le forniture configurate prima della v0.2.0 sono mensili finché non scegli altro con Riconfigura. **Mesi di bollette da conservare** dice quanti mesi di bollette conserva la fornitura (vedi [Bollette conservate](#bollette-conservate)). Finché i valori ufficiali mancano, una casella attiva di default li aggiunge insieme alla fornitura: non cambiano il suo costo.
3. **Valori di mercato**: solo quelli da cui dipende il prezzo del tuo contratto. Per ciascuno scegli un'entità oppure scrivi un valore fisso in €/kWh. Un'entità può essere in €/kWh o in €/MWh. Se hai aggiunto l'account GME, i suoi sensori del PUN sono già indicati. Dispacciamento, capacity market e CDispD si possono lasciare vuoti: si usano i valori pubblicati. La schermata viene saltata se il contratto non ne richiede.

Per cambiare qualcosa in seguito usa **Riconfigura** sulla voce dell'integrazione. Si apre un menu:

- **Correggi il contratto in vigore**: le stesse tre schermate, con i valori attuali. Una correzione vale per tutto il periodo di quel contratto, compreso il mese ancora in attesa dei suoi valori quando gli appartiene.
- **Fornitura e contatori**: la sola schermata della fornitura: residenza, potenza, fatturazione, mesi di bollette da conservare, contatori.
- **Programma un cambio di contratto**: vedi [Cambiare contratto](#cambiare-contratto).
- **Modifica il cambio programmato** e **Annulla il cambio programmato**, quando ce n'è uno.

### Cambiare contratto

Quando cambi venditore, o il tuo venditore ti passa a un'altra offerta, prepara il cambio prima che avvenga: scegli **Programma un cambio di contratto**, il mese da cui decorre, il nuovo contratto, come viene fatturato e i suoi valori di mercato. Fino ad allora il costo è calcolato con il contratto in vigore, dal primo giorno di quel mese con quello nuovo, senza fare altro. Un cambio di venditore decorre sempre dal primo del mese.

- Il nuovo contratto si trova negli stessi tre modi: con il codice offerta, dall'elenco, dove compaiono solo le offerte in vendita, oppure incollato in JSON.
- Il primo mese che puoi scegliere è quello ancora in attesa dei suoi valori, se c'è, altrimenti il mese in corso: un cambio dimenticato può ancora partire da lì. Un mese già fatturato non viene mai rifatturato.
- Ogni mese è fatturato con il contratto in vigore in quel mese: il mese concluso resta con il vecchio contratto mentre aspetta i suoi valori.
- Il cambio chiude il periodo di fatturazione del vecchio contratto: *Ultima bolletta* contiene gli ultimi mesi del vecchio contratto, *Bolletta in corso* parte con quello nuovo.
- Un cambio alla volta: per sostituirlo, modificalo. Quando inizia il suo mese, diventa il contratto in vigore.

### L'account GME

1. Registrati alle API del GME su [https://api.mercatoelettrico.org/users/RegistrationForm/RegistrationRequest](https://api.mercatoelettrico.org/users/RegistrationForm/RegistrationRequest) e segui le istruzioni del GME per accettare le condizioni d'uso. Serve firmare un documento e rimandarlo al GME; vedi la nota sotto se la firma viene respinta. Il GME ti invia poi via email nome utente e una password temporanea.
2. La password temporanea non si può usare così com'è: cambiala prima sul portale del GME dedicato, [https://api.mercatoelettrico.org/users/](https://api.mercatoelettrico.org/users/), poi usa la nuova nel passaggio successivo. Il GME richiede di cambiarla di nuovo ogni 6 mesi, senza preavviso: il segnale è la richiesta di riautenticazione descritta sotto.
3. Aggiungi di nuovo l'integrazione e scegli **L'account GME**. Le credenziali vengono controllate facendo il login.
4. Aggiungi le forniture: i campi del PUN sono già compilati con i sensori dell'account GME. Per una fornitura configurata prima, apri **Riconfigura** e sceglili al posto dei valori che ha.

La prima volta l'integrazione scarica il PUN del mese precedente e del mese in corso fino a oggi; poi solo i giorni che mancano, di solito una volta al giorno dopo le 14, quando il GME ha pubblicato i prezzi di domani. I prezzi restano nel tuo Home Assistant. Se il GME rifiuta le credenziali salvate — la password è scaduta dopo 6 mesi, oppure è stata cambiata volontariamente — Home Assistant mostra una richiesta di riautenticazione in cui la cambi sul portale sopra e la inserisci di nuovo.

Le condizioni d'uso delle API del GME consentono solo l'uso personale e chiedono di citare la fonte: ogni sensore dell'account GME riporta l'attribuzione *Source: Gestore dei Mercati Energetici S.p.A.*

> **Una nota sulla registrazione.** La registrazione del GME chiede un documento di condizioni d'uso firmato, digitalmente o a mano con copia di un documento d'identità, inviato alla PEC dedicata del GME, `gme@pec.mercatoelettrico.org`, oppure, per chi non ha una PEC, al suo indirizzo di posta elettronica ordinaria dedicato allo scopo, `posta.gme@mercatoelettrico.org`. Una firma digitale che un lettore PDF segna come valida non è detto che basti: il GME può comunque respingerla se non è una firma qualificata (ad esempio CAdES/PAdES di un certificatore accreditato, del tipo che può produrre una Carta d'Identità Elettronica, CIE). Se succede, la risposta del GME indica il motivo e propone l'alternativa: rimandare con una firma digitale valida, oppure firmare a mano allegando un documento d'identità, in entrambi i casi a uno dei due indirizzi sopra. In pratica, la registrazione ha richiesto circa una settimana in tutto: la richiesta, una firma respinta, un nuovo invio, e le credenziali arrivate pochi giorni dopo.

### Trovare il contratto con il codice offerta

Ogni bolletta riporta il codice dell'offerta applicata, nel riquadro che descrive l'offerta: 32 lettere e cifre. Scegli **Cerca il codice offerta** e scrivilo; spazi, maiuscole e minuscole non contano. Alcune offerte sono state ripubblicate cambiando solo maiuscole e minuscole del codice: in quel caso vince il codice scritto esattamente come l'hai digitato, altrimenti quello ancora in vendita. Se l'offerta è tra quelle pubblicate sul [Portale Offerte](https://www.ilportaleofferte.it) di ARERA e Acquirente Unico, la schermata successiva mostra il suo contratto in JSON, pronto da controllare e confermare.

Le offerte arrivano dagli open data del Portale, che pubblica ogni giorno un file con tutte le offerte in vendita. Un workflow di questo repository converte quel file una volta al giorno e tiene il risultato nella cartella `offers/` del branch [`market-data`](https://github.com/giorgioparri/electr-it-ha/tree/market-data), divisa in 256 file secondo l'hash del codice offerta. Le offerte che escono dal Portale restano nell'archivio, che parte dal 1° gennaio 2022, così si trova anche la bolletta di un anno fa. L'integrazione scarica solo il file che può contenere il codice che scrivi, qualche centinaio di KB, solo mentre configuri una fornitura, e lo tiene in memoria per dieci minuti.

**Confronta il contratto con la bolletta.** Il Portale contiene quello che i venditori dichiarano, non quello che fatturano:

- **Perdite di rete.** Il Portale non dice se e come vengono fatturate. Se l'offerta non indica un coefficiente si ipotizza lo standard 1,10 applicato al prezzo (`index.loss_method` `price`). Se in bolletta le perdite compaiono come righe di kWh a parte, metti `energy`; se non vengono fatturate, metti il coefficiente a `1.0`.
- **Stesso codice, altri prezzi.** Un venditore può aggiornare un'offerta mantenendo lo stesso codice: il file conserva l'ultima versione. Se in bolletta i prezzi sono diversi, correggili prima di andare avanti.
- **Le offerte parziali** vengono convertite nel contratto più vicino che il modello può rappresentare, e la schermata elenca cosa manca: componenti regolate PCV o PPE, fasce Peak/Off-Peak (un solo prezzo medio), scaglioni di consumo (il prezzo di default), dispacciamento PD della tutela (al suo posto il CDispD), quote per kW. Una componente che il venditore dichiara a zero non costa niente: compare nelle `notes` e non rende parziale l'offerta.
- **Le offerte non supportate** (FLAT, miste fisso e variabile, onnicomprensive, indicizzate a un indice diverso dal PUN o a una somma di indici) non danno un contratto: incollalo in JSON.
- I prezzi per kWh e le quote annue vengono sommati qualunque sia la voce sotto cui il Portale li riporta, e le `notes` del contratto elencano le componenti da cui vengono. I dati inviati sbagliati dal venditore restano come sono.

Se il codice non si trova, il Portale non ha mai pubblicato quell'offerta, oppure è uscita prima dell'inizio dell'archivio: incolla il contratto in JSON, oppure fallo scrivere a un'AI (vedi [Scrivere il contratto con un'AI](#scrivere-il-contratto-con-unai)).

### Scegliere l'offerta dall'elenco

Se non hai la bolletta sotto mano, scegli **Scegli l'offerta dall'elenco**. Seguono tre elenchi, ognuno con una casella di ricerca: scrivi una parte del nome per restringerlo.

1. **Il venditore.** I venditori sono elencati con il dominio del loro sito, come lo indica il Portale, con quante offerte hanno e quante sono in vendita. Quando due venditori hanno lo stesso dominio, o il Portale non ne indica nessuno, li distingue la partita IVA, che è stampata in bolletta. Alcuni venditori senza sito compaiono con il loro nome, e quelli che risultano cessati lo dicono.
2. **L'offerta.** Le offerte di quel venditore, prima quelle in vendita, poi quelle ritirate dalla più recente, con l'ultimo giorno in cui sono state viste.
3. **La versione.** Spesso i venditori ripubblicano un'offerta con un codice nuovo e altri prezzi, mantenendo il nome: per alcune offerte il Portale conta centinaia di versioni. Ogni versione mostra quando è stata in vendita e il suo codice, poi solo ciò che la distingue dalle altre versioni: il tipo di prezzo, le fasce, se è solo per residenti o non residenti, se è venduta con il gas. Quello che tutte le versioni hanno in comune è scritto una volta sola, sopra l'elenco. Scegli quella in vendita quando hai firmato, o quella con il codice stampato in bolletta. Se la versione è una sola, questo elenco si salta.

Il contratto della versione scelta riempie poi la stessa schermata di un codice digitato, con gli stessi controlli da fare sulla bolletta. Le offerte che non si possono convertire in un contratto non sono elencate.

L'elenco è tenuto dallo stesso workflow delle offerte, nella cartella `offers/suppliers/` del branch [`market-data`](https://github.com/giorgioparri/electr-it-ha/tree/market-data): un file con i venditori, qualche decina di KB, e uno per ogni venditore con le sue offerte, senza contratti. L'integrazione scarica il primo e quello del venditore che scegli, solo mentre configuri una fornitura.

### Il contratto

Il contratto contiene solo ciò che decide il venditore. Tutto ciò che è regolato lo fornisce l'integrazione.

```json
{
  "schema_version": 1,
  "supplier": "Il mio venditore",
  "offer_name": "La mia offerta",
  "offer_code": null,
  "price_type": "indexed",
  "time_bands": "f1_f2_f3",
  "index": {"name": "pun_index_gme", "period": "monthly", "coefficient": 1.10, "loss_method": "price"},
  "energy_price": {"f1": 0.0286, "f2": 0.0286, "f3": 0.011},
  "dispatching": {"mode": "cdispd", "fixed_value": null, "capacity_market": false},
  "disp_bt": true,
  "fixed_fee_eur_year": 144,
  "energy_fee_eur_kwh": null,
  "green_energy": null,
  "discounts": [],
  "notes": []
}
```

| Campo | Significato |
|---|---|
| `price_type` | `indexed` (PUN più spread), `fixed` (prezzo fisso) o `regulated` (servizio di tutela) |
| `time_bands` | `mono`, `f1_f23` o `f1_f2_f3` |
| `index` | Solo per `indexed`. `coefficient` moltiplica il PUN per tenere conto delle perdite di rete: `1.10` quando il contratto dice che il PUN è maggiorato delle perdite (λ = 10%), `1.0` quando non lo è |
| `index.loss_method` | Come compaiono le perdite in bolletta: `energy` (predefinito) aggiunge righe separate di kWh di perdita, arrotondati al kWh per fascia; `price` fattura il PUN già moltiplicato per il coefficiente. Se in bolletta il PUN è molto più alto della media GME, è `price` |
| `energy_price` | €/kWh per fascia, perdite incluse, con chiavi `f0`, oppure `f1` e `f23`, oppure `f1`, `f2`, `f3`. Per `indexed` è lo spread; per `fixed` il prezzo pieno; assente per `regulated` |
| `dispatching.mode` | `cdispd` (il CDispD mensile, passante), `regulated` (dispacciamento fatturato su kWh più perdite), `fixed` (un valore deciso dal venditore, in `fixed_value`), `included` (compreso nel prezzo dell'energia), `tutela` (servizio di tutela) |
| `dispatching.capacity_market` | `true` se il capacity market è una voce a parte |
| `disp_bt` | `true` se viene fatturata la componente DispBT |
| `fixed_fee_eur_year` | La quota fissa del venditore, in € all'anno |
| `energy_fee_eur_kwh` | Una quota del venditore per kWh, in aggiunta al prezzo dell'energia |
| `green_energy` | `{"eur_kwh": …, "eur_year": …, "optional": …}` oppure `null` |
| `discounts`, `notes` | Conservati e mostrati; gli sconti non sono ancora applicati |

Il modello ricalca il tracciato con cui i venditori pubblicano le offerte sul Portale Offerte di ARERA, quindi qualsiasi offerta in vendita si può descrivere così.

### Scrivere il contratto con un'AI

Se il codice offerta non si trova, una chat con un'AI (Claude, ChatGPT, Gemini e simili) può scrivere il contratto a partire dai tuoi documenti. In una chat nuova allega l'ultima bolletta e, se li hai, il contratto o la scheda sintetica dell'offerta **nella versione che hai firmato**: quella pubblicata oggi sul sito del venditore può avere altri prezzi. Poi incolla il prompt qui sotto. La bolletta riporta nome, indirizzo e POD, che all'AI non servono: puoi oscurarli prima.

<!-- ai-prompt:start -->
```text
Leggi i documenti della fornitura di energia elettrica che ti allego (una bolletta, e se ci sono il contratto o la scheda sintetica dell'offerta) e compila il contratto qui sotto per l'integrazione electrITHA di Home Assistant. Rispondi solo con il JSON, senza commenti.

{
  "schema_version": 1,
  "supplier": "Nome del venditore",
  "offer_name": "Nome dell'offerta",
  "offer_code": null,
  "price_type": "indexed",
  "time_bands": "f1_f2_f3",
  "index": {"name": "pun_index_gme", "period": "monthly", "coefficient": 1.1, "loss_method": "price"},
  "energy_price": {"f1": 0.015, "f2": 0.015, "f3": 0.015},
  "dispatching": {"mode": "cdispd", "fixed_value": null, "capacity_market": false},
  "disp_bt": true,
  "fixed_fee_eur_year": 120,
  "energy_fee_eur_kwh": null,
  "green_energy": null,
  "discounts": [],
  "notes": []
}

Regole:
- Usa solo quello che c'è nei documenti. Se un dato manca non inventarlo: usa il valore predefinito indicato qui sotto e scrivi in "notes" che cosa hai supposto. Scrivi in "notes" anche ogni dubbio.
- Prezzi in €/kWh, IVA esclusa, numeri con il punto decimale: i €/MWh vanno divisi per 1000, i c€/kWh per 100.
- Riporta solo quello che decide il venditore. Lascia fuori tutto il regolato: il PUN, trasporto e gestione del contatore, oneri di sistema (ASOS, ARIM), accise, IVA, i valori del dispacciamento e del mercato della capacità.
- "supplier": il nome del venditore. "offer_name" e "offer_code": come sono stampati, null se mancano. Il codice offerta è di 32 lettere e cifre, nel riquadro che descrive l'offerta.
- "price_type": "indexed" se il prezzo dell'energia segue il PUN (PUN Index GME) più uno spread; "fixed" se è un prezzo fisso al kWh; "regulated" solo per il servizio di maggior tutela o di tutela della vulnerabilità, con i prezzi fissati da ARERA.
- "time_bands" dice come cambia il prezzo dell'energia, non come è misurato il consumo: "mono" un solo prezzo (F0), "f1_f23" due prezzi (F1 e F23, cioè F2 più F3), "f1_f2_f3" tre prezzi. Se il PUN è applicato fascia per fascia è "f1_f2_f3", anche quando lo spread è uguale in tutte le fasce.
- "index", solo per "indexed", altrimenti null. "name" è sempre "pun_index_gme". "period" è "monthly" con la media del mese, "bimonthly" o "quarterly" con la media di due o tre mesi. "coefficient" è 1.1 se il PUN è aumentato delle perdite di rete (λ = 10%), 1.0 se le perdite non sono fatturate. "loss_method" è "energy" se la bolletta fattura le perdite come kWh in più al prezzo del PUN (righe di perdite, o kWh fatturati più dei consumati), "price" se il PUN in bolletta è già moltiplicato per il coefficiente (più alto della media GME, o scritto come PUN × 1,1). Se non si capisce, "price" e una nota.
- "energy_price": le chiavi seguono "time_bands": "f0" per "mono"; "f1" e "f23" per "f1_f23"; "f1", "f2" e "f3" per "f1_f2_f3". Per "indexed" è lo spread aggiunto al PUN, così come è stampato (0 se non c'è); per "fixed" il prezzo intero; null per "regulated".
- "dispatching": "mode" è "cdispd" se il dispacciamento è un solo corrispettivo al kWh pari al CDispD (prezzo di dispacciamento) del mese; "regulated" se sono i corrispettivi di dispacciamento fissati da Terna e ARERA (TIDE, delibera 111/06), di solito fatturati sui kWh consumati più le perdite; "fixed" se è un valore fisso deciso dal venditore, da scrivere in "fixed_value" (null in tutti gli altri casi); "included" se il contratto dice che è compreso nel prezzo dell'energia; "tutela" con "regulated" e solo con quello. "capacity_market" è true solo se tra gli importi della bolletta c'è una riga per il mercato della capacità, con un suo prezzo e un suo importo, altrimenti false. Non bastano gli avvisi su aggiornamenti o delibere ARERA.
- "disp_bt": false solo se il contratto esclude la componente DispBT; in tutti gli altri casi true, e se i documenti non la nominano mai scrivi una nota.
- "fixed_fee_eur_year": la quota fissa del venditore (commercializzazione o vendita, nella spesa per la materia energia) in € all'anno, come la dichiara l'offerta (riquadro dell'offerta, scheda sintetica o condizioni economiche): se è mensile moltiplicala per 12. Non ricavarla dalla bolletta: il prezzo al mese della spesa per la vendita stampato in bolletta è una media del periodo che comprende anche altre componenti, e non coincide con la quota del venditore. Se hai solo la bolletta, usa quel prezzo al mese moltiplicato per 12 e scrivi una nota che va verificato sull'offerta. Non la quota fissa del trasporto, che è regolata. null se non c'è.
- "energy_fee_eur_kwh": un corrispettivo del venditore al kWh su una riga a parte, oltre al prezzo dell'energia e allo spread; null se non c'è.
- "green_energy": null, oppure {"eur_kwh": numero o null, "eur_year": numero o null, "optional": true o false} se c'è un'opzione di energia verde a pagamento.
- "discounts": [] oppure l'elenco degli sconti, ognuno {"name": testo, "kind": "per_kwh", "per_year", "percent" o "one_off", "value": numero, "condition": testo o null, "valid_months": numero di mesi o null}.
- "notes": un elenco di frasi brevi, [] se non ce ne sono.
```
<!-- ai-prompt:end -->

Incolla la risposta in **Incolla il contratto (JSON)** e confrontala con la bolletta, a partire dalle `notes`, dove l'AI scrive che cosa ha supposto. La quota fissa è il valore che la bolletta dice peggio: il prezzo al mese della spesa per la vendita stampato in bolletta è una media del periodo, quindi con la sola bolletta la quota può risultare leggermente diversa, e le note lo dicono. Il prompt è stato provato su due delle bollette su cui è verificato il calcolo: con la prima ogni valore è risultato uguale alla bolletta; con la seconda ogni valore tranne la quota fissa, che quella bolletta non riporta.

### Valori di mercato

| Nome | Serve quando |
|---|---|
| PUN per fascia | `price_type` è `indexed`: la media mensile del PUN Index GME per ogni fascia del contratto, come la pubblica il GME — non moltiplicata per le perdite, che applica il contratto |
| Dispacciamento | `dispatching.mode` è `regulated` |
| Capacity market | `dispatching.capacity_market` è `true` |
| CDispD | `dispatching.mode` è `cdispd` |

Cambiano ogni mese. Per il PUN la fonte più semplice è l'account GME. Altrimenti collega ciascun valore a un'entità che lo ha già nel tuo Home Assistant (qualsiasi sensore con la media mensile per fascia, in €/kWh o €/MWh), oppure scrivi il valore dell'ultima bolletta e aggiornalo quando cambia. Alcune bollette riportano il PUN già moltiplicato per 1,10: in quel caso dividilo per 1,10 prima di inserirlo, altrimenti le perdite vengono contate due volte.

Dispacciamento, capacity market e CDispD si possono lasciare vuoti: in quel caso l'integrazione usa i valori pubblicati da Terna e ARERA.

| Valore | Pubblicato da | Quando |
|---|---|---|
| Dispacciamento | Terna: il corrispettivo di dispacciamento per i clienti domestici (TIDE) | Ogni trimestre, verso metà del mese precedente |
| Capacity market | Terna: il corrispettivo unitario nelle ore fuori picco | Ogni trimestre, verso metà del mese precedente |
| CDispD | ARERA: i corrispettivi del mercato libero per i clienti domestici | Ogni mese, dopo il mese a cui si riferisce |

Un workflow di questo repository legge queste pubblicazioni una volta al giorno, le controlla e le tiene in `market_values.json` sul branch [`market-data`](https://github.com/giorgioparri/electr-it-ha/tree/market-data). L'integrazione scarica quel file una volta al giorno e conserva l'ultima copia valida nel tuo Home Assistant; ne include anche una sua, quindi funziona fin dal primo avvio. Tra le copie che ha, usa quella aggiornata più di recente.

Durante il mese, un valore non ancora pubblicato per quel mese è sostituito dall'ultimo pubblicato, e i valori sono segnati come stimati (`estimated`). Se per tre giorni nessun download riesce, Home Assistant mostra una riparazione che dice da quando; sparisce da sola al primo download riuscito. Un'entità o un valore fisso che imposti tu prende il posto del valore pubblicato.

Al cambio di mese, il mese concluso viene fatturato con i valori di quel mese. Un'entità che indica il suo mese (`month`), come i sensori dell'account GME, viene usata solo quando si riferisce a quel mese ed è definitiva; per un sensore del mese in corso si usa il suo gemello del mese precedente. Le altre entità e i valori fissi vengono usati come sono in quel momento. Se dopo tre giorni i valori giusti mancano ancora, il mese viene fatturato con quelli disponibili e il log lo segnala. Quando tra questi c'è un valore pubblicato l'attesa è di quindici giorni, perché ARERA pubblica il CDispD di un mese solo dopo la sua fine.

### Plancia Energia

In **Impostazioni → Plance → Energia**, sulla fonte di consumo dalla rete scegli **Usa un'entità con il prezzo corrente** e seleziona *Prezzo del prossimo kWh*. Le quote fisse non fanno parte della plancia Energia: sono in *Costo fisso giornaliero* e in *Costo del mese in corso*.

---

## Come viene calcolato il costo

Il calcolatore ricostruisce una bolletta: ogni componente è una riga, ogni riga è arrotondata al centesimo, l'IVA è calcolata riga per riga. Le componenti regolate per kWh sono fatturate in un'unica riga finché la tariffa non cambia; le quote fisse e di potenza a mese; le accise mese per mese, solo sui kWh misurati.

I valori regolati — trasporto e gestione del contatore, oneri di sistema, prezzi del servizio di tutela, accise e IVA — vengono da una tabella interna all'integrazione, un valore per trimestre, controllata a mano sulle pubblicazioni di ARERA. Due workflow di questo repository tengono inoltre `regulated_values.json` sul branch [`market-data`](https://github.com/giorgioparri/electr-it-ha/tree/market-data), un valore per trimestre, e leggono ciascuno la propria fonte due volte al giorno. Il primo legge le tabelle ARERA delle condizioni economiche del Servizio di maggior tutela, che ARERA pubblica negli ultimi giorni del trimestre precedente: prezzi del servizio di tutela, trasporto e gestione del contatore, oneri di sistema, cioè tutto tranne le imposte. I suoi valori vengono controllati con i totali della stessa ARERA e, per i trimestri che la tabella interna copre, con la tabella; ogni file con un contenuto diverso dal precedente è conservato nella cartella `arera-smt/`, perché ARERA toglie quelli vecchi. Il secondo legge il file dei parametri che il Portale Offerte pubblica per la spesa annua stimata delle offerte, che contiene anche accise e IVA; ogni file originale con un contenuto diverso dal precedente è conservato nella cartella `portale-parameters/`, perché l'archivio del Portale ha dei buchi. Dove entrambi danno un valore allo stesso trimestre vince quello di ARERA: nei primi giorni di un trimestre il Portale può mostrare ancora il trimestre precedente. L'integrazione scarica quel file una volta al giorno, conserva l'ultima copia valida e ne include una sua, come per i valori di mercato. Dove la tabella interna ha un valore vince lei; il file copre i trimestri che la tabella non ha. Oltre l'ultimo valore noto vale l'ultimo disponibile: le cifre del mese in corso sono segnate `estimated`, e un mese concluso aspetta fino a quindici giorni i propri valori prima di essere fatturato con gli ultimi, come dice il log. Se per tre giorni nessun download riesce, Home Assistant mostra una riparazione.

È verificato su bollette vere:

| Bolletta | Risultato |
|---|---|
| Indicizzata al PUN per fascia, perdite 10%, dispacciamento regolato e capacity market, 6 kW | Imponibile, IVA e totale tornano al centesimo |
| Indicizzata al PUN con le perdite nel prezzo, più spread e CDispD, due mesi a cavallo di un cambio di tariffa, 5 kW | Ogni sezione, IVA e totale tornano al centesimo |
| Servizio di tutela, bioraria, 3 kW, solo riepilogo | Ogni sezione entro un centesimo; accise non verificate |

Una bolletta di due mesi è la somma delle bollette dei due mesi, ciascuna calcolata come sopra. Ne seguono due limiti. L'IVA è arrotondata su ogni riga di ogni mese invece che sull'intero periodo, quindi il totale può differire di un centesimo da quello del venditore. E i periodi che non partono dal primo del mese (per esempio dal 6 luglio al 5 settembre) non sono gestiti: i sensori sommano i mesi di calendario, un risultato vicino alla bolletta ma non uguale.

L'energia tra due letture di un contatore va alla fascia in vigore quando arriva la seconda lettura: con un contatore che aggiorna ogni pochi minuti l'errore è qualche minuto di consumo a ogni cambio di fascia.

---

## Changelog

Vedi [CHANGELOG.md](https://github.com/giorgioparri/electr-it-ha/blob/HEAD/CHANGELOG.md) per la storia completa delle versioni.

---

## Licenza

GPL-3.0-or-later — vedi [LICENSE](https://github.com/giorgioparri/electr-it-ha/blob/HEAD/LICENSE)

## Avvertenza

Questa è un'integrazione non ufficiale. I valori che mostra sono stime, utili a capire i propri consumi: l'unico importo dovuto è quello della bolletta del venditore. I valori regolati sono trascritti dalle pubblicazioni di ARERA; i corrispettivi approvati dall'Autorità risultano esclusivamente dai suoi provvedimenti. Dati del PUN scaricati con un account GME: fonte Gestore dei Mercati Energetici S.p.A. Dispacciamento, capacity market e CDispD: valori pubblicati da Terna S.p.A. e da ARERA, questi ultimi riutilizzati con licenza [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.it); `market_values.json`, che li raccoglie, è distribuito con la stessa licenza. Offerte: open data del Portale Offerte (ARERA, Acquirente Unico), resi disponibili in formato aperto ai sensi del D.lgs. 33/2013 e riutilizzati citando la fonte; la cartella `offers/` le contiene come convertite da electrITHA, che può differire da quanto fatturano i venditori. Valori regolati in `regulated_values.json`: valori pubblicati da ARERA nelle condizioni economiche del Servizio di maggior tutela, riutilizzati con licenza [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.it) come i file in `arera-smt/`, e open data del Portale Offerte, alle stesse condizioni delle offerte, come i file in `portale-parameters/`; il file è distribuito con licenza CC BY-SA 4.0.

## Ringraziamenti

I dispositivi dei valori ufficiali prendono l'idea dai dispositivi ARERA e Portale Offerte di [bolletta](https://github.com/Sanji78/bolletta) di Sanji78.

Realizzata con l'assistenza di [Claude](https://claude.ai) di Anthropic.
