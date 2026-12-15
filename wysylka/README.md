# Wysyłka cold maili (GitHub Actions, repo cold-leady)

Pliki do repo `mmatioskcode/cold-leady`:
- `wysylka/wysylka.py`, `wysylka/sekwencje.json`, `wysylka/test_wysylka.py`
- `.github/workflows/wysylka.yml`

## Co robi
Co 30 min w dni robocze 8–16 (bez świąt): importuje nowe partie leadów z workflow „Cold leady”, czyta skrzynki nadawców (IMAP)
(odpowiedzi, odbicia, wypisania), wysyła follow-upy i nowe maile 1. Sekwencja: mail 1 → FU1 po 3 dniach rob. → FU2 po 4 kolejnych,
w jednym wątku, z tego samego adresu. Limit 36/domenę/dzień po rozgrzaniu (42×36 = 1512 ≥ 500+500+500; rampa 5→10→…→36 przez ~30 dni realnej wysyłki).
Każdy wysłany mail ma kopię w folderze IMAP „Cold-wyslane” na koncie nadawcy (księga; w Dovecocie Hostido/domena.pl to `INBOX.Cold-wyslane`, prefiks wykrywany sam przez NAMESPACE/LIST): nawet jeśli stan w GitHubie się cofnie, firma nie dostanie drugiego maila 1.

## Ustawienia (Settings → Secrets and variables → Actions) – wpisuje Mateusz
Sekrety:
- `KONTA_HASLO` – jedno hasło wspólne dla wszystkich skrzynek (wpisuje tylko Mateusz)
- `DKIM_KLUCZ` – prywatny klucz RSA (PEM) do własnego podpisu DKIM; rekord TXT `styk._domainkey.<domena>` (selektor w zmiennej `DKIM_SELEKTOR`, domyślnie `styk`) jest w DNS wszystkich 42 domen. Bez sekretu maile idą bez podpisu.
- `KONTA_JSON` – lista skrzynek nadawców BEZ haseł (42 konta kontakt@<domena> w dhostingu), np.
  `[{"login":"kontakt@getstykcompany.pl","nadawcy":["kontakt@getstykcompany.pl"]}, …]`
  Konto może mieć własne `"haslo"` (wtedy ma pierwszeństwo przed `KONTA_HASLO`) oraz własne `smtp_host`/`imap_host`
  (i `smtp_port`/`imap_port`, domyślnie 465/993 SSL), jeśli jest na innym serwerze niż domyślny.
- `TEST_ODBIORCA` – Twój adres do testu (np. Gmail)
- `LEADY_HASLO` – już jest
Zmienne:
- `SMTP_HOST`, `IMAP_HOST` – domyślny serwer poczty (dhosting: `smtp.dpoczta.pl`, `imap.dpoczta.pl`) dla kont bez własnego `smtp_host`/`imap_host` (bez nich skrypt się zatrzyma)
- `STOPKA` – opcjonalna (decyzja 14.12: domyślnie brak stopki); jeśli ustawiona, `\n` = nowa linia, bez nawiasów [ ]
- `WYSYLKA_WLACZONA` = `tak` dopiero po opinii prawnika
- `TRYB_HARMONOGRAM` = `produkcja`, gdy harmonogram ma wysyłać (domyślnie sucho)
- opcjonalnie `CEL_NOWYCH` (500), `LIMIT_DOMENA` (36), `NADAWCA_NAZWA`

## Start
1. Actions → Wysyłka → Run workflow → `test` (po 3 maile z każdego aliasu na TEST_ODBIORCA) – sprawdzić, czy dochodzą do skrzynki odbiorczej.
2. Run workflow → `produkcja` + `pierwszy_start = tak` (jeden raz).
3. Ustawić `TRYB_HARMONOGRAM=produkcja`.
STOP po odbiciach > 2%: przebieg na czerwono (mail z GitHuba); po wyjaśnieniu Run workflow → `produkcja` + `wznow = tak`.

## Testy
`pip install pytest aiosmtpd && python -m pytest -q wysylka/test_wysylka.py` (16 testów na atrapie SMTP i IMAP, także Dovecota; ok. 4,5 min).
