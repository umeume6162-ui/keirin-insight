#!/usr/bin/env python3
"""Read-only K-Dreams result observation using evidence-backed race URLs.

Never grants PASS or writes to Sheets. Requires a separately identified RESULT
table, a complete racecard identity table, exact race/date and 7/9 car coverage.
"""
import re
import unicodedata
from datetime import date
from urllib.parse import parse_qs, urlsplit

import requests
from bs4 import BeautifulSoup

from collect_lotoplace_result import EXCEPTION_LABELS, grade_matches
from compare_race_results import normalized_name, normalized_prefecture, normalized_results
from result_robots import require_robots_access

PREFECTURES = (
    "北海道", "青森", "岩手", "宮城", "秋田", "山形", "福島",
    "茨城", "栃木", "群馬", "埼玉", "千葉", "東京", "神奈川",
    "新潟", "富山", "石川", "福井", "山梨", "長野", "岐阜",
    "静岡", "愛知", "三重", "滋賀", "京都", "大阪", "兵庫",
    "奈良", "和歌山", "鳥取", "島根", "岡山", "広島", "山口",
    "徳島", "香川", "愛媛", "高知", "福岡", "佐賀", "長崎",
    "熊本", "大分", "宮崎", "鹿児島", "沖縄",
)

def normalized(value):
    return unicodedata.normalize("NFKC", str(value or "")).strip()

def compact(value):
    return re.sub(r"\s+", "", normalized(value))


RACE_CLASS_LABELS = {
    "A1A2": "A級", "A1": "A級", "A2": "A級", "A3": "チャレンジ",
    "S": "S級", "S1": "S級", "S2": "S級", "SS": "S級",
    "L1": "ガールズ", "L2": "ガールズ",
}
PUBLIC_GRADE_ALIASES = {"A1/A2": "A1A2", "S級": "S", "ガールズ": "L1"}


def canonical_trial_grade(value):
    grade = compact(value)
    return PUBLIC_GRADE_ALIASES.get(grade, grade)


def result_url(day, code, track, race):
    # Only the observed Tamano first-day format is proved; do not invent other
    # venue/day links or infer a new meeting start date from race date.
    if code != "61" or track != "玉野":
        raise ValueError("K-Dreams URL format not yet verified for this venue")
    date.fromisoformat(day)
    if not 1 <= int(race) <= 12:
        raise ValueError("Invalid race number")
    return (f"https://keirin.kdreams.jp/tamano/racedetail/"
            f"61{day.replace('-', '')}0100{int(race):02d}/?pageType=showResult")

def validate_url(url, day, code, track, race):
    """Accept an *observed* K-Dreams race URL for any venue.

    The meeting-start date in the URL may differ from the actual race date;
    do not manufacture it. The extracted HTML title and complete rider
    identities are checked separately by extract().
    """
    parsed = urlsplit(url)
    code = str(code).zfill(2)
    match = re.fullmatch(
        r"/[a-z][a-z0-9-]*/racedetail/(" + re.escape(code)
        + r"\d{12}(\d{2}))/", parsed.path
    )
    if (parsed.scheme != "https" or parsed.netloc != "keirin.kdreams.jp"
            or parsed.username or parsed.password or parsed.fragment
            or parse_qs(parsed.query, keep_blank_values=True) not in (
                {"pageType": ["showResult"]},
                {"pageType": ["result"]},
                {"pageType": ["KS_RACE_CARD_PAGE_TYPE_SHOW_RESULT"]})
            or match is None or int(match.group(2)) != int(race)):
        raise ValueError("Unverified K-Dreams source URL")
    date.fromisoformat(day)

def parse_identity(text):
    # The HTML presents "渡口 まりあ 山　口/32/114".
    parts = compact(text).split("/")
    if len(parts) == 3 and parts[0].endswith("外国") and len(parts[0]) > 2:
        if not re.fullmatch(r"\d{1,3}|[-—－]?", parts[1]) or not re.fullmatch(r"\d{1,3}|[-—－]?", parts[2]):
            raise ValueError("Unexpected foreign rider identity format")
        return parts[0][:-2], "外国", parts[2] if parts[2].isdigit() else ""
    if len(parts) != 3 or not parts[1].isdigit() or not parts[2].isdigit():
        raise ValueError("Missing rider age/period in racecard")
    pre = parts[0]
    matches = [pref for pref in PREFECTURES if pre.endswith(pref)
               and len(pre) > len(pref)]
    if len(matches) != 1:
        raise ValueError("Unidentified rider prefecture")
    pref = matches[0]
    return pre[:-len(pref)], pref, parts[2]

def table_headers(table):
    first = table.find("tr")
    if first is None:
        return []
    return [compact(c.get_text(" ", strip=True))
            for c in first.find_all("th", recursive=False)]

def exact_table(soup, needed):
    found = []
    for table in soup.select("table"):
        heads = table_headers(table)
        if len(heads) < len(needed) or any(heads.count(v) != 1 for v in needed):
            continue
        found.append((table, {v: heads.index(v) for v in needed}))
    if len(found) != 1:
        raise ValueError("Exactly one complete target-race result table required")
    return found[0]

def race_title(soup, day, track, race):
    title = compact(soup.title.get_text(" ", strip=True) if soup.title else "")
    # Check the exact calendar date, accepting published 05日 and 5日
    # formats. The requested date is never inferred from the URL.
    date_tokens = re.findall(r"(?<!\d)(\d{4})年(\d{1,2})月(\d{1,2})日", title)
    expected_date = (int(day[:4]), int(day[5:7]), int(day[8:]))
    race_token = rf"(?<!\d){int(race)}R(?=\D|$|\d{{4}}年)"
    if (track + "競輪" not in title or len(date_tokens) != 1
            or tuple(map(int, date_tokens[0])) != expected_date
            or not re.search(race_token, title)):
        raise ValueError("Race date/venue not found in title")
    return title


def extract_roster(soup, class_name, cars):
    if cars not in (7, 9):
        raise ValueError("Unsupported field size")
    entry, _ = exact_table(soup, ("車番", "選手名府県/年齢/期別", "級班", "直近4ヶ月の成績"))
    expected = {}
    for tr in entry.find_all("tr")[1:]:
        cells = tr.find_all("td", recursive=False)
        # The public table omits an empty prediction cell for some riders.
        # Anchor to the source-labelled identity cell, not a fragile td index.
        identities = [i for i, cell in enumerate(cells)
                      if re.fullmatch(r"(?:.+/\d{1,3}/\d{2,3}|.+外国/(?:\d{1,3}|[-—－]?)/(?:\d{1,3}|[-—－]?))",
                                      compact(cell.get_text(" ", strip=True)).removesuffix("(欠車)"))]
        if not identities:
            continue  # heading/guide/footer row, not a rider
        if len(identities) != 1 or identities[0] == 0 or identities[0] + 1 >= len(cells):
            raise ValueError("Ambiguous rider identity in racecard")
        i = identities[0]
        car = compact(cells[i - 1].get_text(" ", strip=True))
        if not car.isdigit() or not 1 <= int(car) <= cars:
            raise ValueError("Invalid car number adjacent to rider identity")
        num = int(car)
        if num in expected:
            raise ValueError("Duplicate car in racecard")
        identity = compact(cells[i].get_text(" ", strip=True))
        marked_absent = identity.endswith("(欠車)")
        name, pref, period = parse_identity(identity.removesuffix("(欠車)"))
        grade = compact(cells[i + 1].get_text(" ", strip=True))
        if not grade_matches(grade, class_name) and not (pref == "外国" and grade in ("", "-", "—", "外国")):
            raise ValueError("Rider class conflicts with requested race class")
        expected[num] = (normalized_name(name), normalized_prefecture(pref), period, marked_absent, grade)
    if sorted(expected) != list(range(1, cars + 1)):
        raise ValueError("Incomplete racecard rider identity in source")
    return expected


def extract(html, day, code, track, race, class_name, cars, url):
    validate_url(url, day, code, track, race)
    soup = BeautifulSoup(html, "html.parser")
    race_title(soup, day, track, race)
    expected = extract_roster(soup, class_name, cars)

    table, idx = exact_table(soup, ("着順", "車番", "選手名", "決まり手"))
    results = []
    for tr in table.find_all("tr")[1:]:
        cells = tr.find_all("td", recursive=False)
        if len(cells) <= max(idx.values()):
            continue
        car_raw = compact(cells[idx["車番"]].get_text(" ", strip=True))
        if not car_raw.isdigit() or not 1 <= int(car_raw) <= cars:
            continue
        num = int(car_raw)
        finish = compact(cells[idx["着順"]].get_text(" ", strip=True))
        state = ""
        if finish.isdigit() and 1 <= int(finish) <= cars:
            finish = str(int(finish))
        elif finish in EXCEPTION_LABELS:
            state = finish = EXCEPTION_LABELS[finish]
        else:
            raise ValueError("Invalid finish/exception in target race")
        raw_name = cells[idx["選手名"]].get_text(" ", strip=True)
        name, pref, period, marked_absent, _grade = expected[num]
        if normalized_name(raw_name) != name:
            raise ValueError("Rider identity does not match pre-race source")
        if marked_absent and state != "欠車":
            raise ValueError("Racecard absence conflicts with the published result")
        result = dict(number=num, name=name, prefecture=pref,
                      period=period, finish=finish,
                      method=compact(cells[idx["決まり手"]].get_text(" ", strip=True)),
                      exception=state)
        if pref == "外国":
            result["invitedEvidence"] = dict(
                kind="foreign_invited", number=num, entryName=name,
                raceKey=f"{day}|{str(code).zfill(2)}|{int(race)}",
                entryUrl=url, statusSourceUrl=url,
                evidenceRef=f"K-Dreams racecard car {num}: 府県=外国",
                rawPrefecture=pref, rawPeriod=period)
        results.append(result)
    if (len(results) != cars or
            sorted(x["number"] for x in results) != list(range(1, cars + 1))):
        raise ValueError("Exactly one complete target-race result table required")
    return {"sourceUrl": url, "sourceId": "kdreams-race-result",
            "race": {"date": day, "trackCode": str(code).zfill(2),
                     "track": track, "race": int(race), "className": class_name,
                     "expectedCars": cars}, "results": sorted(results, key=lambda r: r["number"]),
            "provenance": "K-Dreams HTML, independent upstream not yet proven"}

def require_direct_methods(results):
    """Require a supported result method and a decision for every winner."""
    winners = [row for row in results.values() if row["finish"] == "1"]
    if (not winners or any(row["method"] not in {"差", "捲", "逃"} for row in winners)
            or any(row["method"] not in {"", "差", "捲", "逃", "ク"} for row in results.values())):
        raise ValueError("Missing or unsupported published winning method")


def fetch(url):
    from time import sleep

    agent = "KEIRIN-INSIGHT-Research/1.0 (single public result read-only)"
    require_robots_access(url, "keirin.kdreams.jp", agent)
    # Only retry transient page failures, never a robots or access rejection.
    for attempt in range(3):
        try:
            with requests.get(url, headers={"User-Agent": agent}, timeout=(10, 20),
                              allow_redirects=False, stream=True) as response:
                if 300 <= response.status_code < 400:
                    raise ValueError("Unexpected source redirect")
                if (response.status_code not in (500, 502, 503, 504)
                        or attempt == 2 or response.headers.get("Retry-After")):
                    response.raise_for_status()
                    if response.status_code != 200:
                        raise ValueError("Unexpected source status")
                    data = bytearray()
                    for chunk in response.iter_content(8192):
                        data.extend(chunk)
                        if len(data) > 3_000_000:
                            raise ValueError("Source HTML too large")
                    return bytes(data).decode(response.encoding or "utf-8", errors="replace")
        except (requests.exceptions.Timeout, requests.exceptions.ChunkedEncodingError):
            if attempt == 2:
                raise
        sleep(2 ** (attempt + 1))


def validate_entry_url(entry_url, result_url):
    entry, result = urlsplit(entry_url), urlsplit(result_url)
    if not entry_url or entry != result._replace(query=""):
        raise ValueError("Racecard URL does not match the published result URL")


def compare_racecard(entry_html, result_html, day, track, race, grade, cars):
    entry = BeautifulSoup(entry_html, "html.parser")
    result = BeautifulSoup(result_html, "html.parser")
    title = race_title(entry, day, track, race)
    if title != race_title(result, day, track, race):
        raise ValueError("Racecard and result titles differ")
    class_label = re.search(rf"(?<!\d){int(race)}R([^|]+)\|", title)
    if (compact(grade) not in RACE_CLASS_LABELS or not class_label
            or not class_label[1].startswith(RACE_CLASS_LABELS[compact(grade)])):
        raise ValueError("Published race class is missing or mismatched")
    roster = extract_roster(entry, grade, cars)
    if roster != extract_roster(result, grade, cars):
        raise ValueError("Racecard and result-page roster differ")
    return roster


def evidence_row(observation, proof, result_at):
    import json

    race = observation["race"]
    key = proof["raceKey"]
    payload = lambda value: json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return [
        "DIRECT-KDREAMS-" + key.replace("-", "").replace("|", "-"),
        result_at, "Kドリームス別URLの出走表・確定結果の全車照合", key,
        race["date"], race["track"], race["trackCode"], str(race["race"]),
        proof["entryUrl"], payload(proof["entryRoster"]), observation["sourceUrl"],
        payload({key: value for key, value in proof.items() if key != "entryRoster"}),
        payload(observation), f'{proof["matchedCars"]}/{race["expectedCars"]}',
        "開催日・場・R・級班・車番・本人・着順・例外・決まり手",
        "必須項目不一致0。公開経路の受入前", "HOLD", "受入未実施",
        "V4 §2 直接取得試験", "", "後日取得の出走表は本人照合専用。発走前データに使用しない。",
    ]

def self_test():
    # Offline transport regression: no actual request or ledger write.
    from unittest.mock import MagicMock, patch

    def reply(status, body=b"fixture", headers=None):
        result = MagicMock()
        result.status_code = status
        result.headers = headers or {}
        result.encoding = "utf-8"
        result.iter_content.return_value = iter([body])
        result.__enter__.return_value = result
        if status >= 400:
            result.raise_for_status.side_effect = requests.exceptions.HTTPError(str(status))
        return result

    def trial(sequence, expected, delays, success=False, robots_block=False):
        with patch(__name__ + ".require_robots_access") as policy, \
                patch("requests.get") as get, patch("time.sleep") as sleep:
            if robots_block:
                policy.side_effect = ValueError("robots denied")
            get.side_effect = sequence
            if success:
                assert fetch("https://keirin.kdreams.jp/fixture") == "fixture"
            else:
                try:
                    fetch("https://keirin.kdreams.jp/fixture")
                except (ValueError, requests.exceptions.RequestException):
                    pass
                else:
                    raise AssertionError("Unexpected retrieval success")
            assert policy.call_count == 1
            assert get.call_count == expected
            assert [call.args[0] for call in sleep.call_args_list] == delays

    trial([reply(503), reply(200)], 2, [2], True)
    trial([requests.exceptions.Timeout(), reply(502), reply(200)], 3, [2, 4], True)
    trial([requests.exceptions.ChunkedEncodingError(), reply(200)], 2, [2], True)
    trial([reply(500), reply(504), reply(503)], 3, [2, 4])
    for status in (301, 403, 404, 429):
        trial([reply(status)], 1, [])
    trial([reply(503, headers={"Retry-After": "120"})], 1, [])
    trial([reply(200, b"x" * 3_000_001)], 1, [])
    trial([], 0, [], robots_block=True)

    assert canonical_trial_grade("Ａ１／Ａ２") == "A1A2"
    assert canonical_trial_grade("Ｓ級") == "S"
    assert canonical_trial_grade("ガールズ") == "L1"
    day, code, track, race, grade, cars = "2026-11-23", "61", "玉野", 1, "L1", 7
    url = result_url(day, code, track, race)
    assert url.endswith("6120261123010001/?pageType=showResult")
    # The published URL is evidence: never infer meeting day from race day.
    another = "https://keirin.kdreams.jp/kurume/racedetail/8320261001010003/?pageType=showResult"
    validate_url(another, "2026-10-01", "83", "久留米", 3)
    # Regression: a valid observed multi-venue result URL must survive the guard.
    assert re.fullmatch(r"/kurume/racedetail/83\d{12}(\d{2})/", urlsplit(another).path)
    legacy = another.replace("pageType=showResult",
                             "pageType=KS_RACE_CARD_PAGE_TYPE_SHOW_RESULT")
    validate_url(legacy, "2026-10-01", "83", "久留米", 3)
    observed = "https://keirin.kdreams.jp/toride/racedetail/2320261205010004/?pageType=result"
    validate_url(observed, "2026-12-05", "23", "取手", 4)
    validate_entry_url(observed.split("?")[0], observed)
    for valid, args, suffix in (
        (legacy, ("2026-10-01", "83", "久留米", 3), "&empty="),
        (legacy, ("2026-10-01", "83", "久留米", 3), "&other=1"),
        (observed, ("2026-12-05", "23", "取手", 4), "&pageType=showResult"),
    ):
        try:
            validate_url(valid + suffix, *args)
        except ValueError:
            pass
        else:
            raise AssertionError("Unknown query parameter accepted")

    for bad in (another.replace("0003/", "0004/"),
                another.replace("keirin.kdreams.jp", "evil.example"),
                another + "&other=1"):
        try:
            validate_url(bad, "2026-10-01", "83", "久留米", 3)
        except ValueError:
            pass
        else:
            raise AssertionError("Unsafe/wrong-R discovered URL accepted")

    head = "<title>玉野競輪 レース詳細 | 1R | 2026年11月23日</title>"
    ehead = "<tr>" + "".join("<th>" + x + "</th>" for x in
        ("予 想", "車 番", "選手名 府県/年齢/期別", "級 班", "直近4ヶ月の成績")) + "</tr>"
    rhead = "<tr>" + "".join("<th>" + x + "</th>" for x in
        ("着 順", "車 番", "選手名", "決ま り手")) + "</tr>"
    ers = "".join(f"<tr><td></td><td>{n}</td><td>選手 {n} 埼　玉/30/90</td><td>L1</td><td></td></tr>"
                  for n in range(1, 8))
    rrs = "".join(f"<tr><td>{n}</td><td>{n}</td><td>選手 {n}</td><td>{'差' if n==1 else ''}</td></tr>"
                  for n in range(1, 8))
    html = f"<html><head>{head}</head><body><table>{ehead}{ers}</table><table>{rhead}{rrs}</table></body></html>"
    obs = extract(html, day, code, track, race, grade, cars, url)
    assert len(obs["results"]) == 7 and obs["results"][0]["prefecture"] == "埼玉"
    assert obs["results"][0]["method"] == "差"
    absent = html.replace("選手 7 埼　玉/30/90", "選手 7 埼　玉/30/90 （欠車）")
    absent_result = absent.replace("<td>7</td><td>7</td>", "<td>欠</td><td>7</td>")
    rider = extract(absent_result, day, code, track, race, grade, cars, url)["results"][-1]
    assert rider["name"] == "選手7" and rider["period"] == "90"
    assert rider["finish"] == rider["exception"] == "欠車"
    for invalid_absence in (absent, absent_result.replace("（欠車）", "（不明）")):
        try:
            extract(invalid_absence, day, code, track, race, grade, cars, url)
        except ValueError:
            pass
        else:
            raise AssertionError("Unverified absence accepted")
    zero_padded = html.replace("2026年11月23日", "2026年11月023日")
    try:
        extract(zero_padded, day, code, track, race, grade, cars, url)
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid three-digit day accepted")
    # Historical format may zero-pad single digit month/day.
    october_url = "https://keirin.kdreams.jp/tamano/racedetail/6120261005010001/?pageType=KS_RACE_CARD_PAGE_TYPE_SHOW_RESULT"
    october_html = html.replace("2026年11月23日", "2026年10月05日")
    assert len(extract(october_html, "2026-10-05", code, track, race, grade, cars, october_url)["results"]) == 7
    compact_title = html.replace("1R | 2026年", "1R 2026年")
    assert len(extract(compact_title, day, code, track, race, grade, cars, url)["results"]) == 7
    # Synthetic fixtures exercise the explicit row-level foreign marker only.
    for original in ("外国/30/999", "外国/30/-", "外国//"):
        guest_html = html.replace("埼　玉/30/90", original, 1)
        guest = extract(guest_html, day, code, track, race, grade, cars, url)
        assert guest["results"][0]["prefecture"] == "外国"
        assert guest["results"][0]["invitedEvidence"]["raceKey"] == day+"|61|1"
        assert len(normalized_results(guest, cars)) == cars
    domestic = extract(html.replace("埼　玉/30/90", "埼　玉/30/999", 1),
                       day, code, track, race, grade, cars, url)
    assert "invitedEvidence" not in domestic["results"][0]
    for bad in (html.replace("埼　玉/30/90", "埼　玉/30/-", 1),
                html.replace("埼　玉/30/90", "外国/30/999", 1).replace("選手 1</td>", "別人</td>")):
        try:
            extract(bad, day, code, track, race, grade, cars, url)
        except ValueError:
            pass
        else:
            raise AssertionError("Unproved or mismatched rider accepted")
    for invalid in (html.replace("選手 7</td>", "別人</td>"),
                    html.replace("<td>7</td><td>7</td>", "<td>7</td><td>6</td>"),
                    html.replace("1R |", "2R |")):
        try:
            extract(invalid, day, code, track, race, grade, cars, url)
        except ValueError:
            pass
        else:
            raise AssertionError("Incomplete/wrong-race result accepted")
    direct = html.replace("1R |", "1R ガールズ予選 |")
    assert len(compare_racecard(direct, direct, day, track, race, grade, cars)) == cars
    validate_entry_url(url.split("?")[0], url)
    for bad_entry in (direct.replace("ガールズ予選", "A級予選"),
                      direct.replace("埼　玉/30/90", "埼　玉/30/91", 1),
                      direct.replace(ers, ers.rsplit("<tr>", 1)[0])):
        try:
            compare_racecard(bad_entry, direct, day, track, race, grade, cars)
        except ValueError:
            continue
        raise AssertionError("Mismatched separate racecard accepted")
    print("SELF_TEST_OK: K-Dreams full result + pre-race identity, wrong-R and duplicates")

def main():
    import argparse
    import hashlib
    import json
    from datetime import datetime, timezone

    parser = argparse.ArgumentParser(description="Read-only direct result trial; never formal PASS")
    parser.add_argument("--url", help="Observed result URL, not an inferred meeting URL")
    parser.add_argument("--entry-url", help="Observed racecard URL for separate roster verification")
    parser.add_argument("--date")
    parser.add_argument("--track-code")
    parser.add_argument("--track")
    parser.add_argument("--race", type=int)
    parser.add_argument("--grade", type=canonical_trial_grade, choices=tuple(RACE_CLASS_LABELS),
                        help="Race class code or public feed label (A1/A2, S級, ガールズ)")
    parser.add_argument("--cars", type=int, choices=(7, 9))
    args = parser.parse_args()
    if not any(vars(args).values()):
        self_test()
        return
    if not all((args.url, args.date, args.track_code, args.track, args.race, args.grade, args.cars)):
        parser.error("All trial arguments are required")
    validate_url(args.url, args.date, args.track_code, args.track, args.race)
    if args.entry_url:
        validate_entry_url(args.entry_url, args.url)
        entry_html = fetch(args.entry_url)
        entry_at = datetime.now(timezone.utc).isoformat()
    result_html = fetch(args.url)
    result_at = datetime.now(timezone.utc).isoformat()
    observation = extract(result_html, args.date, args.track_code, args.track,
                          args.race, args.grade, args.cars, args.url)
    rows = normalized_results(observation, args.cars)
    payload = {"status": "DIRECT_OBSERVATION_ONLY",
                      "formalPass": False, "saved": False,
                      "retrievedAt": result_at, "observation": observation,
                      "stages": {"officialSource": "verified", "save": "not_attempted",
                                 "reread": "not_attempted", "duplicates": "not_checked"}}
    if args.entry_url:
        roster = compare_racecard(entry_html, result_html, args.date, args.track,
                                  args.race, args.grade, args.cars)
        require_direct_methods(rows)
        payload["evidenceCandidate"] = {
            "raceKey": f"{args.date}|{args.track_code.zfill(2)}|{args.race}",
            "entryUse": "identity_only", "entryUrl": args.entry_url,
            "entryObservedAt": entry_at, "matchedCars": len(roster),
            "entryRoster": [{"number": car, "name": name, "prefecture": pref, "period": period,
                             "absent": absent, "grade": grade}
                            for car, (name, pref, period, absent, grade) in sorted(roster.items())],
            "entryHtmlTextSha256": hashlib.sha256(entry_html.encode()).hexdigest(),
            "resultHtmlTextSha256": hashlib.sha256(result_html.encode()).hexdigest(),
        }
        payload["evidenceRow"] = evidence_row(observation, payload["evidenceCandidate"], result_at)
    print(json.dumps(payload, ensure_ascii=False))


if __name__ == "__main__":
    main()
