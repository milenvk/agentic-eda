# The page's Node suites. Build with the repository root as context.
FROM node:26.15.0-slim
WORKDIR /page
COPY components/event_dashboard/package.json components/event_dashboard/package-lock.json ./
RUN npm ci
COPY components/event_dashboard/page_tests page_tests
COPY components/event_dashboard/event_dashboard/static event_dashboard/static
CMD ["node", "--test", "page_tests/"]
