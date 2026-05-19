#!/bin/bash
cd /Users/isha.shah/code/hackathon/projects/personal/trading-agent
source .venv/bin/activate
python scan.py >> logs/scan.log 2>&1
python dca.py run >> logs/dca.log 2>&1
python feedback.py >> logs/feedback.log 2>&1
