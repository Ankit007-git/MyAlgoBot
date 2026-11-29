# MyAlgoBot Body — signal-only hardening (isolated branch)

## Scope
- Body consumes Brain's validated signal contract and delivers signal messages only.
- No broker order placement, order modification, or order cancellation.
- No interpreting chat replies such as YES as trade authorization or order commands.
- Validate timestamps, levels, schema, expiry and duplicate ID before delivery.

## Current isolated implementation
- Dataclass signal contract with strict directional level validation.
- Temporal freshness/expiry guard (fail-closed).
- In-memory deduplication prototype (not yet persistent across restarts).
- Unit tests.

## Next steps
1. CI tests and static review.
2. Telegram delivery adapter with chat allow-list and environment configuration.
3. Persistent dedupe and audit log.
4. API ingestion adapter after Brain contract is stable.
5. Paper/signal-only integration test. Never enable broker execution.
