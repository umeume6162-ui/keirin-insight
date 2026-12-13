#!/usr/bin/env python3
"""Read-only V99 race-row shape triage. Row counts never grant PASS."""
import argparse
import json
from collections import Counter, defaultdict
from datetime import date
import unicodedata


HEADER = ["開催日", "競輪場", "場コード", "グレード", "R", "レース級",
          "着順原文", "車番", "選手名"]


def audit(rows, sample_limit=20):
    if not rows or rows[0][:len(HEADER)] != HEADER:
        raise ValueError("V99 source header mismatch")
    races = defaultdict(list)
    invalid_rows = 0
    for row in rows[1:]:
        if not row or not str(row[0]).strip():
            continue
        if (len(row) < 8 or not str(row[2]).isdigit()
                or not str(row[4]).isdigit() or not str(row[7]).isdigit()
                or not 1 <= int(row[2]) <= 99 or not 1 <= int(row[4]) <= 12
                or not 1 <= int(row[7]) <= 9):
            invalid_rows += 1
            continue
        key = f"{row[0]}|{int(row[2]):02d}|{int(row[4])}"
        races[key].append(row)
    histogram = Counter()
    review = []
    duplicates = []
    numbered_gaps = 0
    for key, group in sorted(races.items()):
        n = len(group)
        histogram[str(n)] += 1
        cars = [int(row[7]) for row in group]
        if len(set(cars)) != len(cars):
            duplicates.append(key)
        # Gaps are only provisional: a starting card or official absence
        # record must establish whether a result row is truly missing.
        numbered = set(cars)
        gaps = sorted(set(range(1, max(numbered) + 1)) - numbered)
        if n not in (7, 9) or gaps or len(cars) != len(numbered):
            if gaps:
                numbered_gaps += 1
            review.append({"raceKey": key, "storedRows": n,
                           "venue": str(group[0][1]), "raceClass": str(group[0][5]),
                           "storedCars": sorted(cars),
                           "numberingGaps": gaps,
                           "reason": ("REVIEW_GAP_WITH_ENTRY_AND_EXCEPTIONS" if gaps
                                      else "VERIFY_STARTING_CARD_AND_EXCEPTIONS")})
    return {"schema": "ki-v99-shape-audit-v1", "readOnly": True,
            "formalPass": False,
            "storedRiderRows": sum(len(group) for group in races.values()),
            "storedRaces": len(races),
            "storedRowCounts": dict(sorted(histogram.items(), key=lambda kv: int(kv[0]))),
            "outOf7Or9Races": sum(count for size, count in histogram.items()
                                   if size not in ("7", "9")),
            "numberingGapRaceCount": numbered_gaps,
            "reviewCount": len(review), "invalidKeyRows": invalid_rows,
            "duplicateCarRaceCount": len(duplicates),
            "reviewSample": review[:sample_limit],
            "limitations": ("Row count alone cannot prove incomplete results. "
                            "Check the complete starting field and cancellations.")}



def meeting_coverage(v99_rows, v100_rows, cancelled_rows):
    """Read-only cross-ledger checks; never infer a missing race from V99 alone."""
    if not v100_rows or v100_rows[0][:3] != ["開催キー", "開催日", "競輪場"]:
        raise ValueError("V100 source header mismatch")
    if not cancelled_rows or cancelled_rows[0][:2] != ["レースキー", "開催日"]:
        raise ValueError("Cancelled-race source header mismatch")
    by_meeting = defaultdict(set)
    for row in v99_rows[1:]:
        if len(row) < 8 or not row[0] or not str(row[2]).isdigit() or not str(row[4]).isdigit():
            continue
        key = f"{row[0]}|{int(row[2]):02d}"
        by_meeting[key].add(int(row[4]))
    cancelled = set()
    for row in cancelled_rows[1:]:
        if len(row) >= 7 and str(row[6]).strip() == "中止":
            cancelled.add(str(row[0]).strip())
    v100_only = []
    missing_candidates = []
    cancelled_covered = 0
    reviewed = 0
    for row in v100_rows[1:]:
        if len(row) < 9 or not str(row[0]).strip():
            continue
        key = str(row[0]).strip()
        if key not in by_meeting:
            # V100 summarizes V95-V99, not just the V99 sheet.
            v100_only.append(key)
            continue
        last = str(row[8]).strip()
        if not last.isdigit() or not 1 <= int(last) <= 12:
            missing_candidates.append({"meetingKey": key, "status": "INVALID_V100_RACE_LIMIT"})
            continue
        reviewed += 1
        for race in range(1, int(last) + 1):
            if race in by_meeting[key]:
                continue
            if f"{key}|{race}" in cancelled:
                cancelled_covered += 1
            else:
                missing_candidates.append({"meetingKey": key, "race": race,
                                           "status": "REVIEW_SOURCE_MEETING_AND_CANCELLATION"})
    return {
        "readOnly": True, "formalPass": False,
        "v100MeetingsNotInV99": len(v100_only),
        "v100OnlyMeetingSample": v100_only[:10],
        "v100MeetingsComparedToV99": reviewed,
        "cancelledRacesExplainingGaps": cancelled_covered,
        "unexplainedRaceNumberGapCount": len(missing_candidates),
        "unexplainedRaceNumberGapSample": missing_candidates[:20],
        "limitation": ("V100 covers older V95-V98 sources as well as V99. "
                       "A V100-only meeting is not proof of a missing race.")
    }




def reconcile_explicit_racecards(v99_rows, cards):
    """Preview only; compare complete, sourced pre-race cards with saved V99 cars.

    This does not decide official starters or prove a missing result row.
    Incomplete/unsourced entry snapshots are never interpreted as missing cars.
    """
    from datetime import date
    from urllib.parse import urlsplit
    if not isinstance(cards, list) or len(cards) > 10:
        raise ValueError("Expected 0..10 explicit racecard snapshots")
    by_race = defaultdict(dict)
    for row in v99_rows[1:]:
        if len(row) < 9 or not row[0] or not str(row[2]).isdigit() or not str(row[4]).isdigit() or not str(row[7]).isdigit():
            continue
        race_key = f"{row[0]}|{int(row[2]):02d}|{int(row[4])}"
        car = int(row[7])
        if car in by_race[race_key]:
            by_race[race_key][car] = None  # duplicate: never overwrite evidence
        else:
            by_race[race_key][car] = str(row[8]).strip()
    seen = set()
    reviews = []
    for card in cards:
        if not isinstance(card, dict):
            raise ValueError("Racecard must be an object")
        key = card.get("raceKey")
        if not isinstance(key, str) or key in seen:
            raise ValueError("Duplicate or invalid racecard key")
        parts = key.split("|")
        if len(parts) != 3:
            raise ValueError("Bad racecard key")
        day, code, race = parts
        try:
            date.fromisoformat(day)
        except (ValueError, TypeError) as exc:
            raise ValueError("Bad racecard date") from exc
        if not (len(day) == 10 and len(code) == 2 and code.isdigit() and
                1 <= int(code) <= 99 and race.isdigit() and
                1 <= int(race) <= 12 and str(int(race)) == race):
            raise ValueError("Bad racecard identity")
        seen.add(key)
        source = card.get("sourceUrl", "")
        parsed = urlsplit(source) if isinstance(source, str) else None
        items = card.get("entries")
        if (not parsed or parsed.scheme != "https" or not parsed.hostname
                or not isinstance(items, list) or not 1 <= len(items) <= 9):
            raise ValueError("Racecard source or entries not proven")
        entries = {}
        for x in items:
            if not isinstance(x, dict) or type(x.get("number")) is not int or not 1 <= x["number"] <= 9:
                raise ValueError("Bad racecard car number")
            if not isinstance(x.get("name"), str) or not x["name"].strip():
                raise ValueError("Missing racecard rider name")
            if x["number"] in entries:
                raise ValueError("Duplicate racecard car number")
            entries[x["number"]] = x["name"].strip()
        if set(entries) != set(range(1, len(entries) + 1)):
            raise ValueError("Incomplete racecard car numbering")
        saved = by_race.get(key, {})
        missing = sorted(set(entries) - set(saved))
        extra = sorted(set(saved) - set(entries))
        name_conflicts = sorted(car for car in set(entries) & set(saved)
                                if saved[car] is None or
                                "".join(entries[car].split()) != "".join(saved[car].split()))
        if not saved:
            status = "NO_V99_RESULTS_REVIEW_OTHER_LEDGER_AND_CANCELLATION"
        elif missing or extra or name_conflicts:
            status = "SOURCED_ENTRY_V99_DISCREPANCY_REVIEW"
        else:
            status = "STORED_CARS_MATCH_ENTRY_SNAPSHOT_UNVERIFIED"
        reviews.append({
            "raceKey": key, "sourceUrl": source, "status": status,
            "entryCars": sorted(entries), "savedCars": sorted(saved),
            "potentiallyMissingCars": missing, "unexpectedStoredCars": extra,
            "riderNameConflictCars": name_conflicts,
            "formalPass": False
        })
    return {"schema": "ki-v99-entry-snapshot-diff-v1", "readOnly": True,
            "formalPass": False, "reviewed": len(reviews), "results": reviews,
            "limitations": ("One pre-race source does not prove final starting count, "
                            "official cancellations, independent results or PASS.")}



def daily_coverage(v99_rows, entry_rows, result_rows, day):
    """Compare stored coverage and give bounded, read-only race review samples."""
    from auto_daily_results import eligible_races, canonical_prefecture
    from compare_race_results import canonical_method
    from upsert_daily_sheets import HEADERS

    if (not v99_rows or v99_rows[0][:len(HEADER)] != HEADER
            or not entry_rows or entry_rows[0] != HEADERS["entries"]
            or not result_rows or result_rows[0] != HEADERS["results"]):
        raise ValueError("Migration comparison source header mismatch")
    target = date.fromisoformat(day)

    def group_cars(rows, track_column, race_column, car_column, key_column=None):
        races = defaultdict(Counter)
        for row in rows[1:]:
            if not row or row[0] != day:
                continue
            if len(row) <= max(track_column, race_column, car_column):
                raise ValueError("Incomplete migration comparison row")
            track, race, car = (int(row[i]) for i in (track_column, race_column, car_column))
            if not (1 <= track <= 99 and 1 <= race <= 12 and 1 <= car <= 9):
                raise ValueError("Invalid migration comparison key")
            key = f"{day}|{track:02d}|{race}"
            if key_column is not None and (len(row) <= key_column or row[key_column] != key):
                raise ValueError("Stored migration comparison key mismatch")
            races[key][car] += 1
        return races

    legacy = group_cars(v99_rows, 2, 4, 7)
    entries = group_cars(entry_rows, 1, 3, 5, 13)
    results = group_cars(result_rows, 1, 3, 5, 14)
    eligible_entries = dict(eligible_races(entry_rows[1:], [], target, target))
    legacy_only = legacy.keys() - results.keys()
    no_entry = legacy_only - entries.keys()
    ready_for_result_review = {key for key in legacy_only & eligible_entries.keys()
                               if entries[key] == legacy[key]}
    entry_needs_review = legacy_only - no_entry - ready_for_result_review
    shared = legacy.keys() & results.keys()
    shared_car_mismatch = {key for key in shared if legacy[key] != results[key]}

    # Strict text comparison, not an identity verdict. Do not silently
    # equate variant kanji, aliases, or different raw result expressions.
    def text(value):
        return "".join(unicodedata.normalize("NFKC", str(value or "")).split())

    def field_groups(rows, track_col, race_col, car_col, field_col):
        groups = defaultdict(Counter)
        for row in rows[1:]:
            if not row or row[0] != day:
                continue
            key = f"{day}|{int(row[track_col]):02d}|{int(row[race_col])}"
            value = text(row[field_col]) if len(row) > field_col else ""
            groups[key][(int(row[car_col]), value)] += 1
        return groups

    old_names = field_groups(v99_rows, 2, 4, 7, 8)
    entry_names = field_groups(entry_rows, 1, 3, 5, 6)
    new_names = field_groups(result_rows, 1, 3, 5, 6)
    old_ranks = field_groups(v99_rows, 2, 4, 7, 6)
    new_ranks = field_groups(result_rows, 1, 3, 5, 9)

    def comparable(a, b, keys):
        return {key for key in keys
                if all(value for _, value in a[key]) and all(value for _, value in b[key])}

    shared_same_cars = {key for key in shared if legacy[key] == results[key]
                        and all(n == 1 for n in legacy[key].values())}
    name_comparable = comparable(old_names, new_names, shared_same_cars)
    rank_comparable = comparable(old_ranks, new_ranks, shared_same_cars)
    shared_name_mismatch = {key for key in name_comparable if old_names[key] != new_names[key]}
    shared_rank_mismatch = {key for key in rank_comparable if old_ranks[key] != new_ranks[key]}
    entry_same_cars = {key for key in legacy_only & entries.keys()
                       if legacy[key] == entries[key]
                       and all(n == 1 for n in legacy[key].values())}
    entry_name_comparable = comparable(old_names, entry_names, entry_same_cars)

    # Mutually exclusive review buckets. Equality is normalized text only,
    # not proof of identity, official provenance, or pre-race timing.
    entry_ready_comparable = ready_for_result_review & entry_name_comparable
    entry_ready_name_mismatch = {key for key in entry_ready_comparable
                                 if old_names[key] != entry_names[key]}
    entry_ready_name_match = entry_ready_comparable - entry_ready_name_mismatch
    entry_ready_name_missing = ready_for_result_review - entry_ready_comparable
    shared_full_comparable = name_comparable & rank_comparable
    shared_text_mismatch = shared_name_mismatch | shared_rank_mismatch
    shared_text_match = shared_full_comparable - shared_text_mismatch
    shared_text_missing = shared_same_cars - shared_text_mismatch - shared_text_match
    shared_shape_unconfirmed = shared - shared_same_cars

    # Compare the actual per-rider fields, never the race's display class.
    # Older short fixtures have no such columns; report them as unavailable.
    extra_fields = {}
    for label, old_header, daily_col in (
            ("prefecture", "府県", 7), ("period", "期別", 8),
            ("riderClass", "選手級班", 4)):
        if v99_rows[0].count(old_header) != 1:
            extra_fields[label] = {"comparable": 0, "mismatch": 0,
                                   "notComparable": len(shared_same_cars)}
            continue
        previous = field_groups(v99_rows, 2, 4, 7, v99_rows[0].index(old_header))
        current = field_groups(result_rows, 1, 3, 5, daily_col)
        usable = comparable(previous, current, shared_same_cars)
        extra_fields[label] = {
            "comparable": len(usable),
            "mismatch": sum(previous[key] != current[key] for key in usable),
            "notComparable": len(shared_same_cars - usable),
        }

    # Retain strict text diagnostics. Equivalence is a separate, limited
    # migration observation and cannot grant identity or formal PASS.
    equivalence = {}
    for label, old_header, daily_col, canonical in (
            ("prefecture", "府県", 7, canonical_prefecture),
            ("finish", "着順原文", 9, lambda value: "失格" if value == "失" else value),
            ("method", "決まり手", 10, canonical_method)):
        stats = dict(textMatch=0, equivalentOnly=0, mismatch=0, bothBlank=0,
                     oneBlank=0, unavailable=0)
        if v99_rows[0].count(old_header) != 1:
            stats["unavailable"] = sum(len(legacy[key]) for key in shared_same_cars)
        else:
            previous = field_groups(v99_rows, 2, 4, 7, v99_rows[0].index(old_header))
            current = field_groups(result_rows, 1, 3, 5, daily_col)
            for key in shared_same_cars:
                left = dict(previous[key])
                right = dict(current[key])
                # Counter keys are (car, value); each car is already unique.
                left = {car: value for car, value in left}
                right = {car: value for car, value in right}
                for car in legacy[key]:
                    a, b = left[car], right[car]
                    if not a and not b:
                        stats["bothBlank"] += 1
                    elif not a or not b:
                        stats["oneBlank"] += 1
                    elif a == b:
                        stats["textMatch"] += 1
                    elif canonical(a) == canonical(b):
                        stats["equivalentOnly"] += 1
                    else:
                        stats["mismatch"] += 1
        equivalence[label] = stats

    def counts(races, keys):
        return {"races": len(keys), "carRows": sum(sum(races[key].values()) for key in keys)}

    def sample_keys(keys):
        def race_order(key):
            meeting, number = key.rsplit("|", 1)
            return meeting, int(number)

        return sorted(keys, key=race_order)[:10]

    return {
        "date": day,
        "legacy": counts(legacy, legacy.keys()),
        "dailyResults": counts(results, results.keys()),
        "dailyOnly": counts(results, results.keys() - legacy.keys()),
        "legacyOnly": counts(legacy, legacy_only),
        "legacyOnlyNoEntry": counts(legacy, no_entry),
        "legacyOnlyEntryNeedsReview": counts(legacy, entry_needs_review),
        "legacyOnlyEntryReadyForResultReview": counts(legacy, ready_for_result_review),
        "sharedRaceCarRowMismatch": len(shared_car_mismatch),
        "sharedSameUniqueCars": len(shared_same_cars),
        "sharedNameComparable": len(name_comparable),
        "sharedNameTextMismatch": len(shared_name_mismatch),
        "sharedRankComparable": len(rank_comparable),
        "sharedRankTextMismatch": len(shared_rank_mismatch),
        "sharedExtraRiderFieldText": extra_fields,
        "sharedRiderRowEquivalence": equivalence,
        "legacyOnlyEntrySameUniqueCars": len(entry_same_cars),
        "legacyOnlyEntryNameComparable": len(entry_name_comparable),
        "legacyOnlyEntryNameTextMismatch": sum(old_names[key] != entry_names[key] for key in entry_name_comparable),
        "reviewBuckets": {
            "legacyOnly": {
                "noEntry": len(no_entry),
                "entryShapeReview": len(entry_needs_review),
                "entryNameTextMismatch": len(entry_ready_name_mismatch),
                "entryNameNotComparable": len(entry_ready_name_missing),
                "entryNameTextMatch": len(entry_ready_name_match),
            },
            "shared": {
                "carShapeUnconfirmed": len(shared_shape_unconfirmed),
                "nameOrRankTextMismatch": len(shared_text_mismatch),
                "nameOrRankNotComparable": len(shared_text_missing),
                "nameAndRankTextMatch": len(shared_text_match),
            },
        },
        "reviewBucketKeySamples": {
            "legacyOnlyEntryNameTextMismatch": sample_keys(entry_ready_name_mismatch),
            "legacyOnlyEntryNameNotComparable": sample_keys(entry_ready_name_missing),
            "legacyOnlyEntryNameTextMatch": sample_keys(entry_ready_name_match),
            "sharedCarShapeUnconfirmed": sample_keys(shared_shape_unconfirmed),
            "sharedNameOrRankTextMismatch": sample_keys(shared_text_mismatch),
            "sharedNameOrRankNotComparable": sample_keys(shared_text_missing),
        },
        "duplicateCarRaces": {label: sum(any(n > 1 for n in cars.values()) for cars in races.values())
                              for label, races in (("legacy", legacy), ("entries", entries), ("results", results))},
        "reviewRaceKeySamples": {
            "legacyOnlyNoEntry": sample_keys(no_entry),
            "legacyOnlyEntryNeedsReview": sample_keys(entry_needs_review),
            "legacyOnlyEntryReadyForResultReview": sample_keys(ready_for_result_review),
            "sharedRaceCarRowMismatch": sample_keys(shared_car_mismatch),
            "sharedNameTextMismatch": sample_keys(shared_name_mismatch),
            "sharedRankTextMismatch": sample_keys(shared_rank_mismatch),
        },
    }


def daily_coverage_window(v99_rows, entry_rows, result_rows, end_day):
    """Compare seven completed JST dates using the same already-read ledgers.

    Stored row coverage is migration evidence only, not proof of official
    completeness, provenance, or permission to stop the legacy writer.
    """
    from datetime import timedelta

    end = date.fromisoformat(end_day)
    count_fields = (
        "legacy", "dailyResults", "dailyOnly", "legacyOnly",
        "legacyOnlyNoEntry", "legacyOnlyEntryNeedsReview",
        "legacyOnlyEntryReadyForResultReview",
    )
    scalar_fields = (
        "sharedRaceCarRowMismatch", "sharedSameUniqueCars",
        "sharedNameComparable", "sharedNameTextMismatch",
        "sharedRankComparable", "sharedRankTextMismatch",
        "legacyOnlyEntrySameUniqueCars", "legacyOnlyEntryNameComparable",
        "legacyOnlyEntryNameTextMismatch",
    )
    days = []
    for offset in range(6, -1, -1):
        day = (end - timedelta(days=offset)).isoformat()
        current = daily_coverage(v99_rows, entry_rows, result_rows, day)
        days.append({key: current[key] for key in (
            "date", *count_fields, *scalar_fields, "duplicateCarRaces", "reviewBuckets", "sharedExtraRiderFieldText", "sharedRiderRowEquivalence")})
    totals = {key: {unit: sum(day[key][unit] for day in days)
                    for unit in ("races", "carRows")} for key in count_fields}
    totals.update({key: sum(day[key] for day in days) for key in scalar_fields})
    totals["duplicateCarRaces"] = {
        label: sum(day["duplicateCarRaces"][label] for day in days)
        for label in ("legacy", "entries", "results")}
    totals["sharedExtraRiderFieldText"] = {
        field: {metric: sum(day["sharedExtraRiderFieldText"][field][metric] for day in days)
                for metric in ("comparable", "mismatch", "notComparable")}
        for field in ("prefecture", "period", "riderClass")}
    totals["sharedRiderRowEquivalence"] = {
        field: {metric: sum(day["sharedRiderRowEquivalence"][field][metric] for day in days)
                for metric in days[0]["sharedRiderRowEquivalence"][field]}
        for field in ("prefecture", "finish", "method")}
    totals["reviewBuckets"] = {
        group: {label: sum(day["reviewBuckets"][group][label] for day in days)
                for label in days[0]["reviewBuckets"][group]}
        for group in ("legacyOnly", "shared")}
    return {
        "readOnly": True,
        "formalPass": False,
        "startDate": days[0]["date"],
        "endDate": days[-1]["date"],
        "daysWithLegacyRows": sum(day["legacy"]["races"] > 0 for day in days),
        "daysWithDailyResults": sum(day["dailyResults"]["races"] > 0 for day in days),
        "days": days,
        "totals": totals,
    }


def read_grid_tables(session, token, sheet_id, chunk_size=2000, *, include_daily=False):
    """Read the entire current grid, including ranges after an empty block.

    The metadata bounds are not row counts. This is a sequential read,
    not an atomic snapshot; a resized grid fails closed.
    """
    from urllib.parse import quote
    base = "https://sheets.googleapis.com/v4/spreadsheets/" + sheet_id
    names = ("V99選手結果蓄積", "V100収集状態台帳", "V99中止レース台帳")
    if include_daily:
        from upsert_daily_sheets import CONFIG
        names += tuple(CONFIG[kind][0] for kind in ("entries", "results"))
    headers = {"Authorization": "Bearer " + token}

    def bounds():
        response = session.get(
            base, headers=headers,
            params={"fields": "sheets(properties(title,gridProperties(rowCount)) )".replace(" ", "")},
            timeout=40)
        response.raise_for_status()
        grid = {}
        for sheet in response.json().get("sheets", []):
            properties = sheet.get("properties", {})
            name = properties.get("title")
            if name not in names:
                continue
            size = properties.get("gridProperties", {}).get("rowCount")
            if name in grid or type(size) is not int or size < 1:
                raise ValueError("Invalid source grid size: " + str(name))
            grid[name] = size
        if set(grid) != set(names):
            raise ValueError("Missing source grid metadata")
        return grid

    if type(chunk_size) is not int or not 1 <= chunk_size <= 2000:
        raise ValueError("Invalid scan chunk size")
    grid = bounds()
    tables = []
    for name in names:
        result = []
        for lo in range(1, grid[name] + 1, chunk_size):
            hi = min(lo + chunk_size - 1, grid[name])
            target_range = f"'{name}'!A{lo}:R{hi}"
            response = session.get(base + "/values/" + quote(target_range, safe=""),
                                   headers=headers, timeout=40)
            response.raise_for_status()
            values = response.json().get("values", [])
            if (not isinstance(values, list) or len(values) > hi - lo + 1
                    or any(not isinstance(row, list) for row in values)):
                raise ValueError("Invalid source range response")
            # Sheets omits trailing empty rows within a range. Do not stop
            # scanning or shift subsequent rows across a sparse block.
            result.extend(values)
            result.extend([[] for _ in range(hi - lo + 1 - len(values))])
        tables.append(result)
    if bounds() != grid:
        raise ValueError("Source grid resized during audit; retry without PASS")
    return tuple(tables)


def live_tables(*, include_daily=False):
    import os
    import requests
    from google.oauth2 import service_account
    from google.auth.transport.requests import Request
    from upsert_daily_sheets import SHEET_ID
    secret = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
    if not secret:
        raise RuntimeError("GOOGLE_SERVICE_ACCOUNT_JSON not set")
    credentials = service_account.Credentials.from_service_account_info(
        json.loads(secret), scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"])
    credentials.refresh(Request())
    with requests.Session() as session:
        return read_grid_tables(session, credentials.token, SHEET_ID, include_daily=include_daily)


def test_full_grid_read():
    from urllib.parse import unquote

    class Response:
        def __init__(self, data):
            self.data = data

        def json(self):
            return self.data

        def raise_for_status(self):
            return None

    class FakeSession:
        def __init__(self, resize=False, omit=False):
            self.calls = []
            self.metadata_reads = 0
            self.resize = resize
            self.omit = omit

        def get(self, url, **kwargs):
            if "/values/" not in url:
                self.metadata_reads += 1
                sizes = [10003 + int(self.resize and self.metadata_reads > 1), 2, 1]
                names = ["V99選手結果蓄積", "V100収集状態台帳", "V99中止レース台帳"]
                if self.omit:
                    names = names[:-1]
                return Response({"sheets": [{"properties": {"title": n,
                    "gridProperties": {"rowCount": s}}} for n, s in zip(names, sizes)]})
            target = unquote(url.split("/values/", 1)[1])
            self.calls.append(target)
            data = {
                "'V99選手結果蓄積'!A1:R2000": [HEADER],
                "'V99選手結果蓄積'!A10001:R10003": [[], [],
                    ["2026-12-09", "試験場", "24", "F2", "1", "A", "1", "1", "架空選手"]],
                "'V100収集状態台帳'!A1:R2": [["開催キー", "開催日", "競輪場"]],
                "'V99中止レース台帳'!A1:R1": [["レースキー", "開催日"]]
            }
            return Response({"values": data.get(target, [])})

    fake = FakeSession()
    v99, v100, cancelled = read_grid_tables(fake, "fake", "test")
    assert len(v99) == 10003 and v99[10002][0] == "2026-12-09"
    assert len(v100) == 2 and len(cancelled) == 1
    assert audit(v99)["storedRiderRows"] == 1
    assert "'V99選手結果蓄積'!A10001:R10003" in fake.calls
    assert fake.metadata_reads == 2
    for session in (FakeSession(resize=True), FakeSession(omit=True)):
        try:
            read_grid_tables(session, "fake", "test")
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid or changed grid accepted")

def self_test():
    def row(race, car):
        return ["2026-11-01", "試験場", "24", "F2", race, "A",
                str(car), str(car), "架空選手"]
    data = [HEADER] + [row("1", n) for n in range(1, 8)] + [
        row("2", n) for n in range(1, 7)]
    report = audit(data)
    assert report["storedRaces"] == 2 and report["outOf7Or9Races"] == 1
    assert report["storedRowCounts"] == {"6": 1, "7": 1}
    assert report["reviewSample"][0]["raceKey"] == "2026-11-01|24|2"
    assert report["reviewSample"][0]["numberingGaps"] == []
    assert report["reviewSample"][0]["storedCars"] == [1, 2, 3, 4, 5, 6]
    assert report["numberingGapRaceCount"] == 0
    data[-1][7] = "7"
    review_gapped = audit(data)
    assert review_gapped["numberingGapRaceCount"] == 1
    assert review_gapped["reviewSample"][0]["numberingGaps"] == [6]
    data[-1][7] = "6"
    assert report["formalPass"] is False
    data[-1][7] = "5"
    assert audit(data)["duplicateCarRaceCount"] == 1
    assert audit(data + [row("3", 10)])["invalidKeyRows"] == 1
    v100 = [["開催キー", "開催日", "競輪場", "場コード", "グレード",
             "通常結果R", "中止R", "選手行", "最終保存R"],
            ["2026-11-01|24", "2026-11-01", "試験場", "24", "F2", "2", "1", "13", "3"],
            ["2026-10-01|22", "2026-10-01", "旧テスト場", "22", "F2", "1", "0", "7", "1"]]
    cancelled = [["レースキー", "開催日"], ["2026-11-01|24|3", "2026-11-01",
                 "試験場", "24", "3", "F2", "中止"]]
    scope = meeting_coverage([HEADER] + data[1:], v100, cancelled)
    assert scope["v100MeetingsNotInV99"] == 1
    assert scope["cancelledRacesExplainingGaps"] == 1
    assert scope["unexplainedRaceNumberGapCount"] == 0
    assert meeting_coverage(data, v100, [cancelled[0]])["unexplainedRaceNumberGapCount"] == 1
    assert scope["formalPass"] is False
    # Full pre-race source is required before inferring a *potential* absent car.
    complete_data = [HEADER] + [row("1", n) for n in range(1, 8)] + [row("2", n) for n in range(1, 7)]
    card = {"raceKey": "2026-11-01|24|2",
            "sourceUrl": "https://example.org/race/24/2",
            "entries": [{"number": i, "name": "架空選手"} for i in range(1, 8)]}
    matching = reconcile_explicit_racecards(complete_data, [card])["results"][0]
    assert matching["status"] == "SOURCED_ENTRY_V99_DISCREPANCY_REVIEW"
    assert matching["potentiallyMissingCars"] == [7] and matching["formalPass"] is False
    matching_six = reconcile_explicit_racecards(
        complete_data, [{**card, "entries": card["entries"][:6]}])["results"][0]
    assert matching_six["status"] == "STORED_CARS_MATCH_ENTRY_SNAPSHOT_UNVERIFIED"
    assert matching_six["potentiallyMissingCars"] == []
    try:
        reconcile_explicit_racecards(complete_data, [{**card, "sourceUrl": ""}])
    except ValueError:
        pass
    else:
        raise AssertionError("Unsourced entry snapshot accepted")
    try:
        reconcile_explicit_racecards(complete_data, [{**card, "entries": [card["entries"][0]] * 7}])
    except ValueError:
        pass
    else:
        raise AssertionError("Duplicate entry numbering accepted")
    test_full_grid_read()
    test_daily_coverage()
    print("SELF_TEST_OK: V99 read-only shape, full grid and cross-ledger coverage checks")


def test_daily_coverage():
    from upsert_daily_sheets import HEADERS

    day = "2026-11-01"

    def legacy(race, car):
        return [day, "試験場", "24", "F2", race, "A", car, car, "架空選手"]

    def daily(kind, race, car):
        row = [day, "24", "試験場", race, "A2", car, "架空選手", "東京", "100"]
        key = f"{day}|24|{race}"
        return row + (["", "", "", "", key, ""] if kind == "entries"
                      else ["", "", "", "", "", key])

    old = [HEADER] + [legacy(race, car) for race in range(1, 6) for car in range(1, 8)]
    entries = [HEADERS["entries"]] + [daily("entries", 2, car) for car in range(1, 8)]
    entries.append(daily("entries", 3, 1))
    results = [HEADERS["results"]] + [daily("results", 1, car) for car in range(1, 8)]
    results += [daily("results", race, 1) for race in (5, 6, 6)]
    comparison = daily_coverage(old, entries, results, day)
    assert comparison["legacyOnly"] == {"races": 3, "carRows": 21}
    for outcome in ("NoEntry", "EntryNeedsReview", "EntryReadyForResultReview"):
        assert comparison[f"legacyOnly{outcome}"] == {"races": 1, "carRows": 7}
    assert comparison["dailyOnly"] == {"races": 1, "carRows": 2}
    assert comparison["sharedRaceCarRowMismatch"] == 1
    assert comparison["duplicateCarRaces"] == {"legacy": 0, "entries": 0, "results": 1}
    assert comparison["sharedSameUniqueCars"] == 1
    assert comparison["sharedNameComparable"] == 1
    assert comparison["sharedNameTextMismatch"] == 0
    assert comparison["sharedRankComparable"] == 0  # empty result fields
    assert comparison["sharedExtraRiderFieldText"]["riderClass"] == {
        "comparable": 0, "mismatch": 0, "notComparable": 1}
    extended_old = [HEADER + ["年齢", "府県", "期別", "選手級班"]]
    extended_old += [row + ["", "東京", "100", "A2"] for row in old[1:]]
    extended_old[1][-1] = "A1"
    extended = daily_coverage(extended_old, entries, results, day)
    assert extended["sharedExtraRiderFieldText"]["riderClass"] == {
        "comparable": 1, "mismatch": 1, "notComparable": 0}
    assert extended["sharedExtraRiderFieldText"]["period"]["mismatch"] == 0
    assert extended["sharedExtraRiderFieldText"]["prefecture"]["comparable"] == 1
    extended_old[1][-2] = ""
    assert daily_coverage(extended_old, entries, results, day)["sharedExtraRiderFieldText"]["period"]["notComparable"] == 1
    print("P0_MIGRATION_RIDER_FIELDS_OK: class, prefecture, period text comparison")
    # Established notation pairs, genuine differences, and blank values.
    equivalent_old = [extended_old[0] + ["決まり手"]]
    equivalent_old += [row + [""] for row in extended_old[1:]]
    equivalent_results = [list(row) for row in results]
    for i in range(1, 8):
        equivalent_old[i][6] = str(i)
        equivalent_results[i][9] = str(i)
        equivalent_results[i][7] = "東京"
    equivalent_old[1][10] = "神奈"
    equivalent_results[1][7] = "神奈川"
    equivalent_old[2][10] = "大阪"
    equivalent_old[1][6] = "失"
    equivalent_results[1][9] = "失格"
    equivalent_old[1][-1] = "逃げ"
    equivalent_results[1][10] = "逃"
    equivalent_results[2][10] = "差"
    eq = daily_coverage(equivalent_old, entries, equivalent_results, day)
    fields = eq["sharedRiderRowEquivalence"]
    assert fields["prefecture"]["equivalentOnly"] == 1
    assert fields["prefecture"]["mismatch"] == 1
    assert fields["finish"]["equivalentOnly"] == 1
    assert eq["sharedRankTextMismatch"] == 1
    assert fields["method"]["equivalentOnly"] == 1
    assert fields["method"]["oneBlank"] == 1
    assert fields["method"]["bothBlank"] == 5
    for values in fields.values():
        assert sum(values.values()) == 7
    print("P0_MIGRATION_NOTATION_EQUIVALENCE_OK: strict text retained, bounded notation equivalents only")
    assert comparison["legacyOnlyEntrySameUniqueCars"] == 1
    assert comparison["legacyOnlyEntryNameTextMismatch"] == 0
    assert comparison["reviewBuckets"] == {
        "legacyOnly": {"noEntry": 1, "entryShapeReview": 1,
                       "entryNameTextMismatch": 0, "entryNameNotComparable": 0,
                       "entryNameTextMatch": 1},
        "shared": {"carShapeUnconfirmed": 1, "nameOrRankTextMismatch": 0,
                   "nameOrRankNotComparable": 1, "nameAndRankTextMatch": 0},
    }
    assert comparison["reviewBucketKeySamples"]["legacyOnlyEntryNameTextMatch"] == [f"{day}|24|2"]
    assert comparison["reviewRaceKeySamples"] == {
        "legacyOnlyNoEntry": [f"{day}|24|4"],
        "legacyOnlyEntryNeedsReview": [f"{day}|24|3"],
        "legacyOnlyEntryReadyForResultReview": [f"{day}|24|2"],
        "sharedRaceCarRowMismatch": [f"{day}|24|5"],
        "sharedNameTextMismatch": [],
        "sharedRankTextMismatch": [],
    }
    many = [HEADER] + [legacy(race, 1) for race in range(12, 0, -1)]
    sample = daily_coverage(many, entries[:1], results[:1], day)
    assert sample["legacyOnlyNoEntry"]["races"] == 12
    assert sample["reviewRaceKeySamples"]["legacyOnlyNoEntry"] == [f"{day}|24|{race}" for race in range(1, 11)]
    for row in results[1:8]:
        row[9] = str(row[5])
    results[1][6] = "架空　選手"  # whitespace only
    results[2][6] = "別名選手"
    results[3][9] = "失格"
    entries[1][6] = "別名選手"
    changed = daily_coverage(old, entries, results, day)
    assert changed["sharedNameComparable"] == 1 and changed["sharedNameTextMismatch"] == 1
    assert changed["sharedRankComparable"] == 1 and changed["sharedRankTextMismatch"] == 1
    assert changed["legacyOnlyEntryNameTextMismatch"] == 1
    assert changed["reviewRaceKeySamples"]["sharedNameTextMismatch"] == [f"{day}|24|1"]
    assert changed["reviewRaceKeySamples"]["sharedRankTextMismatch"] == [f"{day}|24|1"]
    assert changed["reviewBuckets"]["legacyOnly"]["entryNameTextMismatch"] == 1
    assert changed["reviewBuckets"]["legacyOnly"]["entryNameTextMatch"] == 0
    assert changed["reviewBuckets"]["shared"]["nameOrRankTextMismatch"] == 1
    assert changed["reviewBucketKeySamples"]["sharedNameOrRankTextMismatch"] == [f"{day}|24|1"]
    # Mismatch takes precedence when the other field cannot be compared.
    entries[1][6] = ""
    missing = daily_coverage(old, entries, results, day)
    assert missing["reviewBuckets"]["legacyOnly"]["entryNameNotComparable"] == 1
    entries[1][6] = "別名選手"
    results[2][6] = ""
    assert daily_coverage(old, entries, results, day)["sharedNameComparable"] == 0
    assert daily_coverage(old, entries, results, "2026-11-02")["legacy"]["races"] == 0

    # Seven distinct dates including empty dates, without pooling race keys.
    def move_day(row, new_day):
        return [value.replace(day, new_day) if isinstance(value, str) else value
                for value in row]
    next_day = "2026-11-02"
    later = [move_day(row, next_day) for row in old[1:]]
    later_results = [move_day(row, next_day) for row in results[1:]]
    weekly = daily_coverage_window(
        old + later, entries, results + later_results, "2026-11-07")
    assert weekly["readOnly"] and weekly["formalPass"] is False
    assert weekly["startDate"] == day and weekly["endDate"] == "2026-11-07"
    assert len(weekly["days"]) == 7
    assert weekly["daysWithLegacyRows"] == weekly["daysWithDailyResults"] == 2
    assert weekly["totals"]["legacy"] == {"races": 10, "carRows": 70}
    assert weekly["totals"]["legacyOnly"] == {"races": 6, "carRows": 42}
    assert weekly["totals"]["duplicateCarRaces"]["results"] == 2
    assert weekly["days"][-1]["legacy"]["races"] == 0
    assert all("reviewRaceKeySamples" not in item for item in weekly["days"])
    assert weekly["totals"]["sharedRankTextMismatch"] == 2
    assert weekly["totals"]["sharedExtraRiderFieldText"]["riderClass"]["notComparable"] == 2
    assert weekly["totals"]["reviewBuckets"]["shared"]["nameOrRankTextMismatch"] == 2
    for current in [*weekly["days"], weekly["totals"]]:
        buckets = current["reviewBuckets"]
        assert sum(buckets["legacyOnly"].values()) == current["legacyOnly"]["races"]
        assert sum(buckets["shared"].values()) == current["legacy"]["races"] - current["legacyOnly"]["races"]
    print("SELF_TEST_OK: disjoint migration review buckets and seven-day totals")



def main():
    p = argparse.ArgumentParser()
    p.add_argument("--self-test", action="store_true")
    p.add_argument("--live", action="store_true", help="Google V99 read-only, no writes")
    p.add_argument("--racecards-json", help="Optional <=10 sourced racecard snapshots for read-only comparison")
    args = p.parse_args()
    if args.self_test:
        return self_test()
    if not args.live:
        p.error("Specify --self-test or --live")
    v99_rows, v100_rows, cancelled_rows = live_tables()
    report = audit(v99_rows)
    report["crossLedgerCoverage"] = meeting_coverage(v99_rows, v100_rows,
                                                      cancelled_rows)
    if args.racecards_json:
        from pathlib import Path
        snapshots = json.loads(Path(args.racecards_json).read_text(encoding="utf-8"))
        report["entrySnapshotDiff"] = reconcile_explicit_racecards(
            v99_rows, snapshots.get("racecards") if isinstance(snapshots, dict) else None)
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
