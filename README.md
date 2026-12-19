# SoftwareGraph — lokalne przekazanie zadania

Wymagany .NET 10. Polecenia poniżej zakładają PowerShell 7 z katalogu AL. Zestaw testowy wymaga Pythona 3.10+ oraz Windows x64. [Instrukcja całego zestawu](../../docs/evidence/IT-0008/sg/results.md) podaje dodatkowe narzędzia. Do testów samego przekazania nie jest potrzebny CodeGraph.

~~~powershell
rtk proxy dotnet build tools/SoftwareGraph -c Release --artifacts-path "$env:TEMP/AL-SG04B"
$cli = "$env:TEMP/AL-SG04B/bin/SoftwareGraph/release/SoftwareGraph.dll"
rtk proxy python tools/SoftwareGraph/verify_resume.py $cli
rtk proxy python tools/SoftwareGraph/verify_handoff.py $cli
rtk proxy python -X utf8 tools/SoftwareGraph/verify_snapshot.py $cli -v
rtk proxy python -X utf8 tools/SoftwareGraph/verify_recursive.py $cli -v
~~~

## Koordynacja

[Rezerwacje zadania](Reservations/README.md) weryfikują właściciela, wersję, termin i skrót wyniku. Oddzielny magazyn pozostaje niezależny od aktualności przekazania. Dwa różne zadania wciąż mogą zmieniać ten sam plik. Przed delegowaniem rozdziel zakres zapisu, a po otrzymaniu wyników zweryfikuj dowody.

## Przygotowanie

Wybierz osobny katalog magazynu pod katalogiem projektu. Przekazuj go jako `STORE`. Argumenty ścieżek poleceń są bezwzględne lub liczone od katalogu procesu. Wewnątrz manifestu ścieżki są względne do `ROOT`, z ukośnikiem POSIX. Wskaż oryginalne pliki, bez linków, pustych segmentów lub przejść do rodzica. Magazyn nie może zawierać wejść.

Manifest JSON wersji 1 ma dokładnie pięć pól.

| Pole | Treść |
|---|---|
| schema | 1 dla pierwotnego manifestu, 2 dla snapshot |
| iteration | Identyfikator IT-0008 lub z jedną wielką literą na końcu, np. IT-0008B |
| task | Identyfikator w formie `AL/task/R00-session` |
| note | Ścieżka do notatki UTF-8, najwyżej 256 KiB |
| inputs | Tablica obiektów z niepowtarzającym się `path` i polem `sha256` zawierającym 64 małe cyfry szesnastkowe |

Manifest do 1 MiB. Oblicz skróty z bajtów na dysku, bez zmiany końców linii. W wersji 1 uwzględnij START.MD, notatkę, stosowane dowody oraz wszystkie bezpośrednie pliki .cs i .csproj z `spikes/AL.PtyProbe/`, jeśli katalog istnieje. Każdy autor powinien przygotować własną notatkę i manifest pod nowymi nazwami. Współdzielone wejścia nie są zamrażane w magazynie.

## Polecenia

~~~text
resume ROOT MANIFEST
publish ROOT STORE MANIFEST EXPECTED
handoff ROOT STORE
handoff ROOT STORE VERSION
~~~

- `resume` porównuje pliki z pojedynczym manifestem. Nie rozstrzyga, który autor opublikował ostatni.
- `publish` jest jedyną operacją zapisującą w tej grupie. Przy pierwszej publikacji podaj `none`. Dla następnej użyj `version` otrzymanej przy odczycie, **sprzed** przygotowania zmian. Sprawdź `PUBLISHED`, zachowaj zwróconą wersję. Po konflikcie odczytaj nowe przekazanie i uzgodnij zmiany przed ponowną publikacją. Nie zastępuj automatycznie oczekiwanej wersji nową.
- `handoff` bez wersji odczytuje aktualny wskaźnik. Z pełnym identyfikatorem wersji odczytuje konkretny opublikowany zapis. `selection` opisuje pozycję w historii, `inputStatus` porównanie plików z dyskiem. Przy rozbieżności lub brakach zamiast `brief` otrzymasz listę różnic. `CURRENT` nie nadaje statusu akceptacji zadaniu.

| Kod wyjścia aplikacji | Wynik |
|---|---|
| 0 | PUBLISHED, CURRENT albo HISTORICAL przy zgodnych plikach |
| 1 | Uszkodzone dane lub archiwum, niedozwolona ścieżka albo błąd operacji |
| 2 | Błędne argumenty |
| 3 | STALE, MISSING, NO_POINTER lub NOT_PUBLISHED |
| 4 | CONFLICT, z oczekiwaną i zastaną wersją |

Odczyt i publikacja zwracają JSON na stdout. Przy błędach 1 i 2 diagnostyka trafia na stderr. Narzędzie uruchamiające proces może zmieniać niezerowe kody wyjścia. Testy odczytują je bezpośrednio.

## Magazyn i granice gwarancji

`current.json` zawiera `version`, `manifestSha256` i `previous` (dla pierwszego wpisu null). Wersja jest skrótem SHA-256 bajtów ASCII ciągu `SG04/1\n<manifestSha256>\n<previous lub none>\n`, gdzie \n oznacza LF. Pozwala rozróżnić kolejne publikacje tego samego manifestu. Archiwa `<version>.json` zawierają te same metadane oraz dokładne bajty manifestu i notatki w Base64. Chroń magazyn tak jak treść notatek. Nie ma podpisu ani szyfrowania.

Proces trzyma wyłączny uchwyt `writer.lock` od sprawdzenia poprzednika przez zapis aż do podmiany wskaźnika. Sam plik może pozostać po zamknięciu uchwytu. Zapis tymczasowy w tym samym katalogu, Flush(true), następnie zmiana nazwy. Archiwum powstaje bez nadpisywania. Wskaźnik jest podmieniany jako ostatni. Odczyt idzie po łańcuchu, nie wybiera najnowszego pliku z katalogu. Po przerwaniu mogą zostać nieopublikowane archiwa i pliki .tmp. Ponowienie tego samego zapisu sprawdza istniejące archiwum przed użyciem. Przy utracie wskaźnika w magazynie z wieloma wersjami odtwórz go z zaufanej kopii. Narzędzie nie zgaduje ostatniego zatwierdzenia.

Zakres to współpracujące procesy w lokalnym katalogu na Windows, stabilne ścieżki i budowa bez symbolu testowego HANDOFF_CRASH_TEST. Przerwanie procesu nie jest testem zaniku zasilania ani awarii dysku. Osoba kontrolująca magazyn może zastąpić cały łańcuch. Kontrole ścieżek nie zabezpieczają przed równoczesną wrogą podmianą katalogu. Atomowa jest publikacja wskaźnika, a nie odczyt zestawu plików wejściowych. Przy zmianach w trakcie pracy ponownie odczytaj przekazanie.

## Zakres wielu katalogów

Polecenie `snapshot ROOT SPEC` zwraca na stdout manifest v2. Nie publikuje go. [Rzeczywisty opis AL](../../docs/evidence/IT-0008C/handoff/interim.scope.json) obejmuje C#, testy Python, raporty i dokumentację. Krótszy przykład poniżej wymaga odpowiednich plików pod ROOT.

```json
{
  "schema": 1,
  "iteration": "IT-0008C",
  "task": "AL/task/R00-session",
  "note": "notes/resume.md",
  "include": ["docs/adr/GOV03.md"],
  "watch": [
    {"folder":"spikes/AL.CombinedCommitProbe","extensions":[".cs",".csproj",".py"],"recursive":true},
    {"folder":"spikes/AL.PtyProbe","extensions":[".cs",".csproj"]}
  ]
}
```

W opisie `schema` oznacza wersję formatu opisu. W manifeście 2 pole `spec` wskazuje opis, a `watch` powtarza zakres. Każdy watch wybiera rozszerzenia bez rozróżniania wielkości liter. Bez `recursive` (albo przy `false`) wybór obejmuje tylko bezpośrednie pliki; `recursive: true` włącza nowe podkatalogi. W obu trybach pomijane są katalogi `bin` i `obj` na każdym poziomie. Katalog watch musi istnieć i zawierać co najmniej jeden pasujący plik przy snapshot. Przy resume usunięty katalog zgłasza brak plików wejściowych, a nowy pasujący plik poza znanym zestawem daje `STALE` z różnicą `added`. Katalogi będące linkami/reparse points są odrzucane przed wejściem, również przy resume; pliki z wieloma twardymi linkami są odrzucane przez kontrolę otwarcia. Nie należy kierować watch na drzewa, których zawartość może być zmieniana równolegle z odczytem. Automatycznie uwzględniane są sam opis, START.MD i niepusta notatka UTF-8. `include` to lista dalszych jawnych ścieżek, może być pusta. Każdy plik ma należeć do dokładnie jednej grupy: jawnej albo watch. Overlap, brak dopasowań, zła ścieżka, niedozwolone pole lub niespójny manifest powodują błąd danych (kod 1). Pliki źródłowe v2 określa opis; domyślnego AL.PtyProbe nie ma.

Przykład w PowerShell 7 z bieżącego katalogu AL. Przed przygotowaniem sprawdź stan i zapamiętaj identyfikator z handoff. Należy zachować wynik zamiast zastępować oczekiwaną wersję po konflikcie.

```powershell
$before = rtk proxy dotnet $cli handoff . docs/handoffs
if ($LASTEXITCODE) { throw 'Najpierw uzgodnij stan przekazania' }
$expected = ($before | ConvertFrom-Json).version
$spec = 'docs/evidence/IT-0008C/handoff/interim.scope.json'
$candidate = "candidate-$([guid]::NewGuid()).json"
$lines = rtk proxy dotnet $cli snapshot . $spec
if ($LASTEXITCODE) { throw 'snapshot' }
$lines | Set-Content -LiteralPath $candidate -Encoding utf8NoBOM
rtk proxy dotnet $cli resume . $candidate
if ($LASTEXITCODE) { throw 'resume' }
```

Przykład sprawdza historyczny zakres. Do nowej publikacji użyj własnego aktualnego opisu i notatki. Przejrzyj listę inputs i watch pod kątem pominiętych zależności. Zapis wykonuje dopiero `rtk proxy dotnet $cli publish . docs/handoffs $candidate $expected`. Przy pierwszej publikacji bez wskaźnika argumentem oczekiwanej wersji jest none.

Kontrola resume, publish oraz handoff sprawdza zgodność skrótu opisu, wskazanych wejść i zgodność zakresu z manifestem, w tym flagi `recursive`. Zmiana flagi, rozszerzeń lub katalogu względem przypiętego opisu daje błąd danych. Rozszerzenia, których nie wybrano, i pliki pod `bin`/`obj` pozostają poza zakresem. Mechanizm nie potwierdza, że autor wybrał właściwy zakres ani nie tworzy atomowej migawki całego drzewa. Testy: `rtk proxy python -X utf8 tools/SoftwareGraph/verify_snapshot.py $cli -v` i `rtk proxy python -X utf8 tools/SoftwareGraph/verify_recursive.py $cli -v`.

## Przegląd przed zapisem

Dla kandydata z poprzedniego przykładu wykonaj odczyt przed publikacją. Preview nie tworzy magazynu ani pliku blokady. Zakres odniesienia to przypięty poprzednik. Podgląd nie rezerwuje wersji.

```powershell
$review = rtk proxy dotnet $cli preview . docs/handoffs $candidate $expected
if ($LASTEXITCODE) { throw 'preview' }
$preview = $review | ConvertFrom-Json
$preview.delta | ConvertTo-Json -Depth 6
```

Wynik zawiera przewidywaną wersję i skrót bajtów kandydata. Sprawdź zmianę zadania, reguł wyboru, ścieżek i liczbę niezmienionych wejść. Pole removedFromScope oznacza wycofanie pliku z zestawu dowodów. Nie przesądza o jego istnieniu na dysku. Zmiana nazwy daje usunięcie i dodanie. watchChanged sygnalizuje zmianę schematu lub wyboru katalogów i rozszerzeń, bez rozróżniania kolejności reguł.

Po przeglądzie dołącz skrót jako ostatni argument `rtk proxy dotnet $cli publish . docs/handoffs $candidate $expected $preview.manifestSha256`. Dodatkowy argument chroni przed podmianą pliku od chwili odczytu. Kod 4 i CANDIDATE_CHANGED oznaczają rozbieżność bajtów manifestu, CONFLICT oznacza inną bieżącą wersję. W obu sytuacjach powtórz przegląd. Zmiana samych wejść podlega ponownemu sprawdzeniu przy publikacji. [Przykładowy wynik](../../docs/evidence/IT-0008C/handoff/revision.preview.json).
