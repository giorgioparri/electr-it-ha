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

La guida completa è in **[DOCS.it.md](https://github.com/giorgioparri/electr-it-ha/blob/HEAD/DOCS.it.md)**.

---

## Funzioni

- **Prezzo del prossimo kWh**, IVA inclusa, per la fascia in vigore: pronto per la plancia Energia
- **Costo del mese in corso**, **costo del mese precedente** e **la bolletta** del periodo di fatturazione, mensile o bimestrale, calcolati come una bolletta: una riga per ogni componente, ciascuna arrotondata al centesimo, IVA riga per riga
- **Costo fisso giornaliero**: quanto costa la fornitura senza consumi
- **Fasce F1 / F2 / F3** con le festività nazionali, e uno o più contatori sommati
- **Il tuo contratto** trovato con il codice offerta stampato in bolletta, scelto dall'elenco delle offerte del Portale Offerte oppure incollato in JSON; un cambio di venditore si può programmare in anticipo
- **PUN dal GME** con il tuo account GME, **dispacciamento, capacity market e CDispD** scaricati senza account, **valori regolati** scaricati ogni trimestre
- **Bollette conservate** per due anni di default, ogni mese con il suo contratto e tutte le righe della bolletta, e **valori ufficiali** raggruppati come le sezioni della bolletta
- Italiano e inglese

## Prima di iniziare

- **Durante il mese i valori sono stime.** La maggior parte dei contratti indicizzati fattura la *media mensile* del PUN per fascia, che è definitiva solo a mese concluso.
- **Solo clienti domestici in bassa tensione.** Residenti e non residenti, qualsiasi potenza impegnata.
- **Non ancora applicati:** sconti, energia verde opzionale, prezzi validi per un periodo, scaglioni di consumo, fasce Peak/Off-Peak.
- **Confronta il contratto con la bolletta.** Il Portale Offerte contiene quello che i venditori dichiarano, non quello che fatturano.
- **L'account GME è facoltativo.** Le API del GME sono gratuite ma personali, e la registrazione richiede circa una settimana: senza account puoi prendere il PUN da qualsiasi entità che hai già, oppure scriverlo a mano.
- Progetto non ufficiale, non affiliato ad ARERA, GME, Acquirente Unico, Terna né ad alcun venditore.

---

## Installazione

### Dal Marketplace (Home Assistant 2026.11 o successivo)

Da Home Assistant 2026.11 HACS è integrato, come Marketplace.

1. Apri **Impostazioni → Marketplace**, cerca **electrITHA** e apri la sua pagina, oppure premi il pulsante **Apri la tua istanza di Home Assistant** qui sopra
2. Scegli **Installa**. Se Home Assistant deve essere riavviato, lo dice una riparazione.

### Con HACS (Home Assistant da 2026.9 a 2026.10)

1. In HACS cerca **electrITHA** e scaricalo
2. Riavvia Home Assistant

Se la ricerca non lo trova, aggiungi il repository a mano: nel Marketplace scegli **Aggiungi da link** e incolla `https://github.com/giorgioparri/electr-it-ha`; in HACS apri il menu, scegli **Repository personalizzati** e aggiungi lo stesso indirizzo con tipo **Integrazione**.

### Manuale

1. Scarica `electr_it_ha.zip` dall'ultima [release](https://github.com/giorgioparri/electr-it-ha/releases/latest)
2. Estrailo in `/config/custom_components/electr_it_ha/`
3. Riavvia Home Assistant

Richiede Home Assistant 2026.9.0 o successivo.

---

## Primi passi

1. **Impostazioni → Dispositivi e servizi → Aggiungi integrazione → electrITHA**, e scegli una fornitura.
2. **Contratto di fornitura**: scrivi il codice offerta stampato in bolletta, oppure scegli l'offerta dall'elenco. Prima di andare avanti confronta il contratto mostrato con la bolletta.
3. **Fornitura e contatori**: residenza e potenza impegnata, come in bolletta, ogni quanto ti viene fatturato, e i sensori di energia che misurano il prelievo dalla rete.
4. **Valori di mercato**: per un contratto indicizzato, da dove arriva il PUN. Lascia vuoti dispacciamento, capacity market e CDispD per usare i valori pubblicati.
5. Nella plancia Energia, usa *Prezzo del prossimo kWh* come prezzo del consumo dalla rete.

Facoltativi: aggiungi **l'account GME** per scaricare il PUN, e **i valori ufficiali** per vedere i valori regolati in vigore. Per cambiare il contratto o un contatore, o programmare un cambio di venditore, usa **Riconfigura**.

## Documentazione

**[DOCS.it.md](https://github.com/giorgioparri/electr-it-ha/blob/HEAD/DOCS.it.md)** contiene tutto il resto:

- la configurazione, l'account GME e Riconfigura
- il contratto: il codice offerta, l'elenco, il formato JSON e un prompt per farlo scrivere a un'AI a partire dalla bolletta
- il cambio di contratto e i valori di mercato
- ogni sensore e attributo, e le bollette conservate con l'azione `get_bills`
- come viene calcolato il costo, i suoi limiti e le fonti dei dati

**[BILL.it.md](https://github.com/giorgioparri/electr-it-ha/blob/HEAD/BILL.it.md)** spiega **la bolletta, voce per voce**: che cos'è ogni voce che paghi, dal PUN a UC6, ASOS e ARIM, nel mercato libero e nel servizio di tutela, e dove trovarla in Home Assistant.

---

## Changelog

Vedi [CHANGELOG.md](https://github.com/giorgioparri/electr-it-ha/blob/HEAD/CHANGELOG.md) per la storia completa delle versioni.

---

## Licenza

GPL-3.0-or-later — vedi [LICENSE](https://github.com/giorgioparri/electr-it-ha/blob/HEAD/LICENSE)

## Avvertenza

Questa è un'integrazione non ufficiale. I valori che mostra sono stime, utili a capire i propri consumi: l'unico importo dovuto è quello della bolletta del venditore. I dati di ARERA, GME, Terna e del Portale Offerte sono usati alle loro condizioni, elencate in [DOCS.it.md](https://github.com/giorgioparri/electr-it-ha/blob/HEAD/DOCS.it.md).

## Ringraziamenti

I dispositivi dei valori ufficiali prendono l'idea dai dispositivi ARERA e Portale Offerte di [bolletta](https://github.com/Sanji78/bolletta) di Sanji78.

Realizzata con l'assistenza di [Claude](https://claude.ai) di Anthropic.
