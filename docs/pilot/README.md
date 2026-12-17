# Pakiet materiałów pilotażowych (`docs/pilot/`)

Źródłem prawdy dla treści merytorycznych są pliki Markdown i wzorce w katalogu `docs/pilot/`:
- `docs/pilot/delegowanie.md` — treść kart dwóch prób delegowania (wersje na telefon i do druku), zasady programu, przykład wzorcowy oraz fikcyjne rozmowy treningowe;
- `docs/pilot/rozbior-sytuacji.md` — treść jednostronicowej Karty C (rozbiór sytuacji przed rozmową na D14 — karta zostaje u lidera);
- `docs/pilot/proba-rozmowy.md` — treść scenek A dla trenera na D14 oraz źródło fikcyjnych historii i reakcji do demo offline (`proba-rozmowy.html`);
- `docs/pilot/raport-hr.md` — treść jednostronicowego raportu decyzji HR na danych fikcyjnych;
- `docs/pilot/instrukcja-trenera.md` — instrukcja prowadzenia 4-tygodniowego programu, harmonogram i checklista testu na sucho;
- `docs/pilot/pomiar.xlsx` — wzorcowy arkusz pomiaru klienta zapisany z przeliczonymi wartościami formuł.

Poza pakietem dla partnera znajdują się materiały do wewnętrznego testu z dwoma trenerami w `docs/pilot/test-ac/` (`scenariusze.md`, `klucz.md`, `ocena.csv`, `ocena-a-slepa.csv`, `wyniki.md`).

Gotowy pakiet dla trenera z firmy partnerskiej znajduje się w katalogu **`docs/pilot/pakiet-trenera/`** (bez plików `.md` ani dokumentacji wewnętrznej TalentPilot).

## Zawartość `docs/pilot/pakiet-trenera/`

| Plik | Format | Przeznaczenie |
|---|---|---|
| `zacznij-tutaj.docx` / `.pdf` | Word + PDF | Krótka mapa pakietu dla trenera, zasady pracy i cennik partnerski |
| `instrukcja-trenera.docx` / `.pdf` | Word + PDF | Pełna instrukcja prowadzenia programu dla trenera |
| `rozbior-sytuacji.docx` / `.pdf` | Word + PDF (1 strona A4) | Karta C dla lidera na D14 (4 kroki rozbioru sytuacji przed rozmową; zostaje u lidera) |
| `proba-rozmowy.docx` / `.pdf` | Word + PDF | Scenki A dla trenera na D14 (3 bariery, zmiana założenia, przykład po próbie, przerwanie) |
| `proba-rozmowy.html` | HTML offline | Samodzielne demo na telefon (360 px, offline, fikcyjne wybory, bez zapisu, z wydrukiem C → A) |
| `delegowanie-do-druku-z-mocna-strona.docx` / `.pdf` | Word + PDF (1 strona A4) | Karta do druku dla grup z profilem mocnych stron |
| `delegowanie-do-druku-bez-profilu.docx` / `.pdf` | Word + PDF (1 strona A4) | Karta do druku dla grup bez profilu |
| `delegowanie-do-telefonu.docx` / `.pdf` | Word + PDF | Warianty tekstowe do skopiowania do notatnika/komunikatora w telefonie |
| `delegowanie-zasady-i-przyklady.docx` / `.pdf` | Word + PDF | Zasady w pigułce, przykład wzorcowy, kwalifikacja odpowiedzi i 2 fikcyjne rozmowy |
| `raport-hr.docx` / `.pdf` | Word + PDF (1 strona A4) | Wzorcowy raport decyzji HR na danych fikcyjnych (11 pt, marginesy 15 mm) |
| `pomiar.xlsx` | Excel | Kopia arkusza klienta zapisana z przeliczonymi wartościami (podgląd nie pokazuje `0%`) |
| `rejestr-grup.xlsx` | Excel | Pusty rejestr grup dla trenera/partnera (bez danych osobowych i wewnętrznych kosztów TalentPilot) |

## Jak odtworzyć pliki po zmianie źródeł `.md`

Po każdej edycji `delegowanie.md`, `rozbior-sytuacji.md`, `proba-rozmowy.md`, `raport-hr.md` lub `instrukcja-trenera.md`:

1. Uruchom generator pakietu z katalogu głównego repozytorium:
   ```bash
   uv run --with python-docx --with openpyxl --with pymupdf python3 docs/pilot/build_pakiet.py
   ```
   Skrypt parsuje zaktualizowane pliki `.md`, odtwarza wszystkie pliki `.docx`, `.pdf`, `proba-rozmowy.html`, `rejestr-grup.xlsx` oraz kopiuje `pomiar.xlsx` do `docs/pilot/pakiet-trenera/`.
2. Jeśli zmieniano `docs/pilot/pomiar.xlsx`, otwórz go w Excelu / LibreOffice Calc i zapisz po pełnym przeliczeniu formuł, aby w XML arkusza zostały zapisane wartości `<v>` (sprawdź komendą `python3 -c "import openpyxl; wb=openpyxl.load_workbook('docs/pilot/pakiet-trenera/pomiar.xlsx', data_only=True); print(wb['1_Podsumowanie_Sumy']['C18'].value)"` — powinno zwrócić `0.7`, a nie `0` lub `None`, oraz zweryfikuj podgląd np. przez `qlmanage -t`).
3. Jeśli zmieniano układ lub długość `raport-hr.md`, `rozbior-sytuacji.md` albo kart do druku:
   - otwórz `docs/pilot/pakiet-trenera/raport-hr.docx`, `rozbior-sytuacji.docx`, `delegowanie-do-druku-z-mocna-strona.docx` i `delegowanie-do-druku-bez-profilu.docx` w programie obsługującym `.docx` (Word, LibreOffice Writer lub Apple Pages) i upewnij się, że każdy z tych dokumentów mieści się na **1 stronie A4** (dla `raport-hr.docx` przy czcionce `11 pt` i marginesach `15 mm`);
   - jeśli eksportujesz PDF bezpośrednio z LibreOffice Writer (`soffice --headless --convert-to pdf --outdir docs/pilot/pakiet-trenera docs/pilot/pakiet-trenera/*.docx`), upewnij się, że liczba stron `raport-hr.pdf`, `rozbior-sytuacji.pdf` oraz obu kart do druku wynosi `1`.
4. Sprawdź przed wysyłką do partnera, że w `docs/pilot/pakiet-trenera/` nie ma żadnych notatek wewnętrznych ani danych prawdziwych osób.
