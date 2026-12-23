# Wskaźniki profilu i organizacji

## Dominująca domena

**Co mówi:** w której domenie osoba ma najwięcej najsilniejszych talentów.

**Jak liczymy:** domena z największą liczbą talentów w Top 5. Przy remisie wygrywa domena z najwyższą pozycją, np. przy układzie 2-2-1 ta, do której należy talent bliższy #1.

**Rozbieżność:** etykieta domeny na kartach osób w widoku zespołu liczy talenty z Top 15 (lub Top 5, zależnie od przełącznika), a przy remisie bierze stałą kolejność: Wykonywanie, Wpływ, Relacje, Strategia. Ta sama osoba może więc mieć na karcie inną domenę niż w profilu.

**Niepełne profile:** Top 5 wystarcza.

**Kod:** `dominant_domain()` w `backend/services/team_graph_service.py`, `my-talents/page.tsx`, `users/[id]/page.tsx`; karty: `MemberProfileCards.tsx`

## Balans domen

**Co mówi:** ile talentów z Top 15 przypada na każdą domenę.

**Jak liczymy:** zwykłe zliczanie, bez wag. Długość paska jest względna: w profilu wobec najliczniejszej domeny tej osoby, a w porównaniu 1:1 wobec wyższej z dwóch liczb w danej domenie. Porównuj liczby, a nie długości pasków między domenami.

**Niepełne profile:** zliczamy to, co jest, więc profil Top 5 ma w sumie 5 talentów.

**Ograniczenia:** talent #1 i #15 liczą się tak samo. [Synergia pary](synergy.md) używa wag, więc może dać inny obraz niż te paski.

**Kod:** `DomainSummary` w `my-talents/page.tsx` i `users/[id]/page.tsx`, `domain_balance` w `backend/services/compare_service.py`

## Rozkład domen organizacji

Widoczny na ekranie Przegląd.

**Co mówi:** jaki procent zaimportowanych talentów widocznych osób należy do każdej domeny.

**Jak liczymy:** liczba talentów w domenie / liczba wszystkich zaimportowanych talentów, **bez ograniczenia pozycji**.

**Ograniczenia:** pełny profil zawsze zawiera wszystkie 34 talenty, czyli 9/8/9/8. Przy samych pełnych profilach wynik to zawsze 26/24/26/24%, niezależnie od ludzi. Coś mówi tylko wtedy, gdy dominują profile Top 5 lub częściowe.

**Kod:** `backend/routers/dashboard.py`, przeliczenie na procenty w `dashboard/page.tsx`

## Pokrycie talentami

**Co mówi:** jaka część osób ma zaimportowane talenty.

**Jak liczymy:** osoby z co najmniej jednym talentem / wszystkie osoby. Na Przeglądzie są to osoby widoczne dla użytkownika. Na dashboardzie coacha liczymy to dla każdego klienta oraz łącznie, z klientami indywidualnymi. Bez osób wynik to 0%.

**Niepełne profile:** Top 5 liczy się tak samo jak pełne 34, więc 100% nie oznacza kompletnych profili.

**Kod:** `backend/routers/dashboard.py`, `dashboard/page.tsx`, `CoachDashboard.tsx`
