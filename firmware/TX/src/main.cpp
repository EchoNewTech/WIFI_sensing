#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>

const uint8_t RECEIVER_MAC[] = {0x3C, 0x84, 0x27, 0xC9, 0x67, 0x7C};
const uint8_t WIFI_CHANNEL = 13;

typedef struct __attribute__((packed)) {
    uint32_t packet_number;
    uint32_t timestamp_us;
    char payload[16];
} csi_data_t;

csi_data_t tx_data;
esp_now_peer_info_t peer_info;

uint32_t packet_counter = 0;
uint32_t queue_full = 0;

// Zmienne modyfikowane w przerwaniu
volatile uint32_t tx_ok = 0;
volatile uint32_t tx_fail = 0;
portMUX_TYPE mux = portMUX_INITIALIZER_UNLOCKED;

void OnDataSent(const uint8_t *mac_addr, esp_now_send_status_t status) {
    portENTER_CRITICAL_ISR(&mux);
    if (status == ESP_NOW_SEND_SUCCESS) {
        tx_ok++;
    } else {
        tx_fail++;
    }
    portEXIT_CRITICAL_ISR(&mux);
}

void txTask(void *pvParameters) {
    TickType_t lastWakeTime = xTaskGetTickCount();
    const TickType_t freq = 50 / portTICK_PERIOD_MS; // Częstotliwość wysyłania co 50ms; 20 Hz

    strcpy(tx_data.payload, "CSI_TX");

    for(;;) {
        tx_data.packet_number = packet_counter++;
        tx_data.timestamp_us = micros(); 

        esp_err_t res = esp_now_send(RECEIVER_MAC, (uint8_t *)&tx_data, sizeof(tx_data));
        if (res == ESP_ERR_ESPNOW_NO_MEM) {
            queue_full++;
        }

        // Wydruk statystyk co 1000 pakietów
        if (packet_counter % 1000 == 0) {
            uint32_t ok_snap, fail_snap;
            
            portENTER_CRITICAL(&mux);
            ok_snap = tx_ok;
            fail_snap = tx_fail;
            portEXIT_CRITICAL(&mux);

            Serial.printf("TX: %u | OK: %u | FAIL: %u | Q_FULL: %u\n", 
                          packet_counter, ok_snap, fail_snap, queue_full);
        }

        vTaskDelayUntil(&lastWakeTime, freq);
    }
}

void setup() {
    Serial.begin(115200);
    
    WiFi.mode(WIFI_STA);
    Serial.print("Nadajnik MAC: ");
    Serial.println(WiFi.macAddress());

    // Wyłączenie oszczędzania energii - krytyczne dla ciągłości CSI
    esp_wifi_set_ps(WIFI_PS_NONE);

    esp_wifi_set_promiscuous(true);
    esp_wifi_set_channel(WIFI_CHANNEL, WIFI_SECOND_CHAN_NONE);
    esp_wifi_set_promiscuous(false);

    if (esp_now_init() != ESP_OK) {
        Serial.println("Blad inicjalizacji ESP-NOW!");
        while (1) vTaskDelay(100);
    }

    // Blokada PHY rate na sztywno, żeby CSI było wiarygodne
    esp_wifi_config_espnow_rate(WIFI_IF_STA, WIFI_PHY_RATE_24M); 
    esp_now_register_send_cb(OnDataSent);

    memset(&peer_info, 0, sizeof(peer_info)); 
    memcpy(peer_info.peer_addr, RECEIVER_MAC, 6);
    peer_info.channel = WIFI_CHANNEL; 
    peer_info.encrypt = false;
    peer_info.ifidx = WIFI_IF_STA;
    
    if (esp_now_add_peer(&peer_info) != ESP_OK) {
        Serial.println("Blad parowania z odbiornikiem!");
        while (1) vTaskDelay(100);
    }
    
    xTaskCreatePinnedToCore(txTask, "txTask", 4096, NULL, 2, NULL, 1);
}

void loop() {
    vTaskDelay(NULL); 
}
