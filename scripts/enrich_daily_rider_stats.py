#!/usr/bin/env python3
"""Read-only metadata enrichment from netkeirin's published race entry table.

Full race identity and all 7/9 rider identities must match the existing
Google-backed daily feed before any metrics are attached. All values carry
the original source URL and the published ~4-month statistical window.
Never writes daily Sheets, V99 or formal verified feeds.
"""
import argparse
import hashlib
import json
import re
import sys
import unicodedata
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

from discover_tospo_races import VENUE_CODES
from auto_daily_results import RIDER_NAME_ALIASES, canonical_rider_name, canonical_prefecture

JST=ZoneInfo("Asia/Tokyo")
SCHEMA="ki-daily-rider-statistics-v1"
PUBLISHED_WINDOW="直近4か月（netkeirin掲載値）"
HEADERS=["枠","車","","本紙","選手名","競走得点","脚質","S","H","B","逃げ",
         "まくり","差し","マーク","1着","2着","3着","着外","勝率","2連対率",
         "3連対率","ギヤ倍数","選手コメント"]
FIELDS={5:"score",6:"style",7:"s",8:"h",9:"b",10:"escape",11:"sprint",
        12:"difference",13:"mark",14:"first",15:"second",16:"third",
        17:"other",18:"winRate",19:"top2Rate",20:"top3Rate"}
COUNT_FIELDS={"s","h","b","escape","sprint","difference","mark","first","second","third","other"}
RATE_FIELDS={"winRate","top2Rate","top3Rate"}

def clean(value):
    return unicodedata.normalize("NFKC",str(value or "")).replace("\u3000"," ").strip()

def compare_name(value):
    return re.sub(r"\s+","",clean(value))

def source_url(race):
    try:
        if race["track"] not in VENUE_CODES or not 1<=race["race"]<=12:
            return None
        if not re.fullmatch(r"20\d{2}-\d{2}-\d{2}",race["date"]):
            return None
        code=VENUE_CODES[race["track"]]
        return "https://keirin.netkeiba.com/race/entry/?race_id="+race["date"].replace("-","")+code+f'{race["race"]:02d}'
    except (KeyError,TypeError):
        return None

def signature(race):
    entries=race.get("entries") or []
    if len(entries) not in (7,9):
        return None
    try:
        if sorted(x["number"] for x in entries)!=list(range(1,len(entries)+1)):
            return None
        if any(not x.get("name") or not x.get("prefecture") or not x.get("period") for x in entries):
            return None
        identity=[[x["number"],compare_name(x["name"]),clean(x["prefecture"]),
                   clean(x["period"]).removesuffix("期")] for x in sorted(entries,key=lambda e:e["number"])]
        return hashlib.sha256(json.dumps([race["date"],race["track"],race["race"],identity],
                ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
    except (KeyError,TypeError):
        return None

ROBOTS_AGENT="KEIRIN-INSIGHT-Research/1.0 (racecard stat read-only)"

@lru_cache(maxsize=1)
def robots_policy():
    """Check this source's robots policy once per batch, not once per race."""
    resp=requests.get("https://keirin.netkeiba.com/robots.txt",
                      headers={"User-Agent":ROBOTS_AGENT},timeout=15)
    if resp.status_code==200:
        parser=RobotFileParser()
        parser.parse(resp.text.splitlines())
        return parser
    if resp.status_code in (404,410):
        return None
    raise ValueError("Source robots permission uncertain")

def fetch(url):
    u=urlsplit(url)
    if u.scheme!="https" or u.netloc!="keirin.netkeiba.com" or u.path!="/race/entry/":
        raise ValueError("Unsupported netkeirin URL")
    parser=robots_policy()
    if parser is not None and not parser.can_fetch(ROBOTS_AGENT,url):
        raise ValueError("Source robots policy does not allow racecard")
    page=requests.get(url,headers={"User-Agent":ROBOTS_AGENT},timeout=20)
    page.raise_for_status()
    if len(page.content)>3_000_000:
        raise ValueError("Racecard too large")
    return page.text

class SourceShapeError(ValueError):
    """A hold with fixed diagnostic codes safe to retain in the cache."""

    def __init__(self, message, *details):
        super().__init__(message)
        self.details = details


# Daily-only reference parser; never a formal K-Dreams forecast source.
def netkeirin_groups(soup, size):
    blocks = soup.select(".DeployYosoIn .DeployYosoWrap > .DeployBox")
    if len(blocks) != 1 or size not in (7, 9):
        return None
    groups, current = [], []
    for item in blocks[0].find_all(recursive=False):
        if item.name != "div" or item.get("class") != ["DeployInBox"]:
            return None
        children = item.find_all(recursive=False)
        if len(children) != 1 or children[0].get("class") != ["Shaban_InBox"]:
            return None
        box = children[0]
        numbers = box.select(".Shaban_Num")
        separators = box.select(".WakuSeparat")
        if len(separators) == 1 and not numbers and not box.get_text(strip=True):
            if not current:
                return None
            groups.append(current)
            current = []
        elif len(numbers) == 1 and not separators:
            n = numbers[0].get_text(strip=True)
            if not re.fullmatch(r"[1-9]", n):
                return None
            current.append(int(n))
        else:
            return None
    if not current:
        return None
    groups.append(current)
    return groups if sorted(n for g in groups for n in g) == list(range(1, size+1)) else None


def extract(html,race,url,with_groups=False):
    soup=BeautifulSoup(html,"html.parser")
    title=clean(soup.title.get_text(" ",strip=True) if soup.title else "")
    y,m,d=map(int,race["date"].split("-"))
    checks = {
        "title_venue": race["track"] in title,
        "title_date": bool(re.search(rf"{y}年\s*0?{m}月\s*0?{d}日", title)),
        "title_race_number": bool(re.search(rf"(?<!\d){race['race']}\s*R(?!\d)", title)),
    }
    missing = [field for field, matches in checks.items() if not matches]
    if missing:
        raise SourceShapeError("Race title does not prove meeting/date/race", *missing)
    tables=[]
    source_tables = soup.select("table.RaceCard_Table")
    for table in source_tables:
        head=table.select_one("tr.Header")
        if not head:continue
        labels=[clean(c.get_text(" ",strip=True)).replace(" ","").replace("｜","ー")
                for c in head.find_all(["th","td"],recursive=False)]
        check=[clean(x).replace(" ","").replace("｜","ー") for x in HEADERS]
        if (len(labels)==len(check) and labels[4].startswith("選手名")
                and "府県" in labels[4] and "期別" in labels[4]
                and all(labels[i]==check[i] for i in range(len(check)) if i!=4)):
            tables.append(table)
    if len(tables)!=1:
        detail = "table_missing" if not source_tables else (
            "table_header_mismatch" if not tables else "table_ambiguous")
        raise SourceShapeError("Unique full-name racecard table not found", detail)
    table=tables[0]
    recorded=[]
    for row in table.select("tr.PlayerList"):
        cells=row.find_all("td",recursive=False)
        if len(cells)!=len(HEADERS):
            raise SourceShapeError("Racecard column count changed", "table_row_width")
        car=clean(cells[1].get_text(" ",strip=True))
        if not car.isdigit() or not 1<=int(car)<=9:
            raise ValueError("Invalid car number in source")
        info=clean(cells[4].get_text(" ",strip=True))
        # Full display name is between the katakana reading and favorite link,
        # followed by the prefecture, age and rider training cohort.
        match=re.search(r"^[ァ-ヴー・\s]+\s+(.+?)\s+お気に入り選手\s+(\S+)\s+\d+歳\s+(\d+)期\b",info)
        if not match:raise ValueError("Full rider identity not exposed")
        name,prefecture,period=match.groups()
        values={}
        for index,key in FIELDS.items():
            raw=clean(cells[index].get_text(" ",strip=True))
            if key=="score":
                if not re.fullmatch(r"\d{2,3}\.\d{2}",raw):raise ValueError("No score")
                values[key]=raw
            elif key=="style":
                match_style=re.fullmatch(r"(?:[123]\s*)?(逃|両|追)",raw)
                if not match_style:raise ValueError("No valid riding style")
                values[key]=match_style.group(1)
            elif key in COUNT_FIELDS:
                if not re.fullmatch(r"\d{1,3}",raw):raise ValueError("Missing count "+key)
                values[key]=int(raw)
            elif key in RATE_FIELDS:
                if not re.fullmatch(r"(?:100(?:\.0)?|\d{1,2}(?:\.\d+)?)%",raw):
                    raise ValueError("Missing rate "+key)
                values[key]=raw
        recorded.append({"number":int(car),"name":name,"prefecture":prefecture,
                         "period":period,**values})
    entries=race["entries"]
    if len(recorded)!=len(entries) or len(recorded) not in (7,9):
        raise ValueError("Rider row count does not match Google-backed feed")
    expected={x["number"]:x for x in entries}
    if set(x["number"] for x in recorded)!=set(expected):
        raise ValueError("Car number coverage conflict")
    for source in recorded:
        original=expected[source["number"]]
        mismatches=[]
        if canonical_rider_name(source["name"])!=canonical_rider_name(original["name"]):mismatches.append("name")
        if canonical_prefecture(source["prefecture"])!=canonical_prefecture(original["prefecture"]):mismatches.append("prefecture")
        if clean(source["period"])!=clean(original["period"]).removesuffix("期"):mismatches.append("period:"+clean(source["period"])+" / "+clean(original["period"]))
        if mismatches:
            raise ValueError("Rider identity mismatch in source car "+str(source["number"])+": "+",".join(mismatches))
    metrics={str(x["number"]):{k:v for k,v in x.items()
             if k not in ("number","name","prefecture","period")} for x in recorded}
    if with_groups:
        groups=netkeirin_groups(soup,len(entries))
        # Do not present a girls race as seven tactical singletons.
        if re.search(r"ガールズ|Ｌ級|L級",title) or clean(race.get("className")).startswith("L"):
            groups=None
        return metrics,groups
    return metrics

def hold_reason(exc):
    """Stable diagnostic category; never store exception text or page content."""
    message=str(exc)
    if "Race title does not prove" in message:
        return "race_identity_unproven"
    if "Unique full-name racecard table not found" in message or "Racecard column count changed" in message:
        return "source_table_shape"
    if "Full rider identity not exposed" in message:
        return "source_rider_identity_missing"
    if "Rider identity mismatch" in message or "Car number coverage conflict" in message:
        return "rider_identity_conflict"
    if "Rider row count does not match" in message:
        return "incomplete_source_field"
    if "Missing " in message or "No score" in message or "No valid riding style" in message:
        return "source_stat_missing"
    if "robots" in message.lower() or "permission" in message.lower():
        return "source_access_policy"
    if isinstance(exc,requests.exceptions.RequestException):
        return "source_transport"
    return "unclassified_source_error"

def enrichment_priority(race, now):
    """Ordering only: does not prove a pre-race observation or permit writes."""
    today = now.astimezone(JST).date()
    day = datetime.strptime(race["date"], "%Y-%m-%d").date()
    start = race.get("startTime")
    clock = None
    if isinstance(start, str) and re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", start) and race.get("startTimeSourceUrl"):
        clock = datetime.fromisoformat(f"{day.isoformat()}T{start}:00").replace(tzinfo=JST)
    fallback = (abs((day-today).days), day>today, race["track"], race["race"])
    if day == today and clock is not None and clock > now:
        return (0, clock, *fallback)
    if day == today and clock is None:
        return (1, now, *fallback)
    return (2, now, *fallback)


def identity_alias_revision(race):
    """Track explicit alias pairs relevant to either spelling on this card."""
    names = {compare_name(e["name"]) for e in race.get("entries", [])}
    return sorted([[original, published]
                   for original, published in RIDER_NAME_ALIASES.items()
                   if original in names or published in names])


def identity_rule_changed(race, hold):
    return (hold.get("reasonCode") == "rider_identity_conflict"
            and identity_alias_revision(race) != hold.get("identityAliasRevision", []))


def enrich(board,cache,loader=fetch,limit=16):
    if board.get("schema")!="ki-daily-board-v1" or not isinstance(board.get("races"),list):
        raise ValueError("Unknown daily feed schema")
    if cache.get("schema")!=SCHEMA or not isinstance(cache.get("races"),dict):
        raise ValueError("Unknown stats cache schema")
    if not 0<=limit<=30:raise ValueError("Invalid per-run limit")
    old=cache["races"]
    # Failed source rows are retried after a bounded cooldown; entry changes
    # invalidate holds immediately. This cache never represents a "no race".
    old_holds=cache.get("holds",{})
    if not isinstance(old_holds,dict):
        raise ValueError("Invalid source hold cache")
    now=datetime.now(JST)
    next_cache={}
    next_holds={}
    pending=[]
    counts={"cached":0,"fetched":0,"held":0,"notApplicable":0,"cooldown":0}
    for race in board["races"]:
        for entry in race.get("entries",[]):
            entry.pop("riderStats",None)
        race.pop("riderStatsSource",None)
        url=source_url(race)
        sig=signature(race)
        if not url or not sig:
            counts["notApplicable"]+=1
            continue
        record=old.get(race.get("key"))
        if (isinstance(record,dict) and record.get("signature")==sig and
            record.get("sourceUrl")==url and isinstance(record.get("rows"),dict) and
            len(record["rows"])==len(race["entries"]) and
            set(record["rows"])==set(str(x["number"]) for x in race["entries"])):
            attach(race,record)
            next_cache[race["key"]]=record
            counts["cached"]+=1
            # Migrate old cached observations once, without deleting valid stats.
            if "forecastGroups" not in record:
                pending.append((race,url,sig))
        else:
            blocked=old_holds.get(race.get("key"))
            if (isinstance(blocked,dict) and blocked.get("sourceUrl")==url and
                blocked.get("signature")==sig and isinstance(blocked.get("nextRetryAt"),str)):
                try:
                    if datetime.fromisoformat(blocked["nextRetryAt"])>now and not identity_rule_changed(race, blocked):
                        next_holds[race["key"]]=blocked
                        counts["cooldown"]+=1
                        continue
                except (ValueError,TypeError):
                    pass
            pending.append((race,url,sig))
    # Prefer upcoming races with a source-grounded start time, then current-day
    # unknown times. Keep the existing date/venue order for remaining cards.
    pending.sort(key=lambda x: enrichment_priority(x[0], now))
    for race,url,sig in pending[:limit]:
        try:
            rows,groups=extract(loader(url),race,url,with_groups=True)
            record={"sourceUrl":url,"signature":sig,"capturedAt":datetime.now(JST).strftime("%Y-%m-%d %H:%M JST"),
                    "period":PUBLISHED_WINDOW,"rows":rows,"forecastGroups":groups}
            attach(race,record)
            next_cache[race["key"]]=record
            counts["fetched"]+=1
        except Exception as exc:
            print("RIDER_STATS_HOLD",race["key"],type(exc).__name__,str(exc)[:120],file=sys.stderr)
            counts["held"]+=1
            # Current-day sources change more quickly than future schedules.
            race_date=datetime.strptime(race["date"],"%Y-%m-%d").date()
            hours=4 if race_date==now.date() else 12
            next_holds[race["key"]]={"sourceUrl":url,"signature":sig,
               "lastAttemptAt":now.isoformat(timespec="seconds"),
               "nextRetryAt":(now+timedelta(hours=hours)).isoformat(timespec="seconds"),
               "reasonType":type(exc).__name__,
               "reasonCode":hold_reason(exc)}
            if next_holds[race["key"]]["reasonCode"] == "rider_identity_conflict":
                next_holds[race["key"]]["identityAliasRevision"] = identity_alias_revision(race)
            if isinstance(exc, SourceShapeError):
                next_holds[race["key"]]["reasonDetails"] = list(exc.details)
    counts["deferred"]=max(0,len(pending)-limit)
    cache["races"]=dict(sorted(next_cache.items()))
    cache["holds"]=dict(sorted(next_holds.items()))
    return counts

def attach(race,record):
    for entry in race["entries"]:
        entry["riderStats"]=record["rows"][str(entry["number"])]
    race.pop("lineSourceUrl",None)
    race.pop("lineCapturedAt",None)
    groups=record.get("forecastGroups")
    entries=race["entries"]
    if (isinstance(groups,list) and groups and all(isinstance(g,list) and g and all(type(n) is int for n in g) for g in groups)
            and sorted(n for g in groups for n in g)==sorted(e["number"] for e in entries)
            and not clean(race.get("className")).startswith("L")):
        expected={n:"-".join(map(str,g)) for g in groups for n in g}
        if all(not e.get("preRaceLine") or e["preRaceLine"]==expected[e["number"]] for e in entries):
            for entry in entries:
                if not entry.get("preRaceLine"):
                    entry["preRaceLine"]=expected[entry["number"]]
            race["lineSourceUrl"]=record["sourceUrl"]
            race["lineCapturedAt"]=record["capturedAt"]
    race["riderStatsSource"]={"url":record["sourceUrl"],"capturedAt":record["capturedAt"],
                              "period":record["period"],"status":"single_source_unverified"}

def self_test():
    alias_card={"entries":[{"name":"斎藤 登志信"}]}
    reverse_card={"entries":[{"name":"齋藤 登志信"}]}
    expected_revision=[["斎藤登志信","齋藤登志信"]]
    for card in (alias_card, reverse_card):
        assert identity_alias_revision(card)==expected_revision
        assert identity_rule_changed(card, {"reasonCode":"rider_identity_conflict"})
        assert not identity_rule_changed(card, {"reasonCode":"rider_identity_conflict","identityAliasRevision":expected_revision})
        assert not identity_rule_changed(card, {"reasonCode":"source_access_policy"})
        assert not identity_rule_changed(card, {"reasonCode":"source_transport"})
    assert identity_alias_revision({"entries":[{"name":"別選手"}]})==[]
    assert not identity_rule_changed({"entries":[{"name":"別選手"}]}, {"reasonCode":"rider_identity_conflict"})
    assert identity_alias_revision({"entries":alias_card["entries"]+reverse_card["entries"]})==expected_revision
    assert canonical_rider_name("斎藤登志信")==canonical_rider_name("齋藤登志信")
    assert canonical_rider_name("白浜蓮")==canonical_rider_name("白濱蓮")
    assert canonical_rider_name("広田樹里")==canonical_rider_name("廣田樹里")
    assert canonical_rider_name("斎藤昌太")==canonical_rider_name("齋藤昌太")
    assert canonical_rider_name("国武耕二")==canonical_rider_name("國武耕二")
    assert canonical_rider_name("斎木翔多")==canonical_rider_name("齋木翔多")
    assert canonical_rider_name("桜木雄太")==canonical_rider_name("櫻木雄太")
    assert identity_alias_revision({"entries":[{"name":"斎木 翔多"}]}) == [["斎木翔多","齋木翔多"]]
    assert identity_alias_revision({"entries":[{"name":"櫻木 雄太"}]}) == [["桜木雄太","櫻木雄太"]]
    assert canonical_rider_name("斎木別人") != canonical_rider_name("齋木別人")
    assert canonical_rider_name("桜木別人") != canonical_rider_name("櫻木別人")
    assert canonical_rider_name("斎藤別人")!=canonical_rider_name("齋藤別人")
    fixed_now=datetime(2026,12,12,10,0,tzinfo=JST)
    def priority_card(track, start, day="2026-12-12", source="https://example.test/card"):
        return {"track":track,"race":1,"date":day,"startTime":start,"startTimeSourceUrl":source}
    upcoming=[priority_card("Z","10:05"),priority_card("A","11:00")]
    unknown=priority_card("A","25:00")
    no_proof=priority_card("B","10:01",source="")
    elapsed=priority_card("A","10:00")
    future=priority_card("A","10:02","2026-12-13")
    assert sorted([future,elapsed,unknown,no_proof,*reversed(upcoming)],key=lambda r:enrichment_priority(r,fixed_now)) == [*upcoming,unknown,no_proof,elapsed,future]
    url="https://keirin.netkeiba.com/race/entry/?race_id=202611233403"
    race={"key":"2026-11-23|川崎|3","date":"2026-11-23","track":"川崎","race":3,
          "entries":[{"number":n,"name":f"テスト太郎{n}","prefecture":"宮城","period":"98"} for n in range(1,8)]}
    header="<tr class='Header'>"+"".join("<th>"+("選手名 府県 年齢 期別 級班" if i==4 else h)+"</th>" for i,h in enumerate(HEADERS))+"</tr>"
    items=[]
    for n in range(1,8):
        values=["1",str(n),"","1",f"テストタロウ テスト太郎{n} お気に入り選手 宮城 46歳 98期 A3",
                "73.42","1 逃","6","10","5","5","0","6","0","7","4","5","11","25.9%","40.7%","59.3%","3.92","自力で。"]
        items.append("<tr class='PlayerList'>"+"".join("<td>"+v+"</td>" for v in values)+"</tr>")
    html="<title>川崎競輪 2026年11月23日 3R 出走表</title><table class='RaceCard_Table'>"+header+"".join(items)+"</table>"
    board={"schema":"ki-daily-board-v1","races":[race]}
    cache={"schema":SCHEMA,"races":{}}
    html+='<div class="DeployYosoIn"><div class="DeployYosoWrap"><div class="DeployBox">' + "".join('<div class="DeployInBox"><div class="Shaban_InBox"><span class="Shaban_Num">'+str(n)+'</span></div></div>'+('<div class="DeployInBox"><div class="Shaban_InBox"><span class="WakuSeparat"></span></div></div>' if n in (3,5) else "") for n in range(1,8)) + "</div></div></div>"
    result=enrich(board,cache,lambda _:html,1)
    assert race["entries"][0]["preRaceLine"]=="1-2-3" and race["lineSourceUrl"]==url
    # Rebuilt board already contains Google lines; restore only matching provenance.
    saved_record=cache["races"][race["key"]]
    race.pop("lineSourceUrl",None)
    race.pop("lineCapturedAt",None)
    attach(race,saved_record)
    assert race["lineSourceUrl"]==url and race["lineCapturedAt"]==saved_record["capturedAt"]
    race["entries"][0]["preRaceLine"]="1"
    attach(race,saved_record)
    assert race["entries"][0]["preRaceLine"]=="1" and "lineSourceUrl" not in race
    race["entries"][0]["preRaceLine"]="1-2-3"
    attach(race,saved_record)
    assert cache["races"][race["key"]]["forecastGroups"]==[[1,2,3],[4,5],[6,7]]
    assert result["fetched"]==1 and race["entries"][0]["riderStats"]["b"]==5
    assert canonical_rider_name("國井裕樹")==canonical_rider_name("国井裕樹")
    assert canonical_prefecture("神奈")==canonical_prefecture("神奈川")
    assert canonical_prefecture("和歌")==canonical_prefecture("和歌山")
    assert canonical_rider_name("桜井太士")==canonical_rider_name("櫻井太士")
    assert canonical_rider_name("桜井太士")!=canonical_rider_name("桜井太郎")
    assert canonical_rider_name("斎藤別人")!=canonical_rider_name("齋藤別人")
    assert canonical_prefecture("和歌")!=canonical_prefecture("大阪")
    assert race["entries"][0]["riderStats"]["winRate"]=="25.9%"
    assert enrich(board,cache,lambda _:(_ for _ in ()).throw(AssertionError("no fetch")),0)["cached"]==1
    race["entries"][0]["name"]="別選手"
    hold=enrich(board,cache,lambda _:html,1)
    assert hold["held"]==1 and all("riderStats" not in x for x in race["entries"])
    assert cache["races"]=={} and cache["holds"][race["key"]]["reasonType"]=="ValueError"
    assert cache["holds"][race["key"]]["reasonCode"]=="rider_identity_conflict"
    assert hold_reason(ValueError("Race title does not prove meeting/date/race"))=="race_identity_unproven"
    assert hold_reason(ValueError("Unique full-name racecard table not found"))=="source_table_shape"
    assert hold_reason(ValueError("No score"))=="source_stat_missing"
    assert hold_reason(requests.exceptions.Timeout("test"))=="source_transport"
    blocked=enrich(board,cache,lambda _:(_ for _ in ()).throw(AssertionError("cooldown fail")),1)
    assert blocked["cooldown"]==1 and blocked["fetched"]==0
    assert not any(e.get("riderStats") for e in race["entries"])
    # A further rider change must invalidate a hold rather than keep it forever.
    race["entries"][0]["name"]="新しい別選手"
    called=[0]
    def check_retry(_):
        called[0]+=1
        return html
    recheck=enrich(board,cache,check_retry,1)
    assert recheck["held"]==1 and called==[1]
    # Verify one robots lookup serves multiple racecards but still gates each URL.
    import unittest.mock as mock
    calls=[]
    class FakeResp:
        def __init__(self,status,body):
            self.status_code=status
            self.text=body
            self.content=body.encode()
        def raise_for_status(self):
            if self.status_code!=200:raise ValueError("HTTP")
    def fake_get(url,**kwargs):
        calls.append(url)
        if url.endswith("/robots.txt"):
            return FakeResp(200,"User-agent: *\\nDisallow: /blocked/\\nAllow: /race/entry/\\n")
        return FakeResp(200,"<html>racecard</html>")
    robots_policy.cache_clear()
    with mock.patch.object(requests,"get",side_effect=fake_get):
        first=fetch("https://keirin.netkeiba.com/race/entry/?race_id=202611233403")
        second=fetch("https://keirin.netkeiba.com/race/entry/?race_id=202611233404")
        assert first==second=="<html>racecard</html>"
        assert sum(url.endswith("robots.txt") for url in calls)==1 and len(calls)==3
    robots_policy.cache_clear()
    test_line_write_verification()
    print("SELF_TEST_OK: full 7-car stats, identity-binding, bounded cooldown, robots batch cache")

def plan_line_cells(board,cache,values):
    """Plan only complete, identity-matched blank line cells. Preserve entry provenance."""
    from upsert_daily_sheets import HEADERS
    if not values or values[0]!=HEADERS["entries"]:
        raise ValueError("Daily entry header mismatch")
    by_key={}
    for index,row in enumerate(values[1:],1):
        cells=[str(x or "") for x in row]+[""]*max(0,15-len(row))
        by_key.setdefault(cells[13],[]).append((index,cells))
    planned=[]
    for race in board["races"]:
        rec=cache["races"].get(race["key"],{})
        groups=rec.get("forecastGroups")
        entries=race.get("entries",[])
        if (not groups or rec.get("signature")!=signature(race) or
            rec.get("sourceUrl")!=source_url(race) or not rec.get("capturedAt") or
            len(entries) not in (7,9) or clean(race.get("className")).startswith("L")):
            continue
        if sorted(n for group in groups for n in group)!=list(range(1,len(entries)+1)):
            continue
        key=f'{race["date"]}|{VENUE_CODES[race["track"]]}|{race["race"]}'
        stored=by_key.get(key,[])
        if len(stored)!=len(entries) or sorted(x[1][5] for x in stored)!=[str(n) for n in range(1,len(entries)+1)]:
            continue
        expected={str(e["number"]):e for e in entries}
        candidate=[]
        for index,cells in stored:
            e=expected[cells[5]]
            line="-".join(map(str,next(g for g in groups if e["number"] in g)))
            if (cells[:4]!=[race["date"],VENUE_CODES[race["track"]],race["track"],str(race["race"])] or
                cells[6:9]!=[e["name"],e["prefecture"],str(e["period"])] or cells[10]!=e["sourceUrl"] or
                (cells[9] and cells[9]!=line)):
                break
            if not cells[9]:
                note=json.dumps({"kind":"daily_media_forecast","provider":"netkeirin",
                    "sourceUrl":rec["sourceUrl"],"retrievedAt":rec["capturedAt"],
                    "forecastGroups":groups,"signature":rec["signature"],
                    "entrySource":cells[10],"status":"daily_only_not_formal_PASS",
                    "timing":"published forecast; retrieval may be after race"},ensure_ascii=False)
                candidate.append((index,line,note))
        else:
            planned.extend(candidate)
    return planned

class LineWriteUnconfirmed(RuntimeError):
    """A line update was attempted but its persistence could not be confirmed."""


def apply_and_verify_line_values(before, planned, write, read):
    # Keep the original rows and compare the entire value snapshot. An unrelated
    # change is also unconfirmed, not evidence that the append failed.
    expected = [list(row) for row in before]
    for i, line, _ in planned:
        if i <= 0 or i >= len(expected) or len(expected[i]) <= 9 or expected[i][9]:
            raise ValueError("Invalid blank line update plan")
        expected[i][9] = line
    try:
        write()
        after = read()
        if after != expected:
            raise ValueError("Daily line value snapshot mismatch")
    except Exception:
        raise LineWriteUnconfirmed("Inspect daily entry values and notes before retrying") from None
    return len(planned)


def test_line_write_verification():
    from unittest.mock import Mock
    before = [["header"], [""] * 15, [""] * 15]
    planned = [(1, "1-2", "note")]
    expected = [list(row) for row in before]
    expected[1][9] = "1-2"
    write = Mock()
    assert apply_and_verify_line_values(before, planned, write, lambda: expected) == 1
    write.assert_called_once()
    assert before[1][9] == ""
    changed = [list(row) for row in expected]
    changed[2][6] = "unrelated change"
    for outcome, after in ((None, before), (None, changed), (None, expected[:2]),
                           (None, TimeoutError()), (TimeoutError(), expected)):
        write = Mock(side_effect=outcome)
        read = Mock(side_effect=after if isinstance(after, Exception) else None,
                    return_value=after)
        try:
            apply_and_verify_line_values(before, planned, write, read)
        except LineWriteUnconfirmed:
            pass
        else:
            raise AssertionError("Unconfirmed line write accepted")
        write.assert_called_once()
        assert read.call_count == (0 if outcome else 1)
    print("SELF_TEST_OK: line write uncertainty and whole-value snapshot verification")


def save_line_cells(board,cache):
    from auto_daily_tospo_intake import verify_approved_editor
    from upsert_daily_sheets import remote_client,SHEET_ID,ensure_write_allowed
    verify_approved_editor()
    session,token=remote_client()
    base="https://sheets.googleapis.com/v4/spreadsheets/"+SHEET_ID
    headers={"Authorization":"Bearer "+token}
    def read():
        response=session.get(base+"/values/"+requests.utils.quote("'KI｜日次出走表'!A1:O",safe=""),headers=headers,timeout=40)
        response.raise_for_status()
        return response.json().get("values",[])
    before=read()
    planned=plan_line_cells(board,cache,before)
    if not planned:
        return 0
    # Confirm sheet identity and reread before any write.
    meta=session.get(base,params={"fields":"sheets(properties(sheetId,title)" + ")"},headers=headers,timeout=30)
    meta.raise_for_status()
    matches=[x["properties"]["sheetId"] for x in meta.json()["sheets"] if x["properties"]["title"]=="KI｜日次出走表"]
    if len(matches)!=1 or read()!=before:
        raise ValueError("Daily entry changed during line planning")
    payload=[{"updateCells":{"range":{"sheetId":matches[0],"startRowIndex":i,"endRowIndex":i+1,
        "startColumnIndex":9,"endColumnIndex":10},"rows":[{"values":[{"userEnteredValue":{"stringValue":line},"note":note}]}],
        "fields":"userEnteredValue,note"}} for i,line,note in planned]
    def write():
        response=session.post(base+":batchUpdate",headers=headers,json={"requests":payload},timeout=45)
        ensure_write_allowed(response)
    return apply_and_verify_line_values(before, planned, write, read)


def audit_stats_cache(board, cache, race_date, *, details=False):
    """Explain missing daily stats without fetching sources or changing feeds."""
    from collections import Counter
    from datetime import date

    if date.fromisoformat(race_date).isoformat() != race_date:
        raise ValueError("Expected YYYY-MM-DD")
    if board.get("schema") != "ki-daily-board-v1" or cache.get("schema") != SCHEMA:
        raise ValueError("Unknown board or cache schema")
    counts = Counter()
    races = []
    for race in board["races"]:
        if race.get("date") != race_date:
            continue
        url, sig = source_url(race), signature(race)
        key = race.get("key")
        record = cache["races"].get(key) or {}
        hold = cache.get("holds", {}).get(key) or {}
        if not url or not sig:
            state = "notApplicable"
        elif race.get("riderStatsSource"):
            state = "attached"
        elif record.get("sourceUrl") == url and record.get("signature") == sig:
            state = "cacheRecordWithoutAttachment"
        elif hold.get("sourceUrl") == url and hold.get("signature") == sig:
            state = "hold:" + hold.get("reasonCode", "unknown")
        elif record or hold:
            state = "staleEvidence"
        else:
            state = "noRetainedEvidence"
        counts[state] += 1
        if details:
            row = {"raceKey": key, "state": state}
            if state.startswith("hold:"):
                row.update(sourceUrl=url, lastAttemptAt=hold.get("lastAttemptAt"),
                           nextRetryAt=hold.get("nextRetryAt"),
                           reasonDetails=hold.get("reasonDetails", []))
            races.append(row)
    summary = dict(sorted(counts.items()))
    return {"counts": summary, "races": races} if details else summary


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--feed",default="daily-board-feed-v1.json")
    p.add_argument("--cache",default="daily-rider-stats-v1.json")
    p.add_argument("--limit",type=int,default=16,help="Maximum fresh requests; 0 uses cache only")
    p.add_argument("--save-lines",action="store_true",help="Fill only validated blank daily line cells with source notes")
    p.add_argument("--audit-cache-date", help="Read-only cache diagnostics for YYYY-MM-DD")
    p.add_argument("--audit-cache-details", action="store_true", help="Include each race and retained retry evidence")
    p.add_argument("--self-test",action="store_true")
    a=p.parse_args()
    if a.audit_cache_details and not a.audit_cache_date:
        p.error("--audit-cache-details requires --audit-cache-date")
    if a.self_test:return self_test()
    board_path,cache_path=Path(a.feed),Path(a.cache)
    board=json.loads(board_path.read_text(encoding="utf-8"))
    cache=json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {"schema":SCHEMA,"races":{}}
    if a.audit_cache_date:
        if a.save_lines:
            p.error("--audit-cache-date cannot be combined with --save-lines")
        print(json.dumps(audit_stats_cache(board, cache, a.audit_cache_date, details=a.audit_cache_details), ensure_ascii=False))
        return
    stats=enrich(board,cache,limit=a.limit)
    if a.save_lines:
        print('DAILY_LINE_CELLS_SAVED',save_line_cells(board,cache))
    new_board=json.dumps(board,ensure_ascii=False,indent=2)+"\n"
    new_cache=json.dumps(cache,ensure_ascii=False,indent=2)+"\n"
    if board_path.read_text(encoding="utf-8")!=new_board:
        board_path.write_text(new_board,encoding="utf-8")
    if a.limit and (not cache_path.exists() or cache_path.read_text(encoding="utf-8")!=new_cache):
        cache_path.write_text(new_cache,encoding="utf-8")
    print("DAILY_RIDER_STATS",json.dumps(stats,ensure_ascii=False))

if __name__=="__main__":
    try:main()
    except Exception as exc:
        print("DAILY_STATS_ABORT",type(exc).__name__,file=sys.stderr)
        sys.exit(1)
