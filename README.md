# SG Alerts (`sgalerts.com`)

A fast, zero-login Singapore daily utility dashboard powered by live public feeds (LTA DataMall, HDB, URA, NEA/MSS, SPF, MET Malaysia, DOE APIMS, and Singapore Pools), running as a PWA on GitHub Pages behind Cloudflare Workers.

**Live site:** <https://sgalerts.com/>

## Key Features

- **Woodlands & Tuas Checkpoint Cameras (`/travel.html`):** Live LTA camera feeds, YOLOX-M vehicle/bike queue estimates, hybrid Tuas 4703 contraflow detection, and anonymous live lane fuel-check reports (`FC` / `NFC`).
- **Singapore Parking Finder (`/parking.html`):** 3,498+ HDB, URA, and LTA carparks with instant local + OneMap Elastic Search autocomplete and live available lots.
- **Weather, Radar & Air Quality (`/weather/`):** NEA 13-frame rainfall radar over Leaflet, 2-hour & 24-hour Singapore forecasts, Malaysia (Johor Bahru / APIMS) forecasts & haze readings, and PSI / 1-hour PM2.5 charts.
- **Petrol Prices & COE (`/singapore-petrol-prices.html`, `/latest-coe-prices.html`):** Pump price comparisons (92, 95, 98, Diesel) and latest COE category premiums.
- **HDB BTO, Fixed Deposits, Speed Cameras & 4D/TOTO:** Dedicated static + live-updated utility hubs with mobile bottom-tab navigation and Light/Dark **Hallmark Dusk** theme.

## Theme

The interface offers System, Light and Dark choices from the header control. System
is the default and follows the visitor's device preference, including a change while
the page is open. An explicit Light or Dark choice is stored in `localStorage` and
overrides the system preference until the visitor chooses System again. A small inline
head script applies the stored choice before first paint to avoid a wrong-theme flash;
`theme.js` handles the control, persists the choice and listens for system changes.
Theme colours are CSS custom properties in `style.css`, with dark rules scoped to
`html[data-theme="dark"]`.

## Weather and air quality

The homepage Haze & Air Quality panel now has Singapore / Malaysia tabs, a selected
reading gauge, clickable reporting-region or station markers, separate PSI and
one-hour PM2.5 bands, source timestamps and accessible hourly trend values. The map
uses the five NEA reporting-region label positions or public APIMS station coordinates.
Malaysia defaults to Johor's Larkin station; it never presents one station as a
national reading. SG official history is fetched for today and yesterday and displayed
as 24 hourly reports with gaps preserved. Malaysia history is recorded from the first
successful deployment onward, deduplicated by station/report time and retained for
48 hours; the chart states how many readings exist while history builds.
Manual refresh checks official feeds where browser access is available, retaining
saved readings if a source fails. Automatic visible-panel checks run every five
minutes, alongside the existing 15-minute saved-data workflow. Current complete SG
history is reused until a newer reporting hour appears, reducing unnecessary requests.

Air-panel validation: `node tests/test-air-quality.cjs` checks metric boundaries,
missing readings, region isolation and gaps; Python tests also check snapshot escaping
and official history ordering.

The Singapore haze detail page fetches live PSI and PM2.5 from data.gov.sg on load
and on its Refresh button, validating values and timestamps independently. If either
request fails or times out, the saved reading for that metric remains visible with an
explicit failure or age label; the server-rendered snapshot is the no-JavaScript and
SEO fallback. Malaysia APIMS readings remain saved-snapshot based because there is no
equivalent public live endpoint.

The primary weather experience is now `/weather/` and the combined weather section
on the homepage. Country rain and haze URLs are separate pages and each one
uses its own canonical URL. `/weather/` keeps a self-referencing canonical. NEA radar playback offers the latest 13 available frames, a draggable
time slider, play/pause, latest-frame control and 70/240/480 km coverage selectors.
Radar is observed rainfall, not future rain prediction. Leaflet displays the
georeferenced transparent radar over OpenStreetMap with source attribution.
Public image URLs expire, so the browser obtains fresh URLs directly from
data.gov.sg; signed image URLs are not stored in the repository.

The default Singapore outlook uses the official 24-hour feed's five regions and
time periods, without manufacturing neighbourhood-to-region mappings. Individual
areas use the two-hour forecast through a dropdown. Malaysia forecasts share the
same experience, default to Johor Bahru, and expose later days in a disclosure.
While weather is visible, radar and forecasts refresh every five minutes. Manual
refresh checks official radar and SG/MY forecast APIs directly, independently
retaining the previous usable data when a source fails. Malaysia warnings and haze
use the published saved feed. News and other dashboard Refresh buttons re-read
published JSON with browser caching bypassed; they do not trigger server scraping.
Feedback distinguishes unchanged data from failures and keeps source dates intact.

The homepage links to four static, indexable pages: `/singapore/rain-forecast/`,
`/malaysia/rain-forecast/`, `/singapore/haze/`, and `/malaysia/haze/`.
The existing SG Alerts name, tagline, and icon assets are retained.

`scripts/update-weather.py` caches MSS / NEA data.gov.sg forecasts, PSI and PM2.5,
MET Malaysia forecasts and warnings from data.gov.my, and DOE APIMS station API.
Each feed fails independently and retains its previous successful snapshot.
`scripts/render-weather-pages.py` renders data into HTML so it is readable without
JavaScript. JavaScript adds location filters and checks for expired or delayed data.
All reporting times are displayed in UTC+08. The legacy APIMS ArcGIS layer encodes
Malaysia wall time as epoch milliseconds; normalization follows the official
portal's legacy UTC-component display. Only public station display fields are cached.

The weather workflow runs at minutes 7, 22, 37 and 52 each hour (GitHub schedules
can be delayed). It explicitly requests a GitHub Pages rebuild after the bot commit
because GITHUB_TOKEN commits do not trigger branch-based Pages publishing. The
repository must retain its existing GitHub Pages branch publishing configuration.
Both data workflows share a concurrency group to avoid overlapping bot pushes.
The sitemap renderer preserves all four new URLs on existing dashboard refreshes.

Run locally after installing `requests`:

```text
python scripts/update-weather.py
python scripts/render-weather-pages.py
python scripts/render-static-pages.py
python -m unittest discover -s tests -v
python -m http.server 8765
```

SEO verification after publishing: submit `https://sgalerts.com/sitemap.xml` in
Google Search Console and inspect the four URLs. Indexing is Google's decision.

---

## Built With

- Vanilla HTML5, CSS3, and ES modules (`style.css`, `theme.js`, `script.js`, `parking.js`)
- Python data pipelines & static renderers (`scripts/update-weather.py`, `scripts/analyze-checkpoints.py`, `scripts/render-weather-pages.py`, `scripts/render-static-pages.py`)
- Cloudflare Workers (`workers/sgalerts-ai.js`, `workers/sgalerts-feedback.js`, `workers/sgalerts-lane-reports.js`, `workers/sgalerts-reactions.js`)
- GitHub Pages + GitHub Actions scheduled feeds

## Verification

```powershell
python -m unittest discover -s tests -q
node tests/test-air-quality.cjs
```

## Author

Built and maintained by **Ciel** ([github.com/cielworking](https://github.com/cielworking) · [cielwork.com](https://cielwork.com))
