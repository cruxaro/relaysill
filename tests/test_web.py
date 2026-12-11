import secrets

from conftest import BASE, csrf

from relaysill.accounts import add_user, disable_user
from relaysill.db import Database
from relaysill.web import app_for


def sign_in(client, name, password):
    response = client.post(
        "/signin", data={"csrf": csrf(client, "/signin"), "name": name, "password": password}
    )
    assert response.status_code == 303
    assert response.location == "/"
    assert "HttpOnly" in response.headers["Set-Cookie"]
    assert "SameSite=Strict" in response.headers["Set-Cookie"]
    return csrf(client, "/")


def test_read_contract_no_login_and_bad_host(populated):
    app = app_for(populated)
    client = app.test_client()
    response = client.get("/api/alerts", base_url="http://127.0.0.1")
    assert response.status_code == 401
    assert response.json["error"] == "Unauthorized"
    assert response.headers["Cache-Control"] == "no-store"
    assert client.get("/", base_url="http://different.invalid").status_code == 400


def test_browser_contract_roles_approval_history_and_restart(populated):
    db = populated
    password = secrets.token_urlsafe(20)
    roles = [("sam", "analyst"), ("review", "approver"), ("guest", "viewer")]
    for name, role in roles:
        add_user(db, name, role, password)
    app = app_for(db, hosts=("localhost",))
    analyst, approver, viewer = (app.test_client() for _ in range(3))
    analyst_form = sign_in(analyst, "sam", password)
    approve_form = sign_in(approver, "review", password)
    viewer_form = sign_in(viewer, "guest", password)

    query = {"at": BASE}
    listing = analyst.get("/api/alerts", query_string=query)
    assert listing.status_code == 200
    assert listing.json["total"] == 7
    assert len(listing.json["alerts"]) == 7
    assert analyst.get("/api/alerts", query_string={"known": "9999"}).status_code == 400
    assert analyst.get("/api/alerts", query_string={"at": "invalid"}).status_code == 400
    alert = next(item for item in listing.json["alerts"] if item["key"] == "order:SO-4817")
    assert analyst.get("/api/evidence/" + str(alert["evidence"][0])).json["entity"] == "SO-4817"
    with db.connect() as conn:
        rx = conn.execute("SELECT receipt FROM observations WHERE kind='finance'").fetchone()[0]
    assert analyst.get(f"/api/evidence/{rx}").status_code == 404
    assert approver.get(f"/api/evidence/{rx}").status_code == 200
    assert analyst.get("/context?order=SO-4817").status_code == 403
    assert b"INV-58313" in approver.get("/context?order=SO-4817").data
    assert analyst.get("/sources").status_code == 403

    create = {
        "key": alert["key"],
        "at": BASE,
        "known": str(listing.json["known"]),
        "note": "<img src=x onerror=alert(1)>",
    }
    assert analyst.post("/cases", data=create).status_code == 403
    assert viewer.post("/cases", data=create | {"csrf": viewer_form}).status_code == 403
    new = analyst.post("/cases", data=create | {"csrf": analyst_form})
    assert new.status_code == 303
    case = new.location
    assert analyst.post("/cases", data=create | {"csrf": analyst_form}).status_code == 409
    assert b"&lt;img" in analyst.get(case).data

    def decision(client, token, action, version):
        return client.post(
            case,
            data={
                "csrf": token,
                "action": action,
                "version": str(version),
                "note": "Test decision.",
            },
        )

    assert decision(analyst, analyst_form, "resolve", 1).status_code == 409
    assert decision(analyst, analyst_form, "submit", 1).status_code == 303
    assert analyst.get(case).data.count(b"Awaiting review") == 1
    assert decision(analyst, analyst_form, "approve", 2).status_code == 403
    assert decision(approver, approve_form, "approve", 1).status_code == 409
    assert decision(approver, approve_form, "return", 2).status_code == 303
    assert decision(analyst, analyst_form, "submit", 3).status_code == 303
    assert decision(approver, approve_form, "approve", 4).status_code == 303
    assert decision(analyst, analyst_form, "resolve", 5).status_code == 303

    reopened = Database(db.path)
    with reopened.connect() as conn:
        row = conn.execute("SELECT status,version FROM cases").fetchone()
        assert tuple(row) == ("resolved", 6)
        assert conn.execute("SELECT count(*) FROM decisions").fetchone()[0] == 6
    disable_user(reopened, "review")
    assert approver.get(f"/api/evidence/{rx}").status_code == 401


def test_approver_cannot_review_own_proposal(populated):
    db = populated
    password = secrets.token_urlsafe(20)
    add_user(db, "maker", "approver", password)
    client = app_for(db, hosts=("localhost",)).test_client()
    token = sign_in(client, "maker", password)
    case = client.post(
        "/cases",
        data={
            "csrf": token,
            "key": "supplier:hazel",
            "at": BASE,
            "note": "Investigate these receipts.",
        },
    ).location
    submitted = client.post(
        case,
        data={"csrf": token, "version": "1", "action": "submit", "note": "Review this proposal."},
    )
    assert submitted.status_code == 303
    for action in ("approve", "return"):
        attempt = client.post(
            case,
            data={
                "csrf": token,
                "version": "2",
                "action": action,
                "note": "This should be rejected.",
            },
        )
        assert attempt.status_code == 403
