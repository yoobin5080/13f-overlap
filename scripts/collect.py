"""SEC EDGAR 13F 수집기.

투자자별 최근 두 개 분기의 13F-HR을 내려받아 data/holdings.json 으로 만든다.
CUSIP -> 티커 변환은 OpenFIGI(무료)를 쓰고 결과는 data/ticker_cache.json 에 캐시한다.

환경 변수
  SEC_USER_AGENT   SEC 요청에 붙일 이름 (기본: "13f-tracker personal-use")
  OPENFIGI_KEY     있으면 OpenFIGI 속도 제한이 완화된다 (선택)
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
# 환경 변수 값에 BOM, 줄바꿈, 비ASCII 문자가 섞여도 HTTP 헤더로 안전하게 보내도록 정리한다.
UA = (os.environ.get("SEC_USER_AGENT") or "13f-tracker personal-use").encode("ascii", "ignore").decode().strip() or "13f-tracker personal-use"
FIGI_KEY = os.environ.get("OPENFIGI_KEY")
NASDAQ_CODES = {"UQ", "UW", "UR"}  # OpenFIGI exchCode: Nasdaq GS / GM / CM 계열


def http(url, data=None, headers=None, retries=4):
    h = {"User-Agent": UA, "Accept-Encoding": "identity"}
    h.update(headers or {})
    for i in range(retries):
        try:
            req = urllib.request.Request(url, data=data, headers=h)
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (429, 503) and i < retries - 1:
                time.sleep(5 * (i + 1))
                continue
            raise
        except (urllib.error.URLError, TimeoutError):
            if i < retries - 1:
                time.sleep(3)
                continue
            raise


def sec_json(url):
    time.sleep(0.15)  # SEC 한도(초당 10회) 아래로
    return json.loads(http(url))


def local(tag):
    return tag.rsplit("}", 1)[-1]


def latest_13f(cik, n=2):
    """최근 13F-HR 공시 n개 (기간 기준 중복 제거, 최신순)."""
    sub = sec_json(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
    rec = sub["filings"]["recent"]
    rows = []
    for i, form in enumerate(rec["form"]):
        if form == "13F-HR":
            rows.append(
                {
                    "acc": rec["accessionNumber"][i],
                    "filed": rec["filingDate"][i],
                    "period": rec["reportDate"][i],
                }
            )
    seen, out = set(), []
    for r in sorted(rows, key=lambda r: r["period"], reverse=True):
        if r["period"] not in seen:
            seen.add(r["period"])
            out.append(r)
    return sub["name"], out[:n]


def fetch_holdings(cik, acc):
    """한 공시의 보유 종목을 CUSIP 기준으로 합산해 반환."""
    base = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}"
    idx = sec_json(f"{base}/index.json")
    xmls = [
        it for it in idx["directory"]["item"]
        if it["name"].lower().endswith(".xml") and it["name"] != "primary_doc.xml"
    ]
    if not xmls:
        raise RuntimeError("infotable xml 없음")
    xmls.sort(key=lambda it: int(it.get("size") or 0), reverse=True)
    time.sleep(0.15)
    root = ET.fromstring(http(f"{base}/{xmls[0]['name']}"))

    out = {}
    for it in root.iter():
        if local(it.tag) != "infoTable":
            continue
        f = {local(c.tag): c for c in it}
        if "putCall" in f:  # 옵션은 제외
            continue
        sh = f.get("shrsOrPrnAmt")
        if sh is None:
            continue
        s = {local(c.tag): (c.text or "").strip() for c in sh}
        if s.get("sshPrnamtType") != "SH":  # 채권(PRN) 제외
            continue
        cusip = (f["cusip"].text or "").strip().upper()
        name = (f["nameOfIssuer"].text or "").strip()
        try:
            shares = int(float(s["sshPrnamt"]))
            value = int(float(f["value"].text))
        except (KeyError, ValueError, TypeError):
            continue
        cur = out.setdefault(cusip, {"name": name, "shares": 0, "value": 0})
        cur["shares"] += shares
        cur["value"] += value
    return out



def fix_value_units(snaps_by_key):
    """일부 운용사는 평가금액을 천 달러 단위로 낸다. 종목별 주당 가격 중앙값과 비교해 1000배 어긋난 공시를 보정한다.
    snaps_by_key: {(투자자id, 분기): holdings dict}  (holdings: cusip -> {shares, value})
    """
    from statistics import median
    per_cusip = {}
    for h in snaps_by_key.values():
        for c, v in h.items():
            if v["shares"] > 0 and v["value"] > 0:
                per_cusip.setdefault(c, []).append(v["value"] / v["shares"])
    consensus = {c: median(a) for c, a in per_cusip.items() if len(a) >= 3}
    fixed = []
    for key, h in snaps_by_key.items():
        ratios = [
            (v["value"] / v["shares"]) / consensus[c]
            for c, v in h.items()
            if c in consensus and v["shares"] > 0 and v["value"] > 0
        ]
        if len(ratios) < 3:
            continue
        r = median(ratios)
        if r < 0.01:  # 대략 1/1000
            for v in h.values():
                v["value"] *= 1000
            fixed.append(key)
    if fixed:
        print("천 달러 단위 보정:", ", ".join(f"{k[0]}@{k[1]}" for k in fixed), flush=True)

def load_json(path, default):
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else default


def figi_lookup(codes, id_type, batch, wait, headers, cache, label):
    """cache 값: dict=성공, None=이 방식 실패, False=CUSIP/CINS 모두 실패"""
    print(f"{label} 조회 {len(codes)}개 (배치 {batch})", flush=True)
    for i in range(0, len(codes), batch):
        chunk = codes[i : i + batch]
        body = json.dumps([{"idType": id_type, "idValue": c} for c in chunk]).encode()
        try:
            res = json.loads(http("https://api.openfigi.com/v3/mapping", data=body, headers=headers))
        except Exception as e:  # 실패한 배치는 캐시에 안 남기고 다음 실행 때 재시도
            print("  OpenFIGI 실패:", e, flush=True)
            time.sleep(10)
            continue
        for c, r in zip(chunk, res):
            hits = [d for d in r.get("data", []) if d.get("marketSector") == "Equity"]
            us = [d for d in hits if d.get("exchCode") in ({"US"} | NASDAQ_CODES | {"UN", "UA", "UP", "UB", "UC"})]
            pick = (us or hits or [None])[0]
            if pick is None:
                cache[c] = False if id_type == "ID_CINS" else None
            else:
                cache[c] = {
                    "t": pick.get("ticker"),
                    "n": pick.get("name"),
                    "x": "NASDAQ" if any(d.get("exchCode") in NASDAQ_CODES for d in us) else "OTHER",
                }
        if (i // batch) % 20 == 0:
            print(f"  {min(i + batch, len(codes))}/{len(codes)}", flush=True)
        time.sleep(wait)


def map_tickers(cusips, cache):
    """OpenFIGI로 아직 모르는 CUSIP의 티커를 찾아 cache에 채운다."""
    batch = 100 if FIGI_KEY else 10
    wait = 0.3 if FIGI_KEY else 2.6  # 키 없으면 분당 25회 제한
    headers = {"Content-Type": "application/json"}
    if FIGI_KEY:
        headers["X-OPENFIGI-APIKEY"] = FIGI_KEY
    todo = [c for c in sorted(cusips) if c not in cache]
    if todo:
        figi_lookup(todo, "ID_CUSIP", batch, wait, headers, cache, "CUSIP")
    # 해외 법인(G/H/N/L/T/Y...)은 CINS 코드라 따로 한 번 더 조회
    retry = [c for c in sorted(cusips) if cache.get(c, 0) is None and c[:1].isalpha()]
    if retry:
        figi_lookup(retry, "ID_CINS", batch, wait, headers, cache, "CINS")


STATE = DATA / "filings_state.json"  # 마지막으로 반영한 공시 번호(투자자별). 새 공시가 있는지 가볍게 확인하는 기준


def write_status(**kv):
    """docs/data/status.json 에 항목별 마지막 '성공' 시각을 합쳐 기록한다."""
    p = ROOT / "docs" / "data" / "status.json"
    cur = load_json(p, {})
    cur.update(kv)
    p.write_text(json.dumps(cur), encoding="utf-8")


def main():
    investors = load_json(DATA / "investors.json", [])
    only = set(sys.argv[1:])
    result, all_cusips, names = [], set(), {}
    collected = []  # (투자자, 공시이름, [스냅샷...])

    # 1단계: 투자자별 최근 공시 목록만 확인한다(요청 1번씩). 13F는 분기에 한 번만 바뀌므로 대부분 여기서 끝난다.
    meta, fp = {}, {}
    for inv in investors:
        if only and inv["id"] not in only:
            continue
        try:
            fname, filings = latest_13f(inv["cik"])
            meta[inv["id"]] = (fname, filings)
            fp[inv["id"]] = [f["acc"] for f in filings]
        except Exception as e:
            print(f"! {inv['id']} 공시 목록 확인 실패: {e}", flush=True)
    wanted = [i for i in investors if not only or i["id"] in only]
    if not only and len(meta) < 0.8 * len(wanted):
        sys.exit(f"공시 목록 확인 실패가 많아 중단합니다 ({len(meta)}/{len(wanted)}명). 기존 데이터는 유지됩니다.")
    state = load_json(STATE, {})
    target = ROOT / "docs" / "data" / "holdings.json"
    changed = [k for k, v in fp.items() if state.get(k) != v]
    if not only and not changed and target.exists() and not os.environ.get("FORCE_FULL"):
        write_status(holdings=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        print(f"새 공시 없음 ({len(meta)}명 확인). 원문 수집을 건너뜁니다.")
        return
    if changed:
        print(f"새 공시 {len(changed)}명: {', '.join(changed)}", flush=True)

    for inv in investors:
        if only and inv["id"] not in only:
            continue
        try:
            fname, filings = meta.get(inv["id"]) or latest_13f(inv["cik"])
            if not filings:
                print(f"- {inv['id']}: 13F 없음", flush=True)
                continue
            snaps = []
            for fl in filings:
                h = fetch_holdings(inv["cik"], fl["acc"])
                snaps.append({"period": fl["period"], "filed": fl["filed"], "holdings": h})
            collected.append((inv, fname, snaps))
            print(f"+ {inv['id']:14} {snaps[0]['period']} 종목 {len(snaps[0]['holdings']):4}개", flush=True)
        except Exception as e:
            print(f"! {inv['id']}: {e}", flush=True)

    # 안전장치: 일시적 차단 등으로 대부분 실패했다면 기존 데이터를 덮어쓰지 않고 중단한다.
    if not only and len(collected) < 0.8 * len(wanted):
        sys.exit(f"수집 실패가 많아 중단합니다 ({len(collected)}/{len(wanted)}명). 기존 데이터는 유지됩니다.")

    fix_value_units({(inv["id"], sn["period"]): sn["holdings"] for inv, _f, snaps in collected for sn in snaps})

    for inv, fname, snaps in collected:
        cur = snaps[0]
        prev = snaps[1] if len(snaps) > 1 else None
        for sn in snaps:
            for c, v in sn["holdings"].items():
                names.setdefault(c, v["name"])
                all_cusips.add(c)
        result.append(
            {
                **inv,
                "filer": fname,
                "stale": (datetime.now(timezone.utc).date() - datetime.fromisoformat(cur["period"]).date()).days > 200,
                "period": cur["period"],
                "filed": cur["filed"],
                "prevPeriod": prev["period"] if prev else None,
                "holdings": {c: [v["shares"], v["value"]] for c, v in cur["holdings"].items()},
                "prev": {c: [v["shares"], v["value"]] for c, v in prev["holdings"].items()} if prev else {},
            }
        )

    cache_path = DATA / "ticker_cache.json"
    cache = load_json(cache_path, {})
    map_tickers(all_cusips, cache)
    cache_path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")

    securities = {}
    for c in all_cusips:
        m = cache.get(c) or None
        securities[c] = {
            "t": m["t"] if m else None,
            "n": (m["n"] if m and m.get("n") else names[c]),
            "x": m["x"] if m else "OTHER",
        }

    out = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "securities": securities,
        "investors": result,
    }
    old = load_json(target, {})
    # 수집에 성공했다는 기록(화면의 "갱신" 날짜)과 반영한 공시 번호. 실패하면 여기까지 오지 못하므로 그대로 남는다.
    write_status(holdings=out["generated"])
    if not only:
        STATE.write_text(json.dumps({**state, **fp}, ensure_ascii=False, indent=0), encoding="utf-8")
    if old.get("securities") == securities and old.get("investors") == result:
        print("\n변경 없음: 기존 파일을 그대로 둡니다 (수집 성공 시각은 status.json에 기록).")
        return
    target.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    unmapped = sum(1 for s in securities.values() if not s["t"])
    print(f"\n완료: 투자자 {len(result)}명, 종목 {len(securities)}개 (티커 없음 {unmapped}개)")


if __name__ == "__main__":
    main()
