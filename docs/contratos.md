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

## Cámaras transmitidas desde la app (ME-65)

Rol: titular del negocio. Prefijo `/api/v1/businesses/{business_id}`.

- `POST /cameras` (CTX-REGISTER-CAMERA): `device_id` es opcional. Sin él, la
  cámara se asigna al equipo `Este dispositivo (app)` del negocio (se crea la
  primera vez). Nuevo campo opcional `connection`:
  `{host, port, path?, username?}`. **La contraseña nunca se envía**: queda
  en el dispositivo. Idempotente con `Idempotency-Key`.
- `PATCH /cameras/{camera_id}/transmission` (CTX-CAMERA-TRANSMISSION):
  `{"transmission_status": "active" | "paused"}`. Repetirlo no cambia nada.
  `404 CAMERA_NOT_FOUND` si la cámara no es del negocio.
- `CameraOut` añade `connection` (o `null`) y `transmission_status`.
- Pausar solo registra la decisión del negocio. El envío real de video desde
  la app todavía no existe: no se presenta como funcional.
- Pruebas: con `VECINDAPP_SIMULATE_APP_TRANSMISSION=true`, la cámara de la app
  queda `monitored` (y su equipo `online`) mientras no esté pausada. Por defecto
  `false`: sin transmisor real queda `unknown`.
