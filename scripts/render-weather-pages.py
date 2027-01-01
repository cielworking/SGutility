"""Generate crawlable weather pages and homepage summaries from cached official data."""
import html
import json
import re
import runpy
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SGT = timezone(timedelta(hours=8))
NOW = datetime.now(SGT)
PAGES = [
    ("singapore", "rain-forecast", "Singapore Rain Forecast", "Two-hour weather forecasts across Singapore, with area conditions and official forecast validity times.", "sg_rain"),
    ("malaysia", "rain-forecast", "Malaysia Rain Forecast", "Malaysia seven-day rain forecasts by location, including Johor Bahru, with morning, afternoon and night conditions.", "my_rain"),
    ("singapore", "haze", "Singapore Haze & Air Quality", "Singapore regional 24-hour PSI and one-hour PM2.5 readings, with reporting times and air-quality categories.", "sg_psi"),
    ("malaysia", "haze", "Malaysia Haze & Air Quality", "Malaysia API / IPU air-quality readings by monitoring station, with source times and official DOE APIMS categories.", "my_haze"),
]


THEME_INIT = """<script>
(function(){try{var m=localStorage.getItem("sga-theme-mode");if(m!=="light"&&m!=="dark"&&m!=="system")m="system";var d=m==="dark"||(m==="system"&&window.matchMedia("(prefers-color-scheme: dark)").matches);var r=document.documentElement;r.setAttribute("data-theme",d?"dark":"light");r.setAttribute("data-theme-mode",m);}catch(e){var d=window.matchMedia&&window.matchMedia("(prefers-color-scheme: dark)").matches;document.documentElement.setAttribute("data-theme",d?"dark":"light");document.documentElement.setAttribute("data-theme-mode","system");}})();
</script>"""

THEME_CONTROL = """<div class="theme-control" role="group" aria-label="Color theme">
  <button type="button" class="theme-choice" data-theme-choice="system" aria-pressed="true" aria-label="System theme" title="System theme"><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8"/><path d="M12 17v4"/></svg></button>
  <button type="button" class="theme-choice" data-theme-choice="light" aria-pressed="false" aria-label="Light theme" title="Light theme"><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/></svg></button>
  <button type="button" class="theme-choice" data-theme-choice="dark" aria-pressed="false" aria-label="Dark theme" title="Dark theme"><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg></button>
</div>"""


def updated_label(value):
    try:
        parsed = parse(value).astimezone(SGT)
        hour = int(parsed.strftime("%I"))
        return f"Updated {parsed.day} {parsed.strftime('%b')}, {hour}:{parsed.strftime('%M')} {parsed.strftime('%p').lower()} UTC+08"
    except (ValueError, TypeError, AttributeError):
        return "Updated —"


def freshness_chip(value, href):
    return (
        '<p class="freshness-chip" id="weather-freshness">'
        '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/></svg>'
        f'<span class="freshness-time">{esc(updated_label(value))}</span>'
        f'<a href="{esc(href)}" target="_blank" rel="noopener noreferrer">Source</a></p>'
    )


def homepage_rain_stamp(cache):
    outlook = cache.get("sg_outlook") or {}
    return (outlook.get("data") or {}).get("timestamp") or outlook.get("fetched_at")


def homepage_rain_markup(cache, forecast_html):
    """Chip sits inside the homepage rain block so each weather run rewrites it."""
    return freshness_chip(homepage_rain_stamp(cache), "https://www.weather.gov.sg/") + forecast_html


def primary_nav(current):
    def item(href, label, key):
        current_attr = ' aria-current="page"' if current == key else ""
        return f'<a href="{href}"{current_attr}>{label}</a>'

    visit = ' aria-current="true"' if current in {"visit", "currency", "gst", "sgac"} else ""
    travel = ' aria-current="true"' if current in {"travel", "woodlands", "tuas"} else ""
    weather = ' aria-current="true"' if current in {"rain", "rain-sg", "rain-my", "haze", "haze-my"} else ""
    housing = ' aria-current="true"' if current in {"housing", "bto", "housing-calc", "housing-qa"} else ""
    petrol = ' aria-current="true"' if current in {"petrol", "petrol-calc"} else ""
    coe = ' aria-current="true"' if current in {"coe", "coe-calc"} else ""
    parking = ' aria-current="true"' if current in {"parking", "speed-cameras"} else ""
    more = ' aria-current="true"' if current in {"guides", "news", "4d", "toto", "about", "contact"} else ""
    return (
        '<nav class="primary-nav" aria-label="Primary">'
        f'<details class="nav-menu"><summary aria-expanded="false"{visit}>Visit SG</summary><div class="nav-panel">'
        f'{item("/visit-singapore.html", "Visit Singapore Guide", "visit")}'
        f'{item("/sgd-currency-converter.html", "SGD Currency Converter", "currency")}'
        f'{item("/singapore-gst-refund-calculator.html", "GST Refund Calculator", "gst")}'
        f'{item("/guides/sg-arrival-card-entry-guide.html", "SG Arrival Card Guide", "sgac")}'
        "</div></details>"
        f'<details class="nav-menu"><summary aria-expanded="false"{travel}>Checkpoints</summary><div class="nav-panel">'
        f'{item("/travel.html", "SG–JB Checkpoints Hub", "travel")}'
        f'{item("/woodlands-checkpoint.html", "Woodlands Checkpoint", "woodlands")}'
        f'{item("/tuas-checkpoint.html", "Tuas Checkpoint", "tuas")}'
        f'{item("/guides/woodlands-vs-tuas-checkpoint.html", "Woodlands vs Tuas", "woodlands-vs-tuas")}'
        f'{item("/guides/jb-causeway-vep-autopass-tng-checklist.html", "VEP &amp; TnG Checklist", "vep-checklist")}'
        "</div></details>"
        f'<details class="nav-menu"><summary aria-expanded="false"{weather}>Weather</summary><div class="nav-panel">'
        f'{item("/weather/", "Rain Radar &amp; Outlook", "rain")}'
        f'{item("/singapore/rain-forecast/", "SG Rain Forecast", "rain-sg")}'
        f'{item("/malaysia/rain-forecast/", "MY Rain Forecast", "rain-my")}'
        f'{item("/singapore/haze/", "SG Haze &amp; PSI", "haze")}'
        f'{item("/malaysia/haze/", "MY Haze &amp; API", "haze-my")}'
        "</div></details>"
        f'<details class="nav-menu"><summary aria-expanded="false"{housing}>Housing</summary><div class="nav-panel">'
        f'{item("/housing.html", "Housing Hub (BTO &amp; Resale)", "housing")}'
        f'{item("/bto-launches.html", "Upcoming BTO Launches", "bto")}'
        f'{item("/bto-mortgage-calculator.html", "Mortgage &amp; MSR Calc", "housing-calc")}'
        f'{item("/guides/feb-2027-bto-hfe-letter-deadline.html", "BTO &amp; HFE Deadline Guide", "hfe-guide")}'
        "</div></details>"
        f'<details class="nav-menu"><summary aria-expanded="false"{petrol}>Petrol</summary><div class="nav-panel">'
        f'{item("/singapore-petrol-prices.html", "Live Petrol Prices", "petrol")}'
        f'{item("/petrol-discount-calculator.html", "Petrol Card Calculator", "petrol-calc")}'
        f'{item("/guides/best-credit-cards-for-petrol-singapore.html", "Best Petrol Credit Cards", "petrol-cards")}'
        f'{item("/guides/singapore-jb-three-quarter-tank-rule-petrol-guide.html", "3/4-Tank Rule Guide", "tank-rule")}'
        "</div></details>"
        f'<details class="nav-menu"><summary aria-expanded="false"{coe}>COE</summary><div class="nav-panel">'
        f'{item("/latest-coe-prices.html", "Latest COE Prices", "coe")}'
        f'{item("/coe-calculator.html", "COE &amp; Loan Calculator", "coe-calc")}'
        f'{item("/guides/when-is-next-coe-bidding.html", "Next COE Bidding Dates", "coe-dates")}'
        f'{item("/guides/what-is-coe-pqp.html", "What Is COE PQP?", "coe-pqp")}'
        "</div></details>"
        f'<details class="nav-menu"><summary aria-expanded="false"{parking}>Parking</summary><div class="nav-panel">'
        f'{item("/parking.html", "SG Parking Finder", "parking")}'
        f'{item("/speed-cameras.html", "SPF Speed Camera Map", "speed-cameras")}'
        f'{item("/guides/how-to-check-erp-rates-singapore.html", "ERP Rates Guide", "erp-guide")}'
        "</div></details>"
        f'<details class="nav-menu nav-more"><summary aria-expanded="false"{more}>More</summary><div class="nav-panel">'
        f'{item("/guides/", "All Guides", "guides")}'
        f'{item("/news.html", "Singapore News", "news")}'
        f'{item("/4d-results.html", "4D Results", "4d")}{item("/toto-results.html", "TOTO Results", "toto")}'
        f'{item("/about.html", "About", "about")}{item("/contact.html", "Contact", "contact")}'
        "</div></details></nav>"
    )


def esc(value):
    return html.escape(str(value if value is not None else "Unavailable"), quote=True)


TAB_ICONS = {
    "home": '<path d="m3 9 9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><polyline points="9 22 9 12 15 12 15 22"/>',
    "travel": '<path d="M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3l-2.5-3z"/><circle cx="12" cy="13" r="3"/>',
    "parking": '<rect width="18" height="18" x="3" y="3" rx="3"/><path d="M9 17V7h4a3 3 0 0 1 0 6H9"/>',
    "weather": '<path d="M4 14.899A7 7 0 1 1 15.71 8h1.79a4.5 4.5 0 0 1 2.5 8.242"/><path d="M16 14v6"/><path d="M8 14v6"/><path d="M12 16v6"/>',
    "more": '<line x1="4" x2="20" y1="6" y2="6"/><line x1="4" x2="20" y1="12" y2="12"/><line x1="4" x2="20" y1="18" y2="18"/>',
}


def mobile_tabbar(current):
    """Fixed bottom tab bar shared across all pages (<=700px only)."""
    groups = {
        "home": {"home"},
        "travel": {"travel", "woodlands", "tuas"},
        "parking": {"parking", "speed-cameras"},
        "weather": {"rain", "rain-sg", "rain-my", "haze", "haze-my"},
    }
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" '
           'fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
           'stroke-linejoin="round" aria-hidden="true">{}</svg>')

    def tab(href, label, key):
        cur = ' aria-current="page"' if current in groups[key] else ""
        return f'<a class="tabbar-item" href="{href}"{cur}>{svg.format(TAB_ICONS[key])}<span>{label}</span></a>'

    more_cur = ' aria-current="page"' if not any(current in vals for vals in groups.values()) else ""
    links = (
        '<a href="/visit-singapore.html">Visit Singapore</a>'
        '<a href="/singapore-petrol-prices.html">Petrol prices</a>'
        '<a href="/latest-coe-prices.html">COE prices</a>'
        '<a href="/housing.html">Housing &amp; BTO</a>'
        '<a href="/singapore-fixed-deposit-rates.html">Fixed Deposits</a>'
        '<a href="/speed-cameras.html">Speed Cameras</a>'
        '<a href="/guides/">All Guides</a>'
        '<a href="/news.html">SG News</a>'
        '<a href="/4d-results.html">4D results</a>'
        '<a href="/toto-results.html">TOTO results</a>'
        '<a href="/sgd-currency-converter.html">SGD Converter</a>'
        '<a href="/singapore-gst-refund-calculator.html">GST Refund</a>'
        '<a href="/about.html">About</a>'
        '<a href="/contact.html">Contact</a>'
    )
    return (
        '<nav class="mobile-tabbar" aria-label="Mobile quick navigation">'
        + tab("/", "Home", "home")
        + tab("/travel.html", "Travel", "travel")
        + tab("/parking.html", "Parking", "parking")
        + tab("/weather/", "Weather", "weather")
        + f'<details class="tabbar-more"><summary class="tabbar-item"{more_cur}>{svg.format(TAB_ICONS["more"])}<span>More</span></summary>'
          '<div class="tabbar-sheet" id="tabbar-more-sheet"><p class="tabbar-sheet-title">More on SG Alerts</p>'
          f'<div class="tabbar-sheet-links">{links}</div></div></details></nav>'
    )


def parse(value):
    if not isinstance(value, str):
        raise ValueError("Missing timestamp")
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def time(value):
    try:
        return parse(value).astimezone(SGT).strftime("%d %b %Y, %I:%M %p UTC+08")
    except (ValueError, TypeError, AttributeError):
        return "Unavailable"


def freshness(feed, stamp=None, end=None, hours=3, metric=None):
    stamp = stamp or feed.get("fetched_at")
    try:
        stale = not feed.get("ok") or NOW - parse(stamp) > timedelta(hours=hours) or (end and NOW > parse(end)) or parse(stamp) > NOW + timedelta(minutes=15)
    except (ValueError, TypeError, AttributeError):
        stale = True
    marker = f' data-air-status="{metric}"' if metric else ""
    return f'<p class="feed-status {"is-stale" if stale else ""}"{marker} data-freshness data-ok="{str(bool(feed.get("ok"))).lower()}" data-stamp="{esc(stamp or "")}" data-end="{esc(end or "")}" data-hours="{hours}">{"Older or unavailable data — check the official source." if stale else "Latest cached official data"}</p>'


def condition(value):
    raw = str(value or "Unavailable")
    translations = {"tiada hujan": "No rain", "hujan": "Rain", "berjerebu": "Hazy", "ribut petir": "Thunderstorms"}
    text = raw.lower()
    if text in translations:
        return translations[text]
    for key, label in [("ribut petir", "Thunderstorms"), ("hujan", "Rain")]:
        if text.startswith(key):
            suffix = text[len(key):].strip()
            tail = {"di beberapa tempat": "scattered", "di satu dua tempat": "isolated", "di satu dua tempat di kawasan pantai": "isolated, coastal areas", "di satu dua tempat di kawasan pedalaman": "isolated, inland areas", "di beberapa tempat di kawasan pedalaman": "scattered, inland areas"}.get(suffix)
            if tail:
                return f"{label} ({tail})"
    return raw


def weather_tile(row):
    return f'''<article class="weather-tile"><h3>{esc(row['date'])}</h3><p><strong>{esc(condition(row.get('summary_forecast')))}</strong></p>
      <dl class="weather-periods"><dt>Morning</dt><dd>{esc(condition(row.get('morning_forecast')))}</dd><dt>Afternoon</dt><dd>{esc(condition(row.get('afternoon_forecast')))}</dd><dt>Night</dt><dd>{esc(condition(row.get('night_forecast')))}</dd></dl>
      <p>{esc(row.get('min_temp'))}–{esc(row.get('max_temp'))} °C</p></article>'''


def category(value):
    if not isinstance(value, (int, float)) or value < 0:
        return "Unavailable", "neutral"
    for ceiling, label, tone in [(50, "Good", "good"), (100, "Moderate", "moderate"), (200, "Unhealthy", "unhealthy"), (300, "Very unhealthy", "unhealthy")]:
        if value <= ceiling:
            return label, tone
    return "Hazardous", "unhealthy"


def render_content(country, kind, cache):
    if country == "singapore" and kind == "rain-forecast":
        feed = cache.get("sg_rain", {})
        data = feed.get("data", {})
        period = data.get("valid_period", {})
        rows = data.get("forecasts", [])
        wet = [r for r in rows if any(k in str(r.get("forecast", "")).lower() for k in ("rain", "shower", "thundery"))]
        dry_n = len(rows) - len(wet)
        summary_pill = (
            f'<div class="home-bento-cp-row" style="margin:10px 0 12px;">'
            f'<strong>1-Glance Summary</strong>'
            f'<span><span class="ai-status-pill {"is-medium" if wet else "is-low"}">'
            f'{"Rain in " + str(len(wet)) + " areas" if wet else "No rain forecast"}'
            f'</span> <span class="home-bento-meta">· {dry_n} dry/cloudy areas</span></span></div>'
        )
        controls = '<label class="weather-filter">Singapore area <select data-area-filter><option value="">All areas</option>' + ''.join(f'<option>{esc(r["area"])}</option>' for r in rows) + '</select></label>'
        content = freshness(feed, data.get("timestamp"), period.get("end")) + summary_pill + f'<p>Forecast valid: <strong>{time(period.get("start"))} to {time(period.get("end"))}</strong></p>'
        content += controls
        if wet:
            content += '<div class="weather-grid" style="margin-bottom:14px;">' + ''.join(f'<article class="weather-tile" data-area="{esc(r["area"])}"><h3>{esc(r["area"])}</h3><p class="weather-condition">{esc(r["forecast"])}</p></article>' for r in wet[:8]) + '</div>'
        content += f'<details class="sga-feature-drawer" data-filter-drawer><summary><strong>All {len(rows)} Singapore areas</strong><span class="sga-feature-drawer-pill">View all</span></summary><div class="sga-feature-drawer-body"><div class="weather-grid">' + ''.join(f'<article class="weather-tile" data-area="{esc(r["area"])}"><h3>{esc(r["area"])}</h3><p class="weather-condition">{esc(r["forecast"])}</p></article>' for r in rows) + '</div></div></details>'
        return content, "https://www.weather.gov.sg/", "Meteorological Service Singapore / data.gov.sg", "The two-hour forecast describes expected weather by area. It is a forecast, not a measurement of rain already fallen or an exact rain-start time. Check the validity window before planning your journey."
    if country == "malaysia" and kind == "rain-forecast":
        feed = cache.get("my_rain", {})
        rows = feed.get("data", [])
        places = {r["location"]["location_id"]: r["location"]["location_name"] for r in rows}
        default = next((k for k, v in places.items() if v == "Johor Bahru"), next(iter(places), ""))
        selected = sorted([r for r in rows if r["location"]["location_id"] == default], key=lambda r: r["date"])
        end = max((r["date"] for r in rows), default=NOW.date().isoformat()) + "T23:59:59+08:00"
        content = freshness(feed, end=end, hours=36) + f'<p>Retrieved: {time(feed.get("fetched_at"))}. Official general forecast updates daily.</p>'
        content += '<label class="weather-filter">Malaysia location <select id="malaysia-location">' + ''.join(f'<option value="{esc(k)}" {"selected" if k == default else ""}>{esc(v)} ({esc(k[:2])})</option>' for k, v in sorted(places.items(), key=lambda x: (x[1], x[0]))) + '</select></label>'
        content += '<p>Location types: St = state, Ds = district, Tn = town, Dv = division, Rc = recreation centre.</p>'
        content += f'<h2 id="forecast-location">{esc(places.get(default, "Forecast unavailable"))}</h2><div id="malaysia-forecast" class="weather-grid" aria-live="polite">' + ''.join(weather_tile(r) for r in selected) + '</div>'
        content += '<noscript><p>Johor Bahru is shown by default. Enable JavaScript to select another location, or visit MET Malaysia.</p></noscript>'
        warnings = cache.get("my_warnings", {})
        active = []
        for row in warnings.get("data", []):
            try:
                end_time = parse(row["valid_to"])
                start_time = parse(row["valid_from"])
                if start_time.tzinfo is None:
                    start_time = start_time.replace(tzinfo=SGT)
                if end_time.tzinfo is None:
                    end_time = end_time.replace(tzinfo=SGT)
                if start_time <= NOW <= end_time:
                    active.append(row)
            except (KeyError, ValueError, TypeError):
                continue
        content += '<section class="weather-warnings"><h2>Malaysia weather warnings</h2><p>Warnings below cover Malaysia; check the affected locations in each notice.</p>' + freshness(warnings, hours=3)
        for row in active:
            content += f'<article class="weather-tile" data-warning-end="{esc(row["valid_to"])}"><h3>{esc(row.get("heading_en") or row.get("heading_bm"))}</h3><p>{esc(row.get("text_en") or row.get("text_bm"))}</p><p>{esc(row.get("instruction_en") or row.get("instruction_bm") or "See MET Malaysia for details.")}</p><p>Valid until {esc(row["valid_to"])} Malaysia time</p></article>'
        if not active:
            content += '<p>No currently valid warnings were found in this cached feed. Check MET Malaysia for the latest notices.</p>'
        content += '</section>'
        return content, "https://www.met.gov.my/", "MET Malaysia / data.gov.my", "This seven-day general forecast uses morning, afternoon and night periods. It does not offer the same two-hour detail as Singapore. Conditions are translated from the official Malay descriptions; unrecognised descriptions remain in Malay. A forecast of no rain is not a guarantee of dry conditions."
    if country == "singapore":
        feed = cache.get("sg_psi", {})
        pmfeed = cache.get("sg_pm25", {})
        data = feed.get("data", {})
        pm = pmfeed.get("data", {})
        psi = data.get("readings", {}).get("psi_twenty_four_hourly", {})
        fine = pm.get("readings", {}).get("pm25_one_hourly", {})
        content = '<p>24-hour PSI</p>' + freshness(feed, data.get("timestamp"), metric="psi") + f'<p id="psi-reported" data-air-reported="psi">PSI reported: <span data-air-reported-time>{time(data.get("timestamp"))}</span></p>'
        content += '<p>One-hour PM2.5</p>' + freshness(pmfeed, pm.get("timestamp"), metric="pm25") + f'<p id="pm25-reported" data-air-reported="pm25">PM2.5 reported: <span data-air-reported-time>{time(pm.get("timestamp"))}</span></p><div class="weather-grid" data-air-readings>'
        for region in ["north", "south", "east", "west", "central"]:
            label, tone = category(psi.get(region))
            content += f'<article class="weather-tile" data-air-region="{region}"><h3>{region.title()}</h3><p class="air-reading"><span data-air-psi-value>{esc(psi.get(region))}</span> <small>24-hour PSI</small></p><span class="air-category {tone}" data-air-category>{label}</span><p>One-hour PM2.5: <strong data-air-pm25-value>{esc(fine.get(region))}</strong> µg/m³</p></article>'
        content += '</div>'
        return content, "https://www.haze.gov.sg/", "NEA / data.gov.sg", "The 24-hour Pollutant Standards Index (PSI) and one-hour PM2.5 concentration have different averaging periods and units. PM2.5 is shown in micrograms per cubic metre, not as an index. Air-quality readings alone do not establish the cause of pollution. See NEA for current advisories."
    feed = cache.get("my_haze", {})
    rows = feed.get("data", [])
    good_n = sum(1 for r in rows if category(r.get("api"))[1] == "good")
    mod_n = sum(1 for r in rows if category(r.get("api"))[1] == "moderate")
    bad_n = sum(1 for r in rows if category(r.get("api"))[1] == "unhealthy")
    summary_pill = (
        f'<div class="home-bento-cp-row" style="margin:10px 0 12px;">'
        f'<strong>1-Glance Summary</strong>'
        f'<span><span class="ai-status-pill {"is-heavy" if bad_n else ("is-medium" if mod_n else "is-low")}">'
        f'{good_n} Good · {mod_n} Moderate{(" · " + str(bad_n) + " Unhealthy") if bad_n else ""}'
        f'</span></span></div>'
    )
    content = summary_pill + '<label class="weather-filter">State / territory <select data-state-filter><option value="">All states</option>' + ''.join(f'<option>{esc(s)}</option>' for s in sorted({r["state"] for r in rows})) + '</select></label>'
    tiles = []
    for row in rows:
        _, tone = category(row.get("api"))
        label = row.get("category") if row.get("api") is not None else "Unavailable"
        tiles.append(f'<article class="weather-tile" data-state="{esc(row["state"])}"><h3>{esc(row["location"])}</h3><p class="air-reading">{esc(row.get("api"))} <small>API / IPU</small></p><span class="air-category {tone}">{esc(label)}</span><p>Dominant pollutant: {esc(row.get("dominant"))}</p><p>Reported: {time(row.get("reported_at"))}</p>{freshness(feed, row.get("reported_at"))}</article>')
    content += f'<details class="sga-feature-drawer" data-filter-drawer><summary><strong>All {len(rows)} Malaysia monitoring stations</strong><span class="sga-feature-drawer-pill">View all</span></summary><div class="sga-feature-drawer-body"><div class="weather-grid">' + ''.join(tiles) + '</div></div></details>'
    return content, "https://eqms.doe.gov.my/APIMS/main", "Department of Environment Malaysia / APIMS", "Malaysia reports the Air Pollutant Index (API), also called Indeks Pencemaran Udara (IPU), by monitoring station. Select a state to find nearby stations. The displayed category comes from DOE. API / IPU and Singapore PSI are different national indices; compare their labels and reporting periods rather than treating the values as interchangeable. These are reported readings, not a haze forecast."


def main():
    cache = json.loads((ROOT / "data/weather.json").read_text(encoding="utf-8"))
    layout = runpy.run_path(str(ROOT / "scripts/weather_layout.py"))
    combined = layout["render_combined"](cache)
    home_rain = layout["render_combined"](cache, compact=True)
    home_psi = layout["homepage_psi"](cache)
    air_panel = runpy.run_path(str(ROOT / "scripts/air_quality_layout.py"))["render_air_quality"](cache)
    cards = []
    for country, kind, title, desc, key in PAGES:
        path = f"/{country}/{kind}/"
        content, source, source_name, explanation = render_content(country, kind, cache)
        doc_title, meta_desc = title, desc
        forecast_heading = "Rain radar & outlook"
        guide_links = ""
        if kind == "rain-forecast":
            forecast_heading = "Singapore area rain forecast" if country == "singapore" else "Malaysia area rain forecast"
            content = runpy.run_path(str(ROOT / "scripts/weather_layout.py"))["render_combined"](cache, forecast_heading)
            explanation = "Explore Singapore and Malaysia together using observed rain radar, Singapore's official five-region forecast periods, and Malaysia location forecasts. Choose an individual Singapore area for the two-hour forecast. Radar playback shows recent observations; it does not predict exact rain arrival times."
            if country == "singapore":
                meta_desc = "Two-hour Singapore rain forecasts by area, with official validity times. Check before you head out on SG Alerts."
                guide_links = '<a class="detail-link" href="/weather/">Open full rain radar</a><a class="detail-link" href="/singapore/haze/">Air quality / PSI</a><a class="detail-link" href="/guides/northeast-monsoon-singapore-flash-floods.html">Northeast monsoon and flash floods</a>'
            else:
                meta_desc = "Malaysia rain forecasts by location, including Johor Bahru morning, afternoon and night outlooks on SG Alerts."
                guide_links = '<a class="detail-link" href="/weather/">Singapore–Johor rain radar</a><a class="detail-link" href="/woodlands-checkpoint.html">Woodlands cameras before you cross</a><a class="detail-link" href="/guides/causeway-year-end-school-holidays.html">Holiday Causeway planning</a>'
        elif country == "singapore" and kind == "haze":
            doc_title = "Singapore PSI Now & Haze"
            meta_desc = "Check Singapore regional 24-hour PSI and 1-hour PM2.5 readings with update times and air-quality categories."
            guide_links = '<a class="detail-link" href="/guides/singapore-psi-haze-what-to-do.html">What PSI bands mean and what to do</a><a class="detail-link" href="/weather/">Rain radar</a><a class="detail-link" href="/malaysia/haze/">Malaysia air quality</a>'
        related = ''.join(f'<a class="detail-link" href="/{c}/{k}/" {"aria-current=page" if (c,k)==(country,kind) else ""}>{esc(t)}</a>' for c,k,t,_,_ in PAGES)
        if kind == "rain-forecast":
            related = '<a class="detail-link" href="/weather/">Combined rain radar &amp; forecast</a><a class="detail-link" href="/#haze">Haze &amp; air quality</a>'
            nav_current = "rain"
            chip_source = "https://www.weather.gov.sg/"
            outlook = cache.get("sg_outlook") or {}
            chip_stamp = (outlook.get("data") or {}).get("timestamp") or outlook.get("fetched_at")
            head_extra = '<link rel="preload" as="image" href="/assets/rain-map-poster.webp" fetchpriority="high"><link rel="preconnect" href="https://tile.openstreetmap.org" crossorigin>'
        elif country == "singapore":
            nav_current = "haze"
            chip_source = "https://www.haze.gov.sg/"
            psi = cache.get("sg_psi") or {}
            chip_stamp = (psi.get("data") or {}).get("timestamp") or psi.get("fetched_at")
            head_extra = ""
            content = '<div data-air-content data-air-live>' + content + '</div><button class="button button-secondary" type="button" data-refresh-air>↻ Refresh live air quality</button><p data-air-feedback class="refresh-feedback" role="status">Saved readings shown; checking live NEA readings…</p>'
        else:
            nav_current = "haze-my"
            chip_source = "https://eqms.doe.gov.my/APIMS/main"
            haze = cache.get("my_haze") or {}
            rows = haze.get("data") if isinstance(haze.get("data"), list) else []
            chip_stamp = min((row.get("reported_at") for row in rows if isinstance(row, dict) and row.get("reported_at")), default=None) or haze.get("fetched_at")
            head_extra = ""
            content = '<div data-air-content>' + content + '</div><button class="button button-secondary" type="button" data-refresh-air>↻ Refresh saved readings</button><p data-air-feedback class="refresh-feedback" role="status">Saved readings update on the 15-minute schedule.</p>'
        chip = freshness_chip(chip_stamp, chip_source)
        nav = primary_nav(nav_current)
        schema = {"@context": "https://schema.org", "@type": "WebPage", "name": title, "description": meta_desc, "url": "https://sgalerts.com" + path, "isPartOf": {"@type": "WebSite", "name": "SG Alerts", "url": "https://sgalerts.com/"}}
        document = f'''<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{esc(doc_title)} | SG Alerts</title><meta name="description" content="{esc(meta_desc)}"><link rel="canonical" href="https://sgalerts.com{path}">
<meta property="og:title" content="{esc(doc_title)} | SG Alerts"><meta property="og:description" content="{esc(meta_desc)}"><meta property="og:url" content="https://sgalerts.com{path}"><meta property="og:type" content="website"><meta property="og:image" content="https://sgalerts.com/assets/og-share.png"><meta name="twitter:card" content="summary_large_image"><meta name="twitter:title" content="{esc(doc_title)} | SG Alerts"><meta name="twitter:description" content="{esc(meta_desc)}"><meta name="twitter:image" content="https://sgalerts.com/assets/og-share.png">
<link rel="icon" href="/favicon.ico"><link rel="apple-touch-icon" href="/apple-touch-icon.png"><meta name="theme-color" content="#0c2554" media="(prefers-color-scheme: light)"><meta name="theme-color" content="#0b1220" media="(prefers-color-scheme: dark)"><link rel="manifest" href="/site.webmanifest">{head_extra}{THEME_INIT}<link rel="stylesheet" href="/style.css?v=49"><script async src="https://www.googletagmanager.com/gtag/js?id=G-FXKD1E3N5Z"></script><script src="/analytics.js"></script><script src="/theme.js?v=7" defer></script>
<script type="application/ld+json">{json.dumps(schema).replace('<', chr(92)+'u003c')}</script><script src="/weather.js?v=5" defer></script><script src="/script.js?v=14" defer></script></head>
<body><a class="skip-link" href="#main-content">Skip to content</a><header class="site-header"><div class="header-inner"><a class="brand" href="/" aria-label="SG Alerts home"><span class="brand-mark"><img src="/assets/logo-96.webp" alt="" width="48" height="48"></span><span><strong>SG Alerts</strong><small>Singapore daily utility dashboard</small></span></a>{nav}{THEME_CONTROL}</div></header>
<main id="main-content" class="content-page weather-page"><nav class="breadcrumbs" aria-label="Breadcrumb"><a href="/">SG Alerts</a> / {esc(title)}</nav><section class="page-hero"><div><p class="eyebrow">{country.title()} · Official data</p><h1>{esc(title)}</h1><p>{esc(desc)}</p></div></section>
<nav class="weather-tabs" aria-label="Weather pages">{related}</nav><section class="surface-card specialist-data-card">{chip}{"" if kind == "rain-forecast" else "<h2>Air-quality readings</h2>"}{content}<p class="note">Source: <a href="{source}" target="_blank" rel="noopener noreferrer">{source_name}</a>. Scheduled refresh every 15 minutes; upstream publication and GitHub scheduling can be delayed.</p></section>
<section class="surface-card seo-guide"><h2>Understanding {esc(title.lower())}</h2><p>{esc(explanation)}</p><details class="sga-collapse"><summary><h3>How current is this information?</h3></summary><p>Always check the forecast validity or reporting time. Older cached readings remain visible with a warning when a source is delayed or unavailable. Times use Singapore / Malaysia time (UTC+08).</p></details><details class="sga-collapse"><summary><h3>Where can I check official updates?</h3></summary><p>Visit <a href="{source}">{source_name}</a> for the latest official information and advisories.</p></details><div class="seo-related">{related}{guide_links}</div></section></main>
<footer class="site-footer"><div class="footer-inner"><div class="footer-brand"><img src="/assets/logo-96.webp" alt="" width="32" height="32" loading="lazy" decoding="async"><div><strong>SG Alerts&trade;</strong><span>&copy; 2026 SG Alerts&trade; &middot; Independent Singapore news &amp; utility platform. Trademarks &amp; data belong to their respective owners.</span></div></div><nav class="footer-links" aria-label="Footer links">
        <a href="/about.html">About</a>
        <a href="/contact.html">Contact</a>
        <a href="/privacy-policy.html">Privacy</a>
        <a href="/terms.html">Terms</a>
      </nav></div></footer>{mobile_tabbar(nav_current)}</body></html>'''
        target = ROOT / country / kind / "index.html"
        target.parent.mkdir(parents=True, exist_ok=True)
        if country == "singapore" and kind == "haze":
            document = document.replace(
                '<script src="/weather.js?v=5" defer></script>',
                '<script src="/weather.js?v=5" defer></script><script src="/air-live.js?v=1" defer></script>',
            )
            document = document.replace(
                "Scheduled refresh every 15 minutes; upstream publication and GitHub scheduling can be delayed.",
                "Live NEA readings refresh on each page view; the saved fallback updates when the scheduled workflow runs, which may be delayed.",
            )
        target.write_text(document + "\n", encoding="utf-8")
        if kind == "rain-forecast":
            document = document.replace('<script src="/weather.js?v=5" defer></script>', '<link rel="stylesheet" href="/assets/leaflet/leaflet.css" media="print" onload="this.media=\'all\'"><noscript><link rel="stylesheet" href="/assets/leaflet/leaflet.css"></noscript><script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js" defer></script><script src="/weather.js?v=5" defer></script><script src="/weather-dashboard.js?v=5" defer></script>')
            target.write_text(document + "\n", encoding="utf-8")
            if country == "singapore":
                hub = document.replace("https://sgalerts.com" + path, "https://sgalerts.com/weather/")
                hub = hub.replace("<title>Singapore Rain Forecast | SG Alerts</title>", "<title>Singapore Rain Radar Live | SG Alerts</title>")
                hub = hub.replace("Singapore Rain Forecast | SG Alerts", "Singapore Rain Radar Live | SG Alerts")
                hub = hub.replace(
                    "Two-hour Singapore rain forecasts by area, with official validity times. Check before you head out on SG Alerts.",
                    "Watch Singapore and Johor rain radar movement, then check timed regional forecasts. Live weather on SG Alerts.",
                )
                hub = hub.replace("<h1>Singapore Rain Forecast</h1>", "<h1>Singapore &amp; Malaysia Rain Radar and Forecast</h1>")
                hub = hub.replace(" / Singapore Rain Forecast</nav>", " / Singapore &amp; Malaysia Rain Radar and Forecast</nav>")
                hub = hub.replace("<h2>Singapore area rain forecast</h2>", "<h2>Rain radar &amp; outlook</h2>")
                hub = hub.replace("Singapore · Official data", "Singapore &amp; Malaysia · Official data")
                hub = hub.replace(
                    "<p>Two-hour weather forecasts across Singapore, with area conditions and official forecast validity times.</p>",
                    "<p>Watch recent rain movement, explore timed regional forecasts, and check Singapore and Malaysia weather together.</p>",
                )
                hub = hub.replace('"name": "Singapore Rain Forecast"', '"name": "Singapore & Malaysia Rain Radar and Forecast"')
                hub = hub.replace(
                    guide_links,
                    '<a class="detail-link" href="/singapore/haze/">Check PSI and haze</a><a class="detail-link" href="/guides/singapore-psi-haze-what-to-do.html">What to do when PSI rises</a><a class="detail-link" href="/singapore/rain-forecast/">Singapore area rain forecast</a><a class="detail-link" href="/malaysia/rain-forecast/">Johor &amp; Malaysia outlook</a><a class="detail-link" href="/guides/northeast-monsoon-singapore-flash-floods.html">Northeast monsoon and flash floods</a>',
                )
                hub_path = ROOT / "weather/index.html"
                hub_path.parent.mkdir(parents=True, exist_ok=True)
                hub_path.write_text(hub + "\n", encoding="utf-8")
        feed = cache.get(key, {})
        data = feed.get("data", {} if country == "singapore" else [])
        stamp, end, hours = None, None, 3
        summary = "Readings unavailable — check the official source."
        if key == "sg_rain":
            city = next((r for r in data.get("forecasts", []) if r["area"] == "City"), {})
            summary = "City: " + city.get("forecast", "Unavailable")
            stamp, end = data.get("timestamp"), data.get("valid_period", {}).get("end")
        elif key == "my_rain":
            row = next((r for r in data if r["location"]["location_name"] == "Johor Bahru" and r["date"] == NOW.date().isoformat()), {})
            summary = "Johor Bahru today: " + condition(row.get("summary_forecast"))
            hours = 36
        elif key == "sg_psi":
            values = list(data.get("readings", {}).get("psi_twenty_four_hourly", {}).values())
            if values:
                summary = f"Regional 24-hour PSI: {min(values)}–{max(values)}"
            stamp = data.get("timestamp")
        elif key == "my_haze":
            summary = f"{len(data)} monitoring stations across Malaysia"
            # Use the oldest station time so a summary never hides delayed stations.
            stamp = min((r["reported_at"] for r in data if r.get("reported_at")), default=None)
        status = freshness(feed, stamp, end, hours)
        cards.append((kind, f'<a class="weather-summary" href="{path}"><span class="eyebrow">{country.title()}</span><h3>{esc(title)}</h3><p><strong>{esc(summary)}</strong></p><p>{esc(desc)}</p>{status}<span class="detail-link">View {"forecast" if kind == "rain-forecast" else "air quality"} →</span></a>'))
    print("Rendered dedicated weather and air-quality pages.")


if __name__ == "__main__":
    main()
