#!/bin/bash
# Commitment Crawler — one-click setup & start
# Run this from the repository root:
#   bash start.sh

set -e
cd "$(dirname "$0")"

echo ""
echo "=================================="
echo " Commitment Crawler — Setup & Run"
echo "=================================="
echo ""

# 1. Check Python
if ! command -v python3 &>/dev/null; then
  echo "ERROR: python3 not found. Install it from https://python.org"
  exit 1
fi

# 2. Create virtualenv if it doesn't exist
if [ ! -d ".venv" ]; then
  echo "[1/4] Creating virtual environment..."
  python3 -m venv .venv
else
  echo "[1/4] Virtual environment already exists, skipping."
fi

# 3. Activate virtualenv
source .venv/bin/activate

# 4. Install dependencies
echo "[2/4] Installing dependencies (this takes ~60 seconds the first time)..."
pip install -r requirements.txt --quiet

# 5. Make sure .env exists
if [ ! -f ".env" ]; then
  cp .env.example .env
  echo "[3/4] Created .env from .env.example."
  echo ""
  echo "      Fill in at least SLACK_*, SUPABASE_*, JWT_SECRET, ENCRYPTION_KEY and"
  echo "      an LLM key (e.g. OPENROUTER_API_KEY), then run: bash start.sh"
  exit 1
fi
echo "[3/4] .env file found."

# 6. Run integration test to verify LLM is working
echo "[4/4] Testing LLM connection..."
python tests/manual_integration_test.py

echo ""
echo "=================================="
echo " Starting server on port 8000"
echo " Open: http://localhost:8000/health"
echo " Stop: Ctrl+C"
echo "=================================="
echo ""

# 7. Start the server
uvicorn main:app --reload --port 8000
