# Rezerwacje zadań AL · IT-0010

Na Windows wszyscy uczestnicy podają ten sam istniejący katalog roboczy ROOT, poza historią przekazań. Poniższe polecenia z katalogu AL tworzą nowy katalog tymczasowy i próbny wynik. Wymagają SDK .NET 10 i Pythona 3.11+ dla testu.

```powershell
$work = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
$root = Join-Path $work 'workspace'
New-Item -ItemType Directory -Path $root
New-Item -ItemType Directory -Path (Join-Path $root 'src'), (Join-Path $root 'docs/transport') -Force
rtk dotnet build tools/SoftwareGraph -c Release --artifacts-path $work
$dll = Join-Path $work 'bin/SoftwareGraph/release/SoftwareGraph.dll'
rtk dotnet $dll reservation $root AL/task/R00-transport
rtk dotnet $dll reserve $root AL/task/R00-transport worker-1 0 60 --writes src/Transport.cs docs/transport/result.md
Set-Content -LiteralPath (Join-Path $root 'run.log') -Value 'test'
rtk dotnet $dll complete $root AL/task/R00-transport worker-1 1 run.log
rtk proxy python -X utf8 tools/SoftwareGraph/verify_reservations.py $dll -v
```

| Operacja po ROOT i TASK | Działanie |
|---|---|
| `reservation` | Zwraca stan i rekord bez zapisu. Brak rekordu oznacza AVAILABLE i wersję oczekiwaną 0. |
| `reserve OWNER EXPECTED SECONDS [--writes PATH ...]` | Dla AVAILABLE lub EXPIRED z pasującą wersją przyznaje kolejną wersję na 1–86400 sekund. Opcjonalny zakres zapisu podlega kontroli kolizji z innymi zadaniami. Opcję podaj na końcu, po czasie; przełącznik bez ścieżki lub z niepoprawną listą kończy się kodem 1. |
| `complete OWNER VERSION EVIDENCE` | Oblicza SHA-256 pliku względem ROOT, ścieżka ze znakami `/`. Zapisuje skrót raz dla aktywnej pary właściciel i wersja. COMPLETED pozostaje końcowe po terminie. |

Kody wyjścia 0 dla sukcesu, 3 dla odmowy z polem `refusal`, 1 dla błędu wejścia lub I/O, 2 dla złej składni polecenia. Po przerwaniu klienta odczytać bieżący stan. TASK ma postać `AL/task/ID`. ID (do 128 znaków) i OWNER (do 64) zaczynają się literą ASCII lub cyfrą. Dalej dopuszczalne są też kropka, podkreślenie i łącznik. Wielkość liter ma znaczenie. Nie ma sprawdzenia istnienia zadania w planie.

Pod `ROOT/.sg-reservations` jeden plik JSON na SHA-256 identyfikatora oraz wspólna blokada zapisów. Nie edytować i nie usuwać rekordów, grozi to ponownym użyciem wersji. Obowiązuje chwila decyzji pod blokadą po haszowaniu dowodu i odczycie rekordu. Przedział czasu jest lewostronnie domknięty. Atomowa podmiana i odpowiedź mogą nastąpić później. Odczyt bez blokady zwraca migawkę. Wymagane są współpracujące procesy, stabilny zegar UTC i kontrolowane lokalne pliki bez dowiązań. OWNER jest deklaracją klienta. Próba nie zapewnia autoryzacji wobec innego procesu z prawami do katalogu.

## Zakres zapisu

`--writes src/Example.cs docs/notes.md` deklaruje od 1 do 32 plików pod ROOT. Ścieżki mają do 256 znaków i używają `/` jako separatora. Składniki ścieżki używają liter ASCII, cyfr, kropki, myślnika, podkreślenia lub spacji. Reguły wykluczają nazwy urządzeń Windows, alternatywne nazwy, dowiązania, katalogi `bin`, `obj`, `.git` i magazyn rezerwacji. Podaj plik istniejący lub planowany plik w istniejącym katalogu. Brak rodzica, rodzic będący plikiem, istniejący cel będący katalogiem, cel będący linkiem lub alternatywna nazwa powodują błąd wejścia/I/O (kod 1), a rekord nie zostaje zapisany. Zapis rezerwacji nie tworzy ani nie otwiera do zapisu żadnego zadeklarowanego pliku.

Porównanie ścieżek ignoruje wielkość liter. Wspólny plik zadeklarowany przez inne aktywne zadanie powoduje odmowę `WRITE_CONFLICT` (kod 3) bez zapisu rekordu. Przy wygaśnięciu zakres zwalnia się w chwili `now >= expiresUtc`; rezerwacja `COMPLETED` także nie blokuje zakresu. Rezerwacja aktywna albo z błędem zegara blokuje go, również gdy jej początek jest w przyszłości. Przejęcie wygasłej rezerwacji wymaga bieżącej wersji i tworzy następną wersję; starej wersji nie można ukończyć. Rezerwacja zakończona pozostaje końcowa, także po terminie. Dla ochrony przed kolizjami każdy współpracujący autor deklaruje pliki przed edycją. Wywołania bez `--writes` i wcześniejsze rekordy nie uczestniczą w kontroli zakresów. Kontrola dotyczy ustalonej struktury katalogów i współpracujących klientów tego samego magazynu; nie rezerwuje katalogów ani wzorców i nie chroni przed klientem, który pomija deklaracje.

Testy rezerwacji na Windows: `rtk proxy python -X utf8 tools/SoftwareGraph/verify_reservations.py $dll -v`. Testy konfliktów deklarowanych ścieżek: `rtk proxy python -X utf8 tools/SoftwareGraph/verify_conflicts.py $dll -v`.

[Plan i wyniki bazowe](../../../docs/evidence/IT-0010/sg/results.md) · [Próby kolizji](../../../docs/evidence/IT-0010B/sg-conflicts/results.md)
