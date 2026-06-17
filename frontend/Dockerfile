# ──────────────────────────────────────────────
#  Cloud Migration Tool — Frontend Dockerfile
#  Build multi-stage : Node (build) → Nginx (serve)
# ──────────────────────────────────────────────

# Stage 1 : Build
FROM node:20-alpine AS build
WORKDIR /app
COPY package.json package-lock.json* ./
RUN npm ci
COPY . .
RUN npm run build

# Stage 2 : Serve avec Nginx
FROM nginx:alpine
COPY --from=build /app/dist /usr/share/nginx/html

# Config Nginx pour le proxy API.
# Le bloc /api/ est réglé pour supporter le streaming SSE (suivi temps réel
# des conversions) : HTTP/1.1, pas de buffering, timeout long.
RUN echo 'server { \
    listen 80; \
    root /usr/share/nginx/html; \
    index index.html; \
    location /api/ { \
        proxy_pass http://backend:8000; \
        proxy_set_header Host $host; \
        proxy_set_header X-Real-IP $remote_addr; \
        proxy_http_version 1.1; \
        proxy_set_header Connection ""; \
        proxy_buffering off; \
        proxy_cache off; \
        proxy_read_timeout 3600s; \
    } \
    location / { \
        try_files $uri $uri/ /index.html; \
    } \
}' > /etc/nginx/conf.d/default.conf

EXPOSE 80
CMD ["nginx", "-g", "daemon off;"]
