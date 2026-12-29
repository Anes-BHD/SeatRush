FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

# Runs as a non-root user and listens on 8080.
FROM nginxinc/nginx-unprivileged:1.29-alpine
ENV NGINX_ENTRYPOINT_LOCAL_RESOLVERS=1 \
    ORDER_API_URL=http://order-api:8000 \
    ANALYTICS_API_URL=http://analytics-api:8000
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
