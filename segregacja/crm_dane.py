"""Uzupełnia sekcję „Cold Mail” w CRM danymi, których nie ma w skrzynce: telefon z CEIDG, nazwę firmy, miasto i branżę osób,
które odpisały (z zaszyfrowanych leadów) oraz liczby z wysyłki (ile dziś poszło, ile czeka). Workflow crm.yml.
Repo i logi są publiczne: log = same liczby, odszyfrowane pliki leżą tylko w katalogu tymczasowym runnera.
"""
import csv
import datetime as dt
import glob
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import crm

REPO = os.environ.get("GITHUB_REPOSITORY", "")
REPO_ID = os.environ.get("GITHUB_REPOSITORY_ID", "")


def gh(sciezka):
    return subprocess.run(["gh", "api", sciezka], check=True, capture_output=True).stdout


def artefakty(filtr):
    """Id niewygasłych artefaktów tego repo (nie z forków), od najnowszych."""
    wyn = []
    for strona in range(1, 11):
        lista = json.loads(gh(f"repos/{REPO}/actions/artifacts?per_page=100&page={strona}{filtr}"))["artifacts"]
        wyn += [a for a in lista if not a["expired"] and str(a["workflow_run"]["head_repository_id"]) == REPO_ID]
        if len(lista) < 100:
            break
    return sorted(wyn, key=lambda a: a["created_at"], reverse=True)


def odszyfruj(artefakt, wzor, kat):
    """Ścieżki odszyfrowanych plików *.enc pasujących do wzoru."""
    cel = os.path.join(kat, str(artefakt["id"]))
    os.makedirs(cel)
    with open(cel + ".zip", "wb") as f:
        f.write(gh(f"repos/{REPO}/actions/artifacts/{artefakt['id']}/zip"))
    with zipfile.ZipFile(cel + ".zip") as z:
        z.extractall(cel)
    wyn = []
    for enc in glob.glob(os.path.join(cel, wzor)):
        r = subprocess.run(["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-in", enc, "-out", enc[:-4],
                            "-pass", "env:LEADY_HASLO"], capture_output=True)
        if r.returncode == 0:
            wyn.append(enc[:-4])
    return wyn


def z_leadow(pliki, szukane):
    """{email: {phone, firm, city, industry}} z plików CSV leadów."""
    wyn = {}
    for p in pliki:
        with open(p, newline="", encoding="utf-8-sig") as f:
            wiersze = csv.DictReader(f)
            if "telefon" not in (wiersze.fieldnames or []):   # korekta_*.csv (sama branża) to nie lista leadów
                continue
            for r in wiersze:
                e = (r.get("email") or "").strip().lower()
                if e in szukane and e not in wyn:
                    wyn[e] = {"phone": crm.numer(r.get("telefon")), "firm": (r.get("firma") or "").strip(),
                              "city": (r.get("miasto") or "").strip(), "industry": (r.get("branza") or "").strip()}
    return wyn


def liczby(db, dzis=None):
    dzis = dzis or dt.datetime.now(crm.WARSZAWA).date()
    od = (dzis - dt.timedelta(days=13)).isoformat()
    ile = lambda sql, *a: db.execute(sql, a).fetchone()[0]
    poszlo = "FROM wysylki WHERE wynik IN ('ok','odbicie')"
    dni = dict(db.execute(f"SELECT substr(kiedy,1,10), COUNT(*) {poszlo} AND substr(kiedy,1,10)>=? GROUP BY 1", (od,)).fetchall())
    return {"dni": [{"dzien": d, "ile": dni.get(d, 0)} for d in
                    ((dzis - dt.timedelta(days=i)).isoformat() for i in range(13, -1, -1))],
            "razem": ile(f"SELECT COUNT(*) {poszlo}"), "firm": ile(f"SELECT COUNT(DISTINCT email) {poszlo}"),
            "nowe_dzis": ile(f"SELECT COUNT(*) {poszlo} AND krok=1 AND substr(kiedy,1,10)=?", dzis.isoformat()),
            "kolejka": ile("SELECT COUNT(*) FROM leady WHERE status='nowy' AND pkd_ok=1"),
            "w_sekwencji": ile("SELECT COUNT(*) FROM leady WHERE status='w_sekwencji'"),
            "odpowiedzi": ile("SELECT COUNT(*) FROM leady WHERE status='odpowiedz'"),
            "odbicia": ile("SELECT COUNT(*) FROM leady WHERE status='odbicie'")}


def main():
    szukane = {x["email"] for x in crm.wyslij("stan")["watki"] if not x["lead_checked"]}
    znalezione, stat, w_plikach = {}, None, 0
    with tempfile.TemporaryDirectory() as kat:
        stany = artefakty("&name=wysylka-stan")
        for p in (odszyfruj(stany[0], "wysylka.db.enc", kat) if stany else [])[:1]:
            db = sqlite3.connect(p)
            stat = liczby(db)
            for e in szukane:
                r = db.execute("SELECT firma, miasto, branza FROM leady WHERE email=?", (e,)).fetchone()
                if r:
                    znalezione[e] = {"phone": "", "firm": r[0] or "", "city": r[1] or "", "industry": r[2] or ""}
            db.close()
        brak_tel = set(szukane)
        for a in artefakty("") if szukane else []:
            if not brak_tel:
                break
            if not a["name"].startswith("leady-"):
                continue
            for e, d in z_leadow(odszyfruj(a, "*.csv.enc", kat), brak_tel).items():
                znalezione[e] = {**d, **{k: v for k, v in znalezione.get(e, {}).items() if v}}
                brak_tel.discard(e)
                w_plikach += 1
    crm.wyslij("leady", leady=[{"email": e, **znalezione.get(e, {})} for e in sorted(szukane)], wysylka=stat)
    print(f"CRM: osoby do uzupełnienia {len(szukane)}, znalezione {len(znalezione)}, w plikach leadów {w_plikach}, "
          f"z telefonem {sum(1 for d in znalezione.values() if d['phone'])}, liczby wysyłki: {'tak' if stat else 'nie'}")


if __name__ == "__main__":
    main()
