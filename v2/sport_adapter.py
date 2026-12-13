"""Read-only V2 comparison for one KEIRIN daily result.

Use supplied observations, saved entries and result rows. No network or writes.
Existing source and identity checks are reused; this is not formal PASS, a
pre-start provenance audit, or a raw post-write verification.
"""
from datetime import date, datetime, timedelta

from intake_contract import Row, plan_unit
from auto_daily_results import JST, candidate, eligible_races, due_result_races
from upsert_daily_sheets import HEADERS, normalize_record


def as_rows(rows, *, replay=False):
    result = []
    for row in rows:
        if not any(row):
            continue
        if len(row) != 15:
            raise ValueError("invalid result row width")
        values = tuple(str(x) if x is not None else "" for x in row)
        key = (values[14], values[5])
        if key[0] != "|".join((values[0], values[1], values[3])):
            raise ValueError("inconsistent stored race key")
        # Capture time is observation metadata, not a result change. Never
        # use this projection for raw post-write verification or new writes.
        result.append(Row(key, values[:13] + values[14:] if replay else values))
    return tuple(result)


def compare_candidate(key, entries, results, observation, cache, now):
    return _compare_source(key, entries, results, lambda *args: observation, cache, now)


def compare_saved_source(key, entries, results, fetch_observation, cache, now):
    """One exact saved race, using the caller's approved source adapter.

    Caller supplies complete read-only ledgers. Never writes or grants PASS.
    """
    if not results or results[0] != HEADERS["results"]:
        raise ValueError("unexpected header")
    stored = [row for row in results[1:] if len(row) == 15 and row[14] == key]
    if len(stored) not in (7, 9) or {str(row[5]) for row in stored} != {
            str(n) for n in range(1, len(stored) + 1)}:
        return {"legacy": "held_saved_roster", "v2": "NOT_RUN", "writes": 0,
                "formalPass": False}
    report = _compare_source(key, entries, results, fetch_observation, cache, now)
    return {**report, "formalPass": False}


def _compare_source(key, entries, results, fetch_observation, cache, now):
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("timezone required")
    now = now.astimezone(JST)
    day = date.fromisoformat(key.split("|")[0])
    if not now.date() - timedelta(days=7) <= day <= now.date():
        return {"legacy": "held_date", "v2": "NOT_RUN", "writes": 0}
    if entries[0] != HEADERS["entries"] or results[0] != HEADERS["results"]:
        raise ValueError("unexpected header")
    eligible = [(k, rows) for k, rows in eligible_races(entries[1:], [], day, day) if k == key]
    due, _ = due_result_races(eligible, cache, now)
    if len(due) != 1:
        return {"legacy": "held_roster_or_time", "v2": "NOT_RUN", "writes": 0}
    try:
        payload = candidate(key, due[0][1], collect_fn=fetch_observation)
    except (ValueError, KeyError, TypeError):
        return {"legacy": "held_source_or_identity", "v2": "NOT_RUN", "writes": 0}
    proposed = [normalize_record("results", r) for r in payload["results"]]
    def compare(replay=False):
        return plan_unit({"results": as_rows(results[1:], replay=replay)},
                         {"results": as_rows(proposed, replay=replay)})
    plan = compare()
    replay_plan = compare(replay=True)
    return {"legacy": "candidate_validated", "v2": plan.decision.value,
            "reason": plan.reason, "replayComparison": replay_plan.decision.value,
            "replayMetadataOnly": (plan.decision.value == "PREWRITE_REJECTED"
                                   and replay_plan.decision.value == "VERIFIED_NO_CHANGE"),
            "writes": 0}


def self_test():
    from copy import deepcopy
    from unittest.mock import patch
    from compare_race_results import compare

    day = "2026-11-23"
    key = day + "|26|1"
    now = datetime(2026, 11, 24, 10, 0, tzinfo=JST)
    records = [[day, "26", "西武園", "1", "A3", str(n), f"選手 {n}", "埼玉", "93"]
               for n in range(1, 8)]
    entries = [HEADERS["entries"], *records]
    results = [HEADERS["results"]]
    race = dict(date=day, trackCode="26", track="西武園", race=1, className="A3", expectedCars=7)
    riders = [dict(number=n, name=f"選手 {n}", prefecture="埼玉", period="93",
                   finish=str(n), method="差" if n == 1 else "", exception="") for n in range(1, 8)]
    left = dict(sourceUrl="https://keirin.netkeiba.com/race/result/?race_id=202611232601",
                sourceId="netkeirin-result", race=race, results=riders)
    right = dict(sourceUrl="https://www.chariloto.com/keirin/results/26/2026-11-23",
                 sourceId="chariloto-day-results", race=race, results=riders)
    obs = {"observations": [left, right], "comparison": compare({"observations": [left, right]})}
    cache = {"schema": "ki-daily-start-times-v1", "races": {}}
    with patch("auto_daily_results.datetime", wraps=datetime) as clock:
        clock.now.return_value = now
        assert compare_candidate(key, entries, results, obs, cache, now)["v2"] == "APPEND_CANDIDATE"
        payload = candidate(key, records, collect_fn=lambda *args: obs)
        saved = [results[0], *[normalize_record("results", row) for row in payload["results"]]]
        assert compare_candidate(key, entries, saved, obs, cache, now)["v2"] == "VERIFIED_NO_CHANGE"
        old = deepcopy(saved)
        old[1][13] = "2026-11-24 09:00 JST"
        replay = compare_candidate(key, entries, old, obs, cache, now)
        assert replay["v2"] == "PREWRITE_REJECTED" and replay["replayMetadataOnly"] is True
        old[1][9] = "2"
        changed = compare_candidate(key, entries, old, obs, cache, now)
        assert changed["replayComparison"] == "PREWRITE_REJECTED" and not changed["replayMetadataOnly"]
        assert compare_candidate(key, entries, saved[:2], obs, cache, now)["reason"] == "partial_unit"
        broken = deepcopy(entries)
        broken[3][6] = "別人"
        assert compare_candidate(key, broken, results, obs, cache, now)["legacy"] == "held_source_or_identity"
        assert compare_candidate(key, entries[:-1], results, obs, cache, now)["legacy"] == "held_roster_or_time"
        assert compare_candidate(key, entries, results, obs, cache, now.replace(day=23))["legacy"] == "held_roster_or_time"
        from unittest.mock import Mock
        fetch = Mock(return_value=obs)
        report = compare_saved_source(key, entries, saved, fetch, cache, now)
        assert report["replayComparison"] == "VERIFIED_NO_CHANGE"
        assert report["writes"] == 0 and report["formalPass"] is False
        fetch.assert_called_once()
        fetch.reset_mock()
        assert compare_saved_source(key, entries, saved[:2], fetch, cache, now)["v2"] == "NOT_RUN"
        fetch.assert_not_called()
        fetch.side_effect = ValueError("source unavailable")
        assert compare_saved_source(key, entries, saved, fetch, cache, now)["v2"] == "NOT_RUN"
    print("V2_KEIRIN_ADAPTER_OK: strict/replay separation and single source callback")


if __name__ == "__main__":
    self_test()
