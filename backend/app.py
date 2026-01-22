import os
import secrets
import pymysql
from dotenv import load_dotenv

from flask import Flask, request, jsonify, make_response
from flask_cors import CORS
from werkzeug.security import generate_password_hash, check_password_hash

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET", "dev-secret-change-me")

# -----------------------------
# CORS (cookies/credentials)
# -----------------------------
def _is_allowed_origin(origin: str) -> bool:
    if not origin:
        return False
    return origin.startswith("http://localhost") or origin.startswith("http://127.0.0.1")

CORS(
    app,
    supports_credentials=True,
    resources={r"/api/*": {"origins": _is_allowed_origin}},
)

@app.before_request
def handle_preflight():
    if request.method == "OPTIONS":
        resp = make_response("", 204)
        return add_cors_headers(resp)

@app.after_request
def add_cors_headers(resp):
    origin = request.headers.get("Origin") or ""
    if _is_allowed_origin(origin):
        resp.headers["Access-Control-Allow-Origin"] = origin
        resp.headers["Vary"] = "Origin"
        resp.headers["Access-Control-Allow-Credentials"] = "true"
        resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
        resp.headers["Access-Control-Allow-Methods"] = "GET,POST,PUT,PATCH,DELETE,OPTIONS"
    return resp


# -----------------------------
# DB
# -----------------------------
def db():
    return pymysql.connect(
        host=os.getenv("MYSQL_HOST", "localhost"),
        port=int(os.getenv("MYSQL_PORT", "3306")),
        user=os.getenv("MYSQL_USER", "root"),
        password=os.getenv("MYSQL_PASSWORD", ""),
        database=os.getenv("MYSQL_DB", "mos_transport"),
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=True,
    )


# -----------------------------
# Sessions/Auth helpers
# -----------------------------
SESSION_TTL_DAYS = 14

def create_session(user_id: int) -> str:
    sid = secrets.token_hex(32)
    con = db()
    try:
        with con.cursor() as cur:
            cur.execute(
                """
                INSERT INTO sessions(session_id, user_id, expires_at)
                VALUES (%s, %s, DATE_ADD(NOW(), INTERVAL %s DAY))
                """,
                (sid, user_id, SESSION_TTL_DAYS),
            )
        return sid
    finally:
        con.close()

def delete_session(session_id: str) -> None:
    con = db()
    try:
        with con.cursor() as cur:
            cur.execute("DELETE FROM sessions WHERE session_id=%s", (session_id,))
    finally:
        con.close()

def current_user():
    sid = request.cookies.get("session_id")
    if not sid:
        return None

    con = db()
    try:
        with con.cursor() as cur:
            cur.execute(
                """
                SELECT u.id, u.email, u.nickname
                FROM sessions s
                JOIN users u ON u.id = s.user_id
                WHERE s.session_id=%s
                  AND (s.expires_at IS NULL OR s.expires_at > NOW())
                LIMIT 1
                """,
                (sid,),
            )
            return cur.fetchone()
    finally:
        con.close()

def require_user():
    u = current_user()
    if not u:
        return None, (jsonify({"error": "unauthorized"}), 401)
    return u, None


# -----------------------------
# Debug routes
# -----------------------------
@app.get("/routes")
def routes():
    return jsonify(sorted([str(r) for r in app.url_map.iter_rules()]))

@app.get("/")
def home():
    return "Backend OK. Use /health and /api/*"

@app.get("/health")
def health():
    return jsonify({"ok": True})


# -----------------------------
# Auth API
# -----------------------------
@app.get("/api/me")
def api_me():
    return jsonify({"user": current_user()})

@app.post("/api/auth/register")
def api_register():
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    if not email or "@" not in email:
        return jsonify({"error": "Некорректный email"}), 400
    if len(password) < 6:
        return jsonify({"error": "Пароль минимум 6 символов"}), 400

    pw_hash = generate_password_hash(password)

    con = db()
    try:
        with con.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE email=%s LIMIT 1", (email,))
            if cur.fetchone():
                return jsonify({"error": "Пользователь с таким email уже существует"}), 400

            cur.execute(
                "INSERT INTO users(email, password_hash) VALUES (%s, %s)",
                (email, pw_hash),
            )
            user_id = cur.lastrowid
    finally:
        con.close()

    sid = create_session(user_id)
    resp = make_response(jsonify({"ok": True}))
    resp.set_cookie(
        "session_id",
        sid,
        httponly=True,
        samesite="Lax",
        secure=False,
        path="/",  # ВАЖНО
    )
    return resp

@app.post("/api/auth/login")
def api_login():
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    if not email or not password:
        return jsonify({"error": "Введите email и пароль"}), 400

    con = db()
    try:
        with con.cursor() as cur:
            cur.execute(
                "SELECT id, password_hash FROM users WHERE email=%s LIMIT 1",
                (email,),
            )
            u = cur.fetchone()
    finally:
        con.close()

    if not u or not check_password_hash(u["password_hash"], password):
        return jsonify({"error": "Неверный email или пароль"}), 401

    sid = create_session(u["id"])
    resp = make_response(jsonify({"ok": True}))
    resp.set_cookie(
        "session_id",
        sid,
        httponly=True,
        samesite="Lax",
        secure=False,
        path="/",  # ВАЖНО
    )
    return resp

@app.post("/api/logout")
def api_logout():
    sid = request.cookies.get("session_id")
    if sid:
        delete_session(sid)

    resp = make_response(jsonify({"ok": True}))
    resp.set_cookie("session_id", "", expires=0, path="/")
    return resp


# -----------------------------
# Profile
# -----------------------------
@app.post("/api/profile")
def api_profile():
    u, err = require_user()
    if err:
        return err

    data = request.get_json(silent=True) or {}
    nickname = (data.get("nickname") or "").strip()

    if len(nickname) < 2:
        return jsonify({"error": "Имя слишком короткое"}), 400
    if len(nickname) > 50:
        return jsonify({"error": "Имя слишком длинное"}), 400

    con = db()
    try:
        with con.cursor() as cur:
            cur.execute("UPDATE users SET nickname=%s WHERE id=%s", (nickname, u["id"]))
        return jsonify({"ok": True})
    finally:
        con.close()


# -----------------------------
# Houses
# -----------------------------
@app.get("/api/houses")
def api_houses():
    bbox = request.args.get("bbox")
    limit = int(request.args.get("limit", "20000"))
    limit = max(1, min(limit, 20000))

    if not bbox:
        return jsonify({"error": "bbox required: west,south,east,north"}), 400

    try:
        west, south, east, north = map(float, bbox.split(","))
    except Exception:
        return jsonify({"error": "bbox must be: west,south,east,north"}), 400

    sql = """
      SELECT h.unom, h.lon, h.lat, f.cluster_id
      FROM houses h
      LEFT JOIN house_features f ON f.unom = h.unom
      WHERE h.lon IS NOT NULL AND h.lat IS NOT NULL
        AND h.lon >= %s AND h.lon <= %s
        AND h.lat >= %s AND h.lat <= %s
      LIMIT %s
    """

    con = db()
    try:
        with con.cursor() as cur:
            cur.execute(sql, (west, east, south, north, limit))
            rows = cur.fetchall()
        return jsonify({"features": rows})
    finally:
        con.close()

@app.get("/api/house/<int:unom>")
def api_house_detail(unom: int):
    radius_m = int(request.args.get("radius", "500"))
    radius_m = max(50, min(radius_m, 2000))

    con = db()
    try:
        with con.cursor() as cur:
            cur.execute(
                "SELECT unom, address, lon, lat FROM houses WHERE unom=%s LIMIT 1",
                (unom,),
            )
            h = cur.fetchone()
            if not h or h["lon"] is None or h["lat"] is None:
                return jsonify({"error": "house not found or no coordinates"}), 404

            cur.execute(
                """
                SELECT dist_stop_m, dist_metro_m, stops_200, stops_500, stops_800, stops_1000, cluster_id
                FROM house_features
                WHERE unom = %s
                LIMIT 1
                """,
                (unom,),
            )
            feat = cur.fetchone() or {}

            lon = float(h["lon"])
            lat = float(h["lat"])

            cur.execute(
                """
                SELECT id, name, lon, lat,
                       (6371000 * 2 * ASIN(SQRT(
                         POWER(SIN(RADIANS(lat - %s) / 2), 2) +
                         COS(RADIANS(%s)) * COS(RADIANS(lat)) *
                         POWER(SIN(RADIANS(lon - %s) / 2), 2)
                       ))) AS dist_m
                FROM bus_stops
                WHERE lon IS NOT NULL AND lat IS NOT NULL
                HAVING dist_m <= %s
                ORDER BY dist_m ASC
                LIMIT 200
                """,
                (lat, lat, lon, radius_m),
            )
            stops = cur.fetchall()

            cur.execute(
                """
                SELECT id, name, line, lon, lat,
                       (6371000 * 2 * ASIN(SQRT(
                         POWER(SIN(RADIANS(lat - %s) / 2), 2) +
                         COS(RADIANS(%s)) * COS(RADIANS(lat)) *
                         POWER(SIN(RADIANS(lon - %s) / 2), 2)
                       ))) AS dist_m
                FROM metro_stations
                WHERE lon IS NOT NULL AND lat IS NOT NULL
                HAVING dist_m <= %s
                ORDER BY dist_m ASC
                LIMIT 50
                """,
                (lat, lat, lon, radius_m),
            )
            metro = cur.fetchall()

        return jsonify(
            {
                "house": h,
                "features": feat,
                "radius_m": radius_m,
                "stops": stops,
                "metro": metro,
                "stops_count": len(stops),
                "metro_count": len(metro),
            }
        )
    finally:
        con.close()

@app.get("/api/search")
def api_search():
    q = request.args.get("q", "").strip()
    limit = int(request.args.get("limit", "10"))
    limit = max(1, min(limit, 50))

    if len(q) < 3:
        return jsonify({"items": []})

    con = db()
    try:
        with con.cursor() as cur:
            cur.execute(
                """
                SELECT unom, address, lon, lat
                FROM houses
                WHERE address IS NOT NULL
                  AND lon IS NOT NULL AND lat IS NOT NULL
                  AND address LIKE %s
                ORDER BY LENGTH(address) ASC
                LIMIT %s
                """,
                (f"%{q}%", limit),
            )
            rows = cur.fetchall()
        return jsonify({"items": rows})
    finally:
        con.close()


# -----------------------------
# Proposals
# -----------------------------
@app.get("/api/proposals")
def api_proposals_list():
    u, err = require_user()
    if err:
        return err

    con = db()
    try:
        with con.cursor() as cur:
            cur.execute(
                """
                SELECT id, name, kind, lon, lat, comment, status, created_at
                FROM proposals
                WHERE user_id=%s
                ORDER BY created_at DESC
                LIMIT 200
                """,
                (u["id"],),
            )
            rows = cur.fetchall()
        return jsonify({"items": rows})
    finally:
        con.close()

@app.post("/api/proposals")
def api_proposals_create():
    u, err = require_user()
    if err:
        return err

    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    kind = (data.get("kind") or "stop").strip()
    lon = data.get("lon")
    lat = data.get("lat")
    comment = (data.get("comment") or "").strip()

    if not name:
        return jsonify({"error": "Название обязательно"}), 400
    if kind not in ("stop", "metro"):
        return jsonify({"error": "kind должен быть stop или metro"}), 400

    try:
        lon = float(lon)
        lat = float(lat)
    except Exception:
        return jsonify({"error": "lon/lat должны быть числами"}), 400

    con = db()
    try:
        with con.cursor() as cur:
            cur.execute(
                """
                INSERT INTO proposals(user_id, name, kind, lon, lat, comment)
                VALUES (%s,%s,%s,%s,%s,%s)
                """,
                (u["id"], name, kind, lon, lat, comment),
            )
        return jsonify({"ok": True})
    finally:
        con.close()

@app.post("/api/proposals/<int:pid>/delete")
def api_proposals_delete(pid: int):
    u, err = require_user()
    if err:
        return err

    con = db()
    try:
        with con.cursor() as cur:
            cur.execute("DELETE FROM proposals WHERE id=%s AND user_id=%s", (pid, u["id"]))
            if cur.rowcount == 0:
                return jsonify({"error": "not found"}), 404
        return jsonify({"ok": True})
    finally:
        con.close()


if __name__ == "__main__":
    # ВАЖНО: для фронта лучше использовать API_BASE = "http://localhost:8080"
    app.run(host="0.0.0.0", port=8080, debug=True)
