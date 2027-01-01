# Railway workaround for Railpack/mise GitHub Python 504 downloads.
# Keep the same Python major/minor version as the bot (.python-version: 3.13).
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Railpack previously installed tesseract-ocr, so preserve that dependency.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY . .

# For this project's normal bot and recovery-portal entrypoint.
CMD ["python", "main.py"]
