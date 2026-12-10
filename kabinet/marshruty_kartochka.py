"""Карточка отзыва: рекомендация, черновик с правкой, проверка правил, «Опубликовал» (один или два этапа), «Передать
управляющему», итог «если пациент обратится».

Все выборки и записи фильтруются по klinika_id из сессии и по полю komu: администратор работает только с задачами
администратора (опасный отзыв он видит только после передачи); управляющий открывает карточку любой задачи своей клиники
и может всё сам: править черновик («Изменить»), «Опубликовал»
и «Передать администратору» - формы управляющего в _kartochka_upravlenie.html.
"""
from __future__ import annotations

import json
import re
from urllib.parse import urlsplit

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

from . import (avtory, izmeneniya, kommentarii, kopiya, metki, obshchee, ochered, otvety_ploshchadki, perevod, sostoyanie,
               sroki, svodka, vazhnoe, zametki, zhurnal)
from .marshruty_spisok import TEKST_OTVET_PLOSHCHADKA, ZHDET_POLNOGO, _kogda, _tema, horoshij, vid_otzyva
from .obshchee import MAKS_KOMMENTARIJ, OTKRYTYE, TEKST_DLINNYJ_KOMMENTARIJ, format_daty, shablony, soedinenie, trebuetsya_rol

router = APIRouter()

NE_NAJDEN = "Отзыв не найден"
MAKS_OTVETA = 4000
MAKS_ITOG = 1000

# Метки проверки правил: код из цепочки -> подпись для администратора
METKI_PRAVIL = {                      # нарушение словами, а не одним словом-меткой
    "uzhe": "написано «уже сделали»",
    "obeshchanie": "есть обещание",
    "spor": "спор с пациентом",
    "kontakt": "есть контакты",
    "dolzhnost": "названа должность",
}
PREFIKS_PRAVIL = "проверка правил:"
# служебные пометки цепочки - на экран не идут (технической информации на экранах нет):
# остаток проверки редактора, объяснение маршрута по звёздам, «не разобран (GigaChat не ответил)» (о том же - метка «ИИ
# не обработал»). В базе (razbor.pometki) остаются
TEHNICHESKIE_POMETKI = ("после редактора осталось", "короткий текст: по тексту", "не разобран (",
                        "черновик gigachat не получен", "тема не определена (сбой)")

# подсказка «если пациент обратится … отметить «обратился: да/нет…»» (текст цепочки в razbor.zadacha_obratilsya) -
# словами кнопок «Пациент вышел на связь: да/нет» (подсказка должна совпадать с кнопками).
# Только при показе: база не меняется
_OBRATILSYA = re.compile(r"\b([Оо])братил(ся|ась)\b|\b([Оо])братит(ся)\b|\b([Оо])братиться\b")


def _vyshel_na_svyaz(m) -> str:
    if m.group(1):
        return ("В" if m.group(1) == "О" else "в") + ("ышел" if m.group(2) == "ся" else "ышла") + " на связь"
    if m.group(3):
        return ("В" if m.group(3) == "О" else "в") + "ыйдет на связь"
    return ("В" if m.group(5) == "О" else "в") + "ыйти на связь"


# кнопок «да / нет» нет - переключатель; «отметить «…: да/нет, чем закончилось»» в подсказке - словами переключателя
_DA_NET = re.compile(r"отметить «[^»]*да/нет,?\s*чем закончилось»")
DA_NET_ZAMENA = "включить «Пациент вышел на связь» и записать, чем закончилось"


def podskazka_svyazi(tekst) -> str:
    """Подсказка блока «Пациент вышел на связь» словами переключателя: «обратился/обратилась/обратится/обратиться» ->
    «вышел/вышла/выйдет/выйти на связь»; «отметить «обратился: да/нет, чем закончилось»» -> DA_NET_ZAMENA."""
    return _DA_NET.sub(DA_NET_ZAMENA, _OBRATILSYA.sub(_vyshel_na_svyaz, str(tekst or "")))

CHEGO_NE_PISAT = [
    "Имена сотрудников.",
    "Медицинские подробности: зубы, процедуры, диагнозы.",
    "Свои телефоны, сайты, соцсети — только «по контактам в карточке клиники».",
    "Обещания результата или денег.",
    "«Уже сделали», если это не сделано.",
    "Спор с пациентом.",
    "Должности сотрудников.",
]

# «Что писать» - только правила (что писать и чего не писать) и черновик ответа, без «нам жаль»: общие правила ответа по
# пути отзыва, сжатые из промптов ответа:
# плохой и опасный - промпт ответа плохим v4b (разделы «Как писать», «Нельзя»);
# хороший - промпт ответа хорошим v3 (раздел «ПРАВИЛА ОТВЕТА»); исходные промпты прогонов в репозиторий не входят
PRAVILA_PLOHOJ = [
    "2–4 коротких предложения: сожаление о ситуации и впечатлении, без подробностей лечения.",
    "Одной фразой своими словами покажите, что поняли, о чём жалоба.",
    "Только будущее время: «разберёмся», «учтём», «проверим».",
    "Позвать связаться — только формулой «по контактам в карточке клиники».",
    "Отвечайте на языке отзыва.",
]
PRAVILA_OPASNYJ = [
    # без обещания передать отзыв и без должностей
    "Только сожаление, «мы разберёмся в ситуации лично» и просьба связаться.",
    "Без подробностей и без признания вины.",
    "Связаться — только «по контактам в карточке клиники».",
]
PRAVILA_HOROSHIJ = [
    "Длина по отзыву: короткий — одно предложение, подробный — два-три.",
    "Где есть деталь — начинайте с неё, а не со «спасибо»; «спасибо» — дальше в тексте.",
    "Не начинайте так же, как прошлые ответы клиники.",
    "Можно своими словами повторить то, что человек написал о своих ощущениях; врача, процедуру и зуб не называйте.",
    "Отвечайте на языке отзыва.",
]

ROL_TEKST = {"administrator": "администратор", "upravlyayushchij": "управляющий"}

ZAPROS = (
    "SELECT o.id, o.ploshchadka, o.zvezd, o.data, o.tekst, o.novyj, o.avtor, "
    "       k.nazvanie AS klinika, k.url_otzyvov, k.podpis, k.kod AS klinika_kod, "
    "       r.put, r.temy_nazvaniya, r.ne_pro_nas, r.ne_razobran, r.pomoshch_seychas, r.prosit_svyaz, r.ushel, "
    "       r.pometki, r.podskazka, r.sut_drugoe, r.zadacha_tekst, r.zadacha_obratilsya, r.syroe, r.kopiya_upr, "
    "       r.komu AS razbor_komu, r.opasnyj, "
    "       v.obrazec, v.otvet, v.korotkij, v.narusheniya, v.ubrano, v.tekst_admin, "
    "       v.otpravlen, v.otpravlen_korotkij, z.net_na_ploshchadke, o.demo, "
    "       v.pl_tekst, v.pl_data, v.pl_obrezan, v.pl_izmenen, v.bylo_tekst, v.bylo_zvezd, v.bylo_data, v.udalen_kogda, "
    "       z.komu, z.status, z.zakryto, z.staryj, z.srok, z.srok_polnyj, z.peredal, z.peredano_kogda, z.peredano_kommentarij, "
    "       z.obratilsya, z.itog_obrashcheniya, z.korotkij_opublikovan_kogda, z.opublikovano_kogda, "
    "       z.upr_razobrano, z.upr_zametka, z.zakryl, r.model, r.prompt_versiya, "
    "       z.itog_kod, z.upr_videl, z.upr_videl_zametka, z.obratilsya_kogda, o.nomer_otzyva, z.srok_upr, o.nepodtverzhden, z.avtor_dopisal, "
    "       o.perevod, o.perevod_kto, "
    # дата правки, с которой текущая версия отзыва на площадке («Стало» в «было -> стало»; o.data - первая публикация)
    "       (SELECT i.izmenen_data FROM istoriya_otzyva i WHERE i.otzyv_id = o.id ORDER BY i.id DESC LIMIT 1) AS stalo_data "
    "FROM otzyvy o "
    "JOIN kliniki k ON k.id = o.klinika_id "
    "JOIN zadachi z ON z.otzyv_id = o.id "
    "LEFT JOIN razbor r ON r.otzyv_id = o.id "
    "LEFT JOIN otvety v ON v.otzyv_id = o.id "
    "WHERE o.id = ? AND o.klinika_id = ?"
)


def _json(znachenie, obrazec):
    """JSON из базы -> значение того же типа, что obrazec; при порче - obrazec."""
    try:
        v = json.loads(znachenie or "")
    except (TypeError, ValueError):
        return obrazec
    return v if isinstance(v, type(obrazec)) else obrazec


def _tekstom(x) -> str:
    if isinstance(x, dict):
        return ", ".join(str(v) for v in x.values() if v)
    if isinstance(x, (list, tuple)):
        return ", ".join(str(v) for v in x if v)
    return str(x or "").strip()


def _spisok_strok(x) -> list[str]:
    """Поле цепочки, которое может быть строкой или списком -> список непустых строк."""
    if isinstance(x, (list, tuple)):
        return [t for t in (_tekstom(i) for i in x) if t]
    t = _tekstom(x)
    return [t] if t else []


def _dva_etapa(r) -> bool:
    """Первый «Опубликовал» отмечает короткий ответ: нужен срок полного и заготовка короткого. Задача управляющего (komu
    upravlyayushchij: опасный, грубость, «к руководству») - один полный ответ."""
    return (r["status"] == "otkryta" and bool(r["srok_polnyj"]) and bool(r["korotkij"])
            and (r["komu"] if "komu" in r.keys() else None) != "upravlyayushchij")


def ne_nuzhen_otvet(r) -> bool:
    """Отзыв «не про нас» / «не жалоба» без черновика: ответ не нужен (бывшая «Сделано»)."""
    chernovik = (r["tekst_admin"] or r["korotkij"] or "") if _dva_etapa(r) else (r["tekst_admin"] or r["otvet"] or "")
    return (not chernovik) and bool(r["ne_pro_nas"] or (r["put"] or "") in ("не про нас", "не жалоба"))


def _vid_izm(r) -> str:
    return izmeneniya.vid_izmeneniya(r["bylo_zvezd"], r["zvezd"], r["bylo_tekst"], r["tekst"])


def prichina_bez_otveta(r, rol: str) -> str:
    """«Закрыть без ответа» - только в трёх случаях: (а) отзыв «не про нас» / «не жалоба» без черновика; (б) правка без
    смысла (опечатка) после ответа; (в) задача открыта снова комментарием автора 2ГИС (zadachi.avtor_dopisal). ->
    причина словами или ''.

    Чья задача: администратор - только своя открытая (komu = administrator). Управляющий - любая открытая задача
    клиники, в том числе у администратора и переданная ему (peredana): у управляющего полный доступ, как у
    администратора; случаи те же, что у администратора, включая опечатку.
    У управляющего - любая незакрытая задача (открыта, ждёт полного ответа, передана ему), при любом komu."""
    if rol == "upravlyayushchij":
        if r["status"] not in OTKRYTYE + ("peredana",):
            return ""
    elif r["status"] != "otkryta" or r["komu"] != rol:
        return ""
    if ne_nuzhen_otvet(r):
        return izmeneniya.prichina_ne_nuzhen(r["put"])
    if _vid_izm(r) == izmeneniya.PRAVKA:
        return izmeneniya.PRICHINA_OPECHATKA
    if r["avtor_dopisal"]:
        return izmeneniya.PRICHINA_KOMMENTARIJ
    return ""


def vtoroj_etap(r) -> bool:
    """Короткий ответ опубликован, нужен полный: у хозяина (korotkij_opublikovan) или у управляющего, которому
    администратор передал задачу после короткого ответа (peredana с датой короткого)."""
    return r["status"] == "korotkij_opublikovan" or (r["status"] == "peredana" and bool(r["korotkij_opublikovan_kogda"]))


def _vidna(r, rol: str) -> bool:
    """Обеим ролям видна карточка любого отзыва своей клиники (ZAPROS уже фильтрует по klinika_id).

    Администратору задача не его
    (у управляющего) - только чтение: без «Изменить», «Опубликовал», «Передать»; «Обратился» и заметки - можно.
"""
    return rol in ("administrator", "upravlyayushchij")


def _plohoj_ili_opasnyj(r) -> bool:
    """Плохой отзыв, опасный (виды опасности) или по маршруту у управляющего - у таких форма «Обратился» всегда."""
    return ((r["put"] or "").startswith("плохой") or bool(_json(r["opasnyj"], []))
            or r["razbor_komu"] == "upravlyayushchij" or r["komu"] == "upravlyayushchij")


# подсказка на карточке по виду изменения отзыва после ответа (у «недоволен» её нет)
PODSKAZKA_IZMENENIYA = {
    izmeneniya.POVYSIL: izmeneniya.TEKST_SPASIBO,
    izmeneniya.PRAVKA: "Похоже, автор поправил опечатку: если ответ не нужен, нажмите «Закрыть без ответа».",
    izmeneniya.PEREPISAL: "Автор заметно изменил текст: ответьте на новый текст.",
}


def _zvezdy_izmeneniya(n: int) -> str:
    """«★★☆☆☆» для «было -> стало»; оценка вне 0..5 - пусто."""
    return "★" * n + "☆" * (5 - n) if 0 <= n <= 5 else ""


def _vid_tekst(put, ne_pro_nas) -> str:
    """Серая метка прочего отзыва: «Не жалоба» / «Не про нас» / «Прочий отзыв»."""
    put = put or ""
    if put == "не жалоба":
        return "Не жалоба"
    if ne_pro_nas or put == "не про нас":
        return "Не про нас"
    return "Прочий отзыв"


def _kogda_ili(iso) -> str:
    return _kogda(iso) or ""


def vremya_otmetki(iso) -> str:
    """Время отметки «Пациент вышел на связь»: «ДД.ММ.ГГГГ ЧЧ:ММ» (как у заметок); записано без времени - «ДД.ММ.ГГГГ»."""
    s = str(iso or "")
    d = sroki.iz_iso(s) if len(s) > 10 else None
    return d.strftime("%d.%m.%Y %H:%M") if d else format_daty(s[:10])


def _frazy_pravil(pometki: list[str]) -> str:
    for p in pometki:
        if p.lower().startswith(PREFIKS_PRAVIL) and " — " in p:
            return p.split(" — ", 1)[1].strip()
    return ""


# проверка правил показанного черновика: «передали / уже сделали / передадим» и должности (управляющий, главврач,
# директор…) - красным под черновиком (k.narusheniya). База не меняется. Ключ - как у METKI_PRAVIL
PROVERKA_CHERNOVIKA = (
    ("uzhe", re.compile(r"\bуже\s+сделал[иа]?\b|\bпередал[иа]?\b|\bпередадим\b|\bпередано\b", re.IGNORECASE)),
    ("dolzhnost", re.compile(r"\bуправляющ\w*|\bглавврач\w*|\bглавн\w*\s+врач\w*|\bдиректор\w*|\bзаведующ\w*"
                             r"|\bруководител\w*", re.IGNORECASE)),
)


def proverit_chernovik(tekst: str) -> tuple[list[str], list[str]]:
    """Нарушения в тексте черновика: (коды METKI_PRAVIL, найденные фразы). \\b в Python re работает и для кириллицы."""
    kody, frazy = [], []
    for kod, shablon in PROVERKA_CHERNOVIKA:
        najdeno = [m.group(0) for m in shablon.finditer(tekst or "")]
        if najdeno:
            kody.append(kod)
            frazy.extend(najdeno)
    return kody, list(dict.fromkeys(f.lower() for f in frazy))


def _srochnaya_pometka(p: str) -> bool:
    # после metki.chistyj_tekst пометка цепочки «нужна помощь сейчас» уже «нужна срочная помощь»
    return p.lower().startswith(("нужна помощь сейчас", "нужна срочная помощь"))


def _vazhnaya_pometka(p: str) -> bool:
    """Пометки цепочки о пациенте - не идут в общий список пометок: срочная - в «Что сделать», остальные не показываются."""
    nizhnyaya = p.lower()
    return _srochnaya_pometka(p) or "просит связаться" in nizhnyaya or "ушёл к другим" in nizhnyaya


# служебные пометки таблицы тем (cepochka\tablicy\tablica-v5.json,
# поле podskazka) администратору не показываются - это заметки разработчика о маршруте, а не совет к ответу: «без задачи
# — статистика» (тема только для статистики), «кнопка «не отвечать» с причиной» (о кнопке кабинета), «решить вручную;
# суть копится» (о сборе сути), хвост «— задача с отметкой «сделано»» (кнопки «Сделано» больше нет). Данные в базе и в
# таблице не меняются - фраза вырезается только при показе.
# Те же пометки в таблице переписаны обычным языком (вторая строка) - они тоже служебные и тоже не показываются; старые
# слова остаются для уже сохранённых разборов
SLUZHEBNYE_PODSKAZKI = ("без задачи — статистика", "кнопка «не отвечать» с причиной", "решить вручную; суть копится",
                        " — задача с отметкой «сделано»",
                        "Задачу не создаём, отзыв учитывается только в статистике",
                        "Можно не отвечать: нажмите «не отвечать» и укажите причину",
                        "Разберите отзыв вручную. Суть таких отзывов собирается отдельно",
                        "Это отдельная задача: отметьте, когда она сделана")


def _s_zaglavnoj(tekst: str) -> str:
    """Первая буква заглавная, остальной текст без изменений."""
    return tekst[:1].upper() + tekst[1:]


# Рекомендации опасных: только что писать, а не как жить - три фразы постоянного текста цепочки убраны
# (konvejer_a2_v3.py, набор демо). В уже сохранённых разборах они остаются - на экран не идут
UBRANNYE_FRAZY_OPASNYH = ("Не вносите исправления в медицинскую карту пациента.",
                          "Не предлагайте деньги за удаление отзыва.",
                          "Не пытайтесь угадать, кто автор отзыва.",
                          "нельзя: карту не править; при суде и вреде — юрист до ответа; не предлагать деньги за удаление; "
                          "не угадывать автора.")
# у опасных - отдельной строкой в «Что сделать»; та же фраза в подсказке цепочки второй раз не показывается
TEKST_YURIST = "До ответа покажите отзыв юристу"
_FRAZA_YURIST = re.compile(r"[^.;]*покажите отзыв юристу[^.;]*", re.I)
# часть подсказки темы про текст ответа (остаётся в «Рекомендациях к ответу»); остальное - действие («Разобраться: …»
# в «Что сделать»)
_PRO_TEKST_OTVETA = re.compile(r"\bв ответе\b|\bответ про\b|\bпишите\b|\bнапишите\b|\bне споря\b", re.I)


def razdelit_podskazku(tekst: str) -> tuple[str, str]:
    """Подсказка темы -> (действия для «Что сделать», про текст ответа для «Рекомендаций к ответу»).

    Подсказка режется на предложения («. ») и части через «;». Часть про текст ответа - в ней есть «в ответе», «ответ
    про», «пишите / напишите» или «не споря» (таблица тем: «Не пишите в ответе цены…», «подойдёт ответ про долгое
    лечение», «объясните её условия, не споря»); остальные части - действия («Попросите врача…», «Согласуйте ответ с
    управляющим», «Проверьте…»). Части одного предложения снова склеиваются через «; », предложения - через «. »."""
    dejstviya, pro_tekst = [], []
    for predlozhenie in re.split(r"(?<=[.!?])\s+", (tekst or "").strip()):
        chasti = [c.strip(" .") for c in predlozhenie.split(";")]
        chasti = [c for c in chasti if c]
        d = [c for c in chasti if not _PRO_TEKST_OTVETA.search(c)]
        t = [c for c in chasti if _PRO_TEKST_OTVETA.search(c)]
        if d:
            dejstviya.append(_s_zaglavnoj("; ".join(d)))
        if t:
            pro_tekst.append(_s_zaglavnoj("; ".join(t)))
    sobrat = lambda spisok: ". ".join(spisok) + "." if spisok else ""      # noqa: E731
    return sobrat(dejstviya), sobrat(pro_tekst)


def podskazka_bez_ubrannyh(tekst: str, opasnyj: bool) -> str:
    """Подсказка разбора без убранных фраз опасных (UBRANNYE_FRAZY_OPASNYH); у опасного - и без фразы про юриста
    (она строкой TEKST_YURIST в «Что сделать»)."""
    t = str(tekst or "")
    for fraza in UBRANNYE_FRAZY_OPASNYH:
        t = t.replace(fraza, " ")
    if opasnyj:
        t = _FRAZA_YURIST.sub("", t)
    t = re.sub(r"^[\s.;]+", "", t)
    t = re.sub(r"\s*([.;])(\s*[.;])+", r"\1", t)
    t = re.sub(r"([.;])(?=[А-ЯЁA-Z])", r"\1 ", t)       # «…автора отзыва.Попросите…» в старых разборах
    return re.sub(r"\s{2,}", " ", t).strip()


def bez_sluzhebnogo(tekst) -> str:
    """Подсказка разбора без служебных фраз таблицы тем (SLUZHEBNYE_PODSKAZKI); осталась одна служебная - пусто."""
    t = str(tekst or "")
    for fraza in SLUZHEBNYE_PODSKAZKI:
        t = re.sub(re.escape(fraza), "", t, flags=re.I)
    # части подсказки про то, какие отзывы относятся к теме («… — тоже сюда», «сюда же …»), - заметки для разбора, не
    # совет человеку: часть до «;» или «.» убирается целиком
    t = re.sub(r"[^;.]*\b(?:сюда|к этой теме относится)\b[^;.]*", "", t, flags=re.I)
    t = re.sub(r"[ \t]{2,}", " ", t)
    t = re.sub(r"\s*([.;])\s*(?=[.;]|$)", "", t)      # «нельзя: …. » - висящая точка или «;» после вырезанной фразы
    return t.strip(" ;\n")


# кнопка «Открыть на площадке» всегда рабочая: есть отзыв - переход к нему, нет - сообщение об ошибке; у демо -
# страница-заглушка кабинета (/otzyv/{id}/ploshchadka). Демо - выдуманная клиника (kliniki.kod), а не пометка
# otzyvy.demo: отзывы demo = 1 у настоящих клиник показываются как свои, слова «демо» на их страницах нет
DEMO_KLINIKI = frozenset({"test-clinic"})
# адрес страницы отзывов клиники годится только для отзывов своей площадки (у клиники в базе один адрес - 2ГИС;
# отзыву Яндекса он вёл на 2ГИС)
DOMEN_PLOSHCHADKI = {"2ГИС": "2gis.", "Яндекс": "yandex."}
PODSKAZKA_K_OTZYVU = "откроется этот отзыв на площадке"
PODSKAZKA_STRANICA_KLINIKI = "откроется страница отзывов клиники — найдите отзыв от {data}"
NAZVANIE_PLOSHCHADKI_V = {"2ГИС": "на 2ГИС", "Яндекс": "в Яндекс Картах"}


def demo_klinika(r) -> bool:
    return (r["klinika_kod"] or "") in DEMO_KLINIKI


def data_dlya_poiska(iso, seychas) -> str:
    """Дата отзыва для «найдите отзыв от …»: «ДД.ММ», другого года - «ДД.ММ.ГГГГ»."""
    polnaya = format_daty(iso)
    return polnaya[:5] if polnaya.endswith(str(seychas.year)) else polnaya


def adres_ploshchadki(url_otzyvov, ploshchadka) -> str:
    """Адрес страницы отзывов клиники, если он http(s) и не ведёт на другую площадку (адрес 2ГИС у отзыва Яндекса); иначе ''."""
    url = (url_otzyvov or "").strip()
    if not url.lower().startswith(("http://", "https://")):
        return ""
    host = (urlsplit(url).hostname or "").lower() + "."
    if any(domen in host for pl, domen in DOMEN_PLOSHCHADKI.items() if pl != ploshchadka):
        return ""
    return url


def knopka_ploshchadki(r, seychas) -> dict:
    """«Открыть на площадке»: {"href", "podskazka", "zaglushka"}. Кнопка всегда рабочая: демо-клиника и отзыв без
    ссылки - страница-заглушка кабинета; ссылка на сам отзыв - на него; иначе страница отзывов клиники."""
    zaglushka = f"/otzyv/{r['id']}/ploshchadka"
    url, k_otzyvu = ssylka_na_otzyv(adres_ploshchadki(r["url_otzyvov"], r["ploshchadka"]), r["ploshchadka"],
                                    r["nomer_otzyva"])
    if demo_klinika(r) or not url:
        return {"href": zaglushka, "podskazka": "", "zaglushka": True}
    if k_otzyvu:
        return {"href": url, "podskazka": PODSKAZKA_K_OTZYVU, "zaglushka": False}
    return {"href": url, "podskazka": PODSKAZKA_STRANICA_KLINIKI.format(data=data_dlya_poiska(r["data"], seychas)),
            "zaglushka": False}


def metka_srochnosti(r, seychas) -> dict | None:
    """Метка срочности в шапке карточки - без даты (срок - только в «Что сделать»): «Просрочено» и «Нужна срочная
    помощь» - красные; серые - те же слова, что в списках: «Отвечено», «Ответ на площадке», «Закрыто без ответа», «У
    управляющего», «Ждёт полного ответа»; обычный срок и «Без срока» - без метки."""
    sost = sostoyanie.sostoyanie(r)
    if sost == sostoyanie.ZAKRYT_BEZ_OTVETA:
        return metki.bejdzh(izmeneniya.ZAKRYTO_BEZ_OTVETA, "seryj")
    if sost == sostoyanie.OTVET_NA_PLOSHCHADKE:
        return metki.bejdzh(TEKST_OTVET_PLOSHCHADKA, "seryj")
    if sost == sostoyanie.OTVECHEN:
        return metki.bejdzh("Отвечено", "seryj")
    if r["status"] == "peredana":
        return metki.bejdzh(metki.TEKST_U_UPR, "seryj")
    _tekst, klass = ochered.metka_sroka(dict(r), seychas)
    if klass == "metka-prosrocheno":
        return metki.bejdzh(metki.TEKST_PROSROCHENO, "krasnyj")
    if r["pomoshch_seychas"]:
        return metki.bejdzh(metki.TEKST_POMOSHCH, "krasnyj")
    if sost == sostoyanie.ZHDET_POLNOGO:
        return metki.bejdzh(ZHDET_POLNOGO, "seryj")
    if sost == sostoyanie.U_UPRAVLYAYUSHCHEGO:
        return metki.bejdzh(metki.TEKST_U_UPR, "seryj")
    return None


# Метка шапки карточки: «Автор изменил отзыв · 4★ → 2★» (нажатие открывает таблицу «было / стало») - оценка упала -
# красная, выросла - зелёная, та же - серая (цифры видны всегда). Новый отзыв того же автора (не правка старого,
# izmeneniya.proshlyj_otzyv_avtora) - серая «Автор написал новый отзыв». Списки не меняются
TEKST_IZMENIL_OTZYV = metki.TEKST_AVTOR_IZMENIL
TEKST_NOVYJ_OTZYV = metki.TEKST_NOVYJ_OTZYV          # та же метка, что в строках списков


def metka_izmeneniya_kartochki(bylo_zvezd, zvezd) -> dict:
    """«Автор изменил отзыв · 4★ → 2★» с цветом по оценке (то же правило, что «Изменил отзыв · 4★ → 2★» в списках,
    metki.metka_izmeneniya); якорь - блок «было / стало» под текстом отзыва."""
    return {**metki.metka_izmeneniya(bylo_zvezd, zvezd, TEKST_IZMENIL_OTZYV), "yakor": "izmenenie"}


def metka_snova(k: dict) -> dict | None:
    """Третья метка шапки - автор вернулся: «Автор изменил отзыв · было → стало» (ссылка на таблицу «было / стало»),
    иначе серая «Автор изменил отзыв (дата)» - отзыв изменён после ответа клиники на площадке, прежней версии в базе
    нет; иначе серая «Автор дописал комментарий (дата)» (2ГИС), иначе серая «Автор написал новый отзыв» (есть прошлый
    отзыв того же автора)."""
    if k["izmenenie"]:
        return k["izmenenie"]["metka_shapki"]
    # изменение отзыва - «Автор изменил отзыв»; оценки до правки нет - без цифр, серая
    if (k["otvet_ploshchadki"] or {}).get("pisal_snova"):
        return metki.bejdzh(f"{TEKST_IZMENIL_OTZYV} ({k['otvet_ploshchadki']['pisal_snova']})", "seryj")
    # комментарий автора под отзывом 2ГИС - «Автор дописал комментарий (дата)», ссылка на блок комментариев
    if k.get("avtor_dopisal"):
        return {**metki.bejdzh(f"{izmeneniya.TEKST_SNOVA} ({k['avtor_dopisal']})", "seryj"), "yakor": "kommentarii"}
    if k.get("proshlyj_otzyv"):
        return {**metki.bejdzh(TEKST_NOVYJ_OTZYV, "seryj"), "yakor": "proshlyj-otzyv"}
    return None


def sluzhebnaya_pometka(p: str) -> bool:
    """Технической информации на экранах нет. Пометки разбора со стрелкой - заметки для
    программы о маршруте («ушёл к другим → модуль возврата»), а не совет администратору: на экран не идут (в базе
    остаются). Тоже - технические пометки цепочки (TEHNICHESKIE_POMETKI)."""
    s = str(p or "").lower()
    return "→" in s or "->" in s or s.startswith(TEHNICHESKIE_POMETKI)


def _chernovik_i_etap(r, dva_etapa: bool, sost: str) -> tuple[str, str]:
    """(текст в блоке ответа, его заголовок)."""
    if dva_etapa:
        return r["tekst_admin"] or r["korotkij"] or "", "Короткий ответ"            # без «первый/второй этап»
    # свой опасный управляющий закрывает одним полным ответом (серьёзному отзыву - ответ по делу, а не короткая отписка)
    # - в карточке полный черновик, как у администратора
    chernovik = r["tekst_admin"] or r["otvet"] or ""
    # после ответа это уже не черновик: заголовок «Ответ»; передан управляющему после
    # короткого ответа администратора - управляющий даёт полный (второй этап)
    etap = ("Полный ответ" if vtoroj_etap(r)
            else "Ответ" if sost in sostoyanie.ZAKRYTYE else "Черновик ответа")
    return chernovik, etap


def _tekst_sroka(r, seychas, sost: str, dva_etapa: bool, ne_nuzhen: bool) -> tuple[str, bool]:
    """Строка «Что сделать» (срок или итог задачи) и признак «старый, без срока»."""
    otkryta = r["status"] in OTKRYTYE
    # свой опасный управляющего - по маршруту цепочки; грубость и «к руководству» у него тоже без срока
    svoj_opasnyj = r["komu"] == "upravlyayushchij" and (r["razbor_komu"] or "upravlyayushchij") == "upravlyayushchij"
    # срок словами - «Ответить до ДД.ММ», «Просрочено с ДД.ММ», «Без срока»;
    # управляющему - «Желательно до ДД.ММ» (vazhnoe.napominanie). Правила сроков прежние, меняются только слова
    if dva_etapa:
        # срок полного - неделя от публикации короткого, до неё даты ещё нет
        return (f"{sroki.slova_sroka(sroki.iz_iso(r['srok']), seychas)}: короткий ответ, полный — в течение "
                f"{sroki.DNEJ_POLNOGO_POSLE_KOROTKOGO} дней после короткого"), False
    if sost == sostoyanie.ZHDET_POLNOGO:
        # у задачи управляющего срока нет - «Ждёт полного ответа».
        # Управляющий вернул задачу второго этапа со своим сроком - он главный, с подписью
        srok_polnogo = sroki.iz_iso(r["srok_upr"] or r["srok_polnyj"] or r["srok"])
        ot_upr = ", срок от управляющего" if r["srok_upr"] else ""
        # «Короткий ответ опубликован. Полный — до ДД.ММ»
        if srok_polnogo is None:
            polnyj = ZHDET_POLNOGO
        elif srok_polnogo < seychas:
            polnyj = f"Полный — просрочено с {sroki.den_prosrochki(srok_polnogo)}{ot_upr}"
        else:
            polnyj = f"Полный — до {sroki.dm(srok_polnogo)}{ot_upr}"
        return "Короткий ответ опубликован. " + polnyj, False
    if sost == sostoyanie.OTVET_NA_PLOSHCHADKE:
        return f"{TEKST_OTVET_PLOSHCHADKA} {format_daty(r['pl_data'])}", False          # время площадка не даёт - только дата
    if sost == sostoyanie.ZAKRYT_BEZ_OTVETA:
        kogda = _kogda_ili(r["zakryto"])
        return (izmeneniya.zakryto_bez_otveta(izmeneniya.prichina_zakrytiya(ne_nuzhen, r["put"], _vid_izm(r)))
                + (f" ({kogda})" if kogda else "")), False
    if sost == sostoyanie.OTVECHEN:
        return f"Отвечено {_kogda_ili(r['opublikovano_kogda'])}", False
    if r["status"] == "peredana":
        return metki.TEKST_U_UPR, False
    if svoj_opasnyj and otkryta and not r["srok"]:
        # срок у своей задачи управляющего бывает только после «Открыть снова» - тогда показывается он (ниже)
        return vazhnoe.napominanie(r["novyj"], r["data"], seychas)[0], False      # у управляющего жёсткого срока нет
    if r["komu"] == "upravlyayushchij" and otkryta and not r["srok"]:
        return sroki.BEZ_SROKA, False   # задачам управляющего (грубость, «к руководству») сроки не ставятся
    if r["srok_upr"] and r["srok"] and r["komu"] == "administrator":
        return sroki.slova_sroka(sroki.iz_iso(r["srok"]), seychas) + sroki.OT_UPRAVLYAYUSHCHEGO, False     # срок от управляющего
    if r["staryj"] or not r["srok"]:
        return sroki.BEZ_SROKA, True       # роль впереди не пишется
    return sroki.slova_sroka(sroki.iz_iso(r["srok"]), seychas), False


def _otvet_i_izmenenie(r) -> tuple[dict | None, dict | None]:
    """(ответ клиники на площадке, изменение отзыва после ответа) для блоков под текстом отзыва."""
    # ответ клиники, уже стоящий на площадке, и «пациент написал снова после ответа»
    pl_data = otvety_ploshchadki.data_dnya(r["pl_data"])
    snova = otvety_ploshchadki.pisal_snova(r["data"], r["pl_data"], r["pl_izmenen"]) if pl_data else ""
    vid_izm = izmeneniya.vid_izmeneniya(r["bylo_zvezd"], r["zvezd"], r["bylo_tekst"], r["tekst"])
    otvet_ploshchadki = ({"data": format_daty(pl_data), "tekst": r["pl_tekst"] or "", "obrezan": bool(r["pl_obrezan"]),
                          # общая красная строка - только когда прежнего отзыва нет: иначе её заменяет метка вида изменения
                          "pisal_snova": format_daty(snova) if snova and not vid_izm else ""} if pl_data else None)
    # отзыв изменён после ответа (kabinet/izmeneniya.py): «было -> стало», метка вида и подсказка
    izmenenie = None
    if vid_izm:
        izmenenie = {
            "vid": vid_izm,
            "metka_shapki": metka_izmeneniya_kartochki(r["bylo_zvezd"], r["zvezd"]),
            # строка «Оценка» таблицы «было / стало»: «★★★★☆ 4»
            "bylo_ocenka": f"{_zvezdy_izmeneniya(r['bylo_zvezd'])} {r['bylo_zvezd']}".strip(),
            "stalo_ocenka": f"{_zvezdy_izmeneniya(r['zvezd'])} {r['zvezd']}".strip(),
            "bylo_tekst": r["bylo_tekst"] or "", "bylo_data": format_daty(r["bylo_data"] or ""),
            # у «Стало» - дата правки (не дата первой публикации o.data: иначе «Было (30.11)» стояло бы
            # раньше «Стало (29.11)»); истории нет - самая поздняя дата правки площадки, иначе дата отзыва
            "stalo_data": format_daty(r["stalo_data"] or r["pl_izmenen"] or r["data"] or ""),
            # «повысил» - только ставший 4-5★; 1★ -> 2-3★ («Автор изменил отзыв») - не «короткое спасибо»
            "podskazka": ("" if vid_izm == izmeneniya.POVYSIL and (r["zvezd"] or 0) < izmeneniya.ZVEZD_HOROSHIJ
                          else PODSKAZKA_IZMENENIYA.get(vid_izm, "")),
        }
    return otvet_ploshchadki, izmenenie


def _publikaciya(r, sost: str) -> dict | None:
    """Что опубликовано у закрытой задачи: ответ клиники на площадке (с нашим вариантом) или «ждём на площадке»."""
    otvet_polnyj = r["otvet"] or ""
    # у закрытой задачи
    # опубликованным считается реальный ответ клиники на площадке; наш текст (отправленный из кабинета или черновик) -
    # по нажатию; опубликовано из кабинета, а сбор ответа ещё не принёс - «Отправлен, ждём на площадке»
    publikaciya = None
    if sost in sostoyanie.ZAKRYTYE:
        nash = r["otpravlen"] or r["tekst_admin"] or otvet_polnyj
        if r["pl_tekst"]:
            # клиника ответила сама на площадке - у всех таких, старых и новых, под реальным
            # ответом свёрнутый «Предложенный ответ — показать»: наш текст (правка, если была, иначе черновик GigaChat),
            # без сравнения текстов. «Сама» - задачу закрыла площадка или ответ клиники датирован раньше дня
            # «Опубликовал»; ответ, появившийся после «Опубликовал» из кабинета, - наш, без пометки;
            # опубликован из кабинета первый этап (короткий): ответ площадки с того дня - тоже наш
            nash_s = (r["korotkij_opublikovan_kogda"] or r["opublikovano_kogda"] or "")[:10]
            sama = (r["zakryl"] not in otvety_ploshchadki.ZAKRYLI_V_KABINETE
                    or (otvety_ploshchadki.data_dnya(r["pl_data"]) or "9999") < nash_s)
            publikaciya = {"sost": "na_ploshchadke", "variant": nash if sama else "",
                           "chernovik": otvet_polnyj if sama and otvet_polnyj != nash else ""}
        elif (r["zakryl"] in otvety_ploshchadki.ZAKRYLI_V_KABINETE and not r["demo"]
              and r["ploshchadka"] in otvety_ploshchadki.DNEJ_DO_OTVETA_NA_PLOSHCHADKE):
            publikaciya = {"sost": "zhdem", "otpravlen": nash}
    return publikaciya


def _razbor_upr(r, rol: str, razbor_syroe: dict, kody_prichin: list) -> dict | None:
    """Блок «На разбор» карточки управляющего; у администратора и вне разбора - None."""
    # «На разбор»: кто, ответ администратора, «Разобрал» и внутренняя заметка - только управляющему; у администратора
    # razbor_upr = None, заметка в его контекст не попадает.
    # Только после публикации и только ответ администратора (свой ответ управляющий не проверяет); опасный, закрытый
    # ответом клиники на площадке, - тоже на проверку; razbor.opasnyj учитывается только у них
    opasnyj_pl = r["opasnyj"] if r["zakryl"] == kopiya.ZAKRYL_PLOSHCHADKA else None
    if rol != "upravlyayushchij" or not kopiya.na_razbore_sejchas(kody_prichin, r["status"], r["zakryl"], opasnyj_pl,
                                                                   r["staryj"], r["komu"]):
        return None
    return {
        "prichiny": kopiya.podpisi_razbora(kody_prichin, opasnyj_pl),
        # жалоба только на лечение (без грубости) - правило «лечение без имени - врач», как в kopiya.sotrudniki
        "kto": kopiya.kto(razbor_syroe, "lechenie" if ("lechenie" in kody_prichin and "grubost" not in kody_prichin)
                          else None)["tekst"],
        "otvet": svodka.OTVET_SOSTOYANIE.get(r["status"], svodka.OTVETA_NET),
        # старая отметка «Видел» после публикации ответа - тоже «Просмотрено» (kopiya.prosmotreno)
        "razobrano": kopiya.prosmotreno(r["upr_razobrano"], r["upr_videl"], r["opublikovano_kogda"]),
        "razobrano_kogda": kopiya._kogda(r["upr_razobrano"]),
        "zametka": r["upr_zametka"] or "",
    }


def _sobrat(r, sessiya: dict) -> dict:
    """Все данные шаблона карточки (kartochka.html) из строки ZAPROS."""
    seychas = obshchee.seychas()
    rol = sessiya["rol"]
    administrator = rol == "administrator"
    sost = sostoyanie.sostoyanie(r)
    # задача администратора - его; задача управляющего у администратора открывается только для чтения. Передан
    # управляющему (status «peredana», komu при передаче остаётся administrator) - тоже только просмотр с надписью
    # «Отзыв ведёт управляющий»
    tolko_chtenie = administrator and (r["komu"] != "administrator" or r["status"] == "peredana")
    pometki =[str(p) for p in _json(r["pometki"], [])]
    narusheniya = [str(n) for n in _json(r["narusheniya"], [])]
    ubrano = _spisok_strok(_json(r["ubrano"], []))
    syroe = _json(r["syroe"], {})
    razbor_syroe = syroe.get("razbor") if isinstance(syroe.get("razbor"), dict) else {}
    dva_etapa = _dva_etapa(r)
    otvet_polnyj = r["otvet"] or ""
    chernovik, etap = _chernovik_i_etap(r, dva_etapa, sost)
    ne_nuzhen = ne_nuzhen_otvet(r)
    kody_chernovika, frazy_chernovika = proverit_chernovik(chernovik)

    otkryta = r["status"] in OTKRYTYE
    # две кнопки закрытия - «Опубликовал» (первый этап - «Опубликовал короткий») и «Закрыть без ответа»
    # (prichina_bez_otveta)
    knopka = "Опубликовал короткий" if dva_etapa else "Опубликовал"

    sroki_tekst, staryj_bez_sroka = _tekst_sroka(r, seychas, sost, dva_etapa, ne_nuzhen)
    # «Администратор: Передан управляющему» читалось бы как задача администратора, а
    # «Администратор: Старый отзыв: срока нет» - два двоеточия; у этих строк роль впереди не пишется
    zakryta_ploshchadkoj = sost in (sostoyanie.OTVET_NA_PLOSHCHADKE, sostoyanie.ZAKRYT_BEZ_OTVETA)
    bez_roli = r["status"] == "peredana" or staryj_bez_sroka or zakryta_ploshchadkoj
    otvet_ploshchadki, izmenenie = _otvet_i_izmenenie(r)
    udalen = format_daty(r["udalen_kogda"] or "")
    publikaciya = _publikaciya(r, sost)
    # задача ещё открыта, а клиника уже ответила на площадке (второй этап - короткий ответ на площадке, полного ещё нет;
    # или автор изменил отзыв после ответа): черновик виден сразу, ответ на площадке слева - «Прежний ответ»
    if otvet_ploshchadki is not None:
        otvet_ploshchadki["prezhnij"] = r["status"] in OTKRYTYE
    opasnyj = bool(_json(r["opasnyj"], []))
    podskazka_dejstviya, podskazka_pro_tekst = razdelit_podskazku(
        podskazka_bez_ubrannyh(bez_sluzhebnogo(metki.chistyj_tekst(r["podskazka"])), opasnyj))
    # опубликовано из кабинета, а сбор через 5 дней (обе площадки) ответа не нашёл - задача снова открыта
    net_na_ploshchadke = format_daty(r["net_na_ploshchadke"] or "") if r["status"] in OTKRYTYE else ""

    url, k_otzyvu = ssylka_na_otzyv(adres_ploshchadki(r["url_otzyvov"], r["ploshchadka"]), r["ploshchadka"],
                                    r["nomer_otzyva"])
    zvezd = r["zvezd"]
    kody_prichin = kopiya.iz_kolonki(r["kopiya_upr"])
    razbor_upr = _razbor_upr(r, rol, razbor_syroe, kody_prichin)

    # служебный текст разбора и таблицы маршрутов - через одну функцию очистки: без «(решение NN)», «вариант <код>»,
    # кодов тем и «координатора»; текст отзыва, черновик и образец ответа не трогаются
    ch = metki.chistyj_tekst
    chego_ne_pisat = list(CHEGO_NE_PISAT) + [f"Избегать: {t}" for t in map(ch, _spisok_strok(razbor_syroe.get("izbegat"))) if t]
    sovety_horoshim = [t for t in (ch(_tekstom(razbor_syroe.get("detal"))), ch(_tekstom(razbor_syroe.get("akcent")))) if t]
    pometki = [t for t in map(ch, pometki) if t]

    return {
        "id": r["id"],
        "tema": _tema(r) or "Отзыв",          # _tema - код темы словами (metki.nazvanie_temy)
        "ploshchadka": r["ploshchadka"],
        "zvezdy_polnye": (("★" * zvezd + "☆" * (5 - zvezd) + f" {zvezd} из 5") if isinstance(zvezd, int) and 0 <= zvezd <= 5
                          else "без оценки"),
        # звёзды шапки: пустые - та же залитая ★, полупрозрачная (stil.css .zv-pustye)
        "zvezdy": ({"polnye": "★" * zvezd, "pustye": "★" * (5 - zvezd), "chislo": zvezd}
                   if isinstance(zvezd, int) and 0 <= zvezd <= 5 else None),
        "data": format_daty(r["data"]),
        "avtor": avtory.imya(r["avtor"], r["syroe"]),          # имя автора
        "tekst": r["tekst"],
        # казахский отзыв: под оригиналом «Перевод на русский:» (источник перевода не зашит: kabinet/perevod.py)
        "perevod": (r["perevod"] or "").strip(),
        "perevod_podpis": perevod.podpis(r["perevod_kto"]),
        # полоса у текста отзыва и метка у звёзд - красные у плохого, зелёные у хорошего;
        # правило то же, что в списках (razbor.put начинается с «хороший»)
        "horoshij": horoshij(r["put"]),
        # третья метка - «Не про нас» / «Не жалоба» (серая), как раздел «Прочие» в «Все отзывы»
        "vid": vid_otzyva(r["put"]),
        "vid_tekst": _vid_tekst(r["put"], r["ne_pro_nas"]),
        "rol_tekst": ROL_TEKST.get(rol, rol),
        "tolko_chtenie": tolko_chtenie,
        # в шапке не больше трёх меток - вид, срочность (без даты), «Автор написал снова»
        "metka_srochnosti": metka_srochnosti(r, seychas),
        "knopka_ploshchadki": knopka_ploshchadki(r, seychas),
        # закрыто «Закрыть без ответа» - строка в «Варианте ответа» вместо черновика
        "zakryto_bez_otveta": sroki_tekst if sost == sostoyanie.ZAKRYT_BEZ_OTVETA else "",
        "ne_razobran": bool(r["ne_razobran"]),
        # у отвеченного - кто ответил (zadachi.zakryl), а не хозяин задачи: управляющий ответил на задачу администратора
        # - «Управляющий: Отвечено …»
        "komu_tekst": (r["zakryl"] if sost in sostoyanie.ZAKRYTYE and r["zakryl"]
                       else ROL_TEKST.get(r["komu"], r["komu"] or "")),
        "sroki_tekst": sroki_tekst,
        "bez_roli": bez_roli,
        "otvet_ploshchadki": otvet_ploshchadki,
        "izmenenie": izmenenie,
        "udalen": udalen,
        "publikaciya": publikaciya,
        "yurist": TEKST_YURIST if opasnyj else "",
        "podskazka_dejstviya": podskazka_dejstviya,
        "net_na_ploshchadke": net_na_ploshchadke,
        # «Закрыть без ответа» - причина, если кнопка доступна сейчас этой роли, иначе пусто (управляющему - у любой
        # задачи клиники)
        "bez_otveta_prichina": prichina_bez_otveta(r, rol),
        # задача разбора начинается с маленькой буквы; на экране она отдельная фраза - первая буква заглавная
        "zadacha_tekst": _s_zaglavnoj(ch(r["zadacha_tekst"])),
        # «Управляющий тоже видит: …» в карточке администратора нет
        "pometki": [p for p in pometki if not p.lower().startswith(PREFIKS_PRAVIL) and not _vazhnaya_pometka(p)
                    and not sluzhebnaya_pometka(p)],
        # в «Что сделать» - только срочная помощь; «просит связаться» и «ушёл к другим» не показываются (видно из текста
        # отзыва, действия по ним нет)
        "srochnye": [p for p in pometki if _srochnaya_pometka(p) and not sluzhebnaya_pometka(p)],
        # подсказка темы: про текст ответа - в «Рекомендациях к ответу», действия - «Разобраться: …» в «Что сделать»
        "podskazka": podskazka_pro_tekst,
        "sut_drugoe": ch(r["sut_drugoe"]),
        "sovety_horoshim": sovety_horoshim,
        "redaktor_ubral": "; ".join(ubrano),
        # образец ответа (otvety.obrazec) на экране не показывается (дублировал черновик), в базе остаётся
        "pravila_otveta": (PRAVILA_OPASNYJ if (bool(_json(r["opasnyj"], [])) or r["razbor_komu"] == "upravlyayushchij")
                           else PRAVILA_HOROSHIJ if horoshij(r["put"]) else PRAVILA_PLOHOJ),
        "temy": [t for t in dict.fromkeys(metki.nazvanie_temy(t) for t in _json(r["temy_nazvaniya"], [])) if t],
        "chego_ne_pisat": chego_ne_pisat,
        # нарушения цепочки + проверка показанного черновика (proverit_chernovik)
        "narusheniya": list(dict.fromkeys(t for t in (METKI_PRAVIL.get(n) or metki.nazvanie_temy(n)
                                                      for n in narusheniya + kody_chernovika) if t)),
        "frazy_pravil": ", ".join(f for f in [_frazy_pravil(pometki)] + frazy_chernovika if f),
        "chernovik": chernovik,
        "etap": etap,
        "dva_etapa": dva_etapa,
        "polnyj_otvet": otvet_polnyj if (dva_etapa and otvet_polnyj) else "",
        "otvet_ne_nuzhen": ne_nuzhen,
        "opublikoval_tekst": knopka,
        "url_ploshchadki": url,
        "nepodtverzhden": bool(r["nepodtverzhden"]),          # «Неподтверждённый на 2ГИС»
        "url_k_otzyvu": k_otzyvu,
        # подсказка второго этапа (полный ответ после короткого) - по площадке
        "podskazka_vtorogo_etapa": (PODSKAZKA_VTOROGO_ETAPA.get(r["ploshchadka"], "")
                                    if vtoroj_etap(r) else ""),
        "zadacha_obratilsya": podskazka_svyazi(ch(r["zadacha_obratilsya"])),
        "obratilsya": r["obratilsya"] or "",
        "itog": r["itog_obrashcheniya"] or "",          # комментарий к итогу (у старых записей - их свободный текст)
        # итога выбором нет - только текст в заметках; старые коды в базе (zadachi.itog_kod) остаются, на экран не идут.
        # «Отмечено ДД.ММ.ГГГГ ЧЧ:ММ» - с временем, как в заметках; старая отметка без времени - только дата
        "obratilsya_kogda": vremya_otmetki(r["obratilsya_kogda"]),
        # «Видел» управляющего по отзыву, где пациент вышел на связь (только управляющему, как «Проверил»)
        "svyaz_upr": ({"videl": bool(r["upr_videl"]), "videl_kogda": kopiya._kogda(r["upr_videl"]),
                       "zametka": r["upr_videl_zametka"] or ""}
                      if rol == "upravlyayushchij" and r["obratilsya"] == "da" else None),
        "peredana": r["status"] == "peredana",
        "status": r["status"],
        "komu": r["komu"],
        "peredal": ROL_TEKST.get(r["peredal"] or "", r["peredal"] or "администратор"),
        "peredano_kogda": _kogda_ili(r["peredano_kogda"]),
        "peredano_kommentarij": r["peredano_kommentarij"] or "",
        "razbor_upr": razbor_upr,
        # одна кнопка «Просмотрено» вместо «Проверил» и «Видел»; отметка - первая из двух (старые тоже считаются)
        "prosmotreno_upr": ({"da": bool((razbor_upr and razbor_upr["razobrano"])
                                        or (r["obratilsya"] == "da" and r["upr_videl"])),
                             "kogda": kopiya._kogda(kopiya.prosmotreno_kogda(r["upr_razobrano"], r["upr_videl"])),
                             "zametka": (razbor_upr["zametka"] if razbor_upr else "") or r["upr_videl_zametka"] or ""}
                            if rol == "upravlyayushchij" and (razbor_upr or r["obratilsya"] == "da") else None),
        # строки «Черновик подготовил ИИ: модель …, промпт …» на экране нет (технической информации на экранах нет).
        # Модель и версия промпта остаются в базе (razbor.model, razbor.prompt_versiya) для разработчиков. Ответ не
        # нужен («не про нас» без черновика) - «Опубликовал» нет, только «Закрыть без ответа»
        "mozhno_dejstvovat": administrator and otkryta and not tolko_chtenie and not ne_nuzhen,
        # «Обратился: да/нет» и итог: обе роли на любом отзыве своей клиники
        "mozhno_otmetit_itog": True,
        # форма показывается всегда у плохих и опасных; у остальных - только если есть текст «если пациент обратится»
        "pokazat_obratilsya": bool(r["zadacha_obratilsya"]) or _plohoj_ili_opasnyj(r),
        # управляющий может всё сам - правит черновик любой открытой задачи своей клиники
        "mozhno_pravit": r["status"] in _mozhno_pravit_statusy(rol) and not ne_nuzhen and not tolko_chtenie,
        # почему задача у управляющего: «Опасный отзыв», «Грубость», «Просят руководство»
        "pochemu_u_vas": (kopiya.pochemu_u_upravlyayushchego(r["razbor_komu"] or r["komu"], kody_prichin)
                          if rol == "upravlyayushchij" and r["komu"] == "upravlyayushchij" else []),
    }


# как дать полный ответ после короткого на площадке - одним из двух способов
PODSKAZKA_VTOROGO_ETAPA = {
    "Яндекс": ("Измените свой ответ на Яндексе: допишите полный ответ под коротким или замените короткий целиком — "
               "как уместнее. После правки ответ снова проходит модерацию (около 3 дней)."),
    "2ГИС": "Добавьте комментарий под своим ответом на 2ГИС.",
}

# «Открыть на площадке» - к самому отзыву (или его ветке комментариев). 2ГИС: адрес отзыва - адрес страницы отзывов
# клиники + /review/<номер отзыва> (проверено: адрес браузера после
# открытия ветки отзыва в пробном сборе с перехватом, «adres_posle»; записи сбора в репозиторий не входят). Яндекс: адрес
# отдельного отзыва не подтверждён - ссылка на страницу отзывов клиники, как было
_URL_OTZYVOV_2GIS = re.compile(r"^https://2gis\.[a-z]+/[a-z_-]+/firm/[0-9]+/tab/reviews/?$")


def ssylka_na_otzyv(url: str, ploshchadka, nomer) -> tuple[str, bool]:
    """(адрес для «Открыть на площадке», ведёт ли он к самому отзыву)."""
    nomer = str(nomer or "").strip()
    if url and ploshchadka == "2ГИС" and nomer.isdigit() and _URL_OTZYVOV_2GIS.match(url):
        return url.rstrip("/") + "/review/" + nomer, True
    return url, False


def _oshibka(request: Request, tekst: str, kod: int):
    return shablony.TemplateResponse(request, "oshibka.html", {"tekst": tekst}, status_code=kod)


def _zadacha_administratora(conn, otzyv_id: int, klinika_id) -> dict:
    """Задача своей клиники, адресованная администратору; иначе 404."""
    z = conn.execute(
        "SELECT z.id, z.status, z.komu, z.srok_polnyj, v.korotkij "
        "FROM zadachi z LEFT JOIN otvety v ON v.otzyv_id = z.otzyv_id "
        "WHERE z.otzyv_id = ? AND z.klinika_id = ? AND z.komu = 'administrator'",
        (otzyv_id, klinika_id)).fetchone()
    if z is None:
        raise HTTPException(status_code=404, detail=NE_NAJDEN)
    return dict(z)


# «← Назад» карточки: туда, откуда её открыли (список, раздел главной, другая карточка), а не history.back. Источник -
# заголовок Referer с того же хоста, только страницы кабинета из белого списка; запоминается в сессии по номеру отзыва
# (после действий карточка переадресует сама на себя - Referer тогда сама карточка, источник берётся из сессии).
# Нет источника - главная роли
_NAZAD_PUTI = re.compile(r"^/(?:spisok(?:/[a-z_-]+)?|otzyvy|otvechennye|upravlyayushchij(?:/[a-z_-]+)?|otzyv/\d+)$")
NAZAD_GLAVNAYA = {"administrator": "/spisok", "upravlyayushchij": "/upravlyayushchij"}
NAZAD_V_SESSII = 10          # сколько последних карточек помнит сессия


def istochnik_iz_referer(request: Request, otzyv_id: int) -> str:
    """Адрес страницы кабинета (путь и запрос), с которой открыли карточку otzyv_id, или ''. Чужой хост, страница не из
    _NAZAD_PUTI и сама эта карточка - ''."""
    ref = request.headers.get("referer") or ""
    if not ref:
        return ""
    try:
        chasti = urlsplit(ref)
    except ValueError:
        return ""
    if chasti.scheme not in ("http", "https") or chasti.netloc != request.headers.get("host", request.url.netloc):
        return ""
    put = chasti.path
    if not _NAZAD_PUTI.match(put) or put == f"/otzyv/{otzyv_id}":
        return ""
    return put + (f"?{chasti.query}" if chasti.query else "")


def ssylka_nazad(request: Request, otzyv_id: int, rol: str) -> str:
    """«← Назад»: источник из Referer (и запомнить его в сессии), иначе запомненный для этой карточки, иначе главная."""
    zapomneno = request.session.get("nazad")
    zapomneno = dict(zapomneno) if isinstance(zapomneno, dict) else {}
    klyuch = str(otzyv_id)
    istochnik = istochnik_iz_referer(request, otzyv_id)
    # вернулись из другой карточки (ссылка «прошлый отзыв» и «← Назад» оттуда) - прежний источник этой карточки главнее:
    # иначе «Назад» гонял бы между двумя карточками
    if istochnik.startswith("/otzyv/") and isinstance(zapomneno.get(klyuch), str):
        istochnik = ""
    if istochnik:
        zapomneno.pop(klyuch, None)
        zapomneno[klyuch] = istochnik
        while len(zapomneno) > NAZAD_V_SESSII:
            zapomneno.pop(next(iter(zapomneno)))
        request.session["nazad"] = zapomneno
        return istochnik
    staryj = zapomneno.get(klyuch)
    if isinstance(staryj, str) and _NAZAD_PUTI.match(urlsplit(staryj).path):
        return staryj
    return NAZAD_GLAVNAYA.get(rol, "/")


@router.get("/otzyv/{otzyv_id}")
def kartochka(request: Request, otzyv_id: int, sohraneno: str = ""):
    sessiya = trebuetsya_rol(request, "administrator", "upravlyayushchij")
    with soedinenie() as conn:
        r = conn.execute(ZAPROS, (otzyv_id, sessiya["klinika_id"])).fetchone()
        lenta = zametki.lenta(conn, otzyv_id, sessiya["klinika_id"]) if r is not None else []
        proshlyj = izmeneniya.proshlyj_otzyv_avtora(conn, sessiya["klinika_id"], otzyv_id) if r is not None else None
        # прежние ответы клиники на площадке (заменённые и снятые) - не стираются, видны в карточке
        istoriya_pl = conn.execute(
            "SELECT pl_tekst, pl_data, prichina, kogda FROM otvety_pl_istoriya WHERE otzyv_id = ? AND prichina IN (?, ?, ?) "
            "ORDER BY id DESC", (otzyv_id, otvety_ploshchadki.PRICHINA_ZAMENEN, otvety_ploshchadki.PRICHINA_SNYAT,
                                 otvety_ploshchadki.PRICHINA_SNYAT_POSLE_PRAVKI)
        ).fetchall() if r is not None else []
        # комментарии 2ГИС в ветке отзыва
        vetka = kommentarii.vetka(conn, otzyv_id) if r is not None else []
        # строку видит тот, кто ведёт задачу, - и управляющий у переданной ему задачи
        vedet = r is not None and (r["status"] in OTKRYTYE
                                   or (r["status"] == "peredana" and sessiya["rol"] == "upravlyayushchij"))
        dopisal = (r["avtor_dopisal"] or "") if vedet else ""
    if r is None or not _vidna(r, sessiya["rol"]):
        raise HTTPException(status_code=404, detail=NE_NAJDEN)
    k = _sobrat(r, sessiya)
    # новый отзыв того же автора - отдельный отзыв; пометка со ссылкой на прошлый отзыв
    k["proshlyj_otzyv"] = ({"id": proshlyj["id"], "data": format_daty(proshlyj["data"] or ""),
                            "zvezdy": "★" * proshlyj["zvezd"] if isinstance(proshlyj["zvezd"], int) else ""}
                           if proshlyj is not None else None)
    k["zametki"] = lenta
    # текст «с чем вышел на связь» пишется в заметки; старая запись в поле итога
    # (itog_obrashcheniya), которой в заметках нет, показывается строкой «Записано раньше: …» - ничего не теряется
    k["svyaz_staryj_tekst"] = svyaz_staryj_tekst(k["itog"], lenta) if k["obratilsya"] == "da" else ""
    k["vetka_kommentariev"] = vetka
    k["avtor_dopisal"] = format_daty(dopisal)
    k["metka_snova"] = metka_snova(k)
    k["istoriya_pl"] = [{"tekst": h["pl_tekst"] or "", "data": format_daty(otvety_ploshchadki.data_dnya(h["pl_data"]) or ""),
                         "pometka": (f"снят площадкой после правки отзыва {format_daty(h['kogda'][:10])}"
                                     if h["prichina"] == otvety_ploshchadki.PRICHINA_SNYAT_POSLE_PRAVKI
                                     else f"снят с площадки {format_daty(h['kogda'][:10])}"
                                     if h["prichina"] == otvety_ploshchadki.PRICHINA_SNYAT
                                     else f"заменён клиникой {format_daty(h['kogda'][:10])}")} for h in istoriya_pl]
    k["maks_zametki"] = zametki.MAKS_ZAMETKI
    if sessiya["rol"] == "upravlyayushchij":
        # поле «Срок» формы «Передать администратору» - по умолчанию срок модуля
        from .marshruty_upravlyayushchij import srok_po_umolchaniyu
        den = srok_po_umolchaniyu({"status": r["status"], "srok": r["srok_upr"] or r["srok"], "staryj": r["staryj"],
                                   "komu": r["komu"], "korotkij_opublikovan_kogda": r["korotkij_opublikovan_kogda"]})
        k["segodnya"] = obshchee.seychas().date().isoformat()
        # срок модуля уже прошёл - поле пустое (пустое = срок модуля), иначе браузер не даст отправить форму (min =
        # сегодня), а сервер ответит ошибкой
        k["srok_peredachi"] = den.isoformat() if den and den.isoformat() >= k["segodnya"] else ""
    k["itog_sohranen"] = sohraneno == "itog"        # значение сверяется с константой, в шаблон текст из адреса не идёт
    k["nazad"] = ssylka_nazad(request, otzyv_id, sessiya["rol"])
    return shablony.TemplateResponse(request, "kartochka.html", {"sessiya": sessiya, "k": k})


@router.get("/otzyv/{otzyv_id}/ploshchadka")
def ploshchadka_zaglushka(request: Request, otzyv_id: int):
    """Страница-заглушка «Открыть на площадке»: у демо-клиники - «Демо: здесь откроется отзыв…», у настоящей клиники без
    ссылки - «Ссылка на этот отзыв не найдена…». Только вошедшим и только отзыв своей клиники (ZAPROS фильтрует по
    klinika_id). У настоящей клиники со ссылкой - переход на площадку."""
    sessiya = trebuetsya_rol(request, "administrator", "upravlyayushchij")
    with soedinenie() as conn:
        r = conn.execute(ZAPROS, (otzyv_id, sessiya["klinika_id"])).fetchone()
    if r is None or not _vidna(r, sessiya["rol"]):
        raise HTTPException(status_code=404, detail=NE_NAJDEN)
    seychas = obshchee.seychas()
    knopka = knopka_ploshchadki(r, seychas)
    if not knopka["zaglushka"]:
        return RedirectResponse(knopka["href"], status_code=303)
    zvezd = r["zvezd"]
    s = {
        "id": r["id"],
        "demo": demo_klinika(r),
        "ploshchadka_v": NAZVANIE_PLOSHCHADKI_V.get(r["ploshchadka"], "на площадке"),
        "data": format_daty(r["data"]),
        "data_poiska": data_dlya_poiska(r["data"], seychas),
        "zvezdy": (("★" * zvezd + "☆" * (5 - zvezd) + f" {zvezd} из 5") if isinstance(zvezd, int) and 0 <= zvezd <= 5
                   else "без оценки"),
        "tekst": (r["tekst"] or "").strip(),
        "ploshchadka": r["ploshchadka"],
    }
    return shablony.TemplateResponse(request, "ploshchadka.html", {"sessiya": sessiya, "s": s})


def _mozhno_pravit_statusy(rol: str) -> tuple:
    """Статусы, в которых черновик правится: у администратора - открытые; у управляющего ещё «передана»
    (администратор передал ему - задача теперь его)."""
    return OTKRYTYE + ("peredana",) if rol == "upravlyayushchij" else OTKRYTYE


def _zadacha_dlya_pravki(conn, otzyv_id: int, sessiya: dict) -> dict:
    """Администратор правит только свои задачи; управляющий - любую задачу своей клиники."""
    if sessiya["rol"] == "administrator":
        return _zadacha_administratora(conn, otzyv_id, sessiya["klinika_id"])
    z = conn.execute("SELECT z.id, z.status FROM zadachi z WHERE z.otzyv_id = ? AND z.klinika_id = ?",
                     (otzyv_id, sessiya["klinika_id"])).fetchone()
    if z is None:
        raise HTTPException(status_code=404, detail=NE_NAJDEN)
    return dict(z)


@router.post("/otzyv/{otzyv_id}/izmenit")
def izmenit(request: Request, otzyv_id: int, tekst: str = Form("")):
    sessiya = trebuetsya_rol(request, "administrator", "upravlyayushchij")
    tekst = tekst.strip()
    with soedinenie() as conn:
        z = _zadacha_dlya_pravki(conn, otzyv_id, sessiya)
        if z["status"] not in _mozhno_pravit_statusy(sessiya["rol"]):
            return _oshibka(request, "Задача уже закрыта, правка невозможна", 409)
        if not 1 <= len(tekst) <= MAKS_OTVETA:
            return _oshibka(request, "Текст ответа пуст или слишком длинный", 400)
        bylo = conn.execute("SELECT tekst_admin FROM otvety WHERE otzyv_id = ?", (otzyv_id,)).fetchone()
        zhurnal.zapisat_polya(conn, otzyv_id, sessiya["klinika_id"], sessiya["rol"], "pravka_otveta",
                              {"tekst_admin": bylo["tekst_admin"] if bylo else None}, {"tekst_admin": tekst})
        conn.execute(
            "INSERT INTO otvety (otzyv_id, tekst_admin, izmeneno) VALUES (?, ?, ?) "
            "ON CONFLICT(otzyv_id) DO UPDATE SET tekst_admin = excluded.tekst_admin, izmeneno = excluded.izmeneno",
            (otzyv_id, tekst, obshchee.seychas().isoformat(timespec="seconds")))
    return RedirectResponse(f"/otzyv/{otzyv_id}", status_code=303)


def zhurnal_publikacii(conn, otzyv_id: int, klinika_id, rol: str, status_bylo: str, status_stalo: str) -> None:
    """Журнал «Опубликовал» (обе роли): короткий ответ - korotkij_opublikovan (и сброс правки tekst_admin, если она была),
    полный - otvechena (задача закрыта). Вызывать до изменения otvety (сброса tekst_admin), в той же транзакции."""
    deystvie = "opublikoval_korotkij" if status_stalo == "korotkij_opublikovan" else "opublikoval"
    stalo: dict = {"status": status_stalo}
    bylo: dict = {"status": status_bylo}
    if status_stalo == "korotkij_opublikovan":
        v = conn.execute("SELECT tekst_admin FROM otvety WHERE otzyv_id = ?", (otzyv_id,)).fetchone()
        bylo["tekst_admin"], stalo["tekst_admin"] = (v["tekst_admin"] if v else None), None
    zhurnal.zapisat_polya(conn, otzyv_id, klinika_id, rol, deystvie, bylo, stalo)


def ustarela(z: dict, status_bylo: str) -> bool:
    """Форма отправлена со страницы, на которой задача была в другом статусе: повторный клик, «Назад» и повторная
    отправка, вторая вкладка. Пустой status_bylo - старая форма без поля: проверка только по статусу в базе."""
    return bool(status_bylo) and status_bylo != z["status"]


def opublikovat_zadachu(conn, z: dict, otzyv_id: int, klinika_id, rol: str, zakryl: str) -> str | None:
    """«Опубликовал» для задачи z (обе роли): первый этап двухэтапной задачи -> korotkij_opublikovan (правка tekst_admin
    сбрасывается), иначе -> otvechena. Возвращает новый статус или None, если ничего не изменилось.

    UPDATE сверяет прежний статус (AND status = ?): если между чтением и записью задачу успел изменить другой запрос
    (двойной клик, вторая вкладка, вторая роль), ничего не меняется и журнал не пишется.
"""
    seychas_dt = obshchee.seychas()
    seychas = seychas_dt.isoformat(timespec="seconds")
    otpravlen = tekst_na_ekrane(conn, otzyv_id, klinika_id, rol)
    if _dva_etapa(z):
        # срок полного ответа - неделя от публикации короткого
        srok_polnyj = sroki.srok_polnogo_ot_korotkogo(seychas_dt).isoformat(timespec="seconds")
        cur = conn.execute(
            # срок от управляющего был на первый этап; у полного ответа - срок модуля (неделя от короткого), подпись
            # «срок от управляющего» у него не ставится
            "UPDATE zadachi SET status = 'korotkij_opublikovan', korotkij_opublikovan_kogda = ?, srok_polnyj = ?, "
            "srok_upr = NULL, net_na_ploshchadke = NULL WHERE id = ? AND klinika_id = ? AND status = ?",
            (seychas, srok_polnyj, z["id"], klinika_id, z["status"]))
        if cur.rowcount != 1:
            return None
        zhurnal_publikacii(conn, otzyv_id, klinika_id, rol, z["status"], "korotkij_opublikovan")
        # правка короткого ответа не теряется - она в снимке otpravlen_korotkij; tekst_admin освобождается под полный
        # ответ второго этапа (иначе второй этап показал бы короткий текст)
        conn.execute("UPDATE otvety SET otpravlen_korotkij = ?, otpravlen_kogda = ?, tekst_admin = NULL WHERE otzyv_id = ?",
                     (otpravlen, seychas, otzyv_id))
        return "korotkij_opublikovan"
    cur = conn.execute(
        "UPDATE zadachi SET status = 'otvechena', opublikovano_kogda = ?, zakryto = ?, zakryl = ? "
        "WHERE id = ? AND klinika_id = ? AND status = ?", (seychas, seychas, zakryl, z["id"], klinika_id, z["status"]))
    if cur.rowcount != 1:
        return None
    zhurnal_publikacii(conn, otzyv_id, klinika_id, rol, z["status"], "otvechena")
    # снимок отправленного текста; «На площадке ответа нет» после новой публикации снимается
    conn.execute("UPDATE otvety SET otpravlen = ?, otpravlen_kogda = ? WHERE otzyv_id = ?", (otpravlen, seychas, otzyv_id))
    conn.execute("UPDATE zadachi SET net_na_ploshchadke = NULL WHERE id = ?", (z["id"],))
    return "otvechena"


def tekst_na_ekrane(conn, otzyv_id: int, klinika_id, rol: str) -> str:
    """Текст ответа, который карточка показывает роли rol сейчас (правка, черновик, короткий или готовый короткий ответ
    управляющего) - снимок для otvety.otpravlen. Нет строки или текста - пустая строка."""
    r = conn.execute(ZAPROS, (otzyv_id, klinika_id)).fetchone()
    if r is None:
        return ""
    return _sobrat(r, {"rol": rol})["chernovik"] or ""


def otvet_ne_nuzhen_v_baze(conn, otzyv_id: int, klinika_id) -> bool:
    """ne_nuzhen_otvet по строке базы (для маршрутов «Опубликовал» обеих ролей)."""
    r = conn.execute(ZAPROS, (otzyv_id, klinika_id)).fetchone()
    return r is not None and ne_nuzhen_otvet(r)


@router.post("/otzyv/{otzyv_id}/opublikoval")
def opublikoval(request: Request, otzyv_id: int, status_bylo: str = Form("")):
    sessiya = trebuetsya_rol(request, "administrator")
    with soedinenie() as conn:
        z = _zadacha_administratora(conn, otzyv_id, sessiya["klinika_id"])
        if z["status"] not in OTKRYTYE:
            return RedirectResponse("/spisok", status_code=303)       # повторное нажатие: ничего не меняем
        if ustarela(z, status_bylo):
            # двойной клик по «Опубликовал короткий ответ»: второй запрос не закрывает задачу
            return RedirectResponse(f"/otzyv/{otzyv_id}", status_code=303)
        if z["status"] == "otkryta" and otvet_ne_nuzhen_v_baze(conn, otzyv_id, sessiya["klinika_id"]):
            # кнопки «Сделано» нет - старая вкладка не закрывает отзыв «не про нас» как ответ (иначе через 5 дней сверка
            # с площадкой открыла бы его снова «На площадке ответа нет»)
            return RedirectResponse(f"/otzyv/{otzyv_id}", status_code=303)
        stalo = opublikovat_zadachu(conn, z, otzyv_id, sessiya["klinika_id"], "administrator", "администратор")
    if stalo == "korotkij_opublikovan" or stalo is None:
        return RedirectResponse(f"/otzyv/{otzyv_id}", status_code=303)
    return RedirectResponse("/spisok", status_code=303)


@router.post("/otzyv/{otzyv_id}/otvet-ne-nuzhen")
def otvet_ne_nuzhen(request: Request, otzyv_id: int):
    """«Закрыть без ответа» (вместо прежних «Сделано» и «Ответ не нужен»). Задача
    закрывается одним нажатием: otvechena, opublikovano_kogda NULL, zakryl = «ответ не нужен» (это не ответ: в «отвечено
    в срок», медиану, работу за неделю и «Проверить» не идёт; на площадке не проверяется -
    otvety_ploshchadki.vernut_bez_otveta_na_ploshchadke его не возвращает), запись в журнал с причиной словами.

    Администратор - только своя открытая задача; управляющий - любая открытая или переданная ему задача клиники (полный
    доступ, как у администратора). Только в трёх случаях (prichina_bez_otveta, условие проверяется здесь, на сервере):
    отзыв «не про нас» / «не жалоба» без черновика (бывшая «Сделано»); правка без смысла после ответа; задача открыта
    снова комментарием автора 2ГИС (zadachi.avtor_dopisal).
    Старая вкладка, прямой POST при другом условии и повторное нажатие ничего не меняют. Повторная загрузка того же
    комментария задачу снова не открывает (kommentarii.primenit)."""
    sessiya = trebuetsya_rol(request, "administrator", "upravlyayushchij")
    rol = sessiya["rol"]
    with soedinenie() as conn:
        r = conn.execute(ZAPROS, (otzyv_id, sessiya["klinika_id"])).fetchone()
        # администратор - только свою задачу; управляющий - любую задачу клиники (prichina_bez_otveta)
        if r is None or (rol == "administrator" and r["komu"] != rol):
            raise HTTPException(status_code=404, detail=NE_NAJDEN)
        prichina = prichina_bez_otveta(r, rol)
        if not prichina:
            return RedirectResponse(f"/otzyv/{otzyv_id}", status_code=303)
        z_id = conn.execute("SELECT id FROM zadachi WHERE otzyv_id = ? AND klinika_id = ?",
                            (otzyv_id, sessiya["klinika_id"])).fetchone()["id"]
        seychas = obshchee.seychas().isoformat(timespec="seconds")
        # zakryl - «ответ не нужен» у обеих ролей (не ответ: в работу администратора не идёт); кто закрыл - в журнале (rol)
        cur = conn.execute(
            "UPDATE zadachi SET status = 'otvechena', opublikovano_kogda = NULL, zakryto = ?, zakryl = ? "
            "WHERE id = ? AND klinika_id = ? AND status = ?",
            (seychas, izmeneniya.ZAKRYL_NE_NUZHEN, z_id, sessiya["klinika_id"], r["status"]))
        if cur.rowcount == 1:
            if prichina == izmeneniya.PRICHINA_KOMMENTARIJ:
                conn.execute("UPDATE zadachi SET avtor_dopisal = NULL WHERE id = ?", (z_id,))
            zhurnal.zapisat_polya(conn, otzyv_id, sessiya["klinika_id"], rol, "otvet_ne_nuzhen",
                                  {"status": r["status"], "prichina": None},
                                  {"status": "otvechena", "prichina": izmeneniya.zakryto_bez_otveta(prichina)})
    return RedirectResponse("/spisok" if rol == "administrator" else "/upravlyayushchij", status_code=303)


@router.post("/otzyv/{otzyv_id}/peredat")
def peredat(request: Request, otzyv_id: int, kommentarij: str = Form("")):
    sessiya = trebuetsya_rol(request, "administrator")
    kommentarij = kommentarij.strip()
    with soedinenie() as conn:
        z = _zadacha_administratora(conn, otzyv_id, sessiya["klinika_id"])
        # переданная задача - своё сообщение; закрытая - прежнее
        if z["status"] == "peredana":
            return _oshibka(request, "Задача уже передана управляющему", 409)
        if z["status"] not in OTKRYTYE:
            return _oshibka(request, "Задача уже закрыта, передать её нельзя", 409)
        if not kommentarij:
            return _oshibka(request, "Напишите, почему передаёте", 400)
        if len(kommentarij) > MAKS_KOMMENTARIJ:
            return _oshibka(request, TEKST_DLINNYJ_KOMMENTARIJ, 400)
        bylo = conn.execute("SELECT peredano_kommentarij FROM zadachi WHERE id = ?", (z["id"],)).fetchone()
        # AND status = ?: если задачу успели изменить между чтением и записью - ничего не меняем
        cur = conn.execute(
            "UPDATE zadachi SET status = 'peredana', peredal = 'администратор', peredano_kogda = ?, "
            "peredano_kommentarij = ? WHERE id = ? AND klinika_id = ? AND status = ?",
            (obshchee.seychas().isoformat(timespec="seconds"), kommentarij, z["id"], sessiya["klinika_id"], z["status"]))
        if cur.rowcount != 1:
            return RedirectResponse(f"/otzyv/{otzyv_id}", status_code=303)
        zhurnal.zapisat_polya(conn, otzyv_id, sessiya["klinika_id"], "administrator", "peredal_upravlyayushchemu",
                              {"status": z["status"], "peredano_kommentarij": bylo["peredano_kommentarij"]},
                              {"status": "peredana", "peredano_kommentarij": kommentarij})
        # комментарий передачи - и в ленту заметок: переписка туда-обратно не теряется
        zametki.dobavit(conn, otzyv_id, sessiya["klinika_id"], "administrator", kommentarij, "upravlyayushchemu")
    return RedirectResponse("/spisok?peredano=1", status_code=303)       # сообщение в списке


def _zadacha_kliniki(conn, otzyv_id: int, klinika_id) -> dict:
    """Задача любого отзыва своей клиники (любой хозяин); иначе 404."""
    z = conn.execute("SELECT z.id, z.status FROM zadachi z WHERE z.otzyv_id = ? AND z.klinika_id = ?",
                     (otzyv_id, klinika_id)).fetchone()
    if z is None:
        raise HTTPException(status_code=404, detail=NE_NAJDEN)
    return dict(z)


POMETKA_SVYAZ = "Пациент вышел на связь"
POMETKA_SVYAZ_SNYATA = "Отметка о связи снята"


def svyaz_staryj_tekst(tekst, lenta: list[dict]) -> str:
    """Текст поля итога (zadachi.itog_obrashcheniya), которого нет ни в одной заметке, - запись до переключателя; иначе
    ''."""
    t = (tekst or "").strip()
    if not t or any(t in (z.get("tekst") or "") for z in lenta):
        return ""
    return t


@router.post("/otzyv/{otzyv_id}/obratilsya")
def obratilsya(request: Request, otzyv_id: int, obratilsya: str = Form(""), itog: str = Form("")):
    """Переключатель «Пациент вышел на связь» (вкл-выкл; с чем вышел на связь - в общих заметках).

    obratilsya = «da» - включён; пусто или «net» - выключен (флажок формы без отметки не отправляется). Факт связи -
    по-прежнему zadachi.obratilsya (по нему считают статистика и часть «Пациент вышел на связь» управляющего). Текст
    itog («с чем вышел на связь, что сказал») - строкой в общие заметки отзыва: «Пациент вышел на связь: …» (роль и
    время - у заметки); последний текст остаётся и в itog_obrashcheniya (его показывают строки списков). Итога выбором
    нет (только текст): поле itog_kod формы не читается, колонка zadachi.itog_kod не меняется (старые итоги не
    стираются, на экран не идут).
    Включили впервые - заметка «Пациент вышел на связь» даже без текста; выключили сохранённую отметку - заметка
    «Отметка о связи снята», текст очищается (как прежнее «нет»); выключенный и так - ничего не меняется.
    obratilsya_kogda - время первой отметки (по нему считает «Статистика»); новая отметка после снятия - отзыв снова в
    части «Пациент вышел на связь» у управляющего (upr_videl сбрасывается).
"""
    sessiya = trebuetsya_rol(request, "administrator", "upravlyayushchij")
    itog = itog.strip()
    with soedinenie() as conn:
        # обе роли - любой отзыв своей клиники
        z = _zadacha_kliniki(conn, otzyv_id, sessiya["klinika_id"])
        if obratilsya not in ("da", "net", "") or len(itog) > MAKS_ITOG:
            return _oshibka(request, "Не удалось сохранить: текст — до 1000 знаков", 400)
        vkl = obratilsya == "da"
        bylo = dict(conn.execute("SELECT obratilsya, itog_obrashcheniya, obratilsya_kogda, upr_videl "
                                 "FROM zadachi WHERE id = ?", (z["id"],)).fetchone())
        if not vkl and bylo["obratilsya"] != "da":
            return RedirectResponse(f"/otzyv/{otzyv_id}#obratilsya", status_code=303)     # и так выключен
        seychas = obshchee.seychas().isoformat(timespec="seconds")
        novaya_da = vkl and bylo["obratilsya"] != "da"
        if vkl:
            kogda, videl = (seychas if novaya_da else bylo["obratilsya_kogda"]), (None if novaya_da else bylo["upr_videl"])
            kommentarij = itog or bylo["itog_obrashcheniya"] or ""
            zametka = (POMETKA_SVYAZ + (f": {itog}" if itog else "")) if (novaya_da or itog) else ""
        else:
            # снятие отметки: прежний текст поля итога, которого нет в заметках, переносится в заметку
            staryj = svyaz_staryj_tekst(bylo["itog_obrashcheniya"], zametki.lenta(conn, otzyv_id, sessiya["klinika_id"]))
            kogda, videl, kommentarij = None, bylo["upr_videl"], ""
            zametka = POMETKA_SVYAZ_SNYATA + (f" (было записано: {staryj})" if staryj else "")
        if zametka:
            zametki.dobavit(conn, otzyv_id, sessiya["klinika_id"], sessiya["rol"], zametka)
        obratilsya = "da" if vkl else "net"
        itog = kommentarij
        stalo = {"obratilsya": obratilsya, "itog_obrashcheniya": itog,
                 "obratilsya_kogda": kogda, "upr_videl": videl}
        zhurnal.zapisat_polya(conn, otzyv_id, sessiya["klinika_id"], sessiya["rol"], "obratilsya", bylo, stalo)
        conn.execute(
            "UPDATE zadachi SET obratilsya = ?, itog_obrashcheniya = ?, obratilsya_kogda = ?, upr_videl = ? "
            "WHERE id = ? AND klinika_id = ?",
            (obratilsya, itog, kogda, videl, z["id"], sessiya["klinika_id"]))
    # после «Сохранить итог» - короткое «Сохранено» у формы (без JS, по адресу)
    return RedirectResponse(f"/otzyv/{otzyv_id}?sohraneno=itog#obratilsya", status_code=303)


@router.post("/otzyv/{otzyv_id}/zametka")
def zametka(request: Request, otzyv_id: int, tekst: str = Form("")):
    """Внутренняя заметка по отзыву: обе роли, любой отзыв своей клиники; только добавление."""
    sessiya = trebuetsya_rol(request, "administrator", "upravlyayushchij")
    tekst = tekst.strip()
    with soedinenie() as conn:
        _zadacha_kliniki(conn, otzyv_id, sessiya["klinika_id"])
        if not 1 <= len(tekst) <= zametki.MAKS_ZAMETKI:
            return _oshibka(request, f"Заметка пустая или длиннее {zametki.MAKS_ZAMETKI} знаков", 400)
        zametki.dobavit(conn, otzyv_id, sessiya["klinika_id"], sessiya["rol"], tekst)
        zhurnal.zapisat(conn, otzyv_id, sessiya["klinika_id"], sessiya["rol"], "zametka", "zametki", None, tekst)
    return RedirectResponse(f"/otzyv/{otzyv_id}#zametki", status_code=303)
