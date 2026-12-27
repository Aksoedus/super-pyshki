FROM python:3.14-slim-bookworm@sha256:b295aff0442bf828c71e01c8e6f4eab2076635fd84acc31099132efda6baffb7 AS build
WORKDIR /app/frontend
COPY frontend ./
RUN python build.py

FROM python:3.14-slim-bookworm@sha256:b295aff0442bf828c71e01c8e6f4eab2076635fd84acc31099132efda6baffb7
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY backend/requirements.lock /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt && \
    groupadd --gid 10001 app && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin app && \
    install -d -o 10001 -g 10001 /data
COPY backend/app /app/backend/app
COPY backend/migrations /app/backend/migrations
COPY frontend/content /app/frontend/content
COPY --from=build /app/frontend/dist /app/frontend/dist
WORKDIR /app/backend
USER 10001:10001
EXPOSE 8080
CMD ["python", "-m", "uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8080", "--workers", "1", "--no-proxy-headers", "--no-server-header", "--no-access-log", "--log-level", "warning", "--timeout-keep-alive", "5", "--limit-concurrency", "64", "--backlog", "128", "--timeout-graceful-shutdown", "30"]
