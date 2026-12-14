# Wysyłka cold maili (GitHub Actions, repo cold-leady)

Pliki do repo `mmatioskcode/cold-leady`:
- `wysylka/wysylka.py`, `wysylka/sekwencje.json`, `wysylka/test_wysylka.py`
- `.github/workflows/wysylka.yml`

## Co robi
Co 30 min w dni robocze 8–16 (bez świąt): importuje nowe partie leadów z workflow „Cold leady”, czyta skrzynki nadawców (IMAP)
(odpowiedzi, odbicia, wypisania), wysyła follow-upy i nowe maile 1. Sekwencja: mail 1 → FU1 po 3 dniach rob. → FU2 po 4 kolejnych,
w jednym wątku, z tego samego adresu. Limit 35/domenę/dzień po rozgrzaniu (rampa 5→10→…→35 przez ~30 dni realnej wysyłki).
Każdy wysłany mail ma kopię w folderze IMAP „Cold-wyslane” na koncie nadawcy (księga; w Dovecocie Hostido/domena.pl to `INBOX.Cold-wyslane`, prefiks wykrywany sam przez NAMESPACE/LIST): nawet jeśli stan w GitHubie się cofnie, firma nie dostanie drugiego maila 1.

## Ustawienia (Settings → Secrets and variables → Actions) – wpisuje Mateusz
Sekrety:
- `KONTA_JSON` – skrzynki nadawców (domena.pl + hosting Hostido: jedna skrzynka na domenę, 42 konta), np.
  `[{"login":"kontakt@getstykcompany.pl","haslo":"…","nadawcy":["kontakt@getstykcompany.pl"]},
    {"login":"kontakt@trystykcompany.pl","haslo":"…","nadawcy":["kontakt@trystykcompany.pl"],"smtp_host":"…","imap_host":"…"}]`
  `smtp_host`/`imap_host` (oraz `smtp_port`/`imap_port`, domyślnie 465/993 SSL) wpisz tylko przy kontach na innym serwerze
  niż domyślny, np. na darmowej poczcie domena.pl. Nazwy serwerów są w panelu Hostido / domena.pl (konfiguracja programu pocztowego).
- `TEST_ODBIORCA` – Twój adres do testu (np. Gmail)
- `LEADY_HASLO` – już jest
Zmienne:
- `SMTP_HOST`, `IMAP_HOST` – domyślny serwer poczty dla kont bez własnego `smtp_host`/`imap_host` (bez nich skrypt się zatrzyma)
- `STOPKA` – opcjonalna (decyzja 14.12: domyślnie brak stopki); jeśli ustawiona, `\n` = nowa linia, bez nawiasów [ ]
- `WYSYLKA_WLACZONA` = `tak` dopiero po opinii prawnika
- `TRYB_HARMONOGRAM` = `produkcja`, gdy harmonogram ma wysyłać (domyślnie sucho)
- opcjonalnie `CEL_NOWYCH` (500), `LIMIT_DOMENA` (35), `NADAWCA_NAZWA`

## Start
1. Actions → Wysyłka → Run workflow → `test` (po 3 maile z każdego aliasu na TEST_ODBIORCA) – sprawdzić, czy dochodzą do skrzynki odbiorczej.
2. Run workflow → `produkcja` + `pierwszy_start = tak` (jeden raz).
3. Ustawić `TRYB_HARMONOGRAM=produkcja`.
STOP po odbiciach > 2%: przebieg na czerwono (mail z GitHuba); po wyjaśnieniu Run workflow → `produkcja` + `wznow = tak`.

## Testy
`pip install pytest aiosmtpd && python -m pytest -q wysylka/test_wysylka.py` (16 testów na atrapie SMTP i IMAP, także Dovecota; ok. 4,5 min).
