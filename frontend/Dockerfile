# Development image for the Next.js dev server.
FROM node:24-trixie-slim

ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0

# corepack provides the pnpm version pinned in package.json ("packageManager").
RUN corepack enable pnpm

WORKDIR /app

# Dependencies first: this layer is rebuilt only when the lock file changes.
# The store is set explicitly so that pnpm never creates a .pnpm-store directory inside
# the bind-mounted source tree. CI=true keeps pnpm from prompting when there is no TTY.
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN pnpm config --global set store-dir /pnpm/store \
 && CI=true pnpm install --frozen-lockfile

COPY . .

EXPOSE 3000
CMD ["pnpm", "dev"]
