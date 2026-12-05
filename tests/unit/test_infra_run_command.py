"""Penjaga pengelolaan VM tanpa SSH (Run Command), pembuatan Admin, dan 15_ssh.sh.

Tidak memanggil Azure: `az` dan `curl` diganti shim di PATH yang mencatat argumen dan menyalin
badan permintaan. Fokusnya keamanan rahasia: isi .env.produksi dan password Admin tidak boleh
muncul di argumen `az`, teks skrip yang dikirim, keluaran, atau log; kegagalan skrip di VM harus
menghentikan skrip lokal; SSH hanya dibuka untuk satu IPv4 /32.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

AKAR = Path(__file__).resolve().parents[2]
INFRA = AKAR / "infra"
BASH = shutil.which("bash")
butuh_bash = pytest.mark.skipif(
    BASH is None or shutil.which("python3") is None, reason="bash/python3"
)

FQDN = "reguler-kelompok-27-cd.japanwest.cloudapp.azure.com"
RAHASIA_PG = "pgrahasia0123456789abcdef"
RAHASIA_SESI = "sesirahasia0123456789abcdef0123456789abcdef"
PASSWORD_ADMIN = "KataSandi-Admin-Uji-9!"  # noqa: S105 (nilai uji)

SHIM_AZ = r"""#!/bin/bash
echo "$*" >> "$STUB_LOG"
case "$*" in
  "account set"*) ;;
  "account show --query name"*) echo langganan-uji ;;
  "account show --query id"*) echo 00000000-0000-0000-0000-000000000000 ;;
  "group show"*) echo japanwest ;;
  "vm show"*"--query tags.proyek"*) printf '%s\n' "${STUB_TAG_VM-cekdulu}" ;;
  "vm show"*"--query location"*) echo japanwest ;;
  "vm get-instance-view"*) printf '%s\n' "${STUB_POWER-PowerState/running}" ;;
  "rest --method put"*)
    for a in "$@"; do
      case "$a" in
        @*)
          cp "${a#@}" "$STUB_BODY"
          d="$(dirname "${a#@}")"
          { ls -ld "$d" | cut -c1-10; ls -l "${a#@}" | cut -c1-10; } >> "$STUB_PERM"
          [ ! -f "$d/pw" ] || ls -l "$d/pw" | cut -c1-10 >> "$STUB_PERM"
          ;;
      esac
    done
    [ -z "${STUB_PUT_GAGAL:-}" ] || { echo "Forbidden" >&2; exit 1; }
    ;;
  "rest --method get"*)
    case "$*" in *'$expand=instanceView'*) cat "$STUB_STATUS" ;; *) echo '{}' ;; esac
    ;;
  "vm run-command show"*)
    # azure-cli 2.93: instanceView selalu null untuk Run Command terkelola (regresi yang dijaga)
    echo '{"name": "x", "provisioningState": "Succeeded", "instanceView": null}'
    ;;
  "vm run-command delete"*) ;;
  "network nsg show"*) printf '%s\n' "${STUB_TAG_NSG-cekdulu}" ;;
  "network nsg rule show"*)
    nama=""
    prev=""
    for a in "$@"; do
      [ "$prev" = "-n" ] && nama="$a"
      prev="$a"
    done
    case " ${STUB_ATURAN_ADA:-} " in *" $nama "*) exit 0 ;; *) exit 3 ;; esac
    ;;
  "network nsg rule list"*)
    case "$*" in
      *ends_with*) printf '%s' "${STUB_SSH_LONGGAR:-}" ;;
      *"name!="*) printf '%s' "${STUB_LAIN:-}" ;;
    esac
    ;;
  "network nsg rule create"*) ;;
  "network nsg rule delete"*) ;;
  "network vnet list"*) ;;
  "resource list"*) ;;
esac
exit 0
"""

SHIM_CURL = r"""#!/bin/bash
echo "curl $*" >> "$STUB_LOG"
SEHAT='{"status":"ok"}'
case "$*" in
  *api.ipify.org*) printf '%s' "${STUB_IP-203.0.113.7}" ;;
  *healthz*) printf '%s' "${STUB_HEALTHZ-$SEHAT}" ;;
esac
exit 0
"""

ISI_ENV = (
    "POSTGRES_USER=cekdulu\nPOSTGRES_DB=cekdulu\n"
    f"POSTGRES_PASSWORD={RAHASIA_PG}\nDOMAIN={FQDN}\nBASE_URL_PUBLIK=https://{FQDN}\n"
    f"KUNCI_SESI_ADMIN={RAHASIA_SESI}\n"
)


def status_json(
    state: str = "Succeeded", kode: int | None = 0, output: str = "ok\nCEKDULU_OK\n"
) -> str:
    # Bentuk `az rest --method get ...?$expand=instanceView` (azure-cli 2.93).
    tampilan = {"executionState": state, "exitCode": kode, "output": output, "error": ""}
    return json.dumps({"properties": {"provisioningState": "Succeeded", "instanceView": tampilan}})


class Lingkungan:
    def __init__(self, tmp_path: Path) -> None:
        self.tmp = tmp_path
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        for nama, isi in (("az", SHIM_AZ), ("curl", SHIM_CURL)):
            shim = bin_dir / nama
            shim.write_text(isi)
            shim.chmod(0o755)
        (tmp_path / "parameter.env").write_text(
            "RESOURCE_GROUP=Resource_Group_25-27\nLOKASI=japanwest\n"
            "NAMA_PREFIKS=reguler-kelompok-27-CD\nPEMILIK=543697\n"
        )
        self.env_produksi = tmp_path / ".env.produksi"
        self.env_produksi.write_text(ISI_ENV)
        self.log = tmp_path / "az.log"
        self.log.write_text("")
        self.body = tmp_path / "body.json"
        self.perm = tmp_path / "perm.txt"
        self.status = tmp_path / "status.json"
        self.status.write_text(status_json())
        self.sementara = tmp_path / "tmpdir"
        self.sementara.mkdir()
        self.env = {
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "PARAMETER_ENV": str(tmp_path / "parameter.env"),
            "ENV_PRODUKSI": str(self.env_produksi),
            "STUB_LOG": str(self.log),
            "STUB_BODY": str(self.body),
            "STUB_STATUS": str(self.status),
            "STUB_PERM": str(self.perm),
            "TMPDIR": str(self.sementara),
            "RC_JEDA_DETIK": "1",
        }

    def jalankan(
        self, skrip: str, *argumen: str, masukan: str = "", **tambahan: str
    ) -> subprocess.CompletedProcess[str]:
        assert BASH is not None
        return subprocess.run(  # noqa: S603
            [BASH, str(INFRA / skrip), *argumen], input=masukan, env={**self.env, **tambahan},
            capture_output=True, text=True, timeout=60, check=False,
        )  # fmt: skip

    def perintah(self) -> list[str]:
        return self.log.read_text().splitlines()

    def badan(self) -> dict:
        return json.loads(self.body.read_text())


@pytest.fixture
def lingkungan(tmp_path: Path) -> Lingkungan:
    return Lingkungan(tmp_path)


def _tanpa_komentar(teks: str) -> str:
    return "\n".join(b for b in teks.splitlines() if not b.lstrip().startswith("#"))


def _skrip_remote(nama: str) -> str:
    teks = (INFRA / nama).read_text(encoding="utf-8")
    cocok = re.search(r"<<'REMOTE'\n(.*?)\nREMOTE\n", teks, re.DOTALL)
    assert cocok, nama
    return cocok.group(1)


def _tidak_bocor(hasil: subprocess.CompletedProcess[str], lingkungan: Lingkungan, *rahasia: str):
    gabungan = hasil.stdout + hasil.stderr + lingkungan.log.read_text()
    for nilai in rahasia:
        assert nilai not in gabungan, "rahasia bocor"
        assert base64.b64encode(nilai.encode()).decode() not in gabungan, "rahasia (base64) bocor"


# ------------------------------------------------------------------ statis


@pytest.mark.parametrize("nama", ["30_deploy.sh", "35_admin.sh", "15_ssh.sh", "10_jaringan.sh"])
def test_sintaks_bash_lulus(nama: str) -> None:
    assert BASH is not None
    hasil = subprocess.run(  # noqa: S603
        [BASH, "-n", str(INFRA / nama)], capture_output=True, text=True, check=False
    )
    assert hasil.returncode == 0, hasil.stderr


def test_semua_skrip_infra_lulus_bash_n() -> None:
    assert BASH is not None
    for skrip in sorted(INFRA.glob("*.sh")):
        hasil = subprocess.run(  # noqa: S603
            [BASH, "-n", str(skrip)], capture_output=True, text=True, check=False
        )
        assert hasil.returncode == 0, f"{skrip.name}: {hasil.stderr}"


@pytest.mark.parametrize("nama", ["30_deploy.sh", "35_admin.sh", "_umum.sh"])
def test_tanpa_ssh_scp_dan_tanpa_skrip_biasa_untuk_rahasia(nama: str) -> None:
    teks = _tanpa_komentar((INFRA / nama).read_text(encoding="utf-8"))
    for terlarang in ("ssh_vm", "SSH_OPSI", "scp ", "ssh -", "KUNCI_PRIVAT"):
        assert terlarang not in teks, f"{nama}: {terlarang}"
    assert not re.search(r"^\s*ssh\s", teks, re.MULTILINE), nama
    # `invoke`, `--scripts`, `--script`, dan `--protected-parameters` (argv) tidak dipakai:
    # skrip dan rahasia lewat badan permintaan (`az rest --body @berkas`).
    for terlarang in ("run-command invoke", "run-command create", "--scripts", "--script ",
                      "--protected-parameters", "--parameters "):  # fmt: skip
        assert terlarang not in teks, f"{nama}: {terlarang}"


def test_rahasia_dikirim_lewat_berkas_dan_az_rest() -> None:
    umum = _tanpa_komentar((INFRA / "_umum.sh").read_text(encoding="utf-8"))
    assert 'az rest --method put --url "$url" --body "@$RC_TMP/body.json"' in umum
    assert "umask 077" in umum and "mktemp -d" in umum
    assert "trap rc_bersihkan EXIT" in umum
    # Keberhasilan diperiksa dari status, exit code, dan penanda, bukan hanya dari "terkirim".
    assert "executionState" in umum and "exitCode" in umum and "grep -qxF" in umum
    admin = _tanpa_komentar((INFRA / "35_admin.sh").read_text(encoding="utf-8"))
    assert "read -rs PASSWORD" in admin
    assert 'printf \'%s\' "$PASSWORD" >"$RC_TMP/pw"' in admin  # builtin printf, bukan argv
    assert "rahasia64:CD_ADMIN_PW_B64=$RC_TMP/pw" in admin
    assert "exec -T -e ADMIN_PASSWORD_BARU app" in admin  # tanpa nilai di argv
    deploy = _tanpa_komentar((INFRA / "30_deploy.sh").read_text(encoding="utf-8"))
    assert "rahasia64:CD_ENV_B64=$ENV_LOKAL" in deploy


@pytest.mark.parametrize("nama", ["30_deploy.sh", "35_admin.sh"])
def test_skrip_remote_posix_strict_dan_tanpa_xtrace(nama: str) -> None:
    remote = _skrip_remote(nama)
    assert remote.startswith("set -eu\n")
    assert "pipefail" in remote and "set -x" not in remote and "env |" not in remote
    assert remote.rstrip().endswith("echo CEKDULU_OK")
    for bashisme in ("[[", "<<<", "declare ", "local ", "=(", "${", "<("):
        if bashisme == "${":  # ${var:?} dan ${var:-} POSIX; yang dilarang ${var,,}, ${var//}, ${!x}
            assert not re.search(r"\$\{[^}]*(,,|\^\^|//|!)", remote), nama
        else:
            assert bashisme not in remote, f"{nama}: {bashisme}"
    for shell in ("sh", "dash", "bash"):
        jalur = shutil.which(shell)
        if jalur is None:
            continue
        hasil = subprocess.run(  # noqa: S603
            [jalur, "-n"], input=remote, capture_output=True, text=True, check=False
        )
        assert hasil.returncode == 0, f"{shell}: {hasil.stderr}"


def test_skrip_remote_tidak_memuat_nilai_rahasia_dan_memakai_runuser_deploy() -> None:
    deploy = _skrip_remote("30_deploy.sh")
    assert 'runuser -u "$u" --' in deploy
    assert "chmod 600" in deploy and "umask 077" in deploy
    assert "unset CD_ENV_B64" in deploy  # tidak diwarisi git/docker
    admin = _skrip_remote("35_admin.sh")
    assert "unset CD_ADMIN_PW_B64" in admin
    assert "echo $ADMIN_PASSWORD_BARU" not in admin and "printenv" not in admin


# ------------------------------------------------------------------ 10_jaringan.sh


@butuh_bash
def test_jaringan_tidak_membuat_aturan_22_dan_tidak_butuh_ip_pemilik(
    lingkungan: Lingkungan,
) -> None:
    hasil = lingkungan.jalankan("10_jaringan.sh")
    assert hasil.returncode == 0, hasil.stderr
    perintah = lingkungan.perintah()
    dibuat = [b for b in perintah if b.startswith("network nsg rule create")]
    assert [b.split(" -n ")[1].split()[0] for b in dibuat] == ["allow-http", "allow-https"]
    assert not [b for b in perintah if "destination-port-ranges 22" in b]
    assert not [b for b in perintah if "allow-ssh" in b and "rule create" in b]


# ------------------------------------------------------------------ 30_deploy.sh


@butuh_bash
def test_deploy_sukses_rahasia_hanya_di_badan_dan_run_command_dihapus(
    lingkungan: Lingkungan,
) -> None:
    hasil = lingkungan.jalankan("30_deploy.sh")
    assert hasil.returncode == 0, hasil.stderr
    _tidak_bocor(hasil, lingkungan, RAHASIA_PG, RAHASIA_SESI)
    perintah = lingkungan.perintah()
    put = [b for b in perintah if b.startswith("rest --method put")]
    assert len(put) == 1
    assert "/virtualMachines/reguler-kelompok-27-CD/runCommands/cekdulu-rc-deploy-" in put[0]
    assert "api-version=2024-11-01" in put[0]
    assert "--body @" in put[0] and RAHASIA_PG not in put[0]
    assert any(b.startswith("vm run-command delete") and "--yes" in b for b in perintah)
    assert not any("ssh" in b.lower() or "scp" in b.lower() for b in perintah)

    badan = lingkungan.badan()
    props = badan["properties"]
    assert badan["location"] == "japanwest"
    assert props["timeoutInSeconds"] == 1800
    assert [p["name"] for p in props["protectedParameters"]] == ["CD_ENV_B64"]
    terkirim = base64.b64decode(props["protectedParameters"][0]["value"]).decode()
    assert terkirim == ISI_ENV  # isi .env.produksi utuh, hanya di protectedParameters
    publik = {p["name"]: p["value"] for p in props["parameters"]}
    assert publik == {
        "CD_USER": "deploy",
        "CD_REPO_URL": "https://github.com/Jakiek/CekDulu",
        "CD_REPO_BRANCH": "main",
    }
    teks_skrip = props["source"]["script"]
    assert RAHASIA_PG not in teks_skrip and RAHASIA_SESI not in teks_skrip
    assert "CEKDULU_OK" in teks_skrip
    # Berkas sementara (badan, kata sandi) tidak tertinggal.
    assert list(lingkungan.sementara.iterdir()) == []


@butuh_bash
def test_deploy_gagal_jika_skrip_di_vm_gagal_walau_kirim_berhasil(lingkungan: Lingkungan) -> None:
    lingkungan.status.write_text(status_json("Failed", 1, "==> kode\n"))
    hasil = lingkungan.jalankan("30_deploy.sh")
    assert hasil.returncode != 0
    assert "Skrip di VM gagal" in hasil.stderr and "exitCode=1" in hasil.stderr
    assert "healthz" not in " ".join(lingkungan.perintah())
    assert any(
        b.startswith("vm run-command delete") for b in lingkungan.perintah()
    )  # tetap dibersihkan
    assert list(lingkungan.sementara.iterdir()) == []


@butuh_bash
def test_deploy_gagal_jika_penanda_sukses_tidak_ada_atau_exit_nol_palsu(
    lingkungan: Lingkungan,
) -> None:
    lingkungan.status.write_text(status_json("Succeeded", 0, "setengah jalan\n"))
    hasil = lingkungan.jalankan("30_deploy.sh")
    assert hasil.returncode != 0 and "Skrip di VM gagal" in hasil.stderr
    lingkungan.status.write_text(status_json("Succeeded", 3, "CEKDULU_OK\n"))
    assert lingkungan.jalankan("30_deploy.sh").returncode != 0
    lingkungan.status.write_text(status_json("TimedOut", 0, "CEKDULU_OK\n"))
    assert lingkungan.jalankan("30_deploy.sh").returncode != 0


@butuh_bash
def test_deploy_run_command_ditolak_berhenti_dan_tidak_membocorkan(lingkungan: Lingkungan) -> None:
    hasil = lingkungan.jalankan("30_deploy.sh", STUB_PUT_GAGAL="1")
    assert hasil.returncode != 0
    assert "Run command ditolak" in hasil.stderr
    _tidak_bocor(hasil, lingkungan, RAHASIA_PG, RAHASIA_SESI)
    assert list(lingkungan.sementara.iterdir()) == []
    # PUT ditolak: tidak ada run command yang perlu dihapus, jadi tidak ada pesan menyesatkan.
    assert not any(b.startswith("vm run-command delete") for b in lingkungan.perintah())
    assert "belum terhapus" not in hasil.stderr


@butuh_bash
@pytest.mark.parametrize(
    ("variabel", "pesan"),
    [("STUB_TAG_VM", "tidak bertag"), ("STUB_POWER", "tidak berjalan")],
)
def test_deploy_menolak_vm_tanpa_tag_atau_tidak_menyala_sebelum_mengirim(
    lingkungan: Lingkungan, variabel: str, pesan: str
) -> None:
    hasil = lingkungan.jalankan(
        "30_deploy.sh", **{variabel: "PowerState/deallocated" if variabel == "STUB_POWER" else ""}
    )
    assert hasil.returncode != 0 and pesan in hasil.stderr
    assert not any(b.startswith("rest ") for b in lingkungan.perintah())


@butuh_bash
def test_deploy_validasi_env_dan_parameter_sebelum_menyentuh_azure(lingkungan: Lingkungan) -> None:
    lingkungan.env_produksi.write_text(ISI_ENV.replace(f"DOMAIN={FQDN}", "DOMAIN=lain.example.com"))
    hasil = lingkungan.jalankan("30_deploy.sh")
    assert hasil.returncode != 0 and "DOMAIN" in hasil.stderr
    assert lingkungan.perintah() == []
    lingkungan.env_produksi.write_text(ISI_ENV + "X=" + "a" * 5000 + "\n")
    hasil = lingkungan.jalankan("30_deploy.sh")
    assert hasil.returncode != 0 and "byte" in hasil.stderr
    assert lingkungan.perintah() == []
    lingkungan.env_produksi.write_text(ISI_ENV)
    for cabang in ("main; id", "$(id)", "a b", "-x", ".rahasia", "/mutlak", "a..b", "fitur/../x"):
        hasil = lingkungan.jalankan("30_deploy.sh", REPO_BRANCH=cabang)
        assert hasil.returncode != 0 and "REPO_BRANCH" in hasil.stderr
    assert lingkungan.perintah() == []


# ------------------------------------------------------------------ 35_admin.sh


@butuh_bash
def test_admin_password_hanya_lewat_stdin_dan_protected_parameter(lingkungan: Lingkungan) -> None:
    lingkungan.status.write_text(status_json(output="Admin 'ketua' dibuat.\nCEKDULU_OK\n"))
    masukan = f"{PASSWORD_ADMIN}\n{PASSWORD_ADMIN}\n"
    hasil = lingkungan.jalankan("35_admin.sh", "--username", "ketua", masukan=masukan)
    assert hasil.returncode == 0, hasil.stderr
    _tidak_bocor(hasil, lingkungan, PASSWORD_ADMIN)
    assert "Admin 'ketua' dibuat." in hasil.stdout
    props = lingkungan.badan()["properties"]
    assert [p["name"] for p in props["protectedParameters"]] == ["CD_ADMIN_PW_B64"]
    nilai = base64.b64decode(props["protectedParameters"][0]["value"]).decode()
    assert nilai == PASSWORD_ADMIN
    assert {p["name"]: p["value"] for p in props["parameters"]} == {
        "CD_USER": "deploy",
        "CD_ADMIN_USER": "ketua",
    }
    assert props["timeoutInSeconds"] == 300
    assert PASSWORD_ADMIN not in props["source"]["script"]
    assert any(b.startswith("vm run-command delete") for b in lingkungan.perintah())
    assert list(lingkungan.sementara.iterdir()) == []


@butuh_bash
def test_admin_password_tidak_sama_atau_pendek_ditolak_sebelum_azure(
    lingkungan: Lingkungan,
) -> None:
    hasil = lingkungan.jalankan(
        "35_admin.sh", "--username", "ketua", masukan="satu-satu-satu-1\ndua-dua-dua-22\n"
    )
    assert hasil.returncode != 0 and "tidak sama" in hasil.stderr
    hasil = lingkungan.jalankan("35_admin.sh", "--username", "ketua", masukan="pendek\npendek\n")
    assert hasil.returncode != 0 and "minimal 12" in hasil.stderr
    assert lingkungan.perintah() == []


@butuh_bash
def test_admin_menolak_username_tidak_valid_dan_argumen_password(lingkungan: Lingkungan) -> None:
    for nama in ("Ketua", "ab", "a b", "k;id", "-x"):
        hasil = lingkungan.jalankan("35_admin.sh", "--username", nama, masukan="x\nx\n")
        assert hasil.returncode != 0, nama
    hasil = lingkungan.jalankan("35_admin.sh", "--password", PASSWORD_ADMIN, masukan="")
    assert hasil.returncode != 0
    assert PASSWORD_ADMIN not in hasil.stdout + hasil.stderr  # nilai argumen tidak diulang
    assert lingkungan.perintah() == []


@butuh_bash
def test_admin_gagal_di_vm_menghentikan_skrip_tanpa_membocorkan_password(
    lingkungan: Lingkungan,
) -> None:
    lingkungan.status.write_text(status_json("Failed", 2, "Gagal: password terlalu lemah\n"))
    masukan = f"{PASSWORD_ADMIN}\n{PASSWORD_ADMIN}\n"
    hasil = lingkungan.jalankan("35_admin.sh", "--username", "ketua", masukan=masukan)
    assert hasil.returncode != 0 and "Skrip di VM gagal" in hasil.stderr
    _tidak_bocor(hasil, lingkungan, PASSWORD_ADMIN)
    assert list(lingkungan.sementara.iterdir()) == []


# ------------------------------------------------------------------ 15_ssh.sh


def _aturan_dibuat(lingkungan: Lingkungan) -> list[str]:
    return [b for b in lingkungan.perintah() if b.startswith("network nsg rule create")]


@butuh_bash
def test_ssh_buka_membuat_aturan_hanya_dari_ip_deteksi_32(lingkungan: Lingkungan) -> None:
    hasil = lingkungan.jalankan("15_ssh.sh", "buka")
    assert hasil.returncode == 0, hasil.stderr
    buat = _aturan_dibuat(lingkungan)
    assert len(buat) == 1
    assert "-n allow-ssh-sementara" in buat[0]
    assert "--source-address-prefixes 203.0.113.7/32" in buat[0]
    assert "--destination-port-ranges 22" in buat[0]
    assert (
        "--priority 100" in buat[0] and "--access Allow" in buat[0] and "--protocol Tcp" in buat[0]
    )
    assert "--direction Inbound" in buat[0]
    assert "Internet" not in buat[0] and "0.0.0.0" not in buat[0]  # noqa: S104
    assert "tutup" in hasil.stderr  # pengingat
    assert any(b.startswith("curl -4 ") and "api.ipify.org" in b for b in lingkungan.perintah())


@butuh_bash
@pytest.mark.parametrize(
    "jawaban",
    [
        "",
        "<html>error</html>",
        "2001:db8::1",  # IPv6
        "0.0.0.0",  # noqa: S104
        "256.1.1.1",
        "203.0.113.7/24",
        "203.0.113.7\n0.0.0.0/0",
        "1.2.3",
        "*",
        "Internet",
        "10.1.2.3",  # RFC 1918
        "172.16.0.1",
        "172.31.255.254",
        "192.168.0.10",
        "100.64.0.1",  # CGNAT
        "100.127.255.254",
        "127.0.0.1",  # loopback
        "169.254.169.254",  # link-local / metadata Azure
        "0.1.2.3",
        "224.0.0.1",  # multicast
        "255.255.255.255",
        "01.2.3.4",  # nol di depan
        "203.000.113.7",
        "203.0.113.07",
    ],
)
def test_ssh_buka_menolak_jawaban_ip_tidak_valid(lingkungan: Lingkungan, jawaban: str) -> None:
    hasil = lingkungan.jalankan("15_ssh.sh", "buka", STUB_IP=jawaban)
    assert hasil.returncode != 0
    assert _aturan_dibuat(lingkungan) == []


@butuh_bash
def test_ssh_buka_menghapus_aturan_lama_yang_berprioritas_sama(lingkungan: Lingkungan) -> None:
    hasil = lingkungan.jalankan("15_ssh.sh", "buka", STUB_ATURAN_ADA="allow-ssh-pemilik")
    assert hasil.returncode == 0, hasil.stderr
    perintah = lingkungan.perintah()
    hapus = [i for i, b in enumerate(perintah) if b.startswith("network nsg rule delete")]
    buat = [i for i, b in enumerate(perintah) if b.startswith("network nsg rule create")]
    assert len(hapus) == 1 and "-n allow-ssh-pemilik" in perintah[hapus[0]]
    assert hapus[0] < buat[0]


@butuh_bash
def test_ssh_tutup_menghapus_kedua_aturan_dan_hanya_yang_ada(lingkungan: Lingkungan) -> None:
    hasil = lingkungan.jalankan(
        "15_ssh.sh", "tutup", STUB_ATURAN_ADA="allow-ssh-sementara allow-ssh-pemilik allow-http"
    )
    assert hasil.returncode == 0, hasil.stderr
    hapus = [b for b in lingkungan.perintah() if b.startswith("network nsg rule delete")]
    assert sorted(b.split(" -n ")[1].split()[0] for b in hapus) == [
        "allow-ssh-pemilik",
        "allow-ssh-sementara",
    ]
    lingkungan.log.write_text("")
    assert lingkungan.jalankan("15_ssh.sh", "tutup").returncode == 0
    assert not [b for b in lingkungan.perintah() if "rule delete" in b]


@butuh_bash
def test_ssh_status_tidak_mengubah_apa_pun(lingkungan: Lingkungan) -> None:
    hasil = lingkungan.jalankan("15_ssh.sh", "status")
    assert hasil.returncode == 0, hasil.stderr
    assert not [b for b in lingkungan.perintah() if "rule create" in b or "rule delete" in b]
    assert not any(b.startswith("curl") for b in lingkungan.perintah())


@butuh_bash
@pytest.mark.parametrize("argumen", [[], ["hapus"], ["buka", "0.0.0.0/0"], ["BUKA"]])
def test_ssh_aksi_tidak_dikenal_ditolak_sebelum_azure(
    lingkungan: Lingkungan, argumen: list[str]
) -> None:
    hasil = lingkungan.jalankan("15_ssh.sh", *argumen)
    assert hasil.returncode != 0
    assert lingkungan.perintah() == []


@butuh_bash
def test_ssh_menolak_nsg_tanpa_tag_proyek(lingkungan: Lingkungan) -> None:
    hasil = lingkungan.jalankan("15_ssh.sh", "buka", STUB_TAG_NSG="")
    assert hasil.returncode != 0 and "bertag" in hasil.stderr
    assert _aturan_dibuat(lingkungan) == []


# ---------------------------------------------------------- polling, izin berkas, migrasi NSG


@butuh_bash
def test_polling_macet_running_berhenti_setelah_batas_dan_menghapus_run_command(
    lingkungan: Lingkungan,
) -> None:
    lingkungan.status.write_text(status_json("Running", None, "setengah\n"))
    hasil = lingkungan.jalankan(
        "30_deploy.sh",
        RC_BATAS_DEPLOY_DETIK="1",
        RC_TAMBAHAN_TUNGGU_DETIK="1",
        RC_JEDA_DETIK="1",
    )
    assert hasil.returncode != 0
    assert "belum selesai setelah" in hasil.stderr
    perintah = lingkungan.perintah()
    # (1 + 1) / 1 + 1 = 3 putaran baca status, lalu run command dihapus oleh trap EXIT.
    assert len([b for b in perintah if b.startswith("rest --method get")]) == 3
    assert any(b.startswith("vm run-command delete") for b in perintah)
    assert list(lingkungan.sementara.iterdir()) == []


@butuh_bash
def test_berkas_sementara_direktori_0700_dan_berkas_0600_saat_dikirim(
    lingkungan: Lingkungan,
) -> None:
    assert lingkungan.jalankan("30_deploy.sh").returncode == 0
    assert lingkungan.perm.read_text().split() == ["drwx------", "-rw-------"]
    lingkungan.perm.write_text("")
    masukan = f"{PASSWORD_ADMIN}\n{PASSWORD_ADMIN}\n"
    assert (
        lingkungan.jalankan("35_admin.sh", "--username", "ketua", masukan=masukan).returncode == 0
    )
    # direktori, badan, dan berkas kata sandi (ada di direktori itu saat PUT)
    assert lingkungan.perm.read_text().split() == ["drwx------", "-rw-------", "-rw-------"]


@butuh_bash
def test_jaringan_migrasi_menghapus_allow_ssh_pemilik_sebelum_membuat_aturan(
    lingkungan: Lingkungan,
) -> None:
    hasil = lingkungan.jalankan("10_jaringan.sh", STUB_ATURAN_ADA="allow-ssh-pemilik")
    assert hasil.returncode == 0, hasil.stderr
    assert "Aturan SSH lama allow-ssh-pemilik" in hasil.stdout
    perintah = lingkungan.perintah()
    hapus = [i for i, b in enumerate(perintah) if b.startswith("network nsg rule delete")]
    buat = [i for i, b in enumerate(perintah) if b.startswith("network nsg rule create")]
    assert len(hapus) == 1 and "-n allow-ssh-pemilik" in perintah[hapus[0]]
    assert hapus[0] < min(buat)
    assert len(buat) == 2  # hanya http dan https


@butuh_bash
def test_jaringan_tanpa_aturan_lama_tidak_menghapus_apa_pun(lingkungan: Lingkungan) -> None:
    hasil = lingkungan.jalankan("10_jaringan.sh", STUB_ATURAN_ADA="allow-ssh-sementara")
    assert hasil.returncode == 0, hasil.stderr
    assert not [b for b in lingkungan.perintah() if "rule delete" in b]


@butuh_bash
def test_jaringan_menolak_allow_ssh_sementara_yang_bukan_32(lingkungan: Lingkungan) -> None:
    # Kueri JMESPath melaporkan aturan sementara dengan sumber `*` / bukan /32 / sumber jamak.
    hasil = lingkungan.jalankan("10_jaringan.sh", STUB_SSH_LONGGAR="allow-ssh-sementara")
    assert hasil.returncode != 0
    assert "bukan /32" in hasil.stderr
    # Aturan allow lain di luar rencana (mis. dibuat tangan) tetap ditolak.
    hasil = lingkungan.jalankan("10_jaringan.sh", STUB_LAIN="allow-lain")
    assert hasil.returncode != 0 and "di luar rencana" in hasil.stderr


def _kueri_ssh_longgar() -> str:
    teks = (INFRA / "10_jaringan.sh").read_text(encoding="utf-8")
    cocok = re.search(r'--query "(\[\?name==\'\$NAMA_ATURAN_SSH\' && \(.*?)" -o tsv', teks)
    assert cocok
    return cocok.group(1).replace("\\`", "`").replace("$NAMA_ATURAN_SSH", "allow-ssh-sementara")


def test_kueri_ssh_longgar_benar_dan_aman_terhadap_null() -> None:
    jmespath = pytest.importorskip("jmespath")
    kueri = _kueri_ssh_longgar()
    nama = "allow-ssh-sementara"

    def hasil(aturan: dict) -> list[str]:
        return jmespath.search(kueri, [{"name": nama, **aturan}])

    assert hasil({"sourceAddressPrefix": "203.0.113.7/32", "sourceAddressPrefixes": []}) == []
    assert hasil({"sourceAddressPrefix": "203.0.113.7/32", "sourceAddressPrefixes": None}) == []
    assert hasil({"sourceAddressPrefix": "*"}) == [nama]
    assert hasil({"sourceAddressPrefix": "Internet"}) == [nama]
    assert hasil({"sourceAddressPrefix": "203.0.113.0/24"}) == [nama]
    assert hasil({"sourceAddressPrefix": None, "sourceAddressPrefixes": ["1.2.3.4/32"]}) == [nama]
    assert hasil({"sourceAddressPrefix": None}) == [nama]  # null tanpa daftar: tidak melempar galat
    assert hasil(
        {"sourceAddressPrefix": "1.2.3.4/32", "sourceAddressPrefixes": ["9.9.9.9/32"]}
    ) == [nama]
    assert jmespath.search(kueri, [{"name": "allow-http", "sourceAddressPrefix": None}]) == []


# ------------------------------------------------------------------ skrip REMOTE dijalankan
# Skrip yang dikirim ke VM dijalankan dengan `sh` (dash) dan stub `runuser`, `docker`, `git`,
# `cloud-init`, `chown`. Dua pelari: lokal (dash di mesin ini) dan container ubuntu:24.04, tempat
# sh = dash seperti di VM sebenarnya (dilewati bila Docker atau citranya tidak ada).

STUB = {
    "runuser": '#!/bin/sh\nshift 3\nexec "$@"\n',
    "cloud-init": "#!/bin/sh\nexit ${STUB_CLOUDINIT:-0}\n",
    "chown": "#!/bin/sh\nexit 0\n",
    "git": r"""#!/bin/sh
echo "git $*" >> "$STUB_DIR/git.log"
[ -z "${CD_ENV_B64-}" ] || echo BOCOR >> "$STUB_DIR/bocor"
case "$*" in
  *clone*)
    for d; do :; done
    mkdir -p "$d/.git" "$d/deploy" "$d/docker"
    if [ -z "${STUB_TANPA_DEPLOY:-}" ]; then
      : > "$d/deploy/compose.prod.yml"
      echo 'uvicorn --proxy-headers' > "$d/docker/entrypoint.sh"
    fi
    ;;
  *"log -1"*) echo "commit abc1234 stub" ;;
esac
exit 0
""",
    "docker": r"""#!/bin/sh
echo "docker $*" >> "$STUB_DIR/docker.log"
[ -z "${CD_ENV_B64-}" ] || echo BOCOR >> "$STUB_DIR/bocor"
[ -z "${CD_ADMIN_PW_B64-}" ] || echo BOCOR >> "$STUB_DIR/bocor"
case "$*" in
  "--version") echo "Docker version stub" ;;
  "compose version") echo "Docker Compose version stub" ;;
  *"exec -T"*)
    printf '%s' "${ADMIN_PASSWORD_BARU-<tidak-ada>}" > "$STUB_DIR/pw_terlihat"
    echo "Admin 'ketua' dibuat."
    ;;
  *"up -d"*)
    if [ -n "${STUB_COMPOSE_GAGAL:-}" ]; then echo "build error stub" >&2; exit 1; fi
    echo "container started"
    ;;
esac
exit 0
""",
}
SHELL_LOKAL = shutil.which("dash") or shutil.which("sh")
DOCKER = shutil.which("docker")
PATH_ASLI = os.environ["PATH"]
PASSWORD_REMOTE = "S3cret pass!\"$x'`y"  # noqa: S105 (karakter khusus shell)


def _ada_ubuntu() -> bool:
    if DOCKER is None:
        return False
    hasil = subprocess.run(  # noqa: S603
        [DOCKER, "image", "inspect", "ubuntu:24.04"], capture_output=True, check=False, timeout=30
    )
    return hasil.returncode == 0


class Remote:
    def __init__(self, tmp_path: Path, pelari: str) -> None:
        self.tmp = tmp_path
        self.pelari = pelari
        self.stub = tmp_path / "stub"
        self.stub.mkdir()
        for nama, isi in STUB.items():
            (self.stub / nama).write_text(isi)
            (self.stub / nama).chmod(0o755)
        self.dir = tmp_path / "rumah" / "cekdulu"

    def jalankan(self, nama: str, **env: str) -> subprocess.CompletedProcess[str]:
        remote = self.tmp / f"{nama}.sh"
        remote.write_text(_skrip_remote(f"{nama}.sh") + "\n", encoding="utf-8")
        variabel = {"STUB_DIR": str(self.tmp), "CD_USER": "deploy", "CD_DIR": str(self.dir), **env}
        if self.pelari == "lokal":
            assert SHELL_LOKAL is not None
            return subprocess.run(  # noqa: S603
                [SHELL_LOKAL, str(remote)],
                env={**os.environ, **variabel, "PATH": f"{self.stub}{os.pathsep}{PATH_ASLI}"},
                capture_output=True, text=True, timeout=60, check=False,
            )  # fmt: skip
        assert DOCKER is not None
        opsi = [x for k, v in variabel.items() for x in ("-e", f"{k}={v}")]
        return subprocess.run(  # noqa: S603
            [DOCKER, "run", "--rm", "-v", f"{self.tmp}:{self.tmp}", "-w", str(self.tmp), *opsi,
             "ubuntu:24.04", "sh", "-c", 'PATH="$STUB_DIR/stub:$PATH"; export PATH; exec sh "$1"',
             "_", str(remote)],
            capture_output=True, text=True, timeout=180, check=False,
        )  # fmt: skip


@pytest.fixture(params=["lokal", "ubuntu"])
def remote(request: pytest.FixtureRequest, tmp_path: Path) -> Remote:
    if request.param == "lokal" and SHELL_LOKAL is None:
        pytest.skip("sh/dash tidak tersedia")
    if request.param == "ubuntu" and not _ada_ubuntu():
        pytest.skip("Docker atau citra ubuntu:24.04 tidak tersedia")
    return Remote(tmp_path, request.param)


def _b64(teks: str) -> str:
    return base64.b64encode(teks.encode()).decode()


def test_remote_deploy_sukses_lalu_ulang_lewat_jalur_pull(remote: Remote) -> None:
    env_b64 = _b64(ISI_ENV)
    hasil = remote.jalankan(
        "30_deploy", CD_REPO_URL="https://example.com/r", CD_REPO_BRANCH="main", CD_ENV_B64=env_b64
    )
    assert hasil.returncode == 0, hasil.stderr
    assert hasil.stdout.rstrip().endswith("CEKDULU_OK")
    berkas = remote.dir / ".env.produksi"
    assert berkas.read_text() == ISI_ENV
    assert stat_mode(berkas) == 0o600
    assert [p.name for p in remote.dir.iterdir() if p.name.startswith(".env.produksi.")] == []
    docker = (remote.tmp / "docker.log").read_text()
    assert "compose --env-file .env.produksi -f deploy/compose.prod.yml up -d --build" in docker
    assert "compose --env-file .env.produksi -f deploy/compose.prod.yml ps" in docker
    assert not (remote.tmp / "bocor").exists()  # CD_ENV_B64 tidak diwarisi git/docker
    gabungan = hasil.stdout + hasil.stderr + (remote.tmp / "git.log").read_text() + docker
    assert RAHASIA_PG not in gabungan and env_b64 not in gabungan
    # Jalankan ulang: repo sudah ada, jalurnya fetch/checkout/pull (bukan clone).
    (remote.tmp / "git.log").write_text("")
    hasil = remote.jalankan(
        "30_deploy", CD_REPO_URL="https://example.com/r", CD_REPO_BRANCH="main", CD_ENV_B64=env_b64
    )
    assert hasil.returncode == 0, hasil.stderr
    git = (remote.tmp / "git.log").read_text()
    assert "fetch --prune origin main" in git and "pull --ff-only origin main" in git
    assert "clone" not in git


def test_remote_deploy_gagal_tidak_mencetak_penanda_sukses(remote: Remote) -> None:
    dasar = {"CD_REPO_URL": "https://example.com/r", "CD_REPO_BRANCH": "main"}
    # docker compose up gagal
    hasil = remote.jalankan("30_deploy", **dasar, CD_ENV_B64=_b64(ISI_ENV), STUB_COMPOSE_GAGAL="1")
    assert hasil.returncode != 0 and "CEKDULU_OK" not in hasil.stdout
    assert "docker compose up gagal" in hasil.stderr and "build error stub" in hasil.stderr
    assert [p.name for p in remote.dir.iterdir() if p.name.startswith(".env.produksi.")] == []
    # berkas deploy belum ada di cabang
    sisa = remote.tmp / "rumah"
    shutil.rmtree(sisa, ignore_errors=True)
    hasil = remote.jalankan("30_deploy", **dasar, CD_ENV_B64=_b64(ISI_ENV), STUB_TANPA_DEPLOY="1")
    assert hasil.returncode == 1 and "push/merge dulu" in hasil.stderr
    assert "CEKDULU_OK" not in hasil.stdout
    # cloud-init gagal (kode 1) menghentikan; kode 2 (degraded) hanya peringatan
    shutil.rmtree(sisa, ignore_errors=True)
    hasil = remote.jalankan("30_deploy", **dasar, CD_ENV_B64=_b64(ISI_ENV), STUB_CLOUDINIT="1")
    assert hasil.returncode == 1 and "cloud-init gagal" in hasil.stderr
    shutil.rmtree(sisa, ignore_errors=True)
    hasil = remote.jalankan("30_deploy", **dasar, CD_ENV_B64=_b64(ISI_ENV), STUB_CLOUDINIT="2")
    assert hasil.returncode == 0 and "degraded" in hasil.stdout
    # parameter rahasia rusak/kosong: berhenti sebelum compose
    shutil.rmtree(sisa, ignore_errors=True)
    (remote.tmp / "docker.log").write_text("")
    for rusak in (_b64("bukan env"), "###"):
        hasil = remote.jalankan("30_deploy", **dasar, CD_ENV_B64=rusak)
        assert hasil.returncode != 0 and "CEKDULU_OK" not in hasil.stdout
        assert "up -d" not in (remote.tmp / "docker.log").read_text()


def test_remote_admin_password_sampai_lewat_lingkungan_bukan_argv(remote: Remote) -> None:
    remote.dir.mkdir(parents=True)
    (remote.dir / ".env.produksi").write_text(ISI_ENV)
    hasil = remote.jalankan(
        "35_admin", CD_ADMIN_USER="ketua", CD_ADMIN_PW_B64=_b64(PASSWORD_REMOTE)
    )
    assert hasil.returncode == 0, hasil.stderr
    assert hasil.stdout.rstrip().endswith("CEKDULU_OK") and "Admin 'ketua' dibuat." in hasil.stdout
    assert (
        remote.tmp / "pw_terlihat"
    ).read_text() == PASSWORD_REMOTE  # dibaca proses exec dari env
    docker = (remote.tmp / "docker.log").read_text()
    assert (
        "exec -T -e ADMIN_PASSWORD_BARU app python -m app.tugas.buat_admin --username ketua"
        in docker
    )
    for bocor in (PASSWORD_REMOTE, _b64(PASSWORD_REMOTE)):
        assert bocor not in docker + hasil.stdout + hasil.stderr
    assert not (remote.tmp / "bocor").exists()


def test_remote_admin_gagal_tanpa_env_atau_password_kosong(remote: Remote) -> None:
    hasil = remote.jalankan("35_admin", CD_ADMIN_USER="ketua", CD_ADMIN_PW_B64=_b64("abc"))
    assert hasil.returncode == 1 and ".env.produksi tidak ada" in hasil.stderr
    assert "CEKDULU_OK" not in hasil.stdout
    remote.dir.mkdir(parents=True)
    (remote.dir / ".env.produksi").write_text(ISI_ENV)
    hasil = remote.jalankan("35_admin", CD_ADMIN_USER="ketua", CD_ADMIN_PW_B64="")
    assert hasil.returncode != 0 and "CEKDULU_OK" not in hasil.stdout
    assert not (remote.tmp / "docker.log").exists()


def stat_mode(jalur: Path) -> int:
    return jalur.stat().st_mode & 0o777


@butuh_bash
def test_status_dibaca_lewat_az_rest_get_expand_bukan_run_command_show(
    lingkungan: Lingkungan,
) -> None:
    # `az vm run-command show --instance-view` mengembalikan instanceView null di azure-cli 2.93;
    # shim meniru itu, jadi skrip yang masih memakainya tidak akan pernah melihat "selesai".
    hasil = lingkungan.jalankan("30_deploy.sh")
    assert hasil.returncode == 0, hasil.stderr
    perintah = lingkungan.perintah()
    assert not any(b.startswith("vm run-command show") for b in perintah)
    ambil = [b for b in perintah if b.startswith("rest --method get")]
    assert ambil and all("api-version=2024-11-01&$expand=instanceView" in b for b in ambil)
    put = next(b for b in perintah if b.startswith("rest --method put"))
    assert ambil[0].split("--url ")[1].split("?")[0] == put.split("--url ")[1].split("?")[0]


@butuh_bash
def test_status_dengan_karakter_kontrol_mentah_di_output_tetap_terbaca(
    lingkungan: Lingkungan,
) -> None:
    # az dapat mencetak newline/tab mentah di dalam string JSON `output` (json.loads strict gagal).
    mentah = status_json(output="baris1\nCEKDULU_OK\n").replace("\\n", "\n").replace("\\t", "\t")
    assert "\n" in mentah and "\\n" not in mentah
    lingkungan.status.write_text(mentah)
    hasil = lingkungan.jalankan("30_deploy.sh")
    assert hasil.returncode == 0, hasil.stderr
    assert "baris1" in hasil.stdout


@butuh_bash
def test_provisioning_failed_tanpa_instance_view_dianggap_gagal(lingkungan: Lingkungan) -> None:
    lingkungan.status.write_text(
        json.dumps({"properties": {"provisioningState": "Failed", "instanceView": None}})
    )
    hasil = lingkungan.jalankan("30_deploy.sh")
    assert hasil.returncode != 0 and "state=Failed" in hasil.stderr
    assert any(b.startswith("vm run-command delete") for b in lingkungan.perintah())
