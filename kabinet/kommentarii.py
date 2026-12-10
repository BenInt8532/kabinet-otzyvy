"""Комментарии 2ГИС в ветке отзыва.

На 2ГИС автор может «Добавить комментарий» под ответом клиники; модуль собирает комментарии, новый комментарий
автора -> задача. Яндекс переписки не поддерживает - здесь только 2ГИС.

1. Хранение: таблица kommentarii (kabinet/baza.py), связь с отзывом - по номеру отзыва 2ГИС (otzyvy.nomer_otzyva =
   id_2gis_otzyva сбора); повторная загрузка ничего не дублирует (номер комментария id_kommentariya - UNIQUE).
2. Загрузка: python -m kabinet.kommentarii <файл *-kommentarii.csv> [--baza PATH] [--kliniki код,код]
   Колонки сбора: город;клиника;id_2gis_otzyva;id_kommentariya;otzyv_avtor;otzyv_data;avtor;id_avtora;kto;data;
   data_pravki;oficialnyj;skryt;istochnik;tekst;файл. Комментарий к отзыву, которого нет в базе (номер не найден), не
   грузится - считается.
3. «Автор дописал комментарий»: в ветке после ПОСЛЕДНЕГО ответа клиники (комментарий клиники - официальный ответ или
   дополнительный; ответ на площадке; «Опубликовал» в кабинете) есть комментарий автора отзыва -> zadachi.avtor_dopisal
   = дата этого комментария; закрытая задача снова открыта (новый срок от даты комментария, как «написал снова»,
   журнал от «система»). Порядок в ветке - дата, потом номер комментария (2ГИС выдаёт номера по возрастанию).
   Пометка и открытие - только по комментарию, написанному после подключения клиники (kliniki.podklyuchena): старые
   переписки (до подключения) только хранятся и видны в карточке - как старые отзывы с ответом.
4. Второй этап: на 2ГИС после опубликованного короткого ответа комментарий клиники под ним засчитывается как
   опубликованный полный ответ. После загрузки по отзывам файла - сверка
   otvety_ploshchadki.vernut_bez_polnogo_otveta: «Опубликовал» полный нажат 5+ дней назад, а комментария клиники позже
   короткого в ветке нет - «На площадке ответа нет», задача снова на втором этапе у хозяина задачи (как Яндекс).
   Задача второго этапа, у которой такой комментарий клиники есть, а «Опубликовал» полного не нажат, закрывается
   ответом площадки.
5. Видимый комментарий клиники в ветке (kto «клиника» в сборе) - ответ клиники и без официального ответа: он
   записывается ответом площадки, задача - как при официальном ответе (otvety_ploshchadki.otvet_kommentariem_2gis);
   «На площадке ответа нет» при нём не ставится.
"""
from __future__ import annotations

import argparse
import csv
import sqlite3
import sys
from pathlib import Path

from . import baza, izmeneniya, obshchee, otvety_ploshchadki as op

PLOSHCHADKA = "2ГИС"
KTO_KLINIKA = "клиника"
KTO_AVTOR = "автор отзыва"
METKA = izmeneniya.TEKST_SNOVA         # «Автор дописал комментарий» (= metki.TEKST_DOPISAL)
DEJSTVIE = "avtor_dopisal_kommentarij"
# действие журнала: площадка скрыла комментарий, из-за которого задача была открыта снова, - задача закрыта
DEJSTVIE_SKRYT = "kommentarij_skryt_zadacha_zakryta"
# кто написал - словами карточки (без технических слов)
KTO_SLOVAMI = {KTO_KLINIKA: "Клиника", KTO_AVTOR: "Автор отзыва", "2ГИС": "2ГИС"}


def _chist(t) -> str:
    return " ".join(str(t or "").split())


def _nomer(k) -> int:
    try:
        return int(str(k.get("nomer") or "0"))
    except ValueError:
        return 0


def _poryadok(k) -> tuple:
    return (str(k.get("data") or "")[:10], _nomer(k))


def avtor_dopisal(kommentarii: list[dict], pl_data=None, nash=None) -> str:
    """Дата (ГГГГ-ММ-ДД) последнего комментария автора, написанного ПОСЛЕ последнего ответа клиники, иначе ''.

    kommentarii - комментарии ветки (kto, data, nomer, skryt); pl_data - дата ответа клиники на площадке;
    nash - дата «Опубликовал» в кабинете. Без ответа клиники «дописал» не бывает - это первая реплика."""
    vidimye = [k for k in kommentarii if not k.get("skryt")]
    kliniki = [k for k in vidimye if k.get("kto") == KTO_KLINIKA]
    avtora = [k for k in vidimye if k.get("kto") == KTO_AVTOR]
    if not avtora:
        return ""
    otvety_dnej = [d for d in (op.data_dnya(pl_data), str(nash or "")[:10]) if d]
    posle = []
    for a in avtora:
        po_kommentariyu = any(_poryadok(a) > _poryadok(k) for k in kliniki)
        po_dnyu = any(str(a.get("data") or "")[:10] > d for d in otvety_dnej)
        if po_kommentariyu or po_dnyu:
            posle.append(a)
    if not posle:
        return ""
    poslednij = max(posle, key=_poryadok)
    # ответ клиники позже этого комментария (в ветке или из кабинета) - на него уже ответили
    if any(_poryadok(k) > _poryadok(poslednij) for k in kliniki):
        return ""
    if nash and str(nash)[:10] > str(poslednij.get("data") or "")[:10]:
        return ""
    if nash and str(nash)[:10] == str(poslednij.get("data") or "")[:10] and _zagruzhen_do(poslednij.get("zagruzheno"), nash):
        # «Опубликовал» в тот же день, что комментарий, но ПОСЛЕ того, как комментарий попал в кабинет, - на него
        # уже ответили (дата комментария - только день, по ней порядок не виден); повторная загрузка задачу не открывает
        return ""
    return str(poslednij.get("data") or "")[:10]


def _zagruzhen_do(zagruzheno, nash) -> bool:
    """Комментарий загружен в кабинет не позже момента «Опубликовал» (оба - ISO со временем)."""
    from . import sroki
    a, b = sroki.iz_iso(zagruzheno), sroki.iz_iso(nash)
    return a is not None and b is not None and len(str(nash)) > 10 and a <= b


def vetka(conn: sqlite3.Connection, otzyv_id: int) -> list[dict]:
    """Комментарии отзыва по порядку (для карточки): кто словами, дата, текст. Скрытые площадкой не показываются."""
    rows = conn.execute("SELECT kto, avtor, data, data_pravki, oficialnyj, skryt, tekst, nomer FROM kommentarii "
                        "WHERE otzyv_id = ? ORDER BY substr(COALESCE(data, ''), 1, 10), CAST(nomer AS INTEGER), id",
                        (otzyv_id,)).fetchall()
    return [{"kto": KTO_SLOVAMI.get(r["kto"], "Другой пользователь"), "avtor": r["avtor"] or "",
             "data": obshchee.format_daty(r["data"]), "tekst": r["tekst"] or "",
             "oficialnyj": bool(r["oficialnyj"]), "klinika": r["kto"] == KTO_KLINIKA}
            for r in rows if not r["skryt"]]


def _kommentarii(conn, otzyv_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT kto, data, nomer, skryt, zagruzheno FROM kommentarii WHERE otzyv_id = ?",
                                          (otzyv_id,))]


def _otkryta_kommentariem(conn, otzyv_id: int) -> bool:
    """Последняя смена статуса задачи - открытие загрузкой из-за комментария автора (журнал, DEJSTVIE)."""
    r = conn.execute("SELECT deystvie, stalo FROM zhurnal WHERE otzyv_id = ? AND pole = 'status' ORDER BY kogda DESC, id DESC "
                     "LIMIT 1", (otzyv_id,)).fetchone()
    return r is not None and r[0] == DEJSTVIE and r[1] == "otkryta"


def _uzhe_ne_nuzhen(conn, otzyv_id: int, zakryto, data_kommentariya: str) -> bool:
    """После этого комментария человек уже нажал «Ответ не нужен» (закрыто позже загрузки комментария)."""
    zagruzheno = conn.execute("SELECT MAX(zagruzheno) FROM kommentarii WHERE otzyv_id = ? AND kto = ? "
                              "AND substr(COALESCE(data, ''), 1, 10) = ?", (otzyv_id, KTO_AVTOR, data_kommentariya)).fetchone()[0]
    return bool(zakryto) and (zagruzheno is None or str(zakryto) >= str(zagruzheno))


def primenit(conn: sqlite3.Connection, otzyv_id: int) -> str:
    """Правило п. 3 (см. описание модуля) для одного отзыва. Возвращает 'pereotkryta', 'pometka' (задача и так открыта -
    только пометка), 'staraya' (автор дописал до подключения клиники - переписка только хранится, без пометки),
    'zakryta_skryt' (площадка скрыла комментарий, из-за которого задача была открыта снова, - задача закрыта), 'net'.

    Задачу, открытую снова комментарием, человек может закрыть кнопкой «Закрыть без ответа» - повторная загрузка того
    же комментария её снова не открывает."""
    z = conn.execute("SELECT z.id, z.klinika_id, z.status, z.opublikovano_kogda, z.avtor_dopisal, z.zakryl, z.zakryto, "
                     "       v.pl_data, k.podklyuchena "
                     "FROM zadachi z JOIN kliniki k ON k.id = z.klinika_id LEFT JOIN otvety v ON v.otzyv_id = z.otzyv_id "
                     "WHERE z.otzyv_id = ?", (otzyv_id,)).fetchone()
    if z is None:
        return "net"
    d = avtor_dopisal(_kommentarii(conn, otzyv_id), z["pl_data"], z["opublikovano_kogda"])
    podklyuchena = str(z["podklyuchena"] or "")[:10]
    staraya = bool(d) and bool(podklyuchena) and d < podklyuchena
    ne_nuzhen = (bool(d) and z["status"] == "otvechena" and z["zakryl"] == obshchee.ZAKRYL_NE_NUZHEN
                 and _uzhe_ne_nuzhen(conn, otzyv_id, z["zakryto"], d))
    conn.execute("UPDATE zadachi SET avtor_dopisal = ? WHERE id = ?",
                 (None if staraya or ne_nuzhen else (d or None), z["id"]))
    if not d:
        # комментарий, из-за которого задача открыта снова, площадка скрыла, а человек задачу не закрыл -
        # задача закрывается сама (не ответ кабинета: zakryl «ответ не нужен»), запись в журнал
        if z["avtor_dopisal"] and z["status"] == "otkryta" and _otkryta_kommentariem(conn, otzyv_id):
            from . import zhurnal
            seychas = obshchee.seychas().isoformat(timespec="seconds")
            conn.execute("UPDATE zadachi SET status = 'otvechena', zakryto = ?, zakryl = ? WHERE id = ?",
                         (seychas, obshchee.ZAKRYL_NE_NUZHEN, z["id"]))
            zhurnal.zapisat(conn, otzyv_id, z["klinika_id"], op.ROL_SISTEMY, DEJSTVIE_SKRYT, "status", "otkryta", "otvechena")
            return "zakryta_skryt"
        return "net"
    if staraya or ne_nuzhen:
        return "staraya" if staraya else "net"
    if z["status"] == "otvechena":
        izmeneniya.pereotkryt(conn, otzyv_id, d, "", DEJSTVIE)
        return "pereotkryta"
    return "pometka"


def chitat(put) -> list[dict]:
    csv.field_size_limit(10 ** 9)
    with open(put, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter=";"))


def zagruzit(put_csv, put_bazy=None, kody: set[str] | None = None, sobrano=None) -> dict:
    """Загрузка комментариев одного файла сбора. kody - только эти клиники (код kliniki.kod); None - все наши.
    sobrano - когда собран файл (колонка «собрано» строки главнее): дни сверки второго этапа - от сбора.
    Возвращает {"kliniki": {kod: счётчики}, "ne_nasha_klinika": N, "pereotkryty": [(kod, otzyv_id, дата)]}."""
    stroki = chitat(put_csv)
    itog = {"kliniki": {}, "ne_nasha_klinika": 0, "pereotkryty": []}
    seychas = obshchee.seychas().isoformat(timespec="seconds")
    with obshchee.soedinenie(put_bazy) as conn:
        baza.sozdat_shemu(conn)
        kliniki = conn.execute("SELECT id, kod, nazvanie, gorod FROM kliniki").fetchall()
        zatronuty: dict[int, str] = {}
        po_klinikam: dict[int, tuple[str, set]] = {}
        momenty: dict = {}
        obshchij_moment = op.moment_sbora(sobrano)
        for r in stroki:
            k = op.najti_kliniku(kliniki, r.get("клиника"), r.get("город"))
            if k is None or (kody is not None and k["kod"] not in kody):
                itog["ne_nasha_klinika"] += 1
                continue
            s = itog["kliniki"].setdefault(k["kod"], {"nazvanie": k["nazvanie"], "strok": 0, "zagruzheno": 0, "uzhe_byli": 0,
                                                       "bez_otzyva": 0, "bez_nomera": 0, "pereotkryto": 0, "pometka": 0,
                                                       "obnovleno": 0, "zakryto_kommentariem": 0,
                                                       "staraya": 0, "net_polnogo": 0, "zakryto_polnym": 0,
                                                       "zakryta_skryt": 0})
            s["strok"] += 1
            nomer_otzyva, nomer = _chist(r.get("id_2gis_otzyva")), _chist(r.get("id_kommentariya"))
            if not nomer_otzyva or not nomer:
                s["bez_nomera"] += 1
                continue
            o = conn.execute("SELECT id FROM otzyvy WHERE klinika_id = ? AND ploshchadka = ? AND nomer_otzyva = ?",
                             (k["id"], PLOSHCHADKA, nomer_otzyva)).fetchone()
            if o is None:
                s["bez_otzyva"] += 1
                continue
            tekst, data_pravki = r.get("tekst") or "", _chist(r.get("data_pravki"))[:10]
            skryt = 1 if _chist(r.get("skryt")) == "1" else 0
            cur = conn.execute(
                "INSERT OR IGNORE INTO kommentarii (otzyv_id, klinika_id, ploshchadka, nomer, kto, avtor, data, data_pravki, "
                "oficialnyj, skryt, tekst, zagruzheno) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (o["id"], k["id"], PLOSHCHADKA, nomer, _chist(r.get("kto")) or "другой", r.get("avtor") or "",
                 _chist(r.get("data"))[:10], data_pravki,
                 1 if _chist(r.get("oficialnyj")) == "1" else 0, skryt, tekst, seychas))
            if cur.rowcount:
                s["zagruzheno"] += 1
            else:
                s["uzhe_byli"] += 1
                # комментарий, изменённый или скрытый площадкой после прошлой загрузки, обновляется - текст, дата
                # правки, признак «скрыт» (скрытый не показывается и метку не держит); время первой загрузки
                # (zagruzheno) не меняется
                cur = conn.execute("UPDATE kommentarii SET tekst = ?, data_pravki = ?, skryt = ? WHERE nomer = ? "
                                   "AND otzyv_id = ? AND (COALESCE(tekst, '') <> ? OR COALESCE(data_pravki, '') <> ? "
                                   "OR skryt <> ?)", (tekst, data_pravki, skryt, nomer, o["id"], tekst, data_pravki, skryt))
                s["obnovleno"] += cur.rowcount
            zatronuty[o["id"]] = k["kod"]
            moment = op.moment_sbora(r.get("собрано")) or obshchij_moment
            if moment is not None:
                momenty[o["id"]] = min(moment, momenty.get(o["id"], moment))
            po_klinikam.setdefault(k["id"], (k["kod"], set()))[1].add(o["id"])
        for oid, kod in sorted(zatronuty.items()):
            # комментарий клиники без официального ответа - ответ клиники (задача закрывается тем же путём)
            if op.SCHETCHIK_ZADACHI.get(op.otvet_kommentariem_2gis(conn, oid)) == "zakryto":
                itog["kliniki"][kod]["zakryto_kommentariem"] += 1
            chto = primenit(conn, oid)
            if chto == "pereotkryta":
                itog["kliniki"][kod]["pereotkryto"] += 1
                d = conn.execute("SELECT avtor_dopisal FROM zadachi WHERE otzyv_id = ?", (oid,)).fetchone()[0]
                itog["pereotkryty"].append((kod, oid, d))
            elif chto in ("pometka", "staraya", "zakryta_skryt"):
                itog["kliniki"][kod][chto] += 1
        for klinika_id, (kod, oids) in sorted(po_klinikam.items()):
            itog["kliniki"][kod]["zakryto_polnym"] += op.zakryt_polnym_kommentariem_2gis(conn, klinika_id, oids)
            itog["kliniki"][kod]["net_polnogo"] += op.vernut_bez_polnogo_otveta(conn, klinika_id, oids, PLOSHCHADKA,
                                                                                po_kommentariyam=True, momenty=momenty)
    return itog


def stroki_itoga(itog: dict) -> list[str]:
    stroki = [f"{s['nazvanie']}: строк {s['strok']}, загружено {s['zagruzheno']}, уже были {s['uzhe_byli']} "
              f"(из них изменены или скрыты площадкой - обновлены {s.get('obnovleno', 0)}), "
              f"отзыва нет в базе {s['bez_otzyva']}, без номера {s['bez_nomera']}; «{METKA}»: задач открыто снова "
              f"{s['pereotkryto']}, пометка (задача и так открыта) {s['pometka']}; автор дописал до подключения клиники (только "
              f"хранится) {s['staraya']}; полного ответа на площадке нет (снова второй этап) {s.get('net_polnogo', 0)}; "
              f"второй этап закрыт комментарием клиники (полный ответ на площадке) {s.get('zakryto_polnym', 0)}; "
              f"задач закрыто ответом клиники комментарием без официального ответа {s.get('zakryto_kommentariem', 0)}; "
              f"комментарий автора скрыт площадкой - задача закрыта (В25) {s.get('zakryta_skryt', 0)}"
              for s in itog["kliniki"].values()]
    if itog["ne_nasha_klinika"]:
        stroki.append(f"Строк не по выбранным клиникам: {itog['ne_nasha_klinika']}")
    for kod, oid, d in itog["pereotkryty"]:
        stroki.append(f"  открыта снова: {kod} отзыв {oid}, комментарий автора {d}")
    return stroki


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    a = argparse.ArgumentParser(description="Загрузка комментариев 2ГИС (*-kommentarii.csv) в базу кабинета")
    a.add_argument("csv")
    a.add_argument("--baza", help="путь к базе (по умолчанию KABINET_BAZA или data/kabinet.db)")
    a.add_argument("--kliniki", help="коды клиник через запятую (по умолчанию все наши)")
    a.add_argument("--sobrano", help="когда собран файл (ГГГГ-ММ-ДД или ГГГГ-ММ-ДДTЧЧ:ММ): дни сверки с площадкой - от сбора")
    ar = a.parse_args(argv)
    kody = {k.strip() for k in ar.kliniki.split(",") if k.strip()} if ar.kliniki else None
    itog = zagruzit(Path(ar.csv), ar.baza, kody, ar.sobrano)
    print("\n".join(stroki_itoga(itog)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
