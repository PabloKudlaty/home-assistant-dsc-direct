# DSC Direct 2.5.0 — sterowanie z Home Assistant

Wydanie eksperymentalne. Nie instaluj jako jednego repozytorium. Zrób kopię obu wersji i konfiguracji. Nie usuwaj istniejących wpisów integracji ani aplikacji.

1. Do repozytorium aplikacji przenieś zawartość home-assistant-dsc-direct-addon (repository.yaml w głównym katalogu). Zaktualizuj aplikację. Zachowaj istniejące opcje, w tym bridge_key, hasło i nazwy. Ustaw numer sprawdzonej partycji arm_partition (1–8; 0 wyłącza panel), pin_length (4 lub 6) i na początku ha_arming: false. Zapisz i zrestartuj aplikację.
2. Do osobnego repozytorium Marketplace przenieś zawartość home-assistant-dsc-direct. W `manifest.json` sprawdź adresy documentation, issue_tracker i codeowners. Nie publikuj haseł ani pliku opcji. Jeśli używasz wydań, opublikuj wydanie 2.5.0. Pobierz aktualizację integracji i zrestartuj HA. Nie zmieniaj hosta ani klucza. Tylko aplikacja łączy się z EVL4.
3. W urządzeniu DSC Direct znajdź encję typu alarm_control_panel dla wybranej partycji. Jej rzeczywisty identyfikator zależy od HA. Dodaj ją do karty alarmu. Sprawdź zgodność stanów i usterki na fizycznej klawiaturze. Po zmianie partycji poprzednia encja może pozostać niedostępna. Starsza aplikacja 2.4.0 udostępnia tylko wcześniejsze czujniki.
4. Aby włączyć sterowanie, ustaw w aplikacji `ha_arming: true` i uruchom ją ponownie. Wymaga gotowości bez wymuszenia. HA pokazuje przycisk „Poza domem” — w tym wydaniu wykonuje standardowe uzbrojenie kodem DSC (033), NIE wymusza trybu. Centrala może ustawić czuwanie domowe. Nie traktuj naciśnięcia przycisku ani czasu na wyjście jako potwierdzenia. Zweryfikuj końcowy tryb na klawiaturze oraz w encji (raport 652). Nie używaj akcji do automatyzacji wymagających pewnego trybu Away. Rozbrajanie wymaga osobnego włączenia. Brak kontaktu oznacza niedostępność, nie rozbrojenie. Stan nieznany nie jest potwierdzeniem bezpieczeństwa.

## Rozbrojenie w natywnej karcie HA
Po aktualizacji obu części ustaw `ha_disarming: true` w opcjach aplikacji i uruchom ją ponownie. Domyślnie false. Opcja niezależna od ha_arming. Ustaw właściwą partycję arm_partition i długość pin_length (4 lub 6). Nie zapisuj PIN-u w konfiguracji. Klawiatura HTML nadal tylko uzbraja.

W encji alarmu wybierz Rozbrój i podaj zwykły autoryzowany kod użytkownika DSC. Dostępne w czuwaniu domowym, poza domem i w czasie na wejście. Przy wykrytym alarmie, nieznanym stanie, czasie na wyjście, utracie sesji lub błędzie skorzystaj z fizycznej klawiatury. Nie czekaj na rozstrzygnięcie podczas odliczania wejścia. Polecenie DSC 040 może również wyciszyć alarm, jeśli stan zmieni się w trakcie transmisji. Blokada w aplikacji nie gwarantuje wyeliminowania takiego zbiegu zdarzeń. Nie używaj do kasowania alarmów.

Wysłanie nie oznacza rozbrojenia. Zweryfikuj stan na centrali. Brak automatycznych powtórek; po próbie rozbrojenia kolejne są blokowane przez 60 s w bieżącym procesie. Atrybuty ready_to_disarm i disarm_blocked_reason pokazują dostępność. Nie ustawiaj kodu domyślnego w HA — może on zostać użyty bez ręcznego wpisania. Nie przyznawaj dostępu niezaufanym osobom, asystentom głosowym ani automatyzacjom. Sprawdź najpierw działanie przy fizycznej klawiaturze. Aby wrócić do poprzedniego zachowania, ustaw ha_disarming: false i zrestartuj aplikację.

## Prywatność i ograniczenia
Używaj HTTPS do HA, tylko zaufanych użytkowników i odizolowanej sieci. HA przetwarza kod jako dane akcji; nie zapisuj go jako kodu domyślnego encji, w automatyzacjach ani logach debug. Wewnętrzny mostek HTTP i TPI nie szyfrują transmisji. Nie wystawiaj portów. Klucz mostka po włączeniu opcji daje również dostęp do wysłania żądania z PIN-em. Nie udostępniaj go. W razie niepewności pozostaw ha_arming wyłączone. Wyłączenie ha_arming nie wyłącza ha_disarming ani klawiatury aplikacji. arm_partition: 0 wyłącza całe sterowanie. Nie zmienia to stanu alarmu. Przy pierwszej próbie miej dostęp do fizycznej klawiatury. W razie błędu nie powtarzaj bez sprawdzenia. Usterki ogólne nie zawsze blokują operację.

Atrybuty: ready_to_arm — gotowość do wysłania polecenia, blocked_reason — przyczyna blokady, last_request — komunikat ostatniej próby, trouble — zgłoszone problemy. Identyfikacja kont pozostaje w czujnikach i zdarzeniach 700/750. Testy: symulator, nie rzeczywisty HA ani centrala.


Konfiguracja pierwszego połączenia: adres wewnętrzny z dziennika aplikacji i jej klucz mostka.

## Diagnostyka integracji 2.5.0

Integracja sprawdza strukturę odpowiedzi mostka i zgodność wersji API. Dane encji zależnych od centrali stają się niedostępne, gdy raporty TPI przestaną być aktualne. Encje diagnostyczne pokazują wersje dodatku i API, ostatni raport, próg aktualności, czas i liczbę ponownych połączeń TPI, liczbę linii oraz wykryte luki i restarty. Czujniki binarne sygnalizują nieaktualne dane, błędy historii i luki historii zdarzeń. Home Assistant zgłasza problemy mostka w Ustawienia → System → Naprawy.

Host i klucz można zmienić w menu konfiguracji integracji przez opcję **Reconfigure**; wpis integracji i identyfikatory encji pozostają zachowane. Klucz mostka jest lokalnym sekretem: nie udostępniaj eksportu diagnostycznego ani kopii konfiguracji.

Testy lokalne kontraktu API: `uv run --python 3.13 --no-project python -B -m unittest discover -s tests -v`. Test importu platform (`tests/test_platforms.py`) wymaga zainstalowanego pakietu `homeassistant` i bez niego jest pomijany; CI instaluje go automatycznie. Pull requesty są dodatkowo sprawdzane przez Hassfest i walidator HACS.
