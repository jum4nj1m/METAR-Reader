"""Unit tests for app.py.

The aviationweather.gov API is never contacted: ``requests.get`` is replaced with a
mock that returns a canned response. Each test therefore runs the real code path
(HTTP response -> fetch_metar -> metar_decoder -> page/JSON) on a fixed METAR.

Expected values are worked out by hand from the METAR conventions:
1 kt = 1.15078 mph, °F = °C x 9/5 + 32, and wind direction is the 16-point
compass sector the wind blows *from* (each sector is 22.5° wide).
"""

from __future__ import annotations

import time
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import requests

import app as metar_app

# --- Test helpers ---------------------------------------------------------------

#: Fixed observation time matching the "041053Z" (4th, 10:53 UTC) in the sample METARs.
OBS_TIME = 1796381580


def observation(raw: str, name: str = "Test Field, XX, US", obs_time: int | None = OBS_TIME) -> dict[str, Any]:
    """Build one observation in the shape the API's ``format=json`` output uses."""
    return {"icaoId": raw.split()[1] if raw.startswith("METAR") else raw.split()[0],
            "rawOb": raw, "name": name, "obsTime": obs_time}  # fmt: skip


def api_response(status: int = 200, body: Any = None, content: bytes | None = None) -> MagicMock:
    """A stand-in for ``requests.Response``.

    Args:
        status: HTTP status code.
        body: What ``.json()`` returns. If it's an Exception, ``.json()`` raises it.
        content: Raw body bytes; defaults to non-empty when ``body`` is given.
    """
    resp = MagicMock(spec=requests.Response)
    resp.status_code = status
    resp.content = content if content is not None else (b"[...]" if body is not None else b"")
    if isinstance(body, Exception):
        resp.json.side_effect = body
    else:
        resp.json.return_value = body
    return resp


@pytest.fixture
def mock_get():
    """Replace ``requests.get`` inside app.py; the test sets ``return_value``/``side_effect``."""
    with patch.object(metar_app.requests, "get") as mocked:
        yield mocked


@pytest.fixture
def client():
    metar_app.app.config["TESTING"] = True
    return metar_app.app.test_client()


def serve(mock_get: MagicMock, raw: str, **kwargs: Any) -> None:
    """Make the mocked API return a single observation for ``raw``."""
    mock_get.return_value = api_response(body=[observation(raw, **kwargs)])


# --- Interpreting mock METAR readings ----------------------------------------------

# Each case: raw METAR, expected summary, expected detail rows (subset), flight category.
INTERPRETATION_CASES = [
    pytest.param(
        "METAR KHIO 041053Z AUTO 00000KT 10SM OVC050 05/05 A3011 RMK AO2 SLP198 T00500050 TSNO $",
        "Overcast, 41°F, calm winds.",
        {
            "Temperature": "41°F (5°C)",
            "Wind": "Calm",
            "Visibility": "10 miles or more (excellent)",
            "Sky": "Overcast at 5,000 ft",
            "Humidity": "100%",  # temperature == dew point
            "Pressure": "30.11 inHg (1020 hPa)",
        },
        "VFR",
        id="calm-overcast",
    ),
    pytest.param(
        # 180° = south; 10 kt = 11.5 mph -> 12; gust 22 kt = 25.3 mph -> 25; -3 °C dew point.
        "METAR KDEN 041853Z 18010G22KT 10SM FEW120 22/M03 A3001",
        "Mostly clear, 72°F, wind 12 mph from the south, gusting to 25 mph.",
        {
            "Temperature": "72°F (22°C)",
            "Wind": "Wind 12 mph from the south, gusting to 25 mph",
            "Sky": "A few clouds at 12,000 ft",
            "Dew point": "27°F (-3°C)",
        },
        "VFR",
        id="gusty-wind",
    ),
    pytest.param(
        # 210° = south-southwest, varying 180° (south) to 240° (west-southwest).
        "METAR KSEA 041853Z 21012KT 180V240 10SM CLR 12/08 A3002",
        "Clear, 54°F, wind 14 mph from the south-southwest.",
        {"Wind": "Wind 14 mph from the south-southwest (shifting between south and west-southwest)",
         "Sky": "Clear skies"},  # fmt: skip
        "VFR",
        id="variable-wind-direction",
    ),
    pytest.param(
        "METAR KSFO 041853Z VRB03KT 10SM SCT200 18/10 A3005",
        "Partly cloudy, 64°F, wind 3 mph, direction variable.",
        {"Wind": "Wind 3 mph, direction variable"},
        "VFR",
        id="variable-light-wind",
    ),
    pytest.param(
        # 160° = south-southeast; 8 kt = 9.2 mph; ceiling = lowest broken layer, 800 ft -> IFR.
        "METAR KPDX 041853Z 16008KT 1 1/2SM -RA BR BKN008 OVC015 10/09 A2985",
        "Overcast with light rain and mist, 50°F, wind 9 mph from the south-southeast.",
        {
            "Visibility": "1 ½ miles",
            "Sky": "Broken clouds at 800 ft; overcast at 1,500 ft",
            "Weather": "Light rain and mist",
        },
        "IFR",
        id="rain-and-mist-ifr",
    ),
    pytest.param(
        # 320° = northwest; 15 kt = 17.3 mph; -10 °C = 14 °F; ½ mile visibility -> LIFR.
        "METAR KMSP 041853Z 32015KT 1/2SM SN FZFG OVC004 M10/M12 A3045",
        "Overcast with snow and freezing fog, 14°F, wind 17 mph from the northwest.",
        {
            "Temperature": "14°F (-10°C)",
            "Feels like": "-3°F",  # NWS wind chill: 35.74 + 0.6215T - 35.75V^0.16 + 0.4275TV^0.16 = -2.5 (T=14, V=17.26)
            "Visibility": "½ mile",
            "Weather": "Snow and freezing fog",
        },
        "LIFR",
        id="snow-freezing-fog-wind-chill",
    ),
    pytest.param(
        # Metric: 9999 m = 10 km or more; Q1013 hPa = 29.91 inHg; 240° = west-southwest.
        "METAR EGLL 041850Z 24012KT 9999 FEW030 SCT045 11/07 Q1013 NOSIG",
        "Partly cloudy, 52°F, wind 14 mph from the west-southwest.",
        {
            "Visibility": "More than 6.2 miles",
            "Pressure": "29.91 inHg (1013 hPa)",
            "Outlook": "No significant change expected in the next 2 hours",
        },
        "VFR",
        id="international-metric",
    ),
    pytest.param(
        # TEMPO OVC002 is a forecast: it must not become a current cloud layer.
        "METAR EGLL 041120Z VRB02KT 2000 BR SCT002 OVC003 11/11 Q1036 TEMPO OVC002",
        "Overcast with mist, 52°F, wind 2 mph, direction variable.",
        {"Sky": "Scattered clouds at 200 ft; overcast at 300 ft",
         "Outlook": "Temporary changes expected in the next 2 hours"},  # fmt: skip
        "LIFR",  # ceiling 300 ft < 500 ft
        id="tempo-trend-ignored",
    ),
    pytest.param(
        # CAVOK = ceiling and visibility OK; 050° = northeast; 5 kt = 5.8 mph.
        "METAR LFPG 041830Z 05005KT CAVOK 08/02 Q1025",
        "Clear, 46°F, wind 6 mph from the northeast.",
        {"Visibility": "10 km (6 miles) or more", "Sky": "No clouds below 5,000 ft"},
        "VFR",
        id="cavok",
    ),
    pytest.param(
        # 38 °C / 20 °C dew point -> about 35% humidity -> heat index above the air temperature.
        "METAR KPHX 041853Z 00000KT 10SM CLR 38/20 A2990",
        "Clear, 100°F, calm winds.",
        {"Temperature": "100°F (38°C)", "Humidity": "35%", "Feels like": "106°F"},  # NWS Rothfusz heat index at 100.4 °F / 35.2% = 106.5
        "VFR",
        id="heat-index",
    ),
    pytest.param(
        # 090° = east; 10 kt = 11.5 mph -> 12; 27 °C = 80.6 °F -> 81.
        # 3 miles visibility is not below 3, ceiling 4,000 ft > 3,000, but visibility <= 5 -> MVFR.
        "METAR KMIA 041853Z 09010KT 3SM +TSRA SCT025CB BKN040 27/24 A2998",
        "Mostly cloudy with a thunderstorm and heavy rain, 81°F, wind 12 mph from the east.",
        {"Weather": "A thunderstorm and heavy rain", "Visibility": "3 miles"},
        "MVFR",
        id="thunderstorm",
    ),
    pytest.param(
        # No temperature group at all: the summary and details just leave it out.
        "METAR KXYZ 041853Z AUTO 27005KT 10SM CLR A3000",
        "Clear, wind 6 mph from the west.",
        {"Wind": "Wind 6 mph from the west"},
        "VFR",
        id="missing-temperature",
    ),
]


@pytest.mark.parametrize(("raw", "summary", "details", "category"), INTERPRETATION_CASES)
def test_metar_is_interpreted_correctly(client, mock_get, raw, summary, details, category):
    serve(mock_get, raw)

    data = client.get("/api/metar/KXYZ").get_json()

    assert data["summary"] == summary
    for label, value in details.items():
        assert data["details"].get(label) == value, f"detail row {label!r}"
    assert data["flight_category"] == category
    assert data["raw"] == raw
    assert data["unparsed"] == []


def test_missing_temperature_omits_temperature_rows(client, mock_get):
    serve(mock_get, "METAR KXYZ 041853Z AUTO 27005KT 10SM CLR A3000")
    details = client.get("/api/metar/KXYZ").get_json()["details"]
    assert not {"Temperature", "Dew point", "Humidity", "Feels like"} & details.keys()


def test_feels_like_hidden_when_close_to_air_temperature(client, mock_get):
    # 18 °C with a light wind: neither wind chill nor heat index applies.
    serve(mock_get, "METAR KSFO 041853Z VRB03KT 10SM SCT200 18/10 A3005")
    assert "Feels like" not in client.get("/api/metar/KSFO").get_json()["details"]


def test_unrecognised_groups_are_reported_not_hidden(client, mock_get):
    serve(mock_get, "METAR KXYZ 041853Z 27005KT 10SM CLR 15/05 A3000 ZZZZZ")
    assert client.get("/api/metar/KXYZ").get_json()["unparsed"] == ["ZZZZZ"]


def test_report_metadata(client, mock_get):
    serve(mock_get, INTERPRETATION_CASES[0].values[0], name="Portland/Hillsboro Arpt, OR, US")
    data = client.get("/api/metar/KHIO").get_json()
    assert data["code"] == "KHIO"
    assert data["name"] == "Portland/Hillsboro Arpt, OR, US"
    assert data["observed"] == "Dec 04, 10:53 UTC"
    assert data["obs_time"] == OBS_TIME
    assert data["automated"] is True
    assert data["flight_category_text"] == "Good flying conditions (VFR)"


# --- Talking to the weather API -------------------------------------------------


def test_request_sent_to_api(client, mock_get):
    serve(mock_get, INTERPRETATION_CASES[0].values[0])
    client.get("/api/metar/khio")

    mock_get.assert_called_once()
    args, kwargs = mock_get.call_args
    assert args[0] == metar_app.API_URL
    assert kwargs["params"] == {"ids": "KHIO", "format": "json"}
    assert kwargs["timeout"] == metar_app.REQUEST_TIMEOUT


@pytest.mark.parametrize(
    "response",
    [
        pytest.param(api_response(status=204), id="204-no-content"),
        pytest.param(api_response(body=[]), id="empty-list"),
    ],
)
def test_unknown_airport(client, mock_get, response):
    mock_get.return_value = response
    resp = client.get("/api/metar/ZZZZ")
    assert resp.status_code == 404
    assert resp.get_json()["error"] == "No current weather report found for “ZZZZ”."


def test_unknown_three_letter_code_mentions_k_prefix(client, mock_get):
    mock_get.return_value = api_response(status=204)
    error = client.get("/api/metar/LHR").get_json()["error"]
    assert error == "No current weather report found for “LHR” (we tried KLHR)."


@pytest.mark.parametrize(
    ("setup", "message"),
    [
        pytest.param(
            {"side_effect": requests.Timeout("timed out")},
            "Couldn't reach the aviation weather service",
            id="timeout",
        ),
        pytest.param(
            {"side_effect": requests.ConnectionError("no network")},
            "Couldn't reach the aviation weather service",
            id="no-connection",
        ),
        pytest.param(
            {"return_value": api_response(status=500, content=b"oops")},
            "returned an error (500)",
            id="server-error",
        ),
        pytest.param(
            {"return_value": api_response(body=ValueError("not JSON"))},
            "couldn't read",
            id="invalid-json",
        ),
        pytest.param(
            {"return_value": api_response(body=[observation("not a metar")])},
            "couldn't decode it",
            id="undecodable-metar",
        ),
    ],
)
def test_api_failures_become_friendly_errors(client, mock_get, setup, message):
    mock_get.configure_mock(**setup)
    resp = client.get("/api/metar/KHIO")
    assert resp.status_code == 404
    assert message in resp.get_json()["error"]


# --- Helpers ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("typed", "expected"),
    [("KHIO", "KHIO"), ("khio", "KHIO"), ("  egll ", "EGLL"), ("JFK", "KJFK"), ("jfk", "KJFK"), ("K1S5", "K1S5")],
)
def test_normalize_code(typed, expected):
    assert metar_app.normalize_code(typed) == expected


@pytest.mark.parametrize("typed", ["", "AB", "KJFKX", "K-FK", "K JF", "<script>"])
def test_normalize_code_rejects_invalid_input(typed):
    with pytest.raises(metar_app.StationLookupError, match="3- or 4-character airport code"):
        metar_app.normalize_code(typed)


@pytest.mark.parametrize(
    ("seconds_ago", "expected"),
    [(30, "just now"), (90, "1 minute ago"), (5 * 60 + 10, "5 minutes ago"),
     (60 * 60 + 10, "1 hour ago"), (2 * 60 * 60 + 30, "2 hours ago")],  # fmt: skip
)
def test_age_text(seconds_ago, expected):
    assert metar_app.age_text(int(time.time()) - seconds_ago) == expected


def test_age_text_unknown_time():
    assert metar_app.age_text(None) is None


# --- The web page -----------------------------------------------------------------


def test_home_page_without_search(client, mock_get):
    html = client.get("/").get_data(as_text=True)
    assert "METAR Reader" in html
    assert "Try" in html  # example airports
    mock_get.assert_not_called()


def test_page_shows_decoded_report(client, mock_get):
    serve(mock_get, INTERPRETATION_CASES[4].values[0], name="Portland Intl, OR, US")
    html = client.get("/?airport=pdx").get_data(as_text=True)

    assert "Overcast with light rain and mist, 50°F, wind 9 mph from the south-southeast." in html
    assert "Portland Intl, OR, US" in html
    assert 'class="cat cat-ifr"' in html
    assert "1 ½ miles" in html
    assert mock_get.call_args.kwargs["params"]["ids"] == "KPDX"


def test_page_shows_error_for_unknown_airport(client, mock_get):
    mock_get.return_value = api_response(status=204)
    html = client.get("/?airport=ZZZZ").get_data(as_text=True)
    assert 'class="error"' in html
    assert "No current weather report found" in html


def test_page_escapes_user_input(client, mock_get):
    html = client.get("/?airport=<script>alert(1)</script>").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html
    mock_get.assert_not_called()
