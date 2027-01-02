# SPDX-License-Identifier: GPL-3.0-or-later
"""Coordinator: feeds the engine with meter readings and market values.

It listens to the grid import meters, keeps the monthly counters by band,
saves them to disk, and recomputes prices and the month so far whenever a
meter changes and at least once a minute.

At the month change it bills the month that just ended. A market value read
from an entity that reports its month (the `month` attribute, as the GME
account sensors do) is used only once it refers to the month being billed
and is complete; for a sensor of the running month, its twin of the month
before is used. Other entities and fixed numbers are used as they are. If
the values are still not there after a few days, the month is billed with
what is available. The last few months billed are kept.

Regulated values come from the built-in table and, for the quarters it
does not cover, from the parameters of the Portale Offerte
(published_values, engine.published_rates). Past the last value known the
last value stands in: the figures of the running month are then estimates,
and a month that ended waits as long as for the CDispD for its own values.

A supply billed every two months also gets the bill of its running period
and of the last period, as the sum of the bills of their months
(engine.billing).

A supply may change contract on the first of a month (engine.timeline). Each
month is computed with the contract in force in it, with that contract's
market sources and billing: a month that ended keeps its contract while it
waits for its values, and a change closes the billing period of the old
contract. A month billed keeps the contract, the lines and the market values
it was billed with.

Dispatching, capacity market and CDispD left without a source come from the
values published by Terna and ARERA (published_values). ARERA publishes the
CDispD of a month only after it ends: until then the running month uses the
last one published, and a month that ended waits longer for its own.
"""

import calendar
import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfEnergy,
)
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import EnergyConverter

from .const import (
    ATTR_MONTH,
    CONF_KEEP_MONTHS,
    CONF_METERS,
    CONF_POWER_KW,
    CONF_RESIDENT,
    DOMAIN,
    PUBLISHED_CLOSE_WAIT_DAYS,
    SAVE_DELAY_SECONDS,
    STORAGE_KEY_PREFIX,
    STORAGE_VERSION,
    UPDATE_INTERVAL_SECONDS,
)
from .engine.bands import ITALY, Band, band_at, contract_band
from .engine.billing import (
    Billing,
    ClosedMonth,
    ContractRef,
    PeriodBill,
    keep_months,
    period_bill,
    remember,
)
from .engine.calculator import Bill, CalculationError, Period, Supply, compute_bill
from .engine.contract import Contract, DispatchingMode, PriceType
from .engine.counters import Counters, MonthEnergy
from .engine.estimate import (
    Market,
    UnitPrice,
    fixed_cost_per_day,
    month_to_date,
    unit_price,
)
from .engine.market import build_market, required_market_values, to_eur_per_kwh
from .engine.published import NAMES as PUBLISHED_NAMES
from .engine.published import month_bounds
from .engine.published_rates import extended, needed_components
from .engine.regulated import Component, Rate, RegulatedDataError
from .engine.timeline import Term, Timeline
from .published_values import PublishedValues, RegulatedValues

_LOGGER = logging.getLogger(__name__)

# Days after the month change after which a month is billed anyway.
CLOSE_WAIT_DAYS = 3
_CURRENT_SUFFIX = "_current"
# Keys of the saved data. CLOSED_MONTH is the last month billed, as v0.1.0
# saved it: still written, so that an older version can be installed back.
_COUNTERS = "counters"
_CLOSED_MONTHS = "closed_months"
_CLOSED_MONTH = "closed_month"
_PREVIOUS_SUFFIX = "_previous"

type ElectrIthaConfigEntry = ConfigEntry[ElectrIthaCoordinator]


@dataclass(frozen=True, slots=True)
class ElectrIthaData:
    """What the sensors show. A None value has its reason in `problems`.

    `bills` holds the months kept, oldest first, then the running month so far.
    `billing` is how the running period is billed, `last_billing` the last one:
    they differ after a change of contract.
    """

    moment: datetime
    band: Band
    energy: MonthEnergy
    unit_price: UnitPrice | None
    fixed_cost_per_day: Decimal | None
    month_bill: Bill | None
    closed_month: ClosedMonth | None
    pending_month: date | None
    billing: Billing
    last_billing: Billing
    current_bill: PeriodBill
    last_bill: PeriodBill
    estimated: bool
    problems: tuple[str, ...]
    bills: tuple[ClosedMonth, ...]


class ElectrIthaCoordinator(DataUpdateCoordinator[ElectrIthaData]):
    """Keep counters and computed values for one supply."""

    config_entry: ElectrIthaConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ElectrIthaConfigEntry,
        published: PublishedValues,
        regulated: RegulatedValues,
    ) -> None:
        """Read the configuration; nothing is loaded or subscribed yet."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=timedelta(seconds=UPDATE_INTERVAL_SECONDS),
        )
        self.timeline = Timeline.from_data(entry.data)
        self.supply = Supply(
            resident=entry.data[CONF_RESIDENT],
            power_kw=Decimal(str(entry.data[CONF_POWER_KW])),
        )
        self._meters: list[str] = list(entry.data[CONF_METERS])
        self._keep = keep_months(entry.data.get(CONF_KEEP_MONTHS))
        self._regulated = regulated
        self._published = published
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{STORAGE_KEY_PREFIX}.{entry.entry_id}"
        )
        self._counters = Counters(dt_util.now())
        self._history: tuple[ClosedMonth, ...] = ()
        self._unsubscribe: CALLBACK_TYPE | None = None

    @property
    def contract(self) -> Contract:
        """The contract in force today."""
        return self._term(dt_util.now().astimezone(ITALY).date()).contract

    @property
    def billing(self) -> Billing:
        """How the contract in force today is billed."""
        return self._term(dt_util.now().astimezone(ITALY).date()).billing

    def _term(self, day: date) -> Term:
        """Return the contract in force in the month of `day`."""
        return self.timeline.term_for(day)

    def _needed(self, term: Term) -> frozenset[Component]:
        """Return the regulated components the contract of `term` uses."""
        return needed_components(
            regulated=term.contract.price_type is PriceType.REGULATED,
            disp_bt=bool(term.contract.disp_bt),
            resident=self.supply.resident,
            pd=term.contract.dispatching.mode is DispatchingMode.PD,
        )

    @staticmethod
    def _published_names(term: Term) -> tuple[str, ...]:
        """Return the values the contract needs and left to the published ones."""
        return tuple(
            name
            for name in required_market_values(term.contract)
            if name in PUBLISHED_NAMES and name not in term.market
        )

    async def async_setup(self) -> None:
        """Load the saved counters and start listening to the meters."""
        saved = await self._store.async_load()
        if saved:
            self._counters = Counters.from_dict(saved[_COUNTERS])
            months = saved.get(_CLOSED_MONTHS)
            if months is None and saved.get(_CLOSED_MONTH):
                months = [saved[_CLOSED_MONTH]]
            for month in months or ():
                # Fewer months chosen: the older ones go now.
                self._history = remember(
                    self._history, ClosedMonth.from_dict(month), self._keep
                )
        self._counters.keep_meters(self._meters)
        now = dt_util.now()
        self._roll(now)
        self._try_close(now)
        for meter in self._meters:
            self._record(meter, self.hass.states.get(meter), now)
        self._unsubscribe = async_track_state_change_event(
            self.hass, self._meters, self._handle_meter
        )

    async def async_shutdown(self) -> None:
        """Stop listening and save the counters right away."""
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        await self._store.async_save(self._data_to_save())
        await super().async_shutdown()

    async def _async_update_data(self) -> ElectrIthaData:
        """Recompute on the timer, so prices follow band and month changes."""
        now = dt_util.now()
        self._roll(now)
        self._try_close(now)
        return self._compute(now)

    @callback
    def _handle_meter(self, event: Event[EventStateChangedData]) -> None:
        """Take a new meter reading and publish the updated values."""
        now = dt_util.now()
        self._roll(now)
        added = self._record(event.data["entity_id"], event.data["new_state"], now)
        if added:
            self._store.async_delay_save(self._data_to_save, SAVE_DELAY_SECONDS)
            self.async_set_updated_data(self._compute(now))

    def _record(self, meter: str, state: State | None, now: datetime) -> Decimal:
        """Feed one meter state to the counters; return the kWh it added."""
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return Decimal(0)
        unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
        try:
            reading = EnergyConverter.convert(
                float(state.state), unit, UnitOfEnergy.KILO_WATT_HOUR
            )
        except ValueError, TypeError, HomeAssistantError:
            _LOGGER.warning(
                "Ignoring %s: state '%s' with unit '%s' is not an energy reading",
                meter,
                state.state,
                unit,
            )
            return Decimal(0)
        return self._counters.record(meter, Decimal(str(reading)), now)

    def _roll(self, now: datetime) -> None:
        """At the month change, try to bill the month that ended."""
        if self._counters.roll(now):
            self._try_close(now)
            self._store.async_delay_save(self._data_to_save, SAVE_DELAY_SECONDS)

    def _closed_month(self) -> ClosedMonth | None:
        """Return the bill of the month before the running one, if made."""
        ended = self._counters.previous
        if ended is None:
            return None
        return next(
            (bill for bill in self._history if bill.energy.month == ended.month),
            None,
        )

    def _pending_month(self) -> MonthEnergy | None:
        """Return the month that ended and has no bill yet."""
        ended = self._counters.previous
        if ended is None or self._closed_month() is not None:
            return None
        return ended

    def _try_close(self, now: datetime) -> None:
        """Bill the month that ended, once its market values are there."""
        ended = self._pending_month()
        if ended is None:
            return
        waited = now.astimezone(ITALY).date() - self._counters.current.month
        term = self._term(ended.month)
        values, pending = self._read_values(term, ended.month)
        last_day = month_bounds(ended.month.year, ended.month.month)[1]
        rates, estimated_from = self._rates(term, last_day)
        wait_days = CLOSE_WAIT_DAYS
        published_names = self._published_names(term)
        if estimated_from is not None or any(
            name in published_names for name in pending
        ):
            wait_days = PUBLISHED_CLOSE_WAIT_DAYS
        if (pending or estimated_from) and waited < timedelta(days=wait_days):
            return
        if pending:
            _LOGGER.warning(
                "Billing %s with the market values available: %s never "
                "reported that month",
                f"{ended.month:%Y-%m}",
                ", ".join(sorted(pending)),
            )
        if estimated_from is not None:
            _LOGGER.warning(
                "Billing %s with the last regulated values known: none "
                "published from %s",
                f"{ended.month:%Y-%m}",
                estimated_from.isoformat(),
            )
        self._history = remember(
            self._history, self._close(ended, term, values, rates), self._keep
        )
        self._store.async_delay_save(self._data_to_save, SAVE_DELAY_SECONDS)

    def _rates(self, term: Term, until: date) -> tuple[tuple[Rate, ...], date | None]:
        """Return the regulated values up to `until`, and from when estimated."""
        table = self._regulated.table()
        return extended(table, until, self._needed(term))

    @staticmethod
    def _used(contract: Contract, values: dict[str, Decimal]) -> dict[str, Decimal]:
        """Return the market values `contract` is priced with."""
        return {
            name: values[name]
            for name in required_market_values(contract)
            if name in values
        }

    def _close(
        self,
        energy: MonthEnergy,
        term: Term,
        values: dict[str, Decimal],
        rates: tuple[Rate, ...],
    ) -> ClosedMonth:
        """Bill a whole month with its contract and the given market values."""
        contract = term.contract
        reference = ContractRef.of(contract)
        last_day = calendar.monthrange(energy.month.year, energy.month.month)[1]
        try:
            market = build_market(contract, values)
            bill = compute_bill(
                contract,
                self.supply,
                [
                    Period(
                        start=energy.month,
                        end=energy.month.replace(day=last_day),
                        kwh=energy.by_contract_band(contract.time_bands),
                        pun=market.pun,
                        dispatching=market.dispatching,
                        capacity=market.capacity,
                        cdispd=market.cdispd,
                    )
                ],
                rates,
            )
        except (CalculationError, RegulatedDataError) as err:
            _LOGGER.warning("Could not bill %s: %s", energy.month.isoformat(), err)
            return ClosedMonth.failed(energy, str(err), reference)
        return ClosedMonth.billed(energy, bill, reference, self._used(contract, values))

    def _running_values(
        self, term: Term, day: date
    ) -> tuple[dict[str, Decimal], set[str]]:
        """Read the market values for the running month.

        Also return the published values that are not the month's own yet.
        """
        values, _ = self._read_values(term, None)
        pending: set[str] = set()
        for name in self._published_names(term):
            published = self._published.month_value(name, day.replace(day=1))
            if published is None:
                pending.add(name)
                published = self._published.latest_value(name, day)
            if published is not None:
                values[name] = published.eur_kwh
        return values, pending

    def _read_values(
        self, term: Term, month: date | None
    ) -> tuple[dict[str, Decimal], set[str]]:
        """Read the market values of `term` from their entities or fixed numbers.

        With a `month`, prefer states that report that month, add the
        published values of that month, and return the names of the values
        that are not the month's own: their last known value stands in. The
        published values of the running month are added by `_market`.
        """
        values: dict[str, Decimal] = {}
        pending: set[str] = set()
        for name, source in term.market.items():
            if not isinstance(source, str):
                values[name] = Decimal(str(source))
                continue
            state = self.hass.states.get(source)
            if month is not None and state is not None:
                state, found = self._state_for_month(source, state, month)
                if not found:
                    pending.add(name)
            value = self._state_value(state)
            if value is not None:
                values[name] = value
        if month is not None:
            last_day = month_bounds(month.year, month.month)[1]
            for name in self._published_names(term):
                published = self._published.month_value(name, month)
                if published is None:
                    pending.add(name)
                    published = self._published.latest_value(name, last_day)
                if published is not None:
                    values[name] = published.eur_kwh
        return values, pending

    def _state_for_month(
        self, entity_id: str, state: State, month: date
    ) -> tuple[State, bool]:
        """Return the state of `entity_id`, or of its twin, that refers to `month`.

        The second value is False when the entity reports a month but neither
        it nor its twin reports `month`, complete.
        """
        wanted = f"{month:%Y-%m}"
        if ATTR_MONTH not in state.attributes:
            return state, True
        candidates = [state]
        twin = self._previous_twin(entity_id)
        if twin is not None:
            candidates.append(twin)
        for candidate in candidates:
            if candidate.attributes.get(ATTR_MONTH) == wanted:
                return candidate, candidate.attributes.get("complete", True) is True
        return state, False

    def _previous_twin(self, entity_id: str) -> State | None:
        """Return the state of the last-month twin of an electrITHA sensor."""
        registry = er.async_get(self.hass)
        entry = registry.async_get(entity_id)
        if (
            entry is None
            or entry.platform != DOMAIN
            or not entry.unique_id.endswith(_CURRENT_SUFFIX)
        ):
            return None
        unique_id = entry.unique_id.removesuffix(_CURRENT_SUFFIX) + _PREVIOUS_SUFFIX
        twin = registry.async_get_entity_id(entry.domain, DOMAIN, unique_id)
        return None if twin is None else self.hass.states.get(twin)

    @staticmethod
    def _state_value(state: State | None) -> Decimal | None:
        """Return a state as EUR/kWh, or None when it has no usable number."""
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        try:
            value = Decimal(state.state)
        except InvalidOperation:
            return None
        if not value.is_finite():
            return None
        return to_eur_per_kwh(value, state.attributes.get(ATTR_UNIT_OF_MEASUREMENT))

    def _compute(self, now: datetime) -> ElectrIthaData:
        """Compute everything the sensors show for the instant `now`."""
        day: date = now.astimezone(ITALY).date()
        band = band_at(now)
        energy = self._counters.current
        pending = self._pending_month()
        term = self._term(energy.month)
        contract = term.contract
        problems: list[str] = []
        price: UnitPrice | None = None
        fixed: Decimal | None = None
        bill: Bill | None = None
        last_day = month_bounds(day.year, day.month)[1]
        rates, estimated_from = self._rates(term, last_day)
        regulated_estimated = estimated_from is not None and estimated_from <= day

        try:
            fixed = fixed_cost_per_day(contract, self.supply, day, rates)
        except RegulatedDataError as err:
            problems.append(str(err))
        values, provisional = self._running_values(term, day)
        try:
            market: Market = build_market(contract, values)
            price = unit_price(
                contract,
                self.supply,
                market,
                day,
                contract_band(band, contract.time_bands),
                energy.total,
                rates=rates,
            )
            bill = month_to_date(
                contract,
                self.supply,
                market,
                day,
                energy.by_contract_band(contract.time_bands),
                rates,
            )
        except (CalculationError, RegulatedDataError) as err:
            if str(err) not in problems:
                problems.append(str(err))

        reference = ContractRef.of(contract)
        if bill is not None:
            running = ClosedMonth.billed(
                energy, bill, reference, self._used(contract, values)
            )
        else:
            running = ClosedMonth.failed(energy, "; ".join(problems), reference)
        bills = (*self._history, running)
        last_period = self.timeline.previous_period(energy.month)

        return ElectrIthaData(
            moment=now,
            band=band,
            energy=energy,
            unit_price=price,
            fixed_cost_per_day=fixed,
            month_bill=bill,
            closed_month=self._closed_month(),
            pending_month=None if pending is None else pending.month,
            billing=term.billing,
            last_billing=self._term(last_period[0]).billing,
            current_bill=period_bill(
                self.timeline.period(energy.month), bills, until=energy.month
            ),
            last_bill=period_bill(last_period, bills),
            estimated=(bool(term.market) or bool(provisional) or regulated_estimated),
            problems=tuple(problems),
            bills=bills,
        )

    def _data_to_save(self) -> dict[str, Any]:
        """Return what goes to disk."""
        last = self._history[-1] if self._history else None
        return {
            _COUNTERS: self._counters.to_dict(),
            _CLOSED_MONTHS: [bill.to_dict() for bill in self._history],
            _CLOSED_MONTH: None if last is None else last.to_dict(),
        }
