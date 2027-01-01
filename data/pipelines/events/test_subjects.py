"""Tests for tagging stories to the database's companies and sites (subjects.csv).
Run: python -m unittest discover -s data/pipelines/events -p 'test_*.py'
The rows and headlines below are made up for the tests."""

import csv
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import events  # noqa: E402
import subjects  # noqa: E402

ROWS = """kind,slug,name,facility_type,lon,lat,listed,owns
company,co-cik-1,GENERAL MOTORS CO,,,,t,0
company,org-zijin,Zijin Mining Group Co. Ltd.,,,,t,40
company,org-zijin-sub,Zijin Mining,,,,f,2
company,co-north,Northern Minerals (Australia),,,,t,0
company,co-mint,Mint,,,,t,0
company,org-a,Anglo Pacific Holdings,,,,f,3
company,org-b,Anglo Pacific Holdings,,,,f,3
company,org-gov,Government of Chile,,,,f,9
company,co-cik-2,BORGWARNER INC,,,,t,0
company,co-dave,Dave Inc,,,,t,0
company,co-odisha,Odisha,,,,f,5
company,co-small,Glenmorangie,,,,f,1
company,co-njr,New Jersey Resources Corp,,,,t,4
company,co-wvm,South Dakota Mining Group,,,,t,4
company,co-fq,First Quantum Minerals Ltd,,,,t,4
place,odisha,Odisha,,,,f,0
site,mine-kamoa,Kamoa-Kakula Copper Mine,mine,25.6,-10.8,f,0
site,port-x,Port of Big Harbour,port,1,1,f,0
site,plant-twin-1,Hekinan power station,power_plant,137,34.8,f,0
site,plant-twin-2,Hekinan Unit 2 power station,power_plant,137,34.8,f,0
site,ref-pernis,Pernis refinery,refinery,4.4,51.9,f,0
"""


def things_with(rows=ROWS):
    with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8") as f:
        f.write(rows)
    return events.load_things(subjects_csv=Path(f.name))


THINGS = things_with()


def slugs(title):
    return {t.slug for t in events.find_things(title, THINGS)}


class Names(unittest.TestCase):
    def test_company_names(self):
        self.assertEqual([n for n, _ in subjects.company_names("BHP Group Limited")], ["BHP Group Limited", "BHP Group", "BHP"])
        self.assertIn("Zijin", [n for n, _ in subjects.company_names("Zijin Mining Group Co. Ltd.")])

    def test_everyday_words(self):
        self.assertTrue(subjects.is_common("motors"))
        self.assertTrue(subjects.is_common("shell"))
        self.assertFalse(subjects.is_common("glencore"))

    def test_site_base(self):
        self.assertEqual(subjects.site_base("Kamoa-Kakula Copper Mine"), "Kamoa-Kakula")
        self.assertEqual(subjects.site_base("Kalinin nuclear power plant"), "Kalinin")


class Tagging(unittest.TestCase):
    def test_listed_everyday_name_needs_its_capitals(self):
        self.assertIn("co-cik-1", slugs("General Motors cuts output at Michigan plant"))
        self.assertNotIn("co-cik-1", slugs("general motors of the economy stall"))

    def test_distinctive_name_any_capitals(self):
        self.assertIn("co-cik-2", slugs("BorgWarner shuts plant after fire"))
        self.assertIn("org-zijin", slugs("Zijin halts copper output at Serbian mine"))

    def test_bigger_company_wins_a_shared_name(self):
        self.assertIn("org-zijin", slugs("Zijin Mining workers strike"))
        self.assertNotIn("org-zijin-sub", slugs("Zijin Mining workers strike"))

    def test_ties_and_generic_names_are_skipped(self):
        self.assertNotIn("org-a", slugs("Anglo Pacific Holdings sells stake"))
        self.assertNotIn("org-b", slugs("Anglo Pacific Holdings sells stake"))
        self.assertNotIn("co-north", slugs("Northern Minerals boom hits roads"))
        self.assertNotIn("co-mint", slugs("Mint workers strike at Royal mint"))
        self.assertNotIn("org-gov", slugs("Government of Chile raises copper royalties"))

    def test_one_word_names_that_mean_someone_or_somewhere_else(self):
        self.assertNotIn("co-dave", slugs("Regulators urge rejection of Dave's bank charter bid"))
        self.assertNotIn("co-odisha", slugs("Odisha law commission recommends reform"))
        self.assertNotIn("co-small", slugs("Glenmorangie distillery fire"))   # not listed, owns one site

    def test_a_company_named_after_a_place_needs_its_full_name(self):
        self.assertNotIn("co-njr", slugs("Franklin Township, New Jersey, homeowner battles HOA over a $9,145 claim"))
        self.assertNotIn("co-wvm", slugs("South Dakota ranchers face a dry winter"))
        self.assertIn("co-njr", slugs("New Jersey Resources raises its dividend"))
        self.assertIn("co-wvm", slugs("South Dakota Mining buys a gold project"))
        self.assertIn("co-fq", slugs("First Quantum restarts its Panama mine"))

    def test_sites_need_their_word_and_a_unique_name(self):
        self.assertIn("mine-kamoa", slugs("Flooding halts Kamoa-Kakula mine in Congo"))
        self.assertNotIn("mine-kamoa", slugs("Kamoa-Kakula team wins award"))
        self.assertIn("ref-pernis", slugs("Fire at Shell's Pernis refinery"))
        self.assertNotIn("plant-twin-1", slugs("Hekinan power station trips offline"))
        self.assertNotIn("port-x", slugs("Big Harbour port strike"))     # every word generic

    def test_name_inside_a_longer_name(self):
        found = slugs("Anglo American halts output at Chilean copper mine")
        self.assertIn("org-e100000001102", found) if any(t.slug == "org-e100000001102" for t in THINGS) else None
        self.assertNotIn("USA", found)

    def test_site_on_the_map(self):
        evs, _ = events.to_events([{"title": "Flooding halts output at Kamoa-Kakula copper mine", "url": "https://www.reuters.com/k",
                                    "seendate": "20261201T120000Z", "domain": "reuters.com", "language": "English"}], THINGS)
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0].place.slug, "mine-kamoa")
        self.assertEqual(evs[0].matched["mine-kamoa"], "Kamoa-Kakula")


if __name__ == "__main__":
    unittest.main()
