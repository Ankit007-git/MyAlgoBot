import tempfile
import unittest
from pathlib import Path

from poller import TelegramSignalBot, is_authorized, parse_allowed_user_ids, signal_reference_from_reply


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self):
        self.posts = []
        self.gets = []

    def post(self, url, **kwargs):
        self.posts.append((url, kwargs))
        return FakeResponse({"ok": True})

    def get(self, url, **kwargs):
        self.gets.append((url, kwargs))
        return FakeResponse({"ok": True, "result": []})


def make_update(update_id=10, user_id=123, chat_id=456, text="YES", reply_to_message=None):
    message = {
        "chat": {"id": chat_id},
        "from": {"id": user_id},
        "text": text,
    }
    if reply_to_message is not None:
        message["reply_to_message"] = reply_to_message
    return {"update_id": update_id, "message": message}


class TelegramSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.state_file = Path(self.temp_dir.name) / "telegram.offset"
        self.session = FakeSession()
        self.bot = TelegramSignalBot(
            "dummy-token", "456", {123}, session=self.session,
            state_file=self.state_file,
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_allowlist_parses_numeric_ids(self):
        self.assertEqual(parse_allowed_user_ids("123, 456"), {123, 456})

    def test_invalid_allowlist_fails_closed(self):
        with self.assertRaises(ValueError):
            parse_allowed_user_ids("123,not-a-number")

    def test_signal_reference_requires_exact_reply_with_id_and_version(self):
        self.assertEqual(signal_reference_from_reply({"reply_to_message": {"text": "Signal ID: ABC-1\nVersion: 2"}}), ("ABC-1", 2))
        self.assertIsNone(signal_reference_from_reply({"text": "YES"}))
        self.assertIsNone(signal_reference_from_reply({"reply_to_message": {"text": "Signal ID: ABC-1"}}))

    def test_authorized_user_and_chat(self):
        self.assertTrue(is_authorized(make_update(), "456", {123}))
        self.assertFalse(is_authorized(make_update(user_id=999), "456", {123}))
        self.assertFalse(is_authorized(make_update(chat_id=999), "456", {123}))

    def test_yes_without_reply_to_signal_does_not_prepare_order(self):
        reply = self.bot.handle_update(make_update(text="YES"))
        self.assertIn("Reply YES directly", reply)
        self.assertIn("No order was prepared", reply)
        self.assertEqual(len(self.session.posts), 1)
        self.assertNotIn("/order/place", self.session.posts[0][0])

    def test_yes_reply_to_exact_signal_calls_brain_and_returns_uplink_handoff(self):
        class BrainSession:
            def __init__(self):
                self.posts = []

            def post(self, url, **kwargs):
                self.posts.append((url, kwargs))
                return FakeResponse({
                    "status": "PREPARED_FOR_MANUAL_REVIEW",
                    "handoff_url": "/execution/handoff/opaque-ticket",
                    "broker_order_submitted": False,
                })

        brain = BrainSession()
        bot = TelegramSignalBot(
            "dummy-token", "456", {123}, session=self.session,
            state_file=self.state_file, brain_api_url="https://titan.example.com",
            titan_control_token="internal-secret", brain_session=brain,
        )
        original = {"text": "PROJECT TITAN signal\nSignal ID: REL-001\nVersion: 3"}
        reply = bot.handle_update(make_update(reply_to_message=original))
        self.assertIn("YES approved for signal REL-001 v3", reply)
        self.assertIn("https://titan.example.com/execution/handoff/opaque-ticket", reply)
        self.assertIn("manually click Place Order", reply)
        self.assertEqual(len(brain.posts), 1)
        self.assertEqual(brain.posts[0][0], "https://titan.example.com/execution/approve")
        self.assertEqual(brain.posts[0][1]["headers"]["X-Titan-Control-Token"], "internal-secret")
        self.assertEqual(brain.posts[0][1]["json"], {
            "approval_text": "YES", "signal_id": "REL-001", "signal_version": 3,
        })
        self.assertNotIn("/order/place", brain.posts[0][0])

    def test_no_acknowledges_without_execution(self):
        reply = self.bot.handle_update(make_update(text="NO"))
        self.assertIn("NO received", reply)
        self.assertEqual(len(self.session.posts), 1)

    def test_unauthorized_update_is_ignored(self):
        self.assertIsNone(self.bot.handle_update(make_update(user_id=999)))
        self.assertEqual(self.session.posts, [])

    def test_duplicate_update_is_ignored(self):
        update = make_update(update_id=10)
        self.bot.handle_update(update)
        self.bot.handle_update(update)
        self.assertEqual(len(self.session.posts), 1)

    def test_unknown_command_is_ignored_but_offset_advances(self):
        self.assertIsNone(self.bot.handle_update(make_update(text="HELLO")))
        self.assertEqual(self.bot.offset, 11)
        self.assertEqual(self.session.posts, [])

    def test_missing_auth_configuration_rejected(self):
        with self.assertRaises(ValueError):
            TelegramSignalBot("token", "456", set(), session=self.session)


    def test_duplicate_update_is_ignored_after_restart(self):
        self.bot.handle_update(make_update(update_id=20))
        restarted = TelegramSignalBot(
            "dummy-token", "456", {123}, session=self.session,
            state_file=self.state_file,
        )
        self.assertIsNone(restarted.handle_update(make_update(update_id=20)))
        self.assertEqual(len(self.session.posts), 1)



    def test_failed_acknowledgement_does_not_advance_offset_and_can_retry(self):
        class FlakySession(FakeSession):
            def __init__(self):
                super().__init__()
                self.fail_once = True

            def post(self, url, **kwargs):
                if self.fail_once:
                    self.fail_once = False
                    raise RuntimeError("temporary send failure")
                return super().post(url, **kwargs)

        session = FlakySession()
        bot = TelegramSignalBot(
            "dummy-token", "456", {123}, session=session,
            state_file=self.state_file,
        )
        update = make_update(update_id=30)
        with self.assertRaisesRegex(RuntimeError, "temporary send failure"):
            bot.handle_update(update)
        self.assertIsNone(bot.offset)
        self.assertFalse(self.state_file.exists())

        reply = bot.handle_update(update)
        self.assertIn("Reply YES directly", reply)
        self.assertEqual(bot.offset, 31)
        self.assertEqual(self.state_file.read_text(), "31")

    def test_telegram_send_api_rejection_fails_closed(self):
        class RejectedSession(FakeSession):
            def post(self, url, **kwargs):
                return FakeResponse({"ok": False, "description": "chat not found"})

        bot = TelegramSignalBot(
            "dummy-token", "456", {123}, session=RejectedSession(),
            state_file=self.state_file,
        )
        with self.assertRaisesRegex(RuntimeError, "chat not found"):
            bot.send("test")

    def test_telegram_get_updates_api_rejection_fails_closed(self):
        class RejectedSession(FakeSession):
            def get(self, url, **kwargs):
                return FakeResponse({"ok": False, "description": "polling conflict"})

        bot = TelegramSignalBot(
            "dummy-token", "456", {123}, session=RejectedSession(),
            state_file=self.state_file,
        )
        with self.assertRaisesRegex(RuntimeError, "polling conflict"):
            bot.get_updates()

    def test_malformed_telegram_updates_payload_fails_closed(self):
        class MalformedSession(FakeSession):
            def get(self, url, **kwargs):
                return FakeResponse({"ok": True, "result": {}})

        bot = TelegramSignalBot(
            "dummy-token", "456", {123}, session=MalformedSession(),
            state_file=self.state_file,
        )
        with self.assertRaisesRegex(RuntimeError, "malformed result"):
            bot.get_updates()


if __name__ == "__main__":
    unittest.main()



class BrainSignalPublisherTests(unittest.TestCase):
    def test_only_live_gated_brain_signals_are_sent_and_acknowledged(self):
        telegram = FakeSession()
        original_post = telegram.post

        def telegram_post(url, **kwargs):
            telegram.posts.append((url, kwargs))
            return FakeResponse({"ok": True, "result": {"message_id": 778}})

        telegram.post = telegram_post

        signal = {
            "signal_id": "REL-001",
            "signal_version": 3,
            "strategy_id": "SWING_BREAKOUT",
            "strategy_version": "1.0.0",
            "symbol": "RELIANCE",
            "timeframe": "15m",
            "transaction_type": "BUY",
            "product": "D",
            "entry": 1500.0,
            "stop_loss": 1490.0,
            "target": 1520.0,
            "trigger_price": 1500.0,
            "current_price": 1501.0,
            "quantity": 10,
            "net_reward_risk": 2.0,
            "risk_amount_estimate": 100.0,
            "estimated_round_trip_cost": 5.0,
            "expires_at": "2026-12-04T10:00:00+00:00",
            "data_timestamp": "2026-12-04T09:59:00+00:00",
            "decision_status": "LIVE_SIGNAL",
            "live_signal_published": True,
            "status": "ELIGIBLE",
            "automatic_execution": False,
            "broker_order_submitted": False,
        }

        class BrainSession:
            def __init__(self):
                self.gets = []
                self.posts = []

            def get(self, url, **kwargs):
                self.gets.append((url, kwargs))
                return FakeResponse({
                    "mode": "VALIDATED_SIGNAL_ONLY",
                    "live_execution_enabled": False,
                    "signals": [signal],
                })

            def post(self, url, **kwargs):
                self.posts.append((url, kwargs))
                return FakeResponse({"acknowledged": True, "created": True})

        brain = BrainSession()
        with tempfile.TemporaryDirectory() as directory:
            bot = TelegramSignalBot(
                "dummy-token", "456", {123}, session=telegram,
                state_file=Path(directory) / "offset",
                brain_api_url="https://brain.example.com",
                titan_control_token="control-secret",
                brain_session=brain,
            )
            self.assertEqual(bot.publish_available_signals(), 1)

        self.assertEqual(len(telegram.posts), 1)
        message = telegram.posts[0][1]["json"]["text"]
        self.assertIn("LIVE SIGNAL (MANUAL EXECUTION ONLY)", message)
        self.assertIn("Product: DELIVERY (D)", message)
        self.assertIn("Signal ID: REL-001", message)
        self.assertIn("Live trigger: 1500.00", message)
        self.assertIn("Version: 3", message)
        self.assertIn("manually click Place Order", message)
        self.assertEqual(len(brain.gets), 1)
        self.assertEqual(len(brain.posts), 1)
        self.assertTrue(brain.posts[0][0].endswith("/signals/REL-001/3/published"))
        self.assertEqual(brain.posts[0][1]["json"]["telegram_message_id"], "778")
        self.assertNotIn("/order/place", brain.posts[0][0])

    def test_publisher_rejects_high_score_or_unvalidated_signal(self):
        signal = {
            "signal_id": "REL-002", "signal_version": 1,
            "decision_status": "WATCHLIST", "live_signal_published": False,
            "status": "WATCH", "automatic_execution": False,
        }

        class BrainSession:
            def get(self, url, **kwargs):
                return FakeResponse({
                    "mode": "VALIDATED_SIGNAL_ONLY",
                    "live_execution_enabled": False,
                    "signals": [signal],
                })

        with tempfile.TemporaryDirectory() as directory:
            bot = TelegramSignalBot(
                "dummy-token", "456", {123}, session=FakeSession(),
                state_file=Path(directory) / "offset",
                brain_api_url="https://brain.example.com",
                titan_control_token="control-secret",
                brain_session=BrainSession(),
            )
            with self.assertRaisesRegex(RuntimeError, "incomplete|validated"):
                bot.publish_available_signals()



class BrainPublisherFailureIsolationTests(unittest.TestCase):
    def test_brain_feed_failure_does_not_block_telegram_update_processing(self):
        class BrokenBrainSession:
            def get(self, url, **kwargs):
                raise RuntimeError("Brain unavailable")

        with tempfile.TemporaryDirectory() as directory:
            bot = TelegramSignalBot(
                "dummy-token", "456", {123}, session=FakeSession(),
                state_file=Path(directory) / "offset",
                brain_api_url="https://brain.example.com",
                titan_control_token="control-secret",
                brain_session=BrokenBrainSession(),
            )
            update = make_update(text="NO")
            handled = []
            bot.get_updates = lambda: [update]
            bot.handle_update = lambda item: handled.append(item)
            self.assertEqual(bot.run_once(), 1)
            self.assertEqual(handled, [update])
