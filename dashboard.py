"""마케터용 인플루언서 대시보드.  실행: streamlit run dashboard.py

data/state.json (탐색 에이전트가 매일 갱신)을 읽어 보여 주고,
검토 상태·메모는 구글시트(설정 시) 또는 data/review.json 에 저장합니다.
"""
from __future__ import annotations

import json
import os
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
import yaml

import chart_builder as cb
from influencer_agent import productnames as pn
from influencer_agent import textfmt as tf
from review_store import MENTION_HEADER, MENTION_TAB, TAB, LocalReviewStore, SheetReviewStore

ROOT = Path(__file__).parent
STATE = ROOT / os.environ.get("STATE_PATH", "data/state.json")
DEMO_STATE = ROOT / "data/demo_state.json"
LOCAL_REVIEW = ROOT / "data/review.json"
DEMO_REVIEW = ROOT / "data/demo_review.json"
LOCAL_MENTION_REVIEW = ROOT / "data/mention_review.json"
DEMO_MENTION_REVIEW = ROOT / "data/demo_mention_review.json"
MENTION_STATUSES = ["신규", "확인함", "감사 연락 예정", "연락함", "협업 제안", "무관·제외"]
SPONSOR_ORDER = ["자발적 언급 (추정)", "광고 표기 있음", "우리 협찬 채널"]
SPONSOR_TEXT = {"자발적 언급 (추정)": "🌱 자발적 언급 (추정)", "광고 표기 있음": "💰 광고 표기 있음",
                "우리 협찬 채널": "🤝 우리 협찬 채널"}
SPONSOR_SHORT = {"자발적 언급 (추정)": "자발적", "광고 표기 있음": "광고 표기", "우리 협찬 채널": "우리 협찬"}
KST = timezone(timedelta(hours=9))
MENTION_EXPORT_TAB = "브랜드 언급 목록"  # influencer_agent.sheets.MENTION_TAB: the run's export table
INFLUENCER_EXPORT_TAB = "인플루언서 목록"  # influencer_agent.sheets.INFLUENCER_TAB
SHOW_DEMO_TOGGLE = False  # demo data kept in code, switch hidden on the team page

BLUE = cb.PALETTE[0]  # single-series mark color (olive, palette slot 1)
GRID = cb.GRID
TIER_ORDER = ["나노", "마이크로", "매크로", "메가"]
TIER_RANGE = cb.TIER_RANGE  # 나노 -> "1만 명 미만" ...
TIER_HELP = " · ".join(f"{t} {TIER_RANGE[t]}" for t in TIER_ORDER) + " (구독자 기준)"
TREND_TEXT = {"상승": "▲ 상승", "정체": "– 정체", "하락": "▼ 하락", "판단 불가": "· 판단 불가"}
STATUSES = ["신규", "연락 예정", "연락함", "협업 중", "보류", "제외"]
RUN_STATUS = {
    "found": ("✅", "신규 후보를 찾아 Slack에 보고함"),
    "no_candidates": ("📭", "신규 후보 없음"),
    "failed": ("🚨", "실행 실패"),
    "running": ("⏳", "실행 중이거나 중간에 멈춤"),
}

st.set_page_config(page_title="인플루언서 탐색 대시보드", page_icon="🔎", layout="wide")
st.html("""<style>
  /* white / black / muted olive, grayish pastel; compact so the dashboard fits one screen at 100% zoom */
  header[data-testid="stHeader"] {height: 2.4rem; background: transparent;}
  .block-container {padding: 2.6rem 1.6rem 1rem; max-width: 1600px;}
  .block-container [data-testid="stVerticalBlock"] {gap: .55rem;}
  h1 {font-size: 1.5rem !important; font-weight: 800 !important; letter-spacing: -.02em; color: #1c1c1a;
      padding: 0 0 .15rem !important; line-height: 1.4 !important;}  /* room for descenders: no clipped title */
  [data-testid="stHeading"], [data-testid="stHeading"] * {overflow: visible !important;}
  [data-testid="stMetric"], [class*="st-key-card"] {
    background: #ffffff; border: 1px solid #e4e5dc !important; border-radius: 14px;
    box-shadow: 0 1px 2px rgba(40,44,20,.04), 0 4px 14px rgba(40,44,20,.05);
  }
  [data-testid="stMetric"] {padding: .3rem .95rem;}
  [data-testid="stMetricLabel"] p {color: #74766a; font-size: .8rem; font-weight: 600;}
  [data-testid="stMetricValue"] {font-size: 1.25rem; font-weight: 800; color: #1c1c1a;}
  [class*="st-key-card"] {padding: .7rem .9rem !important;}
  [class*="st-key-card"] [data-testid="stMarkdownContainer"] p strong {font-size: .92rem; color: #1c1c1a;}
  [data-baseweb="tab-list"] {gap: .4rem;}
  [data-baseweb="tab"] {height: 2.2rem;}
  [data-baseweb="tab"] p {font-weight: 600;}
  [data-testid="stSidebar"] {background: #e9ecdf; border-right: 1px solid #dde1cf;}
  [data-testid="stPills"] button {font-size: .85rem;}
</style>""")


# ---- data -------------------------------------------------------------------

@st.cache_data
def _read_json(path: str, mtime: float) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def read_json(path: Path, default: dict) -> dict:
    if not path.exists():
        return default
    return _read_json(str(path), path.stat().st_mtime)


def vibe_groups() -> list[str]:
    """Vibe group names from taxonomy.yaml (the list a marketer picks from when confirming)."""
    path = ROOT / "taxonomy.yaml"
    if not path.exists():
        return []
    return _vibe_groups(str(path), path.stat().st_mtime)


@st.cache_data
def _vibe_groups(path: str, mtime: float) -> list[str]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return [g["name"] for g in data.get("groups") or [] if g.get("name")]


@st.cache_data
def load_products(mtime: float) -> dict[str, dict]:
    data = yaml.safe_load((ROOT / "products.yaml").read_text(encoding="utf-8")) or {}
    return {p["id"]: p for p in data.get("products") or []}


# ---- review storage ----------------------------------------------------------

def _secret(name: str):
    try:
        return st.secrets[name]
    except Exception:  # no secrets.toml, or key missing
        return None


def sheet_config() -> tuple[dict | None, str | None]:
    """Streamlit secrets first (cloud), then env vars (local)."""
    info = _secret("gcp_service_account")
    sheet = _secret("review_sheet") or os.environ.get("REVIEW_SHEET")
    key_file = os.environ.get("GOOGLE_SERVICE_ACCOUNT_FILE")
    if info is None and key_file:
        info = json.loads(Path(key_file).read_text(encoding="utf-8"))
    if info and sheet:
        return dict(info), str(sheet)
    return None, None


def code_version() -> str:
    """Changes whenever review_store.py changes. Part of the connection cache key: a cached store built
    from an older review_store (e.g. before a git pull on Streamlit Cloud) would otherwise live on and
    fail with errors like "save() got an unexpected keyword argument"."""
    import review_store
    return str(Path(review_store.__file__).stat().st_mtime_ns)


@st.cache_resource(show_spinner="구글시트에 연결하는 중…")
def connect_sheet(sheet: str, tab: str, _info: dict, version: str = "") -> SheetReviewStore:
    if tab == MENTION_TAB:
        return SheetReviewStore.connect(_info, sheet, MENTION_TAB, MENTION_HEADER)
    return SheetReviewStore.connect(_info, sheet)


def get_store(demo: bool, mentions: bool = False):
    local = LocalReviewStore(DEMO_MENTION_REVIEW if demo else LOCAL_MENTION_REVIEW, "video") if mentions \
        else LocalReviewStore(DEMO_REVIEW if demo else LOCAL_REVIEW)
    if demo:  # demo reviews never go to the team's sheet
        return local, None
    info, sheet = sheet_config()
    if not sheet:
        return local, None
    try:
        return connect_sheet(sheet, MENTION_TAB if mentions else TAB, info, code_version()), None
    except Exception as e:
        return local, f"구글시트 연결 실패: {type(e).__name__}: {e}"


@st.cache_data(ttl=30, show_spinner=False)  # short TTL: picks up teammates' edits, stays under Sheets read quota
def load_reviews(_store, cache_key: str) -> dict:
    return _store.load()


# ---- run the agent from here (GitHub Actions) -------------------------------

RUN_BUTTONS = [  # (command, button label, what it costs)
    ("discover", "🔎 인플루언서 탐색 실행", "YouTube 할당량 약 1,500~2,000 · AI 분석 최대 5명"),
    ("mentions", "📣 브랜드 언급 실행", "YouTube 할당량 약 850 · AI 확인 최대 20건"),
]
ACTION_STATUS = {"queued": "⏳ 대기 중", "in_progress": "🏃 실행 중", "success": "✅ 완료",
                 "failure": "❌ 실패", "cancelled": "⏹️ 취소됨"}


def _find_secret(name: str):
    """Top-level secret, or the same key pasted under a [section] by mistake.

    In TOML every line after a header like [gcp_service_account] belongs to that section,
    so a token appended at the bottom of the Secrets box ends up inside it.
    """
    val = _secret(name)
    if val:
        return val
    try:
        for section in st.secrets.values():
            if hasattr(section, "get") and section.get(name):
                return section.get(name)
    except Exception:
        pass
    return None


def actions_client():
    from actions_runner import DEFAULT_REPO, ActionsClient
    token = _find_secret("github_token") or os.environ.get("GITHUB_DISPATCH_TOKEN")
    if not token:
        return None
    return ActionsClient(str(token).strip(), str(_find_secret("github_repo") or DEFAULT_REPO))


def _github_hint(err: Exception) -> str:
    msg = str(err)
    if "401" in msg:
        return "토큰이 틀렸거나 만료됐습니다. 새 토큰을 만들어 Secrets를 바꿔 주세요."
    if "403" in msg or "404" in msg:
        return ("토큰에 이 저장소 권한이 없습니다. Fine-grained token의 Repository access에 이 저장소를 고르고 "
                "Actions 권한을 Read and write로 주세요.")
    return msg


@st.cache_data(ttl=15, show_spinner=False)
def recent_runs(_client, key: int) -> list:
    return _client.recent_runs(5)


EXPECTED_SECONDS = {"discover": 420, "mentions": 240}  # typical length of the search + AI step


def _ago(iso: str) -> float:
    return (datetime.now(timezone.utc) - datetime.fromisoformat(iso.replace("Z", "+00:00"))).total_seconds()


@st.fragment(run_every=4)
def live_progress(client) -> None:
    """Progress bar for the running job; refreshes itself every few seconds, full rerun when it ends."""
    from actions_runner import progress
    try:
        runs = client.recent_runs(3)
    except Exception as e:
        st.warning(f"진행 상황을 불러오지 못했습니다: {_github_hint(e)}")
        return
    run = next((r for r in runs if r.active), None)
    if run is None:
        if time.time() - st.session_state.get("dispatched_at", 0) < 90:
            st.progress(0.0, text="GitHub에서 실행을 시작하는 중…")
            return
        # finished: show the result once, then reload everything so new data and unlocked buttons appear
        last = runs[0] if runs else None
        st.session_state["dispatched_at"] = 0
        st.session_state["await_data"] = (time.time(), _data_stamp())  # the new data lands 1-2 min later
        st.session_state["runs_key"] = st.session_state.get("runs_key", 0) + 1
        if last is not None:
            st.session_state["finished_msg"] = (last.conclusion, last.command, last.url)
        st.cache_data.clear()
        st.rerun()
    try:
        steps = client.steps(run.id)
    except Exception:
        steps = []
    current = next((s for s in steps if s.status == "in_progress"), None)
    in_step = _ago(current.started_at) if current and current.started_at else 0
    value, label = progress(steps, in_step, EXPECTED_SECONDS.get(run.command, 120))
    if run.status == "queued":
        value, label = 0.0, "대기열에서 기다리는 중"
    total = int(_ago(run.created_at))
    st.progress(value, text=f"**{run.command}** · {label} · {int(value * 100)}% · {total // 60}분 {total % 60:02d}초 경과")
    st.caption(f"[GitHub에서 자세히 보기]({run.url}) · 끝나면 화면이 자동으로 새로고침됩니다")


def _data_stamp() -> tuple:
    return tuple(p.stat().st_mtime if p.exists() else 0 for p in (STATE, LOCAL_REVIEW, LOCAL_MENTION_REVIEW))


@st.fragment(run_every=10)
def await_new_data() -> None:
    """After a run finishes, its results are committed to the repo and reach this server a minute or two
    later. Watch the data files for up to 5 minutes and reload the page by itself when they change."""
    started, stamp = st.session_state.get("await_data") or (0, None)
    if not started:
        return
    if _data_stamp() != stamp:
        st.session_state["await_data"] = None
        st.cache_data.clear()
        st.toast("새 결과를 반영했습니다.", icon="🔄")
        st.rerun()
    elif time.time() - started > 300:
        st.session_state["await_data"] = None
    else:
        st.caption("⏳ 새 결과가 도착하면 화면이 자동으로 바뀝니다.")


def run_panel() -> None:
    st.caption("실행 (GitHub Actions)")
    client = actions_client()
    if client is None:
        st.caption("버튼을 쓰려면 Streamlit Secrets에 `github_token`을 넣어 주세요 (README 참고).")
        return
    try:
        runs = recent_runs(client, st.session_state.get("runs_key", 0))
    except Exception as e:  # still show the buttons; the dispatch error will say what is wrong
        runs = []
        st.warning(f"실행 기록을 불러오지 못했습니다: {_github_hint(e)}")
    done = st.session_state.pop("finished_msg", None)
    if done:
        concl, cmd, url = done
        if concl == "success":
            st.success(f"**{cmd}** 실행이 끝났습니다. 결과는 Slack에 왔고, 이 화면에는 1~2분 안에 "
                       "자동으로 반영됩니다.", icon="✅")
        else:
            st.error(f"**{cmd}** 실행이 {ACTION_STATUS.get(concl, concl)} 상태로 끝났습니다. [로그 보기]({url})")
    busy = next((r for r in runs if r.active), None)
    starting = time.time() - st.session_state.get("dispatched_at", 0) < 90  # GitHub lists a new run after a few s
    if busy or starting:
        live_progress(client)
    await_new_data()
    for cmd, label, cost in RUN_BUTTONS:
        with st.popover(label, disabled=bool(busy or starting), width="stretch"):
            st.caption(cost)
            st.caption("결과는 Slack으로 오고, 끝나면 이 화면도 자동으로 새로고침됩니다.")
            if st.button("실행", key=f"run_{cmd}", type="primary"):
                try:
                    client.dispatch(cmd)
                except Exception as e:
                    st.error(f"실행하지 못했습니다: {_github_hint(e)}")
                else:
                    st.session_state["runs_key"] = st.session_state.get("runs_key", 0) + 1
                    st.session_state["dispatched_at"] = time.time()
                    st.toast(f"{label.split(' ', 1)[1]}을 시작했습니다.", icon="🚀")
                    st.rerun()
    if runs:
        with st.expander("최근 실행"):
            for r in runs:
                when = (datetime.fromisoformat(r.created_at.replace("Z", "+00:00")).astimezone(KST)
                        .strftime("%m/%d %H:%M"))
                state = ACTION_STATUS.get(r.conclusion or r.status, r.conclusion or r.status)
                st.markdown(f"{state} · [{r.command}]({r.url}) · {when}")


def current_user_email() -> str:
    try:
        return st.user.get("email") or ""
    except Exception:
        return ""


def build_frame(state: dict, review: dict, products: dict) -> pd.DataFrame:
    rows = []
    for cid, r in state.get("influencers", {}).items():
        picks = r.get("match", {}).get("picks", [])
        rv = review.get(cid, {})
        rows.append({
            "id": cid,
            "채널": r["title"],
            "국가": r.get("country") or "-",
            "규모": r["tier"],
            "구독자": r.get("subscribers") or 0,
            "추세": r.get("trend", "판단 불가"),
            "참여율": round(r.get("engagement_rate", 0) * 100, 1),
            "협찬 비율": round(r.get("sponsored_ratio", 0) * 100),
            # a marketer's confirmed vibe wins over the AI's and clears the "사람 확인 필요" flag
            "분위기": rv.get("vibe") or r.get("vibe_label", "미분류"),
            "확인 필요": bool(r.get("needs_review")) and not rv.get("vibe"),
            "키워드": r.get("keywords", []),
            "시청자 고민": r.get("audience_concerns", []),
            "추천 제품": [products.get(p["product_id"], {}).get("name", p["product_id"]) for p in picks],
            "추천 브랜드": sorted({products.get(p["product_id"], {}).get("brand", "?") for p in picks}),
            "분석일": (r.get("analyzed_at") or "")[:10],
            "검토 상태": rv.get("status", "신규"),
        })
    return pd.DataFrame(rows)


# ---- charts -----------------------------------------------------------------

def _axis(**kw):
    return alt.Axis(gridColor=GRID, domainColor="#c2c2c2", tickColor="#c2c2c2", **kw)


# rising = olive, falling = plum (pair passes CVD all-pairs), flat / unknown = neutral grays
TREND_COLORS = (["상승", "정체", "하락", "판단 불가"], [BLUE, "#a19f8e", "#8f5aa0", "#d9d9cf"])
# diverging: positive (olive) -> neutral gray -> negative (plum); unchecked is a pale gray
SENTIMENT_COLORS = (["긍정", "혼합", "중립", "부정", "AI 확인 안 함"],
                    [BLUE, "#b6bf8c", "#b5b4a8", "#8f5aa0", "#e6e6de"])
FIXED_COLORS = {"추세": TREND_COLORS, "감정": SENTIMENT_COLORS}
CARD_HEIGHT = 232  # before the window size is known; size_to_window() makes two rows fill the screen
ABOVE_CARDS = 234  # px from the top of the page to the first card row, plus the bottom margin
TABLE_TOP = 184  # px above a tab's table (filters, tabs, one caption line) plus the bottom margin
WINDOW_HEIGHT = 730  # browser window height, once the viewport component has reported it


def fill_height(above: int, rows: int) -> int:
    """Table height that reaches the bottom of the window (`above` = px used above the table),
    but no taller than its rows need (35px a row + header)."""
    return max(200, min(WINDOW_HEIGHT - above, 38 + 35 * rows))
_viewport = components.declare_component("viewport", path=str(ROOT / "components" / "viewport"))


def size_to_window() -> None:
    """Read the browser window size (sent by a tiny component) and size the cards and charts to it:
    two rows of cards fill exactly one screen, whatever the monitor or zoom."""
    global CARD_HEIGHT, WINDOW_HEIGHT
    vp = _viewport(key="viewport", default=None) or {}
    if vp.get("h"):
        WINDOW_HEIGHT = vp["h"]
        CARD_HEIGHT = max(232, int((vp["h"] - ABOVE_CARDS) / 2))
    card_w = int((vp.get("w") or 1200) - 51 - 2 * 16) // 3 - 30  # main width - padding - gaps, minus card padding
    cb.fit(CARD_HEIGHT, card_w)

# column -> (kind, fixed order). kind: cat | date | list (one row holds several) | num
INF_FIELDS = {
    "분위기": ("cat", None), "규모": ("cat", TIER_ORDER), "추세": ("cat", TREND_COLORS[0]),
    "국가": ("cat", None), "검토 상태": ("cat", STATUSES), "분석일": ("date", None),
    "추천 제품": ("list", None), "추천 브랜드": ("list", None), "키워드": ("list", None),
    "시청자 고민": ("list", None), "구독자": ("num", None), "참여율": ("num", None), "협찬 비율": ("num", None),
}
INF_PRESETS = {  # name -> (question it answers, spec)
    "분위기별": ("분위기 그룹마다 몇 명인지", {"type": "가로 막대", "x": "분위기"}),
    "구독자 × 참여율": ("규모 대비 반응이 좋은 채널 (오른쪽 위일수록 좋음)",
                    {"type": "점 (산점도)", "x": "구독자", "y": "참여율", "color": "추세"}),
    "분위기 × 규모": ("어느 분위기에 어느 규모가 몰려 있는지", {"type": "히트맵", "x": "규모", "y": "분위기"}),
    "규모별": ("나노~메가 중 어느 규모가 많은지", {"type": "세로 막대", "x": "규모"}),
    "많이 추천된 제품": ("어떤 제품이 몇 명에게 추천됐는지", {"type": "가로 막대", "x": "추천 제품"}),
    "시청자 고민": ("시청자 피부 고민 (상위 15)", {"type": "가로 막대", "x": "시청자 고민"}),
    "분위기별 참여율": ("어느 분위기 채널의 반응이 좋은지 (평균 %)",
                  {"type": "가로 막대", "x": "분위기", "value": "참여율 평균"}),
    "브랜드별 추천": ("어느 브랜드 제품이 몇 명에게 추천됐는지", {"type": "가로 막대", "x": "추천 브랜드"}),
    "키워드": ("채널 콘텐츠에 자주 나오는 키워드 (상위 15)", {"type": "가로 막대", "x": "키워드"}),
    "추세별": ("구독자가 늘고 있는 채널이 얼마나 되는지", {"type": "세로 막대", "x": "추세"}),
    "누적 인플루언서": ("분석한 인플루언서가 쌓인 추이", {"type": "선", "x": "분석일", "cumulative": True}),
    "검토 진행": ("검토 상태별 인원 (신규 → 연락 → 협업)", {"type": "세로 막대", "x": "검토 상태"}),
}
INF_DEFAULT = ["분위기별", "구독자 × 참여율", "분위기 × 규모", "규모별", "많이 추천된 제품", "시청자 고민"]

MEN_FIELDS = {
    "브랜드": ("cat", None), "협찬": ("cat", list(SPONSOR_SHORT.values())), "감정": ("cat", SENTIMENT_COLORS[0]),
    "유형": ("cat", None), "규모": ("cat", TIER_ORDER + ["비공개"]), "상태": ("cat", MENTION_STATUSES),
    "채널": ("cat", None), "영상 (채널 · 제목)": ("cat", None), "게시일": ("date", None), "제품": ("list", None),
    "조회수": ("num", None), "구독자": ("num", None),
}
MEN_PRESETS = {
    "게시일별 언급": ("날짜별로 언급 영상이 몇 개 올라왔는지", {"type": "세로 막대", "x": "게시일"}),
    "브랜드별 언급": ("세 브랜드 중 어디가 많이 언급되는지", {"type": "가로 막대", "x": "브랜드"}),
    "브랜드별 태도": ("브랜드마다 긍정·부정 비율 (막대 전체 = 100%)",
                 {"type": "100% 막대", "x": "브랜드", "color": "감정"}),
    "언급된 제품": ("어떤 제품이 영상에 많이 나오는지 (제품표 기준으로 통일)", {"type": "가로 막대", "x": "제품"}),
    "규모별 조회수": ("어느 규모 채널의 언급이 조회수를 만들었는지",
                 {"type": "세로 막대", "x": "규모", "value": "조회수 합계"}),
    "조회수 상위 영상": ("가장 많이 본 언급 영상 10개",
                   {"type": "가로 막대", "x": "영상 (채널 · 제목)", "value": "조회수 합계", "top": 10}),
    "제품 × 협찬": ("제품별 자발적 언급과 광고 비중", {"type": "히트맵", "x": "협찬", "y": "제품"}),
    "협찬 구분": ("자발적 언급과 광고 영상의 비중", {"type": "가로 막대", "x": "협찬"}),
    "태도": ("우리 제품을 어떻게 이야기했는지", {"type": "가로 막대", "x": "감정"}),
    "언급 방식": ("단독 리뷰인지, 여러 제품 중 하나인지 등", {"type": "가로 막대", "x": "유형"}),
    "대응 진행": ("대응 상태별 영상 수", {"type": "세로 막대", "x": "상태"}),
}
MEN_DEFAULT = ["게시일별 언급", "브랜드별 언급", "브랜드별 태도", "언급된 제품", "규모별 조회수", "조회수 상위 영상"]


def dashboard_grid(df: pd.DataFrame, fields: dict, unit: str, label: str, presets: dict,
                   default: list[str], key: str, list_cols: list[str], list_config: dict, gear) -> dict:
    """All chosen charts on one screen (3 per row). Clicking a mark shows the matching rows above
    the grid; the same filter is returned so other tabs can apply it. `gear` is the slot (a column
    in the KPI row) for the chart picker, so it costs no extra line."""
    pins = cb.pinned(f"{key}_pins")
    gen = st.session_state.get(f"{key}_gen", 0)  # bump to clear every chart's selection
    with gear.popover("⚙️ 그래프 고르기", width="stretch",
                      help="막대·점·칸을 클릭하면 해당 인플루언서/영상만 위에 표로 보입니다. 빈 곳을 클릭하면 해제."):
        picked = st.pills("기본 그래프", list(presets), selection_mode="multi", default=default,
                          key=f"{key}_picked")
        st.caption("원하는 그래프가 없으면 '직접 만들기' 탭에서 만들어 추가하세요.")
    panel = st.container()  # filled after the charts, so it can show what was clicked

    cards = [(n, presets[n][0], presets[n][1], None) for n in picked or []]
    cards += [(p.get("title") or "직접 만든 그래프", "직접 만든 그래프", p, i) for i, p in enumerate(pins)]
    if not cards:
        st.caption("위의 '⚙️ 그래프 고르기'에서 그래프를 하나 이상 고르세요.")
    prev = st.session_state.setdefault(f"{key}_prev", {})
    cols = st.columns(3)
    for i, (name, desc, spec, pin_idx) in enumerate(cards):
        ckey = f"{key}_{gen}_{name}_{pin_idx}"
        with cols[i % 3].container(border=True, height=CARD_HEIGHT, key=f"card_{key}_{i}_{gen}"):
            h = st.columns([6, 1])
            h[0].markdown(f"**{name}**", help=desc)  # description in the ? tooltip: saves a line per card
            if pin_idx is not None and h[1].button("✕", key=f"rm_{ckey}", help="대시보드에서 빼기"):
                cb.save_pinned(f"{key}_pins", [p for j, p in enumerate(pins) if j != pin_idx])
                st.rerun()
            sel = cb.render({**spec, "title": ""}, df, fields, unit, label, FIXED_COLORS, key=ckey)
        if sel is None:
            continue
        if sel != prev.get(ckey):  # this chart's click changed: it becomes the active filter
            prev[ckey] = sel
            if sel:
                st.session_state[f"{key}_drill"] = (name, sel)
            elif (st.session_state.get(f"{key}_drill") or (None,))[0] == name:
                st.session_state[f"{key}_drill"] = None

    active = st.session_state.get(f"{key}_drill")
    with panel:
        if active:
            name, sel = active
            rows = cb.drill(df, fields, sel)
            what = " · ".join(f"{k} = {v}" for k, v in sel.items())
            box = st.container(border=True, key=f"card_drill_{key}")
            # button on the left: the table's hover toolbar sits top-right and would cover it
            c = box.columns([1, 6], vertical_alignment="center")
            if c[0].button("✕ 선택 해제", key=f"{key}_clear", width="stretch"):
                st.session_state[f"{key}_drill"] = None
                st.session_state[f"{key}_gen"] = gen + 1
                st.session_state[f"{key}_prev"] = {}
                st.rerun()
            c[1].markdown(f"**🔎 {what}** — {len(rows)}{'명' if unit == '인플루언서 수' else '건'}  "
                          f"<span style='color:#888'>({name}에서 선택 · 목록 탭에도 적용)</span>",
                          unsafe_allow_html=True)
            box.dataframe(rows[list_cols], hide_index=True, width="stretch", column_config=list_config,
                          height=min(38 + 35 * len(rows), 280))
    return active[1] if active else {}


def page_header(title: str, demo: bool, run_line: str, help: str | None = None) -> None:
    """No page title (the sidebar already says which screen this is): the charts get the space.
    The last-run status goes to the sidebar; `title` is kept for the browser tab only."""
    if demo:
        st.badge("🧪 데모 데이터 (가상)", color="orange")
    if run_line:
        st.sidebar.divider()
        st.sidebar.markdown(f"<div style='color:#5d6052;font-size:.8rem'>{run_line}</div>",
                            unsafe_allow_html=True)


def last_run_line(runs: list[dict], mentions: bool) -> str:
    if not runs:
        return ""
    last = runs[-1]
    icon, label = RUN_STATUS.get(last["status"], ("❔", last["status"]))
    when = last.get("started_at", last["date"])[:16].replace("T", " ")
    s = last.get("stats", {})
    if mentions:
        label = {"found": "새 언급을 찾아 Slack에 보고함", "no_candidates": "새 언급 없음"}.get(last["status"], label)
        return f"마지막 확인 {when} · {icon} {label}"
    return (f"마지막 탐색 {when} · {icon} {label}<br>검토 {s.get('channels_checked', 0)}개 → "
            f"AI 분석 {s.get('analyzed', 0)}개 → 신규 후보 {s.get('found', 0)}명")


def subscriber_line(history: list[list]):
    pts = [(d, s) for d, s in history if s is not None]
    if len(pts) < 2:
        st.caption("구독자 기록이 2일 이상 쌓이면 그래프가 나타납니다.")
        return
    df = pd.DataFrame(pts, columns=["날짜", "구독자"])
    df["날짜"] = pd.to_datetime(df["날짜"])
    chart = (
        alt.Chart(df, title="구독자 수 변화")
        .mark_line(color=BLUE, strokeWidth=2, point=alt.OverlayMarkDef(color=BLUE, size=64, filled=True))
        .encode(
            x=alt.X("날짜:T", title=None, axis=_axis(format="%m/%d")),
            y=alt.Y("구독자:Q", scale=alt.Scale(zero=False), axis=_axis(format=",d")),
            tooltip=[alt.Tooltip("날짜:T", format="%Y-%m-%d"), alt.Tooltip("구독자:Q", format=",")],
        )
        .properties(height=220)
    )
    st.altair_chart(chart, width="stretch")


def count_lists(series: pd.Series, top: int = 15) -> list[tuple[str, int]]:
    c = Counter(x for lst in series for x in lst)
    return c.most_common(top)


# ---- detail -----------------------------------------------------------------

def open_once(table: str, key: str | None) -> bool:
    """True the first run a row is selected in `table`. Selections persist across reruns, so without this
    the popup would pop up again after every filter change or save; a deselect re-arms it."""
    slot = f"_opened_{table}"
    if key is None:
        st.session_state[slot] = None
        return False
    if st.session_state.get(slot) == key:
        return False
    st.session_state[slot] = key
    return True


@st.dialog("인플루언서 상세", width="large")
def detail_dialog(cid: str, state: dict, review: dict, products: dict, demo: bool, store):
    """The influencer detail as a popup: from the list tab, the keyword cards and the mention tabs."""
    detail(cid, state["influencers"][cid], state, review, products, demo, store)


@st.dialog("언급 영상 상세", width="large")
def mention_dialog(vid: str, state: dict, review: dict, products: dict, demo: bool, store):
    mention_detail(vid, state["mentions"][vid], state, review, products, demo, store)


@st.dialog("채널 상세", width="large")
def channel_dialog(cid: str, name: str, videos: pd.DataFrame):
    """A mentioning channel the influencer agent has not analysed yet: its mention videos."""
    st.markdown(f"### {name}")
    st.caption("아직 인플루언서 분석 전인 채널입니다. 다음 인플루언서 탐색 실행 때 우선 분석됩니다.")
    st.markdown(f"[유튜브 채널 열기](https://www.youtube.com/channel/{cid})")
    st.dataframe(videos[["게시일", "영상", "조회수", "감정", "제품"]].sort_values("게시일", ascending=False),
                 hide_index=True, width="stretch",
                 column_config={"조회수": st.column_config.NumberColumn(format="localized"),
                                "영상": st.column_config.TextColumn(width="large"),
                                "제품": st.column_config.ListColumn(width="medium")})


def detail(cid: str, rec: dict, state: dict, review: dict, products: dict, demo: bool, store):
    st.subheader(rec["title"])
    link = f"https://www.youtube.com/channel/{cid}"
    st.markdown(("데모 데이터라 채널 링크가 없습니다." if demo else f"[유튜브 채널 열기]({link})")
                + f"  ·  {rec.get('country') or '국가 미상'}  ·  분석일 {(rec.get('analyzed_at') or '')[:10]}")

    m = st.columns(5)
    m[0].metric("규모", rec["tier"], delta=TIER_RANGE.get(rec["tier"]), delta_color="off",
                delta_arrow="off", help=TIER_HELP)
    m[1].metric("구독자", f"{rec.get('subscribers') or 0:,}")
    m[2].metric("추세", TREND_TEXT.get(rec.get("trend"), rec.get("trend")))
    m[3].metric("참여율", f"{rec.get('engagement_rate', 0):.1%}")
    m[4].metric("협찬 표시 비율", f"{rec.get('sponsored_ratio', 0):.0%}")

    st.markdown(" ".join(f"`#{k}`" for k in rec.get("keywords", [])) or "키워드 없음")
    fan = sum(1 for m in state.get("mentions", {}).values()
              if m["channel_id"] == cid and m["sponsorship"] == "자발적 언급 (추정)")
    if fan:
        st.success(f"광고 표기 없이 우리 브랜드를 언급한 영상이 {fan}건 있는 채널입니다 (브랜드 언급 화면 참고).", icon="🌱")

    # row 1: who they are | what to offer | what we decided (the action sits at the top, not under the email)
    c1, c2, c3 = st.columns([1.25, 1, 1])
    with c1.container(border=True, key=f"card_d_vibe_{cid}"):
        conf = rec.get("vibe_confidence")
        confirmed = review.get(cid, {}).get("vibe")
        if confirmed:
            st.markdown(f"**분위기: {confirmed}** ✅ 담당자 확인"
                        + (f"  ·  AI 판단은 {rec.get('vibe_label', '미분류')}" if confirmed != rec.get("vibe_label") else ""))
        else:
            flag = "  ⚠️ 사람 확인 필요 (오른쪽 '검토 상태'에서 분위기를 확인해 주세요)" if rec.get("needs_review") else ""
            st.markdown(f"**분위기: {rec.get('vibe_label', '미분류')}**"
                        + (f" (확신도 {conf:.0%})" if conf is not None else "") + flag)
        st.markdown(tf.md(tf.vibe_points(rec)))
        with st.expander("AI가 판단한 근거 보기"):
            for e in rec.get("vibe_evidence", []):
                st.markdown(f"- {e}")
            if rec.get("vibe_reason"):
                st.caption(f"분류 이유: {rec['vibe_reason']}")
        st.markdown("**시청자 반응**\n" + tf.md(tf.audience_points(rec)))
        st.markdown("**시청자 고민:** " + (", ".join(rec.get("audience_concerns", [])) or "-"))

    match = rec.get("match", {})
    with c2.container(border=True, key=f"card_d_picks_{cid}"):
        st.markdown("**추천 제품**")
        for p in match.get("picks", []):
            prod = products.get(p["product_id"], {})
            st.markdown(f"- **{prod.get('brand', '')} {prod.get('name', p['product_id'])}**"
                        + ("  _(제품 정보 확인 필요)_" if prod.get("needs_check") else "")
                        + "\n" + tf.md(tf.pick_reasons(p), prefix="    - "))
        if not match.get("picks"):
            st.caption("맞는 제품 없음")
        verdict, cautions = tf.fit(match)
        st.info(f"**적합도:** {verdict}" + ("\n\n" + tf.md(cautions) if cautions else ""), icon="💡")

    with c3.container(border=True, key=f"card_d_review_{cid}"):
        st.markdown("**검토 상태**")
        rv = review.get(cid, {})
        cur = rv.get("status") if rv.get("status") in STATUSES else "신규"
        ai_vibe = rec.get("vibe_label", "미분류")
        confirmed = rv.get("vibe") or ""
        ask_vibe = bool(rec.get("needs_review") or confirmed)  # only for channels the AI was unsure about
        with st.form(f"review_{cid}"):
            status = st.selectbox("상태", STATUSES, index=STATUSES.index(cur))
            vibe = None
            if ask_vibe:
                groups = [g for g in dict.fromkeys(vibe_groups() + [ai_vibe, confirmed, "해당 없음"]) if g]
                vibe = st.selectbox(
                    "분위기 확인 ⚠️" if not confirmed else "분위기 (확인 완료)", groups,
                    index=groups.index(confirmed or ai_vibe),
                    help=f"AI 판단: {ai_vibe}" + (f" (확신도 {conf:.0%})" if conf is not None else "")
                         + ". 맞으면 그대로, 틀리면 맞는 그룹으로 바꿔 저장하세요. 저장하면 '사람 확인 필요'에서 빠지고 "
                           "대시보드·구글시트에 이 분위기로 반영됩니다.")
            memo = st.text_area("메모", rv.get("memo", ""), placeholder="예: 12/10 메일 발송, 답장 대기")
            author = st.text_input("작성자", current_user_email() or st.session_state.get("author", ""),
                                   placeholder="이름 또는 이메일")
            if st.form_submit_button("저장"):
                st.session_state["author"] = author
                try:
                    store.save(cid, rec["title"], status, memo, author,
                               datetime.now(KST).isoformat(timespec="seconds"), extra=vibe)
                    synced = (vibe is not None and store.kind == "sheet" and vibe != confirmed
                              and store.update_export_cells(INFLUENCER_EXPORT_TAB, "channel_id", cid,
                                                            {"분위기": vibe, "사람 확인 필요": ""}))
                except Exception as e:
                    st.error(f"저장하지 못했습니다: {type(e).__name__}: {e}")
                else:
                    load_reviews.clear()
                    st.toast("저장했습니다." + (" 구글시트 '인플루언서 목록'에도 반영했습니다." if synced else ""),
                             icon="✅")
                    st.rerun()
        if rv.get("updated_at"):
            who = f" · {rv['updated_by']}" if rv.get("updated_by") else ""
            st.caption(f"마지막 수정 {rv['updated_at'][:16].replace('T', ' ')}{who}")

    # row 2: the email to send | their history
    e1, e2 = st.columns([1.25, 2])
    with e1.container(border=True, key=f"card_d_email_{cid}"):
        email = match.get("email", {})
        st.markdown(f"**제안 메일 초안** ({email.get('language', '?')}) — 검토 후 직접 발송하세요")
        contact = ", ".join(rec.get("public_emails", [])) or "채널 소개에 공개 이메일 없음"
        st.caption(f"연락처: {contact}")
        st.code(email.get("subject", ""), language=None)
        st.code(email.get("body", ""), language=None, wrap_lines=True)
    with e2.container(border=True, key=f"card_d_history_{cid}"):
        prods = rec.get("reviewed_products", [])
        st.markdown("**최근 리뷰한 제품**")
        if prods:
            st.dataframe(pd.DataFrame([{"브랜드": p["brand"], "제품": p["product"],
                                        "협찬": "예" if p["sponsored"] else "", "영상": p["video_title"]}
                                       for p in prods]), hide_index=True, width="stretch")
        else:
            st.caption("확인된 제품 없음")
        subscriber_line(state.get("subscriber_history", {}).get(cid, []))


# ---- brand mentions page ------------------------------------------------------

def manual_products(review: dict, vid: str) -> list[str]:
    """Products a marketer entered for this video (they win over the agent's text matching)."""
    raw = (review.get(vid) or {}).get("products") or ""
    return [p.strip() for p in raw.split(",") if p.strip()]


def mention_frame(state: dict, review: dict, products: dict) -> pd.DataFrame:
    rows = []
    for vid, m in state.get("mentions", {}).items():
        ai = m.get("ai") or {}
        prods = manual_products(review, vid) or pn.mention_products(ai, products, pn.mention_brand(m))[0]
        rows.append({
            "id": vid,
            "영상": m["title"],
            "채널": m["channel"],
            "channel_id": m["channel_id"],
            "브랜드": pn.mention_brand(m) or "여러 브랜드",
            "협찬": SPONSOR_SHORT.get(m["sponsorship"], m["sponsorship"]),
            "영상 (채널 · 제목)": f"{m['channel']} · {m['title'][:28]}",
            "규모": m.get("tier", "비공개"),
            "구독자": m.get("subscribers") or 0,
            "조회수": m.get("views", 0),
            "구분": m["sponsorship"],
            "감정": ai.get("sentiment") or "AI 확인 안 함",
            "유형": ai.get("mention_type") or "-",
            "제품": prods,
            "게시일": (m.get("published_at") or "")[:10],
            "확인일": (m.get("found_at") or "")[:10],
            "상태": review.get(vid, {}).get("status", "신규"),
            "분석된 인플루언서": m["channel_id"] in state.get("influencers", {}),
        })
    return pd.DataFrame(rows)


def mention_detail(vid: str, m: dict, state: dict, review: dict, products: dict, demo: bool, store):
    ai = m.get("ai") or {}
    st.subheader(m["title"])
    st.markdown(("데모 데이터라 영상 링크가 없습니다." if demo else f"[유튜브에서 영상 보기]({m['url']})")
                + f"  ·  게시 {m.get('published_at', '')[:10]}  ·  채널 **{m['channel']}**")
    c = st.columns(4)
    c[0].metric("조회수", f"{m.get('views', 0):,}")
    c[1].metric("좋아요", f"{m.get('likes', 0):,}")
    c[2].metric("채널 규모", f"{m.get('tier', '비공개')}", delta=TIER_RANGE.get(m.get("tier", "비공개")),
                delta_color="off", delta_arrow="off", help=TIER_HELP)
    c[3].metric("구독자", f"{m['subscribers']:,}" if m.get("subscribers") is not None else "비공개")

    left, right = st.columns([3, 2])
    with left:
        st.markdown(f"**협찬 구분: {SPONSOR_TEXT.get(m['sponsorship'], m['sponsorship'])}**")
        if m.get("disclosure"):
            st.caption("근거: " + ", ".join(m["disclosure"]))
        else:
            st.caption("제목·설명에 광고 표시가 없고 유튜브 '유료 광고 포함' 표시도 없습니다. "
                       "영상 속 음성 고지는 확인할 수 없으니 필요하면 직접 확인하세요.")
        if ai:
            st.markdown(f"**AI 요약** ({ai.get('sentiment', '')} · {ai.get('mention_type', '')})")
            st.markdown(tf.md(tf.mention_points(ai)))
            st.markdown(f"**시청자 반응:** {ai.get('audience_reaction', '')}")
            prods, originals = pn.mention_products(ai, products, pn.mention_brand(m))
            manual = manual_products(review, vid)
            st.markdown("**언급된 제품:** " + (", ".join(manual) + " ✍️ 담당자 입력" if manual
                                                else ", ".join(prods) or "특정 안 됨"))
            if originals:
                st.caption("제품표에 없는 제품 (영상 속 표기): " + ", ".join(originals))
            if ai.get("sponsorship_evidence") and ai["sponsorship_evidence"] != "표시 없음":
                st.caption(f"AI가 찾은 협찬 관련 문구: {ai['sponsorship_evidence']}")
        else:
            st.caption("AI 확인을 하지 않은 영상입니다 (실행당 한도 초과 등).")
        st.caption("검색에 걸린 브랜드명: " + ", ".join(m.get("matched_terms", [])))
        others = [o for k, o in state.get("mentions", {}).items() if o["channel_id"] == m["channel_id"] and k != vid]
        if others:
            st.markdown(f"**이 채널의 다른 언급 {len(others)}건**")
            for o in sorted(others, key=lambda o: o.get("published_at", ""), reverse=True)[:5]:
                st.markdown(f"- {o.get('published_at', '')[:10]} {o['title']} ({o['sponsorship']})")
        if m["channel_id"] in state.get("influencers", {}):
            st.info("이 채널은 인플루언서 탐색에서도 분석됐습니다. 왼쪽 '화면'에서 인플루언서 탐색을 열어 보세요.", icon="🔗")

    with right:
        st.markdown("**대응 상태**")
        rv = review.get(vid, {})
        cur = rv.get("status") if rv.get("status") in MENTION_STATUSES else "신규"
        auto = pn.mention_products(ai, products, pn.mention_brand(m))[0]
        manual = manual_products(review, vid)
        options = list(dict.fromkeys([pn.catalog_name(p, products) for p in products]
                                     + [f"{p['brand']} {p['name']} (목록 외)" for p in pn.OFF_CATALOG]
                                     + auto + manual))
        with st.form(f"mreview_{vid}"):
            status = st.selectbox("상태", MENTION_STATUSES, index=MENTION_STATUSES.index(cur))
            picked = st.multiselect(
                "언급된 제품 (담당자 확인)", options, default=manual or auto, accept_new_options=True,
                placeholder="영상을 보고 제품을 고르거나 직접 입력",
                help="설명·태그·자막에 제품명이 없어 AI가 특정하지 못한 영상은 영상을 보고 여기서 고쳐 주세요. "
                     "저장하면 대시보드 그래프와 구글시트('브랜드 언급 목록' 탭)에 바로 반영됩니다.")
            memo = st.text_area("메모", rv.get("memo", ""), placeholder="예: 감사 DM 보냄, 다음 신제품 시딩 후보")
            author = st.text_input("작성자", current_user_email() or st.session_state.get("author", ""),
                                   placeholder="이름 또는 이메일")
            if st.form_submit_button("저장"):
                st.session_state["author"] = author
                # keep the column empty while the marketer agrees with the agent, so later runs can still improve it
                entered = "" if picked == auto else ", ".join(picked)
                try:
                    store.save(vid, m["title"][:100], status, memo, author,
                               datetime.now(KST).isoformat(timespec="seconds"), extra=entered)
                    synced = (store.kind == "sheet" and picked != (manual or auto)
                              and store.update_export_cells(MENTION_EXPORT_TAB, "video_id", vid,
                                                            {"언급된 제품": ", ".join(picked)}))
                except Exception as e:
                    st.error(f"저장하지 못했습니다: {type(e).__name__}: {e}")
                else:
                    load_reviews.clear()
                    st.toast("저장했습니다." + (" 구글시트 '브랜드 언급 목록'에도 반영했습니다." if synced else ""),
                             icon="✅")
                    st.rerun()
        if rv.get("updated_at"):
            who = f" · {rv['updated_by']}" if rv.get("updated_by") else ""
            st.caption(f"마지막 수정 {rv['updated_at'][:16].replace('T', ' ')}{who}")


def mention_page(state: dict, review: dict, products: dict, demo: bool, store):
    page_header("브랜드 언급 모니터링", demo, last_run_line(state.get("mention_runs", []), True),
                help="유튜브에서 우리 브랜드를 언급한 영상을 찾아, 광고 표시가 없는 자발적 언급과 협찬 영상을 나눠 봅니다.")
    df = mention_frame(state, review, products)
    if df.empty:
        st.info("아직 찾은 언급 영상이 없습니다. GitHub Actions에서 mentions 작업을 실행하면 여기에 쌓입니다.")
        return

    f = st.columns([1.1, 1.3, 1, 1.6, 1.2, 2.2], vertical_alignment="center")
    period = f[0].selectbox("게시일", ["최근 7일", "최근 30일", "전체"], index=1, label_visibility="collapsed",
                            format_func=lambda p: "게시일: " + p)
    sel_kind = f[1].multiselect("협찬 구분", SPONSOR_ORDER, placeholder="협찬 구분", label_visibility="collapsed")
    sel_sent = f[2].multiselect("감정", sorted(df["감정"].unique()), placeholder="감정",
                                label_visibility="collapsed")
    sel_prod = f[3].multiselect("제품", sorted({p for lst in df["제품"] for p in lst}), placeholder="제품",
                                label_visibility="collapsed")
    sel_status = f[4].multiselect("대응 상태", MENTION_STATUSES, placeholder="대응 상태",
                                  label_visibility="collapsed")
    query = f[5].text_input("검색", placeholder="🔍 영상 제목, 채널명", label_visibility="collapsed")

    view = df.copy()
    if period != "전체":
        days = 7 if period == "최근 7일" else 30
        view = view[view["게시일"] >= (datetime.now(KST) - timedelta(days=days)).strftime("%Y-%m-%d")]
    if sel_kind:
        view = view[view["구분"].isin(sel_kind)]
    if sel_sent:
        view = view[view["감정"].isin(sel_sent)]
    if sel_prod:
        view = view[view["제품"].apply(lambda ps: any(p in ps for p in sel_prod))]
    if sel_status:
        view = view[view["상태"].isin(sel_status)]
    if query:
        q = query.strip().lower()
        view = view[view["영상"].str.lower().str.contains(q, regex=False) | view["채널"].str.lower().str.contains(q, regex=False)]
    t_over, t_videos, t_channels, t_build, t_runs = st.tabs(
        ["📊 대시보드", "언급 영상", "언급한 채널", "🛠️ 직접 만들기", "실행 기록"])
    organic = view[view["구분"] == SPONSOR_ORDER[0]]
    with t_build:
        cb.builder(view, MEN_FIELDS, "영상 수", "채널", FIXED_COLORS, "men_pins")
    with t_over:
        checked = view[view["감정"] != "AI 확인 안 함"]
        k = st.columns([1, 1, 1, 1, 0.75], vertical_alignment="center")
        k[0].metric("언급 영상" + (f" (전체 {len(df)}건 중)" if len(view) != len(df) else ""), f"{len(view)}건")
        k[1].metric("자발적 언급 (추정)", f"{len(organic)}건")
        k[2].metric("언급 영상 총 조회수", f"{int(view['조회수'].sum()):,}")
        k[3].metric("긍정 비율", f"{(checked['감정'] == '긍정').mean():.0%}" if len(checked) else "-",
                    help="AI가 확인한 영상 중 우리 제품을 긍정적으로 이야기한 비율")
        runs = state.get("mention_runs", [])
        if runs and runs[-1].get("error"):
            st.error(runs[-1]["error"])
        picked = dashboard_grid(view, MEN_FIELDS, "영상 수", "채널", MEN_PRESETS, MEN_DEFAULT, "men",
                                ["게시일", "영상", "채널", "규모", "조회수", "협찬", "감정", "제품", "상태"],
                                {"조회수": st.column_config.NumberColumn(format="localized"),
                                 "제품": st.column_config.ListColumn()}, gear=k[4])
    if picked:
        view = cb.drill(view, MEN_FIELDS, picked)
        organic = view[view["구분"] == SPONSOR_ORDER[0]]

    with t_videos:
        if picked:
            st.info("대시보드에서 클릭한 조건으로 걸러 보는 중: "
                    + " · ".join(f"{k} = {v}" for k, v in picked.items()), icon="🔎")
        table = view[["게시일", "영상", "채널", "규모", "조회수", "구분", "감정", "제품", "상태"]].copy()
        table["구분"] = table["구분"].map(lambda s: SPONSOR_TEXT.get(s, s))
        ordered = view.sort_values("게시일", ascending=False)
        table = table.loc[ordered.index]
        st.caption("행을 클릭하면 AI 요약, 제품 입력, 대응 상태 입력란이 팝업 창으로 열립니다.")
        event = st.dataframe(
            table, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
            height=fill_height(TABLE_TOP + (60 if picked else 0), len(table)),
            column_config={"조회수": st.column_config.NumberColumn(format="localized"),
                           "영상": st.column_config.TextColumn(width="large"),
                           "제품": st.column_config.ListColumn(width="medium")},
        )
        vid = ordered.iloc[event.selection.rows[0]]["id"] if event.selection.rows else None
        if open_once("mentions", vid):
            mention_dialog(vid, state, review, products, demo, store)

    with t_channels:
        st.caption("협찬 표시 없이 우리 브랜드를 언급한 채널입니다. 시딩·협업 1순위 후보로 볼 수 있어요. "
                   "이 채널들은 인플루언서 탐색 실행 때 우선 분석됩니다.")
        if organic.empty:
            st.caption("해당 기간에 자발적 언급 채널이 없습니다.")
        else:
            ch = (organic.groupby(["channel_id", "채널"], as_index=False)
                  .agg(언급_영상=("id", "count"), 조회수_합계=("조회수", "sum"), 최근_게시일=("게시일", "max"),
                       규모=("규모", "first"), 구독자=("구독자", "max"), 분석됨=("분석된 인플루언서", "max"))
                  .sort_values(["언급_영상", "조회수_합계"], ascending=False))
            ch["분석됨"] = ch["분석됨"].map(lambda x: "✅ 인플루언서 분석 있음" if x else "")
            ch_event = st.dataframe(ch.drop(columns="channel_id").rename(columns={
                "언급_영상": "자발적 언급 영상", "조회수_합계": "조회수 합계", "최근_게시일": "최근 언급"}),
                hide_index=True, width="stretch", height=fill_height(TABLE_TOP, len(ch)),
                on_select="rerun", selection_mode="single-row", key="mention_channels",
                column_config={"조회수 합계": st.column_config.NumberColumn(format="localized"),
                               "구독자": st.column_config.NumberColumn(format="localized")})
            sel = ch.iloc[ch_event.selection.rows[0]] if ch_event.selection.rows else None
            if open_once("channels", None if sel is None else sel["channel_id"]):
                if sel["channel_id"] in state.get("influencers", {}):
                    # analysed channel: the full influencer detail, saved to the influencer review tab
                    inf_store, _ = get_store(demo)
                    try:
                        inf_review = load_reviews(inf_store, f"{inf_store.kind}:{getattr(inf_store, 'path', '')}:"
                                                             "인플루언서 탐색")
                    except Exception:
                        inf_review = {}
                    detail_dialog(sel["channel_id"], state, inf_review, products, demo, inf_store)
                else:
                    channel_dialog(sel["channel_id"], sel["채널"], organic[organic["channel_id"] == sel["channel_id"]])

    with t_runs:
        runs = state.get("mention_runs", [])
        if not runs:
            st.caption("실행 기록 없음")
        else:
            st.dataframe(pd.DataFrame([{
                "날짜": r["date"],
                "결과": " ".join(RUN_STATUS.get(r["status"], ("", r["status"]))),
                "확인한 영상": r.get("stats", {}).get("videos_checked", 0),
                "언급": r.get("stats", {}).get("found", 0),
                "자발적": r.get("stats", {}).get("organic", 0),
                "YouTube 할당량": r.get("stats", {}).get("youtube_quota", 0),
                "AI 호출": r.get("stats", {}).get("ai_calls", 0),
                "오류": r.get("error") or "",
            } for r in reversed(runs)]), hide_index=True, width="stretch")


# ---- page -------------------------------------------------------------------

with st.sidebar:
    mode = st.radio("화면", ["인플루언서 탐색", "브랜드 언급"], horizontal=True)
    mentions_mode = mode == "브랜드 언급"
    st.header("📣 브랜드 언급" if mentions_mode else "🔎 인플루언서 탐색")
    # demo data stays in the repo (data/demo_*.json) but the switch is hidden on the team page;
    # set SHOW_DEMO_TOGGLE = True to bring it back for screenshots or a fresh deploy without data
    demo = (st.toggle("데모 데이터 보기", value=not STATE.exists(),
                      help="실제 탐색 결과가 없을 때 화면 구성을 확인하는 가상 데이터입니다.")
            if SHOW_DEMO_TOGGLE else False)
    size_to_window()  # invisible; sizes the chart cards to this browser window
    st.divider()
    run_panel()

    store, store_error = get_store(demo, mentions=mentions_mode)
    st.divider()
    st.caption("검토 상태·메모 저장 위치")
    if store.kind == "sheet":
        st.markdown("🟢 팀 공유 구글시트")
    elif demo:
        st.markdown("🧪 데모용 로컬 파일")
    else:
        st.markdown("🟡 이 서버의 로컬 파일 (재배포 시 사라짐)")
    if store_error:
        st.error(store_error)

    # one-time move of reviews saved before the sheet was connected
    if store.kind == "sheet" and not mentions_mode and LOCAL_REVIEW.exists():
        local = LocalReviewStore(LOCAL_REVIEW).load()
        if local and st.button(f"로컬 기록 {len(local)}건을 시트로 옮기기"):
            existing = store.load()
            moved = 0
            for cid, r in local.items():
                if cid not in existing:
                    store.save(cid, r.get("channel", ""), r.get("status", "신규"), r.get("memo", ""),
                               r.get("updated_by", ""), r.get("updated_at", ""))
                    moved += 1
            LOCAL_REVIEW.rename(LOCAL_REVIEW.with_suffix(".migrated.json"))
            load_reviews.clear()
            st.success(f"{moved}건을 옮겼습니다 (시트에 이미 있던 {len(local) - moved}건은 시트 기록 유지).")

state_path = DEMO_STATE if demo else STATE
state = read_json(state_path, {"influencers": {}, "runs": [], "subscriber_history": {}})
try:
    review = load_reviews(store, f"{store.kind}:{getattr(store, 'path', '')}:{mode}")
except Exception as e:
    st.error(f"검토 기록을 불러오지 못했습니다: {type(e).__name__}: {e}")
    review = {}
products = load_products((ROOT / "products.yaml").stat().st_mtime)

if mentions_mode:
    mention_page(state, review, products, demo, store)
    st.stop()

page_header("인플루언서 탐색 대시보드", demo, last_run_line(state.get("runs", []), False))
if not state["influencers"]:
    st.info("아직 분석된 인플루언서가 없습니다. 탐색 에이전트가 실행되면 여기에 쌓입니다.")

df = build_frame(state, review, products)
if df.empty:
    st.stop()

# filters: one compact row (labels live in the placeholders) so the charts fit on the first screen
f = st.columns([1.2, 1, 1.3, 1.3, 1.1, 1.9, 1.1, 1.0], vertical_alignment="center")
sel_tier = f[0].multiselect("규모", TIER_ORDER, placeholder="규모", label_visibility="collapsed",
                            format_func=lambda t: f"{t} ({TIER_RANGE[t]})", help=TIER_HELP)
sel_trend = f[1].multiselect("추세", ["상승", "정체", "하락", "판단 불가"], placeholder="추세",
                             label_visibility="collapsed")
sel_vibe = f[2].multiselect("분위기", sorted(df["분위기"].unique()), placeholder="분위기",
                            label_visibility="collapsed")
sel_brand = f[3].multiselect("추천 브랜드", sorted({b for lst in df["추천 브랜드"] for b in lst}),
                             placeholder="추천 브랜드", label_visibility="collapsed")
sel_status = f[4].multiselect("검토 상태", STATUSES, placeholder="검토 상태", label_visibility="collapsed")
query = f[5].text_input("검색", placeholder="🔍 채널명·키워드·시청자 고민", label_visibility="collapsed")
period = f[6].selectbox("분석일", ["전체", "최근 7일", "최근 30일"], label_visibility="collapsed",
                        format_func=lambda p: "분석일: " + p)
only_review = f[7].checkbox("확인 필요", value=False, help="AI 판단이 애매해 사람이 확인해야 하는 채널만")

view = df.copy()
if sel_tier:
    view = view[view["규모"].isin(sel_tier)]
if sel_trend:
    view = view[view["추세"].isin(sel_trend)]
if sel_vibe:
    view = view[view["분위기"].isin(sel_vibe)]
if sel_brand:
    view = view[view["추천 브랜드"].apply(lambda b: any(x in b for x in sel_brand))]
if sel_status:
    view = view[view["검토 상태"].isin(sel_status)]
if query:
    q = query.strip().lower()
    view = view[view.apply(lambda r: q in r["채널"].lower()
                           or any(q in k.lower() for k in r["키워드"] + r["시청자 고민"]), axis=1)]
if period != "전체":
    days = 7 if period == "최근 7일" else 30
    cutoff = (datetime.now(KST) - timedelta(days=days)).strftime("%Y-%m-%d")
    view = view[view["분석일"] >= cutoff]
if only_review:
    view = view[view["확인 필요"]]

tab_over, tab_list, tab_kw, tab_build, tab_runs = st.tabs(
    ["📊 대시보드", "인플루언서 목록", "키워드로 보기", "🛠️ 직접 만들기", "실행 기록"])

with tab_build:
    cb.builder(view, INF_FIELDS, "인플루언서 수", "채널", FIXED_COLORS, "inf_pins")

with tab_over:
    week_ago = (datetime.now(KST) - timedelta(days=7)).strftime("%Y-%m-%d")
    k = st.columns([1, 1, 1, 1, 0.75], vertical_alignment="center")
    k[0].metric("인플루언서" + (f" (전체 {len(df)}명 중)" if len(view) != len(df) else ""), f"{len(view)}명")
    k[1].metric("최근 7일 신규", f"{int((view['분석일'] >= week_ago).sum())}명")
    k[2].metric("상승 추세", f"{int((view['추세'] == '상승').sum())}명")
    k[3].metric("사람 확인 필요", f"{int(view['확인 필요'].sum())}명")
    runs = state.get("runs", [])
    if runs and runs[-1].get("error"):
        st.error(runs[-1]["error"])

    picked = dashboard_grid(view, INF_FIELDS, "인플루언서 수", "채널", INF_PRESETS, INF_DEFAULT, "inf",
                            ["채널", "규모", "구독자", "참여율", "분위기", "추천 제품", "검토 상태"],
                            {"구독자": st.column_config.NumberColumn(format="localized"),
                             "참여율": st.column_config.NumberColumn(format="%.1f%%"),
                             "추천 제품": st.column_config.ListColumn()}, gear=k[4])
if picked:
    view = cb.drill(view, INF_FIELDS, picked)

with tab_list:
    if picked:
        st.info("대시보드에서 클릭한 조건으로 걸러 보는 중: "
                + " · ".join(f"{k} = {v}" for k, v in picked.items()), icon="🔎")
    table = view[["채널", "규모", "구독자", "추세", "참여율", "분위기", "키워드", "추천 제품", "검토 상태", "분석일"]].copy()
    table["추세"] = table["추세"].map(lambda t: TREND_TEXT.get(t, t))
    table["분위기"] = [v + (" ⚠️" if r else "") for v, r in zip(view["분위기"], view["확인 필요"])]
    st.caption("행을 클릭하면 상세 정보, 추천 제품, 제안 메일 초안이 팝업 창으로 열립니다.")
    event = st.dataframe(
        table, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
        height=fill_height(TABLE_TOP + (60 if picked else 0), len(table)),
        column_config={
            "규모": st.column_config.TextColumn(help=TIER_HELP),
            "구독자": st.column_config.NumberColumn(format="localized"),
            "참여율": st.column_config.NumberColumn(format="%.1f%%"),
            "키워드": st.column_config.ListColumn(width="medium"),
            "추천 제품": st.column_config.ListColumn(width="medium"),
        },
    )
    rows = event.selection.rows
    cid = view.iloc[rows[0]]["id"] if rows else None
    if open_once("list", cid):
        detail_dialog(cid, state, review, products, demo, store)

with tab_kw:
    top_kw = [k for k, _ in count_lists(view["키워드"], top=40)]
    picked = st.pills("키워드를 고르면 해당 인플루언서만 보여 줍니다 (여러 개 선택 시 모두 포함)",
                      top_kw, selection_mode="multi")
    subset = view if not picked else view[view["키워드"].apply(lambda ks: all(p in ks for p in picked))]
    st.caption(f"{len(subset)}명")
    st.caption("카드의 채널 이름을 누르면 인플루언서 목록과 같은 상세 정보(추천 제품, 검토 상태, 메일 초안)가 열립니다.")
    cols = st.columns(3)
    for i, (_, r) in enumerate(subset.iterrows()):
        rec = state["influencers"][r["id"]]
        with cols[i % 3].container(border=True):
            if st.button(f"**{r['채널']}** ↗", key=f"kw_open_{r['id']}", type="tertiary"):
                detail_dialog(r["id"], state, review, products, demo, store)
            st.markdown(f"{r['규모']} · {r['구독자']:,}명 · {TREND_TEXT.get(r['추세'], r['추세'])}")
            st.markdown(" ".join(f"`#{k}`" for k in r["키워드"]))
            st.caption(tf.md(tf.vibe_points(rec)[:2], prefix="· "))
            if r["추천 제품"]:
                st.markdown("추천: " + ", ".join(r["추천 제품"]))

with tab_runs:
    runs = state.get("runs", [])
    if not runs:
        st.caption("실행 기록 없음")
    else:
        st.dataframe(pd.DataFrame([{
            "날짜": r["date"],
            "결과": " ".join(RUN_STATUS.get(r["status"], ("", r["status"]))),
            "검토 채널": r.get("stats", {}).get("channels_checked", 0),
            "AI 분석": r.get("stats", {}).get("analyzed", 0),
            "신규 후보": r.get("stats", {}).get("found", 0),
            "YouTube 할당량": r.get("stats", {}).get("youtube_quota", 0),
            "AI 호출": r.get("stats", {}).get("ai_calls", 0),
            "오류": r.get("error") or "",
        } for r in reversed(runs)]), hide_index=True, width="stretch")
