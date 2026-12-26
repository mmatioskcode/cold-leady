"""Ręczna odpowiedź na mail klienta z tej samej skrzynki, na którą przyszedł (w tym samym wątku).
Repo jest publiczne, więc adresu klienta nie podaje się jawnie: wejście ODP_HASH = sha256 adresu nadawcy (małe litery).
Szuka najnowszego maila od tego nadawcy w skrzynce zbiorczej (INBOX i foldery segregacji), odpisuje z adresu,
na który przyszedł (podpis DKIM), zapisuje kopię w „Wysłanych” tej skrzynki. Log = same liczby.
"""
import email, hashlib, json, os, re, subprocess, sys, time
from email import policy
from email.message import EmailMessage
from email.utils import formatdate, getaddresses, make_msgid, parseaddr

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "wysylka"))
sys.path.insert(0, os.path.dirname(__file__))
import segregacja as sg                     # noqa: E402
import wysylka as wy                        # noqa: E402


def znajdz(im, h, foldery):
    best = None
    for f in foldery:
        typ, _ = im.select(sg.q(f), readonly=True)
        if typ != "OK":
            continue
        typ, d = im.uid("SEARCH", None, "ALL")
        for u in (d[0] or b"").split():
            typ, dd = im.uid("FETCH", u.decode(), "(BODY.PEEK[HEADER.FIELDS (FROM)])")
            raw = next((x[1] for x in dd if isinstance(x, tuple)), b"")
            od = parseaddr(email.message_from_bytes(raw).get("From", ""))[1].lower()
            if hashlib.sha256(od.encode()).hexdigest() == h:
                typ, dd = im.uid("FETCH", u.decode(), "(BODY.PEEK[])")
                msg = email.message_from_bytes(next(x[1] for x in dd if isinstance(x, tuple)), policy=policy.default)
                t = email.utils.parsedate_to_datetime(msg.get("Date")).timestamp() if msg.get("Date") else 0
                if not best or t > best[0]:
                    best = (t, msg)
    return best[1] if best else None


def folder_wyslanych(im):
    typ, lst = im.list()
    for l in lst or []:
        t = l.decode(errors="ignore")
        if re.search(r"\\Sent", t):
            return t.rsplit(" ", 1)[-1].strip('"')
    return None


def podglad(k, h, org, plik):
    """Do zaszyfrowanego raportu: mail klienta + wszystko, co wysłaliśmy na jego adres z tej skrzynki."""
    wyn = {"klient": {"od": sg.dekoduj(org.get("From", "")), "do": sg.dekoduj(org.get("To", "")),
                      "temat": sg.dekoduj(org.get("Subject", "")), "data": org.get("Date", ""),
                      "tresc": sg.tekst_pelny(org, 5000)}, "wyslane": []}
    im = sg.polacz(k)
    wysl = folder_wyslanych(im)
    if wysl and im.select(sg.q(wysl), readonly=True)[0] == "OK":
        typ, d = im.uid("SEARCH", None, "ALL")
        for u in (d[0] or b"").split()[-300:]:
            typ, dd = im.uid("FETCH", u.decode(), "(BODY.PEEK[])")
            raw = next((x[1] for x in dd if isinstance(x, tuple)), b"")
            msg = email.message_from_bytes(raw, policy=policy.default)
            do = [a.lower() for _, a in getaddresses(msg.get_all("To", []))]
            if any(hashlib.sha256(a.encode()).hexdigest() == h for a in do):
                wyn["wyslane"].append({"temat": sg.dekoduj(msg.get("Subject", "")), "data": msg.get("Date", ""),
                                       "zalaczniki": [p.get_filename() for p in msg.iter_attachments()],
                                       "tresc": sg.tekst_pelny(msg, 4000)})
    im.logout()
    with open(plik, "w") as f:
        json.dump(wyn, f, ensure_ascii=False, indent=1)
    print("Wysłane do tego adresu:", len(wyn["wyslane"]))


def zalacznik():
    """Zaszyfrowany załącznik z repo (ODP_ZALACZNIK = ścieżka .enc), klucz AES z wejścia (maskowany w logu)."""
    sciezka, klucz = os.environ.get("ODP_ZALACZNIK", "").strip(), os.environ.get("ODP_ZALACZNIK_KLUCZ", "").strip()
    if not sciezka:
        return None
    dane = subprocess.run(["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-iter", "100000", "-in", sciezka,
                           "-pass", "env:ODP_ZALACZNIK_KLUCZ"], check=True, capture_output=True).stdout
    nazwa = os.environ.get("ODP_ZALACZNIK_NAZWA") or os.path.basename(sciezka)[:-4]
    return nazwa, dane


def main():
    h = os.environ["ODP_HASH"].strip().lower()
    tryb = os.environ.get("ODP_TRYB", "wyslij")
    tresc = os.environ.get("ODP_TRESC", "")
    if os.environ.get("ODP_TRESC_SZYFR", "").strip():
        # treść zaszyfrowana kluczem z wejścia zalacznik_klucz (maskowany), żeby imiona nie trafiały do publicznego logu
        tresc = subprocess.run(["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-iter", "100000", "-a", "-A",
                                "-pass", "env:ODP_ZALACZNIK_KLUCZ"], input=os.environ["ODP_TRESC_SZYFR"].strip().encode(),
                               check=True, capture_output=True).stdout.decode()
    tresc = tresc.replace("\\n", "\n").strip() + "\n"
    konta = sg.wczytaj_konta()
    po_adresie = {a.lower(): k for k in konta for a in [k["login"]] + list(k.get("nadawcy") or [])}
    zb = po_adresie[sg.SKRZYNKA]
    im = sg.polacz(zb)
    pref, _ = sg.prefiks_i_separator(im)
    org = znajdz(im, h, ["INBOX"] + [pref + n for n in sg.FOLDERY.values()])
    im.logout()
    if not org:
        print("Nie znaleziono maila od tego nadawcy")
        return 1
    adresaci = [a.lower() for _, a in getaddresses(org.get_all("To", []) + org.get_all("Cc", []))]
    nasz = next((a for a in adresaci if a in po_adresie and a != sg.SKRZYNKA), None) or \
        next((a for a in adresaci if a in po_adresie), None)
    if not nasz:
        print("Mail nie był skierowany na żadną z naszych skrzynek")
        return 1
    k = po_adresie[nasz]
    if tryb == "podglad":
        podglad(k, h, org, os.environ.get("RAPORT_PLIK", "raport.json"))
        return 0
    if not tresc.strip():
        print("Brak treści")
        return 1
    zal = zalacznik()
    temat = sg.dekoduj(org.get("Subject", ""))
    m = EmailMessage()
    m["From"] = f"{wy.NADAWCA_NAZWA} <{nasz}>"
    m["To"] = org.get("Reply-To") or org.get("From")
    m["Subject"] = temat if re.match(r"(?i)(re|odp):", temat) else "Re: " + temat
    m["Date"] = formatdate(localtime=True)
    m["Message-ID"] = make_msgid(domain=nasz.split("@")[1])
    if org.get("Message-ID"):
        m["In-Reply-To"] = org["Message-ID"]
        m["References"] = ((org.get("References") or "") + " " + org["Message-ID"]).strip()
    cyt = sg.tekst(org, 3000)
    kiedy = org.get("Date", "")
    m.set_content(tresc + f"\n{kiedy} {parseaddr(org.get('From'))[0] or ''} napisał(a):\n> " + cyt + "\n")
    if zal:
        m.add_attachment(zal[1], maintype="application", subtype="pdf" if zal[0].lower().endswith(".pdf") else "octet-stream",
                         filename=zal[0])
    raw = m.as_bytes(policy=policy.SMTP)
    raw = wy.podpisz_dkim(raw, nasz.split("@")[1])
    s = wy.polacz_smtp(k.get("smtp_host") or os.environ.get("SMTP_HOST"), int(k.get("smtp_port") or os.environ.get("SMTP_PORT", "465")),
                       nasz.split("@")[1])
    s.login(k["login"], k["haslo"])
    odbiorca = parseaddr(m["To"])[1]
    s.sendmail(nasz, [odbiorca], raw)
    s.quit()
    print("Wysłano: 1", "z załącznikiem" if zal else "")
    try:
        im = sg.polacz(k)
        wysl = folder_wyslanych(im)
        if wysl:
            im.append(sg.q(wysl), r"(\Seen)", None, raw)
            print("Kopia w Wysłanych: 1")
        im.logout()
    except Exception as e:
        print("Kopia w Wysłanych: błąd", type(e).__name__)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
