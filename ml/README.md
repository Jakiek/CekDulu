# ml: pipeline data dan model

Pipeline latih/evaluasi klasifikasi pesan (normal, penipuan, promo). Rancangan: `docs/rancangan/CekDulu_Senpro.md` §4.
Jalankan dari akar repo, di virtualenv Python 3.12 atau container.

Notebook EDA, perbandingan 3 model (5-fold CV), dan confusion matrix: `ml/notebooks/CekDulu_EDA_dan_Model.ipynb`
([Buka di Colab](https://colab.research.google.com/github/Jakiek/CekDulu/blob/main/ml/notebooks/CekDulu_EDA_dan_Model.ipynb)).
Notebook hanya membaca `metrics.json` untuk test set terkunci dan tidak mengubah `ml/data` maupun `ml/model`.

## Urutan kerja

1. Unduh dataset sendiri (setelah lisensi dikonfirmasi, lihat `data/LISENSI.md`). `data/unduh.py` hanya
   skrip bantu; URL diberikan lewat argumen dan skrip ini tidak dijalankan otomatis. Perlindungannya:
   hanya http/https (juga pada redirect), batas 50 MB (berkas `.part` dihapus bila terlewati atau gagal),
   dan SHA-256 hasil dicetak.
2. Tulis `ml/data/konfigurasi.json` (atau pakai `--csv` untuk satu berkas). **Peta label tidak ditulis di
   kode** karena kode label dataset asli belum terverifikasi:

   ```json
   {
     "sumber": [
       {
         "path": "ml/data/raw/dataset.csv",
         "kolom_teks": "<nama kolom teks>",
         "kolom_label": "<nama kolom label>",
         "peta_label": {"<kode mentah>": "normal", "<kode mentah lain>": "penipuan"}
       }
     ]
   }
   ```

   Label mentah yang tidak ada di peta menghentikan proses dengan pesan yang jelas.
   Sumber dengan `"opsional": true` dilewati jika berkasnya tidak ada (sumber wajib yang hilang tetap
   error); dipakai untuk `laporan_disetujui.csv` (lihat "Siklus umpan balik"). Sumber dengan
   `"hanya_latih": true` (boolean, bawaan false) tidak pernah menjadi kandidat test set, baik saat
   `--buat-pembagian` maupun `--perluas-uji`: contohnya selalu latih dan hash-nya dicatat ke
   `hash_latih`. Tanda ini menempel pada tiap contoh, bukan pada nama berkas, dan bertahan lewat dedup
   (teks yang sama dengan contoh sumber lain tetap hanya-latih).
3. **Kunci test set sekali**, setelah data awal lengkap. Sumber bertanda `"hanya_latih": true`
   (`contoh_tambahan.csv` dan `laporan_disetujui.csv`) tidak pernah masuk test set:
   `python -m ml.train --konfigurasi ml/data/konfigurasi.json --buat-pembagian`
   Tanpa `--buat-pembagian` dan tanpa `pembagian.json`, `ml.train` berhenti dengan error. Berkas yang
   sudah ada tidak pernah ditimpa. Data yang baru ditambahkan setelah kunci masuk latih.
4. Latih ulang (memakai kunci yang ada): `python -m ml.train --konfigurasi ml/data/konfigurasi.json`.
   Hasilnya ditulis ke `ml/model/versi/<versi>/` (lihat "Berkas keluaran"); versi yang sudah ada tidak
   ditimpa.
5. Evaluasi ulang: `python -m ml.evaluate --konfigurasi ml/data/konfigurasi.json [--versi <versi>]
   [--min-f1 <ambang>]`. Tanpa `--versi` yang dievaluasi adalah versi terbaru di `ml/model/versi/`.
6. Daftarkan versi baru ke DB dan bandingkan di halaman Admin Model (lihat "Versi model" dan
   "Siklus umpan balik").

## Perilaku `ml.train`

| Opsi | Efek |
|---|---|
| `--buat-pembagian` | Bagi stratified (seed dan rasio dari `--seed`, `--rasio-uji`) dan tulis `pembagian.json`. Sekali saja. |
| `--perluas-uji` | Contoh baru (hash belum dikenal) dari sumber **biasa** dibagi stratified per kelas dengan seed dan rasio yang tersimpan; sebagian ditambahkan ke test set. Hanya menambah: contoh lama tidak pernah dipindah, `versi_kunci` naik 1. Contoh dari sumber `hanya_latih` (laporan pengguna, `contoh_tambahan.csv`) tidak pernah ikut; jika semua contoh baru hanya-latih, test set, `hash_test_set`, dan `versi_kunci` tidak berubah. Model lama tidak lagi sebanding dengan test set baru; latih ulang. |
| `--versi <nama>` | Nama versi (bawaan `YYYYMMDD-<8 heksa hash dataset>`). Harus lolos `[A-Za-z0-9][A-Za-z0-9_-]{0,63}`; nama lain (titik, garis miring, `..`) ditolak sebelum menyentuh disk. |
| `--keluaran-model <folder>` | Tulis `model.joblib` dan `metrics.json` ke folder itu, bukan ke `ml/model/versi/<versi>/`. Folder yang sudah berisi salah satu berkas itu ditolak (tidak ditimpa), sama seperti jalur bawaan; pengecekannya terjadi sebelum CV dan sebelum `pembagian.json` baru ditulis. |
| `--dir-versi <folder>` | Folder induk versi (bawaan `ml/model/versi`); dipakai bila tanpa `--keluaran-model`. |
| `--tanpa-test` | Eksperimen: hanya CV, test set tidak dievaluasi, tidak ada model atau `metrics.json` yang ditulis, `pembagian.json` tidak diubah. Hasil CV dicetak sebagai JSON. Tidak bisa bersama `--perluas-uji`. |

Tanpa `--perluas-uji`, contoh baru masuk latih dan dicatat sebagai latih di `pembagian.json`, supaya
perluasan berikutnya tidak memindahkan contoh yang sudah pernah dipakai melatih model.

**Konflik label.** Jika baris baru berteks sama dengan contoh di test set tetapi berlabel lain, baris
baru dibuang (contoh di test set menang), muncul peringatan, dan jumlahnya dicatat di
`konflik_dengan_uji_dibuang` pada `metrics.json`. Pelatihan tidak berhenti.

## Pencegahan kebocoran data

- Urutan: muat -> dedup (berdasarkan teks-praproses) -> bagi stratified -> kunci test set -> baru
  perbandingan model. CV 5-fold hanya memakai data latih, dan TF-IDF dilatih ulang di setiap lipatan.
- `pembagian.json` memuat hash SHA-256 teks-praproses dan label contoh uji (tanpa teks), daftar hash
  contoh latih, `versi_kunci`, `versi_praproses`, seed, rasio, dan `jumlah_evaluasi_test`. File ini
  **di-commit**. Setiap perubahan lewat `perbarui_pembagian`, yang menolak perubahan selain
  penambahan.
- Jika ada contoh test set yang hilang dari data, pelatihan berhenti dengan error.
- **Versi praproses.** `VERSI_PRAPROSES` (di `app/ml/praproses.py`) harus dinaikkan setiap kali keluaran
  `praproses` berubah. Jika berbeda dari yang tersimpan di `pembagian.json` atau di bundle model, pesannya
  "versi praproses berubah" (bukan "data berubah"), karena hash test set dan fitur model tidak lagi sesuai.
- Untuk membagi ulang dengan sengaja (misalnya dataset berganti), hapus `pembagian.json` secara
  manual dan catat alasannya. Metrik lama tidak boleh dibandingkan dengan yang baru.
- **Penghitung evaluasi.** `jumlah_evaluasi_test` naik setiap kali test set dievaluasi lewat `ml.train`
  atau `ml.evaluate`, dan dicatat di `metrics.json`. Makin sering test set dilihat, makin kurang bermakna
  ia sebagai ukuran tak bias; pilih model dengan CV, bukan dengan test set.
- **Near-duplicate.** `metrics.json` memuat `near_duplikat_uji`: persentase contoh uji yang kosinus TF-IDF
  karakternya dengan contoh latih terdekat >= 0,9. Hanya laporan; pembagian tidak diubah. Angka tinggi
  berarti test set terlalu mirip data latih dan metrik terlalu optimistis.
- `metrics.json` dihasilkan apa adanya dari test set terkunci; satu kali evaluasi per pelatihan.
  Target metrik belum ditetapkan (rancangan §4 dan §13).

## Set uji terpisah

**Tujuan.** Test set utama dikunci dari dataset asli saja. Contoh tambahan yang ditulis sendiri
(modus baru: APK, lowongan palsu, investasi, judi online, QRIS palsu) masuk **latih** lewat `sumber`.
Kemampuan model pada modus itu diukur dengan set uji yang ditulis tersendiri dan dilaporkan
**terpisah**; metrik test set utama tidak berubah karenanya.

**Konfigurasi.** Kunci opsional `uji_terpisah` di `konfigurasi.json` (tanpa kunci, perilaku lama
tidak berubah dan tidak ada berkas tambahan):

```json
{
  "sumber": [ ... ],
  "uji_terpisah": [
    {
      "nama": "modus_baru",
      "path": "ml/data/uji_modus_baru.csv",
      "kolom_teks": "teks",
      "kolom_label": "label",
      "kolom_kelompok": "modus",
      "peta_label": {"<kode mentah>": "normal", "<kode lain>": "penipuan"}
    }
  ]
}
```

`kolom_kelompok` opsional (rincian per modus). Kolom CSV lain, termasuk di berkas `sumber`
(mis. `modus`, `sumber`), diabaikan. `nama` harus unik; ia menjadi kunci di `metrics.json` dan
`uji_terpisah.json`. Mode `--csv` tidak punya set terpisah.

**Aturan isolasi.**

- Isi set tidak pernah masuk latih, CV, fit TF-IDF, kalibrasi, maupun `pembagian.json`, dan tidak
  terpengaruh `--buat-pembagian` atau `--perluas-uji`.
- Dedup di dalam set memakai hash teks-praproses yang sama dengan pipeline: teks sama berlabel sama
  dipertahankan sekali (jumlah dibuang di `duplikat_dibuang`); teks sama berlabel berbeda
  menghentikan proses.
- Contoh yang hash-nya sama dengan contoh latih, baris sumber (termasuk yang dibuang saat dedup), atau
  test set utama menghentikan proses dengan error yang menyebut nama set, jumlah, dan nomor baris
  CSV (nomor baris fisik; header = baris 1). Tidak ada yang dibuang diam-diam. Pemeriksaan ini jalan
  sebelum CV.
- **Pemulihan jika `--buat-pembagian` berhenti karena tumpang tindih.** `pembagian.json` sudah
  terlanjur ditulis sebelum pemeriksaan (isinya hanya data utama dan tetap sah), dan tidak ada model
  atau jejak yang ditulis. Perbaiki set (hapus atau tulis ulang contoh yang disebut di pesan error),
  lalu jalankan ulang **tanpa** `--buat-pembagian`. Dengan `--buat-pembagian` lagi, ditolak karena
  berkas sudah ada. Pesan error menyebut langkah ini.
- `ml.train` mengevaluasi set sekali, setelah model akhir dilatih; `ml.evaluate` mengevaluasinya
  juga. `--tanpa-test` tidak memuat dan tidak mengevaluasinya.

**Membaca hasil.** `metrics.json["uji_terpisah"][nama]`:

| Kunci | Isi |
|---|---|
| `jumlah_per_kelas` | jumlah contoh per kelas dan `total` (sesudah dedup) |
| `accuracy`, `f1_macro`, `recall_penipuan` | metrik utama; `recall_penipuan` bernilai `null` bila set tanpa contoh penipuan |
| `f1_macro_kelas_berdukungan`, `kelas_tanpa_dukungan` | `f1_macro` dihitung atas tiga kelas seperti `test`, jadi kelas yang tidak ada di set menurunkannya; angka ini hanya atas kelas yang punya contoh |
| `per_kelas`, `confusion_matrix` | format sama dengan `test` |
| `per_kelompok` | `{modus: {jumlah, benar, label_mayoritas, prediksi}}`; `label_mayoritas` = label benar terbanyak, `prediksi` = sebaran label prediksi (kosong jika tanpa `kolom_kelompok`) |
| `near_duplikat_latih` | persentase contoh dengan kosinus TF-IDF karakter >= 0,9 ke contoh latih terdekat (`hitung_near_duplikat`) |
| `sha256_berkas`, `jumlah_evaluasi`, `total_evaluasi_semua_versi`, `berkas` | identitas berkas, evaluasi untuk SHA aktif ini, dan jumlah evaluasi dari semua SHA (aktif + riwayat) |

`ml.evaluate` membandingkan hasil hitung ulang dengan `metrics.json` (kecuali `jumlah_evaluasi`):
beda, atau berkas CSV berubah sejak pelatihan, berarti kode keluar 1. Set yang belum ada di
`metrics.json` hanya dilaporkan.

**Penghitung dan jejak.** `ml/data/uji_terpisah.json` (di-commit, tanpa teks; path lain lewat
`--jejak-uji-terpisah`) menyimpan per nama set: `sha256_berkas` aktif, `jumlah_evaluasi`, dan
`riwayat` (SHA lama beserta jumlah evaluasinya), dan `total_evaluasi_semua_versi`. Setiap evaluasi
menaikkan penghitung. Jika berkas CSV berubah (SHA beda), entri lama pindah ke `riwayat` dan
penghitung mulai dari 0, sehingga mengubah set uji setelah hasilnya terlihat tetap tercatat. Jika
SHA baru pernah ada di riwayat (A -> B -> A), hitungannya dilanjutkan dari angka lama, bukan dari 0.
Berkas ini hanya boleh bertambah (`simpan_jejak` menolak pengurangan per SHA).

- **SHA dihitung dari byte mentah.** Perubahan akhir baris (CRLF/LF) atau BOM dianggap perubahan
  berkas: `ml.evaluate` gagal (kode 1) dan jejak mencatat SHA baru. Ini disengaja (gagal keras, aman);
  jangan menyunting set dengan alat yang mengubah akhir baris.
- **Jejak yang hilang tidak dibuat ulang.** Jika `uji_terpisah.json` tidak ada atau tidak memuat
  `nama`, padahal `metrics.json` yang ada sudah memuat `uji_terpisah[nama]`, `ml.train` dan
  `ml.evaluate` berhenti dengan error (kode 2). Pulihkan berkasnya dari git
  (`git restore ml/data/uji_terpisah.json`). Membuatnya ulang dari nol akan mereset penghitung dan
  menyembunyikan evaluasi sebelumnya. Pada evaluasi pertama sebuah set (belum ada di `metrics.json`),
  berkas dibuat baru seperti biasa.

**Keterbatasan.**

- Set ini ditulis oleh pihak yang sama dengan contoh latih tambahan modus yang sama, dengan pola
  bahasa yang mirip. Angkanya cenderung **optimistis** dan tidak mewakili pesan penipuan di dunia
  nyata; baca bersama `near_duplikat_latih`.
- Set kecil: satu contoh bisa menggeser persentase banyak. Jangan membandingkan dua model dengan
  selisih kecil di set ini.
- Penghitung dan riwayat hanya mencatat evaluasi lewat `ml.train` dan `ml.evaluate`; tidak ada yang
  mencegah seseorang melihat hasil lalu menyunting set. Yang dijamin: suntingan itu terlihat di riwayat.
- Tidak ada target metrik (rancangan §4 dan §13); angka dilaporkan apa adanya.

## Privasi vocabulary dan kalibrasi

- TF-IDF kata dan karakter memakai `min_df=2`: n-gram yang hanya muncul di satu pesan tidak masuk
  vocabulary model, sehingga potongan unik (nama, nomor yang lolos praproses) tidak tersimpan di
  `model.joblib`.
- Nuansa kalibrasi (sengaja tidak diubah): TF-IDF dilatih sekali pada seluruh data latih, baru
  `CalibratedClassifierCV` membagi data latih menjadi 5 lipatan. IDF dan kosakata jadi "melihat" lipatan
  kalibrasi (teksnya, tanpa label), tetapi tidak pernah melihat test set. Model akhir adalah ensemble 5
  estimator; penjelasan merata-ratakan koefisiennya.

## Versi model

Setiap hasil pelatihan adalah satu **versi**, disimpan di `ml/model/versi/<versi>/`:

```
ml/model/versi/20261202-f389b07b/{model.joblib,metrics.json}   # model pertama
ml/model/versi/20261203-4fc3f148/{model.joblib,metrics.json}   # model kedua (aktif atas keputusan pemilik)
```

- Keduanya di-commit dan disalin ke image (`COPY ml/model/`). `ml/model/model.joblib` dan
  `ml/model/metrics.json` di akar folder sudah tidak ada.
- Folder versi yang sudah berisi model tidak ditimpa: versi yang sudah didaftarkan harus tetap sama
  dengan artefaknya. Pakai `--versi` lain, atau hapus folder itu dengan sengaja.
- `model.joblib` adalah pickle, jadi nama versi yang masuk dari argumen CLI, baris DB, atau form
  Admin selalu lewat `app.ml.model.dir_versi` (pola nama ketat; folder hasil `resolve()` harus tepat
  anak `ml/model/versi/` dengan nama yang sama) dan berkasnya lewat `path_berkas_versi`
  (`model.joblib` atau `metrics.json` yang symlink ke luar folder versinya ditolak, sehingga pickle
  di luar tidak pernah dibuka; versi seperti itu dianggap tidak ada).
- Registri di DB (`versi_model`): `python -m app.tugas.daftarkan_model` (dipanggil `entrypoint.sh`)
  memindai folder ini dan meng-upsert tiap versi berdasarkan `nama`. Jika belum ada versi aktif, versi
  dengan `dilatih_pada` terbaru diaktifkan, sekali. Selanjutnya hanya Admin yang mengganti, lewat
  `/admin/model`.
- Aplikasi memakai versi yang aktif di DB (cache per proses, dicek ulang paling sering tiap 15
  detik). Jika DB tidak terbaca atau belum ada versi aktif, aplikasi memakai `MODEL_PATH` (jika
  diatur) atau versi terbaru di folder, dengan peringatan di log; ia tidak jatuh.
- Dua versi hanya **sebanding** jika `hash_test_set` di `metrics.json` sama. Halaman Admin Model
  menulis "tidak sebanding" jika berbeda, dan menandai lebih baik atau lebih buruk (dengan selisih)
  jika sebanding. Mengaktifkan versi yang lebih buruk di F1 macro atau recall penipuan test set, atau
  yang tidak sebanding, butuh centang konfirmasi, dan server memeriksanya ulang (rancangan §4:
  "aktifkan hanya jika tidak lebih buruk", dengan pengecualian sadar).

## Siklus umpan balik

Laporan pengguna yang disetujui Admin menjadi baris `data_latih_tambahan` (teks sudah disamarkan).
Langkah melatih ulangnya dijalankan pengembang dari terminal; tidak ada pelatihan otomatis di server.

1. Ekspor yang belum dipakai: `python -m ml.ekspor_laporan` menulis `ml/data/laporan_disetujui.csv`
   (kolom `teks,label,id`) dari baris `dipakai_di_versi IS NULL` lewat `DATABASE_URL`. Teks disaring
   ulang dengan `saring_data_pribadi`, berkas berizin 0600, dan **tidak boleh di-commit** (ada di
   `.gitignore`). Ekspor bersifat kumulatif: baris dari ekspor sebelumnya dipertahankan (hanya yang
   baru ditambahkan, berdasarkan `id`), supaya pelatihan berikutnya tidak kehilangan data yang dipakai
   versi sebelumnya. Hapus berkasnya jika ingin mulai dari nol.
2. Latih: `python -m ml.train --konfigurasi ml/data/konfigurasi.json`. `laporan_disetujui.csv` adalah
   sumber **opsional** (`"opsional": true`) dan **hanya-latih** (`"hanya_latih": true`): dilewati
   jika berkasnya tidak ada, dan isinya hanya masuk data latih, juga jika dipakai bersama
   `--perluas-uji`. Test set tetap yang terkunci (teks yang sama dengan test set tetap di test set,
   dan yang berlabel berlawanan dibuang). Hash laporan dicatat ke `hash_latih`.
3. Daftarkan versi baru dan tandai laporan yang dipakai:
   `python -m app.tugas.daftarkan_model --tandai-laporan ml/data/laporan_disetujui.csv --versi <versi>`.
   Versi didaftarkan **tanpa diaktifkan**. Penandaan jujur: tiap teks di CSV di-hash dengan fungsi
   yang sama dengan `hash_latih` (`app.ml.model.hash_teks_model`) dan hanya id yang hash-nya ada di
   `hash_latih` bundle versi itu yang diisi `dipakai_di_versi` (kolom hash di CSV tidak dipercaya;
   yang sudah terisi tidak ditimpa). Keluarannya melaporkan berapa yang ditandai dan berapa yang
   "tidak dipakai" (konflik label, teksnya sudah di test set, atau versi itu dilatih sebelum
   laporan diekspor). Menandai ke versi yang tidak pernah melihat laporan menghasilkan 0 baris.
   Laporan yang teksnya sama dengan contoh lain tetap dihitung dipakai, karena salinan pertamanya
   memang dilatihkan. Laporan yang tidak terpakai (teksnya sama dengan contoh di test set atau
   labelnya bentrok) tidak pernah ditandai, sehingga tetap ikut diekspor ulang dan jumlah "belum
   dipakai" di `/admin/model` tidak selalu kembali ke 0.
4. Bandingkan dengan versi aktif di `/admin/model` (sebanding hanya pada test set terkunci yang sama;
   kolom "Evaluasi test set" menunjukkan berapa kali test set sudah dipakai saat tiap versi dilatih),
   lalu aktifkan hanya jika tidak lebih buruk; selain itu butuh konfirmasi sadar. Syarat "lebih
   buruk" hanya menimbang F1 macro dan recall penipuan test set terkunci; recall modus baru hanya
   informasi.

Jika pelatihan berjalan di laptop dan DB ada di Azure, jalankan langkah 1 dan 3 dengan `DATABASE_URL`
yang menunjuk ke DB itu; langkah 3 hanya membaca CSV dan menulis `versi_model` serta
`data_latih_tambahan.dipakai_di_versi`.

## Berkas keluaran

- `ml/model/versi/<versi>/model.joblib`: bundle `versi`, `pipeline`, `algoritma`, `kelas`, `dilatih_pada`,
  `versi_praproses`, `versi_sklearn`, ditambah `hash_latih` dan `hash_test_set` untuk pemeriksaan
  kebocoran. Muat hanya berkas buatan sendiri (pickle). `muat_model` menolak `versi_praproses` yang
  berbeda dan memberi peringatan jika versi scikit-learn berbeda.
- `ml/model/versi/<versi>/metrics.json`: versi, tanggal, algoritma, kriteria pemilihan, seed (`seed`, `seed_pembagian`),
  `versi_kunci`, rasio uji target dan aktual, versi Python/scikit-learn/numpy, jumlah data, hasil CV,
  metrik test, near-duplicate, `jumlah_evaluasi_test`, hash, dan `uji_terpisah` (hanya jika dikonfigurasi).
- `ml/data/uji_terpisah.json`: penghitung dan riwayat SHA set uji terpisah (lihat bagian di atas).

## Kode di aplikasi

`app/ml/praproses.py` (praproses yang sama untuk latih dan inferensi; pencocok URL-nya diimpor dari
`app/services/fitur_url.py` sehingga satu sumber kebenaran dengan `ekstrak_url`) dan `app/ml/model.py`
(`muat_model`, `prediksi`, `jelaskan`, nama dan path versi). Registri dan pemilihan versi aktif ada di
`app/services/versi_model.py`; halaman Admin di `app/routes/admin_model.py`.
