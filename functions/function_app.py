"""Azure Functions CekDulu (model pemrograman Python v2): event, agregasi, dan statistik.

- ``event_ingest``    POST /api/event      menyimpan satu event ke Cosmos `events`
- ``agregasi_harian`` timer tiap 10 menit  menghitung ulang `statistik` hari ini dan kemarin
- ``statistik_baca``  GET  /api/statistik  mengembalikan statistik 28 hari terakhir

Seluruh logika ada di ``logika.py`` (murni, diuji tanpa Azure). Berkas ini hanya menyambungkan
pemicu ke logika dan membuka Cosmos lewat SDK ``azure-cosmos``.
"""

import json
import logging
import os

import azure.functions as func
import logika
from azure.cosmos import CosmosClient

app = func.FunctionApp(http_auth_level=func.AuthLevel.FUNCTION)

NAMA_DB_BAWAAN = "cekdulu"
_klien: CosmosClient | None = None


def _wadah(nama: str):
    """ContainerProxy untuk `nama`. Klien dibuat sekali per proses."""
    global _klien
    if _klien is None:
        _klien = CosmosClient(os.environ["COSMOS_ENDPOINT"], credential=os.environ["COSMOS_KEY"])
    db = _klien.get_database_client(os.environ.get("COSMOS_DB", NAMA_DB_BAWAAN))
    return db.get_container_client(nama)


def _json(status: int, isi) -> func.HttpResponse:
    return func.HttpResponse(
        json.dumps(isi, ensure_ascii=False),
        status_code=status,
        mimetype="application/json",
        headers={"Cache-Control": "no-store"},
    )


@app.function_name(name="event_ingest")
@app.route(route="event", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def event_ingest(req: func.HttpRequest) -> func.HttpResponse:
    # Tolak lebih awal dari Content-Length; byte sebenarnya dicek lagi di `validasi_event`.
    try:
        panjang = int(req.headers.get("Content-Length", "0"))
    except ValueError:
        panjang = 0
    if panjang > logika.BATAS_BODY_BYTE:
        return _json(400, {"galat": "Body terlalu besar"})
    try:
        status, isi = logika.tangani_ingest(req.get_body(), _wadah(logika.NAMA_EVENTS))
    except Exception as galat:  # noqa: BLE001  # jangan bocorkan detail galat Cosmos ke klien
        logging.error("event_ingest gagal menyimpan (%s)", type(galat).__name__)
        return _json(503, {"galat": "Penyimpanan tidak tersedia"})
    return _json(status, isi)


@app.function_name(name="agregasi_harian")
@app.timer_trigger(schedule="0 */10 * * * *", arg_name="timer", run_on_startup=False)
def agregasi_harian(timer: func.TimerRequest) -> None:
    tanggal = logika.agregasi_harian(_wadah(logika.NAMA_EVENTS), _wadah(logika.NAMA_STATISTIK))
    logging.info("agregasi_harian selesai untuk %s", ", ".join(tanggal))


@app.function_name(name="statistik_baca")
@app.route(route="statistik", methods=["GET"], auth_level=func.AuthLevel.FUNCTION)
def statistik_baca(req: func.HttpRequest) -> func.HttpResponse:
    try:
        isi = logika.baca_statistik(_wadah(logika.NAMA_STATISTIK))
    except Exception as galat:  # noqa: BLE001
        logging.error("statistik_baca gagal membaca (%s)", type(galat).__name__)
        return _json(503, {"galat": "Penyimpanan tidak tersedia"})
    return _json(200, isi)
