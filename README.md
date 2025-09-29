# Terra Orchestrator

Agente Orquestrador de Ambientes por Subdomínio para TerraDois - Sistema automatizado para provisionamento, deploy, e gerenciamento de serviços com containers Docker, configurações Nginx e certificados TLS.

## 🚀 Características

- **Provisionamento Automático**: Setup completo de serviços com DNS, TLS, Docker e Nginx
- **Deploy Zero-Downtime**: Blue-green deployments automáticos
- **Gerenciamento de Segredos**: Sistema seguro para chaves, tokens e senhas
- **Health Monitoring**: Verificação contínua de saúde dos serviços
- **API REST**: Interface completa para todas as operações
- **CLI Avançado**: Ferramenta de linha de comando rica e intuitiva
- **Observabilidade**: Logs estruturados, métricas e auditoria

## 🏗️ Arquitetura

```
[CLI/Admin UI] → [API Orchestrator]
                      │
                      ├─ DNS Validator
                      ├─ Nginx Templater + TLS Manager (Certbot)
                      ├─ Secrets/.env Generator
                      ├─ Compose Driver (pull/build/up, blue/green)
                      ├─ Health Verifier (/healthz, /readyz)
                      └─ Mongo Migrator (indexes/TTL)
```

## 🌐 Mapeamento de Serviços

| Host                          | Serviço/Container | Porta | Observações                     |
| ----------------------------- | ----------------- | ----- | ------------------------------- |
| `iaterradois.com`             | `frontend`        | 3000  | Página principal (SPA)          |
| `www.iaterradois.com`         | **redirect 301**  | —     | Para `iaterradois.com`          |
| `bff.iaterradois.com`         | `bff`             | 3001  | API BFF                         |
| `agent.iaterradois.com`       | `agent`           | 3002  | Lógica de agentes + Portkey     |
| `voice.iaterradois.com`       | `voice`           | 3003  | Sessões VAPI/WebRTC             |
| `jorgeforbes.iaterradois.com` | `frontend`        | 3000  | UI/rotas específicas            |
| `avatar.iaterradois.com`      | `frontend`        | 3000  | UI dedicada de avatar           |

## 📋 Pré-requisitos

- **Python 3.11+**
- **Docker & Docker Compose**
- **Nginx** (para proxy reverso)
- **Certbot** (para certificados SSL)
- **MongoDB** (opcional, para alguns serviços)

## 🔧 Instalação

### 1. Clone e Configure

```bash
git clone <repository-url> /opt/orchestrator
cd /opt/orchestrator

# Instale dependências
pip install -r requirements.txt

# Configure o ambiente
cp .env.example .env
# Edite .env com suas configurações
```

### 2. Configuração do Ambiente

```bash
# Crie diretórios necessários
sudo mkdir -p /opt/terra /etc/nginx/sites-{available,enabled} /var/www/certbot

# Configure permissões
sudo chown -R $USER:$USER /opt/orchestrator
sudo chmod +x src/cli.py
```

### 3. Configuração Inicial

```bash
# Configure o CLI
python src/cli.py config --base-url http://localhost:8000

# Inicie o serviço
python -m uvicorn src.main:app --reload
```

## 🐳 Desenvolvimento com Docker

```bash
# Desenvolvimento completo
docker-compose up -d

# Apenas orquestrador
docker-compose up orchestrator

# Logs
docker-compose logs -f orchestrator
```

## 🎯 Uso Básico

### Via CLI

```bash
# Provisionar novo serviço
python src/cli.py provision bff.iaterradois.com bff --version v1.0.0

# Deploy nova versão
python src/cli.py deploy bff.iaterradois.com v1.0.1

# Verificar status
python src/cli.py health
python src/cli.py jobs

# Rollback
python src/cli.py rollback bff.iaterradois.com

# Rotacionar segredos
python src/cli.py secrets bff.iaterradois.com

# Desprovisionamento
python src/cli.py deprovision bff.iaterradois.com --purge
```

### Via API

```bash
# Health check
curl http://localhost:8000/v1/health

# Provisionar serviço
curl -X POST http://localhost:8000/v1/provision \
  -H "Content-Type: application/json" \
  -d '{
    "host": "bff.iaterradois.com",
    "service": "bff",
    "version": "v1.0.0"
  }'
```

## 📝 Operações Principais

### 1. Provisionamento

```bash
# Provisiona serviço completo
python src/cli.py provision <host> <service> [options]

# Exemplo:
python src/cli.py provision agent.iaterradois.com agent \
  --version v1.2.0 \
  --port 3002
```

**O que acontece:**
- ✅ Validação DNS
- 🔐 Geração de segredos
- 📄 Criação de .env
- 🐳 Setup do container Docker
- 🌐 Configuração Nginx + TLS
- 🏥 Health checks
- 💾 Setup MongoDB (se necessário)

### 2. Deploy

```bash
# Deploy com zero downtime
python src/cli.py deploy <host> <version>

# Exemplo:
python src/cli.py deploy bff.iaterradois.com v1.3.0
```

### 3. Operações de Controle

```bash
# Habilitar/Desabilitar
python src/cli.py enable <host>
python src/cli.py disable <host> --reason "maintenance"

# Rollback
python src/cli.py rollback <host> [--version <specific-version>]

# Rotação de segredos
python src/cli.py secrets <host> [--secret-names JWT_SECRET,API_KEY]
```

## 🔐 Gerenciamento de Segredos

O sistema gerencia automaticamente:

- **JWT Secrets** - Para autenticação
- **API Keys** - Para integração entre serviços
- **Database Passwords** - Para conexões
- **Service Tokens** - Para Portkey, VAPI, etc.

```bash
# Listar segredos
python src/cli.py secrets <host> --list

# Rotacionar segredos específicos
python src/cli.py secrets <host> --secret-names JWT_SECRET,API_KEY
```

## 📊 Monitoramento

### Health Checks

```bash
# Status geral
python src/cli.py health

# Jobs em execução
python src/cli.py jobs

# Logs de job específico
python src/cli.py job <job-id> --logs
```

### Logs

- **Aplicação**: `/opt/orchestrator/logs/`
- **Nginx**: `/var/log/nginx/`
- **Containers**: `docker logs <container>`

## 🧪 Testes

```bash
# Testes unitários
pytest tests/unit/

# Testes de integração
pytest tests/integration/

# Testes completos
pytest tests/ -v --cov=src
```

## 🔧 Configuração Avançada

### Variáveis de Ambiente

```bash
# API
API_HOST=0.0.0.0
API_PORT=8000
API_JWT_SECRET=your-secret

# Database
DATABASE_URL=sqlite+aiosqlite:///./orchestrator.db
MONGODB_URI=mongodb://localhost:27017/terra

# Paths
NGINX_SITES_PATH=/etc/nginx/sites-available
LETSENCRYPT_EMAIL=admin@iaterradois.com

# Docker
DOCKER_REGISTRY=terra
DOCKER_NETWORK=terra_network
```

### Service Mapping

Edite `src/config.py` para adicionar novos hosts:

```python
service_mapping = {
    "novo.iaterradois.com": {
        "service": "novo-servico",
        "port": 3004,
        "type": "subdomain"
    }
}
```

## 🚨 Troubleshooting

### Problemas Comuns

**1. Falha na validação DNS**
```bash
# Forçar provisionamento
python src/cli.py provision <host> <service> --force
```

**2. Certificado TLS falhou**
```bash
# Verificar configuração Certbot
sudo certbot certificates
```

**3. Container não inicia**
```bash
# Verificar logs
docker logs <container-name>

# Health check manual
curl http://localhost:<port>/healthz
```

**4. Nginx falha ao recarregar**
```bash
# Testar configuração
sudo nginx -t

# Verificar sites habilitados
ls -la /etc/nginx/sites-enabled/
```

## 🤝 Contribuição

1. Fork o projeto
2. Crie uma branch para sua feature (`git checkout -b feature/AmazingFeature`)
3. Commit suas mudanças (`git commit -m 'Add some AmazingFeature'`)
4. Push para a branch (`git push origin feature/AmazingFeature`)
5. Abra um Pull Request

## 📄 Licença

Este projeto está licenciado sob a Licença MIT - veja o arquivo [LICENSE](LICENSE) para detalhes.

## 🆘 Suporte

- **Documentação**: [Docs](docs/)
- **Issues**: [GitHub Issues](https://github.com/terra/orchestrator/issues)
- **Email**: admin@iaterradois.com