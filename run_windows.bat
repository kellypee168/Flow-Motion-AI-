@echo off
python -m venv .venv
call .venv\Scripts\activate
python -m pip install -r requirements.txt
if not exist .env copy .env.example .env
echo Edit .env and change FLOW_PASSWORD and SESSION_SECRET before use.
python -m uvicorn app:app --host 127.0.0.1 --port 8000
pause
