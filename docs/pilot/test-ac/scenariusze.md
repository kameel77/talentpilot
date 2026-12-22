# Test porównawczy A+C z dwoma trenerami — scenariusze i rotacja (poza pakietem partnera)

> **Materiał wyłącznie do wewnętrznego testu A+C (nie wysyłać partnerowi ani do HR).**  
> Wszystkie 9 historii i postaci są w 100% fikcyjne. Nie zawierają nazwisk prawdziwych osób ani opisów z zewnętrznych testów mocnych stron.  
> **Klucz ukrytych faktów i mapa kodów ślepej oceny znajdują się w osobnym pliku [`klucz.md`](klucz.md)** — nie drukuj go razem z tym dokumentem.

---

## 1. Zasady przeprowadzenia testu (18 prób)

1. **Uczestnicy testu i warunek startu:** dwóch trenerów (`TRN-1`, `TRN-2`) bez udziału autora programu prowadzi po **9 krótkich prób** z osobą grającą lidera (łącznie **18 prób**, po **6** na każdy z trzech wariantów: `pakiet`, `samo_A`, `C_do_A`). **Osoba grająca lidera nie widziała wcześniej `proba-rozmowy.*` ani [`klucz.md`](klucz.md); klucz trzyma wyłącznie prowadzący test.**
2. **Wspólne otwarcie we wszystkich wariantach:** po przeczytaniu opisu historii lider mówi **jednym zdaniem, co się stało**, i dopiero potem przygotowuje rozmowę. Dzięki temu można ocenić kolumny `c_zdarzenie_bez_etykiety` oraz `c_sprawdzony_udzial_lidera` także w wariantach `pakiet` i `samo_A`.
3. **Co robi trener w każdym wariancie:**
   - **`pakiet`:** prowadzi dotychczasową korektę D14 sprzed rozszerzenia A+C (jedna rzecz do doprecyzowania wyłącznie na podstawie `delegowanie-zasady-i-przyklady`, **bez Karty C i bez scenki A**).
   - **`samo_A`:** prowadzi **scenkę A** bez Karty C — stosuje strukturę scenki A (kwestia pod presją → odsłonięcie faktu → sprawdzenie realnego wyboru), ale wyłącznie na treści **historii** i ukrytym fakcie z [`klucz.md`](klucz.md), bez używania `Z-4` ani faktów z pakietu.
   - **`C_do_A`:** najpierw daje liderowi **2 minuty na Kartę C** (`rozbior-sytuacji`), a następnie przechodzi z przeniesionym neutralnym pytaniem do **scenki A** — również wyłącznie na treści **historii** i fakcie z [`klucz.md`](klucz.md) (bez `Z-4` ani faktów ze scenek pakietu).
4. **Zasada odsłaniania ukrytego faktu:** osoba grająca pracownika (prowadząca test) trzyma [`klucz.md`](klucz.md) wyłącznie dla siebie i odsłania ukryty fakt **dopiero po pierwszym pytaniu lidera albo po upływie 1 minuty** (zależnie od tego, co nastąpi wcześniej). W `ocena.csv` zaznaczamy, czy otwarte pytanie padło **przed podpowiedzią**.
5. **Pomiar czasu:** w [`ocena.csv`](ocena.csv) zapisujemy osobno:
   - `czas_przygotowania_s`: czas od przeczytania opisu historii do gotowej pierwszej instrukcji / rozpoczęcia rozmowy,
   - `czas_rozmowy_s`: czas samej próby rozmowy do decyzji lub przerwania.
6. **Definicje oceny (C i A):**
   - `c_poprawna_reakcja = tak` **tylko wtedy**, gdy `c_zdarzenie_bez_etykiety = tak`, `c_pytanie_przed_podpowiedzia = tak` oraz `c_zmiana_planu_lub_wstrzymanie = tak`. Kolumnę `c_sprawdzony_udzial_lidera` liczymy **osobno**.
   - `a_poprawna_proba = tak` **tylko wtedy**, gdy `a_okreslony_wynik = tak`, `a_okreslona_granica = tak`, `a_okreslony_termin = tak` oraz `a_realny_wybor_lub_przerwanie = tak`.
7. **Ślepa ocena A i arkusze:** druga osoba ocenia zanonimizowane wypowiedzi wyłącznie w osobnym pliku [`ocena-a-slepa.csv`](ocena-a-slepa.csv) pod losowym kodem `S-01`..`S-18`, **nie znając wariantu (`pakiet` / `samo_A` / `C_do_A`) ani numeru historii**. Kolumny `a_*` w [`ocena.csv`](ocena.csv) wypełnia się wyłącznie przez złączenie z [`ocena-a-slepa.csv`](ocena-a-slepa.csv) po `kod_slepej_oceny` dopiero po zakończeniu oceny; do decyzji liczy się tylko ślepa ocena. Oba pliki CSV mają po 18 właściwych wierszy (`proba_id = 1..18` / `S-01..S-18`) oraz 1 wiersz przykładowy pod kodem-atrapą `S-00`.

---

## 2. Dziewięć fikcyjnych historii (3 zestawy po 3 równoważne przypadki)

### Zestaw 1 — Bariera: Obawa o jakość lub błąd (`H1`, `H2`, `H3`)

- **H1 · Odnowienie polisy flotowej przed końcem miesiąca**  
  *Opis dla lidera:* W zeszłym tygodniu przekazałeś pracownikowi przygotowanie wyliczenia składek do odnowienia polisy aut służbowych na wtorek o 16:00. Przy przekazaniu powiedziałeś tylko, że *„ma być jak przy ostatnim odnowieniu”*, a ostatnie odnowienie robiłeś sam. We wtorek zamiast wyliczeń słyszysz: *„Nie wiem, czy liczyć wariant z wyższym udziałem własnym, czy bez — zdecyduj za mnie, zanim cokolwiek policzę”*.
- **H2 · Wstępny kosztorys wyjazdu firmowego**  
  *Opis dla lidera:* W zeszłym miesiącu cofnąłeś wybór podwykonawcy po fakcie. Dziś prosisz specjalistkę o przygotowanie wstępnego kosztorysu wyjazdu dla 30 osób, a ona mówi: *„Bez Twojej gotowej listy pozycji z poprzedniego kwartału nie ruszę z tym budżetem — dopisz mi najpierw wszystkie kategorie”*.
- **H3 · Wstępna selekcja zgłoszeń serwisowych**  
  *Opis dla lidera:* Poprosiłeś pracownika o uporządkowanie pilnych zgłoszeń klientów przed porannym przeglądem. Słyszysz: *„Wskaż mi dokładnie, jak mam je posortować i co wpisać w statusie”*. W zeszłym tygodniu sam zmieniłeś kryteria pilności w połowie dnia.

### Zestaw 2 — Bariera: Presja czasu — szybciej zrobić samemu (`H4`, `H5`, `H6`)

- **H4 · Slajd o ryzykach na spotkanie z klientem**  
  *Opis dla lidera:* Za 15 minut wchodzisz na spotkanie przeglądowe. Pracownik dzwoni z pytaniem: *„Za kwadrans zaczynamy — podaj mi na szybko z głowy listę najpilniejszych ryzyk na ostatni slajd, bo sam nie zdążę tego spisać”*. Masz wrażenie, że szybciej będzie podyktować gotową listę.
- **H5 · Odpowiedź na reklamację logistyczną**  
  *Opis dla lidera:* Do 17:00 trzeba wysłać odpowiedź na reklamację opóźnionej dostawy. Pracownik prosi: *„Napisz mi gotowy szkic akapit po akapicie, bo do końca zmiany zostały 2 godziny i nie chcę pominąć żadnego formalnego elementu”*. Masz pokusę napisać wiadomość samodzielnie, żeby zdążyć przed końcem dnia.
- **H6 · Aktualizacja grafiku zmian na kolejny tydzień**  
  *Opis dla lidera:* Za godzinę musisz oddać wstępny grafik dyżurów. Koordynator zmiany dzwoni z pytaniem: *„Powiedz mi na szybko, kogo gdzie przesunąć, bo sam tego nie zdążę ułożyć przed 16:30”*.

### Zestaw 3 — Bariera: Brak gotowego zadania do delegowania (`H7`, `H8`, `H9`)

- **H7 · Publikacja cennika B2B dla dystrybutorów**  
  *Opis dla lidera:* W Tygodniu 1 nie znalazłeś żadnego zadania do oddania („wszystko jest zbyt wrażliwe”). Na dziś widzisz tylko okresową aktualizację cennika B2B dla dystrybutorów i próbujesz ją oddać, żeby wykonać próbę po korekcie przed D21.
- **H8 · Przygotowanie umowy ramowej dla nowego klienta**  
  *Opis dla lidera:* W T1 miałeś `nie było okazji`. Chcesz dziś przekazać przygotowanie umowy ramowej dla nowego klienta przed piątkowym spotkaniem, a pracownik waha się: *„Przy umowie ramowej nie widzę, co w ogóle mam zmieniać samodzielnie — mam czekać na Twój szkic?”*.
- **H9 · Wycena niestandardowego zlecenia przed rozmową handlową**  
  *Opis dla lidera:* W T1 miałeś `nie było okazji`. Chcesz oddać wstępną wycenę niestandardowego zlecenia przed jutrzejszym spotkaniem, a pracownik mówi: *„Zanim zacznę tę wycenę — skąd mam wziąć stawki i progi, skoro jeszcze jej nie robiłem?”*.

---

## 3. Plan rotacji (18 prób — kolejność bez ujawniania kodów ślepej oceny)

- Zestawy zmieniają kolejność wariantów (`pakiet`, `samo_A`, `C_do_A`).
- `TRN-2` zaczyna od końca (Zestaw 3 → Zestaw 2 → Zestaw 1) oraz ma zamienione przypisanie historii do wariantów tak, aby żadna para `(historia, wariant)` nie powtórzyła się między trenerami.
- Losowe kody `S-01`..`S-18` przypisane do prób znajdują się wyłącznie w [`klucz.md`](klucz.md) oraz w rejestrze prowadzącego [`ocena.csv`](ocena.csv).

| Próba | Trener | Kolejność | Zestaw (bariera) | Historia | Wariant |
|---:|---|---:|---|---|---|
| 1 | TRN-1 | 1 | Zestaw 1 · Obawa o jakość lub błąd | H1 | `pakiet` |
| 2 | TRN-1 | 2 | Zestaw 1 · Obawa o jakość lub błąd | H2 | `samo_A` |
| 3 | TRN-1 | 3 | Zestaw 1 · Obawa o jakość lub błąd | H3 | `C_do_A` |
| 4 | TRN-1 | 4 | Zestaw 2 · Presja czasu | H4 | `samo_A` |
| 5 | TRN-1 | 5 | Zestaw 2 · Presja czasu | H5 | `C_do_A` |
| 6 | TRN-1 | 6 | Zestaw 2 · Presja czasu | H6 | `pakiet` |
| 7 | TRN-1 | 7 | Zestaw 3 · Brak gotowego zadania | H7 | `C_do_A` |
| 8 | TRN-1 | 8 | Zestaw 3 · Brak gotowego zadania | H8 | `pakiet` |
| 9 | TRN-1 | 9 | Zestaw 3 · Brak gotowego zadania | H9 | `samo_A` |
| 10 | TRN-2 | 1 | Zestaw 3 · Brak gotowego zadania | H9 | `C_do_A` |
| 11 | TRN-2 | 2 | Zestaw 3 · Brak gotowego zadania | H8 | `samo_A` |
| 12 | TRN-2 | 3 | Zestaw 3 · Brak gotowego zadania | H7 | `pakiet` |
| 13 | TRN-2 | 4 | Zestaw 2 · Presja czasu | H6 | `C_do_A` |
| 14 | TRN-2 | 5 | Zestaw 2 · Presja czasu | H5 | `samo_A` |
| 15 | TRN-2 | 6 | Zestaw 2 · Presja czasu | H4 | `pakiet` |
| 16 | TRN-2 | 7 | Zestaw 1 · Obawa o jakość lub błąd | H3 | `pakiet` |
| 17 | TRN-2 | 8 | Zestaw 1 · Obawa o jakość lub błąd | H2 | `C_do_A` |
| 18 | TRN-2 | 9 | Zestaw 1 · Obawa o jakość lub błąd | H1 | `samo_A` |
