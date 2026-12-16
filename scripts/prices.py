"""주가 수집 + 추정 매입 구간 계산.

data/holdings.json 을 읽어 다음을 data/prices.json 으로 저장한다.
  - last / lastDate : 최근 종가
  - win[전분기말_분기말] : 그 분기 동안의 거래량 가중 평균가(vwap), 최저가(lo), 최고가(hi)

대상 종목: 활성(최신) 투자자 중 2명 이상이 보유했거나, 이번 분기에 수량을 늘린 사람이 있는 종목.
주가 출처: Yahoo Finance 공개 차트 주소 (비공식이라 막히면 해당 종목은 건너뛴다).
추정치일 뿐이며 실제 매입가와 다르다.
"""
import json
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python -I 로 실행해도 같은 폴더 모듈을 읽도록
import yahoo  # 같은 폴더의 공통 도우미

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


def d2ts(s):
    return int(datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp())


def fetch_chart(ticker, name, p1, p2, symcache):
    """티커가 Yahoo에서 안 열리면 yahoo.resolve()로 대체 티커를 찾아 다시 시도한다."""
    sym = symcache.get(ticker) or ticker.replace("/", "-")
    res = yahoo.chart(sym, interval="1d", p1=p1, p2=p2)
    if res:
        return res
    alt = yahoo.resolve(ticker, name, symcache)
    return yahoo.chart(alt, interval="1d", p1=p1, p2=p2) if alt else None


def daily_rows(res):
    """일봉 응답을 (날짜, 종가, 고가, 저가, 거래량) 목록으로 바꾼다.
    Yahoo는 마감 뒤에도 한동안 마지막 일봉의 종가 칸을 비워 두는 일이 있다. 그때 같은 응답의 현재가(regularMarketPrice)가
    마감 이후 시각의 값이면 그것이 그날의 종가이므로 대신 쓴다. (Yahoo 사이트에 보이는 값도 이것이다.)"""
    q = res["indicators"]["quote"][0]
    ts = res["timestamp"]
    rows = [
        (datetime.fromtimestamp(t, timezone.utc).date().isoformat(), cl, hi, lo, vo)
        for t, cl, hi, lo, vo in zip(ts, q["close"], q["high"], q["low"], q["volume"])
        if cl is not None and hi is not None and lo is not None
    ]
    m = res.get("meta") or {}
    price, mt = m.get("regularMarketPrice"), m.get("regularMarketTime")
    if price and mt and ts and q["close"][-1] is None:
        open_ts = ts[-1]  # 마지막 봉의 시작(개장) 시각
        same_day = datetime.fromtimestamp(mt, timezone.utc).date() == datetime.fromtimestamp(open_ts, timezone.utc).date()
        if same_day and mt >= open_ts + int(6.5 * 3600):  # 정규장 6.5시간이 지난 뒤의 값 = 마감 후 확정 가격
            hi = m.get("regularMarketDayHigh") or price
            lo = m.get("regularMarketDayLow") or price
            rows.append((datetime.fromtimestamp(open_ts, timezone.utc).date().isoformat(), price, hi, lo, m.get("regularMarketVolume") or 0))
    return rows


def expected_session():
    """가장 최근에 '마감된' 미국 거래일(YYYY-MM-DD). 휴장일은 Yahoo에 봉이 없으므로 자동으로 건너뛴다.
    기준 종목(SPY)의 일봉 중 마감 시각(미국 동부 16시, 여유 포함 UTC 21:30)이 지난 가장 최근 봉의 날짜.
    종가 값이 비어 있어도(Yahoo가 아직 못 채움) 봉이 있으면 그 날짜가 '있어야 할 종가일'이다."""
    now = int(datetime.now(timezone.utc).timestamp())
    res = yahoo.chart("SPY", interval="1d", p1=now - 8 * 86400, p2=now + 86400)
    if not res or not res.get("timestamp"):
        return None
    days = [datetime.fromtimestamp(ts, timezone.utc) for ts in res["timestamp"]]
    done = [t.date().isoformat() for t in days if now >= int(t.replace(hour=21, minute=30, second=0).timestamp())]
    return max(done) if done else None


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

    # 가장 최근 마감일(exp)을 먼저 구한다. 이미 그날 종가가 반영된 종목은 다시 받지 않는다.
    exp = expected_session()
    if not exp:
        raise SystemExit("최근 거래일을 확인하지 못했습니다. 갱신 성공으로 기록하지 않습니다.")
    st_path = DATA.parent / "docs" / "data" / "status.json"
    status = json.loads(st_path.read_text(encoding="utf-8")) if st_path.exists() else {}
    pj = DATA.parent / "docs" / "data" / "prices.json"
    old = json.loads(pj.read_text(encoding="utf-8")) if pj.exists() else {}
    wkey = sorted(f"{a}_{b}" for a, b in windows)
    reuse_ok = old.get("windows") == wkey  # 새 분기 등으로 계산 구간이 바뀌면 전부 새로 받는다
    oldp = old.get("prices", {}) if reuse_ok else {}
    none = set(old.get("none", [])) if reuse_ok else set()  # 지난번에 Yahoo에서 아예 못 찾은 종목
    # 직전 거래일 값에 머문 종목만 "곧 채워질 지연 종목"으로 본다(주말·휴일 포함 최대 4일 전).
    # 그보다 오래 멈춘 종목은 상장폐지·거래정지 등으로 보고 기다리지 않는다.
    recent = (datetime.fromisoformat(exp) - timedelta(days=4)).date().isoformat()
    tick = {c: sec[c]["t"] for c in want}
    behind = [t for t in tick.values() if t in oldp and recent <= oldp[t]["lastDate"] < exp]
    fresh_new = [t for t in tick.values() if t not in oldp and t not in none]
    if reuse_ok and status.get("pricesAsOf", "") >= exp and not behind and not fresh_new:
        print(f"이미 최신입니다 (최근 마감일 {exp} 종가 반영 완료). 수집을 건너뜁니다.")
        return
    print(f"최근 마감일 {exp}: 새로 받을 종목 {len(tick) - sum(1 for t in tick.values() if t in oldp and oldp[t]['lastDate'] >= exp)}개 "
          f"(이미 최신 {sum(1 for t in tick.values() if t in oldp and oldp[t]['lastDate'] >= exp)}개는 재사용)", flush=True)

    out, miss, none_now = {}, 0, []
    symcache = yahoo.load_cache()
    for n, c in enumerate(want, 1):
        t = sec[c]["t"]
        r0 = oldp.get(t)
        if r0 and r0["lastDate"] >= exp:  # 이미 최신 종가가 있으면 그대로 쓴다
            out[t] = r0
            continue
        res = fetch_chart(t, sec[c].get("n"), p1, p2, symcache)
        time.sleep(0.25)
        if not res or not res.get("timestamp"):
            miss += 1
            none_now.append(t)
            if r0:  # 이번에 못 받았어도 이전 값은 남긴다
                out[t] = r0
            continue
        rows = daily_rows(res)
        if not rows:
            miss += 1
            none_now.append(t)
            if r0:
                out[t] = r0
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

    yahoo.save_cache(symcache)
    pj.write_text(
        json.dumps(
            {
                "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "windows": wkey,
                "none": sorted(none_now),
                "prices": out,
            },
            separators=(",", ":"),
        ),
        encoding="utf-8",
    )
    print(f"완료: 주가 {len(out)}개 저장, 실패 {miss}개")

    # 성공 판정: 그저 받았다는 것만으로는 부족하고, 가장 최근 마감일의 종가가 실제로 반영돼야 한다.
    # (Yahoo가 종가를 늦게 채우면 거의 모든 종목이 하루 전 값에 머문다 → 실패로 보고 "갱신" 날짜를 올리지 않는다.
    #  그 경우 다음 실행에서 뒤처진 종목만 다시 받는다.)
    fresh = sum(1 for r in out.values() if r["lastDate"] >= exp)
    print(f"최근 마감일 {exp}: 반영 {fresh}/{len(out)}개", flush=True)
    if fresh < 0.9 * len(out):
        raise SystemExit(f"{exp} 종가가 아직 반영되지 않았습니다 ({fresh}/{len(out)}개). 갱신 실패로 처리합니다.")
    status = json.loads(st_path.read_text(encoding="utf-8")) if st_path.exists() else {}
    status["prices"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    status["pricesAsOf"] = exp
    st_path.write_text(json.dumps(status), encoding="utf-8")


if __name__ == "__main__":
    main()
