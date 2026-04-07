# 🤖 MEXC Futures Auto Trading Bot — Setup Guide

---

## 📁 Project Structure

```
mexc_bot/
├── bot.py            ← Main bot code
├── config.json       ← API keys & settings
├── requirements.txt  ← Python dependencies
├── logs/
│   ├── trades.log    ← All trade records (auto-created)
│   └── errors.log    ← Error records (auto-created)
└── README.md
```

---

## 🔑 Step 1 — MEXC API Key Setup

1. Go to **https://www.mexc.com** → Login
2. Top-right menu → **"API Management"**
3. Click **"Create API"**
4. Enable these permissions:
   - ✅ **Read** (required)
   - ✅ **Futures Trading** (required)
   - ❌ Withdraw (do NOT enable)
5. Add your **VPS IP address** to the whitelist
6. Copy `API Key` and `Secret Key`
7. Paste them in `config.json`:
   ```json
   "mexc": {
     "api_key":    "mx0v...",
     "secret_key": "abc123..."
   }
   ```

---

## 🧠 Step 2 — Groq API Setup

Groq provides **free** fast AI inference.

1. Go to **https://console.groq.com**
2. Sign up / Login
3. Left sidebar → **"API Keys"** → **"Create API Key"**
4. Copy the key (starts with `gsk_...`)
5. Paste in `config.json`:
   ```json
   "groq": {
     "api_key": "gsk_..."
   }
   ```

> **Free tier**: 14,400 requests/day — more than enough for 1-second ticks
> (AI is only called when a potential signal is detected, not every second)

---

## 📱 Step 3 — Telegram Bot Setup

### A. Create a bot via BotFather
1. Open Telegram → Search **@BotFather**
2. Send `/newbot`
3. Give it a name: e.g., `MEXC Futures Bot`
4. Give it a username: e.g., `my_mexc_futures_bot`
5. Copy the **bot token** (looks like `123456789:ABC-xyz...`)

### B. Get your Chat ID
1. Start a chat with your new bot (press `/start`)
2. Open this URL in your browser:
   ```
   https://api.telegram.org/bot<YOUR_BOT_TOKEN>/getUpdates
   ```
3. Look for `"chat":{"id": 123456789}` — that number is your Chat ID

### C. Add to config.json
```json
"telegram": {
  "bot_token": "123456789:ABC-xyz...",
  "chat_id":   "123456789"
}
```

---

## ⚙️ Step 4 — Trading Settings (config.json)

| Setting | Default | Description |
|---|---|---|
| `symbol` | `BTC/USDT:USDT` | Trading pair (futures format) |
| `leverage` | `10` | Leverage multiplier |
| `trade_size_usdt` | `0.1` | Trade size per position |
| `take_profit_pct` | `8.0` | TP at +8% price move |
| `stop_loss_pct` | `4.0` | SL at -4% price move |
| `max_daily_loss_pct` | `-5.0` | Bot stops if daily loss hits -5% |
| `price_change_threshold` | `0.3` | Min 1-min price change to trigger |
| `volume_change_threshold` | `1.1` | Volume must be 10% higher |
| `cooldown_seconds` | `60` | Wait time after trade closes |
| `pause_on_consecutive_losses` | `3` | Pause after 3 losses in a row |
| `pause_duration_seconds` | `600` | Pause duration (10 minutes) |

> **Other symbols you can use:**
> - `ETH/USDT:USDT`
> - `SOL/USDT:USDT`
> - `BNB/USDT:USDT`

---

## 💻 Step 5 — Local Setup

### Requirements
- Python 3.9 or higher
- pip

### Install

```bash
# Clone / copy files to a folder
cd mexc_bot

# Create virtual environment (recommended)
python3 -m venv venv
source venv/bin/activate       # Linux/Mac
# venv\Scripts\activate        # Windows

# Install dependencies
pip install -r requirements.txt

# Run the bot
python bot.py
```

---

## 🖥️ Step 6 — VPS Deployment (24/7)

### Recommended VPS Providers
- **Contabo** (cheapest, good for bots) — ~€4/month
- **Hetzner** — €3.79/month
- **DigitalOcean** / **Vultr** — $4-6/month
- OS: **Ubuntu 22.04 LTS** (recommended)

### A. Connect to VPS

```bash
ssh root@YOUR_VPS_IP
```

### B. Install Python & pip

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install python3 python3-pip python3-venv git -y
```

### C. Upload Bot Files

**Option 1 — scp (from your PC):**
```bash
scp -r ./mexc_bot root@YOUR_VPS_IP:/root/mexc_bot
```

**Option 2 — Create directly on VPS:**
```bash
mkdir /root/mexc_bot && cd /root/mexc_bot
nano bot.py          # paste code
nano config.json     # paste config
nano requirements.txt
```

### D. Setup & Install

```bash
cd /root/mexc_bot
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### E. Run with screen (stays alive after SSH disconnect)

```bash
# Install screen
apt install screen -y

# Create a new screen session
screen -S mexcbot

# Start the bot inside screen
source venv/bin/activate
python bot.py

# Detach from screen (bot keeps running): Press Ctrl+A, then D

# To reconnect to see the bot:
screen -r mexcbot
```

### F. (Optional) Run as systemd service (auto-restart on crash)

```bash
nano /etc/systemd/system/mexcbot.service
```

Paste this (adjust paths if needed):
```ini
[Unit]
Description=MEXC Futures Trading Bot
After=network.target

[Service]
Type=simple
User=root
WorkingDirectory=/root/mexc_bot
ExecStart=/root/mexc_bot/venv/bin/python bot.py
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

```bash
systemctl daemon-reload
systemctl enable mexcbot
systemctl start mexcbot

# Check status
systemctl status mexcbot

# View live logs
journalctl -u mexcbot -f
```

---

## 📊 Viewing Trade Logs

```bash
# All trades
tail -f logs/trades.log

# Errors only
tail -f logs/errors.log
```

---

## ⚠️ Important Warnings

> **RISK DISCLAIMER**
> - This bot trades with **real money**. Always test with minimum amounts first.
> - Start with a **small account balance** (e.g., $10-20 USDT).
> - Past signal performance does NOT guarantee future profits.
> - The AI (Groq) adds a confirmation layer but is **not financial advice**.
> - Futures trading with leverage carries **high risk of liquidation**.
> - Monitor the bot regularly, especially in the first few days.

---

## 🔧 Troubleshooting

| Error | Fix |
|---|---|
| `ccxt.AuthenticationError` | Check API key/secret in config.json |
| `ccxt.NetworkError` | VPS network issue — bot retries automatically |
| `Groq API error` | Check Groq API key and daily quota |
| `Telegram not sending` | Verify bot token + chat_id, send `/start` to bot |
| `symbol not found` | Use exact format `BTC/USDT:USDT` (futures format) |
| Bot won't open trades | Check if MEXC Futures is enabled on your account |

---

## 📞 Stopping the Bot

```bash
# If running in screen:
screen -r mexcbot
# Then press Ctrl+C (bot closes open trade and shuts down cleanly)

# If running as service:
systemctl stop mexcbot
```

---

*Bot Version: 1.0 | Built for MEXC Futures via ccxt + Groq AI*
