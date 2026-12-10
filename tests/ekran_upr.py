"""Помощники тестов экрана управляющего: разбор разметки свёрнутых списков.

razdel(t, kod) - текст секции списка «spisok-<kod>» до ближайшего «</section>» (вложенных section в списках нет);
schet(t, kod) - число в заголовке списка; stroki_ids(t, kod) - id отзывов строк списка по порядку; metki_stroki(t,
otzyv_id) - пары (текст бейджа, класс цвета) строки этого отзыва.
"""
from __future__ import annotations

import re


# блок «На разбор» - часть «Разобрать» блока «Требует вашего внимания»;
# части - вложенные section spisok-otvetit / spisok-razobrat, поэтому razdel(t, "vnimanie") - заголовок блока (число =
# обе части) и часть «Ответить» (до её </section>), razdel(t, "na-razbor") - часть «Разобрать»
PEREIMENOVANO = {"na-razbor": "razobrat"}


# пустые части «Требует вашего внимания» управляющего не выводятся - у скрытой части razdel даёт '' (в ней ничего нет),
# schet - 0
SKRYVAEMYE_CHASTI = ("otvetit", "idet-razbor", "razobrat", "prosrocheno-admin", "svyaz")


def razdel(t: str, kod: str) -> str:
    kod = PEREIMENOVANO.get(kod, kod)
    i = t.find(f'id="spisok-{kod}"')
    if i < 0 and kod in SKRYVAEMYE_CHASTI and 'id="spisok-vnimanie"' in t:
        return ""
    if i < 0:
        raise ValueError(f"нет списка «{kod}»")
    return t[i:t.index("</section>", i)]


def vidimo(t: str) -> str:
    """Видимый текст без тегов: «Проверено (1)» при разметке числа в скобках (число - в <span>)."""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", t))


def schet(t: str, kod: str) -> int:
    if razdel(t, kod) == "":
        return 0
    m = re.search(r'<span class="schet [^"]*">(\d+)</span>', razdel(t, kod))
    assert m, f"в списке «{kod}» нет числа в заголовке"
    return int(m.group(1))


def klass_scheta(t: str, kod: str) -> str:
    if razdel(t, kod) == "":
        return ""                 # скрытая пустая часть - числа нет
    m = re.search(r'<span class="schet ([^"]*)">', razdel(t, kod))
    assert m, f"в списке «{kod}» нет числа в заголовке"
    return m.group(1)


def stroki_ids(t: str, kod: str) -> list[int]:
    return [int(i) for i in re.findall(r'<a class="stroka stroka-upr(?: prosrochen)?" href="/otzyv/(\d+)"', razdel(t, kod))]


def metki_stroki(t: str, otzyv_id: int) -> list[tuple[str, str]]:
    m = re.search(rf'<a class="stroka stroka-upr(?: prosrochen)?" href="/otzyv/{otzyv_id}"', t)   # просроченная - в красной рамке
    nachalo = m.start()
    stroka = t[nachalo:t.index("</a>", nachalo)]
    return [(tekst, klass) for klass, tekst in re.findall(r'<span class="metka-upr ([^"]+)">([^<]*)</span>', stroka)]


def svedeniya(t: str, kod: str) -> str:
    """Строка для сведения под подписью «Ответить» (details id «svedeniya-<kod>») до её </details>; '' - строки нет."""
    i = t.find(f'id="svedeniya-{kod}"')
    return "" if i < 0 else t[i:t.index("</details>", i)]
