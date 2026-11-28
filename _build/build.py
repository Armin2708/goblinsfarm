#!/usr/bin/env python3
"""
Goblins Farm static content generator.

Reads _build/data/*.json and renders the /wiki, /tutorials, /news and /blog sections
into the repository root, then regenerates sitemap.xml and llms.txt.

    python3 _build/merge_data.py       # splice prose over the verified stat layer
    python3 _build/icons.py            # draw an emblem per entry
    python3 _build/art.py              # match extracted game art to entries
    python3 _build/build.py --check    # render, then report unresolved links + TODOs

The three generators before this one are independent of each other and only need
re-running when their own input changes: merge_data on a data or prose edit,
icons on a rule change, art after coc-gamefiles/extract_art.py has fetched a
newer client build.

Design notes
------------
Every page is data, not markup. Adding a troop means adding one object to
data/troops.json; adding a tutorial means one object in data/tutorials.json.
Pictures follow the same rule: `artwork()` resolves each entry to extracted game
art if there is any and to a drawn emblem otherwise, so no page is ever missing
one and nothing has to be wired up per entry.
Stat cells set to the string "TODO" render with a distinct style and are
counted by --check, so unverified numbers are always visible rather than
silently published.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from functools import lru_cache
from email.utils import format_datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

import calculator

BUILD_DIR = Path(__file__).resolve().parent
ROOT = BUILD_DIR.parent
DATA_DIR = BUILD_DIR / "data"
TPL_DIR = BUILD_DIR / "templates"

# Collections rendered as wiki sub-sections: (json file, url folder)
WIKI_COLLECTIONS = [
    ("troops", "wiki/troops"),
    ("squads", "wiki/squads"),
    ("spells", "wiki/spells"),
    ("heroes", "wiki/heroes"),
    ("equipment", "wiki/equipment"),
    ("pets", "wiki/pets"),
    ("buildings", "wiki/buildings"),
    ("traps", "wiki/traps"),
    ("guardians", "wiki/guardians"),
    ("townhalls", "wiki/town-hall"),
    ("mechanics", "wiki/mechanics"),
    # The two side villages are nested a level deeper so their sections read as one
    # place rather than four more entries in a flat list.
    ("bb_troops", "wiki/builder-base/troops"),
    ("bb_buildings", "wiki/builder-base/buildings"),
    ("capital_troops", "wiki/clan-capital/troops"),
    ("capital_spells", "wiki/clan-capital/spells"),
    ("capital_buildings", "wiki/clan-capital/buildings"),
    ("capital_districts", "wiki/clan-capital/districts"),
]

# Illustration for the top of each section hub. These are original drawings, not
# game art: nothing in the files serves the purpose, and there is no version of
# imitating Supercell's own art here that is a better idea than a plain scene. The
# two side villages share one apiece, so their four sections read as two places.
BANNERS = {
    "troops": "troops", "spells": "spells", "heroes": "heroes",
    "equipment": "equipment", "pets": "pets", "buildings": "buildings",
    "traps": "traps", "townhalls": "town-hall", "mechanics": "mechanics",
    "bb_troops": "builder-base", "bb_buildings": "builder-base",
    "capital_troops": "clan-capital", "capital_spells": "clan-capital",
    "capital_buildings": "clan-capital", "capital_districts": "clan-capital",
    "blog": "attack", "patchnotes": "progression", "devnotes": "guides",
}


# Mechanics pages are prose with no subject to photograph, which left them the
# barest pages on the site. Each takes the banner of what it is about.
MECHANIC_BANNERS = {
    "loot-mechanics": "treasury", "dark-elixir": "treasury", "magic-items": "treasury",
    "shields-and-village-guard": "defence", "walls-and-pathing": "defence",
    "defence-mechanics": "defence", "base-building-principles": "defence",
    "troop-targeting-and-ai": "attack", "funnelling": "attack", "siege-machines": "attack",
    "clan-castle-troops": "war-camp", "clan-wars": "war-camp",
    "clan-war-leagues": "war-camp", "war-weight": "war-camp",
    "matchmaking-and-search": "progression", "trophies-and-leagues": "progression",
    "upgrade-priority": "progression",
    "season-challenges-and-the-gold-pass": "progression",
    "spell-mechanics": "spells", "super-troops": "troops",
    "hero-equipment": "equipment", "builder-base": "builder-base",
    "clan-capital-and-raid-weekends": "clan-capital",
}


# Which economy a section belongs to. Every piece of chrome that can carry a
# colour -- infobox header, card tile, rail marker, table cost pip -- takes it
# from here, so a page says which half of the game it is about before a word of
# it has been read. Derived from the collection rather than from an entry's
# tags because the tags are prose and vary; this has to be exhaustive.
TONES = {
    "troops": "elixir", "squads": "elixir", "spells": "elixir",
    "heroes": "dark", "pets": "dark", "equipment": "ore",
    "buildings": "gold", "traps": "gold", "guardians": "gold", "townhalls": "gold",
    "mechanics": "slate",
    "bb_troops": "builder", "bb_buildings": "builder",
    "capital_troops": "capital", "capital_spells": "capital",
    "capital_buildings": "capital", "capital_districts": "capital",
    "tutorials": "slate", "news": "slate", "blog": "slate",
    "patchnotes": "ore", "devnotes": "slate", "wiki": "gold", "tools": "gold",
}

# The order the rail lists sections in: the main village first and in the order
# a player meets it, then the two side villages, then the pages that explain
# rules rather than describe things.
NAV_ORDER = [
    "townhalls", "troops", "squads", "spells", "heroes", "equipment", "pets",
    "buildings", "traps", "guardians", "bb_troops", "bb_buildings",
    "capital_troops", "capital_spells", "capital_buildings", "capital_districts",
    "mechanics",
]


# The cast, and where each one speaks. They are decoration with a job: a callout
# reads faster when something is visibly telling you it. Kept to a handful per
# page -- one on each note, one on the FAQ, one on the read-on row -- because the
# point is a lively page, not a crowded one.
MASCOTS = {
    "stat_only": "scroll", "source": "magnify", "todo": "shrug",
    "faq": "question", "related": "lantern",
    "levels": "hammer", "unlocks": "cheer", "gear": "shield",
    "mentions": "point",
}

# One of the cast introduces each section, chosen for what the section is: the
# scholar for the pages that explain things, the builder for the ones about
# putting things up, the guard for the ones about stopping them.
SECTION_MASCOTS = {
    "troops": "point", "spells": "book", "heroes": "cheer", "equipment": "hammer",
    "pets": "wave", "buildings": "hammer", "traps": "shield",
    "townhalls": "coins", "mechanics": "book",
    "bb_troops": "point", "bb_buildings": "hammer",
    "capital_troops": "point", "capital_spells": "book",
    "capital_buildings": "hammer", "capital_districts": "lantern",
    "wiki": "wave", "tutorials": "book", "news": "scroll", "blog": "lantern",
    "patchnotes": "magnify", "devnotes": "hammer",
}


def section_mascot(key: str) -> str | None:
    name = SECTION_MASCOTS.get(key)
    return f"assets/mascots/{name}.webp" if name and (
        ROOT / "assets" / "mascots" / f"{name}.webp").exists() else None


def mascot(role: str) -> str | None:
    name = MASCOTS.get(role)
    return f"assets/mascots/{name}.webp" if name and (
        ROOT / "assets" / "mascots" / f"{name}.webp").exists() else None


def banner(key: str) -> str | None:
    name = BANNERS.get(key, key)
    return f"assets/banners/{name}.webp" if (ROOT / "assets" / "banners" / f"{name}.webp").exists() else None


# Cost cells arrive as "28,500,000 Elixir" or "6,000 Dark Elixir" -- a wall of
# digits whose only distinguishing feature is a word at the end that the eye
# does not reach. Tagging the resource lets the stylesheet put a coloured pip in
# front of the number, so a column of costs is scannable by colour. Unrecognised
# cells pass through untouched.
RESOURCES = ("Dark Elixir", "Capital Gold", "Raid Medals", "Builder Elixir",
             "Builder Gold", "Shiny Ore", "Glowy Ore", "Starry Ore",
             "Elixir", "Gold", "Gems")
_COST_RE = re.compile(
    r"^([\d,.]+)\s+(" + "|".join(RESOURCES) + r")$"
)


_ONE_PLURAL_RE = re.compile(r"^1 (tile|level|second|minute|hour|day|unit)s$")


def singular(value) -> str:
    """'1 tiles' -> '1 tile'. The game files hold the plural at every value."""
    text = str(value)
    m = _ONE_PLURAL_RE.match(text.strip())
    return f"1 {m.group(1)}" if m else text


def cost_cell(value) -> str:
    text = singular(value)
    m = _COST_RE.match(text.strip())
    if not m:
        return text
    amount, resource = m.group(1), m.group(2)
    return (f'<span class="res {slugify(resource)}">'
            f'<i aria-hidden="true"></i>{amount}'
            f'<span class="res-name"> {resource}</span></span>')


def tone(key: str) -> str:
    return TONES.get(key, "slate")


# The breadcrumb for a dated section, where the last word of its title does not
# stand on its own ("Notes").
SECTION_CRUMB = {"news": "News", "blog": "Blog", "patchnotes": "Patch notes",
                 "devnotes": "Dev notes"}


# Hand-written pages that live outside the generator but belong in the sitemap.
STATIC_URLS = [
    ("/", "1.0"),
    ("/terms.html", "0.3"),
    ("/privacy.html", "0.3"),
    ("/refunds.html", "0.3"),
]


# --------------------------------------------------------------------------- helpers
def load(name: str) -> dict:
    path = DATA_DIR / f"{name}.json"
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as fh:
        try:
            return json.load(fh)
        except json.JSONDecodeError as exc:
            sys.exit(f"error: {path.name} is not valid JSON — {exc}")


def slugify(text: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", text.lower())
    return text.strip("-")


def trim_title(title: str, brand: str) -> str:
    """Drop the brand suffix when it pushes the title past the SERP display limit."""
    if len(title) <= 60:
        return title
    for sep in (f" | {brand}", f" — {brand}", f" - {brand}"):
        if title.endswith(sep):
            return title[: -len(sep)]
    return title


def rel_prefix(url: str) -> str:
    """Relative path from a page back to the site root, e.g. '../../'.

    Directory URLs ("/wiki/troops/") are written as index.html inside that
    directory, so they sit one level deeper than the path segments suggest.
    """
    segments = [seg for seg in url.split("/") if seg]
    depth = len(segments) if url.endswith("/") else len(segments) - 1
    return "../" * max(depth, 0)


def compact_json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def clip(text: str, limit: int) -> str:
    """Cut a blurb to length on a word boundary.

    Slicing a string mid-word is the single most obvious tell that a card was
    filled by a script, and every hub card on the site was doing it.
    """
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-\u2014")
    return f"{cut}\u2026"


def strip_tags(markup: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", markup)).strip()



# --------------------------------------------------------------------------- art
def artwork(collection: str, slug: str) -> dict | None:
    """The picture for one entry, preferring the real thing.

    Nearly everything has real game art now; what falls back to the drawn emblem
    is the prose sections -- mechanics, tutorials, news -- which are not pictures
    of anything. `photo` says which it is, because the two want different
    framing: a portrait fills its box, an emblem sits in one.
    """
    folder = collection.replace("_", "-")
    real = ROOT / "assets" / "art" / folder / f"{slug}.webp"
    if real.exists():
        return {"src": f"assets/art/{folder}/{slug}.webp", "photo": True}
    drawn = ROOT / "assets" / "icons" / folder / f"{slug}.svg"
    if drawn.exists():
        return {"src": f"assets/icons/{folder}/{slug}.svg", "photo": False}
    return None


def mosaic(collection: str, entries: list[dict], count: int = 4) -> list[dict]:
    """A handful of a section's own artwork, spread across its roster.

    The wiki's front page used to show each section as a painted landscape.
    Six of the fifteen shared two paintings between them, so Capital Troops and
    Capital Buildings were the same picture, and none of them showed a single
    thing the section is actually about. Four pieces of real game art, taken at
    even intervals so the row is not four variations of the Barbarian, say what
    the section holds and are different for every one.
    """
    with_art = [e for e in entries if artwork(collection, e["slug"])]
    if not with_art:
        return []
    if len(with_art) <= count:
        picked = with_art
    else:
        step = len(with_art) / count
        picked = [with_art[int(i * step)] for i in range(count)]
    return [{"src": artwork(collection, e["slug"])["src"], "label": e["name"]}
            for e in picked]


def level_strip(collection: str, entry: dict) -> list[dict]:
    """The one-per-level frames art.py wrote beside this entry's picture.

    Only buildings and traps have them: the game draws each of their levels
    separately, and on a page that is otherwise a table of numbers, seeing the
    Cannon go from a wooden stump to a plated gun is the content.
    """
    folder = collection.replace("_", "-")
    out = []
    for step in (entry.get("art") or {}).get("levels", []):
        rel = f"assets/art/{folder}/levels/{entry['slug']}-{step['level']}.webp"
        if (ROOT / rel).exists():
            out.append({"src": rel, "level": step["level"]})
    return out


# --------------------------------------------------------------------- derived prose
# Two thirds of the entry pages have no written section: they are a picture, a
# stat block and a level table, under a note apologising for the fact. A table
# is not nothing, but it answers no question a reader actually arrived with --
# what is this, when do I get it, and what does it cost me to finish it -- and
# every one of those answers is already sitting in the table, unsummed.
#
# So each of those pages opens with what its own data says, in sentences. This
# states facts the page already carries and computes the totals the table
# leaves implicit; it never characterises, compares or advises. Anything that
# needs judgement is what the hand-written sections are for, and those still
# take precedence: a page with prose never gets this.

_NUM_RE = re.compile(r"^-?[\d,]+(?:\.\d+)?$")
_COST_PART_RE = re.compile(r"([\d,]+)\s+([A-Za-z][A-Za-z ]*?)\s*$")
_DURATION_RE = re.compile(r"(\d+)\s*([dhms])")
_MISSING = ("—", "-", "TODO", "", "Instant", "None", "N/A")


def _num(cell) -> float | None:
    text = str(cell).strip()
    return float(text.replace(",", "")) if _NUM_RE.match(text) else None


def _fmt(value: float) -> str:
    return f"{int(round(value)):,}"


def _parse_cost(cell) -> dict[str, float]:
    """'1,200 Shiny Ore + 40 Glowy Ore' -> {'Shiny Ore': 1200, 'Glowy Ore': 40}."""
    out: dict[str, float] = {}
    text = str(cell).strip()
    if text in _MISSING:
        return out
    for part in text.split("+"):
        m = _COST_PART_RE.match(part.strip())
        if m:
            out[m.group(2).strip()] = out.get(m.group(2).strip(), 0) + float(m.group(1).replace(",", ""))
    return out


def _parse_duration(cell) -> int:
    """'1 d 12 h' -> seconds. Unparseable or instant reads as zero."""
    text = str(cell).strip()
    if text in _MISSING:
        return 0
    mult = {"d": 86400, "h": 3600, "m": 60, "s": 1}
    return sum(int(n) * mult[u] for n, u in _DURATION_RE.findall(text))


def _fmt_duration(seconds: int) -> str:
    if seconds <= 0:
        return ""
    days, rem = divmod(seconds, 86400)
    hours = rem // 3600
    if days and hours:
        return f"{days:,} days {hours} hours"
    if days:
        return f"{days:,} day{'s' if days != 1 else ''}"
    hours, rem = divmod(seconds, 3600)
    minutes = rem // 60
    if hours and minutes:
        return f"{hours} hours {minutes} minutes"
    if hours:
        return f"{hours} hour{'s' if hours != 1 else ''}"
    return f"{max(seconds // 60, 1)} minutes"


def _column(table: dict, *wanted: str) -> int | None:
    """Index of the first column whose name contains one of `wanted`."""
    for want in wanted:
        for i, name in enumerate(table["columns"]):
            if want in name.lower():
                return i
    return None


def _span(table: dict, index: int) -> tuple[str, str] | None:
    """First and last numeric value down a column, when they differ."""
    values = [(_num(row[index]), str(row[index])) for row in table["rows"]]
    values = [v for v in values if v[0] is not None]
    if len(values) < 2 or values[0][0] == values[-1][0]:
        return None
    return values[0][1], values[-1][1]


def _text_span(table: dict, index: int) -> tuple[str, str] | None:
    """First and last value down a column that holds words rather than numbers."""
    values = [str(row[index]).strip() for row in table["rows"]]
    values = [v for v in values if v not in _MISSING]
    if len(values) < 2 or values[0] == values[-1]:
        return None
    return values[0], values[-1]


def _totals(table: dict) -> tuple[dict[str, float], int]:
    """What every level of this thing costs added together, and how long it takes."""
    cost_i = _column(table, "cost")
    time_i = _column(table, "time")
    money: dict[str, float] = {}
    seconds = 0
    for row in table["rows"]:
        if cost_i is not None:
            for resource, amount in _parse_cost(row[cost_i]).items():
                money[resource] = money.get(resource, 0) + amount
        if time_i is not None:
            seconds += _parse_duration(row[time_i])
    return money, seconds


def _join(parts: list[str]) -> str:
    parts = [p for p in parts if p]
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + " and " + parts[-1]


# Where each collection's things live, and the bare noun for one of them. The
# qualifier in front of the noun comes from the entry ("army building", "dark
# elixir troop"), so the noun here stays as plain as possible or the sentence
# reads "an army building Clan Capital building".
_PLACE = {
    "bb_troops": " in the Builder Base", "bb_buildings": " in the Builder Base",
    "capital_troops": " in the Clan Capital", "capital_spells": " in the Clan Capital",
    "capital_buildings": " in the Clan Capital", "capital_districts": " in the Clan Capital",
}
_KIND = {
    "troops": "troop", "spells": "spell", "pets": "hero pet",
    "squads": "squad", "guardians": "Guardian",
    "buildings": "building", "traps": "trap",
    "bb_troops": "troop", "bb_buildings": "building",
    "capital_troops": "troop", "capital_spells": "spell",
    "capital_buildings": "building", "capital_districts": "district",
    "equipment": "equipment",
}
# What the level number in these collections actually counts up.
_UNLOCK_LABEL = {"equipment": "Blacksmith level", "pets": "Pet House level"}


# Category values arrive title-cased ("Army Building", "Resource Building").
# Mid-sentence they should read as ordinary words -- except the ones that are
# names in the game and keep their capitals wherever they appear.
_PROPER = ("Dark Elixir", "Builder Base", "Clan Capital", "Town Hall", "Builder Hall",
           "Capital Hall", "District Hall", "Elixir", "Gold", "Capital", "Super")


def _phrase(qualifier: str | None, noun: str) -> str:
    """'Army Building' + 'building' -> 'army building'; 'Dark Elixir' -> 'Dark Elixir spell'."""
    if not qualifier:
        return noun
    qualifier = str(qualifier).strip()
    lowered = qualifier.lower()
    for proper in _PROPER:
        lowered = re.sub(rf"\b{re.escape(proper.lower())}\b", proper, lowered)
    # "Pet" in front of "hero pet", or "Army Building" in front of "building":
    # either way the noun is already said and should not be said twice.
    if noun.lower() in lowered.lower() or lowered.lower() in noun.lower():
        return lowered if len(lowered) >= len(noun) else noun
    return f"{lowered} {noun}"


def district_context(entries: list[dict], entry: dict) -> list[dict] | None:
    """The Capital Hall ladder, seen from one district.

    A district carries three facts and no level table, which left these nine
    pages as a sentence and a note saying there was not much here. The useful
    thing a reader wants at a district is where it sits in the order and what
    the next one costs them, and that is answerable from the other eight.
    """
    def level(d):
        digits = re.findall(r"\d+", str((d.get("quick") or {}).get("Unlocked at", "")))
        return int(digits[0]) if digits else 99

    ordered = sorted(entries, key=level)
    if len(ordered) < 2:
        return None
    here = level(entry)
    rows = "".join(
        f'<tr{" class=\"here\"" if d["slug"] == entry["slug"] else ""}>'
        f'<td>{"Capital Hall " + str(level(d)) if level(d) < 99 else "&mdash;"}</td>'
        f'<td>{d["name"] if d["slug"] == entry["slug"] else chr(60) + "a href=" + chr(34) + d["slug"] + ".html" + chr(34) + chr(62) + d["name"] + chr(60) + "/a" + chr(62)}</td>'
        f"</tr>"
        for d in ordered
    )
    position = sum(1 for d in ordered if level(d) < here) + 1
    later = [d["name"] for d in ordered if level(d) > here]
    lead = (
        f'<p><strong>{entry["name"]}</strong> is the {_ordinal(position)} district to open in the '
        f'Clan Capital, at Capital Hall {here}.'
        + (f' After it come {_join(later)}.' if later else " Nothing opens after it.")
        + "</p>"
    )
    table = (
        '<div class="tablewrap"><table><caption>Every district and the Capital Hall '
        "level that opens it</caption><thead><tr><th>Capital Hall</th><th>District</th>"
        f"</tr></thead><tbody>{rows}</tbody></table></div>"
    )
    return [{"id": "where-it-sits", "h": "Where it sits in the Capital",
             "body": lead + table}]


def _ordinal(n: int) -> str:
    words = ("first", "second", "third", "fourth", "fifth",
             "sixth", "seventh", "eighth", "ninth", "tenth")
    return words[n - 1] if 1 <= n <= len(words) else f"{n}th"


def squad_facts(entry: dict) -> list[dict] | None:
    """A squad's opening section: what it saves, when it unlocks, what each upgrade buys.

    A squad has no hitpoints or damage of its own, so the general paragraph has
    nothing to say about it except a price. What its numbers do say is the trade
    it offers -- the same troops for less housing space -- and that is the reason
    anyone opens the page.
    """
    quick = entry.get("quick") or {}
    tables = [t for t in (entry.get("tables") or []) if t.get("rows")]
    if not tables:
        return None
    name, rows, cols = entry["name"], tables[0]["rows"], tables[0]["columns"]
    at = {c: i for i, c in enumerate(cols)}
    paras = []
    together, singly = _num(quick.get("Housing space")), _num(quick.get("Same troops trained singly"))
    troops = _join(str(quick.get("Troops") or "").split(", "))
    if together and singly and singly > together:
        saved = int(singly - together)
        paras.append(
            f"<strong>{name}</strong> puts {troops} into {int(together)} housing space. "
            f"Trained one by one the same troops take {int(singly)}, so the squad saves "
            f"{saved} housing space, {round(saved / singly * 100)}% of what they would cost.")
    unlock = quick.get("Unlocks at")
    if unlock:
        paras.append(
            f"It unlocks at {unlock}. The troops in it fight at the level you have "
            f"researched each of them to, so the squad has no hitpoints or damage of "
            f"its own to upgrade.")
    steps = []
    for prev, row in zip(rows, rows[1:]):
        bits = [f"Level {row[at['Level']]} costs {row[at['Upgrade cost']]} and takes "
                f"{row[at['Upgrade time']]}"]
        gains = []
        if row[at["Ability"]] != prev[at["Ability"]]:
            effect = row[at["Effect"]]
            gains.append(f"gives {row[at['Ability']]}: {effect[0].lower()}{effect[1:]}")
        space = at.get("Housing space")
        if space is not None and row[space] != prev[space]:
            gains.append(f"lowers its housing space from {prev[space]} to {row[space]}")
        steps.append(bits[0] + (", and " + _join(gains) if gains else "") + ".")
    if steps:
        halls = {row[at["Town Hall"]] for row in rows[1:]}
        need = (f" {'Both upgrades need' if len(rows) == 3 else 'Every upgrade needs'} "
                f"Town Hall {halls.pop()}." if len(halls) == 1 else "")
        paras.append(" ".join(steps) + need)
    if not paras:
        return None
    return [{"id": "at-a-glance", "h": "What the numbers say",
             "body": "".join(f"<p>{p}</p>" for p in paras)}]


def guardian_facts(entry: dict) -> list[dict] | None:
    """A Guardian's opening section: how far it grows, what that costs, and when."""
    quick = entry.get("quick") or {}
    tables = [t for t in (entry.get("tables") or []) if t.get("rows")]
    if not tables:
        return None
    name, table = entry["name"], tables[0]
    rows, at = table["rows"], {c: i for i, c in enumerate(table["columns"])}
    first, last = rows[0], rows[-1]
    paras = [
        f"<strong>{name}</strong> goes from {first[at['Hitpoints']]} hitpoints and "
        f"{first[at['DPS']]} damage per second at level 1 to {last[at['Hitpoints']]} and "
        f"{last[at['DPS']]} at level {last[at['Level']]}. It targets "
        f"{str(quick.get('Targets') or '').lower()}, reaches {singular(quick.get('Range') or '')} "
        f"and attacks every {str(quick.get('Attack speed') or '').rstrip('s')} seconds."]
    money, seconds = _totals(table)
    money = {k: v for k, v in money.items() if v > 0}
    if money:
        bill = _join([f"{_fmt(v)} {k}" for k, v in money.items()])
        clock = _fmt_duration(seconds)
        # Which Town Hall each stretch of levels needs, as runs: "2 to 5", "6 to 10".
        runs = []
        for row in rows[1:]:
            hall, level = row[at["Town Hall"]], row[at["Level"]]
            if runs and runs[-1][0] == hall:
                runs[-1][2] = level
            else:
                runs.append([hall, level, level])
        gates = _join([f"level{'' if a == b else 's'} {a if a == b else f'{a} to {b}'} "
                       f"need{'s' if a == b else ''} Town Hall {hall}" for hall, a, b in runs])
        paras.append(
            f"Taking it from level 1 to {last[at['Level']]} costs {bill} in total and "
            f"{clock} of upgrade time: {gates}. A Guardian cannot defend while it is "
            f"upgrading, so for those {clock} the village needs a different one on guard.")
    return [{"id": "at-a-glance", "h": "What the numbers say",
             "body": "".join(f"<p>{p}</p>" for p in paras)}]


def derived_facts(collection: str, entry: dict) -> list[dict] | None:
    """An opening section written from one entry's own stat block and tables."""
    if collection == "squads":
        return squad_facts(entry)
    if collection == "guardians":
        return guardian_facts(entry)
    quick = entry.get("quick") or {}
    tables = [t for t in (entry.get("tables") or []) if t.get("rows")]
    name = entry["name"]
    kind = _KIND.get(collection, "entry")
    tags = [t["label"] for t in (entry.get("tags") or []) if t.get("label")]

    # --- what it is, and where
    noun = _KIND.get(collection, "entry")
    qualifier = next((quick[k] for k in ("Category", "Rarity", "Role") if quick.get(k)), None)
    if qualifier and str(qualifier).lower() in ("other building", "other", "misc"):
        qualifier = None  # a bucket name, not a description
    if not qualifier:
        qualifier = next((t for t in tags if t.lower() not in (noun, name.lower())), None)
    if collection == "equipment" and quick.get("Hero"):
        opening = f"<strong>{name}</strong> is {_phrase(qualifier, noun)} for the {quick['Hero']}."
    else:
        phrase = _phrase(qualifier, noun)
        place = _PLACE.get(collection, "")
        if place and place.replace(" in the ", "").lower() in phrase.lower():
            place = ""
        article = "an" if phrase[:1].lower() in "aeiou" else "a"
        opening = f"<strong>{name}</strong> is {article} {phrase}{place}."

    # --- when you get it and how far it goes
    unlock_bits = []
    if quick.get("Trained in"):
        unlock_bits.append(f"trained in the {quick['Trained in']}")
    else:
        for key in ("Unlocked at", "Levelled by", "Blacksmith needed", "Town Hall"):
            if not quick.get(key):
                continue
            value = str(quick[key]).strip()
            if name.lower() in value.lower():
                break  # the Town Hall does not unlock at a Town Hall
            if key == "Levelled by":
                unlock_bits.append(f"levelled by {value[0].lower()}{value[1:]}")
            else:
                # Some of these hold a bare number; say what the number counts.
                if value.isdigit():
                    label = _UNLOCK_LABEL.get(collection, key.replace(" needed", ""))
                    value = f"{label} {value}"
                unlock_bits.append(f"unlocked at {value}")
            break
    levels = quick.get("Levels") or quick.get("Max level")
    if levels and str(levels).isdigit() and int(levels) > 1:
        unlock_bits.append(f"upgradeable through {levels} levels")
    reach = _join(unlock_bits)
    first = f"{opening} It is {reach}." if reach else opening

    # --- how it behaves, in the numbers the game gives
    behaviour, extra = [], []
    if quick.get("Housing space"):
        behaviour.append(f"takes {quick['Housing space']} housing space")
    if quick.get("Size"):
        behaviour.append(f"occupies {quick['Size']} tiles")
    if quick.get("Targets"):
        behaviour.append(f"targets {str(quick['Targets']).lower()}")
    if quick.get("Triggers on"):
        behaviour.append(f"triggers on {str(quick['Triggers on']).lower()}")
    if quick.get("Trigger radius"):
        behaviour.append(f"within {singular(quick['Trigger radius'])}")
    span = singular(quick.get("Range") or "")
    if span.lower() in ("melee", "melee range"):
        behaviour.append("attacks at melee range")
    elif span:
        behaviour.append(f"reaches {span}")
    if quick.get("Radius"):
        behaviour.append(f"covers {singular(quick['Radius'])}")
    ability = str(quick.get("Ability") or "").rstrip(".")
    if ability and ability.lower() not in str(entry.get("summary") or "").lower():
        extra.append(f"Its ability {ability[0].lower()}{ability[1:]}.")
    second = f"It {_join(behaviour[:3])}." if behaviour else ""

    # --- what the table adds up to
    growth, money_sentence = [], ""
    for table in tables[:1]:
        for label, keys in (("hitpoints", ("hitpoint",)), ("damage", ("dps", "damage")),
                            ("its effect", ("effect",))):
            index = _column(table, *keys)
            if index is None:
                continue
            span = _span(table, index) or _text_span(table, index) if label == "its effect" else _span(table, index)
            if span:
                low, high = _num(span[0]), _num(span[1])
                if label == "damage" and low is not None and high is not None and low < 0 and high < 0:
                    # A Unicorn's "DPS" column is negative because it heals.
                    growth.append(f"healing from {span[0].lstrip('-')} to {span[1].lstrip('-')} a second")
                else:
                    growth.append(f"{label} from {span[0]} to {span[1]}")
            if len(growth) == 2:
                break
        money, seconds = _totals(table)
        money = {k: v for k, v in money.items() if v > 0}
        if money:
            bill = _join([f"{_fmt(v)} {k}" for k, v in money.items()])
            clock = _fmt_duration(seconds)
            money_sentence = (
                f"Taking one from level 1 to {levels or 'maximum'} costs {bill} in total"
                + (f", and {clock} of build time" if clock else "")
                + "."
            )
    third = f"Across those levels it gains {_join(growth)}." if growth else ""

    lead = " ".join(x for x in (first, second, *extra) if x)
    body = "".join(f"<p>{p}</p>" for p in (lead, third, money_sentence) if p)
    if not body or not tables:
        return None
    return [{"id": "at-a-glance", "h": "What the numbers say", "body": body}]

# --------------------------------------------------------------------------- registry
class Registry:
    """Maps 'collection:slug' and bare slugs to a page URL and label."""

    def __init__(self):
        self.by_key: dict[str, dict] = {}
        # Display name -> page, for the places that only know what a thing is
        # called: a Town Hall's unlock list says "P.E.K.K.A", and slugging that
        # back is one dotted-name convention away from a miss.
        self.by_label: dict[str, dict] = {}
        self.unresolved: list[str] = []

    def add(self, collection: str, slug: str, url: str, label: str):
        record = {"href": url.lstrip("/"), "label": label,
                  "image": artwork(collection, slug)}
        self.by_key[f"{collection}:{slug}"] = record
        self.by_key.setdefault(slug, record)
        self.by_label.setdefault(label, record)

    def resolve(self, ref, origin: str) -> dict | None:
        if isinstance(ref, dict):
            if "href" in ref:
                return {"href": ref["href"].lstrip("/"), "label": ref["label"]}
            ref = ref.get("ref", "")
        if ref in self.by_key:
            return dict(self.by_key[ref])
        self.unresolved.append(f"{origin} -> {ref}")
        return None


# --------------------------------------------------------------------------- page build
GAME_BUILD_TOKEN = "%%GAME_BUILD%%"


@lru_cache(maxsize=1)
def game_build() -> str:
    """The client build the stat tables were read from.

    Prose used to name this version in a string. It drifted: the front page
    claimed 18.350.7 and said the June 2026 content was missing, while every
    table on the same site was printing 18.400.21 and the Ruin Witch had her
    own page. A version a human has to remember to update is a version that
    will be wrong, so prose writes %%GAME_BUILD%% and the build fills it in.
    """
    for name, _ in WIKI_COLLECTIONS:
        version = (load(name).get("source") or {}).get("game_version")
        if version:
            return version
    return "the recorded build"


def section_list(raw_sections, prefix=""):
    out = []
    build = game_build()
    for i, sec in enumerate(raw_sections or []):
        out.append(
            {
                "id": sec.get("id") or slugify(sec["h"]) or f"{prefix}s{i}",
                "h": sec["h"],
                "body": sec["body"].replace(GAME_BUILD_TOKEN, build),
                # Dev notes date each version; nothing else sets this.
                "date_label": sec.get("date_label"),
            }
        )
    return out


def jsonld_breadcrumbs(site, crumbs):
    items = []
    for i, crumb in enumerate(crumbs, start=1):
        item = {"@type": "ListItem", "position": i, "name": crumb["label"]}
        if crumb.get("href") is not None:
            item["item"] = f"{site['base_url']}/{crumb['href'].lstrip('/')}"
        items.append(item)
    return compact_json(
        {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": items}
    )


def jsonld_faq(faq):
    return compact_json(
        {
            "@context": "https://schema.org",
            "@type": "FAQPage",
            "mainEntity": [
                {
                    "@type": "Question",
                    "name": f["q"],
                    "acceptedAnswer": {"@type": "Answer", "text": strip_tags(f["a"])},
                }
                for f in faq
            ],
        }
    )


def jsonld_article(site, page, kind="Article"):
    doc = {
        "@context": "https://schema.org",
        "@type": kind,
        "headline": page["h1"],
        "description": page["description"],
        "url": f"{site['base_url']}{page['url']}",
        "dateModified": page.get("iso_updated", site["iso_updated"]),
        "inLanguage": "en",
        # Reference the single organization and website nodes declared on the
        # homepage. Re-declaring them inline on every page mints ~200 anonymous
        # organisations instead of accumulating weight on one.
        "isPartOf": {"@id": site["website"]["@id"]},
        "publisher": {"@id": site["organization"]["@id"]},
        "about": {"@type": "VideoGame", "name": "Clash of Clans", "publisher": "Supercell"},
    }
    doc["author"] = {"@id": site["organization"]["@id"]}
    if page.get("image"):
        doc["image"] = f"{site['base_url']}/{page['image']['src']}"
    return compact_json(doc)


def jsonld_itemlist(site, groups):
    elements, pos = [], 1
    for group in groups:
        for item in group.get("links", []):
            elements.append(
                {
                    "@type": "ListItem",
                    "position": pos,
                    "name": item["label"],
                    "url": f"{site['base_url']}/{item['href'].lstrip('/')}",
                }
            )
            pos += 1
    return compact_json(
        {"@context": "https://schema.org", "@type": "ItemList", "itemListElement": elements}
    )


# --------------------------------------------------------------------------- main
# Both quote styles. Prose bodies live inside JSON, where double quotes need
# escaping, so hand-written links come out single-quoted while the templates emit
# double. A checker that sees only one style silently passes half the site; that
# is not hypothetical, it reported a wrong internal-link graph for two days.
HREF_RE = re.compile(r"""href=["']([^"'#?]+)["']""")


def verify_links(root: Path) -> list[str]:
    """Resolve every internal href in the published output against the filesystem.

    The registry check catches unresolved refs in the data. This catches the other
    half: links hand-written inside prose bodies, which the registry never sees.
    """
    problems = []
    targets = []
    for pattern in ("wiki/**/*.html", "tutorials/*.html", "news/*.html", "blog/*.html",
                    "patch-notes/*.html", "dev-notes/*.html", "guides/*.html"):
        targets.extend(root.glob(pattern))
    targets.append(root / "index.html")

    for page in targets:
        if not page.exists():
            continue
        markup = page.read_text(encoding="utf-8")
        if markup.count("<a ") != markup.count("</a>"):
            problems.append(f"{page.relative_to(root)}: unbalanced anchor tags")
        for href in HREF_RE.findall(markup):
            if href.startswith(("http", "mailto:", "//", "#")):
                continue
            if href.startswith("/"):
                # server-root link, valid when served but not resolvable on disk
                continue
            dest = (page.parent / href).resolve()
            if dest.is_dir():
                dest = dest / "index.html"
            if not dest.exists():
                problems.append(f"{page.relative_to(root)} -> {href}")
    return problems


def sync_homepage_entity(root: Path, site: dict) -> bool:
    """Rewrite the entity @graph in the hand-written homepage from site.json.

    index.html is not generated, so its JSON-LD was a hand-injected snapshot and
    immediately drifted: the homepage kept declaring an older version of the same
    @id than the 186 generated pages. Two different declarations of one node is
    worse than a missing field, so the block is regenerated on every build and
    divergence is structurally impossible rather than merely noticed.
    """
    index = root / "index.html"
    if not index.exists() or not site.get("organization"):
        return False
    markup = index.read_text(encoding="utf-8")
    graph = compact_json({
        "@context": "https://schema.org",
        "@graph": [site["organization"], site["website"]],
    })
    block = f'<script type="application/ld+json">{graph}</script>'

    pattern = re.compile(
        r'<script type="application/ld\+json">\s*\{"@context":"https://schema\.org","@graph":.*?\}\s*</script>',
        re.S,
    )
    if pattern.search(markup):
        updated = pattern.sub(lambda _: block, markup, count=1)
    else:
        updated = markup.replace('<meta name="description"', block + '\n<meta name="description"', 1)
    if updated != markup:
        index.write_text(updated, encoding="utf-8")
        return True
    return False


# Hand-written pages the generator does not own, but whose entity markup it does.
# Bringing only the JSON-LD under build.py keeps the prose hand-crafted while making
# it impossible for these pages to fall out of the entity graph again.
STATIC_PAGES = [
    ("guides/*.html", "TechArticle"),
    ("privacy.html", "WebPage"),
    ("terms.html", "WebPage"),
    ("refunds.html", "WebPage"),
    ("thanks.html", "WebPage"),
]

ENTITY_GRAPH_RE = re.compile(
    r'<script type="application/ld\+json">\s*\{"@context":"https://schema\.org","@graph":.*?\}\s*</script>\n?',
    re.S,
)


def git_modified(path: Path) -> str | None:
    """Last commit date for a file, which beats mtime because checkouts reset mtime."""
    try:
        out = subprocess.run(
            ["git", "log", "-1", "--format=%cs", "--", str(path)],
            cwd=str(ROOT), capture_output=True, text=True, timeout=10,
        )
        stamp = out.stdout.strip()
        return stamp or None
    except Exception:
        return None


def sync_static_entity(root: Path, site: dict) -> int:
    """Give hand-written pages the entity graph and a page node bound to it.

    The bot guides carried a FAQPage and nothing else: no publisher, no author, no
    isPartOf. They are the only pages on the domain with history and the ones an
    assistant would cite, so every citation was accruing to a page the entity graph
    did not claim. Absence rather than divergence, but on the pages that matter most.
    """
    if not site.get("organization"):
        return 0

    graph = compact_json({
        "@context": "https://schema.org",
        "@graph": [site["organization"], site["website"]],
    })
    graph_block = f'<script type="application/ld+json">{graph}</script>\n'
    updated = 0

    for pattern, node_type in STATIC_PAGES:
        for page in sorted(root.glob(pattern)):
            markup = page.read_text(encoding="utf-8")
            title = re.search(r"<title>(.*?)</title>", markup, re.S)
            desc = re.search(r'<meta name="description" content="([^"]*)"', markup)
            canonical = re.search(r'<link rel="canonical" href="([^"]*)"', markup)
            if not (title and canonical):
                continue

            node = {
                "@context": "https://schema.org",
                "@type": node_type,
                "@id": canonical.group(1) + "#page",
                "headline": html.unescape(title.group(1).strip()),
                "url": canonical.group(1),
                "isPartOf": {"@id": site["website"]["@id"]},
                "publisher": {"@id": site["organization"]["@id"]},
                "inLanguage": "en",
                "dateModified": git_modified(page) or site["iso_updated"],
            }
            if desc:
                node["description"] = html.unescape(desc.group(1).strip())
            if node_type == "TechArticle":
                node["author"] = {"@id": site["organization"]["@id"]}
                node["about"] = {"@type": "VideoGame", "name": "Clash of Clans", "publisher": "Supercell"}

            page_block = f'<script type="application/ld+json">{compact_json(node)}</script>\n'
            body = ENTITY_GRAPH_RE.sub("", markup)
            body = re.sub(
                r'<script type="application/ld\+json">\s*\{"@context":"https://schema\.org","@type":"(?:TechArticle|WebPage)".*?\}\s*</script>\n?',
                "", body, flags=re.S,
            )
            anchor = '<link rel="canonical"'
            idx = body.find(anchor)
            if idx == -1:
                continue
            rebuilt = body[:idx] + graph_block + page_block + body[idx:]
            if rebuilt != markup:
                page.write_text(rebuilt, encoding="utf-8")
                updated += 1
    return updated


CALCULATOR_URL = "/tools/upgrade-calculator/"

# What the bot can actually raid for. A page whose upgrades are paid in ore or
# Capital Gold gets the plain line instead of a number the bot cannot help with.
_FARMABLE = ("Gold", "Elixir", "Dark Elixir", "Builder Gold", "Builder Elixir")


def bot_cta(page: dict) -> dict:
    """The one place a wiki page mentions the product: a single band under the
    article, never inside it. Where the page has a level table, the headline is
    that table's own total, so the pitch is a fact the reader can check."""
    headline = "Short on loot for the next upgrade?"
    for table in page.get("tables") or []:
        if _column(table, "cost") is None:
            continue
        money, _ = _totals(table)
        parts = [f"{_fmt(amount)} {resource}" for resource, amount in money.items()
                 if amount and resource in _FARMABLE]
        if parts and len(parts) == len([a for a in money.values() if a]):
            headline = f"Every level on this page adds up to {_join(parts)}."
        break
    return {
        "headline": headline,
        "body": "Goblins Farm is the farming bot from the people who keep this wiki. "
                "It raids for Gold, Elixir and Dark Elixir while you are away, on "
                "Windows and macOS.",
        "href": "",
        "label": "See how the bot works",
        "where": "wiki",
    }


def calculator_page(site: dict, calc: dict, build: str) -> dict:
    """Everything /tools/upgrade-calculator/ shows before its script runs: the
    newest Town Hall's bill, its breakdown, and the tables of every Town Hall."""
    top = calc["max_th"]
    labels = {g["key"]: g["label"] for g in calc["groups"]}
    has = set(labels)

    def money(value) -> str:
        return f"{value:,}" if value else "\u2014"

    def ore(d) -> str:
        """Shiny, Glowy and Starry in one cell, the way the page's script writes it."""
        parts = [f"{d[4 + i]:,} {name.split()[0]}" for i, name in enumerate(calculator.ORES)
                 if d[4 + i]]
        return " \u00b7 ".join(parts) if parts else "\u2014"

    newest = calculator.bill(calc, top)
    newest_walls = calculator.bill(calc, top, ["walls"])
    whole = calculator.bill(calc, top, from_scratch=True)
    rows = []
    for item in calc["items"]:
        delta = calculator.delta(item, top)
        if any(delta):
            rows.append((delta, item))
    # Same order the page's script uses, so nothing jumps when it takes over.
    rows.sort(key=lambda r: (-calculator.weight(r[0]), -r[0][3]))

    ladder, extras = [], []
    for th in range(2, top + 1):
        b = calculator.bill(calc, th)
        ladder.append({
            "th": th, "href": f"wiki/town-hall/town-hall-{th}.html",
            "gold": money(b["Gold"]), "walls": money(calculator.bill(calc, th, ["walls"])["Gold"]),
            "elixir": money(b["Elixir"]), "dark": money(b["Dark Elixir"]),
            "builder": calculator.fmt_days(b["builder"]), "lab": calculator.fmt_days(b["lab"]),
        })
        pets = calculator.bill(calc, th, ["pets"])
        if pets["Dark Elixir"] or any(b[o] for o in calculator.ORES) or extras:
            extras.append({
                "th": th, "href": f"wiki/town-hall/town-hall-{th}.html",
                "pet_dark": money(pets["Dark Elixir"]),
                "pet_time": calculator.fmt_days(pets["pets"]),
                "shiny": money(b["Shiny Ore"]), "glowy": money(b["Glowy Ore"]),
                "starry": money(b["Starry Ore"]),
            })

    scope = f"Everything new at Town Hall {top}, starting from a maxed Town Hall {top - 1}"
    crew = calculator.fmt_days(-(-newest["builder"] // 5))
    crumbs = [{"label": "Home", "href": ""}, {"label": "Upgrade cost calculator", "href": None}]
    faq = [
        {"q": f"How much does it cost to max Town Hall {top}?",
         "a": f"Everything new at Town Hall {top} comes to {money(newest['Gold'])} Gold, "
              f"{money(newest['Elixir'])} Elixir and {money(newest['Dark Elixir'])} Dark Elixir. "
              f"{money(newest_walls['Gold'])} of that Gold is walls. This is the full price on "
              f"game build {build}, with no Gold Pass or event discount."},
        {"q": f"How long does it take to max Town Hall {top}?",
         "a": f"The upgrade timers add up to {calculator.fmt_days(newest['builder'])} of builder "
              f"time and {calculator.fmt_days(newest['lab'])} in the Laboratory. Five builders "
              f"working without a gap would need at least {crew}; in practice it takes longer, "
              f"because builders wait while you gather the loot."},
    ]
    if "equipment" in has:
        faq.append(
            {"q": "How much ore does it take to max every piece of hero equipment?",
             "a": f"Taking every piece of equipment for every hero to its top level costs "
                  f"{money(whole['Shiny Ore'])} Shiny Ore, {money(whole['Glowy Ore'])} Glowy Ore "
                  f"and {money(whole['Starry Ore'])} Starry Ore on game build {build}. Nobody "
                  f"needs all of it: untick Hero equipment, or read the per-piece rows and add "
                  f"up only the ones you use."})
    if "pets" in has:
        pets_whole = calculator.bill(calc, top, ["pets"], from_scratch=True)
        faq.append(
            {"q": "How much Dark Elixir do the hero pets cost?",
             "a": f"All the pets, from level 1 to their top level, come to "
                  f"{money(pets_whole['Dark Elixir'])} Dark Elixir and "
                  f"{calculator.fmt_days(pets_whole['pets'])} of Pet House time. The Pet House "
                  f"upgrades one pet at a time, so that time cannot be shared out."})
    faq.append(
        {"q": "Where do the numbers come from?",
         "a": "From Supercell's own game files, the same level tables every page of this wiki "
              "shows. Each row of the calculator links to the page it was read from, so any "
              "figure can be checked."})
    also = [name for key, name in (("pets", "pets"), ("equipment", "the ore for hero equipment"))
            if key in has]
    summary = (f"Pick a Town Hall and see what maxing it costs in Gold, Elixir and Dark Elixir, "
               f"and how much builder and Laboratory time it takes"
               f"{', with ' + ' and '.join(also) + ' counted too' if also else ''}. Every number "
               f"is read from game build {build} and links to the wiki page it came from.")
    page = {
        "url": CALCULATOR_URL,
        "section": "tools",
        "tone": "gold",
        "wide": True,
        "hero_title": True,
        "nav_label": "Tools",
        "h1": "Clash of Clans Upgrade Cost Calculator",
        "head_title": f"Clash of Clans Upgrade Cost Calculator | {site['name']}",
        "description": f"What it costs to max every Town Hall in Clash of Clans, up to Town Hall "
                       f"{top}: Gold, Elixir, Dark Elixir, ore, builder time and Laboratory "
                       f"time, read from the game files.",
        "summary": summary,
        "crumbs": crumbs,
        "faq": faq,
        "build": build,
        "calc": calc,
        "calc_json": compact_json(calc).replace("</", "<\\/"),
        "ladder": ladder,
        "extras": extras,
        "has": sorted(has),
        "pieces": sum(1 for i in calc["items"] if i["g"] == "equipment"),
        "default": {
            "gold": money(newest["Gold"]), "elixir": money(newest["Elixir"]),
            "dark": money(newest["Dark Elixir"]),
            "builder": calculator.fmt_days(newest["builder"]),
            "lab": calculator.fmt_days(newest["lab"]), "crew": crew,
            "pets": calculator.fmt_days(newest["pets"]),
            "shiny": money(newest["Shiny Ore"]), "glowy": money(newest["Glowy Ore"]),
            "starry": money(newest["Starry Ore"]),
            "scope": f"{scope}. {len(rows)} upgrades counted.",
            "caption": f"{scope}, largest first",
            "rows": [{"name": item["n"], "href": item["u"], "group": labels[item["g"]],
                      "gold": money(d[0]), "elixir": money(d[1]), "dark": money(d[2]),
                      "ore": ore(d), "time": calculator.fmt_days(d[3])} for d, item in rows],
        },
        "cta": {
            "headline": f"{money(newest['Gold'])} Gold is a lot of raids.",
            "body": "Goblins Farm is the farming bot from the people who keep this wiki. It "
                    "raids for Gold, Elixir and Dark Elixir while you are away, on Windows "
                    "and macOS.",
            "href": "",
            "label": "See how the bot works",
            "where": "calculator",
        },
    }
    page["jsonld"] = [jsonld_breadcrumbs(site, crumbs), jsonld_article(site, page),
                      jsonld_faq(faq)]
    return page


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="report unresolved links and TODO cells")
    args = ap.parse_args()

    site = load("site")
    if not site:
        sys.exit("error: _build/data/site.json missing")
    site.setdefault("todo", "TODO")

    env = Environment(
        loader=FileSystemLoader(str(TPL_DIR)),
        undefined=StrictUndefined,
        trim_blocks=False,
        lstrip_blocks=False,
        autoescape=False,  # bodies are authored HTML fragments
    )
    env.globals["mascot"] = mascot
    env.globals["tone"] = tone
    env.filters["cost"] = cost_cell
    env.filters["singular"] = singular

    registry = Registry()
    written: list[tuple[str, str, str]] = []  # (url, priority, title)
    todo_count = 0

    # ---- pass 1: register every URL so cross-links resolve in any order
    collections: dict[str, dict] = {}
    for name, folder in WIKI_COLLECTIONS:
        data = load(name)
        if not data:
            continue
        collections[name] = {"data": data, "folder": folder}
        registry.add(name, "index", f"/{folder}/", data.get("hub", {}).get("nav_label", name.title()))
        for entry in data.get("entries", []):
            registry.add(name, entry["slug"], f"/{folder}/{entry['slug']}.html", entry["name"])

    tutorials = load("tutorials")
    registry.add("tutorials", "index", "/tutorials/", "Tutorials")
    for entry in tutorials.get("entries", []):
        registry.add("tutorials", entry["slug"], f"/tutorials/{entry['slug']}.html", entry["name"])

    registry.add("wiki", "index", "/wiki/", "The Clash of Clans wiki")

    news = load("news")
    registry.add("news", "index", "/news/", "News")
    for post in news.get("entries", []):
        registry.add("news", post["slug"], f"/news/{post['slug']}.html", post["name"])

    blog = load("blog")
    registry.add("blog", "index", "/blog/", "Blog")
    for post in blog.get("entries", []):
        registry.add("blog", post["slug"], f"/blog/{post['slug']}.html", post["name"])

    patchnotes = load("patchnotes")
    registry.add("patchnotes", "index", "/patch-notes/", "Patch notes")
    for post in patchnotes.get("entries", []):
        registry.add("patchnotes", post["slug"],
                     f"/patch-notes/{post['slug']}.html", post["name"])

    registry.add("tools", "upgrade-calculator", CALCULATOR_URL, "Upgrade cost calculator")

    # The app's own release history, written by _build/devnotes.py from the
    # changelog that ships with it.
    devnotes = load("devnotes")
    registry.add("devnotes", "index", "/dev-notes/", "Dev notes")
    for post in devnotes.get("entries", []):
        registry.add("devnotes", post["slug"],
                     f"/dev-notes/{post['slug']}.html", post["name"])

    # ---- the category rail
    # Every wiki page carries the same list of sections, and the one it belongs
    # to is expanded to its full contents. That is what makes a wiki navigable:
    # from the Dragon you can reach the Balloon without going back up through a
    # hub, which is two page loads for something that should be zero.
    wiki_nav = []
    for name in NAV_ORDER:
        bundle = collections.get(name)
        if not bundle:
            continue
        data, folder = bundle["data"], bundle["folder"]
        hub = data.get("hub", {})
        wiki_nav.append({
            "key": name,
            "label": hub.get("nav_label", name.title()),
            "href": f"{folder}/",
            "tone": tone(name),
            "count": len(data.get("entries", [])),
            "pages": [
                {"label": e["name"], "href": f"{folder}/{e['slug']}.html",
                 "image": artwork(name, e["slug"])}
                for e in data.get("entries", [])
            ],
        })
    env.globals["wiki_nav"] = wiki_nav

    # ---- what the search box searches
    # One record per generated page. Written as a flat array of short keys
    # because it is fetched by every visitor who touches the search field and
    # the field names would otherwise be a third of the file.
    search_records: list[dict] = []

    # hand-written guides, so wiki pages can link across to them
    for guide in site.get("guides", []):
        registry.add("guides", guide["slug"], guide["href"], guide["label"])

    # ---- render helper
    def render(template: str, page: dict, priority: str):
        nonlocal todo_count
        for key, default in (
            ("section", "wiki"), ("wide", False), ("og_type", "article"), ("banner", None),
            ("unlocks", None), ("strip", None), ("gear", None), ("mascot", None),
            ("mentions", None),
            ("tags", None), ("crumbs", None), ("byline", None), ("jsonld", []),
            ("related", None), ("show_tool_note", False), ("quick", None),
            ("sections", []), ("tables", None), ("faq", None), ("groups", []),
            ("intro", None), ("steps", None), ("steps_heading", "Step by step"),
            ("sources", None), ("author", None), ("source", None),
            ("has_todo", False), ("stat_only", False), ("image", None),
            # Which rail entry is lit, what the search index calls this page,
            # and which economy colours its chrome.
            ("nav_key", None), ("nav_label", None), ("tone", "slate"),
            ("hero_title", False), ("count", None), ("quick_wordy", False),
            ("groups_first", False), ("facts", None), ("feed", None), ("summary", ""),
            ("gallery", None), ("cta", None),
        ):
            page.setdefault(key, default)
        if page["section"] == "wiki" and page["cta"] is None:
            page["cta"] = bot_cta(page)
        # Declare the organization and website nodes on every page, keyed by a
        # stable @id that Article.publisher references. Consumers process pages
        # independently, so a bare @id reference would leave publisher dangling and
        # cost the name and logo that Article rich results expect; an identical @id
        # on every page is what merges them into one entity.
        if site.get("organization") and site.get("website"):
            page["jsonld"] = [
                compact_json({
                    "@context": "https://schema.org",
                    "@graph": [site["organization"], site["website"]],
                })
            ] + list(page.get("jsonld") or [])

        for group in page["groups"]:
            group.setdefault("blurb", None)
            group.setdefault("style", "cards")
            group.setdefault("links", [])
            for link in group["links"]:
                link.setdefault("blurb", "")
                link.setdefault("image", None)
                link.setdefault("mosaic", None)
                link.setdefault("tone", page["tone"])
                link.setdefault("count", None)
        if page.get("byline") is None and page["section"] in ("wiki", "tutorials"):
            page["byline"] = site["default_byline"]
        page.setdefault("iso_updated", site["iso_updated"])
        page.setdefault("updated", site["updated"])
        page.setdefault("description", page.get("summary", "")[:300])
        if "head_title" not in page:
            base = page["h1"]
            branded = f"{base} | {site['name']}"
            page["head_title"] = branded if len(branded) <= 60 else base
        page["head_title"] = trim_title(page["head_title"], site["name"])
        out_path = ROOT / page["url"].lstrip("/")
        if page["url"].endswith("/"):
            out_path = out_path / "index.html"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        markup = env.get_template(template).render(site=site, page=page, rel=rel_prefix(page["url"]))
        out_path.write_text(markup, encoding="utf-8")
        todo_count += markup.count(f'class="todo"')
        written.append((page["url"], priority, page["h1"]))
        search_records.append({
            # The h1 carries an SEO suffix ("Dragon — Clash of Clans") that is
            # dead weight in a result row where every row is a Clash of Clans
            # page. The disambiguating suffixes -- (Builder Base), (Clan
            # Capital) -- are not, so only this one comes off.
            "t": page["h1"].replace(" \u2014 Clash of Clans", ""),
            "u": page["url"],
            "s": page.get("nav_label") or page["section"].title(),
            "o": page.get("tone") or "slate",
            "i": (page["image"] or {}).get("src", "") if page.get("image") else "",
            "b": clip(strip_tags(page.get("summary") or page["description"]), 110),
        })

    # Which pieces of equipment belong to which hero. The equipment pages say so
    # in their quick facts; the hero pages had no way back.
    gear_by_hero = {}
    gear_bundle = collections.get("equipment")
    for gear in (gear_bundle or {}).get("data", {}).get("entries", []):
        owner = (gear.get("quick") or {}).get("Hero")
        if owner:
            gear_by_hero.setdefault(owner, []).append(gear["slug"])

    def mentioned(entry, url):
        """The units and buildings a prose page actually talks about, as pictures.

        The mechanics and tutorial pages are the ones with no subject of their
        own -- they are about an idea, not a thing -- so they had no way to show
        anything. But they are full of references: funnelling names the Giant and
        the Wizard, loot mechanics names the storages and the collectors. Reading
        those out of the prose and showing them illustrates the page with the
        game's own art and links where the reader is likely to want to go next.

        Longest names are matched first and their span is then masked, so "Bomb
        Tower" is not also counted as a "Bomb", and order follows the prose rather
        than the alphabet.
        """
        bodies = [s["body"] for s in entry.get("sections", [])]
        bodies += [f"{s.get('h', '')} {s.get('body', '')}" for s in entry.get("steps", [])]
        text = strip_tags(" ".join(bodies))
        haystack = " " + text.lower() + " "
        taken = bytearray(len(haystack))
        found = []
        for label in sorted(registry.by_label, key=len, reverse=True):
            if len(label) < 4 or label == entry.get("name"):
                continue
            for match in re.finditer(r"(?<![a-z])" + re.escape(label.lower()) + r"e?s?(?![a-z])",
                                     haystack):
                if any(taken[match.start():match.end()]):
                    continue
                taken[match.start():match.end()] = b"\x01" * (match.end() - match.start())
                found.append((match.start(), label))
                break
        seen = set()
        out = []
        for _at, label in sorted(found):
            record = registry.by_label[label]
            # Only things with a picture of their own. Hub pages and other prose
            # match too -- "troops", "heroes", "base building principles" -- and
            # a row of drawn emblems is not an illustration; those references
            # belong in Keep reading, where they already are.
            if not (record.get("image") or {}).get("photo"):
                continue
            if record["href"] in seen or record["href"] == url.lstrip("/"):
                continue
            seen.add(record["href"])
            out.append(record)
        # Three is the point where it reads as an illustrated row rather than one
        # stray card: several pages talk in general terms and name nothing.
        return out[:12] if len(out) >= 3 else []

    def unlock_cards(registry, names):
        """What a Town Hall level first makes available, as linked pictures.

        A one-column table of building names is a list pretending to be a table,
        and it is the one place on these pages where the reader would rather see
        the thing. Names that have no page of their own -- hero altars, the odd
        seasonal building -- are dropped quietly rather than counted as broken
        links, because nothing here authored a reference to them.
        """
        out = []
        for name in names:
            hit = registry.by_label.get(name)
            if hit:
                out.append(hit)
        return out

    def resolve_related(entry, origin):
        out = []
        for ref in entry.get("related", []):
            hit = registry.resolve(ref, origin)
            if hit:
                out.append(hit)
        return out

    def quick_links(entry, related):
        """Pages an entry's quick facts already name, as links.

        "Trained in: Dark Barracks", "Hero: Archer Queen", "Unlocked at: Town
        Hall 4" are all references to other pages written as plain values, and a
        reader who wants the Dark Barracks has to go and find it. Matching is on
        the exact display name, so a value that happens to read like a page title
        is the only thing that links -- "Ground only" and "3x3" match nothing.
        """
        seen = {r["href"] for r in related}
        out = []
        for value in (entry.get("quick") or {}).values():
            hit = registry.by_label.get(value) if isinstance(value, str) else None
            if hit and hit["href"] not in seen and hit["label"] != entry["name"]:
                seen.add(hit["href"])
                out.append(hit)
        return out

    # ---- pass 2: wiki entries + section hubs
    wiki_groups = []
    for name, folder in WIKI_COLLECTIONS:
        bundle = collections.get(name)
        if not bundle:
            continue
        data, folder = bundle["data"], bundle["folder"]
        hub = data.get("hub", {})
        entries = data.get("entries", [])

        for entry in entries:
            url = f"/{folder}/{entry['slug']}.html"
            # A page with nothing written on it opens with what its own numbers
            # say, rather than with a note apologising for the absence.
            derived = (None if entry.get("has_prose", True)
                       else derived_facts(name, entry))
            if not derived and name == "capital_districts":
                derived = district_context(entries, entry)
            crumbs = [
                {"label": "Home", "href": ""},
                {"label": "Wiki", "href": "wiki/"},
                {"label": hub.get("nav_label", name.title()), "href": f"{folder}/"},
                {"label": entry["name"], "href": None},
            ]
            page = {
                "url": url,
                "section": "wiki",
                "h1": entry.get("h1", entry["name"]),
                "head_title": entry.get(
                    "head_title", f"{entry['name']} — Clash of Clans Wiki | {site['name']}"
                ),
                "description": entry["description"],
                "summary": entry["summary"],
                "quick": entry.get("quick"),
                "tags": entry.get("tags"),
                "sections": section_list(entry.get("sections") or derived),
                "tables": entry.get("tables"),
                "faq": entry.get("faq"),
                "related": (lambda r: quick_links(entry, r) + r)(resolve_related(entry, url)),
                "crumbs": crumbs,
                "image": artwork(name, entry["slug"]),
                "banner": banner(MECHANIC_BANNERS[entry["slug"]])
                if name == "mechanics" and entry["slug"] in MECHANIC_BANNERS else None,
                "strip": level_strip(name, entry),
                "unlocks": unlock_cards(registry, entry.get("unlocks", [])),
                "mentions": mentioned(entry, url) if name == "mechanics" else [],
                # Same for the tutorials, which are built further down.
                "gear": [registry.by_key[f"equipment:{g}"]
                         for g in gear_by_hero.get(entry["name"], [])
                         if f"equipment:{g}" in registry.by_key] if name == "heroes" else [],
                "show_tool_note": entry.get("show_tool_note", False),
                "iso_updated": entry.get("iso_updated", site["iso_updated"]),
                # entry-level source wins: hand-written collections carry no
                # collection source, but individual pages may embed generated tables.
                "source": entry.get("source") or data.get("source"),
                "has_todo": any(
                    site["todo"] in row
                    for tbl in entry.get("tables", [])
                    for row in tbl["rows"]
                ) or site["todo"] in (entry.get("quick") or {}).values(),
                "stat_only": not entry.get("has_prose", True) and not derived,
                "nav_key": name,
                "nav_label": hub.get("nav_label", name.title()),
                "tone": tone(name),
                # A stat block is a two-column table of short values. The
                # mechanics pages answer their quick facts in sentences, and a
                # sentence right-aligned against its label is ragged on the
                # wrong edge, so those stack instead.
                "quick_wordy": any(
                    len(str(v)) > 30 for v in (entry.get("quick") or {}).values()
                ),
            }
            page["jsonld"] = [
                jsonld_breadcrumbs(site, crumbs),
                jsonld_article(site, page),
            ] + ([jsonld_faq(entry["faq"])] if entry.get("faq") else [])
            render("entry.html.j2", page, entry.get("priority", "0.6"))

        # section hub
        hub_items = [
            {
                "href": f"{folder}/{e['slug']}.html",
                "label": e["name"],
                "blurb": clip(e.get("blurb", e["description"]), 120),
                "image": artwork(name, e["slug"]),
            }
            for e in entries
        ]
        groups = hub.get("groups")
        if groups:
            built_groups = []
            for g in groups:
                # The data layer lists troops in the order the game unlocks them,
                # so follow the group's own order rather than re-imposing the
                # alphabet that `entries` happens to be in.
                rank = {label: i for i, label in enumerate(g["members"])}
                items = sorted((i for i in hub_items if i["label"] in rank),
                               key=lambda i: rank[i["label"]])
                built_groups.append(
                    {
                        "id": slugify(g["h"]),
                        "h": g["h"],
                        "blurb": g.get("blurb"),
                        "style": g.get("style", "cards"),
                        "links": items,
                    }
                )
            listed = {i["label"] for g in built_groups for i in g["links"]}
            leftovers = [i for i in hub_items if i["label"] not in listed]
            if leftovers:
                built_groups.append(
                    {"id": "more", "h": "Also in this section", "style": "list", "links": leftovers}
                )
        else:
            built_groups = [
                {"id": "all", "h": hub.get("list_heading", "All pages"), "style": "cards", "links": hub_items}
            ]

        hub_url = f"/{folder}/"
        crumbs = [
            {"label": "Home", "href": ""},
            {"label": "Wiki", "href": "wiki/"},
            {"label": hub.get("nav_label", name.title()), "href": None},
        ]
        hub_page = {
            "url": hub_url,
            "section": "wiki",
            "banner": banner(name),
            "mascot": section_mascot(name),
            "h1": hub.get("h1", hub.get("nav_label", name.title())),
            "head_title": hub.get("head_title", f"{hub.get('h1', name.title())} | {site['name']}"),
            "description": hub.get("description", ""),
            "summary": hub.get("summary", ""),
            "sections": section_list(hub.get("sections")),
            "groups": built_groups,
            "faq": hub.get("faq"),
            "related": resolve_related(hub, hub_url),
            "crumbs": crumbs,
            "wide": True,
            "og_type": "website",
            "source": data.get("source"),
            "nav_key": name,
            "nav_label": hub.get("nav_label", name.title()),
            "tone": tone(name),
            "hero_title": True,
            "count": len(entries),
        }
        hub_page["jsonld"] = [
            jsonld_breadcrumbs(site, crumbs),
            jsonld_itemlist(site, built_groups),
        ] + ([jsonld_faq(hub["faq"])] if hub.get("faq") else [])
        render("hub.html.j2", hub_page, hub.get("priority", "0.8"))

        wiki_groups.append(
            {
                "h": hub.get("nav_label", name.title()),
                "blurb": hub.get("summary", ""),
                "href": f"{folder}/",
                "count": len(entries),
                # The wiki's own front page is a row of doors, not a list of
                # links: each one shows four things from behind it.
                "mosaic": mosaic(name, entries),
                "tone": tone(name),
            }
        )

    # ---- tutorials
    for entry in tutorials.get("entries", []):
        url = f"/tutorials/{entry['slug']}.html"
        crumbs = [
            {"label": "Home", "href": ""},
            {"label": "Tutorials", "href": "tutorials/"},
            {"label": entry["name"], "href": None},
        ]
        page = {
            "url": url,
            "section": "tutorials",
            "banner": banner("tutorials"),
            "h1": entry.get("h1", entry["name"]),
            "head_title": entry.get("head_title", f"{entry['name']} | {site['name']}"),
            "description": entry["description"],
            "summary": entry["summary"],
            "quick": entry.get("quick"),
            "tags": entry.get("tags"),
            "intro": entry.get("intro"),
            "steps": entry.get("steps"),
            "steps_heading": entry.get("steps_heading", "Step by step"),
            "sections": section_list(entry.get("sections")),
            "faq": entry.get("faq"),
            "related": resolve_related(entry, url),
            "crumbs": crumbs,
            "mentions": mentioned(entry, url),
            "show_tool_note": entry.get("show_tool_note", False),
        }
        kind = "HowTo" if entry.get("steps") else "Article"
        page["jsonld"] = [jsonld_breadcrumbs(site, crumbs), jsonld_article(site, page, kind)] + (
            [jsonld_faq(entry["faq"])] if entry.get("faq") else []
        )
        render("tutorial.html.j2", page, entry.get("priority", "0.7"))

    # ---- tools: the upgrade cost calculator, computed from the tables above
    calc = calculator.build(collections)
    if calc["max_th"] >= 2:
        render("calculator.html.j2", calculator_page(site, calc, game_build()), "0.8")

    if tutorials:
        hub = tutorials.get("hub", {})
        items = [
            {
                "href": f"tutorials/{e['slug']}.html",
                "label": e["name"],
                "blurb": e.get("blurb", e["description"])[:130],
            }
            for e in tutorials.get("entries", [])
        ]
        built_groups = []
        for g in hub.get("groups", []):
            built_groups.append(
                {
                    "id": slugify(g["h"]),
                    "h": g["h"],
                    "blurb": g.get("blurb"),
                    "style": g.get("style", "cards"),
                    "links": [i for i in items if i["label"] in g["members"]],
                }
            )
        listed = {i["label"] for g in built_groups for i in g["links"]}
        leftovers = [i for i in items if i["label"] not in listed]
        if leftovers:
            built_groups.append({"id": "more", "h": "More tutorials", "style": "cards", "links": leftovers})
        crumbs = [{"label": "Home", "href": ""}, {"label": "Tutorials", "href": None}]
        hub_page = {
            "url": "/tutorials/",
            "section": "tutorials",
            "banner": banner("tutorials"),
            "hero_title": True,
            "nav_label": "Walkthroughs",
            "mascot": section_mascot("tutorials"),
            "h1": hub.get("h1", "Clash of Clans Tutorials"),
            "head_title": hub.get("head_title", f"Clash of Clans Tutorials | {site['name']}"),
            "description": hub.get("description", ""),
            "summary": hub.get("summary", ""),
            "sections": section_list(hub.get("sections")),
            "groups": built_groups,
            "faq": hub.get("faq"),
            "related": resolve_related(hub, "/tutorials/"),
            "crumbs": crumbs,
            "wide": True,
            "og_type": "website",
            "source": data.get("source"),
        }
        hub_page["jsonld"] = [
            jsonld_breadcrumbs(site, crumbs),
            jsonld_itemlist(site, built_groups),
        ]
        render("hub.html.j2", hub_page, "0.9")

    # ---- dated post sections: /news/ (update coverage) and /blog/ (evergreen
    # strategy). Same renderer, same feed, same schema; two separate hubs so the
    # timely material and the evergreen material do not bury each other.
    post_counts = {}
    for key, data, folder, default_h1, article_type in (
        ("news", news, "news", "Clash of Clans News", "NewsArticle"),
        ("blog", blog, "blog", "Clash of Clans Blog", "BlogPosting"),
        # What each client build changed in the files. Its own hub and feed so
        # somebody who only wants to know when the numbers moved can follow that
        # and nothing else.
        ("patchnotes", patchnotes, "patch-notes", "Clash of Clans Patch Notes", "NewsArticle"),
        # What each version of the app changed. About the bot, not the game.
        ("devnotes", devnotes, "dev-notes", "Goblins Farm Dev Notes", "Article"),
    ):
        if not data:
            continue
        hub = data.get("hub", {})
        feed_meta = {"folder": folder,
                     "title": hub.get("feed_title",
                                      default_h1.replace("Clash of Clans ", "")),
                     "description": hub.get("description")
                     or site.get(f"{key}_description", "")}
        # Dev notes have their own skin: the same data, drawn as a timeline.
        own_skin = key == "devnotes"
        posts_meta = []
        for post in data.get("entries", []):
            url = f"/{folder}/{post['slug']}.html"
            crumbs = [
                {"label": "Home", "href": ""},
                {"label": SECTION_CRUMB.get(key, default_h1.split()[-1]), "href": f"{folder}/"},
                {"label": post["name"], "href": None},
            ]
            page = {
                "url": url,
                "section": key,
                "banner": banner(post.get("banner", key)),
                "h1": post.get("h1", post["name"]),
                "head_title": post.get("head_title", f"{post['name']} | {site['name']}"),
                "description": post["description"],
                "summary": post["summary"],
                "updated": post["date_label"],
                "byline": post.get("byline"),
                "tags": post.get("tags"),
                "sections": section_list(post.get("sections")),
                "faq": post.get("faq"),
                "sources": post.get("sources"),
                "related": resolve_related(post, url),
                "crumbs": crumbs,
                "iso_updated": post["date"],
                "feed": feed_meta,
            }
            page["jsonld"] = [
                jsonld_breadcrumbs(site, crumbs),
                jsonld_article(site, page, article_type),
            ] + ([jsonld_faq(post["faq"])] if post.get("faq") else [])
            render("devnotes_post.html.j2" if own_skin else "news_post.html.j2",
                   page, post.get("priority", "0.6"))
            posts_meta.append(
                {
                    "title": post["name"],
                    "url": url,
                    "description": post["description"],
                    "date": post["date"],
                    "date_label": post["date_label"],
                    "summary": post.get("summary"),
                    "series": post.get("series"), "span": post.get("span"),
                    "rfc822": format_datetime(
                        datetime.fromisoformat(post["date"]).replace(tzinfo=timezone.utc)
                    ),
                }
            )

        posts_meta.sort(key=lambda p: p["date"], reverse=True)
        crumbs = [{"label": "Home", "href": ""},
                  {"label": SECTION_CRUMB.get(key, default_h1.split()[-1]), "href": None}]
        items = [
            {"href": p["url"].lstrip("/"), "label": p["title"],
             "blurb": f"{p['date_label']} — {clip(p['description'], 120)}",
             "date_label": p["date_label"], "summary": p["summary"],
             "series": p["series"], "span": p["span"]}
            for p in posts_meta
        ]
        hub_page = {
            "url": f"/{folder}/",
            "section": key,
            "banner": banner(key),
            "hero_title": True,
            "nav_label": hub.get("nav_label"),
            "mascot": section_mascot(key),
            "h1": hub.get("h1", default_h1),
            "head_title": hub.get("head_title", f"{default_h1} | {site['name']}"),
            "description": hub.get("description", site.get(f"{key}_description", "")),
            "summary": hub.get("summary", ""),
            "sections": section_list(hub.get("sections")),
            "groups": [{"id": "latest", "h": "Latest", "style": "cards", "links": items}]
            if items
            else [],
            "faq": hub.get("faq"),
            "related": resolve_related(hub, f"/{folder}/"),
            "crumbs": crumbs,
            "og_type": "website",
            "feed": feed_meta,
        }
        hub_page["jsonld"] = [jsonld_breadcrumbs(site, crumbs)] + (
            [jsonld_faq(hub["faq"])] if hub.get("faq") else []
        )
        if hub.get("updated"):
            hub_page["updated"] = hub["updated"]
        if own_skin:
            hub_page["timeline"] = hub["timeline"]
        render("devnotes_hub.html.j2" if own_skin else "hub.html.j2",
               hub_page, hub.get("priority", "0.8"))

        # Each dated section gets its own channel. The template used to name
        # /news/ in every one of them, so the blog's feed advertised itself as
        # the news feed and linked to the wrong index.
        feed = env.get_template("feed.xml.j2").render(
            site=site, posts=posts_meta, feed=feed_meta)
        (ROOT / folder).mkdir(exist_ok=True)
        (ROOT / folder / "feed.xml").write_text(feed, encoding="utf-8")
        post_counts[key] = len(posts_meta)

    # ---- top-level wiki hub
    wiki = load("wiki")
    crumbs = [{"label": "Home", "href": ""}, {"label": "Wiki", "href": None}]
    groups = [
        {
            "id": "sections",
            "h": wiki.get("list_heading", "Browse the wiki"),
            "style": "cards",
            "links": [
                {"href": g["href"], "label": g["h"], "mosaic": g["mosaic"],
                 "tone": g["tone"], "count": g["count"],
                 "blurb": clip(g["blurb"], 120)}
                for g in wiki_groups
            ],
        }
    ]
    for extra in wiki.get("groups", []):
        groups.append(
            {
                "id": slugify(extra["h"]),
                "h": extra["h"],
                "blurb": extra.get("blurb"),
                "style": extra.get("style", "list"),
                "links": [
                    {**(registry.resolve(m, "/wiki/") or {"href": "", "label": m}), "blurb": ""}
                    for m in extra["members"]
                ],
            }
        )
    wiki_page = {
        "url": "/wiki/",
        "section": "wiki",
        "banner": banner("wiki"),
        "mascot": section_mascot("wiki"),
        "h1": wiki.get("h1", "Clash of Clans Wiki"),
        "head_title": wiki.get("head_title", f"Clash of Clans Wiki | {site['name']}"),
        "description": wiki.get("description", ""),
        "summary": wiki.get("summary", ""),
        "sections": section_list(wiki.get("sections")),
        "groups": groups,
        "faq": wiki.get("faq"),
        "related": resolve_related(wiki, "/wiki/"),
        "crumbs": crumbs,
        "wide": True,
        "og_type": "website",
        "nav_label": "The Clash of Clans reference",
        "tone": "gold",
        "hero_title": True,
        # The doors first, the explanation of how the pages are built second.
        "groups_first": True,
        "facts": {
            "Pages": f"{len(written) + 1:,}",
            "Sections": str(len(wiki_groups)),
            "Game build": next(
                (c["data"]["source"]["game_version"] for c in collections.values()
                 if (c["data"].get("source") or {}).get("game_version")), None
            ) or "—",
            "Updated": site["updated"],
            "Price": "Free, no account",
        },
    }
    wiki_page["jsonld"] = [jsonld_breadcrumbs(site, crumbs), jsonld_itemlist(site, groups)]
    render("hub.html.j2", wiki_page, "0.9")

    # ---- sitemap
    urls = [(u, p) for u, p in STATIC_URLS]
    urls += [(g["href"], g.get("priority", "0.7")) for g in site.get("guides", [])]
    urls += [(u, p) for u, p, _ in written]
    seen, lines = set(), []
    for url, priority in urls:
        loc = f"{site['base_url']}/{url.lstrip('/')}" if url != "/" else f"{site['base_url']}/"
        if loc in seen:
            continue
        seen.add(loc)
        lines.append(
            f"  <url><loc>{loc}</loc><lastmod>{site['iso_updated']}</lastmod>"
            f"<priority>{priority}</priority></url>"
        )
    (ROOT / "assets" / "search-index.json").write_text(
        compact_json(search_records), encoding="utf-8"
    )

    (ROOT / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(lines)
        + "\n</urlset>\n",
        encoding="utf-8",
    )

    # ---- llms.txt
    def bullet(url, label):
        return f"- [{label}]({site['base_url']}/{url.lstrip('/')})"

    llms = [f"# {site['name']}", "", f"> {site['llms_summary']}", "", site["llms_note"], ""]
    llms += ["## Clash of Clans wiki", bullet("/wiki/", "Wiki index")]
    for group in wiki_groups:
        llms.append(bullet(group["href"], f"{group['h']} ({group['count']} pages)"))
    if calc["max_th"] >= 2:
        llms += ["", "## Tools",
                 bullet(CALCULATOR_URL, "Upgrade cost calculator: Gold, Elixir, Dark Elixir "
                        "and builder time to max each Town Hall")]
    llms += ["", "## Open data",
             "- [Clash of Clans stats as JSON](https://github.com/GoblinsFarm/clash-of-clans-data): "
             "every level table on this wiki, generated by _build/export_open_data.py"]
    llms += ["", "## Tutorials", bullet("/tutorials/", "Tutorial index")]
    for entry in tutorials.get("entries", [])[:14]:
        llms.append(bullet(f"/tutorials/{entry['slug']}.html", entry["name"]))
    llms += ["", "## News", bullet("/news/", "News index"), bullet("/news/feed.xml", "RSS feed")]
    if blog.get("entries"):
        llms += ["", "## Blog", bullet("/blog/", "Blog index"), bullet("/blog/feed.xml", "RSS feed")]
        for post in sorted(blog["entries"], key=lambda e: e["date"], reverse=True):
            llms.append(bullet(f"/blog/{post['slug']}.html", post["name"]))
    if patchnotes.get("entries"):
        llms += ["", "## Patch notes",
                 bullet("/patch-notes/", "What each client build changed in the game files"),
                 bullet("/patch-notes/feed.xml", "RSS feed")]
        for post in sorted(patchnotes["entries"], key=lambda e: e["date"], reverse=True):
            llms.append(bullet(f"/patch-notes/{post['slug']}.html", post["name"]))
    if devnotes.get("entries"):
        llms += ["", "## Dev notes",
                 bullet("/dev-notes/", "Every release of the Goblins Farm app and what it changed"),
                 bullet("/dev-notes/feed.xml", "RSS feed")]
        for post in sorted(devnotes["entries"], key=lambda e: e["date"], reverse=True):
            llms.append(bullet(f"/dev-notes/{post['slug']}.html", post["name"]))
    llms += ["", "## Bot guides"]
    for guide in site.get("guides", []):
        llms.append(bullet(guide["href"], guide["label"]))
    llms += ["", "## Product", bullet("/#pricing", "Pricing"), bullet("/#download", "Download"), ""]
    (ROOT / "llms.txt").write_text("\n".join(llms), encoding="utf-8")

    # ---- prune stale output
    # Entries removed from the data (an event unit newly excluded, a renamed slug)
    # otherwise leave their old HTML on disk, where it deploys as an orphan page:
    # live, thin, zero inbound links and absent from the sitemap.
    kept = {(ROOT / u.lstrip("/")).resolve() for u, _, _ in written}
    kept |= {(ROOT / u.lstrip("/") / "index.html").resolve() for u, _, _ in written if u.endswith("/")}
    pruned = []
    for section in ("wiki", "tutorials", "news", "blog", "patchnotes", "dev-notes"):
        for stale in (ROOT / section).rglob("*.html"):
            if stale.resolve() not in kept:
                stale.unlink()
                pruned.append(str(stale.relative_to(ROOT)))
    for section in ("wiki", "tutorials", "news", "blog", "patchnotes", "dev-notes"):
        for d in sorted((ROOT / section).rglob("*"), reverse=True):
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()

    # ---- report
    print(f"built {len(written)} pages")
    if pruned:
        print(f"  pruned        : {len(pruned)} stale page(s)")
        for x in pruned[:10]:
            print(f"      - {x}")
    print(f"  wiki sections : {len(wiki_groups)}")
    print(f"  tutorials     : {len(tutorials.get('entries', []))}")
    print(f"  news posts    : {post_counts.get('news', 0)}")
    print(f"  blog posts    : {post_counts.get('blog', 0)}")
    print(f"  patch notes   : {post_counts.get('patchnotes', 0)}")
    print(f"  dev notes     : {post_counts.get('devnotes', 0)}")
    print(f"  sitemap urls  : {len(seen)}")
    print(f"  TODO cells    : {todo_count}")
    static_synced = sync_static_entity(ROOT, site)
    if static_synced:
        print(f"  entity-bound  : {static_synced} hand-written page(s)")

    if sync_homepage_entity(ROOT, site):
        print("  homepage entity graph resynced from site.json")

    link_problems = verify_links(ROOT)
    print(f"  broken links  : {len(link_problems)}")
    for problem in link_problems[:10]:
        print(f"      ! {problem}")

    if registry.unresolved:
        print(f"\n{len(registry.unresolved)} unresolved link(s):")
        for item in sorted(set(registry.unresolved)):
            print(f"  ! {item}")
        if args.check:
            return 1
    if link_problems and args.check:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
