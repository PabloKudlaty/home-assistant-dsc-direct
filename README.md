# DSC Direct 2.2.0 · integracja Home Assistant

Encje połączenia, partycji, operacji użytkowników, linii i zgłaszanych usterek. Źródłem jest aplikacja DSC Direct z osobnego repozytorium home-assistant-dsc-direct-addon. Tylko aplikacja otwiera sesję TCP z EVL4. Bez standardowej integracji Envisalink i MQTT. Wersja eksperymentalna.

<!-- ha-marketplace:exclude-start -->
## Dodanie repozytorium

Home Assistant 2026.11 lub nowszy: jako administrator wybierz Ustawienia → Marketplace → Dodaj z linku. Połącz GitHub, jeśli HA o to poprosi. Podaj adres główny tego publicznego repozytorium. W razie pytania wybierz Integracja. Otwórz DSC Direct i wybierz Zainstaluj. Nie instaluj osobnego HACS.
<!-- ha-marketplace:exclude-end -->

## Konfiguracja

Najpierw uruchom aplikację DSC Direct w Home Assistant OS. Odczytaj host mostka na dole panelu. W formularzu integracji wpisz ten host i identyczny klucz bridge_key jak w opcjach aplikacji. To nie jest adres EVL4 ani hasło alarmu. Jeśli formularz nie pojawi się od razu, sprawdź komunikaty o restarcie i wybierz Ustawienia → Urządzenia i usługi → Dodaj integrację → DSC Direct. Wspierana jest jedna instancja. Przy zmianie z instalacji ręcznej wykonaj kopię zapasową i nie twórz drugiego wpisu tej samej domeny.

## Obsługa panelu aplikacji

Otwórz interfejs aplikacji przez HA → Konfiguracja połączenia. Wpisz lokalny IPv4 EVL4, port TCP (zwykle 4025) i lokalne hasło EVL4. Nie używaj hasła chmury. Po restarcie dodatku lub utracie sesji połącz ręcznie. Demo nie wysyła testowych danych do HA. Wykorzystuj tylko zaufaną sieć i bezpieczny dostęp do HA: TPI i wewnętrzny mostek używają połączeń bez TLS. Klucz mostka jest przechowywany w HA i opcjach aplikacji. Chroń kopie zapasowe, eksport CSV i dostęp do historii. Każdy uprawniony do odczytu encji może zobaczyć przypisane nazwy. Możesz używać pseudonimów.

KONTROLA DZIAŁANIA
• Sprawdź urządzenie DSC Direct w HA. Po zestawieniu połączenia pojawiają się sensory partycji, ostatniego uzbrojenia i rozbrojenia oraz ostatniego zdarzenia. Usterki zasilania i inne raportowane awarie tworzą encje po otrzymaniu odpowiednich komunikatów. Nie jest to alarm_control_panel do sterowania.
• Przy rozbrojeniu sprawdź zwykły kontaktron drzwiowy, o ile nie jest linią całodobową. Po naruszeniu pojawią się sensory naruszenia, alarmu, sabotażu i usterki linii. Nie testuj przez wywoływanie alarmu. Stan nieznany oznacza brak raportu, nie brak usterki. Sam komunikat 610 (linia w normie) dla wcześniej niewidzianej linii nie tworzy encji, bo EVL4 może zgłaszać niewykorzystane wejścia. Numery wykrytych linii są zapamiętywane w danych aplikacji dla ostatniego adresu IP. Aby uwzględnić nieaktywne linie od razu, nazwij je w labels. Nie da się automatycznie ustalić kompletnej listy używanych wejść ani ich nazw.
• Przy normalnym uzbrojeniu i rozbrojeniu sprawdź w dzienniku raporty 700/750. Typowy format: numer partycji i czterocyfrowy numer użytkownika. Jeśli raport nie ma numeru, jest specjalny (701/751) lub wskazuje zero, panel nie przypisuje osoby. Same stany 652/655 nie dowodzą kto wykonał operację. Ostatnie operacje oznaczają ostatnie raporty użytkownika w sesji, niekoniecznie ostatnią zmianę stanu. Numer konta nie dowodzi tożsamości. Wspólny kod nie pozwala rozróżnić domowników. Nie wpisuj PIN-ów do aliases. Porównaj numery z klawiaturą i dokumentacją instalatora.
• W Narzędziach deweloperskich → Zdarzenia nasłuchuj dsc_direct_event. Pola: code (tekst), time, category, message, seq, session oraz zależnie od typu partition, zone, field, active, action (arm/disarm), actor, user_number (liczba lub null). Odczyt co 2 sekundy. Krótkie przejścia mogą nie zmienić stanu encji pomiędzy odczytami, dlatego do rejestracji operacji używaj zdarzeń. Pierwszy odczyt ustawia stan, nie odtwarza archiwum. Dziennik w pamięci przechowuje 500 ostatnich wpisów sesji, w tym początkowe stany. Możliwe luki po przerwie, restarcie lub przepełnieniu bufora. Nie jest to odczyt historycznej pamięci DSC. Historia stanów HA zależy od Recorder.
• Zdarzenia mają polskie opisy; nierozpoznane zawierają numer komunikatu bez surowych danych. Techniczne potwierdzenia 500 są pomijane. Pełne pokrycie zależy od centrali i firmware. Monitor pomocniczy, nie zastępuje alarmu ani stacji monitorowania. Testy symulacyjne nie zastępują próby z HA OS oraz konkretnym EVL4.

Dokumentacja: https://archive.org/download/manualzilla-id-5636227/5636227.pdf ; https://contributors.home-assistant.io/apps/guides/communication/ ; https://www.home-assistant.io/integrations/envisalink/ (ograniczenia wykrywania)
