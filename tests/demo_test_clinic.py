"""Помощник тестов демо Test Clinic: файлы разбора Test Clinic (набор demo/nabor-test-clinic.json) во временной
папке - вместо исходных файлов разбора (в репозиторий не входят), на которых раньше шли тесты «на настоящих данных»."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from scripts import sobrat_demo_test_clinic as sborka

KOD = sborka.KOD


def konfig_test_clinic(papka: Path, segodnya: date) -> Path:
    """Пишет файлы разбора Test Clinic с датами от segodnya в papka и конфиг клиник для импорта; возвращает путь конфига.
    Дата подключения - как у сборки демо-базы (за 28 дней до segodnya)."""
    nabor = json.loads(sborka.NABOR.read_text(encoding="utf-8"))
    f = sborka.napisat_fajly(nabor, segodnya, papka)
    konfig = sborka.konfig_kliniki(papka, f["fajl_2gis"])
    k = json.loads(konfig.read_text(encoding="utf-8"))
    k[0]["podklyuchena"] = f["podklyuchena"].isoformat()
    konfig.write_text(json.dumps(k, ensure_ascii=False), encoding="utf-8")
    return konfig
