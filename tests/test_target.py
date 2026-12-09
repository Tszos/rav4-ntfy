import json
from datetime import timedelta

import pytest

from carwatch import config, main
from carwatch.details import parse_details, upholstery_color
from carwatch.used_offers import Offer


def _offer(i, title, station=184, price=180_000, dealer=None):
    return Offer(str(i), dealer if dealer is not None else config.DEALERS[station], title, 2024, 40_000,
                 "Hybryda", price, f"https://pewneauto.pl/oferta/toyota-rav4/{i}", None, station)


# --- wersja i napęd -------------------------------------------------------

@pytest.mark.parametrize("title, details, expected", [
    ("EXECUTIVE_4X4 2,5 Hybrid 222 KM", {}, "EXECUTIVE 4x4"),
    ("2.5 Hybrid Executive 4x4 FV23% / serwis aso", {}, "EXECUTIVE 4x4"),
    ("Rezerwacja-Toyota RAV4 Executive AWD", {}, "EXECUTIVE 4x4"),
    ("RAV4 | FV23% | Salon PL", {"trim": "Executive", "drive": "4x4"}, "EXECUTIVE 4x4"),
    ("RAV4 Executive Salon PL", {}, "EXECUTIVE 4x4?"),             # napęd nieznany – lepiej sprawdzić
    ("2.5 Hybrid Executive 4x2, Salon PL", {}, None),
    ("RAV4 Executive", {"trim": "Executive", "drive": "4x2"}, None),
    ("COMFORT_4x4|Style 2,5 Hybrid 218 KM", {"trim": "Comfort+Style", "drive": "4x4"}, None),
])
def test_target_label(title, details, expected):
    assert main.target_label(_offer(1, title), details) == expected


def test_target_drives_empty_means_any(monkeypatch):
    monkeypatch.setattr(config, "TARGET_DRIVES", set())
    assert main.target_label(_offer(1, "Executive 4x2"), {}) == "EXECUTIVE"


def _run(monkeypatch, state, offers, details):
    sent = []
    monkeypatch.setattr(main, "fetch_all", lambda session: offers)
    monkeypatch.setattr(main, "get_details", lambda ctx, o, prev: details.get(o.id, {}))
    monkeypatch.setattr(main.notify, "send", lambda title, msg, **kw: sent.append((title, msg, kw)))
    ctx = main.Context(None)
    ctx._market = []
    main.check_used(ctx, state)
    return sent


def test_new_target_offer_is_marked_and_urgent(monkeypatch):
    state = {"dealers": sorted(config.DEALERS), "offers": {}}
    offers = [_offer(1, "EXECUTIVE_4X4 2,5 Hybrid", station=186),   # Żerań
              _offer(2, "2.5 Hybrid Comfort 4x2", station=184)]
    sent = {kw["url"][-1]: (t, m, kw) for t, m, kw in _run(monkeypatch, state, offers, {})}
    title, msg, kw = sent["1"]
    assert title.startswith("🎯 EXECUTIVE 4x4 · ⭐ ŻERAŃ · Nowy RAV4")
    assert kw["priority"] == 5 and kw["tags"][:2] == ["dart", "star"]
    assert "🎯 Poszukiwana wersja" in msg and "tapicerka: nieznana – sprawdź" in msg
    title, _, kw = sent["2"]
    assert title.startswith("Nowy RAV4") and kw["priority"] == 4


def test_target_price_drop_beats_favorite(monkeypatch):
    state = {"dealers": sorted(config.DEALERS),
             "offers": {"1": _offer(1, "Executive 4x4", 184, 190_000).to_dict(),
                        "2": _offer(2, "Comfort 4x2", 186, 150_000).to_dict(),
                        "3": _offer(3, "Comfort 4x2", 184, 150_000).to_dict()}}
    offers = [_offer(1, "Executive 4x4", 184, 185_000), _offer(2, "Comfort 4x2", 186, 140_000),
              _offer(3, "Comfort 4x2", 184, 140_000)]
    prio = {kw["url"][-1]: kw["priority"] for _, _, kw in _run(monkeypatch, state, offers, {})}
    assert prio == {"1": 5, "2": 4, "3": 3}


def test_offer_lines_target_first():
    offers = [_offer(1, "Comfort 4x2", 186, 100_000), _offer(2, "Executive 4x4", 184, 200_000)]
    assert main.offer_lines(offers).splitlines()[0].startswith("• 🎯 2024 200 000 zł")


# --- tapicerka ------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("Wnętrze: jasna skóra.", "jasna"),
    ("Tapicerka beżowa, podgrzewane fotele", "jasna"),
    ("Kremowe skórzane fotele", "jasna"),
    ("Czarna skórzana tapicerka", "ciemna"),
    ("Przyciemniane szyby, skórzane fotele", None),          # "przyciemniane" to nie kolor tapicerki
    ("Kolor jasny szary metalik. Fotele podgrzewane", None),  # jasny lakier, inne zdanie
])
def test_upholstery_color_from_description(text, expected):
    assert upholstery_color(text) == expected


def test_parse_details_light_upholstery():
    html = ("<h1>Toyota RAV4</h1><strong>Executive 4x4 2,5 Hybrid</strong>"
            "<section class='vdp-tech'><ul><li><span>Tapicerka</span><strong>Skórzana</strong></li></ul></section>"
            "<div class='vdp-description'>Toyota RAV4 2.5 Hybrid Executive 4x4 V (2018-). "
            "Wnętrze w jasnej skórze, panorama.</div>")
    d = parse_details(html)
    assert d["upholstery"] == "Skórzana" and d["upholstery_color"] == "jasna"


@pytest.mark.parametrize("details, target, expected", [
    ({"upholstery": "-"}, False, "tapicerka: nieznana – sprawdź"),
    ({}, True, "tapicerka: nieznana – sprawdź"),
    ({"upholstery": "Skórzana", "upholstery_color": "jasna"}, False, "⚠️ JASNA tapicerka (skórzana)"),
    ({"upholstery": "Skóra jasna"}, False, "⚠️ JASNA tapicerka (skóra jasna)"),
    ({"upholstery": "Skórzana", "upholstery_color": "ciemna"}, True, "tapicerka skórzana, ciemna"),
    ({"upholstery": "Skórzana"}, True, "tapicerka skórzana (kolor nieznany – sprawdź zdjęcia)"),
    ({"upholstery": "Materiałowa"}, False, "tapicerka materiałowa"),
])
def test_upholstery_note(details, target, expected):
    assert main.upholstery_note(details, target) == expected


def test_light_upholstery_flagged_in_title_not_filtered(monkeypatch):
    state = {"dealers": sorted(config.DEALERS), "offers": {}}
    sent = _run(monkeypatch, state, [_offer(1, "Executive 4x4")],
                {"1": {"upholstery": "Skórzana", "upholstery_color": "jasna"}})
    (title, msg, _), = sent
    assert title.endswith("⚠️ jasna tapicerka") and "⚠️ JASNA tapicerka" in msg
    assert "1" in state["offers"]


# --- dziennik krajowy -----------------------------------------------------

def _scan(monkeypatch, tmp_path, market, at, details=None, fetched=None, sent=None, state=None):
    monkeypatch.setattr(config, "NATIONAL_LOG_FILE", str(tmp_path / "national_log.json"))
    monkeypatch.setattr(main.notify, "send",
                        lambda title, msg, **kw: (sent if sent is not None else []).append((title, msg, kw)))
    monkeypatch.setattr(main, "now", lambda: at)

    def get_details(ctx, o, prev):
        (fetched if fetched is not None else []).append(o.id)
        return (details or {}).get(o.id, {})

    monkeypatch.setattr(main, "get_details", get_details)
    ctx = main.Context(None)
    ctx._market = market
    main.check_national(ctx, state or {})
    return json.loads((tmp_path / "national_log.json").read_text())


def test_national_log(monkeypatch, tmp_path):
    t0 = main.now().replace(microsecond=0)
    exe = _offer(10, "EXECUTIVE_4X4 2,5 Hybrid", dealer="Poznań")
    other = _offer(11, "Comfort 4x4", dealer="Kraków")
    exe_2wd = _offer(12, "Executive 4x2", dealer="Gdańsk")
    log = _scan(monkeypatch, tmp_path, [exe, other, exe_2wd], t0)
    assert set(log["offers"]) == {"10"}
    rec = log["offers"]["10"]
    assert rec["seeded"] is True  # był już przy pierwszym skanie
    assert (rec["dealer"], rec["price"], rec["year"], rec["km"]) == ("Poznań", 180_000, 2024, 40_000)

    # nowa oferta bez napędu w tytule: napęd ze strony oferty, pobrany tylko raz
    fetched = []
    new = _offer(20, "Rezerwacja RAV4 Executive Salon PL", dealer="Łódź", price=175_000)
    nope = _offer(21, "RAV4 Executive Salon PL", dealer="Łódź")
    details = {"20": {"drive": "4x4"}, "21": {"drive": "4x2"}}
    t1 = t0 + timedelta(hours=7)
    log = _scan(monkeypatch, tmp_path, [exe, new, nope], t1, details, fetched)
    assert set(log["offers"]) == {"10", "20"} and "21" in log["skipped"]
    assert log["offers"]["20"]["drive"] == "4x4" and "seeded" not in log["offers"]["20"]
    assert log["offers"]["10"]["first_seen"] == t0.isoformat()
    t2 = t1 + timedelta(hours=7)
    _scan(monkeypatch, tmp_path, [exe, new, nope], t2, details, fetched)
    assert sorted(fetched) == ["20", "21"]

    # oferta 20 znika; po 180 dniach bez widzenia wypada z dziennika
    t3 = t2 + timedelta(days=5)
    log = _scan(monkeypatch, tmp_path, [exe], t3)
    assert log["offers"]["20"]["last_seen"] == t2.isoformat()
    summary = "\n".join(main.national_summary())
    assert "teraz 1 ofert; nowe: 1 w 7 dni, 1 w 30 dni" in summary
    assert "zniknęło 1, mediana 0 dni na stronie" in summary
    log = _scan(monkeypatch, tmp_path, [exe], t2 + timedelta(days=181))
    assert set(log["offers"]) == {"10"} and log["skipped"] == {}


def test_national_scan_throttled(monkeypatch, tmp_path):
    t0 = main.now().replace(microsecond=0)
    _scan(monkeypatch, tmp_path, [], t0)
    monkeypatch.setattr(main, "now", lambda: t0 + timedelta(hours=1))
    ctx = main.Context(None)
    ctx.market = lambda: pytest.fail("rynek nie powinien być pobierany")
    main.check_national(ctx, {})


def test_national_scan_failure_raises(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "NATIONAL_LOG_FILE", str(tmp_path / "national_log.json"))

    def boom(session):
        raise RuntimeError("pewneauto leży")

    monkeypatch.setattr(main, "fetch_market", boom)
    with pytest.raises(RuntimeError):
        main.check_national(main.Context(None), {})
    assert not (tmp_path / "national_log.json").exists()


def test_far_target_alert(monkeypatch, tmp_path):
    t0 = main.now().replace(microsecond=0)
    sent = []
    old = _offer(10, "Executive 4x4", dealer="Poznań")
    _scan(monkeypatch, tmp_path, [old], t0, sent=sent)
    assert sent == []  # pierwszy skan: tylko zapis, bez powiadomień

    far = _offer(20, "EXECUTIVE_4X4 2,5 Hybrid", dealer="Leszno", price=154_900)
    local = _offer(21, "Executive 4x4", station=184)  # Bielany – już zgłoszone przez check_used
    state = {"offers": {"21": local.to_dict()}}
    details = {"20": {"vin": "JTM123", "upholstery": "-"}}
    _scan(monkeypatch, tmp_path, [old, far, local], t0 + timedelta(hours=7), details, sent=sent, state=state)
    (title, msg, kw), = sent
    assert title.startswith("📍 DALEKO (Leszno) · 🎯 EXECUTIVE 4x4 · Nowy RAV4: 154 900 zł")
    assert msg.startswith("📍 DALEKO OD WARSZAWY – salon: Leszno")
    assert "tapicerka: nieznana – sprawdź" in msg
    assert kw["priority"] == config.FAR_TARGET_PRIORITY < 5 and kw["tags"][0] == "round_pushpin"

    _scan(monkeypatch, tmp_path, [old, far, local], t0 + timedelta(hours=14), details, sent=sent, state=state)
    assert len(sent) == 1  # bez powtórek


def test_far_target_alert_can_be_disabled(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "NOTIFY_FAR_TARGETS", False)
    t0 = main.now().replace(microsecond=0)
    sent = []
    _scan(monkeypatch, tmp_path, [], t0, sent=sent)
    _scan(monkeypatch, tmp_path, [_offer(20, "Executive 4x4", dealer="Leszno")], t0 + timedelta(hours=7), sent=sent)
    assert sent == []
