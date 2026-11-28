# Multi-stage, because the previous single stage ran `npm run dev` with
# NODE_ENV=development as its only mode. That shipped the dev server to
# production: unminified bundles, React in development mode, the full
# node_modules tree, source maps, the error overlay, and no build step at all.
#
#   deps        node_modules from the lockfile
#   builder     `next build`, producing the standalone server
#   runtime     production: the traced bundle only, non-root
#   development the dev server, for docker-compose.override.yml

# --- deps --------------------------------------------------------------
FROM node:24-bookworm-slim AS deps

WORKDIR /app

# Install from the lockfile only, so the image matches the repo.
COPY package.json package-lock.json ./
RUN npm ci

# --- builder -----------------------------------------------------------
FROM node:24-bookworm-slim AS builder

WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1

COPY --from=deps /app/node_modules ./node_modules
COPY . .

# Next.js inlines NEXT_PUBLIC_* into the client bundle at build time, so the
# API base URL has to be present here and not merely at runtime.
ARG NEXT_PUBLIC_API_BASE_URL
ENV NEXT_PUBLIC_API_BASE_URL=${NEXT_PUBLIC_API_BASE_URL}

ENV NODE_ENV=production
RUN npm run build

# --- runtime (production default) --------------------------------------
FROM node:24-bookworm-slim AS runtime

WORKDIR /app
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0

# `output: "standalone"` traces the modules the app actually imports and
# emits a server that needs neither node_modules nor the source tree. The
# static chunks are not traced, so they are copied alongside it. This app has
# no public/ directory; add a COPY for one if it gains it.
COPY --from=builder --chown=node:node /app/.next/standalone ./
COPY --from=builder --chown=node:node /app/.next/static ./.next/static

# `node` is a non-root account the base image already provides.
USER node

EXPOSE 3000
CMD ["node", "server.js"]

# --- development -------------------------------------------------------
# Full node_modules and the dev server. The source tree is bind-mounted from
# the host by the compose override, so this stage does not copy it.
FROM node:24-bookworm-slim AS development

WORKDIR /app
ENV NODE_ENV=development \
    NEXT_TELEMETRY_DISABLED=1

COPY --from=deps /app/node_modules ./node_modules
COPY . .

EXPOSE 3000
CMD ["npm", "run", "dev"]
