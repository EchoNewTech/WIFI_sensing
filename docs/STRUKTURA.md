# Propozycja porządkowania repozytorium

## Problem obecnej struktury

W katalogu głównym leżą:

- `api.py` – **aktualna, docelowa aplikacja**
- `firmware/` – kod TX/RX
- `wifi_sensing_v1/` … `wifi_sensing_v4/` – kolejne iteracje
- `info/` – materiały opisowe
- `README.md` – dokumentacja mieszająca wszystkie wersje i branche

Efekt: nowy użytkownik nie wie, który plik uruchomić, a dokumentacja odwołuje się do `analize_rssi.py` / branchy, których w `main` już nie ma w tej formie.

---

## Zalecana struktura docelowa

```
WIFI_sensing/
├── README.md                 # jeden, aktualny opis (tylko api.py + firmware)
├── api.py                    # ← JEDYNY plik aplikacji do analizy/pracy
├── requirements.txt
├── firmware/
│   ├── TX/
│   └── RX/
├── data/                     # (gitignore) nagrania CSV
├── docs/
│   ├── API.md                # szczegółowa dokumentacja api.py
│   └── STRUKTURA.md          # ten plik
└── archive/                  # wszystko historyczne
    ├── wifi_sensing_v1/
    │   ├── analize_csv.py
    │   └── v1.md
    ├── wifi_sensing_v2/
    │   ├── python/
    │   ├── README.md
    │   └── README_EXTENDED.md
    ├── wifi_sensing_v3/
    │   ├── analize.py
    │   └── v3.md
    ├── wifi_sensing_v4/
    │   ├── analize_rssi.py
    │   ├── optimal.py
    │   └── v4.md
    └── info/
        └── temat1.md
```

---

## Co przenieść do `archive/`

| Źródło              | Cel w archive              | Komentarz                                      |
|---------------------|----------------------------|------------------------------------------------|
| `wifi_sensing_v1/`  | `archive/wifi_sensing_v1/` | Pierwsza prosta analiza CSV                    |
| `wifi_sensing_v2/`  | `archive/wifi_sensing_v2/` | Wariant z profilem empty + ML                  |
| `wifi_sensing_v3/`  | `archive/wifi_sensing_v3/` | CSI Studio bez RSSI w UI                       |
| `wifi_sensing_v4/`  | `archive/wifi_sensing_v4/` | Poprzednik `api.py` (analize_rssi.py)          |
| `info/`             | `archive/info/`            | Opis tematu, literatura                        |

---

## Co zostaje w root

| Plik / folder   | Rola                                      |
|-----------------|-------------------------------------------|
| `api.py`        | Jedyna aplikacja do uruchamiania i analizy |
| `firmware/`     | Aktualny firmware TX/RX                    |
| `README.md`     | Aktualna dokumentacja startowa             |
| `requirements.txt` | Zależności Python                       |
| `docs/`         | Szczegółowa dokumentacja                   |

---

## Komendy migracji (przykład)

```bash
# z katalogu głównego repo
mkdir -p archive docs

mv wifi_sensing_v1 archive/
mv wifi_sensing_v2 archive/
mv wifi_sensing_v3 archive/
mv wifi_sensing_v4 archive/
mv info archive/

# opcjonalnie – skopiuj ulepszone dokumenty
# (po pobraniu wygenerowanych plików)
```

Po migracji zaktualizuj główny `README.md` tak, aby:

1. Opisywał wyłącznie `api.py` + firmware.
2. Wspominał o `archive/` jako o historii projektu.
3. Nie odwoływał się do branchy `WS_v1`…`WS_v4` jako do sposobu pracy (można je zostawić w historii Gita, ale nie w dokumentacji użytkowej).

---

## Relacja `api.py` ↔ v4

`api.py` jest ewolucją / konsolidacją `wifi_sensing_v4/analize_rssi.py` (CSI Studio z RSSI, `VARIANCE_WINDOW = 20`, menu, odtwarzacz, analiza offline).  

Do analizy kodu, poprawek i dalszego rozwoju używaj **wyłącznie `api.py`**.  
Pliki w `archive/` służą jako referencja historyczna i testy regresji, nie jako kod produkcyjny.
