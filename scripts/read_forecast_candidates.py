#!/usr/bin/env python3
"""Read-only K-Dreams forecast discovery; never grants formal PASS."""
import argparse
import hashlib
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
import requests
from bs4 import BeautifulSoup
from result_robots import require_robots_access

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from plan_missing_lines import queue

AGENT = "KEIRIN-INSIGHT-Research/1.0"
def load(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))

def meeting_prefixes(lines):
    found = {}
    for item in lines["races"]:
        day, code, race = (item.get("key") or item["id"]).split("|")
        p = urlsplit(item.get("officialVerification", {}).get("source", ""))
        if p.scheme != "https" or p.netloc != "keirin.kdreams.jp":
            continue
        m = re.fullmatch(r"(/gamboo/keirin-kaisai/race-card/yoso/"+code+r"\d{8}/"+code+r"\d{12}/)(\d{1,2})/", p.path)
        if m and int(m.group(2)) == int(race):
            found.setdefault((day,code),set()).add((m.group(1),"/"))
        m = re.fullmatch(r"(/[a-z][a-z0-9-]*/racedetail/"+code+r"\d{12})(\d{2})/", p.path)
        if m and int(m.group(2)) == int(race):
            found.setdefault((day,code),set()).add((m.group(1),"padded"))
    return found

def verified_result_page(c, results):
    """Reuse only the exact source URL already recorded for this formal result.

    This is a read-only forecast discovery candidate, never a source of
    automatic line PASS. The page must still be fetched and checked.
    """
    item = results.get(c["key"])
    if not item:
        return None
    source = item.get("officialVerification", {}).get("source", "")
    if not isinstance(source, str):
        return None
    day, code, race = c["key"].split("|")
    p = urlsplit(source)
    if (p.scheme != "https" or p.netloc != "keirin.kdreams.jp"
            or p.username or p.password or p.fragment
            or parse_qs(p.query, keep_blank_values=True) not in (
                {"pageType": ["showResult"]},
                {"pageType": ["KS_RACE_CARD_PAGE_TYPE_SHOW_RESULT"]})
            or not re.fullmatch(
                r"/[a-z][a-z0-9-]*/racedetail/" + re.escape(code)
                + r"\d{12}" + f"{int(race):02d}" + r"/", p.path)):
        return None
    if item.get("date") != day or item.get("track") != c.get("track"):
        return None
    return source


def source_urls(c, meetings, verified_results=None):
    """K-Dreams-only line candidate URLs; never fall back to another publisher."""
    day, code, race = c["key"].split("|")
    if not 1 <= int(race) <= 12:
        return []
    urls = []
    primary = verified_result_page(c, verified_results or {})
    if primary:
        urls.append(primary)
    for prefix, style in sorted(meetings.get((day,code),set())):
        suffix = f"{int(race):02d}/" if style == "padded" else f"{int(race)}/"
        candidate = "https://keirin.kdreams.jp"+prefix+suffix
        if candidate not in urls:
            urls.append(candidate)
    return urls

def kdreams_groups(soup, size):
    """Parse only explicit K-Dreams line separators and full 7/9-car rosters.

    Some archived racecards use .line_position_inner; current pages use
    .line_position directly. No tactics labels or finishing order imply groups.
    """
    if size not in (7, 9):
        return None
    blocks = soup.select("dl.line_position .line_position_inner")
    if not blocks:
        blocks = soup.select(".racecard_footer-contents .line_position")
    if len(blocks) != 1:
        return None
    groups, current = [], []
    had_separator = False
    for item in blocks[0].find_all(recursive=False):
        classes = set(item.get("class", []))
        if item.name != "span" or "icon_p" not in classes:
            return None
        if classes == {"icon_p", "space"} and not item.get_text(strip=True) and not item.find():
            had_separator = True
            if current:
                groups.append(current)
                current = []
            continue
        if classes != {"icon_p"}:
            return None
        children = item.find_all(recursive=False)
        if (len(children) == 1 and children[0].get("class") == ["p000"]
                and children[0].get_text(strip=True) == "←"
                and not groups and not current):
            continue
        if (len(children) != 2 or any(ch.name != "span" or ch.find() for ch in children)):
            return None
        num = children[0].get_text(strip=True)
        if (not re.fullmatch(r"[1-9]", num)
                or children[0].get("class") not in (["p00"+num], ["p0"+num.zfill(2)])):
            return None
        role_class = children[1].get("class", [])
        if (len(role_class) != 1 or not re.fullmatch(r"p\d{3}", role_class[0])
                or not children[1].get_text(strip=True)):
            return None
        current.append(int(num))
    if current:
        groups.append(current)
    if not had_separator or not groups:
        return None
    return groups if sorted(n for g in groups for n in g) == list(range(1,size+1)) else None

def identity_diagnostic(tables, candidate):
    """Compare labelled roster cells; observation only, not formal approval."""
    from compare_race_results import normalized_name, normalized_prefecture
    if not candidate or not candidate.get("referenceIdentityComplete"):
        return {"status": "REFERENCE_INCOMPLETE", "matched": 0}
    refs = candidate["referenceRiders"]
    expected = {int(r["number"]): r for r in refs}
    for table in tables:
        headers = [re.sub(r"\s+", "", h) for h in table["headers"]]
        if "車番" not in headers or not any("選手名" in h and "府県" in h and "期別" in h for h in headers):
            continue
        observed = {}
        for row in table["rows"]:
            for i, cell in enumerate(row):
                if i == 0 or not re.fullmatch(r"[1-9]", row[i-1]):
                    continue
                m = re.fullmatch(r"(.+)/(\d+)/(\d+)", cell)
                if not m:
                    continue
                n = int(row[i-1])
                if n in observed:
                    return {"status": "DUPLICATE_CAR", "matched": 0}
                observed[n] = (re.sub(r"\s+", "", m.group(1)), m.group(3))
        if set(observed) != set(expected):
            continue
        matched = []
        for n, r in expected.items():
            label = normalized_name(r["name"]) + normalized_prefecture(r["prefecture"])
            if observed[n] == (label, str(r["period"])):
                matched.append(n)
        return {"status": "ALL_MATCH" if len(matched) == len(expected) else "MISMATCH",
                "matched": len(matched), "expected": len(expected),
                "unmatchedCars": sorted(set(expected) - set(matched))}
    return {"status": "ROSTER_UNCONFIRMED", "matched": 0}


def inspect(html, candidate=None):
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    # Diagnostic excerpts only; never infer line boundaries from whitespace.
    excerpts = []
    structures = []
    for node in soup.find_all(string=re.compile("並び予想|ライン予想|並び想定")):
        parent = node.parent
        if parent.name in ("script", "style"):
            continue
        block = parent.parent or parent
        value = block.get_text(" ", strip=True)
        if value not in excerpts:
            excerpts.append(value[:1200])
            # Preserve the published element hierarchy, not inferred groups.
            structures.append(str(block)[:12000])
        if len(excerpts) >= 5:
            break
    # Preserve labelled table rows for subsequent exact identity comparison.
    tables = []
    for table in soup.find_all("table"):
        heads = [th.get_text(" ", strip=True) for th in table.find_all("th")[:30]]
        if not any("選手名" in re.sub(r"\s+", "", h) for h in heads) and not ("netkeiba" in title.lower() and len(table.find_all("tr")) >= 7):
            continue
        rows = []
        for tr in table.find_all("tr")[:20]:
            cells = [td.get_text(" ", strip=True) for td in tr.find_all(["th","td"], recursive=False)]
            if cells:
                rows.append(cells)
        tables.append({"headers":heads,"rows":rows})
        if len(tables) >= 3:
            break
    # Preserve same-race entry identity tables alongside published forecast observations.
    identity_links = [a.get("href") for a in soup.select("a[href]") if "/race/shutuba/" in a.get("href", "") or "/race/entry/" in a.get("href", "")][:20]
    # Keep compact racecard observations including full identity text if published.
    return {"identityLinks": identity_links, "title": title, "kdreamsGroupCandidate": kdreams_groups(soup, candidate.get("size")) if candidate else None, "forecastLabelContexts": excerpts,
            "forecastElementHtml": structures, "riderTableObservations": tables, "identityDiagnostic": identity_diagnostic(tables, candidate)}

def rotating_offset(missing, limit, day):
    """Select a daily page without persistent state or writes."""
    if missing < 0 or not 5 <= limit <= 20:
        raise ValueError("Invalid rotation bounds")
    pages = max(1, (missing + limit - 1) // limit)
    return (day.toordinal() % pages) * limit


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--rotate-daily", action="store_true", help="Rotate across current missing pages by JST date")
    p.add_argument("--self-test", action="store_true")
    a = p.parse_args()
    if a.self_test:
        from datetime import date, timedelta
        day = date(2026, 12, 6)
        assert rotating_offset(0, 5, day) == 0
        assert rotating_offset(4, 5, day) == 0
        assert {rotating_offset(12, 5, day + timedelta(days=n)) for n in range(3)} == {0, 5, 10}
        lines = {"races":[{"id":"2026-01-02|85|3","officialVerification":{
            "source":"https://keirin.kdreams.jp/gamboo/keirin-kaisai/race-card/yoso/8520260101/85202601010200/3/"}}]}
        meetings = meeting_prefixes(lines)
        assert source_urls({"key":"2026-01-02|85|6"},meetings)[0].endswith("/85202601010200/6/")
        assert source_urls({"key":"2026-01-03|85|6"},meetings) == []
        assert source_urls({"key":"2026-01-02|22|6"},meetings) == []
        known = "https://keirin.kdreams.jp/matsudo/racedetail/3120261030030003/?pageType=showResult"
        one = {"key":"2026-11-01|31|3","track":"松戸"}
        record = {"key":one["key"],"date":"2026-11-01","track":"松戸",
                  "officialVerification":{"source":known}}
        assert source_urls(one,{}, {one["key"]:record}) == [known]
        for bad in (known.replace("0003/", "0004/"),
                    known + "&unknown=1",
                    known.replace("keirin.kdreams.jp", "evil.example"),
                    known.replace("showResult", "odds")):
            record["officialVerification"]["source"] = bad
            assert verified_result_page(one,{one["key"]:record}) is None
        record["officialVerification"]["source"] = known
        record["track"] = "別場"
        assert verified_result_page(one,{one["key"]:record}) is None
        fixture = '<dl class="line_position"><dd><div class="line_position_inner">' + ''.join(
            '<span class="icon_p"><span class="p00'+str(n)+'">'+str(n)+'</span><span class="p201">先行</span></span>'
            + ('<span class="icon_p space"></span>' if n in (3,5) else '')
            for n in range(1,8)) + '</div></dd></dl>'
        assert inspect(fixture,{"size":7})["kdreamsGroupCandidate"] == [[1,2,3],[4,5],[6,7]]
        direct = '<dl class="racecard_footer-contents"><dd><div class="line_position">' + ''.join(
            '<span class="icon_p"><span class="p00'+str(n)+'">'+str(n)+'</span><span class="p105">追込</span></span>'
            + ('<span class="icon_p space"></span>' if n in (3,5) else '')
            for n in range(1,8)) + '</div></dd></dl>'
        assert inspect(direct,{"size":7})["kdreamsGroupCandidate"] == [[1,2,3],[4,5],[6,7]]
        assert inspect(direct.replace('p007','p006'),{"size":7})["kdreamsGroupCandidate"] is None
        assert inspect(direct.replace('>7<','>6<'),{"size":7})["kdreamsGroupCandidate"] is None
        assert inspect(direct.replace('icon_p space','icon_p other'),{"size":7})["kdreamsGroupCandidate"] is None
        assert inspect('<div class="DeployYosoIn"><div class="DeployYosoWrap"><div class="DeployBox"></div></div></div>',{"size":7})["kdreamsGroupCandidate"] is None
        roster = {"referenceIdentityComplete": True, "referenceRiders": [
            {"number": n, "name": "選手"+str(n), "prefecture": "北海", "period": "89"}
            for n in range(1,8)]}
        table = {"headers": ["車 番", "選手名 府県/年齢/期別"],
                 "rows": [[str(n), "選手"+str(n)+" 北海道/46/89"] for n in range(1,8)]}
        assert identity_diagnostic([table], roster)["status"] == "ALL_MATCH"
        table["rows"][0][1] = "別人 北海道/46/89"
        assert identity_diagnostic([table], roster)["unmatchedCars"] == [1]
        table["rows"].append(table["rows"][0])
        assert identity_diagnostic([table], roster)["status"] == "DUPLICATE_CAR"
        print("SELF_TEST_OK: K-Dreams-only discovery, full-roster and direct/nested forecast markup")
        return
    lines = load("verified-line-snapshots-feed-v1.json")
    results = load("verified-results-feed-v1.json")
    if a.rotate_daily and a.offset != 0:
        p.error("--rotate-daily cannot be combined with a nonzero --offset")
    riders = load("verified-rider-results-feed-v1.json")
    q = queue(results, lines, a.limit, a.offset, riders)
    if a.rotate_daily:
        from zoneinfo import ZoneInfo
        day = datetime.now(ZoneInfo("Asia/Tokyo")).date()
        offset = rotating_offset(q["missing"], a.limit, day)
        if offset:
            q = queue(results, lines, a.limit, offset, riders)
        print(json.dumps({"rotationDate": day.isoformat(), "offset": offset, "missing": q["missing"], "selected": len(q["candidates"]), "formalPass": False}), flush=True)
    verified_results = {r["key"]: r for r in results["races"]}
    meetings = meeting_prefixes(lines)
    blocked_hosts = set()
    retrieved_keys = set()
    extracted_keys = set()
    for c in q["candidates"]:
        urls = source_urls(c,meetings,verified_results)
        if not urls:
            print(json.dumps({"key":c["key"],"state":"NO_KNOWN_URL_PATTERN","formalPass":False}),flush=True)
        for url in urls:
            host = urlsplit(url).netloc
            record = {"key":c["key"],"candidateUrl":url,"formalPass":False}
            if host in blocked_hosts:
                record.update(state="HOLD",reason="Host policy unavailable earlier in this run")
                print(json.dumps(record,ensure_ascii=False),flush=True)
                continue
            try:
                require_robots_access(url,host,AGENT)
            except (requests.RequestException,ValueError) as e:
                if "prohibit" not in str(e):
                    blocked_hosts.add(host)
                record.update(state="HOLD",reason=str(e))
                print(json.dumps(record,ensure_ascii=False),flush=True)
                continue
            try:
                with requests.get(url,headers={"User-Agent":AGENT},timeout=15,allow_redirects=False,stream=True) as r:
                    if r.status_code != 200:
                        raise ValueError(f"HTTP {r.status_code}")
                    data = bytearray()
                    for chunk in r.iter_content(65536):
                        data.extend(chunk)
                        if len(data)>3000000:
                            raise ValueError("HTML too large")
                    record.update(inspect(bytes(data), c))
                    record.update(state="HTML_RETRIEVED_UNVERIFIED",sha256=hashlib.sha256(data).hexdigest(),retrievedAt=datetime.now(timezone.utc).isoformat())
            except (requests.RequestException,ValueError) as e:
                record.update(state="HOLD",reason=str(e))
            time.sleep(1)
            print(json.dumps(record,ensure_ascii=False),flush=True)
            if record["state"] == "HTML_RETRIEVED_UNVERIFIED":
                retrieved_keys.add(c["key"])
            if record.get("kdreamsGroupCandidate"):
                extracted_keys.add(c["key"])
            if record.get("kdreamsGroupCandidate") and record.get("riderTableObservations"):
                break

    if a.rotate_daily:
        selected = len(q["candidates"])
        print(json.dumps({
            "selected": selected,
            "htmlRetrieved": len(retrieved_keys),
            "lineCandidateExtracted": len(extracted_keys),
            "withoutHtml": selected - len(retrieved_keys),
            "formalPass": False,
        }), flush=True)
        if selected and not retrieved_keys:
            raise SystemExit("No source HTML retrieved for the selected forecast candidates")

if __name__ == "__main__":
    main()
