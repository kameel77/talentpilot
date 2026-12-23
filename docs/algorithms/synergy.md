# Synergia pary

**Co mówi:** czy dwie osoby razem pokrywają więcej niż silniejsza z nich w pojedynkę i czy mają dość wspólnego gruntu, żeby z tego skorzystać.

Podobieństwo samo w sobie nie jest synergią. Dlatego wskaźnik nie jest jedną liczbą, tylko werdyktem z dwóch niezależnych osi.

**Dane wejściowe:** Top 15 obu osób. Waga talentu to `16 - pozycja`, więc #1 waży 15, #15 waży 1, a cały profil 120.

## Jak liczymy

### 1. Uzupełnianie się (zysk pary)

1. Dla każdej osoby sumujemy wagi talentów w każdej z 4 domen.
2. Poziom domeny to ta suma, ale najwyżej 30. 30 to 25% profilu, czyli równy udział jednej z czterech domen.
3. Dla pary bierzemy w każdej domenie wyższy z dwóch poziomów i sumujemy.
4. Zysk = suma pary minus suma silniejszej osoby.

Zysk 0 oznacza, że para nie pokrywa domen lepiej niż jedna z tych osób sama.

### 2. Wspólny grunt

Dla każdego wspólnego talentu bierzemy niższą z dwóch wag i sumujemy. Talent na pozycjach #2 i #3 daje 13 punktów, a na #2 i #14 tylko 2.

### 3. Percentyl

Oba wyniki zamieniamy tabelą na percentyl względem losowych par. **50 oznacza przeciętną losową parę.** Tabele powstały z 500 tys. par losowych list Top 15 (seed 20261223) przy liczebności domen 9/8/9/8. Próg 50 odpowiada surowym wartościom: wspólny grunt co najmniej 37, zysk co najmniej 9.

### 4. Werdykt

| | Uzupełnianie się ≥ 50 | Uzupełnianie się < 50 |
|---|---|---|
| **Wspólny grunt ≥ 50** | Synergia | Zgodność |
| **Wspólny grunt < 50** | Potencjał | Brak wyraźnej synergii |

### 5. Powody pod werdyktem

- **Osoba wzmacnia parę w domenie:** jej poziom w domenie jest wyższy o co najmniej 10. Nie dotyczy domen, które są wspólną luką.
- **Wspólna luka:** obie osoby mają w domenie sumę wag poniżej 15. Dotyczy ok. 5% losowych par.

## Przykład

| | Wykonywanie | Wpływ | Relacje | Strategia | Suma poziomów |
|---|---|---|---|---|---|
| Osoba A, suma wag | 50 | 3 | 49 | 18 | |
| Osoba A, poziom | 30 | 3 | 30 | 18 | 81 |
| Osoba B, suma wag | 3 | 50 | 49 | 18 | |
| Osoba B, poziom | 3 | 30 | 30 | 18 | 81 |
| Para, poziom | 30 | 30 | 30 | 18 | 108 |

Zysk = 108 - 81 = 27, czyli 99. percentyl. Przy wspólnym gruncie 73 (100. percentyl) werdykt to **Synergia**: A wzmacnia Wykonywanie, a B Wywieranie wpływu.

## Jak czytać

| Werdykt | Znaczenie | Co z tym zrobić |
|---|---|---|
| Synergia | Uzupełniacie się i łatwo się rozumiecie | Dzielić zadania według mocnych stron |
| Zgodność | Łatwe porozumienie, podobne mocne strony | Ustalić role, sprawdzić wspólne luki |
| Potencjał | Dużo do zyskania, inne style działania | Umówić zasady współpracy |
| Brak wyraźnej synergii | Talenty nie wskazują przewagi pary | Oprzeć się na rolach i celu |

Wśród losowych par werdykty rozkładają się tak: synergia 21,6%, zgodność 27,2%, potencjał 28,5%, brak 22,8%.

**Niepełne profile:** jeśli którakolwiek osoba nie ma kompletu pozycji 1-15, werdykt to „Za mało danych”. Dotyczy to m.in. profili Top 5.

## Ograniczenia

- Próg 25% na domenę, granica 50 i porównanie do losowych par to założenia, a nie wynik walidacji. Prawdziwe profile nie są losowe.
- Wskaźnik mówi o potencjale wynikającym z talentów, a nie o jakości relacji ani przyszłych wynikach.
- Ślepa ocena 20-30 par przez coacha, wymagana w specu przed produkcją: **jeszcze niewykonana**.
- To inna definicja niż [pary komplementarne](team-analytics.md#pary-komplementarne) w widoku zespołu.

## Historia

- **2026-12-23:** werdykt zastąpił sumę punktów 0-100 (wspólne talenty do 40, pokrycie domen w Top 5 do 30, bliskość pozycji do 30). Stary wynik dawał „Wysoką synergię” 99,6% losowych par, ze średnią 88.

**Kod:** `backend/services/synergy_service.py` · **Testy:** `backend/tests/test_synergy_service.py` · **Spec:** [2026-12-23-synergy-verdict-design.md](../superpowers/specs/2026-12-23-synergy-verdict-design.md)
