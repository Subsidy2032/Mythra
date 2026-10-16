# The client image, used by the client service in compose.yaml. It serves plain HTTP on port 3000; Caddy
# (caddy/Caddyfile) serves it over HTTPS. Build from this directory: docker build client
FROM node:24-slim AS build

ENV NEXT_TELEMETRY_DISABLED=1
WORKDIR /app

# Dependencies first, so changing the code doesn't reinstall them.
COPY package.json package-lock.json ./
RUN npm ci

COPY . .
RUN npm run build


# The standalone output holds server.js and only the dependencies it needs; static files are copied next to it.
FROM node:24-slim

ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    HOSTNAME=0.0.0.0 \
    PORT=3000

WORKDIR /app

COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static

USER node
EXPOSE 3000
CMD ["node", "server.js"]
