FROM python:3.14-slim-bookworm@sha256:b295aff0442bf828c71e01c8e6f4eab2076635fd84acc31099132efda6baffb7 AS frontend-build
WORKDIR /build
COPY frontend/build.py ./build.py
COPY frontend/content ./content
COPY frontend/src ./src
COPY frontend/assets ./assets
RUN python build.py

FROM nginxinc/nginx-unprivileged:stable-alpine@sha256:f5116ed4606f3eb015dd4a8e28cb9b351476dc0ad4bc6e9f93b19cec130cdf03
COPY --from=frontend-build /build/dist /usr/share/nginx/html
COPY infra/nginx/nginx.conf /etc/nginx/nginx.conf
USER 101:101
EXPOSE 8080
# Fixed configuration: bypass upstream entrypoint scripts that edit /etc.
ENTRYPOINT ["nginx"]
CMD ["-g", "daemon off;"]
