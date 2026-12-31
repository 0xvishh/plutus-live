"""Trading-psychology bias-check -- downgrades or vetoes a signal before it
is finalized into a recommendation. Never itself issues buy/sell advice.

Checks the classic biases (Mark Douglas, Trading in the Zone): FOMO, revenge
trading, overconfidence, loss-aversion "hope and hold". Confirmation bias is
a narrative-matching judgment call, handled qualitatively by
agent/src/skills/trading-psychology/SKILL.md, not a numeric rule here.
"""

from __future__ import annotations

import inspect
import json
from typing import Any

from src.agent.tools import BaseTool

# ponytail: fixed thresholds (v1); promote to config if they need per-account
# tuning later.
_FOMO_RECENT_MOVE_PCT = 15.0
_REVENGE_SIZE_MULTIPLE = 1.5
_OVERCONFIDENCE_WIN_STREAK = 5
_LOSS_AVERSION_DRAWDOWN_PCT = -15.0


def check_bias(
    *,
    recent_move_pct: float | None = None,
    proposed_size_usd: float | None = None,
    typical_size_usd: float | None = None,
    last_trade_was_loss: bool = False,
    consecutive_wins: int = 0,
    is_existing_position: bool = False,
    unrealized_pct: float | None = None,
    thesis_still_valid: bool = True,
) -> dict[str, Any]:
    """Evaluate one candidate signal/trade context for classic behavioral biases."""
    flags: list[str] = []

    if recent_move_pct is not None and abs(recent_move_pct) >= _FOMO_RECENT_MOVE_PCT:
        flags.append(f"fomo: recent move {recent_move_pct:+.1f}% >= {_FOMO_RECENT_MOVE_PCT}% threshold")

    if (
        last_trade_was_loss
        and proposed_size_usd is not None
        and typical_size_usd
        and proposed_size_usd >= typical_size_usd * _REVENGE_SIZE_MULTIPLE
    ):
        flags.append(
            f"revenge_trading: sizing {proposed_size_usd:.0f} is "
            f">= {_REVENGE_SIZE_MULTIPLE}x typical {typical_size_usd:.0f} after a loss"
        )

    if consecutive_wins >= _OVERCONFIDENCE_WIN_STREAK:
        flags.append(f"overconfidence: {consecutive_wins} consecutive wins >= {_OVERCONFIDENCE_WIN_STREAK}")

    if (
        is_existing_position
        and not thesis_still_valid
        and unrealized_pct is not None
        and unrealized_pct <= _LOSS_AVERSION_DRAWDOWN_PCT
    ):
        flags.append(
            f"loss_aversion: holding a broken thesis at {unrealized_pct:.1f}% "
            f"unrealized (hope-and-hold pattern)"
        )

    if not flags:
        verdict = "clean"
    elif any(f.startswith("loss_aversion") or f.startswith("revenge_trading") for f in flags):
        verdict = "vetoed"
    else:
        verdict = "downgraded"

    return {"verdict": verdict, "flags": flags}


class BiasCheckTool(BaseTool):
    name = "trading_bias_check"
    description = (
        "Check a candidate signal/trade context against classic trading "
        "psychology biases (FOMO, revenge trading, overconfidence, "
        "loss-aversion hope-and-hold) before it is finalized into a "
        "recommendation. May downgrade or veto; never issues advice itself."
    )
    parameters = {
        "type": "object",
        "properties": {
            "recent_move_pct": {"type": "number"},
            "proposed_size_usd": {"type": "number"},
            "typical_size_usd": {"type": "number"},
            "last_trade_was_loss": {"type": "boolean"},
            "consecutive_wins": {"type": "integer"},
            "is_existing_position": {"type": "boolean"},
            "unrealized_pct": {"type": "number"},
            "thesis_still_valid": {"type": "boolean"},
        },
        "required": [],
    }
    is_readonly = True

    def execute(self, **kwargs: Any) -> str:
        # check_bias() is keyword-only and strict, so forwarding the loop's
        # framework arguments (run_dir, etc.) straight through raised
        # TypeError. Keep only the parameters it actually declares.
        accepted = set(inspect.signature(check_bias).parameters)
        payload = {k: v for k, v in kwargs.items() if k in accepted}
        return json.dumps({"ok": True, **check_bias(**payload)}, ensure_ascii=False)
