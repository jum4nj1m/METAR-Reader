"""METAR Reader: a Flask web app that explains airport weather in plain English.

The user enters an airport code. The app fetches that airport's latest METAR
(a coded aviation weather report) from the aviationweather.gov API, decodes it
with :mod:`metar_decoder`, and shows a short summary such as
"Overcast, 41°F, calm winds." with a table of details underneath.

Routes:
    ``GET /``                 Search page; ``?airport=KHIO`` shows a report.
    ``GET /api/metar/<code>`` The same report as JSON.

Run locally with ``python app.py`` and open http://127.0.0.1:5000.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

import requests
from flask import Flask, jsonify, render_template, request

from metar_decoder import MetarError, decode

# --- Configuration ------------------------------------------------------------

#: Public METAR endpoint of the NOAA Aviation Weather Center. No API key is needed.
API_URL = "https://aviationweather.gov/api/data/metar"

#: Seconds to wait for the weather service before giving up.
REQUEST_TIMEOUT = 10

#: Airport codes are 3 (IATA-style) or 4 (ICAO) letters/digits.
CODE_RE = re.compile(r"^[A-Z0-9]{3,4}$")

#: Plain-English meaning of the pilots' flight categories.
FLIGHT_CATEGORY_TEXT = {
    "VFR": "Good flying conditions (VFR)",
    "MVFR": "Marginal flying conditions (MVFR)",
    "IFR": "Poor flying conditions; instruments required (IFR)",
    "LIFR": "Very poor flying conditions (LIFR)",
}

app = Flask(__name__)


class StationLookupError(Exception):
    """A problem looking up a station, worded so it can be shown to the user as-is."""


# --- Helpers ------------------------------------------------------------------


def normalize_code(raw: str) -> str:
    """Clean up an airport code typed by the user.

    Args:
        raw: The code as entered, e.g. ``" jfk "``.

    Returns:
        The upper-case ICAO code. A 3-letter code is treated as a US airport and
        gets a ``K`` prefix (``"JFK"`` becomes ``"KJFK"``), because most US users
        know the 3-letter code rather than the 4-letter ICAO one.

    Raises:
        StationLookupError: If the input isn't 3 or 4 letters/digits.
    """
    code = raw.strip().upper()
    if not CODE_RE.match(code):
        raise StationLookupError("Please enter a 3- or 4-character airport code, like KJFK or EGLL.")
    if len(code) == 3 and code.isalpha():
        code = "K" + code
    return code


def fetch_metar(code: str) -> dict[str, Any] | None:
    """Fetch the latest observation for one airport from aviationweather.gov.

    The JSON format is requested because, besides the raw METAR text
    (``rawOb``), it includes the airport's name and the observation time
    as a Unix timestamp (``obsTime``).

    Args:
        code: A normalised ICAO code such as ``"KHIO"``.

    Returns:
        The observation as a dict, or ``None`` if the airport has no current
        report (the API answers ``204 No Content`` for unknown codes).

    Raises:
        StationLookupError: If the service can't be reached or sends an
            unusable response.
    """
    try:
        resp = requests.get(
            API_URL,
            params={"ids": code, "format": "json"},
            headers={"User-Agent": "METAR-Reader/1.0"},
            timeout=REQUEST_TIMEOUT,
        )
    except requests.RequestException as exc:
        raise StationLookupError("Couldn't reach the aviation weather service. Please try again in a moment.") from exc

    if resp.status_code == 204 or not resp.content.strip():
        return None
    if resp.status_code != 200:
        raise StationLookupError(f"The aviation weather service returned an error ({resp.status_code}).")
    try:
        data = resp.json()
    except ValueError as exc:
        raise StationLookupError("The aviation weather service sent a response we couldn't read.") from exc

    # The API returns a list (it accepts several comma-separated IDs); we ask for one.
    return data[0] if data else None


def age_text(obs_time: int | None) -> str | None:
    """Describe how long ago an observation was made.

    Args:
        obs_time: Observation time as a Unix timestamp (seconds, UTC).

    Returns:
        Text such as ``"just now"``, ``"12 minutes ago"`` or ``"2 hours ago"``,
        or ``None`` if the time is unknown.
    """
    if not obs_time:
        return None
    minutes = int((datetime.now(timezone.utc).timestamp() - obs_time) // 60)
    if minutes < 1:
        return "just now"
    if minutes < 60:
        return f"{minutes} minute{'s' if minutes != 1 else ''} ago"
    hours = minutes // 60
    return f"{hours} hour{'s' if hours != 1 else ''} ago"


def build_report(raw_code: str) -> dict[str, Any]:
    """Look up an airport and turn its METAR into everything the page needs.

    Args:
        raw_code: The airport code as the user typed it.

    Returns:
        A dict with the station code and name, the one-line ``summary``,
        ``details`` as ``(label, value)`` pairs, the flight category, the
        observation time (UTC text, "ago" text and timestamp), the raw METAR,
        and any groups the decoder didn't recognise (``unparsed``).

    Raises:
        StationLookupError: For invalid codes, unknown airports, network
            problems, or a report that can't be decoded.
    """
    code = normalize_code(raw_code)
    obs = fetch_metar(code)
    if obs is None:
        # If we added a "K" prefix, say so: the user may have meant a non-US airport.
        typed = raw_code.strip().upper()
        hint = f" (we tried {code})" if code != typed else ""
        raise StationLookupError(f"No current weather report found for “{typed}”{hint}.")

    try:
        metar = decode(obs.get("rawOb", ""))
    except MetarError as exc:
        raise StationLookupError(f"Got a report for {code} but couldn't decode it.") from exc

    obs_time = obs.get("obsTime")
    observed = datetime.fromtimestamp(obs_time, timezone.utc).strftime("%b %d, %H:%M UTC") if obs_time else None

    # Prefer our own calculation; fall back to the API's value if we couldn't work it out.
    category = metar.flight_category or obs.get("fltCat")

    return {
        "code": metar.station or code,
        "name": obs.get("name"),
        "summary": metar.summary,
        "details": metar.details(),
        "flight_category": category,
        "flight_category_text": FLIGHT_CATEGORY_TEXT.get(category or ""),
        "observed": observed,
        "observed_ago": age_text(obs_time),
        "obs_time": obs_time,  # the page's script converts this to the visitor's local time
        "automated": metar.automated,
        "raw": metar.raw,
        "unparsed": metar.unparsed,
    }


# --- Routes -------------------------------------------------------------------


@app.get("/")
def index() -> str:
    """Render the search page, plus a report or an error if ``?airport=`` is given.

    The form uses GET so that every lookup has its own URL that can be
    bookmarked or shared, e.g. ``/?airport=KHIO``.
    """
    airport = request.args.get("airport", "").strip()
    report = error = None
    if airport:
        try:
            report = build_report(airport)
        except StationLookupError as exc:
            error = str(exc)
    return render_template("index.html", airport=airport, report=report, error=error)


@app.get("/api/metar/<code>")
def api_metar(code: str):
    """Return the decoded report for ``code`` as JSON.

    Responds with ``404`` and ``{"error": "..."}`` if the lookup fails.
    """
    try:
        report = build_report(code)
    except StationLookupError as exc:
        return jsonify({"error": str(exc)}), 404
    # JSON has no tuples: send the details as a {label: value} object instead.
    report["details"] = dict(report["details"])
    return jsonify(report)


if __name__ == "__main__":
    # Development server only, listening on 127.0.0.1:5000. Debug mode reloads on
    # code changes and shows tracebacks in the browser; never expose it publicly.
    app.run(debug=True)
