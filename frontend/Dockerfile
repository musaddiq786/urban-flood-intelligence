# Build the static site, then serve it with nginx (non-root) and proxy /api to the backend.
FROM node:24-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.27-alpine
# Where the backend listens. Docker Compose uses the default; Render sets it from the backend
# service (host:port, no scheme).
ENV BACKEND_HOSTPORT=backend:8000
COPY security-headers.conf /etc/nginx/snippets/security-headers.conf
# Rendered into /etc/nginx/conf.d/default.conf by the image's start-up script.
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=3s --retries=5 \
    CMD wget -qO- http://127.0.0.1:8080/healthz >/dev/null || exit 1
