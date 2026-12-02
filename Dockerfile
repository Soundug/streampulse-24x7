# ---- build stage: resolve wheels once ----
FROM python:3.12-slim AS build
WORKDIR /src
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

# ---- runtime stage: slim, non-root ----
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/* && useradd -m sp
COPY --from=build /install /usr/local
WORKDIR /app
COPY streampulse ./streampulse
RUN mkdir -p /app/out && chown sp /app/out
USER sp
ENV PYTHONUNBUFFERED=1
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:8080/api/health',timeout=2)" || exit 1
CMD ["python", "-m", "streampulse.app", "--host", "0.0.0.0", "--port", "8080"]
