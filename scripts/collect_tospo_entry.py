#!/usr/bin/env python3
"""One-race, preview-only source adapter for permitted Tokyo Sports public racecards.

Requires a complete 7/9-car HTML table; rejects missing identity fields.
No Google writes. Intended as a first source adapter, not a general date scraper.
"""
import argparse
import json
import re
import sys
import unicodedata
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from result_robots import require_robots_access

JST=ZoneInfo("Asia/Tokyo")
START_RE = re.compile(r"^発走\s*[:：]\s*((?:[01]\d|2[0-3]):[0-5]\d)$")


class RacecardValidationError(ValueError):
    """Finite diagnostic category; never publish raw HTML or rider details."""
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class RacecardNotPreStart(ValueError):
    """The source did not prove capture before the scheduled start."""


def norm(s):
    return unicodedata.normalize("NFKC",str(s or "")).strip()


def race_number(soup, date, track):
    heading = " ".join(norm(x.get_text(" ", strip=True)) for x in soup.select("title,h1"))
    yyyy, mm, dd = map(int, date.split("-"))
    if not re.search(rf"{yyyy}年\s*{mm}月\s*{dd}日", heading):
        raise RacecardValidationError("DATE_HEADING_UNPROVEN", "Race date not proven by source title/heading")
    match = re.search(rf"{re.escape(track)}(?:競輪)?[^\n]{{0,45}}?(?<!\d)(1[0-2]|[1-9])\s*R(?!\d)", heading)
    if not match:
        raise RacecardValidationError("TRACK_RACE_HEADING_UNPROVEN", "Race track/number not proven by source title/heading")
    return int(match.group(1))


def start_time(soup):
    starts = soup.select(".race-detail__start")
    match = START_RE.fullmatch(norm(starts[0].get_text(" ", strip=True))) if len(starts) == 1 else None
    if not match:
        raise RacecardNotPreStart("Missing or ambiguous race start time")
    return match.group(1)


def parse(html,date,track_code,track,race,url,now=None,*,before_start=False):
    from bs4 import BeautifulSoup
    soup=BeautifulSoup(html,"html.parser")
    if race_number(soup, date, track) != race:
        raise RacecardValidationError("RACE_NUMBER_MISMATCH", "Requested race number absent from main document heading")
    now=now or datetime.now(JST).strftime("%Y-%m-%d %H:%M JST")
    if before_start:
        starts_at = start_time(soup)
        if now >= f"{date} {starts_at} JST":
            raise RacecardNotPreStart("Capture was at or after the scheduled start")
    for table in soup.select("table"):
        for header in table.select("tr"):
            labels = [norm(cell.get_text(" ", strip=True)).split(" ", 1)[0]
                      for cell in header.find_all("th", recursive=False)]
            if all(labels.count(label) == 1 for label in ("車番", "選手名", "級")):
                car_col, name_col, grade_col = (labels.index(label) for label in ("車番", "選手名", "級"))
                break
        else:
            continue
        rows=[]
        for tr in table.select("tr"):
            td=tr.find_all("td",recursive=False)
            if len(td) <= max(car_col, name_col, grade_col):
                continue
            car=norm(td[car_col].get_text(" ",strip=True))
            if not car.isdigit() or not 1<=int(car)<=9:
                continue
            combined=norm(td[name_col].get_text(" ",strip=True))
            match=re.match(r"^(.*?)\s+(\d{1,2})歳\s*/\s*([^/]+?)\s*/\s*(\d{1,3})期(?:\s|$)",combined)
            if not match:
                # Explicit foreign marker only; do not infer nationality from name/999.
                match=re.match(r"^(.*?)\s+(\d{1,2})歳\s*/\s*(外国)\s*/\s*([-—]?)(?:\s|$)",combined)
            grade_text=norm(td[grade_col].get_text(" ",strip=True))
            grade=re.match(r"^(A[123]|S[12S]|L1)(?=\s|$)",grade_text)
            if not match or not grade:
                raise RacecardValidationError("RIDER_FIELDS_UNPROVEN", "Missing named rider/prefecture/period/class in source row for car "+car)
            name=match.group(1).strip()
            pref=match.group(3).strip()
            period=match.group(4)
            if pref == "外国" and period in ("", "-", "—"):
                period=""
            if len(name)<2 or not pref:
                raise RacecardValidationError("RIDER_IDENTITY_INCOMPLETE", "Incomplete rider identity")
            rows.append({"date":date,"trackCode":str(track_code).zfill(2),"track":track,
                         "race":race,"className":grade.group(1),"number":int(car),
                         "name":name,"prefecture":pref,"period":period,
                         "preRaceLine":None,"sourceUrl":url,"capturedAt":now,
                         "state":"取得済・未照合","sourceId":"tokyo-sports-public-racecard"})
        nums=[x["number"] for x in rows]
        if len(rows) in (7,9) and sorted(nums)==list(range(1,len(rows)+1)):
            return sorted(rows,key=lambda x:x["number"])
    raise RacecardValidationError("COMPLETE_TABLE_UNPROVEN", "No complete seven/nine-car entry table, no save")
def fetch(url):
    import requests
    u=urlsplit(url)
    if u.scheme!="https" or u.netloc!="keirin.tokyo-sports.co.jp" or not (u.path == "/list/race" or u.path.startswith("/list/race/")):
        raise ValueError("Unsupported source URL")
    agent="KEIRIN-INSIGHT-Research/1.0 (single race read-only)"
    require_robots_access(url, "keirin.tokyo-sports.co.jp", agent)
    r=requests.get(url,headers={"User-Agent":agent},timeout=20)
    r.raise_for_status()
    if len(r.content)>3_000_000:
        raise ValueError("Racecard page too large")
    return r.text
def self_test():
    header="<tr><th>車番</th><th>選手名 年齢/府県/期別</th><th>級 脚</th></tr>"
    rows="".join(f"<tr><td>{n}</td><td>テスト選手{chr(64+n)} 40歳 / 京都 / ９３期</td><td>Ａ３ 両</td></tr>" for n in range(1,8))
    html="<html><head><title>2026年11月23日 西武園競輪 1R 出走表</title></head><body><h1>西武園 2026年11月23日 1R</h1><table>"+header+rows+"</table></body></html>"
    kwargs=dict(date="2026-11-23",track_code="26",track="西武園",race=1,
                url="https://keirin.tokyo-sports.co.jp/list/race/test",now="2026-11-23 07:00 JST")
    parsed=parse(html,**kwargs)
    assert len(parsed)==7 and parsed[0]["className"]=="A3" and parsed[0]["period"]=="93"
    try:
        parse(html.replace("<td>7</td>","<td>6</td>"),**kwargs)
    except ValueError:
        pass
    else:
        raise ValueError("Duplicate car accepted")
    try:
        parse(html.replace(" 1R", " 11R"), **kwargs)
    except ValueError:
        pass
    else:
        raise ValueError("Wrong race number accepted")
    source_timed = html + '<span class="race-detail__start">発走：07:01</span>'
    assert len(parse(source_timed, **kwargs, before_start=True)) == 7
    for page in (html, source_timed.replace("07:01", "07:00")):
        try:
            parse(page, **kwargs, before_start=True)
        except RacecardNotPreStart:
            pass
        else:
            raise AssertionError("Missing or expired start allowed for saving")
    assert parse(html.replace("Ａ３", "ＳS"), **kwargs)[0]["className"] == "SS"
    with_marks = html.replace("<tr><th>車番", "<tr><th>印</th><th>車番").replace("<tr><td>", "<tr><td></td><td>")
    assert parse(with_marks, **kwargs) == parsed
    guest=parse(html.replace("京都 / ９３期", "外国 / —", 1), **kwargs)
    assert guest[0]["prefecture"]=="外国" and guest[0]["period"]==""
    try:
        parse(html.replace("京都 / ９３期", "京都 / —", 1), **kwargs)
    except ValueError:
        pass
    else:
        raise AssertionError("Domestic missing period accepted")
    for page, code in ((html.replace("11月23日", "11月22日"), "DATE_HEADING_UNPROVEN"),
                       (html.replace("西武園", "松戸"), "TRACK_RACE_HEADING_UNPROVEN"),
                       (html.replace(" 1R", " 11R"), "RACE_NUMBER_MISMATCH"),
                       (html.replace("京都 / ９３期", "京都 / —", 1), "RIDER_FIELDS_UNPROVEN"),
                       (html.replace("<td>7</td>", "<td>6</td>"), "COMPLETE_TABLE_UNPROVEN")):
        try:
            parse(page, **kwargs)
        except RacecardValidationError as exc:
            assert exc.code == code, (exc.code, code)
        else:
            raise AssertionError("Invalid synthetic racecard accepted")
    print("P0_RACECARD_FINITE_VALIDATION_DIAGNOSTICS_OK")
    print("SELF_TEST_OK: Tospo full-width, foreign marker and duplicate car validation")
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--date")
    p.add_argument("--track-code")
    p.add_argument("--track")
    p.add_argument("--race",type=int)
    p.add_argument("--url")
    p.add_argument("--before-start", action="store_true")
    p.add_argument("--out",default="/tmp/keirin-tospo-one-race-preview.json")
    args=p.parse_args()
    if args.self_test:
        return self_test()
    if not all([args.date,args.track_code,args.track,args.race,args.url]):
        p.error("--date --track-code --track --race --url required for live preview")
    datetime.strptime(args.date,"%Y-%m-%d")
    html=fetch(args.url)
    entries=parse(html,args.date,args.track_code,args.track,args.race,args.url,before_start=args.before_start)
    data={"entries":entries,"results":[],"sourceNote":"One-race preview only; not independent PASS"}
    Path(args.out).write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"status":"PREVIEW_ONLY","entries":len(entries),"source":"tospo","output":args.out},ensure_ascii=False))
if __name__=="__main__":
    try:
        main()
    except Exception as e:
        print("NO_SAVE: "+str(e),file=sys.stderr)
        sys.exit(1)
