
"""CORD-19 Research Explorer web page (Streamlit).

Start the API first (uvicorn app.api:app), then from the project folder:
    streamlit run app/ui.py
The page only talks to the API, never to the databases directly.
"""

import os
from pathlib import Path

import pandas as pd
import requests
import streamlit as st
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

API = st.secrets.get("API_URL", os.getenv("API_URL", "http://localhost:8000"))

st.set_page_config(page_title="CORD-19 Research Explorer", layout="wide")


def get(path: str, **params):
    """Call the API; return (json, server time in ms)."""
    r = requests.get(
        f"{API}{path}",
        params={k: v for k, v in params.items() if v not in (None, "")},
        timeout=30,
    )
    r.raise_for_status()
    return r.json(), r.headers.get("X-Response-Time-ms", "?")


st.title("CORD-19 Research Explorer")
st.caption(
    "Search COVID-19 research and see who publishes on it · "
    "2% stratified sample of CORD-19 (19,409 papers)"
)

with st.sidebar:
    st.header("Filters")
    year = st.selectbox(
        "Publication year",
        [None, 2022, 2021, 2020, 2019, 2018],
        format_func=lambda y: "Any year" if y is None else str(y),
    )
    open_only = st.checkbox("Open-license papers only")


q = st.text_input(
    "Search topic",
    placeholder="e.g. hydroxychloroquine, long covid, mRNA vaccine",
).strip()

if q and len(q) < 2:
    st.info("Please enter at least 2 characters to search.")

elif q:
    results, ms = get("/search", q=q, year=year, open_only=open_only)

    st.subheader(f"{len(results)} top papers · answered in {ms} ms")

    if results:
        df = pd.DataFrame(results).fillna("")

        st.dataframe(
            df[["title", "publish_year", "journal", "license", "score"]],
            use_container_width=True,
            hide_index=True,
        )

        with st.expander("Open a paper"):
            pick = st.selectbox(
                "Paper",
                df["cord_uid"],
                format_func=lambda u: df.set_index("cord_uid").at[u, "title"][:100],
            )

            p, _ = get(f"/paper/{pick}")

            st.markdown(
                f"**{p['title']}**  \n"
                f"{', '.join(p['authors'][:8])}  \n"
                f"*{p.get('journal') or ''}, "
                f"{p.get('publish_year') or ''}*"
            )

            st.write(p.get("abstract") or "No abstract available.")

            if p["sections"]:
                st.caption(
                    "Sections: "
                    + " · ".join(s for s in p["sections"] if s)
                )

    left, right = st.columns(2)

    with left:
        stats, _ = get("/topic-stats", q=q)

        st.subheader(f"{stats['total']:,} papers on this topic")

        if stats["by_year"]:
            st.bar_chart(
                pd.DataFrame(stats["by_year"]).set_index("year")
            )

        st.dataframe(
            pd.DataFrame(stats["top_journals"]),
            hide_index=True,
            use_container_width=True,
        )

    with right:
        authors, _ = get("/top-authors", q=q)

        st.subheader("Most active authors")

        if authors:
            adf = pd.DataFrame(authors)

            st.dataframe(
                adf[["name", "papers"]],
                hide_index=True,
                use_container_width=True,
            )

            who = st.selectbox(
                "See an author's network",
                adf["name_key"],
                format_func=lambda k: adf.set_index("name_key").at[k, "name"],
            )

            collab, _ = get(f"/collaborators/{who}")

            safe = lambda s: str(s).replace('"', "'")
            center = safe(adf.set_index("name_key").at[who, "name"])

            dot = "graph G { node [shape=box, style=rounded];\n"

            dot += "".join(
                f'"{center}" -- "{safe(c["name"])}" '
                f'[label="{c["shared_papers"]}"];\n'
                for c in collab
            )

            st.graphviz_chart(dot + "}")
            st.caption("Edge label = papers written together")
