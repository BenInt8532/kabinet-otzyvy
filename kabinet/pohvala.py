"""Темы похвалы v3 хороших отзывов: razbor.temy_pohvaly - JSON-список кодов, NULL - не размечено.

Коды и названия - svodka.TEMY_POHVAL; промпт - kabinet/prompty/pohvala-v4.txt (копия промпта
prompt-pohvala-v4.txt из пробы, в репозиторий не входит: коды v3 + граница «Качества лечения»; v4 точнее v3
против эталонной разметки - 0,84 против 0,81). Темы жалоб (razbor.temy) здесь не трогаются.

1. Загрузка готовой разметки (эталонная разметка или прогон GigaChat):
   python -m kabinet.pohvala zagruzit <файл.jsonl> [--baza PATH]
   строки {"id": otzyv_id, "temy": [...]}; пишется только хорошему отзыву (razbor.put начинается с «хороший»), коды не
из
   v3 отбрасываются, drugoe / bez_konkretiki убираются, если есть другие темы. Итог - в консоль.
2. Узел для новых отзывов: razmetit_novye(conn, chat=None) - хорошие отзывы с temy_pohvaly IS NULL -> обезличенный текст
   (obezlichivanie.maskirovat) -> GigaChat-3-Ultra (gigachat_api.chat, схема с перечнем кодов) -> темы.
   Вызывается из kabinet.sbor_novyh после импорта новых отзывов. chat и maskirovat передаются параметрами (тесты
   подставляют заглушки; GigaChat в тестах не вызывается).

Модули цепочки GigaChat (папка cepochka/ модуля) подключаются по путям настроек KABINET_*, как в sbor_novyh.puti():
KABINET_POHVALA_OBEZLICHIVANIE - файл obezlichivanie.py, KABINET_POHVALA_GIGACHAT - файл gigachat_api.py.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

from . import baza as modul_bazy
from . import nastrojki, obshchee, svodka

PO_UMOLCHANIYU = {
    "KABINET_POHVALA_OBEZLICHIVANIE": "cepochka/obezlichivanie.py",
    "KABINET_POHVALA_GIGACHAT": "cepochka/gigachat_api.py",
}
PROMPT = Path(__file__).resolve().parent / "prompty" / "pohvala-v4.txt"
MODEL = "GigaChat-3-Ultra"
TEMPERATURA, MAKS_TOKENOV = 0.1, 300
PAUZY = (5, 20, 60)                       # секунд перед повторами при 429 / 5xx / таймауте (попыток - на одну больше)
POVTORYAEMAYA = re.compile(r"^HTTP (429|5\d\d)\b")

KODY = list(svodka.TEMY_POHVAL)
OBSHCHIE = (svodka.POHVALA_DRUGOE, svodka.POHVALA_BEZ_KONKRETIKI)
SHEMA = {"type": "object",
         "properties": {"temy": {"type": "array", "items": {"type": "string", "enum": KODY}}},
         "required": ["temy"]}

_moduli: dict[str, object] = {}


def _spat(sekund: float) -> None:          # отдельной функцией - тесты подменяют, чтобы не ждать
    time.sleep(sekund)


# ---------- внешние модули ----------

def put_modulya(klyuch: str) -> Path:
    """Путь внешнего модуля: настройка KABINET_* (окружение или .env, как nastrojki), иначе по умолчанию от корня проекта."""
    z = nastrojki._znacheniya().get(klyuch) or PO_UMOLCHANIYU[klyuch]
    p = Path(z)
    return p if p.is_absolute() else (nastrojki.KOREN / p).resolve()


def _modul(klyuch: str):
    if klyuch not in _moduli:
        put = put_modulya(klyuch)
        spec = importlib.util.spec_from_file_location(f"kabinet_vneshnij_{put.stem}", put)
        if spec is None or spec.loader is None:
            raise ImportError(f"не найден модуль {put}")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        _moduli[klyuch] = m
    return _moduli[klyuch]


def _chat_gigachat(*args, **kwargs):
    """gigachat_api.chat(model, system, user, temperature, max_tokens, schema) -> (текст, ошибка, usage)."""
    return _modul("KABINET_POHVALA_GIGACHAT").chat(*args, **kwargs)


def _maskirovat(tekst: str, shtat=()):
    """obezlichivanie.maskirovat -> (текст, замены)."""
    return _modul("KABINET_POHVALA_OBEZLICHIVANIE").maskirovat(tekst, shtat)


# ---------- коды ----------

def chistit_temy(temy) -> list[str]:
    """Только коды v3, без повторов, в порядке ответа; drugoe / bez_konkretiki - только когда других тем нет;
    оба сразу (промпт запрещает) - остаётся drugoe: конкретная похвала важнее общих слов."""
    if not isinstance(temy, list):
        return []
    kody = [k for k in dict.fromkeys(str(t).strip() for t in temy) if k in svodka.TEMY_POHVAL]
    konkretnye = [k for k in kody if k not in OBSHCHIE]
    if konkretnye:
        return konkretnye
    return [svodka.POHVALA_DRUGOE] if svodka.POHVALA_DRUGOE in kody else kody


def _zapisat(conn: sqlite3.Connection, otzyv_id: int, temy: list[str]) -> None:
    conn.execute("UPDATE razbor SET temy_pohvaly = ? WHERE otzyv_id = ?",
                 (json.dumps(temy, ensure_ascii=False), otzyv_id))


# ---------- 1. загрузка разметки ----------

def zagruzit(conn: sqlite3.Connection, stroki) -> dict:
    """stroki - итерация строк jsonl. -> {zapisano, net_otzyva, ne_horoshij, pustye, bitye}."""
    itog = {"zapisano": 0, "net_otzyva": 0, "ne_horoshij": 0, "pustye": 0, "bitye": 0}
    for s in stroki:
        if not s.strip():
            continue
        try:
            z = json.loads(s)
            otzyv_id = int(z["id"])
        except (ValueError, TypeError, KeyError):
            itog["bitye"] += 1
            continue
        r = conn.execute("SELECT put FROM razbor WHERE otzyv_id = ?", (otzyv_id,)).fetchone()
        if r is None:
            itog["net_otzyva"] += 1
            continue
        if not str(r[0] or "").startswith("хороший"):
            itog["ne_horoshij"] += 1
            continue
        temy = chistit_temy(z.get("temy"))
        if not temy:
            itog["pustye"] += 1
            continue
        _zapisat(conn, otzyv_id, temy)
        itog["zapisano"] += 1
    conn.commit()
    return itog


def stroka_zagruzki(i: dict) -> str:
    s = (f"записано {i['zapisano']}; пропущено: нет отзыва {i['net_otzyva']}, не хороший {i['ne_horoshij']}, "
         f"пустые темы {i['pustye']}")
    return s + (f", битых строк {i['bitye']}" if i["bitye"] else "")


# ---------- 2. узел для новых отзывов ----------

def _shtat(syroe) -> list[str]:
    """Имена сотрудников, найденные разбором (syroe.razbor.kto) - маска их оставляет."""
    kto = svodka._razbor_zapisi(syroe).get("kto")
    return [str(k["kak_v_otzyve"]) for k in kto if isinstance(k, dict) and k.get("kak_v_otzyve")] \
        if isinstance(kto, list) else []


def _razobrat_otvet(tekst) -> list[str] | None:
    """Ответ модели -> коды (после chistit_temy); непонятный ответ -> None."""
    t = str(tekst or "").strip()
    for kandidat in (t, *re.findall(r"\{.*\}", t, re.S)):
        try:
            z = json.loads(kandidat)
        except ValueError:
            continue
        if isinstance(z, dict) and isinstance(z.get("temy"), list):
            return chistit_temy(z["temy"])
    return None


def _sprosit(chat, system: str, user: str) -> tuple[str | None, str]:
    """Один поток, повтор при 429 / 5xx / таймауте и сбое сети. -> (ответ, ошибка)."""
    oshibka = ""
    for popytka in range(len(PAUZY) + 1):
        if popytka:
            _spat(PAUZY[popytka - 1])
        try:
            otvet, oshibka, _usage = chat(MODEL, system, user, temperature=TEMPERATURA, max_tokens=MAKS_TOKENOV,
                                          schema=SHEMA)
        except (TimeoutError, OSError) as e:      # таймаут и сбой сети (URLError - потомок OSError)
            oshibka = f"{type(e).__name__}: {e}"
            continue
        if not oshibka:
            return otvet, ""
        if not POVTORYAEMAYA.match(str(oshibka)):
            return None, str(oshibka)
    return None, str(oshibka)


def razmetit_novye(conn: sqlite3.Connection, chat=None, maskirovat=None) -> dict:
    """Хорошие отзывы с temy_pohvaly IS NULL -> темы похвалы v3 от GigaChat. Текст уходит только обезличенным.

    Отзыв без текста - сразу bez_konkretiki (модель не нужна). Ошибка или непонятный ответ - отзыв остаётся NULL
    (разметится в следующий раз). -> {vsego, razmecheno, oshibok, po_klinikam: {kod: {razmecheno, oshibok}}}.
    """
    chat = chat or _chat_gigachat
    maskirovat = maskirovat or _maskirovat
    system = PROMPT.read_text(encoding="utf-8")
    rows = conn.execute(
        "SELECT o.id, o.tekst, r.syroe, k.kod FROM razbor r JOIN otzyvy o ON o.id = r.otzyv_id "
        "JOIN kliniki k ON k.id = o.klinika_id "
        "WHERE r.temy_pohvaly IS NULL AND r.put LIKE 'хороший%' ORDER BY o.id").fetchall()
    itog = {"vsego": len(rows), "razmecheno": 0, "oshibok": 0, "po_klinikam": {}}
    for otzyv_id, tekst, syroe, kod in rows:
        po_klinike = itog["po_klinikam"].setdefault(kod, {"razmecheno": 0, "oshibok": 0})
        tekst = str(tekst or "").strip()
        if not tekst:
            temy = [svodka.POHVALA_BEZ_KONKRETIKI]
        else:
            chistyj, _zameny = maskirovat(tekst, _shtat(syroe))
            otvet, oshibka = _sprosit(chat, system, chistyj)
            temy = None if oshibka else _razobrat_otvet(otvet)
        if not temy:
            itog["oshibok"] += 1
            po_klinike["oshibok"] += 1
            continue
        _zapisat(conn, otzyv_id, temy)
        conn.commit()                              # по одному: прерванный прогон не теряет сделанное
        itog["razmecheno"] += 1
        po_klinike["razmecheno"] += 1
    return itog


# ---------- CLI ----------

def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    p = argparse.ArgumentParser(description="Темы похвалы v3 хороших отзывов (razbor.temy_pohvaly)")
    sub = p.add_subparsers(dest="komanda", required=True)
    z = sub.add_parser("zagruzit", help="загрузить разметку из jsonl: строки {\"id\": otzyv_id, \"temy\": [...]}")
    z.add_argument("fajl", help="файл .jsonl")
    z.add_argument("--baza", help="путь к базе (по умолчанию KABINET_BAZA или data/kabinet.db)")
    a = p.parse_args(argv)
    fajl = Path(a.fajl)
    if not fajl.is_file():
        print(f"нет файла: {fajl}")
        return 2
    with obshchee.soedinenie(a.baza) as conn:
        modul_bazy.sozdat_shemu(conn)
        itog = zagruzit(conn, fajl.read_text(encoding="utf-8-sig").splitlines())
    print(stroka_zagruzki(itog))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
