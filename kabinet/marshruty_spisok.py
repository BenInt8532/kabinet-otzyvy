"""Список задач администратора и «Отвеченные» (только своя клиника - klinika_id из сессии)."""
from __future__ import annotations

import json
import re
import threading
import time
from datetime import date, timedelta
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from . import avtory, importer, izmeneniya, metki, obshchee, ochered, otvety_ploshchadki, sostoyanie, sroki, svodka
from .obshchee import OTKRYTYE, format_daty, shablony, soedinenie, trebuetsya_rol

router = APIRouter()

# четыре группы очереди (ochered.razlozhit_po_gruppam) - коды списков и подписи на экране
# (число в скобках - макрос zagolovok в _metki.html)
KODY_GRUPP = ("pomoshch", "prosrocheno", "novye", "starye")
# «Нужна срочная помощь» (код в базе прежний - pomoshch_seychas)
NAZVANIYA_GRUPP = (metki.TEKST_POMOSHCH, "Просрочено", "Новые", "Старые")
OT_UPRAVLYAYUSHCHEGO = "От управляющего"           # управляющий передал администратору
VY_PEREDALI = "Вы передали управляющему"           # администратор передал управляющему, ход у него
# разделы главной администратора в строке ссылок - в этом порядке
KODY_SSYLOK = ("pomoshch", "prosrocheno", "novye", "ot-upravlyayushchego", "idet-razbor")
# короткий ответ опубликован, нужен полный - отдельный свёрнутый список,
# не среди обычных задач; срок полного - неделя от короткого (sroki.srok_polnogo_ot_korotkogo). Одно название состояния
# «короткий ответ опубликован, нужен полный» - в списках, метках,
# на графике и в части «Всех отзывов»; слово «разбор» остаётся только за ИИ
ZHDET_POLNOGO = "Ждёт полного ответа"
IDET_RAZBOR = ZHDET_POLNOGO

DLINA_NACHALA = 120
PERIOD_AVTOIMPORTA = 60.0     # секунд: повторный импорт при открытии списка не чаще раза в минуту на процесс
_zamok_importa = threading.Lock()


def _nachalo(tekst: str) -> str:
    t = re.sub(r"\s+", " ", tekst or "").strip()
    return t if len(t) <= DLINA_NACHALA else t[:DLINA_NACHALA].rstrip() + "…"


def _tema(r) -> str:
    put = r["put"] or ""
    if r["ne_pro_nas"] or put == "не про нас":
        return "Не про нас"
    if put == "не жалоба":
        return "Не жалоба"
    if put.startswith("хороший"):
        return "Хороший отзыв"
    try:
        nazvaniya = json.loads(r["temy_nazvaniya"] or "[]")
    except ValueError:
        nazvaniya = []
    for n in (nazvaniya if isinstance(nazvaniya, list) else []):
        n = metki.nazvanie_temy(n)        # код темы без названия -> название
        if n:
            return n
    return ""


def _kogda(iso) -> str:
    d = sroki.iz_iso(iso)
    return d.strftime("%d.%m %H:%M") if d else ""


def _stroka_s_metkami_ploshchadki(z: dict, seychas) -> dict:
    """Строка списка администратора + метки изменения отзыва после ответа (izmeneniya.metki_izmeneniya; «Отзыв удалён»):
    открытая задача с такой меткой видна в очереди. Метка «Ответ на площадке» сюда не добавляется (в списках открытых
    задач она не нужна), красная общая «написал снова» - да."""
    stroka = metki.stroka_administratora(z, seychas, _tema(z))
    dop = metki_ploshchadki(z["status"], z.get("zakryl"), z.get("pl_data"), z.get("data"), z.get("pl_izmenen"), z)
    stroka["metki"] = list(stroka["metki"]) + [m for m in dop if not metka_otveta_ploshchadki(m)]
    stroka["uroven"] = metki.uroven(stroka["metki"])
    return stroka


TEKST_OT_UPR = "от управляющего"     # серая пометка у просроченной задачи от управляющего в группе «Просрочено»


def _spisok(kod: str, nazvanie: str, zadachi: list[dict], seychas, pometka_ot_upr: bool = False) -> dict:
    """Свёрнутый список для шаблона _spisok.html: строки с метками, красные строки сверху, число, красный ли список.
    pometka_ot_upr - группа «Просрочено»: у задач от управляющего серая пометка «от управляющего», у срочных - красная
    «Нужна срочная помощь» (у просроченной метка срока - «Просрочено с ДД.ММ», срочность иначе в строке не видна)."""
    stroki = []
    for z in zadachi:
        s = _stroka_s_metkami_ploshchadki(z, seychas)
        if pometka_ot_upr and z.get("pomoshch_seychas") and not any(m["tekst"] == metki.TEKST_POMOSHCH for m in s["metki"]):
            s["metki"] = [*s["metki"][:1], metki.bejdzh(metki.TEKST_POMOSHCH, "krasnyj"), *s["metki"][1:]]
        if pometka_ot_upr and z.get("peredal") == "управляющий":
            s["metki"] = list(s["metki"]) + [metki.bejdzh(TEKST_OT_UPR, "seryj")]
        stroki.append(s)
    stroki = metki.krasnye_vverh(stroki)
    return {"kod": kod, "nazvanie": nazvanie, "chislo": len(stroki), "krasnye": metki.est_krasnye(stroki),
            "stroki": stroki, "pusto": "Сегодня здесь ничего нет", "klass": "", "podpis": ""}


def _vid_zadachi(z: dict) -> str:
    """plohoj / horoshij / prochij; «не про нас» по флагу разбора - в «Прочие»."""
    return "prochij" if z.get("ne_pro_nas") else vid_otzyva(z.get("put"))


def _podgruppy_novyh(zadachi: list[dict], seychas) -> list[dict]:
    """Подгруппы «Новых» администратора: непустые, порядок Плохие → Хорошие → Прочие."""
    itog = []
    for vid, kod, nazvanie, klass in (("plohoj", "novye-plohie", "Плохие", "krasnaya"),
                                      ("horoshij", "novye-horoshie", "Хорошие", "zelenaya"),
                                      ("prochij", "novye-prochie", "Прочие", "seraya")):
        chast = [z for z in zadachi if _vid_zadachi(z) == vid]
        if not chast:
            continue
        s = _spisok(kod, nazvanie, chast, seychas)
        if vid == "horoshij":
            for r in s["stroki"]:
                r["metki"] = [m for m in r["metki"] if m.get("tekst") != "Хороший отзыв"]
        s["klass_chasti"] = klass
        itog.append(s)
    return itog


ZAPROS = (
    "SELECT o.id AS otzyv_id, o.ploshchadka, o.zvezd, o.data, o.tekst, o.nepodtverzhden, o.perevod, o.perevod_kto, "
    "       r.put, r.temy_nazvaniya, r.ne_pro_nas, r.ne_razobran, r.pomoshch_seychas, r.prosit_svyaz, r.ushel, r.opasnyj, "
    "       r.kopiya_upr, r.sut_kratko, "
    "       z.komu, z.staryj, z.status, z.srok, z.srok_polnyj, z.vydano_den, z.srok_upr, z.avtor_dopisal, z.net_na_ploshchadke, "
    "       z.peredal, z.peredano_kogda, z.peredano_kommentarij, z.opublikovano_kogda, z.zakryl, "
    "       v.pl_data, v.pl_izmenen, v.bylo_zvezd, v.bylo_tekst, v.udalen_kogda, "
    f"      {metki.SQL_NOVYJ_OTZYV_AVTORA} AS novyj_otzyv_avtora "        # метка «Автор написал новый отзыв»
    "FROM zadachi z "
    "JOIN otzyvy o ON o.id = z.otzyv_id "
    "LEFT JOIN razbor r ON r.otzyv_id = o.id "
    "LEFT JOIN otvety v ON v.otzyv_id = o.id "
)


def _avtoimport() -> None:
    """Повторный импорт при открытии списка: не чаще раза в минуту на процесс; ошибка не роняет страницу."""
    if not _zamok_importa.acquire(blocking=False):
        return          # другой запрос уже импортирует
    try:
        if time.monotonic() - importer.POSLEDNIJ_IMPORT < PERIOD_AVTOIMPORTA:
            return
        importer.POSLEDNIJ_IMPORT = time.monotonic()      # и при ошибке: не долбить файл каждым запросом
        try:
            importer.importirovat_vse()
        except Exception as oshibka:   # noqa: BLE001 - список строится в любом случае
            print(f"[кабинет] автоимпорт не удался: {oshibka}")
    finally:
        _zamok_importa.release()


def _soobshchenie(vzyato_s: str | None, sch: dict, upor: str = "") -> str:
    # только цифры 0-9: «²».isdigit() == True, а int("²") падает
    if vzyato_s is None or not re.fullmatch(r"[0-9]{1,9}", vzyato_s):
        return ""
    if int(vzyato_s) > 0:
        return f"Добавлено старых отзывов: {int(vzyato_s)}"
    if sch["v_ocheredi"] == 0:
        return "Старых отзывов в очереди больше нет"
    # upor - во что упёрлась выдача (ochered.upor_starykh): предел открытых или дневной предел
    return _tekst_upora(upor or "den")


def _tekst_upora(upor: str) -> str:
    """Текст о пределе старых: "den" - дневной (и когда исчерпаны оба: upor_starykh проверяет его первым),
    "potolok" - открытых взятых; "" - предела нет. Числа - из констант ochered."""
    if upor == "den":
        return f"Сегодня уже взяли {ochered.MAKS_V_DEN}"
    if upor == "potolok":
        return f"Сначала ответьте на взятые {ochered.POTOLOK_OTKRYTYH}"
    return ""


@router.get("/spisok")
def spisok(request: Request, vzyato: str | None = None, peredano: str | None = None):
    sessiya = trebuetsya_rol(request, "administrator")
    klinika_id = sessiya["klinika_id"]
    _avtoimport()
    seychas = obshchee.seychas()
    segodnya = seychas.date()
    with soedinenie() as conn:
        ochered.vydat_starye(conn, klinika_id, segodnya)
        # отзывы, переданные управляющим, идут отдельным блоком и в группы не попадают
        rows = [dict(r) for r in conn.execute(
            ZAPROS + "WHERE z.klinika_id = ? AND z.komu = 'administrator' AND z.status IN (?, ?) "
                     "AND (z.peredal IS NULL OR z.peredal <> 'управляющий')",
            (klinika_id, *OTKRYTYE)).fetchall()]
        ot_upravlyayushchego = [dict(r) for r in conn.execute(
            ZAPROS + "WHERE z.klinika_id = ? AND z.komu = 'administrator' AND z.status IN (?, ?) "
                     "AND z.peredal = 'управляющий' ORDER BY z.peredano_kogda DESC, o.id DESC",
            (klinika_id, *OTKRYTYE)).fetchall()]
        peredannye = [dict(r) for r in conn.execute(
            ZAPROS + "WHERE z.klinika_id = ? AND z.status = 'peredana' ORDER BY z.peredano_kogda DESC, o.id DESC",
            (klinika_id,)).fetchall()]
        sch = ochered.schetchiki(conn, klinika_id, segodnya)
        upor = ochered.upor_starykh(conn, klinika_id, segodnya)
        za_nedelyu = svodka.rabota_za_nedelyu(conn, klinika_id)    # блок «За неделю» - расчёты управляющего
        # число «Старых без ответа» - длина того же списка, что открывает ссылка (/spisok/otzyvy)
        staryh_ostalos = len(za_nedelyu["starye_ostalos"])
        # «из них в работе K, ещё не взято M» - K: выданы в задачи (vydano_den) и ещё без ответа; M = N - K
        staryh_v_rabote = sum(1 for r in za_nedelyu["starye_ostalos"] if r.get("v_rabote"))
    # «Просрочено» - одно правило с плиткой «Просрочено сейчас» и «Просрочено администратором» управляющего
    # (ochered.prosrochena): каждая просроченная открытая задача - только здесь, в том числе срочная, с опубликованным
    # коротким ответом и от управляющего (серая пометка «от управляющего»); в других разделах её нет.
    # Состояние каждой задачи - sostoyanie.sostoyanie (просрочка в нём - то же ochered.prosrochena)
    sost = {z["otzyv_id"]: sostoyanie.sostoyanie(z, seychas) for z in rows + ot_upravlyayushchego}
    prosrocheno = sorted((z for z in rows + ot_upravlyayushchego if sost[z["otzyv_id"]] == sostoyanie.PROSROCHEN),
                         key=lambda z: (ochered.effektivnyj_srok(z), z["otzyv_id"]))
    # задачи с опубликованным коротким ответом - отдельным списком «Ждёт полного ответа»
    idet_razbor = sorted((z for z in rows + ot_upravlyayushchego if sost[z["otzyv_id"]] == sostoyanie.ZHDET_POLNOGO),
                         key=lambda z: (ochered.effektivnyj_srok(z) is None, str(ochered.effektivnyj_srok(z) or "")))
    v_svoih = (sostoyanie.PROSROCHEN, sostoyanie.ZHDET_POLNOGO)      # эти - в своих разделах, не в группах очереди
    rows = [z for z in rows if sost[z["otzyv_id"]] not in v_svoih]
    ot_upravlyayushchego = [z for z in ot_upravlyayushchego if sost[z["otzyv_id"]] not in v_svoih]
    gruppy = [list(g) for g in ochered.razlozhit_po_gruppam(rows, seychas)]   # выдача старых - прежняя
    pokazat_starye = bool(gruppy[3][1]) or sch["v_ocheredi"] > 0 or sch["vydano_segodnya"] > 0
    gruppy[1][1] = prosrocheno            # просроченные из rows уже вынуты - своя группа очереди пуста
    # порядок постоянный (без «красные выше»): помощь → просрочено → новые → старые (под ними «Взять ещё») → от
    # управляющего (серым, внизу) → идёт разбор → вы передали
    spiski = [_spisok(kod, nazvanie, zadachi, seychas, pometka_ot_upr=(kod == "prosrocheno")) for kod, (_, zadachi), nazvanie
              in zip(KODY_GRUPP, gruppy, NAZVANIYA_GRUPP)]
    # «Новые» - подгруппы «Плохие» / «Хорошие» / «Прочие» (как «Все отзывы»); пустые у администратора прячутся; в
    # «Хороших» зелёная плашка «Хороший отзыв» не нужна - группа сама говорит
    for s in spiski:
        if s["kod"] == "novye" and s["stroki"]:
            s["podgruppy"] = _podgruppy_novyh(gruppy[2][1], seychas)
    # «Переданы управляющим» / «Переданы управляющему» различались бы одной буквой
    ot_upr = _spisok("ot-upravlyayushchego", OT_UPRAVLYAYUSHCHEGO, ot_upravlyayushchego, seychas)
    ot_upr["krasnye"] = False                  # «серым цветом»: полоса и число серые (красные метки строк остаются)
    spiski.append(ot_upr)
    spiski.append(_spisok("idet-razbor", IDET_RAZBOR, idet_razbor, seychas))
    spiski.append(_spisok("peredannye", VY_PEREDALI, peredannye, seychas))
    vse_pusto = not any(s["stroki"] for s in spiski[:6])           # блок «Вы передали управляющему» на надпись не влияет (как раньше)
    # строка ссылок вверху главной (_ssylki_razdelov.html): раздел и его число из заголовка; нажатие - переход и раскрытие
    # раздела (yakor.js), сами разделы свёрнуты. Ноль - серым и не ссылкой, красное - раздел с красными строками
    ssylki = [{"kod": s["kod"], "nazvanie": s["nazvanie"], "chislo": s["chislo"],
               "krasnoe": bool(s["chislo"]) and bool(s["krasnye"])}
              for s in spiski if s["kod"] in KODY_SSYLOK]
    ssylki.sort(key=lambda c: KODY_SSYLOK.index(c["kod"]))
    # группа без строк прячется; «Старые» остаются, пока есть очередь или выдача, чтобы под ними была «Взять ещё»
    spiski = [s for s in spiski if s["stroki"] or (s["kod"] == "starye" and pokazat_starye)]
    soobshchenie = _soobshchenie(vzyato, sch, upor) or (
        f"Передано управляющему: {int(peredano)} отзыв" if peredano == "1" else "")
    predel = _tekst_upora(upor)
    kontekst = {
        "za_nedelyu": za_nedelyu,
        "ssylki": ssylki,
        "sessiya": sessiya,
        "spiski": spiski,                                          # порядок постоянный (см. выше)
        "vse_pusto": vse_pusto,
        "schetchiki": sch,
        "maks_v_den": ochered.MAKS_V_DEN,
        "shag_eshche": ochered.SHAG_ESHCHE,          # число на кнопке «Взять ещё N»
        "pokazat_starye": pokazat_starye,
        "soobshchenie": soobshchenie,
        # строка под серой кнопкой «Взять ещё»: во что упёрлась выдача; не повторяет сообщение вверху страницы
        "predel_staryh": predel if not sch["mozhno_eshche"] and predel != soobshchenie else "",
        # один счёт старых для списка и дашборда управляющего
        "staryh_ostalos": staryh_ostalos,
        "staryh_v_rabote": staryh_v_rabote,
        "staryh_ne_vzyato": staryh_ostalos - staryh_v_rabote,
    }
    return shablony.TemplateResponse(request, "spisok.html", kontekst)


@router.get("/spisok/vse")
def spisok_vse(request: Request):
    """«Просмотреть все»: все открытые задачи администратора своей клиники одним списком по важности.

    Только просмотр: старые не выдаются, vydacha_den и vydano_den не меняются, лимита 15 нет. «Переданы управляющему»
    (ход у управляющего) сюда не входят - это не задачи администратора.
"""
    sessiya = trebuetsya_rol(request, "administrator")
    seychas = obshchee.seychas()
    with soedinenie() as conn:
        rows = [dict(r) for r in conn.execute(
            ZAPROS + "WHERE z.klinika_id = ? AND z.komu = 'administrator' AND z.status IN (?, ?)",
            (sessiya["klinika_id"], *OTKRYTYE)).fetchall()]
    # три выпадающих списка - «Переданы управляющим» -> «Плохие» -> «Хорошие»; внутри -
    # прежний порядок по важности (ochered.vse_po_vazhnosti: плохие старые - по значимости, хорошие - свежие выше);
    # хороший - razbor.put начинается с «хороший» (как в списках и карточке); отвеченных здесь нет (только открытые)
    po_vazhnosti = ochered.vse_po_vazhnosti(rows, seychas)
    # опубликован короткий ответ - отдельный список, не среди обычных задач
    idet_razbor = [z for z in po_vazhnosti if sostoyanie.sostoyanie(z) == sostoyanie.ZHDET_POLNOGO]
    po_vazhnosti = [z for z in po_vazhnosti if sostoyanie.sostoyanie(z) != sostoyanie.ZHDET_POLNOGO]
    ot_upr = [z for z in po_vazhnosti if z.get("peredal") == "управляющий"]
    ostalnye = [z for z in po_vazhnosti if z.get("peredal") != "управляющий"]
    # «не жалоба» и «не про нас» - в «Прочие», как в «Все отзывы»
    spiski = [
        _spisok("ot-upravlyayushchego", OT_UPRAVLYAYUSHCHEGO, ot_upr, seychas),
        _spisok("plohie", "Плохие", [z for z in ostalnye if vid_otzyva(z.get("put")) == "plohoj"], seychas),
        _spisok("horoshie", "Хорошие", [z for z in ostalnye if vid_otzyva(z.get("put")) == "horoshij"], seychas),
    ]
    prochie = [z for z in ostalnye if vid_otzyva(z.get("put")) == "prochij"]
    if prochie:
        spiski.append(_spisok("prochie", "Прочие", prochie, seychas))
    if idet_razbor:
        spiski.append(_spisok("idet-razbor", IDET_RAZBOR, idet_razbor, seychas))
    # в списках задач пустые группы не показываются
    spiski = [s for s in spiski if s["stroki"]]
    for s in spiski:
        s.update(pusto="Нет", klass={"plohie": "spisok-plohie", "horoshie": "spisok-horoshie"}.get(s["kod"], ""))
    return shablony.TemplateResponse(request, "spisok_vse.html", {
        "sessiya": sessiya, "spiski": spiski, "vsego": sum(s["chislo"] for s in spiski),
        "podpis": "Сверху — что делать первым."})


# ---------- от числа - к этим отзывам. Страница-список администратора: вид -> строки из того же
# svodka.rabota_za_nedelyu, что считает числа блока «За неделю» и «Старых без ответа» (число = len этих строк)
# ----------

OKNO_SEYCHAS = ("сейчас", "на сегодня")
OKNO_NEDELYA = ("последние 7 дней", "за последние 7 дней")
VIDY_ADMINA = {
    # vid: (ключ строк в rabota_za_nedelyu, заголовок, окно)
    "prosrocheno": ("prosrocheno", "Просрочено сейчас", OKNO_SEYCHAS),
    "starye_ostalos": ("starye_ostalos", "Старые отзывы (до подключения) без ответа", OKNO_SEYCHAS),
    "nedelya_novye": ("novye_otzyvy", "Новых отвечено", OKNO_NEDELYA),
    "nedelya_starye": ("starye_otzyvy", "Старых отвечено", OKNO_NEDELYA),
    "nedelya_peredano": ("peredano_otzyvy", "Передано управляющему", OKNO_NEDELYA),
}


@router.get("/spisok/otzyvy")
def spisok_otzyvy(request: Request, vid: str = ""):
    """Отзывы за числом блока «За неделю» / «Старых без ответа» администратора. vid сверяется со словарём (в SQL не
    попадает); неизвестный - 404. Только своя клиника (klinika_id из сессии)."""
    sessiya = trebuetsya_rol(request, "administrator")
    if vid not in VIDY_ADMINA:
        raise HTTPException(status_code=404, detail="Нет такого списка")
    klyuch, nazvanie, (okno, podpis) = VIDY_ADMINA[vid]
    with soedinenie() as conn:
        stroki = svodka.rabota_za_nedelyu(conn, sessiya["klinika_id"])[klyuch]
    if vid == "prosrocheno":                  # каждый просроченный - в красной рамке (_metki.html)
        stroki = [{**s, "prosrochen": True} for s in stroki]
    return shablony.TemplateResponse(request, "upravlyayushchij_otzyvy.html", {
        "sessiya": sessiya, "zagolovok": f"{nazvanie} ({len(stroki)}) — {okno}", "stroki": stroki,
        "stroka_perioda": podpis})


def horoshij(put) -> bool:
    """Хороший отзыв - по тому же правилу, что в списках (razbor.put начинается с «хороший»), иначе плохой."""
    return str(put or "").startswith("хороший")


vid_otzyva = metki.vid_otzyva       # одно правило «плохой / хороший / прочий» (живёт в metki)


ZAPROS_VSE_OTZYVY = (
    "SELECT o.id AS otzyv_id, o.ploshchadka, o.zvezd, o.data, o.tekst, o.demo, o.avtor, o.nepodtverzhden, "
    "       o.perevod, o.perevod_kto, "
    "       r.put, r.temy_nazvaniya, r.ne_pro_nas, r.ne_razobran, r.pomoshch_seychas, r.ushel, r.sut_kratko, r.syroe, "
    "       z.komu, z.staryj, z.status, z.srok, z.srok_polnyj, z.srok_upr, z.peredal, z.peredano_kommentarij, z.zakryl, z.avtor_dopisal, z.net_na_ploshchadke, "
    "       z.opublikovano_kogda, z.zakryto, "
    "       v.pl_data, v.pl_izmenen, v.bylo_zvezd, v.bylo_tekst, v.udalen_kogda, "
    f"      {metki.SQL_NOVYJ_OTZYV_AVTORA} AS novyj_otzyv_avtora "        # метка «Автор написал новый отзыв»
    "FROM otzyvy o "
    "LEFT JOIN zadachi z ON z.otzyv_id = o.id "
    "LEFT JOIN razbor r ON r.otzyv_id = o.id "
    "LEFT JOIN otvety v ON v.otzyv_id = o.id "
    "WHERE o.klinika_id = ? "
    "ORDER BY o.data DESC, o.id DESC"
)
MAKS_POISKA = 200


def _dlya_poiska(t) -> str:
    return re.sub(r"\s+", " ", str(t or "")).casefold().replace("ё", "е")


TEKST_KOROTKIJ = ZHDET_POLNOGO


def metka_korotkogo() -> dict:
    """Серая метка строки «Все отзывы»: короткий ответ опубликован, полный ещё нет."""
    return metki.bejdzh(TEKST_KOROTKIJ, "seryj")


TEKST_OTVET_PLOSHCHADKA = "Ответ на площадке"
# автор изменил отзыв после ответа клиники, прежней версии в базе нет - серая «Изменил отзыв» без оценок
TEKST_PISAL_SNOVA = izmeneniya.TEKST_IZMENIL


def metki_ploshchadki(status, zakryl, pl_data, data, pl_izmenen=None, izm=None) -> list[dict]:
    """Метки строки по ответу клиники на площадке: у закрытой задачи серая «Ответ на площадке» (у задачи, закрытой им,
    она вместо «Отвечено»), у открытой - серая «Прежний ответ ДД.ММ» и красная «Пациент написал снова после ответа
    клиники (дата)».

    izm - поля изменения отзыва (bylo_zvezd, bylo_tekst, zvezd, tekst, udalen_kogda; kabinet/izmeneniya.py): есть
    прежнее состояние - вместо общей красной метки метка вида изменения (izmeneniya.metki_izmeneniya: зелёная «Автор
    повысил оценку», красная «Автор понизил оценку», серые «Автор изменил отзыв» и «Правка отзыва после ответа»); «Отзыв
    удалён» - всегда, даже без ответа клиники."""
    izm_metki = izmeneniya.metki_izmeneniya(izm) if izm is not None else []
    udalen = [m for m in izm_metki if m["tekst"] == izmeneniya.TEKST_UDALEN]
    po_vidu = [m for m in izm_metki if m not in udalen]
    if not otvety_ploshchadki.data_dnya(pl_data):
        return udalen
    itog = list(udalen) + list(po_vidu)
    snova = otvety_ploshchadki.pisal_snova(data, pl_data, pl_izmenen)
    if snova and not po_vidu:
        itog.append(metki.bejdzh(TEKST_PISAL_SNOVA, "seryj"))      # оценка неизвестна - серая; дата - в карточке
    if status == "otvechena":
        itog.append(metki.bejdzh(TEKST_OTVET_PLOSHCHADKA, "seryj"))
    else:
        # у открытой задачи ответ на площадке - прежний (отзыв изменён после него и т.п.)
        itog.append(metki.bejdzh(metka_prezhnego_otveta(pl_data), "seryj"))
    return itog


TEKST_PREZHNIJ_OTVET = "Прежний ответ"


def metka_prezhnego_otveta(pl_data) -> str:
    """«Прежний ответ ДД.ММ» - дата ответа клиники на площадке (без даты - без неё)."""
    den = otvety_ploshchadki.data_dnya(pl_data)
    return f"{TEKST_PREZHNIJ_OTVET} {den[8:10]}.{den[5:7]}" if den else TEKST_PREZHNIJ_OTVET


def metka_otveta_ploshchadki(m: dict) -> bool:
    """Метка ответа клиники на площадке - «Ответ на площадке» или «Прежний ответ ДД.ММ»."""
    return m["tekst"] == TEKST_OTVET_PLOSHCHADKA or m["tekst"].startswith(TEKST_PREZHNIJ_OTVET)


def o_zakrytii(sost: str, r) -> dict | None:
    """Серая строка под закрытым отзывом: кто ответил и когда / ответ на площадке / «Закрыто без ответа: <причина>».

    sost - sostoyanie.sostoyanie задачи; открытая задача - None. r - поля: opublikovano_kogda, zakryto, zakryl, put,
    ne_pro_nas, v_otvet, v_tekst_admin, bylo_zvezd, zvezd, bylo_tekst, tekst.
    Вид в шаблоне _metki.html (ssylka): na_ploshchadke - «Ответ на площадке <дата>»; bez_otveta - «<bez_otveta_tekst>
    <дата>»; иначе - «опубликовано <дата>» и «ответил: <кто>»."""
    if sost not in sostoyanie.ZAKRYTYE:
        return None
    kogda = sroki.iz_iso(r["opublikovano_kogda"] or r["zakryto"])
    na_ploshchadke = sost == sostoyanie.OTVET_NA_PLOSHCHADKE
    if na_ploshchadke:          # ответ уже стоял на площадке: дата без часов, «кто» - не роль
        return {"na_ploshchadke": True, "bez_otveta": False, "bez_otveta_tekst": "", "otvetil": "",
                "opublikovano": format_daty(kogda.date().isoformat()) if kogda else ""}
    if sost == sostoyanie.ZAKRYT_BEZ_OTVETA:
        # причина - как в карточке: не про клинику / не жалоба (текста ответа нет), правка-опечатка, комментарий автора
        ne_nuzhen = (not (r["v_tekst_admin"] or r["v_otvet"] or "").strip()
                     and bool(r["ne_pro_nas"] or (r["put"] or "") in ("не про нас", "не жалоба")))
        tekst = izmeneniya.zakryto_bez_otveta(izmeneniya.prichina_zakrytiya(
            ne_nuzhen, r["put"], izmeneniya.vid_izmeneniya(r["bylo_zvezd"], r["zvezd"], r["bylo_tekst"], r["tekst"])))
        return {"na_ploshchadke": False, "bez_otveta": True, "bez_otveta_tekst": tekst, "otvetil": "",
                "opublikovano": _kogda(r["opublikovano_kogda"] or r["zakryto"])}
    return {"na_ploshchadke": False, "bez_otveta": False, "bez_otveta_tekst": "", "otvetil": r["zakryl"] or "",
            "opublikovano": _kogda(r["opublikovano_kogda"] or r["zakryto"])}


def _metka_statusa(z: dict) -> dict | None:
    """У кого отзыв и закрыт ли он - словами (страница «Все отзывы клиники»); состояние - sostoyanie.sostoyanie.
    «Ответ на площадке» - без метки здесь: вместо «Отвечено» её ставит metki_ploshchadki."""
    sost = sostoyanie.sostoyanie(z)
    if sost == sostoyanie.ZAKRYT_BEZ_OTVETA:
        return metki.bejdzh(izmeneniya.ZAKRYTO_BEZ_OTVETA, "seryj")        # не ответ
    if sost == sostoyanie.OTVECHEN:
        return metki.bejdzh("Отвечено", "seryj")
    if sost == sostoyanie.ZHDET_POLNOGO:
        return metka_korotkogo()
    if sost == sostoyanie.U_UPRAVLYAYUSHCHEGO:
        return metki.bejdzh(metki.TEKST_U_UPR, "seryj")
    return None


ZAKRYL_ADMINISTRATOR = "администратор"      # zadachi.zakryl, когда «Опубликовал» нажал администратор


def moj_otvet(z: dict) -> bool:
    """Переключатель «Только мои ответы»: отзыв, на который ответил сам администратор - задача закрыта его
    «Опубликовал» (zakryl «администратор»)."""
    return z.get("status") == "otvechena" and z.get("zakryl") == ZAKRYL_ADMINISTRATOR


@router.get("/otzyvy")
def otzyvy_kliniki(request: Request, q: str = "", period: str = "", s: str = "", po: str = "", moi: str = ""):
    """«Все отзывы клиники» администратора: любые отзывы своей клиники - в любом статусе
    и у любого хозяина (задачи управляющего, отвеченные); поиск одной строкой по имени автора и словам отзыва без учёта
    регистра. Как узнать, что это тот человек, решает клиника - кабинет даёт только поиск.
    Деление «Плохие» / «Хорошие» / «Прочие», по дате отзыва,
    фильтр дат «с … по …» (по умолчанию - последние 30 дней) и ссылка «за всё время»; кнопок периода нет; поиск - в
    выбранных датах.
"""
    sessiya = trebuetsya_rol(request, "administrator")
    seychas = obshchee.seychas()
    q = (q or "").strip()[:MAKS_POISKA]
    iskat = _dlya_poiska(q)
    tolko_moi = moi == "1"            # переключатель «Только мои ответы»
    ot, do, vybran = granicy_vse(period, s, po, seychas.date(), q)
    with soedinenie() as conn:
        rows = [dict(r) for r in conn.execute(ZAPROS_VSE_OTZYVY, (sessiya["klinika_id"],)).fetchall()]
    zapisi = []
    for z in rows:
        den = str(z["data"] or "")[:10]
        avtor = avtory.imya(z["avtor"], z["syroe"])      # otzyvy.avtor, запасной - razbor.syroe
        if tolko_moi and not moj_otvet(z):
            continue
        # «Только мои ответы» - как архив отвеченных: период по дню ответа (опубликовано, запасная - закрыто), по Алматы
        kogda_otveta = sroki.iz_iso(z["opublikovano_kogda"] or z["zakryto"]) if tolko_moi else None
        den_perioda = (kogda_otveta.astimezone(obshchee.TZ).date().isoformat() if kogda_otveta else "") if tolko_moi else den
        if tolko_moi and not den_perioda and (ot or do):
            continue
        if not v_granicah(den_perioda, ot, do) or not nashlos(iskat, avtor, z["tekst"]):
            continue
        stroka = metki.stroka_administratora(z, seychas, _tema(z))
        if tolko_moi:
            stroka["otvetil_kogda"] = _kogda(z["opublikovano_kogda"] or z["zakryto"])      # «ответил ДД.ММ ЧЧ:ММ»
        status = _metka_statusa(z)
        if status:
            stroka["metki"].append(status)
        pl = metki_ploshchadki(z["status"], z["zakryl"], z["pl_data"], z["data"], z["pl_izmenen"], z)
        if sostoyanie.sostoyanie(z) == sostoyanie.OTVECHEN:        # отвечен в кабинете - серая «Ответ на площадке» лишняя
            pl = [m for m in pl if m["tekst"] != TEKST_OTVET_PLOSHCHADKA]
        stroka["metki"].extend(pl)
        stroka["avtor"] = avtor
        stroka["demo"] = bool(z["demo"])
        zapisi.append({"put": z["put"], "status": z["status"], "zakryl": z["zakryl"], "den": den, "otzyv_id": z["otzyv_id"],
                       "stroka": stroka})
    vse = vse_kontekst("/otzyvy", zapisi, vybran, ot, do, q, False, "otzyvy",
                       samyj_rannij(str(z["data"] or "")[:10] for z in rows), seychas.date(), moi=tolko_moi)
    vse["pusto"] = "Ничего не найдено" if q else "Отзывов нет"
    if tolko_moi:
        vse["itogi_tekst"] += " (по дате ответа)"
    return shablony.TemplateResponse(request, "otzyvy_kliniki.html", {"sessiya": sessiya, "vse": vse, "q": q})


@router.post("/spisok/vzyat-eshche")
def vzyat_eshche(request: Request):
    sessiya = trebuetsya_rol(request, "administrator")
    with soedinenie() as conn:
        n = ochered.vydat_starye(conn, sessiya["klinika_id"], obshchee.seychas().date(), eshche=True)
    return RedirectResponse(f"/spisok?vzyato={n}", status_code=303)


def _data_iz_polya(znachenie) -> date | None:
    """Дата из поля type=date (ГГГГ-ММ-ДД); пусто или мусор -> None (ввод в SQL не попадает)."""
    try:
        return date.fromisoformat(str(znachenie or "").strip()[:10])
    except ValueError:
        return None


def _granicy(periody, po_umolchaniyu: str, period, s, po, segodnya: date) -> tuple[date | None, date | None, str]:
    ot, do = _data_iz_polya(s), _data_iz_polya(po)
    if ot or do:
        if ot and do and ot > do:
            ot, do = do, ot
        return ot, do, ""
    kod = period if period in {p[0] for p in periody} else po_umolchaniyu
    dnej = next(p[2] for p in periody if p[0] == kod)
    # N дней - ровно N календарных дней, сегодня включительно
    return (None if dnej is None else segodnya - timedelta(days=dnej - 1)), (None if dnej is None else segodnya), kod


# ---------- «Все отзывы клиники» обеих ролей: «Без ответа» / «Отвеченные»,
# в каждой - «Плохие» / «Хорошие» / «Прочие»; фильтр по дате отзыва, поиск ----------

# кнопки периода «Всех отзывов» обеих ролей (над полями дат «с … по …»)
PERIODY_VSE = (("nedelya", "Неделя", 7), ("mesyac", "Месяц", 30), ("kvartal", "Квартал", 90), ("god", "Год", 365),
               ("vse", "Всё время", None))
PERIOD_VSE_PO_UMOLCHANIYU = "mesyac"   # по умолчанию - 30 дней назад от сегодня, чтобы сразу что-то показывалось


def granicy_vse(period, s, po, segodnya: date, q: str = "") -> tuple[date | None, date | None, str]:
    """Границы по дате отзыва: свои даты важнее; period=vse - ссылка «за всё время» (без границ); иначе - последние 30
    дней до сегодня.

    Кнопок периода на странице нет, поля дат всегда заполнены и поиск ищет в выбранных
    датах (q не расширяет период сам). Старый отзыв находится через «за всё время» - она сохраняет поиск."""
    if period != "vse":
        period = PERIOD_VSE_PO_UMOLCHANIYU if period not in {p[0] for p in PERIODY_VSE} else period
    return _granicy(PERIODY_VSE, PERIOD_VSE_PO_UMOLCHANIYU, period, s, po, segodnya)


def samyj_rannij(dni) -> date | None:
    """Самая ранняя дата отзыва (ГГГГ-ММ-ДД) из списка; пустые и мусор пропускаются."""
    daty = [d for d in (_data_iz_polya(x) for x in dni if x) if d]
    return min(daty) if daty else None


def v_granicah(den: str, ot: date | None, do: date | None) -> bool:
    """den - ГГГГ-ММ-ДД даты отзыва; границы включительно."""
    return not ((ot and den < ot.isoformat()) or (do and den > do.isoformat()))


def nashlos(iskat: str, avtor, tekst) -> bool:
    return not iskat or iskat in _dlya_poiska(avtor) or iskat in _dlya_poiska(tekst)


def razlozhit_vse(zapisi: list[dict]) -> list[dict]:
    """Части «Без ответа» / «Идёт разбор» / «Отвеченные» («Идёт разбор» - отзыв
    с опубликованным коротким ответом; отвечено - задача «отвечена»), в каждой - «Плохие» и «Хорошие» (всегда) и
    «Прочие» (не жалоба, не про нас, без разбора - если есть). Внутри - по дате отзыва, новые сверху.

    zapisi: {"put", "status", "den", "otzyv_id", "stroka"}.
"""
    chasti = []
    # одно правило с графиком «Отзывы по неделям» (sostoyanie.sostoyanie, как svodka.otvechen,
    # svodka.idet_razbor). Закрытые без ответа - своя часть «Закрыто без ответа», не «Отвеченные» (на графике - тоже
    # отдельная часть; «Ждёт полного ответа» на графике входит в «Отвечено», здесь - своя часть)
    chasti_sostoyanij = {sostoyanie.ZAKRYT_BEZ_OTVETA: "zakryto-bez-otveta", sostoyanie.OTVECHEN: "otvechennye",
                         sostoyanie.OTVET_NA_PLOSHCHADKE: "otvechennye", sostoyanie.ZHDET_POLNOGO: "idet-razbor"}

    def chast(z) -> str:
        return chasti_sostoyanij.get(sostoyanie.sostoyanie(z), "bez-otveta")
    for kod, nazvanie in (("bez-otveta", "Без ответа"), ("idet-razbor", ZHDET_POLNOGO), ("otvechennye", "Отвеченные"),
                          ("zakryto-bez-otveta", izmeneniya.ZAKRYTO_BEZ_OTVETA)):
        svoi = sorted((z for z in zapisi if chast(z) == kod),
                      key=lambda z: (z["den"] or "", z["otzyv_id"]), reverse=True)
        plohie = [z["stroka"] for z in svoi if vid_otzyva(z["put"]) == "plohoj"]
        horoshie = [z["stroka"] for z in svoi if vid_otzyva(z["put"]) == "horoshij"]
        prochie = [z["stroka"] for z in svoi if vid_otzyva(z["put"]) == "prochij"]
        gruppy = [{"kod": "plohie", "nazvanie": "Плохие", "stroki": plohie},
                  {"kod": "horoshie", "nazvanie": "Хорошие", "stroki": horoshie}]
        if prochie:
            gruppy.append({"kod": "prochie", "nazvanie": "Прочие", "stroki": prochie})
        chasti.append({"kod": kod, "nazvanie": nazvanie, "chislo": len(svoi), "gruppy": gruppy})
    return chasti


def itogi_tekst(ot: date | None, do: date | None, n: int) -> str:
    """«С 03.11.2026 по 02.12.2026 найдено: 24» - из выбранных дат; одна граница - «с …» или
    «по …»; без дат - «Найдено: N»."""
    chasti = ([f"с {ot.strftime('%d.%m.%Y')}"] if ot else []) + ([f"по {do.strftime('%d.%m.%Y')}"] if do else [])
    tekst = (" ".join(chasti) + " найдено: " if chasti else "найдено: ") + str(n)
    return tekst[:1].upper() + tekst[1:]


def vse_kontekst(action: str, zapisi: list[dict], vybran: str, ot, do, q: str, galochki: bool, id_spiska: str,
                 rannij: date | None = None, segodnya: date | None = None, moi: bool | None = None) -> dict:
    """Данные шаблона _vse_otzyvy.html: кнопки периода (PERIODY_VSE; помнят поиск и «Только мои ответы»), поля дат (всегда заполнены: при «Всё время» - от самого раннего отзыва клиники
    rannij до сегодня), части и общее число. moi - переключатель «Только мои ответы» (None - его нет, у управляющего)."""
    if vybran == "vse":
        ot, do = ot or rannij, do or segodnya
    hvost = {**({"q": q} if q else {}), **({"moi": "1"} if moi else {})}
    knopki = [{"kod": k, "nazvanie": n, "vybran": k == vybran, "url": action + "?" + urlencode({"period": k, **hvost})}
              for k, n, _ in PERIODY_VSE]
    url_vse_vremya = action + "?" + urlencode({"period": "vse", **hvost})
    return {"action": action, "q": q, "s": ot.isoformat() if ot else "", "url_vse_vremya": url_vse_vremya,
            "knopki": knopki, "moi": moi,
            "itogi_tekst": itogi_tekst(ot, do, len(zapisi)),
            "po": do.isoformat() if do else "", "chasti": razlozhit_vse(zapisi), "vsego": len(zapisi),
            "vybran": vybran, "izmeneno": bool(q) or bool(moi) or vybran != PERIOD_VSE_PO_UMOLCHANIYU,
            "galochki": galochki, "id": id_spiska,
            # у управляющего (он же - с галочками) части и группы свёрнуты
            "svernuto": galochki}


@router.get("/otvechennye")
def otvechennye(request: Request, period: str = "", s: str = "", po: str = "", q: str = ""):
    """Старый адрес архива отвеченных (закладки, ссылки): отдельной страницы нет ни у одной роли - ведёт во «Все отзывы»,
    период (если такой есть у «Всех отзывов»), даты и поиск переносятся. Администратору - с «Только мои ответы»; у
    управляющего этого переключателя нет - его «Все отзывы клиники» (/upravlyayushchij/vse)."""
    sessiya = trebuetsya_rol(request, "administrator", "upravlyayushchij")
    upravlyayushchij = sessiya["rol"] == "upravlyayushchij"
    parametry = {**({} if upravlyayushchij else {"moi": "1"}),
                 **({"period": period} if period in {p[0] for p in PERIODY_VSE} else {}),
                 **({"s": s} if s else {}), **({"po": po} if po else {}), **({"q": q} if q else {})}
    adres = "/upravlyayushchij/vse" if upravlyayushchij else "/otzyvy"
    return RedirectResponse(adres + ("?" + urlencode(parametry) if parametry else ""), status_code=303)


