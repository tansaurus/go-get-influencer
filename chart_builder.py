"""Charts for the dashboard grid and the '직접 만들기' (Power BI-style) builder.

Every chart, preset or custom, is a plain dict ("spec"):
    {"type": "가로 막대", "x": "추천 제품", "value": "인플루언서 수", "color": None, "title": "..."}
so the grid, the builder and pinned charts all share one drawing path. Each chart
  - names the channels behind a mark in its tooltip ("해당"),
  - carries a click selection over dataframe columns, so a click can filter the list below.
Pinned charts live in the session and in the page URL (bookmark = saved layout).
"""
from __future__ import annotations

import json

import altair as alt
import pandas as pd
import streamlit as st

# muted olive-led categorical palette, fixed order (never cycled); "기타" gets neutral gray.
# Checked with the dataviz validator rules: lightness band, chroma >= 0.10, adjacent CVD dE >= 8,
# normal-vision dE >= 15; the first three also pass all-pairs (scatter colors are capped at 3).
PALETTE = ["#6b7d2a", "#3d76ad", "#d29a3a", "#8f5aa0", "#13917b", "#c46a3c", "#5b6fc4", "#b5505a"]
OTHER_GRAY = "#b3b3a8"
GRID = "#ebebe4"
SEQ_RANGE = ["#eef1e2", "#4d5a1c"]  # one-hue olive ramp for heatmaps (light -> dark)
HEIGHT = 150       # plot height; fit() resizes it to the browser window
LABEL_LIMIT = 180  # px of axis label before "..."; fit() widens it on wide screens
FONT = "Pretendard Variable, Pretendard, -apple-system, 'Malgun Gothic', sans-serif"


def fit(card_height: int, card_width: int) -> None:
    """Size every chart to the card it sits in (cards follow the browser window)."""
    global HEIGHT, LABEL_LIMIT
    HEIGHT = max(150, card_height - 64)  # card minus title row and padding (Streamlit counts axes inside)
    LABEL_LIMIT = max(150, int(card_width * 0.5))

TIER_RANGE = {"나노": "1만 명 미만", "마이크로": "1만~10만 명", "매크로": "10만~100만 명",
              "메가": "100만 명 이상", "비공개": "구독자 비공개"}
# axis label with the subscriber range on a second, smaller line (used wherever 규모 is an axis)
TIER_LABEL = "[datum.label, " + json.dumps(TIER_RANGE, ensure_ascii=False) + "[datum.label] || \"\"]"
SEL = "pick"
TYPES = ["가로 막대", "세로 막대", "선", "100% 막대", "히트맵", "점 (산점도)"]
TYPE_HELP = {
    "가로 막대": "항목별 크기 비교 (항목 이름이 길 때)",
    "세로 막대": "순서가 있는 항목(규모, 날짜)의 크기 비교",
    "선": "날짜에 따른 변화",
    "100% 막대": "항목마다 구성 비율 비교 (색 구분 필요)",
    "히트맵": "두 항목이 겹치는 곳의 크기 (예: 분위기 × 규모)",
    "점 (산점도)": "두 숫자의 관계 (예: 구독자 × 참여율)",
}


def _axis(**kw):
    return alt.Axis(gridColor=GRID, domainColor="#c2c2c2", tickColor="#c2c2c2", **kw)


def _tier_expr(field: str | None):
    return TIER_LABEL if field == "규모" else alt.Undefined


def _text_px(s: str) -> float:
    """Rough rendered width at the axis font: Hangul/kana/CJK are about twice as wide as Latin."""
    return sum(11.5 if ord(ch) > 0x1100 else 6.6 for ch in s)


def _split(label: str) -> list[str]:
    """A long label on two lines, broken at the space that best fills the first line (no "..." cut)."""
    if _text_px(label) <= LABEL_LIMIT:
        return [label]
    spaces = [i for i, ch in enumerate(label) if ch == " "]
    fits = [i for i in spaces if _text_px(label[:i]) <= LABEL_LIMIT]
    i = max(fits) if fits else (spaces[0] if spaces else len(label) // 2)
    return [label[:i].strip(), label[i:].strip()]


def _lines(labels) -> int:
    return max((len(_split(str(v))) for v in labels), default=1)


def _wrap_expr(field: str | None, labels):
    """Vega labelExpr that shows long names on two lines (the data value itself is unchanged, so
    clicking still filters by the full name)."""
    if field == "규모":
        return TIER_LABEL
    wrapped = {str(v): parts for v in labels if len(parts := _split(str(v))) > 1}
    if not wrapped:
        return alt.Undefined
    return f"{json.dumps(wrapped, ensure_ascii=False)}[datum.label] || datum.label"


def _fold(s: pd.Series, keep: int) -> pd.Series:
    """Keep the `keep` most common values, the rest become '기타' (no generated 9th color)."""
    top = s.value_counts().index[:keep]
    return s.where(s.isin(top), "기타")


def _color_scale(values: list[str], fixed: dict, field: str) -> alt.Scale:
    if field in fixed:
        f_dom, f_rng = fixed[field]
        domain = [d for d in f_dom if d in values] + [v for v in values if v not in f_dom]
        rng = [f_rng[f_dom.index(d)] if d in f_dom else OTHER_GRAY for d in domain]
        return alt.Scale(domain=domain, range=rng)
    named = [v for v in values if v != "기타"]
    domain = named + (["기타"] if "기타" in values else [])
    return alt.Scale(domain=domain, range=PALETTE[:len(named)] + ([OTHER_GRAY] if "기타" in values else []))


def _order(field: str, fields: dict, data: pd.DataFrame, by: str | None) -> list[str]:
    kind, order = fields[field]
    present = list(dict.fromkeys(data[field].astype(str)))
    if order:
        return [o for o in order if o in present] + sorted(set(present) - set(order))
    if kind == "date":
        return sorted(present)
    if by:
        return list(data.groupby(field)[by].sum().sort_values(ascending=False).index.astype(str))
    return present


def value_options(fields: dict, unit: str) -> list[str]:
    nums = [f for f, (k, _) in fields.items() if k == "num"]
    return [unit] + [f"{f} 합계" for f in nums] + [f"{f} 평균" for f in nums]


def _names(values, limit: int = 6) -> str:
    """'A, B, C 외 4명' for tooltips: who is behind a mark."""
    vals = list(dict.fromkeys(str(v) for v in values))
    return ", ".join(vals[:limit]) + (f" 외 {len(vals) - limit}" if len(vals) > limit else "")


def _aggregate(d: pd.DataFrame, keys: list[str], value: str, unit: str, label: str) -> tuple[pd.DataFrame, str]:
    g = d.groupby(keys)
    if value == unit:
        out = g.size().reset_index(name=unit)
        v = unit
    else:
        col, how = value.rsplit(" ", 1)
        out = g[col].agg("sum" if how == "합계" else "mean").reset_index(name=value)
        v = value
    who = g[label].agg(_names).reset_index(name="해당")
    return out.merge(who, on=keys, how="left"), v


def build(spec: dict, df: pd.DataFrame, fields: dict, unit: str, label: str,
          fixed_colors: dict) -> tuple[alt.Chart, list[str]] | None:
    """(chart, dataframe columns a click selects) for a spec, or None when there is nothing to draw."""
    t, x, y, color = spec["type"], spec.get("x"), spec.get("y"), spec.get("color")
    value = spec.get("value") or unit
    d = df.copy()
    for f in dict.fromkeys(f for f in (x, y, color) if f):
        if fields[f][0] == "list":
            d = d.explode(f)
    d = d.dropna(subset=[f for f in (x, y, color) if f])
    for f in (x, y, color):
        if f and fields[f][0] != "num":
            d[f] = d[f].astype(str)
    if d.empty:
        return None
    title = spec.get("title") or ""
    fmt = ",.1f" if "평균" in value else ",d"

    if t == "점 (산점도)":
        keep = color and color in fixed_colors and d[color].nunique() <= len(fixed_colors[color][0])
        if color and not keep:
            d[color] = _fold(d[color], 3)  # more than 3 colors cannot be told apart as dots
        sel = alt.selection_point(name=SEL, fields=[label], on="click")
        log = ("구독자", "조회수")
        enc = dict(
            x=alt.X(f"{x}:Q", title=f"{x} →  (세로: {y})", axis=_axis(format="~s"),
                    scale=alt.Scale(type="log") if x in log else alt.Scale(zero=False)),
            y=alt.Y(f"{y}:Q", title=None, axis=_axis(format="~s"),
                    scale=alt.Scale(type="log") if y in log else alt.Scale(zero=False)),
            opacity=alt.condition(sel, alt.value(0.95), alt.value(0.25)),
            tooltip=[label, alt.Tooltip(f"{x}:Q", format=","), alt.Tooltip(f"{y}:Q", format=",.1f")]
            + ([color] if color else []),
        )
        if color:
            enc["color"] = alt.Color(f"{color}:N", scale=_color_scale(sorted(d[color].unique()), fixed_colors, color),
                                     legend=alt.Legend(orient="top", title=None))
        cols = [c for c in {x, y, color, label} if c]
        chart = (alt.Chart(d[cols], title=title)
                 .mark_circle(size=90, stroke="white", strokeWidth=2, **({} if color else {"color": PALETTE[0]}))
                 .encode(**enc).add_params(sel).properties(height=HEIGHT))
        return chart, [label]

    if t == "히트맵":
        agg, v = _aggregate(d, [x, y], value, unit, label)
        xs, ys = _order(x, fields, agg, v), _order(y, fields, agg, v)
        if len(ys) > 15:
            ys = ys[:15]
            agg = agg[agg[y].isin(ys)]
        peak = float(agg[v].max()) or 1.0
        sel = alt.selection_point(name=SEL, fields=[x, y], on="click")
        base = alt.Chart(agg, title=title).encode(
            x=alt.X(f"{x}:N", sort=xs, title=None, axis=alt.Axis(
                # tier ranges would collide in narrow columns here: name only (the 규모별 chart shows ranges)
                labelAngle=0 if x == "규모" else -35, orient="top", labelLimit=90, labelOverlap=False,
                labelFontSize=10.5)),
            y=alt.Y(f"{y}:N", sort=ys, title=None, axis=alt.Axis(labelLimit=min(LABEL_LIMIT, 140), labelExpr=_wrap_expr(y, ys))),
        )
        rect = base.mark_rect(cornerRadius=4, stroke="white", strokeWidth=2).encode(
            color=alt.Color(f"{v}:Q", scale=alt.Scale(range=SEQ_RANGE, domain=[0, peak]), legend=None),
            opacity=alt.condition(sel, alt.value(1.0), alt.value(0.3)),
            tooltip=[x, y, alt.Tooltip(f"{v}:Q", format=fmt), "해당"]).add_params(sel)
        text = base.mark_text(fontSize=12).encode(
            text=alt.Text(f"{v}:Q", format=",.1f" if "평균" in v else "~s"),
            color=alt.condition(f"datum['{v}'] > {peak / 2}", alt.value("white"), alt.value("#191919")))
        # rows never thinner than 20px (labels would be dropped); past that the card scrolls
        return (rect + text).properties(height=max(min(HEIGHT, 30 * len(ys) + 60), 20 * _lines(ys) * len(ys) + 60)), [x, y]

    # bar / line / 100% bar: one axis of categories, one of numbers, optional color split
    if color and not (color in fixed_colors):
        d[color] = _fold(d[color], 7)
    keys = [x] + ([color] if color else [])
    agg, v = _aggregate(d, keys, value, unit, label)
    xs = _order(x, fields, agg, v if t != "선" else None)
    top = spec.get("top") or 15
    if len(xs) > top and fields[x][0] != "date" and not fields[x][1]:
        xs = xs[:top]  # long tails (keywords, products) -> top N
        agg = agg[agg[x].isin(xs)]
    tooltip = [x] + ([color] if color else []) + [alt.Tooltip(f"{v}:Q", format=fmt), "해당"]
    color_enc = (alt.Color(f"{color}:N", scale=_color_scale(sorted(agg[color].unique()), fixed_colors, color),
                           legend=alt.Legend(orient="top", title=None))
                 if color else alt.value(PALETTE[0]))

    if t == "선":
        if spec.get("cumulative"):
            agg = agg.sort_values(x)
            agg[v] = agg[v].cumsum()
        dates = fields[x][0] == "date"
        if dates:
            agg = agg.assign(**{x: pd.to_datetime(agg[x])})
        xenc = (alt.X(f"{x}:T", title=None, axis=_axis(format="%m/%d")) if dates
                else alt.X(f"{x}:N", sort=xs, title=None, axis=alt.Axis(labelAngle=0)))
        line = (alt.Chart(agg, title=title)
                .mark_line(strokeWidth=2, interpolate="step-after" if spec.get("cumulative") else "linear",
                           point=alt.OverlayMarkDef(size=64, filled=True))
                .encode(x=xenc, y=alt.Y(f"{v}:Q", title=None, axis=_axis(format="~s")), color=color_enc,
                        tooltip=[alt.Tooltip(f"{x}:T", format="%Y-%m-%d") if dates else x]
                        + tooltip[1:-1]).properties(height=HEIGHT))
        return line, []  # a point on a line is a date, not a group of channels: no click filter

    sel = alt.selection_point(name=SEL, fields=keys, on="click")
    stack = "normalize" if t == "100% 막대" else True
    num_axis = (_axis(format="%") if t == "100% 막대"
                else _axis(format="d", tickMinStep=1) if value == unit else _axis(format="~s"))
    if t == "세로 막대":
        date_axis = fields[x][0] == "date"
        enc = dict(x=alt.X(f"{x}:N", sort=xs, title=None, scale=alt.Scale(paddingInner=0.3),
                           axis=alt.Axis(labelAngle=0, labelLimit=80, grid=False, labelOverlap=True,
                                         labelExpr="slice(datum.label, 5)" if date_axis else _tier_expr(x))),
                   y=alt.Y(f"{v}:Q", title=None, stack=stack, axis=num_axis))
        height = HEIGHT
        rounded = {"cornerRadiusTopLeft": 4, "cornerRadiusTopRight": 4}
    else:  # 가로 막대, 100% 막대
        enc = dict(y=alt.Y(f"{x}:N", sort=xs, title=None, scale=alt.Scale(paddingInner=0.3),
                           axis=alt.Axis(labelLimit=LABEL_LIMIT, grid=False, labelExpr=_wrap_expr(x, xs))),
                   x=alt.X(f"{v}:Q", title=None, stack=stack, axis=num_axis))
        # fill the card, but never fatter than ~32px a bar (2-3 bars would look like blocks); names on two
        # lines need taller rows, and then the card scrolls rather than cutting the names
        n, lines = len(xs), _lines(xs)
        height = max(min(HEIGHT, 34 * n + 80 + (50 if color else 0)), 15 * lines * n + 80 + (50 if color else 0))
        rounded = {"cornerRadiusEnd": 4}
    mark = alt.Chart(agg, title=title).mark_bar(
        **({"stroke": "white", "strokeWidth": 2} if color else rounded), cursor="pointer")
    chart = (mark.encode(color=color_enc, tooltip=tooltip,
                         opacity=alt.condition(sel, alt.value(1.0), alt.value(0.3)), **enc)
             .add_params(sel).properties(height=height))
    return chart, keys


def render(spec: dict, df: pd.DataFrame, fields: dict, unit: str, label: str, fixed_colors: dict,
           key: str | None = None) -> dict | None:
    """Draw a spec. With a key, returns what the user clicked as {column: value}, else None."""
    try:
        built = build(spec, df, fields, unit, label, fixed_colors)
    except Exception as e:  # a bad combination should never break the page
        st.warning(f"이 조합으로는 그래프를 그릴 수 없습니다 ({type(e).__name__}).")
        return None
    if built is None:
        st.caption("표시할 데이터가 없습니다.")
        return None
    chart, pick_fields = built
    chart = chart.configure(font=FONT).configure_axis(labelFontSize=11.5, labelColor="#3a3b33")
    width = "stretch"
    if not key or not pick_fields:
        st.altair_chart(chart, width=width)
        return None
    event = st.altair_chart(chart, width=width, on_select="rerun", selection_mode=SEL, key=key)
    rows = (event.selection or {}).get(SEL) or []
    if not rows:
        return {}
    return {f: rows[0][f] for f in pick_fields if f in rows[0]}


def drill(df: pd.DataFrame, fields: dict, picked: dict) -> pd.DataFrame:
    """Rows of df matching a click: list columns by membership, others by value."""
    out = df
    for col, val in picked.items():
        if fields.get(col, ("",))[0] == "list":
            out = out[out[col].apply(lambda xs: val in [str(x) for x in xs])]
        else:
            out = out[out[col].astype(str) == str(val)]
    return out


# ---- pinned charts: session + URL ------------------------------------------------

def pinned(key: str) -> list[dict]:
    """Charts the marketer pinned; first read from the URL so a bookmark restores the layout."""
    if key not in st.session_state:
        try:
            st.session_state[key] = json.loads(st.query_params.get(key, "[]"))
        except ValueError:
            st.session_state[key] = []
    return st.session_state[key]


def save_pinned(key: str, specs: list[dict]) -> None:
    st.session_state[key] = specs
    if specs:
        st.query_params[key] = json.dumps(specs, ensure_ascii=False, separators=(",", ":"))
    elif key in st.query_params:
        del st.query_params[key]


def builder(df: pd.DataFrame, fields: dict, unit: str, label: str, fixed_colors: dict, key: str) -> None:
    """The '직접 만들기' tab: controls on the left, live preview on the right."""
    cats = [f for f, (k, _) in fields.items() if k != "num"]
    nums = [f for f, (k, _) in fields.items() if k == "num"]
    plain_cats = [f for f, (k, _) in fields.items() if k == "cat"]
    left, right = st.columns([1, 2], gap="large")
    with left:
        t = st.selectbox("그래프 종류", TYPES, key=f"{key}_type")
        st.caption(TYPE_HELP[t])
        spec: dict = {"type": t}
        if t == "점 (산점도)":
            spec["x"] = st.selectbox("가로축 (숫자)", nums, key=f"{key}_sx")
            spec["y"] = st.selectbox("세로축 (숫자)", [n for n in nums if n != spec["x"]] or nums, key=f"{key}_sy")
            c = st.selectbox("색 구분 (최대 3개 + 기타)", ["없음"] + plain_cats, key=f"{key}_sc")
            spec["color"] = None if c == "없음" else c
        elif t == "히트맵":
            spec["x"] = st.selectbox("가로 항목", plain_cats, key=f"{key}_hx")
            spec["y"] = st.selectbox("세로 항목", [c for c in cats if c != spec["x"]], key=f"{key}_hy")
            spec["value"] = st.selectbox("칸에 표시할 값", value_options(fields, unit), key=f"{key}_hv")
        else:
            axis_opts = sorted(cats, key=lambda f: fields[f][0] != "date") if t == "선" else cats
            spec["x"] = st.selectbox("항목 (축)", axis_opts, key=f"{key}_bx")
            spec["value"] = st.selectbox("값", value_options(fields, unit), key=f"{key}_bv")
            color_opts = [c for c in plain_cats if c != spec["x"]]
            if t == "100% 막대":
                spec["color"] = st.selectbox("나눠 볼 항목 (색)", color_opts, key=f"{key}_bc")
            else:
                c = st.selectbox("색 구분", ["없음"] + color_opts, key=f"{key}_bc2")
                spec["color"] = None if c == "없음" else c
        auto = " × ".join(f for f in (spec.get("x"), spec.get("y"), spec.get("color")) if f)
        auto += "" if t == "점 (산점도)" else f" · {spec.get('value', unit)}"
        spec["title"] = st.text_input("제목", value=auto, key=f"{key}_title_{auto}")
        if st.button("📌 대시보드에 추가", type="primary", width="stretch", key=f"{key}_add"):
            save_pinned(key, pinned(key) + [spec])
            st.toast("대시보드에 추가했습니다. '대시보드' 탭에서 볼 수 있어요.", icon="📌")
    with right, st.container(border=True, key=f"card_build_{key}"):
        st.markdown(f"**{spec['title']}**")
        render({**spec, "title": ""}, df, fields, unit, label, fixed_colors)
    st.caption("추가한 그래프는 이 브라우저 주소에 저장됩니다. 주소를 즐겨찾기하면 다음에도 같은 구성으로 열립니다.")
