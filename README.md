# BMW Motorrad ConnectedRide for Home Assistant

Custom Home Assistant integratie voor BMW Motorrad ConnectedRide.

## Wat doet deze integratie

Deze integratie haalt motorfietsgegevens op uit de BMW Motorrad cloud en maakt daarvan Home Assistant-entiteiten aan, zoals:

- brandstofniveau
- resterende actieradius
- kilometerstand
- trip 1
- bandenspanning voor en achter
- volgende service datum
- afstand tot service
- laatste bekende locatie
- laatste verbindings- en activatiemoment

De integratie is read-only. Er worden geen opdrachten naar BMW of de motor gestuurd.

## Hoe werkt de authenticatie

De integratie gebruikt de BMW CarData device-code flow:

1. je vult in Home Assistant je BMW CarData client-ID in
2. Home Assistant vraagt een device code op bij BMW
3. je opent de BMW verificatielink
4. je keurt het apparaat goed met de getoonde code
5. Home Assistant wisselt daarna de device code om voor een token
6. met dat token worden de Motorrad-gegevens opgehaald

## Vereisten

- Home Assistant
- HACS of handmatige installatie
- een BMW CarData client-ID uit het BMW CarData portaal
> Zie hier https://www.bmw-motorrad.nl/nl/my-bmw-motorrad-vm4/my-garage.html#/my-bike/ 
- een BMW Motorrad account met ConnectedRide / clouddata

## Installatie via HACS

1. voeg deze repository toe als custom repository in HACS
2. kies type: Integration
3. installeer de integratie
4. herstart Home Assistant

## Handmatige installatie

Kopieer deze map naar:

/config/custom_components/bmw_motorrad_connectedride

Herstart daarna Home Assistant.

## Configuratie

Voeg de integratie toe via:

Instellingen → Apparaten en diensten → Integratie toevoegen

Vul daarna in:

- **Client ID**: je BMW CarData client-ID
- **Landcode**: bijvoorbeeld `nl-NL`
- **Motorrad API-host**: standaard `https://cpp.bmw-motorrad.com`
- **BMW CarData auth-host**: standaard `https://customer.bmwgroup.com`
- **Poll-interval**: bijvoorbeeld `300`
- **SSL verifiëren**: aan laten staan

## Wat er technisch gebeurt

De integratie vraagt data op uit de BMW Motorrad API en zet deze om naar Home Assistant entities. Sommige waarden uit BMW worden omgerekend naar bruikbare eenheden, bijvoorbeeld:

- afstanden naar km
- kilometerstanden naar km
- bandenspanning naar bar
- timestamps naar datum/tijd

## Bekende punten

- de integratie is afhankelijk van BMW cloudservices
- als BMW endpoints of authenticatie wijzigt, kan de integratie tijdelijk stoppen met werken
- de integratie is op dit moment alleen read-only
- sommige BMW velden kunnen per model of regio verschillen

## Problemen oplossen

### Geen data / onbekende waarden
- controleer of de integratie correct is geautoriseerd
- controleer of de motor in de BMW app zichtbaar is
- herlaad of herstart Home Assistant

### Token- of autorisatiefout
- gebruik de herauthenticatiemelding in Instellingen → Apparaten & diensten
- doorloop de device-code flow met hetzelfde BMW-account
- bestaande entiteiten en instellingen blijven behouden

### Logs bekijken
Ga naar:

Instellingen → Systeem → Logboeken

Zoek op:

`bmw_motorrad_connectedride`

## Entiteiten opnieuw opbouwen

Als je oude of fout benoemde entiteiten wilt opruimen:

1. verwijder de integratie
2. herstart Home Assistant
3. voeg de integratie opnieuw toe

Dat is de schoonste manier om entitynamen en devices opnieuw op te bouwen.

## Disclaimer

Dit project is niet officieel gelieerd aan BMW of BMW Motorrad.
Gebruik op eigen risico.

## 0.1.5 – authenticatie, privacy en weergave

- Vernieuwde toegangstokens én refresh-tokens worden direct in de bestaande config entry opgeslagen, ook als de daaropvolgende motoruitlezing mislukt. Daarmee blijft tokenrotatie behouden na herstart.
- Device-code en token-refresh gebruiken de gedocumenteerde CarData-formulierparameters; alleen API-leesrechten worden aangevraagd (geen streaming voor Motorrad).
- Home Assistant herauthenticatie ondersteunt behoud van de entry en bestaande entity-ID's. HTTP 401 krijgt maximaal één refresh en retry. HTTP 403 wordt apart behandeld als toegangsweigering, niet als reden om eindeloos tokens te vernieuwen.
- Controleer bij 403 de juiste BMW ID, de primaire voertuigkoppeling, actief ConnectedRide en CarData API-subscriptie **vóór** apparaatregistratie. De bestaande Motorrad-portalroute blijft behouden: BMW documenteert CarData-authenticatie, maar toegang tot deze specifieke portalroute is nog niet live bevestigd. De officiële CarData REST API vereist afzonderlijke veldmapping en validatie voor motorfietsen.
- Logs bevatten geen tokenwaarden, client-ID, device codes of ruwe API-responses meer. Deel ook geen eerdere logs zonder redactie. Overweeg herautorisatie als eerdere logs tokens bevatten.
- De standaardweergave is één decimaal voor bandenspanning en nul voor afstanden, zonder meetwaarden te wijzigen. Eigen HA-weergave-instellingen blijven leidend.
- Installatie vereist een herstart van HA Core om gewijzigde Python-code te laden.
- Officiële BMW-documentatie: https://bmw-cardata.bmwgroup.com/customer/public/api-documentation

### Privacy en beveiliging
- Het ongebruikte ID-token wordt niet meer opgeslagen bij nieuwe autorisatie of tokenvernieuwing. TLS-verificatie verplicht; alleen HTTPS-hosts zonder credentials in de URL. Gebruik de standaard BMW-hosts.
- Ruwe API-responses worden niet meer als entity-attributen opgeslagen. Het VIN blijft lokaal in apparaatregistratie en de locatie blijft beschikbaar via de tracker. Eerder opgeslagen recorderdata wordt niet automatisch verwijderd.
- Ontbrekende brandstof-, bandenspannings- en servicegegevens worden onbekend in plaats van onterecht een waarschuwing of geruststelling; exact 0 km tot service telt als service binnenkort.
- Bewaar configuratie en back-ups privé. Zet nooit OAuth-tokens, device codes of HA-configuratie in Git.

## 0.1.6 – diagnostische kandidaat
Bij HTTP 403 tijdens aanmelding biedt HA een expliciete eenmalige, alleen-lezen test van de officiële CarData API. Maximaal zes REST-aanroepen, geen automatische polling, geen containercreatie, geen wijzigingen aan bestaande entries. De test toont alleen HTTP-statussen en aantallen; geen VIN, tokens, locatie of meetwaarden. Er wordt alleen telemetrie geprobeerd voor een als BMW Motorrad herkend primair voertuig, met een bestaande actieve container. Een lege containerlijst is geen bewijs dat telemetrie onmogelijk is. De test is nog geen vervangende data-integratie. CarData heeft een limiet van 50 requests per dag.

## 0.1.7 – diagnostische weergave
De eenmalige, alleen-lezen CarData-proef meldt een geredigeerde samenvatting ook in Core-logs op WARNING-niveau, zodat een ontbrekende frontendvertaling het resultaat niet verbergt. Bij basisgegevens worden alleen bekende schema-veldnamen en vaste merkclassificaties getoond, geen modelwaarden, VIN, ruwe antwoorden, locatie, tokens of client-ID. Herkent expliciet BMW Motorrad ook bij andere hoofdletters en bekende respons-wrappers. Geen periodieke CarData-polling of wijzigingen aan containers.

## 0.1.8 – optionele CarData-testcontainer
Na de alleen-lezen diagnose van één primair Motorradtoestel kan de gebruiker afzonderlijk toestemming geven voor één container, uitsluitend voor de descriptor `vehicle.vehicle.travelledDistance`. De lijst wordt opnieuw gecontroleerd; bij een bestaande actieve container volgt geen POST. Bij onduidelijke lijstgegevens of meerdere voertuigen wordt niet geschreven. Bij een onzekere POST-uitkomst wordt nooit automatisch opnieuw geschreven. De container blijft in het BMW-account staan; er worden geen motorcommando's, VINs, tokens of meetwaarden gelogd. De test creëert nog geen HA-entiteiten.

## 0.1.9 – CarData functionele test (voorlopig, geen 0.2.0 release)
- Op de officiële BMW-authhost kiest nieuwe aanmelding of herautorisatie voor de CarData REST API. De optionele uitgebreide container bevat een beperkte, gedocumenteerde selectie kandidaatvelden, inclusief locatie. De eerdere testcontainer blijft behouden; zonder geldige uitgebreide container kan die testcontainer nog worden gebruikt. Er wordt nooit een container gewijzigd of verwijderd.
- De eerste test ondersteunt exact één primair gemapt voertuig, geverifieerd als BMW Motorrad. De opgeslagen profielinformatie wordt gebruikt voor één telemetrieverzoek per uur; BMW hanteert accountbrede quota, extra clients en herstarts verbruiken ook aanvragen.
- Een onbekende meetwaarde of eenheid levert geen verzonnen waarde op. Odometer is live bevestigd in 0.1.8; andere descriptoren moeten nog gevalideerd worden op de motorfiets. Er worden geen autobandposities geïnterpreteerd als motorbanden. Niet-ondersteunde bestaande entiteiten blijven unavailable, zodat automatismen niet van betekenis veranderen.
- Bij een bestaand apparaat met dezelfde VIN worden apparaatidentificatoren gekoppeld. De bestaande v2 entiteitssleutels blijven behouden als modelnaam overeenkomt.
- Gebruik HA 2026.3+ voor het eigen lokale motoricoon. Het icoon is een origineel generiek motorontwerp zonder BMW-beeldmerk.
- Voor 0.2.0: test veldmapping, eenheden, oudere entiteiten/automatiseringen, tokenrotatie, herstart, API-limiet, verschillende motormodellen en veilige installatie/verwijdering. De integratie is onafhankelijk en niet gelieerd aan BMW.
