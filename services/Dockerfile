FROM python:3.13-slim
WORKDIR /app
COPY services/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY services/ai/app.py services/ai/assistant.py services/ai/llm_client.py services/ai/prompts.py /app/services/ai/
COPY services/orioks/app.py services/orioks/upstream.py /app/services/orioks/
USER 65534:65534

