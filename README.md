# Smart House Heating – Nordic Fire

This repository is the development home for a Nordic Fire-aware adaptation of Smart House Heating.

## Device context

- Pellet climate entity: `climate.pelletkachel`
- Pellet status entity: `sensor.pelletkachel_status`
- Known states: `CHECK UP`, `LOAD PELLET`, `FLAME LIGHT`, `WORK`, `STAND-BY`, `FINAL CLEANING`, `OFF`
- The LG air conditioner must retain its existing fast switching behavior.

## Safety rule implemented first

The pellet status sensor is authoritative for pellet-stove readiness. Only an explicit `OFF` state is considered safe to start. `FINAL CLEANING` is a shutdown phase and must block a restart until the sensor actually reports `OFF`; an elapsed 20-minute timer is never sufficient. Startup states must not trigger duplicate commands. `STAND-BY` is deliberately treated as ambiguous and is not equivalent to `OFF`.

The pure state classifier and its unit tests are in `custom_components/smart_house_heating_nordic_fire/pellet_stove.py` and `tests/test_pellet_stove.py`.

## Important status

This first commit is a safety foundation, not yet a complete HACS integration and not yet wired into the upstream Smart House Heating controller. No Home Assistant installation is changed, and this code does not send commands to the stove. The next development step is to integrate the status gate into the source-switching controller and add non-actuating tests.

## Known fuel data

Pellets: €6.50 per 15 kg, 4.8 kWh/kg, stated stove efficiency 90%. This gives approximately €0.1003 per kWh of useful heat. Compare with gas on the same useful-heat basis, including boiler efficiency.
