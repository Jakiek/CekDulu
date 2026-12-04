# Desain UI CekDulu: arah A "tenang dan hangat"

Disetujui pemilik 3 Des 2026. Dokumen ini adalah acuan tampilan; perubahan arah ditulis di sini dulu.

## Untuk siapa dan nadanya

Pengguna utama adalah orang awam dan keluarga (termasuk orang tua) yang baru menerima pesan mencurigakan. Mereka sering cemas dan membuka CekDulu dari HP. Karena itu:

- satu jawaban yang jelas di atas, lalu **apa yang harus dilakukan**, baru alasan dan detail teknis;
- nada menenangkan ("Jangan panik"), bukan menakut-nakuti;
- huruf besar dan target sentuh lebar (minimal 48 px), kontras minimal WCAG AA (4,5:1 untuk teks biasa);
- detail teknis (DNS, HTTPS, umur domain, rantai pengalihan) tetap ada, tetapi dilipat di "Detail teknis tautan". Saat demo, bagian ini dibuka untuk menunjukkan analisis jaringan.

## Acuan (Dribbble, dilihat 3 Des 2026)

- *Kagaz – Scam & Bill Checker for Parents* (Krishna Sharma): latar krem, satu jawaban jelas, daftar tindakan berikon, tombol "kirim ke keluarga".
- *AskSilver: AI Scam-Checking Platform* (Goodspeed Studio): masukan bertab dalam satu kartu, judul serif.
- *TrustLayer – Scam Checker Mobile App*: daftar hal yang sedang diperiksa saat menunggu.

Yang dipinjam adalah pola, bukan aset atau gaya visual persisnya.

## Token warna

| Token | Terang | Gelap | Pakai untuk |
|---|---|---|---|
| `--latar` | `#F7F3EC` (krem) | `#0F1520` | latar halaman |
| `--kartu` | `#FFFFFF` | `#172030` | kartu, kotak isian |
| `--teks` | `#1F1D1A` | `#E9EEF5` | teks utama |
| `--redup` | `#5C574F` | `#A7B3C4` | teks pendukung |
| `--garis` | `#E4DDD1` | `#2B3648` | garis tipis |
| `--aksen` | `#1F3A8A` (biru tua) | `#7EA8FF` | tombol utama, tautan, fokus |
| `--aksen-teks` | `#FFFFFF` | `#0A1631` | teks di atas `--aksen` |
| `--bahaya-bg` / `--bahaya-fg` | `#FBE9E7` / `#8C1D18` | `#3B171A` / `#FFB4AE` | putusan bahaya |
| `--waspada-bg` / `--waspada-fg` | `#FDF1D6` / `#6B4A00` | `#382A0C` / `#FFD27D` | putusan waspada |
| `--aman-bg` / `--aman-fg` | `#E5F3EA` / `#1D5A35` | `#0E2E22` / `#8EDFB3` | putusan aman |

Tema dipilih lewat tombol bulan/matahari di header (`app/static/js/tema.js`), disimpan di `localStorage`, dan dipasang sebagai `data-tema` di `<html>` sebelum halaman digambar. Bawaannya terang; tema gelap tidak lagi ikut `prefers-color-scheme` karena gelap otomatis terasa suram (keputusan pemilik, 4 Des 2026). Tema gelap memakai biru-batu, bukan cokelat. Semua pasangan teks/latar di atas harus lolos 4,5:1 (dicek dengan skrip saat implementasi).

## Huruf

Tanpa unduhan huruf (CSP hanya `'self'` dan belum ada izin mengunduh berkas huruf):

- judul besar dan judul putusan: serif sistem, `"Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif`, berat 600;
- teks lain: `system-ui, -apple-system, "Segoe UI", Roboto, sans-serif`;
- ukuran dasar 17 px, line-height 1,6.

Opsi berikutnya (perlu izin unduh): Plus Jakarta Sans (Tokotype, OFL) disimpan di `app/static/font/`.

## Ikon

Satu sprite SVG di `app/static/ikon.svg` (dipanggil dengan `<svg><use href="/static/ikon.svg#nama">`), garis 2 px, digambar sendiri. Ikon dekoratif memakai `aria-hidden="true"`.

## Susunan halaman

**Beranda.** Judul serif "Cek dulu sebelum klik, balas, atau transfer", kalimat pengantar, lalu satu kartu berisi tab (Pesan/Tautan, dan Gambar QR yang membuka halaman `/cek-qr`), kotak teks, catatan privasi kecil dengan ikon gembok, dan tombol utama lebar "Cek sekarang". Di bawahnya tiga langkah kecil: tempel, kami periksa, dapat jawaban dan langkah.

**Saat memeriksa.** Kotak status (bukan klaim progres palsu) berisi spinner dan daftar hal yang sedang diperiksa: isi pesan, tautan dibuka dengan aman, DNS/HTTPS/umur domain, unduhan APK. Animasi mati jika `prefers-reduced-motion`.

**Hasil** (urutan dari atas):

1. Kartu putusan berwarna sesuai tingkat: ikon, judul serif, satu kalimat penenang.
2. "Yang sebaiknya kamu lakukan": 2–3 tindakan berikon sesuai tingkat.
3. "Kenapa kami curiga" (atau "Yang kami periksa" jika aman): daftar alasan singkat.
4. Kata yang memicu (jika ada) sebagai chip, beserta keyakinan model.
5. `<details>` "Detail teknis tautan": kartu per tautan (pengalihan, DNS, HTTPS/TLS, umur domain, APK).
6. Catatan keterbatasan, tombol utama "Bagikan ke keluarga", tombol "Laporkan" (membuka formulir laporan di bawah kartu hasil, lihat "Laporan dan Moderasi"), tautan "Cek pesan lain".

Setelah hasil dimuat lewat HTMX, halaman bergulir ke kartu putusan dan fokus pindah ke judulnya, supaya di HP putusan langsung terlihat dan pembaca layar membacanya.

**Laporan dan Moderasi.** Tombol "Laporkan" di hasil membuka kartu formulir di bawahnya (HTMX, atau halaman `/laporan` tanpa JavaScript). Pengguna menempel ulang isi pesan (teks cek biasa tidak disimpan), memilih jenis (Penipuan, Promosi/iklan, atau Bukan penipuan), dan wajib mencentang persetujuan; tanpa centang, pesan tidak disimpan dan galat tampil di formulir. Balasan menampilkan teks yang benar-benar tersimpan, yaitu hasil penyamaran otomatis ("[tautan]", "[nomor HP]", "[angka]", "[email]"). Pesan yang setelah disamarkan hanya berisi penanda dan tanda baca ditolak dengan pesan ramah (422). Laporan masuk antrean `menunggu`. Admin membukanya di `/admin/moderasi` (terlama di atas, 20 per halaman): teks tersamarkan, usulan pelapor, tebakan model aktif sebagai pembanding, kotak sunting (untuk membuang nama orang), dan pilihan label akhir. "Setujui" memasukkan teks ke data latih tambahan; teks identik dengan label sama tidak digandakan (Admin melihat keterangan "sudah ada di data latih"), dan dengan label berbeda persetujuan ditolak sampai Admin memilih ulang. "Tolak" menghapus teksnya. Galat server tampil sebagai pesan gagal yang ramah, tanpa isi teks.

**Hasil bersama (`/h/<token>`).** Memakai kartu putusan, tindakan, dan alasan yang sama, tanpa teks pesan.
