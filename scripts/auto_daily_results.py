#!/usr/bin/env python3
"""Conservative current-day results collection from Google daily entry records.

Only complete 7/9-car races already in KI｜日次出走表 are eligible.
A source-validated single result may be matched to each saved pre-race
rider/car. When two public results are available, they must agree.
Missing cars, rider mismatches, or conflicting sources are held.
Saved daily results remain UNVERIFIED, never historical formal PASS.
"""
import argparse
import json
import re
import sys
import time
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from collect_historical_pair import collect_auto, SourceStageError
from result_hold_diagnostics import classify_result_hold, review_route
from compare_race_results import (clean, normalized_name, canonical_method, compare,
                                  require_source, normalized_race, normalized_results, invited_identity, foreign_source_marker)
from upsert_daily_sheets import (
    SHEET_ID, HEADERS, CONFIG, apply, remote_client
)
from auto_daily_tospo_intake import verify_approved_editor
from enrich_daily_start_times import source_identity

JST = ZoneInfo("Asia/Tokyo")
MAX_RESULT_BATCH = 48


def collect(*args):
    """Daily-only single-source opt-in; historical comparison unchanged."""
    return collect_auto(*args, allow_single=True)

# Evidence-scoped source display differences; do not generalize all kanji.
PREFECTURE_ALIASES = {"神奈": "神奈川", "北海": "北海道", "鹿児": "鹿児島", "和歌": "和歌山"}
RIDER_NAME_ALIASES = {
    "国井裕樹": "國井裕樹", "斎藤輝彦": "齋藤輝彦",
    # Confirmed exact-name differences on 2026-11-23 Tamano 3R, 4R and 6R.
    # Never generalize to arbitrary kanji substitutions or other riders.
    "末広快理": "末廣快理",
    "連仏康浩": "連佛康浩",
    "辺見竜馬": "邊見竜馬",
    "真鍋伸也": "眞鍋伸也",
    # Exact variants verified against KEIRIN.JP profiles for daily statistics.
    "桜井太士": "櫻井太士",
    "滝本匡平": "瀧本匡平",  # 014595 / 愛知 / 97期
    "中野楚楽": "中野楚樂",  # 015959 / 宮城 / 129期
    "斎藤昌弘": "齋藤昌弘",  # 014062 / 群馬 / 90期
    "宮沢晃": "宮澤晃",      # 012957 / 山梨 / 75期
    "三ツ井武": "三ッ井武",  # 014525 / 神奈川 / 96期
    "斎藤友幸": "齋藤友幸",  # 014086 / 静岡 / 90期
    "浜口健二": "濱口健二",  # 011734 / 高知 / 60期
    # 2026-12-12 exact full-name variants: KEIRIN.JP profiles and racecards.
    "斎藤登志信": "齋藤登志信",  # 013306 / 宮城 / 80期
    "白浜蓮": "白濱蓮",  # 016017 / 長崎 / 129期
    "広田樹里": "廣田樹里",  # 014049 / 熊本 / 89期
    "斎藤昌太": "齋藤昌太",  # 014287 / 栃木 / 93期
    "国武耕二": "國武耕二",  # 012326 / 佐賀 / 66期
    # Revalidated official profiles and matching stored racecards/result rows on 2026-12-13.
    "斎木翔多": "齋木翔多",  # 015354 / 静岡 / 115期; 12/07 和歌山9R car 1
    "桜木雄太": "櫻木雄太",  # 015740 / 福岡 / 123期; 12/07 岐阜7R car 6, 12/08 岐阜7R car 5, 12/12 静岡8R car 4
    # 2026-12-14 P0 acceptance hold: 12/13 立川2R car 5.
    # Stored daily-history entry (Tospo): 平沢 秀信 / 北海道 / 73.
    # Official profile https://www.keirin.jp/pc/racerprofile?snum=012783
    # Result search evidence https://keirin.netkeiba.com/race/result/?race_id=202612132802&rf=dbprofile
    # Official profile read; result search snippet corroborates name/prefecture/period.
    # Live full-field retry remains required; no formal identity registration here.
    "平沢秀信": "平澤秀信",
    # 2026-12-14 P0 name-only HOLD, run 49176817201, 12/13 立川3R car 3.
    # Stored Tospo entry 駒寿 直人 / 福岡 / 129; same-key legacy result 駒壽 直人 / 福岡 / 129.
    # Existing verified rider results 2026-10-03|31|2 car 5 and 2026-11-05|81|3 car 4
    # both record 駒壽 直人 / 福岡 / 129. No new profile or result retrieval; no ID registration.
    # Exact full-name spelling equivalence only. Live full-field acceptance remains required.
    "駒寿直人": "駒壽直人",
}


class RiderIdentityMismatch(ValueError):
    """Finite identity discrepancy markers; never emit raw names or page text."""

    def __init__(self, mismatches, source_attempts=()):
        super().__init__("Rider identity does not match pre-race sheet")
        self.mismatches = tuple(sorted(
            (int(car), tuple(fields)) for car, fields in mismatches))
        # Keep the existing first-car diagnostic for consumers of schema v1.
        self.car, self.fields = self.mismatches[0]
        self.source_attempts = source_attempts


def canonical_rider_name(value):
    value = normalized_name(value)
    return RIDER_NAME_ALIASES.get(value, value)


def canonical_prefecture(value):
    value = clean(value)
    return PREFECTURE_ALIASES.get(value, value)




def read_existing(*, readonly=False):
    session, token = remote_client(readonly=readonly)
    base = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID + "/values:batchGet"
    query = [("ranges", "'" + CONFIG[key][0] + "'!A1:O") for key in CONFIG]
    response = session.get(base, params=query,
                           headers={"Authorization": "Bearer " + token}, timeout=40)
    response.raise_for_status()
    values = response.json().get("valueRanges", [])
    if len(values) != 2:
        raise ValueError("Missing daily Sheets tables")
    for i, kind in enumerate(CONFIG):
        rows = values[i].get("values", [])
        if not rows or rows[0] != HEADERS[kind]:
            raise ValueError("Daily sheet header mismatch: " + kind)
    return values[0]["values"][1:], values[1]["values"][1:]


def eligible_races(entries, results, start, end, *, diagnostics=None):
    existing = set()
    for row in results:
        if len(row) > 14 and row[14]:
            existing.add(clean(row[14]))
    groups = defaultdict(list)
    for row in entries:
        if len(row) < 9:
            continue
        day, code, track, race = map(clean, row[:4])
        try:
            parsed = datetime.strptime(day, "%Y-%m-%d").date()
            if not (start <= parsed <= end):
                continue
            if not (code.isdigit() and 1 <= int(code) <= 99
                    and race.isdigit() and 1 <= int(race) <= 12):
                continue
        except ValueError:
            continue
        key = f"{day}|{int(code):02d}|{int(race)}"
        groups[key].append(row)
    eligible = []
    reasons = {"EXISTING_RESULT": [], "ENTRY_FIELD_SIZE": [],
               "ENTRY_CAR_NUMBERS": [], "ENTRY_TRACK_OR_CLASS": []}

    def reject(reason, key):
        if diagnostics is not None:
            reasons[reason].append(key)

    for key, rows in sorted(groups.items()):
        if key in existing:
            reject("EXISTING_RESULT", key)
            continue
        if len(rows) not in (7, 9):
            reject("ENTRY_FIELD_SIZE", key)
            continue
        numbers = [clean(r[5]) for r in rows]
        if sorted(numbers) != [str(i) for i in range(1, len(rows) + 1)]:
            reject("ENTRY_CAR_NUMBERS", key)
            continue
        tracks = {clean(r[2]) for r in rows}
        classes = {clean(r[4]) for r in rows}
        # A1/A2 and S1/S2 are rider grades, not proof of different races.
        # They legitimately coexist in one A- or S-class event.
        permitted_groups = ({"A1", "A2"}, {"S1", "S2", "SS"}, {"A3"}, {"L1", "L2"})
        if (len(tracks) != 1 or "" in tracks or "" in classes or
                not any(classes <= group for group in permitted_groups)):
            reject("ENTRY_TRACK_OR_CLASS", key)
            continue
        eligible.append((key, rows))
    if diagnostics is not None:
        diagnostics.update({
            "entryRaceGroups": len(groups), "eligibleNew": len(eligible),
            "excludedCounts": {reason: len(keys) for reason, keys in reasons.items()},
            "excludedSamples": {reason: keys[:20] for reason, keys in reasons.items()},
        })
    return eligible



def partial_existing_results(entries, results, start, end):
    """Report incomplete/duplicate stored results; never overwrite them automatically."""
    available = dict(eligible_races(entries, [], start, end))
    by_key = defaultdict(list)
    for row in results:
        if len(row) > 14:
            key = clean(row[14])
            if key in available:
                by_key[key].append(row)
    findings = []
    for key, stored in sorted(by_key.items()):
        expected_rows = available[key]
        expected = {str(i) for i in range(1, len(expected_rows) + 1)}
        numbers = [clean(row[5]) if len(row) > 5 else "" for row in stored]
        expected_by_car = {clean(row[5]): row for row in expected_rows}
        bad_cars = []
        for row in stored:
            number = clean(row[5]) if len(row) > 5 else ""
            original = expected_by_car.get(number)
            # Result rows must retain date/venue/race/class and rider identity.
            if original is None or len(row) < 9 or any((
                clean(row[i]) != clean(original[i]) for i in (0, 1, 2, 3, 4)
            )) or (canonical_rider_name(row[6]) != canonical_rider_name(original[6])
                   or canonical_prefecture(row[7]) != canonical_prefecture(original[7])
                   or clean(row[8]).removesuffix("期")
                   != clean(original[8]).removesuffix("期")):
                bad_cars.append(number)
        stored_set = set(numbers)
        missing = sorted(expected - stored_set, key=int)
        unexpected = sorted(stored_set - expected)
        duplicate = sorted((n for n in stored_set if numbers.count(n) > 1))
        if missing or unexpected or duplicate or bad_cars or len(numbers) != len(expected):
            findings.append({"raceKey": key, "expectedCars": len(expected),
                             "storedRows": len(stored),
                             "missingCarNumbers": missing,
                             "unexpectedCarNumbers": unexpected,
                             "duplicateCarNumbers": duplicate,
                             "identityMismatchCars": sorted(set(bad_cars)),
                             "status": "PARTIAL_DUPLICATE_OR_IDENTITY_CONFLICT_REVIEW"})
    return findings



def safe_missing_result_payload(candidate_payload, stored_rows, entry_rows):
    """Return only absent cars after proving every stored observation matches.

    Existing rows are never sent to the upsert writer. Partial results with
    duplicated cars, altered rider identity, or conflicting finishes are held.
    """
    if not stored_rows:
        raise ValueError("No partial stored results to complete")
    desired = {str(x["number"]): x for x in candidate_payload["results"]}
    if len(desired) != len(entry_rows) or len(candidate_payload["results"]) != len(entry_rows):
        raise ValueError("Candidate full-field result mismatch")
    stored_numbers = []
    expected_key = f"{clean(entry_rows[0][0])}|{int(clean(entry_rows[0][1])):02d}|{int(clean(entry_rows[0][3]))}"
    for row in stored_rows:
        if len(row) < 15 or not clean(row[5]) or clean(row[14]) != expected_key:
            raise ValueError("Partial stored result identity mismatch")
        number = clean(row[5])
        if number in stored_numbers or number not in desired:
            raise ValueError("Duplicate or unexpected stored result car")
        stored_numbers.append(number)
        proposed = desired[number]
        values = [proposed["date"], proposed["trackCode"], proposed["track"],
                  str(proposed["race"]), proposed["className"], str(proposed["number"]),
                  proposed["name"], proposed["prefecture"], proposed["period"],
                  proposed["finish"], proposed["method"], proposed["exception"]]
        # Exact normalized comparison for all data, allowing documented
        # source-specific rider naming variants but not a changed finish.
        for pos in range(12):
            old, new = clean(row[pos]), clean(values[pos])
            if pos == 6:
                equal = canonical_rider_name(old) == canonical_rider_name(new)
            elif pos == 7:
                equal = canonical_prefecture(old) == canonical_prefecture(new)
            elif pos == 8:
                equal = old.removesuffix("期") == new.removesuffix("期")
            elif pos == 10:
                equal = canonical_method(old) == canonical_method(new)
            else:
                equal = old == new
            if not equal:
                raise ValueError("Stored partial result conflicts with two-source full field")
    missing = [x for x in candidate_payload["results"]
               if str(x["number"]) not in stored_numbers]
    if not missing:
        raise ValueError("No genuinely missing result cars")
    return {"entries": [], "results": missing}



def candidate(key, rows, collect_fn=collect):
    day, code, race = key.split("|")
    track, cls = clean(rows[0][2]), clean(rows[0][4])
    observation = collect_fn(day, code, track, int(race), cls, len(rows))
    observations = observation.get("observations")
    if not isinstance(observations, list) or len(observations) not in (1, 2):
        raise ValueError("Expected one or two complete results")
    expected_race = dict(date=day, trackCode=code, track=track,
                         race=int(race), expectedCars=len(rows))
    for item in observations:
        require_source(item)
        meta = normalized_race(item)
        if any(meta[field] != value for field, value in expected_race.items()):
            raise ValueError("Result race identity differs from saved entry")
        normalized_results(item, len(rows))
        if not clean(item.get("sourceId")):
            raise ValueError("Missing result source ID")
    if len(observations) == 2:
        verified = compare({"observations": observations})
        if observation.get("comparison") != verified:
            raise ValueError("Source observations and comparison differ")
        if (verified["raceKey"] != key or
                verified["status"] != "SOURCE_CONTENT_MATCH_INDEPENDENCE_PENDING" or
                verified["disagreements"] or verified["formalPass"] is not False):
            raise ValueError("Result publishers disagree")
    elif ("comparison" in observation or
          observation.get("sourcePairMode") != "SINGLE_SOURCE_ENTRY_MATCH"):
        raise ValueError("Unverified single-source mode")
    snapshots = {int(r[5]): r for r in rows}
    left = observations[0]
    payload = []
    identity_holds = []
    capture = datetime.now(JST).strftime("%Y-%m-%d %H:%M JST")
    for source in left["results"]:
        number = int(source["number"])
        old = snapshots[number]
        mismatches = []
        if canonical_rider_name(old[6]) != canonical_rider_name(source["name"]):
            mismatches.append("name")
        # Result-only marker is insufficient without a stored matching entry.
        guest = invited_identity(left, source) or (
            foreign_source_marker(left, source) and clean(old[7]) == "外国"
            and len(old) > 10 and bool(re.fullmatch(r"https://[^\s]+", clean(old[10])))
            and canonical_rider_name(old[6]) == canonical_rider_name(source["name"]))
        if foreign_source_marker(left, source) and not guest:
            mismatches.append("foreign_entry_evidence")
        if not guest and canonical_prefecture(old[7]) != canonical_prefecture(source["prefecture"]):
            mismatches.append("prefecture")
        if not guest and clean(old[8]).removesuffix("期") != clean(source["period"]).removesuffix("期"):
            mismatches.append("period")
        if mismatches:
            identity_holds.append((number, mismatches))
            continue
        payload.append(dict(date=day, trackCode=code, track=track, race=int(race),
                            className=old[4], number=number, name=old[6],
                            prefecture=old[7], period=old[8],
                            finish=source["finish"], method=canonical_method(source["method"]),
                            exception=source["exception"], sourceUrl=left["sourceUrl"],
                            capturedAt=capture))
    # Evaluate the entire validated field, but reject the whole race before
    # any dry-run or write when even one rider does not match.
    if identity_holds:
        raise RiderIdentityMismatch(identity_holds, observation.get("sourceAttempts", []))
    if len(payload) != len(rows):
        raise ValueError("Incomplete result")
    if len(observations) == 1:
        sid = clean(left["sourceId"])
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", sid):
            raise ValueError("Invalid source identifier")
        mode = "SINGLE_SOURCE_ENTRY_MATCH"
        note = "One published result matched all stored pre-race riders; not formal PASS; sourceId=" + sid
    else:
        sid = clean(observations[1]["sourceId"])
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", sid):
            raise ValueError("Invalid second source identifier")
        mode = observation.get("sourcePairMode", "TWO_PUBLISHED_SOURCES")
        note = "Two publication results agree; upstream independence unverified; secondSourceId=" + sid
    return {"entries": [], "results": payload,
            "sourceAttempts": observation.get("sourceAttempts", []),
            "sourcePairMode": mode, "sourceNote": note}





def due_result_races(eligible, cache, now=None):
    """Keep today's races out of result intake until their sourced start time + 20m.

    Unknown or stale start-time evidence is deliberately not treated as race
    completion. Yesterday and older races remain eligible without this gate.
    """
    if cache.get("schema") != "ki-daily-start-times-v1" or not isinstance(cache.get("races"), dict):
        raise ValueError("Invalid start-time cache")
    now = now or datetime.now(JST)
    due, withheld = [], []
    for key, rows in eligible:
        day, code, number = key.split("|")
        if day < now.date().isoformat():
            due.append((key, rows))
            continue
        if day > now.date().isoformat():
            withheld.append(key)
            continue
        track = clean(rows[0][2])
        # Bind cached times to the identical original racecard source and rider list.
        race = {"key": f"{day}|{track}|{int(number)}", "date": day,
                "track": track, "race": int(number),
                "entries": [{"number": int(row[5]), "name": clean(row[6]),
                             "sourceUrl": clean(row[10]) if len(row) > 10 else ""}
                            for row in rows]}
        ident = source_identity(race)
        saved = cache["races"].get(race["key"])
        if not ident or not isinstance(saved, dict) or (
                saved.get("sourceUrl"), saved.get("signature")) != ident:
            withheld.append(key)
            continue
        start_time = saved.get("startTime")
        if not isinstance(start_time, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", start_time):
            withheld.append(key)
            continue
        target = datetime.strptime(f"{day} {start_time}", "%Y-%m-%d %H:%M").replace(tzinfo=JST)
        if now >= target + timedelta(minutes=20):
            due.append((key, rows))
        else:
            withheld.append(key)
    return due, withheld


def load_start_time_cache(path="daily-race-start-times-v1.json"):
    source = Path(path)
    if not source.is_file():
        return {"schema": "ki-daily-start-times-v1", "races": {}}
    return json.loads(source.read_text(encoding="utf-8"))



def select_rotating_races(eligible, limit, now=None):
    """Spread bounded attempts across eligible races instead of retrying the first N.

    Five scheduled daily runs use distinct 00/07/12/17/22 JST slots.
    Rotate without wrapping within a single attempt; a later run gets the next
    block, including when an earlier source remains unavailable.
    """
    if not 1 <= limit <= MAX_RESULT_BATCH:
        raise ValueError(f"limit must be 1..{MAX_RESULT_BATCH}")
    if not eligible:
        return []
    now = now or datetime.now(JST)
    # Explicitly account for the post-midnight 00:10 run.
    # No two configured runs share a slot on the same JST date.
    slot = (0 if now.hour < 7 else 1 if now.hour < 12 else
            2 if now.hour < 17 else 3 if now.hour < 22 else 4)
    blocks = (len(eligible) + limit - 1) // limit
    index = ((now.date().toordinal() * 5) + slot) % blocks
    first = index * limit
    return eligible[first:first + limit]


def select_daily_races(eligible, limit, now):
    """Give the latest two JST dates their own rotation and retain older retries."""
    yesterday = (now.date() - timedelta(days=1)).isoformat()
    recent = [(key, rows) for key, rows in eligible if key[:10] >= yesterday]
    older = [(key, rows) for key, rows in eligible if key[:10] < yesterday]
    if not recent or not older or limit == 1:
        return select_rotating_races(recent or older, limit, now)

    older_reserve = min(len(older), max(1, limit // 4))
    recent_limit = min(len(recent), limit - older_reserve)
    older_limit = min(len(older), limit - recent_limit)

    def full_batch(pool, batch_limit):
        batch = select_rotating_races(pool, batch_limit, now)
        # A short final block can wrap without selecting the same race twice.
        return batch + pool[:batch_limit - len(batch)]

    recent_batch = full_batch(recent, recent_limit)
    older_batch = full_batch(older, older_limit)
    # Start both groups early in case the time budget prevents a full batch.
    return recent_batch[:1] + older_batch[:1] + recent_batch[1:] + older_batch[1:]


def process(entries, results, start, end, limit=4, write=False,
            collect_fn=collect, apply_fn=apply, max_seconds=720,
            monotonic_fn=time.monotonic, start_times=None, now=None,
            target_race_key=None, v2_append_guard=None, v2_batch=False, migration_acceptance=False):
    now = now or datetime.now(JST)
    if migration_acceptance:
        if (not v2_batch or limit != 1 or max_seconds > 720 or
                now.tzinfo is None or now.utcoffset() is None or
                end != now.astimezone(JST).date() or start != end - timedelta(days=1) or
                start_times is None):
            raise ValueError("Migration acceptance requires guarded V2 one-race today/yesterday scope, start-time cache and at most 720 seconds")
        now = now.astimezone(JST)
    if v2_batch and (not write or target_race_key is not None or v2_append_guard is None):
        raise ValueError("V2 batch requires an untargeted guarded write")
    if v2_append_guard is not None and (not write or (not v2_batch and
            (target_race_key is None or limit != 1))):
        raise ValueError("V2 append guard requires exact single-race write or explicit batch mode")
    if not 1 <= limit <= MAX_RESULT_BATCH:
        raise ValueError(f"limit must be 1..{MAX_RESULT_BATCH}")
    if not 60 <= max_seconds <= 1800:
        raise ValueError("max_seconds must be 60..1800")
    started = monotonic_fn()
    entry_diagnostics = {}
    eligible = eligible_races(entries, results, start, end, diagnostics=entry_diagnostics)
    incomplete_stored = partial_existing_results(entries, results, start, end)
    # Only structurally partial results are candidates for guarded completion.
    available = dict(eligible_races(entries, [], start, end))
    by_stored = defaultdict(list)
    for stored_row in results:
        if len(stored_row) > 14 and clean(stored_row[14]) in available:
            by_stored[clean(stored_row[14])].append(stored_row)
    partial_candidates = []
    for flagged in incomplete_stored:
        key = flagged["raceKey"]
        if (flagged["missingCarNumbers"] and not flagged["unexpectedCarNumbers"]
                and not flagged["duplicateCarNumbers"] and
                not flagged["identityMismatchCars"] and key in available):
            partial_candidates.append((key, available[key]))
    # During migration only complete new races can prove the V2 append contract.
    # Preserve and report partial rows without acquiring or repairing them.
    all_due_candidates = sorted(eligible + ([] if migration_acceptance else partial_candidates))
    not_due = []
    due = all_due_candidates
    if start_times is not None:
        due, not_due = due_result_races(all_due_candidates, start_times, now=now)
    if target_race_key is not None:
        if target_race_key not in dict(due):
            raise ValueError("Requested result race not eligible or not yet due")
        selected = [(target_race_key, dict(due)[target_race_key])]
    else:
        selected = select_daily_races(due, limit, now)
    reports = []
    for key, rows in selected:
        if monotonic_fn() - started >= max_seconds:
            break
        item = {"raceKey": key, "saved": False}
        phase = "COLLECT_COMPARE"
        try:
            data = candidate(key, rows, collect_fn=collect_fn)
            if data.get("sourceAttempts"):
                item["sourceAttempts"] = data["sourceAttempts"]
            was_partial = key in by_stored
            if was_partial:
                data = {**data, **safe_missing_result_payload(data, by_stored[key], rows)}
            expected_delta = len(data["results"])
            item["sourcePairMode"] = data["sourcePairMode"]
            if "secondSourceId=" in data["sourceNote"]:
                second_source = data["sourceNote"].rsplit("secondSourceId=", 1)[-1]
                if second_source in ("chariloto-day-results", "lotoplace-day-results"):
                    item["secondSourceId"] = second_source
                    item["alternateSourceUsed"] = second_source == "lotoplace-day-results"
            else:
                item["singleSourceUsed"] = True
            # Source-attempt diagnostics are report-only metadata, not Sheets columns.
            # The writer permits exactly entries, results and sourceNote.
            sheet_payload = {k: data[k] for k in ("entries", "results", "sourceNote")}
            phase = "SHEETS_DRY_RUN"
            dry = apply_fn(sheet_payload, dry_run=True)
            result_delta = dry["summary"]["results"]
            if (result_delta["new"] != expected_delta or result_delta["changed"] != 0 or
                    dry["summary"]["entries"]["new"] or
                    dry["summary"]["entries"]["changed"]):
                item["status"] = "SHEETS_DIFFERENCE_REVIEW_NO_WRITE"
            elif write:
                phase = "SHEETS_APPLY"
                verify_approved_editor()
                expected_new = {"entries": 0, "results": expected_delta}
                use_v2 = v2_append_guard is not None and not was_partial
                if use_v2:
                    saved = apply_fn(sheet_payload, dry_run=False, expected_new=expected_new,
                                     append_guard=v2_append_guard)
                else:
                    saved = apply_fn(sheet_payload, dry_run=False, expected_new=expected_new)
                if (saved.get("verifiedNew") != expected_new or
                        saved["summary"]["results"]["new"] != expected_delta or
                        saved["summary"]["results"]["changed"] != 0):
                    raise RuntimeError("Saved result row count differs from dry-run")
                item.update(status="SAVED_UNVERIFIED_RESULTS", saved=True,
                            cars=expected_delta, partialCompleted=was_partial,
                            v2SaveVerification="VERIFIED_SAVED" if use_v2 else "NOT_RUN")
            else:
                item.update(status=("DRY_RUN_SINGLE_SOURCE_ENTRY_MATCH"
                                    if data["sourcePairMode"] == "SINGLE_SOURCE_ENTRY_MATCH"
                                    else "DRY_RUN_TWO_SOURCES_MATCH"), cars=expected_delta,
                            partialCompleted=was_partial)
        except Exception as exc:
            # Return only finite source stage/reason codes, never source HTML or
            # raw exception strings. Preserve original failure cause for routing.
            underlying = exc.__cause__ if getattr(exc, "source_stage", None) and exc.__cause__ else exc
            reason = classify_result_hold(underlying, phase)
            item.update(status=("SHEETS_APPLY_UNCONFIRMED" if phase == "SHEETS_APPLY"
                                else "SOURCE_OR_IDENTITY_REVIEW_NO_WRITE"),
                        errorType=type(underlying).__name__,
                        failurePhase=phase,
                        reasonCode=reason,
                        reviewRoute=review_route(reason))
            if isinstance(underlying, RiderIdentityMismatch):
                item["identityMismatch"] = {"car": underlying.car,
                                            "fields": list(underlying.fields)}
                item["identityMismatches"] = [
                    {"car": car, "fields": list(fields)}
                    for car, fields in underlying.mismatches]
            if getattr(exc, "source_attempts", None):
                item["sourceAttempts"] = exc.source_attempts
            if getattr(exc, "source_stage", None) in (
                    "PRIMARY_NETKEIRIN", "SECONDARY_EXPLICIT",
                    "SECONDARY_BOTH_UNAVAILABLE", "ALTERNATE_PAIR_UNAVAILABLE",
                    "SOURCE_POOL_UNAVAILABLE"):
                item["sourceStage"] = exc.source_stage
        reports.append(item)
        # A write may already have occurred. Never append more races in this
        # invocation or allow a subsequent publication to hide uncertainty.
        if item["status"] == "SHEETS_APPLY_UNCONFIRMED":
            break
    unconfirmed = sum(r["status"] == "SHEETS_APPLY_UNCONFIRMED" for r in reports)
    selected_keys = [key for key, _ in selected]
    selected_set = set(selected_keys)
    examined_keys = {item["raceKey"] for item in reports}
    deferred_keys = [key for key, _ in due if key not in selected_set]
    return {"schema": "ki-daily-result-intake-v1", "formalPass": False,
            "eligibleTotal": len(all_due_candidates), "eligibleDueTotal": len(due),
            "eligibleExamined": len(reports),
            "eligibleDeferred": len(due) - len(reports),
            "entryEligibility": entry_diagnostics,
            "selectionDiagnostics": {
                "selectedKeys": selected_keys,
                "notSelectedCount": len(deferred_keys),
                "notSelectedSample": deferred_keys[:20],
                "selectedNotExaminedKeys": [key for key in selected_keys if key not in examined_keys],
                "partialRepairExcludedCount": len(partial_candidates) if migration_acceptance else 0,
            },
            "notYetDueCount": len(not_due), "notYetDueSample": not_due[:10],
            "timeBudgetExceeded": not unconfirmed and len(reports) < len(selected),
            "writeUnconfirmedCount": unconfirmed,
            "stoppedAfterUnconfirmedWrite": bool(unconfirmed),
            "savedCount": sum(bool(r["saved"]) for r in reports),
            "migrationAcceptance": migration_acceptance,
            "partialExistingCount": len(incomplete_stored),
            "partialExisting": incomplete_stored,
            "results": reports}


def parse_exact_retry_message(message, today):
    """Validate one owner-main results retry selector; no network or writes.

    The standalone selector is used by the existing path-filtered daily board
    workflow. Selecting a key does not certify the source or permit bypassing
    the live ledger, due-time, identity, V2 and post-save verification guards.
    The push must change a path watched by update-daily-board.yml; a tag on
    an unwatched documentation-only commit is not evidence of a running job.
    Prefer the existing exact workflow-dispatch inputs when available.
    """
    match = re.fullmatch(
        r"\[collect-daily-results\]\n\nKeirin-Retry-Race: (20[0-9]{2}-[0-9]{2}-[0-9]{2})\|([0-9]{2})\|([1-9]|1[0-2])\n?",
        message)
    if not match:
        raise ValueError("Exact retry requires the standalone commit message")
    day, code, race = match.groups()
    selected = date.fromisoformat(day)
    if not today - timedelta(days=7) <= selected < today or not 1 <= int(code) <= 99:
        raise ValueError("Exact retry must be one past race within seven JST days")
    return f"{day}|{code}|{race}"


def self_test():
    today = date(2026, 12, 13)
    prefix = "[collect-daily-results]\n\nKeirin-Retry-Race: "
    assert parse_exact_retry_message(prefix + "2026-12-12|42|3\n", today) == "2026-12-12|42|3"
    assert parse_exact_retry_message(prefix + "2026-12-06|99|12", today) == "2026-12-06|99|12"
    for bad in ("2026-12-13|42|3", "2026-12-14|42|3", "2026-12-05|42|3",
                "2026-02-30|42|3", "2026-12-12|00|3", "2026-12-12|42|13",
                "2026-12-12|4|3", "2026-12-12|４２|3", "2026-12-12|42|3\n[refresh-daily-feed]",
                "2026-12-12|42|3\nKeirin-Retry-Race: 2026-12-12|42|4"):
        try:
            parse_exact_retry_message(prefix + bad, today)
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid exact retry message accepted")
    for bad in ("[collect-daily-results]", "Keirin-Retry-Race: 2026-12-12|42|3"):
        try:
            parse_exact_retry_message(bad, today)
        except ValueError:
            pass
        else:
            raise AssertionError("Mixed or incomplete selector accepted")
    from upsert_daily_sheets import test_automatic_append
    test_automatic_append()
    # Validate every configured workflow batch against the actual runtime guard.
    workflow = Path(__file__).resolve().parents[1] / ".github/workflows/update-daily-board.yml"
    commands = [line for line in workflow.read_text(encoding="utf-8").splitlines()
                if line.lstrip().startswith("python scripts/auto_daily_results.py --apply ")]
    assert commands, "Missing daily result workflow commands"
    for command in commands:
        match = re.search(r"--max-races\s+(\d+)(?:\s|$)", command)
        assert match, "Daily result command requires an explicit numeric batch limit"
        select_rotating_races([], int(match.group(1)))
    assert len(select_rotating_races([(str(i), []) for i in range(48)], 48)) == 48
    for invalid in (0, MAX_RESULT_BATCH + 1):
        try:
            select_rotating_races([], invalid)
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid result batch accepted")
    print("SELF_TEST_OK: workflow batch limits match runtime guard")
    day = "2026-11-23"
    records = [[day, "26", "西武園", "1", "A3", str(n),
                f"選手 {n}", "埼玉", "93"] for n in range(1, 8)]
    keys = eligible_races(records, [], datetime.strptime(day, "%Y-%m-%d").date(),
                          datetime.strptime(day, "%Y-%m-%d").date())
    assert len(keys) == 1
    # Production-shape regression: Tamano A1/A2 races have mixed rider
    # grades, yet every rider must retain their own grade in the result row.
    mixed = [list(r) for r in records]
    for row in mixed:
        row[4] = "A2"
    for i in (1, 3, 5):
        mixed[i][4] = "A1"
    assert len(eligible_races(mixed, [], start := datetime.strptime(
        day, "%Y-%m-%d").date(), start)) == 1
    mixed_other = [list(r) for r in mixed]
    mixed_other[0][4] = "S1"
    assert eligible_races(mixed_other, [], start, start) == []
    s_mix = [list(r) for r in records]
    for i, row in enumerate(s_mix):
        row[4] = "S1" if i % 2 else "S2"
    assert len(eligible_races(s_mix, [], start, start)) == 1
    ss_mix = [list(r) for r in s_mix]
    ss_mix[0][4] = "SS"
    assert len(eligible_races(ss_mix, [], start, start)) == 1
    l_mix = [list(r) for r in records]
    for i, row in enumerate(l_mix):
        row[4] = "L1" if i % 2 else "L2"
    assert len(eligible_races(l_mix, [], start, start)) == 1
    # Nine-car S1/S2 races remain eligible, retaining every rider's own grade.
    nine = [list(r) for r in records] + [[day, "26", "西武園", "1", "S1", str(n),
            f"選手 {n}", "埼玉", "93"] for n in (8, 9)]
    for i, row in enumerate(nine[:7]):
        row[4] = "S2" if i % 2 else "S1"
    assert len(eligible_races(nine, [], start, start)) == 1
    assert eligible_races(nine[:-1], [], start, start) == []
    mixed_nine = [list(r) for r in nine]
    mixed_nine[8][4] = "A1"
    assert eligible_races(mixed_nine, [], start, start) == []
    # Diagnostic mode is observational: preserve exactly the candidate set.
    def as_race(rows, number):
        return [[*row[:3], str(number), *row[4:]] for row in rows]
    duplicate = [list(row) for row in records]
    duplicate[-1][5] = "1"
    grouped = (records + as_race(records[:6], 2)
               + as_race(duplicate, 3) + as_race(mixed_other, 4)
               + as_race(records, 5))
    stored = [[""] * 14 + [day + "|26|5"]]
    diagnostic = {}
    accepted = eligible_races(grouped, stored, start, start, diagnostics=diagnostic)
    assert accepted == eligible_races(grouped, stored, start, start)
    assert [key for key, _ in accepted] == [day + "|26|1"]
    assert diagnostic["entryRaceGroups"] == 5 and diagnostic["eligibleNew"] == 1
    assert diagnostic["excludedCounts"] == {
        "EXISTING_RESULT": 1, "ENTRY_FIELD_SIZE": 1,
        "ENTRY_CAR_NUMBERS": 1, "ENTRY_TRACK_OR_CLASS": 1}
    assert diagnostic["excludedSamples"]["ENTRY_CAR_NUMBERS"] == [day + "|26|3"]
    assert diagnostic["excludedSamples"]["ENTRY_FIELD_SIZE"] == [day + "|26|2"]
    # A race missed several days ago must remain eligible for the bounded retry.
    older = [list(row) for row in records]
    older_day = (datetime.strptime(day, "%Y-%m-%d") - timedelta(days=6)).date()
    for row in older:
        row[0] = older_day.isoformat()
    assert len(eligible_races(older, [], older_day, start_day := datetime.strptime(day, "%Y-%m-%d").date())) == 1
    assert eligible_races(older, [], older_day + timedelta(days=1), start_day) == []
    assert canonical_rider_name("国井 裕樹") == canonical_rider_name("國井裕樹")
    assert canonical_prefecture("神奈") == canonical_prefecture("神奈川")
    assert canonical_prefecture("和歌") == canonical_prefecture("和歌山")
    assert canonical_prefecture("和歌") != canonical_prefecture("大阪")
    for original, published in RIDER_NAME_ALIASES.items():
        assert canonical_rider_name(original) == canonical_rider_name(published)
    assert canonical_rider_name("国井裕樹") != canonical_rider_name("國村洋")
    for original, published in (
        ("末広 快理", "末廣快理"),
        ("連仏 康浩", "連佛康浩"),
        ("辺見 竜馬", "邊見竜馬"),
        ("真鍋 伸也", "眞鍋伸也"),
    ):
        assert canonical_rider_name(original) == canonical_rider_name(published)
    assert canonical_rider_name("末広快理") != canonical_rider_name("末廣別人")
    assert canonical_rider_name("辺見竜馬") != canonical_rider_name("辺見別人")
    race_data = dict(date=day, trackCode="26", track="西武園",
                     race=1, className="A3", expectedCars=7)
    riders = [dict(number=n, name=f"選手 {n}", prefecture="埼玉",
                   period="93", finish=str(n), method="差" if n == 1 else "",
                   exception="") for n in range(1, 8)]
    left = dict(sourceUrl="https://keirin.netkeiba.com/race/result/?race_id=202611232601",
                sourceId="netkeirin-result", race=race_data, results=riders)
    right = dict(sourceUrl="https://www.chariloto.com/keirin/results/26/2026-11-23",
                 sourceId="chariloto-day-results", race=race_data, results=riders)
    actual = {"observations": [left, right], "comparison": compare({"observations": [left, right]})}
    broken = [list(row) for row in records]
    broken[2][6], broken[2][8] = "別人", "999"
    probe = process(broken, [], date(2026, 11, 23), date(2026, 11, 23),
                    collect_fn=lambda *a: actual, apply_fn=lambda *a, **k: None)
    assert probe["results"][0]["identityMismatch"] == {
        "car": 3, "fields": ["name", "period"]}
    assert probe["results"][0]["identityMismatches"] == [
        {"car": 3, "fields": ["name", "period"]}]
    # Multiple differences in a complete field must all be reported, with
    # neither a dry-run nor an actual write, even when write=True.
    broken[5][7] = "大阪"
    def forbidden_apply(*args, **kwargs):
        raise AssertionError("Identity hold reached Sheets")
    complete_hold = process(broken, [], start, start, write=True,
                            collect_fn=lambda *a: actual, apply_fn=forbidden_apply)
    held = complete_hold["results"][0]
    assert held["reasonCode"] == "ENTRY_RIDER_IDENTITY_MISMATCH"
    assert held["identityMismatches"] == [
        {"car": 3, "fields": ["name", "period"]},
        {"car": 6, "fields": ["prefecture"]}]
    assert complete_hold["savedCount"] == 0
    assert "別人" not in json.dumps(held, ensure_ascii=False)
    # Same behavior for nine-car fields and the single-source path.
    nine_obs = {**left, "race": {**race_data, "expectedCars": 9, "className": "S1"},
                "results": riders + [dict(number=n, name=f"選手 {n}",
                    prefecture="埼玉", period="93", finish=str(n), method="",
                    exception="") for n in (8, 9)]}
    broken_nine = [list(row) for row in nine]
    broken_nine[0][6] = "別人"
    broken_nine[8][8] = "999"
    try:
        candidate(day+"|26|1", broken_nine, collect_fn=lambda *a: {
            "observations": [nine_obs], "sourcePairMode": "SINGLE_SOURCE_ENTRY_MATCH"})
    except RiderIdentityMismatch as exc:
        assert exc.mismatches == ((1, ("name",)), (9, ("period",)))
    else:
        raise AssertionError("Nine-car identity hold was accepted")

    mixed_result = candidate(day+"|26|1", mixed, collect_fn=lambda *a: actual)
    assert [r["className"] for r in mixed_result["results"]] == [r[4] for r in mixed]
    single = {"observations": [left], "sourcePairMode": "SINGLE_SOURCE_ENTRY_MATCH"}
    one = candidate(day+"|26|1", records, collect_fn=lambda *a: single)
    assert one["sourcePairMode"] == "SINGLE_SOURCE_ENTRY_MATCH"
    assert one["results"][0]["sourceUrl"] == left["sourceUrl"]
    # Exercise the new exact aliases through the entire result candidate path,
    # not just dictionary equality. Synthetic rosters are not live evidence.
    for display_name, official_name, prefecture, period in (
        ("斎木 翔多", "齋木翔多", "静岡", "115"),
        ("桜木 雄太", "櫻木雄太", "福岡", "123"),
        ("平沢 秀信", "平澤秀信", "北海道", "73"),
        ("駒寿 直人", "駒壽直人", "福岡", "129"),
    ):
        alias_entries = [list(row) for row in records]
        alias_entries[0][6:9] = [display_name, prefecture, period]
        alias_rows = [dict(row) for row in riders]
        alias_rows[0].update(name=official_name, prefecture=prefecture, period=period)
        alias_observation = {**left, "results": alias_rows}
        alias_single = {"observations": [alias_observation],
                        "sourcePairMode": "SINGLE_SOURCE_ENTRY_MATCH"}
        payload = candidate(day+"|26|1", alias_entries, collect_fn=lambda *a: alias_single)
        assert len(payload["results"]) == 7
        assert payload["results"][0]["name"] == display_name
        for field, bad_value in (("prefecture", "東京"), ("period", "999"),
                                 ("name", official_name + "別人")):
            bad_rows = [dict(row) for row in alias_rows]
            bad_rows[0][field] = bad_value
            bad_observation = {**alias_observation, "results": bad_rows}
            bad_single = {**alias_single, "observations": [bad_observation]}
            held = process(alias_entries, [], start, start, write=True,
                           collect_fn=lambda *a: bad_single, apply_fn=forbidden_apply)
            assert held["savedCount"] == 0
            assert held["results"][0]["reasonCode"] == "ENTRY_RIDER_IDENTITY_MISMATCH"
            assert held["results"][0]["identityMismatch"] == {"car": 1, "fields": [field]}
    assert canonical_rider_name("平沢別人") != canonical_rider_name("平澤別人")
    assert canonical_rider_name("駒寿別人") != canonical_rider_name("駒壽別人")
    print("SELF_TEST_OK: four exact aliases through full candidate and no-write mismatch checks")
    guest_observation = {**left, "results": [dict(x) for x in riders]}
    guest_row = guest_observation["results"][0]
    guest_row.update(prefecture="", period="", invitedEvidence=dict(
        kind="foreign_invited", number=1, entryName=guest_row["name"],
        raceKey=day+"|26|1", entryUrl=left["sourceUrl"],
        statusSourceUrl=left["sourceUrl"], evidenceRef="SYNTHETIC-TEST"))
    guest_single = {"observations": [guest_observation], "sourcePairMode": "SINGLE_SOURCE_ENTRY_MATCH"}
    assert len(candidate(day+"|26|1", records, collect_fn=lambda *a: guest_single)["results"]) == 7
    for change in ({"entryName":"別人"}, {"raceKey":day+"|26|2"}, {"statusSourceUrl":""}):
        original_proof = guest_row["invitedEvidence"]
        guest_row["invitedEvidence"] = {**original_proof, **change}
        try:
            candidate(day+"|26|1", records, collect_fn=lambda *a: guest_single)
        except ValueError:
            pass
        else:
            raise AssertionError("Unproved invited rider accepted")
        guest_row["invitedEvidence"] = original_proof
    marker_observation = {**left, "results": [dict(x) for x in riders]}
    marker_observation["results"][0].update(prefecture="外国", period="", foreignSourceMarker=dict(
        rawPrefecture="外国", number=1, sourceUrl=left["sourceUrl"], raceKey=day+"|26|1"))
    marker_single = {"observations":[marker_observation], "sourcePairMode":"SINGLE_SOURCE_ENTRY_MATCH"}
    guest_records = [list(row) for row in records]
    guest_records[0][7:9] = ["外国", "999"]
    guest_records[0].extend([""] * max(0, 11-len(guest_records[0])))
    guest_records[0][10] = "https://keirin.netkeiba.com/race/racecard/?race_id=202611232601"
    assert len(candidate(day+"|26|1", guest_records, collect_fn=lambda *a: marker_single)["results"]) == 7
    try:
        candidate(day+"|26|1", records, collect_fn=lambda *a: marker_single)
    except RiderIdentityMismatch:
        pass
    else:
        raise AssertionError("Result-only foreign marker accepted without entry evidence")
    wrong = {**left, "results": [dict(x) for x in riders]}
    wrong["results"][0]["name"] = "別人"
    try:
        candidate(day+"|26|1", records, collect_fn=lambda *a: {
            "observations": [wrong], "sourcePairMode": "SINGLE_SOURCE_ENTRY_MATCH"})
    except RiderIdentityMismatch:
        pass
    else:
        raise AssertionError("Wrong rider accepted as single source")
    short = {**left, "results": riders[:-1]}
    try:
        candidate(day+"|26|1", records, collect_fn=lambda *a: {
            "observations": [short], "sourcePairMode": "SINGLE_SOURCE_ENTRY_MATCH"})
    except ValueError:
        pass
    else:
        raise AssertionError("Incomplete single-source results accepted")
    fallback_pair = {"observations": [
        {**left, "sourceId": "chariloto-day-results",
         "sourceUrl": "https://www.chariloto.com/keirin/results/26/2026-11-23"},
        {**right, "sourceId": "lotoplace-day-results",
         "sourceUrl": "https://www.lotoplace.jp/keirin/results/26/2026-11-23/"}
    ], "sourcePairMode": "CHARILOTO_LOTOPLACE_FALLBACK"}
    fallback_pair["comparison"] = compare({"observations": fallback_pair["observations"]})
    fallback_candidate = candidate(day+"|26|1", records, collect_fn=lambda *a: fallback_pair)
    assert fallback_candidate["sourcePairMode"] == "CHARILOTO_LOTOPLACE_FALLBACK"
    assert "secondSourceId=lotoplace-day-results" in fallback_candidate["sourceNote"]
    # An unregistered fourth publisher can be compared without allowing
    # a forged comparison, duplicate host, incomplete cars, or false PASS.
    fourth = {**right, "sourceId": "official-venue-result",
              "sourceUrl": "https://official-venue.example/results/20261123/1"}
    open_pair = {"observations": [fourth, left]}
    open_pair["comparison"] = compare(open_pair)
    neutral = candidate(day+"|26|1", records, collect_fn=lambda *a: open_pair)
    assert "secondSourceId=netkeirin-result" in neutral["sourceNote"]
    corrupt = {**open_pair, "comparison": actual["comparison"]}
    try:
        candidate(day+"|26|1", records, collect_fn=lambda *a: corrupt)
    except ValueError:
        pass
    else:
        raise AssertionError("Stale/forged comparison was accepted")
    calls = []
    def pretend_apply(data, dry_run=True, *, expected_new=None):
        assert set(data) == {"entries", "results", "sourceNote"}
        calls.append(dry_run)
        if not dry_run:
            assert expected_new == {"entries": 0, "results": 7}
        return {"summary": {"entries": {"new": 0, "changed": 0},
                            "results": {"new": 7, "changed": 0}},
                "verifiedNew": expected_new}
    start = datetime.strptime(day, "%Y-%m-%d").date()
    summary = process(records, [], start, start, collect_fn=lambda *a: actual,
                      apply_fn=pretend_apply)
    from unittest.mock import Mock, patch
    guard = Mock()
    writer = Mock(side_effect=lambda data, dry_run=True, **kwargs:
                  pretend_apply(data, dry_run, expected_new=kwargs.get("expected_new")))
    with patch(__name__ + ".verify_approved_editor"):
        accepted = process(records, [], start, start, limit=1, write=True,
                           collect_fn=lambda *a: actual, apply_fn=writer,
                           target_race_key=day+"|26|1", v2_append_guard=guard)
    assert accepted["savedCount"] == 1
    assert accepted["results"][0]["v2SaveVerification"] == "VERIFIED_SAVED"
    assert writer.call_args_list[1].kwargs["append_guard"] is guard
    del calls[1:]  # isolate this additional mock test from the existing fixture assertions
    try:
        process(records, [], start, start, write=True, v2_append_guard=guard)
    except ValueError:
        pass
    else:
        raise AssertionError("V2 guard accepted non-targeted batch")
    # Same-day source-bound gate: the race must have started 20 minutes ago.
    from enrich_daily_start_times import source_identity
    gate_rows = [list(row) + [""] * (11 - len(row)) for row in records]
    gate_url = "https://keirin.tokyo-sports.co.jp/list/race/test"
    for row in gate_rows:
        row[10] = gate_url
    gate_race = {"key": day+"|西武園|1", "date": day, "track": "西武園",
                 "race": 1, "entries": [{"number": int(row[5]),
                 "name": row[6], "sourceUrl": gate_url} for row in gate_rows]}
    signature = source_identity(gate_race)
    assert signature is not None
    cache = {"schema": "ki-daily-start-times-v1", "races": {
        gate_race["key"]: {"startTime": "20:57", "sourceUrl": gate_url,
                           "signature": signature[1]}}}
    before = datetime(2026, 11, 23, 19, 0, tzinfo=JST)
    assert due_result_races([(day+"|26|1", gate_rows)], cache, before)[0] == []
    at_start = datetime(2026, 11, 23, 20, 57, tzinfo=JST)
    assert due_result_races([(day+"|26|1", gate_rows)], cache, at_start)[0] == []
    after = datetime(2026, 11, 23, 21, 17, tzinfo=JST)
    assert len(due_result_races([(day+"|26|1", gate_rows)], cache, after)[0]) == 1
    stale = {"schema": cache["schema"], "races": {
        gate_race["key"]: {**cache["races"][gate_race["key"]], "signature": "wrong"}}}
    assert due_result_races([(day+"|26|1", gate_rows)], stale, after)[0] == []
    assert len(due_result_races([(day+"|26|1", gate_rows)], stale,
                              after + timedelta(days=1))[0]) == 1
    # At JST 00:10 on Nov 24, all seven Nov 23 midnight races are due,
    # while Nov 24 racecards must remain withheld without source-bound time.
    night_entries = []
    for rnum in range(1, 8):
        for row in records:
            copy_row = list(row)
            copy_row[0], copy_row[1], copy_row[2], copy_row[3] = (
                "2026-11-23", "61", "玉野", str(rnum))
            night_entries.append(copy_row)
    next_day = []
    for row in records:
        copy_row = list(row)
        copy_row[0], copy_row[1], copy_row[2], copy_row[3] = (
            "2026-11-24", "61", "玉野", "1")
        next_day.append(copy_row)
    all_night = eligible_races(night_entries + next_day, [],
                               date(2026, 11, 23), date(2026, 11, 24))
    assert len(all_night) == 8
    midnight = datetime(2026, 11, 24, 0, 10, tzinfo=JST)
    ready, withheld = due_result_races(
        all_night, {"schema": "ki-daily-start-times-v1", "races": {}},
        midnight)
    assert [k for k, _ in ready] == [
        f"2026-11-23|61|{rnum}" for rnum in range(1, 8)]
    assert withheld == ["2026-11-24|61|1"]
    assert len(select_rotating_races(ready, 12, midnight)) == 7
    gated = process(gate_rows, [], start, start, collect_fn=lambda *a: actual,
                    apply_fn=pretend_apply, start_times=cache, now=before)
    assert gated["notYetDueCount"] == 1 and gated["eligibleExamined"] == 0
    assert gated["eligibleDueTotal"] == 0 and gated["eligibleDeferred"] == 0
    assert gated["savedCount"] == 0
    assert summary["results"][0]["status"] == "DRY_RUN_TWO_SOURCES_MATCH" and calls == [True]
    assert (summary["eligibleTotal"], summary["eligibleExamined"], summary["eligibleDeferred"], summary["savedCount"]) == (1, 1, 0, 0)
    assert summary["results"][0]["secondSourceId"] == "chariloto-day-results"
    assert summary["results"][0]["alternateSourceUsed"] is False
    with_attempts = {**actual, "sourceAttempts": [
        {"source": "netkeirin", "status": "FAILED", "reasonCode": "SOURCE_VALIDATION_REJECTED"},
        {"source": "chariloto", "status": "OBSERVED"},
        {"source": "lotoplace", "status": "OBSERVED"}]}
    traced = process(records, [], start, start, collect_fn=lambda *a: with_attempts,
                     apply_fn=pretend_apply)
    assert len(traced["results"][0]["sourceAttempts"]) == 3
    calls.pop()  # diagnostics probe must not change subsequent write-call expectations
    missing_sources = SourceStageError("SOURCE_POOL_UNAVAILABLE")
    missing_sources.source_attempts = [
        {"source": "netkeirin", "status": "FAILED", "reasonCode": "SOURCE_ROBOTS_DISALLOWED"},
        {"source": "chariloto", "status": "FAILED", "reasonCode": "SOURCE_NETWORK_ERROR"}]
    def fail_sources(*_args):
        raise missing_sources
    held_sources = process(records, [], start, start, collect_fn=fail_sources,
                           apply_fn=pretend_apply)
    assert held_sources["results"][0]["sourceAttempts"] == missing_sources.source_attempts
    assert held_sources["savedCount"] == 0
    alternate = {"observations": [left, dict(right, sourceId="lotoplace-day-results",
                                           sourceUrl="https://www.lotoplace.jp/keirin/results/26/2026-11-23/")],
                 "comparison": compare({"observations": [left, dict(right, sourceId="lotoplace-day-results",
                                           sourceUrl="https://www.lotoplace.jp/keirin/results/26/2026-11-23/")]})}
    alt_report = process(records, [], start, start, collect_fn=lambda *a: alternate,
                         apply_fn=pretend_apply)
    assert alt_report["results"][0]["alternateSourceUsed"] is True
    calls.pop()  # restore the original one-write expectation for the following identity test
    broken = [list(x) for x in records]
    broken[0][6] = "別人"
    summary = process(broken, [], start, start, collect_fn=lambda *a: actual,
                      apply_fn=pretend_apply)
    assert summary["results"][0]["status"] == "SOURCE_OR_IDENTITY_REVIEW_NO_WRITE"
    assert calls == [True]
    assert summary["results"][0]["failurePhase"] == "COLLECT_COMPARE"
    assert summary["results"][0]["reasonCode"] == "ENTRY_RIDER_IDENTITY_MISMATCH"
    assert summary["results"][0]["reviewRoute"] == "RIDER_OR_CLASS_EVIDENCE_REVIEW"
    def fail_primary(*args):
        try:
            raise ValueError("Robots rules prohibit this page")
        except ValueError as exc:
            raise SourceStageError("PRIMARY_NETKEIRIN") from exc
    source_hold = process(records, [], start, start, collect_fn=fail_primary,
                          apply_fn=pretend_apply)
    assert source_hold["results"][0]["sourceStage"] == "PRIMARY_NETKEIRIN"
    assert source_hold["results"][0]["reasonCode"] == "SOURCE_ROBOTS_DISALLOWED"
    def fail_secondary(*args):
        try:
            raise ValueError("Exactly one complete target-race result table required")
        except ValueError as exc:
            raise SourceStageError("SECONDARY_BOTH_UNAVAILABLE") from exc
    source_hold = process(records, [], start, start, collect_fn=fail_secondary,
                          apply_fn=pretend_apply)
    assert source_hold["results"][0]["sourceStage"] == "SECONDARY_BOTH_UNAVAILABLE"
    assert source_hold["results"][0]["reasonCode"] == "SOURCE_INCOMPLETE_OR_AMBIGUOUS_TABLE"
    assert classify_result_hold(ValueError("Rider class conflicts with requested race class"), "COLLECT_COMPARE") == "SOURCE_RIDER_CLASS_MISMATCH"
    assert classify_result_hold(ValueError("Unexpected Sheet response"), "SHEETS_DRY_RUN") == "SHEETS_OTHER_ERROR"
    assert eligible_races(records, [[""] * 14 + ["2026-11-23|26|1"]], start, start) == []
    partial_rows = [list(x) + [""] * (15 - len(x)) for x in records[:3]]
    for row in partial_rows:
        row[14] = "2026-11-23|26|1"
    flags = partial_existing_results(records, partial_rows, start, start)
    assert len(flags) == 1 and flags[0]["expectedCars"] == 7
    assert flags[0]["storedRows"] == 3
    assert flags[0]["missingCarNumbers"] == ["4", "5", "6", "7"]
    assert flags[0]["duplicateCarNumbers"] == []
    assert flags[0]["unexpectedCarNumbers"] == []
    assert partial_existing_results(records, partial_rows + partial_rows, start, start)[0]["duplicateCarNumbers"] == ["1", "2", "3"]
    assert partial_existing_results(records, partial_rows + partial_rows, start, start)[0]["storedRows"] == 6
    full_rows = [list(x) + [""] * (15 - len(x)) for x in records]
    for row in full_rows:
        row[14] = "2026-11-23|26|1"
    assert partial_existing_results(records, full_rows, start, start) == []
    # Partial result completion writes only proven missing rider rows.
    preexisting = [list(row) + [""] * (15 - len(row)) for row in records[:3]]
    for i, row in enumerate(preexisting):
        row[9] = str(i + 1)
        row[10] = "差" if i == 0 else ""
        row[14] = day + "|26|1"
    complete_candidate = candidate(day+"|26|1", records, collect_fn=lambda *a: actual)
    only_missing = safe_missing_result_payload(complete_candidate, preexisting, records)
    assert [x["number"] for x in only_missing["results"]] == [4, 5, 6, 7]
    partial_calls = []
    def partial_apply(data, dry_run=True, *, expected_new=None):
        partial_calls.append((dry_run, len(data["results"])))
        return {"summary": {"entries": {"new": 0, "changed": 0},
                            "results": {"new": len(data["results"]), "changed": 0}},
                "verifiedNew": expected_new}
    repaired = process(records, preexisting, start, start, collect_fn=lambda *a: actual,
                       apply_fn=partial_apply)
    assert repaired["eligibleTotal"] == 1 and repaired["eligibleExamined"] == 1
    assert repaired["results"][0]["partialCompleted"] is True
    assert repaired["results"][0]["cars"] == 4 and partial_calls == [(True, 4)]
    preexisting[1][9] = "7"  # already-recorded finish conflicts with source
    partial_calls.clear()
    held = process(records, preexisting, start, start, collect_fn=lambda *a: actual,
                   apply_fn=partial_apply)
    assert held["savedCount"] == 0 and partial_calls == []
    assert held["results"][0]["status"] == "SOURCE_OR_IDENTITY_REVIEW_NO_WRITE"
    # Complete car-number coverage alone must not conceal wrong rider identity.
    wrong_rider = [list(row) for row in full_rows]
    wrong_rider[2][6] = "別人"
    mismatch = partial_existing_results(records, wrong_rider, start, start)
    assert len(mismatch) == 1 and mismatch[0]["identityMismatchCars"] == ["3"]
    wrong_track = [list(row) for row in full_rows]
    wrong_track[0][2] = "別競輪場"
    assert partial_existing_results(records, wrong_track, start, start)[0]["identityMismatchCars"] == ["1"]
    # Unknown write outcome stops subsequent appends; source-only failures
    # remain independent. Exercise two eligible races with synthetic payloads.
    from unittest.mock import patch
    from upsert_daily_sheets import DailyWriteUnconfirmed
    second_records = [list(row) for row in records]
    for row in second_records:
        row[3] = "2"
    attempts = []
    def uncertain_apply(data, dry_run=True, *, expected_new=None):
        attempts.append(dry_run)
        if not dry_run:
            raise DailyWriteUnconfirmed("Automatic append re-read unconfirmed; re-read before retry")
        return {"summary": {"entries": {"new": 0, "changed": 0},
                            "results": {"new": 7, "changed": 0}}}
    with patch.dict(globals(), {"verify_approved_editor": lambda: None,
                                "candidate": lambda *args, **kwargs: complete_candidate}):
        uncertain = process(records + second_records, [], start, start,
                            write=True, apply_fn=uncertain_apply, limit=2)
    assert uncertain["eligibleDueTotal"] == 2
    assert uncertain["eligibleExamined"] == 1 and uncertain["eligibleDeferred"] == 1
    assert uncertain["savedCount"] == 0 and uncertain["writeUnconfirmedCount"] == 1
    assert uncertain["stoppedAfterUnconfirmedWrite"] and not uncertain["timeBudgetExceeded"]
    assert uncertain["results"][0]["status"] == "SHEETS_APPLY_UNCONFIRMED"
    assert attempts == [True, False]
    print("SELF_TEST_OK: uncertain result append stops later writes")
    # Explicit batch mode still supplies one race at a time to the existing writer.
    batch_writer = Mock(return_value={"summary": {"entries": {"new": 0, "changed": 0},
                        "results": {"new": 7, "changed": 0}},
                        "verifiedNew": {"entries": 0, "results": 7}})
    with patch.dict(globals(), {"verify_approved_editor": lambda: None,
                                "candidate": lambda *args, **kwargs: complete_candidate}):
        batch = process(records + second_records, [], start, start,
                        write=True, apply_fn=batch_writer, limit=2,
                        v2_append_guard=guard, v2_batch=True)
    assert batch["savedCount"] == 2
    assert all(r["v2SaveVerification"] == "VERIFIED_SAVED" for r in batch["results"])
    assert [c.kwargs.get("append_guard") for c in batch_writer.call_args_list] == [None, guard, None, guard]
    # No subsequent race may be written following an unconfirmed V2 append.
    batch_writer.reset_mock()
    batch_writer.side_effect = [batch_writer.return_value, DailyWriteUnconfirmed("synthetic unknown")]
    with patch.dict(globals(), {"verify_approved_editor": lambda: None,
                                "candidate": lambda *args, **kwargs: complete_candidate}):
        batch = process(records + second_records, [], start, start,
                        write=True, apply_fn=batch_writer, limit=2,
                        v2_append_guard=guard, v2_batch=True)
    assert batch["writeUnconfirmedCount"] == 1 and batch["eligibleExamined"] == 1
    assert batch["eligibleDeferred"] == 1 and batch_writer.call_count == 2
    assert batch_writer.call_args.kwargs["append_guard"] is guard
    # Keep partial completion on its existing validation path, without V2 claims.
    preexisting[1][9] = "2"
    partial_writer = Mock(return_value={"summary": {"entries": {"new": 0, "changed": 0},
                          "results": {"new": 4, "changed": 0}},
                          "verifiedNew": {"entries": 0, "results": 4}})
    with patch.dict(globals(), {"verify_approved_editor": lambda: None,
                                "candidate": lambda *args, **kwargs: complete_candidate}):
        partial = process(records, preexisting, start, start, write=True,
                          apply_fn=partial_writer, limit=2, v2_append_guard=guard, v2_batch=True)
    assert partial["savedCount"] == 1
    assert partial["results"][0]["v2SaveVerification"] == "NOT_RUN"
    assert "append_guard" not in partial_writer.call_args.kwargs
    for invalid in ({"write": False, "v2_append_guard": guard},
                    {"write": True, "v2_append_guard": None},
                    {"write": True, "v2_append_guard": guard, "target_race_key": day+"|26|1"}):
        try:
            process(records, [], start, start, v2_batch=True, **invalid)
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid V2 batch accepted")
    # Migration acceptance is not a backlog repair: an existing partial
    # result cannot trigger collection, even if it is otherwise eligible.
    held_collect, held_writer = Mock(), Mock()
    migration_today = start + timedelta(days=1)
    migration_now = datetime.combine(migration_today, datetime.min.time(), tzinfo=JST)
    migration_cache = {"schema": "ki-daily-start-times-v1", "races": {}}
    migration = process(records, preexisting, start, migration_today,
                        write=True, collect_fn=held_collect, apply_fn=held_writer,
                        limit=1, v2_append_guard=guard, v2_batch=True,
                        now=migration_now, start_times=migration_cache,
                        migration_acceptance=True)
    assert migration["migrationAcceptance"] and migration["partialExistingCount"] == 1
    assert migration["eligibleExamined"] == 0 and migration["savedCount"] == 0
    assert migration["selectionDiagnostics"]["partialRepairExcludedCount"] == 1
    assert migration["selectionDiagnostics"]["selectedKeys"] == []
    held_collect.assert_not_called()
    held_writer.assert_not_called()
    batch_writer.reset_mock(side_effect=True)
    with patch.dict(globals(), {"verify_approved_editor": lambda: None,
                                "candidate": lambda *args, **kwargs: complete_candidate}):
        migration = process(records + second_records, [], start, migration_today,
                            write=True, apply_fn=batch_writer, limit=1,
                            v2_append_guard=guard, v2_batch=True,
                            now=migration_now, start_times=migration_cache,
                            migration_acceptance=True)
    assert migration["eligibleExamined"] == 1 and migration["savedCount"] == 1
    assert migration["eligibleDeferred"] == 1 and batch_writer.call_count == 2
    selection = migration["selectionDiagnostics"]
    assert len(selection["selectedKeys"]) == 1
    assert selection["notSelectedCount"] == 1 and len(selection["notSelectedSample"]) == 1
    assert selection["selectedNotExaminedKeys"] == []
    assert set(selection["selectedKeys"]).isdisjoint(selection["notSelectedSample"])
    assert migration["entryEligibility"]["eligibleNew"] == 2
    print("P0_RESULT_SELECTION_DIAGNOSTICS_OK: unchanged eligibility and bounded selection evidence")
    assert migration["results"][0]["v2SaveVerification"] == "VERIFIED_SAVED"
    migration_options = dict(write=True, limit=1, max_seconds=720,
                             v2_append_guard=guard, v2_batch=True,
                             migration_acceptance=True, now=migration_now,
                             start_times=migration_cache, collect_fn=held_collect,
                             apply_fn=held_writer)
    for bad_start, bad_end, overrides in (
            (start, migration_today, {"limit": 2}),
            (start-timedelta(days=7), migration_today, {}),
            (start-timedelta(days=1), start, {}),
            (migration_today, migration_today+timedelta(days=1), {}),
            (start, migration_today, {"max_seconds": 721}),
            (start, migration_today, {"start_times": None}),
            (start, migration_today, {"start_times": {}}),
            (start, migration_today, {"now": migration_now.replace(tzinfo=None)})):
        try:
            process(records, [], bad_start, bad_end, **{**migration_options, **overrides})
        except ValueError:
            pass
        else:
            raise AssertionError("Unbounded migration acceptance allowed")
    held_collect.assert_not_called()
    held_writer.assert_not_called()
    # Missing start-time evidence must withhold today's full-field entry,
    # even if the same candidate would otherwise be eligible.
    today_records = [[migration_today.isoformat(), *row[1:]] for row in records]
    withheld = process(today_records, [], start, migration_today, **migration_options)
    assert withheld["eligibleTotal"] == 1 and withheld["notYetDueCount"] == 1
    assert withheld["eligibleExamined"] == withheld["savedCount"] == 0
    held_collect.assert_not_called()
    held_writer.assert_not_called()
    print("P0_MIGRATION_ACCEPTANCE_BOUND_OK: one full-new race, no partial repair; JST date, start-time evidence and time budget guarded")
    print("SELF_TEST_OK: guarded V2 batch, stop on uncertainty, legacy partial completion")
    # Repeated source failures at the start of the backlog must not starve later races.
    rotation = [(f"race-{i}", []) for i in range(13)]
    day0 = datetime(2026, 11, 23, 7, 10, tzinfo=JST)
    batches = [select_rotating_races(rotation, 4, day0.replace(hour=h))
               for h in (0, 7, 12, 17, 22)]
    assert all(1 <= len(batch) <= 4 for batch in batches)
    assert len({k for batch in batches for k, _ in batch}) == 13
    overnight = day0.replace(hour=0)
    # Five distinct slot indices are observable only with >=5 candidate blocks.
    five_blocks = [(f"race-{i}", []) for i in range(20)]
    assert len({tuple(k for k, _ in select_rotating_races(five_blocks, 4,
               overnight.replace(hour=h))) for h in (0, 7, 12, 17, 22)}) == 5
    # For a twelve-race batch, verify all five JST windows
    # eventually cover every candidate even when the backlog spans days.
    for count in (12, 13, 48, 49, 80):
        candidates = [(f"race-{i}", []) for i in range(count)]
        covered = set()
        for offset in range(6):
            for hour in (0, 7, 12, 17, 22):
                moment = (day0 + timedelta(days=offset)).replace(hour=hour)
                covered.update(key for key, _ in select_rotating_races(candidates, 12, moment))
        assert covered == {key for key, _ in candidates}, count
    assert select_rotating_races([], 4) == []
    # A large older backlog cannot take all slots from the latest two dates.
    recent_pool = [(f"2026-11-{day}|{track:02d}|1", [])
                   for day in (22, 23) for track in range(1, 24)]
    older_pool = [(f"2026-11-21|{track:02d}|1", []) for track in range(1, 80)]
    seen = set()
    for hour in (0, 7, 12, 17, 22):
        batch = select_daily_races(older_pool + recent_pool, 48, day0.replace(hour=hour))
        assert len(set(key for key, _ in batch)) == 48
        assert sum(race in recent_pool for race in batch) == 36
        assert batch[0] in recent_pool and batch[1] in older_pool
        seen.update(key for key, rows in batch if (key, rows) in recent_pool)
    assert seen == {key for key, _ in recent_pool}
    assert len(select_daily_races(older_pool + recent_pool[:3], 48, day0)) == 48
    assert len(select_daily_races(older_pool[:3] + recent_pool, 48, day0)) == 48
    assert select_daily_races(older_pool + recent_pool, 1, day0)[0] in recent_pool
    assert select_daily_races(older_pool, 48, day0) == select_rotating_races(older_pool, 48, day0)
    targeted = process(records, [], start, start, collect_fn=lambda *a: actual,
                       apply_fn=pretend_apply, target_race_key=day+"|26|1")
    assert targeted["eligibleExamined"] == 1 and targeted["results"][0]["raceKey"] == day+"|26|1"
    try:
        process(records, [], start, start, collect_fn=lambda *a: actual,
                apply_fn=pretend_apply, target_race_key=day+"|61|1")
    except ValueError as err:
        assert "not eligible" in str(err)
    else:
        raise AssertionError("Requested race not in stored entries was attempted")
    exhausted = process(records, [], start, start, collect_fn=lambda *a: actual,
                        apply_fn=pretend_apply, max_seconds=60,
                        monotonic_fn=iter((0, 61)).__next__)
    assert exhausted["eligibleExamined"] == 0 and exhausted["eligibleDeferred"] == 1
    assert exhausted["timeBudgetExceeded"] and exhausted["savedCount"] == 0
    # A non-tautological regression for the midnight/07:10 rotation boundary.
    assert [k for k, _ in select_rotating_races(rotation, 4,
           day0.replace(hour=0))] == ["race-12"]
    assert [k for k, _ in select_rotating_races(rotation, 4,
           day0)] == ["race-0", "race-1", "race-2", "race-3"]
    print("SELF_TEST_OK: one/two-source result intake, identity and conflict guards")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--self-test", action="store_true")
    p.add_argument("--parse-exact-retry-message", action="store_true", help="Offline validation of one past-race commit selector from stdin")
    p.add_argument("--apply", action="store_true")
    p.add_argument("--v2-batch", action="store_true", help="Guard each new complete race in the existing scheduled batch")
    p.add_argument("--migration-acceptance", action="store_true", help="Only one full-new V2 race within today/yesterday; no partial repair")
    p.add_argument("--date", help="Optional exact event date YYYY-MM-DD")
    p.add_argument("--track-code", help="Exact track code, only with --date and --race")
    p.add_argument("--race", type=int, help="Exact 1..12 race, only with --date and --track-code")
    p.add_argument("--max-races", type=int, default=4)
    p.add_argument("--max-seconds", type=int, default=720)
    p.add_argument("--lookback-days", type=int, default=7,
                   help="Include current date and this many previous event dates (1..14)")
    args = p.parse_args()
    if args.parse_exact_retry_message:
        if len(sys.argv) != 2:
            raise ValueError("Exact retry selector validation must run alone")
        print(parse_exact_retry_message(sys.stdin.read(), datetime.now(JST).date()))
        return
    if args.self_test:
        self_test()
        return
    if not 1 <= args.lookback_days <= 14:
        raise ValueError("lookback-days must be 1..14")
    today = datetime.now(JST).date()
    if args.date:
        fixed = datetime.strptime(args.date, "%Y-%m-%d").date()
        if fixed > today:
            raise ValueError("Cannot collect future results")
        start = end = fixed
    else:
        start, end = today - timedelta(days=args.lookback_days), today
    if bool(args.track_code) != (args.race is not None):
        raise ValueError("Both --track-code and --race are required for exact retry")
    if args.track_code and (not args.date or not re.fullmatch(r"\d{2}", args.track_code)
                            or not 1 <= int(args.track_code) <= 99
                            or not 1 <= args.race <= 12):
        raise ValueError("Invalid exact result race selector")
    target = f"{args.date}|{args.track_code}|{args.race}" if args.track_code else None
    if args.v2_batch and (not args.apply or args.date or target is not None):
        raise ValueError("V2 batch requires untargeted apply")
    if args.migration_acceptance and (not args.v2_batch or args.max_races != 1 or
                                      args.lookback_days != 1 or not 60 <= args.max_seconds <= 720):
        raise ValueError("Migration acceptance requires V2 batch, max-races 1, lookback-days 1 and 60..720 seconds")
    entries, results = read_existing()
    guard = None
    if args.apply and (args.v2_batch or (target is not None and args.max_races == 1)):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v2"))
        from sport_adapter import prepare_append_check
        guard = prepare_append_check
    report = process(entries, results, start, end, limit=args.max_races,
                     write=args.apply, max_seconds=args.max_seconds,
                     start_times=load_start_time_cache(), target_race_key=target,
                     v2_append_guard=guard, v2_batch=args.v2_batch,
                     migration_acceptance=args.migration_acceptance)
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        if "--self-test" in sys.argv:
            import traceback
            traceback.print_exc()
        else:
            print("DAILY_RESULT_ABORT: " + type(exc).__name__, file=sys.stderr)
        sys.exit(1)

# P0 recovery: select the next complete stored entry group, 2026-12-14|28|4.
