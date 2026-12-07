# Notes

## Key design decisions

1. **The server decides all charges.** The client only displays what the server returns. Billing is computed from the call's start time and the number of minutes already billed, so the client cannot influence it.
2. **Rs 1 per started minute, first minute debited at start.** A 61-second call bills Rs 2. Minute N is charged once, when the call enters minute N.
3. **Heartbeats are idempotent.** Because charges come from elapsed time minus minutes already billed, a second heartbeat in the same minute charges nothing.
4. **One database transaction per billing step.** The `settle` function runs inside `BEGIN IMMEDIATE`, so two simultaneous requests cannot double charge.
5. **Auto-end at zero balance.** If a new minute is due and the caller cannot pay for it, the call ends with no extra debit.
6. **Start-call is safe against a double tap.** The server returns the caller's existing active call instead of creating a second one, and the app also disables the button while a start request is running.
7. **The call timer ticks locally but re-syncs with the server.** The app counts seconds on screen for a smooth display, then replaces the numbers with the server's values every 15 seconds.
8. **SQLite and FastAPI** were chosen because they keep the system small and easy to run.

## Known limitations

- Billing only happens when a request reaches the server. If a client disappears and stops sending heartbeats, the call stays open until the next request. A production system would add a server-side job that ends calls with no heartbeat for a while.
- OTP is mocked and the code is returned in the response (`dev_code`) for testing. Tokens never expire.
- Only one listener is seeded, and there is no listener-side app.

## One thing the AI got wrong

I used an AI assistant while building this. It suggested localtunnel to let my phone reach my local backend. It kept failing with "Bad Gateway" and broken replies, so the app showed JSON parse errors. I found the cause by checking that the backend worked on localhost, then replaced localtunnel with Cloudflare's tunnel (cloudflared), which was stable. I also added retry handling in the app's API helper.