"""План 02-03, задача 1: период (30 / 90 / 365 дней), итоги, «На что жалуются», «Кто уходит и почему»."""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from datetime import date, datetime

import pytest

from conftest import PAROL_ADMIN, PAROL_UPRAV, vojti
from kabinet import baza as modul_bazy
from kabinet import importer, nastrojki, obshchee, svodka
from svodka_pomoshch import SEGODNYA_TEKST, novaya_baza, otzyv, soedinenie

SEGODNYA = date.fromisoformat(SEGODNYA_TEKST)       # 2026-12-10
DALEKO = datetime(2028, 3, 10, 12, 0, tzinfo=obshchee.TZ)    # данные заготовок клиник из tests/dannye (ноябрь 2026) сюда не попадают


@pytest.fixture
def bd(tmp_path):
    return novaya_baza(tmp_path)


def za(baza, kod="mesyac", klinika=1):
    with soedinenie(baza) as conn:
        return svodka.za_period(conn, klinika, kod, SEGODNYA)


def test_01_granicy_periodov_v_dnyah(bd):
    assert [p[0] for p in svodka.PERIODY] == ["mesyac", "kvartal", "god"]        # недели нет
    r = {k: za(bd, k) for k in ("mesyac", "kvartal", "god")}
    # N дней - ровно N календарных дней, сегодня включительно (было N + 1)
    assert (r["mesyac"]["nachalo"], r["kvartal"]["nachalo"], r["god"]["nachalo"]) == ("2026-11-11", "2026-09-12", "2025-12-11")
    for x in r.values():
        assert (SEGODNYA - date.fromisoformat(x["nachalo"])).days + 1 == x["dnej"]
    assert all(x["konec"] == SEGODNYA_TEKST for x in r.values())
    assert [x["dnej"] for x in r.values()] == [30, 90, 365]


@pytest.mark.parametrize("kod", ["nedelya", "", None, "MESYAC", "mesyac; DROP TABLE otzyvy"])
def test_02_neizvestnyj_period_eto_mesyac(bd, kod):
    r = za(bd, kod)
    assert r["kod"] == "mesyac" and r["nachalo"] == "2026-11-11"        # 30 дней (M-6)
    assert [p["vybran"] for p in r["periody"]] == [True, False, False]


def test_03_chisla_za_period_i_granicy(bd):
    otzyv(bd, "2026-12-10")                                  # сегодня - входит
    otzyv(bd, "2026-12-05", put="плохой — ОПАСНЫЙ", komu="upravlyayushchij")
    otzyv(bd, "2026-11-20", put="хороший", zvezd=5)
    # границы - ровно 30 / 90 / 365 дней, сегодня включительно
    otzyv(bd, "2026-11-11")                                  # ровно начало месяца (30-й день) - входит
    otzyv(bd, "2026-11-10")                                  # 31-й день - только квартал
    otzyv(bd, "2026-12-11")                                  # завтра - не входит никуда
    otzyv(bd, "2026-09-12", put="хороший", zvezd=4)          # ровно начало квартала
    otzyv(bd, "2026-09-11", put="хороший", zvezd=4)          # на день раньше - только год
    otzyv(bd, "2025-12-11")                                  # ровно начало года (365-й день)
    otzyv(bd, "2025-12-10")                                  # 366-й день - никуда
    otzyv(bd, "2026-12-05", klinika_id=2)                    # чужая клиника
    m, k, g = (za(bd, x) for x in ("mesyac", "kvartal", "god"))
    assert (m["vsego"], m["plohih"], m["dolya_plohih"]) == (4, 3, 75)
    assert (k["vsego"], k["plohih"], k["dolya_plohih"]) == (6, 4, 67)
    assert (g["vsego"], g["plohih"], g["dolya_plohih"]) == (8, 5, 63)


def test_04_net_otzyvov_dolya_none(bd):
    r = za(bd)
    assert (r["vsego"], r["plohih"], r["dolya_plohih"]) == (0, 0, None)
    assert r["temy"] == [] and r["ushli"]["vsego"] == 0


def test_05_temy_po_glavnoj_cifry_i_polosy(bd):
    for _ in range(3):
        otzyv(bd, "2026-12-01", temy=["ochered", "zapis"], nazvaniya=["Очередь", "Запись"])
    otzyv(bd, "2026-12-02", temy=["kachestvo"], nazvaniya=["Качество"])
    otzyv(bd, "2026-12-03", temy=["kachestvo"], nazvaniya=["Качество"])
    otzyv(bd, "2026-12-04", temy=["zapis"], nazvaniya=["Запись"])
    otzyv(bd, "2026-12-05")                                          # тем нет
    otzyv(bd, "2026-12-05", put="хороший", zvezd=5, temy=["ochered"], nazvaniya=["Очередь"])   # хороший - не в темах
    r = za(bd)
    assert r["plohih"] == 7
    assert [(t["nazvanie"], t["chislo"], t["dolya"], t["polosa"]) for t in r["temy"]] == [
        ("Очередь", 3, 43, 100), ("Качество", 2, 29, 67), ("Запись", 1, 14, 33), ("Тема не определена", 1, 14, 33)]
    assert sum(t["chislo"] for t in r["temy"]) == r["plohih"]          # каждый плохой - один раз
    assert all(0 <= t["polosa"] <= 100 for t in r["temy"])


def test_06_nazvanie_temy_ili_kod(bd):
    otzyv(bd, "2026-12-01", temy=["bez_nazvaniya"], nazvaniya=[])
    assert [t["nazvanie"] for t in za(bd)["temy"]] == ["bez_nazvaniya"]


def test_07_povtor_za_12_mesyacev_nezavisimo_ot_perioda(bd):
    otzyv(bd, "2026-12-01", temy=["ochered"], nazvaniya=["Очередь"])           # в месяце одна...
    otzyv(bd, "2026-04-01", temy=["ochered"], nazvaniya=["Очередь"])           # ...и ещё одна полгода назад
    otzyv(bd, "2026-12-02", temy=["kachestvo"], nazvaniya=["Качество"])        # одна за год
    otzyv(bd, "2025-12-01", temy=["kachestvo"], nazvaniya=["Качество"])        # старше окна данных - не считается
    povtor = {t["kod"]: t["povtor"] for t in za(bd)["temy"]}
    assert povtor == {"ochered": 2, "kachestvo": 1}


def test_08_ushli_po_temam_i_otzyvy(bd):
    a = otzyv(bd, "2026-12-01", ushel=1, temy=["cena"], nazvaniya=["Цена"], tekst="Ушёл из-за цены ЦЕНА")
    otzyv(bd, "2026-12-02", ushel=1, temy=["cena", "zapis"], nazvaniya=["Цена", "Запись"])
    otzyv(bd, "2026-12-03", ushel=1, temy=["zapis"], nazvaniya=["Запись"])
    otzyv(bd, "2026-12-04", ushel=1)                                          # без тем
    otzyv(bd, "2026-12-04")                                                   # не ушёл
    otzyv(bd, "2026-10-01", ushel=1, temy=["cena"], nazvaniya=["Цена"])      # вне месяца
    u = za(bd)["ushli"]
    assert u["vsego"] == 4
    assert [(t["nazvanie"], t["chislo"]) for t in u["po_temam"]] == [("Цена", 2), ("Запись", 1), ("Тема не определена", 1)]
    assert len(u["otzyvy"]) == 4 and any(s["otzyv_id"] == a and "ЦЕНА" in s["nachalo"] for s in u["otzyvy"])
    assert za(bd, "kvartal")["ushli"]["vsego"] == 5


def test_09_chuzhaya_klinika_ne_menyaet_chisla(bd):
    otzyv(bd, "2026-12-01", temy=["ochered"], nazvaniya=["Очередь"], ushel=1)
    do = za(bd)
    for i in range(3):
        otzyv(bd, "2026-12-02", klinika_id=2, temy=["ochered"], nazvaniya=["Очередь"], ushel=1)
    assert za(bd) == do


def test_10_bitye_json_ne_ronyayut(bd):
    otzyv(bd, "2026-12-01", temy="это не json", temy_nazvaniya="", opasnyj="{", syroe="[[")
    otzyv(bd, "2026-12-02", temy="{}", temy_nazvaniya="null")
    r = za(bd)
    assert r["plohih"] == 2 and [t["nazvanie"] for t in r["temy"]] == ["Тема не определена"]


def test_11_demo_schitaetsya_kak_obychnyj_i_est_primechanie(bd):
    otzyv(bd, "2026-12-01", temy=["ochered"], nazvaniya=["Очередь"])
    otzyv(bd, "2026-12-02", temy=["ochered"], nazvaniya=["Очередь"], demo=1)
    r = za(bd)
    assert (r["vsego"], r["plohih"], r["demo_v_periode"]) == (2, 2, 1)
    assert r["temy"][0]["chislo"] == 2


# ---------- экран ----------

@pytest.fixture
def ekran(klient, okruzhenie, monkeypatch):
    monkeypatch.setattr(obshchee, "seychas", lambda: DALEKO)
    assert vojti(klient, 1, "управляющий", PAROL_UPRAV).status_code == 303
    return klient, okruzhenie["baza"]


def test_12_ekran_pereklyuchatel_i_stroka_itogov(ekran):
    klient, baza = ekran
    otzyv(baza, "2028-03-05", temy=["ochered"], nazvaniya=["Очередь"])
    otzyv(baza, "2028-03-06", put="хороший", zvezd=5)
    otzyv(baza, "2028-01-15")                                              # только квартал
    t = klient.get("/upravlyayushchij?period=kvartal").text
    assert re.search(r'<a class="b main" href="\?period=kvartal" aria-current="page">Квартал</a>', t)
    for kod in ("mesyac", "kvartal", "god"):
        assert f'href="?period={kod}"' in t
    # строка периода под заголовком «Обзор за период»,
    # ровно 90 дней; годы разные - даты с годом, хорошие и плохие раздельно
    assert re.search(r"За последние 90 дней \(12\.12\.\d{4}–10\.03\.\d{4}\): 3 отзыва: хороших \d+, плохих 2 \(67%\)", t)
    t = klient.get("/upravlyayushchij?period=mesyac").text
    assert re.search(r'class="b main" href="\?period=mesyac" aria-current="page"', t)
    assert re.search(r"За последние 30 дней \(10\.02–10\.03\): 2 отзыва: хороших \d+, плохих 1 \(50%\)", t)
    # одна выбранная кнопка периода; второй aria-current - пункт «Главная» меню
    assert t.count('class="b main" href="?period=') == 1 and t.count('aria-current="page"') == 2
    assert "Недел" not in t


def test_13_ekran_neizvestnyj_period_i_pustoj_period(ekran):
    klient, _ = ekran
    for p in ("nedelya", "", "'; DROP TABLE otzyvy; --"):
        r = klient.get("/upravlyayushchij", params={"period": p})
        assert r.status_code == 200 and re.search(r'class="b main" href="\?period=mesyac" aria-current="page"', r.text)
    assert re.search(r"За последние 30 дней \(\d\d\.\d\d–\d\d\.\d\d\): отзывов нет", klient.get("/upravlyayushchij").text)


def test_14_poryadok_bez_sravnenij_i_bez_style(ekran):
    klient, baza = ekran
    otzyv(baza, "2028-03-05", temy=["ochered"], nazvaniya=["Очередь"])
    t = klient.get("/upravlyayushchij").text
    cifry = t.index("<h2>Статистика за период</h2>")      # обзор - шапка над списками
    assert 'id="spisok-rukovodstvu"' not in t                                       # блок убран
    for kod in ("vnimanie", "nehvatka", "zhaloby", "sotrudniki", "vypolneno"):     # пустая «Проверить» не выводится
        assert cifry < t.index(f'id="spisok-{kod}"')
    for chuzhoe in ("▲", "▼", "прошлый период", "по сравнению"):
        assert chuzhoe not in t
    shablon = (nastrojki.KOREN / "kabinet" / "templates" / "_svodka.html").read_text(encoding="utf-8")
    assert "style=" not in shablon and "|safe" not in shablon
    assert '/static/upravlyayushchij.css' in t


def test_15_temy_polosy_povtor_i_ushedshie_na_ekrane(ekran):
    klient, baza = ekran
    for i in range(3):
        otzyv(baza, f"2028-03-0{i + 1}", temy=["ochered"], nazvaniya=["Очередь у регистратуры"])
    otzyv(baza, "2028-03-04", temy=["kachestvo"], nazvaniya=["Качество лечения"])
    oid = otzyv(baza, "2028-03-05", ushel=1, temy=["cena"], nazvaniya=["Цена лечения"], tekst="Больше не приду ЦЕНА")
    t = klient.get("/upravlyayushchij").text
    # полосы тем - график «На что жалуются» в обзоре (SVG), повтор и ушедшие - в таблице
    assert re.search(r'data-tema="Очередь у регистратуры" data-chislo="3">.*?<rect class="polosa-zalivka" width="100"', t, re.S)
    assert re.search(r'data-tema="Качество лечения" data-chislo="1">.*?<rect class="polosa-zalivka" width="33"', t, re.S)
    # метки «повторяется» в таблице нет; «За год»: у «Очереди» 3, у остальных по одному
    tab = t[t.index('class="tablica-tem"'):t.index("</table>")]
    assert "повторяется" not in tab
    za_god = dict(re.findall(r'<tr data-tema="([^"]+)">.*?<td class="za-god"[^>]*>(?:<a [^>]+>)?(\d+)', tab, re.S))
    assert za_god == {"Очередь у регистратуры": "3", "Качество лечения": "1", "Цена лечения": "1"}
    assert "Ушли к другим (1)" in re.sub(r"<[^>]+>", "", t) and '<tr data-tema="Цена лечения">' in t
    assert f'href="/otzyv/{oid}"' in t and klient.get(f"/otzyv/{oid}").status_code == 200
    assert "Ушедших за период нет" not in t


def test_16_pustye_razdely_s_chestnoj_nadpisyu(ekran):
    klient, baza = ekran
    otzyv(baza, "2028-03-06", put="хороший", zvezd=5)
    t = klient.get("/upravlyayushchij").text
    assert "Плохих отзывов за период нет" in t and "Ушедших за период нет" in t


def test_17_ekranirovanie_i_chuzhaya_klinika_na_ekrane(ekran):
    klient, baza = ekran
    otzyv(baza, "2028-03-05", temy=["x"], nazvaniya=["<script>alert(7)</script>"], ushel=1, tekst="<b>жирный</b> ЧУЖОЙ-НЕТ")
    otzyv(baza, "2028-03-05", klinika_id=2, temy=["y"], nazvaniya=["ТЕМА-ЧУЖОЙ-КЛИНИКИ"], ushel=1)
    t = klient.get("/upravlyayushchij").text
    assert "<script>alert(7)" not in t and "&lt;script&gt;alert(7)" in t
    assert "<b>жирный</b>" not in t and "&lt;b&gt;жирный&lt;/b&gt;" in t
    assert "ТЕМА-ЧУЖОЙ-КЛИНИКИ" not in t


def test_18_administratoru_ekran_zakryt(klient):
    assert vojti(klient, 1, "администратор", PAROL_ADMIN).status_code == 303
    assert klient.get("/upravlyayushchij?period=god").status_code == 403


def test_19_demo_primechanie_na_ekrane(ekran):
    klient, baza = ekran
    otzyv(baza, "2028-03-05", temy=["ochered"], nazvaniya=["Очередь"], demo=1)
    t = klient.get("/upravlyayushchij").text
    # примечания о демо на экране нет, в цифрах демо считается как обычный
    assert "из других клиник" not in t and "демо" not in t.lower()
    assert "): 1 отзыв: хороших 0, плохих 1 (100%)" in t


# ---------- демо-пометка в базе и импорте ----------

def test_20_staraya_baza_poluchaet_kolonku_demo(tmp_path):
    put = tmp_path / "staraya.db"
    with closing(sqlite3.connect(str(put))) as conn, conn:
        conn.executescript(modul_bazy.SHEMA.replace(",\n    demo INTEGER NOT NULL DEFAULT 0", ""))
        assert "demo" not in {r[1] for r in conn.execute("PRAGMA table_info(otzyvy)")}
        modul_bazy.sozdat_shemu(conn)
        assert "demo" in {r[1] for r in conn.execute("PRAGMA table_info(otzyvy)")}
        modul_bazy.sozdat_shemu(conn)       # повтор безопасен


def test_21_import_pomechaet_demo_i_ubrat_demo_udalyaet(okruzhenie, tmp_path, monkeypatch):
    monkeypatch.setattr(importer, "POSLEDNIJ_IMPORT", float("-inf"))      # вернётся после теста
    istochnik = tmp_path / "demo-a.jsonl"
    stroki = [
        {"data": "2026-12-01", "zvezd": "2", "tekst": "Настоящий отзыв", "put": "плохой"},
        {"data": "2026-12-02", "zvezd": "3", "tekst": "Предложение из другой клиники", "put": "плохой", "demo": True,
         "razbor": {"predlozhenie": True, "predlozhenie_sut": "кулер"}},
    ]
    istochnik.write_text("\n".join(json.dumps(s, ensure_ascii=False) for s in stroki), encoding="utf-8")
    kliniki = tmp_path / "kliniki-demo.json"
    kliniki.write_text(json.dumps([{"kod": "d", "nazvanie": "Клиника Д", "podklyuchena": "2026-11-25",
                                    "istochnik": str(istochnik)}], ensure_ascii=False), encoding="utf-8")
    baza = tmp_path / "import-demo.db"
    importer.importirovat_vse(baza, kliniki)
    with closing(sqlite3.connect(str(baza))) as conn:
        assert conn.execute("SELECT tekst, demo FROM otzyvy ORDER BY id").fetchall() == [
            ("Настоящий отзыв", 0), ("Предложение из другой клиники", 1)]
    importer.importirovat_vse(baza, kliniki)                      # повторный импорт ничего не дублирует
    assert importer.ubrat_demo(baza) == 1
    with closing(sqlite3.connect(str(baza))) as conn:
        assert conn.execute("SELECT tekst FROM otzyvy").fetchall() == [("Настоящий отзыв",)]
        for t in ("razbor", "otvety", "zadachi"):
            assert conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] == 1       # имя таблицы - константа теста
    assert importer.ubrat_demo(baza) == 0
