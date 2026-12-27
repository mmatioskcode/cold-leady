"""Pełne rozmowy w skrzynce zbiorczej: przy każdej ludzkiej odpowiedzi (INBOX, Demo, 3-Wyslane-oferty, 4-Klienci, 2-Odmowy)
dokłada kopie NASZYCH maili do tej osoby – cold mail i follow-upy (księga „Cold-wyslane”) oraz odpowiedzi
(„Wysłane”) ze skrzynki, na którą pisała. Kopie trafiają do tego samego folderu z oryginalną datą, oznaczone
\\Seen i słowem StykKopia, więc webmail (widok „Wątki”) pokazuje całą rozmowę razem.
Bez duplikatów: kopia jest dokładana tylko, gdy w folderze nie ma maila o tym samym Message-ID. Log = liczby.
"""
import datetime as dt
import email
import imaplib
import re
from email import policy
from email.utils import getaddresses, parseaddr, parsedate_to_datetime

import segregacja as sg

FLAGA_KOPIA, FLAGA_WATEK = "StykKopia", "StykWatek"
DNI = 45
licz = {"odpowiedzi": 0, "dolozone": 0, "bledy": 0}


def foldery_nadawcy(im):
    """(Wysłane, księga Cold-wyslane) z LIST danej skrzynki."""
    wysl = ksiega = None
    typ, lst = im.list()
    for l in lst or []:
        s = l.decode(errors="ignore") if isinstance(l, bytes) else str(l)
        nazwa = s.rsplit(" ", 1)[-1].strip('"')
        if re.search(r"\\Sent", s):
            wysl = nazwa
        elif nazwa.split(".")[-1].lower() == "cold-wyslane":
            ksiega = nazwa
    return [f for f in (ksiega, wysl) if f]


def jest_w_folderze(im_zb, folder, mid):
    typ, _ = im_zb.select(sg.q(folder))
    if typ != "OK":
        return True
    typ, d = im_zb.uid("SEARCH", None, "HEADER", "Message-ID", '"' + mid.replace('"', "") + '"')
    return typ == "OK" and bool((d[0] or b"").split())


def dolacz(im_zb, cele, konta, nasze, tryb):
    po_adresie = {a.lower(): k for k in konta for a in [k["login"]] + list(k.get("nadawcy") or [])}
    od_kiedy = (dt.datetime.now() - dt.timedelta(days=DNI)).strftime("%d-%b-%Y")
    zadania = {}        # nasz adres -> [(folder, uid, adres klienta)]
    for f in ["INBOX"] + [cele[k] for k in ("demo", "oferty", "klienci", "odmowy")]:
        typ, _ = im_zb.select(sg.q(f), readonly=True)
        if typ != "OK":
            continue
        # tylko ludzkie odpowiedzi (z kategorią nadaną przez segregację)
        typ, d = im_zb.uid("SEARCH", None, "SINCE", od_kiedy, "NOT", "KEYWORD", FLAGA_WATEK, "NOT", "KEYWORD", FLAGA_KOPIA,
                           "OR", "OR", "KEYWORD", "StykKodmowy", "KEYWORD", "StykKdemo", "KEYWORD", "StykKinne")
        for u in (d[0] or b"").split():
            typ, dd = im_zb.uid("FETCH", u.decode(), "(BODY.PEEK[HEADER.FIELDS (FROM TO CC)])")
            raw = next((x[1] for x in dd if isinstance(x, tuple)), b"")
            h = email.message_from_bytes(raw, policy=policy.default)
            klient = parseaddr(str(h.get("From", "")))[1].lower()
            if not klient or klient in nasze:
                continue
            adresaci = [a.lower() for _, a in getaddresses([str(x) for x in h.get_all("To", []) + h.get_all("Cc", [])])]
            nasz = next((a for a in adresaci if a in po_adresie and a != sg.SKRZYNKA), None)
            if nasz:
                zadania.setdefault(nasz, []).append((f, u.decode(), klient))
    for nasz, lista in zadania.items():
        try:
            im = sg.polacz(po_adresie[nasz])
            zrodla = foldery_nadawcy(im)
            for f_zb, uid, klient in lista:
                licz["odpowiedzi"] += 1
                for zr in zrodla:
                    if im.select(sg.q(zr), readonly=True)[0] != "OK":
                        continue
                    typ, d = im.uid("SEARCH", None, "TO", '"' + klient + '"')
                    for u in (d[0] or b"").split():
                        typ, dd = im.uid("FETCH", u.decode(), "(INTERNALDATE BODY.PEEK[])")
                        raw = next((x[1] for x in dd if isinstance(x, tuple)), b"")
                        msg = email.message_from_bytes(raw, policy=policy.default)
                        mid = str(msg.get("Message-ID", "")).strip()
                        if not mid or jest_w_folderze(im_zb, f_zb, mid):
                            continue
                        try:
                            data = imaplib.Time2Internaldate(parsedate_to_datetime(msg.get("Date")).timestamp())
                        except Exception:
                            data = None
                        if tryb == "segreguj":
                            typ, _ = im_zb.append(sg.q(f_zb), r"(\Seen " + FLAGA_KOPIA + ")", data, raw)
                            if typ == "OK":
                                licz["dolozone"] += 1
                if tryb == "segreguj" and im_zb.select(sg.q(f_zb))[0] == "OK":
                    im_zb.uid("STORE", uid, "+FLAGS", "(" + FLAGA_WATEK + ")")
            im.logout()
        except Exception as e:
            licz["bledy"] += 1
            sg.log("Wątki: błąd skrzynki", type(e).__name__)
    sg.log(f"Wątki: odpowiedzi {licz['odpowiedzi']}, dołożone nasze maile {licz['dolozone']}, błędy {licz['bledy']}")
