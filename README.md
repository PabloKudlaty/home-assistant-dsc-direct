# DSC Direct 3.2.0 — integracja Home Assistant

Integracja odczytuje stan centrali DSC i steruje nią przez lokalny mostek aplikacji **DSC Direct 3.2.0** (API mostka v2). Tylko aplikacja łączy się z EVL4. Starsza aplikacja (2.x, API v1) zostanie odrzucona jako niezgodna — zaktualizuj obie części razem.

## Instalacja i aktualizacja

1. Zaktualizuj aplikację DSC Direct do 3.2.0 i opisz w jej opcjach mieszkania (`partitions`) oraz — opcjonalnie — nazwy, typy i mieszkania linii (`zones`) i wyjścia PGM (`pgm_outputs`). Linie są wykrywane automatycznie. Funkcje sterowania włączasz w aplikacji: `ha_arming`, `ha_disarming`, `ha_keypad`, `ha_bypass`, `ha_chime`, `ha_pgm` (domyślnie wyłączone).
2. Zaktualizuj integrację (HACS lub kopia `custom_components/dsc_direct`) i zrestartuj Home Assistant. Host i klucz mostka pozostają bez zmian.
3. Pierwsza konfiguracja: host mostka z dolnej części panelu aplikacji i klucz mostka z jej opcji. Nie wpisuj PIN-u ani hasła EVL4.

Wymaga Home Assistant 2026.11 lub nowszego.

### Zmiany w 3.2.0

- Obsługa bypassu z kodem (opcja `bypass_code` w aplikacji): usługa `bypass_zone` ma pole `code`, a przełączniki bypassu wyjaśniają, gdzie podać kod.

### Zmiany w 3.1.0

- **Alarmy F/A/P:** aplikacja 3.1.0 poprawnie rozróżnia początek i koniec alarmu. Dotychczasowe encje pokazywały je odwrotnie, więc integracja je usuwa. Nowe encje o tych samych nazwach („Alarm pożarowy z klawiatury”, „Wezwanie pomocy”, „Alarm napadowy”) pojawią się po pierwszym takim alarmie. **Sprawdź automatyzacje, które ich używają**, zwłaszcza jeśli obchodziły odwrócony stan.
- **Karta klawiatury** wysyła klawisze przez WebSocket zamiast usługi, więc wpisywany kod nie trafia do bazy Home Assistant. Po błędzie reszta sekwencji jest odrzucana. Po aktualizacji odśwież przeglądarkę.
- **Uprawnienia:** usługa `dsc_direct.keypress` jest tylko dla administratorów. Karta, `bypass_zone` i `command_output` wymagają prawa sterowania encją alarmu danego mieszkania.
- Przeładowanie po zmianie mieszkań czeka na koniec alarmu i nie gubi zdarzeń.
- Odrzucony klucz mostka uruchamia ponowne uwierzytelnienie, a krótka przerwa w łączności nie tworzy wpisu w Naprawach.

## Co tworzy integracja

- Urządzenie **DSC Direct** (EVL4): połączenie, ostatnie zdarzenie, usterki ogólne i encje diagnostyczne.
- Osobne urządzenie dla **każdego opisanego mieszkania** (partycji), połączone z EVL4:
  - panel alarmu z trybami **poza domem**, **w domu**, **noc** (bez zwłoki wejścia) i **rozbrojeniem** kodem DSC;
  - czujki przypisanych linii (naruszenie, alarm, sabotaż, usterka) i stan partycji;
  - przełączniki **bypassu** dla każdej linii mieszkania (stan z raportu centrali);
  - przełącznik **gongu** (stan z raportów 663/664; do pierwszego raportu nieznany);
  - przyciski **wyjść PGM** opisanych w `pgm_outputs`.
- Linie bez przypisania do opisanego mieszkania zostają przy urządzeniu DSC Direct.
- Po zmianie mieszkań, przypisań linii, wyjść PGM lub włączonych funkcji integracja sama się przeładowuje i przenosi encje do właściwych urządzeń.

## Klawiatura DSC na dashboardzie

Integracja dostarcza kartę `custom:dsc-keypad-card`. Każde kliknięcie jest od razu wysyłane do centrali w kolejności naciśnięć, jak na klawiaturze fizycznej: cyfry, `*`, `#`, F1–F5, strzałki oraz F/A/P (przytrzymaj 2 s). Wymaga `ha_keypad: true` w aplikacji. Jeśli klawisz nie dotrze do centrali, karta odrzuca resztę sekwencji — naciśnij `#` i wpisz kod od nowa.

```yaml
type: custom:dsc-keypad-card
partition: 1
entity: alarm_control_panel.mieszkanie_1_alarm
```

`entity` jest opcjonalne — dodaje stan partycji, diody klawiatury (tylko P1) i blokuje klawisze, gdy klawiatura jest wyłączona lub dane są nieaktualne.

## Usługi

| Usługa | Pola | Działanie |
|---|---|---|
| `dsc_direct.keypress` | `partition` 1–8, `keys` (1–6 klawiszy) | Naciśnięcie klawiszy jak na klawiaturze fizycznej. Tylko administrator i automatyzacje; nie wysyłaj tędy kodów. |
| `dsc_direct.bypass_zone` | `zone` 1–64, `bypass`, `code` (opcjonalnie) | Bypass / przywrócenie linii w rozbrojonym mieszkaniu; kod tylko przy opcji `bypass_code`. |
| `dsc_direct.command_output` | `partition`, `output` 1–4, `code` (opcjonalnie) | Wyzwolenie wyjścia PGM; kod tylko, gdy centrala go wymaga. |

## Bezpieczeństwo

- Wysłanie polecenia nie oznacza wykonania — stan zawsze pochodzi z raportów centrali. Brak automatycznych powtórek.
- Klawiatura wymaga prawa sterowania encją alarmu mieszkania, które domyślnie ma każdy użytkownik poza grupą „tylko odczyt”. Kto je ma, obsługuje centralę jak klawiaturą fizyczną. Nie przyznawaj dostępu niezaufanym osobom, asystentom głosowym ani automatyzacjom.
- Nie ustawiaj kodu domyślnego encji alarmu i nie zapisuj kodów w automatyzacjach. Mostek HTTP i TPI w LAN nie szyfrują transmisji.
- **Home Assistant zapisuje w bazie dane wywołań usług.** Dotyczy to także kodu wpisanego w standardowej karcie alarmu (`alarm_control_panel.*`) i pola `code` w `command_output` oraz `bypass_zone`; integracja nie może temu zapobiec. Aby kody nie trafiały do bazy i kopii zapasowych, dodaj do `configuration.yaml`:

  ```yaml
  recorder:
    exclude:
      event_types:
        - call_service
  ```

  Wcześniej zapisane wpisy znikną po okresie `purge_keep_days` (domyślnie 10 dni), ale pozostaną w starszych kopiach zapasowych.
- Jeśli centrala wymaga kodu do bypassu, włącz `bypass_code` w aplikacji. Przełączniki HA nie mogą zapytać o kod i pokażą wtedy błąd — użyj panelu aplikacji albo karty klawiatury (`*1`, kod, numer linii, `#`).

## Diagnostyka

Integracja sprawdza strukturę odpowiedzi mostka i wersję API. Encje zależne od centrali stają się niedostępne, gdy raporty TPI są nieaktualne (30 s). Encje diagnostyczne pokazują wersje, ostatni raport, czas sesji i ponowne połączenia TPI, liczbę linii oraz luki i restarty. Problemy mostka trafiają do **Ustawienia → System → Naprawy**. Eksport diagnostyczny nie zawiera klucza, hosta ani historii alarmowej.

Host i klucz można zmienić przez **Reconfigure**; wpis integracji i identyfikatory encji pozostają zachowane.

## Testy

`uv run --python 3.14 --no-project --with homeassistant python -B -m unittest discover -s tests -v`. Bez pakietu `homeassistant` testy platform i integracji są pomijane. CI sprawdza najstarszą obsługiwaną i najnowszą wersję Home Assistant. Pull requesty są sprawdzane przez Hassfest i walidator HACS.
