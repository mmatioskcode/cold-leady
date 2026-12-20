# Cold leady

Codzienne zbieranie leadów do cold maili: firmy z CEIDG, które mają e-mail i nie mają strony www.
Działa w GitHub Actions (workflow „Cold leady”), w dni robocze, partia 500 leadów na dzień.

Repo jest publiczne, ale dane firm nie są: plik z leadami jest szyfrowany hasłem z sekretu `LEADY_HASLO`,
a log i podsumowanie zawierają tylko liczby.

## Sekrety (Settings → Secrets and variables → Actions)

| Sekret | Co to |
|---|---|
| `CEIDG_TOKEN` | token API hurtowni danych CEIDG |
| `ANTHROPIC_API_KEY` | klucz API Claude (Haiku 5.5 ocenia nazwy firm i zgaduje domeny) |
| `LEADY_HASLO` | dowolne długie hasło do szyfrowania pliku z leadami |
| `MILLIONVERIFIER_API_KEY` | opcjonalnie: klucz MillionVerifier. Z nim do pliku trafiają tylko adresy „ok” i catch-all (maks. 10% partii, kolumna `weryfikacja`); invalid/unknown odpadają. Bez niego `weryfikacja` = `nie_sprawdzono`. |

Zawsze (za darmo) skrypt odrzuca adresy, których domena nie ma rekordu MX.

Plik ma kolumny z planu wysyłki („Wejście z leadgenu”): `email, imie, firma, branza, miasto, www, sytuacja, obserwacja, zrodlo_adresu, data_pozyskania`, a dalej `weryfikacja, klasa, telefon, wojewodztwo, pkd, nip, pkd_glowny`.

## Branża

Branża (a więc sekwencja maili) idzie z **PKD głównego** firmy i jej nazwy (`branze.py`), nie z kodu, po którym CEIDG ją znalazł.
Wyszukiwarka CEIDG zwraca firmy z danym kodem wśród wszystkich ich PKD, więc np. biuro rachunkowe z 5621Z „na zapas” dostawało
mail o sali weselnej. Dla kodów szerszych niż branża (katering, mechanicy, elektrycy, sklepy odzieżowe, lekarze specjaliści,
stolarka budowlana) potrzebna jest też pasująca nazwa firmy. Firma bez pasującej branży nie jest leadem.

Leady zebrane wcześniej (bez kolumny `pkd_glowny`) przebieg sprawdza po NIP i zapisuje `korekta_<run>.csv` w artefakcie
`leady-…`. Wysyłka pisze tylko do leadów ze sprawdzoną branżą; zła branża = status `zla_branza` (bez kolejnych maili).

## Pobranie leadów

1. Actions → Cold leady → przebieg → Artifacts → `leady-…` (pobiera się .zip).
2. `bash odszyfruj.sh ~/Downloads/leady-….zip` i wpisz hasło. Obok powstaje `leady_RRRR-MM-DD_….csv`.

Ręczne uruchomienie: Actions → Cold leady → Run workflow (`sonda` = test połączenia z CEIDG).
