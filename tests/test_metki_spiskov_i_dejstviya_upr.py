"""Метки списков, действия управляющего, плитки администратора, подпись «Ответить»,
«Открыть снова» и загрузка ответов площадки, меню и строки ссылок, «Все отзывы» администратора, блок старых, график,
служебные строки подсказки, проверка черновика."""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from kabinet import marshruty_kartochka, marshruty_upravlyayushchij, obshchee, otvety_ploshchadki, svodka

SEJCHAS = datetime(2026, 12, 10, 12, 0, tzinfo=obshchee.TZ)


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
    assert vojti(kl, 1, "администратор", PAROL_ADMIN).status_code == 303


def upr(kl):
    assert vojti(kl, 1, "управляющий", PAROL_UPRAV).status_code == 303


def soed(baza):
    conn = sqlite3.connect(str(baza))
    conn.row_factory = sqlite3.Row
    return closing(conn)


def zadacha(baza, oid) -> dict:
    with soed(baza) as conn:
        return dict(conn.execute("SELECT * FROM zadachi WHERE otzyv_id = ?", (oid,)).fetchone())


def stroka(t: str, oid: int) -> str:
    m = re.search(rf'<a class="stroka stroka-upr[^"]*" href="/otzyv/{oid}"[^>]*>(.*?)</a>', t, re.S)
    assert m, oid
    return m.group(1)


# ---------- «Автор написал новый отзыв» в строках всех списков и в карточке ----------

def test_s1_novyj_otzyv_avtora_vo_vseh_spiskah(kl, okruzhenie):
    baza = okruzhenie["baza"]
    pervyj = dobavit_zadachu(baza, avtor_id="A-77", data="2026-12-01", tekst="Первый отзыв автора")
    vtoroj = dobavit_zadachu(baza, avtor_id="A-77", data="2026-12-08", tekst="Второй отзыв автора")
    upr_vtoroj = dobavit_zadachu(baza, avtor_id="B-5", data="2026-12-02", tekst="Первый Б", status="otvechena",
                                 zakryl="администратор", opublikovano_kogda="2026-12-03T10:00:00+05:00")
    upr_novyj = dobavit_zadachu(baza, avtor_id="B-5", data="2026-12-09", tekst="Новый Б", komu="upravlyayushchij",
                                kopiya_upr='["grubost"]')
    metka = 's1-ser">Автор написал новый отзыв</span>'
    adm(kl)
    for adres in ("/spisok", "/otzyvy?period=vse"):
        t = kl.get(adres).text
        assert metka in stroka(t, vtoroj), adres
        assert "Автор написал новый отзыв" not in stroka(t, pervyj), adres
    assert "Автор написал новый отзыв" in kl.get(f"/otzyv/{vtoroj}").text
    upr(kl)
    t = kl.get("/upravlyayushchij").text
    assert metka in stroka(t[t.index('id="spisok-vnimanie"'):], upr_novyj)          # «Требует внимания»
    t = kl.get("/upravlyayushchij/vse?period=vse").text
    assert metka in stroka(t, upr_novyj) and metka in stroka(t, vtoroj)
    assert "Автор написал новый отзыв" not in stroka(t, upr_vtoroj)
    assert "Автор написал новый отзыв" in kl.get(f"/otzyv/{upr_novyj}").text


# ---------- действия управляющего не зависят от komu и статуса ----------

OTKRYTYE_STATUSY = ("otkryta", "korotkij_opublikovan", "peredana")
KOMU = ("administrator", "upravlyayushchij")


def _forma(t: str, action: str) -> bool:
    return f'action="{action}"' in t


@pytest.mark.parametrize("komu", KOMU)
@pytest.mark.parametrize("status", OTKRYTYE_STATUSY)
def test_s4_otkrytaya_zadacha_vse_dejstviya(kl, okruzhenie, komu, status):
    baza = okruzhenie["baza"]
    dop = {"korotkij": "Короткий", "korotkij_opublikovan_kogda": "2026-12-09T10:00:00+05:00"} \
        if status == "korotkij_opublikovan" else {}
    if status == "peredana":
        dop = {"peredal": "администратор", "peredano_kogda": "2026-12-09T10:00:00+05:00"}

    def nov(**p):
        return dobavit_zadachu(baza, komu=komu, status=status, data="2026-12-08", **dop, **p)
    upr(kl)
    oid = nov()
    t = kl.get(f"/otzyv/{oid}").text
    for action in (f"/upravlyayushchij/otzyv/{oid}/opublikoval", f"/otzyv/{oid}/izmenit",
                   f"/upravlyayushchij/otzyv/{oid}/peredat", f"/otzyv/{oid}/zametka", f"/otzyv/{oid}/obratilsya"):
        assert _forma(t, action), (komu, status, action)
    # каждое действие принимается
    assert kl.post(f"/otzyv/{oid}/izmenit", data={"tekst": "Правка управляющего"}).status_code == 303
    with soed(baza) as conn:
        assert conn.execute("SELECT tekst_admin FROM otvety WHERE otzyv_id = ?", (oid,)).fetchone()[0] == "Правка управляющего"
    assert kl.post(f"/otzyv/{oid}/zametka", data={"tekst": "Заметка"}).status_code == 303
    assert kl.post(f"/otzyv/{oid}/obratilsya", data={"obratilsya": "da", "itog": "Позвонил"}).status_code == 303
    assert zadacha(baza, oid)["obratilsya"] == "da"
    assert kl.post(f"/upravlyayushchij/otzyv/{oid}/prosmotreno", data={"zametka": ""}).status_code == 303
    assert zadacha(baza, oid)["upr_videl"]
    p = nov()
    assert kl.post(f"/upravlyayushchij/otzyv/{p}/peredat", data={"kommentarij": ""}).status_code == 303
    assert zadacha(baza, p)["komu"] == "administrator" and zadacha(baza, p)["peredal"] == "управляющий"
    o = nov()
    assert kl.post(f"/upravlyayushchij/otzyv/{o}/opublikoval", data={"status_bylo": status}).status_code == 303
    assert zadacha(baza, o)["status"] != status
    # «Закрыть без ответа» - отзыв «не про нас» без черновика
    b = nov(put="не про нас", ne_pro_nas=1, otvet="")
    assert "Закрыть без ответа</button>" in kl.get(f"/otzyv/{b}").text, (komu, status)
    assert kl.post(f"/otzyv/{b}/otvet-ne-nuzhen").status_code == 303
    assert zadacha(baza, b)["status"] == "otvechena" and zadacha(baza, b)["zakryl"] == obshchee.ZAKRYL_NE_NUZHEN


@pytest.mark.parametrize("komu", KOMU)
def test_s4_zakrytaya_zadacha_otkryt_snova_peredat_proverit(kl, okruzhenie, komu):
    baza = okruzhenie["baza"]

    def nov():
        return dobavit_zadachu(baza, komu=komu, status="otvechena", zakryl="администратор", data="2026-12-08",
                               zakryto="2026-12-09T10:00:00+05:00", opublikovano_kogda="2026-12-09T10:00:00+05:00",
                               kopiya_upr='["grubost"]')
    upr(kl)
    oid = nov()
    t = kl.get(f"/otzyv/{oid}").text
    for action in (f"/upravlyayushchij/otzyv/{oid}/otkryt-snova", f"/upravlyayushchij/otzyv/{oid}/peredat",
                   f"/otzyv/{oid}/zametka", f"/otzyv/{oid}/obratilsya", f"/upravlyayushchij/otzyv/{oid}/prosmotreno"):
        assert _forma(t, action), (komu, action)
    assert kl.post(f"/upravlyayushchij/otzyv/{oid}/prosmotreno", data={"zametka": "ок"}).status_code == 303
    assert zadacha(baza, oid)["upr_razobrano"]
    assert kl.post(f"/upravlyayushchij/otzyv/{oid}/otkryt-snova", data={"status_bylo": "otvechena"}).status_code == 303
    assert (zadacha(baza, oid)["status"], zadacha(baza, oid)["komu"]) == ("otkryta", "upravlyayushchij")
    p = nov()
    assert kl.post(f"/upravlyayushchij/otzyv/{p}/peredat", data={"kommentarij": "посмотрите"}).status_code == 303
    assert (zadacha(baza, p)["status"], zadacha(baza, p)["komu"]) == ("otkryta", "administrator")


# ---------- «из них управляющий N» - только при N > 0 ----------

def test_s5_iz_nih_upravlyayushchij_tolko_esli_est(kl, okruzhenie):
    baza = okruzhenie["baza"]
    dobavit_zadachu(baza, data="2026-12-09", srok="2026-12-11T23:59:00+05:00", status="otvechena", zakryl="администратор",
                    zakryto="2026-12-09T12:00:00+05:00", opublikovano_kogda="2026-12-09T12:00:00+05:00")
    adm(kl)
    t = kl.get("/spisok").text
    assert "из них управляющий" not in t
    staryj = dobavit_zadachu(baza, data="2026-10-01", staryj=1, novyj=0, status="otvechena", zakryl="управляющий",
                             zakryto="2026-12-09T13:00:00+05:00", opublikovano_kogda="2026-12-09T13:00:00+05:00")
    t = kl.get("/spisok").text
    assert 'из них управляющий <span data-chislo="starye-upr">1</span>' in t and 'data-chislo="novye-upr"' not in t
    with soed(baza) as conn:
        n = svodka.rabota_za_nedelyu(conn, 1)
    assert staryj in [s["otzyv_id"] for s in n["starye_otzyvy"]] and n["starye_upravlyayushchij"] == 1


# ---------- подпись «Ответить» по частям ----------

def test_s6_chasti_razbivki_poryadok_i_odin_raz():
    e = lambda i, **p: {"otzyv_id": i, **p}
    d = {"opasnye": [e(1), e(2, peredan=True)],
         "zadachi_upr": [e(3, kody=["grubost"]), e(4, kody=["rukovodstvo"]), e(5, kody=["grubost", "rukovodstvo"]),
                         e(6, kody=[], otkryt_snova=True), e(7, kody=["rukovodstvo"], otkryt_snova=True)],
         "pomoshch_seychas": [e(8), e(3)], "peredany_admin": [e(9), e(1)]}
    chasti = marshruty_upravlyayushchij.chasti_razbivki(d)
    # пять частей в заданном порядке; срочные и переданные администратору опасные не входят
    assert chasti == [("опасных", 1), ("грубость", 2), ("просят руководство", 2), ("переданы вам администратором", 1),
                      ("открыты снова", 1)]
    assert sum(n for _, n in chasti) == 7                                       # каждый отзыв - один раз
    d["opasnye"] = []
    assert marshruty_upravlyayushchij._razbivka_otvetit(d).startswith("грубость: 2 · просят руководство: 2")


def test_s6_na_ekrane_summa_ravna_otvetit(kl, okruzhenie):
    baza = okruzhenie["baza"]
    dobavit_zadachu(baza, komu="upravlyayushchij", opasnyj='["vred"]', kopiya_upr='["opasnyj"]', data="2026-12-09")
    for kod in ("grubost", "rukovodstvo"):          # копия управляющему: задача у него, маршрут разбора - администратор
        oid = dobavit_zadachu(baza, komu="upravlyayushchij", kopiya_upr=f'["{kod}"]', data="2026-12-09")
        with soed(baza) as conn, conn:
            conn.execute("UPDATE razbor SET komu = 'administrator' WHERE otzyv_id = ?", (oid,))
    snova = dobavit_zadachu(baza, status="otvechena", zakryl="администратор", data="2026-12-05",
                            zakryto="2026-12-06T10:00:00+05:00", opublikovano_kogda="2026-12-06T10:00:00+05:00")
    upr(kl)
    assert kl.post(f"/upravlyayushchij/otzyv/{snova}/otkryt-snova", data={"status_bylo": "otvechena"}).status_code == 303
    t = kl.get("/upravlyayushchij").text
    podpis = re.search(r'<p class="podpis-mut razbivka">([^<]+)</p>', t).group(1)
    assert podpis == "опасных: 1 · грубость: 1 · просят руководство: 1 · открыты снова: 1"
    chislo = int(re.search(r'data-razdel="otvetit">[^<]*<span class="ssylka-chislo">(\d+)</span>', t).group(1))
    assert chislo == sum(int(n) for n in re.findall(r": (\d+)", podpis)) == 4
    assert "Жалоба на сотрудника" not in t and "Грубость" in t


# ---------- открытую снова задачу закрывает только новый ответ на площадке ----------

def _otvet_pl(baza, oid, tekst, data="2026-12-07"):
    with soed(baza) as conn, conn:
        conn.execute("UPDATE otvety SET pl_tekst = ?, pl_data = ? WHERE otzyv_id = ?", (tekst, data, oid))


def _primenit(baza, oid) -> str:
    with soed(baza) as conn, conn:
        return otvety_ploshchadki.primenit_k_zadache(conn, oid)


def test_s7_prezhnij_otvet_ne_zakryvaet_novyj_zakryvaet(kl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, status="otvechena", zakryl="ploshchadka", data="2026-12-05", pl_tekst="Спасибо за отзыв",
                          pl_data="2026-12-06", zakryto="2026-12-06T00:00:00+05:00",
                          opublikovano_kogda="2026-12-06T00:00:00+05:00")
    upr(kl)
    assert kl.post(f"/upravlyayushchij/otzyv/{oid}/otkryt-snova", data={"status_bylo": "otvechena"}).status_code == 303
    with soed(baza) as conn:
        zap = conn.execute("SELECT stalo FROM zhurnal WHERE otzyv_id = ? AND pole = ?",
                           (oid, otvety_ploshchadki.PL_TEKST_PRI_OTKRYTII)).fetchall()
    assert [r[0] for r in zap] == ["Спасибо за отзыв"]
    assert _primenit(baza, oid) == "nichego" and zadacha(baza, oid)["status"] == "otkryta"
    _otvet_pl(baza, oid, "спасибо  за ОТЗЫВ!")                  # тот же текст (регистр, знаки) - не новый
    assert _primenit(baza, oid) == "nichego" and zadacha(baza, oid)["status"] == "otkryta"
    _otvet_pl(baza, oid, "Спасибо за отзыв. Мы разобрались и связались с вами", "2026-12-10")
    assert _primenit(baza, oid) == "zakryta" and zadacha(baza, oid)["status"] == "otvechena"


def test_s7_bez_otveta_pri_otkrytii_lyuboj_otvet_zakryvaet(kl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, status="otvechena", zakryl=obshchee.ZAKRYL_NE_NUZHEN, data="2026-12-05",
                          zakryto="2026-12-06T00:00:00+05:00")
    upr(kl)
    kl.post(f"/upravlyayushchij/otzyv/{oid}/otkryt-snova", data={"status_bylo": "otvechena"})
    assert zadacha(baza, oid)["status"] == "otkryta"
    _otvet_pl(baza, oid, "Ответ клиники", "2026-12-10")
    assert _primenit(baza, oid) == "zakryta"


def test_s7_tot_zhe_otvet():
    t = otvety_ploshchadki.tot_zhe_otvet
    assert t("Спасибо за отзыв", "спасибо за отзыв!") and t("Спасибо за отзыв, мы…", "Спасибо за отзыв, мы разберёмся")
    assert not t("Спасибо за отзыв", "Спасибо за отзыв, мы разберёмся") and not t("", "Ответ") and not t("Ответ", "")


# ---------- меню, строка ссылок управляющего, «Все отзывы» администратора ----------

def test_f12_glavnaya_upravlyayushchego(kl, okruzhenie):
    baza = okruzhenie["baza"]
    dobavit_zadachu(baza, komu="upravlyayushchij", kopiya_upr='["grubost"]', data="2026-12-09")
    upr(kl)
    t = kl.get("/upravlyayushchij").text
    menyu = re.search(r'<nav class="polosa-menyu".*?</nav>', t, re.S).group(0)
    assert re.findall(r">([^<>]+)</a>", menyu) == ["Главная", "Все отзывы"]
    nav = t[t.index('id="ssylki-razdelov"'):t.index("</nav>", t.index('id="ssylki-razdelov"'))]
    assert 'href="#spisok-vnimanie" data-razdel="vnimanie">Требует вашего внимания' in nav
    assert 'data-razdel="prosrocheno-admin"' in nav and 'data-razdel="zhaloby"' in nav
    vnim = int(re.search(r'data-razdel="vnimanie">[^<]*<span class="ssylka-chislo">(\d+)', nav).group(1))
    assert vnim == 1 and "Посмотреть все отзывы" not in t


def test_f11_vse_otzyvy_administratora(kl, okruzhenie):
    baza = okruzhenie["baza"]
    moj = dobavit_zadachu(baza, tekst="МОЙ ответ", data="2026-12-08", status="otvechena", zakryl="администратор",
                          opublikovano_kogda="2026-12-09T10:00:00+05:00")
    chuzhoj = dobavit_zadachu(baza, tekst="ОТВЕТ управляющего", data="2026-12-08", status="otvechena", zakryl="управляющий",
                              opublikovano_kogda="2026-12-09T10:00:00+05:00")
    otkr = dobavit_zadachu(baza, tekst="ОТКРЫТЫЙ", data="2026-12-08")
    adm(kl)
    t = kl.get("/spisok").text
    menyu = re.search(r'<nav class="polosa-menyu".*?</nav>', t, re.S).group(0)
    assert re.findall(r">([^<>]+)</a>", menyu) == ["Главная", "Все отзывы"]
    for staryj, novyj in (("/otvechennye", "/otzyvy?moi=1"),
                          ("/otvechennye?period=nedelya", "/otzyvy?moi=1&period=nedelya"),
                          ("/otvechennye?period=vse&q=%D0%B0", "/otzyvy?moi=1&period=vse&q=%D0%B0"),
                          ("/otvechennye?s=2026-12-01&po=2026-12-09", "/otzyvy?moi=1&s=2026-12-01&po=2026-12-09")):
        r = kl.get(staryj)
        assert r.status_code == 303 and r.headers["location"] == novyj, staryj
    t = kl.get("/otzyvy?moi=1&period=vse").text
    assert f'href="/otzyv/{moj}"' in t and f'href="/otzyv/{chuzhoj}"' not in t and f'href="/otzyv/{otkr}"' not in t
    assert 'id="tolko-moi" checked' in t and "Сбросить" in t
    t = kl.get("/otzyvy?period=vse").text
    assert all(f'href="/otzyv/{i}"' in t for i in (moj, chuzhoj, otkr))
    knopki = re.findall(r'<a class="b(?: main)?" href="/otzyvy\?period=(\w+)"[^>]*>([^<]+)</a>', t)
    assert knopki == [("nedelya", "Неделя"), ("mesyac", "Месяц"), ("kvartal", "Квартал"), ("god", "Год"), ("vse", "Всё время")]
    assert 'href="/otzyvy?period=nedelya&amp;moi=1"' in kl.get("/otzyvy?moi=1").text      # кнопки помнят переключатель
    t = kl.get("/otzyvy?period=nedelya").text
    assert "С 04.12.2026 по 10.12.2026" in t
    upr(kl)
    r = kl.get("/otvechennye")                                             # у управляющего - тоже перевод, в его «Все отзывы»
    assert r.status_code == 303 and r.headers["location"] == "/upravlyayushchij/vse"
    assert "Только мои ответы" not in kl.get("/upravlyayushchij/vse").text


# ---------- строка ссылок администратора ----------

def test_7g_stroka_ssylok_administratora(kl, okruzhenie):
    baza = okruzhenie["baza"]
    pomoshch = dobavit_zadachu(baza, pomoshch_seychas=1, srok="2026-12-10T23:59:00+05:00", data="2026-12-10")
    dobavit_zadachu(baza, data="2026-12-01", srok="2026-12-03T23:59:59+05:00")
    adm(kl)
    t = kl.get("/spisok").text
    nav = t[t.index('id="ssylki-razdelov"'):t.index("</nav>", t.index('id="ssylki-razdelov"'))]
    kody = re.findall(r'data-razdel="([^"]+)"', nav)
    assert kody == ["pomoshch", "prosrocheno", "novye", "ot-upravlyayushchego", "idet-razbor"]
    assert 'class="ssylka-razdela krasnaya" href="#spisok-pomoshch"' in nav
    assert '<span class="ssylka-razdela nol" data-razdel="ot-upravlyayushchego">' in nav and 'href="#spisok-ot-upravlyayushchego"' not in nav
    assert "Нужна срочная помощь" in nav and "Ждёт полного ответа" in nav
    assert t.index('id="ssylki-razdelov"') < t.index("За неделю") and "yakor.js" in t
    assert pomoshch and not re.search(r'id="spisok-pomoshch"[^>]*>\s*<details open', t)        # разделы свёрнуты


# ---------- блок старых ----------

def test_f9_staryh_odna_stroka(kl, okruzhenie):
    baza = okruzhenie["baza"]
    for i in range(7):
        dobavit_zadachu(baza, tekst=f"СТАРЫЙ {i}", staryj=1, novyj=0, data=f"2026-10-0{i + 1}")
    adm(kl)
    vid = re.sub(r"<[^>]+>", "", kl.get("/spisok").text)
    assert "Старых без ответа: 7" in vid and "из них в работе" not in vid and "Сегодня взято" not in vid
    assert "Взять ещё 5" in vid and "это предел" not in vid


# ---------- график «Отзывы по неделям» - три части, «Отвечено» = плитке ----------

def test_13_grafik_tri_chasti(kl, okruzhenie):
    baza = okruzhenie["baza"]
    dobavit_zadachu(baza, data="2026-12-08", status="otvechena", zakryl="администратор",
                    opublikovano_kogda="2026-12-09T10:00:00+05:00")
    dobavit_zadachu(baza, data="2026-12-08", status="korotkij_opublikovan", korotkij="Коротко",
                    korotkij_opublikovan_kogda="2026-12-09T10:00:00+05:00")
    dobavit_zadachu(baza, data="2026-12-08", status="otvechena", zakryl=obshchee.ZAKRYL_NE_NUZHEN,
                    zakryto="2026-12-09T10:00:00+05:00")
    dobavit_zadachu(baza, data="2026-12-08")
    with soed(baza) as conn:
        d = svodka.za_period(conn, 1, "mesyac")
    it = {k: sum(n[k] for n in d["nedeli"]) for k in ("otvecheno", "zakryto", "bez_otveta")}
    ohv = d["merila"]["ohvat"]
    assert it["otvecheno"] == ohv["plohie"]["x"] + ohv["horoshie"]["x"]
    assert (it["zakryto"], it["bez_otveta"]) == (1, 1)
    upr(kl)
    t = kl.get("/upravlyayushchij").text
    assert f'<span class="kv kv-o"></span>Отвечено — {it["otvecheno"]}</span>' in t
    assert '<span class="kv kv-z"></span>Закрыто без ответа — 1</span>' in t
    assert '<span class="kv kv-b"></span>Без ответа — 1</span>' in t and "Ждёт полного ответа — " not in t


# ---------- служебные части подсказки «Что писать» не показываются ----------

def test_14_podskazka_bez_sluzhebnogo():
    b = marshruty_kartochka.bez_sluzhebnogo
    assert b("сверить чек; взяли за несделанное — тоже сюда") == "сверить чек"
    assert b("попросить у врача объяснение; сюда же «приём скомкали» (меньше минуты)") == "попросить у врача объяснение"
    assert b("без задачи — статистика") == ""


# ---------- проверка черновика и подсказка опасного ----------

def test_15_proverka_chernovika():
    kody, frazy = marshruty_kartochka.proverit_chernovik(
        "Мы передали ваш отзыв управляющему, главный врач уже сделал выводы, передадим руководству.")
    assert kody == ["uzhe", "dolzhnost"] and "передали" in frazy and "передадим" in frazy
    assert "управляющему" in frazy and "главный врач" in frazy
    assert marshruty_kartochka.proverit_chernovik("Нам жаль. Мы разберёмся в ситуации лично.") == ([], [])
    assert "«мы разберёмся в ситуации лично»" in marshruty_kartochka.PRAVILA_OPASNYJ[0]
    assert all("передали" not in p for p in marshruty_kartochka.PRAVILA_OPASNYJ)


def test_15_v_kartochke_krasnym(kl, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"], otvet="Нам жаль. Ваш отзыв передали директору клиники.", data="2026-12-09")
    adm(kl)
    t = kl.get(f"/otzyv/{oid}").text
    blok = t[t.index('class="narusheniya-chernovika"'):]
    blok = blok[:blok.index("</div>")]
    assert "написано «уже сделали»" in blok and "названа должность" in blok and "передали" in blok and "директору" in blok
