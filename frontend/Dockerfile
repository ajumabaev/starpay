FROM node:22-alpine
WORKDIR /app
COPY package.json /app/package.json
RUN npm install
COPY . /app

ARG NEXT_PUBLIC_SITE_URL
ENV NEXT_PUBLIC_SITE_URL=$NEXT_PUBLIC_SITE_URL \
    NEXT_TELEMETRY_DISABLED=1

RUN npm run build
CMD ["npm", "run", "start"]
