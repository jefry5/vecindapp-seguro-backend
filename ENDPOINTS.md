# Endpoints de la API

Referencia rápida para probar la API (Postman, curl o `/docs`). Cómo levantar
el backend: [README.md](README.md#levantar-el-backend).

## Antes de empezar

- **URL base:** `http://127.0.0.1:8000`. Todo lo funcional cuelga de `/api/v1`.
- **Importar en Postman:** *Import → Link* con
  `http://127.0.0.1:8000/openapi.json` crea la colección completa (solo con
  `VECINDAPP_ENVIRONMENT=development`).
- **Autorización:** el login y los registros devuelven un campo `session`.
  Envíalo como `Authorization: Bearer <session>` (en Postman: *Authorization →
  Bearer Token*). El rol y el ámbito salen de la sesión, nunca del cliente.
- **Roles:** `negocio` (titular de un establecimiento; el "vecino" también es
  un negocio) y `autoridad`.
- **Body:** JSON (`Content-Type: application/json`). Un campo desconocido se
  rechaza con 422.
- **`Idempotency-Key`:** cabecera con un texto único por intento (por ejemplo
  `prueba-001`). Repetir la misma clave con el mismo body devuelve la misma
  respuesta sin repetir la operación; con otro body, 409
  `IDEMPOTENCY_CONFLICT`. Obligatoria en
  decisiones y correcciones, opcional en altas y ediciones.
- **`expected_version`:** la `version` actual del recurso. Si alguien lo cambió
  antes, responde 409 `VERSION_CONFLICT`: vuelve a consultarlo.
- **Paginación:** si la respuesta trae `next_cursor`, pide la página siguiente
  con `?cursor=<next_cursor>`. `limit` admite de 1 a 100 (20 por defecto).
- **Errores:** `{"code", "message", "request_id", "details"?}`. 400 JSON mal
  formado · 401 sin sesión válida · 403 el rol no lo permite · 404 no existe o
  está fuera de tu ámbito · 409 conflicto · 422 validación · 503 servicio no
  configurado. Cada respuesta lleva `X-Request-ID` para rastrearla en el log.

Con los datos de ejemplo (seed) existen `business-001` (con el equipo
`dev-01` y la cámara `cam-01`), `biz-vecino-demo` y las cuentas
`negocio@`, `vecino@` y `autoridad@example.test`. Los ids de eventos y
evidencias salen de `GET /api/v1/events`.

## Sistema

**`GET /health`** — Comprueba que el proceso responde (no revisa la base de datos).
- Autorización: ninguna. Sin body.

## Acceso y cuenta

**`POST /api/v1/accounts/business`** — Registra una cuenta de negocio y abre su sesión (201).
- Autorización: ninguna. Header opcional: `Idempotency-Key`.
- Body: `{"name": "Ana Pérez", "email": "ana@example.test", "phone": "999888777", "password": "minimo8caracteres", "accepted_terms": true}`
- Después hay que crear el establecimiento con `POST /api/v1/businesses`.

**`POST /api/v1/invitations/validate`** — Canjea un código de invitación por un `invitation_token` (válido 30 min).
- Autorización: ninguna.
- Body: `{"invitation_code": "VCN-XXXXXXXXXXXX"}`

**`POST /api/v1/accounts/authority`** — Registra una cuenta de autoridad con el token de la invitación y abre su sesión (201).
- Autorización: ninguna. Header opcional: `Idempotency-Key`.
- Body: `{"invitation_token": "<de invitations/validate>", "name": "Luis Rojas", "email": "luis@example.test", "phone": "999111222", "password": "minimo8caracteres", "dni": "12345678"}` (`dni` opcional, 8 dígitos).

**`POST /api/v1/access/sessions`** — Inicia sesión y devuelve el token `session`.
- Autorización: ninguna.
- Body: `{"email": "negocio@example.test", "password": "<contraseña>", "remember": false}` (`remember` opcional: `true` alarga la sesión a 30 días).

**`DELETE /api/v1/access/sessions/current`** — Cierra la sesión actual; el token deja de valer (204).
- Autorización: Bearer. Sin body.

**`GET /api/v1/me`** — Devuelve la cuenta, su ámbito y sus preferencias.
- Autorización: Bearer. Sin body.

**`PUT /api/v1/me/preferences`** — Reemplaza las preferencias (van los tres campos).
- Autorización: Bearer.
- Body: `{"hide_details": true, "sound": true, "vibration": false}`

## Negocio, equipos y cámaras

Todas exigen ser el **titular** del negocio, salvo `GET /businesses/{id}`, que
también puede consultar la autoridad de su región.

**`POST /api/v1/businesses`** — Crea el establecimiento de la cuenta (201).
- Autorización: Bearer (negocio). Header opcional: `Idempotency-Key`.
- Body: `{"name": "Bodega Ana", "category": "Bodega", "ruc": "20123456789"}` (`ruc` opcional).
- Nace sin región, así que ninguna autoridad lo ve hasta asignarle una (`services.admin assign-region`).

**`GET /api/v1/businesses/{business_id}`** — Datos del negocio: nombre, rubro, RUC, ubicación y `version`.
- Autorización: Bearer (titular o autoridad de la región). Sin body.

**`PATCH /api/v1/businesses/{business_id}`** — Edita nombre, rubro o RUC; lo que no envíes se conserva.
- Autorización: Bearer (titular). Header opcional: `Idempotency-Key`.
- Body: `{"name": "Bodega Ana 2", "ruc": null, "expected_version": 1}` (`ruc: null` lo borra).

**`PUT /api/v1/businesses/{business_id}/location`** — Confirma la ubicación del establecimiento (la usan los avisos cercanos).
- Autorización: Bearer (titular). Header opcional: `Idempotency-Key`.
- Body: `{"point": {"latitude": -12.0551303, "longitude": -77.1026218}, "confirmed": true, "expected_version": 1}`

**`GET /api/v1/businesses/{business_id}/summary`** — Resumen de inicio: si está configurado y cuántas cámaras tiene.
- Autorización: Bearer (titular). Sin body.

**`GET /api/v1/businesses/{business_id}/devices`** — Lista los equipos locales del negocio (a los que se conectan las cámaras).
- Autorización: Bearer (titular). Sin body.

**`GET /api/v1/businesses/{business_id}/devices/{device_id}`** — Un equipo y sus cámaras.
- Autorización: Bearer (titular). Sin body.

**`GET /api/v1/businesses/{business_id}/cameras`** — Lista las cámaras del negocio, paginada.
- Autorización: Bearer (titular). Query opcional: `cursor`, `limit`.

**`POST /api/v1/businesses/{business_id}/cameras`** — Registra una cámara en un equipo del negocio (201).
- Autorización: Bearer (titular). Header opcional: `Idempotency-Key`.
- Body: `{"device_id": "dev-01", "name": "Caja", "equipment_type": "ip", "channel": "2", "zone": "Caja"}` (`equipment_type`: `ip`, `dvr` o `nvr`; `channel` opcional).
- El equipo se crea con `services.admin create-device`; la API no da de alta equipos.

**`GET /api/v1/businesses/{business_id}/cameras/{camera_id}`** — Detalle de una cámara y su estado de monitoreo.
- Autorización: Bearer (titular). Sin body.

## Incidencias y decisiones

El negocio ve los eventos de sus establecimientos; la autoridad, los de los
negocios de sus regiones. Un negocio cercano **no** ve el evento (404): solo
recibe su aviso.

**`GET /api/v1/events`** — Cola e historial de eventos: primero la prioridad alta y, dentro de cada prioridad, del más reciente al más antiguo.
- Autorización: Bearer (negocio o autoridad).
- Query, todos opcionales: `review_status` (`pending`, `confirmed`, `dismissed`), `severity` (`high`, `medium`, `low`), `camera_id`, `q` (id del evento o parte del nombre del negocio), `from` y `to` (ISO 8601 con zona, p. ej. `2026-10-24T00:00:00Z`; `from` incluido, `to` excluido), `include_summary=true` (añade `pending_count`), `cursor`, `limit`.

**`GET /api/v1/events/{event_id}`** — Detalle del evento, su evidencia, la decisión vigente y su historial de actividad.
- Autorización: Bearer (negocio de origen o autoridad). Sin body.

**`GET /api/v1/events/{event_id}/evidence/{evidence_id}/access`** — Devuelve la URL para reproducir el clip.
- Autorización: Bearer (negocio de origen o autoridad). Sin body.
- `evidence_id` sale de `event.evidence.id` en el detalle. 409 si aún se procesa; 503 si no hay clip.
- Query opcional `codec`: `original` (por defecto, la URL guardada) o `h264`. Con `h264`, si el clip es de la cuenta configurada (`VECINDAPP_CLOUDINARY_CLOUD_NAME` o, si falta, la de `CLOUDINARY_URL`, con la que el modelo sube los clips), `media_url` es la URL de Cloudinary transcodificada a MP4/H.264 (los clips del modelo usan `mp4v`, que Chrome no reproduce). Si no se puede, se devuelve la original.
- `delivery` (`original` o `h264`) dice cuál de las dos es `media_url`. `h264` describe la URL, no garantiza que Cloudinary ya tenga la transformación lista: un fallo aparece al reproducirla.

**`POST /api/v1/events/{event_id}/decisions`** — La autoridad confirma o descarta el evento.
- Autorización: Bearer (autoridad). Header **obligatorio**: `Idempotency-Key`.
- Body para confirmar: `{"outcome": "confirmed", "expected_version": 1}`
- Body para descartar: `{"outcome": "dismissed", "reason": "incorrect_detection", "observation": "Era un cliente", "expected_version": 1}` (`reason`: `incorrect_detection`, `no_risk_observed`, `duplicate` u `other`; `observation` opcional).
- Si ya estaba decidido, 409 `EVENT_ALREADY_DECIDED`.

**`POST /api/v1/events/{event_id}/corrections`** — La autoridad devuelve a pendiente un evento ya confirmado o descartado.
- Autorización: Bearer (autoridad). Header **obligatorio**: `Idempotency-Key`.
- Body: `{"target_status": "pending", "reason": "Se decidió por error", "expected_version": 2}`

**`PUT /api/v1/events/{event_id}/presence`** — Señal de que la autoridad tiene abierta la revisión; devuelve a las **otras** autoridades revisándolo ahora.
- Autorización: Bearer (autoridad del ámbito). Sin body. Repetir cada ~20 s mientras la pantalla está abierta; sin señal durante `VECINDAPP_REVIEW_PRESENCE_TTL_SECONDS` (45 s) deja de figurar.
- Respuesta: `{"reviewers": [{"name": "Luis Rojas", "since": "2026-10-25T15:30:00Z"}]}`. Es informativa: no reserva el evento; la primera decisión válida sigue ganando.

**`DELETE /api/v1/events/{event_id}/presence`** — Deja de figurar revisando el evento (204). Idempotente.

En `GET /api/v1/events/{event_id}`, cada `activity` de tipo `decision_recorded` incluye `outcome` y `reason` (trazabilidad de decisiones y correcciones).

## Avisos y sincronización

**`GET /api/v1/me/notices?kind=own`** — Lista los avisos de la cuenta, del tipo indicado.
- Autorización: Bearer.
- Query: `kind` **obligatorio**: `own` (eventos del propio negocio) y `nearby` (eventos de negocios a 500 m o menos) para el rol negocio; `authority` para la autoridad. Opcionales: `unread=true|false`, `cursor`, `limit`.
- Los avisos cercanos solo muestran tipo, prioridad, distancia y estado: sin clip ni datos del otro negocio.

**`GET /api/v1/me/notices/{event_id}`** — Un aviso concreto de la cuenta.
- Autorización: Bearer. Sin body.

**`PUT /api/v1/me/notices/{event_id}/acknowledgment`** — «Entendido»: registra la lectura del aviso. **No** verifica el evento.
- Autorización: Bearer. Sin body. Repetirlo conserva la primera hora de lectura.

**`PUT /api/v1/me/subscriptions/{installation_id}`** — Registra la instalación para notificaciones push (Expo).
- Autorización: Bearer. `installation_id`: identificador local de la instalación (1–128 caracteres).
- Body: `{"channel": "mobile_push", "registration": {"token": "ExponentPushToken[...]"}}`. Otro formato de token da 422 `INVALID_SUBSCRIPTION`.
- Repetirlo reemplaza el token; si la instalación era de otra cuenta, pasa a la actual.

**`DELETE /api/v1/me/subscriptions/{installation_id}`** — Deja de enviar push a esa instalación (204). Idempotente; 403 si es de otra cuenta. La app la llama al cerrar sesión.

El envío es interno: cada detección o decisión deja una intención (`notification_intents`) y
el despachador la manda por Expo Push cada `VECINDAPP_PUSH_DISPATCH_INTERVAL_SECONDS`,
registrando una entrega por receptor (`deliveries`, `accepted` o `failed`). Texto discreto: sin
clip ni ubicación; con «ocultar detalles», solo «Atención requerida».

**`GET /api/v1/sync/changes`** — Qué eventos del ámbito cambiaron desde la última consulta (para refrescar sin recargar todo).
- Autorización: Bearer (negocio o autoridad).
- Query opcional: `cursor`. La primera vez va sin cursor; guarda el `next_cursor` de la respuesta y envíalo en la siguiente.

## Servicio del modelo (fuera de `/api/v1`)

Lanzan el modelo de detección; no hacen falta para probar la API.

**`GET /videos`** — Vídeos de `videos_cloudinary.json` que se pueden analizar.
- Autorización: ninguna. Sin body.

**`GET /ejecuciones`** — Análisis en curso.
- Autorización: ninguna. Sin body.

**`POST /ejecutar-modelo/video/{n}`** — Lanza el análisis del vídeo `n` en segundo plano (202).
- Autorización: ninguna. Sin body. Query opcional: `anotado=true` genera además el vídeo anotado.
