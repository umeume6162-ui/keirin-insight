#!/usr/bin/env python3
"""Read-only, conservative netkeirin result HTML adapter for any historical date.

Produces *one source observation* for compare_race_results.py, never formal PASS
or Google writes. The race identity comes from the page, not the input alone.
Reject ambiguous/incomplete 7/9 rider results, unknown statuses, and bad provenance.
"""
import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup

# Shared race-class compatibility policy; source-specific parsing stays here.
from collect_lotoplace_result import compact, grade_matches, norm, result_metric_columns, raw_result_metrics

EXCEPTIONS = {
    "失": "失格", "失格": "失格",
    "欠": "欠車", "欠車": "欠車",
    "取消": "取消", "取": "取消",
    "落": "落車棄権", "落車": "落車棄権", "落車棄権": "落車棄権",
    "棄": "棄権", "棄権": "棄権",
    "途中棄権": "途中棄権",
}


def validate_url(url, event_date, code, race):
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc != "keirin.netkeiba.com" or parts.path != "/race/result/":
        raise ValueError("Only HTTPS netkeirin /race/result/ URL is supported")
    q = parse_qs(parts.query)
    expected_id = event_date.replace("-", "") + code.zfill(2) + str(race).zfill(2)
    if q.get("race_id") != [expected_id]:
        raise ValueError("Result URL race_id differs from requested date/track/race")
    return url


def extract(html, event_date, code, track, race, class_name, expected_cars, url, *, include_result_metrics=False):
    date.fromisoformat(event_date)
    if expected_cars not in (7, 9) or not 1 <= race <= 12 or not 1 <= int(code) <= 99:
        raise ValueError("Invalid race metadata")
    validate_url(url, event_date, code, race)
    soup = BeautifulSoup(html, "html.parser")
    heading = " ".join(norm(x.get_text(" ", strip=True)) for x in soup.select("title,h1"))
    # Race cards can mention other races in navigation. Verify the event in a heading.
    if track not in heading or not (
        event_date in heading or
        re.search(rf"{int(event_date[:4])}年\s*0?{int(event_date[5:7])}月\s*0?{int(event_date[8:])}日", heading)
    ):
        raise ValueError("Race date/venue not found in source heading")
    if not re.search(rf"(?<!\d){race}\s*R(?!\d)", heading):
        raise ValueError("Requested R not proven in page heading")
    matched_tables = []
    for table in soup.select("table"):
        for tr in table.select("tr"):
            names = [compact(c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"], recursive=False)]
            headers = {}
            for wanted, aliases in {
                "finish": ("着", "着順"), "number": ("車番",),
                "rider": ("選手名",), "method": ("決", "決まり手")
            }.items():
                indexes = [i for i, x in enumerate(names) if x in aliases]
                if len(indexes) == 1:
                    headers[wanted] = indexes[0]
            if len(headers) < 3 or not all(k in headers for k in ("finish", "number", "rider")):
                continue
            metric_columns = result_metric_columns(names, tr.find_all(["th", "td"], recursive=False), table) if include_result_metrics else None
            found = []
            for row in tr.find_next_siblings("tr"):
                cells = row.find_all(["th", "td"], recursive=False)
                if len(cells) <= max(headers.values()):
                    continue
                car = compact(cells[headers["number"]].get_text(" ", strip=True))
                if not car.isdigit() or not 1 <= int(car) <= expected_cars:
                    continue
                finished = compact(cells[headers["finish"]].get_text(" ", strip=True))
                rank = re.fullmatch(r"([1-9])着?", finished)
                ex = EXCEPTIONS.get(finished)
                if rank and 1 <= int(rank[1]) <= expected_cars:
                    finish = str(int(rank[1]))
                    exception = ""
                elif ex:
                    finish = exception = ex
                else:
                    raise ValueError("Unknown finish/exception state")
                rider_text = norm(cells[headers["rider"]].get_text(" ", strip=True))
                # Typical example: 伊藤司 福島 48歳 83期 A3
                match = re.match(
                    r"^(.+?)\s+([^\s\d/]+)\s+\d{1,2}歳\s+(\d{1,3})期\s+(A[123]|S[12]|SS|L[12])(?:\s|$)",
                    rider_text
                )
                if not match:
                    match = re.fullmatch(
                        r"(.+?)\s+(外国)\s+\d{1,2}歳\s+([-—]?)\s*(A[123]|S[12]|SS|L[12])",
                        rider_text)
                if not match:
                    raise ValueError("Name/prefecture/period not fully visible for car " + car)
                name, prefecture, period, source_grade = match.groups()
                if not grade_matches(source_grade, class_name):
                    raise ValueError("Rider class conflicts with requested race class")
                method = (compact(cells[headers["method"]].get_text(" ", strip=True))
                          if "method" in headers else "")
                result = {
                    "number": int(car), "name": name, "prefecture": prefecture,
                    "period": period, "finish": finish, "method": method,
                    "exception": exception
                }
                if include_result_metrics:
                    result["resultMetricsRaw"] = raw_result_metrics(cells, metric_columns)
                if prefecture == "外国":
                    result["period"] = period if period.isdigit() else ""
                    result["foreignSourceMarker"] = dict(
                        rawPrefecture="外国", number=int(car), sourceUrl=url,
                        raceKey=f"{event_date}|{str(code).zfill(2)}|{race}")
                found.append(result)
            if len(found) == expected_cars and sorted(x["number"] for x in found) == list(range(1, expected_cars + 1)):
                matched_tables.append(sorted(found, key=lambda x: x["number"]))
    if len(matched_tables) != 1:
        raise ValueError("Exactly one complete 7/9-car result table required")
    return {
        "sourceUrl": url, "sourceId": "netkeirin-result",
        "race": {"date": event_date, "trackCode": str(code).zfill(2),
                 "track": track, "race": race, "className": class_name,
                 "expectedCars": expected_cars},
        "results": matched_tables[0],
        "provenance": "HTML page observation; not independent PASS"
    }


def fetch(url):
    import requests
    from result_robots import require_robots_access
    agent = "KEIRIN-INSIGHT-Research/1.0 (one public result read-only)"
    require_robots_access(url, "keirin.netkeiba.com", agent)
    response = requests.get(url, headers={"User-Agent": agent}, timeout=20)
    response.raise_for_status()
    if len(response.content) > 3_000_000:
        raise ValueError("Source HTML too large")
    return response.text


def self_test():
    url = "https://keirin.netkeiba.com/race/result/?race_id=202609102702"
    headings = "<title>京王閣 2026年09月10日 2R 結果</title>"
    header = "<tr><th>着</th><th>枠番</th><th>車番</th><th>選手名</th><th>着差</th><th>上り</th><th>決</th></tr>"
    rows = "".join(
        f"<tr><td>{n}着</td><td>1</td><td>{n}</td><td>テスト選手{n} 福島 48歳 83期 A3</td>"
        f"<td>1/2車身</td><td>12.0</td><td>{'差' if n==1 else ''}</td></tr>"
        for n in range(1, 8)
    )
    html = "<html><head>" + headings + "</head><body><table>" + header + rows + "</table></body></html>"
    args = ("2026-09-10", "27", "京王閣", 2, "A3", 7, url)
    r = extract(html, *args)
    assert len(r["results"]) == 7 and r["results"][0]["finish"] == "1"
    assert all("resultMetricsRaw" not in x for x in r["results"])
    metrics = extract(html, *args, include_result_metrics=True)
    assert all(x["resultMetricsRaw"] == {"lastLapRaw": "12.0", "startBackRaw": None} for x in metrics["results"])
    assert [{k:v for k,v in x.items() if k != "resultMetricsRaw"} for x in metrics["results"]] == r["results"]
    missing = extract(html.replace("<td>12.0</td>", "<td></td>", 1), *args, include_result_metrics=True)
    assert missing["results"][0]["resultMetricsRaw"]["lastLapRaw"] == ""
    ambiguous = extract(html.replace("<th>着差</th>", "<th>上り</th>"), *args, include_result_metrics=True)
    assert all(x["resultMetricsRaw"]["lastLapRaw"] is None for x in ambiguous["results"])
    for altered in (
            html.replace("<th>着差</th>", '<th colspan="2">着差</th>', 1),
            html.replace("<td>12.0</td>", '<td rowspan="2">12.0</td>', 1),
            html.replace("<td>差</td></tr>", "<td>差</td><td></td></tr>", 1)):
        guarded = extract(altered, *args, include_result_metrics=True)
        assert guarded["results"][0]["resultMetricsRaw"] == {"lastLapRaw": None, "startBackRaw": None}
    print("P0_RESULT_METRIC_ALIGNMENT_OK: ambiguous header or row geometry withheld")
    print("P0_OPTIONAL_NETKEIRIN_RESULT_METRICS_OK")
    from compare_race_results import normalized_results, invited_identity
    guest = extract(html.replace("福島 48歳 83期", "外国 48歳 —", 1), *args)
    assert len(normalized_results(guest, 7)) == 7
    assert not invited_identity(guest, guest["results"][0])
    assert guest["results"][0]["period"] == ""
    mixed = html.replace("83期 A3", "83期 A1").replace(
        "テスト選手2 福島 48歳 83期 A1", "テスト選手2 福島 48歳 83期 A2")
    observed_mixed = extract(mixed, "2026-09-10", "27", "京王閣", 2,
                             "A2", 7, url)
    assert len(observed_mixed["results"]) == 7
    mixed_s = html.replace("83期 A3", "83期 S1").replace(
        "テスト選手2 福島 48歳 83期 S1", "テスト選手2 福島 48歳 83期 S2")
    assert len(extract(mixed_s, "2026-09-10", "27", "京王閣", 2, "S2", 7, url)["results"]) == 7
    assert grade_matches("A1", "A2") and grade_matches("A2", "A1")
    assert grade_matches("S1", "S2") and grade_matches("S2", "S1")
    assert grade_matches("SS", "S1") and grade_matches("S1", "SS")
    assert grade_matches("L2", "L1") and grade_matches("L1", "L2")
    assert not grade_matches("A1", "S2") and not grade_matches("A3", "S1")
    assert grade_matches("A3", "A3") and not grade_matches("A3", "A2")
    assert not grade_matches("S1", "A1") and not grade_matches("L1", "A2")
    try:
        extract(html, "2026-09-10", "27", "京王閣", 2, "S", 7, url)
    except ValueError:
        pass
    else:
        raise AssertionError("Wrong source class accepted")

    for bad in (html.replace("<td>7</td>", "<td>6</td>"),
                html.replace(" 2R", " 3R")):
        try:
            extract(bad, *args)
        except ValueError:
            pass
        else:
            raise AssertionError("Inconsistent source table accepted")
    nav_bait = html.replace(" 2R 結果", " 3R 結果").replace(
        "</body>", "<h2>京王閣 2026年09月10日 2R</h2></body>"
    )
    try:
        extract(nav_bait, *args)
    except ValueError:
        pass
    else:
        raise AssertionError("Navigation heading overrode incorrect title")
    print("SELF_TEST_OK: historical netkeirin result adapter, complete field and R guards")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--date")
    p.add_argument("--track-code")
    p.add_argument("--track")
    p.add_argument("--race", type=int)
    p.add_argument("--class-name")
    p.add_argument("--expected-cars", type=int)
    p.add_argument("--url")
    p.add_argument("--html-fixture")
    p.add_argument("--out", default="/tmp/ki-history-result-source.json")
    p.add_argument("--self-test", action="store_true")
    a = p.parse_args()
    if a.self_test:
        return self_test()
    if not all([a.date, a.track_code, a.track, a.race, a.class_name, a.expected_cars, a.url]):
        p.error("date, track-code, track, race, class-name, expected-cars, url required")
    validate_url(a.url, a.date, a.track_code, a.race)
    html = Path(a.html_fixture).read_text(encoding="utf-8") if a.html_fixture else fetch(a.url)
    result = extract(html, a.date, a.track_code, a.track, a.race, a.class_name, a.expected_cars, a.url)
    Path(a.out).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": "SOURCE_OBSERVATION_ONLY", "carCount": len(result["results"]),
                      "path": a.out}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("NO_SAVE: " + str(exc), file=sys.stderr)
        sys.exit(1)
