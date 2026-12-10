"""6 случаев «пациент написал снова после ответа клиники»: было -> стало, повысил оценку, недоволен, правка без смысла
(«Ответ не нужен»), отзыв удалён с площадки; строки «Статистики за период».

Изменение ловится на ТОМ ЖЕ отзыве - версия с пометкой площадки «изменён»
сопоставляется с отзывом базы по клинике + площадке + номеру автора площадки (единственный кандидат), строка
обновляется, вторая строка и вторая задача не заводятся; НОВЫЙ отзыв того же автора - отдельный отзыв.
"""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing

import pytest

from conftest import dobavit_zadachu
from kabinet import importer, izmeneniya, kopiya, metki, obshchee, otvety_ploshchadki as op, svodka
from test_otvety_ploshchadki import (  # noqa: F401  (фикстуры и помощники того же набора)
    POLYA, SEJCHAS, TEKST, baza_s_klinikami, chislo, csv_fajl, klient_pl, vhod, zadacha, zagruzit_v, zapis)

STARYJ_TEKST = "Долго ждал приёма, администратор была груба"
NOVYJ_TEKST = "Спасибо, всё исправили, теперь очень доволен лечением"
POLYA_IZM = POLYA + ["изменён", "avtor_id"]


@pytest.fixture(autouse=True)
def vremya(monkeypatch):
    monkeypatch.setattr(obshchee, "seychas", lambda: SEJCHAS)


def avtor_zapis(**kw) -> dict:
    """Строка csv: Иван Петров изменил свой отзыв 05.12 (2ГИС: «5 декабря 2026, изменён»), ответ клиники стоит с 11.11."""
    s = zapis(автор="Иван Петров", avtor_id="u-ivan", дата="2026-12-05", звёзд="5", текст=NOVYJ_TEKST, дата_ответа="2026-11-11", изменён="1")
    s.update(kw)
    return s


def prezhnij(baza, **kw) -> int:
    """Отзыв Ивана Петрова 10.11, 2★, отвечен в кабинете 11.11."""
    polya = dict(avtor="Иван Петров", avtor_id="u-ivan", data="2026-11-10", zvezd=2, tekst=STARYJ_TEKST, staryj=0, novyj=1,
                 status="otvechena", zakryl="администратор", opublikovano_kogda="2026-11-11T10:00:00",
                 zakryto="2026-11-11T10:00:00")
    polya.update(kw)
    return dobavit_zadachu(baza, **polya)


def zagr(baza, papka, zapisi, imya="izm.csv", **kw):
    return op.zagruzit(csv_fajl(papka, zapisi, imya, POLYA_IZM), baza, **kw)


def pole(baza, otzyv_id, sql_pole, tablica="otvety") -> object:
    with closing(sqlite3.connect(str(baza))) as conn:
        return conn.execute(f"SELECT {sql_pole} FROM {tablica} WHERE otzyv_id = ?", (otzyv_id,)).fetchone()[0]   # константы теста


def otzyv(baza, otzyv_id) -> tuple:
    with closing(sqlite3.connect(str(baza))) as conn:
        return conn.execute("SELECT data, zvezd, tekst FROM otzyvy WHERE id = ?", (otzyv_id,)).fetchone()


# ---------- вид изменения ----------

def test_01_vid_izmeneniya():
    v = izmeneniya.vid_izmeneniya
    assert v(2, 5, "плохо", "хорошо") == izmeneniya.POVYSIL
    assert v(4, 5, "ок", "ок") == izmeneniya.POVYSIL                              # любое повышение
    assert v(4, 2, "ок", "ок") == izmeneniya.NEDOVOLEN                            # оценка упала до 3 и ниже
    assert v(2, 2, "Долго ждал приёма.", "Долго ждал приёма. Ещё и хамили, и деньги не вернули, буду жаловаться") == izmeneniya.NEDOVOLEN
    assert v(2, 2, "Долго ждал приёма, администратор была груба", "Долго ждал приема, администратор была груба.") == izmeneniya.PRAVKA
    # переписанный хороший отзыв - не «правка без смысла»; любое понижение (5 -> 4) - «недоволен»
    assert v(5, 5, "Всё хорошо", "Всё хорошо, спасибо большое за лечение и внимание к деталям") == izmeneniya.PEREPISAL
    assert v(5, 4, "Всё хорошо", "Всё хорошо") == izmeneniya.NEDOVOLEN
    assert v(5, 5, "Всё хорошо, спасибо", "Всё хорошо, спасибо!") == izmeneniya.PRAVKA
    assert v(None, 5, "а", "б") == "" and v(2, None, "а", "б") == ""              # прежнего состояния нет


def test_02_metki_cveta():
    """«Автор повысил оценку» (зелёная) - только когда стал 4-5★; понижение - «Автор понизил
    оценку» (красная); остальное - одна серая «Автор изменил отзыв»."""
    z = {"bylo_zvezd": 2, "bylo_tekst": "плохо", "zvezd": 5, "tekst": "хорошо", "udalen_kogda": None}
    m = izmeneniya.metki_izmeneniya(z)
    # «Изменил отзыв · 2★ → 5★» (было «Автор написал снова: лучше»): упала -
    # красная, выросла - зелёная, та же - серая, цифры видны всегда
    assert [(x["tekst"], x["cvet"]) for x in m] == [("Изменил отзыв · 2★ → 5★", "zelenyj")]
    assert m[0]["klass"] == metki.KLASS["zelenyj"] == "s1-zel"
    m = izmeneniya.metki_izmeneniya({**z, "bylo_zvezd": 3, "zvezd": 4})
    assert [(x["tekst"], x["cvet"]) for x in m] == [("Изменил отзыв · 3★ → 4★", "zelenyj")]
    m = izmeneniya.metki_izmeneniya({**z, "bylo_zvezd": 1, "zvezd": 3})                  # 1★ -> 3★: тоже «лучше»
    assert [(x["tekst"], x["cvet"]) for x in m] == [("Изменил отзыв · 1★ → 3★", "zelenyj")]
    m = izmeneniya.metki_izmeneniya({**z, "bylo_zvezd": 4, "zvezd": 2})
    assert [(x["tekst"], x["cvet"]) for x in m] == [("Изменил отзыв · 4★ → 2★", "krasnyj")]
    m = izmeneniya.metki_izmeneniya({**z, "bylo_zvezd": 5, "zvezd": 4, "tekst": "плохо"})
    assert [(x["tekst"], x["cvet"]) for x in m] == [("Изменил отзыв · 5★ → 4★", "krasnyj")]
    m = izmeneniya.metki_izmeneniya({**z, "bylo_zvezd": 5, "zvezd": 5, "bylo_tekst": "хорошо!", "udalen_kogda": "2026-12-09T10:00:00"})
    assert [(x["tekst"], x["cvet"]) for x in m] == [("Отзыв удалён", "krasnyj"), ("Изменил отзыв · 5★ → 5★", "seryj")]
    # «переписал» (звёзды те же) и «изменил» - одна метка
    m = izmeneniya.metki_izmeneniya({**z, "bylo_zvezd": 5, "zvezd": 5, "bylo_tekst": "Всё хорошо",
                                     "tekst": "Совсем другой длинный текст про лечение и врача"})
    assert [(x["tekst"], x["cvet"]) for x in m] == [("Изменил отзыв · 5★ → 5★", "seryj")]
    m = izmeneniya.metki_izmeneniya({**z, "bylo_zvezd": 2, "zvezd": 2, "bylo_tekst": "Долго ждал",
                                     "tekst": "Совсем другой длинный текст: хамили и не вернули деньги"})
    assert [(x["tekst"], x["cvet"]) for x in m] == [("Изменил отзыв · 2★ → 2★", "seryj")]
    assert izmeneniya.metki_izmeneniya({**z, "bylo_zvezd": None}) == []
    for star in ("Пациент", "Автор повысил оценку", "Автор написал снова", "Правка отзыва после ответа"):
        assert all(star not in x["tekst"] for x in izmeneniya.metki_izmeneniya(z))


# ---------- случай 1-2: тот же отзыв, «было -> стало» ----------

def test_03_izmenenie_obnovlyaet_tot_zhe_otzyv(baza_s_klinikami, tmp_path):
    staryj = prezhnij(baza_s_klinikami)
    drugoj = dobavit_zadachu(baza_s_klinikami, avtor="Другой Человек", data="2026-11-20", zvezd=1, tekst="Чужой", staryj=0, novyj=1)
    itog = zagr(baza_s_klinikami, tmp_path, [avtor_zapis()])
    assert chislo(baza_s_klinikami, "SELECT COUNT(*) FROM otzyvy") == 2                # второй строки нет
    assert chislo(baza_s_klinikami, "SELECT COUNT(*) FROM zadachi") == 2               # и второй задачи
    assert otzyv(baza_s_klinikami, staryj) == ("2026-11-10", 5, NOVYJ_TEKST)           # дата первой публикации остаётся
    assert (pole(baza_s_klinikami, staryj, "bylo_zvezd"), pole(baza_s_klinikami, staryj, "bylo_tekst"),
            pole(baza_s_klinikami, staryj, "bylo_data"), pole(baza_s_klinikami, staryj, "pl_izmenen")) == (
        2, STARYJ_TEKST, "2026-11-10", "2026-12-05")
    assert pole(baza_s_klinikami, drugoj, "bylo_zvezd") is None
    z = zadacha(baza_s_klinikami, staryj)
    assert (z["status"], z["zakryl"], z["srok_ot"]) == ("otkryta", None, "2026-12-05")     # переоткрыта, срок от правки
    assert chislo(baza_s_klinikami, "SELECT COUNT(*) FROM istoriya_otzyva WHERE otzyv_id = ?", staryj) == 1
    k = itog["kliniki"]["a"]
    assert (k["izmeneno"], k["izmeneno_posle_otveta"], k["pereotkryto"], k["ne_sopostavleno"]) == (1, 1, 1, 0)


def test_04_net_uverennogo_kandidata_ne_svyazyvaem(baza_s_klinikami, tmp_path):
    itog = zagr(baza_s_klinikami, tmp_path, [avtor_zapis()])                          # отзыва этого автора в базе нет
    assert itog["kliniki"]["a"]["ne_sopostavleno"] == 1 and chislo(baza_s_klinikami, "SELECT COUNT(*) FROM otzyvy") == 0
    a, b = prezhnij(baza_s_klinikami), prezhnij(baza_s_klinikami, data="2026-10-01", tekst="Другой отзыв того же имени")
    itog = zagr(baza_s_klinikami, tmp_path, [avtor_zapis()], "b.csv")                 # два кандидата - не угадываем
    assert itog["kliniki"]["a"]["izmeneno"] == 0 and pole(baza_s_klinikami, a, "bylo_zvezd") is None
    assert otzyv(baza_s_klinikami, a)[1] == otzyv(baza_s_klinikami, b)[1] == 2
    itog = zagr(baza_s_klinikami, tmp_path, [avtor_zapis(avtor_id="")], "c.csv")     # номер автора в сборе не указан
    assert itog["kliniki"]["a"]["izmeneno"] == 0
    # дата первой публикации (если таблица её даёт) выбирает одного из двух
    itog = zagr(baza_s_klinikami, tmp_path, [avtor_zapis(дата_первая="2026-10-01")], "d.csv")
    assert itog["kliniki"]["a"]["izmeneno"] == 0      # колонки нет в POLYA_IZM - не передана
    f = csv_fajl(tmp_path, [avtor_zapis(дата_первая="2026-10-01")], "e.csv", POLYA_IZM + ["дата_первая"])
    assert op.zagruzit(f, baza_s_klinikami)["kliniki"]["a"]["izmeneno"] == 1
    assert otzyv(baza_s_klinikami, b)[1] == 5 and otzyv(baza_s_klinikami, a)[1] == 2


def test_05_novyj_otzyv_togo_zhe_avtora_otdelnyj(baza_s_klinikami, tmp_path):
    """НОВЫЙ отзыв того же автора (без пометки «изменён») - отдельный отзыв, не «было -> стало»."""
    staryj = prezhnij(baza_s_klinikami)
    novyj = dobavit_zadachu(baza_s_klinikami, avtor="Иван Петров", data="2026-12-05", zvezd=5, tekst=NOVYJ_TEKST, staryj=0, novyj=1)
    zagr(baza_s_klinikami, tmp_path, [avtor_zapis(изменён="0")])
    assert pole(baza_s_klinikami, novyj, "bylo_zvezd") is None and pole(baza_s_klinikami, staryj, "bylo_zvezd") is None
    assert otzyv(baza_s_klinikami, staryj) == ("2026-11-10", 2, STARYJ_TEKST)
    assert zadacha(baza_s_klinikami, staryj)["status"] == "otvechena"


def test_05b_izmenenie_do_otveta_bez_pereotkrytiya(baza_s_klinikami, tmp_path):
    oid = prezhnij(baza_s_klinikami, status="otkryta", zakryl=None, opublikovano_kogda=None, zakryto=None)
    itog = zagr(baza_s_klinikami, tmp_path, [avtor_zapis(есть_ответ="0", дата_ответа="", ответ="")])
    assert otzyv(baza_s_klinikami, oid)[1:] == (5, NOVYJ_TEKST)                       # текст и звёзды - новые
    assert pole(baza_s_klinikami, oid, "bylo_zvezd") is None                          # «после ответа» - нет
    assert zadacha(baza_s_klinikami, oid)["status"] == "otkryta" and itog["kliniki"]["a"]["izmeneno"] == 1
    assert chislo(baza_s_klinikami, "SELECT COUNT(*) FROM istoriya_otzyva WHERE posle_otveta = 0") == 1


def test_06_povtornaya_zagruzka_ne_menyaet(baza_s_klinikami, tmp_path):
    oid = prezhnij(baza_s_klinikami)
    zagr(baza_s_klinikami, tmp_path, [avtor_zapis()])
    pervyj = (zadacha(baza_s_klinikami, oid), pole(baza_s_klinikami, oid, "bylo_data"), otzyv(baza_s_klinikami, oid))
    itog = zagr(baza_s_klinikami, tmp_path, [avtor_zapis()], "b.csv")
    assert (zadacha(baza_s_klinikami, oid), pole(baza_s_klinikami, oid, "bylo_data"), otzyv(baza_s_klinikami, oid)) == pervyj
    assert chislo(baza_s_klinikami, "SELECT COUNT(*) FROM istoriya_otzyva") == 1 and itog["kliniki"]["a"]["izmeneno"] == 0


def test_06b_novyj_srok_ot_daty_izmeneniya_i_import_ego_ne_sbivaet(baza_s_klinikami, tmp_path):
    """Проверка кода, M-2: переоткрытая задача не просрочена сразу; срок «недоволен» - как у нового плохого (+ полный за 3 дня)."""
    oid = prezhnij(baza_s_klinikami)
    zagr(baza_s_klinikami, tmp_path, [avtor_zapis(звёзд="1", текст=STARYJ_TEKST + ". Ещё и деньги не вернули, буду жаловаться")])
    z = zadacha(baza_s_klinikami, oid)
    assert (z["staryj"], z["srok"], z["srok_polnyj"]) == (0, "2026-12-06T23:59:59+05:00", "2026-12-12T23:59:59+05:00")
    with closing(sqlite3.connect(str(baza_s_klinikami))) as conn, conn:
        conn.row_factory = sqlite3.Row
        importer.peresschitat_otkrytye(conn, conn.execute("SELECT * FROM kliniki WHERE id = 1").fetchone())
    assert zadacha(baza_s_klinikami, oid)["srok"] == z["srok"]                         # не пересчитан от 10.11


def test_06c_davnyaya_pravka_bez_sroka(baza_s_klinikami, tmp_path):
    oid = prezhnij(baza_s_klinikami)
    zagr(baza_s_klinikami, tmp_path, [avtor_zapis(дата="2026-11-20")])                # правка 20.11, увидели 10.12
    z = zadacha(baza_s_klinikami, oid)
    assert (z["status"], z["staryj"], z["srok"]) == ("otkryta", 1, None)


def test_06d_polnyj_sbor_ne_schitaet_izmenennyj_udalennym(baza_s_klinikami, tmp_path):
    """Проверка кода, H-3: изменённая версия с новой датой - не повод пометить прежний отзыв «удалён»."""
    oid = prezhnij(baza_s_klinikami)
    sosed = dobavit_zadachu(baza_s_klinikami, data="2026-12-07", zvezd=4, tekst="Есть в сборе", staryj=0, novyj=1)
    itog = zagr(baza_s_klinikami, tmp_path, [avtor_zapis(), zapis(дата="2026-11-01", звёзд="4", текст="Есть в сборе раньше",
                                                                   есть_ответ="0", дата_ответа="", ответ="", изменён="0"),
                                              zapis(дата="2026-12-07", звёзд="4", текст="Есть в сборе", есть_ответ="0",
                                                    дата_ответа="", ответ="", изменён="0")], sbor_polnyj=True)
    assert pole(baza_s_klinikami, oid, "udalen_kogda") is None and "udaleno" not in itog["kliniki"]["a"]
    assert pole(baza_s_klinikami, sosed, "udalen_kogda") is None


# ---------- случай 3: повысил оценку ----------

def test_07_povysil_kartochka_i_spisok(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    novyj = prezhnij(baza)
    zagruzit_v(okruzhenie, [avtor_zapis()], POLYA_IZM)
    vhod(klient_pl, "администратор")
    t = klient_pl.get(f"/otzyv/{novyj}").text
    # в шапке карточки - «Автор изменил отзыв · было → стало» зелёной (оценка выросла)
    assert re.search(r'<a class="prio s1-zel metka-snova" [^>]*>Автор изменил отзыв · \d★ → \d★</a>', t) and 'id="izmenenie"' in t
    assert STARYJ_TEKST in t and NOVYJ_TEKST in t and "Достаточно короткого спасибо." in t
    assert "Закрыть без ответа" not in t                                          # кнопка - только для правки без смысла
    assert "Автор изменил отзыв (05.12.2026)" not in t       # общую строку заменяет метка вида изменения
    sp = klient_pl.get("/spisok").text
    # в списке - «Изменил отзыв · 2★ → 5★» зелёной (было «Автор написал снова: лучше»)
    assert f'href="/otzyv/{novyj}"' in sp and re.search(r's1-zel">Изменил отзыв · \d★ → \d★<', sp)


def test_08_statistika_povysili_otsenku_chislo_ravno_dline_spiska(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    novyj = prezhnij(baza)
    zagruzit_v(okruzhenie, [avtor_zapis()], POLYA_IZM)
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        d = svodka.za_period(conn, 1, "")
    assert [s["otzyv_id"] for s in d["izmeneniya"]["povysili"]] == [novyj] and d["izmeneniya"]["udaleny"] == []
    vhod(klient_pl, "управляющий")
    t = klient_pl.get("/upravlyayushchij").text
    assert re.search(r"Повысили оценку после ответа:\s*<a [^>]*href=\"/upravlyayushchij/izmeneniya\?[^\"]*vid=povysili[^\"]*\"[^>]*>1<", t)
    assert "Удалено с площадки: 0" in re.sub(r"<[^>]+>", "", t)          # одно число за период
    sp = klient_pl.get("/upravlyayushchij/izmeneniya?vid=povysili").text
    assert "Повысили оценку после ответа (1)" in sp and f'href="/otzyv/{novyj}"' in sp
    assert klient_pl.get("/upravlyayushchij/izmeneniya?vid=zzz").status_code == 404


def test_09_statistika_ne_schitaet_chuzhie_i_neizmenennye(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    dobavit_zadachu(baza, avtor="Иван Петров", data="2026-12-05", zvezd=5, tekst=NOVYJ_TEKST, staryj=0, novyj=1)
    zagruzit_v(okruzhenie, [avtor_zapis(изменён="0")], POLYA_IZM)                # новый отзыв, не изменение - не «повысил»
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        assert svodka.za_period(conn, 1, "")["izmeneniya"]["povysili"] == []


# ---------- случай 4: недоволен, повторное недовольство ----------

def test_10_nedovolen_krasnaya_metka(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    novyj = prezhnij(baza, put="плохой")
    zagruzit_v(okruzhenie, [avtor_zapis(звёзд="1", текст=STARYJ_TEKST + ". Ещё и хамили, обещали вернуть деньги и не вернули, буду жаловаться")],
               POLYA_IZM)
    assert zadacha(baza, novyj)["status"] == "otkryta"
    vhod(klient_pl, "администратор")
    t = klient_pl.get(f"/otzyv/{novyj}").text
    # в шапке карточки - «Автор изменил отзыв · 2★ → 1★» красной
    assert re.search(r'class="prio s1-hi metka-snova"[^>]*>Автор изменил отзыв · \d★ → \d★<', t) and "s1-zel metka-snova" not in t
    assert re.search(r's1-hi">Изменил отзыв · \d★ → 1★<', klient_pl.get("/spisok").text)
    # первое недовольство - копии управляющему нет
    assert "napisal_snova" not in (pole(baza, novyj, "kopiya_upr", "razbor") or "")


def test_11_povtornoe_nedovolstvo_kopiya_upravlyayushchemu(baza_s_klinikami, tmp_path):
    baza = baza_s_klinikami
    oid = prezhnij(baza, zvezd=3, tekst="Первый отзыв про очередь")
    zagr(baza, tmp_path, [avtor_zapis(дата="2026-11-20", звёзд="2", текст="Очередь опять, и врач нагрубил, это уже второй раз")])
    assert not kopiya.iz_kolonki(pole(baza, oid, "kopiya_upr", "razbor"))       # первое недовольство - копии нет
    with closing(sqlite3.connect(str(baza))) as conn, conn:                     # клиника ответила на правку в кабинете
        conn.execute("UPDATE zadachi SET status = 'otvechena', zakryl = 'администратор', opublikovano_kogda = "
                     "'2026-11-21T10:00:00', zakryto = '2026-11-21T10:00:00' WHERE otzyv_id = ?", (oid,))
    novyj_tekst = "Опять недоволен, хамят, деньги не возвращают, больше никогда не приду к вам"
    zagr(baza, tmp_path, [avtor_zapis(звёзд="1", текст=novyj_tekst)], "b.csv")
    kody = kopiya.iz_kolonki(pole(baza, oid, "kopiya_upr", "razbor"))
    assert izmeneniya.KOD_PRICHINY in kody and zadacha(baza, oid)["status"] == "otkryta"
    assert izmeneniya.chislo_izmenenij(sqlite3.connect(str(baza)), oid) == 2
    zagr(baza, tmp_path, [avtor_zapis(звёзд="1", текст=novyj_tekst)], "c.csv")
    assert kopiya.iz_kolonki(pole(baza, oid, "kopiya_upr", "razbor")).count(izmeneniya.KOD_PRICHINY) == 1     # без дублей
    assert metki.PRICHINY[izmeneniya.KOD_PRICHINY] == "napisal_snova" and kopiya.na_razbore(kody)


# ---------- случай 5: правка без смысла, «Ответ не нужен» ----------

def test_12_pravka_bez_smysla_otkryta_i_knopka_zakryvaet(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    novyj = prezhnij(baza)
    zagruzit_v(okruzhenie, [avtor_zapis(звёзд="2", текст=STARYJ_TEKST + ". Спасибо")], POLYA_IZM)
    assert zadacha(baza, novyj)["status"] == "otkryta"                              # задача всё равно открывается
    vhod(klient_pl, "администратор")
    t = klient_pl.get(f"/otzyv/{novyj}").text
    assert "Автор изменил отзыв · " in t and "Закрыть без ответа" in t          # слова метки карточки
    r = klient_pl.post(f"/otzyv/{novyj}/otvet-ne-nuzhen")
    assert r.status_code == 303
    z = zadacha(baza, novyj)
    # закрытие «Ответ не нужен» - не ответ администратора
    assert (z["status"], z["zakryl"]) == ("otvechena", "ответ не нужен") and z["zakryto"] and z["opublikovano_kogda"] is None
    zh = sqlite3.connect(str(baza)).execute("SELECT rol, deystvie, pole, bylo, stalo FROM zhurnal WHERE otzyv_id = ? "
                                            "AND rol <> 'система'", (novyj,)).fetchall()
    assert zh == [("administrator", "otvet_ne_nuzhen", "status", "otkryta", "otvechena"),
                  ("administrator", "otvet_ne_nuzhen", "prichina", None, "Закрыто без ответа: автор поправил опечатку")]
    klient_pl.post(f"/otzyv/{novyj}/otvet-ne-nuzhen")                                # повторное нажатие ничего не меняет
    assert chislo(baza, "SELECT COUNT(*) FROM zhurnal WHERE otzyv_id = ? AND rol <> 'система'", novyj) == 2
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        assert svodka.rabota_za_nedelyu(conn, 1)["otvecheno"] == 0              # в работу за неделю не идёт
    vhod(klient_pl, "управляющий")      # отдельной страницы «Отвеченные» нет: «Все отзывы» (часть «Закрыто без ответа») и карточка
    t = klient_pl.get("/upravlyayushchij/vse?period=vse").text
    assert f'href="/otzyv/{novyj}"' in t[t.index('id="chast-zakryto-bez-otveta"'):]
    assert "Закрыто без ответа: автор поправил опечатку" in klient_pl.get(f"/otzyv/{novyj}").text
    vhod(klient_pl, "администратор")
    # повторная загрузка той же правки задачу не открывает: «Ответ не нужен» позже правки
    zagruzit_v(okruzhenie, [avtor_zapis(звёзд="2", текст=STARYJ_TEKST + ". Спасибо")], POLYA_IZM)
    assert zadacha(baza, novyj)["status"] == "otvechena"


def test_12b_otvet_ne_nuzhen_ne_zakryvaet_nedovolen(klient_pl, okruzhenie):
    """Проверка кода, M-4: «недоволен» и «повысил» кнопкой (старая вкладка, прямой POST) не закрываются."""
    baza = okruzhenie["baza"]
    oid = prezhnij(baza, zvezd=5, tekst="Всё хорошо")
    zagruzit_v(okruzhenie, [avtor_zapis(звёзд="4", текст="Всё хорошо")], POLYA_IZM)        # 5 -> 4: понижение
    vhod(klient_pl, "администратор")
    t = klient_pl.get(f"/otzyv/{oid}").text
    assert "Автор изменил отзыв · 5★ → 4★" in t and "s1-hi metka-snova" in t and "Закрыть без ответа" not in t
    klient_pl.post(f"/otzyv/{oid}/otvet-ne-nuzhen")
    assert zadacha(baza, oid)["status"] == "otkryta"


def test_13_otvet_ne_nuzhen_bez_izmeneniya_i_chuzhoj_roli_ne_rabotaet(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    obychnyj = dobavit_zadachu(baza, data="2026-12-05", zvezd=2, tekst="Обычный открытый отзыв", staryj=0, novyj=1)
    vhod(klient_pl, "администратор")
    klient_pl.post(f"/otzyv/{obychnyj}/otvet-ne-nuzhen")
    assert zadacha(baza, obychnyj)["status"] == "otkryta"                           # нет изменения отзыва - кнопка не закрывает
    klient_pl.get("/vyhod")
    vhod(klient_pl, "управляющий")
    assert klient_pl.post(f"/otzyv/{obychnyj}/otvet-ne-nuzhen").status_code in (303, 403, 404)   # управляющий закрывает только свою задачу
    assert zadacha(baza, obychnyj)["status"] == "otkryta"


# ---------- случай 6: отзыв удалён с площадки ----------

def sbor_bez_udalennogo(baza_s_klinikami, tmp_path, **kw):
    """Две записи сбора (даты 11-10 и 11-30); в базе ещё отзыв от 11-20, которого в сборе нет."""
    a = dobavit_zadachu(baza_s_klinikami, data="2026-11-10", zvezd=2, tekst=TEKST, staryj=0, novyj=1)
    b = dobavit_zadachu(baza_s_klinikami, data="2026-11-30", zvezd=3, tekst="Тоже есть в сборе, ничего особенного", staryj=0, novyj=1)
    udalennyj = dobavit_zadachu(baza_s_klinikami, data="2026-11-20", zvezd=1, tekst="Этот отзыв потом удалили", staryj=0, novyj=1, **kw)
    f = csv_fajl(tmp_path, [zapis(дата="2026-11-10", есть_ответ="0", дата_ответа="", ответ=""),
                            zapis(дата="2026-11-30", звёзд="3", текст="Тоже есть в сборе, ничего особенного", есть_ответ="0",
                                  дата_ответа="", ответ="")])
    return f, a, b, udalennyj


def test_14_bez_flaga_polnogo_sbora_udalennye_tolko_schitayutsya(baza_s_klinikami, tmp_path):
    f, a, b, ud = sbor_bez_udalennogo(baza_s_klinikami, tmp_path)
    itog = op.zagruzit(f, baza_s_klinikami)
    assert itog["kliniki"]["a"]["udaleno_vozmozhno"] == 1
    assert pole(baza_s_klinikami, ud, "udalen_kogda") is None and zadacha(baza_s_klinikami, ud)["status"] == "otkryta"


def test_15_po_klyuchu_dazhe_pri_polnom_sbore_ne_pomechaet(baza_s_klinikami, tmp_path):
    """Удалённые ищутся по номеру отзыва площадки (kabinet/udalennye.py), не по ключу дата + звёзды."""
    f, a, b, ud = sbor_bez_udalennogo(baza_s_klinikami, tmp_path)
    itog = op.zagruzit(f, baza_s_klinikami, sbor_polnyj=True)
    assert itog["kliniki"]["a"]["udaleno_vozmozhno"] == 1
    assert pole(baza_s_klinikami, ud, "udalen_kogda") is None and zadacha(baza_s_klinikami, ud)["status"] == "otkryta"
    assert chislo(baza_s_klinikami, "SELECT COUNT(*) FROM zhurnal WHERE otzyv_id = ?", ud) == 0


def _udalit_po_nomeru(baza, papka, zhivye_nomera):
    """Полный сбор 2ГИС клиники А (kabinet/udalennye.py), в котором есть только zhivye_nomera."""
    from kabinet import udalennye
    from test_udalennye import log, stroka_2gis, stroka_loga_2gis, tablica
    t = tablica(papka, [stroka_2gis(n) for n in zhivye_nomera], imya="udal.csv")
    return udalennye.zagruzit(t, log(papka, stroka_loga_2gis(len(zhivye_nomera), len(zhivye_nomera)), imya="udal.txt"),
                              "2ГИС", baza)


def test_16_udalennyj_s_dejstviyami_lyudej_tozhe_zakryvaetsya(baza_s_klinikami, tmp_path):
    """Отзыва нет в полном сборе - «Отзыв удалён», задача закрывается и тогда, когда по
    ней работали люди (было: оставалась открытой)."""
    zhivoj = dobavit_zadachu(baza_s_klinikami, data="2026-11-10", zvezd=2, tekst=TEKST, staryj=0, novyj=1, nomer_otzyva="n1")
    ud = dobavit_zadachu(baza_s_klinikami, data="2026-11-20", zvezd=1, tekst="Этот отзыв потом удалили", staryj=0, novyj=1,
                         nomer_otzyva="n2", peredal="администратор")
    _udalit_po_nomeru(baza_s_klinikami, tmp_path, ["n1"])
    assert pole(baza_s_klinikami, ud, "udalen_kogda") and zadacha(baza_s_klinikami, ud)["status"] == "otvechena"
    assert pole(baza_s_klinikami, zhivoj, "udalen_kogda") is None


def test_17_udalennyj_otzyv_metka_statistika_i_ne_v_ocheredi(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    ud = dobavit_zadachu(baza, data="2026-11-20", zvezd=1, tekst="Этот отзыв потом удалили", staryj=0, novyj=1,
                         nomer_otzyva="n2")
    zhivoj = dobavit_zadachu(baza, data="2026-11-25", zvezd=4, tekst="Живой отзыв остаётся", staryj=0, novyj=1,
                             nomer_otzyva="n1")
    _udalit_po_nomeru(baza, okruzhenie["papka"], ["n1", "n3"])
    vhod(klient_pl, "администратор")
    assert "Отзыв удалён с площадки" in klient_pl.get(f"/otzyv/{ud}").text
    vse = klient_pl.get("/otzyvy?period=vse").text
    i = vse.index("Отвеченные")
    assert f'href="/otzyv/{ud}"' in vse[i:] and "Отзыв удалён" in vse                  # закрыта - в «Отвеченных» с меткой
    assert f'href="/otzyv/{zhivoj}"' in klient_pl.get("/spisok/vse").text and f'href="/otzyv/{ud}"' not in klient_pl.get("/spisok/vse").text
    klient_pl.get("/vyhod")
    vhod(klient_pl, "управляющий")
    sp = klient_pl.get("/upravlyayushchij/izmeneniya?vid=udaleny").text
    assert "Отзывов удалено с площадки (1)" in sp and f'href="/otzyv/{ud}"' in sp
    t = re.sub(r"<[^>]+>", " ", klient_pl.get("/upravlyayushchij").text)
    assert re.search(r"Удалено с площадки:\s*1", t)


def test_18_komanda_s_flagom(baza_s_klinikami, tmp_path, capsys):
    f, a, b, ud = sbor_bez_udalennogo(baza_s_klinikami, tmp_path)
    assert op.main(["zagruzit", str(f), "--baza", str(baza_s_klinikami), "--sbor-polnyj"]) == 0
    out = capsys.readouterr().out
    assert "в сборе по ключу нет 1 (удалёнными не помечаются - только по номеру отзыва)" in out
    assert pole(baza_s_klinikami, ud, "udalen_kogda") is None


def test_19_migraciya_kolonok(baza_s_klinikami):
    with closing(sqlite3.connect(str(baza_s_klinikami))) as conn:
        assert {"bylo_tekst", "bylo_zvezd", "bylo_data", "bylo_otzyv_id", "udalen_kogda"} <= {
            r[1] for r in conn.execute("PRAGMA table_info(otvety)")}


def test_20_zamena_ne_razobrannogo_ne_teryaet_kopiyu_napisal_snova(baza_s_klinikami):
    """Проверка кода, L-5: разобранная позже запись цепочки не стирает причину копии «написал снова, недоволен»."""
    oid = prezhnij(baza_s_klinikami, ne_razobran=1, kopiya_upr=json.dumps(["napisal_snova"]))
    with closing(sqlite3.connect(str(baza_s_klinikami))) as conn, conn:
        conn.row_factory = sqlite3.Row
        klinika = conn.execute("SELECT * FROM kliniki WHERE id = 1").fetchone()
        importer._obnovit_ne_razobrannyj(conn, oid, klinika, {"data": "2026-11-10", "zvezd": 2, "tekst": STARYJ_TEKST,
                                                              "put": "плохой", "pometki": []}, {}, "")
    assert izmeneniya.KOD_PRICHINY in kopiya.iz_kolonki(pole(baza_s_klinikami, oid, "kopiya_upr", "razbor"))
