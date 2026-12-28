# ──────────────────────────────────────────────
#  Cloud Migration Tool — Frontend Dockerfile
#  Build multi-stage : Node (build) → Nginx (serve)
# ──────────────────────────────────────────────

# Stage 1 : Build
FROM node:24-alpine AS build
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

# SEC-22 : nginx ne tourne plus en root, mais sous le compte « nginx » (uid
# 101) de l'image. Il garde le port 80 grâce à la capacité
# CAP_NET_BIND_SERVICE posée sur le binaire. Il écrit seulement ses fichiers
# temporaires (/var/cache/nginx : corps de requête et réponses /api
# tamponnés) et son PID, déplacé dans /tmp ; la directive « user » de
# nginx.conf, sans effet hors root, est retirée. Les journaux vont sur
# stdout/stderr (liens de l'image).
RUN apk add --no-cache --virtual .setcap libcap \
 && setcap cap_net_bind_service=+ep /usr/sbin/nginx \
 && apk del .setcap \
 && sed -i -e '/^user /d' -e 's#^pid .*#pid /tmp/nginx.pid;#' /etc/nginx/nginx.conf \
 && chown -R 101:101 /var/cache/nginx
USER 101:101

EXPOSE 80
CMD ["nginx", "-g", "daemon off;"]
