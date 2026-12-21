# Smart House Heating – Nordic Fire

A personal Home Assistant adaptation of [Smart house heating](https://github.com/roelsroels/smart-house-heating), with additional Nordic Fire pellet-stove safety handling and pellet-fuel cost planning.

> **Upstream credit:** The original Smart House Heating project was created by [roelsroels](https://github.com/roelsroels). This repository builds on that project and retains its MIT license and copyright notice. The Nordic Fire-specific changes are maintained by Joeniie. This is an independent adaptation and is not an official release of, or endorsed by, the upstream maintainer.

## Installation with HACS

This repository uses its own Home Assistant integration domain: `smart_house_heating_nordic_fire`. It can therefore be installed alongside the upstream project without sharing the upstream integration's domain.

1. In Home Assistant, open **HACS → Integrations**.
2. Open the menu and choose **Custom repositories**.
3. Add `https://github.com/Joeniie/smart-house-heating-nordic-fire` with category **Integration**.
4. Find **Smart House Heating – Nordic Fire** in HACS and install it.
5. Restart Home Assistant, then add the integration under **Settings → Devices & services**.

The integration manifest version matches the published GitHub tag. Beta releases (for example `v0.5.0-beta.1`) are published as GitHub pre-releases: in HACS, open the integration, choose **Redownload** and enable **Show beta versions** to select one.

## Intended installation and equipment

This adaptation is maintained around one Home Assistant installation and its heating equipment. The current intended setup includes:

- LG air conditioner as the heat-pump source (select the actual climate entity during setup)
- Nordic Fire Tjallmo pellet stove as a separate pellet source, exposed as `climate.pelletkachel`
- Pellet status sensor: `sensor.pelletkachel_status`
- Optional manual comfort-target helper, by default `input_number.gewenste_kamertemperatuur`

Entity IDs are installation-specific; select the matching entities from your own Home Assistant instance during configuration. This repository is not presented as a manufacturer-supported or universally validated Nordic Fire integration.

## Room-temperature handling

A stable room-temperature reading is valid even when its numeric value does not change for an extended period. An old Home Assistant `last_reported` timestamp is shown as a warning, not treated as proof that the temperature sensor is faulty. Unavailable, unknown, non-numeric or future-dated readings still block autonomous control.

## Pellet-stove safety interlock

The pellet status sensor is authoritative for pellet-stove readiness. Only an explicit `OFF` state permits the alternative heat source to start after the pellet stove has been stopped. `FINAL CLEANING` remains a shutdown phase and blocks the alternative source until the sensor actually reports `OFF`; elapsed time alone is never sufficient. Startup states must not trigger duplicate commands. `STAND-BY` is treated as ambiguous and is not equivalent to `OFF`. Unknown or unavailable status must not be interpreted as safe.

If the stove does not report `OFF` within a configurable time after a stop request (default 45 minutes), a Home Assistant notification is shown. The other heat source stays blocked until the sensor reports `OFF`.

## Pellet-fuel cost calculation

The price per bag is set under **Configure → Heating sources** (default €6.50). Bag weight (default 15 kg), energy content (default 4.8 kWh/kg) and stove efficiency (default 90%) are under **Configure → Advanced → Device profile**. With the defaults, the cost is approximately €0.1003 per kWh of useful heat. The defaults are assumptions for this installation, not product specifications.

If the pellet status sensor has a `fuel_price_eur` attribute, that value is used as a live **price per bag** instead of the configured price. Values outside €1–€100 are ignored.

Estimated daily costs are recorded whenever a source is actually heating, also in advice mode. For the pellet stove, the integration also estimates the number of bags burned (sensor *Estimated pellet bags today* and the cost overview on the dashboard). These are model estimates, not meter readings.

### Pellet stock

The entity *Pellet bags in stock* holds your stock of bags. Set it after buying or counting bags; the integration subtracts the estimated bags burned. When the stock drops to the threshold under **Configure → Heating sources** (default 3 bags), a notification is shown; setting a new stock clears it. The entity's `estimated_days_left` attribute uses the last 7 days of use. Because the usage is an estimate, correct the stock now and then after counting.

## Measured air-conditioning use

Under **Heating sources** you can select an energy sensor for the air conditioner (kWh). The default is `sensor.huiskamer_air_conditioning_energy_today`, and daily meters that reset at midnight work. Leave the field empty to use estimates.

- **Costs:** the air conditioner's cost in the overview becomes the measured kWh times the electricity price of that hour, instead of an estimate. The pellet stove stays an estimate.
- **Learning:** in hours when only the air conditioner heats, the integration compares the measured electricity use with the model. It then nudges a correction factor by 10 % of the difference per hour, within 50–200 %. The planner uses that factor as a lower or higher COP. Hours in which the pellet stove burns are skipped, because the heat is then shared. Hours in which the air conditioner used less than 0.15 kW on average are skipped too: it mostly stood still because the room was already warm, which says nothing about its efficiency. The dashboard marks the factor as reliable after 24 learned hours.
- The entity **Air conditioning usage correction** shows the factor. Set it to 100 % to start over. Learning can be switched off under **Heating sources**.
- The factor corrects the whole model of the air conditioner. It does not tell apart whether the heat demand or the COP was wrong.

## Manual comfort target

Under **Configure → Room temperature** you can select a helper (`input_number`, `number` or `sensor`) with your desired room temperature. While it has a valid value (5–30 °C), it is used for every planned hour instead of the weekly schedule. Leave the field empty to use only the schedule. Existing installations keep using `input_number.gewenste_kamertemperatuur`.

## Avoiding unnecessary source changes

Autonomous control uses two extra guards, both under **Configure → Advanced → Temperature and freshness limits**:

- **Switch margin** (default 10%): the current source is kept unless the other source is at least this much cheaper per hour.
- **Pellet stove minimum cycle time** (default 1 hour): after the integration starts or stops the pellet stove, it keeps that state at least this long. Right after enabling autonomous control the stove's history is unknown, so no hold is applied.

Safety stops (temperature limits, stale data, manual changes, the pellet interlock) always apply immediately. The dashboard shows why control is holding or waiting.

## Operating guidance

Start by checking the integration in advice mode. Verify entity selection, price data and recommendations before considering any autonomous source switching. The code and CI tests do not replace commissioning and cautious validation on the actual heating equipment.

## Development

```bash
pip install 'homeassistant==2026.11.3' -r requirements-dev.txt
ruff check custom_components tests && ruff format --check custom_components tests
pytest -q
node --test tests/frontend/*.test.mjs
```

Install the pre-commit hook once with `pip install pre-commit && pre-commit install`; it runs ruff on every commit.

See [CHANGELOG.md](CHANGELOG.md) for release notes.

## License

MIT License. See [LICENSE](LICENSE) for the retained upstream copyright notice and the adaptation attribution.
