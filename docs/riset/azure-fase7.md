# Riset Azure Fase 7: Functions + Cosmos DB + Storage di japanwest

Tanggal akses semua sumber: 4 Des 2026. Peneliti tidak menjalankan perintah `az` (tidak ada akses shell); semua verifikasi dari halaman dokumentasi dan Azure Retail Prices API (API harga resmi Microsoft).

## Ringkasan untuk keputusan

1. **Paket Functions: Flex Consumption.** Dokumentasi resmi menyebutnya "recommended serverless hosting plan"; Linux Consumption berstatus legacy, tidak menerima fitur atau versi bahasa baru, pensiun 30 September 2028. Python 3.12 didukung di Flex.
2. **Flex Consumption di japanwest: terdaftar** di dokumentasi Az.Functions (diperbarui 1 Des 2026). Ada thread Q&A Feb 2025 yang menyebut belum tersedia, jadi data lama. Tetap jalankan `az functionapp list-flexconsumption-locations -o table` sebelum membuat (belum terverifikasi langsung di langganan lab; kebijakan langganan lab bisa membatasi).
3. **Hibah gratis Flex (on demand):** 100.000 GB-s dan 250.000 eksekusi per bulan (per langganan, hanya langganan berbayar). Harga setelahnya di japanwest: USD 0,000026 per GB-s dan USD 0,000004 per 10 eksekusi (= USD 0,40 per juta).
4. **Cosmos DB: rekomendasi serverless.** Free tier TIDAK bisa digabung dengan serverless. Serverless di japanwest: USD 0,285 per 1 juta RU. Free tier (1000 RU/s + 25 GB) hanya satu akun per langganan; di langganan lab bersama, slot itu mungkin sudah dipakai kelompok lain (cek dengan `az cosmosdb list`).
5. **Perkiraan biaya bulanan demo: di bawah USD 1** (hitungan di bagian 5; angka RU per operasi dan jumlah transaksi Storage adalah asumsi, bukan angka sumber).
6. **Deploy tanpa Core Tools:** `az functionapp deployment source config-zip --build-remote true` (dokumentasi Flex untuk Python menyatakan selalu minta remote build).
7. **Penulisan ke Cosmos:** gunakan SDK `azure-cosmos` atau output binding; lihat bagian 4 untuk catatan yang belum terverifikasi.

Hal yang masih terbuka bagi orchestrator/pemilik:
- Cek live daftar region Flex dan apakah langganan lab "berbayar" (hibah gratis hanya berlaku untuk langganan konsumsi berbayar; tipe langganan lab DTETI tidak diketahui).
- Cek apakah slot free tier Cosmos di langganan lab sudah terpakai (tidak perlu jika memilih serverless).

---

## 1. Azure Functions

### 1.1 Paket yang direkomendasikan

- Sumber: https://learn.microsoft.com/en-us/azure/azure-functions/flex-consumption-plan (halaman diperbarui 2026-11-17).
  - Kutipan: "Flex Consumption is the recommended serverless hosting plan for Azure Functions."
- Sumber: https://learn.microsoft.com/en-us/azure/azure-functions/consumption-plan (judul "Consumption plan hosting (legacy)", diperbarui 2026-11-10).
  - Kutipan: "retiring on 30 September 2028. The Linux Consumption plan isn't getting any new features"
  - Halaman yang sama: "Use the Flex Consumption plan for hosting new apps" (di functions-consumption-costs).
- Linux Consumption: legacy, pensiun **30 September 2028**, tanpa fitur atau versi bahasa baru. Apakah Python 3.12 masih bisa dipilih di Linux Consumption: [placeholder: tidak diverifikasi; tidak perlu karena Flex dipakai].

### 1.2 Flex Consumption di japanwest

- Sumber: https://learn.microsoft.com/en-us/powershell/module/az.functions/get-azfunctionappavailablelocation (Contoh 4, `-PlanType FlexConsumption`, halaman diperbarui 2026-12-01).
  - Daftar output memuat "Japan West" dan "Japan East" (juga tidak masuk daftar zone redundancy).
- Sumber yang bertentangan (lama): https://learn.microsoft.com/en-us/answers/questions/2180033/function-app-flex-consumption-plan-is-not-availabl (tanya-jawab 20 Feb 2025) menyatakan Flex belum tersedia di Japan East/West saat itu.
- Status: **terdaftar di dokumentasi terbaru; belum diverifikasi langsung di langganan.** Perintah cek yang didokumentasikan (https://learn.microsoft.com/en-us/azure/azure-functions/flex-consumption-how-to):
  ```
  az functionapp list-flexconsumption-locations --query "sort_by(@, &name)[].{Region:name}" -o table
  ```
- Kuota memori regional Flex: default 250 core; Free Trial/Azure for Students 15 core (flex-consumption-plan). Langganan lab bukan free trial, jadi default 250 core, tetapi tipe pastinya belum diketahui.

### 1.3 Versi Python

- Sumber: https://learn.microsoft.com/en-us/azure/azure-functions/flex-consumption-plan, bagian "Supported language stack versions".
  - Kutipan: "Python 3.10, Python 3.11, Python 3.12, Python 3.13, Python 3.14, Python 3.15"
- Python 3.12 didukung di Flex. Catatan: Python 3.13+ memakai paket `azure-functions-runtime` dan isolasi dependensi otomatis (https://learn.microsoft.com/en-us/azure/azure-functions/functions-reference-python); tidak berlaku untuk 3.12.

### 1.4 Hibah gratis dan harga (Flex, on demand)

- Sumber hibah: https://azure.microsoft.com/en-us/pricing/details/functions/ (angka hibah terbaca: 100.000 GB-s dan 250.000 eksekusi per bulan, "per langganan, lintas semua function app", hanya langganan konsumsi berbayar). Halaman menampilkan harga "$-" untuk pengambilan otomatis, jadi harga diambil dari API di bawah.
- Sumber harga: Azure Retail Prices API, region japanwest, USD (https://prices.azure.com/api/retail/prices?$filter=serviceName eq 'Functions' and armRegionName eq 'japanwest' and priceType eq 'Consumption'&currencyCode='USD').

| Meter (Flex Consumption, On Demand) | Harga (USD) | Satuan | tierMinimumUnits |
|---|---|---|---|
| On Demand Execution Time | 0,0 | 1 GB-detik | 0 |
| On Demand Execution Time | 0,000026 | 1 GB-detik | 100.000 |
| On Demand Total Executions | 0,0 | per 10 eksekusi | 0 |
| On Demand Total Executions | 0,000004 | per 10 eksekusi | 25.000 (= 250.000 eksekusi) |
| Always Ready Baseline | 0,000004 | 1 GB-detik | 0 (tanpa hibah) |

  - Konversi: 0,000004 per 10 eksekusi = USD 0,40 per juta; cocok dengan contoh di https://learn.microsoft.com/en-us/azure/azure-functions/functions-consumption-costs ("$0.000026 GB-s", "$0.40 per million executions").
  - Pembanding Consumption (legacy): 0,000016 per GB-s setelah 400.000 GB-s; 0,000002 per 10 eksekusi (USD 0,20 per juta) setelah 1 juta eksekusi.
- Penagihan: minimum 1.000 ms per eksekusi, lalu dibulatkan ke atas per 100 ms (flex-consumption-plan, bagian Billing). Ukuran instance: 512 MB, 2.048 MB (default yang disarankan), 4.096 MB.
- Kendala Flex yang relevan: satu app per paket; deployment slots tidak didukung; `WEBSITE_TIME_ZONE`/`TZ` tidak didukung; Blob trigger hanya via Event Grid (flex-consumption-plan, bagian Considerations).

### 1.5 Perintah membuat function app (Flex)

Sumber: https://learn.microsoft.com/en-us/azure/azure-functions/flex-consumption-how-to (diperbarui 2026-11-30). Contoh resmi memakai Python 3.11; 3.12 ada di tabel versi yang didukung.

```
# Storage account (syarat Functions), Standard_LRS
az storage account create --name <STORAGE_NAME> --location japanwest --resource-group <RESOURCE_GROUP> --sku Standard_LRS --allow-blob-public-access false

# Function app Flex Consumption
az functionapp create --resource-group <RESOURCE_GROUP> --name <APP_NAME> --storage-account <STORAGE_NAME> --flexconsumption-location japanwest --runtime python --runtime-version 3.12
```

- Flag untuk Flex adalah `--flexconsumption-location` (bukan `--consumption-plan-location`). Opsional: `--instance-memory 2048|512|4096`.
- Nama storage: 3 sampai 24 karakter, huruf kecil dan angka.
- Catatan proyek: RG bersama, jangan membuat/menghapus RG (peran Praktikan); lewati `az group create`. Resource berprefiks `reguler-kelompok-27-CD`, tag `proyek=cekdulu` (CLAUDE.md).
- Prasyarat dokumentasi hanya untuk integrasi VNet: provider `Microsoft.App` harus terdaftar; "The Azure portal and Azure CLI enforce registration at app creation time" (flex-consumption-plan, Considerations). Jika `az functionapp create` gagal karena provider, daftarkan `Microsoft.App` (butuh hak di langganan; belum diverifikasi apakah peran Praktikan boleh).

### 1.6 Deploy zip tanpa Core Tools, dan remote build

Sumber: https://learn.microsoft.com/en-us/azure/azure-functions/flex-consumption-how-to (bagian deploy, tab Python):

```
az functionapp deployment source config-zip --src <FILE_PATH> --name <APP_NAME> --resource-group <RESOURCE_GROUP> --build-remote true
```

- Kutipan: "always request a remote build" (untuk proyek Python) dan "Make sure to set `--build-remote true`".
- Zip berisi akar proyek (function_app.py, host.json, requirements.txt), bukan folder induknya. Remote build menginstal `requirements.txt` di Azure sehingga tidak ada masalah build dari Windows/macOS ke Linux.
- Di Flex, remote build diminta lewat parameter deploy, bukan app settings `ENABLE_ORYX_BUILD`/`SCM_DO_BUILD_DURING_DEPLOYMENT` (https://learn.microsoft.com/en-us/azure/azure-functions/functions-deployment-technologies, bagian Flex Consumption "Remote build"; tabel menandai ZIP deployment klasik "Not supported" untuk Flex dan "Flex Consumption package deployment" sebagai teknologinya, yang di CLI tetap diakses via `config-zip`).
- Paket disimpan di container blob deployment (default di akun `AzureWebJobsStorage`); API dasarnya disebut OneDeploy. `az functionapp deploy` untuk Flex: [placeholder: tidak diverifikasi pada sesi ini].
- Aplikasi berjalan dari paket read-only (jangan menulis ke `/home/site/wwwroot`; gunakan `/tmp`).
- Deployment menghentikan eksekusi yang berjalan (strategi recreate) kecuali rolling updates (preview) dikonfigurasi.

---

## 2. Cosmos DB for NoSQL

### 2.1 Free tier

- Sumber: https://learn.microsoft.com/en-us/azure/cosmos-db/free-tier (diperbarui 2026-04-27).
  - Kutipan: "you get the first 1000 RU/s and 25 GB of storage in the account for free"
  - Kutipan: "up to one free tier Azure Cosmos DB account per an Azure subscription"
  - Kutipan: "Free tier is currently not available for serverless accounts."
  - Harus dipilih saat pembuatan akun; tidak bisa diaktifkan setelahnya ("you can't set it after the account is created"). Jika akun free tier dihapus, slot bisa dipakai lagi. Jika opsi tidak tampil/ditolak, "another account in the subscription has already been enabled with free tier".
  - Konsumsi di atas batas ditagih harga normal; free tier berlaku untuk akun throughput provisioned/autoscale.
- Perintah cek akun free tier yang sudah ada: halaman menyebut "use the Azure CLI" tetapi potongan perintahnya tidak terambil. [placeholder: perintah persis dari halaman tidak terambil]. Alternatif yang masuk akal (tidak dikutip dari sumber): `az cosmosdb list --query "[?enableFreeTier].{name:name, rg:resourceGroup}" -o table`; properti ARM `enableFreeTier` dikonfirmasi di halaman free-tier.
- Perintah membuat (resmi, free-tier page):
  ```
  az cosmosdb create -n "Myaccount" -g "MyResourcegroup" --enable-free-tier true --default-consistency-level "Session"
  ```
  Referensi CLI menandai `--enable-free-tier` sebagai "Preview" di halaman https://learn.microsoft.com/en-us/cli/azure/cosmosdb.
- Meter free tier di japanwest terlihat di Retail API: "100 RU/s | Free Tier | 0.0" dan "Data Stored | Free Tier | 0.0".

### 2.2 Serverless

- Sumber: https://learn.microsoft.com/en-us/azure/cosmos-db/serverless (diperbarui 2026-04-27).
  - Kutipan: "charged only for the request units (RUs) that your database operations consume"
  - Cocok untuk: lalu lintas sporadis, "integrating with a serverless compute service, like Azure Functions".
  - Satu region saja: "A serverless account can run only in a single Azure region."
  - Tidak ada throughput yang dikonfigurasi pada kontainer; kontainer mulai dengan 5.000 RU/s.
- Penggabungan dengan free tier: **tidak bisa.** Sumber: free-tier page ("not available for serverless accounts"); portal (https://learn.microsoft.com/en-us/azure/cosmos-db/how-to-manage-database-account): opsi "Apply Free Tier Discount" tidak tersedia jika memilih Serverless. Halaman harga juga: "Free tier is not applicable to serverless."
- Perintah membuat akun serverless: nama kapabilitas `EnableServerless` terkonfirmasi sebagai flag `--capabilities EnableServerless` dari contoh resmi Azure-Samples (https://github.com/Azure-Samples/azure-cli-samples/blob/master/cosmosdb/sql/serverless.sh, tautan dari halaman Learn lama yang dialihkan). Bentuk lengkap (disusun dari parameter terdokumentasi di https://learn.microsoft.com/en-us/cli/azure/cosmosdb, belum dijalankan):
  ```
  az cosmosdb create -n <ACCOUNT> -g <RESOURCE_GROUP> --capabilities EnableServerless --locations regionName=japanwest failoverPriority=0 isZoneRedundant=False --default-consistency-level Session
  ```
- Harga serverless di japanwest (Retail API, USD): "1M RUs | Azure Cosmos DB serverless | 0.285 per 1M". Halaman harga azure.microsoft.com menampilkan "$-" untuk scraper, jadi angka ini dari API.
- Penyimpanan: meter "Data Stored | Azure Cosmos DB | RUs/RUm/mRUs | USD 0,2825 per GB/bulan" di japanwest. Meter penyimpanan khusus serverless tidak muncul terpisah di hasil API; asumsi bahwa serverless memakai tarif penyimpanan yang sama (USD 0,2825/GB/bulan) **belum terverifikasi** (halaman harga menyebut penyimpanan serverless ditagih per GB, tarif tidak terbaca).
- Contoh lama di dokumentasi billing menyebut USD 0,25 per juta RU (ilustrasi, bukan tarif japanwest); jangan dipakai.

### 2.3 Rekomendasi

Untuk demo kecil (<10.000 event/bulan): **serverless**. Alasan: biaya mendekati nol tanpa RU/s menganggur, tidak bergantung pada slot free tier yang satu per langganan (langganan lab dipakai bersama kelompok lain, jadi slot bisa sudah terpakai), cocok dengan Functions. Free tier juga USD 0 dan layak jika slot tersedia, tetapi akun harus dibuat dengan opsi itu sejak awal dan tidak bisa digabung dengan serverless. Keputusan akhir di orchestrator/pemilik.

---

## 3. Storage Account Standard LRS (japanwest)

Sumber: Azure Retail Prices API, serviceName `Storage`, armRegionName `japanwest`, skuName `Hot LRS`, productName `General Block Blob v2`, USD (https://prices.azure.com/api/retail/prices?$filter=serviceName eq 'Storage' and armRegionName eq 'japanwest' and skuName eq 'Hot LRS' and productName eq 'General Block Blob v2'&currencyCode='USD'). Halaman rujukan harga: https://azure.microsoft.com/en-us/pricing/details/storage/blobs/.

| Meter | Harga (USD) | Satuan |
|---|---|---|
| Hot LRS Data Stored (0 sampai 50 TB) | 0,02 | per GB/bulan |
| Hot LRS Write Operations | 0,05 | per 10.000 |
| Hot Read Operations | 0,004 | per 10.000 |
| All Other Operations | 0,004 | per 10.000 |
| LRS List and Create Container Operations | 0,05 | per 10.000 |

- Storage wajib untuk Functions: https://learn.microsoft.com/en-us/azure/azure-functions/functions-consumption-costs ("Each function app requires ... General Purpose Azure Storage account ... billed separately"). Di Flex, akun yang sama menyimpan paket deploy (flex-consumption-plan). Timer trigger memakai blob storage untuk koordinasi (functions-bindings-timer, bagian Connections).
- Harga meter file share (Azure Files) tidak diperlukan di Flex; tidak diambil.

---

## 4. Timer trigger dan penulisan ke Cosmos (Python v2)

### 4.1 NCRONTAB

Sumber: https://learn.microsoft.com/en-us/azure/azure-functions/functions-bindings-timer (diperbarui 2026-08-27).
- Format enam kolom: `{second} {minute} {hour} {day} {month} {day-of-week}`. Kutipan: "includes an additional sixth field at the beginning to use for time precision in seconds". Halaman juga menyebut lima kolom diterima.
- Contoh: `0 */5 * * * *` (tiap 5 menit), `0 0 * * * *` (tiap jam), `0 30 9 * * *` (09:30 setiap hari).
- Zona waktu default **UTC**. `WEBSITE_TIME_ZONE`/`TZ` tidak didukung di Linux Flex Consumption maupun Consumption (kutipan: "aren't currently supported when running on Linux in a Flex Consumption"). Jadi hitung jam WIB manual (UTC+7), misalnya 02:00 WIB = `0 0 19 * * *` UTC hari sebelumnya.
- `TimeSpan` hanya untuk App Service Plan, jadi pakai NCRONTAB.
- Contoh Python v2:
  ```python
  @app.timer_trigger(schedule="0 */5 * * * *", arg_name="mytimer", run_on_startup=False)
  def f(mytimer: func.TimerRequest) -> None: ...
  ```
  Referensi Python (https://learn.microsoft.com/en-us/azure/azure-functions/functions-reference-python) memakai alias `@app.schedule(schedule=..., arg_name=...)` di contoh lain; keduanya muncul di dokumentasi resmi.
- `run_on_startup` jangan `true` di produksi (peringatan dokumentasi). `use_monitor` default true untuk interval >= 1 menit. Bila skala keluar ke beberapa instance, hanya satu instance menjalankan timer.

### 4.2 Menulis ke Cosmos DB dari Python

Sumber: https://learn.microsoft.com/en-us/azure/azure-functions/functions-bindings-cosmosdb-v2-output (diperbarui 2026-06-06).
- Output binding ada di Python v2: `@app.cosmos_db_output(arg_name, database_name, container_name, create_if_not_exists, connection_string_setting)` dengan parameter `documents: func.Out[func.Document]`, lalu `documents.set(func.Document.from_json(...))`. Contoh di halaman memakai nama gaya extension 3.x (`collection_name`, `connection_string_setting`); dokumentasi menyebut untuk extension 4.x ganti `collection` menjadi `container` dan `connection_string_setting` menjadi `connection`. Nama argumen decorator Python pada extension 4.x yang persis: [placeholder: halaman tidak menampilkan contoh Python 4.x; cek versi paket `azure-functions` saat implementasi].
- `create_if_not_exists=True` dapat membuat kontainer dengan throughput berbayar di akun provisioned ("new containers are created with reserved throughput, which has cost implications"); di serverless, throughput tidak boleh diberikan saat membuat kontainer ("You can't pass any throughput when you create a serverless container or an error is returned"), jadi buat kontainer lewat `az cosmosdb sql container create` dan jangan mengandalkan `create_if_not_exists` bersama throughput.
- Binding menimpa dokumen jika `id` sudah ada ("it gets overwritten").
- Autentikasi: connection string (rahasia; simpan sebagai app setting) atau managed identity (identity-based connection didukung, kutipan halaman: "consider using a managed identity connection, when possible").
- SDK `azure-cosmos` langsung: [placeholder: dokumen resmi azure-cosmos untuk Python tidak diambil pada sesi ini; versi paket dan contoh upsert belum diverifikasi]. Pertimbangan rekayasa (bukan dari sumber): SDK memberi kontrol atas upsert, kueri, penanganan 429, dan mudah diuji dengan mock; binding lebih ringkas untuk insert sederhana. Halaman Python reference mencatat bahwa pustaka `azure-functions` "isn't a general-purpose SDK", dan "SDK type bindings" Python untuk Cosmos: [placeholder: tidak diverifikasi daftar tipe yang didukung].

---

## 5. Perkiraan biaya bulanan (demo, <10.000 event/bulan, japanwest)

Asumsi (BUKAN angka sumber; ubah sesuai kenyataan):
- 10.000 eksekusi HTTP/event per bulan, masing-masing sekitar 1 detik tertagih (minimum 1.000 ms), instance 2.048 MB (2 GB).
- 1 timer per jam: 720 eksekusi/bulan, masing-masing 5 detik, 2 GB.
- Cosmos: tiap event satu tulis dokumen sekitar 1 KB, anggap 10 RU per operasi (asumsi konservatif, belum diverifikasi dari halaman RU); 1.000 kueri dasbor per bulan, anggap 50 RU per kueri.
- Dokumen sekitar 2 KB x 10.000 = sekitar 20 MB (0,02 GB).
- Storage: 0,1 GB data, 100.000 operasi tulis dan 100.000 operasi baca per bulan dari host Functions (asumsi kasar).

Hitungan (harga japanwest dari Retail API, tanggal akses 4 Des 2026):

| Komponen | Hitungan | USD/bulan |
|---|---|---|
| Functions GB-s | (10.000 x 1 s x 2 GB) + (720 x 5 s x 2 GB) = 20.000 + 7.200 = 27.200 GB-s; hibah 100.000 GB-s | 0 |
| Functions eksekusi | 10.720 eksekusi; hibah 250.000 | 0 |
| Cosmos RU | (10.000 x 10) + (1.000 x 50) = 150.000 RU = 0,15 juta x 0,285 | 0,04 |
| Cosmos penyimpanan | 0,02 GB x 0,2825 (tarif asumsi, lihat 2.2) | 0,01 |
| Storage data | 0,1 GB x 0,02 | 0,002 |
| Storage tulis | 100.000 / 10.000 = 10 x 0,05 | 0,50 |
| Storage baca | 100.000 / 10.000 = 10 x 0,004 | 0,04 |
| **Total** | | **sekitar 0,59** |

Tanpa hibah (jika langganan lab tidak memenuhi syarat): GB-s 27.200 x 0,000026 = USD 0,71; eksekusi 10.720 / 10 x 0,000004 = USD 0,004. Total kira-kira USD 1,3 per bulan.

Tidak termasuk: Application Insights (ada hibah telemetri bulanan menurut functions-consumption-costs; angka tidak diambil), bandwidth keluar (https://azure.microsoft.com/pricing/details/bandwidth/), dan biaya VM/aplikasi web yang sudah ada. Skenario worst-case satu instance Flex 24 jam penuh (misalnya error loop) = 2 GB x 86.400 s = 172.800 GB-s per hari, setara USD 4,49 per hari tanpa hibah; batasi dengan `--maximum-instance-count`/pengaturan skala maksimum dan pantau.

## Sumber

- https://learn.microsoft.com/en-us/azure/azure-functions/flex-consumption-plan
- https://learn.microsoft.com/en-us/azure/azure-functions/consumption-plan
- https://learn.microsoft.com/en-us/azure/azure-functions/flex-consumption-how-to
- https://learn.microsoft.com/en-us/azure/azure-functions/functions-deployment-technologies
- https://learn.microsoft.com/en-us/azure/azure-functions/functions-consumption-costs
- https://learn.microsoft.com/en-us/azure/azure-functions/functions-bindings-timer
- https://learn.microsoft.com/en-us/azure/azure-functions/functions-bindings-cosmosdb-v2-output
- https://learn.microsoft.com/en-us/azure/azure-functions/functions-reference-python
- https://learn.microsoft.com/en-us/powershell/module/az.functions/get-azfunctionappavailablelocation
- https://learn.microsoft.com/en-us/answers/questions/2180033/function-app-flex-consumption-plan-is-not-availabl
- https://learn.microsoft.com/en-us/azure/cosmos-db/free-tier
- https://learn.microsoft.com/en-us/azure/cosmos-db/serverless
- https://learn.microsoft.com/en-us/azure/cosmos-db/how-to-manage-database-account
- https://learn.microsoft.com/en-us/cli/azure/cosmosdb
- https://github.com/Azure-Samples/azure-cli-samples/blob/master/cosmosdb/sql/serverless.sh
- https://azure.microsoft.com/en-us/pricing/details/functions/
- https://azure.microsoft.com/en-us/pricing/details/cosmos-db/serverless/
- https://azure.microsoft.com/en-us/pricing/details/storage/blobs/
- https://prices.azure.com/api/retail/prices (kueri japanwest: Functions, Azure Cosmos DB, Storage)
