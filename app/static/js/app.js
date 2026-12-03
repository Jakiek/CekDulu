// Tombol "Salin tautan". Memakai delegasi event karena bagian ini dimuat lewat HTMX.
// Tanpa JavaScript, kolom tautan tetap bisa diseleksi dan disalin manual.
document.addEventListener("click", function (e) {
  var tombol = e.target.closest("[data-salin]");
  if (!tombol) return;
  var kolom = document.querySelector(tombol.getAttribute("data-salin"));
  if (!kolom) return;
  var status = document.querySelector("[data-status-salin]");
  function kabari(teks) {
    if (status) status.textContent = teks;
  }
  function cadangan() {
    kolom.focus();
    kolom.select();
    try {
      kabari(document.execCommand("copy") ? "Tautan disalin." : "Tekan lama pada tautan lalu pilih Salin.");
    } catch (_) {
      kabari("Tekan lama pada tautan lalu pilih Salin.");
    }
  }
  if (navigator.clipboard && window.isSecureContext) {
    navigator.clipboard.writeText(kolom.value).then(function () {
      kabari("Tautan disalin.");
    }, cadangan);
  } else {
    cadangan();
  }
});

// Setelah hasil dimuat lewat HTMX: gulir ke kartu putusan dan pindahkan fokus ke judulnya,
// supaya di HP putusan langsung terlihat dan pembaca layar membacanya. Dipasang di afterSettle
// (bukan afterSwap) supaya indikator "Sedang memeriksa" sudah hilang dan tata letak tidak
// bergeser lagi setelah posisi gulir dihitung.
document.addEventListener("htmx:afterSettle", function (e) {
  var sasaran = e.detail && e.detail.target;
  if (!sasaran || sasaran.id !== "hasil") return;
  var judul = sasaran.querySelector("#judul-hasil");
  if (!judul) return;
  var kartu = judul.closest(".putusan") || judul.closest(".hasil") || judul;
  var kurangiGerak = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  judul.focus({ preventScroll: true });
  kartu.scrollIntoView({ block: "start", behavior: kurangiGerak ? "auto" : "smooth" });
});

// Tab Teks/Tautan dan Gambar QR (pola WAI-ARIA tablist). Tanpa JavaScript tab disembunyikan oleh
// CSS (kelas "js" belum ada) dan kedua form tampil berurutan.
(function () {
  document.documentElement.classList.add("js");
  var kelompok = document.querySelector("[data-tab-kelompok]");
  if (!kelompok) return;
  var tab = Array.prototype.slice.call(kelompok.querySelectorAll('[role="tab"]'));
  if (!tab.length) return;

  function pilih(terpilih, fokus) {
    tab.forEach(function (t) {
      var aktif = t === terpilih;
      t.setAttribute("aria-selected", aktif ? "true" : "false");
      t.setAttribute("tabindex", aktif ? "0" : "-1");
      t.classList.toggle("tab-aktif", aktif);
      var panel = document.getElementById(t.getAttribute("aria-controls"));
      if (!panel) return;
      if (aktif) panel.removeAttribute("data-tidak-aktif");
      else panel.setAttribute("data-tidak-aktif", "");
    });
    if (fokus) terpilih.focus();
  }

  function dariHash() {
    return tab.filter(function (t) { return "#" + t.id === window.location.hash; })[0];
  }

  tab.forEach(function (t) {
    t.addEventListener("click", function () { pilih(t, false); });
    t.addEventListener("keydown", function (e) {
      var i = tab.indexOf(t);
      var tujuan;
      if (e.key === "ArrowRight") tujuan = tab[(i + 1) % tab.length];
      else if (e.key === "ArrowLeft") tujuan = tab[(i - 1 + tab.length) % tab.length];
      else if (e.key === "Home") tujuan = tab[0];
      else if (e.key === "End") tujuan = tab[tab.length - 1];
      if (!tujuan) return;
      e.preventDefault();
      pilih(tujuan, true);
    });
  });
  window.addEventListener("hashchange", function () {
    var t = dariHash();
    if (t) pilih(t, false);
  });
  pilih(dariHash() || tab.filter(function (t) { return t.getAttribute("aria-selected") === "true"; })[0] || tab[0], false);
})();

// Kecilkan gambar QR di sisi klien: foto HP sering 3-6 MB, batas server 2 MB. Hanya jika file
// lebih dari 1,5 MB atau sisi terpanjangnya lebih dari 2000 px. Gagal (browser lama, format
// tak terbaca) = file asli dibiarkan; server menolaknya dengan pesan yang jelas.
(function () {
  var BATAS_BYTE = 1.5 * 1024 * 1024;
  var SISI_MAKS = 2000;
  var KUALITAS = 0.9;

  function kecilkan(berkas) {
    return createImageBitmap(berkas, { imageOrientation: "from-image" }).then(function (bmp) {
      var sisi = Math.max(bmp.width, bmp.height);
      if (berkas.size <= BATAS_BYTE && sisi <= SISI_MAKS) {
        if (bmp.close) bmp.close();
        return null;
      }
      var skala = Math.min(1, SISI_MAKS / sisi);
      var lebar = Math.max(1, Math.round(bmp.width * skala));
      var tinggi = Math.max(1, Math.round(bmp.height * skala));
      var kanvas = document.createElement("canvas");
      kanvas.width = lebar;
      kanvas.height = tinggi;
      var ctx = kanvas.getContext("2d");
      if (!ctx) {
        if (bmp.close) bmp.close();
        return null;
      }
      ctx.fillStyle = "#ffffff"; // JPEG tanpa alpha: latar transparan jadi putih, bukan hitam
      ctx.fillRect(0, 0, lebar, tinggi);
      ctx.drawImage(bmp, 0, 0, lebar, tinggi);
      if (bmp.close) bmp.close();
      return new Promise(function (selesai) {
        kanvas.toBlob(function (blob) {
          // Tanpa pengecilan ukuran piksel, hasil yang tidak lebih kecil tidak berguna.
          if (!blob || (sisi <= SISI_MAKS && blob.size >= berkas.size)) return selesai(null);
          var nama = (berkas.name || "gambar").replace(/\.[^.]*$/, "") + ".jpg";
          selesai(new File([blob], nama, { type: "image/jpeg" }));
        }, "image/jpeg", KUALITAS);
      });
    });
  }

  document.addEventListener("change", function (e) {
    var kolom = e.target;
    if (!kolom || !kolom.matches || !kolom.matches('input[type="file"][name="gambar"]')) return;
    var berkas = kolom.files && kolom.files[0];
    if (!berkas || !window.createImageBitmap || !window.DataTransfer || !window.File) return;
    kecilkan(berkas).then(function (baru) {
      if (!baru || kolom.files[0] !== berkas) return;
      var daftar = new DataTransfer();
      daftar.items.add(baru);
      kolom.files = daftar.files;
    }).catch(function () {});
  });
})();

// Formulir "Laporkan": setelah dimuat lewat HTMX ke wadah #laporan, isi kotak teksnya dari kotak
// pesan di beranda (selector di atribut data-isi-dari; hasil QR tidak memasangnya, jadi kosong),
// lalu pindahkan fokus ke judul formulir atau ucapan terima kasih. Teks hanya disalin di browser;
// tidak dikirim ke server sebelum pengguna mencentang persetujuan dan menekan "Kirim laporan".
document.addEventListener("htmx:afterSettle", function (e) {
  var wadah = e.detail && e.detail.target;
  if (!wadah || wadah.id !== "laporan") return;
  var isian = wadah.querySelector("textarea[name='teks']");
  var selector = wadah.getAttribute("data-isi-dari");
  if (isian && selector && !isian.value) {
    var sumber = document.querySelector(selector);
    if (sumber && sumber !== isian && sumber.value) {
      var batas = parseInt(isian.getAttribute("maxlength"), 10);
      isian.value = batas > 0 ? sumber.value.slice(0, batas) : sumber.value;
    }
  }
  var judul = wadah.querySelector("#judul-laporan");
  if (!judul) return;
  var kurangiGerak = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  judul.focus({ preventScroll: true });
  judul.scrollIntoView({ block: "start", behavior: kurangiGerak ? "auto" : "smooth" });
});
