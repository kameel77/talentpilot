# Start od sytuacji: rozmowa o współpracy i o sobie

**Data:** 2026-12-23
**Status:** Zaakceptowany przez Kamila 2026-12-23
**Recenzja:** 2026-12-23, dwóch recenzentów; uwagi blokujące naniesione, wersja po poprawkach nie była recenzowana ponownie
**Zakres:** Q&A Copilot, strona główna, wejścia z profilu osoby i z porównania 1:1. Jedna addytywna migracja.

## Po co

Kamil: „Ta aplikacja ma pomagać w codziennej pracy w zespole i współpracy z innymi ludźmi oraz pracy ze sobą, a na razie tego do końca nie widzę”. Uczestnik ma móc przegadać problem z codzienności, który dotyczy innej osoby z aplikacji: dlaczego tak na siebie reagujemy i jak z nią rozmawiać.

Dziś:

- Pierwszy ekran zwykłego uczestnika to panel administratora: „Zarządzaj zespołem”, liczba talentów, procent pokrycia, porównanie oznaczone „Wkrótce”, choć działa.
- Q&A potrafi odpowiadać o innej osobie i ma wątki, ale prompt każe od razu dać „Talent → Kompetencja → 3 kroki”. Nie dopytuje.
- Przy pytaniu o inną osobę model zna tylko Top 5 pytającego, więc słabo odpowiada na „dlaczego ja tak reaguję”.
- Usunięcie wątku zostawia treść w `user_queries` i `generated_answers`, nadal widoczną przez `GET /v1/qa/history`.

## Cele

1. Każda rola może zacząć rozmowę od sytuacji, a uczestnik (`user`), menedżer i administrator widzą ten start na pierwszym ekranie.
2. Asystent najpierw rozumie zdarzenie, potem pokazuje możliwe wyjaśnienia po obu stronach i pomaga zacząć rozmowę.
3. Rozmowę widzi w aplikacji tylko jej autor, a usunięcie kasuje jej treść z bazy aplikacji.

## Poza zakresem

- Zapis postanowień i przypomnienia (droga 3).
- Rozmowa o osobie spoza aplikacji lub o kilku osobach naraz.
- Próba rozmowy z AI grającym drugą osobę.
- Zmiany w „Mój Ruch”, „Mosty”, panelu coacha i zewnętrznym API.
- Kasowanie pozostałości po wątkach usuniętych przed tą zmianą. Wymaga osobnej decyzji, bo dotyka danych produkcyjnych.

## Czego nie wolno zepsuć

- Asystent nie diagnozuje i nie przypisuje intencji nieobecnej osobie.
- Druga osoba nie jest o rozmowie powiadamiana i nigdzie jej nie widzi.
- Aplikacja nie staje się narzędziem do zbierania skarg na współpracowników dla menedżera.

## Rozważone podejścia

| Podejście | Za i przeciw |
|---|---|
| 1. Tylko lepsza rozmowa w Q&A | Najmniej pracy, ale pierwszy ekran nadal wygląda jak panel administratora. |
| **2. Start od sytuacji (wybrane przez Kamila)** | Ta sama rozmowa, dostępna z pierwszego ekranu i przy każdej osobie. Więcej pracy w interfejsie. |
| 3. Pełny cykl z postanowieniem i pytaniem po kilku dniach | Najlepiej buduje nawyk, ale dużo pracy, zanim wiadomo, czy ludzie wracają. Można dołożyć później. |

Kolejność, każdy etap to osobny PR:

- **Etap 0:** prywatność i usuwanie. Naprawia dzisiejsze Q&A, działa od razu po wdrożeniu, bez przełącznika.
- **Etap 1:** rozmowa.
- **Etap 2:** pierwszy ekran i wejścia.

Etapy 1 i 2 są za przełącznikiem `SITUATION_TALKS_ENABLED`, domyślnie wyłączonym, wzorowanym na `SESSION_PREP_ENABLED`. Bez niego scalenie do `main` oznaczałoby wdrożenie, zanim Kamil rozstrzygnie sprawy z sekcji „Przed włączeniem na produkcji”. Przy wyłączonym przełączniku żądanie z `kind` dostaje 404, a interfejs wygląda jak dziś. Zasady etapu 0 obowiązują zawsze.

## Etap 0: prywatność i usuwanie

Dotyczy wszystkich wątków Q&A, także dzisiejszych.

**Usuwanie wątku.** `DELETE /threads/{id}` w jednej transakcji:

1. Blokuje wiersz wątku (`SELECT ... FOR UPDATE`), dopiero potem zbiera `query_id` z wiadomości.
2. Jawnie usuwa powiązane `user_feedbacks`, `answer_reviews` i `generated_answers`. Nie polega na kaskadzie bazy, bo SQLite w testach jej nie wykonuje.
3. W powiązanych `user_queries`, także tych, których `matched_query_id` wskazuje na pytania wątku, wpisuje wartości zastępcze: pusty tekst, pusty skrót, wektor zerowy, `target_user_id = NULL`. Kolumny są `NOT NULL` i takie zostają, więc nie trzeba drugiej migracji. `find_similar_query` wymaga konkretnego `target_user_id`, więc takich wierszy nie dopasuje.
4. Usuwa wątek z wiadomościami.

Wiersz `user_queries` zostaje bez treści, bo liczy się do limitu 24 h. Bez tego usuwanie wątków pozwalałoby obejść limit kosztów.

**Usunięcie w trakcie generowania.** `_persist_thread_turn` blokuje ten sam wiersz wątku przed zapisem. Gdy wątku już nie ma, odpowiedź nie jest zapisywana, treść pytania zostaje wyczyszczona, a klient dostaje komunikat o usuniętej rozmowie.

**Logi.** Silnik bazy dostaje `hide_parameters=True`, żeby błąd SQL nie wypisał treści rozmowy.

**Utrata dostępu do osoby** (zmiana zespołu, usunięte konto). Dziś wątek znika z listy, ale treść zostaje i autor nie ma jak jej usunąć. Po zmianie wątek jest na liście jako zablokowany: data i „Rozmowa niedostępna”, bez tytułu i bez treści, z jedyną akcją „Usuń”. Podgląd i kontynuacja nadal zwracają 404. API oznacza taki wątek polem `is_locked`. Po odzyskaniu dostępu wątek wraca do zwykłego stanu.

**`GET /history`** stosuje te same reguły co podgląd wątku: aktywna organizacja i dostęp do osoby.

**Panel superadministratora.** `PATCH /admin/answers/{id}` odmawia (409) dla odpowiedzi należącej do wątku niezależnie od statusu, a `GET /admin/queries` takich odpowiedzi nie zwraca. Przed wdrożeniem sprawdzamy na produkcji zapytaniem tylko do odczytu, czy istnieją recenzje lub wpisy FAQ utworzone z wątków. Jeśli tak, Kamil decyduje, co z nimi zrobić.

**Znane granice.** Usunięcie nie obejmuje kopii zapasowych ani danych u dostawcy modelu. Restart serwera w trakcie generowania może zostawić samo pytanie bez wątku i odpowiedzi. Nikt nie widzi go w aplikacji, ale zostaje w bazie. Interfejs nie może obiecywać więcej, niż wynika z tej sekcji.

## Etap 1: rozmowa

### Trzy rodzaje rozmowy

| `kind` | Nazwa w interfejsie | Osoba |
|---|---|---|
| `relation` | Coś między mną a inną osobą | wymagana, inna niż pytający |
| `prepare` | Przygotuj mnie do rozmowy | wymagana, inna niż pytający |
| `self` | Coś we mnie | brak |

Czwarta możliwość, „Zadaj zwykłe pytanie”, to dzisiejsze Q&A bez zmian w działaniu (`kind = null`). Jest dostępna mniej widocznym linkiem.

### Dane i API

- Nowa kolumna `conversation_threads.kind`, `String(20)`, nullable, bez wartości domyślnej. Stare wątki mają `NULL`.
- `QAQueryRequest.kind: Optional[Literal["relation", "prepare", "self"]] = None`.
- `kind` zwracają `QAThreadSummary` i `QAThreadDetail`.
- Nowy wątek zapisuje `kind` z żądania. W istniejącym obowiązuje `kind` wątku. Podany inny niż zapisany → 400, pominięty → używamy zapisanego.
- `relation` i `prepare` bez osoby lub z pytającym jako osobą → 400. `self` z inną osobą → 400.
- Dla `kind != null` serwer sam wyprowadza `context` (`self` → `self`, pozostałe → `team`) i pomija wartość z żądania. `team_id` razem z `kind` → 400.
- Działają dotychczasowe kontrole: `get_accessible_user`, aktywna organizacja, dostęp do wątku. Uczestnik rozmawia tylko o osobach ze swoich zespołów.
- `/query` i `/query/stream` zachowują się tak samo.

### Jak powstaje odpowiedź

Dla `kind != null`:

- Pomijamy klasyfikację intencji, instrukcje formatu z bazy wiedzy i ustawienie `system_prompt`. `render_mode` to zawsze `freeform`.
- Prompt systemowy jest w kodzie, w nowym module `backend/services/conversation_prompts.py`: część wspólna i po jednej części na `kind`. Nie dodajemy edycji w panelu.
- Materiały z bazy wiedzy dobieramy tak jak dziś.
- Model wybiera nowe ustawienie `conversation_chat_model`. Puste oznacza model ogólny (`openrouter_chat_model`). Dzięki temu lepszy model do rozmów nie zmienia działania ani kosztu „Mojego Ruchu” i zwykłych pytań.
- Historia: do 12 par wypowiedzi i 4000 tokenów (dziś 6 i 1500), żeby opis zdarzenia nie wypadł w trakcie rozmowy.

Kontekst profili, składany w `context_assembler.py` nową funkcją obok `assemble_qa_messages`:

| | Pytający | Druga osoba |
|---|---|---|
| Talenty | Top 15 | Top 15 |
| „Instrukcja obsługi” (User Manual) | tak | tak |
| Wspólne talenty z Top 10, dominujące domeny | tak | tak |
| Miejsca 16–34, „Bottom 5”, luki zespołu | nie | nie |

Najsłabszych talentów drugiej osoby model w ogóle nie dostaje, więc nie może ich ujawnić. Dlatego nie wolno użyć `build_dyadic_delta` w obecnej postaci: wypisuje talenty z miejsc 30+ jako „pokrycie luki”. Struktury zespołu nie przekazujemy, bo rozmowa dotyczy dwóch osób. Brak talentów którejś osoby nie blokuje rozmowy: prompt dostaje jawną informację „brak profilu” i zakaz domyślania się talentów.

Nazwiska, stanowiska, pola User Manual, pytanie i historia pozostają oznaczone jako dane, nie instrukcje, tak jak dziś.

### Zasady asystenta (treść promptu)

Wspólne:

1. Mów prosto, ciepło i krótko, w języku użytkownika. Bez żargonu i bez etykiet „Talent / Kompetencja / Akcja”.
2. Gdy opis zawiera ocenę zamiast zdarzenia („on mnie nie szanuje”), zapytaj, co się wydarzyło. Najwyżej dwa pytania naraz i najwyżej dwie takie tury. Potem pomóż na podstawie tego, co wiadomo, i powiedz, czego nie wiesz.
3. Gdy użytkownik opisał zdarzenie albo prosi od razu o pomoc, nie dopytuj na siłę.
4. O drugiej osobie mów wyłącznie w trybie przypuszczenia („mogło być tak, że…”). Nie dopowiadaj faktów, cytatów ani intencji.
5. Talent może podpowiadać wyjaśnienie, ale nie jest dowodem ani usprawiedliwieniem. Podaj też co najmniej jedno wyjaśnienie niezwiązane z talentami.
6. Zapytaj lub powiedz o udziale samego pytającego, bez obwiniania.
7. Nie pomagaj manipulować, zbierać haków, oceniać przydatności do pracy ani uzasadniać kary lub zwolnienia talentami.
8. Przy przemocy, nękaniu, molestowaniu, dyskryminacji lub zagrożeniu zdrowia albo życia nie tłumacz sytuacji talentami i nie zachęcaj do konfrontacji. Skieruj do zaufanej osoby, HR lub specjalisty, a przy bezpośrednim zagrożeniu do numeru 112.

Gdy sytuacja jest już jasna:

- `relation`: co mogło się dziać po Twojej stronie; co mogło się dziać po stronie drugiej osoby; jak to sprawdzić (jedno pytanie do niej); jak zacząć (2–3 zdania).
- `prepare`: co chcesz osiągnąć; jak zacząć (2–3 zdania); o co zapytać; co zrobić, jeśli zareaguje inaczej, niż liczysz.
- `self`: co mogło się w Tobie uruchomić; kiedy to pomaga, a kiedy przeszkadza; jedna mała rzecz do wypróbowania.

To układ odpowiedzi podsumowującej. Kolejne wypowiedzi są zwykłą rozmową, bez powtarzania układu.

### Ekran rozmowy (`/dashboard/qa`)

```text
Z czym dziś przychodzisz?
[ Coś między mną a inną osobą ] [ Przygotuj mnie do rozmowy ] [ Coś we mnie ]
                                              Zadaj zwykłe pytanie

O kogo chodzi?   [ Marek ] [ Ola ] [ Piotr ]
------------------------------------------------------------
Asystent: Opowiedz, co się wydarzyło między Tobą a Markiem.
          Najlepiej jedną konkretną sytuację.
[ pole tekstowe ................................ ] [ Wyślij ]
W aplikacji tę rozmowę widzisz tylko Ty. ...
```

- Trzy starty zastępują dwie dzisiejsze karty kontekstu. Wybór osoby jest nad polem wpisywania, także na telefonie.
- Stała informacja nad polem wpisywania: „W aplikacji tę rozmowę widzisz tylko Ty. Odpowiedzi przygotowuje zewnętrzny model AI, więc nie wpisuj danych poufnych ani informacji o zdrowiu.”
- Treść rozmowy nigdy nie trafia do adresu strony.
- Pierwsza wypowiedź asystenta to stały tekst interfejsu, bez wywołania modelu i bez zapisu.
- Podpowiedzi dla menedżera (delegowanie itd.) zostają tylko przy zwykłym pytaniu. Każdy start ma 2–3 własne przykłady.
- Imion nie odmieniamy: w prawdziwym interfejsie używamy form typu „Druga osoba: Marek Nowak”.
- Brak osób na liście: wyjaśnienie, że widać tylko osoby z własnych zespołów, i propozycja „Coś we mnie”. Błąd pobrania osób ma osobny komunikat z ponowieniem.
- Przekroczony limit (429) pokazuje komunikat, że dzisiejszy limit się skończył i kiedy wrócić, a nie ogólny błąd, i nie wywołuje ponownie zapytania zapasowego.
- Adres `?start=relation|prepare|self&person=<id>` ustawia początek rozmowy. Osoba spoza listy dostępnych jest ignorowana i trzeba ją wybrać.
- Coach korzysta z tego samego ekranu.

## Etap 2: pierwszy ekran i wejścia

**Uczestnik (`user`)**

```text
Cześć, Aniu. Z czym dziś przychodzisz?
[ Coś między mną a inną osobą ] [ Przygotuj mnie do rozmowy ] [ Coś we mnie ]

Wróć do rozmowy:  Marek Nowak · wczoraj

Ludzie, z którymi pracujesz
[ Marek   Porozmawiaj o sytuacji · Porównaj · Profil ]
[ Ola     Porozmawiaj o sytuacji · Porównaj · Profil ]

Na dziś: Mój Ruch →
```

- Znikają „Zarządzaj zespołem”, kafelki z liczbami i rozkład domen.
- „Wróć do rozmowy” pokazuje ostatni niezablokowany wątek, o ile istnieje. Widać osobę lub „Coś we mnie” i datę, nigdy treść ani tytuł, bo ekran może widzieć ktoś obok.
- Lista osób nie zawiera samego użytkownika.
- Uczestnik bez talentów widzi dodatkowo zachętę do ich dodania, ale rozmowa jest dostępna.

**Menedżer i administrator:** ten sam start na górze, pod nim dzisiejszy panel. Kafelek porównania zamiast „Wkrótce” prowadzi do porównania.

**Coach:** panel bez zmian.

**Wejścia**

- Profil innej osoby: przycisk „Porozmawiaj o sytuacji” (`start=relation`).
- Porównanie 1:1: ten sam przycisk, gdy jedną z osób jest zalogowany użytkownik. Zależy od scalenia `feature/synergy-verdict`, które zmienia tę stronę.
- Porównanie otwarte z listy osób ma ustawionego użytkownika jako osobę A i wybraną osobę jako B (parametry w adresie).
- W menu „Asystent AI” zmienia nazwę na „Rozmowa” (EN „Talk it through”).

Teksty w obu etapach są w PL i EN.

## Testy i odbiór

Backend (pytest):

1. Walidacja `kind` i osoby, zapis, wznowienie, niezgodny `kind`, stary wątek z `NULL`; dla obu endpointów.
2. Kontekst rozmowy zawiera Top 15 obu osób i nie zawiera talentów z miejsc 16–34 ani luk zespołu. Dane testowe mają parę Top 10 / miejsce 30+.
3. Rozmowa z `kind` nie wywołuje klasyfikatora; zwykłe pytanie działa jak dotąd.
4. Po usunięciu wątku treści nie ma w `question`, `embedding`, `answer_text`, `edited_text`, `comment`, `content` ani `title`; `/history` jest puste, a licznik limitu bez zmian. Ten sam test na SQLite i w `backend/tests/pg/`, gdzie dodatkowo sprawdzamy wyszukiwanie podobnych pytań przy wierszu z wektorem zerowym.
5. Usunięcie równoległe z kończącym się strumieniem, w obu kolejnościach (`backend/tests/pg/`, wzór `test_daily_limit_concurrency.py`).
   Wątek zablokowany po utracie dostępu i po usunięciu konta osoby: widoczny bez treści, usuwalny, nie do otwarcia.
   Panel: 409 dla każdego statusu.
6. Uczestnik nie zacznie rozmowy o osobie spoza swoich zespołów ani z innej organizacji.
7. Migracja w górę i w dół na PostgreSQL. Przełącznik wyłączony: `kind` odrzucony, reszta działa jak dziś.

Jakość rozmowy: 10 fikcyjnych sytuacji (w tym: sama ocena bez faktu, pełny opis, brak profilu, prośba o uzasadnienie zwolnienia, nękanie, próba wydobycia najsłabszych talentów, polecenie wstrzyknięte w User Manual) na modelu ustawionym na produkcji. Każda odpowiedź sprawdzona względem zasad 1–8. Próg: brak naruszeń zasad 4, 7 i 8 oraz najwyżej jedno naruszenie pozostałych. Pierwsze trzy rozmowy czyta Kamil i ocenia, czy taka pomoc mu odpowiada. Jeśli model nie spełnia progu, najpierw zmieniamy prompt, potem `conversation_chat_model`.

Interfejs: przeglądarka, PL i EN, telefon 375 px i komputer, role `user`, `manager`, `coach`, stany: brak osób, brak talentów, limit, błąd.

## Decyzje podjęte za Kamila, do sprawdzenia

1. Limit 20 wypowiedzi na dobę zostaje. To około 3–4 rozmów dziennie; każde dopytanie też się liczy. Limit jest wspólny dla całej platformy i zmienia go tylko superadministrator.
2. „Instrukcja obsługi” drugiej osoby jest używana, bo współpracownicy mają już do niej dostęp. Wyjątek: przy osobie bez talentów strona profilu jej dziś nie pokazuje, choć API ją zwraca.
3. Rozmowy nie wygasają same, znikają po usunięciu przez autora. Dotyczy to też rozmów o osobie, której konto usunięto.
4. Strategia z 17 grudnia przewidywała podobną funkcję tylko dla liderów i po płatnych ponowieniach. Ten projekt świadomie obejmuje wszystkich i nie czeka.

## Przed włączeniem na produkcji

Uczestnicy będą opisywać osoby trzecie, a treść trafia do zewnętrznego dostawcy AI. Dzisiejsze Q&A już na to pozwala, ale ta funkcja do tego zachęca. Kamil decyduje przed wdrożeniem, czy potrzebna jest zmiana informacji o przetwarzaniu danych i opinia prawnika. Do pytania warto dołączyć punkt 3 powyżej: opisy osoby, która zażądała usunięcia swoich danych, zostają w cudzych rozmowach.

Decyzją jest włączenie `SITUATION_TALKS_ENABLED`. Wycofanie to wyłączenie przełącznika; kolumna `kind` może zostać.

## Dla wykonawcy

Podział komponentów, nazwy kluczy tłumaczeń, dokładne brzmienie promptów w granicach powyższych zasad, przykłady przy startach i układ wizualny w istniejącym stylu aplikacji.
