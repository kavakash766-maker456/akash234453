"""
MEXC Futures Auto Trading Bot
==============================
Production-level bot with AI (Groq) integration, RSI, EMA trend detection,
risk management, Telegram notifications, and full logging.
"""

import ccxt
import json
import time
import logging
import requests
import numpy as np
from datetime import datetime, timedelta
from collections import deque
from groq import Groq
from pathlib import Path
import signal
import sys

# ─────────────────────────────────────────────
#  CONFIGURATION LOADER
# ─────────────────────────────────────────────

def load_config(path: str = "config.json") -> dict:
    with open(path, "r") as f:
        return json.load(f)

CONFIG = load_config()

SYMBOL          = CONFIG["trading"]["symbol"]          # e.g. "BTC/USDT:USDT"
LEVERAGE        = CONFIG["trading"]["leverage"]         # 10
TRADE_SIZE      = CONFIG["trading"]["trade_size_usdt"]  # 0.1
TAKE_PROFIT_PCT = CONFIG["trading"]["take_profit_pct"]  # 8.0
STOP_LOSS_PCT   = CONFIG["trading"]["stop_loss_pct"]    # 4.0
MAX_DAILY_LOSS  = CONFIG["trading"]["max_daily_loss_pct"]  # -5.0

PRICE_CHANGE_THRESHOLD  = CONFIG["strategy"]["price_change_threshold"]   # 0.3
VOLUME_CHANGE_THRESHOLD = CONFIG["strategy"]["volume_change_threshold"]  # 1.1 (10% increase)
RSI_OVERBOUGHT          = CONFIG["strategy"]["rsi_overbought"]           # 70
RSI_OVERSOLD            = CONFIG["strategy"]["rsi_oversold"]             # 30
COOLDOWN_SECONDS        = CONFIG["strategy"]["cooldown_seconds"]         # 60
PAUSE_ON_LOSSES         = CONFIG["strategy"]["pause_on_consecutive_losses"]  # 3
PAUSE_DURATION          = CONFIG["strategy"]["pause_duration_seconds"]   # 600

# ─────────────────────────────────────────────
#  LOGGING SETUP
# ─────────────────────────────────────────────

Path("logs").mkdir(exist_ok=True)

def setup_logger(name: str, file: str, level=logging.INFO) -> logging.Logger:
    fmt = logging.Formatter("%(asctime)s | %(levelname)-8s | %(message)s",
                            datefmt="%Y-%m-%d %H:%M:%S")
    fh = logging.FileHandler(f"logs/{file}", encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    logger = logging.getLogger(name)
    logger.setLevel(level)
    logger.addHandler(fh)
    logger.addHandler(sh)
    return logger

trade_log = setup_logger("trades", "trades.log")
error_log = setup_logger("errors", "errors.log", logging.ERROR)

# ─────────────────────────────────────────────
#  EXCHANGE SETUP
# ─────────────────────────────────────────────

def init_exchange() -> ccxt.mexc:
    exchange = ccxt.mexc({
        "apiKey":  CONFIG["mexc"]["api_key"],
        "secret":  CONFIG["mexc"]["secret_key"],
        "options": {"defaultType": "swap"},  # futures/swap
    })
    exchange.load_markets()
    trade_log.info(f"✅ MEXC Exchange connected | Symbol: {SYMBOL}")
    return exchange

# ─────────────────────────────────────────────
#  GROQ AI CLIENT
# ─────────────────────────────────────────────

groq_client = Groq(api_key=CONFIG["groq"]["api_key"])

def ask_ai(prompt: str) -> str:
    """Send market summary to Groq AI and get BUY/SELL/WAIT signal."""
    try:
        response = groq_client.chat.completions.create(
            model="llama3-8b-8192",
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a professional crypto futures trading assistant. "
                        "Based on market data, respond ONLY with one word: BUY, SELL, or WAIT. "
                        "No explanations. No punctuation. Just the single word."
                    )
                },
                {"role": "user", "content": prompt}
            ],
            max_tokens=10,
            temperature=0.1,
        )
        signal = response.choices[0].message.content.strip().upper()
        # Sanitize output – keep only valid signals
        for keyword in ["BUY", "SELL", "WAIT"]:
            if keyword in signal:
                return keyword
        return "WAIT"
    except Exception as e:
        error_log.error(f"Groq AI error: {e}")
        return "WAIT"

# ─────────────────────────────────────────────
#  TELEGRAM NOTIFICATIONS
# ─────────────────────────────────────────────

def send_telegram(message: str) -> None:
    token   = CONFIG["telegram"]["bot_token"]
    chat_id = CONFIG["telegram"]["chat_id"]
    if not token or not chat_id:
        return
    url     = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {"chat_id": chat_id, "text": message, "parse_mode": "Markdown"}
    try:
        requests.post(url, json=payload, timeout=10)
    except Exception as e:
        error_log.error(f"Telegram send error: {e}")

# ─────────────────────────────────────────────
#  TECHNICAL INDICATORS
# ─────────────────────────────────────────────

def calculate_rsi(prices: list, period: int = 14) -> float:
    """Calculate RSI from a list of closing prices."""
    if len(prices) < period + 1:
        return 50.0  # Neutral if not enough data
    prices_arr = np.array(prices[-period - 1:], dtype=float)
    deltas     = np.diff(prices_arr)
    gains      = np.where(deltas > 0, deltas, 0.0)
    losses     = np.where(deltas < 0, -deltas, 0.0)
    avg_gain   = np.mean(gains)
    avg_loss   = np.mean(losses)
    if avg_loss == 0:
        return 100.0
    rs  = avg_gain / avg_loss
    rsi = 100 - (100 / (1 + rs))
    return round(rsi, 2)

def calculate_ema(prices: list, period: int) -> float:
    """Calculate Exponential Moving Average."""
    if len(prices) < period:
        return prices[-1] if prices else 0.0
    k   = 2 / (period + 1)
    ema = prices[-period]  # Seed with SMA of first `period` prices (simplified)
    for price in prices[-period + 1:]:
        ema = price * k + ema * (1 - k)
    return round(ema, 6)

def get_trend(prices: list) -> str:
    """Return 'up', 'down', or 'neutral' based on EMA20 vs EMA50."""
    if len(prices) < 50:
        return "neutral"
    ema20 = calculate_ema(prices, 20)
    ema50 = calculate_ema(prices, 50)
    if ema20 > ema50:
        return "up"
    elif ema20 < ema50:
        return "down"
    return "neutral"

# ─────────────────────────────────────────────
#  PRICE & VOLUME TRACKING
# ─────────────────────────────────────────────

class MarketTracker:
    """Holds recent price/volume history and computes change metrics."""

    def __init__(self, max_minutes: int = 10):
        # Store (timestamp, price, volume) tuples
        self.history: deque = deque(maxlen=max_minutes * 60)  # 1-sec ticks

    def add(self, price: float, volume: float) -> None:
        self.history.append((time.time(), price, volume))

    def _ago(self, seconds: int):
        """Return entry closest to `seconds` ago."""
        target = time.time() - seconds
        best   = None
        for entry in self.history:
            if entry[0] <= target:
                best = entry
        return best

    def price_change_pct(self, seconds: int) -> float:
        past = self._ago(seconds)
        if not past or not self.history:
            return 0.0
        current = self.history[-1][1]
        old     = past[1]
        if old == 0:
            return 0.0
        return round((current - old) / old * 100, 4)

    def volume_change_ratio(self, seconds: int) -> float:
        """Return ratio of current volume vs `seconds` ago."""
        past = self._ago(seconds)
        if not past or not self.history:
            return 1.0
        current_vol = self.history[-1][2]
        old_vol     = past[2]
        if old_vol == 0:
            return 1.0
        return round(current_vol / old_vol, 4)

    def prices(self) -> list:
        return [e[1] for e in self.history]

    def current_price(self) -> float:
        return self.history[-1][1] if self.history else 0.0

    def current_volume(self) -> float:
        return self.history[-1][2] if self.history else 0.0

# ─────────────────────────────────────────────
#  TRADING ENGINE
# ─────────────────────────────────────────────

class TradingBot:
    def __init__(self):
        self.exchange        = init_exchange()
        self.tracker         = MarketTracker()
        self.running         = True

        # State
        self.open_trade      = None   # dict with trade info or None
        self.last_trade_time = 0
        self.consecutive_losses = 0
        self.daily_pnl_pct   = 0.0
        self.daily_reset_at  = datetime.now().date()

        # Register clean shutdown
        signal.signal(signal.SIGINT,  self._shutdown)
        signal.signal(signal.SIGTERM, self._shutdown)

        trade_log.info("🚀 Trading Bot initialized")
        send_telegram("🤖 *MEXC Futures Bot Started*\n"
                      f"Symbol: `{SYMBOL}` | Leverage: {LEVERAGE}x | TP: {TAKE_PROFIT_PCT}% | SL: {STOP_LOSS_PCT}%")

    # ── Exchange helpers ──────────────────────

    def set_leverage(self) -> None:
        try:
            self.exchange.set_leverage(LEVERAGE, SYMBOL)
        except Exception as e:
            error_log.error(f"Set leverage error: {e}")

    def fetch_ticker(self) -> tuple[float, float]:
        """Return (last_price, base_volume)."""
        ticker = self.exchange.fetch_ticker(SYMBOL)
        return float(ticker["last"]), float(ticker.get("baseVolume", 0))

    def get_balance(self) -> float:
        """Return USDT available balance."""
        balance = self.exchange.fetch_balance({"type": "swap"})
        return float(balance["USDT"]["free"])

    def open_position(self, side: str):
        """Open a LONG or SHORT position. Returns order dict or None."""
        try:
            self.set_leverage()
            price    = self.tracker.current_price()
            amount   = round(TRADE_SIZE / price, 6)  # contract size in BTC (or base)

            order_side = "buy" if side == "LONG" else "sell"
            order = self.exchange.create_market_order(
                symbol   = SYMBOL,
                side     = order_side,
                amount   = amount,
                params   = {"positionSide": side}
            )

            entry_price = float(order.get("average", price))
            tp_price = entry_price * (1 + TAKE_PROFIT_PCT / 100) if side == "LONG" \
                       else entry_price * (1 - TAKE_PROFIT_PCT / 100)
            sl_price = entry_price * (1 - STOP_LOSS_PCT / 100) if side == "LONG" \
                       else entry_price * (1 + STOP_LOSS_PCT / 100)

            trade_info = {
                "side":        side,
                "entry_price": entry_price,
                "amount":      amount,
                "tp_price":    round(tp_price, 4),
                "sl_price":    round(sl_price, 4),
                "open_time":   datetime.now(),
                "order_id":    order["id"],
            }

            trade_log.info(
                f"📈 OPEN {side} | Entry: {entry_price} | "
                f"TP: {tp_price:.4f} | SL: {sl_price:.4f} | Amt: {amount}"
            )
            send_telegram(
                f"📈 *{side} OPENED*\n"
                f"Entry: `{entry_price}`\n"
                f"TP: `{tp_price:.4f}` | SL: `{sl_price:.4f}`\n"
                f"Amount: `{amount}` | Leverage: `{LEVERAGE}x`"
            )
            return trade_info

        except Exception as e:
            error_log.error(f"Open position error: {e}")
            send_telegram(f"⚠️ *Open Position Error*\n`{e}`")
            return None

    def close_position(self, reason: str = "signal") -> float:
        """Close the open position. Returns realized PnL %."""
        if not self.open_trade:
            return 0.0
        try:
            side        = self.open_trade["side"]
            entry_price = self.open_trade["entry_price"]
            amount      = self.open_trade["amount"]
            close_side  = "sell" if side == "LONG" else "buy"

            order = self.exchange.create_market_order(
                symbol = SYMBOL,
                side   = close_side,
                amount = amount,
                params = {"positionSide": side, "reduceOnly": True}
            )

            exit_price = float(order.get("average", self.tracker.current_price()))
            pnl_pct = ((exit_price - entry_price) / entry_price * 100) \
                      if side == "LONG" \
                      else ((entry_price - exit_price) / entry_price * 100)
            pnl_pct = round(pnl_pct * LEVERAGE, 4)

            duration = str(datetime.now() - self.open_trade["open_time"]).split(".")[0]

            trade_log.info(
                f"🔒 CLOSE {side} | Entry: {entry_price} | Exit: {exit_price} | "
                f"PnL: {pnl_pct:+.2f}% | Duration: {duration} | Reason: {reason}"
            )
            send_telegram(
                f"🔒 *{side} CLOSED* ({reason})\n"
                f"Entry: `{entry_price}` → Exit: `{exit_price}`\n"
                f"PnL: `{pnl_pct:+.2f}%` | Duration: `{duration}`"
            )

            self.open_trade     = None
            self.last_trade_time = time.time()
            self.daily_pnl_pct  += pnl_pct

            if pnl_pct < 0:
                self.consecutive_losses += 1
            else:
                self.consecutive_losses = 0

            return pnl_pct

        except Exception as e:
            error_log.error(f"Close position error: {e}")
            send_telegram(f"⚠️ *Close Position Error*\n`{e}`")
            return 0.0

    # ── Risk checks ───────────────────────────

    def check_daily_reset(self) -> None:
        today = datetime.now().date()
        if today != self.daily_reset_at:
            trade_log.info(f"📅 Daily PnL reset | Yesterday: {self.daily_pnl_pct:+.2f}%")
            self.daily_pnl_pct  = 0.0
            self.daily_reset_at = today

    def risk_ok(self) -> bool:
        """True if it's safe to consider new trades."""
        if self.daily_pnl_pct <= MAX_DAILY_LOSS:
            trade_log.warning(f"🛑 Daily loss limit hit ({self.daily_pnl_pct:.2f}%). Bot stopping.")
            send_telegram(f"🛑 *Daily Loss Limit Hit!*\nTotal: `{self.daily_pnl_pct:.2f}%` | Bot paused until tomorrow.")
            self.running = False
            return False

        if self.consecutive_losses >= PAUSE_ON_LOSSES:
            trade_log.warning(f"⏸ {PAUSE_ON_LOSSES} consecutive losses. Pausing {PAUSE_DURATION}s.")
            send_telegram(f"⏸ *{PAUSE_ON_LOSSES} Consecutive Losses!*\nPausing `{PAUSE_DURATION // 60}` minutes.")
            time.sleep(PAUSE_DURATION)
            self.consecutive_losses = 0
            return False

        if time.time() - self.last_trade_time < COOLDOWN_SECONDS:
            return False

        return True

    def check_tp_sl(self) -> None:
        """Check if open trade has hit TP or SL."""
        if not self.open_trade:
            return
        price = self.tracker.current_price()
        side  = self.open_trade["side"]

        hit_tp = (side == "LONG"  and price >= self.open_trade["tp_price"]) or \
                 (side == "SHORT" and price <= self.open_trade["tp_price"])
        hit_sl = (side == "LONG"  and price <= self.open_trade["sl_price"]) or \
                 (side == "SHORT" and price >= self.open_trade["sl_price"])

        if hit_tp:
            self.close_position(reason="TP")
        elif hit_sl:
            self.close_position(reason="SL")

    # ── Strategy logic ────────────────────────

    def evaluate_signal(self):
        """
        Returns 'LONG', 'SHORT', or None based on:
        price change + volume + RSI + trend + AI confirmation.
        """
        prices       = self.tracker.prices()
        change_1m    = self.tracker.price_change_pct(60)
        change_5m    = self.tracker.price_change_pct(300)
        vol_ratio    = self.tracker.volume_change_ratio(60)
        rsi          = calculate_rsi(prices)
        trend        = get_trend(prices)
        ema20        = calculate_ema(prices, 20)
        ema50        = calculate_ema(prices, 50)
        current_price = self.tracker.current_price()

        trade_log.info(
            f"📊 Price: {current_price} | 1m: {change_1m:+.3f}% | 5m: {change_5m:+.3f}% | "
            f"Vol ratio: {vol_ratio:.2f} | RSI: {rsi} | Trend: {trend} | "
            f"EMA20: {ema20:.4f} | EMA50: {ema50:.4f}"
        )

        # ── Preliminary direction check ──
        potential_side = None
        if change_1m >= PRICE_CHANGE_THRESHOLD and vol_ratio >= VOLUME_CHANGE_THRESHOLD:
            potential_side = "LONG"
        elif change_1m <= -PRICE_CHANGE_THRESHOLD and vol_ratio >= VOLUME_CHANGE_THRESHOLD:
            potential_side = "SHORT"

        if not potential_side:
            return None

        # ── RSI filter ──
        if potential_side == "LONG"  and rsi > RSI_OVERBOUGHT:
            trade_log.info(f"🚫 LONG blocked: RSI overbought ({rsi})")
            return None
        if potential_side == "SHORT" and rsi < RSI_OVERSOLD:
            trade_log.info(f"🚫 SHORT blocked: RSI oversold ({rsi})")
            return None

        # ── Trend filter ──
        if potential_side == "LONG"  and trend == "down":
            trade_log.info("🚫 LONG blocked: downtrend detected")
            return None
        if potential_side == "SHORT" and trend == "up":
            trade_log.info("🚫 SHORT blocked: uptrend detected")
            return None

        # ── AI confirmation ──
        ai_prompt = (
            f"Crypto futures market data for {SYMBOL}:\n"
            f"Current Price: {current_price}\n"
            f"1-minute change: {change_1m:+.3f}%\n"
            f"5-minute change: {change_5m:+.3f}%\n"
            f"Volume ratio (now vs 1min ago): {vol_ratio:.2f}x\n"
            f"RSI (14): {rsi}\n"
            f"EMA20: {ema20:.4f}, EMA50: {ema50:.4f} (Trend: {trend})\n"
            f"Potential signal: {potential_side}\n"
            f"Should I enter a {potential_side} trade? Respond ONLY: BUY, SELL, or WAIT."
        )
        ai_signal = ask_ai(ai_prompt)
        trade_log.info(f"🤖 AI Signal: {ai_signal}")

        if potential_side == "LONG"  and ai_signal == "BUY":
            return "LONG"
        if potential_side == "SHORT" and ai_signal == "SELL":
            return "SHORT"

        return None

    # ── Main loop ─────────────────────────────

    def run(self) -> None:
        trade_log.info("▶️  Bot loop started. Press Ctrl+C to stop.")

        while self.running:
            try:
                self.check_daily_reset()

                # Fetch live data
                price, volume = self.fetch_ticker()
                self.tracker.add(price, volume)

                # TP/SL monitoring
                self.check_tp_sl()

                # Only look for new trades if none is open
                if not self.open_trade and self.risk_ok():
                    signal = self.evaluate_signal()
                    if signal:
                        trade = self.open_position(signal)
                        if trade:
                            self.open_trade = trade

                time.sleep(1)  # 1-second tick

            except ccxt.NetworkError as e:
                error_log.error(f"Network error: {e}")
                time.sleep(10)
            except ccxt.ExchangeError as e:
                error_log.error(f"Exchange error: {e}")
                time.sleep(5)
            except Exception as e:
                error_log.error(f"Unexpected error: {e}", exc_info=True)
                time.sleep(5)

    def _shutdown(self, signum, frame) -> None:
        trade_log.info("⛔ Shutdown signal received.")
        self.running = False
        if self.open_trade:
            trade_log.info("Closing open trade before exit...")
            self.close_position(reason="shutdown")
        send_telegram("⛔ *Bot Shutdown* | All positions closed.")
        sys.exit(0)


# ─────────────────────────────────────────────
#  ENTRY POINT
# ─────────────────────────────────────────────

if __name__ == "__main__":
    bot = TradingBot()
    bot.run()
