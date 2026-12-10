"""Правило цвета: опасное, срочное и отрицательное - красный; среднее - серый;
зелёный - для положительных отзывов, когда хвалят; синий - только «Пациент вышел на связь». Метки сроков: обычный -
серым, просроченный - красным."""
from __future__ import annotations

import re
from pathlib import Path

from kabinet import kopiya, metki

KOREN = Path(__file__).resolve().parent.parent / "kabinet"


def test_01_cveta_metok():
    cvet = {t: c for _, t, c in metki.METKI}
    assert cvet["Грубость"] == cvet["Жалоба на лечение"] == cvet["Просят руководство"] == "krasnyj"
    assert cvet["Предложение"] == "seryj"
    assert set(cvet.values()) <= {"krasnyj", "seryj"}
    assert kopiya.s_metkoj_zhdet({"metki": []})["metki"][0]["klass"] == "s1-ser"       # «Ждёт проверки»


def test_02_net_oranzhevyh_i_sinih_v_shablonah_i_kode():
    for f in list(KOREN.glob("*.py")) + list((KOREN / "templates").glob("*.html")):
        t = f.read_text(encoding="utf-8")
        t = t.replace('"oranzhevyj": "s1-med", "sinij": "s1-sin", ', "")         # словарь классов (metki.KLASS) остаётся
        # синий - ещё «Автор повысил оценку» («Делаем синим»), единственный синий бейдж
        assert not re.search(r'bejdzh\([^)]*"(oranzhevyj|sinij)"\)|KLASS\["(oranzhevyj|sinij)"\]|s1-med|s1-sin', t), f.name


def test_03_css_preduprezhdeniya_sroki_grafik():
    css = (KOREN / "static" / "stil.css").read_text(encoding="utf-8")
    upr = (KOREN / "static" / "upravlyayushchij.css").read_text(encoding="utf-8")
    assert ".metka-srok { background: #e1e7ea;" in css and ".metka-ne-razobran { background: #e1e7ea;" in css
    assert ".metka-srochno, .metka-prosrocheno { background: #d92c2c;" in css
    assert "#fdf3df" not in css + upr and "#f2b31e" not in css.replace(".s1-med { background: #f2b31e;", "")
    # «Отвечено» на графике - серая
    assert ".kv-o { background: #c3ccd2; }" in upr and "svg .chast-o { fill: #c3ccd2; }" in upr
    karta = (KOREN / "templates" / "kartochka.html").read_text(encoding="utf-8")
    for klass in ("net-na-ploshchadke", "otzyv-udalen"):
        assert f'class="preduprezhdenie krasnoe {klass}"' in karta
    # «Автор написал снова» без смены оценки - серая;
    # строки «Автор написал снова (дата)» - серой меткой в шапке
    from kabinet.marshruty_kartochka import metka_snova
    assert "metka-snova" in karta
    for k in ({"izmenenie": None, "otvet_ploshchadki": {"pisal_snova": "05.12.2026"}},
              {"izmenenie": None, "otvet_ploshchadki": None, "avtor_dopisal": "05.12.2026"}):
        assert metka_snova(k)["klass"] == "s1-ser"
    # синий - только часть «Пациент вышел на связь»
    assert upr.count("#3a66c9") == 1 and ".spisok-upr.chast.sinyaya" in upr
