"""Branża firmy z CEIDG: z PKD GŁÓWNEGO (pkdGlowny) i nazwy firmy, nie z kodu, po którym firma się znalazła.

Wyszukiwarka CEIDG (`/firmy?pkd=...`) zwraca firmy, które mają dany kod WŚRÓD WSZYSTKICH swoich PKD. Jednoosobowe firmy
wpisują po kilkanaście-kilkadziesiąt kodów „na zapas”, więc np. biuro rachunkowe z 5621Z na liście dostawało mail
o sali weselnej. Tu decyduje PKD główny (z nazwą kodu, żeby działało też dla PKD 2025), a dla kodów szerszych niż branża
(katering, mechanicy, elektrycy, sklepy odzieżowe, lekarze specjaliści, stolarka budowlana) dodatkowo nazwa firmy.
Firma bez pasującej branży nie jest leadem (zamiast maila nie z jej branży).
"""
import re

OKLEJANIE = re.compile(r"oklej|foli[ae]|wrap|\bppf\b|przyciemn", re.I)


def _r(s):
    return re.compile(s, re.I) if s else None


# (branża, kody PKD głównego, wzór nazwy kodu PKD, wzór nazwy firmy, czy nazwa firmy wymagana przy pasującym PKD,
#  ścisły wzór nazwy firmy dla firm z PKD głównym spoza listy). Nazwy branż jak w BRANZA_SEKWENCJA (wysylka/wysylka.py).
BRANZE = [
    ("komis samochodowy", {"4511Z"}, _r(r"sprzeda\w*.{0,40}samochod"),
     _r(r"\bkomis|auto[ -]?handel|autohandel|samochod|\bcars?\b|\bmotors?\b"), False,
     _r(r"\bkomis|auto[ -]?handel|autohandel|sprzeda\w* samochod")),
    ("detailing / oklejanie", {"4520Z"}, _r(r"konserwacj\w*.{0,20}naprawa pojazd|naprawa pojazd\w* samochod"),
     _r(r"detailing|myjni|car[ -]?spa|auto[ -]?spa|polerow|ceramik|auto[ -]?kosmet|oklej|\bppf\b|car ?wrap|foli[ae]|przyciemn"), True,
     _r(r"detailing|car[ -]?spa|auto[ -]?spa|auto[ -]?kosmet|\bppf\b|car ?wrap|oklejani\w* (aut|samoch|pojazd)")),
    ("kuchnie na wymiar", {"3102Z"}, _r(r"mebli kuchennych"), _r(r"kuchni|kuchen|kitchen"), False,
     _r(r"\bkuchnie\b|meble kuchenne|kuchni na wymiar|studio kuchni|kitchen")),
    ("meble na wymiar", {"3109Z"}, _r(r"produkcja pozostałych mebli|produkcja mebli$"), _r(r"\bmebl|stolarstw|stolarni|stolarz"), False,
     _r(r"meble na (wymiar|zam[oó]wieni)|stolar\w* meblow|zabudow\w* meblow")),
    ("remonty i wykończenia", {"4331Z", "4333Z", "4334Z", "4339Z"},
     _r(r"tynkowani|posadzk|okładzin|malowani|szklenia|wykończeniow"),
     _r(r"remont|wykończ|wykoncz|glazur|malar|tynk|posadzk|flizar|płytkar|plytkar|gładzi|gladzi|adaptac"), False,
     _r(r"remont|wykończeni|wykonczeni|glazurnict|usługi malarskie|uslugi malarskie")),
    ("ogrody", {"8130Z"}, _r(r"zagospodarowani\w* teren\w* zieleni"),
     _r(r"ogrod|ogród|zieleń|zielen|garden|krajobraz|trawnik|nawadnian"), False,
     _r(r"\bogrod(y|ów|ow|nik|nict)|\bogród|teren\w* zielon|teren\w* zieleni|garden|architektur\w* krajobraz")),
    ("sale weselne", {"5621Z", "5610A", "5630Z", "5510Z", "5520Z", "6820Z"}, None,
     _r(r"\bsal[aiey]\b|wesel|bankiet|\bdw[oó]r|dworek|dworku|pałac|palac|zajazd|karczm|gościn|goscin|folwark|"
        r"przyjęć|przyjec|okolicznościow|okolicznosciow"), True,
     _r(r"sal[aiy] (weseln|bankiet)|dom (weselny|przyjęć|przyjec)|weseln")),
    ("salony meblowe", {"4759A"}, _r(r"sprzedaż detaliczna mebli"), _r(r"salon\w* mebl|\bmeble\b|meblow|\bmebli\b"), False,
     _r(r"salon\w* mebl|sklep\w* meblow|meble\b.{0,20}salon")),
    ("medycyna estetyczna", {"8622Z"}, None,
     _r(r"estetycz|aesthetic|beauty|dermatolog|derma|kosmetolog|botoks|botox|urody|odmładz|odmladz|\blaser|med[ -]?spa|\bskin"),
     True, _r(r"medycyn\w* estetyczn|klinik\w* (urody|estetyczn)|aesthetic")),
    ("kliniki stomatologiczne", {"8623Z"}, _r(r"dentyst|stomatolog"),
     _r(r"stomatolog|\bdent|dental|ortodon|implant|uśmiech|usmiech"), False,
     _r(r"stomatolog|\bdent|dental|ortodon")),
    ("schody", {"1623Z"}, None, _r(r"schod|stolar"), True, _r(r"\bschod")),
    ("suknie ślubne", {"4771Z", "4782Z", "1413Z"}, None,
     _r(r"ślub|slub|bridal|wedding|sukni|suknie|panna młoda|panny młodej|brid"), True,
     _r(r"suk\w* ślub|suk\w* slub|salon\w* ślub|salon\w* slub|bridal")),
    ("fizjoterapia", {"8690A", "8695Z"}, _r(r"fizjoterap"),
     _r(r"fizjo|rehabilit|physio|osteopat|terapi\w* manualn"), False,
     _r(r"fizjo|rehabilitac|physio|osteopat")),
    ("fotowoltaika", {"4321Z", "3511Z", "4322Z"}, None,
     _r(r"fotowolt|solar|\bpv\b|\boze\b|pomp\w* ciep|energi|słoneczn|slonecz|ekoenerg|green"), True,
     _r(r"fotowolt|solar|\bpv\b|\boze\b|pomp\w* ciep")),
    ("przedszkola", {"8510Z", "8891Z"}, _r(r"wychowani\w* przedszkoln"),
     _r(r"przedszkol|żłob|zlob|montessori|\bkids\b|maluch"), False,
     _r(r"przedszkol|żłob|zlob")),
]
NAZWA_BRANZY = {b[0]: b for b in BRANZE}


def kod(k):
    """'45.11.Z' / '4511Z' / {'kod': ...} -> '4511Z'."""
    if isinstance(k, dict):
        k = k.get("kod") or k.get("kodPkd") or ""
    return re.sub(r"[^0-9A-Z]", "", str(k or "").upper())


def pkd_glowny(det):
    """(kod, nazwa) PKD głównego z odpowiedzi CEIDG v3 (pkdGlowny: {kod, nazwa}); ('', '') gdy brak."""
    g = det.get("pkdGlowny") if isinstance(det, dict) else None
    if isinstance(g, dict):
        return kod(g), str(g.get("nazwa") or "")
    if isinstance(g, str):
        return kod(g), ""
    return "", ""


def _oklejanie(b, nazwa):
    return "oklejanie / ppf" if b == "detailing / oklejanie" and OKLEJANIE.search(nazwa) else b


def po_nazwie(nazwa):
    """Branża tylko z nazwy firmy, która wprost ją nazywa („Kuchnie Kowalski”), albo None."""
    for b, _, _, _, _, wz in BRANZE:
        if wz and wz.search(nazwa or ""):
            return _oklejanie(b, nazwa)
    return None


def branza(nazwa_firmy, kod_glowny, nazwa_pkd=""):
    """Branża z naszej listy albo None (firma nie jest leadem).
    1) PKD główny pasuje do branży (kod albo nazwa kodu) -> ta branża; dla kodów szerokich wymagana też pasująca nazwa firmy.
    2) PKD główny spoza listy -> branża tylko, gdy nazwa firmy wprost ją wskazuje („Kuchnie Kowalski”)."""
    nazwa_firmy = nazwa_firmy or ""
    k = kod(kod_glowny)
    for b, kody, wz_pkd, wz_nazwy, wymaga, _ in BRANZE:
        if k in kody or (wz_pkd and nazwa_pkd and wz_pkd.search(nazwa_pkd)):
            if wymaga and not wz_nazwy.search(nazwa_firmy):
                continue
            return _oklejanie(b, nazwa_firmy)
    return po_nazwie(nazwa_firmy)


def nazwa_moze_pasowac(nazwa, branza_segmentu):
    """Wstępny filtr po nazwie z listy wyników (bez pobierania szczegółów): False tylko gdy segment wymaga nazwy,
    a nazwa nie pasuje ani do niego, ani do żadnej innej branży."""
    b = NAZWA_BRANZY.get(branza_segmentu)
    if not b or not b[4] or not nazwa:
        return True
    return bool(b[3].search(nazwa)) or po_nazwie(nazwa) is not None
