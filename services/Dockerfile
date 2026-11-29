FROM python:3.13-slim
WORKDIR /app
COPY services/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY services/ai/app.py /app/services/ai/app.py
COPY services/orioks/app.py services/orioks/upstream.py /app/services/orioks/
USER 65534:65534

