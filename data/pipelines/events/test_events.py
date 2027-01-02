"""Tests for the events rules. Run: python -m unittest discover -s data/pipelines/events -p 'test_*.py'
The headlines below are made up for the tests; none of them is loaded anywhere."""

import sys
import re
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import events  # noqa: E402
import fetch_gdelt  # noqa: E402

THINGS = events.load_things()


def art(title, url, seen="20261201T120000Z", domain="reuters.com", lang="English"):
    return {"title": title, "url": url, "seendate": seen, "domain": domain, "language": lang, "sourcecountry": "United Kingdom"}


class Classify(unittest.TestCase):
    def test_kinds(self):
        cases = {
            "Workers at a Chilean copper mine go on strike over pay": "strike",
            "US imposes new sanctions on Russian oil tankers": "sanctions",
            "China bans exports of gallium and germanium": "trade_restriction",
            "Indonesia to ban nickel ore exports from 2027": "trade_restriction",
            "Magnitude 7.1 earthquake strikes off Peru coast": "disaster",
            "Missile attack hits tanker in Red Sea": "conflict",
            "Refinery shuts down after power outage": "outage",
            "Explosion at Texas chemical plant": "accident",
            "Zambia raises mining royalties on copper": "policy",
            "Protesters block roads to copper mine in Peru": "protest",
        }
        for title, kind in cases.items():
            self.assertEqual(events.classify(title), kind, title)

    def test_attacks_are_not_accidents(self):
        cases = {
            "Russian strikes kill 4 in Ukraine, cut Kyiv power ahead of truce": "conflict",
            "Houthis and Yemen government trade blame after strike kills 17": "conflict",
            "Iran says third tanker on fire after mine strike east of Hormuz": "conflict",
            "Coal mine blast in India kills 8": "accident",
            "No missile, no bomb: judge's report reconstructs port explosion": "accident",
            "Lightning strike kills 3 at copper plant in Zambia": "accident",
            "US port workers strike over pay": "strike",
        }
        for title, kind in cases.items():
            self.assertEqual(events.classify(title), kind, title)

    def test_where_it_happened(self):
        slugs = lambda t: events.scene(t, [h.thing for h in events.find_hits(t, THINGS)], events.classify(t))  # noqa: E731
        for title, slug in {
            "Months of oil blockades preceded the US strikes on Cuba": "CUB",
            "Russian strikes kill 4 in Ukraine, cut power": "UKR",
            "Explosion at British copper mine in Chile": "CHL",
        }.items():
            got = slugs(title)
            self.assertEqual(got.slug if got else None, slug, title)
        self.assertIsNone(slugs("China bans exports of gallium to Japan"))

    def test_not_events(self):
        for title in ["Stocks close higher as oil prices fall", "BHP strikes deal with Chinese buyer"]:
            self.assertIsNone(events.classify(title), title)

    def test_company_kinds(self):
        cases = {
            "Glencore fires CEO after losses": "leadership",
            "Copper miner closes acquisition of rival": "deal",
            "Rio Tinto buys 15% stake in lithium developer": "deal",
            "Codelco copper output falls to 25-year low": "results",
            "Fortescue reports record profit": "results",
            "Woodside takes final investment decision on Scarborough": "project",
            "Freeport starts production at new smelter": "project",
            "Vale sued over dam collapse": "accident",        # the older kinds come first
            "Regulator fines Shell over North Sea leak reporting": "legal",
            "Anglo American names new chief executive": "leadership",
        }
        for title, kind in cases.items():
            self.assertEqual(events.classify(title), kind, title)

    def test_share_tips_are_never_kept(self):
        for title in ["GAIL, PNB, HAL: Best PSU stocks to buy before Budget; check target prices",
                      "Analysts upgrade BHP to outperform", "Rio Tinto shares to watch this week"]:
            evs, counts = events.to_events([art(title, "https://www.reuters.com/t")], THINGS)
            self.assertEqual(evs, [], title)
            self.assertEqual(counts["share_tips_left_out"], 1, title)

    def test_company_kinds_need_a_company(self):
        evs, counts = events.to_events([art("Copper output falls to 25-year low", "https://www.reuters.com/x")], THINGS)
        self.assertEqual(evs, [])
        self.assertEqual(counts["not_about_a_company"], 1)
        evs, _ = events.to_events([art("BHP copper output falls in Chile", "https://www.reuters.com/y")], THINGS)
        self.assertEqual([e.type for e in evs], ["results"])
        self.assertEqual(evs[0].matched["org-e100000000015"], "BHP")


class Things(unittest.TestCase):
    def slugs(self, title):
        return {t.slug for t in events.find_things(title, THINGS)}

    def test_countries_goods_companies(self):
        s = self.slugs("Workers at BHP's copper mine in Chile go on strike")
        self.assertTrue({"CHL", "copper", "org-e100000000015"} <= s)

    def test_capitals_matter(self):
        self.assertNotIn("USA", self.slugs("Strike hits us all, says union"))
        self.assertIn("USA", self.slugs("US imposes sanctions"))
        self.assertNotIn("org-e100000000746", self.slugs("Oil spill leaves shell debris on beach"))

    def test_nationality_of_a_person_is_not_the_place(self):
        # An Indian mine blast was filed under Australia because the headline quoted an Australian expert.
        s = self.slugs("Chinakuri mine blast: Australian expert to help Indian rescue teams")
        self.assertNotIn("AUS", s)
        self.assertIn("IND", s)
        self.assertNotIn("CHN", self.slugs("Chinese-born engineer wins award at Indian copper smelter"))
        self.assertIn("AUS", self.slugs("Australian miners strike over pay"))
        self.assertIn("AUS", self.slugs("Australian exports of iron ore fall"))
        self.assertIn("AUS", self.slugs("Australia expert panel reviews coal mine"))

    def test_chokepoint_alias(self):
        self.assertIn("chokepoint-strait-of-hormuz", self.slugs("Tanker seized near Hormuz"))

    def test_site_needs_its_word(self):
        port = next(t for t in THINGS if t.slug == "port-rotterdam-nl")
        self.assertIn(port.slug, self.slugs("Rotterdam port workers strike"))
        self.assertNotIn(port.slug, self.slugs("Rotterdam mayor resigns"))


class ToEvents(unittest.TestCase):
    def test_pipeline(self):
        arts = [
            art("Workers at copper mine in Chile go on strike over pay", "https://a.example/1", domain="ft.com"),
            art("Chile copper mine workers go on strike over pay", "https://b.example/2", "20261201T130000Z", domain="b.example"),
            art("Protest over school fees in Chile", "https://c.example/3"),           # not about the economy
            art("Earthquake hits remote island", "https://d.example/4"),               # nothing on our map
            art("Les mineurs en grève au Chili", "https://e.example/5", lang="French"),
            art("New sanctions on Russia's oil exports announced", "https://f.example/6"),
        ]
        evs, counts = events.to_events(arts, THINGS)
        self.assertEqual([e.type for e in evs], ["strike", "sanctions"])
        self.assertEqual(len(evs[0].also), 1)
        self.assertEqual(evs[0].place.slug, "CHL")
        self.assertIsNotNone(evs[0].lon)
        self.assertEqual(counts["not_about_the_economy"], 1)
        self.assertEqual(counts["nothing_on_our_map"], 1)
        self.assertEqual(counts["not_english"], 1)
        sql = events.to_sql(evs, 14, 3000, "2026-12-01T13:00:00Z", counts)
        self.assertIn("on conflict (id) do nothing", sql)
        self.assertIn("delete from news_event e where e.day < (current_date - 14) and (e.day < current_date - 365", sql)  # tagged stories stay a year

    def test_quotes_are_safe(self):
        evs, counts = events.to_events([art("Strike at O'Brien's coal mine in Australia by union workers", "https://x.example/'1")], THINGS)
        sql = events.to_sql(evs, 14, 3000, "2026-12-01T13:00:00Z", counts)
        self.assertIn("O''Brien", sql)
        self.assertIn("matched) values", sql)


class GkgFiles(unittest.TestCase):
    def test_parse_rows(self):
        cols = [""] * 27
        cols[1] = "20261201123000"
        cols[3] = "example.com"
        cols[4] = "https://example.com/story"
        cols[15] = "-4.25,1.2,5.4,6.6,20.1,0,300"
        cols[26] = "<PAGE_LINKS></PAGE_LINKS><PAGE_TITLE>Miners strike at Chile&#39;s copper mine</PAGE_TITLE>"
        no_title = cols[:]
        no_title[26] = ""
        rows = fetch_gdelt.parse_rows("\t".join(cols) + "\n" + "\t".join(no_title) + "\nshort line")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["title"], "Miners strike at Chile's copper mine")
        self.assertEqual(rows[0]["seendate"], "20261201T123000Z")
        self.assertEqual(rows[0]["tone"], -4.25)

    def test_file_times(self):
        from datetime import datetime, timezone, timedelta
        end = datetime(2026, 12, 1, 12, 7, tzinfo=timezone.utc)
        times = fetch_gdelt.file_times(end - timedelta(hours=1), end)
        self.assertEqual([t.strftime("%H:%M") for t in times], ["11:15", "11:30", "11:45", "12:00"])
        self.assertEqual(len(fetch_gdelt.file_times(end - timedelta(days=5), end)), 96)   # capped at 24 hours
        self.assertTrue(fetch_gdelt.file_url(times[0]).endswith("/20261201111500.gkg.csv.zip"))

    def test_translated_rows_keep_chinese_only(self):
        cols = [""] * 27
        cols[1] = "20261201123000"
        cols[3] = "caixin.com"
        cols[4] = "https://caixin.com/a"
        cols[7] = "STRIKE;ECON_STOCKMARKET"
        cols[9] = "1#China#CH#CH##35#105#CH;1#Chile#CI#CI##-30#-71#CI"
        cols[13] = "byd;contemporary amperex technology"
        cols[15] = "-2,1,3"
        cols[25] = "srclc:zho;eng:GT-ZHO 1.0"
        cols[26] = "<PAGE_TITLE>比亚迪工厂罢工</PAGE_TITLE>"
        spanish = cols[:]
        spanish[4] = "https://example.es/b"
        spanish[25] = "srclc:spa;eng:GT-SPA 1.0"
        rows = fetch_gdelt.parse_rows("\t".join(cols) + "\n" + "\t".join(spanish), translated=True)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["language"], "Chinese")
        self.assertEqual(rows[0]["countries"], ["CH", "CI"])
        self.assertEqual(rows[0]["orgs"], ["byd", "contemporary amperex technology"])
        self.assertTrue(fetch_gdelt.file_url(datetime(2026, 12, 1, 11, 15), True).endswith("/20261201111500.translation.gkg.csv.zip"))

    def test_translated_kind_from_themes(self):
        self.assertEqual(events.theme_kind(["ECON_STOCKMARKET", "STRIKE"]), "strike")
        self.assertEqual(events.theme_kind(["NATURAL_DISASTER_FLOODS"]), "disaster")
        self.assertIsNone(events.theme_kind(["ECON_STOCKMARKET", "STRIKES_ELSEWHERE"]))

    def test_translated_stories_need_the_switch_and_a_name_on_our_map(self):
        byd = events.Thing("company-byd", "company", "BYD", re.compile(r"\bBYD\b", re.I))
        china = events.Thing("CHN", "country", "China", re.compile(r"\bChina\b", re.I), rank=1)
        a = {"title": "比亚迪工厂罢工", "url": "https://caixin.com/a", "seendate": "20261201T123000Z", "domain": "caixin.com",
             "language": "Chinese", "orgs": ["byd"], "themes": ["STRIKE"], "countries": ["CH"]}
        only_china = dict(a, url="https://caixin.com/b", orgs=["china"])
        evs, counts = events.to_events([a, only_china], events.ThingList([byd, china]), trusted={"caixin.com"})
        self.assertEqual((len(evs), counts["not_english"]), (0, 2))
        evs, counts = events.to_events([a, only_china], events.ThingList([byd, china]), trusted={"caixin.com"}, translated=True)
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0].type, "strike")
        self.assertTrue(evs[0].title.endswith(events.TRANSLATED_NOTE))
        self.assertEqual(counts["translated_nothing_on_our_map"], 1)
        survey = events.translated_survey([a, only_china], events.ThingList([byd, china]))
        self.assertEqual((survey["stories"], survey["naming_something_on_our_map"]), (2, 1))


class BigStories(unittest.TestCase):
    """29 Dec 2026: trusted outlets ran over 700 headlines on the US strikes on Cuba in two days; the job kept 8."""

    @classmethod
    def setUpClass(cls):
        cls.things = events.load_things()

    def run_on(self, rows, recent=None):
        arts = [{"title": t, "url": f"https://{d}/{i}", "seendate": when, "domain": d, "language": "English", "tone": 0.0}
                for i, (t, d, when) in enumerate(rows)]
        kept, _ = events.to_events(arts, self.things, trusted={"a.com", "b.com", "c.com", "d.com", "e.com"}, recent=recent)
        return kept

    CUBA = [
        ("Trump says US has launched 'precision strike' against Cuba", "a.com", "20261228T081500Z"),
        ("U.S. launches military strike on Cuba", "b.com", "20261228T081500Z"),
        ("US strikes Cuban military targets in long-threatened operation", "c.com", "20261228T083000Z"),
        ("Havana wakes to US air strikes on Cuba", "d.com", "20261228T084500Z"),
        ("World reacts to US military attack on Cuba", "e.com", "20261228T090000Z"),
    ]

    def test_a_big_story_is_kept_without_a_word_about_the_economy(self):
        kept = self.run_on(self.CUBA)
        self.assertTrue(kept)
        self.assertTrue(all(e.type == "conflict" and "CUB" in {t.slug for t in e.about} for e in kept))
        self.assertLessEqual(len(kept), 2 * events.BIG_PER_SLOT)

    def test_the_headline_is_the_trusted_outlets_own(self):
        rows = [("US strike on Cuba halts Havana port shipping -Other Wire", "x.com", "20261228T081500Z"),
                ("US strike on Cuba halts Havana port shipping", "a.com", "20261228T083000Z")]
        kept = self.run_on(rows)
        self.assertEqual([(e.title, e.domain) for e in kept], [(rows[1][0], "a.com")])

    def test_one_outlet_alone_is_not_a_big_story(self):
        self.assertEqual(self.run_on(self.CUBA[:1]), [])

    def test_the_daily_limit_counts_what_the_database_holds(self):
        held = [{"seen_at": f"2026-12-28T0{i % 8}:00:00Z", "type": "conflict", "slug": s, "title": f"Headline {i}"}
                for i in range(events.BIG_PER_DAY) for s in ("CUB", "USA")]
        self.assertEqual(self.run_on(self.CUBA, held), [])

    def test_comment_and_crime_are_not_big_stories(self):
        for t in ("How did the US strike Cuba?", "US attack: gunman shot in California temple", "Bank hit by US drone strike rumours"):
            self.assertFalse(events.may_be_big("conflict", t), t)

    def test_the_story_sits_where_the_strike_landed(self):
        kept = self.run_on([("US strikes on Cuba disrupt flights", "a.com", "20261228T081500Z"), ("Russia attacks Ukraine power grid", "b.com", "20261228T081500Z")])
        self.assertEqual([e.place.slug for e in kept], ["CUB", "UKR"])

    def test_words_for_a_country(self):
        for t, slug in (("Havana port hit", "CUB"), ("Cubans face fuel shortage", "CUB"), ("Syrian oil exports", "SYR"), ("Beirut blast", "LBN")):
            self.assertIn(slug, {x.slug for x in events.find_things(t, self.things)}, t)
        self.assertNotIn("POL", {x.slug for x in events.find_things("Workers polish steel", self.things)})

    def test_armed_strikes_and_workers_strikes(self):
        def kind(t):
            return events.armed_strike(t, events.find_hits(t, self.things))
        for t in ("Oil futures steady after US strike on Cuba", "US strikes Cuba", "Stocks slip after strikes on Cuba", "Trump's Cuba strikes unsettle markets"):
            self.assertTrue(kind(t), t)
        for t in ("Dock workers strike in Chile", "India strikes trade deal with Peru", "Rail unions strike across France", "Japan strikes Australia LNG deal"):
            self.assertFalse(kind(t), t)


if __name__ == "__main__":
    unittest.main()


class Trusted(unittest.TestCase):
    def test_list_and_sub_sites(self):
        self.assertTrue(events.is_trusted("reuters.com"))
        self.assertTrue(events.is_trusted("uk.reuters.com"))
        self.assertTrue(events.is_trusted("www.ft.com"))
        self.assertFalse(events.is_trusted("example.com"))
        self.assertFalse(events.is_trusted("notreuters.com"))
        self.assertGreater(len(events.TRUSTED), 100)

    def test_untrusted_stories_are_dropped(self):
        # Passing the list switches the rule on, whatever "filterOn" says.
        evs, counts = events.to_events([art("Workers at a Chilean copper mine go on strike over pay", "https://blog.example.com/a", domain="example.com")], THINGS, trusted=events.TRUSTED)
        self.assertEqual(evs, [])
        self.assertEqual(counts["not_a_trusted_outlet"], 1)

    def test_switch_off_keeps_untrusted_stories(self):
        if events.FILTER_ON:
            self.skipTest("trusted-only rule is on")
        evs, _ = events.to_events([art("Workers at a Chilean copper mine go on strike over pay", "https://blog.example.com/a", domain="example.com")], THINGS)
        self.assertEqual(len(evs), 1)

    def test_a_trusted_twin_becomes_the_link(self):
        a = art("Workers at a Chilean copper mine go on strike over pay", "https://blog.example.com/a", seen="20261201T120000Z", domain="example.com")
        b = art("Workers at Chilean copper mine go on strike over pay", "https://www.reuters.com/b", seen="20261201T121500Z", domain="reuters.com")
        evs, _ = events.to_events([a, b], THINGS)
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0].domain, "reuters.com")
        self.assertEqual(evs[0].url, "https://www.reuters.com/b")
        self.assertEqual(evs[0].also, [{"domain": "example.com", "url": "https://blog.example.com/a"}])


def test_site_review_28_dec_kinds():
    """Headlines the 28 Dec 2026 site review found filed under the wrong kind."""
    import events as e
    assert e.classify("Vodafone hit by cyber attack, services down") == "outage"
    assert e.classify("Police seize 2 million litres of smuggled diesel") == "legal"
    assert e.classify("Oil snaps rally as US stockpiles rise") is None
    assert e.classify("Serbian ruling party wins landslide victory in election") is None
    assert e.classify("Opposition blasts government over election result") is None
    # Real events still count.
    assert e.classify("Drone attack hits Russian refinery") == "conflict"
    assert e.classify("Houthis seize cargo ship in Red Sea") == "conflict"
    assert e.classify("Explosion at chemical plant kills 3") == "accident"


def test_desktop_review_28_dec_places():
    """A country named only as a commentator's nationality is not where the story happened."""
    import events as e
    things = e.load_things()

    def slugs(t):
        return [h.thing.slug for h in e.drop_quoted_nationals(t, e.find_hits(t, things))]

    assert "AUS" not in slugs("West Bengal coal mine blast kills 12, Australian expert says")
    assert "IND" in slugs("West Bengal coal mine blast kills 12, Australian expert says")
    # A nationality that is the subject still counts.
    assert "AUS" in slugs("Australian miners strike at Pilbara iron ore mine")
    # A data breach is not a supply cut.
    assert e.classify("Vodafone data breach exposes customer records") is None


def test_home_page_test_29_dec():
    e = events
    # A bank's online banking or an app going down is not a supply story.
    assert e.classify("Standard Chartered online banking outage locks out customers") is None
    assert e.classify("Lloyds app down for thousands of customers") is None
    assert e.classify("Outage hits HSBC mobile banking") is None
    # Real outages still count.
    assert e.classify("Power outage shuts copper smelter in Chile") == "outage"
    assert e.classify("Refinery offline after fire") in ("outage", "accident")
    # A seizure that gives the amount, or names authorities or a raid, is law enforcement.
    assert e.classify("70,000 litres of diesel seized in Dominican port raid") == "legal"
    assert e.classify("Authorities seize fuel tanker carrying illegal diesel") == "legal"
    assert e.classify("Houthis seize cargo ship in Red Sea") == "conflict"
    assert e.classify("Iran seizes tanker in Strait of Hormuz") == "conflict"


def test_companies_named_by_their_everyday_name():
    """A company whose page carries its registered name is still found by the name headlines use (deep dive test, 29 Dec)."""
    def slugs(t):
        return [h.thing.slug for h in events.find_hits(t, THINGS)]

    assert "co-e100002026623" in slugs("Samsung, SK Hynix face US export license deadline for China fabs")
    assert "co-e100002026623" not in slugs("Samsung SDI to cut battery output in Hungary")
    assert "org-e100000000015" in slugs("BHP halts copper output at Escondida after strike vote")
    assert "org-e100001000400" in slugs("Glencore shuts zinc smelter in Germany")
    assert "co-cik-320193" in slugs("Apple faces new tariff on iPhones made in India")
    assert "co-cik-320193" not in slugs("Apple exports from New Zealand hit by port strike")


def test_banks_and_household_names():
    """Banks, insurers and firms headlines call by a short name (Troy, 1 Jan 2027: "weird that we have no CBA news")."""
    def slugs(t):
        return [h.thing.slug for h in events.find_hits(t, THINGS) if h.thing.kind == "company"]

    right = {
        "Commonwealth Bank to cut 300 jobs": "co-commonwealth-bank",
        "CBA fined over overcharged mortgages": "co-commonwealth-bank",
        "NAB profit falls as business confidence slips": "co-national-australia-bank",
        "ANZ names new chief executive": "co-lei-jhe42uynwwtjb8yttu19",
        "HSBC to sell its Australian retail bank": "co-hsbc",
        "Bank of China profit edges up": "co-bank-of-china",
        "Visa and Mastercard settle swipe fees case": "co-cik-1403161",
        "Amazon plans data centre in Spain": "org-e100000151586",
        "McDonald's to open 50 restaurants": "co-cik-63908",
        "Coca-Cola raises sales outlook": "co-cik-21344",
        "Santander UK to close 95 branches": "org-e100002017821",
        "LVMH sales fall in China": "co-fra-lvmh-mo-t-hennessy-louis-vuitton-se",
    }
    for title, slug in right.items():
        assert slug in slugs(title), title
    wrong = {
        "CBA talks stall as players weigh strike": "co-commonwealth-bank",              # a players' union agreement
        "NAB show opens in Las Vegas": "co-national-australia-bank",
        "People's Bank of China cuts reserve ratio": "co-bank-of-china",
        "Amazon rainforest fires rise in Brazil": "org-e100000151586",
        "Trump suspends visa waiver": "co-cik-1403161",
        "Schengen Visa fees to rise": "co-cik-1403161",
        "Santander landslide kills five in Colombia": "org-e100002017821",
        "Harrison Ford injured on set": "co-cik-37996",
        "Dan Goldman wins primary": "org-e100001010234",
        "Allianz Arena evacuated": "org-e100000000394",
        "Coca-Cola HBC buys Nigerian bottler": "co-cik-21344",
    }
    for title, slug in wrong.items():
        assert slug not in slugs(title), title


def test_company_list_is_sound():
    """Each line of companies.json has one page and at least one name, and no name points at two pages."""
    import json
    rows = json.loads((events.HERE / "companies.json").read_text(encoding="utf-8"))["companies"]
    seen = {}
    for c in rows:
        slug = c.get("slug") or "org-" + c["gem_id"].lower()
        assert c["names"], c["name"]
        for n in c["names"]:
            assert seen.setdefault(n, slug) == slug, n


def test_accuracy_test_31_dec():
    c = events.classify
    assert c("Union leaders warn country is a 'cable strike' away from energy blackouts") == "outage"
    assert c("Dockers' union calls strike at cable factory") == "strike"
    assert c("Bank app down: users share message 'DDOS Attack Detected'") is None
    assert c("Bank digital services down: how to pay amid outage") is None
    assert c("AI firm blocks attempted cyberattack following code theft") is None
    assert c("Cyberattack halts port operations") == "outage"
    assert c("The year AI took over: what do tech outages teach us?") is None
    assert c("El Niño rains kill 108 in Ecuador as oil spill contaminates rivers") == "disaster"
    # Tariffs: eased is not added, a household bill is not trade, and share moves are not the event.
    assert c("China extends tariff suspensions on Canadian farm goods through 2028") == "policy"
    assert c("India cuts tariffs on whisky, beer, gin") == "policy"
    assert c("Electricity tariff for households to increase 7.3%") is None
    assert c("Trump imposes 15% tariff on refined copper imports") == "trade_restriction"
    assert c("Stocks: R.I.P. Santa Rally, killed by copper tariffs") is None
    assert c("Cable maker shares rally 5% after tariff order") is None


def test_turkey_is_a_country_but_not_a_dinner():
    names = lambda t: [h.thing.slug for h in events.find_hits(t, THINGS) if h.thing.kind == "country"]
    assert "TUR" in names("Turkey pushes US to lift sanctions and rejoin F-35 after S-400 removal")
    assert "TUR" in names("Sanctions on Turkey's defence buyer lifted")
    for t in ("Turkey Day travel hit by outage", "Turkey prices rise as bird flu hits US farms", "Butterball Turkey plant shuts in US"):
        assert "TUR" not in names(t)


def test_news_check_2_jan_2027():
    slugs = lambda t: [h.thing.slug for h in events.find_hits(t, THINGS)]
    assert slugs("Korea's young protesters want to be heard, not labeled") == ["KOR"]
    assert "KOR" not in slugs("North Korea fires missile") and "KOR" not in slugs("North Korean troops move south")
    assert "oil" not in slugs("CBIC revises gold, silver and edible oil import tariff values")
    assert "oil" in slugs("Crude oil and palm oil duties raised")
    assert events.classify("Match Group's India business revives as Tinder takes dating offline") is None
    assert events.classify("Hackers are driving an analog revival: Xerox stock tripled") is None
    assert events.classify("Refinery taken offline after fire") is not None
    assert events.classify("BYD logs weakest sales growth in 6 years, overseas expansion slows") != "project"

    def at(t, kind="conflict"):
        about = [h.thing for h in events.find_hits(t, THINGS)]
        place = events.scene(t, about, kind)
        return place.slug if place else None
    assert at("Ukrainian drone attack kills 18 in Russia's border Kursk region, governor says") == "RUS"
    assert at("Russian strikes kill four in battered southern Ukrainian city") == "UKR"
    assert at("Russian attack halts gas transportation along one of Ukraine's interconnector routes") == "UKR"
    assert at("Iranian missiles hit tanker, US says") is None


def test_attacks_on_computers_are_not_armed_conflict():
    assert events.classify("Axis Bank latest to report cyber incident as attacks on financial institutions mount") == "outage"
    assert events.classify("Ukraine attacks Russian refinery with drones as cyber war widens") == "conflict"
