"""Копия управляющему: причины, «кто», блоки «На разбор» и «Повторяется».

Правило маршрута: отвечает администратор в обычный срок, но управляющий видит копию, в том числе жалоб на персонал. Если
у отзыва есть хотя бы одна причина, управляющий видит копию. Хозяин задачи с «грубостью» и «к руководству» - управляющий
(hozyain); «лечение», «предложение» и остальное - администратор. Разметка 18 демо-отзывов с доводами
сделана вручную (файл разметки в репозиторий не входит).

Правила модуля: только параметризованные запросы и всегда с klinika_id; время - только obshchee.seychas(); регулярные
выражения без вложенных квантификаторов; тексты и имена сюда приходят из чужих файлов - наружу отдаются данными
(экранирует шаблон).
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from datetime import timedelta

from . import metki, obshchee, sroki, svodka
from .vazhnoe import OKNO_DANNYH_MES

# код причины -> подпись для людей; порядок словаря = порядок кодов в списке причин
PRICHINY = {
    "opasnyj": "опасный",
    "grubost": "грубость",
    "lechenie": "лечение",
    "rukovodstvo": "к руководству",
    "predlozhenie": "предложение",
    # повторное недовольство после ответа (kabinet/izmeneniya.py): «изменил отзыв»
    "napisal_snova": "автор изменил отзыв",
}

# группы блока «Повторяется»: повтор по человеку имеет смысл только у «грубости» и «лечения»
GRUPPY_NA_RAZBOR = (("grubost", "Грубость"), ("lechenie", "Лечение"))

# причины, с которыми отзыв висит у управляющего «На разбор» до «Разобрал»; предложений здесь нет - они в другом блоке
PRICHINY_NA_RAZBOR = ("opasnyj", "grubost", "lechenie", "rukovodstvo", "napisal_snova")
PODPIS_OPASNOGO = "Опасный отзыв"


# причины, с которыми хозяин задачи - управляющий: задачи управляющего - опасные, грубость, к руководству; лечение и всё
# остальное - администратору. Опасный - по маршруту цепочки (razbor.komu), остальные - по причинам копии.
PRICHINY_HOZYAINA = ("grubost", "rukovodstvo")
UPR = "upravlyayushchij"
ADMIN = "administrator"
# почему задача у управляющего - подпись в его карточке
PODPISI_HOZYAINA = {"opasnyj": PODPIS_OPASNOGO, "grubost": "Грубость", "rukovodstvo": "Просят руководство"}


def hozyain(komu_cepochki, kody) -> str:
    """Хозяин задачи (zadachi.komu) по маршруту цепочки и причинам копии: управляющий или администратор."""
    if komu_cepochki == UPR:
        return UPR
    return UPR if any(k in (kody or ()) for k in PRICHINY_HOZYAINA) else ADMIN


def pochemu_u_upravlyayushchego(komu_cepochki, kody) -> list[str]:
    """Подписи причин, по которым задача у управляющего («Опасный отзыв», «Грубость», «Просят руководство»)."""
    est = set(kody or ())
    if komu_cepochki == UPR:
        est.add("opasnyj")
    return [podpis for kod, podpis in PODPISI_HOZYAINA.items() if kod in est]


def na_razbore(kody) -> bool:
    """Есть ли у отзыва причина «На разбор» (опасный, грубость, лечение, к руководству); предложение - нет."""
    return any(kod in (kody or ()) for kod in PRICHINY_NA_RAZBOR)


# статус задачи, после которого отзыв попадает управляющему «На разбор»: важные отзывы попадают к управляющему только
# после публикации («Опубликовал» снимает задачу, а важный отзыв висит для проверки управляющего). «otvechena» - задача
# снята последним «Опубликовал» («Закрыть без ответа» - тоже, но zakryl «ответ не нужен»); короткий ответ двухэтапного -
# ещё нет.
STATUS_OPUBLIKOVAN = "otvechena"


ZAKRYL_UPRAVLYAYUSHCHIJ = "управляющий"      # zadachi.zakryl, когда «Опубликовал» нажал управляющий
ZAKRYL_PLOSHCHADKA = "ploshchadka"           # zadachi.zakryl: ответ клиники уже стоял на площадке (otvety_ploshchadki.ZAKRYL)
# метка строки «Проверить» у опасного отзыва, закрытого ответом площадки: ответ дала клиника на площадке, не
# администратор через кабинет; слова - как заголовок блока в карточке «Ответ клиники на площадке (дата)»
TEKST_OTVET_KLINIKI_PLOSHCHADKA = "Ответ клиники на площадке"


def opasnyj_otzyv(kody, opasnyj=None) -> bool:
    """Опасный отзыв: маршрут цепочки к управляющему (причина «opasnyj» в kopiya_upr) или непустой razbor.opasnyj
    (список или JSON-текст; битое и пустое - нет)."""
    if "opasnyj" in (kody or ()):
        return True
    return bool(opasnyj if isinstance(opasnyj, (list, tuple)) else iz_kolonki(opasnyj))


def na_razbore_sejchas(kody, status, zakryl=None, opasnyj=None, staryj=0, komu=None) -> bool:
    """Отзыв на разборе у управляющего: есть причина «На разбор», задача уже опубликована и ответил НЕ сам управляющий.

    Проверять нужно ответ администратора: ответ, который опубликовал управляющий (zadachi.zakryl = «управляющий»), в
    «Проверить» не попадает.

    Задача, закрытая ответом клиники на площадке, в «Проверить» не идёт ни у старых, ни у новых, даже опасная. opasnyj и
    staryj в правиле больше не участвуют (параметры оставлены для совместимости вызовов)."""
    if status != STATUS_OPUBLIKOVAN:
        return False
    if zakryl == ZAKRYL_PLOSHCHADKA:
        # появился ответ клиники на площадке - он записывается, задача закрывается, проверять больше нечего: задача,
        # закрытая ответом клиники на площадке, в «Проверить» не идёт ни у старых, ни у новых
        return False
    # «Ответ не нужен» (правка без смысла) - не ответ администратора
    return zakryl not in (ZAKRYL_UPRAVLYAYUSHCHIJ, *obshchee.NE_OTVET_KABINETA) and na_razbore(kody)


def prosmotreno(upr_razobrano, upr_videl=None, opublikovano_kogda=None) -> bool:
    """«Просмотрено» управляющим для части «Проверить» (одна кнопка вместо «Проверил» и «Видел»).

    Старые отметки считаются как «Просмотрено» без переделки базы: «Проверил» (upr_razobrano) - всегда (ставился только
    на опубликованном ответе); «Видел» (upr_videl) - если поставлен не раньше публикации ответа (opublikovano_kogda):
    «Видел» до ответа администратора этот ответ не проверял. Время - ISO-строки одного вида, сравниваются как строки."""
    if upr_razobrano:
        return True
    return bool(upr_videl) and (not opublikovano_kogda or upr_videl >= opublikovano_kogda)


def prosmotreno_kogda(upr_razobrano, upr_videl=None):
    """Время «Просмотрено» для показа и для «Разобрано за неделю»: первая из двух отметок (кнопка ставит обе сразу)."""
    est = [v for v in (upr_razobrano, upr_videl) if v]
    return min(est) if est else None


def podpisi_razbora(kody, opasnyj=None) -> list[str]:
    """Подписи причин «На разбор» словами управляющего, в порядке PRICHINY_NA_RAZBOR; opasnyj - razbor.opasnyj (опасный
    только по нему, без маршрута к управляющему, - тоже «Опасный отзыв»)."""
    est = set(kody or ())
    if opasnyj_otzyv(kody, opasnyj):
        est.add("opasnyj")
    return [PODPIS_OPASNOGO if kod == "opasnyj" else metki.podpis_prichiny(kod)
            for kod in PRICHINY_NA_RAZBOR if kod in est]

# вторая часть «просьбы к руководству»: свод слов svodka.PROSBA работает только вместе со словом-адресатом, а «Прошу
# разобраться с администратором» адресата не содержит.
# Источник слов: сравнение ручной разметки с GigaChat («прошу (разобраться|принять меры)»), и svodka.ADRESAT.
PROSBA_DOP = re.compile(r"прошу\s+разобраться|разберитесь|принять\s+меры|примите\s+меры", re.I)

# манипуляции с отзывами: «за (хороший|положительный) отзыв», «удалить (негативный) отзыв»;
# «отзыв» только целым словом (отзыв, отзывы), чтобы «за отзывчивость» не совпала
MANIPULYACII = re.compile(
    r"\bза\s+(?:\w*хорош\w*\s+|\w*положительн\w*\s+)?отзыв(?:ы)?\b"
    r"|\bудал\w*\s+(?:\w+\s+)?отзыв(?:ы)?\b", re.I)

# роли сотрудников в «кто» (порядок проверки: врач, администратор, персонал)
ROLI = (
    ("врач", re.compile(r"врач|доктор|стоматолог|хирург|ортодонт|ортопед|терапевт|имплантолог|пародонтолог", re.I)),
    ("администратор", re.compile(r"админ|ресепш|регистратур|запис", re.I)),
    ("персонал", re.compile(r"медсестр|сестр|ассистент|санитар|персонал|сотрудник|менеджер|девушк", re.I)),
)
KTO_PO_PROMPTU = {"vrach": "врач", "personal": "персонал"}      # razbor.grubost_kto (заполнено редко)
KTO_NE_UKAZANO = "не указано"
DLINA_OSNOVY = 5          # имя в падежах: каждое слово обрезается до первых 5 букв


# ---------- причины ----------

def vidy_rukovodstvu(plohoj: bool, tekst, flagi) -> list[str]:
    """Виды «к руководству»: просят руководство (только плохие отзывы) и манипуляции с отзывами (любая оценка).

    Одна логика на два места: причина «к руководству» при импорте и блок «От пациентов руководству» (svodka._rukovodstvu).
    Хвалебное «спасибо главврачу» просьбой не считается (толкование планировщика 2).
    """
    tekst = str(tekst or "")
    flagi = flagi if isinstance(flagi, list) else []
    vidy = []
    if plohoj and (svodka.prosyat_rukovodstvo(tekst) or PROSBA_DOP.search(tekst)):
        vidy.append(svodka.VID_PROSYAT)
    if MANIPULYACII.search(tekst) or svodka.FLAG_MANIPULYACII in flagi:
        vidy.append(svodka.VID_MANIPULYACII)
    return vidy


def prichiny(put, komu, temy, ushel, predlozhenie, tekst, flagi) -> list[str]:
    """Коды причин копии управляющему в порядке PRICHINY; пусто - копии нет."""
    kody_tem = {str(t) for t in temy} if isinstance(temy, (list, tuple)) else set()
    flagi = [str(f) for f in flagi] if isinstance(flagi, list) else []
    est = set()
    if komu == "upravlyayushchij":
        est.add("opasnyj")          # маршрут опасного прежний, блок «Требует вашего внимания» не меняется
    if predlozhenie:
        est.add("predlozhenie")     # все предложения идут и в «Чего не хватает»
    if "grubost" in kody_tem:
        est.add("grubost")
    # НЕДОРАБОТАНО: лишние отзывы сюда пока попадают; уточнить «Тему» (диагноз/качество только о самом лечении) и
    # проверить на тестовом наборе.
    if "diagnoz" in kody_tem or ("kachestvo" in kody_tem and ushel):
        est.add("lechenie")
    if vidy_rukovodstvu(str(put or "").startswith("плохой"), tekst, flagi):
        est.add("rukovodstvo")
    return [k for k in PRICHINY if k in est]


def iz_kolonki(znachenie) -> list[str]:
    """Коды причин из JSON-текста колонки razbor.kopiya_upr; NULL, битый JSON, не список -> []."""
    try:
        r = json.loads(znachenie or "[]")
    except (TypeError, ValueError):
        return []
    return [str(k) for k in r] if isinstance(r, list) else []


def podpisi(kody) -> list[str]:
    """Подписи причин в порядке PRICHINY; неизвестные коды пропускаются."""
    est = set(kody or [])
    return [podpis for kod, podpis in PRICHINY.items() if kod in est]


# ---------- «кто» ----------

def osnova_imeni(imya) -> str:
    """Ключ человека: нижний регистр, «ё» = «е», каждое слово - первые 5 букв (короче - целиком), порядок слов сохранён.

    «Дамира» и «Дамиры» дают «дамир»; «Болата Оразбаевича» и «Болат Оразбаевич» - «болат оразб». Одно слово сравнивается
    только с одним словом: «дамир» и «дамир ержан» - разные ключи. «Дамир» и «Дамели» не склеиваются («дамир» и «дамел»).
    """
    slova = re.findall(r"[^\W\d_]+", str(imya or "").lower().replace("ё", "е"))
    return " ".join(s[:DLINA_OSNOVY] for s in slova)


def _rol(tekst) -> str:
    for nazvanie, shablon in ROLI:
        if shablon.search(tekst):
            return nazvanie
    return ""


def _slova_teksta(tekst) -> list[str]:
    return re.findall(r"[^\W\d_]+", str(tekst or "").lower().replace("ё", "е"))


def _osnova_slova(slovo: str) -> str:
    """Основа слова для сверки с текстом отзыва: 6 букв и длиннее - первые 5, 4-5 букв - без последней, короче - целиком."""
    if len(slovo) >= 6:
        return slovo[:DLINA_OSNOVY]
    return slovo[:-1] if len(slovo) >= 4 else slovo


def imya_v_tekste(imya, tekst) -> bool:
    """Имя из разбора есть в тексте отзыва - хотя бы одно его слово (от 3 букв) встречается в тексте без учёта регистра
    и окончания: слово текста начинается с основы слова имени (_osnova_slova) и длиннее его не больше чем на 3 буквы
    («Дамира» - «Дамир», «Дамиру»; «Цены» - нет в «дорого»)."""
    slova_teksta = _slova_teksta(tekst)
    for s in _slova_teksta(imya):
        if len(s) < 3:
            continue
        osnova = _osnova_slova(s)
        if any(t.startswith(osnova) and len(t) <= len(s) + 3 for t in slova_teksta):
            return True
    return False


# слова о самой клинике («в другой стоматологии», «стоматологическая клиника») - не о враче: при сверке роли с текстом
# не считаются (шаблон «стоматолог» иначе находит их); «стоматологи» (врачи) остаются
_KLINIKA_SLOVA = re.compile(r"стоматолог(?:ия|ии|ию|ией|иях|ическ\w*)", re.I)


def rol_v_tekste(rol: str, tekst) -> bool:
    """Роль есть в тексте отзыва - в тексте есть слово этой роли (шаблоны ROLI), не считая слов
    о самой клинике (_KLINIKA_SLOVA)."""
    shablon = dict(ROLI).get(rol)
    return bool(shablon and shablon.search(_KLINIKA_SLOVA.sub(" ", str(tekst or ""))))


def kto(razbor, kod=None, tekst=None) -> dict:
    """Кто в отзыве: {"tekst": подпись для строки, "klyuchi": [(вид, ключ, написание)]}.

    Сначала имена (status «naiden»), иначе роли из записей kto, иначе razbor.grubost_kto, иначе «не указано». Битые
    данные не роняют функцию.

    kod = «lechenie»: к лечению относится только врач (не «Лечение: администратор»). Если названо имя - оно; иначе роль
    «врач» (администратор и персонал отзыва к лечению не приписываются,
    нет врача в отзыве - всё равно «врач»). Для «грубости» и без кода - как раньше.

    tekst - текст отзыва (передаёт «Кого ругают» и «Сотрудники»): имя принимается, только если оно есть в тексте
    (imya_v_tekste), роль - только если слово роли есть в тексте (rol_v_tekste); иначе отзыв идёт в «без указания, на
    кого». Правило «лечение без имени - врач» - код, не разбор, сверкой не отсекается. None - без сверки.
"""
    razbor = razbor if isinstance(razbor, dict) else {}
    zapisi = [z for z in (razbor.get("kto") if isinstance(razbor.get("kto"), list) else []) if isinstance(z, dict)]
    sverka = tekst is not None
    imena = []
    for z in zapisi:
        kak = str(z.get("kak_v_otzyve") or "").strip()
        if z.get("status") == "naiden" and kak and (not sverka or imya_v_tekste(kak, tekst)):
            imena.append(kak)
    if imena:
        klyuchi = []
        for imya in imena:
            osnova = osnova_imeni(imya)
            if osnova and not any(k[1] == osnova for k in klyuchi):
                klyuchi.append(("imya", osnova, imya))
        return {"tekst": ", ".join(imena), "klyuchi": klyuchi}
    if kod == "lechenie":
        return {"tekst": "врач", "klyuchi": [("rol", "врач", "врач")]}
    roli = []
    for z in zapisi:
        rol = _rol(str(z.get("kak_v_otzyve") or ""))
        if rol and rol not in roli and (not sverka or rol_v_tekste(rol, tekst)):
            roli.append(rol)
    if not roli:
        rol = KTO_PO_PROMPTU.get(str(razbor.get("grubost_kto") or ""))
        if rol and (not sverka or rol_v_tekste(rol, tekst)):
            roli.append(rol)
    if not roli:
        return {"tekst": KTO_NE_UKAZANO, "klyuchi": []}
    return {"tekst": ", ".join(roli), "klyuchi": [("rol", r, r) for r in roli]}


# ---------- «На разбор» и «Повторяется» ----------

def _kogda(iso) -> str:
    d = sroki.iz_iso(iso)
    return d.strftime("%d.%m %H:%M") if d else ""


def _povtory(stroki: list[dict]) -> list[dict]:
    """Тот же человек (или та же роль) с той же причиной - не меньше svodka.POROG_POVTORA раз за 12 месяцев."""
    chisla: dict[tuple, int] = {}
    napisaniya: dict[tuple, Counter] = {}       # Counter сохраняет порядок первого появления написания
    for r in stroki:                            # строки идут «новые сверху»: при равенстве выигрывает более свежее написание
        for kod, _ in GRUPPY_NA_RAZBOR:
            if kod not in r["kody"]:
                continue
            for vid, klyuch, napisanie in r["kto_klyuchi"][kod]:
                k = (kod, vid, klyuch)
                chisla[k] = chisla.get(k, 0) + 1
                napisaniya.setdefault(k, Counter())[napisanie] += 1
    nazvaniya_grupp = dict(GRUPPY_NA_RAZBOR)
    nomer_gruppy = {kod: i for i, (kod, _) in enumerate(GRUPPY_NA_RAZBOR)}
    itog = []
    for k, n in chisla.items():
        if n < svodka.POROG_POVTORA:
            continue
        # самое частое написание; max берёт первое из равных - то, что встретилось раньше (самое свежее)
        podpis = max(napisaniya[k], key=napisaniya[k].get)
        itog.append({"kod": k[0], "podpis": podpis, "chislo": n,
                     "tekst": f"{nazvaniya_grupp[k[0]]}: {podpis} — {n} за год"})
    itog.sort(key=lambda p: (-p["chislo"], nomer_gruppy[p["kod"]], p["podpis"]))
    return itog


# ---------- «Сотрудники»: на кого и на что жалуются ----------

PRICHINY_ZHALOBY = ("grubost", "lechenie")      # жалоба на человека и в хорошем по оценке отзыве
_KOD = re.compile(r"[a-z_]+")                   # внутренний код вместо названия темы - на экран не выводим
ROL_PODPIS = {"врач": "Врач", "администратор": "Администратор", "персонал": "Персонал"}


def _temy_slovami(temy_nazvaniya, kody) -> list[str]:
    """Темы жалобы словами: названия тем разбора; нет их - причины словами управляющего. Коды отбрасываются."""
    try:
        nazvaniya = json.loads(temy_nazvaniya or "[]")
    except (TypeError, ValueError):
        nazvaniya = []
    temy = []
    for n in (nazvaniya if isinstance(nazvaniya, list) else []):
        n = re.sub(r"\s+", " ", str(n or "")).strip()
        if n and not _KOD.fullmatch(n) and n not in temy:
            temy.append(n)
    if not temy:
        temy = [metki.podpis_prichiny(k) for k in PRICHINY_ZHALOBY if k in kody]
    return temy


# темы жалобы, которые относятся к роли: когда в отзыве названо
# несколько сотрудников, каждому идут только темы его роли; коды тем - таблица маршрутов (tablica-v5) и промпт разбора
# v8. «прочее» - темы, которых нет ни у одной роли (документы, дети, чистота, «без деталей», «другое»…).
TEMY_ROLI = {
    "врач": ("kachestvo", "diagnoz", "bol_na_prieme", "navyazyvanie", "vrach_ne_obyasnil", "smena_vracha", "bez_soglasiya",
             "grubost"),
    "администратор": ("zapis", "zapis_ochered", "ozhidanie", "ozhidanie_nedeli", "ne_dozvonitsya", "otkaz",
                      "usloviya_priema", "grafik", "tsenu_ne_nazvali", "obeshchali_ne_to", "oplata_bez_cheka", "grubost"),
}
TEMY_ROLI_IZVESTNYE = frozenset(k for kody in TEMY_ROLI.values() for k in kody)
TEMY_NEIZVESTNOJ_ROLI = ("grubost",)       # роль неизвестна (имя без должности, «персонал»): грубость и «прочее»


def _temy_cheloveka(kody_tem: list[str], nazvaniya: list[str], rol: str, odin: bool) -> list[str]:
    """Названия тем жалобы для одного человека в отзыве.

    Один человек (или одна роль) в отзыве - все темы отзыва. Несколько - темы его роли (TEMY_ROLI); роль неизвестна -
    грубость и «прочее». Пары код-название - по позиции (importer пишет temy_nazvaniya в порядке temy).
    """
    if odin:
        return nazvaniya
    svoi = TEMY_ROLI.get(rol)
    vybrano = []
    for i, kod in enumerate(kody_tem):
        if svoi is not None:
            podhodit = kod in svoi
        else:
            podhodit = kod in TEMY_NEIZVESTNOJ_ROLI or kod not in TEMY_ROLI_IZVESTNYE
        if podhodit and i < len(nazvaniya) and nazvaniya[i]:
            vybrano.append(nazvaniya[i])
    return vybrano


def _rol_imeni(napisanie: str) -> str:
    """Роль, если «имя» на деле - только должность («Админ», «АДМИН», «врач»): все слова - слова роли; иначе ''."""
    slova = re.findall(r"[^\W\d_]+", str(napisanie or ""))
    roli = {_rol(s) for s in slova}
    return roli.pop() if slova and len(roli) == 1 and "" not in roli else ""


def _klyuchi_otzyva(klyuchi) -> list[tuple]:
    """Ключи людей отзыва: «имя»-должность («Админ») становится ролью; повторы убираются."""
    itog = []
    for vid, klyuch, napisanie in klyuchi:
        if vid == "imya" and _rol_imeni(napisanie):
            rol = _rol_imeni(napisanie)
            vid, klyuch, napisanie = "rol", rol, rol
        if not any(k[:2] == (vid, klyuch) for k in itog):
            itog.append((vid, klyuch, napisanie))
    return itog


def _skleit_imena(lyudi: dict) -> None:
    """«Анастасия» и «Анастасия Евгеньевна» - один человек: короткий ключ из одного слова
    склеивается с длинным, если длинный начинается с этого слова и такой длинный в клинике один."""
    imena = [k for k in lyudi if k[0] == "imya"]
    for korotkij in imena:
        slova = korotkij[1].split()
        if len(slova) != 1:
            continue
        dlinnye = [k for k in imena if k != korotkij and len(k[1].split()) > 1 and k[1].split()[0] == slova[0]]
        if len(dlinnye) != 1 or korotkij not in lyudi:
            continue
        ch, kuda = lyudi.pop(korotkij), lyudi[dlinnye[0]]
        kuda["napisaniya_korotkie"].update(ch["napisaniya"])
        for oid, zapis in ch["otzyvy"].items():
            if oid in kuda["otzyvy"]:
                kuda["otzyvy"][oid]["temy"] = list(dict.fromkeys(kuda["otzyvy"][oid]["temy"] + zapis["temy"]))
            else:
                kuda["otzyvy"][oid] = zapis


def sotrudniki(conn: sqlite3.Connection, klinika_id: int) -> dict:
    """Учёт жалоб по сотрудникам за 12 месяцев: {"lyudi": [...], "bez_sotrudnika": N}.

    Жалоба - плохой отзыв или отзыв с причиной «грубость»/«лечение». Кто - как в «Повторяется» (kto): имя со статусом
    «найден» (падежи склеиваются osnova_imeni), иначе роль; отзыв только о лечении без имени - «врач». «Имя»-должность
    («Админ») - роль; короткое имя склеивается с единственным полным (_skleit_imena). Отзывы, где сотрудник не назван ни
    именем, ни ролью, считаются отдельно (bez_sotrudnika). Темы человеку - _temy_cheloveka. Человек: podpis (самое
    частое написание; у склеенных - полное), rol (True - имени нет, только роль), chislo, temy [(тема, сколько раз)],
    otzyvy - строки управляющего (metki.stroka) свежие выше. Порядок - больше жалоб выше, при равенстве имена раньше
    ролей, потом по алфавиту.
"""
    seychas = obshchee.seychas()
    nizhnyaya = sroki.minus_mesyacy(seychas.date(), OKNO_DANNYH_MES).isoformat()
    rows = conn.execute(
        "SELECT o.id AS otzyv_id, o.tekst AS tekst_otzyva, r.kopiya_upr AS kopiya_upr, r.syroe AS syroe, r.put AS put, "
        "r.temy AS temy, r.temy_nazvaniya AS temy_nazvaniya, " + metki.polya_sql(conn) + " "
        "FROM otzyvy o JOIN razbor r ON r.otzyv_id = o.id JOIN zadachi z ON z.otzyv_id = o.id "
        "WHERE o.klinika_id = ? AND substr(o.data, 1, 10) >= ? "
        "ORDER BY o.data DESC, o.id DESC", (klinika_id, nizhnyaya)).fetchall()
    zapisi = []
    for r in rows:
        kody = iz_kolonki(r["kopiya_upr"])
        if not zhaloba_li(str(r["put"] or "").startswith("плохой"), kody):
            continue
        zapisi.append({"otzyv_id": r["otzyv_id"], "kody": kody, "razbor": svodka._razbor_zapisi(r["syroe"]),
                       "tekst": r["tekst_otzyva"] or "",
                       "kody_tem": iz_kolonki(r["temy"]), "nazvaniya": iz_kolonki(r["temy_nazvaniya"]),
                       "stroka": metki.stroka(r, seychas)})
    return _lyudi_zhalob(zapisi)


# ---------- общая часть «Сотрудники», «Кого ругают», «Кого хвалят»: одни правила «кто» ----------

def zhaloba_li(plohoj: bool, kody) -> bool:
    """Жалоба на человека: плохой отзыв или причина «грубость»/«лечение» (и в хорошем по оценке отзыве)."""
    return bool(plohoj) or any(k in (kody or []) for k in PRICHINY_ZHALOBY)


def _novyj_chelovek() -> dict:
    return {"napisaniya": Counter(), "napisaniya_korotkie": Counter(), "otzyvy": {}}


def _lyudi_zhalob(zapisi: list[dict]) -> dict:
    """Жалобы по людям: {"lyudi": [...], "bez_sotrudnika": N}.

    zapisi - уже отобранные жалобы (zhaloba_li): {otzyv_id, kody (причины управляющему), razbor, kody_tem, nazvaniya,
    stroka}. Кто - kto(): имя со статусом «найден», иначе роль; отзыв только о лечении без имени - «врач»; «имя»-должность
    - роль. Темы человеку - _temy_cheloveka, словами - _temy_slovami. Отзывы, где сотрудник не назван, - bez_sotrudnika.
    """
    lyudi: dict[tuple, dict] = {}
    bez = 0
    for z in zapisi:
        kody = z["kody"]
        tolko_lechenie = "lechenie" in kody and "grubost" not in kody
        # имя / роль - только если есть в тексте отзыва (z["tekst"])
        klyuchi = _klyuchi_otzyva(kto(z["razbor"], "lechenie" if tolko_lechenie else None, z.get("tekst", ""))["klyuchi"])
        if not klyuchi:
            bez += 1
            continue
        for vid, klyuch, napisanie in klyuchi:
            rol = klyuch if vid == "rol" else _rol(napisanie)
            sobrannye = _temy_cheloveka(z["kody_tem"], z["nazvaniya"], rol, len(klyuchi) == 1)
            temy = _temy_slovami(json.dumps(sobrannye, ensure_ascii=False), kody)
            ch = lyudi.setdefault((vid, klyuch), _novyj_chelovek())
            ch["napisaniya"][napisanie] += 1
            ch["otzyvy"].setdefault(z["otzyv_id"], {"stroka": z["stroka"], "temy": temy})
    return {"lyudi": _spiskom(lyudi), "bez_sotrudnika": bez}


def _spiskom(lyudi: dict) -> list[dict]:
    """Склейка имён (_skleit_imena) и список людей: podpis (самое частое написание; у склеенных - полное), rol (True -
    имени нет, только роль), chislo, temy [(тема, сколько раз)], otzyvy - строки свежие выше. Порядок - больше отзывов
    выше, при равенстве имена раньше ролей, потом по алфавиту."""
    _skleit_imena(lyudi)
    itog = []
    for (vid, _), ch in lyudi.items():
        podpis = max(ch["napisaniya"], key=ch["napisaniya"].get)     # первое из равных - самое свежее написание
        otzyvy = sorted(ch["otzyvy"].values(), key=lambda z: (z["stroka"]["den"], z["stroka"]["otzyv_id"]), reverse=True)
        temy = Counter()
        for z in otzyvy:
            temy.update(z["temy"])
        itog.append({
            "podpis": ROL_PODPIS.get(podpis, podpis) if vid == "rol" else podpis,
            "rol": vid == "rol",
            "chislo": len(otzyvy),
            "temy": temy.most_common(),
            "otzyvy": [z["stroka"] for z in otzyvy],
        })
    itog.sort(key=lambda c: (-c["chislo"], c["rol"], c["podpis"].lower()))
    return itog


def kogo_rugayut(v_periode: list[dict]) -> dict:
    """«Кого ругают» за период: те же правила, что страница «Сотрудники» (_lyudi_zhalob), но по
    жалобам выбранного периода. v_periode - строки svodka._zagruzit. {"lyudi": [...], "bez_sotrudnika": N}."""
    zapisi = [{"otzyv_id": r["otzyv_id"], "kody": r["kody"], "razbor": r["razbor"], "tekst": r["tekst"], "kody_tem": r["temy"],
               "nazvaniya": r["nazvaniya"], "stroka": svodka._stroka_otzyva(r)}
              for r in v_periode if zhaloba_li(r["plohoj"], r["kody"])]
    return _lyudi_zhalob(zapisi)


def kogo_hvalyat(horoshie: list[dict]) -> list[dict]:
    """«Кого хвалят»: сотрудники из хороших отзывов периода.

    horoshie - строки svodka._zagruzit (с разобранным razbor). Кто - те же правила, что на странице «Сотрудники»: имя со
    статусом «найден» (падежи склеиваются), иначе роль; «имя»-должность - роль; короткое имя склеивается с единственным
    полным. Темы - темы похвалы v3 отзыва (razbor.temy_pohvaly) словами (svodka.TEMY_POHVAL; неизвестные коды и «Без
    конкретики» не показываются).
    Человек: podpis, rol, chislo, temy, otzyvy (строки списков, свежие выше). Больше отзывов - выше.
"""
    lyudi: dict[tuple, dict] = {}
    for r in horoshie:
        klyuchi = _klyuchi_otzyva(kto(r["razbor"])["klyuchi"])
        stroka = svodka._stroka_otzyva(r)
        # темы похвалы v3 из razbor.temy_pohvaly; «Без конкретики» у человека не пишется
        temy = [svodka.TEMY_POHVAL[k] for k in svodka.temy_pohvaly_polos(r["temy_pohvaly"])]
        for vid, klyuch, napisanie in klyuchi:
            ch = lyudi.setdefault((vid, klyuch), _novyj_chelovek())
            ch["napisaniya"][napisanie] += 1
            ch["otzyvy"].setdefault(r["otzyv_id"], {"stroka": stroka, "temy": temy})
    return _spiskom(lyudi)


def na_razbor(conn: sqlite3.Connection, klinika_id: int) -> dict:
    """Список «На разбор» и блок «Повторяется» для экрана управляющего.

    Отзывы за 12 месяцев с причиной «опасный», «грубость», «лечение» или «к руководству» (предложения - нет); каждый
    отзыв - ОДНА строка (две причины - два бейджа, а не две группы). otkrytye - управляющий ещё не нажал «Просмотрено»,
    razobrannye - уже нажал (старые «Проверил» / «Видел» - тоже, prosmotreno); строки (metki.stroka) отсортированы:
    красные, оранжевые, остальные, затем свежие. Кто, ответ администратора и заметка - в карточке. В
    otkrytye/razobrannye - только отзывы с опубликованной задачей (STATUS_OPUBLIKOVAN);
    «Повторяется» считает, как раньше, по всем статусам.
"""
    seychas = obshchee.seychas()
    nizhnyaya = sroki.minus_mesyacy(seychas.date(), OKNO_DANNYH_MES).isoformat()
    rows = conn.execute(
        "SELECT o.id AS otzyv_id, r.kopiya_upr AS kopiya_upr, r.syroe AS syroe, z.upr_razobrano AS upr_razobrano, "
        "z.upr_videl AS upr_videl, z.opublikovano_kogda AS opublikovano_kogda, "
        "z.status AS status_zadachi, z.zakryl AS zakryl, z.staryj AS staryj_zadachi, z.komu AS komu_zadachi, "
        + metki.polya_sql(conn) + " "
        "FROM otzyvy o JOIN razbor r ON r.otzyv_id = o.id JOIN zadachi z ON z.otzyv_id = o.id "
        "WHERE o.klinika_id = ? AND (substr(o.data, 1, 10) >= ? OR COALESCE(o.data, '') = '') "    # без даты - тоже (M-3)
        "ORDER BY o.data DESC, o.id DESC", (klinika_id, nizhnyaya)).fetchall()
    stroki = []
    for r in rows:
        kody = iz_kolonki(r["kopiya_upr"])
        # на проверку - ответы администратора: свой ответ управляющий не проверяет; опасный, закрытый ответом клиники на
        # площадке, - тоже на проверку
        opublikovan = na_razbore_sejchas(kody, r["status_zadachi"], r["zakryl"], r["m_opasnyj"], r["staryj_zadachi"],
                                         r["komu_zadachi"])
        if not na_razbore(kody) and not opublikovan:
            continue
        razbor = svodka._razbor_zapisi(r["syroe"])
        stroka = metki.stroka(r, seychas)
        if opublikovan and r["zakryl"] == ZAKRYL_PLOSHCHADKA:
            stroka = {**stroka, "metki": list(stroka["metki"]) + [metki.bejdzh(TEKST_OTVET_KLINIKI_PLOSHCHADKA, "seryj")]}
        stroki.append({
            "kody": kody, "razobrano": prosmotreno(r["upr_razobrano"], r["upr_videl"], r["opublikovano_kogda"]),
            "stroka": stroka,
            "opublikovan": opublikovan,
            "kto_klyuchi": {kod: kto(razbor, kod)["klyuchi"] for kod, _ in GRUPPY_NA_RAZBOR},
        })
    opublikovannye = [s for s in stroki if s["opublikovan"]]
    return {"otkrytye": metki.sortirovat([s["stroka"] for s in opublikovannye if not s["razobrano"]]),
            "razobrannye": metki.sortirovat([s["stroka"] for s in opublikovannye if s["razobrano"]]),
            "povtory": _povtory(stroki)}


SDELANO_DNEJ = 7
TEKST_ZHDET_RAZBORA = "Ждёт проверки"


def sdelano_za_nedelyu(conn: sqlite3.Connection, klinika_id: int) -> list[dict]:
    """«Сделано за неделю»: важные отзывы (причины «На разбор»: опасный, грубость, лечение,
    к руководству), опубликованные за последние SDELANO_DNEJ дней. Ещё не проверенные управляющим - с серой меткой «Ждёт
    проверки» (они же в части «Проверить»), после «Разобрал» метка снимается. Строки - metki.stroka, свежие и красные
    выше."""
    seychas = obshchee.seychas()
    granica = seychas - timedelta(days=SDELANO_DNEJ)
    rows = conn.execute(
        "SELECT o.id AS otzyv_id, r.kopiya_upr AS kopiya_upr, z.upr_razobrano AS upr_razobrano, z.upr_videl AS upr_videl, "
        "z.opublikovano_kogda AS opublikovano_kogda, z.zakryl AS zakryl, " + metki.polya_sql(conn) + " "  # константы кода
        "FROM otzyvy o JOIN razbor r ON r.otzyv_id = o.id JOIN zadachi z ON z.otzyv_id = o.id "
        "WHERE o.klinika_id = ? AND z.status = ? AND z.opublikovano_kogda IS NOT NULL "
        "  AND COALESCE(z.zakryl, '') <> 'ploshchadka' "        # ответ, уже стоявший на площадке, - не «сделано» в кабинете
        "ORDER BY z.opublikovano_kogda DESC, o.id DESC", (klinika_id, STATUS_OPUBLIKOVAN)).fetchall()
    stroki = []
    for r in rows:
        kogda = sroki.iz_iso(r["opublikovano_kogda"])
        if kogda is None or kogda < granica or not na_razbore(iz_kolonki(r["kopiya_upr"])):
            continue
        s = metki.stroka(r, seychas)
        # «Ждёт проверки» - только у ответов администратора: свой ответ управляющий не проверяет
        zhdet = not prosmotreno(r["upr_razobrano"], r["upr_videl"], r["opublikovano_kogda"]) and na_razbore_sejchas(iz_kolonki(r["kopiya_upr"]), STATUS_OPUBLIKOVAN, r["zakryl"])
        stroki.append(s_metkoj_zhdet(s) if zhdet else s)
    return metki.sortirovat(stroki)


def s_metkoj_zhdet(stroka: dict) -> dict:
    """Строка списка с серой меткой «Ждёт проверки» (TEKST_ZHDET_RAZBORA) первой; уровень строки не меняется."""
    return {**stroka, "metki": [{"tekst": TEKST_ZHDET_RAZBORA, "cvet": "seryj", "klass": metki.KLASS["seryj"]}]
            + list(stroka["metki"])}
