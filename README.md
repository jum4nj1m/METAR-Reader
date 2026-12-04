# METAR Reader

A small Flask web app: type an airport code and get the current weather in plain English.

> **KHIO** — *Overcast, 41°F, calm winds.*

METARs come live from [aviationweather.gov](https://aviationweather.gov/api/data/metar?ids=KHIO).
The app decodes the raw report itself (`metar_decoder.py`) into temperature, "feels like",
wind, visibility, sky, weather, dew point, humidity, pressure, and the pilots' flight category.

## Run it

```bash
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python app.py                     # http://127.0.0.1:5000
```

On Windows you can double-click `start.bat` instead.

## Using it

- Enter a 4-letter ICAO code (`KJFK`, `EGLL`, `RJTT`). A 3-letter US code such as `JFK` is
  turned into `KJFK` automatically.
- Lookups are bookmarkable: `http://127.0.0.1:5000/?airport=KHIO`.
- There's also a JSON endpoint: `GET /api/metar/KHIO`.

## Notes

- Wind is reported the meteorological way: "wind from the south" means it is *blowing from*
  the south, which is what the METAR encodes.
- Speeds are converted from knots to mph; temperatures are shown in °F with °C alongside.
- Any group the decoder doesn't recognise is listed under "Show the original METAR".
- Not for flight planning.

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```
