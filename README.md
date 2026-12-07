# Smart House Heating – Nordic Fire

A personal Home Assistant adaptation of [Smart house heating](https://github.com/roelsroels/smart-house-heating), with additional Nordic Fire pellet-stove safety handling and pellet-fuel cost planning.

> **Upstream credit:** The original Smart House Heating project was created by [roelsroels](https://github.com/roelsroels). This repository builds on that project and retains its MIT license and copyright notice. The Nordic Fire-specific changes are maintained by Joeniie. This is an independent adaptation and is not an official release of, or endorsed by, the upstream maintainer.

## Beta release

Current beta: **0.3.3-beta.1**. This release is based on the feature branch that passed the repository's Tests, HACS/hassfest and Security GitHub Actions checks. The automated tests use Home Assistant 2026.11.3 and Python 3.14. The release has not been commissioned against a live Nordic Fire stove or a live Home Assistant installation; validate it in advice mode first.

## Installation with HACS

This repository uses its own Home Assistant integration domain: `smart_house_heating_nordic_fire`. It can therefore be installed alongside the upstream project without sharing the upstream integration's domain.

1. In Home Assistant, open **HACS → Integrations**.
2. Open the menu and choose **Custom repositories**.
3. Add `https://github.com/Joeniie/smart-house-heating-nordic-fire` with category **Integration**.
4. Open the repository entry in HACS and select the beta release if your HACS version offers pre-releases. Otherwise, install the available release/tag from the repository.
5. Restart Home Assistant, then add the integration under **Settings → Devices & services**.

## Intended installation and equipment

This adaptation is maintained around one Home Assistant installation and its heating equipment. The current intended setup includes:

- LG air conditioner as the heat-pump source
- Nordic Fire Tjallmo pellet stove as a separate pellet source, exposed as `climate.pelletkachel`
- Pellet status sensor: `sensor.pelletkachel_status`

Entity IDs are installation-specific; select the matching entities from your own Home Assistant instance during configuration. This repository is not presented as a manufacturer-supported or universally validated Nordic Fire integration.

## Room-temperature handling

A stable room-temperature reading is valid even when its numeric value does not change for an extended period. An old Home Assistant `last_reported` timestamp is shown as a warning, not treated as proof that the temperature sensor is faulty. Unavailable, unknown, non-numeric or future-dated readings still block autonomous control.

## Pellet-stove safety interlock

The pellet status sensor is authoritative for pellet-stove readiness. Only an explicit `OFF` state permits the alternative heat source to start after the pellet stove has been stopped. `FINAL CLEANING` remains a shutdown phase and blocks the alternative source until the sensor actually reports `OFF`; elapsed time alone is never sufficient. Startup states must not trigger duplicate commands. `STAND-BY` is treated as ambiguous and is not equivalent to `OFF`. Unknown or unavailable status must not be interpreted as safe.

## Pellet-fuel cost calculation

**Only the price per bag is configurable in Home Assistant.** The default is €6.50 per bag; change this amount in the integration settings to match what you pay.

The calculation uses fixed assumptions of 15 kg per bag, 4.8 kWh of energy per kg and 90% stove efficiency. These values are not separate Home Assistant settings. With the default bag price of €6.50, the calculated cost is approximately €0.1003 per kWh of useful heat. The fixed values are assumptions for this installation, not universal product specifications.

## Operating guidance

Start by checking the integration in advice mode. Verify entity selection, price data and recommendations before considering any autonomous source switching. The code and CI tests do not replace commissioning and cautious validation on the actual heating equipment.

## License

MIT License. See [LICENSE](LICENSE) for the retained upstream copyright notice and the adaptation attribution.
