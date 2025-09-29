# Guia de Integração de Código Existente - Jorge Forbes

## 🎯 Objetivo
Integrar o código existente do `jorgeforbes.iaterradois.com` ao sistema Terra Orchestrator, adaptando-o para funcionar como um container gerenciado.

## 📁 Estrutura de Diretórios do Servidor

O código deve ser organizado na seguinte estrutura:

```
/opt/terra/
├── frontend/                          # Diretório principal do serviço
│   ├── jorgeforbes/                   # Código específico Jorge Forbes
│   │   ├── Dockerfile                 # Container definition
│   │   ├── docker-compose.override.yml
│   │   ├── .env                       # Gerado pelo orchestrator
│   │   ├── src/                       # Código fonte da aplicação
│   │   ├── public/                    # Assets estáticos
│   │   ├── package.json               # Dependências Node.js
│   │   └── ...                        # Resto do código
│   └── .env                           # Env global do frontend
├── bff/                               # Para futura referência
├── agent/                             # Para futura referência
└── voice/                             # Para futura referência
```

## 🤖 Instruções Detalhadas para a IA

### **PASSO 1: Preparação do Ambiente**

```bash
# 1.1 - Criar estrutura de diretórios
sudo mkdir -p /opt/terra/frontend/jorgeforbes
sudo chown -R $USER:$USER /opt/terra

# 1.2 - Navegue para o diretório
cd /opt/terra/frontend/jorgeforbes

# 1.3 - Clone seu repositório GitHub aqui
git clone <SEU-REPOSITORIO-URL> .
```

### **PASSO 2: Adaptação do Código**

Analise o código existente e crie os seguintes arquivos obrigatórios:

#### **2.1 - Criar terra.json**
```json
{
  "name": "jorgeforbes-frontend",
  "version": "1.0.0",
  "type": "frontend",
  "description": "Frontend Jorge Forbes - Proxy Reverso Existente",

  "build": {
    "dockerfile": "Dockerfile",
    "context": ".",
    "target": "production"
  },

  "runtime": {
    "port": 3000,
    "health_endpoint": "/health",
    "readiness_endpoint": "/ready",
    "startup_time": 30
  },

  "environment": {
    "required": [
      "NODE_ENV",
      "PORT",
      "TARGET_HOST"
    ],
    "optional": [
      "PROXY_TIMEOUT",
      "CORS_ORIGINS"
    ]
  },

  "proxy": {
    "type": "reverse_proxy",
    "target_detection": "auto",
    "preserve_host": true,
    "add_headers": {
      "X-Forwarded-Host": "jorgeforbes.iaterradois.com",
      "X-Service": "jorgeforbes-frontend"
    }
  },

  "domains": ["jorgeforbes.iaterradois.com"],

  "deployment": {
    "strategy": "blue-green",
    "health_check_timeout": 60,
    "rollback_on_failure": true
  }
}
```

#### **2.2 - Analisar o Código Atual**

Identifique no código existente:

1. **Qual tecnologia está usando?** (Node.js, Python, Go, etc.)
2. **Qual porta está configurada?** (geralmente 3000, 8000, 80)
3. **Como funciona o proxy reverso atual?**
4. **Quais dependências tem?**

#### **2.3 - Criar Dockerfile Adaptado**

**Se for Node.js:**
```dockerfile
# Use a imagem base apropriada
FROM node:18-alpine

WORKDIR /app

# Copiar package.json (se existir)
COPY package*.json ./

# Instalar dependências (se houver)
RUN npm ci --only=production || echo "No package.json found"

# Copiar todo o código
COPY . .

# Criar usuário não-root
RUN addgroup -g 1001 -S nodejs
RUN adduser -S nodejs -u 1001

# Dar permissões necessárias
RUN chown -R nodejs:nodejs /app
USER nodejs

# Expor a porta
EXPOSE 3000

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
  CMD curl -f http://localhost:3000/health || wget -q --spider http://localhost:3000/health || exit 1

# Comando para iniciar (adapte conforme seu código)
CMD ["node", "index.js"]
```

**Se for Python:**
```dockerfile
FROM python:3.11-slim

WORKDIR /app

# Instalar dependências do sistema se necessário
RUN apt-get update && apt-get install -y curl && rm -rf /var/lib/apt/lists/*

# Copiar requirements se existir
COPY requirements.txt* ./
RUN pip install -r requirements.txt || echo "No requirements.txt found"

# Copiar código
COPY . .

# Usuário não-root
RUN useradd -m -u 1001 appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 3000

HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
  CMD curl -f http://localhost:3000/health || exit 1

CMD ["python", "app.py"]
```

#### **2.4 - Adicionar Endpoints de Health**

**Para Node.js - adicione no seu código principal:**
```javascript
// Health check endpoints (adicione estas rotas)
app.get('/health', (req, res) => {
  res.status(200).json({
    status: 'healthy',
    service: 'jorgeforbes-frontend',
    timestamp: new Date().toISOString()
  });
});

app.get('/ready', (req, res) => {
  // Verificar se serviços dependentes estão acessíveis
  res.status(200).json({
    status: 'ready',
    service: 'jorgeforbes-frontend',
    timestamp: new Date().toISOString()
  });
});
```

**Para Python/Flask:**
```python
@app.route('/health')
def health():
    return {
        'status': 'healthy',
        'service': 'jorgeforbes-frontend',
        'timestamp': datetime.utcnow().isoformat()
    }

@app.route('/ready')
def ready():
    return {
        'status': 'ready',
        'service': 'jorgeforbes-frontend',
        'timestamp': datetime.utcnow().isoformat()
    }
```

### **PASSO 3: Configuração do Docker**

#### **3.1 - Criar docker-compose.override.yml**
```yaml
version: '3.8'

services:
  jorgeforbes-frontend:
    build:
      context: .
      dockerfile: Dockerfile
    container_name: jorgeforbes-frontend
    restart: unless-stopped

    environment:
      - NODE_ENV=production
      - PORT=3000
      - TARGET_HOST=jorgeforbes.iaterradois.com

    ports:
      - "3000:3000"

    networks:
      - terra_network

    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:3000/health"]
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 40s

    labels:
      - "orchestrator.managed=true"
      - "orchestrator.service=frontend"
      - "orchestrator.host=jorgeforbes.iaterradois.com"

networks:
  terra_network:
    external: true
```

#### **3.2 - Criar .dockerignore**
```
node_modules
npm-debug.log
.git
.gitignore
README.md
.env
.nyc_output
coverage
.nyc_output
```

### **PASSO 4: Integração com o Terra Orchestrator**

#### **4.1 - Registrar no Orquestrador**

```bash
# Navegar para o orquestrador
cd /opt/orchestrator

# Provisionar o serviço
python src/cli.py provision jorgeforbes.iaterradois.com frontend \
  --version latest \
  --port 3000 \
  --force

# Verificar status
python src/cli.py health
python src/cli.py jobs
```

### **PASSO 5: Configuração Nginx (Automática)**

O orquestrador criará automaticamente:

**Arquivo: `/etc/nginx/sites-available/jorgeforbes.iaterradois.com.conf`**

```nginx
# Esta configuração será criada automaticamente pelo orquestrador
server {
    listen 80;
    server_name jorgeforbes.iaterradois.com;

    location /.well-known/acme-challenge/ {
        root /var/www/certbot;
    }

    location / {
        return 301 https://$host$request_uri;
    }
}

server {
    listen 443 ssl http2;
    server_name jorgeforbes.iaterradois.com;

    # Certificados SSL (gerados automaticamente)
    ssl_certificate /etc/letsencrypt/live/jorgeforbes.iaterradois.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/jorgeforbes.iaterradois.com/privkey.pem;

    # Headers específicos Jorge Forbes
    add_header X-Host jorgeforbes.iaterradois.com always;
    add_header X-Service frontend always;
    add_header X-Persona jorgeforbes always;

    location / {
        proxy_pass http://127.0.0.1:3000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Request-ID $request_id;
    }
}
```

### **PASSO 6: Testes e Validação**

```bash
# 6.1 - Testar build local
cd /opt/terra/frontend/jorgeforbes
docker build -t jorgeforbes-test .

# 6.2 - Testar container
docker run -p 3000:3000 --name jorgeforbes-test-run jorgeforbes-test

# 6.3 - Testar health checks
curl http://localhost:3000/health
curl http://localhost:3000/ready

# 6.4 - Verificar logs
docker logs jorgeforbes-test-run

# 6.5 - Cleanup teste
docker stop jorgeforbes-test-run
docker rm jorgeforbes-test-run
```

### **PASSO 7: Deploy via Orquestrador**

```bash
# Uma vez testado, fazer deploy oficial
cd /opt/orchestrator

# Deploy
python src/cli.py provision jorgeforbes.iaterradois.com frontend --wait

# Verificar se está funcionando
curl https://jorgeforbes.iaterradois.com/health
```

## 🚨 Adaptações Específicas por Tecnologia

### **Se o código usa Express.js:**
- Certifique-se que `app.listen(process.env.PORT || 3000)`
- Adicione middleware para headers se necessário

### **Se o código usa Next.js:**
- Configure `next.config.js` para produção
- Certifique-se do `output: 'standalone'` se necessário

### **Se o código usa Python/Flask:**
- Use `app.run(host='0.0.0.0', port=int(os.environ.get('PORT', 3000)))`

### **Se o código usa Nginx como proxy:**
- Mova a configuração nginx para dentro do container
- Configure para bind em 0.0.0.0:3000

## ✅ Checklist Final

- [ ] Código clonado em `/opt/terra/frontend/jorgeforbes/`
- [ ] `terra.json` criado e configurado
- [ ] `Dockerfile` criado e testado
- [ ] Endpoints `/health` e `/ready` implementados
- [ ] `docker-compose.override.yml` configurado
- [ ] Build local funcionando
- [ ] Health checks passando
- [ ] Deploy via orquestrador executado
- [ ] HTTPS funcionando em `jorgeforbes.iaterradois.com`

## 📞 Comandos de Troubleshooting

```bash
# Ver logs do container
docker logs $(docker ps -q --filter "label=orchestrator.host=jorgeforbes.iaterradois.com")

# Ver status do job
python src/cli.py jobs --host jorgeforbes.iaterradois.com

# Ver configuração nginx
sudo nginx -t
cat /etc/nginx/sites-available/jorgeforbes.iaterradois.com.conf

# Verificar certificado
sudo certbot certificates | grep jorgeforbes

# Health check manual
curl -k https://jorgeforbes.iaterradois.com/health
```

## 🎯 Resultado Final

Após seguir estas instruções, você terá:
- ✅ Código integrado ao sistema Terra Orchestrator
- ✅ Container gerenciado automaticamente
- ✅ HTTPS com certificado válido
- ✅ Proxy reverso via Nginx
- ✅ Health monitoring
- ✅ Deploy/rollback automático
- ✅ Logs centralizados