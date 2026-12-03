"""Snapshot keluaran `praproses` untuk kalimat probe tetap.

Keluaran diambil dari kode sebelum `ekstrak_url`/`praproses` dipindah ke `cari_url`. Jika
satu baris berubah, keluaran praproses berubah: naikkan `VERSI_PRAPROSES` dengan sengaja,
jangan sekadar memperbarui snapshot.
"""

import pytest

from app.ml.praproses import praproses

SNAPSHOT = [
    ("Klik bit.ly/abc123 sekarang", "klik urltoken sekarang"),
    ("Buka evil.com:8080/x?id=1 segera.", "buka urltoken segera."),
    ("Kunjungi https://hadiah-bri.xyz/klaim, lalu isi data", "kunjungi urltoken , lalu isi data"),
    ("Cek www.bank-palsu.co.id/login!", "cek urltoken !"),
    ("Hubungi 0812-3456-7890 untuk hadiah", "hubungi phonetoken untuk hadiah"),
    ("WA +62 812 3456 7890 sekarang", "wa phonetoken sekarang"),
    ("Hubungi 62812345678901", "hubungi phonetoken"),
    ("Tanggal 08 12 2024 jam 10", "tanggal numtoken numtoken numtoken jam numtoken"),
    ("Transfer Rp50.000 hari ini", "transfer numtoken hari ini"),
    ("Dapat 10 juta rupiah gratis", "dapat numtoken rupiah gratis"),
    ("Promo 50rb saja, 24jam", "promo numtoken saja, numtoken"),
    ("Putar file mp3 dan mp4", "putar file mp3 dan mp4"),
    ("Unduh pesan.apk sekarang", "unduh pesan.apk sekarang"),
    ("file.txt dan README.md ada", "file.txt dan urltoken ada"),
    ("versi 1.2.3 rilis", "versi numtoken rilis"),
    ("Buka http://192.168.1.5:8080/a ya", "buka urltoken ya"),
    ("Buka http://evil\u200b.com/x ya", "buka urltoken ya"),
    ("hadiah-bri\u2060.xyz klaim", "urltoken klaim"),
    (
        "\uff28\uff34\uff34\uff30\uff33\uff1a\uff0f\uff0f\uff45\uff56\uff49\uff4c\uff0e\uff43\uff4f\uff4d\uff0f\uff58",
        "urltoken",
    ),
    (
        "Kunjungi b\u00fccher.de atau \u4f8b\u3048.jp",
        "kunjungi b\u00fccher.de atau \u4f8b\u3048.jp",
    ),
    ("http://xn--bcher-kva.de/path", "urltoken"),
    ("Buka (https://a.com/x) dan [b.org/y].", "buka ( urltoken ) dan [ urltoken ]."),
    ("Buka http://a.com:99999/x ya", "buka http://a.com: numtoken /x ya"),
    ("Buka http://[bad/x ya", "buka http://[bad/x ya"),
    ("kontak admin@evil.com segera", "kontak admin@evil.com segera"),
    ("user@evil.com/path", "user@evil.com/path"),
    ("a.b.c.d.e.zzzz tidak valid", "a.b.c.d.e.zzzz tidak valid"),
    ("Info: toko.id; promo.co.id, cek.web.id?", "info: urltoken ; urltoken , urltoken ?"),
    ("A/B test dengan x.y", "a/b test dengan x.y"),
    ("HTTP://EVIL.COM/ABC DAN Evil.Com", "urltoken dan urltoken"),
    ("ftp://evil.com/x", "ftp://evil.com/x"),
    ("Rekening 1234567890 atas nama", "rekening numtoken atas nama"),
    ("Rp. 1.500.000,00 lunas", "numtoken lunas"),
    ("https://a.com/x?y=1#z.", "urltoken ."),
    ("email.co.id/a?b=c&d=e!!", "urltoken !!"),
    ("12.5% bunga 3,5 juta", "numtoken % bunga numtoken"),
]


@pytest.mark.parametrize(("masukan", "keluaran"), SNAPSHOT)
def test_snapshot_praproses(masukan, keluaran):
    assert praproses(masukan) == keluaran
