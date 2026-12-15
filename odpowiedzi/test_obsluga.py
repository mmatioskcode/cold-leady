"""Testy obsługi odpowiedzi na atrapie IMAP/SMTP i atrapie Claude. Uruchom: python -m pytest -q odpowiedzi/test_obsluga.py"""
import datetime as dt, email.utils, importlib, json, os, sys
from email.message import EmailMessage
from email.parser import BytesParser
from email import policy
import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

KONTA = [{"login": "kontakt@getstykcompany.pl", "haslo": "x", "nadawcy": ["kontakt@getstykcompany.pl", "kontakt@hellostykcompany.pl"]},
         {"login": "kontakt@trystykcompany.pl", "haslo": "y", "nadawcy": ["kontakt@trystykcompany.pl"]}]
MATEUSZ = "mateusz@example.com"


class Skrzynki:
    def __init__(self):
        self.foldery = {}           # (login, folder) -> list[(uid, raw)]
        self.wyslane = []           # (login, msg)
        self.dopisane = []          # (login, folder)
        self.stare = set()          # (login, folder, uid) – starsze niż start_od_dni (SINCE ich nie zwraca)
        self.smtp_blad = None
        self.styl = "ovh"
        self.mapa = {}              # nazwa folderu w stylu dovecot -> nazwa w atrapie

    def dodaj(self, login, raw, folder="INBOX", stara=False):
        lst = self.foldery.setdefault((login, folder), [])
        lst.append((len(lst) + 1, raw))
        if stara:
            self.stare.add((login, folder, len(lst)))

    def cold(self, login, do, mid):
        """Nasz cold mail w księdze „Cold-wyslane”."""
        m = EmailMessage()
        m["From"], m["To"], m["Subject"], m["Message-ID"] = login, do, "Strona", mid
        m.set_content("cold")
        self.dodaj(login, m.as_bytes(), folder="Cold-wyslane")

    def imap(self, k):
        return FakeIMAP(self, k["login"])

    def smtp(self, k):
        sk = self

        class S:
            def send_message(self, m):
                if sk.smtp_blad:
                    raise sk.smtp_blad
                sk.wyslane.append((k["login"], m))
                # Mateusz dostaje powiadomienie – nic więcej
        return S()


class FakeIMAP:
    def __init__(self, sk, login):
        self.sk, self.login, self.folder = sk, login, None

    def list(self):
        if self.sk.styl == "dovecot":    # Hostido/DirectAdmin: nazwy z prefiksem INBOX., atomy bez cudzysłowów, bez flag special-use
            return "OK", [b'(\\HasChildren) "." INBOX', b'(\\HasNoChildren) "." INBOX.spam', b'(\\HasNoChildren) "." INBOX.Sent',
                          b'(\\HasNoChildren) "." INBOX.Cold-wyslane']
        return "OK", [b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasNoChildren \\Junk) "/" "Junk"', b'(\\HasNoChildren \\Sent) "/" "Sent"',
                      b'(\\HasNoChildren) "/" "Cold-wyslane"']

    def select(self, folder, readonly=False):
        assert readonly, "skrzynki czytamy tylko w trybie readonly"
        self.folder = {"INBOX.spam": "Junk", "INBOX.Sent": "Sent", "INBOX.Cold-wyslane": "Cold-wyslane"}.get(folder.strip('"'), folder.strip('"'))
        return "OK", [b"1"]

    def response(self, k):
        return k, [b"777"]

    def uid(self, cmd, *a):
        lst = self.sk.foldery.get((self.login, self.folder), [])
        if cmd == "SEARCH":
            q = a[-1]
            if q.startswith("UID"):
                od = int(q.split()[1].split(":")[0])
                wyn = [u for u, _ in lst if u >= od] or ([lst[-1][0]] if lst else [])   # jak prawdziwy serwer: n:* zwraca ostatni
                return "OK", [" ".join(str(u) for u in wyn).encode()]
            if q.startswith("SINCE"):
                return "OK", [" ".join(str(u) for u, _ in lst if (self.login, self.folder, u) not in self.sk.stare).encode()]
            return "OK", [" ".join(str(u) for u, _ in lst).encode()]
        if cmd == "FETCH":
            assert "PEEK" in a[1]
            d = dict(lst)
            return "OK", [x for u in a[0].split(",") for x in ((b"x", d[int(u)]), b")")]

    def append(self, folder, flagi, data, raw):
        assert folder.strip('"') != "Cold-wyslane"
        self.sk.dopisane.append((self.login, folder.strip('"')))
        assert "Cold-wyslane" not in folder
        return "OK", []

    def logout(self):
        pass


def mail(od, do, temat, tekst, mid=None, refs=None, **h):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = od, do, temat
    m["Date"] = email.utils.format_datetime(dt.datetime.now().astimezone())
    m["Message-ID"] = mid or email.utils.make_msgid(domain="klient.pl")
    if refs:
        m["In-Reply-To"] = refs
        m["References"] = refs
    for k, v in h.items():
        m[k.replace("_", "-")] = v
    m.set_content(tekst)
    return m.as_bytes()


@pytest.fixture
def o(tmp_path, monkeypatch):
    monkeypatch.setenv("STYK_DOM", str(tmp_path / "dom"))
    os.makedirs(tmp_path / "dom")
    kp = tmp_path / "konta.json"
    kp.write_text(json.dumps(KONTA))
    monkeypatch.setenv("STYK_KONTA", str(kp))
    (tmp_path / "dom" / "ustawienia.json").write_text(json.dumps({"powiadom_email": MATEUSZ, "podsumowanie_po_godzinie": 99,
                                                                  "imap_host": "serwer.example", "smtp_host": "serwer.example",
                                                                  "rozmowy": {"najwczesniej_za_godzin": 0, "dni_tygodnia": [1, 2, 3, 4, 5, 6, 7],
                                                                              "od": "00:00", "do": "23:59", "dni_naprzod": 3}}))
    import obsluga
    importlib.reload(obsluga)
    return obsluga


def odp(sk, login, od, do, temat, tekst, **h):
    """Odpowiedź klienta na nasz cold mail (z References do maila z księgi)."""
    mid = email.utils.make_msgid(domain=do.split("@")[1])
    sk.cold(login, email.utils.parseaddr(od)[1], mid)
    return mail(od, do, temat, tekst, refs=mid, **h)


def runner_z(decyzje):
    wywolania = []

    def r(dane):
        wywolania.append(dane)
        t = dane.get("polecenie_mateusza") or dane["wiadomosc"]["tekst"]
        for klucz, d in decyzje.items():
            if klucz in t:
                d = dict(d)
                if d.get("termin") == "PIERWSZY":
                    d["termin"] = dane["wolne_terminy"][0]
                return d
        return {"kategoria": "spam_inne", "akcja": "brak", "tresc": "", "notatka": ""}
    r.wywolania = wywolania
    return r


def do_klienta(sk, adr):
    return [m for _, m in sk.wyslane if m["To"] == adr]


def do_mateusza(sk):
    return [m for _, m in sk.wyslane if m["To"] == MATEUSZ]


def test_prosta_odpowiedz_z_wlasciwego_adresu_w_watku(o):
    sk = Skrzynki()
    sk.cold("kontakt@getstykcompany.pl", "jan@klient.pl", "<m1@hellostykcompany.pl>")
    sk.dodaj("kontakt@getstykcompany.pl", mail("Jan <jan@klient.pl>", "kontakt@hellostykcompany.pl", "Re: Strona dla firmy",
                                               "Tak, chętnie.\n\nW dniu pon napisał:\n> stary mail", refs="<m1@hellostykcompany.pl>"))
    r = runner_z({"chętnie": {"kategoria": "zainteresowany", "akcja": "odpowiedz", "tresc": "Dzień dobry,\n\ndziękuję. Jakie usługi?", "notatka": "n"}})
    o.przebieg(sk.smtp, sk.imap, r)
    m = do_klienta(sk, "jan@klient.pl")
    assert len(m) == 1
    assert "kontakt@hellostykcompany.pl" in m[0]["From"]
    assert m[0]["Subject"] == "Re: Strona dla firmy"
    assert m[0]["In-Reply-To"].startswith("<") and "<m1@hellostykcompany.pl>" in m[0]["References"]
    assert "Mateusz Lech" in m[0].get_content() and "stary mail" not in m[0].get_content() and "chętnie" not in m[0].get_content()
    assert ("kontakt@getstykcompany.pl", "Sent") in sk.dopisane
    assert "stary mail" not in r.wywolania[0]["wiadomosc"]["tekst"]
    # drugi przebieg: nic nowego, nic drugi raz
    o.przebieg(sk.smtp, sk.imap, r)
    assert len(do_klienta(sk, "jan@klient.pl")) == 1 and len(r.wywolania) == 1


def test_cena_link_i_demo_ida_do_szkicu_i_zatwierdzenie_ok(o):
    sk = Skrzynki()
    L = "kontakt@getstykcompany.pl"
    sk.dodaj(L, odp(sk, L, "a@a.pl", L, "Re: x", "ile kosztuje?"))
    sk.dodaj(L, odp(sk, L, "b@b.pl", L, "Re: x", "dajcie link"))
    sk.dodaj(L, odp(sk, L, "c@c.pl", L, "Re: x", "chcę demo, logo w załączniku"))
    r = runner_z({"kosztuje": {"kategoria": "pytanie", "akcja": "odpowiedz", "tresc": "Dzień dobry, strona kosztuje 1500 zł.", "notatka": ""},
                  "link": {"kategoria": "pytanie", "akcja": "odpowiedz", "tresc": "Zobacz https://zla-strona.pl/x", "notatka": ""},
                  "demo": {"kategoria": "chce_demo", "akcja": "odpowiedz", "tresc": "Przygotuję demo.", "notatka": ""}})
    o.przebieg(sk.smtp, sk.imap, r)
    # kwota spoza oferty (1500 zł) i obcy link -> szkic; zwykła odpowiedź na „chcę demo” wychodzi sama
    assert not do_klienta(sk, "a@a.pl") and not do_klienta(sk, "b@b.pl") and len(do_klienta(sk, "c@c.pl")) == 1
    pow_ = do_mateusza(sk)
    assert len(pow_) == 2 and all("[Styk #" in p["Subject"] for p in pow_)
    # Mateusz odpisuje OK na szkic nr 1 (cena)
    p1 = next(p for p in pow_ if "#1]" in p["Subject"])
    sk.dodaj(L, mail(MATEUSZ, L, "Re: " + str(p1["Subject"]), "OK\n\nW dniu pon., 15 gru 2026 o 10:00 Styk – poczta <kontakt@getstykcompany.pl>\nnapisał(a):\n> szkic", refs=p1["Message-ID"]))
    # ktoś obcy podszywa się pod zatwierdzenie (bez właściwego Message-ID) – ignorujemy
    sk.dodaj(L, mail(MATEUSZ, L, "Re: [Styk #2] Szkic", "OK", refs="<obcy@x>"))
    o.przebieg(sk.smtp, sk.imap, r)
    m = do_klienta(sk, "a@a.pl")
    assert len(m) == 1 and "1500 zł" in m[0].get_content()
    assert not do_klienta(sk, "b@b.pl")


def test_poprawka_szkicu_i_odrzucenie(o):
    sk = Skrzynki()
    L = "kontakt@trystykcompany.pl"
    sk.dodaj(L, odp(sk, L, "d@d.pl", L, "Re: y", "chcę demo"))
    r = runner_z({"chcę demo": {"kategoria": "chce_demo", "akcja": "szkic", "tresc": "Przygotuję demo w 5 dni.", "notatka": ""},
                  "napisz 3 dni": {"kategoria": "chce_demo", "akcja": "szkic", "tresc": "Przygotuję demo w 3 dni.", "notatka": "zmiana"}})
    o.przebieg(sk.smtp, sk.imap, r)
    p1 = do_mateusza(sk)[-1]
    sk.dodaj(L, mail(MATEUSZ, L, "Re: " + str(p1["Subject"]), "napisz 3 dni zamiast 5", refs=p1["Message-ID"]))
    o.przebieg(sk.smtp, sk.imap, r)
    p2 = do_mateusza(sk)[-1]
    assert "#2]" in p2["Subject"] and "3 dni" in p2.get_content()
    assert not do_klienta(sk, "d@d.pl")
    sk.dodaj(L, mail(MATEUSZ, L, "Re: " + str(p2["Subject"]), "nie", refs=p2["Message-ID"]))
    o.przebieg(sk.smtp, sk.imap, r)
    assert not do_klienta(sk, "d@d.pl")
    db = o.baza()
    assert {r["nr"]: r["status"] for r in db.execute("SELECT nr, status FROM szkice")} == {1: "zastapiony", 2: "odrzucony"}


def test_umowienie_rozmowy_z_ics_i_zly_termin(o):
    sk = Skrzynki()
    L = "kontakt@getstykcompany.pl"
    sk.dodaj(L, odp(sk, L, "e@e.pl", L, "Re: z", "pasuje termin, tel 600100200"))
    sk.dodaj(L, odp(sk, L, "f@f.pl", L, "Re: z", "może o 3 w nocy"))
    r = runner_z({"pasuje": {"kategoria": "rozmowa", "akcja": "umow", "termin": "PIERWSZY", "telefon": "600100200",
                             "tresc": "Potwierdzam rozmowę.", "notatka": "", "firma": "Firma E"},
                  "w nocy": {"kategoria": "rozmowa", "akcja": "umow", "termin": "2020-01-01 03:00", "tresc": "Potwierdzam.", "notatka": ""}})
    o.przebieg(sk.smtp, sk.imap, r)
    m = do_klienta(sk, "e@e.pl")
    assert len(m) == 1 and any(p.get_content_type() == "text/calendar" for p in m[0].walk())
    pow_ = do_mateusza(sk)
    assert any("Rozmowa" in p["Subject"] and "600100200" in p.get_body(("plain",)).get_content() for p in pow_)
    assert not do_klienta(sk, "f@f.pl") and any("Szkic" in p["Subject"] for p in pow_)
    # zajęty termin znika z wolnych
    db = o.baza()
    start = db.execute("SELECT start FROM rozmowy").fetchone()["start"]
    assert start not in o.wolne_terminy(db, o.ustawienia())


def test_pomijane_bez_claude(o):
    sk = Skrzynki()
    L = "kontakt@getstykcompany.pl"
    sk.dodaj(L, mail("g@g.pl", L, "wypisz", ""))
    sk.dodaj(L, mail("h@h.pl", L, "Automatyczna odpowiedź: urlop", "Jestem na urlopie", Auto_Submitted="auto-replied"))
    sk.dodaj(L, mail("mailer-daemon@ovh.net", L, "Undelivered", "x"))
    sk.dodaj(L, mail("kontakt@trystykcompany.pl", L, "Re: test", "nasz własny"))
    sk.dodaj(L, mail("i@i.pl", L, "Re: spam", "spam w junku"), folder="Junk")
    r = runner_z({})
    o.przebieg(sk.smtp, sk.imap, r)
    assert len(r.wywolania) == 1 and r.wywolania[0]["wiadomosc"]["od"] == "i@i.pl"
    assert not [m for _, m in sk.wyslane if m["To"] != MATEUSZ]


def test_skarga_eskalacja_i_reply_to_obcej_domeny(o):
    sk = Skrzynki()
    L = "kontakt@getstykcompany.pl"
    sk.dodaj(L, odp(sk, L, "j@j.pl", L, "Re: x", "skąd macie mój adres? RODO"))
    sk.dodaj(L, odp(sk, L, "k@k.pl", L, "Re: x", "tak, interesuje", Reply_To="ofiara@inna.pl"))
    r = runner_z({"RODO": {"kategoria": "rodo_skarga", "akcja": "odpowiedz", "tresc": "Mamy z CEIDG", "notatka": "skarga"},
                  "interesuje": {"kategoria": "zainteresowany", "akcja": "odpowiedz", "tresc": "Dziękuję, jakie usługi?", "notatka": ""}})
    o.przebieg(sk.smtp, sk.imap, r)
    assert not do_klienta(sk, "j@j.pl")                     # skarga nigdy automatycznie
    assert any("Szkic" in p["Subject"] or "Do Ciebie" in p["Subject"] for p in do_mateusza(sk))
    assert not do_klienta(sk, "ofiara@inna.pl") and len(do_klienta(sk, "k@k.pl")) == 1


def test_blad_claude_ponawia_a_po_3_probach_eskaluje(o):
    sk = Skrzynki()
    L = "kontakt@getstykcompany.pl"
    sk.dodaj(L, odp(sk, L, "l@l.pl", L, "Re: x", "pytanie"))
    for i in range(3):
        o.przebieg(sk.smtp, sk.imap, lambda d: None)
    assert any("Do Ciebie" in p["Subject"] for p in do_mateusza(sk))
    assert not do_klienta(sk, "l@l.pl")


def test_zakazana_domena(o):
    sk = Skrzynki()
    k = o.Poczta([{"login": "biuro@stykcompany.pl", "haslo": "x", "nadawcy": ["biuro@stykcompany.pl"]}], o.ustawienia(), sk.smtp, sk.imap)
    m = EmailMessage()
    m["From"], m["To"] = "biuro@stykcompany.pl", "x@x.pl"
    with pytest.raises(RuntimeError):
        k.wyslij("biuro@stykcompany.pl", m)
    assert not sk.wyslane


def test_rozdziel_html_i_cytat(o):
    m = EmailMessage()
    m.set_content("<div>Tak, prosze o demo</div><div class=\"gmail_quote\">W dniu X napisał:<blockquote>stary</blockquote></div>", subtype="html")
    t, c = o.rozdziel(BytesParser(policy=policy.default).parsebytes(m.as_bytes()))
    assert "Tak, prosze o demo" in t and "stary" not in t and "stary" in c


def test_powod_szkicu(o):
    u = o.ustawienia()
    u["dozwolone_linki"] = ["https://stykcompany.pl"]
    w = {"zalaczniki": "[]", "tekst": "tak", "nasz_adres": "kontakt@getstykcompany.pl"}
    ok = {"kategoria": "pytanie", "tresc": "Dzień dobry, demo jest bezpłatne. Proszę pisać na kontakt@getstykcompany.pl."}
    assert o.powod_szkicu(ok, w, u) is None
    assert o.powod_szkicu(dict(ok, tresc="Zobacz stykcompany.pl/realizacje"), w, u) is None
    assert o.powod_szkicu(dict(ok, tresc="Zobacz inna.pl"), w, u)
    assert o.powod_szkicu(dict(ok, tresc="To 2 tys. netto"), w, u)
    assert o.powod_szkicu(dict(ok, tresc="Demo w [X] dni"), w, u)


def test_crlf_w_temacie_nie_blokuje_systemu(o):
    sk = Skrzynki()
    L = "kontakt@getstykcompany.pl"
    sk.dodaj(L, odp(sk, L, "m@m.pl", L, "=?utf-8?q?Re=3A_x=0D=0ABcc=3A_y=40y=2Epl?=", "chcę demo"))
    r = runner_z({"chcę demo": {"kategoria": "chce_demo", "akcja": "szkic", "tresc": "Przygotuję demo.", "notatka": ""}})
    o.przebieg(sk.smtp, sk.imap, r)
    assert any("#1]" in p["Subject"] and "\n" not in p["Subject"] for p in do_mateusza(sk))
    sk.dodaj(L, odp(sk, L, "n@n.pl", L, "Re: x", "tak, chętnie"))
    r2 = runner_z({"chętnie": {"kategoria": "zainteresowany", "akcja": "odpowiedz", "tresc": "Dzień dobry, jakie usługi?", "notatka": ""}})
    o.przebieg(sk.smtp, sk.imap, r2)
    assert len(do_klienta(sk, "n@n.pl")) == 1


def test_pierwszy_start_nie_czyta_starej_historii(o):
    sk = Skrzynki()
    L = "kontakt@getstykcompany.pl"
    for i in range(3):
        sk.dodaj(L, odp(sk, L, f"stary{i}@s.pl", L, "Re: x", "tak, chętnie"), stara=True)
    r = runner_z({})
    o.przebieg(sk.smtp, sk.imap, r)
    o.przebieg(sk.smtp, sk.imap, r)
    assert r.wywolania == []
    sk.dodaj(L, odp(sk, L, "nowy@s.pl", L, "Re: x", "tak, chętnie"))
    o.przebieg(sk.smtp, sk.imap, r)
    assert [w["wiadomosc"]["od"] for w in r.wywolania] == ["nowy@s.pl"]


def test_ok_z_komentarzem_to_poprawka_nie_wysylka(o):
    sk = Skrzynki()
    L = "kontakt@getstykcompany.pl"
    sk.dodaj(L, odp(sk, L, "p@p.pl", L, "Re: x", "chcę demo"))
    r = runner_z({"chcę demo": {"kategoria": "chce_demo", "akcja": "szkic", "tresc": "Demo za 5 dni.", "notatka": ""},
                  "bez ceny": {"kategoria": "chce_demo", "akcja": "szkic", "tresc": "Demo wkrótce.", "notatka": ""}})
    o.przebieg(sk.smtp, sk.imap, r)
    p1 = do_mateusza(sk)[-1]
    sk.dodaj(L, mail(MATEUSZ, L, "Re: " + str(p1["Subject"]), "OK, ale bez ceny", refs=p1["Message-ID"]))
    o.przebieg(sk.smtp, sk.imap, r)
    assert not do_klienta(sk, "p@p.pl") and "#2]" in do_mateusza(sk)[-1]["Subject"]


def test_odmowa_i_wypis_nigdy_automatycznie(o):
    sk = Skrzynki()
    L = "kontakt@getstykcompany.pl"
    sk.dodaj(L, odp(sk, L, "q@q.pl", L, "Re: x", "Nie jesteśmy zainteresowani"))
    sk.dodaj(L, odp(sk, L, "r@r.pl", L, "Re: x", "Stop, nie piszcie. Ale ile to kosztuje?"))
    r = runner_z({"Nie jesteśmy": {"kategoria": "odmowa", "akcja": "odpowiedz", "tresc": "Szkoda, a może jednak?", "notatka": ""},
                  "Stop": {"kategoria": "pytanie", "akcja": "odpowiedz", "tresc": "Dzień dobry, wyślę szczegóły.", "notatka": ""}})
    o.przebieg(sk.smtp, sk.imap, r)
    assert not do_klienta(sk, "q@q.pl") and not do_klienta(sk, "r@r.pl")


def test_dwie_wiadomosci_od_jednej_osoby_jedna_odpowiedz(o):
    sk = Skrzynki()
    L = "kontakt@getstykcompany.pl"
    sk.dodaj(L, odp(sk, L, "s@s.pl", L, "Re: x", "tak, chętnie"))
    sk.dodaj(L, odp(sk, L, "s@s.pl", L, "Re: x", "i jeszcze: chętnie porozmawiam"))
    r = runner_z({"chętnie": {"kategoria": "zainteresowany", "akcja": "odpowiedz", "tresc": "Dzień dobry, jakie usługi?", "notatka": ""}})
    o.przebieg(sk.smtp, sk.imap, r)
    assert len(do_klienta(sk, "s@s.pl")) == 1 and len(r.wywolania) == 1
    assert r.wywolania[0]["historia_rozmowy"]           # starsza wiadomość jest w historii


def test_mail_bez_powiazania_z_naszym_idzie_do_szkicu(o):
    sk = Skrzynki()
    L = "kontakt@getstykcompany.pl"
    sk.dodaj(L, mail("ofiara@firma.pl", L, "Re: x", "Tak, chętnie https://phish.example/login"))
    r = runner_z({"chętnie": {"kategoria": "zainteresowany", "akcja": "odpowiedz", "tresc": "Dzień dobry, dziękuję.", "notatka": ""}})
    o.przebieg(sk.smtp, sk.imap, r)
    assert not do_klienta(sk, "ofiara@firma.pl")
    assert all("phish" not in m.get_content() for _, m in sk.wyslane if m["To"] != MATEUSZ)


def test_blad_smtp_przy_zatwierdzeniu_zostawia_ok_do_ponowienia(o):
    import smtplib
    sk = Skrzynki()
    L = "kontakt@getstykcompany.pl"
    sk.dodaj(L, odp(sk, L, "t@t.pl", L, "Re: x", "chcę demo"))
    r = runner_z({"chcę demo": {"kategoria": "chce_demo", "akcja": "szkic", "tresc": "Demo wkrótce.", "notatka": ""}})
    o.przebieg(sk.smtp, sk.imap, r)
    p1 = do_mateusza(sk)[-1]
    sk.dodaj(L, mail(MATEUSZ, L, "Re: " + str(p1["Subject"]), "ok", refs=p1["Message-ID"]))
    sk.smtp_blad = smtplib.SMTPAuthenticationError(535, b"zle haslo")
    o.przebieg(sk.smtp, sk.imap, r)
    assert not do_klienta(sk, "t@t.pl")
    sk.smtp_blad = None
    o.przebieg(sk.smtp, sk.imap, r)
    assert len(do_klienta(sk, "t@t.pl")) == 1


def test_swieta_bez_terminow(o):
    import datetime as dt
    assert dt.date(2026, 12, 24) in o.swieta(2026) and dt.date(2027, 3, 29) in o.swieta(2027)   # Wigilia, Poniedziałek Wielkanocny
    assert "\r\n " in o.zawin("SUMMARY:" + "ą" * 60)


def test_foldery_hostido_dovecot(o):
    sk = Skrzynki()
    sk.styl = "dovecot"
    L = "kontakt@getstykcompany.pl"
    sk.dodaj(L, odp(sk, L, "u@u.pl", L, "Re: x", "tak, chętnie"))
    sk.dodaj(L, odp(sk, L, "v@v.pl", L, "Re: x", "tak, chętnie w spamie"), folder="Junk")
    r = runner_z({"chętnie": {"kategoria": "zainteresowany", "akcja": "odpowiedz", "tresc": "Dzień dobry, jakie usługi?", "notatka": ""}})
    o.przebieg(sk.smtp, sk.imap, r)
    assert len(do_klienta(sk, "u@u.pl")) == 1 and len(do_klienta(sk, "v@v.pl")) == 1   # księga INBOX.Cold-wyslane znaleziona
    assert (L, "INBOX.Sent") in sk.dopisane


def test_brak_serwera_poczty_zatrzymuje_start(o, monkeypatch):
    u = o.ustawienia()
    u["imap_host"] = ""
    with pytest.raises(ValueError):
        o.sprawdz_ustawienia(u, [{"login": "a@b.pl"}])
    o.sprawdz_ustawienia(u, [{"login": "a@b.pl", "imap_host": "x", "smtp_host": "y"}])   # host na poziomie konta wystarcza


def test_kopia_przekazana_odpowiada_z_oryginalnego_adresu():
    import email
    import obsluga as o
    raw = (b"From: Jan <jan@firma.pl>\r\nTo: kontakt@joinstykcompany.pl\r\nDelivered-To: kontakt@getstykcompany.pl\r\n"
           b"Message-ID: <x1@firma.pl>\r\nSubject: Re: strona\r\n\r\ntak\r\n")
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    zb = {"login": "kontakt@getstykcompany.pl", "nadawcy": ["kontakt@getstykcompany.pl"]}
    wsz = {"kontakt@getstykcompany.pl", "kontakt@joinstykcompany.pl"}
    assert o.nasz_adres(msg, zb, wsz) == "kontakt@joinstykcompany.pl"
    raw2 = raw.replace(b"To: kontakt@joinstykcompany.pl", b"To: kontakt@getstykcompany.pl")
    assert o.nasz_adres(email.message_from_bytes(raw2, policy=email.policy.default), zb, wsz) == "kontakt@getstykcompany.pl"


# ---------------- etapy klienta: ceny z oferty, demo, zamówienie, płatności ----------------
HTML = "<!doctype html><html><head><title>x</title></head><body>" + "<p>Usługi</p>" * 300 + "</body></html>"


@pytest.fixture
def strona(o, monkeypatch):
    import strony
    wyw = []

    def api(system, tekst, schemat, **kw):
        wyw.append(tekst)
        return {"html": HTML.replace("<title>x", "<title>v%d" % len(wyw)) + '<img src="https://zly.pl/a.png">', "podsumowanie": "strona"}
    monkeypatch.setattr(o, "zapytaj_api", api)
    monkeypatch.setattr(strony, "zrzuty", lambda html, pliki=(), renderer=None: [("komputer.jpg", b"\xff\xd8k"), ("telefon.jpg", b"\xff\xd8t")])
    return wyw


def zalaczniki_jpg(m):
    return [c.get_filename() for c in m.iter_attachments()]


def test_cena_z_oferty_wychodzi_sama(o):
    sk = Skrzynki()
    L = "kontakt@getstykcompany.pl"
    sk.dodaj(L, odp(sk, L, "a@a.pl", L, "Re: x", "ile kosztuje?"))
    r = runner_z({"kosztuje": {"kategoria": "pytanie", "akcja": "odpowiedz",
                               "tresc": "Dzień dobry,\n\nstrona kosztuje od 1 900 zł, opieka od 100 zł miesięcznie. Zobacz https://stykcompany.pl/pakiet",
                               "notatka": ""}})
    o.przebieg(sk.smtp, sk.imap, r)
    assert len(do_klienta(sk, "a@a.pl")) == 1 and not do_mateusza(sk)


def test_demo_zrzuty_wersje_i_limit(o, strona):
    sk = Skrzynki()
    L = "kontakt@getstykcompany.pl"
    sk.dodaj(L, odp(sk, L, "kl@firma.pl", L, "Re: strona", "Tak, poproszę demo, robimy dachy w Radomiu"))
    r = runner_z({"demo": {"kategoria": "chce_demo", "akcja": "demo", "tresc": "Dzień dobry,\n\nw załączniku demo.", "notatka": "",
                           "firma": "Dachy Kowalski", "uslugi": "dachy"},
                  "zmień": {"kategoria": "uwagi_do_strony", "akcja": "demo", "tresc": "Dzień dobry,\n\nnowa wersja.", "notatka": "",
                            "uwagi_do_strony": "kolor zielony"}})
    o.przebieg(sk.smtp, sk.imap, r)
    m = do_klienta(sk, "kl@firma.pl")
    assert len(m) == 1 and zalaczniki_jpg(m[0]) == ["komputer.jpg", "telefon.jpg"] and not do_mateusza(sk)
    db = o.baza()
    st = db.execute("SELECT * FROM strony").fetchall()
    assert len(st) == 1 and st[0]["rodzaj"] == "demo" and "zly.pl" not in st[0]["html"]
    assert o.etap_klienta(db, "kl@firma.pl") == "demo"
    assert "Dachy Kowalski" in strona[0]
    # poprawki: kolejna wersja dostaje poprzedni HTML i uwagi
    for i in range(3):
        sk.dodaj(L, mail("kl@firma.pl", L, "Re: strona", f"zmień kolor {i}", refs=m[0]["Message-ID"]))
        o.przebieg(sk.smtp, sk.imap, r)
    assert "poprzednia_wersja" in strona[1] and "kolor zielony" in strona[1]
    assert len(do_klienta(sk, "kl@firma.pl")) == 3                     # v1 + v2 + v3, czwarta wersja -> do Mateusza
    assert len(do_mateusza(sk)) == 1 and "limit wersji" in do_mateusza(sk)[0].get_content()


def test_zamowienie_zaplacone_projekt_akceptacja_publikacja(o, strona, monkeypatch):
    sk = Skrzynki()
    L = "kontakt@getstykcompany.pl"
    sk.dodaj(L, odp(sk, L, "kl@firma.pl", L, "Re: strona", "Bierzemy, prosimy o fakturę: Firma X, NIP 123"))
    r = runner_z({"Bierzemy": {"kategoria": "chce_zamowic", "akcja": "zamowienie", "notatka": "zamawia", "firma": "Firma X",
                               "dane_do_faktury": "Firma X, NIP 123",
                               "tresc": "Dzień dobry,\n\ndziękuję. Zaliczka to 950 zł (50%), fakturę wyślę dziś."},
                  "Akceptujemy": {"kategoria": "akceptuje_strone", "akcja": "akceptacja", "notatka": "ok",
                                  "tresc": "Dzień dobry,\n\ndziękuję za akceptację. Druga rata to 950 zł."}})
    o.przebieg(sk.smtp, sk.imap, r)
    assert len(do_klienta(sk, "kl@firma.pl")) == 1
    p = do_mateusza(sk)
    assert len(p) == 1 and "[Styk Z#1]" in p[0]["Subject"] and "NIP 123" in p[0].get_content()
    db = o.baza()
    assert o.etap_klienta(db, "kl@firma.pl") == "zamowienie"
    # Mateusz: zapłacone (z webmaila naszej skrzynki)
    sk.dodaj(L, mail(L, L, "Re: " + str(p[0]["Subject"]), "Zapłacone\n\n> cytat", refs=p[0]["Message-ID"]))
    o.przebieg(sk.smtp, sk.imap, r)
    m = do_klienta(sk, "kl@firma.pl")
    assert len(m) == 2 and "zaliczka dotarła" in m[1].get_content()
    assert o.etap_klienta(o.baza(), "kl@firma.pl") == "zaliczka"
    # dzień później sam wysyła projekt
    db = o.baza()
    db.execute("UPDATE klienci SET zmiana='2000-01-01'")
    db.commit()
    o.przebieg(sk.smtp, sk.imap, r)
    m = do_klienta(sk, "kl@firma.pl")
    assert len(m) == 3 and zalaczniki_jpg(m[2]) == ["komputer.jpg", "telefon.jpg"]
    assert o.etap_klienta(o.baza(), "kl@firma.pl") == "projekt"
    # klient akceptuje -> druga rata
    sk.dodaj(L, mail("kl@firma.pl", L, "Re: strona", "Akceptujemy projekt", refs=m[2]["Message-ID"]))
    o.przebieg(sk.smtp, sk.imap, r)
    p = do_mateusza(sk)
    assert "[Styk Z#2]" in p[-1]["Subject"] and "DRUGA RATA" in p[-1].get_content()
    sk.dodaj(L, mail(MATEUSZ, L, "Re: " + str(p[-1]["Subject"]), "zaplacone", refs=p[-1]["Message-ID"]))
    o.przebieg(sk.smtp, sk.imap, r)
    assert o.etap_klienta(o.baza(), "kl@firma.pl") == "oplacone"
    assert "strona.zip" in zalaczniki_jpg(do_mateusza(sk)[-1])
    assert "płatność dotarła" in do_klienta(sk, "kl@firma.pl")[-1].get_content()


def test_obcy_zaplacone_nie_dziala_i_stykcompany_pomijane(o):
    sk = Skrzynki()
    L = "kontakt@getstykcompany.pl"
    sk.dodaj(L, odp(sk, L, "kontakt@stykcompany.pl", L, "Re: strona", "Dobra, biorę"))
    sk.dodaj(L, mail("obcy@x.pl", L, "Re: [Styk Z#1] Płatność", "zapłacone", refs="<cos@x>"))
    r = runner_z({"biorę": {"kategoria": "chce_zamowic", "akcja": "zamowienie", "tresc": "x", "notatka": ""}})
    o.przebieg(sk.smtp, sk.imap, r)
    assert not sk.wyslane


def test_kwoty_z_oferty(o):
    u = o.ustawienia()
    assert o.kwoty_z_oferty("od 1 900 zł, zaliczka 950 zł, opieka od 100 zł", u)
    assert not o.kwoty_z_oferty("2 500 zł", u) and not o.kwoty_z_oferty("1,5 tys. zł", u) and not o.kwoty_z_oferty("100 EUR", u)


def test_zaplacone_tylko_jednoznaczne(o):
    for t in ("zapłacone", "Zaplacone", "wpłynęło", "opłacone"):
        assert o.ZAPLACONE_RE.fullmatch(o.pierwsza_linia(t))
    for t in ("ok, sprawdzę", "tak naprawdę jeszcze nie wpłynęło", "okaże się jutro", "niezapłacone", "nie zapłacone"):
        assert not o.ZAPLACONE_RE.fullmatch(o.pierwsza_linia(t))


def test_juz_wyslane_nie_dubluje(o, monkeypatch):
    sk = Skrzynki()
    L = "kontakt@getstykcompany.pl"
    sk.dodaj(L, odp(sk, L, "a@a.pl", L, "Re: x", "ile kosztuje?"))
    monkeypatch.setattr(o.Poczta, "juz_odpowiedziano", lambda self, a, m: True)
    r = runner_z({"kosztuje": {"kategoria": "pytanie", "akcja": "odpowiedz", "tresc": "Dzień dobry, od 1 900 zł.", "notatka": ""}})
    o.przebieg(sk.smtp, sk.imap, r)
    o.przebieg(sk.smtp, sk.imap, r)
    assert not sk.wyslane
    assert o.baza().execute("SELECT status FROM wiadomosci WHERE od='a@a.pl'").fetchone()[0] == "odpowiedziano"


def test_html_bez_skryptow_i_obcych_zasobow():
    import strony
    h = ("<!doctype html><html><head><script>alert(1)</script><style>@import url(https://zly.pl/a.css); "
         "b{background:url('https://zly.pl/x.png')} </style><link href=\"https://fonts.googleapis.com/css2?family=Inter\" rel=stylesheet>"
         "</head><body onload=\"x()\"><img src=\"img/1.jpg\" srcset=\"https://zly.pl/a 2x\">" + "<p>t</p>" * 500 + "</body></html>")
    wyn, _ = strony.zrob_strone(lambda *a, **k: {"html": h, "podsumowanie": ""}, {})
    assert "zly.pl" not in wyn and "<script" not in wyn and "onload" not in wyn and "fonts.googleapis.com" in wyn and "img/1.jpg" in wyn
