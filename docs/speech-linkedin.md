# Textos para LinkedIn — AI TTL

Copiá el bloque, pegalo y dejá el link del repo en el **primer comentario**. LinkedIn suele mostrar mejor un post que no lleva el link en el cuerpo.

**Repo:** `https://github.com/ghcetraro/ai-ttl`

**Imágenes:** `docs/assets/sin-ttl-vs-con-ttl.png` para el post. El flujo completo está en `docs/assets/flujo-ai-mcp-ttl.png`. No subas la pestaña API: ahí se ve el token.

---

## Post breve

```
Publiqué AI TTL.

Reclamos advisory con TTL para que varios agentes de IA no editen el mismo path a la vez. Check, claim, heartbeat y vencimiento solo.

Open source · Python · MIT

El link está en el primer comentario.

#opensource #python #ai #devops #agentes
```

Comentario:

```
https://github.com/ghcetraro/ai-ttl
```

---

## Post recomendado

```
Varios agentes en el mismo repo funcionan, hasta que dos editan el mismo path.

Un lock de git no alcanza. El trabajo es en paralelo. Y si el proceso se cae, no puede dejar el archivo tomado para siempre.

AI TTL guarda un reclamo advisory con TTL.

El agente pregunta si el ámbito está libre, lo toma, manda heartbeat mientras trabaja y lo libera al terminar. Si no hay heartbeat, el reclamo vence solo.

El check también devuelve las políticas de ese path: un requisito, una prohibición o un recordatorio.

No bloquea git ni archivos. Avisa. El panel muestra reclamos activos, historial y reglas.

Open source, Python, MIT.

Link en el primer comentario.

#opensource #python #ai #devops #platformengineering
```

Primer comentario:

```
Código, compose y cómo levantar el panel:

https://github.com/ghcetraro/ai-ttl
```

---

## Storytelling

```
Quería que dos agentes no se pisaran el mismo archivo, sin un lock que quedara trabado si uno se caía.

Eso es AI TTL. Un reclamo con TTL. Check antes de editar. Heartbeat mientras trabaja. Si nadie renueva, el ámbito queda libre.

Si corrés más de un agente sobre el mismo repo, el código está en el primer comentario.

#opensource #ai #python
```

---

## Versión técnica

```
AI TTL, open source.

Reclamos advisory: scope path | slug | project.
TTL default 600 s (60–86400), heartbeat y expire.
Check: safe, conflicts, policies.
Políticas: prohibition | requirement | reminder. Match exact | prefix | glob.
API con token. Panel Jinja. PostgreSQL.

Python 3.12 · FastAPI · MIT

#python #ai #devops
```

Comentario:

```
https://github.com/ghcetraro/ai-ttl
```

---

## Guion de video (60–90 s)

1. "Tengo varios agentes y no quiero que editen el mismo path a la vez."
2. Mostrá el dashboard o la lista de reclamos.
3. "Antes de editar, el agente pregunta. Si está libre, toma un reclamo con TTL."
4. "Mientras trabaja manda heartbeat. Si se cae, el reclamo vence solo."
5. Mostrá un check o una regla por ámbito.
6. "El código es MIT. Link en el comentario."

No muestres la pestaña API ni un token.

---

## Carrusel

| Slide | Texto |
|-------|--------|
| 1 | Varios agentes, el mismo repo |
| 2 | Dos sesiones pueden editar el mismo path |
| 3 | AI TTL: reclamo advisory con TTL |
| 4 | Check → claim → heartbeat → release |
| 5 | Si no hay heartbeat, el reclamo vence |
| 6 | El check también trae las políticas del ámbito |
| 7 | Panel: reclamos, historial, reglas |
| 8 | MIT · github.com/ghcetraro/ai-ttl |

---

## Preguntas para clavar en comentarios

- ¿Preferís un lock que bloquee o un aviso que el agente pueda ignorar?
- ¿El TTL lo pondrías en 10 minutos o más corto?
- ¿Coordinás por path, por repo o por ticket?

---

## Hashtags

Usá 5 o 6, no más de 8:

`#opensource` `#python` `#ai` `#devops` `#agentes` `#platformengineering`

---

## Antes de publicar

- [ ] El link va en el primer comentario, no solo en el post.
- [ ] La imagen no muestra la pestaña de tokens.
- [ ] No hay IPs, dominios internos ni tokens en la captura ni en el texto.
- [ ] El repo ya está en GitHub y el README se ve.
- [ ] La captura no muestra usuarios ni correos reales.
