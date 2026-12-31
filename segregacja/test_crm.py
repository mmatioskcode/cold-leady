import datetime as dt, email, os, sqlite3, sys, tempfile
from email import policy
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import crm, crm_dane

UTC = dt.timezone.utc


def m(tekst, typ="plain"):
    return email.message_from_bytes(f"Content-Type: text/{typ}; charset=utf-8\r\nContent-Transfer-Encoding: 8bit\r\n\r\n{tekst}".encode(),
                                    policy=policy.default)


def test_tresc():
    assert crm.tresc(m("Dzień dobry,\n\nproszę o demo.\nTel. 600 700 800\n\nW dniu 21.12.2026 o 13:44 Mateusz Lech napisał(a):\n> Dzień dobry")) \
        == "Dzień dobry,\n\nproszę o demo.\nTel. 600 700 800"
    assert crm.tresc(m("Так пн, 21 груд. 2026 р. о 13:44 Mateusz Lech <kontakt@x.pl> пише: > Dzień dobry")).startswith("Так")
    assert "Dzień dobry" not in crm.tresc(m("Так пн, 21 груд. 2026 р. о 13:44 Mateusz Lech <kontakt@x.pl> пише: > Dzień dobry"))
    assert crm.tresc(m("<p>Tak &amp; proszę</p><blockquote>stare</blockquote>", "html")) == "Tak & proszę"


def test_numer():
    assert crm.numer("+48 600-700-800") == crm.numer("600700800") == crm.numer("0048600700800") == "600 700 800"
    assert crm.numer("123") == "" and crm.numer(None) == "" and crm.numer("+380501234567") == "+380501234567"


class Imap:
    """Dwa foldery: w INBOX nic, w Demo wiadomość osoby (dwa razy, ten sam Message-ID) i kopia naszego maila."""
    def __init__(self, zepsuty=None):
        self.f, self.zepsuty, self.polecenia = None, zepsuty, []

    def select(self, f, readonly=False):
        assert readonly, "CRM tylko czyta"
        self.f = f.strip('"')
        return ("NO" if self.f == self.zepsuty else "OK"), []

    def uid(self, co, uids, *a):
        self.polecenia.append(co)
        if co == "SEARCH":
            return "OK", [b"1 2 3" if self.f == "Demo" else b""]
        maile = {"1": ("StykKdemo", "Jan <jan@firma.pl>", "kontakt@go.pl", "Mon, 21 Dec 2026 12:00:00 +0100", "<b>"),
                 "2": ("StykKdemo", "Jan <jan@firma.pl>", "kontakt@go.pl", "Mon, 21 Dec 2026 12:00:00 +0100", "<b>"),
                 "3": ("StykKopia", "Mateusz <kontakt@go.pl>", "jan@firma.pl", "Sun, 20 Dec 2026 12:00:00 +0100", "<a>")}
        wyn = []
        for u in uids.split(","):
            fl, od, do, d, mid = maile[u]
            wyn.append((f'{u} (UID {u} FLAGS ({fl}) INTERNALDATE "21-Dec-2026 12:00:00 +0100"'.encode(),
                        f"From: {od}\r\nTo: {do}\r\nDate: {d}\r\nMessage-ID: {mid}\r\nSubject: Re: x\r\n\r\nPoproszę demo".encode()))
        return "OK", wyn


CELE = {"demo": "Demo", "oferty": "3", "klienci": "4", "odmowy": "2"}


def test_zbierz_i_wyslij():
    im = Imap()
    o = crm.zbierz(im, CELE, {"kontakt@go.pl"})
    assert list(o) == ["jan@firma.pl"] and len(o["jan@firma.pl"]["maile"]) == 2 and o["jan@firma.pl"]["folder"] == "demo"
    assert o["jan@firma.pl"]["skrzynka"] == "kontakt@go.pl"
    maile = crm.pobierz(im, o["jan@firma.pl"])
    assert [x["from"] for x in maile] == ["my", "oni"] and set(im.polecenia) <= {"SEARCH", "FETCH"}
    try:
        crm.zbierz(Imap("Demo"), CELE, set())
        assert False, "niepełny odczyt musi przerwać"
    except RuntimeError:
        pass
    # nieudana ocena: najwyżej MAKS_PROB prób tej samej rozmowy, potem spokój do następnej wiadomości
    baza, wyslane, zbierz = {}, [], crm.zbierz
    def wyslij(co, **d):
        if co == "watek":
            baza[d["watek"]["email"]] = d["watek"]["content_hash"]
        wyslane.append(co)
        return {"watki": [{"email": e, "content_hash": h} for e, h in baza.items()]}
    stare = crm.wyslij, crm.ocen
    os.environ.update(ACTIONS_ID_TOKEN_REQUEST_URL="x", ANTHROPIC_API_KEY="x")
    try:
        crm.wyslij, crm.ocen = wyslij, lambda *a: None
        for _ in range(5):
            crm.synchronizuj(Imap(), CELE, {"kontakt@go.pl"})
        assert wyslane.count("watek") == crm.MAKS_PROB and wyslane.count("koniec") == 5
        # folder Odmowy też czyta Claude: nikt nie znika tylko dlatego, że segregacja uznała maila za odmowę
        baza.clear(); wyslane.clear()
        watki = []
        crm.wyslij = lambda co, **d: (watki.append(d["watek"]) if co == "watek" else None, wyslij(co, **d))[1]
        crm.zbierz = lambda *a: {"jan@firma.pl": {**zbierz(*a)["jan@firma.pl"], "folder": "odmowa"}}
        for postawa, folder in (("obiekcja", "rozmowa"), ("niepewne", "rozmowa"), ("odmowa", "odmowa")):
            baza.clear()
            crm.ocen = lambda *a, p=postawa: ocena(postawa=p, obiekcja="koszt utrzymania")
            crm.synchronizuj(Imap(), CELE, {"kontakt@go.pl"})
            assert watki[-1]["folder"] == folder and watki[-1]["stance"] == postawa
            assert watki[-1]["call_suggested"] == (postawa != "odmowa")
            assert watki[-1]["objection"] == ("koszt utrzymania" if postawa == "obiekcja" else "")
    finally:
        crm.wyslij, crm.ocen = stare
        crm.zbierz = zbierz
        del os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"], os.environ["ANTHROPIC_API_KEY"]


def ocena(**z):
    return {**{k: "" for k in crm._POLA}, "postawa": "zainteresowany", "czyj_ruch": "my", "pilnosc": "normalne", "zadzwonic": True, "demo": "wyslane", **z}


def test_wiersz():
    o = {"folder": "demo", "nazwa": "Jan", "skrzynka": "kontakt@go.pl"}
    maile = [{"id": "1", "at": "2026-12-20T10:00:00+00:00", "from": "my", "subject": "", "text": "cold", "files": []},
             {"id": "2", "at": "2026-12-21T10:00:00+00:00", "from": "oni", "subject": "", "text": "Tak, tel. 600-700-800", "files": []},
             {"id": "3", "at": "2026-12-22T10:00:00+00:00", "from": "my", "subject": "", "text": "Link https://a-demo.vercel.app oraz od 1900 zł", "files": []}]
    w = crm.wiersz("jan@firma.pl", o, maile, ocena(telefon="600700800", link_demo="https://a-demo.vercel.app", termin="2026-12-24", termin_telefonu="jutro"))
    assert w["phone"] == "600 700 800" and w["demo_url"] == "https://a-demo.vercel.app" and w["offer_sent_at"] == maile[2]["at"]
    assert w["action_due"] == "2026-12-24" and w["call_due"] is None and w["last_in_at"] == maile[1]["at"] and w["last_from"] == "my"
    w = crm.wiersz("jan@firma.pl", {**o, "folder": "klient"}, maile, ocena(postawa="odmowa"))
    assert w["folder"] == "klient"
    assert crm.wiersz("jan@firma.pl", {**o, "folder": "odmowa"}, maile, None)["folder"] == "rozmowa"      # bez oceny: widać
    w = crm.wiersz("jan@firma.pl", o, maile, ocena(postawa="odmowa", telefon="111222333", link_demo="https://zly.pl", co_dalej="Zadzwoń"))
    assert w["phone"] == w["demo_url"] == w["next_action"] == "" and not w["call_suggested"] and w["action_owner"] == "nikt"


def test_odpowiedz_z_crm():
    """Tylko do osoby, która do nas pisała; błąd kopii nie zmienia wyniku; każda wysyłka zgłoszona dokładnie raz."""
    import auto_odpowiedzi as ao, odpowiedzi_crm as oc
    class Skrz(Imap):
        def select(self, f, readonly=False):
            self.f = f.strip('"')
            return "OK", []
        def append(self, *a):
            raise OSError
    konta = [{"login": "kontakt@go.pl", "haslo": "x"}]
    wyniki, maile = [], []
    def crm_wyslij(co, **d):
        if co == "odpowiedzi":
            return {"odpowiedzi": [{"id": "1", "email": "jan@firma.pl", "body": "Dzień dobry,\n\nzadzwonię jutro."},
                                   {"id": "2", "email": "obcy@firma.pl", "body": "x"},
                                   {"id": "3", "email": "jan@firma.pl", "body": "Pozdrawiam\nMiłosz"}]}
        wyniki.append(d)
    stare = crm.wyslij, ao.wyslij, ao.podpisany, oc.zapisz_kopie
    os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"] = "x"
    try:
        crm.wyslij, ao.podpisany = crm_wyslij, lambda nasz, m: m.as_bytes()
        ao.wyslij, oc.zapisz_kopie = lambda k, nasz, m, raw: maile.append((nasz, m)), lambda *a: None
        oc.wyslij(Skrz(), CELE, konta)
    finally:
        crm.wyslij, ao.wyslij, ao.podpisany, oc.zapisz_kopie = stare
        del os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"]
    assert [(w["id"], w["wyslane"]) for w in wyniki] == [("1", True), ("2", False), ("3", True)]
    assert len(maile) == 2 and maile[0][0] == "kontakt@go.pl" and "jan@firma.pl" in maile[0][1]["To"]
    assert maile[0][1]["In-Reply-To"] == "<b>" and maile[0][1]["Message-ID"] == "<crm-1@go.pl>"
    assert "Mateusz Lech, StykCompany" in maile[0][1].get_content() and "Mateusz" not in maile[1][1].get_content()


def test_liczby():
    db = sqlite3.connect(":memory:")
    db.executescript("CREATE TABLE leady(email, status, pkd_ok); CREATE TABLE wysylki(email, krok, kiedy, wynik);")
    db.executemany("INSERT INTO leady VALUES(?,?,?)", [("a", "nowy", 1), ("b", "nowy", 0), ("c", "w_sekwencji", 1), ("d", "odpowiedz", 1)])
    db.executemany("INSERT INTO wysylki VALUES(?,?,?,?)", [("c", 1, "2026-12-27T09:00", "ok"), ("d", 1, "2026-12-20T09:00", "ok"),
                                                          ("d", 2, "2026-12-27T09:00", "ok"), ("x", 1, "2026-12-27T09:00", "blad")])
    s = crm_dane.liczby(db, dt.date(2026, 12, 27))
    assert (s["razem"], s["firm"], s["nowe_dzis"], s["kolejka"], s["w_sekwencji"], s["odpowiedzi"]) == (3, 2, 1, 1, 1, 1)
    assert len(s["dni"]) == 14 and s["dni"][-1] == {"dzien": "2026-12-27", "ile": 2}


def test_telefon_mimo_korekty():
    """Plik korekty (bez kolumny telefon) leży obok leadów i nie może przesłonić numeru."""
    with tempfile.TemporaryDirectory() as k:
        kor, leady = os.path.join(k, "korekta_1.csv"), os.path.join(k, "leady_1.csv")
        with open(kor, "w") as f:
            f.write("email,branza,pkd_glowny\na@x.pl,meble,3109Z\n")
        with open(leady, "w") as f:
            f.write("email,firma,branza,miasto,telefon\na@x.pl,Firma,meble,Radom,+48600700800\n")
        assert crm_dane.z_leadow([kor], {"a@x.pl"}) == {}
        assert crm_dane.z_leadow([kor, leady], {"a@x.pl"})["a@x.pl"]["phone"] == "600 700 800"


if __name__ == "__main__":
    for nazwa, f in list(globals().items()):
        if nazwa.startswith("test_"):
            f()
    print("OK")
