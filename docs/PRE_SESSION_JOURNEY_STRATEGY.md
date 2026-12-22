# Uczestnik przed sesją: strategia, funkcje i proces

**Wersja 2** · 2026-12-22 · zastępuje wersję z 21.12 · **Status:** propozycja do decyzji Kamila, bez zmian w kodzie

**Podstawa:** odczyt kodu z gałęzi `dev` bez uruchamiania aplikacji, materiały pilota w `docs/pilot/`, strategia z 13.12.2026 w Vault (`projects/talent-pilot/strategy/`) i publiczne strony Gallupa. Zdania o pracy coacha i zachowaniu uczestników są hipotezami, chyba że podano źródło.

---

## 1. Werdykt

> **Uczestnik przychodzi przygotowany, a coach przychodzi z briefem.**

Zaczynamy od chwili, w której raport już istnieje. Coach wysyła uczestnikowi osobisty link. Uczestnik bez zakładania hasła przechodzi przez swoje Top 5, odpowiada na trzy pytania i przekazuje odpowiedzi coachowi. Coach dostaje jedną stronę do przeczytania przed sesją.

Najpierw sprawdzamy to ręcznie na 3–5 klientach Kamila (sekcja 7). Budujemy tylko wtedy, gdy brief faktycznie zmienia plan sesji.

**Odejście od pierwotnego założenia.** W prośbie konto zakładał coach lub admin platformy. Tu nadal zakładają oni profil, ale uczestnik dostaje link zamiast konta z hasłem. Hasło może ustawić po sesji. To decyzja 3 w sekcji 8.

**Co się zmieniło względem wersji 1.** Pierwsza wersja zaczynała od zaproszeń, statusów i przypomnień. Znaczną część tej logistyki coach ma już w Gallup Access, więc przesunęliśmy ją na koniec.

---

## 2. Skąd bierze się przewaga coacha

### Co coach ma już gdzie indziej

| Potrzeba | Kto ją dziś pokrywa |
|---|---|
| Wysłanie kodów, status testu, powiadomienie o ukończeniu, pobranie raportu | Gallup Access. [Code Management](https://www.gallup.com/access/710297/code-management.aspx) deklaruje to także bez subskrypcji |
| Zwykłe pytania przed sesją | Dowolny formularz |
| Przypomnienia i zadania między sesjami | Narzędzia dla coachów, np. CoachAccountable (przegląd w strategii z 13.12) |

Opis Gallupa pochodzi ze strony producenta (odczyt 22.12.2026) i nie był sprawdzony na koncie. Coach widzi wyniki, gdy kupił kody osobiste, gdy uczestnik sam je udostępnił albo gdy ma uprawnienia w portalu organizacji ([pomoc Gallupa](https://support.gallup.com/hc/en-us/articles/40582349924115-How-do-I-view-the-results-of-someone-I-purchased-a-code-for)). W innych przypadkach raport musi przekazać uczestnik.

### Co daje TalentPilot

Formularz nie zna talentów uczestnika. TalentPilot zna i może zapytać o konkretne: „Masz wysoko Rozwagę. Kiedy ostatnio ci pomogła, a kiedy przeszkodziła?". Odpowiedź trafia obok profilu, z którym coach pracuje potem na sesji i warsztacie.

| Korzyść | Jak powstaje |
|---|---|
| **Lepsza sesja** | Zaczyna się od celu i prawdziwej sytuacji uczestnika, a nie od definicji talentu |
| **Krótsze przygotowanie** | Coach czyta jedną stronę zamiast raportu i korespondencji |
| **Mocniejsza oferta** | „Indywidualne przygotowanie każdego uczestnika" jest konkretną pozycją w wycenie |
| **Ciągłość** | Po sesji coach wie, od czego uczestnik zaczynał |

Gallup ma własnego asystenta AI do przygotowania spotkań. Naszą odpowiedzią są słowa samego uczestnika, a nie kolejna interpretacja jego raportu.

---

## 3. Jak to działa

### Oczami uczestnika

1. Dostaje od coacha wiadomość z linkiem. Nadawcą jest coach, nie system.
2. Widzi, kto go zaprasza, na kiedy jest sesja, kto przeczyta odpowiedzi i kiedy zostaną usunięte.
3. Przechodzi przez Top 5. Przy każdym talencie zaznacza „to ja", „częściowo" albo „nie rozpoznaję". Przy dwóch wybranych opisuje, kiedy talent pomógł, a kiedy przeszkodził.
4. Odpowiada na trzy pytania o sesję (załącznik A). Każde może pominąć.
5. Sprawdza całość, może zapisać sobie kopię i naciska **„Przekaż coachowi"**. Do tej chwili treść odpowiedzi nie opuszcza jego urządzenia. Przekazać można raz; poprawka wymaga nowego linku od coacha.

Cel projektowy to około 10 minut na telefonie. Trzeba go zmierzyć w próbie.

**Gdy raportu jeszcze nie ma,** ten sam link pokazuje tekst coacha: jak przygotować się do testu i kiedy go zrobić. Tak spełniamy pierwotną potrzebę (konto z informacją o przygotowaniu do testu) bez osobnego modułu.

### Skąd bierze się raport

Raport może trafić do aplikacji dwiema drogami. Obie działają od etapu 1.

| Droga | Kiedy |
|---|---|
| **Coach** pobiera raport z Gallup Access i importuje go | Domyślnie, tak jak Kamil pracuje dziś |
| **Uczestnik** wgrywa PDF pod swoim linkiem | Kod kupił sam lub kupił go pracodawca, zrobił test wcześniej albo coach woli mu to zostawić |

Uczestnik wybiera plik, widzi odczytane Top 5 i potwierdza, że to jego wynik. Od razu przechodzi do pytań. Zasady:

- Wgrać raport można tylko wtedy, gdy profil nie ma jeszcze talentów. Raportu dodanego przez coacha link nie zastępuje.
- Gdy imię i nazwisko w pliku różnią się od profilu, aplikacja ostrzega przed zapisem, a coach widzi oznaczenie do sprawdzenia.
- Zapisujemy tylko ranking talentów. Plik PDF jest usuwany po odczycie, tak jak dziś.
- Pomyłkę poprawia coach na stronie tej osoby.

### Oczami coacha

1. Dodaje osoby tak jak dziś: importuje raporty PDF albo tworzy profil bez raportu. Raport, który przyjdzie później, wgrywa uczestnik przez link albo coach na stronie tej osoby. Import zbiorczy się do tego nie nadaje, bo zawsze tworzy nowe profile.
2. Zaznacza osoby, podaje datę sesji i opcjonalną nazwę grupy, np. „Otwarte, 14 lutego". Aplikacja tworzy osobisty link dla każdej z nich.
3. Kopiuje linki i wysyła je własnym mailem lub komunikatorem.
4. Widzi na liście: *brak raportu*, *czeka na odpowiedzi*, *gotowe*.
5. Przed sesją otwiera brief osoby albo grupy.

**Admin platformy** może wykonać kroki 1–3 za coacha: wskazuje go jako odbiorcę i przekazuje mu linki. Sam odpowiedzi nie widzi.

### Co zawiera brief

| Brief osoby | Brief grupy |
|---|---|
| Cel uczestnika na tę sesję | Lista osób z ich celami |
| Sytuacja, którą chce omówić | Rozkład domen |
| Talenty nierozpoznane i częściowo rozpoznane, na górze | Talenty najczęściej nierozpoznawane |
| Przykłady „pomogło / przeszkodziło" jego słowami | Kto jest bez raportu lub bez odpowiedzi |
| Pełne Top 5 | |

Pierwsza wersja **tylko porządkuje odpowiedzi, bez AI**. Dzięki temu nie ma kosztu ani zmyślonych wniosków, a odpowiedzi nie trafiają do dostawcy modelu. Pytania podpowiadane przez AI dodamy, jeśli coachom będzie ich brakowało.

### Po sesji

Uczestnik, który chce wracać do profilu, dostaje zwykłe zaproszenie i ustawia hasło. Profil z importu PDF nie ma e-maila, więc coach musi go najpierw uzupełnić. Obecny mechanizm `/join` aktywuje ten sam profil, więc talenty zostają. Konto jest wtedy odpowiedzią na potrzebę, a nie warunkiem wejścia.

---

## 4. Trzy formaty, jeden proces

| | Mentoring 1:1 | Szkolenie zamknięte | Szkolenie otwarte |
|---|---|---|---|
| **Gdzie są osoby** | Klienci indywidualni coacha | Firma klienta, do dnia sesji **poza zespołem** | Klienci indywidualni coacha |
| **Co je łączy** | Nic | Nazwa grupy, od dnia sesji także zespół | Nazwa grupy |
| **Czy się widzą** | Nie | Do dnia sesji nie, potem przez zespół | Nie |
| **Brief** | Osoby | Osoby i grupy | Osoby i grupy |
| **Sponsor** | Brak | Coach podaje same liczby, dla grup od 5 osób | Brak |

Nazwa grupy to zwykła etykieta widoczna dla coacha. Pozwala obsłużyć szkolenia otwarte bez nowego rodzaju zespołu i bez ryzyka, że obce osoby zobaczą swoje profile.

**Dlaczego poza zespołem.** Profil bez hasła dodany do zespołu od razu widzi każdy członek, który ma już konto: imię, e-mail i cały ranking talentów. Pokazuje go też publiczny link prezentacji, jeśli jest włączony. Koledzy zobaczyliby więc wyniki, zanim trener wprowadzi temat. API pozwala założyć profil w firmie bez zespołu; przeniesienie całej grupy do zespołu w dniu sesji trzeba dorobić. Admin i menedżer firmy widzą takie profile od początku.

### Relacja z programem po warsztacie

Priorytetem kwartału jest wariant A, czyli czterotygodniowy program sprzedawany przez firmy szkoleniowe. Jego podstawowa ścieżka działa bez aplikacji: uczestnicy mają kody `L-01…`, a treść ich zadań nie trafia do TalentPilot. Wynikają z tego trzy zasady:

- Przygotowania **nie używamy na ścieżce podstawowej**, bo imię i Top 5 już łamią jej założenia. Dopuszcza je tylko opcjonalna ścieżka z aplikacją, wybrana świadomie przez trenera i klienta.
- Także tam pomijamy pytanie o konkretną sytuację, bo mogłoby ujawnić treść zadania z programu.
- Nie dodajemy przygotowania do płatnych grup pilota, bo zmieniłoby to warunki pomiaru w dniu 7 i dniach 22–28.

Planowane w KAM-527 karty ćwiczeń też mają używać odwoływalnego linku z terminem ważności. Wspólny może być sam mechanizm linku. Dane trzymamy osobno, bo tam miejsca są anonimowe, a tu osoby są imienne.

---

## 5. Funkcje i kolejność

**Decyzja z 22.12.2026.** Kamil rozpoczął budowę etapu 1 bez czekania na próbę i ponowienia. Pierwszy krok to profil, mail z aplikacji i strona z raportem (`docs/superpowers/specs/2026-12-22-session-prep-invite-design.md`). Mail od początku wysyła więc aplikacja, a nie coach ze swojej skrzynki. Pytania i brief powstają w kroku 2, a grupy i przypomnienia w kroku 3.

Wielkość jest względna i służy do porównania etapów, nie do planowania terminów.

| Etap | Co powstaje | Warunek startu | Wielkość |
|---|---|---|---|
| **0. Próba ręczna** | Nic w kodzie. Wiadomość, formularz i brief z załączników | Można zacząć od razu | – |
| **1. Link i brief** | Osobisty link, strona uczestnika, wgranie PDF przez uczestnika, lista gotowości, brief osoby i grupy, tekst coacha przed testem, dodanie grupy do zespołu w dniu sesji, usuwanie odpowiedzi, pomiar | Pozytywna próba oraz decyzje z sekcji 8, w tym moment budowy | Największa |
| **2. Mniej pracy ręcznej** | Wysyłka i przypomnienia z aplikacji, własne pytania coacha | Coachowie używają etapu 1 przy kolejnych sesjach | Średnia |
| **3. Rozszerzenia** | Pytania podpowiadane przez AI, porównanie „przed i po", raport liczbowy dla sponsora | Potrzeba zgłoszona przez płacących coachów | Do ustalenia |

**Świadomie poza zakresem:** przechowywanie kodów Gallupa, własne śledzenie statusu testu, kalendarz i rezerwacje, czat, płatności uczestników oraz asystent AI dla uczestnika.

**„Instrukcja obsługi" też poza etapem 1.** Jej pola mogą być widoczne dla zespołu i na publicznej wizytówce, a asystent AI używa ich jako kontekstu. Odpowiedzi sprzed sesji nie mogą tam trafiać automatycznie.

### Co już mamy, a czego brakuje

| Element | Stan w kodzie |
|---|---|
| Import wielu raportów i profil bez hasła | Jest (`PdfBatchImport.tsx`, `POST /invitations/ghost`) |
| Zachowanie talentów po ustawieniu hasła | Jest (`POST /invitations/accept`) |
| Token przechowywany jako skrót, z terminem i odwołaniem | Wzorzec jest w zaproszeniach (`TeamInvitation`) |
| Limit liczby zapytań na stronach publicznych | Jest (`rate_limiter.py`), do sprawdzenia dla zapisu |
| Krótkie opisy talentów | Pole jest; prawa do treści sprawdza osobne zadanie KAM-526 |
| Osobisty link do przygotowania, data sesji, odpowiedzi, brief | Brak |
| Wgranie PDF przez uczestnika z kontem | Jest, w „Moich talentach" |
| Wgranie PDF przez link, bez logowania | Brak. Odczyt rankingu i nazwiska z PDF jest gotowy (`gallup_pdf_parser.py`), ale dzisiejszy endpoint wymaga konta i nie ogranicza rozmiaru pliku |
| Zdarzenia analityczne | Brak |
| Zadania uruchamiane według harmonogramu | Nie znalazłem; potrzebne do usuwania odpowiedzi po terminie i przypomnień |

### Szkic danych dla etapu 1

Jedna nowa tabela, np. `session_preps`: uczestnik, **coach-odbiorca**, skrót tokenu, data sesji, etykieta grupy, termin ważności, data odwołania, odpowiedzi, data przekazania. Odbiorca jest osobnym polem, bo link może utworzyć także admin platformy w imieniu coacha. Przy samym skrócie pełny link da się pokazać tylko raz; ponowne skopiowanie oznacza nowy link i unieważnienie starego. Tekst przed testem jest ustawieniem coacha.

---

## 6. Prywatność i bezpieczeństwo

Odpowiedzi mogą dotyczyć przełożonych i trudnych sytuacji w pracy. Uczestnik napisze szczerze tylko wtedy, gdy wie, kto je przeczyta.

| Kto | Talenty | Odpowiedzi sprzed sesji |
|---|---|---|
| Uczestnik | Tak, przez link lub konto | Do momentu przekazania i we własnej kopii |
| Coach-odbiorca | Tak | Tak, dopóki ma dostęp do uczestnika |
| Inny coach, HR, admin lub menedżer firmy | Według dzisiejszych zasad aplikacji | **Nie** |
| Inni uczestnicy | Od dodania do wspólnego zespołu, jeśli patrzący ma konto | **Nie** |
| Admin platformy | Tak | **Nie w aplikacji.** Osoba z dostępem do bazy technicznie może je odczytać |
| Asystent AI | Według dzisiejszych zasad aplikacji | **Nie** |

**Wymagania dla etapu 1:**

1. **Osobny token.** Nie używamy `public_token`. Prowadzi do wizytówki do udostępniania, która działa też dla profili bez hasła i domyślnie pokazuje prawdziwy e-mail oraz telefon.
2. **Odbiorcą jest wyłącznie coach** z dostępem do uczestnika. Jego nazwisko widać na stronie linku i po przekazaniu odpowiedzi nie można go zmienić. HR ani menedżer nie mogą wskazać siebie.
3. **Dostęp po odbiorcy, bez wyjątków.** Dzisiejsza kontrola `check_user_access` przepuszcza admina i menedżera firmy oraz admina platformy, więc nie wystarczy.
4. **Jedno przekazanie.** Potem link nie przyjmuje zmian i nie pokazuje odpowiedzi. Kto go przejmie, zobaczy imię i Top 5, ale nie przeczyta ani nie nadpisze cudzych słów. Przed przekazaniem mógłby jednak odpowiedzieć za uczestnika.
5. **Termin i odwołanie.** Link wygasa po sesji. Coach może go odwołać i utworzyć nowy.
6. **Usuwanie.** Usuwa coach, sam lub na prośbę uczestnika. Bez działania coacha odpowiedzi znikają po upływie terminu z decyzji 4. Link nie służy do usuwania, bo mógłby to zrobić każdy, kto go ma.
7. **Zmiany wokół profilu.** Gdy coach traci dostęp do uczestnika, odpowiedzi są usuwane. Gdy profil jest scalany z istniejącym kontem, przechodzą na nie, bo dziś scalenie kasuje profil bez hasła. Gdy firma usuwa profil, znikają razem z nim.
8. **Bezpieczne wgrywanie pliku.** Wymaga ważnego linku. Limit rozmiaru i liczby prób, wyłącznie PDF, bez przechowywania pliku.
9. **Jasna informacja przed wgraniem raportu i pierwszym pytaniem:** kto czyta, po co, jak długo, jak poprosić o usunięcie i że udział jest dobrowolny.

Podstawę przetwarzania, treść informacji i umowę powierzenia z firmą szkoleniową powinien potwierdzić prawnik przed etapem 1. Gdy raport wgrywa coach, uczestnik powinien wiedzieć o tym wcześniej.

**Prawa Gallupa.** Teksty piszemy własnymi słowami, bez treści testu i cytatów z raportu. Otwarte zastrzeżenie ze strategii z 13.12 dotyczące zgody Gallupa obejmuje także tę funkcję.

**Limit planu.** Każdy profil liczy się do limitu już od utworzenia. Coach bez płatnego planu i po okresie próbnym zmieści 3 osoby. Limit nie blokuje profili zakładanych przez admina platformy.

---

## 7. Próba ręczna

**Kto:** 3–5 klientów Kamila przed zaplanowaną sesją, poza płatnymi grupami pilota. Potrzebny jest gotowy raport.

1. Zanim przeczytasz odpowiedzi, zapisz w dwóch zdaniach plan sesji na podstawie samego raportu.
2. Wyślij wiadomość i pytania (załączniki A i B) około tygodnia przed sesją. Przypomnij raz.
3. Ułóż brief według tabeli z sekcji 3 i zapisz, ile minut to zajęło.
4. Zapisz, co zmieniłeś w planie po lekturze.
5. Po sesji zapytaj uczestnika: „Co z przygotowania się przydało, a co było zbędne?".

| Pytanie | Sygnał do budowy | Sygnał do zmiany pomysłu |
|---|---|---|
| Czy brief zmienił plan sesji? | W większości przypadków | Najwyżej w jednym |
| Czy uczestnicy odpowiadają? | Większość, najwyżej po jednym przypomnieniu | Mniej niż połowa |
| Czy pytania o talenty dają więcej niż pytania ogólne? | Zmiana planu wynikała z odpowiedzi o talentach | Wystarczyły cel i sytuacja, czyli zwykły formularz |

Progi są robocze, a próba jest mała. Pokaże, czy pomysł ma sens dla Kamila, ale nie dowiedzie popytu. Dlatego równolegle warto zapytać trzech innych trenerów: jak rozdają kody, co wiedzą o uczestniku przed sesją i czy wpisaliby takie przygotowanie do oferty. To osobne rozmowy: strategia każe prowadzić rozmowy partnerskie w wariancie A bez prezentowania produktu.

**Trzeci wiersz jest najważniejszy.** Jeśli pytania o talenty nic nie wnoszą, znika główna przewaga nad formularzem i etapu 1 nie należy budować w tym kształcie.

**Po uruchomieniu etapu 1 mierzymy:** odsetek rozpoczętych przygotowań (samo otwarcie linku zawyżają podglądy w komunikatorach), odsetek przekazanych odpowiedzi, czy coach otworzył brief przed sesją i czy użył linków przy następnej sesji lub grupie. Zdarzenia nie zawierają treści odpowiedzi ani nazw talentów.

---

## 8. Decyzje

| # | Pytanie | Rekomendacja |
|---|---|---|
| 1 | Kiedy budować etap 1: po udanej próbie czy dopiero po płatnych ponowieniach w wariancie A? | **Rozstrzygnięte 22.12.2026:** budujemy od razu. Wcześniejsza rekomendacja: próba teraz, etap 1 po ponowieniach, bo strategia zabrania rozwijania dróg równolegle. Wyjątek tylko wtedy, gdy coach zapłaci za tę funkcję z góry |
| 2 | Kto dostarcza raport? | **Rozstrzygnięte 22.12.2026:** Kamil pobiera go z Gallup Access, a uczestnik może też wgrać go sam. Obie drogi wchodzą do etapu 1 |
| 3 | Czy link bez hasła może zastąpić konto, które pierwotnie zakładałeś? | **Rozstrzygnięte 22.12.2026:** tak, z zabezpieczeniami z sekcji 6. Konto pozostaje opcją po sesji |
| 4 | Jak długo przechowywać odpowiedzi? | 90 dni po sesji, do potwierdzenia z prawnikiem |
| 5 | Czy przy szkoleniu zamkniętym uczestnicy trafiają do zespołu dopiero w dniu sesji? | Tak, żeby nikt nie zobaczył cudzych wyników przed wprowadzeniem trenera |

Próbę ręczną można zacząć bez dalszych decyzji. Pozostałe są potrzebne przed etapem 1.

---

## Załącznik A. Pytania dla uczestnika

**O talentach**

- Przy każdym talencie z Top 5 zaznacz: to ja / częściowo / nie rozpoznaję.
- Wybierz dwa talenty, najlepiej ten, w którym widzisz siebie najbardziej, i ten, który pasuje najmniej. Kiedy ostatnio każdy z nich ci pomógł, a kiedy przeszkodził?

**O sesji**

1. Po czym poznasz, że ta sesja była warta twojego czasu?
2. Jaką jedną sytuację z najbliższych tygodni chcesz omówić? Nie podawaj nazwisk ani danych firmy. *(Pomijamy w grupach programu po warsztacie).*
3. Co jeszcze warto, żebym wiedział przed spotkaniem?

## Załącznik B. Wiadomość z pytaniami

> Cześć [imię],
>
> spotykamy się [data]. Żebyśmy od razu zajęli się tym, co dla ciebie ważne, proszę o krótkie przygotowanie: [link].
>
> Przejdziesz przez swoje pięć talentów i odpowiesz na trzy pytania. Każde możesz pominąć. Odpowiedzi przeczytam tylko ja i wykorzystam je wyłącznie do przygotowania naszej sesji. Usunę je do [data].
>
> Najlepiej zrób to do [data].
>
> [podpis]

*W próbie ręcznej wklej Top 5 uczestnika do formularza. Obietnica „przeczytam tylko ja" jest prawdziwa tylko wtedy, gdy nikt inny nie ma dostępu do formularza i jego wyników. W etapie 1 treść trzeba uzgodnić z informacją o TalentPilot jako dostawcy systemu.*

## Załącznik C. Wiadomość przed testem

> Cześć [imię],
>
> przed naszą sesją [data] wypełnij proszę badanie CliftonStrengths. Kod i instrukcję znajdziesz [gdzie].
>
> Zarezerwuj 45 minut spokojnego czasu, bez spotkań i powiadomień. Odpowiadaj tak, jak działasz na co dzień, a nie tak, jak wypada. Nie ma tu dobrych ani złych wyników.
>
> Gdy dostaniesz raport, [nic nie rób, zobaczę go u siebie / prześlij mi go / wgraj go pod tym linkiem: (od etapu 1)]. Nie musisz się go uczyć. Zaznacz tylko, co cię w nim zaskoczyło.
>
> Zrób to proszę do [data].
>
> [podpis]

*45 minut zaleca pomoc Gallupa, artykuł 360050439534 (odczyt 22.12.2026).*
