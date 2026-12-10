"""«Пациент вышел на связь».

Четвёртая часть «Пациент вышел на связь (N)» в «Требует вашего внимания» управляющего, синяя рамка; отзыв там с
     отметки «да», пока управляющий не нажал «Видел» (заметка необязательна, журнал пишется).
Итог обращения выбором из трёх + необязательный комментарий; старый свободный текст - комментарием, код пустой;
     при «нет» итог не показывается и не сохраняется; в «Статистике за период» - «Вышли на связь после отзыва: N, из них
     удалось вернуть: K» по дате отметки, числа - ссылки; «Пациент вышел на связь» вместо «Обратился».
"""
from __future__ import annotations

import html
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from ekran_upr import razdel, schet, stroki_ids, vidimo
from kabinet import nastrojki, obshchee

SEJCHAS = datetime(2026, 12, 10, 12, 0, tzinfo=obshchee.TZ)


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


def adm(kl):
    assert vojti(kl, 1, "администратор", PAROL_ADMIN).status_code == 303


def upr(kl):
    assert vojti(kl, 1, "управляющий", PAROL_UPRAV).status_code == 303


def zadacha(baza, oid) -> dict:
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        return dict(conn.execute("SELECT obratilsya, itog_kod, itog_obrashcheniya, obratilsya_kogda, upr_videl, "
                                 "upr_videl_zametka FROM zadachi WHERE otzyv_id = ?", (oid,)).fetchone())


def zhurnal(baza, oid) -> list[tuple]:
    with closing(sqlite3.connect(str(baza))) as conn:
        return conn.execute("SELECT rol, deystvie, pole, stalo FROM zhurnal WHERE otzyv_id = ? ORDER BY id", (oid,)).fetchall()


def otmetit(kl, oid, **dannye):
    return kl.post(f"/otzyv/{oid}/obratilsya", data=dannye)


# ---------- форма и итог ----------

def test_01_forma_tri_itoga_i_podpisi(kl, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"], tekst="Плохой ФОРМА")
    adm(kl)
    t = kl.get(f"/otzyv/{oid}").text
    # вместо «да / нет» - один переключатель «Пациент вышел на связь»
    assert '<span class="pereklyuchatel-tekst">Пациент вышел на связь</span>' in t
    assert "Пациент вышел на связь: да</label>" not in t and "Пациент вышел на связь: нет</label>" not in t
    assert "обратился: да" not in t.lower() and "Если пациент обратится" not in t
    # кружков «Итог, если уже известен» нет; чем закончилось - словами в поле
    assert 'itog-vybor' not in t and 'name="itog_kod"' not in t and "Итог, если уже известен" not in t
    for podpis in ("Вернулся / записался", "Вопрос решили, не вернулся", "Не договорились"):
        assert podpis not in t, podpis
    assert 'name="itog"' in t and "С чем вышел на связь, что сказал, чем закончилось</label>" in t
    css = (nastrojki.KOREN / "kabinet" / "static" / "stil.css").read_text(encoding="utf-8")
    # поле, итог и «Сохранить» видны только при включённом переключателе - без JS
    assert ".forma-svyaz:has([data-svyaz]:checked) .svyaz-podrobno { display: block; }" in css


def test_02_da_s_itogom_sohranyaetsya_i_v_zhurnal(kl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza)
    adm(kl)
    # итог выбором больше не принимается - поле itog_kod (старая вкладка) не читается, код не пишется
    r = otmetit(kl, oid, obratilsya="da", itog_kod="vernulsya", itog="Записали на 15.12, всё решили")
    assert r.status_code == 303
    z = zadacha(baza, oid)
    assert (z["obratilsya"], z["itog_kod"], z["itog_obrashcheniya"]) == ("da", None, "Записали на 15.12, всё решили")
    assert z["obratilsya_kogda"].startswith("2026-12-10") and z["upr_videl"] is None
    t = kl.get(f"/otzyv/{oid}").text
    assert "Пациент вышел на связь: Записали на 15.12, всё решили" in t and "Итог:" not in t and "итог:" not in t
    polya = {p for rol, d, p, _ in zhurnal(baza, oid) if d == "obratilsya"}
    assert {"obratilsya", "itog_obrashcheniya", "obratilsya_kogda"} <= polya and "itog_kod" not in polya
    # повторное «да» не сдвигает дату отметки; неизвестный код итога - не ошибка (поле не читается)
    otmetit(kl, oid, obratilsya="da", itog="")
    assert zadacha(baza, oid)["obratilsya_kogda"] == z["obratilsya_kogda"]
    assert otmetit(kl, oid, obratilsya="da", itog_kod="nepoymi").status_code == 303
    assert zadacha(baza, oid)["itog_kod"] is None


def test_02b_staryj_itog_v_baze_ne_stiraetsya_i_ne_viden(kl, okruzhenie):
    """Старые итоги в базе не стираются - просто не показываются (и при снятии отметки код остаётся)."""
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, obratilsya="da", itog_kod="vernulsya", obratilsya_kogda="2026-12-09T10:00:00+05:00")
    adm(kl)
    t = kl.get(f"/otzyv/{oid}").text
    assert "Вернулся / записался" not in t and "· итог:" not in t
    upr(kl)
    for adres in ("/upravlyayushchij", f"/otzyv/{oid}", "/upravlyayushchij/svyaz?period=mesyac"):
        assert "Вернулся / записался" not in kl.get(adres).text, adres
    otmetit(kl, oid, obratilsya="net")
    assert zadacha(baza, oid)["itog_kod"] == "vernulsya" and zadacha(baza, oid)["obratilsya"] == "net"


def test_03_net_itog_ne_prinimaetsya_i_ochishchaetsya(kl, okruzhenie):
    """При «нет» комментарий не сохраняется; был - очищается (код итога не трогается)."""
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza)
    adm(kl)
    otmetit(kl, oid, obratilsya="da", itog_kod="vernulsya", itog="Записали")
    assert otmetit(kl, oid, obratilsya="net", itog_kod="resheno", itog="что-то").status_code == 303
    z = zadacha(baza, oid)
    assert (z["obratilsya"], z["itog_kod"], z["itog_obrashcheniya"], z["obratilsya_kogda"]) == ("net", None, "", None)
    t = kl.get(f"/otzyv/{oid}").text
    assert "data-svyaz checked" not in t and "Вернулся" not in t
    oid2 = dobavit_zadachu(baza)
    otmetit(kl, oid2, obratilsya="net", itog_kod="vernulsya", itog="коммент")
    # выключенный переключатель на неотмеченном отзыве ничего не меняет
    assert (zadacha(baza, oid2)["obratilsya"], zadacha(baza, oid2)["itog_kod"], zadacha(baza, oid2)["itog_obrashcheniya"]) == (None, None, None)


def test_04_staryj_svobodnyj_tekst_ne_teryaetsya(kl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, obratilsya="da", itog_obrashcheniya="Позвонил сам, записали на чистку")
    adm(kl)
    t = kl.get(f"/otzyv/{oid}").text
    assert "Записано раньше: Позвонил сам, записали на чистку" in t             # строкой под переключателем
    upr(kl)
    d = kl.get("/upravlyayushchij").text
    assert stroki_ids(d, "svyaz") == [oid]
    # метки «Итог: …» в строках нет; старый текст - в карточке («Записано раньше»)
    assert "Итог:" not in razdel(d, "svyaz") and "Позвонил сам" not in razdel(d, "svyaz")


# ---------- часть «Пациент вышел на связь» и «Видел» ----------

def test_05_chast_svyaz_sinyaya_i_videl(kl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, tekst="Долго ждал СВЯЗЬ", zvezd=2, data="2026-12-05")
    drugoj = dobavit_zadachu(baza, tekst="Без отметки")
    upr(kl)
    t = kl.get("/upravlyayushchij").text
    assert schet(t, "svyaz") == 0 and 'id="spisok-svyaz"' not in t        # пустая часть не выводится
    adm(kl)
    otmetit(kl, oid, obratilsya="da", itog_kod="resheno", itog="")
    upr(kl)
    t = kl.get("/upravlyayushchij").text
    s = razdel(t, "svyaz")
    assert '<section class="spisok-upr chast svyaz sinyaya" id="spisok-svyaz">' in t
    assert "Пациент вышел на связь (1)" in vidimo(s) and stroki_ids(t, "svyaz") == [oid] and drugoj not in stroki_ids(t, "svyaz")
    assert "05.12.2026" in s and "★★" in s and "Итог:" not in s and "Вопрос решили" not in s
    # часть - четвёртая, после «Просрочено администратором»; число блока включает её
    # (пустая «Просрочено администратором» не выводится; порядок частей - по строке ссылок)
    assert t.index('data-razdel="prosrocheno-admin"') < t.index('data-razdel="svyaz"')
    assert t.index('id="spisok-vnimanie"') < t.index('id="spisok-svyaz"') < t.index('id="spisok-zhaloby"')
    assert schet(t, "vnimanie") >= 1
    css = (nastrojki.KOREN / "kabinet" / "static" / "upravlyayushchij.css").read_text(encoding="utf-8")
    assert ".spisok-upr.chast.sinyaya summary.spisok-zagolovok { border-left: 5px solid #3a66c9;" in css
    # карточка: блок «Видел» у управляющего
    k = kl.get(f"/otzyv/{oid}").text
    assert f'action="/upravlyayushchij/otzyv/{oid}/prosmotreno"' in k and ">Просмотрено</button>" in k
    r = kl.post(f"/upravlyayushchij/otzyv/{oid}/videl", data={"zametka": "Позвоню в пятницу"})
    assert r.status_code == 303 and r.headers["location"] == "/upravlyayushchij"
    z = zadacha(baza, oid)
    assert z["upr_videl"].startswith("2026-12-10") and z["upr_videl_zametka"] == "Позвоню в пятницу"
    assert ("upravlyayushchij", "videl", "upr_videl_zametka", "Позвоню в пятницу") in zhurnal(baza, oid)
    t = kl.get("/upravlyayushchij").text
    assert stroki_ids(t, "svyaz") == [] and schet(t, "svyaz") == 0
    k = kl.get(f"/otzyv/{oid}").text
    assert "Позвоню в пятницу" in k and ">Сохранить заметку</button>" in k
    # без заметки - можно; повтор сохраняет время первого «Видел»
    assert kl.post(f"/upravlyayushchij/otzyv/{oid}/videl", data={"zametka": ""}).status_code == 303
    assert zadacha(baza, oid)["upr_videl"] == z["upr_videl"]
    # не «да» - нельзя; администратору - нельзя; администратор блока «Видел» не видит
    assert kl.post(f"/upravlyayushchij/otzyv/{drugoj}/videl", data={}).status_code == 400
    adm(kl)
    assert kl.post(f"/upravlyayushchij/otzyv/{oid}/videl", data={}).status_code == 403
    assert "/prosmotreno" not in kl.get(f"/otzyv/{oid}").text


def test_06_snova_da_posle_net_vozvrashchaet_v_chast(kl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza)
    adm(kl)
    otmetit(kl, oid, obratilsya="da")
    upr(kl)
    kl.post(f"/upravlyayushchij/otzyv/{oid}/videl", data={})
    assert stroki_ids(kl.get("/upravlyayushchij").text, "svyaz") == []
    otmetit(kl, oid, obratilsya="net")
    otmetit(kl, oid, obratilsya="da", itog_kod="vernulsya")
    assert stroki_ids(kl.get("/upravlyayushchij").text, "svyaz") == [oid]


# ---------- строка в «Статистике за период» ----------

def test_07_statistika_vyshli_na_svyaz_bez_vernulis(kl, okruzhenie):
    """На главной - «Пациент вышел на связь: N», «из них вернулись» убрано; список vid=vernuli - 404."""
    baza = okruzhenie["baza"]
    v1 = dobavit_zadachu(baza, obratilsya="da", itog_kod="vernulsya", obratilsya_kogda="2026-12-01T10:00:00+05:00")
    v2 = dobavit_zadachu(baza, obratilsya="da", itog_kod="resheno", obratilsya_kogda="2026-11-20T10:00:00+05:00")
    v3 = dobavit_zadachu(baza, obratilsya="da", obratilsya_kogda="2026-12-09T10:00:00+05:00")
    dobavit_zadachu(baza, obratilsya="da", itog_kod="vernulsya", obratilsya_kogda="2026-09-01T10:00:00+05:00")  # вне месяца
    # старая отметка без даты: миграция (baza.prostavit_obratilsya_kogda) ставит ей дату (здесь - создание задачи,
    # 10.12), и она считается, как в части «Пациент вышел на связь»
    v5 = dobavit_zadachu(baza, obratilsya="da", itog_kod="vernulsya")
    dobavit_zadachu(baza, obratilsya="net", obratilsya_kogda=None)
    upr(kl)
    t = kl.get("/upravlyayushchij").text
    blok = t[t.index('id="svyaz-chisla"'):t.index("</div>", t.index('id="svyaz-chisla"'))]
    assert "Пациент вышел на связь: 4" in vidimo(blok) and "вернулись" not in blok
    assert "%" not in blok
    ssylki = re.findall(r'<a class="chislo-ssylka" href="([^"]+)">(\d+)</a>', blok)
    assert [n for _, n in ssylki] == ["4"]
    for adres, n in ssylki:
        f = kl.get(html.unescape(adres)).text
        ids = [int(x) for x in re.findall(r'<a class="stroka stroka-upr(?: prosrochen)?" href="/otzyv/(\d+)"', f)]
        assert len(ids) == int(n), adres
    f = kl.get("/upravlyayushchij/svyaz", params={"period": "mesyac"}).text
    assert set(int(x) for x in re.findall(r'href="/otzyv/(\d+)"', f)) == {v1, v2, v3, v5}
    assert '<h1 id="zagolovok-filtra">Пациент вышел на связь (4) — последние 30 дней</h1>' in f
    assert "Итог:" not in f and "Вернулся / записался" not in f
    assert kl.get("/upravlyayushchij/svyaz", params={"period": "mesyac", "vid": "vernuli"}).status_code == 404
    # за год - и сентябрьская отметка
    t = kl.get("/upravlyayushchij?period=god").text
    blok = t[t.index('id="svyaz-chisla"'):t.index("</div>", t.index('id="svyaz-chisla"'))]
    assert "Пациент вышел на связь: 5" in vidimo(blok) and "вернулись" not in blok
    assert kl.get("/upravlyayushchij/svyaz", params={"vid": "x"}).status_code == 404
    adm(kl)
    assert kl.get("/upravlyayushchij/svyaz").status_code == 403


def test_08_nol_ne_ssylka(kl, okruzhenie):
    upr(kl)
    t = kl.get("/upravlyayushchij").text
    blok = t[t.index('id="svyaz-chisla"'):t.index("</div>", t.index('id="svyaz-chisla"'))]
    # «0, из них удалось вернуть: 0» читалось как провал - при нуле прямо: отметок нет
    assert "За период отметок «Пациент вышел на связь» нет" in vidimo(blok) and "<a " not in blok
