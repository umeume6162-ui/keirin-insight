"""One-time KEIRIN.JP public access check, never collects or stores races."""
import hashlib
import json
import re
from urllib.robotparser import RobotFileParser

from keirin_intake import classify_policy

HOST = "www.keirin.jp"
POLICY = "https://" + HOST + "/robots.txt"
TARGET = "https://" + HOST + "/pc/search"
AGENT = "RACE-INSIGHT-RI3/1.0"


def bounded_get(session, url, limit):
    with session.get(url, allow_redirects=False, timeout=(10, 20), stream=True) as response:
        result = {"http_status": response.status_code}
        if response.status_code != 200:
            return result, b""
        raw = bytearray()
        for chunk in response.iter_content(8192):
            raw.extend(chunk)
            if len(raw) > limit:
                raise RuntimeError("SOURCE_RESPONSE_LIMIT")
        result["content_type"] = response.headers.get("Content-Type", "").partition(";")[0].lower().strip()
        result["byte_count"] = len(raw)
        return result, bytes(raw)


def inspect(session):
    meta, raw = bounded_get(session, POLICY, 128000)
    report = {"provider":"KEIRIN.JP", "policy_url":POLICY, "public_page":TARGET,
              "race_requests":0, "writes":0, "storage_permission":"UNCONFIRMED",
              "publication_permission":"UNCONFIRMED"}
    if meta["http_status"] != 200:
        return {**report, **meta, "status":"POLICY_HTTP_STOP"}
    decision = classify_policy(raw, meta["content_type"])
    report.update(decision)
    if decision["status"] != "SOURCE_POLICY_GROUP_PRESENT":
        return report
    parser = RobotFileParser()
    parser.parse(raw.decode("utf-8-sig").splitlines())
    if not parser.can_fetch(AGENT, TARGET):
        return {**report, "status":"PUBLIC_PAGE_POLICY_DENIED"}
    # Only the published search landing page, no undocumented API or race requests.
    page, body = bounded_get(session, TARGET, 2000000)
    return {**report, "page_http_status":page["http_status"],
            "page_byte_count":len(body), "page_sha256":hashlib.sha256(body).hexdigest(),
            "status":"PUBLIC_LANDING_REACHABLE" if page["http_status"]==200 else "PUBLIC_LANDING_UNAVAILABLE"}


def self_test():
    from unittest.mock import Mock, patch
    session=Mock()
    with patch(__name__+".bounded_get",return_value=({"http_status":403},b"")) as get:
        assert inspect(session)["status"]=="POLICY_HTTP_STOP"
        assert get.call_count==1
    with patch(__name__+".bounded_get",return_value=({"http_status":200,"content_type":"text/html"},b"<html>blocked</html>")) as get:
        assert inspect(session)["status"]=="SOURCE_POLICY_NON_TEXT_OR_HTML"
        assert get.call_count==1
    with patch(__name__+".bounded_get",return_value=({"http_status":200,"content_type":"text/plain"},b"User-agent: *\nDisallow: /")) as get:
        assert inspect(session)["status"]=="PUBLIC_PAGE_POLICY_DENIED"
        assert get.call_count==1
    with patch(__name__+".bounded_get",side_effect=[
        ({"http_status":200,"content_type":"text/plain"},b"User-agent: *\nDisallow:"),
        ({"http_status":200},b"<html>public search</html>")]) as get:
        result=inspect(session)
        assert result["status"]=="PUBLIC_LANDING_REACHABLE"
        assert result["race_requests"]==result["writes"]==0
        assert result["storage_permission"]=="UNCONFIRMED"
        assert get.call_count==2
    print("RI3_OFFICIAL_SOURCE_PROBE_SELF_TEST_OK")


if __name__=="__main__":
    import sys
    if sys.argv[1:]==["--self-test"]:
        self_test()
    elif not sys.argv[1:]:
        import requests
        with requests.Session() as session:
            session.headers["User-Agent"]=AGENT
            try:
                result=inspect(session)
            except (requests.RequestException, RuntimeError) as exc:
                result={"provider":"KEIRIN.JP","status":"SOURCE_TRANSPORT_OR_LIMIT_STOP",
                        "error_type":type(exc).__name__,"race_requests":0,"writes":0}
        print(json.dumps(result,ensure_ascii=False,sort_keys=True))
        # A completed diagnostic is not collection success or authorization.
    else:
        raise SystemExit("unsupported argument")
