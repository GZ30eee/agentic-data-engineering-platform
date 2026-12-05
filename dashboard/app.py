"""Streamlit dashboard.   streamlit run dashboard/app.py"""
from __future__ import annotations

import os

import pandas as pd
import requests
import streamlit as st

API = os.getenv("API_URL", "http://localhost:8000")
st.set_page_config(page_title="Agentic Data Engineering", page_icon="🛠️", layout="wide")


def api(method: str, path: str, **kw):
    try:
        r = requests.request(method, f"{API}{path}", timeout=kw.pop("timeout", 120), **kw)
        if r.status_code >= 400:
            st.error(f"API error {r.status_code}: {r.text[:300]}")
            return None
        return r.json()
    except requests.RequestException as exc:
        st.error(f"Cannot reach API at {API}: {exc}")
        return None


def frame(data, cols=None) -> pd.DataFrame:
    df = pd.DataFrame(data or [])
    return df[[c for c in cols if c in df.columns]] if cols and not df.empty else df


health = api("GET", "/health") or {}
st.sidebar.title("🛠️ Agentic DE")
st.sidebar.caption(f"API: `{API}`")
st.sidebar.write(f"Database: {'🟢' if health.get('database') else '🔴'}  |  "
                 f"LLM ({health.get('llm_model', '?')}): {'🟢' if health.get('llm_available') else '⚪ rule-based fallback'}")
page = st.sidebar.radio("Navigate", ["Overview", "Approvals", "Runs", "Quality reports",
                                     "Agent activity", "Quarantine", "Sales analytics", "Operate"])
if st.sidebar.button("🔄 Refresh"):
    st.rerun()

if page == "Overview":
    st.title("Pipeline overview")
    s = api("GET", "/stats") or {}
    c = st.columns(5)
    c[0].metric("Runs", s.get("runs", 0))
    c[1].metric("Succeeded", s.get("succeeded", 0))
    c[2].metric("Failed", s.get("failed", 0))
    c[3].metric("Awaiting approval", s.get("awaiting_approval", 0))
    c[4].metric("Pending proposals", s.get("pending_proposals", 0))
    c = st.columns(4)
    c[0].metric("Rows processed", f"{int(s.get('rows_in') or 0):,}")
    c[1].metric("Rows loaded (clean)", f"{int(s.get('rows_clean') or 0):,}")
    c[2].metric("Rows quarantined", f"{int(s.get('rows_quarantined') or 0):,}")
    qa, qb = s.get("avg_quality_before"), s.get("avg_quality_after")
    c[3].metric("Avg quality score", f"{qa:.1f} → {qb:.1f}" if qa is not None and qb is not None else "n/a")
    runs = frame(api("GET", "/runs?limit=50"))
    if not runs.empty:
        done = runs[runs["status"] == "succeeded"].sort_values("id")
        if not done.empty:
            left, right = st.columns(2)
            left.subheader("Quality score per run")
            left.line_chart(done.set_index("file_name")[["quality_before", "quality_after"]])
            right.subheader("Loaded vs quarantined rows")
            right.bar_chart(done.set_index("file_name")[["rows_clean", "rows_quarantined"]])
        st.subheader("Latest runs")
        st.dataframe(frame(runs.to_dict("records"), ["started_at", "file_name", "status", "attempt", "rows_in",
                                                    "rows_clean", "rows_quarantined", "quality_before",
                                                    "quality_after", "message"]).head(10),
                     width="stretch", hide_index=True)
    else:
        st.info("No runs yet. Go to **Operate** to generate a sample file and run the pipeline.")

elif page == "Approvals":
    st.title("Human approval queue")
    pending = api("GET", "/proposals?status=pending") or []
    if not pending:
        st.success("Nothing waiting for approval 🎉")
    for p in pending:
        plan = p.get("plan") or {}
        label = "🔁 Retry" if p["kind"] == "retry" else "🧹 Transformation"
        with st.expander(f"#{p['id']} · {label} · {p['file_name']} · risk **{p['risk']}**", expanded=True):
            st.markdown(f"**Agent rationale**\n\n{p['rationale']}")
            if p["kind"] == "transform":
                c = st.columns(3)
                c[0].metric("Rows affected (est.)", plan.get("estimated_rows_affected"))
                c[1].metric("% of file", plan.get("estimated_pct_affected"))
                c[2].metric("Planner", plan.get("planner"))
                st.markdown("**Planned actions**\n" + "\n".join(f"- {d}" for d in plan.get("action_descriptions", [])))
                with st.expander("Generated SQL (validated)"):
                    for step in p.get("sql", []):
                        st.caption(step["description"])
                        st.code(";\n".join(step["statements"]) + ";", language="sql")
            else:
                st.json(plan)
            note = st.text_input("Note (optional)", key=f"note{p['id']}")
            a, b, _ = st.columns([1, 1, 4])
            if a.button("✅ Approve & run", key=f"ap{p['id']}"):
                if api("POST", f"/proposals/{p['id']}/approve", json={"by": "dashboard-user", "note": note}):
                    st.rerun()
            if b.button("⛔ Reject", key=f"rj{p['id']}"):
                if api("POST", f"/proposals/{p['id']}/reject", json={"by": "dashboard-user", "note": note}):
                    st.rerun()
    st.subheader("History")
    st.dataframe(frame(api("GET", "/proposals?limit=50"), ["id", "kind", "status", "risk", "file_name",
                                                           "decided_by", "decided_at", "created_at"]),
                 width="stretch", hide_index=True)

elif page == "Runs":
    st.title("Pipeline runs")
    runs = frame(api("GET", "/runs?limit=200"))
    st.dataframe(runs.drop(columns=["error"], errors="ignore"), width="stretch", hide_index=True)
    failed = runs[runs["status"] == "failed"] if not runs.empty else runs
    if not failed.empty:
        st.subheader("Failures")
        for _, r in failed.iterrows():
            with st.expander(f"{r['file_name']} - {r['message']}"):
                st.code(r.get("error") or "", language="text")

elif page == "Quality reports":
    st.title("Data-quality reports")
    reps = api("GET", "/reports") or []
    if not reps:
        st.info("No reports yet.")
    else:
        pick = st.selectbox("Run", reps, format_func=lambda r: f"{r['file_name']} · {str(r['created_at'])[:16]} · "
                                                              f"{r['score_before']} → {r['score_after']}")
        rep = api("GET", f"/reports/{pick['run_id']}")
        if rep:
            st.markdown(rep["report_md"])
            with st.expander("Raw profile JSON"):
                st.json(rep.get("profile"))

elif page == "Agent activity":
    st.title("Agent execution history")
    ev = frame(api("GET", "/events?limit=300"), ["ts", "run_id", "node", "level", "message"])
    if not ev.empty:
        ev["run_id"] = ev["run_id"].astype(str).str[:8]
    st.dataframe(ev, width="stretch", hide_index=True)

elif page == "Quarantine":
    st.title("Quarantined rows")
    reason = st.selectbox("Reason", ["(all)", "missing_transaction_id", "missing_customer_id", "invalid_dates",
                                     "invalid_quantity", "invalid_price", "missing_price",
                                     "duplicate_transactions"])
    q = api("GET", "/quarantine?limit=500" + ("" if reason == "(all)" else f"&reason={reason}"))
    df = frame(q)
    st.caption(f"{len(df)} rows shown")
    st.dataframe(df, width="stretch", hide_index=True)

elif page == "Sales analytics":
    st.title("Sales analytics (DuckDB over clean_sales)")
    a = api("GET", "/analytics/summary") or {}
    k = a.get("kpis", {})
    c = st.columns(4)
    c[0].metric("Orders", f"{int(k.get('orders') or 0):,}")
    c[1].metric("Revenue", f"{float(k.get('revenue') or 0):,.0f}")
    c[2].metric("Customers", f"{int(k.get('customers') or 0):,}")
    c[3].metric("Avg order value", f"{float(k.get('avg_order_value') or 0):,.2f}")
    if a.get("monthly_revenue"):
        st.subheader("Monthly revenue")
        st.bar_chart(frame(a["monthly_revenue"]).set_index("month")["revenue"])
        l, r = st.columns(2)
        l.subheader("Top products"); l.dataframe(frame(a["top_products"]), hide_index=True, width="stretch")
        r.subheader("Revenue by country"); r.bar_chart(frame(a["revenue_by_country"]).set_index("country")["revenue"])

elif page == "Operate":
    st.title("Operate the pipeline")
    c1, c2 = st.columns(2)
    with c1:
        st.subheader("1. Provide data")
        up = st.file_uploader("Upload a sales CSV", type=["csv"])
        if up and st.button("Save upload to incoming/"):
            if api("POST", "/files/upload", files={"file": (up.name, up.getvalue(), "text/csv")}):
                st.success("Saved.")
        rows = st.number_input("Sample rows", 100, 100000, 2000, step=500)
        if st.button("Generate messy sample file"):
            if api("POST", f"/files/sample?rows={int(rows)}&name=sales_{pd.Timestamp.now():%H%M%S}.csv"):
                st.success("Sample file created in incoming/")
    with c2:
        st.subheader("2. Run")
        st.write("Airflow runs this every 5 minutes. Trigger it now:")
        if st.button("▶ Run pipeline now"):
            with st.spinner("Scanning, profiling, planning..."):
                res = api("POST", "/pipeline/run", timeout=600)
            if res:
                st.json(res)
