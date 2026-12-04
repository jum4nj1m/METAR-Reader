import pytest

import app as metar_app

KHIO = {
    "icaoId": "KHIO",
    "obsTime": 1796381580,
    "rawOb": "METAR KHIO 041053Z AUTO 00000KT 10SM OVC050 05/05 A3011 RMK AO2 SLP198 T00500050 TSNO $",
    "name": "Portland/Hillsboro Arpt, OR, US",
    "fltCat": "VFR",
}


@pytest.fixture
def client(monkeypatch):
    calls = []

    def fake_fetch(code):
        calls.append(code)
        return KHIO if code == "KHIO" else None

    monkeypatch.setattr(metar_app, "fetch_metar", fake_fetch)
    metar_app.app.config["TESTING"] = True
    client = metar_app.app.test_client()
    client.calls = calls
    return client


def test_home_page(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert b"METAR Reader" in resp.data


def test_lookup_shows_plain_english(client):
    resp = client.get("/?airport=khio")
    html = resp.data.decode()
    assert "Overcast, 41°F, calm winds." in html
    assert "Portland/Hillsboro" in html
    assert client.calls == ["KHIO"]


def test_three_letter_code_gets_k_prefix(client):
    client.get("/?airport=HIO")
    assert client.calls == ["KHIO"]


def test_unknown_station(client):
    html = client.get("/?airport=ZZZZ").data.decode()
    assert "No current weather report found" in html


def test_invalid_code_is_not_fetched(client):
    html = client.get("/?airport=K$1").data.decode()
    assert "3- or 4-character airport code" in html
    assert client.calls == []


def test_json_api(client):
    data = client.get("/api/metar/KHIO").get_json()
    assert data["summary"] == "Overcast, 41°F, calm winds."
    assert data["details"]["Temperature"] == "41°F (5°C)"
    assert client.get("/api/metar/ZZZZ").status_code == 404
