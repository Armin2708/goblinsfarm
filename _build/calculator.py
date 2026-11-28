#!/usr/bin/env python3
"""The numbers behind /tools/upgrade-calculator/.

Everything here is read back out of the published wiki tables in
_build/data/*.json rather than from the game files a second time, so the
calculator can never disagree with the page it links to. All of the arithmetic
happens here, once, at build time: the page's script only subtracts one Town
Hall's running total from the next and adds up the rows the reader left ticked.

The bill for a Town Hall is "every level a village at that Town Hall may build,
times how many of the thing it may place". A level that the tables cannot pin to
a Town Hall, or a cost with no resource named, is left out and reported in
`skipped` instead of being guessed at.

Each item carries one running total per Town Hall: [gold, elixir, dark, seconds],
and for hero equipment three more, [.., shiny, glowy, starry]. Equipment is
pinned to a Town Hall through the Blacksmith level each of its levels asks for.
"""
from __future__ import annotations

import re

RESOURCES = ("Gold", "Elixir", "Dark Elixir")
ORES = ("Shiny Ore", "Glowy Ore", "Starry Ore")
# Paid for with something no raid brings in. Such a level is not part of the
# bill, and it is not a hole in the data either.
OUTSIDE = ("Gems",)

# key, label on the page, which queue its time is spent in
GROUPS = (
    ("townhall", "Town Hall upgrade", "builder"),
    ("buildings", "Buildings and defences", "builder"),
    ("walls", "Walls", "builder"),
    ("traps", "Traps", "builder"),
    ("heroes", "Heroes", "builder"),
    ("troops", "Troop research", "lab"),
    ("spells", "Spell research", "lab"),
    ("squads", "Squad research", "lab"),
    ("guardians", "Guardians", "builder"),
    ("pets", "Pets", "pets"),
    ("equipment", "Hero equipment", "none"),
)
QUEUES = ("builder", "lab", "pets")

_COST_RE = re.compile(r"^([\d,]+)\s+([A-Za-z][A-Za-z ]*?)$")
_DURATION_RE = re.compile(r"(\d+)\s*([dhms])")
_SECONDS = {"d": 86400, "h": 3600, "m": 60, "s": 1}
_BLANK = ("—", "-", "", "Instant", "None", "N/A")


def parse_cost(cell) -> tuple[str, int] | None:
    """'1,000 Gold' -> ('Gold', 1000). A blank cell is a free level: ('', 0).
    Anything else (no resource named, an unknown one, TODO) is None."""
    text = str(cell).strip()
    if text in _BLANK:
        return ("", 0)
    m = _COST_RE.match(text)
    if not m or m.group(2) not in RESOURCES:
        return None
    return (m.group(2), int(m.group(1).replace(",", "")))


def parse_ores(cell) -> dict[str, int] | None:
    """'240 Shiny Ore + 20 Glowy Ore' -> {'Shiny Ore': 240, 'Glowy Ore': 20}.
    A blank cell is {} (the level you get the piece at); anything else is None."""
    text = str(cell).strip()
    if text in _BLANK:
        return {}
    out: dict[str, int] = {}
    for part in text.split("+"):
        m = _COST_RE.match(part.strip())
        if not m or m.group(2) not in ORES:
            return None
        out[m.group(2)] = out.get(m.group(2), 0) + int(m.group(1).replace(",", ""))
    return out


def _outside(cell) -> bool:
    m = _COST_RE.match(str(cell).strip())
    return bool(m and m.group(2) in OUTSIDE)


def parse_seconds(cell) -> int:
    text = str(cell).strip()
    if text in _BLANK:
        return 0
    return sum(int(n) * _SECONDS[u] for n, u in _DURATION_RE.findall(text))


def _col(table: dict, word: str) -> int | None:
    for i, name in enumerate(table["columns"]):
        if word in name.lower():
            return i
    return None


def _item(entry: dict, group: str, href: str, max_th: int, skipped: list[str]) -> dict | None:
    """One row of the calculator: running totals per Town Hall for one thing."""
    tables = entry.get("tables") or []
    if not tables:
        return None
    stats = tables[0]
    cost_i, time_i, th_i = _col(stats, "cost"), _col(stats, "time"), _col(stats, "town hall")
    if cost_i is None or th_i is None:
        return None

    levels: list[tuple[int, str, int, int]] = []  # (town hall, resource, amount, seconds)
    dropped = 0
    for row in stats["rows"]:
        cost = parse_cost(row[cost_i])
        th = str(row[th_i]).strip()
        if cost is None or not th.isdigit():
            # A level with nothing to pay and no Town Hall is not a missing
            # number, it is a level nobody upgrades to (Super Troops). Nor is
            # one bought with Gems (the Builder's Hut itself).
            if not (cost == ("", 0) and not th.isdigit()) and not _outside(row[cost_i]):
                dropped += 1
            continue
        seconds = parse_seconds(row[time_i]) if time_i is not None else 0
        levels.append((int(th), cost[0], cost[1], seconds))
    if dropped:
        skipped.append(f"{entry['name']}: {dropped} level{'s' if dropped != 1 else ''} "
                       f"with no usable cost or Town Hall")
    if not any(amount or seconds for _, _, amount, seconds in levels):
        return None

    # How many may be placed at each Town Hall. Things with no allowance table
    # (heroes, research) exist once.
    allowed: dict[int, int] = {}
    for table in tables[1:]:
        if "may place" in table.get("caption", ""):
            for label, count in table["rows"]:
                m = re.match(r"TH(\d+)$", str(label).strip())
                if m and str(count).strip().isdigit():
                    allowed[int(m.group(1))] = int(count)

    cumulative = []
    for th in range(1, max_th + 1):
        count = allowed.get(th, 0) if allowed else 1
        bill = {r: 0 for r in RESOURCES}
        seconds = 0
        for level_th, resource, amount, level_seconds in levels:
            if level_th <= th:
                if resource:
                    bill[resource] += amount * count
                seconds += level_seconds * count
        cumulative.append([bill["Gold"], bill["Elixir"], bill["Dark Elixir"], seconds])
    return {"n": entry["name"], "u": href, "g": group, "c": cumulative}


def _levels_to_town_halls(entry: dict | None) -> dict[int, int]:
    """Level -> Town Hall, off a building's own level table (the Blacksmith's)."""
    tables = (entry or {}).get("tables") or []
    if not tables:
        return {}
    level_i, th_i = _col(tables[0], "level"), _col(tables[0], "town hall")
    if level_i is None or th_i is None:
        return {}
    return {int(r[level_i]): int(r[th_i]) for r in tables[0]["rows"]
            if str(r[level_i]).strip().isdigit() and str(r[th_i]).strip().isdigit()}


def _equipment_item(entry: dict, href: str, max_th: int, smith: dict[int, int],
                    skipped: list[str]) -> dict | None:
    """Hero equipment: paid in ore, no timer, gated by the Blacksmith's level."""
    tables = entry.get("tables") or []
    if not tables:
        return None
    stats = tables[0]
    cost_i, smith_i = _col(stats, "cost"), _col(stats, "blacksmith")
    if cost_i is None or smith_i is None:
        return None
    levels: list[tuple[int, dict[str, int]]] = []
    dropped = beyond = 0
    for row in stats["rows"]:
        ores = parse_ores(row[cost_i])
        need = str(row[smith_i]).strip()
        if ores is None or not need.isdigit():
            dropped += 1
        elif int(need) not in smith:
            beyond += 1  # asks for a Blacksmith level nobody can build yet
        else:
            levels.append((smith[int(need)], ores))
    if dropped:
        skipped.append(f"{entry['name']}: {dropped} level{'s' if dropped != 1 else ''} "
                       f"with no usable ore cost or Blacksmith level")
    if beyond:
        skipped.append(f"{entry['name']}: {beyond} level{'s' if beyond != 1 else ''} "
                       f"that need a Blacksmith level the game does not have yet")
    if not any(ores for _, ores in levels):
        return None
    cumulative = []
    for th in range(1, max_th + 1):
        bill = {o: 0 for o in ORES}
        for level_th, ores in levels:
            if level_th <= th:
                for ore, amount in ores.items():
                    bill[ore] += amount
        cumulative.append([0, 0, 0, 0] + [bill[o] for o in ORES])
    return {"n": entry["name"], "u": href, "g": "equipment", "c": cumulative}


def _townhall_item(townhalls: list[dict], max_th: int, skipped: list[str]) -> dict:
    """Reaching each Town Hall is itself an upgrade, paid for at the one below."""
    by_level = {}
    for entry in townhalls:
        m = re.match(r"town-hall-(\d+)$", entry["slug"])
        if not m:
            continue
        quick = entry.get("quick") or {}
        cost = parse_cost(quick.get("Upgrade cost", ""))
        if cost is None:
            skipped.append(f"{entry['name']}: upgrade cost unreadable")
            cost = ("", 0)
        by_level[int(m.group(1))] = (cost, parse_seconds(quick.get("Upgrade time", "")))
    cumulative, bill, seconds = [], {r: 0 for r in RESOURCES}, 0
    for th in range(1, max_th + 1):
        (resource, amount), level_seconds = by_level.get(th, (("", 0), 0))
        if resource:
            bill[resource] += amount
        seconds += level_seconds
        cumulative.append([bill["Gold"], bill["Elixir"], bill["Dark Elixir"], seconds])
    return {"n": "Town Hall", "u": "wiki/town-hall/", "g": "townhall", "c": cumulative}


def build(collections: dict[str, dict]) -> dict:
    """`collections` maps a collection name to {"data": ..., "folder": ...}, the
    same shape build.py holds. Returns the payload the page embeds."""
    def entries(name):
        return (collections.get(name) or {}).get("data", {}).get("entries", [])

    def folder(name):
        return (collections.get(name) or {}).get("folder", "")

    townhalls = entries("townhalls")
    levels = [int(m.group(1)) for e in townhalls
              if (m := re.match(r"town-hall-(\d+)$", e["slug"]))]
    max_th = max(levels) if levels else 0

    skipped: list[str] = []
    items = [_townhall_item(townhalls, max_th, skipped)] if max_th else []
    plan = (
        ("buildings", lambda e: "walls" if e["slug"] == "wall" else "buildings"),
        ("traps", lambda e: "traps"),
        ("heroes", lambda e: "heroes"),
        ("troops", lambda e: "troops"),
        ("spells", lambda e: "spells"),
        ("squads", lambda e: "squads"),
        ("guardians", lambda e: "guardians"),
        ("pets", lambda e: "pets"),
    )
    for name, group_of in plan:
        for entry in entries(name):
            if name == "buildings" and entry["slug"] == "town-hall":
                continue  # billed above, from the Town Hall pages
            item = _item(entry, group_of(entry), f"{folder(name)}/{entry['slug']}.html",
                         max_th, skipped)
            if item:
                items.append(item)
    smith = _levels_to_town_halls(
        next((e for e in entries("buildings") if e["slug"] == "blacksmith"), None))
    for entry in entries("equipment"):
        item = _equipment_item(entry, f"{folder('equipment')}/{entry['slug']}.html",
                               max_th, smith, skipped)
        if item:
            items.append(item)
    return {
        "max_th": max_th,
        "resources": list(RESOURCES),
        "ores": list(ORES),
        # Only the groups that have something in them, so a collection the
        # site does not publish yet never shows as an empty tick box.
        "groups": [{"key": k, "label": label, "queue": queue} for k, label, queue in GROUPS
                   if any(i["g"] == k for i in items)],
        "items": items,
        "skipped": skipped,
    }


def vector(item: dict, th: int) -> list[int]:
    """An item's running total at a Town Hall, always seven long."""
    row = item["c"][th - 1] if th >= 1 else []
    return list(row) + [0] * (7 - len(row))


def delta(item: dict, th: int, from_scratch: bool = False) -> list[int]:
    """What the item adds at Town Hall `th`, or everything up to it."""
    now = vector(item, th)
    before = [0] * 7 if from_scratch or th < 2 else vector(item, th - 1)
    return [a - b for a, b in zip(now, before)]


def weight(d: list[int]) -> int:
    """Sort key for the breakdown, the same in the page's script: Dark Elixir
    and the rarer ores count for more than their raw number."""
    return d[0] + d[1] + d[2] * 100 + d[4] + d[5] * 10 + d[6] * 100


def bill(payload: dict, th: int, groups=None, from_scratch: bool = False) -> dict:
    """What Town Hall `th` costs: everything new there, or everything up to it.
    The page's script does this same subtraction; this copy feeds the table that
    is written into the HTML and is what the tests check."""
    keys = set(groups) if groups is not None else {g["key"] for g in payload["groups"]}
    queue = {g["key"]: g["queue"] for g in payload["groups"]}
    out = {name: 0 for name in RESOURCES + ORES + QUEUES}
    for item in payload["items"]:
        if item["g"] not in keys:
            continue
        d = delta(item, th, from_scratch)
        for i, resource in enumerate(RESOURCES):
            out[resource] += d[i]
        for i, ore in enumerate(ORES):
            out[ore] += d[4 + i]
        if queue[item["g"]] in QUEUES:
            out[queue[item["g"]]] += d[3]
    return out


def fmt_days(seconds: int) -> str:
    """Builder time, to the nearest hour, the way the wiki tables write it."""
    if seconds <= 0:
        return "—"
    days, rem = divmod(int(seconds), 86400)
    hours = round(rem / 3600)
    if hours == 24:
        days, hours = days + 1, 0
    if days and hours:
        return f"{days:,} d {hours} h"
    if days:
        return f"{days:,} d"
    return f"{max(hours, 1)} h"
