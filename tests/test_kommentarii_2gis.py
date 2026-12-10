"""Комментарии 2ГИС попадают в сбор (строка
«Переписка» таблицы правил площадок: автор дописал комментарий после ответа клиники -> задача снова, метка «Автор
дописал комментарий»). kabinet/kommentarii.py."""
from __future__ import annotations

import csv
import sqlite3
from contextlib import closing

from conftest import dobavit_zadachu
from kabinet import kommentarii as km
from test_otvety_ploshchadki import SEJCHAS, klient_pl, vhod  # noqa: F401

POLYA = ["город", "клиника", "id_2gis_otzyva", "id_kommentariya", "otzyv_avtor", "otzyv_data", "avtor", "id_avtora", "kto",
         "data", "data_pravki", "oficialnyj", "skryt", "istochnik", "tekst", "файл"]


def kom(nomer_otzyva, nomer, kto, data, tekst, **kw) -> dict:
    s = {"город": "Алматы", "клиника": "001 Клиника А", "id_2gis_otzyva": nomer_otzyva, "id_kommentariya": nomer,
         "otzyv_avtor": "Иван", "otzyv_data": "2026-12-01", "avtor": "Клиника А" if kto == "клиника" else "Иван",
         "id_avtora": "", "kto": kto, "data": data, "data_pravki": "", "oficialnyj": "1" if kto == "клиника" else "0",
         "skryt": "0", "istochnik": "comments", "tekst": tekst, "файл": "001-2gis"}
    s.update(kw)
    return s


def fajl(papka, stroki, imya="k.csv"):
    put = papka / imya
    with open(put, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=POLYA, delimiter=";")
        w.writeheader()
        w.writerows(stroki)
    return put


def stroka(baza, sql, *p):
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute(sql, p).fetchone()


def otvechennyj(baza, nomer, data="2026-12-01", **kw) -> int:
    polya = {"status": "otvechena", "zakryl": "ploshchadka", "opublikovano_kogda": "2026-12-02", "zakryto": "2026-12-02"}
    polya.update(kw)
    polya.setdefault("staryj", 0)
    return dobavit_zadachu(baza, data=data, zvezd=2, tekst=f"Отзыв {nomer}", novyj=1, nomer_otzyva=nomer, **polya)


def test_avtor_dopisal_pravilo():
    k = lambda kto, data, n: {"kto": kto, "data": data, "nomer": str(n), "skryt": 0}
    assert km.avtor_dopisal([k("клиника", "2026-12-02", 10), k("автор отзыва", "2026-12-05", 20)]) == "2026-12-05"
    assert km.avtor_dopisal([k("автор отзыва", "2026-12-01", 5), k("клиника", "2026-12-02", 10)]) == ""   # до ответа
    assert km.avtor_dopisal([k("автор отзыва", "2026-12-05", 20)]) == ""                 # ответа клиники нет
    assert km.avtor_dopisal([k("автор отзыва", "2026-12-05", 20)], pl_data="2026-12-02") == "2026-12-05"
    # тот же день: порядок - по номеру комментария
    assert km.avtor_dopisal([k("клиника", "2026-12-02", 10), k("автор отзыва", "2026-12-02", 11)]) == "2026-12-02"
    # клиника ответила снова - уже не «дописал»; ответ из кабинета позже комментария - тоже
    assert km.avtor_dopisal([k("клиника", "2026-12-02", 10), k("автор отзыва", "2026-12-05", 20),
                             k("клиника", "2026-12-06", 30)]) == ""
    assert km.avtor_dopisal([k("клиника", "2026-12-02", 10), k("автор отзыва", "2026-12-05", 20)],
                            nash="2026-12-07T10:00:00+05:00") == ""


def test_zagruzka_bez_dublej_i_bez_otzyva(okruzhenie, klient_pl):
    baza = okruzhenie["baza"]
    oid = otvechennyj(baza, "111")
    f = fajl(okruzhenie["papka"], [kom("111", "1", "клиника", "2026-12-02", "Здравствуйте, разберёмся"),
                                   kom("999", "2", "автор отзыва", "2026-12-03", "Чужой отзыв")])
    itog = km.zagruzit(f, baza)
    s = itog["kliniki"]["a"]
    assert (s["strok"], s["zagruzheno"], s["bez_otzyva"]) == (2, 1, 1)
    itog2 = km.zagruzit(f, baza)                                             # повторно - ничего не дублируется
    assert (itog2["kliniki"]["a"]["zagruzheno"], itog2["kliniki"]["a"]["uzhe_byli"]) == (0, 1)
    assert stroka(baza, "SELECT COUNT(*) FROM kommentarii WHERE otzyv_id = ?", oid)[0] == 1
    assert km.zagruzit(f, baza, kody={"b"})["kliniki"] == {}                 # фильтр клиник


def test_avtor_dopisal_posle_otveta_zadacha_snova(okruzhenie, klient_pl):
    baza = okruzhenie["baza"]
    oid = otvechennyj(baza, "222")
    tihij = otvechennyj(baza, "333")
    f = fajl(okruzhenie["papka"], [
        kom("222", "10", "клиника", "2026-12-02", "Здравствуйте! Напишите нам, разберёмся"),
        kom("222", "20", "автор отзыва", "2026-12-05", "Написал вам, никто не ответил"),
        kom("333", "30", "автор отзыва", "2026-12-01", "Жду ответа"),
        kom("333", "40", "клиника", "2026-12-02", "Ответили вам в личные")])
    itog = km.zagruzit(f, baza)
    assert itog["pereotkryty"] == [("a", oid, "2026-12-05")] and itog["kliniki"]["a"]["pereotkryto"] == 1
    z = stroka(baza, "SELECT status, avtor_dopisal FROM zadachi WHERE otzyv_id = ?", oid)
    assert (z["status"], z["avtor_dopisal"]) == ("otkryta", "2026-12-05")
    assert stroka(baza, "SELECT COUNT(*) FROM zhurnal WHERE otzyv_id = ? AND deystvie = ?", oid, km.DEJSTVIE)[0] == 1
    assert stroka(baza, "SELECT status, avtor_dopisal FROM zadachi WHERE otzyv_id = ?", tihij)[0] == "otvechena"
    km.zagruzit(f, baza)                                                     # повторная загрузка - журнал не растёт
    assert stroka(baza, "SELECT COUNT(*) FROM zhurnal WHERE otzyv_id = ? AND deystvie = ?", oid, km.DEJSTVIE)[0] == 1
    vhod(klient_pl, "администратор")
    t = klient_pl.get("/spisok").text
    assert "Автор дописал комментарий" in t  # «Автор дописал комментарий» (было «Автор написал снова»)
    karta = klient_pl.get(f"/otzyv/{oid}").text
    assert "Автор дописал комментарий (05.12.2026)" in karta and "Комментарии под отзывом на 2ГИС (2)" in karta
    assert "Написал вам, никто не ответил" in karta and "Автор отзыва (Иван)" in karta and "официальный ответ" in karta
    for tehn in ("kto", "id_kommentariya", "автор отзыва ·"):
        assert tehn not in karta
    # «Опубликовал» в кабинете - метки больше нет
    klient_pl.post(f"/otzyv/{oid}/opublikoval", data={"status_bylo": "otkryta"})
    assert "Автор дописал комментарий" not in klient_pl.get(f"/otzyv/{oid}").text


def test_staraya_perepiska_tolko_hranitsya(okruzhenie, klient_pl):
    # до подключения клиники (2026-11-25) - задача не открывается, ветка хранится и видна
    baza = okruzhenie["baza"]
    oid = otvechennyj(baza, "444", data="2025-03-01", staryj=1, opublikovano_kogda=None, zakryto="2025-03-02")
    f = fajl(okruzhenie["papka"], [kom("444", "1", "клиника", "2025-03-02", "Ответ"),
                                   kom("444", "2", "автор отзыва", "2025-03-05", "Дописал")])
    itog = km.zagruzit(f, baza)
    assert itog["pereotkryty"] == [] and itog["kliniki"]["a"]["staraya"] == 1
    assert stroka(baza, "SELECT avtor_dopisal FROM zadachi WHERE otzyv_id = ?", oid)[0] is None
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0] == "otvechena"
    vhod(klient_pl, "управляющий")
    karta = klient_pl.get(f"/otzyv/{oid}").text
    assert "Комментарии под отзывом на 2ГИС (2)" in karta and "Автор дописал комментарий (" not in karta


# ---------- 2ГИС: комментарий клиники под опубликованным коротким ответом засчитывается
# как опубликованный полный ответ (сверка второго этапа - при загрузке комментариев) ----------

def _nazad(dnej: int) -> str:
    from datetime import timedelta
    return (SEJCHAS - timedelta(days=dnej)).isoformat(timespec="seconds")


def vtoroj_etap(baza, nomer, opublikovan_dnej=5, **kw) -> int:
    """Короткий опубликован 12 дней назад, «Опубликовал» полный - opublikovan_dnej дней назад."""
    polya = {"status": "otvechena", "zakryl": "администратор", "korotkij_opublikovan_kogda": _nazad(12),
             "opublikovano_kogda": _nazad(opublikovan_dnej), "zakryto": _nazad(opublikovan_dnej),
             "otpravlen_korotkij": "Здравствуйте, разбираемся", "pl_tekst": "Здравствуйте, разбираемся",
             "pl_data": "2026-11-28", "korotkij": "Здравствуйте, разбираемся", "srok": "2026-12-11T23:59:00+05:00",
             "srok_polnyj": "2026-12-13T23:59:00+05:00"}
    polya.update(kw)
    return otvechennyj(baza, nomer, data="2026-11-27", **polya)


def test_v2a_2gis_kommentarij_kliniki_posle_korotkogo_zaschitan(okruzhenie, klient_pl):
    baza = okruzhenie["baza"]
    oid = vtoroj_etap(baza, "501")
    f = fajl(okruzhenie["papka"], [kom("501", "10", "клиника", "2026-11-28", "Здравствуйте, разбираемся"),
                                   kom("501", "20", "клиника", "2026-12-06", "Полный ответ: разобрались, врач…",
                                       oficialnyj="0")])
    itog = km.zagruzit(f, baza)
    z = stroka(baza, "SELECT status, zakryl, net_na_ploshchadke FROM zadachi WHERE otzyv_id = ?", oid)
    assert (z["status"], z["zakryl"], z["net_na_ploshchadke"]) == ("otvechena", "администратор", None)
    assert itog["kliniki"]["a"]["net_polnogo"] == 0
    assert stroka(baza, "SELECT COUNT(*) FROM zhurnal WHERE otzyv_id = ? AND deystvie = "
                        "'net_polnogo_otveta_na_ploshchadke'", oid)[0] == 0
    vhod(klient_pl, "администратор")
    assert "На площадке ответа нет" not in klient_pl.get(f"/otzyv/{oid}").text


def test_v2a_2gis_tot_zhe_den_po_nomeru(okruzhenie, klient_pl):
    # официальный ответ + второй комментарий клиники в тот же день - порядок по номеру комментария
    baza = okruzhenie["baza"]
    oid = vtoroj_etap(baza, "502")
    f = fajl(okruzhenie["papka"], [kom("502", "10", "клиника", "2026-11-28", "Здравствуйте, разбираемся"),
                                   kom("502", "11", "клиника", "2026-11-28", "Дополнение", oficialnyj="0")])
    km.zagruzit(f, baza)
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0] == "otvechena"


def test_v2a_2gis_kommentarij_kliniki_ranshe_korotkogo_ne_zaschitan(okruzhenie, klient_pl):
    baza = okruzhenie["baza"]
    oid = vtoroj_etap(baza, "503")
    f = fajl(okruzhenie["papka"], [kom("503", "5", "клиника", "2026-11-25", "Старый комментарий клиники", oficialnyj="0"),
                                   kom("503", "10", "клиника", "2026-11-28", "Здравствуйте, разбираемся")])
    itog = km.zagruzit(f, baza)
    z = stroka(baza, "SELECT status, zakryl, net_na_ploshchadke FROM zadachi WHERE otzyv_id = ?", oid)
    assert (z["status"], z["zakryl"], z["net_na_ploshchadke"]) == ("korotkij_opublikovan", None, "2026-12-10")
    assert itog["kliniki"]["a"]["net_polnogo"] == 1
    assert stroka(baza, "SELECT COUNT(*) FROM zhurnal WHERE otzyv_id = ? AND deystvie = "
                        "'net_polnogo_otveta_na_ploshchadke'", oid)[0] == 1
    # без официального ответа в сборе: «позже» - не раньше дня короткого ответа на площадке (pl_data 28.11)
    rano = vtoroj_etap(baza, "504")
    km.zagruzit(fajl(okruzhenie["papka"], [kom("504", "5", "клиника", "2026-11-27", "Раньше короткого", oficialnyj="0")],
                     "k2.csv"), baza)
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", rano)[0] == "korotkij_opublikovan"
    pozzhe = vtoroj_etap(baza, "505")
    km.zagruzit(fajl(okruzhenie["papka"], [kom("505", "6", "клиника", "2026-11-30", "Полный", oficialnyj="0")],
                     "k3.csv"), baza)
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", pozzhe)[0] == "otvechena"


def test_v2a_2gis_rano_i_skrytyj_i_zagruzka_otvetov(okruzhenie, klient_pl):
    baza = okruzhenie["baza"]
    # «Опубликовал» полный нажат 1 день назад - ещё рано (5 дней на 2ГИС)
    rano = vtoroj_etap(baza, "506", opublikovan_dnej=1)
    # комментарий клиники позже короткого, но скрыт площадкой - не засчитан
    skryt = vtoroj_etap(baza, "507")
    km.zagruzit(fajl(okruzhenie["papka"], [kom("506", "10", "клиника", "2026-11-28", "Здравствуйте, разбираемся"),
                                           kom("507", "12", "клиника", "2026-11-28", "Здравствуйте, разбираемся"),
                                           kom("507", "21", "клиника", "2026-12-06", "Полный", oficialnyj="0", skryt="1")]),
                baza)
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", rano)[0] == "otvechena"
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", skryt)[0] == "korotkij_opublikovan"


# ---------- кнопка «Ответ не нужен» и закрытие, когда площадка скрыла ----------

def _dopisal(okruzhenie, skryt="0"):
    return fajl(okruzhenie["papka"], [
        kom("222", "10", "клиника", "2026-12-02", "Здравствуйте! Напишите нам, разберёмся"),
        kom("222", "20", "автор отзыва", "2026-12-05", "Написал вам, никто не ответил", skryt=skryt)],
        imya=f"k-{skryt}.csv")


def test_v25_knopka_otvet_ne_nuzhen_u_otkrytoj_kommentariem(okruzhenie, klient_pl):
    baza = okruzhenie["baza"]
    oid = otvechennyj(baza, "222")
    f = _dopisal(okruzhenie)
    km.zagruzit(f, baza)
    vhod(klient_pl, "администратор")
    karta = klient_pl.get(f"/otzyv/{oid}").text
    assert 'class="forma-dejstvie forma-zakryt-bez-otveta"' in karta and "Закрыть без ответа" in karta
    r = klient_pl.post(f"/otzyv/{oid}/otvet-ne-nuzhen")
    assert r.status_code == 303 and r.headers["location"] == "/spisok"
    z = stroka(baza, "SELECT status, zakryl, avtor_dopisal FROM zadachi WHERE otzyv_id = ?", oid)
    assert (z["status"], z["zakryl"], z["avtor_dopisal"]) == ("otvechena", "ответ не нужен", None)
    assert stroka(baza, "SELECT COUNT(*) FROM zhurnal WHERE otzyv_id = ? AND deystvie = 'otvet_ne_nuzhen' AND pole = 'status'", oid)[0] == 1
    assert stroka(baza, "SELECT stalo FROM zhurnal WHERE otzyv_id = ? AND pole = 'prichina'", oid)[0] == (
        "Закрыто без ответа: комментарий автора без вопроса")          # причину кабинет пишет сам
    km.zagruzit(f, baza)                       # тот же комментарий при следующем сборе задачу снова не открывает
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0] == "otvechena"
    assert "forma-zakryt-bez-otveta" not in klient_pl.get(f"/otzyv/{oid}").text


def test_v25_knopki_net_bez_kommentariya_i_u_chuzhoj(okruzhenie, klient_pl):
    baza = okruzhenie["baza"]
    prostaya = dobavit_zadachu(baza, tekst="Обычная открытая")
    vhod(klient_pl, "администратор")
    assert "forma-zakryt-bez-otveta" not in klient_pl.get(f"/otzyv/{prostaya}").text
    klient_pl.post(f"/otzyv/{prostaya}/otvet-ne-nuzhen")              # прямой POST без повода ничего не меняет
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", prostaya)[0] == "otkryta"


def test_v25_upravlyayushchij_zakryvaet_svoyu(okruzhenie, klient_pl):
    baza = okruzhenie["baza"]
    oid = otvechennyj(baza, "222", komu="upravlyayushchij")
    km.zagruzit(_dopisal(okruzhenie), baza)
    vhod(klient_pl, "управляющий")
    assert "forma-zakryt-bez-otveta" in klient_pl.get(f"/otzyv/{oid}").text
    r = klient_pl.post(f"/otzyv/{oid}/otvet-ne-nuzhen")
    assert r.headers["location"] == "/upravlyayushchij"
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0] == "otvechena"


def test_v25_ploshchadka_skryla_kommentarij_zadacha_zakryvaetsya(okruzhenie, klient_pl):
    baza = okruzhenie["baza"]
    oid = otvechennyj(baza, "222")
    km.zagruzit(_dopisal(okruzhenie), baza)
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0] == "otkryta"
    itog = km.zagruzit(_dopisal(okruzhenie, skryt="1"), baza)
    z = stroka(baza, "SELECT status, zakryl, avtor_dopisal FROM zadachi WHERE otzyv_id = ?", oid)
    assert (z["status"], z["zakryl"], z["avtor_dopisal"]) == ("otvechena", "ответ не нужен", None)
    assert itog["kliniki"]["a"]["zakryta_skryt"] == 1
    assert stroka(baza, "SELECT COUNT(*) FROM zhurnal WHERE otzyv_id = ? AND deystvie = ?", oid, km.DEJSTVIE_SKRYT)[0] == 1
    assert "скрыт площадкой - задача закрыта (В25) 1" in "\n".join(km.stroki_itoga(itog))


def test_v25_skryt_no_zadacha_otkryta_ne_kommentariem_ne_zakryvaetsya(okruzhenie, klient_pl):
    """Задача и так была открыта (не комментарием) - скрытый комментарий снимает только метку."""
    baza = okruzhenie["baza"]
    # ответ клиники - на площадке (pl_data), без комментария клиники в ветке (иначе тот закрыл бы задачу сам)
    oid = otvechennyj(baza, "222", status="otkryta", zakryl=None, zakryto=None, pl_data="2026-12-02")
    tolko_avtor = [kom("222", "20", "автор отзыва", "2026-12-05", "Написал вам, никто не ответил")]
    km.zagruzit(fajl(okruzhenie["papka"], tolko_avtor, "a.csv"), baza)
    assert stroka(baza, "SELECT avtor_dopisal FROM zadachi WHERE otzyv_id = ?", oid)[0] == "2026-12-05"
    tolko_avtor[0]["skryt"] = "1"
    km.zagruzit(fajl(okruzhenie["papka"], tolko_avtor, "b.csv"), baza)
    z = stroka(baza, "SELECT status, avtor_dopisal FROM zadachi WHERE otzyv_id = ?", oid)
    assert (z["status"], z["avtor_dopisal"]) == ("otkryta", None)
