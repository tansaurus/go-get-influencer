# K-뷰티 인플루언서 탐색·매칭 에이전트

해외 유튜브에서 뷰티 인플루언서를 찾아 **분위기·성장 추세·리뷰 이력**을 분석하고,
올리브인터내셔널 제품 중 **무엇을 제안하면 좋을지**와 **제안 메일 초안**까지 Slack으로 보고합니다.

- 현직 마케팅 담당자의 불편("인플루언서 찾는 게 일이다")에서 출발했습니다.
- 에이전트는 **제안까지만** 하고, 최종 판단과 메일 발송은 사람이 합니다.

## 동작 방식

```
[06:00 KST] discover
  YouTube 검색 → 무료 필터(구독자·업로드·뷰티 비중·참여율) → 남은 소수만 AI 분석
     ├─ 분위기: 자유 서술 → 기준표로 분류 (확신도 낮으면 '사람 확인 필요')
     ├─ 성장/하락: 최근 영상 조회수 추세 + 매일 저장하는 구독자 수
     ├─ 리뷰 이력: 영상 제목·설명에서 제품, 협찬 표시 비율
     └─ 제품 매칭 + 제안 메일 초안 (채널 언어로)
  → 새 후보가 있으면 바로 Slack 보고

[09:00 KST] morning-check
  ├─ 후보 없음 → "오늘 신규 후보 없음" + 몇 개를 왜 걸렀는지 통계
  ├─ 실행 실패/미실행 → "실행 문제" 알림 (후보 없음과 구분)
  └─ 이미 보고함 → 아무것도 보내지 않음
```

### 비용을 줄인 방법
- 하루 1회 실행. AI는 무료 필터를 통과한 채널에만, 실행당 최대 `max_ai_analyses_per_run`개까지만 호출합니다.
- 한 번 분석한 채널은 다시 분석하지 않습니다. 필터에서 떨어진 채널은 30일 후 재검토합니다.
- 분위기 자유 서술을 저장해 두어, 기준표를 바꿔도 데이터 수집과 서술을 다시 하지 않고 분류만 다시 돌립니다.
- 매 실행마다 YouTube 할당량과 AI 토큰 사용량을 Slack 통계에 남깁니다.

### 분위기 분류 4단계
| 단계 | 명령 | 결과 |
|---|---|---|
| ① AI 자유 서술 | `discover` (자동) | 인플루언서별 서술 + 근거 인용이 `data/state.json`에 저장 |
| ② 자동 그룹화 | `group` | `taxonomy_draft.yaml` (그룹 이름·정의·대표 사례·소속 채널) |
| ③ 사람이 정리 | 직접 편집 | 이름·정의를 고치고 `version: v1`로 바꿔 `taxonomy.yaml`로 저장 |
| ④ 재분류 | `reclassify` | 확정 기준표로 전체 재분류, 이후 신규 채널도 이 기준표로 분류 |

기준표가 없을 때는 분위기가 "미분류"로 표시됩니다. 30명 정도 모이면 ②~④를 진행하세요.

## 브랜드 언급 모니터링 (`mentions`)
협찬하지 않았는데 우리 브랜드를 언급한 영상을 매일 찾습니다.

1. `config.yaml`의 `mentions.queries`로 최근 3일 영상을 검색합니다 (검색 1회 = 할당량 100).
2. 제목·설명·태그에 `brand_terms`(밀크터치, milktouch …)가 실제로 들어간 영상만 남기고, 브랜드 공식 채널은 뺍니다.
3. 협찬 구분은 규칙으로 정합니다 (AI 아님).
   - 🤝 **우리 협찬 채널**: `known_sponsored_channel_ids`에 넣은 채널
   - 💰 **광고 표기 있음**: 유튜브 '유료 광고 포함' 표시, 또는 `#광고`·`유료광고`·`협찬`·`제품 제공`·`#ad`·`sponsored` 등의 문구
   - 🌱 **자발적 언급 (추정)**: 위 표시가 하나도 없음. 영상 속 음성 고지는 API로 볼 수 없어서 '추정'입니다.
4. 새 영상마다 AI가 짧게 확인합니다: 정말 우리 브랜드인지(동명이인 제거), 어떤 제품을, 어떤 태도(긍정/중립/부정)로 다뤘는지. 실행당 최대 20건.
5. Slack에 새 언급 목록을 보냅니다 (자발적 언급 먼저). 없으면 "새 언급 없음" 한 줄, 실패하면 바로 실패 알림.
6. 자발적으로 언급한 채널은 다음 `discover` 때 인플루언서 후보로 **우선 분석**됩니다.

대시보드 왼쪽 **화면 → 브랜드 언급**에서 영상 목록, 언급한 채널, 대응 상태(감사 연락 등)를 관리합니다.
대응 상태는 같은 구글시트의 `mention_reviews` 탭에 저장됩니다 (처음 열 때 자동 생성).

## 구글시트로 결과 복사
GitHub Secrets에 `GCP_SERVICE_ACCOUNT_JSON`과 `REVIEW_SHEET`를 넣으면, `discover`·`mentions`가 끝날 때마다
결과가 같은 시트의 **`인플루언서 목록`**, **`브랜드 언급 목록`** 탭에 통째로 다시 쓰입니다.
- 두 탭은 보기용입니다. 직접 고친 내용은 다음 실행 때 덮어써지니, 상태·메모는 대시보드에서 저장하세요
  (대시보드에서 저장한 상태·메모가 두 탭의 오른쪽 열에 함께 표시됩니다).
- 시트 복사가 실패해도 탐색 자체는 실패로 처리하지 않습니다. 실행 로그의 `sheet sync` 줄을 확인하세요.
- 지금 있는 결과를 바로 옮기려면 Actions에서 `sync-sheet`를 실행하세요.

## 데이터와 약관
- **YouTube Data API(공식)만 사용합니다.** 크롤링은 하지 않습니다.
- 인스타그램은 공식 API로 타인 게시물 댓글을 가져올 수 없어 제외했습니다.
- 댓글은 분석에만 쓰고 저장하지 않으며, 작성자 정보는 수집하지 않습니다.
- 연락처는 크리에이터가 채널 소개에 직접 공개한 이메일만 표시합니다.

## 설치와 실행

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
```

키 없이 가짜 데이터로 흐름 확인 (Slack 메시지는 화면에 출력):
```powershell
.\.venv\Scripts\python -m influencer_agent discover --mock --dry-run
.\.venv\Scripts\python -m influencer_agent morning-check --mock --dry-run
```

실제 실행에는 환경 변수 세 개가 필요합니다.
| 변수 | 얻는 곳 |
|---|---|
| `YOUTUBE_API_KEY` | Google Cloud Console → YouTube Data API v3 사용 설정 → API 키 |
| `ANTHROPIC_API_KEY` | Claude Console (platform.claude.com) → API Keys |
| `SLACK_WEBHOOK_URL` | Slack 앱 → Incoming Webhooks → 보고받을 채널 선택 |
| `GCP_SERVICE_ACCOUNT_JSON` | (선택) 대시보드용 서비스 계정 JSON 키 파일의 **내용 전체**. 결과를 구글시트에 복사할 때 사용 |
| `REVIEW_SHEET` | (선택) 구글시트 주소 (대시보드와 같은 시트) |
| `SLACK_MENTIONS_WEBHOOK_URL` | (선택) 같은 Slack 앱에서 **Add New Webhook** → 브랜드 언급 전용 채널 선택. 없으면 위 채널로 보냄 |

```powershell
$env:YOUTUBE_API_KEY="..."; $env:ANTHROPIC_API_KEY="..."; $env:SLACK_WEBHOOK_URL="..."
.\.venv\Scripts\python -m influencer_agent discover --dry-run   # 실제 데이터, Slack 대신 화면 출력
```

## 자동 실행 (GitHub Actions)
1. 이 폴더를 **비공개** GitHub 저장소로 올립니다.
2. Settings → Secrets and variables → Actions에 위 세 값을 등록합니다.
3. `.github/workflows/daily.yml`은 `data/state.json`을 저장소에 커밋해 상태를 이어 갑니다.
   - **지금(테스트 단계)은 수동 실행만 합니다.** Actions 탭 → influencer-agent → **Run workflow**에서 작업(discover, mentions 등)을 골라 실행하세요.
   - 운영으로 바꿀 때는 `daily.yml`의 `schedule:` 네 줄 주석을 지우면 매일 05:30 언급 확인 / 06:00 탐색 / 09:00 점검(KST)이 켜집니다.
4. Actions 탭에서 `group`, `reclassify` 같은 명령을 직접 실행할 수도 있습니다.
   `shorten`은 요약을 짧은 항목으로 바꾸기 전에 분석된 결과를 한 번 다시 쓰는 명령입니다 (새 분석 없이 기존 문단만 줄임, 이미 바뀐 항목은 건너뜀).

GitHub 예약 실행은 몇 분에서 수십 분 늦게 시작될 수 있습니다.

## 마케터용 대시보드
Slack 보고와 별개로, 지금까지 찾은 인플루언서를 한눈에 보는 웹 화면입니다 ([dashboard.py](dashboard.py)).

| 탭 | 내용 |
|---|---|
| 개요 | 핵심 숫자, 마지막 탐색 결과, 규모·분위기·키워드·시청자 고민·추천 제품 분포 |
| 인플루언서 목록 | 필터·검색되는 표. 행을 고르면 상세 정보, 근거, 구독자 추이, 추천 제품, 제안 메일 초안(복사 버튼), 검토 상태·메모 |
| 키워드로 보기 | 키워드를 눌러 해당 인플루언서 카드만 모아 보기 |
| 실행 기록 | 날짜별 탐색 결과, 실패 원인, 할당량·AI 사용량 |

```powershell
.\.venv\Scripts\pip install streamlit pandas altair
.\.venv\Scripts\python scripts\make_demo_data.py      # 가상 데모 데이터 (선택)
.\.venv\Scripts\python -m streamlit run dashboard.py
```

### 팀에 공유하기 (Streamlit Community Cloud, 무료)
1. share.streamlit.io 에 GitHub로 로그인 → **Create app** → 이 비공개 저장소와 `dashboard.py` 선택.
2. 앱 설정의 **Sharing**에서 볼 수 있는 사람의 이메일을 지정합니다 (비공개 저장소 앱은 기본으로 초대한 사람만 볼 수 있음).
3. GitHub Actions가 매일 `data/state.json`을 커밋하면 앱도 자동으로 최신 데이터를 보여 줍니다.

### 검토 상태·메모를 구글시트에 저장하기
설정하지 않으면 앱 서버의 `data/review.json`에 저장되는데, Community Cloud는 재배포 때 이 파일을 지웁니다.
구글시트를 연결하면 팀 전체가 같은 기록을 보고, 시트에서 직접 열어 보거나 필터·공유할 수도 있습니다.

1. **구글시트 만들기**: 빈 시트를 하나 만들고 주소를 복사합니다. 앱이 `reviews` 탭과 머리글
   (`channel_id, channel, status, memo, updated_by, updated_at`)을 자동으로 만듭니다.
2. **서비스 계정 만들기** (앱이 시트에 접근할 전용 계정, 직접 진행):
   Google Cloud Console → **API 및 서비스 → 라이브러리**에서 *Google Sheets API* 사용 설정 →
   **사용자 인증 정보 → 사용자 인증 정보 만들기 → 서비스 계정** → 만든 계정의 **키 → 키 추가 → JSON** 다운로드.
3. **시트 공유**: 1번 시트를 서비스 계정 이메일(`...@...iam.gserviceaccount.com`)에 **편집자**로 공유합니다.
4. **앱에 알려 주기**
   - Community Cloud: 앱 **Settings → Secrets**에 [.streamlit/secrets.example.toml](.streamlit/secrets.example.toml) 형식으로 시트 주소와 JSON 키 내용을 붙여 넣습니다.
   - 내 컴퓨터: 같은 내용을 `.streamlit/secrets.toml`로 저장하거나, 환경 변수 `REVIEW_SHEET`(시트 주소)와
     `GOOGLE_SERVICE_ACCOUNT_FILE`(JSON 키 파일 경로)를 지정합니다.
5. 사이드바의 저장 위치가 **🟢 팀 공유 구글시트**로 바뀌면 끝입니다. 전에 로컬에 저장한 기록이 있으면
   사이드바의 **로컬 기록을 시트로 옮기기** 버튼으로 한 번에 옮길 수 있습니다.

- JSON 키와 `secrets.toml`은 비밀번호와 같습니다. 저장소에 올리거나 채팅에 붙여 넣지 마세요 (`.gitignore`에 등록해 둠).
- 데모 데이터 모드에서는 시트에 쓰지 않습니다.
- 저장할 때 작성자(이름 또는 이메일)가 같이 기록됩니다. Community Cloud에 로그인한 사용자는 이메일이 자동으로 채워집니다.
- 메모는 수식으로 실행되지 않고 글자 그대로 저장됩니다.
- 연결에 실패하면 사이드바에 원인이 표시되고, 그동안은 로컬 파일에 저장됩니다.

### 대시보드에서 바로 실행하기
사이드바의 **🔎 인플루언서 탐색 실행 / 📣 브랜드 언급 실행** 버튼은 GitHub Actions의 Run workflow와 같습니다.
누르면 비용 안내가 나오고, **실행**을 한 번 더 눌러야 시작됩니다. 실행 중에는 버튼이 잠깁니다.

1. GitHub → Settings → Developer settings → **Fine-grained tokens → Generate new token**
   - Repository access: **Only select repositories** → 이 저장소만
   - Permissions → Repository permissions → **Actions: Read and write** (다른 권한은 주지 않음)
   - 만료일을 짧게 두고, 만료되면 새로 만들어 교체합니다.
2. Streamlit 앱 **Settings → Secrets**에 한 줄 추가 (토큰은 여기에만, 저장소·채팅에 붙여 넣지 않음):
   ```toml
   github_token = "github_pat_..."
   ```
3. 대시보드를 볼 수 있는 사람은 누구나 실행할 수 있으니, 앱 공유 설정(**Share → 초대한 사람만**)을 확인하세요.

## 시작 전에 채울 것
- `products.yaml`: 공식 사이트의 공개 정보로 제품표를 채웁니다. 매칭 품질은 이 표에 달려 있습니다.
- `config.yaml`: 검색 키워드, 구독자 범위, 메일 서명.

## 검증 계획
- 분위기 분류: 20명을 직접 분류해 AI 결과와 일치율을 기록합니다.
- 추천 품질: 실제 협업 경험이 있는 담당자에게 추천 10건을 보여 주고 "연락할 만하다" 비율을 측정합니다.
