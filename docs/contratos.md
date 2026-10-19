# Contratos de API

## Estado

**Sin contratos acordados.** El único endpoint es `GET /health`
(`{"status": "ok"}`), que solo indica que el proceso responde.

## Formato de errores vigente

Se usa el formato por defecto de FastAPI, sin envoltorio propio:

- Errores HTTP: `{"detail": "<mensaje>"}` con el código correspondiente.
- Validación: `422` con `{"detail": [ ... ]}` (formato de Pydantic).
- Errores no controlados: `500` con `{"detail": "Internal Server Error"}`. La
  traza se registra en el log del servidor y nunca se envía al cliente.

Cambiar este formato es un cambio de contrato: se acuerda con los clientes y
se documenta aquí.

## Cómo se documenta un contrato

- Cada contrato acordado se describe aquí (o en `docs/contratos/<recurso>.md`
  si crece): ruta, método, rol autorizado, entrada, salida, errores e
  idempotencia.
- El OpenAPI generado (`/openapi.json` en desarrollo) debe coincidir con lo
  documentado. Los esquemas Pydantic de `api/` son la implementación del
  contrato.
- Los clientes web y móvil están en otros repositorios. Un cambio
  incompatible requiere un aviso y una versión.

La skill `.agents/skills/endpoints-api/` detalla el procedimiento.
