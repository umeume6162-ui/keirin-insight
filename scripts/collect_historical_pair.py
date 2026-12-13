#!/usr/bin/env python3
"""Collect exactly one race from netkeirin and Chariloto, compare as a candidate.

Reuse the existing source adapters and comparator. No Google writes, formal PASS,
GitHub mutations or credential access. Default URLs follow verified patterns.
"""
import argparse
import json
import sys
from unittest.mock import patch

import requests
from datetime import date, datetime
from zoneinfo import ZoneInfo
from hashlib import sha256
from pathlib import Path

import collect_netkeirin_result as netkeirin
import collect_lotoplace_result as day_results
import collect_kdreams_result as kdreams
from compare_race_results import compare, compare_result_metrics, require_source, normalized_race, normalized_results
from result_hold_diagnostics import classify_result_hold



class SourceStageError(ValueError):
    """Sanitized source location; original exception available as __cause__."""

    def __init__(self, source_stage):
        super().__init__("Result source observation unavailable")
        self.source_stage = source_stage



def collect(day, code, track, number, class_name, cars, left_url=None, right_url=None, *, include_result_metrics=False):
    metric_options = {"include_result_metrics": True} if include_result_metrics else {}
    comparator = compare_result_metrics if include_result_metrics else compare

    def read_observation(fetch, parse, url):
        if not include_result_metrics:
            return parse(fetch(url), day, code, track, number, class_name, cars, url)
        started = datetime.now(ZoneInfo("Asia/Tokyo"))
        document = fetch(url)
        retrieved = datetime.now(ZoneInfo("Asia/Tokyo"))
        if retrieved < started or not isinstance(document, str):
            raise ValueError("Unverified source observation interval or decoded text")
        observation = parse(document, day, code, track, number, class_name, cars, url, **metric_options)
        if observation.get("sourceUrl") != url:
            raise ValueError("Observation source URL differs from requested URL")
        observation["retrievalEvidence"] = {
            "requestedUrl": url, "fetchStartedAt": started.isoformat(),
            "fetchCompletedAt": retrieved.isoformat(),
            "decodedTextSha256": sha256(document.encode("utf-8")).hexdigest(),
            "digestBasis": "FETCH_RETURNED_DECODED_TEXT_UTF8",
            "rawHtmlPersisted": False,
            "publicationTimeVerified": False,
            "status": "LOCAL_OBSERVATION_ONLY",
        }
        return observation
    date.fromisoformat(day)
    if not day.startswith("20") or not code.isdigit() or not 1 <= int(code) <= 99:
        raise ValueError("Invalid date or track code")
    if not 1 <= number <= 12 or cars not in (7, 9) or not track.strip():
        raise ValueError("Invalid race identity or expected car count")
    code = code.zfill(2)
    left_url = left_url or (
        "https://keirin.netkeiba.com/race/result/?race_id="
        + day.replace("-", "") + code + str(number).zfill(2)
    )
    explicit_right_url = right_url is not None
    right_url = right_url or (
        f"https://www.chariloto.com/keirin/results/{int(code)}/{day}"
    )
    netkeirin.validate_url(left_url, day, code, number)
    day_results.validate_url(right_url, day, code)
    try:
        left = read_observation(netkeirin.fetch, netkeirin.extract, left_url)
    except (ValueError, requests.exceptions.RequestException) as exc:
        if explicit_right_url or left_url != (
                "https://keirin.netkeiba.com/race/result/?race_id="
                + day.replace("-", "") + code + str(number).zfill(2)):
            # An explicitly selected source pair must never be silently replaced.
            raise SourceStageError("PRIMARY_NETKEIRIN") from exc
        # V99 collected Chariloto HTML directly. If netkeirin cannot supply a
        # full result, try the two OTHER permitted public publications, each
        # with its own robots gate and a complete 7/9-car source parser.
        alt_url = f"https://www.lotoplace.jp/keirin/results/{int(code)}/{day}/"
        try:
            day_results.validate_url(alt_url, day, code)
            first = read_observation(day_results.fetch, day_results.parse_result, right_url)
            second = read_observation(day_results.fetch, day_results.parse_result, alt_url)
        except (ValueError, requests.exceptions.RequestException) as alt_exc:
            raise SourceStageError("ALTERNATE_PAIR_UNAVAILABLE") from alt_exc
        # Keep content disagreement distinct from a source outage.
        alt_comparison = comparator({"observations": [first, second]})
        assert alt_comparison["formalPass"] is False
        return {"observations": [first, second],
                "comparison": alt_comparison,
                "sourcePairMode": "CHARILOTO_LOTOPLACE_FALLBACK"}
    try:
        right = read_observation(day_results.fetch, day_results.parse_result, right_url)
    except (ValueError, requests.exceptions.RequestException) as exc:
        if explicit_right_url:
            # Never silently replace a user-verified right source URL.
            raise SourceStageError("SECONDARY_EXPLICIT") from exc
        alternate = f"https://www.lotoplace.jp/keirin/results/{int(code)}/{day}/"
        try:
            day_results.validate_url(alternate, day, code)
            right = read_observation(day_results.fetch, day_results.parse_result, alternate)
        except (ValueError, requests.exceptions.RequestException) as fallback_exc:
            raise SourceStageError("SECONDARY_BOTH_UNAVAILABLE") from fallback_exc
    comparison = comparator({"observations": [left, right]})
    assert comparison["formalPass"] is False
    return {"observations": [left, right], "comparison": comparison}



def collect_auto(day, code, track, number, class_name, cars, sources=None, source_urls=None, allow_single=False):
    """Collect validated publications; historical default still requires two.

    Daily callers may explicitly allow one source, but must independently
    match all cars to a complete stored pre-race entry before saving.
    """
    date.fromisoformat(day)
    if (not day.startswith("20") or not code.isdigit()
            or not 1 <= int(code) <= 99 or not track.strip()
            or not 1 <= number <= 12 or cars not in (7, 9)):
        raise ValueError("Invalid race identity or expected car count")
    code = code.zfill(2)
    if sources is None:
        net_url = ("https://keirin.netkeiba.com/race/result/?race_id="
                   + day.replace("-", "") + code + str(number).zfill(2))
        char_url = f"https://www.chariloto.com/keirin/results/{int(code)}/{day}"
        loto_url = f"https://www.lotoplace.jp/keirin/results/{int(code)}/{day}/"

        def read_net():
            netkeirin.validate_url(net_url, day, code, number)
            return netkeirin.extract(netkeirin.fetch(net_url), day, code, track,
                                    number, class_name, cars, net_url)

        def read_day(url):
            day_results.validate_url(url, day, code)
            return day_results.parse_result(day_results.fetch(url), day, code,
                                            track, number, class_name, cars, url)

        # K-Dreams page format has been verified for Tamano first-day races.
        # Other venue/day links are not guessed.
        sources = [("netkeirin", read_net),
                   ("chariloto", lambda: read_day(char_url)),
                   ("lotoplace", lambda: read_day(loto_url))]
        if track == "玉野" and code == "61":
            kd_url = kdreams.result_url(day, code, track, number)
            def read_kdreams():
                return kdreams.extract(kdreams.fetch(kd_url), day, code, track,
                                      number, class_name, cars, kd_url)
            sources.insert(0, ("kdreams", read_kdreams))
    # Discovery is unrestricted, but extraction is limited to evidence-backed
    # public URLs and implemented, strict source-specific parsers. Unknown sites
    # are candidates for research, not guessed HTML extraction or a PASS.
    if source_urls is not None:
        from urllib.parse import urlsplit
        if (sources is not None and not isinstance(sources, list)
                or not isinstance(source_urls, list)
                or not 1 <= len(source_urls) <= 10
                or len(source_urls) != len(set(source_urls))):
            raise ValueError("Invalid observed source URL list")
        if sources is None:
            sources = []
        for index, url in enumerate(source_urls):
            if not isinstance(url, str) or len(url) > 2048:
                raise ValueError("Invalid observed source URL")
            host = urlsplit(url).hostname
            if host == "keirin.kdreams.jp":
                kdreams.validate_url(url, day, code, track, number)
                def read_observed_kdreams(link=url):
                    return kdreams.extract(kdreams.fetch(link), day, code,
                                           track, number, class_name, cars, link)
                sources.insert(index, (f"observed_kdreams_{index}", read_observed_kdreams))
            else:
                raise ValueError("Observed source lacks a verified result adapter")
    if not sources or len(sources) > 22:
        raise ValueError("Invalid bounded result source pool")
    collected = []
    matched = None
    attempts = []
    for source_name, read_source in sources:
        if (not callable(read_source) or not isinstance(source_name, str)
                or not source_name.isascii() or len(source_name) > 48
                or not all(ch.isalnum() or ch in "_-" for ch in source_name)):
            raise ValueError("Invalid result source adapter")
        try:
            observation = read_source()
        except (ValueError, requests.exceptions.RequestException) as exc:
            reason = classify_result_hold(exc, "COLLECT_COMPARE")
            if reason == "SOURCE_OTHER_ERROR" and isinstance(exc, ValueError):
                reason = "SOURCE_VALIDATION_REJECTED"
            attempts.append({"source": source_name, "status": "FAILED",
                             "reasonCode": reason})
            continue
        try:
            require_source(observation)
            meta = normalized_race(observation)
            if (meta["date"] != day or meta["trackCode"] != code or
                    meta["track"] != track or meta["race"] != number or
                    meta["expectedCars"] != cars):
                raise ValueError("Observed race identity mismatch")
            normalized_results(observation, cars)
            if not isinstance(observation.get("sourceId"), str) or not observation["sourceId"].strip():
                raise ValueError("Missing source identifier")
        except (ValueError, TypeError, AttributeError):
            attempts.append({"source": source_name, "status": "FAILED",
                             "reasonCode": "SOURCE_VALIDATION_REJECTED"})
            continue
        # Record only bounded stage codes, never private HTML/URLs or raw errors.
        attempts.append({"source": source_name, "status": "OBSERVED"})
        # In single-source intake mode, never conceal an observed conflict.
        if allow_single and collected:
            for earlier in collected:
                try:
                    check = compare({"observations": [earlier, observation]})
                except ValueError as exc:
                    raise ValueError("Result publication comparison failed") from exc
                if check["disagreements"]:
                    raise ValueError("Result publications disagree; hold for review")
        # Recompute every pair, including when earlier publications disagreed.
        for earlier in collected:
            candidate = {"observations": [earlier, observation]}
            try:
                comparison = compare(candidate)
            except ValueError:
                continue
            if (comparison["status"] == "SOURCE_CONTENT_MATCH_INDEPENDENCE_PENDING"
                    and comparison["formalPass"] is False
                    and not comparison["disagreements"]):
                matched = {**candidate, "comparison": comparison,
                           "sourcePairMode": "SOURCE_POOL_MATCH",
                           "sourceAttempts": attempts}
                break
        if matched:
            break
        collected.append(observation)
    if matched:
        return matched
    if allow_single and len(collected) == 1:
        return {"observations": collected, "sourcePairMode": "SINGLE_SOURCE_ENTRY_MATCH",
                "sourceAttempts": attempts}
    if len(collected) < 2:
        exc = SourceStageError("SOURCE_POOL_UNAVAILABLE")
    else:
        exc = ValueError("Two result publications do not agree")
    exc.source_attempts = attempts
    raise exc


def self_test_auto():
    race = dict(date="2026-09-10", trackCode="27", track="京王閣",
                race=2, className="A3", expectedCars=7)
    rows = [dict(number=n, name=f"選手 {n}", prefecture="東京", period="90",
                 finish=str(n), method="差" if n == 1 else "", exception="")
            for n in range(1, 8)]
    def make(host, sid, altered=False):
        rr = [dict(x) for x in rows]
        if altered:
            rr[0]["finish"] = "2"
        return dict(sourceUrl=f"https://{host}/race/result/20260910/2",
                    sourceId=sid, race=dict(race), results=rr)
    net = make("source-a.example", "net")
    official = make("venue.example", "official")
    journalist = make("press.example", "press")
    calls = []
    def read(label, obj):
        def run():
            calls.append(label)
            if obj is None:
                raise ValueError("source unavailable")
            return obj
        return run
    default = [("first", read("first", None)),
               ("venue", read("venue", official)),
               ("press", read("press", journalist))]
    report = collect_auto("2026-09-10", "27", "京王閣", 2, "A3", 7,
                          sources=default)
    assert report["sourcePairMode"] == "SOURCE_POOL_MATCH"
    assert report["comparison"]["formalPass"] is False
    assert calls == ["first", "venue", "press"]
    assert report["sourceAttempts"] == [
        {"source": "first", "status": "FAILED", "reasonCode": "SOURCE_VALIDATION_REJECTED"},
        {"source": "venue", "status": "OBSERVED"},
        {"source": "press", "status": "OBSERVED"}]
    changed = make("source-a.example", "net", altered=True)
    calls.clear()
    report2 = collect_auto("2026-09-10", "27", "京王閣", 2, "A3", 7,
                           sources=[("a", read("a", changed)),
                                    ("b", read("b", official)),
                                    ("c", read("c", journalist))])
    assert report2["comparison"]["status"] == "SOURCE_CONTENT_MATCH_INDEPENDENCE_PENDING"
    assert calls == ["a", "b", "c"]
    try:
        collect_auto("2026-09-10", "27", "京王閣", 2, "A3", 7,
                     sources=[("only", read("only", net)),
                              ("missing", read("missing", None))])
    except SourceStageError as e:
        assert e.source_stage == "SOURCE_POOL_UNAVAILABLE"
        assert e.source_attempts[0]["status"] == "OBSERVED"
        assert e.source_attempts[1]["reasonCode"] == "SOURCE_VALIDATION_REJECTED"
    else:
        raise AssertionError("Single source was accepted")
    one = collect_auto("2026-09-10", "27", "京王閣", 2, "A3", 7,
                       sources=[("only", read("only", net)),
                                ("missing", read("missing", None))],
                       allow_single=True)
    assert len(one["observations"]) == 1 and "comparison" not in one
    assert one["sourcePairMode"] == "SINGLE_SOURCE_ENTRY_MATCH"
    wrong = make("wrong.example", "bad")
    wrong["race"] = {**wrong["race"], "race": 3}
    try:
        collect_auto("2026-09-10", "27", "京王閣", 2, "A3", 7,
                     sources=[("bad", read("bad", wrong))], allow_single=True)
    except SourceStageError:
        pass
    else:
        raise AssertionError("Wrong race accepted")
    try:
        collect_auto("2026-09-10", "27", "京王閣", 2, "A3", 7,
                     sources=[("a", read("a", changed)),
                              ("b", read("b", official))], allow_single=True)
    except ValueError:
        pass
    else:
        raise AssertionError("Conflicting publications accepted")
    # A third agreeing publication must not conceal an earlier conflict.
    calls.clear()
    try:
        collect_auto("2026-09-10", "27", "京王閣", 2, "A3", 7,
                     sources=[("a", read("a", changed)),
                              ("b", read("b", official)),
                              ("c", read("c", journalist))], allow_single=True)
    except ValueError:
        assert calls == ["a", "b"]
    else:
        raise AssertionError("Earlier conflict concealed by third source")
    # An explicitly discovered venue URL is validated, not guessed.
    observed = "https://keirin.kdreams.jp/kurume/racedetail/8320261001010002/?pageType=showResult"
    def fake_observed(url):
        assert url == observed
        return journalist
    with (patch.object(kdreams, "fetch", return_value="<html>") as fetched,
          patch.object(kdreams, "extract", return_value=journalist)):
        item = collect_auto("2026-09-10", "27", "京王閣", 2, "A3", 7,
                            sources=[("independent", read("independent", official))],
                            source_urls=["https://keirin.kdreams.jp/keio/racedetail/2720260910010002/?pageType=showResult"])
        assert item["comparison"]["formalPass"] is False
        assert fetched.call_count == 1
    try:
        collect_auto("2026-09-10", "27", "京王閣", 2, "A3", 7,
                     sources=[("independent", read("independent", official))],
                     source_urls=["https://unverified.example/r"])
    except ValueError:
        pass
    else:
        raise AssertionError("Unverified source adapter was accepted")
    print("SELF_TEST_OK: publisher-neutral bounded result pool and full-field matching")


def test_metric_candidate_connection():
    day, code, track, number, cls, cars = "2026-09-10", "27", "京王閣", 2, "A3", 7
    race = dict(date=day, trackCode=code, track=track, race=number, className=cls, expectedCars=cars)
    def observation(_html, _day, _code, _track, _number, _cls, _cars, url, **options):
        rows = [dict(number=i, name=f"選手{i}", prefecture="東京", period="90",
                     finish=str(i), method="", exception="") for i in range(1, cars + 1)]
        if options.get("include_result_metrics"):
            for row in rows:
                row["resultMetricsRaw"] = {"lastLapRaw": "12.0", "startBackRaw": ""}
        return dict(sourceUrl=url, sourceId=url, race=race, results=rows)
    with (patch.object(netkeirin, "fetch", return_value="html") as left_fetch,
          patch.object(day_results, "fetch", return_value="html") as right_fetch,
          patch.object(netkeirin, "extract", side_effect=observation) as left,
          patch.object(day_results, "parse_result", side_effect=observation) as right):
        old = collect(day, code, track, number, cls, cars)
        assert not left.call_args.kwargs and not right.call_args.kwargs
        assert "resultMetricsEvidence" not in old["comparison"]
        result = collect(day, code, track, number, cls, cars, include_result_metrics=True)
        evidence = result["comparison"]["resultMetricsEvidence"]
        assert evidence["counts"]["lastLapRaw"]["exact"] == cars
        assert not evidence["saveAuthorized"] and not result["comparison"]["formalPass"]
        assert left.call_args.kwargs == right.call_args.kwargs == {"include_result_metrics": True}
        assert left_fetch.call_count == right_fetch.call_count == 2
        assert all("retrievalEvidence" not in item for item in old["observations"])
        for item in result["observations"]:
            proof = item["retrievalEvidence"]
            assert proof["requestedUrl"] == item["sourceUrl"]
            started = datetime.fromisoformat(proof["fetchStartedAt"])
            completed = datetime.fromisoformat(proof["fetchCompletedAt"])
            assert started.utcoffset().total_seconds() == 32400
            assert completed.utcoffset().total_seconds() == 32400 and started <= completed
            assert proof["decodedTextSha256"] == sha256(b"html").hexdigest()
            assert proof["digestBasis"] == "FETCH_RETURNED_DECODED_TEXT_UTF8"
            assert not proof["rawHtmlPersisted"] and not proof["publicationTimeVerified"]
        assert json.loads(json.dumps(result, ensure_ascii=False)) == result
    print("P0_RESULT_METRIC_SOURCE_OBSERVATION_OK")
    print("P0_RESULT_METRIC_CANDIDATE_CONNECTION_OK")


def self_test():
    day, code, track, number, cls, cars = "2026-09-10", "27", "京王閣", 2, "A3", 7
    left_obs = {"sourceUrl": "https://keirin.netkeiba.com/race/result/?race_id=202609102702",
                "sourceId": "netkeirin-result"}
    def read_right(_html, _day, _code, _track, _number, _cls, _cars, url):
        if "chariloto.com" in url:
            raise ValueError("Exactly one complete target-race result table required")
        return {"sourceUrl": url, "sourceId": "lotoplace-day-results"}
    comparison = {"formalPass": False, "raceKey": "2026-09-10|27|2"}
    with (patch.object(netkeirin, "fetch", return_value="html"),
          patch.object(netkeirin, "extract", return_value=left_obs),
          patch.object(day_results, "fetch", return_value="html") as fetched,
          patch.object(day_results, "parse_result", side_effect=read_right),
          patch(__name__ + ".compare", return_value=comparison)):
        result = collect(day, code, track, number, cls, cars)
        assert result["comparison"]["formalPass"] is False
        assert result["observations"][1]["sourceUrl"].startswith("https://www.lotoplace.jp/")
        assert fetched.call_count == 2
    custom = f"https://www.chariloto.com/keirin/results/27/{day}"
    with (patch.object(netkeirin, "fetch", return_value="html"),
          patch.object(netkeirin, "extract", return_value=left_obs),
          patch.object(day_results, "fetch", return_value="html") as fetched,
          patch.object(day_results, "parse_result", side_effect=read_right)):
        try:
            collect(day, code, track, number, cls, cars, right_url=custom)
        except SourceStageError as exc:
            assert exc.source_stage == "SECONDARY_EXPLICIT"
            assert isinstance(exc.__cause__, ValueError)
        else:
            raise AssertionError("Explicit right URL was silently changed")
        assert fetched.call_count == 1
    with (patch.object(netkeirin, "fetch", side_effect=ValueError("Robots rules prohibit this page")),
          patch.object(day_results, "fetch", return_value="html") as fetched,
          patch.object(day_results, "parse_result", side_effect=read_right) as parsed):
        try:
            collect(day, code, track, number, cls, cars)
        except SourceStageError as exc:
            assert exc.source_stage == "ALTERNATE_PAIR_UNAVAILABLE"
        else:
            raise AssertionError("Incomplete alternate pair was accepted")
        assert fetched.call_count == 1 and parsed.call_count == 1
    alt_obs = {"sourceUrl": f"https://www.lotoplace.jp/keirin/results/27/{day}/",
               "sourceId": "lotoplace-day-results"}
    char_obs = {"sourceUrl": f"https://www.chariloto.com/keirin/results/27/{day}",
                "sourceId": "chariloto-day-results"}
    with (patch.object(netkeirin, "fetch", side_effect=ValueError("Robots rules prohibit this page")),
          patch.object(day_results, "fetch", return_value="html") as fetched,
          patch.object(day_results, "parse_result", side_effect=[char_obs, alt_obs]),
          patch(__name__ + ".compare", return_value=comparison)):
        fallback = collect(day, code, track, number, cls, cars)
        assert fallback["sourcePairMode"] == "CHARILOTO_LOTOPLACE_FALLBACK"
        assert fallback["comparison"]["formalPass"] is False
        assert fetched.call_count == 2
    with (patch.object(netkeirin, "fetch", side_effect=ValueError("Robots rules prohibit this page")),
          patch.object(day_results, "fetch") as second):
        try:
            collect(day, code, track, number, cls, cars,
                    right_url=f"https://www.chariloto.com/keirin/results/27/{day}")
        except SourceStageError as exc:
            assert exc.source_stage == "PRIMARY_NETKEIRIN"
        else:
            raise AssertionError("Explicit source pair was silently replaced")
        second.assert_not_called()
    with (patch.object(netkeirin, "fetch", return_value="html"),
          patch.object(netkeirin, "extract", return_value=left_obs),
          patch.object(day_results, "fetch", side_effect=ValueError("No results"))):
        try:
            collect(day, code, track, number, cls, cars)
        except SourceStageError as exc:
            assert exc.source_stage == "SECONDARY_BOTH_UNAVAILABLE"
        else:
            raise AssertionError("Fallback failures were not classified")
    self_test_auto()
    print("SELF_TEST_OK: bounded second-source fallback, explicit URL unchanged, no formal PASS")



def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--date", required=False)
    parser.add_argument("--track-code", required=False)
    parser.add_argument("--track", required=False)
    parser.add_argument("--race", required=False, type=int)
    parser.add_argument("--class-name", required=False)
    parser.add_argument("--expected-cars", required=False, type=int)
    parser.add_argument("--left-url", help="Optional verified netkeirin result URL")
    parser.add_argument("--right-url", help="Optional verified Chariloto/LotoPlace date URL")
    parser.add_argument("--out", required=False, help="One atomic candidate JSON artifact")
    parser.add_argument("--include-result-metrics", action="store_true", help="Optional raw metric candidate evidence only")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        test_metric_candidate_connection()
        return
    if not all((args.date, args.track_code, args.track, args.race, args.class_name, args.expected_cars, args.out)):
        parser.error("race metadata and --out are required except with --self-test")
    result = collect(args.date, args.track_code, args.track, args.race,
                     args.class_name, args.expected_cars, args.left_url,
                     args.right_url, include_result_metrics=args.include_result_metrics)
    output = Path(args.out)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + ".partial")
    temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")
    temporary.replace(output)
    print(json.dumps({
        "status": result["comparison"]["status"],
        "raceKey": result["comparison"]["raceKey"],
        "cars": result["comparison"]["carCount"],
        "disagreements": len(result["comparison"]["disagreements"]),
        "formalPass": False,
        "output": str(output)
    }, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("NO_SAVE: " + str(exc), file=sys.stderr)
        sys.exit(1)
