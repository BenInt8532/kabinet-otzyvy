"""Повторяемый импорт jsonl цепочки (konvejer3-demo-<клиника>.jsonl) в SQLite.

Запуск: python -m kabinet.importer [--baza PATH] [--kliniki PATH] [--podklyuchena YYYY-MM-DD] Файл разбора растёт, пока
цепочка работает: уже импортированные строки пропускаются
(ключ klyuch = sha1(kod|площадка|data|zvezd|автор|tekst[|#номер одинаковой записи в файле]), см. klyuch_otzyva),
недописанная последняя строка не ломает импорт.
Запись «не разобран» (GigaChat не ответил) заменяется разобранной, когда цепочка присылает её позже; правки
администратора (otvety.tekst_admin) и статус задачи при этом не затираются.
При каждом импорте у открытых задач пересчитываются новые/старые и сроки (смена даты подключения). Демо-отзывы: запись
цепочки с ключом "demo": true (отзыв взят из другой клиники) получает otzyvy.demo = 1; считаются в цифрах как обычные,
но помечены на экране. Убрать их: python -m kabinet.importer --baza PATH --ubrat-demo (и удалить такие записи из jsonl,
иначе следующий импорт вернёт их).
Раскладка демо по клиникам: поле "demo" клиники в kliniki.json - номера строк демо-набора (с 1); клинике идут только
они, а её демо-отзывы не из раскладки импорт удаляет. Нет поля - все строки набора. Свежий сбор: файлы
konvejer3-novye-<kod>-*.jsonl рядом с istochnik и в папке результатов цепочки (KABINET_SBOR_VYHOD, по умолчанию
data/cepochka) читаются вслед за ним;
у таких отзывов otzyvy.ploshchadka - площадка самого отзыва (2ГИС / Яндекс), а не клиники. Только параметризованные
запросы.
"""
from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import sqlite3
import sys
import time
from pathlib import Path

from . import avtory, baza, ishodnyj_tekst, kopiya, nastrojki, obshchee, sroki, svodka


# монотонное время последнего импорта в этом процессе: список не запускает импорт чаще раза в минуту
POSLEDNIJ_IMPORT: float = float("-inf")


def _json(znachenie, po_umolchaniyu) -> str:
    return json.dumps(znachenie if znachenie is not None else po_umolchaniyu, ensure_ascii=False)


# Общий демо-набор: 20 настоящих отзывов других стоматологий, разобранных цепочкой один раз; одни и те же в каждой
# клинике, подмешиваются с пометкой demo и подписью клиники. Каждой клинике - только строки её раскладки (поле "demo" в
# kliniki.json, nomera_demo).
DEMO_NABOR = ""   # файл набора (konvejer3-*.jsonl) в репозиторий не входит: путь - через KABINET_DEMO_NABOR, пусто - без общего демо
DEMO_PODPIS = "Команда клиники «Демо-набор»"

# Короткая суть отзыва от GigaChat («про что»): файлы sut-<код клиники>.jsonl, для демо-набора - sut-nabor3.jsonl;
# строка {data, zvezd, tekst, sut}. Переменная KABINET_SUT_PAPKA переопределяет путь, пустая - суть не читается (тесты).
SUT_PAPKA = ""   # файлы сути в репозиторий не входят: папка - через KABINET_SUT_PAPKA
SUT_DEMO_KOD = "nabor3"


def _demo_fajl(koren: Path) -> Path | None:
    """Файл общего демо-набора; KABINET_DEMO_NABOR переопределяет путь, пусто - без демо (тесты). Нет файла - None."""
    import os
    put = os.environ.get("KABINET_DEMO_NABOR", DEMO_NABOR)
    if not put:
        return None
    f = _fajl(put, koren)
    return f if f.is_file() else None


def nomera_demo(k: dict) -> set[int] | None:
    """Раскладка демо по клиникам: поле "demo" в kliniki.json - номера строк демо-набора (с 1).

    Нет поля (или оно не список) - None: клинике идут все строки набора.
"""
    nomera = k.get("demo")
    if not isinstance(nomera, list):
        return None
    return {n for n in nomera if isinstance(n, int) and not isinstance(n, bool)}


def _stroki_istochnikov(klinika, koren: Path, nomera: set[int] | None = None):
    """(строка, демо?, имя файла) — сначала файл разбора клиники, потом общий демо-набор (если есть).

    nomera - раскладка демо этой клиники (nomera_demo): из набора идут только строки с этими номерами (с 1); None - все.
    """
    # перегон «не разобранных» исправленной цепочкой - отдельный файл рядом; импорт заменяет «не разобран» на
    # разобранный
    perezapusk = (klinika["istochnik"] or "").replace("konvejer3-demo-", "konvejer3-perezapusk-")
    for put in (klinika["istochnik"], perezapusk if perezapusk != klinika["istochnik"] else ""):
        if not put:
            continue
        f = _fajl(put, koren)
        if f.is_file():
            for s in f.read_text(encoding="utf-8", errors="replace").splitlines():
                yield s, False, f.name
    demo_f = _demo_fajl(koren)
    if demo_f is not None:
        for nomer, s in enumerate(demo_f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if nomera is None or nomer in nomera:
                yield s, True, demo_f.name


# Свой сбор новых отзывов: kabinet/sbor_novyh.py запускает цепочку с меткой
# novye-<kod>-<ГГГГММДД-ЧЧММ> (2ГИС) или novye-<kod>-<ГГГГММДД-ЧЧММ>-yandex (Яндекс); цепочка пишет
# konvejer3-<метка>.jsonl в папку результатов (sbor_novyh.puti().vyhod); раньше - рядом с собой, там же istochnik
# клиники, поэтому читаются обе папки. Площадка отзыва: поле "ploshchadka" записи,
# иначе окончание метки, иначе 2ГИС. Цепочка поле площадки не переносит, поэтому площадки разделены метками.
PLOSHCHADKA_PO_UMOLCHANIYU = "2ГИС"


def ploshchadka_otzyva(znachenie, po_umolchaniyu: str = PLOSHCHADKA_PO_UMOLCHANIYU) -> str:
    """'yandex' / 'Яндекс' -> 'Яндекс', '2gis' / '2ГИС' -> '2ГИС'; пусто или непонятно - po_umolchaniyu."""
    z = str(znachenie or "").strip().casefold()
    if "yandex" in z or "яндекс" in z:
        return "Яндекс"
    if "2gis" in z or "2гис" in z:
        return "2ГИС"
    return po_umolchaniyu


def _shablon_novyh(kod: str):
    """Имя файла свежего сбора клиники: konvejer3-novye-<kod>-<ГГГГММДД-ЧЧММ>[-<хвост>].jsonl; хвост - площадка
    (yandex) и/или номер клиники-источника демо (i2, i2-yandex - sbor_novyh, поле "istochniki")."""
    import re
    return re.compile(rf"^konvejer3-novye-{re.escape(kod)}-(\d{{8}}-\d{{4}})(?:-([a-z0-9]+(?:-[a-z0-9]+)*))?\.jsonl$")


def fajly_novyh(klinika, koren: Path) -> list[Path]:
    """Файлы konvejer3-novye-<kod>-*.jsonl в папке istochnik клиники и в папке результатов цепочки, по имени (по времени
    сбора). Нет istochnik - пусто."""
    if not klinika["istochnik"]:
        return []
    from . import sbor_novyh          # здесь, а не наверху: sbor_novyh сам импортирует importer
    papki = {_fajl(klinika["istochnik"], koren).parent.resolve(), sbor_novyh.puti().vyhod.resolve()}
    shablon = _shablon_novyh(klinika["kod"])
    najdeno = {f.resolve() for papka in papki if papka.is_dir()
               for f in papka.glob(f"konvejer3-novye-{klinika['kod']}-*.jsonl") if shablon.match(f.name)}
    return sorted(najdeno, key=lambda f: (f.name, str(f)))


def put_meta(fajl_cepochki: Path) -> Path:
    """konvejer3-<метка>.jsonl -> konvejer3-<метка>.meta.json рядом с ним."""
    return fajl_cepochki.with_name(fajl_cepochki.name[:-len(".jsonl")] + ".meta.json")


def meta_fajla(f: Path) -> dict:
    """Сведения о прогоне цепочки рядом с её файлом: konvejer3-<метка>.meta.json ({"model", "prompt_versiya"}), его
    пишет kabinet/sbor_novyh.py (модель разбора пишется при импорте). Нет файла или он битый - пусто."""
    m = put_meta(f) if f.name.endswith(".jsonl") else None
    try:
        d = json.loads(m.read_text(encoding="utf-8")) if m is not None and m.is_file() else {}
    except (OSError, ValueError):
        return {}
    return {k: str(v).strip() for k, v in d.items() if k in ("model", "prompt_versiya") and isinstance(v, str) and v.strip()} \
        if isinstance(d, dict) else {}


# имя файла прогона -> сведения из meta.json (заполняет _stroki_novyh, читает _polya_razbora)
_META: dict[str, dict] = {}


def _stroki_novyh(klinika, koren: Path):
    """(строка, площадка по имени файла, имя файла) из файлов свежего сбора клиники."""
    shablon = _shablon_novyh(klinika["kod"])
    for f in fajly_novyh(klinika, koren):
        ploshchadka = ploshchadka_otzyva(shablon.match(f.name).group(2))
        _META[f.name] = meta_fajla(f)
        for s in f.read_text(encoding="utf-8", errors="replace").splitlines():
            yield s, ploshchadka, f.name


def _est_rabota_lyudej(conn: sqlite3.Connection, otzyv_id: int) -> bool:
    """По отзыву уже работали люди: есть заметки или строки журнала (правка, «Опубликовал», передача, «Обратился»…)."""
    return any(conn.execute(f"SELECT 1 FROM {t} WHERE otzyv_id = ? LIMIT 1", (otzyv_id,)).fetchone()
               for t in ("zametki", "zhurnal"))                     # имена таблиц - константы кода


def ubrat_lishnie_demo(conn: sqlite3.Connection, klinika_id: int, ostavit: set[str]) -> int:
    """Удаляет демо-отзывы клиники, чьих ключей нет в ostavit, вместе с задачей, ответом и разбором (как --ubrat-demo,
    только выборочно). Возвращает число удалённых отзывов.

    Отзыв, по которому уже работали люди (заметки, журнал), не удаляется: автоимпорт не должен молча стирать заметки и
    журнал аудита; такой отзыв убирается только явной командой --ubrat-demo."""
    lishnie = [r[0] for r in conn.execute("SELECT id, klyuch FROM otzyvy WHERE klinika_id = ? AND demo = 1", (klinika_id,))
               if r[1] not in ostavit and not _est_rabota_lyudej(conn, r[0])]
    udalit_otzyvy(conn, lishnie)
    return len(lishnie)


# таблицы со строками отзыва (otzyv_id): удаляются вместе с отзывом. История версий, ответы площадки, комментарии и ключи
# изменений - тоже (иначе внешний ключ не дал бы удалить демо-отзыв, у которого есть «Написал снова, недоволен»)
TABLICY_OTZYVA = ("zhurnal", "zametki", "istoriya_otzyva", "otvety_pl_istoriya", "kommentarii", "klyuchi_izmenenij",
                  "zadachi", "otvety", "razbor")


def udalit_otzyvy(conn: sqlite3.Connection, idy: list[int]) -> None:
    """Удаляет отзывы с id из idy со всеми их строками (TABLICY_OTZYVA); ссылка «было» другого отзыва на удалённый
    (otvety.bylo_otzyv_id) снимается. Вызывают только чистки демо (ubrat_demo, ubrat_lishnie_demo) с id демо-отзывов."""
    est = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    for oid in idy:
        for tablica in TABLICY_OTZYVA:                    # имена таблиц - константы кода
            if tablica in est:
                conn.execute(f"DELETE FROM {tablica} WHERE otzyv_id = ?", (oid,))
        conn.execute("UPDATE otvety SET bylo_otzyv_id = NULL WHERE bylo_otzyv_id = ?", (oid,))
        conn.execute("DELETE FROM otzyvy WHERE id = ?", (oid,))


def _v_demo(zapis: dict, klinika) -> dict:
    zapis = dict(zapis, demo=True)
    for pole in ("otvet", "posle_redaktora", "chernovik"):
        if isinstance(zapis.get(pole), str):
            zapis[pole] = zapis[pole].replace(DEMO_PODPIS, klinika["podpis"] or "").replace("«Демо-набор»", f"«{klinika['nazvanie']}»")
    return zapis


def _fajl(put: str, koren: Path) -> Path:
    p = Path(put)
    return p if p.is_absolute() else koren / p


def _tablica(put: Path) -> tuple[dict[str, str], str]:
    """-> (код темы -> название, первая заготовка короткого ответа). Нет таблицы - пусто."""
    try:
        t = json.loads(put.read_text(encoding="utf-8"))
        nazvaniya = {k: v.get("nazvanie", k) for k, v in (t.get("temy") or {}).items()}
        korotkie = t.get("korotkij_otvet") or []
        return nazvaniya, (str(korotkie[0]) if korotkie else "")
    except (OSError, ValueError, AttributeError, IndexError):
        return {}, ""


def _avtor_zapisi(zapis: dict) -> str:
    """Имя автора из самой записи цепочки (если цепочка его передала), нормализованное: регистр и пробелы не важны."""
    for k in avtory.KLYUCHI_SYROGO:
        if isinstance(zapis.get(k), str) and zapis[k].strip():
            return " ".join(zapis[k].casefold().split())
    return ""


def klyuch_otzyva(kod: str, data, zvezd, tekst, ploshchadka: str = "", avtor: str = "", nomer: int = 1) -> str:
    """Ключ отзыва: клиника, площадка, дата, звёзды, автор, текст и номер одинаковой записи
    в своём файле (две оценки 5★ без текста в один день от разных людей - два отзыва, а не один)."""
    osnova = f"{kod}|{ploshchadka}|{data}|{zvezd}|{avtor}|{tekst}"
    if nomer > 1:
        osnova += f"|#{nomer}"
    return hashlib.sha1(osnova.encode("utf-8")).hexdigest()


def perevesti_klyuchi(conn: sqlite3.Connection) -> int:
    """Миграция ключей: ключ каждой строки otzyvy пересчитывается по новой формуле из исходной записи цепочки
    (razbor.syroe: дата, звёзды, текст, автор - как при импорте) и площадки строки. id, задачи, ответы, журнал, заметки
    не трогаются - меняется только колонка klyuch. Одинаковые основы (в старой базе их нет: прежний ключ их склеивал) -
    по номеру в порядке id. Возвращает число строк с изменённым ключом."""
    kody = {r[0]: r[1] for r in conn.execute("SELECT id, kod FROM kliniki")}
    nomera: dict[tuple, int] = {}
    novye: list[tuple[str, int]] = []
    for r in conn.execute("SELECT o.id, o.klinika_id, o.klyuch, o.ploshchadka, o.data, o.zvezd, o.tekst, r.syroe "
                          "FROM otzyvy o LEFT JOIN razbor r ON r.otzyv_id = o.id ORDER BY o.id").fetchall():
        try:
            zapis = json.loads(r[7] or "{}")
        except (TypeError, ValueError):
            zapis = {}
        if not isinstance(zapis, dict) or "data" not in zapis:
            zapis = {"data": r[4], "zvezd": r[5], "tekst": r[6]}          # записи цепочки нет - по колонкам строки
        ploshchadka, avtor = r[3] or "", _avtor_zapisi(zapis)
        osnova = (r[1], ploshchadka, str(zapis.get("data")), str(zapis.get("zvezd")), avtor, str(zapis.get("tekst")))
        nomera[osnova] = nomera.get(osnova, 0) + 1
        klyuch = klyuch_otzyva(kody.get(r[1], ""), zapis.get("data"), zapis.get("zvezd"), zapis.get("tekst"), ploshchadka,
                               avtor, nomera[osnova])
        if klyuch != r[2]:
            novye.append((klyuch, r[0]))
    # два шага, чтобы UNIQUE не сработал на промежуточном совпадении старого и нового ключа разных строк
    conn.executemany("UPDATE otzyvy SET klyuch = 'pereschet:' || id WHERE id = ?", [(i,) for _, i in novye])
    conn.executemany("UPDATE otzyvy SET klyuch = ? WHERE id = ?", novye)
    return len(novye)


def _ne_razobran(zapis: dict) -> bool:
    return any("не разобран" in str(p).lower() for p in (zapis.get("pometki") or []))


def _iso(d) -> str | None:
    return d.isoformat(timespec="seconds") if d is not None else None


def _korotkij_tekst(srok_cepochki: str, shablon: str, podpis: str) -> str | None:
    """Заготовка короткого ответа для «разбор = да»: первая строка таблицы + пустая строка + подпись клиники."""
    if not shablon or not sroki.nuzhen_polnyj(srok_cepochki):
        return None
    return shablon + ("\n\n" + podpis if podpis else "")


def _polya_razbora(zapis: dict, nazvaniya_tem: dict[str, str], imya_fajla: str = "") -> dict:
    """Значения колонок таблицы razbor (без otzyv_id). imya_fajla - файл прогона (для model / prompt_versiya)."""
    rz = zapis.get("razbor") if isinstance(zapis.get("razbor"), dict) else {}
    pometki = [str(p) for p in (zapis.get("pometki") or [])]
    srok = str(zapis.get("srok") or "")
    put = str(zapis.get("put") or "")
    temy = zapis.get("temy") or rz.get("temy_zhalob") or []
    flagi = [str(f) for f in rz["flagi"]] if isinstance(rz.get("flagi"), list) else []
    return {
        "ocenka": rz.get("otsenka_po_tekstu") if isinstance(rz.get("otsenka_po_tekstu"), int) else None,
        "put": put,
        "komu": _komu(zapis),
        "srok_tekst": srok,
        "temy": _json(temy, []),
        "temy_nazvaniya": _json([nazvaniya_tem.get(t, t) for t in temy], []),
        "zona": str(zapis.get("zona") or ""),
        "opasnyj": _json(zapis.get("opasnyj"), []),
        "ushel": 1 if zapis.get("ushel") else 0,
        "predlozhenie": 1 if rz.get("predlozhenie") else 0,
        "ne_pro_nas": 1 if (put == "не про нас" or rz.get("ne_pro_nas")) else 0,
        "yazyk": str(rz.get("yazyk") or ""),
        "pomoshch_seychas": 1 if (any(p.lower().startswith("нужна помощь сейчас") for p in pometki) or srok.startswith("СРОЧНО")) else 0,
        "prosit_svyaz": 1 if any("просит связаться" in p.lower() for p in pometki) else 0,
        "ne_razobran": 1 if any("не разобран" in p.lower() for p in pometki) else 0,
        "pometki": _json(pometki, []),
        "podskazka": str(zapis.get("podskazka") or ""),
        "sut_drugoe": str(zapis.get("sut_drugoe") or ""),
        "zadacha_tekst": str(zapis.get("zadacha") or ""),
        "zadacha_obratilsya": str(zapis.get("zadacha_obratilsya") or ""),
        "syroe": json.dumps(zapis, ensure_ascii=False),
        # копия управляющему: причины считает kopiya.prichiny; маршрут и сроки от неё не зависят
        "kopiya_upr": _json(kopiya.prichiny(put, _komu(zapis), temy, bool(zapis.get("ushel")), bool(rz.get("predlozhenie")),
                                            str(zapis.get("tekst") or ""), flagi), []),
        **model_i_versiya(zapis, imya_fajla),
        # суть отзыва от шага разбора цепочки (верхнее поле «sut» записи) - сразу в razbor.sut_kratko; нет поля -
        # колонку не трогаем (её дозаполняет prostavit_sut из файлов сути sut-<клиника>.jsonl)
        **({"sut_kratko": " ".join(str(zapis["sut"]).split())} if str(zapis.get("sut") or "").strip() else {}),
    }


# Модель и версия промпта разбора. Цепочка (konvejer_a2_v3.py) этих полей в запись сейчас не пишет - импорт берёт их из
# записи, если они там появятся, иначе из метки прогона в имени файла, иначе baza.NEIZVESTNO. Метки моделей - из
# скриптов запуска прогонов цепочки (в репозиторий не входят): g3u -
# GIGA_MODEL=GigaChat-3-Ultra, g35 - GigaChat-3.5-Ultra-Reasoning, g4 - GigaChat-4-708B-A41B; vN рядом с меткой модели
# (g4-v8, g4v9) - версия промпта «Разбор» (RAZBOR=prompt-razbor-vN-...). Время прогона - из метки свежего сбора
# (novye-<kod>-ГГГГММДД-ЧЧММ).
MODELI_PO_METKE = {"g3u": "GigaChat-3-Ultra", "g35": "GigaChat-3.5-Ultra-Reasoning", "g4": "GigaChat-4-708B-A41B"}


def iz_imeni_fajla(imya: str) -> dict:
    """{"model", "prompt_versiya", "razobrano_kogda"} по имени файла прогона konvejer3-<метка>.jsonl; чего нет - нет ключа."""
    import re
    metka = re.sub(r"\.jsonl$", "", re.sub(r"^konvejer3-", "", str(imya or "")))
    chasti = metka.split("-")
    itog: dict = {}
    for i, ch in enumerate(chasti):
        sled = chasti[i + 1] if i + 1 < len(chasti) else ""
        m = re.fullmatch(r"(g3u|g35|g4)(v\d+[a-z]?)?", ch)
        if m and "model" not in itog:
            itog["model"] = MODELI_PO_METKE[m.group(1)]
            if m.group(2):
                itog["prompt_versiya"] = m.group(2)
            elif re.fullmatch(r"v\d+[a-z]?", sled):
                itog["prompt_versiya"] = sled
        if re.fullmatch(r"\d{8}", ch) and re.fullmatch(r"\d{4}", sled):
            itog["razobrano_kogda"] = f"{ch[:4]}-{ch[4:6]}-{ch[6:]}T{sled[:2]}:{sled[2:]}"
    return itog


def model_i_versiya(zapis: dict, imya_fajla: str = "") -> dict:
    """Колонки razbor.model / prompt_versiya / razobrano_kogda: поле записи цепочки, иначе сведения прогона рядом с файлом
    (konvejer3-<метка>.meta.json, пишет sbor_novyh), иначе имя файла, иначе «неизвестно»."""
    po_imeni = {**iz_imeni_fajla(imya_fajla), **_META.get(imya_fajla, {})}
    itog = {}
    for pole in ("model", "prompt_versiya", "razobrano_kogda"):
        v = zapis.get(pole)
        v = str(v).strip() if isinstance(v, (str, int, float)) and not isinstance(v, bool) else ""
        itog[pole] = v or po_imeni.get(pole) or baza.NEIZVESTNO
    return itog


def _komu(zapis: dict) -> str:
    return "upravlyayushchij" if str(zapis.get("komu") or "").startswith("УПРАВЛЯЮЩИЙ") else "administrator"


def _polya_otvetov(zapis: dict) -> dict:
    """Значения колонок otvety, приходящие из цепочки (tekst_admin и izmeneno - только администратор)."""
    return {
        "obrazec": str(zapis.get("obrazec") or ""),
        "chernovik": str(zapis.get("chernovik") or ""),
        "posle_redaktora": str(zapis.get("posle_redaktora") or ""),
        "otvet": str(zapis.get("otvet") or ""),
        "narusheniya": _json(zapis.get("narusheniya"), []),
        "ubrano": _json(zapis.get("ubrano"), []),
    }


SVEZHIJ_DNEJ = 7   # новый - не старше недели; старше недели - уже не новый отзыв


def tekst_dlya_bazy(zapis: dict) -> str:
    """Текст отзыва для otzyvy.tekst - исходный (поле цепочки "tekst_ishodnyj"); поля нет (прогоны до него) - текст
    записи, он обезличен: исходный потом восстанавливает ishodnyj_tekst.prostavit из таблиц сбора. В GigaChat идёт
    только обезличенный текст записи ("tekst"); ключ отзыва тоже считается по нему (klyuch_otzyva).
    Хвост «… Ещё» Яндекса срезается (obshchee.bez_hvosta_eshche); ключ отзыва считается по записи как раньше."""
    return obshchee.bez_hvosta_eshche(zapis.get("tekst_ishodnyj") or zapis.get("tekst") or "")


def _novyj(data: str, podklyuchena: str, sozdano: str) -> int:
    """Новый (со сроком) — написан после подключения клиники И не старше 7 дней на момент загрузки в базу (sozdano).
    Иначе старый (без срока, очередь «Старые»): первый сбор, запоздавший сбор, Яндекс за прошлые годы."""
    from datetime import date, timedelta
    if not (data and podklyuchena and data[:10] >= podklyuchena):
        return 0
    try:
        granica = (date.fromisoformat(str(sozdano)[:10]) - timedelta(days=SVEZHIJ_DNEJ)).isoformat()
    except ValueError:
        return 1
    return 1 if data[:10] >= granica else 0


def _dobavit_zapis(conn: sqlite3.Connection, klinika, zapis: dict, klyuch: str, podklyuchena: str,
                   nazvaniya_tem: dict[str, str], shablon_korotkogo: str, ploshchadka: str = "",
                   imya_fajla: str = "") -> None:
    """ploshchadka - площадка этого отзыва (свежий сбор); пусто - площадка клиники из конфига.
    imya_fajla - файл прогона, из которого пришла запись (модель и версия промпта, если их нет в самой записи)."""
    pol = _polya_razbora(zapis, nazvaniya_tem, imya_fajla)
    data = str(zapis.get("data") or "")
    zvezd_s = str(zapis.get("zvezd") or "")
    zvezd = int(zvezd_s) if zvezd_s.isdigit() else None
    sejchas = obshchee.seychas().isoformat(timespec="seconds")
    novyj = _novyj(data, podklyuchena, sejchas)
    srok, srok_polnyj = sroki.vychislit_sroki(data, pol["srok_tekst"], pol["komu"], bool(novyj),
                                              bool(pol["pomoshch_seychas"]), bool(pol["ne_pro_nas"]))

    cur = conn.execute(
        "INSERT INTO otzyvy (klinika_id, klyuch, ploshchadka, data, zvezd, tekst, novyj, sozdano, demo) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (klinika["id"], klyuch, ploshchadka or klinika["ploshchadka"], data, zvezd, tekst_dlya_bazy(zapis), novyj, sejchas,
         1 if zapis.get("demo") else 0))
    otzyv_id = cur.lastrowid

    kolonki = ", ".join(pol)        # имена колонок - из кода выше, не из ввода
    conn.execute(f"INSERT INTO razbor (otzyv_id, {kolonki}) VALUES (?{', ?' * len(pol)})", (otzyv_id, *pol.values()))

    ot = _polya_otvetov(zapis)
    ot["korotkij"] = _korotkij_tekst(pol["srok_tekst"], shablon_korotkogo, klinika["podpis"])
    kolonki = ", ".join(ot)
    conn.execute(f"INSERT INTO otvety (otzyv_id, {kolonki}) VALUES (?{', ?' * len(ot)})", (otzyv_id, *ot.values()))

    # хозяин задачи: опасный, грубость, к руководству - управляющий
    hozyain = _hozyain(pol)
    if hozyain == "upravlyayushchij":
        # у задач управляющего (в т.ч. грубость и «к руководству») срока нет: его сроки не ставятся, только логи; задача
        # управляющего не двухэтапная
        srok = srok_polnyj = None
    conn.execute(
        "INSERT INTO zadachi (otzyv_id, klinika_id, komu, staryj, status, srok, srok_polnyj, sozdano) "
        "VALUES (?, ?, ?, ?, 'otkryta', ?, ?, ?)",
        (otzyv_id, klinika["id"], hozyain, 1 - novyj, _iso(srok), _iso(srok_polnyj), sejchas))


def _obnovit_ne_razobrannyj(conn: sqlite3.Connection, otzyv_id: int, klinika, zapis: dict,
                            nazvaniya_tem: dict[str, str], shablon_korotkogo: str, imya_fajla: str = "") -> None:
    """Заменяет «не разобран» разобранной записью. tekst_admin, izmeneno и статус задачи не трогаем."""
    pol = _polya_razbora(zapis, nazvaniya_tem, imya_fajla)
    # причина копии «написал снова, недоволен» (её ставит загрузка изменений, не цепочка) не теряется
    from . import izmeneniya
    bylo = conn.execute("SELECT kopiya_upr FROM razbor WHERE otzyv_id = ?", (otzyv_id,)).fetchone()
    kody = kopiya.iz_kolonki(pol["kopiya_upr"])
    if bylo is not None and izmeneniya.KOD_PRICHINY in kopiya.iz_kolonki(bylo[0]) and izmeneniya.KOD_PRICHINY not in kody:
        pol["kopiya_upr"] = _json(kody + [izmeneniya.KOD_PRICHINY], [])
    conn.execute(f"UPDATE razbor SET {', '.join(k + ' = ?' for k in pol)} WHERE otzyv_id = ?", (*pol.values(), otzyv_id))
    ot = _polya_otvetov(zapis)
    ot["korotkij"] = _korotkij_tekst(pol["srok_tekst"], shablon_korotkogo, klinika["podpis"])
    conn.execute(f"UPDATE otvety SET {', '.join(k + ' = ?' for k in ot)} WHERE otzyv_id = ?", (*ot.values(), otzyv_id))
    # маршрут отзыва, который передал человек (peredal), импорт не меняет
    conn.execute("UPDATE zadachi SET komu = ? WHERE otzyv_id = ? AND status = 'otkryta' AND peredal IS NULL",
                 (_hozyain(pol), otzyv_id))


# ---------- разбор новой версии изменённого отзыва ----------

def primenit_pererazbor(conn: sqlite3.Connection, otzyv_id: int, klinika, zapis: dict, nazvaniya_tem: dict[str, str],
                        shablon_korotkogo: str, imya_fajla: str = "") -> None:
    """Запись цепочки по новой версии изменённого отзыва -> razbor и черновик ТОЙ ЖЕ строки (те же поля, что у нового
    отзыва, _polya_razbora / _polya_otvetov). Задачу (хозяин, статус, сроки) не трогает; правку администратора
    (otvety.tekst_admin) не трогает. Причина копии «написал снова» остаётся; новая версия опасная - управляющему копия
    (причина «опасный», как у опасного нового отзыва), даже если хозяин задачи - администратор."""
    from . import izmeneniya
    bylo = conn.execute("SELECT kopiya_upr, syroe FROM razbor WHERE otzyv_id = ?", (otzyv_id,)).fetchone()
    if bylo is not None:
        # имя автора на экране берётся и из исходной записи (avtory.imya): цепочка его не переносит - берём из прежней
        try:
            staroe = json.loads(bylo["syroe"] or "{}")
        except (TypeError, ValueError):
            staroe = {}
        if isinstance(staroe, dict):
            zapis = {**{k: staroe[k] for k in avtory.KLYUCHI_SYROGO if k in staroe and k not in zapis}, **zapis}
    pol = _polya_razbora(zapis, nazvaniya_tem, imya_fajla)
    kody = set(kopiya.iz_kolonki(pol["kopiya_upr"]))
    if bylo is not None and izmeneniya.KOD_PRICHINY in kopiya.iz_kolonki(bylo["kopiya_upr"]):
        kody.add(izmeneniya.KOD_PRICHINY)
    if kopiya.opasnyj_otzyv(kody, pol["opasnyj"]):
        kody.add("opasnyj")
    pol["kopiya_upr"] = _json([k for k in kopiya.PRICHINY if k in kody], [])
    pol["pererazbor"] = izmeneniya.RAZOBRAN_ZANOVO
    pol["temy_pohvaly"] = None              # темы похвалы - заново (pohvala.razmetit_novye), если новая версия хорошая
    conn.execute(f"UPDATE razbor SET {', '.join(k + ' = ?' for k in pol)} WHERE otzyv_id = ?", (*pol.values(), otzyv_id))
    ot = _polya_otvetov(zapis)
    ot["korotkij"] = _korotkij_tekst(pol["srok_tekst"], shablon_korotkogo, klinika["podpis"])
    conn.execute(f"UPDATE otvety SET {', '.join(k + ' = ?' for k in ot)} WHERE otzyv_id = ?", (*ot.values(), otzyv_id))


def _sloy_teksta(t) -> str:
    import re
    return re.sub(r"\s+", " ", str(t or "").casefold().replace("ё", "е")).strip()[:200]


POROG_PERERAZBORA = 0.6      # сходство начала текста (запись цепочки обезличена - точного совпадения нет), как в sbor_novyh


def nayti_zhdushchij(conn: sqlite3.Connection, klinika_id: int, ploshchadka: str, zapis: dict) -> int | None:
    """Отзыв, ждущий разбора новой версии (razbor.pererazbor = 1), к которому относится запись цепочки: та же клиника,
    площадка, дата и звёзды; несколько таких - самый похожий по началу текста (не ниже порога, без ничьей). Нет - None."""
    from difflib import SequenceMatcher
    from . import izmeneniya
    zvezd = str(zapis.get("zvezd") or "")
    kandidaty = [r for r in conn.execute(
        "SELECT o.id, o.zvezd, o.tekst FROM otzyvy o JOIN razbor r ON r.otzyv_id = o.id WHERE o.klinika_id = ? "
        "AND o.ploshchadka = ? AND o.demo = 0 AND r.pererazbor = ? AND substr(COALESCE(o.data, ''), 1, 10) = ?",
        (klinika_id, ploshchadka, izmeneniya.ZHDET_RAZBORA, str(zapis.get("data") or "")[:10]))
        if str(r["zvezd"] if r["zvezd"] is not None else "") == zvezd]
    if len(kandidaty) == 1:
        return kandidaty[0]["id"]
    tekst = _sloy_teksta(tekst_dlya_bazy(zapis))        # в базе - исходный текст, сравниваем с исходным
    ocenki = sorted(((SequenceMatcher(None, _sloy_teksta(r["tekst"]), tekst).ratio(), r["id"]) for r in kandidaty),
                    reverse=True)
    if ocenki and ocenki[0][0] >= POROG_PERERAZBORA and (len(ocenki) == 1 or ocenki[1][0] < ocenki[0][0]):
        return ocenki[0][1]
    return None


def importirovat_pererazbor(conn: sqlite3.Connection, klinika, fajl: Path, ploshchadka: str) -> dict:
    """Файл цепочки по изменённым отзывам (konvejer3-pererazbor-<kod>-*.jsonl, пишет kabinet/sbor_novyh.py) -> разбор
    тех же строк. Новый отзыв не заводится. -> {"primeneno", "ne_najdeno", "nepolnyh"}."""
    n = nastrojki.poluchit()
    nazvaniya_tem, shablon_korotkogo = _tablica(n.tablica)
    _META[fajl.name] = meta_fajla(fajl)
    itog = {"primeneno": 0, "ne_najdeno": 0, "nepolnyh": 0}
    if not fajl.is_file():
        return itog
    for stroka in fajl.read_text(encoding="utf-8", errors="replace").splitlines():
        if not stroka.strip():
            continue
        try:
            zapis = json.loads(stroka)
        except ValueError:
            zapis = None
        if not isinstance(zapis, dict):
            itog["nepolnyh"] += 1
            continue
        otzyv_id = nayti_zhdushchij(conn, klinika["id"], ploshchadka, zapis)
        if otzyv_id is None:
            itog["ne_najdeno"] += 1
            continue
        with conn:
            primenit_pererazbor(conn, otzyv_id, klinika, zapis, nazvaniya_tem, shablon_korotkogo, fajl.name)
        itog["primeneno"] += 1
    return itog


def _hozyain(pol: dict) -> str:
    """Хозяин задачи по колонкам razbor: маршрут цепочки (komu) и причины копии (kopiya_upr)."""
    return kopiya.hozyain(pol["komu"], kopiya.iz_kolonki(pol["kopiya_upr"]))


def prostavit_hozyaev(conn: sqlite3.Connection, klinika_id: int) -> int:
    """Хозяин у открытых задач, маршрут которых не задавал человек (peredal IS NULL): старые базы, импортированные до правила хозяина.

    Возвращает число изменённых задач. Закрытые и переданные не трогает.
    """
    stroki = conn.execute(
        "SELECT z.id AS zid, z.komu AS komu, r.komu AS komu_cepochki, r.kopiya_upr AS kopiya_upr "
        "FROM zadachi z JOIN razbor r ON r.otzyv_id = z.otzyv_id "
        # у отзыва, изменённого автором (razbor.pererazbor), хозяин не меняется - его разбор новой версии не двигает
        "WHERE z.klinika_id = ? AND z.status IN (?, ?) AND z.peredal IS NULL AND r.pererazbor IS NULL",
        (klinika_id, *obshchee.OTKRYTYE)).fetchall()
    izmeneno = 0
    for s in stroki:
        nuzhen = kopiya.hozyain(s["komu_cepochki"], kopiya.iz_kolonki(s["kopiya_upr"]))
        if nuzhen != s["komu"]:
            conn.execute("UPDATE zadachi SET komu = ? WHERE id = ?", (nuzhen, s["zid"]))
            izmeneno += 1
    return izmeneno


def peresschitat_otkrytye(conn: sqlite3.Connection, klinika) -> int:
    """У открытых задач клиники пересчитывает новый/старый и сроки от текущей даты подключения. vydano_den не трогает.

    Задачи, которые передал человек (peredal не пуст), не пересчитываются: иначе опасный, переданный
    управляющим администратору, получил бы обычный срок от даты отзыва и сразу стал бы просроченным.
    """
    podklyuchena = klinika["podklyuchena"] or ""
    stroki = conn.execute(
        # срок - по маршруту цепочки (razbor.komu); у задачи управляющего (хозяин) срока нет
        "SELECT z.id AS zid, z.otzyv_id, COALESCE(r.komu, z.komu) AS komu, z.komu AS hozyain, z.staryj, z.srok, "
        "       z.srok_polnyj, z.srok_ot, "
        "       o.data, o.novyj, o.sozdano, "
        "       r.srok_tekst, COALESCE(r.pomoshch_seychas, 0) AS pomoshch_seychas, COALESCE(r.ne_pro_nas, 0) AS ne_pro_nas "
        "FROM zadachi z JOIN otzyvy o ON o.id = z.otzyv_id LEFT JOIN razbor r ON r.otzyv_id = o.id "
        # сроки задачи изменённого отзыва задаёт логика изменения (izmeneniya), не разбор новой версии
        "WHERE z.klinika_id = ? AND z.status = 'otkryta' AND z.peredal IS NULL AND r.pererazbor IS NULL",
        (klinika["id"],)).fetchall()
    izmeneno = 0
    for s in stroki:
        if s["srok_ot"]:
            # задача, переоткрытая изменением отзыва (kabinet/izmeneniya.py): срок поставлен от даты изменения при
            # переоткрытии и от даты отзыва не пересчитывается
            continue
        data = str(s["data"] or "")
        novyj = _novyj(data, podklyuchena, s["sozdano"] or obshchee.seychas().isoformat())
        srok, srok_polnyj = sroki.vychislit_sroki(data, s["srok_tekst"], s["komu"], bool(novyj),
                                                  bool(s["pomoshch_seychas"]), bool(s["ne_pro_nas"]))
        if s["hozyain"] == "upravlyayushchij":
            srok = srok_polnyj = None           # задачам управляющего сроков нет, и они не двухэтапные
        novye = (1 - novyj, _iso(srok), _iso(srok_polnyj))
        if novye == (s["staryj"], s["srok"], s["srok_polnyj"]) and novyj == s["novyj"]:
            continue
        conn.execute("UPDATE otzyvy SET novyj = ? WHERE id = ?", (novyj, s["otzyv_id"]))
        conn.execute("UPDATE zadachi SET staryj = ?, srok = ?, srok_polnyj = ? WHERE id = ?", (*novye, s["zid"]))
        izmeneno += 1
    return izmeneno


def prostavit_kopii(conn: sqlite3.Connection, klinika_id: int) -> int:
    """Дозаполняет причины копии (razbor.kopiya_upr IS NULL) у старых баз; возвращает число строк.

    Те же правила, что при импорте (kopiya.prichiny), по колонкам и сырой записи цепочки. Маршрут и сроки не трогает.
"""
    stroki = conn.execute(
        "SELECT r.otzyv_id, r.put, r.komu, r.temy, r.ushel, r.predlozhenie, r.syroe, o.tekst "
        "FROM razbor r JOIN otzyvy o ON o.id = r.otzyv_id "
        "WHERE o.klinika_id = ? AND r.kopiya_upr IS NULL", (klinika_id,)).fetchall()
    for s in stroki:
        try:
            temy = json.loads(s["temy"] or "[]")
        except (TypeError, ValueError):
            temy = []
        flagi = svodka._razbor_zapisi(s["syroe"]).get("flagi")
        kody = kopiya.prichiny(s["put"], s["komu"], temy, bool(s["ushel"]), bool(s["predlozhenie"]), s["tekst"],
                               [str(f) for f in flagi] if isinstance(flagi, list) else [])
        conn.execute("UPDATE razbor SET kopiya_upr = ? WHERE otzyv_id = ?", (_json(kody, []), s["otzyv_id"]))
    return len(stroki)


def _sut_iz_fajla(kod: str, koren: Path) -> dict[tuple[str, str, str], str]:
    """{(data, zvezd, tekst): суть} из sut-<kod>.jsonl; нет файла или папки - пусто; битые строки пропускаются."""
    import os
    papka = os.environ.get("KABINET_SUT_PAPKA", SUT_PAPKA)
    if not papka:
        return {}
    f = _fajl(str(Path(papka) / f"sut-{kod}.jsonl"), koren)
    if not f.is_file():
        return {}
    itog: dict[tuple[str, str, str], str] = {}
    for s in f.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            z = json.loads(s)
        except ValueError:
            continue
        if isinstance(z, dict) and str(z.get("sut") or "").strip():
            itog[(str(z.get("data")), str(z.get("zvezd")), str(z.get("tekst")))] = str(z["sut"]).strip()
    return itog


def _tekst_zapisi(syroe) -> str:
    """Поле "tekst" исходной записи цепочки (razbor.syroe) - обезличенный текст; нет - ''."""
    try:
        z = json.loads(syroe or "{}")
    except (TypeError, ValueError):
        return ""
    return str(z.get("tekst") or "") if isinstance(z, dict) else ""


def prostavit_sut(conn: sqlite3.Connection, klinika, koren: Path) -> int:
    """Дозаполняет razbor.sut_kratko (NULL) из файлов сути по data + zvezd + tekst; демо-отзывы - из файла демо-набора.

    Возвращает число заполненных строк. Уже заполненное не перезаписывается; нет файла - ничего не меняется.
    """
    rows = conn.execute(
        "SELECT o.id AS otzyv_id, o.data, o.zvezd, o.tekst, o.demo, r.syroe FROM otzyvy o JOIN razbor r ON r.otzyv_id = o.id "
        "WHERE o.klinika_id = ? AND r.sut_kratko IS NULL", (klinika["id"],)).fetchall()
    if not rows:
        return 0
    svoi, demo = _sut_iz_fajla(klinika["kod"], koren), _sut_iz_fajla(SUT_DEMO_KOD, koren)
    zapolneno = 0
    for s in rows:
        fajl = demo if s["demo"] else svoi
        # файлы сути - по обезличенному тексту записи цепочки (razbor.syroe), в базе текст исходный
        sut = (fajl.get((str(s["data"]), str(s["zvezd"]), str(s["tekst"])))
               or fajl.get((str(s["data"]), str(s["zvezd"]), _tekst_zapisi(s["syroe"]))))
        if sut:
            conn.execute("UPDATE razbor SET sut_kratko = ? WHERE otzyv_id = ?", (sut, s["otzyv_id"]))
            zapolneno += 1
    return zapolneno


def importirovat_vse(put_bazy=None, put_klinik=None, podklyuchena=None) -> list[dict]:
    """Импортирует все клиники из конфига. Возвращает итог по каждой клинике."""
    global POSLEDNIJ_IMPORT
    n = nastrojki.poluchit()
    put_klinik = Path(put_klinik) if put_klinik else n.kliniki
    konfig = json.loads(put_klinik.read_text(encoding="utf-8"))
    nazvaniya_tem, shablon_korotkogo = _tablica(n.tablica)
    itogi: list[dict] = []

    with obshchee.soedinenie(put_bazy) as conn:
        baza.sozdat_shemu(conn)
        for k in konfig:
            # дата подключения при первой вставке берётся из конфига и дальше НЕ обновляется
            # (иначе импорт при старте приложения затирал бы демо-дату)
            conn.execute(
                "INSERT INTO kliniki (kod, nazvanie, gorod, ploshchadka, url_otzyvov, podpis, podklyuchena, istochnik, primechanie) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(kod) DO UPDATE SET nazvanie=excluded.nazvanie, gorod=excluded.gorod, "
                "ploshchadka=excluded.ploshchadka, url_otzyvov=excluded.url_otzyvov, podpis=excluded.podpis, "
                "istochnik=excluded.istochnik, primechanie=excluded.primechanie",
                (k["kod"], k["nazvanie"], k.get("gorod", ""), k.get("ploshchadka", ""), k.get("url_otzyvov", ""),
                 k.get("podpis", ""), k.get("podklyuchena"), k.get("istochnik", ""), k.get("primechanie", "")))
        if podklyuchena:
            conn.execute("UPDATE kliniki SET podklyuchena = ?", (podklyuchena,))
            conn.execute("UPDATE otzyvy SET novyj = CASE WHEN data >= ? THEN 1 ELSE 0 END", (podklyuchena,))
            conn.execute("UPDATE zadachi SET staryj = 1 - (SELECT novyj FROM otzyvy WHERE otzyvy.id = zadachi.otzyv_id)")
        conn.commit()

        for k in konfig:
            klinika = conn.execute("SELECT * FROM kliniki WHERE kod = ?", (k["kod"],)).fetchone()
            itog = {"kod": klinika["kod"], "nazvanie": klinika["nazvanie"], "strok": 0, "dobavleno": 0,
                    "obnovleno": 0, "propushcheno": 0, "nepolnyh": 0, "oshibok": 0, "udaleno_demo": 0, "primechanie": ""}
            fajl = _fajl(klinika["istochnik"], n.koren)
            if not fajl.is_file() and not fajly_novyh(klinika, n.koren):
                itog["primechanie"] = "файл разбора ещё не создан"
                itogi.append(itog)
                peresschitat_otkrytye(conn, klinika)
                prostavit_kopii(conn, klinika["id"])
                prostavit_hozyaev(conn, klinika["id"])
                prostavit_sut(conn, klinika, n.koren)
                avtory.prostavit(conn, klinika["id"], k, n.koren)
                ishodnyj_tekst.prostavit(conn, klinika["id"], k, n.koren)
                conn.commit()
                continue
            nomera = nomera_demo(k)
            nomera_v_fajle: dict[tuple, int] = {}    # (файл, основа ключа) -> сколько таких записей уже было
            demo_klyuchi: set[str] = set()      # ключи демо-строк раскладки этой клиники (что оставить)
            demo_nepolnyh = 0                   # демо-строки, которые не прочитались: набор неполный - чистку пропускаем
            potok = itertools.chain(((s, d, "", im) for s, d, im in _stroki_istochnikov(klinika, n.koren, nomera)),
                                    ((s, False, pl, im) for s, pl, im in _stroki_novyh(klinika, n.koren)))
            for stroka, demo, ploshchadka, imya_fajla in potok:
                if not stroka.strip():
                    continue
                itog["strok"] += 1
                try:
                    zapis = json.loads(stroka)
                except ValueError:       # недописанная последняя строка
                    itog["nepolnyh"] += 1
                    demo_nepolnyh += 1 if demo else 0
                    continue
                if not isinstance(zapis, dict):
                    itog["nepolnyh"] += 1
                    demo_nepolnyh += 1 if demo else 0
                    continue
                if demo:
                    zapis = _v_demo(zapis, klinika)
                # площадка - та же, что пишется в otzyvy.ploshchadka; номер - порядок одинаковых записей в своём файле
                # (перезапуск «не разобранных» лежит в другом файле и попадает в ту же строку базы)
                pl_zapisi = ploshchadka_otzyva(zapis.get("ploshchadka"), ploshchadka) if ploshchadka else ""
                pl_klyucha = pl_zapisi or klinika["ploshchadka"] or ""
                avtor = _avtor_zapisi(zapis)
                osnova = (imya_fajla, pl_klyucha, str(zapis.get("data")), str(zapis.get("zvezd")), avtor, str(zapis.get("tekst")))
                nomera_v_fajle[osnova] = nomera_v_fajle.get(osnova, 0) + 1
                klyuch = klyuch_otzyva(klinika["kod"], zapis.get("data"), zapis.get("zvezd"), zapis.get("tekst"), pl_klyucha,
                                       avtor, nomera_v_fajle[osnova])
                # демо-случаи двух этапов лежат своим файлом свежего сбора клиники с
                # "demo": true - их ключи тоже оставляются (иначе чистка раскладки удаляла бы их при каждом импорте)
                if demo or zapis.get("demo") is True:
                    demo_klyuchi.add(klyuch)
                est = conn.execute(
                    "SELECT o.id AS otzyv_id, COALESCE(r.ne_razobran, 0) AS ne_razobran, r.pererazbor "
                    "FROM otzyvy o LEFT JOIN razbor r ON r.otzyv_id = o.id WHERE o.klyuch = ? AND o.klinika_id = ?",
                    (klyuch, klinika["id"])).fetchone()
                try:
                    if est is None:
                        with conn:   # одна транзакция на запись
                            _dobavit_zapis(conn, klinika, zapis, klyuch, klinika["podklyuchena"] or "",
                                           nazvaniya_tem, shablon_korotkogo, pl_zapisi, imya_fajla)
                        itog["dobavleno"] += 1
                    # запись цепочки в файле - про ПРЕЖНЮЮ версию изменённого отзыва; «ждёт разбора» новой версии (тоже
                    # ne_razobran = 1) ею не заменяется
                    elif est["ne_razobran"] == 1 and not _ne_razobran(zapis) and est["pererazbor"] is None:
                        with conn:
                            _obnovit_ne_razobrannyj(conn, est["otzyv_id"], klinika, zapis, nazvaniya_tem, shablon_korotkogo,
                                                    imya_fajla)
                        itog["obnovleno"] += 1
                    else:
                        itog["propushcheno"] += 1
                except sqlite3.Error:
                    itog["oshibok"] += 1
            # раскладка демо: демо-отзывы, которых больше нет в раскладке клиники, убираются; только когда раскладка
            # задана и файл набора прочитан (без файла ничего не удаляем);
            # если хоть одна демо-строка не прочиталась, набор неполный - не удаляем ничего
            if nomera is not None and _demo_fajl(n.koren) is not None:
                if demo_nepolnyh:
                    itog["primechanie"] = (f"демо-набор прочитан не полностью (испорченных строк: {demo_nepolnyh}) — "
                                           "чистка демо пропущена")
                else:
                    with conn:
                        itog["udaleno_demo"] = ubrat_lishnie_demo(conn, klinika["id"], demo_klyuchi)
            with conn:
                peresschitat_otkrytye(conn, klinika)
                prostavit_kopii(conn, klinika["id"])
                prostavit_hozyaev(conn, klinika["id"])
                prostavit_sut(conn, klinika, n.koren)
                itog["imen"] = avtory.prostavit(conn, klinika["id"], k, n.koren)    # имена авторов
                # исходный текст отзывов из прогонов без поля "tekst_ishodnyj" - из тех же таблиц сбора
                itog["ishodnyj_tekst"] = ishodnyj_tekst.prostavit(conn, klinika["id"], k, n.koren)
            itogi.append(itog)
    POSLEDNIJ_IMPORT = time.monotonic()
    return itogi


MODEL_PROGONOV_KABINETA = "GigaChat-3-Ultra"     # все прежние прогоны цепочки кабинета


def prostavit_model(conn: sqlite3.Connection, model: str) -> int:
    """Модель разбора у строк, где она «неизвестно» (загружены до записи модели при импорте). Известную не трогает.
    Возвращает число строк."""
    return conn.execute("UPDATE razbor SET model = ? WHERE model = ?", (model, baza.NEIZVESTNO)).rowcount


def ubrat_demo(put_bazy=None) -> int:
    """Удаляет все демо-отзывы (otzyvy.demo = 1) со связанными записями; возвращает число удалённых отзывов."""
    with obshchee.soedinenie(put_bazy) as conn:
        baza.sozdat_shemu(conn)
        idy = [r[0] for r in conn.execute("SELECT id FROM otzyvy WHERE demo = 1")]
        udalit_otzyvy(conn, idy)              # только demo = 1; настоящие отзывы и их строки не трогаются
    return len(idy)


def stroka_itoga(i: dict) -> str:
    if i["primechanie"]:
        return f"{i['nazvanie']}: {i['primechanie']}"
    s = (f"{i['nazvanie']}: строк в файле {i['strok']}, добавлено {i['dobavleno']}, обновлено {i['obnovleno']}, "
         f"пропущено (уже есть) {i['propushcheno']}, неполных {i['nepolnyh']}")
    s += f", ошибок {i['oshibok']}" if i["oshibok"] else ""
    return s + (f", убрано демо не из раскладки {i['udaleno_demo']}" if i.get("udaleno_demo") else "")


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    p = argparse.ArgumentParser(description="Импорт разобранных отзывов (jsonl цепочки) в SQLite")
    p.add_argument("--baza", help="путь к базе (по умолчанию KABINET_BAZA или data/kabinet.db)")
    p.add_argument("--kliniki", help="путь к kliniki.json")
    p.add_argument("--podklyuchena", help="дата подключения YYYY-MM-DD для всех клиник базы (демо со сроками)")
    p.add_argument("--ubrat-demo", action="store_true", help="удалить демо-отзывы (пометка demo) и выйти")
    p.add_argument("--prostavit-model", metavar="MODEL", nargs="?", const=MODEL_PROGONOV_KABINETA,
                   help=f"модель разбора у строк с моделью «неизвестно» (по умолчанию {MODEL_PROGONOV_KABINETA}) и выйти")
    a = p.parse_args(argv)
    if a.prostavit_model:
        with obshchee.soedinenie(a.baza) as conn:
            baza.sozdat_shemu(conn)
            print(f"Модель «{a.prostavit_model}» проставлена строкам разбора: {prostavit_model(conn, a.prostavit_model)}")
        return 0
    if a.ubrat_demo:
        print(f"Удалено демо-отзывов: {ubrat_demo(a.baza)}")
        return 0
    for i in importirovat_vse(a.baza, a.kliniki, a.podklyuchena):
        print(stroka_itoga(i))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
