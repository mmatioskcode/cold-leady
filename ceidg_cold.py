"""Leady do cold maili StykDesign: CEIDG (firmy z e-mailem) -> czy firma ma stronę -> Claude Haiku (filtr sieci, zgadywanie domen).

Działa w GitHub Actions (workflow „Cold leady”), bez włączonego Maca.
  python cold/ceidg_cold.py sonda   -> 2 zapytania do CEIDG; pokazuje tylko kody HTTP i nazwy pól (bez danych firm)
  python cold/ceidg_cold.py dzien   -> zbiera leady do CEL_LEADOW albo do MAKS_MINUT, zapisuje CSV do wynik/

Sekrety (tylko ze zmiennych środowiska, nigdy nie są wypisywane): CEIDG_TOKEN, ANTHROPIC_API_KEY.
Stan między przebiegami (katalog STAN, w cache GitHuba): widziane wpisy CEIDG, kursory stron, skróty (SHA-256) wydanych maili,
liczba leadów w partii. Repo jest publiczne: log zawiera tylko liczby, a CSV z danymi firm workflow szyfruje przed wysłaniem.
Partia = dzień roboczy, dla którego zbieramy (kilka przebiegów składa się na jedną partię po CEL_DZIEN leadów).
Zbieramy z zapasem ZAPAS_PARTII dni roboczych naprzód, a przebieg, który nie skończył zapasu, sam uruchamia następny.
"""
import csv, datetime as dt, glob, hashlib, json, os, re, socket, sys, time, urllib.error, urllib.parse, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import branze

BASE = os.environ.get("CEIDG_BASE", "https://dane.biznes.gov.pl/api/ceidg/v3").rstrip("/")
STAN = os.environ.get("STAN", "stan")
WYNIK = os.environ.get("WYNIK", "wynik")
CEL_DZIEN = int(os.environ.get("CEL_LEADOW", "500"))
MAKS_MINUT = float(os.environ.get("MAKS_MINUT", "320"))
ZAPAS_PARTII = int(os.environ.get("ZAPAS_PARTII", "3"))   # ile dni roboczych naprzód zbieramy (bufor na zgubione przebiegi i weekend)
LIMIT_USD = float(os.environ.get("LIMIT_USD", "0.50"))
NA_STRONE = int(os.environ.get("NA_STRONE", "25"))
PAUZA = 3.7                      # limit CEIDG: 1000 zapytań na godzinę
MODEL, IN_USD, OUT_USD = "claude-haiku-5-5", 0.10, 0.50
DATA = time.strftime("%Y-%m-%d")
RUN = os.environ.get("GITHUB_RUN_ID", time.strftime("%H%M"))


def partia():
    """Dzień roboczy, dla którego zbieramy: czas polski minus 12 h, a sobota/niedziela przechodzą na poniedziałek."""
    try:
        from zoneinfo import ZoneInfo
        teraz = dt.datetime.now(ZoneInfo("Europe/Warsaw"))
    except Exception:
        teraz = dt.datetime.utcnow() + dt.timedelta(hours=1)
    d = (teraz + dt.timedelta(hours=12)).date()      # przebieg o 22:00 zbiera na następny dzień
    while d.weekday() >= 5:
        d += dt.timedelta(days=1)
    return d.isoformat()


def kolejne_partie(n=ZAPAS_PARTII):
    """Bieżąca partia i n-1 kolejnych dni roboczych: przebieg dopełnia pierwszą niepełną, więc wolny czas idzie na zapas."""
    d = dt.date.fromisoformat(partia())
    wynik = []
    while len(wynik) < max(1, n):
        if d.weekday() < 5:
            wynik.append(d.isoformat())
        d += dt.timedelta(days=1)
    return wynik


def ustaw_wyjscie(**kv):
    """Zmienne dla kolejnych kroków workflow (np. dalej=tak -> przebieg sam uruchamia następny)."""
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.writelines(f"{k}={v}\n" for k, v in kv.items())


def skrot(email):
    return hashlib.sha256(email.encode()).hexdigest()[:24]
START = time.time()

FREE = {"gmail.com", "wp.pl", "o2.pl", "interia.pl", "onet.pl", "op.pl", "poczta.onet.pl", "tlen.pl", "gazeta.pl", "interia.eu",
        "vp.pl", "outlook.com", "hotmail.com", "yahoo.com", "icloud.com", "poczta.fm", "go2.pl", "buziaczek.pl", "spoko.pl",
        "int.pl", "autograf.pl", "onet.eu", "protonmail.com", "live.com", "yahoo.pl", "outlook.pl", "wp.eu", "poczta.pl"}
PKD = [("komis samochodowy", "4511Z"), ("detailing / oklejanie", "4520Z"), ("kuchnie na wymiar", "3102Z"),
       ("meble na wymiar", "3109Z"), ("remonty i wykończenia", "4333Z"), ("remonty i wykończenia", "4334Z"),
       ("remonty i wykończenia", "4339Z"), ("ogrody", "8130Z"), ("sale weselne", "5621Z"), ("salony meblowe", "4759A"),
       ("medycyna estetyczna", "8622Z"), ("kliniki stomatologiczne", "8623Z"), ("schody", "1623Z"), ("suknie ślubne", "4771Z"),
       ("fizjoterapia", "8690A"), ("fotowoltaika", "4321Z"), ("przedszkola", "8510Z")]
# Każde PKD przeglądamy osobno w każdym województwie: jedno zapytanie na cały kraj kończyło się po kilkuset firmach
# (8 z 14 kodów „skończyło się” w pierwszych dniach), a 16 mniejszych zapytań sięga 16 razy dalej.
WOJ = ["dolnośląskie", "kujawsko-pomorskie", "lubelskie", "lubuskie", "łódzkie", "małopolskie", "mazowieckie", "opolskie",
       "podkarpackie", "podlaskie", "pomorskie", "śląskie", "świętokrzyskie", "warmińsko-mazurskie", "wielkopolskie",
       "zachodniopomorskie"]
SEGMENTY = [(b, kod, w) for w in WOJ for b, kod in PKD]   # okrążenie: wszystkie branże w województwie, potem następne
PUSTE_MAKS = int(os.environ.get("PUSTE_MAKS", "8"))   # tyle stron z samymi znanymi firmami = koniec segmentu
# Branżę leada wyznacza PKD GŁÓWNY firmy i jej nazwa (branze.py), a nie kod, po którym CEIDG ją znalazł:
# wyszukiwarka CEIDG zwraca firmy z danym kodem wśród dowolnych PKD, więc np. biuro rachunkowe z 5621Z „na zapas”
# dostawało mail o sali weselnej (odmowy 19–20.12).
KOREKTA_WEJSCIE = os.environ.get("KOREKTA_WEJSCIE", "sprawdz")   # odszyfrowane wcześniejsze partie do sprawdzenia po NIP
EMAIL_RE = re.compile(r"[^@\s,;]+@[^@\s,;]+\.[a-z]{2,}")


def minuty():
    return (time.time() - START) / 60


# ---------------- CEIDG ----------------
_ost = [0.0]
st = {"ceidg": 0, "bledy_ceidg": 0, "in": 0, "out": 0, "claude": 0}
PRZERWA_MINUT = float(os.environ.get("PRZERWA_MINUT", "30"))
_ok = [time.time()]          # ostatnia poprawna odpowiedź JSON z CEIDG
PRZERWA = [False]            # przerwa serwisowa CEIDG trwała do końca czasu przebiegu: kończymy, następny przebieg odpala się sam


def przerwa_ceidg(tytul):
    return "przerwa serwisowa" in (tytul or "").lower() and time.time() - _ok[0] > PRZERWA_MINUT * 60


def czekaj_na_ceidg(req):
    """Przerwa serwisowa: co 10 min jedno zapytanie, aż CEIDG wróci albo skończy się czas przebiegu.
    Cron GitHuba w tym repo startuje rzadko (15–16.12: 1 start na 17 h), więc przebieg czeka sam, a nie liczy na cron."""
    print("CEIDG: przerwa serwisowa, sprawdzam co 10 min", flush=True)
    while minuty() < MAKS_MINUT - 10:
        time.sleep(600)
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                _ost[0] = time.time(); st["ceidg"] += 1
                wynik = json.loads(r.read() or b"{}")
                _ok[0] = time.time()
                print(f"CEIDG wrócił po przerwie ({minuty():.0f} min przebiegu)", flush=True)
                return wynik
        except Exception:
            st["bledy_ceidg"] += 1
    PRZERWA[0] = True
    print("CEIDG: przerwa do końca czasu przebiegu, kończę (następny przebieg odpali się sam)", flush=True)
    return None


def ceidg(sciezka, params=None):
    """GET do CEIDG z pauzą 3,7 s i ponawianiem (429, timeout, strona HTML zamiast JSON). None = nie udało się."""
    tok = os.environ.get("CEIDG_TOKEN")
    if not tok:
        sys.exit("Brak sekretu CEIDG_TOKEN")
    url = sciezka if sciezka.startswith("http") else BASE + sciezka
    url = urllib.parse.quote(url, safe=":/?&=%#+,;@!$'()*[]~")   # link „next” z CEIDG ma surowe „łódzkie” itp.
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"Accept": "application/json", "Authorization": "Bearer " + tok,
                                               "User-Agent": "styk-leady/1.0"})
    for proba in range(6):
        if PRZERWA[0]:
            return None
        czekaj = PAUZA - (time.time() - _ost[0])
        if czekaj > 0:
            time.sleep(czekaj)
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                _ost[0] = time.time(); st["ceidg"] += 1
                body = r.read()
                if r.status == 204 or not body:
                    print(f"CEIDG: pusta odpowiedź (HTTP {r.status})", flush=True)
                    return {}
                try:
                    wynik = json.loads(body)
                    _ok[0] = time.time()
                    return wynik
                except ValueError:
                    st["bledy_ceidg"] += 1
                    txt = body.decode("utf-8", "ignore")
                    tyt = re.search(r"<title[^>]*>(.*?)</title>", txt, re.S | re.I)
                    tekst = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", txt)))
                    print(f"CEIDG: odpowiedź nie-JSON (HTTP {r.status}, tytuł: {tyt.group(1).strip()[:80] if tyt else '-'}; "
                          f"treść: {tekst.strip()[:200]}), ponawiam za {60 + 30 * proba} s", flush=True)
                    if przerwa_ceidg(tyt.group(1) if tyt else tekst[:100]):
                        return czekaj_na_ceidg(req)
                    time.sleep(60 + 30 * proba)
        except urllib.error.HTTPError as e:
            _ost[0] = time.time(); st["ceidg"] += 1
            if e.code == 204:
                return {}
            if e.code == 429:
                st["bledy_ceidg"] += 1
                print("CEIDG: 429 (limit), czekam", flush=True); time.sleep(120 * (proba + 1)); continue
            if e.code in (401, 403):
                sys.exit(f"CEIDG HTTP {e.code}: token odrzucony albo brak dostępu z tego adresu IP")
            if e.code == 404:
                return {}
            st["bledy_ceidg"] += 1
            print(f"CEIDG HTTP {e.code}, ponawiam", flush=True); time.sleep(30 * (proba + 1))
        except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError):
            _ost[0] = time.time(); st["bledy_ceidg"] += 1
            print("CEIDG timeout/błąd sieci, ponawiam", flush=True); time.sleep(20 * (proba + 1))
    return None


def lista(d):
    if not isinstance(d, dict):
        return []
    for k in ("firmy", "firma", "items", "data"):
        if isinstance(d.get(k), list):
            return d[k]
    return []


def nastepna(d):
    links = d.get("links") if isinstance(d, dict) else None
    if isinstance(links, dict):
        n = links.get("next")
        if isinstance(n, dict):
            n = n.get("href")
        return n or None
    return None


def szukaj(obj, slowa, pomin=("link", "href", "self")):
    """Pierwsza niepusta wartość tekstowa pola, którego nazwa zawiera jedno ze słów (w całym zagnieżdżonym JSON-ie)."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = k.lower()
            if kl in pomin:
                continue
            if any(s in kl for s in slowa) and isinstance(v, (str, int)) and str(v).strip():
                return str(v).strip()
        for k, v in obj.items():
            if k.lower() in pomin:
                continue
            w = szukaj(v, slowa, pomin)
            if w:
                return w
    elif isinstance(obj, list):
        for v in obj:
            w = szukaj(v, slowa, pomin)
            if w:
                return w
    return ""


def wiersz(det, branza, kod):
    adr = det.get("adresDzialalnosci") or {}
    wl = det.get("wlasciciel") or {}
    email = szukaj(det, ("email", "e-mail", "mail")).lower()
    m = EMAIL_RE.search(email)
    www = szukaj(det, ("www", "strona", "internet"))
    if "biznes.gov.pl" in www:
        www = ""
    return {"id": str(det.get("id") or ""), "nazwa_firmy": det.get("nazwa") or "", "miasto": szukaj(adr, ("miasto", "miejscowosc")),
            "wojewodztwo": szukaj(adr, ("wojewodztwo",)), "branza": branza, "pkd": kod, "email": m.group(0) if m else "",
            "www": www, "telefon": szukaj(det, ("telefon", "tel")), "imie": wl.get("imie") or "",
            "nip": wl.get("nip") or det.get("nip") or "", "pkd_glowny": branze.pkd_glowny(det)[0]}


# ---------------- strona www ----------------
_cache_www = {}


def ma_strone(domena):
    """True, gdy domena ma działającą stronę (DNS + HTTP z treścią, nie parking)."""
    domena = re.sub(r"^https?://|/.*$", "", str(domena)).lower().strip()
    if not domena or "." not in domena:
        return False
    if domena in _cache_www:
        return _cache_www[domena]
    wynik = False
    try:
        socket.gethostbyname(domena)
        for schemat in ("https://", "http://"):
            try:
                req = urllib.request.Request(schemat + domena, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=8) as r:
                    html = r.read(200000).decode("utf-8", "ignore").lower()
                    parking = any(w in html for w in ("domena na sprzedaż", "domain is for sale", "parked", "this domain",
                                                      "home.pl - domena", "strona w budowie", "domena jest utrzymywana"))
                    wynik = len(html) > 1500 and not parking
                    break
            except Exception:
                continue
    except Exception:
        pass
    _cache_www[domena] = wynik
    return wynik


# ---------------- MX (darmowe sprawdzenie domeny maila) ----------------
_cache_mx = {}
_mx_test = []


def _mx_dziala():
    """Kontrola DNS: jeśli nawet gmail.com nie ma MX, DNS na tej maszynie nie działa i nic nie odrzucamy."""
    if not _mx_test:
        try:
            import dns.resolver
            _mx_test.append(len(dns.resolver.resolve("gmail.com", "MX", lifetime=10)) > 0)
        except Exception:
            _mx_test.append(False)
        print("Sprawdzanie MX:", "działa" if _mx_test[0] else "WYŁĄCZONE (DNS nie odpowiada)", flush=True)
    return _mx_test[0]


def ma_mx(domena):
    """True, gdy domena maila ma rekord MX (przyjmuje pocztę). Darmowe; wyłapuje literówki i martwe domeny."""
    if domena in FREE or not _mx_dziala():
        return True
    if domena not in _cache_mx:
        try:
            import dns.resolver
            _cache_mx[domena] = len(dns.resolver.resolve(domena, "MX", lifetime=10)) > 0
        except ImportError:
            _cache_mx[domena] = True                     # brak biblioteki: nie odrzucamy
        except Exception as e:
            # odrzucamy tylko przy pewnej odpowiedzi DNS (domena nie istnieje albo nie ma MX); timeout = nie odrzucamy
            _cache_mx[domena] = type(e).__name__ not in ("NXDOMAIN", "NoAnswer", "NoNameservers")
    return _cache_mx[domena]


# ---------------- MillionVerifier ----------------
MV_KEY = os.environ.get("MILLIONVERIFIER_API_KEY", "")
MV_LIMIT = int(os.environ.get("MV_LIMIT", "1500"))       # maks. kredytów (sprawdzeń) na jeden przebieg
CATCHALL_PROC = float(os.environ.get("CATCHALL_PROC", "10"))  # maks. % partii z wynikiem catch-all
mv = {"sprawdzone": 0, "ok": 0, "catch_all": 0, "odrzucone": 0, "bledy": 0, "kredyty_zostalo": None}


def weryfikuj(email):
    """Wynik MillionVerifier: ok / catch_all / unknown / invalid / disposable; '' = brak klucza albo błąd."""
    if not MV_KEY:
        return "nie_sprawdzono"
    if mv["sprawdzone"] >= MV_LIMIT:
        return "limit"
    url = "https://api.millionverifier.com/api/v3/?" + urllib.parse.urlencode({"api": MV_KEY, "email": email, "timeout": 20})
    for proba in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "styk-leady/1.0"}), timeout=40) as r:
                j = json.loads(r.read())
            mv["sprawdzone"] += 1
            if j.get("credits") is not None:
                mv["kredyty_zostalo"] = j.get("credits")
            if j.get("error"):
                mv["bledy"] += 1
                print(f"MillionVerifier: błąd API ({str(j.get('error'))[:80]})", flush=True)
                if "credit" in str(j.get("error")).lower() or "api" in str(j.get("error")).lower():
                    mv["sprawdzone"] = MV_LIMIT          # brak kredytów albo zły klucz: nie męczymy dalej
                return ""
            return str(j.get("result") or "").lower().replace("-", "_")
        except Exception as e:
            mv["bledy"] += 1
            time.sleep(5 * (proba + 1))
    return ""


# ---------------- Claude ----------------
def claude_paczka(client, firmy):
    """Haiku ocenia do 20 firm: odrzuca tylko oczywiste sieci/franczyzy; podaje do 3 możliwych domen strony."""
    linie = "\n".join(f'{i}. {f["nazwa_firmy"]} | {f["miasto"]} | {f["branza"]}' for i, f in enumerate(firmy))
    prompt = ("Dla każdej polskiej jednoosobowej firmy z listy zwróć JSON: tablicę obiektów "
              '{"i":nr,"pasuje":true/false,"domeny":[do 3 najbardziej prawdopodobnych domen jej strony www]}. '
              '"pasuje": false TYLKO gdy to oczywista sieć lub franczyza albo nazwa wprost wskazuje zupełnie inną branżę. '
              "Imię i nazwisko albo ogólna nazwa to zawsze true. Tylko JSON, bez komentarzy.\n\n" + linie)
    try:
        r = client.messages.create(model=MODEL, max_tokens=3000, output_config={"effort": "low"},
                                   messages=[{"role": "user", "content": prompt}])
    except Exception as e:
        print(f"Claude: błąd {type(e).__name__}, pomijam paczkę", flush=True)
        return {}
    st["in"] += r.usage.input_tokens; st["out"] += r.usage.output_tokens; st["claude"] += 1
    tekst = "".join(b.text for b in r.content if b.type == "text")
    m = re.search(r"\[.*\]", tekst, re.S)
    try:
        return {o["i"]: o for o in json.loads(m.group(0)) if isinstance(o, dict) and "i" in o} if m else {}
    except Exception:
        return {}


def koszt():
    return st["in"] / 1e6 * IN_USD + st["out"] / 1e6 * OUT_USD


# ---------------- stan ----------------
def wczytaj_zbior(nazwa):
    p = os.path.join(STAN, nazwa)
    return set(open(p, encoding="utf-8").read().split()) if os.path.exists(p) else set()


def zapisz_zbior(nazwa, zbior):
    os.makedirs(STAN, exist_ok=True)
    with open(os.path.join(STAN, nazwa), "w", encoding="utf-8") as f:
        f.write("\n".join(sorted(zbior)))


def wczytaj_json(nazwa, domyslnie):
    p = os.path.join(STAN, nazwa)
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else domyslnie


# ---------------- tryby ----------------
def sonda():
    print("Adres API:", BASE)
    d = ceidg("/firmy", {"pkd": "4511Z", "status": "AKTYWNY", "limit": 2})
    if d is None:
        sys.exit("SONDA: CEIDG nie odpowiada z GitHuba (timeouty albo strona HTML)")
    print("SONDA lista: klucze", list(d.keys()), "| firm:", len(lista(d)), "| links:", list((d.get("links") or {}).keys()))
    fs = lista(d)
    if fs:
        print("SONDA klucze firmy na liście:", list(fs[0].keys()))
        det = ceidg(fs[0].get("link") or f"/firma/{fs[0].get('id')}")
        det1 = (lista(det) or [det])[0] if det else {}
        print("SONDA klucze szczegółów:", list(det1.keys()))
        w = wiersz(det1, "test", "4511Z")
        print("SONDA pola obecne:", {k: bool(w[k]) for k in ("email", "www", "telefon", "miasto", "pkd_glowny")})
        print("SONDA PKD główny:", branze.pkd_glowny(det1)[0] or "BRAK")
        nip = re.sub(r"\D", "", w["nip"] or "")
        if nip:
            dn = ceidg("/firma", {"nip": nip})
            wn = (lista(dn) or [dn])[0] if dn else {}
            print("SONDA po NIP: klucze", list(dn.keys()) if isinstance(dn, dict) else type(dn).__name__,
                  "| wpisów:", len(lista(dn)), "| PKD główny:", branze.pkd_glowny(wn or {})[0] or "BRAK")
    print("SONDA OK, zapytań:", st["ceidg"], "błędów:", st["bledy_ceidg"])


def korekta(maks_minut):
    """Sprawdza po NIP w CEIDG leady z wcześniejszych partii (zebrane, zanim branża szła z PKD głównego) i zapisuje
    wynik/korekta_<run>.csv: email, branza (pusta = poza naszymi branżami, nie pisać), pkd_glowny.
    Wysyłka stosuje korektę do kolejki i do tego czasu nie wysyła maili niesprawdzonym leadom."""
    pliki = sorted(p for p in glob.glob(os.path.join(KOREKTA_WEJSCIE, "*.csv")) if "korekta_" not in os.path.basename(p))
    if not pliki:
        return {}
    sprawdzone = wczytaj_zbior("sprawdzone_sha.txt")
    do_spr = {}
    for p in pliki:
        with open(p, encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                em = (r.get("email") or "").strip().lower()
                if not em or (r.get("pkd_glowny") or "").strip() or skrot(em) in sprawdzone:
                    continue                          # nowy format (branża już z PKD głównego) albo już sprawdzony
                do_spr.setdefault(em, r)
    lic = {"do_sprawdzenia": len(do_spr), "sprawdzone": 0, "zgodne": 0, "zmiana_branzy": 0, "odrzucone": 0,
           "brak_w_ceidg": 0, "brak_nip": 0, "bez_pkd_glownego": 0}
    if not do_spr:
        return {}
    print(f"Korekta: {len(do_spr)} leadów z wcześniejszych partii do sprawdzenia po NIP", flush=True)
    os.makedirs(WYNIK, exist_ok=True)
    wyniki, brak = [], []
    for em, r in do_spr.items():
        if minuty() > maks_minut or PRZERWA[0]:
            break
        nip = re.sub(r"\D", "", r.get("nip") or "")
        if len(nip) != 10:
            lic["brak_nip"] += 1; brak.append((em, r.get("branza") or "", "")); continue
        d = ceidg("/firma", {"nip": nip})
        if d is None:
            continue                                  # CEIDG nie odpowiedział: spróbujemy w następnym przebiegu
        wpisy = lista(d) or ([d] if isinstance(d, dict) and d.get("nazwa") else [])
        wpis = next((w for w in wpisy if str(w.get("status") or "").upper() == "AKTYWNY"), wpisy[0] if wpisy else None)
        lic["sprawdzone"] += 1
        if not wpis:
            lic["brak_w_ceidg"] += 1; brak.append((em, "", "")); continue
        if wpis.get("link") and not wpis.get("pkdGlowny"):      # lista bez szczegółów: dociągamy wpis
            det = ceidg(wpis["link"])
            if det is None:
                lic["sprawdzone"] -= 1; continue
            wpis = (lista(det) or [det])[0] if det else wpis
        kod_gl, nazwa_pkd = branze.pkd_glowny(wpis)
        if not kod_gl:
            lic["bez_pkd_glownego"] += 1; brak.append((em, "", "")); continue
        b = branze.branza(wpis.get("nazwa") or r.get("firma") or "", kod_gl, nazwa_pkd) or ""
        stara = (r.get("branza") or "").strip()
        lic["zgodne" if b == stara else "zmiana_branzy" if b else "odrzucone"] += 1
        wyniki.append((em, b, kod_gl))
        if lic["sprawdzone"] % 50 == 0:
            print(f"Korekta: {minuty():.0f} min,", json.dumps(lic, ensure_ascii=False), flush=True)
    # bezpiecznik: gdy CEIDG prawie nigdy nie zwraca PKD głównego (np. zmiana API), nie odrzucamy nikogo „w ciemno”
    z_pkd = len(wyniki)
    if z_pkd >= max(5, (z_pkd + len(brak)) // 2):
        wyniki += brak
    else:
        print(f"Korekta: tylko {z_pkd} z {z_pkd + len(brak)} sprawdzonych ma PKD główny – nie odrzucam reszty", flush=True)
    if wyniki:
        with open(os.path.join(WYNIK, f"korekta_{RUN}.csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["email", "branza", "pkd_glowny"])
            w.writerows(wyniki)
        sprawdzone.update(skrot(em) for em, _, _ in wyniki)
        zapisz_zbior("sprawdzone_sha.txt", sprawdzone)
    lic["zapisane"] = len(wyniki)
    lic["zostalo"] = len(do_spr) - len(wyniki)
    print("Korekta:", json.dumps(lic, ensure_ascii=False), flush=True)
    return lic


def dzien():
    import anthropic
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        sys.exit("Brak sekretu ANTHROPIC_API_KEY")
    client = anthropic.Anthropic(api_key=key)
    widziane = wczytaj_zbior("widziane.txt")
    maile = wczytaj_zbior("maile_sha.txt")
    kor = korekta(MAKS_MINUT - 5)                    # najpierw kolejka wysyłki: bez korekty stare leady czekają
    partie = wczytaj_json("partie.json", {})
    p_id = next((p for p in kolejne_partie() if partie.get(p, 0) < CEL_DZIEN), None)
    if p_id is None:
        print(f"Zapas pełny: {ZAPAS_PARTII} partie po {CEL_DZIEN} leadów, czekam na nowy dzień roboczy.", flush=True)
        while p_id is None and minuty() < MAKS_MINUT - 30:
            time.sleep(1800)
            p_id = next((p for p in kolejne_partie() if partie.get(p, 0) < CEL_DZIEN), None)
        if p_id is None:
            ustaw_wyjscie(dalej="tak")             # pętla przebiegów trwa bez crona
            return
    juz = partie.get(p_id, 0)
    CEL = max(0, CEL_DZIEN - juz)
    stan_ca = wczytaj_json("catchall.json", {})
    catchall = [stan_ca.get(p_id, 0)]
    limit_catchall = int(CEL_DZIEN * CATCHALL_PROC / 100)
    print(f"Partia {p_id}: zebrane wcześniej {juz}, cel tego przebiegu {CEL}", flush=True)
    kursory = wczytaj_json("kursory.json", {})      # "PKD/województwo" -> {"url": następna strona | None, "strona": nr, "koniec": bool}
    os.makedirs(WYNIK, exist_ok=True)
    plik = os.path.join(WYNIK, f"leady_{p_id}_{RUN}.csv")
    # format „Wejście z leadgenu” z planu wysyłki + kolumny dodatkowe
    pola = ["email", "imie", "firma", "branza", "miasto", "www", "sytuacja", "obserwacja", "zrodlo_adresu", "data_pozyskania",
            "weryfikacja", "klasa", "telefon", "wojewodztwo", "pkd", "nip", "pkd_glowny"]
    licz = {"wpisy": 0, "z_mailem": 0, "ma_strone": 0, "odrzucone_branza": 0, "duplikat_maila": 0, "leady": 0}
    leady, bufor = [], []

    def przetworz(paczka):
        kand = []
        for r in paczka:
            dom = r["email"].split("@")[1]
            if r["www"] or (dom not in FREE and ma_strone(dom)):
                licz["ma_strone"] += 1
            else:
                kand.append(r)
        if not kand:
            return
        oc = claude_paczka(client, kand) if koszt() < LIMIT_USD else {}
        for j, r in enumerate(kand):
            o = oc.get(j, {})
            if o.get("pasuje") is False:
                licz["odrzucone_branza"] += 1; continue
            if any(ma_strone(d) for d in (o.get("domeny") or [])[:3]):
                licz["ma_strone"] += 1; continue
            if len(leady) >= CEL:
                break
            if not ma_mx(r["email"].split("@")[1]):
                licz["brak_mx"] = licz.get("brak_mx", 0) + 1
                maile.add(skrot(r["email"])); continue
            wyn = weryfikuj(r["email"])
            if wyn == "limit":
                licz["bez_weryfikacji_limit"] = licz.get("bez_weryfikacji_limit", 0) + 1; continue
            if wyn == "catch_all":
                if catchall[0] >= limit_catchall:
                    licz["catch_all_ponad_limit"] = licz.get("catch_all_ponad_limit", 0) + 1; continue
                catchall[0] += 1; mv["catch_all"] += 1
            elif wyn == "ok":
                mv["ok"] += 1
            elif wyn != "nie_sprawdzono":
                mv["odrzucone"] += 1
                maile.add(skrot(r["email"]))             # zły adres: nie sprawdzamy go drugi raz
                continue
            r["weryfikacja"] = wyn
            r["klasa"] = "A" if r["email"].split("@")[1] in FREE and r["telefon"] else "B"
            leady.append(r); maile.add(skrot(r["email"])); licz["leady"] += 1

    kursory = {k: v for k, v in kursory.items() if "/" in k}   # stare kursory „całego kraju” nie pasują do segmentów
    aktywne = [s for s in SEGMENTY if not kursory.get(f"{s[1]}/{s[2]}", {}).get("koniec")]
    if not aktywne:                                  # wszystko przejrzane: zaczynamy od początku (nowe firmy, zmiany zgód)
        kursory, aktywne = {}, list(SEGMENTY)
    przes = (int(RUN) if str(RUN).isdigit() else 0) % max(1, len(aktywne))   # każdy przebieg zaczyna gdzie indziej
    aktywne = aktywne[przes:] + aktywne[:przes]
    stop = ""
    try:
        while aktywne and not stop:
            for seg in list(aktywne):
                branza, kod, woj = seg
                if len(leady) >= CEL: stop = "cel"; break
                if minuty() > MAKS_MINUT: stop = "czas"; break
                if PRZERWA[0]: stop = "przerwa serwisowa CEIDG"; break
                if koszt() > LIMIT_USD: stop = "koszt"; break
                k = kursory.setdefault(f"{kod}/{woj}", {"url": None, "strona": 1, "koniec": False})
                d = ceidg(k["url"]) if k["url"] else ceidg("/firmy", {"pkd": kod, "wojewodztwo": woj, "status": "AKTYWNY",
                                                                      "limit": NA_STRONE, "page": k["strona"]})
                if d is None:
                    continue                              # CEIDG nie odpowiedział, spróbujemy w następnym okrążeniu
                firmy = lista(d)
                nxt = nastepna(d)
                k["strona"] += 1
                k["url"] = nxt
                if not firmy or (nxt is None and len(firmy) < NA_STRONE):
                    k["koniec"] = True
                    if seg in aktywne: aktywne.remove(seg)
                nowe = [f for f in firmy if str(f.get("id") or "") and str(f.get("id")) not in widziane]
                k["puste"] = 0 if nowe else k.get("puste", 0) + 1
                if k["puste"] >= PUSTE_MAKS and seg in aktywne:   # same znane firmy: koniec albo stronicowanie nie działa
                    k["koniec"] = True; aktywne.remove(seg)
                for f in nowe:
                    fid = str(f.get("id"))
                    if not branze.nazwa_moze_pasowac(f.get("nazwa") or "", branza):
                        widziane.add(fid)                 # kod szerszy niż branża, a nazwa nic nie mówi: bez pobierania szczegółów
                        licz["poza_branza_nazwa"] = licz.get("poza_branza_nazwa", 0) + 1; continue
                    if minuty() > MAKS_MINUT: stop = "czas"; break
                    if PRZERWA[0]: stop = "przerwa serwisowa CEIDG"; break
                    if len(leady) >= CEL: stop = "cel"; break
                    det = ceidg(f.get("link") or f"/firma/{fid}")
                    if det is None:
                        continue
                    widziane.add(fid)
                    det1 = (lista(det) or [det])[0] if det else {}
                    r = wiersz(det1, branza, kod)
                    licz["wpisy"] += 1
                    if not r["email"]:
                        continue
                    kod_gl, nazwa_pkd = branze.pkd_glowny(det1)
                    if not kod_gl:
                        licz["brak_pkd_glownego"] = licz.get("brak_pkd_glownego", 0) + 1
                    b = branze.branza(r["nazwa_firmy"], kod_gl, nazwa_pkd)
                    if not b:                             # PKD główny i nazwa nie pasują do żadnej naszej branży
                        licz["poza_branza_pkd"] = licz.get("poza_branza_pkd", 0) + 1; continue
                    if b != branza:
                        licz["inna_branza"] = licz.get("inna_branza", 0) + 1
                    r["branza"], r["pkd"] = b, kod_gl or kod
                    licz["z_mailem"] += 1
                    if skrot(r["email"]) in maile:
                        licz["duplikat_maila"] += 1; continue
                    bufor.append(r)
                    if len(bufor) >= 20:
                        przetworz(bufor); bufor = []
                print(f"{kod} {woj}: wpisów {licz['wpisy']}, z mailem {licz['z_mailem']}, leadów {licz['leady']}, "
                      f"{minuty():.0f} min", flush=True)
                if stop:
                    break
                # zapis stanu po każdej stronie, żeby przerwany przebieg nie tracił pracy
                zapisz_zbior("widziane.txt", widziane); zapisz_zbior("maile_sha.txt", maile)
                json.dump(kursory, open(os.path.join(STAN, "kursory.json"), "w"), indent=1)
    except Exception as e:                         # błąd w środku: zebrane leady i tak zapisujemy (stan już je oznaczył)
        import traceback; traceback.print_exc()
        stop = f"błąd {type(e).__name__}"
    if bufor:
        przetworz(bufor)
    zapisz_zbior("widziane.txt", widziane); zapisz_zbior("maile_sha.txt", maile)
    json.dump(kursory, open(os.path.join(STAN, "kursory.json"), "w"), indent=1)
    partie[p_id] = juz + len(leady)
    partie = dict(sorted(partie.items())[-30:])
    stan_ca[p_id] = catchall[0]
    json.dump(dict(sorted(stan_ca.items())[-30:]), open(os.path.join(STAN, "catchall.json"), "w"), indent=1)
    json.dump(partie, open(os.path.join(STAN, "partie.json"), "w"), indent=1)
    # następny przebieg od razu (cron GitHuba gubi większość startów), o ile jest co robić i ten przebieg coś dał
    brakuje = any(partie.get(p, 0) < CEL_DZIEN for p in kolejne_partie())
    # przebieg zawsze odpala następny (cron GitHuba zawodzi), chyba że skończył się błędem, budżetem albo pulą PKD
    ustaw_wyjscie(dalej="tak" if stop in ("czas", "cel", "przerwa serwisowa CEIDG") or not brakuje
                  or (stop.startswith("błąd") and leady) else "nie")

    for r in leady:
        r.update(firma=r["nazwa_firmy"], www="", sytuacja="brak_strony", zrodlo_adresu="CEIDG", data_pozyskania=DATA,
                 obserwacja="Nie znalazłem strony internetowej firmy, a w CEIDG podany jest tylko adres e-mail.")
    with open(plik, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=pola, extrasaction="ignore")
        w.writeheader(); w.writerows(sorted(leady, key=lambda x: (x["weryfikacja"] != "ok", x["klasa"])))
    c = koszt()
    wg_branzy = {}
    for r in leady:
        wg_branzy[r["branza"]] = wg_branzy.get(r["branza"], 0) + 1
    s = dict(licz, korekta=kor, wg_branzy=wg_branzy, segmenty_aktywne=f"{len(aktywne)}/{len(SEGMENTY)}", partia=p_id, w_partii_razem=partie[p_id], data=DATA, powod_konca=stop or "przejrzane wszystkie PKD", minut=round(minuty()),
             zapytania_ceidg=st["ceidg"], bledy_ceidg=st["bledy_ceidg"], zapytania_claude=st["claude"],
             koszt_claude_usd=round(c, 5), usd_na_lead=round(c / max(1, licz["leady"]), 6),
             klasa_A=sum(1 for r in leady if r["klasa"] == "A"), widziane_razem=len(widziane), plik=os.path.basename(plik),
             mv_sprawdzone=mv["sprawdzone"], mv_ok=mv["ok"], mv_catch_all=mv["catch_all"], mv_odrzucone=mv["odrzucone"],
             mv_bledy=mv["bledy"], mv_kredyty_zostalo=mv["kredyty_zostalo"], catch_all_w_partii=catchall[0],
             weryfikacja="MillionVerifier" if MV_KEY else "wyłączona (brak sekretu MILLIONVERIFIER_API_KEY)")
    json.dump(s, open(os.path.join(WYNIK, f"podsumowanie_{p_id}_{RUN}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps(s, ensure_ascii=False, indent=2))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write("## Cold leady, partia " + p_id + "\n\n| | |\n|---|---|\n" + "".join(f"| {k} | {v} |\n" for k, v in s.items()))


if __name__ == "__main__":
    tryb = sys.argv[1] if len(sys.argv) > 1 else "sonda"
    sonda() if tryb == "sonda" else dzien()
