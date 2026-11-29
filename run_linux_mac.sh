#!/usr/bin/env bash
set -e
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
[ -f .env ] || cp .env.example .env
echo "Edit .env and change FLOW_PASSWORD and SESSION_SECRET before use."
set -a; source .env; set +a
uvicorn app:app --host 127.0.0.1 --port 8000
