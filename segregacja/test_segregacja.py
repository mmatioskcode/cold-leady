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
    return email.message_from_string(t + "\r\n" + tresc, policy=policy.default)

def test_reguly():
    assert s.klasyfikuj(m("MAILER-DAEMON@x.pl", "Undelivered Mail"), NASZE) == "systemowe"
    assert s.klasyfikuj(m("jan@firma.pl", "Re: strona", Auto_Submitted="auto-replied"), NASZE) == "systemowe"
    assert s.klasyfikuj(m("jan@firma.pl", "Out of office"), NASZE) == "systemowe"
    assert s.klasyfikuj(m("Mateusz <kontakt@stykcompany.pl>", "Re: strona", "Dobra, biorę"), NASZE) == "systemowe"
    assert s.klasyfikuj(m("jan@firma.pl", "Re: strona", "Nie jestem zainteresowany, proszę nie pisać"), NASZE) == "odmowy"
    assert s.klasyfikuj(m("jan@firma.pl", "Re: strona", "Ile to kosztuje? Chętnie zobaczę demo"), NASZE) == "klienci"
    assert s.klasyfikuj(m("kontakt@gostykcompany.pl", "[Styk #3] Szkic do zatwierdzenia: Re: strona"), NASZE) == "oferty"
    assert s.klasyfikuj(m("kontakt@gostykcompany.pl", "[Styk Z#2] Płatność: strona – Firma"), NASZE) == "klienci"
    assert s.klasyfikuj(m("kontakt@gostykcompany.pl", "[Styk] Do Ciebie: Re: x (a@b.pl)"), NASZE) == "klienci"
    assert s.klasyfikuj(m("kontakt@gostykcompany.pl", "[Styk] Podsumowanie dnia 2026-12-19"), NASZE) == "systemowe"
    k = m("kontakt@gostykcompany.pl", "Strona dla firmy")
    k.replace_header("To", "klient@firma.pl")
    assert s.klasyfikuj(k, NASZE) == "oferty"

if __name__ == "__main__":
    test_reguly(); print("OK")
