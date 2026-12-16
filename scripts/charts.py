"""종목별 차트 데이터 수집.

docs/data/prices.json 에 있는 종목마다 Yahoo에서 네 가지 구간을 받아
docs/data/charts/{첫글자}.json 으로 나눠 저장한다 (앱이 종목을 열 때 해당 파일만 읽는다).

  d1 : 최근 거래일 5분봉           (화면의 1일)
  w1 : 최근 5거래일 30분봉         (1주일)
  y1 : 1년 일봉                    (1개월, 3개월, 1년은 여기서 잘라 쓴다)
  y3 : 3년 주봉                    (3년)

저장 형식은 용량을 줄이기 위해 {"t0": 첫 시각, "dt": [간격...], "c": [종가...]} 이다.
"""
import json
import os
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python -I 로 실행해도 같은 폴더 모듈을 읽도록
import yahoo

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "data" / "charts"
SERIES = {"d1": ("1d", "5m"), "w1": ("5d", "30m"), "y1": ("1y", "1d"), "y3": ("3y", "1wk")}


def pack(res):
    ts, cl = res["timestamp"], res["indicators"]["quote"][0]["close"]
    pts = [(t, round(c, 2)) for t, c in zip(ts, cl) if c is not None]
    if len(pts) < 2:
        return None
    t = [p[0] for p in pts]
    return {"t0": t[0], "dt": [b - a for a, b in zip(t, t[1:])], "c": [p[1] for p in pts]}


def main():
    # 차트는 거래일당 한 번만 받는다: 그날 주가 갱신이 성공한 뒤에, 아직 그날 차트를 받지 않았을 때만 실행한다.
    st_path = ROOT / "docs" / "data" / "status.json"
    status = json.loads(st_path.read_text(encoding="utf-8")) if st_path.exists() else {}
    as_of = status.get("pricesAsOf", "")
    if not as_of:
        print("주가 갱신이 아직 성공하지 않아 차트 수집을 건너뜁니다.")
        return
    if status.get("chartsAsOf", "") >= as_of and not os.environ.get("FORCE_CHARTS"):
        print(f"이미 {as_of} 거래일 차트를 받았습니다. 건너뜁니다.")
        return
    prices = json.loads((ROOT / "docs" / "data" / "prices.json").read_text(encoding="utf-8"))["prices"]
    tickers = sorted(prices)
    limit = int(os.environ.get("CHARTS_LIMIT", "0") or 0)
    if limit:
        tickers = tickers[:limit]
    symcache = yahoo.load_cache()
    print(f"차트 대상 {len(tickers)}개", flush=True)

    shards, ok = {}, 0
    for n, t in enumerate(tickers, 1):
        sym = symcache.get(t) or t.replace("/", "-")
        rec = {}
        for key, (rng, itv) in SERIES.items():
            res = yahoo.chart(sym, rng=rng, interval=itv)
            time.sleep(0.2)
            p = pack(res) if res else None
            if p:
                rec[key] = p
        if rec:
            ok += 1
            k = t[0].upper() if t[0].isalpha() else "_"
            shards.setdefault(k, {})[t] = rec
        if n % 100 == 0:
            print(f"  {n}/{len(tickers)}", flush=True)

    if ok < 0.5 * len(tickers):  # 안전장치: 절반 넘게 실패하면 기존 차트 파일을 유지
        raise SystemExit(f"차트 수집 실패가 많아 중단합니다 ({ok}/{len(tickers)}개). 기존 데이터는 유지됩니다.")

    tmp = OUT.with_name("charts_tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    for k, v in shards.items():
        (tmp / f"{k}.json").write_text(json.dumps(v, separators=(",", ":")), encoding="utf-8")
    (tmp / "meta.json").write_text(
        json.dumps({"generated": datetime.now(timezone.utc).isoformat(timespec="seconds"), "count": ok}),
        encoding="utf-8",
    )
    shutil.rmtree(OUT, ignore_errors=True)
    tmp.rename(OUT)
    status = json.loads(st_path.read_text(encoding="utf-8")) if st_path.exists() else {}  # 그사이 바뀌었을 수 있어 다시 읽는다
    status["chartsAsOf"] = as_of
    st_path.write_text(json.dumps(status), encoding="utf-8")
    print(f"완료: 차트 {ok}개, 파일 {len(shards)}개")


if __name__ == "__main__":
    main()
