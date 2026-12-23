# Analityka zespołu

Wszystkie wskaźniki są deterministyczne i liczone dwukrotnie: na ekranie zespołu w `frontend/lib/team-algorithms.ts`, a dla API i kontekstu AI w `backend/services/team_graph_service.py`. Zgodność pilnuje wspólny plik wzorcowy `tests/fixtures/team_graph_golden.json`.

Osoby bez żadnych talentów są pomijane. Luki, SPOF, unikalny wkład i pary ekran pokazuje dopiero od 2 osób z talentami. Procenty są zaokrąglane do całości, połówki w górę.

## Ranking talentów zespołu

**Co mówi:** które talenty są w zespole najsilniejsze.

**Jak liczymy:** średnia geometryczna pozycji talentu u osób, które go mają. Najniższa średnia dostaje rangę 1. Przy remisie decyduje stała kolejność domen, a potem kod talentu.

**Jak czytać:** średnia geometryczna mocniej niż zwykła premiuje bardzo wysokie pozycje. Pozycje 1 i 25 dają 5, a 13 i 13 dają 13, choć zwykła średnia obu par to 13.

**Niepełne profile:** osoba bez pozycji dla talentu nie wchodzi do jego średniej. Talent obecny tylko w jednym profilu Top 5 może więc wypaść lepiej, niż wynikałoby z całego zespołu.

**Liczba talentów na domenę:** wykres domen na ekranie zlicza, ile talentów z Top 15 (lub Top 5, zależnie od przełącznika) tego rankingu należy do każdej domeny.

**Kod:** `team_talent_ranks()` / `teamTalentRanks()`

## Siła domen zespołu

Na ekranie: „Potencjał Domenowy”.

**Co mówi:** ile energii zespół ma w każdej domenie, z uwzględnieniem najsłabszych talentów.

**Jak liczymy:** każda pozycja daje punkty, które sumujemy po osobach i talentach domeny.

| Pozycja | Punkty |
|---|---|
| 1, 2, 3, 4, 5 | 10, 9, 8, 7, 6 |
| 6, 7, 8, 9, 10 | 5, 4,2, 3,4, 2,6, 1,8 |
| 11-29 | 0 |
| 30, 31, 32, 33, 34 | -1, -2, -3, -4, -5 |

Procent = suma punktów / (liczba osób × maksimum domeny). Maksimum to 64 dla domen z 9 talentami i 58 dla domen z 8.

**Jak czytać:** ekran pokazuje punkty, a wartości ujemne ucina na wykresie do 0. Punkty rosną z liczbą osób, więc nie służą do porównywania zespołów różnej wielkości.

**Niepełne profile:** profil Top 5 dodaje punkty, ale nigdy ich nie odejmuje, więc zawyża wynik względem pełnego.

**Ograniczenia:** 100% jest nieosiągalne. Maksimum zakłada 6 punktów za każdy talent od piątego wzwyż, a jedna osoba może zdobyć najwyżej 57 punktów łącznie.

**Kod:** `talent_score()`, `team_domain_scores()` / `teamDomainScores()`

## Luki zespołowe

**Co mówi:** które talenty kosztują energię dużą część zespołu.

**Jak liczymy:** odsetek osób mających talent na pozycji 30-34. Pokazujemy talenty z odsetkiem co najmniej 30%, na ekranie najwyżej 10.

**Niepełne profile, rozbieżność:** mianownik zależy od miejsca.

| Miejsce | Mianownik |
|---|---|
| Ekran zespołu | wszystkie osoby z talentami |
| API i kontekst AI | tylko osoby mające jakąś pozycję 30 lub dalszą |

Przykład: 2 osoby z pełnym profilem i 3 z Top 5, a jedna z pełnym profilem ma talent na #32. Ekran liczy 1/5 = 20% i nie pokazuje luki. Backend liczy 1/2 = 50% i ją zgłasza.

**Jak czytać:** Bottom 5 to talenty, które kosztują energię, a nie dowód braku kompetencji.

**Kod:** `find_team_weaknesses()` / `findTeamWeaknesses()`

## Krytyczne zależności (SPOF)

**Co mówi:** które talenty opierają się na jednej osobie.

**Jak liczymy:** talent, który dokładnie jedna osoba ma w Top 10. Kolejność według pozycji tej osoby, na ekranie najwyżej 10.

**Niepełne profile:** osoba z Top 5 nie zgłasza talentów z pozycji 6-10, więc wynik może pokazać zależność, której nie ma.

**Ograniczenia:** w małych zespołach większość talentów to SPOF. Dwie osoby mają łącznie najwyżej 20 miejsc w Top 10 na 34 talenty.

**Kod:** `find_spof()` / `findSPOF()`

## Odporność zespołu

**Co mówi:** jaka część głównych talentów zespołu nie zależy od jednej osoby.

**Jak liczymy:** z 15 najwyższych talentów rankingu zespołu liczymy odsetek tych, które co najmniej 2 osoby mają w Top 10.

**Jak czytać:** 80% oznacza, że 12 z 15 głównych talentów ma co najmniej dwóch nosicieli. Aplikacja nie ma progów „dobrze/źle”.

**Niepełne profile:** profile Top 5 zaniżają wynik. Jeśli zespół ma mniej niż 15 różnych talentów, mianownikiem jest ich faktyczna liczba.

**Ograniczenia:** wynik rośnie z wielkością zespołu, a dla jednej osoby zawsze wynosi 0%.

**Kod:** `team_resilience()` / `teamResilience()`

## Unikalny wkład

**Co mówi:** co do zespołu wnosi tylko ta osoba.

**Jak liczymy:** talenty z jej Top 10, których nikt inny nie ma w Top 15. To ostrzejszy warunek niż SPOF, gdzie pozostałe osoby sprawdzamy tylko w Top 10.

**Niepełne profile:** osoba z Top 5 nie „zabiera” innym unikalności talentów, które mogłaby mieć na pozycjach 6-15.

**Kod:** `unique_contributions()` / `uniqueContributions()`

## Pary komplementarne

**Co mówi:** kto jest silny tam, gdzie druga osoba traci energię.

**Jak liczymy:** dla każdej pary liczymy talenty, które jedna osoba ma w Top 10, a druga na pozycji 30-34, w obie strony. Siła pary to ich łączna liczba. Pary z wynikiem 0 pomijamy.

**Niepełne profile:** osoba bez pozycji 30-34 nie może zostać „pokryta”, ale może pokrywać innych.

**Ograniczenia:** to inna definicja niż [synergia pary](synergy.md), która patrzy na domeny w Top 15 i wymaga też wspólnego gruntu.

**Kod:** `complementary_pairs()` / `complementaryPairs()`

## Specjalista domenowy

**Co mówi:** osoba ma bardzo skupiony profil i może potrzebować wsparcia w innych obszarach.

**Jak liczymy:** co najmniej 4 z jej 5 najwyższych talentów należą do jednej domeny.

**Kod:** `check_domain_specialist()` / `checkDomainSpecialist()`
