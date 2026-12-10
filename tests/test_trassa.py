"""Сквозной тест плана 01-01: вход -> список -> карточка -> Скопировать -> Опубликовал -> Отвеченные."""
from __future__ import annotations

import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kabinet import importer, nastrojki
from conftest import PAROL_ADMIN, dobavit_zadachu, vojti

ID_A, ID_B = 1, 2
TEKST_A = "Ждали приём сорок минут"          # плохой отзыв клиники А
TEKST_B = "Отзыв пациента клиники Б"          # отзыв клиники Б
TEKST_OPASNYJ = "Пригрозили мне при всех"     # отзыв клиники А для управляющего
REAL_TABLICA = nastrojki.KOREN / "cepochka" / "tablicy" / "tablica-v5.json"


def zapros(baza, sql, *args):
    with closing(sqlite3.connect(str(baza))) as conn:
        return conn.execute(sql, args).fetchall()


def id_otzyva(baza, nachalo):
    return zapros(baza, "SELECT id FROM otzyvy WHERE tekst LIKE ?", nachalo + "%")[0][0]


def test_1_stranica_vhoda(klient):
    r = klient.get("/")
    assert r.status_code == 200
    assert "Клиника А" in r.text and "Клиника Б" in r.text
    # демо Test Clinic: роль выбирается из списка (значения - прежние логины admin / uprav)
    assert 'type="password"' in r.text and "Роль" in r.text
    assert '<option value="admin">Администратор</option>' in r.text and '<option value="uprav">Управляющий</option>' in r.text


def test_2_neverny_parol(klient):
    r = vojti(klient, ID_A, "администратор", "ne-tot-parol")
    assert r.status_code == 401
    assert "Неверная роль или пароль" in r.text
    assert klient.get("/spisok").status_code == 303   # входа нет


def test_3_spisok_tolko_svoej_kliniki(klient):
    assert vojti(klient, ID_A, "Admin", PAROL_ADMIN).status_code == 401   # регистр важен
    r = vojti(klient, ID_A, "admin ", PAROL_ADMIN)   # пробелы по краям не важны
    assert r.status_code == 303 and r.headers["location"] == "/spisok"
    s = klient.get("/spisok")
    assert s.status_code == 200
    assert TEKST_A in s.text
    assert "Клиника А" in s.text                 # название клиники в полосе сверху
    assert TEKST_B not in s.text                 # чужая клиника
    assert TEKST_OPASNYJ not in s.text           # опасный - у управляющего
    assert "Выйти" in s.text


def test_4_kartochka(klient):
    vojti(klient, ID_A, "администратор", PAROL_ADMIN)
    otzyv = id_otzyva(nastrojki.poluchit().baza, TEKST_A)
    r = klient.get(f"/otzyv/{otzyv}")
    assert r.status_code == 200
    assert "После лечения зуб снова болит" in r.text            # полный текст
    assert "Черновик клиники А: нам жаль" in r.text             # черновик
    assert "data-kopirovat" in r.text and "data-chernovik" in r.text


def test_5_chuzhoj_otzyv_404(klient):
    baza = nastrojki.poluchit().baza
    chuzhoj = id_otzyva(baza, TEKST_B)
    vojti(klient, ID_A, "администратор", PAROL_ADMIN)
    assert klient.get(f"/otzyv/{chuzhoj}").status_code == 404
    assert klient.post(f"/otzyv/{chuzhoj}/opublikoval").status_code == 404
    assert zapros(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", chuzhoj)[0][0] == "otkryta"


def test_6_opublikoval(klient):
    baza = nastrojki.poluchit().baza
    otzyv = id_otzyva(baza, TEKST_A)
    vojti(klient, ID_A, "администратор", PAROL_ADMIN)
    assert TEKST_A in klient.get("/spisok").text
    r = klient.post(f"/otzyv/{otzyv}/opublikoval")
    if r.headers["location"] != "/spisok":      # план 03: у отзыва с «разбором» два этапа - короткий ответ, затем полный
        assert r.status_code == 303 and r.headers["location"] == f"/otzyv/{otzyv}"
        r = klient.post(f"/otzyv/{otzyv}/opublikoval")
    assert r.status_code == 303 and r.headers["location"] == "/spisok"
    assert TEKST_A not in klient.get("/spisok").text
    assert TEKST_A in klient.get("/otzyvy?moi=1&period=vse").text      # «Только мои ответы»
    status, kogda = zapros(baza, "SELECT status, opublikovano_kogda FROM zadachi WHERE otzyv_id = ?", otzyv)[0]
    assert status == "otvechena" and kogda


def test_7_povtornyj_import_bez_dublej(klient):
    baza = nastrojki.poluchit().baza
    do = zapros(baza, "SELECT COUNT(*) FROM otzyvy")[0][0]
    assert do == 6                                   # 5 строк клиники А + 1 клиники Б
    itog = importer.importirovat_vse()
    assert sum(i["dobavleno"] for i in itog) == 0
    assert zapros(baza, "SELECT COUNT(*) FROM otzyvy")[0][0] == do
    assert zapros(baza, "SELECT COUNT(*) FROM zadachi")[0][0] == do


def test_8_nepolnaya_stroka_propuskaetsya(okruzhenie):
    kopiya = okruzhenie["papka"] / "klinika-a-rastet.jsonl"
    shutil.copy(Path(__file__).parent / "dannye" / "klinika-a.jsonl", kopiya)
    with open(kopiya, "a", encoding="utf-8") as f:
        f.write('{"data": "2026-11-28", "zvezd": "2", "tekst": "недопис')   # цепочка ещё пишет эту строку
    import json
    konfig = json.loads(okruzhenie["kliniki"].read_text(encoding="utf-8"))
    konfig[0]["istochnik"] = str(kopiya)
    okruzhenie["kliniki"].write_text(json.dumps(konfig, ensure_ascii=False), encoding="utf-8")
    itog = importer.importirovat_vse()
    a = next(i for i in itog if i["kod"] == "a")
    assert a["dobavleno"] == 5 and a["nepolnyh"] == 1
    # цепочка дописала строку - при следующем импорте она добавится, прежние не дублируются
    with open(kopiya, "w", encoding="utf-8") as f:
        f.write(Path(__file__).parent.joinpath("dannye", "klinika-a.jsonl").read_text(encoding="utf-8"))
        f.write('{"data": "2026-11-28", "zvezd": "2", "tekst": "дописано", "razbor": {}, "pometki": []}\n')
    a = next(i for i in importer.importirovat_vse() if i["kod"] == "a")
    assert a["dobavleno"] == 1 and a["propushcheno"] == 5 and a["nepolnyh"] == 0


def test_9_tekst_otzyva_ekraniruetsya(klient):
    baza = nastrojki.poluchit().baza
    otzyv = dobavit_zadachu(baza, tekst="<script>alert(1)</script> плохо", otvet="<script>alert(2)</script> черновик")
    vojti(klient, ID_A, "администратор", PAROL_ADMIN)
    for url in ("/spisok", f"/otzyv/{otzyv}"):
        t = klient.get(url).text
        assert "<script>alert" not in t
        assert "&lt;script&gt;alert" in t


def test_10_upravlyayushchij_zaglushka_i_roli(klient):
    # логин управляющего с паролем администратора не проходит
    assert vojti(klient, ID_A, "управляющий", PAROL_ADMIN).status_code == 401
    r = vojti(klient, ID_A, "управляющий", "Proverka-Uprav-2026!")
    assert r.status_code == 303 and r.headers["location"] == "/upravlyayushchij"
    t = klient.get("/upravlyayushchij").text
    assert "Требует вашего внимания" in t and 'id="spisok-vnimanie"' in t
    assert klient.get("/spisok").status_code == 403           # не та роль
    klient.post("/vyhod")
    assert klient.get("/upravlyayushchij").status_code == 303   # после выхода - на вход


def test_11_parol_ne_zadan_vhod_zakryt(klient, monkeypatch):
    monkeypatch.setenv("KABINET_PAROL_ADMIN", "")
    assert vojti(klient, ID_A, "администратор", "").status_code == 401


def test_realnye_dannye(okruzhenie, monkeypatch):
    """Демо Test Clinic: файлы разбора Test Clinic (обезличенные записи настоящего разбора) вместо файлов
    настоящих клиник; вход - без клиники (она в базе одна)."""
    from datetime import date
    from demo_test_clinic import KOD, konfig_test_clinic
    monkeypatch.setenv("KABINET_KLINIKI", str(konfig_test_clinic(okruzhenie["papka"] / "razbor", date.today())))
    if REAL_TABLICA.exists():
        monkeypatch.setenv("KABINET_TABLICA", str(REAL_TABLICA))
    from kabinet.app import app
    with TestClient(app, follow_redirects=False) as klient:     # lifespan импортирует файлы клиники во временную БД
        baza = nastrojki.poluchit().baza
        klinika = zapros(baza, "SELECT id FROM kliniki WHERE kod = ?", KOD)[0][0]
        assert zapros(baza, "SELECT COUNT(*) FROM otzyvy WHERE klinika_id = ?", klinika)[0][0] > 0
        assert klient.post("/vhod", data={"login": "admin", "parol": PAROL_ADMIN}).status_code == 303
        s = klient.get("/spisok")
        assert s.status_code == 200
        assert 'class="stroka stroka-upr"' in s.text      # строки списка администратора — как у управляющего
