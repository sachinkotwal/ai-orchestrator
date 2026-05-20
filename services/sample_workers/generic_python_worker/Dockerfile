FROM python:3.12-slim

WORKDIR /worker

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY worker.py .

# Injected at runtime by the scheduler/launcher
ENV JOB_ID=""
ENV JOB_CONFIG="{}"
ENV ORCHESTRATOR_API_URL="http://api:8000"
ENV WORKER_ID=""

ENTRYPOINT ["python", "worker.py"]
