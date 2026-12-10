"""Правки по итогам независимой проверки в браузере.

1 - служебный текст в карточке (функция очистки); 2 - сообщение после передачи; 3 - комментарий управляющего в строке
«Переданы управляющим»; 4 - галочки только в «Все отзывы клиники»; 5 - склейка дублей в «Сотрудниках»; 6 - один счёт
старых; 7 - «Важное за неделю — выполнено» и «Разобрано за неделю»; 8 - постоянный порядок блоков; 9 - темы по роли.
"""
from __future__ import annotations

import html
import json
import re
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from ekran_upr import PEREIMENOVANO, klass_scheta, metki_stroki, razdel, schet, stroki_ids
from kabinet import kopiya, metki, obshchee, ochered, svodka, vazhnoe
from svodka_pomoshch import soedinenie

KLINIKA_A, KLINIKA_B = 1, 2
SEJCHAS = datetime(2026, 12, 10, 12, 0, tzinfo=obshchee.TZ)
# пустая часть «Проверить» не выводится - в порядке блоков её нет (у пустой клиники её не видно)
BLOKI = ("vnimanie", "zhaloby", "nehvatka", "sotrudniki", "vypolneno")   # «На разбор» - часть «Разобрать»; блока «руководству» нет


@pytest.fixture
def klient_pustoj(okruzhenie, monkeypatch):
    """Клиент с пустыми файлами клиник: на экране только то, что добавил тест."""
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


def upr(klient, klinika=KLINIKA_A):
    assert vojti(klient, klinika, "управляющий", PAROL_UPRAV).status_code == 303


def adm(klient, klinika=KLINIKA_A):
    assert vojti(klient, klinika, "администратор", PAROL_ADMIN).status_code == 303


def vidimyj(t: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", " ", t))


# ---------- 1. служебный текст ----------

def test_01_funkciya_ochistki(okruzhenie):
    ch = metki.chistyj_tekst
    assert ch("попросить у врача объяснение; затянули лечение (брекеты, протез) — вариант varianty_dolgoe_lechenie, "
              "координатор может сам посмотреть план (решение 46)") == \
        "попросить у врача объяснение; затянули лечение (брекеты, протез), администратор может сам посмотреть план"
    assert ch("решение о переделке (решение о переделке — врач и управляющий)") == \
        "решение о переделке (решение о переделке — врач и управляющий)"            # без номера - не служебная пометка
    assert ch("сюда же «приём скомкали» — решение 47") == "сюда же «приём скомкали»"
    assert ch("Координатору задача: oplata_bez_cheka") == "Администратору задача: оплата без чека"
    assert ch("неизвестный_код xyz_abc остался") == "неизвестный_код остался"       # кириллица не трогается, код убран
    assert metki.nazvanie_temy("bez_soglasiya") == "Сделали без согласия"
    assert metki.nazvanie_temy("kachestvo") == "Плохой результат лечения"            # из таблицы маршрутов
    assert metki.nazvanie_temy("neizvestnyj") == "" and metki.nazvanie_temy("Ожидание") == "Ожидание"


# ---------- 2. сообщение после передачи ----------

def test_02_soobshchenie_posle_peredachi(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, tekst="Передать одиночный", data="2026-12-09")
    upr(klient_pustoj)
    t = klient_pustoj.get("/upravlyayushchij").text
    assert "Передано администратору" not in t
    r = klient_pustoj.post(f"/upravlyayushchij/otzyv/{oid}/peredat", data={"kommentarij": "Позвоните"})
    assert r.headers["location"] == "/upravlyayushchij?peredano=1"
    assert "Передано администратору: 1 отзыв" in klient_pustoj.get(r.headers["location"]).text
    for chislo, slovo in ((2, "2 отзыва"), (5, "5 отзывов"), (11, "11 отзывов"), (21, "21 отзыв")):
        assert f"Передано администратору: {slovo}" in klient_pustoj.get(f"/upravlyayushchij/vse?peredano={chislo}").text
    for plohoe in ("abc", "0", "-1", "100000"):                                      # мусор в адресе - без сообщения
        assert "Передано" not in klient_pustoj.get(f"/upravlyayushchij?peredano={plohoe}").text


# ---------- 3. комментарий в «Переданы управляющим» ----------

def test_03_kommentarij_v_stroke_korotko(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, tekst="С комментарием", data="2026-12-09", srok="2026-12-11T23:59:59+05:00")
    upr(klient_pustoj)
    dlinnyj = "Позвоните пациенту сегодня " + "очень " * 30 + "КОНЕЦ"
    klient_pustoj.post(f"/upravlyayushchij/otzyv/{oid}/peredat", data={"kommentarij": dlinnyj})
    adm(klient_pustoj)
    blok = razdel(klient_pustoj.get("/spisok").text, "ot-upravlyayushchego")
    assert "Комментарий управляющего: «Позвоните пациенту сегодня очень" in blok
    assert "КОНЕЦ" not in blok and "…»" in blok
    pokazan = re.search(r"Комментарий управляющего: «([^»]*)»", blok).group(1)
    assert len(pokazan) <= metki.DLINA_KOMMENTARIYA + 1
    assert "КОНЕЦ" in klient_pustoj.get(f"/otzyv/{oid}").text                      # полностью - в карточке


# ---------- 4. галочки только в «Все отзывы клиники» ----------

def test_04_galochki_tolko_v_vse_otzyvy(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Опасный", data="2026-12-09", opasnyj='["vred"]')
    dobavit_zadachu(baza, tekst="Грубость", data="2026-12-09", kopiya_upr='["grubost"]', status="otvechena")
    dobavit_zadachu(baza, tekst="Руководство", data="2026-12-08", kopiya_upr='["rukovodstvo"]', ushel=1)
    dobavit_zadachu(baza, tekst="Предложение", data="2026-12-07", predlozhenie=1, kopiya_upr='["predlozhenie"]')
    upr(klient_pustoj)
    t = klient_pustoj.get("/upravlyayushchij/vse").text
    vse = stroki_ids(t, "vse")
    # одна галочка на отзыв - у трёх без ответа; у отвеченной «Грубости» галочки нет
    assert len(vse) == 4 and t.count("data-galochka") == 3
    for kod in ("vnimanie", "na-razbor", "nehvatka", "ushli", "zhaloby"):           # блоков дашборда тут нет
        assert f'id="spisok-{PEREIMENOVANO.get(kod, kod)}"' not in t, kod
    assert 'id="spisok-rukovodstvu"' not in t                                      # блок убран
    assert t.index('id="spisok-vse"') < t.index('id="forma-peredat"')               # форма - при списке, под ним
    galochki = {int(i) for i in re.findall(r'name="otzyv_id" value="(\d+)" form="forma-peredat"', t)}
    assert galochki < set(vse) and len(galochki) == 3


# ---------- 5. «Сотрудники»: склейка дублей ----------

def _kto(*zapisi):
    return json.dumps({"razbor": {"kto": [{"kak_v_otzyve": k, "status": s} for k, s in zapisi]}}, ensure_ascii=False)


def _sotrudniki(baza, klinika=KLINIKA_A):
    with soedinenie(baza) as conn:
        return kopiya.sotrudniki(conn, klinika)


def test_05_skleika_roli_i_imeni(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    grub = '["grubost"]'
    for kak, status in (("АДМИН", "naiden"), ("админ", "naiden"), ("администратор", "bez_imeni")):
        dobavit_zadachu(baza, tekst=f"Роль {kak}", data="2026-12-01", kopiya_upr=grub, syroe=_kto((kak, status)))
    for kak, data in (("Анастасия", "2026-12-01"), ("Анастасия Евгеньевна", "2026-12-02"), ("Анастасии Евгеньевны", "2026-11-30")):
        dobavit_zadachu(baza, tekst=f"Имя {kak}", data=data, kopiya_upr=grub, syroe=_kto((kak, "naiden")))
    for kak in ("Райымбек", "Райымбек Коркемжан"):
        dobavit_zadachu(baza, tekst=f"Имя {kak}", data="2026-12-03", kopiya_upr=grub, syroe=_kto((kak, "naiden")))
    # два разных длинных с тем же началом: короткое не склеивается (непонятно, с кем)
    for kak in ("Дамир", "Дамир Ержанович", "Дамир Болатович"):
        dobavit_zadachu(baza, tekst=f"Имя {kak}", data="2026-12-04", kopiya_upr=grub, syroe=_kto((kak, "naiden")))
    lyudi = {c["podpis"]: c for c in _sotrudniki(baza)["lyudi"]}
    assert lyudi["Администратор"]["chislo"] == 3 and lyudi["Администратор"]["rol"] is True
    assert not any(p.lower().startswith("админ") and p != "Администратор" for p in lyudi)
    assert lyudi["Анастасия Евгеньевна"]["chislo"] == 3 and "Анастасия" not in lyudi
    assert lyudi["Райымбек Коркемжан"]["chislo"] == 2 and "Райымбек" not in lyudi
    assert {"Дамир", "Дамир Ержанович", "Дамир Болатович"} <= set(lyudi)
    assert len(lyudi) == 6                     # Администратор, Анастасия Евгеньевна, Райымбек Коркемжан, 3 × Дамир


# ---------- 6. один счёт старых ----------

def test_06_starye_odin_schet_na_dvuh_ekranah(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    for i in range(4):                                                              # не выданные
        dobavit_zadachu(baza, tekst=f"Старый {i}", data="2026-05-0" + str(i + 1), staryj=1, novyj=0, zvezd=1)
    dobavit_zadachu(baza, tekst="Выданный сегодня", data="2026-05-09", staryj=1, novyj=0, zvezd=1, vydano_den="2026-12-10")
    dobavit_zadachu(baza, tekst="Короткий опубликован", data="2026-05-10", staryj=1, novyj=0, zvezd=1,
                    status="korotkij_opublikovan")
    dobavit_zadachu(baza, tekst="Отвечен", data="2026-05-11", staryj=1, novyj=0, zvezd=1, status="otvechena")
    dobavit_zadachu(baza, tekst="Передан управляющим", data="2026-05-12", staryj=1, novyj=0, zvezd=1,
                    peredal="управляющий")
    dobavit_zadachu(baza, tekst="Хороший вне окна", data="2025-11-13", staryj=1, novyj=0, zvezd=5, put="хороший")
    with soedinenie(baza) as conn:
        n = ochered.starye_ostalos(conn, KLINIKA_A, SEJCHAS.date())
        assert n == 6
        assert svodka.za_period(conn, KLINIKA_A, "mesyac")["rabota"]["staryh_ostalos"] == n
    upr(klient_pustoj)
    # «старые» названы словами на обоих экранах
    vidno = lambda t: re.sub(r"<[^>]+>", "", t)                                  # число - ссылка
    assert f"Старые отзывы (до подключения) без ответа: {n}" in vidno(klient_pustoj.get("/upravlyayushchij").text)
    adm(klient_pustoj)
    t = vidno(klient_pustoj.get("/spisok").text)
    # N = K + M; в работе - выданные в задачи (vydano_den) и ещё без ответа. Открытие списка выдаёт 4 невыданных (норма
    # дня 5), с выданным раньше - 5 в работе; короткий опубликован не выдан - «ещё не взято»
    assert f"Старых без ответа: {n}" in t and "из них в работе" not in t and "Сегодня взято" not in t  # одна строка «Старых без ответа: N», кнопка «Взять ещё 5»


# ---------- 7. «Важное за неделю — выполнено» и «Разобрано за неделю» ----------

def test_07_vypolneno_vse_zadachi_upravlyayushchego_i_razobrano(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    zakryto = "2026-12-09T10:00:00+05:00"
    obshchie = dict(status="otvechena", opublikovano_kogda=zakryto, zakryto=zakryto, zakryl="управляющий", data="2026-12-08")
    opas = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Закрыт опасный", **obshchie)
    grub = dobavit_zadachu(baza, tekst="Закрыта грубость", kopiya_upr='["grubost"]', **obshchie)
    ruk = dobavit_zadachu(baza, tekst="Закрыто к руководству", kopiya_upr='["rukovodstvo"]', **obshchie)
    with soedinenie(baza) as conn, conn:                                            # хозяин грубости и «к руководству» - управляющий
        conn.execute("UPDATE zadachi SET komu = 'upravlyayushchij' WHERE otzyv_id IN (?, ?)", (grub, ruk))
        conn.execute("UPDATE razbor SET komu = 'administrator' WHERE otzyv_id IN (?, ?)", (grub, ruk))
    obychnyj = dobavit_zadachu(baza, tekst="Обычный закрыт администратором", **obshchie)
    staryj = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Закрыт давно", **{
        **obshchie, "opublikovano_kogda": "2026-11-01T10:00:00+05:00"})
    with soedinenie(baza) as conn:
        vyp = {e["otzyv_id"]: e["vid"] for e in vazhnoe.vazhnoe_seychas(conn, KLINIKA_A)["vypolneno_nedelya"]}
    assert vyp == {opas: "опасный", grub: "грубость", ruk: "к руководству"}
    assert obychnyj not in vyp and staryj not in vyp
    # на экране «Выполнено важное за неделю» - важные по причинам «На разбор» (kopiya_upr), опубликованные за 7 дней; не
    # разобранные - с меткой «Ждёт разбора»; «Ваша работа» / «Разобрано за неделю» убраны
    with soedinenie(baza) as conn, conn:
        conn.execute("UPDATE razbor SET kopiya_upr = '[\"opasnyj\"]' WHERE otzyv_id = ?", (opas,))   # как пишет импорт
    razobran = dobavit_zadachu(baza, tekst="Разобран", kopiya_upr='["grubost"]', upr_razobrano="2026-12-08T10:00:00+05:00",
                               **obshchie)
    # ответ администратора, ещё не проверенный - с меткой «Ждёт проверки»
    admina = dobavit_zadachu(baza, tekst="Ответил администратор", kopiya_upr='["lechenie"]',
                             **{**obshchie, "zakryl": "администратор"})
    upr(klient_pustoj)
    t = klient_pustoj.get("/upravlyayushchij").text
    assert schet(t, "vypolneno") == 5 and set(stroki_ids(t, "vypolneno")) == {opas, grub, ruk, razobran, admina}
    # свой ответ управляющий не проверяет - у закрытых управляющим (zakryl) метки «Ждёт проверки» нет
    for i in (opas, grub, ruk):
        assert "Ждёт проверки" not in [m[0] for m in metki_stroki(t, i)]
    assert ("Ждёт проверки", "s1-ser") in metki_stroki(t, admina)
    assert "Ждёт проверки" not in [m[0] for m in metki_stroki(t, razobran)]
    assert "Выполнено важное за неделю" in t and "Важное за неделю" not in t
    assert "<h2>Ваша работа</h2>" not in t and "Разобрано за неделю" not in t
    admin = t[t.index("<h3>Работа администратора</h3>"):]                          # внутри «Обзора за период»
    assert "Старых отвечено за последние 7 дней: 0" in admin


# ---------- 8. порядок блоков постоянный ----------

def _poryadok(t):
    return sorted(BLOKI, key=lambda k: t.index(f'id="spisok-{k}"'))


def test_08_poryadok_blokov_odinakovyj_v_klinikah(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    # клиника А: просроченный «к руководству» у администратора (блока «От пациентов руководству» нет);
    # клиника Б: красный только «Требует внимания»
    dobavit_zadachu(baza, tekst="Директор, разберитесь", data="2026-12-01", kopiya_upr='["rukovodstvo"]',
                    srok="2026-12-02T23:59:59+05:00")
    dobavit_zadachu(baza, klinika_id=KLINIKA_B, komu="upravlyayushchij", tekst="Опасный Б", data="2026-12-01",
                    opasnyj='["vred"]')
    upr(klient_pustoj, KLINIKA_A)
    ta = klient_pustoj.get("/upravlyayushchij").text
    upr(klient_pustoj, KLINIKA_B)
    tb = klient_pustoj.get("/upravlyayushchij").text
    assert _poryadok(ta) == _poryadok(tb) == list(BLOKI)
    assert 'id="spisok-rukovodstvu"' not in ta and 'id="spisok-rukovodstvu"' not in tb
    assert klass_scheta(tb, "vnimanie") == "s1-hi"                                 # красное - цветом
    vse = klient_pustoj.get("/upravlyayushchij/vse").text                         # «Просмотреть все» - блоков нет
    assert not any(f'id="spisok-{k}"' in vse for k in BLOKI)
    assert 'id="spisok-rukovodstvu"' not in vse


# ---------- 9. темы человеку - по роли ----------

def test_09_temy_po_roli_vrach_i_administrator(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    dvoe = _kto(("врач", "bez_imeni"), ("администратор на ресепшене", "bez_imeni"))
    dobavit_zadachu(baza, tekst="Врач и администратор", data="2026-12-05", kopiya_upr='["grubost", "lechenie"]',
                    temy='["kachestvo", "zapis", "grubost", "dokumenty"]',
                    temy_nazvaniya='["Плохой результат лечения", "Проблемы с записью", "Грубость", "Документы"]',
                    syroe=dvoe)
    dobavit_zadachu(baza, tekst="Один врач", data="2026-12-06", kopiya_upr='["grubost"]',
                    temy='["zapis", "grubost"]', temy_nazvaniya='["Проблемы с записью", "Грубость"]',
                    syroe=_kto(("доктор", "bez_imeni")))
    # имя - только если оно есть в тексте отзыва
    dobavit_zadachu(baza, tekst="Имя и врач: Марат и доктор Иванов", data="2026-12-07", kopiya_upr='["grubost"]',
                    temy='["kachestvo", "zapis", "grubost", "dokumenty"]',
                    temy_nazvaniya='["Плохой результат лечения", "Проблемы с записью", "Грубость", "Документы"]',
                    syroe=_kto(("Марат", "naiden"), ("Доктор Иванов", "naiden")))
    lyudi = {c["podpis"]: dict(c["temy"]) for c in _sotrudniki(baza)["lyudi"]}
    assert lyudi["Врач"] == {"Плохой результат лечения": 1, "Грубость": 2, "Проблемы с записью": 1}   # один в отзыве - все темы
    assert lyudi["Администратор"] == {"Проблемы с записью": 1, "Грубость": 1}
    assert lyudi["Доктор Иванов"] == {"Плохой результат лечения": 1, "Грубость": 1}                    # роль по слову «доктор»
    assert lyudi["Марат"] == {"Грубость": 1, "Документы": 1}                                           # роль неизвестна
    assert set(kopiya.TEMY_ROLI) == {"врач", "администратор"}
