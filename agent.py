"""Retired legacy signal generator.

The former implementation fabricated market prices, hard-coded indicator checks,
and invented trade candidates. It is intentionally disabled. Strategy generation
belongs to the validated Brain service; this Body must only deliver its signals.
"""


def main() -> None:
    print(
        "LEGACY AGENT DISABLED: no market data is fetched and no signals are generated. "
        "Connect only to validated Brain API output before enabling signal delivery."
    )


if __name__ == "__main__":
    main()
