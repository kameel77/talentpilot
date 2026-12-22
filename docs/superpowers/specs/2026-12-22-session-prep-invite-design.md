# Przygotowanie do sesji, krok 1: profil, mail i strona z raportem

**Data:** 2026-12-22 · **Status:** projekt zaakceptowany przez Kamila 22.12.2026
**Strategia:** `docs/PRE_SESSION_JOURNEY_STRATEGY.md`

## Po co

Coach zaprasza uczestnika przed pierwszą sesją. Uczestnik dostaje mail z terminem, opisem procesu i osobistym linkiem. Bez zakładania hasła trafia na jedną stronę, gdzie widzi swoje Top 5 albo sam wgrywa raport PDF. Coach widzi, na jakim etapie jest każda osoba.

## Zakres

**W kroku 1:** zaproszenie klienta indywidualnego i osoby już dodanej, mail, strona uczestnika (przebieg, wskazówki do badania, raport, Top 5), wgranie PDF, status, ponowna wysyłka i odwołanie.

**Poza krokiem 1:** oznaczanie talentów, pytania i brief (krok 2); grupy, przypomnienia i dodawanie do zespołu w dniu sesji (krok 3). Formularz dodawania osoby **do zespołu** zostaje bez zmian, bo profil w zespole od razu widzą koledzy z kontem.

## Rozważone podejścia

| Podejście | Ocena |
|---|---|
| **Osobisty link bez hasła** | Wybrane przez Kamila. Najmniej przeszkód, uczestnik nie widzi reszty aplikacji |
| Konto z hasłem od razu | Dodatkowy krok, a dzisiejsze konto prowadzi też do zespołu i asystenta AI |
| Istniejący `public_token` | Odrzucone. Służy do wizytówki, bez terminu i odwołania, pokazuje e-mail i telefon |

## Zasady

1. **Odbiorca.** Zaproszenie należy do jednego coacha. Coach wysyła je tylko we własnym imieniu. Superadmin może wskazać aktywnego coacha, który ma dostęp do uczestnika. Admin i menedżer firmy nie mają dostępu do tej funkcji.
2. **Uczestnik.** Rola USER, profil bez hasła albo aktywne konto, z prawdziwym adresem e-mail.
3. **Token.** 32 bajty losowe (`secrets.token_urlsafe(32)`). W bazie tylko SHA-256. Pełny link wraca wyłącznie w odpowiedzi na utworzenie i ponowną wysyłkę.
4. **Ważność.** Do 24 godzin po terminie sesji. Termin musi być w przyszłości, najwyżej 365 dni naprzód. Nowe zaproszenie tej samej osoby przez tego samego coacha odwołuje poprzednie. Ponowna wysyłka wymienia token, więc stary link przestaje działać.
5. **Kiedy link nie działa.** Nieznany, wygasły, odwołany, coach nieaktywny lub bez dostępu do uczestnika, uczestnik zdezaktywowany. Zawsze ta sama odpowiedź 404, bez podania przyczyny.
6. **Co pokazuje link.** Imię uczestnika, imię i nazwisko coacha, informację o certyfikacie, termin, wiadomość, stan raportu i Top 5 (nazwa i domena). Bez e-maila, telefonu, miejsc 6–34, nazwy firmy i opisów talentów (prawa do opisów: KAM-526).
7. **Wgranie raportu.** Tylko gdy uczestnik nie ma żadnych talentów. Najpierw podgląd, potem zapis tego samego pliku; serwer za każdym razem sam czyta PDF, więc przeglądarka nie może podać własnego rankingu. Najwyżej 10 MB, plik zaczyna się od `%PDF-`, 20 prób na link. Plik jest usuwany po odczycie.
8. **Inne nazwisko w pliku.** Uczestnik widzi ostrzeżenie w podglądzie i może zapisać. Coach widzi „Sprawdź raport".
9. **Mail.** Nadawca „{coach} przez TalentPilot", odpowiedź trafia na e-mail coacha. Cała treść od użytkowników jest zabezpieczona przed HTML. Aplikacja zapisuje i pokazuje prawdziwy wynik wysyłki. Gdy mail nie wyjdzie, zaproszenie zostaje, a coach kopiuje link.
10. **Ochrona przed nadużyciem poczty.** Najwyżej 50 wysłanych zaproszeń na coacha w ciągu 24 godzin, ponowienie nie częściej niż co 60 sekund. Wiadomość coacha do 500 znaków, zwykły tekst.
11. **Scalanie kont.** Scalenie usuwa profil bez hasła razem z zaproszeniem. W kroku 1 nie ginie nic poza statusem. Przed krokiem 2 trzeba przenosić odpowiedzi.
12. **Logi.** Bez tokenu, pełnego e-maila, treści wiadomości i nazw talentów.

## Mail (PL)

Temat: `Przygotowanie do sesji: {data}`

> Cześć {imię},
>
> {data} o {godzina} spotykamy się na sesji. Na tej stronie zobaczysz, jak to przebiega, i sprawdzisz lub dodasz swój raport.
>
> *{wiadomość coacha, jeśli jest}*
>
> **[Otwórz moje przygotowanie]**
>
> **Co cię czeka**
> 1. Badanie CliftonStrengths, jeśli jeszcze go nie masz za sobą. Zarezerwuj 45 minut spokojnego czasu.
> 2. Raport i twoje Top 5.
> 3. Rozmowa z coachem o tym, co z tego wynika.
>
> Link jest osobisty, więc nie przekazuj go dalej. Nie musisz zakładać hasła.
>
> {coach}

Wersja angielska ma tę samą treść. Pytania przed sesją dopiszemy do maila i strony w kroku 2, żeby nie obiecywać czegoś, czego jeszcze nie ma.

## Strona uczestnika

Jedna kolumna, najpierw telefon. Nagłówek z imieniem, coachem i terminem, a pod nim trzy kroki:

1. **Jak to przebiega:** krótki opis i wiadomość coacha.
2. **Twój raport:** gdy go brak, przycisk „Wgraj raport PDF" i rozwijane „Jak przygotować się do badania"; gdy jest, data dodania.
3. **Twoje Top 5:** gdy raport jest.

Na dole: kto widzi dane (coach) i do kiedy działa link. Strona nie jest indeksowana i nie przekazuje swojego adresu innym stronom.

## Widok coacha

- **Dodaj klienta → osoba:** „Poproszę o raport" zmienia się w „Zaproś do przygotowania" z datą, godziną i wiadomością. Ekran końcowy mówi „Wysłaliśmy" tylko wtedy, gdy mail wyszedł.
- **Profil osoby:** karta „Przygotowanie do sesji" z wysłaniem zaproszenia, statusem, ponowieniem i odwołaniem.
- **Lista klientów:** etykieta „Mail niewysłany", „Czeka na raport", „Sprawdź raport" albo „Raport jest".

## Poza decyzją techniczną

Podstawę przetwarzania i treść informacji dla uczestnika powinien potwierdzić prawnik, zanim funkcja trafi na produkcję.
