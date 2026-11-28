"""Offline candidate integration; no network or production writes."""
import hashlib
import tempfile
from pathlib import Path
from collect_kdreams_historical import parse_historical_html
from compare_race_results import normalized_results

def parse_saved(root, spec, proof):
    digest=proof["sha256"]
    if len(digest)!=64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError("INVALID_DIGEST")
    if proof["formalPass"] is not False or proof["sourceUrl"]!=spec["url"] or proof["evidenceFile"]!=digest+".html" or not proof["retrievedAt"]:
        raise ValueError("INVALID_PROOF")
    raw=(Path(root)/(digest+".html")).read_bytes()
    if not raw or hashlib.sha256(raw).hexdigest()!=digest:
        raise ValueError("EVIDENCE_MISMATCH")
    result=parse_historical_html(raw,**spec)
    obs=result["observation"]
    expected=dict(date=spec["day"],trackCode=str(spec["code"]).zfill(2),track=spec["track"],race=int(spec["race"]),className=spec["grade"],expectedCars=spec["cars"])
    if result["verificationState"]!="SOURCE_OBSERVED_NOT_FORMAL_PASS" or obs["race"]!=expected or obs["sourceUrl"]!=spec["url"] or result["sourceProof"]["sourceUrl"]!=spec["url"]:
        raise ValueError("IDENTITY_MISMATCH")
    normalized_results(obs,spec["cars"])
    return dict(formalPass=False,observation=obs)

def main():
    for cars,grade in ((7,"L1"),(9,"S1")):
        spec=dict(url="https://keirin.kdreams.jp/tamano/racedetail/6120261123010001/?pageType=showResult",day="2026-11-23",code="61",track="玉野",race=1,grade=grade,cars=cars)
        def table(headers,rows):
            return "<table><tr>"+"".join("<th>"+x+"</th>" for x in headers)+"</tr>"+"".join("<tr>"+"".join("<td>"+str(x)+"</td>" for x in row)+"</tr>" for row in rows)+"</table>"
        raw=("<html><head><title>玉野競輪 1R 2026年11月23日</title></head><body>"+table(["車番","選手名 府県/年齢/期別","級班","直近4ヶ月の成績"],[(i,f"選手{i} 埼玉/30/90",grade,"") for i in range(1,cars+1)])+table(["着順","車番","選手名","決まり手"],[(i,i,f"選手{i}","差" if i==1 else "") for i in range(1,cars+1)])+"</body></html>").encode("utf-8")
        digest=hashlib.sha256(raw).hexdigest()
        proof=dict(sha256=digest,evidenceFile=digest+".html",sourceUrl=spec["url"],retrievedAt="2026-11-28T00:00:00Z",formalPass=False)
        with tempfile.TemporaryDirectory() as root:
            path=Path(root,proof["evidenceFile"])
            path.write_bytes(raw)
            result=parse_saved(root,spec,proof)
            assert result["formalPass"] is False
            assert len(result["observation"]["results"])==cars
            path.write_bytes(raw+b"tampered")
            try:
                parse_saved(root,spec,proof)
            except ValueError as exc:
                assert str(exc)=="EVIDENCE_MISMATCH"
            else:
                raise AssertionError("Tampered evidence accepted")
            print(f"OFFLINE_INTEGRATION_OK {cars} cars; synthetic fixture only")
if __name__=="__main__":
    main()
