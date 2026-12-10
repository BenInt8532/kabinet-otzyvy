"""Карточка и списки: метки изменения отзыва, итог связи, срочные, права и «Открыть снова» управляющего.

1. Метки: в списках, «Требует внимания», на дашборде «Изменил отзыв · 4★ → 2★»; в карточке «Автор изменил отзыв · 4★ →
   2★»; цвета везде: упала - красная, выросла - зелёная, та же - серая.
2. Итог связи - просто текстом в поле, ничего отмечать не надо -> кружков итога нет
   (тесты - в test_svyaz.py и test_kartochka_blok3.py).
3. Срочные: везде «Нужна помощь сейчас» -> «Нужна срочная помощь».
4. Права управляющего: любой отзыв может закрыть - доступ полный, как у администратора.
5. «Открыть снова» есть и у управляющего.
"""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from kabinet import importer, metki, obshchee, svodka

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
        return dict(conn.execute("SELECT * FROM zadachi WHERE otzyv_id = ?", (oid,)).fetchone())


def zhurnal(baza, oid) -> list[tuple]:
    with closing(sqlite3.connect(str(baza))) as conn:
        return conn.execute("SELECT rol, deystvie, pole, stalo FROM zhurnal WHERE otzyv_id = ? ORDER BY id", (oid,)).fetchall()


# ---------- 1. «Изменил отзыв · 4★ → 2★» ----------

def test_1_metka_izmeneniya_cveta():
    assert metki.metka_izmeneniya(4, 2) == {"tekst": "Изменил отзыв · 4★ → 2★", "cvet": "krasnyj", "klass": "s1-hi"}
    assert metki.metka_izmeneniya(2, 5)["klass"] == "s1-zel"
    assert metki.metka_izmeneniya(3, 3) == {"tekst": "Изменил отзыв · 3★ → 3★", "cvet": "seryj", "klass": "s1-ser"}
    assert metki.metka_izmeneniya(4, 2, metki.TEKST_AVTOR_IZMENIL)["tekst"] == "Автор изменил отзыв · 4★ → 2★"


def test_1_upravlyayushchemu_v_trebuet_vnimaniya_i_kartochka_sovpadaet(kl, okruzhenie):
    """Повторное недовольство (причина копии napisal_snova) в «Требует внимания»: «Изменил отзыв · 4★ → 1★» красной;
    оценка та же - серой; без прежней оценки - «Изменил отзыв» серой (; было - красная). Шапка карточки - те же цифры и
    тот же цвет, со словом «Автор»."""
    baza = okruzhenie["baza"]
    huzhe = dobavit_zadachu(baza, zvezd=1, bylo_zvezd=4, bylo_tekst="Было неплохо", komu="upravlyayushchij",
                            kopiya_upr='["napisal_snova"]', tekst="Стало хуже ОТЗЫВ-ХУЖЕ")
    ta_zhe = dobavit_zadachu(baza, zvezd=2, bylo_zvezd=2, bylo_tekst="Долго ждал", komu="upravlyayushchij",
                             kopiya_upr='["napisal_snova"]', tekst="Совсем другой текст ТА-ЖЕ")
    bez = dobavit_zadachu(baza, zvezd=2, komu="upravlyayushchij", kopiya_upr='["napisal_snova"]', tekst="БЕЗ-ПРЕЖНЕЙ")
    upr(kl)
    t = kl.get("/upravlyayushchij").text

    def stroka(oid):
        return re.search(rf'<a class="stroka stroka-upr[^"]*" href="/otzyv/{oid}">(.*?)</a>', t, re.S).group(1)
    assert 's1-hi">Изменил отзыв · 4★ → 1★</span>' in stroka(huzhe)
    assert 's1-ser">Изменил отзыв · 2★ → 2★</span>' in stroka(ta_zhe)
    assert 's1-ser">Изменил отзыв</span>' in stroka(bez)        # оценка до правки неизвестна - всегда серая
    assert "написал снова" not in t
    karta = kl.get(f"/otzyv/{huzhe}").text
    assert re.search(r'class="prio s1-hi metka-snova"[^>]*>Автор изменил отзыв · 4★ → 1★<', karta)
    assert "Причина: Изменил отзыв" in karta or "Причина:" not in karta


def test_1_pravka_bez_prezhnej_versii_seraya_izmenil(kl, okruzhenie):
    """Отзыв изменён после ответа клиники на площадке, прежней версии нет: в списке - серая «Изменил отзыв» без цифр,
    в карточке - «Автор изменил отзыв (дата)» (было «Автор написал снова»)."""
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, data="2026-12-05", pl_data="2026-12-03", pl_tekst="Спасибо", tekst="ПРАВКА-БЕЗ-ВЕРСИИ")
    adm(kl)
    sp = kl.get("/spisok").text
    assert 's1-ser">Изменил отзыв</span>' in sp and "Автор написал снова" not in sp
    assert "Автор изменил отзыв (05.12.2026)" in kl.get(f"/otzyv/{oid}").text


# ---------- 3. «Нужна срочная помощь» ----------

def test_3_pereimenovano_vezde(kl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, pomoshch_seychas=1, srok="2026-12-10T23:59:00+05:00",
                          pometki='["нужна помощь сейчас — связаться сегодня"]', tekst="СРОЧНЫЙ")
    adm(kl)
    sp = kl.get("/spisok").text
    assert "Нужна срочная помощь" in sp and "помощь сейчас" not in sp.lower()
    karta = kl.get(f"/otzyv/{oid}").text
    # «Что сделать» показывает просрочку/срок по правилу сроков; пометка цепочки в рекомендациях - новыми словами
    assert "Нужна срочная помощь — связаться сегодня" in karta and "помощь сейчас" not in karta.lower()
    upr(kl)
    glav = kl.get("/upravlyayushchij").text
    assert ">Нужна срочная помощь у администратора: 1</summary>" in glav and "помощь сейчас" not in glav.lower()


def test_3_metka_srochnoj_pomoshchi_v_shapke(kl, okruzhenie):
    """Открытый отзыв со срочной помощью: в шапке карточки - красная метка «Нужна срочная помощь»."""
    oid = dobavit_zadachu(okruzhenie["baza"], pomoshch_seychas=1, srok="2026-12-11T23:59:00+05:00", tekst="СРОЧНЫЙ")
    adm(kl)
    t = kl.get(f"/otzyv/{oid}").text
    shapka = t[t.index('<div class="darkband">'):t.index('<div class="kartochka-kolonki">')]
    assert '<span class="prio s1-hi">Нужна срочная помощь</span>' in shapka


# ---------- 4. права управляющего ----------

def test_4_upravlyayushchij_zakryvaet_ne_pro_nas_u_administratora(kl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, put="не про нас", ne_pro_nas=1, otvet="")
    upr(kl)
    t = kl.get(f"/otzyv/{oid}").text
    assert '<button type="submit" class="b">Закрыть без ответа</button>' in t
    assert "Причина запишется сама: отзыв не про клинику" in t
    r = kl.post(f"/otzyv/{oid}/otvet-ne-nuzhen")
    assert r.status_code == 303 and r.headers["location"] == "/upravlyayushchij"
    z = zadacha(baza, oid)
    # zakryl - «ответ не нужен» (не ответ, в работу администратора не идёт); кто закрыл - журнал
    assert (z["status"], z["zakryl"], z["komu"], z["opublikovano_kogda"]) == ("otvechena", obshchee.ZAKRYL_NE_NUZHEN,
                                                                               "administrator", None)
    assert ("upravlyayushchij", "otvet_ne_nuzhen", "status", "otvechena") in zhurnal(baza, oid)


def test_4_upravlyayushchij_vidit_knopki_administratora_na_ego_otzyve(kl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, otvet="Черновик администратора")
    upr(kl)
    t = kl.get(f"/otzyv/{oid}").text
    assert f'action="/upravlyayushchij/otzyv/{oid}/opublikoval"' in t and ">Опубликовал</button>" in t
    assert "data-kopirovat>Скопировать</button>" in t and "data-izmenit>Изменить</button>" in t
    assert 'id="obratilsya"' in t and 'action="/otzyv/' in t and "/zametka" in t
    assert "Передать администратору" in t
    # «Закрыть без ответа» - только в трёх случаях, как у администратора: у обычного плохого отзыва её нет
    assert "Закрыть без ответа</button>" not in t


def test_4_zakryt_peredannuyu_i_opechatku(kl, okruzhenie):
    baza = okruzhenie["baza"]
    peredana = dobavit_zadachu(baza, put="не жалоба", otvet="", status="peredana", peredal="администратор")
    opechatka = dobavit_zadachu(baza, zvezd=3, tekst="Долго ждал приёма!", bylo_zvezd=3, bylo_tekst="Долго ждал приёма",
                                komu="upravlyayushchij")
    upr(kl)
    assert kl.post(f"/otzyv/{peredana}/otvet-ne-nuzhen").status_code == 303
    assert zadacha(baza, peredana)["status"] == "otvechena"
    assert "Причина запишется сама: автор поправил опечатку" in kl.get(f"/otzyv/{opechatka}").text
    assert kl.post(f"/otzyv/{opechatka}/otvet-ne-nuzhen").status_code == 303
    assert zadacha(baza, opechatka)["zakryl"] == obshchee.ZAKRYL_NE_NUZHEN


def test_4_administrator_po_prezhnemu_tolko_svoi(kl, okruzhenie):
    baza = okruzhenie["baza"]
    chuzhaya = dobavit_zadachu(baza, put="не про нас", ne_pro_nas=1, otvet="", komu="upravlyayushchij")
    adm(kl)
    assert "Закрыть без ответа</button>" not in kl.get(f"/otzyv/{chuzhaya}").text
    assert kl.post(f"/otzyv/{chuzhaya}/otvet-ne-nuzhen").status_code == 404
    assert zadacha(baza, chuzhaya)["status"] == "otkryta"


def test_4_otvet_upravlyayushchego_ne_rabota_administratora(kl, okruzhenie):
    """Переписан: ответ управляющего на задачу
    администратора (zakryl «управляющий») считается в «Новых отвечено» и «в срок» вместе с ответом администратора;
    под числом - «из них управляющий 1». Имя теста оставлено прежним, чтобы история была видна."""
    baza = okruzhenie["baza"]
    srok = "2026-12-11T23:59:00+05:00"
    ego = dobavit_zadachu(baza, data="2026-12-09", srok=srok)
    svoj = dobavit_zadachu(baza, data="2026-12-09", srok=srok)
    upr(kl)
    assert kl.post(f"/upravlyayushchij/otzyv/{ego}/opublikoval", data={"status_bylo": "otkryta"}).status_code == 303
    assert zadacha(baza, ego)["zakryl"] == "управляющий"
    adm(kl)
    assert kl.post(f"/otzyv/{svoj}/opublikoval", data={"status_bylo": "otkryta"}).status_code == 303
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        nedelya = svodka.rabota_za_nedelyu(conn, 1)
        d = svodka.za_period(conn, 1, "mesyac")
    assert sorted(s["otzyv_id"] for s in nedelya["novye_otzyvy"]) == sorted([svoj, ego]) and nedelya["v_srok"] == 2
    assert nedelya["novye_upravlyayushchij"] == 1 and nedelya["starye_upravlyayushchij"] == 0
    assert (d["rabota"]["v_srok"]["x"], d["rabota"]["v_srok"]["y"]) == (2, 2)
    t = kl.get("/spisok").text
    assert 'из них управляющий <span data-chislo="novye-upr">1</span>' in t and 'data-chislo="starye-upr"' not in t
    # охват («Ответили на отзывы») - ответ клиники, кто бы ни нажал: оба
    assert d["merila"]["ohvat"]["plohie"]["x"] == 2


# ---------- 5. «Открыть снова» ----------

def test_5_otkryt_snova_u_upravlyayushchego(kl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, status="otvechena", zakryl="администратор", zakryto="2026-12-08T10:00:00+05:00",
                          opublikovano_kogda="2026-12-08T10:00:00+05:00", srok="2026-12-08T23:59:00+05:00",
                          peredal="управляющий", peredano_kommentarij="старая передача")
    adm(kl)
    assert "Открыть снова" not in kl.get(f"/otzyv/{oid}").text                 # администратору кнопку не даём
    assert kl.post(f"/upravlyayushchij/otzyv/{oid}/otkryt-snova").status_code == 403
    upr(kl)
    t = kl.get(f"/otzyv/{oid}").text
    assert re.search(rf'<form method="post" action="/upravlyayushchij/otzyv/{oid}/otkryt-snova"[^>]*>\s*'
                     r'<input type="hidden" name="status_bylo" value="otvechena">[^<]*(?:\{#.*?#\})?\s*'
                     r'<button type="submit" class="b">Открыть снова</button>', t)
    r = kl.post(f"/upravlyayushchij/otzyv/{oid}/otkryt-snova", data={"status_bylo": "otvechena"})
    assert r.status_code == 303 and r.headers["location"] == f"/otzyv/{oid}"
    z = zadacha(baza, oid)
    # срок - как при передаче отвеченного (до конца следующего дня от нажатия); хозяин - управляющий
    assert (z["status"], z["komu"], z["srok"], z["zakryl"], z["zakryto"], z["srok_polnyj"], z["peredal"]) == (
        "otkryta", "upravlyayushchij", "2026-12-11T23:59:59+05:00", None, None, None, "управляющий")
    assert ("upravlyayushchij", "otkryl_snova", "status", "otkryta") in zhurnal(baza, oid)
    t = kl.get(f"/otzyv/{oid}").text
    assert "Управляющий: Ответить до 11.12" in t and ">Опубликовал</button>" in t and "Открыть снова" not in t
    assert "передал администратору" not in t
    # повторное нажатие (старая страница) ничего не меняет
    assert kl.post(f"/upravlyayushchij/otzyv/{oid}/otkryt-snova", data={"status_bylo": "otvechena"}).status_code == 303
    assert zadacha(baza, oid)["srok"] == "2026-12-11T23:59:59+05:00"
    # видно в «Требует вашего внимания»
    assert f'href="/otzyv/{oid}"' in kl.get("/upravlyayushchij").text
    # загрузка не возвращает задачу администратору и не пересчитывает срок (маршрут задал человек)
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        conn.row_factory = sqlite3.Row
        importer.prostavit_hozyaev(conn, 1)
    assert zadacha(baza, oid)["komu"] == "upravlyayushchij"


def test_5_otkryt_snova_zakrytyj_bez_otveta_i_staryj(kl, okruzhenie):
    baza = okruzhenie["baza"]
    staryj = dobavit_zadachu(baza, status="otvechena", zakryl=obshchee.ZAKRYL_NE_NUZHEN, staryj=1, novyj=0,
                             zakryto="2026-12-08T10:00:00+05:00", put="не про нас", ne_pro_nas=1, otvet="")
    upr(kl)
    assert "Открыть снова</button>" in kl.get(f"/otzyv/{staryj}").text
    kl.post(f"/upravlyayushchij/otzyv/{staryj}/otkryt-snova", data={"status_bylo": "otvechena"})
    z = zadacha(baza, staryj)
    assert (z["status"], z["komu"], z["srok"], z["zakryl"]) == ("otkryta", "upravlyayushchij", None, None)   # старый - без срока


def test_5_otkryt_snova_tolko_zakrytye(kl, okruzhenie):
    baza = okruzhenie["baza"]
    otkr = dobavit_zadachu(baza)
    upr(kl)
    assert "Открыть снова" not in kl.get(f"/otzyv/{otkr}").text
    kl.post(f"/upravlyayushchij/otzyv/{otkr}/otkryt-snova", data={"status_bylo": "otkryta"})
    assert zadacha(baza, otkr)["komu"] == "administrator"


def test_5_podskazka_zakrytoj_zadachi(kl, okruzhenie):
    baza = okruzhenie["baza"]
    otvechen = dobavit_zadachu(baza, status="otvechena", zakryl="администратор", zakryto="2026-12-08T10:00:00+05:00",
                               opublikovano_kogda="2026-12-08T10:00:00+05:00")
    bez = dobavit_zadachu(baza, status="otvechena", zakryl=obshchee.ZAKRYL_NE_NUZHEN, zakryto="2026-12-08T10:00:00+05:00",
                          put="не про нас", ne_pro_nas=1, otvet="")
    upr(kl)
    assert "Ответ уже опубликован. «Открыть снова» — она снова откроется у вас" in kl.get(f"/otzyv/{otvechen}").text
    assert "Задача закрыта без ответа. «Открыть снова»" in kl.get(f"/otzyv/{bez}").text
