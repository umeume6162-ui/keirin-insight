"""Read exactly one official profile. Candidate evidence only; never writes a ledger or feed."""
import argparse
import datetime as dt
import hashlib
from html.parser import HTMLParser
import json
import re
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.robotparser import RobotFileParser
from audit_evidence_sheet import person

MAX_BYTES = 1_000_000
AGENT = "KEIRIN-INSIGHT-readonly"

class TableRows(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.pending, self.rows = [], []

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.pending.append([])
        elif tag in ("th", "td") and self.pending:
            self.pending[-1].append([dict(attrs).get("id"), ""])

    def handle_data(self, data):
        if self.pending and self.pending[-1]:
            cell = self.pending[-1][-1]
            cell[1] += data

    def handle_endtag(self, tag):
        if tag == "tr" and self.pending:
            row = self.pending.pop()
            self.rows.append([(k, text.strip()) for k, text in row])

def profile_url(url):
    if not re.fullmatch(r"https://(?:www\.)?keirin\.jp/pc/racerprofile\?snum=[0-9]{6}", url):
        raise ValueError("not an official KEIRIN.JP profile URL with one six-digit registration")
    return url[-6:]

def parse_profile(html, url, name, prefecture, period):
    number = profile_url(url)
    parser = TableRows()
    parser.feed(html)
    headers = ["氏名", "フリガナ", "府県", "生年月日", "年齢", "性別", "登録番号"]
    indexes = [i for i, row in enumerate(parser.rows) if [v for _, v in row] == headers]
    if len(indexes) != 1 or sum(k == "PlayerNo" for r in parser.rows for k, _ in r) != 1:
        raise ValueError("expected one official identity table")
    i = indexes[0]
    record, period_header, period_row = parser.rows[i+1:i+4]
    if len(record) != 7 or record[-1] != ("PlayerNo", number):
        raise ValueError("official registration text and URL disagree")
    if not period_header or period_header[0][1] != "期別" or not period_row:
        raise ValueError("missing official period")
    mp = re.fullmatch(r"([0-9]+)期", period_row[0][1])
    if not mp:
        raise ValueError("invalid official period")
    fields = (record[0][1], record[2][1], mp[1])
    expected = person(name, prefecture, period)
    if not all(expected) or expected != person(*fields):
        raise ValueError("official identity does not match the intended rider")
    return dict(id=number, name=fields[0], prefecture=fields[1], period=fields[2])

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def get(url):
    opener = build_opener(NoRedirect())
    with opener.open(Request(url, headers={"User-Agent": AGENT}), timeout=18) as response:
        if response.status != 200 or response.geturl() != url:
            raise ValueError("unexpected HTTP status or final source URL")
        body = response.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES:
            raise ValueError("source exceeds read limit")
        return body, response.headers.get_content_charset()

def robots_allows(policy, url):
    # RFC 9309 §2.2.2: the most specific matching rule wins, not the first line.
    # Support this source's plain ASCII prefixes only; fail closed for other patterns.
    prefixes = re.findall(r"(?mi)^\s*(?:allow|disallow)\s*:\s*([^#\r\n]*)", policy)
    if not prefixes or any(re.search(r"[\*\$%]|[^\x00-\x7f]", x) for x in prefixes):
        raise ValueError("unrecognized robots path policy")
    rules = RobotFileParser()
    rules.parse(policy.splitlines())
    groups = [e for e in rules.entries if e.applies_to(AGENT)]
    if not groups and rules.default_entry is not None:
        groups = [rules.default_entry]
    if not groups:
        raise ValueError("unavailable robots group")
    target = urlsplit(url).path + "?" + urlsplit(url).query
    matches = [r for group in groups for r in group.rulelines if r.applies_to(target)]
    if not matches:
        return True
    return max(matches, key=lambda r: (len(r.path), r.allowance)).allowance

def read(url, name, prefecture, period):
    profile_url(url)
    rb, enc = get("https://" + urlsplit(url).hostname + "/robots.txt")
    rule_text = rb.decode(enc or "utf-8")
    if not re.search(r"(?mi)^user-agent\s*:", rule_text):
        raise ValueError("robots.txt policy unavailable")
    if not robots_allows(rule_text, url):
        raise ValueError("robots.txt disallows this profile")
    body, encoding = get(url)
    captured = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds")
    return {"status":"DIRECT_OBSERVATION_ONLY","formalPass":False,"saved":False,"source":url,
            "retrievedAt":captured,"profileSha256":hashlib.sha256(body).hexdigest(),
            "profile":parse_profile(body.decode(encoding or "utf-8"),url,name,prefecture,period)}

def self_test():
    h = "<table><tr><td>氏名</td><td>フリガナ</td><td>府県</td><td>生年月日</td><td>年齢</td><td>性別</td><td>登録番号</td></tr><tr><td>試験　選手</td><td>-</td><td>岡山県</td><td>-</td><td>-</td><td>-</td><td id='PlayerNo'>000001</td></tr><tr><td>期別</td></tr><tr><td>99期</td></tr></table>"
    u = "https://www.keirin.jp/pc/racerprofile?snum=000001"
    assert parse_profile(h,u,"試験選手","岡山","99")["id"] == "000001"
    for bad in (h.replace("000001","000002"),h.replace("99期","98期"),h.replace("岡山県","福岡県"),h+h):
        try: parse_profile(bad,u,"試験選手","岡山","99")
        except ValueError: pass
        else: raise AssertionError("must reject ambiguous or conflicting profile")
    for bad in (u+"&extra=1",u.replace("www.keirin.jp","www.keirin.jp.example"),u.replace("000001","1")):
        try: profile_url(bad)
        except ValueError: pass
        else: raise AssertionError("must reject unofficial or malformed source")
    policy = "User-agent: *\nDisallow: /\nAllow: /pc/racerprofile\n"
    assert robots_allows(policy,u)
    assert not robots_allows(policy,"https://keirin.jp/pc/private")
    print("OK official direct profile, leading zero, conflicts and strict source")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test",action="store_true")
    for f in ("url","name","prefecture","period"): parser.add_argument("--"+f)
    a=parser.parse_args()
    if a.self_test: self_test(); return
    if not all((a.url,a.name,a.prefecture,a.period)): parser.error("all identity arguments are required")
    print(json.dumps(read(a.url,a.name,a.prefecture,a.period),ensure_ascii=False))

if __name__=="__main__":
    main()
