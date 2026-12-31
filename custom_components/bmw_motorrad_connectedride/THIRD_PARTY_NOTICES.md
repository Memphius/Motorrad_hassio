# Third-party notices and reference materials

## Software and documentation

Project-owned source code and documentation are MIT licensed (see `LICENSE`).
Third-party material retains its applicable copyright and license. References
to upstream repositories do not mean this project is a fork or that their
entire codebase is redistributed.

### bmw-ce04-ha

- Project: https://github.com/perstromqvist/bmw-ce04-ha
- License: https://github.com/perstromqvist/bmw-ce04-ha/blob/main/LICENSE (MIT)
- Copyright (c) 2026 perstromqvist
- Use: CloudSync endpoint/field documentation and refresh/freshness behavior
  consulted as implementation references. See `cloudsync.py` and the README.
  The integration uses its own validation and data reconciliation logic.
  No complete upstream package or vendored library is included.
- Field reference: https://github.com/perstromqvist/bmw-ce04-ha/blob/main/custom_components/bmw_ce04/docs/cloudsync_fields.md

The full upstream notice is preserved below for any adapted material.

```text
MIT License

Copyright (c) 2026 perstromqvist

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including, without limitation, the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### BavarianData

- Project: https://github.com/JustChr/BavarianData
- License: https://github.com/JustChr/BavarianData/blob/main/LICENSE (MIT)
- Copyright (c) 2026 Chris Krammer and contributors
- Use: API schema and descriptor catalogue consulted when reviewing BMW CarData
  endpoints, units and response structures; see `api.py`, `cardata.py`,
  `tyres.py` and the README. The full upstream integration, Swagger JSON
  and catalogue are not bundled.
- Swagger reference: https://github.com/JustChr/BavarianData/blob/main/docs/reference/customer-api.swagger.json
- Catalogue reference: https://github.com/JustChr/BavarianData/blob/main/custom_components/bavariandata/catalogue.json

The full upstream notice is preserved below for any adapted material. The
upstream repository's MIT license does not establish a license for BMW-owned
API documentation, data or other third-party content.

```text
MIT License

Copyright (c) 2026 Chris Krammer and contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Model reference photographs

See [images/CREDITS.md](images/CREDITS.md). These two JPGs are distributed under
their individual Creative Commons licenses, not MIT. The official vehicle
image is requested from BMW on demand and is not included in this repository.
No rights to BMW trademarks, API responses, vehicle images, personal data or
other BMW-owned material are granted by the software license.

## Scope of review

The listed upstream license files and Wikimedia file pages were checked on
2026-12-23. The exact upstream revisions originally consulted were not recorded;
this notice is a conservative attribution of documented references, not a
line-by-line provenance certification of the entire project. Any future
third-party additions must preserve their applicable notices.

## Community contribution — issue #6

Matteo's original additions, described in [issue #6](https://github.com/Memphius/Motorrad_hassio/issues/6),
were made available under the project's MIT license with attribution on 2026-12-31
([permission](https://github.com/Memphius/Motorrad_hassio/issues/6#issuecomment-8249910279)).
Version 0.1.9.11 independently implements a limited subset of the proposed
request budget, pagination, local ride summaries and additional telemetry.
The contributor's submitted archive, frontend, route samples, images and
other third-party materials are not redistributed.
