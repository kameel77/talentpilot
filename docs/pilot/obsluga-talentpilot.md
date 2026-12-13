# Obsługa wewnętrzna TalentPilot: pilot P3, dostęp do aplikacji, rejestr i koszty

> **Dokument wyłącznie dla zespołu TalentPilot (Kamil / superadmin / obsługa operacyjna).**  
> Nie przekazywać trenerom ani firmom partnerskim — zawiera wewnętrzne koszty czasu, marżę, progi biznesowe i procedurę API superadmina.

---

## 1. Co dostaje trener przed startem (trener nie ma dostępu do repozytorium)

Trener z firmy szkoleniowej nie korzysta z GitHuba ani z repozytorium kodu i nie otwiera surowych plików `.md`. Przed startem grupy opiekun po stronie TalentPilot **nadaje kod grupy (`grupa_id`)** i przekazuje partnerowi / trenerowi gotowy pakiet z katalogu [`docs/pilot/pakiet-trenera/`](pakiet-trenera/) (wygenerowany ze źródeł `.md` za pomocą `docs/pilot/build_pakiet.py` zgodnie z [`docs/pilot/README.md`](README.md)):
1. `zacznij-tutaj.pdf` / `zacznij-tutaj.docx` — krótka mapa pakietu dla trenera;
2. `instrukcja-trenera.pdf` / `instrukcja-trenera.docx` (z [`docs/pilot/instrukcja-trenera.md`](instrukcja-trenera.md)) — instrukcja prowadzenia programu, harmonogram, rozmowa z HR i checklista;
3. karty ćwiczenia dla liderów (z [`docs/pilot/delegowanie.md`](delegowanie.md)): `delegowanie-do-druku-z-mocna-strona.docx` / `.pdf` (1 strona A4), `delegowanie-do-druku-bez-profilu.docx` / `.pdf` (1 strona A4), `delegowanie-do-telefonu.docx` / `.pdf` oraz `delegowanie-zasady-i-przyklady.docx` / `.pdf`;
4. `pomiar.xlsx` (kopia robocza [`docs/pilot/pomiar.xlsx`](pomiar.xlsx) zapisana z wyliczonymi wartościami) — arkusz do umieszczenia wyłącznie u klienta (przed startem trener czyści dane przykładowe wg `5_Instrukcja_i_Retencja`);
5. `raport-hr.docx` / `raport-hr.pdf` (z [`docs/pilot/raport-hr.md`](raport-hr.md) z ustawieniami: **czcionka 11 pt, marginesy 15 mm**, format A4) — wzór jednostronicowego raportu decyzji HR (przed sprzedażą na danych fikcyjnych, po programie do wypełnienia sumami z `1_Podsumowanie_Sumy` oraz próbką HR);
6. `rejestr-grup.xlsx` — opcjonalny pusty rejestr grup dla partnera/trenera (bez wewnętrznych kolumn kosztowych TalentPilot).

Wewnętrzny rejestr zamówień i kosztów ([`docs/pilot/rejestr-grup.csv`](rejestr-grup.csv)) zostaje po stronie TalentPilot i nie jest wysyłany partnerowi.

---

## 2. Ręczne nadanie dostępu i okresu próbnego w aplikacji (superadmin, bez zmian w kodzie)

Ścieżka podstawowa pilota działa całkowicie bez aplikacji. Jeśli jednak partner/trener korzysta z aplikacji TalentPilot, przed importem PDF albo dodaniem grupy musi mieć zapewnioną właściwą organizację klienta, limit profili na całą grupę (`N = 8–12`) oraz aktywny okres próbny (lub płatny plan `Pro` / `Studio`) co najmniej do **Dnia 28 + 7 dni buforu**.

### A. Jak działa rozliczanie przy drugim trenerze (`primary_coach` i `/api/billing/status`)

Na podstawie `backend/services/plan_limits.py` i `backend/routers/billing.py`:
1. **Co widzi trener w UI:** ekran **Ustawienia → Rozliczenia** (`/dashboard/settings/billing`) wywołuje `GET /api/billing/status` bez nagłówka `X-Organization-Id` (`resolve_billing_organization(db, current_user)` bez `target_org_id`). Zalogowany coach widzi tam **wyłącznie stan własnego workspace'u**, a nie stan wybranej w nagłówku firmy klienta.
2. **Kto faktycznie pokrywa limit firmy klienta:**
   - Jeśli organizacja klienta ma **własny płatny plan** (`plan != "free"` lub `subscription_status == "active"`), **rozlicza się sama — także wtedy, gdy nie ma własnego administratora**.
   - Jeśli nie ma własnego płatnego planu, ale ma własnego nie-superadmina `ADMIN` (lub własnego `COACH`), limit i `trial_ends_at` są sprawdzane **na samej organizacji klienta**.
   - Jeśli organizacja klienta **nie ma** własnego planu płatnego ani własnego `ADMIN`/`COACH` (`is_coach_client_org_candidate == True`), wszystkie profile w tej firmie są rozliczane na **workspace pierwszego aktywnego trenera** przypiętego do tej firmy (`primary_coach`, czyli najstarszy rekord `OrganizationAccess.id` wśród aktywnych trenerów).
3. **Konsekwencja dla drugiego trenera:** jeśli np. trener `TRN-01` jako pierwszy podpiął firmę `EMP-BETA`, a drugą grupę w `EMP-BETA` prowadzi `TRN-02`, samo przedłużenie okresu próbnego na workspace'ie `TRN-02` **nic nie zmieni** dla importu w `EMP-BETA` — limity dalej sprawdzane są wobec workspace'u `TRN-01`!

### B. Procedura krok po kroku dla superadmina (brak UI w panelu — ręczne wywołanie API)

W panelu administracyjnym nie ma jeszcze przycisku do nadawania okresu próbnego (`frontend/lib/api.ts`: Phase 1, brak UI). Superadmin wykonuje operację ręcznie przed startem grupy (bez automatycznych przedłużeń i bez zmian w kodzie aplikacji):

1. **Ustal właściwą organizację rozliczającą (`organization_id`):**
   - Sprawdź przez `GET /api/admin/organizations`, czy firma klienta ma **własny aktywny płatny plan** (`plan != "free"` lub `subscription_status == "active"`). Jeśli tak — **rozlicza się sama** (także bez własnego administratora). **Ważne:** przy aktywnym płatnym planie **nie wywołuj** `PATCH /api/admin/organizations/{id}/billing` z `trial_ends_at`, ponieważ ustawia ono `subscription_status` na `trialing` i psuje aktywny status płatnego planu!
   - Jeśli firma klienta nie ma własnego płatnego planu, sprawdź w `GET /api/admin/users`, czy ma własnego nie-superadmina `ADMIN`-a — jeśli tak, rozlicza się sama (`organization_id` tej firmy).
   - Jeśli nie ma ani własnego płatnego planu, ani własnego `ADMIN`-a — sprawdź dostęp trenerów:
     - **Uwaga techniczna:** `GET /api/admin/users` zwraca jedynie listę `organizations_access` (same ID firm) bez kolejności nadania, więc przy dwóch lub więcej trenerach **nie wskaże, kto był pierwszy**. W takim przypadku superadmin ustala `primary_coach` przez **odczyt tylko do odczytu** najniższego `OrganizationAccess.id` w tabeli `organization_access` złączonej z `users` (`role = 'coach'`, `is_active = true`, `organization_id IS NOT NULL`), a następnie bierze `organization_id` **workspace'u tego pierwszego trenera** (`is_workspace = true`).
     - **Gdy żaden trener nie ma jeszcze dostępu do tej firmy klienta:** najpierw nadaj trenerowi dostęp (krok 2 poniżej), a dopiero potem ustal według powyższych reguł, która organizacja rozlicza tę firmę (pierwszy przypięty trener staje się wtedy `primary_coach`, jeśli firma nie ma własnego płatnego planu ani `ADMIN`-a).
2. **Nadaj trenerowi dostęp do firmy klienta (jeśli go jeszcze nie ma):**
   - `POST /api/admin/users/{user_id}/organization-access`
   - Ciało: `{"organization_id": <ID_FIRMY_KLIENTA>, "has_access": true}`
3. **Nadaj lub przedłuż ręcznie okres próbny na ustalonej organizacji rozliczającej (tylko gdy nie ma aktywnego płatnego planu!):**
   - Upewnij się jeszcze raz, że docelowa `billing_organization_id` **nie ma aktywnego płatnego planu** (nie nadpisuj `subscription_status = "active"` statusem `trialing`).
   - `PATCH /api/admin/organizations/{billing_organization_id}/billing`
   - Ciało (data `trial_ends_at` co najmniej na `D28 + 7 dni`):
     ```json
     {
       "trial_ends_at": "2027-01-20T23:59:59Z"
     }
     ```
   - Endpoint (`backend/routers/admin.py`) ustawia jednocześnie `subscription_status = "trialing"`, dzięki czemu dla organizacji rozliczającej zniesiony jest limit `Free` (`0` nowych firm klienckich i `3` profile) na czas całego programu — bez udziału Stripe i bez ręcznej edycji bazy danych.
4. **Potwierdź trenerowi gotowość przed importem:**
   - Ponieważ drugi trener nie widzi w swoich ustawieniach statusu workspace'u `primary_coach`, **superadmin bezpośrednio potwierdza trenerowi**:
     - dokładną nazwę firmy klienta do wybrania w przełączniku w prawym górnym rogu,
     - fakt, że właściwa organizacja rozliczająca ma aktywny trial do konkretnej daty (`> D28`) oraz wystarczający limit profili dla całej grupy (`N`).

---

## 3. Odbiór danych od trenera po dniu 29 (bez PII)

Po zamknięciu rozmowy z HR (`D29+`) opiekun TalentPilot odbiera od trenera wyłącznie dane zbiorcze do wpisania w [`rejestr-grup.csv`](rejestr-grup.csv):
- identyfikatory kodowe (`grupa_id` nadane przez TalentPilot przed startem, `partner_id`, `pracodawca_id`, `trener_kod`) i ścieżkę narzędzi (`sciezka_narzedzi`),
- daty (`data_d0_start`, `data_d7`, `data_d14`, `data_d28_koniec`, `data_rozmowy_hr`),
- sumy z zakładki `1_Podsumowanie_Sumy` arkusza `pomiar.xlsx` (`n_zaproszonych_d0`, `proby_1_do_d7`, `powtorki_d22_28`),
- sumy z `4_Proba_HR_Klient` (`hr_przed_spelnione`, `hr_przed_dostepne`, `hr_po_spelnione`, `hr_po_dostepne`),
- **łączną liczbę braków danych grupy (`B21`) oraz 1–2 główne bariery grupowe bez liczb (`B22:B23`)** (oraz ewentualny dopisek o mniejszej liczbie spraw HR `< 5` do dnia 42) — ponieważ w `rejestr-grup.csv` nie ma na nie osobnych kolumn, opiekun TalentPilot zapisuje je w polu **`uwagi`**,
- wynik decyzji HR (`decyzja_hr`, `data_kolejnej_grupy`, ewentualnie `powod_odmowy`),
- **nigdy** nie odbieramy arkusza `pomiar.xlsx`, nazwisk liderów ani treści zadań.

---

## 4. Cennik, rejestr zamówień i kontrola kosztów (`docs/pilot/rejestr-grup.csv`)

Plik [`rejestr-grup.csv`](rejestr-grup.csv) jest pustym wzorem (nagłówek z 38 kolumnami). Każdy uruchomiony lub wyceniony proces zapisujemy jako jeden wiersz (bez danych osobowych).

### Zasada cenowa (decyzja Kamila z 13.12.2026)

- **Partner sam ustala cenę końcową dla HR** (kolumna `kwota_oferty_hr_netto_pln` jest opcjonalna — wpisujemy ją, jeśli partner ją ujawni; w przykładach poniżej używamy kwoty fikcyjnej).
- **TalentPilot pobiera stałe `1 500 zł netto` za grupę** (`cena_talentpilot_netto_pln = 1500`).

### 5 obowiązkowych rozróżnień w rejestrze

| Zdarzenie | Jak zapisać w `rejestr-grup.csv` | Zasada interpretacji |
|---|---|---|
| **1. Oferta** | `etap_zamowienia = oferta`, wypełniona `data_oferty`, `cena_talentpilot_netto_pln = 1500` (opcjonalnie `kwota_oferty_hr_netto_pln`). | Przedstawienie oferty sponsorowi HR przez partnera (bez wpłaty). Rabat ukryty w cenie warsztatu nie liczy się jako osobne zamówienie. |
| **2. Zaliczka** | `etap_zamowienia = zaliczka`, `data_zaliczki`, `kwota_zaliczki_netto_pln` (modelowo `750`). | Pierwsza wpłata partnera przed startem grupy. |
| **3. Pełna wpłata** | `etap_zamowienia = pelna_wplata`, `data_pelnej_wplaty`, `kwota_wplacona_razem_netto_pln` (`1500`). | Pełne rozliczenie grupy przez partnera z TalentPilot. |
| **4. Powrót partnera** | `powrot_partnera = tak` (kolejny wiersz dla tego samego `partner_id`). | Ten sam partner szkoleniowy zamawia kolejną grupę — także u nowego pracodawcy. Mierzy powtarzalność kanału partnerskiego. |
| **5. Powrót tego samego pracodawcy** | `powrot_tego_samego_pracodawcy = tak` (kolejny wiersz dla tego samego `pracodawca_id`). | Ten sam pracodawca zamawia kolejną grupę po poprzedniej. Mierzy faktyczną retencję klienta końcowego. |

### Liczenie kosztu TalentPilot na grupę (cel: maks. 450 zł)

Koszt bezpośredni obejmuje **czas Kamila** (liczony zawsze wg stawki **200 zł/h**, nawet gdy Kamil nie pobiera wynagrodzenia) oraz **koszt narzędzi**:

```text
koszt_czasu_kamila_pln = (czas_kamila_min / 60) * stawka_kamila_pln_h
koszt_talentpilot_razem_pln = koszt_czasu_kamila_pln + koszt_narzedzi_pln
```

| Składnik kosztu | Limit budżetu (cel) | Grupa prowadzona bez Kamila (cel operacyjny) |
|---|---|---|
| Czas Kamila (`czas_kamila_min` × `200 zł/h`) | maks. **120 min (2 h) = 400 zł** | **0–15 min = 0–50 zł** (wysłanie plików / ewentualny trial / wpis do rejestru) |
| Koszt narzędzi (`koszt_narzedzi_pln`) | maks. **50 zł** | **0–50 zł** (`0 zł` dla kalendarza i arkusza; do `50 zł` przy użyciu aplikacji/AI) |
| **Koszt TalentPilot razem** | **≤ 450 zł** (`czy_w_limicie_450_pln = tak`) | **0–100 zł** (marża bezpośrednia ≥ `1 400 zł` z `1 500 zł` przed kosztem pozyskania) |

### Słownik pól `rejestr-grup.csv`

- **Identyfikacja (kody bez PII):** `grupa_id`, `partner_id`, `pracodawca_id`, `trener_kod`, `czy_bez_kamila` (`tak`/`nie`), `powrot_partnera` (`tak`/`nie`), `powrot_tego_samego_pracodawcy` (`tak`/`nie`).
- **Sprzedaż i płatności:** `etap_zamowienia` (`oferta` | `zaliczka` | `pelna_wplata` | `odmowa` | `anulowana`), `data_oferty`, `kwota_oferty_hr_netto_pln` *(opcjonalna cena partnera dla HR)*, `cena_talentpilot_netto_pln` *(stałe 1500)*, `data_zaliczki`, `kwota_zaliczki_netto_pln`, `data_pelnej_wplaty`, `kwota_wplacona_razem_netto_pln`, `powod_odmowy`.
- **Harmonogram:** `sciezka_narzedzi` (`kalendarz_i_arkusz` | `kalendarz_arkusz_i_aplikacja`), `data_d0_start`, `data_d7`, `data_d14`, `data_d28_koniec`, `data_rozmowy_hr` *(po zebraniu 5 spraw od dnia 29 lub najpóźniej po dniu 42 i przygotowaniu raportu `raport-hr.md`)*.
- **Wynik zbiorczy (tylko sumy):** `n_zaproszonych_d0`, `proby_1_do_d7`, `powtorki_d22_28`, `hr_przed_spelnione`, `hr_przed_dostepne`, `hr_po_spelnione`, `hr_po_dostepne`, `decyzja_hr` (`kolejna grupa` | `decyzja odroczona` | `brak kontynuacji` | `oczekuje`), `data_kolejnej_grupy`.
- **Koszt TalentPilot i notatka:** `czas_kamila_min`, `stawka_kamila_pln_h`, `koszt_czasu_kamila_pln`, `koszt_narzedzi_pln`, `koszt_talentpilot_razem_pln`, `czy_w_limicie_450_pln` (`tak`/`nie`), `uwagi` *(tu zapisujemy łączną liczbę braków danych grupy z `B21`, 1–2 główne bariery bez liczb z `B22:B23` oraz ewentualny dopisek o próbie HR `< 5` spraw do D42)*.

### Fikcyjny przykład wypełnienia (nie wpisywać do pustego wzoru CSV)

> Wartość `3000` w `kwota_oferty_hr_netto_pln` poniżej jest **kwotą fikcyjną (przykładową)** — cenę końcową dla HR ustala partner; stała opłata dla TalentPilot to `1 500 zł netto`.

| Pole | Grupa 1 (pierwsza u partnera) | Grupa 2 (druga grupa tego samego pracodawcy, bez Kamila) | Grupa 3 (ten sam partner, nowy pracodawca, oferta w toku) |
|---|---|---|---|
| `grupa_id` | `GRP-2026-01` | `GRP-2026-02` | `GRP-2026-03` |
| `partner_id` | `PTR-ALFA` | `PTR-ALFA` | `PTR-ALFA` |
| `pracodawca_id` | `EMP-BETA` | `EMP-BETA` | `EMP-GAMMA` |
| `trener_kod` | `TRN-01` | `TRN-02` | `TRN-02` |
| `czy_bez_kamila` | `nie` | `tak` | `tak` |
| `powrot_partnera` | `nie` | `tak` | `tak` |
| `powrot_tego_samego_pracodawcy` | `nie` | `tak` | `nie` |
| `etap_zamowienia` | `pelna_wplata` | `zaliczka` | `oferta` |
| `kwota_oferty_hr_netto_pln` *(fikcyjna)* | `3000` *(fikcyjna)* | `3000` *(fikcyjna)* | `3000` *(fikcyjna)* |
| `cena_talentpilot_netto_pln` | `1500` | `1500` | `1500` |
| `kwota_zaliczki_netto_pln` | `750` | `750` | `0` |
| `kwota_wplacona_razem_netto_pln` | `1500` | `750` | `0` |
| `sciezka_narzedzi` | `kalendarz_i_arkusz` | `kalendarz_i_arkusz` | `kalendarz_arkusz_i_aplikacja` |
| `n_zaproszonych_d0` / `proby_1_do_d7` / `powtorki_d22_28` | `10` / `7` / `5` | `10` / `8` / `6` | `—` / `—` / `—` |
| `hr_przed_spelnione` / `hr_po_spelnione` (z 5) | `1` / `3` | `—` / `—` | `—` / `—` |
| `decyzja_hr` / `data_kolejnej_grupy` | `kolejna grupa` / `2027-02-01` | `oczekuje` / `—` | `oczekuje` / `—` |
| `czas_kamila_min` × `200 zł/h` + `koszt_narzedzi_pln` | `90 min` (`300 zł`) + `0 zł` = `300 zł` | `15 min` (`50 zł`) + `0 zł` = `50 zł` | `10 min` (`33,33 zł`) + `50 zł` = `83,33 zł` |
| `czy_w_limicie_450_pln` | `tak` | `tak` | `tak` |

---

## 5. Progi przerwania i decyzje biznesowe TalentPilot (po zamknięciu grupy)

1. **Powtórka poniżej 30% w dwóch kolejnych grupach:** wstrzymać skalowanie i uprościć ćwiczenie z `delegowanie.md` przed kolejną ofertą.
2. **Koszt TalentPilot > 450 zł na grupę:** zatrzymać otwieranie kolejnych grup z obsługą ręczną, sprawdzić, co pochłonęło czas Kamila (np. wsparcie aplikacji zamiast arkusza), i usunąć ten koszt przed następną grupą.
3. **Brak ponowienia ze strony partnerów (0 ponowień do D90) lub brak powrotu pracodawcy:** nie obiecywać stałych kontraktów i zamknąć albo zawęzić Wariant A zgodnie z progami strategii z 13.12.2026.
