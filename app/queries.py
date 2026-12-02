
"""Query layer shared by the API (app/api.py) and the evaluation (Part 8 of the notebook).

Each function answers one researcher question by combining the right databases:
  MongoDB    -> ranked full-text search (which papers match a topic)
  PostgreSQL -> filters, joins and counts on clean metadata
  Neo4j      -> authors and collaboration networks
All three share the paper ID `cord_uid`, which is how results are joined.
"""

import re
import sys
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import MONGO_DB, MONGO_URL, NEO4J_AUTH, NEO4J_URL, POSTGRES_URL

from neo4j import GraphDatabase
from pymongo import MongoClient
from sqlalchemy import create_engine, text


# ---- Connections: opened once, reused by every request -----------------------

@lru_cache
def pg():
    return create_engine(POSTGRES_URL, pool_pre_ping=True)


@lru_cache
def mongo():
    return MongoClient(MONGO_URL)[MONGO_DB]


@lru_cache
def neo():
    return GraphDatabase.driver(NEO4J_URL, auth=NEO4J_AUTH)


# ---- Helpers -----------------------------------------------------------------

def _text_hits(q: str, limit: int) -> dict:
    """MongoDB weighted text search -> {cord_uid: relevance score}, best first.

    MongoDB's $text matches papers containing ANY query word, so a paper that only says
    "covid" can outrank one about "long covid". We therefore rank papers whose title or
    abstract contains ALL query words first, then order by MongoDB's score within each group.
    """
    words = re.findall(r"[a-z0-9]+", q.lower())

    cur = (
        mongo().papers
        .find(
            {"$text": {"$search": q}},
            {
                "score": {"$meta": "textScore"},
                "title": 1,
                "abstract": 1
            }
        )
        .sort([("score", {"$meta": "textScore"})])
        .limit(limit)
    )

    ranked = []

    for d in cur:
        doc_text = re.sub(
            r"[^a-z0-9]+",
            " ",
            f"{d.get('title') or ''} {d.get('abstract') or ''}".lower()
        )

        has_all = all(re.search(rf"\b{w}", doc_text) for w in words)
        ranked.append((has_all, d["score"], d["_id"]))

    ranked.sort(key=lambda r: (r[0], r[1]), reverse=True)

    return {uid: round(score, 3) for _, score, uid in ranked}


# ---- Public queries -----------------------------------------------------------

def search(
    q: str,
    year: int | None = None,
    open_only: bool = False,
    limit: int = 20
) -> list[dict]:
    """Papers matching a topic: MongoDB ranks them, PostgreSQL filters and adds metadata."""

    hits = _text_hits(q, limit=500)

    if not hits:
        return []

    sql = text("""
        SELECT
            p.cord_uid,
            p.title,
            p.publish_year,
            j.name AS journal,
            p.license,
            p.is_open,
            p.doi
        FROM papers p
        LEFT JOIN journals j USING (journal_id)
        WHERE p.cord_uid = ANY(:ids)
          AND (CAST(:year AS INT) IS NULL OR p.publish_year = CAST(:year AS INT))
          AND (NOT :open_only OR p.is_open IS TRUE)
    """)

    with pg().connect() as con:
        rows = [
            dict(r._mapping)
            for r in con.execute(
                sql,
                {
                    "ids": list(hits),
                    "year": year,
                    "open_only": open_only
                }
            )
        ]

    for r in rows:
        r["score"] = hits[r["cord_uid"]]

    rank = {uid: i for i, uid in enumerate(hits)}

    return sorted(rows, key=lambda r: rank[r["cord_uid"]])[:limit]


def paper(cord_uid: str) -> dict | None:
    """One paper: metadata and ordered authors (PostgreSQL) + abstract and sections (MongoDB)."""

    with pg().connect() as con:
        row = con.execute(
            text("""
                SELECT
                    p.cord_uid,
                    p.title,
                    p.publish_date,
                    p.publish_year,
                    j.name AS journal,
                    p.license,
                    p.is_open,
                    p.doi,
                    p.url
                FROM papers p
                LEFT JOIN journals j USING (journal_id)
                WHERE p.cord_uid = :id
            """),
            {"id": cord_uid}
        ).mappings().first()

        if row is None:
            return None

        names = con.execute(
            text("""
                SELECT a.name
                FROM paper_authors pa
                JOIN authors a USING (author_id)
                WHERE pa.cord_uid = :id
                ORDER BY pa.author_order
            """),
            {"id": cord_uid}
        ).scalars().all()

    doc = mongo().papers.find_one(
        {"_id": cord_uid},
        {"abstract": 1, "body.section": 1}
    ) or {}

    return {
        **dict(row),
        "authors": names,
        "abstract": doc.get("abstract"),
        "sections": [
            s.get("section") for s in doc.get("body", [])
        ]
    }


def topic_stats(q: str) -> dict:
    """How much is published on a topic: papers per year and top journals (PostgreSQL GROUP BY)."""

    ids = list(_text_hits(q, limit=5_000))

    if not ids:
        return {
            "total": 0,
            "by_year": [],
            "top_journals": []
        }

    with pg().connect() as con:
        by_year = con.execute(
            text("""
                SELECT
                    publish_year AS year,
                    COUNT(*) AS papers
                FROM papers
                WHERE cord_uid = ANY(:ids)
                  AND publish_year IS NOT NULL
                GROUP BY publish_year
                ORDER BY publish_year
            """),
            {"ids": ids}
        ).mappings().all()

        journals = con.execute(
            text("""
                SELECT
                    j.name AS journal,
                    COUNT(*) AS papers
                FROM papers p
                JOIN journals j USING (journal_id)
                WHERE p.cord_uid = ANY(:ids)
                GROUP BY j.name
                ORDER BY papers DESC
                LIMIT 10
            """),
            {"ids": ids}
        ).mappings().all()

    return {
        "total": len(ids),
        "by_year": [dict(r) for r in by_year],
        "top_journals": [dict(r) for r in journals]
    }


def top_authors(q: str, limit: int = 10) -> list[dict]:
    """Most active authors on a topic (Neo4j: authors who WROTE the matching papers)."""

    ids = list(_text_hits(q, limit=5_000))

    records, _, _ = neo().execute_query(
        """
        MATCH (a:Author)-[:WROTE]->(p:Paper)
        WHERE p.cord_uid IN $ids
        RETURN
            a.name AS name,
            a.name_key AS name_key,
            count(p) AS papers
        ORDER BY papers DESC, name
        LIMIT $limit
        """,
        ids=ids,
        limit=limit
    )

    return [dict(r) for r in records]


def collaborators(name_key: str, limit: int = 10) -> list[dict]:
    """An author's closest collaborators (Neo4j: one hop along CO_AUTHORED)."""

    records, _, _ = neo().execute_query(
        """
        MATCH (a:Author {name_key: $key})-[c:CO_AUTHORED]-(b:Author)
        RETURN
            b.name AS name,
            b.name_key AS name_key,
            c.papers AS shared_papers
        ORDER BY shared_papers DESC, name
        LIMIT $limit
        """,
        key=name_key,
        limit=limit
    )

    return [dict(r) for r in records]
