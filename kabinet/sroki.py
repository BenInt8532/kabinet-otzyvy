"""Сроки ответа по правилам модуля. Время - по Алматы (obshchee.TZ).

Правила в порядке проверки (vychislit_sroki):
  1. не новый отзыв (старый хвост)                      -> сроков нет;
  2. задача управляющего (опасные)                      -> сроков нет;
  3. «не про нас»                                       -> сроков нет;
  4. «нужна помощь сейчас» или «СРОЧНО...»              -> до 23:59 того же дня;
  5. срок цепочки пустой или «—» («не жалоба»)          -> сроков нет;
  6. иначе: до 23:59 следующего календарного дня; если цепочка разбора пометила задачу двухэтапной (POLNYJ_MARKER в
     тексте срока) - задача в два этапа (короткий + полный). Срок полного ответа - до 23:59 седьмого дня от публикации
     короткого, ставится при «Опубликовал короткий ответ», только у задач администратора (у управляющего сроков нет).
     До публикации короткого srok_polnyj - пометка второго этапа: неделя от даты отзыва
     (как если бы короткий вышел в день отзыва); в зачёт «в срок» она не идёт раньше обычного срока (svodka._v_srok).
Строка «24 ч» (хорошие отзывы) трактуется как обычный срок.
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, time, timedelta

from . import obshchee

# признак двух этапов: так цепочка разбора пишет срок в своих данных (razbor.srok_tekst); это слова данных, не срок модуля
POLNYJ_MARKER = "полный за 3 дня"
DNEJ_POLNOGO_POSLE_KOROTKOGO = 7     # срок полного ответа - неделя от публикации короткого


def konec_dnya(d: date) -> datetime:
    """23:59:59 указанного дня по Алматы."""
    return datetime.combine(d, time(23, 59, 59), tzinfo=obshchee.TZ)


def minus_mesyacy(d: date, n: int) -> date:
    """Календарный сдвиг назад на n месяцев; день прижимается к последнему дню месяца."""
    mesyac_vsego = d.year * 12 + (d.month - 1) - n
    god, mesyac = divmod(mesyac_vsego, 12)
    mesyac += 1
    return date(god, mesyac, min(d.day, calendar.monthrange(god, mesyac)[1]))


def nuzhen_polnyj(srok_tekst) -> bool:
    return POLNYJ_MARKER in str(srok_tekst or "").lower()


def v_datu(znachenie) -> date | None:
    """'2026-11-26' или '2026-11-26T10:00:00' или date/datetime -> date; не разобрать -> None."""
    if isinstance(znachenie, datetime):
        return znachenie.date()
    if isinstance(znachenie, date):
        return znachenie
    try:
        return date.fromisoformat(str(znachenie or "")[:10])
    except ValueError:
        return None


def iz_iso(iso) -> datetime | None:
    """ISO-строка срока -> datetime по Алматы; пусто или мусор -> None."""
    if not iso:
        return None
    try:
        d = datetime.fromisoformat(str(iso))
    except ValueError:
        return None
    return d.replace(tzinfo=obshchee.TZ) if d.tzinfo is None else d.astimezone(obshchee.TZ)


def vychislit_sroki(data, srok_tekst, komu, novyj, pomoshch_seychas=False, ne_pro_nas=False):
    """-> (srok, srok_polnyj): datetime по Алматы или None."""
    d = v_datu(data)
    if not novyj or d is None:
        return None, None
    if komu == "upravlyayushchij":
        return None, None
    if ne_pro_nas:
        return None, None
    tekst = str(srok_tekst or "").strip()
    if pomoshch_seychas or tekst.upper().startswith("СРОЧНО"):
        return konec_dnya(d), None
    if not tekst or tekst == "—":
        return None, None
    srok = konec_dnya(d + timedelta(days=1))
    polnyj = konec_dnya(d + timedelta(days=DNEJ_POLNOGO_POSLE_KOROTKOGO)) if nuzhen_polnyj(tekst) else None
    return srok, polnyj


def srok_polnogo_ot_korotkogo(korotkij_opublikovan: datetime) -> datetime:
    """Срок полного ответа - до 23:59 седьмого дня от публикации короткого ответа (по Алматы)."""
    return konec_dnya(korotkij_opublikovan.astimezone(obshchee.TZ).date() + timedelta(days=DNEJ_POLNOGO_POSLE_KOROTKOGO))


# ---------- срок словами ----------
# Администратору - три варианта: «Ответить до ДД.ММ», «Просрочено с ДД.ММ», «Без срока»; управляющему (его сроки -
# рекомендации) - «Желательно до ДД.ММ». Правила сроков не меняются - только слова.

BEZ_SROKA = "Без срока"
OT_UPRAVLYAYUSHCHEGO = " — срок от управляющего"     # срок, который задал управляющий


def dm(d: datetime) -> str:
    """День срока «ДД.ММ» по Алматы."""
    return d.astimezone(obshchee.TZ).strftime("%d.%m")


def den_prosrochki(srok: datetime) -> str:
    """Первый день, когда срок уже вышел: срок «до 03.12 23:59:59» -> «04.12»."""
    return dm(srok + timedelta(seconds=1))


def otvetit_do(srok: datetime) -> str:
    return f"Ответить до {dm(srok)}"


def prosrocheno_s(srok: datetime) -> str:
    return f"Просрочено с {den_prosrochki(srok)}"


def slova_sroka(srok: datetime | None, seychas: datetime) -> str:
    """Срок администратора словами: «Без срока» / «Просрочено с ДД.ММ» / «Ответить до ДД.ММ»."""
    if srok is None:
        return BEZ_SROKA
    return prosrocheno_s(srok) if srok < seychas else otvetit_do(srok)


def zhelatelno_do(srok: datetime) -> str:
    """Рекомендация управляющему (сроков у него нет): «Желательно до ДД.ММ» - и до даты, и после."""
    return f"Желательно до {dm(srok)}"
