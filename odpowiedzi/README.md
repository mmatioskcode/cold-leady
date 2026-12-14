# Obsługa odpowiedzi (Windows Mateusza + Claude Code z subskrypcji)

Instrukcja dla Mateusza: [INSTRUKCJA.md](INSTRUKCJA.md). Tu opis techniczny.

## Podział pracy
- GitHub (`wysylka/wysylka.py`, co 30 min w oknie pon–pt): mail 1, FU1, FU2; czyta INBOX/Junk wszystkich kont i **sam** zatrzymuje
  sekwencję po odpowiedzi, wypisie albo odbiciu. Bez zmian.
- Windows (`odpowiedzi/obsluga.py`, Harmonogram zadań 8/11/14/17/20, codziennie): czyta te same skrzynki (SELECT readonly,
  BODY.PEEK – niczego nie przenosi, nie kasuje, nie oznacza), więc nie przeszkadza GitHubowi. Własny stan w `%USERPROFILE%\StykPoczta\stan.sqlite`.

Zamiast przekierowania 8 kont do jednej zbiorczej skrzynki program czyta wszystkie konta bezpośrednio: odpowiedź i tak musi wyjść
przez SMTP konta, na które klient odpisał (SPF/DKIM tej domeny), więc hasła wszystkich kont są potrzebne na Windowsie, a przekierowanie
dodawałoby ryzyko, że GitHub nie zobaczy odpowiedzi w INBOX (gdy przekierowanie nie zostawia kopii). Efekt jest ten sam: jedno miejsce obsługi.

## Przebieg
1. Pobiera nowe wiadomości (UID > ostatni; przy pierwszym starcie z ostatnich `start_od_dni` dni).
2. Bez Claude odrzuca: odbicia, nasze własne adresy, temat „wypisz” (List-Unsubscribe), autoodpowiedzi.
3. Odpowiedzi Mateusza na powiadomienia `[Styk #N]` (From = `powiadom_email` + In-Reply-To = Message-ID powiadomienia):
   `OK` → wysyła szkic, `NIE` → odrzuca, inny tekst → Claude robi poprawiony szkic #N+1.
4. Każda nowa wiadomość → `claude -p` **bez narzędzi** (`--tools ""`, bez MCP, `dontAsk`), prompt systemowy = `prompt.md` + `szablony.md`
   + `oferta.md`, wynik w JSON wg schematu (`--json-schema`). Decyzja: odpowiedz / szkic / umow / eskaluj / brak.
5. Twarde zasady w Pythonie (niezależne od Claude): odbiorca = nadawca wiadomości (Reply-To tylko w tej samej domenie), nadawca = alias,
   na który przyszła; auto-odpowiedź tylko bez kwot, linków spoza `dozwolone_linki`, załączników klienta, nawiasów/placeholderów,
   do 1200 znaków, maks. 25 na przebieg; `chce_demo`/`rodo_skarga`/`inne_wazne` nigdy automatycznie; `umow` tylko w wolnym terminie;
   stykcompany.pl nigdy nie wysyła. Kopia odpowiedzi trafia do folderu „Wysłane” konta (nie do „Cold-wyslane”).
6. Przerwana wysyłka (status `wysylanie`) nie jest ponawiana – idzie do Mateusza do sprawdzenia. Błąd Claude 3 razy → do Mateusza.

## Pliki
- `obsluga.py` – program (sama biblioteka standardowa Pythona 3.9+, bez pip).
- `prompt.md`, `szablony.md` – instrukcje dla Claude (nadpisywane przy aktualizacji; własną wersję można położyć w `StykPoczta\`).
- `oferta.md`, `ustawienia.przyklad.json` – kopiowane do `StykPoczta\` tylko przy pierwszej instalacji.
- `konta.przyklad.json` – wzór `%USERPROFILE%\.styk\konta.json` (format sekretu `KONTA_JSON`).
- `instaluj.ps1`, `StykPoczta-zadanie.xml` – instalator i zadanie Harmonogramu.
- `test_obsluga.py` – `python -m pytest -q odpowiedzi/test_obsluga.py` (atrapa IMAP/SMTP/Claude).
