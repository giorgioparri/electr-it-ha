# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.6.0] - 2027-01-02

### Added

- Fixed-price contracts whose bill charges the network losses on separate lines: add `"energy_price_losses": "energy"` to the contract and enter the price without losses, as the bill prints it. The bill lines then match yours. If you had entered the price multiplied by 1.1, put the printed one back. Contracts without this field are computed as before ([#48](https://github.com/giorgioparri/electr-it-ha/issues/48)).
- Dispatching billed at the quarterly PD set by ARERA, on the kWh drawn without the losses: set `dispatching.mode` to `pd`. There is no value to enter, and it follows the quarter by itself. If you worked around it with `cdispd` and the PD as its value, or with the PD divided by 1.1, switch to `pd` ([#49](https://github.com/giorgioparri/electr-it-ha/issues/49)).

### Changed

- The documentation explains how to tell CDispD, PD and regulated dispatching apart on a bill.
- The copies of the official values shipped with the integration, used until the first download works, now include the first quarter of 2027.

### Fixed

- The repair shown when the regulated values cannot be downloaded now says that they come from ARERA as well as from the Portale Offerte.

## [0.5.2] - 2026-12-17

### Changed

- electrITHA now requires Home Assistant 2026.9.0 or later. If yours is older, update Home Assistant first: the Marketplace and HACS will not install this version on it.

## [0.5.1] - 2026-12-12

### Changed

- The documentation is split in three, in English and Italian: the README keeps what the integration does, how to install it and the first steps; [DOCS.md](https://github.com/giorgioparri/electr-it-ha/blob/HEAD/DOCS.md) holds the full guide, with the contract, the prompt for an AI chat, the sensors, the bills kept and how the cost is computed; [BILL.md](https://github.com/giorgioparri/electr-it-ha/blob/HEAD/BILL.md) is new, and explains every line of the bill, from PUN to UC6, ASOS and ARIM, on the free market and in the regulated service, and where to find it in Home Assistant. From this version on, corrections to the documentation reach you without waiting for a release.
- The contract screen and the message for an offer code not found point to the documentation for the AI prompt, and the **Documentation** link on the integration page opens DOCS.md.

## [0.5.0] - 2026-12-12

### Added

- Bills kept: each supply now keeps two years of bills instead of three months, every month with the contract it was billed with, the market values used and every line of the bill. Choose how many months with **Months of bills to keep** on the supply screen, from one year to ten; lowering it deletes the older months at once.
- *Cost this month* and *Cost last month* show the contract (`supplier`, `offer_name`, `offer_code`), the market values used (`market`) and every line of the bill (`lines`); *Current bill* and *Last bill* show the `offer_codes` of the contracts of their months. Lines and market values are not written to the Home Assistant database.
- The **`electr_it_ha.get_bills`** action returns the bills kept by a supply, from one month to another, followed by the running month so far: call it from Developer tools → Actions or from a script.
- The GME account keeps the monthly average PUN of every band for two years, for a future comparison with other offers.
- Changing contract: **Reconfigure** now opens a menu to correct the contract in force, change the supply and its meters alone, or schedule a change of contract from the first of a month, then edit or cancel it. Until that month the cost is computed with the contract in force, from then on with the new one, with nothing else to do; the month that ended keeps the old contract while it waits for its values, and the change closes the old contract's billing period. The list of offers shows only those on sale for a new contract.

### Fixed

- A zero is no longer shown as -0.0 in sensors and attributes, as happened with a negative price, such as a negative PUN, on a month with no consumption in that band.

## [0.4.0] - 2026-12-11

### Added

- The contract can now be picked from a list, when the bill is not at hand: choose **Pick the offer from the list**, then the supplier, the offer and, when the offer has more than one, the version. Each list has a search box. Suppliers are listed by the domain of their website, with the VAT number printed on the bill when that is not enough to tell them apart; offers on sale come first, and withdrawn ones show the last day they were seen; each version shows when it was on sale and its code, then only what sets it apart from the other versions, with what they all share written once above the list. The contract then fills the same screen as a code typed, to be checked against the bill. Looking up the offer code works as before.

### Fixed

- An offer is no longer imported as partial only because the supplier states a component at zero, such as a fee of 0 EUR/kW or a dispatching item at 0 EUR/kWh: the component is listed in the contract's notes. The archive of offers is converted again: looking the offer code up again gives the complete contract.

## [0.3.1] - 2026-12-09

### Changed

- The regulated service prices (PE, PD, PPE), transport and metering and the system charges of a new quarter are now read from ARERA's tables of the maggior tutela as soon as ARERA publishes them, usually a few days before the quarter starts, instead of waiting for an update of the integration; excise and VAT still come from the Portale Offerte. Nothing to do: they are downloaded with the other official values, and the `source` of an official value read from those tables now names ARERA's sheet and workbook.
- The copies of the official values shipped with the integration are up to date, with ARERA's values from July 2024: they are used only until the first download works, so a new installation that cannot reach GitHub starts from them instead of from November's.

## [0.3.0] - 2026-11-29

### Added

- Official values: five devices, one per section of the bill (energy supply, regulated service, transport and meter management, system charges, taxes), with 21 sensors showing the values in force today: dispatching, capacity market, CDispD, DispBT, the regulated service prices, transport and metering, UC3 and UC6, ASOS and ARIM, excise and VAT. Add them from the **What to add** menu, or with the box, checked by default, that the supply screen shows while they are missing. They are for display only: the cost of every supply is computed the same way whether you add them or not, and even if you disable some of their sensors.
- Each official value says where it comes from (the built-in table, the file of the Portale Offerte of a given day, Terna or ARERA), the period it is valid for, whether it is an estimate, and the value of the period before. Earlier values are in the long-term statistics.
- The sensors that concern few supplies or change little start disabled: the regulated service prices, the fixed quota for non-residents, UC3 and UC6. Enable them on the device page.

### Changed

- Adding the GME account or the official values when they already exist now ends with the same message for both: there can be only one.

## [0.2.0] - 2026-11-29

### Added

- When the offer found by code is for residents only, or for non-residents only, and the supply is of the other kind, the supply screen warns once: check your bill, and submit again to go on. Residence belongs to the supply: the README now explains what it decides (the excise allowance for residents up to 3 kW, the fixed system charge for non-residents).
- The sections of the bill are also sensors, for charts and long-term statistics: energy sale, fixed sale charges, transport and metering, system charges, excise and VAT, for this month and for last month. They are twelve and disabled by default: enable the ones you want on the device page.
- Supplies billed every two months: choose **Billing** on the supply screen (monthly, January–February pairs or February–March pairs). Two new sensors, *Current bill* and *Last bill*, add up the months of the billing period; for a monthly supply they match the month. A two-month bill can differ from the supplier's by a cent of VAT, and periods that do not start on the first of a month are not modelled. Supplies set up before this version stay monthly: change it with Reconfigure.
- *Cost last month* now has the subtotals by section among its attributes, like *Cost this month*. The month billed before this update has its total only: the sections appear from the next month change.

### Changed

- Regulated values no longer stop at 2026. The quarters the built-in table does not cover come from the parameters the Portale Offerte publishes, collected twice a day by a workflow of the repository into `regulated_values.json` on the `market-data` branch and downloaded once a day, with a copy shipped. Where the built-in table has a value it wins. Past the last value known the last one stands in and the figures are marked `estimated`; a month that ended waits up to fifteen days for its own values. A repair is shown when the file cannot be downloaded for three days. The regulated service prices are not published there: regulated-service contracts still need an update of the integration for each quarter.
- *Cost last month* now goes to long-term statistics, one value per month.
- electrITHA is now in the default catalog of the Marketplace and of HACS: search for it by name, no need to add the repository by link any more. If you added it by link, nothing changes for you.

## [0.1.0] - 2026-11-24

### Added

- First release: the cost of the electricity drawn from the grid under an Italian household supply contract, computed from your own meters.
- Six sensors per supply: price of the next kWh (VAT included, ready for the Energy dashboard), fixed cost per day, cost of the month so far, cost of last month, grid energy of the month by time band, and the time band in force.
- Contracts indexed to the PUN (with or without the loss multiplier), at a fixed price, or in the regulated service; single band, two bands or three bands; dispatching as CDispD, regulated, fixed or included, with or without a separate capacity market line.
- Network losses are billed the way your supplier does: as separate lines of loss kWh (`index.loss_method` `energy`, the default) or inside the PUN price (`price`). Check which one your bill uses: with the wrong one the energy part can be off by a few cents.
- The contract is pasted as JSON and validated on the spot; supply, meters and the source of each market value (an entity or a fixed number, in €/kWh or €/MWh) are chosen in the UI and can be changed at any time with Reconfigure.
- One or more grid import meters in kWh, Wh or MWh: their increases are added together and split into F1, F2 and F3, Italian national holidays included.
- Regulated values for every quarter of 2026 are built in: transport and metering, UC3 and UC6, ASOS and ARIM, DispBT, regulated service prices, excise and VAT. For a date outside 2026 the sensors become unknown and say why.
- The bill calculator is tested against real bills: two match to the cent, a third within one cent per section.
- The PUN by band can be downloaded from the official GME API with your own GME account, added once and shared by every supply: ten sensors with the average PUN of this month and last month, suggested in the config flow.
- The GME account screens explain that the temporary password GME emails cannot be used as is, link to GME's password portal to change it, and say that it must be renewed every 6 months; a reauthentication prompt is shown whenever GME refuses the saved password.
- Dispatching, capacity market and CDispD do not need to be typed: when their field is left empty, the values published by Terna (every quarter) and ARERA (every month) are used. A workflow of the repository collects them once a day into `market_values.json` on the `market-data` branch; the integration downloads that file once a day, keeps the last good copy in Home Assistant, and ships a copy of its own. While a month runs, a value not yet published for it is replaced by the last one published, and the figures are marked `estimated`.
- A repair is shown when the published values cannot be downloaded for three days; it goes away by itself at the first download that works.
- A month that ends is billed with the market values of that month: sensors that report their month, like those of the GME account, are used once they refer to it and are complete. It waits up to three days for them, or up to 15 days for a published value, since ARERA publishes the CDispD of a month only after it ends; then it is billed with the last values available.
- A supply can be set up from the offer code printed on the bill: the integration looks it up among the offers of the ARERA Portale Offerte and fills the contract screen with it, to be checked against the bill before going on. The first screen of a supply now asks whether to look up the code or paste the JSON; reconfiguring a supply starts from the same choice.
- Offers that cannot be converted fully are imported as the closest contract, with the list of what is missing; offers the contract model cannot hold say why, and the JSON can still be pasted by hand.
- The Portale does not say how network losses are billed: when an offer states no coefficient, the standard 1.10 in the price is assumed and the contract says so in its notes. Check it against your bill.
- A workflow of the repository converts the daily file of the Portale into the `offers/` folder on the `market-data` branch, keeping the offers that leave the Portale, back to 1 January 2022. The folder is split into 256 files by the hash of the offer code: a lookup downloads only the file that can hold the code typed, a few hundred KB, so it is quick and light on memory even on a small Raspberry Pi.
- A few offers were republished with only the letter case of their code changed: the lookup picks the code exactly as typed, otherwise the one still on sale, otherwise the one seen last.
- If you installed v0.1.0-beta.6, update: it downloads the whole archive as one `offers.json` (over 70 MB, several hundred MB of memory while you set up a supply), which is no longer updated since v0.1.0-beta.7 and will be removed with this release.
- If the offer code is not found, the README has a prompt for an AI chat that writes the contract from your bill and, if you have them, the offer documents: paste its answer in the contract screen and check it against the bill, starting from the notes the AI writes.
- The README explains how to install from the Marketplace built into Home Assistant 2026.11, and with HACS on Home Assistant 2026.8 to 2026.10.
- English and Italian.

[Unreleased]: https://github.com/giorgioparri/electr-it-ha/compare/v0.6.0...HEAD
[0.6.0]: https://github.com/giorgioparri/electr-it-ha/compare/v0.5.2...v0.6.0
[0.5.2]: https://github.com/giorgioparri/electr-it-ha/compare/v0.5.1...v0.5.2
[0.5.1]: https://github.com/giorgioparri/electr-it-ha/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/giorgioparri/electr-it-ha/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/giorgioparri/electr-it-ha/compare/v0.3.1...v0.4.0
[0.3.1]: https://github.com/giorgioparri/electr-it-ha/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/giorgioparri/electr-it-ha/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/giorgioparri/electr-it-ha/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/giorgioparri/electr-it-ha/releases/tag/v0.1.0
