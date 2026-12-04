"""Pemeriksaan statik `function_app.py` dan berkas pendukung (tanpa memasang azure-functions).

Berkas diurai dengan `ast`, jadi test tetap jalan di CI biasa. Perilaku fungsinya sendiri diuji
lewat `functions/logika.py`.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

DIR = Path(__file__).resolve().parents[2] / "functions"


def _dekorator(nama_fungsi: str) -> dict[str, ast.Call]:
    pohon = ast.parse((DIR / "function_app.py").read_text(encoding="utf-8"))
    for node in pohon.body:
        if isinstance(node, ast.FunctionDef) and node.name == nama_fungsi:
            return {d.func.attr: d for d in node.decorator_list if isinstance(d, ast.Call)}
    raise AssertionError(f"fungsi {nama_fungsi} tidak ditemukan")


def _kwarg(panggilan: ast.Call, nama: str) -> ast.expr:
    return next(k.value for k in panggilan.keywords if k.arg == nama)


def test_event_ingest_http_post_dengan_kunci_fungsi():
    d = _dekorator("event_ingest")
    rute = d["route"]
    assert ast.literal_eval(_kwarg(rute, "route")) == "event"
    assert ast.literal_eval(_kwarg(rute, "methods")) == ["POST"]
    assert ast.unparse(_kwarg(rute, "auth_level")) == "func.AuthLevel.FUNCTION"


def test_statistik_baca_http_get_dengan_kunci_fungsi():
    rute = _dekorator("statistik_baca")["route"]
    assert ast.literal_eval(_kwarg(rute, "route")) == "statistik"
    assert ast.literal_eval(_kwarg(rute, "methods")) == ["GET"]
    assert ast.unparse(_kwarg(rute, "auth_level")) == "func.AuthLevel.FUNCTION"


def test_agregasi_timer_tiap_10_menit_tanpa_jalan_saat_start():
    timer = _dekorator("agregasi_harian")["timer_trigger"]
    assert ast.literal_eval(_kwarg(timer, "schedule")) == "0 */10 * * * *"
    assert ast.literal_eval(_kwarg(timer, "run_on_startup")) is False


def test_tidak_ada_rute_anonim():
    teks = (DIR / "function_app.py").read_text(encoding="utf-8")
    assert "AuthLevel.ANONYMOUS" not in teks
    assert "AuthLevel.ADMIN" not in teks


def test_function_app_tidak_menaruh_rahasia_atau_teks_pengguna_di_log():
    teks = (DIR / "function_app.py").read_text(encoding="utf-8")
    assert "COSMOS_KEY" in teks and "os.environ" in teks
    for baris in teks.splitlines():
        if "logging." in baris:
            assert "body" not in baris and "get_body" not in baris and "KEY" not in baris


def test_requirements_dikunci_versi_pasti():
    baris = [
        b.strip()
        for b in (DIR / "requirements.txt").read_text().splitlines()
        if b.strip() and not b.startswith("#")
    ]
    nama = {re.split(r"==", b)[0] for b in baris}
    assert {"azure-functions", "azure-cosmos"} <= nama
    assert all(re.fullmatch(r"[A-Za-z0-9_.-]+==\d+(\.\d+)*", b) for b in baris), baris


def test_host_json_memakai_extension_bundle_v4():
    host = json.loads((DIR / "host.json").read_text())
    assert host["version"] == "2.0"
    assert host["extensionBundle"]["id"] == "Microsoft.Azure.Functions.ExtensionBundle"
    assert host["extensionBundle"]["version"] == "[4.*, 5.0.0)"


@pytest.mark.parametrize("nama", ["local.settings.json", ".python_packages/"])
def test_berkas_lokal_di_gitignore(nama):
    ignore = (DIR.parent / ".gitignore").read_text().splitlines()
    assert nama in ignore


def test_logika_tidak_mengimpor_sdk_azure():
    pohon = ast.parse((DIR / "logika.py").read_text(encoding="utf-8"))
    impor: set[str] = set()
    for node in ast.walk(pohon):
        if isinstance(node, ast.Import):
            impor.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            impor.add(node.module.split(".")[0])
    assert "azure" not in impor
