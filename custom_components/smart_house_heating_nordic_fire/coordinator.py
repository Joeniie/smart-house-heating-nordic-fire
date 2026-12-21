"""Price acquisition, advisory planning, and independent safety supervision."""

import asyncio
import logging
import math
from collections import deque
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from homeassistant.components import persistent_notification
from homeassistant.components.climate import ClimateEntityFeature
from homeassistant.const import ATTR_TEMPERATURE
from homeassistant.core import Context, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import DOMAIN
from .controller import ClimateSnapshot, SafeController
from .fuel_cost import PelletFuel
from .ha_inputs import fetch_ha_weather
from .input_validation import (
    check_unit,
    data_timestamp,
    entity_prices,
    indoor_reading,
    resolve_price_options,
)
from .models import Forecast, PricePoint, Settings
from .nordic_fire import InterlockAction, classify_status, evaluate_pellet_interlock
from .planner import build_plan
from .providers import async_fetch_forecast, fetch_energyzero, fetch_weather
from .readiness import control_readiness

_LOGGER = logging.getLogger(__name__)
# Bounds for a live per-bag price read from the status sensor's attribute.
LIVE_BAG_PRICE_RANGE = (1.0, 100.0)
# Climate modes in which a source without hvac_action is assumed to be heating.
HEAT_MODES = ("heat", "heat_cool", "auto")
# Learned air-conditioning usage: measured / modelled electricity.
HP_FACTOR_RANGE = (0.5, 2.0)
# Weight of one learning hour; small so a single odd hour hardly matters.
HP_LEARNING_WEIGHT = 0.1
# Only hours in which the airco really ran teach the model (average kW).
HP_LEARNING_MIN_KW = 0.15
# Stored learning from an older method is discarded and learning restarts.
HP_LEARNING_METHOD = 2
# A meter jump above this in one tick is treated as a glitch, not usage.
MAX_ENERGY_STEP_KWH = 2.0


def desired_temperature_entity(coordinator):
    """The optional manual comfort-target helper; empty means disabled."""
    options = getattr(coordinator, "options", None) or {}
    return options.get("desired_temperature_entity_id") or None


def hp_energy_entity(coordinator):
    """Return the air-conditioning energy meter, or None when not configured."""
    if not getattr(getattr(coordinator, "settings", None), "heat_pump", None):
        return None
    return coordinator.options.get("hp_energy_entity_id") or None


def planning_settings(coordinator):
    """Settings with the learned air-conditioning usage applied to its COP.

    A factor above 1 means the airco uses more electricity than modelled, so
    its effective COP is lower: cop_correction / factor.
    """
    settings = coordinator.settings
    factor = getattr(coordinator, "hp_usage_factor", 1.0) or 1.0
    hp = settings.heat_pump
    if hp is None or factor == 1.0:
        return settings
    correction = min(200.0, max(10.0, hp.cop_correction / factor))
    return replace(settings, heat_pump=replace(hp, cop_correction=correction))


def finite(value):
    """Unknown, unavailable, null, booleans and nonfinite numbers are missing."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        result = float(value)
    except ValueError, TypeError, OverflowError:
        return None
    return result if math.isfinite(result) else None


class HAClimateAdapter:
    """Expose supported Heat/Off modes and bounded targets through HA services."""

    def __init__(self, hass, store):
        self.hass = hass
        self.store = store
        self.context = None
        self._command_contexts = deque(maxlen=32)

    async def read(self, entity_id):
        return self.snapshot_from_state(entity_id, self.hass.states.get(entity_id))

    def snapshot_from_state(self, entity_id, state):
        """Use the event's state so transient manual changes cannot disappear."""
        if state is None:
            return None
        attributes = state.attributes
        features = finite(attributes.get("supported_features", 0))
        supported = features is not None and features >= 0 and features.is_integer()
        return ClimateSnapshot(
            entity_id=entity_id,
            hvac_mode=state.state,
            command_owned=self.own_event(state),
            hvac_modes=tuple(v for v in attributes.get("hvac_modes", ()) if isinstance(v, str))
            if isinstance(attributes.get("hvac_modes", ()), (list, tuple))
            else (),
            target_temperature=finite(attributes.get(ATTR_TEMPERATURE)),
            temperature_unit=attributes.get("temperature_unit"),
            min_temperature=finite(attributes.get("min_temp")),
            max_temperature=finite(attributes.get("max_temp")),
            target_step=finite(attributes["target_temp_step"])
            if "target_temp_step" in attributes
            and finite(attributes["target_temp_step"]) is not None
            else 0
            if "target_temp_step" in attributes
            else None,
            available=state.state not in ("unknown", "unavailable")
            and supported
            and bool(int(features) & ClimateEntityFeature.TARGET_TEMPERATURE),
        )

    async def write(self, entity_id, target):
        snapshot = await self.read(entity_id)
        if (
            not SafeController._snapshot_usable(snapshot, entity_id)
            or not snapshot.min_temperature <= target <= snapshot.max_temperature
        ):
            raise ValueError("Thermostat cannot safely accept a Celsius heat target")
        # Reject targets the device would silently round. Users can select
        # compatible comfort/setback/schedule values without hidden adjustments.
        step = snapshot.target_step
        if "target_temp_step" in self.hass.states.get(entity_id).attributes and (
            step is None or step <= 0 or abs(target / step - round(target / step)) > 1e-6
        ):
            raise ValueError(
                "Thermostat temperature step is unknown or incompatible with the target"
            )
        context = (
            Context(user_id=self.context.user_id, parent_id=self.context.id)
            if self.context
            else Context()
        )
        self._command_contexts.append(context.id)
        async with asyncio.timeout(15):
            await self.hass.services.async_call(
                "climate",
                "set_temperature",
                {"entity_id": entity_id, "temperature": target},
                blocking=True,
                context=context,
            )

    def own_event(self, state):
        return state is not None and state.context.id in self._command_contexts

    async def write_state(self, entity_id, mode, target):
        snapshot = await self.read(entity_id)
        if (
            snapshot is None
            or not snapshot.available
            or snapshot.hvac_mode not in ("heat", "off")
            or mode == "heat"
            and not SafeController._snapshot_usable(snapshot, entity_id, allow_off=True)
            or mode not in snapshot.hvac_modes
            or mode not in ("heat", "off")
        ):
            raise ValueError("Thermostat cannot accept this operating mode")
        if mode == "heat":
            if target is None or not snapshot.min_temperature <= target <= snapshot.max_temperature:
                raise ValueError("Target is outside device limits")
            step = snapshot.target_step
            if "target_temp_step" in self.hass.states.get(entity_id).attributes and (
                step is None or step <= 0 or abs(target / step - round(target / step)) > 1e-6
            ):
                raise ValueError("Target does not match the device step")
            service, data = (
                "set_temperature",
                {"entity_id": entity_id, "hvac_mode": "heat", "temperature": target},
            )
        else:
            service, data = (
                "set_hvac_mode",
                {"entity_id": entity_id, "hvac_mode": "off"},
            )
        context = (
            Context(user_id=self.context.user_id, parent_id=self.context.id)
            if self.context
            else Context()
        )
        self._command_contexts.append(context.id)
        async with asyncio.timeout(15):
            await self.hass.services.async_call(
                "climate", service, data, blocking=True, context=context
            )

    async def save_journal(self, journal):
        await self.store.async_save(journal)


class HeatingCoordinator(DataUpdateCoordinator):
    """Poll clouds every 15 minutes; supervise control every minute and on state changes."""

    def __init__(self, hass, entry, options):
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            config_entry=entry,
            update_interval=timedelta(minutes=15),
        )
        self.entry = entry
        self.options = options
        self.settings = Settings.from_mapping(options)
        self.session = async_get_clientsession(hass)
        self.store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.ownership")
        self.adapter = HAClimateAdapter(hass, self.store)
        self.controller = None
        self.forecast = Forecast(
            (),
            (),
            (),
            datetime.min.replace(tzinfo=UTC),
            datetime.min.replace(tzinfo=UTC),
        )
        self.plan = None
        self.planning_inputs = None
        self.last_error = None
        self._unsubscribers = []
        self._tick_lock = asyncio.Lock()
        self._closing = False
        self._provider_failures = 0
        self._provider_error = None
        self._last_cheapest = None
        # Switch guards: the last requested selection and pellet transitions.
        self._guard_selection = None
        self._pellet_changed_at = None
        self.switch_guard = None
        self.interlock_reason = None
        self._pellet_wait_since = None
        self._pellet_wait_notified = False
        self._pellet_bag_price = None
        self.last_advice = None
        self.last_advice_inputs = None
        self.history = []
        self.history_store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.history")
        self.cost_history = []
        self.cost_store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.daily_costs")
        self.stock_store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.pellet_stock")
        self.pellet_stock = None  # Bags; None until the user enters a stock.
        self._stock_low_notified = False
        self._cost_last_at = None
        # Measured air-conditioning energy and the learned usage factor.
        self.learning_store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.hp_learning")
        self.hp_usage_factor = 1.0
        self.hp_learning_samples = 0
        self.hp_learning_updated_at = None
        self._energy_last = None
        self._learn_measured = 0.0
        self._learn_expected = 0.0
        self._learn_minutes = 0.0
        self.cost_activity = None
        self._test_entities = set()
        self._test_task = None

    async def async_initialize(self):
        journal = await self.store.async_load()
        history = await self.history_store.async_load()
        costs = await self.cost_store.async_load()
        if isinstance(costs, list):
            self.cost_history = sorted(
                [
                    item
                    for item in costs
                    if isinstance(item, dict) and isinstance(item.get("date"), str)
                ],
                key=lambda item: item["date"],
            )[-30:]
        self._cost_last_at = datetime.now(UTC)
        stock = await self.stock_store.async_load()
        if isinstance(stock, dict):
            bags = finite(stock.get("bags"))
            self.pellet_stock = max(0.0, bags) if bags is not None else None
            self._stock_low_notified = stock.get("low_notified") is True
        learning = await self.learning_store.async_load()
        if isinstance(learning, dict) and learning.get("method") == HP_LEARNING_METHOD:
            factor = finite(learning.get("factor"))
            low, high = HP_FACTOR_RANGE
            if factor is not None and low <= factor <= high:
                self.hp_usage_factor = factor
            samples = learning.get("samples")
            self.hp_learning_samples = samples if isinstance(samples, int) else 0
            self.hp_learning_updated_at = learning.get("updated_at")
        if isinstance(history, list):
            self.history = [item for item in history if isinstance(item, dict)][-3:]
        self.controller = SafeController(
            self.adapter,
            journal=journal,
            min_dwell_seconds=self.options["min_dwell_seconds"],
            autonomous=True,
        )
        await self.controller.async_recover()
        # Failed initial data retrieval still exposes a clear advisory status.
        await self.async_refresh()

    @callback
    def async_start(self):
        self._unsubscribers.append(
            async_track_time_interval(self.hass, self.async_tick, timedelta(minutes=1))
        )
        watched = (
            self.mapped_entities
            + [desired_temperature_entity(self)]
            + [
                self.options.get(key)
                for key in (
                    "indoor_temperature_entity_id",
                    "electricity_price_entity_id",
                    "gas_price_entity_id",
                    "pellet_status_entity_id",
                    "weather_entity_id",
                )
            ]
        )
        watched = [entity_id for entity_id in watched if entity_id]
        if watched:
            self._unsubscribers.append(
                async_track_state_change_event(self.hass, watched, self.async_state_changed)
            )
        # Inputs can become ready between the initial refresh and listener
        # attachment. Re-read them after HA finishes loading all integrations.
        self._unsubscribers.append(async_at_started(self.hass, self._async_started))

    async def _async_started(self, _hass):
        if self._closing:
            return
        await self.async_tick()
        if not self._closing and self._provider_failures:
            # A network/provider failure during early boot gets another chance
            # once HA is running. The coordinator coalesces refresh requests.
            await self.async_request_refresh()

    @property
    def mapped_entities(self):
        return [
            s.climate_entity_id
            for s in (self.settings.heat_pump, self.settings.boiler)
            if s and s.climate_entity_id
        ]

    def indoor(self):
        return indoor_reading(self.hass, self.options)

    def _local_forecast(self, now, weather, weather_fetched_at):
        options = resolve_price_options(self.hass, self.options)
        electricity = self.hass.states.get(options.get("electricity_price_entity_id", ""))
        if electricity is None or electricity.state in ("unknown", "unavailable"):
            raise ValueError("Electricity price sensor is unavailable")
        unit = check_unit(electricity, options["electricity_price_factor"])
        if unit:
            raise ValueError(unit[1])
        points = entity_prices(electricity, options, now)
        gas_points = ()
        updated, _ = data_timestamp(
            electricity, options.get("electricity_fetched_at_attribute", "fetched_at")
        )
        if updated > now + timedelta(minutes=5):
            raise ValueError("Electricity source fetch timestamp is in the future")
        if self.settings.boiler and not self.options.get("pellet_status_entity_id"):
            try:
                gas_points = self._local_gas(now, options)
                if self.last_error == "invalid_gas_price":
                    self.last_error = self._provider_error
            except ValueError, TypeError, KeyError:
                self.last_error = "invalid_gas_price"
        return Forecast(tuple(points), gas_points, tuple(weather), updated, weather_fetched_at)

    def _local_gas(self, now, options):
        gas = self.hass.states.get(options.get("gas_price_entity_id", ""))
        value = finite(gas.state) if gas else None
        if value is None:
            raise ValueError("Gas price sensor is unavailable or not numeric")
        unit = check_unit(gas, options["gas_price_factor"], gas=True)
        if unit:
            raise ValueError(unit[1])
        gas_fetched, _ = data_timestamp(gas, options.get("gas_fetched_at_attribute", "fetched_at"))
        if gas_fetched > now + timedelta(minutes=5):
            raise ValueError("Gas price report timestamp is in the future")
        # Gas tariffs commonly update once daily. Their independent age
        # bound is max_gas_carry_hours, not electricity's polling interval.
        # Anchor to the actual report so a rebuild cannot extend validity.
        # The planner labels every hour after this first hour estimated.
        start = gas_fetched.replace(minute=0, second=0, microsecond=0)
        gas_points = (
            PricePoint(start, start + timedelta(hours=1), value * options["gas_price_factor"]),
        )
        return gas_points

    async def _async_update_data(self):
        if self._closing:
            return self.plan
        now = datetime.now(UTC)
        try:
            if self.options["price_source"] == "energyzero":
                if self.options.get("weather_entity_id"):
                    prices, (weather, weather_fetched) = await asyncio.gather(
                        fetch_energyzero(self.session, self.settings, now),
                        fetch_ha_weather(self.hass, self.options["weather_entity_id"]),
                    )
                    forecast = Forecast(prices[0], prices[1], tuple(weather), now, weather_fetched)
                else:
                    forecast = await async_fetch_forecast(self.session, self.settings, now)
                if (
                    not forecast.weather
                    or self.settings.heat_pump
                    and not forecast.electricity
                    or self.settings.boiler
                    and not forecast.gas
                ):
                    raise ValueError("Provider forecast has no data for an enabled source")
            else:
                if self.options.get("weather_entity_id"):
                    weather, weather_fetched = await fetch_ha_weather(
                        self.hass, self.options["weather_entity_id"]
                    )
                else:
                    weather = await fetch_weather(self.session, self.settings, now)
                    weather_fetched = now
                if not weather:
                    raise ValueError("Weather provider returned no forecast intervals")
                # Weather and mapped prices are independent inputs. Keep a
                # successful weather fetch even when price entities are still
                # unavailable; _rebuild reads those entities independently.
                forecast = replace(
                    self.forecast,
                    weather=tuple(weather),
                    weather_fetched_at=weather_fetched,
                )
            if self._closing:
                return self.plan
            self.forecast = forecast
            self._provider_failures = 0
            self._provider_error = None
            self.update_interval = timedelta(minutes=15)
            self.last_error = None
        except (
            ValueError,
            TypeError,
            KeyError,
            TimeoutError,
            OSError,
            HomeAssistantError,
        ) as err:
            if self._closing:
                return self.plan
            self._provider_error = type(err).__name__
            self.last_error = self._provider_error
            self._provider_failures = min(self._provider_failures + 1, 5)
            self.update_interval = timedelta(
                seconds=min(30 * 2 ** (self._provider_failures - 1), 300)
            )
            _LOGGER.debug("Price/weather update failed: %s", err)
        if self._closing:
            return self.plan
        await self._rebuild(now)
        return self.plan

    async def _rebuild(self, now):
        if self.options["price_source"] == "home_assistant" and self.forecast:
            try:
                self.forecast = self._local_forecast(
                    now, self.forecast.weather, self.forecast.weather_fetched_at
                )
                if self.last_error == "invalid_local_prices":
                    self.last_error = self._provider_error
            except ValueError, TypeError, KeyError:
                # Never keep planning or controlling from the last good local
                # price snapshot after its source becomes invalid or unavailable.
                self.forecast = replace(
                    self.forecast,
                    electricity=(),
                    gas=(),
                    prices_fetched_at=datetime.min.replace(tzinfo=UTC),
                )
                self.last_error = "invalid_local_prices"
        if getattr(self, "_closing", False):
            return
        inside, updated = self.indoor()
        reported_at = updated.isoformat() if updated else None
        origin = "live"
        if inside is None:
            inside = finite(self.options.get("inside_temperature"))
            if inside is not None:
                origin = "input"
        if updated and updated > now + timedelta(minutes=5):
            # A future timestamp is invalid. An old last_reported timestamp
            # alone does not mean a stable numeric sensor reading is stale.
            origin = "estimated"
        desired_entity = desired_temperature_entity(self)
        desired_state = self.hass.states.get(desired_entity) if desired_entity else None
        desired_target = (
            finite(desired_state.state)
            if desired_state and desired_state.state not in ("unknown", "unavailable")
            else None
        )
        if desired_target is not None and not 5 <= desired_target <= 30:
            desired_target = None
        # Preserve the exact inputs used for this advice calculation.
        self.planning_inputs = {
            "inside_temperature": inside,
            "desired_temperature": desired_target,
            "reported_at": reported_at,
            "origin": origin,
            "generated_at": now,
        }
        pellet_cost = None
        if self.options.get("pellet_status_entity_id") and self.settings.boiler:
            pellet_fuel = PelletFuel.from_options(self.options)
            pellet_status = self.hass.states.get(self.options["pellet_status_entity_id"])
            # Optional: a ``fuel_price_eur`` attribute on the status sensor is a
            # live price per bag and overrides the configured bag price. Values
            # outside the configurable range are ignored.
            live_fuel_price = (
                finite(pellet_status.attributes.get("fuel_price_eur")) if pellet_status else None
            )
            low, high = LIVE_BAG_PRICE_RANGE
            if live_fuel_price is not None and low <= live_fuel_price <= high:
                pellet_fuel = replace(pellet_fuel, price_per_bag_eur=live_fuel_price)
            pellet_cost = pellet_fuel.cost_per_useful_kwh
            self._pellet_bag_price = pellet_fuel.price_per_bag_eur
        self.plan = build_plan(
            planning_settings(self),
            self.forecast,
            now,
            inside,
            pellet_cost_per_useful_kwh=pellet_cost,
            current_target=desired_target,
        )
        if self.plan.slots:
            self.last_advice = self.plan
            self.last_advice_inputs = dict(self.planning_inputs)
            record = asdict(self.plan.slots[0])
            record.update(start=record["start"].isoformat(), end=record["end"].isoformat())
            cutoff = (now - timedelta(hours=2)).replace(minute=0, second=0, microsecond=0)
            history = [
                item
                for item in self.history
                if isinstance(item.get("start"), str)
                and item["start"] != record["start"]
                and item["start"] >= cutoff.isoformat()
            ]
            history = sorted([*history, record], key=lambda item: item["start"])[-3:]
            if history != self.history:
                self.history = history
                try:
                    await self.history_store.async_save(history)
                except OSError:
                    _LOGGER.debug("Could not save advisory history")

    async def async_state_changed(self, event):
        if self._closing:
            return
        # A comfort setpoint change updates the recommendation only. In
        # particular, do not enter async_tick/_control from this event.
        if desired_temperature_entity(self) and event.data.get(
            "entity_id"
        ) == desired_temperature_entity(self):
            await self._rebuild(datetime.now(UTC))
            self._publish_plan()
            return
        if (
            event.data["entity_id"] in self.mapped_entities
            or event.data["entity_id"] in self._test_entities
        ):
            entity_id = event.data["entity_id"]
            snapshot = self.adapter.snapshot_from_state(entity_id, event.data.get("new_state"))
            if snapshot is None:
                snapshot = ClimateSnapshot(entity_id, "unavailable", None, available=False)
            state = event.data.get("new_state")
            old = event.data.get("old_state")
            own = self.adapter.own_event(state)
            changed_control = bool(
                state
                and old
                and (
                    state.state != old.state
                    or state.attributes.get(ATTR_TEMPERATURE)
                    != old.attributes.get(ATTR_TEMPERATURE)
                )
            )
            manual = bool(
                changed_control and (state.context.user_id or state.context.parent_id) and not own
            )
            if self.controller.testing and manual:
                self.controller.test_manual_entities.add(entity_id)
            await self.controller.async_external_change(
                snapshot, now=datetime.now(UTC), own_command=own, manual_command=manual
            )
        await self.async_tick()

    async def async_tick(self, now=None):
        if self._closing:
            return
        async with self._tick_lock:
            if self._closing:
                return
            now = now or datetime.now(UTC)
            await self._rebuild(now)
            if not self.controller.armed:
                if self.controller.recovery_pending:
                    await self.controller.async_recover(now=now)
            else:
                await self._control(now)
            # Cost accounting observes real source activity and is deliberately
            # independent of autonomous-control readiness/armed state.
            await self._record_daily_cost(now)
            self._publish_plan()

    async def _record_daily_cost(self, now):
        """Accrue estimated costs for sources that are actually heating.

        Autonomous control is not a prerequisite: manually operated sources and
        advice-only operation are included. Rates come from the current planner
        model, so this remains an estimate rather than a meter reading.
        """
        previous = self._cost_last_at
        self._cost_last_at = now
        measured = self._energy_delta()
        if previous is None:
            return
        seconds = (now - previous).total_seconds()
        if seconds <= 0 or seconds > 120:
            return
        plan = self.plan if self.plan and self.plan.slots else self.last_advice
        if not plan or not plan.slots:
            return
        slot = next((item for item in plan.slots if item.start <= now < item.end), None)
        if slot is None:
            return

        active = {}
        activity = {}
        for source in self.settings.sources:
            entity_id = source.climate_entity_id
            state = self.hass.states.get(entity_id) if entity_id else None
            if state is None or state.state in ("off", "unknown", "unavailable"):
                activity[source.kind] = state.state if state else "missing"
                continue
            action = state.attributes.get("hvac_action")
            if action == "heating":
                active[source.kind] = True
                activity[source.kind] = "heating"
            elif source.kind == "gas" and self.options.get("pellet_status_entity_id"):
                pellet_status = self.hass.states.get(self.options["pellet_status_entity_id"])
                # Nordic Fire reports WORK while burning; see nordic_fire.py.
                running = bool(pellet_status and classify_status(pellet_status.state).is_running)
                active[source.kind] = running
                activity[source.kind] = (
                    f"status {pellet_status.state}" if pellet_status else "status missing"
                )
            elif action in (None, "", "unknown", "unavailable") and state.state in HEAT_MODES:
                # Many air conditioners never report hvac_action; a heating
                # mode is then the best available sign that they are heating.
                active[source.kind] = True
                activity[source.kind] = f"mode {state.state} (no hvac_action)"
            else:
                activity[source.kind] = f"mode {state.state}, action {action}"
        active = {kind: True for kind, on in active.items() if on}
        fraction = seconds / 3600
        if measured is not None:
            activity["hp_meter_kwh"] = round(measured, 4)
            await self._learn_hp_usage(slot, measured, active, fraction, now)
        self.cost_activity = activity

        amounts = {}
        if measured is not None:
            # A meter replaces the estimate: real kWh times this hour's price.
            if measured > 0 and slot.electricity_price is not None:
                amounts["hp"] = measured * max(0.0, float(slot.electricity_price))
        elif active.get("hp") and slot.hp_hourly_cost is not None:
            amounts["hp"] = max(0.0, float(slot.hp_hourly_cost)) * fraction
        if active.get("gas") and slot.gas_hourly_cost is not None:
            amounts["gas"] = max(0.0, float(slot.gas_hourly_cost)) * fraction
        if not amounts:
            return

        day = now.astimezone(ZoneInfo(self.settings.timezone)).date().isoformat()
        record = next((item for item in self.cost_history if item.get("date") == day), None)
        if record is None:
            record = {
                "date": day,
                "total_eur": 0.0,
                "sources": {"hp": 0.0, "gas": 0.0},
                "basis": "estimated_observed_activity",
            }
            self.cost_history.append(record)
        if measured is not None and measured > 0:
            record["hp_kwh"] = round(float(record.get("hp_kwh", 0)) + measured, 4)
            record["basis"] = "measured_hp_estimated_pellet"
        for source, amount in amounts.items():
            record["sources"][source] = round(float(record["sources"].get(source, 0)) + amount, 5)
            record["total_eur"] = round(float(record.get("total_eur", 0)) + amount, 5)
            bag_price = getattr(self, "_pellet_bag_price", None)
            if source == "gas" and self.options.get("pellet_status_entity_id") and bag_price:
                # Estimated bags burned: cost of the delivered heat / bag price.
                bags = amount / bag_price
                record["pellet_bags"] = round(float(record.get("pellet_bags", 0)) + bags, 4)
                if getattr(self, "pellet_stock", None) is not None:
                    self.pellet_stock = max(0.0, self.pellet_stock - bags)
                    await self._async_stock_changed()
        self.cost_history = sorted(self.cost_history, key=lambda item: item.get("date", ""))[-30:]
        try:
            await self.cost_store.async_save(self.cost_history)
        except OSError:
            _LOGGER.warning("Could not save estimated daily heating costs")

    def _energy_delta(self):
        """Return kWh used by the air conditioner since the last tick.

        None means no usable meter (not configured, unavailable or the first
        reading); estimates are used then. A daily meter that returns to zero
        at midnight counts its new value as usage.
        """
        entity_id = hp_energy_entity(self)
        state = self.hass.states.get(entity_id) if entity_id else None
        value = finite(state.state) if state is not None else None
        if value is not None:
            unit = state.attributes.get("unit_of_measurement")
            value = value / 1000 if unit == "Wh" else value * 1000 if unit == "MWh" else value
        previous, self._energy_last = getattr(self, "_energy_last", None), value
        if value is None or previous is None or value < 0:
            return None
        delta = value - previous if value >= previous else value
        return delta if delta <= MAX_ENERGY_STEP_KWH else None

    async def _learn_hp_usage(self, slot, measured, active, fraction, now):
        """Compare metered and modelled electricity while only the airco heats.

        Hours in which the pellet stove also burns are skipped: the heat is
        then shared and the airco's part cannot be known.
        """
        hp = self.settings.heat_pump
        state = self.hass.states.get(hp.climate_entity_id) if hp and hp.climate_entity_id else None
        if (
            not self.options.get("hp_learning_enabled", True)
            or state is None
            or state.state not in HEAT_MODES
            or active.get("gas")
            or not slot.cop
        ):
            return
        expected = min(hp.capacity_kw, slot.heat_demand_kw) / slot.cop * fraction
        self._learn_measured += measured
        self._learn_expected += expected
        self._learn_minutes += fraction * 60
        if self._learn_minutes < 60:
            return
        measured_kwh, expected_kwh = self._learn_measured, self._learn_expected
        hours = self._learn_minutes / 60
        self._learn_measured = self._learn_expected = self._learn_minutes = 0.0
        # Hours in which the airco mostly stood still (room already warm, for
        # example after the pellet stove) say nothing about its efficiency.
        if expected_kwh < 0.05 or measured_kwh / hours < HP_LEARNING_MIN_KW:
            return
        ratio = min(4.0, max(0.25, measured_kwh / expected_kwh))
        low, high = HP_FACTOR_RANGE
        factor = self.hp_usage_factor * ratio**HP_LEARNING_WEIGHT
        self.hp_usage_factor = round(min(high, max(low, factor)), 4)
        self.hp_learning_samples += 1
        self.hp_learning_updated_at = now.isoformat()
        await self._async_save_learning()

    async def async_set_hp_usage_factor(self, percent):
        """Set the correction by hand, e.g. back to 100 % to restart learning."""
        value = finite(percent)
        low, high = HP_FACTOR_RANGE
        if value is None or not low * 100 <= value <= high * 100:
            raise HomeAssistantError("Enter a correction between 50 and 200 %.")
        self.hp_usage_factor = round(value / 100, 4)
        self.hp_learning_samples = 0
        self._learn_measured = self._learn_expected = self._learn_minutes = 0.0
        await self._async_save_learning()
        await self.async_tick()

    async def _async_save_learning(self):
        try:
            await self.learning_store.async_save(
                {
                    "method": HP_LEARNING_METHOD,
                    "factor": self.hp_usage_factor,
                    "samples": self.hp_learning_samples,
                    "updated_at": self.hp_learning_updated_at,
                }
            )
        except OSError:
            _LOGGER.warning("Could not save the learned air conditioning usage")

    def pellet_days_left(self, now=None):
        """Estimate days of stock left from the last 7 days of bag usage."""
        if self.pellet_stock is None:
            return None
        now = now or datetime.now(UTC)
        today = now.astimezone(ZoneInfo(self.settings.timezone)).date()
        recent = [
            float(item.get("pellet_bags", 0) or 0)
            for item in self.cost_history
            if isinstance(item.get("date"), str)
            and 0 < (today - datetime.fromisoformat(item["date"]).date()).days <= 7
        ]
        per_day = sum(recent) / 7 if recent else 0
        return round(self.pellet_stock / per_day, 1) if per_day > 0 else None

    async def async_set_pellet_stock(self, bags):
        """Set the stock after buying or counting bags; re-arms the low alert."""
        value = finite(bags)
        if value is None or not 0 <= value <= 1000:
            raise HomeAssistantError("Enter a pellet stock between 0 and 1000 bags.")
        self.pellet_stock = value
        await self._async_stock_changed()
        self._publish_plan()

    async def _async_stock_changed(self):
        """Persist the stock and notify once when it drops to the threshold."""
        threshold = float(self.options.get("pellet_bags_low_threshold", 3))
        notification_id = f"{DOMAIN}_{self.entry.entry_id}_pellet_stock"
        if threshold > 0 and self.pellet_stock is not None and self.pellet_stock <= threshold:
            if not self._stock_low_notified:
                self._stock_low_notified = True
                dutch = str(getattr(self.hass.config, "language", "")).startswith("nl")
                bags = f"{self.pellet_stock:.1f}".replace(".", "," if dutch else ".")
                days = self.pellet_days_left()
                if dutch:
                    message = f"Nog ongeveer {bags} zakken pellets over voor {self.options['name']}"
                    message += f" (± {days:g} dagen)." if days is not None else "."
                    message += " Vul de voorraad aan in de entiteit Pellet bags in stock."
                    title = "Pellets bijna op"
                else:
                    message = f"About {bags} bags of pellets left for {self.options['name']}"
                    message += f" (about {days:g} days)." if days is not None else "."
                    message += " Update the Pellet bags in stock entity after restocking."
                    title = "Pellets running low"
                persistent_notification.async_create(
                    self.hass, message, title=title, notification_id=notification_id
                )
        elif self._stock_low_notified:
            self._stock_low_notified = False
            persistent_notification.async_dismiss(self.hass, notification_id)
        try:
            await self.stock_store.async_save(
                {"bags": self.pellet_stock, "low_notified": self._stock_low_notified}
            )
        except OSError:
            _LOGGER.warning("Could not save the pellet stock")

    def today_costs(self, now=None):
        """Return today's estimated cost record (local time), if any."""
        now = now or datetime.now(UTC)
        day = now.astimezone(ZoneInfo(self.settings.timezone)).date().isoformat()
        return next((item for item in self.cost_history if item.get("date") == day), None)

    @callback
    def _publish_plan(self):
        """Publish local changes without postponing the provider refresh.

        DataUpdateCoordinator.async_set_updated_data resets its polling timer.
        Calling it on every minute/entity event would keep moving the remote
        refresh into the future, including the retries after a startup failure.
        """
        if not self._closing:
            self.data = self.plan
            self.async_update_listeners()

    def readiness(self, now=None):
        now = now or datetime.now(UTC)
        slot = self.plan.slots[0] if self.plan and self.plan.slots else None
        max_age = timedelta(minutes=self.settings.max_data_age_minutes)
        fresh = bool(
            slot
            and slot.start <= now < slot.end
            and timedelta(minutes=-5) <= now - self.forecast.prices_fetched_at <= max_age
            and timedelta(minutes=-5) <= now - self.forecast.weather_fetched_at <= max_age
        )
        report = control_readiness(
            self.hass,
            self.options,
            now=now,
            prices_fresh=fresh,
            settings=self.settings,
            recovery_pending=not self.controller.armed and self.controller.recovery_pending,
            allow_stale_indoor=self._temperature_fallback(now),
        )
        if self.controller.testing or self._test_task and not self._test_task.done():
            report["ready"] = False
            report["issues"].append(
                {
                    "code": "testing",
                    "entity_id": None,
                    "message": "Heating test is running; wait for its results and restoration before enabling control.",
                }
            )
        return report

    def _temperature_fallback(self, now):
        inside, updated = self.indoor()
        return bool(
            self.controller
            and self.controller.armed
            and self.options.get("temperature_timeout_action") == "keep_cheapest"
            and self._last_cheapest in self.mapped_entities
            and inside is not None
            and updated is not None
            and (now - updated).total_seconds() < -5
        )

    async def _control(self, now):
        inside, updated = self.indoor()
        timed_out = inside is None or updated is None or (now - updated).total_seconds() < -5
        fallback = self._temperature_fallback(now)
        if timed_out and not fallback:
            await self.controller.async_stop_sources(
                self.mapped_entities, "temperature_timeout_off", now=now
            )
            return
        ready = self.readiness(now)
        if not ready["ready"]:
            if timed_out:
                await self.controller.async_stop_sources(
                    self.mapped_entities, "temperature_fallback_blocked", now=now
                )
            else:
                await self.controller.async_disarm(ready["issues"][0]["code"], now=now)
            return
        slot = self.plan.slots[0] if self.plan and self.plan.slots else None
        selected = []
        if slot:
            for kind, source in (
                ("hp", self.settings.heat_pump),
                ("gas", self.settings.boiler),
            ):
                if source and source.climate_entity_id and slot.strategy in (kind, "hybrid"):
                    selected.append(source.climate_entity_id)
        if fallback:
            selected = [self._last_cheapest]
        elif slot:
            candidates = [
                (slot.hp_heat_price, self.settings.heat_pump),
                (slot.gas_heat_price, self.settings.boiler),
            ]
            candidates = [
                (cost, source)
                for cost, source in candidates
                if cost is not None and source and source.climate_entity_id
            ]
            if candidates:
                self._last_cheapest = min(
                    candidates, key=lambda pair: (pair[0], pair[1].kind != "gas")
                )[1].climate_entity_id
        pellet_entity = self.settings.boiler.climate_entity_id if self.settings.boiler else None
        pellet_status_entity = self.options.get("pellet_status_entity_id")
        if not fallback:
            selected = self._apply_switch_guards(slot, selected, pellet_entity, now)
        # A configured pellet status sensor is authoritative for the pellet source.
        # Never start an alternate source until the sensor explicitly reports OFF.
        self.interlock_reason = None
        if pellet_entity and pellet_status_entity:
            status_state = self.hass.states.get(pellet_status_entity)
            pellet_status = status_state.state if status_state else None
            pellet_climate = await self.adapter.read(pellet_entity)
            pellet_is_heating = bool(pellet_climate and pellet_climate.hvac_mode == "heat")
            decision = evaluate_pellet_interlock(
                pellet_status=pellet_status,
                pellet_selected=pellet_entity in selected,
                pellet_climate_is_heating=pellet_is_heating,
            )
            self.interlock_reason = decision.reason
            self._track_pellet_wait(decision, now)
            if decision.action is InterlockAction.STOP_PELLET_AND_WAIT:
                await self.controller.async_stop_sources([pellet_entity], decision.reason, now=now)
                return
            if decision.action is InterlockAction.WAIT_FOR_PELLET_OFF:
                return
            # Stopping a source intentionally disarms the SafeController. Once
            # the stove sensor confirms OFF, resume only this interlock pause;
            # readiness was checked above and any pending recovery still blocks.
            if (
                decision.allow_alternate_start
                and not self.controller.armed
                and self.controller.reason == "pellet_shutdown_requested_wait_for_sensor_off"
                and not self.controller.recovery_pending
            ):
                if not await self.controller.async_arm():
                    return
            if decision.action is InterlockAction.BLOCK_PELLET_START or (
                pellet_entity in selected
                and not decision.allow_pellet_start
                and not pellet_is_heating
            ):
                # Preserve an already-heating stove, but never issue a fresh start
                # while the status sensor reports STARTING, STANDBY or UNKNOWN.
                selected = [entity_id for entity_id in selected if entity_id != pellet_entity]

        complete_mapping = all(
            s.climate_entity_id for s in (self.settings.heat_pump, self.settings.boiler) if s
        )
        inside, updated = self.indoor()
        await self.controller.async_cycle(
            now=now,
            mapped_entities=self.mapped_entities if complete_mapping else [],
            selected_entities=selected,
            target_temperature=slot.target_temperature
            if slot
            else self.settings.target_temperature,
            setback_temperature=self.settings.setback_temperature,
            min_temperature=self.settings.min_temperature,
            max_temperature=self.settings.max_temperature,
            prices_fresh=bool(slot and slot.start <= now < slot.end),
            indoor_temperature=inside,
            indoor_updated_at=updated,
            max_indoor_age_seconds=self.options["indoor_max_age_seconds"],
            allow_stale_indoor=fallback,
            ignore_dwell=fallback,
        )
        if fallback and self.controller.armed:
            self.controller.reason = "temperature_fallback"

    def _apply_switch_guards(self, slot, selected, pellet_entity, now):
        """Avoid needless source changes, above all for the pellet stove.

        A change is held when the newly preferred source is less than
        ``switch_margin_percent`` cheaper than the current selection, and a
        pellet stove keeps its on/off state for ``pellet_min_cycle_seconds``
        after this integration last changed it. Holds only keep an earlier,
        non-empty selection of mapped sources; safety stops are unaffected.
        """
        self.switch_guard = None
        previous = self._guard_selection
        if previous is not None and (not previous or set(previous) - set(self.mapped_entities)):
            previous = None
        changing = bool(slot and selected and previous and set(selected) != set(previous))
        if changing:
            hp_cost, gas_cost = slot.hp_hourly_cost, slot.gas_hourly_cost
            margin = float(self.options.get("switch_margin_percent", 0)) / 100
            if margin > 0 and hp_cost is not None and gas_cost is not None:
                cheaper, dearer = sorted((float(hp_cost), float(gas_cost)))
                if dearer > 0 and (dearer - cheaper) / dearer < margin:
                    selected, self.switch_guard = list(previous), "switch_margin"
        pellet_guarded = bool(pellet_entity and self.options.get("pellet_status_entity_id"))
        cycle = float(self.options.get("pellet_min_cycle_seconds", 0))
        if (
            changing
            and pellet_guarded
            and (pellet_entity in selected) != (pellet_entity in previous)
            and self._pellet_changed_at is not None
            and (now - self._pellet_changed_at).total_seconds() < cycle
        ):
            selected, self.switch_guard = list(previous), "pellet_min_cycle"
        if previous is None:
            # The stove's earlier run time is unknown; do not hold on a guess.
            self._pellet_changed_at = None
        elif pellet_guarded and (pellet_entity in selected) != (pellet_entity in previous):
            self._pellet_changed_at = now
        self._guard_selection = list(selected)
        return selected

    def _track_pellet_wait(self, decision, now):
        """Notify once when the stove stays out of OFF long after a stop."""
        waiting = decision.action in (
            InterlockAction.STOP_PELLET_AND_WAIT,
            InterlockAction.WAIT_FOR_PELLET_OFF,
        )
        if not waiting:
            self._pellet_wait_since = None
            if self._pellet_wait_notified:
                persistent_notification.async_dismiss(
                    self.hass, f"{DOMAIN}_{self.entry.entry_id}_pellet_wait"
                )
            self._pellet_wait_notified = False
            return
        if self._pellet_wait_since is None:
            self._pellet_wait_since = now
        limit = timedelta(minutes=float(self.options.get("pellet_off_wait_alert_minutes", 45)))
        if not self._pellet_wait_notified and now - self._pellet_wait_since >= limit:
            self._pellet_wait_notified = True
            minutes = int((now - self._pellet_wait_since).total_seconds() // 60)
            persistent_notification.async_create(
                self.hass,
                f"The pellet stove of {self.options['name']} has not reported OFF for "
                f"{minutes} minutes after a stop request ({decision.reason}). The other "
                "heat source stays blocked until the status sensor reports OFF. Check the stove.",
                title="Smart House Heating – Nordic Fire — pellet stove not off",
                notification_id=f"{DOMAIN}_{self.entry.entry_id}_pellet_wait",
            )

    async def async_arm(self, context=None):
        if self._closing:
            return
        if self.controller.testing or self._test_task and not self._test_task.done():
            raise HomeAssistantError("Wait for the heating test and restoration to finish.")
        if (
            self.options.get("control_mode") != "autonomous"
            or self.options.get("autonomous_confirmed") is not True
        ):
            raise HomeAssistantError(
                "Choose Autonomous heating under Configure → Heating mode and acknowledge what it can change before enabling it."
            )
        # Rebuild from current states, then inspect every target without actions.
        async with self._tick_lock:
            await self._rebuild(datetime.now(UTC))
            ready = self.readiness()
            if not ready["ready"]:
                if self.controller.armed:
                    await self.controller.async_disarm(ready["issues"][0]["code"])
                else:
                    self.controller.reason = ready["issues"][0]["code"]
                self._publish_plan()
                return
        self.adapter.context = context
        was_armed = self.controller.armed
        if not was_armed:
            # Start the switch guards from the live state, not an old choice.
            self._guard_selection = None
        await self.controller.async_arm()
        if self._closing:
            await self.controller.async_disarm("unloaded")
            return
        await self.async_tick()
        if self.controller.armed and not was_armed:
            persistent_notification.async_create(
                self.hass,
                f"Autonomous heating is enabled for {self.options['name']}. Smart House Heating – Nordic Fire may start/stop mapped sources and change their targets to follow the plan. Manual changes pause control. The pellet stove is only started or released after its status sensor allows it.",
                title="Smart House Heating – Nordic Fire — autonomous control",
                notification_id=f"{DOMAIN}_{self.entry.entry_id}_autonomous",
            )

    async def async_test_controls(self, data, context=None):
        """Use submitted mappings, explicitly, while normal control stays paused."""
        from .config_flow import validate_config
        from .input_validation import mapping_report

        data = validate_config(data)
        settings = Settings.from_mapping(data)
        sources = settings.sources
        entities = [source.climate_entity_id for source in sources]
        report = mapping_report(self.hass, data, datetime.now(UTC))
        results = ["Input check: " + message for message in report["issues"]]
        inside, updated = indoor_reading(self.hass, data)
        results.append(
            "Room temperature: "
            + (
                f"{inside:g} °C read successfully."
                if inside is not None
                else "unavailable. Select a readable Celsius sensor or measured climate temperature."
            )
        )
        from .checks import input_issues

        room_issues = input_issues(
            now=datetime.now(UTC),
            prices_fresh=True,
            indoor_temperature=inside,
            indoor_updated_at=updated,
            min_temperature=settings.min_temperature,
            max_temperature=settings.max_temperature,
            max_indoor_age_seconds=data["indoor_max_age_seconds"],
        )
        if room_issues:
            return (
                results
                + [problem["message"] for problem in room_issues]
                + ["No heating commands sent. Fix the room measurement or limits and test again."]
            )
        if not entities or any(not eid for eid in entities):
            return results + [
                "Map a climate entity for every enabled source before testing heating commands. No commands sent."
            ]
        for entry in (
            self.hass.config_entries.async_entries(DOMAIN) if self.hass.config_entries else []
        ):
            if entry.entry_id != self.entry.entry_id:
                other = {**entry.data, **entry.options}
                if set(entities) & {
                    other.get("heat_pump_entity_id"),
                    other.get("boiler_entity_id"),
                }:
                    return results + [
                        "A test entity belongs to another Smart House Heating – Nordic Fire zone. Use distinct mappings; no commands sent."
                    ]
        self._test_task = asyncio.current_task()
        self._test_entities = set(entities)
        previous_context = self.adapter.context
        self.adapter.context = context
        self._publish_plan()
        extra = self._test_entities - set(self.mapped_entities)
        unsub = (
            async_track_state_change_event(self.hass, list(extra), self.async_state_changed)
            if extra
            else lambda: None
        )
        try:
            async with self._tick_lock:
                if self._closing:
                    return ["Integration is unloading. No commands sent."]
                results += await self.controller.async_test_sources(
                    entities,
                    settings.target_temperature,
                    settings.min_temperature,
                    settings.max_temperature,
                )
        finally:
            unsub()
            self._test_entities.clear()
            self._test_task = None
            self.adapter.context = previous_context
            self._publish_plan()
        return results + [
            "State acknowledgements confirm HA control, not physical heat output. Check the actual devices if results disagree."
        ]

    async def async_pause(self):
        await self.controller.async_disarm()
        if not self._closing:
            self._publish_plan()

    async def async_close(self):
        self._closing = True
        if self._test_task and not self._test_task.done():
            self._test_task.cancel()
        for unsubscribe in self._unsubscribers:
            unsubscribe()
        self._unsubscribers.clear()
        async with self._tick_lock:
            if self.controller is not None:
                await self.controller.async_disarm("unloaded")
