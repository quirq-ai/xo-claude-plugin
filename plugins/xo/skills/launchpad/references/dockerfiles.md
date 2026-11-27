# Dockerfile recipes for Launchpad

Launchpad runs the image on `linux/amd64` and sends traffic to the app's port. Every recipe below listens on
`0.0.0.0` and reads `PORT`, so the port given to `xo_app.py up --port` must match the `PORT` default here.
Adapt versions and commands to the project; keep the final image small and free of secrets.

Pair each with a `.dockerignore`:

```
.git
.env
.env.*
node_modules
.next
dist
build
__pycache__
.venv
*.log
```

## Node.js server (Express, Fastify, Hono, plain node)

```dockerfile
FROM node:22-slim
WORKDIR /app
ENV NODE_ENV=production PORT=3000
COPY package*.json ./
RUN npm ci --omit=dev
COPY . .
EXPOSE 3000
CMD ["node", "server.js"]
```

Use the project's lockfile manager (`pnpm install --frozen-lockfile` after `corepack enable`, or
`yarn install --immutable`) and its real start command. The server must call `listen(process.env.PORT, "0.0.0.0")`.

## Next.js

Set `output: "standalone"` in `next.config.*` first.

```dockerfile
FROM node:22-slim AS build
WORKDIR /app
COPY package*.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM node:22-slim
WORKDIR /app
ENV NODE_ENV=production PORT=3000 HOSTNAME=0.0.0.0
COPY --from=build /app/.next/standalone ./
COPY --from=build /app/.next/static ./.next/static
COPY --from=build /app/public ./public
EXPOSE 3000
CMD ["node", "server.js"]
```

`NEXT_PUBLIC_*` values are baked in at build time; other env vars can be set later with `xo-launchpad app env set`.

## Vite, Create React App or any static site

```dockerfile
FROM node:22-slim AS build
WORKDIR /app
COPY package*.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM nginx:1.27-alpine
COPY --from=build /app/dist /usr/share/nginx/html
RUN printf 'server {\n listen 8080;\n root /usr/share/nginx/html;\n location / { try_files $uri /index.html; }\n}\n' \
    > /etc/nginx/conf.d/default.conf
EXPOSE 8080
```

Deploy with `--port 8080`. For plain HTML with no build step, drop the first stage and `COPY . /usr/share/nginx/html`.

## Python: FastAPI or any ASGI app

```dockerfile
FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PORT=8000
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 8000
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT}"]
```

## Python: Flask or Django (WSGI)

```dockerfile
FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PORT=8000
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt gunicorn
COPY . .
EXPOSE 8000
CMD ["sh", "-c", "gunicorn --bind 0.0.0.0:${PORT} app:app"]
```

For Django use `PROJECT.wsgi:application` and run `collectstatic` in a `RUN` step.

## Go

```dockerfile
FROM golang:1.23 AS build
WORKDIR /src
COPY go.* ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -o /app .

FROM gcr.io/distroless/static-debian12
ENV PORT=8080
COPY --from=build /app /app
EXPOSE 8080
ENTRYPOINT ["/app"]
```

## Data that must survive restarts

The container filesystem resets on every deploy and restart. Create the app with
`--storage-path /data --storage-size 1` (GB, 1 to 20) and write files or SQLite databases under `/data`.
