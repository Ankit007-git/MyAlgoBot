import agent


def test_indicator_checklist_fails_closed_until_real_engine_exists():
    checks, passed, probability = agent.checklist(25000)
    assert not any(checks.values())
    assert passed == 0
    assert probability == 0


def test_no_fabricated_trade_recommendations():
    trades = agent.build_trades(25000, 0, 0)
    assert len(trades) == 3
    assert all(item["side"] == "NO TRADE" for item in trades)
    assert all(item["rank"] == 0 for item in trades)


def test_quote_failure_does_not_return_fake_market_price(monkeypatch):
    assert agent.get_price(None) is None


def test_agent_has_no_broker_order_execution_code():
    from pathlib import Path
    source = Path(agent.__file__).read_text(encoding="utf-8").lower()
    assert "place_order" not in source
    assert "/order/place" not in source
