"""Data sintetis untuk test ML. Semua pesan ditulis sendiri; tidak ada data orang sungguhan.

Isinya tidak bermakna sebagai ukuran kualitas model, hanya cukup untuk memeriksa struktur dan
sifat pipeline (pembagian, kebocoran, berkas keluaran). Domain memakai `.example` atau nama
fiktif, dan nomor telepon adalah nomor contoh.
"""

import csv
import json
from pathlib import Path

import pytest

from ml import train

KOLOM_TEKS = "pesan"
KOLOM_LABEL = "kode"
# Kode mentah sintetis; sengaja bukan kode dataset asli (belum terverifikasi).
PETA_LABEL = {"a": "normal", "b": "penipuan", "c": "promo"}
KODE = {v: k for k, v in PETA_LABEL.items()}

NORMAL = [
    "Besok rapat kelompok jam 9 di perpustakaan ya, jangan lupa bawa laptop",
    "Aku sudah sampai di stasiun, kamu masih di jalan?",
    "Tolong kirim catatan kuliah minggu lalu kalau sempat",
    "Ibu titip beli telur dan sayur di pasar nanti sore",
    "Makasih ya sudah dibantu pindahan kemarin",
    "Maaf baru balas, tadi baterai ponselku habis",
    "Nanti malam jadi nonton bareng teman-teman kos?",
    "Tugas kelompok sudah aku unggah ke folder bersama",
    "Kuliah pengganti hari Jumat dipindah ke ruang sebelah",
    "Kucingnya sudah makan, tenang saja",
    "Jangan lupa bayar iuran kos sebelum akhir bulan ya",
    "Selamat ulang tahun, semoga sehat dan lancar kuliahnya",
    "Bapak sudah berangkat ke kantor, kunci rumah di bawah pot",
    "Kita ketemu di kantin setelah praktikum selesai",
    "Hasil ujian sudah keluar di portal akademik kampus",
    "Mau titip kopi nggak? Aku lewat kedai depan kampus",
    "Besok pagi kita lari di lapangan, ajak yang lain juga",
    "Buku yang kamu pinjam boleh dikembalikan minggu depan",
    "Aku demam sedikit, hari ini izin tidak ikut kerja kelompok",
    "Lampu jalan depan rumah mati lagi, nanti kulaporkan ke pak RT",
    "Rekaman kuliah tadi sudah kukirim lewat grup kelas",
    "Tiket kereta sudah dipesan, berangkat Sabtu pagi",
    "Nasi gorengnya enak sekali, terima kasih traktirannya",
    "Dosen pembimbing minta revisi bab dua sebelum Rabu",
    "Hujan deras di sini, mungkin aku terlambat sedikit",
    "Kakak sudah menjemput adik dari sekolah barusan",
    "Sepeda motornya sedang di bengkel, aku naik ojek hari ini",
    "Kabari kalau acara reuni sudah ada tanggal pastinya",
    "Charger ponselmu ketinggalan di meja ruang tamu",
    "Rapat RT ditunda karena banyak warga yang sedang keluar kota",
]

PENIPUAN = [
    "Selamat! Anda terpilih menerima hadiah undian, hubungi 08120000111 untuk klaim sekarang",
    "Akun bank Anda akan diblokir, verifikasi di http://bank-verifikasi.example/login hari ini",
    "Kami kurir paket, buka berkas resi.apk untuk melihat foto kiriman Anda",
    "Undangan pernikahan digital kami, pasang aplikasi undangan.apk agar bisa melihat acara",
    "Kirim kode OTP yang masuk ke ponsel Anda agar hadiah segera dicairkan",
    "Lowongan kerja paruh waktu gaji besar, cukup transfer biaya pendaftaran ke rekening kami",
    "Anda memenangkan mobil dari program undian nasional, transfer pajak hadiah lebih dulu",
    "Pinjaman cair tanpa jaminan, klik www.pinjam-kilat.com dan unggah foto KTP Anda",
    "Paket Anda tertahan di gudang, bayar biaya penanganan lewat tautan berikut",
    "Surat tilang elektronik Anda terbit, unduh lampiran tilang.apk untuk detailnya",
    "Investasi emas untung berlipat dalam tiga hari, setor modal awal sekarang juga",
    "Kartu kredit Anda dibekukan, hubungi petugas kami dan sebutkan nomor CVV",
    "Ibu ini saya, ponsel saya rusak, tolong transfer dulu untuk beli pulsa darurat",
    "Dapatkan saldo gratis dengan memasukkan kata sandi akun dompet digital Anda",
    "Tagihan listrik menunggak, bayar segera atau meteran akan diputus malam ini",
    "Anda ditunjuk sebagai admin penilai produk, komisi harian dibayar setelah deposit",
    "Pemilik sah rekening ini meminta Anda konfirmasi data lewat tautan rahasia kami",
    "Hadiah dari bank pemerintah menunggu, isi formulir data pribadi lengkap di situs ini",
    "Layanan internet Anda akan dihentikan, aktivasi ulang dengan kartu debit Anda",
    "Kerja sampingan mudah cukup menyukai video, upah besar, daftar lewat tombol berikut",
    "Peringatan keamanan, ada login mencurigakan, segera ubah sandi di situs resmi palsu ini",
    "Selamat Anda lolos seleksi beasiswa luar negeri, bayar biaya berkas untuk diproses",
    "QRIS donasi resmi kami berganti, pindai kode baru dan kirim bukti pembayaran",
    "Anda menerima kiriman uang besar dari luar negeri, bayar biaya kliring agar cair",
    "Akun media sosial Anda melanggar aturan, klik tombol banding sebelum dihapus permanen",
    "Pendaftaran bantuan sosial gelombang baru dibuka, serahkan nomor rekening dan PIN Anda",
    "Anda dikirimi undangan rapat penting, instal pembaca dokumen.apk untuk membukanya",
    "Voucher belanja senilai jutaan menunggu, selesaikan verifikasi kartu di tautan ini",
    "Petugas pajak meminta pelunasan segera, transfer ke rekening pribadi penagih",
    "Modal kecil untung besar, grup sinyal trading rahasia, kirim bukti setoran Anda",
]

PROMO = [
    "Diskon besar akhir pekan di Kedai Maju, semua minuman beli satu gratis satu",
    "Promo gajian, cicilan ringan tanpa bunga untuk semua perabot rumah",
    "Dapatkan potongan harga tiket bioskop setiap hari Selasa lewat aplikasi kami",
    "Paket data murah bulan ini, kuota besar untuk menonton dan bermain",
    "Toko Sinar Baru obral akhir tahun, pakaian anak mulai harga terjangkau",
    "Belanja di supermarket kami dan kumpulkan poin untuk tukar hadiah belanja",
    "Nikmati pijat dan perawatan wajah dengan harga spesial pelanggan baru",
    "Servis berkala motor di bengkel kami gratis ganti oli untuk pembelian ketiga",
    "Gratis ongkir untuk pesanan makanan pertama Anda lewat aplikasi pesan antar",
    "Kursus bahasa Inggris dibuka kelas baru, daftar sekarang dapat modul cuma-cuma",
    "Penawaran terbatas, sepatu lari terbaru potongan harga di toko resmi kami",
    "Bulan ini setiap pembelian roti dua potong dapat segelas teh hangat",
    "Pelanggan setia berhak mendapat kupon belanja pada kunjungan berikutnya",
    "Cuci mobil paket hemat setiap hari kerja, bawa kartu member Anda",
    "Hotel Pesona Pantai menawarkan menginap dua malam bonus sarapan untuk keluarga",
    "Kartu anggota toko buku kami memberi harga khusus novel terbaru",
    "Pesta diskon sepanjang pekan di pusat elektronik, cicilan nol persen tersedia",
    "Langganan musik keluarga lebih hemat, coba gratis bulan pertama",
    "Pangkas rambut dua orang cukup bayar sekali, berlaku sampai akhir bulan",
    "Es krim rasa baru hadir di gerai kami, beli satu cone dapat topping gratis",
    "Dapatkan bonus kuota sosial media setiap isi ulang paket tertentu",
    "Bimbingan belajar semester baru buka pendaftaran, ada potongan untuk kakak adik",
    "Tukar poin kartu belanja Anda dengan voucher makan sebelum kedaluwarsa",
    "Penerbangan murah ke berbagai kota, pesan lebih awal untuk harga terbaik",
    "Promo sepeda lipat, gratis helm dan lampu untuk pembelian minggu ini",
    "Apotek kami memberi diskon vitamin untuk pelanggan yang membawa kartu anggota",
    "Pasang wifi rumah sekarang, gratis biaya pemasangan dan modem baru",
    "Salon kami hadirkan potongan harga perawatan rambut untuk pengunjung pertama",
    "Katalog belanja bulanan sudah terbit, lihat penawaran terbaik di toko terdekat",
    "Sewa kamera dan lensa akhir pekan hemat, tersedia berbagai paket liburan",
]

JUMLAH_DUPLIKAT = 3
JUMLAH_KONFLIK_TEKS = 1
JUMLAH_KONFLIK_BARIS = 2


def baris_sintetis() -> list[tuple[str, str]]:
    """(teks, label) dengan 30 pesan per kelas, 3 duplikat, dan 1 teks berlabel konflik."""
    baris = [(t, "normal") for t in NORMAL]
    baris += [(t, "penipuan") for t in PENIPUAN]
    baris += [(t, "promo") for t in PROMO]
    # Duplikat persis, duplikat beda huruf dan spasi, duplikat beda nomor telepon.
    baris.append((NORMAL[0], "normal"))
    baris.append(("  " + NORMAL[1].upper() + "  ", "normal"))
    baris.append((PENIPUAN[0].replace("08120000111", "08129999888"), "penipuan"))
    # Konflik: teks promo yang sama diberi label penipuan.
    baris.append((PROMO[0], "penipuan"))
    return baris


def tulis_csv(path: Path, baris: list[tuple[str, str]]) -> Path:
    with open(path, "w", newline="", encoding="utf-8") as berkas:
        penulis = csv.writer(berkas)
        penulis.writerow([KOLOM_TEKS, KOLOM_LABEL])
        for teks, label in baris:
            penulis.writerow([teks, KODE[label]])
    return path


def argumen_data(path_csv: Path) -> list[str]:
    return [
        "--csv", str(path_csv),
        "--kolom-teks", KOLOM_TEKS,
        "--kolom-label", KOLOM_LABEL,
        "--peta-label", json.dumps(PETA_LABEL),
    ]  # fmt: skip


@pytest.fixture
def csv_sintetis(tmp_path: Path) -> Path:
    return tulis_csv(tmp_path / "sintetis.csv", baris_sintetis())


@pytest.fixture(scope="session")
def pelatihan(tmp_path_factory: pytest.TempPathFactory) -> dict:
    """Satu kali pelatihan end-to-end lewat CLI, dipakai bersama oleh banyak test."""
    dasar = tmp_path_factory.mktemp("pelatihan")
    path_csv = tulis_csv(dasar / "sintetis.csv", baris_sintetis())
    dir_model = dasar / "model"
    path_pembagian = dasar / "pembagian.json"
    kode = train.main(
        [
            *argumen_data(path_csv),
            "--keluaran-model", str(dir_model),
            "--pembagian", str(path_pembagian),
            "--buat-pembagian",
        ]
    )  # fmt: skip
    assert kode == 0
    return {
        "csv": path_csv,
        "dir_model": dir_model,
        "model": dir_model / "model.joblib",
        "metrics": dir_model / "metrics.json",
        "pembagian": path_pembagian,
        "metrics_isi": json.loads((dir_model / "metrics.json").read_text(encoding="utf-8")),
    }
