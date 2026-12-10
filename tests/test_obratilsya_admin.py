"""«Все отзывы клиники» администратора с поиском, карточка любого отзыва для чтения и «Обратился» у администратора,
заметки по отзыву, передача туда-обратно с историей в заметках."""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from kabinet import obshchee

KLINIKA_A, KLINIKA_B = 1, 2
SEJCHAS = datetime(2026, 12, 1, 12, 0, tzinfo=obshchee.TZ)
OPUB = {"status": "otvechena", "opublikovano_kogda": "2026-11-30T10:00:00+05:00"}
KOD = re.compile(r"\b[a-z]+_[a-z_]+\b")


@pytest.fixture
def kl(okruzhenie, monkeypatch):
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


def adm(kl):
    assert vojti(kl, KLINIKA_A, "администратор", PAROL_ADMIN).status_code == 303


def upr(kl):
    assert vojti(kl, KLINIKA_A, "управляющий", PAROL_UPRAV).status_code == 303


def avtor(imya):
    return json.dumps({"автор": imya}, ensure_ascii=False)


def nabor(baza):
    return {
        "ADM": dobavit_zadachu(baza, tekst="ADM обычный отзыв администратора", data="2026-11-20", syroe=avtor("Пётр Сидоров")),
        "OPAS": dobavit_zadachu(baza, komu="upravlyayushchij", tekst="OPAS опасный у управляющего", data="2026-11-28",
                                opasnyj='["vred"]', syroe=avtor("Анна Иванова")),
        "GRUB": dobavit_zadachu(baza, komu="upravlyayushchij", tekst="GRUB грубость в регистратуре", data="2026-11-25",
                                temy_nazvaniya='["grubost"]'),
        "OTV": dobavit_zadachu(baza, tekst="OTV уже отвеченный", data="2026-11-10", **OPUB),
        "HOR": dobavit_zadachu(baza, put="хороший", zvezd=5, tekst="HOR спасибо всё отлично", data="2026-11-29"),
        "CHUZH": dobavit_zadachu(baza, klinika_id=KLINIKA_B, tekst="CHUZH чужая клиника", komu="upravlyayushchij"),
    }


# ---------- 1. «Все отзывы клиники» ----------

def test_01_vse_otzyvy_kliniki_lyuboj_status_novye_sverhu(kl, okruzhenie):
    i = nabor(okruzhenie["baza"])
    adm(kl)
    r = kl.get("/otzyvy")
    assert r.status_code == 200
    t = r.text
    # «Без ответа» (плохие, потом хорошие), «Отвеченные»; внутри - по дате отзыва, новые сверху
    poryadok = [t.index(m) for m in ("OPAS", "GRUB", "ADM", "HOR", "OTV")]
    assert poryadok == sorted(poryadok)
    assert "CHUZH" not in t
    for k in ("OPAS", "GRUB", "ADM", "OTV", "HOR"):
        assert f'href="/otzyv/{i[k]}"' in t
    assert "Анна Иванова" in t and "Пётр Сидоров" in t                               # имя автора, если есть
    assert "У управляющего" in t and "Отвечено" in t                                 # чей отзыв - словами
    assert not KOD.search(re.sub(r"<[^>]+>", " ", t)), KOD.search(re.sub(r"<[^>]+>", " ", t))
    assert 'href="/otzyvy"' in kl.get("/spisok").text                               # ссылка в шапке
    upr(kl)
    assert kl.get("/otzyvy").status_code == 403


def test_02_poisk_po_imeni_i_slovam_bez_registra(kl, okruzhenie):
    nabor(okruzhenie["baza"])
    adm(kl)
    t = kl.get("/otzyvy", params={"q": "анна иванова"}).text
    assert "OPAS" in t and "ADM" not in t and "GRUB" not in t
    t = kl.get("/otzyvy", params={"q": "ПЕТР"}).text                                  # ё/е и регистр не мешают
    assert "ADM" in t and "OPAS" not in t
    t = kl.get("/otzyvy", params={"q": "РЕГИСТРАТУРЕ"}).text                          # слова отзыва
    assert "GRUB" in t and "ADM" not in t
    t = kl.get("/otzyvy", params={"q": "chuzh"}).text                                 # чужая клиника не ищется
    assert "CHUZH" not in t and "Ничего не найдено" in t
    assert 'value="chuzh"' in t


# ---------- 2. карточка любого отзыва и «Обратился» у администратора ----------

def test_03_kartochka_upravlyayushchego_tolko_chtenie(kl, okruzhenie):
    i = nabor(okruzhenie["baza"])
    adm(kl)
    for k in ("OPAS", "GRUB", "OTV"):
        r = kl.get(f"/otzyv/{i[k]}")
        assert r.status_code == 200, k
        t = r.text
        assert "data-izmenit" not in t and f'action="/otzyv/{i[k]}/izmenit"' not in t
        assert f'action="/otzyv/{i[k]}/opublikoval"' not in t and f'action="/otzyv/{i[k]}/peredat"' not in t
        assert "/upravlyayushchij/otzyv/" not in t
        assert f'action="/otzyv/{i[k]}/obratilsya"' in t                         # плохие/опасные - форма всегда
    assert "только просмотр" in kl.get(f"/otzyv/{i['OPAS']}").text
    # своя задача администратора - как раньше, с действиями
    t = kl.get(f"/otzyv/{i['ADM']}").text
    assert "data-izmenit" in t and f'action="/otzyv/{i["ADM"]}/opublikoval"' in t
    assert "только просмотр" not in t
    # хороший без текста «если пациент обратится» - формы нет
    assert f'action="/otzyv/{i["HOR"]}/obratilsya"' not in kl.get(f"/otzyv/{i['HOR']}").text
    # действия над задачей управляющего администратору по-прежнему закрыты
    for deistvie, dannye in (("izmenit", {"tekst": "x"}), ("opublikoval", {}), ("peredat", {"kommentarij": "x"})):
        assert kl.post(f"/otzyv/{i['OPAS']}/{deistvie}", data=dannye).status_code == 404
    assert kl.get(f"/otzyv/{i['CHUZH']}").status_code == 404


def test_04_obratilsya_administrator_u_lyubogo(kl, okruzhenie):
    baza = okruzhenie["baza"]
    i = nabor(baza)
    adm(kl)
    for k in ("OPAS", "GRUB", "OTV", "HOR"):
        r = kl.post(f"/otzyv/{i[k]}/obratilsya", data={"obratilsya": "da", "itog": f"итог {k}"})
        assert r.status_code == 303 and r.headers["location"] == f"/otzyv/{i[k]}?sohraneno=itog#obratilsya", k
        with closing(sqlite3.connect(str(baza))) as conn:
            assert conn.execute("SELECT obratilsya, itog_obrashcheniya FROM zadachi WHERE otzyv_id = ?",
                                (i[k],)).fetchone() == ("da", f"итог {k}")
    assert "итог OPAS" in kl.get(f"/otzyv/{i['OPAS']}").text
    assert kl.post(f"/otzyv/{i['CHUZH']}/obratilsya", data={"obratilsya": "da", "itog": ""}).status_code == 404
    assert kl.post(f"/otzyv/{i['OPAS']}/obratilsya", data={"obratilsya": "xx"}).status_code == 400


# ---------- 3. у управляющего «Обратился» остаётся ----------

def test_05_upravlyayushchij_obratilsya_ostaetsya(kl, okruzhenie):
    i = nabor(okruzhenie["baza"])
    upr(kl)
    for k in ("OPAS", "ADM"):
        t = kl.get(f"/otzyv/{i[k]}").text
        assert f'action="/otzyv/{i[k]}/obratilsya"' in t
        assert kl.post(f"/otzyv/{i[k]}/obratilsya", data={"obratilsya": "net", "itog": "нет"}).status_code == 303
    assert "data-izmenit" in kl.get(f"/otzyv/{i['OPAS']}").text                     # управляющий может всё сам


# ---------- 4. заметки ----------

def test_06_zametki_obe_roli_vidyat_drug_druga(kl, okruzhenie):
    i = nabor(okruzhenie["baza"])
    adm(kl)
    r = kl.post(f"/otzyv/{i['OPAS']}/zametka", data={"tekst": "Это Анна, была 15.11 у <b>Иванова</b>"})
    assert r.status_code == 303 and r.headers["location"].startswith(f"/otzyv/{i['OPAS']}")
    upr(kl)
    assert kl.post(f"/otzyv/{i['OPAS']}/zametka", data={"tekst": "Позвонил, договорились"}).status_code == 303
    t = kl.get(f"/otzyv/{i['OPAS']}").text
    assert "Это Анна, была 15.11 у &lt;b&gt;Иванова&lt;/b&gt;" in t and "<b>Иванова</b>" not in t   # экранировано
    assert t.index("Это Анна") < t.index("Позвонил, договорились")                     # новые снизу
    assert "Администратор, 01.12.2026 12:00" in t and "Управляющий, 01.12.2026 12:00" in t
    adm(kl)
    assert "Позвонил, договорились" in kl.get(f"/otzyv/{i['OPAS']}").text
    # своя задача администратора и отвеченная - тоже
    assert kl.post(f"/otzyv/{i['OTV']}/zametka", data={"tekst": "заметка"}).status_code == 303


def test_07_zametki_oshibki(kl, okruzhenie):
    baza = okruzhenie["baza"]
    i = nabor(baza)
    for vhod in (adm, upr):
        vhod(kl)
        assert kl.post(f"/otzyv/{i['CHUZH']}/zametka", data={"tekst": "x"}).status_code == 404
        assert kl.post(f"/otzyv/{i['OPAS']}/zametka", data={"tekst": "   "}).status_code == 400
        assert kl.post(f"/otzyv/{i['OPAS']}/zametka", data={"tekst": "я" * 2001}).status_code == 400
        assert kl.post(f"/otzyv/{i['OPAS']}/zametka", data={"tekst": "я" * 2000}).status_code == 303
        assert kl.post("/otzyv/999999/zametka", data={"tekst": "x"}).status_code == 404
    with closing(sqlite3.connect(str(baza))) as conn:
        assert conn.execute("SELECT COUNT(*) FROM zametki").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM zametki WHERE klinika_id = ?", (KLINIKA_B,)).fetchone()[0] == 0


def test_08_razobral_zametka_ne_tronuta(kl, okruzhenie):
    """Прежняя внутренняя заметка управляющего при «Разобрал» живёт отдельно (zadachi.upr_zametka)."""
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, kopiya_upr='["lechenie"]', tekst="Лечение РАЗ", **OPUB)
    upr(kl)
    assert kl.post(f"/upravlyayushchij/otzyv/{oid}/razobral", data={"zametka": "заметка разбора"}).status_code == 303
    assert kl.post(f"/otzyv/{oid}/zametka", data={"tekst": "заметка ленты"}).status_code == 303
    with closing(sqlite3.connect(str(baza))) as conn:
        assert conn.execute("SELECT upr_zametka FROM zadachi WHERE otzyv_id = ?", (oid,)).fetchone()[0] == "заметка разбора"
        assert [r[0] for r in conn.execute("SELECT tekst FROM zametki WHERE otzyv_id = ?", (oid,))] == ["заметка ленты"]


# ---------- 5. передача туда-обратно ----------

def test_09_peredacha_tuda_obratno(kl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Туда-обратно ТО", opasnyj='["vred"]')

    def sostoyanie():
        with closing(sqlite3.connect(str(baza))) as conn:
            return conn.execute("SELECT komu, status, peredal FROM zadachi WHERE otzyv_id = ?", (oid,)).fetchone()

    upr(kl)
    assert kl.post(f"/upravlyayushchij/otzyv/{oid}/peredat", data={"kommentarij": "Первый: ответьте сами"}).status_code == 303
    assert sostoyanie() == ("administrator", "otkryta", "управляющий")
    adm(kl)
    assert kl.post(f"/otzyv/{oid}/peredat", data={"kommentarij": "Второй: нужна ваша помощь"}).status_code == 303
    assert sostoyanie() == ("administrator", "peredana", "администратор")              # у управляющего
    upr(kl)
    assert kl.post(f"/upravlyayushchij/otzyv/{oid}/peredat", data={"kommentarij": "Третий: вот как ответить"}).status_code == 303
    assert sostoyanie() == ("administrator", "otkryta", "управляющий")                 # снова у администратора
    with closing(sqlite3.connect(str(baza))) as conn:
        lenta = conn.execute("SELECT rol, vid, tekst FROM zametki WHERE otzyv_id = ? ORDER BY id", (oid,)).fetchall()
    assert lenta == [("upravlyayushchij", "administratoru", "Первый: ответьте сами"),
                     ("administrator", "upravlyayushchemu", "Второй: нужна ваша помощь"),
                     ("upravlyayushchij", "administratoru", "Третий: вот как ответить")]
    adm(kl)
    t = kl.get(f"/otzyv/{oid}").text
    lenta_html = t[t.index('id="zametki"'):]
    assert lenta_html.index("Первый") < lenta_html.index("Второй") < lenta_html.index("Третий")
    assert "передал администратору" in t and "передал управляющему" in t
    assert "administratoru" not in t and "upravlyayushchemu" not in t                  # коды наружу не идут
    assert f'action="/otzyv/{oid}/opublikoval"' in t                                   # задача у администратора


def test_10_massovaya_peredacha_pishet_v_lentu(kl, okruzhenie):
    baza = okruzhenie["baza"]
    a = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Масс А")
    b = dobavit_zadachu(baza, tekst="Масс Б")
    upr(kl)
    r = kl.post("/upravlyayushchij/peredat-neskolko", data={"otzyv_id": [str(a), str(b)], "kommentarij": "Общий"})
    assert r.status_code == 303
    with closing(sqlite3.connect(str(baza))) as conn:
        assert sorted(conn.execute("SELECT otzyv_id, vid, tekst FROM zametki").fetchall()) == [
            (a, "administratoru", "Общий"), (b, "administratoru", "Общий")]
