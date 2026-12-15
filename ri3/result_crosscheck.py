"""Bounded two-source factual result validation; no race persistence or public rows."""
import json
import re
from urllib.robotparser import RobotFileParser
from urllib.parse import urlsplit
from bs4 import BeautifulSoup
from official_source_probe import bounded_get, AGENT
from keirin_intake import classify_policy, PREF, compact
from tospo_roster_probe import SAMPLE, shape

RESULT="https://keirin.netkeiba.com/race/result/?race_id=202612114504"


def one(root, selector):
    found=root.select(selector)
    if len(found)!=1:
        raise ValueError("RI3_RESULT_SELECTOR")
    return found[0]


def identity(name, info, order):
    name=compact(name)
    info=compact(info)
    pattern=r"(\d{1,3})歳/([^/]+)/(\d{2,3})期" if order=="entry" else r"(.+?)(\d{1,3})歳"
    m=re.fullmatch(pattern,info)
    if not m or not name:
        raise ValueError("RI3_RESULT_IDENTITY_FORMAT")
    if order=="entry":
        age,pref,period=m.groups()
        if pref not in PREF:
            raise ValueError("RI3_RESULT_PREF")
        return name,pref,period
    return name,m[1]


def entries(raw):
    shape(raw)
    doc=BeautifulSoup(raw,"html.parser")
    out={}
    for row in doc.select("table tr"):
        n=row.select("td.race-table__td.--num")
        p=row.select("td.race-table__player")
        if not n and not p:
            continue
        if len(n)!=1 or len(p)!=1:
            raise ValueError("RI3_ENTRY_ROW")
        car=int(compact(n[0].get_text()))
        who=identity(one(p[0],".race-table__name").get_text(" ",strip=True),
                     one(p[0],".race-table__info").get_text(" ",strip=True),"entry")
        if car in out and out[car]!=who:
            raise ValueError("RI3_ENTRY_CONFLICT")
        out[car]=who
    if set(out)!=set(range(1,8)):
        raise ValueError("RI3_ENTRY_INCOMPLETE")
    return out


def results(raw, roster):
    doc=BeautifulSoup(raw,"html.parser")
    title=compact(doc.title.get_text() if doc.title else "")
    if not ("豊橋競輪" in title and "2026年12月11日4R" in title and "結果・払戻金" in title):
        raise ValueError("RI3_RESULT_RACE_IDENTITY")
    table=one(doc,"table#All_Result_Table")
    header=[compact(x.get_text(" ",strip=True)) for x in table.select("tr")[0].find_all("th",recursive=False)]
    if not all(header.count(x)==1 for x in ("着","車番","選手名","決")):
        raise ValueError("RI3_RESULT_HEADER")
    idx={x:header.index(x) for x in ("着","車番","選手名","決")}
    seen=set()
    ranks=[]
    for tr in table.select("tr")[1:]:
        td=tr.find_all("td",recursive=False)
        if len(td)!=len(header):
            raise ValueError("RI3_RESULT_ROW")
        car=int(compact(td[idx["車番"]].get_text()))
        rank=compact(td[idx["着"]].get_text()).removesuffix("着")
        p=td[idx["選手名"]]
        name,pref=identity(one(p,".PlayerName").get_text(" ",strip=True),
                           one(p,".PlayerFrom").get_text(" ",strip=True),"result")
        cl=compact(one(p,".PlayerClass").get_text(" ",strip=True))
        period=re.match(r"(\d{2,3})期",cl)
        method=compact(td[idx["決"]].get_text())
        if car in seen or car not in roster or not period or (name,pref,period[1])!=roster[car]:
            raise ValueError("RI3_RESULT_RIDER_MISMATCH")
        if not re.fullmatch(r"[1-7]",rank) or method not in ("","差","捲","逃","マ","ク"):
            raise ValueError("RI3_RESULT_FINISH_FORMAT")
        seen.add(car)
        ranks.append(int(rank))
        if rank=="1" and method not in ("差","捲","逃"):
            raise ValueError("RI3_RESULT_WINNER_METHOD")
    if seen!=set(roster) or sorted(ranks)!=list(range(1,8)):
        raise ValueError("RI3_RESULT_INCOMPLETE")
    return {"race_id":"2026-12-11|45|4","matched_riders":len(seen),
            "unique_finishes":len(set(ranks)),"identity_fields":["car","name","prefecture","period"],
            "official_confirmation":False,"writes":0,
            "usage":"SCHEMA_CROSSCHECK_ONLY"}


def get(session,url):
    p=urlsplit(url)
    policy_url=p.scheme+"://"+p.netloc+"/robots.txt"
    meta,body=bounded_get(session,policy_url,128000)
    if meta["http_status"]!=200 or classify_policy(body,meta.get("content_type",""))["status"]!="SOURCE_POLICY_GROUP_PRESENT":
        raise RuntimeError("RI3_RESULT_POLICY_UNVERIFIED")
    robots=RobotFileParser()
    robots.parse(body.decode("utf-8-sig").splitlines())
    if not robots.can_fetch(AGENT,url):
        raise RuntimeError("RI3_RESULT_POLICY_DENIED")
    meta,body=bounded_get(session,url,2000000)
    if meta["http_status"]!=200:
        raise RuntimeError("RI3_RESULT_HTTP")
    return body


def self_test():
    roster={i:("TEST"+str(i),"愛知","111") for i in range(1,8)}
    head="<title>豊橋競輪 2026年12月11日 4R 結果・払戻金</title><table id='All_Result_Table'><tr><th>着</th><th>車番</th><th>選手名</th><th>決</th></tr>"
    rows="".join(f"<tr><td>{i}着</td><td>{i}</td><td><dt class='PlayerName'>TEST{i}</dt><dd class='PlayerFrom'>愛知 33歳</dd><dd class='PlayerClass'>111期 A1</dd></td><td>{'逃' if i==1 else ''}</td></tr>" for i in range(1,8))
    raw=(head+rows+"</table>").encode("utf-8")
    assert results(raw,roster)["matched_riders"]==7
    for bad in (raw.replace(b"TEST7",b"WRONG"),raw.replace(b">7</td>",b">6</td>"),raw.replace(b"111",b"112")):
        try:
            results(bad,roster)
        except ValueError:
            continue
        raise AssertionError("bad result accepted")
    print("RI3_RESULT_CROSSCHECK_SELF_TEST_OK")


if __name__=="__main__":
    import sys
    if sys.argv[1:]==["--self-test"]:
        self_test()
    elif not sys.argv[1:]:
        import requests
        with requests.Session() as session:
            session.headers["User-Agent"]=AGENT
            roster=entries(get(session,SAMPLE))
            report=results(get(session,RESULT),roster)
        print(json.dumps({"status":"RI3_RESULT_CROSSCHECK_VERIFIED",**report},ensure_ascii=False),flush=True)
    else:
        raise SystemExit("unsupported argument")
