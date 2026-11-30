# Riset: IP platform Azure 168.63.129.16 (untuk pelindung SSRF)

Dipakai di: `app/services/jaringan_aman.py` (`_IP_DILARANG`).
Tanggal akses: 1 Des 2026. Status: **terverifikasi dari sumber primer.**

Sumber: Microsoft Learn, "What is IP address 168.63.129.16?",
https://learn.microsoft.com/en-us/azure/virtual-network/what-is-ip-address-168-63-129-16
(metadata halaman: ms.date 2025-07-25, updated_at 2026-03-12).

## Temuan

- 168.63.129.16 adalah IP publik virtual milik Microsoft untuk komunikasi VM dengan layanan platform Azure. Halaman menyatakan IP ini sama di semua region dan tidak berubah.
- Layanan di baliknya:
  - WireServer, yang dipakai VM Agent (port 80/tcp dan 32526/tcp);
  - DNS virtual Azure (53/udp dan 53/tcp);
  - sumber health probe Azure Load Balancer;
  - DHCP;
  - heartbeat Guest Agent.
- IP ini bisa dijangkau dari dalam VM. Komunikasi port 80 dan 32526 ke IP ini tidak tunduk pada NSG.

## Akibat untuk CekDulu

- Secara teknis IP ini "global" (`ipaddress.is_global` bernilai True), jadi cek IP privat biasa tidak menolaknya.
- Aplikasi berjalan di VM Azure, dan port 80 diizinkan oleh pelindung. Tanpa blokir eksplisit, tautan dari pengguna bisa membuat server mengirim request ke WireServer.
- Karena itu IP ini diblokir eksplisit, bersama 169.254.169.254 (Instance Metadata Service) yang sudah tercakup sebagai link-local.
- Ditemukan oleh `peninjau` saat meninjau pelindung SSRF (Fase 2).
