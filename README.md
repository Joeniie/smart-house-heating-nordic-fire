# Smart House Heating – Nordic Fire

> **Original project and credit:** This personal adaptation is based on [Smart house heating for Home Assistant](https://github.com/roelsroels/smart-house-heating), originally created and maintained by [roelsroels](https://github.com/roelsroels). The original project, its design and upstream work remain credited to the original author. This repository contains personal modifications for one Home Assistant installation, including Nordic Fire pellet-stove safety handling and pellet-fuel cost calculations. It is not an official release of, or endorsed by, the original project maintainer.

## Upstream attribution and license

The upstream project is available at https://github.com/roelsroels/smart-house-heating and is licensed under the MIT License. The upstream copyright and license notice are retained in this derivative repository. Please preserve this attribution when copying or redistributing substantial portions of the original work.

## Personal device context

- Pellet climate entity: `climate.pelletkachel`
- Pellet status entity: `sensor.pelletkachel_status`
- Stove: Nordic Fire Tjallmo
- Alternate heat source: the existing LG air conditioner in this Home Assistant installation

## Safety rule

The pellet status sensor is authoritative for pellet-stove readiness. Only an explicit `OFF` state is considered safe to start the alternate source. `FINAL CLEANING` is a shutdown phase and must block an alternate start until the sensor actually reports `OFF`; an elapsed timer is never sufficient. Startup states must not trigger duplicate commands. `STAND-BY` is deliberately treated as ambiguous and is not equivalent to `OFF`.

## Personal fuel assumptions

Pellets: €6.50 per 15 kg, 4.8 kWh/kg, stated stove efficiency 90%. This gives approximately €0.1003 per kWh of useful heat. These values are personal installation assumptions, not upstream project defaults.

## Scope

This repository is maintained for the owner's own Home Assistant installation and equipment. It is a personal derivative of the upstream project, not a general-purpose Nordic Fire integration.
