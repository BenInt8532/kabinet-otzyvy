"""Внутренние заметки по отзыву: лента администратора и управляющего, не публикуется.

Администратор и управляющий записывают в карточку то, что известно об отзыве (не только «обратился / нет»).
Заметки только добавляются (не правятся), новые снизу.
Комментарий каждой передачи (туда-обратно) тоже пишется сюда с пометкой направления - история не теряется.
"""
from __future__ import annotations

from . import obshchee, sroki

MAKS_ZAMETKI = 2000
ROL_TEKST = {"administrator": "Администратор", "upravlyayushchij": "Управляющий"}
VID_TEKST = {"administratoru": "передал администратору", "upravlyayushchemu": "передал управляющему"}


def dobavit(conn, otzyv_id: int, klinika_id, rol: str, tekst: str, vid: str | None = None) -> None:
    conn.execute("INSERT INTO zametki (otzyv_id, klinika_id, rol, kogda, tekst, vid) VALUES (?, ?, ?, ?, ?, ?)",
                 (otzyv_id, klinika_id, rol, obshchee.seychas().isoformat(timespec="seconds"), tekst, vid))


def lenta(conn, otzyv_id: int, klinika_id) -> list[dict]:
    """Заметки отзыва своей клиники по порядку добавления: кто (роль словами), когда, пометка передачи, текст."""
    stroki = conn.execute("SELECT rol, kogda, tekst, vid FROM zametki WHERE otzyv_id = ? AND klinika_id = ? ORDER BY id",
                          (otzyv_id, klinika_id)).fetchall()
    itog = []
    for r in stroki:
        d = sroki.iz_iso(r["kogda"])
        itog.append({"kto": ROL_TEKST.get(r["rol"], ""), "kogda": d.strftime("%d.%m.%Y %H:%M") if d else "",
                     "peredacha": VID_TEKST.get(r["vid"] or "", ""), "tekst": r["tekst"]})
    return itog
