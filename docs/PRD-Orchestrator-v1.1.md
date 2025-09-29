# PRD — Agente Orquestrador de Ambientes por Subdomínio (TerraDois) — v1.1

## 0) Declaração **mandatória** (containers + roteamento que DEVEM ser criados)

O orquestrador **cria, configura, atualiza e mantém** os **containers Docker** e os **vhosts Nginx + TLS** para os seguintes domínios/subdomínios (inclui redirect 301 quando aplicável):

1. **iaterradois.com → frontend**

   * `server_name iaterradois.com` (apex) serve o **container `frontend`**.
   * **www redirect**: `www.iaterradois.com` → **301** para `https://iaterradois.com/` (ou para `https://jorgeforbes.iaterradois.com/`, se preferir).

2. **bff.iaterradois.com → bff**

   * `server_name bff.iaterradois.com` proxya para o **container `bff`**.

3. **agent.iaterradois.com → agent**

   * `server_name agent.iaterradois.com` proxya para o **container `agent`**.

4. **voice.iaterradois.com → voice**

   * `server_name voice.iaterradois.com` proxya para o **container `voice`**.

5. **jorgeforbes.iaterradois.com → frontend (rota/SPA de avatares/voz específica "jorgeforbes")**

   * `server_name jorgeforbes.iaterradois.com` proxya para **container `frontend`** (path/rota dedicada, ex.: `/jorgeforbes`).

6. **avatar.iaterradois.com → frontend (UI específica de avatar LiveKit/VAPI)**

   * `server_name avatar.iaterradois.com` proxya para **container `frontend`** (path/rota dedicada, ex.: `/avatar`).

> Observação: trocamos **avatars → avatar** conforme pedido.
> Todos os hosts acima devem possuir **TLS Let's Encrypt**, **HTTP/2**, **gzip**, headers de segurança e **health endpoints** acessíveis.

---

## 1) Objetivo

Automatizar, ponta a ponta, o **provisionamento**, **deploy**, **atualização**, **rollback**, **(des)ativação** e **desprovisionamento** dos ambientes listados acima, com **segurança, observabilidade e idempotência**, a partir do **subdomínio** informado.

---

## 2) Escopo

### 2.1 Em escopo (v1.1)

* Criação e manutenção de:

  * **Vhosts Nginx** por domínio/subdomínio com TLS (HTTP-01; opcional DNS-01/wildcard).
  * **Containers Docker**: `frontend`, `bff`, `agent`, `voice`.
  * **Compose override** e `.env` por serviço/host (inclui chaves Portkey, URIs do Mongo, JWT, CORS).
  * **Redirects 301** necessários (`www → apex` e outros que forem definidos).
  * **Health checks**: `/healthz` (interno) e `/readyz` (via Nginx/TLS).
  * **Mongo** (quando requerido): índices e **TTL** idempotentes para `messages`.
  * **Observabilidade**: headers de correlação e logs estruturados.
* Ciclo de vida: `provision → deploy → verify → [enable|disable] → update → rollback → deprovision`.

### 2.2 Fora de escopo (v1.1)

* Multi-servidor/Kubernetes (planejado v2).
* Painel Web completo (v1.1 entrega API/CLI; dashboard simples opcional).

---

## 3) Entradas e Saídas

### 3.1 Payload de provisionamento

```json
{
  "host": "bff.iaterradois.com",
  "service": "bff|agent|voice|frontend",
  "version": "v1.0.3",
  "ports": { "internal": 3001 },
  "env_overrides": {
    "JWT_SECRET": "auto",
    "CORS_ORIGINS": ["https://iaterradois.com","https://jorgeforbes.iaterradois.com"]
  },
  "tls": { "mode": "auto", "challenge": "http-01", "wildcard": false },
  "db": { "needs_mongo": true, "database": "terra", "apply_indexes": true },
  "observability": { "portkey": true, "extra_headers": { "x-service": "bff" } },
  "zero_downtime": true,
  "dry_run": false
}
```

### 3.2 Saídas

* `job_id`, status (`PENDING|RUNNING|SUCCEEDED|FAILED`) e artefatos (paths gerados, cert, container ids, URLs de health/logs).

---

## 4) Requisitos Funcionais

**RF-1 — DNS/host check.** Confirma que `host` aponta para o IP do servidor; permite `--force`.
**RF-2 — Nginx templating.** Gera blocos com `server_name`, proxy para `INTERNAL_PORT`, gzip, HTTP/2, headers de segurança e `X-Request-ID`.
**RF-3 — TLS.** Emite/renova certificados Let's Encrypt; agenda renovação automática; suporta wildcard via DNS-01 (opcional).
**RF-4 — Containers.** `compose pull/build` e `up -d` do **serviço mapeado** ao host (ver Seção 0).
**RF-5 — .env & segredos.** Gera/injeta `.env` (Portkey, Mongo, JWT, CORS). Segredos podem ser `auto`.
**RF-6 — Health & verify.** Valida `/healthz` (porta interna) e `/readyz` (via HTTPS/Nginx).
**RF-7 — Mongo (quando aplicável).** Aplica índices/TTL idempotentes:

* `messages`: `{conversation_id, agent_id, created_at, active}` e `TTL` em `expires_at`.
  **RF-8 — Operações.** `enable/disable`, `update` (com **blue/green** se `zero_downtime:true`), `rollback`, `rotate-secrets`, `deprovision`.
  **RF-9 — Redirects.**
* `www.iaterradois.com → 301 → https://iaterradois.com/` (ou outro alvo definido).
* Outros redirects definidos futuramente (mapeamento declarativo).
  **RF-10 — Observabilidade.** Anexa `X-Request-ID`, `X-Host`, `X-Service`; logs JSON; métricas básicas.

---

## 5) Requisitos Não-Funcionais

* **Idempotência** (repetir não cria lixo); **SLO**: provisionamento p95 ≤ 3 min (HTTP-01).
* **Segurança**: `.env` e segredos com `600` (`root:root`); API do orquestrador com **JWT** + allow-list de IP.
* **Auditoria**: `who/what/when/params/result` em log imutável.
* **Compatibilidade**: Ubuntu 24.04, Docker Engine, Nginx stable, Certbot.

---

## 6) Arquitetura do Orquestrador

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

**State store**: SQLite (ou coleção `orchestrator_jobs` no Mongo).
**Templates**: `nginx.tmpl`, `.env.tmpl`, `compose.override.tmpl` por serviço.

---

## 7) Mapeamento Host → Serviço (fonte única de verdade)

| Host                          | Serviço/Container | Porta interna (exemplo) | Observações                                  |
| ----------------------------- | ----------------- | ----------------------- | -------------------------------------------- |
| `iaterradois.com`             | `frontend`        | `3000`                  | Página principal (SPA).                      |
| `www.iaterradois.com`         | **redirect 301**  | —                       | Para `iaterradois.com` (ou `jorgeforbes.*`). |
| `bff.iaterradois.com`         | `bff`             | `3001`                  | API BFF.                                     |
| `agent.iaterradois.com`       | `agent`           | `3002`                  | Lógica de agentes + Portkey.                 |
| `voice.iaterradois.com`       | `voice`           | `3003`                  | Sessões VAPI/WebRTC; transcripts.            |
| `jorgeforbes.iaterradois.com` | `frontend`        | `3000`                  | UI/rotas específicas "Jorge Forbes".         |
| `avatar.iaterradois.com`      | `frontend`        | `3000`                  | UI dedicada de avatar (LiveKit/VAPI).        |

> Se futuramente quisermos **separar fisicamente** `jorgeforbes`/`avatar` em outro container (ex.: `frontend-avatars`), o mapeamento acima é simplesmente alterado no orquestrador sem mudar DNS.

---

## 8) Contratos de API do Orquestrador (REST)

* `POST /v1/provision` → cria host (Nginx+TLS), `.env`, **container** e health.
* `POST /v1/deploy` → sobe nova `image:tag` (blue/green opcional).
* `POST /v1/enable` / `POST /v1/disable` → liga/desliga vhost mantendo container.
* `POST /v1/rollback` → retorna à última versão saudável.
* `POST /v1/rotate-secrets` → gira segredos e reinicia serviço.
* `POST /v1/deprovision` → remove vhost e para container (opção `--purge` remove volumes).
* `GET /v1/jobs/:id` → status/logs; `GET /v1/health` → saúde do orquestrador.

---

## 9) Templates (resumo)

### 9.1 Nginx (gerado por host)

```
server {
  listen 80;
  server_name ${HOST};
  location /.well-known/acme-challenge/ { root /var/www/certbot; }
  location / { return 301 https://$host$request_uri; }  # para HTTPS
}
server {
  listen 443 ssl http2;
  server_name ${HOST};

  ssl_certificate     /etc/letsencrypt/live/${HOST}/fullchain.pem;
  ssl_certificate_key /etc/letsencrypt/live/${HOST}/privkey.pem;

  add_header X-Host ${HOST} always;
  add_header X-Service ${SERVICE} always;

  location / {
    proxy_set_header X-Request-ID $request_id;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_pass http://127.0.0.1:${INTERNAL_PORT};
  }
}
```

### 9.2 `.env` (exemplo BFF)

```
NODE_ENV=production
PORT=3001
MONGODB_URI=mongodb://mongo:27017/terra?replicaSet=rs0
JWT_SECRET=${AUTO}
CORS_ORIGINS=${CORS_LIST}
PORTKEY_API_KEY=${SECRET}
PORTKEY_BASE_URL=https://api.portkey.ai/v1
```

### 9.3 `docker-compose.override.yml` (por serviço)

```yaml
services:
  ${SERVICE}:
    image: terra/${SERVICE}:${VERSION}
    env_file: /opt/terra/${SERVICE}/.env
    restart: unless-stopped
    deploy:
      resources:
        limits: { cpus: '0.75', memory: 512M }
```

---

## 10) Fluxos Principais (exemplos)

**F1 — Provisionar `bff.iaterradois.com` → `bff`**
DNS ok → render `.env` → compose `bff` `up -d` → Nginx + TLS → `/healthz` & `/readyz` → índices/TTL (se marcado) → `SUCCEEDED`.

**F2 — Provisionar `iaterradois.com` (apex) → `frontend`**
Cria vhost apex + redirect de `www` → sobe `frontend` → TLS → health → `SUCCEEDED`.

**F3 — Update `agent.iaterradois.com` (blue/green)**
Sobe `agent-vNext` em porta livre → smoke test via Nginx → switch upstream → derruba `vCurrent`.

---

## 11) Critérios de Aceite

* Todos os hosts da Seção 0 **ativos** com TLS válido e proxy para seus containers correspondentes.
* `www` redireciona corretamente.
* `GET https://<host>/readyz` retorna **200** (todos).
* `provision/update/enable/disable/rollback/deprovision` ok e idempotentes.
* Índices/TTL aplicados quando `needs_mongo:true`.
* Logs JSON com `X-Request-ID`, `X-Host`, `X-Service` e sem expor segredos.

---

## 12) Riscos & Mitigações

* **DNS sem propagação** → timeout configurável + `--force`.
* **Falha de TLS** → retry agendado; tráfego externo bloqueado até sucesso.
* **Porta ocupada** → checagem prévia + realocação automática.
* **Erro em migração Mongo** → aborta job e executa rollback.
* **Drift manual** → comando `orchestrator doctor` compara live vs templates.

---

## 13) Roadmap

* **v1.2**: multi-servidor (inventário de hosts e deploy remoto), secrets manager externo (DO/1Password).
* **v1.3**: painel web, canary releases, Helm/K8s.

---

## 14) Resumo (leigo)

O orquestrador **liga** automaticamente cada endereço do seu domínio ao **serviço certo** (ex.: `bff.iaterradois.com` → **BFF**, `agent…` → **Agent**, `voice…` → **Voice**, `iaterradois.com` → **Frontend**, `jorgeforbes…` e `avatar…` → **Frontend** com páginas específicas). Ele cria os **containers**, instala os **certificados de segurança**, faz os **testes**, registra tudo e permite **atualizar** ou **voltar** em um clique/comando — sempre igual, sem erro humano.