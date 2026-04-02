@echo off
start python app.py
start npx -y cloudflared tunnel --url http://localhost:5000
