# (Archiwum) Obsługa klientów w GitHub Actions – wyłączona 15.12.2026

Działa w chmurze GitHuba: workflow `.github/workflows/obsluga.yml`, bez komputera Mateusza i bez wpisywania haseł
(skrzynki: sekrety KONTA_JSON + KONTA_HASLO jak wysyłka; Claude: sekret ANTHROPIC_API_KEY; DKIM: DKIM_KLUCZ). Jeden job pracuje ~50 min
(przebieg co 5 min), zapisuje zaszyfrowany stan (LEADY_HASLO; cache + artefakt `obsluga-stan`) i sam uruchamia następny, 6:00–21:30.
Powiadomienia do Mateusza: sekret POWIADOM_EMAIL, a bez niego TEST_ODBIORCA. Model: zmienna CLAUDE_MODEL (domyślnie claude-opus-5-5).

Etapy klienta (Claude prowadzi sam, Mateusz tylko płatności i telefony):
1. Odpowiedź na cold mail: pytania i ceny z oferty (`oferta.md`, kwoty z listy `dozwolone_kwoty`) wychodzą automatycznie.
2. „Tak, poproszę” → od razu darmowe demo: Claude robi stronę HTML (`strony.py`), Chrome robi zrzuty (komputer + telefon),
   klient dostaje je w załączniku. Uwagi → kolejna wersja (do 3 wersji demo). Dane firmy z bazy wysyłki (CEIDG), zdjęcia/logo z maili klienta.
3. „Bierzemy” → warunki (1 900 zł, 50% zaliczki) + prośba o dane do faktury; Mateusz dostaje „[Styk Z#n] Płatność” z danymi.
   Mateusz odpisuje „zapłacone” → klient dostaje potwierdzenie, dzień później projekt strony (do 4 wersji z poprawkami).
4. Akceptacja projektu → „[Styk Z#n]” druga rata; „zapłacone” → klient dostaje potwierdzenie, Mateusz paczkę ZIP strony do publikacji.
Rozmowy telefoniczne: Claude umawia termin, Mateusz dostaje zaproszenie .ics. Skargi/RODO/nietypowe → do Mateusza.
Ochrona: nic dwa razy (sprawdzenie „Wysłanych”), nic do wypisanych/odmawiających, stykcompany.pl nigdy nie wysyła,
publiczny log bez adresów i treści.

# Obsługa klientów – Windows Mateusza, subskrypcja Claude (od 15.12.2026 wieczorem)

Decyzja Mateusza 15.12: wszystko przez jego subskrypcję Claude (Claude Code na Windowsie), API tylko awaryjnie (STYK_API=1, limit 100 USD/mies.).
Wersja w GitHub Actions (PR 19) jest usunięta. Instalacja: jedna linijka w PowerShell (niżej), hasło do skrzynek wkleja się raz.

    irm https://raw.githubusercontent.com/mmatioskcode/cold-leady/main/odpowiedzi/instaluj.ps1 | iex

Harmonogram zadań: co 15 min, 7:00–22:00. Każdy przebieg:
1. Czyta 42 skrzynki (tylko odczyt), `claude -p` bez narzędzi decyduje o każdej nowej wiadomości (prompt.md + szablony.md + oferta.md).
2. Pytania i ceny z oferty – odpowiedź od razu. „Tak, poproszę” → demo do kolejki.
3. Dema (strony.py): `claude -p` z narzędziami do plików i wyszukiwania (bez Basha), Twój prompt `StykPoczta\demo\prompt.md`,
   wzory `StykPoczta\demo\wzory\<wzór>\`, skill frontend-design → brief.md → strona/index.html → szybkie sprawdzenie →
   Cloudflare Pages (https://styk-demo.pages.dev/<firma>/, darmowe, także komercyjnie; Vercel Hobby jest tylko niekomercyjny) →
   klient dostaje link. Uwagi/odrzucenie → nowa wersja (inny wzór), do 3 wersji; potem do Mateusza.
4. „Podoba się / bierzemy” → wycena z oferty + powiadomienie „[Styk Z#n]” do Mateusza; od tej chwili klienta prowadzi Mateusz
   (każda jego wiadomość idzie do Mateusza).
Powiadomienia: na kontakt@getstykcompany.pl (webmail dpoczta.pl); odpowiedź OK/NIE/uwaga na szkic działa też z webmaila.
Odpowiedzi z Windowsa idą bez własnego podpisu DKIM (DMARC przechodzi przez SPF dhostingu).


# Obsługa odpowiedzi (Windows Mateusza + Claude Code z subskrypcji)

Instrukcja dla Mateusza: [INSTRUKCJA.md](INSTRUKCJA.md). Tu opis techniczny.

## Podział pracy
- GitHub (`wysylka/wysylka.py`, co 30 min w oknie pon–pt): mail 1, FU1, FU2; czyta INBOX/Junk wszystkich kont i **sam** zatrzymuje
  sekwencję po odpowiedzi, wypisie albo odbiciu. Bez zmian.
- Windows (`odpowiedzi/obsluga.py`, Harmonogram zadań 8/11/14/17/20, codziennie): czyta te same skrzynki (SELECT readonly,
  BODY.PEEK – niczego nie przenosi, nie kasuje, nie oznacza), więc nie przeszkadza GitHubowi. Własny stan w `%USERPROFILE%\StykPoczta\stan.sqlite`.

Zamiast przekierowania wszystkich skrzynek (np. 42 na Hostido) do jednej zbiorczej program czyta wszystkie konta bezpośrednio: odpowiedź i tak musi wyjść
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
   na który przyszła; odpowiedź bez cytatu (nic od obcej osoby nie wychodzi z naszej domeny). Automatycznie wychodzi tylko odpowiedź
   w kategorii zainteresowany/pytanie/rozmowa na mail, którego References wskazują nasz cold mail (księga „Cold-wyslane”, czytana
   readonly) albo naszą wcześniejszą odpowiedź; bez słów odmowy/wypisu (ten sam WYPIS_RE co w wysylka.py), kwot (zł/EUR/słownie),
   linków spoza `dozwolone_linki`, obcych adresów e-mail, załączników klienta, nawiasów/placeholderów, do 1200 znaków, maks. 25 na przebieg.
   Odmowa/wypis/autoodpowiedź/spam → nic; RODO/skarga → zawsze do Mateusza; `umow` tylko w wolnym terminie (bez świąt), zmiana terminu
   = to samo wydarzenie .ics (UID, SEQUENCE). Kilka maili od jednej osoby w przebiegu → obsługiwany najnowszy; nowa wiadomość unieważnia
   czekający szkic. stykcompany.pl nigdy nie wysyła. Kopia odpowiedzi trafia do „Wysłanych” konta (nie do „Cold-wyslane”).
6. Wysyłka przerwana w niepewnym miejscu (status `wysylanie`) nie jest ponawiana – idzie do Mateusza do sprawdzenia; błąd SMTP, który na
   pewno oznacza brak wysyłki (logowanie, odmowa adresata, brak połączenia), jest ponawiany w następnym przebiegu. Błąd Claude 3 razy → do Mateusza.
   Przy pierwszym starcie kursor IMAP = najwyższy istniejący UID, zaczytane tylko ostatnie `start_od_dni` dni.
7. Claude Code: `claude -p` bez narzędzi (zostaje tylko StructuredOutput), `--setting-sources ""`, `--disable-slash-commands`,
   `CLAUDE_CODE_DISABLE_CLAUDE_MDS=1`, `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` – prywatna konfiguracja Mateusza nie wpływa na decyzje.
   `--bare` odpada, bo nie działa z logowaniem subskrypcją.

## Pliki
- `obsluga.py` – program (sama biblioteka standardowa Pythona 3.9+, bez pip).
- `prompt.md`, `szablony.md` – instrukcje dla Claude (nadpisywane przy aktualizacji; własną wersję można położyć w `StykPoczta\`).
- `oferta.md`, `ustawienia.przyklad.json` – kopiowane do `StykPoczta\` tylko przy pierwszej instalacji.
- Serwer poczty: `imap_host`/`smtp_host` w `ustawienia.json` (domyślny) albo osobno w bloku konta w `konta.json`. Foldery rozpoznawane
  w stylu OVH/Zimbra („Junk”, „Sent”, „Cold-wyslane”) i Dovecot z Hostido/DirectAdmin („INBOX.spam”, „INBOX.Sent”, „INBOX.Cold-wyslane”).
- `konta.przyklad.json` – wzór `%USERPROFILE%\.styk\konta.json` (format sekretu `KONTA_JSON`).
- `instaluj.ps1`, `StykPoczta-zadanie.xml` – instalator i zadanie Harmonogramu.
- `test_obsluga.py` – `python -m pytest -q odpowiedzi/test_obsluga.py` (atrapa IMAP/SMTP/Claude).
