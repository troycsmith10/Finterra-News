"""
News events for Cartonyx: which news stories are about the places, goods,
companies and sites on our map, and what kind of event each one is.

Source: the GDELT Project's Global Knowledge Graph files (https://www.gdeltproject.org/).
GDELT's terms: "unlimited and unrestricted use for any academic, commercial,
or governmental use of any kind without fee", with a citation and a link to
gdeltproject.org wherever the data is shown. We keep only each story's
headline, link, website, date and tone (GDELT's measure of how negative or
positive the story's wording is); the story
itself stays on the publisher's site (we link to it, we never copy it).

How a headline becomes an event (all rules, no AI, no guessing):
  1. its headline names a kind of event we watch for (a strike, sanctions,
     an export ban, a disaster, an outage, an attack, an accident, a policy
     change or a protest), matched by the word lists in TYPES below;
  2. its headline names at least one thing on our map: a country, a good,
     a company from companies.json, a chokepoint, or a named mine, port or
     oil and gas field (sites only when the headline also says "mine",
     "port" or "field", so "Escondida" alone is not enough);
  3. a protest, policy change or attack must also be about the economy:
     a good, company or site, or a word like "mine", "oil" or "exports";
     Exception, the big story rule (29 Dec 2026, when "US launches strikes on Cuba" was left out because
     it names no good and no port): a conflict, disaster, outage, protest or strike in a country is kept
     without such a word when at least BIG_OUTLETS trusted outlets report on it within BIG_HOURS;
     only the most widely run headlines, with a limit per country (see big_stories);
  4. the same story from several websites becomes one event, with the
     number of websites that ran it.
Where it goes on the map is the most precise place the headline names (a
site, then a chokepoint, then a country's middle). An event about a company
or a good alone has no point on the map: we never guess where it happened.

Standard library only.
"""

from __future__ import annotations

import csv
import collections
import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
import sys as _sys  # noqa: E402
_sys.path.insert(0, str(HERE))
import subjects as subjects_mod  # noqa: E402
ROOT = HERE.parents[2]

SOURCE_NAME = "The GDELT Project"
SOURCE_URL = "https://www.gdeltproject.org/"

# ---------------------------------------------------------------- event types
# key, plain label, headline patterns (case-insensitive). The order is the
# priority when a headline matches several: "sanctions on oil exports" is
# sanctions, not a trade restriction.

TYPES: list[tuple[str, str, str]] = [
    ("sanctions", "Sanctions",
     r"\bsanction(s|ed|ing)?\b|\bembargo(es|ed)?\b|\bblacklist(s|ed|ing)?\b|\basset freezes?\b|\bprice cap\b"),
    ("trade_restriction", "Export or import limits",
     r"\b(export|import)s? (bans?|curbs?|restrictions?|controls?|quotas?|dut(y|ies)|tax(es)?|licen[cs]es?)\b"
     # An "electricity tariff" is a household's bill, not a tax on trade (accuracy test 31 Dec).
     r"|\bban(s|ned|ning)?\b[^.]{0,30}\b(exports?|imports?|shipments?)\b|\b(exports?|imports?)\b[^.]{0,20}\bbans?\b|(?<!electricity )(?<!power )(?<!water )(?<!gas )\btariffs?\b|\banti-?dumping\b"
     r"|\b(halt|halts|halted|suspend|suspends|suspended|stop|stops|stopped) (\w+ )?(exports?|imports?|shipments?)\b"),
    ("conflict", "Conflict or attack",
     r"\b(military|missile|precision|naval|retaliatory|pre-?emptive|cross-?border|overnight|deadly) (air ?)?strikes?\b|\bmilitary (action|operations?|intervention|offensive|assault|aggression)\b"
     r"|\binvasion of\b|\binvad(es|ed|ing)\b|\bdeclares? war\b|\bact of war\b|\bcoup\b(?! (for|de))|\bmartial law\b|"
     r"\bair ?strikes?\b|\bdrone (attacks?|strikes?)\b|\bmissile (attacks?|strikes?|barrages?|hits?)\b|\bmissiles? (fired|launched|struck|hit)\b"
     r"|\b(fires|fired|launches|launched) missiles?\b|(?<!cyber )(?<!cyber-)(?<!ransomware )\battack(s|ed|ing)?\b|\bshelling\b|\bbomb(ing|ings|ed)\b|\b(car|bomb|roadside) (bombs?|blasts?)\b|\bbombs? (hit|hits|struck|explode[sd]?|attack)\b"
     r"|\bseiz(e|es|ed|ing|ure)\b[^.]{0,40}\b(tankers?|ships?|vessels?|cargo|oil|gas|mines?|plants?|assets?|ports?|refiner(y|ies)|fields?)\b"
     r"|\b(tankers?|ships?|vessels?|cargo)\b[^.]{0,30}\bseiz(ed|ure)\b|\bblockade[sd]?\b|\bhijack(s|ed|ing)?\b|\bpira(cy|tes?)\b|\bclashes\b|\bmilitants?\b|\bsabotage[sd]?\b"),
    ("strike", "Strike",
     r"\bon strike\b|\bstrike action\b|\bgeneral strike\b|\bwalk-?outs?\b|\bindustrial action\b|\bwork stoppages?\b"
     r"|\b(workers|miners|dockers|union|unions|staff|employees|drivers|pilots|port workers)\b[^.]{0,40}\bstrik(e|es|ing)\b"
     r"|\bstrik(e|es|ing)\b[^.]{0,40}\b(workers|miners|dockers|union|unions|staff|employees|pay|wages?)\b"),
    ("disaster", "Natural disaster",
     r"\bearthquakes?\b|\bquakes?\b|\bflood(s|ed|ing)?\b|\bhurricanes?\b|\btyphoons?\b|\bcyclones?\b|\bwildfires?\b|\bbushfires?\b"
     r"|\btsunamis?\b|\blandslides?\b|\bmudslides?\b|\b(volcanic )?eruptions?\b|\bdroughts?\b|\bheat ?waves?\b|\bblizzards?\b|\btornado(es)?\b"
     r"|\brains? (kill\w*|leaves? \d+)\b|\btorrential rains?\b"),
    ("accident", "Accident",
     r"\bexplosions?\b|\bexplodes?\b|\bblasts?\b|\bblaze\b|\b(caught|catches|on) fire\b|\bfire (at|in|on|breaks out|hits|engulfs|halts|shuts)\b"
     r"|\b(oil|gas|chemical|toxic|fuel|ammonia|diesel|crude|pipeline|tailings|acid|cyanide)( \w+)? (leaks?|spills?)\b|\bspills?\b|\b(mine|bridge|dam|building|roof|tunnel|wall|tailings|pit|shaft)s? (collapses?|collapsed|cave-?in)\b"
     r"|\bcollapse (at|of) (a|an|the) \w+ (mine|dam|bridge|pit)\b|\bderailments?\b|\b(train|trains|freight|rail|railway|wagons?|tankers?|cars)\b[^.]{0,30}\bderail(ed|s)?\b|\bcollisions?\b|\bcollided\b|\bran aground\b|\bgrounding\b"
     r"|\baccidents?\b|\b(workers?|miners?|people|crew) (killed|dead|trapped|missing)\b|\b(killed|kills|kill) \d+|\b\d+ (dead|killed)\b|\bfatalit(y|ies)\b"),
    ("outage", "Shutdown, outage or supply cut",
     r"\boutages?\b|\bblackouts?\b|\bpower cuts?\b|\bshut(s|ting)? (down|in)\b|\bshutdowns?\b|\bforce majeure\b|\bclosure of (a|an|the)? ?\w+\b"
     r"|\b(mines?|ports?|plants?|refiner(y|ies)|smelters?|factor(y|ies)|canal|strait|border|airports?|pipelines?|terminals?) (closes|closed|shut|halted|idled)\b"
     r"|\bclos(es|ed|ing) (the |its )?(mines?|ports?|plants?|refiner(y|ies)|smelters?|factor(y|ies)|canal|strait|border|airports?|pipelines?|terminals?)\b"
     r"|\b(halt|halts|halted|suspend|suspends|suspended|stop|stops|stopped|cut|cuts|curtail|curtails|curtailed|idle|idles|idled)\b[^.]{0,30}\b(production|output|operations|mining|flows?|supply|supplies|shipments)\b"
     r"|\b(supply|production|shipping|output|port|rail|power|energy|gas|oil|fuel|trade)( \w+)? disruptions?\b"
     r"|\bdisrupt(s|ed|ing)? (\w+ )?(supply|supplies|shipping|production|output|flows?|exports?|imports?|operations|deliveries)\b"
     r"|\b(supply|supplies|shipping|production|output|flows?|exports?|operations|deliveries) (\w+ )?disrupted\b|\boffline\b"
     r"|\bairspace (closed|closure|closes|shut)\b|\b(clos(es|ed|ing)|shuts?) (its |the |their )?airspace\b|\b(bars?|barred|ban(s|ned)?) [^.]{0,40}\bairspace\b"
     r"|\b(suspend(s|ed)?|cancel(s|led|ed)?|halt(s|ed)?) (all )?(\w+ )?flights\b|\bflights (suspended|cancelled|canceled|grounded|halted)\b"
     # Cyber attacks take systems down; they are not armed conflict (site review 28 Dec: Vodafone).
     r"|\bcyber[- ]?attacks?\b|\bransomware\b|\bhack(s|ed|ers?)\b|\bdata breach(es)?\b"),
    ("policy", "Policy change",
     r"\bnationali[sz](e|es|ed|ing|ation)\b|\broyalt(y|ies)\b|\bwindfall tax\b|\bmining (code|law|tax)\b|\bexpropriat(e|es|ed|ion)\b"
     r"|\b(licen[cs]es?|permits?|concessions?) (revoked|suspended|cancell?ed|withdrawn)\b|\b(revoke|revokes|revoked|suspend|suspends|suspended|cancel|cancels|cancell?ed)\b[^.]{0,20}\b(licen[cs]es?|permits?|concessions?)\b"
     r"|\bprice controls?\b|\bnew tax\b|\btax (hike|rise|increase)s?\b"),
    ("protest", "Protest",
     r"\bprotest(s|ers|ors|ed|ing)?\b|\bdemonstrat(ion|ions|ors)\b|\briots?\b|\bunrest\b|\broad ?blocks?\b"),
    # Company news (26 Dec 2026): kept only when the headline names a company or a site on our map
    # (COMPANY_TYPES), so "Copper output falls" alone is not kept but "Codelco copper output falls" is.
    ("deal", "Deals and stakes",
     r"\bacquir(e|es|ed|ing)\b|\bacquisitions?\b|\bmergers?\b|\bmerg(e|es|ed|ing) with\b|\btakeovers?\b|\bbuy-?outs?\b"
     r"|\b(buys?|bought|sells?|sold|takes?|took|raises?|cuts?|lifts?|offloads?|divests?) (a |an |its |the )?(\d+(\.\d+)?% )?(majority |minority |controlling )?stakes?\b"
     r"|\bstake (in|sale)\b|\bjoint venture\b|\b(bid|offer) for\b|\bdivest(s|ed|ment|iture)?\b|\bspin-?offs?\b"
     r"|\b(agrees?|agreed|plans?|planned|weighs?|seeks?|moves?) to (buy|sell|acquire|merge)\b"),
    ("results", "Results and output",
     r"\b(quarterly|annual|half-?year|first-?half|second-?half|full-?year|first-?quarter|second-?quarter|third-?quarter|fourth-?quarter|q[1-4]|fy\d{2,4})\b[^.]{0,25}\b(results?|earnings|profits?|loss(es)?|revenues?|sales|output|production)\b"
     r"|\b(profits?|revenues?|earnings|net income|sales|output|production)\b[^.]{0,25}\b(rises?|rose|falls?|fell|jumps?|jumped|drops?|dropped|slumps?|slumped|surges?|surged|climbs?|climbed|declines?|declined|beats?|misses?|missed|doubles?|doubled|halves|halved|record)\b"
     r"|\b(reports?|posts?|swings? to) (a |an )?(record |bigger |smaller |surprise )?(profits?|loss(es)?|revenues?|results|earnings)\b|\bproduction (report|update|guidance)\b|\b(raises?|cuts?|lowers?|keeps?) (\w+ )?guidance\b"),
    ("project", "New projects",
     r"\bfinal investment decision\b|\bFID\b|\b(first|commercial) (ore|oil|gas|production|cargo|shipment|concentrate|copper|lng)\b"
     r"|\b(starts?|started|begins?|began|launch(es|ed)?|resumes?|resumed|restarts?|restarted) (production|operations|construction|output|mining|drilling)\b"
     r"|\b(commissioned|commissioning)\b|\bexpansions?\b|\bnew (mine|plant|refinery|smelter|terminal|factory|fab|project|field)\b|\bbreaks? ground\b"
     r"|\b(approves?|approved|green-?lights?|green-?lit) (\w+ ){0,3}(project|mine|plant|expansion|development|pipeline|terminal)\b|\bdiscover(s|ed|y|ies)\b"),
    ("legal", "Courts and regulators",
     r"\blawsuits?\b|\bsues?\b|\bsued\b|\bcourts?\b|\bfined?\b|\bfines\b|\bpenalt(y|ies)\b|\bprobes?\b|\binvestigat(e|es|ed|ion|ions)\b"
     r"|\bcharged\b|\bsettle(s|d|ment)\b|\bantitrust\b|\bregulators?\b|\bverdict\b|\bruling\b|\bconvicted\b|\bguilty\b"),
    ("leadership", "Leadership changes",
     r"\b(ceo|chief executive|chairman|chairwoman|chair|cfo|chief financial officer|boss|managing director)\b[^.]{0,40}\b(appointed|named|steps? down|stepping down|resigns?|resigned|quits?|retires?|retiring|replaced|ousted|fired|sacked|exits?|leaves?|to leave|departs?)\b"
     r"|\b(appoints?|names?|hires?|picks?|taps?) (\w+ ){0,4}(as )?(new )?(ceo|chief executive|chairman|chairwoman|cfo|chief financial officer|boss)\b|\bnew (ceo|chief executive|chairman|chairwoman|cfo|boss)\b|\bfires (its )?(ceo|chief executive|boss|chairman)\b"),
]
COMPANY_TYPES = {"deal", "results", "project", "legal", "leadership"}
TYPE_LABEL = {k: label for k, label, _ in TYPES}
_TYPE_RE = [(k, re.compile(p, re.I)) for k, _, p in TYPES]

# Phrases that look like an event but are not one.
NOT_EVENTS = re.compile(
    r"\bstrikes? (a |the )?deal\b|\bstrike price\b|\blucky strike\b|\bstrikes? back\b|\bstrike gold\b|\bstruck\b"
    r"|\bcloses? (higher|lower|up|down|flat|at)\b|\bclosing (bell|price)\b|\bstocks?\b.{0,20}\bclose\b"
    r"|\bheart attack\b|\bpanic attack\b|\bfire(s|d)? (up|back)\b|\bceasefire\b|\bfirework|\bfiring\b"
    r"|\bflood of\b|\bquake-?proof\b|\bboxing\b|\bfootball\b|\bsoccer\b|\bcricket\b|\bmatch\b|\bmovie\b|\bfilm\b|\balbum\b"
    r"|\bopinion:|\bquiz\b|\bhoroscope\b|\bto flood\b|\bflood(s|ed|ing)? (\w+ ){0,3}with\b"
    # Site review 28 Dec: market reports ("oil snaps rally"), election words ("landslide victory",
    # "opposition blasts the government") read as conflict or accidents.
    r"|\bsnaps? (\w+ ){0,3}(rally|streak|run|gains|losses)\b|\bruling (party|coalition|bloc|junta)\b|\blandslide (win|victory|majority)\b|\bwins? (\w+ ){0,2}landslide\b"
    r"|\bblast(s|ed)?\b(?=[^.]{0,40}\b(election|vote|government|opposition|minister|president|party|critics|rivals?|parliament)\b)"
    # Desktop review 28 Dec: a customer data breach is not a shutdown or supply cut.
    r"|\bdata (breach|leak)\b|\bhack(ed|ers)? (\w+ ){0,3}(customer|user|personal) (data|records|details)\b"
    # Home page test 29 Dec: a bank's online banking, an app or a website going down for its customers is not a
    # supply story (a Standard Chartered online banking outage ranked fifth). Kept in step with
    # SERVICE_OUTAGE in apps/web/src/lib/newsDesk.ts, which covers the stories already stored.
    r"|\b(online|mobile|internet|digital|net) banking\b[^.]{0,40}\b(outages?|down|crash(es|ed)?|glitch(es)?|offline|disruptions?)\b"
    r"|\b(outages?|glitch(es)?|crash(es|ed)?|disruptions?)\b[^.]{0,40}\b(online|mobile|internet|digital|net) banking\b|\bbanking (app |apps |services? |platform |system )?outages?\b"
    r"|\b(apps?|websites?|web ?sites?|log-?ins?|atms?|cash machines?|card payments?|payment (systems?|apps?|services?)|trading platforms?)\b[^.]{0,40}\b(outages?|down|crash(es|ed)?|glitch(es)?|offline)\b"
    r"|\b(outages?|glitch(es)?|crash(es|ed)?)\b[^.]{0,40}\b(apps?|websites?|web ?sites?|online services?|log-?ins?|atms?|card payments?)\b"
    # Accuracy test 31 Dec: a bank under a flood of web traffic, a hack that was stopped and an opinion piece on AI
    # going down are not attacks or shutdowns, and a "cable strike" is a digger or an anchor hitting a cable.
    r"|\bdigital services?\b[^.]{0,20}\bdown\b.*|\bd?dos attacks?\b( detected)?|\bcable strikes?\b|\btech outages?\b"
    r"|\b(foil|block|thwart|prevent|repel)(s|ed)?\b[^.]{0,20}\b(cyber[- ]?attacks?|hack(s|ing)?( attempts?)?)\b|\bcyber ?security attacks?\b"
    # News check 2 Jan 2027: nothing stopped working in "Tinder takes dating offline" or "Hackers are driving an analog revival".
    r"|\btak(e|es|ing) (dating|shopping|retail|events?|community|brands?) offline\b|\bhackers? (are|is) driving\b"
    r"|\bexpansion (slows?|slowed|stalls?|stalled|cools?)\b",
    re.I,
)

# Limits being eased, not added: filed as a change of policy, so a cut in tariffs never reads as a new one (31 Dec).
EASED = re.compile(
    r"\btariffs? (suspensions?|relief|cuts?|reductions?|exemptions?|waivers?|holidays?)\b"
    r"|\b(cuts?|lowers?|lowered|scraps?|scrapped|suspends?|suspended|removes?|removed|waives?|waived|eases?|eased) (\w+ ){0,3}(tariffs?|import dut(y|ies)|export (bans?|curbs?|controls?))\b",
    re.I,
)
# How shares or a market moved is comment on a story, not the event itself (31 Dec: "Stocks: R.I.P. Santa Rally").
MARKET_MOVE = re.compile(
    r"^stocks?:|\bshares (rall(y|ies)|jump|surge|soar|slump|tumble|slide|fall|drop|rise|gain|sink|climb)s?\b|\bsanta rally\b|\b(ftse|dow|nasdaq|sensex|nifty|s&p)( \d+)? (heads|rises|falls|jumps|slips|gains|closes|ends)\b",
    re.I,
)


# Share tips and ratings are never kept, whoever wrote them (FCA: we show facts, never a view on a share):
# "Best stocks to buy", "target price", "upgrade to buy", "shares to watch", "multibagger", ...
INVESTMENT_TIPS = re.compile(
    r"\b(stocks?|shares?|equities|picks?) to (buy|sell|watch|avoid|hold|accumulate)\b|\b(buy|sell|hold),? or (sell|hold|buy)\b"
    r"|\b(target|fair) prices?\b|\bprice targets?\b|\btop (stock )?picks?\b|\bshould you (buy|sell)\b|\b(buy|sell|hold|neutral) (rating|call|recommendation)s?\b"
    r"|\b(upgrades?|upgraded|downgrades?|downgraded)\b|\b(outperform|underperform|overweight|underweight)\b|\bmulti-?baggers?\b"
    r"|\bstock (tips?|ideas?|recommendations?|to buy)\b|\bbest (\w+ ){0,3}(stocks|shares)\b|\b(stocks|shares) (that )?could (soar|double|rally)\b|\bbuy the dip\b",
    re.I,
)

# Words that make a headline about the economy (rule 3).
ECONOMY = re.compile(
    r"\b(tariffs?|mines?|mining|miners?|oil|gas|lng|crude|refiner(y|ies)|pipelines?|ports?|shipping|ships?|tankers?|vessels?|cargo"
    r"|exports?|imports?|trade|production|output|supply|supplies|plants?|factor(y|ies)|smelters?|steel|power|grid|electricity"
    r"|energy|fuel|airlines?|airspace|flights?|airports?|stocks|stock markets?|commodit(y|ies)|harvest|crops?|grain|fertili[sz]ers?|railways?|rail|freight|supply chains?)\b",
    re.I,
)
ECONOMY_NEEDED = {"protest", "policy", "conflict", "accident", "outage", "strike", "disaster"}


# Police, customs or coastguard seizing smuggled goods is law enforcement, not an attack
# (site review 28 Dec: "diesel seizure" filed as conflict).
# Home page test 29 Dec: a diesel seizure still read "Conflict or attack": headlines that give the amount
# seized ("70,000 litres of diesel seized") or name authorities, officers, a raid or arrests count too.
# Kept in step with ENFORCEMENT_SEIZURE in apps/web/src/lib/newsDesk.ts (which relabels stored stories).
_ENFORCERS = r"smuggl\w*|contraband|customs|police|coast ?guard|illegal|illicit|traffick\w*|authorities|officers|raids?|arrest(s|ed)?|crackdown"
_AMOUNT = r"[\d][\d,.]*\s*(million |thousand )?(litres?|liters?|gallons?|kg|kilos?|kilograms?"
ENFORCEMENT_SEIZURE = re.compile(
    rf"\bseiz(e|es|ed|ing|ures?)\b(?=.*\b({_ENFORCERS})\b)"
    rf"|\b({_ENFORCERS})\b(?=.*\bseiz(e|es|ed|ing|ures?)\b)"
    rf"|\b{_AMOUNT}|tonnes?|tons?) of [^.]{{0,30}}\bseiz(ed|ure)\b"
    rf"|\bseiz(e|es|ed|ing|ures?)\b[^.]{{0,30}}\b{_AMOUNT}) of\b",
    re.I,
)


# "Strikes on Cuba", "US strikes Iran", "strike against Yemen": armed force, not a workers' strike. Needs the
# countries the headline names, so it is checked where those are known (armed_strike), not in TYPES.
_LABOUR = re.compile(r"\b(workers?|unions?|staff|employees|dockers|miners|drivers|pilots|teachers|nurses|doctors|crews?|labou?r|pay|wages?|walk-?outs?|industrial action|general strike)\b", re.I)
_BARGAIN = re.compile(r"\bstrikes? (\w+ ){0,4}(deals?|accords?|pacts?|agreements?|bargains?|balance|partnerships?|tone|chord|gold)\b", re.I)
_STRIKE_ON = re.compile(r"\b(strikes?|bomb(s|ed|ing)?|raids?|attacks?|invasion) (on|of|against|in|inside|across|over) (the |a |an )?((north|south|east|west)(ern)? |central )?$", re.I)
_STRIKES = re.compile(r"^(['\u2019]s)? (\w+ )?(strikes?|bombs|bombed|bombards|invades|attacks|attacked) (the )?$", re.I)
_FORCES = re.compile(r"\b(Trump|Putin|Netanyahu|military|Pentagon|missiles?|drones?|bombs?|U\.?S\.?|Israeli?|Russian?)\b")
_STRIKE_AFTER = re.compile(r"^ (air ?)?strikes?\b", re.I)


def armed_strike(title: str, hits: list["Hit"]) -> bool:
    """The headline says a country was struck by armed force."""
    if _LABOUR.search(title) or _BARGAIN.search(title):
        return False
    if struck_country(title, hits):
        return True
    # "Trump's Cuba strikes": a country, the word, and who used force elsewhere in the headline.
    return any(h.thing.kind == "country" and _STRIKE_AFTER.match(title[h.end:]) for h in hits) and bool(_FORCES.search(title))


def struck_country(title: str, hits: list["Hit"]) -> Thing | None:
    """The country that was hit ("US strikes on Cuba" -> Cuba): the story belongs there on the map, not with the attacker."""
    lands = [h for h in hits if h.thing.kind == "country"]
    for h in lands:
        if _STRIKE_ON.search(title[:h.start]):
            return h.thing
    for h in lands:
        for o in lands:
            if o.start > h.end and _STRIKES.match(title[h.end:o.start]):
                return o.thing
    return None


# Words that say an armed attack caused it, whatever else the headline describes: "Russian strikes kill 4"
# was filed as an accident on "kill 4" (test report 29 Dec 2026, L8). The site has the same rule in
# apps/web/src/lib/newsScene.ts: change both together.
ARMED = re.compile(
    r"\b(russian?|russia's|ukrainian|ukraine's|houthis?|iranian|hezbollah|hamas) (\w+ ){0,2}strikes?\b(?! (over pay|for pay|action|ballot))"
    r"|\b(us|u\.s\.|american|israeli?|nato|saudi) (\w+ ){0,2}strikes? (on|against|kill\w*|in)\b"
    r"|(?<!lightning )\b(air|missile|drone|rocket|artillery|overnight) ?strikes?\b"
    r"|(?<!lightning )(?<!lightening )\bstrikes? (kill|kills|killed)\b"
    r"|\bdrones? .{0,40}\b(caused|hit|hits|struck|strikes?|attack\w*)\b"
    r"|\bprojectiles?\b|\b(sea|naval) mines?\b"
    r"|\b(tankers?|ships?|vessels?)\b.{0,60}\b(hit|hits|hitting|struck|striking) (a )?mines?\b"
    r"|\b(tankers?|ships?|vessels?)\b.{0,40}\bmine strikes?\b|\bwar live\b",
    re.I,
)
NOT_ARMED = re.compile(r"\b(no|not a|without a) (missile|drone|bomb|attack)\b|\bdenies role\b", re.I)


# "Axis Bank reports cyber incident as attacks on financial institutions mount": attacks on computers, not armed conflict.
# Kept in step with lib/newsScene.ts on the website.
CYBER = re.compile(r"\b(cyber|hackers?|hacking|ransomware|malware)", re.I)
BY_ARMS = re.compile(r"\b(missiles?|drones?|air ?strikes?|bomb\w*|shell(ing|ed)|troops|militants?|military|war|warships?|invasion|seiz\w+)\b", re.I)


def classify(title: str) -> str | None:
    """The kind of event a headline describes, or None."""
    kind = _classify(title)
    if kind in ("accident", "outage", "strike") and ARMED.search(title) and not NOT_ARMED.search(title):
        return "conflict"
    if kind == "conflict" and CYBER.search(title) and not BY_ARMS.search(title):
        return "outage"
    if kind == "trade_restriction":
        if MARKET_MOVE.search(title):
            return None
        if EASED.search(title):
            return "policy"
    return kind


def _classify(title: str) -> str | None:
    if ENFORCEMENT_SEIZURE.search(title):
        return "legal"
    if NOT_EVENTS.search(title):
        # Strip the misleading phrase and look again: "Miners on strike as gold strikes deal" still counts.
        title = NOT_EVENTS.sub(" ", title)
    for key, rx in _TYPE_RE:
        if rx.search(title):
            return key
    return None


# ---------------------------------------------------------------- things on our map


@dataclass
class Thing:
    slug: str
    kind: str          # country | company | good | site
    name: str
    pattern: re.Pattern | None       # None: found through the name index (subjects.csv), not a pattern
    lon: float | None = None
    lat: float | None = None
    needs: re.Pattern | None = None   # sites: the headline must also say "mine", "port", ...
    rank: int = 0                     # where it goes on the map: site 3, chokepoint 2, country 1


def _words(names: list[str], case: bool) -> re.Pattern:
    alts = "|".join(re.escape(n) for n in sorted(set(names), key=len, reverse=True))
    return re.compile(rf"(?<![\w-])(?:{alts})(?![\w$-])", 0 if case else re.I)


# Extra names for countries; names in capitals (US, UK, DRC) are matched with
# capitals exactly as written, so "us" is not the United States.
# The list is shared with the News page's search: apps/web/src/lib/countryWords.json.
_WORDS_FILE = ROOT / "apps" / "web" / "src" / "lib" / "countryWords.json"
COUNTRY_ALIASES: dict[str, list[str]] = json.loads(_WORDS_FILE.read_text(encoding="utf-8"))["countries"]
# Country names that are also common words or people's names: matched with capitals only.
COUNTRY_CASE = {"Chad", "Jordan", "Georgia", "Niger", "Guinea", "Turkey", "Togo", "Mali", "Oman", "Peru", "Cuba",
                # People and places that are also everyday words in lower case.
                "Polish", "Male", "Sofia", "Rome", "Riga", "Tunis", "Juba", "Lagos", "Trinidad"}
# Aliases ending like a people's name that are places (no plural).
PLACE_WORDS = {"Dubai", "Abu Dhabi", "Taliban", "Balochistan", "Kurdistan", "Amman", "Milan"}
# Short official names in our list that headlines never use.
COUNTRY_SKIP_NAMES = {"Turkey",   # Matched by TURKEY below, which leaves out "Turkey Day" and turkey dinners
                      "Dem. Rep. Congo", "Central African Rep.", "S. Sudan", "Bosnia and Herz.", "Eq. Guinea", "Dominican Rep.",
                      "Solomon Is.", "Falkland Is.", "Fr. S. Antarctic Lands", "N. Cyprus", "W. Sahara", "eSwatini"}

# The country, not the bird: capitals, and never beside a word about food or farms.
TURKEY = re.compile(
    r"(?<![\w-])(?<!Butterball )(?<!Thanksgiving )(?<!Christmas )(?<!Frozen )(?<!Ground )(?<!Roast )(?<!Wild )Turkey(?![\w-])"
    r"(?!(?i: (day|dinners?|prices?|meat|farm\w*|plants?|production|producers?|sandwich\w*|trots?|breasts?|process\w*|flocks?|growers?|suppl\w+|leg|bacon|burgers?|products?|recalls?|hunt\w*|industry|breeders?|barns?)\b))")

# Goods: our slug -> headline words. Only goods people trade and follow; "lead"
# (the verb) and "gold" alone (medals) need a second word.
GOODS: dict[str, list[str]] = {
    "oil": ["oil", "crude oil", "crude prices", "crude exports", "crude imports", "crude output", "crude supply", "crude supplies",
            "crude futures", "crude tanker", "crude tankers", "Brent", "WTI", "petroleum"],
    "natural-gas": ["natural gas", "gas supplies", "gas supply", "gas prices", "gas exports", "gas field", "gas pipeline"],
    "lng": ["LNG", "liquefied natural gas"],
    "coal": ["coal"],
    "copper": ["copper"],
    "iron-ore": ["iron ore"],
    "steel": ["steel", "steelmaker", "steelmakers", "steelworks"],
    "aluminium": ["aluminium", "aluminum"],
    "alumina": ["alumina"],
    "bauxite": ["bauxite"],
    "nickel": ["nickel"],
    "lithium": ["lithium"],
    "cobalt": ["cobalt"],
    "zinc": ["zinc"],
    "lead": ["lead and zinc", "lead-zinc", "lead smelter", "lead mine"],
    "tin": ["tin mine", "tin mines", "tin exports", "tin smelter", "tin prices", "tin ore"],
    "gold": ["gold mine", "gold mines", "gold miner", "gold miners", "gold mining", "gold production", "gold exports", "gold prices", "gold output"],
    "silver": ["silver mine", "silver mines", "silver mining", "silver prices"],
    "platinum-group-metals": ["platinum", "PGM", "PGMs"],
    "palladium": ["palladium"],
    "uranium": ["uranium"],
    "rare-earths": ["rare earth", "rare earths", "rare-earth"],
    "gallium": ["gallium"],
    "germanium": ["germanium"],
    "graphite": ["graphite"],
    "manganese": ["manganese"],
    "wheat": ["wheat"],
    "corn": ["corn", "maize"],
    "soybeans": ["soybean", "soybeans", "soya"],
    "rice": ["rice"],
    "coffee": ["coffee"],
    "cocoa": ["cocoa"],
    "sugar": ["sugar"],
    "palm-oil": ["palm oil"],
    "cotton": ["cotton"],
    "fertilizer": ["fertiliser", "fertilisers", "fertilizer", "fertilizers"],
    "potash": ["potash"],
    "urea": ["urea"],
    "chips": ["semiconductor", "semiconductors", "chipmaker", "chipmakers", "chip exports", "chip export", "chip shortage", "chip supply",
              "chip supplies", "AI chips", "Nvidia chips"],
    "fuels": ["diesel", "gasoline", "petrol", "jet fuel"],
}
# Goods we name in matchers but that the site may not have: checked against core.json.

SITE_NEEDS = {
    "mine": re.compile(r"\bmines?\b|\bmining\b|\bminers?\b|\bpit\b|\bsmelter\b", re.I),
    "port": re.compile(r"\bports?\b|\bharbou?rs?\b|\bterminals?\b|\bdocks?\b|\bdockers\b|\bshipping\b", re.I),
    "oil_gas_field": re.compile(r"\bfields?\b|\boil\b|\bgas\b|\bplatforms?\b|\boffshore\b", re.I),
}
SITE_WORDS = re.compile(
    r"\b(coal|iron|copper|gold|open-?pit|surface|underground|complex|mine|mines|project|operations?|oil|gas|and|condensate|field|asset"
    r"|fields|of|port|the)\b",
    re.I,
)
CHOKEPOINT_ALIASES = {
    "chokepoint-strait-of-hormuz": ["Hormuz"],
    "chokepoint-suez-canal": ["Suez"],
    "chokepoint-bab-el-mandeb": ["Bab al-Mandab", "Bab-el-Mandeb", "Bab el Mandeb", "Red Sea shipping", "Red Sea attacks", "Red Sea"],
    "chokepoint-strait-of-malacca": ["Malacca"],
    "chokepoint-bosporus": ["Bosphorus", "Bosporus"],
    "chokepoint-panama-canal": ["Panama Canal"],
    "chokepoint-taiwan-strait": ["Taiwan Strait"],
    "chokepoint-kerch-strait": ["Kerch"],
}


def _site_base(name: str) -> str:
    """'Escondida Copper Mine' -> 'Escondida'; 'Marun Oil Field (Iran)' -> 'Marun'."""
    name = re.sub(r"\([^)]*\)", " ", name)
    name = re.sub(r"\s+-\s+.*$", "", name) if " - " in name and name.index(" - ") > 3 else name
    words = name.split()
    while words and SITE_WORDS.fullmatch(words[-1]):
        words.pop()
    while words and words[0].lower() in {"the", "port"}:
        words.pop(0)
    return " ".join(words).strip(" ,.-")


def country_points(path: Path) -> dict[str, tuple[float, float]]:
    """The middle of each country's largest piece of land (a rough centre for the map)."""
    out: dict[str, tuple[float, float]] = {}
    for f in json.loads(path.read_text(encoding="utf-8"))["features"]:
        g = f["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        best, best_area = None, -1.0
        for poly in polys:
            ring = poly[0]
            a = cx = cy = 0.0
            for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
                c = x1 * y2 - x2 * y1
                a += c
                cx += (x1 + x2) * c
                cy += (y1 + y2) * c
            if a and abs(a) > best_area:
                best_area, best = abs(a), (round(cx / (3 * a), 3), round(cy / (3 * a), 3))
        if best:
            out[f["properties"]["id"]] = best
    return out


class ThingList(list):
    """The things a headline can name, plus the name index for the database's companies and sites."""
    index: "subjects_mod.NameIndex | None" = None


def load_things(root: Path = ROOT, subjects_csv: Path | None = None) -> ThingList:
    """Everything a headline can be about: the site's own search list, companies.json and,
    when the job has read it from the database, subjects.csv (every listed or site-owning
    company and every named site, by its slug)."""
    core = json.loads((root / "apps/web/public/search/core.json").read_text(encoding="utf-8"))
    points = country_points(root / "apps/web/public/geo/countries-110m.geojson")
    things: list[Thing] = []

    for name, slug, _iso2, kind in core["place"]:
        if kind != "country":
            continue
        lon, lat = points.get(slug, (None, None))
        names = [] if name in COUNTRY_SKIP_NAMES else [name]
        aliases = COUNTRY_ALIASES.get(slug, [])
        aliases = aliases + [a + "s" for a in aliases if re.search(r"(an|i)$", a) and " " not in a and a not in PLACE_WORDS]   # Cubans, Israelis
        lower = [n for n in names + aliases if not (n.isupper() or n in COUNTRY_CASE or n.startswith("U."))]
        exact = [n for n in names + aliases if n not in lower]
        if slug == "TUR":
            things.append(Thing(slug, "country", name, TURKEY, lon, lat, rank=1))
        if lower:
            things.append(Thing(slug, "country", name, _words(lower, case=False), lon, lat, rank=1))
        if exact:
            things.append(Thing(slug, "country", name, _words(exact, case=True), lon, lat, rank=1))

    good_names = {slug: name for name, slug, *_ in core["thing"]}
    for slug, words in GOODS.items():
        if slug not in good_names:
            continue
        upper = [w for w in words if w.isupper() or w in {"Brent", "WTI"}]
        lower = [w for w in words if w not in upper]
        name = re.sub(r"\s*\(.*\)$", "", good_names[slug])
        if lower:
            things.append(Thing(slug, "good", name, _words(lower, case=False)))
        if upper:
            things.append(Thing(slug, "good", name, _words(upper, case=True)))

    for c in json.loads((HERE / "companies.json").read_text(encoding="utf-8"))["companies"]:
        # The page's own address where the company has one that isn't its Global Energy Monitor number
        # ("Samsung" in a headline is co-e100002026623, whose full name no headline writes).
        slug = c.get("slug") or "org-" + c["gem_id"].lower()
        pattern = _words(c["names"], case=True)
        if c.get("not_before"):   # "Samsung SDI" is another company
            pattern = re.compile(pattern.pattern + r"(?!\s+(?:" + "|".join(re.escape(w) for w in c["not_before"]) + r")\b)", pattern.flags)
        if c.get("not_after"):    # "People's Bank of China" is not Bank of China
            pattern = re.compile("".join(r"(?<!\b" + re.escape(w) + r" )" for w in c["not_after"]) + "(?:" + pattern.pattern + ")", pattern.flags)
        needs = re.compile(r"\b(?:" + c["needs"] + r")\b") if c.get("needs") else None
        things.append(Thing(slug, "company", c["name"], pattern, needs=needs))

    seen_bases: dict[str, int] = {}
    sites = []
    for name, slug, kind, _iso2, lon, lat, *_ in core["site"]:
        if kind == "chokepoint":
            names = [name] + CHOKEPOINT_ALIASES.get(slug, [])
            things.append(Thing(slug, "site", name, _words(names, case=False), lon, lat, rank=2))
        elif kind in SITE_NEEDS:
            base = _site_base(name)
            if len(base) < 5 or base.lower() in {"north", "south", "east", "west", "central", "new", "big", "great"}:
                continue
            sites.append((base, name, slug, kind, lon, lat))
            seen_bases[base.lower()] = seen_bases.get(base.lower(), 0) + 1
    country_words = {t.name.lower() for t in things if t.kind == "country"}
    for base, name, slug, kind, lon, lat in sites:
        # Two sites with the same short name, or a site named like a country: we can't tell which, so skip.
        if seen_bases[base.lower()] > 1 or base.lower() in country_words:
            continue
        things.append(Thing(slug, "site", re.sub(r"\s*\(.*\)$", "", name), _words([base], case=True), lon, lat, SITE_NEEDS[kind], rank=3))
    out = ThingList(things)
    if subjects_csv and subjects_csv.exists():
        out.index = subjects_mod.build_index(subjects_mod.read_subjects(subjects_csv), things)
    return out


@dataclass
class Hit:
    thing: Thing
    start: int
    end: int
    text: str        # the words in the headline that named it


# Words for a person that a nationality word can describe ("Australian expert", "Chinese-born scientist").
PERSON_WORDS = re.compile(
    r"\s*(?:-born\s+|-american\s+|-british\s+)?(?:expert|experts|scientist|scientists|researcher|researchers|professor|academic|economist|economists|analyst|analysts|"
    r"journalist|journalists|reporter|author|writer|engineer|engineers|geologist|geologists|doctor|doctors|tourist|tourists|student|students|"
    r"national|nationals|citizen|citizens|man|woman|men|women|boy|girl|teen|teenager|actor|actress|singer|star|athlete|player|"
    r"billionaire|businessman|businesswoman|entrepreneur|investor|mother|father|-born)\b",
    re.I,
)


def _describes_person(title: str, h: "Hit") -> bool:
    """A nationality word (not the country's own name) followed by a word for a person."""
    word = h.text
    if word.lower() == h.thing.name.lower() or " " in word.strip() and not word.lower().startswith(("south ", "north ")):
        return False
    if not re.search(r"(?:an|ian|ish|ese|i|ch|ic)$", word, re.I):
        return False
    return bool(PERSON_WORDS.match(title, h.end))


# Oils that are eaten, not burnt, and a wildfire with a company's name (news check, 2 Jan 2027). The site has the same
# rules for stories already stored: apps/web/src/lib/newsTags.ts. Change both together.
_FOOD_OIL = re.compile(r"\b(edible|palm|olive|cooking|vegetable|soy(a|bean)?|sunflower|coconut|rapeseed|canola|mustard|peanut|groundnut|corn|sesame) $", re.I)
_EATON_FIRE = re.compile(r"\bEaton (canyon )?(wild)?fires?\b", re.I)


def _another_thing(title: str, h: "Hit") -> bool:
    if h.thing.slug == "oil" and _FOOD_OIL.search(title[:h.start]):
        return True
    return h.thing.kind == "company" and h.text.lower().startswith("eaton") and bool(_EATON_FIRE.match(title, h.start))


def find_hits(title: str, things: list[Thing]) -> list[Hit]:
    """What a headline names, in the order it names them, with the words that named each one.
    A name inside a longer name is not counted: "Anglo American" is the company, not America."""
    hits: list[Hit] = []
    for t in things:
        if t.pattern is None or (t.needs is not None and not t.needs.search(title)):
            continue
        for m in t.pattern.finditer(title):
            hits.append(Hit(t, m.start(), m.end(), m.group(0)))
    index = getattr(things, "index", None)
    if index is not None:
        hits += [Hit(t, a, b, title[a:b]) for t, a, b in index.search(title)]
    # "Australian expert" or "Indian-born chief" describes a person, not where the story happens
    # (an Indian mine blast was filed under Australia because its headline quoted an Australian expert).
    hits = [h for h in hits if not (h.thing.kind == "country" and _describes_person(title, h))]
    hits = [h for h in hits if not _another_thing(title, h)]
    kept = [h for h in hits
            if not any(o.thing.slug != h.thing.slug and o.start <= h.start and o.end >= h.end and (o.end - o.start) > (h.end - h.start)
                       for o in hits)]
    first: dict[str, Hit] = {}
    for h in sorted(kept, key=lambda h: (h.start, -(h.end - h.start))):
        first.setdefault(h.thing.slug, h)
    return list(first.values())


# "Australian expert says ...": a country named only as the nationality of someone quoted is not where
# the story happened (desktop review 28 Dec: an Indian mine blast filed under Australia).
QUOTED_PERSON = re.compile(
    r"\s+(experts?|analysts?|scientists?|economists?|researchers?|professors?|academics?|commentators?|"
    r"journalists?|authors?|academy|university|think[- ]tank|study|report|media|press|newspaper)\b",
    re.I,
)


def drop_quoted_nationals(title: str, hits: list[Hit]) -> list[Hit]:
    """Leave out a country named only as the nationality of a commentator, when the headline names something else."""
    def quoted(h: Hit) -> bool:
        return h.thing.kind == "country" and h.text[:1].isupper() and h.text.endswith(("an", "ese", "ish", "i")) \
            and bool(QUOTED_PERSON.match(title, h.end))
    keep = [h for h in hits if not quoted(h)]
    return keep if keep and len(keep) < len(hits) else hits


def find_things(title: str, things: list[Thing]) -> list[Thing]:
    """What a headline names, in the order it names them."""
    return [h.thing for h in find_hits(title, things)]


# Where it happened leads over who did it: "US strikes on Cuba" is put at Cuba, "British copper mine in
# Chile" at Chile (test report 29 Dec 2026, L8). The site has the same rule (newsScene.ts).
HAPPENS = {"conflict", "accident", "disaster", "strike", "outage", "sanctions"}
_AREA = r"(?:the )?(?:(?:north|south|east|west|southern|northern|eastern|western|central) )?$"
_SCENE_LEAD = re.compile(r"\b(?:in|on|off|against|near|across|inside|attack|attacks|attacked|bombs|bombed|invades|invaded) " + _AREA, re.I)
_SANCTION_LEAD = re.compile(r"\b(?:on|against|in) " + _AREA, re.I)


# A place inside a country, after its name: "Russia's border Kursk region", "Ukraine's Zaporizhzhia".
_INSIDE = re.compile(
    r"['’]s (?:[\w-]+ ){0,3}?(?:regions?|provinces?|oblast|city|capital|ports?|border|coast|north\w*|south\w*|east\w*|west\w*|interconnector|grid"
    r"|airspace|waters|refiner(?:y|ies)|Zapori\w+|Kharkiv|Odes+a|Kherson|Donetsk|Dnipro|Kyiv|Kursk|Belgorod|Bryansk|Crimea)\b", re.I)
# Who attacked, by nationality, before the word for the attack: "Ukrainian drone attack".
_ATTACKER = {"RUS": "Russian", "UKR": "Ukrainian", "USA": r"US|U\.S\.|American", "ISR": "Israeli", "IRN": "Iranian", "IND": "Indian", "PAK": "Pakistani"}
_ATTACK = r"(?:[\w-]+ ){0,3}?(?:strikes?|attacks?|missiles?|drones?|shelling|bombs?|bombing|raids?)"


def attacked_country(title: str, countries: list[Thing]) -> Thing | None:
    """"Russian strikes kill four in battered southern Ukrainian city": one side attacked and only one other country is named."""
    by = [c for c, w in _ATTACKER.items() if re.search(rf"\b(?:{w}) {_ATTACK}\b", title)]
    slugs = {t.slug for t in countries}
    if len(by) != 1 or len(slugs) != 2:
        return None
    for t in countries:
        if t.slug != by[0] and not any(re.match(r" (?:says?|said|warns?|claims?|officials?|military)\b", title[m.end():]) for m in t.pattern.finditer(title)):
            return t
    return None


def scene(title: str, about: list[Thing], kind: str | None) -> Thing | None:
    """The country a headline says it happened in or was done to, when it names two or more. None when it does not say."""
    countries = [t for t in about if t.kind == "country" and t.pattern is not None]
    if len(countries) < 2 or kind not in HAPPENS:
        return None
    lead = _SANCTION_LEAD if kind == "sanctions" else _SCENE_LEAD
    best: tuple[int, Thing] | None = None
    for t in countries:
        for m in t.pattern.finditer(title):
            word = m.group(0)
            # "on Russia's orders" and "in Russian hands" do not say where.
            if (re.match(r"['’\-]", title[m.end():]) and not _INSIDE.match(title, m.end())) or (word.lower() != t.name.lower() and re.search(r"(?:an|ian|ish|ese|i)$", word, re.I)):
                continue
            if lead.search(title[:m.start()]) and (best is None or m.start() < best[0]):
                best = (m.start(), t)
    if best:
        return best[1]
    return attacked_country(title, countries) if kind == "conflict" else None


# ---------------------------------------------------------------- articles -> events


# ---------------------------------------------------------------- trusted outlets

# Only stories that a trusted outlet ran are kept (Troy, 2026-12-03). The list is shared with
# the website: apps/web/src/lib/trustedSources.json. When the first website to run a story is
# not trusted but a later one is, the trusted one becomes the link.
_TRUSTED_FILE = Path(__file__).resolve().parents[3] / "apps" / "web" / "src" / "lib" / "trustedSources.json"


def load_trusted(path: Path = _TRUSTED_FILE) -> set[str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {d for g in data["groups"] for d, _name in g["outlets"]}


TRUSTED: set[str] = load_trusted() if _TRUSTED_FILE.exists() else set()
# "filterOn" in the same file: false keeps every story (trusted outlets still become the link)
# until Troy switches the trusted-only rule on.
FILTER_ON: bool = bool(json.loads(_TRUSTED_FILE.read_text(encoding="utf-8")).get("filterOn", True)) if _TRUSTED_FILE.exists() else False


def is_trusted(domain: str, trusted: set[str] | None = None) -> bool:
    """reuters.com, uk.reuters.com and www.reuters.com all count as reuters.com."""
    pool = TRUSTED if trusted is None else trusted
    d = (domain or "").lower().strip()
    while d:
        if d in pool:
            return True
        if "." not in d:
            return False
        d = d.split(".", 1)[1]
    return False


@dataclass
class Event:
    id: str
    seen_at: str                 # ISO time GDELT first saw the story
    title: str
    url: str
    domain: str
    source_country: str | None
    type: str
    about: list[Thing]
    lon: float | None = None
    lat: float | None = None
    place: Thing | None = None
    also: list[dict] = field(default_factory=list)   # the same story on other websites
    tone: float | None = None    # GDELT's average tone of the story: below 0 negative, above 0 positive
    matched: dict[str, str] = field(default_factory=dict)   # slug -> the headline's words that named it
    bare: bool = False           # names only a country and no word about the economy: kept only as a big story
    outlets: set[str] = field(default_factory=set)   # websites that ran it, beyond the 8 kept in "also"

    @property
    def day(self) -> str:
        return self.seen_at[:10]


def _seen(s: str) -> str:
    """GDELT '20261201T231500Z' -> '2026-12-01T23:15:00Z'."""
    try:
        return datetime.strptime(s, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError):
        return ""


def clean_title(t: str) -> str:
    t = re.sub(r"\s+", " ", t or "").strip()
    # "Headline - Website Name" / "Headline | Website": drop the website part.
    t = re.sub(r"\s+[|–—-]\s+[^|–—-]{2,40}$", "", t) if len(t) > 50 else t
    return t


def _tokens(t: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", t.lower()) if len(w) > 2}


# Translated (Chinese-language) stories carry no English headline, so their kind comes from the
# themes GDELT found in its own English translation. Only themes that name one kind clearly.
THEME_KIND: list[tuple[str, str]] = [
    ("SANCTIONS", "sanctions"),
    ("ARMEDCONFLICT", "conflict"),
    ("NATURAL_DISASTER", "disaster"),
    ("MANMADE_DISASTER", "accident"),
    ("STRIKE", "strike"),
    ("PROTEST", "protest"),
]
TRANSLATED_NOTE = " (Chinese-language report)"


def theme_kind(themes: list[str]) -> str | None:
    for prefix, kind in THEME_KIND:
        if any(t == prefix or t.startswith(prefix + "_") for t in themes):
            return kind
    return None


def translated_survey(articles: list[dict], things: list[Thing], top: int = 25) -> dict:
    """What the Chinese-language stream would add, for a person to check before it is switched on:
    outlets, organisations, themes, and the stories whose organisations name something on our map."""
    rows = [a for a in articles if (a.get("language") or "English") != "English" and a.get("orgs") is not None]
    named = []
    for a in rows:
        hits = [h.thing for h in find_hits("; ".join(o.title() for o in a["orgs"]), things)]
        on_map = [t.slug for t in hits if t.kind in ("company", "site", "good")]
        if on_map:
            named.append({"title": a.get("title"), "domain": a.get("domain"), "kind": theme_kind(a.get("themes") or []),
                          "about": on_map[:6], "trusted": is_trusted(a.get("domain") or "")})
    return {
        "stories": len(rows),
        "about_china": sum("CH" in (a.get("countries") or []) for a in rows),
        "naming_something_on_our_map": len(named),
        "with_a_kind": sum(1 for n in named if n["kind"]),
        "from_trusted_outlets": sum(1 for n in named if n["trusted"]),
        "outlets": collections.Counter(a.get("domain") for a in rows).most_common(top),
        "organisations": collections.Counter(o for a in rows for o in a["orgs"]).most_common(top),
        "themes": collections.Counter(t for a in rows for t in (a.get("themes") or [])).most_common(top),
        "examples": named[-40:],
    }


def to_events(articles: list[dict], things: list[Thing], trusted: set[str] | None = None,
              company_kinds: bool = True, translated: bool = False,
              recent: list[dict] | None = None) -> tuple[list[Event], dict]:
    """GDELT articles -> events, plus counts of what was kept and why the rest were not."""
    counts = {"articles": len(articles), "not_english": 0, "no_event_words": 0, "nothing_on_our_map": 0,
              "not_about_the_economy": 0, "not_about_a_company": 0, "same_story": 0, "events": 0}
    events: list[Event] = []
    seen_urls: set[str] = set()
    for a in sorted(articles, key=lambda a: a.get("seendate", "")):
        url = (a.get("url") or "").strip()
        if not url.startswith(("http://", "https://")) or url in seen_urls:
            continue
        seen_urls.add(url)
        foreign = (a.get("language") or "English") != "English"
        if foreign and not (translated and a.get("orgs") is not None):
            counts["not_english"] += 1
            continue
        if foreign:
            # Chinese-language story: kind from GDELT's themes, names from its organisations, and only
            # when it names a company, site or good on our map (a country alone is not enough).
            title = clean_title(a.get("title", ""))
            kind = theme_kind(a.get("themes") or [])
            if INVESTMENT_TIPS.search(title):
                counts["share_tips_left_out"] = counts.get("share_tips_left_out", 0) + 1
                continue
            if not title or not kind:
                counts["translated_no_kind"] = counts.get("translated_no_kind", 0) + 1
                continue
            hits = [h for h in find_hits("; ".join(o.title() for o in a["orgs"]), things) if h.thing.kind != "country"]
            if not hits:
                counts["translated_nothing_on_our_map"] = counts.get("translated_nothing_on_our_map", 0) + 1
                continue
            title = title[:300] + TRANSLATED_NOTE
            counts["translated_kept"] = counts.get("translated_kept", 0) + 1
        else:
            title = clean_title(a.get("title", ""))
            if len(title) < 15:
                counts["no_event_words"] += 1
                continue
            if INVESTMENT_TIPS.search(title):
                counts["share_tips_left_out"] = counts.get("share_tips_left_out", 0) + 1
                continue
            kind = classify(title)
            hits = None
            if kind not in ("conflict", "sanctions", "trade_restriction") and re.search(r"\b(strikes?|bomb|raids?|invades)", title, re.I):
                hits = find_hits(title, things)
                if armed_strike(title, hits):
                    kind = "conflict"
            if not kind:
                counts["no_event_words"] += 1
                continue
            hits = drop_quoted_nationals(title, find_hits(title, things) if hits is None else hits)
        about = [h.thing for h in hits]
        if not about:
            counts["nothing_on_our_map"] += 1
            continue
        if kind in COMPANY_TYPES and not company_kinds:
            counts["company_kinds_off"] = counts.get("company_kinds_off", 0) + 1
            continue
        if kind in COMPANY_TYPES and not any(t.kind == "company" or (t.kind == "site" and not t.slug.startswith("chokepoint-")) for t in about):
            counts["not_about_a_company"] += 1
            continue
        bare = False
        if kind in ECONOMY_NEEDED and not any(t.kind != "country" for t in about) and not ECONOMY.search(title):
            counts["not_about_the_economy"] += 1
            if not may_be_big(kind, title):
                continue
            bare = True   # held back: kept only if it turns out to be a big story
        place = max((t for t in about if t.rank and t.lon is not None), key=lambda t: t.rank, default=None)
        hit = struck_country(title, hits) if kind == "conflict" and (place is None or place.rank == 1) else None
        if hit is not None and hit.lon is not None:
            place = hit
        elif place and place.kind == "country":
            place = scene(title, about, kind) or place
        seen_at = _seen(a.get("seendate", ""))
        if not seen_at:
            continue
        ev = Event(
            id=hashlib.sha1(url.encode()).hexdigest()[:16],
            seen_at=seen_at,
            title=title,
            url=url,
            domain=(a.get("domain") or "").lower()[:100],
            source_country=a.get("sourcecountry") or None,
            type=kind,
            about=about,
            lon=place.lon if place else None,
            lat=place.lat if place else None,
            place=place,
            tone=a.get("tone"),
            matched={h.thing.slug: h.text[:120] for h in hits},
            bare=bare,
        )
        twin = _same_story(ev, events)
        if twin:
            counts["same_story"] += 1
            twin.outlets.add(ev.domain)
            _add_source(twin, ev, trusted)
            continue
        events.append(ev)
    # Only stories that a trusted outlet ran (when the rule is on; tests pass their own list).
    on = FILTER_ON if trusted is None else True
    kept = [e for e in events if not on or is_trusted(e.domain, trusted)]
    counts["not_a_trusted_outlet"] = len(events) - len(kept)
    big = big_stories(kept, trusted, recent or [])
    counts["big_stories"] = len(big)
    counts["not_about_the_economy"] -= len(big)
    kept = [e for e in kept if not e.bare or e.id in big]
    counts["events"] = len(kept)
    return kept, counts


# ---------------------------------------------------------------- the big story rule

BIG_KINDS = {"conflict", "disaster", "outage", "protest", "strike"}
BIG_OUTLETS = 3      # different trusted outlets on the same country and kind of event ...
BIG_HOURS = 3        # ... within this many hours
BIG_PER_SLOT = 2     # at most this many headlines a country every BIG_HOURS (the most widely run) ...
BIG_PER_DAY = 10     # ... and this many in any 24 hours, so one war never fills the page

# Comment, questions and explainers: fine to read, but not the event itself.
SOFT = re.compile(
    r"\?|\bfact[- ]?check|\bopinion\b|\banalysis\b|\beditorial\b|^(how|why|what|who|when|where|did|does|is|are|can|could|will|should)\b|\bexplain(ed|er|s)\b"
    r"|\bin (pictures|photos)\b|\b(watch|video|podcast|letters?|cartoon|review|recap|briefing|wrap)\b|\banniversary\b|\bpolls?\b|\bpresidential hopes\b|\bcolumn\b"
    r"|\blook back\b|\bhistory of\b|\byears? (ago|since|after)\b|\bpolymarket\b|\bbets?\b|\bfather\b|\bcamera\b|\brecalling\b|^from\b|\bremember(s|ed|ing)?\b"
    # Crime and a bank's or app's own trouble: not a country's big event.
    r"|\b(gunm[ae]n|shooting|shot|stabb\w+|murder\w*|boyfriend|girlfriend|husband|wife|gofundme|suspects?|sentenced)\b|\bcyber|\bransomware\b|\bhack\w*|\bbank\w*\b|\w+bank\b",
    re.I,
)
# A held-back "conflict" must be armed force between or inside countries, not any "attack".
WARFARE = re.compile(
    r"\b(air ?)?strikes?\b|\bmilitary\b|\bmissiles?\b|\bdrones?\b|\btroops\b|\bwar(planes?|ships?)?\b|\binva(sion|d\w+)\b|\bbomb(s|ed|ing|ings|er|ers|ards?|arded|ardment)?\b"
    r"|\bcoup\b|\bmartial law\b|\barmy\b|\bnav(y|al)\b|\bblockade[sd]?\b|\brockets?\b|\bshelling\b|\bUS attacks?\b|\bU\.S\. attacks?\b|\bRussian attacks?\b|\bIsraeli attacks?\b|\bclashes\b",
    re.I,
)


def may_be_big(kind: str, title: str) -> bool:
    return kind in BIG_KINDS and not SOFT.search(title) and (kind != "conflict" or bool(WARFARE.search(title)))


def _lands(ev: Event) -> list[str]:
    return [t.slug for t in ev.about if t.kind == "country"]


def big_stories(kept: list[Event], trusted: set[str] | None, recent: list[dict]) -> set[str]:
    """The ids of the held-back headlines that are big stories. recent: what the database already holds from the
    last day ({"seen_at", "type", "slug", "title"}), so hourly runs share one daily limit and do not repeat a headline."""
    said: dict[str, list[tuple[float, set[str]]]] = {}
    for r in recent:
        said.setdefault(r["slug"], []).append((_epoch(r["seen_at"]), _tokens(r["title"])))
    # Every trusted report on a country and kind, held back or not, shows how big the story is.
    reports: dict[tuple[str, str], list[tuple[float, str]]] = {}
    for e in kept:
        for land in _lands(e):
            for d in {e.domain, *(x["domain"] for x in e.also), *e.outlets}:
                if is_trusted(d, trusted):
                    reports.setdefault((land, e.type), []).append((_epoch(e.seen_at), d))

    def widely_run(e: Event) -> int:
        return sum(is_trusted(d, trusted) for d in {e.domain, *(x["domain"] for x in e.also), *e.outlets})

    out: set[str] = set()
    span = BIG_HOURS * 3600
    for e in sorted((e for e in kept if e.bare), key=lambda e: (int(_epoch(e.seen_at) // span), -widely_run(e), e.seen_at)):
        t = _epoch(e.seen_at)
        words = _tokens(e.title)
        ok = False
        full = False
        for land in _lands(e):
            near = {d for u, d in reports.get((land, e.type), []) if abs(u - t) <= span}
            ok = ok or len(near) >= BIG_OUTLETS
        # The limits count for the country the story is most about: the one with the most reports.
        land = max(_lands(e), key=lambda s: len(reports.get((s, e.type), [])))
        before = said.get(land, [])
        if sum(int(u // span) == int(t // span) for u, _ in before) >= BIG_PER_SLOT or sum(abs(t - u) < 86400 for u, _ in before) >= BIG_PER_DAY:
            full = True
        repeat = any(w and words and len(w & words) / len(w | words) >= 0.4 for u, w in before if abs(t - u) < 2 * 86400)
        if ok and not full and not repeat:
            out.add(e.id)
            said.setdefault(land, []).append((t, words))
    return out


def _add_source(twin: Event, ev: Event, trusted: set[str] | None) -> None:
    """The same story on another website: a trusted website becomes the link if the story had none yet."""
    if ev.domain == twin.domain or any(x["domain"] == ev.domain for x in twin.also):
        return
    if is_trusted(ev.domain, trusted) and not is_trusted(twin.domain, trusted):
        twin.also.insert(0, {"domain": twin.domain, "url": twin.url})
        # The trusted website's own headline and what it names come with it, never the first website's wording.
        twin.domain, twin.url, twin.title, twin.about, twin.matched = ev.domain, ev.url, ev.title, ev.about, ev.matched
        twin.place, twin.lon, twin.lat, twin.tone, twin.bare = ev.place, ev.lon, ev.lat, ev.tone, ev.bare
    elif len(twin.also) < 8:
        twin.also.append({"domain": ev.domain, "url": ev.url})
    elif is_trusted(ev.domain, trusted):
        # The list is full: a trusted website takes the place of the last untrusted one.
        for i in range(len(twin.also) - 1, -1, -1):
            if not is_trusted(twin.also[i]["domain"], trusted):
                twin.also[i] = {"domain": ev.domain, "url": ev.url}
                break
    del twin.also[8:]


def _same_story(ev: Event, events: list[Event]) -> Event | None:
    """An earlier event that is the same story: same kind, a shared subject, close headline, within two days."""
    mine = _tokens(ev.title)
    slugs = {t.slug for t in ev.about}
    for other in reversed(events[-400:]):
        if other.type != ev.type or not slugs & {t.slug for t in other.about}:
            continue
        if abs(_epoch(other.seen_at) - _epoch(ev.seen_at)) > 2 * 86400:
            continue
        theirs = _tokens(other.title)
        if mine and theirs and len(mine & theirs) / len(mine | theirs) >= 0.5:
            return other
    return None


def drop_known(events: list[Event], known: list[dict]) -> list[Event]:
    """Leaves out stories the database already holds, so a run can look back over hours an earlier run has read (the big
    story rule needs several outlets, which rarely all publish in the same half hour) without adding a story twice.
    known: one row a story a subject: id, seen_at, type, slug, title."""
    held: dict[str, Event] = {}
    for r in known:
        ev = held.setdefault(r["id"], Event(id=r["id"], seen_at=r["seen_at"], title=r["title"], url="", domain="", source_country=None, type=r["type"], about=[]))
        ev.about.append(Thing(slug=r["slug"], kind="country", name=r["slug"], pattern=None))
    stories = list(held.values())
    return [e for e in events if e.id not in held and _same_story(e, stories) is None]


def _epoch(iso: str) -> float:
    return datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()


# ---------------------------------------------------------------- SQL


def _q(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, (int, float)):
        return repr(v)
    return "'" + str(v).replace("'", "''") + "'"


KEEP_TAGGED_DAYS = 365


def to_sql(events: list[Event], window_days: int, max_rows: int, run_end: str, counts: dict) -> str:
    """Adds new events (an event already loaded keeps its row, with its 'also' list topped up) and
    removes events older than the window, then keeps at most max_rows. One transaction."""
    lines = ["-- Made by data/pipelines/events/run.py. Safe to run more than once.", "set search_path = public;"]
    for ev in events:
        lines.append(
            "insert into news_event (id, day, seen_at, title, url, domain, source_country, event_type, sources, also, tone, lon, lat, place_slug, place_name) values ("
            + ", ".join([_q(ev.id), _q(ev.day), _q(ev.seen_at), _q(ev.title[:400]), _q(ev.url[:1000]), _q(ev.domain), _q(ev.source_country),
                         _q(ev.type), str(1 + len(ev.also)), _q(json.dumps(ev.also)) + "::jsonb", _q(ev.tone), _q(ev.lon), _q(ev.lat),
                         _q(ev.place.slug if ev.place else None), _q(ev.place.name if ev.place else None)])
            + ") on conflict (id) do nothing;"
        )
        for pos, t in enumerate(ev.about):
            lines.append(
                f"insert into news_event_about (event_id, slug, kind, name, pos, matched) values ({_q(ev.id)}, {_q(t.slug)}, {_q(t.kind)}, {_q(t.name)}, {pos}, {_q(ev.matched.get(t.slug))}) on conflict do nothing;"
            )
    lines += [
        # Stories tagged to a company or site stay a year (company and site pages offer "older news, up to a
        # year", and the news backfill loads three months of them); the rest go after the window.
        f"delete from news_event e where e.day < (current_date - {int(window_days)}) and (e.day < current_date - {KEEP_TAGGED_DAYS} or not exists "
        "(select 1 from news_event_about a where a.event_id = e.id and a.kind in ('company', 'site')));",
        f"delete from news_event where id in (select e.id from news_event e where not exists (select 1 from news_event_about a "
        f"where a.event_id = e.id and a.kind in ('company', 'site')) order by e.seen_at desc offset {int(max_rows)});",
        "insert into news_meta (id, updated_at, last_query_end, window_days, source_name, source_url, last_run) values (1, now(), "
        + f"{_q(run_end)}, {int(window_days)}, {_q(SOURCE_NAME)}, {_q(SOURCE_URL)}, {_q(json.dumps(counts))}::jsonb) "
        + "on conflict (id) do update set updated_at = excluded.updated_at, last_query_end = excluded.last_query_end, "
        + "window_days = excluded.window_days, source_name = excluded.source_name, source_url = excluded.source_url, last_run = excluded.last_run;",
    ]
    return "\n".join(lines) + "\n"


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))
