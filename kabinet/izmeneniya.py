"""Отзыв изменён (пациент написал снова) и отзыв удалён с площадки.

Правила:
- ответ клиники уже стоит на площадке -> отзыв «отвечен», в очередь не идёт;
- пациент изменил ТОТ ЖЕ отзыв после ответа -> задача открывается, на карточке «было -> стало»; повысил оценку - строка
  в статистике; метки - metki_izmeneniya; понизил или дописал претензию - срок как у нового плохого, повторное
  недовольство - копия управляющему; правка без смысла - кнопка «Закрыть без ответа»; удалён с площадки - метка «Отзыв
  удалён»;
- НОВЫЙ отзыв того же автора - отдельный отзыв и отдельная задача, не «было -> стало».

Как устроено:
- изменение узнаётся по версии с площадки, помеченной «изменён» (2ГИС пишет «18 января 2025, изменён»; дата при пометке
  - дата правки: на странице ответ клиники от 8 октября стоит под отзывом «9 октября, изменён»);
- версия сопоставляется с отзывом базы: клиника + площадка + НОМЕР автора площадки (не имя) + дата первой публикации,
  если она известна, иначе клиника + площадка + номер автора с ЕДИНСТВЕННЫМ кандидатом (nayti_otzyv_avtora); нет номера
  автора или уверенного кандидата - не связываем, версия идёт как новый отзыв;
- primenit_izmenenie обновляет ту же строку otzyvy (текст, звёзды), прежнюю версию пишет в istoriya_otzyva, а для «было
  -> стало» после ответа - в otvety.bylo_*; вторую строку и вторую задачу не заводит; дата отзыва (otzyvy.data) остаётся
  датой первой публикации, дата правки - otvety.pl_izmenen;
- изменение после ответа клиники (на площадке или в кабинете) переоткрывает задачу с НОВЫМ сроком от даты изменения
  (zadachi.srok_ot): свежая правка (не старше 7 дней на момент загрузки) - срок до конца следующего дня (у «недоволен» -
  ещё полный ответ за 3 дня, как у нового плохого), давняя - без срока, в «Старые».

Вид изменения (vid_izmeneniya):
- «povysil»   - оценка выросла: зелёная метка, ответ - короткое спасибо, строка «Повысили оценку после ответа»;
- «nedovolen» - оценка упала (в том числе 5 -> 4) или при оценке 3 и ниже текст заметно изменён: красная метка;
- «perepisal» - оценка та же (4-5), текст заметно изменён: серая метка, ответ нужен;
- «pravka»    - оценка та же, текст почти тот же (опечатка): задача открыта, администратор закрывает её «Закрыть без
  ответа».
Правила модуля: только параметризованные запросы и с klinika_id; время - аргументом или obshchee.seychas().
"""
from __future__ import annotations

import difflib
import json
import re
import sqlite3
from datetime import timedelta

from . import metki, obshchee, sroki

POVYSIL, NEDOVOLEN, PEREPISAL, PRAVKA = "povysil", "nedovolen", "perepisal", "pravka"
PORIG_OPECHATKI = 0.9           # похожесть текстов (0..1), с которой правка считается опечаткой
KOD_PRICHINY = "napisal_snova"
TEKST_UDALEN = "Отзыв удалён"
TEKST_SPASIBO = "Достаточно короткого спасибо."
ZAKRYL_NE_NUZHEN = obshchee.ZAKRYL_NE_NUZHEN   # zadachi.zakryl после кнопки «Ответ не нужен» (не ответ администратора)
ROL_SISTEMY = "система"

# одна кнопка «Закрыть без ответа» вместо «Сделано» и «Ответ не нужен»; причину
# кабинет пишет сам - в карточке, «Отвеченных» и журнале. В базе zakryl остаётся ZAKRYL_NE_NUZHEN (старые записи
# работают)
ZAKRYTO_BEZ_OTVETA = "Закрыто без ответа"
PRICHINA_NE_PRO_NAS = "отзыв не про клинику"
PRICHINA_NE_ZHALOBA = "отзыв не жалоба"
PRICHINA_OPECHATKA = "автор поправил опечатку"
PRICHINA_KOMMENTARIJ = "комментарий автора без вопроса"


def prichina_ne_nuzhen(put) -> str:
    """Причина для отзыва «не про нас» / «не жалоба» (бывшая «Сделано»)."""
    return PRICHINA_NE_ZHALOBA if (put or "") == "не жалоба" else PRICHINA_NE_PRO_NAS


def prichina_zakrytiya(ne_nuzhen: bool, put, vid: str) -> str:
    """Причина у задачи, закрытой без ответа: отзыв не про клинику (не жалоба) / правка-опечатка / комментарий автора."""
    if ne_nuzhen:
        return prichina_ne_nuzhen(put)
    if vid == PRAVKA:
        return PRICHINA_OPECHATKA
    return PRICHINA_KOMMENTARIJ


def zakryto_bez_otveta(prichina: str) -> str:
    return f"{ZAKRYTO_BEZ_OTVETA}: {prichina}"
DEJSTVIE_IZMENEN = "otzyv_izmenen_posle_otveta"
DNEJ_SVEZHEJ_PRAVKI = 7          # как у новых отзывов (importer.SVEZHIJ_DNEJ): давняя правка - без срока

VIDY = {"povysili": "Повысили оценку после ответа", "udaleny": "Отзывов удалено с площадки"}


def _sloy(t) -> str:
    return re.sub(r"\s+", " ", str(t or "").casefold().replace("ё", "е")).strip()


def _data_dnya(z) -> str:
    s = str(z or "").strip()[:10]
    return s if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s) else ""


def vid_izmeneniya(bylo_zvezd, zvezd, bylo_tekst, tekst) -> str:
    """Вид изменения по прежним и новым звёздам и тексту (пусто - прежнего состояния нет)."""
    if not isinstance(bylo_zvezd, int) or not isinstance(zvezd, int):
        return ""
    if zvezd > bylo_zvezd:
        return POVYSIL
    if zvezd < bylo_zvezd:
        return NEDOVOLEN                     # любое понижение оценки - не «правка без смысла»
    if difflib.SequenceMatcher(None, _sloy(bylo_tekst), _sloy(tekst)).ratio() >= PORIG_OPECHATKI:
        return PRAVKA
    return NEDOVOLEN if zvezd <= 3 else PEREPISAL


# тексты меток изменения отзыва. Изменение отзыва в списках, «Требует внимания» и на дашборде - «Изменил отзыв · 4★ →
# 2★» (metki.metka_izmeneniya: упала - красная, выросла - зелёная, та же - серая). «Автор написал снова» - только метка
# комментария автора под отзывом 2ГИС (metki.TEKST_DOPISAL): это не изменение отзыва
TEKST_SNOVA = metki.TEKST_DOPISAL
TEKST_IZMENIL = metki.TEKST_IZMENIL
ZVEZD_HOROSHIJ = 4                           # «стал 4-5★»


def metki_izmeneniya(z) -> list[dict]:
    """Метки по изменению отзыва (z - строка/словарь с bylo_zvezd, bylo_tekst, zvezd, tekst, udalen_kogda).

    «Автор повысил оценку» - только если отзыв стал 4-5★ (зелёная); понижение - «Автор понизил оценку» (красная: красный
    - цвет отрицательного). Остальное (звёзды те же или сдвиг в пределах 1-3★) - одна серая метка «Автор изменил отзыв»,
    подробности - в «было -> стало». «Правка отзыва после ответа» (опечатка) - серая; «Отзыв удалён» - красная, как в
    карточке. Вид изменения (vid_izmeneniya) для сроков и копии управляющему не меняется. Нет изменения - пусто."""
    itog = []
    if z["udalen_kogda"]:
        itog.append(metki.bejdzh(TEKST_UDALEN, "krasnyj"))   # как в карточке: удаление отзыва - тревожное (красное)
    vid = vid_izmeneniya(z["bylo_zvezd"], z["zvezd"], z["bylo_tekst"], z["tekst"])
    if not vid:
        return itog
    # цвет - по оценке: понизил - красная, повысил - зелёная, иначе серая;
    # текст - «Изменил отзыв · 4★ → 2★» (цифры видны и у серой)
    itog.append(metki.metka_izmeneniya(z["bylo_zvezd"], z["zvezd"]))
    return itog


# ---------- сопоставление версии с отзывом базы ----------

def nomer_avtora(znachenie) -> str:
    """Номер автора площадки для сравнения (пробелы по краям не важны); нет номера - ''."""
    return str(znachenie or "").strip()


def nayti_otzyv_avtora(conn: sqlite3.Connection, klinika_id: int, ploshchadka: str, avtor_id, data_pervaya="",
                       isklyuchit=(), data_pravki="") -> int | None:
    """Отзыв базы, версией которого может быть изменённая запись площадки: та же клиника, площадка и НОМЕР автора
    площадки (otzyvy.avtor_id; не имя); известна дата первой публикации -
    ещё и она. Подходит ровно один - его id, иначе None (нет кандидата или их несколько - не связываем: лучше показать
    как новый, чем приписать чужой отзыв). Номера автора нет (2ГИС его в сохранённой странице не даёт) - None: по одному
    имени не связываем (у разных людей бывает одно имя, например «Apple User»).

    isklyuchit - id, которые версией быть не могут: уже сопоставленные и ЖИВЫЕ в том же сборе (отзыв базы сам стоит на
    площадке своей строкой - значит, изменённая запись того же автора - ДРУГОЙ отзыв).
    data_pravki - дата правки: отзыв, опубликованный позже правки, её прежней версией быть не может."""
    nomer = nomer_avtora(avtor_id)
    if not nomer:
        return None
    pervaya = _data_dnya(data_pervaya)
    pravka = _data_dnya(data_pravki)
    kandidaty = [r["id"] for r in conn.execute(
        "SELECT id, data FROM otzyvy WHERE klinika_id = ? AND ploshchadka = ? AND demo = 0 AND TRIM(COALESCE(avtor_id, '')) = ?",
        (klinika_id, ploshchadka, nomer))
        if r["id"] not in isklyuchit and (not pervaya or _data_dnya(r["data"]) == pervaya)
        and (not pravka or not _data_dnya(r["data"]) or _data_dnya(r["data"]) <= pravka)]
    return kandidaty[0] if len(kandidaty) == 1 else None


def proshlyj_otzyv_avtora(conn: sqlite3.Connection, klinika_id: int, otzyv_id: int):
    """Прошлый отзыв того же автора об этой клинике на той же площадке (новый отзыв того же автора - отдельный отзыв; в
    карточке - пометка со ссылкой на прошлый): самый свежий из более ранних (дата раньше, при равной - id меньше). Автор
    узнаётся только по номеру автора площадки (otzyvy.avtor_id), не по имени. Нет номера автора или прошлого отзыва -
    None; иначе строка (id, data, zvezd).
    Демо и настоящие не смешиваются (полная демо-база показывает все случаи): у настоящего отзыва прошлый ищется только
    среди настоящих, у демо - только среди демо той же клиники."""
    tek = conn.execute("SELECT avtor_id, ploshchadka, data, demo FROM otzyvy WHERE id = ? AND klinika_id = ?",
                       (otzyv_id, klinika_id)).fetchone()
    if tek is None or not nomer_avtora(tek["avtor_id"]):
        return None
    data = str(tek["data"] or "")
    proshlye = [r for r in conn.execute(
        "SELECT id, data, zvezd FROM otzyvy WHERE klinika_id = ? AND ploshchadka = ? AND demo = ? AND id <> ? "
        "AND TRIM(COALESCE(avtor_id, '')) = ?",
        (klinika_id, tek["ploshchadka"], 1 if tek["demo"] else 0, otzyv_id, nomer_avtora(tek["avtor_id"])))
        if (str(r["data"] or ""), r["id"]) < (data, otzyv_id)]
    return max(proshlye, key=lambda r: (str(r["data"] or ""), r["id"])) if proshlye else None


def _tot_zhe_tekst(a, b) -> bool:
    """Тексты одной версии: совпадают без учёта регистра, знаков и пробелов, или один обрезан площадкой («…» на конце)
    и является началом другого. Дописанный текст без «…» - уже другая версия."""
    def chist(t):
        return re.sub(r"[\W_]+", " ", str(t or "").casefold().replace("ё", "е").rstrip().rstrip("…")).strip()
    a, b = obshchee.bez_hvosta_eshche(a), obshchee.bez_hvosta_eshche(b)       # «… Ещё» Яндекса = «…»
    na, nb = chist(a), chist(b)
    if na == nb:
        return True
    obrezan_a, obrezan_b = str(a or "").rstrip().endswith("…"), str(b or "").rstrip().endswith("…")
    return bool(na) and bool(nb) and ((obrezan_a and nb.startswith(na)) or (obrezan_b and na.startswith(nb)))


def moment_otveta(z) -> str:
    """ГГГГ-ММ-ДД последнего ответа клиники на отзыв: на площадке (otvety.pl_data), в кабинете (опубликован полный или
    короткий) или закрытие «Ответ не нужен». Ответа нет - пусто."""
    daty = [_data_dnya(z["pl_data"]), _data_dnya(z["opublikovano_kogda"]), _data_dnya(z["korotkij_opublikovan_kogda"])]
    if z["zakryl"] == ZAKRYL_NE_NUZHEN:
        daty.append(_data_dnya(z["zakryto"]))
    return max(daty)


def sroki_posle_izmeneniya(izmenen_data, vid, komu, podklyuchena, uvideno) -> tuple[int, str | None, str | None]:
    """(staryj, srok, srok_polnyj) задачи, переоткрытой изменением отзыва: свежая правка (после подключения клиники и не
    старше DNEJ_SVEZHEJ_PRAVKI дней на момент, когда её увидели) - срок до конца следующего дня от даты правки, у
    «недоволен» ещё полный ответ за 3 дня (как у нового плохого); у задачи управляющего срока нет (правило модуля);
    давняя правка - старый отзыв без срока (не «сразу просрочена»)."""
    d, u = sroki.v_datu(izmenen_data), sroki.v_datu(uvideno)
    svezhaya = (d is not None and (not podklyuchena or d.isoformat() >= str(podklyuchena)[:10])
                and (u is None or d >= u - timedelta(days=DNEJ_SVEZHEJ_PRAVKI)))
    if not svezhaya:
        return 1, None, None
    srok_tekst = "24 ч" + (", " + sroki.POLNYJ_MARKER if vid == NEDOVOLEN else "")
    srok, polnyj = sroki.vychislit_sroki(d, srok_tekst, komu, True)
    return 0, (srok.isoformat(timespec="seconds") if srok else None), (polnyj.isoformat(timespec="seconds") if polnyj else None)


def _zadacha(conn: sqlite3.Connection, otzyv_id: int):
    return conn.execute(
        "SELECT o.id AS otzyv_id, o.klinika_id, o.zvezd, o.tekst, o.data, o.demo, k.podklyuchena, "
        "       v.pl_data, v.pl_izmenen, v.bylo_zvezd, v.bylo_tekst, "
        "       z.id AS zid, z.status, z.komu, z.zakryl, z.zakryto, z.opublikovano_kogda, z.korotkij_opublikovan_kogda "
        "FROM otzyvy o JOIN kliniki k ON k.id = o.klinika_id LEFT JOIN otvety v ON v.otzyv_id = o.id "
        "LEFT JOIN zadachi z ON z.otzyv_id = o.id WHERE o.id = ?", (otzyv_id,)).fetchone()


def pereotkryt(conn: sqlite3.Connection, otzyv_id: int, izmenen_data: str, vid: str = "", deystvie: str = DEJSTVIE_IZMENEN) -> bool:
    """Задача отзыва после изменения отзыва ПОСЛЕ ответа клиники: закрытая (otvechena) снова открывается, у открытой
    обновляется срок; срок - новый, от даты изменения (sroki_posle_izmeneniya). Задачу у управляющего (peredana) не трогает.
    Запись в журнал от «система». Возвращает True, если задача была закрыта и открыта снова."""
    z = _zadacha(conn, otzyv_id)
    if z is None or z["zid"] is None or z["status"] == "peredana":
        return False
    staryj, srok, polnyj = sroki_posle_izmeneniya(izmenen_data, vid, z["komu"], z["podklyuchena"],
                                                  obshchee.seychas().date())
    if z["status"] == "otvechena":
        from . import zhurnal
        zhurnal.zapisat(conn, otzyv_id, z["klinika_id"], ROL_SISTEMY, deystvie, "status", "otvechena", "otkryta")
        conn.execute("UPDATE zadachi SET status = 'otkryta', opublikovano_kogda = NULL, zakryto = NULL, zakryl = NULL, "
                     "korotkij_opublikovan_kogda = NULL, srok_ot = ?, staryj = ?, srok = ?, srok_polnyj = ?, "
                     "vydano_den = NULL WHERE id = ? AND klinika_id = ?",
                     (_data_dnya(izmenen_data), staryj, srok, polnyj, z["zid"], z["klinika_id"]))
        return True
    conn.execute("UPDATE zadachi SET srok_ot = ?, staryj = ?, srok = ?, srok_polnyj = ? WHERE id = ? AND klinika_id = ?",
                 (_data_dnya(izmenen_data), staryj, srok, polnyj, z["zid"], z["klinika_id"]))
    return False


def primenit_izmenenie(conn: sqlite3.Connection, otzyv_id: int, zvezd, tekst, izmenen_data, istochnik: str = "",
                       otvet_ploshchadki: str = "") -> str:
    """Новая версия ТОГО ЖЕ отзыва. Возвращает:
    'net'          - текст и звёзды те же (повторная загрузка, правка уже учтена): ничего, кроме даты правки, не
    меняется; 'izmenen'      - отзыв изменён до ответа клиники: строка обновлена, прежняя версия - в истории, задача как
    была; 'pereotkryt'   - изменён после ответа, задача была закрыта и открыта снова с новым сроком; 'posle_otveta' -
    изменён после ответа, задача и так открыта (срок обновлён).
    После ответа ещё: «было -> стало» (otvety.bylo_*), повторное недовольство - копия управляющему."""
    z = _zadacha(conn, otzyv_id)
    if z is None:
        return "net"
    izmenen = _data_dnya(izmenen_data) or obshchee.seychas().date().isoformat()
    zvezd = zvezd if isinstance(zvezd, int) else z["zvezd"]
    # дата правки: самая поздняя из известных (повторная загрузка старого файла её не откатывает)
    conn.execute("UPDATE otvety SET pl_izmenen = ? WHERE otzyv_id = ? AND (pl_izmenen IS NULL OR pl_izmenen < ?)",
                 (izmenen, otzyv_id, izmenen))
    if zvezd == z["zvezd"] and _tot_zhe_tekst(tekst, z["tekst"]):
        return "net"
    # otvet_ploshchadki - дата ответа клиники, который стоит на площадке под этой же версией (строка сбора): он мог ещё
    # не попасть в базу, а правка уже после него
    otvet = max(moment_otveta(z), _data_dnya(otvet_ploshchadki))
    posle = bool(otvet) and izmenen > otvet
    prezhnyaya = conn.execute("SELECT izmenen_data FROM istoriya_otzyva WHERE otzyv_id = ? ORDER BY id DESC LIMIT 1",
                              (otzyv_id,)).fetchone()
    bylo_data = prezhnyaya[0] if prezhnyaya else _data_dnya(z["data"])
    seychas = obshchee.seychas().isoformat(timespec="seconds")
    conn.execute("INSERT INTO istoriya_otzyva (otzyv_id, klinika_id, uvideno, izmenen_data, bylo_data, bylo_zvezd, bylo_tekst, "
                 "stalo_zvezd, stalo_tekst, posle_otveta, istochnik) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (otzyv_id, z["klinika_id"], seychas, izmenen, bylo_data, z["zvezd"], z["tekst"], zvezd, str(tekst or ""),
                  1 if posle else 0, istochnik))
    conn.execute("UPDATE otzyvy SET zvezd = ?, tekst = ? WHERE id = ? AND klinika_id = ?",
                 (zvezd, obshchee.bez_hvosta_eshche(tekst), otzyv_id, z["klinika_id"]))     # хвост «… Ещё»
    conn.execute("UPDATE razbor SET sut_kratko = NULL WHERE otzyv_id = ?", (otzyv_id,))     # суть была про прежний текст
    if not z["demo"]:
        zhdat_razbora(conn, otzyv_id)      # новая версия разбирается заново целиком
    if not _tot_zhe_tekst(tekst, z["tekst"]):
        # перевод был от прежнего текста - под новым не показывается;
        # новый текст переводится при следующем запуске scripts/perevod_gigachat.py (он сверяет отпечаток текста)
        conn.execute("UPDATE otzyvy SET perevod = NULL, perevod_kto = NULL, perevod_kogda = NULL WHERE id = ?", (otzyv_id,))
    if not posle:
        return "izmenen"
    conn.execute("UPDATE otvety SET bylo_tekst = ?, bylo_zvezd = ?, bylo_data = ?, bylo_otzyv_id = NULL WHERE otzyv_id = ?",
                 (z["tekst"], z["zvezd"], bylo_data, otzyv_id))
    vid = vid_izmeneniya(z["zvezd"], zvezd, z["tekst"], tekst)
    otkryta = pereotkryt(conn, otzyv_id, izmenen, vid)
    if vid == NEDOVOLEN:
        dobavit_kopiyu_za_povtornoe(conn, z["klinika_id"], otzyv_id)
    return "pereotkryt" if otkryta else "posle_otveta"


# ---------- изменённый отзыв разбирается заново ----------
# Когда автор изменил отзыв (текст или звёзды), модуль заново разбирает новую
# версию целиком - хороший/плохой, тема, «опасный?», «ушёл?», черновик ответа (суть и перевод - как уже сделано: они
# сбрасываются выше и дозаполняются своими путями). Задача остаётся у того, кто её ведёт (хозяин не меняется); если
# новая версия опасная - управляющему уходит копия (importer.primenit_pererazbor). Метки изменения и повторное открытие
# не меняются.
# Как устроено: primenit_izmenenie помечает отзыв «ждёт разбора» (razbor.pererazbor = 1); выводы прежней версии
# убираются, и до разбора отзыв показывается так же, как отзыв без разбора («ИИ не обработал», без темы и черновика).
# Свой сбор (kabinet/sbor_novyh.py) прогоняет такие отзывы той же цепочкой GigaChat, что и новые, и записывает разбор в
# ту же строку (importer.importirovat_pererazbor). Демо-отзывы (otzyvy.demo = 1) заново не разбираются: их разбор -
# снимок из демо-набора, GigaChat для них не вызывается.
ZHDET_RAZBORA, RAZOBRAN_ZANOVO = 1, 2          # razbor.pererazbor
# выводы разбора прежней версии: пока новая не разобрана, их на экране нет. komu (маршрут цепочки) и srok_tekst
# остаются: хозяина и сроки задачи задаёт логика изменения и повторного открытия, а не разбор
SBROS_RAZBORA = {"ocenka": None, "put": "", "temy": "[]", "temy_nazvaniya": "[]", "zona": "", "opasnyj": "[]", "ushel": 0,
                 "predlozhenie": 0, "ne_pro_nas": 0, "pomoshch_seychas": 0, "prosit_svyaz": 0, "pometki": "[]",
                 "podskazka": "", "sut_drugoe": "", "zadacha_tekst": "", "zadacha_obratilsya": "", "temy_pohvaly": None,
                 "ne_razobran": 1, "pererazbor": ZHDET_RAZBORA}
# черновик ответа был к прежней версии; правка администратора (otvety.tekst_admin) не трогается - как при замене
# «не разобранной» записи (importer._obnovit_ne_razobrannyj)
SBROS_OTVETA = {"obrazec": "", "chernovik": "", "posle_redaktora": "", "otvet": "", "korotkij": None, "narusheniya": "[]",
                "ubrano": "[]"}


def zhdat_razbora(conn: sqlite3.Connection, otzyv_id: int) -> None:
    """Отзыв ждёт разбора новой версии. Причина копии «написал снова» (её ставит изменение, не разбор) остаётся,
    остальные причины копии были выводами прежнего разбора. Задачу (хозяин, статус, сроки) не трогает."""
    r = conn.execute("SELECT kopiya_upr FROM razbor WHERE otzyv_id = ?", (otzyv_id,)).fetchone()
    if r is None:
        return
    from . import kopiya
    polya = {**SBROS_RAZBORA,
             "kopiya_upr": json.dumps([k for k in kopiya.iz_kolonki(r[0]) if k == KOD_PRICHINY], ensure_ascii=False)}
    # имена колонок - константы модуля
    conn.execute(f"UPDATE razbor SET {', '.join(k + ' = ?' for k in polya)} WHERE otzyv_id = ?", (*polya.values(), otzyv_id))
    conn.execute(f"UPDATE otvety SET {', '.join(k + ' = ?' for k in SBROS_OTVETA)} WHERE otzyv_id = ?",
                 (*SBROS_OTVETA.values(), otzyv_id))


def zhdut_razbora(conn: sqlite3.Connection, klinika_id: int) -> list:
    """Отзывы клиники, ждущие разбора новой версии, без демо: строки (id, data, zvezd, tekst, avtor, ploshchadka)."""
    return conn.execute(
        "SELECT o.id, o.data, o.zvezd, o.tekst, o.avtor, o.ploshchadka FROM otzyvy o JOIN razbor r ON r.otzyv_id = o.id "
        "WHERE o.klinika_id = ? AND o.demo = 0 AND r.pererazbor = ? ORDER BY o.id", (klinika_id, ZHDET_RAZBORA)).fetchall()


def povtornoe_nedovolstvo(conn: sqlite3.Connection, otzyv_id: int) -> bool:
    """Повторное недовольство: последняя правка после ответа - «недоволен», а прежняя версия сама была плохой правкой
    после ответа (оценка 3 и ниже) - пациент недоволен второй раз подряд после ответов клиники."""
    pravki = conn.execute("SELECT bylo_zvezd, bylo_tekst, stalo_zvezd, stalo_tekst FROM istoriya_otzyva "
                          "WHERE otzyv_id = ? AND posle_otveta = 1 ORDER BY id DESC LIMIT 2", (otzyv_id,)).fetchall()
    if len(pravki) < 2:
        return False
    posl, prezh = pravki
    return (vid_izmeneniya(posl[0], posl[2], posl[1], posl[3]) == NEDOVOLEN
            and isinstance(prezh[2], int) and prezh[2] <= 3)


def dobavit_kopiyu_za_povtornoe(conn: sqlite3.Connection, klinika_id: int, otzyv_id: int) -> bool:
    """Повторное недовольство - управляющему копия (причина «napisal_snova» в razbor.kopiya_upr). Уже есть - ничего."""
    if not povtornoe_nedovolstvo(conn, otzyv_id):
        return False
    from . import importer, kopiya
    importer.prostavit_kopii(conn, klinika_id)          # причины ещё не посчитаны (NULL) - считаем, чтобы не затереть их
    r = conn.execute("SELECT kopiya_upr FROM razbor WHERE otzyv_id = ?", (otzyv_id,)).fetchone()
    if r is None:
        return False
    kody = kopiya.iz_kolonki(r[0])
    if KOD_PRICHINY in kody:
        return False
    conn.execute("UPDATE razbor SET kopiya_upr = ? WHERE otzyv_id = ?",
                 (json.dumps(kody + [KOD_PRICHINY], ensure_ascii=False), otzyv_id))
    return True


# ---------- статистика за период: строки «Повысили оценку после ответа» и «Отзывов удалено с площадки» ----------

ZAPROS = ("SELECT o.id AS otzyv_id, o.zvezd AS zvezd, o.tekst AS tekst, v.bylo_zvezd, v.bylo_tekst, v.udalen_kogda, "
          "{polya} FROM otzyvy o JOIN zadachi z ON z.otzyv_id = o.id LEFT JOIN razbor r ON r.otzyv_id = o.id "
          "JOIN otvety v ON v.otzyv_id = o.id WHERE o.klinika_id = ? ")


def _stroki(conn: sqlite3.Connection, uslovie: str, args: tuple, seychas) -> list[dict]:
    rows = conn.execute(ZAPROS.format(polya=metki.polya_sql(conn)) + uslovie +          # фрагменты - константы кода
                        " ORDER BY o.data DESC, o.id DESC", args).fetchall()
    itog = []
    for r in rows:
        s = metki.stroka(r, seychas)
        itog.append({**s, "metki": list(s["metki"]) + metki_izmeneniya(r)})
    return itog


def za_period(conn: sqlite3.Connection, klinika_id: int, nachalo: str, konec: str, seychas) -> dict:
    """Повысили оценку после ответа - только отзывы, ставшие 4-5★ (1★ -> 2-3★ - «Автор изменил отзыв»), по дате
    изменения отзыва (otvety.pl_izmenen, иначе дата отзыва); удалены с площадки - по дате, когда это увидела загрузка.
    Число на экране = len() списка."""
    nachalo, konec = str(nachalo)[:10], str(konec)[:10]
    povysili = _stroki(conn, "AND v.bylo_zvezd IS NOT NULL AND o.zvezd > v.bylo_zvezd AND o.zvezd >= ? "
                             "AND substr(COALESCE(v.pl_izmenen, o.data), 1, 10) BETWEEN ? AND ?",
                       (klinika_id, ZVEZD_HOROSHIJ, nachalo, konec), seychas)
    udaleny = _stroki(conn, "AND v.udalen_kogda IS NOT NULL AND substr(v.udalen_kogda, 1, 10) BETWEEN ? AND ?",
                      (klinika_id, nachalo, konec), seychas)
    return {"povysili": povysili, "udaleny": udaleny}


DNEJ_UDALENO_VNIMANIE = 7      # «Удалено с площадки за 7 дней»


def udaleno_za_nedelyu(conn: sqlite3.Connection, klinika_id: int, seychas) -> dict:
    """Строка «Удалено с площадки за 7 дней: N (плохих X, хороших Y)» в «Требует вашего внимания». Те же строки, что
    список /upravlyayushchij/izmeneniya?vid=udaleny&okno=7 (число = len); плохой / хороший - по разбору текста, как
    везде в кабинете (metki.vid_otzyva)."""
    konec = seychas.astimezone(obshchee.TZ).date()
    nachalo = konec - timedelta(days=DNEJ_UDALENO_VNIMANIE - 1)
    stroki = za_period(conn, klinika_id, nachalo.isoformat(), konec.isoformat(), seychas)["udaleny"]
    ids = [s["otzyv_id"] for s in stroki]
    puti = dict(conn.execute(f"SELECT otzyv_id, put FROM razbor WHERE otzyv_id IN ({', '.join('?' * len(ids))})",
                             ids).fetchall()) if ids else {}
    vidy = [metki.vid_otzyva(puti.get(i)) for i in ids]
    return {"n": len(stroki), "plohih": vidy.count("plohoj"), "horoshih": vidy.count("horoshij"),
            "nachalo": nachalo.isoformat(), "konec": konec.isoformat()}


def chislo_izmenenij(conn: sqlite3.Connection, otzyv_id: int) -> int:
    """Сколько правок отзыва после ответа клиники записано в истории."""
    return conn.execute("SELECT COUNT(*) FROM istoriya_otzyva WHERE otzyv_id = ? AND posle_otveta = 1",
                        (otzyv_id,)).fetchone()[0]
