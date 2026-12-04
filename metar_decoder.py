"""Decode a raw METAR string into structured data and plain-English sentences.

Only the standard library is used, so the decoder can be tested without Flask
or a network connection.

Example:
    >>> report = decode("METAR KHIO 041053Z AUTO 00000KT 10SM OVC050 05/05 A3011 RMK AO2")
    >>> report.summary
    'Overcast, 41°F, calm winds.'
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

KT_TO_MPH = 1.15078
MPS_TO_MPH = 2.23694
KMH_TO_MPH = 0.621371
M_TO_MI = 1 / 1609.344

COMPASS = [
    "north", "north-northeast", "northeast", "east-northeast",
    "east", "east-southeast", "southeast", "south-southeast",
    "south", "south-southwest", "southwest", "west-southwest",
    "west", "west-northwest", "northwest", "north-northwest",
]  # fmt: skip

COVER = {
    "SKC": "clear skies",
    "CLR": "clear skies",
    "NSC": "no significant clouds",
    "NCD": "no clouds detected",
    "FEW": "a few clouds",
    "SCT": "scattered clouds",
    "BKN": "broken clouds",
    "OVC": "overcast",
    "VV": "sky obscured",
}
# Short phrase for the headline, keyed by the most significant layer.
SKY_HEADLINE = {
    "SKC": "Clear",
    "CLR": "Clear",
    "NSC": "Clear",
    "NCD": "Clear",
    "CAVOK": "Clear",
    "FEW": "Mostly clear",
    "SCT": "Partly cloudy",
    "BKN": "Mostly cloudy",
    "OVC": "Overcast",
    "VV": "Sky obscured",
}
COVER_RANK = {"SKC": 0, "CLR": 0, "NSC": 0, "NCD": 0, "FEW": 1, "SCT": 2, "BKN": 3, "OVC": 4, "VV": 5}
CLOUD_TYPE = {"CB": "thunderstorm clouds (cumulonimbus)", "TCU": "towering cumulus clouds"}

INTENSITY = {"-": "light", "+": "heavy"}
DESCRIPTOR = {
    "MI": "shallow",
    "PR": "partial",
    "BC": "patches of",
    "DR": "low drifting",
    "BL": "blowing",
    "SH": "showers",
    "TS": "thunderstorm",
    "FZ": "freezing",
}
PHENOMENON = {
    "DZ": "drizzle",
    "RA": "rain",
    "SN": "snow",
    "SG": "snow grains",
    "IC": "ice crystals",
    "PL": "ice pellets",
    "GR": "hail",
    "GS": "small hail",
    "UP": "unknown precipitation",
    "BR": "mist",
    "FG": "fog",
    "FU": "smoke",
    "VA": "volcanic ash",
    "DU": "widespread dust",
    "SA": "sand",
    "HZ": "haze",
    "PY": "spray",
    "PO": "dust whirls",
    "SQ": "squalls",
    "FC": "funnel cloud",
    "SS": "sandstorm",
    "DS": "duststorm",
}

TREND_TEXT = {
    "NOSIG": "No significant change expected in the next 2 hours",
    "TEMPO": "Temporary changes expected in the next 2 hours",
    "BECMG": "Conditions expected to change in the next 2 hours",
}

STATION_RE =re.compile(r"^[A-Z][A-Z0-9]{3}$")
TIME_RE = re.compile(r"^(\d{2})(\d{2})(\d{2})Z$")
WIND_RE = re.compile(r"^(\d{3}|VRB)(\d{2,3})(?:G(\d{2,3}))?(KT|MPS|KMH)$")
WIND_VAR_RE = re.compile(r"^(\d{3})V(\d{3})$")
VIS_SM_RE = re.compile(r"^([MP])?(?:(\d+)|(\d+)/(\d+)|(\d+) (\d+)/(\d+))SM$")
VIS_M_RE = re.compile(r"^(\d{4})(?:N|NE|E|SE|S|SW|W|NW|NDV)?$")
RVR_RE = re.compile(r"^R\d{2}[LCR]?/")
WX_RE = re.compile(
    r"^(?P<int>[-+]|VC)?(?P<desc>MI|PR|BC|DR|BL|SH|TS|FZ)?"
    r"(?P<ph>(?:DZ|RA|SN|SG|IC|PL|GR|GS|UP|BR|FG|FU|VA|DU|SA|HZ|PY|PO|SQ|FC|SS|DS)*)$"
)
CLOUD_RE = re.compile(r"^(FEW|SCT|BKN|OVC|VV)(\d{3}|///)(CB|TCU|///)?$")
TEMP_RE = re.compile(r"^(M?\d{2})/(M?\d{2})?$")
ALT_RE = re.compile(r"^([AQ])(\d{4})$")
PRECISE_TEMP_RE = re.compile(r"^T([01])(\d{3})([01])(\d{3})$")


class MetarError(ValueError):
    """Raised when a string can't be read as a METAR at all."""


@dataclass
class Wind:
    direction: int | None  # degrees the wind blows FROM; None = variable
    speed_mph: float
    gust_mph: float | None = None
    variable_from: int | None = None
    variable_to: int | None = None


@dataclass
class Cloud:
    cover: str
    base_ft: int | None
    cloud_type: str | None = None


@dataclass
class Metar:
    raw: str
    station: str | None = None
    report_type: str = "METAR"
    day: int | None = None
    hour: int | None = None
    minute: int | None = None
    automated: bool = False
    corrected: bool = False
    wind: Wind | None = None
    visibility_mi: float | None = None
    visibility_qualifier: str | None = None  # "less than" / "more than"
    cavok: bool = False
    weather: list[str] = field(default_factory=list)
    clouds: list[Cloud] = field(default_factory=list)
    temp_c: float | None = None
    dewpoint_c: float | None = None
    altimeter_inhg: float | None = None
    remarks: str | None = None
    trend: str | None = None
    unparsed: list[str] = field(default_factory=list)

    # ---- derived values -------------------------------------------------

    @property
    def temp_f(self) -> float | None:
        return c_to_f(self.temp_c)

    @property
    def dewpoint_f(self) -> float | None:
        return c_to_f(self.dewpoint_c)

    @property
    def humidity(self) -> float | None:
        if self.temp_c is None or self.dewpoint_c is None:
            return None
        return relative_humidity(self.temp_c, self.dewpoint_c)

    @property
    def feels_like_f(self) -> float | None:
        """Wind chill or heat index, only when it differs meaningfully from the air temperature."""
        t = self.temp_f
        if t is None:
            return None
        speed = self.wind.speed_mph if self.wind else 0
        if t <= 50 and speed > 3:
            v = speed**0.16
            feels = 35.74 + 0.6215 * t - 35.75 * v + 0.4275 * t * v
        elif t >= 80 and self.humidity is not None:
            feels = heat_index(t, self.humidity)
        else:
            return None
        return feels if abs(feels - t) >= 2 else None

    @property
    def ceiling_ft(self) -> int | None:
        """Lowest broken, overcast or obscured layer (the aviation 'ceiling')."""
        bases = [c.base_ft for c in self.clouds if c.cover in ("BKN", "OVC", "VV") and c.base_ft is not None]
        return min(bases) if bases else None

    @property
    def flight_category(self) -> str | None:
        vis, ceil = self.visibility_mi, self.ceiling_ft
        if vis is None and ceil is None and not self.cavok:
            return None
        vis = 10.0 if vis is None else vis
        ceil = 100_000 if ceil is None else ceil
        if ceil < 500 or vis < 1:
            return "LIFR"
        if ceil < 1000 or vis < 3:
            return "IFR"
        if ceil <= 3000 or vis <= 5:
            return "MVFR"
        return "VFR"

    # ---- plain English --------------------------------------------------

    @property
    def sky_headline(self) -> str:
        if self.cavok:
            return "Clear"
        if not self.clouds:
            return "Clear" if self.automated else "Sky not reported"
        top = max(self.clouds, key=lambda c: COVER_RANK.get(c.cover, 0))
        return SKY_HEADLINE.get(top.cover, "Cloudy")

    @property
    def summary(self) -> str:
        """One friendly sentence, e.g. 'Partly cloudy with light rain, 62°F, wind 9 mph from the south.'"""
        sky = self.sky_headline
        if sky == "Sky not reported":
            sky = ""
        conditions = sky
        if self.weather:
            wx = join_and(self.weather)
            conditions = f"{sky} with {wx}" if sky else wx[0].upper() + wx[1:]
        parts = [conditions] if conditions else []
        if self.temp_f is not None:
            parts.append(f"{round(self.temp_f)}°F")
        if self.wind is not None:
            parts.append(self.wind_text(short=True))
        if not parts:
            return "Not enough information in this report to describe the weather."
        return ", ".join(parts) + "."

    def wind_text(self, short: bool = False) -> str:
        w = self.wind
        if w is None:
            return "Not reported"
        if w.speed_mph < 1:
            return "calm winds" if short else "Calm"
        speed = f"{round(w.speed_mph)} mph"
        if w.direction is None:
            text = f"wind {speed}, direction variable"
        else:
            text = f"wind {speed} from the {compass(w.direction)}"
        if w.gust_mph:
            text += f", gusting to {round(w.gust_mph)} mph"
        if not short and w.variable_from is not None and w.variable_to is not None:
            text += f" (shifting between {compass(w.variable_from)} and {compass(w.variable_to)})"
        return text if short else text[0].upper() + text[1:]

    def visibility_text(self) -> str:
        if self.cavok:
            return "10 km (6 miles) or more"
        v = self.visibility_mi
        if v is None:
            return "Not reported"
        if self.visibility_qualifier == "more than":
            return f"More than {fmt_miles(v)}"
        if self.visibility_qualifier == "less than":
            return f"Less than {fmt_miles(v)}"
        if v >= 10:
            return "10 miles or more (excellent)"
        return fmt_miles(v)

    def sky_text(self) -> str:
        if self.cavok:
            return "No clouds below 5,000 ft"
        if not self.clouds:
            return "Not reported"
        layers = []
        for c in self.clouds:
            name = COVER.get(c.cover, c.cover)
            if c.cover in ("SKC", "CLR", "NSC", "NCD"):
                layers.append(name)
                continue
            text = name
            if c.base_ft is not None:
                text += f" at {c.base_ft:,} ft" if c.cover != "VV" else f" (vertical visibility {c.base_ft:,} ft)"
            if c.cloud_type:
                text += f" ({CLOUD_TYPE.get(c.cloud_type, c.cloud_type)})"
            layers.append(text)
        text = "; ".join(layers)
        return text[0].upper() + text[1:]

    def details(self) -> list[tuple[str, str]]:
        """Label/value rows for display."""
        rows: list[tuple[str, str]] = []
        if self.temp_c is not None:
            rows.append(("Temperature", f"{round(self.temp_f)}°F ({round(self.temp_c)}°C)"))
        if self.feels_like_f is not None:
            rows.append(("Feels like", f"{round(self.feels_like_f)}°F"))
        rows.append(("Wind", self.wind_text()))
        rows.append(("Visibility", self.visibility_text()))
        rows.append(("Sky", self.sky_text()))
        if self.weather:
            wx = join_and(self.weather)
            rows.append(("Weather", wx[0].upper() + wx[1:]))
        if self.dewpoint_c is not None:
            rows.append(("Dew point", f"{round(self.dewpoint_f)}°F ({round(self.dewpoint_c)}°C)"))
        if self.humidity is not None:
            rows.append(("Humidity", f"{round(self.humidity)}%"))
        if self.altimeter_inhg is not None:
            hpa = self.altimeter_inhg * 33.8639
            rows.append(("Pressure", f"{self.altimeter_inhg:.2f} inHg ({round(hpa)} hPa)"))
        if self.trend:
            rows.append(("Outlook", self.trend))
        return rows


# ---- helpers ---------------------------------------------------------------


def c_to_f(c: float | None) -> float | None:
    return None if c is None else c * 9 / 5 + 32


def compass(degrees: int) -> str:
    return COMPASS[round(degrees / 22.5) % 16]


def relative_humidity(t_c: float, td_c: float) -> float:
    """Magnus formula."""
    a, b = 17.625, 243.04
    rh = 100 * math.exp(a * td_c / (b + td_c)) / math.exp(a * t_c / (b + t_c))
    return max(0.0, min(100.0, rh))


def heat_index(t_f: float, rh: float) -> float:
    """NWS Rothfusz regression."""
    return (
        -42.379 + 2.04901523 * t_f + 10.14333127 * rh - 0.22475541 * t_f * rh
        - 6.83783e-3 * t_f**2 - 5.481717e-2 * rh**2 + 1.22874e-3 * t_f**2 * rh
        + 8.5282e-4 * t_f * rh**2 - 1.99e-6 * t_f**2 * rh**2
    )  # fmt: skip


def join_and(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def fmt_miles(v: float) -> str:
    fractions = {0.25: "¼", 0.5: "½", 0.75: "¾"}
    whole, frac = int(v), round(v - int(v), 2)
    if frac in fractions:
        text = (f"{whole} " if whole else "") + fractions[frac]
    elif v == int(v):
        text = str(int(v))
    else:
        text = f"{v:.1f}"
    unit = "mile" if v <= 1 else "miles"
    return f"{text} {unit}"


def parse_temp(s: str) -> int:
    return -int(s[1:]) if s.startswith("M") else int(s)


def describe_weather(token: str) -> str | None:
    """Turn a present-weather group like '-SHRA' into 'light rain showers'."""
    m = WX_RE.match(token)
    if not m or not (m["desc"] or m["ph"]):
        return None
    intensity, desc, ph = m["int"], m["desc"], m["ph"]
    codes = [ph[i : i + 2] for i in range(0, len(ph), 2)]
    if intensity == "+" and codes == ["FC"]:
        return "tornado or waterspout"
    names = join_and([PHENOMENON[c] for c in codes])
    level = INTENSITY.get(intensity or "", "")

    if desc == "TS":
        # "a thunderstorm and heavy rain" reads well on its own and after "Cloudy with ...".
        text = "a thunderstorm"
        if names:
            text += " and " + (f"{level} {names}" if level else names)
        elif level:
            text = f"a {level} thunderstorm"
    elif desc == "SH":
        text = f"{names} showers" if names else "showers"
        if level:
            text = f"{level} {text}"
    else:
        text = " ".join(p for p in (level, DESCRIPTOR.get(desc or "", ""), names) if p)
    if intensity == "VC":
        text += " nearby"
    return text


# ---- parser ----------------------------------------------------------------


def decode(raw: str) -> Metar:
    """Parse a raw METAR/SPECI string. Unrecognised groups are kept in `unparsed`."""
    text = " ".join(raw.strip().rstrip("=").split())
    if not text:
        raise MetarError("Empty METAR")

    body, _, remarks = text.partition(" RMK ")
    if body.startswith("RMK "):
        body, remarks = "", body[4:]
    tokens = body.split()
    m = Metar(raw=text, remarks=remarks or None)

    # International reports may end with a short forecast ("trend"): TEMPO / BECMG
    # groups describe *expected* conditions, so they must not be read as current ones.
    for idx, tok in enumerate(tokens):
        if tok in TREND_TEXT:
            m.trend = TREND_TEXT[tok]
            tokens = tokens[:idx]
            break

    i = 0
    if i < len(tokens) and tokens[i] in ("METAR", "SPECI"):
        m.report_type = tokens[i]
        i += 1
    if i < len(tokens) and STATION_RE.match(tokens[i]):
        m.station = tokens[i]
        i += 1
    else:
        raise MetarError(f"Couldn't find a station identifier in: {text!r}")

    while i < len(tokens):
        tok = tokens[i]
        nxt = tokens[i + 1] if i + 1 < len(tokens) else ""

        if (t := TIME_RE.match(tok)) and m.day is None:
            m.day, m.hour, m.minute = (int(g) for g in t.groups())
        elif tok == "AUTO":
            m.automated = True
        elif tok in ("COR", "CCA", "CCB"):
            m.corrected = True
        elif w := WIND_RE.match(tok):
            direction, speed, gust, unit = w.groups()
            factor = {"KT": KT_TO_MPH, "MPS": MPS_TO_MPH, "KMH": KMH_TO_MPH}[unit]
            m.wind = Wind(
                direction=None if direction == "VRB" else int(direction),
                speed_mph=int(speed) * factor,
                gust_mph=int(gust) * factor if gust else None,
            )
        elif (wv := WIND_VAR_RE.match(tok)) and m.wind:
            m.wind.variable_from, m.wind.variable_to = int(wv[1]), int(wv[2])
        elif tok.isdigit() and len(tok) <= 2 and re.match(r"^\d/\d+SM$", nxt):
            # "1 1/2SM" is split across two tokens
            _parse_vis_sm(m, f"{tok} {nxt}")
            i += 1
        elif VIS_SM_RE.match(tok):
            _parse_vis_sm(m, tok)
        elif tok == "CAVOK":
            m.cavok = True
        elif (vm := VIS_M_RE.match(tok)) and m.visibility_mi is None:
            meters = int(vm[1])
            m.visibility_mi = meters * M_TO_MI
            if meters == 9999:
                m.visibility_qualifier = "more than"
                m.visibility_mi = 6.2  # 10 km
        elif RVR_RE.match(tok):
            pass  # runway visual range: too technical for a plain-English report
        elif tok in ("SKC", "CLR", "NSC", "NCD"):
            m.clouds.append(Cloud(tok, None))
        elif c := CLOUD_RE.match(tok):
            cover, base, ctype = c.groups()
            m.clouds.append(
                Cloud(cover, None if base == "///" else int(base) * 100, None if ctype in (None, "///") else ctype)
            )
        elif tp := TEMP_RE.match(tok):
            m.temp_c = parse_temp(tp[1])
            m.dewpoint_c = parse_temp(tp[2]) if tp[2] else None
        elif a := ALT_RE.match(tok):
            value = int(a[2])
            m.altimeter_inhg = value / 100 if a[1] == "A" else value / 33.8639
        elif tok == "NSW" or set(tok) == {"/"}:
            pass  # "no significant weather", or a group the station couldn't measure
        elif (wx := describe_weather(tok)) is not None:
            m.weather.append(wx)
        else:
            m.unparsed.append(tok)
        i += 1

    # US remarks carry temperature to a tenth of a degree, e.g. T00500050.
    for tok in (remarks or "").split():
        if pt := PRECISE_TEMP_RE.match(tok):
            sign_t, t, sign_d, d = pt.groups()
            m.temp_c = (-1 if sign_t == "1" else 1) * int(t) / 10
            m.dewpoint_c = (-1 if sign_d == "1" else 1) * int(d) / 10
            break

    return m


def _parse_vis_sm(m: Metar, tok: str) -> None:
    v = VIS_SM_RE.match(tok)
    if not v:
        m.unparsed.append(tok)
        return
    qual, whole, num, den, mixed_whole, mixed_num, mixed_den = v.groups()
    if whole:
        miles = float(whole)
    elif num:
        miles = int(num) / int(den)
    else:
        miles = int(mixed_whole) + int(mixed_num) / int(mixed_den)
    m.visibility_mi = miles
    m.visibility_qualifier = {"M": "less than", "P": "more than"}.get(qual or "")
