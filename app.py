import csv
import io
import json
import os
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from functools import wraps
from uuid import uuid4

import jwt
import redis
from werkzeug.exceptions import HTTPException
from flask import (
    Flask,
    Response,
    flash,
    g,
    jsonify,
    make_response,
    redirect,
    render_template,
    request,
    url_for,
)
from pymongo import MongoClient
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("APP_SECRET_KEY", "dev-secret-key")
app.config["JWT_SECRET"] = os.getenv("JWT_SECRET", "jwt-dev-secret")
app.config["DB_PATH"] = os.getenv("DB_PATH", "data/app.db")
app.config["JWT_TTL_SECONDS"] = int(os.getenv("JWT_TTL_SECONDS", "3600"))
app.config["REDIS_SESSION_TTL"] = int(os.getenv("REDIS_SESSION_TTL", "3600"))
app.config["MONGO_LOG_TTL_DAYS"] = int(os.getenv("MONGO_LOG_TTL_DAYS", "30"))

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
MONGO_URL = os.getenv("MONGO_URL", "mongodb://localhost:27017/")
MONGO_DB = os.getenv("MONGO_DB", "subd_logs")

redis_client = redis.Redis.from_url(REDIS_URL, decode_responses=True)
mongo_client = MongoClient(MONGO_URL)
mongo_db = mongo_client[MONGO_DB]
mongo_logs = mongo_db["logs"]
mongo_users = mongo_db["user_profiles"]
pubsub_listener_started = False


def setup_mongo_indexes():
    mongo_logs.create_index("created_at", expireAfterSeconds=60 * 60 * 24 * app.config["MONGO_LOG_TTL_DAYS"])
    mongo_logs.create_index([("username", 1), ("event_type", 1), ("created_at", -1)])
    mongo_users.create_index("user_id", unique=True)


def get_db():
    if "db" not in g:
        os.makedirs(os.path.dirname(app.config["DB_PATH"]), exist_ok=True)
        g.db = sqlite3.connect(app.config["DB_PATH"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def execute_sql(sql, params=(), fetch="none", log_query=True):
    db = get_db()
    started = time.time()
    cur = db.execute(sql, params)
    if fetch == "one":
        result = cur.fetchone()
    elif fetch == "all":
        result = cur.fetchall()
    else:
        result = cur.rowcount
    db.commit()
    elapsed_ms = int((time.time() - started) * 1000)

    if log_query:
        log_event(
            event_type="DB_QUERY",
            action="SQL_EXECUTION",
            level="INFO",
            details={"sql": sql.split("(")[0][:200], "elapsed_ms": elapsed_ms},
        )
    return result


def row_to_dict(row):
    return dict(row) if row is not None else None


def rows_to_dicts(rows):
    return [dict(row) for row in rows]


def json_dumps(data):
    return json.dumps(data, default=str, ensure_ascii=False)


def cache_get(key):
    raw = redis_client.get(key)
    if not raw:
        return None
    return json.loads(raw)


def cache_set(key, value, ttl):
    redis_client.setex(key, ttl, json_dumps(value))


def invalidate_by_prefix(prefixes):
    for prefix in prefixes:
        for key in redis_client.scan_iter(f"{prefix}*"):
            redis_client.delete(key)


def publish_data_change(entity, action, record_id, actor):
    event = {
        "entity": entity,
        "action": action,
        "record_id": record_id,
        "actor": actor,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    redis_client.publish("data_changes", json_dumps(event))
    redis_client.lpush("pubsub:events", json_dumps(event))
    redis_client.ltrim("pubsub:events", 0, 49)
    log_event(event_type="SYSTEM_EVENT", action="PUBSUB_NOTIFY", details=event)


def handle_pubsub_message(payload):
    entity = payload.get("entity")
    action = payload.get("action")
    # Invalidate distributed cache on every instance when data changes.
    if entity in {"users", "orders", "services", "ports"} and action in {"INSERT", "UPDATE", "DELETE"}:
        invalidate_by_prefix(["cache:users_roles", "cache:orders:list:", "cache:catalog:", "cache:analytics:"])
    redis_client.setex("pubsub:last_sync", 300, json_dumps(payload))


def start_pubsub_listener():
    global pubsub_listener_started
    if pubsub_listener_started:
        return

    def _listener():
        subscriber = redis_client.pubsub(ignore_subscribe_messages=True)
        subscriber.subscribe("data_changes")
        for message in subscriber.listen():
            if message.get("type") != "message":
                continue
            data = message.get("data")
            try:
                payload = json.loads(data) if isinstance(data, str) else data
                if isinstance(payload, dict):
                    handle_pubsub_message(payload)
            except Exception as exc:
                log_event(event_type="APP_ERROR", action="PUBSUB_LISTENER_ERROR", level="ERROR", details={"error": str(exc)})

    thread = threading.Thread(target=_listener, daemon=True, name="redis-pubsub-listener")
    thread.start()
    pubsub_listener_started = True


def sync_user_profile(user_id):
    user = execute_sql(
        "SELECT id, username, full_name, role FROM users WHERE id = ?",
        (user_id,),
        fetch="one",
    )
    if user:
        user_doc = row_to_dict(user)
        mongo_users.update_one(
            {"user_id": user_doc["id"]},
            {"$set": {"user_id": user_doc["id"], "username": user_doc["username"], "full_name": user_doc["full_name"], "role": user_doc["role"]}},
            upsert=True,
        )


def log_event(event_type, action, level="INFO", user_id=None, username=None, details=None):
    doc = {
        "created_at": datetime.now(timezone.utc),
        "event_type": event_type,
        "action": action,
        "level": level,
        "user_id": user_id,
        "username": username,
        "details": details or {},
    }
    try:
        mongo_logs.insert_one(doc)
    except Exception as exc:
        print(f"Mongo log failed: {exc}")


def create_jwt_token(user):
    jti = str(uuid4())
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user["id"],
        "username": user["username"],
        "role": user["role"],
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=app.config["JWT_TTL_SECONDS"])).timestamp()),
    }
    token = jwt.encode(payload, app.config["JWT_SECRET"], algorithm="HS256")
    session_key = f"session:{jti}"
    redis_client.setex(
        session_key,
        app.config["REDIS_SESSION_TTL"],
        json_dumps({"user_id": user["id"], "username": user["username"], "role": user["role"]}),
    )
    return token


def decode_jwt(token):
    return jwt.decode(token, app.config["JWT_SECRET"], algorithms=["HS256"])


def get_token_from_request():
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        return auth_header[7:]
    return request.cookies.get("access_token")


def require_auth(admin_only=False):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            token = get_token_from_request()
            if not token:
                flash("Нужна авторизация.", "error")
                return redirect(url_for("login"))
            try:
                payload = decode_jwt(token)
            except jwt.ExpiredSignatureError:
                flash("Сессия истекла. Войдите снова.", "error")
                return redirect(url_for("login"))
            except jwt.InvalidTokenError:
                flash("Невалидный токен.", "error")
                return redirect(url_for("login"))

            session_key = f"session:{payload['jti']}"
            session_data = redis_client.get(session_key)
            if not session_data:
                flash("Сессия завершена или не найдена в Redis.", "error")
                return redirect(url_for("login"))

            g.current_user = {
                "id": payload["sub"],
                "username": payload["username"],
                "role": payload["role"],
                "jti": payload["jti"],
            }
            if admin_only and g.current_user["role"] != "ADMIN":
                return "Доступ только для администратора", 403
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def build_catalog_cache():
    services_key = "cache:catalog:services"
    ports_key = "cache:catalog:ports"

    services = cache_get(services_key)
    if services is None:
        rows = execute_sql("SELECT id, name, price FROM services ORDER BY name", fetch="all")
        services = rows_to_dicts(rows)
        cache_set(services_key, services, 1200)

    ports = cache_get(ports_key)
    if ports is None:
        rows = execute_sql("SELECT id, name, city FROM ports ORDER BY name", fetch="all")
        ports = rows_to_dicts(rows)
        cache_set(ports_key, ports, 1200)
    return services, ports


def initialize_database():
    schema_path = "sql/01_schema.sql"
    if not os.path.exists(schema_path):
        return
    with open(schema_path, "r", encoding="utf-8") as f:
        script = f.read()
    db = get_db()
    db.executescript(script)
    db.commit()

    user_count = execute_sql("SELECT COUNT(*) AS cnt FROM users", fetch="one")
    if user_count["cnt"] == 0:
        admin_hash = generate_password_hash("admin123")
        user_hash = generate_password_hash("user123")
        execute_sql(
            "INSERT INTO users (username, full_name, password_hash, role) VALUES (?, ?, ?, ?)",
            ("admin", "Администратор системы", admin_hash, "ADMIN"),
        )
        execute_sql(
            "INSERT INTO users (username, full_name, password_hash, role) VALUES (?, ?, ?, ?)",
            ("user1", "Тестовый пользователь", user_hash, "USER"),
        )
        execute_sql("INSERT INTO services (name, price) VALUES (?, ?)", ("Страхование груза", 1200.0))
        execute_sql("INSERT INTO services (name, price) VALUES (?, ?)", ("Экспресс-доставка", 2800.0))
        execute_sql("INSERT INTO services (name, price) VALUES (?, ?)", ("Таможенное сопровождение", 1600.0))
        execute_sql("INSERT INTO ports (name, city) VALUES (?, ?)", ("Port of Rotterdam", "Rotterdam"))
        execute_sql("INSERT INTO ports (name, city) VALUES (?, ?)", ("Port of Singapore", "Singapore"))
        execute_sql("INSERT INTO ports (name, city) VALUES (?, ?)", ("Port of Los Angeles", "Los Angeles"))
        sync_user_profile(1)
        sync_user_profile(2)


    required_ports = [
        ("Port of Rotterdam", "Rotterdam"),
        ("Port of Singapore", "Singapore"),
        ("Port of Los Angeles", "Los Angeles"),
    ]
    for port_name, city in required_ports:
        existing = execute_sql("SELECT id FROM ports WHERE name = ?", (port_name,), fetch="one")
        if existing is None:
            execute_sql("INSERT INTO ports (name, city) VALUES (?, ?)", (port_name, city))


@app.before_request
def bootstrap():
    setup_mongo_indexes()
    initialize_database()
    # Start listener once per process to keep instances synchronized.
    start_pubsub_listener()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/health")
def health():
    return jsonify({"status": "ok", "time": datetime.now(timezone.utc).isoformat()})


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("login.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    if not username or not password:
        flash("Введите логин и пароль.", "error")
        return redirect(url_for("login"))

    block_key = f"login:block:{username}"
    if redis_client.get(block_key):
        flash("Пользователь временно заблокирован на 10 минут из-за 3 неудачных попыток.", "error")
        log_event(event_type="AUTH_EVENT", action="LOGIN_BLOCKED", username=username, details={"reason": "redis_blacklist"})
        return redirect(url_for("login"))

    user = execute_sql(
        "SELECT id, username, full_name, password_hash, role FROM users WHERE username = ?",
        (username,),
        fetch="one",
    )

    if not user or not check_password_hash(user["password_hash"], password):
        fail_key = f"login:fails:{username}"
        fails = redis_client.incr(fail_key)
        redis_client.expire(fail_key, 600)
        if fails >= 3:
            redis_client.setex(block_key, 600, "1")
        log_event(
            event_type="AUTH_EVENT",
            action="LOGIN_FAILED",
            username=username,
            details={"fails": fails, "blacklisted": fails >= 3},
        )
        flash("Неверный логин или пароль.", "error")
        return redirect(url_for("login"))

    redis_client.delete(f"login:fails:{username}")
    redis_client.delete(block_key)

    user_data = row_to_dict(user)
    token = create_jwt_token(user_data)
    log_event(event_type="AUTH_EVENT", action="LOGIN_SUCCESS", user_id=user_data["id"], username=user_data["username"])
    publish_data_change("session", "LOGIN", user_data["id"], user_data["username"])

    response = make_response(redirect(url_for("dashboard")))
    response.set_cookie("access_token", token, httponly=True, samesite="Lax")
    return response


@app.route("/logout")
@require_auth()
def logout():
    redis_client.delete(f"session:{g.current_user['jti']}")
    log_event(
        event_type="AUTH_EVENT",
        action="LOGOUT",
        user_id=g.current_user["id"],
        username=g.current_user["username"],
    )
    publish_data_change("session", "LOGOUT", g.current_user["id"], g.current_user["username"])
    response = make_response(redirect(url_for("index")))
    response.delete_cookie("access_token")
    return response


@app.route("/dashboard")
@require_auth()
def dashboard():
    return render_template("dashboard.html", user=g.current_user)


@app.route("/users", methods=["GET", "POST"])
@require_auth(admin_only=True)
def users():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        full_name = request.form.get("full_name", "").strip()
        role = request.form.get("role", "USER").strip().upper()
        password = request.form.get("password", "")
        if role not in {"ADMIN", "USER"}:
            flash("Роль должна быть ADMIN или USER.", "error")
            return redirect(url_for("users"))
        if not username or not full_name or not password:
            flash("Заполните все поля для создания пользователя.", "error")
            return redirect(url_for("users"))

        try:
            execute_sql(
                "INSERT INTO users (username, full_name, password_hash, role) VALUES (?, ?, ?, ?)",
                (username, full_name, generate_password_hash(password), role),
            )
            user_row = execute_sql("SELECT id FROM users WHERE username = ?", (username,), fetch="one")
            sync_user_profile(user_row["id"])
            invalidate_by_prefix(["cache:users_roles", "cache:analytics:"])
            publish_data_change("users", "INSERT", user_row["id"], g.current_user["username"])
            log_event(
                event_type="USER_ACTION",
                action="CREATE_USER",
                user_id=g.current_user["id"],
                username=g.current_user["username"],
                details={"new_username": username, "role": role},
            )
            flash("Пользователь создан.", "success")
        except sqlite3.IntegrityError:
            flash("Пользователь с таким логином уже существует.", "error")
        return redirect(url_for("users"))

    cache_key = "cache:users_roles"
    users_data = cache_get(cache_key)
    if users_data is None:
        rows = execute_sql(
            "SELECT id, username, full_name, role, created_at FROM users ORDER BY id",
            fetch="all",
        )
        users_data = rows_to_dicts(rows)
        cache_set(cache_key, users_data, 300)
    return render_template("users.html", users=users_data, user=g.current_user)


@app.route("/users/delete/<int:user_id>", methods=["POST"])
@require_auth(admin_only=True)
def delete_user(user_id):
    if user_id == g.current_user["id"]:
        flash("Нельзя удалить самого себя.", "error")
        return redirect(url_for("users"))
    execute_sql("DELETE FROM users WHERE id = ?", (user_id,))
    mongo_users.delete_one({"user_id": user_id})
    invalidate_by_prefix(["cache:users_roles", "cache:analytics:"])
    publish_data_change("users", "DELETE", user_id, g.current_user["username"])
    log_event(
        event_type="USER_ACTION",
        action="DELETE_USER",
        user_id=g.current_user["id"],
        username=g.current_user["username"],
        details={"deleted_user_id": user_id},
    )
    flash("Пользователь удален.", "success")
    return redirect(url_for("users"))


@app.route("/orders", methods=["GET", "POST"])
@require_auth()
def orders():
    user = g.current_user
    services, ports = build_catalog_cache()
    if request.method == "POST":
        service_ids = [int(x) for x in request.form.getlist("service_ids")]
        port_id_raw = request.form.get("port_id") or None
        port_id = int(port_id_raw) if port_id_raw else None
        assigned_employee = request.form.get("assigned_employee_id") or None
        assigned_employee_id = int(assigned_employee) if assigned_employee else None
        if not service_ids:
            flash("Выберите хотя бы одну услугу.", "error")
            return redirect(url_for("orders"))

        execute_sql(
            "INSERT INTO orders (client_id, assigned_employee_id, port_id, status, amount) VALUES (?, ?, ?, ?, ?)",
            (user["id"], assigned_employee_id, port_id, "CREATED", 0),
        )
        order_row = execute_sql("SELECT last_insert_rowid() AS id", fetch="one")
        order_id = order_row["id"]

        total = 0.0
        for sid in service_ids:
            service = execute_sql("SELECT price FROM services WHERE id = ?", (sid,), fetch="one")
            if not service:
                continue
            total += float(service["price"])
            execute_sql(
                "INSERT INTO order_items (order_id, service_id, quantity, unit_price) VALUES (?, ?, ?, ?)",
                (order_id, sid, 1, service["price"]),
            )
        execute_sql("UPDATE orders SET amount = ? WHERE id = ?", (total, order_id))

        invalidate_by_prefix(["cache:orders:list:", "cache:analytics:"])
        publish_data_change("orders", "INSERT", order_id, user["username"])
        log_event(
            event_type="USER_ACTION",
            action="CREATE_ORDER",
            user_id=user["id"],
            username=user["username"],
            details={"order_id": order_id, "services": service_ids, "amount": total},
        )
        flash("Заказ создан.", "success")
        return redirect(url_for("orders"))

    status_filter = request.args.get("status", "").strip()
    cache_key = f"cache:orders:list:{user['id']}:{user['role']}:{status_filter or 'all'}"
    orders_data = cache_get(cache_key)
    if orders_data is None:
        sql = """
            SELECT o.id, o.client_id, o.assigned_employee_id, o.port_id, o.status, o.amount, o.created_at,
                   u.username AS client_username, p.name AS port_name
            FROM orders o
            JOIN users u ON u.id = o.client_id
            LEFT JOIN ports p ON p.id = o.port_id
        """
        params = []
        conditions = []
        if user["role"] != "ADMIN":
            conditions.append("o.client_id = ?")
            params.append(user["id"])
        if status_filter:
            conditions.append("o.status = ?")
            params.append(status_filter)
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        sql += " ORDER BY o.created_at DESC"
        rows = execute_sql(sql, params, fetch="all")
        orders_data = rows_to_dicts(rows)
        cache_set(cache_key, orders_data, 120)
    return render_template("orders.html", orders=orders_data, services=services, ports=ports, user=user)


@app.route("/orders/update/<int:order_id>", methods=["POST"])
@require_auth()
def update_order(order_id):
    user = g.current_user
    status = request.form.get("status", "CREATED").upper()
    allowed_statuses = {"CREATED", "IN_PROGRESS", "DONE", "CANCELLED"}
    if status not in allowed_statuses:
        flash("Недопустимый статус.", "error")
        return redirect(url_for("orders"))

    order = execute_sql("SELECT id, client_id FROM orders WHERE id = ?", (order_id,), fetch="one")
    if not order:
        flash("Заказ не найден.", "error")
        return redirect(url_for("orders"))
    if user["role"] != "ADMIN" and order["client_id"] != user["id"]:
        return "Нет доступа к заказу", 403

    execute_sql("UPDATE orders SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (status, order_id))
    invalidate_by_prefix(["cache:orders:list:", "cache:analytics:"])
    publish_data_change("orders", "UPDATE", order_id, user["username"])
    log_event(
        event_type="USER_ACTION",
        action="UPDATE_ORDER",
        user_id=user["id"],
        username=user["username"],
        details={"order_id": order_id, "new_status": status},
    )
    flash("Заказ обновлен.", "success")
    return redirect(url_for("orders"))


@app.route("/orders/delete/<int:order_id>", methods=["POST"])
@require_auth()
def delete_order(order_id):
    user = g.current_user
    order = execute_sql("SELECT id, client_id FROM orders WHERE id = ?", (order_id,), fetch="one")
    if not order:
        flash("Заказ не найден.", "error")
        return redirect(url_for("orders"))
    if user["role"] != "ADMIN" and order["client_id"] != user["id"]:
        return "Нет доступа к заказу", 403

    execute_sql("DELETE FROM order_items WHERE order_id = ?", (order_id,))
    execute_sql("DELETE FROM orders WHERE id = ?", (order_id,))
    invalidate_by_prefix(["cache:orders:list:", "cache:analytics:"])
    publish_data_change("orders", "DELETE", order_id, user["username"])
    log_event(
        event_type="USER_ACTION",
        action="DELETE_ORDER",
        user_id=user["id"],
        username=user["username"],
        details={"order_id": order_id},
    )
    flash("Заказ удален.", "success")
    return redirect(url_for("orders"))


@app.route("/logs")
@require_auth(admin_only=True)
def logs():
    username = request.args.get("username", "").strip()
    event_type = request.args.get("event_type", "").strip()
    start = request.args.get("start", "").strip()
    end = request.args.get("end", "").strip()

    criteria = {}
    if username:
        criteria["username"] = username
    if event_type:
        criteria["event_type"] = event_type
    if start or end:
        range_query = {}
        if start:
            range_query["$gte"] = datetime.fromisoformat(start)
        if end:
            range_query["$lte"] = datetime.fromisoformat(end)
        criteria["created_at"] = range_query

    docs = list(mongo_logs.find(criteria).sort("created_at", -1).limit(200))
    return render_template("logs.html", logs=docs, user=g.current_user)


def get_activity_grouping(period):
    if period == "day":
        return {"$dateToString": {"format": "%Y-%m-%d", "date": "$created_at"}}
    if period == "week":
        return {
            "$concat": [
                {"$toString": {"$isoWeekYear": "$created_at"}},
                "-W",
                {"$toString": {"$isoWeek": "$created_at"}},
            ]
        }
    return {"$dateToString": {"format": "%Y-%m", "date": "$created_at"}}


def export_report(data, fmt, filename):
    if fmt == "json":
        body = json_dumps(data)
        return Response(body, mimetype="application/json", headers={"Content-Disposition": f"attachment; filename={filename}.json"})
    if fmt == "csv":
        if isinstance(data, dict):
            data = [data]
        if not data:
            data = [{"message": "no data"}]
        output = io.StringIO()
        writer = csv.DictWriter(output, fieldnames=list(data[0].keys()))
        writer.writeheader()
        for row in data:
            writer.writerow(row)
        return Response(output.getvalue(), mimetype="text/csv", headers={"Content-Disposition": f"attachment; filename={filename}.csv"})
    return None


@app.route("/reports")
@require_auth(admin_only=True)
def reports():
    period = request.args.get("period", "day")
    export_format = request.args.get("export")
    report_name = request.args.get("report", "activity")
    cache_key = f"cache:analytics:activity:{period}"
    activity = cache_get(cache_key)
    if activity is None:
        pipeline = [
            {"$match": {"event_type": "USER_ACTION"}},
            {"$group": {"_id": get_activity_grouping(period), "events": {"$sum": 1}}},
            {"$project": {"period": "$_id", "events": 1, "_id": 0}},
            {"$sort": {"period": 1}},
        ]
        activity = list(mongo_logs.aggregate(pipeline))
        cache_set(cache_key, activity, 300)

    top_key = "cache:analytics:top10"
    top10 = cache_get(top_key)
    if top10 is None:
        top10 = list(
            mongo_logs.aggregate(
                [
                    {"$match": {"event_type": "USER_ACTION", "user_id": {"$ne": None}}},
                    {"$group": {"_id": "$user_id", "events_count": {"$sum": 1}}},
                    {"$sort": {"events_count": -1}},
                    {"$limit": 10},
                    {"$lookup": {"from": "user_profiles", "localField": "_id", "foreignField": "user_id", "as": "profile"}},
                    {"$project": {"user_id": "$_id", "events_count": 1, "username": {"$arrayElemAt": ["$profile.username", 0]}, "_id": 0}},
                ]
            )
        )
        cache_set(top_key, top10, 300)

    crud_key = "cache:analytics:crud"
    crud_stats = cache_get(crud_key)
    if crud_stats is None:
        crud_stats = list(
            mongo_logs.aggregate(
                [
                    {"$match": {"event_type": "USER_ACTION"}},
                    {"$project": {"op": {"$substrBytes": ["$action", 0, 6]}}},
                    {"$group": {"_id": "$op", "count": {"$sum": 1}}},
                    {"$project": {"operation": "$_id", "count": 1, "_id": 0}},
                    {"$sort": {"count": -1}},
                ]
            )
        )
        cache_set(crud_key, crud_stats, 300)

    trends_key = "cache:analytics:trends"
    trends = cache_get(trends_key)
    if trends is None:
        trends = list(
            mongo_logs.aggregate(
                [
                    {"$match": {"event_type": "USER_ACTION"}},
                    {"$group": {"_id": {"$dateToString": {"format": "%Y-%m-%d %H:00", "date": "$created_at"}}, "events": {"$sum": 1}}},
                    {"$project": {"timeslot": "$_id", "events": 1, "_id": 0}},
                    {"$sort": {"timeslot": 1}},
                ]
            )
        )
        cache_set(trends_key, trends, 300)

    anomaly_key = "cache:analytics:anomalies"
    anomalies = cache_get(anomaly_key)
    if anomalies is None:
        grouped = list(
            mongo_logs.aggregate(
                [
                    {"$match": {"event_type": "USER_ACTION", "user_id": {"$ne": None}}},
                    {"$group": {"_id": "$user_id", "count": {"$sum": 1}}},
                    {"$sort": {"count": -1}},
                ]
            )
        )
        if grouped:
            avg = sum(x["count"] for x in grouped) / len(grouped)
            variance = sum((x["count"] - avg) ** 2 for x in grouped) / len(grouped)
            std = variance ** 0.5
            threshold = avg + 2 * std
            anomalies = [{"user_id": x["_id"], "count": x["count"], "threshold": round(threshold, 2)} for x in grouped if x["count"] > threshold]
        else:
            anomalies = []
        cache_set(anomaly_key, anomalies, 300)

    if export_format:
        dataset = {
            "activity": activity,
            "top10": top10,
            "crud": crud_stats,
            "trends": trends,
            "anomalies": anomalies,
        }
        export_data = dataset.get(report_name, activity)
        exported = export_report(export_data, export_format, f"analytics_{report_name}")
        if exported:
            return exported

    return render_template(
        "reports.html",
        user=g.current_user,
        activity=activity,
        top10=top10,
        crud_stats=crud_stats,
        trends=trends,
        anomalies=anomalies,
        period=period,
    )


@app.route("/pubsub/events")
@require_auth(admin_only=True)
def pubsub_events():
    events = redis_client.lrange("pubsub:events", 0, 49)
    parsed = [json.loads(e) for e in events]
    return render_template("pubsub_events.html", events=parsed, user=g.current_user)


@app.errorhandler(Exception)
def handle_exception(exc):
    if isinstance(exc, HTTPException):
        return exc
    log_event(
        event_type="APP_ERROR",
        action="UNHANDLED_EXCEPTION",
        level="ERROR",
        username=getattr(g, "current_user", {}).get("username") if hasattr(g, "current_user") else None,
        details={"error": str(exc), "path": request.path},
    )
    return f"Внутренняя ошибка: {exc}", 500


if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=int(os.getenv("PORT", "5000")))