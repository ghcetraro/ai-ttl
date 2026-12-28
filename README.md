# AI TTL

[![License: MIT](https://img.shields.io/github/license/ghcetraro/ai-ttl)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/python-3.12+-blue.svg)](https://www.python.org/downloads/)
[![CI](https://github.com/ghcetraro/ai-ttl/actions/workflows/ci.yml/badge.svg)](https://github.com/ghcetraro/ai-ttl/actions/workflows/ci.yml)

**Reclamos advisory con TTL** para que varios agentes de IA no editen el mismo ámbito a la vez — escrito en Python.

AI TTL guarda quién está trabajando sobre un path, un slug o un proyecto. El reclamo vence solo si no hay heartbeat. Antes de editar, el agente pregunta si el ámbito está libre y qué políticas aplican.

![Sin TTL vs Con TTL](docs/assets/sin-ttl-vs-con-ttl.png)

![Flujo: agentes de IA, servidores MCP y AI TTL](docs/assets/flujo-ai-mcp-ttl.png)

---

## El problema

Cuando varios agentes (o un hub y un agente) tocan el mismo repositorio, es fácil que dos sesiones editen el mismo path. Un lock de git no alcanza: el trabajo ocurre en paralelo, a veces en máquinas distintas, y un proceso que se cae no puede dejar el archivo tomado para siempre.

## La solución

1. **Check** — el agente pregunta si el ámbito está libre y qué políticas aplican.
2. **Claim** — toma un reclamo con TTL (10 minutos de fábrica).
3. **Heartbeat** — lo renueva mientras sigue trabajando.
4. **Release** — lo libera al terminar (`completed` o `cancelled`).
5. **Vencimiento** — si no hay heartbeat, el reclamo pasa a `expired`.

El reclamo es **advisory**: avisa el conflicto. No bloquea git ni el sistema de archivos.

```mermaid
flowchart LR
    subgraph agentes [Agentes]
        A1[Agente A]
        A2[Agente B]
    end

    subgraph app [AI TTL]
        WEB[Panel]
        API[API]
        DB[(PostgreSQL)]
    end

    A1 -->|check / claim / heartbeat| API
    A2 -->|check / claim / heartbeat| API
    WEB --> API
    API --> DB
```

---

## Características

| Área | Detalle |
|------|---------|
| **Ámbitos** | `path`, `slug` o `project`. Match `exact`, `prefix` o `glob` en las políticas. |
| **TTL** | 600 s de fábrica (rango 60–86400). Editable en Reclamos → Configuración. |
| **Políticas** | `prohibition`, `requirement` o `reminder`. Severidad `info`, `warn` o `block`. Vigencia opcional. |
| **Panel** | Dashboard, reclamos (actuales e historial), reglas, actividad, tema claro/oscuro, PWA. |
| **Auth** | Login local. OpenID Connect opcional, apagado por defecto. |
| **API** | Token `Authorization: Bearer` o `X-API-Token`. Métricas Prometheus en `/metrics`. |

---

## Limitaciones

- **No es un lock.** Un agente que no consulta puede editar igual.
- **No reemplaza un kanban.** Coordina trabajo en curso; no asigna tareas a personas.
- **El check es tan bueno como el `scope_key`.** Si cada agente nombra el path distinto, no se ven.
- **PostgreSQL es obligatorio.** No hay SQLite ni base dentro del proceso de la API.

---

## Stack

- Python 3.12, FastAPI, PostgreSQL.
- Panel Jinja2. Dos imágenes: `software/backend` (API) y `software/frontend` (panel).

---

## Arranque rápido

```bash
cp .env.example .env
# Editá API_TOKEN, SESSION_SECRET y SERVICE_PASSWORD (mínimo 6 caracteres).

docker compose up --build
```

Panel: `http://localhost:8080` · API: `http://localhost:8000` · health: `GET /health`.

Usuario local de ejemplo: el de `SERVICE_USER` / `SERVICE_PASSWORD` (en el ejemplo, `admin` / `change-me`).

---

## Uso del panel

1. Dashboard: reclamos activos y políticas habilitadas.
2. **Reclamos**: actuales, historial y TTL por defecto. Retención del historial: 7 días (`CLAIM_HISTORY_RETENTION_DAYS`).
3. **Reglas**: crear, editar o borrar políticas por ámbito.
4. **Configuración**: apariencia, API, backup JSON, instalar PWA, usuarios (admin).

---

## API para agentes

| Paso | Endpoint |
|------|----------|
| Antes de editar | `GET /api/v1/agent-work/check?path=<path>&owner_id=<id>` |
| Al empezar | `POST /api/v1/agent-work/claims` (`scope_key`, `owner_id`, `ttl_seconds`) |
| Mientras trabaja | `POST /api/v1/agent-work/claims/{id}/heartbeat` |
| Al terminar | `POST /api/v1/agent-work/claims/{id}/release` |
| Políticas | `GET/POST /api/v1/policies`, `PATCH/DELETE /api/v1/policies/{id}` |

`GET /api/v1/agent-work/check` devuelve `safe`, `conflicts` y `policies`.

Ejemplo:

```bash
curl -s -H "Authorization: Bearer change-me-token" \
  "http://localhost:8000/api/v1/agent-work/check?path=apps/mi-servicio&owner_id=agente-1"
```

---

## Configuración

| Variable | Default en este repo | Para qué |
|----------|----------------------|----------|
| `API_TOKEN` | `change-me-token` | Token de la API |
| `DATABASE_URL` | Postgres del compose | Conexión de la API |
| `SESSION_SECRET` | `change-me-session` | Firma de la cookie del panel |
| `SERVICE_USER` / `SERVICE_PASSWORD` | `admin` / `change-me` | Login local |
| `OIDC_ENABLED` | `false` | OpenID Connect |
| `CLAIM_HISTORY_RETENTION_DAYS` | `7` | Días que se guarda el historial |
| `LOG_LEVEL` | `info` | `debug`, `info`, `warning`, `error` |

Ejemplo de variables para un despliegue propio: [helm/values.example.yaml](helm/values.example.yaml).

---

## Endpoints

| Ruta | Auth | Descripción |
|------|------|-------------|
| `GET /health` | no | Salud, web y API |
| `GET /metrics` | no | Prometheus, solo API |
| `GET /api/v1/agent-work/check` | token | Conflictos y políticas |
| `POST /api/v1/agent-work/claims` | token | Tomar reclamo |
| `GET /api/export` | token | Backup JSON |

---

## Documentación

- [Presentación](docs/PRESENTACION.md)
- [Textos para LinkedIn](docs/speech-linkedin.md)
- [Changelog](CHANGELOG.md)
- [Contribuir](CONTRIBUTING.md)
- [Seguridad](SECURITY.md)

---

## Seguridad

Cambiá los `change-me` antes de exponer el panel. El token de la API abre reclamos, políticas y usuarios. Ver [SECURITY.md](SECURITY.md).

---

## Licencia

[MIT](LICENSE) — Copyright (c) 2026 Gabriel Cetraro

---

## Autor

Proyecto open source de **Gabriel Cetraro** — automatización de infraestructura y agentes.

Si te resulta útil, una estrella en GitHub ayuda a que se vea.
