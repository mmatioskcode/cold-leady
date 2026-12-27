"""Segregacja skrzynki zbiorczej kontakt@getstykcompany.pl na 4 foldery:
  1-Systemowe       – odbicia, autoodpowiedzi, powiadomienia usług, nasze testy, podsumowania, reklamy do nas
  2-Odmowy          – ludzie, którzy odmawiają / każą nie pisać / wypisują się
  3-Wyslane-oferty  – nasze własne wysłane maile i szkice ofert z obsługi klienta
  4-Klienci         – ludzie zainteresowani, pytania, rozmowy, płatności

Przenosi tylko z INBOX i tylko wiadomości starsze niż MIN_WIEK_H godzin (domyślnie 12), żeby wysyłka i obsługa
odpowiedzi zdążyły je przeczytać (czytają INBOX po UID). Folderu Cold-wyslane (księga wysyłki) i spamu NIE rusza.
Repo jest publiczne: log zawiera tylko liczby.
Ludzkie odpowiedzi rozróżnia Claude Haiku (ANTHROPIC_API_KEY); bez klucza – reguły słownikowe.
"""
import datetime as dt
import email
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
MIN_WIEK_H = float(os.environ.get("MIN_WIEK_H") or 12)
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
                    r"nie jeste[śs]my|nie prowadz|kto u was|kto wam|sk[aą]d (ma(cie|sz)|wzi)|🤦)", re.I)

DEMO = re.compile(r"(popros[zę]|prosz[eę] (przygotowa|zrobi|o demo|wys[łl]a)|ch[eę]tnie|jestem zainteresowan|jeste[śs]my zainteresowan|"
                  r"^\s*tak\b|mo[żz]na zobaczy|zr[oó]bcie|przygotujcie)", re.I)

licz = {k: 0 for k in ("inbox", "za_mlode", "systemowe", "odmowy", "oferty", "klienci", "demo", "haiku", "przeklasyfikowane", "bledy")}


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
    t = re.split(r"(W dniu .{5,80} napisa[łl]|On .{5,80} wrote:|-----Original Message|Od: .{3,80}Wys[łl]ano:|> )", t)[0]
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
                    "odmowy (odmowa, brak zainteresowania, „nie robię/nie zajmuję się tym”, mail nie w ich branżę, sarkazm, pretensje, prośba o niepisanie/usunięcie, skarga), "
                    "demo (prosi o demo albo się na nie zgadza: tak, poproszę, proszę przygotować, chętnie zobaczę), "
                    "klienci (zainteresowanie, pytanie, prośba o ofertę/cenę/kontakt, umawianie rozmowy, cokolwiek co wymaga odpowiedzi handlowej), "
                    "systemowe (autoodpowiedź, powiadomienie, newsletter, reklama/oferta skierowana DO nas, spam, test)."),
            messages=[{"role": "user", "content": f"Od: {od}\nTemat: {temat}\n\n{tresc}"}])
        licz["haiku"] += 1
        s = "".join(b.text for b in r.content if getattr(b, "type", "") == "text").strip().lower()
        for k in ("odmowy", "demo", "klienci", "systemowe"):
            if k in s:
                return k
    except Exception as e:
        log("Haiku: błąd", type(e).__name__, str(getattr(e, "message", ""))[:200])
    return None


def reguly_systemowe(msg, nasze):
    """True, gdy na maila nie odpisujemy: powiadomienie naszej obsługi, nasz własny mail, test albo automat."""
    return klasyfikuj(msg, nasze, bez_ai=True) in ("systemowe", "oferty")


def klasyfikuj(msg, nasze, bez_ai=False):
    od = parseaddr(msg.get("From", ""))[1].lower()
    temat = dekoduj(msg.get("Subject", ""))
    lok, _, dom = od.partition("@")
    adresaci = {a.lower() for _, a in getaddresses(msg.get_all("To", []) + msg.get_all("Cc", [])) if a}

    # powiadomienia z naszej obsługi klienta
    if temat.startswith("[Styk"):
        if re.match(r"\[Styk #\d+\]", temat):
            return "oferty"
        if re.match(r"\[Styk( Z#\d+\] Płatność|\] Do Ciebie|\] Rozmowa)", temat):
            return "klienci"
        return "systemowe"
    # nasze własne maile (kopie wysłanych)
    if od in nasze:
        if adresaci - nasze:
            return "oferty"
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
    if ODMOWA.search(tr):          # jednoznaczne odmowy bez pytania modelu (Haiku potrafił wrzucić „nie robię kuchni” do Klientów)
        return "odmowy"
    k = zapytaj_haiku(od, temat, tr)
    if k:
        return k
    if ODMOWA.search(temat + " " + tr):
        return "odmowy"
    return "demo" if DEMO.search(tr) else "klienci"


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
    if ODPISUJ:
        import auto_odpowiedzi
        try:
            auto_odpowiedzi.odpisz(im, cele, konta, nasze, TRYB)
        except Exception as e:
            log("Odpowiedzi: przerwane", type(e).__name__)
    granica = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=MIN_WIEK_H)
    move = "MOVE" in [c.decode() if isinstance(c, bytes) else c for c in im.capabilities]
    zrodla = [("INBOX", None)]
    if PRZEKLASYFIKUJ:      # ponowna ocena maili już rozłożonych (np. po poprawce reguł)
        zrodla += [(cele[kat], kat) for kat in ("klienci", "odmowy", "systemowe", "demo")]
    for zrodlo, obecna in zrodla:
        typ, _ = im.select(q(zrodlo))
        if typ != "OK":
            log("Nie da się otworzyć", zrodlo)
            continue
        typ, d = im.uid("SEARCH", None, "NOT", "KEYWORD", "StykKopia")   # kopie naszych maili (watki.py) zostają przy rozmowie
        uids = (d[0] or b"").split()
        if obecna is None:
            licz["inbox"] = len(uids)
        wyniki = {kat: [] for kat in FOLDERY}
        daty = {}
        for i in range(0, len(uids), 500):
            typ, dd = im.uid("FETCH", b",".join(uids[i:i + 500]).decode(), "(UID INTERNALDATE)")
            for x in dd:
                t = x.decode(errors="ignore") if isinstance(x, bytes) else ""
                mu, md = re.search(r"UID (\d+)", t), re.search(r'INTERNALDATE "([^"]+)"', t)
                if mu and md:
                    daty[mu.group(1)] = dt.datetime.strptime(md.group(1).strip(), "%d-%b-%Y %H:%M:%S %z")
        for u in uids:
            uid = u.decode()
            if obecna is None and uid in daty and daty[uid] > granica:
                licz["za_mlode"] += 1
                continue
            try:
                typ, dd = im.uid("FETCH", uid, "(BODY.PEEK[HEADER] BODY.PEEK[TEXT]<0.20000>)")
                h, t = b"", b""
                for x in dd:
                    if isinstance(x, tuple):
                        if b"HEADER" in x[0]:
                            h = x[1]
                        else:
                            t = x[1]
                msg = email.message_from_bytes(h + b"\r\n" + t, policy=policy.default)
                kat = klasyfikuj(msg, nasze)
            except Exception as ex:
                log("Błąd klasyfikacji:", type(ex).__name__)
                licz["bledy"] += 1
                kat = obecna or "klienci"     # w razie wątpliwości lepiej, żeby człowiek zobaczył
            if kat == obecna:
                continue
            wyniki[kat].append(uid)
            licz[kat] += 1
            if obecna:
                licz["przeklasyfikowane"] += 1
        if TRYB == "segreguj":
            for kat, lst in wyniki.items():
                if lst:
                    przenies(im, lst, cele[kat], move)
    if os.environ.get("WATKI", "tak") == "tak":
        import watki
        try:
            watki.dolacz(im, cele, konta, nasze, TRYB)
        except Exception as e:
            log("Wątki: przerwane", type(e).__name__)
    if os.environ.get("RAPORT_PLIK"):
        raport(im, cele, os.environ["RAPORT_PLIK"])
    im.logout()
    log(f"Tryb: {TRYB}; INBOX: {licz['inbox']}, za młode (<{MIN_WIEK_H:g} h, zostają): {licz['za_mlode']}")
    for kat, nazwa in FOLDERY.items():
        log(f"  {nazwa}: {licz[kat]}")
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
