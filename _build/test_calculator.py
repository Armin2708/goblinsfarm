#!/usr/bin/env python3
"""Run: python3 -m unittest _build/test_calculator.py

Checks the calculator against the published tables themselves, summed the slow
way here, so a wrong total cannot agree with itself.
"""
import json
import unittest
from pathlib import Path

import calculator

DATA = Path(__file__).resolve().parent / "data"
FOLDERS = {"buildings": "wiki/buildings", "traps": "wiki/traps", "heroes": "wiki/heroes",
           "troops": "wiki/troops", "spells": "wiki/spells", "townhalls": "wiki/town-hall"}


def load(name):
    return json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))


def entry(name, slug):
    return next(e for e in load(name)["entries"] if e["slug"] == slug)


def number(cell):
    return int(str(cell).split()[0].replace(",", ""))


class Parsing(unittest.TestCase):
    def test_cost(self):
        self.assertEqual(calculator.parse_cost("1,000 Gold"), ("Gold", 1000))
        self.assertEqual(calculator.parse_cost("520,000 Dark Elixir"), ("Dark Elixir", 520000))
        self.assertEqual(calculator.parse_cost("—"), ("", 0))

    def test_cost_without_a_resource_is_not_guessed(self):
        self.assertIsNone(calculator.parse_cost("3,400,000"))
        self.assertIsNone(calculator.parse_cost("0 Gems"))
        self.assertIsNone(calculator.parse_cost("TODO"))

    def test_seconds(self):
        self.assertEqual(calculator.parse_seconds("1 d 12 h"), 129600)
        self.assertEqual(calculator.parse_seconds("15 s"), 15)
        self.assertEqual(calculator.parse_seconds("Instant"), 0)

    def test_days(self):
        self.assertEqual(calculator.fmt_days(129600), "1 d 12 h")
        self.assertEqual(calculator.fmt_days(86400 * 3), "3 d")
        self.assertEqual(calculator.fmt_days(86400 * 2 - 60), "2 d")
        self.assertEqual(calculator.fmt_days(0), "—")


class AgainstThePublishedTables(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload = calculator.build(
            {name: {"data": load(name), "folder": folder} for name, folder in FOLDERS.items()})
        cls.items = {i["n"]: i for i in cls.payload["items"]}

    def test_reaches_the_newest_town_hall(self):
        self.assertEqual(self.payload["max_th"], len(load("townhalls")["entries"]))

    def test_archer_tower_at_town_hall_2(self):
        tower = entry("buildings", "archer-tower")
        rows = [r for r in tower["tables"][0]["rows"] if r[5] == "2"]
        each = sum(number(r[3]) for r in rows)
        placed = int(dict(tower["tables"][1]["rows"])["TH2"])
        self.assertEqual(self.items["Archer Tower"]["c"][1][0], each * placed)
        self.assertEqual(self.items["Archer Tower"]["c"][0], [0, 0, 0, 0], "not placeable at TH1")

    def test_every_archer_tower_level_times_every_tower(self):
        tower = entry("buildings", "archer-tower")
        each = sum(number(r[3]) for r in tower["tables"][0]["rows"])
        placed = int(tower["tables"][1]["rows"][-1][1])
        self.assertEqual(self.items["Archer Tower"]["c"][-1][0], each * placed)

    def test_walls_are_their_own_group(self):
        wall = entry("buildings", "wall")
        each = sum(number(r[3]) for r in wall["tables"][0]["rows"])
        placed = int(wall["tables"][1]["rows"][-1][1])
        self.assertEqual(self.items["Wall"]["g"], "walls")
        self.assertEqual(self.items["Wall"]["c"][-1][0], each * placed)

    def test_a_hero_is_billed_once_in_dark_elixir(self):
        king = entry("heroes", "barbarian-king")
        rows = [r for r in king["tables"][0]["rows"] if r[3] != "—" and int(r[5]) <= 9]
        self.assertEqual(self.items["Barbarian King"]["c"][8][2], sum(number(r[3]) for r in rows))
        self.assertEqual(self.items["Barbarian King"]["c"][8][0], 0)

    def test_research_time_lands_in_the_laboratory_queue(self):
        only = calculator.bill(self.payload, self.payload["max_th"], ["troops"], from_scratch=True)
        self.assertGreater(only["lab"], 0)
        self.assertEqual(only["builder"], 0)

    def test_town_hall_upgrade_is_counted_once(self):
        th3 = entry("townhalls", "town-hall-3")
        got = calculator.bill(self.payload, 3, ["townhall"])
        self.assertEqual(got["Gold"], number(th3["quick"]["Upgrade cost"]))

    def test_the_levels_add_up_to_the_whole(self):
        top = self.payload["max_th"]
        whole = calculator.bill(self.payload, top, from_scratch=True)
        parts = [calculator.bill(self.payload, th) for th in range(1, top + 1)]
        for key in whole:
            self.assertEqual(sum(p[key] for p in parts), whole[key], key)

    def test_totals_never_go_down(self):
        for item in self.payload["items"]:
            for before, after in zip(item["c"], item["c"][1:]):
                for a, b in zip(before, after):
                    self.assertLessEqual(a, b, item["n"])

    def test_super_troops_cost_nothing_and_are_left_out(self):
        self.assertNotIn("Super Barbarian", self.items)
        self.assertFalse([s for s in self.payload["skipped"] if s.startswith("Super ")])

    def test_unreadable_costs_are_reported_not_summed(self):
        hut = [s for s in self.payload["skipped"] if s.startswith("Builder's Hut")]
        self.assertTrue(hut, "Builder's Hut levels have no resource named and must be flagged")

    def test_every_item_links_to_a_page_that_exists(self):
        root = DATA.parent.parent
        for item in self.payload["items"]:
            target = root / item["u"]
            self.assertTrue((target / "index.html").exists() if item["u"].endswith("/")
                            else target.exists(), item["u"])


if __name__ == "__main__":
    unittest.main()
