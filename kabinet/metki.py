"""Метки для управляющего, «про что отзыв» и порядок строк и списков экрана управляющего.

Метки - словами управляющего (не служебные коды), цветными бейджами; «про что» - в каждой строке; важное бросается в
глаза: красное выше, число красным.

Правила модуля: время - только аргументом seychas (obshchee.seychas() вызывает тот, кто зовёт); внутренние коды (vred,
grubost…) наружу не отдаются, только тексты меток; модуль не импортирует kopiya, svodka, vazhnoe (они импортируют его).
"""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import timedelta

from . import obshchee, ochered, sroki

# (внутренний ключ, текст метки, цвет) в порядке показа: красные, серые.
# Правило цвета: опасное, срочное и отрицательное - красный; среднее - серый; положительное (хвалят) - зелёный. Жалобы
# на сотрудника / лечение и «Просят руководство» - красные, «Предложение» - серое
METKI = (
    ("zdorovye", "Риск для здоровья", "krasnyj"),
    ("sud", "Грозят жалобой или судом", "krasnyj"),
    ("dengi", "Вопрос по деньгам", "krasnyj"),
    ("sterilnost", "Стерильность", "krasnyj"),
    ("bez_otveta", "Срок ответа вышел", "krasnyj"),     # не «Без ответа» - путалось с разделом
    # повторное недовольство после ответа (kabinet/izmeneniya.py). В списках - «Изменил отзыв
    # · 4★ → 2★» с цветом по оценке (metki_upravlyayushchego подставляет оценки); без прежней оценки - эта метка: оценка
    # до правки неизвестна - серая «Изменил отзыв» без звёзд
    ("napisal_snova", "Изменил отзыв", "seryj"),
    ("sotrudnik", "Грубость", "krasnyj"),
    ("lechenie", "Жалоба на лечение", "krasnyj"),
    ("rukovodstvo", "Просят руководство", "krasnyj"),
    ("predlozhenie", "Предложение", "seryj"),
    ("ushel", "Ушёл к другим", "krasnyj"),           # отрицательное - красный
    ("mozhet_ujti", "Может уйти", "krasnyj"),
)
KLASS = {"krasnyj": "s1-hi", "oranzhevyj": "s1-med", "sinij": "s1-sin", "seryj": "s1-ser", "tema": "s1-tema",
         "zelenyj": "s1-zel", "horoshij": "s1-horoshij"}          # зелёный - хорошее и сделанное

# виды опасности цепочки (razbor.opasnyj) -> ключ метки; «без согласия» тоже риск для здоровья (толкование 3)
OPASNOST = {"vred": "zdorovye", "soglasie": "zdorovye", "ugroza": "sud", "chek": "dengi", "sterilnost": "sterilnost"}
# причины копии управляющему (razbor.kopiya_upr) -> ключ метки; «opasnyj» - не метка, а маршрут
PRICHINY = {"grubost": "sotrudnik", "lechenie": "lechenie", "rukovodstvo": "rukovodstvo", "predlozhenie": "predlozhenie",
            "napisal_snova": "napisal_snova"}

DLINA_PRO_CHTO = 80
DLINA_KOMMENTARIYA = 80   # комментарий управляющего в строке «Переданы управляющим»
BEZ_TEKSTA = "Отзыв без текста"

_TEKST = {k: t for k, t, _ in METKI}
_CVET = {k: c for k, _, c in METKI}


def _kody(znachenie) -> list[str]:
    """Коды из списка или JSON-текста; битое, пустое, не список -> []."""
    if isinstance(znachenie, (list, tuple)):
        r = znachenie
    else:
        try:
            r = json.loads(znachenie or "[]")
        except (TypeError, ValueError):
            return []
    return [str(k) for k in r] if isinstance(r, list) else []


def _sloy(s) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def bez_otveta(polya: dict, seychas) -> bool:
    """«Без ответа»: ответа нет совсем и время вышло. Сроки управляющего - рекомендации, поэтому метки не даёт - только
    поднимает строку управляющего в списке (поле vyshe).

    Только статусы «открыта» и «передана», не старый отзыв. Время вышло, если: нужна помощь сейчас (новый); свой опасный
    управляющего дольше первых суток (конец следующего дня после даты отзыва); срок задачи прошёл. Опубликованный
    короткий ответ метки не даёт.
"""
    if polya.get("status") not in ("otkryta", "peredana") or polya.get("staryj"):
        return False
    novyj = bool(polya.get("novyj"))
    if polya.get("pomoshch_seychas") and novyj:
        return True
    # свой опасный (маршрут цепочки - управляющий): срока нет, после первых суток - «без ответа». Грубость и «к
    # руководству» управляющего тоже без срока, но время у них не «выходит»: сроков управляющему нет
    if (polya.get("komu") == "upravlyayushchij" and novyj and not polya.get("srok")
            and (polya.get("razbor_komu", "upravlyayushchij") or "upravlyayushchij") == "upravlyayushchij"):
        d = sroki.v_datu(polya.get("data"))
        if d is not None and seychas > sroki.konec_dnya(d + timedelta(days=1)):
            return True
    srok = ochered.effektivnyj_srok(polya)
    return srok is not None and srok < seychas


def rekomendaciya_upr(polya: dict, seychas) -> dict | None:
    """Сроки управляющего - рекомендации, «срок ответа вышел» у него не бывает. Свой новый опасный управляющего без
    ответа - серая «рекомендуем ответить до ДД.ММ» (первые сутки: до конца следующего дня после даты отзыва), после -
    серая «рекомендовали ответить до ДД.ММ». Красной сроковой метки у управляющего нет."""
    if polya.get("status") != "otkryta" or polya.get("staryj") or not polya.get("novyj"):
        return None
    if polya.get("komu") != "upravlyayushchij" or polya.get("srok"):
        return None
    if (polya.get("razbor_komu", "upravlyayushchij") or "upravlyayushchij") != "upravlyayushchij":
        return None                  # грубость и «к руководству» управляющего - без рекомендации, как без срока
    d = sroki.v_datu(polya.get("data"))
    if d is None:
        return None
    konec = sroki.konec_dnya(d + timedelta(days=1))
    return bejdzh(sroki.zhelatelno_do(konec), "seryj")            # «Желательно до ДД.ММ» (до даты и после)


def metki_upravlyayushchego(polya: dict, seychas) -> list[dict]:
    """ОДНА функция меток управляющего: список {tekst, cvet, klass} без повторов в порядке METKI."""
    est: set[str] = set()
    for kod in _kody(polya.get("opasnyj")):
        if kod in OPASNOST:
            est.add(OPASNOST[kod])
    kody_prichin = _kody(polya.get("kopiya_upr"))
    for kod in kody_prichin:
        if kod in PRICHINY:
            est.add(PRICHINY[kod])
    if polya.get("predlozhenie"):
        est.add("predlozhenie")
    uhod = _uhod(polya)
    if uhod:
        est.add(uhod)
    # сроки управляющего - рекомендации: красной «Срок ответа вышел» у управляющего нет нигде - ни у своего опасного, ни
    # у переданной ему задачи со старым сроком администратора; вместо неё - серая рекомендация
    itog = []
    for k, t, c in METKI:
        if k not in est:
            continue
        if k == "napisal_snova" and isinstance(polya.get("bylo_zvezd"), int) and isinstance(polya.get("zvezd"), int):
            itog.append(metka_izmeneniya(polya["bylo_zvezd"], polya["zvezd"]))      # «Изменил отзыв · 4★ → 2★»
        else:
            itog.append({"tekst": t, "cvet": c, "klass": KLASS[c]})
    rek = rekomendaciya_upr(polya, seychas)
    if rek:
        itog.append(rek)
    if polya.get("novyj_otzyv_avtora"):
        itog.append(bejdzh(TEKST_NOVYJ_OTZYV, "seryj"))
    if polya.get("nepodtverzhden"):
        itog.append(bejdzh(TEKST_NEPODTVERZHDEN, "seryj"))          # неподтверждённый на 2ГИС
    # метку видит тот, кто ведёт задачу, и когда она передана управляющему (peredana)
    if polya.get("avtor_dopisal") and polya.get("status") in obshchee.OTKRYTYE + ("peredana",):
        itog.insert(0, bejdzh(TEKST_DOPISAL, "seryj"))            # комментарии 2ГИС
    net = metka_net_na_ploshchadke(polya)
    if net:
        itog.insert(0, net)                                          # на площадке ответа нет
    return itog


def vid_otzyva(put) -> str:
    """«plohoj» / «horoshij» / «prochij» (не жалоба, не про нас, без разбора) - одно правило с «Все отзывы»
    (razlozhit_vse) и меткой карточки; по разбору текста (razbor.put)."""
    p = str(put or "")
    if p.startswith("плохой"):
        return "plohoj"
    if p.startswith("хороший"):
        return "horoshij"
    return "prochij"


TEKST_NEPODTVERZHDEN = "Неподтверждённый на 2ГИС"     # отзыв из раздела 2ГИС «Неподтверждённые»
# комментарий автора под отзывом 2ГИС после ответа клиники (= kommentarii.METKA), серая; в списке и в карточке
TEKST_DOPISAL = "Автор дописал комментарий"
# новый отзыв того же автора (у автора есть прошлый отзыв об этой клинике на той же площадке,
# izmeneniya.proshlyj_otzyv_avtora) - серая метка и в строках списков, и в карточке
TEKST_NOVYJ_OTZYV = "Автор написал новый отзыв"
# у кого сейчас задача - одно название во всех списках и в карточке
TEKST_U_UPR = "У управляющего"
# пометка сверки с площадкой (как в карточке) - и в строке списка задач;
# красная, как предупреждение в карточке (срочное - красный)
TEKST_NET_NA_PLOSHCHADKE = "На площадке ответа нет"


def metka_net_na_ploshchadke(polya: dict) -> dict | None:
    """Задача снова открыта сверкой с площадкой (zadachi.net_na_ploshchadke) - красная метка в строке списка."""
    if polya.get("net_na_ploshchadke") and polya.get("status") in obshchee.OTKRYTYE:
        return bejdzh(TEKST_NET_NA_PLOSHCHADKE, "krasnyj")
    return None


def _uhod(polya) -> str:
    """Метки об уходе (красные; не срочные - NE_SROCHNYE): «Ушёл к другим»; плохой отзыв без слов об уходе - «Может
    уйти»; иначе ''."""
    if polya.get("ushel"):
        return "ushel"
    if str(polya.get("put") or "").startswith("плохой"):
        return "mozhet_ujti"
    return ""


# ---------- метки администратора ----------

TEKST_PROSROCHENO = "Просрочено"
# «Нужна срочная помощь» (код pomoshch_seychas в базе прежний)
TEKST_POMOSHCH = "Нужна срочная помощь"


def bejdzh(tekst: str, cvet: str) -> dict:
    """Метка строки: текст, цвет и CSS-класс этого цвета."""
    return {"tekst": tekst, "cvet": cvet, "klass": KLASS[cvet]}


# изменённый отзыв - в списках, «Требует внимания» и на дашборде «Изменил отзыв · 4★ → 2★»,
# в шапке карточки «Автор изменил отзыв · 4★ → 2★»; цвет везде по оценке: упала - красная, выросла - зелёная, та же -
# серая (цифры видны всегда)
TEKST_IZMENIL = "Изменил отзыв"
TEKST_AVTOR_IZMENIL = "Автор изменил отзыв"


def cvet_izmeneniya(bylo_zvezd: int, zvezd: int) -> str:
    return "krasnyj" if zvezd < bylo_zvezd else "zelenyj" if zvezd > bylo_zvezd else "seryj"


def metka_izmeneniya(bylo_zvezd: int, zvezd: int, nachalo: str = TEKST_IZMENIL) -> dict:
    """«Изменил отзыв · 4★ → 2★» (nachalo - начало текста: в карточке «Автор изменил отзыв») с цветом по оценке."""
    return bejdzh(f"{nachalo} · {bylo_zvezd}★ → {zvezd}★", cvet_izmeneniya(bylo_zvezd, zvezd))


def _metka_sroka(polya: dict, seychas) -> dict | None:
    """Срок администратора: красная «Просрочено с ДД.ММ», «Ответить до ДД.ММ»; у старого и переданного срока нет.

    «Нужна срочная помощь» - красная всегда (срок сегодня, а если срока нет - подпись «Нужна срочная помощь»).
"""
    # срок от управляющего (zadachi.srok_upr) действует и у старого отзыва
    if polya.get("status") not in obshchee.OTKRYTYE or (polya.get("staryj") and not polya.get("srok_upr")):
        return None
    ot_upr = sroki.OT_UPRAVLYAYUSHCHEGO if polya.get("srok_upr") else ""
    pomoshch = bool(polya.get("pomoshch_seychas"))
    srok = ochered.effektivnyj_srok(polya)
    if srok is None:
        return bejdzh(TEKST_POMOSHCH, "krasnyj") if pomoshch else None
    srok = srok.astimezone(obshchee.TZ)
    seychas = seychas.astimezone(obshchee.TZ)
    if srok < seychas:
        return bejdzh(sroki.prosrocheno_s(srok), "krasnyj")
    if pomoshch:
        return bejdzh(sroki.otvetit_do(srok), "krasnyj")
    # обычный срок - серым, просроченный - красным
    return bejdzh(sroki.otvetit_do(srok) + ot_upr, "seryj")


TEKST_HOROSHIJ = "Хороший отзыв"            # тема хорошего отзыва в строке администратора (marshruty_spisok._tema)


def metki_administratora(polya: dict, seychas) -> list[dict]:
    """ОДНА функция меток списка администратора: срок, тема словами, серые об уходе.

    Тема приходит готовым словом polya['tema'] (её собирает маршрут); внутренние коды наружу не отдаются.
    """
    metki = []
    # открытая задача с пометкой срочной помощи: красная «Нужна срочная помощь» всегда, метка срока - рядом
    if polya.get("pomoshch_seychas") and polya.get("status") in obshchee.OTKRYTYE:
        metki.append(bejdzh(TEKST_POMOSHCH, "krasnyj"))
    srok = _metka_sroka(polya, seychas)
    if srok and srok["tekst"] != TEKST_POMOSHCH:
        metki.append(srok)
    # метки «Управляющий тоже видит» у администратора нет: ему это не нужно
    tema = _sloy(polya.get("tema"))
    if tema:
        # хороший отзыв - метка зелёная (зелёный - положительные отзывы)
        metki.append(bejdzh(tema, "horoshij" if tema == TEKST_HOROSHIJ else "tema"))
    uhod = _uhod(polya)
    if uhod:
        metki.append(bejdzh(_TEKST[uhod], _CVET[uhod]))
    if polya.get("novyj_otzyv_avtora"):
        metki.append(bejdzh(TEKST_NOVYJ_OTZYV, "seryj"))
    if polya.get("nepodtverzhden"):
        metki.append(bejdzh(TEKST_NEPODTVERZHDEN, "seryj"))           # неподтверждённый на 2ГИС
    if polya.get("avtor_dopisal") and polya.get("status") in obshchee.OTKRYTYE:
        metki.insert(0, bejdzh(TEKST_DOPISAL, "seryj"))             # комментарии 2ГИС
    net = metka_net_na_ploshchadke(polya)
    if net:
        metki.insert(0, net)                                          # на площадке ответа нет
    return metki


# ---------- служебный текст разбора и таблицы маршрутов -> слова для людей ----------

# коды тем, которых нет в таблице маршрутов (tablica-v5): названия - по описаниям в промпте разбора v8
# (prompt-razbor-v8-g4.txt, строки 33-67; исходный промпт прогона в репозиторий не входит)
TEMY_DOP = {
    "bez_soglasiya": "Сделали без согласия",
    "oplata_bez_cheka": "Оплата без чека",
    "rabota_vracha": "Работа врача",
    "bez_boli": "Без боли",
    "vnimatelnost": "Внимательность врача",
    "obyasneniya": "Понятно объяснили",
    "vezhlivost": "Вежливость персонала",
    "udobstvo": "Удобство",
    "chestnost": "Честность",
    "tseny": "Цены",
    "usloviya": "Чистота, оснащение",
}
_NAZVANIYA_TEM: dict[str, dict[str, str]] = {}          # путь таблицы -> {код: название}; читается один раз
_KOD_TEMY = re.compile(r"[a-z]+(?:_[a-z]+)*")
_KOD_V_TEKSTE = re.compile(r"\b[a-z]+(?:_[a-z]+)+\b")
_RESHENIE = re.compile(r"\s*\(\s*решени[еяи]\s+\d+[^()]*\)|\s*[—–-]\s*решени[еяи]\s+\d+\b", re.I)
_VARIANT = re.compile(r"\s*[—–-]?\s*вариант\s+[a-z]+(?:_[a-z]+)*", re.I)
_KOORDINATOR = re.compile(r"([Кк])оординатор")
_POMOSHCH_SEYCHAS = re.compile(r"([Нн])ужна помощь сейчас")


def _nazvaniya_tem() -> dict[str, str]:
    """Названия тем из таблицы маршрутов (KABINET_TABLICA) + TEMY_DOP; таблица читается один раз на путь."""
    from . import nastrojki
    put = str(nastrojki.poluchit().tablica)
    if put not in _NAZVANIYA_TEM:
        try:
            t = json.loads(open(put, encoding="utf-8").read())
            nazv = {str(k): str(v.get("nazvanie") or "") for k, v in (t.get("temy") or {}).items() if isinstance(v, dict)}
        except (OSError, ValueError, AttributeError):
            nazv = {}
        _NAZVANIYA_TEM[put] = {**TEMY_DOP, **{k: v for k, v in nazv.items() if v}}
    return _NAZVANIYA_TEM[put]


def nazvanie_temy(znachenie) -> str:
    """Тема для экрана: название остаётся названием; код темы -> русское название; неизвестный код -> ''."""
    s = _sloy(znachenie)
    if not _KOD_TEMY.fullmatch(s):
        return chistyj_tekst(s)
    return _nazvaniya_tem().get(s, "")


def _kod_slovami(m) -> str:
    nazvanie = _nazvaniya_tem().get(m.group(0), "")
    return nazvanie[:1].lower() + nazvanie[1:] if nazvanie else ""


def chistyj_tekst(tekst) -> str:
    """ОДНА функция очистки служебного текста разбора и таблицы маршрутов перед показом.

    Убирает «(решение NN)» и «— решение NN», «вариант <код>»; коды тем заменяет названиями (неизвестный код убирает);
    «координатор» -> «администратор» (так называется должность в кабинете).
"""
    s = str(tekst or "")
    if not s:
        return ""
    s = _RESHENIE.sub("", s)
    s = _VARIANT.sub("", s)
    s = _KOD_V_TEKSTE.sub(_kod_slovami, s)
    s = _KOORDINATOR.sub(lambda m: ("А" if m.group(1) == "К" else "а") + "дминистратор", s)
    # пометка цепочки «нужна помощь сейчас» на экране - «нужна срочная помощь»
    s = _POMOSHCH_SEYCHAS.sub(lambda m: m.group(1) + "ужна срочная помощь", s)
    s = re.sub(r"[ \t]{2,}", " ", s)
    s = re.sub(r"\s+([,;.)])", r"\1", s)
    s = re.sub(r"\(\s*\)", "", s)
    s = re.sub(r"([,;])\1+", r"\1", s)
    return s.strip(" ,;—-")


def podpis_prichiny(kod) -> str:
    """Подпись причины копии (grubost, lechenie…) словами управляющего; неизвестный код - пустая строка."""
    return _TEKST.get(PRICHINY.get(str(kod), ""), "")


# «Ушёл к другим» / «Может уйти» - красные по цвету (отрицательное), но не срочные: «Может уйти» стоит у каждого плохого
# отзыва, и если бы она поднимала уровень, красными (срочными) стали бы все плохие отзывы - числа и полосы блоков
# перестали бы отличать срочное. Поэтому в уровень (порядок «красные выше», красное число, красная полоса) не входят.
NE_SROCHNYE = {_t for _k, _t, _c in METKI if _k in ("ushel", "mozhet_ujti")}


def uroven(metki: list[dict]) -> int:
    """0 - есть красная (срочная) метка, 1 - есть оранжевая, иначе 2; метки об уходе уровень не поднимают."""
    cveta = {m["cvet"] for m in metki if m.get("tekst") not in NE_SROCHNYE}
    return 0 if "krasnyj" in cveta else 1 if "oranzhevyj" in cveta else 2


def est_krasnye(stroki) -> bool:
    return any(s["uroven"] == 0 for s in stroki)


def obrezat_po_slovu(tekst, dlina: int = DLINA_PRO_CHTO) -> str:
    """Не длиннее dlina знаков (+ «…»), обрезка по целому слову, не посреди слова; одно слово длиннее - по dlina."""
    t = " ".join(str(tekst or "").split())
    if len(t) <= dlina:
        return t
    chast = t[:dlina + 1]
    probel = chast.rfind(" ")
    chast = chast[:probel] if probel > 0 else t[:dlina]
    return chast.rstrip(" ,;:—-") + "…"


def pro_chto(tema, tekst, sut_kratko=None) -> str:
    """«Про что отзыв» в строке списка: есть razbor.sut_kratko - ТОЛЬКО
    суть (без темы и первых слов); сути пока нет - «Тема: первые слова…», обрезка по целому слову."""
    sut = _sloy(sut_kratko)
    if sut:
        return sut
    tema = _sloy(tema)
    osnova = obrezat_po_slovu(_sloy(tekst))
    if not osnova:
        return tema or BEZ_TEKSTA
    return f"{tema}: {osnova}" if tema else osnova


def perevod_v_stroke(perevod, kto, sut_kratko=None) -> dict:
    """Перевод казахского отзыва: поля строки списка - начало перевода и чей он.
    Только когда строка показывает слова оригинала: есть суть (razbor.sut_kratko) - строка уже по-русски, перевода нет.
    """
    from .perevod import DLINA_V_STROKE, podpis
    t = _sloy(perevod)
    if not t or _sloy(sut_kratko):
        return {"perevod": "", "perevod_podpis": ""}
    return {"perevod": obrezat_po_slovu(t, DLINA_V_STROKE), "perevod_podpis": podpis(kto)}


def sortirovat(stroki) -> list[dict]:
    """Красные -> оранжевые -> остальные, внутри уровня свежие выше (дата, потом id по убыванию)."""
    po_date = sorted(stroki, key=lambda s: (s["den"], s["otzyv_id"]), reverse=True)
    return sorted(po_date, key=lambda s: 0 if s.get("vyshe") else s["uroven"])        # устойчивая сортировка


def krasnye_vverh(stroki) -> list[dict]:
    """Красные -> оранжевые -> остальные; внутри уровня прежний порядок списка (очередь администратора уже упорядочена)."""
    return sorted(stroki, key=lambda s: s["uroven"])         # устойчивая сортировка


def poryadok_spiskov(spiski) -> list[dict]:
    """Списки с красными строками выше, остальные ниже; внутри групп базовый порядок сохраняется."""
    return sorted(spiski, key=lambda s: 0 if s.get("krasnye") else 1)


def _stolbcy(conn: sqlite3.Connection, tablica: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({tablica})")}      # имя таблицы - константа вызова


# у автора есть прошлый отзыв - то же правило, что izmeneniya.proshlyj_otzyv_avtora (та же клиника и
# площадка, НОМЕР автора площадки, демо с демо; прошлый - раньше по дате, при равной дате - меньший id). Псевдоним отзыва - o
SQL_NOVYJ_OTZYV_AVTORA = (
    "(SELECT 1 FROM otzyvy pr WHERE pr.klinika_id = o.klinika_id AND pr.ploshchadka = o.ploshchadka "
    "AND pr.demo = o.demo AND pr.id <> o.id AND TRIM(COALESCE(o.avtor_id, '')) <> '' "
    "AND TRIM(COALESCE(pr.avtor_id, '')) = TRIM(o.avtor_id) "
    "AND (COALESCE(pr.data, '') < COALESCE(o.data, '') OR (COALESCE(pr.data, '') = COALESCE(o.data, '') AND pr.id < o.id)) "
    "LIMIT 1)")


def polya_sql(conn: sqlite3.Connection) -> str:
    """Фрагмент SELECT (без запятой в начале) для запросов с псевдонимами o, r, z: поля с префиксом m_.

    o.demo и r.sut_kratko подставляются, если колонка есть в базе (иначе 0 и NULL: место под поле «суть»).
    Фрагмент собирается из констант кода, ввода пользователя в нём нет.
    """
    demo = "o.demo" if "demo" in _stolbcy(conn, "otzyvy") else "0"
    sut = "r.sut_kratko" if "sut_kratko" in _stolbcy(conn, "razbor") else "NULL"
    nepodtv = "o.nepodtverzhden" if "nepodtverzhden" in _stolbcy(conn, "otzyvy") else "0"
    dopisal = "z.avtor_dopisal" if "avtor_dopisal" in _stolbcy(conn, "zadachi") else "NULL"
    net_na_pl = "z.net_na_ploshchadke" if "net_na_ploshchadke" in _stolbcy(conn, "zadachi") else "NULL"
    est_perevod = "perevod" in _stolbcy(conn, "otzyvy")
    perevod = "o.perevod" if est_perevod else "NULL"
    perevod_kto = "o.perevod_kto" if est_perevod else "NULL"
    # прежняя оценка изменённого отзыва (otvety.bylo_zvezd) - для метки «Изменил отзыв · 4★ → 2★»; подзапрос, потому что
    # не во всех запросах есть псевдоним v
    bylo_zvezd = ("(SELECT bz.bylo_zvezd FROM otvety bz WHERE bz.otzyv_id = o.id)"
                  if "bylo_zvezd" in _stolbcy(conn, "otvety") else "NULL")
    st_o = _stolbcy(conn, "otzyvy")
    novyj_otzyv = SQL_NOVYJ_OTZYV_AVTORA if {"avtor_id", "demo"} <= st_o else "NULL"
    return (f"{bylo_zvezd} AS m_bylo_zvezd, {novyj_otzyv} AS m_novyj_otzyv_avtora, o.data AS m_data, o.zvezd AS m_zvezd, o.tekst AS m_tekst, o.novyj AS m_novyj, {demo} AS m_demo, "
            "r.put AS m_put, r.opasnyj AS m_opasnyj, r.kopiya_upr AS m_kopiya_upr, r.ushel AS m_ushel, "
            "r.predlozhenie AS m_predlozhenie, r.pomoshch_seychas AS m_pomoshch_seychas, r.komu AS m_razbor_komu, "
            f"r.temy_nazvaniya AS m_temy_nazvaniya, {sut} AS m_sut_kratko, "
            "z.status AS m_status, z.staryj AS m_staryj, z.komu AS m_komu, z.srok AS m_srok, "
            "z.srok_polnyj AS m_srok_polnyj, z.peredal AS m_peredal, "
            f"{nepodtv} AS m_nepodtverzhden, {dopisal} AS m_avtor_dopisal, {net_na_pl} AS m_net_na_ploshchadke, "
            f"{perevod} AS m_perevod, {perevod_kto} AS m_perevod_kto")


def stroka_administratora(z: dict, seychas, tema: str) -> dict:
    """Строка списка администратора из словаря задачи (поля ZAPROS маршрута /spisok) и готовой темы словами.

    Тот же вид, что у stroka() управляющего (шаблон _metki.html): дата, звёзды, «про что», метки. «Про что»: есть суть
    (razbor.sut_kratko) - она одна, иначе «тема: первые слова» и тема отдельным бейджем. При сути метки темы в строке
    нет (суть уже говорит, про что отзыв).
"""
    sut = _sloy(z.get("sut_kratko"))
    # «Не про нас», «Не жалоба», «Хороший отзыв» - вид отзыва, а не тема: видны и при сути
    vid = tema in ("Не про нас", "Не жалоба", "Хороший отзыв")
    metki = metki_administratora({**z, "tema": tema if (vid or not sut) else ""}, seychas)
    data = str(z.get("data") or "")
    # «Переданы управляющим»: комментарий управляющего коротко в строке; полный - в карточке
    kommentarij = ""
    if z.get("peredal") == "управляющий" and z.get("komu") == "administrator":
        kommentarij = _sloy(z.get("peredano_kommentarij"))
        if len(kommentarij) > DLINA_KOMMENTARIYA:
            kommentarij = kommentarij[:DLINA_KOMMENTARIYA].rstrip() + "…"
    return {
        "kommentarij": kommentarij,
        # каждый просроченный отзыв - в красной рамке, в какой бы группе он ни стоял (_metki.html, .prosrochen)
        "prosrochen": any(m["tekst"].startswith(TEKST_PROSROCHENO) for m in metki),
        "otzyv_id": z["otzyv_id"],
        "data": obshchee.format_daty(data),
        "den": data[:10],
        "zvezdy": "★" * (z.get("zvezd") or 0),
        "pro_chto": pro_chto("" if sut else tema, z.get("tekst"), sut),
        **perevod_v_stroke(z.get("perevod"), z.get("perevod_kto"), sut),
        "metki": metki,
        "uroven": uroven(metki),
        "ne_razobran": bool(z.get("ne_razobran")),
        "demo": False,
    }


def _pervoe_nazvanie(znachenie) -> str:
    for n in _kody(znachenie):
        n = nazvanie_temy(n)          # код темы без названия -> русское название
        if n:
            return n
    return ""


def stroka(row, seychas) -> dict:
    """Строка списка из записи с полями polya_sql и otzyv_id."""
    polya = {k[2:]: row[k] for k in row.keys() if k.startswith("m_")}
    metki = metki_upravlyayushchego(polya, seychas)
    data = str(polya.get("data") or "")
    zvezd = polya.get("zvezd")
    return {
        "otzyv_id": row["otzyv_id"],
        "data": obshchee.format_daty(data),
        "den": data[:10],
        "zvezdy": "★" * (zvezd or 0),
        "pro_chto": pro_chto(_pervoe_nazvanie(polya.get("temy_nazvaniya")), polya.get("tekst"), polya.get("sut_kratko")),
        **perevod_v_stroke(polya.get("perevod"), polya.get("perevod_kto"), polya.get("sut_kratko")),
        "metki": metki,
        "uroven": uroven(metki),
        # время вышло (помощь сейчас, рекомендация прошла, срок задачи прошёл) - строка выше в списке; цвета и красного
        # числа это не даёт (сроки управляющего - рекомендации)
        "vyshe": bez_otveta(polya, seychas),
        "demo": bool(polya.get("demo")),
        # «Передан администратору» - видно, что передал управляющий, а задача у администратора ещё открыта
        "peredan_admin": (polya.get("peredal") == "управляющий" and polya.get("komu") == "administrator"
                          and polya.get("status") in obshchee.OTKRYTYE),
    }
