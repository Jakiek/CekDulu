"""Penjaga konfigurasi deploy (Fase 4): Caddyfile, compose produksi, entrypoint, skrip infra/.

Test ini tidak menjalankan Docker atau az. Ia mengunci keputusan keamanan yang gampang rusak
diam-diam saat berkas konfigurasi diedit: batas body Caddy, port yang dipublikasikan, IP proxy
tepercaya, dan larangan skrip infra menyentuh resource group bersama.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from app.keamanan_http import BATAS_BODY_BYTE

AKAR = Path(__file__).resolve().parents[2]
CADDYFILE = AKAR / "deploy" / "Caddyfile"
COMPOSE = AKAR / "deploy" / "compose.prod.yml"
ENTRYPOINT = AKAR / "docker" / "entrypoint.sh"
INFRA = AKAR / "infra"
SKRIP_INFRA = sorted(INFRA.glob("*.sh"))


def _teks(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _tanpa_komentar(teks: str) -> str:
    return "\n".join(b for b in teks.splitlines() if not b.lstrip().startswith("#"))


@pytest.fixture(scope="module")
def compose() -> dict:
    return yaml.safe_load(_teks(COMPOSE))


# ------------------------------------------------------------------ Caddyfile


def test_caddy_max_size_sama_dengan_batas_body_aplikasi() -> None:
    cocok = re.search(r"max_size\s+(\d+)\s*$", _teks(CADDYFILE), re.MULTILINE)
    assert cocok, "request_body max_size harus berupa angka byte, bukan '2MB'"
    assert int(cocok.group(1)) == BATAS_BODY_BYTE == 2_113_536


def test_caddy_menimpa_x_forwarded_for_dengan_alamat_klien() -> None:
    teks = _tanpa_komentar(_teks(CADDYFILE))
    assert "header_up X-Forwarded-For {remote_host}" in teks
    assert "header_up +X-Forwarded-For" not in teks  # menambah = klien bisa memalsukan


def test_caddy_hsts_tanpa_preload_dan_masa_sedang() -> None:
    teks = _tanpa_komentar(_teks(CADDYFILE))
    cocok = re.search(r'Strict-Transport-Security\s+"([^"]+)"', teks)
    assert cocok
    nilai = cocok.group(1)
    assert "preload" not in nilai
    assert "includeSubDomains" not in nilai
    umur = int(re.search(r"max-age=(\d+)", nilai).group(1))
    assert 0 < umur <= 86400 * 7


def test_caddy_log_menyamarkan_token_bagikan() -> None:
    teks = _tanpa_komentar(_teks(CADDYFILE))
    assert teks.count("request>uri regexp") >= 1
    assert "/h/" in teks and "[disembunyikan]" in teks
    # Log bawaan (galat) dan log akses situs sama-sama memakai filter.
    assert teks.count("import log_aman") >= 2


def test_caddy_nama_situs_dari_env_dan_hanya_h1_h2() -> None:
    teks = _tanpa_komentar(_teks(CADDYFILE))
    assert "{$DOMAIN}" in teks
    assert re.search(r"protocols\s+h1\s+h2\b", teks)


# ------------------------------------------------------------------ compose produksi


def test_hanya_caddy_mem_publish_port_80_dan_443(compose: dict) -> None:
    layanan = compose["services"]
    assert set(layanan) == {"caddy", "app", "db"}
    assert sorted(layanan["caddy"]["ports"]) == ["443:443", "80:80"]
    for nama in ("app", "db"):
        assert "ports" not in layanan[nama], f"{nama} tidak boleh mem-publish port"


def test_tidak_ada_layanan_yang_dibuka_ke_host_lain(compose: dict) -> None:
    for nama, svc in compose["services"].items():
        assert svc.get("network_mode") != "host", nama
        assert not svc.get("privileged", False), nama


def test_app_dikeraskan_dan_produksi(compose: dict) -> None:
    app = compose["services"]["app"]
    assert "ALL" in app["cap_drop"]
    assert "no-new-privileges:true" in app["security_opt"]
    assert app["restart"] == "unless-stopped"
    assert app["environment"]["LINGKUNGAN"] == "produksi"
    assert "@db:5432/" in app["environment"]["DATABASE_URL"]


def test_uvicorn_hanya_memercayai_ip_caddy(compose: dict) -> None:
    app_env = compose["services"]["app"]["environment"]
    ip_caddy = compose["services"]["caddy"]["networks"]["web"]["ipv4_address"]
    assert app_env["FORWARDED_ALLOW_IPS"] == ip_caddy
    assert "*" not in app_env["FORWARDED_ALLOW_IPS"]
    subnet = compose["networks"]["web"]["ipam"]["config"][0]["subnet"]
    assert ip_caddy.rsplit(".", 1)[0] == subnet.split("/")[0].rsplit(".", 1)[0]


def test_db_hanya_di_jaringan_internal_dengan_volume_dan_healthcheck(compose: dict) -> None:
    db = compose["services"]["db"]
    assert db["networks"] == ["data"]
    assert compose["networks"]["data"]["internal"] is True
    assert db["restart"] == "unless-stopped"
    assert "healthcheck" in db
    assert any(v.startswith("pgdata:") for v in db["volumes"])
    assert "pgdata" in compose["volumes"]


def test_image_dipatok_ke_versi_pasti(compose: dict) -> None:
    caddy = compose["services"]["caddy"]["image"]
    assert re.fullmatch(r"caddy:\d+\.\d+\.\d+", caddy), caddy
    assert compose["services"]["db"]["image"] == "postgres:17"


def test_variabel_rahasia_wajib_diisi_tanpa_nilai_bawaan() -> None:
    teks = _teks(COMPOSE)
    for nama in ("KUNCI_SESI_ADMIN", "POSTGRES_PASSWORD", "BASE_URL_PUBLIK", "DOMAIN"):
        assert "${" + nama + ":?" in teks, f"{nama} harus wajib (:?), tanpa bawaan"


# ------------------------------------------------------------------ entrypoint dan contoh env


def test_entrypoint_uvicorn_proxy_headers_dengan_bawaan_lokal_aman() -> None:
    teks = _tanpa_komentar(_teks(ENTRYPOINT))
    assert "--proxy-headers" in teks
    assert '--forwarded-allow-ips="${FORWARDED_ALLOW_IPS:-127.0.0.1}"' in teks
    assert '--forwarded-allow-ips="*"' not in teks


def test_contoh_env_produksi_tanpa_rahasia() -> None:
    nilai = dict(
        b.split("=", 1)
        for b in _teks(AKAR / ".env.produksi.example").splitlines()
        if b and not b.startswith("#") and "=" in b
    )
    for kunci in ("POSTGRES_PASSWORD", "DOMAIN", "BASE_URL_PUBLIK", "KUNCI_SESI_ADMIN"):
        assert nilai[kunci] == "", f"{kunci} di contoh harus kosong"


def test_berkas_pribadi_di_gitignore() -> None:
    ignore = _teks(AKAR / ".gitignore").splitlines()
    for pola in (".env.produksi", "infra/parameter.env", "infra/.budget_ok"):
        assert pola in ignore, pola
    assert "!.env.produksi.example" in ignore


# ------------------------------------------------------------------ skrip infra/


def test_infra_tidak_membuat_atau_menghapus_resource_group() -> None:
    assert SKRIP_INFRA, "skrip infra tidak ditemukan"
    for skrip in SKRIP_INFRA:
        teks = _teks(skrip)
        assert not re.search(r"az\s+group\s+(create|delete)", teks), skrip.name
        assert not re.search(r"\bgroup\s+delete\b", teks), skrip.name


def test_infra_penghapusan_hanya_di_99_dan_lewat_id() -> None:
    for skrip in SKRIP_INFRA:
        if skrip.name == "99_hapus_semua.sh":
            continue
        assert " delete" not in _tanpa_komentar(_teks(skrip)), skrip.name
    teks = _tanpa_komentar(_teks(INFRA / "99_hapus_semua.sh"))
    assert '--tag "$TAG_PROYEK=$NILAI_PROYEK"' in teks  # filter tag, bukan pola nama
    perintah = re.findall(r'hapus "([^"]+)"', teks)
    assert perintah, "tidak ada perintah hapus"
    assert 'az $perintah --ids "$id"' in teks  # setiap hapus memakai --ids


def test_infra_semua_skrip_langkah_strict_mode() -> None:
    for skrip in SKRIP_INFRA:
        if skrip.name == "_umum.sh":
            continue
        assert "set -euo pipefail" in _teks(skrip), skrip.name


def test_infra_budget_opsional_tidak_disyaratkan_skrip_lain() -> None:
    for skrip in SKRIP_INFRA:
        if skrip.name == "00_budget.sh":
            continue
        isi = _tanpa_komentar(_teks(skrip))
        assert "wajib_budget" not in isi, skrip.name
        assert "BERKAS_BUDGET_OK" not in isi or skrip.name == "_umum.sh", skrip.name


def test_infra_nsg_hanya_tiga_aturan_dan_ssh_dari_ip_pemilik() -> None:
    teks = _tanpa_komentar(_teks(INFRA / "10_jaringan.sh"))
    aturan = re.findall(r'^buat_aturan (\S+) "\$\S+" (\d+) (\S+)$', teks, re.MULTILINE)
    assert [(nama, port) for nama, port, _ in aturan] == [
        ("allow-ssh-pemilik", "22"),
        ("allow-http", "80"),
        ("allow-https", "443"),
    ]
    sumber = {nama: asal for nama, _, asal in aturan}
    assert sumber["allow-ssh-pemilik"] == '"$IP_PEMILIK/32"'
    assert sumber["allow-http"] == sumber["allow-https"] == "Internet"
    assert "IP_PEMILIK 0.0.0.0" in teks  # penolakan SSH terbuka ke semua


def test_infra_vm_hanya_kunci_ssh_dan_tag_wajib() -> None:
    teks = _tanpa_komentar(_teks(INFRA / "20_vm.sh"))
    assert "--authentication-type ssh" in teks
    assert "--admin-password" not in teks
    assert '--tags "${TAGS[@]}"' in teks  # IP publik dan NIC masih memakai --tags
    assert "--custom-data" in teks


def test_infra_vm_create_tanpa_tags_dan_tag_dipasang_dengan_az_tag_update() -> None:
    # azure-cli 2.93: `az vm create --tags` ditolak parser; tag VM dan disk dipasang sesudahnya.
    teks = _tanpa_komentar(_teks(INFRA / "20_vm.sh"))
    # Gabungkan sambungan baris (`\`) agar satu perintah menjadi satu string.
    perintah = teks.replace("\\\n", " ")
    buat_vm = [b for b in perintah.splitlines() if b.lstrip().startswith("az vm create")]
    assert len(buat_vm) == 1
    assert "--tags" not in buat_vm[0]
    assert "az vm update" not in teks and "--set tags" not in teks
    assert "az disk update" not in teks
    pasang = re.findall(
        r'^az tag update --resource-id "(\$\w+)" --operation Merge '
        r'--tags "\$\{TAGS\[@\]\}" -o none',
        perintah,
        re.MULTILINE,
    )
    assert pasang == ["$ID_VM", "$ID_DISK_OS"]
    # Pemasangan tag berada di luar blok `if ADA_VM = 0`, jadi berlaku juga untuk VM yang sudah ada.
    akhir_if_vm = perintah.index("\nfi\n", perintah.index("az vm create"))
    assert perintah.index('az tag update --resource-id "$ID_VM"') > akhir_if_vm
    assert "Gagal memasang tag pada VM" in teks  # gagal dengan pesan jelas


def test_infra_cloud_init_tanpa_firewall_host_dan_dengan_ntp_serta_swap() -> None:
    teks = _teks(INFRA / "cloud-init.yaml")
    perintah = yaml.safe_load(teks)
    paket = perintah["packages"]
    assert {"chrony", "unattended-upgrades"} <= set(paket)
    assert perintah["swap"]["size"] == "2G"
    assert not any("ufw" in str(c) and "enable" in str(c) for c in perintah["runcmd"])
    assert "usermod -aG docker deploy" in teks


def test_infra_contoh_parameter_tanpa_data_pribadi() -> None:
    nilai = dict(
        b.split("=", 1)
        for b in _teks(INFRA / "parameter.env.example").splitlines()
        if b and not b.startswith("#") and "=" in b
    )
    for kunci in ("IP_PEMILIK", "BUDGET_EMAIL", "BUDGET_USD", "PEMILIK", "LANGGANAN"):
        assert nilai[kunci] == "", f"{kunci} di contoh harus kosong"
    assert nilai["RESOURCE_GROUP"] == "Resource_Group_25-27"
    assert nilai["LOKASI"] == "japanwest"
    assert nilai["UKURAN_VM"] == "Standard_B2ls_v2"
    assert nilai["NAMA_PREFIKS"] == "reguler-kelompok-27-CD"


def test_infra_disk_os_diberi_tag_lewat_id_dari_vm_dan_tanpa_identitas() -> None:
    teks = _tanpa_komentar(_teks(INFRA / "20_vm.sh"))
    assert "storageProfile.osDisk.managedDisk.id" in teks
    assert 'az tag update --resource-id "$ID_DISK_OS" --operation Merge' in teks
    assert "--set tags" not in teks  # `tags` null bisa gagal dengan --set
    assert "--assign-identity" not in teks  # tanpa managed identity
    # Disk diperiksa namanya hanya jika VM belum ada (idempoten setelah run terputus).
    assert '[ "$ADA_VM" = "1" ] || pastikan_boleh_ubah Microsoft.Compute/disks' in teks


def test_deploy_memeriksa_berkas_deploy_ada_di_cabang_dan_kunci_admin_ketat() -> None:
    teks = _teks(INFRA / "30_deploy.sh")
    assert "deploy/compose.prod.yml" in teks and "--proxy-headers" in teks
    assert "push/merge dulu" in teks
    assert "ssh-keygen -R" in teks
    assert "{32,}$" in teks  # KUNCI_SESI_ADMIN
    assert "STATUS_CI" in teks and "degraded" in teks


def test_cloud_init_memverifikasi_sidik_jari_docker_dan_memblokir_metadata() -> None:
    teks = _teks(INFRA / "cloud-init.yaml")
    assert "9DC858229FC7DD38854AE2D88D81803C0EBFCD88" in teks
    assert "exit 1" in teks
    for alamat in ("169.254.169.254", "168.63.129.16"):
        assert alamat in teks
    assert "DOCKER-USER" in teks
    assert "cekdulu-blok-metadata.service" in teks
    # Pengerasan diterapkan lewat unit systemd supaya persisten setelah reboot.
    assert "WantedBy=multi-user.target" in teks


def test_cloud_init_dns_azure_port_53_diizinkan_di_atas_drop_dan_metadata_tetap_tertutup() -> None:
    teks = _teks(INFRA / "cloud-init.yaml")
    skrip = teks.split("blok-metadata-container.sh", 1)[1]
    skrip = skrip.split("cekdulu-blok-metadata.service", 1)[0]
    kode = _tanpa_komentar(skrip)
    # DROP untuk kedua alamat dipasang lebih dulu; ACCEPT disisipkan (-I) sesudahnya, jadi berada
    # di atas DROP dalam rantai.
    posisi_drop = kode.index('-d "$alamat" -j DROP')
    posisi_accept = kode.index("-j ACCEPT")
    assert posisi_drop < posisi_accept
    assert "for alamat in 169.254.169.254 168.63.129.16" in kode
    assert "for proto in udp tcp" in kode
    aturan = re.findall(r"iptables (-[CI]) DOCKER-USER (.*?-j ACCEPT)", kode)
    assert {a for _, a in aturan} == {'-d 168.63.129.16 -p "$proto" --dport 53 -j ACCEPT'}
    assert {opsi for opsi, _ in aturan} == {"-C", "-I"}  # cek dulu (idempoten), lalu sisipkan
    # Hanya satu ACCEPT yang ada, dan semuanya ke 168.63.129.16 port 53; metadata tidak diizinkan.
    assert kode.count("-j ACCEPT") == len(aturan) == 2
    assert not re.search(r"169\.254\.169\.254[^\n]*ACCEPT", kode)
    assert not re.search(r"ACCEPT[^\n]*169\.254\.169\.254", kode)


def test_dockerignore_mengecualikan_rahasia_dan_konfigurasi_deploy() -> None:
    baris = _teks(AKAR / ".dockerignore").splitlines()
    for pola in (".env", ".env.*", "infra", "deploy"):
        assert pola in baris, pola
    assert "docker" not in baris  # entrypoint.sh dibutuhkan Dockerfile


# ---- skrip dijalankan dengan az palsu

BASH = shutil.which("bash")
butuh_bash = pytest.mark.skipif(BASH is None, reason="bash tidak tersedia")

SHIM_AZ = """#!/bin/bash
echo "$*" >> "$STUB_LOG"
case "$*" in
  "account set"*) ;;
  "account show --query name"*) echo langganan-uji ;;
  "account show --query id"*) echo 00000000-0000-0000-0000-000000000000 ;;
  "group show"*) echo japanwest ;;
  "resource list"*"--tag proyek="*) printf '%s' "$STUB_SEMUA" ;;
  "resource list"*"--resource-type"*) printf '%s' "${STUB_NAMA_TAG:-}" ;;
  "resource list"*) ;;
  "resource show"*) ;;
esac
exit 0
"""

TAB = "\t"
PEMILIK = "543697"
VM = "Microsoft.Compute/virtualMachines"
NIC = "Microsoft.Network/networkInterfaces"
IP = "Microsoft.Network/publicIPAddresses"
NSG = "Microsoft.Network/networkSecurityGroups"
DISK = "Microsoft.Compute/disks"
VNET = "Microsoft.Network/virtualNetworks"
P = "reguler-kelompok-27-CD"
BARIS = [
    # (tipe, nama, id, tag proyek, tag pemilik, dihapus?)
    (VM, P, "/id/vm-milik", "cekdulu", PEMILIK, True),
    (NIC, P.upper() + "-nic", "/id/nic-milik", "cekdulu", PEMILIK, True),
    (VM, "reguler-kelompok-25", "/id/vm-kelompok-lain", "None", "None", False),
    (IP, P + "-ip", "/id/ip-tanpa-proyek", "None", PEMILIK, False),
    (NSG, P + "-nsg", "/id/nsg-pemilik-lain", "cekdulu", "orang-lain", False),
    (DISK, "disk-kelompok-lain", "/id/disk-prefiks-salah", "cekdulu", PEMILIK, False),
    (VNET, P + "-vnet", "/id/vnet-milik", "cekdulu", PEMILIK, True),
]


def _siapkan(tmp_path: Path) -> dict[str, str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    shim = bin_dir / "az"
    shim.write_text(SHIM_AZ)
    shim.chmod(0o755)
    parameter = tmp_path / "parameter.env"
    parameter.write_text(
        f"RESOURCE_GROUP=Resource_Group_25-27\nLOKASI=japanwest\n"
        f"NAMA_PREFIKS=reguler-kelompok-27-CD\nPEMILIK={PEMILIK}\n"
    )
    (tmp_path / "az.log").write_text("")
    semua = "".join(TAB.join(b[:5]) + "\n" for b in BARIS)
    return {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "PARAMETER_ENV": str(parameter),
        "STUB_LOG": str(tmp_path / "az.log"),
        "STUB_SEMUA": semua,
    }


def _jalankan(skrip: str, env: dict[str, str], masukan: str) -> subprocess.CompletedProcess[str]:
    assert BASH is not None
    return subprocess.run(  # noqa: S603
        [BASH, str(INFRA / skrip)], input=masukan, env=env, capture_output=True, text=True,
        timeout=60, check=False,
    )  # fmt: skip


def _perintah_az(tmp_path: Path) -> list[str]:
    return (tmp_path / "az.log").read_text().splitlines()


@butuh_bash
def test_hapus_semua_menghapus_hanya_resource_milik_cekdulu(tmp_path: Path) -> None:
    env = _siapkan(tmp_path)
    hasil = _jalankan("99_hapus_semua.sh", env, "reguler-kelompok-27-CD\n")
    assert hasil.returncode == 0, hasil.stderr
    hapus = [b for b in _perintah_az(tmp_path) if " delete" in b]
    diharapkan = [b[2] for b in BARIS if b[5]]
    assert [b.split("--ids ")[1] for b in hapus] == diharapkan  # urutan VM, NIC, VNet
    for _, _, id_, _, _, dihapus in BARIS:
        assert (id_ in " ".join(hapus)) == dihapus, id_
    assert not any("group delete" in b or "group create" in b for b in _perintah_az(tmp_path))
    assert "TIDAK dihapus" in hasil.stderr  # peringatan prefiks salah
    assert "disk-kelompok-lain" in hasil.stderr


@butuh_bash
def test_hapus_semua_konfirmasi_salah_tidak_menghapus_apa_pun(tmp_path: Path) -> None:
    env = _siapkan(tmp_path)
    hasil = _jalankan("99_hapus_semua.sh", env, "ya\n")
    assert hasil.returncode != 0
    assert not [b for b in _perintah_az(tmp_path) if " delete" in b]
    hasil_kosong = _jalankan("99_hapus_semua.sh", env, "")
    assert hasil_kosong.returncode != 0
    assert not [b for b in _perintah_az(tmp_path) if " delete" in b]


@butuh_bash
def test_pastikan_boleh_ubah_menolak_nama_sama_beda_huruf_tanpa_tag(tmp_path: Path) -> None:
    env = _siapkan(tmp_path)
    cuplikan = (
        f'. "{INFRA}/_umum.sh"; muat_parameter; '
        "pastikan_boleh_ubah Microsoft.Network/virtualNetworks reguler-kelompok-27-cd-vnet"
    )
    assert BASH is not None
    # Resource bernama sama (huruf besar-kecil beda) milik kelompok lain: harus ditolak.
    env_lain = {**env, "STUB_NAMA_TAG": "REGULER-KELOMPOK-27-CD-vnet\tNone\n"}
    hasil = subprocess.run(  # noqa: S603
        [BASH, "-c", cuplikan], env=env_lain, capture_output=True, text=True, check=False
    )
    assert hasil.returncode != 0
    assert "BUKAN milik CekDulu" in hasil.stderr
    # Resource bernama sama yang bertag proyek=cekdulu: boleh.
    env_milik = {**env, "STUB_NAMA_TAG": "REGULER-KELOMPOK-27-CD-vnet\tcekdulu\n"}
    hasil = subprocess.run(  # noqa: S603
        [BASH, "-c", cuplikan], env=env_milik, capture_output=True, text=True, check=False
    )
    assert hasil.returncode == 0, hasil.stderr
