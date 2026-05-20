#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>

uint8_t broadcastAddress[] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};

// Rozszerzona struktura o timestamp. Zmieniłem rozmiar payloadu, 
// aby całość była zwarta w pamięci i szybciej się transmitowała.
typedef struct struct_message {
    uint32_t packet_number;
    uint32_t timestamp_us; // Znacznik czasu z dokładnością do mikrosekundy
    char payload[16];
} struct_message;

struct_message myData;
esp_now_peer_info_t peerInfo;
uint32_t packet_counter = 0;

TaskHandle_t TxTask;

// Zmienne ulotne (volatile), ponieważ modyfikuje je przerwanie/callback Wi-Fi
volatile uint32_t tx_success_count = 0;
volatile uint32_t tx_fail_count = 0;
uint32_t tx_queue_full_count = 0;

// Funkcja zwrotna (Callback) - wywoływana, gdy radio zakończy próbę wysyłki.
// UWAGA: W trybie Broadcast (0xFF...) status to zawsze SUCCESS, jeśli pakiet
// trafił w eter, bo nikt nie wysyła potwierdzenia odbioru (ACK).
void OnDataSent(const uint8_t *mac_addr, esp_now_send_status_t status) {
  if (status == ESP_NOW_SEND_SUCCESS) {
    tx_success_count++;
  } else {
    tx_fail_count++;
  }
}

void transmitTask(void * pvParameters) {
    TickType_t xLastWakeTime = xTaskGetTickCount();
    const TickType_t xFrequency = 10 / portTICK_PERIOD_MS; 

    for(;;) {
        myData.packet_number = packet_counter++;
        
        // Pobranie precyzyjnego czasu pracy układu tuż przed nadaniem
        myData.timestamp_us = micros(); 
        strcpy(myData.payload, "CSI_TX");

        esp_err_t result = esp_now_send(broadcastAddress, (uint8_t *) &myData, sizeof(myData));

        // Sprawdzamy, czy stos Wi-Fi nadąża z naszym tempem
        if (result == ESP_ERR_ESPNOW_NO_MEM) {
            // Wewnętrzna kolejka sprzętowa pełna. Zbyt duże obciążenie eteru 
            // lub zablokowany bufor na poziomie kontrolera Wi-Fi.
            tx_queue_full_count++;
        }

        // Wydruk kontrolny co równe 1000 wywołań (ok. 10 sekund przy 100 Hz).
        // Wypisywanie czegokolwiek w każdej iteracji pętli zrujnowałoby nam timing.
        if (packet_counter % 1000 == 0) {
            Serial.printf("Wygenerowano: %u | Wysłano w eter: %u | Odrzucono (MAC): %u | Duszność bufora: %u\n", 
                          packet_counter, tx_success_count, tx_fail_count, tx_queue_full_count);
        }

        vTaskDelayUntil(&xLastWakeTime, xFrequency);
    }
}

void setup() {
  Serial.begin(115200);
  
  WiFi.mode(WIFI_STA);
  Serial.print("MÓJ ADRES MAC TO: ");
  Serial.println(WiFi.macAddress());

  esp_wifi_set_ps(WIFI_PS_NONE);

  esp_wifi_set_promiscuous(true);
  esp_wifi_set_channel(13, WIFI_SECOND_CHAN_NONE);
  esp_wifi_set_promiscuous(false);

  if (esp_now_init() != ESP_OK) {
    Serial.println("Błąd inicjalizacji ESP-NOW");
    return;
  }

  esp_wifi_config_espnow_rate(WIFI_IF_STA, WIFI_PHY_RATE_24M); // Ustawienie stałej, niskiej prędkości transmisji dla lepszej stabilności i zasięgu

  // Rejestracja callbacka
  esp_now_register_send_cb(OnDataSent);

  memcpy(peerInfo.peer_addr, broadcastAddress, 6);
  peerInfo.channel = 13; // Ustawienie kanału, na którym będziemy nadawać
  peerInfo.encrypt = false;
  
  if (esp_now_add_peer(&peerInfo) != ESP_OK){
    Serial.println("Błąd rejestracji peera");
    return;
  }
  
  Serial.println("Nadajnik gotowy. Monitorowanie wydajności włączone.");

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
  vTaskDelete(NULL); 
}