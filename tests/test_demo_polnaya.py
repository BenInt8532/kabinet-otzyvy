"""Полная демо-база (кабинеты максимально полные, чтобы показать, как выглядят все случаи):
--ubrat-demo удаляет демо-отзыв вместе с историей версий, ответами площадки, комментариями и ключами изменений
   (метка «Написал снова, недоволен» считается по истории); настоящие не трогает."""
from __future__ import annotations

import sqlite3
from contextlib import closing

from conftest import dobavit_zadachu
from kabinet import importer

TABLICY = ("istoriya_otzyva", "otvety_pl_istoriya", "kommentarii", "klyuchi_izmenenij", "zadachi", "otvety", "razbor",
           "zhurnal")


def s_istoriej(baza, demo, n):
    oid = dobavit_zadachu(baza, demo=demo, tekst=f"Отзыв {n}")
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        for posle in (1, 1):
            conn.execute("INSERT INTO istoriya_otzyva (otzyv_id, klinika_id, uvideno, izmenen_data, bylo_zvezd, stalo_zvezd, "
                         "posle_otveta) VALUES (?, 1, '2026-12-01', '2026-12-01', 3, 2, ?)", (oid, posle))
        conn.execute("INSERT INTO otvety_pl_istoriya (otzyv_id, prichina, kogda) VALUES (?, 'zamenen', '2026-12-01')", (oid,))
        conn.execute("INSERT INTO kommentarii (otzyv_id, klinika_id, ploshchadka, nomer, kto, zagruzheno) "
                     "VALUES (?, 1, '2ГИС', ?, 'автор', '2026-12-01')", (oid, f"k-{n}"))
        conn.execute("INSERT INTO klyuchi_izmenenij (klyuch, otzyv_id) VALUES (?, ?)", (f"kl-{n}", oid))
        conn.execute("INSERT INTO zhurnal (otzyv_id, klinika_id, rol, kogda, deystvie) VALUES (?, 1, 'система', "
                     "'2026-12-01', 'demo_sluchaj')", (oid,))
    return oid


def test_01_ubrat_demo_s_istoriej(okruzhenie):
    importer.importirovat_vse()
    baza = okruzhenie["baza"]
    demo = s_istoriej(baza, 1, 1)
    nastoyashchij = s_istoriej(baza, 0, 2)
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        conn.execute("UPDATE otvety SET bylo_otzyv_id = ? WHERE otzyv_id = ?", (demo, nastoyashchij))
    assert importer.ubrat_demo(baza) == 1
    with closing(sqlite3.connect(str(baza))) as conn:
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("SELECT COUNT(*) FROM otzyvy WHERE id = ?", (demo,)).fetchone()[0] == 0
        for t in TABLICY:                                                     # имена - константы теста
            assert conn.execute(f"SELECT COUNT(*) FROM {t} WHERE otzyv_id = ?", (demo,)).fetchone()[0] == 0, t
            assert conn.execute(f"SELECT COUNT(*) FROM {t} WHERE otzyv_id = ?", (nastoyashchij,)).fetchone()[0] > 0, t
        assert conn.execute("SELECT bylo_otzyv_id FROM otvety WHERE otzyv_id = ?", (nastoyashchij,)).fetchone()[0] is None
