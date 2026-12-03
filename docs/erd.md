---
layout: default
title: ERD
---

# ERD (skema PostgreSQL)

Sumber utama: `app/models/tabel.py` dan migrasi Alembic `app/migrasi/versions/0001` sampai `0004`. Pembanding: rancangan §8. Tema tabel tetap sama dengan rancangan, dengan beberapa perbedaan yang dicatat di bagian akhir. [Kembali ke beranda](index.md).

Skema berisi **9 tabel**. Statistik dan event (Cosmos DB) belum ada, jadi tidak muncul di sini.

## Diagram relasi

Tanda: `1` satu, `0..*` nol atau banyak, `FK` kunci asing. Teks di panah adalah aturan penghapusan.

```
                         +-------------+
                         |   admin     |
                         +------+------+
                                | 1
                                | 0..*   (dimoderasi_oleh, SET NULL)
                         +------v------+  1   0..*  +----------------------+
                         |   laporan   +------------>  data_latih_tambahan |
                         +-------------+ (laporan_id,+----------+-----------+
                                          SET NULL)             | 0..*
                                                                | (dipakai_di_versi)
                                                                | 0..1
+--------------+ 1                    0..* +---------------+     |
|  versi_model +----------------------->  | pemeriksaan   |   +-v-----------+
|              |  (versi_model_id,         |               |   | versi_model |
+--------------+   SET NULL)               +--+----+----+--+   +-------------+
                                              |    |    |       (tabel yang sama
                              1  0..*  CASCADE|    |    |        dengan di kiri)
                      +-----------------------+    |    +------------------------+
                      |                            |                             |
              +-------v------+            +--------v-----+              +--------v-------+
              |  hasil_url   |            |   hasil_qr   |              | hasil_bersama  |
              +--------------+            +--------------+              +----------------+

+------------------+
| artikel_edukasi  |   (berdiri sendiri, tanpa relasi)
+------------------+
```

Ringkasan relasi:

| Dari | Ke | Kardinalitas | Kolom | Saat induk dihapus |
|---|---|---|---|---|
| `versi_model` | `pemeriksaan` | 1 : 0..* | `pemeriksaan.versi_model_id` (boleh kosong) | `SET NULL` |
| `pemeriksaan` | `hasil_url` | 1 : 0..* | `hasil_url.pemeriksaan_id` | `CASCADE` |
| `pemeriksaan` | `hasil_qr` | 1 : 0..* | `hasil_qr.pemeriksaan_id` | `CASCADE` |
| `pemeriksaan` | `hasil_bersama` | 1 : 0..* | `hasil_bersama.pemeriksaan_id` | `CASCADE` |
| `admin` | `laporan` | 1 : 0..* | `laporan.dimoderasi_oleh` (boleh kosong) | `SET NULL` |
| `laporan` | `data_latih_tambahan` | 1 : 0..* | `data_latih_tambahan.laporan_id` (boleh kosong) | `SET NULL` |
| `versi_model` | `data_latih_tambahan` | 1 : 0..* | `data_latih_tambahan.dipakai_di_versi` (boleh kosong) | (tanpa aturan; bawaan) |

## Tabel dan kolom

`PK` kunci utama, `UQ` unik, `NN` tidak boleh kosong. Jenis waktu: `timestamptz`.

### `admin`

| Kolom | Jenis | Catatan |
|---|---|---|
| `id` | integer PK | |
| `username` | text UQ NN | |
| `password_hash` | text NN | argon2id |
| `dibuat_pada` | timestamptz NN | bawaan `now()` |

### `versi_model`

| Kolom | Jenis | Catatan |
|---|---|---|
| `id` | integer PK | |
| `nama` | text UQ NN | kunci upsert pendaftaran model (migrasi 0004) |
| `algoritma` | text NN | |
| `f1_macro` | float | |
| `recall_penipuan` | float | |
| `jumlah_data` | integer | |
| `dilatih_pada` | timestamptz | |
| `aktif` | boolean NN | bawaan `false`; indeks unik parsial `uq_versi_model_aktif` (`WHERE aktif`) menjamin paling banyak satu versi aktif |

### `pemeriksaan`

| Kolom | Jenis | Catatan |
|---|---|---|
| `id` | uuid PK | dibuat aplikasi (`uuid4`) |
| `waktu` | timestamptz NN | bawaan `now()` |
| `jenis` | text NN | CHECK: `pesan`, `tautan`, `gambar_qr` |
| `label` | text | CHECK: `normal`, `penipuan`, `promo` (boleh kosong) |
| `skor` | float | |
| `versi_model_id` | integer FK | ke `versi_model.id`, `SET NULL` |
| `jumlah_url` | integer NN | bawaan 0 |
| `ada_apk` | boolean NN | bawaan `false` |
| `sesi_hash` | text | indeks; dasar Riwayat per browser |
| `ringkasan` | jsonb | ringkasan aman tanpa teks pesan (migrasi 0002) |

### `hasil_url`

| Kolom | Jenis | Catatan |
|---|---|---|
| `id` | integer PK | |
| `pemeriksaan_id` | uuid FK NN | `CASCADE`, berindeks |
| `domain` | text NN | |
| `url_akhir` | text NN | |
| `jumlah_redirect` | integer NN | |
| `dns_ok` | boolean NN | |
| `umur_domain_hari` | integer | |
| `tls_valid` | boolean | |
| `tls_issuer` | text | |
| `content_type_akhir` | text | |
| `unduhan_apk` | boolean NN | bawaan `false` |
| `skor_url` | float NN | |
| `alasan` | jsonb NN | bawaan `[]` |

### `hasil_qr`

| Kolom | Jenis | Catatan |
|---|---|---|
| `id` | integer PK | |
| `pemeriksaan_id` | uuid FK NN | `CASCADE`, berindeks |
| `jenis_isi` | text NN | CHECK: `url`, `qris`, `teks` |
| `qris_merchant` | text | |
| `qris_kota` | text | |
| `qris_crc_valid` | boolean | |

### `hasil_bersama`

| Kolom | Jenis | Catatan |
|---|---|---|
| `id` | integer PK | |
| `token_hash` | text UQ NN | CHECK `length(token_hash) = 64` (SHA-256 heksa); token asli tidak disimpan |
| `pemeriksaan_id` | uuid FK NN | `CASCADE`, berindeks |
| `ringkasan` | jsonb NN | |
| `dibuat_pada` | timestamptz NN | bawaan `now()` |
| `kedaluwarsa_pada` | timestamptz NN | berindeks; masa berlaku 7 hari |
| `jumlah_dibuka` | integer NN | bawaan 0 |

### `laporan`

| Kolom | Jenis | Catatan |
|---|---|---|
| `id` | integer PK | |
| `teks_tersamarkan` | text NN | |
| `label_usulan` | text NN | CHECK: `normal`, `penipuan`, `promo` |
| `status` | text NN | CHECK: `menunggu`, `disetujui`, `ditolak`; bawaan `menunggu` |
| `persetujuan` | boolean NN | CHECK `persetujuan = true` |
| `dimoderasi_oleh` | integer FK | ke `admin.id`, `SET NULL` |
| `waktu` | timestamptz NN | bawaan `now()` |

### `data_latih_tambahan`

| Kolom | Jenis | Catatan |
|---|---|---|
| `id` | integer PK | |
| `laporan_id` | integer FK | ke `laporan.id`, `SET NULL` |
| `teks` | text NN | |
| `label` | text NN | CHECK: `normal`, `penipuan`, `promo` |
| `dipakai_di_versi` | integer FK | ke `versi_model.id`; kosong = belum dipakai melatih |

### `artikel_edukasi`

| Kolom | Jenis | Catatan |
|---|---|---|
| `id` | integer PK | |
| `judul` | text NN | |
| `modus` | text UQ NN | kunci upsert pengisi artikel (migrasi 0003) |
| `isi` | text NN | JSON berstruktur (ringkasan, ciri, yang harus dilakukan, sumber), bukan HTML |
| `diterbitkan` | boolean NN | bawaan `false` |

## Riwayat migrasi

| Migrasi | Isi |
|---|---|
| 0001 | Skema awal: kesembilan tabel |
| 0002 | Kolom `pemeriksaan.ringkasan` (jsonb) |
| 0003 | Batas unik `artikel_edukasi.modus` |
| 0004 | Batas unik `versi_model.nama` |

Migrasi berjalan otomatis saat container `app` menyala (`alembic upgrade head` di `docker/entrypoint.sh`) dan memegang *advisory lock* PostgreSQL supaya dua proses tidak berebut.

## Perbedaan dengan rancangan §8

`app/models/tabel.py` adalah sumber yang benar. Hal-hal berikut ada di kode tetapi belum (atau berbeda) di §8:

| Hal | Rancangan §8 | Kode |
|---|---|---|
| `versi_model.nama` | tidak disebut unik | `UNIQUE` (migrasi 0004) |
| `artikel_edukasi.modus` | tidak disebut unik | `UNIQUE` (migrasi 0003) |
| `data_latih_tambahan.laporan_id` | "FK" | boleh kosong, `ON DELETE SET NULL` |
| `laporan.dimoderasi_oleh` | "FK admin" | boleh kosong, `ON DELETE SET NULL` |
| `pemeriksaan.versi_model_id` | "FK" | boleh kosong, `ON DELETE SET NULL` |
| `pemeriksaan.label` | tanpa batasan | CHECK tiga nilai, boleh kosong |
| `hasil_bersama.token_hash` | UNIQUE | UNIQUE ditambah CHECK panjang 64 |
| `artikel_edukasi.isi` | tidak dijelaskan | string JSON berstruktur |
| Indeks | tidak disebut | `pemeriksaan.sesi_hash`, `hasil_url.pemeriksaan_id`, `hasil_qr.pemeriksaan_id`, `hasil_bersama.pemeriksaan_id`, `hasil_bersama.kedaluwarsa_pada` |

`docs/STATUS.md` mencatat bahwa pencantuman UNIQUE `versi_model.nama` dan `artikel_edukasi.modus` di §8 masih menunggu keputusan pemilik.

Tabel di §8 sendiri (nama tabel dan kolom utama) cocok dengan kode.
