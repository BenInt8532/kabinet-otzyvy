"""Цифры и списки нижней части экрана управляющего: период, темы, ушедшие.

Правила:
- период - последние 30 / 90 / 365 дней до сегодняшнего дня включительно, недели нет;
  сравнения с прошлым периодом нет; дальше 12 месяцев не смотрим;
- «плохой» отзыв = razbor.put начинается с «плохой» (в том числе «плохой — ОПАСНЫЙ»);
- демо-отзывы (otzyvy.demo = 1) считаются как обычные, но на экране помечены; число демо за период выводится отдельной
  строкой;
- время - только obshchee.seychas() (в тестах подменяется); запросы параметризованы и всегда с klinika_id.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import statistics
import sys
from datetime import date, timedelta

from . import izmeneniya, metki, obshchee, ochered, sostoyanie, sroki, svyaz, vazhnoe
from .vazhnoe import OKNO_DANNYH_MES

# (код, подпись переключателя, дней): окна скользящие
PERIODY = (("mesyac", "Месяц", 30), ("kvartal", "Квартал", 90), ("god", "Год", 365))
PERIOD_PO_UMOLCHANIYU = "mesyac"

TEMA_NE_OPREDELENA = "Тема не определена"
DLINA_NACHALA = 120       # знаков начала текста в строках списков


# ---------- вспомогательное ----------

def procent(x: int, y: int):
    """Целый процент (обычное округление, 0,5 вверх); знаменатель 0 -> None."""
    return None if not y else (200 * x + y) // (2 * y)


def _spisok(znachenie) -> list:
    """JSON-список из текстового поля; битый, пустой или не список -> []."""
    try:
        r = json.loads(znachenie or "[]")
    except (TypeError, ValueError):
        return []
    return r if isinstance(r, list) else []


def _razbor_zapisi(syroe) -> dict:
    """syroe["razbor"] как словарь; иначе пустой."""
    try:
        r = json.loads(syroe or "{}")
    except (TypeError, ValueError):
        return {}
    r = r.get("razbor") if isinstance(r, dict) else None
    return r if isinstance(r, dict) else {}


def nachalo_teksta(tekst, dlina: int = DLINA_NACHALA) -> str:
    t = re.sub(r"\s+", " ", tekst or "").strip()
    return t if len(t) <= dlina else t[:dlina].rstrip() + "…"


def _vybrat_period(kod) -> tuple[str, str, int]:
    for p in PERIODY:
        if p[0] == kod:
            return p
    return next(p for p in PERIODY if p[0] == PERIOD_PO_UMOLCHANIYU)


def _est_demo(conn: sqlite3.Connection) -> bool:
    return "demo" in {r[1] for r in conn.execute("PRAGMA table_info(otzyvy)")}


def _zagruzit(conn: sqlite3.Connection, klinika_id: int, s_kakogo: date, po_kakoe: date) -> list[dict]:
    """Отзывы клиники с датой от s_kakogo до po_kakoe включительно, с разбором и задачей. Дата отзыва - первые 10 знаков."""
    demo = "o.demo" if _est_demo(conn) else "0"      # выражение - константа кода, не ввод
    pohvala = ("r.temy_pohvaly" if "temy_pohvaly" in {r[1] for r in conn.execute("PRAGMA table_info(razbor)")}
               else "NULL")                          # выражение - константа кода, не ввод
    seychas = obshchee.seychas()
    rows = conn.execute(
        f"SELECT o.id AS otzyv_id, substr(o.data, 1, 10) AS den, o.zvezd AS zvezd, o.tekst AS tekst, "
        f"       o.novyj AS novyj, o.sozdano AS sozdano, {demo} AS demo, "
        "       r.put AS put, r.temy AS temy, r.temy_nazvaniya AS temy_nazvaniya, r.opasnyj AS opasnyj, "
        "       r.ushel AS ushel, r.predlozhenie AS predlozhenie, r.syroe AS syroe, r.kopiya_upr AS kopiya_upr, "
        f"       {pohvala} AS temy_pohvaly, "
        f"       z.status AS status, z.komu AS komu, z.zakryl AS zakryl, {metki.polya_sql(conn)} "      # поля меток управляющего: константы кода
        "FROM otzyvy o LEFT JOIN razbor r ON r.otzyv_id = o.id LEFT JOIN zadachi z ON z.otzyv_id = o.id "
        "WHERE o.klinika_id = ? AND substr(o.data, 1, 10) >= ? AND substr(o.data, 1, 10) <= ? "
        "ORDER BY o.data DESC, o.id DESC",
        (klinika_id, s_kakogo.isoformat(), po_kakoe.isoformat())).fetchall()
    itog = []
    for r in rows:
        put = r["put"] or ""
        temy = [str(t) for t in _spisok(r["temy"]) if t]
        nazvaniya = [str(n) for n in _spisok(r["temy_nazvaniya"])]
        itog.append({
            "otzyv_id": r["otzyv_id"], "den": r["den"], "data": obshchee.format_daty(r["den"]),
            "zvezd": r["zvezd"], "zvezdy": "★" * (r["zvezd"] or 0), "tekst": r["tekst"] or "",
            "nachalo": nachalo_teksta(r["tekst"]), "demo": bool(r["demo"]),
            "plohoj": put.startswith("плохой"), "horoshij": put.startswith("хороший"),
            "temy": temy, "nazvaniya": nazvaniya, "opasnyj": [str(o) for o in _spisok(r["opasnyj"])],
            "ushel": bool(r["ushel"]), "predlozhenie": bool(r["predlozhenie"]),
            "razbor": _razbor_zapisi(r["syroe"]), "status": r["status"], "komu": r["komu"], "zakryl": r["zakryl"],
            "kody": [str(k) for k in _spisok(r["kopiya_upr"])],      # причины копии управляющему («Кого ругают»)
            "temy_pohvaly": [str(k) for k in _spisok(r["temy_pohvaly"]) if k],   # темы похвалы v3
            "ui": metki.stroka(r, seychas),          # метки управляющего и «про что»
        })
    return itog


def _glavnaya_tema(r: dict) -> tuple[str, str]:
    """(код, название) главной темы - первой в razbor.temy; нет тем -> ('', «Тема не определена»)."""
    if not r["temy"]:
        return "", TEMA_NE_OPREDELENA
    nazvanie = r["nazvaniya"][0] if r["nazvaniya"] and r["nazvaniya"][0] else r["temy"][0]
    return r["temy"][0], str(nazvanie)


def _stroka_otzyva(r: dict) -> dict:
    """Общий вид строки отзыва в списках: со ссылкой на карточку; pro_chto, metki, uroven, den - для показа."""
    ui = r["ui"]
    return {"otzyv_id": r["otzyv_id"], "data": r["data"], "zvezd": r["zvezd"], "zvezdy": r["zvezdy"],
            "nachalo": r["nachalo"], "demo": r["demo"],
            "perevod": ui.get("perevod", ""), "perevod_podpis": ui.get("perevod_podpis", ""),     # перевод казахского отзыва
            "pro_chto": ui["pro_chto"], "metki": ui["metki"], "uroven": ui["uroven"], "den": ui["den"],
            "vyshe": ui.get("vyshe", False),
            "peredan_admin": ui.get("peredan_admin", False)}          # «Передан администратору»


# ---------- темы и ушедшие ----------

def _temy(v_periode: list[dict], za_god: list[dict]) -> list[dict]:
    """«На что жалуются»: плохие отзывы периода по главной теме; повтор - плохие с той же темой за 12 месяцев."""
    plohie = [r for r in v_periode if r["plohoj"]]
    chisla: dict[str, int] = {}
    nazvaniya: dict[str, str] = {}
    otzyvy: dict[str, list[dict]] = {}       # строки отзывов темы: раскрываются в свёрнутом списке
    for r in plohie:
        kod, nazvanie = _glavnaya_tema(r)
        chisla[kod] = chisla.get(kod, 0) + 1
        nazvaniya.setdefault(kod, nazvanie)
        otzyvy.setdefault(kod, []).append(_stroka_otzyva(r))
    za_god_chisla: dict[str, int] = {}
    for r in za_god:
        if r["plohoj"]:
            kod = _glavnaya_tema(r)[0]
            za_god_chisla[kod] = za_god_chisla.get(kod, 0) + 1
    maks = max(chisla.values(), default=0)
    spisok = [{"kod": k, "nazvanie": nazvaniya[k], "chislo": n, "dolya": procent(n, len(plohie)),
               "polosa": procent(n, maks), "povtor": za_god_chisla.get(k, 0) if k else 0,
               "pokaz": metki.nazvanie_temy(nazvaniya[k]) or TEMA_NE_OPREDELENA,     # код темы на экран не идёт
               "otzyvy": otzyvy[k]}
              for k, n in chisla.items()]
    spisok.sort(key=lambda t: (-t["chislo"], t["nazvanie"]))
    return spisok


def _ushli(v_periode: list[dict]) -> dict:
    """«Кто уходит и почему»: razbor.ushel = 1 за период; темы - главная тема отзыва."""
    ushedshie = [r for r in v_periode if r["ushel"]]
    chisla: dict[str, int] = {}
    nazvaniya: dict[str, str] = {}
    for r in ushedshie:
        kod, nazvanie = _glavnaya_tema(r)
        chisla[kod] = chisla.get(kod, 0) + 1
        nazvaniya.setdefault(kod, nazvanie)
    # название через metki.nazvanie_temy, как в «На что жалуются» — код темы на экран не идёт
    po_temam = sorted(({"kod": k, "nazvanie": metki.nazvanie_temy(nazvaniya[k]) or TEMA_NE_OPREDELENA, "chislo": n} for k, n in chisla.items()),
                      key=lambda t: (-t["chislo"], t["nazvanie"]))
    # второй уровень: плохие отзывы без слов об уходе - «под риском ухода»;
    # «плохой — ОПАСНЫЙ» тоже плохой. Мерила удержания нет (появится, если подключать CRM клиник).
    riskuyut = [r for r in v_periode if r["plohoj"] and not r["ushel"]]
    chisla_riska: dict[str, int] = {}
    nazvaniya_riska: dict[str, str] = {}
    for r in riskuyut:
        kod, nazvanie = _glavnaya_tema(r)
        chisla_riska[kod] = chisla_riska.get(kod, 0) + 1
        nazvaniya_riska.setdefault(kod, nazvanie)
    po_temam_riska = sorted(({"kod": k, "nazvanie": metki.nazvanie_temy(nazvaniya_riska[k]) or TEMA_NE_OPREDELENA, "chislo": n} for k, n in chisla_riska.items()),
                            key=lambda t: (-t["chislo"], t["nazvanie"]))
    return {"vsego": len(ushedshie), "po_temam": po_temam, "otzyvy": [_stroka_otzyva(r) for r in ushedshie],
            "pod_riskom": {"vsego": len(riskuyut), "po_temam": po_temam_riska,
                           # ключ tema остаётся в данных; на экране строка показывает «Тема: начало текста»
                           "otzyvy": [{**_stroka_otzyva(r), "tema": _glavnaya_tema(r)[1]} for r in riskuyut]}}


# ---------- «На что жалуются и почему уходят» одной таблицей, «Что хвалят», отзывы по неделям ----------

# виды отзывов темы: код в адресе страницы-фильтра -> подпись на экране
VIDY_TEMY = {"zhaloby": "жалобы", "ushli": "ушли к другим", "mogut": "могут уйти", "hvalyat": "хвалят",
             "god": "жалобы за год"}          # «За год» - 12 месяцев, не выбранный период

# темы похвалы v3 (промпт kabinet/prompty/pohvala-v4.txt — те же коды): 10 тем зеркально темам жалоб, «Другое» -
# конкретная похвала вне тем, «Без конкретики» - только общие слова. Хранятся в razbor.temy_pohvaly (не в razbor.temy -
# там темы жалоб). Неизвестные коды не показываются.
TEMY_POHVAL = {
    "kachestvo_lecheniya": "Качество лечения",
    "bez_boli": "Без боли",
    "obshchenie": "Как общаются",
    "obyasneniya": "Объяснили",
    "skorost": "Скорость",
    "zapis": "Запись",
    "chestnost": "Честность",
    "tseny": "Цены",
    "chistota_osnashchenie": "Чистота и оснащение",
    "deti": "Дети",
    "drugoe": "Другое",
    "bez_konkretiki": "Без конкретики",
}
POHVALA_DRUGOE = "drugoe"
POHVALA_BEZ_KONKRETIKI = "bez_konkretiki"     # не тема: отдельная серая полоса «Общие слова» последней
PODPIS_OBSHCHIE_SLOVA = "Общие слова („спасибо“, „всё отлично“)"
PODPIS_NESKOLKO_TEM = "в одном отзыве бывает несколько тем"


def temy_pohvaly_polos(kody) -> list[str]:
    """Коды похвалы отзыва, которые идут полосами и в «Кого хвалят»: известные, без «Без конкретики», без повторов."""
    return [k for k in dict.fromkeys(kody or []) if k in TEMY_POHVAL and k != POHVALA_BEZ_KONKRETIKI]


def _zhaloby_uhod(v_periode: list[dict], za_god: list[dict]) -> dict:
    """Таблица «Тема | Жалоб | Ушли к другим | Могут уйти» за период: тема - главная тема отзыва (как в «На что жалуются»).

    zhaloby - плохие; ushli - razbor.ushel; mogut - плохие без слов об уходе (как прежнее «под риском ухода»).
    Строки отзывов в каждой ячейке - те же, что откроет страница-фильтр (числа совпадают). Сортировка - по жалобам.
    """
    temy: dict[str, dict] = {}
    for r in v_periode:
        if not (r["plohoj"] or r["ushel"]):
            continue
        kod, nazvanie = _glavnaya_tema(r)
        t = temy.setdefault(kod, {"kod": kod, "pokaz": metki.nazvanie_temy(nazvanie) or TEMA_NE_OPREDELENA,
                                  "zhaloby": [], "ushli": [], "mogut": []})
        stroka = _stroka_otzyva(r)
        if r["plohoj"]:
            t["zhaloby"].append(stroka)
            if not r["ushel"]:
                t["mogut"].append(stroka)
        if r["ushel"]:
            t["ushli"].append(stroka)
    # колонка «За год»: жалобы (плохие) на ту же главную тему за 12 месяцев - окно данных
    # дашборда (za_god), от выбранного периода не зависит; строки - те же, что откроет страница-фильтр vid=god. Хранится
    # по всем темам года (и «Тема не определена» - код ''), чтобы фильтр нашёл тему и вне строк таблицы.
    za_god_temy: dict[str, dict] = {}
    for r in za_god:
        if r["plohoj"]:
            k, nazvanie = _glavnaya_tema(r)
            za_god_temy.setdefault(k, {"pokaz": metki.nazvanie_temy(nazvanie) or TEMA_NE_OPREDELENA, "otzyvy": []}
                                   )["otzyvy"].append(_stroka_otzyva(r))
    # povtor остаётся в данных (метки «повторяется» на экране нет); у «не определена» - 0
    spisok = [{**t, "povtor": len(za_god_temy.get(t["kod"], {}).get("otzyvy", [])) if t["kod"] else 0,
               "za_god": za_god_temy.get(t["kod"], {}).get("otzyvy", [])} for t in temy.values()]
    spisok.sort(key=lambda t: (-len(t["zhaloby"]), -len(t["ushli"]), t["pokaz"]))
    ushedshie = [_stroka_otzyva(r) for r in v_periode if r["ushel"]]
    return {"temy": spisok, "ushli_vsego": len(ushedshie), "ushli_otzyvy": ushedshie, "za_god_temy": za_god_temy,
            "zhalob_vsego": sum(len(t["zhaloby"]) for t in spisok), "mogut_vsego": sum(len(t["mogut"]) for t in spisok)}


def _hvalyat(v_periode: list[dict]) -> dict:
    """«Что хвалят» / график «За что хвалят»: хорошие отзывы периода по темам похвал (у отзыва может быть несколько тем
    - он в каждой). Люди сюда не входят - они в «Кого хвалят» (_personal)."""
    horoshie = [r for r in v_periode if r["horoshij"]]
    razmecheny = [r for r in horoshie if r["temy_pohvaly"]]       # NULL или пустой список - темы ещё не определены
    temy: dict[str, list[dict]] = {}
    for r in razmecheny:
        for kod in temy_pohvaly_polos(r["temy_pohvaly"]):
            temy.setdefault(kod, []).append(_stroka_otzyva(r))
    poryadok = list(TEMY_POHVAL)
    spisok = [{"kod": k, "pokaz": TEMY_POHVAL[k], "otzyvy": o} for k, o in temy.items()]
    # больше отзывов - выше; «Другое» - последней полосой; при равенстве - порядок тем v3
    spisok.sort(key=lambda t: (t["kod"] == POHVALA_DRUGOE, -len(t["otzyvy"]), poryadok.index(t["kod"])))
    # переходы к отзывам: строки «Общие слова» и всех хороших хранятся, число на экране = len() строк
    obshchie_otzyvy = [_stroka_otzyva(r) for r in razmecheny if POHVALA_BEZ_KONKRETIKI in r["temy_pohvaly"]]
    bez_konkretiki = len(obshchie_otzyvy)
    # масштаб один на темы и серую полосу «Общие слова» - длины сравнимы между собой
    maks = max([len(t["otzyvy"]) for t in spisok] + [bez_konkretiki])
    for t in spisok:
        t["polosa"] = procent(len(t["otzyvy"]), maks)
    # «Без конкретики» - не строка под графиком, а последняя серая полоса, чуть отделённая
    obshchie = ({"pokaz": PODPIS_OBSHCHIE_SLOVA, "chislo": bez_konkretiki, "polosa": procent(bez_konkretiki, maks),
                 "otzyvy": obshchie_otzyvy} if bez_konkretiki else None)
    horoshie_otzyvy = [_stroka_otzyva(r) for r in horoshie]
    return {"vsego": len(horoshie_otzyvy), "razmecheno": len(razmecheny), "temy": spisok, "bez_konkretiki": bez_konkretiki,
            "obshchie": obshchie, "otzyvy": horoshie_otzyvy}


def _personal(v_periode: list[dict]) -> dict:
    """Люди за период: «Кого хвалят» - хорошие отзывы (kopiya.kogo_hvalyat), «Кого ругают» - жалобы по правилам страницы
    «Сотрудники» (kopiya.kogo_rugayut: общая часть с kopiya.sotrudniki)."""
    from . import kopiya       # локальный импорт: kopiya сама импортирует svodka
    return {"hvalyat": kopiya.kogo_hvalyat([r for r in v_periode if r["horoshij"]]),
            "rugayut": kopiya.kogo_rugayut(v_periode)}


def otvechen(r: dict) -> bool:
    """Отзыв отвечен (задача закрыта ответом) - одно правило для графика «Отзывы по неделям» и части «Отвеченные»
    страницы «Все отзывы» обеих ролей. Отзыв с опубликованным коротким ответом не «отвечен», а в третьей части - «идёт
    разбор» (idet_razbor).
    Состояние - sostoyanie.sostoyanie: закрыт любым способом (ответ, без ответа, ответ на площадке)."""
    return sostoyanie.sostoyanie(r) in sostoyanie.ZAKRYTYE


def idet_razbor(r: dict) -> bool:
    """Опубликован короткий ответ, полного ещё нет - «Идёт разбор» (на графике и на странице «Все отзывы»)."""
    return sostoyanie.sostoyanie(r) == sostoyanie.ZHDET_POLNOGO


def _nedeli(v_periode: list[dict], nachalo: date, konec: date) -> list[dict]:
    """Зеркальный график «Отзывы по неделям»: календарные недели (пн-вс) периода, крайние обрезаны границами периода.
    Вверх от оси - пришедшие хорошие и плохие; вниз - те же отзывы недели: отвечено / закрыто без ответа / без ответа
    (chast_grafika), поэтому otvecheno + zakryto + bez_otveta = horoshih + plohih.

    vysota_* - доля от самой высокой недели (хорошие + плохие), в процентах; масштаб один на обе половины. Нижний
    столбик той же высоты, что верхний: вторая часть каждой половины - остаток до общей высоты (без ошибки округления).
    У оси вверху - плохие (красные), над ними хорошие; внизу у оси - без ответа (серые), за ними идёт разбор
    (тёмно-серые, цвет --mut кабинета; среднее - серый), дальше всех отвечено (оранжевые): «Отвечено» - дальше от оси,
    как зелёный цвет у пришедших.
"""
    nedeli = []
    d = nachalo
    while d <= konec:
        do = min(d + timedelta(days=6 - d.weekday()), konec)
        nedeli.append({"s": d.isoformat(), "po": do.isoformat(), "podpis": d.strftime("%d.%m"),
                       "podpis_po": do.strftime("%d.%m"), "horoshih": 0, "plohih": 0, "otvecheno": 0, "zakryto": 0,
                       "bez_otveta": 0})
        d = do + timedelta(days=1)
    for r in v_periode:
        if not (r["plohoj"] or r["horoshij"]):
            continue
        for n in nedeli:
            if n["s"] <= r["den"] <= n["po"]:
                n["plohih" if r["plohoj"] else "horoshih"] += 1
                n[chast_grafika(r)] += 1
                break
    maks = max((n["horoshih"] + n["plohih"] for n in nedeli), default=0)
    shag = max(1, -(-len(nedeli) // 6))        # подписей не больше шести - читается на ширине телефона
    for i, n in enumerate(nedeli):
        vsego = procent(n["horoshih"] + n["plohih"], maks) or 0
        n["vysota_p"] = procent(n["plohih"], maks) or 0
        n["vysota_h"] = vsego - n["vysota_p"]
        n["vysota_b"] = procent(n["bez_otveta"], maks) or 0
        n["vysota_z"] = (procent(n["bez_otveta"] + n["zakryto"], maks) or 0) - n["vysota_b"]
        n["vysota_o"] = vsego - n["vysota_b"] - n["vysota_z"]
        n["s_podpisyu"] = i % shag == 0
    return nedeli


def chast_grafika(r: dict) -> str:
    """Часть нижней половины графика «Отзывы по неделям»: «otvecheno» /
    «zakryto» (закрыто без ответа, отдельный цвет) / «bez_otveta». «Отвечено» - то же правило, что плитка «Ответили на
    отзывы» (ZANYATO_OTVETOM, кроме закрытых без ответа): опубликованный короткий ответ тоже отвечен - поэтому числа
    совпадают; отдельной части «Ждёт полного ответа» на графике нет."""
    sost = sostoyanie.sostoyanie(r)
    if sost == sostoyanie.ZAKRYT_BEZ_OTVETA:
        return "zakryto"
    if sost in sostoyanie.ZAKRYTYE or sost == sostoyanie.ZHDET_POLNOGO:
        return "otvecheno"
    return "bez_otveta"


def _skolko(n: int, odin: str, dva: str, pyat: str) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} {odin}"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return f"{n} {dva}"
    return f"{n} {pyat}"


# _zadachi берёт отзывы за 12 месяцев, как и «Требует вашего внимания», - не «за всё время»
PODPIS_OPASNYH = "сейчас, не зависит от периода"      # «на сегодня» и «за 12 месяцев» спорили


def _plitki(rabota: dict, vsego_horoshih: int) -> list[dict]:
    """Плитки «Обзора за период»: те же числа, что прежние «мерила» (_rabota), словами."""
    m = rabota["merila"]
    sk, ohv_p, ohv_h, op = m["skorost"], m["ohvat"]["plohie"], m["ohvat"]["horoshie"], m["opasnye_bez_vnimaniya"]

    def na(d: dict, kakie: str) -> str:
        return f"на {kakie} {d['x']} из {d['y']}" if d["y"] else f"на {kakie}: за период нет"

    # два «в срок» на одном экране - основа названа в самой подписи: плитка - только
    # плохие («Плохие: ответили в срок»), строка «Работы администратора» - все новые («Все новые: ответили в срок»).
    # Считаются новые со сроком, у которых есть ответ или срок уже прошёл; нечего считать - словами, без прочерка
    return [
        {"kod": "vovremya", "nazvanie": "Плохие: ответили в срок",
         "chislo": f"{sk['x']} из {sk['y']}" if sk["y"] else None,
         "podpis": "" if sk["y"] else "Новых плохих отзывов с ответом или вышедшим сроком не было",
         "krasnaya": False},
        {"kod": "ohvat", "nazvanie": "Ответили на отзывы", "chislo": None,
         "podpis": "все отзывы за период:", "stroki": [na(ohv_p, 'плохие'), na(ohv_h, 'хорошие')],  # каждая доля - своей строкой
         "krasnaya": False},
        # число не зависит от периода (текущее состояние) - подпись об этом.
        # vid - число плитки ссылкой на эти отзывы (/upravlyayushchij/otzyvy?vid=…), 0 - текстом
        {"kod": "opasnye", "nazvanie": "Опасные отзывы без ответа", "chislo": str(op["n"]), "vid": "opasnye", "n": op["n"],
         "podpis": PODPIS_OPASNYH, "dolgo": op["k"], "krasnaya": op["n"] > 0},     # dolgo - «из них ждут больше суток»
        {"kod": "horoshie", "nazvanie": "Хорошие отзывы", "chislo": str(vsego_horoshih), "vid": "horoshie",
         "n": vsego_horoshih, "podpis": f"за период, ответили на {ohv_h['x']}", "krasnaya": False},
    ]


# ---------- «От пациентов руководству» (UPR-03) ----------

# слова-адресаты и слова-просьбы - из скрипта подсчёта schet_rukovodstvo.py (строки 10-11; в репозиторий не входит),
# по ним посчитаны 5,3-5,4% плохих; «администрация» вынесена отдельно: она считается только вместе с просьбой
ADRESAT = re.compile(r"руководств\w*|руководител\w*|управляющ\w*|директор\w*|главврач\w*|главн\w+ врач\w*|владел\w*|начальств\w*", re.I)
ADMINISTRACIYA = re.compile(r"администраци\w*", re.I)
PROSBA = re.compile(r"разберит\w*|примите меры|принять меры|обратит\w* внимание|обратите вним\w*|проверьте|уволь\w*|уволит\w*|накаж\w*|оцените|пусть оценят|наведите порядок|навести порядок", re.I)

FLAG_MANIPULYACII = "manipulyatsii_otzyvami"       # флаг «Разбора» v7 (prompt-razbor-v7.txt, строка 85)
VID_PROSYAT = "просят руководство"
VID_MANIPULYACII = "манипуляции с отзывами"
# «махинации с оплатой» (chek) здесь не показываем: они только в «Опасных»

OTVET_SOSTOYANIE = {"otvechena": "ответил ✓", "korotkij_opublikovan": "короткий ответ опубликован"}
OTVETA_NET = "ответа ещё нет"


def prosyat_rukovodstvo(tekst) -> bool:
    """Автор обращается к руководству: слово-адресат (руководство, директор, главный врач…) или «администрация» + просьба."""
    t = str(tekst or "")
    if not t.strip():
        return False
    return bool(ADRESAT.search(t) or (ADMINISTRACIYA.search(t) and PROSBA.search(t)))


def _flagi(r: dict) -> list[str]:
    f = r["razbor"].get("flagi")
    return [str(x) for x in f] if isinstance(f, list) else []


def _rukovodstvu(v_periode: list[dict]) -> list[dict]:
    """Все отзывы с причиной «к руководству»: просьбы к руководству (только плохие отзывы) и манипуляции с отзывами
    (любая оценка); один отзыв - одна запись.

    В блок входят и просьбы, и манипуляции. Виды считает та же функция,
    что ставит причину «к руководству» при импорте (kopiya.vidy_rukovodstvu): пометка на карточке и блок не расходятся.
"""
    from . import kopiya       # локальный импорт: kopiya сама импортирует svodka
    spisok = []
    for r in v_periode:
        vidy = kopiya.vidy_rukovodstvu(r["plohoj"], r["tekst"], _flagi(r))
        if vidy:
            spisok.append({**_stroka_otzyva(r), "vidy": vidy, "otvet": OTVET_SOSTOYANIE.get(r["status"], OTVETA_NET),
                           "otvechen": r["status"] in OTVET_SOSTOYANIE})
    return spisok          # порядок уже «дата по убыванию»: так отсортирована выборка


# ---------- «Чего не хватает пациентам» (UPR-04) ----------

# в блоке только предложения пациентов; темы жалоб (раньше -
# «Чистота, оснащение» из tablica-v5) отсюда убраны, они остаются в «На что жалуются»
PREDLOZHENIE_BEZ_SUTI = "Предложение без формулировки"
POROG_POVTORA = 2


def normalizovat_sut(s) -> str:
    """Ключ группировки: нижний регистр, «ё» = «е», всё кроме букв и цифр - пробел, пробелы схлопнуты."""
    t = str(s or "").lower().replace("ё", "е")
    return re.sub(r"[\W_]+", " ", t).strip()


def _gruppa_nehvatki(r: dict):
    """(ключ группы, подпись) или None. Только предложения (razbor.predlozhenie), группа - суть предложения."""
    if not r["predlozhenie"]:
        return None
    sut = str(r["razbor"].get("predlozhenie_sut") or "").strip()
    klyuch = normalizovat_sut(sut)
    return "predlozhenie:" + klyuch, (sut if klyuch else PREDLOZHENIE_BEZ_SUTI)


def _nehvatka(v_periode: list[dict], za_god: list[dict]) -> dict:
    gruppy: dict[str, dict] = {}
    for r in v_periode:
        g = _gruppa_nehvatki(r)
        if g is None:
            continue
        gr = gruppy.setdefault(g[0], {"klyuch": g[0], "podpis": g[1], "otzyvy": []})
        gr["otzyvy"].append(_stroka_otzyva(r))
    za_god_chisla: dict[str, int] = {}
    for r in za_god:
        g = _gruppa_nehvatki(r)
        if g is not None:
            za_god_chisla[g[0]] = za_god_chisla.get(g[0], 0) + 1
    spisok = []
    for gr in gruppy.values():
        spisok.append({**gr, "chislo": len(gr["otzyvy"]), "povtor": za_god_chisla.get(gr["klyuch"], 0),
                       "est_demo": any(o["demo"] for o in gr["otzyvy"])})
    spisok.sort(key=lambda g: (-g["chislo"], g["podpis"]))
    return {"gruppy": spisok, "otzyvov": sum(g["chislo"] for g in spisok), "est_demo": any(g["est_demo"] for g in spisok)}


# ---------- «Работа администратора» и мерила (UPR-05) ----------

NET_DANNYH = "нет данных за период"
DNEJ_RAZOBRANO = 7        # «разобрано за неделю»
ZANYATO_OTVETOM = ("otvechena", "korotkij_opublikovan")      # статусы, при которых отзыв считается отвеченным (охват)


def _doli(x: int, y: int) -> dict:
    """«x из y (p%)»; при знаменателе 0 - «нет данных за период», а не «0%»."""
    p = procent(x, y)
    return {"x": x, "y": y, "procent": p, "tekst": f"{x} из {y} ({p}%)" if y else NET_DANNYH}


_ZAPROS_ZADACH = (
    "SELECT o.id AS otzyv_id, substr(o.data, 1, 10) AS den, o.zvezd AS zvezd, o.tekst AS tekst, "
    "       o.novyj AS novyj, o.sozdano AS sozdano, r.put AS put, z.status AS status, z.komu AS komu, "
    "       z.staryj AS staryj, z.srok AS srok, z.srok_polnyj AS srok_polnyj, z.peredal AS peredal, "
    "       z.korotkij_opublikovan_kogda AS korotkij_kogda, z.opublikovano_kogda AS opublikovano_kogda, "
    "       z.zakryto AS zakryto, z.zakryl AS zakryl, r.komu AS razbor_komu, z.srok_upr AS srok_upr, "
    "       o.perevod AS perevod, o.perevod_kto AS perevod_kto "
    "FROM zadachi z JOIN otzyvy o ON o.id = z.otzyv_id LEFT JOIN razbor r ON r.otzyv_id = o.id ")


def _stroki_iz_bazy(rows) -> list[dict]:
    return [{**dict(r), "plohoj": (r["put"] or "").startswith("плохой"),
             "data": obshchee.format_daty(r["den"]), "zvezdy": "★" * (r["zvezd"] or 0),
             "nachalo": nachalo_teksta(r["tekst"])} for r in rows]


def _zadachi(conn: sqlite3.Connection, klinika_id: int, s_kakogo: date, po_kakoe: date) -> list[dict]:
    """Задачи клиники (администратора и управляющего) по отзывам с датой от s_kakogo до po_kakoe, с разбором."""
    rows = conn.execute(
        _ZAPROS_ZADACH +
        # отзыв без даты не теряется: в периоды он не попадает (den = ''), но опасные и просрочки его видят
        "WHERE z.klinika_id = ? AND ((substr(o.data, 1, 10) >= ? AND substr(o.data, 1, 10) <= ?) "
        "      OR COALESCE(o.data, '') = '') "
        "ORDER BY o.data DESC, o.id DESC",
        (klinika_id, s_kakogo.isoformat(), po_kakoe.isoformat())).fetchall()
    return _stroki_iz_bazy(rows)


def _v_srok(t: dict, seychas) -> bool | None:
    """«Отвечено в срок» по правилам сроков модуля: True - в срок, False - опоздали или срок прошёл без ответа,
    None - срок ещё не вышел и ответа нет (в зачёт не идёт).

    Без srok_polnyj: полный ответ не позже srok. Со srok_polnyj: короткий не позже srok и полный не позже srok_polnyj
    (если короткий этап пропущен и закрыто одним ответом - его время заменяет время короткого).
    """
    if t["status"] == "otvechena":
        polnyj = sroki.iz_iso(t["opublikovano_kogda"] or t["zakryto"])
        srok, srok_polnyj = sroki.iz_iso(t["srok"]), sroki.iz_iso(t["srok_polnyj"])
        if t.get("srok_upr") and t["korotkij_kogda"] and srok_polnyj is not None:
            srok_polnyj = sroki.iz_iso(t["srok_upr"])     # срок от управляющего на втором этапе - главный
        if polnyj is None or srok is None:
            return False
        if srok_polnyj is None:
            return polnyj <= srok
        korotkij = sroki.iz_iso(t["korotkij_kogda"]) or polnyj
        return korotkij <= srok and polnyj <= srok_polnyj
    srok = ochered.effektivnyj_srok(t)
    return False if srok is not None and srok < seychas else None


def _pervyj_otvet(t: dict):
    return sroki.iz_iso(t["korotkij_kogda"] or t["opublikovano_kogda"])


def _chasy_do_otveta(t: dict):
    otvet, sozdano = _pervyj_otvet(t), sroki.iz_iso(t["sozdano"])
    return None if otvet is None or sozdano is None else (otvet - sozdano).total_seconds() / 3600


def _prosrochennye(conn: sqlite3.Connection, klinika_id: int, seychas) -> list[tuple]:
    """Просрочено сейчас: все открытые задачи администратора клиники (без окна 12 месяцев - как раздел «Просрочено»
    его списка) по одному правилу ochered.prosrochena. Пары (срок, задача), раньше истёкшие - выше."""
    rows = conn.execute(_ZAPROS_ZADACH + "WHERE z.klinika_id = ? AND z.komu = 'administrator' AND z.status IN (?, ?)",
                        (klinika_id, *obshchee.OTKRYTYE)).fetchall()
    prosrocheno = [(ochered.effektivnyj_srok(t), t) for t in _stroki_iz_bazy(rows) if ochered.prosrochena(t, seychas)]
    prosrocheno.sort(key=lambda p: (p[0], p[1]["otzyv_id"]))
    return prosrocheno


def _stroki_prosrochennyh(prosrocheno: list[tuple]) -> list[dict]:
    """Строки просроченных: поля для части «Просрочено администратором» и «За неделю» (nachalo, srok_byl) и для
    страницы-списка (макрос stroka: pro_chto, metki - красная «срок был …»)."""
    stroki = []
    for srok, t in prosrocheno:
        srok_byl = sroki.prosrocheno_s(srok)          # «Просрочено с ДД.ММ»
        metka = metki.bejdzh(srok_byl, "krasnyj")
        stroki.append({**ochered.stroka_zadachi(t["otzyv_id"], t["den"], t["zvezd"], t["tekst"], [metka],
                                                t.get("perevod"), t.get("perevod_kto")),
                       "data": t["data"], "nachalo": t["nachalo"], "srok_byl": srok_byl})
    return stroki


def _stroki_zadach(zadachi: list[dict]) -> list[dict]:
    """Строки страницы-списка из задач _zadachi (опасные, отвеченные за неделю) - вид макроса stroka."""
    return [ochered.stroka_zadachi(t["otzyv_id"], t["den"], t["zvezd"], t["tekst"], perevod=t.get("perevod"),
                                   perevod_kto=t.get("perevod_kto")) for t in zadachi]


def _otvecheno_za_nedelyu(admin: list[dict], seychas) -> list[dict]:
    """Задачи администратора, закрытые ответом (status otvechena) за последние DNEJ_RAZOBRANO дней - по zadachi.zakryto
    (граница включительно: ровно 7 суток назад ещё входит)."""
    granica = seychas - timedelta(days=DNEJ_RAZOBRANO)
    # ответ, уже стоявший на площадке (zakryl «ploshchadka»), - не работа за неделю (в «отвечено» для охвата входит);
    # «Ответ не нужен» (правка без смысла) - тоже не ответ.
    # Ответ управляющего (zakryl «управляющий») - тоже ответ клиники, считается; на экране под числом - «из них
    # управляющий N»
    return [t for t in admin if sostoyanie.sostoyanie(t) == sostoyanie.OTVECHEN
            and (z := sroki.iz_iso(t["zakryto"])) is not None and z >= granica]


def _peredano_za_nedelyu(conn: sqlite3.Connection, klinika_id: int, seychas) -> list[dict]:
    """Отзывы, которые администратор передал управляющему за последние DNEJ_RAZOBRANO дней - строки (число = len).

    Источник - журнал (zhurnal, deystvie = 'peredal_upravlyayushchemu', rol = 'administrator'): он только дописывается,
    а поля передачи в zadachi (peredal, peredano_kogda) перезаписываются, когда управляющий возвращает отзыв
    администратору. Одна передача пишет в журнал по строке на поле, поэтому берутся разные отзывы (otzyv_id);
    текущий статус задачи не важен. Строки отзывов - своей клиники, новые передачи сверху.
    """
    granica = seychas - timedelta(days=DNEJ_RAZOBRANO)
    rows = conn.execute(
        "SELECT j.otzyv_id AS otzyv_id, j.kogda AS kogda, o.data AS data, o.zvezd AS zvezd, o.tekst AS tekst, "
        "       o.perevod AS perevod, o.perevod_kto AS perevod_kto "
        "FROM zhurnal j JOIN otzyvy o ON o.id = j.otzyv_id AND o.klinika_id = j.klinika_id "
        "WHERE j.klinika_id = ? AND j.rol = 'administrator' AND j.deystvie = 'peredal_upravlyayushchemu' "
        "ORDER BY j.kogda DESC, j.id DESC", (klinika_id,)).fetchall()
    stroki: dict[int, dict] = {}
    for r in rows:
        if r["otzyv_id"] not in stroki and (d := sroki.iz_iso(r["kogda"])) is not None and d >= granica:
            stroki[r["otzyv_id"]] = ochered.stroka_zadachi(r["otzyv_id"], r["data"], r["zvezd"], r["tekst"],
                                                           perevod=r["perevod"], perevod_kto=r["perevod_kto"])
    return list(stroki.values())


def rabota_za_nedelyu(conn: sqlite3.Connection, klinika_id: int) -> dict:
    """Блок «За неделю» экрана администратора: те же расчёты, что «Работа администратора»
    управляющего (_zadachi за 12 месяцев, _prosrochennye, _otvecheno_za_nedelyu, _v_srok), поэтому «Просрочено сейчас» и
    «Старых отвечено» совпадают с его «Просрочено сейчас» и «Старых отвечено за неделю».

    «Отвечено» - закрытые ответом за 7 дней (новые и старые); на экране - раздельно:
    «Новых отвечено» (novye_otvecheno) и «Старых отвечено» (starye_zakryto), их сумма = otvecheno. «В срок» - только
    новые, правило _v_srok; у старых срока нет.
"""
    seychas = obshchee.seychas()
    segodnya = seychas.date()
    zadachi = _zadachi(conn, klinika_id, sroki.minus_mesyacy(segodnya, OKNO_DANNYH_MES), segodnya)
    admin = [t for t in zadachi if t["komu"] == "administrator"]
    otvecheno = _otvecheno_za_nedelyu(admin, seychas)
    prosrocheno = _stroki_prosrochennyh(_prosrochennye(conn, klinika_id, seychas))
    # каждое число блока - len() списка строк, тот же список открывает /spisok/otzyvy
    novye = _stroki_zadach([t for t in otvecheno if not t["staryj"]])
    starye = _stroki_zadach([t for t in otvecheno if t["staryj"]])
    peredano = _peredano_za_nedelyu(conn, klinika_id, seychas)
    upr = obshchee.ZAKRYL_UPRAVLYAYUSHCHIJ
    return {
        "otvecheno": len(novye) + len(starye),
        # «из них управляющий N» под числом плитки (показывается при N > 0)
        "novye_upravlyayushchij": sum(1 for t in otvecheno if not t["staryj"] and t.get("zakryl") == upr),
        "starye_upravlyayushchij": sum(1 for t in otvecheno if t["staryj"] and t.get("zakryl") == upr),
        "novye_otvecheno": len(novye), "novye_otzyvy": novye,
        "v_srok": sum(1 for t in otvecheno if not t["staryj"] and _v_srok(t, seychas)),
        "prosrocheno_seychas": len(prosrocheno),
        "prosrocheno": prosrocheno,
        "peredano": len(peredano), "peredano_otzyvy": peredano,
        "starye_zakryto": len(starye), "starye_otzyvy": starye,
        "starye_ostalos": ochered.starye_ostalos_stroki(conn, klinika_id, segodnya),
        "dnej": DNEJ_RAZOBRANO,
    }


def _rabota(zadachi: list[dict], v_periode: list[dict], seychas, segodnya: date, nachalo: date,
            prosrochennye: list[tuple]) -> dict:
    """Работа администратора, список просроченных (prosrochennye - из _prosrochennye) и три мерила (a2-polza, раздел 8)."""
    nachalo_s = nachalo.isoformat()
    admin = [t for t in zadachi if t["komu"] == "administrator"]
    # в «в срок» - только ответы из кабинета (одно правило с «Новых отвечено … в срок» администратора): ответ, уже
    # стоявший на площадке (время - только дата), и «Ответ не нужен» (ответа не было) не считаются; ответ управляющего
    # на задачу администратора тоже считается: «Плохие: ответили в срок» и «в срок» - по всем ответам
    novye_v_periode = [t for t in admin if t["srok"] and t["status"] != "peredana" and t["den"] >= nachalo_s
                       and t.get("zakryl") not in obshchee.NE_OTVET_KABINETA]
    itogi = [(t, _v_srok(t, seychas)) for t in novye_v_periode]
    resheno = [(t, ok) for t, ok in itogi if ok is not None]
    v_srok = _doli(sum(1 for _, ok in resheno if ok), len(resheno))
    plohie_resheno = [(t, ok) for t, ok in resheno if t["plohoj"]]

    prosrocheno = _stroki_prosrochennyh(prosrochennye)

    nizhnyaya_plohih = sroki.minus_mesyacy(segodnya, ochered.OKNO_PLOHIH_MES).isoformat()
    nizhnyaya_horoshih = sroki.minus_mesyacy(segodnya, ochered.OKNO_HOROSHIH_MES).isoformat()

    def staryj_v_okne(t):
        return t["zvezd"] is not None and ((t["zvezd"] <= 3 and t["den"] >= nizhnyaya_plohih)
                                           or (t["zvezd"] >= 4 and t["den"] >= nizhnyaya_horoshih))

    staryh = sum(1 for t in admin if t["staryj"] and t["status"] in obshchee.OTKRYTYE
                 and t["peredal"] != "управляющий" and staryj_v_okne(t))      # za_period заменяет на ochered.starye_ostalos
    # «Старых отвечено за последние 7 дней» у управляющего - ссылка на эти строки (число = len), тот же расчёт, что
    # starye_otzyvy блока «За неделю» администратора (rabota_za_nedelyu)
    starye_otvecheno = _stroki_zadach([t for t in _otvecheno_za_nedelyu(admin, seychas) if t["staryj"]])
    razobrano = len(starye_otvecheno)

    chasy = [h for h in (_chasy_do_otveta(t) for t in admin if t["novyj"] and t["den"] >= nachalo_s
                         and t.get("zakryl") not in obshchee.NE_OTVET_KABINETA) if h is not None]     # время ответа площадки - дата без часов
    # плитка «Ответили на отзывы» (охват): процент из отзывов, которым нужен ответ: закрытые без ответа (zakryl «ответ
    # не нужен») не входят ни в числитель, ни в знаменатель; ответ, уже стоявший на площадке, - ответ
    nuzhen_otvet = [r for r in v_periode if r.get("zakryl") != obshchee.ZAKRYL_NE_NUZHEN]
    plohie = [r for r in nuzhen_otvet if r["plohoj"]]
    horoshie = [r for r in nuzhen_otvet if r["horoshij"]]
    # опасные - по маршруту цепочки: грубость и «к руководству» у управляющего опасными не считаются; одно правило с
    # «Требует вашего внимания»: и переданные управляющим администратору, пока без ответа
    opasnye = [t for t in zadachi if vazhnoe.opasnyj_bez_otveta(t["status"], t["komu"], t["peredal"], t["razbor_komu"])]
    # «ждут больше суток» - рекомендация управляющему прошла (сроки управляющего - рекомендации); такие - первыми. Дата
    # разбирается sroki.v_datu (None на мусоре из записи цепочки): сырой date.fromisoformat ронял бы весь экран
    # управляющего одним некалендарным значением otzyvy.data
    dolgo = [t for t in opasnye if not t["staryj"] and t["den"]
             and (d := sroki.v_datu(t["den"])) is not None
             and sroki.konec_dnya(d + timedelta(days=1)) < seychas]
    bolshe_sutok = len(dolgo)
    opasnye_otzyvy = _stroki_zadach(dolgo + [t for t in opasnye if t not in dolgo])   # пункт 32: плитка -> эти отзывы
    return {
        "rabota": {"v_srok": v_srok, "prosrocheno_seychas": len(prosrocheno), "staryh_ostalos": staryh,
                   "razobrano_za_nedelyu": razobrano},
        "prosrocheno": prosrocheno,
        "starye_otvecheno": starye_otvecheno,
        "opasnye_otzyvy": opasnye_otzyvy,
        "opasnye_dolgo_otzyvy": _stroki_zadach(dolgo),       # «из них ждут больше суток: N» - число ссылкой на эти
        "merila": {
            "skorost": {**_doli(sum(1 for _, ok in plohie_resheno if ok), len(plohie_resheno)),
                        "mediana_chasov": round(statistics.median(chasy), 1) if chasy else None},
            "ohvat": {"plohie": _doli(sum(1 for r in plohie if r["status"] in ZANYATO_OTVETOM), len(plohie)),
                      "horoshie": _doli(sum(1 for r in horoshie if r["status"] in ZANYATO_OTVETOM), len(horoshie))},
            "opasnye_bez_vnimaniya": {"n": len(opasnye_otzyvy), "k": bolshe_sutok},
        },
    }


def _rabota_upravlyayushchego(conn: sqlite3.Connection, klinika_id: int, seychas) -> dict:
    """Цифры управляющего: «Разобрано за неделю» - его отметки «Просмотрено» за 7 дней.

    «Старые, отвеченные администратором за неделю» в «Работе администратора» называются «Старых отвечено за неделю»
    (razobrano_za_nedelyu), а «Разобрано» - отметка управляющего. Одна кнопка «Просмотрено» ставит обе отметки
    (zadachi.upr_razobrano и upr_videl); старые «Проверил» и «Видел» считаются как «Просмотрено» - отзыв один раз, по
    первой из двух отметок (kopiya.prosmotreno_kogda).
"""
    from .kopiya import prosmotreno_kogda           # kopiya импортирует svodka - здесь импорт внутри функции
    granica = seychas - timedelta(days=DNEJ_RAZOBRANO)
    rows = conn.execute("SELECT upr_razobrano, upr_videl FROM zadachi WHERE klinika_id = ? "
                        "AND (upr_razobrano IS NOT NULL OR upr_videl IS NOT NULL)", (klinika_id,)).fetchall()
    razobrano = sum(1 for r in rows if (d := sroki.iz_iso(prosmotreno_kogda(r[0], r[1]))) is not None and d >= granica)
    return {"razobrano_za_nedelyu": razobrano}


# ---------- сборка ----------

def za_period(conn: sqlite3.Connection, klinika_id: int, kod, segodnya: date | None = None) -> dict:
    """Всё, что считается за выбранный период. Неизвестный код периода -> «mesyac».

    segodnya - граница периода (для тестов); «сейчас» для просрочек и «разобрано за неделю» - всегда obshchee.seychas().
    """
    seychas = obshchee.seychas()
    segodnya = segodnya or seychas.date()
    kod, nazvanie, dnej = _vybrat_period(kod)
    nachalo_goda = sroki.minus_mesyacy(segodnya, OKNO_DANNYH_MES)
    # «последние 30 дней» - ровно 30 календарных дней, сегодня включительно; дальше 12 месяцев не смотрим
    nachalo = max(segodnya - timedelta(days=dnej - 1), nachalo_goda)
    za_god = _zagruzit(conn, klinika_id, nachalo_goda, segodnya)
    v_periode = [r for r in za_god if r["den"] >= nachalo.isoformat()]
    plohih = sum(1 for r in v_periode if r["plohoj"])
    rabota = _rabota(_zadachi(conn, klinika_id, nachalo_goda, segodnya), v_periode, seychas, segodnya, nachalo,
                     _prosrochennye(conn, klinika_id, seychas))
    # «Старых осталось» - одна функция и для списка администратора; число = len() тех же строк,
    # которые открывает ссылка
    rabota["starye_ostalos"] = ochered.starye_ostalos_stroki(conn, klinika_id, segodnya)
    rabota["rabota"]["staryh_ostalos"] = len(rabota["starye_ostalos"])
    hvalyat = _hvalyat(v_periode)
    vsego = len(v_periode)
    nedeli = _nedeli(v_periode, nachalo, segodnya)
    # итоги периода в легенде графика недель («зелёное — хороших всего столько-то…»)
    itogi_nedel = {k: sum(n[k] for n in nedeli) for k in ("horoshih", "plohih", "otvecheno", "zakryto", "bez_otveta")}
    # заголовки графиков тем: число отзывов, не сумма тем (у отзыва их бывает несколько)
    zagolovok_hvalyat = f"За что хвалят ({_skolko(hvalyat['vsego'], 'отзыв', 'отзыва', 'отзывов')})"
    zagolovok_zhaloby = f"На что жалуются ({_skolko(plohih, 'отзыв', 'отзыва', 'отзывов')})"
    # строка под заголовком «Обзор за период»: «За последние 30 дней (дд.мм–дд.мм): N отзывов, плохих M (X%)». Год в
    # датах - когда начало и конец в разных годах («03.12–02.12» читалось бы как один день); хорошие, плохие и прочие
    # («не жалоба», «не про нас») отдельно: сумма сходится с числом отзывов
    fmt = "%d.%m.%Y" if nachalo.year != segodnya.year else "%d.%m"
    horoshih = sum(1 for r in v_periode if r["horoshij"])
    prochih = vsego - horoshih - plohih
    stroka_perioda = f"За последние {dnej} дней ({nachalo.strftime(fmt)}–{segodnya.strftime(fmt)}): " + (
        f"{_skolko(vsego, 'отзыв', 'отзыва', 'отзывов')}: хороших {horoshih}, плохих {plohih} ({procent(plohih, vsego)}%)"
        + (f", прочих {prochih}" if prochih else "") if vsego else "отзывов нет")
    return {
        "stroka_perioda": stroka_perioda,
        "plitki": _plitki(rabota, hvalyat["vsego"]),
        "nedeli": nedeli, "itogi_nedel": itogi_nedel,
        "zagolovok_hvalyat": zagolovok_hvalyat, "zagolovok_zhaloby": zagolovok_zhaloby,
        "podpis_neskolko_tem": PODPIS_NESKOLKO_TEM,
        "zhaloby_uhod": _zhaloby_uhod(v_periode, za_god),
        # «Вышли на связь после отзыва: N» - по дате отметки в периоде
        "svyaz": svyaz.za_period(conn, klinika_id, nachalo.isoformat(), segodnya.isoformat(), seychas),
        # изменения отзыва после ответа: «Повысили оценку после ответа» и «Отзывов удалено с площадки»
        "izmeneniya": izmeneniya.za_period(conn, klinika_id, nachalo.isoformat(), segodnya.isoformat(), seychas),
        "hvalyat": hvalyat,
        "personal": _personal(v_periode),
        "upravlyayushchij": _rabota_upravlyayushchego(conn, klinika_id, seychas),
        **rabota,
        "kod": kod, "nazvanie": nazvanie, "dnej": dnej,
        "periody": [{"kod": k, "nazvanie": n, "vybran": k == kod} for k, n, _ in PERIODY],
        "nachalo": nachalo.isoformat(), "konec": segodnya.isoformat(),
        "nachalo_tekst": obshchee.format_daty(nachalo.isoformat()), "konec_tekst": obshchee.format_daty(segodnya.isoformat()),
        "vsego": len(v_periode), "plohih": plohih, "dolya_plohih": procent(plohih, len(v_periode)),
        "demo_v_periode": sum(1 for r in v_periode if r["demo"]),
        "temy": _temy(v_periode, za_god),
        "ushli": _ushli(v_periode),
        "rukovodstvu": _rukovodstvu(v_periode),
        "nehvatka": _nehvatka(v_periode, za_god),
    }


# ---------- CLI: те же числа для сверки с базой ----------

def stroki_otcheta(klinika, r: dict) -> list[str]:
    """Числа периода построчно; тексты отзывов не печатаем (T-02-14)."""
    ra, m = r["rabota"], r["merila"]
    mediana = m["skorost"]["mediana_chasov"]
    plohih = f"{r['plohih']} ({r['dolya_plohih']}%)" if r["vsego"] else NET_DANNYH
    return [
        f"Клиника: {klinika['kod']} ({klinika['nazvanie']})",
        f"Период: {r['kod']}, последние {r['dnej']} дней, с {r['nachalo']} по {r['konec']}",
        f"Отзывов: {r['vsego']}",
        f"Плохих: {plohih}",
        f"Демо-отзывов за период: {r['demo_v_periode']}",
        f"Отвечено в срок: {ra['v_srok']['tekst']}",
        f"Просрочено сейчас: {ra['prosrocheno_seychas']}",
        f"Старых осталось: {ra['staryh_ostalos']}",
        f"Старых отвечено за неделю: {ra['razobrano_za_nedelyu']}",
        f"Разобрано за неделю (управляющий): {r['upravlyayushchij']['razobrano_za_nedelyu']}",
        f"Скорость: плохие в срок {m['skorost']['tekst']}, медиана часов: {mediana if mediana is not None else NET_DANNYH}",
        f"Охват: плохие {m['ohvat']['plohie']['tekst']}, хорошие {m['ohvat']['horoshie']['tekst']}",
        f"Опасные без внимания: {m['opasnye_bez_vnimaniya']['n']} (новых больше суток: {m['opasnye_bez_vnimaniya']['k']})",
        f"Обращений к руководству: {len(r['rukovodstvu'])}",
        f"Чего не хватает: групп {len(r['nehvatka']['gruppy'])}, отзывов {r['nehvatka']['otzyvov']}",
        f"Ушли к другим: {r['ushli']['vsego']}",
    ]


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    p = argparse.ArgumentParser(description="Числа экрана управляющего за период (для сверки с базой)")
    p.add_argument("--baza", help="путь к базе (по умолчанию KABINET_BAZA или data/kabinet.db)")
    p.add_argument("--klinika", required=True, help="код клиники (kliniki.kod), например test-clinic")
    p.add_argument("--period", default=PERIOD_PO_UMOLCHANIYU, choices=[k for k, _, _ in PERIODY])
    a = p.parse_args(argv)
    try:
        with obshchee.soedinenie(a.baza) as conn:
            klinika = conn.execute("SELECT id, kod, nazvanie FROM kliniki WHERE kod = ?", (a.klinika,)).fetchone()
            if klinika is None:
                print(f"Клиника с кодом «{a.klinika}» в базе не найдена")
                return 2
            r = za_period(conn, klinika["id"], a.period)
    except sqlite3.OperationalError as e:
        print(f"База не похожа на базу кабинета: {e}")
        return 2
    print("\n".join(stroki_otcheta(klinika, r)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
