# Catatan belajar CekDulu (bahan kuis pemahaman 20%)

Setiap fase punya 3–5 hal yang harus bisa kamu jelaskan sendiri, beserta letaknya di kode, dan 2 pertanyaan penguji yang mungkin muncul. Bahasanya sengaja sederhana.

---

## Fase 0: Persiapan

**Yang harus bisa kamu jelaskan**

1. **Kenapa Docker sejak hari pertama.** Python di Mac-mu 3.14, sedangkan proyek memakai 3.12. Container `python:3.12-slim` menjamin versi yang sama di laptopmu, di CI, dan nanti di VM Azure. `docker compose up` menyalakan aplikasi dan PostgreSQL sekaligus (`docker-compose.yml`).
2. **Port hanya dibuka di 127.0.0.1.** Di `docker-compose.yml`, port ditulis `127.0.0.1:8000:8000` dan `127.0.0.1:5432:5432`. Artinya aplikasi dan database hanya bisa diakses dari laptopmu sendiri, tidak dari jaringan Wi-Fi yang sama. Ini konsep jaringan paling dasar: *bind address*.
3. **CI (Continuous Integration).** Setiap push menjalankan `.github/workflows/ci.yml`: lint (ruff), test (pytest + coverage), lalu build image Docker. Kalau ada yang merah, perubahan itu belum layak digabung. Postgres juga dinyalakan di CI sebagai *service container*, sehingga test database ikut berjalan (Centsible tidak melakukannya).
4. **`/healthz`.** Endpoint kecil yang menjawab `{"status": "ok"}`. Nanti load balancer Azure memanggilnya untuk tahu VM mana yang hidup (`app/routes/halaman.py`).

**Pertanyaan penguji yang mungkin muncul**

- "Kenapa tidak langsung install Python 3.12 di laptop saja?"
  → Bisa, tetapi container menjamin lingkungan yang identik di laptop, CI, dan server, dan tidak mengganggu Python bawaan.
- "Apa bedanya `docker compose down` dan `docker compose down -v`?"
  → `-v` ikut menghapus volume, sehingga data PostgreSQL hilang.

---

## Fase 2: Analisis tautan (bahan rubrik jaringan 20)

**Yang harus bisa kamu jelaskan**

1. **SSRF (Server-Side Request Forgery).** CekDulu membuka tautan dari pengguna. Penyerang bisa mengirim tautan ke alamat internal server, misalnya `http://169.254.169.254/` (metadata VM Azure yang bisa membocorkan token) atau `http://168.63.129.16/` (WireServer Azure). Pertahanannya ada di `app/services/jaringan_aman.py`:
   - nama domain di-*resolve* dulu ke IP;
   - **semua** IP harus publik, termasuk IPv4 yang disembunyikan di dalam alamat IPv6;
   - hanya port 80/443;
   - pengecekan diulang di setiap lompatan redirect.
2. **IP pinning dan DNS rebinding.** Penyerang bisa membuat domain yang menjawab IP publik saat dicek, lalu IP internal saat disambung. Karena itu kita menyambung ke **IP yang sudah dicek**, bukan me-*resolve* ulang. Nama asli tetap dikirim lewat header `Host` dan SNI agar sertifikat HTTPS tetap terverifikasi (`TransportAman`).
3. **Redirect manual, HEAD vs GET.** Kita mengikuti redirect sendiri (maks 5 lompatan) supaya setiap lompatan lolos pelindung (`app/services/rantai.py`). Di ujung rantai kita kirim `HEAD`, yang hanya meminta header. Jika server menolak (400/403/404/405/501), kita kirim `GET` dalam mode *stream* lalu menutup koneksi setelah header diterima, **tanpa membaca isinya**.
4. **Deteksi APK tanpa mengunduh.** File aplikasi Android dikenali dari header `Content-Type: application/vnd.android.package-archive`, dari nama file di `Content-Disposition`, atau dari akhiran `.apk` di path (`app/services/apk.py`). Keterbatasannya: server penipu bisa memalsukan header atau memberi jawaban berbeda ke bot (*cloaking*). Jadi "tidak terdeteksi" ≠ aman.
5. **Sinyal jaringan lain** (`app/services/info_jaringan.py`, `analisis_tautan.py`):
   - DNS (A/AAAA/CNAME/MX);
   - sertifikat TLS (penerbit, masa berlaku, cocok tidaknya nama);
   - umur domain lewat RDAP;
   - struktur URL: IP mentah, punycode, pemendek, TLD berisiko.

   Semua digabung menjadi skor dengan bobot heuristik di satu tempat (`BOBOT`). APK selalu menjadi "Bahaya".

**Pertanyaan penguji yang mungkin muncul**

- "Apa itu SSRF dan bagaimana kamu mencegahnya? Kenapa memblokir IP privat saja tidak cukup?"
  → Ada notasi IP aneh (desimal, oktal, IPv4 di dalam IPv6), DNS rebinding, redirect ke alamat internal, dan IP khusus Azure seperti 168.63.129.16 yang secara teknis "publik".
- "Bagaimana kamu tahu tautan mengunduh APK tanpa mengunduh filenya?"
  → Dari header HTTP; jelaskan HEAD vs GET stream dan keterbatasan cloaking.


---

## Fase 1: Data dan model (bahan rubrik AI 20)

Angka di bawah berasal dari `ml/model/versi/20261202-f389b07b/metrics.json`, model versi `20261202-f389b07b`, dievaluasi **sekali** di test set yang dikunci.

**Yang harus bisa kamu jelaskan**

1. **Data dan lisensinya.** Dataset SMS Rahmi & Wibisono (1.143 pesan: 569 normal, 335 penipuan, 239 promo), berlisensi CC BY-SA 4.0. Lisensi dan kode labelnya dibaca langsung dari `penjelasan.txt` di dalam ZIP (`ml/data/LISENSI.md`). File CSV tidak di-commit; yang di-commit hanya konfigurasi dan hash.
2. **Pembagian latih/uji dan kenapa dikunci.**
   - Duplikat dibuang dulu (4 pesan), baru dibagi 80/20 secara *stratified*: proporsi tiap kelas sama di latih dan uji.
   - Test set dikunci di `ml/data/pembagian.json`, yang hanya berisi hash pesan. Dengan begitu kita tidak bisa diam-diam "memilih" test set yang membuat angka bagus.
   - Data baru otomatis masuk data latih. Test set hanya bisa *ditambah* lewat perintah eksplisit, dan contoh lamanya tidak pernah dipindah.
3. **Fitur dan model.**
   - TF-IDF kata (1–2 kata) digabung TF-IDF potongan huruf (3–5 karakter). Potongan huruf membuat model tahan salah ketik dan singkatan ("hadiahh", "trf").
   - Tiga algoritma dibandingkan dengan 5-fold cross-validation **hanya di data latih**: Naive Bayes F1 0,944, Logistic Regression 0,942, dan LinearSVC 0,949. LinearSVC terpilih.
   - Probabilitasnya dikalibrasi (`CalibratedClassifierCV`) supaya angka keyakinannya masuk akal.
4. **Hasil di test set (228 pesan).**
   - Akurasi 0,947, F1 macro 0,935.
   - Recall penipuan 0,925: 62 dari 67 pesan penipuan tertangkap.
   - Kesalahan terbanyak adalah promo ↔ penipuan (4 + 3 pesan, lihat confusion matrix di halaman Tentang Model).
   - Sekitar 4,4% pesan uji sangat mirip dengan pesan latih (pesan templat), jadi angkanya mungkin sedikit optimis.
5. **Penjelasan "kata pemicu"** (`app/ml/model.py`, `jelaskan`). Untuk kelas yang diprediksi, setiap kata punya bobot × nilai TF-IDF-nya. Lima kata dengan kontribusi terbesar ditampilkan. Hanya fitur kata yang dipakai, bukan potongan huruf, supaya bisa dibaca orang.

**Keterbatasan yang jujur:** dataset ini dari 2018, sebelum modus APK ramai. Model sempat menilai pesan "kurir ... file Resi_Paket.apk" sebagai promo. Karena itu ada aturan teks `.apk` di lapisan putusan.

**Contoh modus baru (3 Des 2026).**

- **Data tambahan.** Ada 200 contoh latih (APK kurir/undangan/tagihan, lowongan palsu, investasi, judi online, QRIS palsu, beserta pesan sah pembanding) yang ditulis ulang dari pola berita resmi (`ml/data/contoh_tambahan.csv`, sumber di `docs/riset/dataset.md` §4). Pembanding sah perlu ada; tanpanya model akan belajar bahwa kata "kurir" atau "undangan" selalu berarti penipuan.
- **Kenapa set uji terpisah.**
  - Test set utama tetap dari dataset 2018 supaya angkanya bisa dibandingkan antar versi.
  - Modus baru diukur dengan 70 pesan lain (`ml/data/uji_modus_baru.csv`) yang tidak pernah dilatih. Pesan-pesan itu ditulis penulis berbeda, dan baris yang terlalu mirip dengan contoh latih ditulis ulang.
  - `ml/uji_terpisah.py` menghentikan pelatihan jika ada pesan uji yang sama dengan data latih, dan mencatat berapa kali set ini sudah dievaluasi.
- **Hasil.**
  - Recall penipuan di set modus baru naik dari 0,356 (model lama) menjadi 0,956.
  - Di test set 2018, F1 macro turun sedikit, dari 0,935 menjadi 0,922 (2 promo lagi ditebak penipuan).
  - Ini *trade-off* yang harus bisa kamu jelaskan.
  - Set modus baru ditulis oleh pihak yang sama dengan contoh latih, jadi angkanya kemungkinan optimistis.

**Pertanyaan penguji yang mungkin muncul**

- "Kenapa akurasinya turun setelah kamu menambah data?"
  → Data baru mengajari modus yang tidak ada di 2018. Sebagai gantinya, model sedikit lebih curiga pada promo. Di sisi penipuan, recall test lama tetap 62/67.
- "Data tambahannya kamu tulis sendiri. Bukankah set ujinya jadi bias?"
  → Ya, karena itu hasilnya dilaporkan terpisah, ditulis penulis berbeda, diperiksa kemiripannya, dan near-duplikat 0%. Uji dengan pesan nyata dari laporan pengguna (P3) adalah langkah berikutnya.

**Pertanyaan penguji yang mungkin muncul**

- "Akurasinya berapa, dan kenapa kamu melaporkan F1 macro dan recall penipuan, bukan akurasi saja?"
  → Kelasnya tidak seimbang. Melewatkan penipuan lebih berbahaya daripada salah menandai promo.
- "Bagaimana kamu memastikan tidak ada kebocoran data uji?"
  → Dedup sebelum split, test set dikunci dengan hash, CV hanya di data latih, dan test yang gagal jika model dilatih memakai data uji (`tests/ml/test_mutasi.py`).

---

## Fase 3: Aplikasi web inti

**Yang harus bisa kamu jelaskan**

1. **Alur satu kali cek** (`app/services/pemeriksaan.py`):
   - teks dinilai model;
   - tautan di dalamnya dianalisis (Fase 2);
   - `putuskan()` menggabungkan keduanya menjadi satu putusan (`app/services/putusan.py`);
   - yang disimpan ke DB hanya label, skor, ringkasan aman, dan hasil per tautan. **Teks pesan tidak pernah disimpan.**
2. **Bagikan ke keluarga** (`app/services/bersama.py`).
   - Token acak 128 bit menjadi tautan `/h/<token>`. Di DB hanya hash SHA-256-nya, jadi jika DB bocor, tautannya tidak bisa dibuat ulang.
   - Berlaku 7 hari, lalu halaman menjawab 410.
   - Disimpan di PostgreSQL, bukan memori, karena nanti ada dua VM di belakang load balancer.
3. **Keamanan HTTP** (`app/keamanan_http.py`).
   - Content-Security-Policy hanya mengizinkan skrip dari situs sendiri, sehingga skrip sisipan (XSS) tidak jalan.
   - Rate limit per IP: 10 cek per menit.
   - Token di access log disamarkan.
   - Halaman bersama memakai `noindex` dan `no-referrer`.
4. **Sesi tanpa akun.** Cookie acak (HttpOnly, SameSite=Lax), dan di DB hanya hash-nya. Cookie ini dipakai untuk memastikan hanya pemilik hasil cek yang bisa membagikannya.

**Pertanyaan penguji yang mungkin muncul**

- "Kenapa hasil bersama disimpan di database, bukan di memori aplikasi?"
  → Ada dua VM di belakang LB; request berikutnya bisa jatuh ke VM lain.
- "Kenapa yang disimpan hash token, bukan tokennya?"
  → Supaya kebocoran DB tidak membuka tautan bagikan, sama seperti password.

---

## Fase 5: Cek gambar QR (bahan rubrik jaringan dan keamanan)

**Yang harus bisa kamu jelaskan**

1. **Alur.** Gambar diunggah ke `/cek-qr`, divalidasi, lalu QR dibaca oleh OpenCV di proses terpisah. Isinya diarahkan:
   - QRIS tanpa tautan → kartu nama merchant;
   - selain itu → alur cek pesan yang sama (analisis tautan, deteksi APK, model).

   Kodenya ada di `app/services/pemeriksaan_qr.py`. Gambar dan isi QR **tidak disimpan**; yang masuk tabel `hasil_qr` hanya jenis isi, merchant, kota, dan status CRC.
2. **Unggahan yang aman** (`app/services/gambar_qr.py`, `app/keamanan_http.py`):
   - batas body 2 MB dihitung dari byte yang benar-benar diterima, bukan dari header saja;
   - jenis gambar ditentukan dari isinya, bukan dari nama berkas;
   - jumlah piksel dicek sebelum gambar di-decode, untuk mencegah *decompression bomb*: berkas kecil yang mengembang jadi gambar raksasa di memori.
3. **Kenapa OpenCV dijalankan di proses terpisah.** Ada gambar jebakan kecil (~10 KB) yang membuat OpenCV berpikir puluhan detik dan memakan ratusan MB. Thread tidak bisa dihentikan paksa, tetapi proses bisa dibunuh. Karena itu ada tenggat 5 detik, batas memori, dan antrean yang menjawab 503 saat penuh (`app/services/pekerja_qr.py`).
4. **QRIS dan CRC.**
   - QRIS mengikuti standar EMVCo: data disusun sebagai ID-panjang-nilai. Tag 59 adalah nama merchant, 60 kota, dan 63 CRC.
   - CRC-16 (polinomial 1021, awal FFFF) adalah checksum. Jika tidak cocok, kode rusak atau isinya diubah.
   - CRC **bukan** tanda tangan: penipu bisa membuat QRIS palsu dengan CRC benar. Karena itu aplikasi hanya menampilkan nama penerima, tidak menilai "aman".
5. **Tautan di dalam QRIS.** Payload berawalan `000201` yang menyelipkan tautan APK tetap dianalisis tautannya, jadi putusannya Bahaya. Celah ini ditemukan saat review.

**Pertanyaan penguji yang mungkin muncul**

- "Bisakah aplikasimu memastikan QRIS itu asli?"
  → Tidak. Aplikasi menampilkan nama merchant dan kota supaya pengguna mencocokkannya dengan toko, dan memeriksa CRC untuk mendeteksi kode rusak atau diubah. CRC bisa dihitung siapa saja, jadi bukan bukti keaslian.
- "Bagaimana kalau orang mengunggah gambar 100 MB atau gambar jebakan?"
  → Body dipotong di 2 MB dengan status 413, dimensi dicek sebelum decode, dan pembaca QR berjalan di proses dengan tenggat dan batas memori. Jika antrean penuh, server menjawab 503, sementara fitur lain tetap jalan.

## Fase 6: Laporan, Admin, dan siklus umpan balik (bahan rubrik AI dan keamanan)

**Yang harus bisa kamu jelaskan**

1. **Siklus umpan balik (P3).** Pengguna melaporkan pesan, lalu Admin memoderasinya. Laporan yang disetujui masuk tabel `data_latih_tambahan`, lalu diekspor (`python -m ml.ekspor_laporan`), dipakai untuk melatih ulang (`ml.train`), dan didaftarkan (`app.tugas.daftarkan_model --tandai-laporan`). Setelah itu versi baru dibandingkan di `/admin/model` dan diaktifkan manual.

   Versi baru **tidak pernah otomatis aktif**. Kalau versi itu lebih buruk di test set, Admin wajib mencentang konfirmasi, dan server memeriksanya ulang.
2. **Data laporan tidak boleh masuk test set.** Di `ml/data/konfigurasi.json`, sumber laporan dan contoh tambahan ditandai `hanya_latih`.

   Kalau teks pengguna masuk test set, `hash_test_set` berubah. Akibatnya semua versi lama jadi "tidak sebanding", dan metrik bisa terlihat bagus karena modelnya diuji pada data yang mirip data latihnya. Kode yang menjaganya ada di `ml/dataset.py` (`perluas_uji`, `siapkan_pembagian`).
3. **Penyamaran data pribadi** (`app/services/privasi.py`). Nomor HP diganti `[nomor HP]`, angka panjang `[angka]`, tautan `[tautan]`, dan email `[email]`. Ini berlaku sebelum teks disimpan, dan diulang saat ekspor.

   Model tidak mengenal penanda itu. Karena itu `ke_teks_model` menerjemahkannya ke token yang dipakai saat latih (`phonetoken`, `numtoken`, `urltoken`), supaya teks tersamar dan teks asli terlihat sama bagi model.
4. **Ganti versi tanpa restart di dua VM** (`app/services/versi_model.py`, `PenyediaModel`). Versi aktif adalah satu baris `versi_model.aktif` di PostgreSQL. Setiap VM mengecek baris itu paling lama tiap 15 detik dan memuat model dari `ml/model/versi/<nama>/`. Kalau DB mati, VM memakai model cadangan.

   Dua VM yang menyala bersamaan tidak saling bentrok karena migrasi dan pendaftaran versi memakai *advisory lock* PostgreSQL.
5. **Keamanan Admin** (`app/routes/admin.py`, `asal.py`, `keamanan_http.py`):
   - password di-hash dengan argon2id;
   - sesi berupa cookie bertanda tangan HMAC;
   - setiap POST wajib membawa token CSRF dan Origin dari situs sendiri.

   Pelajaran dari uji browser: dengan `Referrer-Policy: no-referrer`, browser mengirim `Origin: null`, sehingga login selalu ditolak. Halaman Admin kini memakai `same-origin`.

   Ada juga satu bug yang hanya terlihat saat aplikasi benar-benar dijalankan: versi aktif tidak terbaca dari DB. Ini alasan aplikasi tetap dicek di browser walau ribuan test hijau.

**Pertanyaan penguji yang mungkin muncul**

- "Kalau model baru hasil laporan pengguna ternyata lebih jelek, apa yang terjadi?"
  → Tidak ada yang berubah sampai Admin mengaktifkannya. Halaman Admin menampilkan selisih F1 dan recall terhadap versi aktif pada test set yang sama, dan aktivasi versi yang lebih buruk butuh konfirmasi eksplisit. Versi lama tetap tersimpan, jadi bisa dikembalikan dalam satu klik.
- "Bagaimana kamu memastikan laporan pengguna tidak membocorkan data pribadi ke model atau repo?"
  → Teks disamarkan sebelum disimpan dan disamarkan ulang saat ekspor, dengan persetujuan eksplisit di form. Admin juga membaca dan menyunting teksnya sebelum menyetujui. CSV ekspor tidak di-commit (izin 0600). Masih ada keputusan terbuka: model yang dilatih dari laporan membawa kosakata dari teks itu, jadi belum boleh di-commit ke repo publik sebelum ada keputusan.

## Fase 7: Azure Function, Cosmos DB, dan halaman Statistik (bahan rubrik cloud 20)

**Yang harus bisa kamu jelaskan sendiri**

1. **Alurnya ada tiga langkah.** Setelah satu pemeriksaan selesai, aplikasi di VM mengirim satu *event* ringkas ke Function `event_ingest` (`functions/function_app.py`), dan Function menyimpannya di container Cosmos `events`. Tiap 10 menit, timer `agregasi_harian` menghitung ringkasan per tanggal ke container `statistik`. Halaman `/statistik` lalu membaca ringkasan itu lewat `statistik_baca`.

   Event dikirim sebagai tugas latar belakang setelah respons terkirim (`app/services/statistik.py`, `tugas_event`), jadi pengguna tidak menunggu Function. Kalau Function mati, pemeriksaan tetap jalan; hanya statistiknya yang tertinggal.
2. **Kenapa dua database.** PostgreSQL di VM menyimpan data aplikasi yang harus konsisten: pemeriksaan, laporan, admin, dan versi model. Cosmos DB hanya menyimpan statistik anonim.

   Pemisahan ini membuat beban statistik tidak menekan DB utama. Selain itu, isi event sengaja dibatasi: jenis, tingkat, label, domain (hanya untuk waspada/bahaya), ada APK, dan latensi. Tanpa teks pesan, URL lengkap, atau IP. Event di `events` juga otomatis terhapus setelah 90 hari (TTL).
3. **Flex Consumption, bukan Consumption biasa.** Dokumentasi Microsoft menyebut Flex sebagai paket serverless yang direkomendasikan. Linux Consumption berstatus *legacy* dan pensiun 30 September 2028 (`docs/riset/azure-fase7.md`). Serverless berarti tidak ada server yang menyala terus: kamu membayar per eksekusi, sekitar USD 0,6 per bulan untuk pemakaian demo.
4. **Cosmos serverless, bukan free tier.** Free tier hanya satu akun per langganan, dan di langganan lab bersama slot itu bisa sudah dipakai kelompok lain. Serverless dibayar per RU yang benar-benar dipakai, jadi cocok untuk beban kecil yang tidak rutin.
5. **Keamanan sambungannya.** Endpoint Function memakai `AuthLevel.FUNCTION`: tanpa kunci jawabannya 401, field asing 400. Kunci hanya ada di `.env.produksi` (izin 600) dan di VM.

   Aplikasi menghubungi Function lewat pelindung SSRF yang sama dengan analisis tautan (`jaringan_aman.buat_klien`), dengan batas waktu 3 detik. Halaman Statistik meng-cache hasil selama 60 detik.

   Bukti DoD (4 Des 2026): satu cek pesan pukul 09.10 UTC sudah muncul di `/statistik` pukul 09.20 UTC.

**Pertanyaan penguji yang mungkin muncul**

- "Kenapa tidak simpan statistik langsung di PostgreSQL saja?"
  → Bisa, tetapi tujuannya menunjukkan pola cloud yang sesungguhnya: layanan terkelola yang dipicu event dan timer, tanpa server yang harus dirawat, dan terpisah dari DB utama. Statistik boleh tertunda sampai 10 menit, sedangkan data pemeriksaan harus langsung konsisten. Karena kebutuhannya berbeda, tempat penyimpanannya juga dipisah.
- "Apa yang terjadi kalau Function atau Cosmos down saat demo?"
  → Pemeriksaan pesan tetap berjalan, karena event dikirim di latar belakang dengan batas waktu 3 detik dan galatnya hanya dicatat. Halaman Statistik menampilkan pesan bahwa data belum tersedia, bukan error. Event yang gagal terkirim memang hilang, dan itu diterima karena isinya hanya statistik.

## Pengelolaan VM tanpa SSH: Azure Run Command (bahan rubrik jaringan dan cloud)

**Yang harus bisa kamu jelaskan sendiri**

1. **Port 22 ditutup, VM tetap bisa diurus.** `infra/30_deploy.sh` dan `infra/35_admin.sh` mengirim skrip ke VM lewat Azure Run Command. Jalurnya: laptop → Azure Resource Manager (HTTPS, login Azure) → agen VM. Karena tidak ada koneksi langsung dari laptop ke VM, NSG cukup membuka 80/443. Siapa yang boleh mengelola VM ditentukan oleh peran RBAC di langganan, bukan oleh alamat IP. Itu sebabnya ganti Wi-Fi tidak berpengaruh, dan asprak bisa memakai portal (VM → Run command).
2. **Rahasia lewat `protectedParameters`.** Isi `.env.produksi` dan password Admin dikirim sebagai parameter terlindung. Uji canary membuktikan nilainya tidak muncul di API, Activity Log, atau berkas agen di VM (`docs/riset/run-command.md`). Sebaliknya, parameter biasa dan teks skrip *tercatat* di Activity Log, jadi tidak boleh memuat rahasia.
3. **SSH darurat yang sempit.** `infra/15_ssh.sh buka` membuka 22 hanya untuk IP publik kamu/32, dan IP privat atau aneh ditolak. `tutup` menghapusnya lagi. Pakai hanya untuk debug interaktif.

**Pertanyaan penguji yang mungkin muncul**

- "Kalau SSH ditutup, bagaimana kamu deploy atau memperbaiki server?"
  → Lewat Run Command: skrip dikirim lewat API Azure, dijalankan agen di VM, dan hasilnya dibaca lagi lewat API. Setiap pemanggilan tercatat di Activity Log, jadi ada jejak siapa melakukan apa. Untuk debug interaktif, 22 dibuka sementara hanya untuk satu IP, lalu ditutup lagi.
- "Apa kelemahan Run Command dibanding SSH?"
  → Tidak interaktif, ada jeda puluhan detik per panggilan, dan keluarannya dibatasi (sekitar 4 KB terakhir). Untuk deploy yang sudah terotomatisasi, itu tidak masalah.

## Persiapan demo: tautan demo APK (bahan rubrik jaringan)

**Yang harus bisa kamu jelaskan sendiri**

1. **Kenapa ada `/demo/undangan`.** Supaya analisis tautan bisa didemokan sungguhan tanpa APK berbahaya. `/demo/undangan` mengalihkan (302) ke `/demo/undangan.apk`, yang menjawab 200 dengan header `Content-Type: application/vnd.android.package-archive` dan **isi kosong** (`app/routes/demo.py`). Analisis tautan mengikuti redirect, membaca header, lalu memutuskan Bahaya. Ini bukti bahwa deteksinya lewat jaringan, bukan sekadar membaca ejaan URL.
2. **Aman karena mati secara bawaan.** Route hanya didaftarkan bila `DEMO_MODE=1` persis (`app/config.py`, `app/main.py`). Selain itu jawabannya 404. Pelindung SSRF tidak diberi pengecualian apa pun: aplikasi memeriksa alamat publiknya sendiri seperti situs lain, dan test membuktikan alamat lokal/privat dengan path yang sama tetap ditolak.

**Pertanyaan penguji yang mungkin muncul**

- "Tautan demo itu buatanmu sendiri, apa bedanya dengan penipuan sungguhan?"
  → Bagi aplikasi tidak ada bedanya: ia menelusuri redirect dan membaca header persis seperti pada situs penipu. Bedanya hanya isi file: tautan demo tidak mengirim satu byte pun, sedangkan situs penipu mengirim APK. Karena itu aplikasi tidak pernah mengunduh isinya.
- "Bagaimana kalau penipu tidak memakai header APK?"
  → Itu *cloaking*, dan saya akui sebagai keterbatasan. Masih ada lapisan lain: aturan teks `.apk`, model teks, dan sinyal domain (umur, TLS, redirect beda domain). Tetapi "tidak terdeteksi" tidak sama dengan aman.
