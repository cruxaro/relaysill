import hmac
import json
import secrets
import sqlite3
import threading
import time
from dataclasses import asdict

from flask import Flask, abort, g, jsonify, redirect, render_template, request, url_for
from werkzeug.exceptions import HTTPException, SecurityError

from . import accounts, cases
from .accounts import COOKIE, SESSION_SECONDS
from .db import utcnow
from .model import MAX_POSITION, RESTRICTED, dump, timestamp
from .risk import SnapshotLimit, assess, snapshot

LOGIN_COOKIE = "relaysill_login"
PAGE_SIZE = 25
CATEGORIES = ("Supplier disruption", "Order risk", "Inventory variance", "Data quality")


def app_for(db, *, secure=False, hosts=("127.0.0.1",)):
    app = Flask(__name__)
    app.config.update(
        TRUSTED_HOSTS=list(hosts),
        MAX_CONTENT_LENGTH=8_192,
        MAX_FORM_MEMORY_SIZE=8_192,
        MAX_FORM_PARTS=12,
    )
    attempts = []
    attempt_lock = threading.Lock()

    def caps():
        return cases.CAPS[g.user["role"]]

    def number(value, minimum=0, maximum=MAX_POSITION):
        if not value or len(value) > 19 or not value.isascii() or not value.isdecimal():
            abort(400, "Enter a valid integer.")
        parsed = int(value)
        if not minimum <= parsed <= maximum:
            abort(400, "Number outside the supported range.")
        return parsed

    def find_snapshot(conn, params):
        when = params.get("at")
        known = params.get("known")
        return snapshot(
            conn, timestamp(when) if when else utcnow(), number(known) if known else None
        )

    def read_observations(conn, ids):
        if not ids:
            return []
        return conn.execute(
            """SELECT o.receipt,o.kind,o.entity,o.source,o.effective
               FROM json_each(?) requested JOIN observations o ON o.receipt=requested.value
               WHERE o.kind NOT IN ('finance','support') ORDER BY requested.key""",
            (dump(ids),),
        ).fetchall()

    def require(capability):
        if capability not in caps():
            abort(403, "Your role does not have access to this operation.")

    def actor_at(conn):
        actor = accounts.principal(conn, request.cookies.get(COOKIE, ""))
        if actor is None or not hmac.compare_digest(actor["csrf"], g.user["csrf"]):
            abort(403, "Your session changed. Sign in again.")
        return actor

    def login_token_match():
        value = request.form.get("csrf", "")
        cookie = request.cookies.get(LOGIN_COOKIE, "")
        return (
            len(cookie) == len(value) == 43
            and value.isascii()
            and cookie.isascii()
            and hmac.compare_digest(cookie, value)
        )

    @app.before_request
    def security():
        if request.endpoint in (None, "static", "sign_in"):
            return
        with db.connect() as conn:
            g.user = accounts.principal(conn, request.cookies.get(COOKIE, ""))
        if not g.user:
            if request.path.startswith("/api/"):
                abort(401, "Sign in to access this endpoint.")
            return redirect(url_for("sign_in"), code=303)
        if request.method == "POST":
            supplied = request.form.get("csrf", "")
            if not supplied.isascii() or not hmac.compare_digest(g.user["csrf"], supplied):
                abort(403, "This form has expired. Reload the page and try again.")

    @app.after_request
    def response_headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; style-src 'self'; img-src 'self'; "
            "form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
        )
        return response

    @app.errorhandler(SecurityError)
    def host_error(_exc):
        return app.response_class("Invalid request host.\n", status=400, mimetype="text/plain")

    @app.errorhandler(HTTPException)
    def http_error(exc):
        if request.path.startswith("/api/"):
            return jsonify(error=exc.name, detail=exc.description), exc.code
        return render_template("error.html", title=exc.name, message=exc.description), exc.code

    @app.errorhandler(ValueError)
    def value_error(exc):
        if isinstance(exc, cases.Denied):
            status = 403
        elif isinstance(exc, cases.Conflict):
            status = 409
        elif isinstance(exc, SnapshotLimit):
            status = 503
        else:
            status = 400
        if request.path.startswith("/api/"):
            return jsonify(error=str(exc)), status
        return render_template(
            "error.html", title="Unable to complete the request", message=str(exc)
        ), status

    @app.errorhandler(sqlite3.OperationalError)
    def database_error(exc):
        app.logger.error("Database operation failed (%s)", exc.sqlite_errorname)
        if request.path.startswith("/api/"):
            return jsonify(error="Data temporarily unavailable"), 503
        return render_template(
            "error.html",
            title="Data temporarily unavailable",
            message="Reload to retry the operation.",
        ), 503

    @app.route("/signin", methods=["GET", "POST"])
    def sign_in():
        if request.method == "GET":
            nonce = secrets.token_urlsafe(32)
            response = app.make_response(render_template("signin.html", csrf=nonce))
            response.set_cookie(
                LOGIN_COOKIE, nonce, httponly=True, samesite="Strict", secure=secure, max_age=600
            )
            return response
        if not login_token_match():
            abort(403, "Reload the sign-in form before retrying.")
        now = time.monotonic()
        with attempt_lock:
            attempts[:] = [stamp for stamp in attempts if now - stamp < 60]
            if len(attempts) >= 30:
                abort(429, "Too many sign-in attempts. Try again in a minute.")
            attempts.append(now)
        token = accounts.login(db, request.form.get("name", ""), request.form.get("password", ""))
        if token is None:
            return render_template(
                "signin.html", csrf=request.form["csrf"], error="Sign-in details were not accepted."
            ), 401
        with db.connect(write=True) as conn:
            previous = request.cookies.get(COOKIE, "")
            if len(previous) == 43 and previous.isascii():
                conn.execute(
                    "DELETE FROM sessions WHERE digest=?", (accounts.token_hash(previous),)
                )
        response = redirect(url_for("queue"), code=303)
        response.set_cookie(
            COOKIE, token, max_age=SESSION_SECONDS, httponly=True, secure=secure, samesite="Strict"
        )
        response.delete_cookie(LOGIN_COOKIE, samesite="Strict", secure=secure)
        return response

    @app.post("/signout")
    def sign_out():
        with db.connect(write=True) as conn:
            conn.execute(
                "DELETE FROM sessions WHERE digest=?",
                (accounts.token_hash(request.cookies[COOKIE]),),
            )
        response = redirect(url_for("sign_in"), code=303)
        response.delete_cookie(COOKIE, samesite="Strict", secure=secure)
        return response

    @app.get("/api/alerts")
    @app.get("/")
    def queue():
        category = request.args.get("category", "")
        term = request.args.get("q", "").strip().casefold()
        page = number(request.args.get("page", "1"), 1, 20_000)
        if len(term) > 100 or category not in ("", *CATEGORIES):
            abort(400, "Filter parameters are out of range.")
        with db.connect() as conn:
            view = find_snapshot(conn, request.args)
            alerts = assess(view)
            degraded = bool(
                conn.execute(
                    "SELECT EXISTS(SELECT 1 FROM sources WHERE failure IS NOT NULL)"
                ).fetchone()[0]
            )
            current_keys = {
                row["alert_key"]: row["id"]
                for row in conn.execute("SELECT id,alert_key FROM cases WHERE status != 'resolved'")
            }
        filtered = [
            item
            for item in alerts
            if (not category or category == item.category)
            and (not term or term in (item.key + " " + item.title).casefold())
        ]
        start = (page - 1) * PAGE_SIZE
        selected = filtered[start : start + PAGE_SIZE]
        if request.path.startswith("/api/"):
            return jsonify(
                effective=view.effective,
                known=view.known,
                total=len(filtered),
                page=page,
                alerts=[asdict(item) for item in selected],
            )
        counts = {key: sum(item.category == key for item in alerts) for key in CATEGORIES}
        return render_template(
            "queue.html",
            title="Exception queue",
            view=view,
            alerts=selected,
            counts=counts,
            categories=CATEGORIES,
            category=category,
            keys=current_keys,
            page=page,
            query=term,
            total=len(filtered),
            total_all=len(alerts),
            next_page=start + PAGE_SIZE < len(filtered),
            filters=request.args,
            degraded=degraded,
        )

    @app.get("/alerts/<path:key>")
    def alert(key):
        with db.connect() as conn:
            view = find_snapshot(conn, request.args)
            item = next((a for a in assess(view) if a.key == key), None)
            if not item:
                abort(404, "This alert is unavailable in the selected snapshot.")
            records = read_observations(conn, item.evidence)
            current = conn.execute(
                "SELECT id FROM cases WHERE alert_key=? AND status != 'resolved'", (key,)
            ).fetchone()
        return render_template(
            "alert.html",
            title=item.title,
            alert=item,
            view=view,
            records=records,
            current=current,
            can_create="create" in caps(),
        )

    @app.get("/api/evidence/<int:receipt>")
    @app.get("/evidence/<int:receipt>")
    def evidence(receipt):
        if receipt > MAX_POSITION:
            abort(404)
        with db.connect() as conn:
            row = conn.execute("SELECT * FROM observations WHERE receipt=?", (receipt,)).fetchone()
        if row is None or (row["kind"] in RESTRICTED and "restricted" not in caps()):
            abort(404, "This evidence is unavailable.")
        item = dict(row) | {
            "data": json.loads(row["data"]),
            "original": json.loads(row["original"]),
        }
        if request.path.startswith("/api/"):
            return jsonify(item)
        return render_template("evidence.html", title=item["entity"], item=item)

    @app.get("/context")
    def context():
        require("restricted")
        order = request.args.get("order", "").strip()
        if len(order) > 80:
            abort(400, "Order ID is too long.")
        with db.connect() as conn:
            when = request.args.get("at")
            known = request.args.get("known")
            view = snapshot(
                conn,
                timestamp(when) if when else utcnow(),
                number(known) if known else None,
                restricted=True,
            )
        items = sorted(
            (
                item
                for kind in RESTRICTED
                for item in view.entities.get(kind, {}).values()
                if item.data["order"] == order
            ),
            key=lambda item: (item.effective, item.receipt),
            reverse=True,
        )
        page = number(request.args.get("page", "1"), 1, 20_000)
        start = (page - 1) * PAGE_SIZE
        return render_template(
            "context.html",
            title="Restricted context",
            items=items[start : start + PAGE_SIZE],
            order=order,
            view=view,
            page=page,
            next_page=start + PAGE_SIZE < len(items),
        )

    @app.get("/cases")
    def case_queue():
        page = number(request.args.get("page", "1"), 1, 20_000)
        status = request.args.get("status", "")
        if status not in ("", "open", "pending", "approved", "resolved"):
            abort(400, "Case state is invalid.")
        with db.connect() as conn:
            rows = conn.execute(
                """SELECT id,title,owner,status,updated_at FROM cases
                                    WHERE (?='' OR status=?) ORDER BY id DESC LIMIT ? OFFSET ?""",
                (status, status, PAGE_SIZE + 1, (page - 1) * PAGE_SIZE),
            ).fetchall()
        return render_template(
            "cases.html",
            title="Investigation cases",
            rows=rows[:PAGE_SIZE],
            status=status,
            page=page,
            next_page=len(rows) > PAGE_SIZE,
        )

    @app.post("/cases")
    def open_case():
        require("create")
        with db.connect() as conn:
            view = find_snapshot(conn, request.form)
            item = next((a for a in assess(view) if a.key == request.form.get("key")), None)
        if not item:
            abort(404, "This alert is unavailable in the selected snapshot.")
        with db.connect(write=True) as conn:
            case_id = cases.create(
                conn, item.pin(view), actor_at(conn), request.form.get("note", "")
            )
        return redirect(url_for("case_detail", case_id=case_id), code=303)

    @app.get("/cases/<int:case_id>")
    def case_detail(case_id):
        if case_id > MAX_POSITION:
            abort(404)
        with db.connect() as conn:
            row = conn.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone()
            if row is None:
                abort(404, "This case is unavailable.")
            decisions = conn.execute(
                "SELECT * FROM decisions WHERE case_id=? ORDER BY version DESC", (case_id,)
            ).fetchall()
            pin = json.loads(row["pinned"])
            records = read_observations(conn, pin["evidence"])
        actions = []
        owner = row["owner"] == g.user["name"] or g.user["role"] == "admin"
        if row["status"] == "open" and owner and "edit" in caps():
            actions = [("note", "Add note"), ("submit", "Request approval")]
        elif (
            row["status"] == "pending"
            and row["proposed_by"] != g.user["name"]
            and "approve" in caps()
        ):
            actions = [("approve", "Approve"), ("return", "Return for revision")]
        elif row["status"] == "approved" and owner and "edit" in caps():
            actions = [("resolve", "Resolve case")]
        return render_template(
            "case.html",
            title=row["title"],
            case=row,
            decisions=decisions,
            pin=pin,
            records=records,
            actions=actions,
        )

    @app.post("/cases/<int:case_id>")
    def decide(case_id):
        if case_id > MAX_POSITION:
            abort(404)
        version = number(request.form.get("version"), 1)
        note = request.form.get("note", "")
        action = request.form.get("action", "")
        with db.connect(write=True) as conn:
            if not cases.transition(conn, case_id, version, actor_at(conn), action, note):
                abort(404, "This case is unavailable.")
        return redirect(url_for("case_detail", case_id=case_id), code=303)

    @app.get("/sources")
    def sources():
        require("sources")
        with db.connect() as conn:
            rows = conn.execute("""SELECT s.name,s.cursor,s.checked_at,s.success_at,s.failure,
                s.batches,s.duplicates,(SELECT COUNT(*) FROM observations o WHERE o.source=s.name) AS accepted,
                (SELECT COUNT(*) FROM quarantine q WHERE q.source=s.name) AS quarantined
                FROM sources s ORDER BY s.name""").fetchall()
            issues = conn.execute("""SELECT source,position,reason,digest,recorded FROM quarantine
                                     ORDER BY recorded DESC,source,position DESC LIMIT 50""").fetchall()
        return render_template("sources.html", title="Source health", rows=rows, issues=issues)

    return app
