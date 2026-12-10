"""Строки для сведения у управляющего видны при свёрнутой «Ответить», «ответил» - за неделю,
«Требует вашего внимания» раскрыт и при одних строках для сведения; тексты о пределе «Старых» у администратора."""
from __future__ import annotations

import json
import re
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from ekran_upr import razdel, svedeniya
from kabinet import marshruty_spisok, nastrojki, obshchee, ochered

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


def baza():
    return nastrojki.poluchit().baza


def upr(kl):
    assert vojti(kl, 1, "управляющий", PAROL_UPRAV).status_code == 303
    return kl.get("/upravlyayushchij").text


def admin(kl):
    assert vojti(kl, 1, "администратор", PAROL_ADMIN).status_code == 303


# ---------- строки для сведения - вне свёрнутой «Ответить» ----------

def test_svedeniya_vne_svernutoj_otvetit(kl):
    dobavit_zadachu(baza(), komu="upravlyayushchij", opasnyj='["vred"]', kopiya_upr='["opasnyj"]', data="2026-12-09")
    srochnyj = dobavit_zadachu(baza(), pomoshch_seychas=1, srok="2026-12-10T23:59:59+05:00", data="2026-12-10")
    t = upr(kl)
    chast = razdel(t, "otvetit")
    i = chast.index('class="svedeniya-pod"')
    do = chast[:i]
    # перед строками для сведения все details части «Ответить» закрыты: строки не внутри свёрнутой «Ответить»
    assert do.count("<details") == do.count("</details>") >= 1
    assert "<details open" not in do[do.index('id="spisok-otvetit"'):]
    assert 'id="svedeniya-srochnye-u-admina"' in chast[i:] and f'href="/otzyv/{srochnyj}"' in chast[i:]


def test_svedeniya_net_bloka_pri_nule(kl):
    dobavit_zadachu(baza(), komu="upravlyayushchij", opasnyj='["vred"]', kopiya_upr='["opasnyj"]', data="2026-12-09")
    t = upr(kl)
    assert "svedeniya-pod" not in t


# ---------- «ответил» - за 7 дней ----------

def test_otvetil_tolko_za_nedelyu(kl):
    dobavit_zadachu(baza(), pomoshch_seychas=1, srok="2026-12-10T23:59:59+05:00", data="2026-12-10")
    dobavit_zadachu(baza(), pomoshch_seychas=1, data="2026-12-01", status="otvechena", zakryl="администратор",
                    zakryto="2026-12-04T10:00:00+05:00", opublikovano_kogda="2026-12-04T10:00:00+05:00")   # 6 дней назад
    davnij = dobavit_zadachu(baza(), pomoshch_seychas=1, data="2026-12-01", status="otvechena", zakryl="администратор",
                             zakryto="2026-12-02T10:00:00+05:00", opublikovano_kogda="2026-12-02T10:00:00+05:00")   # 8 дней
    t = upr(kl)
    sv = svedeniya(t, "srochnye-u-admina")
    # число и список - только без ответа; отвеченные (и за неделю, и раньше) в строку не входят
    assert ">Нужна срочная помощь у администратора: 1</summary>" in sv
    assert f'href="/otzyv/{davnij}"' not in sv


# ---------- «Требует вашего внимания» раскрыт и при одних строках для сведения ----------

def _otkryt_vnimanie(t: str) -> bool:
    i = t.index('id="spisok-vnimanie"')
    return t[t.index("<details", i):].startswith("<details open")


def test_vnimanie_raskryt_pri_odnih_svedeniyah(kl):
    dobavit_zadachu(baza(), pomoshch_seychas=1, srok="2026-12-10T23:59:59+05:00", data="2026-12-10")
    t = upr(kl)
    assert svedeniya(t, "srochnye-u-admina") and _otkryt_vnimanie(t)


def test_vnimanie_svernut_kogda_pusto(kl):
    t = upr(kl)
    assert not _otkryt_vnimanie(t)


# ---------- «Старые» у администратора: тексты о пределе ----------

def _starye(n, **pol):
    return [dobavit_zadachu(baza(), staryj=1, novyj=0, zvezd=2, data=f"2026-11-{1 + i:02d}",
                            tekst=f"СТАРЫЙ{i:02d} отзыв", **pol) for i in range(n)]


def test_predel_otkrytyh_tekst_na_stranice(kl):
    _starye(15, vydano_den="2026-12-09")       # 15 взятых висят открытыми, сегодня ничего не выдано
    _starye(3)
    admin(kl)
    html = kl.get("/spisok").text
    assert re.search(r"<button[^>]*disabled[^>]*>Взять ещё", html)
    assert '<span class="podpis-mut predel-staryh">Сначала ответьте на взятые 15</span>' in html
    assert "это предел" not in html and "Сначала ответьте на взятые (15)" not in html
    r = kl.post("/spisok/vzyat-eshche")
    assert r.headers["location"] == "/spisok?vzyato=0"
    html = kl.get(r.headers["location"]).text
    assert html.count("Сначала ответьте на взятые 15") == 1     # одна строка: сообщение наверху, под кнопкой не повторяется


def test_oba_predela_tekst_dnevnoj(kl):
    _starye(20)
    admin(kl)
    kl.get("/spisok")
    for _ in range(2):
        kl.post("/spisok/vzyat-eshche")           # за день взято 15, все открыты - упёрлись в оба предела
    html = kl.get("/spisok").text
    assert '<span class="podpis-mut predel-staryh">Сегодня уже взяли 15</span>' in html
    assert "Сначала ответьте" not in html and "Ещё — завтра" not in html


def test_chisla_iz_konstant(monkeypatch):
    monkeypatch.setattr(ochered, "MAKS_V_DEN", 7)
    monkeypatch.setattr(ochered, "POTOLOK_OTKRYTYH", 9)
    assert marshruty_spisok._tekst_upora("den") == "Сегодня уже взяли 7"
    assert marshruty_spisok._tekst_upora("potolok") == "Сначала ответьте на взятые 9"
    assert marshruty_spisok._tekst_upora("") == ""
