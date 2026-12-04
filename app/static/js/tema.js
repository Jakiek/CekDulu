// Tema terang/gelap. Dimuat sinkron di <head> supaya tema tersimpan terpasang sebelum halaman
// digambar (tanpa kedipan). Bawaan terang. localStorage bisa melempar (mode privat), jadi dibungkus try/catch.
(function () {
  var KUNCI = "cekdulu-tema";
  var akar = document.documentElement;

  function baca() {
    try {
      return window.localStorage.getItem(KUNCI);
    } catch (_) {
      return null;
    }
  }
  function simpan(nilai) {
    try {
      window.localStorage.setItem(KUNCI, nilai);
    } catch (_) {
      /* tema tetap berlaku untuk halaman ini */
    }
  }

  akar.classList.add("js");
  akar.dataset.tema = baca() === "gelap" ? "gelap" : "terang";

  function perbarui(tombol) {
    var gelap = akar.dataset.tema === "gelap";
    tombol.setAttribute("aria-pressed", gelap ? "true" : "false");
    tombol.setAttribute("aria-label", gelap ? "Ganti ke tema terang" : "Ganti ke tema gelap");
  }

  document.addEventListener("DOMContentLoaded", function () {
    var tombol = document.querySelectorAll("[data-ganti-tema]");
    Array.prototype.forEach.call(tombol, function (t) {
      perbarui(t);
      t.addEventListener("click", function () {
        akar.dataset.tema = akar.dataset.tema === "gelap" ? "terang" : "gelap";
        simpan(akar.dataset.tema);
        Array.prototype.forEach.call(tombol, perbarui);
      });
    });
  });
})();
