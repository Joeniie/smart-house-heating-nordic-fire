# Changelog

## 0.5.0-beta.5

### Fixed
- Learning only uses hours in which the air conditioner really ran (more than 0.15 kW on average). Before, hours in which it stood still in heat mode, for example after the pellet stove had warmed the room, made it look far more efficient than it is. Learning from beta.4 is discarded once and starts again at 100 %.
- "Pellet bags · 30 days" also counts days from before bag tracking, using pellet cost divided by the bag price.

### Changed
- The "airco use vs expectation" tile explains the factor in plain words: more or less electricity than expected and what the planner does with it. It shows "still learning (x of 24 hours)" until it is reliable.

## 0.5.0-beta.4

### Added
- **Measured air-conditioning costs.** Optional energy sensor for the air conditioner, by default `sensor.huiskamer_air_conditioning_energy_today`. Its costs become the measured kWh times the hourly electricity price. Daily meter resets, Wh units, outages and implausible jumps are handled; without a usable reading the estimate is used.
- **Learning the air conditioner's real use.** In hours when only the air conditioner heats, the measured use is compared with the model. A correction factor (50–200 %) is adjusted slowly and the planner uses it as a lower or higher COP. The new entity *Air conditioning usage correction* shows the factor; set it to 100 % to start over. It can be switched off under *Heating sources*.
- The cost overview shows the metered kWh per day and an "airco use vs model" tile.

## 0.5.0-beta.3

### Fixed
- Air conditioning costs were missing while the pellet stove was running when the air conditioner does not report `hvac_action`, as many do. A source without `hvac_action` in a heating mode (heat, heat_cool or auto) now counts as heating. A source that reports `idle` still does not count.
- The pellet bags tile shows two decimals below 10 bags, so small amounts no longer show as 0.

### Added
- The *Control status* sensor has a `cost_activity` attribute that shows, per source, why it is or is not counted in the cost overview.

## 0.5.0-beta.2

### Added
- **Pellet stock with low-stock alert.** New entity *Pellet bags in stock*: enter the number of bags after buying or counting. The integration subtracts the estimated bags burned and shows a notification (in Dutch when Home Assistant is set to Dutch) when the stock drops to the threshold (default 3 bags, set under *Heating sources*; 0 disables it). Setting a new stock dismisses the notification. The entity also estimates the days left from the last 7 days of use.
- The dashboard cost overview shows the current stock and days left, highlighted when low.

### Fixed
- The daily cost bars and the 30-day chart are now stacked per source: air conditioning in blue, pellet stove in orange. Before, the whole bar was blue. Days without costs no longer show a small blue dot.

## 0.5.0-beta.1

### Fixed
- CI: the Tests workflow ran `tests/frontend/*.test.mjs`, which did not exist, so the job failed before `pytest` ran. Frontend tests for the dashboard card are now included.
- Cost accounting did not count the pellet stove as active when its status sensor reported `WORK`; it only looked for `RUNNING`/`HEATING`, which Nordic Fire does not report.
- The forward plan added warm-up demand for a cold room to every one of the 24 hours. It now applies only to the current hour, so later hourly cost estimates are no longer too high.
- The options screen *Heating sources* had no labels for the pellet status sensor and the bag price.
- Version numbers are consistent again (manifest, `const.py`, `pyproject.toml`).

### Changed
- The integration is called **Smart House Heating – Nordic Fire** in HACS and Home Assistant, so it can be told apart from upstream.
- Default source names are *Airco* and *Pelletkachel*, without example models. Existing installations keep their stored names.
- Gas-only settings (gas price, energy content, surcharge, carry-over) are hidden while a pellet status sensor is configured. Texts on the dashboard and in the configuration refer to the pellet stove instead of gas/CV heating.
- The manual comfort-target helper is now a setting (*Room temperature*). It defaults to `input_number.gewenste_kamertemperatuur` and can be left empty.
- Bag weight, pellet energy content and stove efficiency can be configured under *Advanced → Device profile*. The stove efficiency reuses the existing efficiency setting.
- A `fuel_price_eur` attribute on the status sensor is documented as a live price per bag and is only used within €1–€100.

### Added
- **Switch margin** (default 10%): autonomous control keeps the current source unless the other is clearly cheaper.
- **Pellet stove minimum cycle time** (default 1 hour) after the integration starts or stops the stove.
- Notification when the pellet stove has not reported `OFF` within a set time (default 45 minutes) after a stop request.
- Sensor *Estimated pellet bags today* and a 30-day bag estimate in the dashboard cost overview.
- The dashboard and the *Control status* sensor show why control is holding or waiting (switch margin, minimum cycle, pellet interlock).
- `.gitignore`, a ruff pre-commit configuration and this changelog.

### Removed
- `pellet_planner.py` and `compare_heat_costs()`: they were only used by tests; the planner already compares pellet and heat-pump costs.
