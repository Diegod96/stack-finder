FROM node:22-slim
WORKDIR /app
COPY . .
RUN npm ci --ignore-scripts && npm run build
CMD ["npm", "start"]
