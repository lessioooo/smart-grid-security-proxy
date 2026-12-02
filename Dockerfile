#Parto da un'immagine che esiste già su Python (versione "slim")
FROM python:3.12-slim

#Creo e lavoro nella cartella /app DENTRO il container
WORKDIR /app

#Installo l'unica libreria necessaria al twin (networkx) senza salvare la cache inutili
RUN pip install --no-cache-dir networkx

#Copio nel container SOLO il file del twin e lo incollo in /app
COPY plant/digital_twin.py .

#Impone di stampare subito, senza ritardi
ENV PYTHONUNBUFFERED=1

#Il comando che viene eseguito quando il container parte
CMD ["python", "digital_twin.py"]