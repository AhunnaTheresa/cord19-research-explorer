"""CORD-19 Research Explorer API (FastAPI).

Run from the project folder:   uvicorn app.api:app
Interactive docs:              http://localhost:8000/docs
"""
import time

from fastapi import FastAPI, HTTPException, Query, Request

from app import queries

app = FastAPI(title="CORD-19 Research Explorer API",
              description="Search COVID-19 research and explore who publishes on it. "
                          "Backed by MongoDB (search), PostgreSQL (metadata) and Neo4j (author network).",
              version="1.0")


@app.middleware("http")
async def add_timing_header(request: Request, call_next):
    """Report server time per request (used to check the under-1-second target)."""
    start = time.perf_counter()
    response = await call_next(request)
    response.headers["X-Response-Time-ms"] = f"{(time.perf_counter() - start) * 1000:.1f}"
    return response


@app.get("/search", summary="Papers matching a topic (MongoDB + PostgreSQL)")
def search(q: str = Query(..., min_length=2, examples=["hydroxychloroquine"]),
           year: int | None = None, open_only: bool = False, limit: int = Query(20, le=100)):
    return queries.search(q, year=year, open_only=open_only, limit=limit)


@app.get("/paper/{cord_uid}", summary="One paper with authors, abstract and sections (PostgreSQL + MongoDB)")
def paper(cord_uid: str):
    result = queries.paper(cord_uid)
    if result is None:
        raise HTTPException(status_code=404, detail="Paper not found")
    return result


@app.get("/topic-stats", summary="Papers per year and top journals for a topic (MongoDB + PostgreSQL)")
def topic_stats(q: str = Query(..., min_length=2)):
    return queries.topic_stats(q)


@app.get("/top-authors", summary="Most active authors on a topic (MongoDB + Neo4j)")
def top_authors(q: str = Query(..., min_length=2), limit: int = Query(10, le=50)):
    return queries.top_authors(q, limit=limit)


@app.get("/collaborators/{name_key}", summary="An author's closest collaborators (Neo4j)")
def collaborators(name_key: str, limit: int = Query(10, le=50)):
    return queries.collaborators(name_key, limit=limit)
