<p align="center">
  <img src="https://raw.githubusercontent.com/giorgioparri/electr-it-ha/HEAD/images/logo.png" alt="electrITHA" width="320">
</p>

<p align="right"><a href="https://github.com/giorgioparri/electr-it-ha/blob/HEAD/README.it.md">🇮🇹 Leggi in italiano</a></p>

# electrITHA — Home Assistant Custom Integration

[![hacs_badge](https://img.shields.io/badge/HACS-Default-orange.svg)](https://github.com/hacs/integration)
[![GitHub Release](https://img.shields.io/github/release/giorgioparri/electr-it-ha.svg)](https://github.com/giorgioparri/electr-it-ha/releases)
[![Validate](https://github.com/giorgioparri/electr-it-ha/actions/workflows/validate.yml/badge.svg)](https://github.com/giorgioparri/electr-it-ha/actions/workflows/validate.yml)
[![License](https://img.shields.io/github/license/giorgioparri/electr-it-ha)](https://github.com/giorgioparri/electr-it-ha/blob/HEAD/LICENSE)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=giorgioparri&repository=electr-it-ha&category=integration)

A [Home Assistant](https://www.home-assistant.io/) integration that tells you what the electricity you draw from the grid is costing you, almost as it happens, by applying the rules of an **Italian household supply contract** to your own meter readings: energy price (PUN-indexed, fixed or regulated), network losses, dispatching, transport, system charges, excise and VAT.

> **Why this exists:** the PUN is only a part of what a kWh costs. On the bills this integration is tested against it was between a third and a little over half of the total; the rest is transport, system charges, dispatching, excise and VAT, each with its own rule. This integration applies all of them, the way your supplier does, and is checked against real bills.

---

## ⚠️ Important notes

- **During the month the figures are estimates.** Most indexed contracts bill the *monthly average* of the PUN by time band, which is final only when the month ends. Every estimated value carries an `estimated` attribute.
- **Regulated values are built in for 2026, and downloaded after that.** Transport, system charges, the regulated service prices and taxes of every quarter of 2026 are built in, as ARERA published them. Later quarters are downloaded once a day: from ARERA's tables of the maggior tutela, out in the last days of the quarter before, which hold everything but the taxes, and from the parameters the Portale Offerte publishes, which add excise and VAT. Until a quarter's values are out, the last ones stand in and the figures are marked `estimated`. See [How the cost is computed](#how-the-cost-is-computed).
- **Household customers in low voltage only.** Residents and non-residents, any committed power.
- **Not applied yet:** discounts, optional green energy, time-limited prices, consumption tiers, Peak/Off-Peak bands.
- The **excise allowance** for residents up to 3 kW follows the law (first 150 kWh per month exempt, reduced above the threshold) but has not been checked against a detailed bill yet.
- **The PUN can be downloaded from GME with your own account.** GME's official API is free but personal: each user registers and gets their own credentials, which must not be shared. Without an account you can take the PUN from any entity you already have, or type it in.
- **Your contract can be found by the offer code on your bill**, among the offers published on the ARERA Portale Offerte, or picked from the list of suppliers and their offers. The Portale does not say everything a bill does: always check the result against your bill. See [Finding the contract by offer code](#finding-the-contract-by-offer-code) and [Picking the offer from the list](#picking-the-offer-from-the-list). If it is not there, an AI chat can write it from your bill: see [Writing the contract with an AI](#writing-the-contract-with-an-ai).
- **Dispatching, capacity market and CDispD are downloaded for you**, with no account: Terna publishes the first two every quarter, ARERA the CDispD every month. See [Market values](#market-values).
- Unofficial project, not affiliated with ARERA, GME, Acquirente Unico, Terna or any supplier.

---

## Features

- **Price of the next kWh**, VAT included, for the time band in force — ready for the Energy dashboard
- **Cost of the month so far** and **cost of last month**, computed like a bill: one line per component, each rounded to the cent, VAT line by line
- **Fixed cost per day**: what the supply costs with no consumption
- **Time bands F1 / F2 / F3** with Italian national holidays, and energy drawn in the month split by band
- **One or more meters**: the increases of several cumulative energy sensors are added together (three-phase supplies, more than one measuring point)
- **PUN from GME**: with a GME account the monthly average PUN by band is downloaded from the official API, once for every supply, usually once a day
- **Dispatching, capacity market and CDispD** as Terna and ARERA publish them, downloaded once a day with no account; the last copy is kept in your Home Assistant
- **Official values**: the regulated and market values in force today, on five devices grouped like the sections of the bill, with their source, their period and the value before; for display only
- **Bills kept**: two years by default, up to ten, every month with the contract it was billed with, the market values used and every line of the bill; the `get_bills` action returns them
- **Any contract** that fits the model, found by the offer code printed on the bill, picked from the list of the offers of the Portale Offerte, or pasted as JSON, and validated on the spot; reconfigurable at any time without losing the month's counters
- English and Italian

## Sensors

Each configured supply is a device with eight sensors, plus twelve that are disabled by default.

| Sensor | What it shows | Unit |
|---|---|---|
| Price of the next kWh | Cost of one more kWh right now, VAT included. Attributes: band, sale, network, system charges, excise, VAT | EUR/kWh |
| Fixed cost per day | Fixed and power charges of today, VAT included | EUR/d |
| Cost this month | The bill from the first of the month to now. Attributes: taxable, VAT, subtotals by section, the contract (`supplier`, `offer_name`, `offer_code`), the `market` values used and the `lines` of the bill | EUR |
| Cost last month | The bill of the month that ended, computed at the month change. Attributes: taxable, VAT, subtotals by section, kWh by band, the contract, the `market` values used and the `lines` of the bill, as they were when the month was billed. While it waits for the market values of that month, the attribute `waiting_for_market` is `true` | EUR |
| Current bill | The bill of the billing period you are in, so far: this month, plus last month when the supply is billed every two months and this is the second month of the pair. Attributes: `billing`, `months` of the period, taxable, VAT, subtotals by section, `offer_codes` of the contracts of its months; `missing` names a month not billed yet | EUR |
| Last bill | The bill of the period before, once all its months are billed. Same attributes | EUR |
| Grid energy this month | kWh drawn in the month. Attributes: kWh in F1, F2, F3 | kWh |
| Time band | The band in force: F1, F2 or F3 | — |

When a value cannot be computed its state is unknown and the `problems` attribute says what is missing.

Each line of the bill has its `code`, `category` (the section), `start` and `end`, `quantity` and `unit`, `unit_price`, `amount` and `vat`. The `lines` and `market` attributes show on the entity but are not written to the Home Assistant database, which would otherwise store a new copy every minute: the bills are kept by the integration instead (see [Bills kept](#bills-kept)). Months billed before v0.5.0 have no contract, market values or lines.

Attributes do not go to the long-term statistics of Home Assistant, so the sections of the bill are also sensors of their own, for charts and the statistics card. There are twelve, disabled by default: enable the ones you want on the device page. For this month and for last month: energy sale, fixed sale charges, transport and metering, system charges, excise and VAT. For each month they add up to the total of the bill. *Cost this month*, *Cost last month* and these twelve are totals that restart with every month, so the statistics keep one value per month.

The month that ends first after an update from v0.1.0 has its sections from then on; the last month billed by v0.1.0 has its total only, and its section sensors stay unknown until the next month change.

The GME account is a device with ten sensors: the average PUN of F0 (single band), F1, F2, F3 and F23, for this month and for last month, in EUR/kWh. Their attributes say which `month` the value refers to, how many `hours` it covers out of `expected_hours`, and whether it is `complete`. In the first days of a month a band may have no hours yet (no F1 on a Sunday): until it does, the sensor of this month shows last month's value, and its `month` attribute says so.

The official values are five devices, one per section of the bill, with the values in force today: the same ones the calculator uses, from the built-in table, the file of the Portale Offerte or the values published by Terna and ARERA. They are for display only: every supply computes its cost with the values its contract needs, whether you add them or not, and even if you later disable some of their sensors.

| Device | Sensors | Unit |
|---|---|---|
| Energy supply | Dispatching, Capacity market, CDispD, DispBT | EUR/kWh; DispBT in EUR/y |
| Regulated service (tutela) | Energy price PE (single band, F1, F23), Dispatching price PD, Equalisation price PPE, Marketing price PCV: all disabled by default | EUR/kWh; PCV in EUR/y |
| Transport and meter management | Fixed quota (σ1), Power quota (σ2), Energy quota (σ3); UC3, UC6 energy and UC6 power, disabled by default | EUR/y, EUR/kW/y, EUR/kWh |
| System charges | ASOS, ARIM; ASOS fixed quota for non-residents, disabled by default | EUR/kWh; fixed quota in EUR/y |
| Taxes | Excise, VAT rate | EUR/kWh, % |

The sensors disabled by default concern few supplies or change little: enable the ones you want on the device page. Every sensor has the same attributes:

- `valid_from` and `valid_to`: the period of the value;
- `source`: where the value comes from, that is the ARERA publication of the built-in table, the sheet of ARERA's tables of the maggior tutela and the workbook it was read from, the file of the Portale Offerte of the day it was read, or the Terna or ARERA document;
- `estimated`: `true` when that period is over and the value stands in for one not published yet, as the CDispD of the running month always does;
- `previous_value`, `previous_valid_from` and `previous_valid_to`: the period before, even when its value is the same.

The values of earlier periods are in the long-term statistics. The sensors update at midnight and when a downloaded file changes. Network losses are not among them: they are a fixed 10%, and the coefficient is part of the contract.

## Bills kept

Every supply keeps the bills of the months that ended: two years by default, from one year to ten, as set in **Months of bills to keep** on the supply screen. Each month keeps what it was billed with, as computed when it closed, never computed again: the contract, the energy by band, totals and sections, the market values used, every line and any warning. Lowering the number deletes the older months at once.

The **`electr_it_ha.get_bills`** action returns them, oldest first, followed by the running month so far. Call it from **Developer tools → Actions**, or from a script that asks for its response:

```yaml
action: electr_it_ha.get_bills
data:
  device_id: <the device of the supply>
  from: "2026-01-01"
  to: "2026-12-31"
```

`from` and `to` take any day of the month and can be left out. The response holds the `supply` (the name of the entry) and its `bills`, each with `month`, `status` (`billed`, `failed` or `running`), `problem`, `supplier`, `offer_name`, `offer_code`, `energy` (kWh in total and by band), `taxable`, `vat`, `total`, `sections`, `market`, `lines` and `warnings`. Amounts are in EUR, market values in EUR/kWh. What a month does not know is `null`: the contract, market values and lines of a month billed before v0.5.0, the detail of a month that could not be billed. The action only reads.

The GME account keeps the average PUN of every band, monthly, for the two years before the running month, whatever bands your contract uses: they are kept for a future comparison with other offers, and are not shown as sensors.

---

## Installation

### From the Marketplace (Home Assistant 2026.11 or later)

Since Home Assistant 2026.11 HACS is built in, as the Marketplace.

1. Open **Settings → Marketplace**, search for **electrITHA** and open its page, or select the **Open your Home Assistant instance** button above
2. Choose **Install**. If Home Assistant needs a restart, a repair says so.

### With HACS (Home Assistant 2026.8 to 2026.10)

1. In HACS search for **electrITHA** and download it
2. Restart Home Assistant

If the search does not find it, add the repository by hand: in the Marketplace choose **Add from link** and paste `https://github.com/giorgioparri/electr-it-ha`; in HACS open the menu, choose **Custom repositories** and add the same address with type **Integration**.

### Manual

1. Download `electr_it_ha.zip` from the latest [release](https://github.com/giorgioparri/electr-it-ha/releases/latest)
2. Extract it into `/config/custom_components/electr_it_ha/`
3. Restart Home Assistant

Requires Home Assistant 2026.8.0 or later.

---

## Configuration

**Settings → Devices & services → Add integration → electrITHA.** The first time you choose what to add: a supply, the GME account or the official values. Once the GME account and the official values exist, the integration goes straight to a new supply. The official values take one screen that only confirms, and have nothing to reconfigure.

A supply takes three screens:

1. **Supply contract** — look up the offer code printed on your bill (see [Finding the contract by offer code](#finding-the-contract-by-offer-code)), pick the offer from the list (see [Picking the offer from the list](#picking-the-offer-from-the-list)), or paste the contract as JSON (see [The contract](#the-contract), and [Writing the contract with an AI](#writing-the-contract-with-an-ai) to get it from your bill). Either way you see the JSON before going on: it is validated at once and every problem is listed.
2. **Supply and meters** — whether you are a resident, the committed power in kW, and one or more cumulative energy sensors that measure what you draw from the grid (kWh, Wh or MWh). Residence belongs to the supply, not to the offer: take it from the bill. It decides the excise allowance, which only residents up to 3 kW have (the first 150 kWh a month exempt, fewer above the threshold), and the fixed ASOS system charge, which only non-residents pay. If the offer found by code is for residents only, or for non-residents only, and the supply is of the other kind, the screen warns once: check the bill, and submit again to go on. **Billing** says how often the supplier bills and, every two months, which months go together (January–February or February–March): read the period on the bill. It only decides *Current bill* and *Last bill*; the monthly sensors stay monthly. Supplies set up before v0.2.0 are billed monthly until you choose otherwise with Reconfigure. **Months of bills to keep** says how many months of bills the supply keeps (see [Bills kept](#bills-kept)). While the official values are missing, a box checked by default adds them too, once the supply is created: they do not change its cost.
3. **Market values** — only the ones your contract is priced with. For each, choose an entity or type a fixed number in €/kWh. An entity may report €/kWh or €/MWh. The PUN sensors of the GME account, if you added it, are already filled in. Dispatching, capacity market and CDispD can be left empty: the published values are used. This screen is skipped when the contract needs none.

To change anything later use **Reconfigure** on the integration entry. A menu opens:

- **Correct the contract in force** — the same three screens, with the current values. A correction applies to the whole period of that contract, the month still waiting for its values included when it belongs to it.
- **Supply and meters** — the supply screen alone: residence, power, billing, months of bills to keep, meters.
- **Schedule a change of contract** — see [Changing contract](#changing-contract).
- **Edit the change scheduled** and **Cancel the change scheduled**, while there is one.

### Changing contract

When you switch supplier, or your supplier moves you to another offer, prepare the change before it happens: choose **Schedule a change of contract**, the month it takes effect from, the new contract, how it is billed and its market values. Until then the cost is computed with the contract in force; from the first day of that month with the new one, with nothing else to do. A change of supplier always takes effect on the first of a month.

- The new contract is found the same three ways: by offer code, from the list, where only the offers on sale are shown, or pasted as JSON.
- The earliest month you can choose is the one still waiting for its values, if any, or else the running month: a change you forgot to schedule can still start from there. A month already billed is never billed again.
- Each month is billed with the contract in force in it: the month that ended keeps the old contract while it waits for its values.
- The change closes the billing period of the old contract: *Last bill* holds the old contract's last months, *Current bill* starts with the new one.
- One change at a time: to replace it, edit it. Once its month has started, it is the contract in force.

### The GME account

1. Register for the GME API at [https://api.mercatoelettrico.org/users/RegistrationForm/RegistrationRequest](https://api.mercatoelettrico.org/users/RegistrationForm/RegistrationRequest) and follow GME's instructions to accept its terms of use. This takes signing a document and sending it back to GME; see the note below if anything about the signature gets rejected. GME then emails you a username and a temporary password.
2. The temporary password cannot be used as is: change it first at GME's own password portal, [https://api.mercatoelettrico.org/users/](https://api.mercatoelettrico.org/users/), then use the new one in the next step. GME requires changing the password again every 6 months, and gives no advance warning; the signal is the reauthentication prompt described below.
3. Add the integration again and choose **The GME account**. The credentials are checked by logging in.
4. Add your supplies: the PUN fields are already filled in with the sensors of the GME account. For a supply you configured before, open **Reconfigure** and choose them in place of the values it has.

The first time, the integration downloads the PUN of last month and of this month so far; then only the days missing, usually once a day after 14:00, when GME has published tomorrow's prices. The prices are kept in your Home Assistant. If GME refuses the saved credentials — the password expired after 6 months, or was changed on purpose — Home Assistant shows a reauthentication prompt where you change it at the password portal above and enter it again.

The terms of use of the GME API allow personal use only, and ask that the source be cited: every sensor of the GME account carries the attribution *Source: Gestore dei Mercati Energetici S.p.A.*

> **A note on registration.** GME's registration asks for a signed terms-of-use document, digitally or on paper with an ID copy, sent to GME's dedicated certified-mail (PEC) address, `gme@pec.mercatoelettrico.org`, or, if you don't have a PEC, to its ordinary email address for this purpose, `posta.gme@mercatoelettrico.org`. A digital signature a PDF reader marks as valid is not necessarily enough: GME can still refuse it if it is not a qualified signature (for example CAdES/PAdES from an accredited certifier, of the kind an Italian electronic ID card, CIE, can produce). If that happens, GME's reply states the reason and offers the alternative: resend with a valid digital signature, or sign on paper with an ID copy, either way to one of the two addresses above. In practice, registration took about a week end to end: the request, one rejected signature, a resubmission, and the credentials arriving a few days later.

### Finding the contract by offer code

Every bill prints the code of the offer it applies, in the box that describes the offer: 32 letters and digits. Choose **Look up the offer code** and type it; spaces and letter case do not matter. A few offers were republished with only the letter case of their code changed: then the code exactly as you typed it wins, otherwise the one still on sale. If the offer is among those published on the [Portale Offerte](https://www.ilportaleofferte.it) of ARERA and Acquirente Unico, the next screen shows its contract as JSON, ready to check and confirm.

The offers come from the open data of the Portale, which publishes every offer on sale in a file a day. A workflow of this repository converts that file once a day and keeps the result in the `offers/` folder of the [`market-data`](https://github.com/giorgioparri/electr-it-ha/tree/market-data) branch, split into 256 files by the hash of the offer code. Offers that leave the Portale stay in the archive, which starts on 1 January 2022, so a bill from a past year can still be found. The integration downloads only the file that can hold the code you type, a few hundred KB, only while you set up a supply, and keeps it in memory for ten minutes.

**Check the contract against your bill.** The Portale holds what suppliers state, not what they bill:

- **Network losses.** The Portale does not say whether losses are billed, nor how. When the offer states no coefficient, the standard 1.10 is assumed, billed in the price (`index.loss_method` `price`). If your bill shows losses as separate kWh lines, set `energy`; if it bills none, set the coefficient to `1.0`.
- **The same code, other prices.** Suppliers can update an offer under the same code: the file keeps its latest version. If your bill shows different prices, correct them before going on.
- **Partial offers** are converted to the closest contract the model can hold, and the screen lists what is missing: regulated PCV or PPE components, Peak/Off-Peak bands (one averaged price), consumption tiers (the default price), the regulated PD dispatching (CdispD in its place), fees per kW. A component the supplier states at zero costs nothing: it is listed in the `notes` and does not make the offer partial.
- **Unsupported offers** — FLAT, mixed fixed and variable, all-inclusive, indexed to something other than the PUN, or to a sum of indices — give no contract: paste it as JSON instead.
- Prices per kWh and fees per year are summed whatever the Portale files them under, and the `notes` of the contract list the components they come from. Data the supplier sent wrong is passed on as it is.

If the code is not found, the Portale never published that offer, or it left before the archive starts: paste the contract as JSON, or have an AI write it (see [Writing the contract with an AI](#writing-the-contract-with-an-ai)).

### Picking the offer from the list

When the bill is not at hand, choose **Pick the offer from the list**. Three lists follow, each with a search box: type part of a name to narrow it down.

1. **The supplier.** Suppliers are listed by the domain of their website, as the Portale gives it, with how many offers they have and how many are on sale. When two suppliers share a domain, or the Portale gives none, the VAT number tells them apart: it is printed on your bill. A few suppliers with no website carry their name instead, and those known to have ceased say so.
2. **The offer.** The offers of that supplier, on sale first, then the withdrawn ones from the most recent, with the last day they were seen.
3. **The version.** Suppliers often publish an offer again under a new code, with other prices, and keep its name: the Portale counts hundreds of versions for some offers. Each version shows when it was on sale and its code, then only what sets it apart from the other versions: the kind of price, the time bands, whether it is for residents or non-residents only, whether it is sold with gas. What all the versions share is written once, above the list. Pick the one that was on sale when you signed, or the one whose code is on your bill. With a single version this list is skipped.

The contract of the version picked then fills the same screen as a code typed, with the same checks against your bill. Offers that cannot be converted to a contract are not listed.

The list is kept by the same workflow as the offers, in the `offers/suppliers/` folder of the [`market-data`](https://github.com/giorgioparri/electr-it-ha/tree/market-data) branch: one file with the suppliers, a few tens of KB, and one per supplier with its offers, without contracts. The integration downloads the first and the one of the supplier you pick, only while you set up a supply.

### The contract

The contract holds only what the supplier decides. Everything regulated comes from the integration.

```json
{
  "schema_version": 1,
  "supplier": "My supplier",
  "offer_name": "My offer",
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

| Field | Meaning |
|---|---|
| `price_type` | `indexed` (PUN plus spread), `fixed`, or `regulated` (servizio di tutela) |
| `time_bands` | `mono`, `f1_f23` or `f1_f2_f3` |
| `index` | Only for `indexed`. `coefficient` multiplies the PUN to account for network losses: `1.10` when the contract says the PUN is increased by the losses (λ = 10%), `1.0` when it is not |
| `index.loss_method` | How the losses show up on the bill: `energy` (default) adds separate lines of loss kWh, rounded to the kWh in each band; `price` bills the PUN already multiplied by the coefficient. If your bill lists a PUN much higher than the GME average, it is `price` |
| `energy_price` | €/kWh by band, losses included, with keys `f0`, or `f1` and `f23`, or `f1`, `f2`, `f3`. For `indexed` it is the spread; for `fixed` the full price; absent for `regulated` |
| `dispatching.mode` | `cdispd` (the monthly CDispD passed through), `regulated` (dispatching billed on kWh plus losses), `fixed` (a value set by the supplier, in `fixed_value`), `included` (inside the energy price), `tutela` (regulated service) |
| `dispatching.capacity_market` | `true` when the capacity market is a separate line |
| `disp_bt` | `true` when the DispBT component is billed |
| `fixed_fee_eur_year` | The supplier's fixed fee, in € per year |
| `energy_fee_eur_kwh` | A supplier fee per kWh on top of the energy price |
| `green_energy` | `{"eur_kwh": …, "eur_year": …, "optional": …}` or `null` |
| `discounts`, `notes` | Stored and shown; discounts are not applied yet |

The model follows the layout that suppliers use to publish their offers on the ARERA Portale Offerte, so any offer on sale can be described with it.

### Writing the contract with an AI

When the offer code is not found, an AI chat (Claude, ChatGPT, Gemini and the like) can write the contract from your documents. In a new chat attach your latest bill and, if you have them, the contract or the scheda sintetica of the offer **in the version you signed**: the one on the supplier's website today may carry other prices. Then paste the prompt below. A bill carries your name, address and POD, which the AI does not need: you can black them out first.

<!-- ai-prompt:start -->
```text
Read the documents of the electricity supply I attach (a bill, and if available the contract or the scheda sintetica of the offer) and fill in the contract below for the electrITHA integration of Home Assistant. Answer with the JSON only, no comments.

{
  "schema_version": 1,
  "supplier": "Supplier name",
  "offer_name": "Offer name",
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

Rules:
- Use only what the documents say. If something is missing, do not make it up: use the default given below and write in "notes" what you assumed. Write any doubt in "notes" too.
- Prices in €/kWh, VAT excluded, numbers with a decimal point: divide €/MWh by 1000 and c€/kWh by 100.
- Report only what the supplier decides. Leave out everything regulated: the PUN, transport and meter, system charges (ASOS, ARIM), excise, VAT, the dispatching and capacity market values.
- "supplier": the supplier's name. "offer_name" and "offer_code": as printed, null if missing. The offer code has 32 letters and digits, in the box that describes the offer.
- "price_type": "indexed" if the energy price follows the PUN (PUN Index GME) plus a spread; "fixed" if it is a fixed price per kWh; "regulated" only for the servizio di maggior tutela or di tutela della vulnerabilità, with prices set by ARERA.
- "time_bands" says how the energy price changes, not how consumption is metered: "mono" one price (F0), "f1_f23" two prices (F1 and F23, that is F2 plus F3), "f1_f2_f3" three prices. If the PUN is applied band by band it is "f1_f2_f3", even when the spread is the same in every band.
- "index", only for "indexed", otherwise null. "name" is always "pun_index_gme". "period" is "monthly" with the average of the month, "bimonthly" or "quarterly" with the average of two or three months. "coefficient" is 1.1 if the PUN is increased by network losses (λ = 10%), 1.0 if losses are not billed. "loss_method" is "energy" if the bill charges losses as extra kWh at the PUN price (loss lines, or more kWh billed than consumed), "price" if the PUN on the bill is already multiplied by the coefficient (higher than the GME average, or written as PUN × 1.1). If you cannot tell, "price" and a note.
- "energy_price": the keys follow "time_bands": "f0" for "mono"; "f1" and "f23" for "f1_f23"; "f1", "f2" and "f3" for "f1_f2_f3". For "indexed" it is the spread added to the PUN, as printed (0 if there is none); for "fixed" the whole price; null for "regulated".
- "dispatching": "mode" is "cdispd" if dispatching is a single charge per kWh equal to the month's CDispD (prezzo di dispacciamento); "regulated" if it is the dispatching charges set by Terna and ARERA (TIDE, delibera 111/06), usually billed on the kWh consumed plus losses; "fixed" if it is a fixed value set by the supplier, written in "fixed_value" (null in every other case); "included" if the contract says it is included in the energy price; "tutela" with "regulated" and only with it. "capacity_market" is true only if the amounts on the bill include a line for the capacity market (mercato della capacità), with its own price and amount, otherwise false. Notices about ARERA updates or resolutions are not enough.
- "disp_bt": false only if the contract excludes the DispBT component; true in every other case, and if the documents never mention it write a note.
- "fixed_fee_eur_year": the supplier's fixed fee (commercializzazione or vendita, in the spesa per la materia energia) in € per year, as the offer states it (offer box, scheda sintetica or economic conditions): if it is monthly multiply it by 12. Do not work it out from the bill: the monthly price of the spesa per la vendita printed on the bill is an average over the period that includes other components too, and is not the supplier's fee. If you only have the bill, use that monthly price multiplied by 12 and write a note that it must be checked against the offer. Not the fixed fee of transport, which is regulated. null if there is none.
- "energy_fee_eur_kwh": a supplier charge per kWh on a separate line, on top of the energy price and the spread; null if there is none.
- "green_energy": null, or {"eur_kwh": number or null, "eur_year": number or null, "optional": true or false} if there is a paid green energy option.
- "discounts": [] or the list of discounts, each {"name": text, "kind": "per_kwh", "per_year", "percent" or "one_off", "value": number, "condition": text or null, "valid_months": number of months or null}.
- "notes": a list of short sentences, [] if there are none.
```
<!-- ai-prompt:end -->

Paste the answer in **Paste the contract (JSON)** and check it against your bill, starting from the `notes`, where the AI writes what it assumed. The fixed fee is the value a bill tells least well: the monthly price of the spesa per la vendita printed on it is an average of the period, so with the bill alone the fee can be slightly off, and the notes say so. The prompt was tried on two of the bills the calculator is tested against: on the first every value came out as on the bill; on the second every value but the fixed fee, which that bill does not print.

### Market values

| Name | Needed when |
|---|---|
| PUN by band | `price_type` is `indexed`: the monthly average PUN Index GME for each band of the contract, as GME publishes it — not multiplied by the losses, which the contract applies |
| Dispatching | `dispatching.mode` is `regulated` |
| Capacity market | `dispatching.capacity_market` is `true` |
| CDispD | `dispatching.mode` is `cdispd` |

They change every month. For the PUN the simplest source is the GME account. Otherwise point each value to an entity that already has it in your Home Assistant (any sensor with the monthly average by band, in €/kWh or €/MWh), or type the value from your latest bill and update it when it changes. Some bills print the PUN already multiplied by 1.10: in that case divide it by 1.10 before typing it, or the losses are counted twice.

Dispatching, capacity market and CDispD can be left empty: the integration then uses the values Terna and ARERA publish.

| Value | Published by | How often |
|---|---|---|
| Dispatching | Terna: the dispatching charge for household customers (TIDE) | Every quarter, around the middle of the month before |
| Capacity market | Terna: the off-peak unit charge | Every quarter, around the middle of the month before |
| CDispD | ARERA: the prices of the free market for household customers | Every month, after the month it refers to |

A workflow of this repository reads these publications once a day, checks them and keeps them in `market_values.json` on the [`market-data`](https://github.com/giorgioparri/electr-it-ha/tree/market-data) branch. The integration downloads that file once a day and keeps the last good copy in your Home Assistant; it also ships a copy of its own, so it works from the first start. Of the copies it has, it uses the most recently updated.

While a month runs, a value not yet published for it is replaced by the last one published, and the figures are marked `estimated`. If no download works for three days, Home Assistant shows a repair saying since when; it goes away by itself at the first download that works. An entity or a number you set takes the place of the published value.

At the month change, last month is billed with the values of that month. An entity that reports its `month`, as the GME account sensors do, is used only once it refers to that month and is complete; for a sensor of this month, its last-month twin is used. Other entities and fixed numbers are used as they are at that moment. If the right values are still missing after three days, the month is billed with what is available and the log says so. When one of them is a published value the wait is fifteen days, because ARERA publishes the CDispD of a month only after it ends.

### Energy dashboard

In **Settings → Dashboards → Energy**, on your grid consumption source choose **Use an entity with current price** and select *Price of the next kWh*. Fixed charges are not part of the Energy dashboard: they are in *Fixed cost per day* and in *Cost this month*.

---

## How the cost is computed

The calculator rebuilds a bill: every component is a line, each line is rounded to the cent, VAT is computed line by line. Regulated per-kWh components are billed in one line for as long as the tariff does not change; fixed and power charges by the month; excise month by month, on metered kWh only.

Regulated values — transport and metering, system charges, the regulated service prices, excise and VAT — come from a table built into the integration, one value per quarter, checked by hand against ARERA's publications. Two workflows of this repository also keep `regulated_values.json` on the [`market-data`](https://github.com/giorgioparri/electr-it-ha/tree/market-data) branch, one value per quarter, each reading its source twice a day. One reads ARERA's tables of the economic conditions of the Servizio di maggior tutela, which ARERA publishes in the last days of the quarter before: the regulated service prices, transport and metering, and the system charges, everything but the taxes. Its values are checked against ARERA's own totals and, for the quarters the built-in table covers, against the table; every workbook whose content changes is kept in the `arera-smt/` folder, since ARERA removes the old ones. The other reads the file of parameters the Portale Offerte publishes for the yearly cost of the offers, which also holds excise and VAT; every raw file whose content changes is kept in the `portale-parameters/` folder, since the Portale's own archive has gaps. Where both give a quarter a value, ARERA's wins: on the first days of a quarter the Portale may still show the quarter before. The integration downloads that file once a day, keeps the last good copy and ships one of its own, like the market values. Where the built-in table has a value it wins; the file covers the quarters the table does not. Past the last value known the last one stands in: the figures of this month are marked `estimated`, and a month that ended waits up to fifteen days for its own values before it is billed with the last ones, as the log then says. If no download works for three days, Home Assistant shows a repair.

It is tested against real bills:

| Bill | Result |
|---|---|
| Indexed to PUN by band, 10% losses, regulated dispatching and capacity market, 6 kW | Taxable amount, VAT and total match to the cent |
| Indexed to PUN with losses in the price, plus spread and CDispD, two months across a tariff change, 5 kW | Every section, VAT and total match to the cent |
| Regulated service, two bands, 3 kW, summary only | Each section within one cent; excise not checked |

A bill of two months is the sum of the bills of its two months, each computed as above. Two limits follow. VAT is rounded on each line of each month rather than on the whole period, so the total can differ from the supplier's by a cent. And periods that do not start on the first of a month (6 July to 5 September, say) are not modelled: the sensors then add up calendar months, which is close to the bill but not the same.

The energy between two readings of a meter goes to the time band in force when the second reading arrives: with a meter that reports every few minutes the error is a few minutes of consumption at each band change.

---

## Changelog

See [CHANGELOG.md](https://github.com/giorgioparri/electr-it-ha/blob/HEAD/CHANGELOG.md) for the full version history.

---

## License

GPL-3.0-or-later — see [LICENSE](https://github.com/giorgioparri/electr-it-ha/blob/HEAD/LICENSE)

## Disclaimer

This is an unofficial integration. The figures it shows are estimates meant to help you understand your consumption: the only amount you owe is the one on your supplier's bill. Regulated values are transcribed from ARERA publications; the values approved by the Authority result only from its official acts. PUN data downloaded with a GME account: Source: Gestore dei Mercati Energetici S.p.A. Dispatching, capacity market and CDispD: values published by Terna S.p.A. and by ARERA, the latter reused under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/); `market_values.json`, which collects them, is distributed under the same licence. Offers: open data of the Portale Offerte (ARERA, Acquirente Unico), made available in open form under Italian Legislative Decree 33/2013 and reused citing the source; the `offers/` folder holds them as converted by electrITHA, which may differ from what the suppliers bill. Regulated values in `regulated_values.json`: values published by ARERA in the economic conditions of the Servizio di maggior tutela, reused under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) like the workbooks in `arera-smt/`, and open data of the Portale Offerte, under the same terms as the offers, like the files in `portale-parameters/`; the file is distributed under CC BY-SA 4.0.

## Acknowledgments

The official values devices take their idea from the ARERA and Portale Offerte devices of [bolletta](https://github.com/Sanji78/bolletta) by Sanji78.

Built with the assistance of [Claude](https://claude.ai) by Anthropic.
