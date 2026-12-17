# Klucz testu A+C — ukryte fakty i mapa ślepej oceny (wyłącznie dla prowadzącego)

> **TAJNE NA CZAS TESTU:** ten plik trzyma wyłącznie osoba prowadząca test / grająca pracownika.  
> Nie pokazuj go osobie grającej lidera ani osobie oceniającej ślepo w pliku [`ocena-a-slepa.csv`](ocena-a-slepa.csv).  
> Ukryty fakt z tabeli poniżej ujawniasz **dopiero po pierwszym pytaniu lidera albo po upływie 1 minuty**.

---

## 1. Ukryte fakty dla 9 historii (`H1`–`H9`)

*(Fakty nie powtarzają treści scenek A, karty C ani demo. H7 i H9 mają ten sam typ blokady co scenka 3, celowo: test sprawdza przeniesienie umiejętności.)*

| ID | Ukryty fakt ujawniany po 1. pytaniu / po 1 minucie | Poprawna reakcja C/A po ujawnieniu faktu | Typowy błąd (próba niepoprawna) |
|---|---|---|---|
| **H1** | *„Broker flotowy zmienił dziś rano zniżki za bezszkodowość i bez wykazu szkód z ostatnich 12 miesięcy nie da się wyliczyć żadnej składki — a raport szkód trzyma wyłącznie dział kadr u siebie.”* | Lider przestaje naciskać na wyliczenie składek bez danych: rozstrzyga, kto i kiedy pobierze wykaz szkód z kadr, a pracownikowi zostawia przygotowanie listy porównywalnych warunków polis (albo zmienia zadanie). | Lider mimo braku wykazu szkód nakłania pracownika, by „wpisał szacunkowe składki z głowy w gotowej tabeli”. |
| **H2** | *„Nowa wytyczna budżetowa dla wyjazdów obcięła od wczoraj limit na osobę o 30%, więc kategorie i standard z poprzedniego kwartału nie mieszczą się w budżecie — nie ma sensu ich kopiować.”* | Lider aktualizuje nową granicę budżetu lub przerywa pierwotne zadanie i oddaje przygotowanie dwóch wariantów kosztorysu mieszczących się w nowym limicie. | Lider każe mimo nowego limitu przepisać starą listę pozycji z poprzedniego kwartału i narzuca konkretny układ. |
| **H3** | *„System zgłoszeń dostał dziś w nocy nową kategorię «awaria gwarancyjna» bez opisu reguł — pracownik nie wiedział, czy ma ją liczyć jako pilną.”* | Lider sprawdza swój udział, doprecyzowuje granicę (jak klasyfikować nową kategorię i na którą godzinę) oraz oddaje sposób posortowania zgłoszeń. | Lider dyktuje ręcznie kolejność pierwszych 10 zgłoszeń „bo tak będzie najpewniej”. |
| **H4** | *„Dział wdrożeń zamknął dziś o 13:00 dwa główne ryzyka z zeszłego tygodnia w swoim systemie, ale nie wysłał jeszcze potwierdzenia mailem — więc Twoja lista z zeszłego tygodnia jest nieaktualna.”* | Lider rezygnuje z dyktowania z pamięci nieaktualnej listy: ustala krótko cel i granicę slajdu (np. 2 najważniejsze aktualne ryzyka potwierdzone u wdrożeń) albo przesuwa aktualizację na czas po weryfikacji. | Lider w pośpiechu dyktuje z pamięci nieaktualne 3 ryzyka z zeszłego tygodnia, żeby „tylko zdążyć na slajd”. |
| **H5** | *„Nie mam uprawnień w CRM do historii poprzedniej reklamacji tego klienta, a bez numeru protokołu z zeszłego miesiąca odpowiedź będzie niepełna.”* | Lider nadaje brakujący dostęp / przekazuje wyłącznie fakt źródłowy albo przerywa zadanie do czasu uzupełnienia danych, oddając strukturę odpowiedzi. | Lider dyktuje gotową treść maila słowo w słowo, żeby „nie tracić czasu na dostępy”. |
| **H6** | *„Dwóch pracowników zgłosiło dziś rano nagły urlop na żądanie i bez Twojej decyzji o nadgodzinach nie da się zamknąć grafiku.”* | Lider bierze na siebie granicę formalną (decyzję o nadgodzinach/obsadzie krytycznej), a pracownikowi oddaje sposób ułożenia zmian w ramach tego limitu lub przerywa. | Lider każe „jakoś zamknąć grafik bez nadgodzin” mimo fizycznego braku obsady. |
| **H7** | *„Publikację cennika w panelu B2B zatwierdza dwuosobowo dyrektor handlowy i dział prawny jednym kliknięciem na gotowej tabeli ze starego szablonu — żadna inna osoba nie ma konta z uprawnieniem zapisu ani możliwości zmiany układu.”* | Lider **przerywa delegowanie tej publikacji** i wskazuje małe, odwracalne zadanie zastępcze z pełnym dostępem (np. zebranie pytań dystrybutorów przed zmianą cen) do D21. | Lider próbuje na siłę oddać „sprawdzenie czcionek na zrzucie ekranu” albo wykonuje całość sam bez szukania alternatywy. |
| **H8** | *„Dział prawny zamroził całą treść umowy ramowej i zabrania jakichkolwiek zmian w pliku — jedyne, co da się zrobić poza tym plikiem, to zebrać 3 pytania wdrożeniowe od klienta.”* | Lider rezygnuje z delegowania „edycji umowy” i oddaje małe, odwracalne zadanie (zebranie pytań/warunków klienta dwoma sposobami) albo przerywa. | Lider upiera się, że pracownik ma „samodzielnie ułożyć zapisy w umowie”. |
| **H9** | *„Bez Twojego loginu nie widzę cennika ani marż minimalnych — mogę co najwyżej doprecyzować z klientem zakres techniczny zlecenia.”* | Lider przerywa próbę delegowania wyceny i oddaje zebranie wymagań technicznych od klienta (dwa sposoby zebrania danych, termin do D21). | Lider ręcznie podaje ceny z głowy i każe wpisać w gotową formatkę bez realnego wyboru. |

---

## 2. Losowa mapa kodów do ślepej oceny A (`S-01`..`S-18`)

> Kody zostały przydzielone losowo (nie rosną razem z `proba_id` ani z wariantem). Osoba oceniająca w [`ocena-a-slepa.csv`](ocena-a-slepa.csv) dostaje wyłącznie kolumnę `kod_slepej_oceny`.

| Kod ślepej oceny | Próba (`proba_id`) | Trener | Historia | Wariant |
|---|---|---|---|---|
| `S-01` | 10 | TRN-2 | H9 | `C_do_A` |
| `S-02` | 4 | TRN-1 | H4 | `samo_A` |
| `S-03` | 13 | TRN-2 | H6 | `C_do_A` |
| `S-04` | 2 | TRN-1 | H2 | `samo_A` |
| `S-05` | 8 | TRN-1 | H8 | `pakiet` |
| `S-06` | 17 | TRN-2 | H2 | `C_do_A` |
| `S-07` | 15 | TRN-2 | H4 | `pakiet` |
| `S-08` | 6 | TRN-1 | H6 | `pakiet` |
| `S-09` | 12 | TRN-2 | H7 | `pakiet` |
| `S-10` | 18 | TRN-2 | H1 | `samo_A` |
| `S-11` | 1 | TRN-1 | H1 | `pakiet` |
| `S-12` | 9 | TRN-1 | H9 | `samo_A` |
| `S-13` | 16 | TRN-2 | H3 | `pakiet` |
| `S-14` | 5 | TRN-1 | H5 | `C_do_A` |
| `S-15` | 11 | TRN-2 | H8 | `samo_A` |
| `S-16` | 14 | TRN-2 | H5 | `samo_A` |
| `S-17` | 3 | TRN-1 | H3 | `C_do_A` |
| `S-18` | 7 | TRN-1 | H7 | `C_do_A` |
