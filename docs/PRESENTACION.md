# Presentación — AI TTL

Texto corto, slide por slide.

## 1. Título

**AI TTL**

Reclamos advisory con TTL. Varios agentes, el mismo repo, sin pisarse el path.

## 2. El problema

![Sin TTL vs Con TTL](assets/sin-ttl-vs-con-ttl.png)

Dos agentes pueden editar el mismo archivo a la vez. Un lock eterno deja el path tomado si el proceso se cae. Un kanban no dice quién está adentro ahora.

## 3. La idea

![Flujo AI TTL](assets/flujo-ai-mcp-ttl.png)

Un reclamo con vencimiento. El agente pregunta por MCP, toma el ámbito, manda heartbeat y libera al terminar. Si se cae, el TTL lo suelta.

## 4. El check

`GET /api/v1/agent-work/check` devuelve si el ámbito está libre, quién lo tiene y qué políticas aplican.

## 5. Políticas

Por path, slug o proyecto. Pueden ser un requisito, una prohibición o un recordatorio. El check las entrega junto con los conflictos.

## 6. El panel

Dashboard, reclamos actuales, historial y reglas. Tema claro u oscuro. Login local; OpenID opcional.

## 7. Cómo probarlo

```bash
cp .env.example .env
docker compose up --build
```

`http://localhost:8080`. Usuario de ejemplo: `admin` / `change-me`.

## 8. Cierre

Open source, MIT, Python 3.12.

Repo: https://github.com/ghcetraro/ai-ttl
