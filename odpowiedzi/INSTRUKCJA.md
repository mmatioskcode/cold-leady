> **Aktualna instalacja (15.12.2026):** jedna linijka z README.md; hasło wklejasz raz, reszta (Python, Node, skill, harmonogram) sama.

# Obsługa odpowiedzi na Windowsie – instrukcja krok po kroku

Co to robi: komputer z Windowsem w domu 5 razy dziennie (8:00, 11:00, 14:00, 17:00, 20:00) czyta skrzynki pocztowe wszystkich domen wysyłkowych,
Claude (Twoja subskrypcja) czyta każdą odpowiedź firmy i:
- na proste odpowiada sam (z tego adresu, na który firma odpisała, w tym samym wątku),
- umawia rozmowy telefoniczne w wolnych terminach i wysyła Ci zaproszenie do kalendarza,
- „chcę demo”, ceny, oferty → przysyła Ci **szkic** mailem: odpisujesz **OK** (wysyła), **NIE** (odrzuca) albo piszesz, co zmienić,
- skargi, RODO, sprawy nietypowe → przysyła Ci mailem do ręcznej obsługi, sam nie odpisuje,
- odmowy, wypisy, autoodpowiedzi → nic nie robi (FU1/FU2 i tak zatrzymuje skrypt w GitHubie).

Wieczorem (po 19:00) dostajesz podsumowanie dnia.

Ile kosztuje: 0 zł. Python i Claude Code są darmowe, Claude działa z Twojej subskrypcji.

---

## Zanim zaczniesz

- Skrzynki pocztowe muszą już istnieć (te same co w sekrecie `KONTA_JSON` w GitHubie, np. 42 skrzynki na Hostido – po jednej na domenę).
- Windows 10 lub 11, zalogowany na Twoim koncie, z internetem.
- Komputer nie może się usypiać: **Ustawienia → System → Zasilanie → Ekran i uśpienie → „Uśpij komputer po”: Nigdy** (przy zasilaniu z sieci).
  Ekran może się wyłączać. Nie wylogowuj się z Windowsa (blokada ekranu Win+L jest OK).
  Po restarcie (np. po aktualizacji Windows) program ruszy dopiero, gdy zalogujesz się na swoje konto Windows.

## Krok 1. Instalacja (jedna linijka, ok. 5 minut)

1. Kliknij **Start**, wpisz `PowerShell`, kliknij **Windows PowerShell** (zwykły, nie „jako administrator”).
2. Wklej tę linijkę i naciśnij Enter:

   ```
   irm https://raw.githubusercontent.com/mmatioskcode/cold-leady/main/odpowiedzi/instaluj.ps1 | iex
   ```

3. Instalator sam: doinstaluje Pythona i Claude Code (jeśli ich nie ma), pobierze program do `C:\Users\<Ty>\StykPoczta\`,
   dodaje zadanie „StykPoczta” do Harmonogramu zadań i otworzy trzy pliki w Notatniku.
   Jeśli Windows zapyta o zgodę na instalację Pythona – kliknij **Tak**.

## Krok 2. Uzupełnij trzy pliki (otworzą się same w Notatniku)

**a) `konta.json` – hasła do skrzynek** (leży w `C:\Users\<Ty>\.styk\`, tylko na tym komputerze, nigdy nie wysyłaj go nikomu ani do czatu).
To ten sam tekst co sekret `KONTA_JSON` w GitHubie (GitHub nie pokaże go ponownie, więc wpisz go jeszcze raz albo wklej ze swojej kopii).
Wzór (jeden blok `{…}` na każdą skrzynkę – przy 42 domenach będzie 42 bloków – oddzielone przecinkami, bez przecinka po ostatnim):

```
[
  {"login": "kontakt@getstykcompany.pl", "haslo": "HASLO1", "nadawcy": ["kontakt@getstykcompany.pl"]},
  {"login": "kontakt@trystykcompany.pl", "haslo": "HASLO2", "nadawcy": ["kontakt@trystykcompany.pl"]}
]
```

`login` = adres skrzynki, `haslo` = jej hasło, `nadawcy` = adresy, z których ta skrzynka wysyła (zwykle tylko ona sama; aliasy dopisz, jeśli są).
Jeśli któraś skrzynka jest na innym serwerze niż reszta, dopisz w jej bloku `"imap_host": "…", "smtp_host": "…"`. Jeśli hasło zawiera znak `"` albo `\`,
wpisz przed nim `\` (np. `ab\"cd`). Zapisz (Ctrl+S).

**b) `ustawienia.json`** (w `C:\Users\<Ty>\StykPoczta\`):
- `powiadom_email` – Twój adres (np. Gmail), na który mają przychodzić szkice, rozmowy i podsumowania. **Obowiązkowe.**
- `imap_host` i `smtp_host` – adres serwera poczty (ten sam, który wpisuje się w programie pocztowym; w Hostido jest w panelu hostingu
  przy kontach e-mail, w domena.pl – w panelu poczty). **Obowiązkowe.** Porty zostaw 993 i 465, chyba że panel podaje inne.
- `podpis` – podpis pod odpowiedziami (`\n` = nowa linia), domyślnie `"Pozdrawiam\nMateusz Lech\nStykCompany"` (możesz dopisać telefon: `"Pozdrawiam\nMateusz Lech\nStykCompany\ntel. …"`).
- `rozmowy` – kiedy możesz rozmawiać: dni tygodnia (1 = poniedziałek … 5 = piątek), godziny `od`–`do`, długość rozmowy w minutach,
  `najwczesniej_za_godzin` (ile godzin od teraz najwcześniej), `dni_naprzod`.
- `zajete` – Twoje zajęte okna, np. urlop: `[["2026-12-24 00:00", "2026-12-28 23:59"]]`.
- `dozwolone_linki` – linki, które Claude może podawać sam, np. `["https://stykcompany.pl"]`. Inne linki → szkic.
- `model` – zostaw puste (domyślny model z subskrypcji) albo wpisz `"opus"` / `"sonnet"`.
Zapisz (Ctrl+S). Uwaga na przecinki i cudzysłowy – jeśli test (krok 4) zgłosi błąd w ustawieniach, sprawdź je.

**c) `oferta.md`** – ceny i warunki są już wpisane ze stykcompany.pl (strona od 1 900 zł, 7 dni, demo w 2 dni, domena i hosting po stronie
klienta, opieka od 100 zł/mies.). Zmieniasz tylko, gdy zmieni się cennik. Odpowiedzi z cenami i tak przychodzą do Ciebie jako szkic do OK. Zapisz.

## Krok 3. Zaloguj Claude Code (raz)

W folderze `C:\Users\<Ty>\StykPoczta` kliknij dwa razy **LOGOWANIE.cmd**. Otworzy się przeglądarka: zaloguj się kontem z subskrypcją Claude.
Gdy w czarnym oknie pojawi się Claude, wpisz `/exit`, Enter, i zamknij okno.

## Krok 4. Test

Otwórz folder `C:\Users\<Ty>\StykPoczta` (instalator sam go otworzy) i kliknij dwa razy **TEST.cmd**.

Powinno wyjść: każde konto `IMAP … OK`, `Claude Code: OK`, `Mail testowy … wysłany`, na końcu `WYNIK: wszystko działa`.
Sprawdź, czy mail testowy dotarł na Twój adres (zajrzyj też do Spamu i oznacz „To nie spam”).
W Gmailu dodaj filtr, żeby powiadomienia nigdy nie trafiały do spamu: w wyszukiwarce Gmaila wpisz `subject:"[Styk"`,
kliknij ikonę filtrów (suwaki) → „Utwórz filtr” → zaznacz „Nigdy nie wysyłaj do spamu” → „Utwórz filtr”.

Gotowe. Od teraz wszystko dzieje się samo o 8, 11, 14, 17 i 20.

---

## Na co dzień

- **Szkic** przychodzi mailem z tematem `[Styk #12] Szkic do zatwierdzenia …`. Kliknij „Odpowiedz” i napisz:
  - `OK` – szkic idzie do klienta bez zmian,
  - `NIE` – nic nie idzie,
  - albo po prostu napisz, co zmienić („dodaj, że demo będzie w czwartek”) – za kilka godzin dostaniesz poprawiony szkic #13.
  Decyzja wykona się w najbliższym przebiegu (maks. ok. 3 godziny, w nocy rano).
- **Rozmowa** – mail `[Styk] Rozmowa wtorek 16.12 o 10:00: Firma X` z plikiem `.ics`: kliknij go, żeby dodać do kalendarza.
  Numer telefonu klienta jest w treści.
- **Do Ciebie** – mail `[Styk] Do Ciebie: …`: Claude nie odpisał, odpowiedz sam z poczty (webmail) z adresu podanego w mailu.
- Nie usuwaj i nie przenoś maili z folderu „Odebrane” na skrzynkach wysyłkowych – skrypt w GitHubie też je czyta, żeby zatrzymać follow-upy.

## Ręcznie, gdy chcesz

W folderze `C:\Users\<Ty>\StykPoczta` kliknij dwa razy:
- **TERAZ.cmd** – uruchom obsługę teraz, bez czekania,
- **SZKICE.cmd** – lista szkiców czekających na decyzję,
- **ZATWIERDZ.cmd** / **ODRZUC.cmd** – decyzja bez maila (zapyta o numer). Szkic możesz wcześniej poprawić w Notatniku:
  `StykPoczta\szkice\0012.txt` – zmieniasz tylko tekst pod pierwszą pustą linią,
- **TERMINY.cmd** – Twoje wolne terminy na rozmowy.

## Aktualizacja

Wklej ponownie linijkę z kroku 1. Twoje pliki (hasła, ustawienia, oferta, historia) zostają.

## Gdy coś nie działa

- Dziennik: `C:\Users\<Ty>\StykPoczta\logi\` (plik z bieżącym miesiącem). Jest tam każdy przebieg i każdy błąd.
- „Claude: błąd … login / authentication” – kliknij LOGOWANIE.cmd i zaloguj się ponownie.
- „BŁĄD w pliku JSON … linia N” – w `ustawienia.json` albo `konta.json` brakuje przecinka lub cudzysłowu w tej linii.
- Zadanie nie startuje – Start → „Harmonogram zadań” → Biblioteka → „StykPoczta”: kolumna „Wynik ostatniego uruchomienia”.
  Prawy klik → „Uruchom” odpala ręcznie.
- Wyłączenie: w Harmonogramie prawy klik na „StykPoczta” → „Wyłącz”.
