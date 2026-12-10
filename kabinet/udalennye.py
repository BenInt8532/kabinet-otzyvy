"""«Отзыв удалён» по постоянному номеру отзыва площадки.

Удалённые отзывы ищутся по номеру отзыва площадки (2ГИС - id_2gis, Яндекс - id_отзыва / reviewId), а не по ключу
дата + звёзды + текст. Пометка ставится только по ПОЛНОМУ сбору (полный сбор - раз в неделю).

Запуск: python -m kabinet.udalennye <таблица> --log <лог сбора> --ploshchadka 2ГИС|Яндекс [--baza PATH]
таблица - таблица нового сборщика с перехватом (CSV «;», UTF-8 с BOM): 2ГИС - kabinet/sbor/sbor_2gis_perehvat.py
(<префикс>.csv: колонки id_2gis, id_avtora, podtverzhden, data_pravki, data_sozdaniya), Яндекс -
kabinet/sbor/sbor_yandex_perehvat.py (otzyvy.csv или NNN-yandex-otzyvy.csv: колонки id_отзыва, avtor_id);
лог - вывод того же сбора со строкой «счётчик / собрано» по каждому файлу страницы (2ГИС - строки разбора
«004-2gis 006 Test Clinic: счётчик …; собрано …», Яндекс - log-ГГГГММДД-ЧЧММ.txt, строки «OK 001-yandex …: счётчик …»).

По каждой клинике (клиника и город строки -> клиника базы, как у загрузки ответов):
1. номер отзыва и номер автора - отзывам базы этой площадки, у которых номера ещё нет: та же дата и звёзды, самый
похожий
   текст (как имена авторов, kabinet/avtory.py); 2ГИС - и по дате создания (дата на странице - дата правки); номер,
   который уже стоит у другого отзыва, не ставится; номер автора другой - номер отзыва не ставится;
2. правка того же отзыва: номер тот же, площадка пометила отзыв изменённым и сменились дата или звёзды - «было -> стало»
   (izmeneniya.primenit_izmenenie, как у загрузки ответов); совпали дата и звёзды - не правка (текст в базе обезличен
   цепочкой и с текстом площадки дословно не совпадает);
3. отзыв вернулся: пометка «Отзыв удалён» стоит, а номер снова в сборе - пометка снимается (журнал от «система»).
   Ответа клиники под ним нет (ни в строке сбора, ни ответа площадки в базе - загрузка ответов идёт раньше)
   и задача закрыта - задача снова открыта (журнал от «система»); ответ клиники есть - задача остаётся закрытой;
4. удалён: сбор клиники ПОЛНЫЙ (polnota_iz_loga: счётчик на странице = собрано, у всех собранных есть номер, строк
   в таблице столько же, сколько собрано), номер был в базе, а в сборе его нет - otvety_ploshchadki.pomechit_udalennym
   (пометка «Отзыв удалён», сам отзыв из базы не стирается). Сбор неполный - пометка не ставится. Отзыв БЕЗ номера
   (старые записи) не помечается никогда: по ключу удалённые больше не ищутся (их только считает загрузка ответов).
   2ГИС: отзыв в разделе «Неподтверждённые» (podtverzhden = нет) - в сборе, не удалён.
5. неподтверждённые отзывы грузятся с пометкой: 2ГИС - otzyvy.nepodtverzhden = 1 у отзыва, который сбор видел
   в разделе «Неподтверждённые» (podtverzhden = нет), 0 - в подтверждённых; отзыв без номера не меняется.
"""
from __future__ import annotations

import argparse
import csv
import re
import sqlite3
import sys
from pathlib import Path

from . import avtory, baza, izmeneniya, obshchee, otvety_ploshchadki as op, zhurnal

PLOSHCHADKI = ("2ГИС", "Яндекс")
KOLONKI_NOMERA = ("id_2gis", "id_отзыва")
KOLONKI_AVTORA = ("avtor_id", "id_avtora")
DEJSTVIE_VERNULSYA = "otzyv_snova_na_ploshchadke"
DEJSTVIE_VERNULSYA_ZADACHA = "otzyv_vernulsya_zadacha_otkryta"


def _otkryt_vernuvshijsya(conn: sqlite3.Connection, otzyv_id: int, klinika_id: int, r: dict) -> bool:
    """Отзыв с пометкой «Отзыв удалён» снова на площадке. Ответа клиники под ним нет (строка сбора без
    ответа и otvety.pl_tekst пуст) - закрытая задача снова открыта тому же хозяину (komu не меняется, срок прежний),
    запись в журнал; есть ответ - не трогаем. Задача, закрытая удалением, получает тот статус, что был до закрытия
    (открыта / передана управляющему / короткий опубликован - из журнала, op.do_udaleniya); закрытая иначе - «открыта»,
    как раньше. Возвращает True, если задача открыта."""
    if _chist(r.get("ответ")) or op.data_dnya(r.get("дата_ответа")):
        return False
    z = conn.execute("SELECT z.id, z.status, v.pl_tekst FROM zadachi z LEFT JOIN otvety v ON v.otzyv_id = z.otzyv_id "
                     "WHERE z.otzyv_id = ?", (otzyv_id,)).fetchone()
    if z is None or z["status"] != "otvechena" or _chist(z["pl_tekst"]):
        return False
    bylo = op.do_udaleniya(conn, otzyv_id) or {"status": "otkryta", "opublikovano_kogda": None}
    conn.execute("UPDATE zadachi SET status = ?, opublikovano_kogda = ?, zakryto = NULL, zakryl = NULL WHERE id = ?",
                 (bylo["status"], bylo["opublikovano_kogda"], z["id"]))
    zhurnal.zapisat(conn, otzyv_id, klinika_id, op.ROL_SISTEMY, DEJSTVIE_VERNULSYA_ZADACHA, "status", "otvechena",
                    bylo["status"])
    return True

# Яндекс (sbor_yandex_perehvat.py): «OK 001-yandex 010 Test Clinic: счётчик 46 (в данных 46), собрано 46,
# с номером отзыва 46, …»; начало строки - «OK» или «НЕ ПОЛНО» (оценка сборщика, мы считаем сами)
RE_YANDEX = re.compile(r"^(?:OK|НЕ ПОЛНО)\s+(?P<fajl>\d+-yandex)\s+(?P<klinika>.+?):\s+счётчик\s+(?P<schetchik>\d+|\?)"
                       r"\s+\(в данных[^)]*\),\s+собрано\s+(?P<sobrano>\d+),\s+с номером отзыва\s+(?P<s_nomerom>\d+)")
# 2ГИС (sbor_2gis_perehvat.py, разбор): «004-2gis 006 Test Clinic: счётчик 214, сервер total_count(rated=true) 214,
# rated=false 7, в html total/totalForRequest 221/214; собрано 221 (основной раздел 214, неподтверждённых 7,
# раздел ? 0), с номером 221, …»
RE_2GIS = re.compile(r"^(?P<fajl>\d+-2gis)\s+(?P<klinika>.+?):\s+счётчик\s+(?P<schetchik>\S+?),.*?"
                     r"rated=false\s+(?P<rated_false>\S+?),\s+в html total/totalForRequest\s+(?P<html_total>\S+?)/"
                     r"(?P<html_tfr>\S+?);\s+собрано\s+(?P<sobrano>\d+)\s+\(основной раздел\s+(?P<osn>\d+),\s+"
                     r"неподтверждённых\s+(?P<nep>\d+),\s+раздел \?\s+(?P<bez_razdela>\d+)\),\s+с номером\s+(?P<s_nomerom>\d+)")


def _chislo(s) -> int | None:
    s = str(s or "").strip()
    return int(s) if s.isdigit() else None


def _chist(t) -> str:
    return re.sub(r"\s+", " ", str(t or "")).strip()


def polnota_iz_loga(tekst: str) -> dict[str, dict]:
    """{файл страницы («004-2gis», «001-yandex»): {"schetchik", "sobrano", "polnyj", "prichina"}} по строкам лога сбора.

    Полный сбор - счётчик на странице = собрано:
    - Яндекс: счётчик - число, собрано = счётчик, у всех собранных есть номер отзыва;
    - 2ГИС: счётчик страницы считает только основной раздел, неподтверждённые - отдельно, поэтому: основной раздел =
      счётчик, неподтверждённых собрано столько, сколько их на площадке (rated=false сервера, иначе html total -
      totalForRequest; неизвестно - сбор неполный), отзывов без раздела нет, у всех собранных есть номер.
    Строка файла встречается несколько раз - берётся последняя."""
    itog: dict[str, dict] = {}
    for stroka in str(tekst or "").splitlines():
        stroka = stroka.strip()
        m = RE_YANDEX.match(stroka)
        if m:
            sch, sob, snom = _chislo(m["schetchik"]), int(m["sobrano"]), int(m["s_nomerom"])
            if sch is None:
                prichina = "счётчик неизвестен"
            elif sch != sob:
                prichina = f"счётчик {sch} ≠ собрано {sob}"
            elif snom != sob:
                prichina = f"с номером {snom} из {sob}"
            else:
                prichina = ""
            itog[m["fajl"]] = {"klinika": m["klinika"], "schetchik": sch, "sobrano": sob, "polnyj": not prichina,
                               "prichina": prichina}
            continue
        m = RE_2GIS.match(stroka)
        if m:
            sch, sob, osn, nep = _chislo(m["schetchik"]), int(m["sobrano"]), int(m["osn"]), int(m["nep"])
            nep_na_ploshchadke = _chislo(m["rated_false"])
            if nep_na_ploshchadke is None and _chislo(m["html_total"]) is not None and _chislo(m["html_tfr"]) is not None:
                nep_na_ploshchadke = _chislo(m["html_total"]) - _chislo(m["html_tfr"])
            if sch is None:
                prichina = "счётчик неизвестен"
            elif osn != sch:
                prichina = f"счётчик {sch} ≠ собрано в основном разделе {osn}"
            elif nep_na_ploshchadke is None:
                prichina = "число неподтверждённых на площадке неизвестно"
            elif nep != nep_na_ploshchadke:
                prichina = f"неподтверждённых на площадке {nep_na_ploshchadke} ≠ собрано {nep}"
            elif int(m["bez_razdela"]):
                prichina = f"без раздела {m['bez_razdela']}"
            elif int(m["s_nomerom"]) != sob:
                prichina = f"с номером {m['s_nomerom']} из {sob}"
            else:
                prichina = ""
            itog[m["fajl"]] = {"klinika": m["klinika"], "schetchik": sch, "sobrano": sob, "polnyj": not prichina,
                               "prichina": prichina}
    return itog


def chitat_tablicu(put) -> list[dict]:
    csv.field_size_limit(10 ** 9)
    with open(put, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter=";"))


def _pervoe(r: dict, kolonki) -> str:
    for k in kolonki:
        z = _chist(r.get(k))
        if z:
            return z
    return ""


def _izmenen(r: dict) -> str:
    """Дата правки отзыва по строке сбора (пусто - площадка отзыв изменённым не пометила)."""
    pravka = op.data_dnya(r.get("data_pravki"))
    if pravka:
        return pravka
    flag = _chist(r.get("изменён")).casefold()
    if flag in ("1", "да", "true"):
        return op.data_dnya(r.get("дата"))
    return op.data_dnya(flag)                     # колонка может хранить саму дату


def _zvezd(r: dict):
    s = _chist(r.get("звёзд"))
    return int(s) if s.isdigit() else None


def _tekst(r: dict) -> str:
    return str(r.get("tekst") if r.get("tekst") is not None else r.get("текст") or "")


def prostavit_nomera(conn: sqlite3.Connection, klinika_id: int, ploshchadka: str, stroki: list[dict]) -> int:
    """Шаг 1: номер отзыва (и номер автора, если его нет) - отзывам базы без номера. Возвращает число проставленных."""
    v_baze = {str(r[0]) for r in conn.execute(
        "SELECT nomer_otzyva FROM otzyvy WHERE klinika_id = ? AND ploshchadka = ? AND COALESCE(nomer_otzyva, '') <> ''",
        (klinika_id, ploshchadka))}
    n = 0
    for pole_daty in ("дата", "data_sozdaniya"):          # 2ГИС: на странице дата правки, создание - отдельной колонкой
        istochnik = [{"nomer": _pervoe(r, KOLONKI_NOMERA), "avtor_id": _pervoe(r, KOLONKI_AVTORA),
                      "data": op.data_dnya(r.get(pole_daty)), "zvezd": _chist(r.get("звёзд")), "tekst": _tekst(r)}
                     for r in stroki]
        istochnik = [s for s in istochnik if s["nomer"] and s["data"] and s["nomer"] not in v_baze]
        svoi = [dict(zip(("id", "data", "zvezd", "tekst", "avtor_id"), tuple(r))) for r in conn.execute(
            "SELECT id, data, zvezd, tekst, avtor_id FROM otzyvy WHERE klinika_id = ? AND ploshchadka = ? AND demo = 0 "
            "AND COALESCE(nomer_otzyva, '') = ''", (klinika_id, ploshchadka))]
        if not istochnik or not svoi:
            continue
        po_id = {o["id"]: o for o in svoi}
        for oid, i in avtory.pary(svoi, istochnik).items():
            s, o = istochnik[i], po_id[oid]
            if s["nomer"] in v_baze:
                continue
            if s["avtor_id"] and _chist(o["avtor_id"]) and s["avtor_id"] != _chist(o["avtor_id"]):
                continue                                   # автор другой - не тот отзыв
            conn.execute("UPDATE otzyvy SET nomer_otzyva = ?, avtor_id = COALESCE(NULLIF(avtor_id, ''), NULLIF(?, '')) "
                         "WHERE id = ? AND klinika_id = ?", (s["nomer"], s["avtor_id"], oid, klinika_id))
            v_baze.add(s["nomer"])
            n += 1
    return n


KOLONKA_NOMERA = {"2ГИС": "id_2gis", "Яндекс": "id_отзыва"}
SUFFIKS_FAJLA = {"2ГИС": "-2gis", "Яндекс": "-yandex"}


class ChuzhayaPloshchadka(ValueError):
    """Таблица или лог не той площадки, что указана: база не меняется."""


def proverit_ploshchadku(stroki: list[dict], polnota: dict, ploshchadka: str) -> None:
    """Защита: площадка сверяется по самой таблице и логу - колонка номера (id_2gis / id_отзыва)
    и окончание колонки «файл» (-2gis / -yandex), файлы строк лога. Не совпало - ChuzhayaPloshchadka до записи в базу
    (иначе таблица Яндекса с --ploshchadka 2ГИС пометила бы удалёнными все отзывы 2ГИС с номером)."""
    chuzhaya = next(p for p in PLOSHCHADKI if p != ploshchadka)
    kolonki = set(stroki[0]) if stroki else set()
    oshibki = []
    if not stroki:
        oshibki.append("таблица пуста")
    if KOLONKA_NOMERA[ploshchadka] not in kolonki:
        oshibki.append(f"в таблице нет колонки {KOLONKA_NOMERA[ploshchadka]}")
    if KOLONKA_NOMERA[chuzhaya] in kolonki:
        oshibki.append(f"в таблице колонка {KOLONKA_NOMERA[chuzhaya]} ({chuzhaya})")
    ne_te = sorted({_chist(r.get("файл")) for r in stroki
                    if not _chist(r.get("файл")).endswith(SUFFIKS_FAJLA[ploshchadka])})
    if ne_te:
        oshibki.append(f"файлы строк не {SUFFIKS_FAJLA[ploshchadka]}: {', '.join(ne_te[:5])}")
    ne_te_log = sorted(f for f in polnota if not f.endswith(SUFFIKS_FAJLA[ploshchadka]))
    if ne_te_log:
        oshibki.append(f"в логе строки не {SUFFIKS_FAJLA[ploshchadka]}: {', '.join(ne_te_log[:5])}")
    if oshibki:
        raise ChuzhayaPloshchadka(f"площадка {ploshchadka} не совпадает с таблицей/логом: {'; '.join(oshibki)}")


def zagruzit(put_tablicy, put_loga, ploshchadka: str, put_bazy=None) -> dict:
    """Шаги 1-4 по таблице и логу сбора одной площадки. Возвращает {"kliniki": {kod: счётчики}, "ne_nasha_klinika": N,
    "bez_nomera_v_sbore": N, "polnota": {...}}."""
    if ploshchadka not in PLOSHCHADKI:
        raise ValueError(f"площадка: {ploshchadka}")
    polnota = polnota_iz_loga(Path(put_loga).read_text(encoding="utf-8", errors="replace"))
    stroki = chitat_tablicu(put_tablicy)
    proverit_ploshchadku(stroki, polnota, ploshchadka)          # до соединения с базой: отказ без изменений
    itog ={"kliniki": {}, "ne_nasha_klinika": 0, "bez_nomera_v_sbore": 0, "polnota": polnota}
    with obshchee.soedinenie(put_bazy) as conn:
        baza.sozdat_shemu(conn)
        kliniki = conn.execute("SELECT id, kod, nazvanie, gorod FROM kliniki").fetchall()
        po_klinike: dict[int, list[dict]] = {}
        for r in stroki:
            k = op.najti_kliniku(kliniki, r.get("клиника"), r.get("город"))
            if k is None:
                itog["ne_nasha_klinika"] += 1
                continue
            po_klinike.setdefault(k["id"], []).append(r)
        for k in kliniki:
            svoi = po_klinike.get(k["id"])
            if not svoi:
                continue
            s = itog["kliniki"][k["kod"]] = {
                "nazvanie": k["nazvanie"], "strok": len(svoi), "polnyj": False, "prichina": "", "nomerov_prostavleno": 0,
                "izmeneno": 0, "vernulos": 0, "otkryto_vernulos": 0, "udaleno": 0, "net_v_sbore": 0, "bez_nomera_v_baze": 0, "nepodtverzhdennyh": 0}
            bez_nomera = sum(1 for r in svoi if not _pervoe(r, KOLONKI_NOMERA))
            itog["bez_nomera_v_sbore"] += bez_nomera
            s["nomerov_prostavleno"] = prostavit_nomera(conn, k["id"], ploshchadka, svoi)
            v_sbore = {_pervoe(r, KOLONKI_NOMERA): r for r in svoi if _pervoe(r, KOLONKI_NOMERA)}
            otzyvy = conn.execute(
                "SELECT o.id, o.nomer_otzyva, substr(o.data, 1, 10) AS den, o.zvezd, v.udalen_kogda FROM otzyvy o "
                "LEFT JOIN otvety v ON v.otzyv_id = o.id WHERE o.klinika_id = ? AND o.ploshchadka = ? AND o.demo = 0",
                (k["id"], ploshchadka)).fetchall()
            s["bez_nomera_v_baze"] = sum(1 for o in otzyvy if not _chist(o["nomer_otzyva"]))
            # шаги 2-3: номер в сборе
            for o in otzyvy:
                r = v_sbore.get(_chist(o["nomer_otzyva"]))
                if r is None:
                    continue
                if ploshchadka == "2ГИС" and _chist(r.get("podtverzhden")):
                    nepodtv = 1 if _chist(r.get("podtverzhden")).casefold() == "нет" else 0     # шаг 5: пометка неподтверждённых
                    conn.execute("UPDATE otzyvy SET nepodtverzhden = ? WHERE id = ?", (nepodtv, o["id"]))
                    s["nepodtverzhdennyh"] += nepodtv
                if o["udalen_kogda"]:
                    conn.execute("UPDATE otvety SET udalen_kogda = NULL WHERE otzyv_id = ?", (o["id"],))
                    zhurnal.zapisat(conn, o["id"], k["id"], op.ROL_SISTEMY, DEJSTVIE_VERNULSYA, "udalen_kogda",
                                    o["udalen_kogda"], None)
                    s["vernulos"] += 1
                    s["otkryto_vernulos"] += _otkryt_vernuvshijsya(conn, o["id"], k["id"], r)
                izmenen, zvezd = _izmenen(r), _zvezd(r)
                if izmenen and (op.data_dnya(r.get("дата")) != o["den"] or (zvezd is not None and zvezd != o["zvezd"])):
                    chto = izmeneniya.primenit_izmenenie(conn, o["id"], zvezd, _tekst(r), izmenen, "nomer",
                                                         op.data_dnya(r.get("дата_ответа")))
                    s["izmeneno"] += chto != "net"
            # шаг 4: удалённые - только по полному сбору клиники
            fajly = sorted({_chist(r.get("файл")) for r in svoi})
            prichiny = []
            for f in fajly:
                p = polnota.get(f)
                strok_fajla = len({_pervoe(r, KOLONKI_NOMERA) for r in svoi if _chist(r.get("файл")) == f})
                if p is None:
                    prichiny.append(f"{f or 'без файла'}: в логе строки «счётчик / собрано» нет")
                elif not p["polnyj"]:
                    prichiny.append(f"{f}: {p['prichina']}")
                elif strok_fajla != p["sobrano"] or bez_nomera:
                    prichiny.append(f"{f}: в таблице отзывов с номером {strok_fajla}, в логе собрано {p['sobrano']}")
            s["prichina"] = "; ".join(prichiny)
            s["polnyj"] = not prichiny
            net = [o["id"] for o in otzyvy if _chist(o["nomer_otzyva"]) and _chist(o["nomer_otzyva"]) not in v_sbore
                   and not o["udalen_kogda"]]
            s["net_v_sbore"] = len(net)
            if s["polnyj"]:
                s["udaleno"] = sum(op.pomechit_udalennym(conn, k["id"], oid) for oid in net)
    return itog


def stroki_itoga(itog: dict) -> list[str]:
    stroki = []
    for k in itog["kliniki"].values():
        stroki.append(
            f"{k['nazvanie']}: строк {k['strok']}, сбор {'полный' if k['polnyj'] else 'НЕПОЛНЫЙ (' + k['prichina'] + ')'}; "
            f"номеров проставлено {k['nomerov_prostavleno']}, правок (тот же номер) {k['izmeneno']}, "
            f"вернулись на площадку {k['vernulos']} (задач открыто снова - ответа клиники нет {k['otkryto_vernulos']}); номер в базе есть, в сборе нет {k['net_v_sbore']}, "
            f"помечено «Отзыв удалён» {k['udaleno']}; отзывов без номера в базе {k['bez_nomera_v_baze']} (не проверяются); "
            f"неподтверждённых на 2ГИС {k['nepodtverzhdennyh']}")
    if itog["ne_nasha_klinika"]:
        stroki.append(f"Строк не по нашим клиникам: {itog['ne_nasha_klinika']}")
    if itog["bez_nomera_v_sbore"]:
        stroki.append(f"Строк сбора без номера отзыва: {itog['bez_nomera_v_sbore']}")
    return stroki


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    p = argparse.ArgumentParser(description="«Отзыв удалён» по номеру отзыва площадки (только по полному сбору)")
    p.add_argument("tablica", help="таблица нового сборщика (2ГИС - <префикс>.csv, Яндекс - otzyvy.csv)")
    p.add_argument("--log", required=True, help="лог того же сбора со строками «счётчик / собрано»")
    p.add_argument("--ploshchadka", required=True, choices=PLOSHCHADKI)
    p.add_argument("--baza", help="путь к базе (по умолчанию KABINET_BAZA или data/kabinet.db)")
    a = p.parse_args(argv)
    try:
        itog = zagruzit(a.tablica, a.log, a.ploshchadka, a.baza)
    except ChuzhayaPloshchadka as e:
        print(f"ОТКАЗ, база не менялась: {e}")
        return 2
    for s in stroki_itoga(itog):
        print(s)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
