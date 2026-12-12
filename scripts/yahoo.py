"""Yahoo Finance 공개 주소 공통 도우미 (비공식이라 막히면 해당 종목은 건너뛴다).

resolve(): OpenFIGI가 준 티커가 Yahoo에서 안 열릴 때 대체 티커를 찾는다.
  1) 티커 정리 (끝의 '*' 제거, '.' 를 '-' 로)
  2) 회사 이름으로 Yahoo 검색해서 미국 상장 주식을 고른다
결과는 data/symbol_cache.json 에 저장해 다음 실행 때 다시 찾지 않는다.
"""
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

UA = "13f-tracker personal-use"  # 개인정보를 담지 않는 일반 이름
US_EXCH = {"NMS", "NGM", "NCM", "NYQ", "ASE", "PCX", "BTS", "NYS", "NAS"}
CACHE_PATH = Path(__file__).resolve().parent.parent / "data" / "symbol_cache.json"


def get_json(url, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (400, 404):
                return None
            time.sleep(3 * (i + 1))
        except Exception:
            time.sleep(3)
    return None


def chart(sym, rng=None, interval="1d", p1=None, p2=None):
    q = f"interval={interval}&" + (f"range={rng}" if rng else f"period1={p1}&period2={p2}")
    d = get_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?{q}")
    res = d and d.get("chart", {}).get("result")
    r = res[0] if res else None
    return r if r and r.get("timestamp") else None


def load_cache():
    if CACHE_PATH.exists():
        return json.loads(CACHE_PATH.read_text(encoding="utf-8-sig"))
    return {}


def save_cache(cache):
    CACHE_PATH.write_text(json.dumps(cache, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")


def search_by_name(name):
    url = "https://query2.finance.yahoo.com/v1/finance/search?" + urllib.parse.urlencode(
        {"q": name, "quotesCount": 6, "newsCount": 0}
    )
    d = get_json(url, tries=2) or {}
    for q in d.get("quotes", []):
        if q.get("quoteType") == "EQUITY" and q.get("exchange") in US_EXCH and q.get("symbol"):
            return q["symbol"]
    return None


def resolve(ticker, name, cache):
    """Yahoo에서 열리는 심볼을 돌려준다. 못 찾으면 None. cache 값 ''는 '이미 찾아봤는데 없음'."""
    if ticker in cache:
        return cache[ticker] or None
    cands = []
    for c in (ticker, ticker.rstrip("*"), ticker.rstrip("*").replace(".", "-"), ticker.replace("/", "-")):
        if c and c not in cands:
            cands.append(c)
    found = None
    for c in cands:
        if chart(c, rng="5d"):
            found = c
            break
        time.sleep(0.2)
    if not found and name:
        s = search_by_name(name)
        if s and chart(s, rng="5d"):
            found = s
    cache[ticker] = found or ""
    return found
