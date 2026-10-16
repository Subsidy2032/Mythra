# The client image, used by the client service in compose.yaml. It serves plain HTTP on port 3000; Caddy
# (caddy/Caddyfile) serves it over HTTPS. Build from this directory: docker build client
# The dev stage is for compose.dev.yaml, which runs next dev on the mounted source instead.
FROM node:24-slim AS deps

ENV NEXT_TELEMETRY_DISABLED=1
WORKDIR /app

# Dependencies first, so changing the code doesn't reinstall them.
COPY package.json package-lock.json ./
RUN npm ci


FROM deps AS dev

# compose.dev.yaml keeps .next in a volume; made here so the volume belongs to the node user.
RUN mkdir .next && chown node:node .next

USER node
EXPOSE 3000
CMD ["node_modules/.bin/next", "dev", "--hostname", "0.0.0.0", "--port", "3000"]


FROM deps AS build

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
