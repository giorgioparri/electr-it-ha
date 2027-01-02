<p align="right"><a href="https://github.com/giorgioparri/electr-it-ha/blob/HEAD/BILL.it.md">🇮🇹 Leggi in italiano</a></p>

# Your bill, line by line

What each item of an Italian household electricity bill pays for, and where electrITHA shows it in Home Assistant. For the rest of the integration see the [README](https://github.com/giorgioparri/electr-it-ha/blob/HEAD/README.md) and the [documentation](https://github.com/giorgioparri/electr-it-ha/blob/HEAD/DOCS.md).

- [How a bill is organised](#how-a-bill-is-organised)
- [Where to find the items in Home Assistant](#where-to-find-the-items-in-home-assistant)
- [Free market](#free-market)
- [Regulated service](#regulated-service)
- [Network and system charges](#network-and-system-charges)
- [Taxes](#taxes)

---

## How a bill is organised

An Italian electricity bill groups what you pay into a few sections, the same for every supplier:

- **Spesa per la materia energia** — the energy and the supplier's service: the only part suppliers compete on. Since July 2025 the summary of the bill, the *Scontrino dell'energia*, calls it **vendita** (sale).
- **Spesa per il trasporto e la gestione del contatore** — carrying the energy to your home and running the meter, paid to the network operators.
- **Spesa per oneri di sistema** — general charges that fund public goals of the electricity system.
- **Imposte** — excise and VAT.

Transport and system charges are set by ARERA and are the same whatever your supplier: the Scontrino groups them as **rete e oneri** (network and charges). Each section has a part that grows with your consumption, a fixed part and, for the network, a part that depends on your committed power: the Scontrino shows them as *quota consumi*, *quota fissa* and *quota potenza*.

What you pay for the energy depends on how you buy it. On the **free market** the supplier sets the price in your contract: indexed to the PUN, the wholesale price, or fixed. The **regulated service** (servizio di tutela) is the one whose prices ARERA sets every quarter. The network, the system charges and the taxes are the same either way.

## Where to find the items in Home Assistant

electrITHA rebuilds the bill line by line:

- **The lines** are in the `lines` attribute of *Cost this month* and *Cost last month*, and in the bills the `get_bills` action returns. Each line has the `code` in the first column of the tables below, with its quantity, unit price, amount and VAT.
- **The sections** add up in the section sensors, disabled by default: *Cost this month: energy sale*, *: fixed sale charges*, *: transport and metering*, *: system charges*, *: excise* and *: VAT*, and the same for last month. The column *Section sensor* says which one a line goes to.
- **The prices** of many lines are also sensors of the official values. The column *Official value* names them as device: sensor.

A line appears only when your contract and your supply call for it. In codes, `<band>` stands for `f0` (single band), `f1`, `f2`, `f3` or `f23`, as the contract prices energy.

The column *How you pay* says what the line is billed on:

- **per kWh** — on the energy you draw;
- **per month** — a yearly amount (€/year) billed one twelfth a month, even with no consumption;
- **per kW per month** — a yearly amount per kW of committed power (€/kW/year), billed one twelfth a month, even with no consumption.

What you pay per month and per kW is also in *Fixed cost per day*.

---

## Free market

| Code | On the bill | What you pay for | How you pay | Section sensor | Official value |
|---|---|---|---|---|---|
| `index_<band>` | PUN, prezzo energia | Indexed offers: the energy itself, at its wholesale price, the monthly average of the PUN Index GME in that band. With `loss_method` `price` it is already multiplied by the losses | per kWh | energy sale | PUN sensors of the GME account |
| `index_loss_<band>` | Perdite di rete | Indexed offers: the energy lost on the grid on its way to your home, conventionally 10% of what you draw, billed as extra kWh at the PUN | per kWh | energy sale | — |
| `spread_<band>` | Spread, corrispettivo di vendita | Indexed offers: the supplier's margin on top of the PUN, as the contract sets it | per kWh | energy sale | — |
| `energy_<band>` | Prezzo energia | Fixed-price offers: the energy at the price of the offer, losses included unless they have a line of their own | per kWh | energy sale | — |
| `energy_loss_<band>` | Perdite di rete | Fixed-price offers with `energy_price_losses` `energy`: the energy lost on the grid on its way to your home, conventionally 10% of what you draw, billed as extra kWh at the price of the offer | per kWh | energy sale | — |
| `cdispd` | Dispacciamento | Keeping the energy fed into the grid equal to the energy drawn, at every moment: billed at the monthly value ARERA publishes (CDispD), with no mark-up by the supplier | per kWh | energy sale | Energy supply: CDispD |
| `dispatching` | Dispacciamento | The same service, billed at the charges Terna, the operator of the national grid, sets every quarter, or at a value fixed by the supplier | per kWh | energy sale | Energy supply: Dispatching |
| `pd` | Dispacciamento | The same service, billed at the PD ARERA sets every quarter for the regulated service, when the contract uses it | per kWh | energy sale | Regulated service (tutela): Dispatching price PD |
| `capacity` | Mercato della capacità | The payments to power plants that commit to be available when demand peaks, set by Terna every quarter | per kWh | energy sale | Energy supply: Capacity market |
| `energy_fee` | Corrispettivo per kWh | A supplier fee per kWh on a line of its own | per kWh | energy sale | — |
| `green_energy` | Energia verde | A green energy option per kWh, when it is part of the offer | per kWh | energy sale | — |
| `fixed_fee` | Quota fissa, commercializzazione | The supplier's fixed fee for serving you, as the contract sets it | per month | fixed sale charges | — |
| `green_fixed` | Energia verde, quota fissa | The yearly fee of a green energy option, when it is part of the offer | per month | fixed sale charges | — |
| `disp_bt` | DispBT, componente di dispacciamento | A regulated adjustment of the suppliers' commercial costs, set by ARERA; it can be a charge or a credit. Billed unless the contract leaves it out | per month | fixed sale charges | Energy supply: DispBT |

## Regulated service

| Code | On the bill | What you pay for | How you pay | Section sensor | Official value |
|---|---|---|---|---|---|
| `pe_<band>` | PE, prezzo energia | The cost of buying the energy, losses included, set by ARERA every quarter | per kWh | energy sale | Regulated service (tutela): Energy price PE |
| `pd` | PD, prezzo dispacciamento | Keeping the energy fed into the grid equal to the energy drawn, at every moment | per kWh | energy sale | Regulated service (tutela): Dispatching price PD |
| `ppe` | PPE, prezzo perequazione energia | A correction, a charge or a credit, that brings what was paid for PE and PD in line with what they actually cost | per kWh | energy sale | Regulated service (tutela): Equalisation price PPE |
| `pcv` | PCV, prezzo commercializzazione vendita | The commercial costs of serving customers, set by ARERA | per month | fixed sale charges | Regulated service (tutela): Marketing price PCV |
| `disp_bt` | DispBT, componente di dispacciamento | A regulated adjustment that balances what PCV collects against the commercial costs actually recognised; it can be a charge or a credit | per month | fixed sale charges | Energy supply: DispBT |

## Network and system charges

The same for every supply, whatever the supplier or the service.

| Code | On the bill | What you pay for | How you pay | Section sensor | Official value |
|---|---|---|---|---|---|
| `network_energy` | Quota energia (σ3) | Carrying the energy over the transmission and distribution networks, and metering it | per kWh | transport and metering | Transport and meter management: Energy quota (σ3) |
| `network_fixed` | Quota fissa (σ1) | Keeping your delivery point (POD) connected, whatever you consume | per month | transport and metering | Transport and meter management: Fixed quota (σ1) |
| `network_power` | Quota potenza (σ2) | The capacity of the network kept available for you: the more kW you commit, the more you pay | per kW per month | transport and metering | Transport and meter management: Power quota (σ2) |
| `uc3` | UC3 | Evens out the transport costs among the network operators, which differ from area to area | per kWh | transport and metering | Transport and meter management: UC3 |
| `uc6` | UC6 | Funds the rewards to network operators that improve the quality of service, such as fewer and shorter outages | per kWh | transport and metering | Transport and meter management: UC6 energy |
| `uc6_power` | UC6, quota potenza | The part of UC6 billed on the power | per kW per month | transport and metering | Transport and meter management: UC6 power |
| `asos` | ASOS | Support for renewable energy and for cogeneration: the largest of the system charges | per kWh | system charges | System charges: ASOS |
| `asos_fixed` | ASOS, quota fissa | Non-residents only: a fixed part of the ASOS system charge | per month | system charges | System charges: ASOS fixed quota, non-residents |
| `arim` | ARIM | The other general charges: among them the dismantling of nuclear plants, the social bonus for families in hardship, research on the electricity system and energy efficiency | per kWh | system charges | System charges: ARIM |

## Taxes

| Code | On the bill | What you pay for | How you pay | Section sensor | Official value |
|---|---|---|---|---|---|
| `excise` | Accisa | The state excise on electricity. Residents up to 3 kW have an allowance: the first 150 kWh of a month are exempt, fewer above the threshold | per kWh | excise | Taxes: Excise |

VAT is not a line of its own: each line carries its VAT in `vat`, computed on its amount, and the section sensors *Cost this month: VAT* and *Cost last month: VAT* add it up. The rate in force is in *Taxes: VAT rate*; households pay 10%.

Other items a bill may carry — the TV licence (canone Rai), the social bonus, recalculations of past periods, late-payment interest, products sold with the supply — do not depend on your consumption of the month and are not computed.
