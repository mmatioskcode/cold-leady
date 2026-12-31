"""Segregacja skrzynki zbiorczej kontakt@getstykcompany.pl (zasady Mateusza z 27.12):
  1-Systemowe       – odbicia, autoodpowiedzi, powiadomienia, nasze testy i maile, reklamy do nas
  2-Odmowy          – osoby, które odmówiły (ostatnia wiadomość = odmowa)
  3-Wyslane-oferty  – osoby, którym wysłaliśmy ofertę/wycenę (PDF albo cena w zł w naszym mailu)
  4-Klienci         – tylko osoby, które już są klientami (sha256 adresu w klienci_hash.txt) + powiadomienia o płatności
  Demo              – osoby, dla których robimy demo (prosiły / zgodziły się)
  INBOX             – pozostałe ludzkie odpowiedzi, w tym „zainteresowany” (obiekcja, cena, nie teraz, pytanie – NIE odmowa)
Folder wybierany dla OSOBY (wszystkie jej maile i kopie naszych maili do niej razem). Kategoria każdej wiadomości
zapisana w słowie kluczowym IMAP StykK<kat>, żeby nie pytać modelu dwa razy.
Kopie z innych skrzynek (adres naszej innej skrzynki w To) przenosi od razu – oryginał leży w tamtej skrzynce.
Maile adresowane tylko do skrzynki zbiorczej przenosi po MIN_WIEK_H h (domyślnie 6; wysyłka czyta INBOX po UID,
a w nocy przebieg wysyłki jest najwyżej co ~5 h). Folderu Cold-wyslane (księga wysyłki) i spamu NIE rusza.
Repo jest publiczne: log zawiera tylko liczby.
Ludzkie odpowiedzi rozróżnia Claude Haiku (ANTHROPIC_API_KEY); bez klucza – reguły słownikowe.
"""
import datetime as dt
import email
import hashlib
import imaplib
import json
import os
import re
import ssl
import sys
from email import policy
from email.header import decode_header, make_header
from email.utils import getaddresses, parseaddr

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "wysylka"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
SKRZYNKA = os.environ.get("SKRZYNKA", "kontakt@getstykcompany.pl").strip().lower()
IMAP_HOST = os.environ.get("IMAP_HOST", "imap.dpoczta.pl")
MIN_WIEK_H = float(os.environ.get("MIN_WIEK_H") or 6)
TRYB = os.environ.get("TRYB", "segreguj")
ODPISUJ = os.environ.get("ODPISUJ", "tak") == "tak"
PRZEKLASYFIKUJ = os.environ.get("PRZEKLASYFIKUJ", "nie") == "tak"          # podglad = tylko liczy, segreguj = przenosi
MODEL = os.environ.get("MODEL_KLASYFIKACJI", "claude-haiku-5-5")
NASZE_DOMENY_TESTOWE = ("stykcompany.pl",)          # firmowa domena Mateusza: tu tylko testy
TESTOWE_ADRESY = {a.strip().lower() for a in os.environ.get("TESTOWE_ADRESY", "styknfc@gmail.com").split(",") if a.strip()}

FOLDERY = {"systemowe": "1-Systemowe", "odmowy": "2-Odmowy", "oferty": "3-Wyslane-oferty", "klienci": "4-Klienci", "demo": "Demo"}

SYSTEM_NADAWCA = re.compile(r"^(mailer-daemon|postmaster|no-?reply|do-?not-?reply|noreply|notifications?|powiadomienia|"
                            r"bounce|bounces|alert|alerts|info@dhosting|newsletter|marketing|support@)", re.I)
SYSTEM_DOMENY = re.compile(r"(^|\.)(dhosting\.pl|dpoczta\.pl|dpanel\.pl|github\.com|google\.com|googlemail\.com|cloudflare\.com|"
                           r"mail-tester\.com|anthropic\.com|domena\.pl|az\.pl|lh\.pl|home\.pl|facebookmail\.com|linkedin\.com)$", re.I)
AUTO_TEMAT = re.compile(r"(automatyczn|autoodpowied|auto-?reply|autorespon|out of office|nieobecn|urlop|vacation|abwesen|"
                        r"undeliver|niedostarcz|delivery status|failure notice|returned mail|zwrot|mail delivery|"
                        r"nie można dostarczyć|delivery has failed|zostało dostarczone|read receipt|przeczytan|zg[łl]oszeni[ea] (nr|#)|"
                        r"\[[A-Z]{2,6}#\d+\]|ticket|dzi[eę]kujemy za (zg[łl]oszenie|wiadomo[śs][ćc]|kontakt))", re.I)
ODMOWA = re.compile(r"(nie jeste[śs]my zainteresowan|nie jestem zainteresowan|nie interesuje|nie dzi[eę]kuj|dzi[eę]kuj[eę],? nie|"
                    r"nie potrzebuj|nie pisz|prosz[eę] nie pisa|prosz[eę] o nie|wypisz|usu[nń] (m[oó]j|nasz)|rodo|"
                    r"spam|nie wyra[żz]am zgody|zg[łl]osz[eę]|mamy ju[żz] stron|nie skorzystam|nie, dzi|bez odbioru|"
                    r"nie rob[ię]|nie zajmuj|nie posiadam|nie mam (sali|firmy|takiej)|nie dotyczy|pomy[łl]k|"
                    r"nie jeste[śs]my|nie prowadz|kto u was|kto wam|sk[aą]d (ma(cie|sz)|wzi)|🤦|przesta[ćcn]\w* (do mnie |do nas )?pisa|"
                    r"posiadam(y)? (ju[żz] )?stron|mam(y)? (ju[żz] )?stron|emeryt|gdybym potrzebowa|nie organizuj|"
                    r"nie skorzystamy|nie jest nam potrzebn|nie potrzebujemy)", re.I)

DEMO = re.compile(r"(popros[zę]|prosz[eę] (przygotowa|zrobi|o demo|wys[łl]a)|ch[eę]tnie|jestem zainteresowan|jeste[śs]my zainteresowan|"
                  r"^\s*(tak|так)\b|mo[żz]na zobaczy|zr[oó]bcie|przygotujcie)", re.I)

licz = {k: 0 for k in ("inbox", "za_mlode", "systemowe", "odmowy", "oferty", "klienci", "demo", "inne", "haiku", "przeklasyfikowane",
                       "bledy", "osoby", "zainteresowani")}
LUDZKIE = ("odmowy", "demo", "inne", "zainteresowany")
# choć trochę otwarci (obiekcja, cena, nie teraz, pytanie) – takich nigdy nie chowamy w Odmowach
ZAINTERES = re.compile(r"(pozytywnie|porozmawia|zadzwo|telefoniczn|kontakt telefon|ile (to |by )?kosztuj|koszt|cen[ayięo]\b|cenni|"
                       r"wycen|bud[żz]et|drogo|tani|nie teraz|na razie nie|na dzie[ńn] dzisiejszy|w przysz[łl]o|p[óo][źz]niej|"
                       r"po nowym roku|po [śs]wi[ęe]tach|wiosn|jak (to )?dzia[łl]a|co (by|to) (obejmuje|zawiera)|\?)", re.I)
# odmowy, przy których żadne „?” ani „koszt” nie otwierają furtki (sarkazm, wypisz, skarga)
TWARDA_ODMOWA = re.compile(r"(🤦|kto u was|kto wam|sk[aą]d (ma(cie|sz)|wzi)|usu[nń]|nie pisa|nie pisz|przesta[ćcn]\w* (do mnie |do nas )?pisa|"
                           r"spam|wypisz|rodo|nie wyra[żz]am zgody|zg[łl]osz[eę])", re.I)
FLAGA_KAT = "StykK"                     # + kategoria, np. StykKdemo
CENA = re.compile(r"\d[\d\s\u00a0]*\s?(zł|zl|pln)\b", re.I)


def klienci_hash():
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "klienci_hash.txt")) as f:
            return {l.strip().lower() for l in f if re.fullmatch(r"[0-9a-f]{64}", l.strip().lower())}
    except OSError:
        return set()


def log(*a):
    print(*a, flush=True)


def dekoduj(v):
    try:
        return str(make_header(decode_header(v or "")))
    except Exception:
        return v or ""


def wczytaj_konta():
    konta = json.loads(os.environ.get("KONTA_JSON") or "[]")
    wspolne = os.environ.get("KONTA_HASLO", "").strip()
    for k in konta:
        if not k.get("haslo") and wspolne:
            k["haslo"] = wspolne
    return konta


def polacz(k):
    host = k.get("imap_host") or IMAP_HOST
    try:
        im = imaplib.IMAP4_SSL(host, 993, ssl_context=ssl.create_default_context(), timeout=60)
    except (ssl.SSLError, OSError):
        im = imaplib.IMAP4(host, 143, timeout=60)
        im.starttls(ssl_context=ssl.create_default_context())
    im.login(k["login"], k["haslo"])
    return im


def prefiks_i_separator(im):
    pref, sep = "", "."
    try:
        typ, ns = im.namespace()
        s = ns[0].decode(errors="ignore") if ns and isinstance(ns[0], bytes) else str(ns[0] if ns else "")
        m = re.match(r'\s*\(\(\s*"([^"]*)"\s+"([^"]*)"', s)
        if typ == "OK" and m:
            pref, sep = m.group(1), m.group(2) or "."
    except Exception:
        pass
    return pref, sep


def q(f):
    return '"' + f.replace('"', '') + '"'


def tekst_pelny(msg, ile=4000):
    return tekst(msg, ile, z_cytatem=True)


def tekst(msg, ile=1500, z_cytatem=False):
    czesci = []
    for cz in msg.walk():
        if cz.get_content_maintype() == "multipart" or cz.get_filename():
            continue
        if cz.get_content_type() in ("text/plain", "text/html"):
            try:
                t = cz.get_content()
            except Exception:
                t = (cz.get_payload(decode=True) or b"").decode("utf-8", "ignore")
            if cz.get_content_type() == "text/html":
                t = re.sub(r"(?s)<(script|style).*?</\1>", " ", t)
                t = re.sub(r"<[^>]+>", " ", t)
            czesci.append(t)
            if cz.get_content_type() == "text/plain":
                break
    t = re.sub(r"\s+", " ", " ".join(czesci))
    # tylko świeża część (bez cytatu naszego maila)
    if z_cytatem:
        return t[:ile]
    t = re.split(r"(W dniu .{5,80} napisa[łl]|Dnia .{5,80} napisa[łl]|On .{5,80} wrote:|-----Original Message|Od: .{3,80}Wys[łl]ano:|"
                 r"Wiadomo[śs][ćc] napisana przez|u[żz]ytkownik .{3,80} napisa[łl]|Mateusz Lech|kontakt@\w*stykcompany|> )", t)[0]
    return t[:ile]


def zapytaj_haiku(od, temat, tresc):
    klucz = os.environ.get("ANTHROPIC_API_KEY")
    if not klucz:
        return None
    try:
        import anthropic
        c = anthropic.Anthropic(api_key=klucz)
        r = c.messages.create(
            model=MODEL, max_tokens=1000, output_config={"effort": "low"},
            system=("Klasyfikujesz maile przychodzące do agencji robiącej strony WWW, która wysyła cold maile z propozycją "
                    "darmowego demo strony. Odpowiedz JEDNYM słowem: "
                    "odmowy (TYLKO jasna, ostateczna odmowa bez furtki: nie jestem zainteresowany, nie potrzebuję, mamy już stronę, "
                    "nie robię tego, mail nie w ich branżę, sarkazm, pretensje, prośba o niepisanie/usunięcie, skarga), "
                    "zainteresowany (choć trochę otwarty: obiekcja co do ceny lub kosztów utrzymania, „nie teraz/może później”, "
                    "pytanie, prośba o telefon/rozmowę/wycenę/ofertę, pozytywne nastawienie z wątpliwościami – w razie wątpliwości wybierz to), "
                    "demo (prosi o demo albo się na nie zgadza: tak, poproszę, proszę przygotować, chętnie zobaczę), "
                    "inne (samo podziękowanie albo potwierdzenie bez treści), "
                    "systemowe (autoodpowiedź, powiadomienie, newsletter, reklama/oferta skierowana DO nas, spam, test)."),
            messages=[{"role": "user", "content": f"Od: {od}\nTemat: {temat}\n\n{tresc}"}])
        licz["haiku"] += 1
        s = "".join(b.text for b in r.content if getattr(b, "type", "") == "text").strip().lower()
        for rdzen, k in (("zainter", "zainteresowany"), ("odmow", "odmowy"), ("demo", "demo"), ("inn", "inne"),
                         ("system", "systemowe")):
            if rdzen in s:         # model pisze czasem „odmowa” zamiast „odmowy”
                return k
    except Exception as e:
        log("Haiku: błąd", type(e).__name__, str(getattr(e, "message", ""))[:200])
    return None


def reguly_systemowe(msg, nasze):
    """True, gdy na maila nie odpisujemy: powiadomienie naszej obsługi, nasz własny mail, test albo automat."""
    return klasyfikuj(msg, nasze, bez_ai=True) != "czlowiek"


def klasyfikuj(msg, nasze, bez_ai=False):
    od = parseaddr(msg.get("From", ""))[1].lower()
    temat = dekoduj(msg.get("Subject", ""))
    lok, _, dom = od.partition("@")
    adresaci = {a.lower() for _, a in getaddresses(msg.get_all("To", []) + msg.get_all("Cc", [])) if a}

    # powiadomienia z naszej obsługi klienta
    if temat.startswith("[Styk"):
        if re.match(r"\[Styk Z#\d+\] Płatność", temat):
            return "klienci"
        if re.match(r"\[Styk\] (Do Ciebie|Rozmowa)", temat):
            return "inbox"            # do Mateusza – zostaje w Odebranych
        return "systemowe"
    # nasze własne maile (kopie wysłanych, szkice)
    if od in nasze:
        return "systemowe"
    if od in TESTOWE_ADRESY or any(dom == d or dom.endswith("." + d) for d in NASZE_DOMENY_TESTOWE):
        return "systemowe"
    if (msg.get_content_type() == "multipart/report" or SYSTEM_NADAWCA.match(lok) or SYSTEM_DOMENY.search(dom)
            or (msg.get("Auto-Submitted", "no").strip().lower() != "no")
            or msg.get("X-Autoreply") or msg.get("X-Autorespond")
            or (msg.get("Precedence") or "").strip().lower() in ("auto_reply", "bulk", "junk", "list")
            or msg.get("List-Unsubscribe") or AUTO_TEMAT.search(temat)):
        return "systemowe"
    if bez_ai:
        return "czlowiek"
    tr = tekst(msg)
    pierwsza = next((l for l in tr.strip().splitlines() if l.strip()), "")
    pierwsza = re.split(r"\s+(pon|wt|śr|czw|pt|sob|niedz|пн|вт|ср|чт|пт|сб|нд|mon|tue|wed|thu|fri|sat|sun)[a-zа-яę.]*,?\s+\d", pierwsza, 1, flags=re.I)[0]
    if re.fullmatch(r"\W*(tak|так|poproszę|poprosze|chętnie|chetnie)\W*", pierwsza.strip(), re.I):
        return "demo"             # samo „tak” na pytanie o darmowe demo (Haiku brał „Так” za systemowe)
    if re.fullmatch(r"\W*(dzi[eę]kuj[eę]|dzi[eę]kujemy|dzi[eę]ki|ok|okej|super|świetnie|spoko)\W*", pierwsza.strip(), re.I):
        return "inne"             # samo podziękowanie (np. za obietnicę demo) to nie odmowa
    if TWARDA_ODMOWA.search(tr):
        return "odmowy"
    otwarty = bool(ZAINTERES.search(tr))
    if ODMOWA.search(tr) and not otwarty:   # jednoznaczne odmowy bez pytania modelu
        return "odmowy"
    k = zapytaj_haiku(od, temat, tr)
    if k == "odmowy" and otwarty:
        return "zainteresowany"   # lepiej, żeby Mateusz zobaczył o jedną osobę za dużo niż przegapił klienta
    if k:
        return k
    if otwarty:
        return "zainteresowany"
    if ODMOWA.search(temat + " " + tr):
        return "odmowy"
    return "demo" if DEMO.search(tr) else "inne"


def przenies(im, uids, cel, move):
    for i in range(0, len(uids), 200):
        zbior = ",".join(uids[i:i + 200])
        if move:
            typ, _ = im.uid("MOVE", zbior, q(cel))
            if typ == "OK":
                continue
        typ, _ = im.uid("COPY", zbior, q(cel))
        if typ != "OK":
            raise RuntimeError("COPY")
        im.uid("STORE", zbior, "+FLAGS.SILENT", r"(\Deleted)")
    if not move:
        im.expunge()


def raport(im, cele, plik):
    """Szczegóły (nadawca, temat, data, początek treści) z folderów Klienci i Odmowy oraz z INBOX – do pliku,
    który workflow szyfruje kluczem publicznym z wejścia raport_klucz. Nic z tego nie trafia do logu."""
    wyn = {}
    for nazwa, f in (("Demo", cele["demo"]), ("4-Klienci", cele["klienci"]), ("2-Odmowy", cele["odmowy"]), ("INBOX", "INBOX"),
                     ("3-Wyslane-oferty", cele["oferty"]), ("1-Systemowe", cele["systemowe"])):
        wyn[nazwa] = []
        typ, _ = im.select(q(f), readonly=True)
        if typ != "OK":
            continue
        typ, d = im.uid("SEARCH", None, "ALL")
        for u in (d[0] or b"").split()[-200:]:
            typ, dd = im.uid("FETCH", u.decode(), "(BODY.PEEK[HEADER] BODY.PEEK[TEXT]<0.20000>)")
            h, t = b"", b""
            for x in dd:
                if isinstance(x, tuple):
                    if b"HEADER" in x[0]:
                        h = x[1]
                    else:
                        t = x[1]
            try:
                msg = email.message_from_bytes(h + b"\r\n" + t, policy=policy.default)
                wyn[nazwa].append({"od": dekoduj(msg.get("From", "")), "do": dekoduj(msg.get("To", "")),
                                   "temat": dekoduj(msg.get("Subject", "")), "data": msg.get("Date", ""),
                                   "tresc": tekst(msg, 1500 if nazwa != "1-Systemowe" else 200),
                                   "z_cytatem": tekst_pelny(msg, 5000) if nazwa in ("Demo", "4-Klienci") else ""})
            except Exception as e:
                wyn[nazwa].append({"blad": type(e).__name__})
    if ODPISUJ:
        import auto_odpowiedzi
        wyn["ODPOWIEDZI"] = auto_odpowiedzi.raport
    with open(plik, "w") as f:
        json.dump(wyn, f, ensure_ascii=False, indent=1)

def naglowki(im, uids, pola="FROM TO CC DATE"):
    """{uid: (flagi bytes, Message z nagłówkami, INTERNALDATE)} dla podanych UID w zaznaczonym folderze."""
    wyn = {}
    for i in range(0, len(uids), 200):
        typ, dd = im.uid("FETCH", b",".join(uids[i:i + 200]).decode(), f"(UID FLAGS INTERNALDATE BODY.PEEK[HEADER.FIELDS ({pola})])")
        for x in dd or []:
            if not isinstance(x, tuple):
                continue
            meta = x[0].decode(errors="ignore")
            mu = re.search(r"UID (\d+)", meta)
            if not mu:
                continue
            md = re.search(r'INTERNALDATE "([^"]+)"', meta)
            data = dt.datetime.strptime(md.group(1).strip(), "%d-%b-%Y %H:%M:%S %z") if md else None
            mf = re.search(r"FLAGS \(([^)]*)\)", meta)
            wyn[mu.group(1)] = ((mf.group(1) if mf else ""), email.message_from_bytes(x[1], policy=policy.default), data)
    return wyn


def kat_z_flag(flagi):
    m = re.search(FLAGA_KAT + r"(odmowy|demo|inne|zainteresowany)\b", flagi)
    return m.group(1) if m else None


def mozna_ruszyc(h, data, granica):
    """Kopia z innej naszej skrzynki (oryginał leży tam) – od razu; mail tylko do skrzynki zbiorczej – po MIN_WIEK_H."""
    adresaci = {a.lower() for _, a in getaddresses([str(x) for x in h.get_all("To", []) + h.get_all("Cc", [])])}
    if any(a.startswith("kontakt@") and a != SKRZYNKA and "stykcompany" in a for a in adresaci):
        return True
    return data is None or data <= granica


def otaguj(im, cele, nasze, move):
    """Krok 1: każda nowa wiadomość dostaje kategorię. Automaty → 1-Systemowe, płatności → 4-Klienci,
    ludzkie → słowo kluczowe StykK<kat> (folder wybiera potem po_osobach)."""
    granica = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=MIN_WIEK_H)
    zrodla = ["INBOX"] + [cele[k] for k in ("demo", "oferty", "klienci", "odmowy")]
    if PRZEKLASYFIKUJ:
        zrodla.append(cele["systemowe"])
    for zrodlo in zrodla:
        if im.select(q(zrodlo))[0] != "OK":
            continue
        warunki = ["NOT", "KEYWORD", "StykKopia"]
        if not PRZEKLASYFIKUJ:      # przeklasyfikuj = oceń od nowa także wiadomości z nadaną kategorią
            warunki += sum((["NOT", "KEYWORD", FLAGA_KAT + k] for k in LUDZKIE), [])
        typ, d = im.uid("SEARCH", None, *warunki)
        uids = (d[0] or b"").split()
        if zrodlo == "INBOX":
            licz["inbox"] = len(uids)
        przenies_do = {"systemowe": [], "klienci": [], "INBOX": []}
        for uid, (flagi, h, data) in naglowki(im, uids).items():
            if zrodlo == "INBOX" and not mozna_ruszyc(h, data, granica):
                licz["za_mlode"] += 1
                continue
            try:
                typ, dd = im.uid("FETCH", uid, "(BODY.PEEK[HEADER] BODY.PEEK[TEXT]<0.20000>)")
                hh, t = b"", b""
                for x in dd:
                    if isinstance(x, tuple):
                        if b"HEADER" in x[0]:
                            hh = x[1]
                        else:
                            t = x[1]
                msg = email.message_from_bytes(hh + b"\r\n" + t, policy=policy.default)
                kat = klasyfikuj(msg, nasze)
            except Exception as ex:
                log("Błąd klasyfikacji:", type(ex).__name__)
                licz["bledy"] += 1
                continue
            if kat in LUDZKIE:
                if TRYB == "segreguj" and kat_z_flag(flagi) != kat:
                    stare = [FLAGA_KAT + k for k in LUDZKIE if k != kat]
                    im.uid("STORE", uid, "-FLAGS", "(" + " ".join(stare) + ")")
                    im.uid("STORE", uid, "+FLAGS", "(" + FLAGA_KAT + kat + ")")
                if zrodlo == cele["systemowe"]:
                    przenies_do["INBOX"].append(uid)      # człowiek wzięty kiedyś za automat – folder wybierze po_osobach
            elif kat in przenies_do and zrodlo != cele[kat]:
                przenies_do[kat].append(uid)
                licz[kat] += 1
        if TRYB == "segreguj":
            for kat, lst in przenies_do.items():
                if lst:
                    przenies(im, lst, cele.get(kat, kat), move)


def dostal_oferte(konto, klient, cache):
    """Czy w Wysłanych / księdze naszej skrzynki jest mail do tej osoby z PDF-em albo ceną w zł."""
    if (konto["login"], klient) in cache:
        return cache[(konto["login"], klient)]
    wynik = False
    try:
        im = cache.setdefault(("im", konto["login"]), polacz(konto))
        typ, lst = im.list()
        for l in lst or []:
            t = l.decode(errors="ignore") if isinstance(l, bytes) else str(l)
            if not re.search(r"\\Sent", t):
                continue
            if im.select(q(t.rsplit(" ", 1)[-1].strip('"')), readonly=True)[0] != "OK":
                continue
            typ, d = im.uid("SEARCH", None, "TO", '"' + klient + '"')
            for u in (d[0] or b"").split():
                typ, dd = im.uid("FETCH", u.decode(), "(BODY.PEEK[])")
                raw = next((x[1] for x in dd if isinstance(x, tuple)), b"")
                m = email.message_from_bytes(raw, policy=policy.default)
                if any((p.get_filename() or "").lower().endswith(".pdf") for p in m.iter_attachments()) or \
                        CENA.search(tekst(m, 4000)):
                    wynik = True
                    break
    except Exception as e:
        log("Oferta: błąd sprawdzania", type(e).__name__)
    cache[(konto["login"], klient)] = wynik
    return wynik


def po_osobach(im, cele, konta, nasze, move):
    """Krok 2: folder dla każdej osoby; wszystkie jej maile i kopie naszych maili do niej trafiają razem."""
    granica = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=MIN_WIEK_H)
    po_adresie = {a.lower(): k for k in konta for a in [k["login"]] + list(k.get("nadawcy") or [])}
    klienci = klienci_hash()
    foldery = ["INBOX"] + [cele[k] for k in ("demo", "oferty", "klienci", "odmowy")]
    osoby = {}          # adres -> lista (folder, uid, kat, data, nasz, można)
    kopie = {}          # adres klienta -> lista (folder, uid)
    for f in foldery:
        if im.select(q(f), readonly=True)[0] != "OK":
            continue
        typ, d = im.uid("SEARCH", None, "OR", "OR", "OR", "KEYWORD", FLAGA_KAT + "odmowy", "KEYWORD", FLAGA_KAT + "demo",
                        "KEYWORD", FLAGA_KAT + "inne", "KEYWORD", FLAGA_KAT + "zainteresowany")
        for uid, (flagi, h, data) in naglowki(im, (d[0] or b"").split()).items():
            od = parseaddr(str(h.get("From", "")))[1].lower()
            adresaci = [a.lower() for _, a in getaddresses([str(x) for x in h.get_all("To", []) + h.get_all("Cc", [])])]
            nasz = next((a for a in adresaci if a in po_adresie and a != SKRZYNKA), None) or \
                next((a for a in adresaci if a in po_adresie), None)
            try:
                kiedy = email.utils.parsedate_to_datetime(str(h.get("Date"))) if h.get("Date") else data
            except Exception:
                kiedy = data
            osoby.setdefault(od, []).append((f, uid, kat_z_flag(flagi), kiedy, nasz,
                                             f != "INBOX" or mozna_ruszyc(h, data, granica)))
        if True:
            typ, d = im.uid("SEARCH", None, "KEYWORD", "StykKopia")
            for uid, (flagi, h, data) in naglowki(im, (d[0] or b"").split(), "TO").items():
                for _, a in getaddresses([str(x) for x in h.get_all("To", [])]):
                    kopie.setdefault(a.lower(), []).append((f, uid))
    cache = {}
    ruchy = {}          # (z, do) -> [uid]
    for od, lista in osoby.items():
        licz["osoby"] += 1
        lista.sort(key=lambda x: x[3].timestamp() if x[3] else 0)
        kats = [x[2] for x in lista]
        nasz = next((x[4] for x in reversed(lista) if x[4]), None)
        if hashlib.sha256(od.encode()).hexdigest() in klienci:
            cel = cele["klienci"]
        elif kats[-1] == "odmowy" and "zainteresowany" not in kats[-2:]:
            cel = cele["odmowy"]
        elif "demo" in kats:
            cel = cele["demo"]
        elif nasz and dostal_oferte(po_adresie[nasz], od, cache):
            cel = cele["oferty"]
        else:
            cel = "INBOX"
        kat_licz = {cele[k]: k for k in ("klienci", "odmowy", "demo", "oferty")}.get(cel, "inne")
        if cel == "INBOX" and "zainteresowany" in kats:
            licz["zainteresowani"] += 1
        licz[kat_licz] += 1
        for f, uid, _, _, _, mozna in lista:
            if f != cel and mozna:
                ruchy.setdefault((f, cel), []).append(uid)
        # kopie naszych maili idą za osobą, także do INBOX: wysyłka przeczyta je jako „odpowiedź” tej osoby,
        # ale ona już odpisała (kopie powstają tylko dla osób z ludzką odpowiedzią), więc nic się nie zmienia
        for f, uid in kopie.get(od, []):
            if f != cel:
                ruchy.setdefault((f, cel), []).append(uid)
    for k, v in cache.items():
        if k[0] == "im":
            try:
                v.logout()
            except Exception:
                pass
    if TRYB == "segreguj":
        for (z, do), uids in ruchy.items():
            if im.select(q(z))[0] == "OK":
                przenies(im, uids, do, move)
                licz["przeklasyfikowane"] += len(uids)


def main():
    konta = wczytaj_konta()
    k = next((x for x in konta if x["login"].lower() == SKRZYNKA), None)
    if not k:
        log("Brak skrzynki zbiorczej w KONTA_JSON")
        return 1
    nasze = {a.lower() for x in konta for a in [x["login"]] + list(x.get("nadawcy") or [])}
    im = polacz(k)
    pref, sep = prefiks_i_separator(im)
    cele = {kat: pref + nazwa for kat, nazwa in FOLDERY.items()}
    for f in cele.values():
        if TRYB == "segreguj":
            im.create(q(f))          # „już istnieje” nie przeszkadza
        try:
            typ, odp = im.subscribe(q(f))    # bez subskrypcji webmail (Roundcube) nie pokazuje folderu
            log("SUBSCRIBE", f, typ)
        except Exception as e:
            log("SUBSCRIBE", f, "błąd", type(e).__name__, str(e)[:120])
    for kom in ("list", "lsub"):
        typ, lst = getattr(im, kom)()
        log(kom.upper() + ":", " | ".join((x.decode(errors="ignore") if isinstance(x, bytes) else str(x)) for x in lst or []))
    if TRYB == "segreguj":
        import odpowiedzi_crm
        try:
            odpowiedzi_crm.wyslij(im, cele, konta)      # przed automatem: komu odpisał człowiek, temu automat już nie odpisuje
        except Exception as e:
            log("Odpowiedzi z CRM: przerwane", type(e).__name__)
    if ODPISUJ:
        import auto_odpowiedzi
        try:
            auto_odpowiedzi.odpisz(im, cele, konta, nasze, TRYB)
        except Exception as e:
            log("Odpowiedzi: przerwane", type(e).__name__)
    move = "MOVE" in [c.decode() if isinstance(c, bytes) else c for c in im.capabilities]
    otaguj(im, cele, nasze, move)
    po_osobach(im, cele, konta, nasze, move)
    if os.environ.get("WATKI", "tak") == "tak":
        import watki
        try:
            watki.dolacz(im, cele, konta, nasze, TRYB)
        except Exception as e:
            log("Wątki: przerwane", type(e).__name__)
    if TRYB == "segreguj" and os.environ.get("CRM", "tak") == "tak":
        import crm
        try:
            crm.synchronizuj(im, cele, nasze)        # tylko odczyt skrzynki; błąd CRM nie zatrzymuje segregacji
        except Exception as e:
            log("CRM: przerwane", type(e).__name__)
    if os.environ.get("RAPORT_PLIK"):
        raport(im, cele, os.environ["RAPORT_PLIK"])
    im.logout()
    log(f"Tryb: {TRYB}; INBOX: {licz['inbox']}, za młode (<{MIN_WIEK_H:g} h, zostają): {licz['za_mlode']}, osoby: {licz['osoby']}")
    for kat, nazwa in FOLDERY.items():
        log(f"  {nazwa}: {licz[kat]}")
    log(f"  INBOX (inne ludzkie): {licz['inne']}, w tym zainteresowani: {licz['zainteresowani']}")
    log(f"Klasyfikacje Haiku: {licz['haiku']}, przeklasyfikowane: {licz['przeklasyfikowane']}, błędy: {licz['bledy']}")
    s = os.environ.get("GITHUB_STEP_SUMMARY")
    if s:
        with open(s, "a") as f:
            f.write(f"### Segregacja skrzynki ({TRYB})\n\n| Folder | Wiadomości |\n|---|---|\n")
            for kat, nazwa in FOLDERY.items():
                f.write(f"| {nazwa} | {licz[kat]} |\n")
            f.write(f"| zostały w INBOX (młodsze niż {MIN_WIEK_H:g} h) | {licz['za_mlode']} |\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
