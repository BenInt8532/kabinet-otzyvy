"""Общие помощники кабинета: время, база, шаблоны, проверка роли, форматы."""
from __future__ import annotations

import re
import sqlite3
import threading
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import HTTPException, Request
from starlette.templating import Jinja2Templates

from . import nastrojki

TZ = ZoneInfo("Asia/Almaty")
OTKRYTYE = ("otkryta", "korotkij_opublikovan")
# zadachi.zakryl у задач, закрытых НЕ ответом из кабинета: ответ уже стоял на площадке (otvety_ploshchadki.ZAKRYL) и
# «Ответ не нужен» на правку без смысла (izmeneniya.ZAKRYL_NE_NUZHEN). Такие задачи не идут в работу
# администратора за неделю, в «в срок», в медиану и управляющему в «Проверить»
ZAKRYL_NE_NUZHEN = "ответ не нужен"
# комментарий при передаче задачи (администратор -> управляющий и обратно): одна граница и один текст отказа
MAKS_KOMMENTARIJ = 1000
TEKST_DLINNYJ_KOMMENTARIJ = f"Комментарий длиннее {MAKS_KOMMENTARIJ} знаков"
NE_OTVET_KABINETA = ("ploshchadka", ZAKRYL_NE_NUZHEN)
# zadachi.zakryl, когда «Опубликовал» нажал управляющий (= kopiya.ZAKRYL_UPRAVLYAYUSHCHIJ). Его ответ считается во всех
# числах ответов; под плитками администратора - «из них управляющий N»
ZAKRYL_UPRAVLYAYUSHCHIJ = "управляющий"

shablony = Jinja2Templates(directory=str(Path(__file__).resolve().parent / "templates"))


def skolko(n: int, odin: str, dva: str, pyat: str) -> str:
    """Число со словом в нужном падеже: 1 жалоба, 3 жалобы, 5 жалоб, 21 жалоба, 12 жалоб."""
    n = int(n or 0)
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} {odin}"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return f"{n} {dva}"
    return f"{n} {pyat}"


# фильтр шаблонов: {{ c.chislo|skolko("жалоба", "жалобы", "жалоб") }}
shablony.env.filters["skolko"] = skolko


def seychas() -> datetime:
    """Сейчас по Алматы. Вызывать как obshchee.seychas(), чтобы тесты могли подменить."""
    return datetime.now(TZ)


# базы, в которых этот процесс уже включил WAL (режим хранится в самом файле базы и переживает перезапуск)
_WAL_VKLYUCHEN: set[str] = set()
_WAL_ZAMOK = threading.Lock()


def vklyuchit_wal(put: Path) -> None:
    """Режим WAL - один раз на базу за процесс, под замком.

    Переключение режима требует исключительной блокировки: если его делает каждое соединение, первые одновременные
    запросы к ещё «холодной» базе мешают друг другу и один сразу получает «database is locked» (ожидание busy_timeout
    здесь не помогает). Поэтому режим ставит только первое соединение, остальные ждут на замке и дальше его не трогают."""
    klyuch = str(Path(put).resolve())
    if klyuch in _WAL_VKLYUCHEN:
        return
    with _WAL_ZAMOK:
        if klyuch in _WAL_VKLYUCHEN:
            return
        with closing(sqlite3.connect(klyuch, timeout=5)) as conn:
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA journal_mode=WAL").fetchone()
        _WAL_VKLYUCHEN.add(klyuch)


@contextmanager
def soedinenie(put=None):
    """Соединение sqlite3: Row, внешние ключи, WAL (включается один раз на базу); commit при успехе, откат при ошибке."""
    put = Path(put) if put else nastrojki.poluchit().baza
    put.parent.mkdir(parents=True, exist_ok=True)
    vklyuchit_wal(put)
    conn = sqlite3.connect(str(put), timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def trebuetsya_rol(request: Request, *roli: str) -> dict:
    """Возвращает сессию; нет входа - 303 на «/»; не та роль - 403."""
    sessiya = dict(request.session)
    if not sessiya.get("klinika_id") or not sessiya.get("rol"):
        raise HTTPException(status_code=303, detail="Нужен вход", headers={"Location": "/"})
    if roli and sessiya["rol"] not in roli:
        raise HTTPException(status_code=403, detail="Нет доступа")
    return sessiya


_HVOST_ESHCHE = re.compile(r"\s*(…|\.\.\.)\s*(Ещё|Еще)\s*$", re.IGNORECASE)


def bez_hvosta_eshche(tekst) -> str:
    """Хвост кнопки Яндекса «… Ещё» в конце текста отзыва срезается при загрузке. Многоточие остаётся
    («…»): по нему сверка версий (izmeneniya._tot_zhe_tekst) понимает, что текст обрезан площадкой, и полный текст той
    же версии не считает правкой отзыва."""
    s = str(tekst or "")
    return _HVOST_ESHCHE.sub("…", s) if _HVOST_ESHCHE.search(s) else s


def format_daty(iso) -> str:
    """'2026-12-01' (или ISO с временем) -> '01.12.2026'; пусто -> пустая строка."""
    if not iso:
        return ""
    chasti = str(iso)[:10].split("-")
    return ".".join(reversed(chasti)) if len(chasti) == 3 else str(iso)
