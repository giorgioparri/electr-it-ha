# SPDX-License-Identifier: GPL-3.0-or-later
"""Sensors of electrITHA: those of a supply, of the GME account and of the
official values.

The official values are spread over five devices, one per section of the
bill, so that each value sits next to what it is charged for. They show the
values in force today and never feed a bill.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import ATTR_MONTH, DOMAIN, NAME
from .coordinator import ElectrIthaCoordinator, ElectrIthaData
from .engine.bands import ITALY, Band
from .engine.billing import Billing, ClosedMonth, PeriodBill, plain_number
from .engine.calculator import Category, Line
from .engine.gme import ATTRIBUTION
from .engine.market import CAPACITY, CDISPD, DISPATCHING, PUN_PREFIX
from .engine.official import InForce
from .engine.published import ATTRIBUTION as PUBLISHED_ATTRIBUTION
from .engine.pun import PunAverages
from .engine.regulated import Component
from .gme_coordinator import GmeCoordinator, GmeData
from .official_coordinator import OfficialCoordinator, OfficialData

CURRENCY = "EUR"
PUN_BANDS = ("f0", "f1", "f2", "f3", "f23")
EUR_KWH = f"{CURRENCY}/{UnitOfEnergy.KILO_WATT_HOUR}"
EUR_YEAR = f"{CURRENCY}/y"
EUR_KW_YEAR = f"{CURRENCY}/kW/y"


def _month_start(data: ElectrIthaData) -> datetime:
    """Return the first instant of the running month, in Italian time."""
    month = data.energy.month
    return datetime(month.year, month.month, 1, tzinfo=ITALY)


def _closed_month_start(data: ElectrIthaData) -> datetime | None:
    """Return the first instant of the month that was billed last, if any."""
    if data.closed_month is None:
        return None
    month = data.closed_month.energy.month
    return datetime(month.year, month.month, 1, tzinfo=ITALY)


def _energy_attributes(data: ElectrIthaData) -> dict[str, Any]:
    """Return the kWh of the running month by band."""
    return {band.value: plain_number(data.energy.kwh[band], 3) for band in Band}


def _unit_price_attributes(data: ElectrIthaData) -> dict[str, Any]:
    """Return the split of the unit price, in EUR/kWh."""
    price = data.unit_price
    if price is None:
        return {"problems": list(data.problems)}
    return {
        "band": data.band.value,
        "estimated": data.estimated,
        "sale": plain_number(price.sale, 6),
        "network": plain_number(price.network, 6),
        "system_charges": plain_number(price.system_charges, 6),
        "excise": plain_number(price.excise, 6),
        "vat": plain_number(price.vat, 6),
    }


def _line(line: Line) -> dict[str, Any]:
    """Return a line of the bill for display."""
    return {
        "code": line.code,
        "category": line.category.value,
        "start": line.start.isoformat(),
        "end": line.end.isoformat(),
        "quantity": plain_number(line.quantity, 3),
        "unit": line.unit.value,
        "unit_price": plain_number(line.unit_price, 6),
        "amount": plain_number(line.amount, 2),
        "vat": plain_number(line.vat, 2),
    }


def _how_billed(month: ClosedMonth) -> dict[str, Any]:
    """Return the contract, market values and lines a month was billed with.

    Lines and market values are kept out of the recorder (ElectrIthaSensor).
    """
    attributes: dict[str, Any] = {}
    if month.contract is not None:
        attributes["supplier"] = month.contract.supplier
        attributes["offer_name"] = month.contract.offer_name
        attributes["offer_code"] = month.contract.offer_code
    if month.market is not None:
        attributes["market"] = {
            name: plain_number(value, 6) for name, value in month.market.items()
        }
    if month.lines is not None:
        attributes["lines"] = [_line(line) for line in month.lines]
    return attributes


def _month_cost_attributes(data: ElectrIthaData) -> dict[str, Any]:
    """Return the split of the month so far, in EUR."""
    bill = data.month_bill
    if bill is None:
        return {"problems": list(data.problems)}
    attributes: dict[str, Any] = {
        "month": data.energy.month.isoformat(),
        "estimated": True,
        "taxable": plain_number(bill.taxable, 2),
        "vat": plain_number(bill.vat, 2),
    }
    for category in Category:
        attributes[category.value] = plain_number(bill.subtotal(category), 2)
    if bill.warnings:
        attributes["warnings"] = list(bill.warnings)
    attributes.update(_how_billed(data.bills[-1]))
    return attributes


def _closed_month_attributes(data: ElectrIthaData) -> dict[str, Any]:
    """Return the detail of the month that ended."""
    closed = data.closed_month
    if closed is None:
        if data.pending_month is None:
            return {}
        return {"month": data.pending_month.isoformat(), "waiting_for_market": True}
    attributes: dict[str, Any] = {
        "month": closed.energy.month.isoformat(),
        "energy": plain_number(closed.energy.total, 3),
        "taxable": plain_number(closed.taxable, 2),
        "vat": plain_number(closed.vat, 2),
    }
    attributes.update(
        {band.value: plain_number(closed.energy.kwh[band], 3) for band in Band}
    )
    if closed.sections is not None:
        for category in Category:
            attributes[category.value] = plain_number(closed.section(category), 2)
    if closed.problem:
        attributes["problem"] = closed.problem
    if closed.warnings:
        attributes["warnings"] = list(closed.warnings)
    attributes.update(_how_billed(closed))
    return attributes


def _period_start(bill: PeriodBill) -> datetime:
    """Return the first instant of a billing period, in Italian time."""
    return datetime(bill.start.year, bill.start.month, 1, tzinfo=ITALY)


def _period_attributes(
    data: ElectrIthaData, bill: PeriodBill, billing: Billing
) -> dict[str, Any]:
    """Return the detail of a billing period, in EUR."""
    attributes: dict[str, Any] = {
        "billing": billing.value,
        "months": [f"{month:%Y-%m}" for month in bill.months],
        "taxable": plain_number(bill.taxable, 2),
        "vat": plain_number(bill.vat, 2),
    }
    if bill.sections is not None:
        for category in Category:
            attributes[category.value] = plain_number(bill.section(category), 2)
    codes = [
        month.contract.offer_code
        for month in data.bills
        if month.energy.month in bill.months
        and month.contract is not None
        and month.contract.offer_code is not None
    ]
    if codes:
        attributes["offer_codes"] = list(dict.fromkeys(codes))
    if bill.missing:
        attributes["missing"] = [f"{month:%Y-%m}" for month in bill.missing]
    if bill.problem:
        attributes["problem"] = bill.problem
    return attributes


def _current_bill_attributes(data: ElectrIthaData) -> dict[str, Any]:
    """Return the detail of the running billing period."""
    return {
        **_period_attributes(data, data.current_bill, data.billing),
        "estimated": True,
    }


def _last_bill_attributes(data: ElectrIthaData) -> dict[str, Any]:
    """Return the detail of the last billing period."""
    return _period_attributes(data, data.last_bill, data.last_billing)


@dataclass(frozen=True, kw_only=True)
class ElectrIthaSensorDescription(SensorEntityDescription):
    """A sensor and how to read it from the coordinator data."""

    value: Callable[[ElectrIthaData], Any]
    attributes: Callable[[ElectrIthaData], dict[str, Any]] | None = None
    last_reset: Callable[[ElectrIthaData], datetime | None] | None = None


SENSORS: tuple[ElectrIthaSensorDescription, ...] = (
    ElectrIthaSensorDescription(
        key="unit_price",
        translation_key="unit_price",
        native_unit_of_measurement=f"{CURRENCY}/{UnitOfEnergy.KILO_WATT_HOUR}",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=4,
        value=lambda data: (
            None if data.unit_price is None else plain_number(data.unit_price.total, 6)
        ),
        attributes=_unit_price_attributes,
    ),
    ElectrIthaSensorDescription(
        key="fixed_cost",
        translation_key="fixed_cost",
        native_unit_of_measurement=f"{CURRENCY}/d",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value=lambda data: plain_number(data.fixed_cost_per_day, 4),
    ),
    ElectrIthaSensorDescription(
        key="month_cost",
        translation_key="month_cost",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=CURRENCY,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        value=lambda data: (
            None if data.month_bill is None else plain_number(data.month_bill.total, 2)
        ),
        attributes=_month_cost_attributes,
        last_reset=_month_start,
    ),
    ElectrIthaSensorDescription(
        key="previous_month_cost",
        translation_key="previous_month_cost",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=CURRENCY,
        # A total that restarts with every month billed, so that long-term
        # statistics keep one value per month.
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        value=lambda data: (
            None
            if data.closed_month is None
            else plain_number(data.closed_month.total, 2)
        ),
        attributes=_closed_month_attributes,
        last_reset=_closed_month_start,
    ),
    # The bill as the supplier sends it: the same as the month for a monthly
    # supply, the sum of two months for a bimonthly one.
    ElectrIthaSensorDescription(
        key="current_bill",
        translation_key="current_bill",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=CURRENCY,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        value=lambda data: plain_number(data.current_bill.total, 2),
        attributes=_current_bill_attributes,
        last_reset=lambda data: _period_start(data.current_bill),
    ),
    ElectrIthaSensorDescription(
        key="last_bill",
        translation_key="last_bill",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=CURRENCY,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        value=lambda data: plain_number(data.last_bill.total, 2),
        attributes=_last_bill_attributes,
        last_reset=lambda data: _period_start(data.last_bill),
    ),
    ElectrIthaSensorDescription(
        key="month_energy",
        translation_key="month_energy",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        value=lambda data: plain_number(data.energy.total, 3),
        attributes=_energy_attributes,
        last_reset=_month_start,
    ),
    ElectrIthaSensorDescription(
        key="time_band",
        translation_key="time_band",
        device_class=SensorDeviceClass.ENUM,
        options=[band.value for band in Band],
        value=lambda data: data.band.value,
    ),
)


def _month_section(category: Category) -> Callable[[ElectrIthaData], Any]:
    """Read one section of the month so far."""

    def value(data: ElectrIthaData) -> float | None:
        bill = data.month_bill
        return None if bill is None else plain_number(bill.subtotal(category), 2)

    return value


def _closed_section(category: Category) -> Callable[[ElectrIthaData], Any]:
    """Read one section of the month billed last."""

    def value(data: ElectrIthaData) -> float | None:
        closed = data.closed_month
        return None if closed is None else plain_number(closed.section(category), 2)

    return value


def _section_sensor(
    key: str,
    value: Callable[[ElectrIthaData], Any],
    last_reset: Callable[[ElectrIthaData], datetime | None],
) -> ElectrIthaSensorDescription:
    """A section of the bill, or its VAT, for long-term statistics.

    Disabled by default: the same figures are in the attributes of the cost
    sensors, which do not go to long-term statistics.
    """
    return ElectrIthaSensorDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=CURRENCY,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        entity_registry_enabled_default=False,
        value=value,
        last_reset=last_reset,
    )


# Five sections and VAT add up to the total of the bill, for each month.
SECTION_SENSORS: tuple[ElectrIthaSensorDescription, ...] = (
    *(
        _section_sensor(f"month_{category}", _month_section(category), _month_start)
        for category in Category
    ),
    _section_sensor(
        "month_vat",
        lambda data: (
            None if data.month_bill is None else plain_number(data.month_bill.vat, 2)
        ),
        _month_start,
    ),
    *(
        _section_sensor(
            f"previous_month_{category}", _closed_section(category), _closed_month_start
        )
        for category in Category
    ),
    _section_sensor(
        "previous_month_vat",
        lambda data: (
            None
            if data.closed_month is None
            else plain_number(data.closed_month.vat, 2)
        ),
        _closed_month_start,
    ),
)


# Devices of the official values, one per section of the bill.
SALE = "official_sale"
REGULATED_SERVICE = "official_regulated_service"
NETWORK = "official_network"
SYSTEM_CHARGES = "official_system_charges"
TAXES = "official_taxes"


@dataclass(frozen=True, kw_only=True)
class OfficialSensorDescription(SensorEntityDescription):
    """An official value, the device it sits on, and how to read it."""

    device: str
    read: Callable[[OfficialData], InForce | None]
    # The VAT rate is kept as a fraction and shown as a percentage.
    scale: Decimal = Decimal(1)
    attribution: str | None = None


_PRECISION = {EUR_KWH: 6, EUR_YEAR: 4, EUR_KW_YEAR: 4, PERCENTAGE: 0}


def _regulated(
    component: Component, device: str, unit: str, *, enabled: bool = True
) -> OfficialSensorDescription:
    """A regulated value of the built-in table or of the Portale Offerte."""
    return OfficialSensorDescription(
        key=component.value,
        translation_key=f"official_{component.value}",
        native_unit_of_measurement=unit,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=_PRECISION[unit],
        entity_registry_enabled_default=enabled,
        device=device,
        read=lambda data: data.regulated.get(component),
        scale=Decimal(100) if unit == PERCENTAGE else Decimal(1),
    )


def _market(name: str) -> OfficialSensorDescription:
    """A market value published by Terna or ARERA, in EUR/kWh."""
    return OfficialSensorDescription(
        key=name,
        translation_key=f"official_{name}",
        native_unit_of_measurement=EUR_KWH,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=_PRECISION[EUR_KWH],
        device=SALE,
        read=lambda data: data.market.get(name),
        attribution=PUBLISHED_ATTRIBUTION,
    )


_C = Component

# Enabled by default: what nearly every supply pays and moves enough to watch.
# The regulated service, the non-resident quota and UC3/UC6 start disabled.
OFFICIAL_SENSORS: tuple[OfficialSensorDescription, ...] = (
    _market(DISPATCHING),
    _market(CAPACITY),
    _market(CDISPD),
    _regulated(_C.DISP_BT_EUR_POD_YEAR, SALE, EUR_YEAR),
    _regulated(_C.TUTELA_PE_MONO_EUR_KWH, REGULATED_SERVICE, EUR_KWH, enabled=False),
    _regulated(_C.TUTELA_PE_F1_EUR_KWH, REGULATED_SERVICE, EUR_KWH, enabled=False),
    _regulated(_C.TUTELA_PE_F23_EUR_KWH, REGULATED_SERVICE, EUR_KWH, enabled=False),
    _regulated(_C.TUTELA_PD_EUR_KWH, REGULATED_SERVICE, EUR_KWH, enabled=False),
    _regulated(_C.TUTELA_PPE_EUR_KWH, REGULATED_SERVICE, EUR_KWH, enabled=False),
    _regulated(_C.TUTELA_PCV_EUR_POD_YEAR, REGULATED_SERVICE, EUR_YEAR, enabled=False),
    _regulated(_C.NETWORK_FIXED_EUR_POD_YEAR, NETWORK, EUR_YEAR),
    _regulated(_C.NETWORK_POWER_EUR_KW_YEAR, NETWORK, EUR_KW_YEAR),
    _regulated(_C.NETWORK_ENERGY_EUR_KWH, NETWORK, EUR_KWH),
    _regulated(_C.UC3_EUR_KWH, NETWORK, EUR_KWH, enabled=False),
    _regulated(_C.UC6_EUR_KWH, NETWORK, EUR_KWH, enabled=False),
    _regulated(_C.UC6_POWER_EUR_KW_YEAR, NETWORK, EUR_KW_YEAR, enabled=False),
    _regulated(_C.ASOS_EUR_KWH, SYSTEM_CHARGES, EUR_KWH),
    _regulated(_C.ARIM_EUR_KWH, SYSTEM_CHARGES, EUR_KWH),
    _regulated(
        _C.ASOS_NON_RESIDENT_EUR_POD_YEAR, SYSTEM_CHARGES, EUR_YEAR, enabled=False
    ),
    _regulated(_C.EXCISE_EUR_KWH, TAXES, EUR_KWH),
    _regulated(_C.VAT_RATE, TAXES, PERCENTAGE),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors of a supply, of the GME account or of the official values."""
    coordinator = entry.runtime_data
    if isinstance(coordinator, OfficialCoordinator):
        async_add_entities(
            OfficialSensor(coordinator, description) for description in OFFICIAL_SENSORS
        )
        return
    if isinstance(coordinator, GmeCoordinator):
        async_add_entities(
            GmeSensor(coordinator, band, which)
            for which in ("current", "previous")
            for band in PUN_BANDS
        )
        return
    async_add_entities(
        ElectrIthaSensor(coordinator, description)
        for description in (*SENSORS, *SECTION_SENSORS)
    )


class ElectrIthaSensor(CoordinatorEntity[ElectrIthaCoordinator], SensorEntity):
    """One value computed for a supply."""

    entity_description: ElectrIthaSensorDescription
    _attr_has_entity_name = True
    # Shown on the entity, not written to the database at every update: the
    # month so far changes every minute, and every bill is kept anyway.
    _unrecorded_attributes = frozenset({"lines", "market"})

    def __init__(
        self,
        coordinator: ElectrIthaCoordinator,
        description: ElectrIthaSensorDescription,
    ) -> None:
        """Bind the sensor to its supply."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer=NAME,
            model=coordinator.contract.supplier,
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def native_value(self) -> Any:
        """Return the value read from the coordinator data."""
        return self.entity_description.value(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the detail of the value, when the sensor has one."""
        if self.entity_description.attributes is None:
            return None
        return self.entity_description.attributes(self.coordinator.data)

    @property
    def last_reset(self) -> datetime | None:
        """Return the start of the month a monthly total refers to."""
        if self.entity_description.last_reset is None:
            return None
        start = self.entity_description.last_reset(self.coordinator.data)
        return None if start is None else dt_util.as_utc(start)


class GmeSensor(CoordinatorEntity[GmeCoordinator], SensorEntity):
    """Average PUN of a band, for the running month or the month before."""

    _attr_has_entity_name = True
    _attr_attribution = ATTRIBUTION
    _attr_native_unit_of_measurement = f"{CURRENCY}/{UnitOfEnergy.KILO_WATT_HOUR}"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 5

    def __init__(self, coordinator: GmeCoordinator, band: str, which: str) -> None:
        """Describe the sensor; `which` is "current" or "previous"."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._name = f"{PUN_PREFIX}{band}"
        self._which = which
        self._attr_translation_key = f"{self._name}_{which}"
        # The supplies find the last-month twin by this suffix.
        self._attr_unique_id = f"{entry.entry_id}_{self._name}_{which}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer=NAME,
            model="PUN Index GME",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def _averages(self) -> PunAverages:
        """Return the averages this sensor shows.

        In the first days of a month a band may have no hours yet: until it
        does, the sensor of the running month shows the month before, and its
        `month` attribute says so.
        """
        data: GmeData = self.coordinator.data
        if self._which == "previous":
            return data.previous
        if self._name not in data.current.market_values():
            return data.previous
        return data.current

    @property
    def native_value(self) -> float | None:
        """Return the average in EUR/kWh."""
        value = self._averages.market_values().get(self._name)
        return plain_number(value, 5)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the month, how many hours it covers and whether it is final."""
        averages = self._averages
        return {
            ATTR_MONTH: f"{averages.month:%Y-%m}",
            "hours": averages.slots,
            "expected_hours": averages.expected,
            "complete": averages.complete,
        }


class OfficialSensor(CoordinatorEntity[OfficialCoordinator], SensorEntity):
    """An official value in force today, on the device of its bill section."""

    entity_description: OfficialSensorDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: OfficialCoordinator,
        description: OfficialSensorDescription,
    ) -> None:
        """Bind the sensor to the device of its section."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_attribution = description.attribution
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry.entry_id}_{description.device}")},
            translation_key=description.device,
            manufacturer=NAME,
            model="ARERA, Portale Offerte, Terna",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def _in_force(self) -> InForce | None:
        return self.entity_description.read(self.coordinator.data)

    def _shown(self, value: Decimal) -> float:
        return float(value * self.entity_description.scale)

    @property
    def native_value(self) -> float | None:
        """Return the value in force today; unknown when none is known."""
        found = self._in_force
        return None if found is None else self._shown(found.current.value)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return where the value comes from and the period before it."""
        found = self._in_force
        if found is None:
            return {}
        current, previous = found.current, found.previous
        return {
            "valid_from": current.valid_from.isoformat(),
            "valid_to": current.valid_to.isoformat(),
            "source": current.source,
            "estimated": found.estimated,
            "previous_value": None if previous is None else self._shown(previous.value),
            "previous_valid_from": (
                None if previous is None else previous.valid_from.isoformat()
            ),
            "previous_valid_to": (
                None if previous is None else previous.valid_to.isoformat()
            ),
        }
