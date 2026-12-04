"""METAR Reader: type an airport code, get the current weather in plain English."""

from __future__ import annotations

import re
from datetime import datetime, timezone

import requests
from flask import Flask, jsonify, render_template, request

from metar_decoder import MetarError, decode

API_URL = "https://aviationweather.gov/api/data/metar"
CODE_RE = re.compile(r"^[A-Z0-9]{3,4}$")

FLIGHT_CATEGORY_TEXT = {
    "VFR": "Good flying conditions (VFR)",
    "MVFR": "Marginal flying conditions (MVFR)",
    "IFR": "Poor flying conditions; instruments required (IFR)",
    "LIFR": "Very poor flying conditions (LIFR)",
}

app = Flask(__name__)


class StationLookupError(Exception):
    """A user-facing problem looking up a station."""


def normalize_code(raw: str) -> str:
    """Upper-case the code; a 3-letter US code like 'JFK' becomes 'KJFK'."""
    code = raw.strip().upper()
    if not CODE_RE.match(code):
        raise StationLookupError("Please enter a 3- or 4-character airport code, like KJFK or EGLL.")
    if len(code) == 3 and code.isalpha():
        code = "K" + code
    return code


def fetch_metar(code: str) -> dict | None:
    """Return the latest observation for `code` from aviationweather.gov, or None if there isn't one."""
    try:
        resp = requests.get(
            API_URL,
            params={"ids": code, "format": "json"},
            headers={"User-Agent": "METAR-Reader/1.0"},
            timeout=10,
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
    return data[0] if data else None


def age_text(obs_time: int | None) -> str | None:
    if not obs_time:
        return None
    minutes = int((datetime.now(timezone.utc).timestamp() - obs_time) // 60)
    if minutes < 1:
        return "just now"
    if minutes < 60:
        return f"{minutes} minute{'s' if minutes != 1 else ''} ago"
    hours = minutes // 60
    return f"{hours} hour{'s' if hours != 1 else ''} ago"


def build_report(raw_code: str) -> dict:
    code = normalize_code(raw_code)
    obs = fetch_metar(code)
    if obs is None:
        hint = f" (we tried {code})" if code != raw_code.strip().upper() else ""
        raise StationLookupError(f"No current weather report found for “{raw_code.strip().upper()}”{hint}.")
    try:
        metar = decode(obs.get("rawOb", ""))
    except MetarError as exc:
        raise StationLookupError(f"Got a report for {code} but couldn't decode it.") from exc

    obs_time = obs.get("obsTime")
    observed = (
        datetime.fromtimestamp(obs_time, timezone.utc).strftime("%b %d, %H:%M UTC") if obs_time else None
    )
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
        "obs_time": obs_time,
        "automated": metar.automated,
        "raw": metar.raw,
        "unparsed": metar.unparsed,
    }


@app.get("/")
def index():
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
    try:
        report = build_report(code)
    except StationLookupError as exc:
        return jsonify({"error": str(exc)}), 404
    report["details"] = dict(report["details"])
    return jsonify(report)


if __name__ == "__main__":
    app.run(debug=True)
