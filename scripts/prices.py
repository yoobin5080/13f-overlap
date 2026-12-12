"""주가 수집 + 추정 매입 구간 계산.

data/holdings.json 을 읽어 다음을 data/prices.json 으로 저장한다.
  - last / lastDate : 최근 종가
  - win[전분기말_분기말] : 그 분기 동안의 거래량 가중 평균가(vwap), 최저가(lo), 최고가(hi)

대상 종목: 활성(최신) 투자자 중 2명 이상이 보유했거나, 이번 분기에 수량을 늘린 사람이 있는 종목.
주가 출처: Yahoo Finance 공개 차트 주소 (비공식이라 막히면 해당 종목은 건너뛴다).
추정치일 뿐이며 실제 매입가와 다르다.
"""
import json
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
UA = "13f-tracker personal-use"  # 개인정보를 담지 않는 일반 이름


def d2ts(s):
    return int(datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp())


def fetch_chart(ticker, p1, p2):
    sym = ticker.replace("/", "-")
    url = (
        f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}"
        f"?period1={p1}&period2={p2}&interval=1d"
    )
    for i in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as r:
                res = json.load(r)["chart"]["result"]
            return res[0] if res else None
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            time.sleep(3 * (i + 1))
        except Exception:
            time.sleep(3)
    return None


def main():
    d = json.loads((DATA.parent / "docs" / "data" / "holdings.json").read_text(encoding="utf-8"))
    sec, invs = d["securities"], [i for i in d["investors"] if not i["stale"]]

    holders, increased, windows = Counter(), set(), set()
    for inv in invs:
        if inv["prevPeriod"]:
            windows.add((inv["prevPeriod"], inv["period"]))
        for c, (sh, _v) in inv["holdings"].items():
            holders[c] += 1
            prev = inv["prev"].get(c)
            if inv["prevPeriod"] and (prev is None or sh > prev[0]):
                increased.add(c)

    want = sorted(
        {c for c, n in holders.items() if n >= 2} | increased,
        key=lambda c: -holders[c],
    )
    want = [c for c in want if sec[c]["t"]]
    print(f"대상 종목 {len(want)}개, 분기 구간 {sorted(windows)}", flush=True)

    start = min([w[0] for w in windows] or [datetime.now().date().isoformat()])
    p1 = d2ts(start) - 5 * 86400
    p2 = int(datetime.now(timezone.utc).timestamp()) + 86400

    out, miss = {}, 0
    for n, c in enumerate(want, 1):
        t = sec[c]["t"]
        res = fetch_chart(t, p1, p2)
        time.sleep(0.25)
        if not res or not res.get("timestamp"):
            miss += 1
            continue
        q = res["indicators"]["quote"][0]
        rows = [
            (datetime.fromtimestamp(ts, timezone.utc).date().isoformat(), cl, hi, lo, vo)
            for ts, cl, hi, lo, vo in zip(res["timestamp"], q["close"], q["high"], q["low"], q["volume"])
            if cl is not None and hi is not None and lo is not None
        ]
        if not rows:
            miss += 1
            continue
        rec = {"last": round(rows[-1][1], 2), "lastDate": rows[-1][0], "win": {}}
        if len(rows) > 1:
            rec["prev"] = round(rows[-2][1], 2)  # 전일 종가 (일간 등락 계산용)
        for a, b in windows:
            seg = [r for r in rows if a < r[0] <= b]
            if not seg:
                continue
            vol = sum(r[4] or 0 for r in seg)
            vwap = (
                sum(r[1] * (r[4] or 0) for r in seg) / vol
                if vol
                else sum(r[1] for r in seg) / len(seg)
            )
            rec["win"][f"{a}_{b}"] = {
                "vwap": round(vwap, 2),
                "lo": round(min(r[3] for r in seg), 2),
                "hi": round(max(r[2] for r in seg), 2),
                "end": round(seg[-1][1], 2),  # 분기 말 종가 (분기 말 대비 등락 계산용)
            }
        out[t] = rec
        if n % 100 == 0:
            print(f"  {n}/{len(want)}", flush=True)

    if len(out) < 0.5 * len(want):  # 안전장치: 절반 넘게 실패하면 기존 주가 파일을 유지
        raise SystemExit(f"주가 수집 실패가 많아 중단합니다 ({len(out)}/{len(want)}개). 기존 데이터는 유지됩니다.")

    (DATA.parent / "docs" / "data" / "prices.json").write_text(
        json.dumps(
            {"generated": datetime.now(timezone.utc).isoformat(timespec="seconds"), "prices": out},
            separators=(",", ":"),
        ),
        encoding="utf-8",
    )
    print(f"완료: 주가 {len(out)}개 저장, 실패 {miss}개")


if __name__ == "__main__":
    main()
