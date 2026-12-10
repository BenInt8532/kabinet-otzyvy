"""Данные блока «Важное сейчас» экрана управляющего.

Окно данных - 12 месяцев (работаем только с отзывами за год). Время берётся только вызовом obshchee.seychas() (в тестах
подменяется). Все запросы параметризованы и фильтруются по klinika_id.
"""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import timedelta
from pathlib import Path

from . import izmeneniya, metki, nastrojki, obshchee, ochered, sostoyanie, sroki

OKNO_DANNYH_MES = 12      # данные только за последние 12 месяцев
POMOSHCH_POKAZ_DNEJ = 7   # сколько дней держать закрытое срочное и опасное в блоке «выполнено» (неделю)

# коды видов опасности цепочки -> русские названия (как VID_RU в konvejer_a2_v3.py, строка 75)
VIDY_OPASNOSTI = {
    "vred": "вред здоровью",
    "ugroza": "угроза",
    "soglasie": "без согласия",
    "chek": "махинации с оплатой",
    "sterilnost": "стерильность",
}

DLINA_OPASNOGO = 200      # знаков начала текста у опасного отзыва
DLINA_PEREDANNOGO = 120   # знаков начала текста у переданного администратором
KTO = {"administrator": "администратор", "upravlyayushchij": "управляющий"}

# файл таблицы читается один раз на путь: {путь: первая заготовка короткого ответа}
_ZAGOTOVKI: dict[str, str] = {}


def _pervaya_zagotovka() -> str:
    put = nastrojki.poluchit().tablica
    klyuch = str(put)
    if klyuch not in _ZAGOTOVKI:
        try:
            korotkie = json.loads(Path(put).read_text(encoding="utf-8")).get("korotkij_otvet") or []
            _ZAGOTOVKI[klyuch] = str(korotkie[0]) if korotkie else ""
        except (OSError, ValueError, AttributeError, IndexError):
            _ZAGOTOVKI[klyuch] = ""
    return _ZAGOTOVKI[klyuch]


def korotkij_otvet(stroka) -> str:
    """Готовый короткий ответ опасному: правка администратора, иначе ответ цепочки, иначе заготовка таблицы + подпись."""
    for pole in ("tekst_admin", "otvet"):
        tekst = (stroka[pole] or "").strip()
        if tekst:
            return tekst
    zagotovka = _pervaya_zagotovka()
    podpis = (stroka["podpis"] or "").strip()
    return zagotovka + ("\n\n" + podpis if zagotovka and podpis else podpis)


def _nachalo(tekst, dlina: int) -> str:
    t = re.sub(r"\s+", " ", tekst or "").strip()
    return t if len(t) <= dlina else t[:dlina].rstrip() + "…"


def _vidy(znachenie) -> list[str]:
    try:
        kody = json.loads(znachenie or "[]")
    except (TypeError, ValueError):
        return []
    if not isinstance(kody, list):
        return []
    return [VIDY_OPASNOSTI.get(str(k), str(k)) for k in kody if k]


def _kogda(iso) -> str:
    d = sroki.iz_iso(iso)
    return d.strftime("%d.%m %H:%M") if d else ""


def napominanie(novyj, data, seychas) -> tuple[str, str]:
    """Напоминание у опасного без ответа -> (текст, css-класс).

    У нового окно первых суток длится до конца следующего календарного дня после даты отзыва;
    у управляющего жёсткого срока нет, поэтому слова «просрочено» нет: «Желательно до ДД.ММ» (до даты и после); у
    старого - «Без срока».
"""
    d = sroki.v_datu(data)
    if not novyj or d is None:
        return sroki.BEZ_SROKA, "metka"
    konec = sroki.konec_dnya(d + timedelta(days=1))
    # сроки управляющего - рекомендации, «срок ответа вышел» не пишется: серая
    # рекомендация и до, и после даты
    return sroki.zhelatelno_do(konec), "metka-srok"


def opasnyj_bez_otveta(status, komu, peredal, razbor_komu) -> bool:
    """Опасный отзыв без ответа - одно правило для «Требует вашего внимания» и плитки «Опасных без ответа».

    Опасный - по маршруту цепочки (razbor.komu «управляющий»; у задачи управляющего без разбора - тоже, как в карточке);
    грубость и «к руководству» у управляющего - не опасные. Считается и свой, и переданный управляющим администратору,
    пока на него нет ответа.
"""
    if status not in obshchee.OTKRYTYE:
        return False
    if komu == "upravlyayushchij":
        return razbor_komu in ("upravlyayushchij", None)
    return komu == "administrator" and peredal == "управляющий" and razbor_komu == "upravlyayushchij"


def _opasnye(conn: sqlite3.Connection, klinika_id: int, nachalo: str, seychas) -> list[dict]:
    rows = conn.execute(
        "SELECT o.id AS otzyv_id, o.data AS data, o.zvezd AS zvezd, o.ploshchadka AS ploshchadka, o.tekst AS tekst, "
        "       o.novyj AS novyj, r.opasnyj AS opasnyj, v.otvet AS otvet, v.tekst_admin AS tekst_admin, k.podpis AS podpis, "
        "       z.komu AS komu, z.status AS status, z.srok AS srok, z.srok_polnyj AS srok_polnyj, z.peredal AS peredal, "
        "       z.peredano_kogda AS peredano_kogda, r.komu AS razbor_komu, "
        # «открыты снова» - управляющий нажал «Открыть снова» (журнал otkryl_snova)
        "       (SELECT 1 FROM zhurnal j WHERE j.otzyv_id = o.id AND j.klinika_id = z.klinika_id "
        "        AND j.deystvie = 'otkryl_snova' LIMIT 1) AS otkryt_snova, "
        + metki.polya_sql(conn) + " "
        "FROM zadachi z "
        "JOIN otzyvy o ON o.id = z.otzyv_id "
        "JOIN kliniki k ON k.id = z.klinika_id "
        "LEFT JOIN razbor r ON r.otzyv_id = o.id "
        "LEFT JOIN otvety v ON v.otzyv_id = o.id "
        # отзыв без даты (цепочка не дала дату) не теряется: опасный без даты всё равно в «Ответить»
        "WHERE z.klinika_id = ? AND z.status IN (?, ?) AND (o.data >= ? OR COALESCE(o.data, '') = '') AND ("
        "      z.komu = 'upravlyayushchij' "
        "   OR (z.komu = 'administrator' AND z.peredal = 'управляющий' AND r.komu = 'upravlyayushchij')) "
        "ORDER BY o.novyj DESC, o.data DESC, o.id DESC",
        (klinika_id, *obshchee.OTKRYTYE, nachalo)).fetchall()
    rezultat = []
    for r in rows:
        peredan = r["komu"] == "administrator"        # передал управляющий: ход у администратора
        e = {
            "otzyv_id": r["otzyv_id"],
            "data": obshchee.format_daty(r["data"]),
            "zvezd": r["zvezd"],
            "zvezdy": "★" * (r["zvezd"] or 0),
            "ploshchadka": r["ploshchadka"],
            "vidy": _vidy(r["opasnyj"]),
            "nachalo": _nachalo(r["tekst"], DLINA_OPASNOGO),
            "otvet": korotkij_otvet(r),
            "peredan": peredan,
            "status": r["status"],
            "stroka_upr": metki.stroka(r, seychas),
            # для частей подписи «Ответить»: причины копии (grubost, rukovodstvo) и «Открыть снова»
            "kody": metki._kody(r["m_kopiya_upr"]),
            "otkryt_snova": bool(r["otkryt_snova"]),
        }
        # задача управляющего не опасная (грубость, «к руководству»): срока нет - «без срока»
        e["opasnyj"] = opasnyj_bez_otveta(r["status"], r["komu"], r["peredal"], r["razbor_komu"])     # то же, что плитка (M-5)
        if peredan or not e["opasnyj"]:
            if peredan:
                e["peredano_kogda"] = _kogda(r["peredano_kogda"])
            e["srok_tekst"], e["srok_klass"] = (ochered.metka_sroka(
                {"srok": r["srok"], "srok_polnyj": r["srok_polnyj"], "status": r["status"], "staryj": 0}, seychas)
                if r["srok"] else (sroki.BEZ_SROKA, "metka"))
        else:
            e["napominanie"], e["napominanie_klass"] = napominanie(r["novyj"], r["data"], seychas)
        rezultat.append(e)
    return rezultat


def _u_admina(stroka: dict) -> dict:
    """«Нужна срочная помощь» у управляющего (строка для сведения под «Ответить») - задача администратора: метка «У
    администратора». Если управляющий сам передал её администратору, уже стоит «Передан администратору» - второй не
    нужно."""
    return stroka if stroka.get("peredan_admin") else {**stroka, "u_admina": True}


def _pomoshch_seychas(conn: sqlite3.Connection, klinika_id: int, nachalo: str, seychas) -> list[dict]:
    """Новые отзывы с пометкой «нужна помощь сейчас», на которые администратор ещё не ответил.

    Отвеченные уходят в блок «Важное за неделю - выполнено». Задачи со статусом «передана» сюда не берём: они уже в
    «Переданы администратором», ход у управляющего. Опасные по происхождению идут только в «Опасные».
"""
    rows = conn.execute(
        "SELECT o.id AS otzyv_id, o.data AS data, o.zvezd AS zvezd, o.ploshchadka AS ploshchadka, o.tekst AS tekst, "
        "       z.status AS status, z.srok AS srok, z.srok_polnyj AS srok_polnyj, " + metki.polya_sql(conn) + " "
        "FROM zadachi z "
        "JOIN otzyvy o ON o.id = z.otzyv_id "
        "JOIN razbor r ON r.otzyv_id = o.id "
        "WHERE z.klinika_id = ? AND o.novyj = 1 AND r.pomoshch_seychas = 1 AND COALESCE(r.komu, '') <> 'upravlyayushchij' "
        "  AND z.status IN (?, ?) AND (o.data >= ? OR COALESCE(o.data, '') = '') "      # без даты - не теряется (M-3)
        "ORDER BY o.data DESC, o.id DESC",
        (klinika_id, *obshchee.OTKRYTYE, nachalo)).fetchall()
    rezultat = []
    for r in rows:
        srok_tekst, srok_klass = ochered.metka_sroka(
            {"srok": r["srok"], "srok_polnyj": r["srok_polnyj"], "status": r["status"], "staryj": 0,
             "pomoshch_seychas": 1}, seychas)
        rezultat.append({
            "otzyv_id": r["otzyv_id"],
            "data": obshchee.format_daty(r["data"]),
            "zvezdy": "★" * (r["zvezd"] or 0),
            "ploshchadka": r["ploshchadka"],
            "nachalo": _nachalo(r["tekst"], DLINA_OPASNOGO),
            "srok_tekst": srok_tekst,
            "srok_klass": srok_klass,
            "komu": r["m_komu"],
            "stroka_upr": _u_admina(metki.stroka(r, seychas)),
        })
    return rezultat


# отвеченные «для сведения»: та же неделя и те же условия, что у блока «Выполнено важное за неделю»
# (_vypolneno_za_nedelyu): статус otvechena, опубликовано за последние POMOSHCH_POKAZ_DNEJ дней, ответ не с площадки
_USLOVIE_SROCHNYJ = ("o.novyj = 1 AND r.pomoshch_seychas = 1 AND COALESCE(r.komu, '') <> 'upravlyayushchij' "
                     "AND z.komu = 'administrator'")
_USLOVIE_PEREDAN_OPASNYJ = "z.komu = 'administrator' AND z.peredal = 'управляющий' AND r.komu = 'upravlyayushchij'"


def _otvecheny_za_nedelyu(conn: sqlite3.Connection, klinika_id: int, nachalo: str, seychas, uslovie: str) -> list[dict]:
    """Строки (как в «Ответить») отзывов, закрытых ответом за последние POMOSHCH_POKAZ_DNEJ дней, с условием uslovie
    (одна из констант выше - из кода, не из запроса)."""
    granica = seychas - timedelta(days=POMOSHCH_POKAZ_DNEJ)
    rows = conn.execute(
        "SELECT o.id AS otzyv_id, z.opublikovano_kogda AS opublikovano_kogda, " + metki.polya_sql(conn) + " "
        "FROM zadachi z "
        "JOIN otzyvy o ON o.id = z.otzyv_id "
        "LEFT JOIN razbor r ON r.otzyv_id = o.id "
        "WHERE z.klinika_id = ? AND z.status = 'otvechena' AND z.opublikovano_kogda IS NOT NULL AND o.data >= ? "
        "  AND COALESCE(z.zakryl, '') <> 'ploshchadka' AND " + uslovie + " "
        "ORDER BY o.data DESC, o.id DESC",
        (klinika_id, nachalo)).fetchall()
    stroki = []
    for r in rows:
        kogda = sroki.iz_iso(r["opublikovano_kogda"])
        if kogda is not None and kogda >= granica:
            stroki.append({"otzyv_id": r["otzyv_id"], "stroka_upr": metki.stroka(r, seychas)})
    return stroki


def _dlya_svedeniya(ne_otvecheny: list[dict], otvecheny: list[dict]) -> dict:
    """Строка «для сведения» под подписью «Ответить»: всего, ответил, ещё нет, строки списка (одна на отзыв) и
    stroki_bez_otveta - только отзывы ещё без ответа (их число - в строке на экране)."""
    return {"vsego": len(otvecheny) + len(ne_otvecheny), "otvetil": len(otvecheny), "eshche_net": len(ne_otvecheny),
            "stroki": _vnimanie(ne_otvecheny, otvecheny), "stroki_bez_otveta": _vnimanie(ne_otvecheny)}


def _vid_vypolnennogo(r) -> str:
    """Что за важная задача закрыта: опасный, грубость, к руководству (задачи управляющего), нужна помощь сейчас."""
    if r["razbor_komu"] == "upravlyayushchij":
        return "опасный"
    kody = metki._kody(r["kopiya_upr"])
    if r["komu"] == "upravlyayushchij" and "grubost" in kody:
        return "грубость"
    if r["komu"] == "upravlyayushchij" and "rukovodstvo" in kody:
        return "к руководству"
    return "нужна срочная помощь" if r["pomoshch_seychas"] else "задача управляющего"


def _vypolneno_za_nedelyu(conn: sqlite3.Connection, klinika_id: int, nachalo: str, seychas) -> list[dict]:
    """Важное, закрытое за последние POMOSHCH_POKAZ_DNEJ дней: кто, когда, каким текстом.

    Важное - все задачи управляющего (опасные, грубость, «к руководству») и «нужна помощь сейчас». Опасный, переданный
    администратору и закрытый им, тоже здесь (маршрут цепочки).
"""
    granica = seychas - timedelta(days=POMOSHCH_POKAZ_DNEJ)
    rows = conn.execute(
        "SELECT o.id AS otzyv_id, o.data AS data, o.zvezd AS zvezd, o.ploshchadka AS ploshchadka, o.tekst AS tekst, "
        "       z.komu AS komu, z.opublikovano_kogda AS opublikovano_kogda, z.zakryl AS zakryl, "
        "       r.komu AS razbor_komu, r.kopiya_upr AS kopiya_upr, r.pomoshch_seychas AS pomoshch_seychas, "
        "       v.otvet AS otvet, v.tekst_admin AS tekst_admin "
        "FROM zadachi z "
        "JOIN otzyvy o ON o.id = z.otzyv_id "
        "LEFT JOIN razbor r ON r.otzyv_id = o.id "
        "LEFT JOIN otvety v ON v.otzyv_id = o.id "
        "WHERE z.klinika_id = ? AND z.status = 'otvechena' AND z.opublikovano_kogda IS NOT NULL AND o.data >= ? "
        "  AND COALESCE(z.zakryl, '') <> 'ploshchadka' "          # ответ, уже стоявший на площадке, - не «выполнено» в кабинете"
        "  AND (r.komu = 'upravlyayushchij' OR z.komu = 'upravlyayushchij' "
        "       OR (o.novyj = 1 AND r.pomoshch_seychas = 1))",
        (klinika_id, nachalo)).fetchall()
    otvecheno = []
    for r in rows:
        kogda = sroki.iz_iso(r["opublikovano_kogda"])
        if kogda is None or kogda < granica:
            continue
        otvecheno.append((kogda, r["otzyv_id"], {
            "otzyv_id": r["otzyv_id"],
            "vid": _vid_vypolnennogo(r),
            "data": obshchee.format_daty(r["data"]),
            "zvezdy": "★" * (r["zvezd"] or 0),
            "ploshchadka": r["ploshchadka"],
            "nachalo": _nachalo(r["tekst"], DLINA_OPASNOGO),
            "kto": r["zakryl"] or "",
            "kogda": kogda.strftime("%d.%m %H:%M"),
            "otvet": (r["tekst_admin"] or r["otvet"] or "").strip(),
        }))
    otvecheno.sort(key=lambda t: (t[0], t[1]), reverse=True)
    return [e for _, _, e in otvecheno]


def _peredany_admin(conn: sqlite3.Connection, klinika_id: int, seychas) -> list[dict]:
    rows = conn.execute(
        "SELECT o.id AS otzyv_id, o.data AS data, o.zvezd AS zvezd, o.ploshchadka AS ploshchadka, o.tekst AS tekst, "
        "       z.peredal AS peredal, z.peredano_kogda AS peredano_kogda, z.peredano_kommentarij AS peredano_kommentarij, "
        "       z.korotkij_opublikovan_kogda AS korotkij_kogda, "
        + metki.polya_sql(conn) + " "
        "FROM zadachi z JOIN otzyvy o ON o.id = z.otzyv_id LEFT JOIN razbor r ON r.otzyv_id = o.id "
        "WHERE z.klinika_id = ? AND z.status = 'peredana' "
        "ORDER BY z.peredano_kogda DESC, o.id DESC",
        (klinika_id,)).fetchall()
    return [{
        "otzyv_id": r["otzyv_id"],
        "data": obshchee.format_daty(r["data"]),
        "zvezd": r["zvezd"],
        "zvezdy": "★" * (r["zvezd"] or 0),
        "ploshchadka": r["ploshchadka"],
        "nachalo": _nachalo(r["tekst"], DLINA_PEREDANNOGO),
        "peredal": KTO.get(r["peredal"] or "", r["peredal"] or "администратор"),
        "kogda": _kogda(r["peredano_kogda"]),
        "pochemu": r["peredano_kommentarij"] or "",
        "korotkij": bool(r["korotkij_kogda"]),          # администратор дал короткий ответ и передал
        "stroka_upr": metki.stroka(r, seychas),
    } for r in rows]


def _vnimanie(*spiski: list[dict]) -> list[dict]:
    """Одна строка списка «Требует вашего внимания» на отзыв (опасные, «нужна помощь сейчас», переданные), по порядку метки."""
    uvideli: set[int] = set()
    stroki = []
    for spisok in spiski:
        for e in spisok:
            if e["otzyv_id"] not in uvideli:
                uvideli.add(e["otzyv_id"])
                stroki.append(e["stroka_upr"])
    return metki.sortirovat(stroki)


def vazhnoe_seychas(conn: sqlite3.Connection, klinika_id: int) -> dict:
    """-> «Требует вашего внимания»: opasnye, pomoshch_seychas, peredany_admin и vnimanie (одна строка на отзыв, со
    метками управляющего); «Важное за неделю - выполнено»: vypolneno_nedelya."""
    seychas = obshchee.seychas()
    nachalo = sroki.minus_mesyacy(seychas.date(), OKNO_DANNYH_MES).isoformat()
    zadachi_upr = _opasnye(conn, klinika_id, nachalo, seychas)
    # своя задача управляющего с опубликованным коротким ответом требует внимания: не в «Ответить», а отдельной частью
    # «Идёт разбор — нужен полный ответ» (без срока: у управляющего сроков нет)
    def zhdet_polnogo(e) -> bool:
        return sostoyanie.sostoyanie(e) == sostoyanie.ZHDET_POLNOGO and not e["peredan"]
    idet_razbor = [e for e in zadachi_upr if zhdet_polnogo(e)]
    zadachi_upr = [e for e in zadachi_upr if not zhdet_polnogo(e)]
    # опасные - отдельно; грубость и «к руководству» управляющего - свои задачи, тоже в «Требует внимания»
    opasnye = [e for e in zadachi_upr if e["opasnyj"]]
    svoi = [e for e in zadachi_upr if not e["opasnyj"]]
    pomoshch = _pomoshch_seychas(conn, klinika_id, nachalo, seychas)
    peredany = _peredany_admin(conn, klinika_id, seychas)
    # администратор дал короткий ответ и передал - у управляющего тоже «Идёт разбор — нужен полный ответ»
    idet_razbor += [e for e in peredany if e["korotkij"]]
    peredany = [e for e in peredany if not e["korotkij"]]
    # «Ответить» - только то, на что отвечает управляющий: свои опасные, грубость, «просят руководство», открытые снова и
    # переданные ему администратором. Срочные у администратора и опасные, которые управляющий сам передал
    # администратору, - не в «Ответить», а отдельными строками для сведения (ход у администратора)
    opasnye_svoi = [e for e in opasnye if not e["peredan"]]
    opasnye_peredany = [e for e in opasnye if e["peredan"]]
    srochnye = [e for e in pomoshch if e["komu"] == "administrator"]
    return {
        "opasnye": opasnye,
        "zadachi_upr": svoi,
        "pomoshch_seychas": pomoshch,
        "peredany_admin": peredany,
        "vnimanie": _vnimanie(opasnye_svoi, svoi, peredany),
        "srochnye_u_admina": _dlya_svedeniya(
            srochnye, _otvecheny_za_nedelyu(conn, klinika_id, nachalo, seychas, _USLOVIE_SROCHNYJ)),
        "opasnye_u_admina": _dlya_svedeniya(
            opasnye_peredany, _otvecheny_za_nedelyu(conn, klinika_id, nachalo, seychas, _USLOVIE_PEREDAN_OPASNYJ)),
        "idet_razbor": metki.sortirovat([e["stroka_upr"] for e in idet_razbor]),
        "vypolneno_nedelya": _vypolneno_za_nedelyu(conn, klinika_id, nachalo, seychas),
        # «Удалено с площадки за 7 дней: N (плохих X, хороших Y)» - только при N > 0
        "udaleno_nedelya": izmeneniya.udaleno_za_nedelyu(conn, klinika_id, seychas),
    }
