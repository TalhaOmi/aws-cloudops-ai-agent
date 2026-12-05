FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt requirements-dashboard.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-dashboard.txt boto3
COPY . .
ENV PYTHONUNBUFFERED=1
