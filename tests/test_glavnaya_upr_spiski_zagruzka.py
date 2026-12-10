"""Главная управляющего, списки, загрузка.

Строки для сведения «<название>: N» без скобки, N - только без ответа; пустые части «Требует вашего внимания» скрыты,
строка ссылок наверху - со всеми частями; «Выполнено за неделю N» последним пунктом строки ссылок; строка срочной помощи
обычными буквами; «Прежний ответ ДД.ММ» у открытых; у отвеченных в кабинете нет «Ответ на площадке»; хвост «… Ещё»;
заголовки вкладок и значок; «Жалоб без указания, на кого»; имя / роль в «Кого ругают» только из текста отзыва.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from ekran_upr import razdel, svedeniya
from kabinet import importer, izmeneniya, kopiya, nastrojki, obshchee

SEJCHAS = datetime(2026, 12, 10, 12, 0, tzinfo=obshchee.TZ)
KABINET = Path(__file__).resolve().parent.parent / "kabinet"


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


def baza():
    return nastrojki.poluchit().baza


def upr(kl, put="/upravlyayushchij"):
    assert vojti(kl, 1, "управляющий", PAROL_UPRAV).status_code == 303
    return kl.get(put).text


def admin(kl, put="/spisok"):
    assert vojti(kl, 1, "администратор", PAROL_ADMIN).status_code == 303
    return kl.get(put).text


def ssylki(t: str) -> str:
    i = t.index('id="ssylki-razdelov"')
    return t[i:t.index("</nav>", i)]


def stroka_otzyva(t: str, otzyv_id: int) -> str:
    i = t.index(f'href="/otzyv/{otzyv_id}"')
    return t[i:t.index("</a>", i)]


# ---------- «Нужна срочная помощь у администратора: N», N - только без ответа ----------

def test_p1_svedeniya_bez_skobki_tolko_bez_otveta(kl):
    otkrytyj = dobavit_zadachu(baza(), pomoshch_seychas=1, srok="2026-12-10T23:59:59+05:00", data="2026-12-10")
    otvechen = dobavit_zadachu(baza(), pomoshch_seychas=1, data="2026-12-08", status="otvechena", zakryl="администратор",
                               zakryto="2026-12-09T10:00:00+05:00", opublikovano_kogda="2026-12-09T10:00:00+05:00")
    t = upr(kl)
    sv = svedeniya(t, "srochnye-u-admina")
    assert re.search(r"<summary[^>]*>Нужна срочная помощь у администратора: 1</summary>", sv)
    assert "ответил за неделю" not in t and "ещё нет" not in t
    assert f'href="/otzyv/{otkrytyj}"' in sv and f'href="/otzyv/{otvechen}"' not in sv     # список = число


def test_p1_net_stroki_kogda_vse_otvecheny(kl):
    dobavit_zadachu(baza(), pomoshch_seychas=1, data="2026-12-08", status="otvechena", zakryl="администратор",
                    zakryto="2026-12-09T10:00:00+05:00", opublikovano_kogda="2026-12-09T10:00:00+05:00")
    t = upr(kl)
    assert svedeniya(t, "srochnye-u-admina") == "" and "Нужна срочная помощь у администратора" not in t


def test_p1_opasnye_u_admina(kl):
    oid = dobavit_zadachu(baza(), komu="administrator", opasnyj='["vred"]', kopiya_upr='["opasnyj"]', data="2026-12-09",
                          peredal="управляющий", srok="2026-12-11T23:59:59+05:00")
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(str(baza()))) as c, c:      # опасный по разбору - у управляющего, задача - у администратора
        c.execute("UPDATE razbor SET komu = 'upravlyayushchij' WHERE otzyv_id = ?", (oid,))
    t = upr(kl)
    assert re.search(r">Опасных у администратора \(вы передали\): 1</summary>", svedeniya(t, "opasnye-u-admina"))


# ---------- пустые части скрыты, ссылки наверху - все ----------

def test_p3_pustye_chasti_skryty_ssylki_vse(kl):
    t = upr(kl)
    for kod in ("otvetit", "idet-razbor", "razobrat", "prosrocheno-admin", "svyaz"):
        assert f'id="spisok-{kod}"' not in t, kod
        assert f'data-razdel="{kod}"' in ssylki(t), kod                     # наверху - все части
    assert 'class="ssylka-razdela nol" data-razdel="svyaz"' in ssylki(t)    # ноль - серым, не ссылкой
    assert "Сейчас ничего не требует вашего внимания" in razdel(t, "vnimanie")
    assert "Просмотрено" not in t


def test_p3_vidna_tolko_nepustaya_chast(kl):
    oid = dobavit_zadachu(baza(), komu="upravlyayushchij", opasnyj='["vred"]', kopiya_upr='["opasnyj"]', data="2026-12-09")
    t = upr(kl)
    assert f'href="/otzyv/{oid}"' in razdel(t, "otvetit")
    for kod in ("idet-razbor", "prosrocheno-admin", "svyaz"):
        assert f'id="spisok-{kod}"' not in t, kod
    assert "Сейчас ничего не требует вашего внимания" not in t
    assert "Отзывов, где нужен полный ответ, нет" not in t and "Новых отметок нет" not in t


def test_p3_prosmotreno_nol_ne_pokazyvaetsya(kl):
    # на проверке у управляющего: грубость, ответ администратора опубликован, «Просмотрено» ещё не нажато
    dobavit_zadachu(baza(), kopiya_upr='["grubost"]', data="2026-12-08", status="otvechena", zakryl="администратор",
                    zakryto="2026-12-09T10:00:00+05:00", opublikovano_kogda="2026-12-09T10:00:00+05:00")
    t = upr(kl)
    chast = razdel(t, "razobrat")
    assert 'class="razobrano"' not in chast and "Просмотрено" not in re.sub(r"«Просмотрено»", "", chast)


# ---------- «Выполнено за неделю N» в строке ссылок ----------

def test_p4_vypolneno_v_ssylkah(kl):
    dobavit_zadachu(baza(), kopiya_upr='["grubost"]', data="2026-12-08", status="otvechena", zakryl="администратор",
                    zakryto="2026-12-09T10:00:00+05:00", opublikovano_kogda="2026-12-09T10:00:00+05:00")
    s = ssylki(upr(kl))
    # черта и ссылка в одной обёртке ssylki-para - переносятся вместе
    m = re.search(r'<span class="ssylki-para"><span class="ssylki-razdelitel"[^>]*>\|</span><a class="ssylka-razdela seraya" '
                  r'href="#spisok-vypolneno" data-razdel="vypolneno">Выполнено за неделю <span class="ssylka-chislo">1</span>'
                  r'</a></span>\s*$', s)
    assert m, s
    assert s.index('data-razdel="zhaloby"') < s.index('data-razdel="vypolneno"')       # последним пунктом


def test_p4_vypolneno_nol_seroe_ne_ssylka(kl):
    s = ssylki(upr(kl))
    assert '<span class="ssylka-razdela nol" data-razdel="vypolneno">Выполнено за неделю <span class="ssylka-chislo">0</span></span>' in s


# ---------- строка срочной помощи обычными буквами ----------

def test_p13_svedeniya_obychnymi_bukvami():
    css = (KABINET / "static" / "upravlyayushchij.css").read_text(encoding="utf-8")
    m = re.search(r"details\.svedeniya > summary\.podpis-mut \{([^}]*)\}", css)
    assert m and "text-transform: none" in m.group(1)


# ---------- метки ответа на площадке в списках ----------

def test_p16_otkrytaya_prezhnij_otvet(kl):
    oid = dobavit_zadachu(baza(), data="2026-12-01", pl_data="2026-12-05", pl_izmenen="2026-12-07", zvezd=2)
    t = upr(kl, "/upravlyayushchij/vse?period=vse")
    s = stroka_otzyva(t, oid)
    assert "Прежний ответ 05.12" in s and "Ответ на площадке" not in s


def test_p16_zakrytaya_ploshchadkoj_kak_bylo(kl):
    oid = dobavit_zadachu(baza(), data="2026-12-01", pl_data="2026-12-05", status="otvechena", zakryl="ploshchadka",
                          zakryto="2026-12-05T23:59:59+05:00")
    s = stroka_otzyva(upr(kl, "/upravlyayushchij/vse?period=vse"), oid)
    assert "Ответ на площадке 05.12.2026" in s and "Прежний ответ" not in s


def test_p16_admin_vse_otzyvy(kl):
    oid = dobavit_zadachu(baza(), data="2026-12-01", pl_data="2026-12-05", pl_izmenen="2026-12-07", zvezd=2)
    t = admin(kl, "/otzyvy?period=vse")
    s = stroka_otzyva(t, oid)
    assert "Прежний ответ 05.12" in s and ">Ответ на площадке<" not in s


def test_p17_otvechen_v_kabinete_bez_otveta_na_ploshchadke(kl):
    oid = dobavit_zadachu(baza(), data="2026-12-01", pl_data="2026-12-06", status="otvechena", zakryl="администратор",
                          zakryto="2026-12-06T10:00:00+05:00", opublikovano_kogda="2026-12-06T10:00:00+05:00")
    s = stroka_otzyva(upr(kl, "/upravlyayushchij/vse?period=vse"), oid)
    assert "ответил: администратор" in s
    assert "Ответ на площадке" not in s and "Прежний ответ" not in s


# ---------- хвост «… Ещё» ----------

@pytest.mark.parametrize("bylo, stalo", [
    ("пора на пенсию .… Ещё", "пора на пенсию .…"),
    ("толи… Ещё", "толи…"),
    ("толи ... еще ", "толи…"),
    ("Всё хорошо. Ещё приду", "Всё хорошо. Ещё приду"),         # «Ещё» без многоточия - слово отзыва
    ("Ещё… Ещё раз спасибо", "Ещё… Ещё раз спасибо"),          # не в конце
    ("", ""),
])
def test_p19_srezat_hvost(bylo, stalo):
    assert obshchee.bez_hvosta_eshche(bylo) == stalo


def test_p19_pri_zagruzke():
    assert importer.tekst_dlya_bazy({"tekst": "Сервис страдает.… Ещё"}) == "Сервис страдает.…"
    assert importer.tekst_dlya_bazy({"tekst_ishodnyj": "Дамир молодец… Ещё", "tekst": "[ИМЯ] молодец… Ещё"}) == "Дамир молодец…"


def test_p19_ta_zhe_versiya():
    # в базе - текст без «Ещё», площадка (старый сбор) - с хвостом, новый сбор - полный текст: одна версия, не правка
    assert izmeneniya._tot_zhe_tekst("Сервис страдает… Ещё", "Сервис страдает…")
    assert izmeneniya._tot_zhe_tekst("Сервис страдает, цены разные", "Сервис страдает…")


def test_p19_zagruzka_v_bazu(kl):
    oid = dobavit_zadachu(baza(), tekst=importer.tekst_dlya_bazy({"tekst": "Админы пишут одно.… Ещё"}), data="2026-12-09")
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(str(baza()))) as c:
        assert c.execute("SELECT tekst FROM otzyvy WHERE id = ?", (oid,)).fetchone()[0] == "Админы пишут одно.…"


# ---------- заголовки вкладок и значок ----------

def _title(t: str) -> str:
    return re.search(r"<title>([^<]*)</title>", t).group(1)


def test_p20_zagolovki_upravlyayushchego(kl):
    assert _title(upr(kl)) == "Главная — кабинет"
    assert _title(kl.get("/upravlyayushchij/vse").text) == "Все отзывы — кабинет"
    assert _title(kl.get("/upravlyayushchij/otzyvy?vid=prosrocheno").text) == "Просрочено администратором — кабинет"
    assert "Отзывы темы" not in kl.get("/upravlyayushchij/otzyvy?vid=opasnye").text


def test_p20_zagolovki_administratora(kl):
    assert _title(admin(kl)) == "Главная — кабинет"
    assert _title(kl.get("/otzyvy").text) == "Все отзывы — кабинет"
    assert _title(kl.get("/spisok/otzyvy?vid=prosrocheno").text).startswith("Просрочено")


def test_p30_znachok(kl):
    t = admin(kl)
    assert '<link rel="icon" href="/static/favicon.svg" type="image/svg+xml">' in t
    r = kl.get("/static/favicon.svg")
    assert r.status_code == 200 and "<svg" in r.text


# ---------- «Жалоб без указания, на кого» ----------

def test_p21_bez_ukazaniya_na_kogo(kl):
    dobavit_zadachu(baza(), put="плохой", tekst="Долго ждали, никто не помог", data="2026-12-08", syroe="{}")
    t = upr(kl)
    assert "Жалоб без указания, на кого: 1" in razdel(t, "kogo_rugayut")
    assert "где сотрудник не назван" not in t


# ---------- имя / роль - только из текста отзыва ----------

def _razbor(*kto, grubost_kto=None):
    return {"kto": [{"kak_v_otzyve": k, "status": s} for k, s in kto], "grubost_kto": grubost_kto}


def test_p28_imya_ne_iz_teksta_ne_prinimaetsya():
    r = _razbor(("Цены", "naiden"))
    assert kopiya.kto(r, None, "Вежливо, уютно, дорого, но не продуктивно")["klyuchi"] == []
    assert kopiya.kto(r)["tekst"] == "Цены"                                    # без текста - как раньше


def test_p28_imya_s_okonchaniem():
    assert kopiya.kto(_razbor(("Дамира", "naiden")), None, "Спасибо Дамиру за лечение")["tekst"] == "Дамира"
    assert kopiya.kto(_razbor(("Болат Оразбаевич", "naiden")), None, "Болат был груб")["tekst"] == "Болат Оразбаевич"
    assert kopiya.kto(_razbor(("Тихон", "naiden")), None, "ТИХОН нахамил")["tekst"] == "Тихон"


def test_p28_rol_tolko_iz_teksta():
    r = _razbor(("администратор", "bez_imeni"))
    assert kopiya.kto(r, None, "Админ нагрубила по телефону")["tekst"] == "администратор"
    assert kopiya.kto(r, None, "Всё плохо")["tekst"] == kopiya.KTO_NE_UKAZANO
    assert kopiya.kto(_razbor(grubost_kto="vrach"), None, "Нахамили")["tekst"] == kopiya.KTO_NE_UKAZANO
    assert kopiya.kto(_razbor(grubost_kto="vrach"), None, "Доктор нахамил")["tekst"] == "врач"
    # «Врачи» как имя, слова «врач» в тексте нет - ни имени, ни роли
    assert kopiya.kto(_razbor(("Врачи", "naiden"), ("Цены", "naiden")), None, "Дорого и без толку")["klyuchi"] == []


def test_p28_stomatologiya_ne_vrach():
    # «в другой стоматологии» - о клинике, не о враче (отзыв №57 демо: «Врачи», «Цены» от модели)
    r = _razbor(("Врачи", "naiden"), ("Цены", "naiden"))
    assert kopiya.kto(r, None, "Дорого, нашла решение в другой, простой стоматологии")["klyuchi"] == []
    assert kopiya.kto(_razbor(("стоматолог", "bez_imeni")), None, "Стоматологи хамят")["tekst"] == "врач"


def test_p28_lechenie_bez_imeni_vrach_kak_bylo():
    assert kopiya.kto(_razbor(("Цены", "naiden")), "lechenie", "Пломба выпала")["tekst"] == "врач"


def test_p28_kogo_rugayut_bez_ukazaniya(kl):
    syroe = json.dumps({"razbor": _razbor(("Цены", "naiden"))}, ensure_ascii=False)
    dobavit_zadachu(baza(), put="плохой", tekst="Вежливо, уютно, дорого, но не продуктивно", data="2026-12-08",
                    syroe=syroe)
    t = upr(kl)
    chast = razdel(t, "kogo_rugayut")
    assert 'data-chelovek="Цены"' not in chast
    assert "Жалоб без указания, на кого: 1" in chast
