# 로컬 Docker Compose 용 정적 서빙. (공개 배포는 Vercel 이 빌드한다)
FROM node:22-alpine AS build
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
ARG VITE_API_URL=http://localhost:8000
ARG VITE_CHAIN_ID=31337
ARG VITE_RPC_URL=http://127.0.0.1:8545
ENV VITE_API_URL=$VITE_API_URL VITE_CHAIN_ID=$VITE_CHAIN_ID VITE_RPC_URL=$VITE_RPC_URL
RUN npm run build

FROM nginx:1.27-alpine
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
