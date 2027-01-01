"""
Companies and sites from our own database, as names a headline can use.

subjects.csv comes from subjects.sql (one row per company or site, with its slug,
so a story is tagged to exactly the page it belongs to). This file turns each
name into the words a headline would use, and decides which of those words are
safe to look for. The rules lean towards missing a story rather than tagging
the wrong company: a wrong tag is worse than no tag.

Companies
  * "Freeport-McMoRan Inc." is looked for as "Freeport-McMoRan Inc" and "Freeport-McMoRan";
    "BHP Group Limited" also as "BHP Group" and "BHP".
  * A name with a word that is not an everyday English word ("Glencore", "Kinder
    Morgan", "Zijin Mining") is found whatever its capitals.
  * A name made only of everyday words ("General Motors", "First Quantum") is found
    only with its capitals as written, only for listed companies, and never when
    every word is a generic business or place word ("Northern Minerals",
    "Global Energy Resources") unless the headline also gives its "Ltd", "Inc", ...
  * One-word everyday names ("Shell", "Vale", "Mint") are never found from here;
    companies.json lists the few we have checked by hand.
  * A name cut down to a place or a family name ("New Jersey" for "New Jersey Resources",
    "West Virginia") is never looked for; the full name still is.
  * When two companies would share a name, the listed one with more sites wins;
    if they tie, neither is tagged.
Sites
  * The short name ("Escondida" for "Escondida Copper Mine") with its capitals, and
    only when the headline also says what the site is ("mine", "port", "refinery",
    "power station", ...). Short names shared by two sites are skipped.

Everyday words: the lower-case words of Webster's Second International (1934, public
domain; FreeBSD's /usr/share/dict/web2), in common_words.txt.gz.
Standard library only.
"""

from __future__ import annotations

import csv
import gzip
import re
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent

# Words in a headline: "BHP's" -> "BHP", "Freeport-McMoRan" stays whole, "AT&T" stays whole.
TOKEN = re.compile(r"[0-9A-Za-zÀ-ÖØ-öø-ÿ]+(?:[&.'’\-][0-9A-Za-zÀ-ÖØ-öø-ÿ]+)*")
POSSESSIVE = re.compile(r"['’]s$", re.I)


def tokens(text: str) -> list[tuple[str, int, int]]:
    """Each word with where it starts and ends; a trailing 's is dropped."""
    out = []
    for m in TOKEN.finditer(text):
        w = POSSESSIVE.sub("", m.group(0)).rstrip(".")
        if w:
            out.append((w, m.start(), m.start() + len(w)))
    return out


def load_common_words(path: Path = HERE / "common_words.txt.gz") -> set[str]:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        words = {w.strip() for w in f if w.strip()}
    # Modern words Webster's 1934 does not have.
    words |= {"online", "internet", "digital", "cyber", "crypto", "bitcoin", "data", "tech", "software", "media", "mobile",
              "solar", "wind", "green", "smart", "cloud", "app", "apps", "web", "net", "energy", "fintech", "biotech", "pharma",
              "covid", "vaccine", "electric", "auto", "autos", "telecom", "telecoms", "logistics", "semiconductor", "chip", "chips"}
    return words


COMMON = load_common_words() if (HERE / "common_words.txt.gz").exists() else set()


def load_proper_nouns(path: Path = HERE / "proper_nouns.txt.gz") -> set[str]:
    """First names, surnames and places in Webster's Second ("Dave", "Elon", "Victoria"), lower-case."""
    if not path.exists():
        return set()
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return {w.strip().lower() for w in f if w.strip()}


PROPER = load_proper_nouns()
# One-word company names that headlines mostly use for someone or something else.
NOT_ONE_WORD = {"edison", "odisha", "orissa", "musk", "trump", "biden", "putin", "modi", "xi", "lincoln", "johnson", "wilson",
                "harris", "taylor", "martin", "walker", "jordan", "victoria", "phoenix", "apollo", "mercury", "atlas", "titan", "orion",
                "delta", "united", "amazonas", "texas", "dakota", "georgia", "carolina", "kerala", "punjab", "gujarat", "bengal",
                "sichuan", "shandong", "shanxi", "shaanxi", "xinjiang", "guangdong", "jiangsu", "zhejiang", "henan", "hebei", "hunan",
                "hubei", "yunnan", "guizhou", "anhui", "fujian", "jiangxi", "liaoning", "jilin", "heilongjiang", "gansu", "ningxia",
                "qinghai", "tibet", "hainan", "chongqing", "tianjin", "shanghai", "beijing", "shenzhen", "guangzhou", "wuhan",
                "jharkhand", "chhattisgarh", "maharashtra", "karnataka", "rajasthan", "telangana", "andhra", "assam", "bihar",
                "queensland", "tasmania", "ontario", "quebec", "alberta", "manitoba", "saskatchewan", "yukon", "nunavut", "sonora",
                "chihuahua", "oaxaca", "antofagasta", "atacama", "katanga", "kivu", "siberia", "kuzbass", "yakutia", "sakhalin"}


# States, regions and cities of more than one word: a headline with one of these means the place, never a company whose
# short name it would be ("New Jersey Resources" was tagged to a New Jersey homeowner's claim, 1 Jan 2027).
PLACE_PHRASES = {"new jersey", "new york", "new mexico", "new hampshire", "new england", "new orleans", "new delhi", "new zealand", "new south wales",
                 "new brunswick", "north carolina", "south carolina", "north dakota", "south dakota", "west virginia", "rhode island",
                 "puerto rico", "british columbia", "nova scotia", "prince edward island", "western australia", "south australia",
                 "northern territory", "northern ireland", "south wales", "west bengal", "tamil nadu", "uttar pradesh", "madhya pradesh",
                 "andhra pradesh", "himachal pradesh", "hong kong", "inner mongolia", "los angeles", "san francisco", "san diego", "san jose",
                 "san antonio", "las vegas", "salt lake", "salt lake city", "santa fe", "fort worth", "long island", "long beach", "palm beach",
                 "kansas city", "oklahoma city", "mexico city", "cape town", "tel aviv", "abu dhabi", "sao paulo", "rio de janeiro", "minas gerais",
                 "buenos aires", "santa cruz", "kuala lumpur", "ho chi minh", "gulf coast", "great lakes", "great plains", "pacific northwest",
                 "middle east", "north america", "south america", "latin america", "north sea", "south africa", "south korea", "saudi arabia"}


_DIRECTIONS = {"north", "south", "east", "west", "northern", "southern", "eastern", "western", "central", "upper", "lower", "new", "great", "greater", "the", "of",
               "san", "santa", "saint", "st", "los", "las", "el", "la", "de", "del", "fort", "port", "lake", "mount"}


def is_place_like(words: list[str]) -> bool:
    """Nothing but place or family words and directions: "New Jersey", "South Dakota"."""
    low = [w.lower() for w in words]
    return " ".join(low) in PLACE_PHRASES or (any(w in PROPER or w in NOT_ONE_WORD for w in low) and all(w in PROPER or w in NOT_ONE_WORD or w in _DIRECTIONS for w in low))


def is_common(word: str, common: set[str] = COMMON) -> bool:
    """An everyday word, counting simple plurals and endings ("motors", "mining", "united")."""
    w = word.lower().replace("’", "'")
    if not w.isalpha():
        return False
    if w in common:
        return True
    for end, add in (("ies", "y"), ("es", ""), ("s", ""), ("ing", ""), ("ing", "e"), ("ed", ""), ("ed", "e"), ("ers", ""), ("er", "")):
        if w.endswith(end) and len(w) - len(end) >= 3 and (w[: -len(end)] + add) in common:
            return True
    return False


# Words at the end of a company's name that headlines usually leave out.
LEGAL = {"inc", "incorporated", "corp", "corporation", "co", "company", "ltd", "limited", "plc", "llc", "lp", "llp", "sa", "s.a",
         "ag", "nv", "n.v", "se", "spa", "s.p.a", "ab", "asa", "a/s", "as", "oyj", "gmbh", "bhd", "berhad", "tbk", "pjsc", "ojsc",
         "jsc", "pao", "oao", "kk", "k.k", "sarl", "srl", "bv", "b.v", "pty", "pte", "sab", "de", "cv", "c.v", "nl", "ltda", "s.a.b",
         "kgaa", "co.,ltd", "l.p", "trust", "reit"}
GROUP = {"group", "holdings", "holding", "hldgs"}
INDUSTRY = {"mining", "minerals", "resources", "metals", "exploration"}
# Words that say nothing about which company it is.
GENERIC = {"north", "south", "east", "west", "northern", "southern", "eastern", "western", "central", "national", "international",
           "global", "world", "united", "american", "america", "first", "new", "great", "royal", "general", "energy", "power", "gold",
           "oil", "gas", "mining", "mines", "minerals", "resources", "metals", "metal", "group", "capital", "holdings", "holding",
           "partners", "industries", "industrial", "trust", "financial", "finance", "bank", "the", "of", "and", "by", "for", "in", "&",
           "investment", "investments", "development", "services", "solutions", "systems", "technologies", "technology", "tech",
           "acquisition", "company", "corporation", "limited", "pacific", "atlantic", "asia", "europe", "africa", "china", "india",
           "electric", "coal", "steel", "cement", "chemical", "chemicals", "petroleum", "exploration", "ventures", "enterprises",
           "properties", "realty", "media", "health", "therapeutics", "pharmaceuticals", "bio", "one", "two", "star", "sun", "blue",
           "red", "green", "black", "white", "silver", "copper", "iron", "lithium", "uranium", "nickel", "rare", "earth", "earths",
           "renewable", "renewables", "infrastructure", "transport", "shipping", "logistics", "fund", "income", "growth", "value"}
# Names that are not companies a headline would mean.
NOT_COMPANY = re.compile(r"\b(government|ministry|state of|republic|municipal|municipality|city of|county of|province|"
                         r"individual|unknown|various|other|private investors?|public|people's|federal|council|authority)\b", re.I)
# Words that mean the headline names the company's legal form, so an everyday name is safe.
_LEGAL_WORDS = LEGAL - {"de", "as", "co", "company", "trust", "reit", "se", "nl", "cv"}


def _norm(name: str) -> str:
    name = re.sub(r"/[A-Z]{2,3}/?$", "", name.strip())           # "CACI INTERNATIONAL INC /DE/"
    name = re.sub(r"\([^)]*\)", " ", name)                         # "Northern Minerals (Australia)"
    name = re.sub(r"\s+", " ", name).strip(" ,.-")
    if name.isupper() and len(name) > 6:                           # SEC names in capitals
        name = " ".join(w if len(w) <= 3 and w.isalpha() and w not in {"INC", "LTD", "PLC", "CORP"} else w.capitalize()
                        for w in name.split())
    return name


def company_names(name: str) -> list[tuple[str, bool]]:
    """The ways a headline can name a company, each with whether it keeps a legal word ("Inc")."""
    words = [w for w, _, _ in tokens(_norm(name))]
    if not words:
        return []
    out: list[tuple[str, bool]] = []
    seen = set()

    def add(ws, legal):
        key = " ".join(ws)
        if ws and key.lower() not in seen:
            seen.add(key.lower())
            out.append((key, legal))

    has_legal = words[-1].lower().rstrip(".") in LEGAL
    add(words, has_legal)
    while words and words[-1].lower().rstrip(".") in LEGAL:
        words = words[:-1]
    add(words, False)
    while words and words[-1].lower() in GROUP:
        words = words[:-1]
        add(words, False)
    # "Zijin Mining" -> "Zijin", "First Quantum Minerals" -> "First Quantum", "Newmont Mining" -> "Newmont".
    short = words
    while len(short) > 1 and short[-1].lower() in INDUSTRY:
        short = short[:-1]
    if short != words and (len(short) > 1 or len(short[0]) >= 5):
        add(short, False)
    return out


@dataclass
class Name:
    """One way of naming a subject, ready to look up."""
    words: tuple[str, ...]      # as written (for exact capitals) ...
    lower: tuple[str, ...]      # ... and lower-case
    exact: bool                 # True: the capitals must match; False: any capitals, but it must start with a capital
    slug: str


def company_lookup_names(name: str, listed: bool, common: set[str] = COMMON, owns: int = 0,
                         place_names: frozenset[str] | set[str] = frozenset()) -> list[tuple[str, bool]]:
    """(name, exact capitals?) pairs that are safe to look for, following the rules at the top."""
    out = []
    full = [w for w, _, _ in tokens(_norm(name))]
    while full and full[-1].lower().rstrip(".") in LEGAL:
        full = full[:-1]
    for n, legal in company_names(name):
        ws = [w for w, _, _ in tokens(n)]
        # A place alone never names a company; nor does a name shortened to place or family words ("New Jersey Resources").
        if len(ws) > 1 and (" ".join(ws).lower() in PLACE_PHRASES or (len(ws) < len(full) and is_place_like(ws))):
            continue
        letters = sum(c.isalpha() for c in n)
        if letters < 3:
            continue
        everyday = [is_common(w, common) or w.lower() in GENERIC or w.isdigit() for w in ws]
        if len(ws) == 1:
            w = ws[0]
            # One word: only distinctive words of 5+ letters ("Glencore", "Freeport-McMoRan"), never a first name,
            # surname or place ("Dave", "Elon", "Edison", "Odisha"), and only for listed companies or bigger owners.
            low = w.lower()
            if everyday[0] or len(w) < 5 or low in PROPER or low in NOT_ONE_WORD or low in place_names or not (listed or owns >= 3):
                continue
            out.append((n, False))       # starts with a capital, any capitals after ("BorgWarner" for "BORGWARNER INC")
            continue
        if not all(everyday):
            out.append((n, False))       # a distinctive word: any capitals
            continue
        core = [w for w in ws if w.lower().rstrip(".") not in LEGAL]
        generic = all(w.lower() in GENERIC or w.isdigit() for w in core)
        if legal and ws[-1].lower().rstrip(".") in _LEGAL_WORDS and len(ws) >= 3:
            out.append((n, True))        # "Northern Minerals Ltd": everyday words, but the legal form makes it safe
        elif listed and not generic and len(core) >= 2:
            out.append((n, True))        # "General Motors": a listed company, capitals as written
    return out


SITE_WORDS = re.compile(
    r"\b(coal|iron|copper|gold|silver|zinc|nickel|lithium|uranium|open-?pit|surface|underground|complex|mine|mines|project|operations?|oil|gas"
    r"|and|condensate|field|fields|asset|of|port|the|terminal|lng|refinery|refining|steel|plant|works|steelworks|mill|power|station|nuclear"
    r"|coal-fired|gas-fired|thermal|hydroelectric|hydro|cogen|chemical|petrochemical|fab|semiconductor|combined|cycle|ccgt|ii|iii|iv|i|unit|units)\b",
    re.I,
)
SITE_NEEDS = {
    "mine": r"\bmines?\b|\bmining\b|\bminers?\b|\bpit\b|\bsmelter\b",
    "port": r"\bports?\b|\bharbou?rs?\b|\bterminals?\b|\bdocks?\b|\bdockers\b|\bshipping\b",
    "coal_terminal": r"\bports?\b|\bterminals?\b|\bcoal\b",
    "lng_terminal": r"\bLNG\b|\bterminals?\b|\bliquefied\b",
    "oil_gas_field": r"\bfields?\b|\boil\b|\bgas\b|\bplatforms?\b|\boffshore\b",
    "refinery": r"\brefiner(y|ies)\b|\brefining\b",
    "steel_plant": r"\bsteel(works|maker|mill)?s?\b|\bblast furnaces?\b|\bmills?\b",
    "chemical_plant": r"\bchemicals?\b|\bpetrochemicals?\b|\bplants?\b|\bcomplex\b",
    "chip_fab": r"\bfabs?\b|\bchip\b|\bchips\b|\bfoundr(y|ies)\b|\bsemiconductors?\b",
    "power_plant": r"\bpower (station|plant)s?\b|\bnuclear\b|\breactors?\b|\b(coal|gas)-fired\b|\bhydro(electric)?\b|\bdam\b",
}


def site_base(name: str) -> str:
    """'Escondida Copper Mine' -> 'Escondida'; 'Kalinin nuclear power plant' -> 'Kalinin'."""
    name = re.sub(r"\([^)]*\)", " ", name)
    name = re.sub(r"\s+-\s+.*$", "", name) if " - " in name and name.index(" - ") > 3 else name
    words = name.split()
    while words and (SITE_WORDS.fullmatch(words[-1]) or re.fullmatch(r"[\d.,&/#-]+", words[-1])):
        words.pop()
    while words and words[0].lower() in {"the", "port"}:
        words.pop(0)
    return " ".join(words).strip(" ,.-/")


def read_subjects(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def company_score(row: dict) -> tuple[int, int]:
    return (1 if str(row.get("listed")).lower() in {"t", "true", "1"} else 0, int(row.get("owns") or 0))


class NameIndex:
    """Looks names up word by word, so tens of thousands of names stay fast."""

    def __init__(self) -> None:
        self.by_first: dict[str, list[tuple[Name, object]]] = {}
        self.size = 0

    def add(self, words: list[str], exact: bool, thing) -> None:
        n = Name(tuple(words), tuple(w.lower() for w in words), exact, thing.slug)
        self.by_first.setdefault(n.lower[0], []).append((n, thing))
        self.size += 1

    def search(self, title: str) -> list[tuple[object, int, int]]:
        """(thing, start, end) for every name in the headline, longest first where names overlap."""
        toks = tokens(title)
        words = [w for w, _, _ in toks]
        low = [w.lower() for w in words]
        out = []
        for i, w in enumerate(low):
            for n, thing in self.by_first.get(w, ()):
                k = len(n.words)
                if i + k > len(words) or tuple(low[i:i + k]) != n.lower:
                    continue
                if n.exact:
                    if tuple(words[i:i + k]) != n.words:
                        continue
                elif not (words[i][0].isupper() or words[i][0].isdigit()):
                    continue
                if thing.needs is not None and not thing.needs.search(title):
                    continue
                out.append((thing, toks[i][1], toks[i + k - 1][2]))
        return out


def build_index(rows: list[dict], known: list) -> NameIndex:
    """The name index for subjects.csv rows, leaving out names we can't tell apart (see the top of this file).
    known: the things already found by pattern (countries, goods, companies.json, the search list's sites)."""
    from events import CHOKEPOINT_ALIASES, COUNTRY_ALIASES, GOODS, Thing  # here, not at the top: events imports this file

    known_slugs = {t.slug for t in known}
    # Names of countries, goods and chokepoints: a company or site called "Chile" or "Copper" is not tagged by that name.
    taken = {t.name.lower() for t in known if t.kind in {"country", "good"} or t.slug.startswith("chokepoint-")}
    for names in list(COUNTRY_ALIASES.values()) + list(GOODS.values()) + list(CHOKEPOINT_ALIASES.values()):
        taken |= {n.lower() for n in names}
    # Every place in the database (countries, states, provinces, cities): never a one-word company or a site's short name.
    places = {r["name"].lower() for r in rows if r["kind"] == "place" and r.get("name")}
    taken |= places
    index = NameIndex()

    # Companies: the best company for each name; a tie means we can't tell, so nobody gets it.
    best: dict[tuple[str, ...], tuple[tuple, dict, bool] | None] = {}
    for r in rows:
        if r["kind"] != "company" or not r.get("name") or NOT_COMPANY.search(r["name"]):
            continue
        listed = str(r.get("listed")).lower() in {"t", "true", "1"}
        score = (2 if r["slug"] in known_slugs else 0,) + company_score(r)
        for n, exact in company_lookup_names(r["name"], listed, owns=int(r.get("owns") or 0), place_names=places):
            key = tuple(w.lower() for w, _, _ in tokens(n))
            if " ".join(key) in taken:
                continue
            cur = best.get(key, ())
            if cur == ():
                best[key] = (score, r, exact)
            elif cur is not None and cur[1]["slug"] != r["slug"]:
                if score > cur[0]:
                    best[key] = (score, r, exact)
                elif score == cur[0]:
                    best[key] = None
    companies: dict[str, Thing] = {}
    for key, v in best.items():
        if v is None:
            continue
        _, r, exact = v
        t = companies.setdefault(r["slug"], Thing(r["slug"], "company", _norm(r["name"]), None))
        index.add([w for w, _, _ in tokens(" ".join(key))] if not exact else [w for w, _, _ in tokens(_exact_form(r["name"], key))], exact, t)

    # Sites: the short name, only when no other site shares it.
    bases: dict[str, list[dict]] = {}
    for r in rows:
        if r["kind"] != "site" or r.get("facility_type") not in SITE_NEEDS:
            continue
        b = site_base(r["name"])
        ws = [w for w, _, _ in tokens(b)]
        if len(b) < 5 or not ws or b.lower() in taken:
            continue
        if len(ws) == 1 and (is_common(ws[0]) or ws[0].lower() in GENERIC):
            continue
        if all(w.lower() in GENERIC or w.isdigit() for w in ws):
            continue
        bases.setdefault(b.lower(), []).append(r)
    for t in known:
        if t.kind == "site" and not t.slug.startswith("chokepoint-"):
            bases.setdefault(site_base(t.name).lower(), []).append({"slug": t.slug})
    for b, rs in bases.items():
        slugs = {r["slug"] for r in rs}
        if len(slugs) != 1 or rs[0]["slug"] in known_slugs:
            continue
        r = rs[0]
        lon = float(r["lon"]) if r.get("lon") not in (None, "") else None
        lat = float(r["lat"]) if r.get("lat") not in (None, "") else None
        name = re.sub(r"\s*\([^)]*\)$", "", r["name"])
        t = Thing(r["slug"], "site", name, None, lon, lat, re.compile(SITE_NEEDS[r["facility_type"]], re.I), rank=3 if lon is not None else 0)
        index.add([w for w, _, _ in tokens(site_base(r["name"]))], True, t)
    return index


def _exact_form(name: str, key: tuple[str, ...]) -> str:
    """The name's own capitals for a lower-case key ("General Motors" for ("general", "motors"))."""
    ws = [w for w, _, _ in tokens(_norm(name))]
    low = [w.lower() for w in ws]
    for i in range(len(ws) - len(key) + 1):
        if tuple(low[i:i + len(key)]) == key:
            return " ".join(ws[i:i + len(key)])
    return " ".join(key)
