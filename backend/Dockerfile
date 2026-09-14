FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY requirements_API.txt .

RUN pip install --no-cache-dir -r requirements_API.txt

COPY . /app/

# Cache modeli (EasyOCR, manga-ocr / HuggingFace) w katalogu zapisywalnym
# przez użytkownika 1000:1000. Bez tego expanduser("~") = "/" i EasyOCR
# próbuje pisać do /.EasyOCR, co kończy się PermissionError.
ENV HOME=/app/.cache/home
ENV HF_HOME=/app/.cache/huggingface

RUN mkdir -p /app/.cache/home /app/.cache/huggingface \
    && chown -R 1000:1000 /app/.cache

CMD ["python", "main.py"]