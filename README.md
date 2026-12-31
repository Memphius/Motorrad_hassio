# BMW Motorrad ConnectedRide for Home Assistant

[![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Memphius&repository=Motorrad_hassio&category=integration)

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://hacs.xyz/) [![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)


An independent, read-only Home Assistant custom integration for compatible BMW Motorrad motorcycles using the official BMW CarData REST API. It is not affiliated with or endorsed by BMW. 0.1.9.12 is a draft follow-up to the 0.1.9.11 beta and the 0.1.9.10 vehicle-selection candidate; 0.2.0 remains the planned first stable release.

## License and credits

The project's own software and documentation are released under the [MIT License](LICENSE)
(Copyright (c) 2026 Memphius). Third-party works are **not relicensed** under MIT:

| Material | Author / source | License |
| --- | --- | --- |
| R 1300 GS model reference photo | Herodotptlomeu, [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:BMW_R1300GS_-_Barcelona_1.jpg) | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) |
| CE 04 model reference photo | AuHaidhausen, [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:BMW_CE_04_in_Munich.jpg) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| CloudSync field and refresh implementation references | [perstromqvist/bmw-ce04-ha](https://github.com/perstromqvist/bmw-ce04-ha) | [MIT](https://github.com/perstromqvist/bmw-ce04-ha/blob/main/LICENSE) |
| CarData schema and catalogue references | [JustChr/BavarianData](https://github.com/JustChr/BavarianData) | [MIT](https://github.com/JustChr/BavarianData/blob/main/LICENSE) (upstream software; no claim over BMW-owned material) |

See the [third-party notices](custom_components/bmw_motorrad_connectedride/THIRD_PARTY_NOTICES.md)
for the complete upstream MIT notices and scope of use, and the
[photo credits](custom_components/bmw_motorrad_connectedride/images/CREDITS.md)
for the image-specific conditions. Both notices are included inside the
integration directory so HACS installations retain them. Resized reference
images are illustrative, not VIN-specific. The on-demand BMW vehicle image
is not bundled or licensed by this project. BMW trademarks and data remain
subject to their respective rights and terms; no affiliation is implied.

## 0.1.9.12 draft — GPS availability diagnostics

This draft builds on 0.1.9.11 without modifying the running beta or the stable
branch. In [issue #5](https://github.com/Memphius/Motorrad_hassio/issues/5), an
external tester confirmed successful motorcycle selection, CarData, CloudSync
and vehicle sensors in 0.1.9.10. GPS was unavailable; the reason has not been
confirmed, and automatic token renewal was not yet tested by that reporter.

The new **GPS availability** diagnostic sensor for configured CarData profiles
explains the tracker's existing conservative availability policy using only
information already returned by routine reads. Its state distinguishes:

| State | Meaning |
| --- | --- |
| Recent measurement | Complete coordinate pair with a recent matching CarData measurement timestamp. |
| Recent connection (unverified) | Complete CloudSync pair with a recent Bluetooth connection hint, not proof of a new position. |
| Stale reference | The selected pair's reference time is more than 24 hours old. |
| Timestamp unverified | A pair exists but a reliable reference is missing or inconsistent. |
| No usable coordinates | The available sources do not contain a complete, valid pair. |
| Sources unavailable | The latest overall update failed; old coordinate data is not reported as current. |

The sensor attributes show only fixed categories for each source's last poll,
coordinate-field presence/validation, complete/incomplete/zero pair and reference
status. They do not contain coordinate values, VINs, account identifiers, raw
payloads, tokens or arbitrary units. A CarData result of (0, 0) is now rejected
as a possible placeholder, matching the existing CloudSync policy; a single
zero degree remains valid. Missing or unsupported units and mismatched timestamps
are not guessed. A small diagnostic result does not prove a BMW privacy setting
or a particular upstream fault.

No extra BMW requests, location permissions, new container or vehicle commands
are introduced. No existing entity ID, polling interval, request budget, archive
format or authentication flow is changed. The 24-hour freshness threshold remains
unchanged. If reporting GPS trouble, share only the diagnostic state and its
categorical attributes, not the tracker, map, coordinates or raw BMW responses.

**Release gate:** finish the 0.1.9.11 24-hour validation before installing
this draft separately. Verify migration retains the existing entities and
local journeys; observe the GPS state and both source checks after a routine
poll, and verify token renewal through its existing status sensor. The
reporter's GPS behavior has not been independently reproduced or resolved.
Do not publish a stable release based on synthetic tests alone.

## 0.1.9.11 beta — API protection and local journeys

This independent implementation is inspired by the feature suggestions in
[issue #6](https://github.com/Memphius/Motorrad_hassio/issues/6).
The contributor has [granted MIT permission](https://github.com/Memphius/Motorrad_hassio/issues/6#issuecomment-8249910279) for original additions. Thanks to Matteo for the archive, pagination, request-budget and telemetry proposals and for volunteering to test. This beta uses an independently implemented, deliberately limited subset; the submitted ZIP itself is not redistributed.
It builds on the vehicle selection fix in 0.1.9.10; do not install it as a stable update.

- **CarData:** at most 40 counted attempts per UTC day per integration entry.
  Optional images and runtime capability diagnostics share a budget of six attempts
  and stop when the total reaches 30. A HTTP 429 blocks further CarData calls for
  the UTC day. Counts include failed HTTP attempts and retries; a successful setup
  transfers its count to runtime, and normal reloads/restarts restore the count.
  These are local safety limits, not the BMW account quota: other clients/entries
  and abandoned setup or reauth sessions are not covered by a shared account ledger.
  The hourly polling minimum and five-minute manual-refresh cooldown remain in place.
- **CloudSync:** at most eight pages of 200 records per collection, opaque cursor
  parameters sent only to fixed BMW endpoints; incomplete/cyclic/unknown paging
  fails closed rather than guessing. A 403/404 or server/transport failure backs off;
  HTTP 429 pauses both resources and honors a valid Retry-After (capped at seven days).
  Runtime cooldowns persist in the existing configuration entry. Bike requests can
  refresh once for 401; optional journey requests never refresh solely for journeys.
  The supported paging shapes are experimental and require live BMW validation.
- **New diagnostic entities:** CarData local requests remaining, CarData valid fields
  (last successful descriptor report, not a fresh measurement), and page counts and
  retry times in CloudSync status attributes. Existing field validation, source
  timestamps, odometer guard and entity identities remain.
- **Local journey summaries (opt-in):** on the integration's **Configure** screen,
  enable Local journey archive. Only after a successful exact-identity CloudSync
  bike read, try a bounded read of completed recordedTracks at most every six hours.
  Up to 500 most recent summaries matched by exact VIN, long hash or a unique
  vehicle ID from the freshly verified bike record are saved per entry
  in private Home Assistant storage, with no route points, addresses, titles, raw
  API responses or tokens. The store includes hashed internal identifiers for
  deduplication, the ending time, distance, elapsed time (end minus start, not
  moving time), and optional explicitly named average/maximum speed and maximum engine RPM fields. Missing or invalid values stay unknown. Only a higher explicit revision
  replaces a stored ride; missing or failed pages never delete previous rides.
  Oldest summaries roll off after the 500-ride limit; this is not a permanent
  full-fidelity archive.
- **Offline reading:** archive sensors show count, last sync, last distance, elapsed
  time, average/maximum speed and maximum engine RPM when available, even if a subsequent cloud poll fails.
  Archive values are historical, not live motorcycle telemetry. In Developer Tools >
  Actions, administrators can call `bmw_motorrad_connectedride.local_journeys`
  with `page: 0` (25 summaries/page), optionally selecting the integration entry.
  This reads local storage even when the entry cannot finish loading after a reboot;
  no BMW call is made. Individual journey rows never appear as entity attributes.
  Ordinary sensors may be unavailable until cloud connectivity recovers.
- **Privacy:** enabling the archive is voluntary; disabling stops collection and hides
  the read service for that entry, but retains stored data. To purge it, disable
  first, wait for the reload and call `bmw_motorrad_connectedride.clear_journeys`
  with the selected entry and explicit confirmation. Removing the integration entry
  also removes its archive. HA backups may retain previous copies. Other HA users
  with access to the device can see summary sensor values; the page service is
  administrator-only. No external map or contributed dashboard is included.
- **Validation:** offline synthetic regression tests only until authorized live
  validation. No real ride history, GPS data or credentials are bundled.

## Requirements

- Home Assistant (tested live on the owner's installation; full minimum-version validation is pending).
- HACS or manual installation.
- BMW ID, compatible ConnectedRide motorcycle, CarData API subscription and a CarData client ID.
- At least one valid primary CarData vehicle mapping. If there are multiple primary mappings, select the desired motorcycle locally by VIN (one motorcycle per configured client ID).
- Home Assistant 2026.3+ for locally supplied brand images.

## Installation (recommended: HACS)

1. Sign in with your own BMW ID and verify that the motorcycle is linked to your account.
   Open the [BMW CarData portal](https://bmw-cardata.bmwgroup.com/) and obtain your own
   CarData API client ID and subscription if available in your region. Check
   [BMW Motorrad CarData](https://www.bmw-motorrad.nl/nl/service/bmw-motorrad-cardata.html)
   for motorcycle data consent. Never paste passwords or access tokens into GitHub.
2. Use the **Open in HACS** button above (requires HACS already installed), or open **Custom repositories** in HACS and add
   `https://github.com/Memphius/Motorrad_hassio` with category **Integration**.
   Download BMW Motorrad ConnectedRide. No shell script is required. This is currently a custom repository, not a default HACS listing. The test release is intended for validation; the first stable release is planned as 0.2.0.
3. Restart Home Assistant. Open **Settings > Devices & services > Add integration**
   and select **BMW Motorrad ConnectedRide**.
4. Enter your own CarData client ID; leave the official endpoints and TLS verification enabled.
5. Follow the device authorization link, approve the device in BMW's portal, and submit again.
   If BMW returns multiple primary vehicle mappings, select your current motorcycle by VIN
   in the local Home Assistant form. An additional old mapping does not require deletion.
   Only the selected vehicle is checked for BMW Motorrad compatibility. Existing installations
   with a stored CarData profile keep that same motorcycle during reauthorization; if its
   primary mapping has disappeared, setup stops without changing the existing entry.
6. If prompted, review and explicitly approve the expanded CarData container (including
   location). Existing integration-owned containers can be reused; unrelated containers
   are not modified or deleted. Denying expansion can limit data availability. Containers
   are account-level CarData resources; the integration reads telemetry only for the
   selected vehicle.
7. Open the integration's device page to see the available entities. A successful
   login does not guarantee that all telemetry is exposed. Allow time for the BMW app
   and motorcycle to synchronize.

**Updating:** use HACS to download a release, then restart HA. Keep a configuration
backup and use the previously working release if rollback is necessary.
Do not reset or delete your integration merely to update it.

**Manual installation:** download the selected release source archive, extract it,
copy only the complete `custom_components/bmw_motorrad_connectedride` directory into
your HA configuration's `custom_components` directory, and restart. Follow steps 3–7.
Do not overwrite other custom components. HACS is preferred for automatic update tracking.

## Optional dashboard and automation blueprint

- [Example dashboard (YAML)](examples/dashboard.yaml): a mobile-friendly native HA
  dashboard with a vehicle photo, range, odometer, tyre pressure, service information,
  warnings and cloud freshness. Create a **new** dashboard and paste the YAML into its
  raw configuration editor. Replace all `example_*` entity IDs with your own (from the
  integration's device page); remove unsupported entities and choose the model-reference
  image instead of the BMW image if desired. Neither custom cards nor an extra HACS
  frontend repository are needed. Do not overwrite an existing dashboard. To use it
  with an electric model, substitute available battery and electric-range entities.
- [Low tyre pressure blueprint](blueprints/automation/motorrad/low_tyre_pressure.yaml):
  in **Settings > Automations & scenes > Blueprints > Import blueprint**, paste the
  [GitHub blueprint URL](https://github.com/Memphius/Motorrad_hassio/blob/main/blueprints/automation/motorrad/low_tyre_pressure.yaml).
  Create an automation, select your front/rear low-pressure sensors and notification
  actions. It triggers on off-to-on transitions, not continuously. By default it
  ignores stale/unknown data and unverified Bluetooth-derived age hints; the latter
  can be enabled explicitly. It does not notify for an already-on sensor until a new
  off-to-on transition. The fixed thresholds (front below 2.0 bar, rear below 2.3 bar)
  are generic integration advisories, not manufacturer-recommended pressures.
  Verify cold tyre pressure on the motorcycle itself.

HACS installs only the integration. The dashboard and blueprint are separate,
opt-in examples; installation does not edit your dashboards or activate automations.

## Troubleshooting and diagnostics

- [BMW CarData API guide](https://bmw-cardata.bmwgroup.com/customer/public/api-documentation)
- [BMW CarData API Swagger / diagnostic endpoint reference](https://bmw-cardata.bmwgroup.com/customer/public/api-specification)
- [BMW telematics catalogue](https://www.bmw.nl/nl-nl/mybmw/public/cardata-telematic-catalogue/)
- In Home Assistant **Developer tools > Actions**, run
  `bmw_motorrad_connectedride.cardata_capabilities` or
  `bmw_motorrad_connectedride.cloudsync_probe` only when troubleshooting.
  Find the redacted summary in **Settings > System > Logs**. Do not repeatedly
  run diagnostics; they use your account's quota. There is no separate HA
  downloadable diagnostics implementation yet.
- For HTTP 403, verify the BMW client subscription, consent, account and region.
  For HTTP 429, wait for the account quota to reset rather than restarting or retrying.
- Report issues with the integration and HA version, source, HTTP status, and
  redacted field availability. Do not include VINs, coordinates, tokens, private
  images or raw configuration entries.

## Vehicle images and model codes

The BMW image is requested by vehicle identifier from the official image endpoint.
The model/type/paint-code sensors report the values received from BMW; the image
is not selected locally based on paint code. A valid image does not prove that
every trim, accessory or paint option matches. The separately licensed reference
photos are selected by exact recognized model type code, not paint code. Unknown
codes never trigger a guessed reference photo. Report a mismatch with the model
and non-identifying type/paint code, without supplying vehicle identifiers.

## Entities and availability

The API supplies only data BMW makes available for the particular motorcycle. The integration does not send commands to your motorcycle.

| Entity or category | Status |
| --- | --- |
| Odometer and remaining range | Observed via CarData. A lower odometer reading than the stored maximum is suppressed. |
| Fuel percentage, trip, service date and distance, front/rear pressures | Observed via CloudSync. These can be old even when the API is reachable. |
| Fuel volume | Requires a supported unit. A numeric value alone is insufficient. |
| GPS location | Requires consent and a usable reference time within 24 hours. An unavailable tracker does not establish where the motorcycle is. |
| Battery voltage, energy level, electric range and coolant temperature | Optional and model-dependent. |
| CarData tyre diagnostics | A response with four positions does not establish motorcycle wheel mapping, measured pressures or wear. |
| Connection, activation and record modification | Separate timestamps. Missing values remain unavailable. |
| Vehicle image and model reference | Separate entities. An available image entity alone does not verify a new download or paint match. |

Existing entity IDs are retained where their unique IDs and vehicle identity match.
Optional sensors can appear later when supported values arrive.

### Reading the dashboard

Check **Last successful API request** alongside **Data source**, the CarData
measurement time and the CloudSync connection time. For a configured CarData
profile, a successful update means at least one source returned a snapshot.
The source label describes the selected fields. It is not an HTTP status report.
A switch to CloudSync alone can coincide with missing timestamps or an
unavailable odometer. Check individual attributes such as `freshness` and
`regression_rejected` where present. An old reading can remain visible.
An unavailable pressure warning must never be treated as an all-clear.

### Validation scope for 0.1.9.7

On one R 1300 GS configuration, the successful API request timestamp advanced
hourly during observation. The source temporarily changed from combined data
to CloudSync alone and later returned to combined data. The reason is
unconfirmed. This does not verify uninterrupted CarData access, token rotation,
reauthorization, current vehicle readings or support for other models.

## Optional CloudSync diagnostic

Run `bmw_motorrad_connectedride.cloudsync_probe` from Developer Tools > Actions after loading one CarData profile. It uses the current token for at most two read-only requests to the BMW ConnectedRide host, stops if access is denied, and records only fixed field labels and statuses. No raw telemetry or identity data is logged. It never replaces existing sensor values or modifies containers.

Field reference: [bmw-ce04-ha CloudSync documentation](https://github.com/perstromqvist/bmw-ce04-ha/blob/main/custom_components/bmw_ce04/docs/cloudsync_fields.md). The diagnostic is optional; current test builds also use CloudSync during normal polling where authorization permits, as described below.

## Polling and privacy

Normal CarData telemetry polls are limited to once per hour (approximately 24 telemetry requests per day per configured profile); image, setup, restart, reauthentication, diagnostics and other API clients can also use BMW's account-wide quota. The 0.1.9.8 local request counter and HTTP 429 guard persist for the current UTC day across a normal Home Assistant restart. Token renewal is persisted by Home Assistant. Tokens, VINs and GPS coordinates are never printed in integration diagnostic logs. Credentials and the vehicle profile are necessarily stored privately in Home Assistant configuration entries; do not share raw configuration backups.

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

With a verified CarData profile, in 0.1.9.3 CloudSync was the primary source (one bike
GET per update; minimum interval one hour). From 0.1.9.4 onward both sources are checked on ordinary hourly polls (see below). In 0.1.9.3 the existing
CarData container was the fallback; no new containers or motorcycle commands.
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

Further validation requires fresh, timestamped motorcycle data. Other descriptor candidates (tyre target pressure, tyre temperature,
fuel consumption and service information) were identified in the general BMW
catalogue, but have not been added to the account because motorcycle support
and units must first be established. See the [API guide](https://bmw-cardata.bmwgroup.com/customer/public/api-documentation)
and [catalogue snapshot](https://github.com/JustChr/BavarianData/blob/main/custom_components/bavariandata/catalogue.json).

### 0.1.9.8 test candidate — source and quota visibility

Four new diagnostic sensors are created for configured CarData profiles:

| Sensor | Meaning |
| --- | --- |
| CloudSync status | Last normal CloudSync poll result, HTTP status when received, and UTC attempt time. |
| CarData status | Last normal CarData telemetry poll result, HTTP status when received, and UTC attempt time; not the HTTP status of the image. |
| CarData requests today | Attempts made by this loaded configuration entry to CarData, including image requests, retries and diagnostics. Includes attempts that did not receive an HTTP response. |
| Token refresh status | Most recent refresh result in the current runtime, HTTP status when received, and last successful refresh time if observed. |

The counter and 429 block are stored with the configuration entry for the
current UTC day. A restart does not clear a recorded 429 block. The counter
starts when this version is installed; setup and reauthentication requests
made by separate clients, other integrations and other installations are
not included. It is not BMW's account-wide remaining quota. Diagnostics
reflect the latest coordinator update, not continuous request monitoring.

If a source temporarily fails while the other source still provides data,
the last previously observed odometer can remain visible during that
runtime, marked `freshness: stale` and `retained: true`, with its original
reference timestamp. If a lower reading was rejected, `regression_rejected`
also stays visible. No synthetic increment or measurement time is created.
The local high-water guard still persists across restarts; the retained
snapshot itself does not. When both sources fail, ordinary telemetry becomes
unavailable.

CloudSync now retries an HTTP 401 once after a serialized token refresh.
An HTTP 403 does not prompt repeated refresh attempts. A successful refresh
is persisted before the next request. These are offline-tested behaviours,
not evidence that every BMW account, region or model is supported.

All distance and trip displays suggest whole kilometres, including connected
distance and electric range; tyre pressures suggest one decimal place.
Existing entity IDs and underlying precision are unchanged. The optional
dashboard example includes the new integration diagnostics.

### 0.1.9.10 — vehicle-selection test candidate ([issue #5](https://github.com/Memphius/Motorrad_hassio/issues/5))

Based on the 0.1.9.8 public beta. Includes an explicit local selection when BMW
returns multiple distinct primary vehicle identifiers. Duplicate mappings
are deduplicated and secondary mappings are not offered. The chosen mapping
is rechecked before reading motorcycle data or requesting an optional
expanded container. Reauthorization retains an already configured vehicle
rather than choosing another one automatically.

This candidate does not add simultaneous multi-motorcycle monitoring under
one client ID. No changes to the earlier image-platform development are
included. Tests reproduce the original installation failure using synthetic
CarData responses and verify selection, stale mappings, incompatible vehicles,
container consent and reauthorization. Live testing with an account that has
multiple primary mappings is still needed. For a test build, back up your HA
configuration, install the candidate directory only, restart HA and check the
vehicle-selection form after authorization. Do not send VINs, account IDs,
tokens, raw diagnostic responses or location when reporting results.
