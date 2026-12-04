# TITAN Telegram YES approval flow

The Telegram Body is a narrow approval bridge. It has no Upstox token and no broker order API.

## Signal message format

Every actionable TITAN message must include these exact lines:

```text
PROJECT TITAN — ELIGIBLE signal
Symbol: RELIANCE
Timeframe: 15m
Signal ID: REL-20261204-001
Version: 1
Entry: ...
Stop loss reference: ...
Target reference: ...
```

The user must use Telegram's Reply action on that message and send exactly `YES`. A standalone YES, a YES replying to a different message, an unknown signal ID, or a missing version cannot prepare an order.

## YES processing

1. The Body verifies the Telegram chat ID and numeric sender allow-list.
2. It extracts Signal ID and Version only from the replied-to TITAN message.
3. It calls Brain `POST /execution/approve` using `X-Titan-Control-Token`.
4. Brain looks up the immutable registered signal, fetches the latest tick for that exact instrument, and revalidates expiry, freshness, price drift, mandatory gates, lot size, estimated costs, net RR and risk budget.
5. Brain returns a short-lived one-use handoff. The Body sends that link to Telegram.
6. The user opens the TITAN preview, clicks Continue, then Open Upstox Review, checks the entry order and manually clicks Place Order.

## Required runtime configuration

- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`
- `TELEGRAM_ALLOWED_USER_IDS`
- `TITAN_BRAIN_API_URL` — HTTPS base URL of the deployed Brain API
- `TITAN_CONTROL_TOKEN` — same random secret configured in Brain

The UpLink token and registered HTTPS redirect URL remain in Brain only as `UPSTOX_UPLINK_TOKEN` and `UPSTOX_UPLINK_REDIRECT_URL`. Never add these to the Body.

## Safety boundaries

- YES means prepare a review handoff, not place an order.
- NO rejects the signal.
- The UpLink payload pre-fills the entry order only.
- TITAN's SL/TP are preview references, not active broker-side protective orders.
- Margin and leverage are never guessed.
- No broker order submission, modification, cancellation or exit is implemented in the Body.
- The strategy publisher must register an ELIGIBLE signal version in Brain before sending its Telegram signal message.


## Live signal delivery
- The Body polls the authenticated Brain `GET /signals` feed and sends only records marked `LIVE_SIGNAL`, `ELIGIBLE`, and `automatic_execution=false`.
- After Telegram confirms a message ID, Body acknowledges that exact signal ID/version through Brain's `/signals/{id}/{version}/published` endpoint. Brain persists the delivery acknowledgement so it is not repeatedly returned.
- Telegram delivery is not trade approval. YES must be a direct reply to the exact signal message; Brain revalidates the latest quote and every live gate before preparing a manual Upstox review.
- TITAN never places, modifies or cancels broker orders. SL/target remain reference levels unless separately protected by the broker.
- Delivery is at-least-once: if Telegram accepts a message but the subsequent Brain acknowledgement fails, the same signal may be delivered again on retry. The signal ID/version makes duplicates identifiable.
