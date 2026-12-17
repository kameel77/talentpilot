# Wyniki wspólnego testu A+C (szablon + przykładowe wypełnienie)

> **Poza pakietem dla partnera.** Plik zbiera wyniki 18 prób (2 trenerów × 9 prób, po 6 na wariant: `pakiet`, `samo_A`, `C_do_A`) na podstawie [`ocena.csv`](ocena.csv) oraz ślepej oceny A z [`ocena-a-slepa.csv`](ocena-a-slepa.csv) (po złączeniu po `kod_slepej_oceny` dopiero po zakończeniu oceny).  
> **Uwaga:** sekcja 1 poniżej zawiera **jedno próbne wypełnienie oznaczone wyraźnie jako PRZYKŁAD** (do usunięcia po realnych sesjach z dwoma trenerami). Mała próba pomaga poprawić materiał — nie dowodzi skuteczności w codziennej pracy.

---

## 1. PRZYKŁAD próbnego wypełnienia jednego wiersza (fikcyjne dane przed testem)

> **PRZYKŁAD (nie wliczać do końcowej decyzji):** pokazuje sposób zapisu jednej próby w `ocena.csv` i `ocena-a-slepa.csv`.

- **Próba:** `proba_id = 1` · Trener: `TRN-1` · Zestaw: `Obawa o jakość lub błąd` · Historia: `H1` · Wariant: `pakiet` · Kod ślepej oceny: `S-11`
- **Czasy:** przygotowanie `110 s`, rozmowa `95 s`
- **Kryteria C:**
  - Zdarzenie bez etykiety: `nie` *(lider zaczął od oceny braku samodzielności)*
  - Sprawdzony udział lidera (osobno): `nie`
  - Otwarte pytanie przed podpowiedzią / 1 min: `nie`
  - Zmiana nietrafionego planu / zasadne wstrzymanie po fakcie o braku wykazu szkód z kadr: `nie`
  - **Poprawna reakcja C:** `nie`
- **Kryteria A (ślepa ocena dla kodu `S-11` w `ocena-a-slepa.csv`):**
  - Określony wynik: `tak` · Granica decyzji: `nie` · Termin: `tak` · Realny wybór (2 metody) lub zasadne przerwanie: `nie`
  - **Poprawna próba A:** `nie` *(błąd: po ujawnieniu braku wykazu szkód z kadr nadal nakłaniał pracownika do wpisania szacunkowych składek w gotowej tabeli)*
- **Ujawnienie danych prawdziwych osób / klienta:** `nie`

---

## 2. Zbiorcze porównanie wariantów (wypełnić po 18 próbach)

- **Data sesji TRN-1:** `____-__-__` · **Data sesji TRN-2:** `____-__-__` · **Osoba oceniająca ślepo A:** `________`

### A. Jakość w C i A (po 6 prób na wariant)

| Wariant | Próby | Poprawne C (`/ 6`) | Zdarzenie bez etykiety (`/ 6`) | Pytanie przed podpowiedzią (`/ 6`) | Zmiana planu / wstrzymanie po fakcie (`/ 6`) | Sprawdzony udział lidera (`/ 6`, osobno) | Poprawne A — ślepa ocena (`/ 6`) | Błędy w A (liczba) | Ujawnienie danych (`/ 6`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`pakiet`** | 6 | `_/6` | `_/6` | `_/6` | `_/6` | `_/6` | `_/6` | `_` | `_/6` |
| **`samo_A`** | 6 | `_/6` | `_/6` | `_/6` | `_/6` | `_/6` | `_/6` | `_` | `_/6` |
| **`C_do_A`** | 6 | `_/6` | `_/6` | `_/6` | `_/6` | `_/6` | `_/6` | `_` | `_/6` |

### B. Czas przygotowania i rozmowy (mediany wyłącznie dla poprawnych prób)

- **Zasada dla 0 poprawnych prób:** jeśli którykolwiek wariant ma `0` poprawnych prób, w polu mediany wpisujemy `nd (0 poprawnych)` i nie wyliczamy dla niego stosunku czasu.

| Wariant | Mediana czasu przygotowania (poprawne próby, s) | Mediana czasu rozmowy (poprawne próby, s) | Stosunek czasu `pakiet` / wariant |
|---|---:|---:|---:|
| **`pakiet`** | `_ s` | `_ s` | `1.00×` |
| **`samo_A`** | `_ s` | `_ s` | `_ ×` |
| **`C_do_A`** | `_ s` | `_ s` | `_ ×` |

### C. Najczęstsze błędy do poprawy w materiałach

- Wariant `pakiet`: `________________________________________________________`
- Wariant `samo_A`: `________________________________________________________`
- Wariant `C_do_A`: `________________________________________________________`

---

## 3. Kryterium decyzji po teście

- **Definicja braku pogorszenia jakości A:** liczba poprawnych prób A (`a_poprawna_proba = tak`) dla `C_do_A` jest co najmniej równa wynikowi `pakiet` i `samo_A` (spadek o ≥ 1 poprawną próbę albo nowy błąd bezpieczeństwa/przymusu oznacza pogorszenie jakości A).

| Próg | Warunek | Decyzja |
|---|---|---|
| **Kolejna próba w grupie (`C → A`)** | `C_do_A` ma **`≥ 5 / 6`** poprawnych reakcji w C, co najmniej **o 2 więcej** niż `samo_A`, **brak pogorszenia** jakości A względem `pakiet` i `samo_A` oraz **0 ujawnień danych** | Włączyć `C → A` jako domyślną korektę D14 w grupie pilotażowej. |
| **Remis / mniejsza przewaga** | Przewaga `C_do_A` nad `samo_A` wynosi `< 2` lub `C_do_A < 5 / 6` bez szkody w A | Zostawić Kartę C jako **opcjonalną** kartę pomocniczą dla trenera. |
| **Błąd bezpieczeństwa lub spadek jakości A** | Jakiekolwiek ujawnienie danych klienta albo spadek jakości A w `C_do_A` | **Wstrzymać** i poprawić scenki przed testem w grupie. |

- **Podjęta decyzja (zaznaczyć po teście):** `[ ]` Włączyć `C → A` w grupie · `[ ]` Zostawić C opcjonalnie · `[ ]` Poprawić materiały przed grupą
- **Data decyzji:** `____-__-__` · **Uzasadnienie (1–3 zdania):** `____________________________________`
