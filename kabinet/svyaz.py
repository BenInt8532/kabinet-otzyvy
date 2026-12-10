"""«Пациент вышел на связь»: отметка в карточке, часть «Пациент вышел на связь» в «Требует вашего внимания»
управляющего и строка «Вышли на связь после отзыва: N» в «Статистике за период».

Коды в базе прежние: zadachi.obratilsya ('da' / 'net'), zadachi.itog_obrashcheniya - комментарий к итогу
(старые записи свободным текстом там и остаются). Колонки (baza.sozdat_shemu): itog_kod - код итога (NULL - не
выбран), obratilsya_kogda - когда отметили «да» (по ней считает статистика), upr_videl / upr_videl_zametka - отметка
управляющего «Видел» и его необязательная заметка.
"""
from __future__ import annotations

import sqlite3

from . import metki

ITOGI = {
    "vernulsya": "Вернулся / записался",
    "resheno": "Вопрос решили, не вернулся",
    "ne_dogovorilis": "Не договорились",
}
ITOG_NE_VYBRAN = "итог не отмечен"
DLINA_KOMMENTARIYA = 80
# итог связи на экран не идёт: на дашборде нет «из них вернулись», в строках списков нет метки «Итог: …»;
# список один - «Пациент вышел на связь». Коды ITOGI и itog_tekst остаются для старых записей в базе
VIDY = {"": "Пациент вышел на связь"}


def itog_tekst(kod, kommentarij) -> str:
    """Итог для строки списка: название выбранного итога; старая запись без кода - её свободный текст (коротко)."""
    if kod in ITOGI:
        return ITOGI[kod]
    k = (kommentarij or "").strip()
    if k:
        return k if len(k) <= DLINA_KOMMENTARIYA else k[:DLINA_KOMMENTARIYA].rstrip() + "…"
    return ITOG_NE_VYBRAN


ZAPROS = ("SELECT o.id AS otzyv_id, z.itog_kod, z.itog_obrashcheniya, z.obratilsya_kogda, z.upr_videl, "
          "{polya} FROM zadachi z JOIN otzyvy o ON o.id = z.otzyv_id LEFT JOIN razbor r ON r.otzyv_id = o.id "
          "WHERE z.klinika_id = ? AND z.obratilsya = 'da' ")


def _stroki(conn: sqlite3.Connection, uslovie: str, args: tuple, seychas) -> list[dict]:
    rows = conn.execute(ZAPROS.format(polya=metki.polya_sql(conn)) + uslovie +       # фрагменты - константы кода
                        " ORDER BY z.obratilsya_kogda DESC, o.data DESC, o.id DESC", args).fetchall()
    return [metki.stroka(r, seychas) for r in rows]


# «Просмотрено» - одна кнопка управляющего, ставит обе отметки; старые «Проверил» (upr_razobrano) и «Видел» (upr_videl)
# считаются как «Просмотрено». Отметка о связи просмотрена, если стоит upr_videl (новая отметка «да» его сбрасывает) или
# «Проверил» поставлен не раньше отметки «да» (старая запись без даты отметки - любой «Проверил»): «Проверил» до того,
# как пациент вышел на связь, новую связь не закрывает. Фрагмент - константа кода.
SVYAZ_NE_PROSMOTRENA = ("AND z.upr_videl IS NULL AND (z.upr_razobrano IS NULL "
                        "OR z.upr_razobrano < COALESCE(z.obratilsya_kogda, ''))")


def ne_videl(conn: sqlite3.Connection, klinika_id: int, seychas) -> list[dict]:
    """Часть «Пациент вышел на связь»: отмечено «да», управляющий ещё не нажал «Просмотрено»
    (старые «Видел» / «Проверил» - тоже «Просмотрено», SVYAZ_NE_PROSMOTRENA)."""
    return _stroki(conn, SVYAZ_NE_PROSMOTRENA, (klinika_id,), seychas)


def za_period(conn: sqlite3.Connection, klinika_id: int, nachalo: str, konec: str, seychas) -> dict:
    """«Вышли на связь после отзыва» за период по дате отметки «да» (obratilsya_kogda, дата - первые 10 знаков);
    старые отметки без даты в период не попадают. Итога («вернулись») на экране нет."""
    vse = _stroki(conn, "AND substr(z.obratilsya_kogda, 1, 10) BETWEEN ? AND ?", (klinika_id, nachalo, konec), seychas)
    return {"vse": vse}
