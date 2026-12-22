FROM python:3.11-alpine
ENV PYTHONUNBUFFERED=1
WORKDIR /app
RUN pip install --no-cache-dir python-dotenv
COPY firma.py attacco.py edge_case.py fuzz.py ./
CMD ["python", "attacco.py"]
