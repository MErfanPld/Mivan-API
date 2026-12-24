FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends clamav ffmpeg ca-certificates && rm -rf /var/lib/apt/lists/* \
    && groupadd --system mivan && useradd --system --gid mivan --home-dir /app mivan
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN mkdir -p /app/media /app/private-media /app/staticfiles \
    && chown -R mivan:mivan /app
USER mivan
EXPOSE 8000
CMD ["gunicorn","config.wsgi:application","--bind","0.0.0.0:8000","--workers","2","--threads","4","--timeout","120","--access-logfile","-","--error-logfile","-"]
