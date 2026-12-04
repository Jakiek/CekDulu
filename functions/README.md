# Azure Functions CekDulu (Fase 7)

Python 3.12, model pemrograman v2. Tiga fungsi:

| Fungsi | Pemicu | Tugas |
|---|---|---|
| `event_ingest` | HTTP `POST /api/event` (kunci fungsi) | validasi ketat, lalu simpan satu dokumen ke Cosmos `events` |
| `agregasi_harian` | timer `0 */10 * * * *` | hitung ulang dokumen `statistik` hari ini dan kemarin (UTC) |
| `statistik_baca` | HTTP `GET /api/statistik` (kunci fungsi) | statistik 28 hari terakhir, terurut tanggal |

Logika ada di `logika.py` dan tidak memakai SDK Azure, jadi diuji dengan container palsu:
`pytest tests/functions` dari akar repo.

## Pengaturan aplikasi (environment)

| Nama | Isi |
|---|---|
| `COSMOS_ENDPOINT` | `https://<akun>.documents.azure.com:443/` |
| `COSMOS_KEY` | kunci akun Cosmos (rahasia; hanya di pengaturan aplikasi Function) |
| `COSMOS_DB` | nama database, bawaan `cekdulu` |

Cosmos: database `cekdulu`, container `events` dan `statistik`, keduanya dengan partition key
`/tanggal`. Dokumen `statistik` berid sama dengan tanggalnya (`YYYY-MM-DD`).

## Isi event

```json
{"jenis": "pesan", "tingkat": "bahaya", "label": "penipuan",
 "domain": "contoh.xyz", "ada_apk": true, "latensi_ms": 840}
```

- `jenis`: `pesan` | `qr`; `tingkat`: `aman` | `waspada` | `bahaya`;
- `label`: `normal` | `penipuan` | `promo` | `null`;
- `domain`: huruf kecil `[a-z0-9.-]`, paling panjang 253, wajib bertitik, atau `null`;
- `ada_apk`: boolean; `latensi_ms`: bilangan bulat 0..600000.

Semua enam field wajib ada, field lain ditolak (400), begitu juga body di atas 2 KB.
`id`, `tanggal` (UTC), dan `waktu` selalu dibuat server. Tidak ada teks pesan, URL, atau IP.

## Uji lokal

1. Pasang Azure Functions Core Tools dan emulator Cosmos DB (atau akun Cosmos sungguhan).
2. Buat `functions/local.settings.json` (sudah di-`.gitignore`):

   ```json
   {
     "IsEncrypted": false,
     "Values": {
       "FUNCTIONS_WORKER_RUNTIME": "python",
       "AzureWebJobsStorage": "UseDevelopmentStorage=true",
       "COSMOS_ENDPOINT": "https://localhost:8081/",
       "COSMOS_KEY": "<kunci emulator>",
       "COSMOS_DB": "cekdulu"
     }
   }
   ```

3. `cd functions && python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt && func start`
4. `curl -X POST http://localhost:7071/api/event -H 'Content-Type: application/json' -d '{...}'`

Aplikasi CekDulu tidak bisa memanggil `localhost:7071`: pelindung SSRF menolak IP loopback dan
port selain 80/443. Itu disengaja; uji aplikasi memakai klien palsu.
