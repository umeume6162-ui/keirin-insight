"""One observed public Tospo entry page: structural validation only.

No race storage, no editorial extraction, no result or prerace claim.
"""
import hashlib
import json
import re
import unicodedata
from datetime import date
from urllib.robotparser import RobotFileParser
from bs4 import BeautifulSoup

from official_source_probe import bounded_get, AGENT
from keirin_intake import classify_policy

HOST="https://keirin.tokyo-sports.co.jp"
SAMPLE=HOST+"/list/race/20261210_35504"


def norm(s):
    return " ".join(unicodedata.normalize("NFKC",s).split())


def shape(raw):
    doc=BeautifulSoup(raw,"html.parser")
    title=norm(doc.title.get_text()) if doc.title else ""
    m=re.fullmatch(r"(\d{4})年(\d{1,2})月(\d{1,2})日 (.+?)競輪 (\d{1,2})R 出走表 \| 東スポ競輪",title)
    if not m:
        raise ValueError("RI3_TOSPO_RACE_HEADER")
    day=date(int(m[1]),int(m[2]),int(m[3]))
    if (day.isoformat(),m[4],int(m[5]))!=("2026-12-11","豊橋",4):
        raise ValueError("RI3_TOSPO_RACE_IDENTITY")
    tables=doc.select("table.race-table__wrap")
    if len(tables)!=1:
        raise ValueError("RI3_TOSPO_TABLE_COUNT")
    table=tables[0]
    headings={norm(x.get_text(strip=True)) for x in table.select("th")}
    if not {"車番","競走得点","決まり手","B","S"}<=headings or not any("選手名" in x for x in headings):
        raise ValueError("RI3_TOSPO_HEADERS")
    nums=[]
    for row in table.select("tr"):
        if not row.select("td"):
            continue
        number=row.select("td.race-table__td.--num")
        player=row.select("td.race-table__player")
        if len(number)!=1 or len(player)!=1 or not player[0].get_text(strip=True):
            raise ValueError("RI3_TOSPO_ROW_SHAPE")
        n=norm(number[0].get_text(strip=True))
        if not re.fullmatch(r"[1-9]",n):
            raise ValueError("RI3_TOSPO_CAR_NUMBER")
        nums.append(int(n))
    if len(nums) not in (7,9) or sorted(nums)!=list(range(1,len(nums)+1)):
        raise ValueError("RI3_TOSPO_ROSTER_UNVERIFIED")
    return {"race_date":day.isoformat(),"venue":m[4],"race_number":int(m[5]),
            "roster_rows":len(nums),"unique_car_numbers":len(set(nums)),
            "schema_only":True,"finish_order_verified":False,
            "prerace_observation":False,"writes":0,
            "document_sha256":hashlib.sha256(raw).hexdigest()}


def probe():
    import requests
    with requests.Session() as session:
        session.headers["User-Agent"]=AGENT
        meta,raw=bounded_get(session,HOST+"/robots.txt",128000)
        if meta["http_status"]!=200:
            raise RuntimeError("RI3_TOSPO_POLICY_HTTP")
        policy=classify_policy(raw,meta["content_type"])
        if policy["status"]!="SOURCE_POLICY_GROUP_PRESENT":
            raise RuntimeError("RI3_TOSPO_POLICY_UNVERIFIED")
        parser=RobotFileParser()
        parser.parse(raw.decode("utf-8-sig").splitlines())
        if not parser.can_fetch(AGENT,SAMPLE):
            raise RuntimeError("RI3_TOSPO_DETAIL_DISALLOWED")
        meta,raw=bounded_get(session,SAMPLE,2000000)
        if meta["http_status"]!=200:
            raise RuntimeError("RI3_TOSPO_DETAIL_HTTP")
        print(json.dumps({"status":"RI3_TOSPO_ROSTER_SCHEMA_VERIFIED",**shape(raw)},ensure_ascii=False),flush=True)


def self_test():
    header="<html><title>2026年12月11日 豊橋競輪 4R 出走表 | 東スポ競輪</title><table class='race-table__wrap'><tr>"
    header+="".join("<th>"+x+"</th>" for x in ("車番","選手名","競走得点","決まり手","B","S"))+"</tr>"
    rows="".join(f"<tr><td class='race-table__td --num'>{i}</td><td class='race-table__player'>TEST</td></tr>" for i in range(1,8))
    sample=(header+rows+"</table></html>").encode()
    assert shape(sample)["roster_rows"]==7
    for bad in (sample.replace(b">7</td>",b">6</td>"),sample.replace("豊橋".encode(),"松阪".encode()),sample.replace(b">7</td>",b">0</td>")):
        try:
            shape(bad)
        except ValueError:
            continue
        raise AssertionError("invalid structure accepted")
    print("RI3_TOSPO_ROSTER_SELF_TEST_OK")


if __name__=="__main__":
    import sys
    if sys.argv[1:]==["--self-test"]:
        self_test()
    elif not sys.argv[1:]:
        probe()
    else:
        raise SystemExit("unsupported argument")
