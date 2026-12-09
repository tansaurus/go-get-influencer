# K-뷰티 인플루언서 탐색 · 브랜드 언급 모니터링 에이전트

**👉 대시보드 바로 보기: https://go-get-influencer-xsiji7yfy9chv6eldrj2ky.streamlit.app/**

안녕하세요. 이 저장소는 올리브인터내셔널(밀크터치·성분에디터·마미케어)의 마케터가 **"우리 제품과 맞는 해외 뷰티 유튜버를 찾는 일"** 을
덜 수 있도록 만든 AI 에이전트입니다.

현직 마케팅 담당자에게서 *"인플루언서 찾는 게 일이다, 자동으로 해 주는 게 없냐"* 는 이야기를 듣고 시작했습니다.
지금은 사람이 유튜브를 직접 검색하고, 채널마다 영상을 열어 분위기와 협찬 이력을 눈으로 확인하고, 제안 메일을 매번 새로 씁니다.
이 에이전트는 그 반복을 대신하고, 마케터는 **"누구와, 어떤 조건으로 일할지"** 판단하는 데에만 시간을 쓰게 하는 것이 목표입니다.

---

## 한눈에 보기

| | |
|---|---|
| **찾아 줍니다** | 영어·일본어 뷰티 키워드로 최근 영상을 올린 채널을 모으고, 무료 지표로 1차 선별합니다 |
| **분석해 줍니다** | 남은 채널만 AI가 분위기·키워드·시청자 고민·리뷰한 제품·성장 추세를 **근거와 함께** 정리합니다 |
| **제안해 줍니다** | 세 브랜드 39개 제품 중 맞는 1~2개와 그 이유, 채널 언어로 된 **제안 메일 초안**까지 씁니다 |
| **지켜봐 줍니다** | 우리 브랜드를 언급한 영상을 매일 찾고, 협찬 여부를 구분해 **자발적으로 언급한 팬 채널**을 따로 알려 줍니다 |
| **알려 줍니다** | 새 후보가 생기면 Slack으로 바로 보고하고, 결과는 대시보드와 구글시트에 쌓입니다 |

에이전트는 **제안까지만** 합니다. 누구에게 연락할지, 메일을 보낼지는 사람이 결정합니다.

## 어떻게 돌아가나요

```
[05:30] 브랜드 언급 모니터링 (mentions)
  브랜드명 검색 → 제목·설명에 실제로 있는 영상만 → 협찬 구분(규칙) → AI 확인(동명 제품 제거·언급 제품·태도)
  → 자발적으로 언급한 채널은 다음 탐색에서 먼저 분석

[06:00] 인플루언서 탐색 (discover)
  YouTube 검색 → 무료 필터(구독자·업로드·뷰티 비중·참여율) → 남은 소수만 AI 분석 (실행당 5명)
  → 제품 매칭 + 제안 메일 초안 → 새 후보가 있으면 바로 Slack 보고

[09:00] 아침 점검 (morning-check)
  후보 없음 / 실행 실패를 구분해서 한 줄로 알림
```

모두 서버 없이 **GitHub Actions**에서 실행되고, 결과는 저장소(`data/state.json`)·Slack·구글시트에 남아 **Streamlit 대시보드**가 읽습니다.
지금은 테스트 단계라 예약 실행은 꺼 두고, Actions의 Run workflow 버튼이나 대시보드의 실행 버튼으로 돌립니다.

## 대시보드에서 할 수 있는 일

[대시보드](https://go-get-influencer-xsiji7yfy9chv6eldrj2ky.streamlit.app/)는 마케터가 설치 없이 브라우저로 보는 화면입니다.

- **그래프 고르기**: 분위기·규모·추세·시청자 고민 등 보고 싶은 그래프를 골라 배치하고, 그래프를 클릭하면 표가 그 조건으로 걸러집니다.
- **상세 팝업**: 인플루언서 목록·키워드 카드·언급 영상 어디서든 클릭하면 근거, 추천 제품, 메일 초안이 담긴 상세 창이 열립니다.
- **검토 기록**: 신규 → 연락함 → 협업 중 같은 상태와 메모를 남기면 팀이 함께 쓰는 구글시트에 바로 저장됩니다.
- **사람 확인**: AI가 애매하게 판단한 분위기는 담당자가 확정하고, 제품명이 없는 언급 영상은 담당자가 제품을 입력할 수 있습니다.
- **바로 실행**: 사이드바 버튼으로 탐색·언급 모니터링을 실행합니다 (비용 안내 후 한 번 더 확인).

추세는 두 신호를 더해 정합니다: 최근 영상 조회수 흐름(새 절반이 예전 절반의 1.2배 이상 +1, 0.8배 이하 −1)과
구독자 증감(처음 기록 대비 +3% 이상 +1, 감소 −1). 합이 양수면 **상승**, 0이면 **정체**, 음수면 **하락**입니다.

## 이렇게 설계했습니다

| 고른 것 | 고르지 않은 것 | 이유 |
|---|---|---|
| 무료 필터를 먼저, AI 분석은 실행당 5명 | 검색된 모든 채널을 AI로 분석 | 첫 실행에서 101개 채널 중 91개가 무료 필터에서 걸러짐. AI 비용이 실행마다 일정 |
| 새 후보가 있을 때만 즉시 보고 | 매일 정기 전체 리포트 | 읽히지 않는 보고가 쌓이는 것을 막고 비용도 아낌 |
| 분위기 4단계: AI 서술 → 자동 그룹화 → 사람이 기준 확정 → 재분류 | 처음부터 정해 둔 라벨 | 데이터를 보기 전에 정한 라벨에는 채널이 억지로 끼워 맞춰짐 |
| 협찬 여부는 규칙으로 판정 | AI가 협찬 여부 판정 | 유튜브 유료 광고 표시·#광고 문구처럼 근거를 그대로 보여 줘야 믿고 씀 |
| 메일은 초안까지, 담당자 이름·이메일은 빈칸 | 자동 발송 | 외부 연락은 브랜드 리스크. 보내는 사람이 확인하고 채움 |
| YouTube 공식 API만 | 크롤링, 인스타그램 댓글 수집 | 약관과 개인정보 문제를 원천 차단 |

## 지금까지의 결과와 한계

- 2026년 12월 8일 첫 실제 실행: 101개 채널 중 91개를 무료로 거르고 **5명의 신규 후보**를 찾았습니다.
  YouTube 할당량은 하루 무료 한도의 5.5%(550 / 10,000), AI 호출은 10회였습니다.
- 설명·태그·댓글이 없는 언급 영상은 어떤 제품인지 아직 특정하기 어렵습니다. 지금은 담당자가 대시보드에서 입력하면 구글시트에 반영되고,
  이후 영상 화면 글자 인식(OCR) 모델로 자동화할 계획입니다.
- 추천 적중률(마케터가 실제로 연락했는지)과 모델 간 성능 비교는 아직 측정 전입니다.

다음에는 협업한 인플루언서의 광고 성과(게시 후 조회수·반응, 쿠폰·UTM으로 매출 연결)까지 자동으로 모으는 것을 목표로 하고 있습니다.

## 사용한 기술

- **AI**: Claude API (Sonnet 5.5), Pydantic으로 출력 형식 검증
- **데이터**: YouTube Data API v3 (공식 API만)
- **실행**: Python 3.12, GitHub Actions
- **화면·공유**: Streamlit, Altair, pandas, Google Sheets, Slack

## 데이터를 다루는 원칙

- **YouTube Data API(공식)만 사용합니다.** 크롤링은 하지 않습니다.
- 인스타그램은 공식 API로 타인 게시물 댓글을 가져올 수 없어 제외했습니다.
- 댓글은 분석에만 쓰고 저장하지 않으며, 작성자 정보는 수집하지 않습니다.
- 연락처는 크리에이터가 채널 소개에 직접 공개한 이메일만 표시합니다.

---

## 직접 돌려 보려면

<details>
<summary>설치와 실행</summary>

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
```

키 없이 가짜 데이터로 흐름 확인 (Slack 메시지는 화면에 출력):
```powershell
.\.venv\Scripts\python -m influencer_agent discover --mock --dry-run
.\.venv\Scripts\python -m influencer_agent morning-check --mock --dry-run
```

대시보드:
```powershell
.\.venv\Scripts\python -m streamlit run dashboard.py
```

| 환경 변수 | 얻는 곳 |
|---|---|
| `YOUTUBE_API_KEY` | Google Cloud Console → YouTube Data API v3 사용 설정 → API 키 |
| `ANTHROPIC_API_KEY` | Claude Console (platform.claude.com) → API Keys |
| `SLACK_WEBHOOK_URL` | Slack 앱 → Incoming Webhooks → 보고받을 채널 선택 |
| `SLACK_MENTIONS_WEBHOOK_URL` | (선택) 브랜드 언급 전용 채널. 없으면 위 채널로 보냄 |
| `GCP_SERVICE_ACCOUNT_JSON` | (선택) 구글시트용 서비스 계정 JSON 키의 내용 전체 |
| `REVIEW_SHEET` | (선택) 구글시트 주소 (대시보드와 같은 시트) |

키는 GitHub Secrets나 Streamlit Secrets에만 넣고, 저장소나 채팅에는 올리지 않습니다 (`secrets.toml`과 JSON 키는 `.gitignore`에 등록되어 있음).
</details>

<details>
<summary>GitHub Actions 자동 실행</summary>

1. Settings → Secrets and variables → Actions에 위 환경 변수를 등록합니다.
2. Actions 탭 → influencer-agent → **Run workflow**에서 작업(discover, mentions, morning-check, sync-sheet, group, reclassify 등)을 골라 실행합니다.
3. 운영으로 바꿀 때는 `.github/workflows/daily.yml`의 `schedule:` 주석을 지우면 매일 05:30 언급 확인 / 06:00 탐색 / 09:00 점검(KST)이 켜집니다.
4. 실행 결과는 `data/state.json`으로 저장소에 커밋되어 다음 실행과 대시보드가 이어 받습니다.
</details>

<details>
<summary>분위기 기준표 만들기 (4단계)</summary>

| 단계 | 명령 | 결과 |
|---|---|---|
| ① AI 자유 서술 | `discover` (자동) | 인플루언서별 서술 + 근거 인용이 `data/state.json`에 저장 |
| ② 자동 그룹화 | `group` | `taxonomy_draft.yaml` (그룹 이름·정의·대표 사례·소속 채널) |
| ③ 사람이 정리 | 직접 편집 | 이름·정의를 고쳐 `taxonomy.yaml`로 저장 |
| ④ 재분류 | `reclassify` | 확정 기준표로 전체 재분류, 이후 신규 채널도 이 기준표로 분류 |
</details>

<details>
<summary>대시보드 배포 · 구글시트 연결 · 실행 버튼</summary>

- **배포**: share.streamlit.io에서 이 저장소와 `dashboard.py`를 선택해 앱을 만들고, Sharing에서 볼 수 있는 사람을 지정합니다.
- **구글시트**: Google Sheets API를 켠 서비스 계정을 만들어 시트를 그 계정 이메일에 편집자로 공유하고,
  [.streamlit/secrets.example.toml](.streamlit/secrets.example.toml) 형식으로 시트 주소와 JSON 키를 앱 Secrets에 넣습니다.
  검토 기록은 `reviews`·`mention_reviews` 탭에, 실행 결과는 `인플루언서 목록`·`브랜드 언급 목록` 탭에 쌓입니다.
- **실행 버튼**: 이 저장소에만 **Actions: Read and write** 권한을 준 Fine-grained token을 만들어 앱 Secrets에 `github_token = "..."`로 넣습니다.
  대시보드를 볼 수 있는 사람은 누구나 실행할 수 있으니 앱 공유 범위를 확인하세요.
</details>

<details>
<summary>시작 전에 채울 것</summary>

- `products.yaml`: 공식 사이트의 공개 정보로 제품표를 채웁니다. 매칭 품질은 이 표에 달려 있습니다.
- `config.yaml`: 검색 키워드, 구독자 범위, 메일 서명(팀 공용 초안이라 담당자 이름·이메일은 빈칸).
</details>
