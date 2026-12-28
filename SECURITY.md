# Seguridad

## Qué puede hacer este proceso

AI TTL **no bloquea** git ni archivos. Un reclamo es advisory: avisa que otro agente está en ese ámbito. Quien no consulta puede pisar trabajo ajeno.

La API, con un token válido, puede crear y liberar reclamos, cambiar políticas, usuarios y tokens.

## Secretos

No subas al repositorio:

- `API_TOKEN`, `SESSION_SECRET`, `OIDC_CLIENT_SECRET`, `DATABASE_URL`;
- `.env` con valores reales;
- capturas de la pestaña API (ahí se ve el token de fábrica).

Los ejemplos de este repo usan `change-me`. Cambialos antes de exponer el panel.

## Superficie

- `GET /health` y `GET /metrics` no piden autenticación.
- El resto de la API espera `Authorization: Bearer` o `X-API-Token`.
- El panel tiene login local. OpenID es opcional y viene apagado.
- No publiques el panel en Internet sin TLS y sin un token distinto del ejemplo.

## Reporte

Si encontrás un problema de seguridad, abrí un [advisory privado](https://github.com/ghcetraro/ai-ttl/security/advisories/new) o escribile al mantenedor. No abras un issue público con el detalle explotable.
