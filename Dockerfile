# Portable image for any container host. Render builds from requirements.txt directly (render.yaml); this file is
# for running the same build elsewhere:  docker build -t studio . && docker run -p 8000:8000 --env-file .env studio
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
RUN useradd --create-home studio && chown -R studio /app
USER studio
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz').status==200 else 1)"
# Web by default; run workers with:  docker run ... studio python -m engine.worker --pool build
CMD ["uvicorn", "engine.web.app:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
