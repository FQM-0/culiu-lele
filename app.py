#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
《别讲了》数据库服务（Flask 版）
- SQLite 存账号、会话、游戏存档、抽奖记录
- 数据目录由 DATA_DIR 环境变量指定，默认 ./data
- 线上启动：gunicorn app:app
"""

import json
import math
import os
import sqlite3
import hashlib
import secrets
import datetime
from pathlib import Path

from flask import Flask, Response, request

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("DATA_DIR", BASE_DIR / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "data.db"
PAGE = BASE_DIR / "static" / "biejiangliao.html"

# 我的 GM 兑换码（只在本机生效）
ADMIN_CODE = "LELE-9527"

app = Flask(__name__)
app.config["PROVIDE_AUTOMATIC_OPTIONS"] = False


# ---------------- 数据库 ----------------
def connect():
    conn = sqlite3.connect(str(DB_PATH), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def ago(seconds):
    return (datetime.datetime.now() - datetime.timedelta(seconds=seconds)).strftime(
        "%Y-%m-%d %H:%M:%S"
    )


def migrate_legacy():
    legacy = BASE_DIR / "data.db"
    if legacy.exists() and not DB_PATH.exists():
        DB_PATH.write_bytes(legacy.read_bytes())


def init_db():
    conn = connect()
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users(
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            name        TEXT UNIQUE NOT NULL,
            salt        TEXT NOT NULL,
            pwhash      TEXT NOT NULL,
            created_at  TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS sessions(
            token       TEXT PRIMARY KEY,
            user_id     INTEGER NOT NULL,
            created_at  TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS player_state(
            user_id     INTEGER PRIMARY KEY,
            payload     TEXT NOT NULL,
            updated_at  TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS draws(
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id     INTEGER NOT NULL,
            result      TEXT NOT NULL,
            created_at  TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS friends(
            user_id     INTEGER NOT NULL,
            friend_id   INTEGER NOT NULL,
            created_at  TEXT NOT NULL,
            PRIMARY KEY(user_id, friend_id),
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY(friend_id) REFERENCES users(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS duels(
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            challenger_id INTEGER NOT NULL,
            opponent_id   INTEGER NOT NULL,
            level         TEXT NOT NULL,
            words         TEXT NOT NULL,
            c_score       INTEGER NOT NULL,
            c_total       INTEGER NOT NULL,
            c_sec         REAL NOT NULL,
            o_score       INTEGER,
            o_total       INTEGER,
            o_sec         REAL,
            created_at    TEXT NOT NULL,
            played_at     TEXT,
            FOREIGN KEY(challenger_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY(opponent_id) REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS gifts(
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            sender_id   INTEGER NOT NULL,
            receiver_id INTEGER NOT NULL,
            outfit      TEXT NOT NULL,
            created_at  TEXT NOT NULL,
            claimed     INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY(sender_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY(receiver_id) REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS cheers(
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            sender_id   INTEGER NOT NULL,
            receiver_id INTEGER NOT NULL,
            text        TEXT NOT NULL,
            created_at  TEXT NOT NULL,
            claimed     INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY(sender_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY(receiver_id) REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS challenges(
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            day         TEXT NOT NULL,
            user_id     INTEGER NOT NULL,
            score       INTEGER NOT NULL,
            total       INTEGER NOT NULL,
            sec         REAL NOT NULL,
            created_at  TEXT NOT NULL,
            UNIQUE(day, user_id),
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS live_matches(
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            kind        TEXT NOT NULL,
            level       TEXT NOT NULL,
            words       TEXT NOT NULL,
            a_id        INTEGER NOT NULL,
            b_id        INTEGER,
            status      TEXT NOT NULL,
            a_score     INTEGER,
            a_total     INTEGER,
            a_sec       REAL,
            b_score     INTEGER,
            b_total     INTEGER,
            b_sec       REAL,
            created_at  TEXT NOT NULL,
            started_at  TEXT,
            finished_at TEXT,
            FOREIGN KEY(a_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY(b_id) REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_live_status
            ON live_matches(status, kind, created_at);
        """
    )
    conn.commit()
    conn.close()


def hash_pw(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), 120000
    ).hex()


def new_token() -> str:
    return secrets.token_urlsafe(24)


# ---------------- HTTP 工具 ----------------
def json_response(code, obj):
    body = json.dumps(obj, ensure_ascii=False, allow_nan=False).encode("utf-8")
    resp = Response(body, status=code, content_type="application/json; charset=utf-8")
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
    resp.headers["Cache-Control"] = "no-store"
    return resp


# 前端 8 个词库各自的单词数量，用于校验对战/匹配传入的词索引不越界
LEVEL_WORD_COUNTS = {
    "junior": 300, "senior": 300, "cet4": 300, "cet6": 300,
    "kaoyan": 300, "ielts": 300, "toefl": 300, "gre": 300,
}


def get_body():
    try:
        length = int(request.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = request.get_data(cache=False)
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def as_text(value):
    """仅接受字符串并去除首尾空白，其它类型返回空串。"""
    return value.strip() if isinstance(value, str) else ""


def as_int(value, default=None):
    """严格整数转换：拒绝 bool / 非数字字符串 / 非整浮点 / 超大值。"""
    if isinstance(value, bool) or value is None:
        return default
    try:
        if isinstance(value, int):
            return value
        if isinstance(value, float):
            if not math.isfinite(value) or not value.is_integer():
                return default
            return int(value)
        if isinstance(value, str):
            return int(value.strip())
    except (TypeError, ValueError, OverflowError):
        return default
    return default


def as_finite_float(value, default=None):
    """严格有限浮点转换：拒绝 bool / NaN / Infinity / 无法转换的值。"""
    if isinstance(value, bool) or value is None:
        return default
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return number if math.isfinite(number) else default


def safe_round(value, digits=1, default=0.0):
    """把数据库里可能存在的非有限数清洗成可安全输出 JSON 的数值。"""
    number = as_finite_float(value, default)
    if number is None:
        number = default
    return round(number, digits)


def _state_of(conn, uid):
    """读取玩家存档，保证返回 dict（旧数据或异常内容一律当空存档处理）。"""
    row = conn.execute(
        "SELECT payload FROM player_state WHERE user_id = ?", (uid,)
    ).fetchone()
    if not row:
        return {}
    try:
        data = json.loads(row["payload"])
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def auth(conn):
    header = request.headers.get("Authorization") or ""
    if not header.startswith("Bearer "):
        return None
    token = header[7:].strip()
    row = conn.execute(
        "SELECT u.id, u.name FROM sessions s JOIN users u ON u.id = s.user_id "
        "WHERE s.token = ?",
        (token,),
    ).fetchone()
    return row


@app.errorhandler(404)
def handle_404(_e):
    return json_response(404, {"error": "not_found"})


@app.errorhandler(405)
def handle_405(_e):
    return json_response(404, {"error": "not_found"})


# ---------------- 健康检查 ----------------
@app.get("/healthz")
def healthz():
    return "ok", 200


# ---------------- 预检 ----------------
@app.route("/", methods=["OPTIONS"])
@app.route("/<path:any_path>", methods=["OPTIONS"])
def options_preflight(any_path=None):
    resp = Response("", status=204)
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
    return resp


# ---------------- 页面与静态资源 ----------------
@app.get("/")
@app.get("/index.html")
@app.get("/biejiangliao.html")
def serve_page():
    if not PAGE.exists():
        return json_response(404, {"error": "page_missing"})
    resp = app.send_static_file("biejiangliao.html")
    resp.headers["Content-Type"] = "text/html; charset=utf-8"
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/manifest.webmanifest")
def serve_manifest():
    body = json.dumps({
        "name": "别讲了 · 背单词",
        "short_name": "别讲了",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "background_color": "#EDE0D8",
        "theme_color": "#FDF4F6",
        "icons": [{
            "src": "/icon.svg",
            "sizes": "any",
            "type": "image/svg+xml",
            "purpose": "any",
        }],
    }, ensure_ascii=False).encode("utf-8")
    resp = Response(
        body, status=200, content_type="application/manifest+json; charset=utf-8"
    )
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/sw.js")
def serve_sw():
    body = (
        "const C='bjll-v1';\n"
        "self.addEventListener('install',e=>self.skipWaiting());\n"
        "self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));\n"
        "self.addEventListener('fetch',e=>{\n"
        "  const u=new URL(e.request.url);\n"
        "  if(u.pathname.startsWith('/api/')||e.request.method!=='GET') return;\n"
        "  e.respondWith(fetch(e.request).then(r=>{\n"
        "    const cp=r.clone();caches.open(C).then(c=>c.put(e.request,cp));return r;\n"
        "  }).catch(()=>caches.match(e.request).then(r=>r||caches.match('/'))));\n"
        "});\n"
    ).encode("utf-8")
    resp = Response(
        body, status=200, content_type="application/javascript; charset=utf-8"
    )
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/icon.svg")
def serve_icon():
    body = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">'
        '<rect width="512" height="512" rx="112" fill="#FDF4F6"/>'
        '<rect x="128" y="112" width="212" height="300" rx="20" fill="#FBE7DC" stroke="#3A2B28" stroke-width="18"/>'
        '<circle cx="300" cy="268" r="18" fill="#3A2B28"/>'
        '<path d="M356 140 H456 V244 H404 L376 276 V244 H356 Z" fill="#CF6279" stroke="#3A2B28" stroke-width="14" stroke-linejoin="round"/>'
        '<path d="M380 182 H432 M380 208 H416" stroke="#FDF4F6" stroke-width="12" stroke-linecap="round"/>'
        '</svg>'
    ).encode("utf-8")
    resp = Response(body, status=200, content_type="image/svg+xml; charset=utf-8")
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


@app.get("/favicon.ico")
def serve_favicon():
    return Response("", status=204)


# ---------------- 账号 ----------------
@app.post("/api/register")
def _register():
    data = get_body()
    name = as_text(data.get("name"))
    password = data.get("pass")
    seed = data.get("state")

    if len(name) < 2 or len(name) > 12:
        return json_response(400, {"error": "bad_name"})
    if not isinstance(password, str) or len(password) < 1:
        return json_response(400, {"error": "bad_pass"})

    seed_text = None
    if seed is not None:
        if not isinstance(seed, dict):
            return json_response(400, {"error": "bad_state"})
        try:
            seed_text = json.dumps(seed, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError):
            return json_response(400, {"error": "bad_state"})

    conn = connect()
    try:
        exists = conn.execute("SELECT id FROM users WHERE name = ?", (name,)).fetchone()
        if exists:
            return json_response(409, {"error": "name_taken"})

        salt = secrets.token_hex(16)
        try:
            cur = conn.execute(
                "INSERT INTO users(name, salt, pwhash, created_at) VALUES (?,?,?,?)",
                (name, salt, hash_pw(password, salt), now()),
            )
        except sqlite3.IntegrityError:
            conn.rollback()
            return json_response(409, {"error": "name_taken"})
        uid = cur.lastrowid

        if seed_text is not None:
            conn.execute(
                "INSERT INTO player_state(user_id, payload, updated_at) VALUES (?,?,?)",
                (uid, seed_text, now()),
            )

        token = new_token()
        conn.execute(
            "INSERT INTO sessions(token, user_id, created_at) VALUES (?,?,?)",
            (token, uid, now()),
        )
        conn.commit()

        row = conn.execute(
            "SELECT payload FROM player_state WHERE user_id = ?", (uid,)
        ).fetchone()
        state = json.loads(row["payload"]) if row else None
        return json_response(200, {"token": token, "name": name, "state": state})
    finally:
        conn.close()


@app.post("/api/login")
def _login():
    data = get_body()
    name = as_text(data.get("name"))
    password = data.get("pass")
    if not isinstance(password, str):
        password = ""

    conn = connect()
    try:
        user = conn.execute(
            "SELECT * FROM users WHERE name = ?", (name,)
        ).fetchone()
        if not user or hash_pw(password, user["salt"]) != user["pwhash"]:
            return json_response(401, {"error": "bad_credentials"})

        token = new_token()
        conn.execute(
            "INSERT INTO sessions(token, user_id, created_at) VALUES (?,?,?)",
            (token, user["id"], now()),
        )
        conn.commit()

        row = conn.execute(
            "SELECT payload FROM player_state WHERE user_id = ?", (user["id"],)
        ).fetchone()
        state = json.loads(row["payload"]) if row else None
        return json_response(200, {"token": token, "name": user["name"], "state": state})
    finally:
        conn.close()


@app.post("/api/logout")
def _logout():
    conn = connect()
    try:
        header = request.headers.get("Authorization") or ""
        token = header[7:].strip() if header.startswith("Bearer ") else ""
        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
        conn.commit()
        return json_response(200, {"ok": True})
    finally:
        conn.close()


@app.get("/api/ping")
def api_ping():
    return json_response(200, {"ok": True, "db": "sqlite", "time": now()})


@app.get("/api/stats")
def api_stats():
    conn = connect()
    try:
        users = conn.execute("SELECT COUNT(*) c FROM users").fetchone()["c"]
        sessions = conn.execute("SELECT COUNT(*) c FROM sessions").fetchone()["c"]
        saves = conn.execute("SELECT COUNT(*) c FROM player_state").fetchone()["c"]
        draws = conn.execute("SELECT COUNT(*) c FROM draws").fetchone()["c"]
        return json_response(
            200,
            {"users": users, "sessions": sessions, "saves": saves,
             "draws": draws, "db_file": DB_PATH.name},
        )
    finally:
        conn.close()


# ---------------- 存档 & 抽卡 ----------------
@app.get("/api/state")
def api_get_state():
    conn = connect()
    try:
        user = auth(conn)
        if not user:
            return json_response(401, {"error": "unauthorized"})
        row = conn.execute(
            "SELECT payload, updated_at FROM player_state WHERE user_id = ?",
            (user["id"],),
        ).fetchone()
        state = json.loads(row["payload"]) if row else None
        return json_response(
            200,
            {"name": user["name"], "state": state,
             "updated_at": row["updated_at"] if row else None},
        )
    finally:
        conn.close()


@app.put("/api/state")
def _save_state():
    data = get_body()
    conn = connect()
    try:
        user = auth(conn)
        if not user:
            return json_response(401, {"error": "unauthorized"})
        payload = data.get("state")
        if not isinstance(payload, dict):
            return json_response(400, {"error": "bad_state"})
        try:
            payload_text = json.dumps(payload, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError):
            return json_response(400, {"error": "bad_state"})
        conn.execute(
            "INSERT INTO player_state(user_id, payload, updated_at) VALUES (?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET payload = excluded.payload, "
            "updated_at = excluded.updated_at",
            (user["id"], payload_text, now()),
        )
        conn.commit()
        return json_response(200, {"ok": True, "updated_at": now()})
    finally:
        conn.close()


@app.post("/api/draw")
def _draw():
    data = get_body()
    conn = connect()
    try:
        user = auth(conn)
        if not user:
            return json_response(401, {"error": "unauthorized"})
        result = str(data.get("result") or "")[:40]
        conn.execute(
            "INSERT INTO draws(user_id, result, created_at) VALUES (?,?,?)",
            (user["id"], result, now()),
        )
        conn.commit()
        return json_response(200, {"ok": True})
    finally:
        conn.close()


# ---------------- 好友 & 对战 ----------------
def _points_of(conn, uid):
    row = conn.execute(
        "SELECT payload FROM player_state WHERE user_id = ?", (uid,)
    ).fetchone()
    if not row:
        return 0
    try:
        data = json.loads(row["payload"])
        if not isinstance(data, dict):
            return 0
        points = as_int(data.get("points", 0), 0)
        return points if points is not None else 0
    except Exception:
        return 0


@app.get("/api/search")
def _search():
    q = (request.args.get("q") or "").strip()
    conn = connect()
    try:
        user = auth(conn)
        if not user:
            return json_response(401, {"error": "unauthorized"})
        if not q:
            return json_response(200, {"users": []})
        rows = conn.execute(
            "SELECT id, name FROM users WHERE name LIKE ? AND id <> ? ORDER BY name LIMIT 8",
            ("%" + q + "%", user["id"]),
        ).fetchall()
        out = [{"name": r["name"], "points": _points_of(conn, r["id"])} for r in rows]
        return json_response(200, {"users": out})
    finally:
        conn.close()


@app.get("/api/friends")
def _friends():
    conn = connect()
    try:
        user = auth(conn)
        if not user:
            return json_response(401, {"error": "unauthorized"})
        rows = conn.execute(
            "SELECT u.id, u.name FROM friends f JOIN users u ON u.id = f.friend_id "
            "WHERE f.user_id = ? ORDER BY u.name",
            (user["id"],),
        ).fetchall()
        out = []
        for r in rows:
            st = _state_of(conn, r["id"])
            try:
                wp = int(st.get("weekPoints") or 0)
            except Exception:
                wp = 0
            out.append({
                "name": r["name"],
                "points": _points_of(conn, r["id"]),
                "weekPoints": wp,
                "weekId": st.get("weekId") or "",
            })
        return json_response(200, {"friends": out})
    finally:
        conn.close()


@app.post("/api/friends")
def _add_friend():
    data = get_body()
    name = as_text(data.get("name"))
    conn = connect()
    try:
        user = auth(conn)
        if not user:
            return json_response(401, {"error": "unauthorized"})
        if not name or name == user["name"]:
            return json_response(400, {"error": "bad_name"})
        target = conn.execute("SELECT id FROM users WHERE name = ?", (name,)).fetchone()
        if not target:
            return json_response(404, {"error": "not_found"})
        conn.execute(
            "INSERT OR IGNORE INTO friends(user_id, friend_id, created_at) VALUES (?,?,?)",
            (user["id"], target["id"], now()),
        )
        conn.execute(
            "INSERT OR IGNORE INTO friends(user_id, friend_id, created_at) VALUES (?,?,?)",
            (target["id"], user["id"], now()),
        )
        conn.commit()
        return json_response(200, {
            "ok": True,
            "friend": {"name": name, "points": _points_of(conn, target["id"])},
        })
    finally:
        conn.close()


@app.delete("/api/friends")
def _remove_friend():
    data = get_body()
    name = as_text(data.get("name"))
    conn = connect()
    try:
        user = auth(conn)
        if not user:
            return json_response(401, {"error": "unauthorized"})
        target = conn.execute("SELECT id FROM users WHERE name = ?", (name,)).fetchone()
        if not target:
            return json_response(404, {"error": "not_found"})
        conn.execute(
            "DELETE FROM friends WHERE user_id=? AND friend_id=?",
            (user["id"], target["id"]),
        )
        conn.execute(
            "DELETE FROM friends WHERE user_id=? AND friend_id=?",
            (target["id"], user["id"]),
        )
        conn.commit()
        return json_response(200, {"ok": True})
    finally:
        conn.close()


@app.post("/api/duel")
def _create_duel():
    data = get_body()
    name = as_text(data.get("name"))
    level = as_text(data.get("level"))[:20] or "junior"
    words = _words_from(data, level)
    if not words:
        return json_response(400, {"error": "bad_words"})
    score = as_int(data.get("score", 0), None)
    total = as_int(data.get("total", len(words)), None)
    seconds = as_finite_float(data.get("seconds", 0), None)
    if (score is None or total is None or seconds is None
            or not 0 <= score <= 10000 or not 1 <= total <= 10000
            or not 0.0 <= seconds <= 86400.0):
        return json_response(400, {"error": "bad_request"})

    conn = connect()
    try:
        user = auth(conn)
        if not user:
            return json_response(401, {"error": "unauthorized"})
        target = conn.execute("SELECT id FROM users WHERE name = ?", (name,)).fetchone()
        if not target:
            return json_response(404, {"error": "not_found"})
        cur = conn.execute(
            "INSERT INTO duels(challenger_id, opponent_id, level, words, c_score, c_total, c_sec, created_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (user["id"], target["id"], level, json.dumps(words),
             score, total, seconds, now()),
        )
        conn.commit()
        return json_response(200, {"ok": True, "id": cur.lastrowid})
    finally:
        conn.close()


@app.get("/api/duels")
def _duels():
    conn = connect()
    try:
        user = auth(conn)
        if not user:
            return json_response(401, {"error": "unauthorized"})
        uid = user["id"]
        incoming = conn.execute(
            "SELECT d.*, u.name AS from_name FROM duels d JOIN users u ON u.id = d.challenger_id "
            "WHERE d.opponent_id = ? AND d.o_score IS NULL ORDER BY d.id DESC LIMIT 20",
            (uid,),
        ).fetchall()
        history = conn.execute(
            "SELECT d.*, uc.name AS c_name, uo.name AS o_name FROM duels d "
            "JOIN users uc ON uc.id = d.challenger_id JOIN users uo ON uo.id = d.opponent_id "
            "WHERE (d.challenger_id = ? OR d.opponent_id = ?) AND d.o_score IS NOT NULL "
            "ORDER BY d.id DESC LIMIT 20",
            (uid, uid),
        ).fetchall()

        def pack(r):
            try:
                words = json.loads(r["words"])
            except Exception:
                words = []
            return {
                "id": r["id"],
                "level": r["level"],
                "words": words if isinstance(words, list) else [],
                "c_score": r["c_score"], "c_total": r["c_total"], "c_sec": safe_round(r["c_sec"]),
                "o_score": r["o_score"], "o_total": r["o_total"],
                "o_sec": safe_round(r["o_sec"]) if r["o_sec"] is not None else None,
                "created_at": r["created_at"],
            }

        inc = []
        for r in incoming:
            item = pack(r)
            item["from"] = r["from_name"]
            inc.append(item)

        hist = []
        for r in history:
            item = pack(r)
            item["challenger"] = r["c_name"]
            item["opponent"] = r["o_name"]
            item["i_am_challenger"] = (r["challenger_id"] == uid)
            hist.append(item)

        return json_response(200, {"incoming": inc, "history": hist})
    finally:
        conn.close()


@app.get("/api/admin/users")
def _admin_users():
    code = (request.args.get("code") or "").strip().upper()
    if code != ADMIN_CODE:
        return json_response(403, {"error": "forbidden"})
    conn = connect()
    try:
        rows = conn.execute("SELECT id, name FROM users ORDER BY id").fetchall()
        out = []
        for r in rows:
            st = conn.execute(
                "SELECT payload FROM player_state WHERE user_id = ?", (r["id"],)
            ).fetchone()
            s = {}
            if st:
                try:
                    parsed = json.loads(st["payload"])
                except Exception:
                    parsed = {}
                if isinstance(parsed, dict):
                    s = parsed
            own = s.get("own", [])
            if not isinstance(own, list):
                own = []
            bg = s.get("bg", "flesh")
            tone = s.get("tone", "cream")
            out.append({
                "name": r["name"],
                "points": as_int(s.get("points", 0), 0) or 0,
                "own": own,
                "bg": bg if isinstance(bg, str) else "flesh",
                "tone": tone if isinstance(tone, str) else "cream",
            })
        return json_response(200, {"users": out})
    finally:
        conn.close()


# ---------------- 礼物 & 应援 ----------------
@app.get("/api/gifts")
def _gifts():
    conn = connect()
    try:
        user = auth(conn)
        if not user:
            return json_response(401, {"error": "unauthorized"})
        rows = conn.execute(
            "SELECT g.id, g.outfit, g.created_at, u.name AS sender "
            "FROM gifts g JOIN users u ON u.id = g.sender_id "
            "WHERE g.receiver_id = ? AND g.claimed = 0 ORDER BY g.id",
            (user["id"],),
        ).fetchall()
        return json_response(200, {"gifts": [dict(r) for r in rows]})
    finally:
        conn.close()


@app.post("/api/gift")
def _send_gift():
    data = get_body()
    to = as_text(data.get("to"))
    outfit = as_text(data.get("outfit"))
    if not to or not outfit:
        return json_response(400, {"error": "bad_request"})
    conn = connect()
    try:
        user = auth(conn)
        if not user:
            return json_response(401, {"error": "unauthorized"})
        st = conn.execute(
            "SELECT payload FROM player_state WHERE user_id = ?", (user["id"],)
        ).fetchone()
        sender_state = {}
        if st:
            try:
                parsed = json.loads(st["payload"])
            except Exception:
                parsed = {}
            if isinstance(parsed, dict):
                sender_state = parsed
        is_gm = bool(sender_state.get("gm")) or as_text(data.get("code")).upper() == ADMIN_CODE

        target = conn.execute("SELECT id FROM users WHERE name = ?", (to,)).fetchone()
        if not target:
            return json_response(404, {"error": "no_such_user"})
        if target["id"] == user["id"]:
            return json_response(400, {"error": "self"})

        friend = conn.execute(
            "SELECT 1 FROM friends WHERE user_id = ? AND friend_id = ?",
            (user["id"], target["id"]),
        ).fetchone()
        if not friend:
            return json_response(403, {"error": "not_friend"})

        raw_outs = sender_state.get("outfits")
        outs = list(raw_outs) if isinstance(raw_outs, list) else []
        if not is_gm:
            if outfit not in outs:
                return json_response(400, {"error": "not_owned"})
            outs = [x for x in outs if x != outfit]

        conn.execute(
            "INSERT INTO gifts(sender_id, receiver_id, outfit, created_at, claimed) "
            "VALUES(?,?,?,?,0)",
            (user["id"], target["id"], outfit, now()),
        )
        if not is_gm:
            sender_state["outfits"] = outs
            conn.execute(
                "UPDATE player_state SET payload = ?, updated_at = ? WHERE user_id = ?",
                (json.dumps(sender_state, ensure_ascii=False), now(), user["id"]),
            )
        conn.commit()
        return json_response(200, {"ok": True, "unlimited": is_gm, "outfits": outs})
    finally:
        conn.close()


@app.post("/api/gift/claim")
def _claim_gift():
    data = get_body()
    gid = as_int(data.get("id") or 0, None)
    if gid is None:
        return json_response(400, {"error": "bad_request"})
    conn = connect()
    try:
        user = auth(conn)
        if not user:
            return json_response(401, {"error": "unauthorized"})
        row = conn.execute(
            "SELECT * FROM gifts WHERE id = ? AND receiver_id = ?",
            (gid, user["id"]),
        ).fetchone()
        if not row or row["claimed"]:
            return json_response(404, {"error": "not_found"})
        conn.execute("UPDATE gifts SET claimed = 1 WHERE id = ?", (gid,))
        st = conn.execute(
            "SELECT payload FROM player_state WHERE user_id = ?", (user["id"],)
        ).fetchone()
        s = _state_of(conn, user["id"])
        raw_outs = s.get("outfits")
        outs = list(raw_outs) if isinstance(raw_outs, list) else []
        if row["outfit"] not in outs:
            outs.append(row["outfit"])
        s["outfits"] = outs
        payload = json.dumps(s, ensure_ascii=False)
        if st:
            conn.execute(
                "UPDATE player_state SET payload = ?, updated_at = ? WHERE user_id = ?",
                (payload, now(), user["id"]),
            )
        else:
            conn.execute(
                "INSERT INTO player_state(user_id, payload, updated_at) VALUES(?,?,?)",
                (user["id"], payload, now()),
            )
        conn.commit()
        return json_response(200, {"ok": True, "outfit": row["outfit"]})
    finally:
        conn.close()


@app.get("/api/cheers")
def _cheers():
    conn = connect()
    try:
        user = auth(conn)
        if not user:
            return json_response(401, {"error": "unauthorized"})
        rows = conn.execute(
            "SELECT c.id, c.text, c.created_at, u.name AS sender "
            "FROM cheers c JOIN users u ON u.id = c.sender_id "
            "WHERE c.receiver_id = ? AND c.claimed = 0 ORDER BY c.id",
            (user["id"],),
        ).fetchall()
        return json_response(200, {"cheers": [dict(r) for r in rows]})
    finally:
        conn.close()


@app.post("/api/cheer")
def _send_cheer():
    data = get_body()
    to = as_text(data.get("to"))
    text = as_text(data.get("text"))[:60]
    if not to:
        return json_response(400, {"error": "bad_request"})
    conn = connect()
    try:
        user = auth(conn)
        if not user:
            return json_response(401, {"error": "unauthorized"})
        target = conn.execute("SELECT id FROM users WHERE name = ?", (to,)).fetchone()
        if not target:
            return json_response(404, {"error": "no_such_user"})
        if target["id"] == user["id"]:
            return json_response(400, {"error": "self"})
        friend = conn.execute(
            "SELECT 1 FROM friends WHERE user_id = ? AND friend_id = ?",
            (user["id"], target["id"]),
        ).fetchone()
        if not friend:
            return json_response(403, {"error": "not_friend"})
        today = now()[:10]
        dup = conn.execute(
            "SELECT id FROM cheers WHERE sender_id = ? AND receiver_id = ? "
            "AND substr(created_at,1,10) = ?",
            (user["id"], target["id"], today),
        ).fetchone()
        if dup:
            return json_response(200, {"ok": True, "dup": True})
        conn.execute(
            "INSERT INTO cheers(sender_id, receiver_id, text, created_at, claimed) "
            "VALUES(?,?,?,?,0)",
            (user["id"], target["id"], text or "今天也来背两个词吧", now()),
        )
        conn.commit()
        return json_response(200, {"ok": True})
    finally:
        conn.close()


@app.post("/api/cheer/claim")
def _claim_cheer():
    data = get_body()
    cid = as_int(data.get("id") or 0, None)
    if cid is None:
        return json_response(400, {"error": "bad_request"})
    conn = connect()
    try:
        user = auth(conn)
        if not user:
            return json_response(401, {"error": "unauthorized"})
        row = conn.execute(
            "SELECT * FROM cheers WHERE id = ? AND receiver_id = ?",
            (cid, user["id"]),
        ).fetchone()
        if not row or row["claimed"]:
            return json_response(404, {"error": "not_found"})
        conn.execute("UPDATE cheers SET claimed = 1 WHERE id = ?", (cid,))
        conn.commit()
        return json_response(200, {"ok": True})
    finally:
        conn.close()


# ---------------- 挑战 & 周榜 ----------------
@app.get("/api/challenge")
def _challenge_board():
    day = (request.args.get("day") or now()[:10])[:10]
    conn = connect()
    try:
        user = auth(conn)
        rows = conn.execute(
            "SELECT c.score, c.total, c.sec, u.name FROM challenges c "
            "JOIN users u ON u.id = c.user_id WHERE c.day = ? "
            "ORDER BY c.score DESC, c.sec ASC LIMIT 20",
            (day,),
        ).fetchall()
        board = [{"name": r["name"], "score": r["score"],
                  "total": r["total"], "sec": safe_round(r["sec"])} for r in rows]
        me = None
        if user:
            mine = conn.execute(
                "SELECT score, total, sec FROM challenges WHERE day = ? AND user_id = ?",
                (day, user["id"]),
            ).fetchone()
            if mine:
                rank = conn.execute(
                    "SELECT COUNT(*) c FROM challenges WHERE day = ? AND "
                    "(score > ? OR (score = ? AND sec < ?))",
                    (day, mine["score"], mine["score"], mine["sec"]),
                ).fetchone()["c"] + 1
                me = {"score": mine["score"], "total": mine["total"],
                      "sec": safe_round(mine["sec"]), "rank": rank,
                      "count": len(board)}
        return json_response(200, {"day": day, "board": board, "me": me})
    finally:
        conn.close()


@app.get("/api/weekly")
def _weekly_board():
    conn = connect()
    try:
        user = auth(conn)
        today = datetime.date.today()
        monday = today - datetime.timedelta(days=today.weekday())
        key = "%d-%d-%d" % (monday.year, monday.month, monday.day)
        rows = conn.execute(
            "SELECT u.name, p.payload FROM users u "
            "LEFT JOIN player_state p ON p.user_id = u.id"
        ).fetchall()
        full = []
        for r in rows:
            st = {}
            if r["payload"]:
                try:
                    parsed = json.loads(r["payload"])
                except Exception:
                    parsed = {}
                if isinstance(parsed, dict):
                    st = parsed
            pts = as_int(st.get("weekPoints") or 0, 0) or 0
            week_id = st.get("weekId")
            if not isinstance(week_id, str) or week_id != key:
                pts = 0
            full.append({"name": r["name"], "pts": max(0, pts)})
        full.sort(key=lambda x: -x["pts"])
        me = None
        if user:
            for i, b in enumerate(full):
                if b["name"] == user["name"]:
                    me = {"rank": i + 1, "pts": b["pts"]}
                    break
            if me is None:
                me = {"rank": len(full) + 1, "pts": 0}
        board = full[:20]
        return json_response(200, {"week": key, "board": board, "me": me})
    finally:
        conn.close()


@app.post("/api/challenge")
def _submit_challenge():
    data = get_body()
    score = as_int(data.get("score", 0), None)
    total = as_int(data.get("total", 10), None)
    sec = as_finite_float(data.get("seconds", 0), None)
    if (score is None or total is None or sec is None
            or not 0 <= score <= 100000 or not 1 <= total <= 100000
            or not 0.0 <= sec <= 86400.0):
        return json_response(400, {"error": "bad_request"})
    score = max(0, score)
    total = max(1, total)
    sec = max(0.0, sec)
    day = now()[:10]
    conn = connect()
    try:
        user = auth(conn)
        if not user:
            return json_response(401, {"error": "unauthorized"})
        row = conn.execute(
            "SELECT * FROM challenges WHERE day = ? AND user_id = ?",
            (day, user["id"]),
        ).fetchone()
        improved = True
        if row:
            better = score > row["score"] or (score == row["score"] and sec < row["sec"])
            improved = better
            if better:
                conn.execute(
                    "UPDATE challenges SET score=?, total=?, sec=?, created_at=? "
                    "WHERE id=?",
                    (score, total, sec, now(), row["id"]),
                )
        else:
            conn.execute(
                "INSERT INTO challenges(day, user_id, score, total, sec, created_at) "
                "VALUES(?,?,?,?,?,?)",
                (day, user["id"], score, total, sec, now()),
            )
        conn.commit()
        return json_response(200, {"ok": True, "improved": improved})
    finally:
        conn.close()


@app.post("/api/duel/play")
def _play_duel():
    data = get_body()
    conn = connect()
    try:
        user = auth(conn)
        if not user:
            return json_response(401, {"error": "unauthorized"})
        did = as_int(data.get("id") or 0, None)
        if did is None:
            return json_response(400, {"error": "bad_request"})
        row = conn.execute("SELECT * FROM duels WHERE id = ?", (did,)).fetchone()
        if not row or row["opponent_id"] != user["id"]:
            return json_response(404, {"error": "not_found"})
        if row["o_score"] is not None:
            return json_response(409, {"error": "already_played"})
        score = as_int(data.get("score", 0), None)
        total = as_int(data.get("total", 0), None)
        seconds = as_finite_float(data.get("seconds", 0), None)
        if (score is None or total is None or seconds is None
                or not 0 <= score <= 10000 or not 0 <= total <= 10000
                or not 0.0 <= seconds <= 86400.0):
            return json_response(400, {"error": "bad_request"})
        conn.execute(
            "UPDATE duels SET o_score=?, o_total=?, o_sec=?, played_at=? WHERE id=?",
            (score, total, seconds, now(), did),
        )
        conn.commit()
        return json_response(200, {
            "ok": True,
            "c_score": row["c_score"],
            "c_sec": safe_round(row["c_sec"]),
        })
    finally:
        conn.close()


# ---------------- 真人匹配 ----------------
def _words_from(data, level):
    raw = data.get("words")
    if not isinstance(raw, list):
        return None
    limit = LEVEL_WORD_COUNTS.get(level)
    if not limit:
        return None
    words = []
    for w in raw[:20]:
        n = as_int(w, None)
        if n is None or n < 0 or n >= limit:
            return None
        words.append(n)
    if not words:
        return None
    return words


def _pack_live(conn, row, uid):
    role = "a" if row["a_id"] == uid else "b"
    opp_id = row["b_id"] if role == "a" else row["a_id"]
    opp = None
    if opp_id:
        r = conn.execute("SELECT name FROM users WHERE id = ?", (opp_id,)).fetchone()
        opp = r["name"] if r else None

    def sec(v):
        return safe_round(v) if v is not None else None

    return {
        "id": row["id"],
        "kind": row["kind"],
        "level": row["level"],
        "words": json.loads(row["words"]),
        "status": row["status"],
        "role": role,
        "opponent": opp,
        "a_score": row["a_score"], "a_total": row["a_total"], "a_sec": sec(row["a_sec"]),
        "b_score": row["b_score"], "b_total": row["b_total"], "b_sec": sec(row["b_sec"]),
        "created_at": row["created_at"],
    }


def _clean_live(conn, uid=None):
    conn.execute(
        "DELETE FROM live_matches WHERE status IN ('waiting','ready','playing') "
        "AND created_at < ?",
        (ago(900),),
    )
    conn.execute(
        "DELETE FROM live_matches WHERE kind='random' AND status='waiting' "
        "AND created_at < ?",
        (ago(90),),
    )
    conn.execute(
        "DELETE FROM live_matches WHERE status='playing' AND created_at < ?",
        (ago(300),),
    )
    conn.execute(
        "DELETE FROM live_matches WHERE status='done' AND created_at < ?",
        (ago(86400),),
    )


@app.post("/api/match/join")
def _match_join():
    data = get_body()
    level = as_text(data.get("level"))[:20] or "junior"
    words = _words_from(data, level)
    if not words:
        return json_response(400, {"error": "bad_words"})
    conn = connect()
    try:
        user = auth(conn)
        if not user:
            return json_response(401, {"error": "unauthorized"})
        uid = user["id"]
        conn.execute("BEGIN IMMEDIATE")
        try:
            _clean_live(conn, uid)
            row = conn.execute(
                "SELECT * FROM live_matches WHERE "
                "(status='waiting' AND a_id = ?) OR "
                "(status='ready' AND a_id = ?) OR "
                "(status='playing' AND (a_id = ? OR b_id = ?)) "
                "ORDER BY id DESC LIMIT 1",
                (uid, uid, uid, uid),
            ).fetchone()
            if row:
                conn.commit()
                return json_response(200, {"match": _pack_live(conn, row, uid)})

            row = conn.execute(
                "SELECT * FROM live_matches WHERE kind='random' AND status='waiting' "
                "AND b_id IS NULL AND a_id <> ? AND created_at >= ? "
                "ORDER BY id LIMIT 1",
                (uid, ago(90)),
            ).fetchone()
            if row:
                conn.execute(
                    "UPDATE live_matches SET b_id = ?, status = 'playing', started_at = ? "
                    "WHERE id = ?",
                    (uid, now(), row["id"]),
                )
                conn.commit()
                row = conn.execute(
                    "SELECT * FROM live_matches WHERE id = ?", (row["id"],)
                ).fetchone()
                return json_response(200, {"match": _pack_live(conn, row, uid)})

            cur = conn.execute(
                "INSERT INTO live_matches(kind, level, words, a_id, status, created_at) "
                "VALUES ('random', ?, ?, ?, 'waiting', ?)",
                (level, json.dumps(words), uid, now()),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM live_matches WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
            return json_response(200, {"match": _pack_live(conn, row, uid)})
        except Exception:
            conn.rollback()
            raise
    finally:
        conn.close()


@app.post("/api/match/friend")
def _match_friend():
    data = get_body()
    name = as_text(data.get("name"))
    level = as_text(data.get("level"))[:20] or "junior"
    words = _words_from(data, level)
    if not name or not words:
        return json_response(400, {"error": "bad_request"})
    conn = connect()
    try:
        user = auth(conn)
        if not user:
            return json_response(401, {"error": "unauthorized"})
        uid = user["id"]
        target = conn.execute("SELECT id FROM users WHERE name = ?", (name,)).fetchone()
        if not target:
            return json_response(404, {"error": "not_found"})
        target_id = target["id"]
        if target_id == uid:
            return json_response(400, {"error": "self"})
        friend = conn.execute(
            "SELECT 1 FROM friends WHERE user_id = ? AND friend_id = ?",
            (uid, target_id),
        ).fetchone()
        if not friend:
            return json_response(403, {"error": "not_friend"})

        conn.execute("BEGIN IMMEDIATE")
        try:
            _clean_live(conn, uid)
            active = conn.execute(
                "SELECT * FROM live_matches WHERE "
                "(status='waiting' AND a_id = ?) OR "
                "(status='ready' AND a_id = ?) OR "
                "(status='playing' AND (a_id = ? OR b_id = ?)) "
                "ORDER BY id DESC LIMIT 1",
                (uid, uid, uid, uid),
            ).fetchone()
            if active:
                conn.commit()
                return json_response(409, {"error": "busy"})
            busy = conn.execute(
                "SELECT 1 FROM live_matches WHERE status='playing' "
                "AND (a_id = ? OR b_id = ?)",
                (target_id, target_id),
            ).fetchone()
            if busy:
                return json_response(409, {"error": "opponent_busy"})
            cur = conn.execute(
                "INSERT INTO live_matches(kind, level, words, a_id, b_id, status, created_at) "
                "VALUES ('friend', ?, ?, ?, ?, 'ready', ?)",
                (level, json.dumps(words), uid, target_id, now()),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM live_matches WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
            return json_response(200, {"match": _pack_live(conn, row, uid)})
        except Exception:
            conn.rollback()
            raise
    finally:
        conn.close()


@app.get("/api/match/status")
def _match_status():
    raw_id = request.args.get("id")
    conn = connect()
    try:
        user = auth(conn)
        if not user:
            return json_response(401, {"error": "unauthorized"})
        mid = as_int(raw_id if raw_id not in (None, "") else 0, None)
        if mid is None:
            return json_response(400, {"error": "bad_request"})
        row = conn.execute(
            "SELECT * FROM live_matches WHERE id = ? AND (a_id = ? OR b_id = ?)",
            (mid, user["id"], user["id"]),
        ).fetchone()
        if not row:
            return json_response(404, {"error": "not_found"})
        return json_response(200, {"match": _pack_live(conn, row, user["id"])})
    finally:
        conn.close()


@app.get("/api/match/invites")
def _match_invites():
    conn = connect()
    try:
        user = auth(conn)
        if not user:
            return json_response(401, {"error": "unauthorized"})
        _clean_live(conn, user["id"])
        conn.commit()
        rows = conn.execute(
            "SELECT m.*, u.name AS from_name FROM live_matches m "
            "JOIN users u ON u.id = m.a_id "
            "WHERE m.kind='friend' AND m.b_id = ? AND m.status='ready' "
            "AND m.created_at >= ? ORDER BY m.id DESC LIMIT 10",
            (user["id"], ago(600)),
        ).fetchall()
        out = []
        for r in rows:
            try:
                word_list = json.loads(r["words"])
            except Exception:
                word_list = []
            out.append({
                "id": r["id"],
                "from": r["from_name"],
                "level": r["level"],
                "words": len(word_list) if isinstance(word_list, list) else 0,
                "created_at": r["created_at"],
            })
        return json_response(200, {"invites": out})
    finally:
        conn.close()


@app.post("/api/match/accept")
def _match_accept():
    data = get_body()
    conn = connect()
    try:
        user = auth(conn)
        if not user:
            return json_response(401, {"error": "unauthorized"})
        mid = as_int(data.get("id") or 0, None)
        if mid is None:
            return json_response(400, {"error": "bad_request"})
        uid = user["id"]
        conn.execute("BEGIN IMMEDIATE")
        try:
            _clean_live(conn, uid)
            row = conn.execute(
                "SELECT * FROM live_matches WHERE id = ? AND b_id = ? "
                "AND kind='friend' AND status IN ('ready','playing')",
                (mid, uid),
            ).fetchone()
            if not row:
                conn.commit()
                return json_response(404, {"error": "not_found"})
            if row["status"] == "playing":
                conn.commit()
                return json_response(200, {"match": _pack_live(conn, row, uid)})
            conn.execute(
                "DELETE FROM live_matches WHERE kind='random' AND status='waiting' "
                "AND a_id = ? AND id <> ?",
                (uid, mid),
            )
            conn.execute(
                "DELETE FROM live_matches WHERE kind='friend' AND status='ready' "
                "AND a_id = ? AND id <> ?",
                (uid, mid),
            )
            busy = conn.execute(
                "SELECT 1 FROM live_matches WHERE status='playing' AND id <> ? "
                "AND (a_id = ? OR b_id = ? OR a_id = ? OR b_id = ?)",
                (mid, uid, uid, row["a_id"], row["a_id"]),
            ).fetchone()
            if busy:
                conn.commit()
                return json_response(409, {"error": "busy"})
            conn.execute(
                "UPDATE live_matches SET status='playing', started_at = ? WHERE id = ?",
                (now(), mid),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM live_matches WHERE id = ?", (mid,)
            ).fetchone()
            return json_response(200, {"match": _pack_live(conn, row, uid)})
        except Exception:
            conn.rollback()
            raise
    finally:
        conn.close()


@app.post("/api/match/result")
def _match_result():
    data = get_body()
    conn = connect()
    try:
        user = auth(conn)
        if not user:
            return json_response(401, {"error": "unauthorized"})
        mid = as_int(data.get("id") or 0, None)
        if mid is None:
            return json_response(400, {"error": "bad_request"})
        uid = user["id"]
        conn.execute("BEGIN IMMEDIATE")
        try:
            _clean_live(conn, uid)
            row = conn.execute(
                "SELECT * FROM live_matches WHERE id = ? AND (a_id = ? OR b_id = ?)",
                (mid, uid, uid),
            ).fetchone()
            if not row:
                conn.commit()
                return json_response(404, {"error": "not_found"})
            if row["status"] not in ("playing", "done"):
                conn.commit()
                return json_response(409, {"error": "not_playing"})
            words = json.loads(row["words"])
            total = len(words)
            score = as_int(data.get("score", 0), None)
            seconds = as_finite_float(data.get("seconds", 0), None)
            if score is None or seconds is None:
                conn.commit()
                return json_response(400, {"error": "bad_result"})
            score = max(0, min(total, score))
            seconds = max(0.0, min(3600.0, seconds))
            if row["a_id"] == uid and row["a_score"] is None:
                conn.execute(
                    "UPDATE live_matches SET a_score=?, a_total=?, a_sec=? WHERE id=?",
                    (score, total, seconds, mid),
                )
            elif row["b_id"] == uid and row["b_score"] is None:
                conn.execute(
                    "UPDATE live_matches SET b_score=?, b_total=?, b_sec=? WHERE id=?",
                    (score, total, seconds, mid),
                )
            row = conn.execute(
                "SELECT * FROM live_matches WHERE id = ?", (mid,)
            ).fetchone()
            if row["a_score"] is not None and row["b_score"] is not None:
                conn.execute(
                    "UPDATE live_matches SET status='done', finished_at=? WHERE id=?",
                    (now(), mid),
                )
                conn.commit()
                row = conn.execute(
                    "SELECT * FROM live_matches WHERE id = ?", (mid,)
                ).fetchone()
            else:
                conn.commit()
            return json_response(200, {"match": _pack_live(conn, row, uid)})
        except Exception:
            conn.rollback()
            raise
    finally:
        conn.close()


@app.post("/api/match/cancel")
def _match_cancel():
    data = get_body()
    conn = connect()
    try:
        user = auth(conn)
        if not user:
            return json_response(401, {"error": "unauthorized"})
        mid = as_int(data.get("id") or 0, None)
        if mid is None:
            return json_response(400, {"error": "bad_request"})
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                "SELECT * FROM live_matches WHERE id = ? AND (a_id = ? OR b_id = ?)",
                (mid, user["id"], user["id"]),
            ).fetchone()
            if not row:
                conn.commit()
                return json_response(404, {"error": "not_found"})
            if row["status"] not in ("waiting", "ready"):
                conn.commit()
                return json_response(409, {"error": "already_started"})
            conn.execute("DELETE FROM live_matches WHERE id = ?", (mid,))
            conn.commit()
            return json_response(200, {"ok": True})
        except Exception:
            conn.rollback()
            raise
    finally:
        conn.close()


# ---------------- 启动初始化 ----------------
migrate_legacy()
init_db()
