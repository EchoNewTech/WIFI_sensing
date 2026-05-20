#include <WiFi.h>
#include <esp_wifi.h>
#include <freertos/queue.h>

// --- ROZWIĄZANIE PROBLEMU Z LINKEREM ---
extern "C" {
    esp_err_t esp_wifi_set_csi_config(const wifi_csi_config_t *config);
}
// ---------------------------------------

// BARDZO WAŻNE: Zmień na adres MAC Twojego nadajnika (ESP32-WROOM).
uint8_t transmitter_mac[] = {0x68, 0x09, 0x47, 0x5D, 0x0E, 0x0C}; 

// AKTYWOWANO FILTR MAC: 
bool use_mac_filter = true; // Ustaw na 'true', jeśli chcesz odbierać tylko pakiety od konkretnego nadajnika (zalecane dla testów)

// Maksymalny rozmiar bufora CSI. Dla kanału 20MHz to zazwyczaj 128 bajtów (64 podnośne * 2 bajty)
#define MAX_CSI_LEN 256 

// Struktura przechowująca pojedynczą "klatkę" CSI
typedef struct {
    uint32_t timestamp;
    int8_t rssi;
    uint16_t len;
    uint8_t mac[6];
    int8_t csi_data[MAX_CSI_LEN];
} csi_packet_t;

// Uchwyt do naszej kolejki FIFO
QueueHandle_t csi_queue;

// Funkcja zwrotna (Callback) - wywoływana za każdym razem, gdy radio przechwyci pakiet
void csi_callback(void *ctx, wifi_csi_info_t *data) {
    if (data == NULL || data->buf == NULL) return;

    // Odfiltrowanie szumu: wpuszczamy tylko pakiety od naszego nadajnika radaru
    if (use_mac_filter) {
        bool is_target = true;
        for (int i = 0; i < 6; i++) {
            if (data->mac[i] != transmitter_mac[i]) {
                is_target = false;
                break;
            }
        }
        if (!is_target) return;
    }

    wifi_pkt_rx_ctrl_t *rx_ctrl = &data->rx_ctrl;
    csi_packet_t pkt;

    // Pakowanie danych do struktury
    pkt.timestamp = micros(); // Znacznik czasu na S3
    pkt.rssi = rx_ctrl->rssi;
    
    // Zabezpieczenie przed przepełnieniem bufora
    pkt.len = (data->len > MAX_CSI_LEN) ? MAX_CSI_LEN : data->len;
    
    memcpy(pkt.mac, data->mac, 6);
    memcpy(pkt.csi_data, data->buf, pkt.len);

    // Wrzucenie danych do kolejki (bez blokowania)
    xQueueSend(csi_queue, &pkt, 0); 
}

// Zoptymalizowane zadanie wypisujące na złącze USB
void serialPrintTask(void *pvParameters) {
    csi_packet_t pkt;
    for(;;) {
        if (xQueueReceive(csi_queue, &pkt, portMAX_DELAY)) {
            
            // Formatowanie rozbite na proste, szybkie instrukcje print
            // Zmodyfikowany fragment serialPrintTask (wewnątrz if(xQueueReceive...))
            Serial.print("CSI,");
            Serial.print(pkt.timestamp);
            Serial.print(",");
            Serial.print(pkt.rssi);
            Serial.print(",");
            Serial.print(pkt.len);
            
            // --- DODANE TYMCZASOWO DO DEBUGOWANIA ---
            Serial.printf(",MAC:%02X:%02X:%02X:%02X:%02X:%02X", 
                  pkt.mac[0], pkt.mac[1], pkt.mac[2], 
                  pkt.mac[3], pkt.mac[4], pkt.mac[5]);
            // ----------------------------------------

            for (int i = 0; i < pkt.len; i++) {
                Serial.print(",");
                Serial.print(pkt.csi_data[i]);
            }
            Serial.println();
        }
    }
}

void setup() {
    Serial.begin(921600);
    
    // Zwykłe, proste opóźnienie, bez blokujących pętli
    delay(3000); 

    Serial.println("\n===============================");
    Serial.println("--- START SYSTEMU ODBIORNIKA ---");
    Serial.println("===============================\n");

    csi_queue = xQueueCreate(100, sizeof(csi_packet_t));
    xTaskCreatePinnedToCore(serialPrintTask, "SerialPrinter", 4096, NULL, 1, NULL, 0);

    WiFi.mode(WIFI_STA);
    esp_wifi_set_ps(WIFI_PS_NONE);

    esp_wifi_set_promiscuous(true);
    esp_wifi_set_channel(13, WIFI_SECOND_CHAN_NONE);
    // esp_wifi_set_promiscuous(false);

    wifi_csi_config_t csi_config;
    memset(&csi_config, 0, sizeof(csi_config));
    csi_config.lltf_en = true;
    csi_config.htltf_en = true;
    csi_config.stbc_htltf2_en = true;
    csi_config.ltf_merge_en = true;
    csi_config.channel_filter_en = true; // Odbieraj wszystkie kanały (niezalecane, ale do testów)
    csi_config.manu_scale = false;
    csi_config.shift = false;
    
    esp_err_t err = esp_wifi_set_csi_config(&csi_config);
    if (err != ESP_OK) {
        Serial.printf("Błąd konfiguracji CSI: %d\n", err);
    }
    
    esp_wifi_set_csi_rx_cb(csi_callback, NULL);
    esp_wifi_set_csi(true);
}

void loop() {
    // --- BICIE SERCA ---
    // Zamiast kasować pętlę, każemy jej co 2 sekundy pukać w port USB.
    Serial.println("UKŁAD ŻYJE: Czekam na pakiety CSI...");
    delay(2000);
}