FROM python:3.9-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt && pip install fastapi==0.95.0
COPY config/ ./config
COPY . .

CMD ["uvicorn", "app.server:app", "--host", "0.0.0.0", "--port", "8000"]
