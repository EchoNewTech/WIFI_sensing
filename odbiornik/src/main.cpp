#include <WiFi.h>
#include <esp_wifi.h>
#include <freertos/queue.h>

// ============================================================================
// PARAMETRY EKSPERYMENTU (Konfiguracja Wi-Fi Sensing)
// ============================================================================
const uint8_t TARGET_MAC[] = {0x68, 0x09, 0x47, 0x5D, 0x0E, 0x0C}; 
const bool USE_MAC_FILTER = true; // True: odbiera tylko z TARGET_MAC, False: tryb promiscuous (wszystko)
const uint8_t WIFI_CHANNEL = 13;  // Kanał radiowy (nadajnik i odbiornik muszą pracować na tym samym)

// Zgodnie ze standardem 802.11n (20MHz), sprzęt zwraca 64 podnośne OFDM. 
// Każda podnośna to liczba zespolona (część rzeczywista i urojona -> 2 bajty).
#define MAX_CSI_LEN 256 

// ============================================================================
// STRUKTURY DANYCH I KOLEJKI
// ============================================================================
typedef struct {
    uint32_t timestamp;
    int8_t rssi;
    uint16_t len;
    uint8_t mac[6];
    int8_t csi_data[MAX_CSI_LEN];
} csi_packet_t;

QueueHandle_t csi_queue;

// ============================================================================
// FUNKCJE PRZERWAŃ I ZADAŃ (FreeRTOS)
// ============================================================================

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

    // Przekazanie do kolejki bez blokowania przerwania (zabezpieczenie Watchdoga)
    xQueueSend(csi_queue, &pkt, 0); 
}

// Zadanie asynchroniczne formujące dane w standardzie CSV (łatwe parsowanie w Pythonie/MATLABie)
void serialPrintTask(void *pvParameters) {
    csi_packet_t pkt;
    for(;;) {
        if (xQueueReceive(csi_queue, &pkt, portMAX_DELAY)) {
            
            // Format wyjściowy: Typ,Czas,RSSI,MAC,Długość,DaneCSI...
            Serial.print("CSI,");
            Serial.print(pkt.timestamp);
            Serial.print(",");
            Serial.print(pkt.rssi);
            Serial.printf(",%02X:%02X:%02X:%02X:%02X:%02X,", 
                  pkt.mac[0], pkt.mac[1], pkt.mac[2], pkt.mac[3], pkt.mac[4], pkt.mac[5]);
            Serial.print(pkt.len);
            
            // Zrzut surowych podnośnych zespolonych
            for (int i = 0; i < pkt.len; i++) {
                Serial.print(",");
                Serial.print(pkt.csi_data[i]);
            }
            Serial.println(); // Zakończenie rekordu
        }
    }
}

// ============================================================================
// INICJALIZACJA SYSTEMU
// ============================================================================
void setup() {
    Serial.begin(921600);
    delay(2000); 

    Serial.println("# INFO: Rozruch systemu analizy CSI...");
    Serial.printf("# INFO: Kanał Wi-Fi: %d\n", WIFI_CHANNEL);
    
    // Inicjalizacja kolejki (bufor na wypadek spowolnienia portu szeregowego)
    csi_queue = xQueueCreate(100, sizeof(csi_packet_t));
    xTaskCreatePinnedToCore(serialPrintTask, "CSIDumper", 4096, NULL, 1, NULL, 0);

    WiFi.mode(WIFI_STA);
    esp_wifi_set_ps(WIFI_PS_NONE); // Wyłączenie trybu oszczędzania energii dla max wydajności

    // Wymuszenie trybu Promiscuous (nasłuch)
    esp_wifi_set_promiscuous(true);
    esp_wifi_set_channel(WIFI_CHANNEL, WIFI_SECOND_CHAN_NONE);

    // Nowoczesna inicjalizacja struktury konfiguracji CSI (bez użycia przestarzałego memset)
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
        Serial.printf("# ERROR: Błąd konfiguracji CSI: %d\n", err);
    }
    
    // Rejestracja callbacka i uruchomienie sprzętowego zbierania danych
    esp_wifi_set_csi_rx_cb(csi_callback, NULL);
    esp_wifi_set_csi(true);
    
    Serial.println("# INFO: System gotowy. Czekam na pakiety...");
}

void loop() {
    // Znak '#' na początku pozwala skryptom w Pythonie ignorować te linie przy parsowaniu danych CSV.
    Serial.println("# STATUS: Układ aktywny, oczekiwanie na dane...");
    delay(5000);
}
