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
"""
from __future__ import annotations

import re

RESOURCES = ("Gold", "Elixir", "Dark Elixir")

# key, label on the page, which queue its time is spent in
GROUPS = (
    ("townhall", "Town Hall upgrade", "builder"),
    ("buildings", "Buildings and defences", "builder"),
    ("walls", "Walls", "builder"),
    ("traps", "Traps", "builder"),
    ("heroes", "Heroes", "builder"),
    ("troops", "Troop research", "lab"),
    ("spells", "Spell research", "lab"),
)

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
            # number, it is a level nobody upgrades to (Super Troops).
            if not (cost == ("", 0) and not th.isdigit()):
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
    )
    for name, group_of in plan:
        for entry in entries(name):
            if name == "buildings" and entry["slug"] == "town-hall":
                continue  # billed above, from the Town Hall pages
            item = _item(entry, group_of(entry), f"{folder(name)}/{entry['slug']}.html",
                         max_th, skipped)
            if item:
                items.append(item)
    return {
        "max_th": max_th,
        "resources": list(RESOURCES),
        "groups": [{"key": k, "label": label, "queue": queue} for k, label, queue in GROUPS],
        "items": items,
        "skipped": skipped,
    }


def bill(payload: dict, th: int, groups=None, from_scratch: bool = False) -> dict:
    """What Town Hall `th` costs: everything new there, or everything up to it.
    The page's script does this same subtraction; this copy feeds the table that
    is written into the HTML and is what the tests check."""
    keys = set(groups) if groups is not None else {g["key"] for g in payload["groups"]}
    queue = {g["key"]: g["queue"] for g in payload["groups"]}
    out = {"Gold": 0, "Elixir": 0, "Dark Elixir": 0, "builder": 0, "lab": 0}
    for item in payload["items"]:
        if item["g"] not in keys:
            continue
        now = item["c"][th - 1]
        before = [0, 0, 0, 0] if from_scratch or th < 2 else item["c"][th - 2]
        for i, resource in enumerate(RESOURCES):
            out[resource] += now[i] - before[i]
        out[queue[item["g"]]] += now[3] - before[3]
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
