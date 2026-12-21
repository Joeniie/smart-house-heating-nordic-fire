"""Integration constants."""

DOMAIN = "smart_house_heating_nordic_fire"
VERSION = "0.5.0-beta.5"
PLATFORMS = ["sensor", "switch", "number"]
DEFAULTS = {
    "price_format": "custom",  # Preserve existing explicit mappings until users opt into detection.
    "control_mode": "advice",
    "autonomous_confirmed": False,
    "name": "Smart House Heating – Nordic Fire",
    "price_source": "home_assistant",
    "electricity_price_attributes": "prices",
    "electricity_fetched_at_attribute": "fetched_at",
    "gas_fetched_at_attribute": "fetched_at",
    "electricity_start_key": "start",
    "electricity_end_key": "end",
    "electricity_value_key": "price",
    "electricity_interval_minutes": 60,
    "electricity_price_factor": 1.0,
    "gas_price_factor": 1.0,
    "prices_all_in_confirmed": False,
    "indoor_max_age_seconds": 1800,
    "temperature_timeout_action": "turn_off",
    "min_dwell_seconds": 900,
    "inside_temperature": 19.5,
    "pellet_bag_price_eur": 6.50,
    "pellet_bag_weight_kg": 15.0,
    "pellet_energy_kwh_per_kg": 4.8,
    # Manual comfort target helper; an empty string disables it.
    "desired_temperature_entity_id": "input_number.gewenste_kamertemperatuur",
    # Keep the current source unless the other is at least this much cheaper.
    "switch_margin_percent": 10.0,
    # Minimum pellet-stove run time and off time before it may change again.
    "pellet_min_cycle_seconds": 3600,
    # Notify when the stove has not reported OFF this long after a stop request.
    "pellet_off_wait_alert_minutes": 45,
    # Notify when the estimated pellet stock drops to this many bags.
    "pellet_bags_low_threshold": 3,
    # Optional kWh meter of the air conditioner; an empty string disables it.
    "hp_energy_entity_id": "sensor.huiskamer_air_conditioning_energy_today",
    # Learn the airco's real electricity use from that meter.
    "hp_learning_enabled": True,
}
