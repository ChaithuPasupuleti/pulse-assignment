# Pulse

A small paid audio-call app. A caller spends wallet credits to talk to a listener, billed per minute. Media is mocked (no real audio). The server is the source of truth for balance and billing.

**Track:** React Native with Expo
**Backend:** Python, FastAPI, SQLite

## Folder structure

- `backend/` - FastAPI server (`main.py`) and tests (`test_billing.py`)
- `pulse-client/` - Expo React Native app

## Test accounts

| Role | Phone | Notes |
|------|-------|-------|
| Caller | +910000000001 | Starts with balance 0 |
| Listener (CHAITHU) | +910000000002 | Seeded listener, id 2, auto-accepts calls |

OTP login is mocked: no SMS is sent. The code is returned in the `dev_code` field and printed in the backend log. The app fills it in automatically.

## How to run

### 1. Backend

```
cd backend
python -m venv venv
venv\Scripts\activate
pip install fastapi uvicorn pytest httpx
uvicorn main:app --host 0.0.0.0 --port 8000
```

API docs are at http://localhost:8000/docs

### 2. Make the backend reachable from a phone

A phone cannot reach `localhost`. Use a tunnel:

```
cloudflared tunnel --url http://localhost:8000
```

Copy the `https://....trycloudflare.com` link it prints, then put it in `pulse-client/src/screens/api.ts`:

```ts
export const BASE_URL = 'https://your-link.trycloudflare.com';
```

### 3. Client

```
cd pulse-client
npm install
npx expo start --tunnel
```

Scan the QR code with Expo Go on a phone.

## How to top up

1. Log in as the caller (+910000000001) and tap **Verify OTP**.
2. Tap **Top up Rs 50**. Each tap credits Rs 50 through `POST /wallet/topup`.

## How to run the tests

```
cd backend
venv\Scripts\activate
pytest -v
```

The tests use a temporary database and a fake clock, so they do not touch `pulse.db`. They cover:

1. A double heartbeat in the same minute charges once.
2. A 61-second call bills Rs 2.
3. A call auto-ends at zero balance with no extra debit.
4. A double tap on start-call creates only one call.

## Billing rules

- Rs 1 per started minute.
- The first minute is debited when the call starts.
- Minute N is billed once, when the call enters minute N.
- The client sends a heartbeat every 15 seconds.
- If the caller cannot pay for a new minute, the call ends with no extra debit.
- Billing runs in one `BEGIN IMMEDIATE` database transaction, so simultaneous requests cannot double charge.

## API

| Method | Path | Body |
|--------|------|------|
| POST | /auth/otp/request | `{"phone"}` |
| POST | /auth/otp/verify | `{"phone", "code"}` |
| GET | /wallet | |
| POST | /wallet/topup | `{"amount"}` |
| GET | /wallet/transactions | |
| POST | /wallet/spend | `{"amount"}` |
| POST | /calls | `{"listener_id"}` |
| POST | /calls/{id}/heartbeat | |
| POST | /calls/{id}/end | |