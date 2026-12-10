"""«Отзыв удалён» по постоянному номеру отзыва площадки (только по полному
сбору; kabinet/udalennye.py).

Как узнаём удаление: номер был в базе, в новом ПОЛНОМ сборе (счётчик на странице = собрано) его нет - «Отзыв удалён»,
отзыв из базы не стирается. Сбор неполный - пометки нет. 2ГИС: отзыв, переехавший в «Неподтверждённые», - не удалён.
Правка текста при том же номере - не удаление, а «было -> стало».
"""
from __future__ import annotations

import csv
import sqlite3
from contextlib import closing

import pytest

from conftest import dobavit_zadachu
from kabinet import avtory, izmeneniya, obshchee, sbor_novyh, udalennye
from test_otvety_ploshchadki import SEJCHAS, baza_s_klinikami, chislo, zadacha  # noqa: F401  (фикстура набора)

POLYA_2GIS = ["город", "клиника", "файл", "автор", "звёзд", "дата", "изменён", "tekst", "id_2gis", "id_avtora",
              "podtverzhden", "data_sozdaniya", "data_pravki"]
POLYA_YANDEX = ["город", "клиника", "файл", "автор", "avtor_id", "звёзд", "дата", "изменён", "tekst", "id_отзыва",
                "дата_ответа"]


@pytest.fixture(autouse=True)
def vremya(monkeypatch):
    monkeypatch.setattr(obshchee, "seychas", lambda: SEJCHAS)


def stroka_2gis(nomer, **kw) -> dict:
    s = {"город": "Алматы", "клиника": "001 Клиника А", "файл": "001-2gis", "автор": "Иван", "звёзд": "4",
         "дата": "2026-11-10", "изменён": "0", "tekst": f"Отзыв номер {nomer}, всё хорошо", "id_2gis": nomer,
         "id_avtora": "", "podtverzhden": "да", "data_sozdaniya": "", "data_pravki": ""}
    s.update(kw)
    return s


def tablica(papka, stroki, polya=POLYA_2GIS, imya="2gis.csv"):
    put = papka / imya
    with open(put, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=polya, delimiter=";", extrasaction="ignore")
        w.writeheader()
        w.writerows(stroki)
    return put


def stroka_loga_2gis(schetchik, osn, nep=0, rated_false=0, fajl="001-2gis", klinika="001 Клиника А", s_nomerom=None) -> str:
    sob = osn + nep
    return (f"{fajl} {klinika}: счётчик {schetchik}, сервер total_count(rated=true) {schetchik}, rated=false {rated_false}, "
            f"в html total/totalForRequest {schetchik + rated_false}/{schetchik}; собрано {sob} (основной раздел {osn}, "
            f"неподтверждённых {nep}, раздел ? 0), с номером {sob if s_nomerom is None else s_nomerom}, с автором {sob}, "
            f"ответов 0, комментариев 0 {{}}, нераскрытых веток 0, сумма comments_count 0; сортировка ['trust']; "
            f"ответов сервера 1 (без тела 0, не json 0)")


def log(papka, *stroki, imya="log.txt"):
    put = papka / imya
    put.write_text("\n".join(["начало сбора"] + list(stroki)) + "\n", encoding="utf-8")
    return put


def udalen(baza, oid):
    with closing(sqlite3.connect(str(baza))) as conn:
        return conn.execute("SELECT udalen_kogda FROM otvety WHERE otzyv_id = ?", (oid,)).fetchone()[0]


def otzyv(baza, oid, pole):
    with closing(sqlite3.connect(str(baza))) as conn:
        return conn.execute(f"SELECT {pole} FROM otzyvy WHERE id = ?", (oid,)).fetchone()[0]   # pole - константа теста


def tri_otzyva(baza):
    """В базе три отзыва 2ГИС клиники А с номерами n1, n2, n3."""
    return [dobavit_zadachu(baza, data="2026-11-10", zvezd=4, tekst=f"Отзыв номер {n}, всё хорошо", staryj=0, novyj=1,
                            nomer_otzyva=n) for n in ("n1", "n2", "n3")]


# ---------- миграция и полнота сбора ----------

def test_01_kolonka_nomera_otzyva(baza_s_klinikami):
    with closing(sqlite3.connect(str(baza_s_klinikami))) as conn:
        assert "nomer_otzyva" in {r[1] for r in conn.execute("PRAGMA table_info(otzyvy)")}


def test_02_polnota_iz_loga_nastoyashchie_stroki():
    """Строки из настоящих логов сборщиков 02.12 (логи в репозиторий не входят)."""
    tekst = "\n".join([
        "OK 001-yandex 010 Test Lux Clinic: счётчик 46 (в данных 46), собрано 46, с номером отзыва 46, с номером автора 43, "
        "ответов 0; порядок по новизне: да; расхождений между порциями 0 []; -> 001-yandex-otzyvy.csv",
        "НЕ ПОЛНО 002-yandex 030 Test Lux: счётчик 20 (в данных 20), собрано 19, с номером отзыва 19, с номером автора 18, ответов 19",
        "004-2gis 006 Test Centre: счётчик 214, сервер total_count(rated=true) 214, rated=false 7, в html total/totalForRequest "
        "221/214; собрано 221 (основной раздел 214, неподтверждённых 7, раздел ? 0), с номером 221, с автором 221, ответов 51, "
        "комментариев 66 {'2ГИС': 7}, нераскрытых веток 0, сумма comments_count 66; сортировка ['trust']; ответов сервера 66 "
        "(без тела 0, не json 0)",
        "001-2gis 156 Test Smile: счётчик 1111, сервер total_count(rated=true) ?, rated=false ?, в html total/totalForRequest "
        "1145/1111; собрано 49 (основной раздел 49, неподтверждённых 0, раздел ? 0), с номером 49, с автором 49, ответов 10",
    ])
    p = udalennye.polnota_iz_loga(tekst)
    assert p["001-yandex"]["polnyj"] and p["001-yandex"]["sobrano"] == 46
    assert not p["002-yandex"]["polnyj"] and "≠" in p["002-yandex"]["prichina"]
    assert p["004-2gis"]["polnyj"] and (p["004-2gis"]["schetchik"], p["004-2gis"]["sobrano"]) == (214, 221)
    assert not p["001-2gis"]["polnyj"]


def test_03_2gis_nepodtverzhdennye_ne_sobrany_sbor_nepolnyj():
    p = udalennye.polnota_iz_loga(stroka_loga_2gis(3, 3, nep=0, rated_false=1))
    assert not p["001-2gis"]["polnyj"] and "неподтверждённых" in p["001-2gis"]["prichina"]


# ---------- удаление ----------

def test_04_nomer_propal_pri_polnom_sbore_pometka(baza_s_klinikami, tmp_path):
    a, b, c = tri_otzyva(baza_s_klinikami)
    t = tablica(tmp_path, [stroka_2gis("n1"), stroka_2gis("n2")])
    itog = udalennye.zagruzit(t, log(tmp_path, stroka_loga_2gis(2, 2)), "2ГИС", baza_s_klinikami)
    k = itog["kliniki"]["a"]
    assert k["polnyj"] and k["udaleno"] == 1 and k["net_v_sbore"] == 1
    assert udalen(baza_s_klinikami, c) and not udalen(baza_s_klinikami, a) and not udalen(baza_s_klinikami, b)
    z = zadacha(baza_s_klinikami, c)
    assert (z["status"], z["zakryl"]) == ("otvechena", "ploshchadka")                  # открытая без действий людей - закрыта
    assert chislo(baza_s_klinikami, "SELECT COUNT(*) FROM otzyvy WHERE id = ?", c) == 1   # отзыв из базы не стёрт
    udalennye.zagruzit(t, log(tmp_path, stroka_loga_2gis(2, 2), imya="l2.txt"), "2ГИС", baza_s_klinikami)
    # пометка + закрытие задачи (прежние status и opublikovano_kogda - две строки журнала); повтор не помечает снова
    assert chislo(baza_s_klinikami, "SELECT COUNT(*) FROM zhurnal WHERE otzyv_id = ?", c) == 3


def test_05_nepolnyj_sbor_net_pometki(baza_s_klinikami, tmp_path):
    a, b, c = tri_otzyva(baza_s_klinikami)
    t = tablica(tmp_path, [stroka_2gis("n1"), stroka_2gis("n2")])
    itog = udalennye.zagruzit(t, log(tmp_path, stroka_loga_2gis(3, 2)), "2ГИС", baza_s_klinikami)     # счётчик 3, собрано 2
    k = itog["kliniki"]["a"]
    assert not k["polnyj"] and k["udaleno"] == 0 and k["net_v_sbore"] == 1 and "≠" in k["prichina"]
    assert not udalen(baza_s_klinikami, c) and zadacha(baza_s_klinikami, c)["status"] == "otkryta"


def test_06_net_stroki_v_loge_ili_tablica_ne_sovpadaet_s_logom(baza_s_klinikami, tmp_path):
    a, b, c = tri_otzyva(baza_s_klinikami)
    t = tablica(tmp_path, [stroka_2gis("n1"), stroka_2gis("n2")])
    assert udalennye.zagruzit(t, log(tmp_path), "2ГИС", baza_s_klinikami)["kliniki"]["a"]["udaleno"] == 0   # строки нет
    # лог говорит «полный, собрано 3», а в таблице 2 отзыва - таблица не от этого сбора или обрезана: пометки нет
    itog = udalennye.zagruzit(t, log(tmp_path, stroka_loga_2gis(3, 3), imya="l3.txt"), "2ГИС", baza_s_klinikami)
    assert not itog["kliniki"]["a"]["polnyj"] and not udalen(baza_s_klinikami, c)


def test_07_pereezd_v_nepodtverzhdennye_ne_udalen(baza_s_klinikami, tmp_path):
    a, b, c = tri_otzyva(baza_s_klinikami)
    t = tablica(tmp_path, [stroka_2gis("n1"), stroka_2gis("n2"), stroka_2gis("n3", podtverzhden="нет")])
    itog = udalennye.zagruzit(t, log(tmp_path, stroka_loga_2gis(2, 2, nep=1, rated_false=1)), "2ГИС", baza_s_klinikami)
    k = itog["kliniki"]["a"]
    assert k["polnyj"] and k["udaleno"] == 0 and k["net_v_sbore"] == 0
    assert not udalen(baza_s_klinikami, c) and zadacha(baza_s_klinikami, c)["status"] == "otkryta"
    # отзыв из «Неподтверждённых» - пометка nepodtverzhden, остальные - без неё
    assert [otzyv(baza_s_klinikami, i, "nepodtverzhden") for i in (a, b, c)] == [0, 0, 1] and k["nepodtverzhdennyh"] == 1
    # вернулся в подтверждённые - пометка снимается
    t2 = tablica(tmp_path, [stroka_2gis("n1"), stroka_2gis("n2"), stroka_2gis("n3")], imya="2gis-2.csv")
    udalennye.zagruzit(t2, log(tmp_path, stroka_loga_2gis(3, 3), imya="l2.txt"), "2ГИС", baza_s_klinikami)
    assert otzyv(baza_s_klinikami, c, "nepodtverzhden") == 0


def test_08_pravka_teksta_tot_zhe_nomer_bylo_stalo_ne_udalenie(baza_s_klinikami, tmp_path):
    staryj_tekst = "Долго ждал приёма, администратор была груба"
    novyj_tekst = "Спасибо, всё исправили, теперь очень доволен лечением"
    oid = dobavit_zadachu(baza_s_klinikami, data="2026-11-10", zvezd=2, tekst=staryj_tekst, staryj=0, novyj=1,
                          nomer_otzyva="n7", status="otvechena", zakryl="администратор",
                          opublikovano_kogda="2026-11-11T10:00:00", zakryto="2026-11-11T10:00:00")
    t = tablica(tmp_path, [stroka_2gis("n7", звёзд="5", дата="2026-12-05", изменён="1", tekst=novyj_tekst,
                                       data_sozdaniya="2026-11-10", data_pravki="2026-12-05")])
    itog = udalennye.zagruzit(t, log(tmp_path, stroka_loga_2gis(1, 1)), "2ГИС", baza_s_klinikami)
    k = itog["kliniki"]["a"]
    assert k["udaleno"] == 0 and k["izmeneno"] == 1 and not udalen(baza_s_klinikami, oid)
    assert otzyv(baza_s_klinikami, oid, "tekst") == novyj_tekst and otzyv(baza_s_klinikami, oid, "zvezd") == 5
    with closing(sqlite3.connect(str(baza_s_klinikami))) as conn:
        conn.row_factory = sqlite3.Row
        r = conn.execute("SELECT v.bylo_tekst, v.bylo_zvezd, v.udalen_kogda, o.zvezd, o.tekst FROM otvety v "
                         "JOIN otzyvy o ON o.id = v.otzyv_id WHERE v.otzyv_id = ?", (oid,)).fetchone()
    assert (r["bylo_tekst"], r["bylo_zvezd"]) == (staryj_tekst, 2)
    assert [m["tekst"] for m in izmeneniya.metki_izmeneniya(r)] == ["Изменил отзыв · 2★ → 5★"]
    assert zadacha(baza_s_klinikami, oid)["status"] == "otkryta"                         # правка после ответа - снова открыта
    # повтор той же таблицы ничего не добавляет
    udalennye.zagruzit(t, log(tmp_path, stroka_loga_2gis(1, 1), imya="l2.txt"), "2ГИС", baza_s_klinikami)
    assert izmeneniya.chislo_izmenenij(sqlite3.connect(str(baza_s_klinikami)), oid) == 1


def test_09_ta_zhe_data_i_zvezdy_ne_pravka(baza_s_klinikami, tmp_path):
    """Текст в базе обезличен цепочкой - с текстом площадки дословно не совпадает; та же дата и звёзды - не правка."""
    oid = dobavit_zadachu(baza_s_klinikami, data="2026-11-10", zvezd=4, tekst="Врач [ИМЯ] всё сделал", staryj=0, novyj=1,
                          nomer_otzyva="n8")
    t = tablica(tmp_path, [stroka_2gis("n8", изменён="1", data_pravki="2026-11-10", tekst="Врач Айгуль всё сделал")])
    itog = udalennye.zagruzit(t, log(tmp_path, stroka_loga_2gis(1, 1)), "2ГИС", baza_s_klinikami)
    assert itog["kliniki"]["a"]["izmeneno"] == 0 and otzyv(baza_s_klinikami, oid, "tekst") == "Врач [ИМЯ] всё сделал"


def test_10_otzyv_vernulsya_pometka_snimaetsya(baza_s_klinikami, tmp_path):
    a, b, c = tri_otzyva(baza_s_klinikami)
    udalennye.zagruzit(tablica(tmp_path, [stroka_2gis("n1"), stroka_2gis("n2")]), log(tmp_path, stroka_loga_2gis(2, 2)),
                       "2ГИС", baza_s_klinikami)
    assert udalen(baza_s_klinikami, c)
    t = tablica(tmp_path, [stroka_2gis(n) for n in ("n1", "n2", "n3")], imya="t2.csv")
    itog = udalennye.zagruzit(t, log(tmp_path, stroka_loga_2gis(3, 3), imya="l2.txt"), "2ГИС", baza_s_klinikami)
    assert itog["kliniki"]["a"]["vernulos"] == 1 and udalen(baza_s_klinikami, c) is None
    assert chislo(baza_s_klinikami, "SELECT COUNT(*) FROM zhurnal WHERE otzyv_id = ? AND deystvie = ?", c,
                  udalennye.DEJSTVIE_VERNULSYA) == 1
    # ответа клиники под вернувшимся отзывом нет - задача снова открыта (запись в журнал)
    z = zadacha(baza_s_klinikami, c)
    assert (z["status"], z["zakryl"], z["zakryto"]) == ("otkryta", None, None)
    assert itog["kliniki"]["a"]["otkryto_vernulos"] == 1
    assert chislo(baza_s_klinikami, "SELECT COUNT(*) FROM zhurnal WHERE otzyv_id = ? AND deystvie = ?", c,
                  udalennye.DEJSTVIE_VERNULSYA_ZADACHA) == 1
    assert "задач открыто снова - ответа клиники нет 1" in " ".join(udalennye.stroki_itoga(itog))


def test_10b_vernulsya_s_otvetom_kliniki_ostayotsya_zakrytym(baza_s_klinikami, tmp_path):
    """Под вернувшимся отзывом есть ответ клиники (ответ площадки в базе) - задача остаётся закрытой."""
    a, b, c = tri_otzyva(baza_s_klinikami)
    udalennye.zagruzit(tablica(tmp_path, [stroka_2gis("n1"), stroka_2gis("n2")]), log(tmp_path, stroka_loga_2gis(2, 2)),
                       "2ГИС", baza_s_klinikami)
    with closing(sqlite3.connect(str(baza_s_klinikami))) as conn, conn:
        conn.execute("UPDATE otvety SET pl_tekst = 'Здравствуйте! Спасибо', pl_data = '2026-11-12' WHERE otzyv_id = ?", (c,))
    t = tablica(tmp_path, [stroka_2gis(n) for n in ("n1", "n2", "n3")], imya="t2.csv")
    itog = udalennye.zagruzit(t, log(tmp_path, stroka_loga_2gis(3, 3), imya="l2.txt"), "2ГИС", baza_s_klinikami)
    assert itog["kliniki"]["a"]["vernulos"] == 1 and itog["kliniki"]["a"]["otkryto_vernulos"] == 0
    assert udalen(baza_s_klinikami, c) is None and zadacha(baza_s_klinikami, c)["status"] == "otvechena"


def test_10v_vernulsya_yandex_s_otvetom_v_stroke_sbora(baza_s_klinikami, tmp_path):
    """Ответ клиники виден в строке сбора (Яндекс: дата_ответа) - задача остаётся закрытой."""
    oid = dobavit_zadachu(baza_s_klinikami, ploshchadka="Яндекс", data="2026-11-10", zvezd=4, tekst="Отзыв Я", staryj=0,
                          novyj=1, nomer_otzyva="y1", status="otvechena", zakryl="ploshchadka",
                          zakryto="2026-12-01T10:00:00+05:00")
    with closing(sqlite3.connect(str(baza_s_klinikami))) as conn, conn:
        conn.execute("UPDATE otvety SET udalen_kogda = '2026-12-01T10:00:00+05:00' WHERE otzyv_id = ?", (oid,))
    stroka = {"город": "Алматы", "клиника": "001 Клиника А", "файл": "001-yandex", "автор": "Иван", "avtor_id": "",
              "звёзд": "4", "дата": "2026-11-10", "изменён": "0", "tekst": "Отзыв Я", "id_отзыва": "y1",
              "дата_ответа": "2026-11-11"}
    lg = log(tmp_path, "OK 001-yandex 001 Клиника А: счётчик 1 (в данных 1), собрано 1, с номером отзыва 1, с автором 1")
    udalennye.zagruzit(tablica(tmp_path, [stroka], POLYA_YANDEX, "ya.csv"), lg, "Яндекс", baza_s_klinikami)
    assert udalen(baza_s_klinikami, oid) is None and zadacha(baza_s_klinikami, oid)["status"] == "otvechena"


# ---------- «удалён» ставится сразу по полному сбору; счётчик и списки - только помеченные СЕЙЧАС ----------

def test_v32_schetchik_tolko_pomechennye_seychas(baza_s_klinikami, tmp_path):
    a, b, c = tri_otzyva(baza_s_klinikami)
    udalennye.zagruzit(tablica(tmp_path, [stroka_2gis("n1")]), log(tmp_path, stroka_loga_2gis(1, 1)), "2ГИС",
                       baza_s_klinikami)
    nachalo, konec = "2026-11-01", "2026-12-31"
    with closing(sqlite3.connect(str(baza_s_klinikami))) as conn:
        conn.row_factory = sqlite3.Row
        assert {s["otzyv_id"] for s in izmeneniya.za_period(conn, 1, nachalo, konec, SEJCHAS)["udaleny"]} == {b, c}
    # b вернулся на площадку - из счётчика и списка уходит, c остаётся
    udalennye.zagruzit(tablica(tmp_path, [stroka_2gis("n1"), stroka_2gis("n2")], imya="t2.csv"),
                       log(tmp_path, stroka_loga_2gis(2, 2), imya="l2.txt"), "2ГИС", baza_s_klinikami)
    with closing(sqlite3.connect(str(baza_s_klinikami))) as conn:
        conn.row_factory = sqlite3.Row
        assert [s["otzyv_id"] for s in izmeneniya.za_period(conn, 1, nachalo, konec, SEJCHAS)["udaleny"]] == [c]


def test_11_otzyv_bez_nomera_ne_pomechaetsya_a_pohozhij_poluchaet_nomer(baza_s_klinikami, tmp_path):
    a, b, c = tri_otzyva(baza_s_klinikami)
    bez = dobavit_zadachu(baza_s_klinikami, data="2026-10-01", zvezd=1, tekst="Старый отзыв без номера", staryj=1, novyj=0)
    pohozhij = dobavit_zadachu(baza_s_klinikami, data="2026-11-05", zvezd=5, tekst="Лучшая клиника, спасибо доктору",
                               staryj=1, novyj=0)
    t = tablica(tmp_path, [stroka_2gis("n1"), stroka_2gis("n2"), stroka_2gis("n3"),
                           stroka_2gis("n9", звёзд="5", дата="2026-11-05", tekst="Лучшая клиника, спасибо доктору!",
                                       id_avtora="u9")])
    itog = udalennye.zagruzit(t, log(tmp_path, stroka_loga_2gis(4, 4)), "2ГИС", baza_s_klinikami)
    k = itog["kliniki"]["a"]
    assert k["polnyj"] and k["udaleno"] == 0 and k["nomerov_prostavleno"] == 1 and k["bez_nomera_v_baze"] == 1
    assert not udalen(baza_s_klinikami, bez) and otzyv(baza_s_klinikami, bez, "nomer_otzyva") is None
    assert (otzyv(baza_s_klinikami, pohozhij, "nomer_otzyva"), otzyv(baza_s_klinikami, pohozhij, "avtor_id")) == ("n9", "u9")


def test_12_nomer_po_date_sozdaniya_2gis(baza_s_klinikami, tmp_path):
    """2ГИС показывает дату правки; отзыв базы с датой создания получает номер по колонке data_sozdaniya."""
    oid = dobavit_zadachu(baza_s_klinikami, data="2026-10-01", zvezd=3, tekst="Нормально, но долго", staryj=1, novyj=0)
    t = tablica(tmp_path, [stroka_2gis("n5", звёзд="3", дата="2026-11-20", tekst="Нормально, но долго",
                                       data_sozdaniya="2026-10-01")])
    udalennye.zagruzit(t, log(tmp_path), "2ГИС", baza_s_klinikami)
    assert otzyv(baza_s_klinikami, oid, "nomer_otzyva") == "n5"


def test_13_yandex_po_id_otzyva(baza_s_klinikami, tmp_path):
    a = dobavit_zadachu(baza_s_klinikami, ploshchadka="Яндекс", data="2026-11-10", zvezd=5, tekst="Отлично", nomer_otzyva="y1")
    b = dobavit_zadachu(baza_s_klinikami, ploshchadka="Яндекс", data="2026-11-11", zvezd=1, tekst="Ужасно", nomer_otzyva="y2")
    dvagis = dobavit_zadachu(baza_s_klinikami, data="2026-11-11", zvezd=1, tekst="Ужасно", nomer_otzyva="g2")   # 2ГИС не трогаем
    t = tablica(tmp_path, [{"город": "Алматы", "клиника": "001 Клиника А", "файл": "001-yandex", "автор": "Иван",
                            "avtor_id": "u1", "звёзд": "5", "дата": "2026-11-10", "tekst": "Отлично", "id_отзыва": "y1"}],
                POLYA_YANDEX, "y.csv")
    l = log(tmp_path, "OK 001-yandex 001 Клиника А: счётчик 1 (в данных 1), собрано 1, с номером отзыва 1, с номером автора 1, "
                      "ответов 0; порядок по новизне: да")
    itog = udalennye.zagruzit(t, l, "Яндекс", baza_s_klinikami)
    assert itog["kliniki"]["a"]["udaleno"] == 1 and udalen(baza_s_klinikami, b) and not udalen(baza_s_klinikami, a)
    assert not udalen(baza_s_klinikami, dvagis)


def test_13b_pereputannaya_ploshchadka_otkaz_bez_izmenenij(baza_s_klinikami, tmp_path, capsys):
    """Таблица и лог Яндекса с --ploshchadka 2ГИС не помечают отзывы 2ГИС - отказ, база та же."""
    a, b, c = tri_otzyva(baza_s_klinikami)
    bez_nomera = dobavit_zadachu(baza_s_klinikami, data="2026-11-10", zvezd=5, tekst="Отлично")
    yt = tablica(tmp_path, [{"город": "Алматы", "клиника": "001 Клиника А", "файл": "001-yandex", "автор": "Иван",
                             "avtor_id": "u1", "звёзд": "5", "дата": "2026-11-10", "tekst": "Отлично", "id_отзыва": "y1"}],
                 POLYA_YANDEX, "y.csv")
    yl = log(tmp_path, "OK 001-yandex 001 Клиника А: счётчик 1 (в данных 1), собрано 1, с номером отзыва 1, с номером автора 1",
             imya="yl.txt")
    gt = tablica(tmp_path, [stroka_2gis("n1"), stroka_2gis("n2")])
    gl = log(tmp_path, stroka_loga_2gis(2, 2), imya="gl.txt")
    snimok = lambda: sqlite3.connect(str(baza_s_klinikami)).execute(          # noqa: E731
        "SELECT o.id, o.nomer_otzyva, o.avtor_id, v.udalen_kogda FROM otzyvy o JOIN otvety v ON v.otzyv_id = o.id "
        "ORDER BY o.id").fetchall()
    bylo = snimok()
    for t, l, pl in ((yt, yl, "2ГИС"), (gt, gl, "Яндекс"), (gt, yl, "2ГИС"), (yt, gl, "Яндекс")):
        with pytest.raises(udalennye.ChuzhayaPloshchadka):
            udalennye.zagruzit(t, l, pl, baza_s_klinikami)
    assert snimok() == bylo
    assert chislo(baza_s_klinikami, "SELECT COUNT(*) FROM zhurnal") == 0
    assert udalennye.main([str(yt), "--log", str(yl), "--ploshchadka", "2ГИС", "--baza", str(baza_s_klinikami)]) == 2
    assert "ОТКАЗ, база не менялась" in capsys.readouterr().out and snimok() == bylo
    assert not udalen(baza_s_klinikami, c) and otzyv(baza_s_klinikami, bez_nomera, "nomer_otzyva") is None


def test_14_komanda(baza_s_klinikami, tmp_path, capsys):
    a, b, c = tri_otzyva(baza_s_klinikami)
    t = tablica(tmp_path, [stroka_2gis("n1"), stroka_2gis("n2")])
    assert udalennye.main([str(t), "--log", str(log(tmp_path, stroka_loga_2gis(2, 2))), "--ploshchadka", "2ГИС",
                           "--baza", str(baza_s_klinikami)]) == 0
    out = capsys.readouterr().out
    assert "сбор полный" in out and "помечено «Отзыв удалён» 1" in out


# ---------- ежедневная загрузка: номер из новых колонок ----------

def test_15_sbor_novyh_peredaet_nomer_i_avtory_kladut_ego(baza_s_klinikami):
    s2 = sbor_novyh.v_format_cepochki({"дата": "2026-11-10", "звёзд": "4", "tekst": "Отзыв", "id_2gis": "g1",
                                        "id_avtora": "a1"}, {"nazvanie": "Клиника А", "gorod": "Алматы"}, "2ГИС")
    sy = sbor_novyh.v_format_cepochki({"дата": "2026-11-10", "id_отзыва": "y1", "avtor_id": "u1"},
                                       {"nazvanie": "Клиника А"}, "Яндекс")
    assert (s2["nomer_otzyva"], s2["avtor_id"], sy["nomer_otzyva"], sy["avtor_id"]) == ("g1", "a1", "y1", "u1")
    oid = dobavit_zadachu(baza_s_klinikami, data="2026-11-10", zvezd=4, tekst="Отзыв про лечение", avtor="Иван")
    zanyat = dobavit_zadachu(baza_s_klinikami, data="2026-11-12", zvezd=4, tekst="Другой", nomer_otzyva="g2")
    vtoroj = dobavit_zadachu(baza_s_klinikami, data="2026-11-12", zvezd=4, tekst="Другой отзыв, тоже про лечение")
    with closing(sqlite3.connect(str(baza_s_klinikami))) as conn, conn:
        avtory.dopolnit_iz_sbora(conn, 1, [
            dict(s2, tekst="Отзыв про лечение", автор="Иван"),
            {"дата": "2026-11-12", "звёзд": "4", "tekst": "Другой отзыв, тоже про лечение", "автор": "Пётр",
             "nomer_otzyva": "g2", "ploshchadka": "2ГИС"}])                     # номер g2 уже стоит у другого отзыва
    assert otzyv(baza_s_klinikami, oid, "nomer_otzyva") == "g1" and otzyv(baza_s_klinikami, oid, "avtor_id") == "a1"
    assert otzyv(baza_s_klinikami, vtoroj, "nomer_otzyva") is None and otzyv(baza_s_klinikami, zanyat, "nomer_otzyva") == "g2"
