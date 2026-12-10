"""Состояние отзыва для человека - одно правило для карточки, списков, главных и статистики.

Состояние выводится из полей задачи: zadachi.status, zakryl (кто закрыл), komu (у кого задача) и, если передано
«сейчас», из срока (ochered.prosrochena - одно правило «Просрочено»). Подписи на экране каждое место ставит само:
эта функция говорит только, в каком состоянии отзыв.

Удалён ли отзыв с площадки (otvety.udalen_kogda) - не состояние, а отдельный признак: метка «Отзыв удалён»
(izmeneniya.metki_izmeneniya) и строка карточки показываются поверх любого состояния.

z - словарь или sqlite3.Row с полями status, zakryl, komu (недостающие поля считаются пустыми); для «Просрочено» ещё
поля срока (srok, srok_polnyj, srok_upr, staryj).
"""
from __future__ import annotations

from datetime import datetime

from . import obshchee, ochered, otvety_ploshchadki

ZHDET_OTVETA = "zhdet_otveta"                    # задача открыта (или задачи нет), ответа нет
PROSROCHEN = "prosrochen"                        # открытая задача администратора, срок прошёл (ochered.prosrochena)
ZHDET_POLNOGO = "zhdet_polnogo"                  # короткий ответ опубликован, полного ещё нет
U_UPRAVLYAYUSHCHEGO = "u_upravlyayushchego"      # передана управляющему или задача управляющего
OTVECHEN = "otvechen"                            # закрыта ответом из кабинета
ZAKRYT_BEZ_OTVETA = "zakryt_bez_otveta"          # закрыта кнопкой «Закрыть без ответа»
OTVET_NA_PLOSHCHADKE = "otvet_na_ploshchadke"    # закрыта ответом клиники, уже стоящим на площадке

SOSTOYANIYA = (ZHDET_OTVETA, PROSROCHEN, ZHDET_POLNOGO, U_UPRAVLYAYUSHCHEGO, OTVECHEN, ZAKRYT_BEZ_OTVETA,
               OTVET_NA_PLOSHCHADKE)
# задача закрыта (zadachi.status «otvechena») - любым из трёх способов
ZAKRYTYE = (OTVECHEN, ZAKRYT_BEZ_OTVETA, OTVET_NA_PLOSHCHADKE)


def _pole(z, klyuch: str):
    try:
        return z[klyuch]
    except (KeyError, IndexError):
        return None


def sostoyanie(z, seychas: datetime | None = None) -> str:
    """Одно из SOSTOYANIYA. Порядок проверки: закрыта (как именно) -> передана управляющему -> просрочена (только если
    передано seychas) -> ждёт полного ответа -> задача управляющего -> ждёт ответа."""
    status = _pole(z, "status")
    if status == "otvechena":
        zakryl = _pole(z, "zakryl")
        if zakryl == obshchee.ZAKRYL_NE_NUZHEN:
            return ZAKRYT_BEZ_OTVETA
        if zakryl == otvety_ploshchadki.ZAKRYL:
            return OTVET_NA_PLOSHCHADKE
        return OTVECHEN
    if status == "peredana":
        return U_UPRAVLYAYUSHCHEGO
    if seychas is not None and ochered.prosrochena(z if isinstance(z, dict) else dict(z), seychas):
        return PROSROCHEN
    if status == "korotkij_opublikovan":
        return ZHDET_POLNOGO
    if _pole(z, "komu") == "upravlyayushchij":
        return U_UPRAVLYAYUSHCHEGO
    return ZHDET_OTVETA
