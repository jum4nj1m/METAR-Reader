# METAR Reader

**Airport weather reports, in plain English.**

METARs are the standard weather reports issued by airports around the world. They're
precise, but they're written in a code meant for pilots:

```
METAR KHIO 041053Z AUTO 00000KT 10SM OVC050 05/05 A3011 RMK AO2 SLP198 T00500050
```

METAR Reader is a small Flask web app that turns that into something anyone can read.
Type an airport code and you get:

> **KHIO**, Portland/Hillsboro Airport, OR
> ### Overcast, 41°F, calm winds.
> Observed 41 minutes ago by an automated station.
>
> | | |
> |---|---|
> | Temperature | 41°F (5°C) |
> | Wind | Calm |
> | Visibility | 10 miles or more (excellent) |
> | Sky | Overcast at 5,000 ft |
> | Dew point | 41°F (5°C) |
> | Humidity | 100% |
> | Pressure | 30.11 inHg (1020 hPa) |
> | For pilots | **VFR**: Good flying conditions |

## Features

- **One-sentence summary**: sky, rain/snow/fog, temperature and wind, e.g.
  *"Overcast with light rain, 35°F, wind 12 mph from the south, gusting to 21 mph."*
- **Full details**: temperature in °F and °C, "feels like" (wind chill or heat index),
  wind with gusts and shifts, visibility, every cloud layer with its height, dew point,
  humidity, pressure and the pilots' flight category (VFR / MVFR / IFR / LIFR).
- **Works worldwide**: handles US reports (miles, inHg) and international ones (metres,
  hPa, `CAVOK`, `NOSIG`/`TEMPO`/`BECMG` forecasts).
- **Friendly input**: type `JFK` and it looks up `KJFK`. Upper or lower case both work.
- **Shareable links**: every lookup has its own URL, e.g. `/?airport=KHIO`.
- **JSON API**: `GET /api/metar/KHIO`.
- **Live data, no API key**: reports come from the
  [NOAA Aviation Weather Center](https://aviationweather.gov/data/api/).
- **No heavy dependencies**: the METAR decoder uses only the Python standard library.
  The page has no JavaScript framework and no build step, and it supports dark mode.

## Installation

You need **Python 3.10 or newer** and an internet connection.

```bash
# 1. Get the code
git clone https://github.com/<your-username>/METAR-Reader.git
cd METAR-Reader

# 2. Create and activate a virtual environment
python -m venv .venv
.venv\Scripts\activate        # Windows
source .venv/bin/activate     # macOS / Linux

# 3. Install the dependencies (Flask and requests)
pip install -r requirements.txt

# 4. Start the app
python app.py
```

Then open **http://127.0.0.1:5000** in your browser.

**Windows shortcut:** double-click `start.bat`. On the first run it creates the virtual
environment and installs the dependencies, then it opens your browser and starts the app.

## Usage

1. Enter an airport code, either the 4-letter ICAO code (`KJFK`, `EGLL`, `RJTT`, `YSSY`)
   or a 3-letter US code (`JFK`, `LAX`, `SEA`).
2. Press **Get weather**.
3. Click **Show the original METAR** to see the raw report the summary came from.

Only airports with a weather station that reports METARs will return results. If the 3-letter
code belongs to an airport outside the US, use its 4-letter ICAO code instead.

### JSON API

```bash
curl http://127.0.0.1:5000/api/metar/KHIO
```

```json
{
  "code": "KHIO",
  "name": "Portland/Hillsboro Arpt, OR, US",
  "summary": "Overcast, 41°F, calm winds.",
  "details": {
    "Temperature": "41°F (5°C)",
    "Wind": "Calm",
    "Visibility": "10 miles or more (excellent)",
    "Sky": "Overcast at 5,000 ft"
  },
  "flight_category": "VFR",
  "observed": "Dec 04, 10:53 UTC",
  "raw": "METAR KHIO 041053Z AUTO 00000KT 10SM OVC050 05/05 A3011 RMK AO2 ..."
}
```

*(Response shortened.)* If the lookup fails, the API returns HTTP `404` with
`{"error": "..."}`.

## How it works

```
airport code ──▶ app.py ──▶ aviationweather.gov API ──▶ raw METAR
                                                            │
             web page / JSON ◀── plain English ◀── metar_decoder.py
```

`metar_decoder.py` splits the report into groups and decodes each one: wind (`18010G22KT`),
visibility (`1 1/2SM`, `9999`), weather (`-SHRA` → "light rain showers"), clouds (`BKN008`
→ "broken clouds at 800 ft"), temperature (`M10/M18`) and pressure (`A3011`, `Q1013`).
From these it works out humidity, wind chill or heat index, the cloud ceiling and the
flight category. Anything it doesn't recognise is listed on the page instead of being
silently dropped.

A note on wind: a METAR reports the direction the wind blows **from**, so "wind from the
south" means a southerly wind. Weather forecasts use the same convention.

## Project structure

```
METAR-Reader/
├── app.py                 # Flask routes and the call to aviationweather.gov
├── metar_decoder.py       # METAR → structured data → plain English
├── templates/index.html   # The web page
├── static/style.css       # Styles, including dark mode
├── tests/                 # pytest tests for the decoder and the routes
├── requirements.txt       # Runtime dependencies
├── requirements-dev.txt   # + pytest
├── start.bat              # One-click launcher for Windows
└── LICENSE                # MIT License
```

## Running the tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

The tests don't use the network: the weather API call is replaced with a fixed sample.

## Disclaimer

This app is for general interest only and is **not for flight planning or navigation**.
For aviation decisions, use official sources such as
[aviationweather.gov](https://aviationweather.gov/) or a certified briefing service.

Weather data courtesy of the NOAA / National Weather Service Aviation Weather Center.

## License

Released under the [MIT License](LICENSE).
