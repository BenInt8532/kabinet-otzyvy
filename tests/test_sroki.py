"""Сроки по правилам модуля: Asia/Almaty, конец дня 23:59."""
from __future__ import annotations

from datetime import date, datetime

from kabinet import obshchee, sroki

D = "2026-11-26"   # дата отзыва в примерах


def vremya(god, mes, den, ch=23, mi=59, se=59):
    return datetime(god, mes, den, ch, mi, se, tzinfo=obshchee.TZ)


def test_obychnyj_srok_konec_sleduyushchego_dnya():
    assert sroki.vychislit_sroki(D, "до конца следующего дня", "administrator", True, False, False) == (vremya(2026, 11, 27), None)


def test_razbor_korotkij_i_polnyj():
    srok, polnyj = sroki.vychislit_sroki(D, "до конца следующего дня + полный за 3 дня", "administrator", True, False, False)
    assert srok == vremya(2026, 11, 27)
    assert polnyj == vremya(2026, 12, 3)        # пометка второго этапа - неделя от даты отзыва


def test_horoshij_24_chasa_eto_obychnyj_srok():
    assert sroki.vychislit_sroki(D, "24 ч", "administrator", True, False, False) == (vremya(2026, 11, 27), None)


def test_pomoshch_seychas_v_tot_zhe_den():
    assert sroki.vychislit_sroki(D, "СРОЧНО, в тот же день", "administrator", True, False, False) == (vremya(2026, 11, 26), None)
    assert sroki.vychislit_sroki(D, "до конца следующего дня", "administrator", True, True, False) == (vremya(2026, 11, 26), None)


def test_bez_srokov():
    assert sroki.vychislit_sroki(D, "—", "administrator", True, False, False) == (None, None)
    assert sroki.vychislit_sroki(D, "", "administrator", True, False, False) == (None, None)
    assert sroki.vychislit_sroki(D, "до конца следующего дня", "administrator", True, False, True) == (None, None)     # не про нас
    assert sroki.vychislit_sroki(D, "без срока — напоминание", "upravlyayushchij", True, False, False) == (None, None)
    assert sroki.vychislit_sroki(D, "до конца следующего дня", "upravlyayushchij", True, False, False) == (None, None)
    assert sroki.vychislit_sroki(D, "до конца следующего дня", "administrator", False, False, False) == (None, None)   # старый


def test_vse_sroki_po_almaty():
    srok, polnyj = sroki.vychislit_sroki(D, "до конца следующего дня + полный за 3 дня", "administrator", True, False, False)
    assert srok.tzinfo is obshchee.TZ and polnyj.tzinfo is obshchee.TZ
    assert srok.utcoffset().total_seconds() == 5 * 3600   # Алматы, UTC+5 с 2024 года


def test_pereschet_cherez_granicu_mesyaca():
    srok, polnyj = sroki.vychislit_sroki("2026-11-29", "до конца следующего дня + полный за 3 дня", "administrator", True, False, False)
    assert srok == vremya(2026, 11, 30) and polnyj == vremya(2026, 12, 6)


def test_minus_mesyacy():
    assert sroki.minus_mesyacy(date(2026, 12, 1), 12) == date(2025, 12, 1)
    assert sroki.minus_mesyacy(date(2026, 5, 31), 3) == date(2026, 2, 28)
    assert sroki.minus_mesyacy(date(2026, 1, 15), 3) == date(2025, 10, 15)


def test_nuzhen_polnyj_i_konec_dnya():
    assert sroki.nuzhen_polnyj("до конца следующего дня + полный за 3 дня")
    assert not sroki.nuzhen_polnyj("до конца следующего дня")
    assert not sroki.nuzhen_polnyj(None)
    assert sroki.konec_dnya(date(2026, 11, 26)) == vremya(2026, 11, 26)
