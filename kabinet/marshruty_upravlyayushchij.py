"""Экран управляющего: «Важное сейчас», «Опубликовал» и передача администратору (только своя клиника - klinika_id из сессии).

Все действия идут по otzyv_id только внутри клиники из сессии (чужой отзыв - 404), роль - только «управляющий»
(администратор получает 403).
"""
from __future__ import annotations

import re
from datetime import timedelta

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

from . import (avtory, izmeneniya, kopiya, marshruty_kartochka, marshruty_spisok, metki, obshchee, otvety_ploshchadki,
               sostoyanie, sroki, svodka, svyaz, vazhnoe, zametki, zhurnal)
from .obshchee import MAKS_KOMMENTARIJ, TEKST_DLINNYJ_KOMMENTARIJ, shablony, soedinenie, trebuetsya_rol

router = APIRouter()

NE_NAJDEN = "Отзыв не найден"
NA_ZAKRYT = ("otkryta", "korotkij_opublikovan", "peredana")     # из каких статусов «Опубликовал» что-то меняет


def _zadacha(conn, otzyv_id: int, klinika_id) -> dict:
    """Задача своей клиники (любой komu); иначе 404."""
    z = conn.execute(
        "SELECT z.id, z.otzyv_id, z.status, z.komu, z.staryj, z.srok, z.srok_polnyj, z.korotkij_opublikovan_kogda, z.zakryl, "
        "       z.srok_upr, v.korotkij "
        "FROM zadachi z LEFT JOIN otvety v ON v.otzyv_id = z.otzyv_id "
        "WHERE z.otzyv_id = ? AND z.klinika_id = ?",
        (otzyv_id, klinika_id)).fetchone()
    if z is None:
        raise HTTPException(status_code=404, detail=NE_NAJDEN)
    return dict(z)


def opublikovat(conn, z: dict, klinika_id, rol: str = "upravlyayushchij") -> None:
    """Правило «Опубликовал» то же, что у администратора (marshruty_kartochka.opublikoval), для задачи z.

    «Открыта» со сроком полного ответа и короткой заготовкой - первый этап (короткий ответ опубликован,
    правка администратора сбрасывается); всё остальное, включая «передана», - закрывает задачу.
    Закрытая задача не меняется.
    """
    if z["status"] not in NA_ZAKRYT:
        return
    # одно правило с администратором; UPDATE сверяет прежний статус - двойной клик и гонка ничего не ломают
    marshruty_kartochka.opublikovat_zadachu(conn, z, z["otzyv_id"], klinika_id, rol, "управляющий")


def chasti_razbivki(vazhnoe_d: dict) -> list[tuple[str, int]]:
    """Части подписи «Ответить» с числами (> 0) в порядке показа.

    Названия частей - как у меток. «Открыты снова» - не опасный отзыв, который управляющий открыл снова (журнал
    otkryl_snova). Отзыв считается один раз, в первой подходящей части, - сумма частей равна числу на кнопке «Ответить».
    Срочные у администратора и опасные, переданные администратору, сюда не входят (строки для сведения)."""
    svoi = vazhnoe_d["zadachi_upr"]
    gruppy = (("опасных", [e for e in vazhnoe_d["opasnye"] if not e.get("peredan")]),
              ("грубость", [e for e in svoi if "grubost" in e.get("kody", ())]),
              ("просят руководство", [e for e in svoi if "rukovodstvo" in e.get("kody", ())]),
              ("переданы вам администратором", vazhnoe_d["peredany_admin"]),
              ("открыты снова", [e for e in svoi if e.get("otkryt_snova")]))
    uvideli: set[int] = set()
    chasti = []
    for nazvanie, spisok in gruppy:
        n = 0
        for e in spisok:
            if e["otzyv_id"] not in uvideli:
                uvideli.add(e["otzyv_id"])
                n += 1
        if n:
            chasti.append((nazvanie, n))
    return chasti


def _razbivka_otvetit(vazhnoe_d: dict) -> str:
    """Подпись части «Ответить»: «опасных: 8 · грубость: 9 · …» - части chasti_razbivki."""
    return " · ".join(f"{nazvanie}: {n}" for nazvanie, n in chasti_razbivki(vazhnoe_d))


def _svedeniya(vazhnoe_d: dict) -> list[dict]:
    """Строки для сведения под подписью «Ответить»: срочные и переданные опасные у администратора.

    Текст: «<название>: N», N - только отзывы ещё без ответа; при N = 0 строки нет. Нажатие раскрывает список этих же
    отзывов (только без ответа - список совпадает с числом). Строки видны и при свёрнутой «Ответить»."""
    stroki = []
    for kod, nazvanie in (("srochnye-u-admina", "Нужна срочная помощь у администратора"),
                          ("opasnye-u-admina", "Опасных у администратора (вы передали)")):
        d = vazhnoe_d[kod.replace("-", "_")]
        if d["eshche_net"]:
            stroki.append({"kod": kod, "tekst": f"{nazvanie}: {d['eshche_net']}", "stroki": d["stroki_bez_otveta"]})
    return stroki


def _spiski(vazhnoe_d: dict, na_razbor: dict, svodka_d: dict, podpis: str | None = None,
            svyaz_stroki: list[dict] | None = None) -> tuple[list[dict], dict]:
    """Описания свёрнутых списков экрана в порядке «красные выше» и описание «выполнено».

    Имена шаблонов - константы кода, из запроса в них ничего не попадает. Сортировка строк - только для показа. podpis -
    подпись под тремя списками из цифр периода (на «Просмотреть все» - своя).
"""
    vnimanie = vazhnoe_d["vnimanie"]
    # «На разбор» - не отдельный блок, а часть «Разобрать» блока «Требует вашего внимания»;
    # обе части свёрнуты (все отзывы сразу не вываливаются); у ждущих «Разобрал» - серая метка «Ждёт проверки»
    razobrat = [kopiya.s_metkoj_zhdet(r) for r in na_razbor["otkrytye"]]
    otvetit = {"kod": "otvetit", "nazvanie": "Ответить", "chislo": len(vnimanie), "krasnye": metki.est_krasnye(vnimanie),
               "stroki": vnimanie, "pusto": "Сейчас ничего не требует вашего внимания",
               "razbivka": _razbivka_otvetit(vazhnoe_d), "svedeniya": _svedeniya(vazhnoe_d)}
    razobrat_d = {"kod": "razobrat", "nazvanie": "Проверить", "chislo": len(razobrat), "krasnye": metki.est_krasnye(razobrat),
                  "stroki": razobrat, "razobrannye": na_razbor["razobrannye"], "povtory": na_razbor["povtory"]}
    # третья часть: «Просрочено администратором» - тот же список, что считает «Просрочено сейчас» в статистике
    # (svodka._prosrochennye: от периода не зависит); есть хоть одна - красная рамка и красное число
    prosr = svodka_d["prosrocheno"]
    prosrocheno_d = {"kod": "prosrocheno-admin", "nazvanie": "Просрочено администратором", "chislo": len(prosr),
                     "krasnye": bool(prosr), "stroki": prosr}
    # четвёртая часть: «Пациент вышел на связь» - отмечено «да», управляющий ещё не нажал «Видел»; синяя рамка - не
    # беда, а возможность, поэтому в красноту блока не входит.
    # «Идёт разбор — нужен полный ответ» - свои задачи с опубликованным коротким ответом, без срока
    idet = vazhnoe_d.get("idet_razbor", [])
    idet_d = {"kod": "idet-razbor", "nazvanie": marshruty_spisok.ZHDET_POLNOGO, "chislo": len(idet),
              "krasnye": metki.est_krasnye(idet), "stroki": idet}
    svyaz_stroki = svyaz_stroki or []
    svyaz_d = {"kod": "svyaz", "nazvanie": "Пациент вышел на связь", "chislo": len(svyaz_stroki), "krasnye": False,
               "stroki": svyaz_stroki}
    chasti = (otvetit, idet_d, razobrat_d, prosrocheno_d, svyaz_d)
    vsego = sum(c["chislo"] for c in chasti)
    spiski = [
        {"kod": "vnimanie", "nazvanie": "Требует вашего внимания", "chislo": vsego,
         "krasnye": otvetit["krasnye"] or razobrat_d["krasnye"] or prosrocheno_d["krasnye"], "shablon": "_vnimanie.html",
         "klass": "vnimanie", "otvetit": otvetit, "idet_razbor": idet_d, "razobrat": razobrat_d,
         "prosrocheno": prosrocheno_d, "svyaz": svyaz_d,
         # «Требует вашего внимания» раскрыт, если не пусто (части внутри - свёрнуты)
         "otkryt": vsego > 0 or bool(otvetit["svedeniya"]),     # раскрыт и тогда, когда в нём только строки для сведения
         # строка ссылок на части над статистикой: те же части
         # и те же числа (число ссылки = число в заголовке части); красное - срочное (опасные в «Ответить», просрочено);
         # ноль - серым и не ссылкой
         "ssylki": [{"kod": c["kod"], "nazvanie": c["nazvanie"] if c is not prosrocheno_d else "Просрочено",
                     "chislo": c["chislo"],
                     "krasnoe": bool(c["chislo"]) and c is not razobrat_d and c is not svyaz_d and bool(c["krasnye"])}
                    for c in chasti]},
    ]
    # три списка из цифр периода: сортировка строк - только здесь, для показа (данные svodka не пересортировываются);
    # выбор периода - в липкой полосе «Период» вверху экрана (не внутри «Статистики за период»); период - коротко в
    # заголовке блока («· 30 дней»)
    za_period = f"{svodka_d['dnej']} дней"
    nehvatka = svodka_d["nehvatka"]
    gruppy = [{**g, "otzyvy": metki.sortirovat(g["otzyvy"])} for g in nehvatka["gruppy"]]
    zu = svodka_d["zhaloby_uhod"]
    zhaloby = {**zu, "ushli_otzyvy": metki.sortirovat(zu["ushli_otzyvy"])}
    stroki_zhalob = [r for t in zu["temy"] for r in t["zhaloby"] + t["ushli"]]
    # порядок блоков постоянный; важное выделено цветом: красное число и красная полоса слева, блоки местами не
    # меняются. «Кто уходит и почему» и «На что жалуются» - одна таблица (данные svodka_d["ushli"] остаются для CLI).
    # Порядок: внимание → «На что жалуются и почему уходят» → «Чего не хватает» →
    # «Сотрудники» (части «Кого хвалят» / «Кого ругают») → «Сделано за неделю». Блок «Что хвалят» на дашборд не
    # выводится (темы похвал - зелёный график «За что хвалят» в «Обзоре»).
    pers = svodka_d["personal"]
    spiski += [
        {"kod": "zhaloby", "nazvanie": "На что жалуются и почему уходят", "chislo": zu["zhalob_vsego"],
         "krasnye": metki.est_krasnye(stroki_zhalob), "shablon": "_spisok_zhaloby.html", "dannye": zhaloby,
         "period": svodka_d["kod"], "podpis": podpis, "za_period": za_period},
        {"kod": "nehvatka", "nazvanie": "Чего не хватает пациентам", "chislo": nehvatka["otzyvov"],
         "krasnye": any(metki.est_krasnye(g["otzyvy"]) for g in gruppy), "shablon": "_spisok_nehvatka.html",
         "klass": "nehvatka", "gruppy": gruppy, "est_demo": nehvatka["est_demo"], "podpis": podpis,
         "za_period": za_period},
        # правила «кто» - как на странице «Сотрудники» (kopiya.kogo_hvalyat / kopiya.kogo_rugayut, общая часть)
        {"kod": "sotrudniki", "nazvanie": "Сотрудники", "chislo": None, "krasnye": False,
         "shablon": "_spisok_lyudi.html", "podpis": podpis, "za_period": za_period,
         # числа в шапке частей нет (читалось бы как «сколько раз ругают»); у человека - число со словом (slova - формы
         # для 1 / 2 / 5), вверху раскрытой части - серая строка
         "hvalyat": {"kod": "kogo_hvalyat", "nazvanie": "Кого хвалят", "chislo": None, "krasnye": False,
                     "lyudi": pers["hvalyat"], "temy_podpis": "За что хвалят", "slova": ("похвала", "похвалы", "похвал"),
                     "pusto": "В хороших отзывах за период сотрудники не названы",
                     "podpis": None},       # порядок виден по числам
         "rugayut": {"kod": "kogo_rugayut", "nazvanie": "Кого ругают", "chislo": None,
                     "krasnye": False, "lyudi": pers["rugayut"]["lyudi"], "temy_podpis": "На что жалуются",
                     "slova": ("жалоба", "жалобы", "жалоб"),
                     "bez_sotrudnika": pers["rugayut"]["bez_sotrudnika"],
                     "pusto": "В жалобах за период сотрудники не названы",
                     # сумма жалоб на людей больше числа «На что жалуются» - объяснено
                     "podpis": "Жалобы считаются и в отзывах с хорошей оценкой, если там есть грубость или претензия к лечению"}},
    ]
    return spiski, None


def _sdelano(stroki: list[dict]) -> dict:
    """«Сделано за неделю»: список как остальные свёрнутые, с числом; метка «Ждёт проверки» - серая, поэтому число в
    заголовке не красное (красное - только если у самого отзыва красные метки)."""
    # сделанное - не беда и не похвала (среднее - серый), поэтому полоса и число серые всегда
    return {"kod": "vypolneno", "nazvanie": "Выполнено важное за неделю", "chislo": len(stroki), "krasnye": False,
            "vsegda_seryj": True,
            "stroki": stroki, "pusto": "За последние 7 дней важных отзывов с опубликованным ответом нет",
            # коротко; метка «Ждёт проверки» понятна сама
            "podpis": "Важные отзывы, на которые ответили за последние 7 дней"}


def _udalennye(svodka_d: dict) -> dict:
    """Внизу главной свёрнутый список «Удалённые с
    площадки» за выбранный период - те же строки, что число «Удалено с площадки» в статистике (svodka -> izmeneniya)."""
    stroki = svodka_d["izmeneniya"]["udaleny"]
    return {"kod": "udalennye", "nazvanie": "Удалённые с площадки", "chislo": len(stroki), "krasnye": False,
            "vsegda_seryj": True, "stroki": stroki, "za_period": f"{svodka_d['dnej']} дней",
            "pusto": "За период с площадки ничего не удалено",
            "podpis": "Отзывы, удалённые с площадки за выбранный период; в строке — дата самого отзыва"}


def _skolko_otzyvov(n: int) -> str:
    """1 отзыв, 2 отзыва, 5 отзывов, 21 отзыв."""
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} отзыв"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return f"{n} отзыва"
    return f"{n} отзывов"


def _chislo_iz_adresa(s: str | None) -> int | None:
    """Число из адреса: только цифры 0-9, не длиннее 9 знаков («²».isdigit() == True, а int("²") падает)."""
    return int(s) if s and re.fullmatch(r"[0-9]{1,9}", s) else None


def soobshchenie_peredano(peredano: str | None, komu: str = "администратору", propushcheno: str | None = None) -> str:
    """Сообщение после передачи: число берётся из адреса (?peredano=N), без JS.
    propushcheno - сколько отвеченных массовая передача пропустила."""
    n, p = _chislo_iz_adresa(peredano), _chislo_iz_adresa(propushcheno)
    # две короткие фразы вместо одной длинной из трёх частей
    chasti = []
    if n is not None and 0 < n <= MAKS_OTMECHENO:
        chasti.append(f"Передано {komu}: {_skolko_otzyvov(n)}.")
    if p is not None and 0 < p <= MAKS_OTMECHENO:
        uzhe = "уже отвеченный не передан" if p % 10 == 1 and p % 100 != 11 else "уже отвеченных не переданы"
        chasti.append(f"{p} {uzhe} — их передают по одному из карточки.")
    return " ".join(chasti)


@router.get("/upravlyayushchij")
def upravlyayushchij(request: Request, period: str = "", peredano: str | None = None):
    sessiya = trebuetsya_rol(request, "upravlyayushchij")
    klinika_id = sessiya["klinika_id"]
    with soedinenie() as conn:
        # period сверяется с svodka.PERIODY, в SQL не попадает; неизвестный - «mesyac» (T-02-13)
        vazhnoe_d = vazhnoe.vazhnoe_seychas(conn, klinika_id)
        svodka_d = svodka.za_period(conn, klinika_id, period)
        na_razbor = kopiya.na_razbor(conn, klinika_id)
        sdelano = _sdelano(kopiya.sdelano_za_nedelyu(conn, klinika_id))
        svyaz_stroki = svyaz.ne_videl(conn, klinika_id, obshchee.seychas())
    spiski, _ = _spiski(vazhnoe_d, na_razbor, svodka_d, svyaz_stroki=svyaz_stroki)
    vnim, zhal = spiski[0], next(s for s in spiski if s["kod"] == "zhaloby")
    kontekst = {"sessiya": sessiya, "vazhnoe": vazhnoe_d, "svodka": svodka_d, "na_razbor": na_razbor,
                "spiski": spiski, "sdelano": sdelano, "soobshchenie": soobshchenie_peredano(peredano),
                "ssylki": vnim["ssylki"], "udalennye": _udalennye(svodka_d),
                # строка ссылок вверху главной: «Требует вашего внимания N» (весь блок), его части, «Жалобы N»
                "ssylki_zagolovok": {"kod": vnim["kod"], "nazvanie": "Требует вашего внимания", "chislo": vnim["chislo"],
                                     "krasnoe": bool(vnim["chislo"]) and bool(vnim["krasnye"])},
                # после черты: «Жалобы N», последним, тоже через черту, серым - «Выполнено за неделю N» (ссылка на блок
                # «Выполнено важное за неделю» внизу; 0 - серым и не ссылкой)
                "ssylki_dop": [{"kod": zhal["kod"], "nazvanie": "Жалобы", "chislo": zhal["chislo"], "krasnoe": False},
                               {"kod": sdelano["kod"], "nazvanie": "Выполнено за неделю", "chislo": sdelano["chislo"],
                                "krasnoe": False, "seroe": True}]}
    return shablony.TemplateResponse(request, "upravlyayushchij.html", kontekst)


@router.get("/upravlyayushchij/otzyvy")
def otzyvy_temy(request: Request, tema: str = "", vid: str = "", period: str = ""):
    """Страница-фильтр: нажал на число - открывается список именно этих отзывов: отзывы одной темы одного вида за
    период. Строки берутся из того же svodka.za_period, что и таблица дашборда, - числа совпадают.

    tema и vid сверяются со словарями данных (в SQL не попадают); неизвестный вид - 404, неизвестная тема - пустой
    список. Тема «не определена» - пустой код (tema=).
"""
    sessiya = trebuetsya_rol(request, "upravlyayushchij")
    if vid not in VIDY_SPISKOV:
        raise HTTPException(status_code=404, detail="Нет такого списка")
    with soedinenie() as conn:
        svodka_d = svodka.za_period(conn, sessiya["klinika_id"], period)
    funkciya, okno_kod = VIDY_SPISKOV[vid]
    stroki, nazvanie = funkciya(svodka_d, tema)
    okno, stroka_perioda = _okno(okno_kod, svodka_d)
    zagolovok = f"{nazvanie} ({len(stroki)}) — {okno}"
    return shablony.TemplateResponse(request, "upravlyayushchij_otzyvy.html", {
        # опасные - порядок svodka (залежавшиеся первыми), остальные - «красные выше, свежие выше»
        "sessiya": sessiya, "zagolovok": zagolovok,
        "stroki": stroki if vid in ("opasnye", "opasnye_dolgo") else metki.sortirovat(stroki), "period": svodka_d["kod"],
        "stroka_perioda": stroka_perioda})


# ---------- от числа - к этим отзывам. Вид списка -> функция, которая берёт строки из того же svodka.za_period, что
# считает число на дашборде (число = len этих строк). Новый вид - одна строка словаря. ----------

def _tema_zhalob(vid: str):
    """Ячейка таблицы «На что жалуются и почему уходят» / строка графика «На что жалуются»: жалобы, ушли, могут уйти."""
    def f(d: dict, tema: str):
        najdeno = next((t for t in d["zhaloby_uhod"]["temy"] if t["kod"] == tema), None)
        pokaz = najdeno["pokaz"] if najdeno else metki._nazvaniya_tem().get(tema, "")
        return (najdeno[vid] if najdeno else []), f"{pokaz or svodka.TEMA_NE_OPREDELENA} — {svodka.VIDY_TEMY[vid]}"
    return f


def _tema_pohvaly(d: dict, tema: str):
    najdeno = next((t for t in d["hvalyat"]["temy"] if t["kod"] == tema), None)
    pokaz = najdeno["pokaz"] if najdeno else svodka.TEMY_POHVAL.get(tema, "")
    return (najdeno["otzyvy"] if najdeno else []), f"{pokaz or svodka.TEMA_NE_OPREDELENA} — {svodka.VIDY_TEMY['hvalyat']}"


def _tema_za_god(d: dict, tema: str):
    """Колонка «За 12 мес.»: жалобы темы за 12 месяцев, от выбранного периода не зависят."""
    najdeno = d["zhaloby_uhod"]["za_god_temy"].get(tema)
    pokaz = najdeno["pokaz"] if najdeno else metki._nazvaniya_tem().get(tema, "")
    return (najdeno["otzyvy"] if najdeno else []), f"{pokaz or svodka.TEMA_NE_OPREDELENA} — {svodka.VIDY_TEMY['god']}"


def _iz(klyuch_puti: tuple, nazvanie: str):
    """Строки из svodka_d по пути ключей (нет данных - пустой список) и постоянный заголовок."""
    def f(d: dict, _tema: str):
        znachenie = d
        for k in klyuch_puti:
            znachenie = (znachenie or {}).get(k)
        return (znachenie or []), nazvanie
    return f


# vid: (функция строк, окно: period - выбранный период, god - 12 месяцев, seychas - от периода не зависит;
# period в адресе у «god» и «seychas» - только чтобы «назад» вернул на тот же период дашборда)
VIDY_SPISKOV = {
    "zhaloby": (_tema_zhalob("zhaloby"), "period"),
    "ushli": (_tema_zhalob("ushli"), "period"),
    "mogut": (_tema_zhalob("mogut"), "period"),
    "hvalyat": (_tema_pohvaly, "period"),
    "god": (_tema_za_god, "god"),
    "hvalyat_obshchie": (_iz(("hvalyat", "obshchie", "otzyvy"), "Хвалят общими словами"), "period"),
    "horoshie": (_iz(("hvalyat", "otzyvy"), "Хорошие отзывы"), "period"),
    "opasnye": (_iz(("opasnye_otzyvy",), "Опасные отзывы без ответа"), "seychas"),
    # сроки управляющего - рекомендации: «из них ждут больше суток: N» - ссылка на эти отзывы
    "opasnye_dolgo": (_iz(("opasnye_dolgo_otzyvy",), "Опасные отзывы без ответа больше суток"), "seychas"),
    "prosrocheno": (_iz(("prosrocheno",), "Просрочено администратором"), "seychas"),
    "starye_ostalos": (_iz(("starye_ostalos",), "Старые отзывы (до подключения) без ответа"), "seychas"),
    # как у администратора (/spisok/otzyvy?vid=nedelya_starye)
    "starye_otvecheno": (_iz(("starye_otvecheno",), "Старых отвечено"), "nedelya"),
}


def _okno(kod: str, d: dict) -> tuple[str, str]:
    """(окно в заголовке, серая строка под ним)."""
    if kod == "god":
        return "последние 12 месяцев", "за 12 месяцев до сегодняшнего дня"
    if kod == "seychas":
        return "сейчас", "на сегодня, не зависит от выбранного периода"
    if kod == "nedelya":
        return "последние 7 дней", "за последние 7 дней, не зависит от выбранного периода"
    return f"последние {d['dnej']} дней", f"с {d['nachalo_tekst']} по {d['konec_tekst']}"


MAKS_POISKA_VSE = 200


def _vse_otzyvy(conn, klinika_id: int, seychas) -> list[dict]:
    """Все отзывы клиники за всё время: {"put", "status", "den", "otzyv_id", "avtor", "tekst", "stroka"}.

    «За всё время» у управляющего - за всё время, как у администратора (не только 12 месяцев: иначе более старые он не
    находил бы). Даты выбирает маршрут (granicy_vse)."""
    rows = conn.execute(
        "SELECT o.id AS otzyv_id, o.avtor AS avtor, r.syroe AS syroe, z.zakryl AS zakryl, v.pl_data AS pl_data, "
        "v.pl_izmenen AS pl_izmenen, v.bylo_zvezd AS bylo_zvezd, v.bylo_tekst AS bylo_tekst, v.udalen_kogda AS udalen_kogda, "
        "z.opublikovano_kogda AS opublikovano_kogda, z.zakryto AS zakryto, r.ne_pro_nas AS ne_pro_nas, "
        "v.otvet AS v_otvet, v.tekst_admin AS v_tekst_admin, "
        + metki.polya_sql(conn) + " "   # фрагмент - константы кода
        "FROM otzyvy o JOIN zadachi z ON z.otzyv_id = o.id LEFT JOIN razbor r ON r.otzyv_id = o.id "
        "LEFT JOIN otvety v ON v.otzyv_id = o.id "
        "WHERE o.klinika_id = ? "
        "ORDER BY o.data DESC, o.id DESC", (klinika_id,)).fetchall()
    zapisi = []
    for r in rows:
        avtor = avtory.imya(r["avtor"], r["syroe"])     # имя автора - в «Все отзывы клиники»
        stroka = {**metki.stroka(r, seychas), "avtor": avtor}
        sost = sostoyanie.sostoyanie({"status": r["m_status"], "zakryl": r["zakryl"], "komu": r["m_komu"]})
        if sost == sostoyanie.ZHDET_POLNOGO:     # лежит в части «Идёт разбор», метка - какой этап
            stroka["metki"] = list(stroka["metki"]) + [marshruty_spisok.metka_korotkogo()]
        stroka["metki"] = list(stroka["metki"]) + marshruty_spisok.metki_ploshchadki(
            r["m_status"], r["zakryl"], r["pl_data"], r["m_data"], r["pl_izmenen"],
            {"bylo_zvezd": r["bylo_zvezd"], "bylo_tekst": r["bylo_tekst"], "zvezd": r["m_zvezd"], "tekst": r["m_tekst"],
             "udalen_kogda": r["udalen_kogda"]})
        # закрытый отзыв: серая строка «опубликовано … / ответил: …», «Ответ на площадке …» или «Закрыто без ответа:
        # <причина> …» (marshruty_spisok.o_zakrytii); метка с теми же словами без даты в строке не повторяется
        stroka["o_zakrytii"] = marshruty_spisok.o_zakrytii(sost, {
            "opublikovano_kogda": r["opublikovano_kogda"], "zakryto": r["zakryto"], "zakryl": r["zakryl"],
            "put": r["m_put"], "ne_pro_nas": r["ne_pro_nas"], "v_otvet": r["v_otvet"], "v_tekst_admin": r["v_tekst_admin"],
            "bylo_zvezd": r["bylo_zvezd"], "zvezd": r["m_zvezd"], "bylo_tekst": r["bylo_tekst"], "tekst": r["m_tekst"]})
        # у отвеченного в кабинете («опубликовано … · ответил: <кто>») серой «Ответ на площадке» нет
        if sost in (sostoyanie.OTVET_NA_PLOSHCHADKE, sostoyanie.OTVECHEN):
            stroka["metki"] = [m for m in stroka["metki"] if m["tekst"] != marshruty_spisok.TEKST_OTVET_PLOSHCHADKA]
        zapisi.append({"put": r["m_put"], "status": r["m_status"], "zakryl": r["zakryl"], "den": str(r["m_data"] or "")[:10],
                       "otzyv_id": r["otzyv_id"], "avtor": avtor, "tekst": r["m_tekst"], "stroka": stroka})
    return zapisi


@router.get("/upravlyayushchij/vse")
def upravlyayushchij_vse(request: Request, peredano: str | None = None, q: str = "", period: str = "", s: str = "",
                         po: str = "", propushcheno: str | None = None):
    """«Просмотреть все отзывы» управляющего: блоков дашборда нет, один раскрытый
    список «Все отзывы клиники» за 12 месяцев: «Без ответа» / «Идёт разбор» / «Отвеченные» -> «Плохие» / «Хорошие» /
    «Прочие», по дате отзыва; фильтр дат с «за всё время» (кнопок периода нет), поиск в выбранных датах. Галочки и
    массовая передача - как были.
"""
    sessiya = trebuetsya_rol(request, "upravlyayushchij")
    seychas = obshchee.seychas()
    q = (q or "").strip()[:MAKS_POISKA_VSE]
    iskat = marshruty_spisok._dlya_poiska(q)
    ot, do, vybran = marshruty_spisok.granicy_vse(period, s, po, seychas.date(), q)    # поиск - в выбранных датах; старое - «за всё время» (M-1)
    with soedinenie() as conn:
        vse_zapisi = _vse_otzyvy(conn, sessiya["klinika_id"], seychas)
    zapisi = [z for z in vse_zapisi
              if marshruty_spisok.v_granicah(z["den"], ot, do) and marshruty_spisok.nashlos(iskat, z["avtor"], z["tekst"])]
    vse = marshruty_spisok.vse_kontekst("/upravlyayushchij/vse", zapisi, vybran, ot, do, q, True, "vse",
                                        marshruty_spisok.samyj_rannij(z["den"] for z in vse_zapisi), seychas.date())
    vse["pusto"] = "Ничего не найдено" if q else "Отзывов нет"
    return shablony.TemplateResponse(request, "upravlyayushchij_vse.html",
                                     {"sessiya": sessiya, "vse": vse,
                                      "soobshchenie": soobshchenie_peredano(peredano, propushcheno=propushcheno)})


@router.post("/upravlyayushchij/otzyv/{otzyv_id}/opublikoval")
def opublikoval(request: Request, otzyv_id: int, status_bylo: str = Form("")):
    sessiya = trebuetsya_rol(request, "upravlyayushchij")
    with soedinenie() as conn:
        z = _zadacha(conn, otzyv_id, sessiya["klinika_id"])
        if marshruty_kartochka.ustarela(z, status_bylo):      # повторный клик / устаревшая страница
            return RedirectResponse(f"/otzyv/{otzyv_id}", status_code=303)
        if z["status"] == "otkryta" and marshruty_kartochka.otvet_ne_nuzhen_v_baze(conn, otzyv_id, sessiya["klinika_id"]):
            return RedirectResponse(f"/otzyv/{otzyv_id}", status_code=303)      # не ответ - «Закрыть без ответа»
        opublikovat(conn, z, sessiya["klinika_id"])
    return RedirectResponse("/upravlyayushchij", status_code=303)


def _oshibka(request: Request, tekst: str, kod: int):
    return shablony.TemplateResponse(request, "oshibka.html", {"tekst": tekst}, status_code=kod)


NE_NA_PROSMOTRE = "Этот отзыв не на проверке и пациент по нему не отмечен как вышедший на связь"


def _prosmotreno(request: Request, otzyv_id: int, zametka: str, deystvie: str):
    """«Просмотрено»: одна кнопка вместо «Проверил» и «Видел» ставит обе отметки -
    zadachi.upr_razobrano (отзыв уходит из «Проверить» в «Просмотрено N») и upr_videl (уходит из «Пациент вышел на
    связь»).

    Отметка ставится там, где она что-то значит: upr_razobrano - если ответ администратора сейчас на проверке
    (kopiya.na_razbore_sejchas), upr_videl - если отмечено «Пациент вышел на связь: да»; нет ни того, ни другого - 400.
    Заметка необязательна, видна только управляющему: в upr_zametka и / или upr_videl_zametka (по тем же условиям).
    Повторное нажатие обновляет заметку, время первой отметки сохраняется. Статус задачи и сроки не меняются. deystvie -
    имя действия в журнале («prosmotreno»; прежние адреса /razobral и /videl пишут своё имя).
"""
    sessiya = trebuetsya_rol(request, "upravlyayushchij")
    zametka = zametka.strip()
    with soedinenie() as conn:
        z = _zadacha(conn, otzyv_id, sessiya["klinika_id"])
        if len(zametka) > MAKS_KOMMENTARIJ:
            return _oshibka(request, "Заметка длиннее 1000 знаков", 400)
        r = conn.execute(
            "SELECT r.kopiya_upr, r.opasnyj FROM razbor r JOIN otzyvy o ON o.id = r.otzyv_id WHERE o.id = ? AND o.klinika_id = ?",
            (otzyv_id, sessiya["klinika_id"])).fetchone()
        kody = kopiya.iz_kolonki(r["kopiya_upr"]) if r is not None else []
        opasnyj = r["opasnyj"] if r is not None else None
        # до публикации отзыв не на разборе; свой ответ управляющего - тоже не на проверке;
        # опасный, закрытый ответом клиники на площадке, - на проверке
        na_proverke = kopiya.na_razbore_sejchas(kody, z["status"], z["zakryl"], opasnyj, z["staryj"], z["komu"])
        bylo = dict(conn.execute("SELECT obratilsya, upr_razobrano, upr_zametka, upr_videl, upr_videl_zametka "
                                 "FROM zadachi WHERE id = ?", (z["id"],)).fetchone())
        svyaz_da = bylo.pop("obratilsya") == "da"
        if not na_proverke and not svyaz_da:
            return _oshibka(request, NE_NA_PROSMOTRE, 400)
        seychas = obshchee.seychas().isoformat(timespec="seconds")
        stalo = {}
        if na_proverke:
            stalo |= {"upr_razobrano": bylo["upr_razobrano"] or seychas, "upr_zametka": zametka}
        if svyaz_da:
            stalo |= {"upr_videl": bylo["upr_videl"] or seychas, "upr_videl_zametka": zametka}
        zhurnal.zapisat_polya(conn, otzyv_id, sessiya["klinika_id"], "upravlyayushchij", deystvie,
                              {k: bylo[k] for k in stalo}, stalo)
        sets = ", ".join(f"{k} = ?" for k in stalo)          # имена колонок - константы кода выше
        conn.execute(f"UPDATE zadachi SET {sets} WHERE id = ? AND klinika_id = ?",
                     (*stalo.values(), z["id"], sessiya["klinika_id"]))
    return RedirectResponse("/upravlyayushchij", status_code=303)


@router.post("/upravlyayushchij/otzyv/{otzyv_id}/prosmotreno")
def prosmotreno(request: Request, otzyv_id: int, zametka: str = Form("")):
    """Кнопка «Просмотрено» в карточке управляющего."""
    return _prosmotreno(request, otzyv_id, zametka, "prosmotreno")


# прежние адреса кнопок «Проверил» и «Видел» (открытые до обновления страницы, закладки) - то же «Просмотрено»
@router.post("/upravlyayushchij/otzyv/{otzyv_id}/razobral")
def razobral(request: Request, otzyv_id: int, zametka: str = Form("")):
    return _prosmotreno(request, otzyv_id, zametka, "razobral")


@router.post("/upravlyayushchij/otzyv/{otzyv_id}/videl")
def videl(request: Request, otzyv_id: int, zametka: str = Form("")):
    return _prosmotreno(request, otzyv_id, zametka, "videl")


@router.get("/upravlyayushchij/svyaz")
def svyaz_spisok(request: Request, period: str = "", vid: str = ""):
    """Список из строки «Пациент вышел на связь: N»: те же строки,
    что считает «Статистика за период» (svodka.za_period -> svyaz), - числа совпадают. vid сверяется со словарём
    (остался один вид - пустой; прежний адрес vid=vernuli - 404)."""
    sessiya = trebuetsya_rol(request, "upravlyayushchij")
    if vid not in svyaz.VIDY:
        raise HTTPException(status_code=404, detail="Нет такого списка")
    with soedinenie() as conn:
        svodka_d = svodka.za_period(conn, sessiya["klinika_id"], period)
    stroki = svodka_d["svyaz"]["vse"]
    zagolovok = f"{svyaz.VIDY[vid]} ({len(stroki)}) — последние {svodka_d['dnej']} дней"
    return shablony.TemplateResponse(request, "upravlyayushchij_otzyvy.html", {
        "sessiya": sessiya, "zagolovok": zagolovok, "stroki": stroki, "period": svodka_d["kod"],
        "stroka_perioda": f"по дате отметки «Пациент вышел на связь»: с {svodka_d['nachalo_tekst']} по {svodka_d['konec_tekst']}"})


@router.get("/upravlyayushchij/izmeneniya")
def izmeneniya_spisok(request: Request, period: str = "", vid: str = "povysili", okno: str = ""):
    """Списки из строк «Повысили оценку после ответа: N» и «Отзывов удалено с площадки: N» «Статистики за период»: те же
    строки, что считает svodka.za_period (число = len списка). vid сверяется со словарём.

    okno=7: удалённые за последние 7 дней - строка «Удалено с площадки за 7 дней» блока «Требует вашего внимания»
    (izmeneniya.udaleno_za_nedelyu - те же строки)."""
    sessiya = trebuetsya_rol(request, "upravlyayushchij")
    if vid not in izmeneniya.VIDY:
        raise HTTPException(status_code=404, detail="Нет такого списка")
    if okno == str(izmeneniya.DNEJ_UDALENO_VNIMANIE) and vid == "udaleny":
        seychas = obshchee.seychas()
        with soedinenie() as conn:
            u = izmeneniya.udaleno_za_nedelyu(conn, sessiya["klinika_id"], seychas)
            stroki = izmeneniya.za_period(conn, sessiya["klinika_id"], u["nachalo"], u["konec"], seychas)["udaleny"]
        return shablony.TemplateResponse(request, "upravlyayushchij_otzyvy.html", {
            "sessiya": sessiya, "stroki": stroki, "period": svodka.PERIOD_PO_UMOLCHANIYU,
            "zagolovok": f"{izmeneniya.VIDY[vid]} ({len(stroki)}) — последние {izmeneniya.DNEJ_UDALENO_VNIMANIE} дней",
            "stroka_perioda": f"с {obshchee.format_daty(u['nachalo'])} по {obshchee.format_daty(u['konec'])}"})
    with soedinenie() as conn:
        svodka_d = svodka.za_period(conn, sessiya["klinika_id"], period)
    stroki = svodka_d["izmeneniya"][vid]
    return shablony.TemplateResponse(request, "upravlyayushchij_otzyvy.html", {
        "sessiya": sessiya, "zagolovok": f"{izmeneniya.VIDY[vid]} ({len(stroki)}) — последние {svodka_d['dnej']} дней",
        "stroki": stroki, "period": svodka_d["kod"],
        "stroka_perioda": f"с {svodka_d['nachalo_tekst']} по {svodka_d['konec_tekst']}"})


@router.post("/upravlyayushchij/otzyv/{otzyv_id}/peredat")
def peredat(request: Request, otzyv_id: int, kommentarij: str = Form(""), srok: str = Form("")):
    """Передача администратору с необязательным комментарием - из карточки любого отзыва своей
    клиники. Обязателен комментарий только в другую сторону - администратор передаёт управляющему.

    Управляющий имеет доступ ко всем отзывам и может передать любой администратору, в том числе уже опубликованный.
    Отзыв либо у администратора, либо у управляющего: хозяин задачи один - поле komu.

    - свой опасный (komu «управляющий», открыт): срок - до конца следующего дня от передачи, у старых срока нет;
    - вернувшийся (передал администратор, «передана»): прежний статус и срок;
    - открытая задача администратора: остаётся открытой, срок прежний, попадает в «Переданы управляющим» с комментарием;
    - уже опубликованный («отвечена»): задача снова открыта у администратора, срок - как у своего опасного; srok_polnyj
      сбрасывается (иначе карточка снова попросит короткий ответ), отметка закрытия снимается.
    razbor.komu остаётся прежним; маршрут задаёт человек (peredal), поэтому importer такие задачи не пересчитывает.
"""
    sessiya = trebuetsya_rol(request, "upravlyayushchij")
    kommentarij = kommentarij.strip()
    with soedinenie() as conn:
        z = _zadacha(conn, otzyv_id, sessiya["klinika_id"])
        # комментарий управляющего администратору необязателен; ограничена только длина
        if len(kommentarij) > MAKS_KOMMENTARIJ:
            return _oshibka(request, TEKST_DLINNYJ_KOMMENTARIJ, 400)
        srok_upr = None
        if srok.strip():
            # срок от управляющего - необязательная дата; не раньше сегодняшнего дня
            den = sroki.v_datu(srok.strip())
            po_umolchaniyu = srok_po_umolchaniyu(z)
            # прошедший срок модуля, присланный как есть (значение поля по умолчанию), - это «срок модуля», не ошибка
            if den is None or (den < obshchee.seychas().date() and den != po_umolchaniyu):
                return _oshibka(request, "Срок — дата не раньше сегодняшнего дня", 400)
            byl_upr = sroki.v_datu(sroki.iz_iso(z.get("srok_upr")))
            if den != po_umolchaniyu or den == byl_upr:
                srok_upr = sroki.konec_dnya(den).isoformat(timespec="seconds")
        _peredat_odnu(conn, z, kommentarij, sessiya["klinika_id"], srok_upr)
    return RedirectResponse("/upravlyayushchij?peredano=1", status_code=303)      # сообщение на дашборде


def _status_i_srok(z: dict, seychas) -> tuple[str, str | None, bool]:
    """(новый статус, срок модуля, сбросить ли srok_polnyj) при передаче администратору - правила docstring peredat."""
    novyj_srok = (None if z["staryj"] else      # у старых (архив) срока нет, как и раньше
                  sroki.konec_dnya(seychas.date() + timedelta(days=1)).isoformat(timespec="seconds"))
    if z["status"] == "otvechena":
        return "otkryta", novyj_srok, True
    if z["status"] == "peredana":
        return ("korotkij_opublikovan" if z["korotkij_opublikovan_kogda"] else "otkryta"), z["srok"], False
    # задача управляющего (свой опасный, грубость, «к руководству») срока не имеет - получает срок от передачи
    if z["komu"] == "upravlyayushchij" and not z["srok"]:
        return z["status"], novyj_srok, False
    return z["status"], z["srok"], False


@router.post("/upravlyayushchij/otzyv/{otzyv_id}/otkryt-snova")
def otkryt_snova(request: Request, otzyv_id: int, status_bylo: str = Form("")):
    """«Открыть снова»: отвеченный или закрытый без
    ответа отзыв снова открыт, задача - у управляющего (komu), дальше - ответить, закрыть, передать, как обычно. Только
    управляющему (администратору кнопку не даём: у него отзыв открывается сам, если ответа на площадке нет).

    Срок - то же правило, что при передаче администратору уже отвеченного (_status_i_srok, ветка «otvechena»): до конца
    следующего дня от нажатия, у старого отзыва (до подключения) - без срока; srok_polnyj сбрасывается (один полный
    ответ, без короткого этапа), отметка закрытия (zakryto, zakryl) снимается, срок от управляющего (srok_upr) - тоже.
    peredal = «управляющий»: маршрут задал человек - загрузка (importer.prostavit_hozyaev, peresschitat_otkrytye) не
    вернёт задачу администратору и не пересчитает срок. Тонкости (статистика «в срок», старые отзывы) пока не продуманы.
    Не отвеченный, повторное нажатие, устаревшая страница - ничего не меняется."""
    sessiya = trebuetsya_rol(request, "upravlyayushchij")
    with soedinenie() as conn:
        z = _zadacha(conn, otzyv_id, sessiya["klinika_id"])
        if z["status"] != "otvechena" or marshruty_kartochka.ustarela(z, status_bylo):
            return RedirectResponse(f"/otzyv/{otzyv_id}", status_code=303)
        seychas = obshchee.seychas()
        status, srok, _sbros = _status_i_srok(z, seychas)
        bylo = dict(conn.execute("SELECT komu, status, srok, srok_polnyj, srok_upr, zakryto, zakryl, peredal "
                                 "FROM zadachi WHERE id = ?", (z["id"],)).fetchone())
        stalo = {"komu": "upravlyayushchij", "status": status, "srok": srok, "srok_polnyj": None, "srok_upr": None,
                 "zakryto": None, "zakryl": None, "peredal": "управляющий"}
        cur = conn.execute(
            "UPDATE zadachi SET komu = ?, status = ?, srok = ?, srok_polnyj = NULL, srok_upr = NULL, zakryto = NULL, "
            "zakryl = NULL, peredal = ? WHERE id = ? AND klinika_id = ? AND status = 'otvechena'",
            ("upravlyayushchij", status, srok, "управляющий", z["id"], sessiya["klinika_id"]))
        if cur.rowcount == 1:
            zhurnal.zapisat_polya(conn, otzyv_id, sessiya["klinika_id"], "upravlyayushchij", "otkryl_snova", bylo, stalo)
            # ответ клиники, который висел на площадке в момент «Открыть снова», - отдельной строкой журнала (поле PL_TEKST_PRI_OTKRYTII): загрузка ответов площадки закроет эту
            # задачу только НОВЫМ ответом (otvety_ploshchadki.derzhat_otkrytoj). Ответа не было - пустая строка
            v = conn.execute("SELECT pl_tekst FROM otvety WHERE otzyv_id = ?", (otzyv_id,)).fetchone()
            zhurnal.zapisat(conn, otzyv_id, sessiya["klinika_id"], "upravlyayushchij", "otkryl_snova",
                            otvety_ploshchadki.PL_TEKST_PRI_OTKRYTII, None, (v["pl_tekst"] if v else None) or "")
    return RedirectResponse(f"/otzyv/{otzyv_id}", status_code=303)


def srok_po_umolchaniyu(z: dict):
    """Дата срока модуля, которую получит задача при передаче без своего срока (для поля «Срок»); нет срока - None."""
    return sroki.v_datu(sroki.iz_iso(_status_i_srok(z, obshchee.seychas())[1]))


def _peredat_odnu(conn, z: dict, kommentarij: str, klinika_id, srok_upr: str | None = None) -> None:
    """Передача одной задачи администратору (правила - в docstring peredat). Задача у отзыва одна (поле komu): повторная
    передача не создаёт новую, а обновляет комментарий и время (задача не дублируется). srok_upr - срок от управляющего:
    если задан, он главный - становится сроком задачи; без него - срок модуля, прежний срок от управляющего снимается.
    """
    seychas = obshchee.seychas()
    status, srok, srok_polnyj_sbros = _status_i_srok(z, seychas)
    if srok_upr:
        srok = srok_upr
    elif z.get("srok_upr") and srok == z["srok"]:
        srok_upr = z["srok_upr"]           # повторная передача без своего срока: прежний срок от управляющего остаётся
    bylo = conn.execute("SELECT komu, status, srok, srok_upr, peredano_kommentarij FROM zadachi WHERE id = ?",
                        (z["id"],)).fetchone()
    zhurnal.zapisat_polya(conn, z["otzyv_id"], klinika_id, "upravlyayushchij", "peredal_administratoru", dict(bylo),
                          {"komu": "administrator", "status": status, "srok": srok, "srok_upr": srok_upr,
                           "peredano_kommentarij": kommentarij})
    conn.execute(
        "UPDATE zadachi SET komu = 'administrator', status = ?, peredal = 'управляющий', peredano_kogda = ?, "
        "peredano_kommentarij = ?, srok = ?, srok_upr = ?, "
        "srok_polnyj = CASE WHEN ? THEN NULL ELSE srok_polnyj END, "
        "zakryto = CASE WHEN ? THEN NULL ELSE zakryto END, zakryl = CASE WHEN ? THEN NULL ELSE zakryl END "
        "WHERE id = ? AND klinika_id = ?",
        (status, seychas.isoformat(timespec="seconds"), kommentarij, srok, srok_upr,
         srok_polnyj_sbros, srok_polnyj_sbros, srok_polnyj_sbros, z["id"], klinika_id))
    # peredano_kommentarij хранит только последний комментарий; вся переписка передач - в ленте заметок; пустой
    # комментарий (он необязателен) пустой заметкой в ленту не пишется
    if kommentarij:
        zametki.dobavit(conn, z["otzyv_id"], klinika_id, "upravlyayushchij", kommentarij, "administratoru")


MAKS_OTMECHENO = 500      # сколько отзывов можно передать одним нажатием (защита от огромного запроса)


@router.post("/upravlyayushchij/peredat-neskolko")
def peredat_neskolko(request: Request, otzyv_id: list[int] = Form(default=[]), kommentarij: str = Form("")):
    """Массовая передача администратору со страницы «Просмотреть все»: отмеченные галочками отзывы передаются разом,
    один общий комментарий для всех отмеченных, необязательный.

    Сначала проверяются все отзывы (чужой или несуществующий - 404, ничего не меняется), потом передаются тем же
    правилом, что из карточки; повторно отмеченный id передаётся один раз.
    Отвеченные (status «otvechena») массово не передаются - пропускаются («Выбрать все» снова открывало бы весь архив со
    сроком на завтра); открыть отвеченный заново можно только из его карточки, по одному.
"""
    sessiya = trebuetsya_rol(request, "upravlyayushchij")
    kommentarij = kommentarij.strip()
    idy = list(dict.fromkeys(otzyv_id))
    if not idy:
        return _oshibka(request, "Отметьте отзывы, которые передаёте", 400)
    if len(idy) > MAKS_OTMECHENO:
        return _oshibka(request, f"За один раз можно передать не больше {MAKS_OTMECHENO} отзывов", 400)
    if len(kommentarij) > MAKS_KOMMENTARIJ:            # комментарий необязателен, только длина
        return _oshibka(request, TEKST_DLINNYJ_KOMMENTARIJ, 400)
    with soedinenie() as conn:
        zadachi = [_zadacha(conn, i, sessiya["klinika_id"]) for i in idy]
        peredat_ih = [z for z in zadachi if z["status"] != "otvechena"]
        for z in peredat_ih:
            _peredat_odnu(conn, z, kommentarij, sessiya["klinika_id"])
    propushcheno = len(zadachi) - len(peredat_ih)
    hvost = f"&propushcheno={propushcheno}" if propushcheno else ""
    return RedirectResponse(f"/upravlyayushchij/vse?peredano={len(peredat_ih)}{hvost}", status_code=303)
