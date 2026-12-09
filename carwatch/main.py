"""Jedno sprawdzenie: oferty używanych RAV4, cena nowego RAV4, podsumowanie tygodniowe."""

import json
import os
import sys
from datetime import datetime, timedelta
from statistics import median
from zoneinfo import ZoneInfo

import requests

from carwatch import config, notify
from carwatch.details import fetch_details, upholstery_color
from carwatch.net import RetrySession
from carwatch.market import MarketComparison, compare, fmt_pct, title_drive
from carwatch.new_price import fetch_base_price
from carwatch.used_offers import (Offer, fetch_all, fetch_highlanders, fetch_market,
                                  highlander_listing_url, listing_url)

TZ = ZoneInfo(config.TIMEZONE)
HISTORY_URL = "https://historiapojazdu.gov.pl/"
# salony obserwowane przed rozszerzeniem na całą Warszawę (stan bez klucza "dealers")
LEGACY_DEALERS = [186, 188, 13]


def now() -> datetime:
    return datetime.now(TZ)


def fmt_price(p: int | None) -> str:
    return f"{p:,} zł".replace(",", " ") if p else "cena ?"


def fmt_km(km: int | None) -> str:
    return f"{km / 1000:.0f} tys. km" if km is not None else "? km"


def short_dealer(dealer: str) -> str:
    return (dealer.replace("Toyota Warszawa ", "").replace("Lexus Warszawa ", "Lexus ")
            .replace("Toyota ", ""))


def station_of(o: Offer) -> int | None:
    """ID salonu; starsze rekordy w state.json mają tylko nazwę salonu."""
    if o.station_id is not None:
        return o.station_id
    return next((i for i, name in config.DEALERS.items() if name == o.dealer), None)


def favorite(o: Offer) -> str | None:
    """Etykieta ulubionego salonu (np. "ŻERAŃ") albo None."""
    return config.FAVORITE_DEALERS.get(station_of(o))


def star(o: Offer) -> str:
    fav = favorite(o)
    return f"⭐ {fav} · " if fav else ""


def _norm(text: str | None) -> str:
    return (text or "").lower().replace("_", " ")


def title_has_target_trim(title: str | None) -> bool:
    return any(t.lower() in _norm(title) for t in config.TARGET_TRIMS)


def target_label(o: Offer, details: dict | None) -> str | None:
    """Etykieta poszukiwanej wersji, np. "EXECUTIVE 4x4" ("EXECUTIVE 4x4?" gdy napęd nieznany), albo None.

    Wersja z details.trim lub tytułu (np. "EXECUTIVE_4X4", "Rezerwacja-… Executive 4x4"),
    napęd z details.drive lub tytułu. Nieznany napęd też pasuje – lepiej sprawdzić niż przegapić.
    """
    details = details or {}
    trim = next((t for t in sorted(config.TARGET_TRIMS)
                 if t.lower() == _norm(details.get("trim")) or t.lower() in _norm(o.title)), None)
    if not trim:
        return None
    if not config.TARGET_DRIVES:
        return trim.upper()
    drive = details.get("drive") or title_drive(o.title)
    if drive is None:
        return f"{trim.upper()} {'/'.join(sorted(config.TARGET_DRIVES))}?"
    if drive.lower() not in {d.lower() for d in config.TARGET_DRIVES}:
        return None
    return f"{trim.upper()} {drive}"


def markers(o: Offer, details: dict | None) -> str:
    """Przedrostek tytułu powiadomienia: 🎯 poszukiwana wersja, potem ⭐ ulubiony salon."""
    target = target_label(o, details)
    return (f"🎯 {target} · " if target else "") + star(o)


def is_light(details: dict | None) -> bool:
    details = details or {}
    return (details.get("upholstery_color") or upholstery_color(details.get("upholstery"), False)) == "jasna"


def upholstery_note(details: dict, target: bool = False) -> str:
    """Tapicerka do powiadomienia. Strona oferty zwykle podaje tylko materiał, bez koloru."""
    material = (details.get("upholstery") or "").strip()
    color = details.get("upholstery_color") or upholstery_color(material, near_interior=False)
    if color == "jasna":
        return "⚠️ JASNA tapicerka" + (f" ({material.lower()})" if material not in ("", "-") else "")
    if material in ("", "-"):
        return "tapicerka ciemna" if color else "tapicerka: nieznana – sprawdź"
    note = f"tapicerka {material.lower()}"
    if color:
        return note + ", ciemna"
    return note + (" (kolor nieznany – sprawdź zdjęcia)" if target else "")


def light_suffix(details: dict | None) -> str:
    return " · ⚠️ jasna tapicerka" if is_light(details) else ""


class Context:
    """Dane pobierane leniwie, najwyżej raz na uruchomienie."""

    def __init__(self, session: requests.Session):
        self.session = session
        self._market: list[Offer] | None = None
        self.market_error: Exception | None = None

    def market(self) -> list[Offer]:
        if self._market is None:
            try:
                self._market = fetch_market(self.session)
                print(f"Rynek: {len(self._market)} porównywalnych ofert RAV4 w Polsce")
            except Exception as e:
                print(f"Nie udało się pobrać ofert rynkowych: {e!r}", file=sys.stderr)
                self.market_error = e
                self._market = []
        return self._market

    def compare(self, offer: Offer, details: dict | None = None) -> MarketComparison | None:
        return compare(offer, self.market(), (details or {}).get("drive"))


def offer_from_record(rec: dict) -> Offer:
    return Offer(**{k: rec.get(k) for k in Offer.__dataclass_fields__})


def describe(o: Offer, details: dict, cmp: MarketComparison | None) -> str:
    variant = " ".join(x for x in (details.get("trim"), details.get("drive")) if x)
    lines = [
        f"{o.year} · {fmt_km(o.mileage_km)} · {o.fuel}" + (f" · {variant}" if variant else ""),
        o.title,
    ]
    target = target_label(o, details)
    extras = [details.get("color"), upholstery_note(details, target=bool(target))]
    extras += details.get("flags", [])
    if any(extras):
        lines.append(", ".join(x for x in extras if x))
    fav = favorite(o)
    lines.append(f"⭐ {o.dealer} – ulubiony salon (znajomy mechanik)" if fav else o.dealer)
    if target:
        lines.insert(0, f"🎯 Poszukiwana wersja: {target}")
    if cmp:
        lines.append(f"Rynek: mediana {fmt_price(cmp.median_price)} z {cmp.count} ofert "
                     f"({cmp.basis}) → {fmt_pct(cmp)}")
    if details.get("vin"):
        lines.append("Do historiapojazdu.gov.pl: "
                     f"{details.get('plate', '?')} · VIN {details['vin']} · "
                     f"1. rej. {details.get('first_registration', '?')}")
    return "\n".join(lines)


def get_details(ctx: Context, offer: Offer, prev: dict | None) -> dict:
    if prev and prev.get("details"):
        return prev["details"]
    try:
        return fetch_details(ctx.session, offer.url)
    except Exception as e:
        print(f"Brak szczegółów {offer.url}: {e!r}", file=sys.stderr)
        return {}


def check_used(ctx: Context, state: dict) -> None:
    offers = fetch_all(ctx.session)
    known: dict = state.get("offers", {})
    first_run = "offers" not in state
    # oferty z nowo dodanych salonów zapisujemy po cichu i wysyłamy jedno zbiorcze powiadomienie
    watched = set(state.get("dealers", LEGACY_DEALERS if not first_run else []))
    added_dealers = set(config.DEALERS) - watched
    seeded: list[Offer] = []
    today = now().date().isoformat()
    stamp = now().isoformat(timespec="seconds")

    new_records = {}
    details_by_id: dict[str, dict] = {}
    for o in offers:
        prev = known.get(o.id)
        details = details_by_id[o.id] = get_details(ctx, o, prev)
        target = target_label(o, details)
        history = list(prev.get("price_history", [])) if prev else []
        if not history and prev and prev.get("price"):
            history = [[prev.get("first_seen", stamp)[:10], prev["price"]]]
        if o.price and (not history or history[-1][1] != o.price):
            history.append([today, o.price])

        if not first_run and prev is None and station_of(o) in added_dealers:
            seeded.append(o)
        elif not first_run and prev is None:
            cmp = ctx.compare(o, details)
            pct = f" ({fmt_pct(cmp)})" if cmp else ""
            notify.send(f"{markers(o, details)}Nowy RAV4: {fmt_price(o.price)}{pct}{light_suffix(details)}",
                        describe(o, details, cmp), url=o.url, image=o.image,
                        priority=5 if target or favorite(o) else 4,
                        tags=offer_tags(o, target, "red_car"),
                        extra_actions=[("Historia pojazdu", HISTORY_URL)] if details.get("vin") else None)
        elif (prev and config.NOTIFY_PRICE_DROPS and o.price and prev.get("price")
              and o.price < prev["price"]):
            cmp = ctx.compare(o, details)
            notify.send(
                f"{markers(o, details)}Obniżka RAV4: {fmt_price(prev['price'])} → {fmt_price(o.price)}"
                f"{light_suffix(details)}",
                describe(o, details, cmp), url=o.url, image=o.image,
                priority=5 if target else 4 if favorite(o) else 3,
                tags=offer_tags(o, target, "chart_with_downwards_trend"),
            )

        new_records[o.id] = {
            **o.to_dict(),
            "first_seen": prev.get("first_seen", stamp) if prev else stamp,
            "details": details,
            "price_history": history,
        }

    if first_run:
        notify.send(f"Obserwuję RAV4 – obecnie {len(offers)} ofert",
                    offer_lines(offers, details_by_id) or "Brak ofert spełniających kryteria.",
                    url=listing_url(), priority=3)
    elif added_dealers:
        notify.send(f"Obserwuję {len(config.DEALERS)} salonów – {len(seeded)} ofert z nowych",
                    offer_lines(seeded, details_by_id) or "Brak ofert spełniających kryteria w nowych salonach.",
                    url=listing_url(), priority=3)
    state["dealers"] = sorted(config.DEALERS)

    # oferty, które zniknęły (sprzedane / zdjęte) – do podsumowania tygodniowego
    removed = state.get("removed", [])
    for oid, rec in known.items():
        if oid not in new_records:
            removed.append({"id": oid, "title": rec.get("title"), "year": rec.get("year"),
                            "price": rec.get("price"), "dealer": rec.get("dealer"),
                            "first_seen": rec.get("first_seen"), "removed_at": stamp})
    state["removed"] = removed[-50:]
    state["offers"] = new_records


def offer_tags(o: Offer, target: str | None, base: str) -> list[str]:
    return (["dart"] if target else []) + (["star"] if favorite(o) else []) + [base]


def offer_lines(offers: list[Offer], details: dict[str, dict] | None = None) -> str:
    """Lista ofert: poszukiwana wersja, potem ulubione salony na górze."""
    details = details or {}
    target = {o.id: target_label(o, details.get(o.id)) for o in offers}
    ordered = sorted(offers, key=lambda o: (target[o.id] is None, favorite(o) is None, o.price or 0))
    return "\n".join(f"• {'🎯 ' if target[o.id] else ''}{'⭐ ' if favorite(o) else ''}{o.year} "
                     f"{fmt_price(o.price)} – {short_dealer(o.dealer)}" for o in ordered)


def days_listed(rec: dict) -> int | None:
    try:
        return (now() - datetime.fromisoformat(rec["first_seen"]).astimezone(TZ)).days
    except (KeyError, ValueError, TypeError):
        return None


def build_summary(ctx: Context, state: dict) -> str:
    rows = []
    for rec in state.get("offers", {}).values():
        o = offer_from_record(rec)
        rows.append((ctx.compare(o, rec.get("details")), rec, o))
    # poszukiwana wersja na górze, potem od najlepszej względem rynku
    rows.sort(key=lambda r: (target_label(r[2], r[1].get("details")) is None, r[0].pct if r[0] else 999))

    # dziennik krajowy na początku: ntfy ucina długie wiadomości (~3,9 KB)
    lines = national_summary()
    lines.append(f"Obserwowane oferty ({len(rows)}), 🎯 poszukiwana wersja na górze, dalej od najlepszej "
                 "względem rynku:")
    for cmp, rec, o in rows:
        d = rec.get("details", {})
        variant = " ".join(x for x in (d.get("trim"), d.get("drive")) if x)
        hist = rec.get("price_history", [])
        drops = sum(1 for a, b in zip(hist, hist[1:]) if b[1] < a[1])
        days = days_listed(rec)
        parts = [fmt_price(o.price) + (f" ({fmt_pct(cmp)})" if cmp else ""),
                 str(o.year), fmt_km(o.mileage_km), variant, short_dealer(o.dealer),
                 f"{days} dni" if days is not None else "",
                 f"↓{drops}× od {fmt_price(hist[0][1])}" if drops else ""]
        if target_label(o, d):
            parts.append(upholstery_note(d, target=True))
        lines.append("• " + ("🎯 " if target_label(o, d) else "") + ("⭐ " if favorite(o) else "")
                     + " · ".join(p for p in parts if p))
        lines.append(f"  {o.url}")

    since = state.get("last_summary_at", "")
    gone = [r for r in state.get("removed", []) if r.get("removed_at", "") > since]
    if gone:
        lines.append("\nZniknęły w tym tygodniu (sprzedane/zdjęte):")
        lines += [f"• {r.get('year')} {fmt_price(r.get('price'))} – {short_dealer(r.get('dealer') or '')}"
                  for r in gone]

    new_price = state.get("new_rav4", {}).get("price")
    if new_price:
        lines.append(f"\nNowy RAV4 (cennik toyota.pl): od {fmt_price(new_price)}")
    return "\n".join(lines)


def _dt(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp).astimezone(TZ)


def target_name() -> str:
    return " ".join(sorted(config.TARGET_TRIMS)) + (" " + "/".join(sorted(config.TARGET_DRIVES))
                                                   if config.TARGET_DRIVES else "")


def check_national(ctx: Context, state: dict) -> None:
    """Dziennik ofert w poszukiwanej wersji z całej Polski (rynek z pewneauto.pl).

    Plik NATIONAL_LOG_FILE: {"since", "scanned_at", "offers": {id: wpis}, "skipped": {id: last_seen}}.
    Wpis: first_seen, last_seen, first_price, price, year, km, dealer, drive, title, url;
    "seeded" = był już na stronie przy pierwszym skanie (nie wiadomo, kiedy się pojawił).
    "skipped" = oferty z wersją w tytule, ale innym napędem (szczegóły pobrane raz).
    Nowa oferta spoza obserwowanych salonów warszawskich -> powiadomienie z 📍 DALEKO.
    """
    log = load_state(config.NATIONAL_LOG_FILE)
    t = now()
    last = log.get("scanned_at")
    # rynek skanujemy co NATIONAL_SCAN_HOURS, chyba że i tak został pobrany w tym uruchomieniu
    if ctx._market is None and last and t - _dt(last) < timedelta(hours=config.NATIONAL_SCAN_HOURS):
        return
    market = ctx.market()
    if ctx.market_error:
        raise ctx.market_error
    stamp = t.isoformat(timespec="seconds")
    first_scan = "scanned_at" not in log
    log.setdefault("since", stamp)
    entries: dict = log.setdefault("offers", {})
    skipped: dict = log.setdefault("skipped", {})
    warsaw = state.get("offers", {})  # check_used działa wcześniej i zna oferty z Warszawy
    for o in market:
        rec = entries.get(o.id)
        if rec is None:
            if not title_has_target_trim(o.title):
                continue
            if o.id in skipped:
                skipped[o.id] = stamp
                continue
            # napęd z tytułu; gdy go brak – ze strony oferty (jedno zapytanie na nową ofertę)
            fetched = not title_drive(o.title)
            details = get_details(ctx, o, None) if fetched else {}
            if not target_label(o, details):
                skipped[o.id] = stamp
                continue
            rec = entries[o.id] = {"first_seen": stamp, "first_price": o.price,
                                   "drive": details.get("drive") or title_drive(o.title)}
            if first_scan:
                rec["seeded"] = True
            elif config.NOTIFY_FAR_TARGETS and o.id not in warsaw:
                notify_far(ctx, o, details if fetched else get_details(ctx, o, None))
        rec.update(last_seen=stamp, price=o.price, year=o.year, km=o.mileage_km,
                   dealer=o.dealer, title=o.title, url=o.url)
    cutoff = t - timedelta(days=config.NATIONAL_LOG_KEEP_DAYS)
    log["offers"] = {k: r for k, r in entries.items() if _dt(r["last_seen"]) >= cutoff}
    log["skipped"] = {k: s for k, s in skipped.items() if _dt(s) >= cutoff}
    log["scanned_at"] = stamp
    save_state(config.NATIONAL_LOG_FILE, log)
    current = sum(r["last_seen"] == stamp for r in log["offers"].values())
    print(f"Dziennik krajowy: {current} ofert {target_name()} teraz, {len(log['offers'])} w dzienniku")


def notify_far(ctx: Context, o: Offer, details: dict) -> None:
    """Poszukiwana wersja daleko od Warszawy: wyraźnie oznaczona, priorytet niższy niż w Warszawie.
    details: pełne szczegóły ze strony oferty (tapicerka, VIN)."""
    cmp = ctx.compare(o, details)
    pct = f" ({fmt_pct(cmp)})" if cmp else ""
    where = o.dealer or "?"
    body = f"📍 DALEKO OD WARSZAWY – salon: {where}\n" + describe(o, details, cmp)
    notify.send(f"📍 DALEKO ({where}) · 🎯 {target_label(o, details)} · Nowy RAV4: {fmt_price(o.price)}{pct}"
                f"{light_suffix(details)}", body, url=o.url, image=o.image,
                priority=config.FAR_TARGET_PRIORITY, tags=["round_pushpin", "dart"],
                extra_actions=[("Historia pojazdu", HISTORY_URL)] if details.get("vin") else None)


def national_summary() -> list[str]:
    """Statystyka z dziennika krajowego do podsumowania tygodnia."""
    log = load_state(config.NATIONAL_LOG_FILE)
    if not log.get("scanned_at"):
        return []
    scanned, t = log["scanned_at"], now()
    entries = list(log.get("offers", {}).values())
    current = [r for r in entries if r["last_seen"] == scanned]
    fresh = [r for r in entries if not r.get("seeded")]
    new_in = lambda days: sum(t - _dt(r["first_seen"]) <= timedelta(days=days) for r in fresh)
    gone_days = [(_dt(r["last_seen"]) - _dt(r["first_seen"])).days for r in fresh if r["last_seen"] != scanned]
    lines = [f"🎯 {target_name()} w całej Polsce (dziennik od {log['since'][:10]}):",
             f"teraz {len(current)} ofert; nowe: {new_in(7)} w 7 dni, {new_in(30)} w 30 dni"]
    if gone_days:
        lines.append(f"zniknęło {len(gone_days)}, mediana {median(gone_days):g} dni na stronie")
    lines += [f"• {r.get('year')} {fmt_price(r.get('price'))} · {fmt_km(r.get('km'))} – {r.get('dealer') or '?'}"
              for r in sorted(current, key=lambda r: r.get("price") or 0)[:8]]
    return lines + [""]


def maybe_send_summary(ctx: Context, state: dict) -> None:
    t = now()
    week = f"{t.isocalendar().year}-W{t.isocalendar().week:02d}"
    forced = os.environ.get("FORCE_SUMMARY") == "1"
    due = t.weekday() == config.SUMMARY_WEEKDAY and t.hour >= config.SUMMARY_HOUR
    if not forced and (not due or state.get("last_summary_week") == week):
        return
    notify.send("RAV4 – podsumowanie tygodnia", build_summary(ctx, state),
                url=listing_url(), priority=3, tags=["clipboard"])
    if not forced:
        state["last_summary_week"] = week
    state["last_summary_at"] = t.isoformat(timespec="seconds")


def describe_highlander(o: Offer, details: dict) -> str:
    variant = " ".join(x for x in (details.get("trim"), details.get("drive")) if x)
    lines = [f"{o.year} · {fmt_km(o.mileage_km)} · {o.fuel}" + (f" · {variant}" if variant else ""),
             o.title, o.dealer or "salon ?"]
    if details.get("vin"):
        lines.append("Do historiapojazdu.gov.pl: "
                     f"{details.get('plate', '?')} · VIN {details['vin']} · "
                     f"1. rej. {details.get('first_registration', '?')}")
    return "\n".join(lines)


def check_highlander(ctx: Context, state: dict) -> None:
    """Highlander od HIGHLANDER_MIN_YEAR do HIGHLANDER_MAX_PRICE z całej Polski (state["highlander"])."""
    if not config.WATCH_HIGHLANDER:
        return
    offers = fetch_highlanders(ctx.session)
    hl = state.get("highlander")
    first_run = hl is None
    known: dict = (hl or {}).get("offers", {})
    stamp = now().isoformat(timespec="seconds")
    records = {}
    for o in offers:
        prev = known.get(o.id)
        details = (prev or {}).get("details") or {}
        if prev is None and not first_run:
            details = get_details(ctx, o, None)
            notify.send(f"🚙 Nowy Highlander: {fmt_price(o.price)}", describe_highlander(o, details),
                        url=o.url, image=o.image, priority=5, tags=["blue_car"],
                        extra_actions=[("Historia pojazdu", HISTORY_URL)] if details.get("vin") else None)
        elif prev and o.price and prev.get("price") and o.price < prev["price"]:
            notify.send(f"🚙 Obniżka Highlandera: {fmt_price(prev['price'])} → {fmt_price(o.price)}",
                        describe_highlander(o, details), url=o.url, image=o.image, priority=4,
                        tags=["blue_car", "chart_with_downwards_trend"])
        records[o.id] = {**o.to_dict(), "first_seen": (prev or {}).get("first_seen", stamp),
                         "details": details}
    if first_run:
        lines = "\n".join(f"• {o.year} {fmt_price(o.price)} · {fmt_km(o.mileage_km)} – {o.dealer or '?'}"
                          for o in sorted(offers, key=lambda o: o.price or 0))
        notify.send(f"🚙 Obserwuję Highlandera – obecnie {len(offers)} ofert",
                    (f"Rocznik od {config.HIGHLANDER_MIN_YEAR}, do {fmt_price(config.HIGHLANDER_MAX_PRICE)}, "
                     "cała Polska (Toyota Pewne Auto).\n" + (lines or "Brak ofert spełniających kryteria.")),
                    url=highlander_listing_url(), priority=3, tags=["blue_car"])
    state["highlander"] = {"offers": records}
    print(f"Highlander: {len(offers)} ofert w budżecie")


def check_new_price(ctx: Context, state: dict) -> None:
    price = fetch_base_price(ctx.session)
    if price is None:
        print("Nie udało się odczytać ceny nowego RAV4 – sprawdź parser.", file=sys.stderr)
        return
    print(f"Cena bazowa nowego RAV4: {fmt_price(price)}")
    prev = state.get("new_rav4", {})
    below = price < config.NEW_PRICE_THRESHOLD
    # powiadom przy pierwszym zejściu poniżej progu i przy każdej kolejnej obniżce
    if below and (not prev.get("below") or price < prev.get("price", price + 1)):
        notify.send(
            f"Nowy RAV4 od {fmt_price(price)}!",
            f"Cena bazowa spadła poniżej {fmt_price(config.NEW_PRICE_THRESHOLD)}.",
            url=config.NEW_RAV4_URL, priority=5, tags=["tada"],
        )
    state["new_rav4"] = {"price": price, "below": below}


def load_state(path: str) -> dict:
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_state(path: str, state: dict) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")


def main() -> int:
    state = load_state(config.STATE_FILE)
    failures: dict = state.setdefault("check_failures", {})
    persistent = []
    with RetrySession() as session:
        ctx = Context(session)
        for check in (check_used, check_national, check_highlander, check_new_price, maybe_send_summary):
            name = check.__name__
            try:
                check(ctx, state)
            except Exception as e:  # jedna awaria nie blokuje pozostałych sprawdzeń
                failures[name] = failures.get(name, 0) + 1
                print(f"Błąd w {name} ({failures[name]}. raz z rzędu): {e!r}", file=sys.stderr)
                if failures[name] >= config.FAIL_AFTER:
                    persistent.append(name)
            else:
                failures.pop(name, None)
    if not failures:
        state.pop("check_failures")
    # raz w miesiącu zmiana w pliku -> commit, żeby GitHub nie wyłączył harmonogramu
    state["heartbeat"] = now().strftime("%Y-%m")
    save_state(config.STATE_FILE, state)
    # pojedyncze awarie stron to szum; czerwony run dopiero gdy problem się utrzymuje
    if persistent:
        print(f"Utrzymujące się błędy: {', '.join(persistent)}", file=sys.stderr)
    return 1 if persistent else 0


if __name__ == "__main__":
    sys.exit(main())
