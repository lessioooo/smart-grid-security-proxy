FROM python:3.11-alpine
ENV PYTHONUNBUFFERED=1
WORKDIR /app
RUN pip install --no-cache-dir python-dotenv
COPY console.py ./
CMD ["python", "console.py"]
