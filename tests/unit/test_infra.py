"""Penjaga konfigurasi deploy (Fase 4): Caddyfile, compose produksi, entrypoint, skrip infra/.

Test ini tidak menjalankan Docker atau az. Ia mengunci keputusan keamanan yang gampang rusak
diam-diam saat berkas konfigurasi diedit: batas body Caddy, port yang dipublikasikan, IP proxy
tepercaya, dan larangan skrip infra menyentuh resource group bersama.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import zipfile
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


# Satu-satunya penghapusan di luar 99_hapus_semua.sh: run command milik kita sendiri (_umum.sh,
# nama berprefiks cekdulu-rc-) dan aturan NSG milik kita lewat hapus_aturan_nsg (nama dari 10/15).
PENGHAPUSAN_DIIZINKAN = {
    "_umum.sh": re.compile(
        r'az vm run-command delete -g "?\$RESOURCE_GROUP"? --vm-name "?\$NAMA_VM"? '
        r'-n "?\$\w+"? --yes'
        r'|az network nsg rule delete -g "\$RESOURCE_GROUP" --nsg-name "\$NAMA_NSG" -n "\$1"'
    ),
}


def test_infra_penghapusan_hanya_di_99_dan_lewat_id() -> None:
    for skrip in SKRIP_INFRA:
        if skrip.name == "99_hapus_semua.sh":
            continue
        for baris in _tanpa_komentar(_teks(skrip)).splitlines():
            if " delete" not in baris:
                continue
            pola = PENGHAPUSAN_DIIZINKAN.get(skrip.name)
            assert pola is not None and pola.search(baris), f"{skrip.name}: {baris.strip()}"
    teks = _tanpa_komentar(_teks(INFRA / "99_hapus_semua.sh"))
    assert '--tag "$TAG_PROYEK=$NILAI_PROYEK"' in teks  # filter tag, bukan pola nama
    perintah = re.findall(r'hapus "([^"]+)"', teks)
    assert perintah, "tidak ada perintah hapus"
    assert 'az $perintah --ids "$id"' in teks  # setiap hapus memakai --ids


def test_infra_semua_skrip_langkah_executable() -> None:
    for skrip in SKRIP_INFRA:
        if skrip.name == "_umum.sh":  # hanya di-source
            continue
        assert os.access(skrip, os.X_OK), f"{skrip.name} tidak executable (chmod +x)"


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


def test_infra_nsg_hanya_http_https_dan_port_22_tertutup_bawaan() -> None:
    teks = _tanpa_komentar(_teks(INFRA / "10_jaringan.sh"))
    aturan = re.findall(r'^buat_aturan (\S+) "\$\S+" (\d+) (\S+)$', teks, re.MULTILINE)
    assert [(nama, port) for nama, port, _ in aturan] == [
        ("allow-http", "80"),
        ("allow-https", "443"),
    ]
    sumber = {nama: asal for nama, _, asal in aturan}
    assert sumber["allow-http"] == sumber["allow-https"] == "Internet"
    # Tidak ada jejak SSH bawaan: tanpa IP_PEMILIK, tanpa aturan 22, tanpa allow-ssh-pemilik dibuat.
    assert "IP_PEMILIK" not in teks
    assert "buat_aturan allow-ssh" not in teks
    assert not re.search(r"destination-port-ranges\s+\"?22\b", teks)
    # Pengecualian pemeriksaan "allow asing": hanya allow-ssh-sementara (dan wajib /32).
    assert "name!='$NAMA_ATURAN_SSH'" in teks and "name!='$NAMA_ATURAN_SSH_LAMA'" not in teks
    assert "!ends_with(sourceAddressPrefix, '/32')" in teks
    assert "sourceAddressPrefix==null" in teks  # aman bila sourceAddressPrefix null
    # Migrasi: aturan SSH lama dihapus otomatis, bukan membuat galat.
    assert 'hapus_aturan_nsg "$NAMA_ATURAN_SSH_LAMA"' in teks


def test_infra_15_ssh_hanya_32_dan_tidak_pernah_terbuka_ke_semua() -> None:
    teks = _tanpa_komentar(_teks(INFRA / "15_ssh.sh"))
    sumber = re.findall(r"--source-address-prefixes\s+(\S+)", teks)
    assert sumber == ['"$IP_SAAT_INI/32"']
    for terlarang in (
        "Internet",
        "0.0.0.0/0",
        "--source-address-prefixes '*'",
        "--source-address-prefixes *",
    ):
        assert terlarang not in teks, terlarang
    assert "ipv4_publik" in teks  # tolak rentang privat/loopback/link-local/CGNAT/multicast
    assert "curl -4" in teks
    assert "NAMA_ATURAN_SSH_LAMA" in teks  # tutup membersihkan aturan versi lama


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
    for kunci in ("BUDGET_EMAIL", "BUDGET_USD", "PEMILIK", "LANGGANAN"):
        assert nilai[kunci] == "", f"{kunci} di contoh harus kosong"
    assert "IP_PEMILIK" not in nilai  # port 22 tertutup bawaan; tidak ada IP pribadi di parameter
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
    assert "{32,}$" in teks  # KUNCI_SESI_ADMIN
    assert "degraded" in teks  # cloud-init kode 2 hanya peringatan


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
  "functionapp show"*"appServicePlanId"*) printf '%s\n' "${STUB_PLAN_FUNC:-}" ;;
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


# ---- infra/40_statistik.sh (Fase 7) dan penghapusan tipe barunya

SHIM_AZ_STATISTIK = """#!/bin/bash
echo "$*" >> "$STUB_LOG"
ada() { [ -e "$STUB_STATE/$1" ]; }
case "$*" in
  "account set"*) ;;
  "account show --query name"*) echo langganan-uji ;;
  "account show --query id"*) echo 00000000-0000-0000-0000-000000000000 ;;
  "group show"*) echo japanwest ;;
  "resource list"*"--resource-type"*) printf '%s' "${STUB_NAMA_TAG:-}" ;;
  "tag update"*) [ -z "${STUB_TAG_GAGAL:-}" ] || exit 1 ;;
  "storage account show"*"--query id"*) echo /id/storage ;;
  "storage account show"*) ada storage || exit 1 ;;
  "storage account create"*) touch "$STUB_STATE/storage" ;;
  "cosmosdb show"*"--query id"*) echo /id/cosmos ;;
  "cosmosdb show"*"documentEndpoint"*) echo https://uji-cosmos.documents.azure.com:443/ ;;
  "cosmosdb show"*) ada cosmos || exit 1 ;;
  "cosmosdb create"*) touch "$STUB_STATE/cosmos" ;;
  "cosmosdb keys list"*) echo "$STUB_KUNCI_COSMOS" ;;
  "cosmosdb sql database show"*) ada db || exit 1 ;;
  "cosmosdb sql database create"*) touch "$STUB_STATE/db" ;;
  "cosmosdb sql container show"*" -n events "*) ada c_events || exit 1 ;;
  "cosmosdb sql container show"*" -n statistik "*) ada c_statistik || exit 1 ;;
  "cosmosdb sql container create"*" -n events "*) touch "$STUB_STATE/c_events" ;;
  "cosmosdb sql container create"*" -n statistik "*) touch "$STUB_STATE/c_statistik" ;;
  "functionapp list-flexconsumption-locations"*) echo "Japan West" ;;
  "functionapp show"*"--query id"*) echo /id/func ;;
  "functionapp show"*"appServicePlanId"*) echo /id/plan ;;
  "functionapp show"*"httpsOnly"*) echo true ;;
  "functionapp show"*"defaultHostName"*) echo uji-func.azurewebsites.net ;;
  "functionapp show"*) ada func || exit 1 ;;
  "functionapp create"*) touch "$STUB_STATE/func" ;;
  "functionapp config appsettings set"*)
    for a in "$@"; do
      case "$a" in @*) cp "${a#@}" "$STUB_STATE/setelan.json" ;; esac
    done ;;
  "functionapp deployment source config-zip"*)
    while [ $# -gt 0 ]; do
      [ "$1" != "--src" ] || cp "$2" "$STUB_STATE/functions.zip"
      shift
    done ;;
  "functionapp keys list"*)
    n=$(cat "$STUB_STATE/keys_n" 2>/dev/null || echo 0)
    n=$((n + 1))
    echo "$n" > "$STUB_STATE/keys_n"
    if [ "$n" -lt "${STUB_KUNCI_MULAI:-1}" ]; then
      echo None
    else
      printf '%s\n' "${STUB_KUNCI_FUNC-}"
    fi ;;
esac
exit 0
"""

KUNCI_COSMOS = "U0VDUkVUQ09TTU9TS0VZMDAxMg=="
KUNCI_FUNC = "RahasiaKunciFungsi_001+abc/xyz="
ENV_AWAL = (
    "POSTGRES_PASSWORD=abc=def\n"
    "# komentar STATISTIK_URL_EVENT=contoh\n"
    "STATISTIK_URL_EVENT=\n"
    "DOMAIN=x.example\n"
    "\n"
    "STATISTIK_URL_BACA=https://lama.example/api/statistik\n"
    "STATISTIK_URL_BACA=duplikat\n"
    "KUNCI_SESI_ADMIN=zzz\n"
)
RESOURCE_STATISTIK = [
    ("Microsoft.Storage/storageAccounts", "/id/storage"),
    ("Microsoft.DocumentDB/databaseAccounts", "/id/cosmos"),
    ("Microsoft.Web/sites", "/id/func"),
    ("Microsoft.Web/serverFarms", "/id/plan"),
]


def _siapkan_statistik(
    tmp_path: Path, *, prefiks: str = P, dengan_env: bool = True
) -> dict[str, str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    shim = bin_dir / "az"
    shim.write_text(SHIM_AZ_STATISTIK)
    shim.chmod(0o755)
    parameter = tmp_path / "parameter.env"
    parameter.write_text(
        f"RESOURCE_GROUP=Resource_Group_25-27\nLOKASI=japanwest\n"
        f"NAMA_PREFIKS={prefiks}\nPEMILIK={PEMILIK}\n"
    )
    (tmp_path / "az.log").write_text("")
    (tmp_path / "state").mkdir()
    (tmp_path / "tmp").mkdir()
    fungsi = tmp_path / "functions"
    (fungsi / "__pycache__").mkdir(parents=True)
    (fungsi / ".venv").mkdir()
    (fungsi / "tests").mkdir()
    (fungsi / "function_app.py").write_text(
        '@app.route(route="event", methods=["POST"])\n@app.route(route="statistik")\n'
    )
    (fungsi / "requirements.txt").write_text("azure-functions==1.23.0\n")
    (fungsi / "host.json").write_text("{}")
    (fungsi / "logika.py").write_text("x = 1\n")
    (fungsi / "__pycache__" / "logika.cpython-312.pyc").write_bytes(b"\0")
    (fungsi / ".venv" / "lib.py").write_text("x")
    (fungsi / "tests" / "test_x.py").write_text("x")
    (fungsi / "local.settings.json").write_text('{"Values":{"COSMOS_KEY":"jangan-ikut"}}')
    (fungsi / ".env.lokal").write_text("RAHASIA=1")
    env_produksi = tmp_path / ".env.produksi"
    if dengan_env:
        env_produksi.write_text(ENV_AWAL)
        env_produksi.chmod(0o644)
    return {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "PARAMETER_ENV": str(parameter),
        "ENV_PRODUKSI": str(env_produksi),
        "DIR_FUNCTIONS": str(fungsi),
        "TMPDIR": str(tmp_path / "tmp"),
        "STUB_LOG": str(tmp_path / "az.log"),
        "STUB_STATE": str(tmp_path / "state"),
        "STUB_KUNCI_COSMOS": KUNCI_COSMOS,
        "STUB_KUNCI_FUNC": KUNCI_FUNC,
        "JEDA_KUNCI": "0",
        "PERCOBAAN_KUNCI": "4",
    }


def _urutan(log: list[str], awalan: list[str]) -> list[int]:
    indeks = []
    for a in awalan:
        cocok = [i for i, b in enumerate(log) if b.startswith(a)]
        assert cocok, f"perintah tidak dipanggil: {a}"
        indeks.append(cocok[0])
    return indeks


@butuh_bash
def test_statistik_urutan_perintah_dan_flag_keamanan(tmp_path: Path) -> None:
    env = _siapkan_statistik(tmp_path)
    hasil = _jalankan("40_statistik.sh", env, "")
    assert hasil.returncode == 0, hasil.stderr
    log = _perintah_az(tmp_path)
    urut = _urutan(
        log,
        [
            "storage account create",
            "cosmosdb create",
            "cosmosdb sql database create",
            "cosmosdb sql container create",
            "functionapp create",
            "cosmosdb keys list",
            "functionapp config appsettings set",
            "functionapp deployment source config-zip",
            "functionapp keys list",
        ],
    )
    assert urut == sorted(urut)
    sem = {b.split(" -g ")[0].split(" -")[0]: b for b in log}  # perintah pertama per jenis
    st = sem["storage account create"]
    for bagian in (
        "-n regulerkelompok27cdfunc", "--sku Standard_LRS", "--kind StorageV2",
        "--min-tls-version TLS1_2", "--allow-blob-public-access false", "--https-only true",
    ):  # fmt: skip
        assert bagian in st, bagian
    cosmos = sem["cosmosdb create"]
    for bagian in (
        "-n reguler-kelompok-27-cd-cosmos", "--capabilities EnableServerless",
        "regionName=japanwest failoverPriority=0", "--default-consistency-level Session",
        "--minimal-tls-version Tls12",
    ):  # fmt: skip
        assert bagian in cosmos, bagian
    wadah = [b for b in log if b.startswith("cosmosdb sql container create")]
    assert len(wadah) == 2
    assert all("--partition-key-path /tanggal" in b for b in wadah)
    assert "-n events " in wadah[0] and "--ttl 7776000" in wadah[0]
    assert "-n statistik " in wadah[1] and "--ttl" not in wadah[1]
    fungsi = sem["functionapp create"]
    for bagian in (
        "-n reguler-kelompok-27-cd-func", "--storage-account regulerkelompok27cdfunc",
        "--flexconsumption-location japanwest", "--runtime python", "--runtime-version 3.12",
        "--disable-app-insights true", "--https-only true",
    ):  # fmt: skip
        assert bagian in fungsi, bagian
    assert any(b.startswith("cosmosdb keys list") and "--type keys" in b for b in log)
    assert any("config-zip" in b and "--build-remote true" in b for b in log)
    # Serverless tidak boleh memberi throughput; tag dipasang lewat az tag update, bukan --tags.
    assert not any("--throughput" in b for b in log)
    assert not any(" create" in b and "--tags" in b for b in log)
    assert not any("group create" in b or "group delete" in b for b in log)


@butuh_bash
def test_statistik_tag_semua_resource_termasuk_plan_flex(tmp_path: Path) -> None:
    env = _siapkan_statistik(tmp_path)
    hasil = _jalankan("40_statistik.sh", env, "")
    assert hasil.returncode == 0, hasil.stderr
    tag = [b for b in _perintah_az(tmp_path) if b.startswith("tag update")]
    assert [b.split("--resource-id ")[1].split(" ")[0] for b in tag] == [
        "/id/storage", "/id/cosmos", "/id/func", "/id/plan",
    ]  # fmt: skip
    for b in tag:
        assert f"--operation Merge --tags proyek=cekdulu pemilik={PEMILIK}" in b


@butuh_bash
def test_statistik_kunci_tidak_bocor_ke_layar_log_atau_argumen(tmp_path: Path) -> None:
    env = _siapkan_statistik(tmp_path)
    hasil = _jalankan("40_statistik.sh", env, "")
    assert hasil.returncode == 0, hasil.stderr
    for rahasia in (KUNCI_COSMOS, KUNCI_FUNC):
        assert rahasia not in hasil.stdout
        assert rahasia not in hasil.stderr
        assert rahasia not in (tmp_path / "az.log").read_text()  # argumen az (terlihat di ps)
    # Kunci Cosmos sampai ke az hanya lewat berkas `--settings @berkas`.
    perintah = [b for b in _perintah_az(tmp_path) if "appsettings set" in b]
    assert len(perintah) == 1 and "--settings @" in perintah[0]
    setelan = json.loads((tmp_path / "state" / "setelan.json").read_text())
    assert setelan == {
        "COSMOS_ENDPOINT": "https://uji-cosmos.documents.azure.com:443/",
        "COSMOS_KEY": KUNCI_COSMOS,
        "COSMOS_DB": "cekdulu",
    }
    assert list((tmp_path / "tmp").iterdir()) == []  # berkas sementara (kunci, zip) terhapus


@butuh_bash
def test_statistik_env_produksi_baris_lain_utuh_izin_600(tmp_path: Path) -> None:
    env = _siapkan_statistik(tmp_path)
    hasil = _jalankan("40_statistik.sh", env, "")
    assert hasil.returncode == 0, hasil.stderr
    berkas = tmp_path / ".env.produksi"
    assert berkas.read_text() == (
        "POSTGRES_PASSWORD=abc=def\n"
        "# komentar STATISTIK_URL_EVENT=contoh\n"
        "STATISTIK_URL_EVENT=https://uji-func.azurewebsites.net/api/event\n"
        "DOMAIN=x.example\n"
        "\n"
        "STATISTIK_URL_BACA=https://uji-func.azurewebsites.net/api/statistik\n"
        "KUNCI_SESI_ADMIN=zzz\n"
        f"STATISTIK_KUNCI={KUNCI_FUNC}\n"
    )
    assert stat.S_IMODE(berkas.stat().st_mode) == 0o600
    assert sorted(p.name for p in tmp_path.glob(".env*")) == [".env.produksi"]  # tanpa sisa temp


@butuh_bash
def test_statistik_membuat_env_produksi_jika_belum_ada(tmp_path: Path) -> None:
    env = _siapkan_statistik(tmp_path, dengan_env=False)
    hasil = _jalankan("40_statistik.sh", env, "")
    assert hasil.returncode == 0, hasil.stderr
    berkas = tmp_path / ".env.produksi"
    assert berkas.read_text().splitlines() == [
        "STATISTIK_URL_EVENT=https://uji-func.azurewebsites.net/api/event",
        "STATISTIK_URL_BACA=https://uji-func.azurewebsites.net/api/statistik",
        f"STATISTIK_KUNCI={KUNCI_FUNC}",
    ]
    assert stat.S_IMODE(berkas.stat().st_mode) == 0o600


@butuh_bash
def test_statistik_zip_tanpa_sampah_dan_rahasia(tmp_path: Path) -> None:
    env = _siapkan_statistik(tmp_path)
    hasil = _jalankan("40_statistik.sh", env, "")
    assert hasil.returncode == 0, hasil.stderr
    with zipfile.ZipFile(tmp_path / "state" / "functions.zip") as z:
        isi = sorted(z.namelist())
    assert isi == ["function_app.py", "host.json", "logika.py", "requirements.txt"]


@butuh_bash
def test_statistik_berhenti_jika_functions_belum_ada_sebelum_menyentuh_azure(
    tmp_path: Path,
) -> None:
    env = _siapkan_statistik(tmp_path)
    (tmp_path / "functions" / "function_app.py").unlink()
    hasil = _jalankan("40_statistik.sh", env, "")
    assert hasil.returncode != 0
    assert "functions/ belum lengkap" in hasil.stderr
    assert _perintah_az(tmp_path) == []  # tidak ada satu pun panggilan az
    assert (tmp_path / ".env.produksi").read_text() == ENV_AWAL


@butuh_bash
def test_statistik_berhenti_jika_requirements_atau_route_tidak_cocok(tmp_path: Path) -> None:
    env = _siapkan_statistik(tmp_path)
    (tmp_path / "functions" / "requirements.txt").unlink()
    hasil = _jalankan("40_statistik.sh", env, "")
    assert hasil.returncode != 0 and "functions/ belum lengkap" in hasil.stderr
    (tmp_path / "functions" / "requirements.txt").write_text("azure-functions==1.23.0\n")
    (tmp_path / "functions" / "function_app.py").write_text('@app.route(route="lain")\n')
    hasil = _jalankan("40_statistik.sh", env, "")
    assert hasil.returncode != 0 and "Route 'event' tidak ditemukan" in hasil.stderr
    assert _perintah_az(tmp_path) == []


@butuh_bash
def test_statistik_idempoten_tidak_membuat_ulang_tetapi_tetap_memberi_tag(tmp_path: Path) -> None:
    env = _siapkan_statistik(tmp_path)
    assert _jalankan("40_statistik.sh", env, "").returncode == 0
    (tmp_path / "az.log").write_text("")
    hasil = _jalankan("40_statistik.sh", env, "")
    assert hasil.returncode == 0, hasil.stderr
    log = _perintah_az(tmp_path)
    assert not [b for b in log if " create" in b]
    assert len([b for b in log if b.startswith("tag update")]) == 4
    baris_env = (tmp_path / ".env.produksi").read_text().splitlines()
    assert sum(b.startswith("STATISTIK_URL_EVENT=") for b in baris_env) == 1


@butuh_bash
def test_statistik_menolak_nama_yang_dipakai_resource_tanpa_tag_proyek(tmp_path: Path) -> None:
    env = _siapkan_statistik(tmp_path)
    env["STUB_NAMA_TAG"] = "regulerkelompok27cdfunc\tNone\n"
    hasil = _jalankan("40_statistik.sh", env, "")
    assert hasil.returncode != 0
    assert "BUKAN milik CekDulu" in hasil.stderr
    assert not [b for b in _perintah_az(tmp_path) if " create" in b or b.startswith("tag update")]
    assert (tmp_path / ".env.produksi").read_text() == ENV_AWAL


@butuh_bash
def test_statistik_gagal_memberi_tag_berhenti_dengan_perintah_manual(tmp_path: Path) -> None:
    env = _siapkan_statistik(tmp_path)
    env["STUB_TAG_GAGAL"] = "1"
    hasil = _jalankan("40_statistik.sh", env, "")
    assert hasil.returncode != 0
    assert "Gagal memasang tag pada Storage" in hasil.stderr
    assert "az tag update --resource-id /id/storage" in hasil.stderr
    assert not any(b.startswith("cosmosdb create") for b in _perintah_az(tmp_path))


@butuh_bash
def test_statistik_menunggu_function_key_lalu_menyerah_tanpa_menyentuh_env(tmp_path: Path) -> None:
    env = _siapkan_statistik(tmp_path)
    env["STUB_KUNCI_MULAI"] = "3"  # dua panggilan pertama: key belum ada ("None")
    hasil = _jalankan("40_statistik.sh", env, "")
    assert hasil.returncode == 0, hasil.stderr
    assert "STATISTIK_KUNCI=" + KUNCI_FUNC in (tmp_path / ".env.produksi").read_text()

    tmp2 = tmp_path / "kedua"
    tmp2.mkdir()
    env2 = _siapkan_statistik(tmp2)
    env2["STUB_KUNCI_FUNC"] = ""
    hasil = _jalankan("40_statistik.sh", env2, "")
    assert hasil.returncode != 0
    assert "Function key belum tersedia setelah 4 percobaan" in hasil.stderr
    assert (tmp2 / ".env.produksi").read_text() == ENV_AWAL
    assert list((tmp2 / "tmp").iterdir()) == []  # trap membersihkan walau galat


@butuh_bash
def test_statistik_menolak_nama_storage_tidak_valid(tmp_path: Path) -> None:
    # Prefiks panjang: turunan tanpa strip + "func" melebihi 24 karakter.
    env = _siapkan_statistik(tmp_path, prefiks="reguler-kelompok-27-CD-uji")
    hasil = _jalankan("40_statistik.sh", env, "")
    assert hasil.returncode != 0
    assert "NAMA_STORAGE" in hasil.stderr and "3-24" in hasil.stderr
    assert _perintah_az(tmp_path) == []


def test_statistik_skrip_tanpa_perintah_hapus_dan_tanpa_tags_pada_create() -> None:
    teks = _tanpa_komentar(_teks(INFRA / "40_statistik.sh")).replace("\\\n", " ")
    assert " delete" not in teks and "group " not in teks.replace("--resource-group", "")
    for baris in teks.splitlines():
        if re.search(r"\baz \S+( \S+)? create\b", baris):
            assert "--tags" not in baris, baris
    assert "set -x" not in teks and "--debug" not in teks  # tidak membocorkan nilai ke log
    assert '--settings "@$BERKAS_SETELAN"' in teks  # kunci tidak lewat argumen


SITES = "Microsoft.Web/sites"
PLAN = "Microsoft.Web/serverFarms"
STORAGE = "Microsoft.Storage/storageAccounts"
COSMOS = "Microsoft.DocumentDB/databaseAccounts"
SHIM_PLAN_FUNC = (
    "/subscriptions/x/resourceGroups/Resource_Group_25-27"
    "/providers/Microsoft.Web/serverfarms/ASP-auto"
)
ST = "regulerkelompok27cdfunc"
BARIS_FASE7 = [
    # (tipe, nama, id, tag proyek, tag pemilik, dihapus?)
    (SITES, P + "-func", "/id/func-milik", "cekdulu", PEMILIK, True),
    (PLAN, "ASP-auto", SHIM_PLAN_FUNC, "cekdulu", PEMILIK, True),
    (PLAN, "ASP-lain", "/id/plan-lain", "cekdulu", PEMILIK, False),
    (PLAN, "ASP-kelompok", "/id/plan-kelompok", "None", "None", False),
    (STORAGE, ST, "/id/st-milik", "cekdulu", PEMILIK, True),
    (STORAGE, ST, "/id/st-tanpa-tag", "None", PEMILIK, False),
    (STORAGE, "storagelain", "/id/st-lain", "cekdulu", PEMILIK, False),
    (COSMOS, P + "-cosmos", "/id/cosmos-milik", "cekdulu", PEMILIK, True),
    (COSMOS, P + "-cosmos-x", "/id/cosmos-orang", "cekdulu", "orang-lain", False),
    (SITES, "app-kelompok-lain", "/id/func-lain", "None", "None", False),
]


@butuh_bash
def test_hapus_semua_menghapus_tipe_fase7_hanya_yang_bertag_dan_berurutan(tmp_path: Path) -> None:
    env = _siapkan(tmp_path)
    env["STUB_SEMUA"] = "".join(TAB.join(b[:5]) + "\n" for b in BARIS_FASE7)
    env["STUB_PLAN_FUNC"] = SHIM_PLAN_FUNC.lower()  # dibandingkan tanpa peka huruf besar-kecil
    hasil = _jalankan("99_hapus_semua.sh", env, "reguler-kelompok-27-CD\n")
    assert hasil.returncode == 0, hasil.stderr
    perintah = _perintah_az(tmp_path)
    hapus = [b for b in perintah if " delete" in b]
    diharapkan = [
        ("functionapp delete", "/id/func-milik"),
        ("appservice plan delete --yes", SHIM_PLAN_FUNC),
        ("storage account delete --yes", "/id/st-milik"),
        ("cosmosdb delete --yes", "/id/cosmos-milik"),
    ]
    assert [tuple(b.split(" --ids ")) for b in hapus] == diharapkan
    for _, _, id_, _, _, dihapus in BARIS_FASE7:
        assert (id_ in " ".join(hapus)) == dihapus, id_
    assert (
        "ASP-lain" in hasil.stderr and "storagelain" in hasil.stderr
    )  # diperingatkan, tidak dihapus
    assert not any("group delete" in b for b in perintah)


@butuh_bash
def test_hapus_semua_plan_bertag_tanpa_function_berprefiks_tidak_dihapus(tmp_path: Path) -> None:
    env = _siapkan(tmp_path)
    env["STUB_SEMUA"] = (
        TAB.join(("Microsoft.Web/serverFarms", "ASP-yatim", "/id/plan-yatim", "cekdulu", PEMILIK))
        + "\n"
    )
    env["STUB_PLAN_FUNC"] = ""
    hasil = _jalankan("99_hapus_semua.sh", env, "reguler-kelompok-27-CD\n")
    assert hasil.returncode == 0, hasil.stderr
    assert not [b for b in _perintah_az(tmp_path) if " delete" in b]
    assert "ASP-yatim" in hasil.stderr
