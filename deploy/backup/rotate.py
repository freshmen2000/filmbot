#!/usr/bin/env python3
"""Какие резервные копии удалить. Читает имена файлов из stdin, печатает те, что больше не нужны.

kinokot-data-YYYYMMDD-HHMM.dump[.age]  — хранить: 7 последних, по одной (первой) за неделю за 4 недели,
                                          по одной (первой) за месяц за 6 месяцев.
kinokot-index-YYYYMMDD-HHMM.dump[.age] — хранить 2 последних (индекс кадров тяжёлый и меняется редко).
"""
import re
import sys
from datetime import datetime

PAT = re.compile(r"^kinokot-(data|index)-(\d{8}-\d{4})\.dump(\.age)?$")


def to_delete(names: list[str]) -> list[str]:
    files = {"data": [], "index": []}
    for n in names:
        m = PAT.match(n.strip())
        if m:
            files[m.group(1)].append((datetime.strptime(m.group(2), "%Y%m%d-%H%M"), n.strip()))
    keep: set[str] = set()

    data = sorted(files["data"])                       # от старых к новым
    keep |= {n for _, n in data[-7:]}
    for key, limit in ((lambda d: d.isocalendar()[:2], 4), (lambda d: (d.year, d.month), 6)):
        first: dict = {}
        for d, n in data:
            first.setdefault(key(d), n)                # первая копия периода
        keep |= set(list(first.values())[-limit:])

    keep |= {n for _, n in sorted(files["index"])[-2:]}
    return [n for _, n in data + files["index"] if n not in keep]


if __name__ == "__main__":
    print("\n".join(to_delete(sys.stdin.read().split())))
