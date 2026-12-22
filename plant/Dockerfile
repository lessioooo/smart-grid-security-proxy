FROM python:3.11-alpine

# stampa i log in tempo reale su Docker

ENV PYTHONUNBUFFERED=1

WORKDIR /app

# installa solo dipendenze necessarie

RUN pip install --no-cache-dir networkx

# Copia il simulatore

COPY digital_twin.py ./

# porta usata solo sulla rete interna OT

EXPOSE 5001

CMD ["python", "digital_twin.py"]