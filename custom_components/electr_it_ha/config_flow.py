# SPDX-License-Identifier: GPL-3.0-or-later
"""Config flow for electrITHA.

The first screen asks what to add: a supply, and the GME account and the
official values as long as they are missing. With both there, it goes
straight to a supply.

A supply takes three screens, the same for first setup and reconfiguration:
1. the contract, validated on the spot. It is either pasted as JSON, or
   found among the offers of the Portale Offerte (engine.catalogue): by the
   offer code printed on the bill, or picked from the list by supplier, then
   by name, then by version when the name has more than one. Either way the
   converted contract then fills the same JSON form, to be checked against
   the bill before going on;
2. the supply (resident, committed power, how often it is billed) and the
   grid import meters. When the offer found by code is for residents only,
   or for non-residents only, and the supply is of the other kind, the
   screen warns once and goes on at the next submit: residence belongs to
   the supply, and the Portale may be wrong. At first setup, while the
   official values are missing, a box offers to add them too: they are
   created on their own once the supply is;
3. where each market value the contract needs comes from: an entity or a
   fixed number. Dispatching, capacity market and CDispD can be left empty,
   for the values Terna and ARERA publish. Skipped when the contract needs
   none. The sensors of the GME account, when there is one, are suggested for
   the PUN.

The GME account takes the credentials GME gives each user, checked by logging
in; the same screen serves reconfiguration and, when GME refuses them, reauth.

The official values take one screen that only confirms, and have nothing to
reconfigure. They show values and never feed a bill: each supply uses the
values its contract needs whether they are added or not.
"""

import json
import logging
from collections.abc import Mapping
from datetime import date
from typing import Any

import voluptuous as vol
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.config_entries import (
    SOURCE_IMPORT,
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
)
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.translation import async_get_translations

from .const import (
    CONF_ADD_OFFICIAL,
    CONF_BILLING,
    CONF_CONTRACT,
    CONF_ENTRY_TYPE,
    CONF_KEEP_MONTHS,
    CONF_MARKET,
    CONF_METERS,
    CONF_POWER_KW,
    CONF_RESIDENT,
    DOMAIN,
    ENTRY_TYPE_GME,
    ENTRY_TYPE_OFFICIAL,
    ENTRY_TYPE_SUPPLY,
    GME_UNIQUE_ID,
    OFFICIAL_UNIQUE_ID,
)
from .engine.billing import (
    DEFAULT_KEEP_MONTHS,
    MAX_KEEP_MONTHS,
    MIN_KEEP_MONTHS,
    Billing,
    keep_months,
)
from .engine.catalogue import (
    CatalogueOffer,
    ListedOffer,
    ListedSupplier,
    OfferGroup,
    SupplierList,
    SupplierOffers,
)
from .engine.contract import Contract, ContractError
from .engine.gme import GmeAuthError, GmeError
from .engine.market import PUN_PREFIX, required_market_values
from .engine.offers import Status
from .engine.published import NAMES as PUBLISHED_NAMES
from .gme_client import GmeClient
from .offer_catalogue import (
    OffersUnavailableError,
    async_get_catalogue,
    async_get_supplier_offers,
    async_get_suppliers,
)

_LOGGER = logging.getLogger(__name__)

CONF_CONTRACT_JSON = "contract_json"
CONF_OFFER_CODE = "offer_code"
CONF_SUPPLIER = "supplier"
CONF_OFFER_NAME = "offer_name"
CONF_OFFER_VERSION = "offer_version"
# The texts the lists of offers are made of, in the selector section of the
# translations: an option label cannot take a translation key of its own.
LABELS_KEY = "offer_list"
ENTITY_SUFFIX = "_entity"
VALUE_SUFFIX = "_value"

DEFAULT_POWER_KW = 3.0
GME_TITLE = "GME"
GME_REGISTRATION_URL = (
    "https://api.mercatoelettrico.org/users/RegistrationForm/RegistrationRequest"
)
GME_PASSWORD_URL = "https://api.mercatoelettrico.org/users/"
# The devices of the official values have names of their own, translated.
OFFICIAL_TITLE = "ARERA, Portale Offerte, Terna"


def _contract_schema() -> vol.Schema:
    """Return the form of the contract screen."""
    return vol.Schema(
        {
            vol.Required(CONF_CONTRACT_JSON): selector.TextSelector(
                selector.TextSelectorConfig(multiline=True)
            )
        }
    )


def _offer_code_schema() -> vol.Schema:
    """Return the form of the offer code screen."""
    return vol.Schema({vol.Required(CONF_OFFER_CODE): selector.TextSelector()})


def _choice_schema(key: str, labels: list[str]) -> vol.Schema:
    """Return a form that picks one of `labels`, with a search box.

    Until Home Assistant 2027.1, a dropdown has a search box only when it
    takes a value of its own too, and then it shows the value picked, not
    its label: so the label is the value. The step maps it back, and refuses
    what is typed instead of picked as a choice not in the list.
    """
    return vol.Schema(
        {
            vol.Required(key): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=labels,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                    custom_value=True,
                    sort=False,
                )
            )
        }
    )


# What a version shows besides its period and code: only those that differ
# among the versions of the offer, the others are said once above the list.
_TRAITS = ("price_type", "time_bands", "residence", "dual", "status")


def _short(day: date | None) -> str:
    """A day as the lists show it: short, so that a label fits a phone."""
    return "" if day is None else day.strftime("%d/%m/%y")


class _Labels:
    """The words of the lists of offers, in the language of Home Assistant."""

    def __init__(self, texts: dict[str, str]) -> None:
        self._texts = texts

    def text(self, key: str, **values: object) -> str:
        """One translated text, filled in; the key when it is missing."""
        template = self._texts.get(
            f"component.{DOMAIN}.selector.{LABELS_KEY}.options.{key}", key
        )
        return template.format(**values)

    def _word(self, key: str) -> str:
        """A translated word for a value of the list; the value if unknown."""
        name = f"component.{DOMAIN}.selector.{LABELS_KEY}.options.{key}"
        return self._texts.get(name, key.partition("_")[2])

    def name(self, suppliers: SupplierList, item: ListedSupplier) -> str:
        """A supplier: its label, with the VAT number if that is not enough."""
        if not item.label:
            return self.text("supplier_no_label", vat=item.vat_number)
        if suppliers.ambiguous(item.vat_number):
            return self.text("supplier_vat", label=item.label, vat=item.vat_number)
        return item.label

    def supplier(self, suppliers: SupplierList, item: ListedSupplier) -> str:
        """A supplier as the first list shows it."""
        name = self.name(suppliers, item)
        if item.ceased is not None:
            name = self.text("supplier_ceased", name=name, date=_short(item.ceased))
        return self.text(
            "supplier_counts", name=name, offers=item.offers, on_sale=item.on_sale
        )

    def group(self, group: OfferGroup) -> str:
        """An offer, with all its versions, as the second list shows it."""
        if group.on_sale:
            text = self.text("group_on_sale", name=group.name)
        else:
            text = self.text(
                "group_withdrawn", name=group.name, date=_short(group.last_seen)
            )
        if len(group.versions) > 1:
            text = self.text("group_versions", text=text, versions=len(group.versions))
        return text

    def _traits(self, offer: ListedOffer, traits: tuple[str, ...]) -> list[str]:
        """The words for the given traits of an offer, the default ones left out."""
        words = []
        for trait in traits:
            if trait == "price_type":
                words.append(self._word(f"price_{offer.price_type}"))
            elif trait == "time_bands":
                words.append(self._word(f"bands_{offer.time_bands}"))
            elif trait == "residence" and offer.residence != "all":
                words.append(self._word(f"residence_{offer.residence}"))
            elif trait == "dual" and offer.dual:
                words.append(self._word("dual_gas"))
            elif trait == "status" and offer.status is Status.PARTIAL:
                words.append(self._word("status_partial"))
        return words

    @staticmethod
    def varying(group: OfferGroup) -> tuple[str, ...]:
        """The traits that differ among the versions of an offer."""
        return tuple(
            trait
            for trait in _TRAITS
            if len({getattr(offer, trait) for offer in group.versions}) > 1
        )

    def common(self, group: OfferGroup) -> str:
        """What all the versions of an offer share, for the text above the list."""
        same = tuple(trait for trait in _TRAITS if trait not in self.varying(group))
        return " · ".join(self._traits(group.versions[0], same)) or "—"

    def version(self, offer: ListedOffer, varying: tuple[str, ...]) -> str:
        """One version of an offer, as the third list shows it.

        The period and the code come first, since they tell versions apart
        (the code is what the bill prints); then only the traits that differ.
        """
        if offer.on_sale:
            period = self.text("version_on_sale", first=_short(offer.first_seen))
        else:
            period = self.text(
                "version_withdrawn",
                first=_short(offer.first_seen),
                last=_short(offer.last_seen),
            )
        return " · ".join([period, offer.code, *self._traits(offer, varying)])


def _bullets(lines: tuple[str, ...] | list[str]) -> str:
    """A markdown list, or nothing."""
    return "\n".join(f"- {line}" for line in lines)


def _supply_schema(offer_official: bool) -> vol.Schema:
    """Return the form of the supply screen.

    `offer_official` adds the box that adds the official values too.
    """
    schema = vol.Schema(
        {
            vol.Required(CONF_RESIDENT, default=True): selector.BooleanSelector(),
            vol.Required(
                CONF_POWER_KW, default=DEFAULT_POWER_KW
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0.5,
                    max=30,
                    step=0.1,
                    mode=selector.NumberSelectorMode.BOX,
                    unit_of_measurement="kW",
                )
            ),
            # One field with a choice each, shown as radio buttons: the months
            # of a pair mean nothing when the bill is monthly.
            vol.Required(
                CONF_BILLING, default=Billing.MONTHLY.value
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[billing.value for billing in Billing],
                    mode=selector.SelectSelectorMode.LIST,
                    translation_key=CONF_BILLING,
                )
            ),
            vol.Required(
                CONF_KEEP_MONTHS, default=DEFAULT_KEEP_MONTHS
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=MIN_KEEP_MONTHS,
                    max=MAX_KEEP_MONTHS,
                    step=1,
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(CONF_METERS): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="sensor",
                    device_class=SensorDeviceClass.ENERGY,
                    multiple=True,
                )
            ),
        }
    )
    if offer_official:
        schema = schema.extend(
            {vol.Required(CONF_ADD_OFFICIAL, default=True): selector.BooleanSelector()}
        )
    return schema


def _market_schema(names: tuple[str, ...]) -> vol.Schema:
    """Return the form of the market screen: an entity or a number per value."""
    fields: dict[vol.Marker, Any] = {}
    for name in names:
        fields[vol.Optional(f"{name}{ENTITY_SUFFIX}")] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain=["sensor", "input_number", "number"])
        )
        fields[vol.Optional(f"{name}{VALUE_SUFFIX}")] = selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=-1,
                max=5,
                step="any",
                mode=selector.NumberSelectorMode.BOX,
                unit_of_measurement="€/kWh",
            )
        )
    return vol.Schema(fields)


def _gme_schema() -> vol.Schema:
    """Return the form of the GME account screen."""
    return vol.Schema(
        {
            vol.Required(CONF_USERNAME): selector.TextSelector(),
            vol.Required(CONF_PASSWORD): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
            ),
        }
    )


def _is_gme(entry: ConfigEntry) -> bool:
    """Return True for the GME account entry."""
    return entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_GME


def _is_official(entry: ConfigEntry) -> bool:
    """Return True for the official values entry."""
    return entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_OFFICIAL


def _market_form_values(market: dict[str, Any]) -> dict[str, Any]:
    """Turn stored market sources into the values shown in the form."""
    values: dict[str, Any] = {}
    for name, source in market.items():
        suffix = ENTITY_SUFFIX if isinstance(source, str) else VALUE_SUFFIX
        values[f"{name}{suffix}"] = source
    return values


class ElectrIthaConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a supply, the GME account and the official values."""

    VERSION = 1

    def __init__(self) -> None:
        """Start with nothing collected."""
        self._contract: Contract | None = None
        self._offer: CatalogueOffer | None = None
        self._offer_seen_until: str = ""
        self._supplier: str = ""
        self._group: OfferGroup | None = None
        self._labels: _Labels | None = None
        # What each label of the list last shown stands for, by field.
        self._choices: dict[str, dict[str, str]] = {}
        self._residence_warned = False
        self._add_official = False
        self._data: dict[str, Any] = {}
        self._previous: dict[str, Any] = {}

    def _gme_entry(self) -> ConfigEntry | None:
        """Return the GME account entry, if there is one."""
        return next(filter(_is_gme, self._async_current_entries()), None)

    def _official_entry(self) -> ConfigEntry | None:
        """Return the official values entry, if there is one."""
        return next(filter(_is_official, self._async_current_entries()), None)

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """First setup: a supply, or what is still missing of the shared ones."""
        options = ["contract_source"]
        if self._gme_entry() is None:
            options.append("gme_account")
        if self._official_entry() is None:
            options.append("official_values")
        if len(options) == 1:
            return await self.async_step_contract_source(user_input)
        return self.async_show_menu(step_id="user", menu_options=options)

    async def async_step_contract_source(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Find the contract by its offer code, or paste it."""
        return self.async_show_menu(
            step_id="contract_source",
            menu_options=["offer_code", "offer_supplier", "contract"],
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Reconfiguration: the same screens, filled with the current values."""
        if _is_official(self._get_reconfigure_entry()):
            return self.async_abort(reason="official_nothing_to_reconfigure")
        self._previous = dict(self._get_reconfigure_entry().data)
        if _is_gme(self._get_reconfigure_entry()):
            return await self.async_step_gme_account(user_input)
        return await self.async_step_contract_source(user_input)

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """GME refused the saved credentials: ask for them again."""
        self._previous = dict(entry_data)
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Enter the GME credentials again."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await self._check_gme(user_input)
            if not errors:
                return self.async_update_reload_and_abort(
                    self._get_reauth_entry(), data_updates=user_input
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=self.add_suggested_values_to_schema(
                _gme_schema(), {CONF_USERNAME: self._previous.get(CONF_USERNAME)}
            ),
            errors=errors,
            description_placeholders={
                "url": GME_REGISTRATION_URL,
                "password_url": GME_PASSWORD_URL,
            },
        )

    async def async_step_gme_account(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Enter and check the credentials of the GME account."""
        reconfiguring = self.source == SOURCE_RECONFIGURE
        if not reconfiguring:
            await self.async_set_unique_id(GME_UNIQUE_ID)
            self._abort_if_unique_id_configured()
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await self._check_gme(user_input)
            if not errors:
                data = {CONF_ENTRY_TYPE: ENTRY_TYPE_GME, **user_input}
                if reconfiguring:
                    return self.async_update_reload_and_abort(
                        self._get_reconfigure_entry(), data=data
                    )
                return self.async_create_entry(title=GME_TITLE, data=data)
        suggested = user_input or {CONF_USERNAME: self._previous.get(CONF_USERNAME)}
        return self.async_show_form(
            step_id="gme_account",
            data_schema=self.add_suggested_values_to_schema(_gme_schema(), suggested),
            errors=errors,
            description_placeholders={
                "url": GME_REGISTRATION_URL,
                "password_url": GME_PASSWORD_URL,
            },
        )

    async def async_step_official_values(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm the official values: nothing to fill in."""
        await self.async_set_unique_id(OFFICIAL_UNIQUE_ID)
        self._abort_if_unique_id_configured()
        if user_input is not None:
            return self._create_official()
        return self.async_show_form(step_id="official_values")

    async def async_step_import(self, import_data: dict[str, Any]) -> ConfigFlowResult:
        """Add the official values, as asked in the form of a supply."""
        await self.async_set_unique_id(OFFICIAL_UNIQUE_ID)
        self._abort_if_unique_id_configured()
        return self._create_official()

    def _create_official(self) -> ConfigFlowResult:
        return self.async_create_entry(
            title=OFFICIAL_TITLE, data={CONF_ENTRY_TYPE: ENTRY_TYPE_OFFICIAL}
        )

    async def _check_gme(self, user_input: dict[str, Any]) -> dict[str, str]:
        """Log in to GME; return the form errors."""
        client = GmeClient(
            async_get_clientsession(self.hass),
            user_input[CONF_USERNAME],
            user_input[CONF_PASSWORD],
        )
        try:
            await client.async_login()
        except GmeAuthError as err:
            _LOGGER.debug("GME login refused: %s", err)
            return {"base": "invalid_auth"}
        except GmeError as err:
            _LOGGER.debug("Could not reach the GME API: %s", err)
            return {"base": "cannot_connect"}
        return {}

    def _gme_suggestions(self, names: tuple[str, ...]) -> dict[str, Any]:
        """Suggest the sensors of the GME account for the PUN values."""
        gme = self._gme_entry()
        if gme is None:
            return {}
        registry = er.async_get(self.hass)
        suggestions: dict[str, Any] = {}
        for name in names:
            if not name.startswith(PUN_PREFIX):
                continue
            entity_id = registry.async_get_entity_id(
                "sensor", DOMAIN, f"{gme.entry_id}_{name}_current"
            )
            if entity_id is not None:
                suggestions[f"{name}{ENTITY_SUFFIX}"] = entity_id
        return suggestions

    async def async_step_offer_code(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Look up the offer code printed on the bill."""
        errors: dict[str, str] = {}
        details = ""
        if user_input is not None:
            # As typed: find() prefers the code in its own letter case, since
            # the Portale has codes that differ in letter case only.
            code = user_input[CONF_OFFER_CODE]
            try:
                catalogue = await async_get_catalogue(self.hass, code)
            except OffersUnavailableError as err:
                _LOGGER.warning("Cannot look up the offer code: %s", err)
                errors["base"] = "offers_unavailable"
            else:
                offer = catalogue.find(code)
                if offer is None:
                    errors[CONF_OFFER_CODE] = "offer_not_found"
                elif offer.status is Status.UNSUPPORTED:
                    errors[CONF_OFFER_CODE] = "offer_unsupported"
                    details = _bullets(offer.problems)
                else:
                    self._offer = offer
                    self._offer_seen_until = offer.seen_until(catalogue).isoformat()
                    return await self.async_step_offer_contract()

        suggested = user_input
        if suggested is None:
            previous = self._previous.get(CONF_CONTRACT, {}).get("offer_code")
            suggested = {CONF_OFFER_CODE: previous} if previous else None
        return self.async_show_form(
            step_id="offer_code",
            data_schema=self.add_suggested_values_to_schema(
                _offer_code_schema(), suggested
            ),
            errors=errors,
            description_placeholders={"details": details},
        )

    async def _labels_text(self) -> _Labels:
        """The words of the lists, loaded once per flow."""
        if self._labels is None:
            texts = await async_get_translations(
                self.hass, self.hass.config.language, "selector", {DOMAIN}
            )
            self._labels = _Labels(texts)
        return self._labels

    def _choice_form(
        self, step_id: str, key: str, choices: list[tuple[str, str]], **kwargs: Any
    ) -> ConfigFlowResult:
        """Show a list of (value, label) choices; remember what each label means."""
        self._choices[key] = {label: value for value, label in choices}
        return self.async_show_form(
            step_id=step_id,
            data_schema=_choice_schema(key, [label for _, label in choices]),
            **kwargs,
        )

    def _chosen(self, user_input: dict[str, Any], key: str) -> str | None:
        """The value of the label picked in the list shown; None if not one."""
        return self._choices.get(key, {}).get(user_input[key])

    async def _pick(self, code: str) -> str | None:
        """Take the offer picked from the list, as if its code were typed.

        Return the error to show, or None when the offer is set.
        """
        try:
            catalogue = await async_get_catalogue(self.hass, code)
        except OffersUnavailableError as err:
            _LOGGER.warning("Cannot read the offer picked: %s", err)
            return "offers_unavailable"
        offer = catalogue.find(code)
        # The list and the offers are written together: a miss means the
        # files changed in between, and picking again downloads them anew.
        if offer is None or offer.status is Status.UNSUPPORTED:
            return "offer_list_changed"
        self._offer = offer
        self._offer_seen_until = offer.seen_until(catalogue).isoformat()
        return None

    async def async_step_offer_supplier(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick the supplier of the offer from the list."""
        errors: dict[str, str] = {}
        try:
            suppliers = await async_get_suppliers(self.hass)
        except OffersUnavailableError as err:
            _LOGGER.warning("Cannot download the list of suppliers: %s", err)
            # Submitting the empty form tries again.
            return self.async_show_form(
                step_id="offer_supplier",
                data_schema=vol.Schema({}),
                errors={"base": "offers_unavailable"},
                description_placeholders={"updated": "—"},
            )
        # An empty form, after a failed download, only tries again.
        if user_input is not None and CONF_SUPPLIER in user_input:
            vat = self._chosen(user_input, CONF_SUPPLIER)
            if vat in suppliers.suppliers:
                self._supplier = vat
                return await self.async_step_offer_name()
            errors[CONF_SUPPLIER] = "not_in_list"

        labels = await self._labels_text()
        choices = [
            (item.vat_number, labels.supplier(suppliers, item))
            for item in suppliers.sorted()
        ]
        return self._choice_form(
            "offer_supplier",
            CONF_SUPPLIER,
            choices,
            errors=errors,
            description_placeholders={"updated": _short(suppliers.updated)},
        )

    async def _supplier_offers(self) -> SupplierOffers | None:
        """The offers of the supplier picked; None when they cannot be read."""
        try:
            return await async_get_supplier_offers(self.hass, self._supplier)
        except OffersUnavailableError as err:
            _LOGGER.warning("Cannot download the offers of a supplier: %s", err)
            return None

    async def _supplier_name(self) -> str:
        """The supplier picked, as the first list shows it."""
        try:
            suppliers = await async_get_suppliers(self.hass)
        except OffersUnavailableError:
            # Only a title: the VAT number will do.
            return self._supplier
        labels = await self._labels_text()
        return labels.name(suppliers, suppliers.suppliers[self._supplier])

    async def async_step_offer_name(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick the offer of the supplier, by name."""
        offers = await self._supplier_offers()
        if offers is None:
            return self.async_show_form(
                step_id="offer_name",
                data_schema=vol.Schema({}),
                errors={"base": "offers_unavailable"},
                description_placeholders={"supplier": self._supplier},
            )
        errors: dict[str, str] = {}
        # An empty form, after a failed download, only tries again.
        if user_input is not None and CONF_OFFER_NAME in user_input:
            group = offers.group(self._chosen(user_input, CONF_OFFER_NAME) or "")
            if group is None:
                errors[CONF_OFFER_NAME] = "not_in_list"
            elif len(group.versions) > 1:
                self._group = group
                return await self.async_step_offer_version()
            elif (error := await self._pick(group.versions[0].code)) is None:
                return await self.async_step_offer_contract()
            else:
                errors["base"] = error

        labels = await self._labels_text()
        choices = [(group.key, labels.group(group)) for group in offers.groups()]
        return self._choice_form(
            "offer_name",
            CONF_OFFER_NAME,
            choices,
            errors=errors,
            description_placeholders={"supplier": await self._supplier_name()},
        )

    async def async_step_offer_version(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick the version of the offer: the one of the date of signing."""
        assert self._group is not None
        group = self._group
        errors: dict[str, str] = {}
        if user_input is not None and CONF_OFFER_VERSION in user_input:
            codes = {offer.code for offer in group.versions}
            code = self._chosen(user_input, CONF_OFFER_VERSION)
            if code not in codes:
                errors[CONF_OFFER_VERSION] = "not_in_list"
            elif (error := await self._pick(code)) is None:
                return await self.async_step_offer_contract()
            else:
                errors["base"] = error

        labels = await self._labels_text()
        varying = labels.varying(group)
        choices = [
            (offer.code, labels.version(offer, varying)) for offer in group.versions
        ]
        return self._choice_form(
            "offer_version",
            CONF_OFFER_VERSION,
            choices,
            errors=errors,
            description_placeholders={
                "supplier": await self._supplier_name(),
                "name": group.name,
                "versions": str(len(group.versions)),
                "common": labels.common(group),
            },
        )

    async def async_step_offer_contract(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Check the contract converted from the offer, then go on."""
        assert self._offer is not None
        offer = self._offer
        errors, details = {}, ""
        if user_input is not None:
            errors, details = self._read_contract(user_input)
            if not errors:
                return await self.async_step_supply()

        suggested = user_input or {CONF_CONTRACT_JSON: offer.contract_json()}
        return self.async_show_form(
            step_id="offer_contract",
            data_schema=self.add_suggested_values_to_schema(
                _contract_schema(), suggested
            ),
            errors=errors,
            description_placeholders={
                "name": offer.name,
                "supplier": offer.supplier,
                "first_seen": offer.first_seen.isoformat(),
                "last_seen": self._offer_seen_until,
                "problems": _bullets(offer.problems),
                "details": details,
            },
        )

    def _read_contract(self, user_input: dict[str, Any]) -> tuple[dict[str, str], str]:
        """Validate the JSON of the form; return the errors and their details."""
        try:
            self._contract = Contract.from_json(user_input[CONF_CONTRACT_JSON])
        except ContractError as err:
            details = "\n".join(f"- {message}" for message in err.errors)
            return {CONF_CONTRACT_JSON: "invalid_contract"}, details
        self._data[CONF_CONTRACT] = self._contract.to_dict()
        return {}, ""

    async def async_step_contract(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Paste and validate the contract."""
        errors: dict[str, str] = {}
        details = ""
        if user_input is not None:
            errors, details = self._read_contract(user_input)
            if not errors:
                return await self.async_step_supply()

        suggested = user_input
        if suggested is None and CONF_CONTRACT in self._previous:
            text = json.dumps(self._previous[CONF_CONTRACT], indent=2)
            suggested = {CONF_CONTRACT_JSON: text}
        return self.async_show_form(
            step_id="contract",
            data_schema=self.add_suggested_values_to_schema(
                _contract_schema(), suggested
            ),
            errors=errors,
            description_placeholders={"details": details},
        )

    async def async_step_supply(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Describe the supply and choose the grid import meters."""
        errors: dict[str, str] = {}
        if user_input is not None:
            resident = user_input[CONF_RESIDENT]
            offer = self._offer
            if not user_input[CONF_METERS]:
                errors[CONF_METERS] = "no_meters"
            elif (
                offer is not None
                and not offer.allows(resident=resident)
                and not self._residence_warned
            ):
                # A warning, not a block: the second submit goes on.
                self._residence_warned = True
                errors["base"] = (
                    "offer_non_residents_only" if resident else "offer_residents_only"
                )
            else:
                self._data[CONF_RESIDENT] = resident
                self._data[CONF_POWER_KW] = user_input[CONF_POWER_KW]
                self._data[CONF_METERS] = list(user_input[CONF_METERS])
                self._data[CONF_BILLING] = user_input[CONF_BILLING]
                self._data[CONF_KEEP_MONTHS] = keep_months(user_input[CONF_KEEP_MONTHS])
                self._add_official = user_input.get(CONF_ADD_OFFICIAL, False)
                return await self.async_step_market()

        offer_official = (
            self.source != SOURCE_RECONFIGURE and self._official_entry() is None
        )
        return self.async_show_form(
            step_id="supply",
            data_schema=self.add_suggested_values_to_schema(
                _supply_schema(offer_official), user_input or self._previous
            ),
            errors=errors,
        )

    async def async_step_market(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose an entity or a fixed number for each market value needed.

        Dispatching, capacity market and CDispD may be left empty: the values
        published by Terna and ARERA are then used.
        """
        assert self._contract is not None
        names = required_market_values(self._contract)
        if not names:
            self._data[CONF_MARKET] = {}
            return self._finish()

        errors: dict[str, str] = {}
        if user_input is not None:
            market: dict[str, Any] = {}
            for name in names:
                entity = user_input.get(f"{name}{ENTITY_SUFFIX}")
                value = user_input.get(f"{name}{VALUE_SUFFIX}")
                if entity is None and value is None and name in PUBLISHED_NAMES:
                    continue  # the published values
                if (entity is None) == (value is None):
                    errors[f"{name}{ENTITY_SUFFIX}"] = "entity_or_value"
                else:
                    market[name] = entity if entity is not None else value
            if not errors:
                self._data[CONF_MARKET] = market
                return self._finish()

        suggested = user_input
        if suggested is None:
            previous = self._previous.get(CONF_MARKET, {})
            suggested = {
                **self._gme_suggestions(
                    tuple(name for name in names if name not in previous)
                ),
                **_market_form_values(previous),
            }
        return self.async_show_form(
            step_id="market",
            data_schema=self.add_suggested_values_to_schema(
                _market_schema(names), suggested
            ),
            errors=errors,
        )

    def _finish(self) -> ConfigFlowResult:
        """Create the entry, or update it when reconfiguring."""
        assert self._contract is not None
        self._data[CONF_ENTRY_TYPE] = ENTRY_TYPE_SUPPLY
        if self.source == SOURCE_RECONFIGURE:
            return self.async_update_reload_and_abort(
                self._get_reconfigure_entry(), data=self._data
            )
        if self._add_official:
            # A flow of its own: it aborts if they were added in the meantime.
            self.hass.async_create_task(
                self.hass.config_entries.flow.async_init(
                    DOMAIN, context={"source": SOURCE_IMPORT}, data={}
                )
            )
        title = self._contract.supplier
        if self._contract.offer_name:
            title = f"{title} - {self._contract.offer_name}"
        return self.async_create_entry(title=title, data=self._data)
