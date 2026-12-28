"""Unit tests for Quiet Theta Condor leg selection and risk rules."""
import re
import unittest

import bot
from bind import bind_nonce


def chain(underlying="SPY", expiry="2027-01-15", lo=600, hi=900, step=5):
    items = []
    strike = lo
    while strike <= hi:
        for kind, letter in (("put", "P"), ("call", "C")):
            items.append({
                "symbol": f"{underlying}270115{letter}{int(strike * 1000):08d}",
                "underlying": underlying, "expiration": expiry,
                "option_type": kind, "strike": str(strike), "tradable": False,
                "status": "active", "close_only": False,
            })
        strike += step
    return items


class SelectCondorTest(unittest.TestCase):
    def test_legs_bracket_spot_wings_first(self):
        condor = bot.select_condor(chain(), spot=740.0)
        self.assertIsNotNone(condor)
        strikes = {l["role"]: l["strike"] for l in condor["legs"]}
        self.assertLess(strikes["long_put"], strikes["short_put"])
        self.assertLess(strikes["short_put"], 740 * 0.95)
        self.assertGreater(strikes["short_call"], 740 * 1.05)
        self.assertLess(strikes["short_call"], strikes["long_call"])
        # Wings are ordered before shorts so the bot is never naked short.
        self.assertEqual([l["open_side"] for l in condor["legs"]],
                         ["buy", "buy", "sell", "sell"])

    def test_max_loss_is_wing_width(self):
        condor = bot.select_condor(chain(), spot=740.0)
        strikes = {l["role"]: l["strike"] for l in condor["legs"]}
        width = max(strikes["short_put"] - strikes["long_put"],
                    strikes["long_call"] - strikes["short_call"])
        self.assertEqual(condor["max_loss_per_contract"], width * 100)
        self.assertLessEqual(width, 740 * 0.02)

    def test_preferred_expiry_and_min_expiry(self):
        items = chain(expiry="2027-01-08") + chain(expiry="2027-01-15")
        self.assertEqual(bot.pick_expiry(items), "2027-01-15")
        early = chain(expiry="2027-01-04")
        self.assertIsNone(bot.pick_expiry(early))

    def test_thin_chain_returns_none(self):
        self.assertIsNone(bot.select_condor(chain(lo=730, hi=750), spot=740.0))

    def test_close_only_ignored_but_offhours_tradable_flag_ok(self):
        # Off-hours every US option reports tradable=False; selection must
        # still work, but close-only contracts must be excluded.
        self.assertIsNotNone(bot.select_condor(chain(), spot=740.0))
        items = chain()
        for item in items:
            item["close_only"] = True
        self.assertIsNone(bot.select_condor(items, spot=740.0))


class BindNonceTest(unittest.TestCase):
    def test_nonce_shape_and_determinism(self):
        nonce = bind_nonce("predicted-options-all-week-01", "acct-1", "agt_x")
        self.assertRegex(nonce, r"^mf1:[a-z2-7]{40}$")
        self.assertEqual(nonce, bind_nonce("predicted-options-all-week-01", "acct-1", "agt_x"))
        self.assertNotEqual(nonce, bind_nonce("other-slug", "acct-1", "agt_x"))


class RiskConstantsTest(unittest.TestCase):
    def test_conservative_caps(self):
        self.assertLessEqual(bot.MAX_LOSS_FRACTION, 0.03)
        self.assertGreaterEqual(bot.SHORT_DISTANCE, 0.05)
        total_contracts = sum(n for _, n in bot.PLAN)
        self.assertGreaterEqual(total_contracts * 4, 10)  # min_fills gate


if __name__ == "__main__":
    unittest.main()
