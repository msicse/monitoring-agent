# Activate venv
venv\Scripts\activate          # Windows
source venv/bin/activate       # Linux

# Run tests
pytest tests/ -v

# Run agent (Ctrl+C to stop cleanly)
python -m agent.main

# On Linux: deploy as service
sudo cp agent.service /etc/systemd/system/
sudo systemctl enable --now monitoring-agent

Phase 2
# Smoke test with a real backend URL (will fail gracefully with network error)
AGENT_SERVER_URL=http://localhost:8000 venv\Scripts\python -m agent.main

