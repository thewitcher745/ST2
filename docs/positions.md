# Positions, targets, stops, and bounces

[Project README](../README.md) · [Documentation index](README.md) · [Strategy](strategy.md) · [Backtesting](backtesting.md)

The [Position](../src/logic/position/position.py) class turns a block into an entry, target plan, and stop schedule. [PositionManager](../src/logic/position/position_manager.py) simulates these plans and decides whether the block can generate another attempt.

## Entry and sizing

| Block direction | Position | Entry | Historical touch test |
| --- | --- | --- | --- |
| Bullish | Long | Block high | Candle low `<= entry` |
| Bearish | Short | Block low | Candle high `>= entry` |

Entry searches begin at block activation, or the previous attempt's qualifying target index for a bounce. They extend through the effective block-end candle when one exists, otherwise through available data. The simulator fills at the configured entry level, including when a candle gaps across it.

The simulator uses each position's margin and leverage:

```text
notional = margin_usdt * position.leverage
quantity = notional / entry
```

With `dynamic_capital=false`, the margin is `base_capital_usdt`. With `dynamic_capital=true` and `dynamic_leverage=false`, the margin is calculated from the configured leverage and the initial stop:

```text
target_loss = base_capital_usdt * stop_loss_percent_of_base_capital / 100
stop_fraction = abs(entry - initial_stop) / entry
margin_usdt = target_loss / (leverage * stop_fraction)
```

For example, a 10 USDT base, 30% target loss, 25X leverage, and a 1% stop give a 3 USDT modeled loss on 12 USDT of margin. Sizing stays fixed when the stop trails. Backtests use the adjusted margin directly and do not need an account size. The simulator assumes fills at the modeled prices and excludes fees and slippage. `leverage_type` is used in Telegram text and does not change the simulator's arithmetic.

When enabled, `dynamic_leverage=true` chooses leverage from `100 × abs(entry - initial_stop) / entry`. With an ATR stop, its distance comes from the configured ATR exit plan. The toggle also works with other stop methods. The selected leverage stays fixed for the life of the position, including when the stop trails.

Divide 30 by the stop distance in percentage points, round up to the next multiple of 5 (keeping exact multiples), and cap the result at 100X. For example, a 0.83% stop gives about 36.14X before rounding and 40X after rounding, for a modeled loss of 33.2% of margin at the stop. The cap can bring the modeled loss below 30% for tight stops.

A missing, zero, or invalid stop distance uses the configured `leverage`. With the toggle off, every position uses that setting. Backtest position data and new Telegram signals show the selected leverage.

## Target distances and small-block refinement

Let `H = block.high - block.low` and `M = (block.high + block.low) / 2`.

Default stop methods use `H`. Refined stop methods substitute a minimum distance base for blocks below `refined_block_height_percentage`:

```text
refinement_height = M * refined_block_height_percentage / 100
effective_height = refinement_height if 0 <= block.height_percentage < threshold
                   else H

target_spacing = abs(entry - initial_stop) * rr
Long target i  = entry + i * target_spacing
Short target i = entry - i * target_spacing
```

Targets are numbered from 1. With `rr=2`, T1 is twice as far from entry as the initial stop. Refinement changes the stop distance and therefore the target spacing; it does not resize the zone or bypass minimum/maximum block-height filters.

## Target count and exit shares

Set `target_count` to a positive integer. Both providers use that count. For example, with `target_count=3`, the stop schedule has three slots and each target exits one third of the position.

[TargetProvider](../src/logic/position/target_provider.py) returns a `TargetPlan` containing `prices` and equal `quantity_weights`. Before calculating the financial outcome of an exited position, the simulator requires a nonempty weight array, one weight per target, and positive weights.

These weights affect **backtest profit calculations**. Telegram messages list target prices but do not serialize target quantity percentages; configure downstream allocation separately if you want execution to match weighted simulations.

## All stop methods

Set `stoploss_setup_function` to a method in [StoplossProvider](../src/logic/position/stoploss_provider.py).

```text
Long initial stop  = entry - effective_height * stoploss_coeff
Short initial stop = entry + effective_height * stoploss_coeff
```

The stop array is a schedule indexed by the number of targets already reached: `stoplosses[0]` is active before T1, `stoplosses[1]` after T1, and so on. It is normally the same length as the target array.

| Method | Initial distance basis | Later behavior |
| --- | --- | --- |
| `atr` | 14-candle average range ending at the base | Keep the initial stop. |
| `default` | Actual block height | Keep the initial stop. |
| `trailing_breakeven_t1` | Actual block height | Move to entry after T1. |
| `trailing_breakeven_t2` | Actual block height | Move to entry after T2. |
| `small_blocks_refined_no_trailing` | Refined minimum height | Keep the initial stop. |
| `small_blocks_refined_trailing_breakeven_t1` | Refined minimum height | Move to entry after T1. |
| `small_blocks_refined_trailing_breakeven_t2` | Refined minimum height | Move to entry after T2. |

For four targets, the schedules are:

```text
Fixed:           [S0, S0, S0, S0]
Breakeven at T1: [S0, entry, entry, entry]
Breakeven at T2: [S0, S0, entry, entry]
```

These are discrete breakeven schedules; they do not continuously trail market price. A breakeven trigger has an effect only if quantity remains after that target.

## ATR exits

Select `atr` for `stoploss_setup_function` and choose any target count. Each block stores `base_candle_atr`, calculated once from its base candle and the 13 candles immediately before it:

```text
A = sum(high[i] - low[i] for i in base_index-13 .. base_index) / 14
stop_distance = A * stoploss_coeff
if atr_correction and stop_distance < block_height:
    stop_distance = block_height * atr_correction_factor
target_spacing = abs(entry - initial_stop) * rr

Long:  initial_stop = entry - stop_distance
Short: initial_stop = entry + stop_distance
```

This strategy's ATR uses arithmetic mean candle ranges without previous-close gaps or Wilder smoothing. The admission rule compares the full wick-to-wick base-candle height against that average: `height > A * block_atr_filter_coeff`. Setting that coefficient to `0` disables the ATR height filter. Percentage-height filters remain in effect.

Correction defaults to enabled (`atr_correction=true`). The correction factor defaults to `1.2` and must be finite and greater than `1` when enabled, placing a corrected stop beyond the block. Set `atr_correction=false` to always use the raw ATR stop distance, even inside the block. A distance equal to the block height is unchanged. The stop stays fixed for the whole position. At T1, reward divided by risk is `rr`. Small-block refinement does not apply. An ATR stop requires a usable base candle ATR.

Preformation checks using `level_stoploss` and activation checks use the same ATR stop. Later bounces reuse the original block's ATR. Set `bounce_target_threshold=1` for the single-target plan.

## Example

Consider a bullish block from `99` to `100`, so entry is `100`, height is `1`, and midpoint is `99.5`. With `rr` set to two thirds, `target_count=4`, `stoploss_coeff=1.5`, and breakeven at T1:

```text
Targets: 101, 102, 103, 104
Stops:   98.5 before T1, then 100
```

With 100 USDT of margin and a selected position leverage of `20`, notional is `2,000` and quantity is `20`.

| Outcome | Equal quarters |
| --- | --- |
| Initial stop before T1 | `-30` USDT / `-30%` of margin |
| T1, then breakeven stop | `+5` USDT / `+5%` |
| All four targets | `+50` USDT / `+50%` |

A stop at entry can still produce a profitable trade because some quantity has already exited at targets. With a fixed stop, hitting T1 can still leave the overall trade negative when the remaining quantity is stopped.

For a smaller block from `99.8` to `100`, actual height is `0.2` and midpoint is `99.9`. A refinement threshold of `1` means the refined height is `0.999`; refined stop methods use that distance base instead of `0.2`.

## Historical event processing

[PositionSimulator](../src/logic/backtest/position_simulator.py) performs these steps:

1. Find the first entry touch inside the allowed entry window.
2. Search favorable highs or lows for target touches in order; several targets may share a candle.
3. Build windows between entry and target events and check the appropriate stop for each stage.
4. Trim target events that occurred after a stop and record the exit.
5. Calculate profit only for exited positions.

When entry, targets, and stops overlap in one candle, candle color is used to approximate event ordering. Green means `close > open`; dojis follow the non-green branch. These checks approximate intrabar movement from OHLC data; they do not reconstruct actual ticks. [Backtesting assumptions](backtesting.md#simulation-assumptions-and-implementation-limits) describes the limits.

An effective block end restricts new entries, but target and stop searches for an entered position continue through the remaining dataset. A structural block cancellation does not force an exit.

## Bounces and repeat entries

`max_bounces` counts **all attempts, including the initial position**. Thus `1` allows only the initial attempt and `2` allows one additional attempt.

After simulating an attempt, the manager stops generating positions for that block if:

- `highest_target < bounce_target_threshold`;
- the entered position exited as `STOPLOSS_0`;
- the number of generated positions has reached `max_bounces`.

Otherwise, it creates the next position with the same entry, targets, and stop setup. The next entry search starts at the candle index of the configured threshold target. This is the target event, rather than the prior position's exit, so attempts can overlap. An attempt does not need to have fully exited before another is generated. The search also includes the threshold candle itself.

Use `max_bounces >= 1` and `1 <= bounce_target_threshold <= number_of_targets`. These constraints are not comprehensively validated at startup. The initial position is created even if `max_bounces` is zero.

## Recorded outcomes and profit

| Field | Meaning |
| --- | --- |
| `entered`, `exited` | Whether an entry and then a terminal exit were found. |
| `highest_target` | Number of targets credited before the recorded stop or final target. |
| `exit_type` | `FULL_TARGET`, `STOPLOSS_0`, `STOPLOSS_1`, etc.; otherwise `None`. |
| `entry_time`, `exit_time` | Candle opening timestamps for the events. |
| `target_times`, `target_indices` | Credited target event locations. |
| `stop_time`, `stop_price` | Stop event details, when stopped. |
| `net_profit` | Simulated profit in USDT, recorded only for an exited position. |
| `percent_profit` | `100 * net_profit / margin_usdt`. |
| `margin_usdt` | Margin used to size the position. |

The financial calculation assigns each target its normalized quantity. Credited targets exit at their target prices; remaining quantity exits at `stop_price`. Long profit is exit proceeds minus entry notional; short profit reverses that subtraction.

No fees, funding, slippage, liquidation, or compounding are modeled. Open positions remain at zero recorded profit rather than being marked to market. The `full_target` field is serialized but currently never updated from its initial `False`; use `exit_type == "FULL_TARGET"` to identify complete target exits.

Continue with [backtesting](backtesting.md) for aggregate metrics, or [forward testing](forward-testing.md) for signal eligibility and posting.
