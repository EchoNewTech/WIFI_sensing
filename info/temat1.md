**Wi-Fi Sensing – Wykrywanie obecności i ruchu osób przez ściany bez użycia kamer**



Wi-Fi sensing to innowacyjna technologia wykorzystująca istniejące sygnały Wi-Fi i Channel State Information (CSI) do wykrywania ruchu, obecności, a nawet funkcji życiowych (oddychania) w pomieszczeniach. Działa jak radar, analizując zakłócenia fal radiowych przez ludzi, bez użycia kamer, co zapewnia wysoką ochronę prywatności.



**Koncepcja projektu:**

Standardowe Wi-Fi nie tylko przesyła dane, ale jego fale odbijają się od wszystkiego w pokoju – w tym od ludzi. Kiedy człowiek się porusza (nawet gdy tylko oddycha), zmienia się „odbiór” sygnału Wi-Fi. Używając dwóch modułów ESP32, gdzie jeden wysyła sygnał drugi go odbiera i analizuje zaburzenia fali wywołane obecnością i ruchem osób w pomieszczeniu (również przez przeszkody stałe) w czasie rzeczywistym.



**Zakres badawczy pracy:**

1 - Analiza wpływu środowiska i przeszkód na stabilnosc sygnału

2 - Implementacja filtrów w celu usunięcia szumów tła i zakłóceń z danych CSI

3 - Badanie wpływu odległości/wysokości na czułość systemu - porównanie LOS (widocznosć bespośrednia) z Non-LOS (przez ściany)

4 - Rozpoznanie wzorców aktywnosci człowieka (siedzienie, chodzenie, upadek) - wykorzystanie technik statystycznych lub prostych modeli uczenia maszynowego do odróżnienia



Standard IEEE 802.11bf - nadchodzący standard Wi-Fi dedykowany właśnie „wyczuwaniu” otoczenia

Aspekt teleinformatyczny - przetwarzanie sygnałów i analiza statystyczna danych

System, który wykrywa, że ktoś wszedł do pokoju lub upadł (ważne w opiece nad starszymi), mimo że urządzenia „nie widzą” tej osoby (mogą być schowane za ścianą lub w obudowie).



Baza:

&#x20;- ESP32-CSI-Tool



* nadajnik (AP) - wysyła pakiety w stałych odstępach czasu
* odbiornik (station) - mierzy jak sygnał został zniekształcony przez otoczenie. wynik macierz liczb zespolonych H(f,t) reprezentująca amplitudę i fazę sygnału
* analiza - kiedy człowiek przecina tor fali, odróznienie drgań wywołanych przez człowieka od szumu tła



Co jest potrzebne:

* 2x ESP32-S3-DevKit z gniazdem na antenę zewnętrzną - ZESTAW Mikrokomputer DevKitC ESP-WROOM-32U CP2102 Antena 2.4G USB-C / 0252
* Dwie anteny 2.4/5 GHz: Aby sprawdzić różnice w propagacji fal.
* i dobre zasilanie do tego

Software:

* Python
* Biblioteki: numpy, pandas, matplotlib, scipy.signal

