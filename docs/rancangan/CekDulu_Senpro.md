# CekDulu: Rancangan Teknis & Task List (Senior Project, proyek akhir)

> Versi 2, 30 Nov 2026. Fokus hanya pada **proyek akhir**: produk, repo GitHub, deploy Azure, dan demo. Worksheet praktikum tidak masuk rencana utama. Tugas lab kelompok yang *memakai* proyek ini dirangkum di **Lampiran A**, beserta bagian rancangan yang bisa dipakai ulang.
> Tambahan v2: **cek gambar QR**, **deteksi APK di rantai redirect**, dan **bagikan hasil ke keluarga**.
> Bagian bertanda **[placeholder: …]** belum bisa saya pastikan. Isi sendiri atau tanyakan ke asisten/dosen/departemen; jangan ditebak.
> Rujukan modul ditulis sebagai `Modul n hlm. x` (folder `senpro/`). Catatan baca lengkap ada di `analisis/senpro_modul_*.md` dan `analisis/centsible_analysis.md`.

---

## 0. Ringkasan

**CekDulu** adalah aplikasi web untuk memeriksa pesan (SMS/WA), tautan, dan **gambar QR** yang mencurigakan sebelum pengguna membalas, mengklik, memindai, atau mentransfer uang. Cara kerjanya:

- **AI:** model klasifikasi teks yang dilatih sendiri menilai pesan sebagai *normal / penipuan / promo* dan menunjukkan kata pemicunya.
- **Jaringan:** setiap tautan diperiksa secara nyata di level jaringan: DNS, rantai redirect, sertifikat TLS, umur domain, dan **apakah ujungnya mengunduh aplikasi Android (APK)**.
- **QR:** gambar QR dibaca di server. Jika isinya tautan, tautan itu masuk ke analisis yang sama. Jika isinya QRIS, nama merchant ditampilkan agar pengguna bisa mencocokkannya.
- **Bagikan:** hasil cek bisa dibagikan lewat tautan singkat yang aman, misalnya anak mengecek pesan lalu mengirim putusannya ke orang tua lewat WA.
- **Komunitas:** pengguna bisa melaporkan pesan. Laporan yang lolos moderasi menjadi data latih versi model berikutnya.
- **Cloud:** berjalan di Azure pada satu VM (batas langganan lab) di dalam VNet + NSG, dengan Docker Compose (Caddy, aplikasi, PostgreSQL). Load balancer dengan dua VM, jump host, Azure Function, dan Cosmos DB menjadi rencana pengembangan.

Syarat utama `Modul 1 hlm. 1` adalah produk memakai **jaringan komputer, komputasi awan, dan kecerdasan buatan**. Ketiganya dipakai sebagai bagian inti produk, bukan tempelan. Temanya (keamanan digital) berbeda dari Junpro (iklim).

### Acuan skala: isi GitHub Centsible (proyek Senpro kelompok lama)

| Aspek | Centsible | CekDulu v2 |
|---|---|---|
| Fitur | 17 FR, termasuk akun pengguna, PWA offline, suara | ±13 fitur (W1–W6, P1–P10); tanpa akun pengguna umum, offline, atau suara |
| AI | Prompting LLM + eval 99 kalimat; **tanpa model yang dilatih** | Model scikit-learn dilatih sendiri, metrik pada test set, siklus latih ulang |
| Cloud | 1 VM + Docker Compose + Caddy, Foundry; baru jalan di minggu terakhir | 1 VM (batas langganan lab) dalam VNet + NSG, Docker Compose + Caddy; multi-VM + LB, Function, Cosmos DB sebagai rencana |
| Jaringan | Caddy + TLS, NSG port 22/80/443 | + SSH tertutup (VM dikelola lewat Run Command), subnetting, DB hanya di jaringan internal, rate limit dengan IP asli, analisis tautan, pelindung SSRF |
| Test & CI | ±590 test, DB test, coverage gate | pytest unit/integrasi/keamanan, evaluasi model di CI, load test |
| Dokumentasi | Pages, ADR, arsitektur, panduan | Pages, README dengan panduan demo, diagram jaringan, metrik model |

Kesimpulan: **infra CekDulu lebih berat**, sedangkan **aplikasinya lebih ringan** daripada Centsible. Tiga tambahan v2 sengaja dipilih yang kecil dan memakai ulang analisis tautan. Pelajaran terpenting dari Centsible: Azure baru hidup di minggu terakhir, jadi di rencana ini deploy dilakukan lebih awal (Fase 4).

---

## 1. Masalah, pengguna, pesaing (bahan README, Pages, dan rubrik "Rumusan permasalahan 10%")

**Masalah (wajib nyata dan berbasis data, `Modul 1 hlm. 1`):**
- Indonesia Anti-Scam Centre (IASC) OJK menerima **411.055 laporan penipuan keuangan** dengan kerugian **Rp9 triliun** sejak 22 Nov 2024 sampai 23 Des 2025 ([Bisnis, Jan 2026](https://finansial.bisnis.com/read/20260112/90/1943681/iasc-ojk-terima-ratusan-ribu-laporan-penipuan-sektor-keuangan-kerugian-capai-rp9-triliun)).
- OJK mencatat sekitar 1.000 laporan masuk setiap hari ([Bisnis, Okt 2025](https://finansial.bisnis.com/read/20251031/563/1925042/ojk-1000-laporan-penipuan-keuangan-masuk-per-hari)).
- Dana yang berhasil diblokir jauh lebih kecil dari kerugiannya. Contoh: Rp386,5 miliar diblokir dari kerugian Rp7,8 triliun ([Bisnis, Nov 2025](https://finansial.bisnis.com/read/20251115/90/1929050/ojk-total-kerugian-akibat-penipuan-di-sektor-keuangan-tembus-rp78-triliun)). **Pencegahan sebelum transfer** jauh lebih efektif daripada pemulihan.
- Modus yang dijawab tambahan v2: **APK berkedok undangan/kurir/tagihan** dan **QR/QRIS palsu**. [placeholder: data resmi jumlah kasus modus APK dan QRIS palsu dari OJK/IASC/Komdigi/BI]
- [placeholder: data modus terbanyak dari rilis resmi IASC]

**Pengguna:**
- Utama: mahasiswa dan keluarganya. Orang tua sering menjadi sasaran, dan anak sering menjadi "tempat bertanya". Fitur Bagikan dirancang untuk alur ini.
- Sekunder: admin yang memoderasi laporan.

**Pesaing:**

| Pesaing | Kelebihan | Celah yang diisi CekDulu |
|---|---|---|
| cekrekening.id (Komdigi) | Basis data rekening yang dilaporkan, resmi | Hanya nomor rekening; tidak menganalisis isi pesan, tautan, atau QR |
| Whoscall (Gogolook) | Identifikasi penelepon, pemindaian SMS | Aplikasi mobile yang harus diinstal; tidak menjelaskan *kenapa* pesan dianggap penipuan |
| VirusTotal / Google Safe Browsing | Reputasi URL global | Bahasa Inggris, teknis, tidak memahami pesan berbahasa Indonesia; tidak membaca QRIS |
| Kredibel | Cek nomor telepon atau rekening dari laporan | Tidak menganalisis teks, tautan, atau QR |

[placeholder: verifikasi fitur dan status tiap pesaing saat menulis dokumen]

**Pembeda:** web tanpa instalasi, memahami pesan bahasa Indonesia, menggabungkan analisis teks, tautan, dan QR, **menjelaskan alasannya dalam bahasa awam**, dan hasilnya **mudah diteruskan ke keluarga**.

---

## 2. Ruang lingkup fitur (dipilah dari sudut pandang penguji)

Rubrik di `Modul 1 hlm. 2–3`:
- **Proses:** engineering design 5, kesesuaian luaran 5, dokumentasi proses 20 (Git, dokumentasi singkat produk, panduan demo), kuis 20.
- **Produk:** rumusan masalah 10, jaringan 20, cloud 20, AI 20, demo 5.
- Totalnya 125%; kesalahan ini ada di modul sendiri. [placeholder: konfirmasi bobot]
- Tambahan: "Aktivitas pada Github dan Github Project akan menjadi komponen penting untuk penilaian" (`Modul 2 hlm. 13`).

### A. Wajib

| # | Fitur | Rubrik |
|---|---|---|
| W1 | Cek pesan: label, tingkat keyakinan, kata pemicu, saran tindakan | AI 20 |
| W2 | Cek tautan: ekstrak URL, DNS, rantai redirect, TLS, umur domain, fitur URL, **deteksi unduhan APK (baru v2)**, skor | Jaringan 20 |
| W3 | Putusan gabungan (teks + tautan) dengan penjelasan bahasa awam | AI + jaringan |
| W4 | Lapor pesan (dengan persetujuan), moderasi Admin | Kesesuaian luaran |
| W5 | Deploy di Azure: VNet bersubnet, NSG, LB, jump host, VM | Cloud 20 + jaringan 20 |
| W6 | GitHub Actions CI (lint, test, evaluasi model, build image) | Dokumentasi Git (`Modul 2 hlm. 10`) |

### B. Nilai plus (berdampak, terlihat saat demo, bisa dijelaskan)

| # | Fitur | Kenapa layak |
|---|---|---|
| P1 | Halaman "Tentang Model": akurasi, F1, confusion matrix, versi model | Pertanyaan "akurasinya berapa?" hampir pasti muncul (AI 20) |
| P2 | Dashboard statistik: jumlah cek per label per minggu, domain yang paling sering dilaporkan, jumlah tautan APK | Memakai Azure Function dan Cosmos DB (`Modul 5 hlm. 5, 12`) |
| P3 | Siklus umpan balik: laporan yang disetujui masuk dataset, model dilatih ulang, versi baru diaktifkan | Menunjukkan pemahaman siklus hidup ML |
| P4 | Halaman edukasi modus penipuan, termasuk APK dan QRIS palsu | Manfaat sosial; mudah dipahami penguji |
| P5 | Docker + docker-compose | Dipakai untuk deploy; image di GHCR |
| P6 | Load test dan health check (1 VM; LB dua VM menjadi rencana pengembangan, lihat §3 Topologi) | Bukti kinerja dan ketahanan (`Modul 6`) |
| P7 | Deteksi indikasi promosi judi online pada tautan (kata kunci dan pola domain) | Isu trending; logikanya cukup berbasis aturan |
| P8 | Riwayat cek per browser (cookie sesi, tanpa akun) | Kenyamanan pengguna tanpa menyimpan identitas |
| **P9 (baru)** | **Cek gambar QR**: unggah foto/tangkapan QR → isi QR dibaca → tautan dianalisis (W2) atau data QRIS ditampilkan | Modus QR/QRIS palsu sedang ramai; memakai ulang W2; tanpa biaya cloud tambahan |
| **P10 (baru)** | **Bagikan ke keluarga**: tautan hasil yang bisa dibuka tanpa login, berlaku 7 hari, dengan tombol kirim ke WA | Sesuai alur pengguna sasaran; jadi bahan jawaban jaringan ("kenapa disimpan di DB, bukan di memori VM?") |

**Urutan prioritas jika waktu sempit:** P1 → P10 → P9 → P5 → P6 → P2 → P3 → P4 → P8 → P7.

### C. Sengaja tidak dikerjakan

- Aplikasi mobile atau ekstensi browser, dan integrasi langsung ke WhatsApp. Masing-masing menambah platform baru. Fitur Bagikan cukup memakai tautan `wa.me` biasa.
- Model deep learning (IndoBERT dan sejenisnya). Lebih berat, lebih mahal di VM kecil, dan lebih sulit dijelaskan. Kamu sendiri minta AI-nya sederhana.
- Penjelasan memakai LLM (Azure OpenAI). Ada biaya per token, bisa berhalusinasi, dan lebih sulit dipertanggungjawabkan daripada koefisien model.
- Kubernetes/AKS. Biayanya tinggi dan tidak dibutuhkan produk ini.
- Login pengguna umum. Cukup Admin, untuk menghindari penyimpanan data pribadi.
- **Dicatat sebagai pengembangan berikutnya:** OCR tangkapan layar pesan, bot Telegram, dan pengecekan isi file APK (analisis statis).

---

## 3. Arsitektur & stack

### Aplikasi

| Komponen | Pilihan | Alasan |
|---|---|---|
| Bahasa | Python 3.12 untuk backend dan ML | Satu bahasa dari model sampai API; scikit-learn dari `Modul 8` |
| Web | FastAPI + Jinja2 + HTMX + CSS ringan (mis. Pico.css) | Tanpa SPA atau build JS yang rumit; mudah dijelaskan |
| ML | scikit-learn (TF-IDF + Logistic Regression/LinearSVC/Multinomial NB), joblib | Level `Modul 8`; koefisiennya bisa dijelaskan |
| Analisis tautan | `dnspython`, `httpx` (redirect manual, timeout, streaming tanpa membaca isi), `ssl`/`socket`, RDAP | Konsep jaringan yang nyata |
| Baca QR (baru) | `opencv-python-headless` (`QRCodeDetector`), Pillow untuk validasi gambar | Cukup `pip install`, tanpa library sistem seperti zbar |
| Tes QR (baru) | `qrcode` (hanya di dependensi test) | Membuat gambar QR contoh untuk test |
| DB utama | PostgreSQL 17 (container di VM subnet data) + SQLAlchemy + Alembic | Gratis (hanya biaya VM); sama persis di lokal lewat docker-compose |
| Event dan statistik | Azure Function (Python 3.12, Flex Consumption) + Cosmos DB NoSQL (serverless; disetujui pemilik 4 Des 2026, rincian biaya di `docs/riset/azure-fase7.md`) | `Modul 5`: Function dan Cosmos DB |
| Reverse proxy | Caddy di tiap VM web | HTTPS otomatis jika ada domain; batas ukuran unggahan |
| Container | Docker, image disimpan di GitHub Container Registry (GHCR) | GHCR gratis; ACR Basic berbayar |
| Test | pytest, pytest-cov, respx (mock httpx), locust/autocannon | Unit, integrasi, keamanan, dan load test |
| CI | GitHub Actions | `Modul 2 hlm. 10` |

### Struktur repo

```
CekDulu/
├── app/            FastAPI: routes/, services/ (klasifikasi, analisis_url, apk, qr, qris, putusan, bersama), models/ (SQLAlchemy), templates/
├── ml/             notebooks/ (Colab), data/ (dataset + LISENSI), train.py, evaluate.py, model/ (joblib, metrics.json)
├── functions/      Azure Functions (event_ingest: HTTP; agregasi_harian: timer)
├── infra/          skrip Azure CLI atau Bicep, diagram jaringan, tabel IP dan NSG
├── tests/          unit, integrasi, keamanan (SSRF, unggahan), fixtures/ (gambar QR contoh)
├── docs/           GitHub Pages: index.md, arsitektur, FR, ERD, laporan pengujian
├── Dockerfile, docker-compose.yml, .github/workflows/ci.yml
```

### Topologi Azure (bahan jaringan 20 + cloud 20)

**Perubahan 3 Des 2026 (disetujui pemilik):** langganan lab hanya mengizinkan **1 VM** (info dari sesama mahasiswa, [placeholder: konfirmasi asprak]). Resource provider Azure Database for PostgreSQL juga belum terdaftar. Karena itu deploy diturunkan ke satu VM. Topologi multi-VM di bawah tetap menjadi **rencana pengembangan**, disajikan sebagai diagram saat presentasi.

**Yang di-deploy (1 VM):**

```
Internet
   │  HTTP/HTTPS ke IP publik VM (statis, DNS <label>.japanwest.cloudapp.azure.com)
   ▼
VNet <prefiks>-vnet 10.20.0.0/16
└── snet-app 10.20.1.0/24 ── NSG <prefiks>-nsg (juga di NIC)
    └── vm-cekdulu (Ubuntu LTS, Docker Compose)
        ├── caddy     :80/:443  reverse proxy, batas body, header X-Forwarded-For ditimpa
        ├── app       :8000     FastAPI + model (hanya di jaringan Docker internal)
        └── db        :5432     PostgreSQL 17 (hanya di jaringan Docker internal, volume persisten)
```

- Port yang terbuka ke Internet hanya 80/443 (Caddy). PostgreSQL dan uvicorn tidak dipublikasikan ke host, jadi tidak bisa dijangkau dari luar VM.
- **Pengelolaan VM tanpa port 22 (keputusan pemilik 4 Des 2026).** Deploy, pembuatan akun Admin, dan pemeriksaan log berjalan lewat Azure Run Command (`az vm run-command`), yang lewat Azure Resource Manager, bukan lewat jaringan ke VM. Akses dikendalikan oleh akun Azure (Entra ID + RBAC langganan lab), bukan oleh IP, jadi pemilik dan asprak bisa mengelola VM dari jaringan mana pun, dan setiap perintah tercatat di Activity Log. Aturan SSH tidak ada secara bawaan; untuk debug interaktif, `infra/15_ssh.sh buka` membuka 22 sementara hanya untuk IP pemanggil/32 (kunci SSH, tanpa password) dan `infra/15_ssh.sh tutup` menghapusnya.
- uvicorn berjalan dengan `--proxy-headers --forwarded-allow-ips=<IP Caddy di jaringan Docker>`, supaya rate limit membaca IP klien yang asli.

**NSG:**

| NSG | Izinkan | Tolak |
|---|---|---|
| `reguler-kelompok-27-CD-nsg` (dipasang di subnet dan NIC) | 80/443 dari Internet; 22 hanya sementara dari IP pemanggil/32 lewat `infra/15_ssh.sh buka` (bawaan: tidak ada) | Semua lainnya (aturan bawaan DenyAllInbound) |

**Rencana pengembangan (multi-VM, belum di-deploy):**

```
Internet → [Load Balancer Standard, probe /healthz]
VNet cekdulu-vnet 10.20.0.0/16
├── snet-web   10.20.1.0/24  → vm-web-1, vm-web-2 (Caddy + FastAPI + model)
├── snet-data  10.20.2.0/24  → vm-data (PostgreSQL), tanpa IP publik
├── snet-mgmt  10.20.3.0/24  → vm-jump, satu-satunya pintu SSH
└── (keluar)   Azure Function → Cosmos DB
```

Kode aplikasi sudah siap untuk multi-VM:
- semua status (hasil bersama, sesi Admin, versi model aktif) ada di PostgreSQL, bukan di memori VM;
- migrasi, pendaftaran model, dan aktivasi versi memakai *advisory lock*;
- versi model aktif diikuti setiap VM dalam 15 detik.

Jadi pindah ke multi-VM hanya mengubah infrastruktur, bukan kode.

**Rencana IP dan subnetting:** tabel seperti latihan VLSM di `Modul 3` (alamat jaringan, broadcast, rentang host, jumlah host per subnet) untuk snet-app dan subnet rencana pengembangan. Azure mencadangkan 5 alamat per subnet.

**Catatan biaya dan kebijakan:**
- Budget alert **opsional** (keputusan pemilik 3 Des 2026): pengawasan biaya langganan lab diurus asprak. Skrip `infra/00_budget.sh` tetap tersedia bila dibutuhkan.
- Satu VM `Standard_B2ls_v2` di `japanwest`, di resource group bersama `Resource_Group_25-27` (peran "Praktikan": boleh membuat resource, tidak boleh membuat atau menghapus RG). Ukuran sama dengan VM kelompok lain di RG itu (dibaca lewat `az vm list`, 3 Des 2026). Nama resource berprefiks `reguler-kelompok-27-CD`, bertag `proyek=cekdulu`. [placeholder: harga per jam dari Azure Pricing Calculator]
- VM di-*deallocate* saat tidak dipakai. Disk dan IP publik statis tetap ditagih (pelajaran dari Centsible).
- Setelah responsi, hapus resource yang tidak dipakai lagi (`Modul 4 hlm. 12–13`, "LANGKAH PENUTUPAN (WAJIB)").

---

## 4. Komponen AI

### Data

- **Dasar:** dataset SMS penipuan berbahasa Indonesia dengan 3 kelas (normal / penipuan / promo). Rujukan yang sering dipakai: Wibisono (2018) ([dirujuk di UMN](https://kc.umn.ac.id/id/eprint/40358/7/DAFTAR_PUSTAKA.pdf); skema 3 kelas: [UNESA](https://ejournal.unesa.ac.id/index.php/jinacs/article/download/57488/45135)). Ada juga dataset Kaggle berisi ±1.100–1.500 pesan. [placeholder: unduh, cek lisensi dan jumlah per kelas, catat di `ml/data/LISENSI.md`]
- **Penambahan:** contoh modus baru (APK undangan/kurir, lowongan kerja palsu, investasi, judi online, QRIS palsu) yang kamu tulis ulang dari pola berita resmi, **bukan disalin dari chat pribadi orang**. Target +150–300 contoh berlabel. [placeholder: sumber pola modus]
- Bagi data **train/test sebelum** melakukan apa pun. Test set dikunci untuk evaluasi akhir.

### Model

1. Praproses: huruf kecil; normalisasi URL menjadi token `<URL>`, angka menjadi `<NUM>`, nomor telepon menjadi `<PHONE>`; tanpa stemming pada versi awal.
2. Fitur: TF-IDF kata (1–2 gram) digabung TF-IDF karakter (3–5 gram), sehingga tahan salah ketik dan singkatan.
3. Bandingkan Multinomial NB, Logistic Regression, dan LinearSVC dengan 5-fold cross-validation. Pilih berdasarkan **F1 macro** dan **recall kelas penipuan** (melewatkan penipuan lebih berbahaya daripada salah tandai).
4. Kalibrasi probabilitas (`CalibratedClassifierCV`) supaya angka keyakinan masuk akal.
5. Simpan `model.joblib` dan `metrics.json` (versi, tanggal, jumlah data, metrik), lalu tampilkan di halaman "Tentang Model" (P1).
6. **Penjelasan:** untuk Logistic Regression, ambil 5 token dengan kontribusi (koefisien × nilai TF-IDF) terbesar ke kelas yang diprediksi. Tampilkan sebagai "Kata yang memicu: *hadiah*, *transfer*, *klik link*".

[placeholder: target metrik realistis setelah melihat data; jangan menjanjikan angka sebelum ada eksperimen]

### Siklus umpan balik (P3)

Laporan disetujui Admin → masuk tabel `data_latih_tambahan` → `ml/train.py` dijalankan manual atau lewat workflow → versi baru dibandingkan dengan versi aktif pada test set → aktifkan hanya jika tidak lebih buruk.

---

## 5. Komponen jaringan di dalam produk (analisis tautan)

Untuk setiap URL dalam pesan atau hasil baca QR:

| Pemeriksaan | Cara | Sinyal risiko |
|---|---|---|
| Struktur URL | parsing | IP mentah di host, punycode (`xn--`), subdomain sangat banyak, pemendek URL, TLD berisiko, kata "login/verifikasi/hadiah", path berakhiran `.apk` |
| DNS | `dnspython` (A/AAAA, CNAME, MX) | Domain tidak resolve, atau CNAME ke layanan hosting gratis |
| Rantai redirect | `httpx` dengan redirect **manual**, maks 5 hop, timeout 5 detik, hanya HEAD/GET | Banyak lompatan, berakhir di domain berbeda |
| TLS | handshake `ssl`: issuer, masa berlaku, kecocokan hostname | Tanpa HTTPS, sertifikat sangat baru atau tidak cocok |
| Umur domain | RDAP (rdap.org / registri) | Domain berumur < 30 hari. [placeholder: ketersediaan RDAP untuk domain .id (PANDI)] |
| **Unduhan APK (baru)** | Baca **header** respons di ujung rantai, isi tidak diunduh (lihat bawah) | Ujung rantai adalah file aplikasi Android |
| (opsional) reputasi | Google Safe Browsing API | Terdaftar sebagai berbahaya. [placeholder: syarat API key] |

### Deteksi APK di rantai redirect (baru v2)

Modus "undangan pernikahan", "foto paket kurir", dan "tagihan" mengirim tautan yang ujungnya mengunduh file `.apk`. Aplikasi itu lalu mencuri SMS/OTP. Cara mendeteksinya **tanpa mengunduh file**:

1. Ikuti rantai redirect seperti biasa, dengan pelindung SSRF di setiap hop.
2. Di hop terakhir, kirim `HEAD`. Jika server menolak HEAD, kirim `GET` dalam mode *stream* lalu **tutup koneksi setelah header diterima**, tanpa membaca isinya.
3. Tandai sebagai APK jika salah satu terpenuhi:
   - `Content-Type: application/vnd.android.package-archive`;
   - `Content-Disposition` berisi nama file `.apk` / `.xapk`;
   - path URL akhir berakhiran `.apk` / `.xapk`.
4. Jika APK terdeteksi, putusan **langsung "Bahaya"** apa pun hasil model teks, dengan pesan: "Tautan ini mengunduh aplikasi Android (APK). Jangan dipasang. Bank dan kurir resmi tidak mengirim aplikasi lewat chat."
5. Aturan teks pendamping: pesan yang menyebut file `.apk` membuat putusan **minimal "Bahaya"**, walaupun tautannya sudah mati atau tidak ada tautan sama sekali. (Diubah 3 Des 2026 dari "menaikkan skor": uji dengan model sungguhan memperlihatkan pesan kurir APK dinilai aman karena dataset 2018 belum mengenal modus ini.)

**Keterbatasan (tulis jujur di README):** server penipu bisa menyamarkan `Content-Type`, atau memberi respons berbeda untuk bot dan untuk HP (*cloaking*). Karena itu "tidak terdeteksi APK" **tidak sama dengan aman**.

Ini juga menambah bahan jaringan: header HTTP, tipe MIME, dan perbedaan HEAD vs GET.

### Keamanan wajib (pasti ditanya, juga masuk ISO 25010 Security)

Fitur ini membuat server mengakses URL dari pengguna, sehingga rawan **SSRF**. Aturannya:
- Resolve DNS dulu. **Tolak** IP privat, loopback, link-local, dan terutama **169.254.169.254** (metadata Azure VM yang bisa membocorkan token).
- Ulangi pengecekan di setiap hop redirect, termasuk request HEAD/GET untuk deteksi APK.
- Batasi ukuran respons, timeout, dan jumlah request per IP (rate limit).
- Tulis test khusus untuk semua aturan ini.

---

## 6. Cek gambar QR (baru v2, P9)

**Alur:** pengguna mengunggah foto atau tangkapan layar QR → server memvalidasi gambar → OpenCV membaca isi QR → isi diarahkan sesuai jenisnya.

| Isi QR | Tindakan |
|---|---|
| URL | Masuk ke analisis tautan (§5), termasuk deteksi APK |
| QRIS (teks diawali `000201`) | Uraikan format TLV-nya, lalu tampilkan **nama merchant** dan **kota**. Pesan: "Pastikan nama ini sama dengan toko tempat kamu membayar." Periksa juga CRC: jika tidak cocok, berarti QR rusak atau isinya diubah |
| Teks biasa | Masuk ke model teks (W1) |
| Tidak ada QR terbaca | "QR tidak terbaca. Coba foto lebih dekat dan terang." |

**Spesifikasi (terverifikasi 3 Des 2026, disetujui pemilik):** menurut EMVCo MPM v1.1, data disusun sebagai ID 2 digit + panjang 2 digit (jumlah karakter) + nilai. Nama merchant adalah tag **59** (maks 25), kota tag **60** (maks 15), dan CRC tag **63**, yang selalu menjadi objek terakhir. CRC memakai ISO/IEC 13239, polinomial 1021, nilai awal FFFF (CRC-16/CCITT-FALSE). CRC dihitung atas seluruh payload sampai dan termasuk `6304`, lalu ditulis sebagai 4 karakter heksa huruf besar. Rincian dan sumbernya ada di `docs/riset/qris.md`. Yang khusus QRIS Indonesia (tag 51 `ID.CO.QRIS.WWW`, letak NMID) masih bersumber sekunder.

**Keamanan unggahan:**
- Batas ukuran **2 MB** di Caddy (`request_body max_size`) dan di aplikasi.
- Hanya PNG/JPEG/WebP, dicek dengan membuka gambar memakai Pillow (bukan dari ekstensi nama file).
- Batas jumlah piksel (`Image.MAX_IMAGE_PIXELS`) untuk mencegah *decompression bomb*.
- Gambar diproses di memori dan **tidak disimpan**. Yang disimpan hanya hasil analisis, sama seperti cek pesan.
- Rate limit sama dengan cek pesan.

**Kenapa QRIS hanya ditampilkan, tidak "dinilai"?** Aplikasi tidak punya daftar merchant resmi, jadi tidak bisa memastikan merchant itu asli. Yang bisa dilakukan adalah memperlihatkan nama penerima uang **sebelum** pengguna membayar. Modus stiker QRIS palsu justru mengandalkan pengguna tidak melihat nama itu.

**Test:** gambar QR contoh dibuat dengan library `qrcode` di `tests/fixtures/` (URL, QRIS dummy dengan CRC benar dan salah, teks biasa), ditambah file bukan gambar, gambar terlalu besar, dan gambar tanpa QR. [placeholder: uji juga dengan 10–20 foto QR nyata dari HP, karena foto miring/buram lebih sulit dibaca daripada gambar hasil generator]

---

## 7. Bagikan ke keluarga (baru v2, P10)

**Alur:** di halaman Hasil, pengguna menekan **"Bagikan ke keluarga"** → server membuat tautan `https://<domain>/h/<token>` → muncul tombol **"Kirim lewat WA"** (membuka `https://wa.me/?text=` berisi kalimat pendek dan tautan tersebut) dan tombol salin tautan.

**Halaman hasil bersama (`/h/<token>`):**
- Huruf besar, satu warna putusan, satu kalimat alasan, satu saran tindakan. Dirancang untuk orang tua.
- Isinya **ringkasan saja**: label, alasan, domain tersamarkan, saran. **Teks asli pesan tidak ikut dibagikan.**
- Meta Open Graph agar WA menampilkan kartu pratinjau, dan `noindex` agar tidak muncul di mesin pencari.
- Kedaluwarsa 7 hari. Setelahnya, halaman menampilkan "Tautan sudah kedaluwarsa" (HTTP 410).

**Keamanan:**
- Token acak 128 bit (`secrets.token_urlsafe(16)`), sehingga tidak bisa ditebak.
- Yang disimpan di DB hanya **hash SHA-256 token**. Jika DB bocor, tautannya tetap tidak bisa dibuat ulang.
- Tidak ada data pribadi di URL.

**Kenapa disimpan di PostgreSQL?** Data di memori aplikasi hilang saat container di-restart. Selain itu, pada rencana multi-VM (dua VM web di belakang load balancer), tautan bisa gagal dibuka ketika request jatuh ke VM lain.

[placeholder: pastikan format `wa.me/?text=` masih berlaku dan pratinjau Open Graph tampil di WA]

---

## 8. Data dan privasi (bahan ERD)

**Prinsip:** pesan bisa berisi data pribadi (nama, nomor HP, nomor rekening). Karena itu (merujuk semangat UU 27/2022 tentang Pelindungan Data Pribadi):
- nomor telepon, rekening, dan email **disamarkan sebelum disimpan**;
- pesan hasil cek biasa **tidak disimpan teksnya**, hanya label, skor, dan fitur;
- gambar QR **tidak disimpan**;
- hasil bersama hanya berisi ringkasan dan otomatis kedaluwarsa;
- laporan komunitas hanya disimpan jika pengguna mencentang persetujuan.

### PostgreSQL (transaksional)

| Tabel | Kolom utama |
|---|---|
| `admin` | `id`, `username` UNIQUE, `password_hash` (argon2/bcrypt), `dibuat_pada` |
| `pemeriksaan` | `id` UUID, `waktu`, `jenis` ('pesan','tautan','gambar_qr'), `label`, `skor`, `versi_model_id` FK, `jumlah_url`, `ada_apk` bool, `sesi_hash` (untuk riwayat P8), `ringkasan` jsonb (ringkasan aman: tingkat, judul, alasan generik, saran, domain tersamar, `ada_apk`; tanpa teks pesan; sumber tombol Bagikan dan Riwayat P8; disetujui 3 Des 2026) |
| `hasil_url` | `id`, `pemeriksaan_id` FK CASCADE, `domain`, `url_akhir`, `jumlah_redirect`, `dns_ok`, `umur_domain_hari`, `tls_valid`, `tls_issuer`, `content_type_akhir`, `unduhan_apk` bool, `skor_url`, `alasan` jsonb |
| `hasil_qr` (baru) | `id`, `pemeriksaan_id` FK CASCADE, `jenis_isi` ('url','qris','teks'), `qris_merchant`, `qris_kota`, `qris_crc_valid` bool |
| `hasil_bersama` (baru) | `id`, `token_hash` UNIQUE, `pemeriksaan_id` FK CASCADE, `ringkasan` jsonb, `dibuat_pada`, `kedaluwarsa_pada`, `jumlah_dibuka` |
| `laporan` | `id`, `teks_tersamarkan`, `label_usulan`, `status` ('menunggu','disetujui','ditolak'), `persetujuan` bool CHECK = true, `dimoderasi_oleh` FK admin, `waktu` |
| `data_latih_tambahan` | `id`, `laporan_id` FK, `teks`, `label`, `dipakai_di_versi` FK |
| `versi_model` | `id`, `nama` (UNIQUE, migrasi 0004), `algoritma`, `f1_macro`, `recall_penipuan`, `jumlah_data`, `dilatih_pada`, `aktif` bool (UNIQUE parsial: hanya satu yang aktif) |
| `artikel_edukasi` | `id`, `judul`, `modus` (UNIQUE, migrasi 0003), `isi`, `diterbitkan` |

Hasil bersama yang kedaluwarsa dihapus oleh perintah harian `python -m app.tugas.bersihkan` (cron di VM web; aman dijalankan dua kali karena hanya DELETE berdasarkan tanggal).

### Cosmos DB (`Modul 5`)

- Container `events` dengan partition key `/tanggal`. Satu dokumen per pemeriksaan (jenis, label, domain, `ada_apk`, latensi), dikirim oleh Function `event_ingest` (HTTP trigger).
- Container `statistik` diisi oleh Function `agregasi_harian` (timer trigger, atau Cosmos DB trigger pada `events` seperti contoh `Modul 5`). Dashboard (P2) hanya membaca container ini.
- Pembagian tugasnya: PostgreSQL untuk data inti yang relasional; Cosmos DB untuk aliran event dan agregat yang skemanya bebas. Ini jawaban jika penguji bertanya "kenapa dua database?".

---

## 9. Halaman (bahan wireframe dan README)

| Halaman | Isi |
|---|---|
| Beranda / Cek | Dua tab: **Teks/Tautan** (kotak teks besar) dan **Gambar QR** (unggah atau ambil foto dari HP), tombol Cek |
| Hasil | Label berwarna, tingkat keyakinan, kata pemicu, kartu per tautan (DNS/redirect/TLS/umur/**APK**), kartu QRIS jika ada, saran tindakan, tombol **Bagikan ke keluarga** dan **Laporkan** |
| Hasil bersama (`/h/<token>`) | Versi ringkas dan besar untuk dibuka di HP keluarga (P10) |
| Riwayat saya | Daftar cek pada sesi browser ini (P8) |
| Statistik | Grafik mingguan per label, domain yang paling sering dilaporkan, jumlah tautan APK (P2) |
| Edukasi | Kartu modus penipuan, termasuk APK dan QRIS palsu (P4) |
| Tentang Model | Metrik, confusion matrix, versi, keterbatasan, disclaimer (P1) |
| Admin: Moderasi | Antrean laporan, setujui/tolak dengan label |
| Admin: Model | Daftar versi, aktifkan versi |

Halaman harus nyaman di HP karena tab Gambar QR dan Hasil bersama banyak dibuka dari HP.

**Disclaimer di setiap hasil:** "Hasil ini bantuan, bukan kepastian. Jika ragu, hubungi bank resmi atau lapor ke IASC/OJK."

**Footer di semua halaman (disetujui pemilik 5 Des 2026):** "CekDulu hanya alat bantu, bukan kepastian. Kalau sudah telanjur jadi korban, segera hubungi bank kamu dan lapor lewat iasc.ojk.go.id atau OJK 157." Kanal diambil dari `docs/riset/kanal-pelaporan.md` (baris 1 dan 2).

---

## 10. GitHub dan proses (rubrik "dokumentasi proses 20%")

- **Metodologi: Kanban/Scrumban.** Alasannya: pengerjaan solo, kebutuhan berkembang dari hasil eksperimen ML, dan rilis bertahap. Tuliskan alasannya di Pages.
- **GitHub Project** dari template *Team Backlog*. Setiap item dijadikan issue, satu issue untuk satu branch dan satu PR, dan issue ditutup **dengan bukti** (screenshot atau link test). Ini pelajaran dari Centsible, yang menutup issue tanpa bukti.
- **Branch NIU** dan PR ke `main` tanpa menghapus branch (`Modul 2 hlm. 3–6`). [placeholder: NIU]
- **GitHub Actions `ci.yml`:** ruff (lint), pytest dengan coverage, `evaluate.py` (gagal jika F1 turun di bawah ambang), build image Docker, push ke GHCR saat merge ke `main`.
- **Commit rutin dan jujur.** Aktivitas GitHub dinilai (`Modul 2 hlm. 13`); lebih baik commit kecil setiap hari daripada satu tumpukan besar.

### Isi GitHub akhir (deliverable)

- **README:** masalah dan data, fitur, arsitektur (diagram jaringan), cara menjalankan lokal, alamat demo, **panduan demo** dan akun Admin demo, keterbatasan (termasuk keterbatasan deteksi APK dan QRIS), catatan penggunaan AI.
- **Pages (`/docs`):** rumusan masalah dan pesaing, tabel FR, ERD, use case, wireframe, topologi dan tabel IP/NSG, metrik model, hasil pengujian.
- **`infra/`:** skrip yang bisa membangun ulang topologi Azure.
- **`ml/`:** notebook, `train.py`, `evaluate.py`, `metrics.json`, dan lisensi dataset.

---

## 11. Task list proyek akhir

Centang `[x]` saat selesai. Setiap tugas dijadikan issue di GitHub Project.

### Fase 0: Persiapan
- [x] Repo publik `CekDulu`, branch NIU, README awal, lisensi
- [x] GitHub Pages (`main` `/docs`) dan GitHub Project (Team Backlog): https://github.com/users/Jakiek/projects/1, 53 issue (5 Des 2026)
- [x] Kerangka FastAPI, pytest, ruff, `ci.yml` (lulus dengan test dummy)
- [x] docker-compose lokal (app + postgres)
- [x] Budget alert Azure: tidak dibuat atas keputusan pemilik 3 Des 2026 (biaya diawasi asprak); skrip `infra/00_budget.sh` tersedia
- **DoD:** `docker compose up` menampilkan halaman "Halo" dan CI hijau

### Fase 1: Data dan model
- [x] Kumpulkan dataset dan catat lisensinya; susun contoh tambahan berlabel (termasuk modus APK dan QRIS)
- [x] Notebook Colab: EDA, perbandingan 3 model, cross-validation, confusion matrix
- [x] `train.py` / `evaluate.py`, menghasilkan `model.joblib` dan `metrics.json`
- [x] Fungsi penjelasan (kata pemicu)
- **DoD:** metrik pada test set tercatat; model termuat di FastAPI

### Fase 2: Analisis tautan
- [x] Ekstraksi URL dan fitur struktur
- [x] DNS, redirect manual, TLS, RDAP
- [x] **Pelindung SSRF** dan test-nya (IP privat, 169.254.169.254, redirect ke IP lokal)
- [x] **Deteksi APK**: HEAD/GET stream di ujung rantai, cek `Content-Type`/`Content-Disposition`/path, aturan teks `.apk`; test dengan respx (rantai redirect ke APK, server menolak HEAD, APK tanpa ekstensi)
- [x] Penggabungan skor URL dan skor teks menjadi putusan beserta alasan (APK = langsung Bahaya)
- **DoD:** semua test keamanan dan APK lulus

### Fase 3: Aplikasi web inti
- [x] Halaman Cek (tab Teks/Tautan), Hasil, Tentang Model
- [x] **Bagikan ke keluarga**: tabel `hasil_bersama`, token + hash, halaman `/h/<token>`, kedaluwarsa, tombol WA, Open Graph, perintah `bersihkan`
- [x] Rate limit dan header keamanan
- [x] Tampilan nyaman di HP
- **DoD:** alur cek → hasil → bagikan → buka di HP berjalan di lokal

### Fase 4: Docker dan deploy awal ke Azure (jangan ditunda ke akhir)
- [x] Dockerfile multi-stage (image kecil, non-root), docker-compose (app + db + caddy)
- [x] CI: build lalu push ke GHCR
- [x] Skrip `infra/` (Azure CLI): budget alert (opsional), VNet + snet-app, NSG, 1 VM dengan cloud-init (Docker), IP publik statis
- [x] Compose produksi: Caddy + app + PostgreSQL, hanya Caddy yang membuka port
- [x] Tabel rencana IP (subnetting) dan diagram topologi
- [x] Deploy container ke VM; DB hanya di jaringan Docker internal
- [x] Domain dan HTTPS: label DNS Azure `reguler-kelompok-27-cd.japanwest.cloudapp.azure.com` + sertifikat Let's Encrypt otomatis lewat Caddy (diverifikasi 4 Des 2026)
- **DoD:** aplikasi bisa diakses lewat IP publik VM; port selain 80/443 tertutup (22 hanya dibuka sementara untuk debug); data bertahan setelah VM di-restart

### Fase 5: Cek gambar QR
- [x] Tab Gambar QR, unggah dengan batas ukuran (Caddy + aplikasi), validasi Pillow, batas piksel
- [x] Baca QR dengan OpenCV; arahkan URL ke analisis tautan, teks ke model
- [x] Parser QRIS (merchant, kota, cek CRC) setelah spesifikasi diverifikasi; tabel `hasil_qr`
- [ ] Test dengan fixture `qrcode` dan foto nyata dari HP
- **DoD:** foto QR berisi tautan APK dari HP menghasilkan putusan Bahaya; QRIS dummy menampilkan nama merchant

### Fase 6: Laporan, Admin, dan siklus umpan balik
- [x] Laporan dengan persetujuan dan penyamaran data
- [x] Login Admin, Moderasi, Versi Model
- [x] Laporan yang disetujui masuk `data_latih_tambahan`, dilatih ulang, dibandingkan, lalu diaktifkan (P3). Alurnya diuji ujung ke ujung di test integrasi; belum ada pelatihan ulang dengan laporan sungguhan
- [x] Halaman Riwayat (P8) dan Edukasi (P4)
- **DoD:** demo dua versi model di halaman Admin

### Fase 7: Function, Cosmos DB, dan Statistik
- [x] Langganan lab mengizinkan: peran Praktikan boleh membuat resource di RG, provider Microsoft.Web dan Microsoft.DocumentDB terdaftar, Flex Consumption tersedia di japanwest (dicek 4 Des 2026)
- [x] Function `event_ingest` (HTTP) menulis ke Cosmos `events`
- [x] Function `agregasi_harian` (timer atau Cosmos trigger) menulis ke `statistik`
- [x] Halaman Statistik membaca `statistik` (per label, domain, jumlah APK)
- **DoD:** setiap cek muncul di dashboard setelah agregasi. Terpenuhi 4 Des 2026: satu cek pesan di VM Azure pukul 09.10 UTC, `/statistik` naik dari 1 ke 2 pemeriksaan pukul 09.20 UTC

### Fase 8: Pengujian dan ketahanan
- [x] Unit test (praproses, penjelasan, fitur URL, SSRF, APK, QR, QRIS, token bagikan) dan integrasi (endpoint)
- [x] Load test ke VM (latensi p95, throughput), termasuk efek rate limit. Kapasitas `/cek` belum terukur karena uji dari satu IP
- [ ] Uji manual alur UI dengan screenshot, termasuk dari HP
- [x] Rangkum hasilnya di Pages (`docs/pengujian.md`), dikelompokkan per kualitas: *functional suitability*, *performance efficiency*, *security* (ISO/IEC 25010)
- **DoD:** hasil uji nyata tercatat di Pages dan CI hijau

### Fase 9: Dokumentasi
- [x] README lengkap (§10), termasuk **panduan demo**; akun Admin tidak dipublikasikan, bagian Admin didemokan pemilik
- [x] Pages: semua artefak, diagram jaringan, hasil pengujian, metrik model
- [x] Catatan penggunaan AI: dilewati atas keputusan pemilik 4 Des 2026
- **DoD:** orang lain bisa memahami dan menjalankan proyek hanya dari repo

### Fase 10: Persiapan responsi
- [x] Skrip demo (§12) dan data demo (`docs/panduan-demo.md`, tautan demo APK); QR cetak tidak diperlukan karena demo lewat Zoom
- [ ] Video cadangan
- [x] Slide: masalah dan data, pesaing, solusi, arsitektur jaringan, cloud, AI, pengujian, keterbatasan (19 slide, 5 Des 2026)
- [ ] Latihan pertanyaan di §12
- [ ] Responsi Selasa 8 Desember 2026, demo lewat share screen Zoom (info pemilik 5 Des 2026). [placeholder: deploy final di akun departemen]

### Fase 11: Setelah responsi
- [ ] Langkah penutupan: hapus resource Azure yang tidak lagi dipakai (`Modul 4 hlm. 12–13`)

---

## 12. Mekanisme demo & pertanyaan penguji

### Persiapan H-1
- Nyalakan VM, cek `/healthz`, jalankan satu cek dari HP.
- Siapkan: SMS hadiah palsu, pesan normal, pesan "undangan pernikahan" dengan tautan demo APK, **QR cetak** berisi tautan demo APK, dan QR QRIS dummy.
- **Tautan demo APK** harus milikmu sendiri dan tidak berbahaya: endpoint publik yang hanya mengirim header `Content-Type: application/vnd.android.package-archive` dengan isi kosong. Jangan pernah memakai APK sungguhan. **Keputusan pemilik 5 Des 2026:** route di aplikasi sendiri, `/demo/undangan` (redirect 302) → `/demo/undangan.apk` (200, `Content-Type: application/vnd.android.package-archive`, isi kosong), hanya aktif bila `DEMO_MODE=1`; tanpa itu 404.

### Skenario (±8–10 menit)
1. Tempel SMS hadiah palsu → putusan, kata pemicu, kartu tautan.
2. Tempel pesan "undangan pernikahan" → rantai redirect berakhir di APK → putusan **Bahaya** dengan penjelasan.
3. Foto **QR cetak** dari HP lewat tab Gambar QR → tautan terbaca → peringatan APK yang sama. Lalu unggah QR QRIS dummy → nama merchant tampil.
4. Tekan **Bagikan ke keluarga** → buka tautan di HP kedua atau kirim ke WA sendiri.
5. Tempel pesan normal → putusan Normal.
6. Laporkan pesan, lalu moderasi oleh Admin.
7. Statistik bertambah.
8. Di portal Azure: VNet, subnet, NSG (hanya 80/443 terbuka; 22 tertutup, VM dikelola lewat Run Command). Tunjukkan port 5432 tidak bisa dijangkau dari luar. Jelaskan rencana multi-VM dan kenapa kodenya sudah siap.
9. Halaman Tentang Model.

### Rencana cadangan
- Video demo lengkap.
- docker-compose lokal di laptop jika Azure bermasalah.
- Screenshot setiap langkah di README.

### Pertanyaan yang kemungkinan muncul (latihan "Kuis dan pemahaman" 20%)

1. Dari mana data statistiknya, dan kenapa masalah ini mendesak?
2. Apa beda produkmu dengan cekrekening.id dan Whoscall?
3. Kenapa TF-IDF + Logistic Regression dan bukan deep learning? Berapa akurasi dan F1-nya? Apa arti confusion matrix ini?
4. Bagaimana model menjelaskan putusannya?
5. Bagaimana kalau ada modus penipuan baru? (Siklus umpan balik, P3)
6. Jelaskan subnetting VNet-mu, aturan NSG, dan kenapa DB tidak punya IP publik.
7. Apa itu SSRF, dan bagaimana kamu mencegahnya?
8. Bagaimana load balancer tahu sebuah VM mati? (health probe)
9. Kenapa memakai dua database (PostgreSQL dan Cosmos DB)?
10. Berapa biaya Azure-nya, dan bagaimana kamu mengendalikannya?
11. Data pribadi pengguna disimpan atau tidak? Gambar QR disimpan atau tidak?
12. Kamu memakai AI; bagian mana yang kamu pahami dan verifikasi sendiri?
13. **(baru)** Bagaimana tahu sebuah tautan mengunduh APK tanpa mengunduh filenya? (header `Content-Type`/`Content-Disposition`, HEAD vs GET stream) Apa keterbatasannya? (cloaking)
14. **(baru)** Kenapa hasil bersama disimpan di PostgreSQL, bukan di memori aplikasi? (bertahan saat container restart, dan siap untuk dua VM di belakang LB)
15. **(baru)** Kenapa yang disimpan hash token, bukan tokennya?
16. **(baru)** Apa risiko menerima unggahan gambar, dan bagaimana kamu membatasinya?
17. **(baru)** Bisakah aplikasimu memastikan QRIS itu asli? (Tidak. Aplikasi hanya menampilkan nama merchant dan memeriksa CRC.)

---

## 13. Daftar placeholder terbuka

- [placeholder: konfirmasi departemen soal layanan Azure dan deploy akhir di akun departemen]
- [placeholder: biaya LB Standard dan VM (Azure Pricing Calculator); kuota dan region resource group]
- [placeholder: lisensi dan jumlah per kelas dataset; sumber pola modus baru]
- [placeholder: data modus terbanyak dari rilis resmi IASC; data kasus APK dan QRIS palsu]
- [placeholder: ketersediaan RDAP untuk domain .id; syarat API key Google Safe Browsing]
- ~~Spesifikasi QRIS (tag merchant, kota, CRC)~~: terjawab 3 Des 2026 dari EMVCo MPM v1.1 (`docs/riset/qris.md`); rincian khusus QRIS Indonesia masih sekunder
- [placeholder: format `wa.me/?text=` dan pratinjau Open Graph di WA]
- [placeholder: akurasi baca QR dari foto HP nyata]
- [placeholder: domain untuk HTTPS]
- [placeholder: target metrik model (ditentukan setelah eksperimen)]
- [placeholder: NIU untuk nama branch]
- [placeholder: aturan mata kuliah tentang penggunaan AI]
- [placeholder: bobot rubrik yang totalnya 125%]

---

## Lampiran A: Tugas lab kelompok yang memakai proyek ini (di luar rencana utama)

Tugas berikut dikerjakan sebagai bagian praktikum, bukan sebagai fase proyek. Kolom kanan menunjukkan bagian rancangan yang bisa langsung dipakai ulang.

| Tugas lab | Sumber | Pakai ulang dari |
|---|---|---|
| Worksheet Week 1 (kelompok) + Lean Canvas | `Modul 1 hlm. 7–8` | §1 masalah, pengguna, pesaing; §2 fitur |
| Worksheet Week 2 Kelompok: Pages, metodologi SDLC, use case, FR, ERD, wireframe, Gantt 12 pertemuan, breakdown subproyek, GitHub Project, GitHub Action kelompok | `Modul 2 hlm. 10–13` | §8 ERD, §9 halaman, §10 proses, Fase 0 (CI) |
| Challenge Docker (kontainerisasi prototipe proyek) | `Modul 10 hlm. 19–20` | Fase 4 (Dockerfile + compose + screenshot) |
| Worksheet Kelompok Software Testing: profil operasional, estimasi dan alokasi test case, tabel test case, test plan, ISO 25010 tiga karakteristik, RDC | `Modul 11 hlm. 6–16` | Fase 8 (data uji nyata) |

[placeholder: karena kamu mengerjakan sendiri, konfirmasi ke asisten apakah worksheet kelompok tetap dikumpulkan dengan format yang sama]
