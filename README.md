# BMW Motorrad ConnectedRide for Home Assistant


An independent, read-only Home Assistant custom integration for compatible BMW Motorrad motorcycles using the official BMW CarData REST API. It is not affiliated with or endorsed by BMW. Version 0.1.9.2 is a test build, not the stable 0.2.0 release.

## Requirements

- Home Assistant (tested live on the owner's installation; full minimum-version validation is pending).
- HACS or manual installation.
- BMW ID, compatible ConnectedRide motorcycle, CarData API subscription and a CarData client ID.
- During the test series, exactly one primary mapped motorcycle on the BMW account.
- Home Assistant 2026.3+ for locally supplied brand images.

## Installation

1. Open HACS and add this repository as a custom integration.
2. Install BMW Motorrad ConnectedRide and restart Home Assistant.
3. In **Settings > Devices & services**, add or reauthenticate BMW Motorrad ConnectedRide.
4. Enter your own CarData client ID. Keep TLS certificate verification enabled and the official BMW authorization host.
5. Follow the device authorization link, enter the displayed code if requested, approve the device and submit again.
6. If needed, explicitly approve the creation of one expanded CarData container. This includes location data. An existing integration-owned container is reused; no other container is edited or deleted. If expansion is not confirmed, an existing odometer test container can be reused.

For manual installation, copy `custom_components/bmw_motorrad_connectedride` into Home Assistant's `custom_components` directory and restart.

## Entities and availability

The API supplies only data BMW makes available for the particular motorcycle. The integration does not send commands to your motorcycle.

| Entity or category | Status |
| --- | --- |
| Odometer | Confirmed live |
| Remaining range | Confirmed live |
| Vehicle data timestamp | Confirmed live |
| Fuel level and volume | Requested; motorcycle availability pending |
| Service distance and warnings | Requested; motorcycle availability pending |
| GPS location | Requested with explicit consent; availability pending |
| Battery voltage, energy level, electric range, coolant temperature | Requested; model-dependent |
| Tire pressures | Position-specific candidate descriptors; never assume car wheel positions are motorcycle front/rear |
| Legacy trip, connection, activation and service-date sensors | Retained for compatibility; unavailable until an equivalent validated field exists |

Existing entity IDs are retained where their unique IDs and vehicle identity match. Unsupported values remain unavailable. A recent successful API request does not mean the underlying vehicle data is recent. Use the vehicle data timestamp to check freshness.

## Experimental CloudSync diagnostic (0.1.9.2)

Run `bmw_motorrad_connectedride.cloudsync_probe` from Developer Tools > Actions after loading one CarData profile. It uses the current token for at most two read-only requests to the BMW ConnectedRide host, stops if access is denied, and records only fixed field labels and statuses. No raw telemetry or identity data is logged. It never replaces existing sensor values or modifies containers.

Field reference: [bmw-ce04-ha CloudSync documentation](https://github.com/perstromqvist/bmw-ce04-ha/blob/main/custom_components/bmw_ce04/docs/cloudsync_fields.md). CloudSync support is experimental and not guaranteed by BMW CarData authorization.

## Polling and privacy

CarData polls at most once per hour in normal operation (24 requests per day); initial setup, restarts, reauthentication and other API clients also use BMW's account-wide quota. Token renewal is persisted by Home Assistant. Tokens, VINs and GPS coordinates are never printed in integration diagnostic logs. Credentials and the vehicle profile are necessarily stored privately in Home Assistant configuration entries; do not share raw configuration backups.

The diagnostic log reports only allowlisted field labels, availability categories and known measurement units. It contains no measurement values, arbitrary response keys or identifiers. CarData container creation requires explicit confirmation, is not automatically retried and does not issue a vehicle command.

Localizations: English (default), Dutch, German, French and Spanish. Existing user-customized entity names and IDs are not forcibly renamed.

## Development and test releases

Run `python -m unittest discover -s tests -v` with aiohttp installed. Tests use synthetic vehicles, HTTP response doubles and narrow Home Assistant interface doubles; they do not prove compatibility with every HA Core version or BMW model.

| Version | Changes |
| --- | --- |
| 0.1.5–0.1.7 | Token refresh, safer diagnostics, official CarData mapping and brand recognition |
| 0.1.8 | Explicit one-descriptor test container; odometer confirmed |
| 0.1.9 | Persistent CarData profile, optional expanded container, entity compatibility, initial motorcycle branding |
| 0.1.9.1 | Field-level redacted diagnostics, five languages, corrected steering artwork, removal of deprecated HA calls |
| 0.1.9.2 | Opt-in CloudSync schema diagnostic; no automatic polling or sensor changes |
| 0.2.0 | Planned stable release after live mapping, restart/refresh, compatibility, security and installation tests |

Source: [BMW CarData API documentation](https://bmw-cardata.bmwgroup.com/customer/public/api-documentation) and [BMW Motorrad CarData](https://www.bmw-motorrad.nl/nl/service/bmw-motorrad-cardata.html). The descriptor selection is a test set; a complete Motorrad-specific catalogue is not yet validated. The artwork is an original generic motorcycle illustration.

Report issues via [GitHub Issues](https://github.com/Memphius/Motorrad_hassio/issues). Include the integration version and redacted diagnostic summary, not tokens, VINs or location.

### 0.1.9.3 test build — CloudSync and motorcycle models

With a verified CarData profile, CloudSync is now the primary source (one bike
GET per update; minimum interval one hour). On a failed read, the existing
CarData container is the fallback; no new containers or motorcycle commands.
Only one exact VIN/SHA-256 match is accepted. The existing device and entity
identifiers are preserved. A source sensor indicates which API supplied the
snapshot. Missing fields are unavailable rather than replaced with assumed
values. CloudSync's last connection is a Bluetooth connection timestamp, not
a live GPS measurement or a guarantee of freshly uploaded data. CarData's
measurement timestamp is not repurposed as a CloudSync timestamp.

New entities include connected distance/duration, charging time (where
supported), model, type code, color code, data source, and a model-reference
image for supported catalog entries. Electric fields are gated conservatively:
a combustion motorcycle can also return an energyLevel value. Recorded ride
history is not yet enabled in normal polling (no matched rides in the initial
live test).

Field reference and inspiration: [bmw-ce04-ha](https://github.com/perstromqvist/bmw-ce04-ha)
([field reference](https://github.com/perstromqvist/bmw-ce04-ha/blob/main/custom_components/bmw_ce04/docs/cloudsync_fields.md)).
Model codes are cross-referenced against the
[BMW CE 04 price list](https://www.press.bmwgroup.com/italy/article/attachment/T0448265IT/633866),
[BMW R 1300 GS service documentation](https://static.nhtsa.gov/odi/rcl/2024/RCRIT-24E029-6075.pdf)
and [parts catalogue](https://gsservice-srl.com/en/catalog/).
Exact code matches only; unrecognised models are not assigned a guessed photo.
The model catalogue does not guarantee telemetry support on every variant.

#### Model reference photo credits

Images are stored locally, not fetched at runtime. These are representative
photos of the model, not the owner's specific bike or paint option. The photos
retain their individual licenses, separate from the software license.

- R 1300 GS: [BMW R1300GS – Barcelona 1](https://commons.wikimedia.org/wiki/File:BMW_R1300GS_-_Barcelona_1.jpg),
  Herodotptlomeu, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
  Wikimedia's resized JPEG, otherwise unmodified.
- CE 04: [BMW CE 04 in Munich](https://commons.wikimedia.org/wiki/File:BMW_CE_04_in_Munich.jpg),
  AuHaidhausen, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
  Wikimedia's resized JPEG, otherwise unmodified.

No BMW press photos or app artwork have been redistributed.

### 0.1.9.4 test build — source freshness and manual refresh

Inspired by the update handling in [bmw-ce04-ha](https://github.com/perstromqvist/bmw-ce04-ha),
this build distinguishes a successful API read, a CarData measurement timestamp,
a Bluetooth connection and a CloudSync record modification. The record modification
timestamp is exposed only if BMW actually returns it; it does not prove that the
individual measurements changed.

For an existing CarData profile, both sources are read on ordinary hourly polls.
Individual overlapping readings use the CarData measurement timestamp and the
CloudSync Bluetooth timestamp as a **heuristic**; a recent Bluetooth connection does
not prove a fresh reading. An undated reading is not silently assigned the time
of the API request. Each telemetry entity exposes source, timestamp kind, and
freshness. The odometer uses the higher valid reading and a locally persisted
high-water mark; lower readings are unavailable, not treated as a mileage reset.
If the odometer is physically replaced, a future explicit reset/migration is
needed. The old statistics are not rewritten.

The last-known tracker is unavailable if its reference time is missing or more
than 24 hours old. This conservative policy prevents an old parked location from
being mistaken for live presence; the location timestamp remains available for
diagnosis. No vehicle/GPS commands are sent. Other stale measurements remain
visible with their freshness metadata. The 24-hour threshold is a diagnostic
policy, not a guarantee of accuracy.

Action `bmw_motorrad_connectedride.force_update` requests a new cloud read.
It does not wake the bike or force the phone to upload. A five-minute cooldown
limits manual requests, and an in-memory hourly CarData read limit prevents
ordinary manual requests from repeating CarData reads. Restarting HA resets
that in-memory limit. The previously fetched CarData snapshot can be reused
within that hour while retaining its original measurement times.
The existing 0.1.9.3 photos remain reference photos; additional color-specific
photos and ride summaries are not part of this test build.

### 0.1.9.5 test build — CarData capabilities

Action `bmw_motorrad_connectedride.cardata_capabilities` checks the existing
active CarData container, the documented smart maintenance tyre diagnosis
endpoint, and the vehicle image endpoint. It uses at most three GET requests
per manual invocation, with a one-hour in-memory cooldown and an existing
unexpired token. It does not create containers, refresh authorization, send
vehicle commands, or run automatically.

The diagnostic logs only HTTP statuses, allowlisted error codes, known field
names, descriptor counts, and an image-format/signature result. No VIN, token,
coordinates, image bytes, or response values are logged or stored by the
diagnostic. An image response is limited to 5 MiB. A valid signature is not
proof of a complete or model-specific photo. The existing model reference
images and sensor entities remain unchanged.

The public [BMW telematics catalogue](https://www.bmw.nl/nl-nl/mybmw/public/cardata-telematic-catalogue/)
is useful for general descriptor discovery. The Motorrad-specific data archive
can provide the relevant motorcycle catalogue. Endpoint availability and
measurement support must be verified for the actual motorcycle and account
before adding further sensors to the stable release.

### 0.1.9.6 development — official vehicle image and Swagger alignment

The 0.1.9.5 live test confirmed HTTP 200 on the container, tyre-diagnosis, and
vehicle-image endpoints, with a PNG signature. This development build adds a
separate BMW vehicle image entity for CarData profiles. The image is retrieved
only when requested, once per 24 hours per running client, verified with
Pillow, capped at 5 MiB and 16 million pixels, and cached in memory. An
application restart clears that cache and limit. It does not replace the
licensed model-reference image, and is not guaranteed to match every paint
or option combination. No image content is written to integration logs or
published in this repository.

The [official API guide](https://bmw-cardata.bmwgroup.com/customer/public/api-documentation)
states a 50-request daily limit resetting at 00:00 UTC. HTTP 429 now blocks
further CarData requests in the running client until that UTC date changes.
The limit is account-wide; this local guard is not a global quota counter and
does not survive restarts. Regular telemetry polling remains hourly.

The [Swagger UI](https://bmw-cardata.bmwgroup.com/customer/public/api-specification)
and [reference snapshot](https://github.com/JustChr/BavarianData/blob/main/docs/reference/customer-api.swagger.json)
describe dedicated data endpoints separately from container telemetry.
The manual capability probe now reports populated mounted-tyre slot names
and error counts only. The tyre endpoint uses a passenger-car schema, so no
motorcycle tyre-wear or pressure sensor is inferred from HTTP 200 alone.
Electric charging-history and charging-settings endpoints are not queried
for combustion motorcycles. No new container or location permissions are created.

### 0.1.9.7 test build — missing telemetry and tyre schema

Existing CarData reads now distinguish null/blank values, catalogue
placeholders, numeric values, encoded text, explicit units and timestamps.
The logs only include schema-approved field names and categorical results,
never measurement values or unknown response keys. A numeric fuel-volume
value without its unit remains unavailable: the catalogue allows both litres
and gallons. A value explicitly carrying a recognised litre unit may be
decoded. The same applies to service distance with explicit km or mi.
No assumptions are made from the account region or a placeholder.

The existing manual capabilities diagnostic now reports the type/presence of
known mounted-tyre properties per position, without raw values, labels or
identifiers. The passenger-car layout is not interpreted as motorcycle wheel
mapping; no invented pressure or wear sensors are added. It still uses a
maximum of three requests, no additional containers or credentials.

The live diagnosis and 24-hour test must determine whether more telemetry is
returned. Other descriptor candidates (tyre target pressure, tyre temperature,
fuel consumption and service information) were identified in the general BMW
catalogue, but have not been added to the account because motorcycle support
and units must first be established. See the [API guide](https://bmw-cardata.bmwgroup.com/customer/public/api-documentation)
and [catalogue snapshot](https://github.com/JustChr/BavarianData/blob/main/custom_components/bavariandata/catalogue.json).
