"""OpenJarvis-inspired SQLite FTS5 + BM25 Long-Term Memory & Interaction Trace Store (WAL mode, zero extra deps)."""
from __future__ import annotations

import json
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from app.security import redact_secrets

BKK_TZ = timezone(timedelta(hours=7))
MAX_TRACES = 500
MAX_MEMORIES = 500

_TOKEN_RE = re.compile(r"[\w\u0E00-\u0E7F]{2,}", re.UNICODE)


def _now_bkk() -> str:
    return datetime.now(BKK_TZ).strftime("%Y-%m-%d %H:%M:%S")


class MemoryStore:
    """Thread-safe SQLite FTS5/BM25 long-term memory + interaction trace analytics store."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self._lock = threading.Lock()
        self._initialized = False

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=5.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA busy_timeout=3000;")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def ensure_schema(self) -> None:
        if self._initialized:
            return
        with self._lock:
            if self._initialized:
                return
            with self._connect() as conn:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS memories (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        category TEXT NOT NULL DEFAULT 'general',
                        content TEXT NOT NULL,
                        tags TEXT NOT NULL DEFAULT '',
                        created_at TEXT NOT NULL
                    );

                    CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
                        content,
                        tags,
                        content='memories',
                        content_rowid='id',
                        tokenize='unicode61'
                    );

                    CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
                        INSERT INTO memories_fts(rowid, content, tags) VALUES (new.id, new.content, new.tags);
                    END;

                    CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
                        INSERT INTO memories_fts(memories_fts, rowid, content, tags)
                        VALUES('delete', old.id, old.content, old.tags);
                    END;

                    CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE ON memories BEGIN
                        INSERT INTO memories_fts(memories_fts, rowid, content, tags)
                        VALUES('delete', old.id, old.content, old.tags);
                        INSERT INTO memories_fts(rowid, content, tags) VALUES (new.id, new.content, new.tags);
                    END;

                    CREATE TABLE IF NOT EXISTS interaction_traces (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        created_at TEXT NOT NULL,
                        provider TEXT NOT NULL,
                        model TEXT NOT NULL,
                        agents_json TEXT NOT NULL DEFAULT '[]',
                        total_ms INTEGER NOT NULL DEFAULT 0,
                        rating INTEGER NOT NULL DEFAULT 0,
                        prompt_preview TEXT NOT NULL DEFAULT ''
                    );
                    """
                )
            self._initialized = True

    def add_memory(self, content: str, category: str = "general", tags: str = "") -> Dict[str, Any]:
        self.ensure_schema()
        clean_content = redact_secrets((content or "").strip())[:1000]
        clean_cat = (category or "general").strip()[:40] or "general"
        clean_tags = redact_secrets((tags or "").strip())[:200]
        if not clean_content:
            raise ValueError("Memory content cannot be empty")
        now = _now_bkk()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO memories (category, content, tags, created_at) VALUES (?, ?, ?, ?)",
                (clean_cat, clean_content, clean_tags, now),
            )
            mem_id = int(cur.lastrowid)
            # Keep memory table bounded to protect microSD
            conn.execute(
                "DELETE FROM memories WHERE id NOT IN (SELECT id FROM memories ORDER BY id DESC LIMIT ?)",
                (MAX_MEMORIES,),
            )
            return {
                "id": mem_id,
                "category": clean_cat,
                "content": clean_content,
                "tags": clean_tags,
                "created_at": now,
            }

    def list_memories(self, limit: int = 50) -> List[Dict[str, Any]]:
        self.ensure_schema()
        lim = max(1, min(int(limit), 200))
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, category, content, tags, created_at FROM memories ORDER BY id DESC LIMIT ?",
                (lim,),
            ).fetchall()
            return [dict(r) for r in rows]

    def delete_memory(self, memory_id: int) -> bool:
        self.ensure_schema()
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM memories WHERE id = ?", (int(memory_id),))
            return cur.rowcount > 0

    def search_memories(self, query: str, limit: int = 4) -> List[Dict[str, Any]]:
        """BM25 ranked FTS5 search with Thai-friendly substring fallback."""
        self.ensure_schema()
        q = (query or "").strip()
        if not q:
            return []
        lim = max(1, min(int(limit), 20))
        tokens = [t for t in _TOKEN_RE.findall(q) if len(t) >= 2][:8]
        results: List[Dict[str, Any]] = []
        seen_ids = set()

        with self._lock, self._connect() as conn:
            if tokens:
                fts_expr = " OR ".join(f'"{t}"' for t in tokens)
                try:
                    rows = conn.execute(
                        """
                        SELECT m.id, m.category, m.content, m.tags, m.created_at,
                               bm25(memories_fts) AS score
                        FROM memories_fts
                        JOIN memories m ON m.id = memories_fts.rowid
                        WHERE memories_fts MATCH ?
                        ORDER BY score ASC, m.id DESC
                        LIMIT ?
                        """,
                        (fts_expr, lim),
                    ).fetchall()
                    for r in rows:
                        d = dict(r)
                        seen_ids.add(d["id"])
                        results.append(d)
                except sqlite3.OperationalError:
                    pass

            # Thai continuous-text fallback (unicode61 splits on whitespace, Thai often omits spaces)
            if len(results) < lim:
                like_terms: List[str] = []
                for t in tokens:
                    if len(t) >= 3:
                        like_terms.append(t)
                        if len(t) >= 6:
                            like_terms.append(t[:4])
                            like_terms.append(t[-4:])
                if not like_terms and len(q) >= 2:
                    like_terms.append(q[:12])
                like_terms = list(dict.fromkeys(like_terms))[:6]

                if like_terms:
                    where = " OR ".join(["content LIKE ? OR tags LIKE ?"] * len(like_terms))
                    params: List[Any] = []
                    for term in like_terms:
                        pat = f"%{term}%"
                        params.extend([pat, pat])
                    params.append(lim * 2)
                    rows = conn.execute(
                        f"SELECT id, category, content, tags, created_at FROM memories WHERE {where} ORDER BY id DESC LIMIT ?",
                        params,
                    ).fetchall()
                    for r in rows:
                        if r["id"] not in seen_ids:
                            d = dict(r)
                            d["score"] = 0.0
                            seen_ids.add(d["id"])
                            results.append(d)
                            if len(results) >= lim:
                                break
        return results

    def record_trace(
        self,
        provider: str,
        model: str,
        agents: List[str],
        total_ms: int,
        prompt_preview: str,
    ) -> int:
        self.ensure_schema()
        safe_preview = redact_secrets((prompt_preview or "").strip().replace("\n", " "))[:160]
        now = _now_bkk()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO interaction_traces (created_at, provider, model, agents_json, total_ms, rating, prompt_preview)
                VALUES (?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    now,
                    (provider or "fallback")[:40],
                    (model or "")[:120],
                    json.dumps(agents, ensure_ascii=False),
                    max(0, int(total_ms)),
                    safe_preview,
                ),
            )
            trace_id = int(cur.lastrowid)
            conn.execute(
                "DELETE FROM interaction_traces WHERE id NOT IN (SELECT id FROM interaction_traces ORDER BY id DESC LIMIT ?)",
                (MAX_TRACES,),
            )
            return trace_id

    def rate_trace(self, trace_id: int, rating: int) -> bool:
        self.ensure_schema()
        val = 1 if rating > 0 else (-1 if rating < 0 else 0)
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "UPDATE interaction_traces SET rating = ? WHERE id = ?",
                (val, int(trace_id)),
            )
            return cur.rowcount > 0

    def get_analytics_summary(self) -> Dict[str, Any]:
        self.ensure_schema()
        with self._lock, self._connect() as conn:
            agg = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_turns,
                    COALESCE(AVG(total_ms), 0) AS avg_ms,
                    SUM(CASE WHEN rating = 1 THEN 1 ELSE 0 END) AS thumbs_up,
                    SUM(CASE WHEN rating = -1 THEN 1 ELSE 0 END) AS thumbs_down
                FROM interaction_traces
                """
            ).fetchone()
            mem_cnt = conn.execute("SELECT COUNT(*) AS c FROM memories").fetchone()["c"]
            by_prov_rows = conn.execute(
                """
                SELECT
                    provider,
                    COUNT(*) AS turns,
                    ROUND(AVG(total_ms), 0) AS avg_ms,
                    SUM(CASE WHEN rating = 1 THEN 1 ELSE 0 END) AS up,
                    SUM(CASE WHEN rating = -1 THEN 1 ELSE 0 END) AS down
                FROM interaction_traces
                GROUP BY provider
                ORDER BY turns DESC
                """
            ).fetchall()
            recent_rows = conn.execute(
                """
                SELECT id, created_at, provider, model, agents_json, total_ms, rating, prompt_preview
                FROM interaction_traces
                ORDER BY id DESC
                LIMIT 12
                """
            ).fetchall()

        up = int(agg["thumbs_up"] or 0)
        down = int(agg["thumbs_down"] or 0)
        rated = up + down
        approval_pct = round((up / rated) * 100.0, 1) if rated > 0 else None

        recent = []
        for r in recent_rows:
            d = dict(r)
            try:
                d["agents"] = json.loads(d.pop("agents_json", "[]"))
            except Exception:
                d["agents"] = []
            recent.append(d)

        return {
            "total_turns": int(agg["total_turns"] or 0),
            "avg_ms": int(round(float(agg["avg_ms"] or 0))),
            "thumbs_up": up,
            "thumbs_down": down,
            "approval_pct": approval_pct,
            "memory_count": int(mem_cnt or 0),
            "by_provider": [dict(r) for r in by_prov_rows],
            "recent_traces": recent,
        }


_STORE_CACHE: Dict[str, MemoryStore] = {}


def get_memory_store(db_path: Path) -> MemoryStore:
    key = str(Path(db_path).resolve())
    store = _STORE_CACHE.get(key)
    if store is None:
        store = MemoryStore(Path(db_path))
        _STORE_CACHE[key] = store
    return store
