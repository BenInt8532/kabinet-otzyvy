"""Правки после загрузки в демо.

Ответа нет на площадке - задача у хозяина задачи (komu), кто бы ни нажал «Опубликовал»; управляющий отвечает
        в карточке любого отзыва так же, как администратор, свой ответ ему в «Проверить» не идёт.
Короткий ответ тоже сверяется с площадкой; второй этап на Яндексе - сменился ли текст ответа. После короткого - «Идёт
разбор — нужен полный ответ» (у управляющего в «Требует вашего внимания», у
        администратора - свёрнутый список); срок полного - 7 дней от публикации короткого; управляющему сроков нет,
        журнал пишет оба этапа.
Срок при «Передать администратору». Свой опасный у управляющего - полный черновик (тесты в test_dashbord_upr). Подсказка
второго этапа по площадке. «Открыть на площадке» - к самому отзыву на 2ГИС.
Строка на телефоне открывает карточку, галочка 44 px. «Посмотреть все». «Неподтверждённый на 2ГИС».
"""
from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from datetime import timedelta
from pathlib import Path

from conftest import dobavit_zadachu
from kabinet import kopiya, metki, sroki
from kabinet import otvety_ploshchadki as op
from kabinet.marshruty_kartochka import PODSKAZKA_VTOROGO_ETAPA, ssylka_na_otzyv
from test_otvety_ploshchadki import SEJCHAS, TEKST, csv_fajl, klient_pl, vhod, zapis  # noqa: F401

STATIC = Path(__file__).resolve().parents[1] / "kabinet" / "static"
SROK = "2026-12-11T23:59:00+05:00"
SROK_POLNYJ = "2026-12-13T23:59:00+05:00"


def stroka(baza, sql, *p):
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute(sql, p).fetchone()


def izmenit(baza, sql, *p):
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        conn.execute(sql, p)


def novyj(baza, **kw) -> int:
    kw.setdefault("otvet", "Полный ответ модуля: нам жаль, разберёмся")
    return dobavit_zadachu(baza, data="2026-11-20", zvezd=2, tekst=TEKST, staryj=0, novyj=1, **kw)


def dvuhetapnaya(baza, **kw) -> int:
    return novyj(baza, srok=SROK, srok_polnyj=SROK_POLNYJ, korotkij="Короткий ответ: разбираемся", **kw)


def nazad(dnej: int) -> str:
    return (SEJCHAS - timedelta(days=dnej)).isoformat(timespec="seconds")


def zagruzit(okruzhenie, ploshchadka="2ГИС", **kw):
    fajl = "001-2gis" if ploshchadka == "2ГИС" else "001-yandex"
    return op.zagruzit(csv_fajl(okruzhenie["papka"], [zapis(файл=fajl, **kw)]), okruzhenie["baza"], ploshchadka=ploshchadka)


def ids(t: str, kod: str) -> list[int]:
    """otzyv_id строк свёрнутого списка id="spisok-<kod>" (до следующего списка)."""
    i = t.find(f'id="spisok-{kod}"')
    if i < 0:
        return []
    konec = t.find('id="spisok-', i + 10)
    while konec > 0 and t.startswith(f'id="spisok-{kod}-', konec):    # подгруппы «Новых» - часть списка
        konec = t.find('id="spisok-', konec + 10)
    kusok = t[i:konec if konec > 0 else len(t)]
    return [int(x) for x in re.findall(r'href="/otzyv/(\d+)"', kusok)]


# ---------- ответа нет на площадке - задача у хозяина ----------

def test_v10_upr_publikuet_v_zadache_admina_vozvrat_hozyainu(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = novyj(baza, srok=SROK)
    vhod(klient_pl, "управляющий")
    karta = klient_pl.get(f"/otzyv/{oid}").text
    # управляющий может править и публиковать в карточке задачи администратора
    assert f'action="/otzyv/{oid}/izmenit"' in karta and f'action="/upravlyayushchij/otzyv/{oid}/opublikoval"' in karta
    assert klient_pl.post(f"/otzyv/{oid}/izmenit", data={"tekst": "Ответ управляющего"}).status_code == 303
    assert klient_pl.post(f"/upravlyayushchij/otzyv/{oid}/opublikoval", data={"status_bylo": "otkryta"}).status_code == 303
    z = stroka(baza, "SELECT status, zakryl, komu FROM zadachi WHERE otzyv_id = ?", oid)
    assert (z["status"], z["zakryl"], z["komu"]) == ("otvechena", "управляющий", "administrator")   # хозяин не сменился
    # свой ответ управляющему в «Проверить» не идёт
    assert not kopiya.na_razbore_sejchas(["opasnyj"], "otvechena", "управляющий")
    # через 5 дней на 2ГИС ответа нет - задача снова у хозяина (администратора), не у того, кто публиковал
    izmenit(baza, "UPDATE zadachi SET opublikovano_kogda = ?, zakryto = ? WHERE otzyv_id = ?", nazad(5), nazad(5), oid)
    zagruzit(okruzhenie, есть_ответ="0", дата_ответа="", ответ="")
    z = stroka(baza, "SELECT status, komu, net_na_ploshchadke FROM zadachi WHERE otzyv_id = ?", oid)
    assert (z["status"], z["komu"], z["net_na_ploshchadke"]) == ("otkryta", "administrator", "2026-12-10")
    vhod(klient_pl, "администратор")
    assert oid in ids(klient_pl.get("/spisok").text, "novye") + ids(klient_pl.get("/spisok").text, "prosrocheno")
    assert "На площадке ответа нет (10.12.2026)" in klient_pl.get(f"/otzyv/{oid}").text


def test_v10_upr_daet_korotkij_v_zadache_admina_zadacha_u_admina(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dvuhetapnaya(baza)
    vhod(klient_pl, "управляющий")
    karta = klient_pl.get(f"/otzyv/{oid}").text
    assert ">Опубликовал короткий</button>" in karta
    klient_pl.post(f"/upravlyayushchij/otzyv/{oid}/opublikoval", data={"status_bylo": "otkryta"})
    z = stroka(baza, "SELECT status, komu FROM zadachi WHERE otzyv_id = ?", oid)
    assert (z["status"], z["komu"]) == ("korotkij_opublikovan", "administrator")
    vhod(klient_pl, "администратор")
    assert ids(klient_pl.get("/spisok").text, "idet-razbor") == [oid]



def test_v2_korotkij_net_na_ploshchadke_vozvrashchaetsya(okruzhenie, klient_pl):
    baza = okruzhenie["baza"]
    pora = dvuhetapnaya(baza, status="korotkij_opublikovan", korotkij_opublikovan_kogda=nazad(5))
    zagruzit(okruzhenie, есть_ответ="0", дата_ответа="", ответ="")
    z = stroka(baza, "SELECT status, net_na_ploshchadke, korotkij_opublikovan_kogda FROM zadachi WHERE otzyv_id = ?", pora)
    assert (z["status"], z["net_na_ploshchadke"], z["korotkij_opublikovan_kogda"]) == ("otkryta", "2026-12-10", None)
    assert stroka(baza, "SELECT COUNT(*) FROM zhurnal WHERE otzyv_id = ? AND deystvie = 'net_otveta_na_ploshchadke'",
                  pora)[0] == 1


def test_v2_korotkij_rano_ne_vozvrashchaetsya(okruzhenie, klient_pl):
    baza = okruzhenie["baza"]
    rano = dvuhetapnaya(baza, status="korotkij_opublikovan", korotkij_opublikovan_kogda=nazad(1))
    zagruzit(okruzhenie, есть_ответ="0", дата_ответа="", ответ="")
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", rano)[0] == "korotkij_opublikovan"



def _vtoroj_etap_opublikovan(baza, ploshchadka):
    oid = dvuhetapnaya(baza, ploshchadka=ploshchadka, status="otvechena", zakryl="администратор",
                       korotkij_opublikovan_kogda=nazad(12), opublikovano_kogda=nazad(5), zakryto=nazad(5),
                       otpravlen_korotkij="Короткий ответ: разбираемся, напишите нам")
    return oid


def test_v2a_yandex_tekst_ne_smenilsya_vtoroj_etap_snova(okruzhenie, klient_pl):
    baza = okruzhenie["baza"]
    oid = _vtoroj_etap_opublikovan(baza, "Яндекс")
    zagruzit(okruzhenie, "Яндекс", ответ="Короткий ответ: разбираемся, напишите нам", дата_ответа="2026-11-28")
    z = stroka(baza, "SELECT status, net_na_ploshchadke, zakryl FROM zadachi WHERE otzyv_id = ?", oid)
    assert (z["status"], z["net_na_ploshchadke"], z["zakryl"]) == ("korotkij_opublikovan", "2026-12-10", None)


def test_v2a_yandex_tekst_smenilsya_zakryta(okruzhenie, klient_pl):
    baza = okruzhenie["baza"]
    oid = _vtoroj_etap_opublikovan(baza, "Яндекс")
    zagruzit(okruzhenie, "Яндекс", ответ="Полный ответ: мы разобрались, врач наказан, ждём вас", дата_ответа="2026-12-06")
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0] == "otvechena"


def test_v2a_2gis_vtoroj_etap_ne_sveryaetsya_bez_kommentariev(okruzhenie, klient_pl):
    # 2ГИС: полный ответ - комментарий клиники в ветке; без комментариев в сборе ложного «ответа нет» нет
    baza = okruzhenie["baza"]
    oid = _vtoroj_etap_opublikovan(baza, "2ГИС")
    zagruzit(okruzhenie, ответ="Короткий ответ: разбираемся, напишите нам", дата_ответа="2026-11-28")
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0] == "otvechena"


# ---------- второй этап: «Идёт разбор — нужен полный ответ» ----------

def test_v2v_srok_polnogo_nedelya_ot_korotkogo_i_spisok_admina(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dvuhetapnaya(baza)
    obychnyj = novyj(baza, srok=SROK)
    vhod(klient_pl, "администратор")
    assert "полный — в течение 7 дней после короткого" in klient_pl.get(f"/otzyv/{oid}").text
    klient_pl.post(f"/otzyv/{oid}/opublikoval", data={"status_bylo": "otkryta"})
    z = stroka(baza, "SELECT status, srok_polnyj FROM zadachi WHERE otzyv_id = ?", oid)
    assert z["status"] == "korotkij_opublikovan"
    assert sroki.iz_iso(z["srok_polnyj"]) == sroki.konec_dnya(SEJCHAS.date() + timedelta(days=7))      # 17.12 23:59
    t = klient_pl.get("/spisok").text
    assert ids(t, "idet-razbor") == [oid] and "Ждёт полного ответа" in t and "Идёт разбор" not in t
    assert oid not in ids(t, "novye") + ids(t, "prosrocheno") and obychnyj in ids(t, "novye") + ids(t, "prosrocheno")
    assert "Ответить до 17.12" in t
    vse = klient_pl.get("/spisok/vse").text
    assert ids(vse, "idet-razbor") == [oid]
    # журнал - оба этапа
    klient_pl.post(f"/otzyv/{oid}/opublikoval", data={"status_bylo": "korotkij_opublikovan"})
    dejstviya = [r[0] for r in sqlite3.connect(str(baza)).execute(
        "SELECT deystvie FROM zhurnal WHERE otzyv_id = ? AND deystvie LIKE 'opublikoval%' ORDER BY id", (oid,))]
    assert dejstviya == ["opublikoval_korotkij", "opublikoval"]


def test_v2b_v8b_upr_idet_razbor_posle_korotkogo_admina(klient_pl, okruzhenie):
    # администратор дал короткий и передал управляющему - у управляющего «Идёт разбор», он даёт полный (второй этап)
    baza = okruzhenie["baza"]
    oid = dvuhetapnaya(baza, ploshchadka="Яндекс")
    vhod(klient_pl, "администратор")
    klient_pl.post(f"/otzyv/{oid}/opublikoval", data={"status_bylo": "otkryta"})
    assert klient_pl.post(f"/otzyv/{oid}/peredat", data={"kommentarij": "Нужен разбор"}).status_code == 303
    vhod(klient_pl, "управляющий")
    t = klient_pl.get("/upravlyayushchij").text
    assert ids(t, "idet-razbor") == [oid] and oid not in ids(t, "otvetit")
    karta = klient_pl.get(f"/otzyv/{oid}").text
    assert 'class="etap-otveta">Полный ответ</p>' in karta and "второй этап" not in karta and "Полный ответ модуля: нам жаль, разберёмся" in karta
    assert PODSKAZKA_VTOROGO_ETAPA["Яндекс"] in karta
    assert "Готовый короткий ответ" not in karta
    klient_pl.post(f"/upravlyayushchij/otzyv/{oid}/opublikoval", data={"status_bylo": "peredana"})
    z = stroka(baza, "SELECT status, zakryl, srok_polnyj FROM zadachi WHERE otzyv_id = ?", oid)
    assert (z["status"], z["zakryl"]) == ("otvechena", "управляющий")
    assert oid not in ids(klient_pl.get("/upravlyayushchij").text, "idet-razbor")


def test_v9_podskazka_2gis_i_ne_na_pervom_etape(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dvuhetapnaya(baza)
    vhod(klient_pl, "администратор")
    assert PODSKAZKA_VTOROGO_ETAPA["2ГИС"] not in klient_pl.get(f"/otzyv/{oid}").text     # первый этап - без подсказки
    klient_pl.post(f"/otzyv/{oid}/opublikoval", data={"status_bylo": "otkryta"})
    assert PODSKAZKA_VTOROGO_ETAPA["2ГИС"] in klient_pl.get(f"/otzyv/{oid}").text
    assert PODSKAZKA_VTOROGO_ETAPA["2ГИС"] == "Добавьте комментарий под своим ответом на 2ГИС."
    assert "допишите полный ответ под коротким или замените короткий целиком" in PODSKAZKA_VTOROGO_ETAPA["Яндекс"]



def test_v7_srok_ot_upravlyayushchego(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = novyj(baza, komu="upravlyayushchij")
    bez_sroka = novyj(baza, komu="upravlyayushchij", avtor="Пётр")
    vhod(klient_pl, "управляющий")
    karta = klient_pl.get(f"/otzyv/{oid}").text
    assert 'name="srok" value="2026-12-11"' in karta                     # по умолчанию - срок модуля (до конца завтра)
    assert klient_pl.post(f"/upravlyayushchij/otzyv/{oid}/peredat",
                          data={"kommentarij": "", "srok": "2026-12-09"}).status_code == 400     # прошлое - нельзя
    assert klient_pl.post(f"/upravlyayushchij/otzyv/{oid}/peredat",
                          data={"kommentarij": "Срочно", "srok": "2026-12-15"}).status_code == 303
    z = stroka(baza, "SELECT komu, srok, srok_upr FROM zadachi WHERE otzyv_id = ?", oid)
    assert z["komu"] == "administrator" and z["srok"] == z["srok_upr"] == "2026-12-15T23:59:59+05:00"
    klient_pl.post(f"/upravlyayushchij/otzyv/{bez_sroka}/peredat", data={"kommentarij": "", "srok": "2026-12-11"})
    z2 = stroka(baza, "SELECT srok, srok_upr FROM zadachi WHERE otzyv_id = ?", bez_sroka)
    assert z2["srok_upr"] is None and z2["srok"] == "2026-12-11T23:59:59+05:00"     # не менял - срок модуля
    vhod(klient_pl, "администратор")
    assert "Ответить до 15.12 — срок от управляющего" in klient_pl.get(f"/otzyv/{oid}").text
    assert "Ответить до 15.12 — срок от управляющего" in klient_pl.get("/spisok").text
    # просрочка - у управляющего в «Требует вашего внимания», часть «Просрочено администратором»
    izmenit(baza, "UPDATE zadachi SET srok = ?, srok_upr = ? WHERE otzyv_id = ?", nazad(1), nazad(1), oid)
    vhod(klient_pl, "управляющий")
    assert oid in ids(klient_pl.get("/upravlyayushchij").text, "prosrocheno-admin")


def test_v7_metka_sroka_u_starogo():
    polya = {"status": "otkryta", "staryj": 1, "srok": "2026-12-15T23:59:00+05:00", "srok_upr": "2026-12-15T23:59:00+05:00"}
    assert metki._metka_sroka(polya, SEJCHAS)["tekst"] == "Ответить до 15.12 — срок от управляющего"
    assert metki._metka_sroka({**polya, "srok_upr": None}, SEJCHAS) is None


# ---------- «Открыть на площадке» ----------

def test_ssylka_na_otzyv_2gis():
    url = "https://2gis.kz/gorod/firm/70000000000000001/tab/reviews"
    assert ssylka_na_otzyv(url, "2ГИС", "129574412") == (url + "/review/129574412", True)
    assert ssylka_na_otzyv(url, "2ГИС", "") == (url, False)
    assert ssylka_na_otzyv("https://yandex.kz/maps/org/x/1/reviews/", "Яндекс", "abc") == (
        "https://yandex.kz/maps/org/x/1/reviews/", False)                  # Яндекс: адрес отзыва не подтверждён


# ---------- строка на телефоне ----------

def test_v4_galochka_44_i_stroka_ssylka():
    css = (STATIC / "upravlyayushchij.css").read_text(encoding="utf-8")
    assert ".galochka input { width: 44px; height: 44px;" in css
    js = (STATIC / "kabinet.js").read_text(encoding="utf-8")
    assert "UZKIJ_EKRAN" not in js



def test_g4_metka_nepodtverzhdennogo(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = novyj(baza, srok=SROK, nepodtverzhden=1)
    vhod(klient_pl, "администратор")
    assert "Неподтверждённый на 2ГИС" in klient_pl.get("/spisok").text
    assert "Неподтверждённый на 2ГИС" in klient_pl.get(f"/otzyv/{oid}").text
    vhod(klient_pl, "управляющий")
    assert "Неподтверждённый на 2ГИС" in klient_pl.get("/upravlyayushchij/vse").text
