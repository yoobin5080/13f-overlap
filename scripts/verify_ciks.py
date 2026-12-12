import json, os, sys, time, urllib.request

UA = os.environ.get("SEC_USER_AGENT", "13f-tracker personal-use")
CANDIDATES = {
 "Berkshire Hathaway":1067983,"Bridgewater":1350694,"Pershing Square":1336528,
 "Scion (Burry)":1649339,"Appaloosa":1656456,"Third Point":1040273,
 "Greenlight":1079114,"Soros Fund":1029160,"Tiger Global":1167483,
 "Duquesne (Druckenmiller)":1536411,"Baupost":1061768,"Oaktree":1403528,
 "Lone Pine":1061165,"Coatue":1135730,"Viking Global":1103804,
 "Renaissance":1037389,"Two Sigma":1179392,"Tweedy Browne":732905,
 "Fairholme":1056831,"ARK Invest":1697748,"Dodge & Cox":922614,
 "Daily Journal (Munger)":783412,"Akre":1112520,"Himalaya (Li Lu)":1709323,
 "Pabrai":1173334,"Gates Foundation":1166559,"Icahn":921669,
 "Elliott":1791786,"Trian":1345471,"TCI Fund":1647251,
 "Southeastern/Longleaf":807985,"Polen":1034524,"Glenview":1138995,
 "D1 Capital":1747057,"Altimeter":1541617,"Jana":1159159,
}
for label, cik in CANDIDATES.items():
    url = f"https://data.sec.gov/submissions/CIK{cik:010d}.json"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        d = json.load(urllib.request.urlopen(req, timeout=30))
        forms = d["filings"]["recent"]["form"]
        has13f = any(f.startswith("13F-HR") for f in forms)
        print(f"{label:28} {cik:>8}  {d['name'][:40]:40} 13F:{has13f}")
    except Exception as e:
        print(f"{label:28} {cik:>8}  ERR {e}")
    time.sleep(0.15)
