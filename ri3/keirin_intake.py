"""RI3 independent Keirin results: fresh source, atomic single-race row.
No legacy ledger, old specification, GAS, or public output dependencies.
"""
import argparse
import hashlib
import json
import os
import re
from datetime import date, datetime
from urllib.parse import quote, urlsplit, parse_qs
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Tokyo")
TAB = "RI3_KEIRIN_RESULTS"
TAB_ID = 73150002
HEADER = ["race_id", "race_date", "track_code", "race_number", "rider_count",
          "source_url", "observed_at", "payload_json", "sha256"]
HOST = "keirin.kdreams.jp"
ACCEPTANCE = ("2026-12-05", "23", "取手", 4,
              "https://keirin.kdreams.jp/toride/racedetail/2320261205010004/?pageType=result")

def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

def digest(payload):
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()

def compact(value):
    import unicodedata
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))

def key_for(day, code, race):
    date.fromisoformat(day)
    if not re.fullmatch(r"[0-9]{2}", code) or not 1 <= int(code) <= 99 or not 1 <= race <= 12:
        raise ValueError("bad race key")
    return f"{day}|{code}|{race}"

def source_url(url, code, race, entry=False):
    p = urlsplit(url)
    pattern = r"/[a-z][a-z0-9-]*/racedetail/" + code + r"\d{12}" + f"{race:02d}" + "/"
    if p.scheme != "https" or p.netloc != HOST or p.fragment or not re.fullmatch(pattern, p.path):
        raise ValueError("bad published race URL")
    q = parse_qs(p.query, keep_blank_values=True)
    if entry and p.query:
        raise ValueError("bad racecard URL")
    if not entry and q not in ({"pageType":["result"]},{"pageType":["showResult"]},
                               {"pageType":["KS_RACE_CARD_PAGE_TYPE_SHOW_RESULT"]}):
        raise ValueError("bad result URL")
    return p

def title_check(soup, day, track, race):
    title = compact(soup.title.get_text(" ",strip=True) if soup.title else "")
    dt = re.findall(r"(?<!\d)(\d{4})年(\d{1,2})月(\d{1,2})日", title)
    if (len(dt) != 1 or tuple(map(int,dt[0])) != tuple(map(int,day.split("-")))
        or track+"競輪" not in title
        or not re.search(rf"(?<!\d){race}R(?=\D|$|\d{{4}}年)",title)):
        raise ValueError("source date/venue/race mismatch")
    return title

def table_for(soup, headers):
    matches = []
    for table in soup.select("table"):
        first = table.find("tr")
        if first is None:
            continue
        heads = [compact(c.get_text(" ",strip=True)) for c in first.find_all("th",recursive=False)]
        if all(heads.count(h) == 1 for h in headers):
            matches.append((table,{h:heads.index(h) for h in headers}))
    if len(matches) != 1:
        raise ValueError("ambiguous or missing source table")
    return matches[0]

PREF = ("北海道 青森 岩手 宮城 秋田 山形 福島 茨城 栃木 群馬 埼玉 千葉 東京 神奈川 新潟 富山 石川 福井 山梨 長野 岐阜 静岡 愛知 三重 滋賀 京都 大阪 兵庫 奈良 和歌山 鳥取 島根 岡山 広島 山口 徳島 香川 愛媛 高知 福岡 佐賀 長崎 熊本 大分 宮崎 鹿児島 沖縄 外国").split()

def roster(soup):
    table,_ = table_for(soup,("車番","選手名府県/年齢/期別","級班","直近4ヶ月の成績"))
    rows = {}
    for tr in table.find_all("tr")[1:]:
        vals = [compact(c.get_text(" ",strip=True)) for c in tr.find_all("td",recursive=False)]
        matches = [i for i,v in enumerate(vals)
                   if re.fullmatch(r".+/\d{1,3}/\d{2,3}(?:\(欠車\))?",v)]
        if not matches:
            continue
        if len(matches)!=1 or not 0<matches[0]<len(vals)-1:
            raise ValueError("ambiguous rider")
        i=matches[0]
        car=int(vals[i-1])
        identity=vals[i]
        namepref,age,period=identity.removesuffix("(欠車)").split("/")
        prefs=[pref for pref in PREF if namepref.endswith(pref) and len(namepref)>len(pref)]
        if len(prefs)!=1 or car in rows or not vals[i+1]:
            raise ValueError("invalid or duplicate rider")
        pref=prefs[0]
        rows[car]={"number":car,"name":namepref[:-len(pref)],"prefecture":pref,
                   "period":period,"grade":vals[i+1],"absent":identity.endswith("(欠車)")}
    if len(rows) not in (7,9) or sorted(rows)!=list(range(1,len(rows)+1)):
        raise ValueError("incomplete entry roster")
    return rows

def parse(entry_html,result_html,day,code,track,race,url,observed):
    from bs4 import BeautifulSoup
    p=source_url(url,code,race)
    entry_url=p._replace(query="").geturl()
    source_url(entry_url,code,race,True)
    entry=BeautifulSoup(entry_html,"html.parser")
    result=BeautifulSoup(result_html,"html.parser")
    if title_check(entry,day,track,race)!=title_check(result,day,track,race):
        raise ValueError("entry/result title differs")
    expected=roster(entry)
    if expected!=roster(result):
        raise ValueError("entry/result identity differs")
    table,idx=table_for(result,("着順","車番","選手名","決まり手"))
    rows={}
    for tr in table.find_all("tr")[1:]:
        vals=[compact(c.get_text(" ",strip=True)) for c in tr.find_all("td",recursive=False)]
        if len(vals)<=max(idx.values()) or not vals[idx["車番"]].isdigit():
            continue
        n=int(vals[idx["車番"]])
        if n not in expected or n in rows or vals[idx["選手名"]]!=expected[n]["name"]:
            raise ValueError("result identity differs")
        finish=vals[idx["着順"]]
        method=vals[idx["決まり手"]]
        if not ((finish.isdigit() and 1<=int(finish)<=len(expected)) or
                finish in {"欠車","取消","失格","落車棄権","途中棄権","棄権","落","失"}):
            raise ValueError("unsupported finish")
        if expected[n]["absent"] and finish!="欠車":
            raise ValueError("absent rider mismatch")
        if method not in {"","差","捲","逃","ク"}:
            raise ValueError("unsupported method")
        rows[n]={**expected[n],"finish":finish,"method":method}
    if set(rows)!=set(expected) or not any(r["finish"]=="1" and r["method"] in {"差","捲","逃"} for r in rows.values()):
        raise ValueError("incomplete or unconfirmed result")
    payload={"race_id":key_for(day,code,race),"track":track,"entry_url":entry_url,
             "entry_use":"IDENTITY_ONLY_NOT_PRE_RACE_OBSERVATION",
             "entry_sha256":digest(entry_html),"result_sha256":digest(result_html),
             "riders":[rows[n] for n in sorted(rows)]}
    return row_for(day,code,race,url,observed,payload)

def row_for(day,code,race,url,observed,payload):
    key=key_for(day,code,race)
    source_url(url,code,race)
    stamp=datetime.fromisoformat(observed)
    if stamp.utcoffset() is None or date.fromisoformat(day)>stamp.astimezone(TZ).date():
        raise ValueError("invalid observation time")
    riders=payload["riders"]
    if (payload["race_id"]!=key or len(riders) not in (7,9)
        or [r["number"] for r in riders]!=list(range(1,len(riders)+1))
        or any(not r.get("name") or not r.get("prefecture") or not r.get("period") for r in riders)
        or not any(r.get("finish")=="1" and r.get("method") in {"差","捲","逃"} for r in riders)
        or payload.get("entry_use")!="IDENTITY_ONLY_NOT_PRE_RACE_OBSERVATION"
        or payload.get("entry_url")!=urlsplit(url)._replace(query="").geturl()
        or any(not re.fullmatch(r"[0-9a-f]{64}",payload.get(x,"")) for x in ("entry_sha256","result_sha256"))):
        raise ValueError("invalid race payload")
    data=canonical(payload)
    if len(data.encode("utf-16-le"))//2>48000:
        raise ValueError("cell size")
    return [key,day,code,str(race),str(len(riders)),url,observed,data,digest(data)]

def audit(rows):
    if not rows or rows[0]!=HEADER:
        raise ValueError("ledger header mismatch")
    found={}
    for row in rows[1:]:
        if len(row)!=len(HEADER) or row[0] in found or digest(row[7])!=row[8]:
            raise ValueError("invalid or duplicate ledger row")
        if row_for(row[1],row[2],int(row[3]),row[5],row[6],json.loads(row[7]))!=row:
            raise ValueError("ledger metadata mismatch")
        found[row[0]]=row
    return found

def classify_policy(raw, content_type):
    """Return safe diagnostics only; an unverified policy never permits a fetch."""
    mime = content_type.partition(";")[0].strip().lower()
    info = {"http_status":200,"media_type":mime if mime in ("text/plain","text/html","application/json") else "OTHER_OR_MISSING",
            "byte_count":len(raw),"sha256":hashlib.sha256(raw).hexdigest()}
    try:
        body = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return {**info,"status":"SOURCE_POLICY_INVALID_ENCODING"}
    if mime != "text/plain" or re.search(r"<(?:!doctype|html|head|body)\b",body,re.I):
        return {**info,"status":"SOURCE_POLICY_NON_TEXT_OR_HTML"}
    lines = [line.split("#",1)[0].strip() for line in body.splitlines()]
    active = [line for line in lines if line]
    if not active:
        # RFC 9309 permits empty policies. Do not treat that as permission
        # to collect or store this provider's data while its terms are unresolved.
        return {**info,"status":"SOURCE_POLICY_EMPTY_TERMS_REVIEW"}
    if not any(re.fullmatch(r"user-agent\s*:\s*(?:\*|[A-Za-z_-]+)",line,re.I) for line in active):
        return {**info,"status":"SOURCE_POLICY_NO_VALID_AGENT"}
    return {**info,"status":"SOURCE_POLICY_GROUP_PRESENT"}

def read_policy(session, targets, agent):
    from urllib.robotparser import RobotFileParser
    with session.get("https://"+HOST+"/robots.txt",allow_redirects=False,timeout=(10,20),stream=True) as response:
        if response.status_code != 200:
            print(canonical({"stage":"source_policy","http_status":response.status_code,
                             "status":"SOURCE_POLICY_HTTP_STOP","race_requests":0}),flush=True)
            raise RuntimeError("SOURCE_POLICY_HTTP_STOP")
        raw=bytearray()
        for chunk in response.iter_content(8192):
            raw.extend(chunk)
            if len(raw)>128000:
                raise RuntimeError("SOURCE_POLICY_TOO_LARGE")
        info=classify_policy(bytes(raw),response.headers.get("Content-Type",""))
    if info["status"]=="SOURCE_POLICY_GROUP_PRESENT":
        robots=RobotFileParser()
        robots.parse(bytes(raw).decode("utf-8-sig").splitlines())
        info["status"]="SOURCE_POLICY_RULES_ALLOW" if all(robots.can_fetch(agent,url) for url in targets) else "SOURCE_POLICY_DENIED"
    print(canonical({"stage":"source_policy",**info,"race_requests":0}),flush=True)
    return info["status"]

def policy_check():
    import requests
    _,code,_,race,url=ACCEPTANCE
    p=source_url(url,code,race)
    agent="RACE-INSIGHT-RI3/1.0"
    with requests.Session() as session:
        session.headers["User-Agent"]=agent
        status=read_policy(session,(p._replace(query="").geturl(),url),agent)
    print(canonical({"status":status,"race_requests":0,"writes":0,"mode":"policy_only"}),flush=True)
    if status!="SOURCE_POLICY_RULES_ALLOW":
        raise RuntimeError(status)

def fetch_pair(url,code,race):
    import requests
    p=source_url(url,code,race)
    entry=p._replace(query="").geturl()
    agent="RACE-INSIGHT-RI3/1.0"
    with requests.Session() as session:
        session.headers["User-Agent"]=agent
        status=read_policy(session,(entry,url),agent)
        if status!="SOURCE_POLICY_RULES_ALLOW":
            raise RuntimeError(status)
        def get(target,limit):
            with session.get(target,allow_redirects=False,timeout=(10,20),stream=True) as response:
                if response.status_code!=200:
                    raise RuntimeError("SOURCE_HTTP_"+str(response.status_code))
                data=bytearray()
                for chunk in response.iter_content(8192):
                    data.extend(chunk)
                    if len(data)>limit:
                        raise RuntimeError("SOURCE_TOO_LARGE")
                return bytes(data).decode("utf-8-sig")
        return get(entry,3000000),get(url,3000000)

def cells(row):
    return {"values": [{"userEnteredValue": {"stringValue": value}} for value in row]}

class Ledger:
    def __init__(self):
        from google.oauth2 import service_account
        from google.auth.transport.requests import AuthorizedSession
        self.session = AuthorizedSession(service_account.Credentials.from_service_account_info(
            json.loads(os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"]),
            scopes=["https://www.googleapis.com/auth/spreadsheets"]))
        self.base = "https://sheets.googleapis.com/v4/spreadsheets/" + os.environ["RI3_KEIRIN_SHEET_ID"]

    def request(self, method, suffix="", **kwargs):
        response = self.session.request(method, self.base + suffix, timeout=30, **kwargs)
        if response.status_code != 200:
            raise RuntimeError("Sheets " + method + " HTTP " + str(response.status_code))
        return response.json()

    def metadata(self):
        return self.request("GET", params={"fields":"sheets.properties(sheetId,title)"})["sheets"]

    def ensure(self):
        props = [x["properties"] for x in self.metadata()]
        matches = [x for x in props if x["title"] == TAB or x["sheetId"] == TAB_ID]
        if matches:
            if matches != [{"sheetId":TAB_ID,"title":TAB}]:
                raise ValueError("RI3 ledger identity mismatch")
            self.sheet_id = TAB_ID
        else:
            if any(x["sheetId"] == TAB_ID for x in props):
                raise ValueError("reserved new ledger ID already used")
            self.sheet_id = TAB_ID
            requests = [
                {"addSheet":{"properties":{"sheetId":TAB_ID,"title":TAB,
                    "gridProperties":{"rowCount":1000,"columnCount":len(HEADER),"frozenRowCount":1}}}},
                {"updateCells":{"start":{"sheetId":TAB_ID,"rowIndex":0,"columnIndex":0},
                    "rows":[cells(HEADER)],"fields":"userEnteredValue"}}]
            try:
                self.request("POST", ":batchUpdate", json={"requests":requests})
            except Exception:
                # Reconcile once, never blindly retry an ambiguous create.
                if not any(x["properties"]["title"] == TAB and x["properties"]["sheetId"] == TAB_ID
                           for x in self.metadata()):
                    raise
        return self.read()

    def read(self):
        values = self.request("GET", "/values/" + quote("'" + TAB + "'!A:I", safe=""),
                              params={"valueRenderOption":"UNFORMATTED_VALUE"}).get("values", [])
        return audit(values)

    def save(self, row):
        before = self.read()
        if row[0] in before:
            return "ALREADY_PRESENT"
        expected = dict(before)
        expected[row[0]] = row
        try:
            self.request("POST", ":batchUpdate", json={"requests":[{"appendCells":{
                "sheetId":self.sheet_id,"rows":[cells(row)],"fields":"userEnteredValue"}}]})
        except Exception:
            # One reconciliation only; never append again in the same attempt.
            if self.read() != expected:
                raise RuntimeError("WRITE_OUTCOME_UNCONFIRMED") from None
            return "VERIFIED_AFTER_UNKNOWN_RESPONSE"
        if self.read() != expected:
            raise RuntimeError("POST_WRITE_VERIFICATION_FAILED")
        return "VERIFIED_SAVED"


def accept():
    day,code,track,race,url=ACCEPTANCE
    ledger=Ledger()
    existing=ledger.ensure()
    key=key_for(day,code,race)
    if key in existing:
        print(canonical({"race_id":key,"receipt":"ALREADY_PRESENT_VERIFIED","writes":0}))
        return
    entry,result=fetch_pair(url,code,race)
    row=parse(entry,result,day,code,track,race,url,datetime.now(TZ).isoformat())
    receipt=ledger.save(row)
    print(canonical({"race_id":key,"rider_count":int(row[4]),"receipt":receipt,
                     "entry_use":"IDENTITY_ONLY_NOT_PRE_RACE_OBSERVATION"}))
    if not receipt.startswith("VERIFIED"):
        raise RuntimeError("acceptance did not verify new row")

def read_only_audit():
    ledger=Ledger()
    props=[x["properties"] for x in ledger.metadata()]
    matches=[x for x in props if x["title"]==TAB or x["sheetId"]==TAB_ID]
    if matches != [{"sheetId":TAB_ID,"title":TAB}]:
        raise ValueError("RI3 ledger identity mismatch")
    rows=ledger.read()
    print(canonical({"status":"RI3_KEIRIN_LEDGER_AUDIT_OK",
                     "verified_races":len(rows),"verified_riders":sum(int(r[4]) for r in rows.values()),
                     "hash_mismatches":0,"duplicate_keys":0,"source_requests":0,"writes":0}),flush=True)


def self_test():
    day,code,track,race,url=ACCEPTANCE
    from html import escape
    title=f"{track}競輪 {race}R 2026年12月5日"
    names=["テスト"+str(n) for n in range(1,8)]
    entry="<table><tr><th>車番</th><th>選手名府県/年齢/期別</th><th>級班</th><th>直近4ヶ月の成績</th></tr>"
    for n,name in enumerate(names,1):
        entry+=f"<tr><td>{n}</td><td>{name}東京/30/100</td><td>A1</td><td></td></tr>"
    entry+="</table>"
    results="<table><tr><th>着順</th><th>車番</th><th>選手名</th><th>決まり手</th></tr>"
    for n,name in enumerate(names,1):
        results+=f"<tr><td>{n}</td><td>{n}</td><td>{name}</td><td>{'差' if n==1 else ''}</td></tr>"
    results+="</table>"
    h="<title>"+title+"</title>"
    row=parse(h+entry,h+entry+results,day,code,track,race,url,"2026-12-15T22:00:00+09:00")
    assert audit([HEADER,row])=={row[0]:row}
    for bad in ([HEADER,row,row],[HEADER,row[:-1]],[HEADER,row[:-1]+["0"*64]]):
        try:
            audit(bad)
        except ValueError:
            continue
        raise AssertionError("bad row accepted")
    try:
        parse(h+entry,h+entry+results.replace("テスト1","別人",1),day,code,track,race,url,"2026-12-15T22:00:00+09:00")
    except ValueError:
        pass
    else:
        raise AssertionError("mismatch accepted")
    class Fake:
        sheet_id=1
        def __init__(self,mode):
            self.mode=mode
            self.rows={}
            self.calls=0
        def read(self):
            return dict(self.rows)
        def request(self,*a,**kw):
            self.calls+=1
            if self.mode!="missing":
                self.rows[row[0]]=row
            if self.mode!="normal":
                raise RuntimeError("simulated")
    for mode,status in (("normal","VERIFIED_SAVED"),("unknown","VERIFIED_AFTER_UNKNOWN_RESPONSE")):
        fake=Fake(mode)
        assert Ledger.save(fake,row)==status
        assert Ledger.save(fake,row)=="ALREADY_PRESENT" and fake.calls==1
    fake=Fake("missing")
    try:
        Ledger.save(fake,row)
    except RuntimeError:
        assert fake.calls==1
    else:
        raise AssertionError("unknown write accepted")
    for raw,mime,status in (
        (b"", "text/plain", "SOURCE_POLICY_EMPTY_TERMS_REVIEW"),
        (b"# no rules", "text/plain", "SOURCE_POLICY_EMPTY_TERMS_REVIEW"),
        (b"<html>denied</html>", "text/plain", "SOURCE_POLICY_NON_TEXT_OR_HTML"),
        (b"User-agent: *", "text/html", "SOURCE_POLICY_NON_TEXT_OR_HTML"),
        (b"access denied", "text/plain", "SOURCE_POLICY_NO_VALID_AGENT"),
        (b"\xff", "text/plain", "SOURCE_POLICY_INVALID_ENCODING"),
        (b"User-agent: *\nDisallow: /", "text/plain", "SOURCE_POLICY_GROUP_PRESENT"),
    ):
        assert classify_policy(raw,mime)["status"] == status
    print("RI3_KEIRIN_INDEPENDENT_SELF_TEST_OK")

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("mode",choices=["self-test","acceptance","policy-check","audit"])
    args=p.parse_args()
    if args.mode=="self-test":
        self_test()
    elif args.mode=="policy-check":
        policy_check()
    elif args.mode=="audit":
        read_only_audit()
    else:
        accept()
