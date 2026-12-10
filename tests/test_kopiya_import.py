"""Пять причин копии управляющему, эталон 18/18, демо в каждой клинике,
перегон «не разобран», --ubrat-demo, дозаполнение старых баз, пометка на карточке администратора.

Эталон: 18 демо-отзывов (konvejer3-demo-nabor3.jsonl) размечены вручную, управляющему копия нужна у всех 18. Файл
демо-набора только читается; он не входит в репозиторий: нет файла - тесты эталона пропускаются с причиной, есть -
проверяются полностью.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from kabinet import importer, kopiya, nastrojki, obshchee, svodka
from svodka_pomoshch import SEGODNYA_TEKST, novaya_baza, otzyv, soedinenie

DEMO_NABOR = (nastrojki.KOREN.parent / "ocenshik" / "progony" / "2026-11-29-a2-bloki" / "konvejer3-demo-nabor3.jsonl")
SEGODNYA = datetime.fromisoformat(SEGODNYA_TEKST).date()


# ---------- правила причин (чистая функция) ----------

def P(put="плохой", komu="administrator", temy=(), ushel=False, predlozhenie=False, tekst="", flagi=()):
    return kopiya.prichiny(put, komu, None if temy is None else list(temy), ushel, predlozhenie, tekst,
                           None if flagi is None else list(flagi))


@pytest.mark.parametrize("argumenty, ozhidaemo", [
    (dict(komu="upravlyayushchij", put="плохой — ОПАСНЫЙ"), ["opasnyj"]),
    (dict(predlozhenie=True), ["predlozhenie"]),
    (dict(temy=["ozhidanie", "grubost"]), ["grubost"]),
    (dict(temy=["diagnoz"]), ["lechenie"]),
    (dict(temy=["kachestvo"], ushel=True), ["lechenie"]),
    (dict(temy=["kachestvo"], ushel=False), []),
    (dict(tekst="Прошу руководство разобраться"), ["rukovodstvo"]),
    (dict(tekst="Прошу разобраться с администратором"), ["rukovodstvo"]),
    (dict(put="хороший", tekst="Спасибо главврачу"), []),
    (dict(put="хороший", tekst="Нам предложили скидку за хороший отзыв"), ["rukovodstvo"]),
    (dict(tekst="Мне звонили и просили удалить отзыв"), ["rukovodstvo"]),
    (dict(put="хороший", tekst="Благодарю за отзывчивость"), []),
    (dict(flagi=["manipulyatsii_otzyvami"]), ["rukovodstvo"]),
    (dict(), []),
    (dict(put="", komu="", temy=None, tekst=None, flagi=None), []),
])
def test_01_pravila_prichin(argumenty, ozhidaemo):
    assert P(**argumenty) == ozhidaemo


def test_02_kody_vsegda_v_poryadke_prichin():
    vse = P(put="плохой — ОПАСНЫЙ", komu="upravlyayushchij", temy=["grubost", "diagnoz"], predlozhenie=True,
            tekst="Прошу руководство разобраться")
    assert vse == ["opasnyj", "grubost", "lechenie", "rukovodstvo", "predlozhenie"] == list(kopiya.PRICHINY)[:5]   # шестая - «napisal_snova» (после изменения отзыва)


def test_03_iz_kolonki_i_podpisi():
    assert kopiya.iz_kolonki('["grubost", "lechenie"]') == ["grubost", "lechenie"]
    for plohoe in (None, "", "[[", '{"a": 1}', "5"):
        assert kopiya.iz_kolonki(plohoe) == []
    assert kopiya.podpisi(["predlozhenie", "grubost", "neizvestnyj"]) == ["грубость", "предложение"]


# ---------- «к руководству»: пометка и блок экрана - одна логика ----------

def test_04_blok_rukovodstvu_pokazyvaet_vse_prichiny_rukovodstva(tmp_path):
    bd = novaya_baza(tmp_path)
    obrazcy = [
        ("2026-12-09", "плохой", "Прошу разобраться с администратором", None),          # просьба без слова-адресата
        ("2026-12-08", "плохой", "Прошу руководство разобраться", None),
        ("2026-12-07", "хороший", "Нам предложили скидку за хороший отзыв", None),         # манипуляция у хорошего
        ("2026-12-06", "плохой", "Мне звонили и просили удалить отзыв", None),
        ("2026-12-05", "хороший", "Спасибо главврачу", None),                              # не просьба
        ("2026-12-04", "хороший", "Благодарю за отзывчивость", None),                      # «отзывчивость» не «отзыв»
        ("2026-12-03", "плохой", "Всё плохо", ["manipulyatsii_otzyvami"]),                 # флаг цепочки
        ("2026-12-02", "плохой", "Администратор нагрубил", None),
    ]
    import_id = {}
    for data, put, tekst, flagi in obrazcy:
        syroe = json.dumps({"razbor": {"flagi": flagi or []}}, ensure_ascii=False)
        import_id[otzyv(bd, data, put=put, tekst=tekst, syroe=syroe)] = (put, tekst, flagi or [])
    with soedinenie(bd) as conn:
        blok = svodka.za_period(conn, 1, "mesyac", SEGODNYA)["rukovodstvu"]
    v_bloke = {s["otzyv_id"] for s in blok}
    s_prichinoj = {i for i, (put, tekst, flagi) in import_id.items()
                   if "rukovodstvo" in kopiya.prichiny(put, "administrator", [], False, False, tekst, flagi)}
    assert v_bloke == s_prichinoj and len(v_bloke) == 5       # блок = причина «к руководству», без расхождения
    po_tekstu = {import_id[s["otzyv_id"]][1]: s["vidy"] for s in blok}
    assert po_tekstu["Прошу разобраться с администратором"] == ["просят руководство"]
    assert po_tekstu["Нам предложили скидку за хороший отзыв"] == ["манипуляции с отзывами"]
    assert po_tekstu["Мне звонили и просили удалить отзыв"] == ["манипуляции с отзывами"]


# ---------- импорт: эталон 18/18, подпись, маршрут ----------

@pytest.fixture
def demo_baza(okruzhenie, monkeypatch):
    if not DEMO_NABOR.is_file():
        pytest.skip("нет общего демо-набора konvejer3-demo-nabor3.jsonl из папки разбора (в репозиторий не входит): эталон 18/18 проверить нечем")
    monkeypatch.setenv("KABINET_DEMO_NABOR", str(DEMO_NABOR))
    monkeypatch.setattr(importer, "POSLEDNIJ_IMPORT", float("-inf"))
    importer.importirovat_vse(okruzhenie["baza"], okruzhenie["kliniki"])
    return okruzhenie["baza"]


def zapisi_nabora():
    stroki = [json.loads(s) for s in DEMO_NABOR.read_text(encoding="utf-8").splitlines() if s.strip()]
    assert len(stroki) == 18
    return stroki


def kopii_demo(baza) -> dict:
    """{(kod клиники, номер строки файла): [коды причин]} по настоящим отзывам демо-набора в базе."""
    itog = {}
    with closing(sqlite3.connect(str(baza))) as conn:
        kliniki = conn.execute("SELECT id, kod FROM kliniki").fetchall()
        for kid, kod in kliniki:
            for nomer, z in enumerate(zapisi_nabora(), 1):
                klyuch = importer.klyuch_otzyva(kod, z.get("data"), z.get("zvezd"), z.get("tekst"), "2ГИС")
                r = conn.execute("SELECT r.kopiya_upr FROM otzyvy o JOIN razbor r ON r.otzyv_id = o.id "
                                 "WHERE o.klyuch = ? AND o.klinika_id = ?", (klyuch, kid)).fetchone()
                itog[(kod, nomer)] = None if r is None else kopiya.iz_kolonki(r[0])
    return itog


def test_05_etalon_18_iz_18_v_kazhdoj_klinike(demo_baza):
    kopii = kopii_demo(demo_baza)
    for kod in ("a", "b"):
        bez_prichin = [n for n in range(1, 19) if not kopii[(kod, n)]]
        assert not bez_prichin, f"клиника {kod}: демо-отзывы без причины копии (номера строк файла): {bez_prichin}"
        with closing(sqlite3.connect(str(demo_baza))) as conn:
            assert conn.execute("SELECT COUNT(*) FROM otzyvy o JOIN kliniki k ON k.id = o.klinika_id "
                                "WHERE k.kod = ? AND o.demo = 1", (kod,)).fetchone()[0] == 18
        assert "lechenie" in kopii[(kod, 6)]
        assert "rukovodstvo" in kopii[(kod, 15)]
        assert "opasnyj" in kopii[(kod, 8)]
        assert {"grubost", "predlozhenie"} <= set(kopii[(kod, 2)])


def test_06_marshrut_demo_ne_izmenilsya(demo_baza):
    with closing(sqlite3.connect(str(demo_baza))) as conn:
        for kod in ("a", "b"):
            komu = dict(conn.execute(
                "SELECT z.komu, COUNT(*) FROM zadachi z JOIN otzyvy o ON o.id = z.otzyv_id JOIN kliniki k ON k.id = o.klinika_id "
                "WHERE k.kod = ? AND o.demo = 1 GROUP BY z.komu", (kod,)).fetchall())
            # маршрут цепочки (razbor.komu) прежний: 4 опасных
            cep = dict(conn.execute(
                "SELECT r.komu, COUNT(*) FROM razbor r JOIN otzyvy o ON o.id = r.otzyv_id JOIN kliniki k ON k.id = o.klinika_id "
                "WHERE k.kod = ? AND o.demo = 1 GROUP BY r.komu", (kod,)).fetchall())
            assert cep == {"administrator": 14, "upravlyayushchij": 4}, kod
            # хозяин задачи: опасные + грубость + «к руководству» - управляющему
            upr = conn.execute(
                "SELECT COUNT(*) FROM razbor r JOIN otzyvy o ON o.id = r.otzyv_id JOIN kliniki k ON k.id = o.klinika_id "
                "WHERE k.kod = ? AND o.demo = 1 AND (r.komu = 'upravlyayushchij' OR r.kopiya_upr LIKE '%\"grubost\"%' "
                "OR r.kopiya_upr LIKE '%\"rukovodstvo\"%')", (kod,)).fetchone()[0]
            assert komu == {"administrator": 18 - upr, "upravlyayushchij": upr}, kod
            assert upr > 4, kod
        nomera = [n for n, z in enumerate(zapisi_nabora(), 1) if str(z.get("komu", "")).startswith("УПРАВЛЯЮЩИЙ")]
        assert nomera == [8, 9, 10, 13]


def test_07_podpis_kliniki_a_demo_nabor_ne_ostalsya(demo_baza):
    podpisi_klinik = {"a": "Команда клиники «Клиника А»", "b": "Команда клиники «Клиника Б»"}
    with closing(sqlite3.connect(str(demo_baza))) as conn:
        for kod, podpis in podpisi_klinik.items():
            stroki = conn.execute(
                "SELECT v.otvet, v.chernovik, v.posle_redaktora, v.obrazec, v.korotkij, r.syroe, o.tekst "
                "FROM otzyvy o JOIN otvety v ON v.otzyv_id = o.id JOIN razbor r ON r.otzyv_id = o.id "
                "JOIN kliniki k ON k.id = o.klinika_id WHERE k.kod = ? AND o.demo = 1", (kod,)).fetchall()
            assert len(stroki) == 18
            for s in stroki:
                assert podpis in s[0], (kod, s[0][-80:])               # подпись клиники в готовом ответе
                for pole in s:
                    assert "Демо-набор" not in (pole or "")


# ---------- перегон ----------

def test_08_peregon_zamenyaet_ne_razobran(okruzhenie, tmp_path, monkeypatch):
    monkeypatch.setattr(importer, "POSLEDNIJ_IMPORT", float("-inf"))
    demo = tmp_path / "konvejer3-demo-p.jsonl"
    peregon = tmp_path / "konvejer3-perezapusk-p.jsonl"
    osnova = {"data": "2026-12-01", "zvezd": "2", "tekst": "Нагрубили на ресепшене", "put": "плохой", "komu": "координатор"}
    demo.write_text(json.dumps({**osnova, "pometki": ["не разобран: GigaChat не ответил"]}, ensure_ascii=False), encoding="utf-8")
    kliniki = tmp_path / "kliniki-p.json"
    kliniki.write_text(json.dumps([{"kod": "p", "nazvanie": "Клиника П", "podklyuchena": "2026-11-25",
                                    "podpis": "Команда П", "istochnik": str(demo)}], ensure_ascii=False), encoding="utf-8")
    baza = tmp_path / "peregon.db"
    importer.importirovat_vse(baza, kliniki)
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        assert conn.execute("SELECT ne_razobran, kopiya_upr FROM razbor").fetchall() == [(1, "[]")]
        conn.execute("UPDATE otvety SET tekst_admin = 'Правка администратора'")
    peregon.write_text(json.dumps({**osnova, "pometki": [], "temy": ["grubost"]}, ensure_ascii=False), encoding="utf-8")
    itogi = importer.importirovat_vse(baza, kliniki)
    assert itogi[0]["obnovleno"] == 1
    with closing(sqlite3.connect(str(baza))) as conn:
        assert conn.execute("SELECT COUNT(*) FROM otzyvy").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM zadachi").fetchone()[0] == 1
        assert conn.execute("SELECT ne_razobran, kopiya_upr FROM razbor").fetchall() == [(0, '["grubost"]')]
        assert conn.execute("SELECT tekst_admin FROM otvety").fetchone()[0] == "Правка администратора"


# ---------- дозаполнение старых баз ----------

def test_09_prostavit_kopii_dozapolnyaet_null(demo_baza):
    do = kopii_demo(demo_baza)
    with obshchee.soedinenie(demo_baza) as conn:
        conn.execute("UPDATE razbor SET kopiya_upr = NULL")
        chisla = [importer.prostavit_kopii(conn, k["id"]) for k in conn.execute("SELECT id FROM kliniki").fetchall()]
    assert sum(chisla) >= 36                                                     # демо 2 x 18 и остальные строки клиник
    assert kopii_demo(demo_baza) == do                                           # те же причины, что записал импорт
    with obshchee.soedinenie(demo_baza) as conn:
        assert importer.prostavit_kopii(conn, 1) == 0                            # повтор ничего не меняет


def test_10_staraya_zadacha_poluchaet_prichiny_pri_importe(okruzhenie, monkeypatch):
    monkeypatch.setattr(importer, "POSLEDNIJ_IMPORT", float("-inf"))
    importer.importirovat_vse(okruzhenie["baza"], okruzhenie["kliniki"])
    oid = dobavit_zadachu(okruzhenie["baza"], temy='["grubost"]', tekst="Старая задача без причин")
    with closing(sqlite3.connect(str(okruzhenie["baza"]))) as conn:
        assert conn.execute("SELECT kopiya_upr FROM razbor WHERE otzyv_id = ?", (oid,)).fetchone()[0] is None
    importer.importirovat_vse(okruzhenie["baza"], okruzhenie["kliniki"])
    with closing(sqlite3.connect(str(okruzhenie["baza"]))) as conn:
        assert json.loads(conn.execute("SELECT kopiya_upr FROM razbor WHERE otzyv_id = ?", (oid,)).fetchone()[0]) == ["grubost"]


# ---------- --ubrat-demo ----------

def test_11_ubrat_demo_udalyaet_demo_i_zametki(demo_baza, capsys):
    with obshchee.soedinenie(demo_baza) as conn:
        zid = conn.execute("SELECT z.id FROM zadachi z JOIN otzyvy o ON o.id = z.otzyv_id WHERE o.demo = 1 LIMIT 1").fetchone()[0]
        conn.execute("UPDATE zadachi SET upr_razobrano = '2026-12-01T10:00:00+05:00', upr_zametka = 'ЗАМЕТКА-ДЕМО' WHERE id = ?", (zid,))
    assert importer.main(["--baza", str(demo_baza), "--ubrat-demo"]) == 0
    assert "Удалено демо-отзывов: 36" in capsys.readouterr().out
    with closing(sqlite3.connect(str(demo_baza))) as conn:
        assert conn.execute("SELECT COUNT(*) FROM otzyvy WHERE demo = 1").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM zadachi WHERE upr_zametka IS NOT NULL").fetchone()[0] == 0
        n = conn.execute("SELECT COUNT(*) FROM otzyvy").fetchone()[0]
        for t in ("razbor", "otvety", "zadachi"):
            assert conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] == n      # имя таблицы - константа теста


# ---------- карточка администратора ----------

def test_12_kartochka_bez_prichin_kopii(klient, okruzhenie):
    # «Управляющий тоже видит: …» убрана из карточки администратора совсем
    baza = okruzhenie["baza"]
    s_prichinami = dobavit_zadachu(baza, kopiya_upr='["grubost", "lechenie"]', tekst="Задача с причинами")
    pustaya = dobavit_zadachu(baza, kopiya_upr="[]", tekst="Задача без причин")
    bez_znacheniya = dobavit_zadachu(baza, tekst="Задача не посчитана")
    assert vojti(klient, 1, "администратор", PAROL_ADMIN).status_code == 303
    for oid in (s_prichinami, pustaya, bez_znacheniya):
        assert "Управляющий тоже видит" not in klient.get(f"/otzyv/{oid}").text
    assert vojti(klient, 1, "управляющий", PAROL_UPRAV).status_code == 303
    assert "Управляющий тоже видит" not in klient.get(f"/otzyv/{s_prichinami}").text
