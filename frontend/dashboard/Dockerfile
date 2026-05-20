FROM node:20-alpine

WORKDIR /app

# Install deps before copying source (cached layer)
COPY package*.json ./
RUN npm install

# Source is volume-mounted in dev; this copy is a fallback for production builds
COPY . .

EXPOSE 3000

# --host 0.0.0.0 makes the dev server accessible from outside the container
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]
