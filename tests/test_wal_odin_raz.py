"""Режим WAL включается один раз на базу под замком: одновременные первые запросы к «холодной» базе не падают
«database is locked» (раньше PRAGMA journal_mode=WAL выполнялась в каждом соединении)."""
from __future__ import annotations

import sqlite3
import threading
from contextlib import closing

from kabinet import obshchee

POTOKOV = 8
PROGONOV = 15


def _odnovremenno(put) -> list[str]:
    barjer = threading.Barrier(POTOKOV, timeout=10)
    oshibki: list[str] = []

    def zapros(i):
        try:
            barjer.wait()
            with obshchee.soedinenie(put) as conn:
                conn.execute("CREATE TABLE IF NOT EXISTS t (i INTEGER)")
                conn.execute("INSERT INTO t (i) VALUES (?)", (i,))
        except Exception as e:     # noqa: BLE001 - суть теста: ни один из одновременных запросов не падает
            oshibki.append(f"{type(e).__name__}: {e}")

    potoki = [threading.Thread(target=zapros, args=(i,)) for i in range(POTOKOV)]
    for p in potoki:
        p.start()
    for p in potoki:
        p.join(timeout=30)
    assert not any(p.is_alive() for p in potoki)
    return oshibki


def test_holodnaya_baza_odnovremennye_zaprosy_bez_oshibok(tmp_path):
    for n in range(PROGONOV):
        put = tmp_path / f"holodnaya-{n}.db"          # файла ещё нет - самая «холодная» база
        assert _odnovremenno(put) == []
        with closing(sqlite3.connect(str(put))) as conn:
            assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
            assert conn.execute("SELECT COUNT(*) FROM t").fetchone()[0] == POTOKOV


def test_wal_stavitsya_odin_raz(tmp_path, monkeypatch):
    vyzovy = []
    nastoyashchij = obshchee.sqlite3.connect

    def schitat(*a, **k):
        vyzovy.append(a[0])
        return nastoyashchij(*a, **k)

    put = tmp_path / "odin-raz.db"
    monkeypatch.setattr(obshchee.sqlite3, "connect", schitat)
    for _ in range(3):
        with obshchee.soedinenie(put) as conn:
            conn.execute("SELECT 1").fetchone()
    # первое открытие - отдельное соединение для режима + рабочее; дальше - только рабочие
    assert len(vyzovy) == 4
    assert str(put.resolve()) in obshchee._WAL_VKLYUCHEN
