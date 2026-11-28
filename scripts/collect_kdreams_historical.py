#!/usr/bin/env python3
"""Historical K-Dreams *read-only* result adapter.

Shared daily K-Dreams parser and URL/date validation are reused unchanged.
This read-only adapter never promotes PASS, edits Sheets or writes official feeds.
It accepts preserved HTML or one explicit robots-checked public URL.
"""
import argparse
import json
from pathlib import Path

import collect_kdreams_result as kdreams


def validate_historical_url(url, day, code, track, race):
    """Backwards-compatible name for the shared, strict URL guard."""
    return kdreams.validate_url(url, day, code, track, race)


def parse_historical_html(html, *, url, day, code, track, race, grade, cars):
    """Parse preserved HTML through the same race/identity checks as daily intake."""
    validate_historical_url(url, day, code, track, race)
    observation = kdreams.extract(
        html, day, str(code).zfill(2), track, int(race), grade, int(cars), url
    )
    if len(observation["results"]) != int(cars):
        raise ValueError("Incomplete observed K-Dreams result")
    if sorted(int(x["number"]) for x in observation["results"]) != list(
            range(1, int(cars) + 1)):
        raise ValueError("Unexpected observed car numbers")
    return {
        "schema": "ki-kdreams-historical-observation-v1",
        "verificationState": "SOURCE_OBSERVED_NOT_FORMAL_PASS",
        "observation": observation,
        "sourceProof": {
            "kind": "preserved_original_html",
            "sourceUrl": url,
            "note": "HTML input must be an actual page preserved with reliable date and origin.",
        },
    }

def self_test():
    urls = (
        "https://keirin.kdreams.jp/tamano/racedetail/6120261123010001/?pageType=showResult",
        "https://keirin.kdreams.jp/matsuyama/racedetail/7520261004020004/?pageType=KS_RACE_CARD_PAGE_TYPE_SHOW_RESULT",
    )
    validate_historical_url(urls[0], "2026-11-23", "61", "玉野", 1)
    validate_historical_url(urls[1], "2026-10-05", "75", "松山", 4)
    for bad in (
        urls[0].replace("0001/", "0002/"),
        urls[0].replace("keirin.kdreams.jp", "evil.example"),
        urls[0] + "&other=1",
        urls[1].replace("75", "76", 1),
    ):
        try:
            validate_historical_url(bad, "2026-11-23", "61", "玉野", 1)
        except ValueError:
            continue
        raise AssertionError("Invalid K-Dreams historical URL accepted")
    # Source parser integration, no network: use a small full 7-car fixture.
    head = "<title>玉野競輪 レース詳細 | 1R | 2026年11月23日</title>"
    entry_head = "<tr>" + "".join("<th>"+x+"</th>" for x in
        ("予 想","車 番","選手名 府県/年齢/期別","級 班","直近4ヶ月の成績")) + "</tr>"
    result_head = "<tr>" + "".join("<th>"+x+"</th>" for x in
        ("着 順","車 番","選手名","決ま り手")) + "</tr>"
    entries = "".join(f"<tr><td></td><td>{n}</td><td>選手 {n} 埼　玉/30/90</td><td>L1</td><td></td></tr>"
                      for n in range(1,8))
    results = "".join(f"<tr><td>{n}</td><td>{n}</td><td>選手 {n}</td><td>{'差' if n==1 else ''}</td></tr>"
                      for n in range(1,8))
    html = f"<html><head>{head}</head><body><table>{entry_head}{entries}</table><table>{result_head}{results}</table></body></html>"
    result = parse_historical_html(html, url=urls[0], day="2026-11-23",
        code="61", track="玉野", race=1, grade="L1", cars=7)
    assert len(result["observation"]["results"]) == 7
    assert result["verificationState"] == "SOURCE_OBSERVED_NOT_FORMAL_PASS"
    # Regression: K-Dreams event titles use zero-padded single-digit day.
    oct_url = "https://keirin.kdreams.jp/tamano/racedetail/6120261005010001/?pageType=showResult"
    october = html.replace("2026年11月23日", "2026年10月05日")
    observed_october = parse_historical_html(october, url=oct_url,
        day="2026-10-05",code="61",track="玉野",race=1,grade="L1",cars=7)
    assert len(observed_october["observation"]["results"]) == 7
    try:
        parse_historical_html(october,url=oct_url,day="2026-10-06",
            code="61",track="玉野",race=1,grade="L1",cars=7)
    except ValueError:
        pass
    else:
        raise AssertionError("Wrong event date was accepted")
    padded = html.replace("2026年11月23日","2026年11月023日")
    try:
        parse_historical_html(padded,url=urls[0],day="2026-11-23",
                              code="61",track="玉野",race=1,grade="L1",cars=7)
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid 3-digit day passed")
    padded_valid = html.replace("2026年11月23日","2026年11月23日")
    assert len(parse_historical_html(padded_valid,url=urls[0],day="2026-11-23",
              code="61",track="玉野",race=1,grade="L1",cars=7)["observation"]["results"]) == 7
    wrong = html.replace("2026年11月23日", "2026年11月22日")
    try:
        parse_historical_html(wrong,url=urls[0],day="2026-11-23",
                              code="61",track="玉野",race=1,grade="L1",cars=7)
    except ValueError:
        pass
    else:
        raise AssertionError("Wrong event date passed")
    print("SELF_TEST_OK: historical K-Dreams URL variants, full 7-car parser; daily unchanged")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--date")
    parser.add_argument("--track-code")
    parser.add_argument("--track")
    parser.add_argument("--race", type=int)
    parser.add_argument("--class-name")
    parser.add_argument("--cars", type=int)
    parser.add_argument("--url")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--html-file")
    group.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return
    if not all([args.date,args.track_code,args.track,args.race,args.class_name,args.cars,args.url]):
        parser.error("date, track-code, track, race, class-name, cars, URL required")
    if not args.html_file and not args.fetch:
        parser.error("specify --html-file (preserved source) or --fetch (one live public page)")
    validate_historical_url(args.url,args.date,args.track_code,args.track,args.race)
    html = Path(args.html_file).read_text(encoding="utf-8") if args.html_file else kdreams.fetch(args.url)
    result = parse_historical_html(html,url=args.url,day=args.date,code=args.track_code,
        track=args.track,race=args.race,grade=args.class_name,cars=args.cars)
    if args.fetch:
        result["sourceProof"]["kind"] = "live_html"
        result["sourceProof"]["note"] = "Read-only live HTTP observation; HTML has not been preserved."
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
