#include <WiFi.h>
#include <WiFiUdp.h>
#include <esp_wifi.h>
#include <freertos/queue.h>

// ============================================================================
// PARAMETRY EKSPERYMENTU
// ============================================================================
const uint8_t TARGET_MAC[] = {0x68, 0x09, 0x47, 0x5D, 0x0E, 0x0C}; 
const bool USE_MAC_FILTER = true; 
const uint8_t WIFI_CHANNEL = 13;  

// Konfiguracja własnej sieci Wi-Fi (Access Point)
const char* AP_SSID = "RADAR_CSI";
const char* AP_PASS = "12345678";
const int UDP_PORT = 8888; // Port, na którym komputer będzie nasłuchiwał

#define MAX_CSI_LEN 256 

typedef struct {
    uint32_t timestamp;
    int8_t rssi;
    uint16_t len;
    uint8_t mac[6];
    int8_t csi_data[MAX_CSI_LEN];
} csi_packet_t;

QueueHandle_t csi_queue;
WiFiUDP udp;

void csi_callback(void *ctx, wifi_csi_info_t *data) {
    if (data == NULL || data->buf == NULL) return;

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

    xQueueSend(csi_queue, &pkt, 0); 
}

// Zadanie wysyłające paczki UDP do komputera
void udpBroadcastTask(void *pvParameters) {
    csi_packet_t pkt;
    char payload[1024]; // Bufor na wiadomość tekstową (CSV)
    
    for(;;) {
        if (xQueueReceive(csi_queue, &pkt, portMAX_DELAY)) {
            
            // Formatowanie początku stringa CSV
            int pos = snprintf(payload, sizeof(payload), "CSI,%u,%d,%02X:%02X:%02X:%02X:%02X:%02X,%u", 
                               pkt.timestamp, pkt.rssi, 
                               pkt.mac[0], pkt.mac[1], pkt.mac[2], pkt.mac[3], pkt.mac[4], pkt.mac[5], 
                               pkt.len);
            
            // Doklejanie surowych danych zespolonych
            for (int i = 0; i < pkt.len; i++) {
                if (pos < sizeof(payload) - 5) { // Zabezpieczenie przed przepełnieniem
                    pos += snprintf(payload + pos, sizeof(payload) - pos, ",%d", pkt.csi_data[i]);
                }
            }
            
            // Wysyłanie paczki UDP w eter (adres Broadcast)
            // 255.255.255.255 oznacza "wyślij do wszystkich urządzeń podłączonych do mojej sieci"
            udp.beginPacket("255.255.255.255", UDP_PORT);
            udp.print(payload);
            udp.endPacket();
            
            // Zostawiamy też podgląd po kablu (do debugowania)
            Serial.println(payload);
        }
    }
}

void setup() {
    Serial.begin(921600);
    delay(2000); 
    Serial.println("# INFO: Rozruch systemu bezprzewodowego UDP...");

    // 1. Konfiguracja własnej sieci Wi-Fi (Access Point) na kanale nadajnika
    WiFi.mode(WIFI_AP);
    WiFi.softAP(AP_SSID, AP_PASS, WIFI_CHANNEL);
    Serial.print("# INFO: Siec utworzona. Połącz się z: ");
    Serial.println(AP_SSID);

    csi_queue = xQueueCreate(100, sizeof(csi_packet_t));
    xTaskCreatePinnedToCore(udpBroadcastTask, "UDP_Sender", 8192, NULL, 1, NULL, 0);

    // 2. Konfiguracja nasłuchu CSI (musi być po inicjalizacji Wi-Fi)
    esp_wifi_set_promiscuous(true);

    const wifi_csi_config_t csi_config = {
        .lltf_en = true,
        .htltf_en = true,
        .stbc_htltf2_en = true,
        .ltf_merge_en = true,
        .channel_filter_en = true, 
        .manu_scale = false,
        .shift = false
    };
    
    esp_wifi_set_csi_config(&csi_config);
    esp_wifi_set_csi_rx_cb(csi_callback, NULL);
    esp_wifi_set_csi(true);
    
    Serial.println("# INFO: System gotowy. Czekam na pakiety i wysyłam po UDP...");
}

void loop() {
    delay(5000);
}
