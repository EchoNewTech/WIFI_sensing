import socket

UDP_IP = "0.0.0.0"  # Odbieraj ze wszystkich interfejsów (w tym z Wi-Fi)
UDP_PORT = 8888     # Ten sam port co w kodzie ESP32

# Konfiguracja gniazda UDP
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind((UDP_IP, UDP_PORT))

print(f"Czekam na dane z ESP32 na porcie {UDP_PORT}...")

try:
    while True:
        # Czekaj na pakiet UDP (bufor na max 2048 bajtów)
        data, addr = sock.recvfrom(2048)
        
        # Odkoduj bajty na tekst i wyświetl
        line = data.decode('utf-8')
        print(f"Odebrano z {addr}: {line[:50]}...") # Drukujemy tylko 50 pierwszych znaków by nie zaśmiecać konsoli

except KeyboardInterrupt:
    print("\nZakończono nasłuch.")
    sock.close()
