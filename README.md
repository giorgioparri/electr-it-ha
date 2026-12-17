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

The full guide is in **[DOCS.md](https://github.com/giorgioparri/electr-it-ha/blob/HEAD/DOCS.md)**.

---

## What it does

- **Price of the next kWh**, VAT included, for the time band in force — ready for the Energy dashboard
- **Cost of the month so far**, **cost of last month** and **the bill** of the billing period, monthly or every two months, computed like a bill: one line per component, each rounded to the cent, VAT line by line
- **Fixed cost per day**: what the supply costs with no consumption
- **Time bands F1 / F2 / F3** with national holidays, and one or more meters added together
- **Your contract** found by the offer code printed on the bill, picked from the list of the offers of the Portale Offerte, or pasted as JSON; a change of supplier can be scheduled ahead
- **PUN from GME** with your own GME account, **dispatching, capacity market and CDispD** downloaded with no account, **regulated values** downloaded every quarter
- **Bills kept** for two years by default, every month with its contract and every line of the bill, and **official values** grouped like the sections of the bill
- English and Italian

## Before you start

- **During the month the figures are estimates.** Most indexed contracts bill the *monthly average* of the PUN by time band, which is final only when the month ends.
- **Household customers in low voltage only.** Residents and non-residents, any committed power.
- **Not applied yet:** discounts, optional green energy, time-limited prices, consumption tiers, Peak/Off-Peak bands.
- **Check the contract against your bill.** The Portale Offerte holds what suppliers state, not what they bill.
- **The GME account is optional.** GME's API is free but personal, and registering takes about a week: without an account you can take the PUN from any entity you already have, or type it in.
- Unofficial project, not affiliated with ARERA, GME, Acquirente Unico, Terna or any supplier.

---

## Installation

### From the Marketplace (Home Assistant 2026.11 or later)

Since Home Assistant 2026.11 HACS is built in, as the Marketplace.

1. Open **Settings → Marketplace**, search for **electrITHA** and open its page, or select the **Open your Home Assistant instance** button above
2. Choose **Install**. If Home Assistant needs a restart, a repair says so.

### With HACS (Home Assistant 2026.9 to 2026.10)

1. In HACS search for **electrITHA** and download it
2. Restart Home Assistant

If the search does not find it, add the repository by hand: in the Marketplace choose **Add from link** and paste `https://github.com/giorgioparri/electr-it-ha`; in HACS open the menu, choose **Custom repositories** and add the same address with type **Integration**.

### Manual

1. Download `electr_it_ha.zip` from the latest [release](https://github.com/giorgioparri/electr-it-ha/releases/latest)
2. Extract it into `/config/custom_components/electr_it_ha/`
3. Restart Home Assistant

Requires Home Assistant 2026.9.0 or later.

---

## Getting started

1. **Settings → Devices & services → Add integration → electrITHA**, and choose a supply.
2. **Supply contract**: type the offer code printed on your bill, or pick the offer from the list. Check the contract shown against your bill before going on.
3. **Supply and meters**: residence and committed power, as on the bill, how often you are billed, and the energy sensors that measure what you draw from the grid.
4. **Market values**: for an indexed contract, where the PUN comes from. Leave dispatching, capacity market and CDispD empty to use the published values.
5. In the Energy dashboard, use *Price of the next kWh* as the price of your grid consumption.

Optional: add **the GME account** to have the PUN downloaded, and **the official values** to see the regulated values in force. To change a contract, a meter or schedule a change of supplier, use **Reconfigure**.

## Documentation

**[DOCS.md](https://github.com/giorgioparri/electr-it-ha/blob/HEAD/DOCS.md)** has everything else:

- configuration, the GME account and Reconfigure
- the contract: the offer code, the list, the JSON format and a prompt to have an AI write it from your bill
- changing contract, and the market values
- every sensor and attribute, and the bills kept with the `get_bills` action
- how the cost is computed, its limits, and the sources of the data

**[BILL.md](https://github.com/giorgioparri/electr-it-ha/blob/HEAD/BILL.md)** explains **your bill, line by line**: what each item you pay is, from PUN to UC6, ASOS and ARIM, on the free market and in the regulated service, and where to find it in Home Assistant.

---

## Changelog

See [CHANGELOG.md](https://github.com/giorgioparri/electr-it-ha/blob/HEAD/CHANGELOG.md) for the full version history.

---

## License

GPL-3.0-or-later — see [LICENSE](https://github.com/giorgioparri/electr-it-ha/blob/HEAD/LICENSE)

## Disclaimer

This is an unofficial integration. The figures it shows are estimates meant to help you understand your consumption: the only amount you owe is the one on your supplier's bill. Data from ARERA, GME, Terna and the Portale Offerte are used under their own terms, listed in [DOCS.md](https://github.com/giorgioparri/electr-it-ha/blob/HEAD/DOCS.md).

## Acknowledgments

The official values devices take their idea from the ARERA and Portale Offerte devices of [bolletta](https://github.com/Sanji78/bolletta) by Sanji78.

Built with the assistance of [Claude](https://claude.ai) by Anthropic.
