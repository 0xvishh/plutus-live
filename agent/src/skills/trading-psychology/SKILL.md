---
name: trading-psychology
category: strategy
description: "Trading-psychology discipline layer (Mark Douglas, Trading in the Zone): checks a candidate signal for FOMO, revenge trading, overconfidence after a win streak, loss-aversion 'hope and hold' on a broken thesis, and confirmation bias, BEFORE it is finalized into a recommendation. The trading_bias_check tool covers the first four numerically; confirmation bias is a qualitative self-check described here, since it can't be reduced to a threshold."
---

# Trading Psychology Discipline

Run this check on every candidate signal before it reaches the user, in
addition to (not instead of) calling the `trading_bias_check` tool for the
four numerically-checkable biases.

## The five biases

| Bias | Numeric check (tool) | What it looks like |
|------|----------------------|---------------------|
| FOMO | `recent_move_pct` | Chasing a ticker that already moved sharply; the setup looks good mainly because it's already worked. |
| Revenge trading | `last_trade_was_loss` + oversized `proposed_size_usd` | Sizing up specifically to "win back" a recent loss. |
| Overconfidence | `consecutive_wins` | Treating a win streak as skill rather than variance; loosening risk discipline after wins. |
| Loss-aversion / hope-and-hold | `is_existing_position` + `thesis_still_valid=false` | Holding a losing position past the point the original thesis broke, waiting for it to "come back." |
| Confirmation bias | *(qualitative -- see below)* | Only searching for evidence that supports a thesis already formed; ignoring Vish's strategy or portfolio context when it disagrees. |

## Confirmation-bias self-check (qualitative)

Before finalizing a pick, ask:

1. If Vish's strategy, sector-exposure gap, or portfolio context each
   pointed a different direction, did I present all three, or only the one
   that supported the setup I already liked?
2. Did I search for a reason this setup could fail as hard as I searched for
   why it works?
3. Would I describe this setup the same way if the ticker's recent
   performance were flat instead of impressive?

If any answer is "no," say so explicitly in the output rather than silently
smoothing over it -- e.g. "note: portfolio context shows this ticker is
already a concentrated position, which cuts against this pick."

## How this composes with quant-persona

`quant-persona` shapes the *language* (evidence, conviction, never
imperative). This skill shapes *what gets included* -- a bias-flagged setup
still gets described accurately, with the flag stated as a fact, not
suppressed to make the pitch cleaner.
