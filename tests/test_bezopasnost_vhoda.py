"""Безопасность входа: ограничение попыток входа; секрет сессии
не попадает в лог выкладки; фрагмент nginx limit_req подготовлен (не запускается)."""
from __future__ import annotations

import sys
import threading
from datetime import datetime, timedelta

import pytest

from conftest import PAROL_ADMIN, PAROL_UPRAV, vojti
from kabinet import marshruty_vhod as mv
from kabinet import nastrojki, obshchee

KLINIKA_A, KLINIKA_B = 1, 2


def neverno(klient, klinika=KLINIKA_A):
    return vojti(klient, klinika, "администратор", "neverno-neverno")


# ---------- S-2 ----------

def test_s2_obshchij_predel_po_adresu_nezavisimo_ot_kliniki(klient):
    """5 неудач на разные клиники (и несуществующие) с одного адреса - и вход закрыт для всех клиник."""
    for klinika in (KLINIKA_A, KLINIKA_B, 77, 78, 79):
        assert neverno(klient, klinika).status_code == 401
    for klinika in (KLINIKA_A, KLINIKA_B, 80):
        assert vojti(klient, klinika, "администратор", PAROL_ADMIN).status_code == 429


def test_s2_pachka_odnovremennyh_ne_obhodit_predel(okruzhenie, monkeypatch):
    """40 одновременных попыток с одного адреса: проверка лимита и запись - под одним замком, пройдёт ровно MAKS_NEUDACH."""
    seychas = datetime(2026, 12, 2, 12, 0, tzinfo=obshchee.TZ)
    klyuch = (str(nastrojki.poluchit().baza), "203.0.113.7")
    start = threading.Barrier(40)
    rezultaty: list[bool] = []
    zamok = threading.Lock()

    def popytka():
        start.wait()
        ok = mv._zanyat_popytku(klyuch, seychas)
        with zamok:
            rezultaty.append(ok)

    potoki = [threading.Thread(target=popytka) for _ in range(40)]
    for p in potoki:
        p.start()
    for p in potoki:
        p.join()
    assert rezultaty.count(True) == mv.MAKS_NEUDACH and len(rezultaty) == 40
    mv._ochistit_neudachi(klyuch)


def test_s2_ipv6_po_seti_64():
    assert mv.adres_dlya_scheta("2001:db8:1:2:aaaa::1") == mv.adres_dlya_scheta("2001:db8:1:2:bbbb::2") == "2001:db8:1:2::/64"
    assert mv.adres_dlya_scheta("2001:db8:1:3::1") != mv.adres_dlya_scheta("2001:db8:1:2::1")
    assert mv.adres_dlya_scheta("203.0.113.7") == "203.0.113.7"
    assert mv.adres_dlya_scheta("::ffff:203.0.113.7") == "203.0.113.7"
    assert mv.adres_dlya_scheta(None) == "?" and mv.adres_dlya_scheta("testclient") == "testclient"


def test_s2_uspeshnyj_vhod_snimaet_schet(klient):
    for _ in range(4):
        assert neverno(klient).status_code == 401
    assert vojti(klient, KLINIKA_B, "администратор", PAROL_ADMIN).status_code == 303
    klient.post("/vyhod")
    for _ in range(4):
        assert neverno(klient).status_code == 401
    assert vojti(klient, KLINIKA_A, "администратор", PAROL_ADMIN).status_code == 303


# ---------- S-3 ----------

def test_s3_nesushchestvuyushchie_kliniki_ne_zasoryayut_schetchik(klient):
    baza = str(nastrojki.poluchit().baza)
    for klinika in range(1000, 1010):
        neverno(klient, klinika)
    svoi = [k for k in mv._neudachi if k[0] == baza]
    assert len(svoi) == 1 and len(svoi[0]) == 2                                  # один ключ - адрес, без клиники


def test_s3_razmer_ogranichen(monkeypatch):
    monkeypatch.setattr(mv, "_neudachi", {})
    monkeypatch.setattr(mv, "MAKS_KLYUCHEJ", 50)
    seychas = datetime(2026, 12, 2, 12, 0, tzinfo=obshchee.TZ)
    for i in range(200):
        assert mv._zanyat_popytku(("baza", f"10.0.{i // 250}.{i % 250}"), seychas + timedelta(seconds=i))
        assert len(mv._neudachi) <= 50
    assert ("baza", "10.0.0.199") in mv._neudachi and ("baza", "10.0.0.0") not in mv._neudachi   # вытеснены давние


def test_s3_ustarevshie_vybrasyvayutsya_ne_na_kazhdom_zaprose(monkeypatch):
    monkeypatch.setattr(mv, "_neudachi", {})
    monkeypatch.setattr(mv, "_poslednyaya_chistka", None)
    t0 = datetime(2026, 12, 2, 12, 0, tzinfo=obshchee.TZ)
    mv._zanyat_popytku(("baza", "a"), t0)                                         # первая чистка - в t0
    mv._zanyat_popytku(("baza", "b"), t0 + timedelta(minutes=16))                # прошло больше минуты - чистка: «a» устарел
    assert ("baza", "a") not in mv._neudachi
    mv._neudachi[("baza", "staryj")] = [(t0 - timedelta(hours=1), "administrator")]   # устаревший ключ
    mv._zanyat_popytku(("baza", "c"), t0 + timedelta(minutes=16, seconds=10))   # 10 секунд после чистки - словарь не обходится
    assert ("baza", "staryj") in mv._neudachi
    mv._zanyat_popytku(("baza", "d"), t0 + timedelta(minutes=31))
    assert ("baza", "staryj") not in mv._neudachi and ("baza", "b") not in mv._neudachi
    assert ("baza", "c") in mv._neudachi                                          # «c» ещё свежий


# ---------- S-5 и nginx ----------

@pytest.fixture
def skripty(monkeypatch):
    if not (nastrojki.KOREN / "scripts" / "server_obshchee.py").is_file():
        pytest.skip("скрипты выкладки на сервер (scripts/server_*.py) в репозиторий не входят")
    papka = str(nastrojki.KOREN / "scripts")
    monkeypatch.syspath_prepend(papka)
    for imya in ("server_obshchee",):
        sys.modules.pop(imya, None)
    import server_obshchee
    return server_obshchee


def test_s5_maska_pryachet_sekret_i_paroli(skripty, tmp_path):
    s = object.__new__(skripty.Server)
    s.p = "parol-servera"
    s.log = tmp_path / "log.txt"
    s.sekrety = []
    s.dobavit_sekret("sekret-sessii-1234567890abcdef")
    s.dobavit_sekret("")                                                          # пустое не маскирует всё подряд
    tekst = "KABINET_SEKRET=sekret-sessii-1234567890abcdef; pass parol-servera; KABINET_PAROL_ADMIN='Admin-Parol-1'"
    s.zapis(tekst)
    vyvod = s.log.read_text(encoding="utf-8")
    assert "sekret-sessii" not in vyvod and "parol-servera" not in vyvod and "Admin-Parol-1" not in vyvod
    assert "KABINET_SEKRET=***" in vyvod and "KABINET_PAROL_ADMIN=***" in vyvod


def test_s5_vykladka_chitaet_sekret_bez_loga(skripty):
    kod = (nastrojki.KOREN / "scripts" / "server_vykladka.py").read_text(encoding="utf-8")
    assert "grep -s '^KABINET_SEKRET=' " not in kod                    # вывод команды с секретом больше не пишется в лог
    assert "prochitat_sekret_s_servera" in kod and "s.dobavit_sekret(" in kod
    import server_vykladka as sv
    env = "# создано\nKABINET_PAROL_ADMIN='a'\nKABINET_SEKRET='abc123def456'\nKABINET_HTTPS='1'\n"
    assert sv.sekret_iz_env_teksta(env) == "abc123def456"
    assert sv.sekret_iz_env_teksta('KABINET_SEKRET="q1w2e3r4"') == "q1w2e3r4" and sv.sekret_iz_env_teksta("") == ""


def test_nginx_limit_req_podgotovlen():
    if not (nastrojki.KOREN / "scripts" / "nginx-limit-vhod.conf").is_file():
        pytest.skip("настройки сервера (scripts/nginx-limit-vhod.conf, server_*.py) в репозиторий не входят")
    fragment = (nastrojki.KOREN / "scripts" / "nginx-limit-vhod.conf").read_text(encoding="utf-8")
    assert "limit_req_zone $binary_remote_addr zone=vhod:10m rate=10r/m;" in fragment
    assert "location = /vhod" in fragment and "limit_req zone=vhod burst=5 nodelay;" in fragment
    podgotovka = (nastrojki.KOREN / "scripts" / "server_podgotovka.py").read_text(encoding="utf-8")
    assert '"nginx_limit": shag_nginx_limit' in podgotovka


def test_nginx_limit_include_tolko_v_https(skripty):
    import server_podgotovka as sp
    zona, location = sp.chasti_limita((nastrojki.KOREN / "scripts" / "nginx-limit-vhod.conf").read_text(encoding="utf-8"))
    assert zona.splitlines() == ["limit_req_zone $binary_remote_addr zone=vhod:10m rate=10r/m;", "limit_req_status 429;"]
    assert location.startswith("location = /vhod {") and "limit_req zone=vhod" in location
    # конфиг, как его оставляет certbot --redirect: server на 443 и server на 80 с перенаправлением
    konfig = ("server {\n    server_name otzyvy.example.test;\n    location / {\n        proxy_pass http://127.0.0.1:8000;\n    }\n"
              "    listen 443 ssl; # managed by Certbot\n}\n"
              "server {\n    if ($host = otzyvy.example.test) {\n        return 301 https://$host$request_uri;\n    }\n"
              "    listen 80;\n    server_name otzyvy.example.test;\n    return 404;\n}\n")
    novyj = sp.s_include(konfig)
    assert novyj.count(sp.LIMIT_SNIPPET) == 1
    https_blok = novyj[:novyj.index("listen 443")]
    assert sp.LIMIT_SNIPPET in https_blok                                         # только в server на 443
    assert sp.s_include(novyj) == novyj                                           # повторно не добавляется


# ---------- вторая проверка кода ----------

def test_m5_vhod_odnoj_roli_ne_obnulyaet_perebor_drugoj(klient):
    """4 неверных пароля управляющего -> верный вход администратора -> ещё 2 неверных управляющего: шестая попытка - 429."""
    for _ in range(4):
        assert vojti(klient, KLINIKA_A, "управляющий", "neverno-neverno").status_code == 401
    assert vojti(klient, KLINIKA_A, "администратор", PAROL_ADMIN).status_code == 303
    klient.post("/vyhod")
    assert vojti(klient, KLINIKA_A, "управляющий", "neverno-neverno").status_code == 401
    assert vojti(klient, KLINIKA_A, "управляющий", "neverno-neverno").status_code == 429
    assert vojti(klient, KLINIKA_A, "управляющий", PAROL_UPRAV).status_code == 429     # и верный пароль не проверяется


def test_m5_zablokirovannyj_ne_vytesnyaetsya(monkeypatch):
    """Заполнение счётчика чужими адресами не снимает блокировку: заблокированный ключ не вытесняется."""
    monkeypatch.setattr(mv, "_neudachi", {})
    monkeypatch.setattr(mv, "MAKS_KLYUCHEJ", 20)
    seychas = datetime(2026, 12, 2, 12, 0, tzinfo=obshchee.TZ)
    for _ in range(mv.MAKS_NEUDACH):
        mv._zanyat_popytku(("baza", "napadayushchij"), seychas)
    for i in range(100):
        mv._zanyat_popytku(("baza", f"10.1.0.{i}"), seychas + timedelta(seconds=i + 1))
    assert not mv._zanyat_popytku(("baza", "napadayushchij"), seychas + timedelta(minutes=2))
