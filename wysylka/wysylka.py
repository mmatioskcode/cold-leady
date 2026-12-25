"""Wysyłka cold maili StykCompany: sekwencja 3 maili (mail 1, FU1 po 3 dniach rob., FU2 po kolejnych 4) z własnych skrzynek (SMTP/IMAP: Hostido, domena.pl lub inny serwer).

Działa w GitHub Actions (workflow „Wysyłka”), co 30 min w oknie 8–16: w rozgrzewce codziennie, potem pon–sob bez świąt. Każdy przebieg produkcyjny:
  1. importuje nowe leady z plików WEJSCIE/<id_artefaktu>__*.csv (odszyfrowane partie z workflow „Cold leady”),
  2. uzgadnia stan z księgą w skrzynkach (folder IMAP „Cold-wyslane”: kopia każdego wysłanego maila) – utrata/cofnięcie stanu
     w Actions nie powoduje drugiego maila 1 do tej samej firmy,
  3. czyta INBOX i Junk: odpowiedź zatrzymuje sekwencję, twarde odbicie oznacza adres jako martwy, „nie/stop/wypisz/RODO” -> lista wypisanych,
  4. pilnuje progów odbić (domena -> pauza 7 dni; całość -> STOP i czerwony przebieg),
  5. wysyła należne follow-upy, potem nowe maile 1, w limicie dziennym na DOMENĘ (rampa liczona od dni realnej wysyłki),
     z odstępami dopasowanymi tak, żeby dzienna pula zmieściła się w oknie.

Tryby (TRYB): sucho = liczy na kopii stanu w pamięci, nic nie wysyła, nic nie zapisuje; test = po 3 maile z każdego aliasu na TEST_ODBIORCA,
bez zapisu stanu; produkcja = prawdziwa wysyłka, tylko gdy WYSYLKA_WLACZONA=tak (inaczej działa jak sucho); stopka STOPKA opcjonalna, ale bez znaczników [..].
Repo jest publiczne: log i podsumowanie zawierają tylko liczby. Hasła tylko z sekretów KONTA_HASLO/KONTA_JSON, nigdy nie są wypisywane.
"""
import csv, datetime as dt, email.utils, glob, imaplib, json, os, random, re, smtplib, sqlite3, ssl, sys, time
from collections import Counter
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.parser import BytesParser
from email import policy
from zoneinfo import ZoneInfo

PL = ZoneInfo("Europe/Warsaw")
TU = os.path.dirname(os.path.abspath(__file__))
STAN = os.environ.get("STAN", "stan")
WEJSCIE = os.environ.get("WEJSCIE", "wejscie")
# serwer poczty: domyślny dla wszystkich kont (zmienne SMTP_HOST/IMAP_HOST), konto w KONTA_JSON może mieć własne
# smtp_host/imap_host/smtp_port/imap_port (np. część kont na Hostido, część na darmowej poczcie domena.pl)
SMTP_HOST = os.environ.get("SMTP_HOST", "")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "465"))
IMAP_HOST = os.environ.get("IMAP_HOST", "")
IMAP_PORT = int(os.environ.get("IMAP_PORT", "993"))
NADAWCA_NAZWA = os.environ.get("NADAWCA_NAZWA", "Mateusz Lech")
CEL_NOWYCH = int(os.environ.get("CEL_NOWYCH", "500"))
LIMIT_DOMENA = int(os.environ.get("LIMIT_DOMENA", "36"))   # 42×36 = 1512 ≥ 500+500+500
LIMIT_KONTO_H = int(os.environ.get("LIMIT_KONTO_H", "150"))
DOKONCZ = os.environ.get("DOKONCZ") == "tak"                  # ręcznie: wyślij całą resztę dzisiejszej puli w jednym przebiegu, też po 16
OKNO = (int(os.environ.get("OKNO_OD") or "8"), 21 if DOKONCZ else int(os.environ.get("OKNO_DO") or "16"))
PRZEBIEG_MIN = 38.0 if DOKONCZ else float(os.environ.get("PRZEBIEG_MIN") or "27")
CO_ILE_MIN = 30                                   # co ile minut startuje przebieg (cron)
ODSTEP = (float(os.environ.get("ODSTEP_MIN_S", "4")), float(os.environ.get("ODSTEP_MAX_S", "60")))
# Progi odbić (decyzja 15.12: bez płatnej weryfikacji, a pojedyncze odbicia przy małej próbie nie mogą blokować wysyłki).
# Domena: pauza 3 dni przy >8% z min. 40 wysyłek albo przy 4 odbiciach z mniejszej liczby.
# Całość: wstrzymanie, gdy w 7 dniach >6% z min. 200 wysyłek; wraca samo, gdy odsetek spadnie (stare wysyłki wypadają z okna).
PROG_ODBIC = float(os.environ.get("PROG_ODBIC") or "0.08")
PROG_STOP = float(os.environ.get("PROG_STOP") or "0.06")
MIN_STOP = 200
AKCEPTUJ_WERYFIKACJE = set(os.environ.get("AKCEPTUJ_WERYFIKACJE", "ok,valid,nie_sprawdzono").split(","))
FOLDER_KSIEGA = "Cold-wyslane"
KSIEGA_DNI = 45
FU_DNI = (3, 4)
MAKS_PROB = 3
RAMPA = [(0, 5), (5, 10), (10, 15), (15, 20), (20, 25), (25, 30)]   # (dni realnej wysyłki domeny, limit/dzień); potem LIMIT_DOMENA
BRANZA_SEKWENCJA = {
    "komis samochodowy": "komisy-samochodowe", "detailing / oklejanie": "detailing", "kuchnie na wymiar": "kuchnie-na-wymiar",
    "meble na wymiar": "kuchnie-na-wymiar", "remonty i wykończenia": "remonty-wykonczenia", "ogrody": "ogrody",
    "sale weselne": "sale-weselne", "salony meblowe": "salony-meblowe", "medycyna estetyczna": "medycyna-estetyczna",
    "kliniki stomatologiczne": "kliniki-implantologia-ortodoncja", "schody": "schody", "suknie ślubne": "suknie-slubne",
    "deweloperzy": "deweloperzy", "fotowoltaika": "fotowoltaika", "oklejanie / ppf": "oklejanie-ppf", "przedszkola": "przedszkola",
    "fizjoterapia": "fizjoterapia",
}
WYPIS_RE = re.compile(r"(\bnie\s+jeste\w*\s+zainteres|\bnie\s+interesuje|\bniezainteres|\bwypisa|\bwypisz|\busun|\busuń|\busunię|"
                      r"\bnie\s+pisa|\bnie\s+wysy|\bnie\s+kontakt|\brezygn|\bstop\b|\brodo\b|\bspam\b|\bnie\s+potrzeb|\bnie,\s*dzi|^\s*nie\b)", re.I)
AUTO_TEMAT_RE = re.compile(r"(automatyczn|autoodpowied|auto-?reply|autorespon|out of office|nieobecn|urlop|vacation|abwesen)", re.I)
EMAIL_OK = re.compile(r"^[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}$")
ZAKAZANE_DOMENY = ("stykcompany.pl",)     # domena firmowa: NIGDY nie wysyła cold maili (ani jej subdomeny; getstykcompany.pl itp. są OK)
licz = {k: 0 for k in ("import_nowe", "import_pominiete", "uzgodnione_z_ksiegi", "odpowiedzi", "wypisani", "odbicia", "odbicia_miekkie",
                       "autoodpowiedzi", "wyslane_m1", "wyslane_fu1", "wyslane_fu2", "bledy_smtp", "konta_wylaczone", "pauzy_domen",
                       "konta_niedostepne", "korekta_ok", "korekta_zmiana_branzy", "korekta_zla_branza", "pominiete_bledne")}
_zegar = [lambda: dt.datetime.now(PL)]


def teraz():
    return _zegar[0]()


def log(*a):
    print(*a, flush=True)


# ---------------- dni robocze ----------------
def wielkanoc(r):
    a, b, c = r % 19, r // 100, r % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    return dt.date(r, (h + l - 7 * m + 114) // 31, ((h + l - 7 * m + 114) % 31) + 1)


def swieta(r):
    w = wielkanoc(r)
    stale = [(1, 1), (1, 6), (5, 1), (5, 3), (8, 15), (11, 1), (11, 11), (12, 24), (12, 25), (12, 26)]
    return {dt.date(r, m, d) for m, d in stale} | {w, w + dt.timedelta(days=1), w + dt.timedelta(days=49), w + dt.timedelta(days=60)}


def roboczy(d):
    # dzień wysyłki po rozgrzewce: pon–sob bez świąt (odstępy FU liczone tak samo)
    return d.weekday() < 6 and d not in swieta(d.year)


def plus_robocze(d, n):
    while n > 0:
        d += dt.timedelta(days=1)
        if roboczy(d):
            n -= 1
    return d


def robocze_miedzy(a, b):
    n, d = 0, a
    while d < b:
        d += dt.timedelta(days=1)
        if roboczy(d):
            n += 1
    return n


# ---------------- stan ----------------
SCHEMAT = """
CREATE TABLE IF NOT EXISTS leady(email TEXT PRIMARY KEY, firma TEXT, miasto TEXT, branza TEXT, sekwencja TEXT,
    dodano TEXT, status TEXT DEFAULT 'nowy', krok INTEGER DEFAULT 0, nadawca TEXT, temat TEXT, msgid1 TEXT,
    msgid_ost TEXT, nastepny TEXT, proby INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS wysylki(id INTEGER PRIMARY KEY, email TEXT, krok INTEGER, nadawca TEXT, konto TEXT,
    kiedy TEXT, msgid TEXT UNIQUE, wynik TEXT);
CREATE TABLE IF NOT EXISTS wypisani(email TEXT PRIMARY KEY, kiedy TEXT, powod TEXT);
CREATE TABLE IF NOT EXISTS domeny(domena TEXT PRIMARY KEY, pauza_do TEXT, powod TEXT);
CREATE TABLE IF NOT EXISTS imap(konto TEXT, folder TEXT, uidvalidity TEXT, ostatni_uid INTEGER, PRIMARY KEY(konto, folder));
CREATE TABLE IF NOT EXISTS artefakty(id TEXT PRIMARY KEY, kiedy TEXT);
CREATE TABLE IF NOT EXISTS flagi(klucz TEXT PRIMARY KEY, wartosc TEXT);
CREATE INDEX IF NOT EXISTS w_kiedy ON wysylki(kiedy);
CREATE INDEX IF NOT EXISTS w_email ON wysylki(email);
"""


def baza(tryb, pierwszy_start=False):
    sciezka = os.path.join(STAN, "wysylka.db")
    istnieje = os.path.exists(sciezka)
    if tryb == "produkcja":
        if not istnieje and not pierwszy_start:
            sys.exit("Brak stanu wysyłki. Nie wysyłam, żeby nie pisać drugi raz do tych samych firm "
                     "(pierwszy start: ręczne uruchomienie z opcją pierwszy_start=tak).")
        os.makedirs(STAN, exist_ok=True)
        db = sqlite3.connect(sciezka)
    else:
        db = sqlite3.connect(":memory:")       # sucho/test: praca na kopii w pamięci, stan na dysku nietknięty
        if istnieje:
            src = sqlite3.connect(f"file:{sciezka}?mode=ro", uri=True)
            src.backup(db)
            src.close()
    db.row_factory = sqlite3.Row
    if istnieje and db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        sys.exit("Stan wysyłki uszkodzony – nie wysyłam")
    db.executescript(SCHEMAT)
    if "pkd_ok" not in [r[1] for r in db.execute("PRAGMA table_info(leady)")]:
        # 1 = branża sprawdzona z PKD głównego firmy (CEIDG); NULL = lead sprzed 20.12, czeka na korektę z leadgenu
        db.execute("ALTER TABLE leady ADD COLUMN pkd_ok INTEGER")
    if tryb == "produkcja":
        if not istnieje:
            flaga(db, "init", teraz().isoformat())
            db.commit()
        elif not flaga(db, "init"):
            sys.exit("Stan bez znacznika init – nie wysyłam")
    return db


def flaga(db, k, v=None, usun=False):
    if usun:
        db.execute("DELETE FROM flagi WHERE klucz=?", (k,))
        return None
    if v is None:
        r = db.execute("SELECT wartosc FROM flagi WHERE klucz=?", (k,)).fetchone()
        return r[0] if r else None
    db.execute("INSERT OR REPLACE INTO flagi VALUES(?,?)", (k, v))


# ---------------- import leadów ----------------
def czysta_nazwa(n):
    n = re.split(r"\s*\|\s*", n or "")[0]
    n = re.sub(r"(spółka z ograniczoną odpowiedzialnością|spółka akcyjna|spółka jawna|spółka komandytowa|spółka cywilna|"
               r"\bsp\.?\s*z\s*o\.?\s*o\.?|\bs\.\s*c\.?|\bsp\.\s*[jk]\.?|\bs\.\s*a\.?(?=\s|$))", "", n, flags=re.I)
    n = re.sub(r"\s{2,}", " ", n).strip(" ,.-\"'")
    if n.isupper() and len(n) > 4:
        n = " ".join(w.capitalize() if len(w) > 3 else w for w in n.split())
    return n[:60]


def koryguj(db, rd, tylko_niesprawdzone=False):
    """Korekta branży z leadgenu (email, branza, pkd_glowny): branża sprawdzona po NIP z PKD głównego firmy.
    Pusta branża albo inna sekwencja niż ta, którą firma już dostaje = koniec (status zla_branza, bez kolejnych maili)."""
    for r in rd:
        em = (r.get("email") or "").strip().lower()
        b = (r.get("branza") or "").strip().lower()
        sek = BRANZA_SEKWENCJA.get(b)
        l = db.execute("SELECT status, sekwencja, pkd_ok FROM leady WHERE email=?", (em,)).fetchone()
        if not l or (tylko_niesprawdzone and l["pkd_ok"] is not None):
            continue
        if sek and (l["status"] == "nowy" or l["sekwencja"] == sek):
            db.execute("UPDATE leady SET branza=?, sekwencja=?, pkd_ok=1 WHERE email=?", (b, sek, em))
            licz["korekta_ok" if l["sekwencja"] == sek else "korekta_zmiana_branzy"] += 1
        else:
            db.execute("UPDATE leady SET pkd_ok=0, nastepny=NULL, status=CASE WHEN status IN ('nowy','w_sekwencji') "
                       "THEN 'zla_branza' ELSE status END WHERE email=?", (em,))
            licz["korekta_zla_branza"] += 1


def powod_odrzucenia(db, r):
    """Dlaczego wiersz z pliku leadów nie wchodzi do kolejki (None = przechodzi)."""
    em = (r.get("email") or "").strip().lower()
    if not EMAIL_OK.match(em):
        return "zly_email"
    if not BRANZA_SEKWENCJA.get((r.get("branza") or "").strip().lower()):
        return "nieznana_branza"
    if not czysta_nazwa(r.get("firma")):
        return "brak_nazwy"
    if (r.get("weryfikacja") or "").strip() not in AKCEPTUJ_WERYFIKACJE:
        return "weryfikacja_" + ((r.get("weryfikacja") or "").strip() or "pusta")
    if db.execute("SELECT 1 FROM wypisani WHERE email=?", (em,)).fetchone():
        return "wypisany"
    return None


def diagnoza_importu(db):
    """Przegląd wszystkich dostępnych plików leadów (także już zaimportowanych): ile wierszy jest poza bazą i dlaczego.
    Tylko liczy, niczego nie zmienia."""
    powody, wiersze, w_bazie, pliki_bez_kolumn = Counter(), 0, set(), 0
    for plik in sorted(glob.glob(os.path.join(WEJSCIE, "*.csv"))):
        if "korekta_" in os.path.basename(plik):
            continue
        with open(plik, encoding="utf-8-sig", newline="") as f:
            rd = csv.DictReader(f)
            if not rd.fieldnames or not {"email", "firma", "branza", "miasto"} <= set(rd.fieldnames):
                pliki_bez_kolumn += 1
                continue
            for r in rd:
                wiersze += 1
                em = (r.get("email") or "").strip().lower()
                if em in w_bazie:
                    powody["duplikat_w_plikach"] += 1
                    continue
                if db.execute("SELECT 1 FROM leady WHERE email=?", (em,)).fetchone():
                    w_bazie.add(em)
                    continue
                powody[powod_odrzucenia(db, r) or "nie_zaimportowany"] += 1
                w_bazie.add(em)
    log("Diagnoza importu:", json.dumps({"wiersze_w_plikach": wiersze, "unikalne_w_bazie_z_plikow": len(w_bazie) - sum(
        v for k, v in powody.items() if k != "duplikat_w_plikach"), "pliki_bez_kolumn": pliki_bez_kolumn, "poza_baza": dict(powody)},
        ensure_ascii=False))


def importuj(db):
    for plik in sorted(glob.glob(os.path.join(WEJSCIE, "*.csv"))):
        klucz = os.path.basename(plik)
        ponownie = bool(db.execute("SELECT 1 FROM artefakty WHERE id=?", (klucz,)).fetchone())
        if ponownie and "korekta_" in klucz:
            # leady dodane później (np. bez miasta) też dostają wynik korekty
            with open(plik, encoding="utf-8-sig", newline="") as f:
                rd = csv.DictReader(f)
                if rd.fieldnames and {"email", "branza"} <= set(rd.fieldnames):
                    koryguj(db, rd, tylko_niesprawdzone=True)
            db.commit()
            continue
        # plik leadów już zaimportowany: czytamy ponownie i dodajemy tylko brakujące wiersze (INSERT OR IGNORE),
        # bo reguły importu się zmieniają (np. od 25.12 lead bez miasta też wchodzi)
        with open(plik, encoding="utf-8-sig", newline="") as f:
            rd = csv.DictReader(f)
            if "korekta_" in klucz and rd.fieldnames and {"email", "branza"} <= set(rd.fieldnames):
                koryguj(db, rd)
                db.execute("INSERT INTO artefakty VALUES(?,?)", (klucz, teraz().isoformat()))
                db.commit()
                continue
            if not rd.fieldnames or not {"email", "firma", "branza", "miasto"} <= set(rd.fieldnames):
                if not ponownie:
                    log("Import: plik bez wymaganych kolumn – pomijam")
                continue
            for r in rd:
                em = (r.get("email") or "").strip().lower()
                sek = BRANZA_SEKWENCJA.get((r.get("branza") or "").strip().lower())
                firma = czysta_nazwa(r.get("firma"))
                miasto = (r.get("miasto") or "").strip().title()
                if powod_odrzucenia(db, r):
                    if not ponownie:
                        licz["import_pominiete"] += 1
                    continue
                c = db.execute("INSERT OR IGNORE INTO leady(email,firma,miasto,branza,sekwencja,dodano,pkd_ok) VALUES(?,?,?,?,?,?,?)",
                               (em, firma, miasto, r.get("branza"), sek, teraz().date().isoformat(),
                                1 if (r.get("pkd_glowny") or "").strip() else None))
                if c.rowcount:
                    licz["import_nowe"] += 1
                elif not ponownie:
                    licz["import_pominiete"] += 1
        if ponownie:
            continue
        db.execute("INSERT INTO artefakty VALUES(?,?)", (klucz, teraz().isoformat()))
        db.commit()


# ---------------- IMAP ----------------
def adres(h):
    return (email.utils.parseaddr(str(h or ""))[1] or "").lower()


def tekst_wlasny(msg):
    """Tekst odpowiedzi bez cytatu naszego maila."""
    try:
        cz = msg.get_body(preferencelist=("plain", "html"))
        t = cz.get_content() if cz else ""
        if cz is not None and cz.get_content_type() == "text/html":
            t = re.split(r"(?is)<blockquote|class=\"?gmail_quote|id=\"?divRplyFwdMsg|id=\"?appendonsend", t)[0]
            t = re.sub(r"(?i)<br\s*/?>|</p>|</div>", "\n", t)
            t = re.sub(r"<[^>]+>", " ", t)
    except Exception:
        t = ""
    out = []
    for l in (t or "").splitlines():
        s = l.strip()
        if s.startswith(">") or re.match(r"(?i)^(w dniu|dnia|on .+wrote|.+napisał|.+pisze:|-{2,}\s*(original|oryginaln)|od:|from:|wysłane z|sent from)", s):
            break
        if s:
            out.append(s)
    return " ".join(out)[:1000]


def raport_odbicia(msg):
    """Lista (adres, status) trwałych niedoręczeń z raportu DSN; [] gdy to opóźnienie albo nie DSN."""
    wyn = []
    for cz in msg.walk():
        if cz.get_content_type() == "message/delivery-status":
            for blok in re.split(r"\n\s*\n", cz.as_string()):
                akcja = re.search(r"(?im)^Action:\s*(\S+)", blok)
                status = re.search(r"(?im)^Status:\s*([245]\.\d+\.\d+)", blok)
                odb = re.search(r"(?im)^(?:Final|Original)-Recipient:\s*rfc822;\s*<?([^\s>]+)", blok)
                if akcja and akcja.group(1).lower() == "failed" and status and status.group(1).startswith("5") and odb:
                    wyn.append((odb.group(1).lower(), status.group(1)))
    return wyn


def czy_auto(msg, temat):
    if msg.get("Auto-Submitted", "no").strip().lower() != "no":
        return True
    if msg.get("X-Autoreply") or msg.get("X-Autorespond") or msg.get("X-Auto-Response-Suppress"):
        return True
    if (msg.get("Precedence") or "").strip().lower() in ("auto_reply", "bulk", "junk", "list"):
        return True
    return bool(AUTO_TEMAT_RE.search(temat))


def obsluz_wiadomosc(db, raw):
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    od = adres(msg.get("From"))
    try:
        temat = str(make_header(decode_header(msg.get("Subject", ""))))
    except Exception:
        temat = str(msg.get("Subject", ""))
    ref = " ".join(str(msg.get(h, "")) for h in ("In-Reply-To", "References"))
    if msg.get_content_type() == "multipart/report":
        if "delivery-status" not in (msg.get_param("report-type") or ""):
            return                                        # np. potwierdzenie przeczytania
        twarde = raport_odbicia(msg)
        if not twarde:
            licz["odbicia_miekkie"] += 1                  # opóźnienie albo 4.x.x – nic nie robimy
            return
        for em, st in twarde:
            stat = "odbicie" if re.match(r"5\.(1\.\d+|2\.1)$", st) else "odrzucony"
            if db.execute("UPDATE leady SET status=?, nastepny=NULL WHERE email=? AND status NOT IN ('odbicie','odrzucony')",
                          (stat, em)).rowcount:
                db.execute("UPDATE wysylki SET wynik='odbicie' WHERE id=(SELECT MAX(id) FROM wysylki WHERE email=?)", (em,))
                licz["odbicia"] += 1
        return
    if re.match(r"(mailer-daemon|postmaster)@", od):
        return                                            # niedoręczenie bez raportu DSN: nie zgadujemy
    lead = db.execute("SELECT email FROM leady WHERE email=?", (od,)).fetchone()
    if not lead:
        for mid in re.findall(r"<[^<>\s]+>", ref):
            lead = db.execute("SELECT email FROM wysylki WHERE msgid=?", (mid,)).fetchone()
            if lead:
                break
    if not lead:
        return
    em = lead["email"]
    if re.fullmatch(r"\s*(?:re:\s*)?wypisz\s*", temat, re.I):
        # nasz nagłówek List-Unsubscribe (mailto:…?subject=wypisz): zawsze wypis, także gdy klient poczty oznaczy go jako automatyczny
        wypisz(db, em, "list-unsubscribe")
        return
    if czy_auto(msg, temat):
        licz["autoodpowiedzi"] += 1
        return
    if db.execute("UPDATE leady SET status='odpowiedz', nastepny=NULL WHERE email=? AND status NOT IN ('odbicie','odpowiedz','wypisany')",
                  (em,)).rowcount:
        licz["odpowiedzi"] += 1
    if WYPIS_RE.search(tekst_wlasny(msg)):
        wypisz(db, em, "odpowiedź")


def wypisz(db, em, powod):
    if db.execute("INSERT OR IGNORE INTO wypisani VALUES(?,?,?)", (em, teraz().isoformat(), powod)).rowcount:
        licz["wypisani"] += 1
    db.execute("UPDATE leady SET status='wypisany', nastepny=NULL WHERE email=?", (em,))


DKIM_NAGLOWKI = [b"From", b"To", b"Subject", b"Date", b"Message-ID", b"In-Reply-To", b"References",
                 b"List-Unsubscribe", b"List-Unsubscribe-Post", b"MIME-Version", b"Content-Type"]


def podpisz_dkim(raw, dom):
    """Własny podpis DKIM (dhosting nie podpisuje). Klucz z sekretu DKIM_KLUCZ, rekord TXT <DKIM_SELEKTOR>._domainkey.<domena>.
    Bez klucza mail idzie bez podpisu."""
    klucz = os.environ.get("DKIM_KLUCZ", "").strip()
    if not klucz:
        return raw
    import dkim                                   # dkimpy, instalowany w workflow tylko na potrzeby podpisu
    if "\\n" in klucz and "\n" not in klucz:      # sekret wklejony jako jedna linia z \n
        klucz = klucz.replace("\\n", "\n")
    sel = os.environ.get("DKIM_SELEKTOR", "styk").encode()
    obecne = {h.split(b":", 1)[0].strip().lower() for h in raw.split(b"\r\n\r\n", 1)[0].split(b"\r\n") if b":" in h}
    nagl = [h for h in DKIM_NAGLOWKI if h.lower() in obecne]
    podpis = dkim.sign(raw, sel, dom.encode(), klucz.encode(), canonicalize=(b"relaxed", b"relaxed"), include_headers=nagl)
    return podpis + raw


def polacz_smtp(host, port, nazwa):
    """465 = SSL od razu, inny port = STARTTLS. Gdy 465 nie mówi SSL (WRONG_VERSION_NUMBER), próba STARTTLS na 587."""
    if port == 465:
        try:
            return smtplib.SMTP_SSL(host, 465, context=ssl.create_default_context(), timeout=60, local_hostname=nazwa)
        except ssl.SSLError as e:
            log("SMTP: 465 bez SSL (" + type(e).__name__ + "), próbuję STARTTLS na 587")
            port = 587
    s = smtplib.SMTP(host, port, timeout=60, local_hostname=nazwa)
    s.starttls(context=ssl.create_default_context())
    return s


def polacz_imap(k, imap_factory):
    if imap_factory:
        return imap_factory(k)
    host, port = k.get("imap_host") or IMAP_HOST, int(k.get("imap_port") or IMAP_PORT)
    if port == 993:
        try:
            im = imaplib.IMAP4_SSL(host, 993, ssl_context=ssl.create_default_context(), timeout=60)
        except ssl.SSLError:                    # serwer bez SSL na 993: STARTTLS na 143
            port = 143
    if port != 993:
        im = imaplib.IMAP4(host, port, timeout=60)
        im.starttls(ssl_context=ssl.create_default_context())
    im.login(k["login"], k["haslo"])
    return im


def q(folder):
    return '"' + folder.replace('"', '') + '"'


def foldery(im):
    """(foldery do czytania, folder księgi). Nazwy z LIST, prefiks z NAMESPACE: działa z OVH/Zimbrą („Junk”, „Cold-wyslane”)
    i z Dovecotem Hostido/domena.pl („INBOX.spam”, „INBOX.Cold-wyslane”). Wynik zapamiętany na połączeniu."""
    if getattr(im, "_cold_foldery", None):
        return im._cold_foldery
    wyn, ksiega, prefiks = ["INBOX"], None, ""
    try:
        typ, ns = im.namespace()
        s = ns[0].decode(errors="ignore") if ns and isinstance(ns[0], bytes) else str(ns[0] if ns else "")
        m = re.match(r'\s*\(\(\s*"([^"]*)"', s)
        if typ == "OK" and m:
            prefiks = m.group(1)                       # np. „INBOX.” w Dovecocie, „” w Zimbrze
    except Exception:
        pass
    try:
        typ, lista = im.list()
        for l in lista or []:
            s = l.decode(errors="ignore") if isinstance(l, bytes) else str(l)
            m = re.match(r'\s*\(([^)]*)\)\s+(?:"(?:[^"\\]|\\.)*"|NIL)\s+(.+?)\s*$', s, re.I)
            if not m or re.search(r"\\Noselect", m.group(1), re.I):
                continue
            flagi, nazwa = m.group(1), m.group(2).strip().strip('"')
            ost = re.split(r"[./]", nazwa)[-1]         # ostatni człon, np. „spam” z „INBOX.spam”
            if ost.lower() == FOLDER_KSIEGA.lower():
                ksiega = nazwa
            elif (re.search(r"\\Junk", flagi, re.I) or re.search(r"junk|spam", ost, re.I)) and len(wyn) < 3:
                wyn.append(nazwa)
    except Exception:
        pass
    im._cold_foldery = (wyn, ksiega or prefiks + FOLDER_KSIEGA)
    return im._cold_foldery


def foldery_do_czytania(im):
    return foldery(im)[0]


def czytaj_skrzynki(db, konta, imap_factory=None):
    """Zwraca zbiór loginów kont, których skrzynek nie udało się przeczytać (te konta nie wysyłają w tym przebiegu)."""
    zle = set()
    for nr, k in enumerate(konta, 1):
        try:
            im = polacz_imap(k, imap_factory)
            for folder in foldery_do_czytania(im):
                typ, _ = im.select(q(folder), readonly=True)
                if typ != "OK":
                    continue
                uv = im.response("UIDVALIDITY")[1][0]
                uv = uv.decode() if isinstance(uv, bytes) else str(uv)
                r = db.execute("SELECT uidvalidity, ostatni_uid FROM imap WHERE konto=? AND folder=?", (k["login"], folder)).fetchone()
                ost = r["ostatni_uid"] if r and r["uidvalidity"] == uv else 0
                typ, d = im.uid("SEARCH", None, f"UID {ost + 1}:*")
                for u in sorted(int(x) for x in (d[0] or b"").split() if int(x) > ost):
                    typ, dd = im.uid("FETCH", str(u), "(BODY.PEEK[])")
                    raw = next((x[1] for x in dd if isinstance(x, tuple)), b"")
                    try:
                        obsluz_wiadomosc(db, raw)
                    except Exception as e:
                        log("IMAP: błąd parsowania wiadomości:", type(e).__name__)
                        try:      # awaryjnie: sam nadawca zatrzymuje sekwencję
                            od = adres(BytesParser(policy=policy.compat32).parsebytes(raw).get("From"))
                            db.execute("UPDATE leady SET status='odpowiedz', nastepny=NULL WHERE email=? AND status='w_sekwencji'", (od,))
                        except Exception:
                            pass
                    ost = max(ost, u)
                db.execute("INSERT OR REPLACE INTO imap VALUES(?,?,?,?)", (k["login"], folder, uv, ost))
                db.commit()
            im.logout()
        except Exception as e:
            zle.add(k["login"])
            log(f"IMAP: konto nr {nr} niedostępne ({type(e).__name__}) – nie wysyła w tym przebiegu")
    return zle


# ---------------- księga wysłanych (trwała, w skrzynkach nadawców) ----------------
def do_ksiegi(im, msg, krok, sek):
    kopia = EmailMessage()
    for h, v in msg.items():
        if h.lower() not in ("content-type", "content-transfer-encoding", "mime-version"):
            kopia[h] = v
    kopia["X-Cold-Krok"] = str(krok)
    kopia["X-Cold-Sekwencja"] = sek
    kopia.set_content(msg.get_content(), charset="utf-8")
    typ, _ = im.append(q(foldery(im)[1]), "(\\Seen)", imaplib.Time2Internaldate(time.time()), kopia.as_bytes())
    if typ != "OK":
        raise RuntimeError("APPEND odrzucony")


def uzgodnij_z_ksiega(db, konta, imap_factory, zle):
    """Każdy mail z księgi, którego nie ma w stanie (stan cofnięty/utracony), dopisujemy do stanu przed wysyłką."""
    for nr, k in enumerate(konta, 1):
        if k["login"] in zle:
            continue
        try:
            im = polacz_imap(k, imap_factory)
            fk = foldery(im)[1]
            im.create(q(fk))                              # istniejący folder: serwer odpowie NO, to nie błąd
            typ, _ = im.select(q(fk), readonly=True)
            if typ != "OK":
                raise RuntimeError("brak folderu księgi")
            od = (teraz() - dt.timedelta(days=KSIEGA_DNI)).strftime("%d-%b-%Y")
            typ, d = im.uid("SEARCH", None, f"SINCE {od}")
            uids = (d[0] or b"").split()
            for i in range(0, len(uids), 200):
                typ, dd = im.uid("FETCH", b",".join(uids[i:i + 200]).decode(),
                                 "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID TO FROM DATE SUBJECT X-COLD-KROK X-COLD-SEKWENCJA)])")
                for x in dd:
                    if isinstance(x, tuple):
                        dopisz_z_ksiegi(db, BytesParser(policy=policy.default).parsebytes(x[1], headersonly=True), k["login"])
            db.commit()
            im.logout()
        except Exception as e:
            zle.add(k["login"])
            log(f"Księga: konto nr {nr} niedostępne ({type(e).__name__}) – nie wysyła w tym przebiegu")


def dopisz_z_ksiegi(db, h, konto):
    mid, cel = str(h.get("Message-ID", "")).strip(), adres(h.get("To"))
    try:
        krok = int(str(h.get("X-Cold-Krok", "0")).strip() or 0)
    except ValueError:
        return
    if not mid or not cel or krok not in (1, 2, 3) or db.execute("SELECT 1 FROM wysylki WHERE msgid=?", (mid,)).fetchone():
        return
    nad = adres(h.get("From"))
    kiedy = email.utils.parsedate_to_datetime(str(h.get("Date"))).astimezone(PL)
    db.execute("INSERT OR IGNORE INTO wysylki(email,krok,nadawca,konto,kiedy,msgid,wynik) VALUES(?,?,?,?,?,?,'ok')",
               (cel, krok, nad, konto, kiedy.isoformat(), mid))
    temat = re.sub(r"^Re:\s*", "", str(h.get("Subject", "")))
    nast = plus_robocze(kiedy.date(), FU_DNI[krok - 1]).isoformat() if krok < 3 else None
    st = "w_sekwencji" if krok < 3 else "zakonczony"
    l = db.execute("SELECT krok FROM leady WHERE email=?", (cel,)).fetchone()
    if not l:
        db.execute("INSERT INTO leady(email,firma,miasto,branza,sekwencja,dodano,status,krok,nadawca,temat,msgid1,msgid_ost,nastepny)"
                   " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (cel, "", "", "", str(h.get("X-Cold-Sekwencja", "")), kiedy.date().isoformat(), "zakonczony", krok, nad, temat,
                    mid if krok == 1 else None, mid, None))     # bez danych firmy nie dokończymy sekwencji: bezpiecznie kończymy
    elif l["krok"] < krok:
        db.execute("UPDATE leady SET krok=?, nadawca=?, temat=COALESCE(temat,?), msgid1=COALESCE(msgid1,?), msgid_ost=?,"
                   " nastepny=CASE WHEN status IN ('nowy','w_sekwencji') THEN ? ELSE nastepny END,"
                   " status=CASE WHEN status IN ('nowy','w_sekwencji') THEN ? ELSE status END WHERE email=?",
                   (krok, nad, temat, mid if krok == 1 else None, mid, nast, st, cel))
    licz["uzgodnione_z_ksiegi"] += 1


# ---------------- progi i limity ----------------
def domena(a):
    return a.split("@")[1].lower()


def zakazana(a):
    """Czy adres należy do domeny, z której nie wolno wysyłać cold maili (stykcompany.pl i subdomeny; getstykcompany.pl – nie)."""
    d = str(a or "").rsplit("@", 1)[-1].strip().strip(">").rstrip(".").lower()
    return any(d == z or d.endswith("." + z) for z in ZAKAZANE_DOMENY)


def pilnuj_progow(db):
    dzis = teraz().date().isoformat()
    od7 = (teraz() - dt.timedelta(days=7)).isoformat()
    po_dom = {}
    for nad, n, o in db.execute("SELECT nadawca, COUNT(*), SUM(wynik='odbicie') FROM wysylki WHERE kiedy>=? AND wynik IN ('ok','odbicie')"
                                " GROUP BY nadawca", (od7,)).fetchall():
        a = po_dom.setdefault(domena(nad), [0, 0])
        a[0] += n
        a[1] += o or 0
    for d, (n, o) in po_dom.items():
        # w pierwszych dniach domena ma mało wysyłek, więc wtedy próg bezwzględny: 3 odbicia
        if (n >= 40 and o / n > PROG_ODBIC) or (n < 40 and o >= 4):
            r = db.execute("SELECT pauza_do FROM domeny WHERE domena=?", (d,)).fetchone()
            if not (r and r["pauza_do"] and r["pauza_do"] >= dzis):
                db.execute("INSERT OR REPLACE INTO domeny VALUES(?,?,?)",
                           (d, (teraz().date() + dt.timedelta(days=3)).isoformat(), f"odbicia {o}/{n}"))
                licz["pauzy_domen"] += 1
    n = sum(v[0] for v in po_dom.values())
    o = sum(v[1] for v in po_dom.values())
    if n >= MIN_STOP and o / n > PROG_STOP:
        flaga(db, "stop", f"odbicia łącznie {o}/{n} w 7 dni ({dzis})")
    else:
        flaga(db, "stop", usun=True)                  # samo wznawia, gdy odsetek wróci poniżej progu
    db.commit()
    return flaga(db, "stop")


def wiek_domeny(db, d, dzis):
    """Liczba dni, w których domena naprawdę wysłała maile (sucho/test/pauza się nie liczą)."""
    return db.execute("SELECT COUNT(DISTINCT substr(kiedy,1,10)) FROM wysylki WHERE nadawca LIKE ? AND wynik IN ('ok','odbicie')"
                      " AND substr(kiedy,1,10) < ?", ("%@" + d, dzis.isoformat())).fetchone()[0]


def rozgrzana(wiek):
    return wiek >= RAMPA[-1][0] + 5


def dzien_wysylki(db, konta, dzis):
    """Decyzja Mateusza 15.12: dopóki któraś domena się rozgrzewa, wysyłka codziennie (także niedziele i święta);
    gdy wszystkie są rozgrzane – pon–sob bez świąt."""
    domeny = {domena(n) for k in konta for n in k["nadawcy"] if not zakazana(n)}
    if any(not rozgrzana(wiek_domeny(db, d, dzis)) for d in domeny):
        return True
    return roboczy(dzis)


def limit_domeny(db, d, dzis):
    """Limit dzienny domeny wg rampy od wieku domeny (dni realnej wysyłki)."""
    r = db.execute("SELECT pauza_do FROM domeny WHERE domena=?", (d,)).fetchone()
    if r and r["pauza_do"] and r["pauza_do"] >= dzis.isoformat():
        return 0
    wiek = wiek_domeny(db, d, dzis)
    lim = RAMPA[0][1]
    for od, l in RAMPA:
        if wiek >= od:
            lim = l
    if rozgrzana(wiek):
        lim = LIMIT_DOMENA
    return min(lim, LIMIT_DOMENA)


def wyslane_dzis_domena(db, d, dzis):
    return db.execute("SELECT COUNT(*) FROM wysylki WHERE nadawca LIKE ? AND substr(kiedy,1,10)=? AND wynik IN ('ok','odbicie')",
                      ("%@" + d, dzis.isoformat())).fetchone()[0]


def wyslane_godzina(db, konto):
    od = (teraz() - dt.timedelta(hours=1)).isoformat()
    return db.execute("SELECT COUNT(*) FROM wysylki WHERE konto=? AND kiedy>=? AND wynik IN ('ok','odbicie')", (konto, od)).fetchone()[0]


# ---------------- treść ----------------
def stopka():
    return os.environ.get("STOPKA", "").replace("\\n", "\n").strip()


def jedna_linia(x):
    """Nazwy z CEIDG potrafią mieć znaki nowej linii/tabulatory – w nagłówku (temat) wywalają EmailMessage."""
    return " ".join(str(x or "").split())


def wypelnij(t, lead):
    miasto = jedna_linia(lead["miasto"])
    if not miasto:                                       # część starych leadów nie ma miasta: „detailing {{miasto}}” → „detailing”
        t = t.replace(" {{miasto}}", "")
    t = t.replace("{{nazwa_firmy}}", jedna_linia(lead["firma"])).replace("{{miasto}}", miasto)
    if "{{" in t:
        raise ValueError("niewypełniona zmienna")
    return t


def zbuduj(lead, krok, nadawca, sekw):
    s = sekw[lead["sekwencja"]]
    temat = jedna_linia(wypelnij(random.choice(s["tematy"]), lead) if krok == 1 else "Re: " + jedna_linia(lead["temat"]))
    tresc = wypelnij(s[{1: "mail1", 2: "fu1", 3: "fu2"}[krok]], lead) + ("\n\n-- \n" + stopka() if stopka() else "") + "\n"
    m = EmailMessage()
    m["From"] = email.utils.formataddr((NADAWCA_NAZWA, nadawca))
    m["To"] = lead["email"]
    m["Subject"] = temat
    m["Date"] = email.utils.format_datetime(teraz())
    mid = email.utils.make_msgid(domain=domena(nadawca))
    m["Message-ID"] = mid
    m["List-Unsubscribe"] = f"<mailto:{nadawca}?subject=wypisz>"
    if krok > 1 and lead["msgid_ost"]:
        m["In-Reply-To"] = lead["msgid_ost"]
        m["References"] = " ".join(dict.fromkeys(x for x in (lead["msgid1"], lead["msgid_ost"]) if x))
    m.set_content(tresc, charset="utf-8")
    return m, temat, mid


# ---------------- wysyłka ----------------
class Konta:
    def __init__(self, konta, smtp_factory=None, imap_factory=None, ksiega=True):
        self.konta = {k["login"]: k for k in konta}
        self.smtp, self.imap = {}, {}
        self.sf, self.imf, self.ksiega = smtp_factory, imap_factory, ksiega
        self.wylaczone = set()

    def _smtp(self, konto):
        if konto not in self.smtp:
            if self.sf:
                self.smtp[konto] = self.sf(konto)
            else:
                k = self.konta[konto]
                s = polacz_smtp(k.get("smtp_host") or SMTP_HOST, int(k.get("smtp_port") or SMTP_PORT), domena(konto))
                s.login(konto, self.konta[konto]["haslo"])
                self.smtp[konto] = s
        return self.smtp[konto]

    def wyslij(self, konto, msg):
        if zakazana(konto) or zakazana(adres(msg["From"])):   # ostatni bezpiecznik przed każdym SMTP (produkcja i test)
            raise RuntimeError("nadawca w zakazanej domenie – nie wysyłam")
        od = adres(msg["From"])
        do = [a for _, a in email.utils.getaddresses(msg.get_all("To", []) + msg.get_all("Cc", []))]
        raw = podpisz_dkim(msg.as_bytes(policy=policy.SMTP), domena(od))
        try:
            self._smtp(konto).sendmail(od, do, raw)
        except (smtplib.SMTPServerDisconnected, ConnectionError):
            self.smtp.pop(konto, None)          # połączenie wygasło między mailami: jedna ponowna próba
            self._smtp(konto).sendmail(od, do, raw)

    def zapisz_w_ksiedze(self, konto, msg, krok, sek):
        if not self.ksiega:
            return
        try:
            try:
                if konto not in self.imap:
                    self.imap[konto] = polacz_imap(self.konta[konto], self.imf)
                do_ksiegi(self.imap[konto], msg, krok, sek)
            except Exception:
                # serwer zrywa bezczynne połączenie IMAP (15.12: „abort” po kilku minutach) – jedno ponowienie na świeżym
                stare = self.imap.pop(konto, None)
                try:
                    stare and stare.logout()
                except Exception:
                    pass
                self.imap[konto] = polacz_imap(self.konta[konto], self.imf)
                do_ksiegi(self.imap[konto], msg, krok, sek)
        except Exception as e:
            self.imap.pop(konto, None)
            self.wylaczone.add(konto)              # bez księgi nie wysyłamy dalej z tego konta
            log("Księga: zapis nieudany –", type(e).__name__, "– konto wstrzymane do końca przebiegu")

    def zamknij(self):
        # dpoczta zrywa bezczynne połączenia; quit/logout na martwym gnieździe czekał po 60 s na konto (25.12: +32 min)
        for s in list(self.smtp.values()) + list(self.imap.values()):
            try:
                if getattr(s, "sock", None):
                    s.sock.settimeout(5)
                s.quit() if hasattr(s, "quit") else s.logout()
            except Exception:
                pass


def plan(db, konta, dzis, zle):
    """(lead, krok, nadawca, konto) na resztę dnia: należne follow-upy, potem nowe maile 1. Nic nie zapisuje."""
    nadawcy = [(n.lower(), k["login"]) for k in konta if k["login"] not in zle for n in k["nadawcy"]]
    konto_nad = dict(nadawcy)
    wolne, aliasy = {}, {}
    for n, _ in nadawcy:
        d = domena(n)
        aliasy.setdefault(d, []).append(n)
        if d not in wolne:
            wolne[d] = max(0, limit_domeny(db, d, dzis) - wyslane_dzis_domena(db, d, dzis))
    zadania = []
    # tylko leady z branżą sprawdzoną z PKD głównego (pkd_ok=1): reszta czeka na korektę z leadgenu
    for lead in db.execute("SELECT * FROM leady WHERE status='w_sekwencji' AND pkd_ok=1 AND nastepny<=? AND proby<? ORDER BY nastepny",
                           (dzis.isoformat(), MAKS_PROB)).fetchall():
        d = domena(lead["nadawca"])
        if lead["nadawca"] in konto_nad and wolne.get(d, 0) > 0:
            zadania.append((lead, lead["krok"] + 1, lead["nadawca"], konto_nad[lead["nadawca"]]))
            wolne[d] -= 1
    if zle:
        # księga konta nieprzeczytana: po cofniętym stanie jego maile 1 wyglądałyby na niewysłane i inne konto
        # wysłałoby tej firmie drugi mail 1. Dlatego bez nowych maili 1, dopóki wszystkie księgi nie są uzgodnione.
        licz["konta_niedostepne"] = len(zle)
        log(f"Konta bez odczytanej skrzynki/księgi: {len(zle)} – w tym przebiegu tylko follow-upy, bez nowych maili 1")
        return zadania
    nowe_dzis = db.execute("SELECT COUNT(*) FROM wysylki WHERE krok=1 AND substr(kiedy,1,10)=? AND wynik IN ('ok','odbicie')",
                           (dzis.isoformat(),)).fetchone()[0]
    for lead in db.execute("SELECT * FROM leady WHERE status='nowy' AND pkd_ok=1 AND proby<? ORDER BY dodano, rowid LIMIT ?",
                           (MAKS_PROB, max(0, CEL_NOWYCH - nowe_dzis))).fetchall():
        if not wolne:
            break
        d = max(wolne, key=lambda x: wolne[x])
        if wolne[d] <= 0:
            break
        n = random.choice(aliasy[d])
        zadania.append((lead, 1, n, konto_nad[n]))
        wolne[d] -= 1
    return zadania


def przeplataj(zadania):
    """Follow-upy pierwsze, a w każdej grupie konta na zmianę (round-robin)."""
    wyn = []
    for grupa in ([z for z in zadania if z[1] > 1], [z for z in zadania if z[1] == 1]):
        po_koncie = {}
        for z in grupa:
            po_koncie.setdefault(z[3], []).append(z)
        kolejki = list(po_koncie.values())
        while kolejki:
            for q in list(kolejki):
                wyn.append(q.pop(0))
                if not q:
                    kolejki.remove(q)
    return wyn


def koniec_okna(t):
    return t.replace(hour=OKNO[1], minute=0, second=0, microsecond=0)


def ile_teraz(n_zadan, t):
    """Pula na resztę dnia rozłożona równo na przebiegi do końca okna."""
    zostalo = (koniec_okna(t) - t).total_seconds() / 60
    przebiegi = max(1, int(zostalo // CO_ILE_MIN) + (1 if zostalo % CO_ILE_MIN > 5 else 0))
    return -(-n_zadan // przebiegi) if n_zadan else 0


def wysylaj(db, konta, sekw, kk, dzis, zle, tryb, sleep=time.sleep):
    wszystkie = plan(db, konta, dzis, zle)
    zadania = przeplataj(wszystkie)[:len(wszystkie) if DOKONCZ else ile_teraz(len(wszystkie), teraz())]
    deadline = min(teraz() + dt.timedelta(minutes=PRZEBIEG_MIN), koniec_okna(teraz()))
    for i, (lead, krok, nadawca, konto) in enumerate(zadania):
        if teraz() >= deadline:
            break
        if konto in kk.wylaczone or wyslane_godzina(db, konto) >= LIMIT_KONTO_H:
            continue
        if db.execute("SELECT 1 FROM wypisani WHERE email=?", (lead["email"],)).fetchone():
            db.execute("UPDATE leady SET status='wypisany', nastepny=NULL WHERE email=?", (lead["email"],))
            continue
        try:
            msg, temat, mid = zbuduj(lead, krok, nadawca, sekw)
        except Exception as e:                            # jeden zły lead nie może zatrzymać całej wysyłki
            log("Pominięty lead (nie da się zbudować maila):", type(e).__name__)
            licz["pominiete_bledne"] += 1
            db.execute("UPDATE leady SET proby=proby+1 WHERE email=?", (lead["email"],))
            db.commit()
            continue
        cel, wynik = lead["email"], "ok"
        if tryb == "produkcja":
            try:
                kk.wyslij(konto, msg)
            except smtplib.SMTPRecipientsRefused as e:
                kod = next(iter(e.recipients.values()))[0]
                wynik = "odbicie" if 500 <= kod < 600 else "blad"
            except smtplib.SMTPAuthenticationError:
                wynik = "blad"
                kk.wylaczone.add(konto)
                licz["konta_wylaczone"] += 1
                log("SMTP: logowanie odrzucone – konto wstrzymane do końca przebiegu")
            except smtplib.SMTPResponseException as e:
                wynik = "blad"
                if 500 <= e.smtp_code < 600:              # 5.7.x itp.: polityka serwera, nie męczymy konta
                    kk.wylaczone.add(konto)
                    licz["konta_wylaczone"] += 1
                log("SMTP: kod", e.smtp_code)
            except Exception as e:
                wynik = "blad"
                log("SMTP: błąd", type(e).__name__)
            if wynik == "blad":
                licz["bledy_smtp"] += 1
                db.execute("UPDATE leady SET proby=proby+1 WHERE email=?", (cel,))
                db.commit()
                continue
            db.execute("INSERT INTO wysylki(email,krok,nadawca,konto,kiedy,msgid,wynik) VALUES(?,?,?,?,?,?,?)",
                       (cel, krok, nadawca, konto, teraz().isoformat(), mid, wynik))
            if wynik == "ok":
                nast = plus_robocze(dzis, FU_DNI[krok - 1]).isoformat() if krok < 3 else None
                db.execute("UPDATE leady SET status=?, krok=?, nadawca=?, temat=COALESCE(temat, ?), msgid1=COALESCE(msgid1, ?),"
                           " msgid_ost=?, nastepny=? WHERE email=?",
                           ("w_sekwencji" if krok < 3 else "zakonczony", krok, nadawca, temat, mid, mid, nast, cel))
            else:
                db.execute("UPDATE leady SET status='odbicie', nastepny=NULL WHERE email=?", (cel,))
                licz["odbicia"] += 1
            db.commit()
            if wynik == "ok":
                kk.zapisz_w_ksiedze(konto, msg, krok, lead["sekwencja"])
        if wynik == "ok":
            licz[{1: "wyslane_m1", 2: "wyslane_fu1", 3: "wyslane_fu2"}[krok]] += 1
        if tryb == "produkcja" and i < len(zadania) - 1:
            zostalo_s = (deadline - teraz()).total_seconds()
            odstep = max(ODSTEP[0], min(ODSTEP[1], zostalo_s / (len(zadania) - i)))
            sleep(odstep * random.uniform(0.7, 1.0))
    return len(wszystkie) - len(zadania)          # zostało na kolejne przebiegi dziś


def tryb_test(konta, sekw, kk):
    """Po 3 maile (mail 1, FU1, FU2 w jednym wątku) z każdego aliasu na TEST_ODBIORCA."""
    bledy = []
    domeny = {d.strip().lower() for d in os.environ.get("TEST_DOMENY", "").split(",") if d.strip()}
    kroki = (1,) if os.environ.get("TEST_KROKI") == "1" else (1, 2, 3)
    for k in konta:
        for n in k["nadawcy"]:
            if domeny and domena(n) not in domeny:
                continue
            lead = {"email": os.environ["TEST_ODBIORCA"], "firma": "Test Detailing", "miasto": "Olsztyn", "sekwencja": "detailing",
                    "temat": None, "msgid1": None, "msgid_ost": None}
            try:
                for krok in kroki:
                    msg, temat, mid = zbuduj(lead, krok, n, sekw)
                    kk.wyslij(k["login"], msg)
                    lead.update(temat=lead["temat"] or temat, msgid1=lead["msgid1"] or mid, msgid_ost=mid)
                    licz[{1: "wyslane_m1", 2: "wyslane_fu1", 3: "wyslane_fu2"}[krok]] += 1
            except Exception as e:                  # jedno złe konto nie zatrzymuje testu pozostałych
                kk.smtp.pop(k["login"], None)
                kod = getattr(e, "smtp_code", "")
                bledy.append(f"{n}: {type(e).__name__} {kod}".strip())
                log("Test: błąd konta", n, "–", type(e).__name__, kod)
    licz["test_bledy"] = len(bledy)
    if bledy:
        log("Test: konta z błędem (" + str(len(bledy)) + "): " + ", ".join(bledy))
    return bledy


def podsumowanie(db, tryb):
    st = dict(db.execute("SELECT status, COUNT(*) FROM leady GROUP BY status").fetchall())
    czeka = db.execute("SELECT COUNT(*) FROM leady WHERE status IN ('nowy','w_sekwencji') AND pkd_ok IS NULL").fetchone()[0]
    s = dict(licz, tryb=tryb, leady_wg_statusu=st, czeka_na_korekte_branzy=czeka, stop=bool(flaga(db, "stop")),
             domeny_w_pauzie=db.execute("SELECT COUNT(*) FROM domeny WHERE pauza_do>=?", (teraz().date().isoformat(),)).fetchone()[0])
    txt = json.dumps(s, ensure_ascii=False, indent=1)
    log(txt)
    p = os.environ.get("GITHUB_STEP_SUMMARY")
    if p:
        with open(p, "a", encoding="utf-8") as f:
            f.write("## Wysyłka\n```\n" + txt + "\n```\n")


def wczytaj_konta():
    """KONTA_JSON bez haseł + jedno wspólne hasło z sekretu KONTA_HASLO; konto może mieć własne "haslo"."""
    konta = json.loads(os.environ.get("KONTA_JSON") or "[]")
    wspolne = os.environ.get("KONTA_HASLO", "").strip()     # bez spacji/nowej linii z wklejenia
    for k in konta:
        if not k.get("haslo") and wspolne:
            k["haslo"] = wspolne
    return konta


def main(smtp_factory=None, imap_factory=None, sleep=time.sleep, now=None):
    if now:
        _zegar[0] = now
    for k in licz:
        licz[k] = 0
    tryb = os.environ.get("TRYB", "sucho")
    if tryb not in ("sucho", "test", "produkcja"):
        sys.exit("Nieznany TRYB")
    konta = wczytaj_konta()
    if any(zakazana(a) for k in konta for a in [k.get("login")] + list(k.get("nadawcy") or [])):
        sys.exit("KONTA_JSON zawiera konto albo alias w domenie stykcompany.pl – z tej domeny nie wysyłamy cold maili. Usuń je z sekretu.")
    if not (smtp_factory and imap_factory):
        brak = [nr for nr, k in enumerate(konta, 1) if not (k.get("smtp_host") or SMTP_HOST) or not (k.get("imap_host") or IMAP_HOST)]
        if brak:
            sys.exit(f"Brak serwera poczty dla kont nr {brak}: ustaw zmienne SMTP_HOST/IMAP_HOST albo smtp_host/imap_host w KONTA_JSON")
    sekw = json.load(open(os.environ.get("SEKWENCJE", os.path.join(TU, "sekwencje.json")), encoding="utf-8"))
    if tryb == "produkcja" and os.environ.get("WYSYLKA_WLACZONA") != "tak":
        log("Produkcja wyłączona (WYSYLKA_WLACZONA != tak) – przebieg na sucho")
        tryb = "sucho"
    if tryb in ("produkcja", "test"):
        if not konta:
            sys.exit("Brak sekretu KONTA_JSON")
        if any(not k.get("haslo") for k in konta):
            sys.exit("Brak hasła: ustaw sekret KONTA_HASLO albo pole haslo w KONTA_JSON")
        if "[" in stopka() or "UZUPEŁNI" in stopka().upper():          # stopka opcjonalna (decyzja Mateusza 14.12), ale bez placeholderów
            sys.exit("Stopka z niewypełnionym polem [..] – nie wysyłam")
    db = baza(tryb, os.environ.get("PIERWSZY_START") == "tak")
    kk = Konta(konta, smtp_factory, imap_factory, ksiega=(tryb == "produkcja"))
    if tryb == "test":
        bledy = tryb_test(konta, sekw, kk)
        kk.zamknij()
        podsumowanie(db, tryb)
        return 1 if bledy else 0
    if os.environ.get("WZNOW") == "tak":
        flaga(db, "stop", usun=True)
        db.commit()
        log("Flaga STOP zdjęta ręcznie")
    importuj(db)
    try:
        diagnoza_importu(db)
    except Exception as e:                                # diagnoza nigdy nie zatrzymuje wysyłki
        log("Diagnoza importu: błąd", type(e).__name__)
    zle = set()
    if konta:
        zle = czytaj_skrzynki(db, konta, imap_factory)
        if tryb == "produkcja":
            uzgodnij_z_ksiega(db, konta, imap_factory, zle)
    stop = pilnuj_progow(db)
    t = teraz()
    kod = 0
    if stop:
        log("STOP: wysyłka wstrzymana (odbicia ponad próg w 7 dniach) – wznowi się sama, gdy odsetek spadnie.")
        kod = 2
    elif not dzien_wysylki(db, konta, t.date()) or not (OKNO[0] <= t.hour < OKNO[1]):
        log("Poza oknem wysyłki – tylko import i skrzynki")
        if tryb == "produkcja" and dzien_wysylki(db, konta, t.date()) and t.hour < OKNO[0]:
            open(os.path.join(STAN, "DALEJ"), "w").close()        # przed oknem: workflow poczeka do jego początku i odpali wysyłkę
    else:
        reszta = wysylaj(db, konta, sekw, kk, t.date(), zle, tryb, sleep=sleep)
        if tryb == "produkcja" and reszta:
            open(os.path.join(STAN, "DALEJ"), "w").close()        # workflow od razu kolejkuje następny przebieg
    kk.zamknij()
    podsumowanie(db, tryb)
    if tryb == "produkcja":
        db.commit()
        if db.execute("PRAGMA integrity_check").fetchone()[0] == "ok":
            flaga(db, "seq", str(int(flaga(db, "seq") or 0) + 1))
            db.commit()
            with open(os.path.join(STAN, "seq.txt"), "w") as f:
                f.write(flaga(db, "seq"))
            open(os.path.join(STAN, "ZAPISZ"), "w").close()       # workflow zapisze stan tylko z tym znacznikiem
    db.close()
    return kod


if __name__ == "__main__":
    sys.exit(main())
