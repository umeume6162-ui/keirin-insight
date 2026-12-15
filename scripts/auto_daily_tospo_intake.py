#!/usr/bin/env python3
"""Daily Tokyo Sports racecards -> scoped, idempotent Google Sheets upserts.

Discover *listed* venues once, and process each venue independently (up to
12 races / 108 rider rows per write). Never mistake absent data for no races.
If one venue has a source error or conflicts with existing rows, report it
and continue with the remaining venues. No edits to verified feeds or V99.
"""
import argparse
import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from collect_tospo_entry import fetch
from discover_tospo_races import LIST_URL, VENUE_CODES, RacecardDiscoveryError, collect, list_venue_links
from upsert_daily_sheets import apply, prepare

APPROVED_EDITOR = "keirin-insight-sheets-reader@possible-helix-433523-q9.iam.gserviceaccount.com"
JST = ZoneInfo("Asia/Tokyo")
MAX_VENUES = len(VENUE_CODES)
MAX_ROWS_PER_VENUE = 12 * 9


def verify_approved_editor():
    raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
    if not raw:
        raise ValueError("No Sheets credential; no write")
    try:
        if json.loads(raw).get("client_email") != APPROVED_EDITOR:
            raise ValueError("Sheets editor identity mismatch; no write")
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid Sheets credential; no write") from exc


def check_venue_payload(day, track, data):
    entries = data.get("entries")
    if not isinstance(entries, list) or not entries or len(entries) > MAX_ROWS_PER_VENUE:
        raise ValueError("Empty or oversized venue payload")
    if data.get("results") != []:
        raise ValueError("Unexpected result payload")
    if any(x.get("date") != day or x.get("track") != track or
           str(x.get("trackCode")) != VENUE_CODES[track] for x in entries):
        raise ValueError("Incorrect date/venue on card")
    grouped = defaultdict(set)
    for row in entries:
        race = row.get("race")
        car = row.get("number")
        if type(race) is not int or not 1 <= race <= 12 or type(car) is not int:
            raise ValueError("Invalid race/car")
        if car in grouped[race]:
            raise ValueError("Duplicate car in race")
        grouped[race].add(car)
    if len(grouped) > 12 or any(cars not in (set(range(1, 8)), set(range(1, 10)))
                               for cars in grouped.values()):
        raise ValueError("Incomplete racecard; no write")
    normalized = prepare(data)
    if len(normalized["entries"]) != len(entries) or normalized["results"]:
        raise ValueError("Duplicate identity after normalization")
    return len(grouped)


def schedule_observation(validated, failures):
    """Only the already attempted, date-selected navigation, not a schedule.

    Failed pages have not necessarily proven their individual date/venue/R.
    Gaps in the observed navigation do not prove missing races or cancellations.
    """
    accepted = set(validated)
    rejected = [item["race"] for item in failures]
    if (any(type(r) is not int or not 1 <= r <= 12 for r in (*accepted, *rejected))
            or len(rejected) != len(set(rejected)) or accepted.intersection(rejected)):
        raise ValueError("Conflicting navigation observation")
    observed = accepted | set(rejected)
    return {"navigationRaceNumbers": sorted(observed) if observed else None,
            "validatedEntryRaceNumbers": sorted(accepted),
            "unvalidatedNavigationRaceNumbers": sorted(rejected),
            "numberingGapsWithinObservedMax": sorted(set(range(1,max(observed)+1))-observed) if observed else None,
            "expectedRaces": None, "cancelledRaces": None,
            "scheduleComplete": None, "formalPass": False}


def schedule_summary(details, listed):
    observations = [x["scheduleObservation"] for x in details]
    proven = [o for o in observations if o["navigationRaceNumbers"] is not None]
    return {"indexVenueCandidates": listed, "dateSelectedNavigationVenues": len(proven),
            "indexCandidatesWithoutObservedNavigation": listed-len(proven),
            "observedNavigationRaces": sum(len(o["navigationRaceNumbers"]) for o in proven),
            "validatedEntryRaces": sum(len(o["validatedEntryRaceNumbers"]) for o in proven),
            "unvalidatedNavigationRaces": sum(len(o["unvalidatedNavigationRaceNumbers"]) for o in proven),
            "expectedRaces": None, "cancelledRaces": None, "scheduleComplete": None,
            "formalPass": False}


def run(day, index_html, loader=fetch, max_venues=MAX_VENUES, write=False):
    """Process the public venue index without a *daily total* race cap.

    max_venues applies only to the index enumeration, not to race rows. Each
    venue is independently checked, compared and appended. The summary
    exposes incomplete coverage rather than claiming a complete schedule.
    """
    if not 1 <= max_venues <= MAX_VENUES:
        raise ValueError("max_venues out of range")
    datetime.strptime(day, "%Y-%m-%d")
    listing = list_venue_links(index_html)
    if not listing:
        return {"day": day, "status": "INDEX_UNAVAILABLE_OR_EMPTY",
                "listedVenues": 0, "coverageComplete": False, "venues": [],
                "scheduleObservation": schedule_summary([], 0)}
    if write:
        verify_approved_editor()
    names = list(listing)
    selected = names[:max_venues]
    details = []
    for track in selected:
        record = {"track": track, "trackCode": VENUE_CODES[track], "saved": False,
                  "scheduleObservation": schedule_observation([], [])}
        stage = "COLLECT_SOURCE"
        try:
            payload, missing = collect(day, track, VENUE_CODES[track], index_html, loader, before_start=True)
            if missing:
                record["raceFailures"] = missing
            stage = "VALIDATE_RACECARDS"
            race_count = check_venue_payload(day, track, payload)
            record["scheduleObservation"] = schedule_observation(
                {row["race"] for row in payload["entries"]}, missing)
            stage = "COMPARE_SHEET"
            dry = apply(payload, dry_run=True)
            summary = dry["summary"]["entries"]
            record.update({"races": race_count, "entries": len(payload["entries"]),
                           "new": summary["new"], "unchanged": summary["unchanged"],
                           "changed": summary["changed"], "incompleteRaces": len(missing)})
            if summary["changed"] or (dry["summary"]["results"]["new"] or
                                      dry["summary"]["results"]["changed"]):
                record["status"] = "CONFLICT_REVIEW_NO_WRITE"
            elif not write:
                record["status"] = "DRY_RUN"
            elif not summary["new"]:
                record["status"] = "UNCHANGED_NO_WRITE"
            else:
                stage = "SAVE_AND_REREAD"
                expected_new = {"entries": summary["new"], "results": 0}
                saved = apply(payload, dry_run=False, expected_new=expected_new)
                saved_entries = saved["summary"]["entries"]
                if (saved.get("verifiedNew") != expected_new or
                        saved_entries["new"] != summary["new"] or
                        saved_entries["changed"] != 0):
                    raise RuntimeError("Actual write differs from dry-run")
                record.update({"status": "SAVED_UNVERIFIED_ENTRIES", "saved": True})
        except Exception as exc:
            # Never emit credentials, raw pages, or arbitrary URL contents.
            record.update({"status": ("SHEETS_APPLY_UNCONFIRMED" if stage == "SAVE_AND_REREAD"
                                      else "SOURCE_OR_WRITE_ERROR_REVIEW"),
                           "failurePhase": stage, "errorType": type(exc).__name__})
            if isinstance(exc, RacecardDiscoveryError):
                record["reasonCode"] = exc.reason_code
                if exc.candidate_diagnostics is not None:
                    record["candidateDiagnostics"] = exc.candidate_diagnostics
                if exc.race_failures:
                    record["raceFailures"] = exc.race_failures
                    record["incompleteRaces"] = len(exc.race_failures)
                    record["scheduleObservation"] = schedule_observation([], exc.race_failures)
        details.append(record)
        if record["status"] == "SHEETS_APPLY_UNCONFIRMED":
            break
    unconfirmed = sum(x["status"] == "SHEETS_APPLY_UNCONFIRMED" for x in details)
    counts = {"races": sum(x.get("races", 0) for x in details),
              "entries": sum(x.get("entries", 0) for x in details),
              "new": sum(x.get("new", 0) for x in details if x.get("saved")),
              "incompleteRaces": sum(x.get("incompleteRaces", 0) for x in details)}
    complete = (len(details) == len(names) and
                all(x["status"] in ("DRY_RUN", "UNCHANGED_NO_WRITE",
                                   "SAVED_UNVERIFIED_ENTRIES") and
                    x.get("incompleteRaces", 0) == 0 for x in details))
    return {"day": day, "status": "VENUE_SCOPED_INTAKE",
            "listedVenues": len(names), "examinedVenues": len(details),
            "deferredVenues": len(names) - len(details),
            "writeUnconfirmedCount": unconfirmed,
            "stoppedAfterUnconfirmedWrite": bool(unconfirmed),
            "coverageComplete": complete, "counts": counts, "venues": details,
            "scheduleObservation": schedule_summary(details, len(names)),
            "formalPass": False}


def self_test():
    from unittest.mock import patch
    from types import SimpleNamespace
    mod = sys.modules[__name__]
    assert MAX_VENUES == 43 and MAX_ROWS_PER_VENUE == 108
    try:
        verify_approved_editor()
    except ValueError:
        pass
    else:
        if "GOOGLE_SERVICE_ACCOUNT_JSON" not in os.environ:
            raise AssertionError("Missing credential accepted")
    race_list = ('<a href="/list/race/a">FⅠ 静岡 1R</a>'
                 '<a href="/list/race/b">FⅡ 松山 1R</a>'
                 '<a href="/list/race/c">FⅡ 前橋 1R</a>'
                 '<a href="/list/race/d">FⅡ 奈良 1R</a>')
    def fake_collect(day, track, code, html, loader, *, before_start=False):
        assert before_start
        rows = [{"date": day, "track": track, "trackCode": code,
                 "race": race, "number": car, "name": "選手"}
                for race in range(1, 13) for car in range(1, 8)]
        return {"entries": rows, "results": []}, []
    def fake_prepare(data):
        return {"entries": {str(i): row for i, row in enumerate(data["entries"])},
                "results": {}}
    observed = []
    def fake_apply(data, dry_run=True, *, expected_new=None):
        if not dry_run:
            assert expected_new == {"entries": 84, "results": 0}
        track = data["entries"][0]["track"]
        observed.append((track, dry_run))
        changed = 1 if track == "松山" else 0
        return {"summary": {"entries":{"new":84 if dry_run else 84,
                                       "changed":changed,"unchanged":0},
                            "results":{"new":0,"changed":0}},
                "verifiedNew": expected_new}
    with (patch.object(mod, "collect", side_effect=fake_collect),
          patch.object(mod, "prepare", side_effect=fake_prepare),
          patch.object(mod, "apply", side_effect=fake_apply),
          patch.object(mod, "verify_approved_editor", return_value=None)):
        result = run("2026-11-24", race_list, max_venues=43, write=True)
    assert result["listedVenues"] == 4 and result["counts"]["races"] == 48
    by_track = {x["track"]: x for x in result["venues"]}
    assert by_track["静岡"]["saved"] and not by_track["松山"]["saved"]
    assert result["counts"]["new"] == 252 and not result["coverageComplete"]
    obs = result["scheduleObservation"]
    assert obs["dateSelectedNavigationVenues"] == 4
    assert obs["observedNavigationRaces"] == obs["validatedEntryRaces"] == 48
    assert obs["expectedRaces"] is obs["cancelledRaces"] is obs["scheduleComplete"] is None
    assert obs["formalPass"] is False
    gap = schedule_observation([1,4], [{"race":2}])
    assert gap["navigationRaceNumbers"] == [1,2,4]
    assert gap["numberingGapsWithinObservedMax"] == [3]
    assert gap["unvalidatedNavigationRaceNumbers"] == [2] and gap["cancelledRaces"] is None
    assert schedule_observation([], [])["navigationRaceNumbers"] is None
    for valid, failed in (([1],[{"race":1}]), ([],[{"race":2},{"race":2}]), ([13],[])):
        try:
            schedule_observation(valid, failed)
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid navigation observation accepted")
    assert observed.count(("静岡", True)) == 1
    assert observed.count(("静岡", False)) == 1
    assert observed.count(("松山", True)) == 1
    assert ("松山", False) not in observed
    assert run("2026-11-24", "<p>no race links</p>")["status"] == "INDEX_UNAVAILABLE_OR_EMPTY"
    with patch.object(mod, "collect", side_effect=RacecardDiscoveryError("NO_MATCHING_VENUE_DATE", "private details")):
        hold = run("2026-11-24", race_list, max_venues=1)["venues"][0]
        assert hold["failurePhase"] == "COLLECT_SOURCE"
        assert hold["reasonCode"] == "NO_MATCHING_VENUE_DATE"
        assert "private details" not in json.dumps(hold)
    diagnostic = {"candidateCount": 2, "DATE_HEADING_UNPROVEN": 1,
                  "TRACK_RACE_HEADING_UNPROVEN": 1, "matchedCount": 0}
    with patch.object(mod, "collect", side_effect=RacecardDiscoveryError(
            "NO_MATCHING_VENUE_DATE", "private details", candidate_diagnostics=diagnostic)):
        hold = run("2026-11-24", race_list, max_venues=1)["venues"][0]
        assert hold["candidateDiagnostics"] == diagnostic
        assert "private details" not in json.dumps(hold)
    failures = [{"race": 1, "reasonCode": "RACECARD_VALIDATION_ERROR",
                 "validationCode": "COMPLETE_TABLE_UNPROVEN"}]
    failure = RacecardDiscoveryError("RACECARD_VALIDATION_ERROR", "private details", race_failures=failures)
    with (patch.object(mod, "collect", side_effect=failure),
          patch.object(mod, "apply") as write_attempt):
        result = run("2026-11-24", race_list, max_venues=1)
        assert result["counts"]["incompleteRaces"] == 1
        assert result["venues"][0]["raceFailures"] == failures
        assert result["scheduleObservation"]["observedNavigationRaces"] == 1
        assert result["scheduleObservation"]["unvalidatedNavigationRaces"] == 1
        assert result["scheduleObservation"]["validatedEntryRaces"] == 0
        assert not result["venues"][0]["saved"]
        assert "private details" not in json.dumps(result)
        write_attempt.assert_not_called()
    from upsert_daily_sheets import DailyWriteUnconfirmed
    observed.clear()
    def uncertain_apply(data, dry_run=True, *, expected_new=None):
        receipt = fake_apply(data, dry_run=dry_run, expected_new=expected_new)
        if not dry_run:
            raise DailyWriteUnconfirmed("Automatic append re-read unconfirmed")
        return receipt
    with (patch.object(mod, "collect", side_effect=fake_collect),
          patch.object(mod, "prepare", side_effect=fake_prepare),
          patch.object(mod, "apply", side_effect=uncertain_apply),
          patch.object(mod, "verify_approved_editor", return_value=None)):
        reports = run_days(datetime(2026, 11, 24, tzinfo=JST).date(),
                           race_list, days=2, max_venues=43, write=True)
    assert len(reports) == 1
    stopped = reports[0]
    assert stopped["listedVenues"] == 4 and stopped["examinedVenues"] == 1
    assert stopped["deferredVenues"] == 3 and not stopped["coverageComplete"]
    assert stopped["scheduleObservation"]["dateSelectedNavigationVenues"] == 1
    assert stopped["scheduleObservation"]["indexCandidatesWithoutObservedNavigation"] == 3
    assert stopped["writeUnconfirmedCount"] == 1 and stopped["stoppedAfterUnconfirmedWrite"]
    assert stopped["counts"]["new"] == 0 and not stopped["venues"][0]["saved"]
    # Discovery returns canonical venue names in sorted order, not HTML order.
    assert list(list_venue_links(race_list)) == ["前橋", "奈良", "松山", "静岡"]
    assert stopped["venues"][0]["track"] == "前橋"
    assert observed == [("前橋", True), ("前橋", False)]
    print("P0_SCHEDULE_OBSERVATION_BOUNDARY_OK")
    print("SELF_TEST_OK: uncertain entry append stops subsequent venues and dates")
    print("SELF_TEST_OK: 48R across four venues, isolated writes, conflict skip and incomplete coverage")


def run_days(start, index, *, days, max_venues, write):
    reports = []
    for n in range(days):
        report = run((start + timedelta(days=n)).isoformat(), index,
                     max_venues=max_venues, write=write)
        reports.append(report)
        if report.get("stoppedAfterUnconfirmedWrite"):
            break
    return reports


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--apply", action="store_true")
    p.add_argument("--self-test", action="store_true")
    p.add_argument("--max-venues", type=int, default=MAX_VENUES)
    p.add_argument("--days", type=int, choices=(1, 2), default=2)
    args = p.parse_args()
    if args.self_test:
        self_test()
        return
    start = datetime.now(JST).date()
    index = fetch(LIST_URL)
    reports = run_days(start, index, days=args.days,
                       max_venues=args.max_venues, write=args.apply)
    print(json.dumps({"schema": "ki-daily-auto-intake-report-v2",
                      "formalPass": False, "results": reports,
                      "requestedDays": args.days, "examinedDays": len(reports),
                      "writeUnconfirmedCount": sum(r.get("writeUnconfirmedCount", 0) for r in reports)}, ensure_ascii=False))
    if any(r.get("stoppedAfterUnconfirmedWrite") for r in reports):
        raise RuntimeError("Entry append outcome unconfirmed; stop later writes and publication")
    if any(not r.get("coverageComplete") for r in reports):
        print("DAILY_AUTO_WARNING: incomplete venue coverage; do not infer no races",
              file=sys.stderr)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        if "--self-test" in sys.argv:
            import traceback
            traceback.print_exc()
        else:
            print("DAILY_AUTO_ABORT: " + type(exc).__name__, file=sys.stderr)
        sys.exit(1)
