import sqlite3, random, secrets, time, math
from fastapi import FastAPI, HTTPException, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel

app = FastAPI(title="Pulse")
DB = "pulse.db"
bearer = HTTPBearer()

RATE_PER_MIN = 1  # Rs 1 per started minute


def db():
    conn = sqlite3.connect(DB, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = db()
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        phone TEXT UNIQUE, name TEXT, role TEXT, balance INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS otps (
        phone TEXT PRIMARY KEY, code TEXT, expires_at REAL);
    CREATE TABLE IF NOT EXISTS tokens (
        token TEXT PRIMARY KEY, user_id INTEGER);
    CREATE TABLE IF NOT EXISTS calls (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        caller_id INTEGER, listener_id INTEGER,
        started_at REAL, ended_at REAL,
        status TEXT, minutes_billed INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS transactions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER, amount INTEGER, kind TEXT, created_at REAL);
    """)
    # Seed data: caller starts at balance 0, listener is CHAITHU
    conn.execute("INSERT OR IGNORE INTO users (phone, name, role, balance) VALUES ('+910000000001', 'Caller', 'caller', 0)")
    conn.execute("INSERT OR IGNORE INTO users (phone, name, role, balance) VALUES ('+910000000002', 'CHAITHU', 'listener', 0)")
    # Rename the listener if the database was created earlier with another name
    conn.execute("UPDATE users SET name = 'CHAITHU' WHERE phone = '+910000000002'")
    conn.commit()
    conn.close()


init_db()


class OtpRequest(BaseModel):
    phone: str


class OtpVerify(BaseModel):
    phone: str
    code: str


class TopUp(BaseModel):
    amount: int


class Spend(BaseModel):
    amount: int


class StartCall(BaseModel):
    listener_id: int


def current_user(creds: HTTPAuthorizationCredentials = Depends(bearer)):
    conn = db()
    row = conn.execute(
        "SELECT u.* FROM users u JOIN tokens t ON t.user_id = u.id WHERE t.token = ?",
        (creds.credentials,),
    ).fetchone()
    conn.close()
    if not row:
        raise HTTPException(401, "Invalid token")
    return dict(row)


# ---------------------------------------------------------------- auth

@app.post("/auth/otp/request")
def otp_request(body: OtpRequest):
    conn = db()
    user = conn.execute("SELECT id FROM users WHERE phone = ?", (body.phone,)).fetchone()
    if not user:
        conn.close()
        raise HTTPException(404, "Phone not registered")
    code = str(random.randint(100000, 999999))
    conn.execute(
        "INSERT OR REPLACE INTO otps (phone, code, expires_at) VALUES (?, ?, ?)",
        (body.phone, code, time.time() + 300),  # valid for 5 minutes
    )
    conn.commit()
    conn.close()
    print(f"OTP for {body.phone}: {code}")  # mock SMS: logged, not sent
    return {"message": "OTP sent (mock)", "dev_code": code}


@app.post("/auth/otp/verify")
def otp_verify(body: OtpVerify):
    conn = db()
    otp = conn.execute("SELECT * FROM otps WHERE phone = ?", (body.phone,)).fetchone()
    if not otp or otp["code"] != body.code or otp["expires_at"] < time.time():
        conn.close()
        raise HTTPException(400, "Invalid or expired OTP")
    user = conn.execute("SELECT id FROM users WHERE phone = ?", (body.phone,)).fetchone()
    token = secrets.token_hex(16)
    conn.execute("INSERT INTO tokens (token, user_id) VALUES (?, ?)", (token, user["id"]))
    conn.execute("DELETE FROM otps WHERE phone = ?", (body.phone,))
    conn.commit()
    conn.close()
    return {"token": token}


# -------------------------------------------------------------- wallet

@app.get("/wallet")
def get_wallet(user=Depends(current_user)):
    conn = db()
    balance = conn.execute("SELECT balance FROM users WHERE id = ?", (user["id"],)).fetchone()["balance"]
    conn.close()
    return {"balance": balance}


@app.post("/wallet/topup")
def topup(body: TopUp, user=Depends(current_user)):
    if body.amount <= 0:
        raise HTTPException(400, "Amount must be positive")
    conn = db()
    conn.execute("UPDATE users SET balance = balance + ? WHERE id = ?", (body.amount, user["id"]))
    conn.execute(
        "INSERT INTO transactions (user_id, amount, kind, created_at) VALUES (?, ?, 'topup', ?)",
        (user["id"], body.amount, time.time()),
    )
    conn.commit()
    balance = conn.execute("SELECT balance FROM users WHERE id = ?", (user["id"],)).fetchone()["balance"]
    conn.close()
    return {"balance": balance}


@app.get("/wallet/transactions")
def transactions(user=Depends(current_user)):
    conn = db()
    rows = conn.execute(
        "SELECT id, amount, kind, created_at FROM transactions WHERE user_id = ? ORDER BY id DESC LIMIT 50",
        (user["id"],),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


@app.post("/wallet/spend")
def spend(body: Spend, user=Depends(current_user)):
    if body.amount <= 0:
        raise HTTPException(400, "Amount must be positive")
    conn = db()
    cur = conn.execute(
        "UPDATE users SET balance = balance - ? WHERE id = ? AND balance >= ?",
        (body.amount, user["id"], body.amount),
    )
    if cur.rowcount == 0:
        conn.close()
        raise HTTPException(400, "Insufficient balance")
    conn.execute(
        "INSERT INTO transactions (user_id, amount, kind, created_at) VALUES (?, ?, 'spend', ?)",
        (user["id"], -body.amount, time.time()),
    )
    conn.commit()
    balance = conn.execute("SELECT balance FROM users WHERE id = ?", (user["id"],)).fetchone()["balance"]
    conn.close()
    return {"balance": balance}


# ---------------------------------------------------------------- calls
#
# Billing rules (the server is the source of truth):
#   * Rs 1 per STARTED minute. The first minute is debited when the call starts.
#   * Minute N is billed once, when the call's elapsed time enters minute N.
#     Billing is computed from elapsed time and minutes already billed, so a
#     second heartbeat inside the same minute charges nothing.
#   * If a new minute is due and the caller cannot pay for it, the call
#     auto-ends with no extra debit.
#   * The whole settle step runs inside one BEGIN IMMEDIATE transaction, so two
#     requests at the same time cannot double charge.

def settle(conn, call_id, now, force_end=False):
    """Bill any started minutes that are due. Returns the call state as a dict.
    Must be called right after db() opens the connection (no open transaction)."""
    conn.execute("BEGIN IMMEDIATE")
    call = conn.execute("SELECT * FROM calls WHERE id = ?", (call_id,)).fetchone()
    status = call["status"]
    billed = call["minutes_billed"]
    reason = None

    if status == "active":
        due = max(1, int((now - call["started_at"]) // 60) + 1)  # minutes started so far
        to_bill = due - billed
        if to_bill > 0:
            balance = conn.execute(
                "SELECT balance FROM users WHERE id = ?", (call["caller_id"],)
            ).fetchone()["balance"]
            affordable = min(to_bill, balance // RATE_PER_MIN)
            charge = affordable * RATE_PER_MIN
            if charge > 0:
                conn.execute("UPDATE users SET balance = balance - ? WHERE id = ?", (charge, call["caller_id"]))
                conn.execute("UPDATE users SET balance = balance + ? WHERE id = ?", (charge, call["listener_id"]))
                conn.execute(
                    "INSERT INTO transactions (user_id, amount, kind, created_at) VALUES (?, ?, 'call', ?)",
                    (call["caller_id"], -charge, now),
                )
                conn.execute(
                    "INSERT INTO transactions (user_id, amount, kind, created_at) VALUES (?, ?, 'earning', ?)",
                    (call["listener_id"], charge, now),
                )
                billed += affordable
                conn.execute("UPDATE calls SET minutes_billed = ? WHERE id = ?", (billed, call_id))
            if affordable < to_bill:
                status, reason = "ended", "balance_zero"
        if force_end and status == "active":
            status, reason = "ended", "user"
        if status == "ended":
            conn.execute(
                "UPDATE calls SET status = 'ended', ended_at = ? WHERE id = ?", (now, call_id)
            )

    conn.commit()

    balance = conn.execute(
        "SELECT balance FROM users WHERE id = ?", (call["caller_id"],)
    ).fetchone()["balance"]
    elapsed = int((call["ended_at"] if call["ended_at"] else now) - call["started_at"])
    if status == "ended" and reason is None:
        reason = "ended"
    # Seconds the caller can still talk: paid minutes plus minutes the balance can buy.
    seconds_remaining = 0
    if status == "active":
        seconds_remaining = max(0, (billed + balance // RATE_PER_MIN) * 60 - elapsed)
    return {
        "call_id": call_id,
        "status": status,
        "ended_reason": reason,
        "elapsed_seconds": max(0, elapsed),
        "minutes_billed": billed,
        "balance": balance,
        "seconds_remaining": seconds_remaining,
    }


def get_own_call(conn, call_id, user):
    call = conn.execute(
        "SELECT * FROM calls WHERE id = ? AND caller_id = ?", (call_id, user["id"])
    ).fetchone()
    if not call:
        conn.close()
        raise HTTPException(404, "Call not found")
    return call


@app.post("/calls")
def start_call(body: StartCall, user=Depends(current_user)):
    if user["role"] != "caller":
        raise HTTPException(403, "Only callers can start calls")
    conn = db()
    listener = conn.execute(
        "SELECT id FROM users WHERE id = ? AND role = 'listener'", (body.listener_id,)
    ).fetchone()
    if not listener:
        conn.close()
        raise HTTPException(404, "Listener not found")

    now = time.time()
    conn.execute("BEGIN IMMEDIATE")
    # Double-tap safe: if this caller already has an active call, return it.
    existing = conn.execute(
        "SELECT id FROM calls WHERE caller_id = ? AND status = 'active'", (user["id"],)
    ).fetchone()
    if existing:
        conn.commit()
        state = settle(conn, existing["id"], now)
        conn.close()
        state["rate_per_minute"] = RATE_PER_MIN
        return state

    balance = conn.execute("SELECT balance FROM users WHERE id = ?", (user["id"],)).fetchone()["balance"]
    if balance < RATE_PER_MIN:
        conn.rollback()
        conn.close()
        raise HTTPException(400, "Insufficient balance for a call")
    cur = conn.execute(
        "INSERT INTO calls (caller_id, listener_id, started_at, status) VALUES (?, ?, ?, 'active')",
        (user["id"], body.listener_id, now),
    )
    call_id = cur.lastrowid
    conn.commit()
    state = settle(conn, call_id, now)  # debits the first minute
    conn.close()
    state["rate_per_minute"] = RATE_PER_MIN
    return state


@app.post("/calls/{call_id}/heartbeat")
def heartbeat(call_id: int, user=Depends(current_user)):
    conn = db()
    get_own_call(conn, call_id, user)
    state = settle(conn, call_id, time.time())
    conn.close()
    return state


@app.post("/calls/{call_id}/end")
def end_call(call_id: int, user=Depends(current_user)):
    conn = db()
    get_own_call(conn, call_id, user)
    state = settle(conn, call_id, time.time(), force_end=True)
    conn.close()
    return state