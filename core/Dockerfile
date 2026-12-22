FROM python:3.11-alpine

# evita buffering di Python così i print() appaiono subito nei log di Docker
ENV PYTHONUNBUFFERED=1

WORKDIR /app

# installa solo dipendenze necessarie al NIDS
RUN pip install --no-cache-dir requests python-dotenv networkx

# evita di includere .env, pycache o vecchi .db nell'immagine
COPY proxy.py security_engine.py logger.py topologia.py ./

EXPOSE 5000

CMD ["python", "proxy.py"]