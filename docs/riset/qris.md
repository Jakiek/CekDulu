# Riset: spesifikasi QRIS / EMVCo MPM (placeholder rancangan §6)

Tanggal akses semua sumber: 1 Des 2026.

## Verifikasi primer (orchestrator, 3 Des 2026, atas izin pemilik)

Berkas: *EMV QR Code Specification for Payment Systems (EMV QRCPS) Merchant-Presented Mode* v1.1 (EMVCo, 2020), 50 halaman.
- Diunduh dari salinan pihak ketiga https://mvallim.github.io/emv-qrcode/docs/EMVCo-Merchant-Presented-QR-Specification-v1.1.pdf (863.734 byte, SHA-256 `0bba35e01068801ebef6be4d35c080dd99a6bf8f7c4caee9318ada3bb6bb6025`).
- Teks dibaca dengan `pypdf` di container. Berkas tidak di-commit karena hak cipta EMVCo.

| Hal | Isi spesifikasi | Letak |
|---|---|---|
| Format TLV | ID 2 digit "00"–"99"; panjang 2 digit "01"–"99"; panjang = **jumlah karakter** nilai | §3.2 (hlm. 18), §4.4.1.1 |
| Urutan | ID "00" objek pertama; CRC ID "63" objek terakhir | §4.6.1.1–4.6.1.2 |
| Payload Format Indicator | nilai "01" | §4.7.1.1 |
| Point of Initiation (ID "01") | opsional; "11" kode dipakai berulang, "12" kode baru tiap transaksi | §4.7.2.1 |
| Merchant Account Information | ID "02"–"51", minimal satu | Tabel 3.6 (hlm. 20) |
| Merchant Name | ID **"59"**, ans, sampai 25, wajib | Tabel 3.6, §4.7.14 |
| Merchant City | ID **"60"**, ans, sampai 15, wajib | Tabel 3.6 (hlm. 21), §4.7.15 |
| CRC | ID **"63"**; ISO/IEC 13239, polinomial 1021, nilai awal FFFF; dihitung atas semua objek termasuk ID dan panjang CRC ("6304") tanpa nilainya; 4 karakter heksa huruf besar | §4.7.3.1–4.7.3.2 |

Status:
- Tag 59/60/63, aturan CRC, dan panjang dalam karakter kini **terverifikasi dari teks spesifikasi**, meskipun salinannya dari pihak ketiga.
- Yang masih sekunder:
  - rincian khusus QRIS Indonesia (tag 51 dengan GUI `ID.CO.QRIS.WWW`, posisi NMID);
  - rentang 26–45 untuk PSP.
- Parser `app/services/qris.py` sesuai dengan semua butir di atas.
  - Bedanya: panjang "00" tidak ditolak.
  - Perbandingan CRC tidak peka huruf besar/kecil. Ini lebih longgar dari spesifikasi dan aman untuk tampilan.

## Status awal (1 Des 2026): SEBAGIAN terverifikasi

- Terverifikasi dari sumber primer: parameter algoritma CRC (katalog reveng) dan fakta umum dari halaman resmi BI/EMVCo.
- BELUM terverifikasi dari teks primer: tabel tag, panjang maksimum, dan aturan TLV. Alasannya: PDF spesifikasi EMVCo MPM v1.1 dan PADG BI hanya terunduh sebagai biner terkompresi. Alat yang tersedia tidak bisa membaca teksnya (tidak ada `pdftotext`/`pdftoppm`). Halaman EMVCo resmi tidak memuat tautan unduh langsung.
- Isi tabel di bawah berasal dari dokumentasi sekunder (DuitNow/PayNet, yang berbasis EMVCo MPM yang sama). Pemilik sebaiknya mencocokkannya dengan PDF EMVCo sebelum parser ditulis.
- Placeholder §6 tetap terbuka. Dugaan awal (tag 59, 60, 63 dan CRC-16/CCITT-FALSE) konsisten dengan semua sumber sekunder dan dengan parameter CRC primer, tetapi belum dibaca dari teks primer.

## Sumber primer yang ditemukan

| Sumber | URL | Catatan |
|---|---|---|
| EMVCo, halaman QR Codes: spesifikasi MPM v1.1, terbit 27 Nov 2020 | https://www.emvco.com/emv-technologies/qr-codes/ | Halaman daftar; tanpa tautan PDF langsung |
| EMVCo MPM v1.1 (50 halaman), salinan di GitHub Pages | https://mvallim.github.io/emv-qrcode/docs/EMVCo-Merchant-Presented-QR-Specification-v1.1.pdf | Salinan pihak ketiga; teks tidak terbaca alat |
| BI, halaman QRIS | https://www.bi.go.id/id/fungsi-utama/sistem-pembayaran/ritel/kanal-layanan/QRIS/default.aspx | Menyatakan QRIS disusun dari standar EMVCo; mendefinisikan statis/dinamis |
| BI, PADG 21/18/PADG/2019 | https://www.bi.go.id/id/publikasi/peraturan/Documents/padg_211819.pdf | PDF 30 halaman; teks tidak terbaca alat |
| Katalog CRC reveng | https://reveng.sourceforge.io/crc-catalogue/16.htm | Parameter CRC (primer untuk algoritma) |

Spesifikasi teknis QRIS (dokumen ASPI/BI "Standar Nasional QR Code Pembayaran") tidak ditemukan sebagai dokumen publik yang bisa dibaca. [belum terverifikasi: apakah dokumen itu dipublikasikan terbuka]

## 1. Format TLV

- Tiap objek: ID (2 karakter), panjang (2 digit desimal), nilai. Contoh CRC: `63` `04` `007B` ditulis `6304007B`. Sumber sekunder: https://docs.developer.paynet.my/docs/duitNow-QR/integration/QR-generation-specification/merchant-presented-mode/qr-data-object
- Template (tag 26–51, 62, 64) berisi objek bersarang dengan format ID-panjang-nilai yang sama (sumber yang sama).
- Panjang dalam karakter atau byte untuk data non-ASCII: [belum terverifikasi: tidak ditemukan di sumber yang terbaca]. Untuk parser, perlakukan sebagai belum pasti.

## 2. Tag di root (sumber sekunder: PayNet DuitNow, berbasis EMVCo MPM)

Kolom "Wajib" mengikuti sumber sekunder itu. Untuk QRIS Indonesia, lihat bagian 4.

| ID | Nama | Wajib | Panjang maks | Sumber |
|---|---|---|---|---|
| 00 | Payload Format Indicator | M | 02 (nilai `01` untuk EMVCo; `02` di DuitNow) | PayNet (sekunder) |
| 01 | Point of Initiation Method | M | 02 | PayNet (sekunder); `11` statis, `12` dinamis dari qris-go |
| 26–51 | Merchant Account Information (template) | M (minimal satu) | sampai 99 | PayNet (sekunder; PayNet hanya mencantumkan 26–27) |
| 52 | Merchant Category Code | M | 04 | PayNet (sekunder) |
| 53 | Transaction Currency | M | 03 | PayNet (sekunder); 360 = IDR [belum terverifikasi dari ISO 4217 di sini] |
| 54 | Transaction Amount | C | sampai 13 | PayNet (sekunder) |
| 55 | Tip/Convenience Indicator | O | 02 | PayNet (sekunder) |
| 56 | Convenience Fee Fixed | C | sampai 13 | PayNet (sekunder) |
| 57 | Convenience Fee Percentage | C | sampai 05 | PayNet (sekunder) |
| 58 | Country Code | M | 02 | PayNet (sekunder) |
| **59** | **Merchant Name** | M | **sampai 25** | PayNet (sekunder) |
| **60** | **Merchant City** | M | **sampai 15** | PayNet (sekunder) |
| 61 | Postal Code | O | 05 | PayNet (sekunder) |
| 62 | Additional Data Field Template | C | sampai 99 | PayNet (sekunder) |
| 64 | Merchant Information, Language Template | O | sampai 99 | PayNet (sekunder) |
| **63** | **CRC** | M | 04 | PayNet (sekunder) |

Kutipan pendek (PayNet): "Merchant Name | ANS | Var, up to 25 | M" dan "Merchant City | ANS | Var, up to 15 | M".

Catatan: PayNet mencantumkan ID 82 (Data Integrity Check) dan ID 64; tag 65–79 dan 80–99 (unreserved templates) tidak dibahas di sumber yang terbaca. [belum terverifikasi: tabel root EMVCo v1.1 asli]

## 3. CRC (tag 63)

Parameter algoritma (primer, katalog reveng, CRC-16/IBM-3740, alias CRC-16/CCITT-FALSE):

| Parameter | Nilai |
|---|---|
| Lebar | 16 bit |
| Polinomial | 0x1021 |
| Nilai awal | 0xFFFF |
| RefIn / RefOut | false / false |
| XorOut | 0x0000 |
| Check ("123456789") | 0x29B1 |

Kutipan reveng: "check=0x29b1" (entri CRC-16/IBM-3740). URL: https://reveng.sourceforge.io/crc-catalogue/16.htm

Cakupan input (sumber sekunder, PayNet): seluruh objek berurutan termasuk ID dan panjang, dan juga ID+panjang CRC (`6304`) tetapi tanpa nilai CRC. Jadi string yang di-CRC berakhir dengan `6304`. Kutipan: "includes the ID and Length of the CRC itself".
Keluaran: 2 byte jadi 4 karakter heksadesimal. Huruf besar: dukungan dari library qris-go ("4-character uppercase hex"), sumber sekunder: https://pkg.go.dev/github.com/ezha-payment/qris-go. [belum terverifikasi: huruf besar dari teks EMVCo]

Vektor uji:
- Vektor standar: input ASCII `123456789` menghasilkan `29B1` (sumber primer reveng di atas).
- Vektor payload QR asli dari spesifikasi EMVCo: tidak diperoleh (PDF tidak terbaca). [belum terverifikasi] Saran: hitung sendiri CRC fixture dengan fungsi yang lolos vektor `123456789`.
- Contoh potongan format: `6304007B` hanya ilustrasi panjang/format dari PayNet, bukan CRC payload yang utuh.

## 4. Khusus QRIS Indonesia

Sumber resmi BI (https://www.bi.go.id/id/fungsi-utama/sistem-pembayaran/ritel/kanal-layanan/QRIS/default.aspx):
- QRIS disusun dari standar internasional EMVCo dan disesuaikan kebutuhan Indonesia.
- Statis: "tidak memuat nominal transaksi", pembeli mengisi nominal sendiri. Dinamis: kode sudah memuat nominal (BI memakai kata-kata serupa; ini parafrase hasil ringkasan halaman, bukan kutipan persis).

Sumber sekunder (qris-go, https://pkg.go.dev/github.com/ezha-payment/qris-go; NICEPAY https://docs.nicepay.co.id/en/qris-glossary):
- Tag 01: `11` statis, `12` dinamis (dinamis membawa nominal di tag 54).
- Tag 51 memuat entri rute QRIS nasional dengan GUI `ID.CO.QRIS.WWW`. Sub-tag: 00 GUI, 01 MPAN, 02 MID, 03 kriteria merchant (UMI, UKE, UME, UBE, URE). qris-go sendiri tidak konsisten soal rentang (26–45 untuk PSP, 51 untuk nasional).
- NMID: "merchant identification number issued by the acquiring party" (NICEPAY). Letak NMID di sub-tag mana belum dipastikan.

Dokumen resmi yang menjadi dasar: PADG 21/18/PADG/2019, diubah PADG 24/1/2022 dan PADG 3/2025 (https://www.bi.go.id/id/fungsi-utama/sistem-pembayaran/ritel/kanal-layanan/QRIS/default.aspx).

## 5. Contoh payload dummy untuk fixture

Tidak ditemukan sumber resmi yang menyediakan contoh QRIS dummy/fiktif. Kita susun sendiri: nama merchant dan kota fiktif, NMID/MPAN fiktif, CRC dihitung dengan CRC-16/CCITT-FALSE yang diuji terhadap vektor `123456789` = `29B1`. Jangan memakai QR merchant sungguhan. Buat satu fixture dengan CRC benar dan satu dengan CRC diubah.

## Daftar belum terverifikasi

- [belum terverifikasi: tabel root tag, presence, dan panjang maksimum dari teks EMVCo MPM v1.1 (Nilai 25 dan 15 untuk tag 59/60 hanya dari sumber sekunder)]
- [belum terverifikasi: panjang TLV dalam karakter atau byte untuk non-ASCII]
- [belum terverifikasi: nilai Payload Format Indicator di EMVCo dan QRIS (`01` dugaan; DuitNow memakai `02`)]
- [belum terverifikasi: rentang tag Merchant Account Information yang dipakai QRIS (26–45 vs 51) dan posisi NMID]
- [belum terverifikasi: apakah panjang maksimum tag 59/60 pada QRIS sama dengan EMVCo]
- [belum terverifikasi: pemakaian tag 61 (kode pos), 62 dan sub-tag-nya pada QRIS]
- [belum terverifikasi: vektor uji payload lengkap dari EMVCo/BI; format huruf besar CRC dari teks primer]
- [belum terverifikasi: spesifikasi teknis QRIS ASPI/BI sebagai dokumen publik]

Tindak lanjut yang disarankan: pemilik membaca PDF EMVCo MPM v1.1 (bagian "Data Objects" dan "CRC") secara manual, atau orchestrator menyediakan `pdftotext`, lalu riset ini diperbarui.
