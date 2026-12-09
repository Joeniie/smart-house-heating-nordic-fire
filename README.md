# Slimme verwarming – Nordic Fire

Een persoonlijke Home Assistant-aanpassing van [Smart house heating](https://github.com/roelsroels/smart-house-heating), met aanvullende veiligheidsbewaking voor een Nordic Fire-pelletkachel en een berekening van pelletkosten.

> **Oorspronkelijk project:** Smart House Heating is gemaakt door [roelsroels](https://github.com/roelsroels). Deze repository bouwt daarop voort en behoudt de oorspronkelijke MIT-licentie en auteursrechtvermelding. De Nordic Fire-aanpassingen worden door Joeniie onderhouden. Dit is een zelfstandige aanpassing en geen officiële uitgave of goedkeuring van de oorspronkelijke beheerder of Nordic Fire.

## Bèta

Huidige bèta: **0.3.4-beta.1**. Deze versie voegt een instellingenpagina aan de dashboardkaart toe. Instellingen worden door de integratie gevalideerd en daarna opgeslagen. Na opslaan wordt de zone opnieuw geladen; autonome regeling blijft uitgeschakeld totdat je die zelf weer inschakelt.

De geautomatiseerde tests controleren de code, HACS en hassfest. De bèta is nog niet in een echte installatie met een live Nordic Fire-kachel in bedrijf getest. Begin daarom altijd in de adviesmodus.

## Installatie via HACS

1. Open in Home Assistant **HACS → Integraties**.
2. Open het menu en kies **Aangepaste repositories**.
3. Voeg `https://github.com/Joeniie/smart-house-heating-nordic-fire` toe als type **Integratie**.
4. Open de repository in HACS en kies de bèta/pre-release als jouw HACS-versie die optie aanbiedt.
5. Herstart Home Assistant en voeg **Slimme verwarming – Nordic Fire** toe via **Instellingen → Apparaten & diensten**.

## Apparatuur en entiteiten

De huidige configuratie is bedoeld voor een Home Assistant-installatie met onder meer:

- Een LG-airco als warmtepompbron.
- Een Nordic Fire Tjallmo-pelletkachel als afzonderlijke verwarmingsbron, bijvoorbeeld `climate.pelletkachel`.
- De statusentiteit van de pelletkachel, bijvoorbeeld `sensor.pelletkachel_status`.

Entiteit-ID's verschillen per installatie. Kies tijdens de configuratie de juiste entiteiten uit jouw eigen Home Assistant.

## Instellingen via de dashboardkaart

Het tabblad **Instellingen** groepeert de belangrijkste configuratie:

- Algemeen en regeling: adviesmodus/autonoom en gedrag bij ontbrekende kamertemperatuur.
- Verwarmingsbronnen: airco, cv/pelletkachel, entiteiten, vermogens en temperatuurcorrecties.
- Energieprijzen: prijsbron, sensoren, toeslagen en prijsgegevens.
- Kamer en planning: temperatuurdoelen, kamermeting, weersbron en weekplanning.
- Veiligheid en schakelen: temperatuurgrenzen, maximale ouderdom van metingen en minimale schakeltijd.
- Geavanceerde aannames: velden voor prijsgegevens.

De integratie valideert wijzigingen voordat ze worden opgeslagen. Na opslaan wordt de zone opnieuw geladen. De autonome regeling wordt daarbij niet automatisch ingeschakeld.

## Veiligheid pelletkachel

De statussensor van de pelletkachel is leidend voor de vrijgave van een alternatieve warmtebron. Alleen een expliciete status `OFF` geeft toestemming om de alternatieve bron te starten. `FINAL CLEANING` blijft een uitschakelfase en blokkeert de alternatieve bron totdat de sensor daadwerkelijk `OFF` meldt. `STAND-BY`, onbekende en niet-beschikbare statussen worden niet als veilig beschouwd.

Een verstreken wachttijd is nooit voldoende bewijs dat de kachel uit is. Onbekende of niet-beschikbare statuswaarden mogen de veiligheidsblokkering niet opheffen.

## Adviesweergave en kostenregistratie

De hoofdweergave is adviesgericht; de autonome status en gereedheidscontrole nemen niet langer het bovenste deel van de kaart in. Kostenregistratie staat los van autonome regeling en telt alleen korte intervallen mee waarin een gekoppeld toestel aantoonbaar warmte produceert. Bij de pelletkachel is daarvoor de expliciete Nordic Fire-status `WORK` vereist; `STAND BY`, `FINAL CLEANING`, `OFF` en onbekende statussen worden niet geteld. De registratie blijft een modelraming op basis van de planning, geen meterstand.

## Pelletkosten

De standaardberekening gebruikt een instelbare zakprijs. De huidige vaste aannames zijn 15 kg per zak, 4,8 kWh energie per kilogram en 90% rendement. Bij een zakprijs van € 6,50 komt dit neer op ongeveer € 0,1003 per kWh bruikbare warmte. De vaste aannames zijn geen universele productspecificaties.

## Ingebruikname

1. Controleer alle gekoppelde entiteiten en prijsgegevens.
2. Gebruik eerst de adviesmodus en vergelijk de aanbevelingen met de werkelijke situatie.
3. Controleer de statussen van de pelletkachel, in het bijzonder `FINAL CLEANING` en `OFF`.
4. Schakel autonome regeling alleen in nadat de configuratie en de veiligheidsstatussen aantoonbaar kloppen.

Automatische tests en codecontroles vervangen geen praktijktest met de daadwerkelijke verwarmingsapparatuur.

## Licentie

MIT-licentie. Zie [LICENSE](LICENSE) voor de oorspronkelijke auteursrechtvermelding en licentievoorwaarden.
