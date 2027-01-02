<p align="right"><a href="https://github.com/giorgioparri/electr-it-ha/blob/HEAD/BILL.md">🇬🇧 Read in English</a></p>

# La bolletta, voce per voce

Che cosa paghi con ogni voce della bolletta della luce di casa, e dove electrITHA la mostra in Home Assistant. Per il resto dell'integrazione vedi il [README](https://github.com/giorgioparri/electr-it-ha/blob/HEAD/README.it.md) e la [documentazione](https://github.com/giorgioparri/electr-it-ha/blob/HEAD/DOCS.it.md).

- [Come è fatta una bolletta](#come-è-fatta-una-bolletta)
- [Dove trovare le voci in Home Assistant](#dove-trovare-le-voci-in-home-assistant)
- [Mercato libero](#mercato-libero)
- [Servizio di tutela](#servizio-di-tutela)
- [Rete e oneri di sistema](#rete-e-oneri-di-sistema)
- [Imposte](#imposte)

---

## Come è fatta una bolletta

La bolletta della luce raggruppa quello che paghi in poche sezioni, uguali per tutti i venditori:

- **Spesa per la materia energia**: l'energia e il servizio del venditore, l'unica parte su cui i venditori si fanno concorrenza. Da luglio 2025 il riepilogo della bolletta, lo *Scontrino dell'energia*, la chiama **vendita**.
- **Spesa per il trasporto e la gestione del contatore**: portare l'energia fino a casa tua e gestire il contatore, pagati ai gestori delle reti.
- **Spesa per oneri di sistema**: corrispettivi generali che finanziano obiettivi di interesse pubblico del sistema elettrico.
- **Imposte**: accise e IVA.

Trasporto e oneri di sistema li fissa ARERA e sono uguali qualunque sia il tuo venditore: lo Scontrino li raggruppa come **rete e oneri**. Ogni sezione ha una parte che cresce con i consumi, una parte fissa e, per la rete, una parte che dipende dalla potenza impegnata: lo Scontrino le mostra come *quota consumi*, *quota fissa* e *quota potenza*.

Quello che paghi per l'energia dipende da come la compri. Nel **mercato libero** il prezzo lo fissa il venditore nel tuo contratto: indicizzato al PUN, il prezzo all'ingrosso, oppure fisso. Il **servizio di tutela** è quello con i prezzi fissati da ARERA ogni trimestre. Rete, oneri di sistema e imposte sono gli stessi in tutti e due i casi.

## Dove trovare le voci in Home Assistant

electrITHA ricostruisce la bolletta riga per riga:

- **Le righe** sono nell'attributo `lines` di *Costo del mese in corso* e *Costo del mese precedente*, e nelle bollette restituite dall'azione `get_bills`. Ogni riga ha il `code` della prima colonna delle tabelle qui sotto, con quantità, prezzo unitario, importo e IVA.
- **Le sezioni** si sommano nei sensori per voce, disattivati di default: *Costo del mese in corso: vendita energia*, *: quota fissa di vendita*, *: trasporto e contatore*, *: oneri di sistema*, *: accise* e *: IVA*, e gli stessi per il mese precedente. La colonna *Sensore per voce* dice in quale va una riga.
- **I prezzi** di molte righe sono anche sensori dei valori ufficiali. La colonna *Valore ufficiale* li indica come dispositivo: sensore.

Una riga compare solo quando il tuo contratto e la tua fornitura la prevedono. Nei codici, `<fascia>` sta per `f0` (monorario), `f1`, `f2`, `f3` o `f23`, secondo come il contratto prezza l'energia.

La colonna *Come si paga* dice su che cosa è fatturata la riga:

- **per kWh**: sull'energia che prelevi;
- **al mese**: un importo annuo (€/anno) fatturato un dodicesimo al mese, anche senza consumi;
- **per kW al mese**: un importo annuo per kW di potenza impegnata (€/kW/anno), fatturato un dodicesimo al mese, anche senza consumi.

Quello che paghi al mese e per kW è anche in *Costo fisso giornaliero*.

---

## Mercato libero

| Codice | In bolletta | Che cosa paghi | Come si paga | Sensore per voce | Valore ufficiale |
|---|---|---|---|---|---|
| `index_<fascia>` | PUN, prezzo energia | Offerte indicizzate: l'energia stessa, al prezzo all'ingrosso, la media mensile del PUN Index GME in quella fascia. Con `loss_method` `price` è già moltiplicato per le perdite | per kWh | vendita energia | Sensori del PUN dell'account GME |
| `index_loss_<fascia>` | Perdite di rete | Offerte indicizzate: l'energia che si perde sulla rete per arrivare fino a casa tua, per convenzione il 10% di quella che prelevi, fatturata come kWh in più al prezzo del PUN | per kWh | vendita energia | — |
| `spread_<fascia>` | Spread, corrispettivo di vendita | Offerte indicizzate: il margine del venditore oltre il PUN, come lo fissa il contratto | per kWh | vendita energia | — |
| `energy_<fascia>` | Prezzo energia | Offerte a prezzo fisso: l'energia al prezzo dell'offerta, perdite comprese salvo che abbiano una riga a parte | per kWh | vendita energia | — |
| `energy_loss_<fascia>` | Perdite di rete | Offerte a prezzo fisso con `energy_price_losses` `energy`: l'energia che si perde sulla rete per arrivare fino a casa tua, per convenzione il 10% di quella che prelevi, fatturata come kWh in più al prezzo dell'offerta | per kWh | vendita energia | — |
| `cdispd` | Dispacciamento | Mantenere in ogni momento l'energia immessa in rete uguale a quella prelevata: addebitato al valore mensile pubblicato da ARERA (CDispD), senza ricarico del venditore | per kWh | vendita energia | Spesa per la materia energia: CDispD |
| `dispatching` | Dispacciamento | Lo stesso servizio, addebitato ai corrispettivi che Terna, il gestore della rete nazionale, fissa ogni trimestre, oppure a un valore fisso deciso dal venditore | per kWh | vendita energia | Spesa per la materia energia: Dispacciamento |
| `pd` | Dispacciamento | Lo stesso servizio, addebitato al PD che ARERA fissa ogni trimestre per il servizio di tutela, quando il contratto lo usa | per kWh | vendita energia | Servizio di tutela: Prezzo dispacciamento PD |
| `capacity` | Mercato della capacità | I pagamenti alle centrali che si impegnano a essere disponibili nei picchi di domanda, fissati da Terna ogni trimestre | per kWh | vendita energia | Spesa per la materia energia: Capacity market |
| `energy_fee` | Corrispettivo per kWh | Una quota del venditore per kWh, su una riga a parte | per kWh | vendita energia | — |
| `green_energy` | Energia verde | Un'opzione di energia verde per kWh, quando fa parte dell'offerta | per kWh | vendita energia | — |
| `fixed_fee` | Quota fissa, commercializzazione | La quota fissa del venditore per servirti, come la fissa il contratto | al mese | quota fissa di vendita | — |
| `green_fixed` | Energia verde, quota fissa | La quota annua di un'opzione di energia verde, quando fa parte dell'offerta | al mese | quota fissa di vendita | — |
| `disp_bt` | DispBT, componente di dispacciamento | Una correzione regolata dei costi commerciali dei venditori, fissata da ARERA; può essere a debito o a credito. Fatturata salvo che il contratto la escluda | al mese | quota fissa di vendita | Spesa per la materia energia: DispBT |

## Servizio di tutela

| Codice | In bolletta | Che cosa paghi | Come si paga | Sensore per voce | Valore ufficiale |
|---|---|---|---|---|---|
| `pe_<fascia>` | PE, prezzo energia | Il costo di acquisto dell'energia, perdite comprese, fissato da ARERA ogni trimestre | per kWh | vendita energia | Servizio di tutela: Prezzo energia PE |
| `pd` | PD, prezzo dispacciamento | Mantenere in ogni momento l'energia immessa in rete uguale a quella prelevata | per kWh | vendita energia | Servizio di tutela: Prezzo dispacciamento PD |
| `ppe` | PPE, prezzo perequazione energia | Una correzione, a debito o a credito, che allinea quanto pagato per PE e PD a quanto sono costati davvero | per kWh | vendita energia | Servizio di tutela: Prezzo perequazione PPE |
| `pcv` | PCV, prezzo commercializzazione vendita | I costi commerciali per servire i clienti, fissati da ARERA | al mese | quota fissa di vendita | Servizio di tutela: Prezzo commercializzazione PCV |
| `disp_bt` | DispBT, componente di dispacciamento | Una correzione regolata che allinea quanto raccoglie la PCV ai costi commerciali effettivamente riconosciuti; può essere a debito o a credito | al mese | quota fissa di vendita | Spesa per la materia energia: DispBT |

## Rete e oneri di sistema

Uguali per ogni fornitura, qualunque siano il venditore o il servizio.

| Codice | In bolletta | Che cosa paghi | Come si paga | Sensore per voce | Valore ufficiale |
|---|---|---|---|---|---|
| `network_energy` | Quota energia (σ3) | Il trasporto dell'energia sulle reti di trasmissione e distribuzione, e la sua misura | per kWh | trasporto e contatore | Spesa per il trasporto e la gestione del contatore: Quota energia (σ3) |
| `network_fixed` | Quota fissa (σ1) | Tenere attivo il tuo punto di prelievo (POD), qualunque sia il consumo | al mese | trasporto e contatore | Spesa per il trasporto e la gestione del contatore: Quota fissa (σ1) |
| `network_power` | Quota potenza (σ2) | La capacità della rete tenuta a tua disposizione: più kW impegni, più paghi | per kW al mese | trasporto e contatore | Spesa per il trasporto e la gestione del contatore: Quota potenza (σ2) |
| `uc3` | UC3 | Riequilibra tra i gestori di rete i costi di trasporto, che cambiano da zona a zona | per kWh | trasporto e contatore | Spesa per il trasporto e la gestione del contatore: UC3 |
| `uc6` | UC6 | Finanzia i premi ai gestori di rete che migliorano la qualità del servizio, per esempio con interruzioni meno frequenti e più brevi | per kWh | trasporto e contatore | Spesa per il trasporto e la gestione del contatore: UC6 energia |
| `uc6_power` | UC6, quota potenza | La parte di UC6 fatturata sulla potenza | per kW al mese | trasporto e contatore | Spesa per il trasporto e la gestione del contatore: UC6 potenza |
| `asos` | ASOS | Il sostegno alle fonti rinnovabili e alla cogenerazione: il più grande degli oneri di sistema | per kWh | oneri di sistema | Spesa per oneri di sistema: ASOS |
| `asos_fixed` | ASOS, quota fissa | Solo non residenti: una parte fissa dell'onere ASOS | al mese | oneri di sistema | Spesa per oneri di sistema: ASOS quota fissa non residenti |
| `arim` | ARIM | Gli altri oneri generali: tra questi lo smantellamento delle centrali nucleari, il bonus sociale per le famiglie in difficoltà, la ricerca sul sistema elettrico e l'efficienza energetica | per kWh | oneri di sistema | Spesa per oneri di sistema: ARIM |

## Imposte

| Codice | In bolletta | Che cosa paghi | Come si paga | Sensore per voce | Valore ufficiale |
|---|---|---|---|---|---|
| `excise` | Accisa | L'imposta dello Stato sull'energia elettrica. I residenti fino a 3 kW hanno una franchigia: i primi 150 kWh del mese sono esenti, meno oltre la soglia | per kWh | accise | Imposte: Accisa |

L'IVA non è una riga a sé: ogni riga porta la sua IVA in `vat`, calcolata sul suo importo, e i sensori per voce *Costo del mese in corso: IVA* e *Costo del mese precedente: IVA* la sommano. L'aliquota in vigore è in *Imposte: Aliquota IVA*; i clienti domestici pagano il 10%.

Altre voci che una bolletta può contenere — il canone Rai, il bonus sociale, i ricalcoli di periodi passati, gli interessi di mora, prodotti venduti insieme alla fornitura — non dipendono dai consumi del mese e non vengono calcolate.
