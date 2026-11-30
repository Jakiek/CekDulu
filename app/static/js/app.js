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
