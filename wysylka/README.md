# Wysyłka cold maili (GitHub Actions, repo cold-leady)

Pliki do repo `mmatioskcode/cold-leady`:
- `wysylka/wysylka.py`, `wysylka/sekwencje.json`, `wysylka/test_wysylka.py`
- `.github/workflows/wysylka.yml`

## Co robi
Co 30 min w dni robocze 8–16 (bez świąt): importuje nowe partie leadów z workflow „Cold leady”, czyta skrzynki OVH
(odpowiedzi, odbicia, wypisania), wysyła follow-upy i nowe maile 1. Sekwencja: mail 1 → FU1 po 3 dniach rob. → FU2 po 4 kolejnych,
w jednym wątku, z tego samego adresu. Limit 35/domenę/dzień po rozgrzaniu (rampa 5→10→…→35 przez ~30 dni realnej wysyłki).
Każdy wysłany mail ma kopię w folderze IMAP „Cold-wyslane” na koncie OVH (księga): nawet jeśli stan w GitHubie się cofnie, firma nie dostanie drugiego maila 1.

## Ustawienia (Settings → Secrets and variables → Actions) – wpisuje Mateusz
Sekrety:
- `KONTA_JSON` – konta OVH i aliasy, np.
  `[{"login":"kontakt@getstykcompany.pl","haslo":"…","nadawcy":["kontakt@getstykcompany.pl","kontakt@hellostykcompany.pl", …]}, …]`
  (8 kont, razem 42 adresy nadawców – po jednym na domenę)
- `TEST_ODBIORCA` – Twój adres do testu (np. Gmail)
- `LEADY_HASLO` – już jest
Zmienne:
- `STOPKA` – opcjonalna (decyzja 14.12: domyślnie brak stopki); jeśli ustawiona, `\n` = nowa linia, bez nawiasów [ ]
- `WYSYLKA_WLACZONA` = `tak` dopiero po opinii prawnika
- `TRYB_HARMONOGRAM` = `produkcja`, gdy harmonogram ma wysyłać (domyślnie sucho)
- opcjonalnie `CEL_NOWYCH` (500), `LIMIT_DOMENA` (35), `SMTP_HOST`/`IMAP_HOST` (domyślnie smtp/imap.mail.ovh.net), `NADAWCA_NAZWA`

## Start
1. Actions → Wysyłka → Run workflow → `test` (po 3 maile z każdego aliasu na TEST_ODBIORCA) – sprawdzić, czy dochodzą do skrzynki odbiorczej.
2. Run workflow → `produkcja` + `pierwszy_start = tak` (jeden raz).
3. Ustawić `TRYB_HARMONOGRAM=produkcja`.
STOP po odbiciach > 2%: przebieg na czerwono (mail z GitHuba); po wyjaśnieniu Run workflow → `produkcja` + `wznow = tak`.

## Testy
`pip install pytest aiosmtpd && python -m pytest -q wysylka/test_wysylka.py` (13 testów na atrapie SMTP/IMAP, ok. 4 min).
