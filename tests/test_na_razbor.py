"""«Грубость» -> копия управляющему -> блок «На разбор», «Разобрал» с заметкой, «Повторяется».

Отвечает администратор в обычный срок, но управляющий видит копию: жалобы на персонал он должен видеть. Маршрут и сроки
отзыва с причиной не меняются.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from ekran_upr import klass_scheta, metki_stroki, razdel, schet, stroki_ids, vidimo
from kabinet import baza as modul_bazy
from kabinet import kopiya, nastrojki, obshchee
from svodka_pomoshch import novaya_baza, otzyv, soedinenie

KLINIKA_A, KLINIKA_B = 1, 2
SEJCHAS = datetime(2026, 12, 1, 12, 0, tzinfo=obshchee.TZ)


def _zapis(tekst, data, temy, **dop):
    z = {"data": data, "zvezd": "2", "tekst": tekst, "put": "плохой", "komu": "координатор",
         "srok": "до конца следующего дня", "temy": temy}
    z.update(dop)
    return z


@pytest.fixture
def vremya(monkeypatch):
    monkeypatch.setattr(obshchee, "seychas", lambda: SEJCHAS)


@pytest.fixture
def klient_razbor(okruzhenie, vremya):
    """Клинике А - три записи цепочки, клинике Б - пустой файл; приложение импортирует их при старте."""
    papka = okruzhenie["papka"]
    fajl_a = papka / "razbor-a.jsonl"
    stroki = [
        _zapis("ГРУБ-1 администратор нагрубила на входе", "2026-11-28", ["grubost", "ozhidanie"]),
        _zapis("БЕЗ-ГРУБ долго ждали приёма", "2026-11-28", ["ozhidanie"]),
        _zapis("ГРУБ-СТАРЫЙ нагрубили год назад", "2025-10-15", ["grubost"]),
    ]
    fajl_a.write_text("\n".join(json.dumps(s, ensure_ascii=False) for s in stroki), encoding="utf-8")
    fajl_b = papka / "razbor-b.jsonl"
    fajl_b.write_text("", encoding="utf-8")
    konfig = json.loads(okruzhenie["kliniki"].read_text(encoding="utf-8"))
    konfig[0]["istochnik"], konfig[1]["istochnik"] = str(fajl_a), str(fajl_b)
    okruzhenie["kliniki"].write_text(json.dumps(konfig, ensure_ascii=False), encoding="utf-8")
    from kabinet.app import app
    with TestClient(app, follow_redirects=False) as c:
        yield c


def stroka_bazy(baza, nachalo_teksta):
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute(
            "SELECT o.id AS otzyv_id, r.kopiya_upr, r.komu AS razbor_komu, z.komu, z.srok, z.srok_polnyj, z.status "
            "FROM otzyvy o JOIN razbor r ON r.otzyv_id = o.id JOIN zadachi z ON z.otzyv_id = o.id "
            "WHERE o.tekst LIKE ?", (nachalo_teksta + "%",)).fetchone()


def ekran(klient) -> str:
    return klient.get("/upravlyayushchij").text


# «На разбор» - только после публикации; тестам, которые смотрят
# сам блок «На разбор», задача нужна опубликованной («отвечена»)
OPUB = {"status": "otvechena", "opublikovano_kogda": "2026-11-30T10:00:00+05:00"}


def opublikovat_v_baze(baza, otzyv_id):
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        conn.execute("UPDATE zadachi SET status = 'otvechena', opublikovano_kogda = ? WHERE otzyv_id = ?",
                     (OPUB["opublikovano_kogda"], otzyv_id))


def blok(klient) -> str:
    """Секция списка «На разбор» экрана управляющего (свёрнутый список)."""
    return razdel(ekran(klient), "na-razbor")


def test_01_import_grubost_dayot_prichinu_a_marshrut_ne_menyaet(klient_razbor, okruzhenie):
    baza = okruzhenie["baza"]
    grub, bez = stroka_bazy(baza, "ГРУБ-1"), stroka_bazy(baza, "БЕЗ-ГРУБ")
    assert json.loads(grub["kopiya_upr"]) == ["grubost"]
    assert json.loads(bez["kopiya_upr"]) == []
    # грубость персонала - тоже управляющему: хозяин - управляющий;
    # управляющему сроки не ставятся - срока нет (у близнеца - есть)
    assert (grub["komu"], bez["komu"]) == ("upravlyayushchij", "administrator")
    assert grub["srok"] is None and grub["srok_polnyj"] is None and bez["srok"]
    assert grub["status"] == "otkryta"


def test_02_upravlyayushchij_vidit_gruboct_v_na_razbor(klient_razbor, okruzhenie):
    assert vojti(klient_razbor, KLINIKA_A, "управляющий", PAROL_UPRAV).status_code == 303
    otzyv_id = stroka_bazy(okruzhenie["baza"], "ГРУБ-1")["otzyv_id"]
    t = ekran(klient_razbor)
    assert schet(t, "na-razbor") == 0 and "ГРУБ-1" not in razdel(t, "na-razbor")   # до публикации нет
    opublikovat_v_baze(okruzhenie["baza"], otzyv_id)
    t = ekran(klient_razbor)
    b = razdel(t, "na-razbor")
    assert schet(t, "na-razbor") == 1 and ("Грубость", "s1-hi") in metki_stroki(t, otzyv_id)     # одна строка, бейдж
    assert "ГРУБ-1 администратор нагрубила на входе" in b
    assert "БЕЗ-ГРУБ" not in b and "ГРУБ-СТАРЫЙ" not in b                 # без причины и старше 12 месяцев - нет
    assert f'href="/otzyv/{otzyv_id}"' in b
    assert klient_razbor.get(f"/otzyv/{otzyv_id}").status_code == 200


def test_03_drugaya_klinika_ne_vidit(klient_razbor):
    assert vojti(klient_razbor, KLINIKA_B, "управляющий", PAROL_UPRAV).status_code == 303
    t = ekran(klient_razbor)
    assert schet(t, "na-razbor") == 0 and "ГРУБ-1" not in razdel(t, "na-razbor")


def test_04_poryadok_na_ekrane_i_shablon_bez_style_i_safe(klient_razbor):
    assert vojti(klient_razbor, KLINIKA_A, "управляющий", PAROL_UPRAV).status_code == 303
    t = klient_razbor.get("/upravlyayushchij").text
    # просроченный ГРУБ-1 ещё не опубликован - «На разбор» пуст и красным не поднимается
    assert schet(t, "na-razbor") == 0 and klass_scheta(t, "na-razbor") != "s1-hi"
    assert t.index('id="spisok-vnimanie"') < t.index('id="spisok-vypolneno"')
    # шаблона _na_razbor.html нет («На разбор» - часть «Проверить» в _vnimanie.html)


def test_05_staraya_baza_poluchaet_kolonki(tmp_path):
    put = tmp_path / "staraya.db"
    staraya = (modul_bazy.SHEMA.replace(",\n    kopiya_upr TEXT", "")
               .replace(",\n    upr_razobrano TEXT,\n    upr_zametka TEXT", ""))
    assert staraya != modul_bazy.SHEMA
    with closing(sqlite3.connect(str(put))) as conn, conn:
        conn.executescript(staraya)
        assert "kopiya_upr" not in {r[1] for r in conn.execute("PRAGMA table_info(razbor)")}
        modul_bazy.sozdat_shemu(conn)
        assert "kopiya_upr" in {r[1] for r in conn.execute("PRAGMA table_info(razbor)")}
        zadachi = {r[1] for r in conn.execute("PRAGMA table_info(zadachi)")}
        assert {"upr_razobrano", "upr_zametka"} <= zadachi
        modul_bazy.sozdat_shemu(conn)       # повтор безопасен
        assert conn.execute("PRAGMA user_version").fetchone()[0] == modul_bazy.VERSIYA_SHEMY >= 3


# ---------- «кто» ----------

def _kto(imya_ili_rol, status):
    return {"kto": [{"kak_v_otzyve": imya_ili_rol, "status": status}]}


@pytest.mark.parametrize("razbor, ozhidaemo", [
    (_kto("Исабекова Ботагоз", "naiden"), "Исабекова Ботагоз"),
    (_kto("девушки на ресепшене", "bez_imeni"), "администратор"),
    (_kto("менеджеры по записи", "bez_imeni"), "администратор"),
    (_kto("врач", "bez_imeni"), "врач"),
    (_kto("медсестре", "bez_imeni"), "персонал"),
    ({"kto": [], "grubost_kto": "vrach"}, "врач"),
    ({"grubost_kto": "personal"}, "персонал"),
    ({}, "не указано"),
    ({"kto": "плохо"}, "не указано"),
    ({"kto": [5, None, "x"]}, "не указано"),
    ({"kto": [{"kak_v_otzyve": None, "status": None}]}, "не указано"),
    (None, "не указано"),
    ("строка", "не указано"),
])
def test_06_kto(razbor, ozhidaemo):
    assert kopiya.kto(razbor)["tekst"] == ozhidaemo


@pytest.mark.parametrize("a, b", [
    ("Дамира", "Дамиры"), ("Алтынай Кайратовна", "Алтынай Кайратовну"), ("Болат Оразбаевич", "Болата Оразбаевича"),
    ("Дамир", "Дамира"), ("Иванова  Анна", "иванова анна"), ("Ёлкина Анна", "елкина анна"),
])
def test_07_osnova_imeni_sklevaet_padezhi(a, b):
    assert kopiya.osnova_imeni(a) == kopiya.osnova_imeni(b) != ""


@pytest.mark.parametrize("a, b", [
    ("Дамир", "Дамели"), ("Дамир", "Дамир Ержанович"), ("Айгуль", "Айгерим"), ("Болат Оразбаевич", "Болат Серикович"),
])
def test_08_osnova_imeni_raznyh_lyudej_ne_sklevaet(a, b):
    assert kopiya.osnova_imeni(a) != kopiya.osnova_imeni(b)


# ---------- «Разобрал» ----------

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


def syroe_kto(**razbor) -> str:
    return json.dumps({"razbor": razbor}, ensure_ascii=False)


def zadacha_razbora(baza, kody, **polya):
    return dobavit_zadachu(baza, kopiya_upr=json.dumps(kody), **polya)


def upr(klient, klinika=KLINIKA_A):
    assert vojti(klient, klinika, "управляющий", PAROL_UPRAV).status_code == 303


def adm(klient, klinika=KLINIKA_A):
    assert vojti(klient, klinika, "администратор", PAROL_ADMIN).status_code == 303


def zadacha_v_bazе(baza, otzyv_id):
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        return dict(conn.execute("SELECT * FROM zadachi WHERE otzyv_id = ?", (otzyv_id,)).fetchone())


def test_09_stroka_pokazyvaet_kto_i_sostoyanie_otveta(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    a = zadacha_razbora(baza, ["grubost"], tekst="Первый отзыв", syroe=syroe_kto(**_kto("Исабекова Ботагоз", "naiden")))
    b = zadacha_razbora(baza, ["lechenie"], tekst="Второй отзыв", status="otvechena")
    c = zadacha_razbora(baza, ["grubost"], tekst="Третий отзыв", status="korotkij_opublikovan")
    d = zadacha_razbora(baza, ["grubost"], tekst="Четвёртый отзыв", status="otvechena",
                        syroe=syroe_kto(**_kto("Исабекова Ботагоз", "naiden")))
    upr(klient_pustoj)
    ekr = ekran(klient_pustoj)
    t = razdel(ekr, "na-razbor")
    assert "кто:" not in t and "ответа ещё нет" not in t                      # кто и состояние ответа - в карточке
    # открытый (a) и с одним коротким ответом (c) ещё не опубликованы - их в «На разбор» нет
    assert schet(ekr, "na-razbor") == 2 and sorted(stroki_ids(ekr, "na-razbor")) == sorted([b, d])
    # в части «Разобрать» первой стоит жёлтая метка «Ждёт разбора»;
    # «Ждёт проверки» - серая, жалобы - красные
    assert [m for m in metki_stroki(ekr, b) if m[1] != "s1-ser" or m[0] == "Ждёт проверки"][:2] == [("Ждёт проверки", "s1-ser"), ("Жалоба на лечение", "s1-hi")]
    assert [m for m in metki_stroki(ekr, d) if m[1] != "s1-ser" or m[0] == "Ждёт проверки"][:2] == [("Ждёт проверки", "s1-ser"), ("Грубость", "s1-hi")]  # «Грубость» (было «Жалоба на сотрудника»)
    ka, kb, kc, kd = (klient_pustoj.get(f"/otzyv/{i}").text for i in (a, b, c, d))
    # «Кто в отзыве:»; строки «ответ администратора: ответил ✓» нет (в блок попадают отвеченные)
    assert "Кто в отзыве: Исабекова Ботагоз" in kd and "ответил ✓" not in kd
    # жалоба только на лечение без имени - «врач» (правило kopiya.kto с кодом lechenie)
    assert "Кто в отзыве: врач" in kb and "Кто в отзыве: не указано" not in kb
    for k in (ka, kc):                                                        # блока «На разбор» в карточке ещё нет
        assert "/prosmotreno" not in k and "Ещё не просмотрено" not in k
    for i in (b, d):
        assert f'href="/otzyv/{i}"' in t
    for i in (a, c):
        assert f'href="/otzyv/{i}"' not in t


def test_10_razobral_pishet_zametku_i_ne_trogaet_status_i_sroki(klient_pustoj, okruzhenie, monkeypatch):
    baza = okruzhenie["baza"]
    oid = zadacha_razbora(baza, ["grubost"], tekst="Нагрубили", srok="2026-12-02T23:59:59+05:00", **OPUB)
    do = zadacha_v_bazе(baza, oid)
    upr(klient_pustoj)
    r = klient_pustoj.post(f"/upravlyayushchij/otzyv/{oid}/razobral", data={"zametka": "  Поговорил с сотрудником  "})
    assert r.status_code == 303 and r.headers["location"] == "/upravlyayushchij"
    posle = zadacha_v_bazе(baza, oid)
    assert posle["upr_razobrano"] == SEJCHAS.isoformat(timespec="seconds")
    assert posle["upr_zametka"] == "Поговорил с сотрудником"
    for pole in ("status", "srok", "srok_polnyj", "komu", "staryj", "vydano_den"):
        assert posle[pole] == do[pole], pole
    ekr = ekran(klient_pustoj)
    assert schet(ekr, "na-razbor") == 0 and "Просмотрено (1)" in vidimo(razdel(ekr, "na-razbor"))
    karta = klient_pustoj.get(f"/otzyv/{oid}").text                           # заметка и время - в карточке
    assert "Поговорил с сотрудником" in karta and "Просмотрено 01.12 12:00" in karta
    # повторное нажатие: заметка новая, время первого «Разобрал» прежнее
    monkeypatch.setattr(obshchee, "seychas", lambda: SEJCHAS + timedelta(hours=3))
    klient_pustoj.post(f"/upravlyayushchij/otzyv/{oid}/razobral", data={"zametka": "Вторая заметка"})
    snova = zadacha_v_bazе(baza, oid)
    assert snova["upr_zametka"] == "Вторая заметка" and snova["upr_razobrano"] == posle["upr_razobrano"]


def test_11_razobral_bez_zametki(klient_pustoj, okruzhenie):
    oid = zadacha_razbora(okruzhenie["baza"], ["lechenie"], tekst="О лечении", **OPUB)
    upr(klient_pustoj)
    assert klient_pustoj.post(f"/upravlyayushchij/otzyv/{oid}/razobral").status_code == 303
    assert schet(ekran(klient_pustoj), "na-razbor") == 0
    assert "без заметки" in klient_pustoj.get(f"/otzyv/{oid}").text


def test_12_prava_i_proverki_razobral(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    svoj = zadacha_razbora(baza, ["grubost"], tekst="Свой", **OPUB)
    chuzhoj = zadacha_razbora(baza, ["grubost"], tekst="Чужой", klinika_id=KLINIKA_B, **OPUB)
    bez_prichin = zadacha_razbora(baza, [], tekst="Без причин", **OPUB)
    tolko_predlozhenie = zadacha_razbora(baza, ["predlozhenie"], tekst="Предложение", **OPUB)
    adm(klient_pustoj)
    assert klient_pustoj.post(f"/upravlyayushchij/otzyv/{svoj}/razobral", data={"zametka": "x"}).status_code == 403
    upr(klient_pustoj)
    assert klient_pustoj.post(f"/upravlyayushchij/otzyv/{chuzhoj}/razobral", data={"zametka": "x"}).status_code == 404
    assert klient_pustoj.post(f"/upravlyayushchij/otzyv/{svoj}/razobral", data={"zametka": "я" * 1001}).status_code == 400
    assert klient_pustoj.post(f"/upravlyayushchij/otzyv/{svoj}/razobral", data={"zametka": "я" * 1000}).status_code == 303
    for oid in (bez_prichin, tolko_predlozhenie):
        assert klient_pustoj.post(f"/upravlyayushchij/otzyv/{oid}/razobral", data={"zametka": "x"}).status_code == 400
        assert zadacha_v_bazе(baza, oid)["upr_razobrano"] is None
    assert zadacha_v_bazе(baza, chuzhoj)["upr_razobrano"] is None


def test_13_zametka_ne_vidna_administratoru(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    oid = zadacha_razbora(baza, ["grubost"], tekst="Нагрубили в регистратуре")
    adm(klient_pustoj)
    assert klient_pustoj.post(f"/otzyv/{oid}/opublikoval").status_code == 303        # администратор ответил
    upr(klient_pustoj)                    # «Разобрал» - только после публикации
    assert klient_pustoj.post(f"/upravlyayushchij/otzyv/{oid}/razobral", data={"zametka": "ЗАМЕТКА-СЕКРЕТ"}).status_code == 303
    adm(klient_pustoj)
    assert "ЗАМЕТКА-СЕКРЕТ" not in klient_pustoj.get(f"/otzyv/{oid}").text
    assert "ЗАМЕТКА-СЕКРЕТ" not in klient_pustoj.get("/spisok").text
    otvechennye = klient_pustoj.get("/otzyvy?moi=1&period=vse")      # (было /otvechennye)
    assert otvechennye.status_code == 200 and "Нагрубили в регистратуре" in otvechennye.text
    assert "ЗАМЕТКА-СЕКРЕТ" not in otvechennye.text
    with closing(sqlite3.connect(str(baza))) as conn:
        assert "ЗАМЕТКА-СЕКРЕТ" not in json.dumps(conn.execute("SELECT * FROM otvety").fetchall(), ensure_ascii=False)


def test_14_ekranirovanie_zametki_i_imeni(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    skript = "<script>alert(1)</script>"
    oid = zadacha_razbora(baza, ["grubost"], tekst="Отзыв", syroe=syroe_kto(**_kto("Иван <script>x</script>", "naiden")), **OPUB)
    upr(klient_pustoj)
    klient_pustoj.post(f"/upravlyayushchij/otzyv/{oid}/razobral", data={"zametka": skript})
    t = klient_pustoj.get(f"/otzyv/{oid}").text         # заметка и имя теперь в карточке управляющего
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in t and "&lt;script&gt;x&lt;/script&gt;" in t
    assert "<script>alert(1)</script>" not in t and "<script>x</script>" not in t


# ---------- «Повторяется» ----------

@pytest.fixture
def bd(tmp_path, vremya):
    return novaya_baza(tmp_path)


def povtory(baza, klinika=KLINIKA_A) -> list[str]:
    with soedinenie(baza) as conn:
        return [p["tekst"] for p in kopiya.na_razbor(conn, klinika)["povtory"]]


def grub(baza, data, kto_tekst, status="naiden", kody=("grubost",), **polya):
    return otzyv(baza, data, kopiya_upr=json.dumps(list(kody)),
                 syroe=syroe_kto(**_kto(kto_tekst, status)), **polya)


def test_15_povtoryaetsya_rol_dvazhdy_za_12_mesyacev(bd):
    grub(bd, "2026-11-20", "девушки на ресепшене", "bez_imeni")
    grub(bd, "2026-11-25", "администратор", "bez_imeni")
    grub(bd, "2025-11-01", "администратор", "bez_imeni")             # старше 12 месяцев - не считается
    assert povtory(bd) == ["Грубость: администратор — 2 за год"]


def test_16_odin_otzyv_ne_povtor_i_pustoj_spisok(bd):
    grub(bd, "2026-11-20", "Болат Оразбаевич")
    assert povtory(bd) == []


def test_17_padezhi_odin_chelovek(bd):
    grub(bd, "2026-11-20", "Дамира")
    grub(bd, "2026-11-21", "Дамиры")
    grub(bd, "2026-11-22", "Дамира")
    grub(bd, "2026-11-10", "Алтынай Кайратовна")
    grub(bd, "2026-11-11", "Алтынай Кайратовну")
    grub(bd, "2026-11-12", "Болат Оразбаевич")
    grub(bd, "2026-11-13", "Болата Оразбаевича")
    # самое частое написание: «Дамира» (2 из 3); при равенстве - более свежее
    assert povtory(bd) == ["Грубость: Дамира — 3 за год", "Грубость: Алтынай Кайратовну — 2 за год",
                           "Грубость: Болата Оразбаевича — 2 за год"]


def test_18_regist_i_probely_imeni(bd):
    grub(bd, "2026-11-20", "Иванова Анна")
    grub(bd, "2026-11-19", "иванова  анна")
    assert povtory(bd) == ["Грубость: Иванова Анна — 2 за год"]


def test_19_raznye_lyudi_ne_skleivayutsya(bd):
    grub(bd, "2026-11-20", "Дамир")
    grub(bd, "2026-11-21", "Дамели")
    grub(bd, "2026-11-22", "Дамир Ержанович")
    grub(bd, "2026-11-23", "Болат Серикович")
    grub(bd, "2026-11-24", "Болат Оразбаевич")
    assert povtory(bd) == []


def test_20_prichiny_schitayutsya_razdelno_i_ne_ukazano_ne_povtor(bd):
    grub(bd, "2026-11-20", "администратор", "bez_imeni", kody=("grubost",))
    grub(bd, "2026-11-21", "администратор", "bez_imeni", kody=("lechenie",))
    otzyv(bd, "2026-11-22", kopiya_upr='["grubost"]')                    # «не указано»
    otzyv(bd, "2026-11-23", kopiya_upr='["grubost"]')
    assert povtory(bd) == []
    grub(bd, "2026-11-24", "администратор", "bez_imeni", kody=("lechenie",))
    # ОТСТУПЛЕНИЕ (ошибка «Лечение: администратор»): к лечению относится только врач
    assert povtory(bd) == ["Лечение: врач — 2 за год"]


def test_21_chuzhaya_klinika_ne_schitaetsya(bd):
    grub(bd, "2026-11-20", "администратор", "bez_imeni")
    grub(bd, "2026-11-21", "администратор", "bez_imeni", klinika_id=KLINIKA_B)
    assert povtory(bd) == [] and povtory(bd, KLINIKA_B) == []


def test_22_povtory_na_ekrane(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    upr(klient_pustoj)
    assert blok(klient_pustoj) == ""          # в «Проверить» ничего нет - часть не выводится
    for data in ("2026-11-20", "2026-11-25"):
        dobavit_zadachu(baza, data=data, kopiya_upr='["grubost"]', syroe=syroe_kto(**_kto("Дамира", "naiden")))
    t = blok(klient_pustoj)
    assert "Повторяется" in t and "Грубость: Дамира — 2 за год" in t and "Повторов за 12 месяцев нет" not in t


# ---------- «На разбор» - свёрнутый список, работа в карточке ----------

def test_23_dve_prichiny_odna_stroka_dva_bejdzha(klient_pustoj, okruzhenie):
    oid = zadacha_razbora(okruzhenie["baza"], ["grubost", "lechenie"], tekst="Нагрубили и плохо лечили", **OPUB)
    upr(klient_pustoj)
    t = ekran(klient_pustoj)
    assert stroki_ids(t, "na-razbor") == [oid] and schet(t, "na-razbor") == 1          # отзыв считается один раз
    assert [m for m in metki_stroki(t, oid) if m[1] != "s1-ser" or m[0] == "Ждёт проверки"][:3] == [
        ("Ждёт проверки", "s1-ser"), ("Грубость", "s1-hi"), ("Жалоба на лечение", "s1-hi")]      # «Ждёт проверки» - серая


def test_24_chislo_tolko_nerazobrannyh_razobrannye_i_povtory_vnutri(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    kto_damira = syroe_kto(**_kto("Дамира", "naiden"))
    zadacha_razbora(baza, ["grubost"], tekst="Открытый ОТКР", syroe=kto_damira, data="2026-11-25", **OPUB)
    zadacha_razbora(baza, ["grubost"], tekst="Разобранный РАЗОБР", syroe=kto_damira, data="2026-11-26",
                    upr_razobrano="2026-12-01T10:00:00+05:00", **OPUB)
    upr(klient_pustoj)
    t = ekran(klient_pustoj)
    r = razdel(t, "na-razbor")
    assert schet(t, "na-razbor") == 1 and "Открытый ОТКР" in r
    assert 'class="razobrano"' in r and "Просмотрено (1)" in vidimo(r) and "Разобранный РАЗОБР" in r
    assert r.index("Открытый ОТКР") < r.index('class="razobrano"') < r.index("Разобранный РАЗОБР")
    assert "Повторяется" in r and "Грубость: Дамира — 2 за год" in r                   # повторы считают и разобранные


def test_25_bez_otveta_vyshe_oranzhevyh_vnutri_urovnya_svezhie(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    # в «На разбор» только опубликованные, «Без ответа» там быть не может; красный - вид опасности
    svezhij = zadacha_razbora(baza, ["grubost"], tekst="ОРАНЖ-свежий", srok="2026-12-03T23:59:59+05:00", data="2026-11-30", **OPUB)
    staryj = zadacha_razbora(baza, ["grubost"], tekst="ОРАНЖ-давний", srok="2026-12-03T23:59:59+05:00", data="2026-11-20", **OPUB)
    krasnyj = zadacha_razbora(baza, ["opasnyj", "grubost"], tekst="КРАСНЫЙ-суд", komu="upravlyayushchij", opasnyj='["ugroza"]',
                              data="2026-11-19", **OPUB)
    prosrochen = zadacha_razbora(baza, ["grubost"], tekst="Просрочен-открыт", srok="2026-11-29T23:59:59+05:00", data="2026-11-19")
    upr(klient_pustoj)
    t = ekran(klient_pustoj)
    # грубость теперь красная - все три одного уровня, внутри уровня свежие выше
    assert stroki_ids(t, "na-razbor") == [svezhij, staryj, krasnyj] and prosrochen not in stroki_ids(t, "na-razbor")
    assert ("Грозят жалобой или судом", "s1-hi") in metki_stroki(t, krasnyj) and klass_scheta(t, "na-razbor") == "s1-hi"


def test_26_v_spiske_net_form_polej_i_kto(klient_pustoj, okruzhenie):
    zadacha_razbora(okruzhenie["baza"], ["grubost"], tekst="Для проверки форм", syroe=syroe_kto(**_kto("Иванов Иван", "naiden")),
                    **OPUB)
    zadacha_razbora(okruzhenie["baza"], ["lechenie"], tekst="Разобранный для форм", upr_razobrano="2026-12-01T10:00:00+05:00",
                    upr_zametka="ЗАМЕТКА-В-СПИСКЕ", **OPUB)
    upr(klient_pustoj)
    r = blok(klient_pustoj)
    assert "Для проверки форм" in r and "Разобранный для форм" in r      # оба в списке, проверка не пустая
    for zapret in ("action=", "<textarea", "кто:", "Иванов Иван", "ЗАМЕТКА-В-СПИСКЕ", "<details open"):
        assert zapret not in r, zapret


def test_27_kartochka_upravlyayushchego_blok_na_razbor_i_razobral(klient_pustoj, okruzhenie):
    oid = zadacha_razbora(okruzhenie["baza"], ["lechenie"], tekst="О лечении КАРТ", syroe=syroe_kto(**_kto("Иванов Иван", "naiden")),
                          **OPUB)
    upr(klient_pustoj)
    k = klient_pustoj.get(f"/otzyv/{oid}").text
    for tekst in ("<h4>Проверьте ответ администратора</h4>", "Причина: Жалоба на лечение", "Кто в отзыве: Иванов Иван",
                  "Ещё не просмотрено", f'action="/upravlyayushchij/otzyv/{oid}/prosmotreno"', 'name="zametka"', 'maxlength="1000"', ">Просмотрено<"):
        assert tekst in k, tekst
    assert klient_pustoj.post(f"/upravlyayushchij/otzyv/{oid}/razobral", data={"zametka": "Поговорил КАРТ"}).status_code == 303
    k = klient_pustoj.get(f"/otzyv/{oid}").text
    assert "Просмотрено 01.12 12:00" in k and "Сохранить заметку" in k and "Поговорил КАРТ" in k
    assert "— без заметки" not in k and "Ещё не просмотрено" not in k and ">Просмотрено<" not in k


def test_28_bloka_net_bez_prichiny_i_u_predlozheniya(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    for kody in ([], ["predlozhenie"]):
        oid = zadacha_razbora(baza, kody, tekst="Без разбора")
        upr(klient_pustoj)
        k = klient_pustoj.get(f"/otzyv/{oid}").text
        assert "/prosmotreno" not in k and "Заметка для себя" not in k and "Ещё не просмотрено" not in k


def test_29_administratoru_ni_bloka_ni_zametki_ni_adresov(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    oid = zadacha_razbora(baza, ["grubost"], tekst="Для администратора", upr_razobrano="2026-12-01T10:00:00+05:00",
                          upr_zametka="ЗАМЕТКА-СЕКРЕТ-2", **OPUB)
    upr(klient_pustoj)
    assert "ЗАМЕТКА-СЕКРЕТ-2" in klient_pustoj.get(f"/otzyv/{oid}").text
    adm(klient_pustoj)
    k = klient_pustoj.get(f"/otzyv/{oid}").text
    for zapret in ("ЗАМЕТКА-СЕКРЕТ-2", "/upravlyayushchij/otzyv/", 'name="zametka"', "Заметка для себя", "Просмотрено "):
        assert zapret not in k, zapret


def test_30_lechenie_tolko_vrach_administrator_ne_pripisyvaetsya(bd):
    # ошибка: «Лечение: администратор — 2 за год» у одной клиники (отзыв с темой diagnoz и «кто» - ресепшн)
    assert kopiya.prichiny("плохой", "administrator", ["diagnoz"], 0, 0, "", []) == ["lechenie"]
    recepciya = _kto("девушки на ресепшене", "bez_imeni")
    assert kopiya.kto(recepciya)["tekst"] == "администратор"                       # «кто» для показа прежний
    assert kopiya.kto(recepciya, "lechenie")["tekst"] == "врач" and kopiya.kto(recepciya, "grubost")["tekst"] == "администратор"
    grub(bd, "2026-11-20", "девушки на ресепшене", "bez_imeni", kody=("lechenie",))
    grub(bd, "2026-11-25", "администратор", "bez_imeni", kody=("lechenie",))
    p = povtory(bd)
    assert "Лечение: администратор — 2 за год" not in p and p == ["Лечение: врач — 2 за год"]
    grub(bd, "2026-11-21", "Дамира", kody=("lechenie",))
    grub(bd, "2026-11-22", "Дамиры", kody=("lechenie",))
    grub(bd, "2026-11-23", "девушки на ресепшене", "bez_imeni", kody=("grubost",))          # у грубости администратор остаётся
    grub(bd, "2026-11-24", "администратор", "bez_imeni", kody=("grubost",))
    assert povtory(bd) == ["Грубость: администратор — 2 за год", "Лечение: Дамиры — 2 за год", "Лечение: врач — 2 за год"]
