#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>

// PARAMETRY KONFIGURACYJNE SYSTEMU

// Adres MAC docelowego odbiornika (Unicast - wymusza sprzętowe potwierdzenie ACK)
const uint8_t TARGET_RECEIVER_MAC[] = {0x3C, 0x84, 0x27, 0xC9, 0x67, 0x7C};

//Kanał radiowy wybrany do eksperymentów (wymagana zgodność z odbiornikiem)
const uint8_t WIFI_CHANNEL = 13;

//Docelowa częstotliwość wysyłania ramek ESP-NOW (wyrażona w hercach)
const uint32_t TRANSMIT_FREQUENCY_HZ = 100;

// STRUKTURY DANYCH
typedef struct {
    uint32_t packet_number; // Unikalny numer sekwencyjny pakietu
    uint32_t timestamp_us; // Czas wygenerowania pakietu [us]
    char payload[16]; // Dodatkowy identyfikator tekstowy (opcjonalny)
} csi_payload_t;

csi_payload_t tx_data;
esp_now_peer_info_t peer_info;
uint32_t global_packet_counter = 0;

TaskHandle_t xTransmitTaskHandle;

// ZMIENNE GLOBALNE I ZASOBY SYNCHRONIZACYJNE (Sekcje krytyczne)
volatile uint32_t stat_tx_success = 0;
volatile uint32_t stat_tx_fail = 0;
uint32_t stat_tx_queue_full = 0;

portMUX_TYPE isr_mutex = portMUX_INITIALIZER_UNLOCKED;

// FUNKCJE ZWROTNE (CALLBACK) I ZADANIA SYSTEMOWE (TASKS)
// nWywołanie zwrotne (Callback) obsługujące status sprzętowy wysłanej ramki.
void espnow_tx_callback(const uint8_t *mac_addr, esp_now_send_status_t status) {
    // Wejście w sekcję krytyczną dostosowaną do obsługi z poziomu przerwań (ISR)
    portENTER_CRITICAL_ISR(&isr_mutex);
    if (status == ESP_NOW_SEND_SUCCESS) {
        stat_tx_success++;
    } else {
        stat_tx_fail++; // Rejestracja utraty pakietu (brak sprzętowego ACK)
    }
    portEXIT_CRITICAL_ISR(&isr_mutex);
}

// Zadanie FreeRTOS realizujące deterministyczną wysyłkę ramek.
void vTransmitTask(void * pvParameters) {
    TickType_t xLastWakeTime = xTaskGetTickCount();
    const TickType_t xFrequency = (1000 / TRANSMIT_FREQUENCY_HZ) / portTICK_PERIOD_MS; 

    for(;;) {
        tx_data.packet_number = global_packet_counter++;
        tx_data.timestamp_us = micros(); 
        strcpy(tx_data.payload, "CSI_TX");

        // Zlecenie transmisji do sprzętowego kontrolera Wi-Fi
        esp_err_t result = esp_now_send(TARGET_RECEIVER_MAC, (uint8_t *)&tx_data, sizeof(tx_data));

        if (result == ESP_ERR_ESPNOW_NO_MEM) {
            stat_tx_queue_full++; // Rejestracja przepełnienia wewnętrznego bufora TX
        }

        // Cykliczne raportowanie statystyk (co 1000 wygenerowanych pakietów)
        if (global_packet_counter % 1000 == 0) {
            uint32_t current_success, current_fail;
            
            // Bezpieczny odczyt współdzielonych zmiennych (Sekcja krytyczna)
            portENTER_CRITICAL(&isr_mutex);
            current_success = stat_tx_success;
            current_fail = stat_tx_fail;
            portEXIT_CRITICAL(&isr_mutex);

            Serial.printf("[RAPORT] Wygenerowano: %u | Otrzymano ACK: %u | Brak ACK (Utrata): %u | Przepelnienie bufora TX: %u\n", 
                          global_packet_counter, current_success, current_fail, stat_tx_queue_full);
        }

        // Usypianie zadania do osiągnięcia dokładnego interwału czasowego (Jitter-free)
        vTaskDelayUntil(&xLastWakeTime, xFrequency);
    }
}

// INICJALIZACJA SYSTEMU (SETUP)
void setup() {
    Serial.begin(115200);
    delay(1000);
    
    WiFi.mode(WIFI_STA);
    Serial.printf("[INFO] Inicjalizacja węzła nadawczego.\n");
    Serial.printf("[INFO] Adres MAC urządzenia: %s\n", WiFi.macAddress().c_str());

    // Wyłączenie mechanizmów oszczędzania energii - krytyczne dla uzyskania stabilnego parametru czasu przelotu (Time-of-Flight) i redukcji Jitteru.
    esp_wifi_set_ps(WIFI_PS_NONE);

    // Konfiguracja warstwy fizycznej (Kanał operacyjny)
    esp_wifi_set_promiscuous(true);
    esp_wifi_set_channel(WIFI_CHANNEL, WIFI_SECOND_CHAN_NONE);
    esp_wifi_set_promiscuous(false);

    if (esp_now_init() != ESP_OK) {
        Serial.println("[ERROR] Blad inicjalizacji protokolu ESP-NOW. Zatrzymanie systemu.");
        while (1) { delay(1000); }
    }

    // Ustawienie stałej, stosunkowo niskiej prędkości transmisji (PHY Rate).
    // Zapobiega to automatycznemu skalowaniu prędkości przez układ, co mogłoby 
    // wprowadzać fałszywe zmiany w strukturze macierzy CSI.
    esp_wifi_config_espnow_rate(WIFI_IF_STA, WIFI_PHY_RATE_24M); 

    // Rejestracja sprzętowego przerwania dla zdarzeń TX (ACK/NACK)
    esp_now_register_send_cb(espnow_tx_callback);

    // Inicjalizacja i rejestracja węzła docelowego (Peer)
    memset(&peer_info, 0, sizeof(peer_info));
    memcpy(peer_info.peer_addr, TARGET_RECEIVER_MAC, 6);
    peer_info.channel = WIFI_CHANNEL; 
    peer_info.encrypt = false;
    
    if (esp_now_add_peer(&peer_info) != ESP_OK){
        Serial.println("[ERROR] Blad rejestracji urzadzenia docelowego.");
        while (1) { delay(1000); }
    }
    
    Serial.println("[INFO] Inicjalizacja zakonczona sukcesem. Uruchamianie transmisji.");

    // Alokacja zasobów i uruchomienie wątku nadawczego na odpowiednim rdzeniu (Core 1) w celu minimalizacji zakłóceń ze strony systemu operacyjnego i innych zadań.
    xTaskCreatePinnedToCore(
        vTransmitTask,
        "Task_Transmit",
        4096,
        NULL,
        2,
        &xTransmitTaskHandle,
        1
    );
}

void loop() {
    vTaskDelete(NULL); 
}