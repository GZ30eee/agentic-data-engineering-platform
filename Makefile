.PHONY: install test demo api dashboard up down pull-model
install:      ; pip install -r requirements-dev.txt
test:         ; LLM_ENABLED=false pytest -q
demo:         ; LLM_ENABLED=false python -m scripts.demo
api:          ; uvicorn api.main:app --reload --port 8000
dashboard:    ; streamlit run dashboard/app.py
up:           ; docker compose up -d --build
down:         ; docker compose down
pull-model:   ; docker compose exec ollama ollama pull llama3.2:3b
