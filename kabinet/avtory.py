"""Имена авторов отзывов.

Файлы разбора цепочки (konvejer3-demo-*.jsonl) обезличены: имени автора в них нет, имена сотрудников в тексте заменены.
Имя берётся из исходных таблиц сбора отзывов (CSV, UTF-8 с BOM, «;», колонки
город;клиника;…;автор;…;звёзд;дата;…;tekst):
- отзывы клиники - файл из поля "istochnik_csv" клиники в kliniki.json, строки, где «клиника» начинается
  с "nazvanie_v_csv" (как отбирает их konvejer_a2_v3.py) и «город» совпадает с городом клиники; нет поля - имени нет;
- демо-отзывы - общий файл демо-набора DEMO_CSV (KABINET_DEMO_CSV переопределяет путь, пусто - без имён демо).
Сопоставление: та же дата и те же звёзды, из кандидатов - самый похожий текст (difflib.SequenceMatcher по первым
300 знакам); пары берутся от самых похожих, одна строка источника - одному отзыву; сходство ниже POROG - имени нет
(лучше пусто, чем чужое имя).
otzyvy.avtor: NULL - ещё не искали (импорт ищет), '' - искали, не нашли, иначе - имя.
KABINET_BEZ_IMEN=1 - источники имён не читаются (тесты, где имена не нужны).
"""
from __future__ import annotations

import csv
import json
import os
import re
import sqlite3
from difflib import SequenceMatcher
from pathlib import Path

DEMO_CSV = ""   # таблица сбора демо-набора в репозиторий не входит: путь - через KABINET_DEMO_CSV
DLINA_SRAVNENIYA = 300
POROG = 0.6
KLYUCHI_SYROGO = ("автор", "avtor", "author")      # запасной путь: имя в исходной записи цепочки (razbor.syroe)

# (путь, mtime, размер) -> строки CSV: большой файл города читается один раз на процесс, пока не изменился
_KESH: dict[tuple[str, float, int], list[dict]] = {}


def _chist(t) -> str:
    return re.sub(r"\s+", " ", str(t or "")).strip()


def imya(avtor_kolonki, syroe=None) -> str:
    """Имя для экрана: колонка otzyvy.avtor, иначе поле «автор» исходной записи (razbor.syroe); нет - ''."""
    if _chist(avtor_kolonki):
        return _chist(avtor_kolonki)
    try:
        zapis = json.loads(syroe or "{}")
    except (TypeError, ValueError):
        return ""
    if isinstance(zapis, dict):
        for k in KLYUCHI_SYROGO:
            if isinstance(zapis.get(k), str) and zapis[k].strip():
                return _chist(zapis[k])
    return ""


def _fajl(put: str, koren: Path) -> Path:
    p = Path(put)
    return p if p.is_absolute() else koren / p


def chitat_csv(f: Path) -> list[dict]:
    """Строки CSV сбора отзывов (только нужные колонки); нет файла или он битый - пусто."""
    try:
        st = f.stat()
    except OSError:
        return []
    klyuch = (str(f), st.st_mtime, st.st_size)
    if klyuch not in _KESH:
        csv.field_size_limit(10 ** 9)
        try:
            with open(f, encoding="utf-8-sig", newline="") as fh:
                stroki = [{"gorod": r.get("город") or "", "klinika": r.get("клиника") or "", "avtor": _chist(r.get("автор")),
                           "zvezd": (r.get("звёзд") or "").strip(), "data": (r.get("дата") or "").strip()[:10],
                           "tekst": r.get("tekst") or ""}
                          for r in csv.DictReader(fh, delimiter=";")]
        except (OSError, csv.Error, UnicodeDecodeError):
            stroki = []
        for staryj in [x for x in _KESH if x[0] == str(f)]:      # прежняя версия того же файла
            del _KESH[staryj]
        _KESH[klyuch] = stroki
    return _KESH[klyuch]


def stroki_kliniki(vse: list[dict], nazvanie_v_csv: str, gorod: str = "") -> list[dict]:
    """Строки одной клиники: «клиника» начинается с nazvanie_v_csv (и город совпадает, если задан).
    Начало подходит к нескольким клиникам - пусто (как assert в konvejer_a2_v3.py: имя чужой клиники хуже, чем никакого)."""
    if not nazvanie_v_csv:
        return []
    vybor = [r for r in vse if r["klinika"].startswith(nazvanie_v_csv) and (not gorod or r["gorod"] == gorod) and r["data"]]
    return vybor if len({r["klinika"] for r in vybor}) == 1 else []


def pary(otzyvy: list[dict], istochnik: list[dict], pole: str = "") -> dict[int, int]:
    """{id отзыва: номер строки источника} для отзывов {id, data, zvezd, tekst}: та же дата и звёзды, из кандидатов - самый
    похожий текст (сходство не ниже POROG); пары берутся от самых похожих, одна строка источника - одному отзыву.
    pole - учитываются только строки источника, где это поле непусто (пусто - все строки)."""
    kandidaty = []
    for o in otzyvy:
        data, zvezd, tekst = str(o["data"] or "")[:10], str(o["zvezd"] if o["zvezd"] is not None else ""), str(o["tekst"] or "")
        for i, r in enumerate(istochnik):
            if r["data"] == data and r["zvezd"] == zvezd and (not pole or r.get(pole)):
                kandidaty.append((SequenceMatcher(None, r["tekst"][:DLINA_SRAVNENIYA], tekst[:DLINA_SRAVNENIYA]).ratio(),
                                  o["id"], i))
    itog: dict[int, int] = {}
    zanyaty: set[int] = set()
    for ratio, oid, i in sorted(kandidaty, key=lambda p: -p[0]):
        if ratio < POROG or oid in itog or i in zanyaty:
            continue
        itog[oid] = i
        zanyaty.add(i)
    return itog


def sopostavit(otzyvy: list[dict], istochnik: list[dict]) -> dict[int, str]:
    """{id отзыва: имя} для отзывов {id, data, zvezd, tekst}; без пары или с непохожим текстом - '' ."""
    itog = {o["id"]: "" for o in otzyvy}
    for oid, i in pary(otzyvy, istochnik, "avtor").items():
        itog[oid] = istochnik[i]["avtor"]
    return itog


def dopolnit_iz_sbora(conn: sqlite3.Connection, klinika_id: int, stroki: list[dict]) -> int:
    """Имена и номера авторов из таблиц своего сбора (kabinet/sbor_novyh.py: строки с «дата», «звёзд», «tekst», «автор»,
    «avtor_id», «ploshchadka»): отзывы клиники без имени или без номера автора этой же площадки сопоставляются так же,
    как
    prostavit (дата + звёзды + самый похожий текст). По НОМЕРУ автора площадки (otzyvy.avtor_id), а не по имени, потом
    узнаются правки отзыва и прошлый отзыв автора; 2ГИС - номер из сборщика с перехватом (id_avtora); нет номера
    в строке - колонка остаётся пустой. Имя и номер, которые уже есть, не трогаются.
    Номер отзыва площадки («nomer_otzyva» строки; по нему ищутся удалённые отзывы) кладётся в otzyvy.nomer_otzyva тем же
    сопоставлением, если у отзыва номера ещё нет и этот номер не стоит у другого отзыва клиники.
    Возвращает число отзывов, у которых нашлось имя."""
    najdeno = 0
    for ploshchadka in {str(s.get("ploshchadka") or "") for s in stroki}:
        istochnik = [{"avtor": _chist(s.get("автор")), "avtor_id": _chist(s.get("avtor_id")),
                      "nomer": _chist(s.get("nomer_otzyva")),
                      "zvezd": str(s.get("звёзд") or "").strip(),
                      "data": str(s.get("дата") or "").strip()[:10], "tekst": str(s.get("tekst") or "")}
                     for s in stroki if str(s.get("ploshchadka") or "") == ploshchadka
                     and (_chist(s.get("автор")) or _chist(s.get("avtor_id")) or _chist(s.get("nomer_otzyva")))]
        svoi = [dict(zip(("id", "data", "zvezd", "tekst", "avtor", "avtor_id", "nomer"), tuple(r))) for r in conn.execute(
            "SELECT id, data, zvezd, tekst, avtor, avtor_id, nomer_otzyva FROM otzyvy WHERE klinika_id = ? AND ploshchadka = ? "
            "AND demo = 0 AND (COALESCE(avtor, '') = '' OR COALESCE(avtor_id, '') = '' OR COALESCE(nomer_otzyva, '') = '')",
            (klinika_id, ploshchadka))]
        if not svoi or not istochnik:
            continue
        zanyatye_nomera = {str(r[0]) for r in conn.execute(
            "SELECT nomer_otzyva FROM otzyvy WHERE klinika_id = ? AND ploshchadka = ? AND COALESCE(nomer_otzyva, '') <> ''",
            (klinika_id, ploshchadka))}
        po_id = {o["id"]: o for o in svoi}
        for oid, i in pary(svoi, istochnik).items():
            r = istochnik[i]
            if r["avtor"] and not _chist(po_id[oid]["avtor"]):
                conn.execute("UPDATE otzyvy SET avtor = ? WHERE id = ? AND klinika_id = ?", (r["avtor"], oid, klinika_id))
                najdeno += 1
            if r["avtor_id"] and not _chist(po_id[oid]["avtor_id"]):
                conn.execute("UPDATE otzyvy SET avtor_id = ? WHERE id = ? AND klinika_id = ?", (r["avtor_id"], oid, klinika_id))
            raznye_avtory = bool(r["avtor_id"]) and bool(_chist(po_id[oid]["avtor_id"])) \
                and r["avtor_id"] != _chist(po_id[oid]["avtor_id"])        # номер автора другой - номер отзыва не ставим
            if r["nomer"] and not _chist(po_id[oid]["nomer"]) and r["nomer"] not in zanyatye_nomera and not raznye_avtory:
                conn.execute("UPDATE otzyvy SET nomer_otzyva = ? WHERE id = ? AND klinika_id = ?", (r["nomer"], oid, klinika_id))
                zanyatye_nomera.add(r["nomer"])
    return najdeno


def _demo_csv(koren: Path) -> Path | None:
    put = os.environ.get("KABINET_DEMO_CSV", DEMO_CSV)
    return _fajl(put, koren) if put else None


def prostavit(conn: sqlite3.Connection, klinika_id: int, k: dict, koren: Path) -> int:
    """Дозаполняет otzyvy.avtor (NULL) клиники: свои отзывы - по полям "istochnik_csv"/"nazvanie_v_csv" клиники,
    демо - по демо-набору. Источника нет (поля нет, файла нет) - NULL остаётся, поиск повторится при следующем импорте.
    Возвращает число отзывов, у которых нашлось имя."""
    if os.environ.get("KABINET_BEZ_IMEN"):
        return 0
    rows = [dict(zip(("id", "data", "zvezd", "tekst", "demo"), tuple(r))) for r in conn.execute(
        "SELECT id, data, zvezd, tekst, demo FROM otzyvy WHERE klinika_id = ? AND avtor IS NULL", (klinika_id,))]
    if not rows:
        return 0
    najdeno = 0
    istochniki = []
    if k.get("istochnik_csv") and k.get("nazvanie_v_csv"):
        f = _fajl(str(k["istochnik_csv"]), koren)
        if f.is_file():
            istochniki.append((0, stroki_kliniki(chitat_csv(f), str(k["nazvanie_v_csv"]), str(k.get("gorod") or ""))))
    demo_f = _demo_csv(koren)
    if demo_f is not None and demo_f.is_file():
        istochniki.append((1, [r for r in chitat_csv(demo_f) if r["data"]]))
    for demo, istochnik in istochniki:
        svoi = [r for r in rows if bool(r["demo"]) == bool(demo)]
        if not svoi or not istochnik:      # источник пуст (не прочитан, клиника не найдена однозначно) - NULL остаётся
            continue
        for oid, avtor in sopostavit(svoi, istochnik).items():
            conn.execute("UPDATE otzyvy SET avtor = ? WHERE id = ?", (avtor, oid))
            najdeno += 1 if avtor else 0
    return najdeno
