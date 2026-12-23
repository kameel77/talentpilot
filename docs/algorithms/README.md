# Algorytmy wskaźników

Opis tego, jak aplikacja wylicza wskaźniki pokazywane użytkownikom: co znaczą, z jakich danych korzystają i czego nie mówią. Dokumenty opisują **stan kodu na tym branchu**, a nie plany. Plany są w `docs/superpowers/specs/`.

## Indeks

| Wskaźnik | Gdzie widoczny | Dokument | Kod |
|---|---|---|---|
| Synergia pary | Porównanie 1:1, Wskazówki | [synergy.md](synergy.md) | `backend/services/synergy_service.py` |
| Ranking talentów zespołu | Widok zespołu | [team-analytics.md](team-analytics.md#ranking-talentów-zespołu) | `team_graph_service.py`, `team-algorithms.ts` |
| Siła domen zespołu („Potencjał Domenowy”) | Widok zespołu, API | [team-analytics.md](team-analytics.md#siła-domen-zespołu) | jw. |
| Luki zespołowe | Widok zespołu, kontekst AI | [team-analytics.md](team-analytics.md#luki-zespołowe) | jw. |
| Krytyczne zależności (SPOF) | Widok zespołu, kontekst AI | [team-analytics.md](team-analytics.md#krytyczne-zależności-spof) | jw. |
| Odporność zespołu | Widok zespołu, kontekst AI | [team-analytics.md](team-analytics.md#odporność-zespołu) | jw. |
| Unikalny wkład | Widok zespołu, kontekst AI | [team-analytics.md](team-analytics.md#unikalny-wkład) | jw. |
| Pary komplementarne | Widok zespołu, API | [team-analytics.md](team-analytics.md#pary-komplementarne) | jw. |
| Specjalista domenowy | Widok zespołu | [team-analytics.md](team-analytics.md#specjalista-domenowy) | jw. |
| Dominująca domena | Profil, Moje talenty, kontekst AI, API zespołu | [profile-metrics.md](profile-metrics.md#dominująca-domena) | strony profilu, `team_graph_service.py` |
| Balans domen | Profil, Moje talenty, Porównanie, Wskazówki | [profile-metrics.md](profile-metrics.md#balans-domen) | strony profilu, `compare_service.py` |
| Rozkład domen organizacji | Przegląd | [profile-metrics.md](profile-metrics.md#rozkład-domen-organizacji) | `routers/dashboard.py` |
| Pokrycie talentami | Przegląd, dashboard coacha | [profile-metrics.md](profile-metrics.md#pokrycie-talentami) | `routers/dashboard.py`, `CoachDashboard.tsx` |

Pełne ścieżki: `backend/services/team_graph_service.py`, `frontend/lib/team-algorithms.ts`.

Poza zakresem są parametry techniczne niewidoczne dla użytkownika (np. progi wyszukiwania w bazie wiedzy) oraz limity planów.

## Wspólne pojęcia

- **Pozycja (rank):** miejsce talentu w raporcie Gallupa, od 1 (najsilniejszy) do 34.
- **Domeny:** Wykonywanie (9 talentów), Wywieranie wpływu (8), Budowanie relacji (9), Myślenie strategiczne (8).
- **Top 5 / 10 / 15:** talenty o pozycji nie wyższej niż 5 / 10 / 15. **Bottom 5:** pozycje 30-34.
- **Kompletność profilu:** osoba może mieć pełne 34 pozycje, samo Top 5 albo profil częściowy. Każdy wskaźnik opisuje, co wtedy robi.

Żaden z tych wskaźników nie jest zwalidowanym narzędziem psychometrycznym ani metryką Gallupa. To heurystyki TalentPilot oparte na pozycjach talentów.

## Znane rozbieżności i ograniczenia

Stwierdzone przy tworzeniu tej dokumentacji (2026-12-23), nienaprawione:

1. **Luki zespołowe mają dwa mianowniki.** Ekran liczy procent od wszystkich osób z talentami, a backend (API i kontekst AI) tylko od osób mających w profilu jakąś pozycję 30 lub dalszą. W zespole z profilami Top 5 asystent AI może podać inny procent niż ekran. [Szczegóły](team-analytics.md#luki-zespołowe)
2. **Rozkład domen organizacji prawie nie zależy od ludzi, gdy profile są pełne.** Liczy wszystkie zaimportowane talenty, a pełny profil zawsze ma 9/8/9/8 talentów, czyli 26/24/26/24%. [Szczegóły](profile-metrics.md#rozkład-domen-organizacji)
3. **„Uzupełnianie się” ma dwie definicje.** Synergia pary patrzy na domeny w Top 15, a pary komplementarne na pojedyncze talenty Top 10 wobec Bottom 5. Ta sama para może wypaść różnie.
4. **Dominująca domena na kartach osób liczy się inaczej niż w profilu.** Karty używają Top 15 i innej reguły remisu. [Szczegóły](profile-metrics.md#dominująca-domena)

## Zasady utrzymania

1. Zmiana wzoru, wagi, progu, zakresu danych lub etykiety wskaźnika wymaga aktualizacji dokumentu **w tym samym PR**.
2. Nowy wskaźnik dostaje opis i wiersz w indeksie, zanim trafi do `dev`.
3. Usunięty wskaźnik znika z indeksu i z dokumentu.
4. Wskaźniki zespołu są liczone w dwóch miejscach (Python i TypeScript). Zmieniaj oba oraz wspólny plik wzorcowy `tests/fixtures/team_graph_golden.json`.
5. Gdy dokument i kod się różnią, obowiązuje kod, a różnicę trzeba naprawić lub dopisać do listy powyżej.

Szablon opisu: **Co mówi** (jedno zdanie językiem użytkownika) · **Dane wejściowe** · **Jak liczymy** · **Jak czytać** · **Niepełne profile** · **Ograniczenia** · **Kod**.
