"""«На разбор» - только после публикации.

Важные отзывы попадают к управляющему только после публикации: «Опубликовал» - задача готова и снимается, но важный
отзыв потом висит для проверки управляющим. До публикации отзыв в «На разбор» не попадает (дашборд, «Просмотреть все»,
число, блок в карточке, «Разобрал»); «Повторяется» и «Требует вашего внимания» не меняются.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from ekran_upr import razdel, schet, stroki_ids, vidimo
from kabinet import obshchee

KLINIKA_A = 1
SEJCHAS = datetime(2026, 12, 1, 12, 0, tzinfo=obshchee.TZ)
RANEE = "2026-11-30T10:00:00+05:00"
DAMIRA = json.dumps({"razbor": {"kto": [{"kak_v_otzyve": "Дамира", "status": "naiden"}]}}, ensure_ascii=False)


@pytest.fixture
def klient_pustoj(okruzhenie, monkeypatch):
    """Клиент с пустыми файлами клиник: в базе только то, что добавил тест."""
    from fastapi.testclient import TestClient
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


def upr(klient):
    assert vojti(klient, KLINIKA_A, "управляющий", PAROL_UPRAV).status_code == 303


def adm(klient):
    assert vojti(klient, KLINIKA_A, "администратор", PAROL_ADMIN).status_code == 303


def zadacha(baza, otzyv_id) -> dict:
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        return dict(conn.execute("SELECT * FROM zadachi WHERE otzyv_id = ?", (otzyv_id,)).fetchone())


def razobral(klient, otzyv_id):
    return klient.post(f"/upravlyayushchij/otzyv/{otzyv_id}/razobral", data={"zametka": "x"})


def test_01_do_publikacii_nigde_net_posle_est(klient_pustoj, okruzhenie):
    """Tracer: открытые с четырьмя причинами -> не в «На разбор» нигде -> «Опубликовал» -> везде есть."""
    baza = okruzhenie["baza"]
    srok = "2026-12-02T23:59:59+05:00"
    grub = dobavit_zadachu(baza, tekst="ГРУБОСТЬ", kopiya_upr='["grubost"]', srok=srok)
    lech = dobavit_zadachu(baza, tekst="ЛЕЧЕНИЕ", kopiya_upr='["lechenie"]', srok=srok)
    ruk = dobavit_zadachu(baza, tekst="РУКОВОДСТВО", kopiya_upr='["rukovodstvo"]', srok=srok)
    opas = dobavit_zadachu(baza, tekst="ОПАСНЫЙ", komu="upravlyayushchij", kopiya_upr='["opasnyj"]', opasnyj='["vred"]')
    vse = [grub, lech, ruk, opas]
    upr(klient_pustoj)
    # на «Просмотреть все отзывы» блоков дашборда (и части «Проверить») нет
    assert 'id="spisok-razobrat"' not in klient_pustoj.get("/upravlyayushchij/vse").text
    for url in ("/upravlyayushchij",):
        t = klient_pustoj.get(url).text
        assert stroki_ids(t, "na-razbor") == [] and schet(t, "na-razbor") == 0, url
        # пустые части не выводятся, «Просмотрено (0)» - тоже
        assert "Просмотрено (0)" not in vidimo(t), url
    for oid in vse:
        k = klient_pustoj.get(f"/otzyv/{oid}").text
        assert "/prosmotreno" not in k and "Ещё не просмотрено" not in k and "Заметка для себя" not in k
        assert razobral(klient_pustoj, oid).status_code == 400                     # как у отзыва не на разборе
        assert zadacha(baza, oid)["upr_razobrano"] is None
    adm(klient_pustoj)
    for oid in (grub, lech, ruk):
        assert klient_pustoj.post(f"/otzyv/{oid}/opublikoval").status_code == 303
    upr(klient_pustoj)
    assert klient_pustoj.post(f"/upravlyayushchij/otzyv/{opas}/opublikoval").status_code == 303
    # управляющий сам себя не проверяет - опасный, на который ответил сам управляющий, в
    # «Проверить» не попадает; на проверке только ответы администратора
    for url in ("/upravlyayushchij",):                       # «Просмотреть все отзывы» - без блоков
        t = klient_pustoj.get(url).text
        assert set(stroki_ids(t, "na-razbor")) == {grub, lech, ruk} and schet(t, "na-razbor") == 3, url
    k = klient_pustoj.get(f"/otzyv/{grub}").text
    assert "Причина: Грубость" in k and f'action="/upravlyayushchij/otzyv/{grub}/prosmotreno"' in k
    assert razobral(klient_pustoj, grub).status_code == 303
    assert schet(klient_pustoj.get("/upravlyayushchij").text, "na-razbor") == 2


def test_02_opasnyj_ne_dubliruetsya(klient_pustoj, okruzhenie):
    """Открытый опасный - только в «Требует вашего внимания»; управляющий ответил сам - нет ни там, ни в «Проверить»
    (свой ответ управляющий не проверяет)."""
    baza = okruzhenie["baza"]
    opas = dobavit_zadachu(baza, tekst="ОПАСНЫЙ ОТКРЫТ", komu="upravlyayushchij", kopiya_upr='["opasnyj"]', opasnyj='["ugroza"]')
    upr(klient_pustoj)
    t = klient_pustoj.get("/upravlyayushchij").text
    assert opas in stroki_ids(t, "vnimanie") and opas not in stroki_ids(t, "na-razbor")
    assert klient_pustoj.post(f"/upravlyayushchij/otzyv/{opas}/opublikoval").status_code == 303
    t = klient_pustoj.get("/upravlyayushchij").text
    assert opas not in stroki_ids(t, "vnimanie") and opas not in stroki_ids(t, "na-razbor")


def test_02a_otvetil_upravlyayushchij_ne_na_proverke_admin_na_proverke(klient_pustoj, okruzhenie):
    """Проверять надо то, что выполнил администратор: причина - «Проверить» не смотрел, кто закрыл задачу
    (zadachi.zakryl). Управляющий ответил на задачу
    администратора -> нет в «Проверить», «Разобрал» не принимается, без «Ждёт проверки», в карточке «Управляющий:
    Отвечено»; администратор ответил на такую же -> в «Проверить», в карточке «Администратор: Отвечено»."""
    baza = okruzhenie["baza"]
    srok = "2026-12-02T23:59:59+05:00"
    sam = dobavit_zadachu(baza, tekst="ОТВЕТИЛ САМ", kopiya_upr='["grubost"]', srok=srok)
    admina = dobavit_zadachu(baza, tekst="ОТВЕТИЛ АДМИН", kopiya_upr='["grubost"]', srok=srok)
    upr(klient_pustoj)
    assert klient_pustoj.post(f"/upravlyayushchij/otzyv/{sam}/opublikoval",
                              data={"status_bylo": "otkryta"}).status_code == 303
    assert zadacha(baza, sam)["zakryl"] == "управляющий"
    adm(klient_pustoj)
    assert klient_pustoj.post(f"/otzyv/{admina}/opublikoval", data={"status_bylo": "otkryta"}).status_code == 303
    upr(klient_pustoj)
    t = klient_pustoj.get("/upravlyayushchij").text
    assert stroki_ids(t, "na-razbor") == [admina] and schet(t, "na-razbor") == 1
    sdelano = razdel(t, "vypolneno")
    zhdet = sdelano[sdelano.index(f'href="/otzyv/{admina}"'):]
    assert "Ждёт проверки" in zhdet[:zhdet.index("</a>")]
    svoj = sdelano[sdelano.index(f'href="/otzyv/{sam}"'):]
    assert "Ждёт проверки" not in svoj[:svoj.index("</a>")]
    k = klient_pustoj.get(f"/otzyv/{sam}").text
    assert "Управляющий: Отвечено" in k and "Администратор: Отвечено" not in k and "/prosmotreno" not in k
    assert razobral(klient_pustoj, sam).status_code == 400
    k = klient_pustoj.get(f"/otzyv/{admina}").text
    assert "Администратор: Отвечено" in k and f'action="/upravlyayushchij/otzyv/{admina}/prosmotreno"' in k


def test_03_dvuhetapnyj_posle_poslednego_opublikoval(klient_pustoj, okruzhenie):
    """Короткий ответ опубликован - задача ещё не снята, «На разбор» нет; после полного - есть."""
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, tekst="ДВА ЭТАПА", kopiya_upr='["grubost"]', status="korotkij_opublikovan",
                          korotkij_opublikovan_kogda=RANEE, srok="2026-11-30T23:59:59+05:00",
                          srok_polnyj="2026-12-04T23:59:59+05:00")
    upr(klient_pustoj)
    assert oid not in stroki_ids(klient_pustoj.get("/upravlyayushchij").text, "na-razbor")
    assert razobral(klient_pustoj, oid).status_code == 400
    adm(klient_pustoj)
    assert klient_pustoj.post(f"/otzyv/{oid}/opublikoval").status_code == 303
    assert zadacha(baza, oid)["status"] == "otvechena"
    upr(klient_pustoj)
    assert oid in stroki_ids(klient_pustoj.get("/upravlyayushchij").text, "na-razbor")


def test_04_peredana_ne_na_razbore(klient_pustoj, okruzhenie):
    """Передана управляющему (ответа ещё нет) - не опубликована, «На разбор» нет."""
    oid = dobavit_zadachu(okruzhenie["baza"], tekst="ПЕРЕДАНА", kopiya_upr='["lechenie"]', status="peredana",
                          peredal="администратор", peredano_kogda=RANEE)
    upr(klient_pustoj)
    assert oid not in stroki_ids(klient_pustoj.get("/upravlyayushchij").text, "na-razbor")
    assert razobral(klient_pustoj, oid).status_code == 400


def test_05_povtory_schitayut_i_neopublikovannye(klient_pustoj, okruzhenie):
    """«Повторяется» не трогаем: считает отзывы в любом статусе, как раньше."""
    baza = okruzhenie["baza"]
    for data in ("2026-11-20", "2026-11-25"):
        dobavit_zadachu(baza, data=data, kopiya_upr='["grubost"]', syroe=DAMIRA)             # оба открыты
    upr(klient_pustoj)
    t = klient_pustoj.get("/upravlyayushchij").text
    assert schet(t, "na-razbor") == 0 and "Грубость: Дамира — 2 за год" in razdel(t, "na-razbor")


def test_06_peredacha_opublikovannogo_snimaet_s_razbora(klient_pustoj, okruzhenie):
    """Управляющий передал опубликованный -> задача снова открыта -> из «На разбор» уходит до новой публикации."""
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, tekst="ОПУБЛИКОВАН", kopiya_upr='["grubost"]', status="otvechena", opublikovano_kogda=RANEE,
                          zakryto=RANEE, zakryl="администратор")
    upr(klient_pustoj)
    assert oid in stroki_ids(klient_pustoj.get("/upravlyayushchij").text, "na-razbor")
    r = klient_pustoj.post(f"/upravlyayushchij/otzyv/{oid}/peredat", data={"kommentarij": "Перепишите ответ"})
    assert r.status_code == 303 and zadacha(baza, oid)["status"] == "otkryta"
    assert oid not in stroki_ids(klient_pustoj.get("/upravlyayushchij").text, "na-razbor")
    adm(klient_pustoj)
    assert klient_pustoj.post(f"/otzyv/{oid}/opublikoval").status_code == 303
    upr(klient_pustoj)
    assert oid in stroki_ids(klient_pustoj.get("/upravlyayushchij").text, "na-razbor")
