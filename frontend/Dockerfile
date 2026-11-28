FROM node:24-bookworm-slim

ENV NODE_ENV=development
WORKDIR /app

# Install dependencies from the lockfile only, so the image matches the repo.
COPY package.json package-lock.json ./
RUN npm ci

COPY . .

EXPOSE 3000
CMD ["npm", "run", "dev"]
