import email, os, sys
from email import policy
sys.path.insert(0, os.path.dirname(__file__))
os.environ.pop("ANTHROPIC_API_KEY", None)
import segregacja as s

NASZE = {"kontakt@getstykcompany.pl", "kontakt@gostykcompany.pl"}

def m(od, temat, tresc="", **h):
    t = f"From: {od}\r\nTo: kontakt@gostykcompany.pl\r\nSubject: {temat}\r\n"
    for k, v in h.items():
        t += f"{k.replace('_', '-')}: {v}\r\n"
    t += "Content-Type: text/plain; charset=utf-8\r\nContent-Transfer-Encoding: 8bit\r\n"
    return email.message_from_bytes((t + "\r\n" + tresc).encode(), policy=policy.default)

def test_reguly():
    assert s.klasyfikuj(m("MAILER-DAEMON@x.pl", "Undelivered Mail"), NASZE) == "systemowe"
    assert s.klasyfikuj(m("jan@firma.pl", "Re: strona", Auto_Submitted="auto-replied"), NASZE) == "systemowe"
    assert s.klasyfikuj(m("jan@firma.pl", "Out of office"), NASZE) == "systemowe"
    assert s.klasyfikuj(m("Mateusz <kontakt@stykcompany.pl>", "Re: strona", "Dobra, biorę"), NASZE) == "systemowe"
    assert s.klasyfikuj(m("jan@firma.pl", "Re: strona", "Nie jestem zainteresowany, proszę nie pisać"), NASZE) == "odmowy"
    assert s.klasyfikuj(m("jan@firma.pl", "Re: strona", "Ile to kosztuje? Wyślijcie cennik"), NASZE) == "zainteresowany"
    assert s.klasyfikuj(m("kontakt@gostykcompany.pl", "[Styk #3] Szkic do zatwierdzenia: Re: strona"), NASZE) == "systemowe"
    assert s.klasyfikuj(m("kontakt@gostykcompany.pl", "[Styk Z#2] Płatność: strona – Firma"), NASZE) == "klienci"
    assert s.klasyfikuj(m("kontakt@gostykcompany.pl", "[Styk] Do Ciebie: Re: x (a@b.pl)"), NASZE) == "inbox"
    assert s.klasyfikuj(m("kontakt@gostykcompany.pl", "[Styk] Podsumowanie dnia 2026-12-19"), NASZE) == "systemowe"
    assert s.klasyfikuj(m("a@gmail.com", "Re: Strona sali weselnej", "Nie sądze ... Dziękuję- bez odbioru pozdrawiam"), NASZE) == "odmowy"
    assert s.klasyfikuj(m("z@gmail.com", "Re: Strona z realizacjami kuchni", "Tylko ja mebli kuchnnych nie robię 🤗."), NASZE) == "odmowy"
    assert s.klasyfikuj(m("kontakt@pilot.wp.pl", "Odpowiedź z Biura Obsługi Klienta Pilot WP [WPM#2723632] X", "Dziękujemy za zgłoszenie"), NASZE) == "systemowe"
    assert s.klasyfikuj(m("d@gmail.com", "Re: Detal Partner – strona internetowa", "Kto u Was zajmuje się przygotowaniem maili oraz listy potencjalnych klientów? 🤦‍♂️"), NASZE) == "odmowy"
    assert s.klasyfikuj(m("t@gmail.com", "Re: NOVA MEBLE – strona internetowa", "Dzien dobry. Poproszę przygotowac"), NASZE) == "demo"
    k = m("kontakt@gostykcompany.pl", "Strona dla firmy")
    k.replace_header("To", "klient@firma.pl")
    assert s.klasyfikuj(k, NASZE) == "systemowe"
    import datetime as dt
    g = dt.datetime(2026, 12, 27, tzinfo=dt.timezone.utc)
    assert s.mozna_ruszyc(m("a@b.pl", "x"), g, g - dt.timedelta(hours=6))            # kopia z gostykcompany – od razu
    k2 = m("a@b.pl", "x"); k2.replace_header("To", "kontakt@getstykcompany.pl")
    assert not s.mozna_ruszyc(k2, g, g - dt.timedelta(hours=6))
    assert s.mozna_ruszyc(k2, g - dt.timedelta(hours=7), g - dt.timedelta(hours=6))
    assert s.kat_z_flag("\\Seen StykKdemo") == "demo" and s.kat_z_flag("\\Seen") is None
    for tr in ("Proszę przestać do mnie pisać", "Posiadamy stronę internetową oraz nie organizujemy wesel",
               "dzięki za oferte ale jestem już emerytem", "Gdybym potrzebował strony zrobiłbym już ją dawno sam"):
        assert s.klasyfikuj(m("x@gmail.com", "Re: strona", tr), NASZE) == "odmowy", tr
    assert s.klasyfikuj(m("r@gmail.com", "Re: strona", "Так"), NASZE) == "demo"
    assert s.klasyfikuj(m("r@gmail.com", "Re: strona", "Так пн, 21 груд. 2026 р. о 13:44 Mateusz Lech <kontakt@x.pl> пише: > Dzień dobry"), NASZE) == "demo"
    assert s.klasyfikuj(m("r@gmail.com", "Re: strona", "Dziękuję пн, 21 груд. 2026 р. о 18:17 Mateusz Lech пише: > x"), NASZE) == "inne"
    kup = "Podchodzę do tego pozytywnie, ale koszty utrzymania strony mi się nie zwracają. Możemy porozmawiać telefonicznie wieczorem."
    assert s.klasyfikuj(m("a@gmail.com", "Re: strona", kup), NASZE) == "zainteresowany"
    assert s.klasyfikuj(m("k@gmail.com", "Re: strona", "Na dzień dzisiejszy nie, dziękuję"), NASZE) == "zainteresowany"
    assert s.klasyfikuj(m("k@gmail.com", "Re: strona", "Ile kosztuje taka strona?"), NASZE) == "zainteresowany"
    assert s.klasyfikuj(m("k@gmail.com", "Re: strona", "Dzień dobry Nie jestem zainteresowany. Pozdrawiam"), NASZE) == "odmowy"
    assert s.kat_z_flag("StykKzainteresowany") == "zainteresowany"
    assert s.CENA.search("kosztuje od 1 900 zł") and not s.CENA.search("darmowe demo")

if __name__ == "__main__":
    test_reguly(); print("OK")
