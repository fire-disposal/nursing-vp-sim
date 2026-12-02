FROM node:24-bookworm-slim
WORKDIR /app
RUN corepack enable
COPY package.json pnpm-workspace.yaml pnpm-lock.yaml ./
COPY agent-runtime/package.json agent-runtime/package.json
RUN pnpm install --prod --filter @vp/agent-runtime... --frozen-lockfile --ignore-scripts
COPY agent-runtime/src agent-runtime/src
ENV NODE_ENV=production AGENT_RUNTIME_HOST=0.0.0.0 AGENT_RUNTIME_PORT=3001
USER node
EXPOSE 3001
HEALTHCHECK --interval=30s --timeout=3s CMD node -e "fetch('http://localhost:3001/health').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"
CMD ["node", "agent-runtime/src/server.ts"]
