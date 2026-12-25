"""Testy wysyłki na atrapie: prawdziwy serwer SMTP (aiosmtpd, lokalnie) + udawane skrzynki IMAP (INBOX, Junk, księga).
Uruchom: python -m pytest -q test_wysylka.py"""
import csv, datetime as dt, email, importlib, json, os, shutil, smtplib, socket, ssl, sqlite3, sys
from collections import Counter
from email import policy
from email.message import EmailMessage
from zoneinfo import ZoneInfo
import pytest
from aiosmtpd.controller import Controller

PL = ZoneInfo("Europe/Warsaw")
TU = os.path.dirname(os.path.abspath(__file__))
POLA = ["email", "imie", "firma", "branza", "miasto", "www", "sytuacja", "obserwacja", "zrodlo_adresu", "data_pozyskania",
        "weryfikacja", "klasa", "telefon", "wojewodztwo", "pkd", "nip", "pkd_glowny"]


class Zbieracz:
    def __init__(self):
        self.maile = []

    async def handle_RCPT(self, server, session, envelope, address, rcpt_options):
        if address.startswith("martwy"):
            return "550 5.1.1 User unknown"
        if address.startswith("chwilowy"):
            return "450 4.2.0 Try later"
        envelope.rcpt_tos.append(address)
        return "250 OK"

    async def handle_DATA(self, server, session, envelope):
        self.maile.append(email.message_from_bytes(envelope.content, policy=policy.default))
        return "250 OK"


class Skrzynki:
    """Udawany serwer IMAP: konto -> folder -> lista surowych wiadomości."""
    def __init__(self, dovecot=False):
        self.f = {}
        self.awaria = set()
        self.dovecot = dovecot

    def __call__(self, konto):
        if konto["login"] in self.awaria:
            raise OSError("IMAP niedostępny")
        return (FakeDovecot if self.dovecot else FakeIMAP)(self, konto["login"])


class FakeIMAP:
    def __init__(self, s, k):
        self.s, self.k, self.sel = s, k, None
        self.s.f.setdefault(k, {"INBOX": [], "Junk": []})

    def namespace(self):
        return "OK", [b'(("" "/")) NIL NIL']

    def list(self):
        return "OK", [f'(\\HasNoChildren) "/" "{n}"'.encode() for n in self.s.f[self.k]]

    def create(self, n):
        self.s.f[self.k].setdefault(n.strip('"'), [])
        return "OK", [b""]

    def select(self, n, readonly=False):
        n = n.strip('"')
        if n not in self.s.f[self.k]:
            return "NO", [b""]
        self.sel = n
        return "OK", [str(len(self.s.f[self.k][n])).encode()]

    def response(self, n):
        return n, [b"7"]

    def uid(self, cmd, *a):
        msgs = self.s.f[self.k][self.sel]
        if cmd == "SEARCH":
            q = a[1]
            od = int(q.split()[1].split(":")[0]) if q.startswith("UID") else 1
            return "OK", [" ".join(str(i + 1) for i in range(len(msgs)) if i + 1 >= od).encode()]
        return "OK", [(b"x", msgs[int(u) - 1]) for u in a[0].split(",")]

    def append(self, folder, flags, t, raw):
        folder = folder.strip('"')
        if folder not in self.s.f[self.k]:
            return "NO", [b"[TRYCREATE] Mailbox doesn't exist"]
        self.s.f[self.k][folder].append(raw)
        return "OK", [b""]

    def logout(self):
        pass


class FakeDovecot(FakeIMAP):
    """Dovecot jak na Hostido/domena.pl: przestrzeń „INBOX.” z separatorem „.”, spam w INBOX.spam, nazwy bez cudzysłowów."""
    def __init__(self, s, k):
        self.s, self.k, self.sel = s, k, None
        self.s.f.setdefault(k, {"INBOX": [], "INBOX.spam": [], "INBOX.Sent": [], "INBOX.Drafts": []})

    def namespace(self):
        return "OK", [b'(("INBOX." ".")) NIL NIL']

    def list(self):
        fl = {"INBOX.spam": "\\Junk ", "INBOX.Sent": "\\Sent "}
        return "OK", [f'({fl.get(n, "")}\\HasNoChildren) "." {n}'.encode() for n in self.s.f[self.k]]

    def create(self, n):
        n = n.strip('"')
        if not n.startswith("INBOX."):                 # poza przestrzenią „INBOX.” Dovecot odmawia
            return "NO", [b"[CANNOT] Invalid mailbox name"]
        return super().create(n)


def wolny_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Zegar:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t

    def spij(self, s):
        self.t += dt.timedelta(seconds=s)


def zapisz_leady(katalog, nazwa, wiersze):
    with open(os.path.join(katalog, nazwa), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, POLA)
        w.writeheader()
        for r in wiersze:
            w.writerow(dict({"weryfikacja": "nie_sprawdzono", "miasto": "olsztyn", "branza": "detailing / oklejanie",
                             "pkd_glowny": "4520Z"}, **r))


KONTA = [{"login": "kontakt@getstykcompany.pl", "haslo": "x", "nadawcy": ["kontakt@getstykcompany.pl", "biuro@getstykcompany.pl",
                                                                           "kontakt@trystykcompany.pl"]},
         {"login": "kontakt@gostykcompany.pl", "haslo": "x", "nadawcy": ["kontakt@gostykcompany.pl"]}]


@pytest.fixture
def S(tmp_path, monkeypatch):
    zb = Zbieracz()
    port = wolny_port()
    c = Controller(zb, hostname="127.0.0.1", port=port)
    c.start()
    wej = tmp_path / "wejscie"
    wej.mkdir()
    env = dict(STAN=str(tmp_path / "stan"), WEJSCIE=str(wej), KONTA_JSON=json.dumps(KONTA), TRYB="produkcja", WYSYLKA_WLACZONA="tak",
               PIERWSZY_START="tak", STOPKA="Mateusz Lech\\nStykCompany\\nAdministrator: Styk Company, ul. Testowa 1, NIP 0000000000",
               SEKWENCJE=os.path.join(TU, "sekwencje.json"))
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    sys.path.insert(0, TU)
    import wysylka
    importlib.reload(wysylka)

    class Ctx:
        pass
    x = Ctx()
    x.w, x.zb, x.wej, x.stan, x.imap = wysylka, zb, str(wej), str(tmp_path / "stan"), Skrzynki()
    x.smtp = lambda konto: smtplib.SMTP("127.0.0.1", port)

    def run(d, h=10, m=0, **kw):
        z = Zegar(dt.datetime(d.year, d.month, d.day, h, m, tzinfo=PL))
        return wysylka.main(smtp_factory=kw.get("smtp", x.smtp), imap_factory=x.imap, sleep=z.spij, now=z)
    x.run = run

    def dzien(d):
        for h in range(7, 17):
            for m in (7, 37):
                run(d, h, m)
    x.dzien = dzien
    x.db = lambda: sqlite3.connect(os.path.join(x.stan, "wysylka.db"))
    yield x
    c.stop()


def nastepny_roboczy(w, d):
    d += dt.timedelta(days=1)
    while not w.roboczy(d):
        d += dt.timedelta(days=1)
    return d


PON = dt.date(2026, 12, 14)


def test_sekwencja_watki_odstepy_i_limit_na_domene(S):
    zapisz_leady(S.wej, "111__leady.csv", [{"email": f"firma{i}@example.pl", "firma": f"AUTO DETAILING NOWAK {i} SP. Z O.O."} for i in range(40)]
                 + [{"email": "inna@example.pl", "firma": "Y", "branza": "gastronomia"}])
    S.dzien(PON)
    per_dom = Counter(m["From"].addresses[0].domain for m in S.zb.maile)
    # dzień 1 rampy: 5 maili na DOMENĘ (getstykcompany ma 2 aliasy, a i tak max 5)
    assert per_dom == {"getstykcompany.pl": 5, "trystykcompany.pl": 5, "gostykcompany.pl": 5}, per_dom
    m1 = S.zb.maile[0].get_content().replace("\r\n", "\n")
    assert "Olsztyn" in m1 and "Auto Detailing Nowak" in m1 and "SP. Z O.O." not in m1 and "{{" not in m1 and "\n-- \n" in m1
    assert S.db().execute("SELECT COUNT(*) FROM leady WHERE email='inna@example.pl'").fetchone()[0] == 0
    d = PON
    for _ in range(14):
        d = nastepny_roboczy(S.w, d)
        S.dzien(d)
    db = S.db()
    for (em,) in db.execute("SELECT email FROM leady WHERE status='zakonczony'").fetchall()[:5]:
        ms = sorted((m for m in S.zb.maile if m["To"] == em), key=lambda m: email.utils.parsedate_to_datetime(m["Date"]))
        assert len(ms) == 3
        assert len({m["From"] for m in ms}) == 1
        assert ms[1]["In-Reply-To"] == ms[0]["Message-ID"] and ms[1]["References"] == ms[0]["Message-ID"]
        assert ms[2]["In-Reply-To"] == ms[1]["Message-ID"]
        assert ms[2]["References"] == ms[0]["Message-ID"] + " " + ms[1]["Message-ID"]
        assert ms[1]["Subject"] == ms[2]["Subject"] == "Re: " + ms[0]["Subject"]
        dni = [email.utils.parsedate_to_datetime(m["Date"]).date() for m in ms]
        assert S.w.robocze_miedzy(dni[0], dni[1]) == 3 and S.w.robocze_miedzy(dni[1], dni[2]) == 4, dni
    # rampa rośnie: po 14 dniach wysyłki limit domeny > 5
    assert S.w.limit_domeny(db_row(S), "gostykcompany.pl", d) >= 10
    # nigdy więcej niż 3 maile na adres; po świętach nic nie poszło 24–26.12
    assert max(Counter(m["To"] for m in S.zb.maile).values()) == 3
    assert not [m for m in S.zb.maile if email.utils.parsedate_to_datetime(m["Date"]).date() in
                (dt.date(2026, 12, 24), dt.date(2026, 12, 25), dt.date(2026, 12, 26))]


def db_row(S):
    db = S.db()
    db.row_factory = sqlite3.Row
    return db


def test_przepustowosc_1470_dziennie(S, monkeypatch):
    """42 rozgrzane domeny, 8 kont: w stanie ustalonym ok. 1 470 maili/dzień mimo odstępów między mailami."""
    konta = [{"login": f"k{a}@d{a * 6}.pl", "haslo": "x", "nadawcy": [f"kontakt@d{a * 6 + j}.pl" for j in range(6 if a < 7 else 0)]}
             for a in range(7)]
    monkeypatch.setenv("KONTA_JSON", json.dumps(konta))

    class Szybki:
        n = Counter()

        def sendmail(self, od, do, raw):
            m = email.message_from_bytes(raw)
            Szybki.n[email.utils.parsedate_to_datetime(m["Date"]).date()] += 1

        def quit(self):
            pass
    zapisz_leady(S.wej, "1__a.csv", [{"email": f"f{i}@ex{i % 97}.pl", "firma": f"Firma {i}"} for i in range(9000)])
    S.run(PON, 7, 7, smtp=lambda k: Szybki())          # utworzenie stanu
    db = S.db()
    for a in range(42):                                   # historia: każda domena wysyłała 35 dni
        for i in range(35):
            db.execute("INSERT INTO wysylki(email,krok,nadawca,konto,kiedy,msgid,wynik) VALUES(?,?,?,?,?,?,?)",
                       ("x@x.pl", 1, f"kontakt@d{a}.pl", "k", f"2026-10-{1 + i % 28:02d}T09:00:00+01:00", f"<h{a}-{i}@x>", "ok"))
    db.commit()
    d = PON
    for _ in range(9):
        for h in range(7, 17):
            for m in (7, 37):
                S.run(d, h, m, smtp=lambda k: Szybki())
        d = nastepny_roboczy(S.w, d)
    dni = sorted(Szybki.n)
    assert Szybki.n[dni[0]] == 500                         # dzień 1: same maile 1
    assert min(Szybki.n[x] for x in dni[-2:]) >= 1400, Szybki.n


def test_odpowiedzi_odbicia_wypisania(S):
    zapisz_leady(S.wej, "2__b.csv", [{"email": f"firma{i}@example.pl", "firma": f"Firma {i}"} for i in range(15)]
                 + [{"email": "martwy@example.pl", "firma": "Martwa"}])
    S.dzien(PON)
    wys = {m["To"]: m for m in S.zb.maile}
    konto1 = set(KONTA[0]["nadawcy"])
    a, b, c, e, f = [m["To"] for m in S.zb.maile if m["From"].addresses[0].addr_spec in konto1][:5]
    K = "kontakt@getstykcompany.pl"

    def odp(od, tekst, **h):
        m = EmailMessage()
        m["From"] = od
        m["To"] = wys[od]["From"]
        m["Subject"] = h.pop("Subject", "Re: " + wys[od]["Subject"])
        m["In-Reply-To"] = wys[od]["Message-ID"]
        for k, v in h.items():
            m[k.replace("_", "-")] = v
        m.set_content(tekst)
        return m.as_bytes()

    def dsn(adr, action, status):
        return ("From: MAILER-DAEMON@mx.ovh.net\nTo: kontakt@getstykcompany.pl\nSubject: Undelivered Mail Returned to Sender\n"
                "MIME-Version: 1.0\nContent-Type: multipart/report; report-type=delivery-status; boundary=\"B\"\n\n"
                "--B\nContent-Type: text/plain\n\nDelivery report\n\n--B\nContent-Type: message/delivery-status\n\n"
                "Reporting-MTA: dns; mx.ovh.net\n\n"
                f"Final-Recipient: rfc822; {adr}\nAction: {action}\nStatus: {status}\n\n--B--\n").encode()

    S.imap.f.setdefault(K, {"INBOX": [], "Junk": []})
    S.imap.f[K]["INBOX"] += [
        odp(a, "Dzień dobry,\nproszę przesłać szkic.\n\nW dniu 14.12 ktoś napisał:\n> nie widzę Państwa strony"),
        odp(b, "Dzień dobry,\nnie jesteśmy zainteresowani.\n> cytat"),
        odp(c, "Nie ma mnie w biurze do 2.01.", Auto_Submitted="auto-replied"),
        dsn(e, "delayed", "4.4.7"),
    ]
    S.imap.f[K]["Junk"] += [dsn(f, "failed", "5.1.1")]
    d = PON
    for _ in range(12):
        d = nastepny_roboczy(S.w, d)
        S.dzien(d)
    st = dict(S.db().execute("SELECT email, status FROM leady").fetchall())
    assert st[a] == "odpowiedz" and st[b] == "wypisany" and st[f] == "odbicie" and st["martwy@example.pl"] == "odbicie"
    assert st[c] == "zakonczony" and st[e] == "zakonczony"      # autoodpowiedź i opóźnienie nie zatrzymują sekwencji
    ile = Counter(m["To"] for m in S.zb.maile)
    assert ile[a] == ile[b] == ile[f] == 1 and ile["martwy@example.pl"] == 0 and ile[c] == 3
    assert S.db().execute("SELECT COUNT(*) FROM wypisani WHERE email=?", (b,)).fetchone()[0] == 1


def test_cofniety_stan_nie_wysyla_drugi_raz(S):
    zapisz_leady(S.wej, "3__c.csv", [{"email": f"firma{i}@example.pl", "firma": f"Firma {i}"} for i in range(30)])
    S.run(PON, 7)                                          # stan powstaje, poza oknem
    kopia = os.path.join(os.path.dirname(S.stan), "kopia.db")
    shutil.copy(os.path.join(S.stan, "wysylka.db"), kopia)
    S.dzien(PON)
    przed = len(S.zb.maile)
    assert przed == 15
    shutil.copy(kopia, os.path.join(S.stan, "wysylka.db"))   # cache cofnął stan do porannego
    S.dzien(nastepny_roboczy(S.w, PON))
    ile = Counter(m["To"] for m in S.zb.maile if "In-Reply-To" not in m)
    assert max(ile.values()) == 1, "drugi mail 1 do tej samej firmy po cofnięciu stanu"


def test_sucho_nie_rusza_stanu_ani_rampy(S, monkeypatch):
    zapisz_leady(S.wej, "4__d.csv", [{"email": f"firma{i}@example.pl", "firma": f"Firma {i}"} for i in range(30)])
    S.run(PON, 7)
    plik = os.path.join(S.stan, "wysylka.db")
    przed = open(plik, "rb").read()
    monkeypatch.setenv("TRYB", "sucho")
    d = PON
    for _ in range(30):
        S.run(d, 10)
        d = nastepny_roboczy(S.w, d)
    assert open(plik, "rb").read() == przed and S.zb.maile == []
    monkeypatch.setenv("TRYB", "produkcja")
    S.dzien(d)
    assert max(Counter(m["From"].addresses[0].domain for m in S.zb.maile).values()) == 5   # rampa od zera


def test_bezpieczniki(S, monkeypatch):
    zapisz_leady(S.wej, "5__e.csv", [{"email": "firma1@example.pl", "firma": "Firma"}])
    monkeypatch.setenv("PIERWSZY_START", "nie")
    with pytest.raises(SystemExit):                                   # brak stanu
        S.run(PON)
    monkeypatch.setenv("PIERWSZY_START", "tak")
    monkeypatch.setenv("STOPKA", "Administrator danych: [PEŁNA NAZWA FIRMY – DO UZUPEŁNIENIA]")
    with pytest.raises(SystemExit):                                   # stopka z placeholderem
        S.run(PON)
    monkeypatch.setenv("STOPKA", "Styk Company, NIP 1")
    monkeypatch.setenv("WYSYLKA_WLACZONA", "nie")                      # wyłącznik = sucho
    assert S.run(PON) == 0 and S.zb.maile == [] and not os.path.exists(os.path.join(S.stan, "wysylka.db"))


def test_awaria_imap_wstrzymuje_konto(S):
    zapisz_leady(S.wej, "6__f.csv", [{"email": f"firma{i}@example.pl", "firma": f"Firma {i}"} for i in range(30)])
    S.dzien(PON)                                           # 15 maili 1 (5 na domenę), zostaje 15 nowych leadów
    przed = len(S.zb.maile)
    S.imap.awaria.add("kontakt@getstykcompany.pl")
    S.dzien(S.w.plus_robocze(PON, 3))                      # dzień FU1, konto 1 bez IMAP
    nowe = S.zb.maile[przed:]
    # konto bez skrzynki/księgi nie wysyła; zdrowe konto wysyła należne FU1, ale nikt nie wysyła nowych maili 1
    assert {m["From"].addresses[0].domain for m in nowe} == {"gostykcompany.pl"}
    assert len(nowe) == 5 and all("In-Reply-To" in m for m in nowe)


def test_cofniety_stan_i_awaria_imap_bez_drugiego_maila_1(S):
    """Stan cofnięty (np. utracony przebieg) + niedostępna księga jednego konta: inne konto nie może wysłać tej firmie drugiego maila 1."""
    zapisz_leady(S.wej, "3__c.csv", [{"email": f"firma{i}@example.pl", "firma": f"Firma {i}"} for i in range(30)])
    S.run(PON, 7)
    kopia = os.path.join(os.path.dirname(S.stan), "kopia.db")
    shutil.copy(os.path.join(S.stan, "wysylka.db"), kopia)
    S.dzien(PON)
    shutil.copy(kopia, os.path.join(S.stan, "wysylka.db"))   # stan cofnięty do porannego
    S.imap.awaria.add("kontakt@getstykcompany.pl")           # a księga konta 1 akurat nieczytelna
    S.dzien(nastepny_roboczy(S.w, PON))
    ile = Counter(m["To"] for m in S.zb.maile if "In-Reply-To" not in m)
    assert max(ile.values()) == 1, ile.most_common(3)
    S.imap.awaria.clear()                                    # po powrocie skrzynki: uzgodnienie z księgą i dalej bez duplikatów
    S.dzien(nastepny_roboczy(S.w, nastepny_roboczy(S.w, PON)))
    ile = Counter(m["To"] for m in S.zb.maile if "In-Reply-To" not in m)
    assert max(ile.values()) == 1 and len(ile) > 15, ile.most_common(3)


def test_domena_stykcompany_nigdy_nie_wysyla(S, monkeypatch):
    w = S.w
    assert w.zakazana("kontakt@stykcompany.pl") and w.zakazana("Biuro@StykCompany.PL") and w.zakazana("a@mail.stykcompany.pl")
    assert w.zakazana("Mateusz <m@stykcompany.pl>")
    assert not w.zakazana("kontakt@getstykcompany.pl") and not w.zakazana("kontakt@stykcompany.pl.example.com")
    zapisz_leady(S.wej, "8__h.csv", [{"email": f"firma{i}@example.pl", "firma": f"Firma {i}"} for i in range(10)])
    zle_konta = [KONTA[1], {"login": "kontakt@getstykcompany.pl", "haslo": "x", "nadawcy": ["kontakt@getstykcompany.pl",
                                                                                          "kontakt@StykCompany.pl"]}]
    monkeypatch.setenv("KONTA_JSON", json.dumps(zle_konta))
    for tryb in ("produkcja", "test", "sucho"):
        monkeypatch.setenv("TRYB", tryb)
        monkeypatch.setenv("TEST_ODBIORCA", "test@example.pl")
        with pytest.raises(SystemExit):
            S.run(PON)
    monkeypatch.setenv("KONTA_JSON", json.dumps([{"login": "kontakt@stykcompany.pl", "haslo": "x", "nadawcy": ["kontakt@gostykcompany.pl"]}]))
    with pytest.raises(SystemExit):                       # login w domenie firmowej też zakazany
        S.run(PON)
    assert S.zb.maile == []
    # bezpiecznik w samym SMTP: nawet z pominięciem kontroli w main() nic nie wyjdzie z domeny firmowej
    kk = w.Konta([{"login": "kontakt@gostykcompany.pl", "haslo": "x", "nadawcy": []}], smtp_factory=S.smtp, ksiega=False)
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = "Mateusz <kontakt@stykcompany.pl>", "firma1@example.pl", "x"
    m.set_content("x")
    with pytest.raises(RuntimeError):
        kk.wyslij("kontakt@gostykcompany.pl", m)
    assert S.zb.maile == []


def test_wypis_przez_list_unsubscribe_nawet_oznaczony_jako_automatyczny(S):
    zapisz_leady(S.wej, "9__i.csv", [{"email": f"firma{i}@example.pl", "firma": f"Firma {i}"} for i in range(15)])
    S.dzien(PON)
    m1 = S.zb.maile[0]
    assert m1["List-Unsubscribe"] == f"<mailto:{m1['From'].addresses[0].addr_spec}?subject=wypisz>"
    cel, login = m1["To"], ("kontakt@gostykcompany.pl" if m1["From"].addresses[0].domain == "gostykcompany.pl"
                            else "kontakt@getstykcompany.pl")
    u = EmailMessage()
    u["From"], u["To"], u["Subject"], u["Auto-Submitted"] = cel, m1["From"].addresses[0].addr_spec, "wypisz", "auto-generated"
    u.set_content("This message was automatically generated by Gmail.")
    S.imap.f.setdefault(login, {"INBOX": [], "Junk": []})["INBOX"].append(u.as_bytes())
    d = PON
    for _ in range(10):
        d = nastepny_roboczy(S.w, d)
        S.dzien(d)
    db = S.db()
    assert db.execute("SELECT status FROM leady WHERE email=?", (cel,)).fetchone()[0] == "wypisany"
    assert db.execute("SELECT COUNT(*) FROM wypisani WHERE email=?", (cel,)).fetchone()[0] == 1
    assert Counter(m["To"] for m in S.zb.maile)[cel] == 1


def test_stop_i_wznow(S, monkeypatch):
    zapisz_leady(S.wej, "7__g.csv", [{"email": f"firma{i}@example.pl", "firma": f"Firma {i}"} for i in range(30)])
    S.run(PON, 7)
    db = S.db()
    def historia(ile, odbic):
        db.execute("DELETE FROM wysylki WHERE nadawca='kontakt@zzz.pl'")
        for i in range(ile):
            db.execute("INSERT INTO wysylki(email,krok,nadawca,konto,kiedy,msgid,wynik) VALUES(?,?,?,?,?,?,?)",
                       (f"a{i}@x.pl", 1, "kontakt@zzz.pl", "k", "2026-12-14T07:00:00+01:00", f"<m{i}@x>", "odbicie" if i < odbic else "ok"))
        db.commit()
    historia(120, 5)                                  # 4% przy 120 wysyłkach: za mała próba, wysyłka idzie dalej
    assert S.run(PON, 10) == 0 and S.zb.maile
    S.zb.maile.clear()
    historia(250, 20)                                 # 8% przy 250: wstrzymanie
    assert S.run(PON, 10, 20) == 2 and S.zb.maile == []
    historia(250, 5)                                  # odsetek spadł: wznawia się samo, bez WZNOW
    assert S.run(PON, 10, 40) == 0 and S.zb.maile


def test_swieta():
    sys.path.insert(0, TU)
    import wysylka as w
    assert w.wielkanoc(2027) == dt.date(2027, 3, 28) and w.wielkanoc(2026) == dt.date(2026, 4, 5)
    assert not w.roboczy(dt.date(2026, 12, 24)) and not w.roboczy(dt.date(2027, 3, 29)) and w.roboczy(dt.date(2026, 12, 23))
    assert w.roboczy(dt.date(2027, 1, 9)) and not w.roboczy(dt.date(2027, 1, 10))        # sobota tak, niedziela nie
    assert w.plus_robocze(dt.date(2027, 1, 8), 3) == dt.date(2027, 1, 12)               # pt + 3 (sob, pon, wt)
    assert w.LIMIT_DOMENA * 42 >= 1500


def test_bez_stopki_wysyla_bez_podpisu(S, monkeypatch):
    monkeypatch.setenv("STOPKA", "")                                   # stopka opcjonalna (decyzja 14.12)
    zapisz_leady(S.wej, "9__s.csv", [{"email": "firma1@example.pl", "firma": "Firma"}])
    S.dzien(PON)
    assert S.zb.maile
    tresc = S.zb.maile[0].get_body(("plain",)).get_content()
    assert "\n-- \n" not in tresc and "demo" in tresc


# ---------------- Dovecot (Hostido / domena.pl) i serwer per konto ----------------
def test_foldery_z_list_dovecota(S):
    class L:
        def namespace(self):
            return "OK", [b'(("INBOX." ".")) NIL NIL']

        def list(self):
            return "OK", [b'(\\HasChildren \\Noselect) "." INBOX.Archiwum', b'(\\HasNoChildren) "." INBOX',
                          b'(\\HasNoChildren \\Junk) "." INBOX.spam', b'(\\HasNoChildren \\Sent) "." INBOX.Sent',
                          b'(\\HasNoChildren) "." "INBOX.Elementy usuni&ARk-te"']
    assert S.w.foldery(L()) == (["INBOX", "INBOX.spam"], "INBOX.Cold-wyslane")
    class Z(L):
        def namespace(self):
            return "OK", [b'(("" "/")) NIL NIL']

        def list(self):
            return "OK", [b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasNoChildren) "/" "Junk"', b'(\\HasNoChildren) "/" "Cold-wyslane"']
    assert S.w.foldery(Z()) == (["INBOX", "Junk"], "Cold-wyslane")


def test_dovecot_ksiega_spam_i_cofniety_stan(S):
    S.imap.dovecot = True
    zapisz_leady(S.wej, "10__dv.csv", [{"email": f"firma{i}@example.pl", "firma": f"Firma {i}"} for i in range(30)])
    S.run(PON, 7)
    kopia = os.path.join(os.path.dirname(S.stan), "kopia.db")
    shutil.copy(os.path.join(S.stan, "wysylka.db"), kopia)
    S.dzien(PON)
    assert len(S.zb.maile) == 15
    K = "kontakt@getstykcompany.pl"
    assert "Cold-wyslane" not in S.imap.f[K] and len(S.imap.f[K]["INBOX.Cold-wyslane"]) == 10   # 2 domeny tego konta x 5
    m = next(m for m in S.zb.maile if m["From"].addresses[0].addr_spec in KONTA[0]["nadawcy"])
    r = EmailMessage()
    r["From"], r["To"], r["Subject"], r["In-Reply-To"] = m["To"], m["From"], "Re: " + m["Subject"], m["Message-ID"]
    r.set_content("Dzień dobry, proszę o demo.")
    S.imap.f[K]["INBOX.spam"].append(r.as_bytes())        # odpowiedź wpadła do spamu Dovecota
    shutil.copy(kopia, os.path.join(S.stan, "wysylka.db"))  # stan cofnięty: księga w INBOX.Cold-wyslane musi to uratować
    d = PON
    for _ in range(8):
        d = nastepny_roboczy(S.w, d)
        S.dzien(d)
    ile = Counter(x["To"] for x in S.zb.maile if "In-Reply-To" not in x)
    assert max(ile.values()) == 1, "drugi mail 1 mimo księgi w INBOX.Cold-wyslane"
    assert Counter(x["To"] for x in S.zb.maile)[m["To"]] == 1, "odpowiedź ze spamu nie zatrzymała sekwencji"


def test_serwer_per_konto_i_brak_serwera(S, monkeypatch):
    konta = [{"login": "kontakt@getstykcompany.pl", "haslo": "x", "nadawcy": ["kontakt@getstykcompany.pl"]},
             {"login": "kontakt@trystykcompany.pl", "haslo": "x", "nadawcy": ["kontakt@trystykcompany.pl"],
              "imap_host": "imap.domena.test", "smtp_host": "smtp.domena.test", "smtp_port": 587}]
    monkeypatch.setenv("KONTA_JSON", json.dumps(konta))
    with pytest.raises(SystemExit):                       # pierwsze konto bez serwera i bez SMTP_HOST/IMAP_HOST
        S.w.main(now=lambda: dt.datetime(2026, 12, 14, 7, tzinfo=PL))
    monkeypatch.setattr(S.w, "SMTP_HOST", "smtp.hostido.test")
    monkeypatch.setattr(S.w, "IMAP_HOST", "imap.hostido.test")
    hosty = []

    class Stop(Exception):
        pass

    def imap(host, port, **kw):
        hosty.append(("imap", host, port)); raise Stop

    def smtp(host, port, **kw):
        hosty.append(("smtp", host, port)); raise Stop
    monkeypatch.setattr(S.w.imaplib, "IMAP4_SSL", imap)
    monkeypatch.setattr(S.w.smtplib, "SMTP_SSL", smtp)
    monkeypatch.setattr(S.w.smtplib, "SMTP", smtp)            # port 587 = STARTTLS
    for k in konta:
        with pytest.raises(Stop):
            S.w.polacz_imap(k, None)
    kk = S.w.Konta(konta)
    for k in konta:
        with pytest.raises(Stop):
            kk._smtp(k["login"])
    assert hosty == [("imap", "imap.hostido.test", 993), ("imap", "imap.domena.test", 993),
                     ("smtp", "smtp.hostido.test", 465), ("smtp", "smtp.domena.test", 587)]


def test_wspolne_haslo_z_konta_haslo(S, monkeypatch):
    konta = [{"login": "kontakt@gostykcompany.pl", "nadawcy": ["kontakt@gostykcompany.pl"]},
             {"login": "kontakt@trystykcompany.pl", "haslo": "wlasne", "nadawcy": ["kontakt@trystykcompany.pl"]}]
    monkeypatch.setenv("KONTA_JSON", json.dumps(konta))
    monkeypatch.delenv("KONTA_HASLO", raising=False)
    monkeypatch.setenv("TRYB", "test")
    monkeypatch.setattr(S.w, "SMTP_HOST", "smtp.dpoczta.test")
    monkeypatch.setattr(S.w, "IMAP_HOST", "imap.dpoczta.test")
    with pytest.raises(SystemExit, match="KONTA_HASLO"):
        S.w.main(now=lambda: dt.datetime(2026, 12, 14, 7, tzinfo=PL))
    monkeypatch.setenv("KONTA_HASLO", "wspolne")
    assert [k["haslo"] for k in S.w.wczytaj_konta()] == ["wspolne", "wlasne"]


def test_tryb_test_zle_konto_nie_zatrzymuje_reszty(S, monkeypatch):
    monkeypatch.setenv("TRYB", "test")
    monkeypatch.setenv("TEST_ODBIORCA", "test@example.pl")
    monkeypatch.setenv("KONTA_HASLO", "  wspolne\n")
    assert S.w.wczytaj_konta()[0]["haslo"] == "x"           # własne hasło konta ma pierwszeństwo

    def smtp(konto):
        if konto == "kontakt@getstykcompany.pl":
            raise smtplib.SMTPAuthenticationError(535, b"auth failed")
        return S.smtp(konto)
    assert S.run(PON, smtp=smtp) == 1                       # błąd jednego konta = przebieg czerwony
    assert len(S.zb.maile) == 3                             # drugie konto i tak wysłało mail 1, FU1, FU2
    monkeypatch.setenv("KONTA_JSON", json.dumps([{"login": "a@b.pl", "nadawcy": ["a@b.pl"]}]))
    assert S.w.wczytaj_konta()[0]["haslo"] == "wspolne"     # spacje i enter z wklejonego sekretu obcięte


def test_smtp_465_bez_ssl_przechodzi_na_starttls_587(S, monkeypatch):
    proby = []

    def ssl_zle(host, port, **kw):
        proby.append(("ssl", host, port))
        raise ssl.SSLError("WRONG_VERSION_NUMBER")

    class Zwykly:
        def __init__(self, host, port, **kw):
            proby.append(("plain", host, port))

        def starttls(self, **kw):
            proby.append(("starttls",))
    monkeypatch.setattr(S.w.smtplib, "SMTP_SSL", ssl_zle)
    monkeypatch.setattr(S.w.smtplib, "SMTP", Zwykly)
    S.w.polacz_smtp("smtp.dpoczta.test", 465, "getstykcompany.pl")
    S.w.polacz_smtp("smtp.dpoczta.test", 587, "getstykcompany.pl")
    assert proby == [("ssl", "smtp.dpoczta.test", 465), ("plain", "smtp.dpoczta.test", 587), ("starttls",),
                     ("plain", "smtp.dpoczta.test", 587), ("starttls",)]


def test_tryb_test_wybrane_domeny_i_jeden_krok(S, monkeypatch):
    monkeypatch.setenv("TRYB", "test")
    monkeypatch.setenv("TEST_ODBIORCA", "test-abc@srv1.mail-tester.com")
    monkeypatch.setenv("TEST_DOMENY", " gostykcompany.pl ,trystykcompany.pl")
    monkeypatch.setenv("TEST_KROKI", "1")
    assert S.run(PON) == 0
    assert sorted(m["from"].addresses[0].domain for m in S.zb.maile) == ["gostykcompany.pl", "trystykcompany.pl"]


def test_podpis_dkim_wlasnym_kluczem(S, monkeypatch):
    dkim = pytest.importorskip("dkim")
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives import serialization
    import base64
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                          serialization.NoEncryption()).decode()
    pub = base64.b64encode(k.public_key().public_bytes(serialization.Encoding.DER,
                                                       serialization.PublicFormat.SubjectPublicKeyInfo)).decode()
    monkeypatch.setenv("DKIM_KLUCZ", pem.replace("\n", "\\n"))        # wklejony jako jedna linia
    monkeypatch.setenv("TRYB", "test")
    monkeypatch.setenv("TEST_ODBIORCA", "test@example.pl")
    monkeypatch.setenv("TEST_DOMENY", "gostykcompany.pl")
    assert S.run(PON) == 0
    assert len(S.zb.maile) == 3
    for m in S.zb.maile:
        raw = m.as_bytes()
        assert b"d=gostykcompany.pl" in raw and b"s=styk" in raw
        assert dkim.verify(raw, dnsfunc=lambda name, timeout=5: ("v=DKIM1; k=rsa; p=" + pub).encode()
                           if name == b"styk._domainkey.gostykcompany.pl." else None)


def test_rozgrzewka_codziennie_potem_pon_sob(S):
    db = S.w.baza("produkcja", True)
    konta = [{"login": "kontakt@gostykcompany.pl", "nadawcy": ["kontakt@gostykcompany.pl"]}]
    nd, swieto, sob = dt.date(2026, 12, 20), dt.date(2026, 12, 25), dt.date(2026, 12, 19)
    assert S.w.dzien_wysylki(db, konta, nd) and S.w.dzien_wysylki(db, konta, swieto)      # rozgrzewka: także niedziela i święto
    for i in range(35):                                                                   # 35 dni realnej wysyłki = rozgrzana
        db.execute("INSERT INTO wysylki(email,krok,nadawca,konto,kiedy,msgid,wynik) VALUES(?,?,?,?,?,?,?)",
                   ("x@x.pl", 1, "kontakt@gostykcompany.pl", "k", (dt.date(2026, 11, 1) + dt.timedelta(days=i)).isoformat() + "T09:00:00+01:00",
                    f"<r{i}@x>", "ok"))
    assert S.w.limit_domeny(db, "gostykcompany.pl", nd) == S.w.LIMIT_DOMENA
    assert S.w.dzien_wysylki(db, konta, sob) and not S.w.dzien_wysylki(db, konta, nd) and not S.w.dzien_wysylki(db, konta, swieto)


def test_ksiega_ponawia_po_zerwanym_imap(monkeypatch):
    sys.path.insert(0, TU)
    import wysylka as w
    polaczenia, zapisy = [], []

    class Im:
        def __init__(self):
            self.nr = len(polaczenia)
            polaczenia.append(self)

        def logout(self):
            pass

    def do_ksiegi(im, msg, krok, sek):
        if im.nr == 0:
            raise w.imaplib.IMAP4.abort("socket error: EOF")
        zapisy.append(im.nr)

    monkeypatch.setattr(w, "polacz_imap", lambda k, f=None: Im())
    monkeypatch.setattr(w, "do_ksiegi", do_ksiegi)
    kk = w.Konta([{"login": "kontakt@gostykcompany.pl", "haslo": "x", "nadawcy": []}])
    kk.zapisz_w_ksiedze("kontakt@gostykcompany.pl", None, 1, "s")
    assert zapisy == [1] and "kontakt@gostykcompany.pl" not in kk.wylaczone


def test_stare_leady_czekaja_na_korekte_branzy(S):
    # leady sprzed 20.12 (bez pkd_glowny) nie dostają maili, dopóki leadgen nie sprawdzi ich branży po NIP
    zapisz_leady(S.wej, "100__leady_stare.csv", [{"email": f"stary{i}@example.pl", "firma": f"Firma {i}", "branza": "sale weselne",
                                                  "pkd_glowny": ""} for i in range(4)])
    S.run(PON, 9)
    assert not S.zb.maile
    db = db_row(S)
    assert db.execute("SELECT COUNT(*) FROM leady WHERE pkd_ok IS NULL").fetchone()[0] == 4
    # korekta: 0 zgodny, 1 inna branża (jeszcze nie pisaliśmy -> zmiana sekwencji), 2 i 3 poza branżami
    with open(os.path.join(S.wej, "200__korekta_1.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerows([["email", "branza", "pkd_glowny"], ["stary0@example.pl", "sale weselne", "5621Z"],
                     ["stary1@example.pl", "kuchnie na wymiar", "3102Z"], ["stary2@example.pl", "", "6920Z"],
                     ["stary3@example.pl", "", ""]])
    S.run(PON, 10)
    db = db_row(S)
    st = {r["email"]: (r["status"], r["sekwencja"], r["pkd_ok"]) for r in db.execute("SELECT * FROM leady")}
    assert st["stary1@example.pl"][1] == "kuchnie-na-wymiar" and st["stary1@example.pl"][2] == 1
    assert st["stary2@example.pl"][0] == st["stary3@example.pl"][0] == "zla_branza"
    do = {m["To"] for m in S.zb.maile}
    assert do <= {"stary0@example.pl", "stary1@example.pl"} and do, do
    m = next((m for m in S.zb.maile if m["To"] == "stary1@example.pl"), None)
    assert m is None or "kuchnie na wymiar" in m.get_content()


def test_korekta_konczy_sekwencje_przy_innej_branzy(S):
    zapisz_leady(S.wej, "100__leady_stare.csv", [{"email": "s@example.pl", "firma": "Firma", "branza": "sale weselne", "pkd_glowny": "5621Z"}])
    S.dzien(PON)
    db = db_row(S)
    assert db.execute("SELECT status FROM leady WHERE email='s@example.pl'").fetchone()[0] == "w_sekwencji"
    with open(os.path.join(S.wej, "200__korekta_1.csv"), "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([["email", "branza", "pkd_glowny"], ["s@example.pl", "schody", "1623Z"]])
    d = PON
    for _ in range(8):
        d = nastepny_roboczy(S.w, d)
        S.dzien(d)
    assert len([m for m in S.zb.maile if m["To"] == "s@example.pl"]) == 1     # bez FU o sali weselnej
    assert db_row(S).execute("SELECT status FROM leady WHERE email='s@example.pl'").fetchone()[0] == "zla_branza"


def test_nazwa_firmy_z_nowa_linia_nie_psuje_tematu():
    import wysylka as w
    lead = {"firma": "NOVA\nMEBLE\r\n  Sp. z o.o.", "miasto": "Opole\n", "sekwencja": "x", "email": "a@b.pl",
            "temat": "", "msgid_ost": None, "msgid1": None}
    sekw = {"x": {"tematy": ["Strona dla {{nazwa_firmy}} z {{miasto}}"], "mail1": "Dzień dobry {{nazwa_firmy}}", "fu1": "a", "fu2": "b"}}
    m, temat, mid = w.zbuduj(lead, 1, "kontakt@getstykcompany.pl", sekw)
    assert temat == "Strona dla NOVA MEBLE Sp. z o.o. z Opole"
    assert "\n" not in m["Subject"]


def test_diagnoza_importu_liczy_powody(tmp_path, monkeypatch, capsys):
    import wysylka as w
    monkeypatch.setattr(w, "WEJSCIE", str(tmp_path))
    (tmp_path / "1__leady_a.csv").write_text(
        "email,firma,branza,miasto,weryfikacja\n"
        "ok@firma.pl,Firma,ogrody,Opole,nie_sprawdzono\n"
        "zly-mail,Firma2,ogrody,Opole,nie_sprawdzono\n"
        "x@firma3.pl,Firma3,ogrody,,nie_sprawdzono\n"
        "y@firma4.pl,Firma4,warsztaty,Opole,nie_sprawdzono\n"
        "ok@firma.pl,Firma,ogrody,Opole,nie_sprawdzono\n", encoding="utf-8")
    db = sqlite3.connect(":memory:"); db.row_factory = sqlite3.Row
    db.execute("CREATE TABLE leady(email TEXT PRIMARY KEY)"); db.execute("CREATE TABLE wypisani(email TEXT)")
    db.execute("INSERT INTO leady VALUES('ok@firma.pl')")
    w.diagnoza_importu(db)
    out = capsys.readouterr().out
    assert '"zly_email": 1' in out and '"nie_zaimportowany": 1' in out and '"nieznana_branza": 1' in out
    assert '"duplikat_w_plikach": 1' in out


def test_lead_bez_miasta_odzyskany_z_juz_zaimportowanego_pliku(S):
    # 15.12 leady bez miasta odpadły przy imporcie, a pliki i korekty były już oznaczone jako przerobione
    zapisz_leady(S.wej, "100__leady_stare.csv", [{"email": "bezmiasta@example.pl", "firma": "Firma", "branza": "detailing / oklejanie",
                                                  "miasto": "", "pkd_glowny": ""},
                                                 {"email": "zla@example.pl", "firma": "Zla", "branza": "detailing / oklejanie",
                                                  "miasto": "", "pkd_glowny": ""}])
    with open(os.path.join(S.wej, "200__korekta_1.csv"), "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([["email", "branza", "pkd_glowny"], ["bezmiasta@example.pl", "detailing / oklejanie", "4520Z"],
                                 ["zla@example.pl", "", "6920Z"]])
    S.run(PON, 7)                                   # przed oknem: tworzy stan
    db = S.db()
    db.execute("DELETE FROM leady")
    db.executemany("INSERT OR IGNORE INTO artefakty VALUES(?,?)", [("100__leady_stare.csv", "x"), ("200__korekta_1.csv", "x")])
    db.commit(); db.close()
    S.run(PON, 9)
    st = {r["email"]: (r["status"], r["pkd_ok"]) for r in db_row(S).execute("SELECT * FROM leady")}
    assert st["zla@example.pl"][0] == "zla_branza"
    m = [m for m in S.zb.maile if m["To"] == "bezmiasta@example.pl"]
    assert m and "{{" not in m[0].get_content() and "„detailing”" in m[0].get_content().replace("\n", " ")
