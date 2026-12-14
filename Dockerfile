# One image for the whole app: the built website, and the server that serves
# both it and the API from a single address.

# ---- build the website
FROM node:22-slim AS site
WORKDIR /site
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---- the server
FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    EXAMAPP_STATIC=/srv/static \
    EXAMAPP_CLIENT_IP_HEADER=CF-Connecting-IP \
    EXAMAPP_SEED_IN_BACKGROUND=on \
    EXAMAPP_FREE_FOR_ALL=on
WORKDIR /srv
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app ./app
COPY backend/seed ./seed
COPY --from=site /site/dist ./static

# The host says which port to listen on. The server sits behind the host's HTTPS proxy.
# X-Forwarded-For is not trusted: a visitor can write one themselves. The visitor's address
# is read from the header named in EXAMAPP_CLIENT_IP_HEADER above, which Render's edge
# (Cloudflare) sets itself and overwrites if a visitor sends one.
EXPOSE 10000
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-10000} --no-proxy-headers"]
