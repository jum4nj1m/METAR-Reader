import pytest

from metar_decoder import MetarError, decode, describe_weather


def test_calm_overcast_uses_precise_remark_temperature():
    m = decode("METAR KHIO 041053Z AUTO 00000KT 10SM OVC050 05/05 A3011 RMK AO2 SLP198 T00500050 TSNO $")
    assert m.station == "KHIO"
    assert (m.day, m.hour, m.minute) == (4, 10, 53)
    assert m.automated
    assert m.temp_c == 5.0
    assert m.summary == "Overcast, 41°F, calm winds."
    assert m.visibility_text() == "10 miles or more (excellent)"
    assert m.sky_text() == "Overcast at 5,000 ft"
    assert m.flight_category == "VFR"
    assert m.unparsed == []


def test_wind_direction_speed_and_gusts():
    m = decode("KDEN 041853Z 18010G22KT 10SM FEW120 22/M03 A3001")
    assert m.wind.direction == 180
    assert round(m.wind.speed_mph) == 12
    assert round(m.wind.gust_mph) == 25
    assert m.summary == "Mostly clear, 72°F, wind 12 mph from the south, gusting to 25 mph."


def test_variable_wind_and_shift():
    m = decode("KSEA 041853Z VRB03KT 10SM CLR 12/08 A3002")
    assert m.wind_text() == "Wind 3 mph, direction variable"
    m = decode("KSEA 041853Z 21012KT 180V240 10SM CLR 12/08 A3002")
    assert m.wind_text() == "Wind 14 mph from the south-southwest (shifting between south and west-southwest)"


def test_rain_mist_and_low_ceiling():
    m = decode("KPDX 041853Z 16008KT 1 1/2SM -RA BR BKN008 OVC015 10/09 A2985")
    assert m.visibility_mi == 1.5
    assert m.visibility_text() == "1 ½ miles"
    assert m.weather == ["light rain", "mist"]
    assert m.ceiling_ft == 800
    assert m.flight_category == "IFR"
    assert m.summary.startswith("Overcast with light rain and mist, 50°F")


def test_negative_temperatures_and_wind_chill():
    m = decode("KMSP 041853Z 32015KT 10SM SCT035 M10/M18 A3045")
    assert m.temp_c == -10
    assert m.dewpoint_c == -18
    assert round(m.temp_f) == 14
    assert m.feels_like_f is not None and m.feels_like_f < m.temp_f


def test_international_metric_report():
    m = decode("EGLL 041850Z 24012KT 9999 FEW030 SCT045 11/07 Q1013")
    assert m.visibility_text() == "More than 6.2 miles"
    assert round(m.altimeter_inhg, 2) == 29.91
    assert m.summary == "Partly cloudy, 52°F, wind 14 mph from the west-southwest."


def test_trend_forecast_is_not_read_as_current_weather():
    m = decode("METAR EGLL 041120Z VRB02KT 2000 BR SCT002 OVC003 11/11 Q1036 TEMPO OVC002")
    assert [c.base_ft for c in m.clouds] == [200, 300]
    assert m.ceiling_ft == 300
    assert m.trend == "Temporary changes expected in the next 2 hours"
    assert m.unparsed == []
    assert decode("RJTT 041100Z 17008KT 9999 FEW030 15/09 Q1018 NOSIG").trend.startswith("No significant")


def test_missing_groups_are_ignored():
    m = decode("METAR YSSY 041100Z AUTO 17021KT 9999 // NCD 22/20 Q1014")
    assert m.unparsed == []
    assert m.summary == "Clear, 72°F, wind 24 mph from the south."


def test_cavok():
    m = decode("LFPG 041830Z 05005KT CAVOK 08/02 Q1025")
    assert m.cavok
    assert m.summary.startswith("Clear, 46°F")
    assert m.flight_category == "VFR"


def test_fractional_and_less_than_visibility():
    assert decode("KXYZ 041853Z 00000KT 1/4SM FG VV002 08/08 A3000").visibility_mi == 0.25
    m = decode("KXYZ 041853Z 00000KT M1/4SM FG VV001 08/08 A3000")
    assert m.visibility_text() == "Less than ¼ mile"
    assert m.flight_category == "LIFR"
    assert m.sky_headline == "Sky obscured"


@pytest.mark.parametrize(
    ("group", "text"),
    [
        ("-SHRA", "light rain showers"),
        ("+TSRA", "a thunderstorm and heavy rain"),
        ("-TSRA", "a thunderstorm and light rain"),
        ("VCTS", "a thunderstorm nearby"),
        ("+TS", "a heavy thunderstorm"),
        ("TS", "a thunderstorm"),
        ("VCSH", "showers nearby"),
        ("FZRA", "freezing rain"),
        ("BCFG", "patches of fog"),
        ("-RASN", "light rain and snow"),
        ("BLSN", "blowing snow"),
        ("+FC", "tornado or waterspout"),
        ("HZ", "haze"),
    ],
)
def test_describe_weather(group, text):
    assert describe_weather(group) == text


def test_not_weather_groups():
    assert describe_weather("") is None
    assert describe_weather("XYZ") is None


def test_cumulonimbus_layer():
    m = decode("KMIA 041853Z 09010KT 6SM TSRA SCT025CB BKN040 27/24 A2998")
    assert "thunderstorm clouds (cumulonimbus)" in m.sky_text()
    assert m.weather == ["a thunderstorm and rain"]


def test_heat_index():
    m = decode("KPHX 041853Z 00000KT 10SM CLR 38/20 A2990")
    assert m.feels_like_f is not None and m.feels_like_f > m.temp_f


def test_empty_or_garbage_raises():
    with pytest.raises(MetarError):
        decode("")
    with pytest.raises(MetarError):
        decode("hello world")
