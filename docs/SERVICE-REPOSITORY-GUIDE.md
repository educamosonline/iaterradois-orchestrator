# Guia para Repositórios de Serviços - Terra Orchestrator

## 📁 Estrutura de Repositório Requerida

Para que o Terra Orchestrator possa automaticamente baixar, instalar e executar um serviço, o repositório deve seguir esta estrutura:

```
seu-servico/
├── Dockerfile                 # OBRIGATÓRIO: Define como buildar o container
├── docker-compose.yml         # OPCIONAL: Para desenvolvimento local
├── package.json              # Para Node.js (ou requirements.txt para Python)
├── terra.json                # OBRIGATÓRIO: Configuração do serviço
├── .dockerignore             # OBRIGATÓRIO: Arquivos a ignorar no build
├── healthcheck.js            # OBRIGATÓRIO: Script de health check
├── src/                      # Código fonte
│   ├── index.js              # Entry point
│   ├── routes/               # Rotas da aplicação
│   └── ...
├── public/                   # Assets estáticos (se aplicável)
├── README.md                 # Documentação
└── .env.example              # Exemplo de variáveis de ambiente
```

## 🔧 Arquivo terra.json (OBRIGATÓRIO)

Este arquivo informa ao orquestrador como tratar o serviço:

```json
{
  "name": "jorgeforbes-frontend",
  "version": "1.0.0",
  "type": "frontend",
  "description": "Frontend específico para Jorge Forbes",

  "build": {
    "dockerfile": "Dockerfile",
    "context": ".",
    "target": "production"
  },

  "runtime": {
    "port": 3000,
    "health_endpoint": "/healthz",
    "readiness_endpoint": "/readyz",
    "startup_time": 30
  },

  "environment": {
    "required": [
      "NODE_ENV",
      "PORT",
      "NEXT_PUBLIC_API_URL",
      "NEXTAUTH_SECRET"
    ],
    "optional": [
      "NEXT_PUBLIC_GA_ID",
      "NEXT_PUBLIC_SENTRY_DSN"
    ]
  },

  "dependencies": {
    "database": false,
    "redis": false,
    "mongodb": false,
    "external_apis": ["bff.iaterradois.com"]
  },

  "scaling": {
    "min_replicas": 1,
    "max_replicas": 3,
    "cpu_limit": "500m",
    "memory_limit": "512Mi"
  },

  "domains": ["jorgeforbes.iaterradois.com"],

  "deployment": {
    "strategy": "blue-green",
    "health_check_timeout": 60,
    "rollback_on_failure": true
  }
}
```

## 🐳 Dockerfile (OBRIGATÓRIO)

Exemplo para aplicação Next.js:

```dockerfile
FROM node:18-alpine AS base

# Instalar dependências apenas quando necessário
FROM base AS deps
WORKDIR /app
COPY package.json package-lock.json* ./
RUN npm ci

# Build da aplicação
FROM base AS builder
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .

# Compilar aplicação
RUN npm run build

# Imagem de produção
FROM base AS runner
WORKDIR /app

ENV NODE_ENV production

# Criar usuário não-root
RUN addgroup --system --gid 1001 nodejs
RUN adduser --system --uid 1001 nextjs

# Copiar arquivos necessários
COPY --from=builder /app/public ./public
COPY --from=builder --chown=nextjs:nodejs /app/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /app/.next/static ./.next/static

USER nextjs

EXPOSE 3000
ENV PORT 3000
ENV HOSTNAME "0.0.0.0"

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
  CMD curl -f http://localhost:3000/healthz || exit 1

CMD ["node", "server.js"]
```

## 🏥 Health Check Script (OBRIGATÓRIO)

Crie um arquivo `healthcheck.js` ou integre no seu app:

```javascript
// healthcheck.js - Para apps Node.js/Next.js
const http = require('http');

const options = {
  hostname: 'localhost',
  port: process.env.PORT || 3000,
  path: '/healthz',
  method: 'GET',
  timeout: 5000
};

const req = http.request(options, (res) => {
  if (res.statusCode === 200) {
    process.exit(0);
  } else {
    process.exit(1);
  }
});

req.on('error', () => {
  process.exit(1);
});

req.on('timeout', () => {
  req.abort();
  process.exit(1);
});

req.end();
```

E no seu app, adicione as rotas de health:

```javascript
// No seu app Next.js - pages/api/healthz.js
export default function handler(req, res) {
  res.status(200).json({
    status: 'healthy',
    timestamp: new Date().toISOString(),
    service: 'jorgeforbes-frontend'
  });
}

// pages/api/readyz.js
export default function handler(req, res) {
  // Verificar dependências críticas aqui
  // Ex: conexão com banco, APIs externas, etc.

  res.status(200).json({
    status: 'ready',
    timestamp: new Date().toISOString()
  });
}
```

## 📦 Package.json Requirements

```json
{
  "name": "jorgeforbes-frontend",
  "version": "1.0.0",
  "scripts": {
    "dev": "next dev",
    "build": "next build",
    "start": "next start",
    "health": "node healthcheck.js"
  },
  "dependencies": {
    "next": "^14.0.0",
    "react": "^18.0.0",
    "react-dom": "^18.0.0"
  }
}
```

## 🔐 Variáveis de Ambiente

O arquivo `.env.example` deve listar todas as variáveis necessárias:

```bash
# .env.example
NODE_ENV=production
PORT=3000
NEXT_PUBLIC_API_URL=https://bff.iaterradois.com
NEXT_PUBLIC_ENV=production
NEXTAUTH_URL=https://jorgeforbes.iaterradois.com
NEXTAUTH_SECRET=your-secret-here
NEXT_PUBLIC_PERSONA=jorgeforbes
NEXT_PUBLIC_AVATAR_NAME="Jorge Forbes"
NEXT_PUBLIC_THEME_COLOR="#1a365d"
```

## 🚀 Como o Orquestrador Usa Estes Arquivos

1. **Clone do Repositório**: Baixa o código fonte
2. **Leitura do terra.json**: Entende como configurar o serviço
3. **Build da Imagem**: Usa o Dockerfile para criar o container
4. **Geração de .env**: Cria variáveis de ambiente baseado nos templates
5. **Deploy**: Sobe o container com health checks
6. **Configuração Nginx**: Cria proxy reverso com TLS
7. **Verificação**: Testa endpoints /healthz e /readyz

## ✅ Checklist de Preparação

- [ ] Repository tem `terra.json` configurado
- [ ] `Dockerfile` otimizado e funcional
- [ ] Health check endpoints implementados (`/healthz`, `/readyz`)
- [ ] Script `healthcheck.js` ou equivalente
- [ ] `.env.example` com todas as variáveis
- [ ] `.dockerignore` configurado
- [ ] Build process testado localmente
- [ ] Documentação no README.md

## 🎯 Exemplo de Comando para IA

Após preparar o repositório conforme este guia, a IA pode usar:

```bash
# Via CLI do Terra Orchestrator
python src/cli.py provision jorgeforbes.iaterradois.com frontend \
  --version main \
  --repository https://github.com/seu-user/jorgeforbes-frontend.git
```

Ou via API:

```json
{
  "host": "jorgeforbes.iaterradois.com",
  "service": "frontend",
  "version": "main",
  "repository": {
    "url": "https://github.com/seu-user/jorgeforbes-frontend.git",
    "branch": "main",
    "build_context": "."
  }
}
```