"""Правки после смотра демо: галочки (Shift-диапазон, плавающая панель, без «Выбрать все»),
необязательный комментарий управляющего, полоса и метка «Плохой / Хороший отзыв» в карточке.

Свёрнутые части «Все отзывы клиники» - test_dashbord_poryadok.py::test_13 и test_peredacha_vse_razbor.py::test_10;
«Просмотреть все» администратора - test_peredacha_vse_razbor.py::test_08 и test_11_spisok_vse_tri_spiska ниже.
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
from ekran_upr import razdel, stroki_ids
from kabinet import nastrojki, obshchee

KLINIKA_A = 1
SEJCHAS = datetime(2026, 12, 1, 12, 0, tzinfo=obshchee.TZ)
STATIKA = nastrojki.KOREN / "kabinet" / "static"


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
    assert vojti(kl, KLINIKA_A, "администратор", PAROL_ADMIN).status_code == 303


def upr(kl):
    assert vojti(kl, KLINIKA_A, "управляющий", PAROL_UPRAV).status_code == 303


def zadacha(baza, otzyv_id) -> dict:
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        return dict(conn.execute("SELECT * FROM zadachi WHERE otzyv_id = ?", (otzyv_id,)).fetchone())


# ---------- галочки ----------

def test_09_galochki_shift_panel_bez_vybrat_vse(kl, okruzhenie):
    baza = okruzhenie["baza"]
    for i in range(3):
        dobavit_zadachu(baza, tekst=f"ПЛОХОЙ {i}")
    dobavit_zadachu(baza, tekst="ХОРОШИЙ", put="хороший", zvezd=5)
    upr(kl)
    t = kl.get("/upravlyayushchij/vse").text
    assert "data-vybrat-vse" not in t and "Выбрать все" not in t                       # (в) убрана
    # (б) плавающая панель: скрыта до первой галочки, «Выбрано: N», кнопка отправляет форму передачи, «Снять выбор»
    panel = t[t.index('<div class="panel-vybora"'):]
    panel = panel[:panel.index("</div>")]
    assert 'data-panel-vybora' in panel and " hidden>" in panel
    assert 'Выбрано: <strong data-vybrano>0</strong>' in panel
    assert '<button type="submit" class="b main" form="forma-peredat">Передать администратору</button>' in panel
    assert '<button type="button" class="b" data-snyat-vybor>Снять выбор</button>' in panel
    css = (STATIKA / "upravlyayushchij.css").read_text(encoding="utf-8")
    assert re.search(r"\.panel-vybora \{[^}]*position: fixed;[^}]*bottom: 0;", css)
    # (а) Shift-диапазон - только внутри одного списка: у каждой группы свой data-spisok-galochek
    s = razdel(t, "vse")
    assert s.count("data-spisok-galochek") == 8      # 4 части (с «Закрыто без ответа») × «Плохие»/«Хорошие»
    js = (STATIKA / "kabinet.js").read_text(encoding="utf-8")
    for kusok in ("sobytie.shiftKey", 'closest("[data-spisok-galochek]")',
                  'spisok === poslednyayaGalochka.closest("[data-spisok-galochek]")',
                  "panel.hidden = n === 0", "[data-galochka]:checked", "[data-snyat-vybor]"):
        assert kusok in js, kusok
    assert "data-vybrat-vse" not in js


# ---------- комментарий ----------

def test_10_kommentarij_upravlyayushchego_neobyazatelen_administratora_obyazatelen(kl, okruzhenie):
    baza = okruzhenie["baza"]
    a, b = dobavit_zadachu(baza, tekst="А"), dobavit_zadachu(baza, tekst="Б")
    adm(kl)
    r = kl.post(f"/otzyv/{a}/peredat", data={"kommentarij": "  "})                  # администратор -> управляющему
    assert r.status_code == 400 and "Напишите, почему передаёте" in r.text
    assert 'name="kommentarij" rows="3" maxlength="1000" required' in kl.get(f"/otzyv/{a}").text
    upr(kl)
    t = kl.get("/upravlyayushchij/vse").text
    assert '<textarea class="ot" id="peredat-vse-kommentarij" name="kommentarij" rows="3" maxlength="1000"></textarea>' in t
    r = kl.post("/upravlyayushchij/peredat-neskolko", data={"otzyv_id": [str(a), str(b)], "kommentarij": ""})
    assert r.status_code == 303 and r.headers["location"] == "/upravlyayushchij/vse?peredano=2"
    for oid in (a, b):
        z = zadacha(baza, oid)
        assert (z["komu"], z["peredal"], z["peredano_kommentarij"]) == ("administrator", "управляющий", "")
    with closing(sqlite3.connect(str(baza))) as conn:                                  # пустой заметкой в ленту не пишется
        assert conn.execute("SELECT COUNT(*) FROM zametki WHERE otzyv_id IN (?, ?)", (a, b)).fetchone()[0] == 0
    adm(kl)
    assert set(stroki_ids(kl.get("/spisok").text, "ot-upravlyayushchego")) == {a, b}


# ---------- «Просмотреть все» администратора ----------

def test_11_spisok_vse_tri_spiska(kl, okruzhenie):
    baza = okruzhenie["baza"]
    ot_upr = dobavit_zadachu(baza, tekst="ОТ УПР", peredal="управляющий", peredano_kogda="2026-11-30T10:00:00+05:00")
    ploh = dobavit_zadachu(baza, tekst="ПЛОХОЙ")
    hor_star = dobavit_zadachu(baza, tekst="ХОРОШИЙ СТАРЫЙ", put="хороший", zvezd=5, data="2026-11-20", staryj=1, novyj=0)
    hor_svezh = dobavit_zadachu(baza, tekst="ХОРОШИЙ СВЕЖИЙ", put="хороший", zvezd=5, data="2026-11-25", staryj=1, novyj=0)
    otv = dobavit_zadachu(baza, tekst="ОТВЕЧЕН", status="otvechena")
    adm(kl)
    t = kl.get("/spisok/vse").text
    assert stroki_ids(t, "ot-upravlyayushchego") == [ot_upr] and stroki_ids(t, "plohie") == [ploh]
    assert stroki_ids(t, "horoshie") == [hor_svezh, hor_star]                          # свежие выше
    assert otv not in stroki_ids(t, "plohie") + stroki_ids(t, "horoshie")              # отвеченных нет
    for kod, klass in (("plohie", "spisok-plohie"), ("horoshie", "spisok-horoshie")):
        assert f'<section class="spisok-upr {klass}' in t and f'id="spisok-{kod}"' in t
    assert "(<span class=\"schet" in razdel(t, "plohie")                                # «Плохие (N)»
    css = (STATIKA / "upravlyayushchij.css").read_text(encoding="utf-8")
    assert ".spisok-upr.spisok-plohie:not(.chast) > details { border-left-color: #d92c2c; }" in css
    assert ".spisok-upr.spisok-horoshie:not(.chast) > details," in css and "border-left-color: #2f9e5b; }" in css


# ---------- карточка ----------

def test_12_kartochka_polosa_i_metka(kl, okruzhenie):
    baza = okruzhenie["baza"]
    ploh = dobavit_zadachu(baza, tekst="ПЛОХОЙ")
    hor = dobavit_zadachu(baza, tekst="ХОРОШИЙ", put="хороший — благодарность", zvezd=5)
    for vojti_kak in (adm, upr):                                                       # одинаково у обеих ролей
        vojti_kak(kl)
        t = kl.get(f"/otzyv/{ploh}").text
        assert '<span class="prio metka-plohoj">Плохой отзыв</span>' in t and "Хороший отзыв" not in t
        assert '<div class="pt otzyv-plohoj">' in t
        t = kl.get(f"/otzyv/{hor}").text
        assert '<span class="prio metka-horoshij">Хороший отзыв</span>' in t and "Плохой отзыв" not in t
        assert '<div class="pt otzyv-horoshij">' in t
        # черновик и «Что писать / Чего не писать» не красятся
        assert "otzyv-horoshij" not in t[t.index('id="rekomendacii"'):]
    css = (STATIKA / "stil.css").read_text(encoding="utf-8")
    assert ".metka-plohoj { background: #fae5e5;" in css and ".metka-horoshij { background: #2f9e5b;" in css


# ---------- «Что писать» - только правила ----------

def _chto_pisat(t: str) -> str:
    i = t.index('<div class="razdel chto-pisat">')                # раздел блока «Рекомендации к ответу»
    return t[i:t.index("</div>", i)]


def test_13_chto_pisat_tolko_pravila(kl, okruzhenie):
    """Образец ответа не дублируется: в «Что писать» - только правила (без «нам жаль»).
    В «Что писать» - тема, акцент разбора и правила пути отзыва; образца ответа нет нигде на экране."""
    from kabinet import marshruty_kartochka as mk
    baza = okruzhenie["baza"]
    ploh = dobavit_zadachu(baza, tekst="ПЛОХОЙ", obrazec="Нам очень жаль ОБРАЗЕЦ", otvet="Черновик ЧЕРН",
                           temy_nazvaniya='["Долго ждал в клинике"]')
    hor = dobavit_zadachu(baza, tekst="ХОРОШИЙ", put="хороший", zvezd=5, obrazec="Спасибо ОБРАЗЕЦ ХОР",
                          syroe='{"razbor": {"akcent": "Похвала АКЦЕНТ", "detal": ""}}')
    opas = dobavit_zadachu(baza, tekst="ОПАСНЫЙ", komu="upravlyayushchij", opasnyj='["ugroza"]', obrazec="ОБРАЗЕЦ ОП")
    for vojti_kak in (adm, upr):
        vojti_kak(kl)
        t = kl.get(f"/otzyv/{ploh}").text
        b = _chto_pisat(t)
        assert "ОБРАЗЕЦ" not in t and "Образца ответа нет" not in t                     # образца нет нигде
        assert "<li>Тема: Долго ждал в клинике</li>" in b
        assert all(f"<li>{p}</li>" in b for p in mk.PRAVILA_PLOHOJ)
        assert "Черновик ЧЕРН" in t and "<h4>Чего не писать</h4>" in t           # черновик и «Чего не писать» на месте
        b = _chto_pisat(kl.get(f"/otzyv/{hor}").text)
        assert "<li>Похвала АКЦЕНТ</li>" in b and all(f"<li>{p}</li>" in b for p in mk.PRAVILA_HOROSHIJ)
        assert "ОБРАЗЕЦ" not in kl.get(f"/otzyv/{hor}").text
    b = _chto_pisat(kl.get(f"/otzyv/{opas}").text)                                    # опасный - у управляющего
    assert all(f"<li>{p}</li>" in b for p in mk.PRAVILA_OPASNYJ) and mk.PRAVILA_PLOHOJ[0] not in b
    for pravila in (mk.PRAVILA_PLOHOJ, mk.PRAVILA_HOROSHIJ, mk.PRAVILA_OPASNYJ):
        assert 3 <= len(pravila) <= 5
