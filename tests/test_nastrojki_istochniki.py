"""Источники настроек: кабинет читает только файл .env своего проекта, затем переменные окружения. Файл итогового
проекта не читается. Настоящий .env в тесте не читается: путь подменяется временным файлом с фейковыми значениями."""
from __future__ import annotations

import inspect

from kabinet import nastrojki


def _podmenit(monkeypatch, tmp_path, tekst: str):
    fajl = tmp_path / "nastrojki-proba.txt"
    fajl.write_text(tekst, encoding="utf-8")
    monkeypatch.setattr(nastrojki, "FAJL_PROEKTA", fajl)
    monkeypatch.delenv("KABINET_BEZ_ENV_FAJLOV", raising=False)
    for k in ("KABINET_PAROL_ADMIN", "KABINET_PAROL_UPRAV", "KABINET_SEKRET"):
        monkeypatch.delenv(k, raising=False)


def test_fajl_proekta_vazhnee_okruzheniya(monkeypatch, tmp_path):
    _podmenit(monkeypatch, tmp_path, "KABINET_PAROL_ADMIN=Iz-fajla-proekta-1\nDRUGOJ_KLYUCH=ne-beretsya\n")
    monkeypatch.setenv("KABINET_PAROL_ADMIN", "Iz-okruzheniya-1")
    monkeypatch.setenv("KABINET_PAROL_UPRAV", "Iz-okruzheniya-2")
    z = nastrojki._znacheniya()
    assert z["KABINET_PAROL_ADMIN"] == "Iz-fajla-proekta-1"        # ключ есть в файле - файл важнее
    assert z["KABINET_PAROL_UPRAV"] == "Iz-okruzheniya-2"          # ключа нет в файле - из окружения
    assert "DRUGOJ_KLYUCH" not in z                                # из файла - только KABINET_*


def test_pustoe_znachenie_v_fajle_ne_zatiraet_okruzhenie(monkeypatch, tmp_path):
    _podmenit(monkeypatch, tmp_path, "KABINET_PAROL_ADMIN=\n")
    monkeypatch.setenv("KABINET_PAROL_ADMIN", "Iz-okruzheniya-1")
    assert nastrojki._znacheniya()["KABINET_PAROL_ADMIN"] == "Iz-okruzheniya-1"


def test_bez_env_fajlov(monkeypatch, tmp_path):
    _podmenit(monkeypatch, tmp_path, "KABINET_PAROL_ADMIN=Iz-fajla-proekta-1\n")
    monkeypatch.setenv("KABINET_BEZ_ENV_FAJLOV", "1")
    assert "KABINET_PAROL_ADMIN" not in nastrojki._znacheniya()


def test_fajl_itogovogo_proekta_ne_chitaetsya():
    assert not hasattr(nastrojki, "FAJL_ITOGOVOGO_PROEKTA")
    assert "Итоговый проект" not in inspect.getsource(nastrojki)
