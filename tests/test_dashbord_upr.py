"""Дашборд управляющего - свёрнутые списки, метки для управляющего, «про что».

Не готовые карточки, а список «Требует вашего внимания» с метками для управляющего;
карточка открывается по нажатию на конкретный отзыв.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from ekran_upr import klass_scheta, metki_stroki, razdel, schet, stroki_ids, svedeniya, vidimo
from kabinet import importer, metki, obshchee, vazhnoe
from svodka_pomoshch import novaya_baza, otzyv, soedinenie

KLINIKA_A = 1
SEJCHAS = datetime(2026, 12, 10, 12, 0, tzinfo=obshchee.TZ)
SROK_SEGODNYA = "2026-12-10T23:59:59+05:00"
SROK_ZAVTRA = "2026-12-11T23:59:59+05:00"
# «Цифры за период» стали шапкой «Обзор за период» - она ВЫШЕ всех списков
CIFRY = "<h2>Статистика за период</h2>"      # «Обзор за период» переименован


@pytest.fixture
def vremya(monkeypatch):
    monkeypatch.setattr(obshchee, "seychas", lambda: SEJCHAS)


@pytest.fixture
def klient_pustoj(okruzhenie, vremya):
    """Клиент с пустыми файлами клиник: на экране только то, что добавил тест."""
    pusto = okruzhenie["papka"] / "pusto.jsonl"
    pusto.write_text("", encoding="utf-8")
    konfig = json.loads(okruzhenie["kliniki"].read_text(encoding="utf-8"))
    for k in konfig:
        k["istochnik"] = str(pusto)
    okruzhenie["kliniki"].write_text(json.dumps(konfig, ensure_ascii=False), encoding="utf-8")
    from kabinet.app import app
    with TestClient(app, follow_redirects=False) as c:
        yield c


def upr(klient, klinika=KLINIKA_A):
    assert vojti(klient, klinika, "управляющий", PAROL_UPRAV).status_code == 303


def tekst_metok(polya, seychas=SEJCHAS):
    return [m["tekst"] for m in metki.metki_upravlyayushchego({"put": "", **polya}, seychas)]


# ---------- метки ----------

@pytest.mark.parametrize("polya, ozhidaemo", [
    ({"opasnyj": ["vred"]}, ["Риск для здоровья"]),
    ({"opasnyj": ["soglasie"]}, ["Риск для здоровья"]),
    ({"opasnyj": ["vred", "soglasie"]}, ["Риск для здоровья"]),
    ({"opasnyj": ["ugroza"]}, ["Грозят жалобой или судом"]),
    ({"opasnyj": ["chek"]}, ["Вопрос по деньгам"]),
    ({"opasnyj": ["sterilnost"]}, ["Стерильность"]),
    ({"kopiya_upr": ["grubost"]}, ["Грубость"]),  # «Грубость» (было «Жалоба на сотрудника»)
    ({"kopiya_upr": ["lechenie"]}, ["Жалоба на лечение"]),
    ({"kopiya_upr": ["rukovodstvo"]}, ["Просят руководство"]),
    ({"kopiya_upr": ["predlozhenie"]}, ["Предложение"]),
    ({"predlozhenie": 1}, ["Предложение"]),
    ({"ushel": 1}, ["Ушёл к другим"]),
    ({"ushel": 1, "put": "плохой"}, ["Ушёл к другим"]),
    ({"put": "плохой"}, ["Может уйти"]),
    ({"put": "плохой — ОПАСНЫЙ"}, ["Может уйти"]),
    ({"put": "хороший"}, []),
    ({"opasnyj": ["opasnyj"], "kopiya_upr": ["opasnyj"]}, []),
    ({"opasnyj": ["xyz"], "kopiya_upr": ["xyz"]}, []),
    ({"opasnyj": "не json", "kopiya_upr": "{{{"}, []),
    ({"opasnyj": '{"a": 1}', "kopiya_upr": "5"}, []),
    ({"opasnyj": None, "kopiya_upr": None}, []),
    ({"opasnyj": '["vred"]', "kopiya_upr": '["lechenie"]'}, ["Риск для здоровья", "Жалоба на лечение"]),
])
def test_01_metki_tablica_sluchaev(polya, ozhidaemo):
    assert tekst_metok(polya) == ozhidaemo


def test_02_vse_metki_vmeste_strogo_v_poryadke_METKI():
    polya = {"opasnyj": ["sterilnost", "chek", "ugroza", "vred"], "kopiya_upr": ["predlozhenie", "rukovodstvo", "lechenie", "grubost"],
             "ushel": 1, "status": "otkryta", "pomoshch_seychas": 1, "novyj": 1}
    # «Может уйти» исключается «Ушёл к другим»; «Написал снова, недоволен» - причина копии после изменения отзыва
    # (kabinet/izmeneniya.py), у этого набора полей её нет.
    # Сроки управляющего - рекомендации: «Срок ответа вышел» у управляющего не показывается
    polnyj = [t for k, t, _ in metki.METKI if t != "Может уйти" and k not in ("napisal_snova", "bez_otveta")]
    assert tekst_metok(polya) == polnyj
    assert [m["klass"] for m in metki.metki_upravlyayushchego(polya, SEJCHAS)] == \
        ["s1-hi"] * 7 + ["s1-ser", "s1-hi"]    # красный, серый; «Ушёл к другим» - красный


@pytest.mark.parametrize("polya, ozhidaemo", [
    ({"status": "otkryta", "pomoshch_seychas": 1, "novyj": 1, "komu": "administrator", "data": "2026-12-10"}, True),
    ({"status": "otkryta", "komu": "upravlyayushchij", "novyj": 1, "data": "2026-12-07"}, True),          # дольше первых суток
    ({"status": "otkryta", "komu": "upravlyayushchij", "novyj": 1, "data": "2026-12-10"}, False),
    ({"status": "otkryta", "komu": "administrator", "srok": "2026-12-09T23:59:59+05:00"}, True),
    ({"status": "peredana", "komu": "administrator", "srok": "2026-12-09T23:59:59+05:00"}, True),
    ({"status": "korotkij_opublikovan", "komu": "administrator", "srok": "2026-12-09T23:59:59+05:00",
      "srok_polnyj": "2026-12-12T23:59:59+05:00"}, False),
    ({"status": "otvechena", "komu": "administrator", "srok": "2026-12-09T23:59:59+05:00"}, False),
    ({"status": "otkryta", "komu": "upravlyayushchij", "novyj": 0, "staryj": 1, "data": "2026-03-01"}, False),
    ({"status": "otkryta", "komu": "administrator", "novyj": 1, "data": "2026-12-09"}, False),             # срока нет, не опасный
    ({"status": "otkryta", "komu": "administrator", "srok": "2026-12-11T23:59:59+05:00"}, False),         # срок впереди
])
def test_03_bez_otveta(polya, ozhidaemo):
    assert metki.bez_otveta(polya, SEJCHAS) is ozhidaemo


# ---------- «про что» ----------

def test_04_pro_chto():
    assert metki.pro_chto("Очередь", "Долго ждали") == "Очередь: Долго ждали"
    dlinnyj = metki.pro_chto("Очередь", "а" * 100)
    assert dlinnyj == "Очередь: " + "а" * 80 + "…"
    assert metki.pro_chto("Очередь", "  Много \n\n  пробелов\tтут  ") == "Очередь: Много пробелов тут"
    assert metki.pro_chto("", "Только текст") == "Только текст"
    assert metki.pro_chto("", "") == "Отзыв без текста" and metki.pro_chto(None, None) == "Отзыв без текста"
    assert metki.pro_chto("Очередь", "Долго ждали", "Ждали врача час") == "Ждали врача час"      # только суть
    assert metki.pro_chto("Очередь", "Долго ждали", "   ") == "Очередь: Долго ждали"


def test_05_uroven_sortirovka_poryadok_spiskov():
    krasnaya, oranzhevaya, seraya = ([{"cvet": c}] for c in ("krasnyj", "oranzhevyj", "seryj"))
    assert (metki.uroven(krasnaya), metki.uroven(oranzhevaya), metki.uroven(seraya), metki.uroven([])) == (0, 1, 2, 2)
    assert metki.uroven(oranzhevaya + krasnaya) == 0
    stroki = [{"otzyv_id": 1, "den": "2026-12-01", "uroven": 2}, {"otzyv_id": 2, "den": "2026-12-05", "uroven": 2},
              {"otzyv_id": 3, "den": "2026-12-02", "uroven": 1}, {"otzyv_id": 4, "den": "2026-12-01", "uroven": 0},
              {"otzyv_id": 5, "den": "2026-12-01", "uroven": 0}]
    assert [s["otzyv_id"] for s in metki.sortirovat(stroki)] == [5, 4, 3, 2, 1]
    assert metki.est_krasnye(stroki) and not metki.est_krasnye(stroki[:4][2:3])
    spiski = [{"kod": "a", "krasnye": False}, {"kod": "b", "krasnye": True}, {"kod": "c", "krasnye": False},
              {"kod": "d", "krasnye": True}]
    assert [s["kod"] for s in metki.poryadok_spiskov(spiski)] == ["b", "d", "a", "c"]


def test_06_mesto_pod_sut_kratko_v_bazhe(tmp_path, vremya):
    baza = novaya_baza(tmp_path)
    s_sut = otzyv(baza, "2026-12-09", temy=["ochered"], nazvaniya=["Очередь"], komu="upravlyayushchij",
                  tekst="Очень долго ждали приёма у врача", sut_kratko="Долго ждали врача")
    bez_suti = otzyv(baza, "2026-12-09", temy=["ochered"], nazvaniya=["Очередь"], komu="upravlyayushchij",
                     tekst="Очень долго ждали приёма у врача")
    with soedinenie(baza) as conn:
        vnimanie = {s["otzyv_id"]: s for s in vazhnoe.vazhnoe_seychas(conn, KLINIKA_A)["vnimanie"]}
    assert vnimanie[s_sut]["pro_chto"] == "Долго ждали врача"                  # только суть
    assert vnimanie[bez_suti]["pro_chto"] == "Очередь: Очень долго ждали приёма у врача"


# ---------- экран: свёрнутый список «Требует вашего внимания» ----------

def test_07_spisok_svernut_s_chislom_i_stroki_so_vsem(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Вред ВРЕД", zvezd=1, opasnyj='["vred"]', data="2026-12-09",
                          temy_nazvaniya='["Лечение"]', temy='["lechenie"]')
    upr(klient_pustoj)
    t = klient_pustoj.get("/upravlyayushchij").text
    r = razdel(t, "vnimanie")
    # «Требует вашего внимания» раскрыт, если не пусто (части внутри свёрнуты)
    assert "<details open>" in r and 'class="spisok-zagolovok est-krasnye"' in r
    assert "Требует вашего внимания" in r and schet(t, "vnimanie") == len(stroki_ids(t, "vnimanie")) == 1
    assert klass_scheta(t, "vnimanie") == "s1-hi"                                    # красное есть - число красное
    assert stroki_ids(t, "vnimanie") == [oid]
    assert "09.12.2026" in r and "★" in r and "Лечение: Вред ВРЕД" in r              # дата, звёзды, «про что»
    assert ("Риск для здоровья", "s1-hi") in metki_stroki(t, oid)
    assert ("Может уйти", "s1-hi") in metki_stroki(t, oid)                       # отрицательное - красный


def test_08_bez_krasnogo_chislo_seroe(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Спокойный СПОК", put="хороший", zvezd=5, data="2026-12-10")
    upr(klient_pustoj)
    t = klient_pustoj.get("/upravlyayushchij").text
    assert klass_scheta(t, "vnimanie") == "s1-ser" and 'class="spisok-zagolovok spokojnyj"' in razdel(t, "vnimanie")


def test_09_poryadok_krasnye_oranzhevye_ostalnye_potom_svezhie(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    seryj_staryj = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="СЕРЫЙ-старый", staryj=1, novyj=0, data="2026-12-01")
    seryj_svezhij = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="СЕРЫЙ-свежий", data="2026-12-09")
    oranzhevyj = dobavit_zadachu(baza, tekst="ОРАНЖ-переданный", status="peredana", peredal="администратор",
                                 peredano_kogda="2026-12-09T09:00:00+05:00", peredano_kommentarij="Причина",
                                 kopiya_upr='["grubost"]', srok=SROK_ZAVTRA, data="2026-12-05")
    krasnyj = dobavit_zadachu(baza, tekst="КРАСНЫЙ-помощь", pomoshch_seychas=1, srok=SROK_SEGODNYA, data="2026-12-10")
    upr(klient_pustoj)
    t = klient_pustoj.get("/upravlyayushchij").text
    # срочный у администратора - не в «Ответить», а в строке для сведения
    assert stroki_ids(t, "vnimanie") == [oranzhevyj, seryj_svezhij, seryj_staryj]
    sv = svedeniya(t, "srochnye-u-admina")
    assert f'href="/otzyv/{krasnyj}"' in sv and "Срок ответа вышел" not in sv
    assert ("Грубость", "s1-hi") in metki_stroki(t, oranzhevyj)  # «Грубость» (было «Жалоба на сотрудника»)
    assert not [m for m in metki_stroki(t, oranzhevyj) if m[0] == "Без ответа"]


def test_10_kazhdyj_otzyv_odnoj_strokoj(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    svoj = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Свой опасный СВОЙ", data="2026-12-09")
    sam_peredal = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Я передал ПЕРЕДАЛ", data="2026-12-09")
    ot_admina = dobavit_zadachu(baza, tekst="От администратора АДМ", status="peredana", peredal="администратор",
                                peredano_kogda="2026-12-09T09:00:00+05:00", peredano_kommentarij="Причина")
    srochnyj = dobavit_zadachu(baza, tekst="Срочный СРОЧ", pomoshch_seychas=1, srok=SROK_SEGODNYA, data="2026-12-10")
    upr(klient_pustoj)
    assert klient_pustoj.post(f"/upravlyayushchij/otzyv/{sam_peredal}/peredat", data={"kommentarij": "Нужен звонок"}).status_code == 303
    t = klient_pustoj.get("/upravlyayushchij").text
    stroki = stroki_ids(t, "vnimanie")
    # в «Ответить» - только то, на что отвечает управляющий; переданный им опасный и срочный - строки для сведения
    assert sorted(stroki) == sorted([svoj, ot_admina]) and schet(t, "otvetit") == 2
    assert f'href="/otzyv/{sam_peredal}"' in svedeniya(t, "opasnye-u-admina")
    assert f'href="/otzyv/{srochnyj}"' in svedeniya(t, "srochnye-u-admina")


def test_11_na_ekrane_net_form_otvetov_i_polej(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Опасный ФОРМА", otvet="Готовый ответ ОТВ", opasnyj='["ugroza"]')
    dobavit_zadachu(baza, tekst="Срочный ФОРМА-2", pomoshch_seychas=1, srok=SROK_SEGODNYA)
    dobavit_zadachu(baza, tekst="Переданный ФОРМА-3", status="peredana", peredal="администратор",
                    peredano_kogda="2026-12-09T09:00:00+05:00", peredano_kommentarij="Причина")
    upr(klient_pustoj)
    t = klient_pustoj.get("/upravlyayushchij").text
    for zapret in ('action="/upravlyayushchij/otzyv/', "<textarea", "data-kopirovat", "data-otvet", "Готовый короткий ответ",
                   "Готовый ответ ОТВ"):
        assert zapret not in t, zapret


def test_12_pustoj_spisok(klient_pustoj):
    upr(klient_pustoj)
    t = klient_pustoj.get("/upravlyayushchij").text
    assert schet(t, "vnimanie") == 0 and "Сейчас ничего не требует вашего внимания" in t
    assert klass_scheta(t, "vnimanie") == "s1-ser"


def test_13_ekranirovanie_pro_chto(klient_pustoj, okruzhenie):
    dobavit_zadachu(okruzhenie["baza"], komu="upravlyayushchij", tekst="<script>alert(5)</script>")
    upr(klient_pustoj)
    t = klient_pustoj.get("/upravlyayushchij").text
    assert "&lt;script&gt;alert(5)&lt;/script&gt;" in t and "<script>alert(5)" not in t


def test_14_chuzhaya_klinika_ne_vidna(klient_pustoj, okruzhenie):
    dobavit_zadachu(okruzhenie["baza"], komu="upravlyayushchij", tekst="Чужой ЧУЖ", klinika_id=2)
    upr(klient_pustoj)
    assert "ЧУЖ" not in klient_pustoj.get("/upravlyayushchij").text


# ---------- карточка: вся работа панели ----------

def test_15_kartochka_svoego_opasnogo_polnyj_chernovik_i_formy(klient_pustoj, okruzhenie):
    # свой опасный у управляющего - один полный ответ, в карточке полный черновик, короткой заготовки нет
    baza = okruzhenie["baza"]
    svezhij = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Свежий опасный", otvet="Полный ответ ПОЛН-15",
                              data="2026-12-10")
    davnij = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Давний опасный", otvet="", data="2026-12-05")
    upr(klient_pustoj)
    k = klient_pustoj.get(f"/otzyv/{svezhij}").text
    assert "Готовый короткий ответ" not in k and "Черновик ответа" in k and "Полный ответ ПОЛН-15" in k
    assert "Мы разберёмся в ситуации и вернёмся с ответом." not in k
    assert k.count("data-kopirovat") == 1
    assert f'action="/upravlyayushchij/otzyv/{svezhij}/opublikoval"' in k and f'action="/upravlyayushchij/otzyv/{svezhij}/peredat"' in k
    assert "Желательно до 11.12" in k and "короткий ответ" not in k.lower()
    assert "Старый отзыв: срока нет" not in k
    k2 = klient_pustoj.get(f"/otzyv/{davnij}").text
    # сроки управляющего - рекомендации, серым («больше суток без ответа» больше нет)
    assert "Желательно до 06.12" in k2 and "больше суток без ответа" not in k2 and "Старый отзыв: срока нет" not in k2


def test_16_opublikoval_iz_kartochki_uvodit_v_vypolneno(klient_pustoj, okruzhenie):
    # kopiya_upr - как пишет импорт у опасного; «Выполнено важное за неделю» берёт причины «На разбор»
    oid = dobavit_zadachu(okruzhenie["baza"], komu="upravlyayushchij", tekst="На закрытие ЗАКР", otvet="Ответ",
                          kopiya_upr='["opasnyj"]')
    upr(klient_pustoj)
    assert oid in stroki_ids(klient_pustoj.get("/upravlyayushchij").text, "vnimanie")
    r = klient_pustoj.post(f"/upravlyayushchij/otzyv/{oid}/opublikoval")
    assert r.status_code == 303 and r.headers["location"] == "/upravlyayushchij"
    t = klient_pustoj.get("/upravlyayushchij").text
    assert oid not in stroki_ids(t, "vnimanie") and "На закрытие ЗАКР" in razdel(t, "vypolneno")


def test_17_kartochka_administratora_bez_izmenenij(klient_pustoj, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"], tekst="Обычная задача", otvet="Черновик АДМ-ОТВ")
    assert vojti(klient_pustoj, KLINIKA_A, "администратор", PAROL_ADMIN).status_code == 303
    k = klient_pustoj.get(f"/otzyv/{oid}").text
    assert "Черновик ответа" in k and "Черновик АДМ-ОТВ" in k and "Готовый короткий ответ" not in k


# ---------- остальные списки экрана: «Чего не хватает», «От пациентов руководству», «Кто уходит» ----------

def test_21_stroki_trekh_spiskov_s_metkami_i_pro_chto(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    ushedshij = dobavit_zadachu(baza, tekst="Ушёл к другим врачам", ushel=1, data="2026-12-05", temy='["ochered"]',
                                temy_nazvaniya='["Очередь"]')
    obrashchenie = dobavit_zadachu(baza, tekst="Директор, разберитесь с очередью", data="2026-12-04", kopiya_upr='["rukovodstvo"]')
    predlozhenie = dobavit_zadachu(baza, tekst="Поставьте кулер", put="хороший", zvezd=5, data="2026-12-03", predlozhenie=1,
                                   kopiya_upr='["predlozhenie"]', syroe='{"razbor": {"predlozhenie_sut": "Кулер"}}')
    upr(klient_pustoj)
    t = klient_pustoj.get("/upravlyayushchij").text
    assert ("Ушёл к другим", "s1-hi") in metki_stroki(t, ushedshij) and "Может уйти" not in [m[0] for m in metki_stroki(t, ushedshij)]
    # плохой без ухода - строкой на странице-фильтре «могут уйти» (тема не определена)
    f = klient_pustoj.get("/upravlyayushchij/otzyvy", params={"tema": "", "vid": "mogut"}).text
    assert ("Просят руководство", "s1-hi") in metki_stroki(f, obrashchenie) and ("Может уйти", "s1-hi") in metki_stroki(f, obrashchenie)
    assert metki_stroki(t, predlozhenie) == [("Предложение", "s1-ser")]
    # «На что жалуются и почему уходят» - таблица; строки - только «Ушли к другим (N)»,
    # «под риском» (теперь «могут уйти») - число-ссылка в таблице
    assert stroki_ids(t, "zhaloby") == [ushedshij]
    assert "Очередь: Ушёл к другим врачам" in razdel(t, "zhaloby") and "05.12.2026" in razdel(t, "zhaloby")
    assert "Ушли к другим (1)" in vidimo(razdel(t, "zhaloby")) and "Отзывы под риском" not in t
    # блока «От пациентов руководству» нет (дублировал метку «Просят руководство» задач управляющего)
    assert 'id="spisok-rukovodstvu"' not in t and "От пациентов руководству" not in t
    assert stroki_ids(t, "nehvatka") == [predlozhenie] and "Поставьте кулер" in razdel(t, "nehvatka")


def test_22_chisla_trekh_spiskov(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    for i in range(3):
        dobavit_zadachu(baza, tekst=f"Поставьте кулер {i}", put="хороший", zvezd=5, data=f"2026-12-0{i + 1}", predlozhenie=1,
                        syroe='{"razbor": {"predlozhenie_sut": "Кулер"}}' if i < 2 else '{"razbor": {"predlozhenie_sut": "Парковка"}}')
    for i in range(2):
        dobavit_zadachu(baza, tekst=f"Директор, разберитесь {i}", data=f"2026-12-0{i + 4}", kopiya_upr='["rukovodstvo"]')
    dobavit_zadachu(baza, tekst="Ушёл ушел", ushel=1, data="2026-12-06")
    upr(klient_pustoj)
    t = klient_pustoj.get("/upravlyayushchij").text
    assert schet(t, "nehvatka") == 3                                              # число отзывов во всех группах (2 группы)
    # шапка группы - «Название (N)», как у всех вложенных списков
    assert "Кулер (2)" in vidimo(t) and "Парковка (1)" in vidimo(t)
    assert 'id="spisok-rukovodstvu"' not in t                                   # блок убран
    # число в заголовке «На что жалуются и почему уходят» - жалобы (3 плохих); ушли 1, могут уйти 2
    assert schet(t, "zhaloby") == 3
    assert "Ушли к другим (1)" in vidimo(razdel(t, "zhaloby")) and "vid=mogut" in razdel(t, "zhaloby")
    # период - в заголовке блока, длинной серой строки нет
    assert '<span class="za-period"> · 30 дней</span>' in razdel(t, "zhaloby")
    assert "период выбирается вверху экрана" not in t


def test_23_krasnyj_spisok_vyshe_spokojnyh(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    dobavit_zadachu(baza, tekst="Директор, разберитесь с очередью", data="2026-12-01", kopiya_upr='["rukovodstvo"]',
                    srok="2026-12-02T23:59:59+05:00")                              # срок прошёл - «Без ответа»
    dobavit_zadachu(baza, tekst="Поставьте кулер", put="хороший", zvezd=5, data="2026-12-03", predlozhenie=1,
                    kopiya_upr='["predlozhenie"]', syroe='{"razbor": {"predlozhenie_sut": "Кулер"}}')
    upr(klient_pustoj)
    t = klient_pustoj.get("/upravlyayushchij").text
    # неопубликованный «к руководству» в «На разбор» ещё не попадает, поэтому «На разбор» пуст и не красный. Порядок
    # блоков постоянный - красный список не поднимается, красное видно цветом.
    # Блока «От пациентов руководству» больше нет.
    # «На разбор» - часть «Разобрать» внутри «Требует вашего внимания» (id spisok-razobrat).
    # Порядок: обзор сверху, жалобы, нехватка, «Сотрудники», «Выполнено важное за неделю» последним; красные «жалобы»
    # стоят на своём месте, а не поднимаются.
    # Пустая часть «Проверить» не выводится
    assert 'id="spisok-razobrat"' not in t
    poryadok = [t.index(f'id="spisok-{k}"') for k in ("vnimanie", "zhaloby", "nehvatka", "sotrudniki", "vypolneno")]
    assert poryadok == sorted(poryadok) and poryadok[0] > t.index(CIFRY)
    assert schet(t, "na-razbor") == 0 and klass_scheta(t, "na-razbor") != "s1-hi"
    assert 'id="spisok-rukovodstvu"' not in t and klass_scheta(t, "nehvatka") == "s1-ser"
    # просроченный у администратора «к руководству» - в части «Просрочено администратором» блока «Требует вашего
    # внимания» - блок и часть красные, «Ответить» по-прежнему спокойная
    assert klass_scheta(t, "vnimanie") == "s1-hi" and 'spisok-zagolovok spokojnyj' in razdel(t, "nehvatka")
    assert schet(t, "otvetit") == 0 and 'id="spisok-otvetit"' not in t          # пустая часть не выводится
    assert schet(t, "prosrocheno-admin") == 1 and klass_scheta(t, "prosrocheno-admin") == "s1-hi"
    assert 'spisok-zagolovok est-krasnye' in razdel(t, "zhaloby")                    # тот же отзыв красный и в «На что жалуются»
    assert 'class="spisok-upr zhaloby srochnyj"' in t                                # и полоса слева красная


def test_24_vse_spiski_svernuty_nad_ciframi(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Опасный СВЕРН", data="2026-12-09")
    dobavit_zadachu(baza, tekst="Грубость СВЕРН", data="2026-12-09", kopiya_upr='["grubost"]')
    upr(klient_pustoj)
    t = klient_pustoj.get("/upravlyayushchij").text
    # «Проверить» пуста (грубость не опубликована) и не выводится
    for kod in ("vnimanie", "otvetit", "nehvatka", "zhaloby", "sotrudniki", "kogo_hvalyat", "kogo_rugayut", "vypolneno"):   # части тоже свёрнуты
        r = razdel(t, kod)
        if kod == "vnimanie":                       # блок внимания раскрыт, если не пусто
            assert r.count("<details open>") == 1, kod
        else:
            assert r.count("<details>") >= 1 and "<details open" not in r, kod
        assert t.index(f'id="spisok-{kod}"') > t.index(CIFRY)                    # обзор - шапка над списками
    assert t.index(CIFRY) < t.index("Работа администратора") < t.index('id="spisok-vnimanie"')


def test_25_vnutrennih_kodov_na_ekrane_net(klient_pustoj, okruzhenie):
    import html
    import re
    baza = okruzhenie["baza"]
    dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Все виды сразу", data="2026-12-08", ushel=1,
                    opasnyj='["vred", "ugroza", "soglasie", "chek", "sterilnost"]',
                    kopiya_upr='["opasnyj", "grubost", "lechenie", "rukovodstvo", "predlozhenie"]',
                    temy='["grubost", "diagnoz", "kachestvo"]', temy_nazvaniya='["Грубость персонала", "Диагноз", "Качество лечения"]',
                    syroe='{"razbor": {"flagi": ["manipulyatsii_otzyvami"]}}')
    dobavit_zadachu(baza, tekst="Второй плохой без ухода", data="2026-12-08")
    upr(klient_pustoj)
    t = klient_pustoj.get("/upravlyayushchij").text
    vidimyj = html.unescape(re.sub(r"<[^>]+>", " ", t))
    for kod in ("vred", "ugroza", "soglasie", "chek", "sterilnost", "opasnyj", "grubost", "lechenie", "rukovodstvo",
                "predlozhenie", "diagnoz", "kachestvo", "kopiya_upr", "manipulyatsii_otzyvami"):
        assert kod not in vidimyj, f"код «{kod}» виден на экране"
        # код темы - только в адресе ссылок страницы-фильтра (tema=...), в остальной разметке нет
        assert kod not in re.sub(r'href="[^"]*"', "", t), f"код «{kod}» в разметке"
    for slovo in ("вред здоровью", "махинации с оплатой", "манипуляции с отзывами", "просят руководство", "без согласия"):
        assert slovo not in vidimyj, slovo
    for metka in ("Риск для здоровья", "Грозят жалобой или судом", "Вопрос по деньгам", "Стерильность", "Грубость",
                  "Жалоба на лечение", "Просят руководство", "Предложение", "Ушёл к другим"):
        assert metka in vidimyj, metka
    # и в карточке (и у управляющего, и у администратора) - ни кодов, ни служебных пометок таблицы
    sluzhebnyj = dobavit_zadachu(
        baza, tekst="Служебный текст в карточке", data="2026-12-08",
        temy='["oplata_bez_cheka", "bez_soglasiya"]', temy_nazvaniya='["oplata_bez_cheka", "bez_soglasiya"]',
        podskazka="затянули лечение (брекеты, протез) — вариант varianty_dolgoe_lechenie, координатор может сам "
                  "посмотреть план (решение 46); взяли за несделанное — тоже сюда (решение 45)",
        zadacha_tekst="Тема: oplata_bez_cheka — сверить чек", zadacha_obratilsya="если обратится — разобраться (решение 36)",
        pometki='["Тема: bez_soglasiya", "передать координатору"]', narusheniya='["kontakt", "neizvestnyj_kod"]')
    karty = {"управляющий": klient_pustoj.get(f"/otzyv/{sluzhebnyj}").text}
    for oid in stroki_ids(t, "vnimanie"):
        karty[f"управляющий {oid}"] = klient_pustoj.get(f"/otzyv/{oid}").text
    assert vojti(klient_pustoj, KLINIKA_A, "администратор", PAROL_ADMIN).status_code == 303
    karty["администратор"] = klient_pustoj.get(f"/otzyv/{sluzhebnyj}").text
    for kto, karta in karty.items():
        vidimyj = html.unescape(re.sub(r"<[^>]+>", " ", karta))
        assert not re.search(r"[a-z]+_[a-z_]+", vidimyj), (kto, re.findall(r"[a-z]+_[a-z_]+", vidimyj))
        assert "(решение" not in vidimyj and "координатор" not in vidimyj.lower() and "вариант " not in vidimyj, kto
        for kod in ("vred", "ugroza", "soglasie", "chek", "grubost", "lechenie", "rukovodstvo", "kopiya_upr"):
            assert kod not in vidimyj, (kto, kod)
    vidimyj = html.unescape(re.sub(r"<[^>]+>", " ", karty["администратор"]))
    for slovo in ("Тема: Оплата без чека", "Тема: Сделали без согласия", "администратор может сам посмотреть план",
                  "Тема: оплата без чека — сверить чек", "передать администратору", "если выйдет на связь — разобраться", "контакт"):
        assert slovo in vidimyj, slovo


def test_26_na_polnom_ekrane_net_form_i_gotovyh_otvetov(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Опасный ПОЛН", otvet="Готовый ответ ПОЛН", opasnyj='["vred"]', data="2026-12-09")
    dobavit_zadachu(baza, tekst="Срочный ПОЛН", pomoshch_seychas=1, srok=SROK_SEGODNYA, data="2026-12-10")
    dobavit_zadachu(baza, tekst="Переданный ПОЛН", status="peredana", peredal="администратор",
                    peredano_kogda="2026-12-09T09:00:00+05:00", peredano_kommentarij="Причина")
    # имя - только если оно есть в тексте отзыва
    dobavit_zadachu(baza, tekst="Грубость ПОЛН, Иванов нагрубил", kopiya_upr='["grubost"]', syroe='{"razbor": {"kto": [{"kak_v_otzyve": "Иванов", "status": "naiden"}]}}')
    dobavit_zadachu(baza, tekst="Предложение ПОЛН", put="хороший", zvezd=5, predlozhenie=1, kopiya_upr='["predlozhenie"]')
    dobavit_zadachu(baza, tekst="Директор ПОЛН, разберитесь", kopiya_upr='["rukovodstvo"]')
    dobavit_zadachu(baza, tekst="Ушедший ПОЛН", ushel=1)
    upr(klient_pustoj)
    t = klient_pustoj.get("/upravlyayushchij").text
    # имя сотрудника - только в блоке «Сотрудники», в строках отзывов его нет
    i, j = t.index('id="spisok-sotrudniki"'), t.index('id="spisok-vypolneno"')
    assert "Иванов" in t[i:j]
    t = t[:i] + t[j:]
    for zapret in ('action="/upravlyayushchij/otzyv/', "<textarea", "data-kopirovat", "data-otvet", "Готовый короткий ответ",
                   "Готовый ответ ПОЛН", "кто:", "Иванов"):
        assert zapret not in t, zapret


def test_27_shablony_bez_style_i_safe_i_perenos_iz_svodki():
    from kabinet import nastrojki
    papka = nastrojki.KOREN / "kabinet" / "templates"
    for imya in ("_metki.html", "_spisok.html", "_spisok_nehvatka.html", "_vnimanie.html", "upravlyayushchij.html",
                 "_spisok_zhaloby.html", "_spisok_lyudi.html", "_vse_otzyvy.html", "upravlyayushchij_otzyvy.html", "_svodka.html"):
        tekst = (papka / imya).read_text(encoding="utf-8")
        assert "style=" not in tekst and "|safe" not in tekst, imya
    svodka_html = (papka / "_svodka.html").read_text(encoding="utf-8")
    for perenesennoe in ("От пациентов руководству", "Чего не хватает пациентам", "Кто уходит и почему"):
        assert perenesennoe not in svodka_html


def test_28_period_menyaet_tri_spiska(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    dobavit_zadachu(baza, tekst="Директор ДАВНИЙ, разберитесь", data="2026-10-01", kopiya_upr='["rukovodstvo"]')
    upr(klient_pustoj)
    # блока «От пациентов руководству» нет ни за месяц, ни за квартал; подпись периода - у других списков
    assert 'id="spisok-rukovodstvu"' not in klient_pustoj.get("/upravlyayushchij").text                  # месяц
    t = klient_pustoj.get("/upravlyayushchij?period=kvartal").text
    assert 'id="spisok-rukovodstvu"' not in t and "· 90 дней" in razdel(t, "zhaloby")


# ---------- «суть» из файлов GigaChat: импорт в razbor.sut_kratko ----------

def _zapis_suti(papka, imya, *stroki):
    papka.mkdir(exist_ok=True)
    (papka / imya).write_text("\n".join(json.dumps(s, ensure_ascii=False) for s in stroki), encoding="utf-8")


def test_18_prostavit_sut_po_data_zvezd_tekst(tmp_path, monkeypatch):
    baza = novaya_baza(tmp_path)
    svoj = otzyv(baza, "2026-12-09", zvezd=2, tekst="Не принимают вовремя")
    demo = otzyv(baza, "2026-11-01", zvezd=1, tekst="Демо-текст ДЕМО", demo=1)
    drugaya_zvezda = otzyv(baza, "2026-12-09", zvezd=3, tekst="Не принимают вовремя")
    net_suti = otzyv(baza, "2026-12-08", zvezd=2, tekst="Без сути")
    sut = tmp_path / "sut"
    _zapis_suti(sut, "sut-a.jsonl", {"data": "2026-12-09", "zvezd": "2", "tekst": "Не принимают вовремя", "sut": "Опоздание врача"},
                {"data": "2026-11-01", "zvezd": "1", "tekst": "Демо-текст ДЕМО", "sut": "ЧУЖАЯ суть для обычного"})
    _zapis_suti(sut, "sut-nabor3.jsonl", {"data": "2026-11-01", "zvezd": "1", "tekst": "Демо-текст ДЕМО", "sut": "Суть из демо-набора"})
    monkeypatch.setenv("KABINET_SUT_PAPKA", str(sut))
    with soedinenie(baza) as conn:
        klinika = conn.execute("SELECT * FROM kliniki WHERE id = 1").fetchone()
        assert importer.prostavit_sut(conn, klinika, tmp_path) == 2
        pol = dict(conn.execute("SELECT otzyv_id, sut_kratko FROM razbor").fetchall())
        assert pol[svoj] == "Опоздание врача" and pol[demo] == "Суть из демо-набора"       # демо - из файла nabor3
        assert pol[drugaya_zvezda] is None and pol[net_suti] is None                       # ключ data + zvezd + tekst
        conn.execute("UPDATE razbor SET sut_kratko = 'Ручная правка' WHERE otzyv_id = ?", (svoj,))
        assert importer.prostavit_sut(conn, klinika, tmp_path) == 0                        # заполненное не перезаписывается
        assert conn.execute("SELECT sut_kratko FROM razbor WHERE otzyv_id = ?", (svoj,)).fetchone()[0] == "Ручная правка"


def test_19_sut_otklyuchena_pustoj_peremennoj_i_net_papki(tmp_path, monkeypatch):
    baza = novaya_baza(tmp_path)
    oid = otzyv(baza, "2026-12-09", zvezd=2, tekst="Текст")
    with soedinenie(baza) as conn:
        klinika = conn.execute("SELECT * FROM kliniki WHERE id = 1").fetchone()
        monkeypatch.setenv("KABINET_SUT_PAPKA", "")
        assert importer.prostavit_sut(conn, klinika, tmp_path) == 0
        monkeypatch.setenv("KABINET_SUT_PAPKA", str(tmp_path / "net-takoj-papki"))
        assert importer.prostavit_sut(conn, klinika, tmp_path) == 0
        assert conn.execute("SELECT sut_kratko FROM razbor WHERE otzyv_id = ?", (oid,)).fetchone()[0] is None


def test_20_importer_chitaet_sut_i_ekran_pokazyvaet_ee(okruzhenie, vremya, monkeypatch):
    fajl = okruzhenie["papka"] / "razbor-a.jsonl"
    zapis = {"data": "2026-12-09", "zvezd": "1", "tekst": "Очень долго ждали приёма", "put": "плохой",
             "komu": "УПРАВЛЯЮЩИЙ (опасный: вред здоровью)", "srok": "без срока — напоминание", "temy": ["ochered"]}
    fajl.write_text(json.dumps(zapis, ensure_ascii=False), encoding="utf-8")
    pusto = okruzhenie["papka"] / "pusto.jsonl"
    pusto.write_text("", encoding="utf-8")
    konfig = json.loads(okruzhenie["kliniki"].read_text(encoding="utf-8"))
    konfig[0]["istochnik"], konfig[1]["istochnik"] = str(fajl), str(pusto)
    okruzhenie["kliniki"].write_text(json.dumps(konfig, ensure_ascii=False), encoding="utf-8")
    sut = okruzhenie["papka"] / "sut"
    _zapis_suti(sut, "sut-a.jsonl", {"data": "2026-12-09", "zvezd": "1", "tekst": "Очень долго ждали приёма", "sut": "Ждали приёма"})
    monkeypatch.setenv("KABINET_SUT_PAPKA", str(sut))
    from kabinet.app import app
    with TestClient(app, follow_redirects=False) as klient:
        upr(klient)
        t = klient.get("/upravlyayushchij").text
        assert "Ждали приёма" in razdel(t, "vnimanie") and "Очень долго ждали приёма" not in razdel(t, "vnimanie")
    with closing(sqlite3.connect(str(okruzhenie["baza"]))) as conn:
        assert conn.execute("SELECT sut_kratko FROM razbor").fetchall() == [("Ждали приёма",)]
