"""Журнал изменений: кто, когда и что поменял в данных отзыва.

Пишется во всех местах, где кабинет меняет данные по действию человека (правка ответа, «Опубликовал», короткий ответ,
передачи, «Обратился» и итог, «Разобрал» и заметка управляющего, заметки, «Взять ещё»). Запись идёт тем же соединением,
что и само изменение, поэтому попадает в ту же транзакцию (obshchee.soedinenie: commit при успехе, откат при ошибке).
Таблица zhurnal создаётся в baza.sozdat_shemu. На экран журнал пока не выводится.
"""
from __future__ import annotations

from . import obshchee


def _tekst(znachenie) -> str | None:
    return None if znachenie is None else str(znachenie)


def zapisat(conn, otzyv_id: int, klinika_id, rol: str, deystvie: str, pole: str | None = None,
            bylo=None, stalo=None) -> None:
    """Одна строка журнала. Единственное место, где пишется таблица zhurnal."""
    conn.execute(
        "INSERT INTO zhurnal (otzyv_id, klinika_id, rol, kogda, deystvie, pole, bylo, stalo) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (otzyv_id, klinika_id, rol, obshchee.seychas().isoformat(timespec="seconds"), deystvie, pole,
         _tekst(bylo), _tekst(stalo)))


def zapisat_polya(conn, otzyv_id: int, klinika_id, rol: str, deystvie: str, bylo: dict, stalo: dict) -> None:
    """По строке на каждое изменившееся поле (порядок - как в stalo). Ничего не изменилось (повторное нажатие) -
    одна строка без поля: действие было, данные те же."""
    izmeneno = [k for k in stalo if _tekst(bylo.get(k)) != _tekst(stalo[k])]
    if not izmeneno:
        zapisat(conn, otzyv_id, klinika_id, rol, deystvie)
        return
    for k in izmeneno:
        zapisat(conn, otzyv_id, klinika_id, rol, deystvie, k, bylo.get(k), stalo[k])
