"""Демо Test Clinic: одна клиника Test Clinic, на входе выбор роли без выбора клиники;
демо-база собирается одной командой (scripts/sobrat_demo_test_clinic.py) с событиями набора."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV
from scripts import sobrat_demo_test_clinic as sborka


@pytest.fixture
def klient1(okruzhenie):
    """Клиент с одной клиникой в базе (как в демо)."""
    konfig = json.loads(okruzhenie["kliniki"].read_text(encoding="utf-8"))
    okruzhenie["kliniki"].write_text(json.dumps(konfig[:1], ensure_ascii=False), encoding="utf-8")
    from kabinet.app import app
    with TestClient(app, follow_redirects=False) as c:
        yield c


def vojti_rolyu(klient, login, parol):
    return klient.post("/vhod", data={"login": login, "parol": parol})


# ---------- вход ----------

def test_01_odna_klinika_vybora_kliniki_net_vybor_roli_est(klient1):
    t = klient1.get("/").text
    assert 'name="klinika_id"' not in t and "<label for=\"klinika_id\">" not in t
    assert "Клиника А" in t                                            # на экране - одна клиника
    assert '<select name="login" id="login"' in t
    assert '<option value="admin">Администратор</option>' in t and '<option value="uprav">Управляющий</option>' in t
    assert 'type="password"' in t


def test_02_vhod_obeih_rolej_bez_kliniki(klient1):
    r = vojti_rolyu(klient1, "admin", PAROL_ADMIN)
    assert r.status_code == 303 and r.headers["location"] == "/spisok"
    assert "Клиника А" in klient1.get("/spisok").text
    klient1.post("/vyhod")
    r = vojti_rolyu(klient1, "uprav", PAROL_UPRAV)
    assert r.status_code == 303 and r.headers["location"] == "/upravlyayushchij"
    assert klient1.get("/upravlyayushchij").status_code == 200


def test_03_parol_roli_proveryaetsya(klient1):
    assert vojti_rolyu(klient1, "uprav", PAROL_ADMIN).status_code == 401     # пароль другой роли не подходит
    assert vojti_rolyu(klient1, "admin", PAROL_UPRAV).status_code == 401
    assert vojti_rolyu(klient1, "Admin", PAROL_ADMIN).status_code == 401     # регистр важен
    assert vojti_rolyu(klient1, "admin", "").status_code in (401, 422)
    r = vojti_rolyu(klient1, "admin", "ne-tot-parol")
    assert r.status_code == 401 and "Неверная роль или пароль" in r.text
    assert klient1.get("/spisok").status_code == 303                         # входа нет


def test_04_predel_popytok_bez_kliniki(klient1):
    for _ in range(5):
        assert vojti_rolyu(klient1, "admin", "neverno-neverno").status_code == 401
    r = vojti_rolyu(klient1, "admin", PAROL_ADMIN)                           # шестая - даже с верным паролем
    assert r.status_code == 429 and "Слишком много попыток" in r.text
    assert klient1.get("/spisok").status_code == 303


def test_05_klinik_neskolko_bez_vybora_vhoda_net(klient):
    """Код нескольких клиник остался: если клиник в базе больше одной, без номера клиники не войти."""
    assert 'name="klinika_id"' in klient.get("/").text
    assert vojti_rolyu(klient, "admin", PAROL_ADMIN).status_code == 401
    assert klient.get("/spisok").status_code == 303


# ---------- сборка демо-базы ----------

def test_06_sborka_demo_bazy(okruzhenie, tmp_path):
    """Чистая база -> импорт набора -> события; даты - от «сегодня» сборки; повторный импорт ничего не добавляет."""
    segodnya = date(2027, 3, 15)
    baza = tmp_path / "demo.db"
    itog = sborka.sobrat(baza, segodnya, tmp_path / "fajly", log=lambda s: None)
    assert itog["ne_primeneno"] == [] and itog["dobavleno_povtorno"] == 0
    assert itog["klinik"] == 1 and itog["otzyvov"] == 60
    p = itog["primeneno"]
    assert p["правка отзыва автором"] == 10 and p["удалён с площадки"] == 2 and p["неподтверждённый на 2ГИС"] == 2
    assert p["ответ клиники на площадке"] == 2 and p["перевод"] == 2 and p["номер автора (автор вернулся)"] == 4
    with closing(sqlite3.connect(str(baza))) as c:
        assert c.execute("SELECT nazvanie, podklyuchena FROM kliniki").fetchall() == [
            ("Test Clinic", (segodnya - timedelta(days=28)).isoformat())]
        assert c.execute("SELECT MAX(data) FROM otzyvy").fetchone()[0] == segodnya.isoformat()       # даты - от «сегодня»
        assert c.execute("SELECT COUNT(*) FROM otzyvy WHERE novyj = 1").fetchone()[0] > 0
        assert c.execute("SELECT COUNT(*) FROM otvety WHERE udalen_kogda IS NOT NULL").fetchone()[0] == 2
        assert c.execute("SELECT COUNT(*) FROM otzyvy WHERE nepodtverzhden = 1").fetchone()[0] == 2
        assert c.execute("SELECT COUNT(DISTINCT otzyv_id) FROM istoriya_otzyva WHERE posle_otveta = 1").fetchone()[0] == 8
        assert c.execute("SELECT COUNT(*) FROM razbor WHERE kopiya_upr LIKE '%napisal_snova%'").fetchone()[0] == 2
        assert c.execute("SELECT COUNT(*) FROM razbor WHERE pererazbor = 1").fetchone()[0] == 0          # всё разобрано
        assert c.execute("SELECT COUNT(*) FROM zadachi WHERE zakryl = 'ploshchadka'").fetchone()[0] >= 2
        pary = c.execute("SELECT avtor_id, COUNT(*) FROM otzyvy WHERE avtor_id IS NOT NULL GROUP BY 1").fetchall()
        assert sorted(pary) == [("demo-avtor-A", 2), ("demo-avtor-B", 2)]
        # темы похвалы из набора (demo_test.temy_pohvaly) - у каждого хорошего отзыва, «За что хвалят» не пустое
        horoshih, s_temami = c.execute("SELECT COUNT(*), COUNT(temy_pohvaly) FROM razbor WHERE put LIKE 'хороший%'").fetchone()
    nabor = json.loads(sborka.NABOR.read_text(encoding="utf-8"))
    v_nabore = sum(1 for z in nabor["otzyvy"] if z["demo_test"].get("temy_pohvaly"))
    assert itog["pohvala"]["zapisano"] == v_nabore > 0 and itog["pohvala"]["ne_horoshij"] == 0
    assert horoshih > 0 and s_temami == horoshih == v_nabore


def test_07_v_kliniki_json_tolko_test_clinic_v_nabore_60():
    """В kliniki.json одна клиника - Test Clinic; в наборе 60 отзывов. Названия клиник в текстах отзывов этот тест
    не проверяет."""
    konfig = json.loads((sborka.KOREN / "kabinet" / "kliniki.json").read_text(encoding="utf-8"))
    assert [k["nazvanie"] for k in konfig] == ["Test Clinic"]
    nabor = json.loads(sborka.NABOR.read_text(encoding="utf-8"))
    assert len(nabor["otzyvy"]) == 60
