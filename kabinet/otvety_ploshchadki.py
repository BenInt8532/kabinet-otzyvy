"""Ответы клиник, уже опубликованные на площадке (2ГИС и Яндекс), в кабинете «Отзывы».

Если ответ уже стоит на площадке, отзыв в кабинете - отвеченный: задача закрывается; если пациент написал снова - задача
открывается. Ответы Яндекса грузятся тем же путём, что 2ГИС (таблица ответов сборщика, --ploshchadka Яндекс).

Запуск: python -m kabinet.otvety_ploshchadki zagruzit <csv> [--ploshchadka 2ГИС|Яндекс] [--baza PATH] CSV - таблица
сбора ответов (nashi-zapisi.csv, разделитель «;»): город, клиника, дата, звёзд, текст, ответ, ответ_полный, дата_ответа,
есть_ответ; необязательные колонки «изменён_дата» (дата, когда пациент изменил отзыв) и «avtor_id» (номер автора
площадки).

Что делает загрузка (повторный запуск ничего не плодит):
1. Сопоставляет запись с отзывом в базе: клиника (название и город) + дата отзыва + звёзды + начало текста
   (нормализованное).
2. Пишет ответ площадки в otvety.pl_* (текст как есть, дата, «обрезан площадкой»); ответ администратора не трогает.
3. Задача отзыва: открытая или переданная управляющему - закрывается ответом клиники на площадке (status otvechena,
   zakryl «ploshchadka», дата публикации и закрытия = дата ответа площадки), что бы с ней ни делали люди в кабинете;
   задача второго этапа (короткий опубликован) - только полным ответом. Если пациент написал снова после ответа -
   остаётся/снова становится открытой (запись в журнал).
"""
from __future__ import annotations

import argparse
import csv
import re
import sqlite3
import sys
from pathlib import Path

from . import baza, izmeneniya, obshchee, zhurnal

PLOSHCHADKA_CSV = "2ГИС"               # площадка таблицы ответов по умолчанию (zagruzit(..., ploshchadka=...))
PLOSHCHADKI = ("2ГИС", "Яндекс")
ZAKRYL = "ploshchadka"                 # zadachi.zakryl у задач, закрытых ответом, который уже стоит на площадке
DLINA_NACHALA = 60                     # сколько знаков нормализованного текста сравниваем
OBREZAN_ZNAK = "…"
ROL_SISTEMY = "система"                # журнал: изменение сделала загрузка, а не человек
DEJSTVIE_PISAL_SNOVA = "pisal_snova_posle_otveta"


def normalizovat(tekst) -> str:
    """Нижний регистр, «ё» = «е», всё кроме букв и цифр - пробел, пробелы схлопнуты."""
    t = str(tekst or "").casefold().replace("ё", "е")
    return re.sub(r"[\W_]+", " ", t).strip()


def _imya_kliniki(nazvanie) -> str:
    """Название клиники в таблице сбора может начинаться с номера («156 Test Clinic»)."""
    return normalizovat(re.sub(r"^\s*\d+\s+", "", str(nazvanie or "")))


def sovpadaet_klinika(imya_csv, gorod_csv, nazvanie_bazy, gorod_bazy) -> bool:
    a, b = _imya_kliniki(imya_csv), _imya_kliniki(nazvanie_bazy)
    if not a or not b or normalizovat(gorod_csv) != normalizovat(gorod_bazy):
        return False
    return a == b or a.startswith(b + " ") or b.startswith(a + " ")


def najti_kliniku(kliniki, imya_csv, gorod_csv):
    """Клиника базы для строки сбора: сначала точное совпадение названия и города; совпадение по началу названия («Test
    Clinic» и «Test Clinic, ул. Лесная») - только если такая клиника одна."""
    tochnye = [k for k in kliniki if normalizovat(gorod_csv) == normalizovat(k["gorod"])
               and _imya_kliniki(imya_csv) and _imya_kliniki(imya_csv) == _imya_kliniki(k["nazvanie"])]
    if tochnye:
        return tochnye[0]
    po_nachalu = [k for k in kliniki if sovpadaet_klinika(imya_csv, gorod_csv, k["nazvanie"], k["gorod"])]
    return po_nachalu[0] if len(po_nachalu) == 1 else None


def tekst_sovpadaet(a, b) -> bool:
    """Начала нормализованных текстов совпадают (короткий текст - целиком)."""
    na, nb = normalizovat(a)[:DLINA_NACHALA], normalizovat(b)[:DLINA_NACHALA]
    n = min(len(na), len(nb))
    return na[:n] == nb[:n] and (n > 0 or na == nb)


def data_dnya(znachenie) -> str:
    """ГГГГ-ММ-ДД из даты или даты со временем; не разобрать - пусто."""
    s = str(znachenie or "").strip()[:10]
    return s if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s) else ""


def kogda_otveta(pl_data: str) -> str:
    """Момент закрытия по дате ответа площадки: время площадка не даёт, берём конец дня (консервативно для «в срок»)."""
    return f"{pl_data}T23:59:59"


def pisal_snova(data_otzyva, pl_data, pl_izmenen=None) -> str:
    """Дата, когда пациент написал снова ПОСЛЕ ответа клиники на площадке (пусто - не писал).

    Признаки (дата строго позже даты ответа): отзыв изменён позже ответа (pl_izmenen, если площадка дала дату) или дата
    отзыва в данных площадки позже даты ответа (2ГИС ставит отзыву дату последней правки; ответ «раньше» отзыва возможен
    только после правки). Пометка «изменён» без даты признаком не считается: не ясно, до ответа или после.
    """
    otvet = data_dnya(pl_data)
    if not otvet:
        return ""
    izmenen = data_dnya(pl_izmenen)
    if izmenen > otvet:
        return izmenen
    den = data_dnya(data_otzyva)
    return den if den > otvet else ""


# задачу, которую управляющий открыл снова («Открыть снова»), загрузка
# ответов площадки закрывает ТОЛЬКО новым ответом - текст отличается от висевшего на площадке в момент «Открыть снова»;
# прежний ответ задачу не закрывает: она висит, пока управляющий (или администратор) не нажмёт «Опубликовал» / «Закрыть
# без ответа». Висевший текст - строка журнала (deystvie «otkryl_snova», поле PL_TEKST_PRI_OTKRYTII, stalo - текст;
# схема базы не меняется)
PL_TEKST_PRI_OTKRYTII = "pl_tekst_pri_otkrytii"


def derzhat_otkrytoj(conn: sqlite3.Connection, otzyv_id: int, pl_tekst) -> bool:
    """True - задача открыта управляющим снова, а на площадке тот же ответ, что висел при «Открыть снова» (не закрывать).
    Учитывается последнее «Открыть снова», если после него задачу ещё никто не закрывал (status -> otvechena в журнале)."""
    otkr = conn.execute("SELECT kogda, id, stalo FROM zhurnal WHERE otzyv_id = ? AND deystvie = 'otkryl_snova' AND pole = ? "
                        "ORDER BY id DESC LIMIT 1", (otzyv_id, PL_TEKST_PRI_OTKRYTII)).fetchone()
    if otkr is None:
        return False
    zakryvali = conn.execute("SELECT 1 FROM zhurnal WHERE otzyv_id = ? AND id > ? AND pole = 'status' AND stalo = 'otvechena' "
                             "LIMIT 1", (otzyv_id, otkr["id"])).fetchone()
    if zakryvali:
        return False
    return tot_zhe_otvet(otkr["stalo"], pl_tekst)


def tot_zhe_otvet(byl, est) -> bool:
    """Тот же текст ответа: совпадает без учёта регистра, знаков и пробелов, или один обрезан площадкой («…») и является
    началом другого. Дописанный или другой текст - новый ответ. Пустой прежний - любой ответ новый."""
    a, b = str(byl or ""), str(est or "")
    na, nb = normalizovat(a.rstrip().rstrip(OBREZAN_ZNAK)), normalizovat(b.rstrip().rstrip(OBREZAN_ZNAK))
    if not na or not nb:
        return False
    if na == nb:
        return True
    return (a.rstrip().endswith(OBREZAN_ZNAK) and nb.startswith(na)) or (b.rstrip().endswith(OBREZAN_ZNAK) and na.startswith(nb))


def primenit_k_zadache(conn: sqlite3.Connection, otzyv_id: int) -> str:
    """Задача отзыва по ответу площадки (otvety.pl_*). Возвращает, что сделано: 'zakryta', 'ostavlena_otkrytoj_pisal_snova',
    'pereotkryta', 'obnovlena_data', 'nichego'."""
    z = conn.execute(
        "SELECT z.id, z.klinika_id, z.status, z.zakryl, z.zakryto, z.opublikovano_kogda, z.korotkij_opublikovan_kogda, "
        "       z.peredal, z.obratilsya, z.itog_kod, z.itog_obrashcheniya, o.data, o.zvezd, o.tekst, v.tekst_admin, "
        "       v.pl_data, v.pl_izmenen, v.bylo_zvezd, v.bylo_tekst, z.staryj, v.pl_tekst, v.otpravlen_korotkij, o.ploshchadka "
        "FROM zadachi z JOIN otzyvy o ON o.id = z.otzyv_id LEFT JOIN otvety v ON v.otzyv_id = z.otzyv_id "
        "WHERE z.otzyv_id = ?", (otzyv_id,)).fetchone()
    if z is None or not data_dnya(z["pl_data"]):
        return "nichego"
    snova = pisal_snova(z["data"], z["pl_data"], z["pl_izmenen"])
    kogda = kogda_otveta(data_dnya(z["pl_data"]))
    if z["status"] == "otvechena" and snova and snova > izmeneniya.moment_otveta(z):
        # пациент написал снова позже последнего ответа (на площадке или в кабинете): задача открывается с новым сроком
        # от даты изменения, а не от даты отзыва
        vid = izmeneniya.vid_izmeneniya(z["bylo_zvezd"], z["zvezd"], z["bylo_tekst"], z["tekst"])
        izmeneniya.pereotkryt(conn, otzyv_id, snova, vid, DEJSTVIE_PISAL_SNOVA)
        return "pereotkryta"
    if z["status"] == "otvechena" and z["zakryl"] == ZAKRYL:
        if z["opublikovano_kogda"] != kogda:
            conn.execute("UPDATE zadachi SET opublikovano_kogda = ?, zakryto = ? WHERE id = ?", (kogda, kogda, z["id"]))
            return "obnovlena_data"
        return "nichego"
    # появился ответ клиники - задача закрывается, и новая, и старая; наша правка текста закрытию не мешает (она
    # хранится и видна как «Вариант ответа модуля»). Прочие действия людей (передача, «Обратился», заметки) закрытию
    # тоже не мешают (ниже).
    # Второй этап (короткий опубликован), на площадке полный ответ (Яндекс - текст ответа изменён после короткого),
    # «Опубликовал» полного не нажат: задача закрывается ответом площадки. Без снимка короткого сравнивать не с чем - не
    # закрываем (2ГИС - при загрузке комментариев, zakryt_polnym_kommentariem_2gis).
    # На 2ГИС полным ответом так же засчитывается изменённый текст ОФИЦИАЛЬНОГО ответа (не комментария, записанного
    # ответом клиники)
    if (z["status"] == "korotkij_opublikovan" and (z["otpravlen_korotkij"] or "").strip()
            and ((z["ploshchadka"] in PLOSHCHADKI_SVERKI_POLNOGO
                  and tekst_izmenen_posle_korotkogo(z["pl_tekst"], z["otpravlen_korotkij"]))
                 or (z["ploshchadka"] == "2ГИС" and oficialnyj_izmenen_2gis(conn, otzyv_id, z["otpravlen_korotkij"])))):
        _zakryt_ploshchadkoj(conn, z["id"], kogda)
        return "zakryta"
    # исключения «работали люди / передана» нет - ответ клиники на площадке всегда закрывает задачу (открытую и
    # переданную управляющему); у задачи второго этапа закрывает только полный ответ (условие выше), короткий - нет
    if z["status"] not in ("otkryta", "peredana"):
        return "nichego"
    if snova:
        return "ostavlena_otkrytoj_pisal_snova"
    if derzhat_otkrytoj(conn, otzyv_id, z["pl_tekst"]):
        return "nichego"            # открыта управляющим снова, на площадке прежний ответ - не закрываем
    _zakryt_ploshchadkoj(conn, z["id"], kogda)
    return "zakryta"


def _zakryt_ploshchadkoj(conn: sqlite3.Connection, zadacha_id: int, kogda: str) -> None:
    """Задача закрыта площадкой: status otvechena, zakryl «ploshchadka», дата публикации и закрытия = kogda."""
    conn.execute("UPDATE zadachi SET status = 'otvechena', opublikovano_kogda = ?, zakryto = ?, zakryl = ? WHERE id = ?",
                 (kogda, kogda, ZAKRYL, zadacha_id))


# через сколько дней после «Опубликовал» ответа из кабинета на площадке ещё нет -
# «На площадке ответа нет», задача возвращается. Яндекс модерирует ответ «в среднем три дня», справка 2ГИС срока
# модерации не называет, поэтому 5 дней на обеих площадках (оценка, не замерено); действует для всех сверок: обычный
# ответ, короткий, полный
DNEJ_DO_OTVETA_NA_PLOSHCHADKE = {"2ГИС": 5, "Яндекс": 5}
ZAKRYLI_V_KABINETE = ("администратор", "управляющий")       # zadachi.zakryl, когда «Опубликовал» нажал человек
PRICHINA_ZAMENEN, PRICHINA_SNYAT = "zamenen", "snyat"
# Яндекс: «Если автор отзыва отредактирует… сервис удалит официальный ответ» (справка Яндекса) - ответ, пропавший у
# отзыва Яндекса, снят площадкой после правки отзыва; задача снова открыта, кто бы ни отвечал
PRICHINA_SNYAT_POSLE_PRAVKI = "snyat_posle_pravki"
PLOSHCHADKA_UDALYAET_OTVET_PRI_PRAVKE = ("Яндекс",)


def v_istoriyu(conn: sqlite3.Connection, otzyv_id: int, prichina: str) -> None:
    """Текущий ответ клиники на площадке (otvety.pl_*) - в историю до замены или снятия; нет ответа - ничего."""
    conn.execute("INSERT INTO otvety_pl_istoriya (otzyv_id, pl_tekst, pl_data, pl_ploshchadka, prichina, kogda) "
                 "SELECT otzyv_id, pl_tekst, pl_data, pl_ploshchadka, ?, ? FROM otvety "
                 "WHERE otzyv_id = ? AND pl_tekst IS NOT NULL",
                 (prichina, obshchee.seychas().isoformat(timespec="seconds"), otzyv_id))


def moment_sbora(znachenie):
    """Когда собрана строка (колонка «собрано» или --sobrano: дата или дата со временем) -> datetime по Алматы; пусто
    или не разобрать - None (тогда дни считаются от загрузки, как раньше)."""
    from . import sroki
    s = str(znachenie or "").strip()
    return sroki.iz_iso(s) if s else None


def _dni_proshli(seychas, momenty, oid, kogda, dnej) -> bool:
    """С «Опубликовал» (kogda) до сбора прошло не меньше dnej дней. Сбор - момент сбора строки отзыва (momenty), без него -
    момент загрузки (seychas). Файл, собранный раньше, чем нажато «Опубликовал», ответа видеть не мог - не считается."""
    if kogda is None:
        return False
    sbor = (momenty or {}).get(oid) or seychas
    return (sbor - kogda).days >= dnej


def vernut_bez_otveta_na_ploshchadke(conn: sqlite3.Connection, klinika_id: int, otzyv_ids, ploshchadka: str,
                                     momenty: dict | None = None) -> int:
    """Отзывы, которые сбор видел БЕЗ ответа клиники, а в кабинете «Опубликовал» нажат не меньше
    DNEJ_DO_OTVETA_NA_PLOSHCHADKE дней назад, - «На площадке ответа нет»: задача снова открыта у ХОЗЯИНА задачи (поле
    komu не меняется: остаётся у тех, кому была изначально, кто бы ни нажал «Опубликовал»), журнал от «система». Так же
    проверяется и КОРОТКИЙ ответ (первый этап) - нет его на площадке
    через те же дни после «Опубликовал короткий ответ», задача снова открыта на первом этапе. Возвращает число
    возвращённых."""
    from . import sroki
    dnej = DNEJ_DO_OTVETA_NA_PLOSHCHADKE.get(ploshchadka)
    if dnej is None or not otzyv_ids:
        return 0
    seychas = obshchee.seychas()
    n = 0
    for oid in sorted(otzyv_ids):
        z = conn.execute("SELECT z.id, z.status, z.zakryl, z.opublikovano_kogda, z.korotkij_opublikovan_kogda, v.pl_tekst "
                         "FROM zadachi z LEFT JOIN otvety v ON v.otzyv_id = z.otzyv_id "
                         "WHERE z.otzyv_id = ? AND z.klinika_id = ?", (oid, klinika_id)).fetchone()
        if z is None or z["pl_tekst"] or (ploshchadka == "2ГИС" and kommentarij_kliniki_viden(conn, oid)):
            continue                                    # ответ клиники комментарием в ветке - ответ есть
        if z["status"] == "korotkij_opublikovan":
            if not _dni_proshli(seychas, momenty, oid, sroki.iz_iso(z["korotkij_opublikovan_kogda"]), dnej):
                continue
            cur = conn.execute("UPDATE zadachi SET status = 'otkryta', korotkij_opublikovan_kogda = NULL, "
                               "net_na_ploshchadke = ? WHERE id = ? AND status = 'korotkij_opublikovan'",
                               (seychas.date().isoformat(), z["id"]))
            if cur.rowcount == 1:
                zhurnal.zapisat(conn, oid, klinika_id, ROL_SISTEMY, "net_otveta_na_ploshchadke", "status",
                                "korotkij_opublikovan", "otkryta")
                n += 1
            continue
        if z["status"] != "otvechena" or z["zakryl"] not in ZAKRYLI_V_KABINETE:
            continue
        if not _dni_proshli(seychas, momenty, oid, sroki.iz_iso(z["opublikovano_kogda"]), dnej):
            continue
        # закрытая двухэтапная задача (короткий был опубликован) - ответа на
        # площадке нет совсем - возвращается на ВТОРОЙ этап (полный ответ, срок полного прежний), не на первый
        stalo = "korotkij_opublikovan" if z["korotkij_opublikovan_kogda"] else "otkryta"
        cur = conn.execute("UPDATE zadachi SET status = ?, opublikovano_kogda = NULL, zakryto = NULL, zakryl = NULL, "
                           "net_na_ploshchadke = ? WHERE id = ? AND status = 'otvechena'",
                           (stalo, seychas.date().isoformat(), z["id"]))
        if cur.rowcount == 1:
            zhurnal.zapisat(conn, oid, klinika_id, ROL_SISTEMY, "net_otveta_na_ploshchadke", "status", "otvechena", stalo)
            n += 1
    return n


# полный ответ после короткого - на площадке проверять, появилось ли
# НОВОЕ, а не «есть ли ответ». Яндекс: один ответ на отзыв, полный - правка короткого (изменился текст ответа) -
# сверяется при загрузке ответов. 2ГИС: полный - комментарий клиники в ветке под своим ответом (он засчитывается как
# опубликованный полный ответ); файл ответов 2ГИС комментариев не видит,
# поэтому второй этап на 2ГИС сверяется при загрузке комментариев (kabinet/kommentarii.py), а не здесь
PLOSHCHADKI_SVERKI_POLNOGO = ("Яндекс",)
KTO_KLINIKA_2GIS = "клиника"        # kommentarii.kto - как в сборе 2ГИС


def _den(znachenie) -> str:
    return str(znachenie or "")[:10]


def polnyj_kommentariem_2gis(conn: sqlite3.Connection, otzyv_id: int, pl_data=None, korotkij_kogda=None) -> bool:
    """2ГИС: в ветке отзыва есть комментарий клиники ПОЗЖЕ короткого ответа - он засчитывается как опубликованный полный
    ответ. Короткий ответ - официальный комментарий клиники (oficialnyj = 1); порядок в ветке - дата, потом номер
    комментария (2ГИС выдаёт номера по возрастанию). Если официального ответа в сборе комментариев нет - «позже» значит
    не раньше дня короткого ответа на площадке (pl_data), а без него - дня «Опубликовал короткий» в кабинете
    (korotkij_kogda). Скрытые площадкой комментарии не считаются."""
    rows = [dict(r) for r in conn.execute("SELECT data, nomer, oficialnyj, tekst FROM kommentarii WHERE otzyv_id = ? "
                                          "AND kto = ? AND skryt = 0", (otzyv_id, KTO_KLINIKA_2GIS))]

    def poryadok(k) -> tuple:
        try:
            n = int(str(k.get("nomer") or "0"))
        except ValueError:
            n = 0
        return (_den(k.get("data")), n)

    oficialnye = [k for k in rows if k["oficialnyj"]]
    dop = [k for k in rows if not k["oficialnyj"]]
    if oficialnye:
        korotkij = max(oficialnye, key=poryadok)
        return any(poryadok(k) > poryadok(korotkij) for k in dop)
    den = data_dnya(pl_data) or _den(korotkij_kogda)
    # ответ клиники мог быть записан из самого комментария (официального ответа нет) - этот комментарий и есть короткий
    # ответ, полным он себя не засчитывает
    pl = conn.execute("SELECT pl_tekst FROM otvety WHERE otzyv_id = ?", (otzyv_id,)).fetchone()
    korotkij_tekst = normalizovat(pl[0]) if pl and pl[0] else ""
    return bool(den) and any(_den(k.get("data")) >= den and normalizovat(k.get("tekst")) != korotkij_tekst for k in dop)


def kommentarij_kliniki_viden(conn: sqlite3.Connection, otzyv_id: int) -> bool:
    """В ветке 2ГИС есть видимый комментарий клиники (kto «клиника» в сборе комментариев)."""
    return conn.execute("SELECT 1 FROM kommentarii WHERE otzyv_id = ? AND kto = ? AND skryt = 0 LIMIT 1",
                        (otzyv_id, KTO_KLINIKA_2GIS)).fetchone() is not None


def otvet_kommentariem_2gis(conn: sqlite3.Connection, otzyv_id: int) -> str:
    """Видимый комментарий клиники в ветке 2ГИС считается ответом клиники, и когда официального ответа нет. Ответа
    клиники в базе нет (otvety.pl_tekst пуст) - записывается первый видимый комментарий клиники (текст, дата, площадка
    2ГИС), дальше задача - тем же путём, что при официальном ответе (primenit_k_zadache). Возвращает итог
    primenit_k_zadache или 'nichego'."""
    v = conn.execute("SELECT v.pl_tekst FROM otvety v JOIN otzyvy o ON o.id = v.otzyv_id WHERE v.otzyv_id = ? "
                     "AND o.ploshchadka = '2ГИС'", (otzyv_id,)).fetchone()
    if v is None or v["pl_tekst"]:
        return "nichego"
    k = conn.execute("SELECT tekst, data FROM kommentarii WHERE otzyv_id = ? AND kto = ? AND skryt = 0 "
                     "AND COALESCE(data, '') <> '' ORDER BY substr(data, 1, 10), CAST(nomer AS INTEGER), id LIMIT 1",
                     (otzyv_id, KTO_KLINIKA_2GIS)).fetchone()
    if k is None or not data_dnya(k["data"]):
        return "nichego"
    conn.execute("UPDATE otvety SET pl_tekst = ?, pl_data = ?, pl_obrezan = 0, pl_ploshchadka = '2ГИС' WHERE otzyv_id = ?",
                 (k["tekst"] or "", data_dnya(k["data"]), otzyv_id))
    return primenit_k_zadache(conn, otzyv_id)


def _korotkij_viden_2gis(conn: sqlite3.Connection, otzyv_id: int, pl_tekst) -> bool:
    """Короткий ответ на 2ГИС виден: ответ клиники в файле ответов или официальный комментарий клиники в ветке."""
    return bool(pl_tekst) or conn.execute(
        "SELECT 1 FROM kommentarii WHERE otzyv_id = ? AND kto = ? AND oficialnyj = 1 AND skryt = 0 LIMIT 1",
        (otzyv_id, KTO_KLINIKA_2GIS)).fetchone() is not None


def oficialnyj_tekst_2gis(conn: sqlite3.Connection, otzyv_id: int) -> str:
    """Текст официального ответа клиники на 2ГИС: последний видимый официальный комментарий ветки, иначе ответ из файла
    ответов (otvety.pl_tekst), если он не записан из обычного комментария клиники. Нет - пусто."""
    k = conn.execute("SELECT tekst FROM kommentarii WHERE otzyv_id = ? AND kto = ? AND oficialnyj = 1 AND skryt = 0 "
                     "ORDER BY substr(COALESCE(data, ''), 1, 10) DESC, CAST(nomer AS INTEGER) DESC, id DESC LIMIT 1",
                     (otzyv_id, KTO_KLINIKA_2GIS)).fetchone()
    if k is not None:
        return k["tekst"] or ""
    v = conn.execute("SELECT pl_tekst FROM otvety WHERE otzyv_id = ?", (otzyv_id,)).fetchone()
    pl = (v["pl_tekst"] if v else "") or ""
    iz_kommentariya = pl and any(normalizovat(r[0]) == normalizovat(pl) for r in conn.execute(
        "SELECT tekst FROM kommentarii WHERE otzyv_id = ? AND kto = ? AND oficialnyj = 0", (otzyv_id, KTO_KLINIKA_2GIS)))
    return "" if iz_kommentariya else pl


def oficialnyj_izmenen_2gis(conn: sqlite3.Connection, otzyv_id: int, korotkij) -> bool:
    """Официальный ответ 2ГИС изменён после короткого (дописан или заменён - как tekst_izmenen_posle_korotkogo для
    Яндекса). Короткого в кабинете нет - сравнивать не с чем: не изменён."""
    if not str(korotkij or "").strip():
        return False
    return tekst_izmenen_posle_korotkogo(oficialnyj_tekst_2gis(conn, otzyv_id), korotkij)


def zakryt_polnym_kommentariem_2gis(conn: sqlite3.Connection, klinika_id: int, otzyv_ids) -> int:
    """Полный ответ есть - задача закрывается; комментарий клиники под коротким ответом = опубликованный полный ответ.
    Задача второго этапа (korotkij_opublikovan) 2ГИС, у которой короткий виден и в
    ветке есть видимый комментарий клиники позже него, закрывается ответом площадки (как _zakryt_ploshchadkoj; дата -
    день последнего такого комментария). Комментарий клиники без официального ответа сюда не относится (короткий должен
    быть виден; этот случай не решён). Возвращает число закрытых задач."""
    n = 0
    for oid in sorted(otzyv_ids):
        z = conn.execute("SELECT z.id, z.status, z.korotkij_opublikovan_kogda, v.pl_tekst, v.pl_data, v.otpravlen_korotkij "
                         "FROM zadachi z JOIN otzyvy o ON o.id = z.otzyv_id LEFT JOIN otvety v ON v.otzyv_id = z.otzyv_id "
                         "WHERE z.otzyv_id = ? AND z.klinika_id = ? AND o.ploshchadka = '2ГИС'", (oid, klinika_id)).fetchone()
        if z is None or z["status"] != "korotkij_opublikovan" or not _korotkij_viden_2gis(conn, oid, z["pl_tekst"]):
            continue
        if polnyj_kommentariem_2gis(conn, oid, z["pl_data"], z["korotkij_opublikovan_kogda"]):
            den = conn.execute("SELECT MAX(substr(data, 1, 10)) FROM kommentarii WHERE otzyv_id = ? AND kto = ? "
                               "AND oficialnyj = 0 AND skryt = 0", (oid, KTO_KLINIKA_2GIS)).fetchone()[0]
        elif oficialnyj_izmenen_2gis(conn, oid, z["otpravlen_korotkij"]):
            # официальный ответ отредактирован - день правки официального комментария, иначе день ответа на площадке
            den = conn.execute("SELECT MAX(COALESCE(NULLIF(substr(data_pravki, 1, 10), ''), substr(data, 1, 10))) "
                               "FROM kommentarii WHERE otzyv_id = ? AND kto = ? AND oficialnyj = 1 AND skryt = 0",
                               (oid, KTO_KLINIKA_2GIS)).fetchone()[0] or z["pl_data"]
        else:
            continue
        _zakryt_ploshchadkoj(conn, z["id"], kogda_otveta(data_dnya(den) or obshchee.seychas().date().isoformat()))
        n += 1
    return n


def vernut_bez_polnogo_otveta(conn: sqlite3.Connection, klinika_id: int, otzyv_ids, ploshchadka: str,
                              po_kommentariyam: bool = False, momenty: dict | None = None) -> int:
    """Задачи с двумя этапами (короткий опубликован, потом «Опубликовал» полный), у которых сбор видит ответ клиники, но
    полного ответа на площадке нет через DNEJ_DO_OTVETA_NA_PLOSHCHADKE дней, - «На площадке ответа нет»: задача снова на
    втором этапе (korotkij_opublikovan) у хозяина задачи. Возвращает число возвращённых задач. Яндекс (загрузка
    ответов): полный есть, если текст ответа сменился после «Опубликовал» полного. 2ГИС (только po_kommentariyam=True -
    загрузка комментариев, otzyv_ids - отзывы из файла комментариев): полный есть, если в ветке комментарий клиники
    позже короткого (polnyj_kommentariem_2gis)."""
    from . import sroki
    dnej = DNEJ_DO_OTVETA_NA_PLOSHCHADKE.get(ploshchadka)
    if dnej is None or not otzyv_ids:
        return 0
    dvagis = ploshchadka == "2ГИС"
    if dvagis != po_kommentariyam or (not dvagis and ploshchadka not in PLOSHCHADKI_SVERKI_POLNOGO):
        return 0
    seychas = obshchee.seychas()
    n = 0
    for oid in sorted(otzyv_ids):
        z = conn.execute("SELECT z.id, z.status, z.zakryl, z.opublikovano_kogda, z.korotkij_opublikovan_kogda, "
                         "v.pl_tekst, v.pl_data, v.otpravlen_korotkij FROM zadachi z "
                         "JOIN otzyvy o ON o.id = z.otzyv_id LEFT JOIN otvety v ON v.otzyv_id = z.otzyv_id "
                         "WHERE z.otzyv_id = ? AND z.klinika_id = ? AND o.ploshchadka = ?",
                         (oid, klinika_id, ploshchadka)).fetchone()
        if (z is None or z["status"] != "otvechena" or z["zakryl"] not in ZAKRYLI_V_KABINETE
                or not z["korotkij_opublikovan_kogda"]):
            continue
        if not _dni_proshli(seychas, momenty, oid, sroki.iz_iso(z["opublikovano_kogda"]), dnej):
            continue
        if dvagis:
            if not _korotkij_viden_2gis(conn, oid, z["pl_tekst"]):
                continue                                # короткого на площадке не видно - это сверка первого этапа
            if polnyj_kommentariem_2gis(conn, oid, z["pl_data"], z["korotkij_opublikovan_kogda"]):
                continue                                # комментарий клиники позже короткого - полный ответ на площадке есть
            if oficialnyj_izmenen_2gis(conn, oid, z["otpravlen_korotkij"]):
                continue                                # официальный ответ изменён после короткого - полный есть
        else:
            if not z["pl_tekst"]:
                continue
            zamenen_posle = conn.execute("SELECT 1 FROM otvety_pl_istoriya WHERE otzyv_id = ? AND prichina = ? AND kogda >= ? "
                                         "LIMIT 1", (oid, PRICHINA_ZAMENEN, z["opublikovano_kogda"])).fetchone()
            if zamenen_posle or tekst_izmenen_posle_korotkogo(z["pl_tekst"], z["otpravlen_korotkij"]):
                continue                                # текст ответа сменился - полный ответ на площадке есть
        cur = conn.execute("UPDATE zadachi SET status = 'korotkij_opublikovan', opublikovano_kogda = NULL, zakryto = NULL, "
                           "zakryl = NULL, net_na_ploshchadke = ? WHERE id = ? AND status = 'otvechena'",
                           (seychas.date().isoformat(), z["id"]))
        if cur.rowcount == 1:
            zhurnal.zapisat(conn, oid, klinika_id, ROL_SISTEMY, "net_polnogo_otveta_na_ploshchadke", "status", "otvechena",
                            "korotkij_opublikovan")
            n += 1
    return n


def tekst_izmenen_posle_korotkogo(pl_tekst, korotkij) -> bool:
    """Яндекс: ответ на площадке изменён по сравнению с коротким (полный ответ есть). Полный ответ можно дописать под
    коротким или заменить короткий целиком - засчитываются оба: текст ответа другой (замена) или короткий + дописанное
    (дописка). Тот же короткий или его обрезанное площадкой начало («…») - не изменён. Короткого в кабинете нет -
    сравнивать не с чем: как раньше (otvet_svyazan с пустым - «не связан») - изменён."""
    np_, nk = (normalizovat(str(x or "").rstrip().rstrip(OBREZAN_ZNAK)) for x in (pl_tekst, korotkij))
    if not np_:
        return False
    return not nk.startswith(np_)


def otvet_svyazan(a, b) -> bool:
    """Два текста - один ответ: один из них (без «…» на конце) является началом другого (обрезанный и полный)."""
    na, nb = (normalizovat(str(x or "").rstrip().rstrip(OBREZAN_ZNAK)) for x in (a, b))
    return bool(na) and bool(nb) and (na.startswith(nb) or nb.startswith(na))


def nayti_udalennye(conn: sqlite3.Connection, klinika_id: int, vstrecheno: set, daty: list, sopostavleny=(),
                    avtory_bez_pary=(), ploshchadka: str = PLOSHCHADKA_CSV) -> list[int]:
    """Отзывы площадки ploshchadka клиники, которых нет в сборе: даты внутри сбора, ключа (клиника, дата, звёзды) среди
    строк сбора нет, ещё не помечены. Ключ без текста - чтобы отзыв с другим написанием текста не считался удалённым. Не
    удалённые: отзывы, с которыми сопоставлена строка сбора (sopostavleny: в том числе изменённая версия с новой датой),
    и отзывы авторов, чья изменённая версия в сборе есть, но связать её не удалось (avtory_bez_pary)."""
    daty = [d for d in daty if d]
    if not daty:
        return []
    ot, do = min(daty), max(daty)
    return [r["id"] for r in conn.execute(
        "SELECT o.id, substr(o.data, 1, 10) AS den, o.zvezd, o.avtor FROM otzyvy o JOIN otvety v ON v.otzyv_id = o.id "
        "WHERE o.klinika_id = ? AND o.demo = 0 AND o.ploshchadka = ? AND v.udalen_kogda IS NULL "
        "AND substr(o.data, 1, 10) BETWEEN ? AND ?", (klinika_id, ploshchadka, ot, do))
        if (klinika_id, r["den"], r["zvezd"]) not in vstrecheno and r["id"] not in sopostavleny
        and not (normalizovat(r["avtor"]) and normalizovat(r["avtor"]) in avtory_bez_pary)]


DEJSTVIE_UDALEN_ZAKRYTA = "otzyv_udalen_zadacha_zakryta"     # прежние status / opublikovano_kogda - в журнале


def pomechit_udalennym(conn: sqlite3.Connection, klinika_id: int, otzyv_id: int) -> int:
    """Отзыв удалён с площадки: метка «Отзыв удалён», незакрытая задача закрывается (otvechena, zakryl «ploshchadka»).

    Отзыва нет в полном сборе - сразу «Отзыв удалён», задача закрывается. Закрывается
    в любом незакрытом статусе (открыта, передана управляющему, короткий опубликован) и при работе людей. Прежние status
    и opublikovano_kogda пишутся в журнал (DEJSTVIE_UDALEN_ZAKRYTA):
    если отзыв вернётся, задача откроется с тем же статусом (udalennye._otkryt_vernuvshijsya). Хозяин (komu), сроки,
    заметки и журнал не меняются. Возвращает 1."""
    sejchas = obshchee.seychas().isoformat(timespec="seconds")
    conn.execute("UPDATE otvety SET udalen_kogda = ? WHERE otzyv_id = ?", (sejchas, otzyv_id))
    z = conn.execute("SELECT id, status, opublikovano_kogda FROM zadachi WHERE otzyv_id = ?", (otzyv_id,)).fetchone()
    if z is not None and z["status"] != "otvechena":
        zhurnal.zapisat(conn, otzyv_id, klinika_id, ROL_SISTEMY, DEJSTVIE_UDALEN_ZAKRYTA, "opublikovano_kogda",
                        z["opublikovano_kogda"], sejchas)
        zhurnal.zapisat(conn, otzyv_id, klinika_id, ROL_SISTEMY, DEJSTVIE_UDALEN_ZAKRYTA, "status", z["status"], "otvechena")
        _zakryt_ploshchadkoj(conn, z["id"], sejchas)
    zhurnal.zapisat(conn, otzyv_id, klinika_id, ROL_SISTEMY, "otzyv_udalen_s_ploshchadki", "udalen_kogda", None, sejchas)
    return 1


def do_udaleniya(conn: sqlite3.Connection, otzyv_id: int) -> dict | None:
    """Задача закрыта удалением отзыва и после этого её статус не менялся - прежние status и opublikovano_kogda (из
    журнала DEJSTVIE_UDALEN_ZAKRYTA); иначе None."""
    posl = conn.execute("SELECT id, deystvie, bylo FROM zhurnal WHERE otzyv_id = ? AND pole = 'status' "
                        "ORDER BY kogda DESC, id DESC LIMIT 1", (otzyv_id,)).fetchone()
    if posl is None or posl["deystvie"] != DEJSTVIE_UDALEN_ZAKRYTA or not posl["bylo"]:
        return None
    opub = conn.execute("SELECT bylo FROM zhurnal WHERE otzyv_id = ? AND deystvie = ? AND pole = 'opublikovano_kogda' "
                        "AND id < ? ORDER BY id DESC LIMIT 1", (otzyv_id, DEJSTVIE_UDALEN_ZAKRYTA, posl["id"])).fetchone()
    return {"status": posl["bylo"], "opublikovano_kogda": opub["bylo"] if opub else None}


def _vernut_otkrytoj(conn: sqlite3.Connection, otzyv_id: int, deystvie: str, posle_pravki: bool = False) -> bool:
    """Ответ площадки снят: стираем otvety.pl_*; задача, закрытая этим ответом (zakryl «ploshchadka»), снова открыта
    (журнал от «система»). Задачи, закрытые людьми, не трогает. Возвращает True, если задача открыта снова."""
    z = conn.execute("SELECT z.id, z.klinika_id, z.status, z.zakryl, v.udalen_kogda FROM zadachi z "
                     "LEFT JOIN otvety v ON v.otzyv_id = z.otzyv_id WHERE z.otzyv_id = ?", (otzyv_id,)).fetchone()
    # прежний ответ не стирается бесследно - в историю («снят с площадки <дата>»)
    v_istoriyu(conn, otzyv_id, PRICHINA_SNYAT_POSLE_PRAVKI if posle_pravki
               else PRICHINA_SNYAT if deystvie == "otvet_udalen_s_ploshchadki" else deystvie)
    conn.execute("UPDATE otvety SET pl_tekst = NULL, pl_data = NULL, pl_obrezan = 0, pl_ploshchadka = NULL WHERE otzyv_id = ?",
                 (otzyv_id,))
    zakryli = (ZAKRYL, *ZAKRYLI_V_KABINETE) if posle_pravki else (ZAKRYL,)    # Яндекс: и ответ из кабинета снят
    if z is None or z["status"] != "otvechena" or z["zakryl"] not in zakryli or z["udalen_kogda"]:
        return False
    zhurnal.zapisat(conn, otzyv_id, z["klinika_id"], ROL_SISTEMY, deystvie, "status", "otvechena", "otkryta")
    conn.execute("UPDATE zadachi SET status = 'otkryta', opublikovano_kogda = NULL, zakryto = NULL, zakryl = NULL "
                 "WHERE id = ? AND klinika_id = ?", (z["id"], z["klinika_id"]))
    return True


def ispravit_chuzhuyu_ploshchadku(conn: sqlite3.Connection) -> int:
    """Данные прежних загрузок: ответ другой площадки, пристёгнутый к отзыву (ответ 2ГИС у отзыва Яндекса с тем же
    текстом), снимается, задача, закрытая им, снова открыта. Площадка ответа - otvety.pl_ploshchadka; у старых загрузок
    она пустая, тогда ответы шли только с 2ГИС. Повторный запуск ничего не меняет. Возвращает число отзывов."""
    idy = [r[0] for r in conn.execute("SELECT o.id FROM otzyvy o JOIN otvety v ON v.otzyv_id = o.id "
                                      "WHERE v.pl_data IS NOT NULL AND o.ploshchadka <> COALESCE(v.pl_ploshchadka, ?)",
                                      ("2ГИС",))]
    for oid in idy:
        _vernut_otkrytoj(conn, oid, "otvet_drugoj_ploshchadki_snyat")
    return len(idy)


def snyat_otvet_ploshchadki(conn: sqlite3.Connection, otzyv_id: int, ploshchadka: str = PLOSHCHADKA_CSV) -> bool:
    """В полном сборе у отзыва больше нет ответа клиники - ответ удалён. Ответа в базе не было - ничего. Яндекс удаляет
    ответ, когда автор правит отзыв: «снят площадкой после правки отзыва», задача снова открыта и тогда, когда отвечали
    из кабинета."""
    if conn.execute("SELECT pl_data FROM otvety WHERE otzyv_id = ?", (otzyv_id,)).fetchone()[0] is None:
        return False
    if ploshchadka in PLOSHCHADKA_UDALYAET_OTVET_PRI_PRAVKE:
        _vernut_otkrytoj(conn, otzyv_id, "otvet_snyat_posle_pravki_otzyva", posle_pravki=True)
    else:
        _vernut_otkrytoj(conn, otzyv_id, "otvet_udalen_s_ploshchadki")
    return True


def zhivye_v_sbore(kliniki, kandidaty: dict, zapisi: list[dict]) -> set[int]:
    """id отзывов базы, которые стоят в сборе своей строкой (та же клиника, день, звёзды и начало текста). Такой отзыв
    жив на площадке и прежней версией изменённой записи того же автора быть не может."""
    zhivye: set[int] = set()
    for zapis in zapisi:
        klinika = najti_kliniku(kliniki, zapis.get("клиника"), zapis.get("город"))
        if klinika is None:
            continue
        zvezd_s = str(zapis.get("звёзд") or "").strip()
        klyuch = (klinika["id"], data_dnya(zapis.get("дата")), int(zvezd_s) if zvezd_s.isdigit() else None)
        zhivye.update(c["id"] for c in kandidaty.get(klyuch, []) if tekst_sovpadaet(c["tekst"], zapis.get("текст")))
    return zhivye


def _stroki_csv(put_csv: Path):
    csv.field_size_limit(10 ** 9)
    with open(put_csv, encoding="utf-8-sig", newline="") as f:
        yield from csv.DictReader(f, delimiter=";")


def _tekst_otveta(zapis: dict) -> tuple[str, int]:
    """(текст ответа как есть, обрезан ли площадкой): есть полный текст - он; иначе видимая часть, и если она кончается
    на «…», пометка «обрезан»."""
    polnyj = (zapis.get("ответ_полный") or "").strip()
    vidimyj = (zapis.get("ответ") or "").strip()
    if polnyj:
        return polnyj, 0
    return vidimyj, 1 if vidimyj.endswith(OBREZAN_ZNAK) else 0


# итог primenit_k_zadache -> счётчик клиники в итоге загрузки ('nichego' не считается)
SCHETCHIK_ZADACHI = {
    "zakryta": "zakryto",
    "pereotkryta": "pereotkryto",
    "ostavlena_otkrytoj_pisal_snova": "otkryto_pisal_snova",
    "obnovlena_data": "obnovleno_data",
}


def zagruzit(put_csv, put_bazy=None, sbor_polnyj: bool = False, ploshchadka: str = PLOSHCHADKA_CSV, sobrano=None) -> dict:
    """Загружает ответы площадки ploshchadka («2ГИС» или «Яндекс») из csv в базу. Возвращает {"kliniki": {kod:
    счётчики}, "nesopostavleno": [...], ...}.

    sbor_polnyj=True - оператор ручается, что в csv ВСЕ отзывы клиник с площадки (сбор полный): ответы клиники, которых
    в сборе больше нет, снимаются. Отзывы базы, которых нет в сборе по ключу (дата + звёзды), только считаются
    (udaleno_vozmozhno): «Отзыв удалён» ставит сверка по номеру отзыва площадки (kabinet/udalennye.py). sobrano - когда
    собран файл (колонка «собрано» строки главнее): дни «ответа на площадке нет» считаются от сбора, а не от загрузки;
    не указано - от загрузки (как раньше, в итоге пометка)."""
    schet = {"strok": 0, "bez_otveta": 0, "sopostavleno": 0, "ne_sopostavleno": 0, "obrezan": 0, "zakryto": 0, "pereotkryto": 0,
             "otkryto_pisal_snova": 0, "obnovleno_data": 0, "izmeneno": 0, "izmeneno_posle_otveta": 0,
             "udaleno_vozmozhno": 0, "otvet_snyat": 0, "net_na_ploshchadke": 0}
    itog = {"kliniki": {}, "nesopostavleno": [], "ne_nasha_klinika": 0, "strok": 0}
    vstrecheno: set[tuple] = set()          # (клиника, дата, звёзды) всех строк сбора - для поиска удалённых отзывов
    daty_sbora: dict[int, list] = {}
    avtory_bez_pary: dict[int, set] = {}    # авторы изменённых версий, которые не удалось связать (не «удалены»)
    bez_otveta_v_sbore: dict[int, set] = {}  # отзывы базы, которые сбор видел без ответа клиники
    s_otvetom_v_sbore: dict[int, set] = {}   # отзывы базы, которые сбор видел с ответом клиники
    momenty: dict[int, object] = {}          # отзыв -> когда собрана его строка
    obshchij_moment = moment_sbora(sobrano)
    itog["bez_vremeni_sbora"] = 0
    with obshchee.soedinenie(put_bazy) as conn:
        baza.sozdat_shemu(conn)
        kliniki = conn.execute("SELECT id, kod, nazvanie, gorod FROM kliniki").fetchall()
        itog["ispravleno_chuzhaya_ploshchadka"] = ispravit_chuzhuyu_ploshchadku(conn)
        kandidaty: dict[tuple, list] = {}
        # только отзывы той площадки, с которой собрана таблица: ответ 2ГИС не закрывает отзыв Яндекса с тем же текстом
        # и наоборот; демо-отзывы - чужие
        for r in conn.execute("SELECT o.id, o.klinika_id, substr(o.data, 1, 10) AS den, o.zvezd, o.tekst, o.avtor_id, "
                              "v.pl_tekst, v.pl_obrezan "
                              "FROM otzyvy o LEFT JOIN otvety v ON v.otzyv_id = o.id WHERE o.demo = 0 AND o.ploshchadka = ? "
                              "ORDER BY o.id", (ploshchadka,)):
            kandidaty.setdefault((r["klinika_id"], r["den"], r["zvezd"]), []).append(r)
        zanyato: set[int] = set()
        zapisi = list(_stroki_csv(Path(put_csv)))
        zhivye = zhivye_v_sbore(kliniki, kandidaty, zapisi)
        for zapis in zapisi:
            itog["strok"] += 1
            klinika = najti_kliniku(kliniki, zapis.get("клиника"), zapis.get("город"))
            if klinika is None:
                itog["ne_nasha_klinika"] += 1
                continue
            s = itog["kliniki"].setdefault(klinika["kod"], dict(schet, nazvanie=klinika["nazvanie"]))
            s["strok"] += 1
            zvezd_s = str(zapis.get("звёзд") or "").strip()
            zvezd = int(zvezd_s) if zvezd_s.isdigit() else None
            den_otzyva = data_dnya(zapis.get("дата"))
            vstrecheno.add((klinika["id"], den_otzyva, zvezd))
            daty_sbora.setdefault(klinika["id"], []).append(den_otzyva)
            pl_data = data_dnya(zapis.get("дата_ответа"))
            est_otvet = str(zapis.get("есть_ответ") or "").strip() == "1" and bool(pl_data)
            tekst_pl, obrezan = _tekst_otveta(zapis) if est_otvet else ("", 0)
            # отзыв помечен площадкой «изменён»: 2ГИС показывает при пометке дату правки (колонки «изменён» - 1/0 и
            # «изменён_дата»; старые таблицы без них - как раньше)
            izm_flag = str(zapis.get("изменён") or "").strip().casefold() in ("1", "да", "true")
            izmenen = data_dnya(zapis.get("изменён_дата")) or (den_otzyva if izm_flag else "")
            svobodnye = [c for c in kandidaty.get((klinika["id"], den_otzyva, zvezd), []) if c["id"] not in zanyato]
            podhodyat = [c for c in svobodnye if tekst_sovpadaet(c["tekst"], zapis.get("текст"))]
            nomer = izmeneniya.nomer_avtora(zapis.get("avtor_id"))
            if not podhodyat and nomer:
                # текст в базе обезличен цепочкой (имена заменены) и может не совпасть началом: тот же день, звёзды и
                # номер автора площадки - тот же отзыв
                podhodyat = [c for c in svobodnye if izmeneniya.nomer_avtora(c["avtor_id"]) == nomer]
            # повторный запуск: отзыв, у которого уже стоит этот же ответ, берётся первым (иначе одинаковые отзывы
            # одного дня менялись бы местами)
            # (обрезанный и полный текст одного ответа считаются тем же ответом - см. otvet_svyazan)
            podhodyat.sort(key=lambda c: (not otvet_svyazan(c["pl_tekst"], tekst_pl), c["id"]))
            if podhodyat:
                staryj = podhodyat[0]
            elif izmenen:
                # изменённая версия ТОГО ЖЕ отзыва: дата, текст и звёзды могли смениться - ищем по НОМЕРУ
                # автора площадки (колонка avtor_id; не по имени) и дате первой публикации, если таблица
                # её даёт; единственный кандидат - обновляем его строку. Номера нет (2ГИС) - не связываем.
                # Отзыв базы, который сам стоит в сборе своей строкой (zhivye), - не прежняя версия: изменённая запись
                # того же автора - другой отзыв
                kand = izmeneniya.nayti_otzyv_avtora(conn, klinika["id"], ploshchadka, zapis.get("avtor_id"),
                                                     zapis.get("дата_первая"), zanyato | zhivye, izmenen)
                if kand is None:
                    # имя - только чтобы НЕ пометить «удалённым» прежний отзыв этого имени (осторожность, не связь)
                    avtory_bez_pary.setdefault(klinika["id"], set()).add(normalizovat(zapis.get("автор")))
                    staryj = None
                else:
                    chto_izm = izmeneniya.primenit_izmenenie(conn, kand, zvezd, zapis.get("текст"), izmenen, "otvety",
                                                                   pl_data if est_otvet else "")
                    s["izmeneno"] += chto_izm != "net"
                    s["izmeneno_posle_otveta"] += chto_izm in ("pereotkryt", "posle_otveta")
                    s["pereotkryto"] += chto_izm == "pereotkryt"
                    staryj = conn.execute("SELECT o.id, v.pl_tekst, v.pl_obrezan FROM otzyvy o LEFT JOIN otvety v "
                                          "ON v.otzyv_id = o.id WHERE o.id = ?", (kand,)).fetchone()
            else:
                staryj = None
            if staryj is None:
                if est_otvet:
                    s["ne_sopostavleno"] += 1
                    itog["nesopostavleno"].append(f"{klinika['nazvanie']} {zapis.get('дата')} {zvezd_s}★ "
                                                  f"{' '.join(str(zapis.get('текст') or '').split())[:50]}")
                else:
                    s["bez_otveta"] += 1
                continue
            otzyv_id = staryj["id"]
            zanyato.add(otzyv_id)
            moment = moment_sbora(zapis.get("собрано")) or obshchij_moment
            if moment is not None:
                momenty[otzyv_id] = moment
            else:
                itog["bez_vremeni_sbora"] += 1
            if not est_otvet:
                s["bez_otveta"] += 1
                bez_otveta_v_sbore.setdefault(klinika["id"], set()).add(otzyv_id)
                # клиника удалила ответ - только при полном сборе (оператор ручается за сбор; неполная
                # страница не должна открывать отвеченные задачи).
                # На 2ГИС ответ клиники комментарием в ветке файл ответов не видит - такой ответ не снимается
                if sbor_polnyj and not (ploshchadka == "2ГИС" and kommentarij_kliniki_viden(conn, otzyv_id)) \
                        and snyat_otvet_ploshchadki(conn, otzyv_id, ploshchadka):
                    s["otvet_snyat"] += 1
                continue
            # полный текст не заменяем обрезанным того же ответа (загрузка старого файла); другой ответ - заменяем
            # (клиника переписала ответ)
            if staryj["pl_tekst"] and not staryj["pl_obrezan"] and obrezan and otvet_svyazan(staryj["pl_tekst"], tekst_pl):
                tekst_pl, obrezan = staryj["pl_tekst"], 0
            if staryj["pl_tekst"] and not otvet_svyazan(staryj["pl_tekst"], tekst_pl):
                v_istoriyu(conn, otzyv_id, PRICHINA_ZAMENEN)              # клиника переписала ответ - прежний в историю
            conn.execute(
                "UPDATE otvety SET pl_tekst = ?, pl_data = ?, pl_obrezan = ?, pl_izmenen = COALESCE(NULLIF(?, ''), pl_izmenen), "
                "pl_ploshchadka = ? WHERE otzyv_id = ?", (tekst_pl, pl_data, obrezan, izmenen, ploshchadka, otzyv_id))
            s["sopostavleno"] += 1
            s_otvetom_v_sbore.setdefault(klinika["id"], set()).add(otzyv_id)
            s["obrezan"] += obrezan
            schetchik = SCHETCHIK_ZADACHI.get(primenit_k_zadache(conn, otzyv_id))
            if schetchik:
                s[schetchik] += 1
        for klinika in kliniki:
            if klinika["id"] not in daty_sbora:
                continue
            s = itog["kliniki"][klinika["kod"]]
            udalennye = nayti_udalennye(conn, klinika["id"], vstrecheno, daty_sbora[klinika["id"]], zanyato,
                                        avtory_bez_pary.get(klinika["id"], set()), ploshchadka)
            # по ключу (дата + звёзды) отзывы только считаются,
            # пометку «Отзыв удалён» ставит сверка по постоянному номеру отзыва площадки (kabinet/udalennye.py)
            s["udaleno_vozmozhno"] = len(udalennye)
            s["net_na_ploshchadke"] = vernut_bez_otveta_na_ploshchadke(
                conn, klinika["id"], bez_otveta_v_sbore.get(klinika["id"], set()), ploshchadka, momenty)
            s["net_na_ploshchadke"] += vernut_bez_polnogo_otveta(
                conn, klinika["id"], s_otvetom_v_sbore.get(klinika["id"], set()), ploshchadka, momenty=momenty)
    return itog


def stroki_itoga(itog: dict) -> list[str]:
    stroki = []
    for k in itog["kliniki"].values():
        stroki.append(
            f"{k['nazvanie']}: строк {k['strok']}, с ответом сопоставлено {k['sopostavleno']} (обрезан площадкой {k['obrezan']}), "
            f"не сопоставлено {k['ne_sopostavleno']}, без ответа {k['bez_otveta']}; задач закрыто {k['zakryto']}, "
            f"открыто как «написал снова» {k['otkryto_pisal_snova']}, переоткрыто {k['pereotkryto']}, "
            f"отзывов изменено (та же запись) {k['izmeneno']}, "
            f"из них после ответа {k['izmeneno_posle_otveta']}; в базе есть, в сборе по ключу нет "
            f"{k['udaleno_vozmozhno']} (удалёнными не помечаются - только по номеру отзыва), "
            f"ответ клиники снят с площадки {k['otvet_snyat']}, "
            f"опубликовано из кабинета, а на площадке ответа нет (задача возвращена) {k.get('net_na_ploshchadke', 0)}")
    if itog.get("ispravleno_chuzhaya_ploshchadka"):
        stroki.append(f"Снят ответ 2ГИС, ошибочно пристёгнутый к отзыву другой площадки: {itog['ispravleno_chuzhaya_ploshchadka']}")
    if itog["ne_nasha_klinika"]:
        stroki.append(f"Строк не по нашим клиникам: {itog['ne_nasha_klinika']}")
    if itog.get("bez_vremeni_sbora"):
        stroki.append(f"Время сбора не указано (колонка «собрано» или --sobrano) у {itog['bez_vremeni_sbora']} отзывов: "
                      f"дни до «На площадке ответа нет» у них считаются от загрузки")
    stroki.append(f"Всего не сопоставлено: {len(itog['nesopostavleno'])}")
    stroki += [f"  не сопоставлено: {s}" for s in itog["nesopostavleno"][:20]]
    if len(itog["nesopostavleno"]) > 20:
        stroki.append(f"  … и ещё {len(itog['nesopostavleno']) - 20}")
    return stroki


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    p = argparse.ArgumentParser(description="Загрузка ответов клиник с площадки (2ГИС, Яндекс) в кабинет «Отзывы»")
    podkomandy = p.add_subparsers(dest="komanda", required=True)
    z = podkomandy.add_parser("zagruzit", help="загрузить ответы из csv")
    z.add_argument("csv", help="путь к csv (nashi-zapisi.csv)")
    z.add_argument("--baza", help="путь к базе (по умолчанию KABINET_BAZA или data/kabinet.db)")
    z.add_argument("--ploshchadka", choices=PLOSHCHADKI, default=PLOSHCHADKA_CSV, help="площадка таблицы (по умолчанию 2ГИС)")
    z.add_argument("--sbor-polnyj", action="store_true",
                   help="сбор полный (все отзывы клиник с площадки): снятые ответы клиники снимаются; «Отзыв удалён» - "
                        "командой python -m kabinet.udalennye (по номеру отзыва)")
    z.add_argument("--sobrano", help="когда собран файл (ГГГГ-ММ-ДД или ГГГГ-ММ-ДДTЧЧ:ММ): дни сверки с площадкой - от сбора")
    a = p.parse_args(argv)
    for s in stroki_itoga(zagruzit(a.csv, a.baza, a.sbor_polnyj, a.ploshchadka, a.sobrano)):
        print(s)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
