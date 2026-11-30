#!/usr/bin/env python3
"""Test held direct observations against the publication schema without exporting feeds."""
import argparse
from collections import Counter
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from collect_kdreams_result import validate_entry_url, validate_url
from collect_lotoplace_result import grade_matches
from compare_race_results import normalized_name, normalized_prefecture, normalized_results

RESULTS = "verified-results-feed-v1.json"
RIDERS = "verified-rider-results-feed-v1.json"
JST = ZoneInfo("Asia/Tokyo")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def candidate(row, columns, *, accepted=False):
    expected_status = ("PASS_DIRECT_NO_V99_V100", "V4正式受入") if accepted else ("HOLD", "受入未実施")
    if len(row) != 21 or tuple(row[16:18]) != expected_status:
        raise ValueError("Direct evidence status does not match the requested mode")
    evidence, stamp, _, key, day, track, code, race, entry_url = row[:9]
    original_id = "DIRECT-KDREAMS-" + key.replace("-", "").replace("|", "-")
    expected_id = "ACCEPTED-" + original_id if accepted else original_id
    if evidence != expected_id or (accepted and row[19] != original_id):
        raise ValueError("Direct evidence ID does not match the race key or original evidence")
    roster, proof, observation = map(json.loads, (row[9], row[11], row[12]))
    meta = observation["race"]
    url = row[10]
    if ((meta["date"], meta["track"], meta["trackCode"], str(meta["race"])) != (day, track, code, race)
            or key != f"{day}|{code}|{race}" or key != proof["raceKey"]
            or url != observation["sourceUrl"] or entry_url != proof["entryUrl"]
            or proof["entryUse"] != "identity_only"):
        raise ValueError("Direct evidence identity or source mismatch")
    validate_url(url, day, code, track, race)
    validate_entry_url(entry_url, url)
    result_at, entry_at = map(datetime.fromisoformat, (stamp, proof["entryObservedAt"]))
    if (result_at.tzinfo is None or entry_at.tzinfo is None or result_at < entry_at
            or result_at.astimezone(JST).date().isoformat() < day
            or any(not re.fullmatch(r"[0-9a-f]{64}", proof[name])
                   for name in ("entryHtmlTextSha256", "resultHtmlTextSha256"))):
        raise ValueError("Invalid direct evidence timestamp or digest")

    size = meta["expectedCars"]
    results = normalized_results(observation, size)
    entries = {x["number"]: x for x in roster}
    if (size not in (7, 9) or len(roster) != size or set(entries) != set(results)
            or proof["matchedCars"] != size or row[13] != f"{size}/{size}"):
        raise ValueError("Incomplete direct evidence field")
    grades = {"A1A2": "A1/A2", "A1": "A1/A2", "A2": "A1/A2", "A3": "A3",
              "S": "S級", "S1": "S級", "S2": "S級", "SS": "S級",
              "L1": "ガールズ", "L2": "ガールズ"}
    class_name = meta["className"]
    grade = grades[class_name]
    rider_rows = []
    for number, result in results.items():
        entry = entries[number]
        if ((normalized_name(entry["name"]), normalized_prefecture(entry["prefecture"]), entry["period"])
                != (result["name"], result["prefecture"], result["period"])
                or not grade_matches(entry["grade"], class_name)
                or entry["absent"] and result["exception"] != "欠車"):
            raise ValueError("Racecard and result rider mismatch")
        fields = dict(name=result["name"], prefecture=result["prefecture"], period=result["period"],
                      date=day, track=track, trackCode=code, race=int(race), finishRaw=result["finish"],
                      number=number, riderClass=entry["grade"], winningMethod=result["method"], sourceUrl=url,
                      startBackRaw="", lastLapRaw="", marginRaw="", exceptionRaw=result["exception"])
        rider_rows.append([fields[column] for column in columns])
    winners = [r for r in results.values() if r["finish"] == "1"]
    if (not winners or any(r["method"] not in {"差", "捲", "逃"} for r in winners)
            or any(r["method"] not in {"", "差", "捲", "逃", "ク"} for r in results.values())):
        raise ValueError("Unsupported direct result decision")
    retrieved = result_at.astimezone(JST).date().isoformat()
    # The preview CLI writes these records only inside a disposable directory.
    return {
        "key": key, "date": day, "track": track, "race": int(race), "track_code": code,
        "className": class_name, "grade": grade, "size": size, "verifiedDate": retrieved,
        "non_numeric": sum(not r["finish"].isdigit() for r in results.values()),
        "officialVerification": {
            "status": "verified", "source": url, "method": "kdreams_single_source_verified",
            "matchingSources": [url],
            "fields": ["finish", "number", "name", "prefecture", "period", "riderClass", "winningMethod", "exception"],
            "sourceProof": {"kind": "live_html", "retrievedDate": retrieved, "evidenceRef": evidence},
        },
    }, rider_rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path, help="JSON array of reread evidence ledger rows A:U")
    parser.add_argument("--base", type=Path, default=ROOT, help="Checkout containing current public feeds")
    args = parser.parse_args()
    evidence_bytes = args.evidence.read_bytes()
    held = json.loads(evidence_bytes.decode("utf-8"))
    if not isinstance(held, list) or not held:
        raise ValueError("Provide at least one held evidence row")
    publication_check = ["node", str(ROOT / "tools/check_publication_completeness.cjs")]
    context_feeds = ("verified-rider-ids-feed-v1.json", "verified-line-snapshots-feed-v1.json",
                     "comparison-races-v1.json")
    base_feeds = (RESULTS, RIDERS, *context_feeds)
    with TemporaryDirectory(prefix="keirin-direct-preview-") as scratch:
        stage = Path(scratch)
        for name in base_feeds:
            shutil.copyfile(args.base / name, stage / name)
        # Validate and read the same local snapshot even if the source checkout changes.
        subprocess.run(publication_check, cwd=stage, check=True)
        base_digests = {name: sha256((stage / name).read_bytes()).hexdigest()
                        for name in base_feeds}
        official, riders = (load(stage / name) for name in (RESULTS, RIDERS))
        keys = {r["key"] for r in official["races"]}
        additions = []
        for row in held:
            race, rows = candidate(row, riders["columns"])
            if race["key"] in keys:
                raise ValueError("Duplicate requested or already published race key")
            keys.add(race["key"])
            additions.append((race, rows))
            official["races"].append(race)
            riders["rows"].extend(rows)
        count, row_count = len(official["races"]), len(riders["rows"])
        name, pref, period = (riders["columns"].index(k) for k in ("name", "prefecture", "period"))
        identities = {(re.sub(r"\s+", "", str(r[name])), r[pref], r[period]) for r in riders["rows"]}
        official["summary"].update(races=count, rider_rows=row_count, by_grade=dict(Counter(r["grade"] for r in official["races"])))
        riders["summary"].update(races=count, rows=row_count, riders=len(identities))
        latest_day = max(r["date"] for r in official["races"])
        official["latest_race_date"] = latest_day
        riders["latestEventDate"] = latest_day
        for name, data in ((RESULTS, official), (RIDERS, riders)):
            (stage / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        subprocess.run(publication_check, cwd=stage, check=True)
        preview_digests = {name: sha256((stage / name).read_bytes()).hexdigest()
                           for name in (RESULTS, RIDERS)}
    print(json.dumps({"race_keys": [race["key"] for race, _ in additions],
                      "rider_rows": sum(len(rows) for _, rows in additions),
                      "evidence_sha256": sha256(evidence_bytes).hexdigest(),
                      "base_sha256": base_digests, "preview_sha256": preview_digests,
                      "published": False, "accepted": False}, ensure_ascii=False))


if __name__ == "__main__":
    main()
