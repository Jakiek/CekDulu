---
layout: default
title: Model AI
---

# Model AI

Sumber angka: `ml/model/versi/20261202-f389b07b/metrics.json` (model pertama), `ml/model/versi/20261203-4fc3f148/metrics.json` (model kedua, versi aktif), `ml/data/pembagian.json`, `ml/data/uji_terpisah.json`, `ml/data/LISENSI.md`, `ml/README.md`, [Progres](progres.md). Angka dibulatkan dari berkas itu dan dilaporkan apa adanya. Target metrik **belum ditetapkan**. [Kembali ke beranda](index.md).

## Dataset dan lisensi

**Indonesian SMS Spam Dataset** (Rahmi dan Wibisono, v1.0, Agustus 2018), 3 kelas: normal, penipuan, promo.

| Hal | Isi | Sumber |
|---|---|---|
| Lisensi | CC BY-SA 4.0 (tertulis di `penjelasan.txt` dalam arsip dataset) | `ml/data/LISENSI.md` |
| Jumlah | 1.143 pesan: 569 normal, 335 penipuan, 239 promo | `ml/data/LISENSI.md` |
| Setelah dedup | 4 baris duplikat dibuang (berdasarkan teks sesudah praproses) | `metrics.json`, `duplikat_dibuang` |
| Contoh tambahan (latih saja) | 200 pesan modus baru ditulis ulang dari pola sumber resmi: 130 penipuan, 40 normal, 30 promo | `ml/data/LISENSI.md` |
| Set uji modus baru | 70 pesan terpisah, tidak pernah dipakai melatih: 45 penipuan, 15 normal, 10 promo | `metrics.json` |

Catatan:

- Berkas dataset **tidak di-commit** (repo publik dan dataset memuat nomor HP). Repo hanya berisi skrip unduh dan catatan lisensi.
- Contoh tambahan ditulis ulang dari pola berita dan situs resmi (BI, OJK, Polri, Komdigi, bank; daftar di `docs/riset/dataset.md` §4), **bukan** chat pribadi. Domain di dalamnya fiktif dan nomor HP berpola fiktif.
- Kewajiban CC BY-SA 4.0: atribusi dan ShareAlike. Berkas model dianggap karya turunan dan dibagikan dengan lisensi yang sama. Penafsiran ini **belum diverifikasi** oleh pemilik repo atau dosen (`ml/data/LISENSI.md`).
- Dataset berasal dari 2018. Modus seperti APK kurir, QRIS palsu, dan judi online belum dikenalnya; itu sebabnya ada contoh tambahan dan set uji terpisah.

## Praproses, fitur, dan algoritma

Praproses yang sama dipakai untuk latih dan inferensi (`app/ml/praproses.py`): huruf kecil; URL menjadi `urltoken`; nomor telepon Indonesia menjadi `phonetoken`; angka lain (termasuk `Rp50.000` dan `50rb`) menjadi `numtoken`; spasi dirapikan; **tanpa stemming**.

- **Fitur:** TF-IDF kata (1–2 gram) digabung TF-IDF karakter (3–5 gram), `min_df=2` supaya potongan unik (nama, nomor) tidak masuk kosakata model.
- **Kandidat:** Multinomial Naive Bayes, Logistic Regression, dan LinearSVC, dibandingkan dengan 5-fold cross-validation **hanya pada data latih**.
- **Kriteria pemilihan** (`metrics.json`): F1 macro rata-rata CV tertinggi; jika selisih dengan yang tertinggi 0,01 atau kurang, pilih recall kelas penipuan rata-rata CV tertinggi.
- **Hasil pemilihan:** kedua versi memilih **LinearSVC**, dibungkus `CalibratedClassifierCV` (sigmoid, 5 lipatan) supaya angka keyakinan masuk akal.
- **Penjelasan:** kata pemicu diambil dari kontribusi (koefisien × nilai TF-IDF) terbesar ke kelas yang diprediksi, dan hanya ditampilkan jika model menebak penipuan.

Hasil 5-fold CV (data latih saja), F1 macro rata-rata:

| Algoritma | Model pertama | Model kedua |
|---|---|---|
| Multinomial NB | 0,944 | 0,907 |
| Logistic Regression | 0,942 | 0,925 |
| **LinearSVC** (dipilih) | **0,949** | **0,945** |

## Test set terkunci

- Dikunci **2 Desember 2026** dari dataset asli saja (keputusan pemilik): 228 pesan (114 normal, 67 penipuan, 47 promo), pembagian stratified dengan seed 42.
- Dibagi **sebelum** apa pun dilakukan; berkasnya (`ml/data/pembagian.json`) hanya menyimpan hash SHA-256, bukan teks, dan perubahannya hanya boleh menambah.
- Contoh tambahan dan laporan pengguna bertanda "hanya latih" dan tidak pernah masuk test set.
- Near-duplikat antara test set dan data latih (kosinus TF-IDF karakter ≥ 0,9): 10 dari 228 (4,4%) pada model pertama dan 9 dari 228 (3,9%) pada model kedua. Angka ini menunjukkan metrik di bawah mungkin sedikit optimistis.
- Test set sudah dievaluasi **3 kali** secara total (`jumlah_evaluasi_test` di `pembagian.json`). `metrics.json` model pertama mencatat 1 dan model kedua 2, karena dicatat saat tiap model dilatih. Makin sering test set dilihat, makin kurang bermakna.

## Metrik kedua versi

Test set terkunci (228 pesan, sama untuk kedua versi, `hash_test_set` identik):

| Versi | Latih | Akurasi | F1 macro | Penipuan tertangkap |
|---|---|---|---|---|
| `20261202-f389b07b` (model pertama) | 911 | 0,947 | **0,935** | 62 dari 67 |
| `20261203-4fc3f148` (model kedua, **aktif**) | 1.111 | 0,939 | **0,922** | 62 dari 67 |

Per kelas (F1) dan confusion matrix (baris = label benar, kolom = tebakan; urutan normal, penipuan, promo):

| | F1 normal | F1 penipuan | F1 promo | Matriks |
|---|---|---|---|---|
| Model pertama | 0,978 | 0,932 | 0,896 | [111, 1, 2], [1, 62, 4], [1, 3, 43] |
| Model kedua | 0,978 | 0,925 | 0,863 | [111, 0, 3], [1, 62, 4], [1, 5, 41] |

Pada test set 2018, model kedua **sedikit lebih rendah** (F1 macro turun 0,013): promo yang ditebak penipuan naik dari 3 ke 5, dan normal yang ditebak promo dari 2 ke 3. Jumlah penipuan yang tertangkap tetap 62 dari 67.

### Set uji modus baru (dilaporkan terpisah)

70 pesan modus baru yang ditulis oleh penulis terpisah dari contoh latih dan tidak pernah dipakai melatih. Near-duplikat ke data latih: 0%.

| Versi | Recall penipuan | Akurasi |
|---|---|---|
| Model pertama | 0,356 | 0,457 |
| **Model kedua** | **0,956** (43 dari 45) | 0,871 |

Model kedua pada set ini: F1 macro 0,839; matriks [10, 5, 0], [1, 43, 1], [0, 2, 8]. Kelompok APK (kurir, undangan, tagihan), investasi, lowongan, dan QRIS palsu terdeteksi semua; judi online 5 dari 6; APK lain 1 dari 2.

Angka model pertama pada set ini (recall penipuan 0,356, 16 dari 45; akurasi 0,457) hanya tercatat di dokumen ini, tidak di berkas yang bisa dibaca mesin. Set ini dievaluasi 2 kali (`ml/data/uji_terpisah.json`), satu kali di antaranya untuk model pertama sebagai pembanding.

**Keputusan memakai model kedua:** keputusan pemilik 3 Desember 2026, sebagai pengecualian sadar atas aturan "aktifkan hanya jika tidak lebih buruk". F1 test 2018 turun, tetapi penipuan yang tertangkap tetap 62 dari 67, dan recall modus baru naik dari 0,356 ke 0,956.

## Keterbatasan

- **7 dari 25 pesan sah keliru dianggap penipuan** pada set modus baru (5 dari 15 normal dan 2 dari 10 promo). Yang sering salah: pesan sah tentang undangan (2 dari 4), lowongan (2 dari 4), kurir, QRIS, dan tagihan (masing-masing 1). Artinya pengguna bisa melihat peringatan pada pesan yang sebenarnya sah.
- Set uji ditulis oleh pihak yang sama dengan contoh latih modus yang sama, dengan pola bahasa mirip, sehingga angkanya cenderung **optimistis** dan tidak mewakili pesan penipuan di dunia nyata.
- Set uji kecil (70 pesan): satu contoh menggeser persentase banyak.
- Dataset dasar berumur sejak 2018 dan berbasis SMS; pesan WhatsApp dan modus terbaru mungkin berbeda.
- Pesan tanpa kata (hanya tautan) tidak dinilai model teks.
- Notebook EDA dan perbandingan model: [`ml/notebooks/CekDulu_EDA_dan_Model.ipynb`](../ml/notebooks/CekDulu_EDA_dan_Model.ipynb) ([Buka di Colab](https://colab.research.google.com/github/Jakiek/CekDulu/blob/main/ml/notebooks/CekDulu_EDA_dan_Model.ipynb)); test set tidak dievaluasi ulang di sana.
- Hasil model hanyalah bantuan, bukan kepastian; aplikasi menampilkan disclaimer di setiap hasil.

## Siklus umpan balik dan versi model (P3)

```
Laporan pengguna --> Admin setujui --> data_latih_tambahan
      (teks tersamarkan)                    |
                                            v
        python -m ml.ekspor_laporan --> ml/data/laporan_disetujui.csv (lokal, tidak di-commit)
                                            |
                                            v
        python -m ml.train --> versi baru di ml/model/versi/<versi>/
                                            |
                                            v
        python -m app.tugas.daftarkan_model --> baris versi_model (belum aktif)
                                            |
                                            v
        /admin/model: bandingkan dengan versi aktif --> aktifkan
```

- Pelatihan dijalankan pengembang dari terminal; **tidak ada pelatihan otomatis di server**.
- Setiap versi punya folder sendiri (`model.joblib` dan `metrics.json`) dan tidak ditimpa. Versi yang dipakai aplikasi diambil dari baris `versi_model.aktif` di PostgreSQL, dicek ulang paling sering tiap 15 detik, sehingga ganti versi tidak butuh restart.
- Dua versi hanya **sebanding** jika `hash_test_set` sama. Halaman Admin Model menandai lebih baik atau lebih buruk (dengan selisih) atau "tidak sebanding", dan mengaktifkan versi yang lebih buruk butuh centang konfirmasi yang diperiksa ulang server.
- Teks yang diekspor disamarkan ulang dari DB, dan laporan yang tidak terpakai (bentrok label atau teksnya sudah di test set) tidak ditandai dipakai.
- **Status:** alur ini diuji ujung ke ujung di test integrasi, dan pergantian dua versi sudah dicoba di browser lokal. **Belum pernah** ada pelatihan ulang dengan laporan sungguhan. Pemilik belum memutuskan soal privasi artefak model berbasis laporan (kosakata TF-IDF bisa memuat potongan teks pengguna) sebelum model semacam itu di-commit.
