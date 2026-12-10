"""Очередь задач администратора: группы списка, выдача старых отзывов, подписи сроков.

Время берётся только вызовом obshchee.seychas() (в тестах подменяется); функции здесь получают «сейчас» и «сегодня»
аргументами. Входные задачи - словари с полями join zadachi + otzyvy + razbor.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime

from . import obshchee, sroki, zhurnal

DNEVNAYA_NORMA = 5        # старых плохих в день сами
SHAG_ESHCHE = 5           # «Взять ещё» добавляет по 5
MAKS_V_DEN = 15           # не больше 15 старых, выданных за день
POTOLOK_OTKRYTYH = 15     # открытых старых одновременно не больше 15; иначе «Взять ещё» неактивна
OKNO_PLOHIH_MES = 12      # плохие (1-3 звезды) - за 12 месяцев
OKNO_HOROSHIH_MES = 12    # хорошие (4-5 звёзд) - тоже за 12 месяцев, после плохих

GRUPPY = ("Нужна срочная помощь", "Просрочено", "Новые — по сроку", "Старые на сегодня")


# ---------- вспомогательное ----------

def _est_opasnyj(znachenie) -> bool:
    if isinstance(znachenie, str):
        try:
            znachenie = json.loads(znachenie or "[]")
        except ValueError:
            return bool(znachenie.strip())
    return bool(znachenie)


def _plohoj(z) -> bool:
    zvezd = z.get("zvezd")
    return zvezd is None or zvezd <= 3


def _poryadok_dnya(data) -> int:
    d = sroki.v_datu(data)
    return d.toordinal() if d else 0


def effektivnyj_srok(z) -> datetime | None:
    """Действующий срок: у задачи с опубликованным коротким ответом - срок полного; если управляющий вернул её со своим
    сроком - его срок (срок управляющего главнее). Срок от управляющего, данный до
    короткого ответа, снимается при «Опубликовал короткий» (marshruty_kartochka.opublikovat_zadachu)."""
    if z.get("status") == "korotkij_opublikovan" and z.get("srok_upr"):
        return sroki.iz_iso(z["srok_upr"])
    if z.get("status") == "korotkij_opublikovan" and z.get("srok_polnyj"):
        return sroki.iz_iso(z["srok_polnyj"])
    return sroki.iz_iso(z.get("srok"))


def prosrochena(z, seychas: datetime) -> bool:
    """ОДНО правило «Просрочено» администратора - для раздела «Просрочено» его списка, плитки «Просрочено сейчас» и
    «Просрочено администратором» управляющего: задача администратора открыта (в том числе с опубликованным коротким
    ответом и с «Нужна срочная помощь»), действующий срок прошёл. Старый отзыв срока не имеет, кроме срока от управляющего
    (то же условие, что у красной метки «Просрочено с ДД.ММ», metki._metka_sroka)."""
    if z.get("komu") != "administrator" or z.get("status") not in obshchee.OTKRYTYE:
        return False
    if z.get("staryj") and not z.get("srok_upr"):
        return False
    srok = effektivnyj_srok(z)
    return srok is not None and srok < seychas


def znachimost(z) -> tuple:
    """Ключ сортировки старых плохих (меньше - раньше): сначала с флагом риска, потом свежие, потом длинные.

    Флаг риска: нужна помощь сейчас, просит связаться, ушёл или непустое «опасный».
    (Опасные в узком смысле уходят управляющему, поэтому «опасные» тут - задачи с флагом риска.)
    """
    risk = bool(z.get("pomoshch_seychas") or z.get("prosit_svyaz") or z.get("ushel") or _est_opasnyj(z.get("opasnyj")))
    return (0 if risk else 1, -_poryadok_dnya(z.get("data")), -len(z.get("tekst") or ""))


# ---------- группы списка ----------

def razlozhit_po_gruppam(zadachi, seychas: datetime, vse_starye: bool = False) -> list[tuple[str, list]]:
    """-> четыре пары (название, задачи) строго в порядке групп списка.

    vse_starye=True - в четвёртую группу идут все открытые старые, а не только выданные (для «Просмотреть все»).
"""
    g1, g2, g3, g4 = [], [], [], []
    for z in zadachi:
        if z.get("komu") != "administrator" or z.get("status") not in obshchee.OTKRYTYE:
            continue
        if z.get("staryj"):
            if z.get("vydano_den") or vse_starye:
                g4.append(z)
            continue
        srok = effektivnyj_srok(z)
        if z.get("pomoshch_seychas"):
            g1.append(z)
        elif srok is not None and srok < seychas:
            g2.append(z)
        else:
            g3.append(z)

    daleko = datetime(9999, 1, 1, tzinfo=obshchee.TZ)
    g1.sort(key=lambda z: effektivnyj_srok(z) or daleko)
    g2.sort(key=lambda z: effektivnyj_srok(z))
    # группа 3: по сроку (раньше - выше), без срока - в конце; при равенстве - свежие даты выше
    g3.sort(key=lambda z: -_poryadok_dnya(z.get("data")))
    g3.sort(key=lambda z: (effektivnyj_srok(z) is None, effektivnyj_srok(z) or daleko))
    plohie = sorted((z for z in g4 if _plohoj(z)), key=znachimost)
    horoshie = sorted((z for z in g4 if not _plohoj(z)), key=lambda z: -_poryadok_dnya(z.get("data")))
    return [(GRUPPY[0], g1), (GRUPPY[1], g2), (GRUPPY[2], g3), (GRUPPY[3], plohie + horoshie)]


def vse_po_vazhnosti(zadachi, seychas: datetime) -> list:
    """Все открытые задачи администратора одним списком «что делать первым» (по важности: что выполнить сначала).

    Порядок: переданные управляющим (свежие передачи выше), затем группы списка - нужна помощь, просрочено, новые по
    сроку, все старые (плохие по значимости, потом хорошие). Ничего не выдаёт и vydacha_den не трогает; лимита 15 нет.
"""
    otkrytye = [z for z in zadachi if z.get("komu") == "administrator" and z.get("status") in obshchee.OTKRYTYE]
    ot_upr = sorted((z for z in otkrytye if z.get("peredal") == "управляющий"),
                    key=lambda z: str(z.get("peredano_kogda") or ""), reverse=True)
    gruppy = razlozhit_po_gruppam([z for z in otkrytye if z.get("peredal") != "управляющий"], seychas, vse_starye=True)
    return ot_upr + [z for _, g in gruppy for z in g]


# ---------- выдача старых ----------

def _kandidaty(conn: sqlite3.Connection, klinika_id: int, segodnya: date) -> list[dict]:
    """Старые невыданные задачи клиники внутри окон: плохие и хорошие - 12 мес. (хорошие после плохих)."""
    nizhnyaya_plohih = sroki.minus_mesyacy(segodnya, OKNO_PLOHIH_MES).isoformat()
    nizhnyaya_horoshih = sroki.minus_mesyacy(segodnya, OKNO_HOROSHIH_MES).isoformat()
    stroki = conn.execute(
        "SELECT z.id AS zadacha_id, z.otzyv_id, o.zvezd, o.data, o.tekst, "
        "       COALESCE(r.pomoshch_seychas, 0) AS pomoshch_seychas, COALESCE(r.prosit_svyaz, 0) AS prosit_svyaz, "
        "       COALESCE(r.ushel, 0) AS ushel, COALESCE(r.opasnyj, '[]') AS opasnyj "
        "FROM zadachi z JOIN otzyvy o ON o.id = z.otzyv_id LEFT JOIN razbor r ON r.otzyv_id = o.id "
        "WHERE z.klinika_id = ? AND z.komu = 'administrator' AND z.staryj = 1 AND z.status = 'otkryta' "
        "  AND (z.peredal IS NULL OR z.peredal <> 'управляющий') "      # переданные управляющим - отдельный блок, не хвост
        "  AND z.vydano_den IS NULL AND o.zvezd IS NOT NULL AND o.data IS NOT NULL",
        (klinika_id,)).fetchall()
    rezultat = []
    for s in stroki:
        z = dict(s)
        data = str(z["data"])[:10]
        if not data:
            rezultat.append(z)          # отзыв без даты не теряется - считается в окне (как в starye_ostalos)
        elif z["zvezd"] <= 3 and data >= nizhnyaya_plohih:
            rezultat.append(z)
        elif z["zvezd"] >= 4 and data >= nizhnyaya_horoshih:
            rezultat.append(z)
    return rezultat


def _v_poryadke_vydachi(kandidaty: list[dict]) -> list[dict]:
    """Все плохие по значимости, затем хорошие по дате (свежие первыми). Общая очередь."""
    plohie = sorted((z for z in kandidaty if z["zvezd"] <= 3), key=lambda z: znachimost(z) + (z["zadacha_id"],))
    horoshie = sorted((z for z in kandidaty if z["zvezd"] >= 4), key=lambda z: (-_poryadok_dnya(z["data"]), z["zadacha_id"]))
    return plohie + horoshie


def _vydat(conn: sqlite3.Connection, klinika_id: int, segodnya: date, skolko: int, rol: str | None = None) -> int:
    """rol - кто нажал «Взять ещё» (пишется журнал); None - автоматическая выдача, журнал не пишется."""
    if skolko <= 0:
        return 0
    vybrannye = _v_poryadke_vydachi(_kandidaty(conn, klinika_id, segodnya))[:skolko]
    for z in vybrannye:
        if rol:
            zhurnal.zapisat(conn, z["otzyv_id"], klinika_id, rol, "vzyat_eshche", "vydano_den", None, segodnya.isoformat())
        conn.execute("UPDATE zadachi SET vydano_den = ? WHERE id = ? AND klinika_id = ?",
                     (segodnya.isoformat(), z["zadacha_id"], klinika_id))
    return len(vybrannye)


def _otkryto_starykh(conn: sqlite3.Connection, klinika_id: int) -> int:
    """Сколько выданных старых висит открытыми у администратора (для дневной нормы и потолка POTOLOK_OTKRYTYH)."""
    return conn.execute(
        "SELECT COUNT(*) FROM zadachi WHERE klinika_id = ? AND komu = 'administrator' AND staryj = 1 "
        "AND (peredal IS NULL OR peredal <> 'управляющий') "
        "AND vydano_den IS NOT NULL AND status IN (?, ?)",
        (klinika_id, *obshchee.OTKRYTYE)).fetchone()[0]


def _avtomaticheskaya_vydacha(conn: sqlite3.Connection, klinika_id: int, segodnya: date) -> int:
    """Раз в день: дополнить открытые выданные старые до 5. Строка дня уже есть - 0.

    Строка дня резервируется INSERT OR IGNORE ДО выдачи: проверка «SELECT + INSERT» не атомарна, и два одновременных
    запроса (два администратора открывают /spisok) оба вставляли бы строку - второй падал бы sqlite3.IntegrityError и
    страница отдавала бы 500."""
    den = segodnya.isoformat()
    cur = conn.execute("INSERT OR IGNORE INTO vydacha_den (klinika_id, den, avto, eshche) VALUES (?, ?, 0, 0)",
                       (klinika_id, den))
    if cur.rowcount == 0:
        return 0
    otkryto = _otkryto_starykh(conn, klinika_id)
    n =_vydat(conn, klinika_id, segodnya, min(max(0, DNEVNAYA_NORMA - otkryto), MAKS_V_DEN))
    conn.execute("UPDATE vydacha_den SET avto = ? WHERE klinika_id = ? AND den = ?", (n, klinika_id, den))
    return n


def vydat_starye(conn: sqlite3.Connection, klinika_id: int, segodnya: date, eshche: bool = False) -> int:
    """Выдаёт старые отзывы в список; возвращает, сколько выдано этим вызовом.

    Автоматически (eshche=False): раз в день, до 5 открытых выданных старых.
    «Взять ещё» (eshche=True): ещё до 5, но не больше 15 выданных за день.
    """
    avto = _avtomaticheskaya_vydacha(conn, klinika_id, segodnya)
    if not eshche:
        return avto
    den = segodnya.isoformat()
    row = conn.execute("SELECT avto, eshche FROM vydacha_den WHERE klinika_id = ? AND den = ?",
                       (klinika_id, den)).fetchone()
    ostalos = min(MAKS_V_DEN - (row["avto"] + row["eshche"]), POTOLOK_OTKRYTYH - _otkryto_starykh(conn, klinika_id))
    n = _vydat(conn, klinika_id, segodnya, min(SHAG_ESHCHE, ostalos), "administrator")    # «Взять ещё» - только администратор
    if n:
        conn.execute("UPDATE vydacha_den SET eshche = eshche + ? WHERE klinika_id = ? AND den = ?",
                     (n, klinika_id, den))
    return n


def starye_ostalos_stroki(conn: sqlite3.Connection, klinika_id: int, segodnya: date) -> list[dict]:
    """ОДИН список «Старых без ответа» для списка администратора и дашборда управляющего (переход от числа к этим
    отзывам: число на экране = len() этого списка).

    Старые задачи администратора без ответа (открыта или короткий опубликован) в окнах (плохие и хорошие - 12 мес.),
    кроме переданных управляющим; и выданные в список, и ещё не выданные. Список не ограничен только не выданными
    (_kandidaty: статус «открыта», vydano_den пуст): иначе он расходился бы с дашбордом на выданные в список, но ещё не
    отвеченные (и старые с коротким ответом). Строки - для страницы-списка, новые сверху.
"""
    nizhnyaya_plohih = sroki.minus_mesyacy(segodnya, OKNO_PLOHIH_MES).isoformat()
    nizhnyaya_horoshih = sroki.minus_mesyacy(segodnya, OKNO_HOROSHIH_MES).isoformat()
    rows = conn.execute(
        "SELECT o.id AS otzyv_id, o.data AS data, o.zvezd AS zvezd, o.tekst AS tekst, z.vydano_den AS vydano_den, "
        "       o.perevod AS perevod, o.perevod_kto AS perevod_kto "
        "FROM zadachi z JOIN otzyvy o ON o.id = z.otzyv_id "
        "WHERE z.klinika_id = ? AND z.komu = 'administrator' AND z.staryj = 1 AND z.status IN (?, ?) "
        "  AND (z.peredal IS NULL OR z.peredal <> 'управляющий') AND o.zvezd IS NOT NULL "
        "  AND (o.data = '' OR (substr(o.data, 1, 10) <= ? "         # без даты - в окне, как в _kandidaty (M-3)
        "  AND ((o.zvezd <= 3 AND substr(o.data, 1, 10) >= ?) OR (o.zvezd >= 4 AND substr(o.data, 1, 10) >= ?)))) "
        "ORDER BY o.data DESC, o.id DESC",
        (klinika_id, *obshchee.OTKRYTYE, segodnya.isoformat(), nizhnyaya_plohih, nizhnyaya_horoshih)).fetchall()
    # v_rabote - выдан в задачи администратору (vydano_den есть) и ещё без ответа («из них в работе K»)
    return [{**stroka_zadachi(r["otzyv_id"], r["data"], r["zvezd"], r["tekst"], perevod=r["perevod"],
                              perevod_kto=r["perevod_kto"]), "v_rabote": bool(r["vydano_den"])}
            for r in rows]


def stroka_zadachi(otzyv_id: int, data, zvezd, tekst, metki: list[dict] | None = None, perevod=None,
                   perevod_kto=None) -> dict:
    """Строка страницы-списка из задачи (вид макроса stroka в _metki.html): дата, звёзды, начало текста, метки; перевод
    казахского отзыва под началом оригинала."""
    from .metki import obrezat_po_slovu, perevod_v_stroke   # metki импортирует ochered - здесь, чтобы не было круга импортов
    t = " ".join(str(tekst or "").split())
    return {"otzyv_id": otzyv_id, "data": obshchee.format_daty(str(data or "")), "den": str(data or "")[:10],
            "zvezdy": "★" * (zvezd or 0), "pro_chto": obrezat_po_slovu(t, 120),          # по целому слову
            **perevod_v_stroke(perevod, perevod_kto),
            "metki": metki or [], "uroven": 2}


def starye_ostalos(conn: sqlite3.Connection, klinika_id: int, segodnya: date) -> int:
    """Число «Старых без ответа» - длина того же списка (starye_ostalos_stroki), отдельного COUNT нет."""
    return len(starye_ostalos_stroki(conn, klinika_id, segodnya))


def upor_starykh(conn: sqlite3.Connection, klinika_id: int, segodnya: date) -> str:
    """Во что упёрлась выдача старых: "den" - за день выдано MAKS_V_DEN, "potolok" - открытых выданных старых
    POTOLOK_OTKRYTYH; "" - ни во что. Дневной предел проверяется первым: при нём сегодня больше не выдать в любом случае."""
    row = conn.execute("SELECT avto, eshche FROM vydacha_den WHERE klinika_id = ? AND den = ?",
                       (klinika_id, segodnya.isoformat())).fetchone()
    if row and row["avto"] + row["eshche"] >= MAKS_V_DEN:
        return "den"
    if _otkryto_starykh(conn, klinika_id) >= POTOLOK_OTKRYTYH:
        return "potolok"
    return ""


def schetchiki(conn: sqlite3.Connection, klinika_id: int, segodnya: date) -> dict:
    """v_ocheredi - ещё не выданные старые в окнах; vydano_segodnya; mozhno_eshche - 0...5."""
    row = conn.execute("SELECT avto, eshche FROM vydacha_den WHERE klinika_id = ? AND den = ?",
                       (klinika_id, segodnya.isoformat())).fetchone()
    vydano = (row["avto"] + row["eshche"]) if row else 0
    v_ocheredi = len(_kandidaty(conn, klinika_id, segodnya))
    do_potolka = POTOLOK_OTKRYTYH - _otkryto_starykh(conn, klinika_id)
    return {"v_ocheredi": v_ocheredi, "vydano_segodnya": vydano,
            "mozhno_eshche": max(0, min(SHAG_ESHCHE, MAKS_V_DEN - vydano, do_potolka, v_ocheredi))}


# ---------- подписи сроков ----------

def metka_sroka(z, seychas: datetime) -> tuple[str, str]:
    """-> (текст, css-класс) для колонки «срок» строки списка. Старый отзыв без срока, кроме случая, когда срок задал
    управляющий (срок от управляющего действует и у старого)."""
    # три варианта словами - «Без срока», «Просрочено с ДД.ММ», «Ответить до ДД.ММ»
    if z.get("staryj") and not z.get("srok_upr"):
        return sroki.BEZ_SROKA, "metka"
    srok = effektivnyj_srok(z)
    if srok is None:
        return sroki.BEZ_SROKA, "metka"
    if srok < seychas:
        return sroki.prosrocheno_s(srok), "metka-prosrocheno"
    if z.get("pomoshch_seychas"):
        return sroki.otvetit_do(srok), "metka-srochno"
    return sroki.otvetit_do(srok), "metka-srok"
