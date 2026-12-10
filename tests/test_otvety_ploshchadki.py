"""Ответы клиник, уже опубликованные на площадке (2ГИС): загрузка из csv, закрытие задачи, «написал снова», показ.

Если ответ на площадке уже стоит, у нас это отвеченный: задача закрывается; если человек снова написал - она откроется.
"""
from __future__ import annotations

import csv
import json
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from kabinet import baza as modul_bazy
from kabinet import kopiya, obshchee, ochered, otvety_ploshchadki as op, svodka

SEJCHAS = datetime(2026, 12, 10, 12, 0, tzinfo=obshchee.TZ)
POLYA = ["город", "клиника", "файл", "автор", "дата", "звёзд", "текст", "ответ", "ответ_полный", "дата_ответа", "дней",
         "есть_ответ"]
TEKST = "Долго ждал приёма, администратор была груба, больше не приду никогда"


def zapis(**kw) -> dict:
    s = {"город": "Алматы", "клиника": "Клиника А", "файл": "001-2gis", "автор": "Иван", "дата": "2026-11-20", "звёзд": "2",
         "текст": TEKST, "ответ": "Здравствуйте, нам жаль, что так вышло. Напишите нам, пожалуйста, мы разберёмся.",
         "ответ_полный": "", "дата_ответа": "2026-11-21", "дней": "1", "есть_ответ": "1"}
    s.update(kw)
    return s


def csv_fajl(papka, zapisi: list[dict], imya="otvety.csv", polya=None):
    put = papka / imya
    polya = polya or POLYA
    with open(put, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=polya, delimiter=";", extrasaction="ignore")
        w.writeheader()
        w.writerows(zapisi)
    return put


@pytest.fixture
def baza_s_klinikami(tmp_path):
    put = tmp_path / "pl.db"
    with closing(sqlite3.connect(str(put))) as conn, conn:
        modul_bazy.sozdat_shemu(conn)
        conn.execute("INSERT INTO kliniki (id, kod, nazvanie, gorod, podklyuchena) VALUES (1, 'a', 'Клиника А', 'Алматы', '2026-11-25')")
        conn.execute("INSERT INTO kliniki (id, kod, nazvanie, gorod, podklyuchena) VALUES (2, 'b', 'Клиника Б', 'Уральск', '2026-11-25')")
    return put


def starij(baza, **kw) -> int:
    return dobavit_zadachu(baza, data="2026-11-20", zvezd=2, tekst=TEKST, staryj=1, novyj=0, **kw)


def zadacha(baza, otzyv_id) -> dict:
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        return dict(conn.execute("SELECT z.*, v.pl_tekst, v.pl_data, v.pl_obrezan, v.pl_izmenen FROM zadachi z "
                                 "JOIN otvety v ON v.otzyv_id = z.otzyv_id WHERE z.otzyv_id = ?", (otzyv_id,)).fetchone())


def chislo(baza, sql, *args) -> int:
    with closing(sqlite3.connect(str(baza))) as conn:
        return conn.execute(sql, args).fetchone()[0]


# ---------- модель данных и сопоставление ----------

def test_01_kolonki_otveta_ploshchadki_est_v_baze(baza_s_klinikami):
    with closing(sqlite3.connect(str(baza_s_klinikami))) as conn:
        assert {"pl_tekst", "pl_data", "pl_obrezan", "pl_izmenen"} <= {r[1] for r in conn.execute("PRAGMA table_info(otvety)")}
        modul_bazy.sozdat_shemu(conn)      # повторная миграция не падает
        modul_bazy.sozdat_shemu(conn)


def test_02_otvet_zakryvaet_zadachu_kak_otvechennuyu(baza_s_klinikami, tmp_path):
    oid = starij(baza_s_klinikami)
    itog = op.zagruzit(csv_fajl(tmp_path, [zapis()]), baza_s_klinikami)
    z = zadacha(baza_s_klinikami, oid)
    assert (z["status"], z["zakryl"]) == ("otvechena", "ploshchadka")
    assert z["opublikovano_kogda"].startswith("2026-11-21") and z["zakryto"].startswith("2026-11-21")
    assert z["pl_tekst"].startswith("Здравствуйте") and z["pl_data"] == "2026-11-21" and z["pl_obrezan"] == 0
    k = itog["kliniki"]["a"]
    assert (k["sopostavleno"], k["zakryto"], k["ne_sopostavleno"]) == (1, 1, 0)


def test_03_obrezannyj_otvet_pomechen_a_polnyj_net(baza_s_klinikami, tmp_path):
    o1 = starij(baza_s_klinikami)
    o2 = dobavit_zadachu(baza_s_klinikami, data="2026-11-20", zvezd=5, tekst="Отлично лечат зубы", staryj=1, novyj=0)
    op.zagruzit(csv_fajl(tmp_path, [
        zapis(ответ="Здравствуйте, нам жаль, что так вы…"),
        zapis(звёзд="5", текст="Отлично лечат зубы", ответ="Спасибо за тёплый отзыв и доверие нашей клинике…",
              ответ_полный="Спасибо за тёплый отзыв и доверие нашей клинике! Ждём вас снова.")]), baza_s_klinikami)
    z1, z2 = zadacha(baza_s_klinikami, o1), zadacha(baza_s_klinikami, o2)
    assert z1["pl_obrezan"] == 1 and z1["pl_tekst"].endswith("…")           # как есть, с пометкой
    assert z2["pl_obrezan"] == 0 and z2["pl_tekst"].endswith("Ждём вас снова.")


def test_03b_povtornaya_zagruzka_zamenyaet_obrezannyj_tekst_polnym(baza_s_klinikami, tmp_path):
    o1, o2 = starij(baza_s_klinikami), starij(baza_s_klinikami)          # два одинаковых отзыва одного дня
    obrezannye = csv_fajl(tmp_path, [zapis(ответ="Здравствуйте, нам жаль, что так вы…", дата_ответа="2026-11-21"),
                                     zapis(ответ="Спасибо за обращение, мы всё про…", дата_ответа="2026-11-22")], "o.csv")
    polnye = csv_fajl(tmp_path, [
        zapis(ответ="Здравствуйте, нам жаль, что так вы…", ответ_полный="Здравствуйте, нам жаль, что так вышло. Мы разберёмся.",
              дата_ответа="2026-11-21"),
        zapis(ответ="Спасибо за обращение, мы всё про…", ответ_полный="Спасибо за обращение, мы всё проверим.",
              дата_ответа="2026-11-22")], "p.csv")
    op.zagruzit(obrezannye, baza_s_klinikami)
    assert zadacha(baza_s_klinikami, o1)["pl_obrezan"] == zadacha(baza_s_klinikami, o2)["pl_obrezan"] == 1
    op.zagruzit(polnye, baza_s_klinikami)
    z1, z2 = zadacha(baza_s_klinikami, o1), zadacha(baza_s_klinikami, o2)
    assert (z1["pl_tekst"], z1["pl_obrezan"]) == ("Здравствуйте, нам жаль, что так вышло. Мы разберёмся.", 0)
    assert (z2["pl_tekst"], z2["pl_obrezan"]) == ("Спасибо за обращение, мы всё проверим.", 0)     # свой ответ у каждого
    assert chislo(baza_s_klinikami, "SELECT COUNT(*) FROM otzyvy") == 2
    op.zagruzit(obrezannye, baza_s_klinikami)                                # старый файл полный текст не затирает
    assert zadacha(baza_s_klinikami, o1)["pl_tekst"].endswith("Мы разберёмся.") and zadacha(baza_s_klinikami, o1)["pl_obrezan"] == 0


def test_04_povtornyj_zapusk_ne_plodit_i_ne_menyaet(baza_s_klinikami, tmp_path):
    oid = starij(baza_s_klinikami)
    f = csv_fajl(tmp_path, [zapis()])
    op.zagruzit(f, baza_s_klinikami)
    pervyj = zadacha(baza_s_klinikami, oid)
    itog = op.zagruzit(f, baza_s_klinikami)
    assert zadacha(baza_s_klinikami, oid) == pervyj
    assert chislo(baza_s_klinikami, "SELECT COUNT(*) FROM otzyvy") == 1
    assert chislo(baza_s_klinikami, "SELECT COUNT(*) FROM zhurnal") == 0
    assert itog["kliniki"]["a"]["sopostavleno"] == 1 and itog["kliniki"]["a"]["zakryto"] == 0


def test_05_nesopostavlennye_schitayutsya_i_ne_valyat_zagruzku(baza_s_klinikami, tmp_path):
    starij(baza_s_klinikami)
    itog = op.zagruzit(csv_fajl(tmp_path, [
        zapis(),
        zapis(текст="Совсем другой отзыв, которого у нас нет"),                  # нет такого текста
        zapis(дата="2026-01-01"),                                                  # нет такой даты
        zapis(клиника="Чужая клиника"),                                            # клиника не наша
        zapis(звёзд="1", есть_ответ="0", дата_ответа="", ответ=""),                # без ответа - не грузим
    ]), baza_s_klinikami)
    k = itog["kliniki"]["a"]
    assert (k["sopostavleno"], k["ne_sopostavleno"], k["bez_otveta"]) == (1, 2, 1)
    assert itog["ne_nasha_klinika"] == 1 and len(itog["nesopostavleno"]) == 2
    assert any("Клиника А" in s and "не сопоставлено 2" in s for s in op.stroki_itoga(itog))


def test_06_klinika_po_nazvaniyu_i_gorodu(baza_s_klinikami, tmp_path):
    b = dobavit_zadachu(baza_s_klinikami, klinika_id=2, data="2026-11-20", zvezd=2, tekst=TEKST, staryj=1, novyj=0)
    a = starij(baza_s_klinikami)
    op.zagruzit(csv_fajl(tmp_path, [zapis(клиника="156 Клиника А"), zapis(город="Уральск", клиника="Клиника Б")]),
                baza_s_klinikami)
    assert zadacha(baza_s_klinikami, a)["status"] == zadacha(baza_s_klinikami, b)["status"] == "otvechena"
    assert op.sovpadaet_klinika("Test Centre", "Уральск", "Test Centre, ул. Лесная", "Уральск")
    assert not op.sovpadaet_klinika("Test Centre", "Алматы", "Test Centre, ул. Лесная", "Уральск")


def test_07_odinakovye_otzyvy_odnogo_dnya_poluchayut_raznye_otvety(baza_s_klinikami, tmp_path):
    o1, o2 = starij(baza_s_klinikami), starij(baza_s_klinikami)
    f = csv_fajl(tmp_path, [zapis(ответ="Первый ответ"), zapis(ответ="Второй ответ", дата_ответа="2026-11-22")])
    op.zagruzit(f, baza_s_klinikami)
    op.zagruzit(f, baza_s_klinikami)
    assert {zadacha(baza_s_klinikami, o1)["pl_tekst"], zadacha(baza_s_klinikami, o2)["pl_tekst"]} == {"Первый ответ", "Второй ответ"}


# ---------- ответ клиники на площадке закрывает задачу, что бы с ней ни делали люди ----------

@pytest.mark.parametrize("polya", [{"peredal": "администратор"}, {"obratilsya": "da"},
                                   {"status": "peredana", "peredal": "администратор"}])
def test_08_otvet_ploshchadki_zakryvaet_i_zadachu_s_dejstviyami_lyudej(baza_s_klinikami, tmp_path, polya):
    """Исключения «работали люди / передана» больше нет - ответ клиники на площадке всегда закрывает задачу."""
    oid = starij(baza_s_klinikami, **polya)
    itog = op.zagruzit(csv_fajl(tmp_path, [zapis()]), baza_s_klinikami)
    z = zadacha(baza_s_klinikami, oid)
    assert (z["status"], z["zakryl"]) == ("otvechena", "ploshchadka")
    assert z["pl_tekst"].startswith("Здравствуйте")
    assert itog["kliniki"]["a"]["zakryto"] == 1 and "rabotali_lyudi" not in itog["kliniki"]["a"]
    assert "работали люди" not in "\n".join(op.stroki_itoga(itog))


def test_08v_korotkij_otvet_ne_zakryvaet_vtoroj_etap(baza_s_klinikami, tmp_path):
    """Задача второго этапа закрывается только полным ответом; на площадке стоит тот же короткий - не закрыта."""
    oid = starij(baza_s_klinikami, status="korotkij_opublikovan", ploshchadka="Яндекс")
    with closing(sqlite3.connect(str(baza_s_klinikami))) as conn, conn:
        conn.execute("UPDATE otvety SET otpravlen_korotkij = ? WHERE otzyv_id = ?", ("Здравствуйте! Разберёмся.", oid))
    op.zagruzit(csv_fajl(tmp_path, [zapis(ответ="Здравствуйте! Разберёмся.", ответ_полный="Здравствуйте! Разберёмся.")]),
                baza_s_klinikami, ploshchadka="Яндекс")
    assert zadacha(baza_s_klinikami, oid)["status"] == "korotkij_opublikovan"


def test_08b_pravka_teksta_ne_meshaet_zakrytiyu(baza_s_klinikami, tmp_path):
    """Появился ответ клиники - записывается ответ клиники и задача закрывается;
    правка нашего текста закрытию не мешает, правка сохраняется (вариант ответа модуля)."""
    oid = starij(baza_s_klinikami, tekst_admin="Правка администратора")
    op.zagruzit(csv_fajl(tmp_path, [zapis()]), baza_s_klinikami)
    z = zadacha(baza_s_klinikami, oid)
    assert (z["status"], z["zakryl"]) == ("otvechena", "ploshchadka")
    with closing(sqlite3.connect(str(baza_s_klinikami))) as conn:
        assert conn.execute("SELECT tekst_admin FROM otvety WHERE otzyv_id = ?", (oid,)).fetchone()[0] == "Правка администратора"


def test_09_zadacha_s_zametkoj_ili_zhurnalom_tozhe_zakryvaetsya(baza_s_klinikami, tmp_path):
    """Заметки и записи журнала людей закрытию ответом площадки не мешают."""
    o1, o2 = starij(baza_s_klinikami), starij(baza_s_klinikami)
    with closing(sqlite3.connect(str(baza_s_klinikami))) as conn, conn:
        conn.execute("INSERT INTO zametki (otzyv_id, klinika_id, rol, kogda, tekst) VALUES (?, 1, 'administrator', '2026-12-01', 'х')", (o1,))
        conn.execute("INSERT INTO zhurnal (otzyv_id, klinika_id, rol, kogda, deystvie) VALUES (?, 1, 'administrator', '2026-12-01', 'x')", (o2,))
    op.zagruzit(csv_fajl(tmp_path, [zapis(), zapis()]), baza_s_klinikami)
    assert zadacha(baza_s_klinikami, o1)["status"] == zadacha(baza_s_klinikami, o2)["status"] == "otvechena"


def test_10_uzhe_otvechennuyu_v_kabinete_ne_perezapisyvaem(baza_s_klinikami, tmp_path):
    oid = starij(baza_s_klinikami, status="otvechena", opublikovano_kogda="2026-12-02T10:00:00", zakryto="2026-12-02T10:00:00",
                 zakryl="администратор")
    op.zagruzit(csv_fajl(tmp_path, [zapis()]), baza_s_klinikami)
    z = zadacha(baza_s_klinikami, oid)
    assert z["zakryl"] == "администратор" and z["opublikovano_kogda"] == "2026-12-02T10:00:00" and z["pl_data"] == "2026-11-21"


# ---------- «пациент написал снова» ----------

def test_11_pisal_snova_pravilo_dat():
    assert op.pisal_snova("2026-12-05", "2026-12-03") == "2026-12-05"          # дата отзыва позже ответа
    assert op.pisal_snova("2026-11-20", "2026-11-21") == ""
    assert op.pisal_snova("2026-11-21", "2026-11-21") == ""                    # в тот же день - не «позже»
    assert op.pisal_snova("2026-11-20", "2026-11-21", "2026-11-25") == "2026-11-25"     # дата изменения позже ответа
    assert op.pisal_snova("2026-11-20", "2026-11-21", "2026-11-21") == ""
    assert op.pisal_snova("2026-12-05", "") == ""                              # ответа нет
    assert op.pisal_snova("мусор", "2026-11-21", "") == ""


def test_12_otzyv_pozzhe_otveta_ostayotsya_otkrytym(baza_s_klinikami, tmp_path):
    oid = dobavit_zadachu(baza_s_klinikami, data="2026-12-05", zvezd=1, tekst=TEKST, staryj=1, novyj=0)
    itog = op.zagruzit(csv_fajl(tmp_path, [zapis(дата="2026-12-05", звёзд="1", дата_ответа="2026-12-03")]), baza_s_klinikami)
    z = zadacha(baza_s_klinikami, oid)
    assert z["status"] == "otkryta" and z["zakryl"] is None and z["pl_tekst"]
    assert itog["kliniki"]["a"]["otkryto_pisal_snova"] == 1 and itog["kliniki"]["a"]["zakryto"] == 0


def test_13_izmenen_pozzhe_otveta_v_danny_h_otkryvaet(baza_s_klinikami, tmp_path):
    oid = starij(baza_s_klinikami)
    op.zagruzit(csv_fajl(tmp_path, [zapis(**{"изменён_дата": "2026-11-25"})], polya=POLYA + ["изменён_дата"]), baza_s_klinikami)
    z = zadacha(baza_s_klinikami, oid)
    assert z["status"] == "otkryta" and z["pl_izmenen"] == "2026-11-25"


def test_14_pri_povtornoj_zagruzke_zakrytaya_zadacha_pereotkryvaetsya(baza_s_klinikami, tmp_path):
    oid = starij(baza_s_klinikami)
    op.zagruzit(csv_fajl(tmp_path, [zapis()]), baza_s_klinikami)
    assert zadacha(baza_s_klinikami, oid)["status"] == "otvechena"
    itog = op.zagruzit(csv_fajl(tmp_path, [zapis(**{"изменён_дата": "2026-11-28"})], "novyj.csv", POLYA + ["изменён_дата"]),
                       baza_s_klinikami)
    z = zadacha(baza_s_klinikami, oid)
    assert (z["status"], z["zakryl"], z["opublikovano_kogda"], z["zakryto"]) == ("otkryta", None, None, None)
    assert itog["kliniki"]["a"]["pereotkryto"] == 1
    with closing(sqlite3.connect(str(baza_s_klinikami))) as conn:
        zh = conn.execute("SELECT rol, deystvie, pole, bylo, stalo FROM zhurnal WHERE otzyv_id = ?", (oid,)).fetchall()
    assert zh == [("система", "pisal_snova_posle_otveta", "status", "otvechena", "otkryta")]
    # ещё одна загрузка тех же данных: задача открыта, люди (журнал) уже были - автоматически не закрывается
    op.zagruzit(csv_fajl(tmp_path, [zapis(**{"изменён_дата": "2026-11-28"})], "novyj.csv", POLYA + ["изменён_дата"]), baza_s_klinikami)
    assert zadacha(baza_s_klinikami, oid)["status"] == "otkryta"


def test_15_zadachu_zakrytuyu_lyudmi_ne_pereotkryvaem(baza_s_klinikami, tmp_path):
    oid = starij(baza_s_klinikami, status="otvechena", opublikovano_kogda="2026-12-02T10:00:00", zakryto="2026-12-02T10:00:00",
                 zakryl="управляющий")
    op.zagruzit(csv_fajl(tmp_path, [zapis(**{"изменён_дата": "2026-11-28"})], polya=POLYA + ["изменён_дата"]), baza_s_klinikami)
    assert zadacha(baza_s_klinikami, oid)["status"] == "otvechena"


def test_16_poryadok_dat_data_bez_izmeneniya_ne_ukhodit(baza_s_klinikami, tmp_path):
    """Загрузка без колонки «изменён_дата» не стирает дату изменения, пришедшую раньше."""
    oid = starij(baza_s_klinikami)
    op.zagruzit(csv_fajl(tmp_path, [zapis(**{"изменён_дата": "2026-11-25"})], "a.csv", POLYA + ["изменён_дата"]), baza_s_klinikami)
    op.zagruzit(csv_fajl(tmp_path, [zapis()], "b.csv"), baza_s_klinikami)
    assert zadacha(baza_s_klinikami, oid)["pl_izmenen"] == "2026-11-25"


# ---------- показ и статистика ----------

@pytest.fixture
def klient_pl(okruzhenie, monkeypatch):
    monkeypatch.setattr(obshchee, "seychas", lambda: SEJCHAS)
    pusto = okruzhenie["papka"] / "pusto.jsonl"
    pusto.write_text("", encoding="utf-8")
    konfig = json.loads(okruzhenie["kliniki"].read_text(encoding="utf-8"))
    for k in konfig:
        k["istochnik"] = str(pusto)
    okruzhenie["kliniki"].write_text(json.dumps(konfig, ensure_ascii=False), encoding="utf-8")
    from kabinet.app import app
    with TestClient(app, follow_redirects=False) as c:
        yield c


def vhod(klient, rol):
    assert vojti(klient, 1, rol, PAROL_ADMIN if rol == "администратор" else PAROL_UPRAV).status_code == 303


def zagruzit_v(okruzhenie, zapisi, polya=None):
    return op.zagruzit(csv_fajl(okruzhenie["papka"], zapisi, polya=polya), okruzhenie["baza"])


def test_17_kartochka_pokazyvaet_otvet_ploshchadki(klient_pl, okruzhenie):
    oid = starij(okruzhenie["baza"])
    zagruzit_v(okruzhenie, [zapis(ответ="Нам жаль, что так вышло, подробности отправили вам в личные сообщения…")])
    vhod(klient_pl, "администратор")
    t = klient_pl.get(f"/otzyv/{oid}").text
    assert "Ответ клиники на площадке (21.11.2026)" in t
    assert "подробности отправили вам в личные сообщения…" in t and "Обрезан площадкой" in t
    assert "Ответ на площадке 21.11.2026" in t      # те же слова, что в списках
    assert "Автор написал снова" not in t and "Автор изменил отзыв" not in t


def test_18_kartochka_pisal_snova_pokazyvaet_metku_i_otvet(klient_pl, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"], data="2026-12-05", zvezd=1, tekst=TEKST, staryj=0, novyj=1)
    zagruzit_v(okruzhenie, [zapis(дата="2026-12-05", звёзд="1", дата_ответа="2026-12-03")])
    vhod(klient_pl, "администратор")
    t = klient_pl.get(f"/otzyv/{oid}").text
    assert "Автор изменил отзыв (05.12.2026)" in t          # было «Автор написал снова (05.12.2026)»
    assert "Прежний ответ (03.12.2026)" in t                 # у открытой задачи ответ на площадке - прежний


def test_19_otvechennye_i_vse_otzyvy_pokazyvayut_otvet_ploshchadki(klient_pl, okruzhenie):
    oid = starij(okruzhenie["baza"])
    zagruzit_v(okruzhenie, [zapis()])
    vhod(klient_pl, "управляющий")      # отдельной страницы «Отвеченные» нет ни у одной роли - «Все отзывы»
    t = klient_pl.get("/upravlyayushchij/vse?period=vse").text
    assert f'href="/otzyv/{oid}"' in t and "Ответ на площадке" in t
    vhod(klient_pl, "администратор")
    assert "ответил: ploshchadka" not in t and "закрыт без ответа" not in t
    vse = klient_pl.get("/otzyvy?period=vse").text
    i = vse.index("Отвеченные")
    assert f'href="/otzyv/{oid}"' in vse[i:] and "Ответ на площадке" in vse
    assert f'href="/otzyv/{oid}"' not in vse[:i]                              # в «Без ответа» его нет


def test_20_upravlyayushchij_tozhe_vidit_metku(klient_pl, okruzhenie):
    starij(okruzhenie["baza"])
    zagruzit_v(okruzhenie, [zapis()])
    vhod(klient_pl, "управляющий")
    assert "Ответ на площадке" in klient_pl.get("/upravlyayushchij/vse?period=vse").text
    assert klient_pl.get("/otvechennye?period=vse").headers["location"] == "/upravlyayushchij/vse?period=vse"


def test_21_starye_bez_otveta_i_ochered_ne_vklyuchayut_otvechennyj_na_ploshchadke(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    bez = dobavit_zadachu(baza, data="2026-11-22", zvezd=2, tekst="Другой старый отзыв", staryj=1, novyj=0)
    otv = starij(baza)
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        assert ochered.starye_ostalos(conn, 1, SEJCHAS.date()) == 2
    zagruzit_v(okruzhenie, [zapis()])
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        ostalos = ochered.starye_ostalos_stroki(conn, 1, SEJCHAS.date())
    assert [s["otzyv_id"] for s in ostalos] == [bez] and otv not in [s["otzyv_id"] for s in ostalos]
    vhod(klient_pl, "администратор")
    assert f'href="/otzyv/{otv}"' not in klient_pl.get("/spisok/vse").text


def test_22_statistika_otvecheno_vhodit_v_ohvat_no_ne_v_rabotu_za_nedelyu(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    # плохой отзыв после подключения клиники (25.11) - новый, со сроком; ответ на площадке 09.12 (внутри недели)
    oid = dobavit_zadachu(baza, data="2026-12-08", zvezd=2, tekst=TEKST, staryj=0, novyj=1, put="плохой",
                          srok="2026-12-09T23:59:59")
    zagruzit_v(okruzhenie, [zapis(дата="2026-12-08", дата_ответа="2026-12-09")])
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        sveden = svodka.rabota_za_nedelyu(conn, 1)
        zadachi = svodka._zadachi(conn, 1, datetime(2025, 12, 10).date(), SEJCHAS.date())
        t = next(x for x in zadachi if x["otzyv_id"] == oid)
        assert t["status"] == "otvechena" and t["zakryl"] == "ploshchadka"
        assert sveden["otvecheno"] == 0 and sveden["novye_otvecheno"] == 0       # работа администратора за неделю - не она
        assert svodka._v_srok(t, SEJCHAS) is True                                # а в срок по правилу сроков
        assert t["status"] in svodka.ZANYATO_OTVETOM                             # и «отвечено» для охвата


def test_23_otvet_ploshchadki_ne_popadaet_na_razbor_upravlyayushchego():
    # неопасный, закрытый ответом площадки, - не на проверке (проверять нечего)
    assert kopiya.na_razbore_sejchas(["grubost"], kopiya.STATUS_OPUBLIKOVAN, "ploshchadka") is False
    assert kopiya.na_razbore_sejchas([], kopiya.STATUS_OPUBLIKOVAN, "ploshchadka", "[]") is False
    assert kopiya.na_razbore_sejchas(["opasnyj"], kopiya.STATUS_OPUBLIKOVAN, "администратор") is True
    # закрытый ответом площадки в «Проверить» не идёт - проверять больше нечего
    assert kopiya.na_razbore_sejchas(["opasnyj"], kopiya.STATUS_OPUBLIKOVAN, "ploshchadka") is False
    assert kopiya.na_razbore_sejchas([], kopiya.STATUS_OPUBLIKOVAN, "ploshchadka", '["vred"]') is False
    assert kopiya.na_razbore_sejchas(["opasnyj"], "otkryta", "ploshchadka") is False


# ---------- опасный отзыв, закрытый ответом площадки, - управляющему в «Проверить» не идёт ----------

def _proverit(baza):
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        d = kopiya.na_razbor(conn, 1)
    return [s["otzyv_id"] for s in d["otkrytye"]], [s["otzyv_id"] for s in d["razobrannye"]]


@pytest.mark.parametrize("polya", [
    {"komu": "upravlyayushchij", "kopiya_upr": '["opasnyj"]'},              # маршрут цепочки к управляющему
    {"komu": "administrator", "kopiya_upr": "[]", "opasnyj": '["vred"]'},   # непустой razbor.opasnyj
])
def test_23b_novyj_opasnyj_s_otvetom_ploshchadki_zakryt_bez_proverki(klient_pl, okruzhenie, polya):
    """НОВЫЙ опасный с ответом клиники на площадке - ответ
    записан, задача закрыта, в «Проверить» не идёт; в карточке ответ клиники главный, под ним «Вариант ответа модуля».
    """
    baza = okruzhenie["baza"]
    oid = novyj_s_datoj(baza, **polya)
    itog = zagruzit_v(okruzhenie, [zapis()])
    z = zadacha(baza, oid)
    assert (z["status"], z["zakryl"]) == ("otvechena", "ploshchadka") and z["pl_tekst"]
    assert itog["kliniki"]["a"]["zakryto"] == 1
    assert _proverit(baza) == ([], [])
    vhod(klient_pl, "управляющий")
    k = klient_pl.get(f"/otzyv/{oid}").text
    assert "Ответ клиники на площадке (21.11.2026)" in k
    assert k.index("Ответ клиники на площадке (21.11.2026)") < k.index("Предложенный ответ — показать")


def novyj_s_datoj(baza, **kw) -> int:
    """Новый отзыв (после подключения, staryj = 0) с той же датой и текстом, что starij."""
    return dobavit_zadachu(baza, data="2026-11-20", zvezd=2, tekst=TEKST, staryj=0, novyj=1, **kw)


@pytest.mark.parametrize("polya", [
    {"komu": "upravlyayushchij", "kopiya_upr": '["opasnyj"]'},
    {"komu": "administrator", "kopiya_upr": "[]", "opasnyj": '["vred"]'},
])
def test_23e_staryj_opasnyj_s_otvetom_ploshchadki_ne_v_proverit(klient_pl, okruzhenie, polya):
    """СТАРЫЙ отзыв (до подключения) с ответом клиники на площадке в «Проверить» не идёт,
    даже опасный, - просто хранится (задача закрыта, ответ площадки в базе)."""
    baza = okruzhenie["baza"]
    oid = starij(baza, **polya)
    zagruzit_v(okruzhenie, [zapis()])
    z = zadacha(baza, oid)
    assert (z["status"], z["zakryl"], z["staryj"]) == ("otvechena", "ploshchadka", 1) and z["pl_tekst"]
    assert _proverit(baza) == ([], [])
    vhod(klient_pl, "управляющий")
    assert klient_pl.post(f"/upravlyayushchij/otzyv/{oid}/razobral", data={"zametka": ""}).status_code == 400
    assert "Проверьте" not in klient_pl.get(f"/otzyv/{oid}").text


@pytest.mark.parametrize("staryj", [0, 1])
def test_23f_otvet_ploshchadki_ne_zatiraet_chernovik(klient_pl, okruzhenie, staryj):
    """У отзыва с ответом клиники на площадке хранятся оба текста - ответ клиники
    (otvety.pl_tekst) и наш черновик GigaChat (otvety.otvet / chernovik); загрузка ответа площадки черновик не трогает.
    """
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, data="2026-11-20", zvezd=2, tekst=TEKST, staryj=staryj, novyj=1 - staryj,
                          chernovik="Черновик GigaChat", otvet="Ответ GigaChat после редактора")
    zagruzit_v(okruzhenie, [zapis()])
    with closing(sqlite3.connect(str(baza))) as conn:
        r = conn.execute("SELECT chernovik, otvet, pl_tekst FROM otvety WHERE otzyv_id = ?", (oid,)).fetchone()
    assert r[0] == "Черновик GigaChat" and r[1] == "Ответ GigaChat после редактора"
    assert r[2].startswith("Здравствуйте, нам жаль")


@pytest.mark.parametrize("polya", [{"kopiya_upr": '["grubost"]', "komu": "upravlyayushchij"},
                                   {"kopiya_upr": '["rukovodstvo"]', "komu": "upravlyayushchij"},
                                   {"kopiya_upr": "[]", "komu": "upravlyayushchij"}])
def test_23g_novaya_zadacha_upravlyayushchego_s_otvetom_ploshchadki_bez_proverki(klient_pl, okruzhenie, polya):
    """НОВЫЕ грубость, «к руководству», задача управляющего с ответом клиники на площадке - задача закрыта, в
    «Проверить» не идёт (проверять больше нечего)."""
    baza = okruzhenie["baza"]
    oid = novyj_s_datoj(baza, **polya)
    zagruzit_v(okruzhenie, [zapis()])
    z = zadacha(baza, oid)
    assert (z["status"], z["zakryl"]) == ("otvechena", "ploshchadka")
    assert _proverit(baza) == ([], [])
    vhod(klient_pl, "управляющий")
    assert klient_pl.post(f"/upravlyayushchij/otzyv/{oid}/razobral", data={"zametka": ""}).status_code == 400


def test_23c_neopasnyj_s_otvetom_ploshchadki_ne_v_proverit(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    grub = starij(baza, kopiya_upr='["grubost"]')
    prostoj = dobavit_zadachu(baza, data="2026-11-20", zvezd=2, tekst="Просто долго ждал приёма", staryj=1, novyj=0)
    zagruzit_v(okruzhenie, [zapis(), zapis(текст="Просто долго ждал приёма")])
    assert zadacha(baza, grub)["zakryl"] == zadacha(baza, prostoj)["zakryl"] == "ploshchadka"
    assert _proverit(baza) == ([], [])
    vhod(klient_pl, "управляющий")
    assert klient_pl.post(f"/upravlyayushchij/otzyv/{grub}/razobral", data={"zametka": ""}).status_code == 400
    assert "Проверьте" not in klient_pl.get(f"/otzyv/{grub}").text


def test_23d_plitka_opasnye_bez_otveta_ne_schitaet_zakrytyj_ploshchadkoj(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, data="2026-12-05", zvezd=1, tekst=TEKST, staryj=0, novyj=1,
                          komu="upravlyayushchij", kopiya_upr='["opasnyj"]')

    def plitka():
        with closing(sqlite3.connect(str(baza))) as conn:
            conn.row_factory = sqlite3.Row
            return svodka.za_period(conn, 1, "mesyac")["merila"]["opasnye_bez_vnimaniya"]["n"]

    assert plitka() == 1
    zagruzit_v(okruzhenie, [zapis(дата="2026-12-05", звёзд="1", дата_ответа="2026-12-06")])
    assert zadacha(baza, oid)["zakryl"] == "ploshchadka"
    assert plitka() == 0
    assert _proverit(baza) == ([], [])                                         # ИТОГ ~12:25: и в «Проверить» не идёт


def test_24_komanda_zagruzit_iz_konsoli(baza_s_klinikami, tmp_path, capsys):
    oid = starij(baza_s_klinikami)
    f = csv_fajl(tmp_path, [zapis(), zapis(текст="Нет такого отзыва в базе")])
    assert op.main(["zagruzit", str(f), "--baza", str(baza_s_klinikami)]) == 0
    vyvod = capsys.readouterr().out
    assert "Клиника А" in vyvod and "не сопоставлено 1" in vyvod and "задач закрыто 1" in vyvod
    assert zadacha(baza_s_klinikami, oid)["status"] == "otvechena"


def test_25_demo_otzyvy_ne_sopostavlyayutsya(baza_s_klinikami, tmp_path):
    oid = starij(baza_s_klinikami, demo=1)
    itog = op.zagruzit(csv_fajl(tmp_path, [zapis()]), baza_s_klinikami)
    assert zadacha(baza_s_klinikami, oid)["status"] == "otkryta" and itog["kliniki"]["a"]["ne_sopostavleno"] == 1


# ---------- вторая проверка кода ----------

def test_26_otvet_2gis_ne_zakryvaet_otzyv_yandeksa(baza_s_klinikami, tmp_path):
    """H-1: тот же текст в один день на Яндексе (id меньше) и на 2ГИС - ответ 2ГИС закрывает только отзыв 2ГИС."""
    yandeks = starij(baza_s_klinikami, ploshchadka="Яндекс")
    dvagis = starij(baza_s_klinikami)
    op.zagruzit(csv_fajl(tmp_path, [zapis()]), baza_s_klinikami)
    assert zadacha(baza_s_klinikami, dvagis)["status"] == "otvechena"
    assert zadacha(baza_s_klinikami, yandeks)["status"] == "otkryta" and zadacha(baza_s_klinikami, yandeks)["pl_data"] is None


def test_27_prezhnyaya_oshibka_ploshchadki_ispravlyaetsya(baza_s_klinikami, tmp_path):
    """H-1, данные прежней загрузки: у отзыва Яндекса стоял ответ 2ГИС и задача закрыта им - задача снова открыта."""
    yandeks = starij(baza_s_klinikami, ploshchadka="Яндекс", status="otvechena", zakryl="ploshchadka",
                     opublikovano_kogda="2026-11-21T23:59:59", zakryto="2026-11-21T23:59:59", pl_data="2026-11-21",
                     pl_tekst="Ответ 2ГИС")
    lyudi = starij(baza_s_klinikami, ploshchadka="Яндекс", status="otvechena", zakryl="администратор",
                   opublikovano_kogda="2026-11-22T10:00:00", pl_data="2026-11-21", pl_tekst="Ответ 2ГИС")
    itog = op.zagruzit(csv_fajl(tmp_path, []), baza_s_klinikami)
    z = zadacha(baza_s_klinikami, yandeks)
    assert (z["status"], z["zakryl"], z["pl_data"], z["pl_tekst"]) == ("otkryta", None, None, None)
    assert zadacha(baza_s_klinikami, lyudi)["status"] == "otvechena"           # закрытую людьми не трогаем
    assert zadacha(baza_s_klinikami, lyudi)["pl_data"] is None
    assert itog["ispravleno_chuzhaya_ploshchadka"] == 2
    assert op.zagruzit(csv_fajl(tmp_path, [], "b.csv"), baza_s_klinikami)["ispravleno_chuzhaya_ploshchadka"] == 0


def test_28_vzyat_eshche_ne_rabota_lyudej(baza_s_klinikami, tmp_path):
    """M-1: «Взять ещё» (выдача в очередь) - не работа по отзыву: ответ на площадке задачу закрывает."""
    oid = starij(baza_s_klinikami)
    with closing(sqlite3.connect(str(baza_s_klinikami))) as conn, conn:
        conn.execute("INSERT INTO zhurnal (otzyv_id, klinika_id, rol, kogda, deystvie, pole, stalo) "
                     "VALUES (?, 1, 'administrator', '2026-12-01T10:00:00', 'vzyat_eshche', 'vydano_den', '2026-12-01')", (oid,))
    op.zagruzit(csv_fajl(tmp_path, [zapis()]), baza_s_klinikami)
    assert zadacha(baza_s_klinikami, oid)["status"] == "otvechena"


def test_29_pereotkrytaya_zakryvaetsya_novym_otvetom_ploshchadki(baza_s_klinikami, tmp_path):
    """M-1: задача, переоткрытая загрузкой, закрывается, когда клиника ответила на новую версию на площадке."""
    oid = starij(baza_s_klinikami)
    op.zagruzit(csv_fajl(tmp_path, [zapis()]), baza_s_klinikami)
    op.zagruzit(csv_fajl(tmp_path, [zapis(**{"изменён_дата": "2026-11-28"})], "b.csv", POLYA + ["изменён_дата"]), baza_s_klinikami)
    assert zadacha(baza_s_klinikami, oid)["status"] == "otkryta"
    op.zagruzit(csv_fajl(tmp_path, [zapis(дата_ответа="2026-11-29", ответ="Новый ответ на правку")], "c.csv"), baza_s_klinikami)
    z = zadacha(baza_s_klinikami, oid)
    assert (z["status"], z["zakryl"], z["pl_data"]) == ("otvechena", "ploshchadka", "2026-11-29")


def test_30_zametka_posle_pereotkrytiya_ne_meshaet_zakrytiyu(baza_s_klinikami, tmp_path):
    """Заметка после переоткрытия больше не держит задачу открытой - новый ответ клиники её закрывает."""
    oid = starij(baza_s_klinikami)
    op.zagruzit(csv_fajl(tmp_path, [zapis()]), baza_s_klinikami)
    op.zagruzit(csv_fajl(tmp_path, [zapis(**{"изменён_дата": "2026-11-28"})], "b.csv", POLYA + ["изменён_дата"]), baza_s_klinikami)
    with closing(sqlite3.connect(str(baza_s_klinikami))) as conn, conn:
        conn.execute("INSERT INTO zametki (otzyv_id, klinika_id, rol, kogda, tekst) VALUES (?, 1, 'administrator', '2999-01-01', 'х')", (oid,))
    op.zagruzit(csv_fajl(tmp_path, [zapis(дата_ответа="2026-11-29")], "c.csv"), baza_s_klinikami)
    assert zadacha(baza_s_klinikami, oid)["status"] == "otvechena"


def test_31_drugoj_otvet_zamenyaet_polnyj(baza_s_klinikami, tmp_path):
    """M-9 (а): клиника переписала ответ - обрезанный НОВЫЙ ответ заменяет прежний полный."""
    oid = starij(baza_s_klinikami)
    op.zagruzit(csv_fajl(tmp_path, [zapis(ответ_полный="Старый полный ответ клиники.")]), baza_s_klinikami)
    op.zagruzit(csv_fajl(tmp_path, [zapis(ответ="Совсем другой ответ клин…", дата_ответа="2026-11-25")], "b.csv"), baza_s_klinikami)
    z = zadacha(baza_s_klinikami, oid)
    assert (z["pl_tekst"], z["pl_obrezan"], z["pl_data"]) == ("Совсем другой ответ клин…", 1, "2026-11-25")


def test_32_otvet_udalen_tolko_pri_polnom_sbore(baza_s_klinikami, tmp_path):
    """M-9 (б): в полном сборе у отзыва нет ответа - ответ снят, задача, закрытая им, снова открыта."""
    oid = starij(baza_s_klinikami)
    op.zagruzit(csv_fajl(tmp_path, [zapis()]), baza_s_klinikami)
    bez = csv_fajl(tmp_path, [zapis(есть_ответ="0", дата_ответа="", ответ="")], "b.csv")
    op.zagruzit(bez, baza_s_klinikami)
    assert zadacha(baza_s_klinikami, oid)["status"] == "otvechena"            # без флага - ничего
    itog = op.zagruzit(bez, baza_s_klinikami, sbor_polnyj=True)
    z = zadacha(baza_s_klinikami, oid)
    assert (z["status"], z["pl_data"]) == ("otkryta", None) and itog["kliniki"]["a"]["otvet_snyat"] == 1


def test_33_klinika_po_nachalu_nazvaniya_tolko_odnoznachno():
    """L-1: точное совпадение названия - первым; по началу - только если клиника одна."""
    kl = [{"id": 1, "nazvanie": "Test Lux", "gorod": "Алматы"}, {"id": 2, "nazvanie": "Test Lux Kids", "gorod": "Алматы"},
          {"id": 3, "nazvanie": "Test Centre, ул. Лесная", "gorod": "Уральск"}]
    assert op.najti_kliniku(kl, "Test Lux Kids", "Алматы")["id"] == 2
    assert op.najti_kliniku(kl, "081 Test Lux", "Алматы")["id"] == 1
    assert op.najti_kliniku(kl, "Test Centre", "Уральск")["id"] == 3
    assert op.najti_kliniku(kl, "Dent", "Алматы") is None                       # подходит к двум - не угадываем


def test_34_v_srok_upravlyayushchego_bez_otvetov_ploshchadki(klient_pl, okruzhenie):
    """M-8: «Все новые: ответили в срок» у управляющего - то же правило, что у администратора: ответ площадки не входит."""
    baza = okruzhenie["baza"]
    dobavit_zadachu(baza, data="2026-12-08", zvezd=2, tekst=TEKST, staryj=0, novyj=1, put="плохой", srok="2026-12-09T23:59:59")
    zagruzit_v(okruzhenie, [zapis(дата="2026-12-08", дата_ответа="2026-12-09")])
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        assert svodka.za_period(conn, 1, "")["rabota"]["v_srok"]["y"] == 0


def test_otvety_yandeksa_i_2gis_ne_meshayut_drug_drugu(baza_s_klinikami, tmp_path):
    """Яндекс собирается так же полно. Ответ Яндекса закрывает только отзыв Яндекса; следующая
    загрузка 2ГИС его не снимает (снимается только ответ ЧУЖОЙ площадки: otvety.pl_ploshchadka)."""
    ya = starij(baza_s_klinikami, ploshchadka="Яндекс")
    gis = starij(baza_s_klinikami)                                   # тот же день, звёзды и текст - на 2ГИС
    f_ya = csv_fajl(tmp_path, [zapis(ответ_полный="Ответ на Яндексе")], "ya.csv")
    itog = op.zagruzit(f_ya, baza_s_klinikami, ploshchadka="Яндекс")
    assert itog["kliniki"]["a"]["sopostavleno"] == 1
    assert zadacha(baza_s_klinikami, ya)["status"] == "otvechena" and zadacha(baza_s_klinikami, gis)["status"] == "otkryta"
    op.zagruzit(csv_fajl(tmp_path, [zapis(ответ_полный="Ответ на 2ГИС")], "gis.csv"), baza_s_klinikami)
    assert zadacha(baza_s_klinikami, ya)["pl_tekst"] == "Ответ на Яндексе"
    assert zadacha(baza_s_klinikami, gis)["pl_tekst"] == "Ответ на 2ГИС"
    # старая загрузка без площадки ответа (раньше - только 2ГИС) у отзыва Яндекса снимается, как раньше
    with closing(sqlite3.connect(str(baza_s_klinikami))) as conn, conn:
        conn.execute("UPDATE otvety SET pl_ploshchadka = NULL WHERE otzyv_id = ?", (ya,))
    op.zagruzit(csv_fajl(tmp_path, [], "pusto.csv"), baza_s_klinikami)
    assert zadacha(baza_s_klinikami, ya)["pl_tekst"] is None
