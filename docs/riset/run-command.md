# Azure Run Command: uji kebocoran parameter terlindung

Diuji langsung oleh pemilik proyek di VM `reguler-kelompok-27-CD` (japanwest), 4 Desember 2026, azure-cli 2.93.0, API `Microsoft.Compute/virtualMachines/runCommands` versi `2024-11-01`, dengan peran "Praktikan" di langganan lab.

## Cara uji

1. Satu *managed run command* `cekdulu-rc-canary` dibuat lewat `az rest --method put --body @berkas`. Isinya:
   - `protectedParameters`: `CANARY_UJI` berisi penanda unik 13 karakter;
   - `parameters` (publik): `PUBLIK_UJI=nilai-publik`;
   - skrip yang hanya mencetak panjang variabel, bukan nilainya.
2. Penanda itu dicari di empat tempat:
   - jawaban `GET ...?$expand=instanceView`;
   - `az vm run-command list --expand instanceView`;
   - Activity Log VM dan resource group (2 jam terakhir);
   - berkas di VM (`/var/lib/waagent`, `/var/log`), sebelum dan sesudah run command dihapus. Pola dicari dalam bentuk terpecah, supaya skrip pencarinya sendiri tidak memuat penanda itu.

## Hasil

| Tempat | Penanda terlindung | Parameter publik |
|---|---|---|
| GET instanceView | Tidak ada (`protectedParameters` = null) | Ada (`parameters`) |
| `run-command list --expand instanceView` | Tidak ada | - |
| Activity Log (7 entri) | Tidak ada | **Ada** |
| `/var/lib/waagent`, `/var/log` di VM, sebelum delete | 0 berkas | - |
| Sama, sesudah delete | 0 berkas | - |

Skrip menerima nilainya sebagai variabel lingkungan (`panjang=13`), dan run command selesai dengan `executionState=Succeeded`, `exitCode=0`.

Selain itu terbukti dua hal: peran Praktikan diizinkan `runCommands/write` dan `delete`, dan `az vm run-command invoke` berjalan sebagai root (±34 detik per panggilan).

## Kesimpulan untuk `infra/`

- Rahasia (isi `.env.produksi`, password Admin) **hanya** boleh dikirim lewat `protectedParameters`.
- Parameter biasa dan teks skrip tercatat di Activity Log, jadi tidak boleh memuat rahasia.
- Batas: uji ini tidak memeriksa memori proses agen atau log diagnostik sisi platform Azure yang tidak terlihat oleh pemegang langganan.
