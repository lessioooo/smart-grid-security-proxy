FROM python:3.11-alpine

ENV PYTHONUNBUFFERED=1 \
    DASHBOARD_HOST=0.0.0.0 \
    DASHBOARD_DEBUG=0

WORKDIR /app
RUN pip install --no-cache-dir flask

COPY app.py ./
COPY templates ./templates

EXPOSE 8000
CMD ["python", "app.py"]