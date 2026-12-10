"""«Просрочено» администратора - одно правило (ochered.prosrochena) для раздела «Просрочено» его главной, плитки
«Просрочено сейчас», страницы-списка этой плитки и «Просрочено администратором» управляющего: просроченный отзыв всегда в
разделе «Просрочено» (в том числе «Нужна срочная помощь» и «Ждёт полного ответа»), в одном разделе, число плитки = разделу."""
from __future__ import annotations

import json
import re
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from ekran_upr import razdel, schet, stroki_ids
from kabinet import metki, obshchee, ochered

SEJCHAS = datetime(2026, 12, 1, 12, 0, tzinfo=obshchee.TZ)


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


def _nabor(baza) -> dict:
    proshel, ne_proshel = "2026-11-30T23:59:59+05:00", "2026-12-05T23:59:59+05:00"
    return {
        "srochnyj": dobavit_zadachu(baza, tekst="СРОЧНЫЙ ПРОСРОЧЕН", pomoshch_seychas=1, srok=proshel),
        "srochnyj_v_srok": dobavit_zadachu(baza, tekst="СРОЧНЫЙ В СРОК", pomoshch_seychas=1, srok="2026-12-01T23:59:59+05:00"),
        "korotkij": dobavit_zadachu(baza, tekst="ЖДЁТ ПОЛНОГО ПРОСРОЧЕН", status="korotkij_opublikovan", srok=proshel,
                                    korotkij_opublikovan_kogda="2026-11-25T10:00:00+05:00", srok_polnyj=proshel),
        "korotkij_v_srok": dobavit_zadachu(baza, tekst="ЖДЁТ ПОЛНОГО В СРОК", status="korotkij_opublikovan", srok=proshel,
                                           korotkij_opublikovan_kogda="2026-11-30T10:00:00+05:00", srok_polnyj=ne_proshel),
        "obychnyj": dobavit_zadachu(baza, tekst="ОБЫЧНЫЙ ПРОСРОЧЕН", srok=proshel),
        "ot_upr": dobavit_zadachu(baza, tekst="ОТ УПР ПРОСРОЧЕН", peredal="управляющий", srok=proshel, srok_upr=proshel,
                                  peredano_kogda="2026-11-29T10:00:00+05:00"),
        # старому срок даёт только управляющий: без srok_upr - не просрочен, даже если в srok что-то есть
        "staryj_ot_upr": dobavit_zadachu(baza, tekst="СТАРЫЙ ОТ УПР ПРОСРОЧЕН", staryj=1, novyj=0, data="2026-10-01",
                                         peredal="управляющий", srok=proshel, srok_upr=proshel,
                                         peredano_kogda="2026-11-29T11:00:00+05:00"),
        "staryj_bez_sroka_upr": dobavit_zadachu(baza, tekst="СТАРЫЙ БЕЗ СРОКА", staryj=1, novyj=0, data="2026-10-02",
                                                peredal="управляющий", srok=proshel,
                                                peredano_kogda="2026-11-29T12:00:00+05:00"),
        # отзыв старше 12 месяцев с прошедшим сроком: раздел видел его и раньше, плитка - нет
        "davnij": dobavit_zadachu(baza, tekst="ДАВНИЙ ПРОСРОЧЕН", data="2025-06-01", srok=proshel),
        "novyj": dobavit_zadachu(baza, tekst="НОВЫЙ В СРОК", srok=ne_proshel),
    }


PROSROCHENY = ("srochnyj", "korotkij", "obychnyj", "ot_upr", "staryj_ot_upr", "davnij")


def _plitka(t: str) -> int:
    m = re.search(r'Просрочено сейчас</div>\s*<div class="plitka-chislo">(?:<a [^>]*>|<span [^>]*>)(\d+)<', t)
    assert m, "нет плитки «Просрочено сейчас»"
    return int(m.group(1))


def test_prosrochennyj_srochnyj_v_prosrocheno_chislo_plitki_ravno_razdelu(kl, okruzhenie):
    n = _nabor(okruzhenie["baza"])
    assert vojti(kl, 1, "администратор", PAROL_ADMIN).status_code == 303
    t = kl.get("/spisok").text
    prosr = stroki_ids(t, "prosrocheno")
    assert sorted(prosr) == sorted(n[k] for k in PROSROCHENY)
    assert schet(t, "prosrocheno") == len(PROSROCHENY) == _plitka(t)
    # каждый отзыв - в одном разделе главной
    vse = re.findall(r'<a class="stroka stroka-upr(?: prosrochen)?" href="/otzyv/(\d+)"', t)
    assert len(vse) == len(set(vse))
    assert stroki_ids(t, "pomoshch") == [n["srochnyj_v_srok"]]
    assert stroki_ids(t, "idet-razbor") == [n["korotkij_v_srok"]]
    assert n["ot_upr"] not in stroki_ids(t, "ot-upravlyayushchego")
    assert n["staryj_bez_sroka_upr"] in stroki_ids(t, "ot-upravlyayushchego")
    # у просроченной срочной в строке остаётся «Нужна срочная помощь» (рядом с «Просрочено с …»)
    p = razdel(t, "prosrocheno")
    stroka = p[p.index(f'href="/otzyv/{n["srochnyj"]}"'):].split("</a>")[0]
    assert metki.TEKST_POMOSHCH in stroka and "Просрочено с" in stroka
    obychnaya = p[p.index(f'href="/otzyv/{n["obychnyj"]}"'):].split("</a>")[0]
    assert metki.TEKST_POMOSHCH not in obychnaya
    # страница за числом плитки - тот же список
    s = kl.get("/spisok/otzyvy", params={"vid": "prosrocheno"}).text
    assert sorted(int(i) for i in re.findall(r'href="/otzyv/(\d+)"', s)) == sorted(prosr)


def test_upravlyayushchij_to_zhe_chislo_i_spisok(kl, okruzhenie):
    n = _nabor(okruzhenie["baza"])
    assert vojti(kl, 1, "управляющий", PAROL_UPRAV).status_code == 303
    t = kl.get("/upravlyayushchij").text
    ozhid = sorted(n[k] for k in PROSROCHENY)
    assert sorted(stroki_ids(t, "prosrocheno-admin")) == ozhid and schet(t, "prosrocheno-admin") == len(ozhid)
    assert f"Просрочено сейчас: " in t
    m = re.search(r"Просрочено сейчас: (?:<a [^>]*>)?(\d+)", t)
    assert m and int(m.group(1)) == len(ozhid)


def test_odno_pravilo_ochered_prosrochena():
    z = {"komu": "administrator", "status": "otkryta", "staryj": 0, "srok": "2026-11-30T23:59:59+05:00"}
    assert ochered.prosrochena(z, SEJCHAS)
    assert ochered.prosrochena({**z, "pomoshch_seychas": 1}, SEJCHAS)
    assert not ochered.prosrochena({**z, "status": "peredana"}, SEJCHAS)
    assert not ochered.prosrochena({**z, "komu": "upravlyayushchij"}, SEJCHAS)
    assert not ochered.prosrochena({**z, "staryj": 1}, SEJCHAS)
    assert ochered.prosrochena({**z, "staryj": 1, "srok_upr": z["srok"]}, SEJCHAS)
    korotkij = {**z, "status": "korotkij_opublikovan", "srok_polnyj": "2026-12-05T23:59:59+05:00"}
    assert not ochered.prosrochena(korotkij, SEJCHAS)            # действующий срок - полного ответа
    assert ochered.prosrochena({**korotkij, "srok_polnyj": "2026-11-30T23:59:59+05:00"}, SEJCHAS)
