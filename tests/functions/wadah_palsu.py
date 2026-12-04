"""Container Cosmos palsu di memori: cukup meniru bagian ContainerProxy yang dipakai Function."""

from __future__ import annotations

import copy
import re
from typing import Any


class KonflikId(Exception):  # noqa: N818  # meniru CosmosResourceExistsError
    """create_item dengan (partition key, id) yang sudah ada."""


class WadahPalsu:
    """Menyimpan dokumen per (tanggal, id), seperti container dengan partition key `/tanggal`.

    Dokumen yang ditulis diberi field sistem Cosmos (`_rid`, `_etag`, `_ts`) supaya test
    bisa memastikan field itu tidak bocor ke klien.
    """

    def __init__(self, awal: list[dict[str, Any]] | None = None) -> None:
        self._isi: dict[tuple[str, str], dict[str, Any]] = {}
        self.kueri: list[dict[str, Any]] = []
        for dokumen in awal or []:
            self._simpan(dokumen)

    def _simpan(self, dokumen: dict[str, Any]) -> None:
        salinan = copy.deepcopy(dokumen)
        salinan.update({"_rid": "rid", "_etag": "etag", "_ts": 1})
        self._isi[(salinan["tanggal"], salinan["id"])] = salinan

    @property
    def dokumen(self) -> list[dict[str, Any]]:
        return [copy.deepcopy(d) for d in self._isi.values()]

    def create_item(self, body: dict[str, Any]) -> dict[str, Any]:
        kunci = (body["tanggal"], body["id"])
        if kunci in self._isi:
            raise KonflikId
        self._simpan(body)
        return body

    def upsert_item(self, body: dict[str, Any]) -> dict[str, Any]:
        self._simpan(body)
        return body

    def query_items(
        self,
        query: str,
        parameters: list[dict[str, Any]] | None = None,
        partition_key: str | None = None,
        enable_cross_partition_query: bool | None = None,
    ) -> list[dict[str, Any]]:
        parameter = {p["name"]: p["value"] for p in parameters or []}
        self.kueri.append({"query": query, "parameter": parameter, "partition_key": partition_key})
        if "@tanggal" in parameter:
            # Kueri satu partisi: Function wajib menyebut partition_key yang sama.
            assert partition_key == parameter["@tanggal"], "kueri harus satu partisi"
            baris = [d for (tgl, _), d in self._isi.items() if tgl == parameter["@tanggal"]]
        elif "@dari" in parameter and "@sampai" in parameter:
            assert enable_cross_partition_query is True, "kueri lintas partisi harus diizinkan"
            baris = [
                d
                for d in self._isi.values()
                if parameter["@dari"] <= d["tanggal"] <= parameter["@sampai"]
            ]
        else:  # pragma: no cover - kueri yang tidak dikenal berarti test perlu diperbarui
            raise AssertionError(f"kueri tidak dikenal: {query}")
        proyeksi = re.findall(r"c\.(\w+)", query.split("FROM")[0])
        if query.startswith("SELECT *"):
            return [copy.deepcopy(d) for d in baris]
        return [{k: d[k] for k in proyeksi if k in d} for d in baris]
