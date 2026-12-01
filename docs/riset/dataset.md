# Riset: dataset SMS penipuan berbahasa Indonesia dan sumber pola modus

Placeholder: rancangan §4 "Data" dan §13 ("lisensi dan jumlah per kelas dataset; sumber pola modus baru").
Tanggal akses semua sumber: 1 Des 2026.
Status keseluruhan: **dataset A terverifikasi dari berkas asli** (1 Des 2026, lihat §6). Sumber modus: sebagian terverifikasi. Lisensi dan jumlah per kelas dataset utama baru terverifikasi lewat sumber sekunder (repo GitHub yang mengutip), karena berkas ZIP asli tidak bisa dibuka dari alat riset. Placeholder tetap terbuka sampai pemilik membuka ZIP dan membaca `penjelasan.txt` serta menghitung label sendiri.

## 1. Kandidat dataset

| # | Dataset | URL | Pemilik | Lisensi | Format | Total dan per kelas | Kode label | Tahun | Catatan kualitas | Akses |
|---|---|---|---|---|---|---|---|---|---|---|
| A | **Indonesian SMS Spam Dataset** (Rahmi dan Wibisono). Rujukan rancangan | Blog: https://yudiwbs.wordpress.com/2018/08/05/dataset-klasifikasi-bahasa-indonesia-sms-spam-klasifikasi-teks-dengan-scikit-learn ; unduh: http://bit.ly/yw_sms_spam_indonesia (Google Drive: https://drive.google.com/file/d/1-stKadfTgJLtYsHWqXhGO3nTjKVFxm_Q/view) | Yudi Wibisono (dibuat mahasiswanya, Ferdila Rahmi, UPI, dan diterbitkan dengan izinnya) | Blog primer: "dengan lisensi creative commons", versi tidak disebut. **CC BY-SA 4.0** menurut dua repo GitHub (sekunder): https://github.com/agustinustheo/indonesian-sms-spam-filtering dan https://github.com/nath2006/nlp-spam-detector (yang kedua menyebut sumbernya berkas `penjelasan.txt` di dalam ZIP). [belum terverifikasi: teks lisensi di dalam ZIP belum dibaca langsung] | ZIP berisi CSV (`dataset_sms_spam_v1.csv`); kolom `Teks` dan `label` (gist: https://gist.github.com/agtbaskara/a1a7017027cc1df9d35cf06e1e5575b7) | Total **1.143** (blog primer: "Jumlah instances ada 1143"). Per kelas (sekunder, repo agustinustheo): **569 normal, 335 penipuan, 239 promo**; jumlahnya 1.143. Blog tidak memuat jumlah per kelas. | Blog tidak menyebut kode numerik. Tutorial Fedora Magazine (https://fedoramagazine.org/spam-classification-with-ml-pack/): 0 = normal, 1 = penipuan, 2 = promo. Gist v2 memakai label teks `normal`/`penipuan`/`promo`. [belum terverifikasi: versi v1 vs v2 bisa berbeda skema] | Blog 5 Agu 2018; penelitian asal 2016 | Repo agustinustheo menyebut pesan yang sama sering muncul lebih dari sekali (duplikat) di korpusnya sendiri; untuk dataset A [belum terverifikasi: tingkat duplikat]. Gist menunjukkan campuran bahasa Indonesia, sedikit Inggris dan bahasa daerah. [belum terverifikasi: ada tidaknya data pribadi yang terlihat; periksa sendiri sebelum dipakai] | 1 Des 2026 |
| B | **Korpus SMS agustinustheo** (ham/promo/spam), dari makalah EIConCIT 2021 | https://github.com/agustinustheo/indonesian-sms-spam-filtering (folder `training_script/corpus/sms_corpus/`) | Agustinus Theodorus dkk. (Theodorus, Prasetyo, Hartono, Suhartono), BINUS | Repo: "CC BY-SA 4.0" (sama dengan dataset eksternal) | Teks, satu baris `label<%>teks`; berkas `data.txt` | `data.txt` **4.125**: 2.323 ham, 1.382 promo, 420 spam. Ada sampel seimbang 420 per kelas. | 0 = ham, 1 = promo, 2 = spam. **Kode berbeda dari dataset A.** | Dikumpulkan sejak Okt 2018; makalah 2021 (DOI 10.1109/EIConCIT50028.2021.9431859) | Nomor telepon, e-mail, dan nomor rekening panjang disamarkan (skrip `anonymise_corpus.py`). Duplikat sering muncul (menurut README). Kelas "spam" hanya 420, sehingga kelas penipuan tipis. Dari ponsel penulis: sumber pribadi, tetapi sudah disamarkan; kebijakan proyek (tanpa chat pribadi sungguhan) perlu dipertimbangkan pemilik. | 1 Des 2026 |
| C | **ManualSMSSpamDetectionDataset** | https://github.com/spacegoalex/ManualSMSSpamDetectionDataset | spacegoalex | **Tidak tercantum** | CSV (`sms_spam.csv`) | [belum terverifikasi: jumlah tidak dinyatakan] | Biner: spam = 1, ham = 0. **Bukan 3 kelas.** | [belum terverifikasi] | Ham berasal dari komunikasi pribadi (SMS dan WhatsApp), jadi berisiko data pribadi. Tanpa lisensi berarti tidak boleh disalin ke repo. | 1 Des 2026 |
| D | BINUS/IEEE (Tandra dkk. 2022): "we also published the SMS dataset in Bahasa" | https://international.binus.ac.id/computer-science/?p=2917 ; IEEE: https://ieeexplore.ieee.org/document/9532503 | Tandra, Yowen, Tanjaya, Santoso, Qomariyah | [belum terverifikasi: tidak tercantum di halaman] | [belum terverifikasi] | [belum terverifikasi] | Abstrak membahas spam vs bukan spam (biner) | 2022 | Tidak ada tautan unduhan di halaman yang dibuka. Tidak dipakai sebagai kandidat. | 1 Des 2026 |

Tidak terverifikasi dan tidak dipakai: halaman Kaggle "Spam Dataset Indonesia" (https://www.kaggle.com/datasets/raflyahmadzainur/spam-dataset-indonesia). Halaman tidak bisa dibaca; ringkasan pencarian menyebut `spam.csv` biner dan mirip hasil terjemahan email, jadi bukan 3 kelas. [belum terverifikasi]

Catatan konflik angka: sebuah makalah (UMS, https://journals.ums.ac.id/index.php/khif/article/download/17995/7957) disebut dalam ringkasan pencarian memakai 1.469 SMS (normal 537, penipuan 334, iklan 598) dari kuesioner dan Kaggle. PDF tidak bisa dibaca, jadi angka ini [belum terverifikasi] dan tidak sama dengan dataset A (1.143). Rancangan menyebut Kaggle ±1.100–1.500; kemungkinan itu merujuk ke salinan dataset A atau kombinasi, tetapi belum bisa dipastikan.

## 2. Boleh tidaknya dipakai

- Jika lisensi benar CC BY-SA 4.0 (https://creativecommons.org/licenses/by-sa/4.0/): boleh disalin, diubah, dan dipublikasikan, termasuk di GitHub publik dan untuk kuliah, dengan syarat (1) atribusi (nama pemilik, tautan sumber, lisensi, tanda bahwa ada perubahan), dan (2) hasil turunan, termasuk dataset gabungan dengan contoh tambahan, dibagikan dengan lisensi sama (ShareAlike). Ini penafsiran saya atas ketentuan umum CC BY-SA, bukan nasihat hukum. [belum terverifikasi: penafsiran perlu dikonfirmasi pemilik/dosen]
- Karena versi CC dan teks lisensi aslinya belum dibaca dari ZIP, saran: **unduh ulang lewat skrip** (`ml/data/` berisi skrip unduh dan `LISENSI.md`, bukan berkas data), sampai pemilik membuka ZIP dan memastikan `penjelasan.txt`. Setelah terkonfirmasi CC BY-SA 4.0, menyimpan salinan di repo boleh dengan atribusi dan lisensi sama untuk data turunan. Catatan: tautan Google Drive/bit.ly bisa mati; ini alasan lain untuk menyimpan salinan setelah lisensi pasti.
- Contoh tambahan yang ditulis sendiri: lisensinya milik pemilik repo; jika digabung ke data A dan diterbitkan, data gabungan wajib CC BY-SA. Pisahkan berkas supaya lisensi kode (repo) dan data tidak tercampur.
- Dataset C tanpa lisensi: jangan disimpan di repo.

## 3. Rekomendasi

**Dataset utama: A (Rahmi dan Wibisono, 1.143 SMS).**
- Satu-satunya yang cocok persis dengan skema rancangan (normal/penipuan/promo), dan rujukan rancangan sendiri.
- Pemilik jelas dan lisensi Creative Commons dinyatakan di blog primer; versi 4.0 BY-SA muncul di dua sumber sekunder.
- Kecil (1.143), sehingga mudah dicek manual dan cukup untuk TF-IDF + model klasik. Kelas promo (239) dan penipuan (335) cukup kecil, jadi laporkan metrik per kelas dan pakai pembagian stratifikasi.
- Dataset B (4.125, ham/promo/spam) bisa jadi tambahan hanya jika pemilik menyetujui; skemanya tidak sama (kode label berbeda dan "spam" hanya 420), serta berasal dari ponsel penulis. Untuk laporan, jelaskan bila memakainya.
- Hapus duplikat sebelum membagi data latih dan uji; uji deteksi data pribadi sebelum disimpan di repo.

## 4. Sumber pola modus (untuk ditulis ulang, bukan disalin)

Semua kutipan di bawah ≤15 kata. "Dibuka" berarti halaman benar-benar dibuka dan dibaca; "dari hasil pencarian" berarti halaman tidak bisa dibuka dan isinya hanya dari ringkasan mesin pencari, jadi [belum terverifikasi].

| Modus | Sumber (penerbit, tanggal) | URL | Pola dalam satu kalimat | Status |
|---|---|---|---|---|
| APK kurir | BCA, 14 Des 2022 | https://www.bca.co.id/en/informasi/awas-modus/2022/12/14/10/11/waspadai-penipuan-dengan-modus-kurir-paket-yang-mengirimkan-file-apk | Pelaku menyamar sebagai kurir, mengirim berkas lewat WhatsApp atau e-mail yang ternyata APK berisi malware pencuri data perbankan ("a malicious APK file, which is very dangerous to open and install"). | Dibuka |
| APK kurir | Komdigi (hoaks) | https://www.komdigi.go.id/berita/berita-hoaks/detail/hoaks-pesan-whatsapp-mengatasnamakan-kurir-pengiriman-paket | Pesan WhatsApp "kurir" meminta konfirmasi pesanan dengan memasang APK dinyatakan hoaks. | Dari hasil pencarian (halaman 403); [belum terverifikasi: tanggal dan isi] |
| APK undangan | Polres Bantul, Polri (Okt 2024 menurut ringkasan) | https://jogja.polri.go.id/bantul/tribrata-news/online/detail/cara-menghindari-penipuan-modus-undangan-apk.html | Undangan pernikahan digital dikirim sebagai tautan atau berkas APK yang meminta izin SMS dan akses lain. | Dari hasil pencarian (galat sertifikat); [belum terverifikasi] |
| APK tagihan/tilang/panggilan | Korlantas Polri | https://korlantas.polri.go.id/waspada-penipuan-dan-peretasan-berkedok-kirim-surat-tilang-via-wa-berformat-apk/ | Surat tilang atau panggilan dikirim lewat WhatsApp berformat APK; Korlantas menegaskan tilang tidak dikirim lewat WA. | Dari hasil pencarian (galat sertifikat); [belum terverifikasi: tanggal] |
| APK (umum) | OJK, buklet "Waspada Penipuan Mengintai Kita, Ayo Lawan dan Hindari!" | https://www.ojk.go.id/id/berita-dan-kegiatan/info-terkini/Documents/Pages/Booklet-Waspada-Penipuan-Scam-OJK/Booklet%20Waspada%20Penipuan%20Mengintai%20Kita%2c%20Ayo%20Lawan%20dan%20Hindari%21.pdf | Buklet resmi OJK memuat modus penawaran kerja, investasi, dan lainnya. | PDF tidak terbaca; metadata terakhir diubah 12 Agu 2026. [belum terverifikasi: isi]. Bacalah manual oleh pemilik. |
| QRIS palsu | Bank Indonesia, siaran pers No. 25/93/DKom, 11 Apr 2023 | https://www.bi.go.id/id/publikasi/ruang-media/news-release/Pages/sp_259323.aspx | QRIS merchant (kasus rumah ibadah) diganti pihak tidak berwenang sehingga uang masuk ke rekening pelaku; publik diminta mencocokkan nama merchant di aplikasi. | Dibuka |
| QRIS, bukti bayar palsu | Bank Indonesia, Cerita BI, 11 Nov 2026 | https://www.bi.go.id/id/publikasi/ruang-media/cerita-bi/Pages/cara-memastikan-pembayaran-qris-benar-benar-masuk.aspx | Pembeli menunjukkan bukti transfer hasil suntingan atau AI; "Bukti transfer yang ditunjukkan di layar ponsel sejatinya hanyalah gambar." | Dibuka |
| Lowongan kerja palsu | BCA, 10 Feb 2025 | https://www.bca.co.id/id/informasi/awas-modus/2025/02/10/09/55/Tips-Menghindari-Lowongan-Kerja-Palsu-yang-Mengincar-Data-Pribadi | Syarat sangat mudah dan gaji tidak wajar, lalu pelamar diminta nomor kartu, OTP, CVV, dan kata sandi. | Dibuka |
| Lowongan kerja paruh waktu | OJK/Satgas PASTI, 21 Mar 2025 | https://ojk.go.id/id/berita-dan-kegiatan/info-terkini/Pages/Satgas-PASTI-Blokir-536-Entitas-Ilegal-di-Januari-Februari-2025.aspx | Tawaran kerja paruh waktu masuk daftar modus yang diperingatkan (kutipan: "Penawaran kerja paruh waktu"). | Dibuka |
| Lowongan kerja paruh waktu dan investasi | OJK/Satgas PASTI, 15 Nov 2025 | https://ojk.go.id/id/berita-dan-kegiatan/info-terkini/Pages/Satgas-PASTI-Imbau-Masyarakat-Waspadai-Penipuan-Menggunakan-AI.aspx | Penawaran investasi dan kerja paruh waktu meniru entitas berizin; pelaku juga memakai tiruan suara dan wajah (deepfake). | Dibuka |
| Investasi bodong | OJK/Satgas PASTI, 21 Mar 2025 | (URL sama dengan baris 21 Mar 2025 di atas) | "Tawaran investasi ilegal yang menjanjikan keuntungan besar dalam waktu singkat". | Dibuka |
| Judi online | Kemkomdigi, siaran pers 11 Nov 2024 | https://infopublik.id/kategori/siaran-pers/884970/siaran-pers-tiga-hari-kemkomdigi-blokir-94720-konten-judol-publik-agar-hati-hati | Judi online disebar lewat grup WhatsApp dan Telegram serta tautan yang disamarkan dalam konten hiburan dan giveaway palsu; SMS tidak disebut. | Dibuka |
| Judi online | Kemkomdigi, siaran pers 29 Jun 2026 | https://infopublik.id/kategori/siaran-pers/976515/siaran-pers-kemkomdigi-bongkar-modus-baru-judi-online-jaringan-internasional-serbu-kolom-komentar-media-sosial | Bot memantau akun berinteraksi tinggi lalu membanjiri kolom komentar dengan promosi judi; kata kunci dan tagar terus diganti untuk menghindari moderasi. | Dibuka |
| Judi online lewat SMS blast | Kominfo, dilaporkan detik.com (sumber sekunder) | https://finance.detik.com/berita-ekonomi-bisnis/d-6832252/kominfo-ungkap-modus-licik-tawaran-judi-online-lewat-sms-blast | Tawaran judi dikirim lewat SMS massal, sering malam sebelum pertandingan bola. | Belum terverifikasi: hanya media; cari rilis Kominfo aslinya jika dipakai. |

Kanal pelaporan yang muncul di sumber (untuk placeholder §13 kanal pelaporan, bukan bagian pertanyaan ini): sipasti.ojk.go.id, OJK 157, WhatsApp 081157157157 (ringkasan pencarian atas rilis OJK Mei 2026), iasc.ojk.go.id, BI Contact Center 131. [belum terverifikasi: dibuka langsung].

## 5. Hal yang belum terverifikasi (ringkas)

1. Teks lisensi di dalam ZIP dataset A (CC BY-SA 4.0 hanya dari repo sekunder; blog hanya menulis "creative commons").
2. Jumlah per kelas 569/335/239 (sekunder) dan pemetaan kode 0/1/2 untuk versi v1 (hanya dari tutorial Fedora). Hitung sendiri dari CSV.
3. Tingkat duplikat dan data pribadi di dataset A.
4. Kaggle "Spam Dataset Indonesia" dan makalah UMS 1.469 SMS: halaman/PDF tidak terbaca.
5. Isi buklet OJK, halaman Komdigi (403), Korlantas dan Polres Bantul (galat sertifikat).
6. Data kasus resmi APK dan QRIS palsu (placeholder lain di §13) tidak dicakup di sini.


## 6. Verifikasi berkas asli (orchestrator, 1 Des 2026, atas izin pemilik)

- Unduhan: `https://drive.google.com/uc?export=download&id=1-stKadfTgJLtYsHWqXhGO3nTjKVFxm_Q` (target dari `bit.ly/yw_sms_spam_indonesia`). ZIP 52.848 byte, SHA-256 `8f666e86de36fc840f53303414c45399099c17358b30b4531c46a434d31f1f18`.
- `penjelasan.txt` di dalam ZIP berisi:
  - lisensi https://creativecommons.org/licenses/by-sa/4.0/;
  - versi 1.0 (Agt 2018);
  - label 0 = sms normal, 1 = fraud/penipuan, 2 = promo;
  - jumlah 1.143 (569 / 335 / 239);
  - catatan bahwa nama diganti "nama1";
  - sitasi Rahmi & Wibisono (2016).
- Hitungan langsung dari `dataset_sms_spam_v1.csv`: header `Teks,label`, 1.143 baris, label 569 / 335 / 239, 1 duplikat persis, dan 151 baris dengan pola nomor HP.
- Dengan ini, placeholder §4/§13 "lisensi dan jumlah per kelas dataset" terjawab. Sumber pola modus (§4) tetap seperti di atas.
