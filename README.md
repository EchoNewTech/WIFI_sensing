# 📡 WIFI_sensing: Analiza i detekcja na bazie ESP32 CSI

Projekt ten pozwala na zbieranie, wizualizację i zapisywanie danych Channel State Information (CSI) w czasie rzeczywistym przy użyciu mikrokontrolerów ESP32. Opiera się na wymianie pakietów ESP-NOW, co pozwala na bezinwazyjną detekcję ruchu, badanie środowiska propagacyjnego oraz potencjalną implementację uczenia maszynowego (Machine Learning) na falach radiowych.

## 🌟 Główne funkcje

* **Wysoka wydajność radiowa:** Zablokowany PHY Rate (24Mbps) i wyłączone oszczędzanie energii (WIFI_PS_NONE) dla maksymalnej spójności danych.
* **Ciągły strumień CSI:** Stabilne wysyłanie ramek ESP-NOW z częstotliwością 20 Hz.
* **Aplikacja GUI w czasie rzeczywistym (Python):** 
  * Wykres amplitudy podnośnych (Subcarriers).
  * Spektrogram / Waterfall pokazujący historię kanału.
  * Wykres wariancji do podstawowej detekcji ruchu.
* **Bezpieczny zapis:** Zautomatyzowany zapis surowych danych do plików `.csv` z precyzyjnymi stemplami czasowymi, gotowych do późniejszej analizy (np. w Pandas/Jupyter).

## 🛠 Wymagania sprzętowe

Aby system działał z optymalną wydajnością, zaprojektowano go pod konkretny podział zadań:

1. **Nadajnik (TX):** `ESP32-WROOM-32U` 
   * Użyto wersji z zewnętrzną anteną (złącze U.FL) w celu redukcji szumów i poprawy kierunkowości propagacji sygnału.
2. **Odbiornik (RX):** `ESP32-S3` (np. N8R2)
   * Potężniejszy układ z większą ilością pamięci RAM. Odpowiada za przechwytywanie ramek (tryb Promiscuous), parsowanie surowych danych macierzy CSI i szybki transfer przez port szeregowy (Baudrate: 921600).

## 📂 Struktura repozytorium

\`\`\`text
WIFI_sensing/
├── transmitter/           # Kod Arduino (C++) dla nadajnika ESP32-WROOM-32U
├── receiver/              # Kod Arduino (C++) dla odbiornika ESP32-S3
├── python_dashboard/      # Aplikacja PyQtGraph do wizualizacji i zapisu
│   ├── analize_csv.py     # Główny skrypt uruchomieniowy
│   └── requirements.txt   # Zależności Pythona
└── README.md
\`\`\`

## 🚀 Szybki start

### 1. Wgranie oprogramowania na ESP32 (Arduino IDE)
1. Wgraj kod z folderu `transmitter` na ESP32-WROOM-32U. **Uwaga:** Upewnij się, że antena U.FL jest podłączona przed podaniem zasilania!
2. Odczytaj z monitora szeregowego adres MAC nadajnika.
3. W kodzie `receiver` zmień wartość `TARGET_MAC` na odczytany adres.
4. Wgraj kod `receiver` na ESP32-S3 (Pamiętaj o ustawieniu USB CDC On Boot na Enabled/Disabled w zależności od używanego portu w środowisku Arduino).

### 2. Uruchomienie aplikacji Python
Do poprawnego działania skryptu analitycznego wymagany jest Python 3.8+.

\`\`\`bash
# Klonowanie repozytorium
git clone https://github.com/EchoNewTech/WIFI_sensing.git
cd WIFI_sensing/python_dashboard

# (Opcjonalnie) Tworzenie wirtualnego środowiska
python -m venv venv
source venv/bin/activate  # na systemie Windows użyj: venv\Scripts\activate

# Instalacja zależności
pip install -r requirements.txt

# Uruchomienie aplikacji
python analize_csv.py
\`\`\`
*Po uruchomieniu pojawi się okienko wyboru portu COM, do którego podłączony jest Odbiornik (ESP32-S3).*

## 📊 Format danych (Pliki CSV)
Dane zbierane przez system zapisywane są automatycznie w lokalnym folderze `recordings/` z następującą strukturą:

| Timestamp_us | RSSI | MAC | Subcarrier_0 | ... | Subcarrier_63 |
|--------------|------|-----|--------------|-----|---------------|
| 1698234...   | -45  | ... | 12.4         | ... | 8.2           |

## 🤝 Kontrybucja
Jeśli masz pomysł na ulepszenie – w tym dodanie skryptów filtrujących (np. filtry Butterwortha, PCA) lub modeli uczenia maszynowego rozpoznających konkretne gesty – stwórz Forka repozytorium i wyślij Pull Request!
