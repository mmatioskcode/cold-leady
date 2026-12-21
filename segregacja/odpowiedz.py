"""Ręczna odpowiedź na mail klienta z tej samej skrzynki, na którą przyszedł (w tym samym wątku).
Repo jest publiczne, więc adresu klienta nie podaje się jawnie: wejście ODP_HASH = sha256 adresu nadawcy (małe litery).
Szuka najnowszego maila od tego nadawcy w skrzynce zbiorczej (INBOX i foldery segregacji), odpisuje z adresu,
na który przyszedł (podpis DKIM), zapisuje kopię w „Wysłanych” tej skrzynki. Log = same liczby.
"""
import email, hashlib, os, re, sys, time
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


def main():
    h = os.environ["ODP_HASH"].strip().lower()
    tresc = os.environ["ODP_TRESC"].replace("\\n", "\n").strip() + "\n"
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
    raw = m.as_bytes(policy=policy.SMTP)
    raw = wy.podpisz_dkim(raw, nasz.split("@")[1])
    s = wy.polacz_smtp(k.get("smtp_host") or os.environ.get("SMTP_HOST"), int(k.get("smtp_port") or os.environ.get("SMTP_PORT", "465")),
                       nasz.split("@")[1])
    s.login(k["login"], k["haslo"])
    odbiorca = parseaddr(m["To"])[1]
    s.sendmail(nasz, [odbiorca], raw)
    s.quit()
    print("Wysłano: 1")
    try:
        im = sg.polacz(k)
        typ, lst = im.list()
        wysl = None
        for l in lst or []:
            t = l.decode(errors="ignore")
            if re.search(r"\\Sent", t):
                wysl = t.rsplit(" ", 1)[-1].strip('"')
        if wysl:
            im.append(sg.q(wysl), r"(\Seen)", None, raw)
            print("Kopia w Wysłanych: 1")
        im.logout()
    except Exception as e:
        print("Kopia w Wysłanych: błąd", type(e).__name__)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
