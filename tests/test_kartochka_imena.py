"""Порядок карточки («Что писать», «Чего не писать» раскрыты и стоят перед черновиком),
имена авторов из таблиц сбора отзывов (kabinet/avtory.py), пометок демо на экране нет, ряды кнопок. Таблицы сбора -
временные файлы; исходные таблицы сбора (вне репозитория) не читаются."""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from kabinet import avtory, importer, nastrojki

ZAGOLOVOK = "город;клиника;файл;автор;отзывов_у_автора;звёзд;дата;изменён;подтверждён;посещений;nepodtv_u_kliniki;tekst"
TEKST_CSV = "Спасибо врачу Айгерим Маратовне за лечение зуба, всё прошло без боли и быстро, рекомендую клинику всем знакомым"
TEKST_KAB = "Спасибо врачу [врач] за лечение зуба, всё прошло без боли и быстро, рекомендую клинику всем знакомым"


def napisat_csv(put, stroki):
    """stroki: (город, клиника, автор, звёзд, дата, текст). UTF-8 с BOM, «;», как таблицы сбора."""
    with open(put, "w", encoding="utf-8-sig", newline="") as f:
        f.write(ZAGOLOVOK + "\r\n")
        for g, k, a, z, d, t in stroki:
            f.write(f'{g};{k};f;{a};3;{z};{d};0;1;1;0;"{t}"\r\n')


def ist(avtor, data="2026-11-20", zvezd="5", tekst=TEKST_CSV):
    return {"gorod": "Алматы", "klinika": "011 Тест", "avtor": avtor, "zvezd": zvezd, "data": data, "tekst": tekst}


# ---------- сопоставление ----------

def test_01_sopostavlenie_obezlichennogo_teksta():
    otzyvy = [{"id": 1, "data": "2026-11-20", "zvezd": 5, "tekst": TEKST_KAB}]
    assert avtory.sopostavit(otzyvy, [ist("Дина Ким")]) == {1: "Дина Ким"}
    assert avtory.sopostavit(otzyvy, [ist("Дина Ким", zvezd="4")]) == {1: ""}                    # другие звёзды
    assert avtory.sopostavit(otzyvy, [ist("Дина Ким", data="2026-11-21")]) == {1: ""}            # другая дата
    assert avtory.sopostavit(otzyvy, [ist("Дина Ким", tekst="Ужасно, никому не советую идти сюда")]) == {1: ""}   # не похож


def test_02_dva_otzyva_v_odin_den_kazhdomu_svoe_imya():
    vtoroj = "Долго ждали в очереди у кабинета, администратор не извинилась и не объяснила причину задержки"
    otzyvy = [{"id": 1, "data": "2026-11-20", "zvezd": 5, "tekst": vtoroj},
              {"id": 2, "data": "2026-11-20", "zvezd": 5, "tekst": TEKST_KAB}]
    istochnik = [ist("Дина Ким"), ist("Олег Пак", tekst=vtoroj)]
    assert avtory.sopostavit(otzyvy, istochnik) == {1: "Олег Пак", 2: "Дина Ким"}
    # одна строка источника - одному отзыву: второй такой же отзыв имени не получает
    dubl = [{"id": 1, "data": "2026-11-20", "zvezd": 5, "tekst": TEKST_KAB}, {"id": 2, "data": "2026-11-20", "zvezd": 5, "tekst": TEKST_KAB}]
    assert sorted(avtory.sopostavit(dubl, [ist("Дина Ким")]).values()) == ["", "Дина Ким"]


def test_03_stroki_kliniki_po_nachalu_nazvaniya_i_gorodu():
    vse = [ist("А"), {**ist("Б"), "klinika": "011 Тест Дент"}, {**ist("В"), "klinika": "012 Другая"},
           {**ist("Г"), "gorod": "Уральск", "klinika": "011 Тестовая"}]
    assert [r["avtor"] for r in avtory.stroki_kliniki(vse[:1] + vse[2:], "011 Тест", "Алматы")] == ["А"]
    assert avtory.stroki_kliniki(vse, "011 Тест", "Алматы") == []        # начало подходит к двум клиникам - имён нет
    assert avtory.stroki_kliniki(vse, "", "Алматы") == []


def test_04_chtenie_csv_s_bom_i_mnogostrochnym_tekstom(tmp_path):
    f = tmp_path / "gorod.csv"
    napisat_csv(f, [("Алматы", "011 Тест", "Дина  Ким", "5", "2026-11-20", "первая строка\nвторая строка")])
    stroki = avtory.chitat_csv(f)
    assert len(stroki) == 1 and stroki[0]["avtor"] == "Дина Ким" and stroki[0]["tekst"] == "первая строка\nвторая строка"
    assert avtory.chitat_csv(tmp_path / "net.csv") == []


# ---------- импорт: имя в базе, повторный импорт дозаполняет ----------

def _konfig(okruzhenie, **polya_a):
    konfig = json.loads(okruzhenie["kliniki"].read_text(encoding="utf-8"))
    konfig[0].update(polya_a)
    okruzhenie["kliniki"].write_text(json.dumps(konfig, ensure_ascii=False), encoding="utf-8")


def _avtory_bazy(okruzhenie):
    with closing(sqlite3.connect(str(okruzhenie["baza"]))) as conn:
        return dict(conn.execute("SELECT tekst, avtor FROM otzyvy WHERE klinika_id = 1").fetchall())


@pytest.fixture
def s_imenami(okruzhenie, monkeypatch):
    monkeypatch.delenv("KABINET_BEZ_IMEN", raising=False)
    fajl = okruzhenie["papka"] / "a.jsonl"
    fajl.write_text("\n".join(json.dumps(z, ensure_ascii=False) for z in (
        {"data": "2026-11-20", "zvezd": "5", "tekst": TEKST_KAB, "put": "хороший", "komu": "координатор", "otvet": "Спасибо!"},
        {"data": "2026-11-21", "zvezd": "1", "tekst": "Без пары в таблице сбора", "put": "плохой", "komu": "координатор"},
    )), encoding="utf-8")
    csv_f = okruzhenie["papka"] / "almaty.csv"
    napisat_csv(csv_f, [("Алматы", "011 Тест Дент", "Дина Ким", "5", "2026-11-20", TEKST_CSV),
                        ("Алматы", "099 Чужая", "Чужой Автор", "1", "2026-11-21", "Без пары в таблице сбора")])
    _konfig(okruzhenie, istochnik=str(fajl))
    return okruzhenie, csv_f


def test_05_import_bez_polya_imeni_net_povtornyj_import_dozapolnyaet(s_imenami):
    okruzhenie, csv_f = s_imenami
    importer.importirovat_vse()
    assert set(_avtory_bazy(okruzhenie).values()) == {None}                        # поля "istochnik_csv" нет - не искали
    _konfig(okruzhenie, istochnik_csv=str(csv_f), nazvanie_v_csv="011 Тест")
    a = next(i for i in importer.importirovat_vse() if i["kod"] == "a")
    assert _avtory_bazy(okruzhenie) == {TEKST_KAB: "Дина Ким", "Без пары в таблице сбора": ""}   # чужая клиника не берётся
    assert a["imen"] == 1


def test_06_imya_na_ekrane_i_poisk(s_imenami):
    okruzhenie, csv_f = s_imenami
    _konfig(okruzhenie, istochnik_csv=str(csv_f), nazvanie_v_csv="011 Тест")
    from kabinet.app import app
    with TestClient(app, follow_redirects=False) as kl:                                 # импорт при старте
        assert vojti(kl, 1, "администратор", PAROL_ADMIN).status_code == 303
        t = kl.get("/otzyvy").text
        assert '<span class="avtor">Дина Ким</span>' in t
        najdeno = kl.get("/otzyvy", params={"q": "ким"}).text                          # поиск по автору, без учёта регистра
        assert "Дина Ким" in najdeno and "Без пары" not in najdeno
        oid = int(re.search(r'href="/otzyv/(\d+)"', najdeno).group(1))
        assert "автор: Дина Ким" in kl.get(f"/otzyv/{oid}").text
        assert vojti(kl, 1, "управляющий", PAROL_UPRAV).status_code == 303
        assert "автор: Дина Ким" in kl.get(f"/otzyv/{oid}").text
        assert '<span class="avtor">Дина Ким</span>' in kl.get("/upravlyayushchij/vse").text


def test_07_demo_imena_iz_demo_nabora(okruzhenie, monkeypatch):
    monkeypatch.delenv("KABINET_BEZ_IMEN", raising=False)
    importer.importirovat_vse()                                                         # клиники в базе
    demo_csv = okruzhenie["papka"] / "demo.csv"
    napisat_csv(demo_csv, [("Алматы", "Демо-набор", "Лунная Душа", "1", "2026-11-13", "Остались неприятные впечатления от приёма")])
    monkeypatch.setenv("KABINET_DEMO_CSV", str(demo_csv))
    oid = dobavit_zadachu(okruzhenie["baza"], data="2026-11-13", zvezd=1, tekst="Остались неприятные впечатления от приёма", demo=1)
    svoj = dobavit_zadachu(okruzhenie["baza"], data="2026-11-13", zvezd=1, tekst="Остались неприятные впечатления от приёма")
    with closing(sqlite3.connect(str(okruzhenie["baza"]))) as conn:
        assert avtory.prostavit(conn, 1, {"gorod": "Алматы"}, nastrojki.KOREN) == 1
        imena = dict(conn.execute("SELECT id, avtor FROM otzyvy WHERE id IN (?, ?)", (oid, svoj)).fetchall())
    assert imena == {oid: "Лунная Душа", svoj: None}           # свой отзыв демо-набором не подписывается; полей клиники нет


def test_08_nastoyashchij_kliniki_json_bez_tablic_sbora():
    """Демо Test Clinic: у Test Clinic нет таблиц сбора с именами настоящих авторов (istochnik_csv) - имена
    в демо выдуманные, из самих записей набора (поле avtor)."""
    konfig = json.loads((nastrojki.KOREN / "kabinet" / "kliniki.json").read_text(encoding="utf-8"))
    for k in konfig:
        assert not k.get("istochnik_csv") and not k.get("nazvanie_v_csv"), k["kod"]


# ---------- порядок карточки ----------

@pytest.mark.parametrize("rol,parol", [("администратор", PAROL_ADMIN), ("управляющий", PAROL_UPRAV)])
def test_09_poryadok_kartochki(klient, okruzhenie, rol, parol):
    oid = dobavit_zadachu(okruzhenie["baza"], komu="administrator", otvet="Черновик ответа клиники",
                          obrazec="Образец", zadacha_obratilsya="Позвонить")
    assert vojti(klient, 1, rol, parol).status_code == 303
    t = klient.get(f"/otzyv/{oid}").text
    # слева отзыв и «Пациент вышел на связь»; справа «Что сделать» -> «Рекомендации к ответу» (что писать, чего не
    # писать) -> вариант ответа -> [Открыть на площадке] [Опубликовал] -> «Передать …» -> заметки
    poryadok = ['<section class="blok-otzyv">', 'id="obratilsya"', "<h4>Что сделать</h4>",
                "<summary>Рекомендации к ответу</summary>", "<h4>Что писать</h4>", "<h4>Чего не писать</h4>",
                "<h4>Вариант ответа</h4>", "data-chernovik", "Скопировать", ">Открыть на площадке</a>",
                "<summary>Заметки (не публикуются)</summary>"]
    if rol == "администратор":
        # форма «Опубликовал» (слово есть и в скрытом предупреждении о несохранённой правке - ищем форму)
        poryadok[10:10] = ['class="forma-dejstvie"']
        poryadok[-1:-1] = ['<summary class="b">Передать управляющему</summary>']
    else:
        poryadok[10:10] = ['action="/upravlyayushchij/otzyv/']
        poryadok[-1:-1] = ['<summary class="b">Передать администратору</summary>']
    mesta = [t.index(m) for m in poryadok]
    assert mesta == sorted(mesta), list(zip(poryadok, mesta))
    assert "Действия управляющего" not in t and "<summary>Что важно</summary>" not in t
    assert "<summary>Проверка черновика</summary>" not in t


# ---------- «демо» нет ни на одной странице; ряды кнопок ----------

def test_10_slova_demo_net_na_stranicah_obeih_rolej(klient, okruzhenie):
    baza = okruzhenie["baza"]
    ids = [dobavit_zadachu(baza, demo=1, tekst="Жарко в коридоре, поставьте кулер", predlozhenie=1),
           dobavit_zadachu(baza, demo=1, komu="upravlyayushchij", opasnyj='["vred"]', tekst="Опасный из набора"),
           dobavit_zadachu(baza, demo=1, status="otvechena", opublikovano_kogda="2026-11-30T10:00:00+05:00", tekst="Отвеченный")]
    stranicy = {"администратор": (PAROL_ADMIN, ["/spisok", "/spisok/vse", "/otzyvy", "/otzyvy?moi=1"]),
                "управляющий": (PAROL_UPRAV, ["/upravlyayushchij", "/upravlyayushchij/vse",
                                              "/upravlyayushchij/vse?period=vse"])}
    for rol, (parol, puti) in stranicy.items():
        assert vojti(klient, 1, rol, parol).status_code == 303
        for put in puti + [f"/otzyv/{i}" for i in ids]:
            r = klient.get(put)
            assert r.status_code == 200, (rol, put, r.status_code)
            vidimyj = re.sub(r"<[^>]+>", " ", r.text).lower()
            assert "демо" not in vidimyj and "из другой клиники" not in vidimyj and "из других клиник" not in vidimyj, (rol, put)
    with closing(sqlite3.connect(str(baza))) as conn:                   # пометка в базе осталась (раскладка, --ubrat-demo)
        assert conn.execute("SELECT COUNT(*) FROM otzyvy WHERE demo = 1").fetchone()[0] == 3


def _ekran_upr(klient):
    assert vojti(klient, 1, "управляющий", PAROL_UPRAV).status_code == 303
    return klient.get("/upravlyayushchij").text


def test_12_sdelano_za_nedelyu(klient, okruzhenie):
    # важные, опубликованные за 7 дней; не разобранный - с «Ждёт разбора», разобранный - без; старше - нет
    from datetime import timedelta
    from ekran_upr import metki_stroki, razdel, schet, stroki_ids
    from kabinet import obshchee
    baza, seychas = okruzhenie["baza"], obshchee.seychas()
    kogda = lambda dnej: (seychas - timedelta(days=dnej)).isoformat(timespec="seconds")
    opub = dict(status="otvechena", kopiya_upr='["grubost"]', data=(seychas - timedelta(days=10)).date().isoformat())
    zhdet = dobavit_zadachu(baza, tekst="Нагрубили ЖДЁТ", opublikovano_kogda=kogda(1), **opub)
    razobran = dobavit_zadachu(baza, tekst="Нагрубили РАЗОБРАН", opublikovano_kogda=kogda(2), upr_razobrano=kogda(1), **opub)
    davno = dobavit_zadachu(baza, tekst="Нагрубили ДАВНО", opublikovano_kogda=kogda(8), **opub)
    obychnyj = dobavit_zadachu(baza, tekst="Обычный отвечен", status="otvechena", opublikovano_kogda=kogda(1))
    t = _ekran_upr(klient)
    assert "Выполнено важное за неделю" in t and "Важное за неделю" not in t and "Разобрано за неделю" not in t and "Ваша работа" not in t
    assert sorted(stroki_ids(t, "vypolneno")) == sorted([zhdet, razobran]) and schet(t, "vypolneno") == 2
    sdelano = razdel(t, "vypolneno")
    stroka = lambda i: sdelano[sdelano.index(f'href="/otzyv/{i}"'):].split("</a>")[0]
    assert ">Ждёт проверки<" in stroka(zhdet) and ">Ждёт проверки<" not in stroka(razobran)
    assert davno not in stroki_ids(t, "vypolneno") and obychnyj not in stroki_ids(t, "vypolneno")
    # «Разобрал» снимает метку: строка остаётся в списке, метки нет
    assert klient.post(f"/upravlyayushchij/otzyv/{zhdet}/razobral", data={"zametka": ""}).status_code == 303
    t = klient.get("/upravlyayushchij").text
    sdelano = razdel(t, "vypolneno")
    assert zhdet in stroki_ids(t, "vypolneno") and ">Ждёт проверки<" not in sdelano
    # кнопки «Отвеченные» под списком больше нет - вкладка в шапке
    assert '<a class="knopka" href="/otvechennye">' not in t and t.count('href="/otvechennye"') == 0   # «Отвеченных» в шапке управляющего нет
    assert ("Ждёт проверки", "s1-ser") not in metki_stroki(t, zhdet)


def test_13_vnimanie_dve_svernutye_chasti(klient, okruzhenie):
    from ekran_upr import klass_scheta, razdel, schet, stroki_ids
    baza = okruzhenie["baza"]
    otvetit = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Опасный ОТВЕТИТЬ", opasnyj='["vred"]',
                              kopiya_upr='["opasnyj"]')
    razobrat = dobavit_zadachu(baza, tekst="Грубость РАЗОБРАТЬ", status="otvechena", kopiya_upr='["grubost"]',
                               opublikovano_kogda="2026-12-01T10:00:00+05:00")
    t = _ekran_upr(klient)
    assert 'id="spisok-na-razbor"' not in t and ">На проверку<" not in t
    # в клинике А есть и отзывы из tests/dannye; число блока - три части
    assert schet(t, "vnimanie") == schet(t, "otvetit") + schet(t, "razobrat") + schet(t, "prosrocheno-admin")
    assert otvetit in stroki_ids(t, "otvetit") and otvetit not in stroki_ids(t, "razobrat")
    assert razobrat in stroki_ids(t, "razobrat") and razobrat not in stroki_ids(t, "otvetit")
    assert klass_scheta(t, "otvetit") == "s1-hi" and klass_scheta(t, "vnimanie") == "s1-hi"
    assert ">Ждёт проверки<" in razdel(t, "razobrat")
    assert '<span class="spisok-nazvanie">Проверить</span>' in t and "Разобрать</span>" not in t
    # новый порядок - сразу за «Требует вашего внимания» идёт «На что жалуются и почему уходят»
    blok = t[t.index('id="spisok-vnimanie"'):t.index('id="spisok-zhaloby"')]
    for kod in ("otvetit", "razobrat"):                             # части - отдельные details без open
        assert re.search(rf'id="spisok-{kod}">\s*<details>', blok), kod
    assert blok.count("<details open") == 1        # раскрыт только сам блок (не пуст), части свёрнуты
    assert blok.index('id="spisok-otvetit"') < blok.index('id="spisok-razobrat"')          # «Ответить» сверху
    # обзор сверху; на «Просмотреть все отзывы» блоков дашборда нет.
    # Порядок: жалобы, нехватка, «Сотрудники», «Выполнено важное за неделю» последним
    poryadok = [t.index(m) for m in ("<h2>Статистика за период</h2>", 'id="spisok-vnimanie"', 'id="spisok-zhaloby"',
                                      'id="spisok-nehvatka"', 'id="spisok-sotrudniki"', 'id="spisok-vypolneno"')]
    assert poryadok == sorted(poryadok)
    vse = klient.get("/upravlyayushchij/vse").text
    assert 'id="spisok-na-razbor"' not in vse and 'id="spisok-razobrat"' not in vse


def test_11_ryady_knopok_s_otstupom(klient, okruzhenie):
    css = (nastrojki.KOREN / "kabinet" / "static" / "stil.css").read_text(encoding="utf-8")
    assert re.search(r"a\.knopka\s*\{[^}]*display:\s*inline-block", css)        # padding ссылки-кнопки раздвигает строку
    assert re.search(r"\.ryad-knopok\s*\{[^}]*margin:\s*14px 0", css)
    assert vojti(klient, 1, "управляющий", PAROL_UPRAV).status_code == 303
    t = klient.get("/upravlyayushchij").text
    assert "Посмотреть все отзывы" not in t           # кнопка-дубль убрана (было - ряд кнопок с ней)
    assert '<a class="knopka" href="/otvechennye">' not in t
