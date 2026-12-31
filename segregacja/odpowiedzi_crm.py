"""Odpowiedzi napisane przez ludzi w CRM (sekcja „Cold Mail”, przycisk „Wyślij”) → mail z tej samej skrzynki i w tym samym wątku.

CRM zapisuje treść w tabeli cold_replies. Przebieg segregacji odbiera ją przez funkcję cold-sync, która od razu oznacza wpis
jako „wysylam”, więc żadna odpowiedź nie zostanie pobrana drugi raz (lepiej nie wysłać i pokazać błąd niż wysłać dwa razy).
Odpisać można tylko osobie, od której mamy maila w skrzynce zbiorczej. Repo i logi są publiczne: log = same liczby.
"""
import email
import hashlib
import os
import re
import time
from email import policy
from email.utils import getaddresses, parseaddr, parsedate_to_datetime

import auto_odpowiedzi as ao
import crm
import segregacja as sg

ADRES = re.compile(r"[^\s\"\\()<>,;:]+@[^\s\"\\()<>,;:@]+")
licz = {"pobrane": 0, "wyslane": 0, "bledy": 0}


class Blad(Exception):
    """Powód pokazywany w CRM."""


def znajdz(im, foldery, klient):
    """(folder, uid, wiadomość) – najnowszy mail od tej osoby w skrzynce zbiorczej."""
    if not ADRES.fullmatch(klient):
        raise Blad("Nieprawidłowy adres.")
    naj = None
    for f in foldery:
        if im.select(sg.q(f), readonly=True)[0] != "OK":
            continue
        typ, d = im.uid("SEARCH", None, "FROM", f'"{klient}"', "NOT", "KEYWORD", "StykKopia")
        for uid, (_, h, data) in sg.naglowki(im, (d[0] or b"").split(), "FROM DATE").items():
            if parseaddr(str(h.get("From", "")))[1].lower() != klient:
                continue
            try:
                czas = parsedate_to_datetime(str(h.get("Date"))).timestamp()
            except Exception:
                czas = data.timestamp() if data else 0
            if naj is None or czas > naj[0]:
                naj = (czas, f, uid)
    if not naj:
        raise Blad("Nie ma już maila od tej osoby w skrzynce.")
    _, f, uid = naj
    im.select(sg.q(f), readonly=True)
    typ, dd = im.uid("FETCH", uid, "(BODY.PEEK[])")
    raw = next((x[1] for x in dd or [] if isinstance(x, tuple)), b"")
    if not raw:
        raise Blad("Nie udało się odczytać maila tej osoby.")
    return f, uid, email.message_from_bytes(raw, policy=policy.default)


def nasza_skrzynka(msg, po_adresie):
    adresaci = [a.lower() for _, a in getaddresses([str(x) for x in msg.get_all("To", []) + msg.get_all("Cc", [])])]
    nasz = next((a for a in adresaci if a in po_adresie and a != sg.SKRZYNKA), None) or next((a for a in adresaci if a in po_adresie), None)
    if not nasz:
        raise Blad("Ta osoba nie pisała na żadną z naszych skrzynek.")
    return nasz


def zapisz_kopie(k, raw):
    im = sg.polacz(k)
    wysl = ao.folder_wyslanych(im)
    if wysl:
        im.append(sg.q(wysl), r"(\Seen)", None, raw)
    im.logout()


def odpisz(im, foldery, po_adresie, wpis):
    """Wysyła jedną odpowiedź, zwraca Message-ID. Wyjątek = nie wysłano."""
    klient, tresc = wpis["email"].strip().lower(), (wpis["body"] or "").strip()
    if not tresc:
        raise Blad("Pusta wiadomość.")
    folder, uid, org = znajdz(im, foldery, klient)
    nasz = nasza_skrzynka(org, po_adresie)
    podpis = not re.search(r"(?i)pozdraw", tresc[-150:])
    m = ao.zbuduj(org, nasz, tresc, os.environ.get("NADAWCA_NAZWA", "Mateusz Lech"), podpis)
    mid = f"<crm-{wpis['id']}@{nasz.split('@')[1]}>"
    del m["Message-ID"]
    m["Message-ID"] = mid
    raw = ao.podpisany(nasz, m)
    ao.wyslij(po_adresie[nasz], nasz, m, raw)
    # od tej chwili mail poszedł: błędy niżej nie mogą zmienić wyniku na „nie wysłano”
    ao.oznacz(im, folder, uid, ao.FLAGA_ODPISANE)
    for co in (lambda: zapisz_kopie(po_adresie[nasz], raw), lambda: im.append(sg.q(folder), r"(\Seen StykKopia)", None, raw)):
        try:
            co()
        except Exception as e:
            sg.log("Odpowiedzi z CRM: błąd kopii", type(e).__name__)
    return mid


def zglos(**wynik):
    for i in range(3):
        try:
            return crm.wyslij("odpowiedz_wynik", **wynik)
        except Exception as e:
            sg.log("Odpowiedzi z CRM: błąd zapisu wyniku", type(e).__name__)
            time.sleep(2 * i)


def wyslij(im, cele, konta):
    if not os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL"):
        return
    wpisy = crm.wyslij("odpowiedzi")["odpowiedzi"]
    licz["pobrane"] = len(wpisy)
    po_adresie = {a.lower(): k for k in konta for a in [k["login"]] + list(k.get("nadawcy") or [])}
    foldery = ["INBOX"] + [cele[k] for k in ("demo", "oferty", "klienci", "odmowy")]
    for w in wpisy:
        try:
            mid = odpisz(im, foldery, po_adresie, w)
            licz["wyslane"] += 1
            zglos(id=w["id"], wyslane=True, wiadomosc=hashlib.sha256(mid.encode()).hexdigest()[:16])
        except Exception as e:
            licz["bledy"] += 1
            sg.log("Odpowiedzi z CRM: błąd", type(e).__name__)
            zglos(id=w["id"], wyslane=False, blad=str(e) if isinstance(e, Blad) else "Serwer poczty nie przyjął wiadomości.")
    if wpisy:
        sg.log("Odpowiedzi z CRM: " + ", ".join(f"{k}={v}" for k, v in licz.items()))
