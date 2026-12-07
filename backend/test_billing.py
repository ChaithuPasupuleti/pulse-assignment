import pytest
from fastapi.testclient import TestClient
import main


class Clock:
    """A fake clock so tests can jump forward in time."""
    def __init__(self, t):
        self.t = t

    def time(self):
        return self.t


@pytest.fixture
def env(tmp_path, monkeypatch):
    # Use a fresh temporary database for every test
    monkeypatch.setattr(main, "DB", str(tmp_path / "test.db"))
    main.init_db()
    clock = Clock(1000.0)
    monkeypatch.setattr(main, "time", clock)
    client = TestClient(main.app)
    phone = "+910000000001"  # seeded caller
    code = client.post("/auth/otp/request", json={"phone": phone}).json()["dev_code"]
    token = client.post("/auth/otp/verify", json={"phone": phone, "code": code}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    return client, clock, headers


def topup(client, headers, amount):
    return client.post("/wallet/topup", json={"amount": amount}, headers=headers).json()["balance"]


def start(client, headers):
    return client.post("/calls", json={"listener_id": 2}, headers=headers).json()


def heartbeat(client, headers, call_id):
    return client.post(f"/calls/{call_id}/heartbeat", headers=headers).json()


def test_double_heartbeat_same_minute_charges_once(env):
    client, clock, headers = env
    topup(client, headers, 10)
    call = start(client, headers)  # first minute is debited at start
    assert call["balance"] == 9

    clock.t += 10
    first = heartbeat(client, headers, call["call_id"])
    clock.t += 2
    second = heartbeat(client, headers, call["call_id"])

    assert first["minutes_billed"] == 1
    assert second["minutes_billed"] == 1
    assert second["balance"] == 9  # only Rs 1 charged in total


def test_61_second_call_bills_two_rupees(env):
    client, clock, headers = env
    topup(client, headers, 10)
    call = start(client, headers)

    clock.t += 61
    ended = client.post(f"/calls/{call['call_id']}/end", headers=headers).json()

    assert ended["minutes_billed"] == 2
    assert ended["balance"] == 8


def test_call_auto_ends_at_zero_balance_with_no_extra_debit(env):
    client, clock, headers = env
    topup(client, headers, 2)
    call = start(client, headers)  # balance 2 -> 1
    assert call["balance"] == 1

    clock.t += 61  # minute 2 starts, last rupee is spent
    second_minute = heartbeat(client, headers, call["call_id"])
    assert second_minute["balance"] == 0
    assert second_minute["status"] == "active"

    clock.t += 60  # minute 3 starts, caller cannot pay
    ended = heartbeat(client, headers, call["call_id"])
    assert ended["status"] == "ended"
    assert ended["ended_reason"] == "balance_zero"
    assert ended["balance"] == 0  # no extra debit

    clock.t += 30  # more heartbeats after the end change nothing
    again = heartbeat(client, headers, call["call_id"])
    assert again["status"] == "ended"
    assert again["balance"] == 0


def test_double_tap_start_makes_one_call(env):
    client, clock, headers = env
    topup(client, headers, 10)
    first = start(client, headers)
    second = start(client, headers)

    assert first["call_id"] == second["call_id"]
    assert second["balance"] == 9  # charged once, not twice