# 13F OVERLAP

유명 투자자들의 SEC 13F 공시에서 **여러 명이 함께 보유한 종목**을 찾고, 내 보유 종목과 비교하는 웹앱입니다.
화면의 "최소 보유자 수"로 대가 몇 명 이상이 겹쳐야 후보로 볼지 정할 수 있습니다.

- 웹앱: `docs/` (정적 파일, GitHub Pages로 서비스)
- 데이터 수집: `scripts/collect.py` (SEC EDGAR 13F), `scripts/prices.py` (주가와 추정 매수 구간)
- 자동 갱신: `.github/workflows/update.yml` (평일 하루 한 번)

## 설정
저장소 Settings > Secrets and variables > Actions 에 `SEC_USER_AGENT` 를 등록합니다.
값은 `13f-tracker 연락용이메일주소` 형식입니다. SEC가 자동 수집 요청에 요구하는 정보이며, 코드에는 적지 않습니다.

## 로컬 실행
```
python -I scripts/collect.py
python -I scripts/prices.py
python -m http.server 8123 --directory docs
```

공시 사실을 정리한 도구이며 투자 권유가 아닙니다.
