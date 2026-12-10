"""«Новый» — после подключения клиники И не старше 7 дней на момент загрузки; иначе старый (без срока)."""
from kabinet.importer import _novyj


def test_svezhij_posle_podklyucheniya_novyj():
    assert _novyj("2026-12-05", "2026-12-01", "2026-12-06T06:00:00") == 1


def test_do_podklyucheniya_staryj():
    assert _novyj("2026-11-30", "2026-12-01", "2026-12-01T06:00:00") == 0


def test_starshe_nedeli_posle_podklyucheniya_staryj():
    # сбор не работал две недели: отзыв после подключения, но к загрузке ему 14 дней — старый, не «просрочено»
    assert _novyj("2026-12-02", "2026-12-01", "2026-12-16T06:00:00") == 0


def test_rovno_7_dnej_eshche_novyj():
    assert _novyj("2026-12-09", "2026-12-01", "2026-12-16T13:00:00") == 1


def test_resheniye_ne_menyaetsya_so_vremenem():
    # считается от даты загрузки (sozdano), а не от «сегодня»: через месяц новый не превращается в старый
    assert _novyj("2026-12-05", "2026-12-01", "2026-12-06") == 1


def test_bez_daty_staryj():
    assert _novyj("", "2026-12-01", "2026-12-06") == 0
