#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>

// Adres MAC Odbiornika (Unicast - ESP32 będzie oczekiwać na sprzętowe potwierdzenie ACK)
uint8_t receiverAddress[] = {0x3C, 0x84, 0x27, 0xC9, 0x67, 0x7C};

// ============================================================================
// STRUKTURY DANYCH
// ============================================================================
typedef struct struct_message {
    uint32_t packet_number;
    uint32_t timestamp_us; 
    char payload[16];
} struct_message;

struct_message myData;
esp_now_peer_info_t peerInfo;
uint32_t packet_counter = 0;

TaskHandle_t TxTask;

// ============================================================================
// ZMIENNE GLOBALNE I SYNCHRONIZACJA (Sekcje krytyczne)
// ============================================================================
volatile uint32_t tx_success_count = 0;
volatile uint32_t tx_fail_count = 0;
uint32_t tx_queue_full_count = 0;

// Mutex sprzętowy chroniący zmienne przed jednoczesnym dostępem z przerwania i pętli głównej
portMUX_TYPE mux = portMUX_INITIALIZER_UNLOCKED;

// ============================================================================
// FUNKCJE ZWROTNE I ZADANIA
// ============================================================================

// Callback - wywoływany przez sprzęt po wysłaniu ramki (lub po niepowodzeniu)
void OnDataSent(const uint8_t *mac_addr, esp_now_send_status_t status) {
    // Wejście w sekcję krytyczną dla przerwań (bezpieczna modyfikacja)
    portENTER_CRITICAL_ISR(&mux);
    if (status == ESP_NOW_SEND_SUCCESS) {
        tx_success_count++;
    } else {
        tx_fail_count++; // Brak sprzętowego ACK od odbiornika
    }
    portEXIT_CRITICAL_ISR(&mux);
}

void transmitTask(void * pvParameters) {
    TickType_t xLastWakeTime = xTaskGetTickCount();
    const TickType_t xFrequency = 10 / portTICK_PERIOD_MS; // Równe 100 Hz

    for(;;) {
        myData.packet_number = packet_counter++;
        myData.timestamp_us = micros(); 
        strcpy(myData.payload, "CSI_TX");

        esp_err_t result = esp_now_send(receiverAddress, (uint8_t *) &myData, sizeof(myData));

        if (result == ESP_ERR_ESPNOW_NO_MEM) {
            tx_queue_full_count++;
        }

        // Wydruk kontrolny co 1000 wywołań
        if (packet_counter % 1000 == 0) {
            uint32_t current_success, current_fail;
            
            // Bezpieczny odczyt zmiennych ulotnych
            portENTER_CRITICAL(&mux);
            current_success = tx_success_count;
            current_fail = tx_fail_count;
            portEXIT_CRITICAL(&mux);

            Serial.printf("Wygenerowano: %u | Sukces (ACK): %u | Brak ACK: %u | Duszność bufora: %u\n", 
                          packet_counter, current_success, current_fail, tx_queue_full_count);
        }

        vTaskDelayUntil(&xLastWakeTime, xFrequency);
    }
}

// ============================================================================
// INICJALIZACJA SYSTEMU
// ============================================================================
void setup() {
    Serial.begin(115200);
    delay(1000);
    
    WiFi.mode(WIFI_STA);
    Serial.print("MÓJ ADRES MAC TO: ");
    Serial.println(WiFi.macAddress());

    // Wyłączenie oszczędzania energii - krytyczne dla stabilności opóźnień (Jitteru)
    esp_wifi_set_ps(WIFI_PS_NONE);

    // Ustawienie kanału 13
    esp_wifi_set_promiscuous(true);
    esp_wifi_set_channel(13, WIFI_SECOND_CHAN_NONE);
    esp_wifi_set_promiscuous(false);

    if (esp_now_init() != ESP_OK) {
        Serial.println("Błąd inicjalizacji ESP-NOW");
        return;
    }

    // Ustawienie stałej, niskiej prędkości transmisji dla lepszej stabilności i zasięgu CSI
    esp_wifi_config_espnow_rate(WIFI_IF_STA, WIFI_PHY_RATE_24M); 

    // Rejestracja callbacka
    esp_now_register_send_cb(OnDataSent);

    // Czyszczenie pamięci struktury przed jej konfiguracją (Dobra praktyka inżynierska)
    memset(&peerInfo, 0, sizeof(peerInfo));
    memcpy(peerInfo.peer_addr, receiverAddress, 6);
    peerInfo.channel = 13; 
    peerInfo.encrypt = false;
    
    if (esp_now_add_peer(&peerInfo) != ESP_OK){
        Serial.println("Błąd rejestracji peera");
        return;
    }
    
    Serial.println("Nadajnik gotowy. Monitorowanie wydajności włączone.");

    // Uruchomienie zadania nadawczego na odpowiednim rdzeniu
    xTaskCreatePinnedToCore(
        transmitTask,
        "TxTask",
        4096,
        NULL,
        2,
        &TxTask,
        1
    );
}

void loop() {
    // Pętla główna zostaje usunięta, system w pełni opiera się na FreeRTOS
    vTaskDelete(NULL); 
}