# Uji beban

Skrip `uji_beban.py` mengukur latensi (p50/p95/p99), throughput, dan efek pembatas laju.
Namanya tidak diawali `test_`, jadi `pytest` biasa tidak menjalankannya.

Skenario (berurutan):

- **a. Baseline**: `GET /healthz` dan `GET /` (`-n` permintaan, konkurensi `-c`).
- **c. Efek rate limit**: satu klien menembak `POST /cek` sampai 429; dicatat permintaan ke berapa
  dan nilai `Retry-After`.
- **b. Cek pesan**: `POST /cek` dengan 5 pesan tanpa tautan, konkurensi bertahap (`--tahap`,
  bawaan 1,5,10,20), `--durasi` detik per tahap. Skrip menunggu `--tunggu-reset` detik (65)
  sebelum skenario ini agar jendela pembatas kosong.

Batas keamanan: total maks 3000 permintaan (maks 300 per tahap b, `--maks-per-tahap`), maks 60 detik per tahap, konkurensi maks 50. Tidak ada
tautan di pesan, jadi server tidak mengakses situs pihak ketiga.

## Menjalankan

Dari virtualenv sementara (butuh Python 3.10+ dan `httpx`):

```bash
python -m venv /tmp/venv-beban && /tmp/venv-beban/bin/pip install httpx
/tmp/venv-beban/bin/python tests/beban/uji_beban.py --target http://localhost:8000 \
  --keluaran /tmp/beban-lokal.json
```

Atau dari container, ke aplikasi docker-compose di host:

```bash
docker run --rm -v "$PWD/tests/beban:/beban" python:3.12-slim sh -c \
  "pip install -q httpx && python /beban/uji_beban.py \
   --target http://host.docker.internal:8000 --keluaran /beban/hasil.json"
```

Ke VM Azure (dijalankan orchestrator, setelah pemilik setuju):

```bash
python tests/beban/uji_beban.py \
  --target https://reguler-kelompok-27-cd.japanwest.cloudapp.azure.com \
  --keluaran /tmp/beban-vm.json
```

Untuk mengukur kapasitas lokal tanpa pembatas, jalankan aplikasi dengan `RATE_LIMIT_AKTIF=0`.
Jangan matikan pembatas di VM. Jalankan skrip hanya sekali per menit: jika jendela pembatas
belum kosong, skenario c melaporkan 429 sejak permintaan pertama.

## Membaca hasil

- **req/s** adalah throughput yang dicapai klien; **p95** berarti 95% permintaan selesai lebih cepat
  dari angka itu. Kolom `p50_ms_200`/`p95_ms_200` hanya menghitung respons 200 (429 sangat cepat dan
  menurunkan persentil keseluruhan).
- Pembatas: `POST /cek` 10 per 60 detik per IP. Semua permintaan uji berasal dari satu IP, jadi
  pada skenario b hampir semua respons adalah 429. Itu bukti pembatas bekerja, **bukan** kapasitas
  maksimum. Di belakang Caddy tanpa `X-Forwarded-For` yang benar, semua klien terlihat satu IP.
- Latensi VM mencakup jaringan dari lokasi penguji ke japanwest, bukan hanya waktu server.
- Angka dilaporkan apa adanya; jangan dibulatkan ke angka target yang belum ditetapkan.
