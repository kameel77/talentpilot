# Strona decyzji HR — program delegowania po warsztacie

> **WZÓR NA DANYCH FIKCYJNYCH (do pokazania sponsorowi HR przed złożeniem oferty).**  
> Wszystkie liczby poniżej pochodzą z fikcyjnego przykładu w arkuszu `docs/pilot/pomiar.xlsx` (zakładka `1_Podsumowanie_Sumy`). Raport zawiera wyłącznie sumy dla całej grupy — bez nazwisk, kodów uczestników, talentów, cytatów i małych podgrup.

---

## 1. Dane grupy i zakres pomiaru

* **Organizacja i grupa (fikcyjna):** Firma Przykładowa Sp. z o.o. — Grupa 1
* **Okres programu (4 tygodnie):** Dzień 0 (`2026-11-16`) – Dzień 28 (`2026-12-14`)
* **Liczba zaproszonych `N` (zamrożona w Dniu 0):** **10 osób**
* **Zasada mianownika:** liczba `N = 10` nie zmienia się po starcie programu. Osoby, które nie otworzyły karty lub nie wysłały odpowiedzi, pozostają w wyniku.

---

## 2. Ile osób zastosowało delegowanie (samodzielna powtórka)

| Wskaźnik grupowy (`N = 10`) | Wynik | Odsetek z `N` | Co dokładnie się liczy |
|---|---:|---:|---|
| **Pierwsza próba do Dnia 7** (`D0–D7`) | **7 / 10** | **70%** | Odpowiedź „pracownik wybrał metodę” i wypełnione pytanie kontrolne „Co pracownik zdecydował sam?”. |
| **Samodzielna powtórka w dniach 22–28** (`Tydzień 4`) | **5 / 10** | **50%** | Wcześniejsza 1. próba do D7 + inny dzień w D22–D28 + inne zadanie potwierdzone przez trenera + brak indywidualnego przypomnienia w T4. |

### Dlaczego wynik w Tygodniu 4 wynosi 5, a nie więcej (rozliczenie z `N = 10`)

* **1 osoba** powtórzyła zadanie w D22–D28 dopiero po indywidualnym przypomnieniu trenera — wyłączona z wyniku samodzielnych powtórek.
* **1 osoba** zgłosiła próbę w D22–D28, ale trener nie potwierdził, że była to inna sytuacja i inne zadanie — nie podnosi wyniku.
* **1 osoba** w Tygodniu 1 podała pracownikowi własną metodę (brak zaliczonej 1. próby), więc użycie w Tygodniu 4 nie liczy się jako powtórka.
* **1 osoba** jedynie otworzyła kartę w Tygodniu 1 bez wysłania wpisu — samo otwarcie nie podnosi wyniku.
* **1 osoba** nie udzieliła żadnej odpowiedzi — pozostaje w zamrożonym mianowniku `N = 10`.
* **2 duplikaty** wpisów w rejestrze zdarzeń zostały odfiltrowane i nie zwiększyły żadnego wskaźnika.

---

## 3. Korekta barier w Tygodniach 2–3 (tylko sumy)

* **Jednorazowa pomoc trenera w Tygodniach 2–3:** **4 / 10 osób (40%)**. W Tygodniu 4 trener nie wysyłał indywidualnych ponagleń.
* **Kategorie barier zgłoszonych w grupie (`N = 10`):**
  * Obawa o jakość lub błąd: **3**
  * Presja czasu (szybciej zrobić samemu): **2**
  * Brak gotowego zadania do delegowania: **1**
  * Brak zgłoszonej bariery (poszło gładko): **2**
  * Brak danych / brak odpowiedzi o barierze: **2**

---

## 4. Sprawdzenie realnych delegacji przez HR (5 spraw przed vs 5 po)

HR porównał ostatnie **5** delegacji sprzed programu i **5** ostatnich delegacji po programie według tych samych trzech kryteriów: uzgodniony **wynik**, **granice decyzji** oraz **termin sprawdzenia**.

| Okres oceny HR | Spraw dostępnych w puli | Zbadana próba | Uzgodniony wynik | Uzgodnione granice decyzji | Uzgodniony termin sprawdzenia | Spełnione wszystkie 3 kryteria | Braki danych w próbie |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Przed programem** | 14 | 5 | 3 / 5 | 1 / 5 | 3 / 5 | **1 / 5 (20%)** | 0 |
| **Po programie** (`D22+`) | 11 | 5 | 5 / 5 | 4 / 5 | 4 / 5 | **3 / 5 (60%)** | 1 |

---

## 5. Braki danych i granice interpretacji

### Jawne braki danych w tym raporcie

* **Pomiar grupy (`N = 10`):** 2 osoby nie dostarczyły potwierdzonej odpowiedzi o wykonaniu (w tym 1 samo otwarcie karty); dla 2 osób brakuje informacji o barierach w T2–T3. Wszystkie zostały ujęte w mianowniku `N = 10`.
* **Próba HR (po programie):** dla **1 z 5** sprawdzonych delegacji zabrakło zapisu potwierdzającego termin sprawdzenia — sprawa nie została zaliczona do kompletu 3 kryteriów.

### Czego ten raport nie pokazuje i nie dowodzi

* **Brak wniosków o przyczynowości:** zestawienie pokazuje liczbę osób, które wykonały dwa kolejne kroki delegowania, oraz wynik małej próby sprawdzonych spraw (`5` przed i `5` po z puli `14` i `11`). Bez grupy porównawczej i przy tak małej próbie nie przypisujemy programowi wyłącznego wpływu na wyniki zespołu ani produktywność.
* **Brak danych wrażliwych i podgrup:** w raporcie nie ma nazwisk liderów ani pracowników, opisów talentów, cytatów z rozmów, treści konkretnych zadań ani podziałów na podgrupy poniżej 5 osób.

---

## 6. Dostęp do arkusza u klienta i termin usunięcia

* **Co zostaje u klienta:** cały plik roboczy `pomiar.xlsx` (pseudonimowe kody uczestników, daty prób, potwierdzenia dwóch różnych sytuacji przez trenera, zapis jednorazowej pomocy i lista 5+5 spraw HR). TalentPilot otrzymuje wyłącznie sumy z tabeli podsumowania.
* **Kto ma dostęp do arkusza u klienta:**
  1. **Wyznaczony opiekun HR / L&D po stronie klienta** — przechowuje arkusz (oraz ewentualną lokalną listę przypisania kodów do osób) w zamkniętym folderze bez linku publicznego i dostarcza sumy z próby HR.
  2. **Trener prowadzący** — ma dostęp wyłącznie na czas programu (`D0–D28`) i spotkania końcowego, pracując wyłącznie na kodach uczestników (bez nazwisk) w celu potwierdzenia dwóch różnych zadań, pomocy w T2–T3 i kategorii barier.
  3. **TalentPilot oraz osoby trzecie** nie mają dostępu do arkusza klienta ani do kodów uczestników.
* **Kiedy arkusz jest usuwany:** najpóźniej **30 dni po spotkaniu podsumowującym HR** i zapisaniu decyzji poniżej (w tym przykładzie do **`2027-01-14`**), lub niezwłocznie po spotkaniu, jeśli firma nie uruchamia kolejnej grupy. Razem z arkuszem opiekun HR usuwa mapowanie kodów uczestników.

---

## 7. Decyzja o kolejnej grupie i data

* **Decyzja sponsora HR (wzór fikcyjny):**
  * `[x]` **Tak — uruchamiamy kolejną grupę na tych samych zasadach**
  * `[ ]` Wstrzymujemy i upraszczamy ćwiczenie przed kolejną grupą
  * `[ ]` Nie kontynuujemy programu
* **Planowana data startu (D0) kolejnej grupy:** `2027-01-18`
* **Data decyzji:** `2026-12-15`
* **Decydent (rola bez nazwiska w wzorze):** Sponsor HR (Firma Przykładowa Sp. z o.o.)
