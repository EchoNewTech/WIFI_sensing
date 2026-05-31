#include <WiFi.h>
#include <esp_wifi.h>
#include <freertos/queue.h>

// PARAMETRY KONFIGURACYJNE EKSPERYMENTU (Konfiguracja Wi-Fi Sensing)
const uint8_t TARGET_MAC[] = {0x68, 0x09, 0x47, 0x5D, 0x0E, 0x0C}; 
const bool USE_MAC_FILTER = true; // True: odbiera tylko z TARGET_MAC, False: tryb promiscuous (wszystko)
const uint8_t WIFI_CHANNEL = 13;  // Wybrany kanał radiowy (nadajnik i odbiornik muszą pracować na tym samym)

// Zgodnie ze standardem IEEE 802.11n dla szerokości kanału 20 MHz, maksymalna liczba podnośnych to 64, a każda podnośna to liczba zespolona (część rzeczywista i urojona). Dlatego maksymalna długość danych CSI to 128 bajtów (64 podnośnych x 2 bajty). Dla bezpieczeństwa i kompatybilności z różnymi konfiguracjami Wi-Fi, ustawiamy bufor na 256 bajtów, co pozwala na ewentualne dodatkowe informacje lub różne tryby pracy (np. 40 MHz, gdzie liczba podnośnych może być większa). 
#define MAX_CSI_LEN 256 

// Rozmiar bufora znakowego dla pojedynczej linii CSV
#define UART_BUFFER_SIZE 2048 

// STRUKTURY DANYCH I KOLEJKI
typedef struct {
    uint32_t timestamp; // Czas w us od uruchomienia systemu
    int8_t rssi; // Siła sygnału (RSSI) w dBm
    uint16_t len; // Długość danych CSI (liczba podnośnych x 2)
    uint8_t mac[6]; // Adres MAC nadajnika
    int8_t csi_data[MAX_CSI_LEN]; // Dane CSI (zespolone, zakodowane jako pary bajtów: [Re, Im, Re, Im, ...])
} csi_packet_t;

QueueHandle_t csi_queue;

// FUNKCJE PRZERWAŃ I ZADAŃ SYSTEMOWYCH (FreeRTOS)
// Funkcja wywoływana sprzętowo po odebraniu ramki Wi-Fi zawierającej dane CSI
void csi_callback(void *ctx, wifi_csi_info_t *data) {
    if (data == NULL || data->buf == NULL) return;

    // Filtracja przestrzenna - odrzucanie szumu tła (innych urządzeń Wi-Fi)
    if (USE_MAC_FILTER) {
        bool is_target = true;
        for (int i = 0; i < 6; i++) {
            if (data->mac[i] != TARGET_MAC[i]) {
                is_target = false;
                break;
            }
        }
        if (!is_target) return;
    }

    csi_packet_t pkt;
    pkt.timestamp = micros();
    pkt.rssi = data->rx_ctrl.rssi;
    pkt.len = (data->len > MAX_CSI_LEN) ? MAX_CSI_LEN : data->len;
    
    memcpy(pkt.mac, data->mac, 6);
    memcpy(pkt.csi_data, data->buf, pkt.len);

    // Przekazanie do kolejki bez blokowania przerwania
    xQueueSend(csi_queue, &pkt, 0); 
}

// Zadanie asynchroniczne formujące dane w standardzie CSV
void serialPrintTask(void *pvParameters) {
    csi_packet_t pkt;
    
    // Alokacja dużego bufora na stercie, aby nie "wysadzić" stosu zadania
    char *out_buf = (char *)malloc(UART_BUFFER_SIZE);
    if (out_buf == NULL) {
        Serial.println("# ERROR: Brak pamięci RAM na bufor UART!");
        vTaskDelete(NULL); // Zakończenie zadania w przypadku błędu
    }

    for(;;) {
        if (xQueueReceive(csi_queue, &pkt, portMAX_DELAY)) {
            int offset = 0;
            
            // Format wyjściowy: Typ,Czas,RSSI,MAC,Długość
            offset += snprintf(out_buf + offset, UART_BUFFER_SIZE - offset, 
                               "CSI,%lu,%d,%02X:%02X:%02X:%02X:%02X:%02X,%u", 
                               pkt.timestamp, pkt.rssi, 
                               pkt.mac[0], pkt.mac[1], pkt.mac[2], 
                               pkt.mac[3], pkt.mac[4], pkt.mac[5], pkt.len);

            // Konwersja surowej macierzy podnośnych (część rzeczywista i urojona)
            for (int i = 0; i < pkt.len; i++) {
                if (UART_BUFFER_SIZE - offset < 8) {
                    break; // Zabezpieczenie przed przepełnieniem bufora
                }
                offset += snprintf(out_buf + offset, UART_BUFFER_SIZE - offset, ",%d", pkt.csi_data[i]);
            }
            
            // Pojedyncze, szybkie wysłanie całej linii przez UART
            Serial.println(out_buf); 
        }
    }
    
    free(out_buf); // Zwolnienie zasobów pamięciowych
}

void setup() {
    Serial.begin(921600);
    delay(2000); 

    // Inicjalizacja interfejsu radiowego w trybie stacji (STA)
    WiFi.mode(WIFI_STA);
    // Dezaktywacja mechanizmów oszczędzania energii w celu zapewnienia stabilności opóźnień (Jitter)
    esp_wifi_set_ps(WIFI_PS_NONE);

    Serial.println("# INFO: Inicjalizacja systemu akwizycji CSI.");
    Serial.printf("# INFO: Identyfikator MAC modulu: %s\n", WiFi.macAddress().c_str());
    Serial.printf("# INFO: Zdefiniowany kanal pracy: %d\n", WIFI_CHANNEL);

    // Rejestracja kolejki FIFO do przechowywania odebranych danych CSI (50 pakietów, każdy o rozmiarze csi_packet_t)
    csi_queue = xQueueCreate(50, sizeof(csi_packet_t));
    if (csi_queue == NULL) {
        Serial.println("# ERROR: Brak pamięci RAM na utworzenie kolejki CSI!");
        while (1) { delay(1000); } // Przejście w stan wstrzymania w przypadku błędu krytycznego
    }
    
    // Tworzenie asynchronicznego zadania do obsługi strumienia UART
    xTaskCreatePinnedToCore(serialPrintTask, "CSIDumper", 4096, NULL, 1, NULL, 0);

    // Wymuszenie trybu Promiscuous do podsłuchu warstwy fizycznej Wi-Fi i odbierania danych CSI
    esp_wifi_set_promiscuous(true);
    esp_wifi_set_channel(WIFI_CHANNEL, WIFI_SECOND_CHAN_NONE);

    // Definiowanie struktury parametrów ekstrakcji CSI
    const wifi_csi_config_t csi_config = {
        .lltf_en = true,
        .htltf_en = true,
        .stbc_htltf2_en = true,
        .ltf_merge_en = true,
        .channel_filter_en = true, 
        .manu_scale = false,
        .shift = false
    };
    
    esp_err_t err = esp_wifi_set_csi_config(&csi_config);
    if (err != ESP_OK) {
        Serial.printf("# ERROR: Niepowodzenie konfiguracji parametrow CSI. Kod bledu:: %d\n", err);
    }
    
    // Rejestracja przerwania systemowego i uruchomienie nasłuchu CSI
    esp_wifi_set_csi_rx_cb(csi_callback, NULL);
    esp_wifi_set_csi(true);
    
    Serial.println("# INFO: System gotowy. Rozpoczeto oczekiwanie na transmisje...");
}

void loop() {
    // Raportowanie stanu działania systemu
    // Znak '#' na początku pozwala skryptom w Pythonie ignorować te linie przy parsowaniu danych CSV.
    Serial.println("# STATUS: System aktywny. Modul oczekuje na pakiety.");
    delay(5000);
}