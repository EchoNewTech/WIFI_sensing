#include <WiFi.h>
#include <esp_wifi.h>
#include <freertos/queue.h>

const uint8_t TARGET_MAC[] = {0x68, 0x09, 0x47, 0x5D, 0x0E, 0x0C};
const bool USE_MAC_FILTER = true;
const uint8_t WIFI_CHANNEL = 13;

#define MAX_CSI_LEN 384

typedef struct {
    uint32_t timestamp;
    int8_t rssi;
    uint16_t len;
    uint8_t mac[6];
    int8_t csi_data[MAX_CSI_LEN];
} csi_packet_t;

QueueHandle_t csi_queue;

void csi_callback(void *ctx, wifi_csi_info_t *data) {
    if (!data || !data->buf) return;

    if (USE_MAC_FILTER) {
        if (memcmp(data->mac, TARGET_MAC, 6) != 0) return;
    }

    csi_packet_t pkt;
    pkt.timestamp = micros();
    pkt.rssi = data->rx_ctrl.rssi;
    pkt.len = (data->len > MAX_CSI_LEN) ? MAX_CSI_LEN : data->len;
    
    memcpy(pkt.mac, data->mac, 6);
    memcpy(pkt.csi_data, data->buf, pkt.len);

    xQueueSend(csi_queue, &pkt, 0); 
}

// Zmodyfikowane zadanie: Używamy dużego bufora RAM zamiast "strzelania" pojedynczymi znakami
void serialPrintTask(void *pvParameters) {
    csi_packet_t pkt;
    char buffer[4096]; 
    
    for(;;) {
        if (xQueueReceive(csi_queue, &pkt, portMAX_DELAY)) {
            
            // Krok 1: Wrzucenie nagłówka do bufora
            int offset = snprintf(buffer, sizeof(buffer), "CSI,%u,%d,%02X:%02X:%02X:%02X:%02X:%02X,%u", 
                          pkt.timestamp, pkt.rssi,
                          pkt.mac[0], pkt.mac[1], pkt.mac[2], 
                          pkt.mac[3], pkt.mac[4], pkt.mac[5], 
                          pkt.len);
            
            // Krok 2: Doklejenie podnośnych do bufora w pętli (bardzo szybka operacja na RAMie)
            for (int i = 0; i < pkt.len; i++) {
                int added = snprintf(buffer + offset, sizeof(buffer) - offset, ",%d", pkt.csi_data[i]);
                if (added > 0 && added < sizeof(buffer) - offset) {
                    offset += added;
                } else {
                    break; // Przerwij, jeśli bufor się zapełnił
                }
            }

            // Dodanie znaku nowej linii
            if (offset < sizeof(buffer) - 1) {
                buffer[offset++] = '\n';
                buffer[offset] = '\0';
            }
            
            Serial.print(buffer);
        }
    }
}

void setup() {
    Serial.begin(921600);

    csi_queue = xQueueCreate(100, sizeof(csi_packet_t));
    xTaskCreatePinnedToCore(serialPrintTask, "csi_print", 8192, NULL, 1, NULL, 0);

    WiFi.mode(WIFI_STA);
    esp_wifi_set_ps(WIFI_PS_NONE); 

    esp_wifi_set_promiscuous(true);
    esp_wifi_set_channel(WIFI_CHANNEL, WIFI_SECOND_CHAN_NONE);

    wifi_csi_config_t csi_config = {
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
}

void loop() {
    vTaskDelay(portMAX_DELAY);
}