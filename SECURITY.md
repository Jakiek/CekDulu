# Keamanan

CekDulu menerima pesan, tautan, dan gambar dari orang yang tidak dikenal, lalu mengakses tautan itu dari server. Karena itu laporan celah keamanan sangat diharapkan.

## Cara melapor

Jangan menulis detail celah keamanan di issue publik. Buka issue berjudul "Laporan keamanan" **tanpa detail teknis**, lalu pengembang akan menghubungi untuk menerima detailnya secara pribadi.

Sertakan langkah reproduksi, dampak yang diperkirakan, dan URL atau berkas uji yang aman. Jangan menguji dengan data pribadi orang lain, dan jangan membebani server Azure (rate limit `POST /cek`: 10 per menit per IP).

## Yang termasuk cakupan

- Melewati pelindung SSRF (`app/services/jaringan_aman.py`): membuat server mengakses alamat privat, loopback, link-local, atau metadata Azure (169.254.169.254, 168.63.129.16).
- Unggahan gambar yang membuat pembaca QR macet, kehabisan memori, atau mengeksekusi kode.
- Melewati login Admin, CSRF, atau rate limit; membaca hasil bersama (`/h/<token>`) tanpa token.
- Kebocoran teks pesan atau data pribadi (teks pesan tidak pernah disimpan; laporan disamarkan sebelum disimpan).
- Route demo APK (`/demo/*`) aktif tanpa `DEMO_MODE=1`, atau mengirim isi berkas.

## Di luar cakupan

- Putusan model yang keliru (salah tebak penipuan atau aman). Itu keterbatasan model dan dicatat di [docs/model.md](docs/model.md); silakan buka issue biasa.
- Serangan volumetrik (DDoS) terhadap VM.

Ringkasan pengamanan yang sudah ada: [docs/pengujian.md](docs/pengujian.md) bagian *security* dan [docs/arsitektur.md](docs/arsitektur.md).
