"""План 02-03, задача 2: «От пациентов руководству» (UPR-03) и «Чего не хватает пациентам» (UPR-04)."""
from __future__ import annotations

import re
from datetime import datetime

import pytest

from conftest import PAROL_UPRAV, vojti
from ekran_upr import metki_stroki, razdel, schet, stroki_ids
from kabinet import obshchee, svodka
from svodka_pomoshch import SEGODNYA_TEKST, novaya_baza, otzyv, soedinenie, syroe

SEGODNYA = datetime.fromisoformat(SEGODNYA_TEKST).date()
DALEKO = datetime(2028, 3, 10, 12, 0, tzinfo=obshchee.TZ)
CHIST = dict(temy=["chistota_osnashchenie"], nazvaniya=["Чистота, оснащение"])


@pytest.fixture
def bd(tmp_path):
    return novaya_baza(tmp_path)


def za(baza, kod="mesyac", klinika=1):
    with soedinenie(baza) as conn:
        return svodka.za_period(conn, klinika, kod, SEGODNYA)


@pytest.mark.parametrize("tekst", [
    "Прошу руководство разобраться",
    "Директору стоит обратить внимание",
    "Главный врач должен об этом знать",
    "Администрация, примите меры!",
    "Пусть управляющий наведёт порядок",
    "Обращаюсь к владельцу клиники",
    "Начальство в курсе?",
    "РУКОВОДИТЕЛЬ клиники не отвечает",
    "Главврач обязан проверить",
])
def test_01_prosyat_rukovodstvo_da(tekst):
    assert svodka.prosyat_rukovodstvo(tekst) is True


@pytest.mark.parametrize("tekst", [
    "Администрация вежливая",
    "Администратор нагрубил",
    "Врач был внимателен, всё хорошо",
    "", "   ", None,
])
def test_02_prosyat_rukovodstvo_net(tekst):
    assert svodka.prosyat_rukovodstvo(tekst) is False


def test_03_rukovodstvu_vidy_i_otvet(bd):
    a = otzyv(bd, "2026-12-09", tekst="Прошу руководство разобраться", status="otvechena")
    b = otzyv(bd, "2026-12-08", tekst="Всё плохо", syroe=syroe(flagi=["manipulyatsii_otzyvami"]), status="korotkij_opublikovan")
    c = otzyv(bd, "2026-12-07", tekst="Директор, примите меры", syroe=syroe(flagi=["ushel", "manipulyatsii_otzyvami"]))
    d = otzyv(bd, "2026-12-06", put="хороший", zvezd=5, tekst="Хвалю! Обманывают отзывами", syroe=syroe(flagi=["manipulyatsii_otzyvami"]))
    r = za(bd)["rukovodstvu"]
    assert [s["otzyv_id"] for s in r] == [a, b, c, d]                       # дата по убыванию
    assert [s["vidy"] for s in r] == [["просят руководство"], ["манипуляции с отзывами"],
                                      ["просят руководство", "манипуляции с отзывами"], ["манипуляции с отзывами"]]
    assert [s["otvet"] for s in r] == ["ответил ✓", "короткий ответ опубликован", "ответа ещё нет", "ответа ещё нет"]
    assert [s["otvechen"] for s in r] == [True, True, False, False]


def test_04_ne_popadaet_v_rukovodstvu(bd):
    otzyv(bd, "2026-12-09", put="хороший", zvezd=5, tekst="Спасибо руководству")                      # хороший: просьбы нет
    otzyv(bd, "2026-12-09", tekst="Администратор нагрубил")
    otzyv(bd, "2026-12-09", tekst="Опасный", komu="upravlyayushchij", opasnyj='["chek"]', put="плохой — ОПАСНЫЙ")   # только в «Опасных»
    otzyv(bd, "2026-11-01", tekst="Директор, разберитесь")                                              # вне месяца
    otzyv(bd, "2026-12-09", tekst="Директор, разберитесь", klinika_id=2)                                # чужая клиника
    assert za(bd)["rukovodstvu"] == []
    assert len(za(bd, "kvartal")["rukovodstvu"]) == 1


def test_05_normalizovat_sut():
    assert svodka.normalizovat_sut("Поставьте КУЛЕР!") == svodka.normalizovat_sut(" поставьте   кулер ")
    assert svodka.normalizovat_sut("Всё ёлка") == svodka.normalizovat_sut("все елка")
    assert svodka.normalizovat_sut("Онлайн-запись, 24/7") == "онлайн запись 24 7"
    assert svodka.normalizovat_sut(None) == "" and svodka.normalizovat_sut("?!") == ""


def test_06_nehvatka_gruppy_po_sushchnosti(bd):
    a = otzyv(bd, "2026-12-09", put="хороший", zvezd=4, predlozhenie=1, syroe=syroe(sut="Поставьте КУЛЕР!"))
    b = otzyv(bd, "2026-12-08", predlozhenie=1, syroe=syroe(sut=" поставьте   кулер "))
    c = otzyv(bd, "2026-12-07", predlozhenie=1, syroe=syroe(sut="Онлайн-запись"))
    d = otzyv(bd, "2026-12-06", predlozhenie=1, syroe=syroe(sut=""))
    g = za(bd)["nehvatka"]
    assert [(x["podpis"], x["chislo"]) for x in g["gruppy"]] == [
        ("Поставьте КУЛЕР!", 2), ("Онлайн-запись", 1), ("Предложение без формулировки", 1)]
    assert g["otzyvov"] == 4 and g["est_demo"] is False
    assert [o["otzyv_id"] for o in g["gruppy"][0]["otzyvy"]] == [a, b]
    assert {o["otzyv_id"] for o in g["gruppy"][1]["otzyvy"]} == {c}
    assert g["gruppy"][2]["otzyvy"][0]["otzyv_id"] == d


def test_07_nehvatka_bez_tem_zhalob(bd):
    # темы жалоб («Чистота, оснащение») в «Чего не хватает» не попадают - они в «На что жалуются»
    a = otzyv(bd, "2026-12-09", **CHIST)
    b = otzyv(bd, "2026-12-08", temy=["kachestvo", "chistota_osnashchenie"], nazvaniya=["Качество", "Чистота, оснащение"])
    r = za(bd)
    assert r["nehvatka"]["gruppy"] == []
    temy = {t["nazvanie"]: [o["otzyv_id"] for o in t["otzyvy"]] for t in r["temy"]}
    assert temy == {"Чистота, оснащение": [a], "Качество": [b]}


def test_08_otzyv_odin_raz_tolko_predlozhenie(bd):
    otzyv(bd, "2026-12-09", predlozhenie=1, syroe=syroe(sut="Новый аппарат"), **CHIST)
    otzyv(bd, "2026-12-08", **CHIST)
    g = za(bd)["nehvatka"]
    assert [(x["podpis"], x["chislo"]) for x in g["gruppy"]] == [("Новый аппарат", 1)]      # тема жалоб ушла
    assert g["otzyvov"] == 1


def test_09_poryadok_grupp_chislo_potom_podpis(bd):
    for i, sut in enumerate(["Бета", "Альфа", "Альфа", "Гамма", "Гамма", "Гамма"]):
        otzyv(bd, f"2026-12-0{i + 1}", predlozhenie=1, syroe=syroe(sut=sut))
    assert [(x["podpis"], x["chislo"]) for x in za(bd)["nehvatka"]["gruppy"]] == [("Гамма", 3), ("Альфа", 2), ("Бета", 1)]


def test_10_povtor_za_12_mesyacev_nezavisimo_ot_perioda(bd):
    otzyv(bd, "2026-12-09", predlozhenie=1, syroe=syroe(sut="Кулер"))
    otzyv(bd, "2026-05-01", predlozhenie=1, syroe=syroe(sut="кулер"))              # полгода назад: в год входит, в месяц нет
    otzyv(bd, "2026-12-08", predlozhenie=1, syroe=syroe(sut="Рентген по субботам"))
    otzyv(bd, "2025-12-01", predlozhenie=1, syroe=syroe(sut="рентген по субботам"))   # старше окна данных
    g = {x["podpis"]: x for x in za(bd)["nehvatka"]["gruppy"]}
    assert (g["Кулер"]["chislo"], g["Кулер"]["povtor"]) == (1, 2)
    assert (g["Рентген по субботам"]["chislo"], g["Рентген по субботам"]["povtor"]) == (1, 1)


def test_11_pusto_vne_perioda_i_chuzhaya_klinika(bd):
    otzyv(bd, "2026-10-01", predlozhenie=1, syroe=syroe(sut="Вне месяца"))
    otzyv(bd, "2026-12-09", predlozhenie=1, syroe=syroe(sut="Чужое"), klinika_id=2)
    otzyv(bd, "2026-12-09", klinika_id=2, **CHIST)
    assert za(bd)["nehvatka"] == {"gruppy": [], "otzyvov": 0, "est_demo": False}


def test_12_bitye_dannye_ne_ronyayut(bd):
    otzyv(bd, "2026-12-09", predlozhenie=1, syroe="[[", tekst="Прошу руководство разобраться")
    otzyv(bd, "2026-12-08", predlozhenie=1, syroe='{"razbor": 5}')
    otzyv(bd, "2026-12-07", syroe='{"razbor": {"flagi": "manipulyatsii_otzyvami"}}')
    r = za(bd)
    assert [x["podpis"] for x in r["nehvatka"]["gruppy"]] == ["Предложение без формулировки"]
    assert r["nehvatka"]["gruppy"][0]["chislo"] == 2
    assert len(r["rukovodstvu"]) == 1                    # флаг не списком - не флаг


def test_13_demo_v_nehvatke_pomechen_i_schitaetsya(bd):
    otzyv(bd, "2026-12-09", predlozhenie=1, syroe=syroe(sut="Кулер"), demo=1)
    otzyv(bd, "2026-12-08", predlozhenie=1, syroe=syroe(sut="Кулер"))
    g = za(bd)["nehvatka"]
    assert g["gruppy"][0]["chislo"] == 2 and g["est_demo"] is True and g["gruppy"][0]["est_demo"] is True
    assert [o["demo"] for o in g["gruppy"][0]["otzyvy"]] == [True, False]


# ---------- экран ----------

@pytest.fixture
def ekran(klient, okruzhenie, monkeypatch):
    monkeypatch.setattr(obshchee, "seychas", lambda: DALEKO)
    assert vojti(klient, 1, "управляющий", PAROL_UPRAV).status_code == 303
    return klient, okruzhenie["baza"]


def test_14_ekran_pustye_razdely_i_poryadok(ekran):
    klient, _ = ekran
    t = klient.get("/upravlyayushchij").text
    # блока «От пациентов руководству» нет (дублировал метку «Просят руководство»)
    assert 'id="spisok-rukovodstvu"' not in t and "Обращений к руководству за период нет" not in t
    assert "Чего не хватает пациентам" in t and "За период предложений нет" in t     # только предложения
    # «Обзор за период» - шапка над списками
    cifry = t.index("<h2>Статистика за период</h2>")
    # новый порядок - «На что жалуются» выше «Чего не хватает», «Выполнено важное за неделю» последним
    assert cifry < t.index('id="spisok-zhaloby"') < t.index('id="spisok-nehvatka"') < t.index('id="spisok-sotrudniki"')         < t.index('id="spisok-vypolneno"')
    assert "из других клиник" not in t                                 # демо нет - строки нет


def test_15_ekran_rukovodstvu_so_ssylkami(ekran):
    klient, baza = ekran
    # kopiya_upr - причины, которые записывает импорт
    a = otzyv(baza, "2028-03-08", tekst="Директор, разберитесь с очередью", status="otvechena", kopiya_upr='["rukovodstvo"]')
    b = otzyv(baza, "2028-03-07", tekst="Клиника просит удалить отзыв", syroe=syroe(flagi=["manipulyatsii_otzyvami"]),
              kopiya_upr='["rukovodstvo"]')
    otzyv(baza, "2028-03-07", tekst="Директор ЧУЖОЙ", klinika_id=2)
    # блока на дашборде нет; отзывы с меткой «Просят руководство» - в «Все отзывы клиники»
    assert 'id="spisok-rukovodstvu"' not in klient.get("/upravlyayushchij").text
    t = klient.get("/upravlyayushchij/vse").text
    assert set(stroki_ids(t, "vse")) >= {a, b}
    for i in (a, b):                                                  # «Просят руководство» вместо видов «просят…», «манипуляции…»
        assert ("Просят руководство", "s1-hi") in metki_stroki(t, i)
    assert "Директор, разберитесь с очередью" in razdel(t, "vse")
    assert "Отвечено" in klient.get(f"/otzyv/{a}").text               # состояние ответа - в карточке
    assert "ЧУЖОЙ" not in t and "махинации с оплатой" not in t
    for i in (a, b):
        assert f'href="/otzyv/{i}"' in t and klient.get(f"/otzyv/{i}").status_code == 200


def test_16_ekran_nehvatka_gruppy_details_povtor(ekran):
    klient, baza = ekran
    a = otzyv(baza, "2028-03-08", predlozhenie=1, syroe=syroe(sut="Поставьте кулер"), tekst="Жарко, поставьте кулер")
    otzyv(baza, "2028-01-02", predlozhenie=1, syroe=syroe(sut="поставьте КУЛЕР"))        # вне месяца, но в год
    c = otzyv(baza, "2028-03-07", **CHIST, tekst="Нет рентгена на месте")
    t = klient.get("/upravlyayushchij").text
    # шапка группы - «Название (N)», как у всех вложенных списков; метка повтора - как была
    assert re.search(r'<summary class="podspisok"><span class="spisok-nazvanie">Поставьте кулер</span> <span class="v-skobkah">'
                     r'\(<span class="schet s1-ser">1</span>\)</span> <span class="metka metka-srok">повторяется: 2 за 12 мес\.</span>', t)
    # группы темы жалоб в «Чего не хватает» нет, отзыв - в «На что жалуются»
    assert "Чистота, оснащение" not in razdel(t, "nehvatka")
    # тема - строкой таблицы «На что жалуются и почему уходят», отзыв - на странице-фильтре
    assert c not in stroki_ids(t, "nehvatka") and "Чистота, оснащение" in razdel(t, "zhaloby")
    f = klient.get("/upravlyayushchij/otzyvy", params={"tema": "chistota_osnashchenie", "vid": "zhaloby"}).text
    assert "Жарко, поставьте кулер" in razdel(t, "nehvatka") and "Нет рентгена на месте" in f
    assert f'href="/otzyv/{c}"' in f
    t += f
    for i in (a, c):
        assert f'href="/otzyv/{i}"' in t and klient.get(f"/otzyv/{i}").status_code == 200


def test_17_ekran_demo_bez_pometok(ekran):
    # демо-отзыв на экране как обычный, пометок нет
    klient, baza = ekran
    otzyv(baza, "2028-03-08", predlozhenie=1, syroe=syroe(sut="Кулер"), demo=1)
    t = klient.get("/upravlyayushchij").text
    assert "Кулер" in t
    assert "из других клиник" not in t and "из другой клиники" not in t and "демо" not in t.lower()


def test_18_ekran_ekranirovanie_spiskov(ekran):
    klient, baza = ekran
    otzyv(baza, "2028-03-08", predlozhenie=1, syroe=syroe(sut="<script>alert(1)</script>"), tekst="<i>курсив</i>")
    otzyv(baza, "2028-03-08", tekst="Директор <script>alert(2)</script>")
    t = klient.get("/upravlyayushchij").text
    # плохой без ухода - не строкой «под риском», а на странице-фильтре «могут уйти» (тема не определена)
    t += klient.get("/upravlyayushchij/otzyvy", params={"tema": "", "vid": "mogut"}).text
    assert "<script>alert" not in t and "<i>курсив</i>" not in t
    assert "&lt;script&gt;alert(1)" in t and "&lt;script&gt;alert(2)" in t
