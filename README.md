# RAV4 watch

Powiadomienia na telefon o:

1. **nowych ofertach używanych Toyot RAV4** na [pewneauto.pl](https://pewneauto.pl/) w **22 salonach
   Toyota i Lexus w Warszawie i okolicach** (do ~35 km od centrum) – tylko hybrydy,
   rocznik **od 2023** (dodatkowo: o obniżce ceny już obserwowanej oferty). Powiadomienie zawiera:
   - **🎯 EXECUTIVE 4x4** w tytule i najwyższy priorytet (5) dla poszukiwanej wersji – rozpoznawanej
     po wersji i napędzie ze strony oferty lub z tytułu („EXECUTIVE_4X4”, „Executive AWD”…); gdy napędu
     nie da się ustalić, oferta też jest oznaczona („EXECUTIVE 4x4?”), żeby jej nie przegapić,
   - **⭐ ŻERAŃ** w tytule dla ofert z salonu Żerań (znajomy mechanik); oba znaczniki mogą wystąpić razem,
   - priorytety: poszukiwana wersja 5, nowa oferta z Żerania 5, inna nowa oferta 4; obniżka ceny:
     poszukiwana wersja 5, Żerań 4, pozostałe 3,
   - wersję i napęd, kolor, oznaczenia (bezwypadkowy, salon PL, FV 23%),
   - **tapicerkę**: oferty z jasną tapicerką (jasna/beżowa/kremowa w polu „Tapicerka” lub w opisie,
     obok słów o wnętrzu) mają **⚠️ jasna tapicerka** w tytule – nie są odrzucane. Strona oferty podaje
     zwykle tylko materiał („Skórzana”) albo „-”, nigdy kolor, więc najczęściej zobaczysz
     „tapicerka: nieznana – sprawdź” lub „kolor nieznany – sprawdź zdjęcia”,
   - **porównanie z rynkiem** – medianę cen podobnych RAV4 (rocznik, przebieg, napęd) z całej Polski
     w programie Toyota Pewne Auto i różnicę w %,
   - dane do sprawdzenia auta na [historiapojazdu.gov.pl](https://historiapojazdu.gov.pl/)
     (nr rejestracyjny, VIN, data 1. rejestracji),
   Dodatkowo **🚙 Toyota Highlander** z całej Polski (pewneauto.pl): rocznik **od 2023**, cena
   **do 200 000 zł** – powiadomienie o każdej nowej ofercie (priorytet 5, z VIN do historiapojazdu.gov.pl)
   i o obniżce (priorytet 4). Pierwsze uruchomienie wysyła listę obecnych ofert. Oferta bez ceny nie
   pasuje. Ustawienia: `HIGHLANDER_*` i `WATCH_HIGHLANDER` w `carwatch/config.py`.
2. **promocji na nowego RAV4** – gdy cena bazowa „od …” na
   [toyota.pl/nowe-samochody/rav4](https://www.toyota.pl/nowe-samochody/rav4) spadnie poniżej **175 000 zł**.

3. **podsumowaniu tygodnia** (niedziela po 18:00) – wszystkie obserwowane oferty od najlepszej
   względem rynku (🎯 poszukiwana wersja na górze), z liczbą dni na stronie, historią obniżek oraz
   listą aut, które zniknęły (sprzedane/zdjęte). Na początku statystyka z dziennika krajowego (niżej). Ręcznie: **Actions → RAV4 watch → Run workflow → „Wyślij teraz podsumowanie”**.

Skrypt uruchamia się co godzinę w GitHub Actions (wyzwalany z cron-job.org, patrz niżej) i zapisuje znane oferty w `state.json`.

**Dziennik krajowy** (`national_log.json`): co najmniej co 6 godzin skrypt przegląda wszystkie
hybrydowe RAV4 od 2023 w programie Toyota Pewne Auto w całej Polsce i zapisuje każdą ofertę
w poszukiwanej wersji (wersja z tytułu oferty; napęd z tytułu, a gdy go brak – ze strony oferty):
`first_seen`, `last_seen`, cenę pierwszą i obecną, rocznik, przebieg, salon. Oferty widoczne przy
pierwszym skanie mają `"seeded": true` (nie wiadomo, kiedy się pojawiły) i nie wchodzą do statystyki
„nowe / ile dni na stronie”. Wpisy niewidziane od 180 dni są usuwane. Po kilku tygodniach widać,
jak często takie auta się pojawiają i jak szybko znikają.

**Oferty daleko od Warszawy**: nowa oferta w poszukiwanej wersji z salonu spoza 22 obserwowanych
daje osobne powiadomienie z **📍 DALEKO (miasto)** na początku tytułu i w pierwszej linii treści,
z priorytetem 4 (niższym niż 5 dla takiej oferty w Warszawie). Przychodzi z opóźnieniem do 6 godzin
(częstość skanu krajowego). Wyłączenie: `NOTIFY_FAR_TARGETS = False`.

## Konfiguracja (jednorazowo, ~5 minut)

1. Zainstaluj na telefonie darmową aplikację **ntfy** (Android: Google Play / F-Droid, iPhone: App Store).
2. W aplikacji „Subskrybuj temat” i wpisz trudną do zgadnięcia nazwę, np. `rav4-tomek-8f3k2q9x`
   (temat działa jak hasło – każdy, kto go zna, może czytać powiadomienia).
3. W repozytorium na GitHubie: **Settings → Secrets and variables → Actions → New repository secret**
   - nazwa: `NTFY_TOPIC`, wartość: ta sama nazwa tematu.
4. Upewnij się, że kod jest na domyślnej gałęzi (harmonogram działa tylko tam) i Actions są włączone
   (**Actions** → włącz workflow „RAV4 watch”).
5. Kliknij **Actions → RAV4 watch → Run workflow**. Pierwsze uruchomienie wyśle podsumowanie
   aktualnych ofert; kolejne – tylko nowości.

Opcjonalnie zamiast/obok ntfy: Telegram – sekrety `TELEGRAM_BOT_TOKEN` i `TELEGRAM_CHAT_ID`.

## Niezawodne uruchamianie co godzinę (cron-job.org)

Wbudowany harmonogram GitHuba (`schedule`) jest „best effort”: przy obciążeniu pomija większość
uruchomień (w praktyce 2–3 razy na dobę zamiast 24). Dlatego workflow co godzinę wyzwala darmowa
usługa w chmurze [cron-job.org](https://cron-job.org) przez API (`workflow_dispatch`). Komputer nie musi
być włączony. Cron GitHuba zostaje jako zapas; `concurrency` pilnuje, żeby dwa runy nie szły naraz.

1. **Token GitHuba**: GitHub → **Settings → Developer settings → Personal access tokens →
   Fine-grained tokens → Generate new token**.
   - Repository access: **Only select repositories → rav4-ntfy**
   - Permissions → Repository permissions → **Actions: Read and write** (nic więcej)
   - Ustaw datę wygaśnięcia i zapisz ją sobie w kalendarzu: po wygaśnięciu trzeba wkleić nowy token.
2. **cron-job.org**: załóż konto → **Create cronjob**:
   - URL: `https://api.github.com/repos/Tszos/rav4-ntfy/actions/workflows/watch.yml/dispatches`
   - Harmonogram: co godzinę, np. o minucie 17
   - Zakładka **Advanced**: metoda **POST**, nagłówki
     - `Authorization: Bearer <token z kroku 1>`
     - `Accept: application/vnd.github+json`
     - `X-GitHub-Api-Version: 2022-11-28`
     - `Content-Type: application/json`
   - Request body: `{"ref":"master"}`
   - Włącz powiadomienia e-mail o błędach.
3. Kliknij **Test run**: poprawna odpowiedź to **204 No Content**, a w **Actions** pojawia się nowy run
   „RAV4 watch” (zdarzenie `workflow_dispatch`). 401/403 = zły token lub brak uprawnienia Actions.

Token nie trafia do repozytorium (repo jest publiczne) – jest tylko w cron-job.org.

## Zmiana kryteriów

Wszystko w `carwatch/config.py`: poszukiwana wersja (`TARGET_TRIMS`, `TARGET_DRIVES`; pusty
`TARGET_DRIVES` = dowolny napęd), salony (`DEALERS`, „station-id” z pewneauto.pl; ID i współrzędne salonów są w danych strony
[znajdz-dilera](https://pewneauto.pl/znajdz-dilera)), wyróżnione salony (`FAVORITE_DEALERS`), minimalny rocznik,
rodzaje napędu (domyślnie hybryda i hybryda plug-in), próg ceny nowego RAV4, powiadomienia o obniżkach,
dzień i godzina podsumowania tygodnia, częstość skanu i czas przechowywania dziennika krajowego
(`NATIONAL_SCAN_HOURS`, `NATIONAL_LOG_KEEP_DAYS`).

## Uruchomienie lokalne

```bash
pip install -r requirements.txt
NTFY_TOPIC=twoj-temat python -m carwatch.main
python -m pytest   # testy parserów
```

> Repozytorium wcześniej zawierało scraper Slowhop (nieaktualny) – dostępny w historii gita.
