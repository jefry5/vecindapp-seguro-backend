---
name: endpoints-api
description: Crear o modificar endpoints de la API FastAPI de VecindApp Seguro (rutas, esquemas Pydantic, permisos o códigos de error). Úsala siempre que una tarea añada, cambie o elimine una ruta en src/vecindapp/api/ o su contrato.
---

# Endpoints conforme a contratos y permisos

## Consulta primero

- `docs/contratos.md`: contratos acordados y formato de errores vigente.
- `docs/reglas-producto.md`: quién puede hacer qué y los estados de una incidencia.
- `src/vecindapp/main.py` y `src/vecindapp/api/health.py`: patrón actual.

## Precondición

Si el endpoint no tiene un contrato acordado (ruta, método, rol, entrada,
salida, errores), **no lo inventes**. Pide la definición. Mientras tanto, solo
puedes avanzar en lo que no depende del contrato.

Hoy **no existe autenticación**. Un endpoint que exponga o modifique datos de
incidencias no puede terminarse sin ella. No lo publiques "temporalmente
abierto".

## Procedimiento

1. Documenta o confirma el contrato en `docs/contratos.md`.
2. Crea `src/vecindapp/api/<recurso>.py` con un `APIRouter` y regístralo en
   `create_app()` con `app.include_router(...)`.
3. Define esquemas Pydantic de entrada y salida en el mismo módulo, hasta que
   haya una razón para separarlos. Tipa el retorno de la función con el esquema.
4. La ruta valida, comprueba el permiso **en el servidor** y delega en
   `vecindapp.services`. Sin reglas de negocio en la ruta.
5. Usa `def` para el trabajo bloqueante y `async def` solo si todo lo que
   espera es asíncrono. Nunca inferencia del modelo en la ruta.
6. Errores con `HTTPException` en el formato vigente (`{"detail": ...}`).
7. Para las decisiones de la autoridad, define la idempotencia (clave o
   restricción única), la respuesta ante un conflicto de concurrencia (por
   ejemplo, `409`) y el comportamiento ante reintentos.

## Restricciones

- El rol de negocio nunca confirma, descarta ni resuelve incidencias.
- "Entendido" registra la lectura; no cambia la decisión ni la verificación.
- Las respuestas a negocios cercanos no incluyen clips ni referencias a clips.
- No registres cuerpos de solicitud ni cabeceras de autorización.

## Pruebas

En `tests/test_<recurso>.py` con el fixture `client` o `make_settings`
(`tests/conftest.py`). Cubre, como mínimo, el caso válido, una entrada
inválida (`422`) y cada rol sin permiso (`403`/`401`). En las decisiones,
cubre también la repetición idempotente y el conflicto.

## Terminado cuando

- El contrato está en `docs/contratos.md` y coincide con `/openapi.json`.
- Las pruebas de permisos y errores pasan.
- La skill `verificacion-cambios` pasa completa.
