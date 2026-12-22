# Przygotowanie do sesji, krok 1: profil, mail i strona z raportem

**Data:** 2026-12-22 · **Status:** projekt zaakceptowany przez Kamila 22.12.2026
**Strategia:** `docs/PRE_SESSION_JOURNEY_STRATEGY.md`

## Po co

Coach zaprasza uczestnika przed pierwszą sesją. Uczestnik dostaje mail z terminem, opisem procesu i osobistym linkiem. Bez zakładania hasła trafia na jedną stronę, gdzie widzi swoje Top 5 albo sam wgrywa raport PDF. Coach widzi, na jakim etapie jest każda osoba.

## Zakres

**W kroku 1:** zaproszenie klienta indywidualnego, nowego lub już dodanego, mail, strona uczestnika (przebieg, wskazówki do badania, raport, Top 5), wgranie PDF, status, ponowna wysyłka i odwołanie.

**Poza krokiem 1:** oznaczanie talentów, pytania i brief (krok 2); grupy, przypomnienia i dodawanie do zespołu w dniu sesji (krok 3). Formularz dodawania osoby **do zespołu** zostaje bez zmian, bo profil w zespole od razu widzą koledzy z kontem.

## Rozważone podejścia

| Podejście | Ocena |
|---|---|
| **Osobisty link bez hasła** | Wybrane przez Kamila. Najmniej przeszkód, uczestnik nie widzi reszty aplikacji |
| Konto z hasłem od razu | Dodatkowy krok, a dzisiejsze konto prowadzi też do zespołu i asystenta AI |
| Istniejący `public_token` | Odrzucone. Służy do wizytówki, bez terminu i odwołania, pokazuje e-mail i telefon |

## Zasady

1. **Kto z kim.** Coach zaprasza wyłącznie klienta ze swojej prywatnej przestrzeni (organizacja `is_workspace` coacha), który nie należy do żadnego zespołu. Dzięki temu zdanie „raport widzi coach" jest prawdziwe. Osoby w firmach obejmie krok 3. Ten sam warunek jest sprawdzany przy każdym użyciu linku, więc przeniesienie osoby do firmy lub zespołu wyłącza link.
2. **Odbiorca.** Coach wysyła we własnym imieniu, także gdy ma flagę superadmina. Superadmin bez roli COACH musi wskazać coacha. Admin i menedżer firmy nie mają dostępu.
3. **Uczestnik.** Rola USER, nie superadmin, profil bez hasła albo aktywne konto, z prawdziwym adresem e-mail.
4. **Token.** 32 bajty losowe. W bazie tylko SHA-256. Pełny link wraca wyłącznie po utworzeniu i ponownej wysyłce.
5. **Adres.** `{frontend_url}/prepare?lang=pl#{token}`. Część po `#` nie trafia do serwera, proxy ani nagłówka Referer. Strona przekazuje token do API w nagłówku `X-Prepare-Token`, więc nie ma go w logach dostępu.
6. **Ważność.** Do 24 godzin po terminie sesji. Termin w przyszłości, najwyżej 365 dni naprzód. Nowe zaproszenie odwołuje poprzednie. Ponowna wysyłka wymienia token. Zmiana adresu e-mail uczestnika odwołuje link, bo stary adres mógł należeć do kogoś innego.
7. **Kiedy link nie działa.** Nieznany, wygasły, odwołany, niespełniony warunek 1, coach lub uczestnik nieaktywny, funkcja wyłączona. Zawsze ta sama odpowiedź 404.
8. **Co pokazuje link.** Imię uczestnika, imię i nazwisko coacha, informację o certyfikacie, termin, wiadomość, stan raportu i Top 5 (nazwa i domena). Bez e-maila, telefonu, miejsc 6–34, nazwy organizacji i opisów talentów (prawa do opisów: KAM-526).
9. **Wgranie raportu.** Tylko gdy uczestnik nie ma żadnych talentów. Najpierw podgląd, potem zapis tego samego pliku; serwer za każdym razem sam czyta PDF. Token jest sprawdzany przed przyjęciem pliku, a odbiór przerywany po 10 MB. Plik zaczyna się od `%PDF-`, 20 prób na link, usuwany po odczycie.
10. **Inne nazwisko w pliku.** Uczestnik widzi ostrzeżenie i może zapisać. Coach widzi „Sprawdź raport", dopóki nie potwierdzi, że raport jest właściwy, także po odwołaniu linku i w nowym zaproszeniu.
11. **Mail.** Nadawca „{coach} przez TalentPilot", odpowiedź trafia na e-mail coacha. Treść od użytkowników jest zabezpieczona przed HTML. Aplikacja pokazuje prawdziwy wynik wysyłki. Gdy mail nie wyjdzie, zaproszenie zostaje, a coach kopiuje link.
12. **Ochrona poczty.** Rejestracja coacha nie weryfikuje e-maila, więc limity nie mogą zależeć od danych, które coach może usunąć. Liczymy je w osobnym dzienniku wysyłek, w oknie 24 godzin: 20 na coacha, 3 na adres odbiorcy, 300 na całą platformę. Wiadomość coacha do 500 znaków, zwykły tekst, bez adresów stron i adresów e-mail (nazwy plików, np. raport.pdf, są dozwolone). Limity obowiązują także przy równoczesnych żądaniach (blokada w bazie).
13. **Scalanie i usuwanie.** Usunięcie profilu lub scalenie z innym kontem usuwa zaproszenie, a link przestaje działać. Przed krokiem 2 trzeba przenosić odpowiedzi.
14. **Logi.** Bez tokenu, pełnego e-maila, treści wiadomości i nazw talentów.
15. **Wyłącznik.** `SESSION_PREP_ENABLED`, domyślnie `false`. Funkcja pozostaje wyłączona także wtedy, gdy `FRONTEND_URL` jest pusty. Przy wyłączonej funkcji i dla coacha bez prywatnej przestrzeni formularz pokazuje dzisiejszą opcję „Poproszę o raport".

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
> Link jest osobisty, więc nie przekazuj go dalej. Nie musisz zakładać hasła. Udział jest dobrowolny.
>
> {coach}

Wersja angielska ma tę samą treść. Pytania przed sesją dopiszemy do maila i strony w kroku 2, żeby nie obiecywać czegoś, czego jeszcze nie ma.

## Strona uczestnika

Jedna kolumna, najpierw telefon. Nagłówek z imieniem, coachem i terminem, a pod nim trzy kroki:

1. **Jak to przebiega:** krótki opis i wiadomość coacha.
2. **Twój raport:** gdy go brak, przycisk „Wgraj raport PDF" i rozwijane „Jak przygotować się do badania"; gdy jest, data dodania.
3. **Twoje Top 5:** gdy raport jest.

Przed przyciskiem wgrania i na dole strony widnieje informacja (wersja robocza do sprawdzenia przez prawnika):

> Raport posłuży do przygotowania sesji z {coach}. Zapisujemy tylko kolejność talentów, a plik usuwamy od razu po odczytaniu. Zobaczy ją {coach} oraz administrator TalentPilot. Dane zostają w profilu do czasu jego usunięcia. Możesz o to poprosić, odpowiadając na mail z zaproszeniem. Wgranie raportu jest dobrowolne.

Strona nie jest indeksowana i nie przekazuje swojego adresu innym stronom.

## Widok coacha

- **Dodaj klienta → osoba:** „Poproszę o raport" zmienia się w „Zaproś do przygotowania" z datą, godziną i wiadomością. Ekran końcowy mówi „Wysłaliśmy" tylko wtedy, gdy mail wyszedł.
- **Profil osoby:** karta „Przygotowanie do sesji" z wysłaniem zaproszenia, statusem, ponowieniem i odwołaniem.
- **Lista klientów:** etykieta „Mail niewysłany", „Czeka na raport", „Sprawdź raport", „Raport jest", „Link wygasł" albo „Link odwołany". Stan raportu ma pierwszeństwo przed wygaśnięciem i odwołaniem linku; o odwołaniu informuje wtedy osobna linia na karcie.

## Warunki włączenia na produkcji

1. Prawnik potwierdza podstawę przetwarzania, treść informacji i okres przechowywania. Dotyczy to też dziennika wysyłek: skróty adresów są usuwane po 48 godzinach, ale dopiero przy kolejnej wysyłce.
2. Konfiguracja nadawcy i `FRONTEND_URL` sprawdzona próbnym mailem. Dostawca poczty nie przepisuje linków do śledzenia kliknięć, bo poznałby token.
3. `DEBUG=false` na produkcji. Przy `true` baza zapisuje w logach treść wiadomości i adresy.
4. Kamil wydaje zgodę na ustawienie `SESSION_PREP_ENABLED=true`.

**Wycofanie:** wyłącznik wystarcza. Zmiana e-maila uczestnika odwołuje zaproszenia także przy wyłączonej funkcji. Powrót do starszego obrazu wymaga najpierw `alembic downgrade -1`, bo obraz uruchamia migracje przy starcie. Cofnięcie migracji usuwa zaproszenia i unieważnia wysłane linki.

**Znane ograniczenia:** odczyt PDF nie ma limitu stron ani czasu, tak samo jak dzisiejszy import coacha. Mail podaje godzinę bez strefy; strona pokazuje strefę, gdy różni się od strefy uczestnika. Jeśli coach importuje raport dokładnie w chwili, gdy uczestnik zapisuje swój, oba zapisy mogą się nałożyć, bo dzisiejsze ścieżki coacha nie blokują profilu. Coach naprawia to ponownym importem.
