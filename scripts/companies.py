"""종목 설명 데이터 만들기.

두 가지를 합쳐 docs/data/companies.json 으로 저장한다.
  1) 업종: SEC 회사 정보의 SIC 업종(sicDescription)을 한국어로 옮긴 것 (data/sic_ko.json)
     결과는 data/company_cache.json 에 저장해 이미 받은 종목은 다시 요청하지 않는다.
  2) 한 줄 설명: 사람이 쓴 한국어 설명 (data/company_desc.json). 주요 종목에만 있다.
SEC 공정 접근 규칙을 지키려고 초당 약 6회로 천천히 요청한다.
"""
import json
import os
import sys
import time
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
UA = (os.environ.get("SEC_USER_AGENT") or "13f-tracker personal-use").encode("ascii", "ignore").decode().strip() or "13f-tracker personal-use"


def get(url):
    for i in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception as e:
            if getattr(e, "code", None) == 404:
                return None
            time.sleep(3 * (i + 1))
    return None


def load(path, default):
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else default


def norm(t):
    return t.rstrip("*").replace("/", "-").replace(".", "-").upper()


def main():
    d = json.loads((ROOT / "docs" / "data" / "holdings.json").read_text(encoding="utf-8"))
    sec, invs = d["securities"], [i for i in d["investors"] if not i["stale"]]
    holders, increased = Counter(), set()
    for inv in invs:
        for c, (sh, _v) in inv["holdings"].items():
            holders[c] += 1
            prev = inv["prev"].get(c)
            if inv["prevPeriod"] and (prev is None or sh > prev[0]):
                increased.add(c)
    tickers = sorted({sec[c]["t"] for c in ({c for c, n in holders.items() if n >= 2} | increased) if sec[c]["t"]})

    cache_path = DATA / "company_cache.json"
    cache = load(cache_path, {})
    todo = [t for t in tickers if t not in cache]
    print(f"대상 {len(tickers)}개, 새로 조회 {len(todo)}개", flush=True)

    if todo:
        idx = get("https://www.sec.gov/files/company_tickers.json")
        if not idx:
            sys.exit("SEC 티커 목록을 받지 못했습니다. 기존 데이터는 유지됩니다.")
        cik_of = {norm(v["ticker"]): v["cik_str"] for v in idx.values()}
        for n, t in enumerate(todo, 1):
            cik = cik_of.get(norm(t))
            sub = get(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json") if cik else None
            time.sleep(0.17)
            cache[t] = {"sic": (sub or {}).get("sicDescription") or ""} if sub else {"sic": ""}
            if n % 100 == 0:
                print(f"  {n}/{len(todo)}", flush=True)
        cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")

    # SEC 업종 이름은 공백이 들쭉날쭉하므로 공백을 정리하고 대소문자를 무시해서 맞춘다
    key = lambda s: " ".join(s.split()).lower()
    sic_ko = {key(k): v for k, v in load(DATA / "sic_ko.json", {}).items()}
    sic_ko = type("M", (dict,), {"get": lambda self, k, d=None: dict.get(self, key(k), d), "__contains__": lambda self, k: dict.__contains__(self, key(k))})(sic_ko)
    desc = {}
    for p in sorted(DATA.glob("company_desc*.json")):  # company_desc.json, company_desc_2.json ... 를 모두 합친다
        desc.update(load(p, {}))
    out = {}
    for t in tickers:
        rec = {}
        sic = (cache.get(t) or {}).get("sic", "")
        if sic:
            rec["i"] = sic_ko.get(sic, sic)
        if desc.get(t):
            rec["d"] = desc[t]
        if rec:
            out[t] = rec
    for t, v in desc.items():  # 대상 밖이어도 직접 쓴 설명은 살린다
        out.setdefault(t, {"d": v})
    (ROOT / "docs" / "data" / "companies.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    missing = [s for s in {(cache.get(t) or {}).get("sic", "") for t in tickers} if s and s not in sic_ko]
    print(f"완료: {len(out)}개 저장, 번역 없는 업종 {len(missing)}개")


if __name__ == "__main__":
    main()
