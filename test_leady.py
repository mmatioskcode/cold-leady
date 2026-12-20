"""Testy doboru branży (branze.py) i korekty starych leadów po NIP (ceidg_cold.korekta) bez sieci.
Uruchom: python -m pytest -q test_leady.py"""
import csv, importlib, os, sys
import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import branze


@pytest.mark.parametrize("nazwa,kod,nazwa_pkd,oczekiwana", [
    # odmowy z 19–20.12: firmy z kodem „na zapas”, PKD główny z innej branży
    ("Anna Krzepowska", "6920Z", "Działalność rachunkowo-księgowa; doradztwo podatkowe", None),
    ("Solek Partner Sylwia Solnica", "7022Z", "", None),
    ("Zdzich Tyleda", "4332Z", "Zakładanie stolarki budowlanej", None),
    ("Detal Partner", "4778Z", "", None),
    # PKD główny pasuje
    ("Jan Kowalski", "4511Z", "", "komis samochodowy"),
    ("Jan Kowalski", "31.02.Z", "Produkcja mebli kuchennych", "kuchnie na wymiar"),
    ("Jan Kowalski", "86.95.Z", "Fizjoterapia", "fizjoterapia"),        # PKD 2025: po nazwie kodu
    ("Ewa Nowak", "8623Z", "", "kliniki stomatologiczne"),
    # kody szersze niż branża: potrzebna nazwa firmy
    ("Catering Smakosz", "5621Z", "", None),
    ("Dworek pod Lipami", "5621Z", "", "sale weselne"),
    ("Marek Nowak", "8622Z", "", None),
    ("Beauty Clinic Anna", "8622Z", "", "medycyna estetyczna"),
    ("Mechanik Jan", "4520Z", "", None),
    ("Auto Detailing Nowak", "4520Z", "", "detailing / oklejanie"),
    ("PPF Folie Kowalski", "4520Z", "", "oklejanie / ppf"),
    ("Elektryk Jan", "4321Z", "", None),
    ("Solar Jan", "4321Z", "", "fotowoltaika"),
    ("Moda Anna", "4771Z", "", None),
    ("Salon Ślubny Anna", "4771Z", "", "suknie ślubne"),
    # PKD główny spoza listy, ale nazwa wprost mówi o branży
    ("Kuchnie Nowak", "4120Z", "", "kuchnie na wymiar"),
    ("Ogrodzenia Kowalski", "2511Z", "", None),
    ("Laser Cut Jan", "2562Z", "", None),
])
def test_branza(nazwa, kod, nazwa_pkd, oczekiwana):
    assert branze.branza(nazwa, kod, nazwa_pkd) == oczekiwana


def test_branze_maja_sekwencje():
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "wysylka"))
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "wysylka", "wysylka.py"), encoding="utf-8").read()
    for b in [x[0] for x in branze.BRANZE] + ["oklejanie / ppf"]:
        assert f'"{b}":' in src, b


def test_pkd_glowny_formaty():
    assert branze.pkd_glowny({"pkdGlowny": {"kod": "56.21.Z", "nazwa": "X"}}) == ("5621Z", "X")
    assert branze.pkd_glowny({}) == ("", "")


def test_korekta_po_nip(tmp_path, monkeypatch):
    monkeypatch.setenv("STAN", str(tmp_path / "stan")); monkeypatch.setenv("WYNIK", str(tmp_path / "wynik"))
    monkeypatch.setenv("KOREKTA_WEJSCIE", str(tmp_path / "spr"))
    os.makedirs(tmp_path / "stan"); os.makedirs(tmp_path / "spr")
    import ceidg_cold as c
    importlib.reload(c)
    with open(tmp_path / "spr" / "1__leady_a.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, ["email", "firma", "branza", "nip"])
        w.writeheader()
        w.writerows([{"email": "a@x.pl", "firma": "Anna K", "branza": "sale weselne", "nip": "1111111111"},
                     {"email": "b@x.pl", "firma": "Jan", "branza": "remonty i wykończenia", "nip": "2222222222"},
                     {"email": "c@x.pl", "firma": "Ewa", "branza": "ogrody", "nip": "3333333333"}])
    odp = {"1111111111": {"firma": [{"nazwa": "Anna K", "status": "AKTYWNY", "pkdGlowny": {"kod": "6920Z"}}]},
           "2222222222": {"firma": [{"nazwa": "Jan", "status": "WYKRESLONY", "pkdGlowny": {"kod": "4120Z"}},
                                    {"nazwa": "Jan", "status": "AKTYWNY", "pkdGlowny": {"kod": "4334Z"}}]},
           "3333333333": None}                                       # CEIDG nie odpowiedział: zostaje na później
    monkeypatch.setattr(c, "ceidg", lambda s, p=None: odp[p["nip"]])
    lic = c.korekta(100)
    assert lic["odrzucone"] == 1 and lic["zgodne"] == 1 and lic["zostalo"] == 1, lic
    wyn = list(csv.DictReader(open(next((tmp_path / "wynik").glob("korekta_*.csv")), encoding="utf-8")))
    assert {r["email"]: r["branza"] for r in wyn} == {"a@x.pl": "", "b@x.pl": "remonty i wykończenia"}
    # drugi przebieg sprawdza tylko to, czego nie udało się sprawdzić
    for p in (tmp_path / "wynik").glob("*"):
        p.unlink()
    odp["3333333333"] = {"firma": [{"nazwa": "Ewa", "status": "AKTYWNY", "pkdGlowny": {"kod": "8130Z"}}]}
    assert c.korekta(100)["do_sprawdzenia"] == 1
