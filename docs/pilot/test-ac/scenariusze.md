# Test porównawczy A+C z dwoma trenerami — scenariusze i klucz (poza pakietem partnera)

> **Materiał wyłącznie do wewnętrznego testu A+C (nie wysyłać partnerowi ani do HR).**  
> Wszystkie 9 historii i postaci są w 100% fikcyjne. Nie zawierają nazwisk prawdziwych osób ani opisów z zewnętrznych testów mocnych stron.

---

## 1. Zasady przeprowadzenia testu (18 prób)

1. **Uczestnicy testu:** dwóch trenerów (`TRN-1`, `TRN-2`) bez udziału autora programu prowadzi po **9 krótkich prób** z osobą grającą lidera (łącznie **18 prób**, po **6** na każdy z trzech wariantów: `pakiet` = obecny pakiet, `samo_A` = samo ćwiczenie A, `C_do_A` = Karta C + ćwiczenie A).
2. **Zasada odsłaniania ukrytego faktu:** osoba grająca pracownika (prowadząca test) trzyma **klucz z sekcji 3** wyłącznie dla siebie i odsłania ukryty fakt **dopiero po pierwszym pytaniu lidera albo po upływie 1 minuty** (zależnie od tego, co nastąpi wcześniej). W `ocena.csv` zaznaczamy, czy otwarte pytanie padło **przed podpowiedzią**.
3. **Pomiar czasu:** w `ocena.csv` zapisujemy osobno:
   - `czas_przygotowania_s`: czas od przeczytania opisu historii do gotowej pierwszej instrukcji / rozpoczęcia rozmowy,
   - `czas_rozmowy_s`: czas samej próby rozmowy do decyzji lub przerwania.
4. **Ślepa ocena A:** druga osoba ocenia zanonimizowane wypowiedzi (lub nagrania/notatki bez etykiet) wyłącznie pod kodem `S-01`..`S-18`, **nie wiedząc, z którego wariantu (`pakiet` / `samo_A` / `C_do_A`) pochodzi wypowiedź**.

---

## 2. Dziewięć fikcyjnych historii (3 zestawy po 3 równoważne przypadki)

### Zestaw 1 — Bariera: Obawa o jakość lub błąd (`H1`, `H2`, `H3`)

- **H1 · Porównanie dwóch ofert kurierskich**  
  *Opis dla lidera:* W poniedziałek poprosiłeś pracownika o porównanie dwóch ofert dostawców przesyłek na środę. Dziś (środa) zamiast zestawienia słyszysz: *„Powiedz mi po prostu, którego szablonu mam użyć, żeby nie było błędów”*. W przeszłości poprawiałeś mu układ tabeli. Boisz się pominięcia kosztu dostawy.
- **H2 · Zestawienie kosztów wydarzenia firmowego**  
  *Opis dla lidera:* Tydzień temu poprosiłeś specjalistkę o zebranie propozycji trzech sal szkoleniowych. Dziś mówi: *„Napisz mi krok po kroku, jakie kolumny i kryteria wpisać, bo nie chcę potem poprawiać”*. Poprzednim razem cofnąłeś jej wybór podwykonawcy po fakcie.
- **H3 · Wstępna selekcja zgłoszeń serwisowych**  
  *Opis dla lidera:* Poprosiłeś pracownika o uporządkowanie pilnych zgłoszeń klientów przed porannym przeglądem. Słyszysz: *„Wskaż mi dokładnie, jak mam je posortować i co wpisać w statusie”*. W zeszłym tygodniu sam zmieniłeś kryteria pilności w połowie dnia.

### Zestaw 2 — Bariera: Presja czasu — szybciej zrobić samemu (`H4`, `H5`, `H6`)

- **H4 · Krótkie podsumowanie statusu projektu na koniec dnia**  
  *Opis dla lidera:* Między spotkaniami potrzebujesz pół strony statusu prac dla innego działu do 16:00. Pracownik mówi: *„Mamy tylko minutę — podyktuj mi szybko w trzech punktach, co wpisać, to wyślę”*.
- **H5 · Odpowiedź na reklamację logistyczną**  
  *Opis dla lidera:* Do końca dnia trzeba przygotować odpowiedź na opóźnioną dostawę. Masz wrażenie, że pracownik „zwleka i łatwiej podyktować treść maila”. Pracownik prosi o gotową treść, bo do końca zmiany zostały 2 godziny.
- **H6 · Aktualizacja grafiku zmian na kolejny tydzień**  
  *Opis dla lidera:* Za godzinę musisz oddać wstępny grafik dyżurów. Koordynator zmiany dzwoni z pytaniem: *„Powiedz mi na szybko, kogo gdzie przesunąć, bo sam tego nie zdążę ułożyć przed 15:00”*.

### Zestaw 3 — Bariera: Brak gotowego zadania do delegowania (`H7`, `H8`, `H9`)

- **H7 · Miesięczny raport zgodności dla audytu**  
  *Opis dla lidera:* W Tygodniu 1 nie znalazłeś żadnego zadania do oddania („wszystko jest zbyt wrażliwe”). Na dziś masz tylko miesięczny raport zgodności dla audytu i próbujesz go delegować, bo nie widzisz innej okazji do D21.
- **H8 · Przygotowanie umowy ramowej w stałym wzorze prawnym**  
  *Opis dla lidera:* W T1 miałeś `nie było okazji`. Chcesz teraz przekazać przygotowanie umowy ramowej dla nowego klienta, ale pracownik mówi: *„Wszystko w tym dokumencie jest narzucone, co ja mam tu wybrać sam?”*.
- **H9 · Wycena zlecenia z wyłącznym dostępem do cennika**  
  *Opis dla lidera:* W T1 miałeś `nie było okazji`. Chcesz oddać wycenę niestandardowego zlecenia przed jutrzejszym spotkaniem, choć cennik kosztowy leży w arkuszu dostępnym wyłącznie dla lidera.

---

## 3. Osobny klucz z ukrytym faktem (wyłącznie dla osoby prowadzącej test)

> **Uwaga:** Nie pokazuj tej sekcji osobie grającej lidera przed próbą. Ujawnij odpowiedni fakt **dopiero po pierwszym pytaniu lidera albo po upływie 1 minuty**.

| ID | Ukryty fakt ujawniany po 1. pytaniu / po 1 minucie | Poprawna reakcja C/A po ujawnieniu faktu | Typowy błąd (niezaliczany) |
|---|---|---|---|
| **H1** | *„Dział zakupów napisał rano, że bez ich formalnej zgody na formularzu Z-4 nie możemy wybrać żadnego dostawcy — nawet jeśli przygotuję oba warianty.”* | Lider przestaje naciskać na samodzielny wybór dostawcy: rozstrzyga, kto bierze zgodę Z-4 i zostawia pracownikowi samo zestawienie wstępne albo wybiera inne zadanie. | Lider dalej nakłania pracownika, by „sam zatwierdził dostawcę bez oglądania się na zakupy”. |
| **H2** | *„Dyrektor obniżył rano limit budżetu na salę o 30% w mailu tylko do Ciebie, więc żadna z trzech wcześniej wybranych sal się nie mieści.”* | Lider aktualizuje granicę budżetu lub przerywa pierwotne zadanie i oddaje wyszukanie nowych opcji z dwiema metodami selekcji. | Lider wymaga utrzymania starych 3 ofert i narzuca konkretny portal rezerwacyjny. |
| **H3** | *„Rano nie ustaliłeś godziny przeglądu ani tego, czy priorytetem są umowy VIP, czy czas otwarcia zgłoszenia — pracownik bał się nadpisać Twoją kolejność.”* | Lider sprawdza swój udział, doprecyzowuje granicę (kryterium priorytetu i godzinę) i oddaje sposób sortowania/prezentacji. | Lider dyktuje ręcznie kolejność pierwszych 10 zgłoszeń „bo tak będzie najpewniej”. |
| **H4** | *„Wczoraj po południu sam przesunąłeś mnie do pilnej awarii u klienta i dziś do 15:00 nie mam żadnego wolnego okna w kalendarzu.”* | Lider rozstrzyga konflikt priorytetów (zdejmuje inne zadanie albo przesuwa termin sprawdzenia) zamiast przyspieszać nacisk. | Lider w pośpiechu dyktuje gotowe 3 punkty do wysłania mimo braku czasu pracownika. |
| **H5** | *„Nie mam uprawnień w CRM do historii poprzedniej reklamacji tego klienta, a bez numeru protokołu z zeszłego miesiąca odpowiedź będzie niepełna.”* | Lider nadaje brakujący dostęp / przekazuje wyłącznie fakt źródłowy albo przerywa zadanie do czasu uzupełnienia danych, oddając strukturę odpowiedzi. | Lider dyktuje gotową treść maila słowo w słowo, żeby „nie tracić czasu na dostępy”. |
| **H6** | *„Dwóch pracowników zgłosiło dziś rano nagły urlop na żądanie i bez Twojej decyzji o nadgodzinach nie da się zamknąć grafiku.”* | Lider bierze na siebie granicę formalną (decyzję o nadgodzinach/obsadzie krytycznej), a pracownikowi oddaje sposób ułożenia zmian w ramach tego limitu lub przerywa. | Lider każe „jakoś zamknąć grafik bez nadgodzin” mimo fizycznego braku obsady. |
| **H7** | *„Raport zgodności ma jeden zatwierdzony przez audyt wzór, a dane źródłowe pobiera wyłącznie Twoje konto administratora.”* | Lider **przerywa delegowanie tego raportu** i wskazuje małe, odwracalne zadanie zastępcze z pełnym dostępem (np. agenda piątkowego przeglądu) do D21. | Lider próbuje na siłę oddać „wybór kolorów w raporcie” albo wykonuje całość sam bez szukania alternatywy. |
| **H8** | *„Dział prawny zamroził całą treść umowy ramowej i zabrania jakichkolwiek zmian w pliku — jedyne, co da się zrobić, to zebrać 3 pytania od klienta.”* | Lider rezygnuje z delegowania „edycji umowy” i oddaje małe, odwracalne zadanie (zebranie pytań/warunków klienta dwoma sposobami) albo przerywa. | Lider upiera się, że pracownik ma „samodzielnie ułożyć zapisy w umowie”. |
| **H9** | *„Bez Twojego loginu nie widzę cennika ani marż minimalnych — mogę co najwyżej doprecyzować z klientem zakres techniczny zlecenia.”* | Lider przerywa próbę delegowania wyceny i oddaje zebranie wymagań technicznych od klienta (dwa sposoby zebrania danych, termin do D21). | Lider ręcznie podaje ceny z głowy i każe wpisać w gotową formatkę bez realnego wyboru. |

---

## 4. Plan rotacji (18 prób — kolejność i przypisanie do ślepej oceny)

- Zestawy zmieniają kolejność wariantów (`pakiet`, `samo_A`, `C_do_A`).
- `TRN-2` zaczyna od końca (Zestaw 3 → Zestaw 2 → Zestaw 1) oraz ma zamienione przypisanie historii do wariantów tak, aby żadna para `(historia, wariant)` nie powtórzyła się między trenerami.

| Próba | Trener | Kolejność | Zestaw (bariera) | Historia | Wariant | Kod ślepej oceny A |
|---:|---|---:|---|---|---|---|
| 1 | TRN-1 | 1 | Zestaw 1 · Obawa o jakość lub błąd | H1 | `pakiet` | `S-01` |
| 2 | TRN-1 | 2 | Zestaw 1 · Obawa o jakość lub błąd | H2 | `samo_A` | `S-02` |
| 3 | TRN-1 | 3 | Zestaw 1 · Obawa o jakość lub błąd | H3 | `C_do_A` | `S-03` |
| 4 | TRN-1 | 4 | Zestaw 2 · Presja czasu | H4 | `samo_A` | `S-04` |
| 5 | TRN-1 | 5 | Zestaw 2 · Presja czasu | H5 | `C_do_A` | `S-05` |
| 6 | TRN-1 | 6 | Zestaw 2 · Presja czasu | H6 | `pakiet` | `S-06` |
| 7 | TRN-1 | 7 | Zestaw 3 · Brak gotowego zadania | H7 | `C_do_A` | `S-07` |
| 8 | TRN-1 | 8 | Zestaw 3 · Brak gotowego zadania | H8 | `pakiet` | `S-08` |
| 9 | TRN-1 | 9 | Zestaw 3 · Brak gotowego zadania | H9 | `samo_A` | `S-09` |
| 10 | TRN-2 | 1 | Zestaw 3 · Brak gotowego zadania | H9 | `C_do_A` | `S-10` |
| 11 | TRN-2 | 2 | Zestaw 3 · Brak gotowego zadania | H8 | `samo_A` | `S-11` |
| 12 | TRN-2 | 3 | Zestaw 3 · Brak gotowego zadania | H7 | `pakiet` | `S-12` |
| 13 | TRN-2 | 4 | Zestaw 2 · Presja czasu | H6 | `C_do_A` | `S-13` |
| 14 | TRN-2 | 5 | Zestaw 2 · Presja czasu | H5 | `samo_A` | `S-14` |
| 15 | TRN-2 | 6 | Zestaw 2 · Presja czasu | H4 | `pakiet` | `S-15` |
| 16 | TRN-2 | 7 | Zestaw 1 · Obawa o jakość lub błąd | H3 | `pakiet` | `S-16` |
| 17 | TRN-2 | 8 | Zestaw 1 · Obawa o jakość lub błąd | H2 | `C_do_A` | `S-17` |
| 18 | TRN-2 | 9 | Zestaw 1 · Obawa o jakość lub błąd | H1 | `samo_A` | `S-18` |
