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
import yaml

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

BLUE = "#257de0"     # single-series mark color (reference palette slot 1)
GRID = "#e7e7e7"
TIER_ORDER = ["나노", "마이크로", "매크로", "메가"]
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
  .block-container {padding-top: 2.2rem;}
  /* KPI numbers as cards */
  [data-testid="stMetric"] {border: 1px solid rgba(128,128,128,.25); border-radius: .6rem; padding: .7rem 1rem;}
  [data-testid="stMetricValue"] {font-size: 1.6rem;}
  /* chart picker buttons a little tighter */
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


@st.cache_resource(show_spinner="구글시트에 연결하는 중…")
def connect_sheet(sheet: str, tab: str, _info: dict) -> SheetReviewStore:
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
        return connect_sheet(sheet, MENTION_TAB if mentions else TAB, info), None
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
            st.success(f"**{cmd}** 실행이 끝났습니다. 결과는 Slack에 왔고, 이 화면에는 1~2분 안에 반영됩니다 "
                       "(안 보이면 '새로고침').", icon="✅")
        else:
            st.error(f"**{cmd}** 실행이 {ACTION_STATUS.get(concl, concl)} 상태로 끝났습니다. [로그 보기]({url})")
    busy = next((r for r in runs if r.active), None)
    starting = time.time() - st.session_state.get("dispatched_at", 0) < 90  # GitHub lists a new run after a few s
    if busy or starting:
        live_progress(client)
    for cmd, label, cost in RUN_BUTTONS:
        with st.popover(label, disabled=bool(busy or starting), width="stretch"):
            st.caption(cost)
            st.caption("결과는 Slack으로 오고, 끝난 뒤 '새로고침'을 누르면 이 화면에도 반영됩니다.")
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
            "분위기": r.get("vibe_label", "미분류"),
            "확인 필요": bool(r.get("needs_review")),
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


def hbar(counts: list[tuple[str, int]], title: str, unit: str = "인플루언서 수", fmt: str = "d"):
    if not counts:
        st.caption(f"{title}: 데이터 없음")
        return
    df = pd.DataFrame(counts, columns=["항목", unit])
    axis = _axis(tickMinStep=1, format=fmt) if fmt == "d" else _axis(format=fmt)
    chart = (
        alt.Chart(df, title=title)
        .mark_bar(color=BLUE, cornerRadiusEnd=4)
        .encode(
            x=alt.X(f"{unit}:Q", title=unit, axis=axis),
            y=alt.Y("항목:N", sort="-x", title=None, scale=alt.Scale(paddingInner=0.35),
                    axis=alt.Axis(grid=False, labelLimit=280)),
            tooltip=[alt.Tooltip("항목:N"), alt.Tooltip(f"{unit}:Q", format=",.1f" if fmt != "d" else ",d")],
        )
        .properties(height=alt.Step(28))  # fixed row height, so short lists don't get squashed
    )
    st.altair_chart(chart, width="stretch")


def vbar(labels: list[str], values: list[int], title: str, unit: str):
    """Counts over a fixed, meaningful order (tiers, review steps): every category shown, even zero."""
    data = pd.DataFrame({"항목": labels, unit: values})
    chart = (
        alt.Chart(data, title=title)
        .mark_bar(color=BLUE, cornerRadiusTopLeft=4, cornerRadiusTopRight=4, size=36)
        .encode(
            x=alt.X("항목:N", sort=labels, title=None, axis=alt.Axis(labelAngle=0, grid=False)),
            y=alt.Y(f"{unit}:Q", title=None, axis=_axis(tickMinStep=1, format=",d")),
            tooltip=["항목", alt.Tooltip(f"{unit}:Q", format=",d")],
        )
        .properties(height=240)
    )
    st.altair_chart(chart, width="stretch")


def tier_bar(df: pd.DataFrame):
    counts = df["규모"].value_counts()
    vbar(TIER_ORDER, [int(counts.get(t, 0)) for t in TIER_ORDER], "규모별 인플루언서", "인플루언서 수")


# categorical slots 1-3 of the reference palette + neutral gray for "unknown"
TREND_COLORS = (["상승", "정체", "하락", "판단 불가"], [BLUE, "#00b894", "#f47230", "#a3a3a3"])
# diverging: positive (blue) -> neutral gray -> negative (orange); unchecked is a pale gray
SENTIMENT_COLORS = (["긍정", "혼합", "중립", "부정", "AI 확인 안 함"],
                    [BLUE, "#8fbcef", "#b5b5b5", "#f47230", "#e3e3e3"])


def scatter_reach(view: pd.DataFrame):
    d = view[view["구독자"] > 0]
    if d.empty:
        st.caption("구독자 × 참여율: 데이터 없음")
        return
    domain, colors = TREND_COLORS
    chart = (
        alt.Chart(d, title="구독자 × 참여율 (오른쪽 위일수록 크고 반응 좋은 채널)")
        .mark_circle(size=110, opacity=0.9, stroke="white", strokeWidth=2)
        .encode(
            x=alt.X("구독자:Q", scale=alt.Scale(type="log"), axis=_axis(format="~s"), title="구독자 (로그)"),
            y=alt.Y("참여율:Q", title="참여율 (%)", axis=_axis()),
            color=alt.Color("추세:N", scale=alt.Scale(domain=domain, range=colors),
                            legend=alt.Legend(orient="top", title=None)),
            tooltip=["채널", "규모", alt.Tooltip("구독자:Q", format=","), alt.Tooltip("참여율:Q", format=".1f"),
                     "추세", "분위기"],
        )
        .properties(height=300)
    )
    st.altair_chart(chart, width="stretch")


def heatmap(d: pd.DataFrame, row: str, col: str, col_order: list[str], title: str, unit: str):
    """Count of rows per (row, col) cell; one-hue sequential color, number printed in each cell."""
    if d.empty:
        st.caption(f"{title}: 데이터 없음")
        return
    counts = d.groupby([row, col]).size().reset_index(name=unit)
    cols = [c for c in col_order if c in set(counts[col])] + sorted(set(counts[col]) - set(col_order))
    base = alt.Chart(counts, title=title).encode(
        x=alt.X(f"{col}:N", sort=cols, title=None, scale=alt.Scale(paddingInner=0),
                axis=alt.Axis(labelAngle=0, orient="top", labelLimit=90)),
        y=alt.Y(f"{row}:N", title=None, axis=alt.Axis(labelLimit=220)),
    )
    peak = max(int(counts[unit].max()), 1)
    rect = base.mark_rect(cornerRadius=4, stroke="white", strokeWidth=2).encode(
        color=alt.Color(f"{unit}:Q", scale=alt.Scale(scheme="blues", domain=[0, peak]), legend=None),
        tooltip=[row, col, f"{unit}:Q"],
    )
    text = base.mark_text(fontSize=13).encode(
        text=f"{unit}:Q",
        color=alt.condition(f"datum['{unit}'] > {peak / 2}", alt.value("white"), alt.value("#191919")),
    )
    st.altair_chart((rect + text).properties(height=alt.Step(34), width=alt.Step(92)), width="content")


def stacked_share(d: pd.DataFrame, row: str, part: str, colors: tuple[list, list], title: str):
    """Share of each part within a row (100% bars), so rows of different size compare fairly."""
    if d.empty:
        st.caption(f"{title}: 데이터 없음")
        return
    counts = d.groupby([row, part]).size().reset_index(name="영상 수")
    domain, rng = colors
    chart = (
        alt.Chart(counts, title=title)
        .mark_bar(stroke="white", strokeWidth=2)
        .encode(
            x=alt.X("영상 수:Q", stack="normalize", title=None, axis=_axis(format="%")),
            y=alt.Y(f"{row}:N", title=None, scale=alt.Scale(paddingInner=0.3), axis=alt.Axis(labelLimit=220)),
            color=alt.Color(f"{part}:N", scale=alt.Scale(domain=domain, range=rng),
                            legend=alt.Legend(orient="top", title=None)),
            order=alt.Order("sort_key:Q"),
            tooltip=[row, part, "영상 수:Q"],
        )
        .transform_calculate(sort_key=f"indexof({json.dumps(domain, ensure_ascii=False)}, datum['{part}'])")
        .properties(height=alt.Step(34))
    )
    st.altair_chart(chart, width="stretch")


def cumulative_line(dates: pd.Series, title: str, unit: str):
    dates = dates[dates != ""]
    if dates.nunique() < 2:
        st.caption(f"{title}: 이틀 이상 기록이 쌓이면 나타납니다.")
        return
    per_day = dates.value_counts().sort_index()
    df = pd.DataFrame({"날짜": pd.to_datetime(per_day.index), unit: per_day.cumsum().values})
    chart = (
        alt.Chart(df, title=title)
        .mark_line(color=BLUE, strokeWidth=2, interpolate="step-after",
                   point=alt.OverlayMarkDef(color=BLUE, size=64, filled=True))
        .encode(
            x=alt.X("날짜:T", title=None, axis=_axis(format="%m/%d")),
            y=alt.Y(f"{unit}:Q", title=None, axis=_axis(tickMinStep=1, format="d")),
            tooltip=[alt.Tooltip("날짜:T", format="%Y-%m-%d"), f"{unit}:Q"],
        )
        .properties(height=240)
    )
    st.altair_chart(chart, width="stretch")


def chart_picker(charts: dict, default: list[str], key: str) -> None:
    """Let the marketer pick which charts to see; picks are kept while the page is open."""
    picked = st.pills("보고 싶은 그래프를 고르세요", list(charts), selection_mode="multi",
                      default=default, key=key)
    if not picked:
        st.caption("위에서 그래프를 하나 이상 고르면 여기에 나타납니다.")
        return
    cols = st.columns(2)
    for i, name in enumerate(picked):
        desc, draw = charts[name]
        with cols[i % 2].container(border=True):
            st.caption(desc)
            draw()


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

def detail(cid: str, rec: dict, state: dict, review: dict, products: dict, demo: bool, store):
    st.subheader(rec["title"])
    link = f"https://www.youtube.com/channel/{cid}"
    st.markdown(("데모 데이터라 채널 링크가 없습니다." if demo else f"[유튜브 채널 열기]({link})")
                + f"  ·  {rec.get('country') or '국가 미상'}  ·  분석일 {(rec.get('analyzed_at') or '')[:10]}")

    m = st.columns(5)
    m[0].metric("규모", rec["tier"])
    m[1].metric("구독자", f"{rec.get('subscribers') or 0:,}")
    m[2].metric("추세", TREND_TEXT.get(rec.get("trend"), rec.get("trend")))
    m[3].metric("참여율", f"{rec.get('engagement_rate', 0):.1%}")
    m[4].metric("협찬 표시 비율", f"{rec.get('sponsored_ratio', 0):.0%}")

    st.markdown(" ".join(f"`#{k}`" for k in rec.get("keywords", [])) or "키워드 없음")
    fan = sum(1 for m in state.get("mentions", {}).values()
              if m["channel_id"] == cid and m["sponsorship"] == "자발적 언급 (추정)")
    if fan:
        st.success(f"광고 표기 없이 우리 브랜드를 언급한 영상이 {fan}건 있는 채널입니다 (브랜드 언급 화면 참고).", icon="🌱")

    left, right = st.columns([3, 2])
    with left:
        conf = rec.get("vibe_confidence")
        flag = "  ⚠️ 사람 확인 필요" if rec.get("needs_review") else ""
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

        prods = rec.get("reviewed_products", [])
        st.markdown("**최근 리뷰한 제품**")
        if prods:
            st.dataframe(pd.DataFrame([{"브랜드": p["brand"], "제품": p["product"],
                                        "협찬": "예" if p["sponsored"] else "", "영상": p["video_title"]}
                                       for p in prods]), hide_index=True, width="stretch")
        else:
            st.caption("확인된 제품 없음")
        subscriber_line(state.get("subscriber_history", {}).get(cid, []))

    with right:
        match = rec.get("match", {})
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

        email = match.get("email", {})
        st.markdown(f"**제안 메일 초안** ({email.get('language', '?')}) — 검토 후 직접 발송하세요")
        contact = ", ".join(rec.get("public_emails", [])) or "채널 소개에 공개 이메일 없음"
        st.caption(f"연락처: {contact}")
        st.code(email.get("subject", ""), language=None)
        st.code(email.get("body", ""), language=None, wrap_lines=True)

        st.markdown("**검토 상태**")
        rv = review.get(cid, {})
        cur = rv.get("status") if rv.get("status") in STATUSES else "신규"
        with st.form(f"review_{cid}"):
            status = st.selectbox("상태", STATUSES, index=STATUSES.index(cur))
            memo = st.text_area("메모", rv.get("memo", ""), placeholder="예: 12/10 메일 발송, 답장 대기")
            author = st.text_input("작성자", current_user_email() or st.session_state.get("author", ""),
                                   placeholder="이름 또는 이메일")
            if st.form_submit_button("저장"):
                st.session_state["author"] = author
                try:
                    store.save(cid, rec["title"], status, memo, author,
                               datetime.now(KST).isoformat(timespec="seconds"))
                except Exception as e:
                    st.error(f"저장하지 못했습니다: {type(e).__name__}: {e}")
                else:
                    load_reviews.clear()
                    st.toast("저장했습니다.", icon="✅")
                    st.rerun()
        if rv.get("updated_at"):
            who = f" · {rv['updated_by']}" if rv.get("updated_by") else ""
            st.caption(f"마지막 수정 {rv['updated_at'][:16].replace('T', ' ')}{who}")


# ---- brand mentions page ------------------------------------------------------

def daily_bar(dates: pd.Series, title: str):
    """Mentions per publish day over the selected window (single series, no legend)."""
    if dates.empty:
        st.caption(f"{title}: 데이터 없음")
        return
    counts = dates.value_counts()
    days = pd.date_range(min(dates), max(dates), freq="D")
    labels = [d.strftime("%m/%d") for d in days]  # one band per day: even bars, one label per day
    df = pd.DataFrame({"날짜": labels, "언급 영상": [int(counts.get(d.strftime("%Y-%m-%d"), 0)) for d in days]})
    chart = (
        alt.Chart(df, title=title)
        .mark_bar(color=BLUE, cornerRadiusTopLeft=4, cornerRadiusTopRight=4)
        .encode(
            x=alt.X("날짜:O", sort=labels, title=None, scale=alt.Scale(paddingInner=0.3),
                    axis=alt.Axis(grid=False, labelAngle=0, labelOverlap=True)),
            y=alt.Y("언급 영상:Q", title=None, axis=_axis(tickMinStep=1, format="d")),
            tooltip=["날짜", alt.Tooltip("언급 영상:Q")],
        )
        .properties(height=220)
    )
    st.altair_chart(chart, width="stretch")


def mention_frame(state: dict, review: dict, products: dict) -> pd.DataFrame:
    rows = []
    for vid, m in state.get("mentions", {}).items():
        ai = m.get("ai") or {}
        prods, _ = pn.mention_products(ai, products, pn.mention_brand(m))
        rows.append({
            "id": vid,
            "영상": m["title"],
            "채널": m["channel"],
            "channel_id": m["channel_id"],
            "브랜드": pn.mention_brand(m) or "여러 브랜드",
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


def influencer_charts(view: pd.DataFrame) -> dict:
    """name -> (what question it answers, draw function). Order here is the order of the buttons."""
    eng = view.groupby("분위기")["참여율"].mean().sort_values(ascending=False)
    status = view["검토 상태"].value_counts()
    return {
        "규모별": ("나노~메가 중 어느 규모가 많은지", lambda: tier_bar(view)),
        "분위기별": ("분위기 그룹마다 몇 명인지", lambda: hbar(Counter(view["분위기"]).most_common(), "분위기별 인플루언서")),
        "구독자 × 참여율": ("규모 대비 반응이 좋은 채널 찾기 · 점에 마우스를 올리면 채널명",
                       lambda: scatter_reach(view)),
        "분위기 × 규모": ("어느 분위기에 어느 규모 채널이 몰려 있는지 (숫자 = 인플루언서 수)",
                      lambda: heatmap(view, "분위기", "규모", TIER_ORDER, "분위기 × 규모", "인플루언서 수")),
        "분위기별 참여율": ("어느 분위기 채널이 시청자 반응이 좋은지 (평균)",
                     lambda: hbar([(k, round(float(v), 1)) for k, v in eng.items()], "분위기별 평균 참여율",
                                  unit="평균 참여율 (%)", fmt=".1f")),
        "브랜드별 추천": ("어느 브랜드 제품이 몇 명에게 추천됐는지",
                    lambda: hbar(count_lists(view["추천 브랜드"]), "브랜드별 추천 인플루언서")),
        "많이 추천된 제품": ("어떤 제품이 자주 추천되는지",
                     lambda: hbar(count_lists(view["추천 제품"], top=20), "많이 추천된 제품", unit="추천 횟수")),
        "키워드": ("채널 콘텐츠에 자주 나오는 키워드 (상위 15)",
                lambda: hbar(count_lists(view["키워드"]), "자주 나오는 키워드")),
        "시청자 고민": ("댓글·영상에서 보이는 시청자 피부 고민 (상위 15)",
                   lambda: hbar(count_lists(view["시청자 고민"]), "시청자 고민 키워드")),
        "누적 인플루언서": ("분석한 인플루언서가 날짜별로 얼마나 쌓였는지",
                     lambda: cumulative_line(view["분석일"], "누적 분석 인플루언서", "인플루언서 수")),
        "검토 진행": ("검토 상태별 인원 (신규 → 연락 → 협업)",
                  lambda: vbar(STATUSES, [int(status.get(s, 0)) for s in STATUSES], "검토 진행 상황", "인플루언서 수")),
    }


def mention_charts(view: pd.DataFrame) -> dict:
    tiers = TIER_ORDER + ["비공개"]
    views_by_tier = view.groupby("규모")["조회수"].sum()
    top = view.nlargest(10, "조회수")
    status = view["상태"].value_counts()
    return {
        "게시일별 언급": ("날짜별로 언급 영상이 몇 개 올라왔는지", lambda: daily_bar(view["게시일"], "게시일별 언급 영상 수")),
        "브랜드별 언급": ("세 브랜드 중 어디가 많이 언급되는지",
                    lambda: hbar(Counter(view["브랜드"]).most_common(), "브랜드별 언급 영상", unit="영상 수")),
        "브랜드별 태도": ("브랜드마다 긍정·부정 비율 (막대 전체 = 100%)",
                    lambda: stacked_share(view, "브랜드", "감정", SENTIMENT_COLORS, "브랜드별 태도 비율")),
        "언급된 제품": ("어떤 제품이 영상에 많이 나오는지 (제품표 기준으로 통일)",
                   lambda: hbar(count_lists(view["제품"]), "언급된 제품", unit="영상 수")),
        "제품 × 협찬 구분": ("제품별로 자발적 언급과 광고가 얼마나 되는지",
                       lambda: heatmap(view.explode("제품").dropna(subset=["제품"]).assign(구분=lambda d: d["구분"].map(SPONSOR_SHORT)),
                                       "제품", "구분", list(SPONSOR_SHORT.values()),
                                       "제품 × 협찬 구분", "영상 수")),
        "협찬 구분": ("자발적 언급과 광고 영상의 비중",
                  lambda: hbar([(k, int(v)) for k, v in view["구분"].value_counts().items()], "협찬 구분", unit="영상 수")),
        "태도": ("우리 제품을 어떻게 이야기했는지",
               lambda: hbar(Counter(view["감정"]).most_common(), "우리 제품에 대한 태도", unit="영상 수")),
        "언급 방식": ("단독 리뷰인지, 여러 제품 중 하나인지 등",
                  lambda: hbar(Counter(view["유형"]).most_common(), "언급 방식", unit="영상 수")),
        "규모별 조회수": ("어느 규모 채널의 언급이 조회수를 많이 만들었는지",
                    lambda: vbar(tiers, [int(views_by_tier.get(t, 0)) for t in tiers], "채널 규모별 조회수 합계", "조회수")),
        "조회수 상위 영상": ("가장 많이 본 언급 영상 10개",
                     lambda: hbar([(f"{r['채널']} · {r['영상'][:28]}", int(r["조회수"])) for _, r in top.iterrows()],
                                  "조회수 상위 언급 영상", unit="조회수", fmt=",d")),
        "대응 진행": ("대응 상태별 영상 수",
                  lambda: vbar(MENTION_STATUSES, [int(status.get(s, 0)) for s in MENTION_STATUSES],
                               "대응 진행 상황", "영상 수")),
    }


def mention_detail(vid: str, m: dict, state: dict, review: dict, products: dict, demo: bool, store):
    ai = m.get("ai") or {}
    st.subheader(m["title"])
    st.markdown(("데모 데이터라 영상 링크가 없습니다." if demo else f"[유튜브에서 영상 보기]({m['url']})")
                + f"  ·  게시 {m.get('published_at', '')[:10]}  ·  채널 **{m['channel']}**")
    c = st.columns(4)
    c[0].metric("조회수", f"{m.get('views', 0):,}")
    c[1].metric("좋아요", f"{m.get('likes', 0):,}")
    c[2].metric("채널 규모", f"{m.get('tier', '비공개')}")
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
            st.markdown("**언급된 제품:** " + (", ".join(prods) or "특정 안 됨"))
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
        with st.form(f"mreview_{vid}"):
            status = st.selectbox("상태", MENTION_STATUSES, index=MENTION_STATUSES.index(cur))
            memo = st.text_area("메모", rv.get("memo", ""), placeholder="예: 감사 DM 보냄, 다음 신제품 시딩 후보")
            author = st.text_input("작성자", current_user_email() or st.session_state.get("author", ""),
                                   placeholder="이름 또는 이메일")
            if st.form_submit_button("저장"):
                st.session_state["author"] = author
                try:
                    store.save(vid, m["title"][:100], status, memo, author,
                               datetime.now(KST).isoformat(timespec="seconds"))
                except Exception as e:
                    st.error(f"저장하지 못했습니다: {type(e).__name__}: {e}")
                else:
                    load_reviews.clear()
                    st.toast("저장했습니다.", icon="✅")
                    st.rerun()
        if rv.get("updated_at"):
            who = f" · {rv['updated_by']}" if rv.get("updated_by") else ""
            st.caption(f"마지막 수정 {rv['updated_at'][:16].replace('T', ' ')}{who}")


def mention_page(state: dict, review: dict, products: dict, demo: bool, store):
    st.title("브랜드 언급 모니터링")
    st.caption("유튜브에서 우리 브랜드를 언급한 영상을 찾아, 광고 표시가 없는 자발적 언급과 협찬 영상을 나눠 봅니다.")
    if demo:
        st.warning("가상의 데모 데이터입니다. 실제 영상이 아닙니다.", icon="🧪")
    df = mention_frame(state, review, products)
    if df.empty:
        st.info("아직 찾은 언급 영상이 없습니다. GitHub Actions에서 mentions 작업을 실행하면 여기에 쌓입니다.")
        return

    f = st.columns([2, 2, 2, 2, 2])
    period = f[0].selectbox("게시일", ["최근 7일", "최근 30일", "전체"], index=1)
    sel_kind = f[1].multiselect("협찬 구분", SPONSOR_ORDER)
    sel_sent = f[2].multiselect("감정", sorted(df["감정"].unique()))
    sel_prod = f[3].multiselect("제품", sorted({p for lst in df["제품"] for p in lst}))
    sel_status = f[4].multiselect("대응 상태", MENTION_STATUSES)
    query = st.text_input("검색", placeholder="영상 제목, 채널명")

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
    st.caption(f"전체 {len(df)}건 중 {len(view)}건 표시")

    t_over, t_videos, t_channels, t_runs = st.tabs(["개요", "언급 영상", "언급한 채널", "실행 기록"])
    organic = view[view["구분"] == SPONSOR_ORDER[0]]
    with t_over:
        checked = view[view["감정"] != "AI 확인 안 함"]
        k = st.columns(4)
        k[0].metric("언급 영상", f"{len(view)}건")
        k[1].metric("자발적 언급 (추정)", f"{len(organic)}건")
        k[2].metric("언급 영상 총 조회수", f"{int(view['조회수'].sum()):,}")
        k[3].metric("긍정 비율", f"{(checked['감정'] == '긍정').mean():.0%}" if len(checked) else "-",
                    help="AI가 확인한 영상 중 우리 제품을 긍정적으로 이야기한 비율")
        runs = state.get("mention_runs", [])
        if runs:
            last = runs[-1]
            icon, label = RUN_STATUS.get(last["status"], ("❔", last["status"]))
            label = {"found": "새 언급을 찾아 Slack에 보고함", "no_candidates": "새 언급 없음"}.get(last["status"], label)
            st.markdown(f"**마지막 확인** {last.get('started_at', last['date'])[:16].replace('T', ' ')} · {icon} {label}")
            if last.get("error"):
                st.error(last["error"])
        st.divider()
        chart_picker(mention_charts(view), ["게시일별 언급", "브랜드별 언급", "브랜드별 태도", "언급된 제품"],
                     key="mention_charts")

    with t_videos:
        table = view[["게시일", "영상", "채널", "규모", "조회수", "구분", "감정", "제품", "상태"]].copy()
        table["구분"] = table["구분"].map(lambda s: SPONSOR_TEXT.get(s, s))
        ordered = view.sort_values("게시일", ascending=False)
        table = table.loc[ordered.index]
        event = st.dataframe(
            table, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
            column_config={"조회수": st.column_config.NumberColumn(format="localized"),
                           "영상": st.column_config.TextColumn(width="large"),
                           "제품": st.column_config.ListColumn(width="medium")},
        )
        if event.selection.rows:
            vid = ordered.iloc[event.selection.rows[0]]["id"]
            st.divider()
            mention_detail(vid, state["mentions"][vid], state, review, products, demo, store)
        else:
            st.caption("표에서 행을 선택하면 AI 요약과 대응 상태 입력란이 아래에 나타납니다.")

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
            st.dataframe(ch.drop(columns="channel_id").rename(columns={
                "언급_영상": "자발적 언급 영상", "조회수_합계": "조회수 합계", "최근_게시일": "최근 언급"}),
                hide_index=True, width="stretch",
                column_config={"조회수 합계": st.column_config.NumberColumn(format="localized"),
                               "구독자": st.column_config.NumberColumn(format="localized")})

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
    has_real = STATE.exists()
    demo = st.toggle("데모 데이터 보기", value=not has_real,
                     help="실제 탐색 결과가 없을 때 화면 구성을 확인하는 가상 데이터입니다.")
    if st.button("새로고침"):
        st.cache_data.clear()
        st.rerun()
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

st.title("인플루언서 탐색 대시보드")
if demo:
    st.warning("가상의 데모 데이터입니다. 실제 채널이 아닙니다.", icon="🧪")
elif not state["influencers"]:
    st.info("아직 분석된 인플루언서가 없습니다. 탐색 에이전트가 실행되면 여기에 쌓입니다.")

df = build_frame(state, review, products)
if df.empty:
    st.stop()

# filters: one row above everything
f = st.columns([2, 2, 2, 2, 2])
sel_tier = f[0].multiselect("규모", TIER_ORDER)
sel_trend = f[1].multiselect("추세", ["상승", "정체", "하락", "판단 불가"])
sel_vibe = f[2].multiselect("분위기", sorted(df["분위기"].unique()))
sel_brand = f[3].multiselect("추천 브랜드", sorted({b for lst in df["추천 브랜드"] for b in lst}))
sel_status = f[4].multiselect("검토 상태", STATUSES)
g = st.columns([4, 2, 2])
query = g[0].text_input("검색", placeholder="채널명, 키워드, 시청자 고민 (예: 모공, 차분함)")
period = g[1].selectbox("분석일", ["전체", "최근 7일", "최근 30일"])
only_review = g[2].checkbox("사람 확인 필요만", value=False)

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

st.caption(f"전체 {len(df)}명 중 {len(view)}명 표시")

tab_over, tab_list, tab_kw, tab_runs = st.tabs(["개요", "인플루언서 목록", "키워드로 보기", "실행 기록"])

with tab_over:
    week_ago = (datetime.now(KST) - timedelta(days=7)).strftime("%Y-%m-%d")
    k = st.columns(4)
    k[0].metric("분석한 인플루언서", f"{len(view)}명")
    k[1].metric("최근 7일 신규", f"{int((view['분석일'] >= week_ago).sum())}명")
    k[2].metric("상승 추세", f"{int((view['추세'] == '상승').sum())}명")
    k[3].metric("사람 확인 필요", f"{int(view['확인 필요'].sum())}명")

    runs = state.get("runs", [])
    if runs:
        last = runs[-1]
        icon, label = RUN_STATUS.get(last["status"], ("❔", last["status"]))
        s = last.get("stats", {})
        st.markdown(f"**마지막 탐색** {last.get('started_at', last['date'])[:16].replace('T', ' ')} · {icon} {label}"
                    f" · 검토 {s.get('channels_checked', 0)}개 → AI 분석 {s.get('analyzed', 0)}개"
                    f" → 신규 후보 {s.get('found', 0)}명")
        if last.get("error"):
            st.error(last["error"])

    st.divider()
    chart_picker(influencer_charts(view), ["분위기별", "구독자 × 참여율", "분위기 × 규모", "많이 추천된 제품"],
                 key="influencer_charts")

with tab_list:
    table = view[["채널", "규모", "구독자", "추세", "참여율", "분위기", "키워드", "추천 제품", "검토 상태", "분석일"]].copy()
    table["추세"] = table["추세"].map(lambda t: TREND_TEXT.get(t, t))
    table["분위기"] = [v + (" ⚠️" if r else "") for v, r in zip(view["분위기"], view["확인 필요"])]
    event = st.dataframe(
        table, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
        column_config={
            "구독자": st.column_config.NumberColumn(format="localized"),
            "참여율": st.column_config.NumberColumn(format="%.1f%%"),
            "키워드": st.column_config.ListColumn(width="medium"),
            "추천 제품": st.column_config.ListColumn(width="medium"),
        },
    )
    rows = event.selection.rows
    if rows:
        cid = view.iloc[rows[0]]["id"]
        st.divider()
        detail(cid, state["influencers"][cid], state, review, products, demo, store)
    else:
        st.caption("표에서 행을 선택하면 상세 정보, 추천 제품, 제안 메일 초안이 아래에 나타납니다.")

with tab_kw:
    top_kw = [k for k, _ in count_lists(view["키워드"], top=40)]
    picked = st.pills("키워드를 고르면 해당 인플루언서만 보여 줍니다 (여러 개 선택 시 모두 포함)",
                      top_kw, selection_mode="multi")
    subset = view if not picked else view[view["키워드"].apply(lambda ks: all(p in ks for p in picked))]
    st.caption(f"{len(subset)}명")
    cols = st.columns(3)
    for i, (_, r) in enumerate(subset.iterrows()):
        rec = state["influencers"][r["id"]]
        with cols[i % 3].container(border=True):
            st.markdown(f"**{r['채널']}**  \n{r['규모']} · {r['구독자']:,}명 · {TREND_TEXT.get(r['추세'], r['추세'])}")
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
